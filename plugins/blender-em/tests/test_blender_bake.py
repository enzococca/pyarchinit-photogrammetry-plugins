"""The *Realistico* look of a hypothesis baked in a real Blender, in the background (see :mod:`studio`), for the web site of the
program: one light mesh with one JPEG texture as a glTF binary, Y up, and the picture of its plan. The site and the walls are
invented. ::

    PPG_TEST_BLENDER=/path/to/blender pytest -q tests/test_blender_bake.py
"""
from __future__ import annotations

import io
import json
import struct
import textwrap
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import walls
from studio import NO_BLENDER, Studio, blender_program, isolate
from test_blender_look import STATE
from test_recon import given, site

from ppg_blender_em import emjson, inbox, recon, recon_aspect, scene, site_look

EXE = blender_program()
pytestmark = [pytest.mark.blender, pytest.mark.skipif(EXE is None, reason=NO_BLENDER)]
TEXEL = 0.005
COUNTS = """
def counts():
    return {k: len(getattr(bpy.data, k)) for k in dir(bpy.data)
            if not k.startswith("_") and isinstance(getattr(bpy.data, k, None), bpy.types.bpy_prop_collection)}
"""


@pytest.fixture
def dig(tmp_path, monkeypatch):
    """USM 2 with a textured model; the hypothesis *Muro di Livia* made in Blender (3 x 0.6 x 2 m at (2, 0.3, 1)), accepted,
    with *Realistico* on."""
    isolate(tmp_path, monkeypatch.setenv)
    em = site(tmp_path, units=(("1", "USM", "2"),))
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
        return studio.user(STATE + COUNTS + "\n" + code, **values)

    run("make('Muro di Livia', (3, .6, 2), (2, .3, 1))")
    proposal = propose("Muro di Livia")
    node = recon.accept(proposal, emjson.load(em), folders)
    proposal = recon.Ledger(folders).get(proposal.id)
    show(True)
    assert run("out = worn('Muro di Livia')")[0].startswith("PPG aspetto ")
    yield SimpleNamespace(chunk=chunk, folders=folders, em=em, studio=studio, propose=propose, show=show, run=run, tmp=tmp_path,
                          unit=proposal.unit, proposal_id=proposal.id, node=node, proposal=proposal)
    studio.close()


def bake(dig, objects, **more):
    return dig.run("out = live['BAKE'].bake(objects, glb, png, **more)", objects=list(objects), glb=str(dig.tmp / "look.glb"),
                   png=str(dig.tmp / "look.png"), more=more)


def parse(path):
    """``(gltf, blob)`` of a glTF binary."""
    data = path.read_bytes()
    magic, version, _total = struct.unpack("<4sII", data[:12])
    assert magic == b"glTF" and version == 2
    n, kind = struct.unpack("<I4s", data[12:20])
    assert kind == b"JSON"
    gltf = json.loads(data[20:20 + n])
    m, kind = struct.unpack("<I4s", data[20 + n:28 + n])
    assert kind == b"BIN\0"
    return gltf, data[28 + n:28 + n + m]


def texture(gltf, blob):
    from PIL import Image

    view = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
    start = view.get("byteOffset", 0)
    return Image.open(io.BytesIO(blob[start:start + view["byteLength"]]))


def texture_side(gltf, blob) -> int:
    return max(texture(gltf, blob).size)


def _covered(gltf, blob) -> np.ndarray:
    """The texels the triangles of the look cover, as a mask of the texture."""
    import trimesh

    tex = np.asarray(texture(gltf, blob).convert("RGB"))
    mesh = trimesh.load(io.BytesIO(_glb(gltf, blob)), file_type="glb", force="mesh")
    uv = np.asarray(mesh.visual.uv, float)
    h, w = tex.shape[:2]
    px = np.column_stack([uv[:, 0] * w, (1 - uv[:, 1]) * h]).astype(np.int32)
    mask = np.zeros((h, w), np.uint8)
    cv2.fillPoly(mask, [px[f] for f in np.asarray(mesh.faces)], 1)
    return tex[mask > 0]


def _glb(gltf, blob) -> bytes:
    text = json.dumps(gltf).encode()
    text += b" " * (-len(text) % 4)
    return struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)) + struct.pack("<I4s", len(text), b"JSON") + text + \
        struct.pack("<I4s", len(blob), b"BIN\0") + blob


def _lab(rgb) -> np.ndarray:
    return cv2.cvtColor(np.asarray(rgb, np.float32).reshape(1, -1, 3) / 255, cv2.COLOR_RGB2LAB).reshape(-1, 3)


def test_the_look_of_a_hypothesis(dig):
    sr = pytest.importorskip("pyarchinit_photogrammetry.io.site_reconstructions")
    import trimesh
    from PIL import Image

    out = bake(dig, ["Muro di Livia"])
    assert "error" not in out, out
    gltf, blob = parse(dig.tmp / "look.glb")
    assert gltf["asset"]["version"] == "2.0" and "copyright" not in gltf["asset"]
    assert len(gltf["buffers"]) == 1 and not any("uri" in x for x in gltf["buffers"] + gltf["images"])
    assert {i["mimeType"] for i in gltf["images"]} == {"image/jpeg"}
    assert set(gltf.get("extensionsRequired", [])) <= sr.EXTENSIONS and set(gltf.get("extensionsUsed", [])) <= sr.EXTENSIONS
    mesh = trimesh.load(dig.tmp / "look.glb", force="mesh")
    assert len(mesh.faces) <= 20_000 and np.abs(mesh.vertices).max() < 10
    assert np.ptp(mesh.vertices[:, 1]) == pytest.approx(2.0, abs=0.01)  # Y up: the 2 m height is along glTF y
    assert np.ptp(mesh.vertices[:, 0]) == pytest.approx(3.0, abs=0.01) and np.ptp(mesh.vertices[:, 2]) == pytest.approx(0.6, abs=0.01)
    assert out["origin"] == [2.0, 0.0, 1.0]  # the centre rounded to metres (x 2, y 0.3 -> 0, z 1)
    assert out["faces"] == len(mesh.faces) and out["side"] == 1024
    im = Image.open(dig.tmp / "look.png")
    assert im.mode == "RGBA" and max(im.size) == 600 and not im.info and not im.getexif()
    # the opaque part of the plan is the box in plan, within 2 px
    x0, y0, x1, y1 = out["plan_bounds"]
    w, h = im.size
    assert (x1 - x0) / w == pytest.approx((y1 - y0) / h, rel=0.01)  # square pixels
    alpha = np.asarray(im)[..., 3] > 127
    rows, cols = np.nonzero(alpha)
    seen = [cols.min(), rows.min(), cols.max() + 1, rows.max() + 1]
    box = [(0.5 - x0) / (x1 - x0) * w, (y1 - 0.6) / (y1 - y0) * h, (3.5 - x0) / (x1 - x0) * w, (y1 - 0.0) / (y1 - y0) * h]
    assert np.abs(np.subtract(seen, box)).max() <= 2, (seen, box)
    assert texture_side(gltf, blob) == 1024 and (dig.tmp / "look.glb").stat().st_size < 5 * 2**20


def test_the_baked_colour_is_the_material(dig):
    """The mean colour of the texture, where the look lies on it, is that of the wall the masonry is made from (pale stones)."""
    out = bake(dig, ["Muro di Livia"])
    assert "error" not in out, out
    baked = _covered(*parse(dig.tmp / "look.glb")).mean(0)
    rendered = np.asarray(dig.run("""
import numpy as np
m = bpy.data.objects['Muro di Livia'].material_slots[0].material
s = bpy.data.scenes.new('probe'); s.render.engine = 'CYCLES'; s.cycles.device = 'CPU'; s.cycles.samples = 16
s.view_settings.view_transform = 'Standard'
probe = bpy.data.objects['Muro di Livia'].copy(); s.collection.objects.link(probe)
me = bpy.data.meshes.new('flat'); me.from_pydata([(0.5, -0.1, 0), (3.5, -0.1, 0), (3.5, -0.1, 2), (0.5, -0.1, 2)], [], [(0, 1, 2, 3)])
uv = me.uv_layers.new()
for k, c in enumerate([(0, 0), (1, 0), (1, 1), (0, 1)]): uv.data[k].uv = c
flat = bpy.data.objects.new('flat', me); s.collection.objects.link(flat)
img = bpy.data.images.new('flat', 256, 170, alpha=False)
mt = bpy.data.materials.new('flat'); mt.use_nodes = True; t = mt.node_tree.nodes.new('ShaderNodeTexImage'); t.image = img
mt.node_tree.nodes.active = t; me.materials.append(mt)
win = bpy.context.window_manager.windows[0]; home = win.scene; win.scene = s
for o in s.view_layers[0].objects: o.select_set(True)
s.view_layers[0].objects.active = flat
with bpy.context.temp_override(window=win, scene=s, view_layer=s.view_layers[0], active_object=flat, selected_objects=[flat, probe]):
    bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, use_selected_to_active=True, cage_extrusion=0.0, max_ray_distance=0.5)
px = np.array(img.pixels[:]).reshape(-1, 4)[:, :3]
win.scene = home
out = (px.mean(0) * 255).tolist()
"""))
    assert baked.min() > 90  # pale masonry
    delta = np.linalg.norm(_lab(baked) - _lab(rendered))
    assert delta < 8, (baked, rendered, delta)


def test_the_files_name_nobody(dig):
    out = bake(dig, ["Muro di Livia"])
    assert "error" not in out, out
    gltf, _blob = parse(dig.tmp / "look.glb")
    data = (dig.tmp / "look.glb").read_bytes() + (dig.tmp / "look.png").read_bytes()
    for word in ("Muro di Livia", "Livia", dig.unit, dig.proposal_id, str(dig.tmp), "ppg_", "PPG", "Prova", "Fase"):
        assert word.encode() not in data, word
    assert "extras" not in json.dumps(gltf)
    names = {x.get("name") for k in ("scenes", "nodes", "meshes", "materials", "images", "textures") for x in gltf.get(k, [])}
    assert names <= {"look", None}


def test_a_dense_hypothesis_is_thinned(dig):
    dig.run("""
import bmesh
bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=300, v_segments=200, radius=1.0)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
me = bpy.data.meshes.new('Cupola'); bm.to_mesh(me); bm.free()
o = bpy.data.objects.new('Cupola', me); o.location = (10, 0, 3); bpy.data.collections['PPG Ricostruzioni'].objects.link(o)
out = len(me.polygons)
""")
    dig.propose("Cupola")
    dig.show(True)
    assert dig.run("out = len(bpy.data.objects['Cupola'].data.polygons)") >= 110_000
    out = bake(dig, ["Cupola"])
    assert "error" not in out, out
    import trimesh

    mesh = trimesh.load(dig.tmp / "look.glb", force="mesh")
    gltf, blob = parse(dig.tmp / "look.glb")
    assert len(mesh.faces) <= 20_000 and out["faces"] <= site_look.FACES + 1000
    assert gltf["meshes"][0]["primitives"][0]["attributes"].get("TEXCOORD_0") is not None and texture_side(gltf, blob) == 1024
    assert _covered(gltf, blob).mean() > 60  # textured, not the black of a texture left unbaked


def test_several_objects_one_look(dig):
    dig.run("make('Torre', (1, 1, 3), (6, .5, 1.5)); make('Soglia', (1, .6, .2), (8, .3, .1))"
            "\nm = bpy.data.materials.new('Della utente'); m.diffuse_color = (.2, .3, .8, 1)"
            "\nbpy.data.objects['Soglia'].data.materials.append(m)")
    dig.propose("Torre", "Soglia")
    dig.show(True)
    out = bake(dig, ["Torre", "Soglia"])
    assert "error" not in out, out
    gltf, _blob = parse(dig.tmp / "look.glb")
    assert len(gltf["meshes"]) == 1 and len(gltf["meshes"][0]["primitives"]) == 1
    assert len(gltf["images"]) == 1 and len(gltf["materials"]) == 1 and len(gltf["nodes"]) == 1


def test_a_plain_hypothesis_is_not_baked(dig):
    dig.show(False)
    assert bake(dig, ["Muro di Livia"]) == {"error": "plain"}
    assert bake(dig, ["Muro di Livia", "Nessuno"]) == {"error": "missing:Nessuno"}
    assert not (dig.tmp / "look.glb").exists() and not (dig.tmp / "look.png").exists()


def test_blender_is_left_as_it_was(dig):
    dig.run("make('Prova', (1, 1, 1), (20, 0, 0))")
    where = """
layer = bpy.context.view_layer
out = [state(), counts(), bpy.context.scene.name, bpy.context.mode, layer.objects.active and layer.objects.active.name,
       sorted(o.name for o in layer.objects if o.select_get()), sorted(o.name for o in bpy.data.objects['Muro di Livia'].users_collection)]
"""
    dig.run("for o in bpy.context.view_layer.objects: o.select_set(o.name == 'Prova')\nbpy.context.view_layer.objects.active = bpy.data.objects['Prova']")
    before = dig.run(where)
    out = bake(dig, ["Muro di Livia"])
    assert "error" not in out, out
    assert dig.run(where) == before
    assert dig.run("undo(); out = 'Prova' in bpy.data.objects") is False  # the last step of undo is still the one of the user


def test_far_from_the_origin_of_the_scene(dig):
    import trimesh

    dig.run("make('Lontano', (2, .6, 1), (5000, 4000, 1))")
    dig.propose("Lontano")
    dig.show(True)
    out = bake(dig, ["Lontano"])
    assert "error" not in out, out
    assert out["origin"] == [5000.0, 4000.0, 1.0]
    mesh = trimesh.load(dig.tmp / "look.glb", force="mesh")
    assert np.abs(mesh.vertices).max() < 10
    x0, y0, x1, y1 = out["plan_bounds"]
    assert x0 < 4999 < 5001 < x1 and y0 < 3999.7 < 4000.3 < y1


def test_the_program_takes_it(dig):
    sr = pytest.importorskip("pyarchinit_photogrammetry.io.site_reconstructions")
    import trimesh
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    out = bake(dig, ["Muro di Livia"])
    assert "error" not in out, out
    shift = np.asarray(scene.read_manifest(dig.folders.base)["shift"], float)
    v, f = walls.box(*(shift + (0.5, 0, 0)), *(shift + (3.5, 0.6, 2)))
    (dig.chunk.data_dir / "proxies").mkdir(parents=True, exist_ok=True)
    write_mesh_ply(dig.chunk.data_dir / "proxies" / "USVs1.ply", v, f, double=True)
    dig.chunk.meta["proxies"].append({"name": "USVs1", "us": "1", "area": "1", "tipo": "USVs", "sito": "Prova", "node_id": dig.node,
                                      "virtual": True, "file": "proxies/USVs1.ply", "base": "blender"})
    origin, bounds = site_look.from_answer(out, shift.tolist())
    folder = inbox.inbox(dig.folders)
    folder.mkdir(parents=True, exist_ok=True)
    info = {"proposal": dig.proposal_id, "node_id": dig.node, "name": dig.unit, "origin": origin, "plan_bounds": bounds,
            "epoch": "Fase II", "sent": "2026-01-01T10:00:00"}
    site_look.write_inbox(dig.folders, "Muro di Livia", dig.tmp / "look.glb", dig.tmp / "look.png", info)
    report = inbox.take(dig.chunk, dig.folders, emjson.load(dig.em))
    entry = dig.chunk.meta["proxies"][-1]
    assert report["looks"] == ["USVs1"] and entry["look"]["origin"] == origin
    kept = [(entry, trimesh.load(dig.chunk.data_dir / entry["file"]))]
    notes = []
    assert len(sr.check(dig.chunk, kept, notes)) == 1 and notes == []


def test_a_large_texture_and_an_underside_that_is_not_seen(dig):
    """The side asked for is made; on a hypothesis that stands on the remains the underside takes little of it, and the rest is sharper."""
    import trimesh

    def wall(name: str) -> tuple[float, int]:
        out = bake(dig, [name], side=2048)
        assert "error" not in out and out["side"] == 2048, out
        gltf, blob = parse(dig.tmp / "look.glb")
        mesh = trimesh.load(io.BytesIO(_glb(gltf, blob)), file_type="glb", force="mesh")
        uv = np.asarray(mesh.visual.uv, float)[np.asarray(mesh.faces)]
        a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
        share = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2 / mesh.area_faces
        assert uv.min() >= 0 and uv.max() <= 1
        return float(np.median(share[mesh.face_normals[:, 1] > -0.7])), float(share[mesh.face_normals[:, 1] < -0.7].mean() / share.max())

    sharp, under = wall("Muro di Livia")
    assert under > 0.5
    dig.run("bpy.data.objects[name]['ppg_stands'] = '{}'", name="Muro di Livia")
    sharper, under = wall("Muro di Livia")
    assert under < 0.1 and sharper > sharp


def test_the_islands_are_packed_at_once_and_fill_the_texture(dig):
    """By their boxes: packed by their outlines, a few islands on a large texture kept Blender still for almost a minute."""
    import trimesh

    took = dig.run(textwrap.dedent("""
        import time
        bake, took = live['BAKE'], []
        inner = bake._unwrap
        def unwrap(*a, **k):
            start = time.perf_counter()
            inner(*a, **k)
            took.append(time.perf_counter() - start)
        bake._unwrap = unwrap
        try:
            said = bake.bake(["Muro di Livia"], glb, png, side=4096)
        finally:
            bake._unwrap = inner
        assert "error" not in said, said
        out = took[0]
    """), glb=str(dig.tmp / "look.glb"), png=str(dig.tmp / "look.png"))
    assert took < 10
    gltf, blob = parse(dig.tmp / "look.glb")
    mesh = trimesh.load(io.BytesIO(_glb(gltf, blob)), file_type="glb", force="mesh")
    uv = np.asarray(mesh.visual.uv, float)[np.asarray(mesh.faces)]
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    assert np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() / 2 > 0.45


def test_a_wall_that_goes_round_fills_its_texture(dig):
    """The top of a wall round a place is cut into pieces: in one it would leave the texture empty."""
    import trimesh

    dig.run(textwrap.dedent("""
        import math
        n, low = 96, []
        for k in range(n):
            a = 1.8 * math.pi * k / (n - 1)
            low += [(20 * math.cos(a), 20 * math.sin(a)), (19 * math.cos(a), 19 * math.sin(a))]
        v = [(x, y, z) for z in (0, 1.5) for x, y in low]
        f, m = [], 2 * n
        for k in range(0, m - 2, 2):
            a, b, c, d = k, k + 1, k + 3, k + 2
            f += [(a, b, c, d), (a + m, d + m, c + m, b + m), (a, d, d + m, a + m), (b, b + m, c + m, c)]
        f += [(0, m, m + 1, 1), (m - 2, m - 1, 2 * m - 1, 2 * m - 2)]
        mesh = bpy.data.meshes.new("Giro")
        mesh.from_pydata(v, [], f)
        mesh.materials.append(bpy.data.objects["Muro di Livia"].material_slots[0].material)
        bpy.data.collections["PPG Ricostruzioni"].objects.link(bpy.data.objects.new("Giro", mesh))
    """))
    out = bake(dig, ["Giro"], side=1024)
    assert "error" not in out, out
    gltf, blob = parse(dig.tmp / "look.glb")
    mesh = trimesh.load(io.BytesIO(_glb(gltf, blob)), file_type="glb", force="mesh")
    uv = np.asarray(mesh.visual.uv, float)[np.asarray(mesh.faces)]
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    assert np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() / 2 > 0.35
