"""AirTraffic (com.apple.atc) metadata-sync session. Implements the exact sequence from
rustunes docs/02 (verified against a live phone there) for a metadata-only operation
(playlist create/rename/delete, track delete). Framing: u32 LE length + binary plist.

Two modes:
  probe  - full handshake on the real phone, build + sign the operation, then CLOSE without
           staging or finalizing. Nothing is applied. Safe. Proves handshake + signing live.
  commit - also stages Sync_0000.plist + .cig over AFC and sends FinishedSyncingMetadata so
           the phone imports. This WRITES to the library.

insert_track (audio) needs the AssetManifest/Airlock exchange and is NOT handled yet; if the
phone sends an AssetManifest we abort cleanly rather than guess."""
import asyncio, struct, plistlib, inspect, random, string
from pymobiledevice3.lockdown import create_using_usbmux
from . import conn
from pymobiledevice3.services.afc import AfcService
from . import grappa, mlops

STAGE_DIR = "/iTunes_Control/Sync/Media"
RING_STAGE_DIR = "/iTunes_Control/Ringtones/Sync"
# Fixed library identity for this tool (16 uppercase hex). The phone accepts any LibraryID and
# only records it; a value differing from an in-progress sync yields SyncFailed 9 (harmless).
LIBRARY_ID = "7E0F1A2B3C4D5E6F"

async def _aw(x): return await x if inspect.isawaitable(x) else x

class SyncFailed(Exception): pass

async def _send(sc, msg):
    data = plistlib.dumps(msg, fmt=plistlib.FMT_BINARY)
    await sc.sendall(struct.pack("<I", len(data)) + data)

async def _recv(sc):
    n = struct.unpack("<I", await sc.recvall(4))[0]
    return plistlib.loads(await sc.recvall(n))

async def _recv_until(sc, wanted, log, on_manifest=None):
    """Read frames until Command in `wanted`. Answer Pings with Pong; collect others.
    Raise on SyncFailed. If an AssetManifest arrives and on_manifest is given, call it; else abort.
    Returns the matched message."""
    while True:
        m = await _recv(sc)
        cmd = m.get("Command")
        log.append(cmd)
        if cmd == "Ping":
            await _send(sc, {"Session": m.get("Session", 2), "Command": "Pong"})
            continue
        if cmd == "SyncFailed":
            raise SyncFailed(f"phone sent SyncFailed: {m.get('Params')}")
        if cmd == "AssetManifest":
            if on_manifest is None:
                raise SyncFailed("phone requested assets (AssetManifest); not handled for this op")
            await on_manifest(m)
            continue
        if cmd in wanted:
            return m

async def _decline_manifest(sc, m):
    """Decline the phone's opportunistic artwork/Genius requests for unrelated existing tracks
    with FileError code 16 (Unavailable). Abort if any entry wants audio (part bit 0) - that
    would be our own track, which a metadata-only op never inserts."""
    params = m.get("Params", {}) or {}
    manifest = params.get("AssetManifest", params)
    entries = manifest.get("Media", []) or []
    for e in entries:
        parts = (e.get("Variant", {}) or {}).get("AssetParts", 0)
        if parts & 1:
            raise SyncFailed(f"manifest wants audio (parts={parts}) for asset {e.get('AssetID')}; "
                             "unexpected for a metadata-only op, aborting")
    for e in entries:
        await _send(sc, {"Session": 2, "Command": "FileError", "Params": {
            "AssetID": e.get("AssetID"), "Dataclass": "Media",
            "ErrorCode": 16, "ErrorIsVisible": False}})

def perm_path(ext):
    """A fresh permanent AFC path for a new track, spread over Apple's 50 Music folders."""
    return f"iTunes_Control/Music/F{random.randint(0,49):02d}/{''.join(random.choices(string.ascii_uppercase, k=4))}.{ext}"

async def _fulfill_manifest(sc, afc, m, asset_map, log=None):
    """For a batch insert: upload each of OUR tracks' audio/artwork and FileComplete them
    (ours first), then decline the phone's ancillary requests for other tracks."""
    params = m.get("Params", {}) or {}
    manifest = params.get("AssetManifest", params)
    entries = manifest.get("Media", []) or []
    by_str = {str(k): v for k, v in asset_map.items()}
    ours = [e for e in entries if str(e.get("AssetID")) in by_str]
    others = [e for e in entries if str(e.get("AssetID")) not in by_str]
    if log is not None:
        log.append("ours=" + str([(str(e.get('AssetID')), (e.get('Variant',{}) or {}).get('AssetParts',0)) for e in ours]) + " others=" + str(len(others)))
    for e in others:
        if (e.get("Variant", {}) or {}).get("AssetParts", 0) & 1:
            raise SyncFailed(f"manifest wants audio for unexpected asset {e.get('AssetID')}; aborting")
    for e in ours:
        a = by_str[str(e.get("AssetID"))]
        aid = str(e.get("AssetID"))
        parts = (e.get("Variant", {}) or {}).get("AssetParts", 0)
        if (parts & 2) and a.get("cover"):
            await _aw(afc.set_file_contents(f"Airlock/Media/Artwork/{aid}", a["cover"]))
            back = await _aw(afc.get_file_contents(f"Airlock/Media/Artwork/{aid}"))
            if len(bytes(back)) != len(a["cover"]): raise SyncFailed(f"artwork read-back mismatch for {aid}")
        if (parts & 1) and not a.get("src"):
            raise SyncFailed(f"phone requested audio for art-only update of {aid}; aborting (file unchanged shouldn't need re-upload)")
        if parts & 1:
            with open(a["src"], "rb") as f: data = f.read()
            await _aw(afc.set_file_contents(f"Airlock/Media/{aid}", data))
            back = await _aw(afc.get_file_contents(f"Airlock/Media/{aid}"))
            if len(bytes(back)) != len(data): raise SyncFailed(f"audio read-back mismatch for {aid}")
            await _send(sc, {"Session": 2, "Command": "FileComplete", "Params": {
                "AssetID": aid, "Dataclass": "Media", "AssetPath": a["perm_path"]}})
        elif parts & 2:
            await _send(sc, {"Session": 2, "Command": "FileComplete", "Params": {
                "AssetID": aid, "Dataclass": "Media", "AssetPath": ""}})
    for e in others:
        await _send(sc, {"Session": 2, "Command": "FileError", "Params": {
            "AssetID": e.get("AssetID"), "Dataclass": "Media", "ErrorCode": 16, "ErrorIsVisible": False}})

def _check_allowed(m):
    p = m.get("Params", {})
    if not p.get("ManualSync", False): raise SyncFailed("phone not ready: ManualSync false (locked or busy)")
    if p.get("DataProtected", False): raise SyncFailed("phone locked (DataProtected)")
    if "Music" in (p.get("DisabledAssetTypes") or []): raise SyncFailed("phone has Music sync disabled (iCloud Music Library on?)")

def _host_info(with_grappa):
    hi = {"Type": "iTunes", "Version": "13.2.4.123", "WindowsOSVersion": "10.0",
          "SyncHostName": "isync", "LibraryID": LIBRARY_ID,
          "SyncedDataclasses": ["Media"], "SyncedAssetTypes": ["Music"], "Wakeable": 0}
    if with_grappa: hi["Grappa"] = grappa.HOST_REQUEST
    return hi

async def run(op, *, commit: bool, asset=None, assets=None, log=None, stage_dir=STAGE_DIR):
    """Run one metadata-only operation. Returns a result dict. When commit=False, stages
    nothing and finalizes nothing."""
    log = log if log is not None else []
    ld = await _aw(conn.make())
    sc = await _aw(ld.start_lockdown_service("com.apple.atc"))
    try:
        await _send(sc, {"Session": 1, "Command": "Ping"})
        allowed = await _recv_until(sc, {"SyncAllowed"}, log)
        _check_allowed(allowed)
        await _send(sc, {"Session": 2, "Command": "RequestingSync", "Params": {
            "Dataclasses": ["Media", "Book", "Keybag"],
            "DataclassAnchors": {"Media": "0", "VoiceMemo": "1"},
            "HostInfo": _host_info(True)}})
        ready = await _recv_until(sc, {"ReadyForSync"}, log)
        if ready.get("Session") != 2: raise SyncFailed(f"ReadyForSync wrong session {ready.get('Session')}")
        rp = ready.get("Params", {})
        reply = rp.get("DeviceInfo", {}).get("Grappa")
        anchor = int((rp.get("DataclassAnchors", {}) or {}).get("Media", "0"))
        if not reply: raise SyncFailed("ReadyForSync carried no DeviceInfo.Grappa")
        revision = anchor + 1
        asset_map = assets if assets is not None else ({asset['pid']: asset} if asset else {})
        plist_bytes = mlops.build_file(op, revision)
        cig = grappa.sign(bytes(reply), plist_bytes)
        _first = op if isinstance(op, dict) else (op[0] if op else {})
        result = {"op": _first.get("operation") + ("" if isinstance(op, dict) else f" x{len(op)}"), "pid": _first.get("pid"), "media_anchor": anchor,
                  "revision": revision, "plist_bytes": len(plist_bytes), "cig_hex": cig.hex(),
                  "committed": False, "messages": list(log)}
        if not commit:
            return result
        # ---- commit: stage + finalize ----
        afc = AfcService(ld)
        existing = [n for n in await _aw(afc.listdir(stage_dir)) if n not in (".", "..")]
        for n in existing:  # clear our own leftovers from an interrupted run (Sync_* only)
            if n.startswith("Sync_"):
                try: await _aw(afc.rm(f"{stage_dir}/{n}"))
                except Exception: pass
        existing = [n for n in await _aw(afc.listdir(stage_dir)) if n not in (".", "..")]
        if existing:
            raise SyncFailed(f"{stage_dir} not empty before session: {existing}; another sync may be active")
        name = "Sync_00000000.plist"
        await _aw(afc.set_file_contents(f"{stage_dir}/{name}", plist_bytes))
        await _aw(afc.set_file_contents(f"{stage_dir}/{name}.cig", cig))
        back = await _aw(afc.get_file_contents(f"{stage_dir}/{name}"))
        if bytes(back) != plist_bytes: raise SyncFailed("staged plist read-back mismatch")
        await _send(sc, {"Session": 2, "Command": "FinishedSyncingMetadata", "Params": {
            "DataclassAnchors": {"Media": str(anchor + 1), "VoiceMemo": "1"},
            "SyncTypes": {"Media": 1, "Book": 0, "Keybag": 1}}})
        handler = (lambda mm: _fulfill_manifest(sc, afc, mm, asset_map, log)) if asset_map else (lambda mm: _decline_manifest(sc, mm))
        done = await _recv_until(sc, {"SyncFinished"}, log, on_manifest=handler)
        result["committed"] = True
        result["messages"] = list(log)
        result["sync_finished"] = done.get("Params")
        return result
    finally:
        try: await _aw(sc.close())
        except Exception: pass

def run_sync(op, *, commit=False, asset=None, assets=None, stage_dir=STAGE_DIR):
    return asyncio.run(run(op, commit=commit, asset=asset, assets=assets, stage_dir=stage_dir))
