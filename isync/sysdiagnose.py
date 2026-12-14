"""Sysdiagnose capture. iOS writes the archive only after the user triggers it on the
device (Vol-Up + Vol-Down + Side held ~1s), so this runs in a background thread and polls."""
import os, threading, asyncio, time
from . import conn
from pymobiledevice3.services.crash_reports import CrashReportsManager

_OUT = os.path.expanduser("~/Downloads/iSync")
STATE = {"running": False, "done": False, "error": None, "path": None, "started": None}

async def _do(out):
    ld = await conn.make()
    async with CrashReportsManager(ld) as cr:
        await cr.get_new_sysdiagnose(out, erase=True, timeout=600)

def _run(out):
    STATE.update(running=True, done=False, error=None, path=out, started=time.time())
    try:
        asyncio.run(_do(out))
        STATE["done"] = True
        import subprocess
        try: subprocess.Popen(["open", "-R", out])
        except Exception: pass
    except Exception as e:
        STATE["error"] = str(e)
    finally:
        STATE["running"] = False

def start():
    if STATE["running"]:
        return {"ok": False, "error": "a sysdiagnose capture is already running", "status": dict(STATE)}
    os.makedirs(_OUT, exist_ok=True)
    out = os.path.join(_OUT, time.strftime("sysdiagnose_%Y%m%d_%H%M%S.tar.gz"))
    threading.Thread(target=_run, args=(out,), daemon=True).start()
    return {"ok": True, "path": out}

def status():
    return dict(STATE)
