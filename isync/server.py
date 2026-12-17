"""Local HTTP sidecar: wraps the proven engine so the desktop UI can call it.
Stdlib only. Binds 127.0.0.1 on an OS-chosen port, prints 'PORT <n>' to stdout for
the Tauri shell to read. All work by id (the UI already holds ids from the library list);
name resolution stays in the CLI. Phone must be attached (runs on the Mac)."""
import json, sys, traceback, re, os, subprocess, base64, tempfile, urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import library, mlops, atc, conn, device, audio, music, backups, storage, apps, tools, console, sysdiagnose, ringtones
from . import profiles, data_export, spyware, plat
from . import mcp as mcpmod
import threading, shutil

_META2ROW = {"track_number": "track", "disc_number": "disc"}

def _row(r):
    ti, ar, al, aa, ge, dur, sid, yr, trk, dsc, cmp_, cmt = r
    d = {"title": ti or "", "artist": ar or "", "album": al or "", "album_artist": aa or "",
         "genre": ge or "", "dur": int(dur or 0), "sync_id": (str(sid) if sid is not None else None),
         "year": (int(yr) if yr else ""), "track": (int(trk) if trk else ""),
         "disc": (int(dsc) if dsc else ""), "composer": cmp_ or "", "comment": cmt or ""}
    if sid is not None:
        for k, v in library.EDITS.get(int(sid), {}).items():
            d[_META2ROW.get(k, k)] = v if v != 0 or k not in ("year","track_number","disc_number") else ""
    return d

def _library(q=None):
    con = library.connect()
    try:
        pls = [{"id": str(cpid), "name": name, "count": n}
               for cpid, name, n in library.playlists(con, q)]
        trs = [_row(r) for r in library.tracks(con, q, limit=20000)]
        return {"playlists": pls, "tracks": trs}
    finally:
        con.close()

def _track_meta(sync_id):
    con = library.connect()
    try:
        m = library.track_meta(con, int(sync_id))
        if m is None: raise ValueError("track not found")
        return m
    finally:
        con.close()

def _tag(sync_id, changes, commit):
    con = library.connect()
    try:
        meta = library.track_meta(con, int(sync_id))
    finally:
        con.close()
    if meta is None: raise ValueError("track not found")
    bad = set(changes) - mlops_TAG_KEYS()
    if bad: raise ValueError(f"not editable: {', '.join(sorted(bad))}")
    for k in ("year", "track_number", "disc_number"):
        if k in changes and changes[k] != "": changes[k] = int(changes[k])
    applied = {k: v for k, v in changes.items() if v != ""}
    meta.update(applied)
    r = atc.run_sync(mlops.insert_track(int(sync_id), meta), commit=commit)
    library.note_edits(int(sync_id), applied); return r

def mlops_TAG_KEYS():
    from .music import TAG_KEYS
    return TAG_KEYS

def _tag_bulk(sync_ids, changes, commit):
    con = library.connect()
    ops = []
    try:
        for sid in sync_ids:
            meta = library.track_meta(con, int(sid))
            if meta is None: continue
            c = dict(changes)
            for k in ("year", "track_number", "disc_number"):
                if k in c and c[k] != "":
                    try: c[k] = int(c[k])
                    except Exception: pass
            applied = {k: v for k, v in c.items() if v != ""}
            meta.update(applied)
            ops.append((int(sid), applied, mlops.insert_track(int(sid), meta)))
    finally:
        con.close()
    if not ops: return {"ok": True, "applied": 0}
    r = atc.run_sync([o[2] for o in ops], commit=commit)
    for sid, applied, _ in ops: library.note_edits(sid, applied)
    r["applied"] = len(ops)
    return r

def _apply_edits(edits, commit):
    """Generic per-track field writer for undo/redo. edits: [{sync_id, field, value}].
    Groups by track, loads current meta (preserves unchanged fields), writes one op per track."""
    by = {}
    for e in edits:
        by.setdefault(str(e["sync_id"]), {})[e["field"]] = e.get("value", "")
    con = library.connect()
    ops = []
    try:
        for sid, fields in by.items():
            meta = library.track_meta(con, int(sid))
            if meta is None: continue
            clean = {}
            for k, v in fields.items():
                if k in ("year", "track_number", "disc_number"):
                    try: v = int(v) if str(v) != "" else 0
                    except Exception: v = 0
                meta[k] = v; clean[k] = v
            ops.append((int(sid), clean, mlops.insert_track(int(sid), meta)))
    finally:
        con.close()
    if not ops: return {"ok": True, "applied": 0}
    r = atc.run_sync([o[2] for o in ops], commit=commit)
    for sid, clean, _ in ops: library.note_edits(sid, clean)
    r["applied"] = len(ops)
    return r

def _import(name, b64, commit=True):
    """Import a local audio file onto the phone. Receives the file bytes (base64) from the UI,
    writes a temp copy, and runs the ATC add_track upload. commit=True does the real device write."""
    raw = base64.b64decode(b64)
    ext = os.path.splitext(name)[1] or ".mp3"
    tf = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
    tf.write(raw); tf.close()
    try:
        r = music.add_track(tf.name, commit=commit)
    finally:
        try: os.unlink(tf.name)
        except OSError: pass
    library.invalidate()
    return {"ok": True, "title": r.get("title"), "pid": (str(r.get("pid")) if r.get("pid") else None)}

def _find_covers(artist, title, album):
    term = " ".join(x for x in [artist, (title or album)] if x).strip()
    if not term:
        return {"ok": True, "results": []}
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "song", "limit": 14})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "iSync"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode())
    except Exception as e:
        return {"ok": False, "error": str(e)}
    out, seen = [], set()
    for r in data.get("results", []):
        art = r.get("artworkUrl100") or ""
        if not art:
            continue
        hi = art.replace("100x100bb", "600x600bb")
        if hi in seen:
            continue
        seen.add(hi)
        out.append({"art": hi, "thumb": art, "title": r.get("trackName", ""),
                    "artist": r.get("artistName", ""), "album": r.get("collectionName", "")})
    return {"ok": True, "results": out}

def _set_cover_url(sync_id, url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "iSync"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
    except Exception as e:
        return {"ok": False, "error": f"download failed: {e}"}
    r = music.set_art(str(sync_id), data, commit=True)
    return {"ok": True, "cover_bytes": r.get("cover_bytes")}

def _photo_thumb(path, size=256):
    try:
        data = bytes(library.read_file(path))
    except Exception:
        return None
    if os.path.splitext(path)[1].lower() in (".mov",".mp4",".m4v",".avi"):
        return None  # no video frame extraction in v1
    from io import BytesIO
    try:
        from PIL import Image
        try:
            import pillow_heif; pillow_heif.register_heif_opener()
        except Exception:
            pass
        im = Image.open(BytesIO(data)); im.thumbnail((size, size))
        if im.mode not in ("RGB", "L"): im = im.convert("RGB")
        out = BytesIO(); im.save(out, "JPEG", quality=80)
        return out.getvalue()
    except Exception:
        return None

_V2THUMB = "/PhotoData/Thumbnails/V2"  # the phone's prebuilt per-asset JPEG thumbnail store

def _photo_thumbs(paths, size=256):
    """Return {path: dataURL|None}. Fast path: read the phone's own prebuilt JPEG thumbnail
    (Thumbnails/V2/<asset path>/5005.JPG) over ONE AFC connection and serve it as-is, no decode.
    Only assets missing a prebuilt thumbnail fall back to decoding the original."""
    import base64
    paths = list(paths or [])
    thumbpath = lambda p: _V2THUMB + p + "/5005.JPG"
    blobs = {}
    def sink(pth, data): blobs[pth] = data
    try: library.read_to([thumbpath(p) for p in paths], sink)
    except Exception: pass
    out, misses = {}, []
    for p in paths:
        d = blobs.get(thumbpath(p))
        if d:
            out[p] = "data:image/jpeg;base64," + base64.b64encode(bytes(d)).decode()
        else:
            out[p] = None; misses.append(p)
    if misses:
        out.update(_decode_thumbs(misses, size))
    return {"thumbs": out}

def _decode_thumbs(paths, size=256):
    """Fallback: pull originals over one AFC connection and decode (for assets the phone has no
    prebuilt thumbnail for). Returns {path: dataURL|None}."""
    import base64
    from io import BytesIO
    try:
        from PIL import Image
        try: import pillow_heif; pillow_heif.register_heif_opener()
        except Exception: pass
    except Exception:
        return {p: None for p in paths}
    blobs = {}
    def sink(pth, data): blobs[pth] = data
    try: library.read_to(list(paths), sink)
    except Exception: pass
    out = {}
    for p in paths:
        data = blobs.get(p)
        if not data or os.path.splitext(p)[1].lower() in (".mov", ".mp4", ".m4v", ".avi"):
            out[p] = None; continue
        jpg = None
        try:
            im = Image.open(BytesIO(bytes(data))); im.thumbnail((size, size))
            if im.mode not in ("RGB", "L"): im = im.convert("RGB")
            b = BytesIO(); im.save(b, "JPEG", quality=80); jpg = b.getvalue()
        except Exception:
            jpg = _sips_thumb(bytes(data), os.path.splitext(p)[1] or ".heic", size)
        out[p] = ("data:image/jpeg;base64," + base64.b64encode(jpg).decode()) if jpg else None
    return out

def _sips_thumb(data, ext, size=256):
    """Thumbnail with macOS's built-in `sips` (handles HEIC/HEIF without any Python decoder).
    Falls here when PIL (with pillow_heif, the HEIC decoder on every OS) can't read the format.
    macOS-only; returns None elsewhere."""
    if sys.platform != "darwin": return None
    import tempfile, subprocess
    fd = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    src = fd.name; out = src + ".jpg"
    try:
        fd.write(data); fd.close()
        r = subprocess.run(["sips", "-s", "format", "jpeg", "-Z", str(size), src, "--out", out],
                           capture_output=True, timeout=20)
        if r.returncode == 0 and os.path.exists(out):
            with open(out, "rb") as f: return f.read()
    except Exception:
        pass
    finally:
        for fp in (src, out):
            try: os.unlink(fp)
            except Exception: pass
    return None

# ---- activity log: what the engine is doing, so the UI shows it instead of a blind spinner ----
import time as _time, itertools as _itertools
_ACT = {}
_ACT_SEQ = _itertools.count(1)
_ACT_NAMES = {
    "/api/photos": "Loading photos",
    "/api/photo-library": "Reading Photos library", "/api/library": "Loading music library",
    "/api/ringtones": "Loading ringtones", "/api/playlist": "Loading playlist",
    "/api/device": "Reading device", "/api/apps": "Loading apps", "/api/files": "Loading files",
    "/api/profiles": "Loading profiles", "/api/backups": "Loading backups",
    "/api/photos-export": "Exporting photos", "/api/files-export": "Exporting files",
    "/api/music-export": "Exporting music", "/api/ringtone-add": "Adding ringtone",
    "/api/ringtone-remove": "Removing ringtone", "/api/ringtone-rename": "Renaming ringtone",
    "/api/backup-start": "Backing up", "/api/storage-compute": "Measuring storage",
    "/api/data-export": "Exporting data", "/api/spyware-scan": "Scanning for spyware",
    "/api/photo-thumbs": "Loading thumbnails",
}
def _act_name(path): return _ACT_NAMES.get(path)
def _act_start(name):
    aid = next(_ACT_SEQ)
    _ACT[aid] = {"id": aid, "name": name, "status": "running", "t0": _time.time(), "ms": None, "error": None}
    for k in sorted(k for k, v in _ACT.items() if v["status"] != "running")[:-20]:
        _ACT.pop(k, None)
    return aid
def _act_end(aid, error=None):
    a = _ACT.get(aid)
    if not a: return
    a["ms"] = int((_time.time() - a["t0"]) * 1000)
    a["status"] = "error" if error else "done"
    if error: a["error"] = str(error)[:200]
def _bg_jobs():
    """Long jobs that run on their own threads (outside the per-request _ACT wrapper) so the
    Status dot reflects them instead of reading quiet while a backup or library build is going."""
    jobs = []
    try:
        if backups.STATE.get("running"):
            jobs.append({"name": "Backing up", "started": backups.STATE.get("started")})
    except Exception: pass
    try:
        from . import photodb
        if photodb._PULL.get("building"):
            jobs.append({"name": "Building Photos library", "started": None})
    except Exception: pass
    try:
        if storage.STATE.get("running"):
            ph = storage.STATE.get("phase")
            jobs.append({"name": "Measuring storage" + (f" ({ph})" if ph else ""), "started": None})
    except Exception: pass
    return jobs

def _activity():
    now = _time.time(); rows = []
    bg = _bg_jobs()
    for j in bg:
        ms = int((now - j["started"]) * 1000) if j.get("started") else 0
        rows.append({"name": j["name"], "status": "running", "ms": ms, "error": None})
    for a in sorted(_ACT.values(), key=lambda x: x["id"], reverse=True):
        ms = a["ms"] if a["ms"] is not None else int((now - a["t0"]) * 1000)
        rows.append({"name": a["name"], "status": a["status"], "ms": ms, "error": a["error"]})
    return {"activity": rows, "running": len(bg) + sum(1 for a in _ACT.values() if a["status"] == "running")}

def _photos_export(paths, dest=None):
    folder = dest or os.path.expanduser("~/Downloads/iSync Photos")
    os.makedirs(folder, exist_ok=True)
    return _batch_pull([(p, os.path.basename(p)) for p in paths], folder)

def _files_export(paths, dest=None):
    folder = dest or os.path.expanduser("~/Downloads/iSync Files")
    os.makedirs(folder, exist_ok=True)
    return _batch_pull([(p, os.path.basename(p.rstrip("/"))) for p in paths], folder)

def _file_delete(path):
    try:
        library.afc_rm(path)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}

_THUMB_CACHE = {}  # sync_id -> jpeg thumb bytes, or b"" when no cheap cover

def _art_thumb(sync_id):
    if sync_id in _THUMB_CACHE:
        return _THUMB_CACHE[sync_id]
    con = library.connect()
    try:
        path = library.audio_path(con, int(sync_id))
    finally:
        con.close()
    thumb = b""
    if path and path.lower().endswith(".mp3"):
        try:
            from io import BytesIO
            from mutagen.id3 import ID3
            head = library.read_head(path, 1_500_000)
            tags = ID3(BytesIO(head)); apics = tags.getall("APIC")
            if apics:
                from PIL import Image
                im = Image.open(BytesIO(bytes(apics[0].data))); im.thumbnail((96, 96))
                if im.mode not in ("RGB", "L"): im = im.convert("RGB")
                o = BytesIO(); im.save(o, "JPEG", quality=78); thumb = o.getvalue()
        except Exception:
            thumb = b""
    if len(_THUMB_CACHE) > 8000:
        _THUMB_CACHE.clear()
    _THUMB_CACHE[sync_id] = thumb
    return thumb

def _music_size():
    con = library.connect()
    try:
        row = con.execute("SELECT COALESCE(SUM(file_size),0) FROM item_extra").fetchone()
        return {"bytes": int(row[0] or 0)}
    finally:
        con.close()

def _batch_pull(items, folder):
    """items: list of (device_path, target_name). Pull all over one AFC connection, write to
    folder (clobber-safe), drive _PROG, reveal in Finder."""
    out = []
    library._PROG.update(active=True, done=0, total=len(items))
    name_by_path = {}
    for p, n in items:
        name_by_path.setdefault(p, n)
    def sink(p, data):
        try:
            if data is None: return
            name = name_by_path.get(p, os.path.basename(p))
            fp = os.path.join(folder, name); k = 1
            while os.path.exists(fp):
                stem, ext = os.path.splitext(os.path.join(folder, name)); fp = f"{stem} ({k}){ext}"; k += 1
            with open(fp, "wb") as f: f.write(data)
            out.append(fp)
        finally:
            library._PROG["done"] += 1
    try:
        library.read_to([p for p, _ in items], sink)
    finally:
        library._PROG["active"] = False
    plat.reveal(folder)
    return {"ok": True, "exported": len(out), "folder": folder}

def _safe_name(s):
    s = re.sub(r'[\\/:*?"<>|]', "_", s or "").strip()
    return s or "track"

def _export(sync_ids, dest=None):
    """Copy selected tracks off the phone to a folder on this Mac (one AFC connection)."""
    folder = dest or os.path.expanduser("~/Downloads/iSync Export")
    os.makedirs(folder, exist_ok=True)
    con = library.connect()
    items = []  # (device_path, target_name)
    try:
        for sid in sync_ids:
            p = library.audio_path(con, int(sid))
            if not p: continue
            meta = library.track_meta(con, int(sid))
            ext = os.path.splitext(p)[1] or ".mp3"
            base = _safe_name(f"{meta['artist']} - {meta['title']}" if meta and meta.get('title') else os.path.splitext(os.path.basename(p))[0])
            items.append((p, base + ext))
    finally:
        con.close()
    return _batch_pull(items, folder)

_TEXT_FIELDS = {"title","artist","album","album_artist","composer","genre","comment"}

def _find_replace(fields, find, repl, sync_ids, scope_all, case_sensitive, preview, commit):
    fields = [f for f in fields if f in _TEXT_FIELDS]
    if not fields:
        return {"ok": False, "error": "no fields selected"}
    if not find:
        return {"ok": False, "error": "nothing to find"}
    con = library.connect()
    ops = []; changed = []
    try:
        if scope_all or not sync_ids:
            sync_ids = [r[0] for r in con.execute("SELECT sync_id FROM item_store")]
        pat = re.compile(re.escape(find), 0 if case_sensitive else re.IGNORECASE)
        for sid in sync_ids:
            meta = library.track_meta(con, int(sid))
            if meta is None: continue
            hit = False
            for f in fields:
                cur = str(meta.get(f, "") or "")
                new = pat.sub(repl, cur)
                if new != cur:
                    changed.append({"sync_id": str(sid), "field": f, "old": cur, "new": new})
                    meta[f] = new; hit = True
            if hit and not preview:
                ops.append(mlops.insert_track(int(sid), meta))
    finally:
        con.close()
    tracks = len({c["sync_id"] for c in changed})
    if preview:
        return {"ok": True, "fields": fields, "matches": len(changed), "tracks": tracks, "sample": changed[:300]}
    if not ops:
        return {"ok": True, "applied": 0}
    r = atc.run_sync(ops, commit=commit)
    for c in changed: library.note_edits(int(c["sync_id"]), {c["field"]: c["new"]})
    r["applied"] = len(ops); r["changed"] = changed[:300]; return r

def _delete_track(sync_id, commit):
    r = atc.run_sync(mlops.delete_track(int(sync_id)), commit=commit)
    library.invalidate(); return r

def _delete_playlist(container_pid, commit):
    r = atc.run_sync(mlops.delete_playlist(int(container_pid)), commit=commit)
    library.invalidate(); return r

def _playlist_set(container_pid, member_sync_ids, name, commit):
    members = [int(x) for x in member_sync_ids]
    r = atc.run_sync(mlops.update_playlist(int(container_pid), name, members), commit=commit)
    library.invalidate(); return r

CT = {"mp3":"audio/mpeg","m4a":"audio/mp4","aac":"audio/mp4","alac":"audio/mp4",
      "aif":"audio/aiff","aiff":"audio/aiff","wav":"audio/wav"}

_AUDIO_CACHE = {}  # sync_id -> (bytes, ctype); WebKit makes several Range requests per play

def _audio(sync_id):
    if sync_id in _AUDIO_CACHE:
        return _AUDIO_CACHE[sync_id]
    con = library.connect()
    try:
        path = library.audio_path(con, sync_id)
    finally:
        con.close()
    if not path: raise ValueError("file not found for track")
    import os
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    val = (library.read_file(path), CT.get(ext, "application/octet-stream"))
    if len(_AUDIO_CACHE) > 3: _AUDIO_CACHE.clear()
    _AUDIO_CACHE[sync_id] = val
    return val

def _props(sync_id):
    data, _ = _audio(sync_id)
    return audio.props_from_bytes(data)

def _fileinfo(sync_id):
    import os
    con = library.connect()
    try:
        row = con.execute("""SELECT bl.path, ie.location, ie.file_size FROM item_store s
            JOIN item i ON i.item_pid=s.item_pid JOIN item_extra ie ON ie.item_pid=s.item_pid
            LEFT JOIN base_location bl ON bl.base_location_id=i.base_location_id
            WHERE s.sync_id=?""", (int(sync_id),)).fetchone()
    finally:
        con.close()
    if not row: return {}
    name = row[1] or ""
    path = "/" + (row[0] or "").strip("/") + "/" + name
    out = {"file_name": name, "file_path": path, "extension": os.path.splitext(name)[1].lstrip("."),
           "file_size": row[2]}
    out.update(library.file_stat(path))
    return out

def _artwork(sync_id):
    data, _ = _audio(sync_id)          # reuses the audio cache (pulls the song once)
    return audio.cover_from_bytes(data)  # (cover_bytes|None, mime|None)

def _device():
    return device.info()

def _playlist(container_pid):
    con = library.connect()
    try:
        return {"tracks": [_row(r) for r in library.playlist_full(con, int(container_pid))]}
    finally:
        con.close()

def _mcp_info():
    """Connect-your-AI panel. The app registers the Desktop stdio entry itself on startup
    (config_json shows it); claude_cmd etc. are the HTTP form for CLI agents (Claude Code,
    Codex, OpenCode), which do support HTTP transport."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py = sys.executable
    script = os.path.join(root, "isync_mcp.py")
    url = f"http://127.0.0.1:{MCP_PORT}/mcp" if MCP_PORT else None
    entry = {"command": py, "args": [script],
             "env": {"ISYNC_NO_AUTOREGISTER": "1", "ISYNC_MCP_PORT": str(MCP_PORT or 19173)}}
    cfg = {"mcpServers": {"isync": entry}}
    return {"url": url,
            "registered": True,  # the app writes the Desktop stdio entry itself on startup
            "claude_cmd": f"claude mcp add --scope user --transport http isync {url}" if url else None,
            "codex_cmd": f"codex mcp add isync --url {url}" if url else None,
            "opencode_cmd": f"opencode mcp add isync --url {url}" if url else None,
            "python": py, "script": script, "root": root,
            "config_json": json.dumps(cfg, indent=2),
            "command_line": f"{py} {script}"}

def _photo_library(album=None):
    """iMazing-style Photos view from Photos.sqlite; falls back to the flat DCIM walk if the
    DB can't be pulled or parsed so Photos never goes blank."""
    try:
        from . import photodb
        a = int(album) if album not in (None, "", "null") else None
        r = photodb.library(album=a)
        # only pay for the flat DCIM walk if the DB truly failed (not while it is still building)
        if (not r.get("ok")) and (not r.get("building")) and not r.get("assets"):
            r["photos"] = library.photos()
        return r
    except Exception as e:
        return {"ok": False, "building": False, "error": str(e), "assets": [], "albums": [],
                "moments": {}, "photos": library.photos()}

def _devices():
    # mux False = Apple's device service is missing (Windows without Apple Devices / iTunes),
    # which the UI must tell apart from "no iPhone plugged in"
    if not device.mux_ok(): return {"devices": [], "mux": False}
    return {"devices": device.devices(), "mux": True}

def _connected():
    c = device.connected()
    return {"connected": c, "mux": c or device.mux_ok()}

ROUTES_GET = {"/api/progress": lambda p: dict(library._PROG),
              "/api/device": lambda p: _device(),
              "/api/device-full": lambda p: device.full_info(),
              "/api/battery": lambda p: tools.battery(),
              "/api/profiles": lambda p: profiles.list_profiles(),
              "/api/data-export-available": lambda p: data_export.available(),
              "/api/supervision": lambda p: profiles.supervision_status(),
              "/api/props": lambda p: _props(p["sync_id"][0]),
              "/api/fileinfo": lambda p: _fileinfo(p["sync_id"][0]),
              "/api/devices": lambda p: _devices(),
              "/api/connected": lambda p: _connected(),
              "/api/activity": lambda p: _activity(),
              "/api/playlist": lambda p: _playlist(p["cpid"][0]),
"/api/library": lambda p: _library(p.get("q", [None])[0]),
              "/api/track": lambda p: _track_meta(p["sync_id"][0]),
              "/api/find-covers": lambda p: _find_covers(p.get("artist",[""])[0], p.get("title",[""])[0], p.get("album",[""])[0]),
              "/api/photos": lambda p: {"photos": library.photos()},
              "/api/photo-library": lambda p: _photo_library(p.get("album",[None])[0]),
              "/api/files": lambda p: library.list_dir(p.get("path",["/"])[0]),
              "/api/music-size": lambda p: _music_size(),
              "/api/storage-breakdown": lambda p: storage.status(),
              "/api/apps": lambda p: {"apps": apps.list_apps(p.get("sizes",["1"])[0] != "0")},
              "/api/console": lambda p: console.tail(int(p.get("since",["0"])[0])),
              "/api/backup-status": lambda p: backups.status(),
              "/api/backup-encryption": lambda p: backups.encryption_status(),
              "/api/backup-list": lambda p: backups.existing(p.get("dest",[None])[0]),
              "/api/sysdiagnose-status": lambda p: sysdiagnose.status(),
              "/api/mcp-info": lambda p: _mcp_info(),
              "/api/ringtones": lambda p: ringtones.list_device()}

def _handle_post(path, body):
    if path == "/api/select":
        conn.set_device(body.get("udid")); library.invalidate(); return {"ok": True}
    if path == "/api/art-set":
        import base64
        return music.set_art(body["sync_id"], base64.b64decode(body["image"]), True)
    if path == "/api/art-remove":
        return music.remove_art(body["sync_id"], True)
    if path == "/api/tag-bulk":
        return _tag_bulk(body["sync_ids"], body.get("changes", {}), bool(body.get("commit")))
    if path == "/api/apply-edits":
        return _apply_edits(body.get("edits", []), bool(body.get("commit", True)))
    if path == "/api/export":
        return _export(body.get("sync_ids", []), body.get("dest"))
    if path == "/api/import":
        return _import(body.get("name", "track.mp3"), body.get("b64", ""))
    if path == "/api/ringtone-convert":
        return ringtones.convert(body.get("name", "ringtone"), body.get("b64", ""),
                                 body.get("start", 0), body.get("duration", 40))
    if path == "/api/ringtone-add":
        return ringtones.add(body.get("name", "ringtone"), body.get("b64", ""), title=body.get("title"))
    if path == "/api/ringtone-rename":
        return ringtones.rename(body.get("ident") or body.get("file") or body.get("guid"), body.get("name", ""))
    if path == "/api/ringtone-remove":
        return ringtones.remove(body.get("ident") or body.get("file") or body.get("guid"))
    if path == "/api/ringtone-export":
        names = body.get("names", [])
        return _batch_pull([(f"{ringtones.RING_DIR}/{n}", n) for n in names],
                           (os.makedirs(ringtones.OUT, exist_ok=True) or ringtones.OUT))
    if path == "/api/set-cover-url":
        return _set_cover_url(body["sync_id"], body["url"])
    if path == "/api/photo-thumbs":
        return _photo_thumbs(body.get("paths") or [])
    if path == "/api/photos-export":
        return _photos_export(body.get("paths", []), body.get("dest"))
    if path == "/api/files-export":
        return _files_export(body.get("paths", []), body.get("dest"))
    if path == "/api/file-delete":
        return _file_delete(body["path"])
    if path == "/api/backup-start":
        return backups.start(body.get("dest"))
    if path == "/api/backup-encryption":
        return backups.set_encryption(body.get("enable"), body.get("old",""), body.get("new",""))
    if path == "/api/storage-compute":
        return storage.start()
    if path == "/api/app-uninstall":
        return apps.uninstall(body["bundle"])
    if path == "/api/tool":
        act = body["action"]
        return {"restart": tools.restart, "shutdown": tools.shutdown,
                "export-info": tools.export_info, "export-ioreg": tools.export_ioreg,
                "export-processes": tools.export_processes,
                "export-crash": tools.export_crash_reports,
                "export-logs": tools.export_unified_logs,
                "export-sysdiagnose": sysdiagnose.start}[act]()
    if path == "/api/console-start":
        return console.start()
    if path == "/api/console-stop":
        return console.stop()
    if path == "/api/find-replace":
        return _find_replace(body.get("fields") or [], body.get("find", ""), body.get("replace", ""),
                             body.get("sync_ids"), bool(body.get("all")),
                             bool(body.get("case_sensitive")), bool(body.get("preview")),
                             bool(body.get("commit")))
    if path == "/api/tag":
        return _tag(body["sync_id"], body.get("changes", {}), bool(body.get("commit")))
    if path == "/api/delete-track":
        return _delete_track(body["sync_id"], bool(body.get("commit")))
    if path == "/api/delete-playlist":
        return _delete_playlist(body["container_pid"], bool(body.get("commit")))
    if path == "/api/playlist-add":
        con = library.connect()
        try:
            members = library.playlist_members(con, int(body["container_pid"]))
        finally:
            con.close()
        have = set(members)
        for s in body.get("sync_ids", []):
            if int(s) not in have: members.append(int(s)); have.add(int(s))
        r = atc.run_sync(mlops.update_playlist(int(body["container_pid"]), None, members), commit=True)
        library.invalidate(); r["count"] = len(members); return r
    if path == "/api/playlist-set":
        return _playlist_set(body["container_pid"], body.get("members", []),
                             body.get("name"), bool(body.get("commit")))
    if path == "/api/profile-remove":
        return profiles.remove_profile(body.get("identifier"))
    if path == "/api/data-export":
        return data_export.export(body.get("categories"), body.get("dest"))
    if path == "/api/spyware-scan":
        return spyware.scan(bool(body.get("refresh")))
    if path == "/api/device-rename":
        r = device.rename(body.get("name", "")); library.invalidate(); return r
    if path == "/api/playlist-create":
        r = music.create_playlist_run(body["name"], body.get("sync_ids", []), bool(body.get("commit", True)))
        library.invalidate(); return r
    raise ValueError(f"unknown route {path}")

MCP_PORT = None
_READ_ONLY = bool(os.environ.get("ISYNC_MCP_READ_ONLY"))
_MUTATING = {"/api/art-set","/api/art-remove","/api/set-cover-url","/api/tag","/api/tag-bulk",
             "/api/apply-edits","/api/delete-track","/api/delete-playlist","/api/playlist-add",
             "/api/playlist-set","/api/playlist-create","/api/import","/api/ringtone-add","/api/ringtone-remove","/api/ringtone-rename",
             "/api/file-delete","/api/app-uninstall","/api/device-rename","/api/profile-remove",
             "/api/backup-encryption"}

def _blocked_readonly(path, body):
    if not _READ_ONLY: return False
    if path in _MUTATING: return True
    if path == "/api/tool" and (body or {}).get("action") in ("restart", "shutdown"): return True
    return False

def _mcp_ensure_device():
    try:
        d = _device()
        if d and (d.get("DeviceName") or d.get("udid")):
            return
    except Exception:
        pass
    devs = device.devices() or []
    if devs:
        conn.set_device(devs[0].get("udid")); library.invalidate()

def _mcp_call(name, args):
    spec = mcpmod.BY_NAME.get(name)
    if not spec:
        raise ValueError("unknown tool: " + name)
    m, path, sp = spec
    if name == "isync_api":
        meth = (args.get("method") or "GET").upper(); pth = args["path"]
        if meth != "GET" and _blocked_readonly(pth, args.get("body")):
            raise ValueError("blocked: read-only mode")
        if pth not in ("/api/devices", "/api/select"):
            _mcp_ensure_device()
        if meth == "GET":
            q = {k: [str(v)] for k, v in (args.get("query") or {}).items()}
            fn = ROUTES_GET.get(pth)
            if not fn: raise ValueError("unknown route " + pth)
            return fn(q)
        return _handle_post(pth, args.get("body") or {})
    if _blocked_readonly(path, args):
        raise ValueError("blocked: read-only mode (unset ISYNC_MCP_READ_ONLY to allow changes)")
    if path not in ("/api/devices", "/api/select"):
        _mcp_ensure_device()
    query, body = {}, None
    for k in sp.get("q", []):
        if args.get(k) is not None: query[k] = args[k]
    bkeys = sp.get("b", []) + sp.get("arr", [])
    if sp.get("raw"):
        body = {k: v for k, v in args.items() if k != "_"}
        if isinstance(args.get("_"), dict): body.update(args["_"])
    elif bkeys:
        body = {k: args[k] for k in bkeys if args.get(k) is not None}
    if "file" in sp:
        arg, key = sp["file"]
        with open(args[arg], "rb") as f:
            data = f.read()
        body = body or {}
        body[key] = base64.b64encode(data).decode(); body["name"] = os.path.basename(args[arg])
    if m == "GET":
        fn = ROUTES_GET.get(path)
        if not fn: raise ValueError("unknown route " + path)
        return fn({k: [str(v)] for k, v in query.items()})
    return _handle_post(path, body if body is not None else {})

def _mcp_rpc(msg):
    """Return a JSON-RPC response dict, or None for notifications (no reply)."""
    mid = msg.get("id"); method = msg.get("method")
    if method == "initialize":
        pv = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": pv,
                "capabilities": {"tools": {}}, "serverInfo": {"name": "isync", "version": "1.0"}}}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": mcpmod.TOOL_SCHEMAS}}
    if method == "tools/call":
        pr = msg.get("params") or {}
        try:
            res = _mcp_call(pr.get("name"), pr.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": json.dumps(res, default=str)[:200000]}]}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "error: " + str(e)}], "isError": True}}
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
    return None

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _check_origin(self):
        """Allow native clients (no Origin) and the app; reject web-page origins so a site in the
        user\'s browser can\'t drive the device (localhost CSRF / DNS-rebind)."""
        from urllib.parse import urlparse as _up
        o = self.headers.get("Origin")
        if o and o[:4].lower() == "http":
            host = (_up(o).hostname or "").lower()
            # loopback + the reserved .localhost TLD (Tauri uses http://tauri.localhost on Win/Linux)
            if host not in ("127.0.0.1", "localhost", "::1") and not host.endswith(".localhost"):
                self._allow = "null"; return False
        self._allow = o or "*"
        return True
    def _send(self, code, obj):
        data = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null"))
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.end_headers()
        self.wfile.write(data)
    def do_OPTIONS(self):
        if not self._check_origin(): return self._send(403, {"error": "forbidden origin"})
        self._send(204, {})
    def _send_media(self, data, ctype, rng):
        total = len(data)
        try:
            if rng and rng.startswith("bytes="):
                se = rng.split("=", 1)[1].split("-")
                start = int(se[0]) if se[0] else 0
                end = int(se[1]) if len(se) > 1 and se[1] else total - 1
                end = min(end, total - 1); start = min(start, end)
                chunk = data[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null"))
                self.end_headers(); self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(total))
                self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null"))
                self.end_headers(); self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # WebKit closes media connections early; ignore
    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        if not self._check_origin(): return self._send(403, {"error": "forbidden origin"})
        u = urlparse(self.path)
        if u.path == "/api/artwork":
            try:
                cover, mime = _artwork(parse_qs(u.query)["sync_id"][0])
                if not cover:
                    self.send_response(204); self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null")); self.end_headers(); return
                return self._send_media(cover, mime, None)
            except Exception as e:
                traceback.print_exc(); return self._send(500, {"error": str(e)})
        if u.path == "/api/audio":
            try:
                data, ctype = _audio(parse_qs(u.query)["sync_id"][0])
                return self._send_media(data, ctype, self.headers.get("Range"))
            except Exception as e:
                traceback.print_exc(); return self._send(500, {"error": str(e)})
        if u.path == "/api/art-thumb":
            try:
                th = _art_thumb(parse_qs(u.query)["sync_id"][0])
                if not th:
                    self.send_response(204); self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null")); self.end_headers(); return
                return self._send_media(th, "image/jpeg", None)
            except Exception as e:
                traceback.print_exc(); return self._send(500, {"error": str(e)})
        if u.path == "/api/photo-thumb":
            try:
                th = _photo_thumb(parse_qs(u.query)["path"][0])
                if not th:
                    self.send_response(204); self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null")); self.end_headers(); return
                return self._send_media(th, "image/jpeg", None)
            except Exception as e:
                traceback.print_exc(); return self._send(500, {"error": str(e)})
        if u.path == "/api/photo-full":
            try:
                pth = parse_qs(u.query)["path"][0]
                data = bytes(library.read_file(pth)); low = pth.lower()
                ctype = "image/jpeg" if low.endswith((".jpg",".jpeg")) else ("image/png" if low.endswith(".png") else "application/octet-stream")
                return self._send_media(data, ctype, self.headers.get("Range"))
            except Exception as e:
                traceback.print_exc(); return self._send(500, {"error": str(e)})
        if u.path == "/mcp":
            return self._send(405, {"error": "use POST for MCP"})
        try:
            fn = ROUTES_GET.get(u.path)
            if not fn: return self._send(404, {"error": "not found"})
            name = _act_name(u.path); aid = _act_start(name) if name else None
            try:
                res = fn(parse_qs(u.query))
            except Exception as e:
                if aid: _act_end(aid, e)
                raise
            if aid: _act_end(aid)
            self._send(200, res)
        except Exception as e:
            traceback.print_exc(); self._send(500, {"error": str(e)})
    def do_POST(self):
        from urllib.parse import urlparse
        if not self._check_origin(): return self._send(403, {"error": "forbidden origin"})
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) or b"{}"
        path = urlparse(self.path).path
        if path == "/mcp":
            try:
                msg = json.loads(raw)
            except Exception:
                return self._send(400, {"error": "bad json"})
            resp = _mcp_rpc(msg)
            if resp is None:
                self.send_response(202); self.send_header("Access-Control-Allow-Origin", getattr(self, "_allow", "null")); self.end_headers(); return
            return self._send(200, resp)
        body = json.loads(raw)
        if _blocked_readonly(path, body):
            return self._send(403, {"error": "read-only mode (ISYNC_MCP_READ_ONLY is set)"})
        name = _act_name(path); aid = _act_start(name) if name else None
        try:
            res = _handle_post(path, body)
            if aid: _act_end(aid)
            self._send(200, res)
        except Exception as e:
            if aid: _act_end(aid, e)
            traceback.print_exc(); self._send(500, {"error": str(e)})

def _register_desktop(port):
    """Upsert iSync into the Claude desktop app's MCP config, the registry the remote-devices
    bridge reads (so tools appear live, no new chat, same as PS5Upload). HTTP entry points at
    this running engine's MCP server, so no second engine is spawned. Best-effort."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py = sys.executable
    script = os.path.join(root, "isync_mcp.py")
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "Library/Application Support/Claude/claude_desktop_config.json"),  # macOS
        os.path.join(home, ".config/Claude/claude_desktop_config.json"),                       # linux
        os.path.join(os.environ.get("APPDATA", ""), "Claude", "claude_desktop_config.json"),   # windows
    ]
    target = next((c for c in candidates if os.path.isdir(os.path.dirname(c))), candidates[0])
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        cfg = {}
        if os.path.exists(target):
            try: cfg = json.load(open(target, encoding="utf-8"))
            except Exception: cfg = {}
        existed = os.path.exists(target)
        servers = cfg.setdefault("mcpServers", {})
        # Claude Desktop loads stdio (command/args) servers, not raw {"type":"http"} entries
        # (that is how ps5upload is registered). isync_mcp.py bridges stdio -> the running engine.
        want = {"command": py, "args": [script], "env": {"ISYNC_NO_AUTOREGISTER": "1",
                "ISYNC_MCP_PORT": str(port)}}
        changed = servers.get("isync") != want
        if changed:
            servers["isync"] = want
            tmp = target + ".isync.tmp"
            json.dump(cfg, open(tmp, "w"), indent=2)
            os.replace(tmp, target)
        return {"target": target, "existed": existed, "changed": changed,
                "other_servers": [k for k in servers if k != "isync"]}
    except Exception as e:
        return {"target": target, "error": str(e)}

def _autoregister(port):
    """Register this engine's HTTP MCP with any installed agent CLIs, so the user doesn't run
    a command (same idea as the PS5Upload connect flow). Best-effort and idempotent; skipped
    when spawned by the stdio fallback."""
    if os.environ.get("ISYNC_NO_AUTOREGISTER"):
        return
    url = f"http://127.0.0.1:{port}/mcp"
    agents = [
        ("claude", [["claude","mcp","remove","isync"],
                    ["claude","mcp","add","--scope","user","--transport","http","isync",url]]),
        ("codex",  [["codex","mcp","remove","isync"],
                    ["codex","mcp","add","isync","--url",url]]),
        ("opencode",[["opencode","mcp","remove","isync"],
                    ["opencode","mcp","add","isync","--url",url]]),
    ]
    found = []
    for name, cmds in agents:
        if not shutil.which(name):
            continue
        # idempotent: skip if already registered with this exact URL (avoids churning the config
        # and the "add fails because it exists" false negative every boot)
        try:
            g = subprocess.run([name, "mcp", "get", "isync"], capture_output=True, timeout=20, text=True)
            if g.returncode == 0 and url in (g.stdout or ""):
                found.append({"agent": name, "added": True, "existing": True}); continue
        except Exception:
            pass
        ok = False
        for i, c in enumerate(cmds):  # remove (stale) then add; last command's rc decides
            try:
                r = subprocess.run(c, capture_output=True, timeout=20, text=True)
                if i == len(cmds) - 1: ok = (r.returncode == 0)
            except Exception:
                pass
        found.append({"agent": name, "added": ok})
    desktop = _register_desktop(port)
    try:
        import datetime
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        status = {"when": datetime.datetime.now().isoformat(timespec="seconds"),
                  "mcp_url": f"http://127.0.0.1:{port}/mcp", "cli_agents": found,
                  "claude_desktop": desktop}
        json.dump(status, open(os.path.join(root, "mcp-register-status.json"), "w"), indent=2)
    except Exception:
        pass

def _serve_mcp():
    global MCP_PORT
    want = int(os.environ.get("ISYNC_MCP_PORT", "19173"))
    for port in (want, 0):
        try:
            s = ThreadingHTTPServer(("127.0.0.1", port), H)
        except OSError:
            continue
        MCP_PORT = s.server_address[1]
        print(f"MCP_PORT {MCP_PORT}", flush=True)
        threading.Thread(target=_autoregister, args=(MCP_PORT,), daemon=True).start()
        s.serve_forever(); return

def _watch_parent():
    """Exit when the app that started us is gone. The desktop shell passes its pid; a closed,
    crashed or force-quit iSync then never leaves an engine behind holding the phone."""
    try: pid = int(os.environ.get("ISYNC_PARENT_PID") or 0)
    except ValueError: pid = 0
    if not pid: return
    def loop():
        while plat.pid_alive(pid): _time.sleep(2)
        os._exit(0)
    threading.Thread(target=loop, daemon=True).start()

def main():
    _watch_parent()
    threading.Thread(target=_serve_mcp, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    print(f"PORT {srv.server_address[1]}", flush=True)
    srv.serve_forever()

if __name__ == "__main__":
    main()
