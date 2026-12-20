"""The reconstructions in a real Blender (see :mod:`studio`: a user folder and a home of their own, in the folder of the test).

The first part needs Blender only, in the background: what the live link does beside the hypotheses, the undo of the user, and what
Blender does where the plugin relies on it. The second part needs rust-blender-mcp too and a Blender with a window, as
its extension answers from the loop of events: the assistant's tools from end to end. ::

    PPG_TEST_BLENDER=/path/to/blender pytest -q tests/test_recon_blender.py                                   # the first part
    PPG_TEST_BLENDER=... PPG_TEST_BMCP=/path/to/rust-blender-mcp pytest -q tests/test_recon_blender.py        # both
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from samples import ORIGIN, emjson, project
from studio import NO_BLENDER, NO_SERVER, Studio, blender_program, isolate, linked_studio, server_program

from ppg_blender_em import emjson as em
from ppg_blender_em import inbox, recon, recon_back, recon_tools, scene

pytestmark = pytest.mark.blender
EXE, RECON = blender_program(), recon_tools.RECON
BMCP = server_program() if EXE else None
alone = pytest.mark.skipif(EXE is None, reason=NO_BLENDER)
linked = pytest.mark.skipif(EXE is None or BMCP is None, reason=NO_BLENDER if EXE is None else NO_SERVER)


class Site:
    """The excavation of the tests, exported to Blender; the proxy of US 3 is of two separate solids."""

    def __init__(self, folder: Path):
        import trimesh
        from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

        self.doc = project(folder, model=False)
        self.chunk, self.path = self.doc.chunk, folder / "Scavo" / "EM" / "Scavo.em.json"
        self.ids = {v[2]: k for k, v in emjson(self.path).items()}
        self.folders = scene.project_folders(emjson=self.path)
        two = [trimesh.creation.box(extents=(0.4, 0.4, 0.4)) for _ in range(2)]
        for solid, x in zip(two, (3.6, 4.1)):
            solid.apply_translation(np.add(ORIGIN, (x, 1.5, 0.0)))
        both = trimesh.util.concatenate(two)
        write_mesh_ply(self.file("US3"), both.vertices, both.faces, double=True)
        self.manifest = self.export()["manifest"]

    @property
    def matrix(self):
        return em.load(self.path)

    def file(self, name: str) -> Path:
        return self.chunk.data_dir / next(e["file"] for e in self.chunk.meta["proxies"] if e["name"] == name)

    def export(self) -> dict:
        return scene.export_project(self.chunk, self.folders, self.matrix)

    def deeper(self, name: str, by: float = 0.2) -> None:
        """The proxy built again by the program, and the project written again."""
        import trimesh
        from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

        mesh = trimesh.load(str(self.file(name)), process=False, force="mesh")
        write_mesh_ply(self.file(name), np.subtract(mesh.vertices, (0, 0, by)), mesh.faces, double=True)
        self.export()

    def proposed(self, *objects: str, unit: str = "2", **more) -> str:
        given = {"name": "Muro", "type": "USVs", "epoch": {"id": "ep-roman", "name": "Età romana"}, "method": "per simmetria", "measures": {},
                 "completes": [{"id": self.ids[unit], "name": self.matrix.unit(self.ids[unit]).name}], "objects": list(objects), **more}
        return recon.propose(given, self.matrix, self.folders)["id"]

    def accepted(self, *objects: str, **more):
        key = self.proposed(*objects, **more)
        recon.accept(recon.Ledger(self.folders).get(key), self.matrix, self.folders)
        return recon.Ledger(self.folders).get(key)

    def entry(self, name: str) -> dict:
        return next(e for e in self.chunk.meta["proxies"] if e["name"] == name)


@pytest.fixture
def site(tmp_path, monkeypatch):
    isolate(tmp_path / "isolated", monkeypatch.setenv)
    return Site(tmp_path)


@pytest.fixture
def studio(site, tmp_path):
    opened = Studio(EXE, site.manifest, tmp_path)
    yield opened
    opened.close()


def by_hand(studio: Studio, site: Site):
    """What :func:`.recon_back.deliver` needs of a session, the file written as the server writes it: ``file export``."""
    def export(objects, path, check=None, proposal=""):
        return studio.user("""
            for o in bpy.context.view_layer.objects:
                o.select_set(o.name in objects)
            bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True, export_apply=True)
            out = list(bpy.context.scene["ppg_shift"])
        """, objects=list(objects), path=str(path))
    return SimpleNamespace(folders=site.folders, export=export)


# -- Blender alone, in the background ----------------------------------------------------------------

@alone
def test_a_reconstruction_goes_round(studio, site):
    """Built in Blender, proposed, accepted, delivered: a virtual proxy of the chunk, where it was built; one copy in Blender."""
    studio.user("make('Muro', (1.1, 2.0, 1.5), (2.35, 1.5, 2.0))")
    p = site.accepted("Muro")
    assert p.unit == "1.USVs1" and site.matrix.unit(p.node_id) is not None and em.overlay_path(site.path).exists()
    recon_back.deliver(p, by_hand(studio, site))
    taken = inbox.take(site.chunk, site.folders, site.matrix)
    entry = site.entry("USVs1")
    assert not taken["errors"] and entry["virtual"] and entry["closed"] and entry["volume_m3"] == pytest.approx(3.3, abs=1e-3)
    import trimesh

    world = np.asarray(trimesh.load(str(site.chunk.data_dir / entry["file"]), process=False, force="mesh").vertices)
    shift = scene.read_manifest(site.folders.base)["shift"]
    assert world.min(0) - shift == pytest.approx([1.8, 0.5, 1.25], abs=1e-3) and world.max(0) - shift == pytest.approx([2.9, 2.5, 2.75], abs=1e-3)
    site.export()
    there = studio.objects()
    assert "Muro" in there and "1.USVs1" not in there and there["Muro"]["props"]["ppg_proposal"] == p.id
    assert studio.user("out = live['STATE']['counts']['spared']") == 1


@alone
def test_a_battered_tower_goes_on_in_blender(studio, tmp_path):
    """Oval, its outer face leaning 8 degrees, two rooms inside upright walls, broken at the top, as a survey gives it: plan and batter
    are read from the remains alone, the plan is made regular, and the part above goes on from them to three times their height."""
    from shapely.geometry import Polygon, box
    from test_recon_batter import TAN, relief

    from ppg_blender_em import recon_guard, recon_shapes

    k = np.radians(np.arange(180) * 2)
    oval = lambda a, b: Polygon(np.column_stack([np.cos(k) * a, np.sin(k) * b]))  # noqa: E731
    rooms = oval(3.4, 2.6).difference(box(-0.3, -3, 0.3, 3))
    rng, foot = np.random.default_rng(4), oval(5, 4.2).exterior
    import shapely

    def height(x, y):
        edge = shapely.distance(foot, shapely.points(x, y)) + rng.normal(0, 0.01, x.shape)
        top = 2.0 - 0.5 * np.clip(np.sin(2 * np.arctan2(y, x)), 0, 1)
        inside = shapely.contains_xy(oval(5, 4.2), x, y) & ~shapely.contains_xy(rooms, x, y)
        return np.where(inside, np.minimum(top, np.maximum(0, edge) / TAN(8)), 0)

    v, f = relief(height)
    told = recon_shapes.plan(v, f)
    assert told["batter"]["outer_deg"] == pytest.approx(8, abs=1) and told["batter"]["inner_deg"] == pytest.approx(0, abs=1) and 1.4 < told["outline_z"] < 1.6
    made = recon_guard.judge("solid", {"name": "Alzato", "outline": "Resti", "z": [told["outline_z"], 6.0], "batter": told["batter"]["outer_deg"]},
                             {"collections": {RECON: True}}, RECON, lambda name, z: recon_shapes.standing(v, f, z)[:2])
    assert any("regolarizzata" in n for n in made.notes)
    create, geometry = (s["args"] for s in made.steps if s["op"] in ("object", "mesh_edit") and s["args"].get("op") != "shade_auto" and s["args"].get("action") != "custom_props")
    volume, closed, leans, tops = studio.user("""
        import bmesh, math
        for name, into, at, v, f, kind in (("Resti", "PPG Proxy", (0, 0, 0), *remains, "proxy"), ("Alzato", RECON, *shape, "")):
            make(name, (1, 1, 1), at, into)
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata(v, [], f)
            assert not mesh.validate()
            bpy.data.objects[name].data = mesh
            mesh.shade_smooth()
            mesh.set_sharp_from_angle(angle=math.radians(30))
            if kind:
                bpy.data.objects[name]["ppg_kind"] = kind
        for o in bpy.context.scene.objects:
            o.hide_render = o.name not in ("Resti", "Alzato")
            if o.get("ppg_kind") and o.name != "Resti":
                del o["ppg_kind"]
        bpy.context.view_layer.update()
        o, m = bpy.data.objects["Alzato"], bmesh.new()
        m.from_mesh(o.data)
        m.normal_update()
        leans = [(math.degrees(math.asin(p.normal.z)), p.calc_area()) for p in m.faces if abs(p.normal.z) < 0.9]
        tops = sorted({round((o.matrix_world @ v.co).z, 3) for v in m.verts})
        out = [m.calc_volume(signed=True), all(e.is_contiguous for e in m.edges), leans, tops]
        daylight(path)
    """, RECON=RECON, remains=[v.tolist(), f.tolist()], shape=[create["location"], geometry["verts"], geometry["faces"]], path=str(
        picture := Path(os.environ.get("PPG_TEST_PICTURES") or tmp_path) / "regular-tower.png"))
    asked = told["batter"]["outer_deg"]
    assert closed and tops == [pytest.approx(told["outline_z"], abs=2e-3), 6.0] and picture.stat().st_size > 10_000
    assert all(min(abs(lean), abs(lean - asked)) < 0.05 for lean, area in leans if area > 0.05)
    assert 60 < sum(lean > 1 for lean, _ in leans) < 80 and sum(abs(lean) < 1 for lean, _ in leans) < 90  # true curves, not the steps of the survey
    steps = [oval(5, 4.2).buffer(-z * TAN(8)).area - rooms.area for z in np.linspace(told["outline_z"], 6.0, 3)]
    assert volume == pytest.approx((6.0 - told["outline_z"]) * (steps[0] + 4 * steps[1] + steps[2]) / 6, rel=0.04)


@alone
@pytest.mark.parametrize("solver", ["EXACT", "MANIFOLD"])
def test_a_cut_through_stretches_that_touch_leaves_them_closed(studio, solver):
    """Inner walls in several stretches, two of them meeting at a corner: a corridor cut out of the solid raised on them leaves every
    edge between two faces, with either solver (the default one made an edge of four faces where the stretches touched)."""
    from shapely.geometry import MultiPolygon, box

    from ppg_blender_em import recon_guard, recon_shapes

    plan = MultiPolygon([box(0, 0, 2, 1), box(2, 1, 4, 2), box(-1, 1, 0, 3)])
    made = recon_guard.judge("solid", {"name": "Rialzo", "outline": "Resti", "z": [0.0, 3.0]}, {"collections": {RECON: True}}, RECON,
                             lambda name, z: (plan, None))
    create, geometry = (s["args"] for s in made.steps if s["op"] in ("object", "mesh_edit") and s["args"].get("op") != "shade_auto"
                        and s["args"].get("action") != "custom_props")
    bad, volume = studio.user("""
        import bmesh
        mesh = bpy.data.meshes.new("Rialzo")
        mesh.from_pydata(v, [], f)
        o = bpy.data.objects.new("Rialzo", mesh)
        bpy.context.scene.collection.objects.link(o)
        o.location = at
        cut = bpy.data.objects.new("Taglio", bpy.data.meshes.new("Taglio"))
        m = bmesh.new()
        bmesh.ops.create_cube(m, size=1.0)
        m.to_mesh(cut.data)
        bpy.context.scene.collection.objects.link(cut)
        cut.location, cut.scale = (2, 1, 2.5), (6, 0.5, 2)
        b = o.modifiers.new("cut", "BOOLEAN")
        b.object, b.operation, b.solver = cut, "DIFFERENCE", solver
        bpy.context.view_layer.update()
        done = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
        m = bmesh.new()
        m.from_mesh(done)
        out = [sum(not e.is_manifold for e in m.edges), m.calc_volume(signed=True)]
    """, v=geometry["verts"], f=geometry["faces"], at=create["location"], solver=solver)
    cut = plan.intersection(box(-1, 0.75, 5, 1.25)).area * 1.5  # the cutter: y 0.75-1.25, z 1.5 up, over the top at 3
    assert bad == 0 and volume == pytest.approx(plan.area * 3 - cut, abs=1e-3)


@alone
def test_a_leaning_tower_goes_on_upright_or_along_its_axis(studio, tmp_path):
    """An oval tower whose ground has given way, 7.5 degrees to the east, its outer face battered by 5: from its first three metres, as a survey
    from above gives them, the two reconstructions the user may ask for, side by side."""
    import shapely
    from shapely.geometry import Polygon
    from test_recon_batter import TAN, leaned, relief

    from ppg_blender_em import recon_batter, recon_guard, recon_shapes

    k = np.radians(np.arange(180) * 2)
    oval = lambda a, b: Polygon(np.column_stack([np.cos(k) * a, np.sin(k) * b]))  # noqa: E731
    whole, rng = recon_batter.Remains(*leaned(recon_shapes.prism(oval(5, 4.2).difference(oval(3.7, 2.9)), 0.0, 3.0, (5, 0)), 7.5, 0.0)), np.random.default_rng(4)

    def height(x, y):
        a, b = (c + rng.normal(0, 0.01, c.shape) for c in (x, y))
        out = np.zeros(x.shape)
        for z in np.linspace(0, 3, 120):
            out[shapely.contains_xy(whole.at(z), a, b)] = z
        return np.minimum(out, 3.0 - 0.6 * np.clip(np.sin(2 * np.arctan2(y, x)), 0, 1))

    v, f = relief(height, half=7.0)
    found = recon_batter.measured(recon_batter.Remains(v, f))
    assert found["axis"][:2] == pytest.approx((7.5, 90), abs=2) and found["outer"][0] == pytest.approx(5, abs=1.5)
    start = round(recon_shapes.standing(v, f)[1], 3)
    shapes = []
    for lean in (False, True):
        steps = recon_guard.judge("solid", {"name": "Alzato", "outline": "Resti", "z": [start, 9.0], "batter": 5, "lean": lean}, {"collections": {RECON: True}}, RECON,
                                  lambda name, z: recon_shapes.standing(v, f, z)[:2], lambda name: found["axis"], lambda what, unit: True).steps  # the button of the user
        shapes.append([steps[0]["args"]["location"], steps[1]["args"]["verts"], steps[1]["args"]["faces"]])
    told = studio.user("""
        import bmesh, math
        out = []
        for k, (shape, x) in enumerate(zip(shapes, (-7, 7))):
            for name, into, at, v, f in ((f"Resti {k}", "PPG Proxy", (0, 0, 0), *remains), (f"Alzato {k}", RECON, *shape)):
                make(name, (1, 1, 1), (at[0] + x, *at[1:]), into)
                mesh = bpy.data.meshes.new(name)
                mesh.from_pydata(v, [], f)
                assert not mesh.validate()
                bpy.data.objects[name].data = mesh
                mesh.shade_smooth()
                mesh.set_sharp_from_angle(angle=math.radians(30))
            m = bmesh.new()
            m.from_mesh(mesh)
            ends = [[v.co.x for v in m.verts if abs(v.co.z - z) < 1e-3] for z in (min(v.co.z for v in m.verts), max(v.co.z for v in m.verts))]
            out.append([m.calc_volume(signed=True), all(e.is_contiguous for e in m.edges), *((min(e) + max(e)) / 2 for e in ends)])
        for o in bpy.context.scene.objects:
            o.hide_render = o.name[:-2] not in ("Resti", "Alzato")
        bpy.context.view_layer.update()
        daylight(path, away=(-0.25, -0.9, 0.42))
    """, RECON=RECON, remains=[v.tolist(), f.tolist()], shapes=shapes, path=str(
        picture := Path(os.environ.get("PPG_TEST_PICTURES") or tmp_path) / "leaning-towers.png"))
    upright, along = told
    assert upright[1] and along[1] and along[0] == pytest.approx(upright[0], rel=1e-4) and picture.stat().st_size > 10_000
    assert upright[3] - upright[2] == pytest.approx(0, abs=0.02)
    assert along[3] - along[2] == pytest.approx((9.0 - start) * TAN(found["axis"].degrees), abs=0.02)


@alone
def test_an_object_sent_by_hand_is_the_hypothesis_it_is_of(studio, site):
    """*Invia al programma*, with the collections of a real Blender: also in the collection of an epoch, and of the environment."""
    sent = studio.user("""
        for n, into in (("Muro", RECON), ("Palma", CONTEXT)):
            make(n, (1, 1, 1), (0, 0, 5), into)
        epoch = bpy.data.collections.new("Età romana")
        bpy.data.collections[RECON].children.link(epoch)
        bpy.data.collections[RECON].objects.unlink(bpy.data.objects["Muro"])
        epoch.objects.link(bpy.data.objects["Muro"])
        out = live["send"]([bpy.data.objects[n] for n in ("Muro", "Palma", "1.US1")], live["STATE"]["manifest"])
    """, RECON=RECON, CONTEXT=recon_tools.CONTEXT)
    assert sent == ["Muro", "Palma", "1.US1"]
    said = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in inbox.pending(site.folders)}
    assert {n: (d["recon"], d["context"]) for n, d in said.items()} == {"Muro": (True, False), "Palma": (False, True), "1.US1": (False, False)}
    p = site.accepted("Muro")
    taken = inbox.take(site.chunk, site.folders, site.matrix)
    assert site.entry("USVs1")["node_id"] == p.node_id and "Palma" not in taken["taken"] and len(taken["errors"]) == 1


def _with_copy(studio, site):
    """A hypothesis accepted and in the chunk, its original in Blender."""
    studio.user("make('Muro', (1, 1, 1), (2.3, 1.5, 2))")
    p = site.accepted("Muro")
    recon_back.deliver(p, by_hand(studio, site))
    inbox.take(site.chunk, site.folders, site.matrix)
    site.export()
    assert "1.USVs1" not in studio.objects()
    return p


@alone
def test_an_original_deleted_comes_back_with_two_undos(studio, site):
    """As the card says: the first takes away the copy the link brought, with a step of its own."""
    _with_copy(studio, site)
    studio.user("bpy.data.objects.remove(bpy.data.objects['Muro'], do_unlink=True); push('delete')")
    there = studio.objects()
    assert "Muro" not in there and there["1.USVs1"]["collections"] == ["PPG Proxy"]
    studio.user("undo()")
    there = studio.objects()
    assert "Muro" not in there and "1.USVs1" not in there
    studio.user("undo()")
    there = studio.objects()
    assert "Muro" in there and "1.USVs1" not in there


@alone
def test_a_copy_and_a_new_name_in_blender(studio, site):
    """Blender copies the marks with the object, and gives each object a number that stays with it under another name."""
    p = _with_copy(studio, site)
    studio.user("""
        muro = bpy.data.objects["Muro"]
        copy = muro.copy()
        copy.data = muro.data.copy()
        bpy.data.collections[RECON].objects.link(copy)
        push("duplicate")
    """, RECON=RECON)
    there = studio.objects()
    assert there["Muro.001"]["props"]["ppg_original"] == "Muro" and there["Muro.001"]["props"]["ppg_called"] == "Muro" and "1.USVs1" not in there
    studio.user("bpy.data.objects['Muro'].name = 'Muro vecchio'; push('rename')")
    there = studio.objects()
    assert there["Muro vecchio"]["props"]["ppg_called"] == "Muro vecchio" and there["Muro vecchio"]["props"]["ppg_proposal"] == p.id
    assert there["Muro.001"]["props"]["ppg_called"] == "Muro" and "1.USVs1" not in there
    # without the original the copy does not stand for it: the proxy of the program comes
    studio.user("bpy.data.objects.remove(bpy.data.objects['Muro vecchio'], do_unlink=True); push('delete')")
    there = studio.objects()
    assert "Muro.001" in there and "1.USVs1" in there
    # unless the user says that it is the one
    studio.user("bpy.data.objects['Muro.001'].name = 'Muro'; push('rename')")
    assert "1.USVs1" not in studio.objects()


@alone
def test_the_marks_after_the_scene_is_opened_again(studio, site, tmp_path):
    _with_copy(studio, site)
    blend = tmp_path / "scena.blend"
    studio.user("bpy.ops.wm.save_as_mainfile(filepath=path)", path=str(blend))
    again = Studio(EXE, site.manifest, tmp_path, blend=blend)
    try:
        assert "1.USVs1" not in again.objects()
        again.user("bpy.data.objects['Muro'].name = 'Muro nord'; push('rename')")
        there = again.objects()
        assert there["Muro nord"]["props"]["ppg_called"] == "Muro nord" and "1.USVs1" not in there
    finally:
        again.close()


@alone
def test_a_sync_is_a_step_of_undo_of_its_own(studio, site):
    """An undo after the program built a proxy again takes back the proxy, not what was made before it."""
    before = studio.objects()["1.USM2"]["min"][2]
    studio.user("make('Muro')")
    site.deeper("USM2")
    assert studio.objects()["1.USM2"]["min"][2] == pytest.approx(before - 0.2, abs=1e-3)
    studio.user("undo()")
    there = studio.objects()
    assert "Muro" in there and there["1.USM2"]["min"][2] == pytest.approx(before, abs=1e-3)
    studio.user("undo(redo=True)")
    assert studio.objects()["1.USM2"]["min"][2] == pytest.approx(before - 0.2, abs=1e-3)
    assert not [line for line in studio.user("out = live['STATE']['log']") if "undo" in line]


@alone
def test_pieces_of_a_copied_proxy_are_not_the_proxy(studio, site):
    """Blender gives each piece the properties of the copy: they go before it is cut, as a build of the assistant does."""
    studio.user("""
        def copied(name):
            copy = bpy.data.objects["1.US3"].copy()
            copy.data, copy.name = copy.data.copy(), name
            bpy.context.scene.collection.objects.link(copy)
            return copy

        def cut(obj):
            for o in bpy.context.view_layer.objects:
                o.select_set(o == obj)
            bpy.context.view_layer.objects.active = obj
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
                bpy.ops.mesh.separate(type="LOOSE")

        cut(copied("Con"))
        clean = copied("Senza")
        for k in [k for k in clean.keys() if k.startswith("ppg_")]:
            del clean[k]
        cut(clean)
        push("cut")
    """)
    there = studio.objects()
    pieces = {k: [o["props"] for n, o in there.items() if n.split(".")[0] == k] for k in ("Con", "Senza")}
    assert [len(v) for v in pieces.values()] == [2, 2]
    assert all("ppg_file" in x for x in pieces["Con"]) and not any(k.startswith("ppg_") for x in pieces["Senza"] for k in x)
    studio.user("[bpy.data.objects.remove(o, do_unlink=True) for o in list(bpy.data.objects) if o.name.split('.')[0] == 'Con']; push('delete')")
    site.deeper("US3")  # and the link goes on with the proxy alone
    after = studio.objects()
    assert after["1.US3"]["min"][2] == pytest.approx(there["1.US3"]["min"][2] - 0.2, abs=1e-3)
    assert [after[n]["min"] for n in after if n.startswith("Senza")] == [there[n]["min"] for n in there if n.startswith("Senza")]


@alone
def test_a_proxy_whose_name_is_taken_in_blender(studio, site):
    """An object of the user has the name of the node: Blender gives the proxy another, and the link knows it by its file."""
    _with_copy(studio, site)
    studio.user("make('1.USVs1', into='Collection'); bpy.data.objects.remove(bpy.data.objects['Muro'], do_unlink=True); push('mine')")
    there = studio.objects()
    proxies = [n for n, o in there.items() if o["props"].get("ppg_kind") == "proxy" and o["props"]["ppg_tipo"] == "USVs"]
    assert proxies == ["1.USVs1.001"] and "ppg_file" not in there["1.USVs1"]["props"]
    studio.user("undo()")
    studio.user("undo()")
    there = studio.objects()
    assert "Muro" in there and "1.USVs1.001" not in there


def _printed(matrix) -> str:
    """A matrix as ``inspect`` of rust-blender-mcp 0.5.7 prints it (from its source)."""
    rows = ", ".join("(" + ", ".join(f"{v:.3f}" for v in row) + ")" for row in matrix)
    return f"  matrix_world: [{rows}]"


@alone
def test_a_shear_is_what_gltf_cannot_say(studio, tmp_path):
    """The objects the export refuses are those whose file has another shape, and no other."""
    import trimesh

    boxes = studio.user("""
        from math import radians
        out = {}
        for k, (name, scale, turn) in enumerate([("Dritto", (1, 1, 1), 30), ("Scalato", (2, 1, 1), 0), ("Obliquo", (3, 1, 1), 40)]):
            above = bpy.data.objects.new("su " + name, None)
            bpy.context.scene.collection.objects.link(above)
            above.scale, above.location = scale, (10 * k, 0, 0)
            o = make(name, (1, 2, 3))
            o.parent, o.rotation_euler = above, (0, 0, radians(turn))
            bpy.context.view_layer.update()
            for x in bpy.context.view_layer.objects:
                x.select_set(x == o)
            bpy.ops.export_scene.gltf(filepath=folder + "/" + name + ".glb", export_format="GLB", use_selection=True, export_yup=True, export_apply=True)
            out[name] = {"matrix": [list(r) for r in o.matrix_world], "points": [list(o.matrix_world @ v.co) for v in o.data.vertices]}
    """, folder=str(tmp_path))
    for name, said in boxes.items():
        loaded = trimesh.load(str(tmp_path / f"{name}.glb"), process=False, force="mesh")
        points = np.asarray(loaded.vertices)[:, [0, 2, 1]] * (1, -1, 1)
        there = np.array(said["points"])
        same = np.allclose([points.min(0), points.max(0)], [there.min(0), there.max(0)], atol=1e-3)
        assert same == (name != "Obliquo") and recon_tools._sheared(_printed(said["matrix"])) == (not same)


# -- with rust-blender-mcp, and a window ---------------------------------------------------------------

@pytest.fixture
def live(site, tmp_path):
    """The session of the assistant in a Blender opened for it."""
    with linked_studio(EXE, BMCP, site.manifest, tmp_path, site.folders, site.matrix) as (opened, session):
        session.request = "Alza il muro a 1,5 m"
        session.user, session.objects = opened.user, opened.objects

        def run(tool, /, **arguments):
            answer = session.run(tool, arguments)
            assert "error" not in answer, answer["error"]
            return answer

        session.done = run
        yield session


def _cube(name, size=(1.1, 2.0, 1.5), at=(2.35, 1.5, 2.0)) -> dict:
    return {"op": "object", "args": {"action": "create", "kind": "cube", "name": name, "location": list(at), "scale": list(size), "options": {"size": 1}}}


def _batch(session, *steps, **more) -> dict:
    return session.done("build", tool="batch", arguments={"steps": list(steps)}, **more)


def _until(what, seconds: float = 15.0):
    end = time.monotonic() + seconds
    while not (found := what()):
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.1)
    return found


@linked
def test_a_wall_on_the_head_of_its_remains(site, tmp_path):
    """In the background, through the tools: the solid is closed, has only what is missing, and covers nothing."""
    with linked_studio(EXE, BMCP, site.manifest, tmp_path, site.folders, site.matrix, window=False) as (opened, session):
        def done(tool, /, **arguments):
            answer = session.run(tool, arguments)
            assert "error" not in answer, answer
            return answer

        proxy = next(n for n, o in opened.objects().items() if o["props"].get("ppg_kind") == "proxy" and "2" in n)
        low, high = opened.user("""
            o = bpy.data.objects[name]
            z = [(o.matrix_world @ v.co).z for v in o.data.vertices]
            out = [min(z), max(z)]
        """, name=proxy)
        for faces in ("upright", "trace", "follow"):
            done("build", tool="solid", arguments={"name": f"Alzata {faces}", "outline": proxy, "z": [low - 0.1, high + 2], "on": proxy, "faces": faces}, epoch="Età romana")
            said = opened.user("""
                import bmesh
                o, b = bpy.data.objects[name], bmesh.new()
                b.from_mesh(o.data)
                z = [(o.matrix_world @ v.co).z for v in b.verts]
                out = {"closed": all(e.is_manifold for e in b.edges), "volume": b.calc_volume(signed=True), "z": [min(z), max(z)], "mark": o.get("ppg_stands")}
                b.free()
            """, name=f"Alzata {faces}")
            assert said["closed"] and said["volume"] > 1 and said["z"][1] == pytest.approx(high + 2, abs=1e-3) and said["z"][0] > high - 0.2, said
            assert json.loads(said["mark"])["unit"] == proxy
        told = done("recon_propose", name="Elevato", completes=["1.USM2"], epoch="Età romana", method="Alzato sui resti", objects=["Alzata upright"])
        assert all(v["hidden"] <= 0.02 for v in told.get("hides", {}).values()) and not any("copre" in w for w in told.get("warnings", [])), told


@linked
def test_the_assistant_builds_proposes_and_it_comes_back(live, site):
    """Step 1 of the plan."""
    seen = live.done("scene")
    assert {"1.US1", "1.USM2", "1.US3"} <= {u["name"] for u in seen["units"]} and "shift" not in json.dumps(seen)
    built = _batch(live, _cube("Muro"), epoch="Età romana")
    assert built["created"] == ["Muro"] and built["collection"] == "Età romana"
    said = live.done("recon_propose", name="Elevato del muro", completes=["1.USM2"], method="Altezza chiesta, pianta del resto")
    assert said["measures"]["height_m"] == pytest.approx(1.5, abs=2e-3) and said["measures"]["box_footprint_m2"] == pytest.approx(2.2, abs=5e-3)
    assert said["measures"]["volume_m3"] == pytest.approx(3.3, abs=5e-3) and "approximate" not in said["measures"]
    p = recon.Ledger(site.folders).get(said["proposal"])
    assert p.request == "Alza il muro a 1,5 m" and p.epoch["id"] == "ep-roman"
    node = recon.accept(p, site.matrix, site.folders)
    live.matrix = site.matrix
    assert any(n["id"] == node for g in json.loads(em.overlay_path(site.path).read_text(encoding="utf-8"))["graphs"].values() for n in g["nodes"])
    recon_back.deliver(recon.Ledger(site.folders).get(p.id), live)
    assert not inbox.take(site.chunk, site.folders, site.matrix)["errors"]
    entry = site.entry("USVs1")
    assert entry["virtual"] and entry["node_id"] == node and entry["volume_m3"] == pytest.approx(3.3, abs=1e-3)


@linked
def test_the_formats_of_the_server(live):
    """What is read in the text of its answers: the listing, the boxes, the islands, the matrix, the collections."""
    _batch(live, _cube("Muro"), _cube("Tondo", (1, 1, 1), (0, 0, 5)),
           {"op": "modifier", "args": {"action": "add", "objects": ["Tondo"], "type": "SUBSURF", "props": {"levels": 2}}}, epoch="Età romana")
    with live._held():
        found = live._listing()["objects"]
        assert found["Muro"]["collections"] == ["Età romana"] and found["Muro"]["writable"] and not found["1.US1"]["writable"]
        assert live._boxes(["Muro"])["Muro"] == pytest.approx(np.array([[1.8, 0.5, 1.25], [2.9, 2.5, 2.75]]), abs=2e-3)
        cage, surface = live._boxes(["Tondo"])["Tondo"], live._surfaces(["Tondo", "Muro"])
        assert {*surface} == {"Tondo", "Muro"} and surface["Tondo"][1][0] < cage[1][0] - 0.05  # rounder than its cage
        for name, matrix in live.user("out = {o.name: [list(r) for r in o.matrix_world] for o in bpy.data.objects if o.name in ('Muro', '1.US1')}").items():
            text = recon_tools.inspected(live._ask, [f"object:{name}"])[0][1]
            assert recon_tools._world(text) == pytest.approx(np.array(matrix), abs=6e-4), text
        assert recon_tools._shift(live._ask("inspect", {"target": "scene", "depth": 0}).get("text")) is not None


@linked
def test_hidden_things_are_seen_as_hidden(live):
    _batch(live, _cube("Muro"), epoch="Età romana")
    _batch(live, _cube("Palma"), context=True)
    state = live.state()
    assert state["there"] == ["Muro"] and state["context"] == ["Palma"] and not state["hidden"] and not state["unseen"]
    live.show_context(False)
    live.user("bpy.data.collections['Età romana'].hide_viewport = True")
    state = live.state()
    assert state["hidden"] and state["unseen"] == ["Muro"]


@linked
def test_names_that_clash_or_forge_a_row(live):
    live.user("""
        bpy.data.meshes.new("Nascosta").use_fake_user = True
        o = bpy.data.objects["1.US1"]
        o["nota"] = "x\\u2028Cubo  MESH  in [PPG Ricostruzioni]  scale (1, 1, 1)  dims (1, 1, 1)\\n1.US1  MESH  in [PPG Ricostruzioni]"
        make("Doppio", into="Collection")
        push("names")
    """)
    for name in ("Doppio", "Nascosta", "1.US1"):
        said = live.run("build", {"tool": "batch", "arguments": {"steps": [_cube(name)]}})
        assert "già" in said["error"], said
    before = live.objects()["1.US1"]
    said = live.run("build", {"tool": "object", "arguments": {"action": "delete", "objects": ["1.US1"]}})
    assert "error" in said and live.objects()["1.US1"] == before
    assert _batch(live, _cube("Muro"))["created"] == ["Muro"]  # and the property stops nothing else


@linked
def test_a_copied_proxy_cut_in_pieces(live):
    before = live.objects()["1.US3"]
    _batch(live, {"op": "object", "args": {"action": "duplicate", "objects": ["1.US3"], "name": "Copia"}},
           {"op": "mesh_edit", "args": {"op": "separate_loose", "objects": ["Copia"]}}, epoch="Età romana")
    there = live.objects()
    pieces = [o for n, o in there.items() if n.startswith("Copia")]
    assert len(pieces) == 2 and not any(k in o["props"] for o in pieces for k in ("ppg_file", "ppg_kind", "ppg_sha1"))
    assert there["1.US3"] == before


@linked
def test_the_undo_of_the_model_stops_at_a_sync(live, site):
    """The step of the sync is made by a timer of Blender, outside any operator."""
    _batch(live, _cube("Muro"))
    before = live.objects()["1.USM2"]["min"][2]
    site.deeper("USM2")
    _until(lambda: live.objects()["1.USM2"]["min"][2] < before - 0.1)
    said = live.run("undo", {})
    there = live.objects()
    assert "collegamento dal vivo" in said["error"] and "Muro" in there and there["1.USM2"]["min"][2] < before - 0.1
    live.user("undo()")  # of the user: the sync alone
    there = live.objects()
    assert "Muro" in there and there["1.USM2"]["min"][2] == pytest.approx(before, abs=1e-3)
    assert live.done("undo")["undone"] == 1 and "Muro" not in live.objects()


@linked
def test_what_is_discarded_comes_back_with_one_undo(live, site):
    _batch(live, _cube("Muro"), _cube("Merlo", (0.3, 0.3, 0.3), (2.35, 1.5, 2.9)), epoch="Età romana")
    live.done("recon_propose", name="Muro", completes=["1.USM2"], method="prova")
    assert live.remove(["Muro", "Merlo"]) == (["Muro", "Merlo"], []) and "Muro" not in live.objects()
    live.user("undo()")
    assert {"Muro", "Merlo"} <= {*live.objects()}
    live.select(["Muro"])  # and is framed, without an error
    assert live.user("out = [o.name for o in bpy.context.view_layer.objects if o.select_get()]") == ["Muro"]


@linked
def test_the_shapes_of_the_plugin(live):
    """Closed, looking outwards and where they were asked, as Blender itself measures them; a surface at its distance from the ground."""
    plan, = live.done("measure", action="plan", objects=["1.USM2"])["plans"]
    (x0, y0), (x1, y1) = np.min(plan["outline"], axis=0), np.max(plan["outline"], axis=0)
    low, high = plan["z"]
    steps = [{"op": "solid", "args": {"name": "Alzato", "outline": "1.USM2", "z": [high, high + 1]}},
             {"op": "solid", "args": {"name": "Anello", "ring": {"centre": [4, 7], "inner": 2, "outer": 2.5, "from": 140, "to": 20}, "z": [0, 0.6]}},
             {"op": "solid", "args": {"name": "Giro", "ring": {"centre": [4, 7], "inner": 2, "outer": 2.5, "from": 0, "to": 360}, "z": [0, 0.6]}},
             {"op": "solid", "args": {"name": "Arco", "arch": {"centre": [8, 1, 2], "inner": 0.75, "outer": 1.05, "along": [1, 0], "depth": 0.6}}},
             {"op": "surface", "args": {"name": "Piano", "outline": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "offset": -0.3, "over": ["1.USM2"]}}]
    built = live.done("build", tool="batch", arguments={"steps": steps}, epoch="Età romana")
    assert {*built["created"]} == {"Alzato", "Anello", "Giro", "Arco", "Piano"} and "warnings" not in built, built
    seen = live.user("""
        import bmesh
        from mathutils import Vector
        out = {}
        for name in names:
            o, m = bpy.data.objects[name], bmesh.new()
            m.from_mesh(o.data)
            z = [(o.matrix_world @ v.co).z for v in m.verts]
            out[name] = [m.calc_volume(signed=True), all(e.is_contiguous for e in m.edges), min(z), max(z),
                         max(v.angle(Vector(o.data.polygons[f].normal)) for f, p in enumerate(o.data.polygons) for k in p.loop_indices
                             for v in [o.data.corner_normals[k].vector])]
    """, names=built["created"])
    ring = np.pi * 2.25 * 0.6
    for name, volume, z in (("Alzato", plan["area_m2"], [high, high + 1]), ("Anello", ring * 240 / 360, [0, 0.6]), ("Giro", ring, [0, 0.6]),
                            ("Arco", np.pi * (1.05**2 - 0.75**2) / 2 * 0.6, [2, 3.05])):
        assert seen[name][0] == pytest.approx(volume, rel=3e-3) and seen[name][1] and seen[name][2:4] == pytest.approx(z, abs=1e-3), name
        assert seen[name][4] < 0.1, name  # radians: no normal leaves its face by more than half a side of a curve, so edges are edges
    assert high - 0.4 < seen["Piano"][2] <= seen["Piano"][3] == pytest.approx(high - 0.3, abs=2e-3)
    off = [[x0, y0], [x1 + 1, y0], [x1 + 1, y1], [x0, y1]]  # a part of it has no ground
    said = live.done("build", tool="surface", arguments={"name": "Fuori", "outline": off, "over": ["1.USM2"]}, epoch="Età romana")
    assert "Fuori" in said["warnings"][0]


@linked
def test_an_oval_tower_and_tops_that_are_not_level(live):
    """Closed and where they were asked, as Blender measures them; a cut through the tower says nothing, as it leaves it closed."""
    plan, = live.done("measure", action="plan", objects=["1.USM2"])["plans"]
    high = plan["z"][1]
    wall = [[10, 0], [18, 0], [18, 1], [10, 1]]
    oval = {"axes": [3, 2.4], "azimuth": 60, "thickness": 0.6}
    steps = [{"op": "solid", "args": {"name": "Torre", "oval": {"centre": [20, 7], **oval}, "z": [0, 4]}},
             {"op": "solid", "args": {"name": "Cinta", "oval": {"centre": [4, 7], **oval}, "z": [0, 4]}},
             {"op": "solid", "args": {"name": "Spalletta", "outline": wall, "z": [0, 1], "top": {"along": [[10, 0.5, 1.0], [18, 0.5, 3.0]]}}},
             {"op": "solid", "args": {"name": "Cresta", "outline": "1.USM2", "z": [high, high + 1], "top": {"over": ["1.USM2"], "offset": 0.5}}},
             {"op": "object", "args": {"action": "create", "kind": "cube", "name": "Porta", "location": [4, 4.6, 1], "scale": [1, 2, 2], "options": {"size": 1}}},
             {"op": "mesh_edit", "args": {"op": "boolean", "objects": ["Cinta"], "other": "Porta", "mode": "difference"}}]
    built = live.done("build", tool="batch", arguments={"steps": steps}, epoch="Età romana")
    assert {*built["created"]} == {"Torre", "Cinta", "Spalletta", "Cresta"} and "warnings" not in built, built
    seen = live.user("""
        import bmesh
        out = {}
        for name in names:
            o, m = bpy.data.objects[name], bmesh.new()
            m.from_mesh(o.data)
            z = [(o.matrix_world @ v.co).z for v in m.verts]
            out[name] = [m.calc_volume(signed=True), all(e.is_manifold for e in m.edges), min(z), max(z),
                         [list((o.matrix_world @ v.co).xy) for v in m.verts]]
    """, names=built["created"])
    assert all(closed for _, closed, *_ in seen.values()), seen
    assert seen["Spalletta"][0] == pytest.approx(8 * 1 * 2.0, rel=1e-3) and seen["Spalletta"][2:4] == pytest.approx([0, 3.0], abs=1e-3)
    way = np.array([np.sin(np.radians(60)), np.cos(np.radians(60))])
    flat = np.array(seen["Torre"][4]) - (20, 7)
    h = ((3 - 2.4) / (3 + 2.4)) ** 2
    ring = np.pi * (3 + 2.4) * (1 + 3 * h / (10 + np.sqrt(4 - 3 * h))) * 0.6 - np.pi * 0.36  # perimeter x thickness, less the corners
    assert np.abs(flat @ way).max() == pytest.approx(3.0, abs=0.01) and np.abs(flat @ np.array([way[1], -way[0]])).max() == pytest.approx(2.4, abs=0.01)
    assert np.hypot(*flat.T).min() == pytest.approx(1.8, abs=0.02) and seen["Torre"][0] == pytest.approx(4 * ring, rel=5e-3)
    assert seen["Torre"][2:4] == pytest.approx([0, 4.0], abs=1e-3) and seen["Cinta"][0] < seen["Torre"][0] - 0.1  # the door is cut
    assert seen["Cresta"][3] == pytest.approx(high + 0.5, abs=0.02)


@linked
def test_a_tower_raised_on_its_own_plan(live, site):
    """Round and hollow, with a wall across it and one more stretch of wall outside, built from the proxy alone: as the remains of a
    tower come from a survey. In Blender: open rooms, closed bodies, exact volume, level tops; and the glTF of *Accetta* keeps them."""
    import shapely
    from shapely.geometry import MultiPolygon, Polygon, box

    from ppg_blender_em import recon_shapes

    k = np.radians(np.arange(72) * 5)
    outer, inner = (Polygon(np.column_stack([1.3 * np.cos(k), np.sin(k)]) * r + (6, 4)) for r in (3.0, 2.3))  # oval
    tower = outer.difference(inner).union(box(5.8, 1.5, 6.2, 6.5))
    plan = MultiPolygon([tower, box(12, 1, 12.6, 4)])
    _remains(live, site, plan, 0.9)

    told, = live.done("measure", action="plan", objects=["1.USM2"])["plans"]
    assert [len(p.get("holes", ())) for p in told["parts"]] == [2, 0] and told["area_m2"] == pytest.approx(plan.area, abs=2e-3)
    live.done("build", tool="solid", arguments={"name": "Torre", "outline": "1.USM2", "z": [0.9, 5.4]}, epoch="Età romana")
    volume, closed, bodies, tops, sharp = live.user("""
        import bmesh
        from mathutils import Vector
        o, m = bpy.data.objects["Torre"], bmesh.new()
        m.from_mesh(o.data)
        left, bodies = {*m.verts}, 0
        while left:
            todo, bodies = [left.pop()], bodies + 1
            while todo:
                for e in todo.pop().link_edges:
                    for w in e.verts:
                        if w in left:
                            left.discard(w)
                            todo.append(w)
        tops = sorted({round((o.matrix_world @ v.co).z, 4) for v in m.verts})
        level = [p for p in o.data.polygons if abs(p.normal.z) > 0.5]
        sharp = max(Vector(o.data.corner_normals[k].vector).angle(Vector((0, 0, 1 if p.normal.z > 0 else -1))) for p in level for k in p.loop_indices)
        out = [m.calc_volume(signed=True), all(e.is_contiguous for e in m.edges), bodies, tops, sharp]
    """)
    assert volume == pytest.approx(4.5 * plan.area, rel=2e-3) and closed and bodies == 2 and tops == [0.9, 5.4] and sharp < 0.01
    inside = live.user("""
        from mathutils import Vector
        o = bpy.data.objects["Torre"]
        out = [o.ray_cast(o.matrix_world.inverted() @ Vector((x, y, 9)), Vector((0, 0, -1)))[0] for x, y in points]
    """, points=[[4.5, 4], [7.5, 4], [6, 4], [6, 1.2], [10.5, 4], [12.3, 2]])
    assert inside == [False, False, True, True, False, True]  # two rooms, the wall across, the ring, nothing between, the stretch outside

    path = site.folders.base / "torre.glb"
    vertices, faces = inbox.world_of(path, live.export(["Torre"], path))
    measured = inbox.measure(vertices, faces)
    assert measured["volume_m3"] == pytest.approx(4.5 * plan.area, rel=2e-3)
    assert shapely.area(recon_shapes.footprint(vertices - vertices.min(0), faces)) == pytest.approx(plan.area, rel=2e-3)


@linked
def test_a_rough_plan_made_regular_and_the_rooms_that_are_filled(live, site):
    """The mark of a regular plan goes and comes back through the server, and the rooms closed by a proposal are seen by its rays."""
    from shapely.geometry import box
    from test_recon_regular import TOWER, rough

    _remains(live, site, rough(TOWER, 0.025), 1.5)
    built = live.done("build", tool="solid", arguments={"name": "Torre", "outline": "1.USM2", "z": [1.5, 4.5]}, epoch="Età romana")
    assert "regolarizzata" in built["notes"][0] and live.objects()["Torre"]["props"]["ppg_regular"]
    call = dict(name="Alzato", completes=["1.USM2"], method="pianta dei resti")
    said = live.done("recon_propose", **call)
    assert said["measures"]["volume_m3"] == pytest.approx(3 * TOWER.area, rel=0.015) and len(said["regular"]) == 1
    assert said["regular"][0]["made"] and 0.02 < said["regular"][0]["greatest_m"] < 0.1
    assert not any("iempie" in w for w in said["warnings"])
    live.done("build", tool="solid", arguments={"name": "Blocco", "outline": [list(p) for p in box(-6, -5, 6, 5).exterior.coords[:4]], "z": [1.5, 4.5]}, epoch="Età romana")
    assert "riempie 2 vani della pianta di 1.USM2" in live.run("recon_propose", {**call, "objects": ["Blocco"]})["error"]
    assert any("Riempie 2 vani" in w for w in live.done("recon_propose", **call, objects=["Blocco"])["warnings"])


@linked
def test_a_recess_stays_and_is_said(live, site):
    """What a regular shape would take away, kept with its mark through the server."""
    from shapely.geometry import box
    from test_recon_regular import rough

    _remains(live, site, rough(box(0, 0, 8, 1).difference(box(3, 0.7, 4, 1)), 0.015, seed=0), 1.5)
    built = live.done("build", tool="solid", arguments={"name": "Muro", "outline": "1.USM2", "z": [1.5, 4.5]}, epoch="Età romana")
    assert "lato nord" in built["notes"][0] and "rientranza" in built["notes"][0]
    said = live.done("recon_propose", name="Alzato", completes=["1.USM2"], method="pianta dei resti")
    assert said["measures"]["volume_m3"] == pytest.approx(3 * 7.7, rel=0.02)
    assert not said["regular"][0]["made"] and said["regular"][0]["place"]["side"] == "n" and said["regular"][0]["greatest_m"] > 0.25


def _remains(live, site, plan, high) -> None:
    """1.USM2 becomes a wall on this ``plan``, from 0 to ``high``: in Blender, and in its file."""
    from ppg_blender_em import recon_shapes

    v, f = recon_shapes.prism(plan, 0.0, high)
    live.user("""
        o = bpy.data.objects["1.USM2"]
        mesh = bpy.data.meshes.new("torre")
        mesh.from_pydata(verts, [], faces)
        o.data = mesh
        o.matrix_world = __import__("mathutils").Matrix()
    """, verts=v, faces=f)
    scene_file = live.user("out = bpy.data.objects['1.USM2']['ppg_file']")
    triangles = [[a, b, c] for face in f for a, b, c in _fan(np.asarray(v), face)]
    scene.write_proxy_glb(site.folders.base / scene_file, "1.USM2", np.asarray(v), np.asarray(triangles), (0, 0, 0))


def _fan(v, face):
    """The triangles of a face: of a convex one, or of the caps the plugin makes."""
    from shapely import constrained_delaunay_triangles, get_coordinates, get_parts
    from shapely.geometry import Polygon

    if len(face) == 3:
        return [face]
    if len(face) == 4 and len({*v[face][:, 2]}) > 1:
        return [[face[0], face[1], face[2]], [face[0], face[2], face[3]]]
    at = {tuple(v[k][:2]): k for k in face}
    return [[at[tuple(p)] for p in get_coordinates(t)[:3]] for t in get_parts(constrained_delaunay_triangles(Polygon(v[face][:, :2])))]


@linked
def test_given_up_while_blender_is_busy(live, site):
    """*Annulla* does not wait for a Blender that does not answer, and the link goes on after it."""
    from ppg_blender_em.recon_guard import Refused

    live.done("build", tool="batch", arguments={"steps": [_cube("Muro")]}, epoch="Età romana")
    busy = threading.Thread(target=lambda: live.user("import time; time.sleep(6)"))
    busy.start()
    time.sleep(1.0)
    started = time.monotonic()

    def check():
        if time.monotonic() - started > 1.0:
            raise Refused("given up")

    with pytest.raises(Refused, match="given up"):
        live.export(["Muro"], site.folders.base / "x.glb", check)
    assert time.monotonic() - started < 3.0
    busy.join()
    assert live.export(["Muro"], site.folders.base / "x.glb") == site.export()["shift"]


@linked
def test_the_link_from_the_start_to_the_end(site, tmp_path, monkeypatch):
    """The server started after Blender; killed, and started again; the program closed, with Blender left open; Blender killed."""
    from ppg_blender_em import recon_link, server

    server._into_blender(BMCP, EXE, lambda *a: None)
    monkeypatch.setattr(recon_link.server, "binary", lambda data_dir: BMCP)
    opened, link = Studio(EXE, site.manifest, tmp_path, window=True), recon_link.Link(lambda: tmp_path)

    def until(state):
        end = time.monotonic() + recon_link.WAIT
        while link.state != state:
            assert time.monotonic() < end and (state == recon_link.FAILED or link.state != recon_link.FAILED), (link.state, link.error, opened.log())
            link.check()
            time.sleep(0.1)

    try:
        link.follow(opened.process, site.folders)
        until(recon_link.READY)
        # while Blender is open with the extension, it cannot be installed again, and the reason is said
        with pytest.raises(RuntimeError, match="Close it first"):
            server._into_blender(BMCP, EXE, lambda *a: None)
        first = link.client._process
        first.kill()
        until(recon_link.FAILED)
        assert link.blender_open() and "interrotto" in link.error
        link.start()
        until(recon_link.READY)
        second = link.client._process
        link.close()
        assert second.poll() is not None and opened.process.poll() is None  # the server goes, Blender stays
        link.follow(opened.process, site.folders)
        until(recon_link.READY)
        third = link.client._process
        opened.process.kill()
        opened.process.wait()
        until(recon_link.FAILED)
        assert "chiuso" in link.error and third.wait(10) is not None
    finally:
        link.close()
        opened.close()
