"""The reconstructive hypotheses of a chunk as another plugin reads them: the virtual proxies with the epoch of their
unit in the em.json linked, and what happens without one."""
from __future__ import annotations

import logging
import subprocess
import sys

import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the proxies are the program's")

import ppg_blender_em  # noqa: E402
import samples  # noqa: E402
from ppg_blender_em import hypotheses  # noqa: E402

UNITS = [("1", "US", "1"), ("1", "USVs", "101"), ("1", "USVs", "102")]


def _project(tmp_path, linked=True):
    """An excavation with a measured proxy and two virtual ones, its em.json linked: ``(chunk, em.json, ids)``."""
    doc = samples.project(tmp_path, model=False, units=UNITS)
    path = tmp_path / "em" / "Scavo.em.json"
    ids = samples.emjson(path, units=UNITS)
    if linked:
        doc.chunk.meta["blender_em"] = {"emjson": str(path)}
    return doc.chunk, path, ids


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


def test_epoch_from_em_json(tmp_path, caplog):
    chunk, _path, ids = _project(tmp_path)
    found = hypotheses(chunk)
    assert [h["name"] for h in found] == ["1.USVs101", "1.USVs102"]  # the measured unit is no hypothesis
    by_us = {us: nid for nid, (_a, _t, us) in ids.items()}
    for h, us in zip(found, ("101", "102")):
        assert set(h) == {"name", "node_id", "epoch", "colour", "mesh"}
        assert (h["node_id"], h["epoch"], h["colour"]) == (by_us[us], "Età romana", "#CC6633")
        assert h["mesh"].is_file() and h["mesh"].suffix == ".ply"
    assert not _warnings(caplog)


def test_the_node_of_the_proxy_comes_before_its_name(tmp_path):
    chunk, _path, ids = _project(tmp_path)
    late = next(nid for nid, (_a, _t, us) in ids.items() if us == "1")  # the only unit of the late epoch
    chunk.meta["proxies"][1]["node_id"] = late
    assert hypotheses(chunk)[0]["epoch"] == "Tardoantico"


def test_no_em_json_epoch_none(tmp_path, caplog):
    chunk, _path, _ids = _project(tmp_path, linked=False)
    chunk.meta["proxies"][1]["node_id"] = "a-node"
    found = hypotheses(chunk)
    assert [(h["name"], h["node_id"], h["epoch"], h["colour"]) for h in found] == [
        (chunk.meta["proxies"][1]["name"], "a-node", None, None), (chunk.meta["proxies"][2]["name"], None, None, None)]
    assert not _warnings(caplog)  # nothing was linked: nothing is wrong


@pytest.mark.parametrize("damage", [lambda p: p.unlink(), lambda p: p.write_text("{"),
                                    lambda p: p.write_text('{"graphs": {"a": {"nodes": 3}}}')])
def test_em_json_missing_or_unreadable_warns_once(tmp_path, caplog, damage):
    chunk, path, _ids = _project(tmp_path)
    damage(path)
    found = hypotheses(chunk)
    assert len(found) == 2 and all(h["epoch"] is None and h["colour"] is None for h in found)
    assert len(_warnings(caplog)) == 1


def test_em_json_moved_with_the_project_is_found(tmp_path):
    chunk, _path, _ids = _project(tmp_path)
    chunk.meta["blender_em"] = {"emjson": str(tmp_path / "gone" / "Scavo.em.json"), "emjson_rel": "em/Scavo.em.json"}
    assert hypotheses(chunk)[0]["epoch"] == "Età romana"


def test_missing_mesh_is_skipped_with_a_warning(tmp_path, caplog):
    chunk, _path, _ids = _project(tmp_path)
    (chunk.data_dir / chunk.meta["proxies"][1]["file"]).unlink()
    assert [h["name"] for h in hypotheses(chunk)] == ["1.USVs102"]
    assert len(_warnings(caplog)) == 1


def test_an_ambiguous_pairing_is_said(tmp_path, caplog):
    import json

    chunk, path, _ids = _project(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    nodes = doc["graphs"]["Scavo"]["nodes"]
    twin = next(n for n in nodes if n["name"] == "1.USVs101")
    nodes.append({**twin, "id": "twin", "name": "2.USVs101", "data": {**twin["data"], "node_uuid": "twin"}})
    path.write_text(json.dumps(doc), encoding="utf-8")
    found = hypotheses(chunk)
    assert [h["epoch"] for h in found] == [None, "Età romana"]
    (said,) = _warnings(caplog)
    assert "1.USVs101" in said and "2.USVs101" in said


def test_no_proxies(tmp_path):
    chunk, _path, _ids = _project(tmp_path)
    chunk.meta["proxies"] = None
    assert hypotheses(chunk) == []


def test_imported_without_qt_and_blender():
    code = ("import sys; from ppg_blender_em import hypotheses; assert callable(hypotheses); "
            "assert not {'bpy', 'PySide6', 'PySide6.QtCore'} & set(sys.modules)")
    folder = str(__import__("pathlib").Path(ppg_blender_em.__file__).resolve().parent.parent)
    done = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {folder!r}); {code}"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
