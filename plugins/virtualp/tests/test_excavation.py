"""The questions on the database of the excavation: only what exists, and never who filled in the forms."""
import json

import pytest
from ppg_virtualp import excavation
from ppg_virtualp.jarvis import Jarvis, instructions
from pyarchinit_photogrammetry.pyarchinit import PyArchInit
from pyarchinit_photogrammetry.pyarchinit.demo_db import DEMO_SITE, create_demo_database
from test_plugin import project


@pytest.fixture(scope="module")
def pa(tmp_path_factory):
    pa = PyArchInit.connect(config_path=create_demo_database(tmp_path_factory.mktemp("db") / "home"))
    with pa.db.begin() as conn:
        for us, who in (("10", "Persona Finta"), ("11", "Persona Finta")):
            pa.db.insert(conn, "us_table", {"sito": "Altro", "area": "1", "us": us, "d_stratigrafica": "Fossa 100%",
                                            "schedatore": who, "unita_tipo": "US"}, id_column="id_us")
    return pa


def names(rows, field="d_stratigrafica"):
    return {r[field] for r in rows}


def test_it_counts_filters_groups_and_sums(pa):
    out = excavation.ask(pa.db, {"scheda": "us", "raggruppa": ["unita_tipo"]}, DEMO_SITE)
    assert out["totale"] == 3 and out["righe"][0] == {"unita_tipo": "US", "quante": 2} and out["gruppi"] == 2
    where = [{"campo": "d_stratigrafica", "come": "contiene", "valore": "MURO|crollo"}]
    out = excavation.ask(pa.db, {"scheda": "us", "dove": where, "campi": ["us", "d_stratigrafica"]}, DEMO_SITE)
    assert out["totale"] == 2 and names(out["righe"]) == {"Muro in pietre e malta", "Strato di crollo"}
    assert excavation.ask(pa.db, {"scheda": "us", "dove": [{"campo": "us", "come": "maggiore", "valore": "1"}]},
                          DEMO_SITE)["totale"] == 2
    total = sum(r.get("qty") or 0 for r in pa.db.query("pottery_table", sito=DEMO_SITE))
    assert excavation.ask(pa.db, {"scheda": "ceramica", "somma": "qty"}, DEMO_SITE)["somma"] == total


def test_the_question_is_never_sql(pa):
    for value in ("' OR 1=1 --", "%", "_"):
        where = [{"campo": "d_stratigrafica", "come": "contiene", "valore": value}]
        assert excavation.ask(pa.db, {"scheda": "us", "dove": where}, DEMO_SITE)["totale"] == 0, value
    where = [{"campo": "d_stratigrafica", "come": "contiene", "valore": "100%"}]
    assert excavation.ask(pa.db, {"scheda": "us", "dove": where})["totale"] == 2
    for wrong in ({"scheda": "us_table"}, {"scheda": "us", "campi": ["us; DROP TABLE us_table"]},
                  {"scheda": "us", "raggruppa": ["1"]}, {"scheda": "us", "somma": "x"}, {"scheda": "us", "dove": ["x"]},
                  {"scheda": "us", "dove": [{"campo": "us", "come": "maggiore", "valore": "tanti"}]}, {}):
        with pytest.raises(excavation.Wrong):
            excavation.ask(pa.db, wrong)


def test_who_filled_in_the_forms_stays_out(pa):
    for question in ({"campi": ["schedatore"]}, {"raggruppa": ["schedatore"]},
                     {"dove": [{"campo": "schedatore", "come": "pieno", "valore": ""}]}):
        with pytest.raises(excavation.Wrong) as wrong:
            excavation.ask(pa.db, {"scheda": "us", **question})
        assert "schedatore," not in str(wrong.value)
    everything = excavation.overview(pa.db)
    assert everything["us"]["quante"] == 5 and "Fossa 100% (2)" in everything["us"]["valori"]["d_stratigrafica"]
    assert "Persona Finta" not in json.dumps(everything) and "schedatore" not in everything["us"]["campi"]


def test_jarvis_asks_the_site_of_the_project_and_knows_what_there_is(pa, tmp_path):
    doc = project(tmp_path)
    jarvis = Jarvis(tmp_path / "r", document=lambda: doc, project=doc.path, pa=lambda: pa, sito=DEMO_SITE,
                    get_key=lambda k: "sk-x")
    assert "interroga_scavo" in {t["name"] for t in jarvis.specs()}
    assert jarvis.run("interroga_scavo", {"scheda": "us"})["totale"] == 3
    assert "Campi:" in jarvis.run("interroga_scavo", {"scheda": "us", "campi": ["x"]})["error"]
    assert "Strato di crollo" in jarvis.schema() and "Fossa" not in jarvis.schema()
    assert "# Database dello scavo" in instructions("it", schema=jarvis.schema())
    without = Jarvis(tmp_path / "r", document=lambda: doc, project=doc.path, get_key=lambda k: "sk-x")
    assert without.schema() == "" and "interroga_scavo" not in {t["name"] for t in without.specs()}
    assert "collegato" in without.run("interroga_scavo", {"scheda": "us"})["error"]
