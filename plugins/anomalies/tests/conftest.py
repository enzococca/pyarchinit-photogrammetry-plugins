"""The tests read the Italian texts of the plugin, whatever the language of the system; the PyArchInit home and
the folder of the plugins are temporary folders (never the user's own), the scenes are built in numpy."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PPG_LANG", "it")
os.environ.setdefault("PPG_NO_UPDATE_CHECK", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PPG_RENDERER", "software")
os.environ["PYARCHINIT_HOME"] = tempfile.mkdtemp(prefix="ppg-anomalies-pyarchinit-")
os.environ.setdefault("PPG_PLUGINS_DIR", tempfile.mkdtemp(prefix="ppg-anomalies-plugins-"))

sys.path.insert(0, str(Path(__file__).resolve().parent))  # the synthetic scenes (synth.py)

import pyarchinit_photogrammetry  # noqa: E402,F401 - first: it points rasterio at its own PROJ data


# ---------------------------------------------------------------- exit guard
# After the window tests, interpreter finalisation can crash in native destructors ("Segmentation fault ...
# <no Python frame>" on the Linux runner) although every test passed, as in the program's own tests: remove the
# temporary folders and leave through os._exit once pytest has printed its summary.
_exit_status = {"code": 0}


def pytest_sessionfinish(session, exitstatus):
    import shutil

    _exit_status["code"] = int(exitstatus)
    for name in ("PYARCHINIT_HOME", "PPG_PLUGINS_DIR"):
        path = os.environ.get(name, "")
        if Path(path).name.startswith("ppg-anomalies-"):
            shutil.rmtree(path, ignore_errors=True)


def pytest_unconfigure(config):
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
