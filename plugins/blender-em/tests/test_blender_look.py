"""The two looks of the hypotheses in a real Blender, in the background (see :mod:`studio`): put on and taken off without a trace,
where the courses lie, and that a metre is a metre. ::

    PPG_TEST_BLENDER=/path/to/blender pytest -q tests/test_blender_look.py
"""
from __future__ import annotations

import json
import re
from itertools import count
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import walls
from studio import NO_BLENDER, Studio, blender_program, isolate
from test_recon import given, site

from ppg_blender_em import emjson, inbox, recon, recon_aspect, scene

EXE = blender_program()
pytestmark = [pytest.mark.blender, pytest.mark.skipif(EXE is None, reason=NO_BLENDER)]
TEXEL = 0.005

# what there is to find again as it was: of each object its slots, its properties and attributes, its signature; the materials, the images
STATE = """import os
def state():
    look = live["LOOKS"]
    out = {o.name: [[(s.link, s.material and s.material.name) for s in o.material_slots], [m and m.name for m in o.data.materials],
                    sorted(o.keys()), sorted(o.data.keys()), sorted((a.name, a.domain, a.data_type) for a in o.data.attributes),
                    live["mesh_signature"](o), [p.material_index for p in o.data.polygons]] for o in bpy.context.scene.objects if o.type == "MESH"}
    return {**out, "materials": sorted(m.name for m in bpy.data.materials), "images": sorted(i.name for i in bpy.data.images)}
def worn(name):
    return [s.material and s.material.name for s in bpy.data.objects[name].material_slots]
def material(name, made=False):
    m = bpy.data.materials.new(name)
    if made:
        m["ppg_made"] = name
    return m
"""


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return tmp_path_factory.mktemp("look")


@pytest.fixture
def dig(tmp_path, monkeypatch):
    """USM 2 with a textured model; :func:`hypothesis` in Blender and in the ledger; the manifest written by the program."""
    isolate(tmp_path, monkeypatch.setenv)
    em = site(tmp_path, units=(("1", "USM", "2"), ("1", "US", "13")))
    chunk = walls.flat(tmp_path, walls.masonry(4, 2, TEXEL, jitter=0), 4, 2)
    chunk.meta["proxies"][0]["sito"] = "Prova"
    folders = scene.project_folders(emjson=em)
    scene.export_project(chunk, folders, emjson.load(em), survey=False)
    studio = Studio(EXE, folders.base / scene.MANIFEST, tmp_path)

    def propose(*objects, **more):
        more = {"completes": [{"id": "n2", "name": "1.USM2"}], "epoch": {"id": "e2", "name": "Fase II"}, "objects": list(objects), **more}
        return recon.Ledger(folders).get(recon.propose(given(**more), emjson.load(em), folders)["id"])

    def show(on, proposal=None, look=None):
        if look is not None:
            recon_aspect.set_look(folders, proposal.id, look)
        recon_aspect.set_aspect(folders, "realistic" if on else "hypothesis")
        return recon_aspect.update(chunk, folders, emjson.load(em))

    def run(code, **values):
        return studio.user(STATE + "\n" + code, **values)

    yield SimpleNamespace(chunk=chunk, folders=folders, em=em, studio=studio, propose=propose, show=show, run=run, tmp=tmp_path)
    studio.close()


SCENE = """
plain = make("Muro", (4, .6, 1), (2, .3, 2.5))
made = make("Dipinto", (1, .6, 1), (6, .3, .5)); made.data.materials.append(material("Pietra", True))
mine = make("Mio", (1, .6, 1), (8, .3, .5)); mine.data.materials.append(material("Della utente"))
both = make("Misto", (1, .6, 1), (10, .3, .5)); both.data.materials.append(bpy.data.materials["Pietra"]); both.data.materials.append(bpy.data.materials["Della utente"])
for k, p in enumerate(both.data.polygons): p.material_index = k % 2
own = make("Dello oggetto", (1, .6, 1), (12, .3, .5)); own.data.materials.append(None); own.material_slots[0].link = "OBJECT"; own.material_slots[0].material = bpy.data.materials["Pietra"]
other = make("Altro", (1, .6, 1), (14, .3, .5))
bpy.data.materials["Pietra"].use_fake_user = True
push("the scene")
out = state()
"""
OBJECTS = ("Muro", "Dipinto", "Mio", "Misto", "Dello oggetto")


def test_there_and_back_leaves_everything_as_it_was(dig):
    before = dig.run(SCENE)
    p = dig.propose(*OBJECTS)
    for look in ("", *recon_aspect.PALETTE):
        dig.show(True, p, look)
        on = dig.run("out = {n: worn(n) for n in names} | {'state': state()}", names=[*OBJECTS, "Altro"])
        name = "PPG aspetto " + (recon_aspect.name_of(look or "unit:n2", emjson.load(dig.em)))
        assert on["Muro"] == on["Dipinto"] == on["Dello oggetto"] == [name]
        assert on["Mio"] == ["Della utente"] and on["Misto"] == [name, "Della utente"] and on["Altro"] == []
        assert {k: v[5] for k, v in on["state"].items() if k in OBJECTS} == {k: v[5] for k, v in before.items() if k in OBJECTS}  # the shape
        assert on["state"]["Altro"] == before["Altro"]
    dig.show(False)
    assert dig.run("out = state()") == before


def test_the_change_is_one_step_of_undo_and_stays_undone(dig):
    before = dig.run(SCENE)
    dig.propose(*OBJECTS)
    dig.show(True)
    assert dig.run("out = worn('Muro')") == ["PPG aspetto Come 1.USM2"]
    assert dig.run("undo(); out = state()") == before
    assert dig.run("out = state()") == before  # the live link looked again, and left it so
    assert dig.run("undo(redo=True); out = worn('Muro')") == ["PPG aspetto Come 1.USM2"]
    dig.run("undo()")
    dig.show(False)
    assert dig.run("out = state()") == before
    dig.show(True)
    assert dig.run("out = worn('Muro')") == ["PPG aspetto Come 1.USM2"]


def test_what_is_looked_after_takes_no_step_of_undo(dig):
    """A shape changed while the look is on has its courses laid again; one Ctrl+Z takes back the change of the user, no more."""
    dig.run(SCENE)
    dig.propose(*OBJECTS)
    dig.show(True)
    dig.run("o = bpy.data.objects['Muro']; out = None")
    key = "bpy.data.objects['Muro'].data['ppg_look_key']"
    first = dig.run(f"out = {key}")
    dig.run("bpy.data.objects['Muro'].data.vertices[7].co.z += .5; push('mine')")
    dig.run("pass")  # it stands still from one look to the next
    assert dig.run(f"out = {key}") != first
    top = "max(v.co.z for v in bpy.data.objects['Muro'].data.vertices)"
    assert dig.run(f"undo(); out = {top}") == pytest.approx(0.5)
    assert dig.run(f"out = [{key}, worn('Muro')]") == [first, ["PPG aspetto Come 1.USM2"]]


def test_a_shape_that_is_being_moved_is_laid_again_when_it_stands(dig):
    dig.run("make('Muro', (4, .6, 1))")
    dig.propose("Muro")
    dig.show(True)
    dig.run("""live["LAID"], laid = [], live["LOOKS"].look_map.laid
live["LOOKS"].look_map.laid = lambda *a: live["LAID"].append(1) or laid(*a)""")
    move = "bpy.data.objects['Muro'].location.x += .5; out = len(live['LAID'])"
    assert [dig.run(move) for _ in range(4)] == [0, 0, 0, 0]  # at every look it was elsewhere
    assert dig.run("out = len(live['LAID'])") == 0 and dig.run("out = len(live['LAID'])") == 1 and dig.run("out = len(live['LAID'])") == 1


def test_a_rough_wall_does_not_stop_blender(dig):
    """59 160 faces with three centimetres of noise, and 16 000 loose leaves: seconds, and only the first time."""
    out = dig.run("""import time, numpy as np
def mesh(name, co, faces):
    m = bpy.data.meshes.new(name); m.from_pydata(co.tolist(), [], faces.tolist()); o = bpy.data.objects.new(name, m)
    c = bpy.data.collections.get("PPG Ricostruzioni") or bpy.data.collections.new("PPG Ricostruzioni")
    if c.name not in bpy.context.scene.collection.children: bpy.context.scene.collection.children.link(c)
    c.objects.link(o)
x, z = np.meshgrid(np.arange(291) * .05, np.arange(205) * .05); i = np.arange(x.size).reshape(x.shape); rng = np.random.default_rng(1)
mesh("Ruvido", np.column_stack([x.ravel(), rng.normal(0, .03, x.size), z.ravel()]), np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4))
p = rng.uniform(0, 6, (16000, 1, 3)) + rng.normal(0, .2, (16000, 4, 3)); mesh("Foglie", p.reshape(-1, 3), np.arange(64000).reshape(-1, 4))
plain = live["put_look"]
live["TOOK"] = []
def timed(scene):
    t = time.perf_counter(); said = plain(scene); live["TOOK"].append(time.perf_counter() - t); return said
live["put_look"] = timed""")
    assert out is None
    dig.propose("Ruvido", "Foglie")
    dig.show(True)
    took = dig.run("out = live['TOOK']")
    assert max(took) < 4 and dig.run("out = worn('Ruvido') + worn('Foglie')") == ["PPG aspetto Come 1.USM2"] * 2
    assert dig.run("out = live['TOOK'][-1]") < 0.3


def test_the_copy_of_the_program_and_the_copies_of_the_user(dig):
    dig.run(SCENE)
    p = dig.propose("Muro")
    recon.accept(p, emjson.load(dig.em), dig.folders)
    node = recon.Ledger(dig.folders).get(p.id).node_id
    dig.run("""c = make("1.USVs1", (4, .6, 1), (2, .3, 2.5)); c["ppg_kind"] = "proxy"; c["ppg_node_id"] = node
d = bpy.data.objects["Muro"].copy(); d.name = "Muro.001"; bpy.data.collections["PPG Ricostruzioni"].objects.link(d); d["ppg_proposal"] = key""", node=node, key=p.id)
    dig.show(True)
    assert dig.run("out = [worn(n) for n in ('Muro', 'Muro.001', '1.USVs1', 'Altro')]") == [["PPG aspetto Come 1.USM2"]] * 3 + [[]]
    dig.show(False)
    assert dig.run("out = [worn(n) for n in ('Muro', 'Muro.001', '1.USVs1')]") == [[]] * 3


def test_a_material_the_assistant_gives_meanwhile_is_there_after(dig):
    dig.run(SCENE)
    dig.propose("Muro", "Dipinto")
    dig.show(True)
    dig.run("for n in ('Muro', 'Dipinto'): bpy.data.objects[n].material_slots[0].material = bpy.data.materials.get('Calce') or material('Calce', True)")
    assert dig.run("out = worn('Muro') + worn('Dipinto')") == ["PPG aspetto Come 1.USM2"] * 2
    dig.show(False)
    assert dig.run("out = [worn('Muro'), worn('Dipinto'), [s.link for s in bpy.data.objects['Muro'].material_slots]]") == [["Calce"], ["Calce"], ["DATA"]]


SLOTS = """make('Muro', (4, .6, 1)); o = bpy.data.objects['Muro']
for k in range(4):
    o.data.materials.append(material('m%d' % k, True))
for k, s in enumerate(o.material_slots):
    s.link = 'OBJECT' if k else 'DATA'
    s.material = material('o%d' % k, True) if k else s.material"""
WORN = "out = [(s.link, s.material and s.material.name) for s in bpy.data.objects['Muro'].material_slots]"


@pytest.mark.parametrize("empty", [False, True], ids=["in the mesh too", "empty in the mesh"])
@pytest.mark.parametrize("gone", [0, 1, 3])
def test_a_slot_the_user_removes_meanwhile_takes_only_its_own_material(dig, gone, empty):
    dig.run(SLOTS)
    if empty:
        dig.run("for k in (1, 2, 3): bpy.data.objects['Muro'].data.materials[k] = None")
    before = dig.run(WORN)
    dig.propose("Muro")
    dig.show(True)
    assert {name for _, name in dig.run(WORN)} == {"PPG aspetto Come 1.USM2"}
    dig.run(f"o = bpy.data.objects['Muro']; bpy.context.view_layer.objects.active = o; o.active_material_index = {gone}; bpy.ops.object.material_slot_remove()")
    dig.show(False)
    assert dig.run(WORN) == before[:gone] + before[gone + 1:]
    mesh = [None if empty and k else f"m{k}" for k in range(4)]
    assert dig.run("out = [m and m.name for m in bpy.data.objects['Muro'].data.materials]") == mesh[:gone] + mesh[gone + 1:]
    assert not [k for k in dig.run("out = list(bpy.data.objects['Muro'].keys())") if "look" in k]


def test_a_slot_added_or_moved_meanwhile(dig):
    dig.run(SLOTS)
    before = dig.run(WORN)
    dig.propose("Muro")
    dig.show(True)
    ops = "o = bpy.data.objects['Muro']; bpy.context.view_layer.objects.active = o; "
    dig.run(ops + "o.active_material_index = 3; bpy.ops.object.material_slot_add(); o.data.materials[4] = material('nuovo')")
    dig.run(ops + "o.active_material_index = 2; bpy.ops.object.material_slot_move(direction='UP')")
    dig.show(False)
    said = dig.run(WORN)
    assert said[:4] == [before[0], before[2], before[1], before[3]] and said[4][1] == "nuovo"


def test_one_that_fails_does_not_stop_the_others(dig):
    """Whatever goes wrong with an object - its materials or its map - is said once, and it stays a hypothesis."""
    dig.run("make('Muro', (4, .6, 1)); make('Altro', (4, .6, 1))")
    dig.propose("Muro", "Altro")
    for what in ("lay", "dress"):
        dig.run(f"""plain = live["PLAIN"] = live["LOOKS"].{what}
def broken(obj, *a):
    if obj.name == 'Altro':
        raise RuntimeError('rotto {what}')
    return plain(obj, *a)
live["LOOKS"].{what} = broken""")
        dig.show(True)
        dig.run("pass")
        assert dig.run("out = [worn('Muro'), worn('Altro')]") == [["PPG aspetto Come 1.USM2"], []]
        assert dig.run(f"out = sum('rotto {what}' in x for x in live['STATE']['log'])") == 1
        dig.run(f"live['LOOKS'].{what} = live['PLAIN']")
        dig.show(False)


def test_modules_that_do_not_load_do_not_stop_the_link(dig):
    folder = dig.tmp / "rotto"
    folder.mkdir()
    (folder / "look_map.py").write_text("")
    (folder / "blender_look.py").write_text("import modulo_che_non_esiste")
    out = dig.run("live['__file__'], was = F, live.get('__file__'); out = [live['_beside']('look_map', 'blender_look') is None, live['STATE']['log'][-1]]; live['__file__'] = was", F=str(folder / "blender_live.py"))
    assert out[0] and "modulo_che_non_esiste" in out[1]


def test_a_tile_that_is_no_picture_is_said(dig):
    dig.run("make('Muro', (4, .6, 1))")
    dig.propose("Muro")
    dig.show(True)
    tile = dig.folders.base / scene.read_manifest(dig.folders.base)["looks"]["materials"]["unit:n2"]["file"]
    dig.show(False)
    assert dig.run("out = worn('Muro')") == []
    tile.write_bytes(b"not a picture")
    dig.show(True)
    assert dig.run("out = worn('Muro')") == [] and any(tile.name in x for x in dig.run("out = live['STATE']['log']"))


@pytest.mark.parametrize("first", [True, False])
def test_in_a_saved_scene_the_tile_is_named_from_the_folder_of_the_scene(dig, first):
    """Where the project is on the computer of who made the scene stays out of the file: the look put on before the first time it is
    saved, or after."""
    dig.run("make('Muro', (4, .6, 1))")
    dig.propose("Muro")
    dig.show(first)
    blend = dig.tmp / "Prova scena.blend"
    dig.run("bpy.ops.wm.save_as_mainfile(filepath=F, compress=False)", F=str(blend))
    dig.show(True)
    paths = dig.run("out = [[i.filepath, os.path.isfile(bpy.path.abspath(i.filepath)), i.size[0]] for i in bpy.data.images if i.get('ppg')]")
    assert len(paths) == 2 and all(p.startswith("//") and there and wide for p, there, wide in paths)
    dig.run("bpy.ops.wm.save_mainfile(compress=False)")
    written = blend.read_bytes()
    assert b"looks" in written and str(dig.folders.base / "looks").encode() not in written
    dig.run("pass")
    assert dig.run("out = len([m for m in bpy.data.materials if 'aspetto' in m.name])") == 1


def test_saved_opened_again_and_taken_off(dig):
    before = dig.run(SCENE)
    dig.propose(*OBJECTS)
    dig.show(True)
    dig.run("bpy.ops.wm.save_as_mainfile(filepath=path)", path=str(dig.tmp / "scena.blend"))
    dig.studio.close()
    again = Studio(EXE, dig.folders.base / scene.MANIFEST, dig.tmp, blend=dig.tmp / "scena.blend")
    try:
        assert again.user(STATE + "out = worn('Muro')") == ["PPG aspetto Come 1.USM2"]
        dig.show(False)
        after = again.user(STATE + "out = state()")
        assert {k: after[k] for k in OBJECTS} == {k: before[k] for k in OBJECTS} and not [m for m in after["materials"] if "aspetto" in m]
    finally:
        again.close()


@pytest.mark.parametrize("gone", ["file", "height"])
def test_without_its_tile_it_stays_a_hypothesis_and_the_log_says_why(dig, gone):
    before = dig.run(SCENE)
    dig.propose(*OBJECTS)
    dig.show(True)
    path = dig.folders.base / scene.read_manifest(dig.folders.base)["looks"]["materials"]["unit:n2"][gone]
    path.unlink()
    said = dig.run("out = [state(), live['STATE']['log']]")
    assert said[0] == before and sum(path.name in line for line in said[1]) == 1


def test_the_context_has_its_materials_in_both(dig):
    dig.run("""for n in ("Palma", "Falaj"):
    o = make(n, (1, 1, 1), (20, 0, 0), "PPG Contesto ambientale"); o["illustrative"] = True""")
    recon_aspect.set_context(dig.folders, {"Palma": "palm", "Falaj": "water"})
    dig.show(False)
    muted = dig.run("out = worn('Palma') + worn('Falaj')")
    dig.show(True)
    full = dig.run("out = worn('Palma') + worn('Falaj')")
    assert full == ["PPG aspetto Foglie di palma", "PPG aspetto Acqua"] and muted == [f"{n} (tenue)" for n in full]


def test_what_goes_back_to_the_program_is_the_same_byte_for_byte(dig, monkeypatch):
    """The whole way of an accepted hypothesis with one look and with the other: the files Blender sends, what the program makes
    of them - the solid, its volume, area and heights - and the IFC of the proxies."""
    import ifcopenshell.guid
    from pyarchinit_photogrammetry.bim import ifc, project

    dig.run(SCENE)
    walls_ = dig.propose("Muro"), dig.propose("Dipinto")
    for p in walls_:
        recon.accept(p, emjson.load(dig.em), dig.folders)
    start = json.dumps(dig.chunk.meta, default=str)

    def way() -> dict:
        out = {}
        dig.run("live['send']([bpy.data.objects[n] for n in ('Muro', 'Dipinto')], path, bpy.context.scene)", path=str(dig.folders.base / scene.MANIFEST))
        for f in inbox.pending(dig.folders):
            said = {k: v for k, v in json.loads(f.read_text("utf-8")).items() if k != "sent"}
            out[f.name], out[f.stem + ".glb"] = said, f.with_suffix(".glb").read_bytes()
        dig.chunk.meta.clear()
        dig.chunk.meta.update(json.loads(start))
        report = inbox.take(dig.chunk, dig.folders, emjson.load(dig.em))
        assert len(report["taken"]) == 2 and not report["errors"], report
        out["entries"] = [e for e in dig.chunk.meta["proxies"] if e["name"] in report["taken"]]
        assert all(e["volume_m3"] > 0.5 for e in out["entries"])
        for e in out["entries"]:
            path = dig.chunk.data_dir / e["file"]
            out[e["name"]] = path.read_bytes()
        drawn = count()  # the program draws ids at random for what is inside an element
        monkeypatch.setattr(ifcopenshell.guid, "new", lambda: ifcopenshell.guid.compress(f"{next(drawn):032x}"))
        path = ifc.export_proxies_ifc(project._chunk_proxies(dig.chunk), dig.tmp / "prova.ifc")
        out["ifc"] = re.sub(rb"(FILE_NAME\([^\n]*|IFCOWNERHISTORY\([^\n]*)", b"", path.read_bytes())  # the hour is in these
        for e in out["entries"]:
            (dig.chunk.data_dir / e["file"]).unlink()
        return out

    before = way()
    assert before["ifc"].count(b"IFCGEOGRAPHICELEMENT(") == 2
    assert way() == before  # the same twice, else there is nothing to compare
    dig.show(True)
    assert dig.run("out = worn('Muro') + worn('Dipinto')") == ["PPG aspetto Come 1.USM2"] * 2
    on = way()
    for key in {*before, *on}:
        assert on[key] == before[key], key


RENDER = """
import math
from mathutils import Vector
scene = bpy.context.scene
for o in scene.objects: o.hide_render = o.name not in show
cam = bpy.data.objects.new("c", bpy.data.cameras.new("c")); scene.collection.objects.link(cam); scene.camera = cam
cam.data.type, cam.data.ortho_scale = "ORTHO", wide
a = math.radians(turn); away = Vector((math.sin(a), -math.cos(a), 0)); cam.location = Vector(at) + away * 20
cam.rotation_euler = away.to_track_quat("Z", "Y").to_euler()
sun = bpy.data.objects.new("s", bpy.data.lights.new("s", "SUN")); sun.data.energy = 3; scene.collection.objects.link(sun); sun.rotation_euler = (math.radians(50), 0, a + .4)
try:
    scene.render.engine = engine
except TypeError:  # its name in Blender 4.2 to 4.5
    scene.render.engine = "BLENDER_EEVEE_NEXT"
if engine == "CYCLES": scene.cycles.samples, scene.cycles.device = 16, "CPU"
scene.view_settings.view_transform = "Standard"
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = size
scene.render.image_settings.file_format, scene.render.filepath = "PNG", path
bpy.ops.render.render(write_still=True)
for o in (cam, sun): bpy.data.objects.remove(o)
"""


@pytest.mark.parametrize("engine", ["BLENDER_EEVEE", "CYCLES"])
def test_a_metre_is_a_metre(dig, engine):
    """Walls at 37 degrees, one of them scaled and not applied, and a round tower, seen straight on: the courses and the stones are
    as high and as wide as on the wall that was photographed, within 2 %."""
    dig.run("""import math
a = make("Dritto", (6, .6, 3), (0, 0, 1.5)); a.rotation_euler.z = math.radians(37)
b = make("Scalato", (1, 1, 1), (0, 20, 1.5)); b.scale = (6, .6, 3); b.rotation_euler.z = math.radians(37)
bpy.ops.mesh.primitive_cylinder_add(vertices=72, radius=4, depth=3, location=(0, 40, 1.5)); c = bpy.context.object; c.name = "Tondo"
for k in list(c.users_collection): k.objects.unlink(c)
bpy.data.collections["PPG Ricostruzioni"].objects.link(c)""")
    dig.propose("Dritto", "Scalato", "Tondo")
    dig.show(True)
    mpp = 5 / 1250
    for name, y, turn in (("Dritto", 0, 37), ("Scalato", 20, 37), ("Tondo", 40, 0)):
        path = dig.tmp / f"{name}.png"
        dig.run(RENDER, show=[name], wide=5, turn=turn, at=[0, y, 1.5], engine=engine, size=[1250, 700, 100], path=str(path))
        image = cv2.imread(str(path))[..., ::-1]
        assert walls.period(image, mpp, walls.COURSE, 0, times=4, within=0.08) == pytest.approx(walls.COURSE, rel=0.02), name
        if name == "Tondo":
            image = image[:, 500:750]  # there the wall is seen straight on
            assert walls.period(image, mpp, walls.STONE, 1, within=0.2) == pytest.approx(walls.STONE, rel=0.06)
        else:
            assert walls.period(image, mpp, walls.STONE, 1, times=3, within=0.08) == pytest.approx(walls.STONE, rel=0.02), name


def test_the_courses_go_on_from_those_of_the_remains(dig):
    """The joints of the wall stand at whole quarters of a metre: those of what is built on it too."""
    dig.run("make('Sopra', (4, .6, 3), (0, 0, 3.5))")
    dig.propose("Sopra")
    dig.show(True)
    low = scene.read_manifest(dig.folders.base)["shift"][2] - walls.ORIGIN[2]
    path = dig.tmp / "s.png"
    dig.run(RENDER, show=["Sopra"], wide=3.5, turn=0, at=[0, 0, 3.5], engine="BLENDER_EEVEE", size=[1000, 700, 100], path=str(path))
    g, mpp = walls.grey(cv2.imread(str(path))[..., ::-1]).mean(1), 3.5 / 1000
    z = 3.5 + low + (350 - np.arange(700) - 0.5) * mpp
    rows = [g[((z % walls.COURSE) // 0.0125).astype(int) == k].mean() for k in range(20)]
    joint = (int(np.argmin(rows)) + 0.5) * 0.0125
    assert min(joint, walls.COURSE - joint) < 0.03


def test_the_views_show_materials_and_go_back(dig):
    dig.run("make('Muro')")
    dig.propose("Muro")
    kind = "out = [a.spaces.active.shading.type for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type == 'VIEW_3D']"
    before = dig.run(kind)
    dig.show(True)
    assert before and set(dig.run(kind)) == {"MATERIAL"}
    dig.show(False)
    assert dig.run(kind) == before


def test_the_views_of_a_file_saved_with_the_look_on_go_back(dig):
    """Saved in *Realistico* and opened again: which views were switched is on their screen, so *Ipotesi* puts them back to solid."""
    dig.run("make('Muro')")
    dig.propose("Muro")
    kind = "out = [a.spaces.active.shading.type for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type == 'VIEW_3D']"
    before = dig.run(kind)
    dig.show(True)
    dig.run("bpy.ops.wm.save_as_mainfile(filepath=path)", path=str(dig.tmp / "viste.blend"))
    dig.studio.close()
    again = Studio(EXE, dig.folders.base / scene.MANIFEST, dig.tmp, blend=dig.tmp / "viste.blend")
    try:
        assert before and set(again.user(kind)) == {"MATERIAL"}
        dig.show(False)
        assert again.user(kind) == before
    finally:
        again.close()


@pytest.mark.parametrize("color", ["#C9733C", "#8C6A4F", "#4F7FBF"])
def test_what_is_reconstructed_is_told_from_the_remains(dig, color):
    """Also when the colour of the hypothesis is that of the stone: the same wall with the photograph and as a hypothesis, in the
    same light, differ by more than an eye needs (5 in CIE 1976) and less than would make another masonry of it. The light is such that
    the picture holds both: in more, the paler one would have its red cut at white (with the *Standard* view) and turn towards yellow,
    which is of the picture and not of the material."""
    dig.run("make('Muro', (4, .6, 2), (0, 0, 1)); make('Resti', (4, .6, 2), (0, 9, 1), 'Rilievo')")
    dig.propose("Muro")
    dig.show(True)
    path = dig.folders.base / scene.MANIFEST
    manifest = json.loads(path.read_text("utf-8"))
    manifest["looks"]["proposals"][0]["color"] = color
    manifest["revision"] += 1
    path.write_text(json.dumps(manifest), encoding="utf-8")
    picture = dig.folders.base / manifest["looks"]["materials"]["unit:n2"]["file"]
    dig.run("""m = material("Foto"); m.use_nodes = True; t = m.node_tree; i = t.nodes.new("ShaderNodeTexImage"); i.image = bpy.data.images.load(path)
t.links.new(i.outputs[0], t.nodes["Principled BSDF"].inputs["Base Color"]); t.nodes["Principled BSDF"].inputs["Roughness"].default_value = .92
t.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = .15
o = bpy.data.objects["Resti"]; o.data.materials.append(m); u = o.data.uv_layers.new(name="u")
for l in o.data.loops:
    co = o.data.vertices[l.vertex_index].co; u.data[l.index].uv = (co.x / 6, co.z / 4)""", path=str(picture))
    dig.run("bpy.context.scene.view_settings.exposure = -1")
    lab = []
    for name, y in (("Muro", 0), ("Resti", 9)):
        out = dig.tmp / f"{name}.png"
        dig.run(RENDER, show=[name], wide=3.2, turn=0, at=[0, y, 1], engine="BLENDER_EEVEE", size=[800, 450, 100], path=str(out))
        seen = cv2.imread(str(out))[..., :3]
        assert (seen.max(2) >= 254).mean() < 0.03, name  # nothing cut at white
        lab.append(cv2.cvtColor(seen.astype(np.float32) / 255, cv2.COLOR_BGR2LAB).reshape(-1, 3).mean(0))
    assert 5 < np.linalg.norm(lab[0] - lab[1]) < 20, lab
    (l1, a1, b1), (l0, a0, b0) = lab
    turned = (np.degrees(np.arctan2(b1, a1) - np.arctan2(b0, a0)) + 180) % 360 - 180
    assert abs(turned) < 5 and np.hypot(a1, b1) < np.hypot(a0, b0) and l1 > l0, (turned, lab)  # paler, less saturated, of the same hue
