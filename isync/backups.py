"""Device backup via pymobiledevice3 Mobilebackup2. Runs full backups in a background thread
and exposes progress for polling. Restore is intentionally not wired yet (destructive)."""
import os, threading, asyncio, time, plistlib
from . import conn
from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service

DEFAULT_DIR = os.path.expanduser("~/Documents/iSync Backups")
STATE = {"running": False, "pct": 0.0, "error": None, "dest": None, "done": False, "started": None}

def _cb(pct):
    try: STATE["pct"] = round(float(pct), 1)
    except Exception: pass

async def _do_backup(dest):
    ld = await conn.make()
    async with Mobilebackup2Service(ld) as svc:
        await svc.backup(full=True, backup_directory=dest, progress_callback=_cb)

def _run(dest):
    STATE.update(running=True, pct=0.0, error=None, dest=dest, done=False, started=time.time())
    try:
        asyncio.run(_do_backup(dest))
        STATE["done"] = True
    except Exception as e:
        STATE["error"] = str(e)
    finally:
        STATE["running"] = False

def start(dest=None):
    if STATE["running"]:
        return {"ok": False, "error": "a backup is already running", "status": status()}
    dest = dest or DEFAULT_DIR
    os.makedirs(dest, exist_ok=True)
    threading.Thread(target=_run, args=(dest,), daemon=True).start()
    return {"ok": True, "dest": dest}

def status():
    return dict(STATE)

def existing(dest=None):
    """List backup folders on disk (one per device udid) with date + size."""
    dest = dest or DEFAULT_DIR
    out = []
    if not os.path.isdir(dest):
        return {"dir": dest, "backups": []}
    for name in os.listdir(dest):
        d = os.path.join(dest, name)
        if not os.path.isdir(d):
            continue
        info = os.path.join(d, "Info.plist")
        date, dev = None, name
        if os.path.exists(info):
            try:
                with open(info, "rb") as f:
                    p = plistlib.load(f)
                dev = p.get("Device Name") or p.get("Product Name") or name
                date = str(p.get("Last Backup Date") or "")
            except Exception:
                pass
        size = 0
        for root, _dirs, files in os.walk(d):
            for fn in files:
                try: size += os.path.getsize(os.path.join(root, fn))
                except OSError: pass
        out.append({"udid": name, "device": dev, "date": date, "size": size, "path": d})
    out.sort(key=lambda x: x.get("date") or "", reverse=True)
    return {"dir": dest, "backups": out}

async def _encryption_status():
    ld = await conn.make()
    async with Mobilebackup2Service(ld) as svc:
        return bool(await svc.get_will_encrypt())

def encryption_status():
    try:
        return {"will_encrypt": asyncio.run(_encryption_status())}
    except Exception as e:
        return {"error": str(e)}

async def _set_encryption(enable, old, new, dest):
    os.makedirs(dest, exist_ok=True)
    ld = await conn.make()
    async with Mobilebackup2Service(ld) as svc:
        if enable:
            await svc.change_password(dest, old="", new=new)
        else:
            await svc.change_password(dest, old=old, new="")
    return {"ok": True, "will_encrypt": enable}

def set_encryption(enable, old="", new="", dest=None):
    dest = dest or DEFAULT_DIR
    enable = bool(enable)
    if enable and not new:
        return {"ok": False, "error": "a password is required to turn encryption on"}
    if (not enable) and not old:
        return {"ok": False, "error": "the current backup password is required to turn encryption off"}
    try:
        return asyncio.run(_set_encryption(enable, old, new, dest))
    except Exception as e:
        return {"ok": False, "error": str(e)}
