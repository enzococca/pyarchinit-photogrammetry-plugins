"""Jarvis on the server: the short-lived secret and the read-only tools of the project."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from ppg_virtualp.jarvis import Jarvis, instructions
from ppg_virtualp.server import Refused, serve
from pyarchinit_photogrammetry.assistant import plugin_tools
from pyarchinit_photogrammetry.assistant.providers import ToolSpec
from pyarchinit_photogrammetry.pyarchinit import PyArchInit
from pyarchinit_photogrammetry.pyarchinit.demo_db import DEMO_SITE, create_demo_database
from test_plugin import project
from test_server import ask


class OpenAI(BaseHTTPRequestHandler):
    seen, answer = [], 200

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).seen.append((self.headers["Authorization"], json.loads(body)))
        out = json.dumps({"value": "ek_breve", "expires_at": 99} if self.answer == 200 else {"error": {}}).encode()
        self.send_response(self.answer)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


@pytest.fixture
def openai():
    OpenAI.seen, OpenAI.answer = [], 200
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), OpenAI)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1/realtime/client_secrets"
    httpd.shutdown()
    httpd.server_close()


def test_the_secret_is_asked_with_the_key_that_never_reaches_the_browser(tmp_path, openai):
    s = serve(tmp_path, web=tmp_path, jarvis=Jarvis(tmp_path / "r", get_key=lambda k: "sk-vera", url=openai, token=""))
    try:
        status, data, _ = ask(s, "POST", "/api/jarvis/segreto", {"modello": "gpt-realtime-2.1-mini"})
        assert status == 200 and json.loads(data) == {"segreto": "ek_breve", "scade": 99}
        auth, body = OpenAI.seen[0]
        assert auth == "Bearer sk-vera"
        assert body == {"session": {"type": "realtime", "model": "gpt-realtime-2.1-mini",
                                    "instructions": instructions("it"), "audio": {"output": {"voice": "marin"}}}}
        assert ask(s, "POST", "/api/jarvis/segreto", {"modello": "altro"})[0] == 400
        assert ask(s, "POST", "/api/jarvis/segreto", {"modello": "gpt-realtime-2.1"}, header=False)[0] == 403
        OpenAI.answer = 401
        status, data, _ = ask(s, "POST", "/api/jarvis/segreto", {"modello": "gpt-realtime-2.1"})
        assert status == 401 and "chiave" in json.loads(data)["errore"] and b"sk-vera" not in data
        assert b"sk-vera" not in ask(s, "GET", "/api/jarvis")[1]
    finally:
        s.close()


def test_without_key_or_network_it_says_what_to_do(tmp_path):
    none = Jarvis(tmp_path, get_key=lambda k: None)
    assert not none.status()["disponibile"] and "Assistente" in none.status()["perche"]
    offline = Jarvis(tmp_path, get_key=lambda k: "sk-x", url="http://127.0.0.1:9/nulla")
    with pytest.raises(Refused, match="rete"):
        offline.secret("gpt-realtime-2.1")


def names(jarvis):
    return {t["name"] for t in jarvis.specs()}


@pytest.fixture
def world(tmp_path):
    doc = project(tmp_path)
    pa = PyArchInit.connect(config_path=create_demo_database(tmp_path / "home", demo_content=False))
    now = {"doc": doc}
    jarvis = Jarvis(tmp_path / "r", document=lambda: now["doc"], project=doc.path, pa=lambda: pa, sito=DEMO_SITE,
                    get_key=lambda k: "sk-x")
    return jarvis, now, doc


def test_the_tools_read_the_project_and_change_nothing(world):
    jarvis, _, doc = world

    def provider(document):
        spec = lambda n: ToolSpec(n, n, {"type": "object", "properties": {}})
        return [plugin_tools.PluginTool(spec("legge"), lambda a: {"ok": 1}, changes=False),
                plugin_tools.PluginTool(spec("forse"), lambda a: {"ok": 1})]

    entry = plugin_tools.register(provider, owner="prova")
    try:
        found = names(jarvis)
        assert {"project_summary", "alignment_report", "markers", "dem_statistics", "scheda_us", "prova_legge"} <= found
        assert "prova_forse" not in found and not any(n.startswith("act_") for n in found)
        assert jarvis.run("prova_legge", {}) == {"ok": 1}
        assert "error" in jarvis.run("prova_forse", {}) and "error" in jarvis.run("act_build", {"product": "dem"})
    finally:
        plugin_tools.unregister(entry)
    assert doc.chunk.label in json.dumps(jarvis.run("project_summary", {}), ensure_ascii=False)
    form = jarvis.run("scheda_us", {"us": "1"})["schede"][0]
    assert form["us"] in (1, "1") and form["d_stratigrafica"] and "rapporti" in form


def test_bad_calls_and_another_project_answer_without_data(world, tmp_path):
    jarvis, now, _ = world
    assert "error" in jarvis.run("non_esiste", {}) and "error" in jarvis.run("markers", [1])
    assert "error" in jarvis.run("scheda_us", {"us": "99999"})
    (tmp_path / "b").mkdir()
    now["doc"] = project(tmp_path / "b")
    assert "cambiato" in jarvis.run("project_summary", {})["error"]
    now["doc"] = None
    assert "cambiato" in jarvis.run("project_summary", {})["error"]


def test_a_long_result_is_cut_and_says_so(world):
    jarvis, _, _ = world

    def provider(document):
        return [plugin_tools.PluginTool(ToolSpec("lungo", "l", {"type": "object", "properties": {}}),
                                        lambda a: {"testo": "a" * 50000}, changes=False)]

    entry = plugin_tools.register(provider, owner="prova")
    try:
        out = jarvis.run("prova_lungo", {})
        assert out["tagliato"] and len(out["testo"]) == 20000
    finally:
        plugin_tools.unregister(entry)


def test_without_a_project_there_are_no_tools(tmp_path):
    assert Jarvis(tmp_path, get_key=lambda k: "x").specs() == []


def test_screenshots_and_recordings_are_saved_without_overwriting(tmp_path):
    s = serve(tmp_path, web=tmp_path, jarvis=Jarvis(tmp_path / "r", get_key=lambda k: None, token=""))
    try:
        for expected in ("jarvis-1.png", "jarvis-1-2.png"):
            status, data, _ = ask(s, "PUT", "/api/jarvis/file/jarvis-1.png", b"immagine")
            assert status == 201 and json.loads(data) == {"file": expected}
        assert (tmp_path / "r" / "jarvis-1.png").read_bytes() == b"immagine"
        assert ask(s, "PUT", "/api/jarvis/file/v.webm", b"video")[0] == 201
        for bad in ("..%2Fx.png", "a.py", "a%3Ab.png", "a%2Fb.png", ".nascosto.png"):
            assert ask(s, "PUT", f"/api/jarvis/file/{bad}", b"x")[0] in (400, 404), bad
        assert ask(s, "PUT", "/api/jarvis/file/a.png", b"x", header=False)[0] == 403
        assert not (tmp_path / "x.png").exists()
    finally:
        s.close()


def test_the_view_of_the_program(tmp_path):
    with_window = Jarvis(tmp_path / "r", view=lambda: b"\x89PNG finta", get_key=lambda k: None)
    name = with_window.shot()["file"]
    assert name.endswith(".png") and (tmp_path / "r" / name).read_bytes() == b"\x89PNG finta"
    assert "programma" in Jarvis(tmp_path / "r", get_key=lambda k: None).shot()["error"]


def test_the_view_is_grabbed_from_the_window_in_its_own_thread(tmp_path):
    from ppg_virtualp import VirtualPPlugin
    from PySide6.QtWidgets import QApplication, QLabel, QTabWidget

    app = QApplication.instance() or QApplication([])
    tabs = QTabWidget()
    tabs.addTab(QLabel("vista"), "v")
    tabs.resize(200, 100)
    asked = []

    class Context:
        window = type("W", (), {"tabs": tabs})()

        def call_in_gui(self, function):  # the window queues it; here the interface loop runs it
            asked.append(function)

    plugin = VirtualPPlugin()
    plugin.context = Context()
    out = []
    worker = threading.Thread(target=lambda: out.append(plugin._view()))
    worker.start()
    while worker.is_alive():
        app.processEvents()
        if asked:
            asked.pop()()
        worker.join(0.01)
    assert out[0].startswith(b"\x89PNG")


def test_the_3d_view_is_taken_from_its_canvas(tmp_path):
    import numpy as np
    from ppg_virtualp import VirtualPPlugin
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QTabWidget, QWidget

    QApplication.instance() or QApplication([])
    view = QWidget()  # as ModelView: the frame is on its canvas
    view.canvas = SimpleNamespace(grab_array=lambda: np.full((20, 30, 3), (255, 0, 0), np.uint8))
    tabs = QTabWidget()
    tabs.addTab(view, "3d")
    plugin = VirtualPPlugin()
    plugin.context = SimpleNamespace(window=SimpleNamespace(tabs=tabs), call_in_gui=lambda function: function())
    picture = QImage.fromData(plugin._view())
    assert (picture.width(), picture.height()) == (30, 20) and picture.pixelColor(5, 5).name() == "#ff0000"


def test_it_carries_out_commands_and_answers_in_the_language_chosen():
    text = instructions("en")
    assert "Rispondi sempre in inglese" in text and "senza chiedere conferma" in text
    assert "Rispondi sempre in italiano" in instructions(None) and instructions("boh") == instructions("it")
