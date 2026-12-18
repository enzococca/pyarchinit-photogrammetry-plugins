"""A small MCP server on stdio for the tests of the client: it answers as rust-blender-mcp does
(one JSON per line), and misbehaves on request.

    python fake_mcp_server.py [--mute] [--stubborn]

``--mute`` never answers; ``--stubborn`` ignores the end of its input and the request to terminate.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

TOOLS = ["echo", "plain", "pair", "fail", "hang", "noisy", "chatty", "deaf", "seen", "both", "die", "shut"]


def send(message) -> None:
    sys.stdout.write((message if isinstance(message, str) else json.dumps(message)) + "\n")
    sys.stdout.flush()


def content(*texts, **more) -> dict:
    return {"content": [{"type": "text", "text": t} for t in texts], **more}


def hang() -> None:
    while True:
        time.sleep(60)


def main() -> None:
    if "--stubborn" in sys.argv:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    seen = []  # the notifications received
    for line in sys.stdin:
        msg = json.loads(line)
        method, ident, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if "--mute" in sys.argv:
            continue
        if ident is None:
            seen.append({"method": method, "params": params})
        elif method == "initialize":
            assert params["protocolVersion"] and params["clientInfo"]["name"]
            send({"jsonrpc": "2.0", "id": ident, "result": {
                "protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake", "version": "0"}}})
        elif method == "tools/list":  # in two pages
            page = int(params.get("cursor") or 0)
            tools = [{"name": n, "description": n, "inputSchema": {"type": "object"}}
                     for n in (TOOLS[3:] if page else TOOLS[:3])]
            send({"jsonrpc": "2.0", "id": ident, "result": {"tools": tools, **({} if page else {"nextCursor": "1"})}})
        elif method == "tools/call":
            call(ident, params["name"], params["arguments"], seen)
    if "--stubborn" in sys.argv:
        hang()


def call(ident, name, args, seen) -> None:
    if name == "echo":
        result = content(json.dumps({"pid": os.getpid(), **args}))
    elif name == "plain":
        result = content("two objects", "42")
        result["content"].append({"type": "image", "data": "", "mimeType": "image/png"})
    elif name == "pair":
        result = content("made", '{"name": "Cube"}')
    elif name == "fail":
        result = content("no object called Wall", isError=True)
    elif name == "hang":  # says it is busy, then never answers; the calls after it are answered
        Path(args["busy"]).write_text("busy")
        return
    elif name == "noisy":  # more than a pipe holds
        sys.stderr.write("x" * 1_000_000 + "\n")
        sys.stderr.flush()
        result = content('{"ok": true}')
    elif name == "chatty":  # everything the client has to skip, then the answer
        send("not JSON")
        send([1, 2])
        send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {"progress": 1}})
        send({"jsonrpc": "2.0", "id": ident, "method": "ping"})  # a request of the server, not the answer
        send({"jsonrpc": "2.0", "id": ident + 1000, "result": content('{"ok": false}')})
        send({"jsonrpc": "2.0", "id": ["odd"], "result": {}})
        result = content('{"ok": true}')
    elif name == "deaf":  # stops reading its input
        hang()
    elif name == "seen":
        result = content(json.dumps({"seen": seen}))
    elif name == "both":  # the text and the data apart, as rust-blender-mcp sends them
        result = content(*args["texts"], structuredContent=args["data"], isError=args.get("fails", False))
    elif name == "die":
        sys.stderr.write(args["said"])
        sys.stderr.flush()
        os._exit(3)
    elif name == "shut":  # closes its input and stays
        os.close(0)
        send({"jsonrpc": "2.0", "id": ident, "result": content('{"ok": true}')})
        hang()
    else:
        send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": f"tool not found: {name}"}})
        return
    send({"jsonrpc": "2.0", "id": ident, "result": result})


if __name__ == "__main__":
    main()
