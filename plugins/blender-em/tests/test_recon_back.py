"""What becomes of an accepted reconstruction: a virtual proxy of the chunk and, when asked, a US form of PyArchInit.
The site is invented, the database is the demo one of the program in a temporary folder."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fake_blender import FakeBlender, box
from samples import ORIGIN, emjson, project

from ppg_blender_em import build, inbox, recon, recon_back, scene
from ppg_blender_em import emjson as em
from ppg_blender_em.recon import Ledger, ReconError
from ppg_blender_em.recon_back import deliver, to_pyarchinit
from ppg_blender_em.recon_tools import LiveSession

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"
SHIFT = [ORIGIN[0] - 7, ORIGIN[1] - 11, ORIGIN[2] - 1]


# -- into the chunk --------------------------------------------------------------------------------

@pytest.fixture
def work(tmp_path):
    """A chunk with its proxies, its em.json, and a Blender where ``Muro`` was built and accepted."""
    doc = project(tmp_path, model=False)
    path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    ids = emjson(path, units=[("1", "US", "1"), ("1", "USM", "2"), ("1", "US", "3"), ("2", "US", "4")])
    blender = FakeBlender()
    blender.shift = list(SHIFT)
    blender.collection(RECON)
    blender.collection("Età romana", RECON)
    blender.collection(CONTEXT)
    folders = scene.project_folders(emjson=path)
    session = LiveSession(blender, pid=4242, folders=folders, matrix=em.load(path))

    def accepted(*names, unit="2", **more):
        for n in names:
            if n not in blender.objects:
                blender.add(n, "Età romana")
        nid = next(k for k, v in ids.items() if v[2] == unit)
        given = {"name": "Muro nord", "type": "USVs", "epoch": {"id": "ep-roman", "name": "Età romana"}, "method": "per simmetria",
                 "completes": [{"id": nid, "name": "{0}.{1}{2}".format(*ids[nid])}], "objects": list(names), **more}
        p = Ledger(folders).get(recon.propose(given, em.load(path), folders, request="Alza il muro")["id"])
        recon.accept(p, em.load(path), folders)
        return p

    return SimpleNamespace(chunk=doc.chunk, path=path, folders=folders, blender=blender, session=session, accepted=accepted,
                           take=lambda: inbox.take(doc.chunk, folders, em.load(path)),
                           proxies=lambda: {e["name"]: e for e in doc.chunk.meta["proxies"]})


def world(work, entry):
    import trimesh

    return np.asarray(trimesh.load(str(work.chunk.data_dir / entry["file"]), process=False, force="mesh").vertices)


def test_an_accepted_reconstruction_comes_back_as_a_virtual_proxy(work):
    from pyarchinit_photogrammetry.archaeo.proxies import is_virtual, volume_totals

    p = work.accepted("Muro")
    # 2 x 1 x 3 m, turned by 30 degrees, its middle 9, 13 and 3.5 m from the origin of the scene
    work.blender.shapes["Muro"] = box((2, 1, 3), (9, 13, 3.5), np.pi / 6)
    before = volume_totals(work.chunk.meta["proxies"])
    sent = deliver(p, work.session)
    assert sent == inbox.inbox(work.folders) / "1.USVs1.glb" and inbox.pending(work.folders) == [sent.with_suffix(".json")]
    report = work.take()
    assert report["taken"] == ["USVs1"] and not report["errors"] and not report["open"]
    entry = work.proxies()["USVs1"]
    assert entry["virtual"] is True and (entry["area"], entry["us"], entry["tipo"], entry["sito"]) == ("1", "1", "USVs", "Scavo")
    assert entry["node_id"] == p.node_id and entry["closed"] and entry["volume_m3"] == pytest.approx(6, abs=1e-4)
    # in its real place, within a millimetre
    turn = np.array([[np.cos(np.pi / 6), -np.sin(np.pi / 6)], [np.sin(np.pi / 6), np.cos(np.pi / 6)]])
    corners = [(*(turn @ (x, y) + (9, 13)), z) for x in (-1, 1) for y in (-.5, .5) for z in (2, 5)] + np.array(SHIFT)
    found = world(work, entry)
    assert all(np.linalg.norm(found - c, axis=1).min() < 0.001 for c in corners)
    assert entry["z_top"] == pytest.approx([SHIFT[2] + 5] * 2, abs=0.001)
    # a hypothesis, never in the measured volumes
    after = volume_totals(work.chunk.meta["proxies"])
    assert is_virtual(entry) and after["measured_m3"] == before["measured_m3"] and after["virtual_m3"] == pytest.approx(6, abs=1e-4)
    assert not any("virtual" in e for n, e in work.proxies().items() if n != "USVs1")


def test_the_shift_is_not_rounded(work):
    """Blender says it to the millimetre: the one of the manifest is exact, when it is the same."""
    p = work.accepted("Muro")
    manifest = {"format": scene.FORMAT, "shift": [x + 0.0004 for x in SHIFT]}
    (work.folders.base / scene.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")

    def shift():
        return json.loads(deliver(p, work.session).with_suffix(".json").read_text(encoding="utf-8"))["shift"]

    assert shift() == manifest["shift"]
    work.blender.shift[0] += 5  # Blender still has the scene of before: its objects are there
    assert shift() == work.blender.shift


def test_the_export_changes_nothing_in_blender(work):
    p = work.accepted("Muro")
    work.blender.calls.clear()
    deliver(p, work.session)
    [export] = [a for tool, a in work.blender.calls if tool == "file"]
    assert export["objects"] == ["Muro"] and export["instance"] == 4242 and export["options"]["export_yup"] is True
    assert not work.blender.changes()
    assert {f.name for f in inbox.inbox(work.folders).iterdir()} == {"1.USVs1.glb", "1.USVs1.json"}


def test_delivered_twice_it_is_one_proxy(work):
    p = work.accepted("Muro")
    deliver(p, work.session)
    deliver(p, work.session)
    assert len(inbox.pending(work.folders)) == 1
    work.take()
    work.blender.shapes["Muro"] = box((2, 1, 4))
    deliver(p, work.session)
    assert work.take()["replaced"] == ["USVs1"]
    assert list(work.proxies()) == ["US1", "USM2", "US3", "USVs1"] and work.proxies()["USVs1"]["volume_m3"] == pytest.approx(8, abs=1e-4)


def test_the_parts_of_a_reconstruction_are_one_proxy(work):
    work.blender.add("Perno", "Età romana", kind="EMPTY")
    p = work.accepted("Muro", "Merlo", "Perno")
    work.blender.shapes["Merlo"] = box((1, 1, 1), (0, 0, 10))
    deliver(p, work.session)
    work.take()
    entry = work.proxies()["USVs1"]
    assert entry["volume_m3"] == pytest.approx(7, abs=1e-4) and entry["z_top"][1] == pytest.approx(SHIFT[2] + 10.5, abs=0.001)


def test_an_open_mesh_has_no_volume(work):
    p = work.accepted("Muro")
    work.blender.shapes["Muro"] = ([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2], [0, 2, 3]], np.eye(4))
    deliver(p, work.session)
    assert work.take()["open"] == ["USVs1"] and work.proxies()["USVs1"]["volume_m3"] == 0 and work.proxies()["USVs1"]["virtual"] is True


def test_one_number_in_two_areas_is_two_proxies(work):
    first, second = work.accepted("Muro"), work.accepted("Torre", unit="4")
    assert (first.unit, second.unit) == ("1.USVs1", "2.USVs1")
    for p in (first, second, first, second):
        deliver(p, work.session)
        work.take()
    entries = [e for e in work.chunk.meta["proxies"] if e.get("virtual")]
    assert [(e["name"], e["area"], e["node_id"]) for e in entries] == [("USVs1", "1", first.node_id), ("2.USVs1", "2", second.node_id)]
    assert len({e["file"] for e in entries}) == 2
    out = scene.export_project(work.chunk, work.folders, em.load(work.path), survey=False)
    assert {"1.USVs1", "2.USVs1"} <= {*out["written"]} and not out["not_in_matrix"]


def _renamed(b):
    b.objects["Muro bis"] = b.objects.pop("Muro")


def _in_context(b):
    b.objects["Muro"]["collections"] = [CONTEXT]


def _of_the_user(b):
    b.objects["Muro"]["collections"] = ["Collection"]


@pytest.mark.parametrize("change, words", [
    (_renamed, "Muro"), (lambda b: b.objects.pop("Muro"), "Muro"), (_in_context, CONTEXT),
    (lambda b: b.objects["Muro"]["props"].update(illustrative=True), CONTEXT), (_of_the_user, RECON),
    (lambda b: b.shapes.update(Muro=None), "geometria"), (lambda b: b.hidden.add("Muro"), "nascost"),
    (lambda b: setattr(b, "shift", None), "progetto"), (lambda b: setattr(b, "running", False), "Blender"),
    (lambda b: b.answers.update(file={"error": "disk full"}), "disk full"),
    (lambda b: b.answers.update(file={"text": "Exported 1 object(s)"}), "Blender")])
def test_what_cannot_come_back_is_said_and_nothing_is_written(work, change, words):
    p = work.accepted("Muro", "Merlo")
    deliver(p, work.session)
    before = {f.name: f.read_bytes() for f in inbox.inbox(work.folders).iterdir()}
    change(work.blender)
    with pytest.raises(recon.Refused, match=words):
        deliver(p, work.session)
    assert {f.name: f.read_bytes() for f in inbox.inbox(work.folders).iterdir()} == before


def test_only_what_is_accepted_comes_back(work):
    p = work.accepted("Muro")
    recon.withdraw(p.node_id, work.folders, em.load(work.path))
    with pytest.raises(ReconError):
        deliver(p, work.session)  # the object of before says accepted, the ledger does not
    assert not inbox.pending(work.folders)


def _by_hand(work, name, node_id=None, **more):
    """*Invia al programma* in Blender: the name of the object; ``more``: where it is, as the live script says."""
    import trimesh

    folder = inbox.inbox(work.folders)
    folder.mkdir(exist_ok=True)
    trimesh.creation.box((1, 1, 1)).export(str(folder / f"{name}.glb"))
    (folder / f"{name}.json").write_text(json.dumps({"name": name, "node_id": node_id, "shift": SHIFT, **more}), encoding="utf-8")


def test_a_retouched_reconstruction_sent_by_hand_keeps_its_unit(work):
    deliver(work.accepted("Muro"), work.session)
    work.take()
    _by_hand(work, "Muro")
    assert work.take()["replaced"] == ["USVs1"]
    assert work.proxies()["USVs1"]["virtual"] is True and work.proxies()["USVs1"]["volume_m3"] == pytest.approx(1)


def test_a_part_or_a_proposal_sent_by_hand_is_no_unit_of_the_excavation(work):
    work.accepted("Muro", "Merlo")
    nid = work.session.matrix.units[1].id
    recon.propose({"name": "Torre", "type": "USVs", "objects": ["Torre"], "completes": [{"id": nid, "name": "1.USM2"}]},
                  em.load(work.path), work.folders)
    for name, words in (("Merlo", "1.USVs1"), ("Torre", "accett")):
        _by_hand(work, name)
        report = work.take()
        assert words in report["errors"][f"{name}.glb"] and not report["taken"]
        assert not inbox.pending(work.folders)  # the object is still in Blender: nothing is lost, nor asked again
    assert list(work.proxies()) == ["US1", "USM2", "US3"]


def test_a_reconstruction_called_as_a_unit_is_never_that_unit(work):
    """The objects of PPG Ricostruzioni are looked for among the hypotheses only, whatever their name or their node."""
    p = work.accepted("2.US4")
    usm2 = next(u for u in work.session.matrix.units if u.name == "1.USM2")
    before = work.proxies()["USM2"], (work.chunk.data_dir / work.proxies()["USM2"]["file"]).read_bytes()
    _by_hand(work, "2.US4", usm2.id, recon=True)
    assert work.take()["taken"] == ["USVs1"] and work.proxies()["USVs1"]["virtual"] is True and work.proxies()["USVs1"]["node_id"] == p.node_id
    _by_hand(work, "2.US4")  # a Blender opened with the script of before does not say where it is
    assert work.take()["replaced"] == ["USVs1"]
    for name, node, where in (("Nuovo", usm2.id, "recon"), ("1.USM2", None, "recon"), ("Palma", None, "context"), ("1.USM2", usm2.id, "context")):
        _by_hand(work, name, node, **{where: True})
        report = work.take()
        assert not report["taken"] and [*report["errors"]] == [f"{name}.glb"] and not inbox.pending(work.folders)
    assert (work.proxies()["USM2"], (work.chunk.data_dir / work.proxies()["USM2"]["file"]).read_bytes()) == before
    _by_hand(work, "1.USM2", usm2.id, recon=False, context=False)  # the proxy of the link, as ever
    assert work.take()["replaced"] == ["USM2"] and "virtual" not in work.proxies()["USM2"]


def test_the_parts_that_overlap_are_said(work):
    p = work.accepted("Muro", "Merlo")
    work.blender.shapes["Merlo"] = box((2, 1, 2), (0, 0, 1.5))  # 1 m in the wall
    deliver(p, work.session)
    assert work.take()["approximate"] == ["USVs1"] and work.proxies()["USVs1"]["volume_m3"] == pytest.approx(8, rel=0.01)


def test_a_shape_gltf_cannot_say_is_refused(work):
    """Turned under a parent with another scale on each axis: the file would have another shape."""
    p = work.accepted("Muro")
    vertices, faces, turned = box((2, 1, 3), (0, 0, 0), np.pi / 6)
    work.blender.shapes["Muro"] = (vertices, faces, np.diag([2, 1, 1, 1.0]) @ turned)
    with pytest.raises(recon.Refused, match="Muro.*scala"):
        deliver(p, work.session)
    assert not inbox.inbox(work.folders).exists() or not [*inbox.inbox(work.folders).iterdir()]
    work.blender.shapes["Muro"] = (vertices, faces, turned @ np.diag([2, 1, 1, 1.0]))  # its own scale is nothing to say
    deliver(p, work.session)
    work.take()
    assert work.proxies()["USVs1"]["volume_m3"] == pytest.approx(12, abs=1e-3)


def test_a_shear_the_file_can_say_is_not_refused(work):
    """The parent is in the same export: the file has both places, one on the other."""
    work.blender.add("Perno", "Età romana", kind="EMPTY")
    p, alone = work.accepted("Muro", "Perno"), work.accepted("Merlo")
    vertices, faces, turned = box((2, 1, 3), (4, 5, 6), np.pi / 6)
    work.blender.places["Perno"] = np.diag([2, 1, 1, 1.0])
    for name in ("Muro", "Merlo"):
        work.blender.objects[name]["parent"] = "Perno"
        work.blender.shapes[name] = (vertices, faces, np.diag([2, 1, 1, 1.0]) @ turned)
    deliver(p, work.session)
    work.take()
    assert work.proxies()["USVs1"]["volume_m3"] == pytest.approx(12, abs=1e-3)
    with pytest.raises(recon.Refused, match="Merlo.*scala"):
        deliver(alone, work.session)
    work.blender.places["Perno"] = np.diag([2, 1, 1, 1.0]) @ turned  # now sheared itself, under something else
    work.blender.objects["Perno"]["parent"], work.blender.objects["Merlo"]["parent"] = "Merlo", None
    with pytest.raises(recon.Refused, match="Perno.*scala"):
        deliver(p, work.session)


def test_the_place_is_said_from_the_nearest_ancestor_in_the_file(work):
    """The direct parent is not exported: Blender writes the object under the one above it."""
    work.blender.add("Perno", "Età romana", kind="EMPTY")
    work.blender.add("Mezzo", "Età romana", kind="EMPTY")
    p = work.accepted("Muro", "Perno")
    vertices, faces, turned = box((2, 1, 3), (4, 5, 6), np.pi / 6)
    work.blender.places["Perno"] = work.blender.places["Mezzo"] = np.diag([2, 1, 1, 1.0])
    work.blender.objects["Mezzo"]["parent"], work.blender.objects["Muro"]["parent"] = "Perno", "Mezzo"
    work.blender.shapes["Muro"] = (vertices, faces, np.diag([2, 1, 1, 1.0]) @ turned)  # sheared only as seen from the world
    deliver(p, work.session)
    work.take()
    assert work.proxies()["USVs1"]["volume_m3"] == pytest.approx(12, abs=1e-3)
    work.blender.shapes["Muro"] = (vertices, faces, turned)  # sheared only as seen from the empty: the file cannot say it
    with pytest.raises(recon.Refused, match="Muro.*scala"):
        deliver(p, work.session)


def test_what_an_empty_brings_along_is_refused(work):
    work.blender.add("Perno", "Età romana", kind="EMPTY")
    p = work.accepted("Muro", "Perno")
    for brought in ("Palma", "Muro"):
        work.blender.instanced["Perno"] = (brought, box((1, 1, 1), (9, 9, 0)))
        with pytest.raises(recon.Refused, match=brought):
            deliver(p, work.session)


def test_an_object_is_of_one_live_proposal(work):
    matrix = em.load(work.path)
    given = {"name": "Altro muro", "type": "USVs", "epoch": {"id": "ep-roman", "name": "Età romana"}, "objects": ["Muro", "Torre"],
             "completes": [{"id": matrix.units[1].id, "name": "1.USM2"}]}
    p = work.accepted("Muro")
    with pytest.raises(ReconError, match="Muro nord"):
        recon.propose(given, matrix, work.folders)
    assert len(Ledger(work.folders).all()) == 1
    recon.withdraw(p.node_id, work.folders, matrix)
    recon.propose(given, matrix, work.folders)
    recon.propose({**given, "name": "Ancora"}, matrix, work.folders)  # one that is only proposed gives way
    assert [x.name for x in Ledger(work.folders).all() if recon.live(x)] == ["Ancora"]


def test_what_blender_has_in_another_box_comes_back(work):
    """The bound_box is of the control points of a curve, of the cage of a subdivided mesh, of the loose vertices too."""
    work.blender.add("Arco", "Età romana", kind="CURVE")
    p = work.accepted("Muro", "Arco")
    work.blender.shapes["Arco"] = box((2, .4, 1.8), (0, 5, .9), .3)
    work.blender.cages = {"Arco": ((-1, -1, 0), (1, 1, 3.5)), "Muro": ((-1.013, -.513, -1.513), (1.013, .513, 1.513))}
    deliver(p, work.session)
    work.take()
    assert work.proxies()["USVs1"]["volume_m3"] == pytest.approx(6 + 2 * .4 * 1.8, abs=1e-3)


def test_the_true_measures_are_taken_at_delivery(work):
    work.blender.add("Arco", "Età romana", kind="CURVE")
    p = work.accepted("Arco", measures={"height_m": 3.5, "box_footprint_m2": 4, "approximate": "Arco"})
    assert p.approximate
    work.blender.shapes["Arco"] = box((2, .5, 1.8), (0, 0, .9))
    deliver(p, work.session)
    kept = Ledger(work.folders).get(p.id)
    assert (kept.height, kept.footprint, kept.volume, kept.approximate) == (1.8, 1, 1.8, False) and kept.state == "accepted"


def test_a_shear_is_seen_whatever_the_size(work):
    """The server prints a matrix with three decimals."""
    work.blender.add("Perno", "Età romana", kind="EMPTY")
    p = work.accepted("Muro", "Perno")
    vertices, faces, turned = box((2, 1, 3), (412.5, -77.25, 3), np.pi / 6)
    for scale, parent, fits in (((1, 1, 1), "Perno", True), ((1.02, 1, 1), "Perno", False), ((-1, 1, 1), "Perno", True), ((.001, .001, .001), None, True),
                                ((.001, .001, .001), "Perno", False), ((200, 200, 200), "Perno", True)):
        work.blender.objects["Muro"]["parent"] = parent
        work.blender.shapes["Muro"] = (vertices, faces, np.diag([*scale, 1.0]) @ turned)
        if fits:
            deliver(p, work.session)
        else:
            with pytest.raises(recon.Refused, match="Muro.*scala"):
                deliver(p, work.session)


# -- the form of PyArchInit ------------------------------------------------------------------------

UNITS = (("1", "12", "US", "Muro", "Muro nord", "1", "1", ""), ("1", "13", "US", "Crollo", "Crollo", "1", "2", "copre 12"),
         ("2", "5", "US", "Strato", "Strato", "1", "1", ""))


class Excavation:
    """The demo database, and the em.json built from it."""

    def __init__(self, folder, units=UNITS):
        import sqlite3

        from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit
        from pyarchinit_photogrammetry.pyarchinit.demo_db import create_demo_database

        create_demo_database(folder / "pa", site="Scavo", us_list=units, demo_content=False)
        self.file = folder / "pa" / "pyarchinit_DB_folder" / "demo.sqlite"
        with sqlite3.connect(self.file) as con:
            for fase, (start, end) in {"1": (-100, 100), "2": (100, 300), "3": (300, 500)}.items():
                con.execute("INSERT INTO periodizzazione_table (sito, periodo, fase, cron_iniziale, cron_finale, datazione_estesa) "
                            "VALUES ('Scavo', 1, ?, ?, ?, ?)", (fase, start, end, f"Fase {fase}"))
        con.close()
        self.pa = PyArchInit.connect(str(self.file))
        self.path = folder / "Scavo" / "EM" / "Scavo.em.json"
        self.export()
        self.folders = scene.project_folders(emjson=self.path)

    def export(self):
        """The em.json of the site, again."""
        doc, report = build.from_pyarchinit(self.pa, "Scavo")
        build.write(doc, self.path)
        return report

    @property
    def matrix(self):
        return em.load(self.path)

    def sql(self, *args):
        from sqlalchemy import text

        with self.pa.db.begin() as con:
            con.execute(text(args[0]), args[1] if len(args) > 1 else {})

    def accepted(self, completes=("1.US12",), fase="1", document=None, **more):
        matrix = self.matrix
        given = {"name": "Muro nord", "type": "USVs", "epoch": {"id": f"epoch_1_{fase}", "name": f"Fase {fase}"}, "method": "per simmetria",
                 "completes": [{"id": matrix.named(n).id, "name": n} for n in completes], "objects": [f"Muro {len(Ledger(self.folders).all())}"], **more}
        p = Ledger(self.folders).get(recon.propose(given, matrix, self.folders, request="Alza il muro fino a 3 m")["id"])
        recon.accept(p, matrix, self.folders, document=document)
        return p

    def form(self, us, tipo="US", area="1"):
        return self.pa.us_record("Scavo", area, us, tipo)

    def relations(self, us, tipo="US", area="1"):
        return ast.literal_eval(self.form(us, tipo, area)["rapporti"] or "[]")

    def write(self, p, sito="Scavo"):
        return to_pyarchinit(p, self.pa, sito, self.matrix, self.folders)


@pytest.fixture
def dig(tmp_path):
    return Excavation(tmp_path)


@pytest.mark.parametrize("kind", recon.TYPES)
def test_the_pyarchinit_form_of_a_usv(dig, kind):
    p = dig.accepted(fase="2", type=kind)  # of a later phase than US 12: is_after
    done = dig.write(p)
    form = dig.form("1", kind)
    assert done.created and done.id_us == form["id_us"] and done.name == f"1.{kind}1"
    assert (form["node_uuid"], form["d_interpretativa"]) == (p.node_id, "Muro nord")
    assert "Alza il muro" not in str(form) and "per simmetria" in form["interpretazione"]
    assert "ipotesi ricostruttiva" in form["descrizione"] and "1.US12" in form["descrizione"]
    assert (form["periodo_iniziale"], form["fase_iniziale"]) == ("1", "2")
    # it is later than US 12, said on both forms
    assert dig.relations("1", kind) == [[">", "12", "1", "Scavo"]] and dig.relations("12") == [["<", "1", "1", "Scavo"]]
    assert not done.left_out and len(done.relations) == 1
    # read again from the database, it is the same fact, and the unit is there once
    assert not dig.export().problems()
    matrix = dig.matrix
    assert ("is_after", p.node_id, matrix.named("1.US12").id) in {(e.edge_type, e.source, e.target) for e in matrix.edges}
    [unit] = [u for u in matrix.units if u.node_uuid == p.node_id]
    assert unit.node_type == kind and unit.epoch.name == "Fase 2" and matrix.aliases == {p.node_id: p.node_id}


def test_the_name_in_the_form_is_the_one_of_the_proposal(dig):
    from types import SimpleNamespace

    p = dig.accepted(document=SimpleNamespace(meta={}, path=None, chunks=[SimpleNamespace(label="Muro", meta={}, cameras=[])]))
    dig.write(p)
    form = dig.form("1", "USVs")
    assert form["d_interpretativa"] == "Muro nord" and form["descrizione"].startswith("Muro nord: ") and "chunk" not in str(form)


def test_a_form_says_whether_it_is_of_the_hypothesis(dig):
    p = dig.accepted()
    assert dig.write(p).mine and dig.write(p).mine  # written now, and found there
    q = dig.accepted()
    dig.pa.create_us("Scavo", "1", "2", "USVs", d_interpretativa="Dell'utente")
    assert not dig.write(q).mine


def test_of_the_same_time_is_no_physical_relation(dig):
    """PyArchInit has no word for it: «Si lega a» would say that the wall is bonded to the hypothesis."""
    p = dig.accepted()
    done = dig.write(p)
    assert done.created and dig.relations("1", "USVs") == [] and dig.relations("12") == []
    [said] = done.left_out
    assert "1.US12" in said and "contemporane" in said
    text = dig.form("1", "USVs")["interpretazione"]
    assert text == "per simmetria. Completa: 1.US12. Contemporanea di: 1.US12"
    assert dig.form("1", "USVs")["fase_iniziale"] == "1"


def test_the_phases_are_after_one_another(dig):
    second, first = dig.accepted(fase="2"), dig.accepted(fase="1")
    done = dig.write(first)
    assert any("1.USVs1" in x for x in done.left_out)  # the later one has no form yet
    done = dig.write(second)
    assert dig.relations("1", "USVs") == [[">", "12", "1", "Scavo"], [">", "2", "1", "Scavo"]]
    assert dig.relations("2", "USVs") == [["<", "1", "1", "Scavo"]] and not done.left_out


def test_an_existing_form_is_not_overwritten(dig):
    p = dig.accepted(fase="2")
    dig.pa.create_us("Scavo", "1", "1", "USVs", d_interpretativa="Dell'utente", rapporti=[["Copre", "13", "1", "Scavo"]])
    before = dig.form("1", "USVs"), dig.form("12")
    done = dig.write(p)
    assert not done.created and done.id_us == before[0]["id_us"] and not done.relations and done.left_out
    assert (dig.form("1", "USVs"), dig.form("12")) == before
    assert "c'è già" in done.text()


def test_written_twice_it_is_one_form(dig):
    p = dig.accepted(fase="2")
    first = dig.write(p)
    dig.sql("UPDATE us_table SET us = '77' WHERE node_uuid = :n", {"n": p.node_id})  # the user gives it another number
    again = dig.write(p)
    assert not again.created and again.id_us == first.id_us and again.name == "1.USVs77"
    assert ["<", "77", "1", "Scavo"] in dig.relations("12") and not again.left_out
    before = dig.pa.stratigraphic_units("Scavo")
    assert not dig.write(p).relations and dig.pa.stratigraphic_units("Scavo") == before


def test_a_relation_said_twice_is_written_once(dig):
    p = dig.accepted(fase="2")
    matrix = dig.matrix
    matrix.edges += [em.Edge(e.id + "-bis", e.edge_type, e.source, e.target, e.graph_id) for e in matrix.edges]
    to_pyarchinit(p, dig.pa, "Scavo", matrix, dig.folders)
    assert dig.relations("1", "USVs") == [[">", "12", "1", "Scavo"]]


def test_a_unit_without_a_form_is_skipped(dig):
    p = dig.accepted(completes=("1.US12", "1.US13"), fase="3")
    dig.sql("DELETE FROM us_table WHERE us = '13'")
    done = dig.write(p)
    assert dig.relations("1", "USVs") == [[">", "12", "1", "Scavo"]] and len(done.relations) == 1
    assert len(done.left_out) == 1 and "1.US13" in done.left_out[0]


def test_a_number_pyarchinit_would_read_as_another_unit(tmp_path):
    """The relations of PyArchInit say a number and an area, not the type."""
    dig = Excavation(tmp_path, (*UNITS, ("1", "1", "US", "Strato", "Humus", "1", "3", ""), ("1", "12", "USM", "Muro", "Muro", "1", "1", "")))
    done = dig.write(dig.accepted(completes=("1.US12", "1.USM12"), fase="2"))
    assert done.name == "1.USVs1" and dig.relations("1", "USVs") == [[">", "12", "1", "Scavo"]]  # read as US 12, the first form
    assert dig.relations("12") == [] and dig.relations("12", "USM") == []  # 1 is US 1
    assert len(done.left_out) == 2 and any("1.USM12" in x for x in done.left_out) and any("1.US1 " in x + " " for x in done.left_out)


def test_relations_that_do_not_read_are_left_as_they_are(dig):
    for said in ("vedi il diario, forse sotto 13", "[['Copre', '13', '1', 'Scavo', 'US', 'nota']]"):
        dig.sql("UPDATE us_table SET rapporti = :r WHERE us = '12'", {"r": said})
        dig.sql("DELETE FROM us_table WHERE unita_tipo = 'USVs'")
        done = dig.write(dig.accepted(fase="2"))
        assert dig.form("12")["rapporti"] == said and any("1.US12" in x for x in done.left_out) and done.relations


def test_an_epoch_that_is_not_of_pyarchinit(dig):
    doc = json.loads(dig.path.read_text(encoding="utf-8"))
    nodes = doc["graphs"]["Scavo"]["nodes"]
    nodes.append({"id": "7f1c", "node_type": "EpochNode", "name": "Età del sogno", "data": {}})
    nodes.append({"id": "epoch_9_9", "node_type": "EpochNode", "name": "Di un altro database", "data": {"periodo": "9", "fase": "9"}})
    dig.path.write_text(json.dumps(doc), encoding="utf-8")
    for ref, name in (("7f1c", "Età del sogno"), ("epoch_9_9", "Di un altro database")):
        p = dig.accepted(epoch={"id": ref, "name": name})
        done = dig.write(p)
        form = dig.form(p.unit.removeprefix("1.USVs"), "USVs")
        assert not form["periodo_iniziale"] and not form["fase_iniziale"] and any(name in x for x in done.left_out)


def test_a_form_goes_only_into_its_own_site(dig):
    p = dig.accepted()
    dig.pa.ensure_site("Altro")
    for sito in ("Altro", "Mai visto", ""):
        with pytest.raises(ReconError):
            dig.write(p, sito)
    assert not dig.pa.site_exists("Mai visto") and len(dig.pa.stratigraphic_units("Scavo")) == 3
    with pytest.raises(ReconError):
        to_pyarchinit(p, None, "Scavo", dig.matrix, dig.folders)


def test_a_form_only_for_what_is_accepted(dig):
    p = dig.accepted()
    old = dig.matrix
    recon.withdraw(p.node_id, dig.folders, old)
    with pytest.raises(ReconError):
        to_pyarchinit(p, dig.pa, "Scavo", old, dig.folders)
    assert dig.form("1", "USVs") is None


def _broken(why):
    from sqlalchemy.exc import OperationalError

    def fail(*a, **k):
        raise OperationalError("UPDATE us_table /Users/qualcuno/demo.sqlite", {}, Exception(why))
    return fail


def test_a_relation_that_fails_is_completed_by_trying_again(dig, monkeypatch):
    p = dig.accepted(completes=("1.US12", "1.US13"), fase="3")
    update = dig.pa.update_us
    monkeypatch.setattr(dig.pa, "update_us", _broken("database is locked"))
    done = dig.write(p)
    assert done.created and len(dig.relations("1", "USVs")) == 2 and dig.relations("12") == []
    assert len(done.left_out) == 2 and all("bloccato" in x and "qualcuno" not in x for x in done.left_out)
    monkeypatch.setattr(dig.pa, "update_us", update)
    # the user takes one of them away from the form of the hypothesis: it is not brought back
    dig.sql("UPDATE us_table SET rapporti = :r WHERE us = '1'", {"r": "[['>', '12', '1', 'Scavo']]"})
    mine = dig.form("1", "USVs")
    again = dig.write(p)
    assert not again.created and len(again.relations) == 1 and dig.form("1", "USVs") == mine
    assert dig.relations("12") == [["<", "1", "1", "Scavo"]] and len(dig.relations("13")) == 1
    before = dig.pa.stratigraphic_units("Scavo")
    third = dig.write(p)
    assert not third.relations and dig.pa.stratigraphic_units("Scavo") == before


@pytest.mark.parametrize("word", ["Copre", "Coperto da", "Uguale a", "Si lega a"])
def test_what_the_other_form_says_of_the_unit_is_left(dig, word):
    """A second relation beside the one of the user, for the same number, would contradict it."""
    p = dig.accepted(fase="2")
    dig.sql("UPDATE us_table SET rapporti = :r WHERE us = '12'", {"r": f"[['{word}', '1', '1', 'Scavo']]"})
    for created in (True, False):
        done = dig.write(p)
        assert done.created is created and dig.relations("12") == [[word, "1", "1", "Scavo"]]
        assert any("1.US12" in x and word in x for x in done.left_out)


def test_the_other_form_is_written_by_its_id(tmp_path, monkeypatch):
    """A form without its type, after one with a type and the same number: the relation is not of the first."""
    for empty in (None, ""):
        folder = tmp_path / repr(empty)
        folder.mkdir()
        dig = Excavation(folder, (("1", "12", "USM", "Muro", "Muro", "1", "1", ""), ("1", "12", "US", "Strato", "Strato", "1", "1", "")))
        dig.sql("UPDATE us_table SET unita_tipo = :t WHERE unita_tipo = 'US'", {"t": empty})
        dig.export()
        done = dig.write(dig.accepted(fase="2"))
        assert done.created and dig.relations("12", "USM") == []
        [other] = [r for r in dig.pa.stratigraphic_units("Scavo", "1", "12") if not r["unita_tipo"]]
        assert ast.literal_eval(other["rapporti"]) == [["<", "1", "1", "Scavo"]]


def test_a_form_changed_meanwhile_is_left_alone(dig, monkeypatch):
    p, create = dig.accepted(fase="2"), dig.pa.create_us

    def meanwhile(*a, **k):
        dig.sql("UPDATE us_table SET unita_tipo = 'USM' WHERE us = '12'")
        return create(*a, **k)

    monkeypatch.setattr(dig.pa, "create_us", meanwhile)
    done = dig.write(p)
    assert done.created and dig.relations("12", "USM") == [] and any("1.US12" in x for x in done.left_out)


@pytest.mark.parametrize("why, words", [("database is locked", "bloccato"), ("attempt to write a readonly database", "sola lettura"),
                                        ("server closed the connection unexpectedly", "connessione"), ("boh", "OperationalError")])
@pytest.mark.parametrize("what", ["stratigraphic_units", "site_exists", "create_us"])
def test_a_database_that_fails_is_said_plainly(dig, monkeypatch, what, why, words):
    p = dig.accepted()
    monkeypatch.setattr(dig.pa, what, _broken(why))
    with pytest.raises(ReconError, match=words) as said:
        dig.write(p)
    assert "qualcuno" not in str(said.value) and "UPDATE" not in str(said.value)


def test_what_pyarchinit_cannot_say_stays_in_the_matrix(dig):
    """The em.json written from the forms has no relation of the same time, nor the document of the request."""
    p = dig.accepted()
    before = dig.matrix
    us12 = before.named("1.US12").id
    dig.write(p)
    dig.export()
    after = dig.matrix
    assert after.aliases == {p.node_id: p.node_id}
    facts = [(e.edge_type, {e.source, e.target}) for e in after.edges if p.node_id in (e.source, e.target)]
    assert facts == [("has_same_time", {p.node_id, us12})]
    assert after.documents[p.node_id]["data"]["request"] == before.documents[p.node_id]["data"]["request"] == "Alza il muro fino a 3 m"
    assert after.unit(p.node_id).epoch.name == "Fase 1"
    # and goes away with the hypothesis
    assert recon.withdraw(p.node_id, dig.folders, after).id == p.node_id
    assert not [e for e in dig.matrix.edges if p.node_id in (e.source, e.target)] and p.node_id not in dig.matrix.documents


def test_the_emjson_decides_the_order(dig):
    """What its owner has written since: the unit came later, and in another phase."""
    p = dig.accepted()
    dig.write(p)
    dig.sql("UPDATE us_table SET rapporti = :r, fase_iniziale = '2' WHERE us = '1'", {"r": "[['Copre', '12', '1', 'Scavo']]"})
    dig.export()
    matrix = dig.matrix
    assert [e.edge_type for e in matrix.edges if p.node_id in (e.source, e.target)] == ["overlies"]
    assert matrix.unit(p.node_id).epoch.name == "Fase 2"
    dig.sql("UPDATE us_table SET rapporti = '', fase_iniziale = '' , periodo_iniziale = '' WHERE us = '1'")
    dig.export()
    assert dig.matrix.unit(p.node_id).epoch.name == "Fase 1"  # none there: the one of the hypothesis


def test_a_relation_pyarchinit_has_not_stays_unless_it_is_the_other_way(dig):
    p = dig.accepted(fase="2")
    dig.write(p)
    dig.sql("UPDATE us_table SET rapporti = ''")
    dig.export()
    us12 = dig.matrix.named("1.US12").id
    assert ("is_after", p.node_id, us12) in {(e.edge_type, e.source, e.target) for e in dig.matrix.edges}
    dig.sql("UPDATE us_table SET rapporti = :r WHERE us = '12'", {"r": "[['Copre', '1', '1', 'Scavo']]"})
    dig.export()
    assert [e.edge_type for e in dig.matrix.edges if p.node_id in (e.source, e.target)] == ["overlies"]


def test_a_site_known_by_the_name_of_the_graph_only(dig):
    doc = json.loads(dig.path.read_text(encoding="utf-8"))
    for n in doc["graphs"]["Scavo"]["nodes"]:
        n["data"].pop("sito", None)
        if n["name"] == "1.US12":
            n["data"].pop("node_uuid", None)
            n["data"]["us"], n["name"] = "412", "1.US412"
    doc["graphs"]["Scavo"]["nodes"] = [{**n, "id": "altro"} if n["name"] == "1.US412" else n for n in doc["graphs"]["Scavo"]["nodes"]]
    doc["graphs"]["Scavo"]["edges"] = []
    dig.path.write_text(json.dumps(doc), encoding="utf-8")
    done = dig.write(dig.accepted(completes=("1.US412",)))
    assert len(done.warnings) == 1 and "Scavo" in done.warnings[0] and done.warnings[0] in done.text()
    assert not dig.write(dig.accepted(completes=("1.US13",), fase="2")).warnings


def test_the_words_are_the_inverse_of_those_read():
    from pyarchinit_photogrammetry.archaeo.stratigraphy import RELATION_EDGES

    for edge, word in recon_back.words().items():
        assert RELATION_EDGES[word.lower()][1] == edge and RELATION_EDGES[word.lower()][2] is not True
    assert recon_back.words()["is_after"] == ">" and "has_same_time" not in recon_back.words()


def test_a_database_is_known_without_its_credentials(tmp_path):
    from types import SimpleNamespace

    from sqlalchemy.engine import make_url

    def said(url):
        url = make_url(url)
        return recon_back.database(SimpleNamespace(db=SimpleNamespace(engine=SimpleNamespace(url=url), is_postgres=url.drivername.startswith("postgres"),
                                                                      sqlite_path=Path(url.database) if url.drivername == "sqlite" else None)))

    one = said("postgresql://mario:segreta@Scavi.esempio.it/tell")
    assert one["name"] == "tell" and not any(x in json.dumps(one).lower() for x in ("mario", "segreta", "esempio"))
    assert said("postgresql+psycopg://anna:altra@scavi.esempio.it:5432/tell?sslmode=require") == one  # the same, another user
    assert said("postgresql://mario:segreta@scavi.esempio.it/tell2") != one != said("postgresql://mario:segreta@altro.it/tell")
    file = said(f"sqlite:///{tmp_path}/scavo.sqlite")
    assert file["name"] == "scavo.sqlite" and str(tmp_path) not in json.dumps(file) and file == said(f"sqlite:///{tmp_path}/x/../scavo.sqlite")
    assert file["id"] != said(f"sqlite:///{tmp_path}/copia/scavo.sqlite")["id"]
    # two files of one name are told by their folders, never by who has them
    assert said("sqlite:////scavi/2025/db/scavo.sqlite")["folder"] == "2025/db" and "folder" not in one
    home = Path.home()
    assert said(f"sqlite:///{home}/tell/scavo.sqlite")["folder"] == "~/tell" and said(f"sqlite:///{home}/scavo.sqlite")["folder"] == "~"
    assert recon_back.database(None) == {} and recon_back.database(SimpleNamespace()) == {}


def test_whether_a_form_is_there(tmp_path):
    dig = Excavation(tmp_path)
    p = dig.accepted()
    assert recon_back.form_there({p.node_id}, "Scavo", dig.pa) is False
    recon_back.to_pyarchinit(p, dig.pa, "Scavo", dig.matrix, dig.folders)
    assert recon_back.form_there({p.node_id}, "Scavo", dig.pa) is True and recon_back.form_there({p.node_id}, "Altro", dig.pa) is False
    dig.sql("DELETE FROM us_table WHERE unita_tipo = 'USVs'")
    assert recon_back.form_there({p.node_id}, "Scavo", dig.pa) is False
    dig.sql("DROP TABLE us_table")
    assert recon_back.form_there({p.node_id}, "Scavo", dig.pa) is None  # not known


def test_a_session_that_only_exports_still_delivers(work):
    """Who stands in for the live session with ``export`` alone (the tests on a real Blender do): the file arrives, and what the ledger
    says of how the solids were raised stays as it was."""
    p = work.accepted("Muro")
    sent = deliver(p, SimpleNamespace(folders=work.folders, export=work.session.export))
    assert sent.exists() and Ledger(work.folders).get(p.id).state == "accepted"
