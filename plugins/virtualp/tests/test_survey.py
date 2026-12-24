"""The photogrammetric model of the chunk, as it is today, under the units."""
import numpy as np
import trimesh
from ppg_virtualp.deck import generate
from ppg_virtualp.parts import SURVEY, write_parts
from ppg_virtualp.records import em_document
from test_parts import EAST, HIGH, NORTH, chunk_with, loaded


def with_model(chunk, tmp_path):
    """A flat coloured ground of 100 x 100 m around the units, as the model of the chunk."""
    x, y = np.meshgrid(np.linspace(-50, 50, 101), np.linspace(-50, 50, 101))
    v = np.column_stack([x.ravel() + EAST, y.ravel() + NORTH, np.full(x.size, HIGH)])
    i = np.arange(x.size).reshape(x.shape)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    f = np.vstack([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    colours = np.tile([200, 40, 40, 255], (len(v), 1)).astype(np.uint8)
    trimesh.Trimesh(v, f, vertex_colors=colours, process=False).export(tmp_path / "model.ply", encoding="binary")
    chunk.products = {"model": "model.ply"}
    chunk.transform = np.eye(4)
    chunk.product_path = lambda name: tmp_path / chunk.products[name] if name in chunk.products else None
    return chunk


def test_the_model_around_the_units_goes_textured(tmp_path):
    chunk = with_model(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path)
    notes = []
    parts = write_parts(chunk, tmp_path / "out", notes)
    assert [p["stem"] for p in parts] == ["1.US1", SURVEY] and not notes
    ground = loaded(tmp_path / "out" / "EM" / "proxies" / f"{SURVEY}.glb")
    assert max(ground.extents[0], ground.extents[2]) < 10  # only around the unit of 2 x 3 m
    assert np.isclose(ground.centroid[0], 0, atol=1)
    image = np.asarray(ground.visual.material.baseColorTexture.convert("RGB"), float)
    lit = image[image.sum(axis=2) > 30]
    assert lit[:, 0].mean() > 150 and lit[:, 1].mean() < 90


def test_real_units_become_a_veil_over_the_model(tmp_path):
    chunk = with_model(chunk_with(tmp_path, ("1.US1", "1", "US"), ("USVs1", "1", "USVs")), tmp_path)
    parts = write_parts(chunk, tmp_path / "out", [])
    nodes = {n["name"]: n for n in em_document("x", parts)["graphs"]["progetto"]["nodes"]}
    assert nodes["1.US1"]["data"]["velo"] and not nodes["USVs1"]["data"].get("velo")
    assert nodes[SURVEY]["data"]["stato_di_fatto"] and nodes[SURVEY]["data"]["unita_tipo"] == "Stato di fatto"


def test_without_a_model_nothing_changes(tmp_path):
    parts = write_parts(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path / "out", [])
    assert [p["stem"] for p in parts] == ["1.US1"]
    assert not em_document("x", parts)["graphs"]["progetto"]["nodes"][0]["data"].get("velo")


def test_the_model_alone_is_not_a_presentation(tmp_path):
    import pytest
    from ppg_virtualp.deck import NothingToShow

    with pytest.raises(NothingToShow):
        generate(with_model(chunk_with(tmp_path), tmp_path), tmp_path / "virtualp", "x")


def test_without_open3d_the_units_go_and_the_note_says_what_to_install(tmp_path, monkeypatch):
    import sys

    chunk = with_model(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path)
    monkeypatch.setitem(sys.modules, "open3d", None)  # not installed
    notes = []
    assert [p["stem"] for p in write_parts(chunk, tmp_path / "out", notes)] == ["1.US1"]
    assert len(notes) == 1 and "pyarchinit-photogrammetry[mesh]" in notes[0]
