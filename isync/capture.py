"""Watch the phone's AirTraffic sync staging dir and grab Sync_*.plist / .cig files
the instant iMazing writes them, before the phone consumes them. Read-only: never writes
to the phone. pymobiledevice3 v11 is async, so this runs in one event loop and awaits
each call (tolerating sync returns too, across versions)."""
import os, time, hashlib, plistlib, asyncio, inspect
from pymobiledevice3.lockdown import create_using_usbmux
from . import conn
from pymobiledevice3.services.afc import AfcService

WATCH = ["/iTunes_Control/Sync/Media", "/iTunes_Control/Ringtones/Sync",
         "/iTunes_Control/Ringtones", "Airlock/Media", "Airlock/Media/Ringtones"]

async def _aw(x):
    return await x if inspect.isawaitable(x) else x

def capture(_ld, dest, poll=0.12):
    asyncio.run(_amain(dest, poll))

async def _amain(dest, poll):
    ld = await _aw(conn.make())
    afc = AfcService(ld)
    os.makedirs(dest, exist_ok=True)
    seen, grabbed = {}, []
    print(f"watching {', '.join(WATCH)}  ->  {dest}")
    print("now do ONE action in iMazing (add track / create playlist / rename / delete). Ctrl-C when done.\n")
    try:
        while True:
            for base in WATCH:
                try:
                    names = await _aw(afc.listdir(base))
                except Exception:
                    names = []
                for name in names:
                    if name in (".", ".."): continue
                    remote = base + "/" + name
                    try:
                        data = await _aw(afc.get_file_contents(remote))
                    except Exception:
                        continue
                    if not data: continue
                    h = hashlib.sha256(data).hexdigest()
                    if seen.get(remote) == h: continue
                    seen[remote] = h
                    stamp = time.strftime("%H%M%S") + f"_{int(time.time()*1000)%1000:03d}"
                    local = os.path.join(dest, f"{stamp}__{name}")
                    with open(local, "wb") as f: f.write(data)
                    grabbed.append(local)
                    print(f"  grabbed {remote}  ({len(data)} bytes)  -> {os.path.basename(local)}")
            await asyncio.sleep(poll)
    except KeyboardInterrupt:
        pass
    _summary(grabbed)

def _summary(grabbed):
    print(f"\n=== captured {len(grabbed)} file(s) ===")
    for p in grabbed:
        n = os.path.basename(p)
        if n.endswith(".plist"):
            try:
                with open(p, "rb") as f: root = plistlib.load(f)
                ops = root.get("operations", []) if isinstance(root, dict) else []
                names = [o.get("operation") for o in ops if isinstance(o, dict)]
                print(f"\n{n}: revision={root.get('revision') if isinstance(root,dict) else '?'} ops={names}")
                for o in ops:
                    if isinstance(o, dict):
                        print(f"    {o.get('operation')}: keys={sorted(o.keys())}")
            except Exception as e:
                print(f"\n{n}: not a readable plist ({e})")
        elif n.endswith(".cig"):
            b = open(p, "rb").read()
            print(f"\n{n}: {len(b)} bytes, first=0x{b[0]:02x}, hex={b.hex()}")
    if not grabbed:
        print("nothing captured. iMazing may have consumed the files faster than the poll, "
              "or wrote them elsewhere. Tell me and I'll tighten the poll or point at iMazing's local staging.")
