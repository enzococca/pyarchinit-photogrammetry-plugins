"""The look of an accepted hypothesis for the web site of the program: what Blender bakes of it, brought beside its proxy.

The bake of *Realistico* in Blender delivers three files into ``ppg_inbox`` (:func:`write_inbox`): ``<stem>.look.glb`` (the
model, glTF 2.0 binary, Y up, its positions relative to ``origin``, one embedded JPEG), ``<stem>.look.png`` (the plan seen
from above, transparent outside the hypothesis, its extent ``plan_bounds``) and ``<stem>.look.json`` (what it is of: the
proposal, the id of the node of its unit, ``origin`` and ``plan_bounds`` in world coordinates, the epoch). The description
is written last: a look is there when the three are.

:func:`take` moves the two files to ``<chunk.data_dir>/proxies/looks/<stem of the PLY>.glb|.png`` and writes
``entry["look"]`` on the entry of the proxy of that unit - only a virtual unit has a look::

    {"version": 1, "model": "looks/<stem>.glb", "plan": "looks/<stem>.png",
     "plan_bounds": [xmin, ymin, xmax, ymax], "origin": [x, y, z], "epoch": <str|None>}

``model`` and ``plan`` relative to ``proxies/``, as ``pyarchinit_photogrammetry.io.site_reconstructions`` reads them. The
look is never in the PLY, the measures, the matrix, the forms of PyArchInit or the IFC: it travels in these files only.
:func:`drop` takes it away again (the proxy taken again without a look, the hypothesis withdrawn).
"""
from __future__ import annotations

import json
import logging
import math
import shutil
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import recon_ask
from .inbox import _file, holders, inbox
from .recon_guard import Refused
from .scene import Folders, _replace
from .texts import t

log = logging.getLogger(__name__)

VERSION = 1
FOLDER = "looks"  # under proxies/
MARK = ".look"  # in the names of the files of the inbox
FACES = 19_000  # the faces the bake aims at (the site takes up to 20 000)
SIDE = 4096  # the side of a texture, at most; less where the program that runs takes less (:func:`most`)
LEAST = 256  # and at least: a reconstruction may be a hundred pieces
TEXEL = 0.007  # metres of a hypothesis in a pixel of its texture, where the looks of a chunk leave room for it
PLAIN = 2.5  # times coarser where the material is even, as earth or wood: the room is for the masonry, whose stones are looked at
FULL = 0.6  # of a texture the part that what is unrolled fills
PIXELS = 31_000_000  # of the textures of a chunk together: the site halves the largest ones when they are more (32 millions, for the graphics card of a tablet)


def most() -> int:
    """The side of the largest texture the site of the program that runs takes: it leaves out, not reduces, a look with a larger one. Up to
    2.5.0 that is 1024; 1024 too when the program does not say it."""
    try:
        from pyarchinit_photogrammetry.io.site_reconstructions import LOOK_SIDE
    except ImportError:
        return 1024
    return int(min(SIDE, LOOK_SIDE))


def sides(areas: dict[str, float]) -> dict[str, int]:
    """The side of the texture of each look of a chunk, :func:`most` at most, from the square metres of the surface of each: TEXEL a pixel, and coarser, all alike, when
    together they would be more than PIXELS."""
    texel, largest = TEXEL, most()
    for _ in range(200):
        out = {k: int(min(largest, max(LEAST, 128 * math.ceil(math.sqrt(max(a, 0.0) / FULL) / texel / 128)))) for k, a in areas.items()}
        if sum(v * v for v in out.values()) <= PIXELS or {*out.values()} <= {LEAST}:
            break
        texel *= 1.03
    return out


def surface(path: Path, plain: bool = False, stands: bool = False) -> float:
    """The square metres of the mesh in ``path`` for :func:`sides`; 0 when it cannot be read. Those of a ``plain`` material count less (PLAIN), and
    those of the underside of one that ``stands`` on its remains a sixteenth, as :mod:`.blender_bake` unrolls them."""
    import trimesh

    try:
        mesh = trimesh.load(str(path), force="mesh", process=False)
        up = 1 if Path(path).suffix.lower() in (".glb", ".gltf") else 2  # a glTF has y up
        under = float(mesh.area_faces[mesh.face_normals[:, up] < -0.7].sum()) if stands else 0.0
        return (float(mesh.area) - under * 15 / 16) / (PLAIN**2 if plain else 1.0)
    except Exception as exc:  # whatever a broken file makes the reader say
        log.warning("%s cannot be read: %s", Path(path).name, exc)
        return 0.0


def inbox_paths(folders: Folders, stem: str) -> tuple[Path, Path, Path]:
    """``(glb, png, desc)`` of the look ``stem`` in the inbox: ``<stem>.look.glb``, ``.look.png``, ``.look.json``."""
    base = inbox(folders) / f"{_file(stem) or 'look'}{MARK}"
    return base.with_name(base.name + ".glb"), base.with_name(base.name + ".png"), base.with_name(base.name + ".json")


def is_look_file(path: Path) -> bool:
    """Whether ``path`` is a file of a look in the inbox (its name has ``.look.``)."""
    return f"{MARK}." in Path(path).name


def write_inbox(folders: Folders, stem: str, glb: Path, png: Path, info: dict) -> None:
    """The files ``glb`` and ``png`` (already written, e.g. as ``.part``) to their names in the inbox, then the description
    ``info`` - ``proposal``, ``node_id``, ``name``, ``origin``, ``plan_bounds``, ``epoch``, ``sent`` - last, in one step."""
    to_glb, to_png, desc = inbox_paths(folders, stem)
    _replace(Path(glb), to_glb)
    _replace(Path(png), to_png)
    part = desc.with_name(desc.name + ".part")
    part.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    _replace(part, desc)


def from_answer(said: dict, shift) -> tuple[list[float], list[float]]:
    """``origin`` and ``plan_bounds`` of what Blender said, in world coordinates: those of Blender plus ``shift`` (the bounds in x
    and y only)."""
    s = [float(v) for v in (shift if shift is not None else (0, 0, 0))]
    origin = [float(v) + s[k] for k, v in enumerate(said["origin"])]
    b = [float(v) for v in said["plan_bounds"]]
    return origin, [b[0] + s[0], b[1] + s[1], b[2] + s[0], b[3] + s[1]]


def ask_bake(folders: Folders, proposal, objects: list[str], stem: str, shift, epoch: str | None,
             check: Callable[[], None] | None = None, side: int = 1024) -> None:
    """The look of the hypothesis ``proposal``, made of the Blender ``objects``, baked by Blender into the inbox as ``stem``:
    Blender writes the two files as ``.part`` beside their names, then the description goes with them (:func:`write_inbox`).
    ``shift``: of the manifest; ``epoch``: the name of the epoch of its unit in the matrix; ``side``: of the texture, in pixels (:func:`sides`). Raises :class:`Refused` with a text
    for the user; nothing of it is left when it fails."""
    glb, png, _desc = inbox_paths(folders, stem)
    parts = glb.with_name(glb.name + ".part"), png.with_name(png.name + ".part")
    unit = getattr(proposal, "unit", "") or getattr(proposal, "name", "")
    try:
        try:
            parts[0].parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise Refused(t("La cartella del progetto EM non si può usare: {0}", "The folder of the EM project cannot be used: {0}").format(exc.strerror or exc)) from exc
        for f in parts:
            f.unlink(missing_ok=True)
        what = {"what": "bake", "objects": list(objects), "glb": str(parts[0]), "png": str(parts[1]), "faces": FACES, "side": side}
        try:
            said = recon_ask.ask(folders, what, check)
        except Refused as exc:
            if str(exc) == recon_ask._why("plain"):
                raise Refused(t("«{0}» in Blender non ha l'aspetto realistico: accendi «Realistico» e riprova",
                                "'{0}' does not have the realistic look in Blender: turn on 'Realistic' and try again").format(unit)) from None
            raise
        try:
            origin, bounds = from_answer(said, shift)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise Refused(recon_ask._why(f"{type(exc).__name__}: {exc}")) from exc
        if not all(f.is_file() for f in parts):
            raise Refused(recon_ask._why(t("i file dell'aspetto non sono stati scritti", "the files of the look were not written")))
        info = {"proposal": proposal.id, "node_id": proposal.node_id, "name": unit, "origin": origin, "plan_bounds": bounds,
                "epoch": epoch, "sent": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            write_inbox(folders, stem, parts[0], parts[1], info)
        except OSError as exc:
            raise Refused(t("La cartella del progetto EM non si può usare: {0}", "The folder of the EM project cannot be used: {0}").format(exc.strerror or exc)) from exc
    finally:
        for f in parts:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass


def pending_looks(folders: Folders) -> list[Path]:
    """The descriptions of the looks waiting (``*.look.json``) whose GLB and PNG are both there."""
    folder = inbox(folders)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob(f"*{MARK}.json") if p.with_suffix(".glb").is_file() and p.with_suffix(".png").is_file())


def _numbers(value, n: int) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != n or any(isinstance(v, bool) for v in value):
        return None
    try:
        out = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    return out if all(math.isfinite(v) for v in out) else None


def _read(raw: bytes) -> dict:
    """The look a description says, as it goes on the entry with ``node_id`` beside; ``ValueError`` when it is malformed."""
    info = json.loads(raw.decode("utf-8"))
    if not isinstance(info, dict):
        raise ValueError("not an object")
    node = info.get("node_id")
    origin, bounds = _numbers(info.get("origin"), 3), _numbers(info.get("plan_bounds"), 4)
    epoch = info.get("epoch")
    if not isinstance(node, str) or not node:
        raise ValueError("no node_id")
    if origin is None:
        raise ValueError("no origin")
    if bounds is None or not (bounds[2] > bounds[0] and bounds[3] > bounds[1]):
        raise ValueError("no plan_bounds")
    if epoch is not None and not isinstance(epoch, str):
        raise ValueError("an epoch that is not a name")
    return {"node_id": node, "origin": origin, "plan_bounds": bounds, "epoch": epoch}


def _stem(entry: dict) -> str | None:
    """The stem of the PLY of ``entry`` when its file is a plain relative name inside the chunk, else None."""
    value = entry.get("file")
    if not isinstance(value, str) or not value.strip():
        return None
    rel = PurePosixPath(value.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts or (rel.parts and rel.parts[0].endswith(":")) or rel.suffix.lower() != ".ply":
        return None
    return rel.stem if rel.stem and _file(rel.stem) == rel.stem else None


def _inside(folder: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (OSError, ValueError):
        return False


def _same(desc: Path, raw: bytes) -> bool:
    """Whether the description is still the one read: not one sent meanwhile in its place."""
    try:
        return desc.read_bytes() == raw
    except OSError:
        return False


def _move(src: Path, dst: Path) -> None:
    """``src`` in place of ``dst`` in one step, also from another disk (copied beside ``dst`` first)."""
    try:
        _replace(src, dst)
    except OSError:
        part = dst.with_name(dst.name + ".part")
        shutil.copyfile(src, part)
        _replace(part, dst)
        src.unlink(missing_ok=True)


def _remove(*files: Path) -> None:
    for f in files:
        f.unlink(missing_ok=True)


def _ids(node: str, matrix) -> set[str]:
    """Every id the unit of a look is known by: the one it was sent with (that of the overlay), its alias in the em.json and
    the id of the unit of the matrix found by it (also by its uuid) - :func:`.inbox.take` writes the last on the entry. Not
    by its name: a look is of one node."""
    if matrix is None:
        return {node}
    unit = matrix.unit(node)
    return {node, matrix.aliases.get(node), unit.id if unit is not None else None} - {None, ""}


def take(chunks: list, folders: Folders, report: dict, fresh: set[int], matrix=None) -> None:
    """The looks waiting in the inbox beside the proxies of their units in ``chunks``: the files to
    ``proxies/looks/<stem>.glb|.png`` of the chunk that has the entry, ``entry["look"]`` written, its name in
    ``report["looks"]`` and ``id(entry)`` in ``fresh``; the entry is found by every id its unit has in ``matrix`` (:func:`_ids`).
    What cannot be taken is said in ``report["errors"]``: a look whose proxy is not there yet, or whose description is
    malformed, waits; that of a unit that is not virtual is removed. Never raises."""
    report.setdefault("looks", [])
    report.setdefault("errors", {})
    for desc in pending_looks(folders):
        glb, png = desc.with_suffix(".glb"), desc.with_suffix(".png")
        try:
            raw = desc.read_bytes()
            look = _read(raw)
        except Exception as exc:  # noqa: BLE001 - the look stays in the inbox, the reason is said
            report["errors"][glb.name] = t("aspetto non leggibile: {0}", "look not readable: {0}").format(exc)
            continue
        try:
            found = holders(chunks, _ids(look["node_id"], matrix))
            if not found:
                report["errors"][glb.name] = t("l'aspetto aspetta il proxy della sua unità nel chunk",
                                               "the look waits for the proxy of its unit in the chunk")
                continue
            chunk, entry = found[0]
            if not entry.get("virtual"):
                report["errors"][glb.name] = t("{0} non è un'ipotesi ricostruttiva: solo un'ipotesi ha un aspetto per il sito",
                                               "{0} is no reconstructive hypothesis: only a hypothesis has a look for the site").format(entry.get("name"))
                _remove(glb, png, desc)
                continue
            stem = _stem(entry)
            proxies = Path(chunk.data_dir) / "proxies"
            folder = proxies / FOLDER
            model, plan = folder / f"{stem}.glb", folder / f"{stem}.png"
            if stem is None:
                report["errors"][glb.name] = t("il file del proxy di {0} non è nella cartella del chunk: aspetto non preso",
                                               "the file of the proxy of {0} is not in the folder of its chunk: look not taken").format(entry.get("name"))
                continue
            if not _same(desc, raw):
                continue  # sent again meanwhile: taken the next time
            folder.mkdir(parents=True, exist_ok=True)
            if not (_inside(proxies, model) and _inside(proxies, plan)):
                raise OSError("the folder of the looks is not in the folder of the chunk")  # a link that leads out
            _move(glb, model)
            _move(png, plan)
            entry["look"] = {"version": VERSION, "model": f"{FOLDER}/{stem}.glb", "plan": f"{FOLDER}/{stem}.png",
                             "plan_bounds": look["plan_bounds"], "origin": look["origin"], "epoch": look["epoch"]}
            fresh.add(id(entry))
            report["looks"].append(str(entry.get("name")))
            if _same(desc, raw):
                desc.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001 - never fails the delivery of the geometry
            report["errors"][glb.name] = str(exc)


def _key(value) -> str:
    return str(value or "").replace("\\", "/").casefold()


def drop(chunk, entry: dict) -> None:
    """``entry["look"]`` away, with its two files when they are in ``proxies/looks/`` of ``chunk`` and no other entry of it
    names them."""
    look = entry.pop("look", None)
    if not isinstance(look, dict):
        return
    others = {_key(e["look"].get(k)) for e in (getattr(chunk, "meta", None) or {}).get("proxies") or []
              if e is not entry and isinstance(e.get("look"), dict) for k in ("model", "plan")}
    proxies = Path(chunk.data_dir) / "proxies"
    for k in ("model", "plan"):
        value = look.get(k)
        if not isinstance(value, str) or not value.strip() or _key(value) in others:
            continue
        rel = PurePosixPath(value.replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts:
            continue
        path = proxies.joinpath(*rel.parts)
        try:
            if path.resolve().parent == (proxies / FOLDER).resolve():
                path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("the look %s was not deleted: %s", path.name, exc)


__all__ = ["VERSION", "FOLDER", "MARK", "FACES", "SIDE", "sides", "surface", "inbox_paths", "is_look_file", "write_inbox", "from_answer", "ask_bake", "pending_looks", "take", "drop"]
