#!/usr/bin/env python3
"""iSync MCP server (stdio JSON-RPC). Spawns the iSync engine (python -m isync.server) and
proxies MCP tool calls to its HTTP API, so every feature the app has is driveable as a tool.
Stdlib only. ponytail: thin proxy over the existing engine; no logic duplicated here.

Register in Claude desktop config (mcpServers):
  "isync": { "command": "<repo>/.venv/bin/python", "args": ["<repo>/isync_mcp.py"] }
Note: don't run a heavy sync here while the iSync app is mid-sync on the same device."""
import sys, json, os, subprocess, threading, base64, urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
_ENGINE = {"proc": None, "base": None}

def _engine():
    e = _ENGINE
    if e["base"]:
        return e["base"]
    if e["proc"] and e["proc"].poll() is None:
        return e["base"]
    # prefer the engine the iSync app is already running (its MCP server shares the HTTP handler)
    # so we never start a second engine that would contend for the device
    import socket
    fixed = int(os.environ.get("ISYNC_MCP_PORT", "19173"))
    try:
        sock = socket.create_connection(("127.0.0.1", fixed), timeout=0.6); sock.close()
        e["base"] = "http://127.0.0.1:" + str(fixed)
        return e["base"]
    except Exception:
        pass
    env = dict(os.environ, ISYNC_NO_AUTOREGISTER="1")
    proc = subprocess.Popen([sys.executable, "-m", "isync.server"], cwd=HERE, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    base = None
    for _ in range(200):
        line = proc.stdout.readline()
        if not line:
            break
        if line.startswith("PORT "):
            base = "http://127.0.0.1:" + line.split()[1].strip()
            break
    if not base:
        raise RuntimeError("engine did not report a port")
    threading.Thread(target=lambda: [l for l in iter(proc.stdout.readline, "")], daemon=True).start()
    e["proc"], e["base"] = proc, base
    return base

def _http(method, path, query=None, body=None, timeout=1200):
    url = _engine() + path
    if query:
        url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")

def _ensure_device():
    try:
        d = _http("GET", "/api/device")
        if d and (d.get("DeviceName") or d.get("udid")):
            return
    except Exception:
        pass
    devs = (_http("GET", "/api/devices") or {}).get("devices", [])
    if devs:
        _http("POST", "/api/select", body={"udid": devs[0].get("udid")})

sys.path.insert(0, HERE)
from isync.mcp import TOOLS, TOOL_SCHEMAS, BY_NAME  # one source of truth

def dispatch(name, args):
    if name not in BY_NAME:
        raise RuntimeError("unknown tool: " + name)
    m, path, spec = BY_NAME[name]
    if name == "isync_api":
        meth = (args.get("method") or "GET").upper()
        if meth != "GET" or args.get("path") not in ("/api/devices",):
            if args.get("path") not in ("/api/devices", "/api/select"):
                _ensure_device()
        return _http(meth, args["path"], args.get("query"), args.get("body"))
    if path not in ("/api/devices", "/api/select"):
        _ensure_device()
    query, body = {}, None
    for k in spec.get("q", []):
        if args.get(k) is not None: query[k] = args[k]
    bkeys = spec.get("b", []) + spec.get("arr", [])
    if spec.get("raw"):
        body = {k: v for k, v in args.items() if k != "_"}
        if "_" in args and isinstance(args["_"], dict): body.update(args["_"])
    elif bkeys:
        body = {k: args[k] for k in bkeys if args.get(k) is not None} or ({} if m == "POST" else None)
    if "file" in spec:
        arg, key = spec["file"]
        with open(args[arg], "rb") as f:
            data = f.read()
        body = body or {}
        body[key] = base64.b64encode(data).decode()
        body["name"] = os.path.basename(args[arg])
    if m == "POST" and body is None:
        body = {}
    return _http(m, path, query or None, body)

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()

def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        mid = msg.get("id"); method = msg.get("method")
        if method == "initialize":
            pv = (msg.get("params") or {}).get("protocolVersion") or "2024-11-05"
            send({"jsonrpc":"2.0","id":mid,"result":{"protocolVersion":pv,
                  "capabilities":{"tools":{}},"serverInfo":{"name":"isync","version":"1.0"}}})
        elif method == "tools/list":
            send({"jsonrpc":"2.0","id":mid,"result":{"tools":TOOL_SCHEMAS}})
        elif method == "tools/call":
            p = msg.get("params") or {}
            try:
                res = dispatch(p.get("name"), p.get("arguments") or {})
                txt = json.dumps(res)
                send({"jsonrpc":"2.0","id":mid,"result":{"content":[{"type":"text","text":txt[:100000]}]}})
            except Exception as e:
                send({"jsonrpc":"2.0","id":mid,"result":{"content":[{"type":"text","text":"error: "+str(e)}],"isError":True}})
        elif mid is not None:
            send({"jsonrpc":"2.0","id":mid,"error":{"code":-32601,"message":"method not found"}})

if __name__ == "__main__":
    main()
