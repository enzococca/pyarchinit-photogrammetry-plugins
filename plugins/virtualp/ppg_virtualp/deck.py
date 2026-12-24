"""The presentation of a chunk in ``<root>/<id>/``. The program owns the model scene (its parts and its title);
VirtualP's builder owns the rest - style, background, position, other scenes - which is kept when it is written again."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .parts import write_parts
from .records import em_document
from .server import id_from_title

MODEL = "modelli/progetto"
PHOTO_SIDE = 1200


class NothingToShow(ValueError):
    """The chunk has no volume of a unit to show."""


def _bring_media(document: dict, folder: Path, notes: list[str]) -> None:
    """The photographs of the units as small JPEGs in ``folder/media``; what is not an image stays out."""
    from PIL import Image, ImageOps

    n = 0
    for node in document["graphs"][document["active_graph_id"]]["nodes"]:
        kept = []
        for media in node["data"].get("media", []):
            try:
                with Image.open(media["file"]) as source:
                    image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
                n += 1
                (folder / "media").mkdir(exist_ok=True)
                image.save(folder / "media" / f"{n}.jpg", quality=85)  # a new file: no metadata of the camera
                kept.append({**media, "file": f"media/{n}.jpg"})
            except (OSError, ValueError) as exc:
                notes.append(f"{node['name']}: {Path(media['file']).name} ({exc.__class__.__name__})")
        if kept:
            node["data"]["media"] = kept
        else:
            node["data"].pop("media", None)


def generate(chunk, root: Path, title: str, pa=None, sito: str | None = None) -> tuple[str, list[str]]:
    """Write (or write again) the presentation ``title``; its id and what was left out."""
    root, notes = Path(root), []
    pid = id_from_title(title)
    folder = root / pid
    build = folder / (MODEL + ".nuovo")
    shutil.rmtree(build, ignore_errors=True)
    parts = write_parts(chunk, build, notes)
    if not parts:
        raise NothingToShow(notes[0] if notes else chunk.label)
    try:
        document = em_document(title, parts, pa, sito)
    except Exception as exc:  # noqa: BLE001 - the database does not answer: the model goes without its forms
        notes.append(f"PyArchInit: {exc}")
        document = em_document(title, parts)
    _bring_media(document, build, notes)
    (build / "em.json").write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
    model = folder / MODEL
    shutil.rmtree(model, ignore_errors=True)
    build.rename(model)

    file = folder / "presentazione.json"
    try:
        deck = json.loads(file.read_text(encoding="utf-8"))
        scenes = list(deck["scene"])
    except (OSError, ValueError, KeyError, TypeError):
        deck, scenes = {}, []
    mine = next((s for s in scenes if s.get("generata")), None)
    if mine is None:
        mine = {"posto": "sinistra", "schede": {}}
        scenes.append(mine)
    mine.update(tipo="modello", titolo=title, progetto=MODEL, parti=[p["stem"] for p in parts], generata=True)
    deck.update(titolo=title, scene=scenes)
    file.write_text(json.dumps(deck, indent=1, ensure_ascii=False), encoding="utf-8")
    return pid, notes
