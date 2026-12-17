"""Proposals, their ledger and the virtual units beside the em.json. The site is invented."""
from __future__ import annotations

import json
import logging
import os
import threading

import pytest

from ppg_blender_em import emjson, recon, scene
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


def given(**more):
    """What recon_propose hands over."""
    return {"name": "Muro nord", "type": "USVs", "part": "missing", "epoch": {"id": "e1", "name": "Fase I"},
            "completes": [{"id": "n12", "name": "1.US12"}], "rests_on": [], "method": "per simmetria", "objects": ["Muro"],
            "collections": ["Fase I", "PPG Ricostruzioni"], "measures": {"size_m": [2, 1, 3], "height_m": 3, "box_footprint_m2": 2, "volume_m3": 6}, **more}


def proposed(em, folders, request="Alza il muro nord fino a 3 m", **more) -> Proposal:
    answer = recon.propose(given(**more), emjson.load(em), folders, request=request, provider="anthropic", model="un-modello")
    return Ledger(folders).get(answer["id"])


def accepted(em, folders, **more) -> str:
    return accept(proposed(em, folders, **more), emjson.load(em), folders)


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
    with pytest.raises(AmbiguousArea, match="area"):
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
    assert "qualcuno" not in text and "Dati" not in text and "torre.jpg" in text and "muro.png" in text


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


@pytest.mark.parametrize("damage", [b'{"header": {"format": "em.json"', b"\xff\xfe\x00", b"[]", b'{"graphs": {"Prova": {"nodes": 3}}}',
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
