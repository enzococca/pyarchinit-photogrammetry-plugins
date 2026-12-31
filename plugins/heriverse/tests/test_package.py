"""The ZIP Heriverse imports, made from an EM project folder."""
import json
import struct
import zipfile

import pytest

from ppg_heriverse.package import HeriverseError, package


def glb(extras) -> bytes:
    body = json.dumps({"asset": {"version": "2.0"}, "scenes": [{"extras": extras}],
                       "nodes": [{"name": "n", "extras": extras}]}).encode()
    body += b" " * (-len(body) % 4)
    binary = b"\x01\x02\x03\x04"
    chunks = struct.pack("<II", len(body), 0x4E4F534A) + body + struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def glb_json(data: bytes) -> dict:
    size = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + size])


def node(nid, kind, name, **data):
    return {"id": nid, "node_type": kind, "name": name, "description": "", "data": data}


def edge(kind, source, target):
    return {"id": f"{source}_{kind}_{target}", "edge_type": kind, "source": source, "target": target}


def make_project(tmp_path, epochs=True, proxies=("u1", "u2")):
    root = tmp_path / "progetto"
    (root / "EM" / "proxies").mkdir(parents=True)
    (root / "RB" / "trincea").mkdir(parents=True)
    nodes = [node("u1", "US", "1.US1", us="1"), node("u2", "US", "1.US2", us="2"),
             node("g", "geo_position", "geo", shift_x=500000.0, shift_y=4600000.0, epsg="32633"),
             node("a", "author", "Mario Rossi"),
             node("d", "document", "D.01", url="/Users/x/DosCo/D01.pdf"),
             node("l", "link", "sito", url="https://example.org/d02.pdf", url_type="External link")]
    edges = [edge("overlies", "u1", "u2"), edge("has_linked_resource", "d", "l"), edge("has_author", "u1", "a")]
    if epochs:
        nodes += [node("e1", "EpochNode", "Fase 1", start_time=-200, end_time=0, color="#ff0000"),
                  node("e2", "EpochNode", "Fase 2", start_time=1, end_time=300, color="#00ff00")]
        edges += [edge("has_first_epoch", "u1", "e2"), edge("has_first_epoch", "u2", "e1")]
    doc = {"header": {"format": "em.json"}, "active_graph_id": "sito",
           "graphs": {"sito": {"graph_id": "sito", "name": "Sito", "description": "d", "nodes": nodes, "edges": edges},
                      "shelf": {"graph_id": "shelf", "name": "Shelf", "data": {"em_collection": "shelf"},
                                "nodes": [], "edges": []}}}
    (root / "EM" / "sito.em.json").write_text(json.dumps(doc))
    objects = []
    secret = {"crs": "EPSG:32633", "shift": [500000.0, 4600000.0, 0.0]}
    for nid in proxies:
        name = {"u1": "1.US1", "u2": "1.US2"}.get(nid, nid)
        (root / "EM" / "proxies" / f"{name}.glb").write_bytes(glb(secret))
        objects.append({"kind": "proxy", "name": name, "file": f"EM/proxies/{name}.glb", "node_id": nid,
                        "graph_id": "sito"})
    (root / "RB" / "trincea" / "trincea.glb").write_bytes(glb(secret))
    objects.append({"kind": "survey", "name": "Rilievo trincea", "file": "RB/trincea/trincea.glb"})
    (root / "ppg_scene.json").write_text(json.dumps({"objects": objects, "shift": secret["shift"]}))
    return root


def read(path):
    with zipfile.ZipFile(path) as z:
        return set(z.namelist()), json.loads(z.read("project.json")), {n: z.read(n) for n in z.namelist()}


def test_zip_holds_the_project_the_proxies_and_the_survey(tmp_path):
    report = package(make_project(tmp_path), tmp_path / "s.zip")
    names, doc, _ = read(tmp_path / "s.zip")
    assert names == {"project.json", "proxies/1.US1.glb", "proxies/1.US2.glb", "models/trincea.glb"}
    assert doc["version"] == "1.5"
    assert list(doc["graphs"]) == ["sito"]  # the shelf of the em.json is not a study
    assert report["proxies"] == 2 and report["survey"] == 1


def test_units_are_shapes_with_their_proxy_and_the_survey_shows_in_every_epoch(tmp_path):
    package(make_project(tmp_path), tmp_path / "s.zip")
    graph = read(tmp_path / "s.zip")[1]["graphs"]["sito"]
    nodes, edges = graph["nodes"], graph["edges"]
    assert set(nodes["stratigraphic"]["US"]) == {"u1", "u2"}
    assert nodes["epochs"]["e1"]["type"] == "EpochNode"
    assert nodes["epochs"]["e1"]["data"]["start_time"] == -200
    (first,) = [e for e in edges["has_semantic_shape"] if e["from"] == "u1"]
    shape = nodes["semantic_shapes"][first["to"]]
    assert shape["type"] == "semantic_shape" and shape["data"]["url"] == "proxies/1.US1.glb"
    # one model per epoch: Heriverse dates a model by its epoch, and with several it takes the wrong one
    pairs = {e["from"]: e["to"] for e in edges["has_representation_model"]}
    assert set(pairs) == {"e1", "e2"} and len(set(pairs.values())) == 2 == len(nodes["representation_models"])
    for rm in pairs.values():
        (link,) = [e["to"] for e in edges["has_linked_resource"] if e["from"] == rm]
        assert nodes["links"][link]["data"] == {"url": "models/trincea.glb", "url_type": "3d_model"}
    assert [(e["from"], e["to"]) for e in edges["overlies"]] == [("u1", "u2")]
    assert graph["defaults"]["license"] == "CC-BY-NC-ND"


def test_nothing_private_goes_online(tmp_path):
    package(make_project(tmp_path), tmp_path / "s.zip")
    _, doc, files = read(tmp_path / "s.zip")
    text = json.dumps(doc)
    for private in ("500000", "4600000", "32633", "Mario Rossi", "/Users/x"):
        assert private not in text
    for name, data in files.items():
        if name.endswith(".glb"):
            assert "extras" not in json.dumps(glb_json(data))
            assert data.endswith(b"\x01\x02\x03\x04") and struct.unpack_from("<I", data, 8)[0] == len(data)
    # a web address stays
    assert doc["graphs"]["sito"]["nodes"]["links"]["l"]["data"]["url"] == "https://example.org/d02.pdf"


def test_what_will_not_be_seen_is_said(tmp_path):
    report = package(make_project(tmp_path, proxies=("u1", "ghost")), tmp_path / "s.zip")
    assert report["not_in_matrix"] == ["ghost"]
    assert report["without_proxy"] == ["1.US2"]
    assert report["without_epoch"] == []


def test_a_matrix_without_epochs_is_refused(tmp_path):
    with pytest.raises(HeriverseError, match="epoc"):
        package(make_project(tmp_path, epochs=False), tmp_path / "s.zip")
    assert not (tmp_path / "s.zip").exists()


def test_a_folder_that_is_not_an_em_project_is_refused(tmp_path):
    with pytest.raises(HeriverseError, match="ppg_scene.json"):
        package(tmp_path, tmp_path / "s.zip")


def test_epochs_without_years_are_said(tmp_path):
    root = make_project(tmp_path)
    path = root / "EM" / "sito.em.json"
    doc = json.loads(path.read_text())
    for n in doc["graphs"]["sito"]["nodes"]:
        if n["id"] == "e2":
            del n["data"]["start_time"]
    path.write_text(json.dumps(doc))
    assert package(root, tmp_path / "s.zip")["undated_epochs"] == ["Fase 2"]
