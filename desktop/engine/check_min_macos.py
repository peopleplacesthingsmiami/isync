"""Fail the build if the engine needs a newer macOS than the app says it supports.

A PyInstaller binary carries the Python it was built with. Homebrew's Python (and its OpenSSL,
SQLite, zstd) is compiled for the macOS of the machine it is installed on, so an engine built from
a Homebrew venv only loads on that macOS or newer: the window opens, the engine dies, no device is
ever found. Build the release venv from the python.org installer instead (see BUILD.md).

  python desktop/engine/check_min_macos.py <one-file engine> [max macOS, default: tauri.conf.json]"""
import json, os, struct, sys


def slices(data):
    """Yield (arch, minimum macOS as a (major, minor) tuple) for each Mach-O slice in data."""
    def one(off):
        if len(data) < off + 32 or struct.unpack_from("<I", data, off)[0] != 0xFEEDFACF: return
        cputype, ncmds = struct.unpack_from("<i", data, off + 4)[0], struct.unpack_from("<I", data, off + 16)[0]
        arch = {0x0100000C: "arm64", 0x01000007: "x86_64"}.get(cputype & 0xFFFFFFFF, hex(cputype))
        p = off + 32
        for _ in range(ncmds):
            cmd, size = struct.unpack_from("<II", data, p)
            if cmd in (0x32, 0x24):                      # LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX
                v = struct.unpack_from("<I", data, p + (12 if cmd == 0x32 else 8))[0]
                yield arch, (v >> 16, (v >> 8) & 255)
            p += size
    if len(data) < 8: return
    magic = struct.unpack_from(">I", data, 0)[0]
    if magic in (0xCAFEBABE, 0xCAFEBABF):                # universal binary: check every slice
        for i in range(struct.unpack_from(">I", data, 4)[0]):
            yield from one(struct.unpack_from(">I", data, 16 + i * 20)[0] if magic == 0xCAFEBABE
                           else struct.unpack_from(">Q", data, 16 + i * 32)[0])
    else:
        yield from one(0)


def main(path, limit):
    from PyInstaller.archive.readers import CArchiveReader
    too_new = [(v, "(the engine binary itself)") for _, v in slices(open(path, "rb").read()) if v > limit]
    ar = CArchiveReader(path)
    for name in ar.toc:
        if not (name.endswith((".so", ".dylib")) or name.rsplit("/", 1)[-1] == "Python"): continue
        try: data = ar.extract(name)
        except Exception: continue
        too_new += [(v, name) for _, v in slices(data) if v > limit]
    lim = ".".join(map(str, limit))
    if not too_new:
        print(f"ok: every library in the engine runs on macOS {lim} or later"); return 0
    worst = max(v for v, _ in too_new)
    print(f"FAIL: the app claims macOS {lim}+, but {len(too_new)} libraries in the engine need up to macOS "
          f"{worst[0]}.{worst[1]}. On older Macs the engine will not load.")
    for v, n in sorted(too_new, reverse=True)[:8]: print(f"   macOS {v[0]}.{v[1]}+  {n}")
    print("   Cause: the build venv comes from a Python compiled for this Mac only (Homebrew).\n"
          "   Fix: make the release venv from the python.org installer's Python. See BUILD.md.")
    return 1


if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    if len(sys.argv) > 2: want = sys.argv[2]
    else:
        conf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../src-tauri/tauri.conf.json")
        want = json.load(open(conf))["bundle"]["macOS"]["minimumSystemVersion"]
    sys.exit(main(sys.argv[1], tuple(int(x) for x in (want.split(".") + ["0"])[:2])))
