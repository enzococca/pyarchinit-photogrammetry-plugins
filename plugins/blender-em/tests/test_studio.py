"""The Blender of the tests (:mod:`studio`): never the one of the user, nor its folders, and none left open."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import studio
from studio import USER


@pytest.fixture
def elsewhere(tmp_path, monkeypatch):
    """The environment of a user who keeps the folders of Blender in places of their own."""
    for name in USER:
        monkeypatch.setenv(name, str(tmp_path / "user" / name))
    studio.isolate(tmp_path / "alone", monkeypatch.setenv)
    return tmp_path / "alone"


def test_every_folder_of_blender_is_isolated(elsewhere):
    for name in (*USER, "HOME", "APPDATA", "XDG_CONFIG_HOME", "TMPDIR", "TEMP", "TMP"):
        assert Path(os.environ[name]).is_relative_to(elsewhere) and Path(os.environ[name]).is_dir(), name


@pytest.fixture
def bare(monkeypatch):
    """No folder of Blender named: that of the user would be taken. No program is named, so that none could start."""
    for name in (*USER, "PPG_TEST_BLENDER", "PPG_TEST_BMCP"):
        monkeypatch.delenv(name, raising=False)


NOWHERE = "/nowhere/at/all/"


@pytest.mark.parametrize("command, more", [
    ([NOWHERE + "Blender", "--background"], {}), ([NOWHERE + "Blender 5.1/blender.exe"], {}), (NOWHERE + "blender --background", {"shell": True}),
    (["open", "-a", "Blender"], {}), ([NOWHERE + "rust-blender-mcp", "doctor"], {}), ([NOWHERE + "server", "--blender", NOWHERE + "B"], {}),
    (["b"], {"executable": NOWHERE + "blender"}), (Path(NOWHERE + "Blender"), {})])
def test_a_blender_that_is_not_isolated_fails_the_test(bare, caught, command, more):
    with pytest.raises(pytest.fail.Exception, match="BLENDER_USER_RESOURCES"):
        subprocess.run(command, **more)
    assert caught
    caught.clear()  # meant


def test_also_when_one_folder_alone_is_of_the_user(elsewhere, caught):
    """The environment passed counts, not the one of the tests."""
    for env in ({**os.environ, "BLENDER_USER_CONFIG": str(elsewhere.parent / "user")}, {k: v for k, v in os.environ.items() if k != USER[3]}, {}):
        with pytest.raises(pytest.fail.Exception, match="BLENDER_USER"):
            subprocess.Popen([NOWHERE + "blender"], env=env)
    caught.clear()


def test_the_rest_starts_as_before(bare, elsewhere, tmp_path):
    # close_fds=False, here as in the plugin: without it Python forks, and after SpatiaLite is loaded a fork may abort on macOS
    script = tmp_path / "blender_project.py"
    script.write_text("print('here')")
    assert subprocess.run([sys.executable, str(script)], capture_output=True, text=True, close_fds=False).stdout.strip() == "here"
    with pytest.raises(FileNotFoundError):  # isolated: it is really looked for
        subprocess.run([NOWHERE + "blender"], close_fds=False)


def test_a_studio_wants_the_isolation(bare, tmp_path):
    with pytest.raises(RuntimeError, match="isolate"):
        studio.Studio(NOWHERE + "blender", tmp_path / "project.json", tmp_path)


@pytest.mark.blender
@pytest.mark.skipif(studio.blender_program() is None, reason=studio.NO_BLENDER)
def test_blender_itself_sees_only_those(elsewhere):
    from ppg_blender_em import blender

    script = "import bpy; print('SEEN', [bpy.utils.user_resource(k) for k in ('CONFIG', 'SCRIPTS', 'EXTENSIONS', 'DATAFILES')] + [bpy.app.tempdir])"
    said = subprocess.run([studio.blender_program(), "--background", "--python-expr", script], env=blender.environment(), capture_output=True, text=True, timeout=120, close_fds=False)
    places = eval(next(line for line in said.stdout.splitlines() if line.startswith("SEEN"))[5:])
    assert len(places) == 5 and all(Path(p).resolve().is_relative_to(elsewhere.resolve()) for p in places), places


def test_the_blender_of_the_user_is_not_taken(monkeypatch):
    monkeypatch.delenv("PPG_TEST_BLENDER", raising=False)
    here = str(Path(__file__).resolve())
    monkeypatch.setenv("PPG_BLENDER", here)
    assert studio.blender_program() is None
    monkeypatch.setenv("PPG_TEST_BLENDER", here)
    assert studio.blender_program() == here


@pytest.fixture
def started(monkeypatch):
    """The processes started."""
    out, plain = [], subprocess.Popen

    def popen(*a, **k):
        out.append(plain([sys.executable, "-c", "import time; time.sleep(60)"], stdout=k.get("stdout"), stderr=k.get("stderr")))
        return out[-1]

    monkeypatch.setattr(studio.subprocess, "Popen", popen)
    yield out
    for p in out:
        p.kill()


def test_a_blender_that_does_not_answer_is_closed(started, elsewhere, monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "WAIT", 0.3)
    with pytest.raises(AssertionError, match="did not answer"):
        studio.Studio("blender", tmp_path / "ppg_scene.json", tmp_path)
    assert len(started) == 1 and started[0].poll() is not None


def test_a_link_that_does_not_close_leaves_no_blender(started, elsewhere, monkeypatch, tmp_path):
    from ppg_blender_em import mcp_client, server

    class Client:
        def __init__(self, *a):
            pass

        def start(self):
            raise RuntimeError("no server")

        def close(self):
            raise OSError("broken pipe")

    monkeypatch.setattr(studio.Studio, "user", lambda self, code, **values: None)
    monkeypatch.setattr(mcp_client, "McpClient", Client)
    monkeypatch.setattr(server, "_into_blender", lambda *a: None)
    with pytest.raises((RuntimeError, OSError)):
        with studio.linked_studio("blender", Path("bmcp"), tmp_path / "ppg_scene.json", tmp_path, None, None):
            pass
    assert len(started) == 1 and started[0].poll() is not None
