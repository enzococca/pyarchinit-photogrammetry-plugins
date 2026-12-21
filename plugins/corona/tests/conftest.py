"""The tests read the Italian texts of the plugin, whatever the language of the system; the PyArchInit home and
the folder of the plugins are temporary folders (never the user's own); ASP is never run: the tests replace the
subprocess boundary with a fake (``fake_asp.py``), and the scans are tiny synthetic rasters."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PPG_LANG", "it")
os.environ.setdefault("PPG_NO_UPDATE_CHECK", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PPG_RENDERER", "software")
os.environ["PYARCHINIT_HOME"] = tempfile.mkdtemp(prefix="ppg-corona-pyarchinit-")
os.environ.setdefault("PPG_PLUGINS_DIR", tempfile.mkdtemp(prefix="ppg-corona-plugins-"))
os.environ.pop("PPG_ASP", None)  # never the ASP of the computer

sys.path.insert(0, str(Path(__file__).resolve().parent))  # the fakes and the synthetic scans

import pyarchinit_photogrammetry  # noqa: E402,F401 - first: it points rasterio at its own PROJ data

_exit_status = {"code": 0}


def pytest_sessionfinish(session, exitstatus):
    import shutil

    _exit_status["code"] = int(exitstatus)
    for name in ("PYARCHINIT_HOME", "PPG_PLUGINS_DIR"):
        path = os.environ.get(name, "")
        if Path(path).name.startswith("ppg-corona-"):
            shutil.rmtree(path, ignore_errors=True)


def pytest_unconfigure(config):
    # after the window tests the interpreter can crash in native destructors although every test passed (as in the
    # program's tests): leave through os._exit once pytest has printed its summary
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
    except Exception:
        app = None
    if app is None:
        return
    app.processEvents()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(_exit_status["code"])
