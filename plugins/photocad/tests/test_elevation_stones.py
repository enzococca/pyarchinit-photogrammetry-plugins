"""The stones of a conversion of an elevation go into the stones the program keeps with that elevation
(``chunk.meta["drawings"]["frames"][<id>]["stones"][<id>]``, WKT in its ``(u, v)`` metres): there the program's
Stones tool puts its own and the Masonry plugin measures them. The conversion remembers what it sent, so a new result
replaces its own stones only: those drawn by hand, found by the Stones tool or sent by another conversion stay, and a
stone of PhotoCAD that one of them already covers (overlapping by more than half) is not sent twice."""
from __future__ import annotations

import json

import fakecad
import numpy as np
import pytest
from shapely import wkt
from shapely.geometry import Polygon, box

from ppg_photocad import client, project

PX = fakecad.E_RES


def _write(ch, rid, polygons) -> None:
    """The stones of the conversion ``rid`` written as :func:`project.polygonize` writes them."""
    from pyarchinit_photogrammetry.io import gpkg

    folder = ch.data_dir / "photocad" / rid
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "polygons.gpkg").exists():
        (folder / "polygons.gpkg").unlink()
    gpkg.write_table(folder / "polygons.gpkg", project.STONES_TABLE, "POLYGON",
                     {"n": "INTEGER", "area_m2": "REAL", "perimeter_m": "REAL", "source": "TEXT"},
                     [(p, {"n": i + 1, "area_m2": p.area, "perimeter_m": p.exterior.length, "source": "polygonize"})
                      for i, p in enumerate(polygons)], None, identifier="pietre")


def _record(ch, polygons, rid="c1", frame="e1") -> dict:
    """A finished conversion of the elevation ``frame`` whose stones are ``polygons`` (in its ``(u, v)``)."""
    _write(ch, rid, polygons)
    rec = {"id": rid, "name": rid, "source": f"elevation:{frame}", "frame": frame, "status": "done",
           "folder": f"photocad/{rid}", "files": {"polygons": "polygons.gpkg"}, "counts": {"stones": len(polygons)},
           "tiles": []}
    ch.meta.setdefault("photocad", {}).setdefault("conversions", []).append(rec)
    return rec


def _stored(ch, eid="e1") -> list[str]:
    return list((((ch.meta.get("drawings") or {}).get("frames") or {}).get(eid) or {}).get("stones", {}).get(eid)
                or [])


# a stone of a known shape: a rotated block 0.31 x 0.17 m at (0.73, 100.62) of the elevation, and a plain one
KNOWN = Polygon([(0.73, 100.62), (1.0285, 100.7044), (0.9824, 100.8678), (0.6839, 100.7834)])
PLAIN = box(1.20, 100.30, 1.45, 100.48)
HAND = box(0.10, 100.10, 0.40, 100.30)  # drawn by hand, far from the others


def test_a_known_stone_reaches_the_elevation_and_masonry_within_a_millimetre(tmp_path):
    from pyarchinit_photogrammetry.engine import elevation_drawings

    doc, ch = fakecad.project(tmp_path)
    fakecad.add_elevation(ch)
    ch.meta.setdefault("drawings", {}).setdefault("frames", {})["e1"] = {"units": [], "quote": [],
                                                                         "stones": {"e1": [HAND.wkt]}}
    rec = _record(ch, [KNOWN, PLAIN])
    out = project.send_stones(ch, rec)
    assert out == {"added": 2, "replaced": 0, "skipped": 0, "total": 3}
    got = [s["geometry"] for s in elevation_drawings.drawings(ch, "e1")["stones"]]
    assert len(got) == 3
    known = min(got, key=lambda g: g.centroid.distance(KNOWN.centroid))
    assert abs(known.area - KNOWN.area) < 1e-3 * KNOWN.length  # within a millimetre along its outline
    assert np.abs(np.asarray(known.bounds) - np.asarray(KNOWN.bounds)).max() < 1e-3
    assert known.centroid.distance(KNOWN.centroid) < 1e-3
    assert known.symmetric_difference(KNOWN).area < 1e-3 * KNOWN.length
    # saved and read back: the same
    doc.save()
    import pyarchinit_photogrammetry as ppg

    again = ppg.Document.open(doc.path).chunk
    assert sorted(_stored(again)) == sorted(_stored(ch))


def test_the_masonry_plugin_measures_the_stones_sent(tmp_path):
    """What the Masonry plugin reads as the stones of the face (when it is installed beside): those sent, with the
    known stone's area and place within a millimetre, and the stone drawn by hand."""
    stones = pytest.importorskip("ppg_masonry.stones")
    doc, ch = fakecad.project(tmp_path)
    fakecad.add_elevation(ch)
    ch.meta.setdefault("drawings", {}).setdefault("frames", {})["e1"] = {"stones": {"e1": [HAND.wkt]}}
    project.send_stones(ch, _record(ch, [KNOWN, PLAIN]))
    face = stones.face_stones(ch, "e1")
    assert len(face) == 3
    known = min(face, key=lambda g: g.centroid.distance(KNOWN.centroid))
    assert abs(known.area - KNOWN.area) < 1e-3 * KNOWN.length and known.centroid.distance(KNOWN.centroid) < 1e-3
    assert any(p.equals_exact(HAND, 1e-9) for p in face)


def test_a_new_result_replaces_its_own_stones_only(tmp_path):
    doc, ch = fakecad.project(tmp_path)
    fakecad.add_elevation(ch)
    ch.meta.setdefault("drawings", {}).setdefault("frames", {})["e1"] = {"stones": {"e1": [HAND.wkt]}}
    rec = _record(ch, [KNOWN, PLAIN])
    project.send_stones(ch, rec)
    # sent again: no copy
    assert project.send_stones(ch, rec) == {"added": 2, "replaced": 2, "skipped": 0, "total": 3}
    assert len(_stored(ch)) == 3
    # another conversion on the same elevation: its stones join, one covering KNOWN is not sent twice
    other = _record(ch, [KNOWN.buffer(0.002, join_style=2), box(2.0, 100.2, 2.2, 100.4)], rid="c2")
    assert project.send_stones(ch, other) == {"added": 1, "replaced": 0, "skipped": 1, "total": 4}
    # a new result of the first conversion: one stone only; its two old ones leave, the others stay
    _write(ch, "c1", [box(1.6, 100.6, 1.8, 100.75)])
    rec2 = rec
    assert project.send_stones(ch, rec2) == {"added": 1, "replaced": 2, "skipped": 0, "total": 3}
    left = [wkt.loads(s) for s in _stored(ch)]
    assert any(g.equals_exact(HAND, 1e-9) for g in left)  # the hand-drawn stone never touched
    assert not any(g.equals_exact(PLAIN, 1e-9) for g in left)
    # the stone of the second conversion that duplicated KNOWN now goes in at the next send of that conversion
    assert project.send_stones(ch, other)["added"] == 2
    # a conversion removed: its stones leave the elevation with it
    assert project.remove(ch, "c2")
    left = [wkt.loads(s) for s in _stored(ch)]
    assert len(left) == 2 and any(g.equals_exact(HAND, 1e-9) for g in left)
    assert project.withdraw_stones(ch, rec2) == 1
    assert [wkt.loads(s).equals_exact(HAND, 1e-9) for s in _stored(ch)] == [True]
    assert "elevation_stones" not in rec2


def test_a_stone_edited_by_hand_stays_and_a_plan_conversion_sends_nothing(tmp_path):
    doc, ch = fakecad.project(tmp_path)
    fakecad.add_elevation(ch)
    rec = _record(ch, [PLAIN])
    project.send_stones(ch, rec)
    edited = box(1.20, 100.30, 1.46, 100.48)  # a vertex moved in the window: the stone is the user's now
    ch.meta["drawings"]["frames"]["e1"]["stones"]["e1"] = [edited.wkt]
    assert project.send_stones(ch, rec) == {"added": 0, "replaced": 0, "skipped": 1, "total": 1}
    assert _stored(ch) == [edited.wkt]
    plan = _record(ch, [PLAIN], rid="c3", frame=None)
    with pytest.raises(ValueError):
        project.send_stones(ch, plan)
    gone = _record(ch, [PLAIN], rid="c4", frame="e9")  # an elevation no longer in the chunk
    with pytest.raises(ValueError):
        project.send_stones(ch, gone)


def test_the_window_is_given_the_whole_list_of_the_elevation(tmp_path):
    """In the window (the chunk shown) the stones go through ``window.set_stones(id, polygons, None)``: it keeps those
    of the elevation it shows and draws them; what the window holds is written into the project first."""
    from ppg_photocad import PhotoCADPlugin

    doc, ch = fakecad.project(tmp_path)
    fakecad.add_elevation(ch)
    ch.meta.setdefault("drawings", {}).setdefault("frames", {})["e1"] = {"stones": {"e1": [HAND.wkt]}}
    rec = _record(ch, [KNOWN])
    calls = []

    class Window:
        chunk = ch

        def set_stones(self, key, polygons, bounds=None):
            calls.append((key, [p.wkt for p in polygons], bounds))
            ch.meta["drawings"]["frames"]["e1"]["stones"]["e1"] = [p.wkt for p in polygons]
            return len(polygons)

    class Ctx:
        window = Window()
        stored = 0
        modified = 0

        def store_drawings(self):
            Ctx.stored += 1

        def mark_modified(self):
            Ctx.modified += 1

    plugin = PhotoCADPlugin()
    plugin.context = Ctx()
    out = plugin.send_stones(ch, rec)
    assert out["added"] == 1 and Ctx.stored == 1
    (key, wkts, bounds), = calls
    assert key == "e1" and bounds is None and wkts == [HAND.wkt, KNOWN.wkt]
    assert rec["elevation_stones"]["wkt"] == [KNOWN.wkt]


def test_command_line_convert_sends_the_stones_and_stones_withdraws(tmp_path, monkeypatch, capsys):
    import pyarchinit_photogrammetry as ppg

    from ppg_photocad import PhotoCADPlugin
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.plugins import Context

    app.document = None
    plugin = PhotoCADPlugin()
    plugin.activate(Context("photocad", tmp_path / "plugin"))
    monkeypatch.setenv("PHOTOCAD_API_KEY", fakecad.KEY)
    monkeypatch.setattr(client, "_urlopen", fakecad.FakePhotoCAD(credits=9, open_lines=True))
    doc, ch = fakecad.project(tmp_path / "p")
    fakecad.add_elevation(ch, square=[fakecad.E_SQUARE, fakecad.E_SQUARE2])
    doc.save()
    path = str(doc.path)
    assert plugin.command("convert", path, "--source", "elevation:e1", "--yes") == 0
    capsys.readouterr()
    assert plugin.command("list", path, "--json") == 0
    (rec,) = json.loads(capsys.readouterr().out)
    sent = [wkt.loads(s) for s in _stored(ppg.Document.open(path).chunk)]
    assert len(sent) == 2 == rec["counts"]["stones"]
    truth = sorted([fakecad.elevation_square(fakecad.E_SQUARE), fakecad.elevation_square(fakecad.E_SQUARE2)])
    for b, tr in zip(sorted(g.bounds for g in sent), truth):
        assert np.abs(np.asarray(b) - tr).max() <= 1.5 * PX
    # polygonize again: the stones replaced, not doubled
    assert plugin.command("polygonize", path, rec["id"]) == 0
    assert len(_stored(ppg.Document.open(path).chunk)) == 2
    capsys.readouterr()
    assert plugin.command("stones", path, rec["id"], "--withdraw") == 0
    assert "2" in capsys.readouterr().out and _stored(ppg.Document.open(path).chunk) == []
    assert plugin.command("stones", path, rec["id"]) == 0
    assert len(_stored(ppg.Document.open(path).chunk)) == 2
    assert plugin.command("stones", path, "nope") == 1
