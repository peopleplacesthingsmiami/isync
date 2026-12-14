import asyncio
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.exceptions import NoDeviceConnectedError

SELECTED = None  # udid of the chosen device; None = first device

def set_device(udid):
    global SELECTED
    SELECTED = udid or None

def make(serial=None):
    """Awaitable lockdown client for the given udid, else the selected one, else first."""
    return create_using_usbmux(serial=serial or SELECTED)

def connect():
    return asyncio.run(make())

def require_device():
    try:
        return connect()
    except NoDeviceConnectedError:
        raise SystemExit("No iPhone found over USB. Plug it in, unlock it, and trust this Mac.")
