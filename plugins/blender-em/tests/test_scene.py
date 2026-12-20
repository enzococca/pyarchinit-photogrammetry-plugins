"""The EM project written from a chunk: the proxies named as the nodes of the matrix, the survey,
the shift, the manifest, and the files another program wrote left alone."""
from __future__ import annotations

import json
import struct

import numpy as np
import pytest
from samples import ORIGIN, emjson, project

from ppg_blender_em import emjson as em
from ppg_blender_em import scene


def _glb(path):
    """The JSON chunk and the positions of the first mesh of a GLB."""
    import trimesh

    raw = path.read_bytes()
    length = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + length])
    loaded = trimesh.load(str(path), force="scene")
    verts = np.vstack([g.apply_transform(t).vertices for g, t in
                       ((loaded.geometry[loaded.graph[n][1]].copy(), loaded.graph[n][0])
                        for n in loaded.graph.nodes_geometry)])
    return doc, verts


def test_the_standard_tree_of_the_em_json(tmp_path):
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path)
    folders = scene.project_folders(emjson=em_path)
    assert folders.standard and folders.base == (tmp_path / "Scavo").resolve()
    assert folders.proxies == folders.base / "EM" / "proxies" and folders.survey == folders.base / "RB"
    loose = tmp_path / "loose.em.json"
    emjson(loose)
    folders = scene.project_folders(emjson=loose)
    assert not folders.standard and folders.proxies == tmp_path.resolve() / "proxies"


def test_export_the_proxies_and_the_survey(tmp_path):
    doc = project(tmp_path)
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path)
    matrix = em.load(em_path)
    folders = scene.project_folders(emjson=em_path)
    report = scene.export_project(doc.chunk, folders, matrix)
    assert report["written"] == ["1.US1", "1.USM2", "1.US3", "Rilievo Chunk 1"]
    assert report["not_in_matrix"] == [] and report["foreign"] == []
    shift = report["shift"]
    # the lowest corner of what is written, rounded down to the metre: the bottoms of the proxies
    assert shift == [ORIGIN[0], ORIGIN[1], ORIGIN[2] - 1.0]
    files = sorted(p.name for p in folders.proxies.glob("*.glb"))
    assert files == ["1.US1.glb", "1.US3.glb", "1.USM2.glb"]
    gltf, verts = _glb(folders.proxies / "1.USM2.glb")
    assert gltf["nodes"][0]["name"] == "1.USM2" and gltf["meshes"][0]["name"] == "1.USM2"
    assert gltf["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][:3] == pytest.approx(
        [0xCC / 255, 0x66 / 255, 0x33 / 255])  # the colour of its epoch
    # Y-up and shifted: back to Z-up and to the world, it is where the program built it
    import trimesh

    entry = doc.chunk.meta["proxies"][1]
    world = trimesh.load(str(doc.chunk.data_dir / entry["file"]), process=False, force="mesh").vertices
    back = scene.from_gltf(verts) + shift
    assert back.min(0) == pytest.approx(np.asarray(world).min(0), abs=1e-4)
    assert back.max(0) == pytest.approx(np.asarray(world).max(0), abs=1e-4)
    # the survey, shifted the same way
    survey = folders.survey / "Chunk 1" / "Chunk 1.glb"
    gltf, verts = _glb(survey)
    assert gltf["nodes"][0]["name"] == "Rilievo Chunk 1"
    back = scene.from_gltf(verts) + shift
    model = doc.chunk.to_world(np.asarray(doc.chunk.model.vertices))
    assert back.min(0) == pytest.approx(model.min(0), abs=1e-3)
    assert back.max(0) == pytest.approx(model.max(0), abs=1e-3)
    assert back.max(0)[:2] == pytest.approx([ORIGIN[0] + 5.0, ORIGIN[1] + 3.0], abs=1e-3)
    manifest = scene.read_manifest(folders.base)
    assert manifest["revision"] == 1 and manifest["shift"] == shift and manifest["epsg"] == "32633"
    assert [(o["name"], o["kind"], o["node_id"] is not None) for o in manifest["objects"][:3]] == [
        ("1.US1", "proxy", True), ("1.USM2", "proxy", True), ("1.US3", "proxy", True)]
    assert manifest["objects"][0]["epoch"] == "Tardoantico" and manifest["objects"][3]["kind"] == "survey"
    assert manifest["emjson"] == str(em_path.resolve())


def test_again_only_what_changed(tmp_path):
    doc = project(tmp_path)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    first = scene.export_project(doc.chunk, folders, survey=False)
    assert first["written"] == ["US1", "USM2", "US3"] and first["not_in_matrix"] == ["US1", "USM2", "US3"]
    again = scene.export_project(doc.chunk, folders, survey=False)
    assert again["written"] == [] and again["kept"] == ["US1", "USM2", "US3"] and again["revision"] == 1
    # the proxy of US 3 built again, deeper: only it is written, the manifest moves on
    import trimesh

    entry = doc.chunk.meta["proxies"][2]
    f = doc.chunk.data_dir / entry["file"]
    mesh = trimesh.load(str(f), process=False, force="mesh")
    mesh.vertices[:, 2] -= 0.1
    mesh.export(str(f))
    third = scene.export_project(doc.chunk, folders, survey=False)
    assert third["written"] == ["US3"] and third["revision"] == 2
    # US 1 taken out of the chunk: its file goes
    doc.chunk.meta["proxies"] = doc.chunk.meta["proxies"][1:]
    fourth = scene.export_project(doc.chunk, folders, survey=False)
    assert fourth["removed"] == ["US1"] and not (folders.proxies / "US1.glb").exists()
    assert [o["name"] for o in scene.read_manifest(folders.base)["objects"]] == ["USM2", "US3"]


def test_the_shift_of_the_matrix_and_the_shift_kept(tmp_path):
    doc = project(tmp_path)
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path, shift=(299000.0, 4499000.0, 0.0))
    folders = scene.project_folders(emjson=em_path)
    report = scene.export_project(doc.chunk, folders, em.load(em_path), survey=False)
    assert report["shift"] == [299000.0, 4499000.0, 0.0]
    # without the matrix the shift of the manifest stays: Blender's objects do not move
    report = scene.export_project(doc.chunk, folders, None, survey=False)
    assert report["shift"] == [299000.0, 4499000.0, 0.0]


def test_a_file_of_another_program_is_left_alone(tmp_path):
    doc = project(tmp_path)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    folders.proxies.mkdir(parents=True)
    (folders.proxies / "USM2.glb").write_bytes(b"glTF written by EMtools")
    report = scene.export_project(doc.chunk, folders, survey=False)
    assert report["foreign"] == ["USM2"] and report["written"] == ["US1", "US3"]
    assert (folders.proxies / "USM2.glb").read_bytes() == b"glTF written by EMtools"
    # written here, then changed by EMtools: left alone too, and never removed
    (folders.proxies / "US1.glb").write_bytes(b"modelled in Blender")
    doc.chunk.meta["proxies"] = []
    report = scene.export_project(doc.chunk, folders, survey=False)
    assert report["removed"] == ["US3"] and (folders.proxies / "US1.glb").exists()


def test_names_that_cannot_be_files(tmp_path):
    assert scene.safe_name("1.US12") == "1.US12"
    assert scene.safe_name("A/B.US1") is None and scene.safe_name("..") is None and scene.safe_name("") is None


def test_vertex_colours_are_written_linear():
    # glTF keeps vertex colours linear: the sRGB of a photo, written as it is, looks pale in Blender
    rgba = np.array([[0, 128, 255, 200], [10, 188, 64, 255]], np.uint8)
    lin = scene.linear_colours(rgba)
    assert lin.dtype == np.uint8 and lin[:, 3].tolist() == [200, 255]  # alpha is not a colour
    assert lin[0, :3].tolist() == [0, 55, 255] and lin[1, :3].tolist() == [1, 128, 13]


def test_the_proxy_of_a_unit_drawn_on_an_elevation(tmp_path):
    """A unit drawn on an elevation (program 1.10.0: kept with it, in its (u, v)) starts its proxy on the plane of
    the elevation, as wide as its polygon; a unit of the plan as before; a unit not drawn stays without a place."""
    from types import SimpleNamespace

    from pyarchinit_photogrammetry.archaeo.stratigraphy import units_from_polygons

    ed = pytest.importorskip("pyarchinit_photogrammetry.engine.elevation_drawings")
    chunk = project(tmp_path).chunk
    x0, y0, z0 = ORIGIN
    # a vertical plane along x through (x0, y0 + 1): u along x, v up
    chunk.meta["elevations"] = [{"id": "e1", "label": "Sezione", "crs": chunk.crs, "orthophoto": "elevations/e1/o.tif",
                                 "relief": "elevations/e1/r.tif",
                                 "frame": {"kind": "plane", "origin": [x0, y0 + 1.0, z0], "u_axis": [1.0, 0.0, 0.0],
                                           "v_axis": [0.0, 0.0, 1.0]}}]
    square = [(1.0, 0.2), (1.6, 0.2), (1.6, 0.5), (1.0, 0.5)]
    units = units_from_polygons([square], "US", {"us": "77", "area": "1"}, sito="Scavo")
    assert ed.add_units(chunk, "e1", units) == 1
    unit = SimpleNamespace(us="77", tipo="US", area="1")
    entry, row = scene.elevation_unit(chunk, unit)
    assert entry["id"] == "e1" and row["us"] == "77"
    shift = [x0, y0, z0]
    start = scene.proxy_start(chunk, unit, shift)
    assert start["size"] == pytest.approx(0.6, abs=1e-3)
    assert start["location"][1] == pytest.approx(1.0, abs=1e-3)  # on the plane
    assert 1.0 <= start["location"][0] <= 1.6 and 0.2 <= start["location"][2] <= 0.5
    assert scene.proxy_start(chunk, SimpleNamespace(us="78", tipo="US", area="1"), shift) == {}
    chunk.meta["elevations"][0]["crs"] = "EPSG:32632"  # left in another system: not placed
    assert scene.proxy_start(chunk, unit, shift) == {}


def test_the_photographs_are_written_as_they_are(tmp_path):
    """A textured model is no metal and nothing darkens its pictures: in a light of Blender's the remains would be nearly black."""
    import walls

    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0, 0), 2, 1.5, walls.masonry(2, 1.5, 0.01)), (walls.upright(4, 0, 0, 0), 2, 1, walls.masonry(2, 1, 0.01))],
                       walls.box(0, 0, 0, 2, 0.6, 1.5))
    folders = scene.project_folders(tmp_path / "EM")
    scene.export_project(chunk, folders)
    gltf, _ = _glb(next(folders.survey.rglob("*.glb")))
    assert len(gltf["materials"]) == 2 and len(gltf["images"]) == 2
    for m in gltf["materials"]:
        pbr = m["pbrMetallicRoughness"]
        assert "baseColorTexture" in pbr and pbr["metallicFactor"] == 0 and pbr.get("baseColorFactor", [1, 1, 1, 1]) == [1, 1, 1, 1]
        assert pbr.get("roughnessFactor", 1) >= 0.8
    # the one an earlier version wrote is written again
    path = folders.base / scene.MANIFEST
    doc = json.loads(path.read_text(encoding="utf-8"))
    survey = next(o for o in doc["objects"] if o["kind"] == "survey")
    survey["source"] = [x for x in survey["source"] if x != scene.SURVEY_VERSION]
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert survey["name"] in scene.export_project(chunk, folders)["written"]


def test_what_no_photograph_sees_has_the_colours_of_the_points(tmp_path):
    """The flat grey of the program is no colour of the survey: those faces take the one of their vertices, and the rest keeps its picture."""
    import trimesh
    import walls

    picture = walls.masonry(4, 2, 0.01)
    picture[40:120, 100:200] = np.clip(np.random.default_rng(1).normal(127, 2, (80, 100, 3)), 0, 255)
    chunk = walls.flat(tmp_path, picture, 4, 2)
    shift = [float(v) for v in walls.ORIGIN]
    path = scene.write_survey_glb(chunk, tmp_path / "s.glb", "Rilievo", shift)
    loaded = trimesh.load(str(path), force="scene")
    seen, bare = (loaded.geometry[loaded.graph[n][1]].copy().apply_transform(loaded.graph[n][0]) for n in ("Rilievo", "Rilievo.001"))
    assert seen.visual.kind == "texture" and bare.visual.kind == "vertex"
    assert len(seen.faces) + len(bare.faces) == len(chunk.model.faces)
    assert bare.area == pytest.approx(0.8, rel=0.15)
    at = scene.from_gltf(np.asarray(bare.vertices))
    assert at[:, 0].min() > 0.9 and at[:, 0].max() < 2.1 and at[:, 2].min() > 0.7 and at[:, 2].max() < 1.7
    assert np.asarray(bare.visual.vertex_colors)[:, :3].max(0) == pytest.approx(scene.linear_colours(np.array([[180, 140, 90]]))[0], abs=1)
    document = json.loads(path.read_bytes()[20:20 + struct.unpack("<I", path.read_bytes()[12:16])[0]])
    assert [i["mimeType"] for i in document["images"]] == ["image/jpeg"]  # not made a PNG, many times as large


def test_a_texture_seen_all_over_stays_one_mesh(tmp_path):
    import trimesh
    import walls

    path = scene.write_survey_glb(walls.flat(tmp_path, walls.masonry(4, 2, 0.01), 4, 2), tmp_path / "s.glb", "Rilievo", [float(v) for v in walls.ORIGIN])
    assert len(trimesh.load(str(path), force="scene").geometry) == 1
