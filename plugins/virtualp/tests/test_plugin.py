"""The plugin in the program (a stand-in for its window) and on the command line."""
import json
import urllib.request
from types import SimpleNamespace

import pytest
import trimesh
from ppg_virtualp import VirtualPPlugin
from pyarchinit_photogrammetry.core.document import Document
from pyarchinit_photogrammetry.plugins.api import Context


def project(folder, proxies=True):
    doc = Document()
    chunk = doc.chunk or doc.add_chunk("rilievo")
    doc.save(folder / "torre.ppg")
    if proxies:
        (chunk.data_dir / "proxies").mkdir(parents=True, exist_ok=True)
        trimesh.creation.box(extents=(1, 1, 1)).export(chunk.data_dir / "proxies" / "p.ply")
        chunk.meta["proxies"] = [{"name": "1.US1", "us": "1", "area": "1", "tipo": "US", "file": "proxies/p.ply"}]
        doc.save()
    return doc


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The plugin with a window that runs the tasks at once; what it opens and what it says are kept."""
    opened, said = [], []
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setattr("pyarchinit_photogrammetry.gui.dialogs.message", lambda w, kind, title, text: said.append(text))
    window = SimpleNamespace(pa=None, run_task=lambda title, fn, done, **kw: done(fn(lambda *a: None)))
    context = Context("virtualp", tmp_path / "dati", window=window)
    state = SimpleNamespace(document=None)
    monkeypatch.setattr(Context, "app", property(lambda self: state))
    plugin = VirtualPPlugin()
    plugin.activate(context)
    yield SimpleNamespace(plugin=plugin, context=context, state=state, opened=opened, said=said, tmp=tmp_path)
    plugin.deactivate()


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()


def test_actions_are_there(world):
    assert [a.title for a in world.context.contributions.actions] == ["Presenta in VirtualP", "Apri l'esempio", "Scarica la voce (47 MB)"]
    assert "virtualp" in world.context.contributions.commands


def test_without_project_says_so(world):
    world.plugin.present()
    world.state.document = Document()
    world.plugin.present()
    assert len(world.said) == 2 and not world.opened


def test_without_units_says_how_to_make_them(world):
    world.state.document = project(world.tmp, proxies=False)
    world.plugin.present()
    assert "Proxy US" in world.said[0] and not world.opened


def test_second_present_reuses_the_server(world):
    world.state.document = project(world.tmp)
    world.plugin.present()
    world.plugin.present()
    assert world.opened[0] == world.opened[1] and world.opened[0].split("#")[0].endswith("/costruttore.html?p=torre")
    base = world.opened[0].split("/costruttore")[0]
    assert json.loads(get(f"{base}/api/presentazioni/torre"))["scene"][0]["parti"] == ["1.US1"]
    assert b"<html" in get(world.opened[0]).lower()


def test_other_project_closes_the_old_server(world):
    (world.tmp / "a").mkdir(), (world.tmp / "b").mkdir()
    world.state.document = project(world.tmp / "a")
    world.plugin.present()
    old = world.opened[0]
    world.state.document = project(world.tmp / "b")
    world.plugin.present()
    with pytest.raises(OSError):
        get(old)
    assert get(world.opened[1])


def test_the_example(world):
    world.plugin.open_example()
    base = world.opened[0].split("/costruttore")[0]
    scenes = json.loads(get(f"{base}/api/presentazioni/esempio"))["scene"]
    assert [s["tipo"] for s in scenes] == ["modello", "pianta"]
    assert get(f"{base}/presentazioni/esempio/{scenes[0]['progetto']}/em.json")
    files = {m["file"] for s in scenes for found in s["media"].values() for m in found}
    assert {f.rsplit(".", 1)[1] for f in files} == {"jpg", "mp4", "pdf"} and all(get(f"{base}/presentazioni/esempio/{f}") for f in files)


def test_command_line(world, capsys):
    project(world.tmp)
    command = world.context.contributions.commands["virtualp"].function
    assert command(str(world.tmp / "torre.ppg"), "--no-open") == 0
    assert list(world.tmp.rglob("virtualp/torre/presentazione.json")) and not world.opened
    (world.tmp / "vuoto").mkdir()
    project(world.tmp / "vuoto", proxies=False)
    assert command(str(world.tmp / "vuoto" / "torre.ppg"), "--no-open") == 2
