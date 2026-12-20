"""In the section *Ricostruzioni* of the pane: the switch *Ipotesi | Realistico*, the material of each hypothesis and of the environment,
the picture saved. Who answers for Blender is a thread that reads what is asked (:mod:`test_recon_picture`)."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
from fake_blender import box
from test_plugin import _wait, window  # noqa: F401 - the fixture
from test_recon_back import CONTEXT
from test_recon_pane import pane, pick, said  # noqa: F401 - the fixture
from test_recon_picture import answering, picture, seen

from ppg_blender_em import recon_aspect, recon_ask, recon_link, recon_look, recon_shapes, scene
from ppg_blender_em.recon import Ledger
from ppg_blender_em.recon_guard import Refused
from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

COARSE = "le fotografie hanno troppo poco dettaglio: 20 mm per pixel, ne servono al più 12"


@pytest.fixture
def dig(pane, monkeypatch):  # noqa: F811
    """The pane with USM 2, whose photographs are good, and US 3, whose are not; ``asks``: what Blender was asked."""
    notes = {"1.USM2": (True, "dettaglio basso: 7 mm per pixel; campione piccolo: la ripetizione può vedersi"), "1.US3": (False, COARSE)}
    monkeypatch.setattr(recon_look, "usable", lambda chunk, unit, check=None: notes.get(unit.name, (False, "il chunk non ha un modello")))
    pane.notes, pane.tiled, pane.asks, pane.reply = notes, [], [], {"on": True, "kept": []}
    pane.slow = None

    def tile(chunk, folders, unit, known, progress):
        pane.tiled.append(unit.name)
        if pane.slow is not None:
            pane.slow(progress)
        return {"kind": "masonry", "file": "looks/a.jpg", "height": "looks/a-h.png", "width_m": 6.0, "height_m": 4.0, "course_m": None, "joint_m": 0.0, "level_m": 0.0}

    monkeypatch.setattr(recon_aspect, "_tile", tile)
    folders = pane.folders = pane.plugin.folders(pane.chunk)
    monkeypatch.setattr(recon_ask, "SECONDS", 2.0)

    def answer(asked, path):
        pane.asks.append(asked["what"])
        return pane.reply if asked["what"] == "look" else picture(pane.shown)(asked, path)

    thread = answering(folders, answer, after=0, times=100)
    pane.looks = lambda: (scene.read_manifest(folders.base) or {}).get("looks") or {}
    pane.ids_of = {v[2]: k for k, v in pane.ids.items()}
    yield pane
    assert thread is not None


def realistic(dig):
    dig.section.b_realistic.click()
    dig.settle()
    assert _wait(dig.qapp, lambda: not dig.section.dressing)
    dig.qapp.processEvents()


def combo(dig, key):
    return dig.card(key).c_look


def entries(c) -> dict[str, bool]:
    return {c.itemText(i): c.model().item(i).isEnabled() for i in range(c.count())}


# -- the switch --------------------------------------------------------------------------------------------------------------------

def test_the_switch_is_there_with_a_reconstruction_and_works_with_blender(dig):
    section = dig.section
    assert section.aspect_box.isHidden()
    dig.propose("Muro")
    assert not section.aspect_box.isHidden() and not section.b_realistic.isEnabled() and not section.b_picture.isEnabled()
    assert section.b_hypothesis.isChecked() and "Blender" in section.l_aspect.text() and not section.l_aspect.isHidden()
    dig.opened()
    assert section.b_realistic.isEnabled() and section.b_picture.isEnabled() and section.l_aspect.isHidden()


def test_what_nobody_waits_for_goes_when_the_pane_opens(dig):
    """Answers left by a program that was closed, which may be of tens of megabytes; not the question of another window."""
    folder = dig.folders.base / recon_ask.FOLDER
    folder.mkdir(exist_ok=True)
    for name in ("old.npy", "old.out", "other.wait", "other.json"):
        (folder / name).write_bytes(b"x")
    section = type(dig.section)(dig.section.plugin, dig.section.steps, True)
    section.refresh()
    assert sorted(f.name for f in folder.iterdir() if f.name.split(".")[0] in ("old", "other")) == ["other.json", "other.wait"]
    (folder / "old.npy").write_bytes(b"x")  # looked at once for a project, not at each refresh
    section.refresh()
    assert (folder / "old.npy").exists()
    for f in folder.iterdir():
        f.unlink()
    section.close_section()


def test_what_happens_round_the_hypotheses_is_said(dig, monkeypatch):
    dig.opened()
    dig.propose("Muro")
    realistic(dig)
    text = dig.section.l_around
    assert not text.isHidden() and all(w in text.text() for w in ("scavate", "nascost", "lampada iniziale", "PPG Cielo", "Ipotesi"))


def test_the_whole_scene_changes_and_goes_back(dig):
    dig.opened()
    a, b = dig.propose("Muro"), dig.propose("Tetto", name="Tetto", unit="1")
    realistic(dig)
    looks = dig.looks()
    assert looks["on"] == "realistic" and {r["proposal"]: r["look"] for r in looks["proposals"]} == {a: "unit:" + dig.ids_of["2"], b: "plaster"}
    assert dig.asks == ["look"] and dig.tiled == ["1.USM2"] and dig.section.b_realistic.isChecked() and not dig.messages
    dig.section.b_hypothesis.click()
    dig.settle()
    assert dig.looks() == {} and dig.section.b_hypothesis.isChecked() and dig.asks == ["look"] * 2
    assert dig.card(a).c_look is None


def test_what_it_does_round_the_reconstructions_is_said(dig):
    dig.opened()
    dig.propose("Muro")
    assert dig.section.l_around.isHidden()
    realistic(dig)
    assert not dig.section.l_around.isHidden() and "proxy" in dig.section.l_around.text() and "luce del giorno" in dig.section.l_around.text()
    dig.section.b_hypothesis.click()
    dig.settle()
    assert dig.section.l_around.isHidden()


def test_pressed_again_it_changes_nothing(dig):
    dig.opened()
    dig.propose("Muro")
    dig.section.b_hypothesis.click()
    dig.settle()
    assert dig.section.b_hypothesis.isChecked() and not dig.asks


def test_cancelled_it_stays_as_it_was(dig):
    dig.opened()
    dig.propose("Muro")

    def slow(progress):
        dig.w.runner.cancel()
        for _ in range(200):
            progress.check()
            time.sleep(0.01)

    dig.slow = slow
    dig.section.b_realistic.click()
    dig.settle()
    assert recon_aspect.aspect(dig.folders) == "hypothesis" and dig.section.b_hypothesis.isChecked() and dig.looks() == {} and not dig.asks


def test_a_blender_that_does_not_answer_is_said_and_the_look_stays_chosen(dig):
    dig.opened()
    dig.propose("Muro")
    dig.reply = {"error": "off"}
    dig.section.b_realistic.click()
    dig.settle()
    assert "Dal vivo" in dig.messages[-1][1] and dig.looks()["on"] == "realistic" and dig.section.b_realistic.isChecked()


def test_a_new_hypothesis_takes_its_look_by_itself(dig):
    dig.opened()
    dig.propose("Muro")
    realistic(dig)
    key = dig.propose("Tetto", name="Tetto", unit="1")
    assert _wait(dig.qapp, lambda: key in {r["proposal"] for r in dig.looks()["proposals"]})
    assert _wait(dig.qapp, lambda: dig.card(key).c_look is not None and dig.card(key).c_look.currentText() == "Intonaco")
    assert dig.asks == ["look"]  # nobody waits for it


@pytest.mark.parametrize("error, why", [(ValueError("x"), "le fotografie non si sono potute guardare (ValueError)"), (Refused("Il modello non si legge"), "Il modello non si legge")])
def test_photographs_that_cannot_be_looked_at_leave_the_palette(dig, monkeypatch, error, why):
    """The card does not wait for ever on "Guardo le fotografie...": it has the palette, and says why it has nothing else."""
    dig.opened()
    dig.propose("Muro")
    realistic(dig)

    def broken(*args, **kwargs):
        raise error

    monkeypatch.setattr(recon_aspect, "update", broken)
    key = dig.propose("Tetto", name="Tetto", unit="1")
    assert _wait(dig.qapp, lambda: not dig.section.dressing and dig.card(key).c_look is not None and dig.card(key).c_look.isEnabled())
    assert entries(dig.card(key).c_look) == {"Intonaco": True, "Terra cruda": True, "Legno": True, "Foglie di palma": True, "Terreno": True, "Acqua": True}
    assert f"Resta un'ipotesi a tinta unita: {why}" in said(dig.card(key))


# -- the material ------------------------------------------------------------------------------------------------------------------

def test_the_materials_on_a_card(dig):
    dig.opened()
    ref = lambda us, name: {"id": dig.ids_of[us], "name": name}  # noqa: E731
    key = dig.propose("Muro", completes=[ref("3", "1.US3"), ref("2", "1.USM2")])
    assert combo(dig, key) is None  # only when Realistico is on
    realistic(dig)
    c = combo(dig, key)
    assert entries(c) == {"Come 1.US3 (non usabile)": False, "Come 1.USM2": True, "Intonaco": True, "Terra cruda": True, "Legno": True,
                          "Foglie di palma": True, "Terreno": True, "Acqua": True}
    assert c.currentText() == "Come 1.USM2"
    text = said(dig.card(key))
    assert "Dettaglio basso: 7 mm per pixel" in text and "la ripetizione può vedersi" in text and f"1.US3 non usabile: {COARSE}" in text
    pick(c, "Terra cruda")
    dig.settle()
    assert dig.proposal(key).look == "earth" and dig.looks()["proposals"][0]["look"] == "earth" and dig.asks == ["look", "look"]
    assert combo(dig, key).currentText() == "Terra cruda" and "ettaglio basso" not in said(dig.card(key))


@pytest.mark.parametrize("name", ["light", "dark"])
def test_a_unit_that_cannot_be_used_is_seen_to_be_off(dig, name):
    """The theme gives an entry that is off the colour of the others."""
    from pyarchinit_photogrammetry.gui import theme

    theme.apply(dig.qapp, name)
    dig.opened()
    key = dig.propose("Muro", completes=[{"id": dig.ids_of[us], "name": n} for us, n in (("3", "1.US3"), ("2", "1.USM2"))])
    realistic(dig)
    c = combo(dig, key)
    c.showPopup()
    dig.qapp.processEvents()
    view = c.view()
    image = view.viewport().grab().toImage()

    def contrast(row):
        r = view.visualRect(c.model().index(row, 0))
        light = [image.pixelColor(x, y).lightness() for x in range(r.left() + 2, r.left() + 60) for y in range(r.top() + 2, r.bottom() - 1)]
        return max(light) - min(light)

    off, chosen, on = contrast(0), contrast(1), contrast(3)
    c.hidePopup()
    assert 40 < off < 0.8 * on and chosen > 100


def test_the_choice_is_kept_when_accepted_and_withdrawn(dig):
    dig.opened()
    key = dig.propose("Muro")
    realistic(dig)
    pick(combo(dig, key), "Legno")
    dig.settle()
    dig.card(key).b_accept.click()
    dig.settle()
    dig.section.tick()
    assert _wait(dig.qapp, lambda: dig.card(key).row.accepted and dig.card(key).c_look is not None)
    assert combo(dig, key).currentText() == "Legno"
    assert _wait(dig.qapp, lambda: dig.looks()["proposals"][0]["node_id"] == dig.proposal(key).node_id)
    pick(combo(dig, key), "Acqua")  # an accepted one too
    dig.settle()
    assert dig.looks()["proposals"][0]["look"] == "water"
    dig.card(key).b_withdraw.click()
    dig.settle()
    assert dig.proposal(key).look == "water"


def test_a_choice_given_up_is_not_kept(dig):
    dig.opened()
    key = dig.propose("Muro")
    realistic(dig)
    pick(combo(dig, key), "Legno")
    dig.settle()
    dig.slow = lambda progress: (dig.w.runner.cancel(), progress.check())
    pick(combo(dig, key), "Come 1.USM2")
    dig.settle()
    assert dig.proposal(key).look == "wood" and dig.looks()["proposals"][0]["look"] == "wood" and combo(dig, key).currentText() == "Legno"


def test_why_one_stays_a_hypothesis_is_on_its_card(dig):
    dig.opened()
    key = dig.propose("Muro")

    def broken(progress):
        raise ValueError("il disco è pieno")

    dig.slow = broken
    realistic(dig)
    assert "Resta un'ipotesi a tinta unita: il disco è pieno" in said(dig.card(key))


def test_without_blender_the_material_is_shown_and_not_changed(dig):
    dig.opened()
    key = dig.propose("Muro")
    realistic(dig)
    dig.launched[0].over = 0
    dig.section.tick()
    dig.settle()
    assert dig.steps.link.state != recon_link.READY and combo(dig, key).currentText() == "Come 1.USM2" and not combo(dig, key).isEnabled()


# -- the environment ---------------------------------------------------------------------------------------------------------------

def test_the_environment_has_its_materials_in_both_looks(dig):
    dig.opened()
    for name in ("Palma 1", "Palma 2", "Palma.003", "Falaj"):
        dig.blender.add(name, CONTEXT)
        dig.blender.shapes[name] = box()
    dig.section.look()
    dig.settle()
    rows = dig.section.context_rows
    assert {r.label.text(): r.combo.currentText() for r in rows} == {"Falaj": "Nessuno", "Palma (3)": "Nessuno"}
    assert not dig.section.aspect_box.isHidden()  # a picture of it can be saved too
    pick(next(r for r in rows if "Palma" in r.label.text()).combo, "Foglie di palma")
    dig.settle()
    assert dig.looks()["context"] == {"Palma 1": "palm", "Palma 2": "palm", "Palma.003": "palm"} and dig.looks()["on"] == "hypothesis"
    assert dig.looks()["materials"]["palm"]["kind"] == "palm"
    rows = {r.label.text(): r.combo for r in dig.section.context_rows}
    assert rows["Palma (3)"].currentText() == "Foglie di palma" and set(entries(rows["Falaj"])) >= {"Nessuno", "Acqua"}
    assert not [t for t in entries(rows["Falaj"]) if "Come" in t]
    pick(rows["Palma (3)"], "Nessuno")
    dig.settle()
    assert dig.looks() == {}


def test_a_choice_for_the_environment_given_up_is_not_the_user_s(dig):
    """What the assistant gave is again the assistant's to change."""
    dig.opened()
    dig.blender.add("Palma", CONTEXT)
    dig.blender.add("Pozzo", CONTEXT)
    dig.propose("Muro")
    realistic(dig)
    recon_aspect.set_context(dig.folders, {"Palma": "palm"}, user=False)
    recon_aspect.set_context(dig.folders, {"Pozzo": "earth"})
    dig.section.look()
    dig.settle()

    def gives_up(now, progress=None):
        raise Cancelled

    dig.steps.follow_looks = gives_up
    for name in ("Palma", "Pozzo"):
        with pytest.raises(Cancelled):
            dig.steps.set_context([name], "water", Progress())
    assert recon_aspect.context(dig.folders) == {"Palma": "palm", "Pozzo": "earth"}
    recon_aspect.set_context(dig.folders, {"Palma": "wood", "Pozzo": "wood"}, user=False)
    assert recon_aspect.context(dig.folders) == {"Palma": "wood", "Pozzo": "earth"}


def test_one_that_is_gone_leaves_the_manifest(dig):
    dig.opened()
    for name in ("Palma", "Falaj"):
        dig.blender.add(name, CONTEXT)
    dig.steps.set_context(["Palma"], "palm", Progress())
    assert dig.looks()["context"] == {"Palma": "palm"}
    del dig.blender.state["objects"]["Palma"]
    dig.blender.push()
    dig.section.look()
    dig.settle()
    dig.section.tick()
    assert _wait(dig.qapp, lambda: dig.looks() == {})


def test_what_the_assistant_gives_the_environment_reaches_blender(dig):
    dig.opened()
    dig.blender.add("Palma", CONTEXT)
    dig.steps.tools(dig.w.doc)
    recon_aspect.set_context(dig.folders, {"Palma": "palm"})
    threading.Thread(target=dig.steps.session().dressed).start()
    assert _wait(dig.qapp, lambda: dig.looks().get("context") == {"Palma": "palm"})


def aspect(dig, on):
    (tool,) = [x for x in dig.steps.tools(dig.w.doc) if x.spec.name == "aspect"]
    return tool, tool.run({"on": on})


def test_the_assistant_turns_the_switch(dig):
    dig.opened()
    a, b = dig.propose("Muro"), dig.propose("Tetto", name="Tetto", unit="1")
    tool, told = aspect(dig, "realistic")
    looks = dig.looks()
    assert looks["on"] == "realistic" and {r["proposal"] for r in looks["proposals"]} == {a, b} and dig.asks[0] == "look"
    assert told["on"] == "realistic" and {r["name"] for r in told["reconstructions"]} == {"Muro nord", "Tetto"} and "warning" not in told
    dig.settle()
    assert _wait(dig.qapp, lambda: dig.section.b_realistic.isChecked())  # the pane follows
    asked = len(dig.asks)
    again = tool.run({"on": "realistic"})
    assert again["already"] is True and len(dig.asks) == asked
    assert aspect(dig, "hypothesis")[1]["on"] == "hypothesis" and dig.looks() == {}


def test_the_assistant_is_told_what_blender_does_not_show(dig):
    dig.opened()
    dig.propose("Muro")
    dig.reply = {"error": "off"}
    told = aspect(dig, "realistic")[1]
    assert "Dal vivo" in told["warning"] and dig.steps.realistic


@pytest.mark.parametrize("given, says", [({}, "on"), ({"on": "bello"}, "realistic"), ({"on": "realistic", "units": ["1"]}, "units")])
def test_a_call_that_says_no_aspect(dig, given, says):
    dig.opened()
    dig.propose("Muro")
    (tool,) = [x for x in dig.steps.tools(dig.w.doc) if x.spec.name == "aspect"]
    assert says in tool.run(given)["error"] and not dig.steps.realistic


def test_without_a_reconstruction_there_is_nothing_to_show(dig):
    dig.opened()
    assert "recon_propose" in aspect(dig, "realistic")[1]["error"] and not dig.steps.realistic


def test_given_up_while_blender_is_asked_the_look_is_chosen_and_said_so(dig, monkeypatch):
    from ppg_blender_em import recon_steps

    def late(folders, what, check=None, seconds=None):
        raise Cancelled("given up")

    dig.opened()
    dig.propose("Muro")
    monkeypatch.setattr(recon_steps, "ask", late)
    told = aspect(dig, "realistic")[1]
    assert told["on"] == "realistic" and "non lo mostra ancora" in told["warning"] and dig.steps.realistic


def test_one_that_takes_too_long_is_given_up(dig, monkeypatch):
    from ppg_blender_em import recon_steps

    monkeypatch.setattr(recon_steps, "ASPECT_SECONDS", 0.2)

    def slow(progress):
        for _ in range(300):
            time.sleep(0.01)
            progress.check()

    dig.opened()
    dig.propose("Muro")
    dig.slow = slow
    assert "Realistico" in aspect(dig, "realistic")[1]["error"] and not dig.steps.realistic


# -- the picture -------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def chosen(dig, monkeypatch, tmp_path):
    """What the dialog of the file gives back."""
    from PySide6.QtWidgets import QFileDialog

    out = SimpleNamespace(path=str(tmp_path / "vista.png"), offered=[])
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda parent, title, start, kinds, *a, **k: out.offered.append(start) or (out.path, kinds))
    dig.opened()
    dig.propose("Muro")
    dig.shown = seen("Muro")
    return out


def actions(dig) -> dict:
    return {a.text(): a for a in dig.section.b_picture.menu().actions()}


def test_the_picture_is_saved_where_the_user_says(dig, chosen, tmp_path):
    from PySide6.QtGui import QImage

    assert [*actions(dig)] == ["1600 pixel", "3200 pixel"]
    actions(dig)["3200 pixel"].trigger()
    dig.settle()
    image = QImage(chosen.path)
    assert image.width() == 3200 and "Ricostruzione ipotetica" in image.text("Title") and "vista.png" in dig.messages[-1][1]
    assert "ricostruzione" in chosen.offered[0].lower()
    chosen.path = str(tmp_path / "altra")
    actions(dig)["1600 pixel"].trigger()
    dig.settle()
    assert QImage(str(tmp_path / "altra.png")).width() == 1600 and not dig.asked
    assert chosen.offered[1].startswith(str(tmp_path))  # the folder of the last one
    chosen.path = ""
    count = len(dig.asks)
    actions(dig)["1600 pixel"].trigger()
    dig.settle()
    assert len(dig.asks) == count


def test_a_picture_with_the_name_completed_here_asks_before_writing_over(dig, chosen, tmp_path):
    """The dialog asks about the name it was given: not about the one with .png added."""
    (tmp_path / "altra.png").write_bytes(b"mine")
    chosen.path, dig.answer = str(tmp_path / "altra"), False
    actions(dig)["1600 pixel"].trigger()
    dig.settle()
    assert "altra.png" in dig.asked[-1] and (tmp_path / "altra.png").read_bytes() == b"mine"
    dig.answer = True
    actions(dig)["1600 pixel"].trigger()
    dig.settle()
    assert (tmp_path / "altra.png").read_bytes()[:4] == b"\x89PNG"


def test_a_picture_of_nothing_is_said(dig, chosen, tmp_path):
    dig.shown = seen("Cubo")
    actions(dig)["1600 pixel"].trigger()
    dig.settle()
    assert "nessuna ricostruzione" in dig.messages[-1][1].lower() and not (tmp_path / "vista.png").exists()


def test_a_project_without_looks_costs_nothing(dig, monkeypatch):
    """With Ipotesi, and no material of the environment, no photograph is looked at."""
    monkeypatch.setattr(recon_look, "usable", lambda *a: pytest.fail("looked"))
    dig.opened()
    dig.propose("Muro")
    dig.section.tick()
    dig.settle()
    assert Ledger(dig.folders).all() and not dig.tiled


def test_a_solid_made_again_by_a_button_keeps_its_material(dig):
    """What only the user decides of the shape, and the material, on one card: the buttons and what is said of the photographs are both
    there, and the material chosen stays when the solid is made again as the remains lean (Blender lays it on the new shape by itself:
    ``blender_live.put_look``)."""
    import json

    import numpy as np
    from test_recon_lean import OVAL, leaned

    dig.opened()
    v, f = leaned(recon_shapes.prism(OVAL, 0.0, 2.0, (5, 0)), 7.5, 0.0)
    scene.write_proxy_glb(dig.folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    dig.blender.objects["US12"]["props"]["ppg_file"] = (dig.folders.proxies / "US12.glb").relative_to(dig.folders.base).as_posix()
    dig.blender.shapes["US12"] = v, f, np.eye(4)
    dig.steps.link.session.run("build", {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [2.0, 5.0], "batter": 5}, "epoch": "Età romana"})
    marked = json.loads(dig.blender.objects["Rialzo"]["props"]["ppg_axis"])
    key = dig.propose("Rialzo", name="Torre", axis=[marked], completes=[{"id": dig.ids_of["2"], "name": "1.USM2"}])
    realistic(dig)
    card = dig.card(key)
    assert [*card.b_choices] == ["lean"] and card.c_look.currentText() == "Come 1.USM2"
    assert "Alzato diritto: i resti pendono" in said(card) and "Dettaglio basso: 7 mm per pixel" in said(card)
    pick(card.c_look, "Terra cruda")
    dig.settle()
    assert [*dig.card(key).b_choices] == ["lean"] and dig.proposal(key).axis == [marked]
    dig.card(key).b_choices["lean"].click()
    dig.settle()
    assert _wait(dig.qapp, lambda: not dig.section.dressing)
    dig.qapp.processEvents()
    p, card = dig.proposal(key), dig.card(key)
    assert p.axis[0]["follows"] is True and p.axis[0]["by"] == "user" and p.look == "earth" and dig.looks()["proposals"][0]["look"] == "earth"
    assert not card.b_choices and card.c_look.currentText() == "Terra cruda" and "(scelta dell'utente)" in said(card)
