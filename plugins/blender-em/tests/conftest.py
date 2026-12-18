"""The tests read the Italian texts of the plugin, whatever the language of the system, and none of them starts the Blender of
who runs them: a Blender, or its server, starts only in the folders of :func:`studio.isolate`, else the test fails."""
import functools
import os
import subprocess

import pytest
import studio

os.environ.setdefault("PPG_LANG", "it")
os.environ.setdefault("PPG_NO_UPDATE_CHECK", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PPG_RENDERER", "software")


def pytest_configure(config):
    config.addinivalue_line("markers", "blender: needs a Blender, named by PPG_TEST_BLENDER; some also rust-blender-mcp")


_caught: list[str] = []
_start = subprocess.Popen.__init__


@functools.wraps(_start)
def _guarded(self, args, bufsize=-1, executable=None, *more, **named):
    places = list(more)
    env = named["env"] if "env" in named else places[7] if len(places) > 7 else None
    if studio.starts_blender(args, executable) and (found := studio.not_isolated(env)):
        _caught.append(f"Blender started without studio.isolate(): {', '.join(found)} of the user. {args}")
        pytest.fail(_caught[-1])
    _start(self, args, bufsize, executable, *more, **named)


subprocess.Popen.__init__ = _guarded


@pytest.fixture(autouse=True)
def caught():
    """Every start of a Blender outside the isolation during the test, which fails also when the code under test, or a thread of
    it, has swallowed the failure. A test of this guard empties it."""
    _caught.clear()
    yield _caught
    if _caught:
        pytest.fail("\n".join(_caught))
