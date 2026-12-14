"""AFC file access on the media partition (/var/mobile/Media: DCIM, iTunes_Control, ...).
pymobiledevice3 v11 AFC calls are async, so each command runs in one event loop and awaits,
tolerating sync returns across versions."""
import os, asyncio, inspect
from pymobiledevice3.lockdown import create_using_usbmux
from . import conn
from pymobiledevice3.services.afc import AfcService

async def _aw(x):
    return await x if inspect.isawaitable(x) else x

async def _client():
    return AfcService(await _aw(conn.make()))

def ls(_ld, path="/"):
    asyncio.run(_als(path))

async def _als(path):
    afc = await _client()
    for name in await _aw(afc.listdir(path)):
        full = path.rstrip("/") + "/" + name
        try:
            st = await _aw(afc.stat(full))
            kind = "d" if st.get("st_ifmt") == "S_IFDIR" else "f"
            size = st.get("st_size", "")
        except Exception:
            kind, size = "?", ""
        print(f"{kind} {str(size):>12} {name}")

def pull(_ld, remote, local):
    asyncio.run(_apull_root(remote, local))

async def _apull_root(remote, local):
    await _apull(await _client(), remote, local)

async def _apull(afc, remote, local):
    st = await _aw(afc.stat(remote))
    if st.get("st_ifmt") == "S_IFDIR":
        os.makedirs(local, exist_ok=True)
        for name in await _aw(afc.listdir(remote)):
            if name in (".", ".."): continue
            await _apull(afc, remote.rstrip("/") + "/" + name, os.path.join(local, name))
    else:
        os.makedirs(os.path.dirname(local) or ".", exist_ok=True)
        data = await _aw(afc.get_file_contents(remote))
        with open(local, "wb") as f: f.write(data)
        print(f"pulled {remote} ({len(data)} bytes)")

def push(_ld, local, remote):
    asyncio.run(_apush(local, remote))

async def _apush(local, remote):
    afc = await _client()
    with open(local, "rb") as f: data = f.read()
    await _aw(afc.set_file_contents(remote, data))
    print("pushed", remote)
