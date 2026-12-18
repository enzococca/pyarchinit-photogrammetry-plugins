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
import re
import subprocess
import threading
import time
from collections.abc import Callable

from .texts import t

PROTOCOL = "2025-06-18"
STEP = 0.1  # between two looks at a caller that may give up
GRACE = 3.0  # seconds a server has to end by itself, then again after being asked to terminate
STDERR = 2000  # bytes kept of the end of its stderr


# the folders of an absolute path, up to its last separator: names may hold spaces, but one that ends with
# a space, an opening quote or ~ is the text before another path
_FOLDERS = re.compile(r"""(?:(?<![A-Za-z])[A-Za-z]:[\\/]+|\\\\+|~?(?<!\w)/+(?=\S))(?:[^\\/\r\n]*[^\\/\s"'`(=<~][\\/]+)*""")


class _Failure(Exception):
    """No result for a request; the message says why."""


class _Died(_Failure):
    """The server ended before it answered; the message holds the end of its stderr."""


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
        self._closed = False  # because of close()
        self._drainer: threading.Thread | None = None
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
        self._drainer = threads[-1]
        for thread in threads:
            thread.start()
        try:
            self._request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                         "clientInfo": {"name": "pyarchinit-photogrammetry", "version": "1"}})
        except _Failure as exc:
            self.close()
            raise RuntimeError(str(exc) if isinstance(exc, _Died) else self._with_stderr(str(exc), GRACE)) from exc
        self._send({"method": "notifications/initialized"})

    def alive(self) -> bool:
        """The server is running and can answer."""
        return self._process is not None and not self._ended and self._process.poll() is None

    def close(self) -> None:
        """The server ended - by the end of its input, else terminated, else killed - and no other process."""
        self._closed = True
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

    def call(self, name: str, arguments: dict, check: Callable[[], None] | None = None, timeout: float | None = None) -> dict:
        """The answer of a tool, always a dictionary: the JSON object of its text; ``{"text": ...}`` for
        plain text; ``{"content": ...}`` for a JSON list or for JSON among other texts; ``{"error": message}``
        when the tool, the server or the connection fails.

        What the server gives as structured content, which its text may shorten, is added as ``"data"``; a JSON
        object that has a ``data`` of its own goes under ``"text"`` then. Images are left out.

        ``check()`` is called while waiting and raises to give up: the server is told, and what it raised is raised here.
        ``timeout``: the seconds of this call, when not those of the client."""
        try:
            result = self._request("tools/call", {"name": name, "arguments": arguments}, check=check, timeout=timeout)
        except _Failure as exc:
            return {"error": str(exc)}
        answer = _answer(result, name)
        data = result.get("structuredContent")
        if data is None:
            return answer
        return {**({"text": answer} if "data" in answer else answer), "data": data}

    def _request(self, method: str, params: dict, deadline: float | None = None, check: Callable[[], None] | None = None,
                 timeout: float | None = None) -> dict:
        """The result of a request, waited for until ``deadline`` (``timeout`` seconds from now); else ``_Failure``."""
        timeout = self.timeout if timeout is None else timeout
        deadline = time.monotonic() + timeout if deadline is None else deadline
        answer: queue.SimpleQueue = queue.SimpleQueue()
        ident = next(self._ids)
        try:
            line = _line({"id": ident, "method": method, "params": params})
        except (TypeError, ValueError, RecursionError) as exc:
            raise _Failure(t("La richiesta al server MCP non è JSON valido: {0}",
                             "The request to the MCP server is not valid JSON: {0}").format(exc)) from exc
        with self._lock:
            if self._process is None or self._ended:
                raise _Failure(_not_running())
            self._pending[ident] = answer
        self._outgoing.put(line)

        def give_up(reason: str) -> None:
            if method != "initialize":  # which the protocol does not let a client cancel
                self._send({"method": "notifications/cancelled", "params": {"requestId": ident, "reason": reason}})

        try:
            while True:
                left = max(0.0, deadline - time.monotonic())
                try:
                    msg = answer.get(timeout=left if check is None else min(left, STEP))
                    break
                except queue.Empty:
                    if left <= STEP and time.monotonic() >= deadline:
                        raise
                if check is not None:
                    try:
                        check()
                    except BaseException:
                        give_up("cancelled")
                        raise
        except queue.Empty:
            give_up("timeout")
            raise _Failure(t("Il server MCP non ha risposto entro {0:g} s", "The MCP server did not answer within {0:g} s")
                           .format(timeout)) from None
        finally:
            with self._lock:
                self._pending.pop(ident, None)
        if msg is None:
            if self._closed:
                raise _Failure(_not_running())
            raise _Died(self._with_stderr(_not_running(), min(1.0, max(0.0, deadline - time.monotonic()))))
        if "error" in msg:
            error = msg["error"]
            raise _Failure(str(error.get("message") or error) if isinstance(error, dict) else str(error))
        return msg["result"] if isinstance(msg.get("result"), dict) else {}

    def _send(self, message: dict) -> None:
        self._outgoing.put(_line(message))

    def _with_stderr(self, text: str, wait: float) -> str:
        """``text`` and the last the server wrote on its stderr, waited for at most ``wait`` seconds: short, and
        without the folders of this computer, as it may be read by a model elsewhere."""
        self._drainer.join(wait)
        raw = self._stderr
        if len(raw) == STDERR:  # cut: what is left of the first line may begin inside a path
            raw = raw.partition(b"\n")[2]
        said = _without_folders(raw.decode("utf-8", "replace")).strip()[-300:]
        return f"{text}\n{said}" if said else text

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
        except OSError:  # the server reads no more, even when it is still running
            self._end()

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
                self._stderr = (self._stderr + chunk)[-STDERR:]


def _line(message: dict) -> bytes:
    """A message as it is written; raises ``TypeError`` or ``ValueError`` when it is not JSON (NaN is not)."""
    return json.dumps({"jsonrpc": "2.0", **message}, allow_nan=False).encode() + b"\n"


def _answer(result: dict, name: str) -> dict:
    """The texts of a tool's result as :meth:`McpClient.call` gives them."""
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


def _without_folders(text: str) -> str:
    """``text`` with every absolute path reduced to its file name."""
    return _FOLDERS.sub("", text)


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
