"""Music operation records -> binary plist, matching the schema VERIFIED from a live iMazing
capture on iOS 26.6.1 (re/REAL-SCHEMA.md). One operation per file. Envelope keys:
operations[one], revision, timestamp."""
import plistlib, datetime

def _now(): return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)  # plistlib wants naive UTC

def delete_playlist(pid: int) -> dict:
    return {"operation": "delete_playlist", "pid": pid}

def delete_track(pid: int) -> dict:
    return {"operation": "delete_track", "pid": pid}

def _container_ui():
    return {"play_order": 1, "is_reversed": False, "shuffle_items": False, "has_been_shuffled": False}

def insert_playlist(pid: int, name: str, members=(), now=None) -> dict:
    now = now or _now()
    return {"operation": "insert_playlist", "pid": pid,
            "container": {"name": name, "date_created": now, "date_modified": now},
            "container_ui": _container_ui(),
            "item_to_container": [int(m) for m in members]}

def update_playlist(pid: int, name=None, members=(), now=None) -> dict:
    now = now or _now()
    container = {"date_modified": now}
    if name is not None:
        container = {"name": name, "date_modified": now}
    return {"operation": "update_playlist", "pid": pid,
            "container": container, "container_ui": _container_ui(),
            "item_to_container": [int(m) for m in members]}

def insert_track(pid: int, meta: dict, now=None) -> dict:
    """meta keys: title, artist, album, album_artist, composer, genre, comment, year,
    track_number, disc_number, total_time_ms, artwork_checksum, artwork_cache_id,
    bit_rate, audio_format, sample_rate, kind."""
    now = now or _now()
    g = lambda k, d="": meta.get(k, d)
    def sort_key(x):
        for a in ("The ", "A ", "An "):
            if x.startswith(a): return x[len(a):]
        return x
    item = {"title": g("title"), "artist": g("artist"), "album": g("album"),
            "album_artist": g("album_artist"), "composer": g("composer"), "genre": g("genre"),
            "comment": g("comment"), "year": int(g("year", 0)),
            "track_number": int(g("track_number", 0)), "disc_number": int(g("disc_number", 0)),
            "total_time_ms": int(g("total_time_ms", 0)), "is_song": True,
            "date_created": now, "sort_name": sort_key(g("title")),
            "sort_artist": sort_key(g("artist")), "sort_album": sort_key(g("album")),
            "artwork_checksum": int(g("artwork_checksum", 0))}
    if int(g("artwork_cache_id", 0)): item["artwork_cache_id"] = int(g("artwork_cache_id"))
    item_stats = {"user_rating": 0, "has_been_played": False, "play_count_recent": 0,
                  "play_count_user": 0, "skip_count_user": 0, "skip_count_recent": 0}
    avformat = {"bit_rate": int(g("bit_rate", 0)), "audio_format": int(g("audio_format", 0)),
                "sample_rate": float(g("sample_rate", 44100.0))}
    return {"operation": "insert_track", "pid": pid, "item": item, "item_stats": item_stats,
            "avformat_info": avformat, "location": {"kind": g("kind", "MPEG audio file")}}

def insert_tone(pid: int, meta: dict, guid: str, now=None) -> dict:
    """Ringtone insert. Verified against a live iMazing 3.4.0 capture (iOS 26.6.1,
    re/capture-tones): location.kind='Ringtone', item.is_ringtone=True, a ringtone_info.guid,
    and no artwork/year/track/disc fields. meta keys: title, total_time_ms, bit_rate,
    audio_format, sample_rate."""
    now = now or _now()
    g = lambda k, d="": meta.get(k, d)
    title = g("title")
    item = {"title": title, "artist": "", "album": "", "album_artist": "", "composer": "",
            "genre": "", "comment": "", "sort_name": title, "sort_artist": "", "sort_album": "",
            "total_time_ms": int(g("total_time_ms", 0)), "is_ringtone": True, "date_created": now}
    item_stats = {"user_rating": 0, "has_been_played": False, "play_count_recent": 0,
                  "play_count_user": 0, "skip_count_user": 0, "skip_count_recent": 0}
    avformat = {"bit_rate": int(g("bit_rate", 128)), "audio_format": int(g("audio_format", 502)),
                "sample_rate": float(g("sample_rate", 44100.0))}
    return {"operation": "insert_track", "pid": pid, "item": item, "item_stats": item_stats,
            "avformat_info": avformat, "ringtone_info": {"guid": guid},
            "location": {"kind": "Ringtone"}}

def build_file(ops, revision: int, now=None) -> bytes:
    """Serialize one op (dict) or several (list) into the Sync_*.plist binary-plist envelope.
    These exact bytes are what gets signed; never re-serialize before staging."""
    now = now or _now()
    if isinstance(ops, dict): ops = [ops]
    env = {"operations": list(ops), "revision": int(revision), "timestamp": now}
    return plistlib.dumps(env, fmt=plistlib.FMT_BINARY)
