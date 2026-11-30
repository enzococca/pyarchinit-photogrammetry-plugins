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
    assert register.outcome(hole("S5", [(0.0, 1.5, "US2")], depth=1.5), flags, 2.0) == ("negative", None)  # whole hole
    assert register.outcome(hole("S6", [(0.0, 2.0, "US2")]), flags, 2.0) == ("negative", None)  # to the max depth
    assert register.outcome(hole("S7", [(0.0, 2.0, "US2"), (2.0, 3.0, "US3")]), flags, 2.0) == ("positive", 2.0)
    assert register.outcome(s1, {}, 2.0) == ("unknown", None)  # no flag on any of its units
    assert register.outcome(s1, {"US9": True}, 2.0) == ("unknown", None)
    assert register.outcome(hole("S8", []), flags, 2.0) == ("unknown", None)  # not logged
    # one unit flagged in the hole: the others count as not archaeological
    assert register.outcome(s2, {"US1": False}, 2.0) == ("negative", None)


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
