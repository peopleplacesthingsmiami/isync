"""Device info. All queries run inside ONE event loop with the client they use, because the
lockdown connection is bound to the loop it was created on (querying it from another loop fails
with 'attached to a different loop')."""
import asyncio, sys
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
    return conn.run(_collect(udid))

async def _rename(name, udid=None):
    ld = await conn.make(serial=udid)
    await ld.set_value(name, key="DeviceName")
    return {"ok": True, "name": name}

def rename(name, udid=None):
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "name is empty"}
    return conn.run(_rename(name, udid))

def _mux_serials():
    import inspect
    from pymobiledevice3 import usbmux
    fn = getattr(usbmux, "list_devices", None)
    if fn is None: return []
    lst = fn()
    if inspect.iscoroutine(lst): lst = asyncio.run(lst)  # lock-free: Mac-side usbmux list, not a phone session
    out = []
    for d in lst:
        # USB only: with Wi-Fi sync on, usbmux also lists phones that are merely on the same network
        if getattr(d, "connection_type", "USB") != "USB": continue
        s = getattr(d, "serial", None) or getattr(d, "udid", None)
        if s: out.append(s)
    return list(dict.fromkeys(out))

def mux_ok():
    """Is Apple's device service reachable? macOS ships usbmuxd. Windows only has it once the
    Apple Devices app or iTunes is installed (Apple Mobile Device Service, 127.0.0.1:27015)."""
    if sys.platform != "win32": return True
    import socket
    try:
        socket.create_connection(("127.0.0.1", 27015), timeout=0.5).close(); return True
    except OSError:
        return False

def connected():
    """Cheap 'is a phone plugged in' check: usbmux device list only, no lockdown handshake,
    so the 4s UI poll doesn't open a full session every tick and race real reads."""
    try: return len(_mux_serials()) > 0
    except Exception: return False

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


# ---- full device info (iMazing-style): root lockdown values + extra service domains ----
_FULL_DOMAINS = [
    "com.apple.disk_usage", "com.apple.mobile.battery", "com.apple.international",
    "com.apple.mobile.iTunes", "com.apple.fmip", "com.apple.mobile.backup",
    "com.apple.mobile.data_sync", "com.apple.mobile.chaperone",
    "com.apple.mobile.wireless_lockdown", "com.apple.mobile.user_preferences",
    "com.apple.mobile.software_behavior", "com.apple.purplebuddy",
]
_FULL_KEYS = [
    "InternationalMobileEquipmentIdentity", "InternationalMobileEquipmentIdentity2",
    "IntegratedCircuitCardIdentity", "InternationalMobileSubscriberIdentity",
    "MobileEquipmentIdentifier", "PhoneNumber", "BasebandVersion", "BasebandSerialNumber",
    "FirmwareVersion", "ActivationState", "EthernetAddress", "CarrierBundleInfoArray",
]

_FULL_EXCLUDE = {"FairPlayCertificate", "NANDInfo"}

def _conv(v):
    import base64
    if isinstance(v, bool) or isinstance(v, (int, float, str)): return v
    if isinstance(v, (bytes, bytearray)):
        try: return base64.b64encode(bytes(v)).decode()
        except Exception: return None
    return None

async def _full(udid=None):
    ld = await conn.make(serial=udid)
    out = {}
    for k, v in (ld.all_values or {}).items():
        if k in _FULL_EXCLUDE: continue
        cv = _conv(v)
        if cv is not None and cv != "": out[k] = cv
    async def dom(d):
        try: return await ld.get_value(domain=d)
        except Exception: return None
    for dm in _FULL_DOMAINS:
        v = await dom(dm)
        if isinstance(v, dict):
            for k, val in v.items():
                if k in out: continue
                cv = _conv(val)
                if cv is not None and cv != "": out[k] = cv
    for key in _FULL_KEYS:
        if key in out: continue
        try:
            cv = _conv(await ld.get_value(key=key))
            if cv is not None and cv != "": out[key] = cv
        except Exception:
            pass
    out["ModelName"] = MODELS.get(out.get("ProductType", ""), out.get("ProductType", ""))
    return out

def full_info(udid=None):
    try:
        return {"info": conn.run(_full(udid))}
    except Exception as e:
        return {"error": str(e), "info": {}}
