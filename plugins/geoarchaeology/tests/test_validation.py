"""The units flagged archaeological, the outcome of every borehole against a maximum depth and the register of the
layers of the program (2.2.0): the validation points (``geoarchaeology/validation.geojson``, role ``validation``) that
the anomaly map reads, and the surfaces as ``context`` records. With an older program nothing goes in the register
and the plugin works as before."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import pyarchinit_photogrammetry as ppg
from ppg_geoarchaeology import boreholes as bh
from ppg_geoarchaeology import register

CRS = "EPSG:32633"
X0, Y0 = 500000.0, 4500000.0


def _has_register() -> bool:
    from pyarchinit_photogrammetry.plugins import Context

    return "layer-register" in getattr(Context, "FEATURES", ())


needs_register = pytest.mark.skipif(not _has_register(), reason="the program has no register of the layers (< 2.2.0)")


def hole(bid, intervals, depth=None, x=0.0, y=0.0):
    return bh.Borehole(str(bid), X0 + x, Y0 + y, 100.0, depth,
                       intervals=[bh.Interval(a, b, u) for a, b, u in intervals])


def project(tmp_path: Path, crs: str = CRS):
    doc = ppg.Document()
    ch = doc.add_chunk("Carotaggi")
    doc.save(tmp_path / "sito.ppg")
    ch.crs = crs
    doc.save()
    return doc, ch


def three_holes():
    return [hole("S1", [(0.0, 0.4, "US1"), (0.4, 1.2, "US2"), (1.2, 3.0, "US3")], x=1.0, y=2.0),  # US3 at 1.2 m
            hole("S2", [(0.0, 0.4, "US1"), (0.4, 3.0, "US2")], x=10.0, y=2.0),  # no US3, logged to 3 m
            hole("S3", [(0.0, 0.4, "US1"), (0.4, 1.0, "US2")], depth=4.0, x=20.0, y=2.0)]  # log stops at 1 of 4 m


class Recorder:
    """A context of the program 2.2.0 that counts what the plugin publishes and withdraws."""

    def __init__(self, folder):
        from pyarchinit_photogrammetry.plugins import Context

        self.inner = Context("geoarchaeology", folder)
        self.published, self.withdrawn = [], []

    def supports(self, feature):
        return self.inner.supports(feature)

    def publish_layer(self, record, chunk=None):
        self.published.append(record["id"])
        return self.inner.publish_layer(record, chunk=chunk)

    def withdraw_layer(self, layer_id, chunk=None):
        self.withdrawn.append(layer_id)
        return self.inner.withdraw_layer(layer_id, chunk=chunk)

    def layers(self, chunk=None, owner=None, kind=None, virtual=True):
        return self.inner.layers(chunk=chunk, owner=owner, kind=kind, virtual=virtual)


class OldContext:
    """A context of a program before 2.2.0 (or before 1.10.1: no ``supports`` at all)."""


# ------------------------------------------------------------------ the outcome of a borehole
def test_outcome_rules():
    flags = {"US1": False, "US2": False, "US3": True}
    s1, s2, s3 = three_holes()
    assert register.outcome(s1, flags, 2.0) == ("positive", 1.2)
    assert register.outcome(s2, flags, 2.0) == ("negative", None)
    assert register.outcome(s3, flags, 2.0) == ("unknown", None)  # logged to 1 m of 4: nothing said below
    deep = hole("S4", [(0.0, 2.5, "US2"), (2.5, 4.0, "US3")])
    assert register.outcome(deep, flags, 2.0) == ("negative", 2.5)  # deeper finds do not count
    assert register.outcome(deep, flags, 3.0) == ("positive", 2.5)  # the maximum depth is the user's
    # a hole shallower than the maximum depth says nothing below its bottom
    assert register.outcome(hole("S5", [(0.0, 1.5, "US2")], depth=1.5), flags, 2.0) == ("unknown", None)
    assert register.outcome(hole("A1", [(0.0, 0.5, "US1")], depth=0.5), flags, 2.0) == ("unknown", None)  # 0.5 m auger
    # a gap in the log within the maximum depth: unknown; a gap within the tolerance is no gap
    assert register.outcome(hole("G1", [(0.0, 0.3, "US1"), (1.8, 3.0, "US2")]), flags, 2.0) == ("unknown", None)
    assert register.outcome(hole("G2", [(0.0, 0.3, "US1"), (0.304, 3.0, "US2")]), flags, 2.0) == ("negative", None)
    assert register.outcome(hole("G3", [(0.3, 3.0, "US2")]), flags, 2.0) == ("unknown", None)  # the top not logged
    # a gap does not hide an archaeological unit met within the maximum depth
    assert register.outcome(hole("G4", [(0.0, 0.3, "US1"), (1.0, 3.0, "US3")]), flags, 2.0) == ("positive", 1.0)
    assert register.outcome(hole("S6", [(0.0, 2.0, "US2")]), flags, 2.0) == ("negative", None)  # to the max depth
    assert register.outcome(hole("S7", [(0.0, 2.0, "US2"), (2.0, 3.0, "US3")]), flags, 2.0) == ("positive", 2.0)
    assert register.outcome(s1, {}, 2.0) == ("unknown", None)  # no flag on any of its units
    assert register.outcome(s1, {"US9": True}, 2.0) == ("unknown", None)
    assert register.outcome(hole("S8", []), flags, 2.0) == ("unknown", None)  # not logged
    # an unassessed unit within the maximum depth: unknown, unless an archaeological unit comes before it
    assert register.outcome(s2, {"US1": False}, 2.0) == ("unknown", None)
    # positive is at least one archaeological unit within the maximum depth, whatever lies above it
    assert register.outcome(s1, {"US1": False, "US3": True}, 2.0) == ("positive", 1.2)  # US2 unassessed above US3
    first = hole("F1", [(0.0, 0.4, "US3"), (0.4, 3.0, "US9")])  # archaeological first, then unassessed
    assert register.outcome(first, {"US3": True}, 2.0) == ("positive", 0.0)
    not_first = hole("F2", [(0.0, 0.4, "US1"), (0.4, 1.0, "US2"), (1.0, 3.0, "US3")])  # under two natural units
    assert register.outcome(not_first, flags, 2.0) == ("positive", 1.0)
    below = hole("F3", [(0.0, 2.0, "US1"), (2.0, 3.0, "US9")])  # unassessed only below the maximum depth
    assert register.outcome(below, flags, 2.0) == ("negative", None)


def test_flags_follow_the_units_added_and_their_spellings(tmp_path):
    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    bh.set_archaeological(ch, ["US3"])
    # imported again with other spellings of the same units, and a new unit
    holes = [hole("S1", [(0.0, 0.4, "us 1"), (0.4, 1.2, "US 2"), (1.2, 3.0, "us3")]),
             hole("S2", [(0.0, 0.4, "us 1"), (0.4, 3.0, "US 4")])]
    bh.save(ch, holes)
    flags = bh.archaeological(ch)
    by_norm = {bh.unit_norm(c): v for c, v in flags.items()}
    assert by_norm == {bh.unit_norm("US1"): False, bh.unit_norm("US2"): False, bh.unit_norm("US3"): True}
    assert bh.unassessed(ch) == [c for c in bh.order(ch) if bh.unit_norm(c) == bh.unit_norm("US4")]
    text = __import__("ppg_geoarchaeology").GeoarchaeologyPlugin.archaeological_text(ch)
    assert "US 4" in text.split("non valutate")[1]


def test_an_unknown_code_changes_nothing(tmp_path):
    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    bh.set_archaeological(ch, ["US3"])
    with pytest.raises(ValueError, match="US33"):
        bh.set_archaeological(ch, ["US2", "US33"])
    with pytest.raises(ValueError, match="US7"):
        bh.set_archaeological(ch, {"US7": True})
    assert bh.archaeological(ch) == {"US1": False, "US2": False, "US3": True}


def test_flags_and_maximum_depth_are_kept(tmp_path):
    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    assert bh.archaeological(ch) == {} and bh.archaeological_depth(ch) == 2.0
    bh.set_archaeological(ch, ["us3"])  # any spelling of the code; the other units are set not archaeological
    assert bh.archaeological(ch) == {"US1": False, "US2": False, "US3": True}
    bh.save(ch, bh.load(ch) + [hole("S9", [(0.0, 1.0, "US4")])])  # a new unit comes without a flag
    assert bh.archaeological(ch) == {"US1": False, "US2": False, "US3": True}
    assert "archaeological" not in next(u for u in bh.units(ch) if u["code"] == "US4")
    bh.set_order(ch, ["US4", "US3", "US2", "US1"])
    assert bh.archaeological(ch)["US3"] is True
    bh.set_archaeological(ch, {"US4": True})  # a dict sets the units named only
    assert bh.archaeological(ch) == {"US1": False, "US2": False, "US3": True, "US4": True}
    bh.set_archaeological(ch, None)  # all cleared
    assert bh.archaeological(ch) == {}
    assert bh.set_archaeological_depth(ch, 1.5) == 1.5 and bh.archaeological_depth(ch) == 1.5
    with pytest.raises(ValueError):
        bh.set_archaeological_depth(ch, 0.0)
    surfaces_stale = (bh.meta(ch).get("surfaces") or {}).get("stale")
    assert not surfaces_stale  # flags are not data of the surfaces


# ------------------------------------------------------------------ the register
@needs_register
def test_validation_points_in_the_register(tmp_path):
    from pyarchinit_photogrammetry.core import layers

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    bh.set_archaeological(ch, ["US3"])
    ctx = Recorder(tmp_path / "plugin")
    assert register.sync(ch, ctx) is True
    rec = layers.get(ch, "geoarchaeology:validation")
    assert rec is not None
    assert {k: rec[k] for k in ("owner", "kind", "role", "path", "crs", "max_depth")} == {
        "owner": "geoarchaeology", "kind": "points", "role": "validation", "path": "geoarchaeology/validation.geojson",
        "crs": CRS, "max_depth": 2.0}
    assert rec["site"] == {"publish": False}  # never offered to the public web site
    data = json.loads((ch.data_dir / "geoarchaeology" / "validation.geojson").read_text(encoding="utf-8"))
    assert data["type"] == "FeatureCollection"
    assert data["crs"] == {"type": "name", "properties": {"name": CRS}}
    feats = {f["properties"]["id"]: f for f in data["features"]}
    assert set(feats) == {"S1", "S2", "S3"}
    s1 = feats["S1"]
    assert s1["geometry"] == {"type": "Point", "coordinates": [X0 + 1.0, Y0 + 2.0]}
    assert s1["properties"] == {"id": "S1", "x": X0 + 1.0, "y": Y0 + 2.0, "depth": 3.0, "outcome": "positive",
                                "first_depth": 1.2, "units": ["US1", "US2", "US3"], "max_depth": 2.0}
    assert feats["S2"]["properties"]["outcome"] == "negative" and feats["S2"]["properties"]["first_depth"] is None
    assert feats["S3"]["properties"]["outcome"] == "unknown" and feats["S3"]["properties"]["depth"] == 4.0
    assert rec["counts"] == {"positive": 1, "negative": 1, "unknown": 1}
    assert rec["unassessed"] == []


@needs_register
def test_refreshed_when_flags_or_boreholes_change_withdrawn_when_they_go(tmp_path):
    from pyarchinit_photogrammetry.core import layers

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    ctx = Recorder(tmp_path / "plugin")
    assert register.sync(ch, ctx) is True
    path = ch.data_dir / "geoarchaeology" / "validation.geojson"
    outcomes = lambda: {f["properties"]["id"]: f["properties"]["outcome"]  # noqa: E731
                        for f in json.loads(path.read_text(encoding="utf-8"))["features"]}
    assert set(outcomes().values()) == {"unknown"}  # no flag yet
    assert register.sync(ch, ctx) is False and ctx.published == ["geoarchaeology:validation"]  # nothing changed
    bh.set_archaeological(ch, ["US3"])
    assert register.sync(ch, ctx) is True and outcomes()["S1"] == "positive"
    bh.set_archaeological_depth(ch, 1.0)
    assert register.sync(ch, ctx) is True and outcomes()["S1"] == "negative"
    assert layers.get(ch, "geoarchaeology:validation")["max_depth"] == 1.0
    bh.remove(ch, ["S2"])
    assert register.sync(ch, ctx) is True and set(outcomes()) == {"S1", "S3"}
    bh.remove(ch)
    assert register.sync(ch, ctx) is True
    assert layers.get(ch, "geoarchaeology:validation") is None and not path.exists()
    assert ctx.withdrawn == ["geoarchaeology:validation"]
    assert register.sync(ch, ctx) is False


@needs_register
def test_a_local_chunk_says_so(tmp_path):
    from pyarchinit_photogrammetry.core import layers

    _doc, ch = project(tmp_path, crs="LOCAL")
    bh.save(ch, three_holes())
    register.sync(ch, Recorder(tmp_path / "plugin"))
    assert layers.get(ch, "geoarchaeology:validation")["crs"] == "LOCAL"
    data = json.loads((ch.data_dir / "geoarchaeology" / "validation.geojson").read_text(encoding="utf-8"))
    assert data["crs"]["properties"]["name"] == "LOCAL"


def _surface_registry(ch):
    """Two contacts and a thickness written as the kriging writes them (small grids, no kriging)."""
    import rasterio
    from rasterio.transform import from_origin

    folder = ch.data_dir / "geoarchaeology" / "surfaces"
    folder.mkdir(parents=True, exist_ok=True)
    entries = {"contacts": [], "thickness": []}
    for name, kind, value in (("top_0_us1", "surface", 100.0), ("top_1_us3", "surface", 98.0),
                              ("thickness_us1", "thickness", 2.0)):
        path = folder / f"{name}.tif"
        with rasterio.open(path, "w", driver="GTiff", height=4, width=5, count=1, dtype="float32", crs=CRS,
                           transform=from_origin(X0, Y0 + 4, 1.0, 1.0), nodata=float("nan")) as dst:
            dst.write(np.full((4, 5), value, np.float32) + np.arange(5, dtype=np.float32), 1)
        unit = "US1" if name.endswith("us1") else "US3"
        e = {"id": name, "kind": kind, "unit": unit, "file": str(path.relative_to(ch.data_dir)),
             "stats": {"cells": 20, "min": value, "max": value + 4, "p2": value, "p98": value + 4}}
        entries["contacts" if kind == "surface" else "thickness"].append(e)
    bh.meta(ch)["surfaces"] = {"grid": {}, "made": "2026-11-30 10:00", "stale": False, **entries}


@needs_register
def test_the_surfaces_as_context(tmp_path):
    from pyarchinit_photogrammetry.core import layers

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    _surface_registry(ch)
    ctx = Recorder(tmp_path / "plugin")
    register.sync(ch, ctx)
    top = layers.get(ch, "geoarchaeology:top_1_us3")
    assert {k: top[k] for k in ("kind", "role", "band", "units", "heights", "path")} == {
        "kind": "continuous", "role": "context", "band": 1, "units": "m", "heights": True,
        "path": "geoarchaeology/surfaces/top_1_us3.tif"}
    assert top["name"] == {"it": "Geoarcheologia: tetto di US3", "en": "Geoarchaeology: top of US3"}
    assert top["legend"] == {"ramp": "terrain", "min": 98.0, "max": 102.0}
    th = layers.get(ch, "geoarchaeology:thickness_us1")
    assert th["heights"] is False and th["legend"] == {"ramp": "viridis", "min": 0.0, "max": 6.0}
    assert th["name"]["en"] == "Geoarchaeology: thickness of US1"
    assert register.sync(ch, ctx) is False  # nothing changed: nothing published again
    from ppg_geoarchaeology import surfaces as sf

    sf.remove(ch)
    assert register.sync(ch, ctx) is True
    assert {r["id"] for r in layers.stored(ch)} == {"geoarchaeology:validation"}


def test_an_older_program_gets_nothing(tmp_path):
    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    bh.set_archaeological(ch, ["US3"])
    assert register.sync(ch, OldContext()) is False
    assert register.sync(ch, None) is False

    class Before22:
        def supports(self, feature):
            return False

    assert register.sync(ch, Before22()) is False
    assert "layers" not in ch.meta
    assert not (ch.data_dir / "geoarchaeology" / "validation.geojson").exists()


# ------------------------------------------------------------------ the plugin
@needs_register
def test_command_line_flags_and_register(tmp_path, capsys):
    from ppg_geoarchaeology import GeoarchaeologyPlugin
    from pyarchinit_photogrammetry.core import layers
    from pyarchinit_photogrammetry.plugins import Context

    doc, ch = project(tmp_path)
    collars = tmp_path / "collari.csv"
    collars.write_text("sondaggio;x;y;quota;profondita\nS1;500001;4500002;100;3\nS2;500010;4500002;100;3\n",
                       encoding="utf-8")
    intervals = tmp_path / "intervalli.csv"
    intervals.write_text("sondaggio;da;a;us\nS1;0;0,4;1\nS1;0,4;3;3\nS2;0;0,4;1\nS2;0,4;3;2\n", encoding="utf-8")
    plugin = GeoarchaeologyPlugin()
    plugin.activate(Context("geoarchaeology", tmp_path / "plugin"))
    p = str(doc.path)
    assert plugin.command("import", p, str(collars), str(intervals)) == 0
    rec = layers.get(ppg.Document.open(p).chunk, "geoarchaeology:validation")
    assert rec is not None and rec["counts"] == {"positive": 0, "negative": 0, "unknown": 2}
    capsys.readouterr()
    assert plugin.command("archaeological", p, "3", "--max-depth", "1.5") == 0
    out = capsys.readouterr().out
    assert "3" in out and "1.5" in out.replace(",", ".")
    ch2 = ppg.Document.open(p).chunk
    assert bh.archaeological(ch2) == {"1": False, "2": False, "3": True}
    assert layers.get(ch2, "geoarchaeology:validation")["counts"] == {"positive": 1, "negative": 1, "unknown": 0}
    capsys.readouterr()
    assert plugin.command("archaeological", p, "3,33") == 1  # a typo: said, nothing changed
    assert "33" in capsys.readouterr().out
    assert bh.archaeological(ppg.Document.open(p).chunk) == {"1": False, "2": False, "3": True}
    assert plugin.command("archaeological", p, "--clear") == 0
    assert bh.archaeological(ppg.Document.open(p).chunk) == {}
    assert plugin.command("remove", p) == 0
    ch3 = ppg.Document.open(p).chunk
    assert layers.get(ch3, "geoarchaeology:validation") is None


def test_the_dialog_sets_flags_and_depth(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from ppg_geoarchaeology import GeoarchaeologyPlugin
    from pyarchinit_photogrammetry.gui import dialogs

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    asked = {}

    def ask(window, title, fields, intro=""):
        asked.update({f.name: f for f in fields})
        return {"units": ["US3"], "depth": 1.0}

    monkeypatch.setattr(dialogs.ParamDialog, "ask", staticmethod(ask))
    plugin = GeoarchaeologyPlugin()
    marked = []
    plugin.context = SimpleNamespace(window=object(), app=SimpleNamespace(document=SimpleNamespace(chunk=ch)),
                                     mark_modified=lambda: marked.append(1))
    plugin.archaeological_dialog()
    assert [c for c, _label in asked["units"].choices] == ["US1", "US2", "US3"] and asked["depth"].default == 2.0
    assert bh.archaeological(ch) == {"US1": False, "US2": False, "US3": True}
    assert bh.archaeological_depth(ch) == 1.0 and marked
    text = plugin.archaeological_text(ch)
    assert "US3" in text and "0 positivi, 3 negativi, 0 sconosciuti" in text  # S1: US3 at 1.2 m, deeper; S3 logged to 1 m


class _Pane:
    def set_implicit(self, *a, **k):
        pass

    def set_state(self, *a, **k):
        self.status = a[3] if len(a) > 3 else k.get("status")


@needs_register
def test_opening_a_project_publishes_nothing_the_first_change_does(tmp_path):
    """A project of 0.2.0 (boreholes, no record) is not marked changed by refreshing the pane; its first real change
    puts the boreholes in the register."""
    from types import SimpleNamespace

    from ppg_geoarchaeology import GeoarchaeologyPlugin
    from pyarchinit_photogrammetry.core import layers

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    ctx = Recorder(tmp_path / "plugin")
    marked = []
    ctx.window, ctx.app, ctx.mark_modified = None, SimpleNamespace(document=SimpleNamespace(chunk=ch)), \
        lambda: marked.append(1)
    plugin = GeoarchaeologyPlugin()
    plugin.context, plugin.pane = ctx, _Pane()
    loads = []
    real_load = bh.load
    import ppg_geoarchaeology.boreholes as bh_mod

    def counted(chunk):
        loads.append(1)
        return real_load(chunk)

    bh_mod.load = counted
    try:
        plugin.refresh_pane()
    finally:
        bh_mod.load = real_load
    assert len(loads) == 1  # the boreholes read once per refresh
    assert ctx.published == [] and not marked and layers.get(ch, "geoarchaeology:validation") is None
    assert "non valutate" in plugin.pane.status
    plugin._after()  # a step that changed the project
    assert ctx.published == ["geoarchaeology:validation"] and marked


@needs_register
def test_a_read_only_folder_is_said_once(tmp_path, caplog):
    import logging
    import os
    import stat

    from pyarchinit_photogrammetry.core import layers

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    folder = ch.data_dir / "geoarchaeology"
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
    try:
        ctx = Recorder(tmp_path / "plugin")
        with caplog.at_level(logging.WARNING):
            assert register.sync(ch, ctx) is False
            bh.set_archaeological(ch, ["US3"])
            assert register.sync(ch, ctx) is False
        said = [r for r in caplog.records if "validation" in r.getMessage()]
        assert len(said) == 1
        assert layers.get(ch, "geoarchaeology:validation") is None
    finally:
        os.chmod(folder, stat.S_IRWXU)


@needs_register
def test_a_failing_withdrawal_does_not_stop_the_plugin(tmp_path):
    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    ctx = Recorder(tmp_path / "plugin")
    register.sync(ch, ctx)
    bh.remove(ch)

    def refuse(layer_id, chunk=None):
        raise ValueError("refused")

    ctx.withdraw_layer = refuse
    assert register.sync(ch, ctx) is False


@needs_register
def test_a_refresh_after_an_undo_writes_the_outcomes_back(tmp_path):
    """An undo restores ``chunk.meta``: the refresh brings the GeoJSON back in line with it, only for a project
    whose points are already in the register."""
    import copy
    from types import SimpleNamespace

    from ppg_geoarchaeology import GeoarchaeologyPlugin

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    ctx = Recorder(tmp_path / "plugin")
    marked = []
    ctx.window, ctx.app, ctx.mark_modified = None, SimpleNamespace(document=SimpleNamespace(chunk=ch)), \
        lambda: marked.append(1)
    plugin = GeoarchaeologyPlugin()
    plugin.context, plugin.pane = ctx, _Pane()
    bh.set_archaeological(ch, ["US3"])
    plugin._after()
    before = copy.deepcopy(ch.meta)
    path = ch.data_dir / "geoarchaeology" / "validation.geojson"
    outcomes = lambda: {f["properties"]["id"]: f["properties"]["outcome"]  # noqa: E731
                        for f in json.loads(path.read_text(encoding="utf-8"))["features"]}
    assert outcomes()["S1"] == "positive"
    bh.set_archaeological(ch, {"US3": False})
    plugin._after()
    assert outcomes()["S1"] == "negative"
    ch.meta.clear()
    ch.meta.update(copy.deepcopy(before))  # the undo
    plugin.refresh_pane()
    assert outcomes()["S1"] == "positive"
    assert json.loads(path.read_text(encoding="utf-8")) == register.validation_collection(ch)
    n = len(ctx.published)
    plugin.refresh_pane()  # in line: nothing more
    assert len(ctx.published) == n


@needs_register
def test_a_failed_write_is_not_tried_again_on_every_refresh(tmp_path):
    import os
    import stat

    _doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    ctx = Recorder(tmp_path / "plugin")
    register.sync(ch, ctx)
    folder = ch.data_dir / "geoarchaeology"
    os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
    try:
        bh.set_archaeological(ch, ["US3"])
        assert register.behind(ch, ctx) is True
        register.sync(ch, ctx)  # the write fails
        assert register.behind(ch, ctx) is False  # the same state: not tried again on the next refresh
        bh.set_archaeological_depth(ch, 1.0)
        assert register.behind(ch, ctx) is True  # something changed: tried again
    finally:
        os.chmod(folder, stat.S_IRWXU)
    register.sync(ch, ctx)
    assert register.behind(ch, ctx) is False


@needs_register
def test_the_window_refresh_after_an_undo_rewrites_the_file(tmp_path, monkeypatch):
    """The real path: the plugin in a window, the window's refresh (as after an undo) calls the pane's refresh."""
    pytest.importorskip("PySide6")
    import copy
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("PPG_RENDERER", "software")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from ppg_geoarchaeology import GeoarchaeologyPlugin
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.gui import main_window as mwmod
    from pyarchinit_photogrammetry.plugins import Context

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setenv("PPG_NO_PLUGINS", "1")
    QApplication.instance() or QApplication([])
    doc, ch = project(tmp_path)
    bh.save(ch, three_holes())
    doc.save()
    app.document = doc
    w = mwmod.MainWindow(doc, autoconnect=False)
    w.runner.show_dialog = False
    plugin = GeoarchaeologyPlugin()
    path = ch.data_dir / "geoarchaeology" / "validation.geojson"
    outcome = lambda: next(f["properties"]["outcome"]  # noqa: E731
                           for f in json.loads(path.read_text(encoding="utf-8"))["features"]
                           if f["properties"]["id"] == "S1")
    try:
        plugin.activate(Context("geoarchaeology", tmp_path / "plugin", window=w))
        assert not path.exists()  # activating and refreshing publish nothing
        bh.set_archaeological(ch, ["US3"])
        plugin._after()
        before = copy.deepcopy(ch.meta)
        assert outcome() == "positive"
        bh.set_archaeological(ch, {"US3": False})
        plugin._after()
        assert outcome() == "negative"
        ch.meta.clear()
        ch.meta.update(copy.deepcopy(before))  # the undo
        w.refresh_all()
        assert outcome() == "positive"
        assert json.loads(path.read_text(encoding="utf-8")) == register.validation_collection(ch)
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()
