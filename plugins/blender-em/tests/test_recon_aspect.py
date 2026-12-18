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


def test_the_choice_of_the_user_counts_more_than_the_one_of_the_assistant(dig):
    p = dig.propose(objects=["Muro"], look="wood")
    assert p.look == "wood" and dig.propose(objects=["Muro"]).look == "wood" and dig.propose(objects=["Muro"], look="palm").look == "palm"
    recon_aspect.set_look(dig.folders, [x for x in Ledger(dig.folders).all() if recon.live(x)][0].id, "earth")
    again = dig.propose(objects=["Muro"], look="wood")
    assert again.look == "earth" and dig.propose(objects=["Muro"], look="palm").look == "earth"


def test_what_the_assistant_says_gives_way_when_there_are_no_photographs(dig):
    said = dig.propose(objects=["Muro"], look="unit:n13")
    assert recon_aspect.look_of(dig.chunk, said, dig.matrix()) == "unit:n2"
    recon_aspect.set_look(dig.folders, said.id, "unit:n13")  # the user said it: it stays, and the reason is given
    assert recon_aspect.look_of(dig.chunk, Ledger(dig.folders).get(said.id), dig.matrix()) == "unit:n13"


@pytest.mark.parametrize("said, key", [("plaster", "plaster"), ("Intonaco", "plaster"), (" terra cruda ", "earth"), ("Mud brick", "earth"), ("1.USM2", "unit:n2"),
                                       ("Come 1.USM2", "unit:n2"), ("as 1.usm2", "unit:n2"), ("unit:n2", "unit:n2"), ("gold", None), ("1.US13", None), ("", None)])
def test_a_look_is_known_by_its_name(dig, said, key):
    assert recon_aspect.key_of(said, [{"id": "n2", "name": "1.USM2"}]) == key


def test_the_look_stays_through_accepting_and_withdrawing(dig):
    p = dig.propose(objects=["Muro"])
    recon_aspect.set_look(dig.folders, p.id, "earth")
    recon.accept(Ledger(dig.folders).get(p.id), dig.matrix(), dig.folders)
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    [row] = dig.export()["looks"]["proposals"]
    assert row["look"] == "earth" and row["node_id"]
    recon_aspect.set_look(dig.folders, p.id, "wood")  # an accepted one too
    recon.withdraw(row["node_id"], dig.folders, matrix=dig.matrix())
    dig.update()
    assert scene.read_manifest(dig.folders.base)["looks"]["proposals"] == [] and Ledger(dig.folders).get(p.id).look == "wood"


def test_two_writers_of_the_manifest_do_not_undo_each_other(dig, monkeypatch):
    """The export of the live update is making a tile while the user goes back to Ipotesi."""
    import threading

    dig.propose()
    dig.export()
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    making, go, plain = threading.Event(), threading.Event(), recon_look.sample

    def slow(*a, **k):
        making.set()
        go.wait(20)
        return plain(*a, **k)

    monkeypatch.setattr(recon_look, "sample", slow)
    before = scene.read_manifest(dig.folders.base)["revision"]
    first = threading.Thread(target=dig.export)
    first.start()
    assert making.wait(20)
    recon_aspect.set_aspect(dig.folders, recon_aspect.HYPOTHESIS)
    second = threading.Thread(target=dig.update)
    second.start()
    go.set()
    first.join(60), second.join(60)
    now = scene.read_manifest(dig.folders.base)
    assert "looks" not in now and now["revision"] == before + 2  # Blender sees that it changed, whichever it read


def test_accepting_a_hypothesis_leaves_the_masonry_as_it_was(dig):
    """Its solid comes into the chunk flush with the face of the wall, whose own proxy is 8 cm behind: it is no body of another unit."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    def solid(name, low, high):
        v, f = walls.box(*low, *high)
        write_mesh_ply(dig.chunk.data_dir / name, v + walls.ORIGIN, f, double=True)

    own = dig.chunk.meta["proxies"][0]["file"]
    solid(own, (0, 0.08, 0), (4, 0.6, 2))
    p = dig.propose(completes=[{"id": "n2", "name": "1.USM2"}])
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    before = dig.export()["looks"]
    assert before["proposals"][0]["look"] == "unit:n2"
    tiles = recon_aspect._said(dig.folders)["tiles"]
    recon.accept(p, dig.matrix(), dig.folders)
    node = Ledger(dig.folders).get(p.id).node_id
    solid("proxies/1.USVs1.ply", (0, 0, 0), (4, 0.6, 3))
    dig.chunk.meta["proxies"].append({"name": "1.USVs1", "us": "1", "tipo": "USVs", "area": "1", "file": "proxies/1.USVs1.ply", "virtual": True, "node_id": node})
    after = dig.export()["looks"]
    assert after["proposals"][0]["look"] == "unit:n2" and after["materials"] == before["materials"]
    assert recon_aspect._said(dig.folders)["tiles"] == tiles  # not made again either


def test_a_tile_can_be_given_up(dig):
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    dig.propose()
    dig.export()
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)
    progress, before = Progress(lambda f, m: progress.cancel() if "di fronte" in m else None), scene.read_manifest(dig.folders.base)
    with pytest.raises(Cancelled):
        recon_aspect.update(dig.chunk, dig.folders, dig.matrix(), progress)
    assert scene.read_manifest(dig.folders.base) == before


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
    assert "model_texture.jpg" in left[p.id] and scene.read_manifest(dig.folders.base)["looks"]["proposals"] == []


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


def test_a_manifest_that_cannot_be_written_is_said_in_words(dig, monkeypatch):
    """A full disk, a folder that went read-only: what the user reads names the file and the reason, not the kind of the error; nothing half
    written is left, and a file of that name beside the manifest, of whoever it is, is not touched."""
    from ppg_blender_em.recon_guard import Refused

    dig.propose()
    dig.export()
    other = dig.folders.base / (scene.MANIFEST + ".tmp")
    other.write_text("di un altro", encoding="utf-8")
    recon_aspect.set_aspect(dig.folders, recon_aspect.REALISTIC)

    def full(tmp, path):
        raise OSError(28, "No space left on device")

    before = sorted(p.name for p in dig.folders.base.iterdir() if scene.MANIFEST in p.name)
    with monkeypatch.context() as m:
        m.setattr(recon_aspect, "_replace", full)
        with pytest.raises(Refused, match="non si è potuto scrivere") as said:
            dig.update()
    assert scene.MANIFEST in str(said.value) and "No space left" in str(said.value) and "OSError" not in str(said.value)
    assert sorted(p.name for p in dig.folders.base.iterdir() if scene.MANIFEST in p.name) == before and "looks" not in scene.read_manifest(dig.folders.base)
    assert dig.update()["written"] and scene.read_manifest(dig.folders.base)["looks"]["on"] == "realistic"
    assert other.read_text(encoding="utf-8") == "di un altro" and sorted(p.name for p in dig.folders.base.iterdir() if scene.MANIFEST in p.name) == before


def test_the_masonry_of_a_unit_it_rests_on(dig):
    """A stair or a ramp completes nothing: the masonry of what it rests on may be asked for it all the same, never taken by itself."""
    stair = dig.propose(objects=["Scala"], completes=[], rests_on=[{"id": "n2", "name": "1.USM2"}], node_type="USVn", look="unit:n2")
    assert recon_aspect.look_of(dig.chunk, stair, dig.matrix()) == "unit:n2"
    assert "unit:n2" in [r["key"] for r in recon_aspect.choices(dig.chunk, stair, dig.matrix())]
    plain = dig.propose(objects=["Rampa"], completes=[], rests_on=[{"id": "n2", "name": "1.USM2"}], node_type="USVn")
    assert recon_aspect.look_of(dig.chunk, plain, dig.matrix()) == "plaster"
    assert recon_aspect.key_of("Come 1.USM2", [{"id": "n2", "name": "1.USM2"}]) == "unit:n2"
