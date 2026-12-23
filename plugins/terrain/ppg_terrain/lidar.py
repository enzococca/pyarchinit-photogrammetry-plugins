"""lidar-rs (https://github.com/opengeos/lidar-rs, Qiusheng Wu), the engine of the rain and flooding: imported from the
Python environment when it is there, else its wheel for this computer downloaded once from PyPI into the plugin's folder.

The wheels are named here with their SHA-256: a file that differs is not unpacked. Each version has a folder of its own
(``lidar-rs-0.8.0``) made complete beside it and renamed: a download that fails leaves nothing, a newer version never
touches files in use. The wheels are GPL-3.0 (they link richdem), as this plugin.
"""
from __future__ import annotations

import hashlib
import importlib
import platform
import shutil
import sys
import sysconfig
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from .texts import t

VERSION = "0.8.0"  # the version the plugin is written and tested with
PYTHON = (3, 11)  # the oldest Python of its wheels
USER_AGENT = "pyarchinit-photogrammetry plugin terrain"
_FILES = "https://files.pythonhosted.org/packages/"
WHEELS = {  # system-machine: (address, SHA-256)
    "Darwin-arm64": (_FILES + "e9/01/f0f133eea0dc3d667ee46ce20b7015dae401683f3dab87923b01b86681bb/"
                     "lidar_rs-0.8.0-cp311-abi3-macosx_11_0_arm64.whl",
                     "893365ebf8351d8f8385321dd9ee11291d4e2a1fbc077811bf4a2161a8768176"),
    "Darwin-x86_64": (_FILES + "c9/ed/39759f29d397a6e29a12b3fc9cdac12d7de4edc9146c89399e2e30b5d400/"
                      "lidar_rs-0.8.0-cp311-abi3-macosx_10_12_x86_64.whl",
                      "615fd8c4f93847c976f0456d2f67fae7433c7e6ef9d25aaa59881dcea544487e"),
    "Linux-x86_64": (_FILES + "0b/03/7f4d9512e5c71939f1eaec6c6724ad178e91a763321e568d64c41ddcf86c/"
                     "lidar_rs-0.8.0-cp311-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
                     "3671c7888066b1267e261f2d3005430a6d1ae035ce8bcaa9514c02bf37f7d5ba"),
    "Linux-aarch64": (_FILES + "fb/59/279fde1c10e79576e9f99ba5ae8cdda9ff116ec4355bd231cf680970ee86/"
                      "lidar_rs-0.8.0-cp311-abi3-manylinux_2_28_aarch64.whl",
                      "c68e559f0b863f99240afa297139ba3db2f8274d8f7ac123c66c88a6c8e9565c"),
    "Linux-aarch64-musl": (_FILES + "c6/dc/1279fef2764ac82dd5bafc523c9271704e8a13d8a5ab562ce87d4465422c/"
                           "lidar_rs-0.8.0-cp311-abi3-musllinux_1_2_aarch64.whl",
                           "a2370de779cf954a9ab5401cbf05711c26b4b1ff11787d812630d628ebddce18"),
    "Linux-x86_64-musl": (_FILES + "3b/19/be1acb969b0e513cb0a371d90c4943471f96216d77288586bf23958413aa/"
                          "lidar_rs-0.8.0-cp311-abi3-musllinux_1_2_x86_64.whl",
                          "8fccb57c639adfaf0d5cd638c2c1259fe3849ba258a5790ff2b48cd030d82565"),
    "Windows-amd64": (_FILES + "9c/5b/7c761012629e211fc1aeb2d3e11712f875087e9a0a673916d7538b3b83b8/"
                      "lidar_rs-0.8.0-cp311-abi3-win_amd64.whl",
                      "ac584cb050a3e25cc2d9819ec7a1164eeac3021009134469e90dd40b3ef1a451"),
    "Windows-arm64": (_FILES + "6e/01/3a7cfb591da83616c0ef1b09cd01369f0030122575bb43d269d4235ff51b/"
                      "lidar_rs-0.8.0-cp311-abi3-win_arm64.whl",
                      "b251f483b617b2200ea47146c235419a7231b9e787245bd467db9491cfc0e3de"),
}

_DIR: Path | None = None  # the plugin's folder (configure())


class LidarMissing(RuntimeError):
    """lidar-rs cannot be had; the message says why."""


def configure(context) -> None:
    global _DIR
    _DIR = Path(context.data_dir)


def folder() -> Path | None:
    return None if _DIR is None else _DIR / f"lidar-rs-{VERSION}"


def wheel_key() -> str:
    """The wheel of the Python that runs (not of the processor: an x64 Python on Windows ARM wants the x64 one)."""
    system = platform.system()
    if system == "Windows":
        return "Windows-" + sysconfig.get_platform().rsplit("-", 1)[-1]
    machine = platform.machine().lower()
    if system == "Linux":
        machine = {"arm64": "aarch64", "amd64": "x86_64"}.get(machine, machine)
        if "musl" in (sysconfig.get_config_var("HOST_GNU_TYPE") or ""):
            machine += "-musl"
    return f"{system}-{machine}"


def _from_environment():
    """lidar-rs of the Python environment (or loaded already), None when there is none of the 0.8 releases."""
    try:
        import lidar_rs
    except ImportError:
        return None
    from importlib import metadata

    try:
        version = metadata.version("lidar-rs")
    except metadata.PackageNotFoundError:
        version = str(getattr(lidar_rs, "__version__", VERSION))
    return lidar_rs if version.split(".")[:2] == VERSION.split(".")[:2] else None


def load():
    """The module ``lidar_rs``; :class:`LidarMissing` when it is not on this computer yet."""
    module = _from_environment()
    if module is not None:
        return module
    where = folder()
    if where is None or not where.is_dir():
        raise LidarMissing(t("lidar-rs non è installato", "lidar-rs is not installed"))
    loaded = sys.modules.get("lidar_rs")
    if loaded is not None and not str(getattr(loaded, "__file__", "")).startswith(str(where)):
        for name in [m for m in sys.modules if m.split(".")[0] == "lidar_rs"]:  # another version of the environment
            del sys.modules[name]
    if str(where) not in sys.path:
        sys.path.insert(0, str(where))
        importlib.invalidate_caches()
    try:
        return importlib.import_module("lidar_rs")
    except ImportError as exc:
        raise LidarMissing(t("lidar-rs non parte: {0}", "lidar-rs does not start: {0}").format(exc)) from exc


def install(progress=None) -> Path:
    """The wheel of this computer from PyPI into :func:`folder`, its SHA-256 checked first."""
    progress = progress or (lambda *_a: None)
    if sys.version_info[:2] < PYTHON:
        raise LidarMissing(t("lidar-rs richiede Python {0}.{1} o successivo", "lidar-rs needs Python {0}.{1} or later")
                           .format(*PYTHON))
    where, key = folder(), wheel_key()
    if where is None:
        raise LidarMissing("the plugin has no folder to install lidar-rs into")
    if key not in WHEELS:
        raise LidarMissing(t("lidar-rs non ha una versione per questo computer ({0})",
                             "lidar-rs has no build for this computer ({0})").format(key))
    url, expected = WHEELS[key]
    _DIR.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".lidar-", dir=_DIR))
    try:
        wheel, digest, done = work / "lidar.whl", hashlib.sha256(), 0
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=120) as r, open(wheel, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            while block := r.read(1 << 18):
                out.write(block)
                digest.update(block)
                done += len(block)
                if total:
                    progress(0.95 * done / total, t("Scarico lidar-rs: {0:.0f} di {1:.0f} MB", "Downloading lidar-rs: {0:.0f} of {1:.0f} MB")
                             .format(done / 1e6, total / 1e6))
        if digest.hexdigest() != expected:
            raise LidarMissing(t("il file di lidar-rs scaricato non è quello atteso (SHA-256 diversa): non è stato installato",
                                 "the file of lidar-rs downloaded is not the one expected (another SHA-256): not installed"))
        with zipfile.ZipFile(wheel) as z:
            for name in z.namelist():
                p = PurePosixPath(name)
                if p.is_absolute() or ".." in p.parts or "\\" in name:
                    raise LidarMissing(f"unsafe path in the wheel of lidar-rs: {name}")
            z.extractall(work / "unpacked")
        if where.exists():
            shutil.rmtree(where)
        (work / "unpacked").rename(where)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    progress(1.0, t("lidar-rs pronto", "lidar-rs ready"))
    return where


def ensure(progress=None):
    """The module, downloaded when missing."""
    try:
        return load()
    except LidarMissing:
        install(progress)
        return load()
