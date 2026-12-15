"""Read the phone's Photos library from PhotoData/Photos.sqlite over AFC, the way iMazing does.
Pulls Photos.sqlite(+wal/shm) to a per-device cache and opens it read-only. One query yields
every asset with its DCIM path, dimensions, date, media flags, moment and album membership.
Column names shift across iOS versions, so every query is built from PRAGMA introspection and
degrades to whatever columns the DB actually has. If the pull or parse fails the caller falls
back to the flat DCIM walk in library.photos()."""
import os, sqlite3, inspect
from . import conn
from pymobiledevice3.services.afc import AfcService

BASE = "/PhotoData"
FILES = ["Photos.sqlite", "Photos.sqlite-wal", "Photos.sqlite-shm"]
EPOCH = 978307200  # Core Data reference date (2001-01-01) -> unix
_CACHE = {"path": None}
import threading
PULL_TIMEOUT = 900  # Photos.sqlite can be large; give the one-time pull room
_PULL = {"building": False, "ready": False, "error": None}
_XCACHE_DIR = os.path.expanduser("~/Library/Caches/iSync")

async def _aw(x): return await x if inspect.isawaitable(x) else x
def _cdir(): return os.path.join(_XCACHE_DIR, (conn.SELECTED or "default"), "photos")

async def _key(afc):
    parts = []
    for name in (FILES[0], FILES[1]):
        try:
            st = await _aw(afc.stat(f"{BASE}/{name}"))
            g = (lambda k: st.get(k) if isinstance(st, dict) else getattr(st, k, None))
            parts.append(f"{name}:{g('st_size')}:{g('st_mtime')}")
        except Exception:
            parts.append(f"{name}:-")
    return "|".join(parts)

async def _load():
    ld = await _aw(conn.make()); afc = AfcService(ld)
    cdir = _cdir(); main_fp = os.path.join(cdir, FILES[0]); meta_fp = os.path.join(cdir, "cachekey.txt")
    key = await _key(afc)
    if key and os.path.exists(main_fp) and os.path.exists(meta_fp):
        try:
            if open(meta_fp).read().strip() == key: return main_fp
        except Exception: pass
    os.makedirs(cdir, exist_ok=True)
    for name in FILES:
        try:
            data = await _aw(afc.get_file_contents(f"{BASE}/{name}"))
            with open(os.path.join(cdir, name), "wb") as f: f.write(bytes(data))
        except Exception:
            if name == FILES[0]: raise
            try: os.remove(os.path.join(cdir, name))
            except OSError: pass
    try:
        with open(meta_fp, "w") as f: f.write(key)
    except Exception: pass
    return main_fp

def invalidate():
    try: os.remove(os.path.join(_cdir(), "cachekey.txt"))
    except Exception: pass
    _CACHE["path"] = None

def _con():
    if _CACHE["path"] and os.path.exists(_CACHE["path"]):
        return sqlite3.connect(f"file:{_CACHE['path']}?mode=ro", uri=True)
    path = conn.run(_load(), timeout=conn.PULL_TIMEOUT)
    _CACHE["path"] = path
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)

def _cols(con, table):
    try: return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    except Exception: return set()

def _asset_table(con):
    for t in ("ZASSET", "ZGENERICASSET"):
        if _cols(con, t): return t
    return None

# key -> candidate column names (first present wins). Keeps the engine iOS-version tolerant.
_MAP = {
    "id":"Z_PK", "uuid":"ZUUID", "dir":"ZDIRECTORY", "file":"ZFILENAME",
    "w":"ZWIDTH", "h":"ZHEIGHT", "kind":"ZKIND", "subtype":"ZKINDSUBTYPE",
    "playback":"ZPLAYBACKSTYLE", "depth":"ZDEPTHTYPE", "date":"ZDATECREATED",
    "fav":"ZFAVORITE", "dur":"ZDURATION", "hidden":"ZHIDDEN",
    "trashed":"ZTRASHEDSTATE", "hdr":"ZHDRGAIN", "moment":"ZMOMENT",
    "burst":"ZAVALANCHEPICKTYPE",
}

def _select(con, table):
    have = _cols(con, table)
    picks, keys = [], []
    for key, col in _MAP.items():
        if col in have:
            picks.append(col); keys.append(key)
    return keys, picks

def _mtype(kind):
    return "video" if (kind or 0) == 1 else "photo"

def _assets(con, album=None, limit=20000):
    table = _asset_table(con)
    if not table: raise RuntimeError("no asset table")
    keys, cols = _select(con, table)
    sel = ", ".join(f"A.{c}" for c in cols)
    sql = f"SELECT {sel} FROM {table} A"
    args = []
    if album is not None:
        jt = _album_join(con)
        if jt:
            name, acol, scol = jt
            sql += f" JOIN {name} J ON J.{scol} = A.Z_PK AND J.{acol} = ?"
            args.append(int(album))
    # exclude trashed/hidden when those columns exist
    where = []
    if "ZTRASHEDSTATE" in cols or _cols(con, table) & {"ZTRASHEDSTATE"}:
        where.append("COALESCE(A.ZTRASHEDSTATE,0)=0")
    if "ZHIDDEN" in _cols(con, table):
        where.append("COALESCE(A.ZHIDDEN,0)=0")
    if where: sql += (" AND " if album is not None else " WHERE ") + " AND ".join(where)
    datecol = "A.ZDATECREATED" if "ZDATECREATED" in _cols(con, table) else "A.Z_PK"
    sql += f" ORDER BY {datecol} DESC LIMIT ?"; args.append(limit)
    out = []
    for row in con.execute(sql, args):
        r = dict(zip(keys, row))
        d = r.get("dir") or ""; f = r.get("file") or ""
        path = ("/" + d.strip("/") + "/" + f) if d and f else None
        date = r.get("date")
        out.append({
            "id": r.get("id"),
            "path": path,
            "name": f,
            "w": r.get("w") or 0,
            "h": r.get("h") or 0,
            "kind": _mtype(r.get("kind")),
            "live": (r.get("playback") == 3),
            "portrait": bool(r.get("depth")),
            "favorite": bool(r.get("fav")),
            "hdr": bool(r.get("hdr") and float(r.get("hdr") or 0) > 0),
            "burst": bool((r.get("burst") or 0) & 0x10),
            "screenshot": (r.get("subtype") == 10),
            "panorama": (r.get("subtype") == 1),
            "dur": float(r.get("dur") or 0) if r.get("kind") == 1 else 0,
            "date": (float(date) + EPOCH) if date else None,
            "moment": r.get("moment"),
        })
    return out

def _album_join(con):
    q = ("SELECT name FROM sqlite_master WHERE type='table' "
         "AND name LIKE 'Z\\_%ASSETS' ESCAPE '\\'")
    try: names = [n for (n,) in con.execute(q)]
    except Exception: return None
    for name in names:
        cols = _cols(con, name)
        acol = next((c for c in cols if c.endswith("ALBUMS")), None)
        scol = next((c for c in cols if c.endswith("ASSETS")), None)
        if acol and scol: return name, acol, scol
    return None

def _albums(con):
    t = "ZGENERICALBUM"
    if not _cols(con, t): return []
    jt = _album_join(con)
    cnt = ""
    if jt:
        name, acol, scol = jt
        cnt = f", (SELECT COUNT(*) FROM {name} J WHERE J.{acol}=G.Z_PK) AS n"
    have = _cols(con, t)
    where = "WHERE COALESCE(G.ZKIND,0) NOT IN (1501,1504)"
    if "ZTRASHEDDATE" in have: where += " AND (G.ZTRASHEDDATE IS NULL OR G.ZTRASHEDDATE=0)"
    title = "G.ZTITLE" if "ZTITLE" in have else "G.Z_PK"
    sql = f"SELECT G.Z_PK, {title}{cnt} FROM {t} G {where} ORDER BY G.Z_PK"
    out = []
    for row in con.execute(sql):
        n = row[2] if len(row) > 2 else None
        if not (row[1] or "").strip(): continue   # skip untitled system containers
        if n == 0: continue
        out.append({"uid": row[0], "title": row[1], "count": n})
    return out

def _moments(con):
    if not _cols(con, "ZMOMENT"): return {}
    have = _cols(con, "ZMOMENT")
    title = "ZTITLE" if "ZTITLE" in have else "Z_PK"
    start = "ZSTARTDATE" if "ZSTARTDATE" in have else "NULL"
    out = {}
    try:
        for pk, t, s in con.execute(f"SELECT Z_PK, {title}, {start} FROM ZMOMENT"):
            out[pk] = {"title": t, "start": (float(s) + EPOCH) if s else None}
    except Exception: pass
    return out

def _ready():
    return bool(_CACHE["path"] and os.path.exists(_CACHE["path"]))

def _bg_pull():
    """Pull Photos.sqlite on a background thread. The copy can run for a minute+ and holds the
    device lock the whole time, so doing it inside the HTTP request starves the Overview read and
    looks like a disconnect. Backgrounding lets the request return instantly and the UI poll."""
    if _ready(): _PULL["ready"] = True; return
    if _PULL["building"]: return
    _PULL.update(building=True, error=None, ready=False)
    def run():
        try:
            _CACHE["path"] = conn.run(_load(), timeout=PULL_TIMEOUT); _PULL["ready"] = True
        except Exception as e:
            _PULL["error"] = str(e)
        finally:
            _PULL["building"] = False
    threading.Thread(target=run, daemon=True).start()

def library(album=None, limit=20000):
    if not _ready():
        _bg_pull()
        return {"ok": False, "building": _PULL["building"], "error": _PULL["error"],
                "assets": [], "albums": [], "moments": {}}
    try:
        con = sqlite3.connect(f"file:{_CACHE['path']}?mode=ro", uri=True)
        try:
            return {"ok": True, "assets": _assets(con, album=album, limit=limit),
                    "albums": _albums(con), "moments": _moments(con)}
        finally:
            con.close()
    except Exception as e:
        return {"ok": False, "building": False, "error": str(e),
                "assets": [], "albums": [], "moments": {}}

if __name__ == "__main__":
    # grounding dump: distinct media-flag values + table pick, so the numeric->label map is
    # checked against the real device DB instead of assumed.
    c = _con()
    tbl = _asset_table(c); print("asset table:", tbl)
    for col in ("ZKIND","ZKINDSUBTYPE","ZPLAYBACKSTYLE","ZDEPTHTYPE"):
        if col in _cols(c, tbl):
            rows = c.execute(f"SELECT {col}, COUNT(*) FROM {tbl} GROUP BY {col} ORDER BY 2 DESC").fetchall()
            print(col, rows[:12])
    print("join:", _album_join(c))
    lib = library(limit=50)
    print("assets:", len(lib["assets"]), "albums:", len(lib["albums"]), "moments:", len(lib["moments"]))
    print("album sample:", lib["albums"][:8])
    print("asset sample:", lib["assets"][:2])
