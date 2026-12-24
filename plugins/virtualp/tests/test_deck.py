"""The presentation of a project: written, and written again without losing what was done in VirtualP."""
import json

import pytest
from ppg_virtualp.deck import NothingToShow, generate
from test_parts import chunk_with


def read(root, pid):
    return json.loads((root / pid / "presentazione.json").read_text(encoding="utf-8"))


def test_generates(tmp_path):
    root = tmp_path / "virtualp"
    pid, notes = generate(chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US")), root, "Torre è")
    scene, = read(root, pid)["scene"]
    assert pid == "torre-e" and not notes and read(root, pid)["titolo"] == "Torre è"
    assert scene == {"tipo": "modello", "titolo": "Torre è", "progetto": "modelli/progetto", "parti": ["1.US1", "1.US2"],
                     "posto": "sinistra", "schede": {}, "generata": True}
    assert (root / pid / "modelli" / "progetto" / "em.json").is_file()
    assert len(list((root / pid / "modelli" / "progetto" / "EM" / "proxies").glob("*.glb"))) == 2


def test_nothing_to_show(tmp_path):
    with pytest.raises(NothingToShow):
        generate(chunk_with(tmp_path), tmp_path / "virtualp", "x")
    assert not (tmp_path / "virtualp").exists()


def test_retouches_survive(tmp_path):
    root = tmp_path / "virtualp"
    chunk = chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US"))
    pid, _ = generate(chunk, root, "Torre")
    data = read(root, pid)
    data.update(stile="ologramma", sfondo="spazio")
    data["scene"][0].update(posto="destra", schede={"1.US1": {"definizione": "Mia"}})
    data["scene"].insert(0, {"tipo": "schermate", "titolo": "Intro", "schermate": []})
    (root / pid / "presentazione.json").write_text(json.dumps(data), encoding="utf-8")
    chunk.meta["proxies"].pop()
    again, _ = generate(chunk, root, "Torre")
    new = read(root, again)
    assert again == pid and new["stile"] == "ologramma" and new["sfondo"] == "spazio"
    assert [s["tipo"] for s in new["scene"]] == ["schermate", "modello"]
    assert new["scene"][1]["posto"] == "destra" and new["scene"][1]["parti"] == ["1.US1"]
    assert new["scene"][1]["schede"] == {"1.US1": {"definizione": "Mia"}}
    assert [f.stem for f in (root / pid / "modelli" / "progetto" / "EM" / "proxies").glob("*.glb")] == ["1.US1"]


def test_missing_file_is_noted(tmp_path):
    chunk = chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US2", "2", "US"))
    (tmp_path / "proxies" / "p0.ply").unlink()
    _, notes = generate(chunk, tmp_path / "virtualp", "x")
    assert len(notes) == 1 and "1.US1" in notes[0]
