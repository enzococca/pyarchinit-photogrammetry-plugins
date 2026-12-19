"""The feature kind ``loss`` (material lost since the earlier campaign) and the DXF layers of a restoration elevation:
``PERSO`` for losses, ``RESTAURO`` for a treatment with the pair of campaigns it comes from. A project saved before
either existed opens and exports as it did."""
from __future__ import annotations

import sqlite3

import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the outputs live on the program's elevations")

import conservation_samples as S  # noqa: E402
from ppg_conservation import outputs, records, vocabulary  # noqa: E402

Z0 = S.Z0
LOST = (1.0, Z0 + 2.4, 2.2, Z0 + 2.9)  # the top of the face, gone since the earlier campaign
RAISED = (3.2, Z0 + 2.4, 4.6, Z0 + 2.9)  # courses built again


def _gpkg_tables(path) -> set:
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT table_name FROM gpkg_contents")}
    finally:
        con.close()


def _old_campaign(tmp_path):
    """A campaign of decay, a crack, a treatment and a note, as a project saved before ``loss`` and ``pair``: its
    features carry no ``pair`` key."""
    doc, ch, entry = S.face(tmp_path)
    c = records.new_campaign(ch, entry["id"], surveyor="E. Cocca")
    cid = c["id"]
    records.add_feature(ch, cid, "decay", "ISCS.CRUST.BLACK_CRUST", S.box(S.BLACK_CRUST), intensity="high")
    records.add_feature(ch, cid, "decay", "ISCS.MISSING_PART", S.box(S.HOLE), depth_mm=30.0)
    records.add_feature(ch, cid, "crack", "ISCS.CRACK", S.groove(), width_mm=3.0)
    records.add_feature(ch, cid, "treatment", "INT.CLEANING", S.box(S.BLACK_CRUST),
                        treatment={"technique": "INT.CLEANING", "done": True})
    records.add_feature(ch, cid, "note", "ISCS.CRUST", f"POINT (3 {Z0 + 1.5})")
    for f in records.store(ch)["features"]:
        f.pop("pair", None)
    return doc, ch, entry, c


def _restoration_campaign(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    a = records.new_campaign(ch, entry["id"], date="2017-04-02", name="2017")
    b = records.new_campaign(ch, entry["id"], date="2024-04-02", name="2024")
    pair = [a["id"], b["id"]]
    lost = records.add_feature(ch, b["id"], "loss", "LOSS.MATERIAL", S.box(LOST), status="proposed",
                               source="proposed:restoration", pair=pair)
    raised = records.add_feature(ch, b["id"], "treatment", "INT.REINTEGRATION", S.box(RAISED),
                                 treatment={"technique": "INT.REINTEGRATION", "done": True}, pair=pair)
    plain = records.add_feature(ch, b["id"], "treatment", "INT.CLEANING", S.box(S.BLACK_CRUST),
                                treatment={"technique": "INT.CLEANING", "done": True})
    return doc, ch, entry, b, {"lost": lost, "raised": raised, "plain": plain, "pair": pair}


def test_loss_feature_added_and_accepted(tmp_path):
    doc, ch, entry, b, f = _restoration_campaign(tmp_path)
    lost = f["lost"]
    assert "loss" in records.FEATURE_KINDS and "pair" in records.FEATURE_FIELDS
    assert lost["kind"] == "loss" and lost["code"] == "LOSS.MATERIAL" and lost["status"] == "proposed"
    assert lost["pair"] == f["pair"] and lost["extent"] == pytest.approx(1.2 * 0.5, abs=1e-9)
    assert f["plain"]["pair"] is None
    assert records.accept(ch, [lost["id"]]) == 1
    assert records.feature(ch, lost["id"])["status"] == "accepted"
    # a loss is an area of its own term; a decay term is not a loss, a line is not a loss
    with pytest.raises(ValueError):
        records.add_feature(ch, b["id"], "loss", "ISCS.MISSING_PART", S.box(LOST))
    with pytest.raises(ValueError):
        records.add_feature(ch, b["id"], "decay", "LOSS.MATERIAL", S.box(LOST))
    with pytest.raises(ValueError):
        records.add_feature(ch, b["id"], "loss", "LOSS.MATERIAL", S.groove())
    with pytest.raises(ValueError):
        records.add_feature(ch, b["id"], "loss", "LOSS.MATERIAL", S.box(LOST), pair=["only-one"])
    records.update_feature(ch, lost["id"], pair=None)
    assert records.feature(ch, lost["id"])["pair"] is None


def test_loss_in_tables_and_gpkg(tmp_path):
    from pyarchinit_photogrammetry.io import gpkg

    doc, ch, entry, b, f = _restoration_campaign(tmp_path)
    data = outputs.table_data(ch, b["id"])
    assert all(f["lost"]["id"] != row[0] for row in data["Elementi"]["rows"])  # still proposed: left out
    records.accept(ch, [f["lost"]["id"]])
    data = outputs.table_data(ch, b["id"])
    row = next(r for r in data["Elementi"]["rows"] if r[0] == f["lost"]["id"])
    head = data["Elementi"]["headers"]
    assert row[head.index("Tipo")] == "perso" and row[head.index("Unità")] == "m²"
    assert row[head.index("Codice")] == "LOSS.MATERIAL"
    assert "perso" in outputs.TABLES and outputs.TABLES["perso"][2] == ("loss",)
    out = outputs.geopackages(ch, b["id"], tmp_path / "g", "campagna")
    assert "perso" in _gpkg_tables(out["gpkg"]) and "perso" in _gpkg_tables(out["gpkg_world"])
    rows = gpkg.read_table(out["gpkg"], "perso")
    assert len(rows) == 1 and rows[0][1]["code"] == "LOSS.MATERIAL" and rows[0][1]["kind"] == "loss"
    assert rows[0][1]["pair"] == "; ".join(f["pair"])
    assert len(gpkg.read_table(out["gpkg_world"], "perso")) == 1
    assert len(gpkg.read_table(out["gpkg"], "interventi")) == 2


def test_dxf_layers_perso_and_restauro(tmp_path):
    import ezdxf

    doc, ch, entry, b, f = _restoration_campaign(tmp_path)
    records.accept(ch, [f["lost"]["id"]])
    vocab = vocabulary.load(ch)
    assert outputs.dxf_layer(vocab, f["lost"]) == "PERSO"
    assert outputs.dxf_layer(vocab, f["raised"]) == "RESTAURO"
    assert outputs.dxf_layer(vocab, f["plain"]) == "INTERVENTI"
    d = ezdxf.readfile(outputs.dxf(ch, b["id"], tmp_path / "d" / "restauro.dxf"))
    names = {layer.dxf.name for layer in d.layers}
    assert {"PERSO", "RESTAURO", "INTERVENTI", "BORDO"} <= names
    msp = d.modelspace()
    assert len([e for e in msp.query('LWPOLYLINE[layer=="PERSO"]') if e.closed]) == 1
    assert len(msp.query('HATCH[layer=="PERSO"]')) == 1
    assert len([e for e in msp.query('LWPOLYLINE[layer=="RESTAURO"]') if e.closed]) == 1
    leg = vocabulary.legend(ch)["LOSS.MATERIAL"]
    assert d.layers.get("PERSO").rgb == tuple(int(leg["colour"][i:i + 2], 16) for i in (1, 3, 5))
    assert msp.query('HATCH[layer=="PERSO"]')[0].dxf.pattern_name == leg["hatch"]["dxf"]


def test_old_records_without_loss_still_export(tmp_path):
    """A store written before ``loss`` and ``pair`` (review focus 4): it opens, and its exports hold the same layers,
    tables, sheets and styles as before - no PERSO or RESTAURO layer, no ``perso`` table, no new column."""
    import ezdxf

    doc, ch, entry, c = _old_campaign(tmp_path)
    doc.save()
    import pyarchinit_photogrammetry as ppg

    doc = ppg.Document.open(doc.path)
    ch = doc.chunk
    assert all("pair" not in f for f in records.features(ch))
    vocab = vocabulary.load(ch)
    assert {outputs.dxf_layer(vocab, f) for f in records.features(ch)} == {
        "DEGRADO_DISCOLORATION_DEPOSIT", "DEGRADO_MATERIAL_LOSS", "LESIONI", "INTERVENTI", "NOTE"}
    out = outputs.export_campaign(ch, c["id"], tmp_path / "x")
    d = ezdxf.readfile(out["dxf"])
    assert sorted(layer.dxf.name for layer in d.layers) == [
        "0", "BORDO", "DEGRADO_DISCOLORATION_DEPOSIT", "DEGRADO_MATERIAL_LOSS", "Defpoints", "INTERVENTI", "LESIONI",
        "NOTE"]
    old = {"degrado", "interventi", "lesioni", "note"}
    assert _gpkg_tables(out["gpkg"]) == old and _gpkg_tables(out["gpkg_world"]) == old
    assert set(out["styles"]) == old
    con = sqlite3.connect(out["gpkg"])
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(interventi)")}
    finally:
        con.close()
    assert "pair" not in cols
    data = outputs.table_data(ch, c["id"])
    assert list(data) == ["Elementi", "Aree per termine", "Aree per famiglia", "Lesioni", "Interventi",
                          "Rapporto EN 16096"]
    assert len(data["Elementi"]["rows"]) == 5 and len(data["Interventi"]["rows"]) == 1
    # an old feature is edited without a pair, and stays without one in the outputs
    fid = next(f["id"] for f in records.features(ch) if f["kind"] == "treatment")
    records.update_feature(ch, fid, notes="ripresa")
    assert outputs.dxf_layer(vocab, records.feature(ch, fid)) == "INTERVENTI"


def test_loss_colour_and_hatch_unique():
    leg = vocabulary.legend(None)
    loss = leg["LOSS.MATERIAL"]
    term = vocabulary.load().term("LOSS.MATERIAL")
    assert term.kind == "loss" and term.geometry == "area"
    assert term.names["it"] == "Perdita di materiale dopo la campagna precedente"
    assert term.names["en"] == "Material lost since the earlier campaign"
    others = {code: e for code, e in leg.items() if code != "LOSS.MATERIAL"}
    assert all(e["colour"].lower() != loss["colour"].lower() for e in others.values())
    assert all((e.get("hatch") or {}).get("mpl") != loss["hatch"]["mpl"] for e in others.values())
    assert loss["hatch"]["mpl"] and loss["hatch"]["dxf"]
