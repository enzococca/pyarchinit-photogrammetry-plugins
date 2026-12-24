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


def test_two_chunks_have_two_presentations(tmp_path):
    root = tmp_path / "virtualp"
    first, second = chunk_with(tmp_path / "a", ("1.US1", "1", "US")), chunk_with(tmp_path / "b", ("1.US2", "2", "US"))
    first.key, first.label, second.key, second.label = 1, "2023", 2, "2024"
    a, _ = generate(first, root, "torre")
    b, _ = generate(second, root, "torre")
    assert a == "torre" and b == "torre-2024"
    assert generate(first, root, "torre")[0] == a and generate(second, root, "torre")[0] == b
    assert read(root, a)["scene"][0]["parti"] == ["1.US1"] and read(root, b)["scene"][0]["parti"] == ["1.US2"]


def test_the_survey_is_baked_once_with_progress(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.core.progress import as_progress
    from pyarchinit_photogrammetry.engine import normalmap
    from test_survey import with_model

    chunk = with_model(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path)
    steps = []
    generate(chunk, tmp_path / "virtualp", "x", progress=as_progress(lambda f, m="": steps.append(f)))
    assert len(steps) > 3 and steps == sorted(steps)
    monkeypatch.setattr(normalmap, "bake_maps", lambda *a, **k: pytest.fail("baked again"))
    pid, notes = generate(chunk, tmp_path / "virtualp", "x")
    assert not notes and (tmp_path / "virtualp" / pid / "modelli" / "progetto" / "EM" / "proxies" / "rilievo.glb").is_file()


def test_a_cancel_stops_the_work(tmp_path):
    from pyarchinit_photogrammetry.core.progress import Cancelled, as_progress
    from test_survey import with_model

    progress = as_progress(None)
    progress.cancel()
    with pytest.raises(Cancelled):
        generate(with_model(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path), tmp_path / "virtualp", "x",
                 progress=progress)
