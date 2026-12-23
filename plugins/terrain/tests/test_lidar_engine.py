"""lidar-rs downloaded by the plugin: the wheel of this computer, its SHA-256, nothing left behind by a failure. A small
wheel made here takes the place of the real one: no network."""
from __future__ import annotations

import hashlib
import io
import sys
import zipfile
from types import SimpleNamespace

import pytest

from ppg_terrain import lidar


def _wheel(extra: str = "") -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("lidar_rs/__init__.py", "__version__ = '0.8.0'\nhere = __file__\n")
        z.writestr("lidar_rs-0.8.0.dist-info/METADATA", "Name: lidar-rs\nVersion: 0.8.0\n")
        if extra:
            z.writestr(extra, "x")
    return data.getvalue()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """The plugin in an environment without lidar-rs, PyPI replaced by the bytes in ``served``."""
    served = {"data": _wheel(), "calls": 0}

    class Reply(io.BytesIO):
        headers = {}

    def urlopen(request, timeout=None):
        served["calls"] += 1
        return Reply(served["data"])

    monkeypatch.setattr(lidar.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(lidar, "_from_environment", lambda: None)
    monkeypatch.setattr(lidar, "wheel_key", lambda: "here")
    monkeypatch.setattr(lidar, "WHEELS", {"here": ("https://pypi.invalid/x.whl", hashlib.sha256(served["data"]).hexdigest())})
    monkeypatch.setattr(sys, "path", list(sys.path))
    kept = {k: sys.modules.pop(k) for k in list(sys.modules) if k.split(".")[0] == "lidar_rs"}
    lidar.configure(SimpleNamespace(data_dir=tmp_path / "data"))
    yield served
    for k in [k for k in sys.modules if k.split(".")[0] == "lidar_rs"]:
        del sys.modules[k]
    sys.modules.update(kept)
    monkeypatch.setattr(lidar, "_DIR", None)


def _left(tmp_path) -> list[str]:
    folder = tmp_path / "data"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_downloaded_once_and_imported(engine, tmp_path):
    with pytest.raises(lidar.LidarMissing):
        lidar.load()
    module = lidar.ensure()
    assert module.__version__ == "0.8.0" and str(tmp_path) in module.here
    assert lidar.ensure() is module and engine["calls"] == 1
    assert _left(tmp_path) == ["lidar-rs-0.8.0"]


def test_a_wheel_that_is_not_the_one_expected_is_refused(engine, tmp_path):
    engine["data"] += b"tampered"
    with pytest.raises(lidar.LidarMissing, match="SHA-256"):
        lidar.ensure()
    assert _left(tmp_path) == []


def test_a_path_outside_the_folder_is_refused(engine, tmp_path, monkeypatch):
    engine["data"] = _wheel("../outside.py")
    monkeypatch.setattr(lidar, "WHEELS", {"here": ("https://pypi.invalid/x.whl", hashlib.sha256(engine["data"]).hexdigest())})
    with pytest.raises(lidar.LidarMissing, match="outside.py"):
        lidar.ensure()
    assert _left(tmp_path) == [] and not (tmp_path / "outside.py").exists()


def test_a_computer_without_a_wheel_and_an_old_python_say_so(engine, monkeypatch):
    monkeypatch.setattr(lidar, "wheel_key", lambda: "Plan9-pdp11")
    with pytest.raises(lidar.LidarMissing, match="Plan9-pdp11"):
        lidar.ensure()
    monkeypatch.setattr(lidar, "PYTHON", (99, 0))
    with pytest.raises(lidar.LidarMissing, match="Python 99.0"):
        lidar.ensure()


def test_every_wheel_is_of_the_version_written():
    assert len(lidar.WHEELS) == 8
    for url, sha in lidar.WHEELS.values():
        assert url.startswith("https://files.pythonhosted.org/") and f"lidar_rs-{lidar.VERSION}-" in url and len(sha) == 64
    assert lidar.wheel_key() in lidar.WHEELS
