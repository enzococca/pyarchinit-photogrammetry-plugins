"""The tests read the Italian texts of the plugin, whatever the language of the system; they never reach the
network: the server is the fake one of ``fake_roboflow.py`` on 127.0.0.1."""
import os

os.environ.setdefault("PPG_LANG", "it")
os.environ.setdefault("PPG_NO_UPDATE_CHECK", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("ROBOFLOW_API_KEY", None)
