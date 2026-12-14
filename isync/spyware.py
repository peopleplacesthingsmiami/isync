"""MVT-style spyware check over an existing unencrypted backup. Fetches Amnesty / mvt-project
public indicators (STIX2), then scans backup artifacts (Manifest file paths, DataUsage process
names, Safari history, SMS links) for matches. Read-only. Not a guarantee of safety: a clean
result means none of the published indicators were found, nothing more."""
import os, re, json, sqlite3, tempfile, urllib.request
from . import data_export as dx

_IND_YAML = "https://raw.githubusercontent.com/mvt-project/mvt-indicators/main/indicators.yaml"
_CACHE = os.path.expanduser("~/Library/Caches/iSync/mvt-indicators.json")
_PAT = re.compile(r"\[?\s*([a-z0-9_-]+):(?:value|name|path)\s*=\s*'([^']+)'", re.I)

def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "iSync-spyware-scan"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")

def _fetch_indicators(refresh=False):
    if not refresh and os.path.exists(_CACHE):
        try:
            d = json.load(open(_CACHE))
            if d.get("domains") or d.get("processes"):
                return {k: set(v) for k, v in d.items() if isinstance(v, list)}
        except Exception:
            pass
    buckets = {"domains": set(), "processes": set(), "files": set(), "emails": set(), "urls": set()}
    try:
        yaml = _get(_IND_YAML)
    except Exception as e:
        return {"error": f"couldn't fetch indicator list: {e}"}
    urls = re.findall(r"stix2:\s*(\S+)", yaml)
    for u in urls:
        try:
            data = json.loads(_get(u))
        except Exception:
            continue
        for obj in data.get("objects", []):
            if obj.get("type") != "indicator":
                continue
            for typ, val in _PAT.findall(obj.get("pattern", "")):
                t = typ.lower()
                if "domain" in t: buckets["domains"].add(val.lower())
                elif "process" in t: buckets["processes"].add(val)
                elif "file" in t: buckets["files"].add(val)
                elif "email" in t: buckets["emails"].add(val.lower())
                elif "url" in t: buckets["urls"].add(val.lower())
    try:
        os.makedirs(os.path.dirname(_CACHE), exist_ok=True)
        json.dump({k: sorted(v) for k, v in buckets.items()}, open(_CACHE, "w"))
    except Exception:
        pass
    return buckets

def _host(url):
    m = re.match(r"[a-z]+://([^/]+)", url or "", re.I)
    return (m.group(1) if m else "").lower().split(":")[0]

def _dom_hit(host, domains):
    host = (host or "").lower()
    return host and any(host == d or host.endswith("." + d) for d in domains)

def _copy_tmp(backup_dir, cur, domain, rel, tmp, like=False):
    rows = dx._find(cur, domain, rel, like=like)
    out = []
    for fid, r in rows:
        dst = os.path.join(tmp, os.path.basename(r))
        if dx._copy(backup_dir, fid, dst): out.append(dst)
    return out

def scan(refresh=False):
    av = dx.available()
    if not av.get("available"):
        return {"status": "error", "error": av.get("reason"), "encrypted": av.get("encrypted", False)}
    ind = _fetch_indicators(refresh)
    if "error" in ind:
        return {"status": "error", "error": ind["error"]}
    n_ind = sum(len(v) for v in ind.values())
    if n_ind == 0:
        return {"status": "error",
                "error": "no indicators were loaded (the public feed may have moved or changed format); scan not run"}
    backup_dir = av["backup"]
    man = os.path.join(backup_dir, "Manifest.db")
    if not os.path.exists(man):
        return {"status": "error", "error": "Manifest.db not found in backup"}
    detections, checks = [], []
    c = sqlite3.connect(man); cur = c.cursor()
    tmp = tempfile.mkdtemp(prefix="isync-mvt-")
    try:
        # 1) malicious file paths in the manifest
        cur.execute("SELECT domain, relativePath FROM Files")
        allfiles = cur.fetchall()
        checks.append({"check": "backup file paths", "scanned": len(allfiles)})
        for dom, rel in allfiles:
            base = os.path.basename(rel or "")
            for f in ind["files"]:
                if base == f or (rel and f in rel):
                    detections.append({"type": "file", "value": f, "where": f"{dom}/{rel}"})
        # 2) DataUsage process names
        for db in _copy_tmp(backup_dir, cur, "HomeDomain", "Library/DataUsage/DataUsage.sqlite", tmp):
            try:
                dc = sqlite3.connect(db); d = dc.cursor()
                d.execute("SELECT ZPROCNAME FROM ZPROCESS")
                procs = [r[0] for r in d.fetchall() if r[0]]
                checks.append({"check": "DataUsage processes", "scanned": len(procs)})
                for pn in procs:
                    if pn in ind["processes"]:
                        detections.append({"type": "process", "value": pn, "where": "DataUsage.sqlite"})
                dc.close()
            except Exception: pass
        # 3) Safari history domains
        for db in _copy_tmp(backup_dir, cur, "AppDomain-com.apple.mobilesafari", "Library/Safari/History.db", tmp):
            try:
                hc = sqlite3.connect(db); d = hc.cursor()
                d.execute("SELECT url FROM history_items")
                urls = [r[0] for r in d.fetchall() if r[0]]
                checks.append({"check": "Safari history", "scanned": len(urls)})
                for u in urls:
                    if _dom_hit(_host(u), ind["domains"]) or u.lower() in ind["urls"]:
                        detections.append({"type": "url", "value": u[:120], "where": "Safari history"})
                hc.close()
            except Exception: pass
        # 4) SMS/iMessage links
        for db in _copy_tmp(backup_dir, cur, "HomeDomain", "Library/SMS/sms.db", tmp):
            try:
                sc = sqlite3.connect(db); d = sc.cursor()
                d.execute("SELECT text FROM message WHERE text LIKE '%http%'")
                texts = [r[0] for r in d.fetchall() if r[0]]
                checks.append({"check": "SMS links", "scanned": len(texts)})
                for t in texts:
                    for u in re.findall(r"https?://\S+", t):
                        if _dom_hit(_host(u), ind["domains"]):
                            detections.append({"type": "sms-link", "value": u[:120], "where": "Messages"})
                sc.close()
            except Exception: pass
    finally:
        c.close()
        try:
            import shutil; shutil.rmtree(tmp, ignore_errors=True)
        except Exception: pass
    return {"status": "detections" if detections else "clean",
            "indicators": n_ind, "backup": backup_dir,
            "checks": checks, "detections": detections}
