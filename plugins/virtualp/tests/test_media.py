"""The photographs attached to a unit in PyArchInit, carried to its card."""
import json

from PIL import Image
from ppg_virtualp.deck import generate
from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit
from pyarchinit_photogrammetry.pyarchinit.demo_db import DEMO_SITE, create_demo_database
from pyarchinit_photogrammetry.pyarchinit.media import register_media
from test_parts import chunk_with


def test_the_photos_of_a_unit_go_to_its_card(tmp_path):
    pa = PyArchInit.connect(config_path=create_demo_database(tmp_path / "home", demo_content=False),
                            media_root=tmp_path / "media")
    photo = tmp_path / "foto dello scavo.png"
    Image.new("RGB", (3000, 2000), (20, 90, 40)).save(photo)
    register_media(pa.db, photo, descrizione="Il crollo visto da nord", links=[("US", pa.us_id(DEMO_SITE, "1", "1"))],
                   thumb_dir=str(tmp_path / "thumb"), resize_dir=str(tmp_path / "resize"))
    root = tmp_path / "virtualp"
    pid, notes = generate(chunk_with(tmp_path, ("1.US1", "1", "US"), ("1.US3", "3", "US")), root, "x", pa, DEMO_SITE)
    folder = root / pid
    scene, = json.loads((folder / "presentazione.json").read_text())["scene"]
    media, = scene["media"]["1.US1"]
    assert media["titolo"] == "Il crollo visto da nord" and not notes and "1.US3" not in scene["media"]
    assert media["file"].startswith("modelli/progetto/media/") and max(Image.open(folder / media["file"]).size) <= 1200


def units(tmp_path, *images, limit=None):
    """A project whose unit 1.US1 has ``images`` attached; the generated deck's scene, folder and notes."""
    pa = PyArchInit.connect(config_path=create_demo_database(tmp_path / "home", demo_content=False),
                            media_root=tmp_path / "media")
    for i, size in enumerate(images):
        photo = tmp_path / f"foto{i}.png"
        Image.new("1", size).save(photo)
        register_media(pa.db, photo, links=[("US", pa.us_id(DEMO_SITE, "1", "1"))], preview=Image.new("RGB", (10, 10)),
                       thumb_dir=str(tmp_path / "thumb"), resize_dir=str(tmp_path / "resize"))
    return pa


def test_four_photos_at_most_and_what_was_attached_by_hand_stays(tmp_path):
    pa = units(tmp_path, *[(20, 20)] * 6)
    chunk, root = chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path / "virtualp"
    pid, _ = generate(chunk, root, "x", pa, DEMO_SITE)
    file = root / pid / "presentazione.json"
    deck = json.loads(file.read_text())
    assert len(deck["scene"][0]["media"]["1.US1"]) == 4
    mine = {"file": "immagini/mia.pdf", "titolo": "Mia"}
    deck["scene"][0]["media"]["1.US1"].append(mine)
    file.write_text(json.dumps(deck))
    generate(chunk, root, "x", pa, DEMO_SITE)
    found = json.loads(file.read_text())["scene"][0]["media"]["1.US1"]
    assert len(found) == 5 and found[-1] == mine


def test_a_huge_photo_is_noted_not_fatal(tmp_path, monkeypatch):
    pa = units(tmp_path, (200, 200))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    pid, notes = generate(chunk_with(tmp_path, ("1.US1", "1", "US")), tmp_path / "virtualp", "x", pa, DEMO_SITE)
    assert len(notes) == 1 and "DecompressionBomb" in notes[0]
