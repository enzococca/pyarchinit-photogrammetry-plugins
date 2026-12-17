"""The whole way of a reconstruction, with nothing in the place of anything but the model: the program's window with the pane, its assistant, a
Blender with a window that the pane opens, rust-blender-mcp. The model is one that says again the calls a real one made
(Qwen4-35B-A3B, 17 December 2026, the rounds of ``evaluation/run_recon.py``), so that the test is the same at each run. ::

    PPG_TEST_BLENDER=/path/to/blender PPG_TEST_BMCP=/path/to/rust-blender-mcp pytest -q tests/test_recon_whole.py

``PPG_TEST_KEEP``: a folder where the pictures stay."""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import walls
from studio import NO_BLENDER, NO_SERVER, blender_program, isolate, server_program
from test_plugin import _wait
from test_recon_pane import pick, said

from ppg_blender_em import BlenderEmPlugin, blender, recon_aspect, recon_link, scene, server
from ppg_blender_em import emjson as em
from ppg_blender_em.recon import Ledger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evaluation"))
import run_recon  # noqa: E402

EXE = blender_program()
BMCP = server_program() if EXE else None
pytestmark = [pytest.mark.blender, pytest.mark.skipif(EXE is None or BMCP is None, reason=NO_BLENDER if EXE is None else NO_SERVER)]

WALL = [("blender_em_scene", {"names": ["*USM*"]}),
        ("blender_em_measure", {"action": "plan", "objects": ["1.USM1"]}),
        ("blender_em_build", {"tool": "solid", "arguments": {"name": "1.USM1.alzata", "outline": "1.USM1", "z": [0.8, 2.4]}, "epoch": "Fase I"}),
        ("blender_em_recon_propose", {"name": "1.USM1.alzata", "type": "USVs", "epoch": "Fase I", "part": "missing", "completes": ["1.USM1"],
                                      "method": "Rialzo con la stessa pianta del muro conservato (1.USM1)"})]
TOWER = [("blender_em_scene", {"names": ["*21*"]}),
         ("blender_em_measure", {"action": "plan", "objects": ["1.USM21"]}),
         ("blender_em_build", {"tool": "solid", "arguments": {"name": "1.USM21_alzata", "outline": "1.USM21", "z": [1.3, 5.4], "batter": [7.0, 0.0]},
                               "epoch": "Fase I"}),
         ("blender_em_recon_propose", {"name": "1.USM21_alzata", "type": "USVs", "completes": ["1.USM21"], "epoch": "Fase I", "part": "missing",
                                       "method": "Proiezione verso l'alto del paramento dei resti con la stessa scarpa"})]


class Again:
    """A model that makes the ``calls`` one after the other, whatever it is answered, and then ends."""

    kind, model, label = "local", "again", "di nuovo"

    def __init__(self, calls):
        self.calls, self.at = calls, 0

    def complete(self, messages, tools=None, on_text=None, cancel=None):
        from pyarchinit_photogrammetry.assistant.providers import Reply, ToolCall

        self.at += 1
        if self.at > len(self.calls):
            return Reply("Fatto.", [], "end", {})
        name, arguments = self.calls[self.at - 1]
        assert name in {s.name for s in tools or ()}, f"{name} is not offered"
        return Reply("", [ToolCall(f"c{self.at}", name, json.loads(json.dumps(arguments)))], "tool_calls", {})

    def list_models(self):
        return [self.model]

    def check(self):
        return ""


class Textured(run_recon.Trench):
    """A trench of the evaluation whose model has photographs: ``faces``, as :func:`walls.site` takes them. ``oval``: how long is the second axis
    of its round walls, the first being 1."""

    def __init__(self, folder: Path, about: dict, faces, oval: float = 1.0):
        self._oval = oval
        super().__init__(folder, about)
        made = walls.site(folder / "model", faces, walls.box(0, 0, 0, 1, 1, 1), origin=run_recon.ORIGIN)
        for path in made.data_dir.glob("model*"):
            shutil.copy(path, self.chunk.data_dir)
        self.chunk.transform = made.transform
        self.chunk._set_product("model", self.chunk.data_dir / "model.ply")
        self.chunk._set_product("model_textured", self.chunk.data_dir / "model_texture.jpg")
        self.doc.save()

    def _proxy(self, unit: dict, dem: Path):
        v, f = super()._proxy(unit, dem)
        if "ring" in unit["plan"] and self._oval != 1:
            y = unit["plan"]["ring"]["centre"][1] + run_recon.ORIGIN[1]
            v[:, 1] = y + (v[:, 1] - y) * self._oval
        return v, f


def around(x0, y0, x1, y1, height, seed=1):
    """The four faces of a wall of masonry and its top."""
    out = []
    for k, (x, y, turn, long) in enumerate(((x0, y0, 0, x1 - x0), (x1, y0, 90, y1 - y0), (x1, y1, 180, x1 - x0), (x0, y1, 270, y1 - y0))):
        out.append((walls.upright(x, y, 0, turn), long, height, walls.masonry(long, height, 0.004, seed + k)))
    top = lambda u, v: np.column_stack([x0 + u, y0 + v, np.full(len(u), height)])  # noqa: E731
    return [*out, (top, x1 - x0, y1 - y0, walls.rubble(x1 - x0, y1 - y0, 0.006, seed))]


def soil(x0, y0, x1, y1):
    return (lambda u, v: np.column_stack([x0 + u, y0 + v, np.zeros(len(u))])), x1 - x0, y1 - y0, walls.earth(x1 - x0, y1 - y0, 0.01)


def ring(centre, a, b, batter, height, seed=3):
    """The face of an oval wall that leans in, its two axes ``a`` and ``b`` at the foot."""
    th = np.linspace(0, 2 * np.pi, 721)
    run = np.concatenate([[0], np.cumsum(np.hypot(np.diff(a * np.cos(th)), np.diff(b * np.sin(th))))])

    def where(u, v):
        t = np.interp(u, run, th)
        k = 1 - v * np.tan(np.radians(batter)) / a
        return np.column_stack([centre[0] + a * k * np.cos(t), centre[1] + b * k * np.sin(t), v])
    return where, run[-1], height, walls.masonry(run[-1], height, 0.005, seed)


def trench(folder: Path) -> Textured:
    about = run_recon._requests("recon_requests")["scene"]
    return Textured(folder, about, [*around(1, 1, 5, 1.6, 0.8), *around(7, 1, 7.5, 1.6, 2.0, 11), *around(9, 1, 9.5, 1.6, 2.0, 21),
                                    *around(1, 11, 4, 14, 1.2, 31), soil(-1, -2, 12, 16)])


def tower(folder: Path) -> Textured:
    about, oval = run_recon._requests("recon_battered")["scene"], 0.75
    return Textured(folder, about, [ring((8, 8), 4.1, 4.1 * oval, 7, 1.3), soil(0, 0, 16, 16)], oval)


@pytest.fixture
def begin(tmp_path, monkeypatch):
    """``begin(make)``: the window on the project ``make(folder)``, the pane, Blender opened from it and linked."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QFileDialog

    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.gui import main_window
    from pyarchinit_photogrammetry.plugins import Context

    isolate(tmp_path / "isolated", monkeypatch.setenv)
    for name in [n for n in os.environ if run_recon._PRIVATE.search(n.upper())]:
        monkeypatch.delenv(name)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setenv("PPG_NO_PLUGINS", "1")
    server._into_blender(BMCP, EXE, lambda *a: None)
    monkeypatch.setattr(server, "binary", lambda folder: BMCP)
    monkeypatch.setattr(blender, "find_blender", lambda configured=None: EXE)
    qapp, open_ones = QApplication.instance() or QApplication([]), []

    def make(project):
        site = project(tmp_path / "project")
        app.document = site.doc
        w = main_window.MainWindow(site.doc, autoconnect=False)
        w.runner.show_dialog = False
        work = SimpleNamespace(site=site, w=w, qapp=qapp, chunk=site.chunk, folders=site.folders, messages=[], tmp=tmp_path, offered=tmp_path / "vista.png")
        context, plugin = Context("blender-em", tmp_path / "plugin", window=w), BlenderEmPlugin()
        monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": work.messages.append((kind, text + details)))
        monkeypatch.setattr(plugin, "_confirm", lambda text, yes: True)
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(work.offered), ""))
        plugin.activate(context)
        plugin._store(site.chunk, emjson=site.path, root=None)
        plugin.refresh_pane()
        work.plugin, work.section, work.steps = plugin, plugin.pane.recon, plugin.pane.recon.steps
        open_ones.append((work, context))

        def settle(seconds=120):
            assert _wait(qapp, lambda: not (w.runner.busy or work.section.looking or work.section.working or work.section.dressing or w.assistant.busy), seconds)
            for _ in range(5):
                qapp.processEvents()

        def user(code, **values):
            """Python in Blender, as the user's hands."""
            text = "import json\n" + "".join(f"{k} = json.loads({json.dumps(json.dumps(v))})\n" for k, v in values.items()) + code
            answer = work.steps.link.client.call("exec", {"code": text, "timeout_s": 120}, timeout=150)
            assert "error" not in answer, answer
            return answer

        def ask(question, calls):
            w.assistant.set_provider(Again(calls))
            w.assistant.ask(question)
            settle()
            work.section.tick()
            settle()
            return Ledger(site.folders).all()

        def picture(name, size=0):
            work.offered = tmp_path / f"{name}.png"
            before = len(work.messages)
            work.section.b_picture.menu().actions()[size].trigger()
            settle()
            said_ = work.messages[before:]
            assert [k for k, _ in said_] == ["info"], said_
            if keep := os.environ.get("PPG_TEST_KEEP"):
                shutil.copy(work.offered, keep)
            return work.offered

        vars(work).update(settle=settle, user=user, ask=ask, picture=picture, card=lambda key: work.section.cards[key],
                          looks=lambda: (scene.read_manifest(site.folders.base) or {}).get("looks") or {}, matrix=lambda: em.load(site.path))
        plugin.open_blender()
        assert _wait(qapp, lambda: work.steps.link.state in (recon_link.READY, recon_link.FAILED), 120)
        assert work.steps.link.state == recon_link.READY, work.steps.link.error
        settle()
        return work

    yield make
    for work, context in open_ones:
        process = work.steps.link.process
        work.plugin.deactivate()
        context.release()
        if process is not None:
            process.terminate()
            process.wait(30)
        work.w.setWindowModified(False)
        work.w.close()


VIEW = """
import bpy
from mathutils import Vector
wm = bpy.context.window_manager
area = max((a for w in wm.windows for a in w.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
space = area.spaces.active
for o in bpy.data.objects:
    if o.name in ("Cube", "Camera"):
        o.hide_set(True)
r = space.region_3d
r.view_perspective = "PERSP"
r.view_location = at
r.view_distance = far
r.view_rotation = Vector(way).to_track_quat("Z", "Y")
space.shading.type = shading
if shading == "RENDERED":
    bpy.context.scene.render.engine = "CYCLES"
    bpy.context.scene.cycles.preview_samples = 64
"""

# what the look does round the reconstruction: the proxies that are hidden, the lights and the world
ROUND = """
import bpy
s = bpy.context.scene
print(json.dumps({"hidden": sorted(o.name for o in s.objects if o.get("ppg_kind") == "proxy" and (o.hide_get() or o.hide_render)),
                  "lights": sorted([o.name, o.hide_get()] for o in s.objects if o.type == "LIGHT"), "world": s.world.name, "worlds": len(bpy.data.worlds)}))
"""


def around_it(work) -> dict:
    text = json.dumps(work.user(ROUND))
    found = next((x for x in _strings(json.loads(text)) if '"worlds"' in x), text)
    return json.loads(found[found.index("{"):found.rindex("}") + 1])


def _strings(x) -> list[str]:
    return [x] if isinstance(x, str) else [s for v in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()) for s in _strings(v)]


def pixels(path) -> np.ndarray:
    """RGB of a picture, without the caption."""
    from PySide6.QtGui import QImage

    image = QImage(str(path)).convertToFormat(QImage.Format.Format_RGB888)
    x = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :3 * image.width()]
    return x.reshape(image.height(), image.width(), 3)[:int(image.height() * 0.8)].astype(float)


def words(path) -> str:
    from PySide6.QtGui import QImage

    return QImage(str(path)).text("Description")


@pytest.mark.parametrize("project, calls, question, unit, at, far", [
    (trench, WALL, "Rialza il muro USM 1 fino a 2,40 m di altezza dalla sua base, con la pianta che ha. È della Fase I.", "1.USM1", (3.0, 1.3, 1.1), 8),
    (tower, TOWER, "Rialza la torre circolare USM 21 fino a 5,40 m di altezza dalla sua base, con la stessa scarpa che hanno i resti.", "1.USM21",
     (8.0, 8.0, 2.4), 20)], ids=["trench", "tower"])
def test_from_the_question_to_the_picture(begin, request, project, calls, question, unit, at, far):
    name = request.node.callspec.id
    work = begin(project)
    rows = work.ask(question, calls)
    assert len(rows) == 1 and rows[0].completes[0]["name"] == unit, (work.w.assistant.chat.toPlainText()[-1500:], work.messages)
    key = rows[0].id
    made = rows[0].objects[0]
    way = (-0.35, -0.85, 0.3)
    card = work.card(key)
    assert card.c_look is None and unit in said(card)

    round_it, plan = around_it(work), work.steps.session().run("measure", {"action": "plan", "objects": [unit]})
    assert round_it["hidden"] == [] and "error" not in plan, plan

    # Realistico, from the pane
    work.section.b_realistic.click()
    work.settle()
    now = around_it(work)
    assert unit in now["hidden"] and now["lights"] == [["Light", True], ["PPG Sole", False]] and now["world"] == "PPG Cielo"
    assert work.steps.session().run("measure", {"action": "plan", "objects": [unit]}) == plan  # the assistant reads what is hidden all the same
    assert not work.messages and work.looks()["on"] == "realistic"
    assert work.card(key).c_look.currentText() == f"Come {unit}", said(work.card(key))
    assert "Resta un'ipotesi" not in said(work.card(key))
    dressed = work.user("import bpy\nprint(json.dumps([m.name for m in bpy.data.objects[name].data.materials if m] + "
                        "[s.material.name for s in bpy.data.objects[name].material_slots if s.material]))", name=made)
    assert "PPG aspetto" in json.dumps(dressed), dressed

    # the picture in the three ways of seeing
    shots = {}
    for shading in ("SOLID", "MATERIAL", "RENDERED"):
        work.user(VIEW, at=at, far=far, way=way, shading=shading)
        time.sleep(1.0)
        shots[shading] = work.picture(f"{name}-{shading.lower()}")
        x = pixels(shots[shading])
        assert x.std() > 8, f"{shading}: an empty picture"
    assert "Aspetto: Ipotesi" in words(shots["SOLID"]) and f"Realistico (come {unit})" in words(shots["RENDERED"])
    assert f"Realistico (come {unit})" in words(shots["MATERIAL"])

    # another material, then the one of the remains again
    pick(work.card(key).c_look, "Terra cruda")
    work.settle()
    assert work.looks()["proposals"][0]["look"] == "earth"
    pick(work.card(key).c_look, f"Come {unit}")
    work.settle()

    # accepted: a unit of the matrix and a proxy of the chunk, with its volume
    work.card(key).b_accept.click()
    work.settle()
    assert _wait(work.qapp, lambda: any(e.get("virtual") for e in work.chunk.meta["proxies"]), 60), work.messages
    work.settle()
    p = Ledger(work.folders).get(key)
    entry = next(e for e in work.chunk.meta["proxies"] if e.get("virtual"))
    assert work.matrix().unit(p.node_id) is not None and entry["closed"] and entry["volume_m3"] == pytest.approx(p.volume, rel=0.01)

    # retouched by hand in Blender, and taken
    work.card(key).b_retouch.click()
    work.settle()
    work.user("import bpy\no = bpy.data.objects[name]\nassert o.select_get()\nm = o.data\ntop = max(v.co.z for v in m.vertices)\n"
              "for v in m.vertices:\n    if v.co.z > top - 0.01:\n        v.co.z += 0.5\nm.update()\nbpy.ops.ed.undo_push(message='by hand')", name=made)
    work.card(key).b_deliver.click()
    work.settle()
    _wait(work.qapp, lambda: next(e for e in work.chunk.meta["proxies"] if e.get("virtual"))["volume_m3"] > entry["volume_m3"] * 1.05, 60)
    after = next(e for e in work.chunk.meta["proxies"] if e.get("virtual"))
    assert after["volume_m3"] > entry["volume_m3"] * 1.05, work.messages

    # exported again: the masonry is still that of the remains, and the proxy of the hypothesis is no body of another
    work.plugin.export()
    work.settle()
    work.section.follow_looks()
    work.settle()
    assert work.looks()["proposals"][0]["look"].startswith("unit:") and work.card(key).c_look.currentText() == f"Come {unit}", said(work.card(key))
    assert p.unit in words(work.picture(f"{name}-accepted"))

    # Ipotesi again
    work.section.b_hypothesis.click()
    work.settle()
    assert work.looks() == {} and recon_aspect.aspect(work.folders) == "hypothesis" and around_it(work) == round_it
    assert "PPG aspetto" not in json.dumps(work.user("import bpy\nprint(json.dumps([s.material.name for s in bpy.data.objects[name].material_slots if s.material]))", name=made))
    last = work.picture(f"{name}-hypothesis")
    assert "Aspetto: Ipotesi" in words(last) and abs(pixels(last) - pixels(shots["RENDERED"])).mean() > 1
