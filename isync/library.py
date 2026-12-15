"""Read the phone's music library (for browse + resolve name->id). Pulls MediaLibrary.sqlitedb
(+wal/shm) over AFC to a temp dir and opens it read-only. ID rules (verified on device):
track ops use item_store.sync_id; playlist ops use container.container_pid; playlist membership
is the member tracks' item_store.sync_id."""
import os, tempfile, sqlite3, asyncio, inspect
from . import conn
from pymobiledevice3.services.afc import AfcService

BASE = "/iTunes_Control/iTunes"
FILES = ["MediaLibrary.sqlitedb", "MediaLibrary.sqlitedb-wal", "MediaLibrary.sqlitedb-shm"]

async def _aw(x): return await x if inspect.isawaitable(x) else x

_CACHE = {"path": None}  # pulled MediaLibrary snapshot; reused until a write invalidates it
_PROG = {"active": False, "done": 0, "total": 0}  # progress of the library pull, polled by the UI
EDITS = {}  # sync_id(int) -> {meta_field: value}; applied over the cached snapshot so tag edits
            # don't force an 89MB re-pull. Cleared when a fresh snapshot is pulled.

def note_edits(sync_id, changes):
    d = EDITS.setdefault(int(sync_id), {})
    for k, v in changes.items():
        if k in ("year", "track_number", "disc_number"):
            try: v = int(v) if str(v) != "" else 0
            except Exception: v = 0
        d[k] = v

_XCACHE_DIR = os.path.expanduser("~/Library/Caches/iSync")

async def _device_key(afc):
    """Cheap freshness key from the on-device DB (main + wal size/mtime)."""
    parts = []
    for name in (FILES[0], FILES[1]):
        try:
            st = await _aw(afc.stat(f"{BASE}/{name}"))
            g = (lambda k: st.get(k) if isinstance(st, dict) else getattr(st, k, None))
            parts.append(f"{name}:{g('st_size')}:{g('st_mtime')}")
        except Exception:
            parts.append(f"{name}:-")
    return "|".join(parts)

def _cdir():
    return os.path.join(_XCACHE_DIR, (conn.SELECTED or "default"))

async def _load():
    ld = await _aw(conn.make()); afc = AfcService(ld)
    cdir = _cdir()
    main_fp = os.path.join(cdir, FILES[0])
    meta_fp = os.path.join(cdir, "cachekey.txt")
    key = await _device_key(afc)
    # reuse the on-disk snapshot across launches when the device DB is byte-for-byte unchanged
    if key and os.path.exists(main_fp) and os.path.exists(meta_fp):
        try:
            if open(meta_fp).read().strip() == key:
                return main_fp
        except Exception:
            pass
    os.makedirs(cdir, exist_ok=True)
    for name in FILES:
        try:
            data = await _aw(afc.get_file_contents(f"{BASE}/{name}"))
            with open(os.path.join(cdir, name), "wb") as f: f.write(bytes(data))
        except Exception:
            if name == FILES[0]: raise
            try: os.remove(os.path.join(cdir, name))   # drop stale sidecar if gone on device
            except OSError: pass
    try:
        with open(meta_fp, "w") as f: f.write(key)
    except Exception:
        pass
    return main_fp

def invalidate():
    """Drop the cached snapshot so the next read re-pulls fresh (call after any write).
    Also removes the cross-session cache key so a structural change forces a real re-pull."""
    try: os.remove(os.path.join(_cdir(), "cachekey.txt"))
    except Exception: pass
    _CACHE["path"] = None

def connect():
    # ponytail: cache the pull. The 89MB AFC fetch is the lag; reuse the snapshot between reads
    # and only re-pull after a write or when the user asks to refresh.
    if _CACHE["path"] and os.path.exists(_CACHE["path"]):
        return sqlite3.connect(f"file:{_CACHE['path']}?mode=ro", uri=True)
    path = conn.run(_load(), timeout=conn.PULL_TIMEOUT)
    _CACHE["path"] = path
    EDITS.clear()  # fresh snapshot already reflects any committed edits
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)

def tracks(con, query=None, limit=200):
    sql = """SELECT ie.title, ia.item_artist, al.album, aa.album_artist, g.genre,
                    ie.total_time_ms, s.sync_id, ie.year, i.track_number, i.disc_number,
                    cp.composer, ie.comment
             FROM item_extra ie
             JOIN item_store s ON s.item_pid = ie.item_pid
             JOIN item i ON i.item_pid = ie.item_pid
             LEFT JOIN item_artist ia ON ia.item_artist_pid = i.item_artist_pid
             LEFT JOIN album al ON al.album_pid = i.album_pid
             LEFT JOIN album_artist aa ON aa.album_artist_pid = i.album_artist_pid
             LEFT JOIN genre g ON g.genre_id = i.genre_id
             LEFT JOIN composer cp ON cp.composer_pid = i.composer_pid"""
    args = []
    if query:
        sql += " WHERE ie.title LIKE ? OR ia.item_artist LIKE ? OR al.album LIKE ?"
        args += [f"%{query}%"]*3
    sql += " ORDER BY ie.title LIMIT ?"; args.append(limit)
    return con.execute(sql, args).fetchall()

def playlists(con, query=None):
    sql = ("SELECT container_pid, name, "
           "(SELECT COUNT(*) FROM container_item ci WHERE ci.container_pid=container.container_pid) "
           "FROM container WHERE distinguished_kind=0 AND is_hidden=0")
    args = []
    if query:
        sql += " AND name LIKE ?"; args.append(f"%{query}%")
    sql += " ORDER BY name_order"
    return con.execute(sql, args).fetchall()

def playlist_members(con, container_pid):
    """Ordered list of member track sync_ids (what item_to_container needs)."""
    rows = con.execute(
        "SELECT s.sync_id FROM container_item ci JOIN item_store s ON s.item_pid=ci.item_pid "
        "WHERE ci.container_pid=? ORDER BY ci.position", (container_pid,)).fetchall()
    return [r[0] for r in rows if r[0] is not None]

def resolve_track(con, title):
    rows = con.execute(
        "SELECT ie.title, s.sync_id FROM item_extra ie JOIN item_store s ON s.item_pid=ie.item_pid "
        "WHERE ie.title = ?", (title,)).fetchall()
    return rows  # [(title, sync_id), ...]

def resolve_playlist(con, name):
    rows = con.execute(
        "SELECT container_pid, name FROM container WHERE distinguished_kind=0 AND is_hidden=0 AND name=?",
        (name,)).fetchall()
    return rows  # [(container_pid, name), ...]

def track_meta(con, sync_id):
    """Current tags for a track, mapped to mlops.insert_track meta keys. For metadata-only edits."""
    row = con.execute("""
        SELECT ie.title, ia.item_artist, al.album, aa.album_artist, g.genre,
               ie.year, i.track_number, i.disc_number, ie.total_time_ms, ie.location,
               ie.comment, cp.composer
        FROM item_store s
        JOIN item i ON i.item_pid = s.item_pid
        LEFT JOIN item_extra ie ON ie.item_pid = s.item_pid
        LEFT JOIN item_artist ia ON ia.item_artist_pid = i.item_artist_pid
        LEFT JOIN album al ON al.album_pid = i.album_pid
        LEFT JOIN album_artist aa ON aa.album_artist_pid = i.album_artist_pid
        LEFT JOIN genre g ON g.genre_id = i.genre_id
        LEFT JOIN composer cp ON cp.composer_pid = i.composer_pid
        WHERE s.sync_id = ?""", (sync_id,)).fetchone()
    if not row: return None
    title, artist, album, album_artist, genre, year, trackno, discno, ttime, loc, comment, composer = row
    ext = (os.path.splitext(loc or "")[1].lower().lstrip("."))
    fmt = {"mp3": 301, "m4a": 502, "aac": 502, "alac": 601, "aif": 701, "aiff": 701}.get(ext, 301)
    meta = {"title": title or "", "artist": artist or "", "album": album or "",
            "album_artist": album_artist or "", "genre": genre or "",
            "year": int(year or 0), "track_number": int(trackno or 0),
            "disc_number": int(discno or 0), "total_time_ms": int(ttime or 0),
            "comment": comment or "", "composer": composer or "",
            "audio_format": fmt, "sample_rate": 44100.0}
    meta.update(EDITS.get(int(sync_id), {}))
    return meta

def playlist_full(con, container_pid):
    """Ordered track rows for one playlist (same columns as tracks())."""
    sql = """SELECT ie.title, ia.item_artist, al.album, aa.album_artist, g.genre,
                    ie.total_time_ms, s.sync_id, ie.year, i.track_number, i.disc_number,
                    cp.composer, ie.comment
             FROM container_item ci
             LEFT JOIN item i ON i.item_pid = ci.item_pid
             LEFT JOIN item_store s ON s.item_pid = ci.item_pid
             LEFT JOIN item_extra ie ON ie.item_pid = ci.item_pid
             LEFT JOIN item_artist ia ON ia.item_artist_pid = i.item_artist_pid
             LEFT JOIN album al ON al.album_pid = i.album_pid
             LEFT JOIN album_artist aa ON aa.album_artist_pid = i.album_artist_pid
             LEFT JOIN genre g ON g.genre_id = i.genre_id
             LEFT JOIN composer cp ON cp.composer_pid = i.composer_pid
             WHERE ci.container_pid = ? ORDER BY ci.position"""
    return con.execute(sql, (container_pid,)).fetchall()

def audio_path(con, sync_id):
    """Full on-device path to a track's audio file, or None."""
    row = con.execute("""SELECT bl.path, ie.location FROM item_store s
        JOIN item i ON i.item_pid = s.item_pid
        JOIN item_extra ie ON ie.item_pid = s.item_pid
        LEFT JOIN base_location bl ON bl.base_location_id = i.base_location_id
        WHERE s.sync_id = ?""", (int(sync_id),)).fetchone()
    if not row or not row[0] or not row[1]: return None
    return "/" + row[0].strip("/") + "/" + row[1]

async def _read(path):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    return await _aw(afc.get_file_contents(path))

def read_file(path):
    return conn.run(_read(path))

async def _read_to(paths, sink):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    for pth in paths:
        try:
            data = bytes(await _aw(afc.get_file_contents(pth)))
        except Exception:
            data = None
        sink(pth, data)

async def _read_head(path, n):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    h = await _aw(afc.fopen(path, "r"))
    try:
        return bytes(await _aw(afc.fread(h, n)))
    finally:
        try: await _aw(afc.fclose(h))
        except Exception: pass

async def _du(path):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    total = 0; stack = [path]
    while stack:
        d = stack.pop()
        try:
            names = [n for n in await _aw(afc.listdir(d)) if n not in (".", "..")]
        except Exception:
            continue
        for n in names:
            full = (d.rstrip("/") + "/" + n) if d != "/" else "/" + n
            try:
                st = await _aw(afc.stat(full))
                g = (lambda k: st.get(k) if isinstance(st, dict) else getattr(st, k, None))
                if str(g("st_ifmt")) == "S_IFDIR":
                    stack.append(full)
                else:
                    total += int(g("st_size") or 0)
            except Exception:
                pass
    return total

async def _pull_files(remote_dir, names):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    d = tempfile.mkdtemp(prefix="isync-pdb-")
    for name in names:
        try:
            data = await _aw(afc.get_file_contents(f"{remote_dir}/{name}"))
            with open(os.path.join(d, name), "wb") as f: f.write(bytes(data))
        except Exception:
            if name == names[0]: raise
    return os.path.join(d, names[0])

def pull_photos_db():
    """Pull Photos.sqlite (+wal/shm) from the device so we can sum asset sizes (iMazing-style)."""
    return conn.run(_pull_files("/PhotoData", ["Photos.sqlite", "Photos.sqlite-wal", "Photos.sqlite-shm"]))

def du(path):
    """Recursive on-device folder size over one AFC connection."""
    return conn.run(_du(path))

def read_head(path, n=1_500_000):
    """Read the first n bytes of an on-device file (for cheap ID3 cover extraction)."""
    return conn.run(_read_head(path, n))

def read_to(paths, sink):
    """Read many on-device files over ONE AFC connection, calling sink(path, bytes|None) per
    file. Much faster than read_file per file (which opens a fresh connection each call)."""
    conn.run(_read_to(paths, sink))

PHOTO_EXT = {".jpg",".jpeg",".png",".heic",".heif",".gif",".webp",".tif",".tiff",
             ".mov",".mp4",".m4v",".avi"}
async def _photos(limit=5000):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    out = []
    async def ls(d):
        try: return [n for n in await _aw(afc.listdir(d)) if n not in (".","..")]
        except Exception: return []
    for sub in await ls("/DCIM"):
        base = "/DCIM/" + sub
        for name in await ls(base):
            ext = os.path.splitext(name)[1].lower()
            if ext not in PHOTO_EXT: continue
            path = base + "/" + name
            size = 0; mtime = None
            try:
                st = await _aw(afc.stat(path))
                g = (lambda k: st.get(k) if isinstance(st, dict) else getattr(st, k, None))
                size = int(g("st_size") or 0)
                mt = g("st_mtime")
                mtime = str(mt) if mt is not None else None
            except Exception: pass
            kind = "video" if ext in (".mov",".mp4",".m4v",".avi") else "photo"
            out.append({"path": path, "name": name, "size": size, "mtime": mtime, "kind": kind})
            if len(out) >= limit:
                out.sort(key=lambda e: e.get("mtime") or "", reverse=True); return out
    out.sort(key=lambda e: e.get("mtime") or "", reverse=True); return out

def photos(limit=5000):
    return conn.run(_photos(limit))

async def _list_dir(path):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    try:
        names = [n for n in await _aw(afc.listdir(path)) if n not in (".", "..")]
    except Exception as e:
        return {"error": str(e), "entries": []}
    out = []
    for n in names:
        full = (path.rstrip("/") + "/" + n) if path != "/" else "/" + n
        is_dir, size, mtime = False, 0, None
        try:
            st = await _aw(afc.stat(full))
            g = (lambda k: st.get(k) if isinstance(st, dict) else getattr(st, k, None))
            ifmt = g("st_ifmt"); size = int(g("st_size") or 0); mt = g("st_mtime")
            is_dir = (str(ifmt) == "S_IFDIR")
            mtime = str(mt) if mt is not None else None
        except Exception:
            pass
        out.append({"name": n, "dir": is_dir, "size": size, "mtime": mtime})
    out.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {"entries": out}

def list_dir(path="/"):
    return conn.run(_list_dir(path))

async def _rm(path):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    await _aw(afc.rm(path))

def afc_rm(path):
    return conn.run(_rm(path))

async def _write(path, data):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    await _aw(afc.set_file_contents(path, data))
    back = await _aw(afc.get_file_contents(path))
    return len(bytes(back))

def write_file(path, data):
    """Overwrite an on-device file in place via AFC. Returns bytes written (read-back)."""
    return conn.run(_write(path, data))

async def _stat(path):
    ld = await _aw(conn.make()); afc = AfcService(ld)
    return await _aw(afc.stat(path))

def file_stat(path):
    """On-device file timestamps (best-effort)."""
    try:
        st = conn.run(_stat(path))
    except Exception:
        return {}
    out = {}
    def g(k): return st.get(k) if isinstance(st, dict) else getattr(st, k, None)
    for src, dst in (("st_mtime", "date_modified"), ("st_birthtime", "date_created")):
        v = g(src)
        if v is not None: out[dst] = str(v)
    return out
