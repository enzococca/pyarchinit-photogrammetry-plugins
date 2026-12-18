"""Proposals, their ledger and the virtual units beside the em.json. The site is invented."""
from __future__ import annotations

import json
import logging
import os
import random
import threading
from collections import Counter
from dataclasses import replace
from itertools import count
from pathlib import Path

import pytest

from ppg_blender_em import emjson, recon, scene
from ppg_blender_em.build import LATER, SAME_TIME
from ppg_blender_em.recon import AmbiguousArea, Ledger, Proposal, ReconError, accept, choose, next_name, overlay_path, withdraw

CONTEXT = "PPG Contesto ambientale"


def site(folder, units=(("1", "US", "12"), ("1", "US", "13"), ("2", "US", "5")), epochs=("e1", "e2", "e3"), graph="Prova", drop=(), extra=()):
    """An em.json of PyArchInit: US 12 and 5 of the first phase, US 13 of the second."""
    nodes = [{"id": "e1", "node_type": "EpochNode", "name": "Fase I", "data": {"start_time": -100, "end_time": 100}},
             {"id": "e2", "node_type": "EpochNode", "name": "Fase II", "data": {"start_time": 100, "end_time": 300}},
             {"id": "e3", "node_type": "EpochNode", "name": "Fase III", "data": {"start_time": 300, "end_time": 500}}]
    nodes = [n for n in nodes if n["id"] in epochs]
    edges = []
    for area, tipo, us in units:
        if f"n{us}" in drop:
            continue
        nodes.append({"id": f"n{us}", "node_type": "US", "name": f"{area}.{tipo}{us}",
                      "data": {"us": us, "area": area, "unita_tipo": tipo, "node_uuid": f"n{us}", "sito": "Prova"}})
        edges.append({"id": f"f{us}", "edge_type": "has_first_epoch", "source": f"n{us}", "target": "e2" if us == "13" else "e1"})
    doc = {"header": {"format": "em.json", "version": "1.0", "schema_version": 2},
           "graphs": {graph: {"graph_id": graph, "name": graph, "nodes": nodes + list(extra), "edges": edges}}, "active_graph_id": graph}
    path = folder / "EM" / "Prova.em.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def em(tmp_path):
    return site(tmp_path)


@pytest.fixture
def folders(em):
    return scene.project_folders(emjson=em)


BUILT = count(1)  # each proposal has objects of its own


def given(**more):
    """What recon_propose hands over."""
    return {"name": "Muro nord", "type": "USVs", "part": "missing", "epoch": {"id": "e1", "name": "Fase I"},
            "completes": [{"id": "n12", "name": "1.US12"}], "rests_on": [], "method": "per simmetria", "objects": [f"Muro {next(BUILT)}"],
            "collections": ["Fase I", "PPG Ricostruzioni"], "measures": {"size_m": [2, 1, 3], "height_m": 3, "box_footprint_m2": 2, "volume_m3": 6}, **more}


def proposed(em, folders, request="Alza il muro nord fino a 3 m", **more) -> Proposal:
    answer = recon.propose(given(**more), emjson.load(em), folders, request=request, provider="anthropic", model="un-modello")
    return Ledger(folders).get(answer["id"])


def accepted(em, folders, **more) -> str:
    return accept(proposed(em, folders, **more), emjson.load(em), folders)


def write(folder, name, graphs, epochs="{0}", sito="Prova"):
    """An em.json of several graphs: ``{graph: [(area, us, phase)]}``; ``epochs``: how the ids of the epochs are made."""
    doc = {"header": {"format": "em.json", "version": "1.0", "schema_version": 2}, "graphs": {}, "active_graph_id": next(iter(graphs))}
    for gid, units in graphs.items():
        nodes = [{"id": epochs.format(f"e{k}"), "node_type": "EpochNode", "name": f"Fase {'I' * k}",
                  "data": {"start_time": 200 * k - 300, "end_time": 200 * k - 100}} for k in (1, 2, 3)]
        nodes += [{"id": f"n{us}", "node_type": "US", "name": f"{area}.US{us}", "data": {"us": us, "area": area, "unita_tipo": "US", "sito": sito}}
                  for area, us, _ in units]
        edges = [{"id": f"f{us}", "edge_type": "has_first_epoch", "source": f"n{us}", "target": epochs.format(f"e{k}")} for _, us, k in units]
        doc["graphs"][gid] = {"graph_id": gid, "name": gid, "nodes": nodes, "edges": edges}
    path = folder / "EM" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def edges(em) -> set:
    return {(e.edge_type, e.source, e.target) for e in emjson.load(em).edges}


US12, US13, US5 = ({"id": f"n{us}", "name": name} for us, name in (("12", "1.US12"), ("13", "1.US13"), ("5", "2.US5")))
FIRST, SECOND, THIRD = ({"id": f"e{k}", "name": f"Fase {'I' * k}"} for k in (1, 2, 3))


def overlay(em) -> dict:
    doc = json.loads(overlay_path(em).read_text(encoding="utf-8"))
    [graph] = doc["graphs"].values()
    return graph


def links(em, node) -> set:
    return {(e["edge_type"], e["target"]) for e in overlay(em)["edges"] if e["source"] == node and e["edge_type"] != "has_documentation"}


# -- accept ----------------------------------------------------------------------------------------

def test_accept_writes_the_usv_with_its_edges(em, folders):
    p = proposed(em, folders)
    assert p.unit == "1.USVs1" and p.state == "proposed" and (p.volume, p.height, p.footprint) == (6, 3, 2)
    node_id = accept(p, emjson.load(em), folders)
    graph = overlay(em)
    unit = next(n for n in graph["nodes"] if n["id"] == node_id)
    assert (unit["node_type"], unit["name"]) == ("USVs", "1.USVs1")
    assert {k: unit["data"][k] for k in ("us", "area", "unita_tipo", "node_uuid", "sito")} == {
        "us": "1", "area": "1", "unita_tipo": "USVs", "node_uuid": node_id, "sito": "Prova"}
    assert links(em, node_id) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}
    [said] = [e for e in graph["edges"] if e["edge_type"] == "has_documentation"]
    assert said["source"] == node_id
    document = next(n for n in graph["nodes"] if n["id"] == said["target"])
    assert document["node_type"] == "document"  # the node_type of s3dgraphy's DocumentNode
    data = document["data"]
    assert (data["request"], data["provider"], data["model"]) == ("Alza il muro nord fino a 3 m", "anthropic", "un-modello")
    assert data["date"].startswith(data["acquired"]) and data["parameters"]["method"] == "per simmetria" and "url" not in data
    kept = Ledger(folders).get(p.id)
    assert (kept.state, kept.node_id) == ("accepted", node_id)
    u = emjson.load(em).unit(node_id)
    assert u.data["recon"] is True and u.epoch.name == "Fase I" and u.tipo == "USVs" and u.us == "1"
    assert all("recon" not in x.data for x in emjson.load(em).units if x.id != node_id)


def test_a_later_addition_is_after(em, folders):
    assert links(em, accepted(em, folders, later=True)) == {("is_after", "n12"), ("has_first_epoch", "e1")}


def test_what_it_rests_on_follows_the_same_rule(em, folders):
    node = accepted(em, folders, completes=[], rests_on=[{"id": "n12", "name": "1.US12"}], type="USVn")
    assert links(em, node) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}


def test_phases_of_the_same_element_are_linked_by_is_after(em, folders):
    third = accepted(em, folders, epoch={"id": "e3", "name": "Fase III"})
    first = accepted(em, folders)
    second = accepted(em, folders, epoch={"id": "e2", "name": "Fase II"})
    # a unit of the first phase is not of one time with a hypothesis of the second
    assert links(em, first) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}
    assert links(em, second) == {("is_after", "n12"), ("is_after", first), ("has_first_epoch", "e2")}
    assert ("is_after", second) in links(em, third)
    # another element of the area has nothing to do with them
    other = accepted(em, folders, completes=[{"id": "n13", "name": "1.US13"}], epoch={"id": "e2", "name": "Fase II"})
    assert links(em, other) == {("has_same_time", "n13"), ("has_first_epoch", "e2")}


def test_numbers_follow_the_area_and_skip_discarded(em, folders):
    assert proposed(em, folders).unit == "1.USVs1"
    second = proposed(em, folders, epoch={"id": "e2", "name": "Fase II"})
    second.state = "discarded"
    Ledger(folders).save(second)
    assert second.unit == "1.USVs2"
    assert proposed(em, folders, name="Altro").unit == "1.USVs3"
    assert proposed(em, folders, type="VSF").unit == "1.VSF1"
    assert proposed(em, folders, completes=[{"id": "n5", "name": "2.US5"}]).unit == "2.USVs1"
    with pytest.raises(ReconError, match="scartata"):
        accept(second, emjson.load(em), folders)


def test_the_number_taken_meanwhile_in_pyarchinit(em, folders):
    p = proposed(em, folders)
    site(folders.base, extra=[{"id": "x", "node_type": "USVs", "name": "1.USVs1", "data": {"us": "1", "area": "1", "unita_tipo": "USVs"}}])
    node = accept(p, emjson.load(em), folders)
    assert emjson.load(em).unit(node).name == "1.USVs2" == Ledger(folders).get(p.id).unit


def test_units_in_two_areas_need_a_choice(em, folders):
    matrix = emjson.load(em)
    with pytest.raises(AmbiguousArea) as caught:
        next_name(matrix, "USVs", ["1", "2"], "Prova")
    assert caught.value.places == [("1", "Prova"), ("2", "Prova")]
    assert next_name(matrix, "USVs", "2", "Prova") == "2.USVs1"
    two = [{"id": "n12", "name": "1.US12"}, {"id": "n5", "name": "2.US5"}]
    p = proposed(em, folders, completes=two)
    assert p.area is None and p.unit == "" and p.to_choose == ["area"]
    with pytest.raises(AmbiguousArea, match="aree"):
        accept(p, matrix, folders)
    assert not overlay_path(em).exists()
    with pytest.raises(ReconError):
        choose(p, matrix, folders, area="7")
    p = choose(p, matrix, folders, area="2")
    assert p.unit == "2.USVs1" and Ledger(folders).get(p.id).area == "2"
    node = accept(p, matrix, folders)
    assert links(em, node) >= {("has_same_time", "n12"), ("has_same_time", "n5")}


def test_the_epoch_still_to_choose(em, folders):
    answer = recon.propose(given(epoch=None), emjson.load(em), folders)
    assert answer["to_choose"] == ["epoch"]
    p = Ledger(folders).get(answer["id"])
    with pytest.raises(ReconError, match="epoca"):
        accept(p, emjson.load(em), folders)
    assert not overlay_path(em).exists() and Ledger(folders).get(p.id).state == "proposed"
    p = choose(p, emjson.load(em), folders, epoch="Fase II")
    assert p.to_choose == [] and ("has_first_epoch", "e2") in links(em, accept(p, emjson.load(em), folders))


def test_the_type_can_be_changed(em, folders):
    p = choose(proposed(em, folders), emjson.load(em), folders, node_type="VSF")
    assert (p.node_type, p.unit) == ("VSF", "1.VSF1")
    with pytest.raises(ReconError):
        choose(p, emjson.load(em), folders, node_type="US")


def test_the_emjson_itself_is_never_written(em, folders):
    before, when = em.read_bytes(), os.stat(em).st_mtime_ns
    node = accepted(em, folders)
    emjson.load(em)
    withdraw(node, folders)
    assert em.read_bytes() == before and os.stat(em).st_mtime_ns == when


def test_two_accepts_in_a_row_keep_both(em, folders):
    matrix = emjson.load(em)  # read once, before both
    a, b = proposed(em, folders), proposed(em, folders, name="Altro")
    nodes = [accept(a, matrix, folders), accept(b, matrix, folders)]
    assert [emjson.load(em).unit(n).name for n in nodes] == ["1.USVs1", "1.USVs2"]
    assert accept(a, matrix, folders) == nodes[0]  # a second click
    assert len(overlay(em)["nodes"]) == 4


def test_proposals_and_accepts_from_several_threads(em, folders):
    matrix, errors = emjson.load(em), []

    def work():
        try:
            accept(Ledger(folders).get(recon.propose(given(), matrix, folders)["id"]), matrix, folders)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(8)]
    [x.start() for x in threads], [x.join() for x in threads]
    assert errors == []
    assert sorted(u.name for u in emjson.load(em).units if u.data.get("recon")) == [f"1.USVs{k}" for k in range(1, 9)]
    assert {p.state for p in Ledger(folders).all()} == {"accepted"}


def test_an_accept_cut_before_the_ledger_is_not_doubled(em, folders, monkeypatch):
    p = proposed(em, folders)
    with monkeypatch.context() as m:
        m.setattr(Ledger, "_put", lambda *a: (_ for _ in ()).throw(OSError("power cut")))
        with pytest.raises(OSError):
            accept(p, emjson.load(em), folders)
    assert p.state == "proposed"
    again = Ledger(folders).get(p.id)
    assert again.state == "proposed"
    node = accept(again, emjson.load(em), folders)
    assert [n["id"] for n in overlay(em)["nodes"] if n["node_type"] == "USVs"] == [node]


def test_an_overlay_that_was_lost_is_written_again(em, folders):
    p = proposed(em, folders)
    old = Ledger(folders).get(p.id)
    node = accept(p, emjson.load(em), folders)
    overlay_path(em).unlink()
    assert accept(old, emjson.load(em), folders) == node and emjson.load(em).unit(node).name == "1.USVs1"
    # in PyArchInit by now: the overlay has nothing to add
    overlay_path(em).unlink()
    site(folders.base, extra=[{"id": node, "node_type": "USVs", "name": "1.USVs1", "data": {"us": "1", "area": "1", "unita_tipo": "USVs"}}])
    assert accept(old, emjson.load(em), folders) == node and not overlay_path(em).exists()


def test_a_linked_unit_gone_before_the_accept(em, folders):
    p = proposed(em, folders)
    matrix = emjson.load(em)
    site(folders.base, drop=("n12",))
    with pytest.raises(ReconError, match="1.US12"):
        accept(p, matrix, folders)


def test_a_matrix_that_is_not_a_file(em, folders):
    matrix = emjson.read(json.loads(em.read_text(encoding="utf-8")))
    with pytest.raises(ReconError, match="em.json"):
        accept(proposed(em, folders), matrix, folders)


def test_names_not_in_ascii(em, folders):
    p = proposed(em, folders, name="Città – Õ 塔 «torre»", request="Ricostruisci la città è così")
    node = accept(p, emjson.load(em), folders)
    for path in (overlay_path(em), folders.base / "recon.json"):
        assert "Città – Õ 塔 «torre»" in path.read_bytes().decode("utf-8")
    assert "Città – Õ 塔 «torre»" in emjson.load(em).unit(node).description


def test_no_path_in_the_overlay(em, folders):
    accepted(em, folders, request="Come in /Users/qualcuno/foto/torre.jpg", method="da C:\\Dati\\rilievo\\muro.png")
    text = overlay_path(em).read_text(encoding="utf-8")
    assert "qualcuno" not in text and "Dati" not in text and "torre" in text and "muro" in text


def test_no_private_text_in_the_overlay(em, folders):
    """The request stays in recon.json as it was written; the overlay travels, and the em.json of the site with it."""
    from types import SimpleNamespace

    doc = SimpleNamespace(meta={"sito": "Tell Segreto"}, chunks=[], path=None)
    said = ("Chiedi a Tell Segreto: alza il muro a (512340.25, 4183760.5), quota 197,4 m s.l.m., 37°48'06.1\" N, 15.123456, "
            "EPSG:32633, scrivi a mario@esempio.it")
    answer = recon.propose(given(method="Altezza 3,20 m come a E 512.340,25 di Tell Segreto"), emjson.load(em), folders, request=said,
                           provider="local", model="/Users/qualcuno/modelli/qwen-35b.gguf")
    p = Ledger(folders).get(answer["id"])
    assert p.request == said and p.model == "qwen-35b.gguf"
    node = accept(p, emjson.load(em), folders, document=doc)
    text = overlay_path(em).read_text(encoding="utf-8")
    for private in ("Segreto", "512340", "4183760", "512.340", "32633", "mario@", "qualcuno", "modelli"):
        assert private not in text, private
    matrix = emjson.load(em)
    data = matrix.documents[node]["data"]
    assert "alza il muro" in data["request"] and "Altezza 3,20 m" in data["parameters"]["method"] and data["model"] == "qwen-35b.gguf"
    about = matrix.unit(node).description
    assert "alza il muro" not in about and "ipotesi ricostruttiva" in about and "1.US12" in about and "3 m" in about and "Altezza 3,20 m" in about
    assert Ledger(folders).get(p.id).request == said


@pytest.mark.parametrize("text", [
    "Alto 2,5 e largo 0.62 o poco più", "a wall 3 m long 2.5 m wide", "Come US 120 125 130 e USM 1204", "Altezza 3,20 m, lato 12 m, 1.320 m³",
    "volume 486.320 m³, area 125.500,5 m²", "spessore 0.625 m, passo 1,405 m", "inclinato di 12° a N, datato 1250-1300",
    "muro lungo 4,50 N-S", "486.320 mc", "125.500 m", "US 100234", "120.000 mattoni", "100000 a.C.", "1:100000", "12° 30' a N", "azimut 45° 30'", "1.6180",
    "muro lungo 4,50 E-W", "US 100234, 100235 e 100236", "US 100234 E 100235", "reperti 100234, 100235", "inv. 100234 N", "N 120000 mattoni", "E 100000 a.C.",
    "da 100000 a 120000 a.C.", "tra 100000 e 120000 anni fa", "1:100000 e 1:200000", "pianta 486.320 x 125.500 m", "125.500 m, 486.320 m", "N. 100234",
    "120000, 130000 mattoni", "E 120.500 m", "41.9 N", "12,48° E", "15.123456", "lat 41.9", "quota 197,4 m s.l.m.", "1012 m a.s.l.", "4183760", "512340.25",
    "37°48'06.1\" N", "direzione N 45° 30' E", "20241217 1250", "tel. 1234567890", "rapporto 1.6180 e 2", "0.6250, 0.3125, 0.1250", "lungo 1234567 mm", "tra 125000 e 130000 kg", "1.US100234 e 1.US100235",
    "lati 12.1250, 3.2505", "rapporti 1.6180 2.7183", "41.9028, 12.4964", "41.90281, 12.4963", "punti 512340, 4183760", "points 512340 4183760", "€ 120000, 130000",
    "budget 120000, 130000", "budget: 120000.50 130000.50", "budget di 512340 4183760", "120000 130000 euro", "120000,50 130000,50 €", "$ 120000 130000", "EUR 120000.50; 130000.50",
    "120000 e 130000 dollari"])
def test_the_text_of_the_excavation_stays_whole(text):
    from ppg_blender_em.recon_private import plain_name, plain_words

    assert plain_words(text) == text and plain_name(text) == text


@pytest.mark.parametrize("private", [
    "512340.25, 4183760.5", "512340 4183760", "512340,4183760", "512.340,25 4.183.760,50", "512 340 4 183 760", "E 512340 N 4183760", "512340.25 E, 4183760.5 N",
    "512340E 4183760N", "512340 mE 4183760 mN", "X=512340 Y=4183760", "x: 512340, y: 4183760", "Est 512340 Nord 4183760", "est 512340 e nord 4183760",
    "Easting: 512340, Northing: 4183760", "4183760 512340", "1786298.25; 4641234.5", "512340.25 m, 4183760.5 m", "512340 4183760, 512342 4183763",
    "E 512340", "512340 E", "N 4183760.5", "4183760 m N", "Y=4183760", "easting 512340", "northing: 4183760.5", "Nord 4.183.760", "Est 512340,25",
    "41.90281, 12.49637", "41,90281 12,49637", "41.9028° 12.4964°", "41.9028 N, 12.4964 E", "N 41.9028 E 12.4964", "lat 41.9028, lon 12.4964", "41.90281° N, 12.49637° E", "N 41.90281 E 12.49637", "lat 41.90281 lon 12.49637", "latitudine: 41.90281, longitudine: 12.49637",
    "-33.85678 151.21529", "37°48'06.1\" N 15°08'24\" E", "37° 48' 06\" N, 15° 08' 24\" E", "37°48'06.1''N, 15°08'24''E", "N 41°54'10\" E 12°29'00\"", "512340.25;4183760.5"])
def test_a_position_does_not_travel(private):
    from ppg_blender_em.recon_private import plain_name, plain_words

    for text in (f"Muro a {private}, alto 3 m", f"Muro a ({private}) alto 3 m"):
        said = plain_words(text)
        assert not {c for c in said if c.isdigit()} - {"3"} and ("coordinate omesse" in said or "coordinates left out" in said) and said.endswith("alto 3 m"), said
        named = plain_name(text)
        assert not {c for c in named if c.isdigit()} - {"3"} and "[" not in named and named.startswith("Muro a") and named.endswith("alto 3 m"), named


def test_names_have_no_placeholders(em, folders):
    """A chunk, the site or a person called like a unit: its name stays. The method and the request keep the chunks and the site, not the people."""
    from types import SimpleNamespace

    drawings = {"units": [{"sito": "Prova", "comune": "Luogo Nascosto", "schedatore": "Mario Rossi"}]}
    doc = SimpleNamespace(meta={"sito": "Prova"}, path=None, files_dir=None, chunks=[SimpleNamespace(label="Muro", meta={"drawings": drawings}, cameras=[])])
    p = proposed(em, folders, name="Muro nord", objects=["Muro nord", "Muro di Mario Rossi"], request="Alza il Muro di Prova, dice Mario Rossi",
                 method="Come il Muro a est di Prova, visto da Mario Rossi a Luogo Nascosto; scrivi a mario@esempio.it")
    node = accept(p, emjson.load(em), folders, document=doc)
    matrix = emjson.load(em)
    data = matrix.documents[node]["data"]
    assert matrix.unit(node).data["d_interpretativa"] == "Muro nord" and matrix.unit(node).description.startswith("Muro nord: ")
    assert data["parameters"]["objects"] == ["Muro nord", "Muro di Mario Rossi"]
    assert data["request"].startswith("Alza il Muro di Prova, dice ") and "Rossi" not in data["request"]
    method = data["parameters"]["method"]
    assert method.startswith("Come il Muro a est di Prova") and not any(x in method for x in ("Rossi", "Nascosto", "mario@"))


def test_a_project_called_after_the_site_is_still_hidden(em, folders, tmp_path):
    """Only the very name of the site, or of a chunk, stays: not a longer one."""
    from types import SimpleNamespace

    from ppg_blender_em.recon_private import plain_words

    doc = SimpleNamespace(meta={"sito": "Prova"}, path=Path("/lavori/Committente Bianchi/Prova 2024 riservato.ppg"), files_dir=None, chunks=[])
    said = plain_words("Come a Prova, nel progetto Prova 2024 riservato di Committente Bianchi", doc, sites=("Prova",))
    assert said.startswith("Come a Prova, nel progetto ") and "2024" not in said and "Bianchi" not in said
    doc.path = Path("/lavori/Committente Bianchi/Prova.ppg")
    said = plain_words("Come a Prova di Committente Bianchi", doc, sites=("Prova",))
    assert said.startswith("Come a Prova di ") and "Bianchi" not in said


def test_a_name_loses_folders_addresses_and_positions_only(em, folders):
    p = proposed(em, folders, name="Muro /Users/qualcuno/torre a 512340.25 4183760.5 (mario@esempio.it)")
    node = accept(p, emjson.load(em), folders)
    name = emjson.load(em).unit(node).data["d_interpretativa"]
    assert name == "Muro torre a"


def test_a_written_form_is_in_the_ledger(em, folders, monkeypatch):
    p = proposed(em, folders)
    accept(p, emjson.load(em), folders)
    assert Ledger(folders).get(p.id).form == {}
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1")
    form = Ledger(folders).get(p.id).form
    assert (form["site"], form["name"]) == ("Prova", "1.USVs1") and len(form["date"]) >= 10
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1")
    assert Ledger(folders).get(p.id).form == form  # the date is of the first time
    one, two = {"id": "aa", "name": "scavo.sqlite"}, {"id": "bb", "name": "altro.sqlite"}
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1", database=one)  # which one it was is known now
    there = Ledger(folders).get(p.id).form
    assert there == {**form, "database": "scavo.sqlite", "database_id": "aa"}
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1", database={**one, "folder": "2025/db"})
    assert Ledger(folders).get(p.id).form == {**there, "database_folder": "2025/db"}
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1", database=two)
    assert Ledger(folders).get(p.id).form["database_id"] == "bb" and Ledger(folders).get(p.id).form["date"] >= form["date"]
    monkeypatch.setattr(recon, "_stamp", lambda: "2030-01-02T03:04:05+00:00")
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1", database=two)
    assert Ledger(folders).get(p.id).form["date"] != "2030-01-02T03:04:05+00:00"
    recon.form_written(p.id, folders, site="Prova", name="1.USVs1", database=two, again=True)  # it had been deleted there
    assert Ledger(folders).get(p.id).form["date"] == "2030-01-02T03:04:05+00:00"


def test_what_is_asked_next_is_recorded_with_what_it_changes(em, folders):
    proposed(em, folders, objects=["Muro"])
    second = proposed(em, folders, request="più alto", objects=["Muro"])
    assert second.request == "Alza il muro nord fino a 3 m\npiù alto"
    again = proposed(em, folders, request="più alto", objects=["Muro"])  # the same request, proposed twice
    assert again.request == second.request
    assert proposed(em, folders, request="e più largo", objects=["Muro"]).request.count("\n") == 2


# -- the overlay and the em.json ---------------------------------------------------------------------

def test_overlay_survives_a_rewritten_emjson_and_is_not_listed_twice_once_in_pyarchinit(em, folders):
    first = accepted(em, folders)
    second = accepted(em, folders, epoch={"id": "e2", "name": "Fase II"})
    site(folders.base)
    assert emjson.load(em).unit(first).data["recon"] is True
    for nid in (first, "altro-id"):  # with its node_uuid, then known by its name only
        site(folders.base, extra=[{"id": nid, "node_type": "USVs", "name": "1.USVs1", "data": {"us": "1", "area": "1", "unita_tipo": "USVs"}}])
        matrix = emjson.load(em)
        assert [u.id for u in matrix.units if u.name == "1.USVs1"] == [nid]
        assert "recon" not in matrix.unit(nid).data
        assert ("is_after", second, nid) in {(e.edge_type, e.source, e.target) for e in matrix.edges}
    assert any(n["id"] == first for n in overlay(em)["nodes"])  # nothing is deleted


def test_a_dangling_edge_is_skipped_with_a_warning(em, folders, caplog):
    node = accepted(em, folders)
    before = overlay_path(em).read_bytes()
    site(folders.base, drop=("n12",), epochs=("e2",))
    with caplog.at_level(logging.WARNING):
        matrix = emjson.load(em)
    assert matrix.unit(node).epoch is None and [e for e in matrix.edges if node in (e.source, e.target)] == []
    assert "has_same_time" in caplog.text and "has_first_epoch" in caplog.text and "has_documentation" not in caplog.text
    assert overlay_path(em).read_bytes() == before


def test_a_graph_with_another_id(em, folders):
    node = accepted(em, folders)
    site(folders.base, graph="Prova_2")
    u = emjson.load(em).unit(node)
    assert u.graph_id == "Prova_2" and u.epoch.id == "e1"
    assert proposed(em, folders, name="Altro").unit == "1.USVs2"


@pytest.mark.parametrize("damage", [
    b'{"graphs": {"Prova": {"nodes": [{"id": "x", "node_type": ["USVs"]}]}}}', b'{"graphs": {"Prova": {"nodes": [{"id": ["x"], "node_type": "USVs"}]}}}',
    b'{"graphs": {"Prova": {"nodes": [{"id": "x", "node_type": "USVs", "data": {"completes": [{}]}}]}}}',
    b'{"graphs": {"Prova": {"nodes": [{"id": "x", "node_type": "USVs", "data": {"completes": [{"id": "n12", "name": 3}]}}]}}}',
    b'{"graphs": {"Prova": {"nodes": [{"id": "x", "node_type": "USVs", "data": {"rests_on": ["n12"]}}]}}}',
    b'{"graphs": {"Prova": {"nodes": [{"id": "x", "node_type": "USVs", "data": [1]}]}}}',
    b'{"graphs": {"Prova": {"edges": [{"source": ["x"], "target": "n12", "edge_type": "is_after"}]}}}',b'{"header": {"format": "em.json"', b"\xff\xfe\x00", b"[]", b'{"graphs": {"Prova": {"nodes": 3}}}',
                                    b'{"header": {"format": "altro"}, "graphs": {}}'])
def test_a_damaged_overlay_is_kept_aside(em, folders, caplog, damage):
    accepted(em, folders)
    overlay_path(em).write_bytes(damage)
    with caplog.at_level(logging.WARNING):
        matrix = emjson.load(em)
    assert len(matrix.units) == 3 and "Prova.recon.em.json" in caplog.text
    [aside] = em.parent.glob("Prova.recon.em.json.damaged-*")
    assert aside.read_bytes() == damage
    node = accepted(em, folders, name="Altro")  # and the work goes on, with a number of its own
    assert emjson.load(em).unit(node).name == "1.USVs2"


def test_a_damaged_ledger_is_kept_aside(em, folders):
    accepted(em, folders)
    (folders.base / "recon.json").write_text("{", encoding="utf-8")
    assert Ledger(folders).all() == [] and len(list(folders.base.glob("recon.json.damaged-*"))) == 1
    assert proposed(em, folders).unit == "1.USVs2"  # the overlay still knows the first


def test_fields_of_others_are_kept(em, folders):
    accepted(em, folders)
    doc = json.loads(overlay_path(em).read_text(encoding="utf-8"))
    doc["nota"], doc["graphs"]["Prova"]["code"], doc["graphs"]["Prova"]["nodes"][0]["altro"] = "x", "PRV", [1]
    overlay_path(em).write_text(json.dumps(doc), encoding="utf-8")
    ledger = json.loads((folders.base / "recon.json").read_text(encoding="utf-8"))
    ledger["nota"], ledger["proposals"][0]["altro"] = "y", 1
    (folders.base / "recon.json").write_text(json.dumps(ledger), encoding="utf-8")
    withdraw(accepted(em, folders, name="Altro"), folders)
    assert json.loads(overlay_path(em).read_text(encoding="utf-8")) == doc
    ledger2 = json.loads((folders.base / "recon.json").read_text(encoding="utf-8"))
    assert ledger2["nota"] == "y" and ledger2["proposals"][0] == ledger["proposals"][0]


def test_withdraw_removes_only_its_own(em, folders):
    first = accepted(em, folders)
    before = overlay(em)
    second = accepted(em, folders, epoch={"id": "e2", "name": "Fase II"})
    withdraw(second, folders)
    assert overlay(em) == before
    kept = next(p for p in Ledger(folders).all() if p.node_id == second)
    assert kept.state == "discarded" and emjson.load(em).unit(second) is None and emjson.load(em).unit(first)
    assert proposed(em, folders).unit == "1.USVs3"
    with pytest.raises(ReconError):
        withdraw("mai visto", folders)


def test_a_write_that_fails_leaves_the_overlay(em, folders, monkeypatch):
    accepted(em, folders)
    before, p = overlay_path(em).read_bytes(), proposed(em, folders, name="Altro")
    monkeypatch.setattr(recon.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(ReconError):
        accept(p, emjson.load(em), folders)
    assert overlay_path(em).read_bytes() == before and not list(folders.base.rglob("*.tmp"))


def test_the_name_of_the_overlay(tmp_path):
    for name in ("Prova.em.json", "Prova.ppg.em.json", "Prova.json", "Prova.emj", "Prova.recon.em.json"):
        assert overlay_path(tmp_path / name) == tmp_path / "Prova.recon.em.json"


# -- the ledger --------------------------------------------------------------------------------------

def test_the_ledger_refuses_the_environment(em, folders):
    for more in ({"collections": [CONTEXT]}, {"completes": []}, {"type": "US"}, {"objects": []}):
        with pytest.raises(ReconError):
            recon.propose(given(**more), emjson.load(em), folders)
    with pytest.raises(ReconError, match="Contesto"):
        Ledger(folders).add(Proposal("x", "Palma", "USVs", None, [{"id": "n12", "name": "1.US12"}], collections=[CONTEXT], objects=["Palma"]))
    assert Ledger(folders).all() == []


def test_an_old_copy_does_not_reopen_a_proposal(em, folders):
    p = proposed(em, folders)
    old = Ledger(folders).get(p.id)
    accept(p, emjson.load(em), folders)
    for state in ("proposed", "discarded"):  # an accepted one is withdrawn, not discarded
        old.state = state
        with pytest.raises(ReconError):
            Ledger(folders).save(old)


def test_the_overlay_reads_in_s3dgraphy(em, folders):
    pytest.importorskip("s3dgraphy")
    from s3dgraphy.importer.emjson_importer import parse_emjson

    node = accepted(em, folders, later=True)
    whole, mine = json.loads(em.read_text(encoding="utf-8")), overlay(em)
    for key in ("nodes", "edges"):
        whole["graphs"]["Prova"][key] += mine[key]
    graph, warnings = parse_emjson(whole)
    assert not [w for w in warnings if "skipped" in w or "kept as written" in w or "unknown" in w or "degraded" in w], warnings
    document = next(n for n in graph.nodes if type(n).__name__ == "DocumentNode")
    assert document.data["request"] and document.data["acquired"]
    assert {e.edge_type for e in graph.edges if e.edge_source == node} >= {"is_after", "has_first_epoch", "has_documentation"}


def test_the_plugin_reads_the_matrix_again_after_an_accept(em, folders):
    from types import SimpleNamespace

    from ppg_blender_em import BlenderEmPlugin

    plugin, chunk = BlenderEmPlugin(), SimpleNamespace(meta={}, document=None, product_path=lambda name: None)
    chunk.meta["blender_em"] = {"emjson": str(em)}
    before, signature = plugin.matrix(chunk), plugin._signature(chunk)
    assert plugin.matrix(chunk) is before
    node = accepted(em, folders)  # the em.json does not change
    assert plugin.matrix(chunk).unit(node).name == "1.USVs1" and plugin._signature(chunk) != signature
    withdraw(node, folders)
    assert plugin.matrix(chunk).unit(node) is None


# -- the epochs and the order of time ----------------------------------------------------------------

def test_a_unit_later_than_the_hypothesis_is_not_of_its_time(em, folders):
    answer = recon.propose(given(completes=[US13, US12]), emjson.load(em), folders)
    assert len(answer["warnings"]) == 1 and "1.US13" in answer["warnings"][0] and "Fase II" in answer["warnings"][0]
    first = accept(Ledger(folders).get(answer["id"]), emjson.load(em), folders)
    assert links(em, first) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}
    assert Ledger(folders).get(answer["id"]).warnings == answer["warnings"]
    second = accepted(em, folders, completes=[US13], epoch=SECOND)
    assert links(em, second) == {("has_same_time", "n13"), ("is_after", first), ("has_first_epoch", "e2")}
    assert proposed(em, folders).warnings == []


def test_a_later_addition_cannot_come_before_its_unit(em, folders):
    with pytest.raises(ReconError, match="1.US13"):
        recon.propose(given(completes=[US13], later=True), emjson.load(em), folders)
    p = proposed(em, folders, completes=[US13], later=True, epoch=None)
    with pytest.raises(ReconError, match="1.US13"):
        choose(p, emjson.load(em), folders, epoch="Fase I")
    assert Ledger(folders).get(p.id).epoch is None
    p = choose(p, emjson.load(em), folders, epoch="Fase I", later=False)
    assert p.later is False and len(p.warnings) == 1


def test_no_write_closes_a_cycle(em, folders):
    """The matrix has 1.US12 over the hypothesis of the third phase, by now in PyArchInit."""
    third = accepted(em, folders, epoch=THIRD)
    p = proposed(em, folders, epoch=SECOND)
    doc = json.loads(em.read_text(encoding="utf-8"))
    g = doc["graphs"]["Prova"]
    g["nodes"].append({"id": third, "node_type": "USVs", "name": "1.USVs1", "data": {"us": "1", "area": "1", "unita_tipo": "USVs"}})
    g["edges"] += [{"id": "a", "edge_type": "has_first_epoch", "source": third, "target": "e3"},
                   {"id": "b", "edge_type": "overlies", "source": "n12", "target": third}]
    em.write_text(json.dumps(doc), encoding="utf-8")
    second = accept(p, emjson.load(em), folders)
    assert links(em, second) == {("is_after", "n12"), ("has_first_epoch", "e2")} and ("is_after", third, second) not in edges(em)
    assert len(p.warnings) == 1 and "1.USVs1" in p.warnings[0] and "1.US12" in p.warnings[0]
    assert proposed(em, folders, epoch=SECOND).warnings == p.warnings  # and the assistant is told at once


def add(em, *more, without_epoch=(), **nodes):
    """More edges ``(type, source, target)`` in the em.json, more units ``id="name"``, and units without their epoch."""
    doc = json.loads(em.read_text(encoding="utf-8"))
    [g] = doc["graphs"].values()
    g["nodes"] += [{"id": nid, "node_type": "US", "name": name, "data": {"us": name.split("US")[1], "area": name[0], "unita_tipo": "US",
                                                                     "sito": "Prova"}} for nid, name in nodes.items()]
    g["edges"] = [e for e in g["edges"] if e["source"] not in without_epoch or e["edge_type"] != "has_first_epoch"]
    g["edges"] += [{"id": f"{k}{s}{t}", "edge_type": k, "source": s, "target": t} for k, s, t in more]
    em.write_text(json.dumps(doc), encoding="utf-8")


def in_pyarchinit(em, node, name, epoch=None):
    """The hypothesis ``node`` has its form by now."""
    doc = json.loads(em.read_text(encoding="utf-8"))
    [g] = doc["graphs"].values()
    g["nodes"].append({"id": node, "node_type": "USVs", "name": name, "data": {"us": name[-1], "area": "1", "unita_tipo": "USVs", "sito": "Prova"}})
    if epoch:
        g["edges"].append({"id": "f" + node, "edge_type": "has_first_epoch", "source": node, "target": epoch})
    em.write_text(json.dumps(doc), encoding="utf-8")


@pytest.mark.parametrize("through", [None, "has_same_time", "equals", "bonded_to"])
def test_a_unit_without_an_epoch_is_of_the_time_of_one_phase_only(em, folders, through):
    add(em, without_epoch=("n12",))
    other = US12
    if through:
        add(em, (through, "n12", "n14"), n14="1.US14")
        other = {"id": "n14", "name": "1.US14"}
    second = accepted(em, folders, epoch=SECOND)
    p = proposed(em, folders, completes=[other])  # before the second
    assert len(p.warnings) == 1 and other["name"] in p.warnings[0] and "1.USVs1" in p.warnings[0]
    first = accept(p, emjson.load(em), folders)
    assert links(em, first) == {("has_first_epoch", "e1")} and (("is_after", second, first) in edges(em)) == (not through)
    again = proposed(em, folders, name="Altro", epoch=SECOND)  # of the same phase as the second: nothing to say
    assert again.warnings == []
    assert ("has_same_time", "n12") in links(em, accept(again, emjson.load(em), folders))


def test_a_unit_without_an_epoch_with_contemporaries_all_earlier(em, folders):
    add(em, ("equals", "n14", "n12"), ("bonded_to", "n15", "n13"), without_epoch=("n15",), n14="1.US14", n15="1.US15")
    p = proposed(em, folders, epoch=SECOND, completes=[{"id": "n14", "name": "1.US14"}])
    assert p.warnings == []
    assert links(em, accept(p, emjson.load(em), folders)) == {("is_after", "n14"), ("has_first_epoch", "e2")}
    add(em, ("equals", "n15", "n14"))  # of two phases: which one is not known
    p = proposed(em, folders, epoch=THIRD, completes=[{"id": "n15", "name": "1.US15"}])
    assert p.warnings == [] and ("is_after", "n15") in links(em, accept(p, emjson.load(em), folders))  # both earlier
    p = proposed(em, folders, epoch=SECOND, completes=[{"id": "n15", "name": "1.US15"}])
    assert len(p.warnings) == 1 and "1.US15" in p.warnings[0] and "Fase I»" in p.warnings[0]


@pytest.mark.parametrize("through", [None, "has_same_time", "equals", "bonded_to", "equals reversed"])
def test_no_cycle_through_what_is_of_the_same_time(em, folders, through):
    """Hypothesis I of the time of 1.US12, that overlies hypothesis III; III would be after I."""
    third = accepted(em, folders, epoch=THIRD)
    in_pyarchinit(em, third, "1.USVs1", "e3")
    if through is None:
        add(em, ("overlies", "n12", third))
    else:
        kind, *back = through.split()
        add(em, (kind, "n14", "n12") if back else (kind, "n12", "n14"), ("overlies", "n14", third), n14="1.US14")
    p = proposed(em, folders)
    assert len(p.warnings) == 1 and "1.US12" in p.warnings[0] and "1.USVs1" in p.warnings[0]
    first = accept(p, emjson.load(em), folders)
    assert links(em, first) == {("has_first_epoch", "e1")} and ("is_after", third, first) in edges(em)


def test_no_cycle_through_another_hypothesis(em, folders):
    third = accepted(em, folders, epoch=THIRD)
    add(em, ("has_first_epoch", "n14", "e1"), n14="1.US14")
    first = accepted(em, folders, rests_on=[{"id": "n14", "name": "1.US14"}])  # of the time of 1.US14 too
    in_pyarchinit(em, third, "1.USVs1", "e3")
    add(em, ("overlies", "n14", third))
    p = proposed(em, folders, completes=[US12, {"id": first, "name": "1.USVs2"}])
    assert len(p.warnings) == 2 and "1.USVs2" in p.warnings[1]  # 1.US12 too, which is of the time of the first
    p = proposed(em, folders, epoch=SECOND)  # after the first, which is of the time of what is over the third
    assert len(p.warnings) == 1 and "1.USVs1" in p.warnings[0]
    second = accept(p, emjson.load(em), folders)
    assert links(em, second) == {("is_after", "n12"), ("is_after", first), ("has_first_epoch", "e2")} and ("is_after", third, second) not in edges(em)


@pytest.mark.parametrize("kind", ["overlies", "bonded_to"])
@pytest.mark.parametrize("dated", [True, False])
def test_no_cycle_back_to_what_it_is_contemporary_with(em, folders, kind, dated):
    """After 1.US12, that overlies 1.US13, or is bonded to it: 1.US13 would be of its own time."""
    add(em, (kind, "n12", "n13"), without_epoch=() if dated else ("n13",))
    p = proposed(em, folders, epoch=SECOND, completes=[US13], rests_on=[US12])
    if kind == "bonded_to" and not dated:  # of the first phase, as 1.US12
        assert p.warnings == [] and links(em, accept(p, emjson.load(em), folders)) == {("is_after", "n12"), ("is_after", "n13"), ("has_first_epoch", "e2")}
        return
    assert len(p.warnings) == 1 and "1.US13" in p.warnings[0] and "1.US12" in p.warnings[0]
    assert links(em, accept(p, emjson.load(em), folders)) == {("is_after", "n12"), ("has_first_epoch", "e2")}


def test_a_matrix_with_a_cycle_of_its_own(em, folders):
    """The databases of PyArchInit have them: they say nothing against the hypothesis."""
    add(em, ("overlies", "n12", "n14"), ("overlies", "n14", "n12"), ("overlies", "n12", "n13"), ("overlies", "n13", "n12"),
        ("has_first_epoch", "n14", "e1"), n14="1.US14")
    p = proposed(em, folders)
    assert p.warnings == []
    assert links(em, accept(p, emjson.load(em), folders)) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}
    p = proposed(em, folders, completes=[US12, {"id": "n14", "name": "1.US14"}])
    assert len(p.warnings) == 1 and "1.US14" in p.warnings[0] and "1.US12" in p.warnings[0]
    assert links(em, accept(p, emjson.load(em), folders)) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}
    p = proposed(em, folders, name="Altro", epoch=SECOND, completes=[US13], rests_on=[US12])
    assert len(p.warnings) == 1 and "1.US13" in p.warnings[0]
    assert links(em, accept(p, emjson.load(em), folders)) == {("is_after", "n12"), ("has_first_epoch", "e2")}


def _steps_back(es, start, without):
    """The units reached from ``start`` by the edges ``es``, and whether with a step back in time; never through ``without``."""
    seen, todo = set(), [(start, False)]
    while todo:
        x, back = todo.pop()
        if x == without or (x, back) in seen:
            continue
        seen.add((x, back))
        for kind, a, b in es:
            if kind in LATER:
                todo += [(b, True)] * (a == x)
            elif kind in SAME_TIME or kind == "has_same_time":
                todo += [(b, back)] * (a == x) + [(a, back)] * (b == x)
    return seen


def test_any_matrix(tmp_path):
    """Matrices at random, with cycles of their own and without: no hypothesis closes another, what is left out is said, and
    only a later addition earlier than its unit is refused."""
    phases, count = {"e1": "Fase I", "e2": "Fase II", "e3": "Fase III"}, Counter()
    for seed in range(250):
        r = random.Random(seed)
        of = sorted(r.choice((1, 2, 3)) for _ in range(6))
        em = write(tmp_path / str(seed), "Prova.em.json", {"Prova": [("1", str(i), k) for i, k in enumerate(of)]})
        own = [("overlies", f"n{i}", f"n{j}") for i in range(6) for j in range(i) if r.random() < .25]
        own += [(r.choice(("equals", "bonded_to")), f"n{i}", f"n{j}") for i in range(6) for j in range(i) if of[i] == of[j] and r.random() < .1]
        if seed % 2:
            own += [("cuts", f"n{j}", f"n{i}") for i in range(6) for j in range(i) if r.random() < .1]
        add(em, *own, without_epoch=[f"n{i}" for i in range(6) if r.random() < .4])
        cyclic = any((a, True) in _steps_back(own, a, None) for _, a, _ in own)
        count["cyclic"] += cyclic
        folders = scene.project_folders(emjson=em)
        for _ in range(4):
            matrix = emjson.load(em)
            units, k, later = r.sample(matrix.units, r.choice((1, 1, 2, 3))), r.choice([*phases]), r.random() < .2
            refs, cut = [{"id": u.id, "name": u.name} for u in units], r.randint(0, len(units))
            ask = {"epoch": {"id": k, "name": phases[k]}, "completes": refs[:cut], "rests_on": refs[cut:], "later": later}
            if later and any(u.epoch is not None and u.epoch.id > k for u in units):
                with pytest.raises(ReconError, match="posteriore"):
                    proposed(em, folders, **ask)
                count["refused"] += 1
                continue
            p = proposed(em, folders, **ask)
            node = accept(p, emjson.load(em), folders)
            es = [e for e in edges(em)]
            if not cyclic:
                assert not any((a, True) in _steps_back(es, a, None) for _, a, _ in es), seed
            ties = [(kind, a, b) for kind, a, b in es if node in (a, b)]
            for one in ties:  # out by one relation and in by another
                if one[2] == node and one[0] != "has_same_time":
                    continue
                reached = _steps_back(es, one[2] if one[1] == node else one[1], node)
                for other in ties:
                    if other != one and (other[0] == "has_same_time" or other[2] == node):
                        x = other[2] if other[1] == node else other[1]
                        went = one[0] == "is_after" or other[0] == "is_after"
                        assert (x, True) not in reached and not (went and (x, False) in reached), (seed, one, other)
            tied = {x for _, a, b in ties for x in (a, b)}
            assert all(u.id in tied or any(u.name in w for w in p.warnings) for u in units), (seed, p.warnings)
            assert ties or all("epoca" in w for w in p.warnings), (seed, p.warnings)  # the dates leave none, never a cycle
            count["accepted"] += 1
            count["left out"] += bool(p.warnings)
    assert count["cyclic"] > 50 and count["refused"] > 10 and count["accepted"] > 800 and count["left out"] > 100, count


def test_units_one_over_the_other_are_completed_together(em, folders):
    """Common: a wall and its footing in one phase. Of the time of the upper one; the lower one is before that."""
    add(em, ("overlies", "n12", "n14"), ("has_first_epoch", "n14", "e1"), n14="1.US14")
    p = proposed(em, folders, completes=[US12, {"id": "n14", "name": "1.US14"}])
    assert len(p.warnings) == 1 and "1.US14" in p.warnings[0]
    node = accept(p, emjson.load(em), folders)
    assert links(em, node) == {("has_same_time", "n12"), ("has_first_epoch", "e1")}
    assert [c["id"] for c in emjson.load(em).unit(node).data["completes"]] == ["n12", "n14"]


def test_the_order_of_the_units_around_is_no_cycle(em, folders):
    add(em, ("overlies", "n13", "n12"), ("equals", "n12", "n14"), ("overlies", "n14", "n15"), n14="1.US14", n15="1.US15")
    first, second = accepted(em, folders), accepted(em, folders, epoch=SECOND, completes=[US12, US13])
    assert links(em, second) == {("is_after", "n12"), ("is_after", first), ("has_same_time", "n13"), ("has_first_epoch", "e2")}


def test_epochs_without_dates_are_not_ordered(em, folders):
    doc = json.loads(em.read_text(encoding="utf-8"))
    for n in doc["graphs"]["Prova"]["nodes"]:
        if n["id"] == "e2":
            n["data"] = {"start_time": 0, "end_time": 0}
    em.write_text(json.dumps(doc), encoding="utf-8")
    assert links(em, accepted(em, folders, epoch=SECOND)) == {("has_same_time", "n12"), ("has_first_epoch", "e2")}


def test_a_unit_found_again_by_its_name(em, folders):
    """The em.json written again by another program, with ids of its own."""
    first, p = accepted(em, folders), proposed(em, folders, epoch=SECOND)
    em.write_text(em.read_text(encoding="utf-8").replace('"n12"', '"uuid-12"'), encoding="utf-8")
    second = accept(p, emjson.load(em), folders)
    third = accepted(em, folders, epoch=THIRD, completes=[{"id": "uuid-12", "name": "1.US12"}])
    assert {("is_after", "uuid-12"), ("is_after", first)} <= links(em, second) and ("is_after", second) in links(em, third)
    assert ("has_same_time", first, "uuid-12") in edges(em)
    node = next(n for n in overlay(em)["nodes"] if n["id"] == first)
    assert node["data"]["completes"] == [US12]


def test_what_it_rests_on_found_again_by_its_name(em, folders):
    node = accepted(em, folders, completes=[], rests_on=[US12])
    em.write_text(em.read_text(encoding="utf-8").replace('"n12"', '"uuid-12"'), encoding="utf-8")
    assert ("has_same_time", node, "uuid-12") in edges(em)
    data = next(n for n in overlay(em)["nodes"] if n["id"] == node)["data"]
    assert (data["completes"], data["rests_on"]) == ([], [US12])


def test_phases_through_a_hypothesis(em, folders):
    first = accepted(em, folders)
    second = accepted(em, folders, epoch=SECOND, completes=[{"id": first, "name": "1.USVs1"}])
    third = accepted(em, folders, epoch=THIRD)
    assert links(em, second) == {("is_after", first), ("has_first_epoch", "e2")}
    assert links(em, third) == {("is_after", "n12"), ("is_after", second), ("has_first_epoch", "e3")}


# -- the graphs and the names of the file -------------------------------------------------------------

def test_a_site_split_by_saggio_and_joined_again(em, folders, caplog):
    one = accepted(em, folders)
    two = accepted(em, folders, completes=[US5])
    on_it = accepted(em, folders, completes=[{"id": two, "name": "2.USVs1"}])  # known by a hypothesis only
    wanted = {("has_same_time", one, "n12"), ("has_same_time", two, "n5"), ("has_same_time", on_it, two)}
    assert edges(em) >= wanted
    write(folders.base, em.name, {"Prova|A": [("1", "12", 1), ("1", "13", 2)], "Prova|B": [("2", "5", 1)]})
    matrix = emjson.load(em)
    assert {i: matrix.unit(i).graph_id for i in (one, two, on_it)} == {one: "Prova|A", two: "Prova|B", on_it: "Prova|B"}
    assert all(matrix.unit(i).epoch.id == "e1" for i in (one, two, on_it)) and edges(em) >= wanted and "left out" not in caplog.text
    # proposed on the split site, then joined
    three = accepted(em, folders, completes=[US5], epoch=SECOND)
    site(folders.base)
    assert edges(em) >= wanted | {("is_after", three, two), ("is_after", three, "n5")} and emjson.load(em).unit(three).graph_id == "Prova"


def test_numbers_are_of_the_area_whatever_the_graph(tmp_path):
    em = write(tmp_path, "Prova.em.json", {"Prova|A": [("1", "12", 1)], "Prova|B": [("1", "13", 2)]})
    folders = scene.project_folders(emjson=em)
    assert proposed(em, folders).unit == "1.USVs1"  # in A, only proposed
    assert proposed(em, folders, completes=[US13]).unit == "1.USVs2"
    node = accepted(em, folders, completes=[US13], epoch=SECOND)
    assert emjson.load(em).unit(node).name == "1.USVs3"
    (folders.base / "recon.json").unlink()
    assert proposed(em, folders).unit == "1.USVs1"
    assert next_name(emjson.load(em), "USVs", "1", "Prova|A", {"1.USVs1", "1.USVs2"}) == "1.USVs4"


def test_ambiguous_places_have_their_graph(tmp_path):
    em = write(tmp_path, "Prova.em.json", {"Prova|A": [("1", "12", 1)], "Prova|B": [("1", "13", 1), ("2", "5", 1)]})
    folders = scene.project_folders(emjson=em)
    answer = recon.propose(given(completes=[US12, US13, US5]), emjson.load(em), folders)
    assert answer["places"] == [("1", "Prova|A"), ("1", "Prova|B"), ("2", "Prova|B")]
    p = choose(Ledger(folders).get(answer["id"]), emjson.load(em), folders, area="1", graph_id="Prova|B")
    assert (p.area, p.graph_id, p.unit) == ("1", "Prova|B", "1.USVs1") and any("1.US12" in w for w in p.warnings)
    node = accept(p, emjson.load(em), folders)
    assert emjson.load(em).unit(node).graph_id == "Prova|B"
    later = proposed(em, folders, epoch=SECOND)  # on 1.US12, in the other graph: no edge can join the two phases
    assert any("1.USVs1" in w for w in later.warnings)
    assert ("is_after", accept(later, emjson.load(em), folders), "n12") in edges(em)
    assert not any(node in (e.source, e.target) for e in emjson.load(em).edges if e.edge_type == "is_after")


@pytest.mark.parametrize("name", ["Scavo archeologico", "Villa / dei Volusii", "Città", "Cava n. 3"])
def test_one_overlay_for_the_two_em_json_of_a_site(tmp_path, name):
    import re

    from ppg_blender_em.build import default_name

    theirs = re.sub(r"[^\w\-.]+", "_", name).strip("_.") + ".em.json"  # site_filename of PyArchInit
    assert overlay_path(tmp_path / theirs) == overlay_path(tmp_path / default_name(name))
    one = write(tmp_path, default_name(name), {name: [("1", "12", 1)]}, sito=name)
    other = write(tmp_path, theirs, {name: [("1", "12", 1)]}, sito=name)
    node = accepted(one, scene.project_folders(emjson=one))
    assert emjson.load(other).unit(node).name == "1.USVs1"


def test_an_em_json_that_is_a_link(em, folders, tmp_path):
    link = tmp_path / "altrove" / "collegato.em.json"
    link.parent.mkdir()
    link.symlink_to(em)
    assert overlay_path(link) == overlay_path(em)
    node = accepted(em, folders)
    assert emjson.load(link).unit(node) is not None and emjson.stamp(link) == emjson.stamp(em)


def test_the_epochs_with_other_ids(em, folders, caplog):
    """From the em.json built here to the one of PyArchInit."""
    first = accepted(em, folders)
    write(folders.base, em.name, {"Prova": [("1", "12", 1), ("1", "13", 2), ("2", "5", 1)]}, epochs="epoch::Prova::{0}")
    assert emjson.load(em).unit(first).epoch.id == "epoch::Prova::e1" and "left out" not in caplog.text
    second = accepted(em, folders, epoch=SECOND)  # proposed with the old id
    assert ("is_after", first) in links(em, second) and emjson.load(em).unit(second).epoch.name == "Fase II"


def test_a_name_taken_by_another_unit_is_said(em, folders, caplog):
    accepted(em, folders)
    site(folders.base, extra=[{"id": "altro", "node_type": "USVs", "name": "1.USVs1", "data": {"us": "1", "area": "1", "unita_tipo": "USVs"}}])
    emjson.load(em)
    assert "1.USVs1" in caplog.text and "altro" in caplog.text


# -- whose proposal ----------------------------------------------------------------------------------

def test_a_proposal_of_another_site_of_the_folder(em, folders):
    p = proposed(em, folders, epoch=None)
    other = write(folders.base, "Altro.em.json", {"Altro": [("1", "12", 1)]}, sito="Altro")
    doc = json.loads(other.read_text(encoding="utf-8").replace('"n12"', '"x12"'))
    for same_ids in (False, True):
        if not same_ids:
            other.write_text(json.dumps(doc), encoding="utf-8")
        else:
            write(folders.base, "Altro.em.json", {"Altro": [("1", "12", 1)]}, sito="Altro")
        matrix = emjson.load(other)
        with pytest.raises(ReconError, match="Prova"):
            choose(p, matrix, folders, epoch="Fase I")
        with pytest.raises(ReconError, match="Prova"):
            accept(p, matrix, folders)
    assert not overlay_path(other).exists() and Ledger(folders).get(p.id).site == "Prova"
    assert proposed(other, folders).unit == "1.USVs1"  # the numbers of the other site do not count
    # an export of PyArchInit does not say the site in its units: the graph does
    doc = json.loads(em.read_text(encoding="utf-8"))
    for n in doc["graphs"]["Prova"]["nodes"]:
        (n.get("data") or {}).pop("sito", None)
    em.write_text(json.dumps(doc), encoding="utf-8")
    assert accept(choose(p, emjson.load(em), folders, epoch="Fase I"), emjson.load(em), folders)


def test_accept_follows_the_ledger_and_not_an_old_copy(em, folders):
    old = proposed(em, folders)
    choose(old, emjson.load(em), folders, epoch="Fase II", node_type="VSF")
    node = accept(old, emjson.load(em), folders)
    u = emjson.load(em).unit(node)
    assert (u.node_type, u.name, u.epoch.name) == ("VSF", "1.VSF1", "Fase II")
    assert (old.node_type, old.state, old.node_id) == ("VSF", "accepted", node)


def test_an_old_copy_discards_what_the_ledger_has(em, folders):
    old = proposed(em, folders, completes=[US12, US5])
    choose(old, emjson.load(em), folders, area="2")
    old.state = "discarded"
    Ledger(folders).save(old)
    assert (Ledger(folders).get(old.id).unit, Ledger(folders).get(old.id).state) == ("2.USVs1", "discarded")


def test_a_proposal_not_in_the_ledger_is_taken_from_the_argument(em, folders):
    p = proposed(em, folders)
    (folders.base / "recon.json").unlink()
    node = accept(p, emjson.load(em), folders)
    assert Ledger(folders).get(p.id).node_id == node


def test_entries_of_the_ledger_out_of_shape_are_left_out(em, folders):
    p = proposed(em, folders)
    path = folders.base / "recon.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["proposals"] += [3, {"id": "a"}, {**doc["proposals"][0], "id": "b", "unit": ["x"]}, {**doc["proposals"][0], "id": "c", "completes": ["n12"]}]
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert [x.id for x in Ledger(folders).all()] == [p.id]
    proposed(em, folders)
    assert json.loads(path.read_text(encoding="utf-8"))["proposals"][1:5] == doc["proposals"][1:]


def bare(em, graph=None):
    """The em.json as PyArchInit exports it now: the units do not say their site."""
    doc = json.loads(em.read_text(encoding="utf-8"))
    for g in doc["graphs"].values():
        for n in g["nodes"]:
            (n.get("data") or {}).pop("sito", None)
    if graph:
        [g] = doc["graphs"].values()
        doc["graphs"], doc["active_graph_id"] = {graph: {**g, "graph_id": graph, "name": graph}}, graph
    em.write_text(json.dumps(doc), encoding="utf-8")


def test_two_sites_with_one_overlay_do_not_show_each_other(tmp_path, caplog):
    """``A B`` and ``A_B`` are written ``A_B`` in the names of the files; their units do not say the site."""
    one, other = write(tmp_path, "A B.em.json", {"A B": [("1", "12", 1)]}), write(tmp_path, "A_B.em.json", {"A_B|1": [("1", "13", 1)]})
    bare(one), bare(other)
    folders = scene.project_folders(emjson=one)
    assert overlay_path(one) == overlay_path(other)
    a, b = accepted(one, folders), accepted(other, folders, completes=[US13])
    assert emjson.load(one).unit(a) and emjson.load(one).unit(b) is None
    assert emjson.load(other).unit(b) and emjson.load(other).unit(a) is None and "another site" in caplog.text


@pytest.mark.parametrize("said", [True, False])
def test_the_units_it_names_tell_the_site(em, folders, caplog, said):
    """The site under another name: its units are the same, and so are the hypotheses, also the one on another hypothesis."""
    if not said:
        bare(em)
    node = accepted(em, folders, completes=[], rests_on=[US12])
    on_it = accepted(em, folders, completes=[{"id": node, "name": "1.USVs1"}])
    em.write_text(em.read_text(encoding="utf-8").replace('"Prova"', '"Prova nuova"'), encoding="utf-8")
    assert emjson.load(em).unit(node) and emjson.load(em).unit(on_it) and "another site" not in caplog.text


def test_the_site_said_later_is_the_same_site(em, folders):
    bare(em, "Prova|A")
    node = accepted(em, folders)
    site(folders.base)
    assert emjson.load(em).unit(node) is not None


def test_numbers_of_a_site_known_by_its_graph_only(em, folders):
    """Another program calls the graph otherwise, and the units do not say the site: the number may be of this one."""
    Ledger(folders).save(dropped := replace(proposed(em, folders), state="discarded"))
    bare(em, "Prova_2")
    p = proposed(em, folders, name="Altro")
    assert (dropped.unit, p.unit, p.site) == ("1.USVs1", "1.USVs2", "Prova_2")
    site(folders.base)
    assert proposed(em, folders, name="Terzo").unit == "1.USVs3"
    assert accept(p, emjson.load(em), folders)  # its units are there: the same site


@pytest.mark.parametrize("empty", [{"nodes": None, "edges": None}, None])
def test_an_empty_overlay(em, folders, empty):
    overlay_path(em).write_text(json.dumps({"header": {"format": "em.json"}, "graphs": {"Prova": empty, "B": {"nodes": []}}}), encoding="utf-8")
    assert len(emjson.load(em).units) == 3
    node = accepted(em, folders)
    assert emjson.load(em).unit(node) is not None and not list(em.parent.glob("*.damaged-*"))
    withdraw(node, folders)
    assert emjson.load(em).unit(node) is None


# -- withdrawing what PyArchInit has -----------------------------------------------------------------

@pytest.mark.parametrize("same", [True, False])
def test_withdraw_of_a_unit_in_pyarchinit_keeps_the_edges_of_the_others(em, folders, same):
    first = accepted(em, folders)
    second = accepted(em, folders, epoch=SECOND)
    theirs = first if same else "altro-id"
    site(folders.base, extra=[{"id": theirs, "node_type": "USVs", "name": "1.USVs1", "data": {"us": "1", "area": "1", "unita_tipo": "USVs"}}])
    remains = withdraw(first, folders)
    assert (remains.id, remains.name) == (theirs, "1.USVs1")
    assert ("is_after", second, theirs) in edges(em) and not any(n["id"] == first for n in overlay(em)["nodes"])
    assert next(p for p in Ledger(folders).all() if p.node_id == first).state == "discarded"
    assert withdraw(second, folders) is None
    assert overlay(em)["edges"] == []


@pytest.mark.parametrize("same", [True, False])
@pytest.mark.parametrize("form_first", [True, False])
def test_withdraw_keeps_what_it_is_after(em, folders, same, form_first):
    """The third phase accepted, then the second: the edge is of the third, whose form is in PyArchInit."""
    third = accepted(em, folders, epoch=THIRD)
    theirs = third if same else "altro-id"
    if form_first:
        in_pyarchinit(em, theirs, "1.USVs1", "e3")
    second = accepted(em, folders, epoch=SECOND)
    if not form_first:
        in_pyarchinit(em, theirs, "1.USVs1", "e3")
    assert ("is_after", theirs, second) in edges(em)
    assert withdraw(third, folders).id == theirs
    assert ("is_after", theirs, second) in edges(em)
    kept = {(e["edge_type"], e["source"], e["target"]) for e in overlay(em)["edges"] if theirs in (e["source"], e["target"])}
    assert kept == {("is_after", theirs, second)}  # the rest is of its form
    withdraw(second, folders)
    assert overlay(em)["edges"] == []


def test_what_remains_is_of_the_linked_em_json(em, folders):
    """A file beside it, older or newer, has nothing to say."""
    first = accepted(em, folders)
    second = accepted(em, folders, epoch=SECOND)
    plain = em.read_text(encoding="utf-8")
    beside = em.with_name("Prova.ppg.em.json")
    in_pyarchinit(em, first, "1.USVs1")
    em.rename(beside)
    em.write_text(plain, encoding="utf-8")
    os.utime(beside, (1, 1))
    assert overlay_path(beside) == overlay_path(em)
    stored = overlay_path(em).read_bytes()
    assert withdraw(first, folders) is None  # the newest, when none is said
    for linked, remains in ((em, None), (beside, first)):
        overlay_path(em).write_bytes(stored)
        u = withdraw(first, folders, emjson.load(linked))
        assert (u.id if u else None) == remains
        assert (("is_after", second, first) in edges(beside)) == (remains is not None)
    overlay_path(em).write_bytes(stored)
    matrix = emjson.load(em)
    em.write_text("{", encoding="utf-8")
    with pytest.raises(ReconError, match="non si legge"):  # it cannot say: nothing is taken away
        withdraw(first, folders, matrix)
    assert overlay_path(em).read_bytes() == stored


# -- a proposal again on the same objects ------------------------------------------------------------

def again(em, folders, old, **more) -> Proposal:
    return proposed(em, folders, **{"objects": old.objects, "name": "Più alto", **more})


def live_ones(folders) -> list[str]:
    return [p.id for p in Ledger(folders).all() if recon.live(p)]


def test_a_new_proposal_replaces_the_pending_one(em, folders, monkeypatch):
    old = proposed(em, folders)
    writes, write = [], recon._write
    monkeypatch.setattr(recon, "_write", lambda *a: writes.append(a[0].name) or write(*a))
    new = again(em, folders, old)
    assert writes == ["recon.json"] and live_ones(folders) == [new.id]  # both rows at once
    kept = Ledger(folders).get(old.id)
    assert (kept.state, kept.replaced_by, kept.objects) == ("superseded", new.id, old.objects) and new.unit == old.unit == "1.USVs1"
    for act in (lambda: accept(old, emjson.load(em), folders), lambda: choose(old, emjson.load(em), folders, epoch="Fase II"),
                lambda: Ledger(folders).save(replace(old, state="discarded"))):
        with pytest.raises(ReconError, match="Più alto"):
            act()
    assert Ledger(folders).get(old.id).state == "superseded" and not overlay_path(em).exists()
    accept(new, emjson.load(em), folders)
    with pytest.raises(ReconError, match="Più alto"):  # accepted: withdrawn first
        again(em, folders, new, name="Ancora")
    assert len(Ledger(folders).all()) == 2


def test_the_message_names_the_last_of_several(em, folders):
    first = proposed(em, folders)
    third = again(em, folders, again(em, folders, first), name="Il terzo")
    with pytest.raises(ReconError, match="Il terzo"):
        accept(first, emjson.load(em), folders)
    assert live_ones(folders) == [third.id] and third.unit == "1.USVs1"


def test_the_number_of_a_replaced_one(em, folders):
    first, second = proposed(em, folders), proposed(em, folders)
    assert second.unit == "1.USVs2"
    new = again(em, folders, second)
    assert new.unit == "1.USVs2"
    other = again(em, folders, first, type="VSF")  # another type: the first number is free again
    assert other.unit == "1.VSF1" and proposed(em, folders).unit == "1.USVs1"
    there = again(em, folders, new, completes=[{"id": "n5", "name": "2.US5"}])
    assert there.unit == "2.USVs1" and proposed(em, folders).unit == "1.USVs2"


def test_two_pending_ones_replaced_by_one(em, folders):
    a, b = proposed(em, folders, objects=["Muro", "Merlo"], name="Uno"), proposed(em, folders, objects=["Torre", "Arco"], name="Due")
    new = proposed(em, folders, objects=["Muro", "Torre"])
    assert live_ones(folders) == [new.id] and new.unit == a.unit
    [said] = new.warnings
    assert "Merlo" in said and "Arco" in said and "Muro" not in said
    assert "Merlo" in choose(new, emjson.load(em), folders, epoch="Fase II").warnings[0]  # still there after a choice
    later = again(em, folders, new, objects=["Muro", "Torre", "Arco"])
    assert "Merlo" in later.warnings[0] and "Arco" not in later.warnings[0]
    proposed(em, folders, objects=["Merlo"])
    assert Ledger(folders).get(later.id).state == "proposed" and a.unit != b.unit


def test_nothing_is_replaced_by_a_proposal_that_does_not_stand(em, folders):
    old, other = proposed(em, folders), proposed(em, folders)
    accept(other, emjson.load(em), folders)
    before = (folders.base / "recon.json").read_bytes()
    for more in ({"completes": [{"id": "x", "name": "9.US9"}]}, {"type": "US"}, {"epoch": {"id": "e9", "name": "Mai"}},
                 {"objects": [*old.objects, *other.objects]}, {"completes": [{"id": "n13", "name": "1.US13"}], "later": True}):
        with pytest.raises(ReconError):
            again(em, folders, old, **more)
        assert (folders.base / "recon.json").read_bytes() == before


def test_one_accepted_half_way_is_not_replaced(em, folders, monkeypatch):
    """The overlay was written, the ledger was not."""
    old = proposed(em, folders)
    put = Ledger._put
    monkeypatch.setattr(Ledger, "_put", lambda *a: (_ for _ in ()).throw(ReconError("disco pieno")))
    with pytest.raises(ReconError, match="pieno"):
        accept(old, emjson.load(em), folders)
    monkeypatch.setattr(Ledger, "_put", put)
    assert Ledger(folders).get(old.id).state == "proposed"
    for matrix in (emjson.load(em), replace(emjson.load(em), path=None)):
        with pytest.raises(ReconError, match="Muro nord.*ccettala di nuovo") as said:
            recon.propose(given(objects=old.objects), matrix, folders)
        assert "ritira" not in str(said.value)
    with pytest.raises(ReconError, match="ccettala di nuovo"):
        recon.discard(old, folders)
    accept(old, emjson.load(em), folders)
    assert live_ones(folders) == [old.id]


def test_the_choices_of_the_user_pass_to_the_new_one(em, folders):
    matrix = emjson.load(em)
    both = [{"id": "n12", "name": "1.US12"}, {"id": "n5", "name": "2.US5"}]
    old = proposed(em, folders, completes=both, epoch=None)
    assert old.to_choose == ["epoch", "area"]
    choose(old, matrix, folders, epoch="Fase II", area="2", graph_id="Prova", node_type="USVn", later=True)
    silent = given(objects=old.objects, completes=both)
    for k in ("epoch", "type", "later"):
        silent.pop(k, None)
    answer = recon.propose(silent, matrix, folders)
    new = Ledger(folders).get(answer["id"])
    assert (new.epoch["name"], new.area, new.node_type, new.later, new.unit, new.to_choose) == ("Fase II", "2", "USVn", True, "2.USVn1", [])
    assert answer["kept"] == {"type": "USVn", "epoch": "Fase II", "later": True, "area": "2"}
    # and to the one after; what is said wins
    third = Ledger(folders).get(recon.propose({**silent, "type": "USVs", "later": False}, matrix, folders)["id"])
    assert (third.epoch["name"], third.area, third.node_type, third.later) == ("Fase II", "2", "USVs", False)
    # an area that is not of the new units is no choice for them
    fourth = Ledger(folders).get(recon.propose({**silent, "completes": both[:1]}, matrix, folders)["id"])
    assert fourth.area == "1" and fourth.unit.startswith("1.")
    # what was only proposed is not a choice
    fifth = again(em, folders, proposed(em, folders, type="VSF"), type=None)
    assert fifth.node_type == "USVs"


def test_what_may_go_from_blender_with_a_discarded_one(em, folders):
    old = proposed(em, folders, objects=["Muro", "Merlo"])
    new = proposed(em, folders, objects=["Muro"])
    assert recon.discard(old, folders) == [] and Ledger(folders).get(old.id).state == "superseded"
    assert recon.discard(new, folders) == ["Muro"] and Ledger(folders).get(new.id).state == "discarded"
    assert proposed(em, folders, objects=["Muro"]).unit == "1.USVs2"  # the number of a discarded one stays its own


def test_a_choice_that_no_longer_fits_is_dropped_and_said(tmp_path):
    em = site(tmp_path)
    folders = scene.project_folders(emjson=em)
    old = proposed(em, folders, epoch={"id": "e2", "name": "Fase II"})
    choose(old, emjson.load(em), folders, later=True)  # than US 12, of Fase I
    silent = {"later": None, "epoch": {"id": "e1", "name": "Fase I"}, "completes": [{"id": "n13", "name": "1.US13"}]}
    answer = recon.propose(given(objects=old.objects, **silent), emjson.load(em), folders)  # US 13 is of Fase II
    new = Ledger(folders).get(answer["id"])
    assert new.later is False and "later" not in new.chosen and "kept" not in answer
    assert any("aggiunta posteriore" in x for x in answer["warnings"])
    with pytest.raises(ReconError, match="posteriore"):  # said by the model: refused as before
        recon.propose(given(objects=old.objects, **{**silent, "later": True}), emjson.load(em), folders)
    # an epoch of another graph
    doc = json.loads(em.read_text(encoding="utf-8"))
    doc["graphs"]["Altro"] = {"graph_id": "Altro", "name": "Altro", "edges": [{"id": "h", "edge_type": "has_first_epoch", "source": "m1", "target": "x1"}],
                              "nodes": [{"id": "x1", "node_type": "EpochNode", "name": "Medioevo", "data": {"start_time": 900, "end_time": 1200}},
                                        {"id": "m1", "node_type": "US", "name": "7.US70", "data": {"us": "70", "area": "7", "unita_tipo": "US",
                                                                                                  "node_uuid": "m1", "sito": "Prova"}}]}
    em.write_text(json.dumps(doc), encoding="utf-8")
    choose(new, emjson.load(em), folders, epoch="Fase III")
    moved = given(objects=old.objects, epoch=None, completes=[{"id": "m1", "name": "7.US70"}])
    answer = recon.propose({**moved, "built_in": {"id": "x1", "name": "Medioevo"}}, emjson.load(em), folders)
    assert answer["epoch"] == "Medioevo" and "kept" not in answer and any("Fase III" in x for x in answer["warnings"])
    choose(Ledger(folders).get(answer["id"]), emjson.load(em), folders, epoch="Medioevo", area="7")
    back = recon.propose(given(objects=old.objects, epoch=None), emjson.load(em), folders)
    assert back["epoch"] is None and back["to_choose"] == ["epoch"] and len(back["warnings"]) == 2
    assert "Medioevo" in str(back["warnings"]) and "area 7" in str(back["warnings"])


def test_a_mark_that_is_not_read_leaves_the_proposal(em, folders, caplog):
    """How a solid was raised, written by another version or by hand in the file: what is not understood of it is not said, and logged; the
    proposal, with its request and its objects, is not lost for that."""
    good = {"follows": False, "degrees": 7.5, "towards": 44.0, "since": 2.0}
    even = {"made": True, "greatest_m": 0.05, "mean_m": 0.01}
    p = proposed(em, folders, axis=[good], regular=[even])
    path = Ledger(folders).path
    for axis, regular, left in (([good, {"follows": "forse"}], [even, {"made": 1}], ([good], [even])), ("upright", None, ([], [])), ([7], {"made": True}, ([], []))):
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["proposals"][0] |= {"axis": axis, "regular": regular}
        path.write_text(json.dumps(doc), encoding="utf-8")
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            found = Ledger(folders).get(p.id)
        assert found is not None and (found.axis, found.regular) == left and found.objects == p.objects and found.request == p.request
        assert "axis" in caplog.text and "regular" in caplog.text and p.id in caplog.text
    accept(found, emjson.load(em), folders)  # and it goes on
    assert Ledger(folders).get(p.id).state == "accepted"


def test_resting_on_two_units_one_after_the_other(em, folders):
    """Beams on a ring and on the inner walls that abut it: of the time of the walls, and so after the ring, as the matrix says
    already; the relation with the ring is not written twice, and the warning says so - no cycle is meant."""
    add(em, ("overlies", "n14", "n12"), ("has_first_epoch", "n14", "e1"), n14="1.US14")
    p = proposed(em, folders, completes=[], rests_on=[US12, {"id": "n14", "name": "1.US14"}], type="USVs")
    assert len(p.warnings) == 1 and "ciclo" not in p.warnings[0]
    assert "1.US12" in p.warnings[0] and "1.US14" in p.warnings[0] and "posteriore" in p.warnings[0]
    assert links(em, accept(p, emjson.load(em), folders)) == {("has_same_time", "n14"), ("has_first_epoch", "e1")}
