"""Start a built engine the way the app does and prove the three things a release depends on:
it reports its port, it answers over HTTP, and it exits by itself once its parent is gone.
Needs no iPhone.  python desktop/engine/smoke_engine.py <engine command...>"""
import json, os, queue, subprocess, sys, threading, time, urllib.request

BOOT_LIMIT, EXIT_LIMIT = 90, 20   # seconds


def start(cmd, parent_pid):
    env = dict(os.environ, ISYNC_PARENT_PID=str(parent_pid), ISYNC_NO_AUTOREGISTER="1")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True, errors="replace")
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(l) for l in p.stdout], daemon=True).start()
    return p, lines


def wait_port(p, lines):
    t0, seen = time.time(), []
    while time.time() - t0 < BOOT_LIMIT:
        try: line = lines.get(timeout=0.2)
        except queue.Empty:
            if p.poll() is not None: break
            continue
        seen.append(line.rstrip())
        if line.startswith("PORT "):
            return int(line.split()[1]), time.time() - t0
    sys.exit("FAIL: engine never printed its port. Output:\n" + "\n".join(seen[-40:]))


def main(cmd):
    p, lines = start(cmd, os.getpid())
    try:
        port, took = wait_port(p, lines)
        print(f"ok: engine up on port {port} after {took:.1f}s")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/connected", timeout=20) as r:
            body = json.load(r)
        assert "connected" in body and "mux" in body, body
        print(f"ok: /api/connected answered {body}")
    finally:
        p.kill(); p.wait()

    dead = subprocess.Popen([sys.executable, "-c", "pass"]); dead.wait()
    p, lines = start(cmd, dead.pid)
    try:
        t0 = time.time(); p.wait(timeout=BOOT_LIMIT + EXIT_LIMIT)
        print(f"ok: engine exited {time.time() - t0:.1f}s after finding its parent gone")
    except subprocess.TimeoutExpired:
        p.kill(); sys.exit("FAIL: engine kept running with its parent gone (would be left orphaned)")
    print("SMOKE PASS")


if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    main(sys.argv[1:])
