"""What *Realistico* does round the reconstructions, in a real Blender in the background (see :mod:`studio`): the proxies of the units that
the photographic model shows are hidden, and a scene without light has that of a day; with *Ipotesi* everything is as the user had it. ::

    PPG_TEST_BLENDER=/path/to/blender pytest -q tests/test_blender_day.py
"""
from __future__ import annotations

import colorsys
import os
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import trimesh
import walls
from studio import NO_BLENDER, Studio, blender_program, isolate
from test_recon import given, site

from ppg_blender_em import emjson, inbox, recon, recon_aspect, scene

EXE = blender_program()
pytestmark = [pytest.mark.blender, pytest.mark.skipif(EXE is None, reason=NO_BLENDER)]

# every eye and every light of the scene; what there is
STATE = """
def eyes():
    return {o.name: [o.hide_get(), o.hide_render] for o in bpy.context.scene.objects}
def proxy(us):
    return next(o for o in bpy.context.scene.objects if o.get("ppg_us") == us and not o.get("ppg_virtual"))
def hidden(*us):
    return [proxy(k).hide_get() and proxy(k).hide_render for k in us]
def model():
    return [o for o in bpy.context.scene.objects if o.get("ppg_kind") == "survey"]
def suns():
    return [o.name for o in bpy.context.scene.objects if o.type == "LIGHT" and o.data.type == "SUN"]
def state():
    sc = bpy.context.scene
    w = sc.world
    return {"eyes": eyes(), "world": w and [w.name, w.users, [[n.name, n.type] for n in w.node_tree.nodes], list(w.color)], "keys": sorted({*sc.keys()} - {"ppg_aspect"}),  # which says of itself which look is on
           
            "props": {o.name: sorted(o.keys()) for o in sc.objects}, **{k: sorted(x.name for x in getattr(bpy.data, k)) for k in ("worlds", "lights", "objects", "cameras")}}
"""


@pytest.fixture
def dig(tmp_path, monkeypatch):
    """USM 2, a wall the model shows; US 5, a layer dug away, above its ground; USM 13, drawn on the same model, as high as it; and "Muro", proposed."""
    isolate(tmp_path, monkeypatch.setenv)
    em = site(tmp_path, units=(("1", "USM", "2"), ("1", "US", "5"), ("1", "USM", "13")))
    ground = (lambda u, v: np.column_stack([u - 2, v - 4, np.zeros(len(u))])), 14, 8, walls.earth(14, 8, 0.02)
    tops = [((lambda u, v, x=x, z=z: np.column_stack([x + u, v, np.full(len(u), z)])), 2, 0.6, walls.earth(2, 0.6, 0.02)) for x, z in ((0, 1.5), (6, 1.0))]
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0, 0), 2, 1.5, walls.masonry(2, 1.5, 0.005)), (walls.upright(6, 0, 0, 0), 2, 1.0, walls.masonry(2, 1, 0.005)), ground, *tops],
                       walls.box(0, 0, 0, 2, 0.6, 1.5), [("5", "US", walls.box(3, -2, 0.4, 5, 0, 1.0)), ("13", "USM", walls.box(6, 0, 0, 8, 0.6, 1.0))])
    for e in chunk.meta["proxies"]:
        e["sito"] = "Prova"
    folders = scene.project_folders(emjson=em)

    def export():
        scene.export_project(chunk, folders, emjson.load(em))

    export()
    studio = Studio(EXE, folders.base / scene.MANIFEST, tmp_path)

    def show(on):
        recon_aspect.set_aspect(folders, "realistic" if on else "hypothesis")
        recon_aspect.update(chunk, folders, emjson.load(em))
        return run("out = None")

    def run(code, **values):
        return studio.user(STATE + "\n" + code, **values)

    def look_again():
        """As the timer does."""
        return run("live['_follow_manifest'](); bpy.context.view_layer.update()")

    at = walls.ORIGIN - scene.read_manifest(folders.base)["shift"]
    run("bpy.data.objects.remove(bpy.data.objects['Cube']); make('Muro', (2, .6, 1), at); push('the scene')", at=(at + [1, .3, 2]).tolist())
    recon.propose(given(completes=[{"id": "n2", "name": "1.USM2"}], epoch={"id": "e2", "name": "Fase II"}, objects=["Muro"]), emjson.load(em), folders)
    yield SimpleNamespace(chunk=chunk, folders=folders, em=em, studio=studio, show=show, run=run, again=look_again, export=export, tmp=tmp_path, at=at)
    studio.close()


# -- the proxies -------------------------------------------------------------------------------------------------------------------

def test_the_proxies_of_what_the_model_shows_are_hidden_and_come_back(dig):
    before = dig.run("out = state()")
    dig.show(True)
    assert dig.run("out = hidden('2', '13', '5')") == [True, True, False]  # the layer that was dug is nowhere else
    assert not any(dig.run("out = eyes()['Muro']")) and not any(sum(dig.run("out = [eyes()[o.name] for o in model()]"), []))
    dig.show(False)
    assert dig.run("out = state()") == before


def dug(ring, depth: float, seed: int = 0, bottom: float = 1.0, lip: float = 0.0):
    """The surface an excavation leaves: the ground at 0 and, in it, a cut with upright sides along ``ring`` (N, 2), so deep, or narrower going
    down, to ``bottom`` of its mouth; ``lip``: metres of its edge worn round. Every quad and triangle has its front where the air is."""
    n, up = len(ring), lambda p, z: np.column_stack([p, np.full(len(p), z)])  # noqa: E731
    out = ring * (1 + 1.5 / np.abs(ring).max())
    levels = [-depth * k / 8 for k in range(1, 9)]
    size = np.abs(ring).max()
    worn = lambda z: 1 + lip / size * (1 - min(1.0, -z / lip)) ** 2 if lip else 1.0  # noqa: E731
    v = np.vstack([up(out, 0.0), up(ring * worn(0.0), -lip * 0.1), *(up(ring * (1 - (1 - bottom) * z / levels[-1]) * worn(z), z) for z in levels), [[0, 0, levels[-1]]]])
    v += np.random.default_rng(seed).normal(0, 0.003, v.shape)
    k, j = np.arange(n), (np.arange(n) + 1) % n
    f = [np.column_stack([a + k, a + j, b + j, b + k]) for a, b in ((r * n, r * n + n) for r in range(9))]
    return v, [*np.vstack(f).tolist(), *np.column_stack([9 * n + k, 9 * n + j, np.full(n, len(v) - 1)]).tolist()]


def prism(ring, low: float, high: float, bottom: float = 1.0, top: float = 1.0):
    n, k = len(ring), np.arange(len(ring))
    v = np.vstack([np.column_stack([ring * s, np.full(n, z)]) for z, s in ((low, bottom), (high, top))])
    return v, [*np.column_stack([k, (k + 1) % n, n + (k + 1) % n, n + k]).tolist(), k[::-1].tolist(), (n + k).tolist()]


def circle(r: float):
    a = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    return np.column_stack([r * np.cos(a), r * np.sin(a)])


def oblong(x: float, y: float):
    t = np.linspace(-0.5, 0.5, 12, endpoint=False)
    s = np.full(12, 0.5)
    return np.vstack([np.column_stack(p) for p in ((t, -s), (s, t), (-t, s), (-s, -t))]) * (x, y)


PLACED = """
def placed(name, kind, v, f, at):
    m = bpy.data.meshes.new(name); m.from_pydata(v, [], f); m.update()
    o = bpy.data.objects.new(name, m); o["ppg_kind"] = kind; o.location = at; bpy.context.scene.collection.objects.link(o)
    return o
s = placed("Saggio", "survey", *cut, at); photo = bpy.data.materials.new("foto"); photo.use_nodes = True; photo.node_tree.nodes.new("ShaderNodeVertexColor")
s.data.materials.append(photo)
for k, shape in enumerate(shapes): placed(f"P{k}", "proxy", *shape, at)
"""


@pytest.mark.parametrize("what, ring, depth", [("a pit", circle(0.5), 1.0), ("a post-hole", circle(0.1), 0.6), ("a deep narrow one", circle(0.12), 1.2),
                                              ("a foundation trench", oblong(4, 0.6), 0.8), ("a hearth", circle(0.4), 0.12)])
def test_the_fill_of_a_cut_with_upright_sides_is_seen(dig, what, ring, depth, bottom=1.0, lip=0.0):
    """Its sides lie on the cut, which the model shows; the fill itself was dug away. What is still there, up to the ground, is shown by the model."""
    plain = lambda v, f: [v.tolist(), f]  # noqa: E731
    middle = (1 + bottom) / 2  # the cut half way down, and the lower half of the fill
    fills = [prism(ring, -depth, 0.0, bottom), prism(ring, -depth, -depth / 2, bottom, middle)]
    for cut, hidden in ((dug(ring, depth, bottom=bottom, lip=lip), [False, False]), (dug(ring, depth / 2, bottom=middle), [False, True])):
        dig.run(PLACED, cut=plain(*cut), shapes=[plain(*f) for f in fills], at=(dig.at + [40, 0, 0]).tolist())
        dig.show(True)
        assert dig.run("out = [bpy.data.objects[f'P{k}'].hide_get() for k in range(2)]") == hidden, what
        dig.show(False)
        dig.run("for n in ('Saggio', 'P0', 'P1'): bpy.data.objects.remove(bpy.data.objects[n])")


@pytest.mark.parametrize("radius, depth, bottom", [(0.2, 0.4, 0.75), (0.2, 0.4, 0.9), (0.15, 0.4, 0.8), (0.2, 1.0, 0.75)])
def test_hardly_anything_of_the_fill_of_a_post_hole_is_shown(dig, radius, depth, bottom):
    """Not even near the edge of its top, where the side of the cut is nearest: it is shown only where the model looks the way it does."""
    cut, fill = dug(circle(radius), depth, bottom=bottom), prism(circle(radius), -depth, 0.0, bottom)
    dig.run(PLACED, cut=[cut[0].tolist(), cut[1]], shapes=[[fill[0].tolist(), fill[1]]], at=(dig.at + [40, 0, 0]).tolist())
    whole, top = dig.run("bpy.context.view_layer.update(); out = live['AROUND']._shares([bpy.data.objects['Saggio']], bpy.data.objects['P0'])")
    assert whole < 0.03 and top < 0.1, (whole, top)


@pytest.mark.parametrize("radius, depth, bottom, lip", [(0.2, 0.4, 0.75, 0.0), (0.2, 0.4, 0.9, 0.0), (0.15, 0.4, 0.75, 0.0), (0.12, 0.4, 0.8, 0.0), (0.2, 0.4, 0.75, 0.05),
                                                       (0.2, 0.6, 0.8, 0.0), (0.2, 0.8, 0.85, 0.0), (0.25, 1.0, 0.8, 0.0), (0.3, 0.6, 0.6, 0.0), (0.2, 1.0, 0.75, 0.0), (0.18, 0.8, 0.8, 0.0), (0.2, 0.4, 0.75, 0.03)])
def test_the_fill_of_a_post_hole_narrower_below_is_seen(dig, radius, depth, bottom, lip):
    """The usual shape: 0.2 m at the mouth, 0.15-0.18 at the foot, 0.4 deep; the sides lean towards the sky: what is near the edge of the top of
    the fill is nearest to them. The edge may be worn round."""
    test_the_fill_of_a_cut_with_upright_sides_is_seen(dig, "a post-hole", circle(radius), depth, bottom, lip)


@pytest.mark.parametrize("degrees", [3, -3])
def test_a_wall_shown_by_one_face_that_leans_is_hidden(dig, degrees):
    """The face leans by a few degrees about the upright side of the proxy; of the wall the model has nothing else."""
    a = np.radians(degrees)
    u, z = np.meshgrid(np.linspace(0, 4, 41), np.linspace(0, 1.6, 17))
    v = np.column_stack([u.ravel(), (z.ravel() - 0.8) * np.tan(a), z.ravel()])
    v += np.random.default_rng(1).normal(0, 0.004, v.shape)
    k = np.arange(16)[:, None] * 41 + np.arange(40)[None]
    f = np.column_stack([k.ravel(), k.ravel() + 1, k.ravel() + 42, k.ravel() + 41]).tolist()
    box = prism(np.array([[0, 0], [4, 0], [4, 0.7], [0, 0.7]], float), 0.0, 1.6)
    dig.run(PLACED, cut=[v.tolist(), f], shapes=[[box[0].tolist(), box[1]]], at=(dig.at + [40, 0, 0]).tolist())
    dig.show(True)
    assert dig.run("out = bpy.data.objects['P0'].hide_get()") is True


@pytest.mark.parametrize("rough", ["noise", "stones"])
def test_a_rough_wall_shown_by_one_face_is_hidden(dig, rough):
    """A mesh of 1.5 cm with a centimetre of noise, or stones standing 5 cm proud every 20 cm: its normals go every way about the face."""
    step = 0.015
    u, z = np.meshgrid(np.arange(0, 4 + step / 2, step), np.arange(0, 1.6 + step / 2, step))
    if rough == "noise":
        y = np.random.default_rng(2).normal(0, 0.01, u.shape)
    else:
        y = -0.05 * np.abs(np.sin(np.pi * u / 0.2) * np.sin(np.pi * z / 0.2)) ** 0.25  # stones standing out of the mortar, on the face of the proxy
    v = np.column_stack([u.ravel(), y.ravel(), z.ravel()])
    nu, nz = u.shape[1], u.shape[0]
    k = (np.arange(nz - 1)[:, None] * nu + np.arange(nu - 1)[None]).ravel()
    f = np.column_stack([k, k + 1, k + nu + 1, k + nu]).tolist()
    box = prism(np.array([[0, 0], [4, 0], [4, 0.7], [0, 0.7]], float), 0.0, 1.6)
    dig.run(PLACED, cut=[v.tolist(), f], shapes=[[box[0].tolist(), box[1]]], at=(dig.at + [40, 0, 0]).tolist())
    dig.show(True)
    assert dig.run("out = bpy.data.objects['P0'].hide_get()") is True


@pytest.mark.parametrize("thick", [0.03, 0.04])
def test_a_thin_floor_that_was_dug_is_seen(dig, thick):
    """The model has what was under it, three centimetres lower; one that is still there is shown by the model."""
    flat = oblong(3, 3)
    v, f = dug(flat, 0.0001)
    shapes = [prism(flat, 0.0, thick), prism(flat, -thick, 0.0)]
    dig.run(PLACED, cut=[v.tolist(), f], shapes=[[a.tolist(), b] for a, b in shapes], at=(dig.at + [40, 0, 0]).tolist())
    dig.show(True)
    assert dig.run("out = [bpy.data.objects[f'P{k}'].hide_get() for k in range(2)]") == [False, True]


@pytest.mark.parametrize("what", ["its outer face", "its outer face, the proxy upright", "its top alone"])
def test_a_tower_the_model_shows_in_part_is_hidden(dig, what):
    """Oval, its wall leaning in: of its inside the model has nothing."""
    ring = circle(1.0)
    at = lambda r, z: np.column_stack([ring * (r, 0.7 * r), np.full(len(ring), z)])  # noqa: E731
    k, j, n = np.arange(48), (np.arange(48) + 1) % 48, 48
    lean = 0.02 if "upright" in what else 0.15
    rows = [at(4 + lean * (1 - z), z) for z in np.linspace(0, 2, 41)]
    v = np.vstack(rows) if "top" not in what else np.vstack([at(3.85, 2.0), at(3.0, 2.0)])
    v += np.random.default_rng(0).normal(0, 0.004, v.shape)
    f = np.vstack([np.column_stack([a * n + k, a * n + j, a * n + n + j, a * n + n + k]) for a in range(len(v) // n - 1)]).tolist()
    low, high = (4.0, 4.0) if "upright" in what else (4.15, 3.85)
    solid = [at(low, 0), at(high, 2), at(low - 1, 0), at(high - 0.85, 2)]
    around = [[a * n + k, a * n + j, b * n + j, b * n + k] for a, b in ((0, 1), (1, 3), (3, 2), (2, 0))]
    dig.run(PLACED, cut=[v.tolist(), f], shapes=[[np.vstack(solid).tolist(), np.vstack([np.column_stack(q) for q in around]).tolist()]], at=(dig.at + [40, 0, 0]).tolist())
    dig.show(True)
    assert dig.run("out = bpy.data.objects['P0'].hide_get()") is True


def test_a_proxy_turned_inside_out_or_mirrored_is_the_same(dig):
    dig.run("""for k in ('2', '13'):
    d = proxy(k).data; d.flip_normals()
o = proxy('13'); [setattr(v.co, 'x', -v.co.x) for v in o.data.vertices]; o.data.flip_normals(); o.scale.x *= -1""")
    dig.show(True)
    assert dig.run("out = hidden('2', '13', '5')") == [True, True, False]


def test_without_the_model_they_are_seen(dig):
    """Hidden by the user, whole or with its collection, or not in the scene at all."""
    dig.show(True)
    for code in ("for o in model(): o.hide_set({0})", "bpy.context.view_layer.layer_collection.children['PPG Rilievo'].hide_viewport = {0}",
                 "bpy.data.collections['PPG Rilievo'].hide_viewport = {0}"):
        dig.run(code.format(True))
        dig.again()
        assert dig.run("out = [o.hide_get() for o in (proxy('2'), proxy('13'))]") == [False, False], code
        dig.run(code.format(False))
        dig.again()
        assert dig.run("out = hidden('2', '13')") == [True, True], code
    dig.run("for o in model(): bpy.data.objects.remove(o)")
    dig.again()
    assert dig.run("out = [any(eyes()[proxy(k).name]) for k in ('2', '13')]") == [False, False]


def test_a_model_without_colours_hides_nothing(dig):
    dig.run("for o in model():\n    o.data.materials.clear()")
    dig.show(True)
    assert dig.run("out = hidden('2', '13')") == [False, False]


@pytest.mark.parametrize("meanwhile", ["nothing", "shows", "hides"])
def test_what_the_user_does_by_hand_stays(dig, meanwhile):
    """One hidden before stays hidden after, one shown while the look is on is not hidden again, one hidden by hand meanwhile stays so."""
    dig.run("proxy('13').hide_set(True)")
    dig.show(True)
    if meanwhile == "shows":
        dig.run("proxy('2').hide_set(False); proxy('13').hide_set(False)")
    elif meanwhile == "hides":
        dig.run("proxy('2').hide_set(False)")
        dig.again()
        dig.run("proxy('2').hide_set(True); proxy('5').hide_set(True)")
    for _ in range(2):
        dig.again()
    now = {"nothing": [True, True, False], "shows": [False, False, False], "hides": [True, True, True]}[meanwhile]
    assert dig.run("out = [proxy(k).hide_get() for k in ('2', '13', '5')]") == now
    dig.show(False)
    after = {"nothing": [False, True, False], "shows": [False, False, False], "hides": [True, True, True]}[meanwhile]
    assert dig.run("out = [proxy(k).hide_get() for k in ('2', '13', '5')]") == after
    assert dig.run("out = [proxy(k).hide_render for k in ('2', '13', '5')]") == [False] * 3


def test_an_accepted_hypothesis_is_never_hidden(dig):
    """Its proxy, which is in the scene when the object it was built of is gone, even where the model has a surface: in the place of USM 13."""
    import shutil

    folder = dig.chunk.data_dir / "proxies"
    shutil.copy(folder / "USM13.ply", folder / "USVs1.ply")
    dig.chunk.meta["proxies"].append({"name": "USVs1", "us": "1", "area": "1", "tipo": "USVs", "sito": "Prova", "file": "proxies/USVs1.ply", "virtual": True, "node_id": "v1"})
    dig.export()
    dig.show(True)
    dig.again()
    rel = next(r["file"] for r in scene.read_manifest(dig.folders.base)["objects"] if r.get("virtual"))
    assert dig.run("out = [any(eyes()[o.name]) for o in bpy.context.scene.objects if o.get('ppg_file') == rel]", rel=rel) == [False]
    assert dig.run("out = hidden('13')") == [True]


def test_a_view_layer_renamed_meanwhile_has_them_back(dig):
    dig.run("bpy.context.scene.view_layers.new('Altro')")
    before = dig.run("out = state()")
    dig.show(True)
    dig.run("bpy.context.scene.view_layers[0].name = 'Mio'")
    dig.again()
    assert dig.run("out = hidden('2', '13', '5')") == [True, True, False]
    dig.show(False)
    assert dig.run("out = state()") == before
    assert dig.run("out = [[proxy('2').hide_get(view_layer=v), 'ppg_look_hid' in v] for v in bpy.context.scene.view_layers]") == [[False, False]] * 2


@pytest.mark.parametrize("kind", ["LINK_COPY", "FULL_COPY"])
def test_a_scene_copied_meanwhile_goes_back_too(dig, kind):
    """Each when it is the one that is looked at; its light stays until then."""
    look = "s = state(); out = [s['eyes'], s['world'] and s['world'][0][:5], suns(), s['keys']]"
    before = dig.run(look)
    dig.show(True)
    dig.run("bpy.context.scene.name = 'Uno'; bpy.ops.scene.new(type=kind); bpy.context.scene.name = 'Due'", kind=kind)
    dig.again()
    copy = dig.run("out = bpy.context.scene.name, hidden('2', '13', '5'), len(suns())")
    assert copy == ["Due", [True, True, False], 1]
    dig.run("bpy.context.window.scene = bpy.data.scenes['Uno']")
    dig.show(False)
    assert dig.run(look) == before
    assert dig.run("bpy.context.window.scene = bpy.data.scenes['Due']; out = len(suns())") == 1
    dig.again()
    after = dig.run(look)
    assert [any(e) for e in after[0].values()] == [False] * len(before[0]) and after[1:] == before[1:]
    assert dig.run("out = [w.name for w in bpy.data.worlds if w.name.startswith('PPG')] + [o.name for o in bpy.data.objects if o.name.startswith('PPG')]") == []


@pytest.mark.parametrize("when", ["before", "meanwhile"])
def test_a_collection_of_proxies_out_of_the_view_layer_is_left_alone(dig, when):
    """Taken back into it they are hidden as the others, and seen again after."""
    out = "for c in bpy.context.view_layer.layer_collection.children:\n    if 'Proxy' in c.name: c.exclude = {0}"
    if when == "before":
        dig.run(out.format(True))
        dig.show(True)
        assert dig.run("out = ['ppg_look_hid' in proxy(k) for k in ('2', '13')]") == [False, False]
        dig.run(out.format(False))
        dig.again()
        assert dig.run("out = hidden('2', '13', '5')") == [True, True, False]
        dig.show(False)
    else:
        dig.show(True)
        dig.run(out.format(True))
        dig.show(False)
        dig.run(out.format(False))
    assert dig.run("out = [[proxy(k).hide_get(), proxy(k).hide_render, 'ppg_look_hid' in proxy(k)] for k in ('2', '13', '5')]") == [[False] * 3] * 3


def test_undone_it_is_as_before(dig):
    before = dig.run("out = state()")
    dig.show(True)
    assert dig.run("undo(); out = state()") == before
    dig.again()
    assert dig.run("out = state()") == before
    assert dig.run("undo(redo=True); out = hidden('2', '13')") == [True, True]
    dig.show(False)
    assert dig.run("out = state()") == before


def test_a_hidden_proxy_goes_to_the_program_as_it_is(dig):
    """*Invia al programma* of one changed and then hidden by the look: the file has its shape, and it stays hidden."""
    dig.run("o = proxy('2'); [setattr(v.co, 'z', v.co.z + .5) for v in o.data.vertices if v.co.z > 1]; o.data.update(); o['ppg_detached'] = True")
    dig.show(True)
    assert dig.run("out = hidden('2')") == [True]
    files = dig.run("live['send']([proxy('2')], live['STATE']['manifest']); out = [proxy('2').name] + hidden('2')")
    assert files[1] is True
    sent = trimesh.load(str(inbox.pending(dig.folders)[0].with_suffix(".glb")), force="mesh")
    assert len(sent.faces) == 12 and np.ptp(sent.vertices[:, 1]) == pytest.approx(2.0)


# -- the light ---------------------------------------------------------------------------------------------------------------------

def test_a_scene_without_light_has_that_of_a_day(dig):
    before = dig.run("out = state()")
    dig.show(True)
    sun = dig.run("""s = bpy.data.objects[suns()[0]]; d = s.matrix_world.to_3x3() @ __import__('mathutils').Vector((0, 0, 1))
out = [suns(), list(d), bpy.context.scene.world.name, s.data.angle, list(s.data.color), eyes()['Light'], bpy.context.scene.world.users]""")
    assert len(sun[0]) == 1 and sun[0][0].startswith("PPG") and sun[2].startswith("PPG")
    assert sun[1] == pytest.approx([-0.5, -0.5, 0.7071], abs=0.02)  # it comes from the south-west, 45 degrees high
    assert sun[3] > 0.15 and np.ptp(sun[4]) < 0.01 and sun[5] == [True, True]  # soft, white; the lamp every new scene has is out
    dig.show(False)
    assert dig.run("out = state()") == before


@pytest.mark.parametrize("own", [
    "l = bpy.data.objects.new('Mia', bpy.data.lights.new('Mia', 'AREA')); bpy.context.scene.collection.objects.link(l)",
    "bpy.data.objects['Light'].data.energy = 300", "bpy.data.objects['Light'].data.shadow_soft_size = 1", "bpy.data.objects['Light'].data.use_shadow = False", "bpy.data.objects['Light'].location.x += 1",
    "w = bpy.data.worlds.new('Mio'); bpy.context.scene.world = w; w.node_tree.nodes['Background'].inputs[0].default_value = (.4, .6, .9, 1)",
    "t = bpy.context.scene.world.node_tree; e = t.nodes.new('ShaderNodeTexSky'); t.links.new(e.outputs[0], t.nodes['Background'].inputs[0])"])
def test_the_light_of_the_user_is_not_touched(dig, own):
    dig.run(own)
    light = "s = state(); out = [s['world'], s['worlds'], s['lights'], s['keys'], {k: v for k, v in s['eyes'].items() if k in s['lights']}]"
    before = dig.run(light)
    dig.show(True)
    assert dig.run("out = suns()") == [] and dig.run(light) == before
    dig.show(False)
    assert dig.run(light) == before


def test_a_light_or_a_world_the_user_adds_meanwhile_takes_its_place(dig):
    dig.show(True)
    dig.run("l = bpy.data.objects.new('Mia', bpy.data.lights.new('Mia', 'AREA')); bpy.context.scene.collection.objects.link(l)")
    dig.again()
    assert dig.run("out = [suns(), bpy.context.scene.world.name, eyes()['Light']]") == [[], "World", [False, False]]
    dig.run("bpy.data.lights.remove(bpy.data.lights['Mia'])")
    dig.again()
    assert len(dig.run("out = suns()")) == 1
    dig.run("w = bpy.data.worlds.new('Mio'); w.node_tree.nodes['Background'].inputs[1].default_value = 3; bpy.context.scene.world = w")
    dig.again()
    assert dig.run("out = [suns(), bpy.context.scene.world.name]") == [[], "Mio"]
    dig.show(False)
    assert dig.run("out = [bpy.context.scene.world.name, sorted(w.name for w in bpy.data.worlds)]") == ["Mio", ["Mio", "World"]]


def test_a_sun_the_user_moves_or_takes_away_stays_so(dig):
    dig.show(True)
    dig.run("bpy.data.objects[suns()[0]].rotation_euler = (0, 0, 0)")
    dig.again()
    assert dig.run("out = list(bpy.data.objects[suns()[0]].rotation_euler)") == [0, 0, 0]
    dig.run("bpy.data.lights.remove(bpy.data.objects[suns()[0]].data)")
    dig.again()
    assert dig.run("out = suns()") == []
    dig.show(False)
    assert dig.run("out = [bpy.context.scene.world.name, [w.name for w in bpy.data.worlds]]") == ["World", ["World"]]


def test_a_scene_without_a_world_has_none_again(dig):
    dig.run("bpy.context.scene.world = None")
    dig.show(True)
    assert dig.run("out = bpy.context.scene.world.name").startswith("PPG")
    dig.show(False)
    assert dig.run("out = bpy.context.scene.world is None")


def test_a_scene_filled_with_the_look_on_is_the_same(dig):
    """The survey and the proxies come in, and at once, without another look at the manifest, they are as they should be."""
    dig.show(True)
    out = dig.run("""for o in list(bpy.context.scene.objects):
    if o.get("ppg_kind"): bpy.data.objects.remove(o)
live["STATE"]["said"].clear(); live["sync"](live["STATE"]["manifest"])
out = hidden("2", "13", "5"), live["STATE"]["said"]""")
    assert out == [[True, True, False], []]


def test_saved_and_opened_again_it_goes_back_all_the_same(dig):
    before = dig.run("out = state()")
    dig.show(True)
    path = str(dig.tmp / "scena.blend")
    dig.run("bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False)", path=path)
    dig.run("bpy.ops.wm.open_mainfile(filepath=path)", path=path)
    dig.again()
    assert dig.run("out = hidden('2', '13')") == [True, True] and len(dig.run("out = suns()")) == 1
    dig.show(False)
    after = dig.run("out = state()")
    assert {k: after[k] for k in ("eyes", "world", "worlds", "lights", "keys")} == {k: before[k] for k in ("eyes", "world", "worlds", "lights", "keys")}


RENDER = """import math
sc = bpy.context.scene
cam = bpy.data.objects.new("c", bpy.data.cameras.new("c")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"; cam.data.ortho_scale = 2.6; cam.location = (at[0] + 1, at[1] - 10, at[2] + 1.25); cam.rotation_euler = (math.pi / 2, 0, 0)
sc.render.engine = engine
if engine == "CYCLES": sc.cycles.samples, sc.cycles.device = 24, "CPU"
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 520, 520, 100
sc.render.image_settings.file_format, sc.render.filepath = "PNG", path
bpy.ops.render.render(write_still=True)
bpy.data.objects.remove(cam)
"""


@pytest.mark.parametrize("engine", ["CYCLES", "BLENDER_EEVEE"])
def test_the_wall_and_the_remains_can_be_judged_in_this_light(dig, engine):
    """Both bright enough, and the masonry of the hypothesis of the hue of the remains below it: paler, not redder."""
    dig.show(True)
    path = Path(os.environ.get("PPG_TEST_KEEP") or dig.tmp) / f"day-{engine}.png"
    dig.run(RENDER, engine=engine, path=str(path), at=dig.at.tolist())
    image = cv2.imread(str(path))[..., ::-1]
    up = lambda z: int(260 - (z - 1.25) * 200)  # noqa: E731 - the row of a height
    remains, above = image[up(1.4):up(0.2), 80:440].reshape(-1, 3), image[up(2.4):up(1.6), 80:440].reshape(-1, 3)
    (l0, a0, b0), (l1, a1, b1) = (cv2.cvtColor(np.float32([[x.mean(0) / 255]]), cv2.COLOR_RGB2LAB)[0, 0] for x in (remains, above))
    assert l0 > 40 and l0 + 2 < l1 < l0 + 22, (l0, l1)
    turned = np.degrees(np.arctan2(b1, a1) - np.arctan2(b0, a0))
    assert abs(turned) < 8 and np.hypot(a1, b1) < np.hypot(a0, b0) * 1.1, (turned, (a0, b0), (a1, b1))
    r, g, b = image[4:20, 4:40].reshape(-1, 3).mean(0) / 255
    assert b > r and colorsys.rgb_to_hsv(r, g, b)[2] > 0.5  # a sky, not a grey
