"""Device info. All queries run inside ONE event loop with the client they use, because the
lockdown connection is bound to the loop it was created on (querying it from another loop fails
with 'attached to a different loop')."""
import asyncio
from . import conn
from pymobiledevice3.services.afc import AfcService

MODELS = {"iPhone18,2":"iPhone 17 Pro Max","iPhone18,1":"iPhone 17 Pro","iPhone17,2":"iPhone 16 Pro Max",
          "iPhone17,1":"iPhone 16 Pro","iPhone16,2":"iPhone 15 Pro Max","iPhone16,1":"iPhone 15 Pro"}
KEYS = ["DeviceName","ProductType","ProductVersion","BuildVersion","SerialNumber","UniqueDeviceID",
        "ModelNumber","HardwareModel","RegionInfo","RegulatoryModelNumber","PhoneNumber",
        "CPUArchitecture","DeviceColor","TimeZone","WiFiAddress","BluetoothAddress","DeviceClass"]

async def _collect(udid=None):
    ld = await conn.make(serial=udid)
    v = ld.all_values or {}
    out = {k: v.get(k) for k in KEYS if v.get(k) not in (None, "")}

    async def dom(d):
        try: return await ld.get_value(domain=d)
        except Exception: return None

    disk = await dom("com.apple.disk_usage") or {}
    for k in ("TotalDiskCapacity", "TotalDataCapacity"):
        if disk.get(k): out[k] = disk[k]
    # AmountDataAvailable is the real free space; TotalDataAvailable / AFC FSFreeBytes over-report
    # (they count purgeable space). iMazing uses AmountDataAvailable too.
    if disk.get("AmountDataAvailable") is not None:
        out["TotalDataAvailable"] = int(disk["AmountDataAvailable"])
    elif disk.get("TotalDataAvailable") is not None:
        out["TotalDataAvailable"] = int(disk["TotalDataAvailable"])
    if "TotalDiskCapacity" not in out:
        try:
            di = await AfcService(ld).get_device_info() or {}
            if di.get("FSTotalBytes"):
                out["TotalDiskCapacity"] = int(di["FSTotalBytes"])
                if "TotalDataAvailable" not in out:
                    out["TotalDataAvailable"] = int(di.get("FSFreeBytes", 0))
        except Exception:
            pass

    bat = await dom("com.apple.mobile.battery") or {}
    if bat.get("BatteryCurrentCapacity") is not None:
        out["BatteryCurrentCapacity"] = bat["BatteryCurrentCapacity"]
    out["BatteryIsCharging"] = bool(bat.get("ExternalConnected") or bat.get("FullyCharged"))
    out["ModelName"] = MODELS.get(out.get("ProductType", ""), out.get("ProductType", ""))
    return out

def info(udid=None):
    return asyncio.run(_collect(udid))

async def _rename(name, udid=None):
    ld = await conn.make(serial=udid)
    await ld.set_value(name, key="DeviceName")
    return {"ok": True, "name": name}

def rename(name, udid=None):
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "name is empty"}
    return asyncio.run(_rename(name, udid))

def _mux_serials():
    import inspect
    from pymobiledevice3 import usbmux
    fn = getattr(usbmux, "list_devices", None)
    if fn is None: return []
    lst = fn()
    if inspect.iscoroutine(lst): lst = asyncio.run(lst)
    out = []
    for d in lst:
        s = getattr(d, "serial", None) or getattr(d, "udid", None)
        if s: out.append(s)
    return list(dict.fromkeys(out))

def devices():
    """All connected devices, with a little detail for the picker."""
    out = []
    for s in _mux_serials():
        try:
            i = info(s)
            out.append({"udid": s, "name": i.get("DeviceName") or "iPhone",
                        "model": i.get("ModelName") or "", "ios": i.get("ProductVersion") or "",
                        "battery": i.get("BatteryCurrentCapacity")})
        except Exception:
            out.append({"udid": s, "name": "iPhone", "model": "", "ios": "", "battery": None})
    return out
