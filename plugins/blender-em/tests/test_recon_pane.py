"""The section *Ricostruzioni* of the pane: the server that follows the Blender opened here, the proposals of the
assistant accepted, retouched, discarded and withdrawn, the form in PyArchInit, the environment. Blender is the one in
memory, except where a real process is needed: then a Python stands for it and for its server."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_blender import FakeBlender, box
from samples import emjson
from test_plugin import _wait, window  # noqa: F401 - the fixture
from test_recon_back import CONTEXT, RECON, SHIFT

from ppg_blender_em import BlenderEmPlugin, blender, inbox, recon, recon_guard, recon_link, server
from ppg_blender_em import emjson as em
from ppg_blender_em.recon import Ledger
from ppg_blender_em.recon_guard import Refused

UNITS = [("1", "US", "1"), ("1", "USM", "2"), ("1", "US", "3"), ("2", "US", "4")]


class Process:
    """A Blender launched by the plugin, until it is ``over``."""

    def __init__(self, pid=4242):
        self.pid, self.over = pid, None

    def poll(self):
        return self.over

    def terminate(self):
        self.over = 0

    def wait(self, timeout=None):
        return self.over


@pytest.fixture
def pane(tmp_path, window, monkeypatch):  # noqa: F811
    """The plugin in a window, Blender open on its project; ``propose`` is what the assistant does."""
    from pyarchinit_photogrammetry.plugins import Context

    w, qapp, doc, problems = window
    path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    ids = emjson(path, units=UNITS)
    scene = FakeBlender()
    scene.shift = list(SHIFT)
    for name, parent in ((RECON, None), ("Età romana", RECON), (CONTEXT, None)):
        scene.collection(name, *([parent] if parent else []))
    work = SimpleNamespace(w=w, qapp=qapp, chunk=doc.chunk, path=path, ids=ids, blender=scene, problems=problems, messages=[], asked=[],
                           answer=True, launched=[], scenes=[scene], clients=[], context=Context("blender-em", tmp_path / "plugin", window=w))
    plugin = work.plugin = BlenderEmPlugin()

    def client(command, env):
        work.clients.append((command, env))
        return work.scenes[-1]

    def launch(*args, **kwargs):
        work.launched.append(Process(4242 + len(work.launched)))
        return work.launched[-1]

    monkeypatch.setattr(recon_link, "McpClient", client)
    monkeypatch.setattr(recon_link, "PAUSE", 0.01)
    monkeypatch.setattr(server, "binary", lambda folder: Path("/opt/rust-blender-mcp"))
    monkeypatch.setattr(server, "archive", lambda: "rust-blender-mcp-aarch64-apple-darwin.tar.gz")
    monkeypatch.setattr(blender, "find_blender", lambda configured=None: "/opt/blender")
    monkeypatch.setattr(blender, "launch", launch)
    monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": work.messages.append((kind, text + details)))
    monkeypatch.setattr(plugin, "_confirm", lambda text, yes: work.asked.append(text) or work.answer)
    plugin.activate(work.context)
    plugin._store(doc.chunk, emjson=path, root=None)
    plugin.refresh_pane()
    work.section, work.steps = plugin.pane.recon, plugin.pane.recon.steps

    def settle():
        for _ in range(5):
            w.runner.wait()
            qapp.processEvents()
        assert _wait(qapp, lambda: not work.section.looking and not work.section.working and not getattr(work.section, "checking", False) and not w.runner.busy)

    def opened():
        plugin.open_blender()
        settle()
        assert _wait(qapp, lambda: work.steps.link.state == recon_link.READY), work.steps.link.error
        settle()

    def propose(*names, unit="2", **more):
        for n in names:
            if n not in scene.objects:
                scene.add(n, "Età romana")
                scene.shapes[n] = box()
        nid = next(k for k, v in ids.items() if v[2] == unit)
        given = {"name": "Muro nord", "type": "USVs", "epoch": {"id": "ep-roman", "name": "Età romana"}, "method": "per simmetria",
                 "completes": [{"id": nid, "name": "{0}.{1}{2}".format(*ids[nid])}], "objects": list(names),
                 "measures": {"height_m": 3, "box_footprint_m2": 2, "volume_m3": 6}, **more}
        said = recon.propose(given, em.load(path), plugin.folders(doc.chunk), request="Alza il muro")
        work.section.tick()
        work.section.look()
        settle()
        return said["id"]

    vars(work).update(settle=settle, opened=opened, propose=propose, card=lambda key: work.section.cards[key],
                      proposal=lambda key: Ledger(plugin.folders(doc.chunk)).get(key), matrix=lambda: em.load(path),
                      overlay=lambda: em.overlay_path(path),
                      proxies=lambda: {e["name"]: e for e in work.chunk.meta.get("proxies") or []})
    yield work
    plugin.deactivate()
    work.context.release()


def said(widget) -> str:
    """Every text a widget shows, not its tooltips."""
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel

    return "\n".join([x.text() for k in (QLabel, QAbstractButton) for x in widget.findChildren(k) if not x.isHidden()] +
                     [x.currentText() for x in widget.findChildren(QComboBox)])


def pick(combo, text):
    index = next(i for i in range(combo.count()) if text in combo.itemText(i))
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


# -- the server ------------------------------------------------------------------------------------

def test_tools_registered_only_with_the_hook(tmp_path, pane, monkeypatch):
    from pyarchinit_photogrammetry.assistant import plugin_tools
    from pyarchinit_photogrammetry.plugins import Context

    def ours():
        return [x for x in plugin_tools.tools(pane.w.doc) if x.spec.name == "blender_em_build"]

    assert not pane.steps.tools(pane.w.doc)  # no Blender open: nothing to offer
    pane.opened()
    assert [x.spec.name for x in pane.steps.tools(pane.w.doc)] == ["scene", "measure", "look", "build", "undo", "recon_propose", "aspect"]
    assert ours()
    # an older program: the plugin works as before, and the section says which one is needed
    monkeypatch.delattr(Context, "add_assistant_tools")
    monkeypatch.delattr(Context, "assistant_hook")
    old, context = BlenderEmPlugin(), Context("blender-em", tmp_path / "old", window=pane.w)
    old.activate(context)
    try:
        assert "2.4.0" in old.pane.recon.l_state.text() and old.pane.recon.b_install.isHidden()
        old.open_blender()
        pane.settle()
        assert len(pane.launched) == 2 and len(pane.clients) == 1 and old.pane.recon.steps.link.state == recon_link.OFF
    finally:
        old.deactivate()
        context.release()


def test_the_server_follows_the_blender_opened_here(pane):
    assert "Apri in Blender" in pane.section.l_state.text()
    pane.opened()
    [(command, env)] = pane.clients
    assert command == server.command("/opt/rust-blender-mcp", 4242) and env == server.environment()
    assert pane.steps.link.session.pid == 4242 and "collegato" in pane.section.l_state.text().lower()
    pane.plugin.open_blender()  # it is open on this project already
    pane.settle()
    assert len(pane.launched) == 1 and len(pane.clients) == 1


def test_a_proposal_just_made_is_not_missing_from_blender(pane):
    pane.opened()
    pane.blender.add("Merlo", "Età romana")
    pane.blender.shapes["Merlo"] = box()
    (build,) = [x for x in pane.steps.tools(pane.w.doc) if x.spec.name == "recon_propose"]
    build.run({"name": "Merlatura", "type": "USVs", "completes": ["1.USM2"], "method": "Per confronto.", "objects": ["Merlo"]})
    assert "Merlo" in pane.steps.seen["there"]
    assert not any("Merlo" in w for row in pane.steps.rows() for w in row.warnings)


def test_an_em_json_written_again_reaches_the_assistant(pane):
    pane.opened()
    session = pane.steps.link.session
    assert len(session.matrix.units) == 4
    time.sleep(0.01)
    emjson(pane.path, units=UNITS[:3])
    pane.section.tick()
    pane.settle()
    assert len(session.matrix.units) == 3


def test_the_request_and_the_model_are_recorded(pane, monkeypatch):
    pane.opened()
    turns = [SimpleNamespace(role="user", text="vecchia"), SimpleNamespace(role="assistant", text="ecco"),
             SimpleNamespace(role="user", text="Alza il muro fino a 3 m"), SimpleNamespace(role="assistant", text="")]
    talk = SimpleNamespace(history=turns, provider=SimpleNamespace(kind="local", model="qwen", label="Locale · qwen"))
    monkeypatch.setattr(pane.w.assistant, "assistant", talk)
    tools = {x.spec.name: x for x in pane.steps.tools(pane.w.doc)}
    pane.blender.add("Muro", "Età romana")
    answer = tools["recon_propose"].run({"name": "Muro nord", "method": "per simmetria", "completes": ["1.USM2"], "epoch": "Età romana",
                                         "objects": ["Muro"]})
    assert "error" not in answer, answer
    p = pane.proposal(answer["proposal"])
    assert (p.request, p.provider, p.model) == ("Alza il muro fino a 3 m", "local", "qwen")
    assert _wait(pane.qapp, lambda: p.id in pane.section.cards)  # shown by itself
    monkeypatch.setattr(pane.w.assistant, "assistant", None)  # not known: the tools are there all the same
    assert pane.steps.tools(pane.w.doc) and pane.steps.link.session.request == ""


def test_blender_closed_shows_the_error_and_restarts_the_server(pane):
    pane.opened()
    pane.launched[0].over = 0
    pane.section.tick()
    assert "chiuso" in pane.section.l_state.text() and not pane.section.b_restart.isHidden()
    assert _wait(pane.qapp, lambda: pane.blender.closed == 1)  # its server with it
    assert not pane.steps.tools(pane.w.doc)
    pane.blender.running = True
    pane.section.b_restart.click()  # opens Blender, and the server after it
    pane.settle()
    assert _wait(pane.qapp, lambda: pane.steps.link.state == recon_link.READY)
    assert [c[0][-1] for c in pane.clients] == ["4242", "4243"]
    # the server alone dies: the same Blender, another server
    pane.blender.running = False
    pane.section.tick()
    assert "interrotto" in pane.section.l_state.text()
    pane.blender.running = True
    pane.section.b_restart.click()
    assert _wait(pane.qapp, lambda: pane.steps.link.state == recon_link.READY)
    assert len(pane.launched) == 2 and [c[0][-1] for c in pane.clients] == ["4242", "4243", "4243"]


def test_a_blender_without_the_extension_is_said(pane, monkeypatch):
    monkeypatch.setattr(recon_link, "WAIT", 0.05)
    pane.blender.answers["scene"] = {"error": "no Blender instance found for pid 4242."}
    pane.plugin.open_blender()
    pane.settle()
    assert _wait(pane.qapp, lambda: pane.steps.link.state == recon_link.FAILED)
    pane.qapp.processEvents()
    assert "estensione" in pane.section.l_state.text() and not pane.section.b_install.isHidden() and pane.blender.closed


def test_nothing_is_installed_without_asking(pane, monkeypatch):
    done = []
    monkeypatch.setattr(server, "binary", lambda folder: None if not done else Path("/opt/rust-blender-mcp"))
    monkeypatch.setattr(server, "install", lambda folder, exe, progress=None: done.append((Path(folder), exe)) or Path("/opt/x"))
    pane.section.refresh()
    assert not pane.section.b_install.isHidden() and not done
    pane.answer = False
    pane.section.b_install.click()
    pane.settle()
    [question] = pane.asked
    assert all(x in question for x in ("github.com/EL4CTEO/rust-blender-mcp", "6,2 MB", "estensione", "/opt/blender", server.VERSION)) and not done
    pane.answer = True
    pane.section.b_install.click()
    pane.settle()
    assert done == [(pane.context.data_dir, "/opt/blender")] and pane.section.b_install.isHidden()


def test_an_installation_can_be_given_up(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.core.progress import Cancelled

    def stop(fraction, message):
        raise Cancelled

    monkeypatch.setattr(server, "archive", lambda: "rust-blender-mcp-aarch64-apple-darwin.tar.gz")
    monkeypatch.setattr(server, "_download", lambda name, path, progress: path.write_bytes(b"x") and progress(0.1, ""))
    with pytest.raises(Cancelled):
        server.install(tmp_path, "/opt/blender", stop)
    assert not [*(tmp_path / "bin").iterdir()]


def test_an_installation_that_fails_says_why(pane, monkeypatch):
    monkeypatch.setattr(server, "binary", lambda folder: None)

    def fail(*a, **k):
        raise RuntimeError("Blender is running with the bridge loaded (pid [12]). Close it first")

    monkeypatch.setattr(server, "install", fail)
    pane.section.refresh()
    pane.section.b_install.click()
    pane.settle()
    assert "Chiudi" in pane.messages[-1][1] and "bridge loaded" in pane.messages[-1][1] and not pane.problems


def test_blender_open_is_closed_before_installing(pane, monkeypatch):
    pane.opened()
    monkeypatch.setattr(server, "install", lambda *a, **k: pytest.fail("installed"))
    pane.section.install()
    assert "Chiudi" in pane.messages[-1][1] and not pane.asked


def test_windows_on_arm_has_a_message_instead_of_the_button(pane, monkeypatch):
    monkeypatch.setattr(server, "archive", lambda: None)
    pane.section.refresh()
    assert "Windows ARM64" in pane.section.l_state.text()
    assert pane.section.b_install.isHidden() and pane.section.b_restart.isHidden()


PYTHON = [sys.executable, "-c", "import time; time.sleep(60)"]


@pytest.mark.parametrize("how", ["plugin", "program"])
def test_no_process_left_behind(pane, monkeypatch, how):
    """Real processes: the server always ends with the plugin or with the program. Blender is of the user: it stays."""
    import subprocess

    from ppg_blender_em.mcp_client import McpClient

    clients = []

    def client(command, env):
        clients.append(McpClient([sys.executable, str(Path(__file__).with_name("fake_mcp_server.py"))], dict(env)))
        clients[-1].call = pane.blender.call
        return clients[-1]

    processes = []
    monkeypatch.setattr(recon_link, "McpClient", client)
    monkeypatch.setattr(blender, "launch", lambda *a, **k: processes.append(subprocess.Popen(PYTHON, close_fds=False)) or processes[-1])
    try:
        pane.opened()
        assert clients[0].alive() and processes[0].poll() is None
        pane.plugin.deactivate() if how == "plugin" else pane.qapp.aboutToQuit.emit()
        assert clients[0]._process.poll() is not None and processes[0].poll() is None
    finally:
        processes[0].kill()
        processes[0].wait()


def test_the_box_of_an_error_has_room_for_it(pane):
    from pyarchinit_photogrammetry.gui import theme

    theme.apply(pane.qapp, "light")
    pane.opened()
    pane.plugin.pane.show()
    pane.launched[0].over = 0
    pane.section.tick()
    label = pane.section.l_state
    assert label.objectName() == "hintBox"
    assert label.heightForWidth(400) >= label.fontMetrics().height() + 12  # the padding of the box


def test_a_blender_left_open_is_said_to_be_unknown(pane):
    """Closing the program leaves Blender open: started again, it does not know it."""
    assert "Apri in Blender" in pane.section.l_state.text() and "sessione precedente" in pane.section.l_state.text()


def test_the_program_that_closes_takes_the_server_along(pane):
    pane.opened()
    pane.qapp.aboutToQuit.emit()
    assert pane.blender.closed == 1 and pane.launched[0].poll() is None


def test_a_blender_of_another_project_is_not_used(tmp_path, pane):
    pane.opened()
    key = pane.propose("Muro")
    other = tmp_path / "Altro" / "EM" / "Altro.em.json"
    emjson(other, units=UNITS)
    pane.plugin._store(pane.chunk, emjson=other, root=None)
    pane.plugin.refresh_pane()
    assert not pane.steps.tools(pane.w.doc) and "altro progetto" in pane.section.l_state.text() and key not in pane.section.cards


def test_no_second_blender_on_a_project_still_open(tmp_path, pane):
    def server_anew():  # each server its own end of the line
        pane.scenes.append(FakeBlender())

    pane.opened()
    server_anew()
    other = tmp_path / "Altro" / "EM" / "Altro.em.json"
    emjson(other, units=UNITS)
    pane.plugin._store(pane.chunk, emjson=other, root=None)
    pane.opened()
    assert len(pane.launched) == 2 and pane.clients[-1][0][-1] == "4243"
    pane.plugin._store(pane.chunk, emjson=pane.path, root=None)
    server_anew()
    pane.opened()  # the first is still there: its server again, and no other Blender on the same file
    assert len(pane.launched) == 2 and pane.clients[-1][0][-1] == "4242"
    pane.launched[0].over = 0
    server_anew()
    pane.opened()
    assert len(pane.launched) == 3


def test_what_was_seen_is_of_its_project(tmp_path, pane):
    pane.opened()
    for n in ("Palma", "Falaj"):
        pane.blender.add(n, CONTEXT)
    pane.section.look()
    pane.settle()
    assert pane.steps.seen and not pane.section.context_box.isHidden()
    other = tmp_path / "Altro" / "EM" / "Altro.em.json"
    emjson(other, units=UNITS)
    pane.plugin._store(pane.chunk, emjson=other, root=None)
    pane.plugin.refresh_pane()
    assert pane.steps.seen is None and pane.section.context_box.isHidden()


def test_a_blender_that_hangs_can_be_given_up(pane):
    """Annulla, while Blender does not answer: the window is free at once, and what was done is said on the card."""
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hang = {"file"}
    pane.card(key).b_accept.click()
    assert _wait(pane.qapp, lambda: any(c[0] == "file" for c in pane.blender.calls)) and pane.w.runner.busy
    began = time.monotonic()
    pane.w.runner.cancel()
    assert _wait(pane.qapp, lambda: not pane.w.runner.busy) and time.monotonic() - began < 2
    pane.blender.hang = set()
    pane.settle()
    assert pane.proposal(key).state == "accepted" and "geometria" in said(pane.card(key)) and "Riprova" in pane.card(key).b_deliver.text()
    pane.card(key).b_deliver.click()
    pane.settle()
    assert "USVs1" in pane.proxies()


def test_an_assistant_at_work_is_said_at_once(pane):
    import threading

    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hang = {"measure"}
    session = pane.steps.link.session
    work = threading.Thread(target=session.run, args=("measure", {"objects": ["Muro"]}))
    work.start()
    try:
        assert _wait(pane.qapp, lambda: any(c[0] == "measure" for c in pane.blender.calls))
        began = time.monotonic()
        for button in ("b_retouch", "b_accept"):
            getattr(pane.card(key), button).click()
            assert _wait(pane.qapp, lambda: not pane.section.working and not pane.w.runner.busy)
            pane.qapp.processEvents()
            assert "L'assistente sta lavorando in Blender: riprova quando ha finito" in pane.messages[-1][1]
        assert time.monotonic() - began < 3 and work.is_alive()
    finally:
        pane.blender.hang = set()
        work.join(5)
    pane.settle()


def test_retouch_does_not_hold_the_window(pane, monkeypatch):
    from ppg_blender_em import recon_tools

    pane.opened()
    key = pane.propose("Muro")
    monkeypatch.setattr(recon_tools, "BRIEF", 0.3)
    monkeypatch.setattr(pane.w.runner, "run", lambda *a, **k: pytest.fail("with the window of the progress"))
    pane.blender.hang = {"object"}
    pane.card(key).b_retouch.click()
    pane.card(key).b_retouch.click()  # once is enough
    assert pane.section.working
    assert _wait(pane.qapp, lambda: not pane.section.working)
    pane.blender.hang = set()
    pane.settle()
    assert len(pane.messages) == 1 and "non risponde" in pane.messages[0][1]


# -- the proposals ---------------------------------------------------------------------------------

def test_a_proposal_says_everything_on_its_card(pane):
    pane.opened()
    plan = {"made": True, "greatest_m": 0.0512, "mean_m": 0.0134}
    pane.blender.add("Muro", "Età romana", ppg_regular=json.dumps(plan))  # as the build left it: the card says of a solid what Blender does
    pane.blender.shapes["Muro"] = box()
    key = pane.propose("Muro", name="Merlatura", measures={"height_m": 3, "box_footprint_m2": 2, "approximate": "Muro"},
                       method="Altezza per confronto con il muro est", regular=[plan])
    shown = said(pane.card(key))
    for text in ("Merlatura", "1.USVs1", "Completa: 1.USM2", "Altezza circa 3 m", "ingombro circa 2 m²", "volume non misurato",
                 "Altezza per confronto con il muro est", "Alza il muro", "Età romana",
                 "Pianta regolarizzata, scarto massimo 6 cm, medio 2 cm dai resti"):
        assert text in shown, text
    assert pane.card(key).c_area.currentText() == "1" and pane.card(key).c_area.count() == 1
    ledger = Ledger(pane.plugin.folders(pane.chunk))
    p = pane.proposal(key)
    p.warnings = ["Le epoche non hanno date"]
    ledger.save(p)
    pane.section.refresh()
    assert "Le epoche non hanno date" in said(pane.card(key))


def test_a_card_says_where_a_plan_is_not_regular(pane):
    """Left as it is, or made regular because it was asked: where a recess, or a projection, is or was. Without Blender, as the ledger has it."""
    place = {"side": "n", "along": 3.4, "end": "w", "ring": "", "part": ""}
    key = pane.propose("Muro", name="Muro", regular=[
        {"made": False, "greatest_m": 0.305, "place": place}, {"made": True, "greatest_m": 0.24, "mean_m": 0.02, "place": {**place, "side": "ne", "end": "", "ring": "e", "part": "s"}}])
    shown = said(pane.card(key))
    for text in ("Pianta lasciata com'è nei resti: una forma regolare la sposterebbe fino a 31 cm sul lato nord della faccia esterna, a 3,4 m dal capo ovest: forse una rientranza o una sporgenza",
                 "Pianta regolarizzata, scarto massimo 24 cm, medio 2 cm dai resti: può aver chiuso una rientranza o una sporgenza sulla curva del vano a est nel tratto a sud, a nord-est, "
                 "3,4 m da est in senso antiorario"):
        assert text in shown, text


def test_a_card_says_how_the_axis_stands(pane):
    """Upright on remains that lean, as they do, or as it was asked; a mark that cannot be read is no proposal of ours. Without Blender, as the ledger has it."""
    mark = {"degrees": 7.46, "towards": 88.0, "since": 2.0}
    key = pane.propose("Muro", name="Torre", axis=[{"follows": False, **mark}, {"follows": True, **mark}, {"follows": None, **mark, "towards": 182}, {"follows": False, **mark, "least": 4.1}])
    shown = said(pane.card(key))
    for text in ("Alzato diritto: i resti pendono di circa 7 gradi verso est", "Segue l'inclinazione dei resti, che pendono di circa 7 gradi verso est",
                 "Inclinato di circa 7 gradi verso sud", "azimut 88°", "i resti pendono fra 4 e 7 gradi verso est"):
        assert text in shown, text
    for wrong in ({**mark}, {"follows": 1, **mark}, {"follows": True, **mark, "degrees": "7"}, "x"):
        assert not recon_guard.an_axis(wrong)


def test_the_buttons_of_what_only_the_user_chooses(pane):
    """One for remains that lean by a number of degrees, one for a plan left as it is; none for a range, nor for what was done. Off without Blender."""
    mark = {"degrees": 7.46, "towards": 44.0, "since": 2.0}
    plan = {"made": False, "greatest_m": 0.33, "place": {"side": "ne", "end": "", "ring": "", "part": "", "along": 2.0}}
    call = json.dumps({"tool": "solid", "arguments": {"name": "Muro", "outline": "US12", "z": [0, 3]}})
    pane.blender.add("Muro", "Età romana", ppg_axis=json.dumps({"follows": False, **mark}), ppg_regular=json.dumps(plan), ppg_call=call)
    pane.blender.shapes["Muro"] = box()
    key = pane.propose("Muro", name="Torre", axis=[{"follows": False, **mark}], regular=[plan])
    card = pane.card(key)
    assert [b.text() for b in card.b_choices.values()] == ["Segui l'asse dei resti (7,5° verso NE)", "Regolarizza la pianta (sposta fino a 33 cm a NE)"]
    assert not any(b.isEnabled() for b in card.b_choices.values())
    pane.opened()
    assert all(b.isEnabled() for b in pane.card(key).b_choices.values())
    ranged, chosen, even = {"follows": False, **mark, "least": 4.1}, {"follows": True, **mark, "by": "user"}, {"made": True, "greatest_m": 0.33, "mean_m": 0.05, "by": "user"}
    pane.blender.add("Merlo", "Età romana", ppg_axis=json.dumps(ranged), ppg_regular=json.dumps(even), ppg_call=call)
    pane.blender.add("Merlo 2", "Età romana", ppg_axis=json.dumps(chosen))
    pane.blender.shapes["Merlo"] = pane.blender.shapes["Merlo 2"] = box()
    other = pane.propose("Merlo", "Merlo 2", name="Merlo", axis=[ranged, chosen], regular=[even])
    assert not pane.card(other).b_choices and said(pane.card(other)).count("(scelta dell'utente)") == 2


def test_no_button_for_a_solid_that_no_longer_bears_its_call(pane):
    """One made before the buttons, or changed since: the button could only answer that no solid can be made again. What is said of it stays."""
    pane.opened()
    mark = {"follows": False, "degrees": 7.46, "towards": 44.0, "since": 2.0}
    plan = {"made": False, "greatest_m": 0.33, "place": {"side": "ne", "end": "", "ring": "", "part": "", "along": 2.0}}
    pane.blender.add("Torre", "Età romana", ppg_axis=json.dumps(mark), ppg_regular=json.dumps(plan))
    pane.blender.shapes["Torre"] = box()
    key = pane.propose("Torre", name="Torre", axis=[mark], regular=[plan])
    card = pane.card(key)
    assert not card.b_choices and "Alzato diritto: i resti pendono di circa 7 gradi verso nord-est" in said(card) and "Pianta lasciata com'è nei resti" in said(card)
    pane.blender.objects["Torre"]["props"]["ppg_call"] = json.dumps({"tool": "solid", "arguments": {"name": "Torre", "outline": "US12", "z": [0, 3]}})
    pane.section.look()
    pane.settle()
    assert [*pane.card(key).b_choices] == ["lean", "regular"] and all(b.isEnabled() for b in pane.card(key).b_choices.values())


def test_a_card_says_of_its_solids_what_blender_does(pane):
    """Also when one of its objects never had a mark, as a roof beside a tower; and nothing, once a change took the marks away."""
    pane.opened()
    mark = {"follows": False, "degrees": 7.46, "towards": 44.0, "since": 2.0}
    chosen = {**mark, "follows": True, "by": "user"}
    plan = {"made": True, "greatest_m": 0.08, "mean_m": 0.02}
    pane.blender.add("Torre", "Età romana", ppg_axis=json.dumps(chosen), ppg_regular=json.dumps(plan))
    pane.blender.shapes["Torre"] = box()
    key = pane.propose("Torre", "Tetto", name="Torre", axis=[chosen], regular=[plan])
    assert "scelta dell'utente" in said(pane.card(key)) and "Pianta regolarizzata" in said(pane.card(key))
    pane.blender.objects["Torre"]["props"]["ppg_axis"] = json.dumps(mark)  # an undo in Blender
    pane.section.look()
    pane.settle()
    assert pane.proposal(key).axis == [mark] and "Alzato diritto" in said(pane.card(key)) and "scelta dell'utente" not in said(pane.card(key))
    del pane.blender.objects["Torre"]["props"]["ppg_regular"]  # moved by the assistant: the plan is no longer where the mark said
    pane.section.look()
    pane.settle()
    assert pane.proposal(key).regular == [] and "Pianta regolarizzata" not in said(pane.card(key)) and "Alzato diritto" in said(pane.card(key))
    del pane.blender.objects["Torre"]["props"]["ppg_axis"]
    pane.section.look()
    pane.settle()
    assert pane.proposal(key).axis == [] and "Alzato diritto" not in said(pane.card(key))


def test_the_button_makes_it_follow_the_remains(pane):
    """The solid is made again in its place, as the remains lean; the ledger keeps that the user chose it, and the card says so. One undo
    in Blender takes it back, and the card with it."""
    import numpy as np
    from test_recon_batter import OVAL, TAN, leaned
    from test_recon_lean import middle
    from test_recon_shapes import built

    from ppg_blender_em import recon_shapes, scene

    pane.opened()
    folders = pane.plugin.folders(pane.chunk)
    v, f = leaned(recon_shapes.prism(OVAL, 0.0, 2.0, (5, 0)), 7.5, 0.0)
    scene.write_proxy_glb(folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    pane.blender.objects["US12"]["props"]["ppg_file"] = (folders.proxies / "US12.glb").relative_to(folders.base).as_posix()
    pane.blender.shapes["US12"] = v, f, np.eye(4)
    session = pane.steps.link.session
    answer = session.run("build", {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [2.0, 5.0], "batter": 5}, "epoch": "Età romana"})
    assert any("pulsante «Segui l'asse dei resti»" in n for n in answer["notes"])
    marked = json.loads(pane.blender.objects["Rialzo"]["props"]["ppg_axis"])
    key = pane.propose("Rialzo", name="Torre", axis=[marked])
    pane.blender.sent.clear()
    pane.card(key).b_choices["lean"].click()
    pane.settle()
    points, _ = built(pane.blender)
    assert middle(points, 5)[0] - middle(points, 2)[0] == pytest.approx(3 * TAN(7.5), abs=0.04)
    chosen, = pane.proposal(key).axis
    assert chosen["follows"] is True and chosen["by"] == "user" and json.loads(Path(folders.base / "recon.json").read_text(encoding="utf-8"))["proposals"][-1]["axis"] == [chosen]
    card = pane.card(key)
    assert not card.b_choices and "Segue l'inclinazione dei resti, che pendono di circa 8 gradi verso est (azimut 90°) (scelta dell'utente)" in said(card)
    pane.blender.call("undo", {"steps": 1})
    pane.section.look()
    pane.settle()
    assert pane.proposal(key).axis == [marked] and "lean" in pane.card(key).b_choices and "scelta dell'utente" not in said(pane.card(key))


def test_a_solid_retouched_by_hand_is_not_made_again_by_the_button(pane):
    """The button would give it the shape of its call again, and the retouch would be lost without a word: it is off, and says why; pressed on
    a card that is not up to date, nothing is made. With the retouch undone in Blender it works again."""
    import numpy as np
    from test_recon_batter import OVAL, leaned

    from ppg_blender_em import recon_shapes, scene
    from ppg_blender_em.recon_guard import Refused

    pane.opened()
    folders = pane.plugin.folders(pane.chunk)
    v, f = leaned(recon_shapes.prism(OVAL, 0.0, 2.0, (5, 0)), 7.5, 0.0)
    scene.write_proxy_glb(folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    pane.blender.objects["US12"]["props"]["ppg_file"] = (folders.proxies / "US12.glb").relative_to(folders.base).as_posix()
    pane.blender.shapes["US12"] = v, f, np.eye(4)
    session = pane.steps.link.session
    session.run("build", {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [2.0, 5.0], "batter": 5}, "epoch": "Età romana"})
    built = session.state()["built"]
    assert built == {"Rialzo": [12, [2.0, 1.0, 3.0]]}  # as the fake lists it: its triangles and its size
    key = pane.propose("Rialzo", name="Torre", axis=[json.loads(pane.blender.objects["Rialzo"]["props"]["ppg_axis"])], built=built)
    assert pane.card(key).b_choices["lean"].isEnabled()
    for change in ({"tris": 40}, {"dims": [2, 1, 3.4]}):
        before = {k: pane.blender.objects["Rialzo"][k] for k in change}
        pane.blender.objects["Rialzo"].update(change)  # edited by hand in Blender: more faces, or taller
        pane.section.look()
        pane.settle()
        button = pane.card(key).b_choices["lean"]
        said_why = button.toolTip()  # true also when it was the assistant that removed it and made it again under its name
        assert not button.isEnabled() and "cambiato in Blender dopo che è stato fatto" in said_why and "«Rialzo»" in said_why and "a mano" not in said_why
        pane.blender.sent.clear()
        with pytest.raises(Refused, match="cambiato in Blender dopo che è stato fatto"):
            pane.steps.follow(key, "lean")
        assert not pane.blender.sent and pane.proposal(key).axis[0]["follows"] is False
        pane.blender.objects["Rialzo"].update(before)
        pane.section.look()
        pane.settle()
        assert pane.card(key).b_choices["lean"].isEnabled()
    pane.card(key).b_choices["lean"].click()
    pane.settle()
    assert pane.proposal(key).axis[0]["by"] == "user" and pane.proposal(key).built == {}  # no call on it any more: nothing to compare


@pytest.mark.parametrize("by", ["look", "deliver", "look then deliver"])
def test_an_accepted_card_says_of_its_solids_what_blender_does(pane, by):
    """Accepted with a lean the user chose, then the solid is no longer that one - made again by hand under its name, its mark gone: the card
    stops saying it when Blender is looked at, and *Aggiorna da Blender* takes it out of the ledger and of the document in the overlay."""
    import numpy as np
    from test_recon_batter import OVAL, leaned

    from ppg_blender_em import recon_shapes, scene

    pane.opened()
    folders = pane.plugin.folders(pane.chunk)
    v, f = leaned(recon_shapes.prism(OVAL, 0.0, 2.0, (5, 0)), 7.5, 0.0)
    scene.write_proxy_glb(folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    pane.blender.objects["US12"]["props"]["ppg_file"] = (folders.proxies / "US12.glb").relative_to(folders.base).as_posix()
    pane.blender.shapes["US12"] = v, f, np.eye(4)
    pane.steps.link.session.run("build", {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [2.0, 5.0], "batter": 5}, "epoch": "Età romana"})
    key = pane.propose("Rialzo", name="Torre", axis=[json.loads(pane.blender.objects["Rialzo"]["props"]["ppg_axis"])])
    pane.card(key).b_choices["lean"].click()
    pane.settle()
    pane.card(key).b_accept.click()
    pane.settle()

    def paper() -> dict:
        doc = json.loads((folders.base / pane.proposal(key).overlay).read_text(encoding="utf-8"))
        return next(n["data"]["parameters"] for g in doc["graphs"].values() for n in g["nodes"] if "parameters" in (n.get("data") or {}))

    assert pane.proposal(key).state == "accepted" and "(scelta dell'utente)" in said(pane.card(key)) and paper()["axis"][0]["by"] == "user"
    del pane.blender.objects["Rialzo"]["props"]["ppg_axis"]
    if by.startswith("look"):
        pane.section.look()
        pane.settle()
        assert pane.proposal(key).axis == []  # the ledger knows already when the geometry is sent
    if by.endswith("deliver"):
        pane.steps.deliver(key)
        assert "axis" not in paper() and paper()["objects"] == ["Rialzo"]
        pane.section.refresh()
    assert pane.proposal(key).axis == [] and "Segue l'inclinazione" not in said(pane.card(key)) and "scelta dell'utente" not in said(pane.card(key))


def test_numbers_are_written_as_in_the_language(pane, monkeypatch):
    from ppg_blender_em import texts

    pane.opened()
    key = pane.propose("Muro", measures={"height_m": 1.4, "box_footprint_m2": 12.35, "volume_m3": 6.5})
    assert "Altezza 1,4 m · ingombro 12,35 m² · volume 6,5 m³" in said(pane.card(key))
    monkeypatch.setattr(texts, "lang", lambda: "en")
    pane.section.refresh()
    assert "Height 1.4 m · footprint 12.35 m² · volume 6.5 m³" in said(pane.card(key))


def test_accept_from_the_pane_writes_the_overlay(pane):
    from pyarchinit_photogrammetry.archaeo.proxies import volume_totals

    pane.opened()
    key = pane.propose("Muro")
    before = pane.path.read_bytes()
    pane.card(key).b_accept.click()
    pane.settle()
    p = pane.proposal(key)
    assert p.state == "accepted" and not pane.problems and not pane.messages
    nodes = json.loads(pane.overlay().read_text(encoding="utf-8"))
    assert p.node_id in json.dumps(nodes) and pane.path.read_bytes() == before
    entry = pane.proxies()["USVs1"]
    assert entry["virtual"] is True and entry["node_id"] == p.node_id and entry["volume_m3"] == pytest.approx(6, abs=1e-3)
    assert volume_totals(pane.chunk.meta["proxies"])["virtual"] == 1
    assert pane.steps.link.session.matrix.unit(p.node_id)  # read again
    table = pane.plugin.pane.table
    rows = {table.item(r, 0).text(): table.item(r, 1).text() for r in range(table.rowCount())}
    assert rows["1.USVs1"] == "USVs (ipotesi)" and "4 unità" in pane.plugin.pane.l_matrix.text() and "1 ipotesi" in pane.plugin.pane.l_matrix.text()
    card = pane.card(key)
    assert card.b_withdraw and not card.b_accept and "nel chunk" in said(card).lower()


def test_accept_waits_for_what_is_missing(pane):
    pane.opened()
    key = pane.propose("Muro", epoch=None, completes=[{"id": k, "name": "{0}.{1}{2}".format(*v)} for k, v in pane.ids.items() if v[2] in "24"])
    card = pane.card(key)
    assert not card.b_accept.isEnabled() and "l'epoca" in said(card) and "l'area" in said(card)
    assert [card.c_area.itemText(i) for i in range(1, card.c_area.count())] == ["1", "2"]
    pick(card.c_area, "2")
    assert not pane.card(key).b_accept.isEnabled() and "l'area" not in said(pane.card(key))
    pick(pane.card(key).c_epoch, "Età romana")
    card = pane.card(key)
    assert card.b_accept.isEnabled() and (pane.proposal(key).area, pane.proposal(key).epoch["id"]) == ("2", "ep-roman")
    pick(card.c_type, "VSF")
    assert pane.proposal(key).node_type == "VSF" and "2.VSF1" in said(pane.card(key))
    assert pane.proposal(key).later is False
    pick(pane.card(key).c_epoch, "Tardoantico")
    pane.card(key).c_later.click()
    assert pane.proposal(key).later is True and pane.card(key).c_later.isChecked()


def test_a_choice_that_cannot_be_is_said_and_put_back(pane):
    pane.opened()
    key = pane.propose("Muro", unit="1")  # of an epoch before the one of the unit it completes
    pane.card(key).c_later.click()
    assert pane.messages[-1][0] == "warning" and "aggiunta posteriore" in pane.messages[-1][1]
    assert pane.proposal(key).later is False and not pane.card(key).c_later.isChecked()


def test_the_geometry_that_did_not_arrive_is_asked_again(pane):
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hidden = {"Muro"}
    pane.card(key).b_accept.click()
    pane.settle()
    assert pane.proposal(key).state == "accepted" and "nascosto" in pane.messages[-1][1] and "USVs1" not in pane.proxies()
    card = pane.card(key)
    assert "Riprova" in card.b_deliver.text() and "geometria" in said(card)
    pane.blender.hidden = set()
    card.b_deliver.click()
    pane.settle()
    assert "USVs1" in pane.proxies() and "Aggiorna" in pane.card(key).b_deliver.text()


def test_what_waits_is_taken_before_blender_is_asked(pane, monkeypatch):
    """The geometry came to the inbox and not into the chunk: Blender, closed by now, is not needed."""
    pane.opened()
    key = pane.propose("Muro")
    with monkeypatch.context() as m:
        m.setattr(pane.plugin, "take_from_blender", lambda **k: None)
        pane.card(key).b_accept.click()
        pane.settle()
        assert "geometria" in said(pane.card(key))
        exports = [c for c in pane.blender.calls if c[0] == "file"]
    pane.card(key).b_deliver.click()
    pane.settle()
    assert "USVs1" in pane.proxies() and [c for c in pane.blender.calls if c[0] == "file"] == exports and not pane.messages


def test_two_chunks_on_one_em_json(pane):
    """Accepted on one chunk, seen from the other: the proxy is there, is renewed there, and goes from there."""
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).b_accept.click()
    pane.settle()
    first, second = pane.chunk, pane.w.doc.add_chunk("Saggio B")
    pane.context.activate_chunk(second)
    pane.plugin._store(second, emjson=pane.path, root=None)
    pane.plugin.refresh_pane()
    card = pane.card(key)
    assert "geometria" not in said(card) and first.label in said(card) and "Aggiorna" in card.b_deliver.text()
    entry = pane.proxies()["USVs1"]
    file = first.data_dir / entry["file"]
    pane.blender.shapes["Muro"] = box((2, 1, 4))
    card.b_deliver.click()
    pane.settle()
    assert not (second.meta.get("proxies") or []) and pane.proxies()["USVs1"]["volume_m3"] == pytest.approx(8, abs=1e-3)
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert "USVs1" not in pane.proxies() and not file.exists() and key not in pane.section.cards


def test_a_choice_the_matrix_no_longer_allows_is_said_on_the_card(pane):
    pane.opened()
    key = pane.propose("Muro", epoch={"id": "ep-late", "name": "Tardoantico"}, later=True)
    assert pane.card(key).b_accept.isEnabled()
    doc = json.loads(pane.path.read_text(encoding="utf-8"))
    for g in doc["graphs"].values():
        g["nodes"] = [n for n in g["nodes"] if n["id"] != "ep-late"]
        g["edges"] = [e for e in g["edges"] if e["target"] != "ep-late"]
    time.sleep(0.01)
    pane.path.write_text(json.dumps(doc), encoding="utf-8")
    pane.section.tick()
    pane.settle()
    card = pane.card(key)
    assert not card.b_accept.isEnabled() and "Tardoantico" in said(card)
    pick(card.c_epoch, "Età romana")
    card = pane.card(key)
    assert card.b_accept.isEnabled() and "Tardoantico" not in said(card).replace(card.c_epoch.currentText(), "")


def test_what_the_accept_changes_for_the_others_is_said(pane, monkeypatch):
    """The warnings of the proposals still pending are worked out again after each step."""
    pane.opened()
    first = pane.propose("Muro")
    second = pane.propose("Merlo", name="Merlo", epoch={"id": "ep-late", "name": "Tardoantico"})
    again, called = recon.choose, []

    def choose(p, *args, **kwargs):
        called.append((p.id, kwargs))
        return again(p, *args, **kwargs)

    monkeypatch.setattr(recon, "choose", choose)
    pane.card(first).b_accept.click()
    pane.settle()
    assert called and {*map(str, called)} == {str((second, {}))}
    called.clear()
    pane.card(first).b_withdraw.click()
    pane.settle()
    assert (second, {}) in called


def test_replaced_and_discarded_ones_are_not_shown(pane):
    pane.opened()
    old = pane.propose("Muro")
    new = pane.propose("Muro", name="Muro nord, più alto")
    assert [*pane.section.cards] == [new] and old != new


def test_retouch_selects_and_frames(pane):
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    pane.card(key).b_retouch.click()
    pane.settle()
    assert pane.blender.framed == [["Muro", "Merlo"]] and not pane.messages
    pane.blender.hidden = {"Merlo"}
    pane.card(key).b_retouch.click()
    pane.settle()
    assert "Merlo" in pane.messages[-1][1] and "nascosto" in pane.messages[-1][1]


def test_discard_removes_the_objects_in_one_undo(pane):
    pane.opened()
    pane.propose("Torre", name="Torre", unit="3")
    key = pane.propose("Muro", "Merlo")
    at = pane.blender.at
    pane.answer = False
    pane.card(key).b_discard.click()
    pane.settle()
    assert pane.proposal(key).state == "proposed" and "Muro" in pane.blender.objects and "ritocca" in pane.asked[-1].lower()
    pane.answer = True
    pane.card(key).b_discard.click()
    pane.settle()
    assert pane.proposal(key).state == "discarded" and key not in pane.section.cards
    assert not {"Muro", "Merlo"} & {*pane.blender.objects} and "Torre" in pane.blender.objects and pane.blender.at == at + 1
    pane.blender.call("undo", {"steps": 1})
    assert {"Muro", "Merlo"} <= {*pane.blender.objects}


def test_discard_leaves_what_was_moved_out_of_the_reconstructions(pane):
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    pane.blender.user(lambda s: s["objects"]["Merlo"].update(collections=["Collection"]))
    pane.card(key).b_discard.click()
    pane.settle()
    assert "Muro" not in pane.blender.objects and "Merlo" in pane.blender.objects and "Merlo" in pane.messages[-1][1]


def test_a_removal_that_failed_is_tried_again(pane):
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    assert pane.section.left_box.isHidden()
    pane.blender.hang = {"batch"}
    pane.card(key).b_discard.click()
    assert _wait(pane.qapp, lambda: any(c[0] == "batch" and c[1].get("label") == "PPG discard" for c in pane.blender.calls))
    pane.w.runner.cancel()
    assert _wait(pane.qapp, lambda: not pane.w.runner.busy)
    pane.blender.hang = set()
    pane.settle()
    assert pane.proposal(key).state == "discarded" and "Muro" in pane.blender.objects
    assert not pane.section.left_box.isHidden() and "Merlo" in said(pane.section.left_box)
    pane.section.b_remove.click()
    pane.settle()
    assert not {"Muro", "Merlo"} & {*pane.blender.objects} and pane.section.left_box.isHidden()


def test_a_name_used_again_is_not_of_what_was_discarded(pane):
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hang = {"batch"}
    pane.card(key).b_discard.click()
    assert _wait(pane.qapp, lambda: any(c[0] == "batch" and c[1].get("label") == "PPG discard" for c in pane.blender.calls))
    pane.w.runner.cancel()
    assert _wait(pane.qapp, lambda: not pane.w.runner.busy)
    pane.blender.hang = set()
    pane.settle()
    pane.blender.user(lambda s: s["objects"].pop("Muro"))  # removed by hand
    pane.section.look()
    pane.settle()
    pane.blender.add("Muro", "Età romana")  # what the assistant builds next, not proposed yet
    pane.section.look()
    pane.settle()
    assert "Muro" in pane.steps.seen["there"] and pane.section.left_box.isHidden()


def test_discard_without_blender_says_that_the_objects_stay(pane):
    key = pane.propose("Muro")
    pane.card(key).b_discard.click()
    pane.settle()
    assert "restano" in pane.asked[-1] and pane.proposal(key).state == "discarded" and "Muro" in pane.blender.objects


def test_objects_gone_from_blender_are_said_on_the_row(pane):
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    pane.blender.user(lambda s: s["objects"].pop("Merlo"))
    pane.section.b_refresh.click()
    pane.settle()
    assert "Non più in Blender: Merlo" in said(pane.card(key)) and not pane.card(key).b_accept.isEnabled()


def test_a_hidden_original_is_said_on_the_card(pane):
    """The live link leaves the proxy out while it is there: hidden, the hypothesis would not be seen at all."""
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    pane.blender.hidden = {"Merlo"}
    pane.section.look()
    pane.settle()
    assert "Nascosto in Blender: Merlo" in said(pane.card(key)) and pane.card(key).b_accept.isEnabled()


def test_retouch_needs_something_to_retouch(pane):
    key = pane.propose("Muro")
    assert not pane.card(key).b_retouch.isEnabled()  # no Blender
    pane.opened()
    assert pane.card(key).b_retouch.isEnabled()
    pane.blender.user(lambda s: s["objects"].pop("Muro"))
    pane.section.look()
    pane.settle()
    assert not pane.card(key).b_retouch.isEnabled()


def test_the_assistant_is_not_suggested_where_it_cannot_build(pane, monkeypatch):
    assert "chiedi all'assistente" in said(pane.section)
    monkeypatch.setattr(server, "binary", lambda folder: None)
    pane.section.refresh()
    assert "chiedi all'assistente" not in said(pane.section) and "PyArchInit" not in said(pane.section)


@pytest.mark.parametrize("where", ["../../fuori.ply", "{outside}", "proxies/../../../fuori.ply"])
def test_withdraw_deletes_no_file_outside_the_chunk(pane, tmp_path_factory, where):
    """The entry of a proxy says its file, and a project may come from anyone: what is not inside the folder of the chunk is left alone."""
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).b_accept.click()
    pane.settle()
    entry = next(e for e in pane.chunk.meta["proxies"] if e["name"] == "USVs1")
    mine = pane.chunk.data_dir / entry["file"]
    outside = tmp_path_factory.mktemp("altrove") / "fuori.ply" if where == "{outside}" else (pane.chunk.data_dir / where).resolve()
    outside.write_text("non del chunk", encoding="utf-8")
    entry["file"] = str(outside) if where == "{outside}" else where
    pane.answer = True
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert "USVs1" not in pane.proxies() and key not in pane.section.cards
    assert outside.read_text(encoding="utf-8") == "non del chunk" and mine.exists()


def test_withdraw_takes_the_unit_and_its_proxy_away(pane):
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).b_accept.click()
    pane.settle()
    entry = pane.proxies()["USVs1"]
    file = pane.chunk.data_dir / entry["file"]
    assert file.exists()
    pane.answer = False
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert pane.proposal(key).state == "accepted"
    pane.answer = True
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert "USVs1" not in pane.proxies() and not file.exists() and len(pane.proxies()) == 3
    assert key not in pane.section.cards and entry["node_id"] not in pane.overlay().read_text(encoding="utf-8")
    assert pane.steps.link.session.matrix.unit(entry["node_id"]) is None


def test_a_renamed_original_is_found_by_its_mark(pane):
    """Blender marks the objects of an accepted hypothesis: renamed there, they are the same for the pane."""
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    pane.card(key).b_accept.click()
    pane.settle()

    def renamed(state):
        state["objects"]["Muro"]["props"] = {"ppg_proposal": key, "ppg_original": "Muro", "ppg_called": "Muro nord, rivisto"}
        state["objects"]["Muro nord, rivisto"] = state["objects"].pop("Muro")

    pane.blender.shapes["Muro nord, rivisto"] = box((2, 1, 5))
    pane.blender.user(renamed)
    pane.blender.hidden = {"Muro nord, rivisto"}
    pane.section.look()
    pane.settle()
    assert "«Muro» ora si chiama «Muro nord, rivisto»" in said(pane.card(key)) and "Merlo» ora" not in said(pane.card(key))
    assert "Non più in Blender" not in said(pane.card(key)) and "Nascosto in Blender: Muro nord, rivisto" in said(pane.card(key))
    pane.blender.hidden = set()
    pane.card(key).b_retouch.click()
    pane.settle()
    assert pane.blender.selected == ["Muro nord, rivisto", "Merlo"] and not pane.messages
    before = pane.proxies()["USVs1"]["volume_m3"]
    pane.card(key).b_deliver.click()
    pane.settle()
    assert not pane.messages and pane.proxies()["USVs1"]["volume_m3"] > before


def _marked(pane, key, name, original, called=None, where="Età romana", size=(2, 1, 12.5)):
    """An object of Blender with the marks of the proposal ``key``, ``called`` as when they were last written."""
    pane.blender.shapes[name] = box(size)
    pane.blender.add(name, where, ppg_proposal=key, ppg_original=original, ppg_called=called or name)


def _accepted(pane, *names):
    pane.opened()
    key = pane.propose(*names)
    pane.card(key).b_accept.click()
    pane.settle()
    for n in names:
        pane.blender.objects[n]["props"] = {"ppg_proposal": key, "ppg_original": n, "ppg_called": n}
    return key


def _look(pane):
    pane.section.look()
    pane.settle()


def test_a_copy_never_takes_the_place_of_the_original(pane):
    key = _accepted(pane, "Muro")
    _marked(pane, key, "Muro.001", "Muro", called="Muro")  # a variant, of 25 m³
    _look(pane)
    assert "Muro.001" not in said(pane.card(key))
    pane.card(key).b_deliver.click()
    pane.settle()
    assert pane.proxies()["USVs1"]["volume_m3"] == pytest.approx(6, abs=0.01) and not pane.messages
    pane.blender.user(lambda s: s["objects"].pop("Muro"))
    _look(pane)
    card, text = pane.card(key), said(pane.card(key))
    assert "Muro.001" in text and "copia" in text and not card.b_retouch.isEnabled()
    assert not card.b_deliver.isEnabled() and "quale" in card.b_deliver.toolTip()
    assert "chiamalo «Muro»" in text and "Rileggi Blender" in text  # the card does not see the new name by itself
    assert "Muro.001" in pane.steps.renew(key) and pane.proxies()["USVs1"]["volume_m3"] == pytest.approx(6, abs=0.01)
    _marked(pane, key, "Muro.002", "Muro", called="Muro")
    with pytest.raises(Refused, match=r"Muro\.001.*Muro\.002"):
        pane.steps.retouch(key)
    assert not pane.blender.selected
    # the user says which one it is
    pane.blender.user(lambda s: s["objects"].update({"Muro": s["objects"].pop("Muro.001")}))
    pane.blender.shapes["Muro"] = box((2, 1, 12.5))
    pane.section.b_refresh.click()
    pane.settle()
    assert "Muro.00" not in said(pane.card(key)) and pane.card(key).b_deliver.isEnabled()
    pane.card(key).b_deliver.click()
    pane.settle()
    assert pane.proxies()["USVs1"]["volume_m3"] == pytest.approx(25, abs=0.01)


def test_two_that_may_be_the_original_are_refused(pane):
    """The original renamed, and a copy with its old name."""
    key = _accepted(pane, "Muro")
    _marked(pane, key, "Muro vecchio", "Muro")
    _look(pane)
    assert "Muro vecchio" in said(pane.card(key)) and "PPG Ricostruzioni" in said(pane.card(key))
    assert "Rileggi Blender" in said(pane.card(key)) and not pane.card(key).b_deliver.isEnabled()
    assert (why := pane.steps.renew(key)) and "«Muro»" in why and "Muro vecchio" in why
    assert pane.proxies()["USVs1"]["volume_m3"] == pytest.approx(6, abs=0.01)


def test_a_copy_out_of_the_reconstructions_does_not_count(pane):
    """For what is shown and for what is exported."""
    key = _accepted(pane, "Muro")
    pane.blender.user(lambda s: s["objects"].pop("Muro"))
    _marked(pane, key, "Muro vecchio", "Muro", size=(2, 1, 4))
    _marked(pane, key, "Muro", "Muro", where="Collection")
    _look(pane)
    assert "«Muro» ora si chiama «Muro vecchio»" in said(pane.card(key)) and "⚠" not in said(pane.card(key))
    pane.card(key).b_deliver.click()
    pane.settle()
    assert not pane.messages and pane.proxies()["USVs1"]["volume_m3"] == pytest.approx(8, abs=0.01)


def test_the_object_of_another_proposal_is_never_taken(pane):
    key = _accepted(pane, "Muro")
    _marked(pane, key, "Muro.001", "Muro", called="Muro")
    variant = pane.propose("Muro.001", name="Variante")
    pane.blender.user(lambda s: s["objects"].pop("Muro"))
    _look(pane)
    assert "Non più in Blender: Muro" in said(pane.card(key)) and "Muro.001" not in said(pane.card(key))
    assert "⚠" not in said(pane.card(variant)) and pane.card(variant).b_accept.isEnabled()
    pane.card(key).b_deliver.click()
    pane.settle()
    assert "Muro" in pane.messages[-1][1] and "Muro.001" not in pane.messages[-1][1]
    # nor taken out of Blender with a discarded one that had an object of this name
    pane.blender.user(lambda s: s["objects"].pop("Muro.001"))
    _marked(pane, key, "Muro.001", "Muro")  # the original, with a new name
    pane.card(variant).b_discard.click()
    pane.settle()
    assert "Muro.001" in pane.blender.objects and not pane.steps.left()


def test_the_copy_that_took_the_place_of_the_original_is_said(pane):
    pane.opened()
    key = pane.propose("Muro", "Merlo")
    pane.card(key).b_accept.click()
    pane.settle()
    node = pane.proposal(key).node_id
    pane.blender.user(lambda s: s["objects"].pop("Merlo"))
    pane.blender.add("1.USVs1", "PPG Proxy", ppg_kind="proxy", ppg_node_id=node, ppg_file="proxy/1.USVs1.glb")
    pane.section.look()
    pane.settle()
    text = said(pane.card(key))
    assert "Non più in Blender: Merlo" in text and "Muro" in text and "copia del programma" in text and "intera" in text
    pane.blender.user(lambda s: s["objects"].pop("Muro"))
    pane.section.look()
    pane.settle()
    text = said(pane.card(key))
    assert "al posto degli originali" in text.lower() and "copia del programma" in text and "intera" not in text
    assert "due volte" in text and "Ctrl+Z" in text  # the copy came with a step of undo of its own
    assert not pane.card(key).b_retouch.isEnabled()


def test_while_blender_is_waited_for_the_buttons_are_off(pane):
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hang = {"object"}
    pane.card(key).b_retouch.click()
    card = pane.card(key)
    assert "Aspetto Blender" in pane.section.l_state.text()
    assert not any(b.isEnabled() for b in (card.b_retouch, card.b_accept, card.b_discard, card.c_form, card.c_type, pane.section.b_refresh))
    pane.section.refresh()  # the timer, meanwhile
    assert not pane.card(key).b_accept.isEnabled() and pane.card(key).b_accept.objectName() != "primary"  # the theme would show it as on
    pane.blender.hang = set()
    pane.settle()
    card = pane.card(key)
    assert card.b_accept.objectName() == "primary"
    assert card.b_retouch.isEnabled() and card.b_accept.isEnabled() and pane.section.b_refresh.isEnabled()
    assert "collegato" in pane.section.l_state.text()


def _elsewhere(tmp_path, pane):
    """Another chunk, of another EM project, is opened."""
    other = tmp_path / "Altro" / "EM" / "Altro.em.json"
    emjson(other, units=UNITS)
    chunk = pane.w.doc.add_chunk("Altrove")
    pane.plugin._store(chunk, emjson=other, root=None)
    pane.context.activate_chunk(chunk)
    pane.plugin.refresh_pane()
    return chunk


def test_the_project_is_the_one_of_when_the_button_was_pressed(tmp_path, pane):
    """The chunk changes while Blender writes: the proxy goes where it was accepted, and the other project hears nothing."""
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hang = {"file"}
    pane.card(key).b_accept.click()
    assert _wait(pane.qapp, lambda: any(c[0] == "file" for c in pane.blender.calls))
    other = _elsewhere(tmp_path, pane)
    pane.blender.hang = set()
    pane.settle()
    assert "USVs1" in pane.proxies() and not other.meta.get("proxies") and not pane.messages
    pane.context.activate_chunk(pane.chunk)
    pane.plugin.refresh_pane()
    assert "Aggiorna" in pane.card(key).b_deliver.text()


@pytest.mark.parametrize("button", ["b_accept", "b_retouch"])
def test_no_message_over_another_project(tmp_path, pane, button):
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hidden = {"Muro"}  # it fails, whatever is asked
    tool = {"b_accept": "file", "b_retouch": "object"}[button]
    pane.blender.hang = {tool}
    getattr(pane.card(key), button).click()
    assert _wait(pane.qapp, lambda: any(c[0] == tool for c in pane.blender.calls))
    _elsewhere(tmp_path, pane)
    pane.blender.hang = set()
    pane.settle()
    assert not pane.messages


def test_a_form_for_another_project_waits_for_it(tmp_path, pane, database):
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).c_form.click()
    pane.blender.hang = {"file"}
    pane.card(key).b_accept.click()
    assert _wait(pane.qapp, lambda: any(c[0] == "file" for c in pane.blender.calls))
    _elsewhere(tmp_path, pane)
    pane.blender.hang = set()
    pane.settle()
    assert pane.steps._due() == [key] and database.us_record("Scavo", "1", "1", "USVs") is None and not pane.messages
    pane.context.activate_chunk(pane.chunk)
    pane.plugin.refresh_pane()
    assert pane.card(key).row.due == ["form"]


def test_a_written_form_is_on_the_card_and_said_at_the_withdrawal(pane, database):
    from datetime import date

    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).c_form.click()
    pane.card(key).b_accept.click()
    pane.settle()
    card = pane.card(key)
    assert f"Scheda 1.USVs1 in PyArchInit: scritta il {date.today():%d/%m/%Y}" in said(card)
    assert card.c_form.isEnabled() and not card.c_form.isChecked() and "di nuovo" in card.c_form.text()
    form = pane.proposal(key).form
    assert (form["site"], form["name"], form["database"]) == ("Scavo", "1.USVs1", "demo.sqlite") and str(database.db.sqlite_path) not in json.dumps(form)
    card.b_withdraw.click()
    pane.settle()
    assert "1.USVs1" in pane.asked[-1] and "resta in PyArchInit" in pane.asked[-1]
    assert "La scheda 1.USVs1 resta in PyArchInit" in pane.messages[-1][1] and database.us_record("Scavo", "1", "1", "USVs")


def test_a_form_found_there_is_on_the_card_only_if_it_is_its_own(pane, database):
    pane.opened()
    first, second = pane.propose("Muro"), pane.propose("Merlo", name="Merlo")
    for key in (first, second):
        pane.card(key).b_accept.click()
        pane.settle()
    database.create_us("Scavo", "1", "1", "USVs", node_uuid=pane.proposal(first).node_id)
    database.create_us("Scavo", "1", "2", "USVs", d_interpretativa="Dell'utente")
    for key in (first, second):
        pane.card(key).c_form.click()
        pane.card(key).b_deliver.click()
        pane.settle()
    assert "Scheda 1.USVs1 in PyArchInit" in said(pane.card(first))
    assert "Scheda 1.USVs2" not in said(pane.card(second)) and not pane.proposal(second).form
    pane.card(second).b_withdraw.click()
    pane.settle()
    assert "PyArchInit" not in pane.asked[-1]


def _written(pane):
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).c_form.click()
    pane.card(key).b_accept.click()
    pane.settle()
    return key


def _delete_form(database):
    from sqlalchemy import text

    with database.db.begin() as con:
        con.execute(text("DELETE FROM us_table WHERE unita_tipo = 'USVs'"))


def test_a_form_deleted_there_can_be_written_again(pane, database):
    key = _written(pane)
    _delete_form(database)
    pane.section.check_forms()
    pane.settle()
    card = pane.card(key)
    assert "non c'è più" in said(card) and "era stata scritta il" in said(card)
    pane.answer = False
    card.b_withdraw.click()
    assert "PyArchInit" not in pane.asked[-1]  # nothing stays there
    card.c_form.click()
    pane.card(key).b_deliver.click()
    pane.settle()
    assert database.us_record("Scavo", "1", "1", "USVs") and "era stata" not in said(pane.card(key)) and "scritta il" in said(pane.card(key))


def test_a_form_written_in_another_database(tmp_path, pane, database):
    from test_recon_back import UNITS as FORMS
    from test_recon_back import Excavation

    key = _written(pane)
    (tmp_path / "db2").mkdir()
    other = Excavation(tmp_path / "db2", FORMS).pa
    pane.w.pa = other
    pane.section.tick()
    pane.settle()
    card = pane.card(key)
    assert "in un altro database" in said(card) and "demo.sqlite" in said(card) and card.c_form.isEnabled()
    pane.answer = False
    card.b_withdraw.click()
    assert "era stata scritta il" in pane.asked[-1] and "demo.sqlite" in pane.asked[-1]
    pane.answer = True
    card.c_form.click()
    pane.card(key).b_deliver.click()
    pane.settle()
    assert other.us_record("Scavo", "1", "1", "USVs") and database.us_record("Scavo", "1", "1", "USVs")
    assert "in un altro database" not in said(pane.card(key))
    pane.w.pa = None  # none to look into
    pane.section.tick()
    pane.settle()
    assert "scritta il" in said(pane.card(key)) and not pane.card(key).c_form.isEnabled()
    assert "demo.sqlite" in said(pane.card(key))  # none is connected: which one it was is on the card
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert "era stata scritta il" in pane.asked[-1] and "era stata scritta" in pane.messages[-1][1]


def test_two_databases_of_one_name_are_told_apart(tmp_path, pane, database):
    """As those of every installation of PyArchInit: the same file in the same folder."""
    from test_recon_back import UNITS as FORMS
    from test_recon_back import Excavation

    key = _written(pane)
    (tmp_path / "db2").mkdir()
    pane.w.pa = Excavation(tmp_path / "db2", FORMS).pa
    pane.section.tick()
    pane.settle()
    assert "demo.sqlite in pa/pyarchinit_DB_folder" in said(pane.card(key)) and str(tmp_path) not in said(pane.card(key))


def test_a_late_look_does_not_hide_a_form_written_meanwhile(tmp_path, pane, database, monkeypatch):
    """The database answers that the form is gone, and before that is recorded the form is written again."""
    from test_recon_back import UNITS as FORMS
    from test_recon_back import Excavation

    from ppg_blender_em import recon_steps

    key, there = _written(pane), recon_steps.form_there

    def late(*a):
        found = there(*a)
        monkeypatch.setattr(recon_steps, "form_there", there)
        pane.steps.form(key, pane.steps.bridge(), "Scavo")
        return found

    _delete_form(database)
    monkeypatch.setattr(recon_steps, "form_there", late)
    pane.steps.check_forms()
    assert database.us_record("Scavo", "1", "1", "USVs") and pane.steps.rows()[0].written == "there"

    # and what was found in the database of before says nothing of the one it was written in meanwhile
    (tmp_path / "db2").mkdir()
    other = Excavation(tmp_path / "db2", FORMS).pa

    def changed(*a):
        pane.w.pa = other
        return late(*a)

    monkeypatch.setattr(recon_steps, "form_there", changed)
    pane.steps.check_forms()
    assert other.us_record("Scavo", "1", "1", "USVs") and pane.steps.rows()[0].written == "there"


def test_the_form_can_be_written_while_the_original_is_not_known(pane, database):
    key = _accepted(pane, "Muro")
    _marked(pane, key, "Muro vecchio", "Muro")
    _look(pane)
    assert not pane.card(key).b_deliver.isEnabled()
    pane.card(key).c_form.click()
    assert pane.card(key).b_deliver.isEnabled()
    pane.card(key).b_deliver.click()
    pane.settle()
    assert database.us_record("Scavo", "1", "1", "USVs") and not pane.card(key).b_deliver.isEnabled() and not pane.messages[-1][0] == "warning"


def test_the_database_is_looked_at_out_of_the_interface(pane, database, monkeypatch):
    import threading

    from ppg_blender_em import recon_steps

    key, threads = _written(pane), []
    monkeypatch.setattr(recon_steps, "form_there", lambda *a: threads.append(threading.current_thread()) or None)
    pane.section.check_forms()
    pane.settle()
    assert threads and threading.main_thread() not in threads and "scritta il" in said(pane.card(key))
    monkeypatch.setattr(recon_steps, "form_there", lambda *a: 1 / 0)  # whatever goes wrong there, the card stays
    del pane.messages[:]
    pane.section.check_forms()
    pane.settle()
    assert "scritta il" in said(pane.card(key)) and not pane.messages


def test_every_tick_of_the_pane_has_its_box(pane):
    from PySide6.QtWidgets import QCheckBox

    from ppg_blender_em.checks import Check

    pane.propose("Muro")
    ticks = pane.plugin.pane.findChildren(QCheckBox)
    assert len(ticks) >= 5 and all(isinstance(c, Check) for c in ticks)


def test_withdraw_leaves_a_file_another_unit_uses(pane):
    key = _accepted(pane, "Muro")
    mine = pane.proxies()["USVs1"]
    pane.chunk.meta["proxies"].append({"name": "US9", "us": "9", "file": mine["file"]})
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert "USVs1" not in pane.proxies() and (pane.chunk.data_dir / mine["file"]).exists()


def test_withdraw_says_that_the_form_remains(pane, monkeypatch):
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).b_accept.click()
    pane.settle()
    monkeypatch.setattr(recon, "withdraw", lambda *a, **k: em.load(pane.path).units[0])
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert "PyArchInit" in pane.messages[-1][1] and "resta" in pane.messages[-1][1]


def test_what_waits_in_the_inbox_goes_with_the_withdrawn(pane, monkeypatch):
    pane.opened()
    key = pane.propose("Muro")
    monkeypatch.setattr(pane.plugin, "take_from_blender", lambda **k: None)
    pane.card(key).b_accept.click()
    pane.settle()
    folders = pane.plugin.folders(pane.chunk)
    assert inbox.pending(folders)
    pane.card(key).b_withdraw.click()
    pane.settle()
    assert not inbox.pending(folders)


def test_a_failure_of_one_step_does_not_hide_the_section(pane, monkeypatch):
    """The ledger cannot be read: said, and the rest of the pane works."""
    pane.opened()
    pane.propose("Muro")
    Ledger(pane.plugin.folders(pane.chunk)).path.unlink()
    Ledger(pane.plugin.folders(pane.chunk)).path.mkdir()
    pane.section.refresh()
    assert not pane.section.cards and "recon.json" in said(pane.section) and pane.plugin.pane.table.rowCount()


# -- PyArchInit ------------------------------------------------------------------------------------

def test_the_form_is_written_only_when_asked(tmp_path, pane, monkeypatch):
    from test_recon_back import UNITS as FORMS
    from test_recon_back import Excavation

    pane.opened()
    first, second = pane.propose("Muro"), pane.propose("Merlo", name="Merlo")
    assert not pane.card(first).c_form.isChecked() and not pane.card(first).c_form.isEnabled()
    assert "nessun database" in said(pane.card(first)).lower()
    (tmp_path / "db").mkdir()
    there = Excavation(tmp_path / "db", FORMS)
    pane.w.pa = there.pa
    pane.plugin.refresh_pane()
    assert pane.card(first).c_form.isEnabled() and not pane.card(first).c_form.isChecked()
    pane.card(first).b_accept.click()
    pane.settle()
    assert not pane.messages and there.pa.us_record("Scavo", "1", "1", "USVs") is None
    pane.card(second).c_form.click()
    assert not pane.card(first).c_form.isChecked()  # each its own
    from ppg_blender_em import recon_steps

    real = recon_steps.to_pyarchinit

    def locked(*a):
        raise recon.ReconError("il database è bloccato")

    monkeypatch.setattr(recon_steps, "to_pyarchinit", locked)
    pane.card(second).b_accept.click()
    pane.settle()
    assert "bloccato" in pane.messages[-1][1] and "USVs2" in pane.proxies()
    card = pane.card(second)
    assert "Riprova" in card.b_deliver.text() and "scheda" in said(card)
    monkeypatch.setattr(recon_steps, "to_pyarchinit", real)
    exports = [c for c in pane.blender.calls if c[0] == "file"]
    card.b_deliver.click()
    pane.settle()
    assert there.pa.us_record("Scavo", "1", "2", "USVs") and "Scheda 1.USVs2 creata" in pane.messages[-1][1]
    assert [c for c in pane.blender.calls if c[0] == "file"] == exports  # the geometry was there: only the form again
    assert "Aggiorna" in pane.card(second).b_deliver.text()


# -- the environment -------------------------------------------------------------------------------

@pytest.fixture
def database(tmp_path, pane):  # the forms of an excavation
    from test_recon_back import UNITS as FORMS
    from test_recon_back import Excavation

    (tmp_path / "db").mkdir()
    pane.w.pa = Excavation(tmp_path / "db", FORMS).pa
    pane.plugin.refresh_pane()
    return pane.w.pa


def test_the_form_does_not_wait_for_the_geometry(pane, database):
    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hidden = {"Muro"}
    pane.card(key).c_form.click()
    pane.card(key).b_accept.click()
    pane.settle()
    assert "USVs1" not in pane.proxies() and database.us_record("Scavo", "1", "1", "USVs")
    assert pane.steps._due() == [] and "geometria" in said(pane.card(key)) and "scheda" not in pane.card(key).b_deliver.toolTip()


def test_a_form_is_written_also_when_the_original_is_gone(pane, database, monkeypatch):
    from ppg_blender_em import recon_steps

    def locked(*a):
        raise recon.ReconError("il database è bloccato")

    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hidden = {"Muro"}
    pane.card(key).c_form.click()
    with monkeypatch.context() as m:
        m.setattr(recon_steps, "to_pyarchinit", locked)
        pane.card(key).b_accept.click()
        pane.settle()
    pane.blender.user(lambda s: s["objects"].pop("Muro"))
    pane.section.look()
    pane.settle()
    assert pane.steps._due() == [key] and pane.card(key).row.due == ["geometry", "form"]
    pane.card(key).b_deliver.click()
    pane.settle()
    assert database.us_record("Scavo", "1", "1", "USVs") and pane.card(key).row.due == ["geometry"]


def test_a_form_due_can_be_given_up(pane, database, monkeypatch):
    from ppg_blender_em import recon_steps

    def locked(*a):
        raise recon.ReconError("il database è bloccato")

    monkeypatch.setattr(recon_steps, "to_pyarchinit", locked)
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).c_form.click()
    pane.card(key).b_accept.click()
    pane.settle()
    card = pane.card(key)
    assert card.c_form.isChecked() and card.row.due == ["form"] and "scheda" in card.b_deliver.toolTip()
    pane.w.pa = None  # also without the database
    pane.plugin.refresh_pane()
    assert pane.card(key).c_form.isEnabled()
    pane.card(key).c_form.click()
    assert pane.card(key).row.due == [] and not pane.card(key).c_form.isChecked() and "Aggiorna" in pane.card(key).b_deliver.text()


def test_the_form_asked_for_is_remembered_with_the_accept(pane, database, monkeypatch):
    """Before Blender is asked: it may take the program down with it."""
    pane.opened()
    key = pane.propose("Muro")
    due = []
    monkeypatch.setattr(pane.steps, "deliver", lambda k, **more: due.append(pane.steps._due()))
    pane.card(key).c_form.click()
    pane.card(key).b_accept.click()
    pane.settle()
    assert due == [[key]]


def test_a_refused_accept_does_not_leave_a_form_to_write(pane, database, monkeypatch):
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).c_form.click()

    def refuse(*a, **k):
        raise recon.Refused("no")

    with monkeypatch.context() as m:
        m.setattr(recon, "accept", refuse)
        pane.card(key).b_accept.click()
        pane.settle()
    assert pane.messages and key not in pane.steps._due()


def test_the_overlay_has_no_name_of_the_project(pane):
    """The document of the program is what its privacy rules read the names from."""
    pane.w.doc.meta["sito"] = "Tell Segreto"
    pane.opened()
    key = pane.propose("Muro", method="Come a Tell Segreto")
    pane.card(key).b_accept.click()
    pane.settle()
    assert "Segreto" not in pane.overlay().read_text(encoding="utf-8") and "Tell Segreto" in pane.proposal(key).method


def test_a_chunk_called_like_the_proposal(pane, database):
    pane.chunk.label = "Muro"
    pane.opened()
    key = pane.propose("Muro", method="Come il Muro a est, nello scavo di Scavo")
    pane.card(key).c_form.click()
    pane.card(key).b_accept.click()
    pane.settle()
    form = database.us_record("Scavo", "1", "1", "USVs")
    assert form["d_interpretativa"] == "Muro nord" and "Come il Muro a est, nello scavo di Scavo" in form["interpretazione"]
    assert "chunk 1" not in pane.overlay().read_text(encoding="utf-8") and "chunk 1" not in str(form)


def test_the_environment_is_apart(pane):
    pane.opened()
    assert pane.section.context_box.isHidden()
    for n in ("Palma", "Falaj"):
        pane.blender.add(n, CONTEXT)
    pane.section.b_refresh.click()
    pane.settle()
    text = said(pane.section.context_box)
    assert not pane.section.context_box.isHidden() and "2 oggetti" in text and "illustrativ" in text and "Accetta" not in text
    at = pane.blender.at
    pane.section.b_context.click()
    pane.settle()
    assert pane.blender.state["flags"][CONTEXT] == ["hide_render", "hide_viewport"] and pane.blender.at == at + 1
    assert "Mostra" in pane.section.b_context.text()
    pane.section.b_context.click()
    pane.settle()
    assert not pane.blender.state["flags"][CONTEXT] and "Nascondi" in pane.section.b_context.text()
    at = pane.blender.at
    pane.answer = False
    pane.section.b_empty.click()
    pane.settle()
    assert "Palma" in pane.blender.objects
    pane.answer = True
    pane.section.b_empty.click()
    pane.settle()
    assert not {"Palma", "Falaj"} & {*pane.blender.objects} and pane.blender.at == at + 1 and pane.section.context_box.isHidden()


def test_the_originals_are_named_in_the_manifest(pane):
    """So that the live link keeps one copy in Blender."""
    from ppg_blender_em import scene as em_scene

    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).b_accept.click()
    pane.settle()
    pane.plugin._live_tick()
    assert _wait(pane.qapp, lambda: not pane.plugin._live_busy)
    folders = pane.plugin.folders(pane.chunk)
    record = next(r for r in em_scene.read_manifest(folders.base)["objects"] if r["name"] == "1.USVs1")
    assert record["virtual"] is True and record["objects"] == ["Muro"] and record["proposal"] == key
    assert not any("virtual" in r for r in em_scene.read_manifest(folders.base)["objects"] if r["name"] != "1.USVs1")


# -- without a window ------------------------------------------------------------------------------

def test_the_deletion_of_the_user_leaves_the_session_in_order(pane):
    """The objects taken away are not proposed again, and the undo of the model does not bring them back."""
    pane.opened()
    session = pane.steps.link.session
    assert "error" not in session.run("build", {"tool": "object", "arguments": {"action": "create", "kind": "cube", "name": "Torre"},
                                                "epoch": "Età romana"})
    assert session.turn_objects == ["Torre"]
    assert session.remove(["Torre", "Mai vista"]) == (["Torre"], []) and session.turn_objects == []
    answer = session.run("undo", {})
    assert "error" in answer and "Torre" not in pane.blender.objects


def test_the_model_is_told_how_to_change_and_propose():
    from ppg_blender_em.recon_tools import _offered

    text = {name: description for name, description, _ in _offered()}
    assert "keeps its name" in text["build"] and "one phase at a time" in text["recon_propose"] and CONTEXT in text["build"]
    assert not {"remove", "show", "export"} & {*text}


# -- the look for the web site -----------------------------------------------------------------------------------------------------

def _delivered(pane):
    """``Muro`` accepted from the pane, its geometry in the chunk."""
    pane.opened()
    key = pane.propose("Muro")
    pane.card(key).b_accept.click()
    pane.settle()
    assert "USVs1" in pane.proxies()
    return key


def test_the_card_has_aspetto_per_il_sito_with_realistico_on(pane, monkeypatch):
    from ppg_blender_em import recon_aspect

    key = _delivered(pane)
    button = pane.card(key).b_site
    assert button.text() == "Aspetto per il sito" and not button.isEnabled() and "Realistico" in button.toolTip()
    recon_aspect.set_aspect(pane.plugin.folders(pane.chunk), recon_aspect.REALISTIC)
    pane.section.refresh()
    button = pane.card(key).b_site
    assert button.isEnabled() and "texture e una pianta" in button.toolTip()
    asked = []
    monkeypatch.setattr(pane.steps, "bake_looks", lambda keys, check=None, now=None: asked.append(keys) or {"baked": ["1.USVs1"], "refused": {}})
    taken = []
    monkeypatch.setattr(pane.plugin, "take_from_blender", lambda **k: taken.append(k))
    button.click()
    pane.settle()
    assert asked == [[key]] and taken and taken[-1]["quiet"] is True and taken[-1]["project"] is not None


def test_aspetto_per_il_sito_waits_for_the_geometry(pane):
    from ppg_blender_em import recon_aspect

    pane.opened()
    key = pane.propose("Muro")
    pane.blender.hidden = {"Muro"}
    recon_aspect.set_aspect(pane.plugin.folders(pane.chunk), recon_aspect.REALISTIC)
    pane.card(key).b_accept.click()
    pane.settle()
    button = pane.card(key).b_site
    assert "geometry" in pane.card(key).row.due and not button.isEnabled() and "chunk" in button.toolTip()


def test_the_pane_wide_button_bakes_all_then_takes(pane, monkeypatch):
    from ppg_blender_em import recon_aspect

    key = _delivered(pane)
    section = pane.section
    assert section.b_looks.text() == "Aspetti per il sito" and not section.b_looks.isEnabled()
    recon_aspect.set_aspect(pane.plugin.folders(pane.chunk), recon_aspect.REALISTIC)
    section.refresh()
    assert section.b_looks.isEnabled()
    asked, taken = [], []
    monkeypatch.setattr(pane.steps, "bake_looks", lambda keys, check=None, now=None: asked.append(keys) or
                        {"baked": [], "refused": {"1.USVs1": "cambiato in Blender"}})
    monkeypatch.setattr(pane.plugin, "take_from_blender", lambda **k: taken.append(k))
    section.b_looks.click()
    pane.settle()
    assert asked == [None] and taken and taken[-1]["quiet"] is True
    assert pane.messages[-1][0] == "warning" and "1.USVs1" in pane.messages[-1][1] and "cambiato in Blender" in pane.messages[-1][1]
    assert key in section.cards


def test_a_bake_that_failed_when_sent_is_said(pane, monkeypatch):
    from ppg_blender_em import recon_aspect, recon_back, site_look

    monkeypatch.setattr(recon_back, "LOOK_FAILED", {})

    def refused(folders, proposal, *args, **kwargs):
        raise Refused("nessun materiale PPG aspetto")

    monkeypatch.setattr(site_look, "ask_bake", refused)
    pane.opened()
    key = pane.propose("Muro")
    recon_aspect.set_aspect(pane.plugin.folders(pane.chunk), recon_aspect.REALISTIC)
    pane.card(key).b_accept.click()
    pane.settle()
    assert "USVs1" in pane.proxies()  # the geometry came all the same
    assert any(kind == "warning" and "nessun materiale PPG aspetto" in text for kind, text in pane.messages)


def test_the_take_says_the_looks():
    from ppg_blender_em import BlenderEmPlugin

    assert "Aspetto per il sito: 1.USVs1" in BlenderEmPlugin._take_text({"looks": ["1.USVs1"]})


def test_a_look_alone_is_taken(pane):
    """Baked by *Aspetti per il sito*, no geometry with it: it is taken all the same, and said."""
    from looks import look_glb, png_rgba

    from ppg_blender_em import site_look

    key = _delivered(pane)
    folders = pane.plugin.folders(pane.chunk)
    glb, png = folders.base / "a.glb.part", folders.base / "a.png.part"
    glb.write_bytes(look_glb())
    png.write_bytes(png_rgba(256, 64))
    p = pane.proposal(key)
    site_look.write_inbox(folders, "1.USVs1", glb, png, {"proposal": key, "node_id": p.node_id, "name": p.unit, "origin": [1.0, 2.0, 3.0],
                                                         "plan_bounds": [0.0, 0.0, 2.0, 1.0], "epoch": "Età romana"})
    report = pane.plugin.take_from_blender(quiet=True)
    assert report["looks"] == ["USVs1"] and pane.proxies()["USVs1"]["look"]["epoch"] == "Età romana"
    pane.section.refresh()
    assert pane.card(key).row.baked and "aspetto per il sito" in said(pane.card(key))


def test_all_that_are_ready_are_accepted_together_and_baked_once(pane, monkeypatch):
    from ppg_blender_em import recon_aspect, site_look

    pane.opened()
    first = pane.propose("Muro")
    pane.section.refresh()
    assert pane.section.b_all.isHidden()  # one alone has its own button
    second, third = pane.propose("Scala"), pane.propose("Tetto", epoch=None)  # the epoch of the third is still to be chosen
    recon_aspect.set_aspect(pane.plugin.folders(pane.chunk), recon_aspect.REALISTIC)
    pane.section.refresh()
    assert not pane.section.b_all.isHidden() and "2" in pane.section.b_all.text()
    baked, alone = [], []
    monkeypatch.setattr(site_look, "ask_bake", lambda *a, **k: alone.append(a))
    monkeypatch.setattr(pane.steps, "bake_looks", lambda keys, check=None, now=None: baked.append((keys, {*pane.proxies()})) or {"baked": keys, "refused": {}})
    pane.answer = False
    pane.section.b_all.click()
    pane.settle()
    assert not pane.card(first).row.accepted
    pane.answer = True
    pane.section.b_all.click()
    pane.settle()
    assert pane.card(first).row.accepted and pane.card(second).row.accepted and not pane.card(third).row.accepted
    assert not alone and len(baked) == 1 and {*baked[0][0]} == {first, second}
    assert baked[0][1] >= {"USVs1", "USVs2"}  # their proxies are in the chunk by then
    assert pane.section.b_all.isHidden()


def test_one_that_cannot_be_accepted_does_not_stop_the_others(pane):
    pane.opened()
    pane.propose("Muro")
    pane.propose("Scala")
    pane.blender.hidden = {"Muro"}
    pane.section.refresh()
    pane.section.b_all.click()
    pane.settle()
    assert len(pane.proxies()) >= 1 and pane.messages[-1][0] == "warning" and "Non tutto" in pane.messages[-1][1]


def _many(pane, monkeypatch, second):
    """Three ready hypotheses accepted together, ``second`` done in place of the delivery of the second one; the looks that were asked for."""
    from ppg_blender_em import recon_aspect

    pane.opened()
    keys = [pane.propose(name) for name in ("Muro", "Scala", "Tetto")]
    recon_aspect.set_aspect(pane.plugin.folders(pane.chunk), recon_aspect.REALISTIC)
    pane.section.refresh()
    baked, deliver, calls = [], pane.steps.deliver, []
    monkeypatch.setattr(pane.steps, "bake_looks", lambda keys, check=None, now=None: baked.append(keys) or {"baked": keys, "refused": {}})

    def delivered(key, **more):
        calls.append(key)
        return second() if len(calls) == 2 else deliver(key, **more)

    monkeypatch.setattr(pane.steps, "deliver", delivered)
    pane.section.b_all.click()
    pane.settle()
    return keys, baked


def test_given_up_while_one_is_delivered_says_how_far_it_got_and_bakes_nothing(pane, monkeypatch):
    from pyarchinit_photogrammetry.core.progress import Cancelled

    def given_up():
        raise Cancelled("stop")

    keys, baked = _many(pane, monkeypatch, given_up)
    assert [pane.card(k).row.accepted for k in keys].count(True) == 2 and not baked
    kind, text = pane.messages[-1]
    assert kind == "warning" and "accettate 2 di 3" in text and "Riprova" in text


def test_an_error_on_one_does_not_stop_the_others_and_is_said_by_its_name(pane, monkeypatch):
    def full():
        raise OSError("no space left")

    keys, baked = _many(pane, monkeypatch, full)
    assert all(pane.card(k).row.accepted for k in keys) and len(pane.proxies()) >= 2
    assert any(kind == "warning" and "OSError" in text and "Non tutto" in text for kind, text in pane.messages)
    assert len(baked) == 1
