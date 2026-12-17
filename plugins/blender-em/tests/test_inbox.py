"""The proxies modelled in Blender back into the chunk: measured as the program measures its own,
paired with their units, the files of the inbox taken away."""
from __future__ import annotations

import json

import numpy as np
import pytest
from samples import ORIGIN, emjson, project

from ppg_blender_em import emjson as em
from ppg_blender_em import inbox, scene


def _box(x0, y0, z0, x1, y1, z1):
    import trimesh

    return trimesh.creation.box(bounds=[[x0, y0, z0], [x1, y1, z1]])


def _send(folders, name, mesh, shift, node_id=None):
    """A proxy as the live script in Blender sends it: Y-up, shifted, with its description."""
    import trimesh

    folder = inbox.inbox(folders)
    folder.mkdir(parents=True, exist_ok=True)
    local = scene.to_gltf(np.asarray(mesh.vertices) - np.asarray(shift))
    trimesh.Trimesh(local, mesh.faces, process=False).export(str(folder / f"{name}.glb"))
    (folder / f"{name}.json").write_text(json.dumps({"name": name, "node_id": node_id, "shift": list(shift)}),
                                         encoding="utf-8")


def test_measures_of_a_solid_and_of_an_open_mesh():
    box = _box(0, 0, 10, 2, 3, 10.5)
    m = inbox.measure(box.vertices, box.faces)
    assert m["closed"] and m["volume_m3"] == pytest.approx(3.0) and m["area_m2"] == pytest.approx(6.0)
    assert m["z_top"] == pytest.approx([10.5, 10.5]) and m["z_bottom"] == pytest.approx([10.0, 10.0])
    # the top taken away (a hole of two triangles) is closed first
    top = np.asarray(box.face_normals)[:, 2] > 0.5
    m = inbox.measure(box.vertices, box.faces[~top])
    assert m["closed"] and m["volume_m3"] == pytest.approx(3.0) and m["z_top"] == pytest.approx([10.5, 10.5])
    # a sheet has no volume
    sheet = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0.0]])
    m = inbox.measure(sheet, [[0, 1, 2], [0, 2, 3]])
    assert not m["closed"] and m["volume_m3"] == 0.0 and m["area_m2"] == pytest.approx(1.0)


def _joined(*meshes):
    import trimesh

    m = trimesh.util.concatenate(list(meshes))
    return m.vertices, m.faces


def test_solids_that_touch_are_closed():
    """A wall and a block on it share an edge of four faces, or a whole side: each is closed."""
    wall, block = _box(0, 0, 0, 2, 1, 3), _box(0, 0, 3, 2, 1, 4)
    m = inbox.measure(*_joined(wall, block))
    assert m["closed"] and not m["approximate"] and m["volume_m3"] == pytest.approx(8) and m["z_top"][1] == pytest.approx(4)
    along_an_edge = _box(2, 1, 0, 3, 2, 3)
    m = inbox.measure(*_joined(wall, along_an_edge))
    assert m["closed"] and not m["approximate"] and m["volume_m3"] == pytest.approx(9)
    hollow = _box(.5, .25, 1, 1.5, .75, 2)
    hollow.invert()
    m = inbox.measure(*_joined(wall, hollow))  # a void within is no second solid
    assert m["closed"] and not m["approximate"] and m["volume_m3"] == pytest.approx(5.5)


def test_solids_that_overlap_have_an_approximate_volume():
    wall = _box(0, 0, 0, 2, 1, 3)
    m = inbox.measure(*_joined(wall, _box(0, 0, 2, 2, 1, 4)))  # 1 m in the wall: 6 + 4 - 2
    assert m["closed"] and m["approximate"] and m["volume_m3"] == pytest.approx(8, rel=0.01)
    turned = _box(0, 0, 3, 2, 1, 4)
    turned.invert()
    m = inbox.measure(*_joined(wall, turned))  # inside out, it would be taken away
    assert m["approximate"] and m["volume_m3"] == pytest.approx(8, rel=0.01)
    flipped = _box(0, 0, 0, 2, 1, 3)
    faces = np.array(flipped.faces)
    faces[0] = faces[0][::-1]  # a single face the wrong way: the signed volume would be 5, or 7
    m = inbox.measure(flipped.vertices, faces)
    assert m["closed"] and m["approximate"] and m["volume_m3"] == pytest.approx(6, rel=0.01)
    far = np.array([300000.0, 4500000.0, 100.0])
    v, f = _joined(wall, _box(0, 0, 3, 2, 1, 4))
    assert inbox.measure(v + far, f)["volume_m3"] == pytest.approx(8, abs=1e-4)


def _crossing() -> list:
    """Two closed bodies in one piece whose surface goes through itself, with their true volume."""
    import trimesh

    # a dug US of 10 x 10 m: its lower face, a plane 1 m under the upper one, rises above it towards a corner
    side = np.linspace(0, 10, 21)
    x, y = (g.ravel() for g in np.meshgrid(side, side, indexing="ij"))
    deep = -0.5 + np.maximum(x + y - 14, 0) * 0.3
    k = np.arange(441).reshape(21, 21)
    a, b, c, d = (q.ravel() for q in (k[:-1, :-1], k[1:, :-1], k[1:, 1:], k[:-1, 1:]))
    up = np.r_[np.c_[a, b, c], np.c_[a, c, d]]
    rim = np.r_[k[:, 0], k[-1, 1:], k[-2::-1, -1], k[0, -2:0:-1]]
    after = np.roll(rim, -1)
    dug = trimesh.Trimesh(np.r_[np.c_[x, y, 0 * x], np.c_[x, y, deep]],
                          np.r_[up, up[:, ::-1] + 441, np.c_[rim, rim + 441, after + 441], np.c_[rim, after + 441, after]], process=True)
    fine = (np.arange(4000) + .5) / 400
    solid = np.abs(-0.5 + np.maximum(fine[:, None] + fine[None] - 14, 0) * 0.3).mean() * 100
    # an extruded bow-tie: its two halves turn opposite ways
    tie = np.array([[0, 0], [2, 2], [2, 0], [0, 2]], float)
    tie = trimesh.Trimesh(np.r_[np.c_[tie, np.zeros(4)], np.c_[tie, np.ones(4)]],
                          [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], *(t for i in range(4) for j in [(i + 1) % 4] for t in ([i, j, j + 4], [i, j + 4, i + 4]))],
                          process=True)
    return [(dug, solid), (tie, 2.0)]


def test_one_body_that_crosses_itself():
    """Watertight and in one piece, and still its signed volume is wrong."""
    for body, true in _crossing():
        assert body.is_watertight and inbox._one_piece(body) and abs(abs(body.volume) - true) > 0.5
        m = inbox.measure(body.vertices, body.faces)
        assert m["closed"] and m["approximate"] and not m["unchecked"] and m["volume_m3"] == pytest.approx(true, rel=0.02)
    wall = _box(0, 0, 0, 2, 1, 3).subdivide()
    m = inbox.measure(wall.vertices, wall.faces)
    assert m["volume_m3"] == pytest.approx(6) and not m["approximate"] and not m["unchecked"]


def test_a_body_too_large_to_check_is_said(tmp_path, monkeypatch):
    from ppg_blender_em import BlenderEmPlugin, rows_for

    doc, em_path = project(tmp_path, model=False), tmp_path / "s.em.json"
    emjson(em_path, units=[("1", "US", "1"), ("1", "USM", "2")])
    folders = scene.project_folders(emjson=em_path)
    monkeypatch.setattr(inbox, "CHECKED_FACES", 11)
    _send(folders, "1.US1", _box(0, 0, 0, 2, 1, 3), [0, 0, 0])
    report = inbox.take(doc.chunk, folders, em.load(em_path))
    entry = next(e for e in doc.chunk.meta["proxies"] if e["name"] == "US1")
    assert entry["approximate"] is True and entry["unchecked"] is True and entry["volume_m3"] == pytest.approx(6)
    assert report["unchecked"] == ["US1"] and report["approximate"] == [] and "non controllato" in BlenderEmPlugin._take_text(report)
    assert "non controllato" in next(r for r in rows_for(doc.chunk, em.load(em_path)) if r["name"] == "1.US1")["info"]
    parts = _joined(_box(0, 0, 0, 2, 2, 2), _box(1, 0, 0, 3, 2, 2))  # in more pieces it is looked at all the same
    assert inbox.measure(*parts)["volume_m3"] == pytest.approx(12, rel=0.01) and not inbox.measure(*parts)["unchecked"]


def test_what_is_approximate_is_said_and_then_not(tmp_path):
    import trimesh
    from ppg_blender_em import BlenderEmPlugin

    doc = project(tmp_path, model=False)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    x0, y0, z0 = ORIGIN
    lower, upper = _box(x0, y0, z0, x0 + 2, y0 + 1, z0 + 3), _box(x0, y0, z0 + 2, x0 + 2, y0 + 1, z0 + 4)
    _send(folders, "US1", trimesh.util.concatenate([lower, upper]), [x0, y0, z0])
    report = inbox.take(doc.chunk, folders)
    entry = next(e for e in doc.chunk.meta["proxies"] if e["name"] == "US1")
    assert report["approximate"] == ["US1"] and entry["approximate"] is True and "US1" in BlenderEmPlugin._take_text(report).split("\n")[-1]
    _send(folders, "US1", lower, [x0, y0, z0])
    report = inbox.take(doc.chunk, folders)
    assert not report["approximate"] and "approximate" not in next(e for e in doc.chunk.meta["proxies"] if e["name"] == "US1")


def test_what_arrives_while_one_is_read_is_not_deleted(tmp_path, monkeypatch):
    doc = project(tmp_path, model=False)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    x0, y0, z0 = ORIGIN
    _send(folders, "US1", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 1), [x0, y0, z0])
    measure = inbox.measure

    def meanwhile(*args):
        monkeypatch.setattr(inbox, "measure", measure)
        _send(folders, "US1", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 2), [x0, y0, z0], node_id="altro")
        return measure(*args)

    monkeypatch.setattr(inbox, "measure", meanwhile)
    inbox.take(doc.chunk, folders)
    assert len(inbox.pending(folders)) == 1
    inbox.take(doc.chunk, folders)
    assert next(e for e in doc.chunk.meta["proxies"] if e["name"] == "US1")["volume_m3"] == pytest.approx(2, abs=1e-4)


def test_take_the_proxies_sent_from_blender(tmp_path):
    doc = project(tmp_path, model=False)
    chunk = doc.chunk
    chunk.meta["proxies"][1]["id_media"] = 7  # USM 2 published in PyArchInit
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    ids = emjson(em_path, units=[("1", "US", "1"), ("1", "USM", "2"), ("1", "US", "3"), ("1", "USVs", "101")])
    matrix = em.load(em_path)
    folders = scene.project_folders(emjson=em_path)
    shift = [ORIGIN[0], ORIGIN[1], ORIGIN[2] - 1.0]
    x0, y0, z0 = ORIGIN
    # USM 2 modelled again in Blender, under the code of the graph EMtools puts before the names
    _send(folders, "SCAVO.1.USM2", _box(x0 + 1.8, y0 + 0.5, z0 - 0.4, x0 + 2.9, y0 + 2.5, z0 + 0.2), shift)
    # a virtual unit modelled in Blender, by the id of its node
    usv = next(k for k, v in ids.items() if v[2] == "101")
    _send(folders, "Cube.001", _box(x0 + 4.0, y0 + 0.5, z0, x0 + 5.0, y0 + 1.5, z0 + 2.0), shift, node_id=usv)
    # a mesh that does not read stays in the inbox
    (inbox.inbox(folders) / "broken.glb").write_bytes(b"not a glb")
    (inbox.inbox(folders) / "broken.json").write_text("{}", encoding="utf-8")
    assert [p.stem for p in inbox.pending(folders)] == ["Cube.001", "SCAVO.1.USM2", "broken"]
    report = inbox.take(chunk, folders, matrix)
    assert report["taken"] == ["USVs101", "USM2"] and report["replaced"] == ["USM2"]
    assert report["republish"] == ["USM2"] and list(report["errors"]) == ["broken.glb"]
    assert [p.stem for p in inbox.pending(folders)] == ["broken"]
    entries = {e["name"]: e for e in chunk.meta["proxies"]}
    assert list(entries) == ["US1", "USM2", "US3", "USVs101"]
    usm2 = entries["USM2"]
    assert usm2["base"] == "blender" and usm2["closed"] and usm2["id_media"] == 7 and usm2["sito"] == "Scavo"
    assert usm2["volume_m3"] == pytest.approx(1.1 * 2.0 * 0.6) and usm2["area_m2"] == pytest.approx(2.2)
    assert usm2["z_top"] == pytest.approx([z0 + 0.2] * 2) and usm2["z_bottom"] == pytest.approx([z0 - 0.4] * 2)
    assert entries["USVs101"]["tipo"] == "USVs" and entries["USVs101"]["us"] == "101"
    # in the world, beside the other proxies
    import trimesh

    mesh = trimesh.load(str(chunk.data_dir / usm2["file"]), process=False, force="mesh")
    assert np.asarray(mesh.vertices).min(0) == pytest.approx([x0 + 1.8, y0 + 0.5, z0 - 0.4], abs=1e-4)
    # the next export writes them with the names of their nodes
    out = scene.export_project(chunk, folders, matrix, survey=False)
    assert "1.USVs101" in out["written"] and "1.USM2" in out["written"]


@pytest.mark.parametrize("name, area", [("2.US1", "2"), ("2.US1", None), ("2.US1-2", "2"), ("02.US1", "02"), ("02.US1", None), ("2.US1", "02")])
def test_the_proxy_the_program_named_with_its_area_is_replaced(tmp_path, name, area):
    """US 1 of two areas in one chunk: the program calls the second with its area, and gives it no node."""
    doc = project(tmp_path, model=False)
    entries = doc.chunk.meta["proxies"]
    assert (entries[0]["name"], entries[0]["area"]) == ("US1", "1")
    entries.append({**entries[0], "name": name, "area": area, "file": f"proxies/{name}.ply", "ppg_id": "poly-7"})
    entries[-1].pop("node_id", None)
    first = dict(entries[0])
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    ids = emjson(em_path, units=[("1", "US", "1"), ("2", "US", "1")])
    folders = scene.project_folders(emjson=em_path)
    x0, y0, z0 = ORIGIN
    _send(folders, "2.US1", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 1), [x0, y0, z0])
    report = inbox.take(doc.chunk, folders, em.load(em_path))
    entries = doc.chunk.meta["proxies"]
    assert report["taken"] == report["replaced"] == [name] and len(entries) == 4 and len({e["file"] for e in entries}) == 4
    second = entries[-1]
    assert (second["name"], second["area"], second["file"], second["ppg_id"]) == (name, "2", f"proxies/{name}.ply", "poly-7")
    assert ids[second["node_id"]][0] == "2" and second["volume_m3"] == pytest.approx(1.0)
    assert entries[0] == first
    # and that of area 1 finds its own
    _send(folders, "1.US1", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 2), [x0, y0, z0])
    assert inbox.take(doc.chunk, folders, em.load(em_path))["taken"] == ["US1"] and len(doc.chunk.meta["proxies"]) == 4


def _solids(chunk) -> dict:
    """The height of the solid each entry of the chunk has in its file."""
    import trimesh

    return {e["name"]: round(float(np.ptp(np.asarray(trimesh.load(str(chunk.data_dir / e["file"]), process=False, force="mesh").vertices)[:, 2])), 2)
            for e in chunk.meta["proxies"]}


@pytest.mark.parametrize("saved", [True, False])
def test_numbers_exchanged_in_the_program_keep_both_solids(tmp_path, saved):
    """US 1 and US 3 exchanged: the program leaves each solid in the file it had, called as the other one."""
    import pyarchinit_photogrammetry as ppg

    doc = project(tmp_path, model=False)
    one, _, three = entries = doc.chunk.meta["proxies"]
    files = [e["file"] for e in entries]
    one.update(name="US3", us="3")
    three.update(name="US1", us="1")
    if saved:
        doc.save()
    before = _solids(doc.chunk)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    x0, y0, z0 = ORIGIN
    _send(folders, "1.US1", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 7), [x0, y0, z0])
    assert inbox.take(doc.chunk, folders)["replaced"] == ["US1"]
    assert [e["file"] for e in doc.chunk.meta["proxies"]] == files
    assert _solids(doc.chunk) == {**before, "US1": 7.0}
    assert sorted(f.name for f in (doc.chunk.data_dir / "proxies").iterdir()) == ["US1.ply", "US3.ply", "USM2.ply"]
    doc.save()
    assert _solids(ppg.Document.open(doc.path).chunks[0]) == {**before, "US1": 7.0}


def test_a_new_proxy_takes_no_file_of_another(tmp_path):
    """US 1 became 9 and its solid stayed in US1.ply; a file nobody names may be of the project as it was saved."""
    doc = project(tmp_path, model=False)
    entries = doc.chunk.meta["proxies"]
    entries[0].update(name="US9", us="9")
    (doc.chunk.data_dir / "proxies" / "us12.PLY").write_bytes(b"of another unit")
    before = _solids(doc.chunk)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    x0, y0, z0 = ORIGIN
    for name in ("1.US1", "1.US12", "1.US13"):
        _send(folders, name, _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 7), [x0, y0, z0])
    assert not inbox.take(doc.chunk, folders)["replaced"]
    assert _solids(doc.chunk) == {**before, "US1": 7.0, "US12": 7.0, "US13": 7.0}
    assert {e["name"]: e["file"] for e in doc.chunk.meta["proxies"][3:]} == {
        "US1": "proxies/US1-2.ply", "US12": "proxies/US12-2.ply", "US13": "proxies/US13.ply"}
    assert (doc.chunk.data_dir / "proxies" / "us12.PLY").read_bytes() == b"of another unit"


@pytest.mark.parametrize("file", ["proxies/US3.ply", "", None, "proxies/US1.obj", "../fuori.ply"])
def test_a_proxy_without_a_file_of_its_own_gets_one(tmp_path, file):
    """Two entries on one file, none, one that is no PLY, one outside the chunk."""
    doc = project(tmp_path, model=False)
    entries = doc.chunk.meta["proxies"]
    before = _solids(doc.chunk)
    entries[0]["file"] = file
    folders = scene.project_folders(root=tmp_path / "Scavo")
    x0, y0, z0 = ORIGIN
    _send(folders, "1.US1", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 7), [x0, y0, z0])
    assert inbox.take(doc.chunk, folders)["replaced"] == ["US1"]
    assert doc.chunk.meta["proxies"][0]["file"] == "proxies/US1-2.ply"  # US1.ply is on the disk
    assert _solids(doc.chunk) == {**before, "US1": 7.0}


def test_without_a_matrix_the_name_says_the_unit(tmp_path):
    doc = project(tmp_path, model=False)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    x0, y0, z0 = ORIGIN
    _send(folders, "2.US15", _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 1), [x0, y0, z0])
    report = inbox.take(doc.chunk, folders, None)
    assert report["taken"] == ["US15"]
    entry = doc.chunk.meta["proxies"][-1]
    assert (entry["area"], entry["tipo"], entry["us"]) == ("2", "US", "15")
    assert entry["volume_m3"] == pytest.approx(1.0)


def test_what_is_virtual_stays_virtual(tmp_path):
    """The flag of an entry, the attribute of a unit and the type each make a hypothesis."""
    doc = project(tmp_path, model=False)
    entries = doc.chunk.meta["proxies"]
    entries[2]["virtual"] = True  # US 3
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path, units=[("1", "US", "1"), ("1", "USM", "2"), ("1", "US", "3"), ("1", "US", "8"), ("1", "USVs", "9")])
    raw = json.loads(em_path.read_text(encoding="utf-8"))
    for n in raw["graphs"]["Scavo"]["nodes"]:
        if n["name"] == "1.US8":
            n["data"]["virtual"] = True
    em_path.write_text(json.dumps(raw), encoding="utf-8")
    folders = scene.project_folders(emjson=em_path)
    x0, y0, z0 = ORIGIN
    for name in ("1.US1", "1.US3", "1.US8", "1.USVs9"):
        _send(folders, name, _box(x0, y0, z0, x0 + 1, y0 + 1, z0 + 1), [x0, y0, z0])
    inbox.take(doc.chunk, folders, em.load(em_path))
    assert {e["name"]: e.get("virtual") for e in doc.chunk.meta["proxies"]} == {
        "US1": None, "USM2": None, "US3": True, "US8": True, "USVs9": True}


def test_measured_without_networkx():
    """The program carries no networkx (trimesh's own repair needs it): the measures do without."""
    import subprocess
    import sys

    code = ("import sys; sys.modules['networkx'] = None\n"
            "import numpy as np, trimesh\n"
            "from ppg_blender_em.inbox import measure\n"
            "box = trimesh.creation.box(bounds=[[0, 0, 0], [2, 3, 0.5]])\n"
            "top = np.asarray(box.face_normals)[:, 2] > 0.5\n"
            "m = measure(box.vertices, box.faces[~top])\n"
            "print(m['closed'], round(m['volume_m3'], 6))\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, close_fds=False)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.split() == ["True", "3.0"]
