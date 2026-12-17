"""The Blender opened by the plugin and the server that speaks to it, from when they start to when they end.

The server is started after Blender, for the pid of that process and no other, and ends with it. Waiting - for Blender to
come up, for the server to go - is done in threads; :meth:`Link.check`, from a timer, only looks. Nothing here touches Qt:
``changed`` is called from any thread.
"""
from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from . import server
from .mcp_client import McpClient
from .recon_tools import LiveSession
from .texts import t

log = logging.getLogger(__name__)

OFF, STARTING, READY, FAILED = "off", "starting", "ready", "failed"
WAIT = 90.0  # seconds given to Blender to open its file and load the extension
PAUSE = 0.5  # between two questions to a Blender that is coming up
LAST = 5.0  # seconds a process is given to end when the program closes


class Link:
    """``state``: ``off`` (nothing opened here, or opened without the server), ``starting``, ``ready`` (then there is a
    ``session``), ``failed`` (``error`` says why; ``unanswered``: Blender is open and the extension does not answer)."""

    def __init__(self, data_dir: Callable[[], Path], changed: Callable[[], None] = lambda: None):
        self._data_dir, self.changed = data_dir, changed
        self.state, self.error, self.unanswered = OFF, "", False
        self.process = None  # the Blender opened here
        self.base: Path | None = None  # the EM project it was opened on
        self.client = self.session = None
        self._folders = None
        self._lock = threading.Lock()
        self._turn = 0  # what a thread of before brings no longer counts

    def binary(self) -> Path | None:
        return server.binary(self._data_dir())

    def blender_open(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def follow(self, process, folders) -> None:
        """``process``, the Blender just opened on the project of ``folders``; the server starts after it, when it is
        installed."""
        self._drop()
        self.process, self._folders, self.base = process, folders, Path(folders.base)
        if self.binary() is not None:
            self.start()
        else:
            self.changed()

    def start(self) -> None:
        """The server, for the Blender that is open."""
        self._drop()
        with self._lock:
            self.state, self.error, self.unanswered = STARTING, "", False
            args = (self._turn, self.process, self._folders)
        threading.Thread(target=self._start, args=args, name="blender-em-server", daemon=True).start()
        self.changed()

    def _start(self, turn: int, process, folders) -> None:
        client, session, error, unanswered = None, None, "", False
        try:
            client = McpClient(server.command(self.binary(), process.pid), server.environment())
            with self._lock:
                if self._turn != turn:
                    return
                self.client = client  # from now on whoever closes the link closes it too
            client.start()
            session = LiveSession(client, pid=process.pid, folders=folders)
            end = time.monotonic() + WAIT
            while (why := session.answers()) and self._turn == turn:
                if process.poll() is not None:
                    error = _closed()
                elif not client.alive():
                    error = t("Il server si è fermato: {0}", "The server stopped: {0}").format(why)
                elif time.monotonic() > end:
                    unanswered = True
                    error = t("Blender è aperto ma l'estensione non risponde: forse non è in questo Blender, o è disattivata. Installala di "
                              "nuovo, poi riapri Blender.", "Blender is open but the extension does not answer: it may not be in this Blender, or "
                              "it is disabled. Install it again, then open Blender again.")
                if error:
                    break
                time.sleep(PAUSE)
        except Exception as exc:  # the thread ends with a word for the user, whatever happened
            if not isinstance(exc, RuntimeError):
                log.exception("the server of Blender did not start")
            error = str(exc) or type(exc).__name__
        with self._lock:
            mine = self._turn == turn
            if mine and error:
                self.state, self.error, self.unanswered, self.client = FAILED, error, unanswered, None
            elif mine:
                self.state, self.session = READY, session
        if client is not None and (error or not mine):
            client.close()
        if mine:
            self.changed()

    def reset(self) -> None:
        """An error that no longer counts: the extension was installed again."""
        if self.state == FAILED:
            self.state, self.error, self.unanswered = OFF, "", False

    def check(self) -> None:
        """A look at the two processes: when one is gone the other server goes, and the error is there to be shown."""
        if self.state != READY:
            if self.state == OFF and self.process is not None and not self.blender_open():
                self.process = None
            return
        error = _closed() if not self.blender_open() else "" if self.client.alive() else \
            t("Il collegamento con Blender si è interrotto. Le costruzioni fatte sono ancora in Blender.",
              "The link with Blender was interrupted. What was built is still in Blender.")
        if error:
            self._drop()
            self.state, self.error = FAILED, error
            self.changed()

    def _drop(self, wait: bool = False) -> None:
        """The server ended, in a thread unless ``wait``; Blender is left alone."""
        with self._lock:
            self._turn += 1
            client, self.client, self.session, self.state = self.client, None, None, OFF
        if client is not None and wait:
            client.close()
        elif client is not None:
            threading.Thread(target=client.close, name="blender-em-server-end", daemon=True).start()

    def close(self) -> None:
        """The server ended, and Blender with it - unless its file has changes that are not saved, or it cannot be asked:
        the work of the user is not thrown away. Waits for them, a few seconds at most."""
        session, process = self.session, self.process
        if session is not None and self.blender_open() and self.client is not None:
            self.client.timeout = min(getattr(self.client, "timeout", LAST), LAST)  # the program is closing
            if session.unsaved() is False:
                process.terminate()
                try:
                    process.wait(LAST)
                except subprocess.TimeoutExpired:
                    log.warning("Blender (pid %s) does not end", process.pid)
        self._drop(wait=True)
        self.process = self._folders = self.base = None


def _closed() -> str:
    return t("Blender è stato chiuso.", "Blender was closed.")


__all__ = ["Link", "OFF", "STARTING", "READY", "FAILED"]
