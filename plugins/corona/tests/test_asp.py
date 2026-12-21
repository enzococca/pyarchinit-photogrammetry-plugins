"""Ames Stereo Pipeline: the build of each computer, the folder without spaces, the install (a fake archive, no
network), the version, the status line, and the runner of the tools (fake tools: shell scripts)."""
from __future__ import annotations

import hashlib
import io
import os
import platform
import stat
import tarfile
import time
from pathlib import Path

import pytest

from ppg_corona import asp

needs_posix = pytest.mark.skipif(platform.system() == "Windows", reason="shell scripts as fake tools")


def fake_asp(folder: Path, version: str = "3.8.0") -> Path:
    """An ASP install with ``stereo`` (answers --version) and ``parallel_stereo``."""
    b = folder / "bin"
    b.mkdir(parents=True)
    script = f"#!/bin/sh\necho 'ASP {version}'\necho 'Build ID: test'\n"
    for name in ("stereo", "parallel_stereo"):
        (b / name).write_text(script)
        (b / name).chmod(0o755)
    return b


def test_the_build_of_each_computer():
    url, sha, size = asp.release("Darwin", "arm64")
    assert url.endswith("arm64-OSX.tar.bz2") and url.startswith("https://github.com/NeoGeographyToolkit/") and len(sha) == 64
    assert asp.release("Darwin", "x86_64")[0].endswith("x86_64-OSX.tar.bz2")
    assert asp.release("Linux", "x86_64")[0].endswith("x86_64-Linux.tar.bz2")
    assert asp.release("Linux", "aarch64")[0].endswith("aarch64-Linux.tar.bz2")
    assert asp.release("Linux", "arm64")[0].endswith("aarch64-Linux.tar.bz2")
    assert asp.unsupported("Windows", "AMD64") and "Windows" in asp.unsupported("Windows", "AMD64")
    with pytest.raises(asp.AspUnsupported):
        asp.release("Windows", "AMD64")
    assert asp.unsupported("Linux", "ppc64le")
    assert asp.unsupported("Darwin", "arm64") is None


def test_a_folder_without_spaces(tmp_path, monkeypatch):
    plain = tmp_path / "plugin"
    assert asp.install_root(plain) == (plain / "asp", False)
    spaced = tmp_path / "Application Support" / "plugin"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root, fallback = asp.install_root(spaced)
    assert fallback and root == tmp_path / "home" / ".ppg-corona" / "asp" and not asp.unsafe(root)


@needs_posix
def test_a_link_without_spaces(tmp_path, monkeypatch):
    monkeypatch.setattr(asp, "_DIR", tmp_path / "plugin")
    work = tmp_path / "my project.ppg.files" / "corona"
    work.mkdir(parents=True)
    (work / "a.tif").write_text("x")
    link = asp.nospace(work)
    assert not asp.unsafe(link) and (link / "a.tif").read_text() == "x"
    assert asp.nospace(work) == link  # the same link again
    assert asp.nospace(tmp_path) == tmp_path  # no spaces: the path itself


@needs_posix
def test_found_and_its_version(tmp_path, monkeypatch):
    monkeypatch.setattr(asp, "_DIR", tmp_path / "plugin")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert asp.find() is None
    b = fake_asp(tmp_path / "plugin" / "asp" / "StereoPipeline-3.8.0-test")
    assert asp.find() == b
    assert asp.version(b) == "3.8.0"
    line, tip = asp.status_text()
    assert line == "Ames Stereo Pipeline 3.8.0 pronto" and str(tmp_path) not in line and str(b.parent) == tip
    other = fake_asp(tmp_path / "elsewhere", "3.9.1")
    monkeypatch.setenv(asp.ENV_VAR, str(other.parent))
    assert asp.find() == other and asp.version(other) == "3.9.1"


@needs_posix
def test_an_asp_in_a_folder_with_spaces_is_refused(tmp_path, monkeypatch):
    b = fake_asp(tmp_path / "My Tools" / "asp")
    monkeypatch.setenv(asp.ENV_VAR, str(b.parent))
    assert asp.problem_of(b) and "spazi" in asp.problem_of(b)
    with pytest.raises(asp.AspMissing):
        asp.ensure()


def test_the_status_before_the_install(tmp_path, monkeypatch):
    monkeypatch.setattr(asp, "_DIR", tmp_path / "plugin")
    monkeypatch.setattr(asp, "find", lambda: None)
    monkeypatch.setattr(asp, "platform_key", lambda s=None, m=None: ("Darwin", "arm64"))
    line, tip = asp.status_text()
    assert "non è installato" in line and "MB" in line and str(tmp_path) not in line and tip


def _archive(folder: Path) -> bytes:
    data = io.BytesIO()
    src = folder / "StereoPipeline-3.8.0-test"
    fake_asp(src)
    with tarfile.open(fileobj=data, mode="w:bz2") as z:
        z.add(src, arcname=src.name)
    return data.getvalue()


class _Response(io.BytesIO):
    def __init__(self, payload: bytes):
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@needs_posix
def test_the_install_checks_the_archive(tmp_path, monkeypatch):
    payload = _archive(tmp_path / "src")
    good = hashlib.sha256(payload).hexdigest()
    asked = []

    def urlopen(req, timeout=0):
        asked.append(req.full_url)
        return _Response(payload)

    monkeypatch.setattr(asp.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(asp, "platform_key", lambda s=None, m=None: ("Linux", "x86_64"))
    monkeypatch.setitem(asp.RELEASES, ("Linux", "x86_64"), ("StereoPipeline-test.tar.bz2", "0" * 64, 1))
    with pytest.raises(asp.AspMissing, match="SHA-256"):
        asp.install(root=tmp_path / "root")
    assert not list((tmp_path / "root").glob("StereoPipeline-*"))
    monkeypatch.setitem(asp.RELEASES, ("Linux", "x86_64"), ("StereoPipeline-test.tar.bz2", good, 1))
    steps = []
    b = asp.install(lambda f, m: steps.append((f, m)), root=tmp_path / "root")
    assert b == tmp_path / "root" / "StereoPipeline-3.8.0-test" / "bin" and asp.version(b) == "3.8.0"
    assert asked[-1].endswith("/3.8.0/StereoPipeline-test.tar.bz2") and steps[-1][0] == 1.0
    assert asp.remove(tmp_path / "root") == 1


def _tool(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)


@needs_posix
def test_the_runner_reports_logs_and_fails(tmp_path):
    b = tmp_path / "bin"
    _tool(b, "point2dem", "echo \"args: $*\"\nprintf 'Writing: [****......] 40%%\\rWriting: [*********.] 90%%\\r"
                          "Writing: [**********] 100%%\\n'\necho done > \"$2\"\n")
    _tool(b, "pc_align", "echo 'ERROR: too few points' >&2\nexit 3\n")
    seen = []
    r = asp.Runner(b, tmp_path / "logs", progress=lambda f, m: seen.append((round(f, 3), m)))
    out = tmp_path / "out.txt"
    lines = r.run("point2dem", ["--tr", out], label="DEM", start=0.5, end=1.0, expect=(out,))
    assert lines[0] == f"args: --tr {out}" and out.read_text().strip() == "done"
    assert seen[0] == (0.5, "DEM") and seen[-1][0] == 1.0
    assert any("40%" in m for _, m in seen) and all(0.5 <= f <= 1.0 for f, _ in seen)
    log = (tmp_path / "logs" / "01-point2dem.log").read_text()
    assert log.startswith("$ ") and "[exit 0" in log
    with pytest.raises(asp.ToolError, match="too few points") as info:
        r.run("pc_align", ["a", "b"])
    assert info.value.log.name == "02-pc_align.log"
    with pytest.raises(asp.ToolError, match="no missing.tif"):
        r.run("point2dem", ["--tr", tmp_path / "x.txt"], expect=(tmp_path / "missing.tif",))
    assert [c["tool"] for c in r.calls] == ["point2dem", "pc_align", "point2dem"]


@needs_posix
def test_cancelling_stops_the_tool_and_its_children(tmp_path):
    b = tmp_path / "bin"
    marker = tmp_path / "child.pid"
    _tool(b, "parallel_stereo", f"sleep 60 &\necho $! > {marker}\nwhile true; do echo 'Correlation: [*...] 10%'; sleep 0.3; done\n")

    class Cancelled(Exception):
        pass

    def progress(f, m):
        if "10%" in m:
            raise Cancelled()

    r = asp.Runner(b, tmp_path / "logs", progress=progress)
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        r.run("parallel_stereo", [])
    assert time.monotonic() - t0 < 15
    pid = int(marker.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the child of the tool is still running")
    assert "[stopped]" in (tmp_path / "logs" / "01-parallel_stereo.log").read_text()


@pytest.mark.parametrize("name", ["Tell A&B", "Rossi's", "(2024)", "a$HOME", "città", "a;b", "x`y`"])
def test_symbols_in_a_path_go_through_a_link(tmp_path, monkeypatch, name):
    monkeypatch.setattr(asp, "_DIR", tmp_path / "plugin")
    work = tmp_path / name
    work.mkdir()
    link = asp.nospace(work)
    assert link != work and not asp.unsafe(link) and link.resolve() == work.resolve()
    monkeypatch.setattr(asp, "_DIR", work)  # nor is ASP installed there
    assert not asp.unsafe(asp.install_root()[0])
    assert asp.problem_of(work / "asp" / "bin")


@needs_posix
def test_an_old_asp_is_refused_and_the_newest_install_used(tmp_path, monkeypatch):
    monkeypatch.setattr(asp, "_DIR", tmp_path / "plugin")
    monkeypatch.delenv(asp.ENV_VAR, raising=False)
    old = fake_asp(tmp_path / "old", "3.5.0")
    assert "3.5.0" in asp.problem_of(old) and asp.MIN_VERSION in asp.problem_of(old)
    root = tmp_path / "plugin" / "asp"
    fake_asp(root / "StereoPipeline-3.9.0-test", "3.9.0")
    new = fake_asp(root / "StereoPipeline-3.10.0-test", "3.10.0")
    assert asp.find() == new and asp.problem_of(new) is None


@needs_posix
@pytest.mark.parametrize("body", ["sleep 60\n", "exec >/dev/null 2>&1\nsleep 60\n"])
def test_cancelling_a_tool_that_says_nothing(tmp_path, body):
    b = tmp_path / "bin"
    _tool(b, "bundle_adjust", body)
    t0 = time.monotonic()

    class Cancelled(Exception):
        pass

    def progress(f, m):
        if time.monotonic() - t0 > 1.0:  # the user presses Stop
            raise Cancelled()

    with pytest.raises(Cancelled):
        asp.Runner(b, tmp_path / "logs", progress=progress).run("bundle_adjust", [])
    assert time.monotonic() - t0 < 10
