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
