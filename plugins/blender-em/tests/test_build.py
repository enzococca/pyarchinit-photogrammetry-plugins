"""The em.json built from the US forms of a PyArchInit database, read back with the plugin's own reader."""
from __future__ import annotations

import json
import sqlite3

import pytest

from ppg_blender_em import build
from ppg_blender_em import emjson as em


def _row(us, area="1", tipo="US", rapporti="", per=None, fase=None, per_fin=None, fase_fin=None, sito="Scavo",
         node_uuid=None, d=""):
    return {"sito": sito, "area": area, "us": us, "unita_tipo": tipo, "rapporti": rapporti,
            "periodo_iniziale": per, "fase_iniziale": fase, "periodo_finale": per_fin, "fase_finale": fase_fin,
            "node_uuid": node_uuid, "d_stratigrafica": d}


def _edges(matrix):
    names = {u.id: u.name for u in matrix.units}
    return sorted((names[e.source], e.edge_type, names[e.target]) for e in matrix.edges)


def _round_trip(tmp_path, doc):
    path = build.write(doc, tmp_path / "Scavo.em.json")
    return em.load(path)


def test_the_demo_database_round_trip(tmp_path):
    from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit
    from pyarchinit_photogrammetry.pyarchinit.demo_db import DEMO_SITE, create_demo_database

    create_demo_database(tmp_path / "pa", demo_content=False)
    db = tmp_path / "pa" / "pyarchinit_DB_folder" / "demo.sqlite"
    con = sqlite3.connect(db)  # a period of the site with its label, as PyArchInit's period form writes it
    con.execute("INSERT INTO periodizzazione_table (id_perfas, sito, periodo, fase, cron_iniziale, cron_finale, "
                "descrizione, datazione_estesa) VALUES (1, ?, 1, '1', -100, 300, 'Fase romana', 'I sec. a.C. - III sec. d.C.')",
                (DEMO_SITE,))
    con.execute("UPDATE us_table SET periodo_iniziale = '1', fase_iniziale = '1', periodo_finale = '1', fase_finale = '1'")
    con.execute("UPDATE us_table SET node_uuid = 'uuid-' || us")
    con.commit()
    con.close()
    pa = PyArchInit.connect(str(db))
    forms = pa.stratigraphic_units(DEMO_SITE)
    doc, report = build.from_pyarchinit(pa, DEMO_SITE)
    matrix = _round_trip(tmp_path, doc)
    # the same units: every US form, its node_uuid as the node id, the composite name of PyArchInit
    assert sorted((u.id, u.name, u.area, u.tipo, u.us) for u in matrix.units) == sorted(
        (f"uuid-{f['us']}", f"{f['area']}.{f['unita_tipo']}{f['us']}", f["area"], f["unita_tipo"], f["us"]) for f in forms)
    # the same edges: «copre 3» in the form of US 1 and «coperto da 1» in the form of US 3 are one edge
    assert _edges(matrix) == [("1.US1", "overlies", "1.US3"), ("1.USM2", "abuts", "1.US3")]
    # the same epochs: the period of the site, named as PyArchInit names it, with its dates
    assert [(e.id, e.name, e.start, e.end) for e in matrix.epochs] == [
        ("epoch_1_1", "I sec. a.C. - III sec. d.C.", -100.0, 300.0)]
    assert all(u.epoch is not None and u.epoch.id == "epoch_1_1" for u in matrix.units)
    assert matrix.graph_id == DEMO_SITE and matrix.name == DEMO_SITE
    assert report.units == 3 and report.edges == 2 and report.epochs == 1 and not report.problems()


def test_units_without_relations_or_period(tmp_path):
    doc, report = build.from_rows([_row("1", rapporti="[['Copre', '2', '1', 'Scavo']]", per="1", fase="1"),
                                   _row("2", per="1", fase="1"), _row("5")], "Scavo")
    matrix = _round_trip(tmp_path, doc)
    assert [u.name for u in matrix.units] == ["1.US1", "1.US2", "1.US5"]
    assert matrix.named("1.US5").epoch is None and matrix.named("1.US1").epoch.name == "Periodo 1 fase 1"
    assert report.isolated == ["1.US5"] and report.no_period == ["1.US5"]
    # a unit without a node_uuid takes the id PyArchInit gives it
    assert matrix.named("1.US5").id == "Scavo_5_US"


def test_relations_outside_the_site_or_the_area(tmp_path):
    rows = [_row("1", rapporti="[['Copre', '2', '1', 'Scavo'], ['Taglia', '7', '1', 'Altro sito'], "
                               "['Riempie', '9', '1', 'Scavo'], ['Si lega a', '3', '2', 'Scavo']]"),
            _row("2"), _row("3", area="2")]
    doc, report = build.from_rows(rows, "Scavo")
    assert _edges(_round_trip(tmp_path, doc)) == [("1.US1", "bonded_to", "2.US3"), ("1.US1", "overlies", "1.US2")]
    assert report.outside == ["1.US1 Taglia 7 (Altro sito)"] and report.missing == ["1.US1 Riempie 9 (area 1)"]
    # the area chosen: the units of another area are outside it
    doc, report = build.from_rows(rows, "Scavo", areas=["1"])
    assert [u.name for u in _round_trip(tmp_path, doc).units] == ["1.US1", "1.US2"]
    assert "1.US1 Si lega a 3 (area 2)" in report.outside


def test_reciprocal_relations_are_one_edge(tmp_path):
    rows = [_row("1", rapporti="[['Copre', '2', '1', 'Scavo'], ['Uguale a', '3', '1', 'Scavo'], ['>', '2', '1', 'Scavo']]"),
            _row("2", rapporti="[['Coperto da', '1', '1', 'Scavo'], ['<', '1', '', '']]"),
            _row("3", rapporti="[['Uguale a', '1', '1', 'Scavo']]")]
    doc, report = build.from_rows(rows, "Scavo")
    assert _edges(_round_trip(tmp_path, doc)) == [("1.US1", "equals", "1.US3"), ("1.US1", "is_after", "1.US2"),
                                                  ("1.US1", "overlies", "1.US2")]
    assert report.edges == 3 and not report.cycles


def test_cycles_are_said_not_a_crash(tmp_path):
    rows = [_row("1", rapporti="[['Copre', '2', '1', 'Scavo']]"), _row("2", rapporti="[['Taglia', '3', '1', 'Scavo']]"),
            _row("3", rapporti="[['Riempie', '1', '1', 'Scavo']]"), _row("4", rapporti="[['Copre', '5', '1', 'Scavo']]"),
            _row("5", rapporti="[['Uguale a', '4', '1', 'Scavo']]"), _row("6")]
    doc, report = build.from_rows(rows, "Scavo")
    matrix = _round_trip(tmp_path, doc)
    assert len(matrix.edges) == 5  # the edges are written as declared
    assert report.cycles == [["1.US1", "1.US2", "1.US3"], ["1.US4", "1.US5"]]
    assert "1.US1 > 1.US2 > 1.US3" in build.report_text(report)


def test_unknown_relations_duplicates_and_paradata(tmp_path):
    rows = [_row("1", rapporti="[['Sta sopra', '2', '1', 'Scavo'], ['>>', '2', '1', 'Scavo'], ['Copre', '1', '1', 'Scavo']]"),
            _row("2"), _row("2", rapporti="[['Copre', '9', '1', 'Scavo']]"), _row("9"), _row("", tipo="US"),
            _row("4", tipo="Extractor")]
    doc, report = build.from_rows(rows, "Scavo")
    matrix = _round_trip(tmp_path, doc)
    assert [u.name for u in matrix.units] == ["1.US1", "1.US2", "1.US9"]  # an extractor is paradata, not a unit
    assert report.unknown == ["1.US1 Sta sopra 2"] and report.duplicates == ["1.US2"]
    # the relations of a form written twice are not lost: they go to the unit kept, once
    assert _edges(matrix) == [("1.US2", "overlies", "1.US9")]


def test_a_number_two_forms_share_follows_pyarchinit(tmp_path):
    """US 2 and USM 2 in one area: PyArchInit's exporter takes the first form of the same family (stratigraphic or
    paradata) - the type written in the relation first, when it has one; the choice is said."""
    rows = [_row("2"), _row("2", tipo="USM"), _row("8", rapporti="[['Copre', '2', '1', 'Scavo']]"),
            _row("7", rapporti="[['Si appoggia a', '2', '1', 'Scavo', 'USM']]")]
    doc, report = build.from_rows(rows, "Scavo")
    assert _edges(_round_trip(tmp_path, doc)) == [("1.US7", "abuts", "1.USM2"), ("1.US8", "overlies", "1.US2")]
    assert report.chosen == ["1.US8 Copre 2 -> 1.US2 (anche 1.USM2)"]


def test_a_relation_without_its_area_looks_in_the_other_areas(tmp_path):
    rows = [_row("1", rapporti="copre 5"), _row("5", area="2")]
    doc, report = build.from_rows(rows, "Scavo")
    assert _edges(_round_trip(tmp_path, doc)) == [("1.US1", "overlies", "2.US5")] and not report.problems()


def test_a_node_uuid_shared_by_two_forms(tmp_path):
    rows = [_row("1", node_uuid="u"), _row("2", node_uuid="u"), _row("3", node_uuid="Scavo_2_US")]
    doc, report = build.from_rows(rows, "Scavo")
    matrix = _round_trip(tmp_path, doc)
    assert len({u.id for u in matrix.units}) == 3  # the id made up for US 2 is not one of the database's
    us2 = matrix.named("1.US2")
    assert us2.id == "Scavo_2_US_2" and "node_uuid" not in us2.data
    assert matrix.named("1.US1").data["node_uuid"] == "u"
    assert report.shared_uuid == ["1.US2 (u, di 1.US1)"]


def test_a_period_without_its_phase(tmp_path):
    periods = [{"periodo": 1, "fase": "1", "datazione_estesa": "Età romana"},
               {"periodo": 2, "fase": "1", "datazione_estesa": "Tardoantico I"},
               {"periodo": 2, "fase": "2", "datazione_estesa": "Tardoantico II"}]
    rows = [_row("1", per="1"), _row("2", per="2")]
    doc, _report = build.from_rows(rows, "Scavo", periods=periods)
    matrix = _round_trip(tmp_path, doc)
    assert matrix.named("1.US1").epoch.id == "epoch_1_1"  # the only phase of period 1
    assert matrix.named("1.US2").epoch.id == "epoch_2_"  # period 2 has two: the period itself


def test_a_failed_write_leaves_no_temporary_file(tmp_path, monkeypatch):
    from pathlib import Path

    doc, _report = build.from_rows([_row("1")], "Scavo")

    def broken(self, *a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", broken)
    with pytest.raises(OSError):
        build.write(doc, tmp_path / "Scavo.ppg.em.json")
    assert list(tmp_path.iterdir()) == []


def test_epochs_span_from_the_first_to_the_last_period(tmp_path):
    periods = [{"periodo": 1, "fase": "1", "datazione_estesa": "Età romana", "cron_iniziale": -100, "cron_finale": 300},
               {"periodo": 1, "fase": "2", "datazione_estesa": "Età romana", "cron_iniziale": 300, "cron_finale": 400},
               {"periodo": 2, "fase": "1", "descrizione": "Tardoantico"}]
    rows = [_row("1", per="1", fase="1", per_fin="2", fase_fin="1"), _row("2", per="2", fase="1")]
    doc, _report = build.from_rows(rows, "Scavo", periods=periods)
    matrix = _round_trip(tmp_path, doc)
    # two periods with one label are told apart, as PyArchInit does
    assert [e.name for e in matrix.epochs] == ["Età romana (periodo 1, fase 1)", "Età romana (periodo 1, fase 2)",
                                               "Tardoantico"]
    assert all(e.color for e in matrix.epochs)
    graph = doc["graphs"]["Scavo"]
    survive = sorted(e["target"] for e in graph["edges"] if e["edge_type"] == "survive_in_epoch")
    assert survive == ["epoch_1_2", "epoch_2_1"]  # US 1 lives on to the end of its last period
    assert matrix.named("1.US2").epoch.name == "Tardoantico"


def test_the_file_is_an_em_json_container(tmp_path):
    doc, _report = build.from_rows([_row("1")], "Scavo")
    path = build.write(doc, tmp_path / "out" / "Scavo.em.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["header"]["format"] == "em.json" and data["active_graph_id"] == "Scavo"
    assert set(data["graphs"]) == {"Scavo"}
    with pytest.raises(ValueError):
        build.from_rows([], "Scavo")  # a site without forms: nothing to build, said
    assert build.default_name("Villa / dei Volusii") == "Villa _ dei Volusii.ppg.em.json"
