"""The two looks of the hypotheses, on the side of the program: what each is made of, the manifest Blender follows, and that
nothing else of the project knows of them."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import walls
from test_recon import given, site

from ppg_blender_em import emjson, recon, recon_aspect, recon_look, scene
from ppg_blender_em.recon import Ledger

TEXEL = 0.005


@pytest.fixture
def dig(tmp_path):
    """USM 2 with a textured model, US 13 without a proxy, and a hypothesis that completes both."""
    em = site(tmp_path, units=(("1", "USM", "2"), ("1", "US", "13")))
    chunk = walls.flat(tmp_path, walls.masonry(4, 2, TEXEL), 4, 2)
    chunk.meta["proxies"][0]["sito"] = "Prova"
    folders = scene.project_folders(emjson=em)

    def matrix():
        return emjson.load(em)

    def propose(**more):
        more = {"completes": [{"id": "n13", "name": "1.US13"}, {"id": "n2", "name": "1.USM2"}], "epoch": {"id": "e2", "name": "Fase II"}, **more}
        return Ledger(folders).get(recon.propose(given(**more), matrix(), folders)["id"])

    def export(**kw):
        return scene.read_manifest(folders.base) if scene.export_project(chunk, folders, matrix(), survey=False, **kw) else None

    return SimpleNamespace(chunk=chunk, folders=folders, em=em, matrix=matrix, propose=propose, export=export,
                           update=lambda: recon_aspect.update(chunk, folders, matrix()))


def test_a_project_starts_with_the_hypotheses(dig):
    dig.propose()
    assert recon_aspect.aspect(dig.folders) == recon_aspect.HYPOTHESIS
    assert "looks" not in dig.export()


def test_realistico_says_the_masonry_and_the_object(dig):
    p = dig.propose()
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    looks = dig.export()["looks"]
    [row], made = looks["proposals"], looks["materials"]["unit:n2"]
    assert looks["on"] == "realistic"
    assert (row["proposal"], row["objects"], row["look"], row["node_id"]) == (p.id, p.objects, "unit:n2", None)
    assert made["kind"] == "masonry" and made["name"] == "Come 1.USM2"
    for key in ("file", "height"):
        assert (dig.folders.base / made[key]).is_file() and not made[key].startswith("/")
    assert made["course_m"] == pytest.approx(walls.COURSE, rel=0.02) and made["width_m"] > 4


def test_the_level_of_the_courses_is_that_of_the_scene(dig):
    """Blender shows the site lowered by a whole number of metres: 100 here, a joint at 102 m."""
    dig.propose()
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    manifest = dig.export()
    made = manifest["looks"]["materials"]["unit:n2"]
    course, high = made["course_m"], 102.0 - manifest["shift"][2]
    assert manifest["shift"][2] >= 99 and abs((made["level_m"] - high + course / 2) % course - course / 2) < 0.02


def test_the_first_unit_with_good_photographs_and_else_the_palette(dig):
    wall = dig.propose()
    other = dig.propose(completes=[{"id": "n13", "name": "1.US13"}])
    flat = dig.propose(completes=[{"id": "n13", "name": "1.US13"}], measures={})
    assert [recon_aspect.look_of(dig.chunk, p, dig.matrix()) for p in (wall, other, flat)] == ["unit:n2", "plaster", "ground"]
    rows = recon_aspect.choices(dig.chunk, wall, dig.matrix())
    assert [(r["name"], r["usable"]) for r in rows[:3]] == [("Come 1.US13", False), ("Come 1.USM2", True), ("Intonaco", True)]
    assert rows[0]["note"] and [r["key"] for r in rows[2:]] == [*recon_aspect.PALETTE]


def test_the_choice_of_the_user_holds_also_for_what_takes_its_place(dig):
    p = dig.propose(objects=["Muro"])
    recon_aspect.set_look(dig.folders, p.id, "earth")
    again = dig.propose(objects=["Muro"])
    assert again.id != p.id and again.look == "earth"
    recon_aspect.set_look(dig.folders, again.id, "")
    assert recon_aspect.look_of(dig.chunk, Ledger(dig.folders).get(again.id), dig.matrix()) == "unit:n2"
    with pytest.raises(ValueError):
        recon_aspect.set_look(dig.folders, again.id, "gold")


def test_a_tile_is_made_once_for_a_model(dig, monkeypatch):
    dig.propose()
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    made = dig.export()["looks"]
    told = []
    sample = recon_look.sample
    monkeypatch.setattr(recon_look, "sample", lambda *a, **k: told.append(1) or sample(*a, **k))
    recon_aspect.set_aspect(dig.folders, recon_aspect.HYPOTHESIS)
    assert dig.update()["written"] and "looks" not in scene.read_manifest(dig.folders.base)
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    assert dig.update()["written"] and scene.read_manifest(dig.folders.base)["looks"] == made and not told
    assert not dig.update()["written"]
    (dig.folders.base / made["materials"]["unit:n2"]["file"]).unlink()
    dig.update()
    assert told and (dig.folders.base / made["materials"]["unit:n2"]["file"]).is_file()


def test_a_hypothesis_without_its_masonry_stays_and_says_why(dig):
    """The user had chosen the masonry; then the texture is gone."""
    p = dig.propose()
    recon_aspect.set_look(dig.folders, p.id, "unit:n2")
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    dig.export()
    (dig.chunk.data_dir / "model_texture.jpg").unlink()
    left = dig.update()["left"]
    assert "model_texture.jpg" in left["Muro nord"] and scene.read_manifest(dig.folders.base)["looks"]["proposals"] == []


def test_the_context_has_its_materials_in_both_looks(dig):
    dig.export()
    recon_aspect.set_context(dig.folders, {"Palma 1": "palm", "Falaj": "water", "Campo": "ground"})
    recon_aspect.set_context(dig.folders, {"Campo": None})
    dig.update()
    looks = scene.read_manifest(dig.folders.base)["looks"]
    assert looks["on"] == "hypothesis" and looks["context"] == {"Falaj": "water", "Palma 1": "palm"} and set(looks["materials"]) == {"palm", "water"}
    with pytest.raises(ValueError):
        recon_aspect.set_context(dig.folders, {"Campo": "unit:n2"})


def test_the_ledger_keeps_the_looks_when_a_proposal_is_written(dig):
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    dig.propose()
    assert recon_aspect.aspect(dig.folders) == recon_aspect.REALISTIC


def test_a_discarded_hypothesis_has_no_look(dig):
    p = dig.propose()
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    p.state = recon.DISCARDED
    Ledger(dig.folders).save(p)
    assert dig.export()["looks"]["proposals"] == []


def test_nothing_else_of_the_project_knows_of_the_look(dig):
    """The overlay of the matrix, the proxies, their files for Blender, the form and what the chunk says of them - the volumes, and
    what the IFC is made of - are byte for byte the same with one look, the other, and back."""
    p = dig.propose()
    recon.accept(p, dig.matrix(), dig.folders)
    dig.export()

    def rest() -> dict:
        own = {dig.folders.base / recon.LEDGER, dig.folders.base / scene.MANIFEST}
        files = {f for base in (dig.folders.base, dig.chunk.data_dir) for f in base.rglob("*") if f.is_file()}
        out = {str(f): f.read_bytes() for f in files if f not in own and (dig.folders.survey / "looks") not in f.parents}
        return out | {"chunk": json.dumps(dig.chunk.meta, sort_keys=True, default=str)}

    def objects() -> list:
        return scene.read_manifest(dig.folders.base)["objects"]

    before, there = rest(), objects()
    assert any(name.endswith(".recon.em.json") for name in before) and any(name.endswith(".glb") for name in before)
    for on, look in ((recon_aspect.REALISTIC, ""), (recon_aspect.REALISTIC, "earth"), (recon_aspect.HYPOTHESIS, "earth")):
        recon_aspect.set_look(dig.folders, p.id, look)
        recon_aspect.set_aspect(dig.folders, on)
        dig.export()
        assert rest() == before and objects() == there
    text = recon.overlay_path(dig.em).read_text(encoding="utf-8")
    assert "earth" not in text and "look" not in text
