"""The plugin with a fake Roboflow server on 127.0.0.1 (``fake_roboflow.py``: the bright blobs of an image are the
objects), on a synthetic trench (``samples.py``): the ids and the key, the answers of models and Workflows, the tiles of
a run, the stones found and the one cut by the seam of two tiles joined, the retries and the errors (never with the
key in them), the files and the record of a run, the classes of the dense cloud, the tiles sent back to a project, the
pane and the layer in the window, the units, the command line."""
from __future__ import annotations

import json
import math
import os

import numpy as np
import pytest

import samples
from fake_roboflow import KEY, Server
from ppg_roboflow import access, client, detect, runs, tiles, upload


def _program_has(name: str) -> bool:
    from pyarchinit_photogrammetry.plugins.api import Context

    return hasattr(Context, name)


@pytest.fixture
def server():
    s = Server()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """The retries of the client never sleep in the tests."""
    monkeypatch.setattr(client.time, "sleep", lambda s: None)


def _detector(server, target="stones/1", mode="model", key=KEY, **kw):
    return detect.Detector(mode, target, server.url, key=key, **kw)


def _stone_at(objects, x, y):
    wx, wy = samples.world(x, y)
    return [o for o in objects if math.hypot(o["geometry"].centroid.x - wx, o["geometry"].centroid.y - wy) < 0.05]


def _a_run(ch, server, **kw):
    from ppg_roboflow import run_info

    the_plan = tiles.plan(ch.orthomosaic_path, resolution=0.01, tile=256, overlap=64)
    d = _detector(server, **kw)
    info = run_info({"threshold": 0.4}, {"name": "orthomosaic", "label": "Ortofoto"}, d)
    from ppg_roboflow import run_job

    run = run_job(ch, the_plan, info, d)
    runs.add(ch, run)
    return run


# ------------------------------------------------------------------ the plugin, the ids, the key
def test_the_plugin_in_the_program(tmp_path):
    from pyarchinit_photogrammetry.plugins import Manager

    manager = Manager(tmp_path / "plugins")
    manager.load()
    info = manager.get("roboflow")
    assert info is not None and info.active, info and info.error
    assert [a.title for a in manager.actions if a.plugin == "roboflow"] == ["Pannello Roboflow"]
    assert "roboflow" in manager.commands
    manager.unload()


def test_ids_the_key_and_where_the_tiles_go(monkeypatch):
    assert client.check_id("model", " cocci-scavo/3/ ") == "cocci-scavo/3"
    assert client.check_id("workflow", "mio-ws/cocci") == "mio-ws/cocci"
    for kind, bad in (("model", "cocci-scavo"), ("model", "a/b/3"), ("model", "cocci/v3"), ("workflow", "solo"),
                      ("project", "a/b/c"), ("model", "../x/1")):
        with pytest.raises(ValueError):
            client.check_id(kind, bad)
    assert access.api_key(None) is None and access.api_key("  k1  ") == "k1"
    monkeypatch.setenv("ROBOFLOW_API_KEY", "env-key-123")
    assert access.api_key("") == "env-key-123" and access.api_key("typed") == "typed"
    text = access.redact("https://x/m/1?api_key=abc123&confidence=40 and env-key-123 and {\"api_key\": \"zzz\"}")
    assert "abc123" not in text and "env-key-123" not in text and "zzz" not in text and "confidence=40" in text
    assert access.is_local("http://localhost:9001") and access.is_local("http://127.0.0.1:9001")
    assert access.is_local("http://192.168.1.20:9001") and access.is_local("http://[::1]:9001")
    assert not access.is_local("https://serverless.roboflow.com") or os.environ.get("PPG_TEST_OFFLINE")
    assert not access.is_local("https://8.8.8.8") and not access.is_local("not a url")
    assert "restano" in access.notice("http://localhost:9001") and "crediti" in access.notice(access.SERVERLESS)


def test_the_answers_of_models_and_workflows():
    det = {"predictions": [{"x": 10, "y": 20, "width": 4, "height": 6, "class": "coccio", "confidence": 0.8}]}
    (p,) = client.predictions(det)
    assert p == {"label": "coccio", "score": 0.8, "box": (8.0, 17.0, 12.0, 23.0), "points": None}
    seg = {"predictions": [{"x": 5, "y": 5, "width": 2, "height": 2, "class": "pietra", "confidence": 0.7,
                            "points": [{"x": 4, "y": 4}, {"x": 6, "y": 4}, {"x": 6, "y": 6}]}]}
    assert client.predictions(seg)[0]["points"] == [(4.0, 4.0), (6.0, 4.0), (6.0, 6.0)]
    workflow = {"outputs": [{"count": 1, "model_predictions": det, "visualization": {"type": "base64", "value": "x"},
                             "again": {"predictions": det["predictions"]}}]}
    assert len(client.predictions(workflow)) == 1  # the same object given by two outputs: once
    assert client.predictions({"outputs": [{"count": 0}]}) == []
    classify = {"predictions": [{"class": "a", "confidence": 0.9}], "top": "a", "confidence": 0.9}
    assert client.predictions(classify) == [] and client.is_classification(classify)
    assert client.is_classification({"predictions": {"a": {"confidence": 0.5}}, "predicted_classes": ["a"]})
    assert not client.is_classification(det) and not client.is_classification({"predictions": []})
    assert client.message_for(401).startswith("La API key") and "(x)" in client.message_for(404, "x")


# ------------------------------------------------------------------ the tiles
def test_the_tiles_cover_the_area_and_overlap(tmp_path, monkeypatch):
    from shapely.geometry import box
    from shapely.ops import unary_union

    area = (0.0, 0.0, 8.0, 6.0)
    ts = tiles.tiles_of(area, 0.01, 256, 64)
    assert len(ts) == 12 and unary_union([box(*t) for t in ts]).equals(box(*area))
    doc, ch = samples.project(tmp_path / "p")
    p = tiles.plan(ch.orthomosaic_path)
    assert p.resolution == 0.01 and p.tile == 640 and p.overlap == 128 and len(p.tiles) == 2 and p.size == (800, 600)
    assert tiles.plan(ch.orthomosaic_path, tile=256).overlap == 64  # at most a quarter of a tile
    assert tiles.plan(ch.orthomosaic_path, resolution=0.001).resolution == pytest.approx(0.005)  # never finer
    with pytest.raises(ValueError):
        tiles.plan(ch.orthomosaic_path, tile=256, overlap=200)
    with pytest.raises(ValueError):
        tiles.plan(ch.orthomosaic_path, bounds=(0, 0, 1, 1))  # outside
    monkeypatch.setattr(tiles, "MAX_TILES", 10)
    with pytest.raises(ValueError, match="too many"):
        tiles.plan(ch.orthomosaic_path, resolution=0.01, tile=64)
    img, valid, tr = tiles.read_tile(ch.orthomosaic_path, p.tiles[1], 0.01)  # 640 x 600: the area is 6 m high
    assert img.shape == (600, 640, 3) and img.dtype == np.uint8 and not valid[-1, -1] and valid[0, 0]


# ------------------------------------------------------------------ the objects found
def test_the_stones_are_found_and_the_one_across_the_seam_once(tmp_path, server):
    doc, ch = samples.project(tmp_path / "p")
    the_plan = tiles.plan(ch.orthomosaic_path, resolution=0.01, tile=256, overlap=64)
    assert len(the_plan.tiles) == 12
    objects = detect.find(_detector(server), the_plan, threshold=0.4)
    assert len(objects) == len(samples.STONES)  # the one in the corner without data is not seen
    for x, y, r, _v in samples.STONES:
        (o,) = _stone_at(objects, x, y)
        assert o["label"] == "stone" and o["kind"] == "box"
        assert o["geometry"].area == pytest.approx((2 * r) ** 2, rel=0.25)  # the box of the disc, the seam joined
    assert objects[-1]["score"] < objects[0]["score"]  # the dimmer stone last
    sent = [r for r in server.requests if r["path"] == "/stones/1"]
    assert len(sent) == 12 and all(r["query"]["api_key"] == KEY and r["query"]["confidence"] == "40" for r in sent)
    # a segmentation model: outlines, not boxes
    seg = detect.find(_detector(server, "seg/2"), the_plan, threshold=0.4)
    assert len(seg) == len(samples.STONES) and {o["kind"] for o in seg} == {"mask"}
    (o,) = _stone_at(seg, 1.0, 1.0)
    assert o["geometry"].area == pytest.approx(math.pi * 0.2 ** 2, rel=0.2)
    # a Workflow, the classes asked, the confidence and the areas
    assert len(detect.find(_detector(server, "ws/stones", mode="workflow"), the_plan)) == len(samples.STONES)
    assert detect.find(_detector(server), the_plan, classes=["coccio"]) == []
    assert len(detect.find(_detector(server), the_plan, threshold=0.9)) == len(samples.STONES) - 1
    assert len(detect.find(_detector(server), the_plan, min_area=0.1)) == 4
    with pytest.raises(ValueError, match="classificazione"):
        detect.find(_detector(server, "classify/1"), the_plan)
    # a polygon drawn: only the objects inside it
    x0, y1 = samples.world(0, 0)
    inside = [(x0 + 0.5, y1 - 0.5), (x0 + 3.2, y1 - 0.5), (x0 + 3.2, y1 - 1.6), (x0 + 0.5, y1 - 1.6)]
    p = tiles.plan(ch.orthomosaic_path, resolution=0.01, polygon=inside, tile=256)
    assert len(detect.find(_detector(server), p)) == 2


def test_objects_cut_by_tiles_joined_and_duplicates_dropped():
    from shapely.geometry import box

    tl = [(0, 0, 2.56, 2.56), (1.92, 0, 4.48, 2.56)]
    found = [(0, {"geometry": box(2.3, 1.0, 2.56, 1.4), "score": 0.6, "label": "a", "kind": "box", "tile": 0}),
             (1, {"geometry": box(2.3, 1.0, 2.7, 1.4), "score": 0.9, "label": "a", "kind": "box", "tile": 1}),
             (1, {"geometry": box(2.31, 1.01, 2.69, 1.39), "score": 0.5, "label": "a", "kind": "box", "tile": 1}),
             (1, {"geometry": box(2.3, 1.0, 2.7, 1.4), "score": 0.7, "label": "b", "kind": "box", "tile": 1})]
    merged = detect.merge(found, tl)
    assert sorted((o["label"], round(o["score"], 2)) for o in merged) == [("a", 0.9), ("b", 0.7)]  # per class
    (a,) = [o for o in merged if o["label"] == "a"]
    assert a["geometry"].bounds == pytest.approx((2.3, 1.0, 2.7, 1.4)) and a["tile"] == 0


def test_retries_and_errors_never_tell_the_key(tmp_path, server):
    img = client.jpeg(np.zeros((32, 32, 3), np.uint8))
    server.fail = [503, 429]
    assert client.infer(img, "stones/1", server=server.url, key=KEY)["predictions"] == []  # tried again
    with pytest.raises(client.RoboflowError) as err:
        client.infer(img, "stones/1", server=server.url, key="wrong-key-987654")
    assert err.value.status == 401 and "wrong-key-987654" not in str(err.value) and "API key" in str(err.value)
    with pytest.raises(client.RoboflowError) as err:
        client.infer(img, "missing/1", server=server.url, key=KEY)
    assert err.value.status == 404 and "non trovato" in str(err.value)
    server.fail = [500] * (client.RETRIES + 1)
    with pytest.raises(client.RoboflowError) as err:
        client.infer(img, "stones/1", server=server.url, key=KEY)
    assert err.value.status == 500
    with pytest.raises(client.RoboflowError, match="non risponde"):
        client.infer(img, "stones/1", server="http://127.0.0.1:9", key=KEY, timeout=2)
    with pytest.raises(ValueError):
        detect.Detector("model", "stones/1", "ftp://x")


# ------------------------------------------------------------------ a run
def test_a_run_its_files_and_its_record(tmp_path, server):
    import rasterio
    from pyarchinit_photogrammetry.io import gpkg

    doc, ch = samples.project(tmp_path / "p")
    run = _a_run(ch, server)
    n = len(samples.STONES)
    assert run["id"] == "stones_1" and run["name"] == "stones/1" and run["count"] == n and run["classes"] == {"stone": n}
    assert run["local"] and run["server"] == server.url and run["tiles"] == 12 and run["colours"] == {"stone": "#e6194b"}
    assert KEY not in json.dumps(ch.meta)  # never the key
    rows = gpkg.read_table(runs.path_of(ch, run, "gpkg"), "roboflow")
    assert [a["n"] for _g, a in rows] == list(range(1, n + 1)) and rows[0][1]["label"] == "stone"
    with rasterio.open(runs.path_of(ch, run, "mask")) as src:
        assert set(np.unique(src.read(1)).tolist()) == set(range(0, n + 1)) and src.tags()["ppg_name"] == "roboflow: stones/1"
    # a second run of the same model: another name and files
    second = _a_run(ch, server)
    assert (second["id"], second["name"]) == ("stones_1_2", "stones/1 2")
    # objects removed: out of the GeoPackage and the mask
    assert runs.remove_objects(ch, run, {1, 2}) == 2 and run["count"] == n - 2 and run["classes"] == {"stone": n - 2}
    with rasterio.open(runs.path_of(ch, run, "mask")) as src:
        assert not ({1, 2} & set(np.unique(src.read(1)).tolist()))
    geoms, attrs = runs.unit_rows(run, runs.features(ch, run))
    assert len(geoms) == n - 2 and attrs[0]["roboflow_class"] == "stone" and attrs[0]["roboflow_model"] == "stones/1"
    out = runs.export(ch, tmp_path / "out.gpkg")
    assert len(gpkg.read_table(out, "stones_1")) == n - 2 and len(gpkg.read_table(out, "stones_1_2")) == n
    assert "stones/1" in runs.summary(run) and "stone 4" in runs.summary(run)
    runs.remove(ch, "stones_1_2")
    assert [r["id"] for r in runs.records(ch)] == ["stones_1"] and not (ch.data_dir / "roboflow" / "stones_1_2.gpkg").exists()
    runs.remove(ch, "stones_1")
    assert "roboflow" not in ch.meta


@pytest.mark.skipif(not _program_has("supports"), reason="the register of the layers comes with the program 2.2.0")
def test_the_masks_in_the_register_of_the_layers(tmp_path, server):
    from ppg_roboflow import register

    if register._layers() is None:
        pytest.skip("the program has no register of the layers")
    from pyarchinit_photogrammetry.core import layers

    doc, ch = samples.project(tmp_path / "p")
    run = _a_run(ch, server)
    (rec,) = [r for r in layers.stored(ch) if r["id"] == "roboflow:stones_1_mask"]
    assert rec["kind"] == "categorical" and len(rec["legend"]) == len(samples.STONES)
    assert rec["legend"][0]["title"] == {"it": "stone", "en": "stone"} and rec["legend"][0]["colour"] == "#e6194b"
    runs.remove_objects(ch, run, {1})
    (rec,) = [r for r in layers.stored(ch) if r["id"] == "roboflow:stones_1_mask"]
    assert 1 not in {i["value"] for i in rec["legend"]}
    runs.remove(ch, "stones_1")
    assert not [r for r in layers.stored(ch) if r["id"].startswith("roboflow:")]


def test_classes_of_the_dense_cloud(tmp_path, server):
    from pyarchinit_photogrammetry.core.pointcloud import PointCloud

    doc, ch = samples.project(tmp_path / "p")
    run = _a_run(ch, server)
    with pytest.raises(RuntimeError, match="nuvola densa"):
        runs.classify(ch, run)
    xs, ys = np.meshgrid(np.arange(0.02, 8.0, 0.04), np.arange(0.02, 6.0, 0.04))
    wx, wy = samples.world(0, 0)
    xyz = np.column_stack([wx + xs.ravel(), wy - ys.ravel(), np.full(xs.size, 100.0)])
    ch.point_cloud = PointCloud(xyz, classification=np.ones(len(xyz), np.uint8), manual=np.zeros(len(xyz), bool))
    result = runs.classify(ch, run)
    (c,) = result["classes"]
    assert c["name"] == "roboflow: stone" and c["code"] == runs.FIRST_CLASS
    expected = sum((2 * r) ** 2 for _x, _y, r, _v in samples.STONES) / 0.04 ** 2  # boxes of the discs
    assert c["points"] == pytest.approx(expected, rel=0.25) and ch.meta["classes"][str(c["code"])] == "roboflow: stone"
    again = runs.classify(ch, run, {1})
    assert again["classes"][0]["code"] == c["code"] and again["points"] < c["points"] / 3
    assert int((ch.point_cloud.classification == c["code"]).sum()) == again["points"]


def test_the_unsure_tiles_sent_to_a_project(tmp_path, server):
    doc, ch = samples.project(tmp_path / "p")
    run = _a_run(ch, server)
    the_plan = upload.plan_of(run, ch.orthomosaic_path)
    assert len(the_plan.tiles) == run["tiles"]
    unsure = upload.chosen(ch, run, the_plan, "unsure", 0.9)  # the dimmer stone only
    assert len(unsure) == 1 and len(upload.chosen(ch, run, the_plan, "found")) >= 4
    assert len(upload.chosen(ch, run, the_plan, "all")) == 12
    sent = upload.send(ch, run, ch.orthomosaic_path, "mio-ws/cocci", KEY, "unsure", 0.9,
                       uploader=lambda *a, **k: client.upload(*a, **k, server=server.url))
    assert sent == {"project": "mio-ws/cocci", "sent": 1, "duplicates": 0, "skipped": 0, "which": "unsure", "tiles": 1}
    (u,) = server.uploaded
    assert u["name"] == f"stones_1_{unsure[0]:04d}.jpg" and u["batch"] == "ppg stones/1" and u["jpeg"]
    again = upload.send(ch, run, ch.orthomosaic_path, "mio-ws/cocci", KEY, "unsure", 0.9,
                        uploader=lambda *a, **k: client.upload(*a, **k, server=server.url))
    assert again["sent"] == 0 and again["duplicates"] == 1  # already there: no error
    with pytest.raises(ValueError):
        upload.send(ch, run, ch.orthomosaic_path, "senza-workspace", KEY)


# ------------------------------------------------------------------ the window
@pytest.fixture
def window(tmp_path, monkeypatch, server):
    """The program's window on the synthetic trench, with the plugin, the fake server in the pane."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("PPG_RENDERER", "software")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from ppg_roboflow import RoboflowPlugin
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.gui import main_window as mwmod
    from pyarchinit_photogrammetry.plugins import Context

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setenv("PPG_NO_PLUGINS", "1")
    qapp = QApplication.instance() or QApplication([])
    doc, ch = samples.project(tmp_path / "p")
    app.document = doc
    w = mwmod.MainWindow(doc, autoconnect=False)
    w.runner.show_dialog = False
    errors = []
    monkeypatch.setattr(w, "_error", lambda *a, **k: errors.append(a))
    w.resize(1200, 800)
    w.show()
    qapp.processEvents()
    plugin = RoboflowPlugin()
    plugin.activate(Context("roboflow", tmp_path / "plugin", window=w))
    pane = plugin.pane
    pane.c_server.setCurrentText(server.url)
    pane.e_target.setText("stones/1")
    pane.e_key.setText(KEY)
    pane.c_tile.setCurrentIndex(pane.c_tile.findData(512))
    try:
        yield w, plugin, ch, qapp, errors
    finally:
        plugin.deactivate()
        plugin.context.release()  # as the program's plugin manager does


def _find(w, plugin, qapp, **params):
    plugin.find({**plugin.pane.values(), **params})
    w.runner.wait()
    for _ in range(3):
        qapp.processEvents()


def test_the_pane_and_the_layer_of_a_run(window, monkeypatch, tmp_path):
    from pyarchinit_photogrammetry.gui import dialogs
    from PySide6.QtWidgets import QDockWidget

    w, plugin, ch, qapp, errors = window
    pane, v = plugin.pane, w.ortho_view
    assert w.findChild(QDockWidget, "pane_plugin_roboflow") is not None
    assert pane.c_raster.itemData(0) == "orthomosaic" and "restano" in pane.l_notice.text()
    assert "test-key" not in json.dumps(pane.values()) and "test-key" not in json.dumps(pane.settings())
    plugin.context.show_raster()
    w.setWindowModified(False)
    _find(w, plugin, qapp)
    assert not errors
    (run,) = runs.records(ch)
    n = len(samples.STONES)
    assert run["count"] == n and run["raster_label"] == "Ortofoto" and run["tile"] == 512
    layer = runs.layer(run)
    assert len(v.features(layer)) == n and v.features(layer)[0]["label"] == "stone" and w.isWindowModified()
    assert pane.table.rowCount() == 1 and pane.table.item(0, 2).text() == f"stone {n}"
    assert f"{n} proposte nel layer «roboflow: stones/1»" in pane.l_last.text()
    assert [pane.c_raster.itemData(k) for k in range(pane.c_raster.count())] == ["orthomosaic"]  # not the masks
    (item,) = plugin._tree_items(ch)
    assert item["label"] == "Roboflow" and item["children"][0]["label"] == f"stones/1 ({n})"
    # the settings kept between sessions: never the key
    plugin._save_settings()
    assert plugin.context.settings["pane"]["target"] == "stones/1" and KEY not in json.dumps(plugin.context.settings)
    # hidden and shown again
    plugin.set_visible(run["id"], False)
    assert layer not in v.layers
    plugin.zoom(run["id"])
    assert run["visible"] and len(v.features(layer)) == n
    # a proposal deleted on the view: out of the run too
    v.select_items([v.layers[layer]["features"][0][0]])
    w.delete_selected(confirm=False)
    for _ in range(3):
        qapp.processEvents()
    assert run["count"] == n - 1 and len(runs.features(ch, run)) == n - 1
    # no key and a remote server: nothing is sent
    pane.e_key.clear()
    messages = []
    monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": messages.append(text))
    _find(w, plugin, qapp, server="https://serverless.roboflow.com")
    assert messages and "API key" in messages[-1] and len(runs.records(ch)) == 1
    # many tiles to a remote server: asked first
    pane.e_key.setText(KEY)
    asked = []
    monkeypatch.setattr("ppg_roboflow.CONFIRM_TILES", 0)
    monkeypatch.setattr(access, "is_local", lambda url: False)
    monkeypatch.setattr(dialogs, "choice", lambda *a, **k: asked.append(a[3]) or 1)
    _find(w, plugin, qapp)
    assert asked and "crediti" in asked[0] and len(runs.records(ch)) == 1
    # removed
    monkeypatch.setattr(dialogs, "choice", lambda *a, **k: 0)
    plugin.remove_dialog(run["id"])
    assert runs.records(ch) == [] and layer not in v.layers
    assert not errors


@pytest.mark.skipif(not _program_has("add_units"), reason="context.add_units comes with the program 1.5.0")
def test_proposals_become_units(window, monkeypatch):
    from pyarchinit_photogrammetry.gui import dialogs

    w, plugin, ch, qapp, errors = window
    v = w.ortho_view
    plugin.context.show_raster()
    _find(w, plugin, qapp)
    run = runs.records(ch)[0]
    layer = runs.layer(run)
    before, entries = len(w.units), w.history.index
    asked = {}

    def ask(parent, title, fields, intro=""):
        asked.update({f.name: (f.default, [c[0] for c in f.choices or []]) for f in fields})
        return {"which": "selected", "tipo": "US"}

    monkeypatch.setattr(dialogs.ParamDialog, "ask", ask)
    v.select_items([v.layers[layer]["features"][k][0] for k in (0, 1)])
    plugin.units_dialog(run["id"])
    assert asked["which"] == ("selected", ["selected", "all"]) and "label" not in asked  # one class only
    assert len(w.units) == before + 2 and w.history.index == entries + 1
    unit = w.units[-1]
    assert unit.tipo == "US" and unit.attributes["roboflow_class"] == "stone"
    assert unit.attributes["roboflow_model"] == "stones/1" and 0.5 < unit.attributes["roboflow_score"] <= 1.0
    assert run["units"] == 2 and run["visible"]
    monkeypatch.setattr(dialogs.ParamDialog, "ask", lambda *a, **k: {"which": "left", "tipo": "USM"})
    plugin.units_dialog(run["id"])
    n = len(samples.STONES)
    assert len(w.units) == before + n and w.units[-1].tipo == "USM" and not run["visible"]
    w.undo()
    assert len(w.units) == before + 2
    assert not errors


def test_the_tiles_sent_from_the_pane(window, monkeypatch, server):
    from pyarchinit_photogrammetry.gui import dialogs

    w, plugin, ch, qapp, errors = window
    plugin.context.show_raster()
    _find(w, plugin, qapp)
    run = runs.records(ch)[0]
    monkeypatch.setattr(client, "PLATFORM", server.url)
    asked = {}

    def ask(parent, title, fields, intro=""):
        asked.update({f.name: f.default for f in fields})
        return {"project": "mio-ws/cocci", "which": "found", "unsure": 0.6, "split": "valid"}

    monkeypatch.setattr(dialogs.ParamDialog, "ask", ask)
    plugin.upload_dialog(run["id"])
    w.runner.wait()
    for _ in range(3):
        qapp.processEvents()
    assert asked["project"] == "" and asked["which"] == "unsure"
    assert server.uploaded and {u["split"] for u in server.uploaded} == {"valid"}
    assert run["uploads"][0]["sent"] == len(server.uploaded) and run["uploads"][0]["project"] == "mio-ws/cocci"
    assert plugin.context.settings["upload_project"] == "mio-ws/cocci" and KEY not in json.dumps(ch.meta)
    assert "inviati a mio-ws/cocci" in plugin.pane.l_last.text()
    # without a key nothing is asked
    plugin.pane.e_key.clear()
    messages = []
    monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": messages.append(text))
    plugin.upload_dialog(run["id"])
    assert messages and "API key" in messages[0]
    assert not errors


def test_the_command_line(tmp_path, server, capsys, monkeypatch):
    import pyarchinit_photogrammetry as ppg
    from ppg_roboflow import RoboflowPlugin
    from pyarchinit_photogrammetry.plugins import Context

    doc, ch = samples.project(tmp_path / "p")
    plugin = RoboflowPlugin()
    plugin.activate(Context("roboflow", tmp_path / "plugin"))
    project = str(doc.path)
    assert plugin.command("status", "--server", server.url) == 0  # a local server: no key needed to say so
    assert plugin.command("status") == 1 and "manca" in capsys.readouterr().out
    assert plugin.command("detect", project, "stones/1", "--server", server.url) == 1  # no key: 401
    assert "API key" in capsys.readouterr().out
    monkeypatch.setenv("ROBOFLOW_API_KEY", KEY)
    args = ["detect", project, "stones/1", "--server", server.url, "--tile", "256", "--name", "pietre"]
    if _program_has("add_units"):
        args.append("--units")
    assert plugin.command(*args) == 0
    out = capsys.readouterr().out
    assert "12 tiles of 256 px at 0.01 m/px" in out and f"«stones/1»: {len(samples.STONES)} oggetti" in out
    assert KEY not in out
    again = ppg.Document.open(project).chunk
    (run,) = runs.records(again)
    assert run["name"] == "pietre" and run["count"] == len(samples.STONES)
    if _program_has("add_units"):
        assert run["units"] == len(samples.STONES) and len(again.meta["drawings"]["units"]) == len(samples.STONES)
    assert plugin.command("list", project) == 0 and "pietre: «stones/1»" in capsys.readouterr().out
    assert plugin.command("list", project, "--json") == 0 and json.loads(capsys.readouterr().out)[0]["id"] == "pietre"
    assert plugin.command("export", project, str(tmp_path / "out.gpkg"), "--run", "pietre") == 0
    assert (tmp_path / "out.gpkg").exists()
    assert plugin.command("detect", project, "stones", "--server", server.url) == 1  # not project/version
    assert plugin.command("detect", project, "stones/1", "--server", server.url, "--raster", "nothing") == 1
    assert plugin.command("detect", project, "classify/1", "--server", server.url) == 1
    assert "classificazione" in capsys.readouterr().out
    # a remote server and many tiles: --yes needed
    monkeypatch.setattr(access, "is_local", lambda url: False)
    monkeypatch.setattr("ppg_roboflow.CONFIRM_TILES", 5)
    assert plugin.command("detect", project, "stones/1", "--server", server.url, "--tile", "256") == 1
    assert "--yes" in capsys.readouterr().out
    monkeypatch.undo()
    monkeypatch.setenv("ROBOFLOW_API_KEY", KEY)
    monkeypatch.setattr(client, "PLATFORM", server.url)  # the platform of the uploads: the fake server
    assert plugin.command("upload", project, "pietre", "mio-ws/cocci", "--which", "all") == 0
    assert "12 tiles sent to mio-ws/cocci" in capsys.readouterr().out and len(server.uploaded) == 12
    assert len(runs.records(ppg.Document.open(project).chunk)[0]["uploads"]) == 1
    assert plugin.command("remove", project, "pietre") == 0
    assert runs.records(ppg.Document.open(project).chunk) == []
    assert plugin.command("remove", project, "pietre") == 1
    plugin.deactivate()


def test_the_placeholder_of_the_name_follows_the_language():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from ppg_roboflow.pane import RoboflowPane
    from pyarchinit_photogrammetry.gui import i18n

    QApplication.instance() or QApplication([])
    with i18n.speaking("en"):
        pane = RoboflowPane()
        assert pane.e_target.placeholderText() == "sherds/3"
        pane.c_mode.setCurrentIndex(pane.c_mode.findData("workflow"))
        assert pane.e_target.placeholderText() == "my-workspace/sherds"
    with i18n.speaking("it"):
        pane = RoboflowPane()
        assert pane.e_target.placeholderText() == "cocci/3"
        pane.c_mode.setCurrentIndex(pane.c_mode.findData("workflow"))
        assert pane.e_target.placeholderText() == "mio-workspace/cocci"
