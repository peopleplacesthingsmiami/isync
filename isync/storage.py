"""Accurate iMazing-style storage breakdown. Sources (all cheap/fast, no filesystem walks):
  Audio            = SUM(MediaLibrary.item_extra.file_size)   (synced media)
  Photos           = SUM(Photos.sqlite ZADDITIONALASSETATTRIBUTES.ZORIGINALFILESIZE)
  Apps             = SUM(installation_proxy StaticDiskUsage)
  Documents & Data = SUM(installation_proxy DynamicDiskUsage)
  Free             = disk_usage AmountDataAvailable
  OS / Other       = used - the measured categories
"""
import threading, asyncio, sqlite3
from . import conn, library, device
from pymobiledevice3.services.installation_proxy import InstallationProxyService

STATE = {"running": False, "done": False, "error": None, "phase": "", "result": None}

async def _apps_sizes():
    ld = await conn.make()
    async with InstallationProxyService(ld) as ip:
        apps = await ip.get_apps(application_type="User", calculate_sizes=True)
    stat = dyn = 0
    for info in (apps or {}).values():
        stat += int(info.get("StaticDiskUsage") or 0)
        dyn += int(info.get("DynamicDiskUsage") or 0)
    return stat, dyn

def _audio_size():
    con = library.connect()
    try:
        return int(con.execute("SELECT COALESCE(SUM(file_size),0) FROM item_extra").fetchone()[0] or 0)
    finally:
        con.close()

def _photos_size():
    path = library.pull_photos_db()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        for q in ("SELECT COALESCE(SUM(ZORIGINALFILESIZE),0) FROM ZADDITIONALASSETATTRIBUTES",
                  "SELECT COALESCE(SUM(ZDATALENGTH),0) FROM ZINTERNALRESOURCE"):
            try:
                v = con.execute(q).fetchone()[0]
                if v: return int(v)
            except Exception:
                continue
        return 0
    finally:
        con.close()

def _do():
    STATE.update(running=True, done=False, error=None, phase="device", result=None)
    try:
        d = device.info()
        total = int(d.get("TotalDiskCapacity") or 0)
        free = int(d.get("TotalDataAvailable") or 0)   # already AmountDataAvailable (see device.py)
        used = max(0, total - free)
        STATE["phase"] = "audio";  audio = _audio_size()
        STATE["phase"] = "apps";   apps, docsdata = asyncio.run(_apps_sizes())
        STATE["phase"] = "photos"; photos = _photos_size()
        os_other = max(0, used - audio - apps - docsdata - photos)
        STATE["result"] = {"total": total, "free": free, "used": used,
                           "photos": photos, "audio": audio, "apps": apps,
                           "docsdata": docsdata, "os": os_other}
        STATE["done"] = True
    except Exception as e:
        STATE["error"] = str(e)
    finally:
        STATE["running"] = False
        STATE["phase"] = ""

def start():
    if STATE["running"]:
        return {"ok": False, "error": "already running", "status": status()}
    threading.Thread(target=_do, daemon=True).start()
    return {"ok": True}

def status():
    return dict(STATE)
