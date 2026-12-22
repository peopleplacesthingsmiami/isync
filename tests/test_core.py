"""Unit tests for the pure logic in the newer modules (no device needed).
Run from the repo root: .venv/bin/python -m pytest  (needs pymobiledevice3 importable)."""
import gzip
from isync import data_export as dx
from isync import spyware


def _pb(field, blob):
    def ve(n):
        out = bytearray()
        while True:
            x = n & 0x7f; n >>= 7
            out.append(x | (0x80 if n else 0))
            if not n: break
        return bytes(out)
    return ve((field << 3) | 2) + ve(len(blob)) + blob


def test_varint_roundtrip():
    for n in (0, 1, 127, 128, 300, 16384, 2**31):
        buf = b""
        x = n
        while True:
            b = x & 0x7f; x >>= 7
            buf += bytes([b | (0x80 if x else 0)])
            if not x: break
        val, i = dx._varint(buf, 0)
        assert val == n and i == len(buf)


def test_note_text_decodes_body():
    text = "My Title\nBody line one.".encode()
    blob = gzip.compress(_pb(2, _pb(3, _pb(2, text))))  # Document=2 -> Note=3 -> noteText=2
    assert dx._note_text(blob) == "My Title\nBody line one."


def test_note_text_bad_input():
    assert dx._note_text(b"not gzip") is None


def test_safe_filename():
    assert dx._safe("A/B:c*?.txt") == "A_B_c_.txt"
    assert dx._safe("") == "note"


def test_time_conversions():
    # exports use local time, so compare in local time (no tzset: Windows has none)
    local = lambda t: __import__("datetime").datetime.fromtimestamp(t).isoformat(sep=" ", timespec="seconds")
    assert dx._unix(86400) == local(86400)
    assert dx._cocoa(0) == local(978307200)       # Cocoa epoch = 2001-01-01 UTC
    assert dx._cocoa("bad") == ""


def test_spyware_host_and_domain_match():
    assert spyware._host("https://sub.evil.com/path?q=1") == "sub.evil.com"
    doms = {"evil.com"}
    assert spyware._dom_hit("sub.evil.com", doms)
    assert spyware._dom_hit("evil.com", doms)
    assert not spyware._dom_hit("notevil.com", doms)
    assert not spyware._dom_hit("", doms)


def test_stix_pattern_extract():
    pat = spyware._PAT
    s = "[domain-name:value = 'bad.com'] AND [process:name = 'bh']"
    found = dict(pat.findall(s))
    assert found.get("domain-name") == "bad.com"
    assert found.get("process") == "bh"


# ---- cross-platform helpers (Windows port) ----
import os, sys, json, base64, subprocess, importlib.util
from io import BytesIO
import pytest
from isync import plat, ringtones, server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_cache_dir_per_os(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32"); monkeypatch.setenv("LOCALAPPDATA", "C:\\L")
    assert plat.cache_dir() == os.path.join("C:\\L", "com.pptm.isync", "cache")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert plat.cache_dir() == os.path.expanduser("~/Library/Caches/iSync")
    monkeypatch.setattr(sys, "platform", "linux"); monkeypatch.setenv("XDG_CACHE_HOME", "/x")
    assert plat.cache_dir() == os.path.join("/x", "iSync")


def test_reveal_per_os(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: calls.append(cmd))
    monkeypatch.setattr(os, "startfile", lambda p: calls.append(("startfile", p)), raising=False)
    f = tmp_path / "a b.txt"; f.write_text("x"); d, f = str(tmp_path), str(f)
    for osname in ("darwin", "win32", "linux"):
        monkeypatch.setattr(sys, "platform", osname); plat.reveal(d); plat.reveal(f)
    assert calls == [["open", d], ["open", "-R", f],
                     ("startfile", d), f'explorer /select,"{os.path.normpath(f)}"',
                     ["xdg-open", d], ["xdg-open", d]]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: 1 / 0)
    plat.reveal(f)  # a failed launch must never break the export that called it


def test_ffmpeg_lookup(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "L")
    winget = os.path.join("L", "Microsoft", "WinGet", "Links", "ffmpeg.exe")
    monkeypatch.setattr(ringtones.shutil, "which", lambda n: None)
    monkeypatch.setattr(ringtones.os.path, "exists", lambda p: p == winget)
    assert ringtones._ffmpeg() == winget
    monkeypatch.setattr(ringtones.os.path, "exists", lambda p: False)
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(RuntimeError, match="winget"): ringtones._ffmpeg()
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="brew"): ringtones._ffmpeg()
    monkeypatch.setattr(ringtones.shutil, "which", lambda n: "/x/ffmpeg")
    assert ringtones._ffmpeg() == "/x/ffmpeg"


def test_heic_thumb_without_sips(monkeypatch):
    """Off macOS a HEIC with no prebuilt thumbnail decodes through pillow_heif; sips is never run."""
    import pillow_heif
    from PIL import Image
    pillow_heif.register_heif_opener()
    b = BytesIO(); Image.new("RGB", (640, 480), (200, 30, 30)).save(b, "HEIF"); heic = b.getvalue()
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(server.library, "read_to", lambda paths, sink: [sink(p, heic) for p in paths])
    out = server._decode_thumbs(["/DCIM/100APPLE/IMG_0001.HEIC"], 256)["/DCIM/100APPLE/IMG_0001.HEIC"]
    im = Image.open(BytesIO(base64.b64decode(out.split(",", 1)[1])))
    assert im.format == "JPEG" and max(im.size) == 256
    assert server._sips_thumb(b"not an image", ".heic") is None and ran == []


def _make_latest():
    spec = importlib.util.spec_from_file_location("make_latest", os.path.join(ROOT, "desktop/engine/make_latest.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def test_latest_json_keeps_other_platform():
    ml = _make_latest()
    mac = ml.latest(None, "0.2.0", "n", "darwin-aarch64", "sigM", "urlM")
    both = ml.latest(mac, "0.2.0", "n", "windows-x86_64", "sigW", "urlW")
    assert both["platforms"] == {"darwin-aarch64": {"signature": "sigM", "url": "urlM"},
                                 "windows-x86_64": {"signature": "sigW", "url": "urlW"}}
    nxt = ml.latest(both, "0.3.0", "n", "darwin-aarch64", "s", "u")   # new version: old entries must not leak
    assert list(nxt["platforms"]) == ["darwin-aarch64"] and nxt["version"] == "0.3.0"


@pytest.mark.skipif(sys.platform == "win32", reason="fakes rustc/npm/uname with shell stubs")
@pytest.mark.parametrize("uname,triple,plat_key,sidecar,npm_args,art", [
    ("MINGW64_NT-10.0", "x86_64-pc-windows-msvc", "windows-x86_64", "isync-engine-x86_64-pc-windows-msvc.exe",
     "run build -- --bundles nsis", "nsis/iSync_{v}_x64-setup.exe"),
    ("Darwin", "aarch64-apple-darwin", "darwin-aarch64", "isync-engine-aarch64-apple-darwin",
     "run build", "macos/iSync.app.tar.gz"),
])
def test_latest_release_scripts(tmp_path, uname, triple, plat_key, sidecar, npm_args, art):
    """Run the real build_engine.sh + release.sh with rustc/npm/uname/python faked as each OS: the
    sidecar is staged under the name Tauri wants, npm gets the right bundle args, and latest.json
    gains this platform while keeping the other one from LATEST_PREV."""
    import shutil
    sb, bn = tmp_path / "repo", tmp_path / "bin"
    shutil.copytree(os.path.join(ROOT, "desktop/engine"), sb / "desktop/engine")
    (sb / "desktop/src-tauri").mkdir(parents=True); (sb / ".venv/bin").mkdir(parents=True); bn.mkdir()
    shutil.copy(os.path.join(ROOT, "desktop/src-tauri/tauri.conf.json"), sb / "desktop/src-tauri")
    ver = json.load(open(sb / "desktop/src-tauri/tauri.conf.json"))["version"]
    art = art.format(v=ver); exe = ".exe" if "windows" in triple else ""
    # PyInstaller's real output shape: a folder (exe + _internal) on Windows, one file on macOS
    pyi_out = ("mkdir -p dist/isync-engine/_internal; echo x > dist/isync-engine/isync-engine.exe; echo y > dist/isync-engine/_internal/f"
               if exe else "mkdir -p dist; echo x > dist/isync-engine")
    # importlib.metadata probe: pretend apple_compress exists only on macOS, as on the real systems
    fakepy = (f'case "$*" in *importlib.metadata*apple_compress) exit {1 if exe else 0};; '
              f'*PyInstaller*) echo "$*" > "{tmp_path}/pyi_args"; {pyi_out};; '
              f'*smoke_engine*) echo "$*" > "{tmp_path}/smoke_args";; '
              f'*check_min_macos*) echo "$*" > "{tmp_path}/minos_args";; '
              f'*make_latest*) exec {sys.executable} "$@";; esac')
    stubs = {
        bn / "rustc": f'echo "host: {triple}"',
        bn / "uname": f"echo {uname}",
        bn / "python3": fakepy, sb / ".venv/bin/python": fakepy,   # the defaults when ISYNC_PY is unset
        bn / "npm": f'echo "$*" > "{tmp_path}/npm_args"; b=src-tauri/target/release/bundle; mkdir -p $b/nsis $b/macos $b/dmg; '
                    f'echo x > $b/{art}; echo SIG > $b/{art}.sig; echo x > $b/dmg/iSync.dmg',
    }
    for p, body in stubs.items():
        p.write_text("#!/bin/bash\n" + body + "\n"); p.chmod(0o755)
    other = "darwin-aarch64" if plat_key.startswith("windows") else "windows-x86_64"
    prev = tmp_path / "prev.json"
    prev.write_text(json.dumps({"version": ver, "platforms": {other: {"signature": "OTHER", "url": "u"}}}))
    env = {k: v for k, v in os.environ.items() if k != "ISYNC_PY"}
    env.update(PATH=f"{bn}:{env['PATH']}", LATEST_PREV=str(prev))
    r = subprocess.run(["bash", "desktop/engine/release.sh"], cwd=sb, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (sb / "desktop/src-tauri/binaries" / sidecar).exists()
    assert open(tmp_path / "npm_args").read().strip() == npm_args
    pyi = open(tmp_path / "pyi_args").read()
    assert ("--copy-metadata apple_compress" in pyi) == (not exe) and "--copy-metadata pymobiledevice3" in pyi
    assert ("--onedir" if exe else "--onefile") in pyi
    assert (sb / "desktop/src-tauri/binaries/_internal/f").exists() == bool(exe)   # Windows ships the folder beside the exe
    assert open(tmp_path / "smoke_args").read().strip().endswith("binaries/" + sidecar)   # the built engine was smoke-tested
    assert (tmp_path / "minos_args").exists() == (not exe)   # macOS builds are checked against the supported macOS range
    doc = json.load(open(sb / "desktop/src-tauri/target/release/bundle/latest.json"))
    assert doc["platforms"][other]["signature"] == "OTHER"
    mine = doc["platforms"][plat_key]
    assert mine["signature"] == "SIG" and mine["url"].endswith(f"/releases/download/v{ver}/{os.path.basename(art)}")


def test_pid_alive_tracks_a_real_process():
    """Runs on the real OS in CI (Windows included): alive while running, dead once it exits."""
    from isync import plat
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert plat.pid_alive(p.pid) and plat.pid_alive(os.getpid())
    finally:
        p.kill(); p.wait()
    assert not plat.pid_alive(p.pid)


def test_mux_ok_only_probes_on_windows(monkeypatch):
    import socket
    from isync import device
    monkeypatch.setattr(device.sys, "platform", "darwin")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no probe off Windows")))
    assert device.mux_ok()
    monkeypatch.setattr(device.sys, "platform", "win32")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError()))
    assert not device.mux_ok()
    class S:
        def close(self): pass
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: S())
    assert device.mux_ok()


def test_wifi_only_phone_is_not_connected(monkeypatch):
    from types import SimpleNamespace as D
    from pymobiledevice3 import usbmux
    from isync import device
    monkeypatch.setattr(usbmux, "list_devices", lambda: [D(serial="A", connection_type="Network")])
    assert device.connected() is False
    monkeypatch.setattr(usbmux, "list_devices", lambda: [D(serial="A", connection_type="Network"),
                                                         D(serial="A", connection_type="USB")])
    assert device._mux_serials() == ["A"]
