"""Device tools over diagnostics_relay + lockdown: restart, shut down, export info / IO registry."""
import asyncio, os, json, subprocess
from . import conn, device
from pymobiledevice3.services.diagnostics import DiagnosticsService

_OUT = os.path.expanduser("~/Downloads/iSync")

async def _diag(method, **kw):
    ld = await conn.make()
    async with DiagnosticsService(ld) as d:
        return await getattr(d, method)(**kw)

def restart():
    asyncio.run(_diag("restart")); return {"ok": True}

def shutdown():
    asyncio.run(_diag("shutdown")); return {"ok": True}

def _write(name, text):
    os.makedirs(_OUT, exist_ok=True)
    fp = os.path.join(_OUT, name)
    with open(fp, "w") as f: f.write(text)
    try: subprocess.Popen(["open", "-R", fp])
    except Exception: pass
    return fp

def export_info():
    r = device.full_info(); info = r.get("info") or device.info()
    name = (info.get("DeviceName") or "iPhone")
    lines = [f"{k}: {v}" for k, v in sorted(info.items()) if not isinstance(v, (bytes, dict, list))]
    fp = _write(f"{name} - Device Info.txt", "\n".join(lines))
    return {"ok": True, "path": fp}

def export_processes():
    from pymobiledevice3.services.os_trace import OsTraceService
    async def go():
        ld = await conn.make()
        async with OsTraceService(ld) as svc:
            return await svc.get_pid_list()
    data = asyncio.run(go())
    fp = _write("Process List.json", json.dumps(data, indent=2, default=str))
    return {"ok": True, "path": fp}

def export_crash_reports():
    from pymobiledevice3.services.crash_reports import CrashReportsManager
    folder = os.path.join(_OUT, "Crash Reports")
    os.makedirs(folder, exist_ok=True)
    async def go():
        ld = await conn.make()
        async with CrashReportsManager(ld) as cr:
            out = []
            try:
                paths = await cr.ls("/", depth=20)
            except Exception:
                paths = []
            for pth in paths:
                try:
                    data = await cr.afc.get_file_contents(pth)
                    fn = os.path.basename(pth.rstrip("/")) or "report"
                    dst = os.path.join(folder, fn); k = 1
                    while os.path.exists(dst):
                        stem, ext = os.path.splitext(os.path.join(folder, fn)); dst = f"{stem} ({k}){ext}"; k += 1
                    with open(dst, "wb") as f: f.write(bytes(data))
                    out.append(fn)
                except Exception:
                    pass
            return out
    files = asyncio.run(go())
    try: subprocess.Popen(["open", folder])
    except Exception: pass
    return {"ok": True, "count": len(files), "path": folder}

def export_unified_logs():
    from pymobiledevice3.services.os_trace import OsTraceService
    os.makedirs(_OUT, exist_ok=True)
    fp = os.path.join(_OUT, "Unified Logs.logarchive")
    async def go():
        ld = await conn.make()
        async with OsTraceService(ld) as svc:
            with open(fp, "wb") as out:
                await svc.create_archive(out)
    asyncio.run(go())
    try: subprocess.Popen(["open", "-R", fp])
    except Exception: pass
    return {"ok": True, "path": fp}

def export_ioreg():
    data = asyncio.run(_diag("ioregistry"))
    fp = _write("IO Registry.json", json.dumps(data, indent=2, default=str))
    return {"ok": True, "path": fp}

async def _battery():
    ld = await conn.make()
    async with DiagnosticsService(ld) as d:
        return await d.get_battery()

def battery():
    try:
        raw = asyncio.run(_battery()) or {}
    except Exception as e:
        return {"error": str(e)}
    g = lambda *ks: next((raw[k] for k in ks if raw.get(k) is not None), None)
    design = g("DesignCapacity")
    maxc = g("AppleRawMaxCapacity", "NominalChargeCapacity", "MaxCapacity")
    cyc = g("CycleCount")
    temp = g("Temperature")
    health = round(100 * maxc / design) if (design and maxc) else None
    return {"cycle_count": cyc, "health_pct": health,
            "design_capacity_mah": design, "max_capacity_mah": maxc,
            "temperature_c": (round(temp / 100, 1) if temp else None),
            "is_charging": bool(g("IsCharging"))}
