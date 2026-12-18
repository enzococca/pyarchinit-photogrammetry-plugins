"""The two looks of the reconstructions, *Ipotesi* and *Realistico*: which is on and what each hypothesis is made of.

*Realistico* shows a hypothesis with the masonry of the remains (a tile of :mod:`.recon_tile`) or with a material of
:data:`PALETTE`. It is how they are shown in Blender and nothing else: it is said in ``recon.json`` and, for the live link, under
``looks`` in the manifest - never in the matrix, the volumes, the forms of PyArchInit, the IFC, the PLY of the proxies or their
measures: the picture the web site shows travels in its own files (``proxies/looks/``, :mod:`.site_look`). The materials are
made in Blender (``blender_look.py``).

* :func:`aspect` and :func:`set_aspect`: which of the two is on; *Ipotesi* until it is asked.
* :func:`choices`: what a hypothesis may be made of, ``unit:<id>`` for the masonry of a unit; :func:`look_of` the one it has - the
  user's (:func:`set_look`), else the masonry of the first unit it completes, else plaster, ground for a surface.
* :func:`set_context`: the materials of the objects of the context, which have them in both looks.
* :func:`update`: after any of these, the missing tiles and the manifest, for Blender to follow.
"""
from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import replace

import numpy as np

from .recon import ACCEPTED, _LOCK, Ledger, Proposal, ReconError, _write, live
from .scene import MANIFEST, WRITING, Folders, _replace, read_manifest
from .texts import t

log = logging.getLogger(__name__)

HYPOTHESIS, REALISTIC = "hypothesis", "realistic"
PALETTE = {"plaster": ("Intonaco", "Plaster"), "earth": ("Terra cruda", "Mud brick"), "wood": ("Legno", "Wood"),
           "palm": ("Foglie di palma", "Palm leaves"), "ground": ("Terreno", "Ground"), "water": ("Acqua", "Water")}
# How a hypothesis is told from the remains in *Realistico*, by default both: "a" as light as the masonry of the unit is seen to be on the
# model, sun and shade, and a step more; "b" a thin dark line where it meets the remains. Set to "a" or "b" for one only, or to "" for neither
# (then only the paleness of blender_look.PALE tells it).
APART = "ab"
STEP, PALER = 10.0, 0.75  # of "a": how much lighter than the remains, in L*, and how much of their saturation
WORN = 0.907  # what the wear of the material takes from its light (blender_look._masonry)
UNIT = "unit:"  # before the id of the unit whose masonry it is
COLOR = "#E69F00"  # of a hypothesis whose epoch has none


def _said(folders: Folders) -> dict:
    """What ``recon.json`` says of the looks: ``on``, ``context`` ``{object: look}``, ``chosen``, the objects of the context whose look,
    or none, the user chose, and ``tiles`` ``{unit: {file, of}}``."""
    doc = Ledger(folders)._doc().get("looks")
    doc = doc if isinstance(doc, dict) else {}
    return {"on": REALISTIC if doc.get("on") == REALISTIC else HYPOTHESIS,
            "chosen": [n for n in doc["chosen"] if isinstance(n, str)] if isinstance(doc.get("chosen"), list) else [],
            **{k: doc[k] if isinstance(doc.get(k), dict) else {} for k in ("context", "tiles")}}


def _say(folders: Folders, **what) -> None:
    ledger = Ledger(folders)
    with _LOCK:
        doc = ledger._doc()
        now = {**_said(folders), **what}
        if doc.get("looks") != now:
            doc["looks"] = now
            _write(ledger.path, doc)


def aspect(folders: Folders) -> str:
    return _said(folders)["on"]


def set_aspect(folders: Folders, on: str) -> None:
    if on not in (HYPOTHESIS, REALISTIC):
        raise ValueError(on)
    _say(folders, on=on)


def context(folders: Folders) -> dict[str, str]:
    """The materials of the objects of the context, by their name in Blender."""
    return _said(folders)["context"]


def told(folders: Folders) -> bool:
    """Whether the manifest says anything of the looks."""
    return bool((read_manifest(folders.base) or {}).get("looks"))


def set_context(folders: Folders, looks: dict[str, str | None], user: bool = True) -> Callable[[], None]:
    """The materials of objects of the context, by their name in Blender; None: no longer one of these. What the ``user`` chose, None
    too, the assistant does not change. Returns what takes it back."""
    for key in looks.values():
        if key is not None and key not in PALETTE:
            raise ValueError(key)
    with _LOCK:
        said = _said(folders)
        before, chosen = said["context"], {*said["chosen"]}
        looks = {n: k for n, k in looks.items() if user or n not in chosen}
        _context(folders, {**before, **looks}, chosen | ({*looks} if user else set()))

    def back() -> None:
        with _LOCK:
            now = _said(folders)
            _context(folders, {**now["context"], **{n: before.get(n) for n in looks}}, ({*now["chosen"]} - {*looks}) | (chosen & {*looks}))

    return back


def _context(folders: Folders, looks: dict[str, str | None], chosen: set[str]) -> None:
    _say(folders, context={n: k for n, k in sorted(looks.items()) if k}, chosen=sorted(chosen))


def chosen(folders: Folders) -> list[str]:
    """The objects of the context whose material, or none, the user chose."""
    return _said(folders)["chosen"]


def keep_context(folders: Folders, names) -> None:
    """Only the materials of ``names``: the others are gone, and their name may be given to another object."""
    with _LOCK:
        said, names = _said(folders), {*names}
        if ({*said["context"]} | {*said["chosen"]}) - names:
            _context(folders, {n: k for n, k in said["context"].items() if n in names}, {*said["chosen"]} & names)


def set_look(folders: Folders, proposal: str, key: str) -> None:
    """What a hypothesis is made of, as the user chose, also for what takes its place; "": as it comes."""
    if key and key not in PALETTE and not key.startswith(UNIT):
        raise ValueError(key)
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(proposal)
        if p is None:
            raise ReconError(t("L'ipotesi non c'è nel registro", "The hypothesis is not in the ledger"))
        ledger.save(replace(p, look=key, chosen={**{k: v for k, v in p.chosen.items() if k != "look"}, **({"look": key} if key else {})}))


def put_back(folders: Folders, before: Proposal) -> None:
    """The look ``before`` had, as it was: the user changed their mind."""
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(before.id)
        if p is not None:
            ledger.save(replace(p, look=before.look, chosen={**{k: v for k, v in p.chosen.items() if k != "look"},
                                                             **{k: v for k, v in before.chosen.items() if k == "look"}}))


def name_of(key: str, matrix) -> str:
    """A look as the user, and the assistant, read it: "Come 1.USM2", "Intonaco"."""
    if key.startswith(UNIT):
        unit = _unit(key, matrix)
        return t("Come {0}", "As {0}").format(unit.name if unit is not None else "?")
    return t(*PALETTE[key]) if key in PALETTE else key


def short(name: str) -> str:
    """The unit of "Come 1.USM2"."""
    return name.removeprefix(t("Come ", "As "))


def key_of(said: str, completes: list[dict]) -> str | None:
    """The look called so (:func:`name_of`, in either language, or its key); of the units only those of ``completes`` (those the
    hypothesis completes or rests on). None: there is none."""
    text = " ".join(said.split()).casefold()
    for key, names in PALETTE.items():
        if text in (key, *(n.casefold() for n in names)):
            return key
    for word in ("come ", "as ", UNIT):
        text = text.removeprefix(word)
    return next((UNIT + u["id"] for u in completes if text and text in (u["name"].casefold(), u["id"].casefold())), None)


def _unit(key: str, matrix):
    here = key[len(UNIT):]
    return matrix.unit(matrix.aliases.get(here, here)) if matrix is not None else None


def choices(chunk, proposal: Proposal, matrix, check=lambda: None) -> list[dict]:
    """What the hypothesis may be made of: ``key``, ``name``, whether it is ``usable`` and a ``note`` (why not, or what is to be
    known of it). The units it completes first, then those it rests on - a stair or a ramp completes nothing, and may be of the
    masonry it stands on -, then the palette. Takes a second or two the first time for a large model: ``check()``, called meanwhile,
    raises to give up."""
    from .recon_look import usable

    out, seen = [], set()
    for u in (*proposal.completes, *proposal.rests_on):
        unit = _unit(UNIT + u["id"], matrix)
        if unit is not None and unit.id not in seen:
            seen.add(unit.id)
            good, note = usable(chunk, unit, check)
            out.append({"key": UNIT + unit.id, "name": name_of(UNIT + unit.id, matrix), "usable": good, "note": note})
    return out + [{"key": k, "name": name_of(k, matrix), "usable": True, "note": ""} for k in PALETTE]


def look_of(chunk, proposal: Proposal, matrix, rows: list[dict] | None = None) -> str:
    """The look of a hypothesis: the user's; the one the assistant proposed, if it can be had; else the masonry of the first unit it
    completes that has photographs good enough - never by itself that of a unit it only rests on. ``rows``: the :func:`choices`, when
    they are known."""
    look = proposal.look
    if look in PALETTE or (look and proposal.chosen.get("look") == look and _unit(look, matrix) is not None):
        return look
    good = [c["key"] for c in (choices(chunk, proposal, matrix) if rows is None else rows) if c["usable"] and c["key"] not in PALETTE]
    own = {UNIT + u["id"] for u in proposal.completes}
    first = look if look in good else next((k for k in good if k in own), None)
    return first or ("plaster" if proposal.volume else "ground")


def _tile(chunk, folders: Folders, unit, known: dict, progress) -> dict:
    """The tile of the masonry of ``unit`` for the manifest: the one there is when it is of the same model, else made."""
    from . import recon_look, recon_tile

    of, before = recon_look.stamp(chunk, unit), known.get(unit.id) or {}
    path = folders.base / str(before.get("file") or "-")
    if before.get("of") != of or not path.is_file() or not path.with_suffix(".json").is_file():
        sample = recon_look.sample(chunk, unit, progress=progress)
        progress.check()
        path = recon_tile.save(recon_tile.tile(sample, unit.id), folders, unit)
        known[unit.id] = {"file": path.relative_to(folders.base).as_posix(), "of": of}
    said = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    return _apart(chunk, unit, path, known, progress.check) | {"kind": "masonry", "file": path.relative_to(folders.base).as_posix(),
            "height": path.with_name(said["height_map"]).relative_to(folders.base).as_posix(),
            **{k: said.get(k) for k in ("width_m", "height_m", "course_m", "joint_m", "level_m")}}


def _apart(chunk, unit, path, known: dict, check) -> dict:
    """What the material of a masonry is told besides, by :data:`APART`."""
    out: dict = {"edge": True} if "b" in APART else {}
    if "a" in APART:
        import cv2

        from . import recon_look

        if "light" not in known[unit.id]:
            known[unit.id] = {**known[unit.id], "light": recon_look.lightness(chunk, unit, check)}
        light = known[unit.id]["light"]
        data = np.fromfile(str(path), np.uint8) if light is not None else None
        picture = cv2.imdecode(data, cv2.IMREAD_COLOR) if data is not None and data.size else None
        if picture is None and light is not None:  # told as without "a": Blender says the tile is no picture
            log.warning("%s: %s", path.name, t("non è un'immagine", "is no picture"))
        if picture is not None:
            tile = float(np.median(recon_look.luminance(picture[::4, ::4, ::-1])))
            out["pale"] = [PALER, round(((min(95.0, light + STEP) + 16) / 116) ** 3 / max(tile, 1e-3) / WORN, 3)]
    return out


def section(chunk, folders: Folders, matrix, shift, progress=None) -> tuple[dict, dict]:
    """What the manifest says under ``looks``, making the tiles that are missing; and the hypotheses that stay as they are,
    ``{id: why}``. Nothing is said as long as *Ipotesi* is on and the context has no materials."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress, said = as_progress(progress), _said(folders)
    materials, rows, left, tiles = {}, [], {}, dict(said["tiles"])
    for p in [p for p in Ledger(folders).all() if live(p)] if said["on"] == REALISTIC else ():
        progress.check()
        key = look_of(chunk, p, matrix)
        if key not in materials and key in PALETTE:
            materials[key] = {"kind": key, "name": t(*PALETTE[key])}
        elif key not in materials:
            unit = _unit(key, matrix)
            try:
                look = _tile(chunk, folders, unit, tiles, progress)
            except (ReconError, OSError, ValueError, KeyError) as exc:
                left[p.id] = str(exc)
                log.warning("%s: %s", p.name, exc)
                continue
            if look["course_m"]:  # Blender shows the site lowered by the shift
                look["level_m"] = (look["level_m"] - float(shift[2])) % look["course_m"]
            materials[key] = {**look, "name": name_of(key, matrix)}
        rows.append({"proposal": p.id, "name": p.name, "objects": list(p.objects), "node_id": p.node_id if p.state == ACCEPTED else None,
                     "look": key, "color": _color(p, matrix)})
    for key in {*said["context"].values()} & {*PALETTE}:
        materials.setdefault(key, {"kind": key, "name": t(*PALETTE[key])})
    if tiles != said["tiles"]:
        _say(folders, tiles=tiles)
    if not materials and not rows and said["on"] == HYPOTHESIS:
        return {}, left
    return {"on": said["on"], "materials": dict(sorted(materials.items())), "proposals": rows, "context": said["context"]}, left


def _color(p: Proposal, matrix) -> str:
    """Of its epoch, as its unit has it."""
    epoch = next((e for e in matrix.epochs if p.epoch is not None and e.id == p.epoch["id"]), None) if matrix is not None else None
    return epoch.color if epoch is not None and epoch.color and epoch.color.upper() != "#FFFFFF" else COLOR


def update(chunk, folders: Folders, matrix, progress=None) -> dict:
    """The looks in the manifest that Blender follows, and nothing else of it. Returns ``left``, the hypotheses that stay as they
    are with the reason, and whether it was ``written``: not when nothing changed, or when Blender was never opened."""
    with WRITING:
        old = read_manifest(folders.base)
        looks, left = section(chunk, folders, matrix, (old or {}).get("shift") or [0, 0, 0], progress)
        if not old or (old.get("looks") or {}) == looks:
            return {"left": left, "written": False}
        new = {k: v for k, v in old.items() if k != "looks"} | ({"looks": looks} if looks else {}) | {"revision": int(old.get("revision") or 0) + 1}
        path = folders.base / MANIFEST
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")  # its own: no other writer's, nor a file somebody left there
        try:
            tmp.write_text(json.dumps(new, indent=1, ensure_ascii=False), encoding="utf-8")
            _replace(tmp, path)
        except OSError as exc:
            raise ReconError(t("L'aspetto non si è potuto scrivere in {0}: {1}", "The look could not be written into {0}: {1}")
                          .format(path.name, exc.strerror or type(exc).__name__)) from exc
        finally:
            tmp.unlink(missing_ok=True)
        return {"left": left, "written": True}


__all__ = ["HYPOTHESIS", "PALETTE", "REALISTIC", "aspect", "choices", "chosen", "context", "keep_context", "key_of", "look_of", "name_of",
           "put_back", "section", "set_aspect", "set_context", "set_look", "short", "told", "update"]
