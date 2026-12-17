"""A small client of the Model Context Protocol: one server started as a process and spoken to on its
standard input and output, one JSON-RPC message per line, with the standard library only.

Nothing here waits without a limit. Three threads serve the pipes - one writes, one reads the answers,
one empties the server's stderr - so that a server that stops reading, stops answering or fills a pipe
never blocks the program, on Windows too, where pipes have no ``select``. A caller only waits for its
own answer, at most ``timeout`` seconds, from any thread.
"""
from __future__ import annotations

import itertools
import json
import queue
import subprocess
import threading
import time

from .texts import t

PROTOCOL = "2025-06-18"
GRACE = 3.0  # seconds a server has to end by itself, then again after being asked to terminate


class _Failure(Exception):
    """No result for a request; the message says why."""


class McpClient:
    """One MCP server, started by :meth:`start` and ended by :meth:`close`; a client is not started twice.

    ``env`` is the whole environment of the server (``None``: the one of the program).
    """

    def __init__(self, command: list[str], env: dict | None = None, timeout: float = 60):
        self.command, self.env, self.timeout = [str(c) for c in command], env, timeout
        self._process: subprocess.Popen | None = None
        self._outgoing: queue.SimpleQueue = queue.SimpleQueue()  # lines to write, None to end
        self._ids = itertools.count(1)
        self._pending: dict[int, queue.SimpleQueue] = {}  # the requests waiting, by id
        self._lock = threading.Lock()
        self._ended = False  # the server answers no more
        self._stderr = b""  # the last it wrote there

    # -- life of the server ---------------------------------------------------------------------

    def start(self) -> None:
        """The server started and greeted; raises ``RuntimeError`` (and leaves no process) when it cannot be."""
        if self._process is not None:
            raise RuntimeError(t("Il server MCP è già stato avviato", "The MCP server was already started"))
        try:
            self._process = subprocess.Popen(
                self.command, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                close_fds=False,  # posix_spawn: a fork after SpatiaLite is loaded kills the program on macOS
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise RuntimeError(t("Il server MCP non si avvia: {0}", "The MCP server does not start: {0}").format(exc)) from exc
        threads = [threading.Thread(target=f, args=(self._process,), name=f"mcp-{f.__name__}", daemon=True)
                   for f in (self._write, self._read, self._drain)]
        for thread in threads:
            thread.start()
        try:
            self._request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                         "clientInfo": {"name": "pyarchinit-photogrammetry", "version": "1"}})
        except _Failure as exc:
            self.close()
            threads[2].join(GRACE)  # the reason is often on stderr
            said = self._stderr.decode("utf-8", "replace").strip()
            raise RuntimeError("\n".join(filter(None, [str(exc), said]))) from exc
        self._send({"method": "notifications/initialized"})

    def alive(self) -> bool:
        """The server is running and can answer."""
        return self._process is not None and not self._ended and self._process.poll() is None

    def close(self) -> None:
        """The server ended - by the end of its input, else terminated, else killed - and no other process."""
        self._end()  # the writer closes the input of the server once it has written the rest
        process = self._process
        if process is None:
            return
        for stop in (lambda: None, process.terminate, process.kill):
            stop()
            try:
                process.wait(GRACE)
                return
            except subprocess.TimeoutExpired:
                continue

    # -- the protocol ---------------------------------------------------------------------------

    def tools(self) -> list[dict]:
        """The tools of the server as it describes them (``name``, ``description``, ``inputSchema``);
        raises ``RuntimeError`` when it does not answer."""
        tools, params, deadline = [], {}, time.monotonic() + self.timeout
        try:
            while True:
                page = self._request("tools/list", params, deadline)
                tools += page.get("tools") or []
                if not page.get("nextCursor"):
                    return tools
                params = {"cursor": page["nextCursor"]}
        except _Failure as exc:
            raise RuntimeError(str(exc)) from exc

    def call(self, name: str, arguments: dict) -> dict:
        """The answer of a tool, always a dictionary: the JSON object of its text; ``{"text": ...}`` for
        plain text; ``{"content": ...}`` for a JSON list or for JSON among other texts; ``{"error": message}``
        when the tool, the server or the connection fails. Images are left out."""
        try:
            result = self._request("tools/call", {"name": name, "arguments": arguments})
        except _Failure as exc:
            return {"error": str(exc)}
        texts = [str(c.get("text") or "") for c in result.get("content") or []
                 if isinstance(c, dict) and c.get("type") == "text"]
        joined = "\n".join(texts)
        if result.get("isError"):
            return {"error": joined or t("Lo strumento {0} non è riuscito", "The tool {0} failed").format(name)}
        parsed = [_structure(text) for text in texts]
        if all(isinstance(p, str) for p in parsed):
            return {"text": joined}
        if len(parsed) > 1:
            return {"content": parsed}
        return parsed[0] if isinstance(parsed[0], dict) else {"content": parsed[0]}

    def _request(self, method: str, params: dict, deadline: float | None = None) -> dict:
        """The result of a request, waited for until ``deadline`` (``timeout`` seconds from now); else ``_Failure``."""
        timeout = self.timeout
        deadline = time.monotonic() + timeout if deadline is None else deadline
        answer: queue.SimpleQueue = queue.SimpleQueue()
        ident = next(self._ids)
        with self._lock:
            if self._process is None or self._ended:
                raise _Failure(_not_running())
            self._pending[ident] = answer
        self._send({"id": ident, "method": method, "params": params})
        try:
            msg = answer.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            if method != "initialize":  # which the protocol does not let a client cancel
                self._send({"method": "notifications/cancelled", "params": {"requestId": ident, "reason": "timeout"}})
            raise _Failure(t("Il server MCP non ha risposto entro {0:g} s", "The MCP server did not answer within {0:g} s")
                           .format(timeout)) from None
        finally:
            with self._lock:
                self._pending.pop(ident, None)
        if msg is None:
            raise _Failure(_not_running())
        if "error" in msg:
            error = msg["error"]
            raise _Failure(str(error.get("message") or error) if isinstance(error, dict) else str(error))
        return msg["result"] if isinstance(msg.get("result"), dict) else {}

    def _send(self, message: dict) -> None:
        self._outgoing.put(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")

    def _end(self) -> None:
        """No more answers: the calls waiting are let go, the writer ends."""
        with self._lock:
            self._ended = True
            for answer in self._pending.values():
                answer.put(None)
        self._outgoing.put(None)

    # -- the threads, one for each pipe ---------------------------------------------------------

    def _write(self, process: subprocess.Popen) -> None:
        try:
            with process.stdin as pipe:
                while (line := self._outgoing.get()) is not None:
                    pipe.write(line)
                    pipe.flush()
        except OSError:  # the server is gone: the reader says so
            pass

    def _read(self, process: subprocess.Popen) -> None:
        try:
            with process.stdout as pipe:
                for line in pipe:
                    try:
                        msg = json.loads(line)
                    except (ValueError, RecursionError):
                        continue
                    # an answer has an id and no method: notifications and requests of the server have one
                    if not isinstance(msg, dict) or "method" in msg or not isinstance(msg.get("id"), int):
                        continue
                    with self._lock:
                        answer = self._pending.get(msg["id"])
                    if answer is not None:
                        answer.put(msg)
        finally:
            self._end()

    def _drain(self, process: subprocess.Popen) -> None:
        with process.stderr as pipe:
            while chunk := pipe.read1(65536):
                self._stderr = (self._stderr + chunk)[-2000:]


def _structure(text: str):
    """The object or the list a text is the JSON of, else the text."""
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return text
    return value if isinstance(value, (dict, list)) else text


def _not_running() -> str:
    return t("Il server MCP non è in funzione", "The MCP server is not running")


__all__ = ["McpClient"]
