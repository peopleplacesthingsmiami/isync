"""Ringtones. The device keeps its tones in /iTunes_Control/iTunes/Ringtones.plist (a dict
keyed by on-device filename), with the audio in /iTunes_Control/Ringtones/<file> and a counter
in /iTunes_Control/Ringtones/SyncAnchor.plist. This is how iMazing does it (verified against a
live device), NOT the MediaLibrary and NOT the music Airlock asset path."""
import os, sys, base64, tempfile, subprocess, shutil, random, plistlib, string
from . import library, mlops, atc, plat

OUT = os.path.expanduser("~/Downloads/iSync/Ringtones")
RING_DIR = "/iTunes_Control/Ringtones"
RING_PLIST = "/iTunes_Control/iTunes/Ringtones.plist"
PURCHASES_PLIST = "/Purchases/Ringtones.plist"
ANCHOR = "/iTunes_Control/Ringtones/SyncAnchor.plist"
MAX_SECONDS = 40.0

def _ffmpeg():
    # PATH first; then the usual spots, because a GUI app on macOS doesn't get the shell PATH and a
    # running app on Windows doesn't see a PATH that winget changed after it started.
    spots = ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg",
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "ffmpeg.exe"))
    f = shutil.which("ffmpeg") or next((p for p in spots if os.path.exists(p)), None)
    if f: return f
    how = "winget install Gyan.FFmpeg" if sys.platform == "win32" else "brew install ffmpeg"
    raise RuntimeError(f"ffmpeg not found (install with: {how})")

def _read_plist(path):
    try:
        return plistlib.loads(bytes(library.read_file(path)))
    except Exception:
        return None

def _write_plist(path, obj):
    library.write_file(path, plistlib.dumps(obj))

def convert(name, b64, start=0.0, duration=MAX_SECONDS):
    """Trim to <=40s for a ringtone. Keeps the source format (stream copy, no re-encode) because
    that is what iOS accepts as a usable tone; only re-encodes to AAC/.m4r if the source ext
    isn't one iOS takes. Output goes to Downloads/iSync/Ringtones."""
    raw = base64.b64decode(b64)
    dur = max(1.0, min(float(duration or MAX_SECONDS), MAX_SECONDS))
    start = max(0.0, float(start or 0.0))
    stem = os.path.splitext(os.path.basename(name or "ringtone"))[0] or "ringtone"
    src_ext = os.path.splitext(name or "")[1].lower()
    os.makedirs(OUT, exist_ok=True)
    src = tempfile.NamedTemporaryFile(delete=False, suffix=src_ext or ".audio")
    try:
        src.write(raw); src.close()
        # iOS tones accept m4a/m4r (AAC/ALAC) and mp3. Keep those by stream copy; re-encode others.
        keep = src_ext in (".m4a", ".m4r", ".mp3", ".aac")
        out_ext = ".m4r" if src_ext in (".m4a", ".m4r", ".aac") else (".mp3" if src_ext == ".mp3" else ".m4r")
        out = os.path.join(OUT, stem + out_ext); k = 1
        while os.path.exists(out):
            out = os.path.join(OUT, f"{stem} ({k}){out_ext}"); k += 1
        if keep:
            cmd = [_ffmpeg(), "-y", "-ss", str(start), "-t", str(dur), "-i", src.name,
                   "-vn", "-c", "copy", out]
        else:
            cmd = [_ffmpeg(), "-y", "-ss", str(start), "-t", str(dur), "-i", src.name,
                   "-vn", "-c:a", "aac", "-b:a", "192k", "-f", "ipod", out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            # stream copy can fail on odd containers; retry as AAC m4r
            out = os.path.splitext(out)[0] + ".m4r"
            cmd = [_ffmpeg(), "-y", "-ss", str(start), "-t", str(dur), "-i", src.name,
                   "-vn", "-c:a", "aac", "-b:a", "192k", "-f", "ipod", out]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0 or not os.path.exists(out):
                return {"ok": False, "error": (r.stderr or "ffmpeg failed")[-400:]}
        plat.reveal(out)
        return {"ok": True, "path": out, "seconds": round(dur, 1)}
    finally:
        try: os.unlink(src.name)
        except Exception: pass

def list_device():
    """Tones the phone actually has, read from Ringtones.plist (synced) + Purchases (store)."""
    out, seen = [], set()
    for plist, base in ((RING_PLIST, RING_DIR), (PURCHASES_PLIST, "/Purchases/Ringtones")):
        p = _read_plist(plist)
        rings = (p or {}).get("Ringtones", {}) if isinstance(p, dict) else {}
        for fname, meta in (rings or {}).items():
            guid = meta.get("GUID")
            if guid and guid in seen: continue
            if guid: seen.add(guid)
            out.append({"file": fname, "name": meta.get("Name") or os.path.splitext(fname)[0],
                        "guid": guid, "pid": meta.get("PID"),
                        "total_time_ms": meta.get("Total Time"),
                        "artist": meta.get("Artist", ""), "store": plist == PURCHASES_PLIST,
                        "path": f"{base}/{fname}"})
    return {"dir": RING_DIR, "ringtones": out, "error": None}

def _bump_anchor():
    a = _read_plist(ANCHOR) or {"syncAnchor": "0"}
    try: nxt = str(int(a.get("syncAnchor", "0")) + 1)
    except Exception: nxt = "1"
    a["syncAnchor"] = nxt
    try: _write_plist(ANCHOR, a)
    except Exception: pass

def _tone_props(path):
    from mutagen import File as MFile
    m = MFile(path)
    info = getattr(m, "info", None)
    audio_format = 301 if path.lower().endswith(".mp3") else 502  # 301=mp3, 502=AAC (iMazing enums)
    return {"total_time_ms": int(getattr(info, "length", 0) * 1000) if info else 0,
            "bit_rate": (int(getattr(info, "bitrate", 0)) // 1000 or 128) if info else 128,
            "audio_format": audio_format,
            "sample_rate": float(getattr(info, "sample_rate", 44100) or 44100) if info else 44100.0}

def _new_pid():
    return random.getrandbits(63) - (1 << 62)

def push(path, commit=True, title=None):
    """Install a ringtone the way iMazing does: write the file to /iTunes_Control/Ringtones,
    add it to Ringtones.plist, bump SyncAnchor, then send the AirTraffic insert_track op so the
    phone ingests it."""
    guid = "".join(random.choice("0123456789ABCDEF") for _ in range(16))
    fname = "".join(random.choice(string.ascii_uppercase) for _ in range(4)) + os.path.splitext(path)[1].lower()
    meta = _tone_props(path)
    name = title or os.path.splitext(os.path.basename(path))[0]
    pid = _new_pid()
    if not commit:
        return {"ok": True, "committed": False, "file": fname, "guid": guid, "pid": pid}
    with open(path, "rb") as f:
        data = f.read()
    # 1) audio file onto the device
    library.write_file(f"{RING_DIR}/{fname}", data)
    # 2) register in Ringtones.plist
    p = _read_plist(RING_PLIST) or {}
    rings = p.setdefault("Ringtones", {})
    rings[fname] = {"Artist": "", "Genre": "", "Album": "", "Protected Content": False,
                    "Name": name, "GUID": guid, "Total Time": meta["total_time_ms"], "PID": pid}
    _write_plist(RING_PLIST, p)
    # 3) bump the sync anchor
    _bump_anchor()
    # 4) AirTraffic op so the phone picks it up (file is already in place, no Airlock asset)
    op = mlops.insert_tone(pid, {**meta, "title": name}, guid)
    try:
        r = atc.run_sync(op, commit=True, stage_dir=atc.RING_STAGE_DIR)
        synced = r.get("committed")
    except Exception as e:
        synced = False; r = {"error": str(e)}
    return {"ok": True, "committed": True, "file": fname, "guid": guid, "pid": pid,
            "name": name, "atc_synced": synced}

def add(name, b64, commit=True, title=None):
    c = convert(name, b64)
    if not c.get("ok"): return c
    t = (title or "").strip() or os.path.splitext(os.path.basename(name))[0]
    try:
        r = push(c["path"], commit=commit, title=t)
        return {"ok": bool(r.get("committed")), **r, "m4r": c["path"]}
    except Exception as e:
        return {"ok": False, "error": str(e), "m4r": c["path"]}

def rename(ident, name):
    """Change a ringtone's display name (the Name field in its Ringtones.plist entry)."""
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "name is empty"}
    for plist, _base in ((RING_PLIST, RING_DIR), (PURCHASES_PLIST, "/Purchases/Ringtones")):
        p = _read_plist(plist)
        if not isinstance(p, dict):
            continue
        rings = p.get("Ringtones", {}) or {}
        hit = next((fn for fn, m in rings.items() if fn == ident or m.get("GUID") == ident), None)
        if not hit:
            continue
        rings[hit]["Name"] = name
        try:
            _write_plist(plist, p)
        except Exception as e:
            return {"ok": False, "error": f"couldn't update {os.path.basename(plist)}: {e}"}
        _bump_anchor()
        return {"ok": True, "file": hit, "name": name}
    return {"ok": False, "error": "ringtone not found"}

def remove(ident):
    """Delete a ringtone by on-device filename or GUID. Searches both the synced Ringtones.plist
    and the store Purchases plist, removes the entry + file, bumps the anchor, and sends the
    AirTraffic delete op."""
    for plist, base in ((RING_PLIST, RING_DIR), (PURCHASES_PLIST, "/Purchases/Ringtones")):
        p = _read_plist(plist)
        if not isinstance(p, dict):
            continue
        rings = p.get("Ringtones", {}) or {}
        hit = next((fn for fn, m in rings.items() if fn == ident or m.get("GUID") == ident), None)
        if not hit:
            continue
        pid = rings[hit].get("PID")
        del rings[hit]
        try:
            _write_plist(plist, p)
        except Exception as e:
            return {"ok": False, "error": f"couldn't update {os.path.basename(plist)}: {e}"}
        try: library.afc_rm(f"{base}/{hit}")
        except Exception: pass
        _bump_anchor()
        synced = None
        if pid is not None:
            try:
                r = atc.run_sync(mlops.delete_track(int(pid)), commit=True, stage_dir=atc.RING_STAGE_DIR)
                synced = r.get("committed")
            except Exception:
                synced = False
        return {"ok": True, "file": hit, "pid": pid, "store": plist == PURCHASES_PLIST, "atc_synced": synced}
    return {"ok": False, "error": "ringtone not found in Ringtones.plist or Purchases"}
