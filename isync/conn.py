import asyncio, threading
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.exceptions import NoDeviceConnectedError

SELECTED = None  # udid of the chosen device; None = first device

CONNECT_TIMEOUT = 6.0   # a flaky/disconnecting cable must not hang the lockdown handshake
OP_TIMEOUT = 12.0       # fast-fail: a stuck read must free the device lock quickly on unplug
PULL_TIMEOUT = 120.0    # the one long op: the ~89MB library snapshot pull

def set_device(udid):
    global SELECTED
    SELECTED = udid or None

async def make(serial=None):
    """Awaitable lockdown client for the given udid, else the selected one, else first.
    Bounded by CONNECT_TIMEOUT so a cable hiccup fails fast instead of hanging the handshake."""
    return await asyncio.wait_for(create_using_usbmux(serial=serial or SELECTED), CONNECT_TIMEOUT)

_LOCK = threading.Lock()  # ponytail: one device op at a time. A single iPhone chokes when
                          # several lockdown/AFC sessions hit it at once over one USB cable
                          # (HTTP 500 / stalls); serialize so reads never race the status poll.

def run(coro, timeout=OP_TIMEOUT):
    """Run a device coroutine under the device lock with an overall timeout, so sessions never
    overlap and a stalled read frees both the lock and the HTTP worker thread."""
    if not _LOCK.acquire(timeout=timeout):
        try: coro.close()
        except Exception: pass
        raise TimeoutError("iPhone is busy with another operation")
    try:
        return asyncio.run(asyncio.wait_for(coro, timeout))
    finally:
        _LOCK.release()

def connect():
    return run(make())

def require_device():
    try:
        return connect()
    except NoDeviceConnectedError:
        raise SystemExit("No iPhone found over USB. Plug it in, unlock it, and trust this Mac.")
    except (asyncio.TimeoutError, TimeoutError):
        raise SystemExit("iPhone did not respond over USB. Reconnect the cable, unlock, and trust this Mac.")
