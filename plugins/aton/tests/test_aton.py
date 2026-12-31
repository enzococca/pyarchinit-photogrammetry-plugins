"""Publishing a chunk to an ATON server. The last tests need a running server:
PPG_TEST_ATON=http://localhost:8080 PPG_TEST_ATON_USERS=<its config/users.json> pytest."""
import json
import os
import urllib.request
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh

from ppg_aton.publish import AtonError, Server, prepare, publish


def make_chunk(tmp_path, origin=(500000.0, 4600000.0, 100.0)):
    data = tmp_path / "chunk.files"
    data.mkdir()
    box = trimesh.creation.box((1, 1, 0.2))
    box.apply_translation((origin[0] + 2, origin[1] + 3, origin[2]))
    box.export(data / "us1.ply")

    def export_model(path):
        ground = trimesh.creation.box((10, 8, 1))
        ground.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial())
        scene = trimesh.Scene(ground)
        scene.metadata = {"origin": list(origin), "crs": "EPSG:32633"}
        scene.export(path)
        return path

    return SimpleNamespace(label="Saggio A", crs="EPSG:32633", data_dir=data, export_model=export_model,
                           meta={"proxies": [{"name": "US1", "file": "us1.ply"}]},
                           product_path=lambda name: data / "us1.ply")


def test_prepare_places_units_on_the_model_and_hides_where_it_is(tmp_path):
    files, scene = prepare(make_chunk(tmp_path), "anna")
    assert set(files) == {"ppg/saggio-a/model.glb", "ppg/saggio-a/US1.glb"}
    assert scene["scenegraph"]["nodes"]["main"]["urls"] == ["anna/ppg/saggio-a/model.glb"]
    assert scene["semanticgraph"]["nodes"]["US1"]["urls"] == ["anna/ppg/saggio-a/US1.glb"]
    for data in files.values():
        assert b"32633" not in data and b"500000" not in data
    unit = trimesh.load(trimesh.util.wrap_as_stream(files["ppg/saggio-a/US1.glb"]), file_type="glb", force="mesh")
    assert np.allclose(unit.bounds.mean(axis=0), (2, 0, -3), atol=1e-5)  # Y up, around the model's centre


def test_prepare_without_a_model_is_refused(tmp_path):
    chunk = make_chunk(tmp_path)
    chunk.product_path = lambda name: None
    with pytest.raises(AtonError, match="modello"):
        prepare(chunk, "anna")


def test_plain_http_to_another_machine_is_refused():
    with pytest.raises(AtonError, match="https"):
        Server("http://aton.example.org", "anna", "x")
    Server("http://localhost:8080", "anna", "x")
    Server("http://192.168.1.20:8080", "anna", "x")  # the local network of the group
    Server("https://aton.example.org", "anna", "x")


live = pytest.mark.skipif(not os.environ.get("PPG_TEST_ATON"), reason="no ATON server")


def login():
    user = json.load(open(os.environ["PPG_TEST_ATON_USERS"]))[0]
    return os.environ["PPG_TEST_ATON"], user["username"], user["password"]


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.read()


@live
def test_published_scene_is_served_and_publishing_again_keeps_its_address(tmp_path):
    url, user, password = login()
    server = Server(url, user, password)
    chunk = make_chunk(tmp_path)
    report = publish(chunk, server)
    assert report["units"] == 1 and report["url"] == f"{url}/s/{report['sid']}"
    assert get(report["url"])
    scene = json.loads(get(f"{url}/api/v2/scenes/{report['sid']}"))
    for u in scene["scenegraph"]["nodes"]["main"]["urls"] + scene["semanticgraph"]["nodes"]["US1"]["urls"]:
        assert get(f"{url}/collections/{u}")[:4] == b"glTF"
    chunk.meta["proxies"] = []
    again = publish(chunk, Server(url, user, password), sid=report["sid"])
    assert again["sid"] == report["sid"]
    assert json.loads(get(f"{url}/api/v2/scenes/{report['sid']}"))["semanticgraph"]["nodes"] == {}


@live
def test_a_wrong_password_is_said():
    url, user, _ = login()
    with pytest.raises(AtonError, match="password"):
        Server(url, user, "no").login()


def test_the_survey_shows_its_photos_as_they_are(tmp_path):
    """A material without ``metallicFactor`` is a metal for glTF: black in a viewer without reflections."""
    files, _ = prepare(make_chunk(tmp_path), "anna")
    data = files["ppg/saggio-a/model.glb"]
    doc = json.loads(data[20:20 + int.from_bytes(data[12:16], "little")])
    assert doc["materials"] and "KHR_materials_unlit" in doc["extensionsUsed"]
    for m in doc["materials"]:
        assert "KHR_materials_unlit" in m["extensions"]
        assert m["pbrMetallicRoughness"]["metallicFactor"] == 0
