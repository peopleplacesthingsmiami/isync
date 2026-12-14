"""Music write operations over the AirTraffic session (atc.py). All metadata-only for now
(playlist create/rename/membership/delete, track delete). insert_track (audio) is pending the
Airlock asset exchange. Default is probe mode (no changes); pass commit=True to apply."""
import json, os, re, random, tempfile
from . import mlops, atc, audio, library

def _run(op, commit):
    return atc.run_sync(op, commit=commit)

def delete_playlist(pid, commit=False): return _run(mlops.delete_playlist(int(pid)), commit)
def delete_track(pid, commit=False):    return _run(mlops.delete_track(int(pid)), commit)
def create_playlist(name, members=(), commit=False): return _run(mlops.insert_playlist(None, name, members), commit)
def rename_playlist(pid, name, members, commit=False): return _run(mlops.update_playlist(int(pid), name, members), commit)
def set_members(pid, members, commit=False): return _run(mlops.update_playlist(int(pid), None, members), commit)

def report(result):
    mode = "COMMITTED" if result.get("committed") else "probe (nothing applied)"
    print(f"[{mode}] {result['op']} pid={result.get('pid')} "
          f"anchor={result['media_anchor']} revision={result['revision']} "
          f"plist={result['plist_bytes']}B cig={result['cig_hex']}")
    print("messages:", " -> ".join(m for m in result.get("messages", []) if m))
    if result.get("title"):
        print(f"track: {result['title']!r} pid={result['pid']} -> {result.get('perm_path')}")
    if result.get("sync_finished") is not None:
        print("SyncFinished:", result["sync_finished"])


def _new_pid():
    v = random.getrandbits(64)
    return v - (1 << 64) if v >= (1 << 63) else v

def _resolve(path):
    p = os.path.expanduser(path)
    if os.path.exists(p): return p
    alt = os.path.expanduser(re.sub(r"\\(.)", r"\1", path))  # drop stray shell-escape backslashes
    if os.path.exists(alt): return alt
    raise SystemExit(f"file not found: {path}")

def add_track(path, commit=False):
    path = _resolve(path)
    meta, dev_ext, cover = audio.extract(path)
    pid = _new_pid()
    asset = {"pid": pid, "src": path, "dev_ext": dev_ext,
             "perm_path": atc.perm_path(dev_ext)}
    if cover:
        meta["artwork_checksum"] = len(cover) + (17 if dev_ext == "m4a" else 1)
        meta["artwork_cache_id"] = random.randint(1, 2**31 - 1)
        asset["cover"] = cover
    op = mlops.insert_track(pid, meta)
    r = atc.run_sync(op, commit=commit, asset=asset)
    r["pid"] = pid; r["title"] = meta["title"]; r["perm_path"] = asset["perm_path"]
    return r

def create_playlist_run(name, members=(), commit=False):
    return _run(mlops.insert_playlist(_new_pid(), name, members), commit)


AUDIO_EXTS = (".mp3", ".m4a", ".mp4", ".aac")
CHUNK = 50  # tracks per sync session

def _prep_track(path):
    meta, dev_ext, cover = audio.extract(path)
    pid = _new_pid()
    asset = {"pid": pid, "src": path, "dev_ext": dev_ext, "perm_path": atc.perm_path(dev_ext)}
    if cover:
        meta["artwork_checksum"] = len(cover) + (17 if dev_ext == "m4a" else 1)
        meta["artwork_cache_id"] = random.randint(1, 2**31 - 1)
        asset["cover"] = cover
    return mlops.insert_track(pid, meta), asset, meta["title"]

def add_tracks(paths, commit=False):
    paths = [_resolve(p) for p in paths]
    out = []
    for i in range(0, len(paths), CHUNK):
        chunk = paths[i:i + CHUNK]
        ops, assets, titles = [], {}, []
        for path in chunk:
            op, asset, title = _prep_track(path)
            ops.append(op); assets[asset["pid"]] = asset; titles.append(title)
        r = atc.run_sync(ops, commit=commit, assets=assets)
        r["titles"] = titles
        out.append(r)
    return out

def add_folder(folder, commit=False):
    folder = _resolve(folder)
    paths = []
    for root, _, files in os.walk(folder):
        for f in sorted(files):
            if f.lower().endswith(AUDIO_EXTS) and not f.startswith("."):
                paths.append(os.path.join(root, f))
    if not paths:
        raise SystemExit(f"no audio files (mp3/m4a) under {folder}")
    print(f"found {len(paths)} track(s)")
    return add_tracks(paths, commit)

def report_batch(results):
    total = sum(len(r.get("titles", [])) for r in results)
    mode = "COMMITTED" if results and results[0].get("committed") else "probe (nothing applied)"
    print(f"[{mode}] {total} track(s) across {len(results)} session(s)")
    for r in results:
        print(f"  session: {len(r.get('titles', []))} tracks, anchor={r['media_anchor']}, "
              f"{'SyncFinished' if r.get('committed') else 'signed'}")
        for ti in r.get("titles", []): print(f"      - {ti}")


def list_library(query=None):
    con = library.connect()
    pls = library.playlists(con, query)
    print(f"== playlists ({len(pls)}) ==")
    for cpid, name, n in pls:
        print(f"  [{n:>4}] {name}   (id {cpid})")
    trs = library.tracks(con, query, limit=100)
    print(f"\n== tracks{' matching '+repr(query) if query else ''} (showing {len(trs)}) ==")
    for title, sid in trs:
        print(f"  {title}   (sync_id {sid})")
    con.close()

def _one(rows, kind, name):
    if not rows: raise SystemExit(f"no {kind} named {name!r} on the phone.")
    if len(rows) > 1:
        print(f"multiple {kind}s named {name!r}:")
        for r in rows: print("   ", r)
        raise SystemExit("be more specific or use the id command.")
    return rows[0]

def rm_track(title, commit=False):
    con = library.connect()
    title_, sid = _one(library.resolve_track(con, title), "track", title); con.close()
    print(f"deleting track {title_!r} (sync_id {sid})")
    return _run(mlops.delete_track(int(sid)), commit)

def rm_playlist(name, commit=False):
    con = library.connect()
    cpid, name_ = _one(library.resolve_playlist(con, name), "playlist", name); con.close()
    print(f"deleting playlist {name_!r} (id {cpid})")
    return _run(mlops.delete_playlist(int(cpid)), commit)

def playlist_add(playlist, titles, commit=False):
    con = library.connect()
    cpid, pname = _one(library.resolve_playlist(con, playlist), "playlist", playlist)
    members = library.playlist_members(con, cpid)
    add_ids = []
    for ti in titles:
        _, sid = _one(library.resolve_track(con, ti), "track", ti)
        add_ids.append(int(sid))
    con.close()
    new_members = members + [i for i in add_ids if i not in members]
    print(f"playlist {pname!r} (id {cpid}): {len(members)} -> {len(new_members)} tracks")
    return _run(mlops.update_playlist(int(cpid), None, new_members), commit)


TAG_KEYS = {"title","artist","album","album_artist","composer","genre","comment","year","track_number","disc_number"}

def update_track(title, changes, commit=False):
    """Edit tags on a track already on the phone (metadata-only upsert, no file re-upload)."""
    con = library.connect()
    title_, sid = _one(library.resolve_track(con, title), "track", title)
    meta = library.track_meta(con, int(sid)); con.close()
    if meta is None: raise SystemExit(f"could not read current tags for {title!r}")
    bad = set(changes) - TAG_KEYS
    if bad: raise SystemExit(f"not editable: {', '.join(sorted(bad))}. editable: {', '.join(sorted(TAG_KEYS))}")
    for k in ("year","track_number","disc_number"):
        if k in changes: changes[k] = int(changes[k])
    before = {k: meta.get(k) for k in changes}
    meta.update(changes)
    print(f"track {title_!r} (sync_id {sid})")
    for k in changes: print(f"   {k}: {before[k]!r} -> {changes[k]!r}")
    op = mlops.insert_track(int(sid), meta)
    return _run(op, commit)  # no asset -> manifest declined



def _fit_cover(data, max_side=800, quality=88):
    """Downscale art to fit max_side x max_side and re-encode as optimized JPEG (small + sharp).
    Returns original bytes if Pillow isn't installed or the image can't be read."""
    try:
        import io
        from PIL import Image, ImageOps
    except ImportError:
        return data, False
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((max_side, max_side), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=quality, optimize=True, progressive=True)
        res = out.getvalue()
        return (res, True) if len(res) < len(data) else (data, True)
    except Exception:
        return data, False

def set_art(sync_id, cover, commit=False):
    """Replace a track's embedded-style artwork via sync (art-only asset, no audio re-upload)."""
    con = library.connect()
    try:
        meta = library.track_meta(con, int(sync_id))
        row = con.execute("SELECT ie.location FROM item_store s JOIN item_extra ie ON ie.item_pid=s.item_pid WHERE s.sync_id=?", (int(sync_id),)).fetchone()
    finally:
        con.close()
    if meta is None: raise SystemExit("track not found")
    ext = (os.path.splitext(row[0] or "")[1].lower().lstrip(".")) if row and row[0] else "mp3"
    cover, _resized = _fit_cover(cover)
    meta["artwork_checksum"] = len(cover) + (17 if ext == "m4a" else 1)
    meta["artwork_cache_id"] = random.randint(1, 2**31 - 1)
    op = mlops.insert_track(int(sync_id), meta)
    r = atc.run_sync(op, commit=commit, asset={"pid": int(sync_id), "cover": cover})
    library.invalidate(); r["cover_bytes"] = len(cover); r["resized"] = bool(_resized); return r

def remove_art(sync_id, commit=False):
    """Remove a track's embedded artwork. The device always re-derives art from the audio
    file, so clearing the artwork slot alone just re-reads the same cover. Strip the cover
    from the file and overwrite it in place over AFC (same path -> keeps sync_id and playlist
    membership), then poke the artwork slot with a changed checksum so the device re-derives
    from the now-stripped file and finds no art."""
    con = library.connect()
    try:
        dev = library.audio_path(con, int(sync_id))
        meta = library.track_meta(con, int(sync_id))
    finally:
        con.close()
    if not dev or meta is None:
        raise SystemExit("track not found")
    ext = "m4a" if os.path.splitext(dev)[1].lower().lstrip(".") in ("m4a", "mp4", "aac") else "mp3"
    data = bytes(library.read_file(dev))
    tf = tempfile.NamedTemporaryFile(suffix="." + ext, delete=False)
    tf.write(data); tf.close()
    try:
        had = audio.strip_cover_file(tf.name)
        with open(tf.name, "rb") as f: stripped = f.read()
    finally:
        try: os.unlink(tf.name)
        except OSError: pass
    if had and commit:
        wrote = library.write_file(dev, stripped)   # overwrite in place, art removed
        if wrote != len(stripped):
            raise SystemExit(f"AFC write-back mismatch ({wrote} != {len(stripped)})")
    # always poke so the device re-derives art from the (now art-free) file and clears any
    # stale token, even when the file was already stripped by a prior run.
    meta["artwork_checksum"] = 17 if ext == "m4a" else 1   # changed -> force re-derive from file
    meta["artwork_cache_id"] = 0
    op = mlops.insert_track(int(sync_id), meta)
    r = atc.run_sync(op, commit=commit, asset={"pid": int(sync_id), "cover": b""})
    r["had_cover"] = had; r["orig_bytes"] = len(data); r["stripped_bytes"] = len(stripped)
    library.invalidate(); return r

def add(*_a, **_k):
    raise SystemExit("use the music-* subcommands (create/rename/delete playlist, delete track).")
