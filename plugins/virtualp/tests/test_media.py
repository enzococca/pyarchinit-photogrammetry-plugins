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
    model = root / pid / "modelli" / "progetto"
    nodes = {n["name"]: n for n in json.loads((model / "em.json").read_text())["graphs"]["progetto"]["nodes"]}
    media, = nodes["1.US1"]["data"]["media"]
    assert media["titolo"] == "Il crollo visto da nord" and not notes
    assert max(Image.open(model / media["file"]).size) <= 1200
    assert "media" not in nodes["1.US3"]["data"]
