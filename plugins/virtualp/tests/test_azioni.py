"""Jarvis acting on the project, through the program's own window methods."""
import json
import time

import pytest
from ppg_virtualp.jarvis import Jarvis
from ppg_virtualp.server import serve
from test_plugin import project
from test_server import ask


class Window:
    """What the program's window offers to whoever acts; an action ends when ``finish`` is called."""

    def __init__(self):
        self.ran, self.done, self.saved, self.stopped = [], None, 0, 0
        self.runner = type("R", (), {"cancel": lambda _: setattr(self, "stopped", self.stopped + 1)})()

    def run_action(self, name, args, done):
        self.ran.append((name, args))
        self.done = done
        if name in ("show", "select_photos"):
            done({"ran": True})
        return True

    def save_document(self):
        self.saved += 1
        return True


@pytest.fixture
def world(tmp_path):
    doc = project(tmp_path)
    window, now = Window(), {"doc": doc}
    jarvis = Jarvis(tmp_path / "r", document=lambda: now["doc"], project=doc.path, window=window,
                    gui=lambda f: f(), get_key=lambda k: "sk-x", token="")
    return jarvis, window, now, doc


def finished(jarvis, started):
    return jarvis.job(started["lavoro"])


def test_the_actions_are_offered_only_with_a_window(world, tmp_path):
    jarvis, _, _, doc = world
    names = {t["name"] for t in jarvis.actions()}
    assert {"act_show", "act_build", "act_export", "act_run_script", "salva_progetto"} <= names
    assert "path" not in json.dumps([t for t in jarvis.actions() if t["name"] == "act_export"])
    assert Jarvis(tmp_path, document=lambda: doc, project=doc.path, get_key=lambda k: "x").actions() == []


def test_what_only_shows_runs_at_once(world):
    jarvis, window, _, _ = world
    out = jarvis.act("act_show", {"what": "dem"})
    assert finished(jarvis, out) == {"fatto": True, "esito": {"ran": True}} and window.ran == [("show", {"what": "dem"})]


def test_the_rest_waits_for_the_confirmation(world):
    jarvis, window, _, doc = world
    asked = jarvis.act("act_build", {"product": "dem"})["conferma"]
    assert asked["titolo"] == "Ricostruisci" and asked["chunk"] == doc.chunk.key and "dem" in asked["dettagli"]
    assert not window.ran and not asked["codice"]
    started = jarvis.act("act_build", {"product": "dem"}, confirmed=True, chunk=asked["chunk"])
    assert finished(jarvis, started) == {"fatto": False}
    assert "error" in jarvis.act("act_stones", {}, confirmed=True, chunk=asked["chunk"])  # one at a time
    jarvis.stop()
    assert window.stopped == 1
    window.done({"error": "manca la nuvola"})
    assert finished(jarvis, started) == {"fatto": True, "esito": {"error": "manca la nuvola"}}
    script = jarvis.act("act_run_script", {"source": "print(1)"})["conferma"]
    assert script["codice"] and script["dettagli"] == "print(1)"


def test_script_only_arguments_never_come_from_the_model(world):
    jarvis, window, _, doc = world
    jarvis.act("act_export", {"what": "dem", "format": "tif", "path": "/tmp/x"}, confirmed=True, chunk=doc.chunk.key)
    assert window.ran == [("export", {"what": "dem", "format": "tif"})]


def test_save_asks_first(world):
    jarvis, window, _, doc = world
    assert jarvis.act("salva_progetto", {})["conferma"]["titolo"] == "Salva il progetto" and not window.saved
    out = jarvis.act("salva_progetto", {}, confirmed=True, chunk=doc.chunk.key)
    assert window.saved == 1 and finished(jarvis, out)["esito"] == {"ran": True}


def test_changed_chunk_or_project_runs_nothing(world, tmp_path):
    jarvis, window, now, doc = world
    asked = jarvis.act("act_build", {"product": "dem"})["conferma"]
    other = doc.add_chunk("altro")
    doc.active_chunk = doc.chunks.index(other) if isinstance(getattr(doc, "active_chunk", None), int) else other
    if doc.chunk is other:
        assert "cambiato" in jarvis.act("act_build", {"product": "dem"}, confirmed=True, chunk=asked["chunk"])["error"]
    assert "cambiato" in jarvis.act("act_build", {"product": "dem"}, confirmed=True, chunk="altra-chiave")["error"]
    now["doc"] = None
    assert "error" in jarvis.act("act_show", {"what": "dem"})
    assert "error" in jarvis.act("act_nulla", {}) and not window.ran


def test_an_action_that_cannot_start_says_so(world):
    jarvis, window, _, doc = world

    def broken(name, args, done):
        raise RuntimeError("rotto")

    window.run_action = broken
    out = jarvis.act("act_show", {"what": "dem"})
    assert "rotto" in finished(jarvis, out)["esito"]["error"]
    assert "lavoro" in jarvis.act("act_show", {"what": "dem"})  # and the next one can start


def test_the_routes_need_the_token_of_this_run(tmp_path, world):
    _, window, now, doc = world
    jarvis = Jarvis(tmp_path / "r", document=lambda: now["doc"], project=doc.path, window=window, gui=lambda f: f(),
                    get_key=lambda k: "sk-x")
    assert len(jarvis.token) >= 16
    s = serve(tmp_path, web=tmp_path, jarvis=jarvis)
    try:
        body = {"nome": "act_show", "argomenti": {"what": "dem"}}
        for path in ("azione", "segreto", "strumento", "vista"):
            status, data, _ = ask(s, "POST", f"/api/jarvis/{path}", body)
            assert status == 403 and "programma" in json.loads(data)["errore"], path
        assert not window.ran
        jarvis.token = "abc"

        import http.client

        c = http.client.HTTPConnection("127.0.0.1", int(s.url.rsplit(":", 1)[1]), timeout=10)
        c.request("POST", "/api/jarvis/azione", body=json.dumps(body), headers={"X-VirtualP": "1", "X-Jarvis": "abc"})
        assert "lavoro" in json.loads(c.getresponse().read())
        c.close()
        time.sleep(0)
    finally:
        s.close()


def test_save_waits_for_the_step_that_is_running(world):
    jarvis, window, _, doc = world
    window.runner.busy = True
    out = jarvis.act("salva_progetto", {}, confirmed=True, chunk=doc.chunk.key)
    assert "in corso" in finished(jarvis, out)["esito"]["error"] and not window.saved


def test_a_window_that_cannot_be_reached_leaves_no_action_stuck(world):
    jarvis, window, _, _ = world

    def gone(function):
        raise RuntimeError("Internal C++ object already deleted")

    good, jarvis.gui = jarvis.gui, gone
    assert "deleted" in finished(jarvis, jarvis.act("act_show", {"what": "dem"}))["esito"]["error"]
    jarvis.gui = good
    assert "lavoro" in jarvis.act("act_show", {"what": "dem"})


def test_a_long_answer_stays_a_failure(world):
    jarvis, window, _, doc = world
    out = jarvis.act("act_stones", {}, confirmed=True, chunk=doc.chunk.key)
    window.done({"error": "x" * 50000})
    result = finished(jarvis, out)["esito"]
    assert result["tagliato"] and result["error"].startswith("x") and len(json.dumps(result)) < 30000
