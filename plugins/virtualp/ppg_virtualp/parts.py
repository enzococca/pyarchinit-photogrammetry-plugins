"""One GLB per proxy of the chunk, in the frame VirtualP draws: metres, Y up, one common origin (the centre of the
parts, the lowest point at 0). The textured look when the unit has one, else the volume of its PLY."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import numpy as np
import trimesh

from pyarchinit_photogrammetry.core.progress import Cancelled, as_progress
from pyarchinit_photogrammetry.io import site_reconstructions, site_volumes

from .server import RESERVED
from .survey import survey_glb
from .texts import t

SURVEY = "rilievo"  # the part that is the model of the chunk itself
FEW_PARTS = 20  # over this many, the textures of the looks are halved: all of them are in the browser at once


def _stem(name: str, used: set[str]) -> str:
    plain = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", plain).strip("._-") or "unita"
    if RESERVED.match(base):
        base = f"u_{base}"
    # a name that had to be changed carries its own mark: its file is the same whatever the other units are
    stem = base if base == name else f"{base}-{hashlib.sha1(name.encode()).hexdigest()[:4]}"
    first, n = stem, 2
    while stem.lower() in used:  # also on a disk that does not tell capitals apart
        stem, n = f"{first}-{n}", n + 1
    used.add(stem.lower())
    return stem


def _read(chunk, entry: dict):
    """``(look, bounds)``: the valid look of the unit or None, and its mesh or the bounds of the look in the world."""
    look = site_reconstructions.look_of(chunk, entry)
    if look is not None:
        data = look["model"].read_bytes()
        mesh, _ = site_reconstructions._look_mesh(data, look["origin"])
        return (data, look["origin"]), mesh
    mesh = trimesh.load(str(site_volumes.path(chunk, entry)), force="mesh", process=True)
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError("no faces")
    return None, mesh


def _up(vertices: np.ndarray) -> np.ndarray:
    """Z up to glTF's Y up."""
    return np.column_stack([vertices[:, 0], vertices[:, 2], -vertices[:, 1]])


def write_parts(chunk, folder: Path, notes: list[str], progress=None, cache: Path | None = None) -> list[dict]:
    """``folder/EM/proxies/<stem>.glb`` for every unit of the chunk that can be read; ``{"stem", "entry"}`` of each."""
    out = Path(folder) / "EM" / "proxies"
    read, used = [], {SURVEY}
    progress = as_progress(progress)
    entries = site_volumes.entries(chunk)
    for n, entry in enumerate(entries):
        progress(0.3 * n / len(entries), "VirtualP")
        name = str(entry.get("name") or Path(entry["file"]).stem)
        try:
            look, mesh = _read(chunk, entry)
        except Exception as exc:  # noqa: BLE001 - a missing or broken file leaves the unit out, never the rest
            notes.append(f"{chunk.label}: {name} ({exc.__class__.__name__}: {exc})")
            continue
        read.append((name, entry, look, mesh))
    if not read:
        return []
    # stems given in the order of the names, so that they do not change with that of the list
    stems = {i: _stem(read[i][0], used) for i in sorted(range(len(read)), key=lambda i: read[i][0])}
    read = [(stems[i], *item[1:]) for i, item in enumerate(read)]
    low = np.min([m.bounds[0] for *_, m in read], axis=0)
    high = np.max([m.bounds[1] for *_, m in read], axis=0)
    origin = np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]])
    out.mkdir(parents=True, exist_ok=True)
    side = 2048 if len(read) <= FEW_PARTS else 1024
    parts = []
    for stem, entry, look, mesh in read:
        try:
            if look is not None:
                data, at = look
                shift = _up((np.asarray(at, float) - origin)[None])[0]
                glb = site_reconstructions.repack_glb(data, shift.tolist(), stem, side)
            else:  # a new mesh: no colours of its own, VirtualP gives it that of its phase
                plain = trimesh.Trimesh(_up(mesh.vertices - origin), mesh.faces, process=False)
                glb = plain.export(file_type="glb")
            (out / f"{stem}.glb").write_bytes(glb)
        except Exception as exc:  # noqa: BLE001 - one bad unit does not stop the others
            notes.append(f"{chunk.label}: {entry.get('name') or stem} ({exc.__class__.__name__}: {exc})")
            continue
        parts.append({"stem": stem, "entry": entry, "look": look is not None})
    if not parts:
        return []
    try:
        survey = survey_glb(chunk, low, high, origin, SURVEY, progress.sub(0.35, 0.5), cache)
    except Cancelled:
        raise
    except ImportError:  # the program installed without its mesh extra: the packaged application carries Open3D
        notes.append(f"{chunk.label}: {SURVEY} - " + t("per il modello fotogrammetrico serve Open3D: ",
                                                       "the photogrammetric model needs Open3D: ")
                     + 'pip install "pyarchinit-photogrammetry[mesh]"')
        survey = None
    except Exception as exc:  # noqa: BLE001 - the units go without it
        notes.append(f"{chunk.label}: {SURVEY} ({exc.__class__.__name__}: {exc})")
        survey = None
    if survey is not None:
        (out / f"{SURVEY}.glb").write_bytes(survey)
        for part in parts:  # a plain volume of a real unit would hide the model: it becomes a veil
            part["veil"] = not part["look"] and not str(part["entry"].get("tipo") or "US").upper().startswith("USV")
        parts.append({"stem": SURVEY, "entry": None})
    return parts
