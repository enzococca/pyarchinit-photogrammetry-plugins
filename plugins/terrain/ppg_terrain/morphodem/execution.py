"""Cooperative cancellation shared by array, windowed and QGIS execution."""
from contextlib import contextmanager
from contextvars import ContextVar
import os

_cancelled = ContextVar("morphodem_cancelled", default=None)


def checkpoint():
    callback = _cancelled.get()
    if callback is not None and callback():
        raise InterruptedError("MorphoDEM processing was cancelled")


@contextmanager
def execution_scope(cancelled):
    token = _cancelled.set(cancelled)
    try:
        checkpoint()
        yield
    finally:
        _cancelled.reset(token)


def guard_full_grid(shape, *, bytes_per_cell=512):
    """Conservative working-set estimate, not an out-of-core hydrology claim."""
    limit_mb = float(os.environ.get("MORPHODEM_MEMORY_LIMIT_MB", "1024"))
    if not 0 < limit_mb < float("inf"):
        raise ValueError("MORPHODEM_MEMORY_LIMIT_MB must be positive and finite")
    estimated = int(shape[0]) * int(shape[1]) * bytes_per_cell
    if estimated > limit_mb * 1024**2:
        raise MemoryError(
            f"Full-grid working-set estimate {estimated / 1024**2:.1f} MiB exceeds "
            f"MORPHODEM_MEMORY_LIMIT_MB={limit_mb:g}. Use windowed products or a smaller DEM; "
            "global hydrology requires the full grid. Raise the limit only after checking available RAM."
        )
    checkpoint()


def run_controlled(function, *, cancelled=None, **kwargs):
    with execution_scope(cancelled):
        return function(**kwargs)
