"""The small defects found by the review."""
import http.client
import json
import shutil
from types import SimpleNamespace

import pytest
import trimesh
from ppg_virtualp import EXAMPLE
from ppg_virtualp.deck import NothingToShow, generate
from ppg_virtualp.parts import write_parts
from ppg_virtualp.server import id_from_title, serve
from PySide6.QtCore import QObject, Signal
from pyarchinit_photogrammetry.core.document import Document
from pyarchinit_photogrammetry.io import site_reconstructions
from pyarchinit_photogrammetry.pyarchinit import PyArchInit
from pyarchinit_photogrammetry.pyarchinit.demo_db import DEMO_SITE, create_demo_database
from test_parts import chunk_with
from test_plugin import get, project, world  # noqa: F401
from test_server import ask, server  # noqa: F401


def read(root, pid):
    return json.loads((root / pid / "presentazione.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["immagini/c:x.png", "immagini/CON.png", "immagini/nul.jpg", "immagini/x.png.",
                                  "immagini/a%3Astream.png"])
def test_names_windows_would_read_otherwise_are_refused(server, name):  # noqa: F811
    ask(server, "POST", "/api/presentazioni", {"titolo": "p"})
    assert ask(server, "PUT", f"/api/presentazioni/p/{name}", b"x")[0] == 400


def test_reserved_names_are_not_used_for_folders_or_parts(tmp_path):
    assert id_from_title("CON") != "con" and id_from_title("nul") != "nul"
    parts = write_parts(chunk_with(tmp_path, ("aux", "1", "US")), tmp_path / "out", [])
    assert parts[0]["stem"].lower() != "aux"


def test_the_name_of_a_part_does_not_depend_on_the_order(tmp_path):
    a, b = ("US 1", "1", "US"), ("US_1", "2", "US")
    one = write_parts(chunk_with(tmp_path / "a", a, b), tmp_path / "1", [])
    two = write_parts(chunk_with(tmp_path / "b", b, a), tmp_path / "2", [])
    assert {p["entry"]["us"]: p["stem"] for p in one} == {p["entry"]["us"]: p["stem"] for p in two}


def test_an_upload_without_length_is_not_an_empty_file(server):  # noqa: F811
    ask(server, "POST", "/api/presentazioni", {"titolo": "p"})
    c = http.client.HTTPConnection("127.0.0.1", int(server.url.rsplit(":", 1)[1]), timeout=10)
    c.putrequest("PUT", "/api/presentazioni/p/immagini/x.png")
    c.putheader("X-VirtualP", "1")
    c.putheader("Transfer-Encoding", "chunked")
    c.endheaders()
    c.send(b"3\r\nabc\r\n0\r\n\r\n")
    assert c.getresponse().status == 411
    assert not list((server.presentations / "p").rglob("x.png"))


def test_the_titles_given_in_the_builder_stay(tmp_path):
    chunk, root = chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path / "virtualp"
    pid, _ = generate(chunk, root, "torre")
    deck = read(root, pid)
    deck["titolo"], deck["scene"][0]["titolo"] = "La mia torre", "Il livello di crollo"
    (root / pid / "presentazione.json").write_text(json.dumps(deck))
    generate(chunk, root, "torre")
    assert (read(root, pid)["titolo"], read(root, pid)["scene"][0]["titolo"]) == ("La mia torre", "Il livello di crollo")


def test_one_bad_unit_does_not_stop_the_others(tmp_path, monkeypatch):
    chunk = chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US"))
    look = lambda c, entry: {"model": tmp_path / "proxies" / "p0.ply", "origin": [0, 0, 0]} if entry["us"] == "1" else None
    monkeypatch.setattr(site_reconstructions, "look_of", look)
    monkeypatch.setattr(site_reconstructions, "_look_mesh", lambda data, origin: (trimesh.creation.box(), None))

    def broken(*a):
        raise ValueError("not a GLB")

    monkeypatch.setattr(site_reconstructions, "repack_glb", broken)
    notes = []
    assert [p["stem"] for p in write_parts(chunk, tmp_path / "out", notes)] == ["1.US2"]
    assert len(notes) == 1 and "not a GLB" in notes[0]


def test_unreadable_volumes_are_said(world):  # noqa: F811
    world.state.document = doc = project(world.tmp)
    (doc.chunk.data_dir / "proxies" / "p.ply").write_bytes(b"broken")
    world.plugin.present()
    assert "1.US1" in world.said[0] and not world.opened
    pytest.raises(NothingToShow, generate, doc.chunk, world.tmp / "v", "x")


def test_the_database_is_asked_for_the_photos_once(tmp_path, monkeypatch):
    pa = PyArchInit.connect(config_path=create_demo_database(tmp_path / "home", demo_content=False))
    calls, real = [], PyArchInit.media_rows
    monkeypatch.setattr(PyArchInit, "media_rows", lambda self, ids, *a: calls.append(list(ids)) or real(self, ids, *a))
    generate(chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US")), tmp_path / "virtualp", "x", pa, DEMO_SITE)
    assert len(calls) == 1 and len(calls[0]) == 2


def test_command_line_reads_the_forms_of_the_site(world, monkeypatch):  # noqa: F811
    pa = PyArchInit.connect(config_path=create_demo_database(world.tmp / "home", demo_content=False))
    monkeypatch.setattr(PyArchInit, "connect", classmethod(lambda cls, *a, **k: pa))
    doc = project(world.tmp)
    doc.meta["sito"] = DEMO_SITE
    doc.save()
    assert world.context.contributions.commands["virtualp"].function(str(world.tmp / "torre.ppg"), "--no-open") == 0
    em, = world.tmp.rglob("em.json")
    nodes = json.loads(em.read_text())["graphs"]["progetto"]["nodes"]
    assert nodes[0]["data"]["definizione"]


class Window(QObject):
    refreshed = Signal()


def test_another_project_stops_the_server(world):  # noqa: F811
    window = Window()
    window.pa, window.run_task = None, lambda title, fn, done, **kw: done(fn(lambda *a: None))
    world.plugin.deactivate()
    world.context.window = window
    world.plugin.activate(world.context)
    (world.tmp / "a").mkdir(), (world.tmp / "b").mkdir()
    world.state.document = project(world.tmp / "a")
    world.plugin.present()
    window.refreshed.emit()  # a step done on the same project: it stays
    assert get(world.opened[0])
    world.state.document = project(world.tmp / "b")
    window.refreshed.emit()
    assert world.plugin.server is None


def test_the_example_is_updated_unless_it_was_changed(world, tmp_path, monkeypatch):  # noqa: F811
    import ppg_virtualp

    shipped = tmp_path / "shipped"
    shutil.copytree(EXAMPLE, shipped)
    monkeypatch.setattr(ppg_virtualp, "EXAMPLE", shipped)
    copy = world.context.data_dir / "esempio" / "esempio" / "presentazione.json"

    def publish(title):
        deck = json.loads((shipped / "presentazione.json").read_text())
        (shipped / "presentazione.json").write_text(json.dumps({**deck, "titolo": title}))
        world.plugin.open_example()
        return json.loads(copy.read_text())["titolo"]

    world.plugin.open_example()
    assert publish("Nuova") == "Nuova"
    copy.write_text(json.dumps({"titolo": "Mia", "scene": []}))
    assert publish("Ancora più nuova") == "Mia"


def test_the_view_cache_of_the_program_is_not_touched(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.engine import texturing
    from test_survey import with_model

    chunk = with_model(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path)
    chunk.products["model_textured"] = "model.ply"
    asked = []
    monkeypatch.setattr(texturing, "texture_pages", lambda c: [tmp_path / "page.png"])
    monkeypatch.setattr(texturing, "display_texture", lambda c, uv, n, *a: asked.append(c.data_dir) or (None, uv))
    from ppg_virtualp.parts import write_parts as write
    from pyarchinit_photogrammetry.io import mesh_ply

    real = mesh_ply.read_mesh

    def textured(path):
        import numpy as np

        mesh = real(path)
        mesh.texcoords = np.zeros((len(mesh.faces), 6))
        return mesh

    monkeypatch.setattr(mesh_ply, "read_mesh", textured)
    Image = pytest.importorskip("PIL.Image")
    Image.new("RGB", (8, 8)).save(tmp_path / "page.png")
    write(chunk, tmp_path / "out", [], cache=tmp_path / "cache")
    assert asked and asked[0] == tmp_path / "cache"
