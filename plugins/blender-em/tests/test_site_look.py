"""The look of an accepted hypothesis, sent by Blender into the inbox, taken beside its proxy in the chunk as the web site of
the program reads it (``entry["look"]``, ``proxies/looks/``). The site, the units and the looks are invented."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import walls
from looks import look_glb, png_rgba
from test_recon import accepted, site
from test_recon_back import SHIFT, work  # noqa: F401 - the fixture

from ppg_blender_em import emjson, inbox, scene, site_look
from ppg_blender_em.recon import Ledger

CENTRE = walls.ORIGIN + (2.0, 0.3, 0.0)
HALF = np.array([1.5, 0.3, 1.0])  # a box of 3 x 0.6 x 2 m
BOUNDS = [CENTRE[0] - 1.6, CENTRE[1] - 0.4, CENTRE[0] + 1.6, CENTRE[1] + 0.4]
SECOND = {"id": "e2", "name": "Fase II"}


def _box_ply(path: Path) -> None:
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    v, f = walls.box(*(CENTRE - HALF), *(CENTRE + HALF))
    path.parent.mkdir(parents=True, exist_ok=True)
    write_mesh_ply(path, v, f, double=True)


def _virtual(chunk, node: str) -> dict:
    """The proxy of the accepted hypothesis in ``chunk``, as the inbox writes it."""
    _box_ply(chunk.data_dir / "proxies" / "USVs1.ply")
    entry = {"name": "USVs1", "us": "1", "area": "1", "tipo": "USVs", "sito": "Prova", "node_id": node, "virtual": True,
             "file": "proxies/USVs1.ply", "base": "blender"}
    chunk.meta["proxies"] = [*chunk.meta["proxies"], entry]
    return entry


@pytest.fixture
def dig(tmp_path):
    """USM 2 in a chunk; the hypothesis USVs 1 of the second phase, accepted, that completes it, with its proxy beside."""
    em = site(tmp_path, units=(("1", "USM", "2"),))
    folders = scene.project_folders(emjson=em)
    node = accepted(em, folders, name="Muro", completes=[{"id": "n2", "name": "1.USM2"}], objects=["Muro"], epoch=SECOND)
    key = next(p.id for p in Ledger(folders).all() if p.node_id == node)
    assert emjson.load(em).unit(node).epoch.name == "Fase II"  # what the bake writes as the epoch of the look
    chunk = walls.flat(tmp_path / "a", np.full((40, 80, 3), 150.0), 4, 2)
    _virtual(chunk, node)
    return SimpleNamespace(chunk=chunk, folders=folders, em=em, node=node, key=key, matrix=emjson.load(em), tmp=tmp_path)


def send_look(dig, origin=CENTRE, bounds=BOUNDS, node_id=None, epoch="Fase II", stem="Muro", png=True):
    """A look as the bake delivers it: the GLB and the PNG written as ``.part``, then moved with the description."""
    folder = inbox.inbox(dig.folders)
    folder.mkdir(parents=True, exist_ok=True)
    glb, plan = folder / f"{stem}.glb.part", folder / f"{stem}.png.part"
    glb.write_bytes(look_glb())
    plan.write_bytes(png_rgba(512, 128))
    info = {"proposal": dig.key, "node_id": node_id or dig.node, "name": "1.USVs1", "origin": [float(x) for x in origin],
            "plan_bounds": [float(x) for x in bounds], "epoch": epoch, "sent": "2026-01-01T10:00:00"}
    site_look.write_inbox(dig.folders, stem, glb, plan, info)
    if not png:
        site_look.inbox_paths(dig.folders, stem)[1].unlink()
    return site_look.inbox_paths(dig.folders, stem)


def send_proxy(dig, name="Muro"):
    """The geometry of the hypothesis sent again from Blender (no look)."""
    import trimesh

    folder = inbox.inbox(dig.folders)
    folder.mkdir(parents=True, exist_ok=True)
    v, f = walls.box(*(CENTRE - HALF), *(CENTRE + HALF))
    trimesh.Trimesh(scene.to_gltf(v - CENTRE), f, process=False).export(str(folder / f"{name}.glb"))
    (folder / f"{name}.json").write_text(json.dumps({"name": name, "proposal": dig.key, "shift": CENTRE.tolist()}), encoding="utf-8")


def _entry(chunk) -> dict:
    return next(e for e in chunk.meta["proxies"] if e.get("virtual"))


def test_a_look_is_taken_beside_its_proxy(dig):
    send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = dig.chunk.meta["proxies"][-1]
    assert report["looks"] == [entry["name"]] and not report["errors"]
    assert entry["look"] == {"version": 1, "model": "looks/USVs1.glb", "plan": "looks/USVs1.png", "plan_bounds": BOUNDS,
                             "origin": CENTRE.tolist(), "epoch": "Fase II"}
    assert (dig.chunk.data_dir / "proxies/looks/USVs1.glb").read_bytes() == look_glb()
    assert (dig.chunk.data_dir / "proxies/looks/USVs1.png").is_file()
    assert not list(inbox.inbox(dig.folders).iterdir())


def test_the_program_reads_it(dig):
    sr = pytest.importorskip("pyarchinit_photogrammetry.io.site_reconstructions")
    import trimesh

    send_look(dig)
    inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = _entry(dig.chunk)
    assert sr.look_of(dig.chunk, entry)["model"].name == "USVs1.glb"
    kept = [(entry, trimesh.load(dig.chunk.data_dir / entry["file"]))]
    notes = []
    assert len(sr.check(dig.chunk, kept, notes)) == 1 and notes == []


def test_new_geometry_without_a_look_drops_the_old_one(dig):
    send_look(dig)
    inbox.take(dig.chunk, dig.folders, dig.matrix)
    send_proxy(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = _entry(dig.chunk)
    assert report["replaced"] == ["USVs1"] and report["looks"] == []
    assert "look" not in entry and not (dig.chunk.data_dir / "proxies/looks/USVs1.glb").exists()
    assert not (dig.chunk.data_dir / "proxies/looks/USVs1.png").exists()


def test_geometry_and_look_in_one_take_keep_the_look(dig):
    send_look(dig)
    inbox.take(dig.chunk, dig.folders, dig.matrix)
    send_proxy(dig)
    send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = _entry(dig.chunk)
    assert report["replaced"] == ["USVs1"] and report["looks"] == ["USVs1"]
    assert entry["look"]["model"] == "looks/USVs1.glb" and (dig.chunk.data_dir / "proxies/looks/USVs1.glb").is_file()
    assert not list(inbox.inbox(dig.folders).iterdir())


def test_a_look_is_taken_by_the_alias_of_its_unit(dig):
    """The US form written and the em.json rebuilt: the entry has the id of the em.json, the look the one of the overlay."""
    _entry(dig.chunk)["node_id"] = "em-7"
    dig.matrix.aliases = {dig.node: "em-7"}
    send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = _entry(dig.chunk)
    assert report["looks"] == ["USVs1"] and not report["errors"]
    assert entry["look"]["model"] == "looks/USVs1.glb" and (dig.chunk.data_dir / "proxies/looks/USVs1.glb").is_file()
    assert not list(inbox.inbox(dig.folders).iterdir())


def test_a_look_is_taken_by_the_unit_found_in_the_matrix(dig):
    """The unit of the matrix found by the id the look carries (as its uuid), whose own id is on the entry."""
    unit = dig.matrix.unit(dig.node)
    _entry(dig.chunk)["node_id"] = "em-8"
    dig.matrix.units = [SimpleNamespace(id="em-8", node_uuid=dig.node, name=unit.name) if u is unit else u
                        for u in dig.matrix.units]
    send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["looks"] == ["USVs1"] and not report["errors"]
    assert _entry(dig.chunk)["look"]["model"] == "looks/USVs1.glb"


def test_a_look_without_its_files_is_not_taken(dig):
    _glb, _png, desc = send_look(dig, png=False)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = _entry(dig.chunk)
    assert report["looks"] == [] and "look" not in entry and desc.exists()
    # files still being written (``.part``) are not the look either
    folder = inbox.inbox(dig.folders)
    (folder / "Muro.look.png.part").write_bytes(png_rgba(64, 64))
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["looks"] == [] and "look" not in entry and desc.exists()
    assert site_look.pending_looks(dig.folders) == []


def test_a_look_waits_for_its_proxy(dig):
    *_, desc = send_look(dig, node_id="nessuno")
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["errors"] and report["looks"] == [] and desc.exists()
    assert "look" not in _entry(dig.chunk)


def test_a_look_of_a_dug_unit_is_refused(dig):
    entry = _entry(dig.chunk)
    del entry["virtual"]
    glb, png, desc = send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["errors"] and report["looks"] == [] and "look" not in entry
    assert not desc.exists() and not glb.exists() and not png.exists()
    assert not (dig.chunk.data_dir / "proxies/looks").exists()


def test_a_malformed_description_is_left(dig):
    *_, desc = send_look(dig, bounds=[1, 2, 1, 2])
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["errors"] and report["looks"] == [] and desc.exists() and "look" not in _entry(dig.chunk)
    desc.write_text("{", encoding="utf-8")
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["errors"] and desc.exists()


def test_the_look_goes_to_the_chunk_that_has_the_proxy(dig):
    entry = _entry(dig.chunk)
    dig.chunk.meta["proxies"] = [e for e in dig.chunk.meta["proxies"] if e is not entry]
    second = walls.flat(dig.tmp / "b", np.full((40, 80, 3), 150.0), 4, 2)
    second_entry = _virtual(second, dig.node)
    send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix, chunks=[second])
    assert report["looks"] == ["USVs1"] and "look" in second_entry
    assert (second.data_dir / "proxies/looks/USVs1.glb").is_file() and not (dig.chunk.data_dir / "proxies/looks").exists()


def test_pending_proxies_ignore_look_files(dig):
    send_look(dig)
    assert inbox.pending(dig.folders) == [] and len(site_look.pending_looks(dig.folders)) == 1
    assert site_look.is_look_file(Path("Muro.look.glb")) and not site_look.is_look_file(Path("Muro.glb"))


def test_withdraw_removes_the_look_files(dig):
    from ppg_blender_em.recon_link import Link
    from ppg_blender_em.recon_steps import Project, Steps

    send_look(dig)
    inbox.take(dig.chunk, dig.folders, dig.matrix)
    send_look(dig)  # one more, not yet taken
    steps = Steps(lambda: Project(dig.chunk, dig.folders, emjson.load(dig.em)), Link(lambda: dig.tmp / "link"), {})
    steps.withdraw(dig.key)
    assert not any(e.get("virtual") for e in dig.chunk.meta["proxies"])
    assert not list((dig.chunk.data_dir / "proxies/looks").glob("USVs1.*"))
    assert not [p for p in inbox.inbox(dig.folders).iterdir() if site_look.is_look_file(p)]


def test_a_look_named_by_another_entry_is_kept(dig):
    send_look(dig)
    inbox.take(dig.chunk, dig.folders, dig.matrix)
    entry = _entry(dig.chunk)
    other = {**entry, "name": "USVs9", "node_id": "altro", "look": dict(entry["look"])}
    dig.chunk.meta["proxies"].append(other)
    site_look.drop(dig.chunk, entry)
    assert "look" not in entry and (dig.chunk.data_dir / "proxies/looks/USVs1.glb").is_file()


def test_a_name_that_climbs_is_not_followed(dig):
    entry = _entry(dig.chunk)
    entry["file"] = "../x.ply"
    send_look(dig)
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["errors"] and report["looks"] == [] and "look" not in entry
    assert not (dig.chunk.data_dir.parent / "looks").exists()
    assert not [p for p in dig.tmp.rglob("x.*")]
    assert not (dig.chunk.data_dir / "proxies/looks").exists()


# -- how large a texture ------------------------------------------------------------------------------------------------------------

def test_the_side_of_a_texture_is_of_the_surface(monkeypatch):
    """7 mm a pixel where there is room; never over what the site takes, alone or together."""
    monkeypatch.setattr(site_look, "most", lambda: site_look.SIDE)
    (wall, tower), small = site_look.sides({"wall": 30.0, "tower": 700.0}).values(), site_look.sides({"stone": 0.1})["stone"]
    assert small == site_look.LEAST and tower == site_look.SIDE and 30.0 / 0.6 / wall**2 <= 0.007**2 * 1.001 and wall < 1200
    many = site_look.sides({str(k): 500.0 for k in range(12)})
    assert sum(v * v for v in many.values()) <= site_look.PIXELS and len({*many.values()}) == 1 and many["0"] > 1400
    assert {*site_look.sides({str(k): 1.0 for k in range(500)}).values()} == {site_look.LEAST}
    assert site_look.sides({}) == {}


def test_a_texture_is_never_over_what_the_program_that_runs_takes(monkeypatch):
    """Up to 2.5.0 the site leaves out a look with a texture over 1024 pixels: it does not reduce it."""
    program = pytest.importorskip("pyarchinit_photogrammetry.io.site_reconstructions")
    for takes, made in ((1024, 1024), (4096, 4096), (8192, site_look.SIDE)):
        monkeypatch.setattr(program, "LOOK_SIDE", takes)
        assert site_look.most() == made and site_look.sides({"tower": 700.0}) == {"tower": made}
    monkeypatch.delattr(program, "LOOK_SIDE")
    assert site_look.most() == 1024


def test_the_look_of_one_more_hypothesis_shares_the_room_of_the_others(sent, monkeypatch):
    from ppg_blender_em import recon_back

    monkeypatch.setattr(site_look, "most", lambda: site_look.SIDE)
    monkeypatch.setattr(site_look, "surface", lambda *a, **k: 900.0)
    asked = []
    for areas in (None, {str(k): 900.0 for k in range(9)}):
        thread = _bakes(sent, lambda what, path: (asked.append(what["side"]), _baked(what, path))[1])
        recon_back.deliver(sent.p, sent.session, areas=areas)
        thread.join(5)
    assert asked[0] == site_look.SIDE and 10 * asked[1] ** 2 <= site_look.PIXELS


def test_the_surface_of_a_mesh(tmp_path):
    import trimesh

    trimesh.creation.box(extents=(1, 2, 3)).export(tmp_path / "a.ply")
    assert site_look.surface(tmp_path / "a.ply", plain=True) == pytest.approx(22.0 / site_look.PLAIN**2)
    assert site_look.surface(tmp_path / "a.ply", stands=True) == pytest.approx(22.0 - 2.0 * 15 / 16)
    trimesh.creation.box(extents=(1, 2, 3)).export(tmp_path / "a.glb")  # y up: 1 x 3 below
    assert site_look.surface(tmp_path / "a.glb", stands=True) == pytest.approx(22.0 - 3.0 * 15 / 16)
    assert site_look.surface(tmp_path / "a.ply") == pytest.approx(22.0) and site_look.surface(tmp_path / "none.ply") == 0.0


# -- the bake asked of Blender -----------------------------------------------------------------------------------------------------

def test_from_answer_adds_the_shift():
    assert site_look.from_answer({"origin": [2, 0, 1], "plan_bounds": [0, 0, 4, 1]}, [300000, 4500000, 100]) == \
        ([300002.0, 4500000.0, 101.0], [300000.0, 4500000.0, 300004.0, 4500001.0])
    assert site_look.from_answer({"origin": [2, 0, 1], "plan_bounds": [0, 0, 4, 1]}, None) == ([2.0, 0.0, 1.0], [0.0, 0.0, 4.0, 1.0])


def _baked(asked, path):
    """Blender that bakes: the two files where it is told, and what it made."""
    from looks import look_glb, png_rgba

    assert asked["what"] == "bake" and asked["faces"] == site_look.FACES and site_look.LEAST <= asked["side"] <= site_look.SIDE
    Path(asked["glb"]).write_bytes(look_glb())
    Path(asked["png"]).write_bytes(png_rgba(512, 128))
    return {"origin": [2.0, 0.0, 1.0], "plan_bounds": [0.4, -0.1, 3.6, 0.7], "faces": 12, "side": 1024}


def test_ask_bake_writes_the_inbox(dig):
    from test_recon_picture import answering

    proposal = Ledger(dig.folders).get(dig.key)
    thread = answering(dig.folders, _baked)
    site_look.ask_bake(dig.folders, proposal, ["Muro"], "Muro", walls.ORIGIN.tolist(), "Fase II")
    thread.join(5)
    glb, png, desc = site_look.inbox_paths(dig.folders, "Muro")
    assert sorted(p.name for p in inbox.inbox(dig.folders).iterdir()) == sorted(p.name for p in (glb, png, desc))
    info = json.loads(desc.read_text(encoding="utf-8"))
    assert info["proposal"] == dig.key and info["node_id"] == dig.node and info["name"] == proposal.unit
    assert info["origin"] == (walls.ORIGIN + (2, 0, 1)).tolist() and info["epoch"] == "Fase II" and info["sent"]
    assert info["plan_bounds"] == pytest.approx([300000.4, 4499999.9, 300003.6, 4500000.7])
    report = inbox.take(dig.chunk, dig.folders, dig.matrix)
    assert report["looks"] == ["USVs1"] and _entry(dig.chunk)["look"]["origin"] == info["origin"]


def test_a_refused_bake_leaves_nothing(dig):
    from test_recon_picture import answering

    from ppg_blender_em.recon_guard import Refused

    def plain(asked, path):
        Path(asked["glb"]).write_bytes(b"half")  # what a Blender that stopped half way left
        return {"error": "plain"}

    proposal = Ledger(dig.folders).get(dig.key)
    thread = answering(dig.folders, plain)
    with pytest.raises(Refused, match="aspetto realistico|realistic look") as said:
        site_look.ask_bake(dig.folders, proposal, ["Muro"], "Muro", walls.ORIGIN.tolist(), "Fase II")
    thread.join(5)
    assert proposal.unit in str(said.value)
    folder = inbox.inbox(dig.folders)
    assert not (folder.exists() and list(folder.iterdir()))


def test_a_bake_that_fails_says_why(dig):
    from test_recon_picture import answering

    from ppg_blender_em.recon_guard import Refused

    proposal = Ledger(dig.folders).get(dig.key)
    thread = answering(dig.folders, lambda asked, path: {"error": "missing:Muro"})
    with pytest.raises(Refused, match="missing:Muro"):
        site_look.ask_bake(dig.folders, proposal, ["Muro"], "Muro", walls.ORIGIN.tolist(), None)
    thread.join(5)
    assert not site_look.pending_looks(dig.folders)


# -- the bake when an accepted hypothesis is sent, and *Aspetto per il sito* ------------------------------------------------------

@pytest.fixture
def sent(work, monkeypatch):  # noqa: F811
    """The chunk of :mod:`test_recon_back` with *Realistico* on, ``Muro`` accepted, and the manifest of the Blender scene."""
    from ppg_blender_em import emjson as em
    from ppg_blender_em import recon_aspect, recon_ask, recon_back

    monkeypatch.setattr(recon_ask, "SECONDS", 2.0)
    monkeypatch.setattr(recon_back, "LOOK_FAILED", {})
    recon_aspect.set_aspect(work.folders, recon_aspect.REALISTIC)
    (work.folders.base / scene.MANIFEST).write_text(json.dumps({"format": scene.FORMAT, "shift": list(SHIFT)}), encoding="utf-8")
    work.p = work.accepted("Muro")
    work.session.matrix = em.load(work.path)  # as the steps give it, with the unit accepted
    work.epoch = em.load(work.path).unit(work.p.node_id).epoch.name
    work.asked = []
    return work


def _bakes(dug, answer=None):
    """Blender that bakes, by files, and remembers the objects asked."""
    from test_recon_picture import answering

    def what(asked, path):
        dug.asked.append(asked["objects"])
        return (answer or _baked)(asked, path)

    return answering(dug.folders, what)


def _looks_in_inbox(folders) -> list[str]:
    folder = inbox.inbox(folders)
    return sorted(p.name for p in folder.iterdir() if site_look.is_look_file(p)) if folder.exists() else []


def _steps(dug):
    from ppg_blender_em import emjson as em
    from ppg_blender_em.recon_link import READY, Link
    from ppg_blender_em.recon_steps import Project, Steps

    link = Link(lambda: dug.chunk.data_dir / "link")
    link.state, link.session = READY, dug.session
    return Steps(lambda: Project(dug.chunk, dug.folders, em.load(dug.path), read=lambda c: em.load(dug.path)), link, {})


def test_deliver_with_realistic_on_sends_the_look(sent):
    from ppg_blender_em import recon_back

    thread = _bakes(sent)
    target = recon_back.deliver(sent.p, sent.session)
    thread.join(5)
    assert target.name == "1.USVs1.glb" and sent.asked == [["Muro"]]
    assert _looks_in_inbox(sent.folders) == ["1.USVs1.look.glb", "1.USVs1.look.json", "1.USVs1.look.png"]
    report = sent.take()
    entry = sent.proxies()["USVs1"]
    assert report["taken"] == ["USVs1"] and report["looks"] == ["USVs1"] and not report["errors"]
    assert entry["look"]["model"] == "looks/USVs1.glb" and entry["look"]["epoch"] == sent.epoch == "Età romana"
    assert entry["look"]["origin"] == [SHIFT[0] + 2, SHIFT[1], SHIFT[2] + 1]
    assert sent.p.id not in recon_back.LOOK_FAILED and not list(inbox.inbox(sent.folders).iterdir())


def test_deliver_with_hypothesis_on_sends_no_look(sent):
    from ppg_blender_em import recon_aspect, recon_back

    thread = _bakes(sent)
    recon_back.deliver(sent.p, sent.session)
    thread.join(5)
    sent.take()
    assert "look" in sent.proxies()["USVs1"]
    recon_aspect.set_aspect(sent.folders, recon_aspect.HYPOTHESIS)
    stale = site_look.inbox_paths(sent.folders, "1.USVs1")  # a look of before, never taken
    for f in stale:
        f.write_bytes(b"{}")
    recon_back.deliver(sent.p, sent.session)
    assert _looks_in_inbox(sent.folders) == [] and sent.asked == [["Muro"]]
    report = sent.take()
    entry = sent.proxies()["USVs1"]
    assert report["replaced"] == ["USVs1"] and report["looks"] == [] and "look" not in entry
    assert not (sent.chunk.data_dir / "proxies/looks/USVs1.glb").exists()
    # asked by the caller, whatever is on
    thread = _bakes(sent)
    recon_back.deliver(sent.p, sent.session, look=True)
    thread.join(5)
    assert len(_looks_in_inbox(sent.folders)) == 3


def test_a_failed_bake_does_not_stop_the_geometry(sent):
    from ppg_blender_em import recon_back

    thread = _bakes(sent, lambda asked, path: {"error": "x"})
    target = recon_back.deliver(sent.p, sent.session)
    thread.join(5)
    assert target.is_file() and _looks_in_inbox(sent.folders) == []
    assert "x" in recon_back.LOOK_FAILED[sent.p.id]
    report = sent.take()
    assert report["taken"] == ["USVs1"] and report["looks"] == [] and "look" not in sent.proxies()["USVs1"]
    thread = _bakes(sent)  # it works the next time: the reason goes
    recon_back.deliver(sent.p, sent.session)
    thread.join(5)
    assert sent.p.id not in recon_back.LOOK_FAILED and len(_looks_in_inbox(sent.folders)) == 3


def test_a_cancelled_bake_leaves_nothing(sent):
    from ppg_blender_em import recon_ask, recon_back
    from pyarchinit_photogrammetry.core.progress import Cancelled

    def check():
        if (sent.folders.base / recon_ask.FOLDER).exists():  # Blender is being asked for the look
            raise Cancelled()

    target = recon_back.deliver(sent.p, sent.session, check)  # the geometry is delivered all the same
    folder = inbox.inbox(sent.folders)
    assert target.is_file() and sorted(p.name for p in folder.iterdir()) == ["1.USVs1.glb", "1.USVs1.json"]
    assert not (sent.folders.base / recon_ask.FOLDER).exists() and not list(sent.folders.base.rglob("*.part*"))
    assert "annullat" in recon_back.LOOK_FAILED[sent.p.id]


def test_a_bake_that_breaks_does_not_stop_the_geometry(sent, monkeypatch):
    """Not a refusal of Blender: an answer that cannot be read, or any other error. The geometry is delivered, the reason kept."""
    from ppg_blender_em import recon_ask, recon_back

    def broken(folders, what, check=None, seconds=None):
        Path(what["glb"]).write_bytes(b"half")  # what a Blender that broke half way left
        raise ValueError("the answer is not JSON")

    monkeypatch.setattr(recon_ask, "ask", broken)
    target = recon_back.deliver(sent.p, sent.session)
    folder = inbox.inbox(sent.folders)
    assert target.is_file() and sorted(p.name for p in folder.iterdir()) == ["1.USVs1.glb", "1.USVs1.json"]
    assert not list(sent.folders.base.rglob("*.part*")) and "ValueError" in recon_back.LOOK_FAILED[sent.p.id]
    assert sent.take()["taken"] == ["USVs1"]


def test_bake_looks_does_what_is_in_the_chunk(sent):
    from ppg_blender_em import recon_back

    recon_back.deliver(sent.p, sent.session, look=False)
    sent.take()
    other = sent.accepted("Torre", measures={"height_m": 3, "box_footprint_m2": 2, "volume_m3": 6})  # accepted, its geometry never sent
    steps = _steps(sent)
    thread = _bakes(sent)
    done = steps.bake_looks(None)
    thread.join(5)
    assert done["baked"] == [sent.p.unit] and list(done["refused"]) == [other.unit] and "chunk" in done["refused"][other.unit]
    assert sent.asked == [["Muro"]]
    report = sent.take()
    assert report["looks"] == ["USVs1"] and sent.proxies()["USVs1"]["look"]["epoch"] == sent.epoch
    assert {r.id: r.baked for r in steps.rows() if r.accepted} == {sent.p.id: True, other.id: False}
    # one asked by its key; with Ipotesi on none is baked, and it is said why
    from ppg_blender_em import recon_aspect

    recon_aspect.set_aspect(sent.folders, recon_aspect.HYPOTHESIS)
    done = steps.bake_looks([sent.p.id])
    assert done["baked"] == [] and "Realistico" in done["refused"][sent.p.unit] and sent.asked == [["Muro"]]


def test_a_retouched_one_is_not_baked_alone(sent):
    """Changed in Blender after it was sent: the look would not be of the proxy in the chunk. Sent again, it is."""
    import numpy as np
    from test_recon_batter import OVAL, leaned

    from ppg_blender_em import recon_back, recon_shapes

    folders, blender, session = sent.folders, sent.blender, sent.session
    v, f = leaned(recon_shapes.prism(OVAL, 0.0, 2.0, (5, 0)), 7.5, 0.0)
    scene.write_proxy_glb(folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    blender.objects["US12"]["props"]["ppg_file"] = (folders.proxies / "US12.glb").relative_to(folders.base).as_posix()
    blender.shapes["US12"] = v, f, np.eye(4)
    session.run("build", {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [2.0, 5.0], "batter": 5}, "epoch": "Età romana"})
    built = session.state()["built"]
    assert built  # a solid a button could make again: a retouch by hand shows
    p = sent.accepted("Rialzo", name="Torre", built=built)
    session.matrix = emjson.load(sent.path)
    recon_back.deliver(p, session, look=False)
    sent.take()
    steps = _steps(sent)
    blender.objects["Rialzo"].update({"tris": 40})  # edited by hand in Blender
    done = steps.bake_looks([p.id])
    assert done["baked"] == [] and "Aggiorna da Blender" in done["refused"][p.unit] and "Rialzo" in done["refused"][p.unit]
    assert not sent.asked
    recon_back.deliver(p, session, look=False)  # Aggiorna da Blender
    sent.take()
    thread = _bakes(sent)
    done = steps.bake_looks([p.id])
    thread.join(5)
    assert done == {"baked": [p.unit], "refused": {}} and sent.asked == [["Rialzo"]]
