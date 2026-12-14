"""Read tags + audio info from a local file and map to the insert_track schema.
audio_format codes and location.kind from rustunes docs/06. v1: MP3 and M4A (AAC/ALAC)."""
import os, io
from mutagen import File as MFile
from mutagen.mp4 import MP4Cover

def strip_cover_file(path):
    """Remove embedded cover art from an audio file in place. Returns True if it changed."""
    m = MFile(path)
    if m is None or m.tags is None:
        return False
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    changed = False
    if ext == "mp3":
        if any(k.startswith("APIC") for k in list(m.tags.keys())):
            m.tags.delall("APIC"); changed = True
    else:
        if "covr" in m.tags:
            del m.tags["covr"]; changed = True
    if changed:
        m.save()
    return changed


def cover_from_bytes(data):
    """Embedded cover (bytes, mime) from in-memory audio file data, or (None, None)."""
    try:
        m = MFile(io.BytesIO(data))
        if m is None: return None, None
        tags = m.tags or {}
        for k, v in tags.items():
            if k.startswith("APIC"):
                return bytes(v.data), (getattr(v, "mime", "") or "image/jpeg")
        cov = tags.get("covr")
        if cov:
            c = cov[0]
            fmt = "image/png" if getattr(c, "imageformat", None) == MP4Cover.FORMAT_PNG else "image/jpeg"
            return bytes(c), fmt
    except Exception:
        pass
    return None, None

def _year(s):
    s = (s or "").strip()
    for i in range(len(s)):
        if not s[:i+1].lstrip("-").isdigit(): break
    d = "".join(ch for ch in s[:4] if ch.isdigit())
    return int(d) if d else 0

def _num(s):
    s = (s or "").split("/")[0].strip()
    return int(s) if s.isdigit() else 0

def _mp4_num(v):
    try: return int(v[0][0])
    except Exception: return 0

def extract(path):
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    m = MFile(path)
    if m is None or not getattr(m, "info", None):
        raise SystemExit(f"could not read audio: {path}")
    info = m.info
    tags = m.tags or {}
    g = lambda *ks: next((str(tags[k][0]) if isinstance(tags.get(k), list) else str(tags.get(k))
                          for k in ks if tags.get(k)), "")
    if ext == "mp3":
        af, kind, dev_ext = 301, "MPEG audio file", "mp3"
        meta = dict(title=g("TIT2"), artist=g("TPE1"), album=g("TALB"), album_artist=g("TPE2"),
                    composer=g("TCOM"), genre=g("TCON"), comment="",
                    year=_year(g("TDRC", "TYER")), track_number=_num(g("TRCK")), disc_number=_num(g("TPOS")))
    elif ext in ("m4a", "mp4", "aac"):
        codec = (getattr(info, "codec", "") or "").lower()
        if "alac" in codec: af, kind = 601, "Apple Lossless audio file"
        else: af, kind = 502, "AAC audio file"
        dev_ext = "m4a"
        meta = dict(title=g("\xa9nam"), artist=g("\xa9ART"), album=g("\xa9alb"), album_artist=g("aART"),
                    composer=g("\xa9wrt"), genre=g("\xa9gen"), comment="",
                    year=_year(g("\xa9day")), track_number=_mp4_num(tags.get("trkn")),
                    disc_number=_mp4_num(tags.get("disk")))
    else:
        raise SystemExit(f"unsupported audio type .{ext} (v1 handles mp3 and m4a)")
    meta.update(total_time_ms=int(getattr(info, "length", 0) * 1000),
                bit_rate=int(getattr(info, "bitrate", 0)) // 1000,
                audio_format=af, sample_rate=float(getattr(info, "sample_rate", 44100) or 44100),
                artwork_checksum=0, kind=kind)
    cover = None
    try:
        if ext == "mp3":
            apics = [v for k, v in tags.items() if k.startswith("APIC")]
            if apics: cover = bytes(apics[0].data)
        else:
            cov = tags.get("covr")
            if cov: cover = bytes(cov[0])
    except Exception:
        cover = None
    if not meta["title"]:
        meta["title"] = os.path.splitext(os.path.basename(path))[0]
    return meta, dev_ext, cover

def props_from_bytes(data):
    """Audio properties for the Properties panel, from in-memory file data."""
    import io
    try:
        m = MFile(io.BytesIO(data))
        if m is None or not getattr(m, "info", None): return {}
    except Exception:
        return {}
    info = m.info
    out = {}
    br = int(getattr(info, "bitrate", 0) or 0)
    if br: out["bitrate"] = br // 1000
    sr = int(getattr(info, "sample_rate", 0) or 0)
    if sr: out["sample_rate"] = sr
    if getattr(info, "channels", None) is not None: out["channels"] = info.channels
    if getattr(info, "length", None): out["duration_ms"] = int(info.length * 1000)
    bd = getattr(info, "bits_per_sample", None)
    out["bit_depth"] = bd if bd else None
    MODES = {0: "Stereo", 1: "Joint Stereo", 2: "Dual Channel", 3: "Mono"}
    mode = getattr(info, "mode", None)
    if mode is not None: out["channel_mode"] = MODES.get(mode, str(mode))
    # kind / codec
    layer = getattr(info, "layer", None); ver = getattr(info, "version", None)
    if layer:
        out["kind"] = f"MPEG-{int(ver)} layer {layer}" if ver else f"MPEG layer {layer}"
    else:
        out["kind"] = (getattr(info, "codec_description", None) or getattr(info, "codec", None) or "").upper() or "Audio"
    # tag formats
    fmts = []
    try:
        from mutagen.id3 import ID3
        if isinstance(m.tags, ID3) or (m.tags and hasattr(m.tags, "version")):
            v = getattr(m.tags, "version", None)
            fmts.append("ID3v" + ".".join(map(str, v[:2])) if v else "ID3")
    except Exception: pass
    if not fmts and m.tags is not None: fmts.append(type(m.tags).__name__)
    out["tag_formats"] = ", ".join(fmts) if fmts else "None"
    out["has_drm"] = "Yes" if "drm" in (str(getattr(info, "codec", "")).lower()) else "No"
    return out
