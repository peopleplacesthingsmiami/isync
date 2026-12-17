"""Export notes, call history and voicemail from an existing (unencrypted) device backup.
Reads the backup's Manifest.db to locate domain files, copies them out, and parses the
structured ones into CSV. Encrypted backups aren't supported (their Manifest.db and files are
encrypted); run an unencrypted backup first. Read-only on the backup."""
import os, sqlite3, plistlib, shutil, csv, datetime, gzip, zlib, re
from . import backups, conn, plat

OUT = os.path.expanduser("~/Downloads/iSync/Data")
_COCOA = datetime.datetime(2001, 1, 1)

def _latest_backup():
    """The newest backup folder for the selected device (or the newest overall)."""
    info = backups.existing()
    rows = info.get("backups", [])
    if not rows:
        return None
    udid = conn.SELECTED
    mine = [r for r in rows if udid and r.get("udid") == udid]
    rows = mine or rows
    return rows[0].get("path")

def _manifest_path(backup_dir, fileID):
    return os.path.join(backup_dir, fileID[:2], fileID)

def _find(cur, domain, rel, like=False):
    op = "LIKE" if like else "="
    cur.execute(f"SELECT fileID, relativePath FROM Files WHERE domain=? AND relativePath {op} ?",
                (domain, rel))
    return cur.fetchall()

def _cocoa(ts):
    try: return (_COCOA + datetime.timedelta(seconds=float(ts))).isoformat(sep=" ", timespec="seconds")
    except Exception: return ""

def _unix(ts):
    try: return datetime.datetime.fromtimestamp(float(ts)).isoformat(sep=" ", timespec="seconds")
    except Exception: return ""

def _copy(backup_dir, fileID, dst):
    src = _manifest_path(backup_dir, fileID)
    if os.path.exists(src):
        shutil.copy2(src, dst); return True
    return False

def _export_calls(backup_dir, mcur, folder):
    rows = _find(mcur, "HomeDomain", "Library/CallHistoryDB/CallHistory.storedata")
    if not rows: return {"ok": False, "note": "no call history in this backup"}
    fid = rows[0][0]; db = os.path.join(folder, "CallHistory.storedata")
    if not _copy(backup_dir, fid, db): return {"ok": False, "note": "call history file missing"}
    n = 0
    try:
        c = sqlite3.connect(db); cur = c.cursor()
        cur.execute("SELECT ZADDRESS, ZDATE, ZDURATION, ZORIGINATED, ZANSWERED FROM ZCALLRECORD ORDER BY ZDATE DESC")
        with open(os.path.join(folder, "call_history.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["number", "when", "duration_s", "direction", "answered"])
            for addr, zdate, dur, orig, ans in cur.fetchall():
                num = addr.decode("utf-8", "ignore") if isinstance(addr, bytes) else (addr or "")
                w.writerow([num, _cocoa(zdate), int(dur or 0),
                            "outgoing" if orig else "incoming", "yes" if ans else "no"]); n += 1
        c.close()
    except Exception as e:
        return {"ok": True, "count": None, "raw_only": True, "note": f"copied db; parse failed: {e}"}
    return {"ok": True, "count": n}

def _export_voicemail(backup_dir, mcur, folder):
    dbrows = _find(mcur, "HomeDomain", "Library/Voicemail/voicemail.db")
    audio = _find(mcur, "HomeDomain", "Library/Voicemail/%.amr", like=True)
    if not dbrows and not audio: return {"ok": False, "note": "no voicemail in this backup"}
    adir = os.path.join(folder, "audio"); os.makedirs(adir, exist_ok=True)
    got = 0
    for fid, rel in audio:
        if _copy(backup_dir, fid, os.path.join(adir, os.path.basename(rel))): got += 1
    n = None
    if dbrows:
        db = os.path.join(folder, "voicemail.db")
        if _copy(backup_dir, dbrows[0][0], db):
            try:
                c = sqlite3.connect(db); cur = c.cursor(); n = 0
                cur.execute("SELECT ROWID, sender, date, duration FROM voicemail ORDER BY date DESC")
                with open(os.path.join(folder, "voicemail.csv"), "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f); w.writerow(["id", "sender", "when", "duration_s", "audio"])
                    for rid, sender, date, dur in cur.fetchall():
                        w.writerow([rid, sender or "", _unix(date), int(dur or 0), f"audio/{rid}.amr"]); n += 1
                c.close()
            except Exception:
                n = None
    return {"ok": True, "messages": n, "audio_files": got}

def _varint(buf, i):
    shift = 0; result = 0
    while i < len(buf):
        b = buf[i]; i += 1
        result |= (b & 0x7f) << shift
        if not (b & 0x80): return result, i
        shift += 7
    return result, i

def _pb_first(buf, field):
    """First length-delimited (wire type 2) value for `field` in a protobuf message."""
    i = 0; n = len(buf)
    while i < n:
        key, i = _varint(buf, i)
        fn, wt = key >> 3, key & 7
        if wt == 0: _, i = _varint(buf, i)
        elif wt == 2:
            ln, i = _varint(buf, i); val = buf[i:i+ln]; i += ln
            if fn == field: return val
        elif wt == 5: i += 4
        elif wt == 1: i += 8
        else: break
    return None

def _inflate(blob):
    for fn in (lambda b: gzip.decompress(b),
               lambda b: zlib.decompress(b, 16 + zlib.MAX_WBITS),
               lambda b: zlib.decompress(b)):
        try: return fn(bytes(blob))
        except Exception: continue
    return None

def _note_text(zdata):
    """Apple Notes body: gzipped protobuf. Document=field2 -> Note=field3 -> note_text=field2."""
    raw = _inflate(zdata)
    if not raw: return None
    doc = _pb_first(raw, 2)
    note = _pb_first(doc, 3) if doc else None
    txt = _pb_first(note, 2) if note else None
    if not txt: return None
    s = txt.decode("utf-8", "ignore")
    # strip leading control bytes some notes carry before the title line
    return re.sub(r"^[\x00-\x08\x0b\x0c\x0e-\x1f]+", "", s)

def _safe(name):
    return re.sub(r"[^\w .\-]+", "_", (name or "note")).strip()[:60] or "note"

def _export_notes(backup_dir, mcur, folder):
    specs = [("AppDomainGroup-group.com.apple.notes", "NoteStore.sqlite"),
             ("HomeDomain", "Library/Notes/notes.sqlite")]
    fid = rel = None
    for dom, path in specs:
        r = _find(mcur, dom, path)
        if r: fid, rel = r[0][0], path; break
    if not fid: return {"ok": False, "note": "no notes database in this backup"}
    db = os.path.join(folder, os.path.basename(rel))
    if not _copy(backup_dir, fid, db): return {"ok": False, "note": "notes db missing"}
    titles = 0
    try:
        c = sqlite3.connect(db); cur = c.cursor()
        # modern Notes: titles live in ZICCLOUDSYNCINGOBJECT
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tabs = {r[0] for r in cur.fetchall()}
        bodies = 0
        if "ZICCLOUDSYNCINGOBJECT" in tabs and "ZICNOTEDATA" in tabs:
            cur.execute("PRAGMA table_info(ZICCLOUDSYNCINGOBJECT)")
            cols = {r[1] for r in cur.fetchall()}
            tcol = "ZTITLE1" if "ZTITLE1" in cols else ("ZTITLE" if "ZTITLE" in cols else None)
            scol = "ZSNIPPET" if "ZSNIPPET" in cols else None
            dcol = "ZNOTEDATA" if "ZNOTEDATA" in cols else ("ZNOTE" if "ZNOTE" in cols else None)
            tdir = os.path.join(folder, "notes"); os.makedirs(tdir, exist_ok=True)
            if tcol:
                sel = f"o.{tcol}" + ((f", o.{scol}") if scol else ", NULL") + (", n.ZDATA" if dcol else ", NULL")
                join = f"JOIN ZICNOTEDATA n ON o.{dcol}=n.Z_PK" if dcol else ""
                cur.execute(f"SELECT {sel} FROM ZICCLOUDSYNCINGOBJECT o {join} WHERE o.{tcol} IS NOT NULL")
                seen = {}
                with open(os.path.join(folder, "notes_index.csv"), "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f); w.writerow(["title", "snippet", "file"])
                    for title, snip, zdata in cur.fetchall():
                        body = _note_text(zdata) if zdata else None
                        fname = ""
                        if body:
                            base = _safe(title); seen[base] = seen.get(base, 0) + 1
                            fname = f"{base}{'' if seen[base]==1 else ' ('+str(seen[base])+')'}.txt"
                            with open(os.path.join(tdir, fname), "w", encoding="utf-8") as nf:
                                nf.write((title or "") + "\n\n" + body); bodies += 1
                        w.writerow([title, snip or "", fname]); titles += 1
        c.close()
        return {"ok": True, "titles": titles, "bodies_decoded": bodies,
                "note": "decoded note text in notes/*.txt; raw .sqlite kept; index in notes_index.csv"}
    except Exception as e:
        try: c.close()
        except Exception: pass
        return {"ok": True, "titles": titles, "note": f"copied db; parse failed: {e}"}

_CATS = {"calls": _export_calls, "voicemail": _export_voicemail, "notes": _export_notes}

def available():
    bd = _latest_backup()
    if not bd: return {"available": False, "reason": "no backup found; run a backup first"}
    enc = False
    mp = os.path.join(bd, "Manifest.plist")
    try:
        if os.path.exists(mp): enc = bool(plistlib.load(open(mp, "rb")).get("IsEncrypted"))
    except Exception: pass
    if enc: return {"available": False, "encrypted": True, "backup": bd,
                    "reason": "backup is encrypted; data export needs an unencrypted backup"}
    return {"available": True, "backup": bd}

def export(categories=None, dest=None):
    cats = [c for c in (categories or list(_CATS)) if c in _CATS]
    if not cats: return {"ok": False, "error": "no valid categories (calls, voicemail, notes)"}
    av = available()
    if not av.get("available"):
        return {"ok": False, "error": av.get("reason"), "encrypted": av.get("encrypted", False)}
    backup_dir = av["backup"]
    man = os.path.join(backup_dir, "Manifest.db")
    if not os.path.exists(man):
        return {"ok": False, "error": "Manifest.db not found in backup"}
    out = dest or OUT; os.makedirs(out, exist_ok=True)
    c = sqlite3.connect(man); mcur = c.cursor()
    results = {}
    try:
        for cat in cats:
            folder = os.path.join(out, cat); os.makedirs(folder, exist_ok=True)
            try: results[cat] = _CATS[cat](backup_dir, mcur, folder)
            except Exception as e: results[cat] = {"ok": False, "note": str(e)}
    finally:
        c.close()
    plat.reveal(out)
    return {"ok": True, "folder": out, "results": results}
