"""The units of a project as VirtualP reads them: one GLB per proxy and an em.json."""
import re
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh
from ppg_virtualp.parts import write_parts
from ppg_virtualp.records import em_document
from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit
from pyarchinit_photogrammetry.pyarchinit.demo_db import DEMO_SITE, create_demo_database

EAST, NORTH, HIGH = 470807.0, 2574528.0, 469.0


def chunk_with(tmp_path, *units):
    """A chunk with one box proxy of 2 x 3 x 1 m for each (name, us, tipo), one beside the other."""
    (tmp_path / "proxies").mkdir(parents=True, exist_ok=True)
    entries = []
    for i, (name, us, tipo) in enumerate(units):
        box = trimesh.creation.box(extents=(2, 3, 1))
        box.apply_translation((EAST + 5 * i, NORTH, HIGH + 0.5))
        box.export(tmp_path / "proxies" / f"p{i}.ply")
        entries.append({"name": name, "us": us, "area": "1", "tipo": tipo, "sito": DEMO_SITE,
                        "file": f"proxies/p{i}.ply", "volume_m3": 6.0})
    return SimpleNamespace(data_dir=tmp_path, meta={"proxies": entries}, label="rilievo")


def loaded(path):
    return trimesh.load(path, force="mesh")


def graph(document):
    g = document["graphs"][document["active_graph_id"]]
    return {n["name"]: n for n in g["nodes"]}, g["edges"]


def test_two_proxies_become_two_glb(tmp_path):
    notes = []
    parts = write_parts(chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US")), tmp_path / "out", notes)
    assert [p["stem"] for p in parts] == ["1.US1", "1.US2"] and not notes
    a, b = (loaded(tmp_path / "out" / "EM" / "proxies" / f"{p['stem']}.glb") for p in parts)
    assert np.allclose(a.extents, (2, 1, 3), atol=1e-3)  # Z of the project is Y of the GLB
    assert np.abs(np.vstack([a.vertices, b.vertices])).max() < 1000  # not the coordinates of the map
    assert np.isclose(min(a.bounds[0][1], b.bounds[0][1]), 0, atol=1e-3)  # the lowest point on the ground
    assert np.isclose(b.centroid[0] - a.centroid[0], 5, atol=1e-3)


def test_names_are_safe_and_distinct(tmp_path):
    chunk = chunk_with(tmp_path, ("1.US 3", "3", "US"), ("1.US/3", "3", "US"), ("1.US/3", "3", "US"),
                       ("muro città", "4", "USM"))
    parts = write_parts(chunk, tmp_path / "out", [])
    stems = [p["stem"] for p in parts]
    assert len(set(s.lower() for s in stems)) == 4 and all(re.fullmatch(r"[A-Za-z0-9._-]+", s) for s in stems)
    assert sorted(f.stem for f in (tmp_path / "out" / "EM" / "proxies").glob("*.glb")) == sorted(stems)
    assert sorted(graph(em_document("x", parts))[0]) == sorted(stems)


def test_a_missing_file_is_noted_and_the_rest_goes(tmp_path):
    chunk = chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US"))
    (tmp_path / "proxies" / "p0.ply").unlink()
    notes = []
    assert [p["stem"] for p in write_parts(chunk, tmp_path / "out", notes)] == ["1.US2"]
    assert len(notes) == 1 and "1.US1" in notes[0]


@pytest.fixture(scope="module")
def pa(tmp_path_factory):
    cfg = create_demo_database(tmp_path_factory.mktemp("pa"), demo_content=False)
    return PyArchInit.connect(config_path=cfg)


def test_em_json_has_phases_and_relations(tmp_path, pa):
    parts = write_parts(chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.USM2", "2", "USM"), ("1.US3", "3", "US")),
                        tmp_path / "out", [])
    nodes, edges = graph(em_document("Saggio", parts, pa, DEMO_SITE))
    us1 = nodes["1.US1"]
    assert us1["data"]["definizione"] == "Strato di crollo" and us1["description"] == "Crollo del muro USM 2"
    epochs = [n for n in nodes.values() if n["node_type"] == "EpochNode"]
    assert [(e["data"]["periodo"], e["data"]["fase"]) for e in epochs] == [("I", "1")]
    kinds = {(e["source"], e["edge_type"], e["target"]) for e in edges}
    assert (us1["id"], "has_first_epoch", epochs[0]["id"]) in kinds
    assert (us1["id"], "overlies", nodes["1.US3"]["id"]) in kinds
    assert (nodes["1.USM2"]["id"], "abuts", nodes["1.US3"]["id"]) in kinds
    assert len([e for e in edges if e["edge_type"] == "overlies"]) == 1  # "coperto da" is the same relation


def test_hypotheses_are_marked(tmp_path):
    parts = write_parts(chunk_with(tmp_path, ("USVs1", "1", "USVs")), tmp_path / "out", [])
    parts[0]["entry"]["look"] = {"epoch": "Umm an-Nar"}  # the epoch of a hypothesis without a form
    nodes, edges = graph(em_document("x", parts))
    assert nodes["USVs1"]["node_type"] == "USVs" and nodes["USVs1"]["data"]["unita_tipo"] == "USVs"
    assert edges and nodes["Umm an-Nar"]["data"]["periodo"] == "Umm an-Nar"


def test_every_unit_is_a_node_virtualp_reads(tmp_path):
    """VirtualP skips node types it does not know (USM among them): the unit type stays in the data."""
    parts = write_parts(chunk_with(tmp_path, ("1.USM1", "1", "USM"), ("WSU2", "2", "WSU"), ("USVn3", "3", "USVn")),
                        tmp_path / "out", [])
    nodes = graph(em_document("x", parts))[0]
    assert [(n["node_type"], n["data"]["unita_tipo"]) for n in nodes.values()] == [
        ("US", "USM"), ("US", "WSU"), ("USVn", "USVn")]


def test_every_kind_of_hypothesis_is_one_virtualp_reads(tmp_path):
    parts = write_parts(chunk_with(tmp_path, ("USVc1", "1", "USVc"), ("USVB2", "2", "USVB")), tmp_path / "out", [])
    nodes = graph(em_document("x", parts))[0]
    assert [(n["node_type"], n["data"]["unita_tipo"]) for n in nodes.values()] == [("USVs", "USVc"), ("USVs", "USVB")]
