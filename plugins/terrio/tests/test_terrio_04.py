"""The steps of 0.4.0 (terrio 0.10 to 0.14) on the synthetic survey of test_terrio: progress and cancel of the
warps, the thread limit, elevation bands and contours as a GeoPackage, burning vector layers into a copy of the DEM,
virtual point clouds of several tiles or years, the results of the raster calculator as values of the points, the
colour tables and category names of classified reference rasters, more raster formats, web vector layers read only
over the survey."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

import numpy as np
import pytest

terrio = pytest.importorskip("terrio")
if tuple(int(v) for v in terrio.__version__.split(".")[:2]) < (0, 14):
    pytest.skip("the steps of 0.4.0 are tested with terrio 0.14", allow_module_level=True)

from ppg_terrio import environment, rasters, runtime, transforms  # noqa: E402

from test_terrio import CRS, ORIGIN, SIZE, _project  # noqa: E402


def _regional(tmp_path, name="regionale.tif", value=None):
    """A DEM of 2 m cells around the survey: a slope of 0.5 m per cell along x."""
    n = 60
    z = (50.0 + 0.5 * np.arange(n)[None, :]).repeat(n, 0).astype(np.float32) if value is None else \
        np.full((n, n), value, np.float32)
    path = tmp_path / name
    terrio.Raster.from_array(z, (ORIGIN[0] - 20, 2.0, 0.0, ORIGIN[1] + SIZE + 20, 0.0, -2.0), crs=CRS,
                             nodata=-9999.0).write(str(path))
    return path


# ------------------------------------------------------------------ 1. progress and cancel of the warps
def test_the_warp_of_a_reference_raster_moves_the_progress_bar(tmp_path):
    doc = _project(tmp_path)
    seen = []
    rasters.reference_raster(doc.chunk, _regional(tmp_path), product="dem", margin=0.0, resolution=0.25,
                             progress=lambda f, m="": seen.append(f))
    warping = [f for f in seen if 0.1 < f < 0.8]
    assert len(warping) >= 2, seen
    assert warping == sorted(warping) and seen[-1] == 1.0


def test_a_cancelled_warp_stops_and_keeps_no_version(tmp_path):
    from pyarchinit_photogrammetry.core import versions
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    doc = _project(tmp_path)

    def tell(fraction, message=""):
        if fraction > 0.1:
            progress.cancel()

    progress = Progress(tell)
    with pytest.raises(Cancelled):
        rasters.reference_raster(doc.chunk, _regional(tmp_path), product="dem", margin=0.0, resolution=0.25,
                                 progress=progress)
    assert versions.versions(doc.chunk, "dem") == []
    assert not (doc.chunk.data_dir / "versions" / "dem").exists() or \
        not any((doc.chunk.data_dir / "versions" / "dem").iterdir())


def test_annulla_reaches_terrio_inside_a_step(tmp_path):
    """The program's *Annulla* (``Progress.cancel``) cancels what terrio reads in the step, also where the plugin
    gives terrio no progress callback: terrio's ``CancelledError`` comes out as the program's ``Cancelled``."""
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    progress = Progress()
    source = _regional(tmp_path)
    with pytest.raises(Cancelled):
        with runtime.session(progress):
            progress.cancel()
            time.sleep(4 * runtime.POLL)
            terrio.warp(str(source), t_srs=CRS, tr=(0.1, 0.1))
    with runtime.session(Progress()):  # not cancelled: it runs
        assert terrio.warp(str(source), t_srs=CRS).width == 60


# ------------------------------------------------------------------ 2. thread limit
def test_the_default_thread_limit_leaves_a_core_to_the_window(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    runtime.set_threads(0)
    assert runtime.threads() == 7
    runtime.set_threads(3)
    assert runtime.threads() == 3
    runtime.set_threads(99)
    assert runtime.threads() == 8, "never more than the cores"
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    runtime.set_threads(0)
    assert runtime.threads() == 1


def test_classification_and_cleaning_run_within_the_thread_limit(tmp_path, monkeypatch):
    from ppg_terrio import cleaning, clouds

    limits = []
    original = terrio.thread_limit

    @contextmanager
    def recording(n):
        limits.append((n, threading.current_thread().name))
        with original(n):
            yield

    monkeypatch.setattr(terrio, "thread_limit", recording)
    runtime.set_threads(2)
    try:
        doc = _project(tmp_path)
        clouds.ground(doc.chunk, "smrf", cell=1.0)
        cleaning.analyse(doc.chunk)
        rasters.reference_raster(doc.chunk, _regional(tmp_path), product="dem", margin=0.0)
    finally:
        runtime.set_threads(0)
    assert [n for n, _ in limits] == [2, 2, 2]


def test_the_thread_limit_is_a_setting_of_the_plugin(tmp_path, monkeypatch):
    from ppg_terrio import TerrioPlugin
    from pyarchinit_photogrammetry.gui import dialogs
    from pyarchinit_photogrammetry.plugins import Context

    folder = tmp_path / "_data"
    folder.mkdir()
    (folder / "settings.json").write_text(json.dumps({"threads": 3}))
    plugin = TerrioPlugin()

    class Window:
        def run_task(self, title, job, done=None, refresh=True, save=True):
            result = job(lambda *a: None)
            if done is not None:
                done(result)

    plugin.activate(Context("terrio", folder, window=Window()))
    try:
        assert runtime.threads() == 3
        monkeypatch.setattr(dialogs.ParamDialog, "ask", staticmethod(
            lambda parent, title, fields, intro="": {f.name: f.default for f in fields} | {"threads": 2}))
        monkeypatch.setattr(dialogs, "message", lambda *a, **k: None)
        plugin.settings_dialog()
        assert runtime.threads() == 2 and json.loads((folder / "settings.json").read_text())["threads"] == 2
    finally:
        runtime.set_threads(0)
