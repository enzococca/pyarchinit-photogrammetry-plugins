"""*Salva immagine...*: the view of Blender asked for through files beside the manifest, the caption written in the picture, what the
file says and never says; with a real Blender that has a window, the picture of its view."""
from __future__ import annotations

import json
import threading
import time
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest
import walls
from studio import NO_BLENDER, Studio, blender_program, isolate
from test_recon import accepted, given, site

from ppg_blender_em import emjson, recon, recon_ask, recon_aspect, recon_picture, scene
from ppg_blender_em.recon_guard import Refused

DAY = date(2026, 12, 17)


@pytest.fixture(autouse=True, scope="module")
def _letters():
    """Qt draws words only where there is an application."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


EXE = blender_program()


def seen(*names, proposal=None, dressed=False, **more) -> list[dict]:
    return [{"name": n, "proposal": proposal, "node_id": None, "context": False, "dressed": dressed, **more} for n in names]


@pytest.fixture
def dig(tmp_path):
    """Two hypotheses: ``a`` pending, on USM 2; ``b`` accepted, 1.USVs1."""
    em = site(tmp_path, units=(("1", "USM", "2"), ("1", "US", "13")))
    folders = scene.project_folders(emjson=em)
    a = recon.propose(given(name="Muro di Enzo", completes=[{"id": "n2", "name": "1.USM2"}], objects=["Muro"]), emjson.load(em), folders,
                      request="Alza il muro che ha disegnato Enzo")["id"]
    node = accepted(em, folders, name="Casa della guardia", completes=[{"id": "n2", "name": "1.USM2"}], objects=["Casa"])
    rows = recon.Ledger(folders).all()
    b = next(p for p in rows if p.node_id == node)
    return SimpleNamespace(em=em, folders=folders, matrix=emjson.load(em), a=a, b=b.id, node=node, rows=rows, first=next(p.unit for p in rows if p.id == a), unit=b.unit, tmp=tmp_path)


def caption(dig, objects) -> list[str]:
    return recon_picture.caption(recon.Ledger(dig.folders).all(), objects, recon_aspect.aspect(dig.folders), dig.matrix, DAY)


# -- the caption -------------------------------------------------------------------------------------------------------------------

def test_the_caption_says_what_is_hypothetical_and_in_which_look(dig):
    assert caption(dig, seen("Casa", "Muro")) == ["Ricostruzione ipotetica", f"{dig.first}, {dig.unit}", "Aspetto: Ipotesi · 17/12/2026"]
    assert caption(dig, seen("Muro") + seen("Palma", context=True))[0] == "Ricostruzione ipotetica, con ambiente illustrativo"
    recon_aspect.set_aspect(dig.folders, "realistic")
    recon_aspect.set_look(dig.folders, dig.a, "earth")
    recon_aspect.set_look(dig.folders, dig.b, "unit:n2")
    assert caption(dig, seen("Casa", "Muro", dressed=True))[2] == "Aspetto: Realistico (terra cruda, come 1.USM2) · 17/12/2026"
    half = caption(dig, seen("Casa", dressed=True) + seen("Muro"))
    assert half[2] == f"Aspetto: Realistico (come 1.USM2); Ipotesi per {dig.first} · 17/12/2026"
    assert caption(dig, seen("Casa", "Muro"))[2] == "Aspetto: Ipotesi · 17/12/2026"  # a view that shows no materials


def test_the_caption_knows_a_hypothesis_by_its_marks_and_by_its_proxy(dig):
    assert caption(dig, seen("Muro.001", proposal=dig.a))[1] == dig.first
    assert caption(dig, seen("USVs1", node_id=dig.node))[1] == dig.unit
    assert caption(dig, seen("Muro", proposal=dig.b))[1] == dig.unit  # another's, whatever its name


def test_the_caption_never_says_a_name_somebody_wrote(dig):
    """The names and the requests of the proposals are free text: a person may be in them."""
    said = " ".join(caption(dig, seen("Casa", "Muro")))
    assert "Enzo" not in said and "guardia" not in said


def test_one_without_a_name_of_the_matrix_is_said_by_what_it_completes(dig):
    p = SimpleNamespace(id="p", unit="", name="Muro di Enzo", objects=["o"], completes=[{"id": "n2", "name": "1.USM2"}], look="", node_id="", state="proposed")
    assert recon_picture.caption([p], seen("o"), "hypothesis", dig.matrix, DAY)[1] == "completamento di 1.USM2"


def test_other_shapes_in_sight_are_said(dig):
    """One that was refused and is still there, one that was built and never proposed: they are no unit of the caption."""
    mine = seen("Casa", "Muro", built=True) + seen("USVs1", node_id=dig.node, built=False)
    around = seen("Cubo", "US12", built=False) + seen("Palma", context=True, built=False) + seen("Palma 2", context=True, built=True)
    plain = f"{dig.first}, {dig.unit}"
    assert caption(dig, mine + around)[1] == plain
    assert caption(dig, mine + around + seen("Prova", built=True))[1] == plain + " e un'altra forma non proposta"
    more = seen("Prova", "Prova 2", built=True) + seen("Rifiutata", proposal="gone", built=True)
    assert caption(dig, mine + around + more)[1] == plain + " e altre 3 forme non proposte"
    assert caption(dig, around + more) == []


def test_many_units_are_cut_short(dig):
    rows = [SimpleNamespace(id=f"p{k}", unit=f"1.USVs{k}", objects=[f"o{k}"], completes=[], look="", chosen={}, node_id=f"x{k}", state="accepted", volume=1)
            for k in range(1, 31)]
    said = recon_picture.caption(rows, seen(*(f"o{k}" for k in range(1, 31))), "hypothesis", dig.matrix, DAY)[1]
    assert said.startswith("1.USVs1, 1.USVs2") and said.endswith("1.USVs12 e altre 18")


# -- the file ----------------------------------------------------------------------------------------------------------------------

def answering(folders, what, after=0.05, times=1):
    """Who stands for Blender: for each thing asked calls ``what(ask, folder)``, whose answer goes back."""
    def work():
        end, left = time.monotonic() + 20, times
        while left and time.monotonic() < end:
            for path in sorted((folders.base / recon_ask.FOLDER).glob("*.json")):
                asked = json.loads(path.read_text(encoding="utf-8"))
                time.sleep(after)
                path.unlink()
                out = path.with_suffix(".out")
                part = path.with_suffix(".part")
                part.write_text(json.dumps(what(asked, path)), encoding="utf-8")
                part.replace(out)
                left -= 1
            time.sleep(0.01)
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def picture(objects, size=(800, 500)):
    def what(asked, path):
        assert asked["what"] == "picture"
        w = asked["size"]
        x = np.full((round(w * size[1] / size[0]), w, 4), (90, 120, 150, 0), np.uint8)
        x[-40:, :, 0] = 250  # the top: the rows come from below
        np.save(path.with_suffix(".npy"), x)
        return {"objects": objects}
    return what


def test_the_picture_is_saved_with_its_caption_and_nothing_private(dig):
    from PySide6.QtGui import QImage

    for size in (1600, 3200):
        answering(dig.folders, picture(seen("Casa", "Muro")))
        path = dig.tmp / f"vista {size}.png"
        recon_picture.save(dig.folders, recon.Ledger(dig.folders).all(), dig.matrix, size, path, day=DAY)
        image = QImage(str(path))
        assert (image.width(), image.height()) == (size, size * 5 // 8) and image.pixelColor(size // 2, 5).red() == 250
        assert image.pixelColor(size // 2, size // 4).alpha() == 255 and image.pixelColor(size // 2, size // 4).green() == 120
        said = {k: image.text(k) for k in image.textKeys()}
        assert said["Title"] == "Ricostruzione ipotetica" and said["Description"].splitlines() == caption(dig, seen("Casa", "Muro"))
        foot = [image.pixelColor(x, image.height() - 8 * size // 1600 - 1) for x in range(2, size, 7)]
        assert all(c.green() < 115 for c in foot[:20]) and foot[-1].green() == 120  # a darker box behind the words only
        raw = path.read_bytes()
        assert str(dig.tmp).encode() not in raw and b"Enzo" not in raw and {c[1] for c in chunks(raw)} <= {b"IHDR", b"pHYs", b"tEXt", b"iTXt", b"zTXt", b"IDAT", b"IEND", b"sRGB", b"gAMA"}
        assert not (dig.folders.base / recon_ask.FOLDER).exists()


def chunks(raw: bytes):
    at = 8
    while at < len(raw):
        n = int.from_bytes(raw[at:at + 4], "big")
        yield n, raw[at + 4:at + 8]
        at += 12 + n


def test_the_words_are_readable_in_the_band(dig):
    """White on dark, and inside the picture, also when it is narrow and the units are many."""
    from PySide6.QtGui import QImage

    rows = [SimpleNamespace(id=f"p{k}", unit=f"1.USVs{1000 + k}", objects=[f"o{k}"], completes=[], look="", chosen={}, node_id="", state="accepted", volume=1) for k in range(12)]
    answering(dig.folders, picture(seen(*(f"o{k}" for k in range(12))), (500, 700)))
    path = dig.tmp / "stretta.png"
    recon_picture.save(dig.folders, rows, dig.matrix, 1600, path, day=DAY)
    image = QImage(str(path)).convertToFormat(QImage.Format.Format_Grayscale8)
    x = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()]
    words = np.argwhere(x > 225)
    words = words[words[:, 0] > 60]
    assert len(words) > 500 and words[:, 1].min() > 8 and words[:, 1].max() < image.width() - 8 and words[:, 0].max() < image.height() - 4


def test_a_file_that_is_there_is_not_written_over(dig):
    path = dig.tmp / "vista.png"
    path.write_bytes(b"mine")
    with pytest.raises(Refused, match="vista.png c'è già"):
        recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, path)
    assert path.read_bytes() == b"mine" and [p.name for p in dig.tmp.iterdir() if "vista" in p.name] == ["vista.png"]
    answering(dig.folders, picture(seen("Muro")))
    recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, path, over=True)
    assert path.read_bytes()[:4] == b"\x89PNG"


def test_a_file_made_while_blender_draws_is_not_written_over(dig):
    path = dig.tmp / "vista.png"

    def meanwhile(asked, at):
        path.write_bytes(b"mine")
        return picture(seen("Muro"))(asked, at)

    answering(dig.folders, meanwhile)
    with pytest.raises(Refused, match="vista.png c'è già"):
        recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, path)
    assert path.read_bytes() == b"mine" and [p.name for p in dig.tmp.iterdir() if "vista" in p.name] == ["vista.png"]


@pytest.mark.parametrize("there", [False, True])
def test_a_full_disk_leaves_no_broken_picture(dig, monkeypatch, there):
    """The system stops the writing after some bytes, as a disk that is full does."""
    resource = pytest.importorskip("resource")
    path, written = dig.tmp / "vista.png", recon_picture._written
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    if there:
        path.write_bytes(b"mine")

    def then_full(*a):
        data = written(*a)
        resource.setrlimit(resource.RLIMIT_FSIZE, (2000, hard))
        return data

    monkeypatch.setattr(recon_picture, "_written", then_full)
    answering(dig.folders, picture(seen("Muro")))
    try:
        with pytest.raises(Refused, match="non si è potuta scrivere"):
            recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, path, over=there)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    assert [p.name for p in dig.tmp.iterdir() if "vista" in p.name] == (["vista.png"] if there else [])
    assert not there or path.read_bytes() == b"mine"
    monkeypatch.setattr(recon_picture, "_written", written)
    answering(dig.folders, picture(seen("Muro")))
    recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, path, over=there)  # the next try is not told that it is there
    assert path.read_bytes()[:4] == b"\x89PNG"


def test_a_view_without_reconstructions_is_no_picture_of_one(dig):
    answering(dig.folders, picture(seen("Cubo", "Palma")))
    with pytest.raises(Refused, match="nessuna ricostruzione"):
        recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, dig.tmp / "no.png")
    assert not (dig.tmp / "no.png").exists()


def test_a_folder_that_cannot_be_written_is_said(dig):
    answering(dig.folders, picture(seen("Muro")))
    with pytest.raises(Refused, match="vista.png"):
        recon_picture.save(dig.folders, dig.rows, dig.matrix, 1600, dig.tmp / "non c'è" / "vista.png")


# -- asking ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("error, word", [("no_view", "vista 3D"), ("off", "Dal vivo"), ("RuntimeError: rotto", "rotto")])
def test_what_blender_cannot_do_is_said(dig, error, word):
    answering(dig.folders, lambda asked, path: {"error": error})
    with pytest.raises(Refused, match=word):
        recon_ask.ask(dig.folders, {"what": "picture", "size": 1600})
    assert not (dig.folders.base / recon_ask.FOLDER).exists()


def test_a_blender_that_does_not_answer_is_not_waited_for(dig):
    with pytest.raises(Refused, match="non ha risposto"):
        recon_ask.ask(dig.folders, {"what": "look"}, seconds=0.3)
    assert not (dig.folders.base / recon_ask.FOLDER).exists()

    def check():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        recon_ask.ask(dig.folders, {"what": "look"}, check)
    assert not (dig.folders.base / recon_ask.FOLDER).exists()


# -- in Blender --------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def studio(tmp_path, monkeypatch, request):
    if EXE is None:
        pytest.skip(NO_BLENDER)
    isolate(tmp_path, monkeypatch.setenv)
    em = site(tmp_path, units=(("1", "USM", "2"), ("1", "US", "13")))
    chunk = walls.flat(tmp_path, walls.masonry(4, 2, 0.005, jitter=0), 4, 2)
    chunk.meta["proxies"][0]["sito"] = "Prova"
    folders = scene.project_folders(emjson=em)
    scene.export_project(chunk, folders, emjson.load(em), survey=False)
    there = Studio(EXE, folders.base / scene.MANIFEST, tmp_path, window=request.param)
    yield SimpleNamespace(chunk=chunk, em=em, folders=folders, tmp=tmp_path, run=there.user)
    there.close()


AIM = """import mathutils
for w in bpy.context.window_manager.windows:
    for a in w.screen.areas:
        if a.type == "VIEW_3D":
            s = a.spaces.active; r = s.region_3d
            r.view_perspective = "PERSP"; r.view_rotation = mathutils.Euler((1.45, 0, .25)).to_quaternion(); r.view_location = (0, 0, 1.2); r.view_distance = 9
"""


@pytest.mark.blender
@pytest.mark.parametrize("studio", [True], indirect=True)
def test_the_view_of_a_real_blender(studio):
    """What is seen - of the assistant's too, not what is hidden or behind the viewer - and nothing of the view is left changed."""
    from PySide6.QtGui import QImage

    studio.run("make('Muro', (4, .6, 2.5), (0, 0, 1.25)); make('Altro', (1, 1, 1), (0, -60, 0)); make('Nascosto', (1, 1, 1), (2.6, 0, .5)).hide_set(True)\n" + AIM)
    for n in ("Muro", "Altro", "Nascosto"):
        recon.propose(given(completes=[{"id": "n2", "name": "1.USM2"}], objects=[n]), emjson.load(studio.em), studio.folders)
    state = "out = [[s.overlay.show_overlays, s.show_gizmo, s.shading.type, [round(x, 4) for x in s.region_3d.view_location]] for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type == 'VIEW_3D' for s in [a.spaces.active]]"
    before, rows = studio.run(state), lambda: recon.Ledger(studio.folders).all()
    recon_picture.save(studio.folders, rows(), emjson.load(studio.em), 1600, studio.tmp / "ipotesi.png")
    image = QImage(str(studio.tmp / "ipotesi.png"))
    assert max(image.width(), image.height()) == 1600 and studio.run(state) == before
    assert image.text("Description").splitlines()[1] == rows()[0].unit
    recon_aspect.set_aspect(studio.folders, "realistic")
    recon_aspect.update(studio.chunk, studio.folders, emjson.load(studio.em))
    assert recon_ask.ask(studio.folders, {"what": "look"})["on"] is True
    assert studio.run("out = [s.material.name for s in bpy.data.objects['Muro'].material_slots]") == ["PPG aspetto Come 1.USM2"]
    recon_picture.save(studio.folders, rows(), emjson.load(studio.em), 3200, studio.tmp / "realistico.png")
    second = QImage(str(studio.tmp / "realistico.png"))
    assert max(second.width(), second.height()) == 3200 and "Realistico (come 1.USM2)" in second.text("Description")
    a, b = (np.array([x.pixelColor(int(x.width() * u), int(x.height() * .5)).getRgb()[:3] for u in np.linspace(.4, .6, 60)], float) for x in (image, second))
    assert b.std(0).max() > 2 * a.std(0).max() and b.mean() > 40  # stones, and lit
    if keep := __import__("os").environ.get("PPG_TEST_KEEP"):
        for f in ("ipotesi.png", "realistico.png"):
            (studio.tmp / f).replace(f"{keep}/{f}")
    studio.run("live['STATE']['live'] = False")
    with pytest.raises(Refused, match="Dal vivo"):
        recon_ask.ask(studio.folders, {"what": "look"})


@pytest.mark.blender
@pytest.mark.parametrize("studio", [False], indirect=True)
def test_a_blender_without_a_view_says_so(studio):
    out = []

    def asking():
        try:
            recon_ask.ask(studio.folders, {"what": "picture", "size": 1600})
        except Refused as exc:
            out.append(str(exc))

    thread = threading.Thread(target=asking)
    thread.start()
    while thread.is_alive():
        studio.run("pass")
    assert "vista 3D" in out[0]
