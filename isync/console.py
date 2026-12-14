"""Live device console: a background thread tails SyslogService.watch() into a ring buffer the
UI polls. Start on open, stop on close."""
import threading, asyncio, collections
from . import conn
from pymobiledevice3.services.syslog import SyslogService

STATE = {"running": False, "error": None}
BUF = collections.deque(maxlen=4000)
SEQ = {"n": 0}
_stop = threading.Event()

async def _watch():
    ld = await conn.make()
    svc = SyslogService(ld)
    async for line in svc.watch():
        if _stop.is_set():
            break
        BUF.append((SEQ["n"], str(line))); SEQ["n"] += 1

def _run():
    STATE.update(running=True, error=None)
    try:
        asyncio.run(_watch())
    except Exception as e:
        STATE["error"] = str(e)
    finally:
        STATE["running"] = False

def start():
    if STATE["running"]:
        return {"ok": True, "already": True}
    _stop.clear(); BUF.clear(); SEQ["n"] = 0
    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True}

def stop():
    _stop.set()
    return {"ok": True}

def tail(since=0):
    rows = [(i, l) for (i, l) in list(BUF) if i >= since]
    nxt = (rows[-1][0] + 1) if rows else since
    return {"running": STATE["running"], "error": STATE["error"], "next": nxt,
            "lines": [l for (_i, l) in rows]}
