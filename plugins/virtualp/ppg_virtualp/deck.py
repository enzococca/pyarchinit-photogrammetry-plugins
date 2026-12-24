"""The presentation of a chunk in ``<root>/<id>/``. The program owns the model scene (its parts and its title);
VirtualP's builder owns the rest - style, background, position, other scenes - which is kept when it is written again."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from pyarchinit_photogrammetry.core.progress import as_progress

from .parts import write_parts
from .records import em_document
from .server import id_from_title

MODEL = "modelli/progetto"
PHOTO_SIDE = 1200


class NothingToShow(ValueError):
    """The chunk has no volume of a unit to show; ``notes``: why those it has were left out."""

    def __init__(self, notes=()):
        self.notes = list(notes)
        super().__init__("\n".join(self.notes))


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
            except Exception as exc:  # noqa: BLE001 - whatever Pillow raises (a huge image too): a note, not a stop
                notes.append(f"{node['name']}: {Path(media['file']).name} ({exc.__class__.__name__})")
        if kept:
            node["data"]["media"] = kept
        else:
            node["data"].pop("media", None)


def _deck(folder: Path) -> tuple[dict, list]:
    try:
        deck = json.loads((folder / "presentazione.json").read_text(encoding="utf-8"))
        return deck, list(deck["scene"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}, []


def _place(root: Path, title: str, chunk) -> tuple[str, str]:
    """``(id, title)``: those of ``title``, unless that presentation belongs to another chunk of the project."""
    key, label = getattr(chunk, "key", None), getattr(chunk, "label", "")
    for name in (title, f"{title} {label}", f"{title} {label} {key}"):
        pid = id_from_title(name)
        owner = next((s.get("chunk") for s in _deck(root / pid)[1] if s.get("generata")), None)
        if owner is None or owner == key:
            break
    return pid, name


def generate(chunk, root: Path, title: str, pa=None, sito: str | None = None, progress=None) -> tuple[str, list[str]]:
    """Write (or write again) the presentation ``title``; its id and what was left out."""
    root, notes = Path(root), []
    progress = as_progress(progress)
    progress(0.0, "VirtualP")
    pid, title = _place(root, title, chunk)
    folder = root / pid
    build = folder / (MODEL + ".nuovo")
    shutil.rmtree(build, ignore_errors=True)
    parts = write_parts(chunk, build, notes, progress.sub(0.0, 0.85), folder / "cache")
    if not parts:
        raise NothingToShow(notes)
    try:
        document = em_document(title, parts, pa, sito)
    except Exception as exc:  # noqa: BLE001 - the database does not answer: the model goes without its forms
        notes.append(f"PyArchInit: {exc}")
        document = em_document(title, parts)
    progress(0.88, "VirtualP")
    _bring_media(document, build, notes)
    photos = {node["name"]: [{**m, "file": f"{MODEL}/{m['file']}"} for m in node["data"].pop("media")]
              for node in document["graphs"][document["active_graph_id"]]["nodes"] if node["data"].get("media")}
    (build / "em.json").write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
    model = folder / MODEL
    shutil.rmtree(model, ignore_errors=True)
    build.rename(model)

    file = folder / "presentazione.json"
    deck, scenes = _deck(folder)
    mine = next((s for s in scenes if s.get("generata")), None)
    if mine is None:
        mine = {"posto": "sinistra", "schede": {}}
        scenes.append(mine)
    mine.setdefault("titolo", title)  # as given in the builder, if it was
    mine.update(tipo="modello", progetto=MODEL, parti=[p["stem"] for p in parts], generata=True)
    if getattr(chunk, "key", None) is not None:
        mine["chunk"] = chunk.key
    media = {}  # what was attached by hand in the builder stays; the photographs of PyArchInit are these of now
    for name, found in (mine.get("media") or {}).items():
        media[name] = [m for m in found if not str(m.get("file", "")).startswith(f"{MODEL}/media/")]
    for name, found in photos.items():
        media[name] = found + media.get(name, [])
    mine["media"] = {name: found for name, found in media.items() if found}
    if not mine["media"]:
        del mine["media"]
    deck.setdefault("titolo", title)
    deck["scene"] = scenes
    new = folder / "presentazione.json.nuovo"
    new.write_text(json.dumps(deck, indent=1, ensure_ascii=False), encoding="utf-8")
    new.replace(file)
    progress(1.0, "VirtualP")
    return pid, notes
