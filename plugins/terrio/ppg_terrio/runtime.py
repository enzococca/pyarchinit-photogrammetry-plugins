"""How the steps of the plugin run terrio: within a limit of threads, and cancellable by the program's *Annulla*.

* **Threads** (terrio 0.12, ``terrio.thread_limit``): terrio's native work - the ground filters, LOF and DBSCAN,
  warps, contours - runs on a pool of threads as wide as the computer. A step of the plugin runs it within
  :func:`threads` of them, by default one fewer than the cores (:func:`set_threads`, the setting *Thread di terrio*
  of the plugin), so that the window stays responsive while a large cloud is classified or cleaned. The limit is of
  the thread that runs the step only: the window and the other steps are not touched.
* **Cancel** (terrio 0.11, ``CancelToken`` and ``cancel_scope``): a step runs in a scope of cancellation whose token
  is cancelled as soon as the program's progress is (:attr:`Progress.cancel_requested`, the *Annulla* of the window);
  terrio's reads and warps stop then at their next block or row with ``CancelledError``, which comes out of the step
  as the program's :class:`~pyarchinit_photogrammetry.core.progress.Cancelled`. The warps report their progress too
  (:func:`warp_progress`).

With an older terrio, which has neither, the steps run as before: on every core, cancelled between their phases only.
"""
from __future__ import annotations

import functools
import inspect
import os
import threading
from contextlib import ExitStack, contextmanager

POLL = 0.1  # seconds between two looks at the program's cancel flag
_THREADS = 0  # the threads of a step: 0 is one fewer than the cores (threads())


def set_threads(n) -> None:
    """The threads terrio may use in a step: ``n`` (at most the cores), 0 for the default (:func:`threads`)."""
    global _THREADS
    try:
        _THREADS = max(0, int(n or 0))
    except (TypeError, ValueError):
        _THREADS = 0


def cores() -> int:
    return max(1, int(os.cpu_count() or 1))


def threads() -> int:
    """The threads of a step: the setting, else one fewer than the cores (one at least), never more than the cores."""
    if _THREADS > 0:
        return min(_THREADS, cores())
    return max(1, cores() - 1)


def _terrio():
    """The terrio of the plugin, None when there is none (the step then says why, not this module)."""
    from . import environment

    try:
        return environment.load()
    except environment.TerrioMissing:
        return None


def _cancelled_error(terrio):
    errors = getattr(terrio, "errors", None)
    return getattr(terrio, "CancelledError", None) or getattr(errors, "CancelledError", None)


@contextmanager
def session(progress=None, terrio=None):
    """What a step of the plugin does with terrio, within :func:`threads` threads and - when ``progress`` is the
    program's :class:`Progress` - in a scope of cancellation that *Annulla* cancels (terrio's ``CancelledError``
    raised as the program's ``Cancelled``). Sessions nest: the narrower limit and either cancel count."""
    from pyarchinit_photogrammetry.core.progress import Cancelled

    terrio = terrio or _terrio()
    if terrio is None:
        yield
        return
    error = _cancelled_error(terrio)
    stop = threading.Event()
    with ExitStack() as stack:
        limit = getattr(terrio, "thread_limit", None)
        if limit is not None:
            stack.enter_context(limit(threads()))
        scope = getattr(terrio, "cancel_scope", None)
        if scope is not None and getattr(terrio, "CancelToken", None) is not None and \
                hasattr(progress, "cancel_requested"):
            token = terrio.CancelToken()
            stack.enter_context(scope(token))

            def watch():
                while not stop.wait(POLL):
                    if progress.cancel_requested:
                        token.cancel()
                        return

            watcher = threading.Thread(target=watch, name="terrio-cancel", daemon=True)
            watcher.start()
            stack.callback(stop.set)
        try:
            yield
        except Exception as exc:
            if error is not None and isinstance(exc, error):
                raise Cancelled(str(exc) or "cancelled") from exc
            raise


def bounded(function):
    """``function`` - a step that takes ``progress`` - run in a :func:`session` of its progress."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            progress = signature.bind_partial(*args, **kwargs).arguments.get("progress")
        except TypeError:
            progress = None
        if progress is not None and not hasattr(progress, "cancel_requested"):
            from pyarchinit_photogrammetry.core.progress import as_progress

            progress = as_progress(progress)
            bound = signature.bind_partial(*args, **kwargs)
            bound.arguments["progress"] = progress
            args, kwargs = bound.args, bound.kwargs
        with session(progress):
            return function(*args, **kwargs)

    return wrapper


def has_progress(function) -> bool:
    """``function`` of terrio takes ``progress`` (``warp`` from 0.11)."""
    try:
        return "progress" in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False


def warp_progress(progress, start: float, span: float):
    """A callback for terrio's ``progress``: its fraction as ``start + span * fraction`` of the program's
    ``progress``, which raises ``Cancelled`` - out of the warp - after *Annulla*."""
    def tell(fraction):
        progress(start + span * min(max(float(fraction), 0.0), 1.0))
        return True

    return tell


TEXT_VECTORS = (".geojson", ".json", ".geojsonl", ".geojsons", ".ndjson")
SPLIT_GEOJSON = ((0, 14), (0, 14, 2))  # terrio 0.14.0 and 0.14.1 (opengeos/terrio#1939, fixed in 0.14.2)


def _version(terrio) -> tuple:
    out = []
    for part in str(getattr(terrio, "__version__", "0")).split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        out.append(int(digits))
    return tuple(out)


@contextmanager
def vector_read(terrio, source):
    """Around a read of the vector file ``source``: terrio 0.14.0 and 0.14.1 panic reading a GeoJSON file by
    several threads under ``thread_limit`` (an index out of range in its parallel parser, opengeos/terrio#1939),
    so with them such a file is read by one thread. From 0.14.2 it is read within the step's limit like the rest."""
    path = str(source).split("?")[0].lower()
    limit = getattr(terrio, "thread_limit", None)
    low, high = SPLIT_GEOJSON
    if limit is not None and path.endswith(TEXT_VECTORS) and low <= _version(terrio) < high:
        with limit(1):
            yield
    else:
        yield
