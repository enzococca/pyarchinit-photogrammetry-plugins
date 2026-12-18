"""The proxies modelled in Blender, back into the program.

The panel of the live script in Blender sends a proxy - modelled there by hand, or started by
EMtools for a unit the program has no proxy of - with *Invia al programma*: ``ppg_inbox/<name>.glb``
beside the manifest, Y-up and shifted as the files of the project, and ``<name>.json`` saying what it
is (the name of the object, the id of its node, the shift of the scene). :func:`take` brings each into
the chunk as a proxy of the program, as *Tools > Archaeology > 3D proxies of the units* makes them:

* the PLY in world coordinates, in double precision, beside the others (``proxies/<name>.ply``, or the file
  its proxy has already: never the one of another);
* the volume when the solid is closed - small holes are closed first; an open mesh has no volume,
  and that is said (its volume is written as 0); solids that touch are closed, and where they overlap,
  or are inside out, the volume is an estimate, which is said (``approximate``);
* the area in plan, the elevations of its top and of its bottom (the faces looking up and down);
* the unit from the matrix: by the id of the node, else by the name (also with the code of the graph
  EMtools puts before it, ``SCAVO.1.US12``).

An entry of the chunk with the same name is replaced (the proxy built from the DEMs gives way to the
one modelled); a unit of another area with the same number keeps its own, and the second is called with its
area (``2.USVs1``). The files leave the inbox once taken; one that cannot be read stays, and is said.

A reconstruction accepted (:mod:`.recon_back` delivers it, or the user sends its object by hand) is the proxy of its
virtual unit, with ``virtual`` True: the program keeps it out of the measured volumes. What was sent from PPG
Ricostruzioni is looked for among the hypotheses only: it never takes the place of a unit that was dug. An object that is only a part
of one, or of a proposal nobody has accepted, is no unit: it is said, and its files go - the object is in Blender.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from .emjson import VIRTUAL, Matrix, _parsed, is_hypothesis
from .recon_guard import CONTEXT, RECON, Refused
from .scene import Folders, from_gltf
from .texts import t

INBOX = "ppg_inbox"


def inbox(folders: Folders) -> Path:
    return Path(folders.base) / INBOX


def pending(folders: Folders) -> list[Path]:
    """The descriptions (``.json``) of the proxies waiting, whose glTF is there too; not the looks (:mod:`.site_look`)."""
    from .site_look import is_look_file

    folder = inbox(folders)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("*.json") if not is_look_file(p) and p.with_suffix(".glb").exists())


def close_holes(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The holes of a mesh closed: every loop of border edges (edges of one face only) becomes a fan of
    triangles about a new vertex in its middle, wound as the faces around it. Plain numpy: the
    program carries no networkx, which trimesh's own repair needs."""
    f = np.asarray(faces, np.int64)
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    key = np.sort(edges, axis=1)
    _u, inverse, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    border = edges[counts[inverse.ravel()] == 1]
    if not len(border):
        return np.asarray(vertices, float), f
    following = {}
    for a, b in border:  # a hole is walked backwards: the new faces run against the border edges
        following.setdefault(int(b), []).append(int(a))
    verts, new = [np.asarray(vertices, float)], []
    count = len(verts[0])
    while following:
        start = next(iter(following))
        loop, v = [start], start
        while True:
            nxt = following[v].pop()
            if not following[v]:
                del following[v]
            if nxt == start or nxt not in following:
                break
            loop.append(nxt)
            v = nxt
        if len(loop) < 3:
            continue
        centre = verts[0][loop].mean(axis=0)
        verts.append(centre[None])
        new += [(loop[i], loop[(i + 1) % len(loop)], count) for i in range(len(loop))]
        count += 1
    return np.vstack(verts), np.vstack([f, np.asarray(new, np.int64).reshape(-1, 3)])


def _balanced(mesh) -> bool:
    """Whether every edge is walked as many times one way as the other: the faces close, all the same way out. So it is
    also of solids that touch along an edge or a side, whose edges have four faces."""
    f = np.asarray(mesh.faces, np.int64)
    if not len(f):
        return False
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    _u, inverse = np.unique(np.sort(edges, axis=1), axis=0, return_inverse=True)
    return not np.bincount(inverse.ravel(), np.where(edges[:, 0] < edges[:, 1], 1, -1)).any()


def _closed(mesh) -> bool:
    return bool(mesh.is_watertight) or _balanced(mesh)


def _one_piece(mesh) -> bool:
    """Whether the faces hold together by their edges. Plain numpy: trimesh needs a graph library for it."""
    pairs, label = np.asarray(mesh.face_adjacency), np.arange(len(mesh.faces))
    while len(pairs):
        a, b = label[pairs[:, 0]], label[pairs[:, 1]]
        apart = a != b
        if not apart.any():
            break
        np.minimum.at(label, np.maximum(a, b)[apart], np.minimum(a, b)[apart])
        while (label[label] != label).any():
            label = label[label]
    return not label.any()


CHECKED_FACES = 300_000  # above, a solid in one piece is not looked through for a surface that crosses itself
COLUMNS = 160  # per side of the plan


def _columns(vertices: np.ndarray, faces: np.ndarray, oriented: bool = True) -> tuple[float, float]:
    """The volume of a closed mesh seen along vertical lines, as ``(solid, signed)``: the length inside any solid, once,
    and the one the signed volume counts - twice where two solids overlap, taken away where one is inside out. Their
    difference is free of the error of the sampling wherever the two are the same. Not ``oriented``: the ways of the
    faces say nothing, and one is inside after an odd number of them."""
    low, high = vertices[:, :2].min(0), vertices[:, :2].max(0)
    step = (high - low) / COLUMNS
    if not (step > 0).all():
        return 0.0, 0.0
    tri = (vertices[faces] - [*low, 0.0]) / [*step, 1.0]
    tri[:, :, :2] -= (0.4142135, 0.7320508)  # off the lines a model is usually drawn on; column (i, j) is at the integers
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    twice = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    first = np.ceil(tri[:, :, :2].min(1)).astype(np.int64)
    count = np.maximum(np.floor(tri[:, :, :2].max(1)).astype(np.int64) - first + 1, 0)
    many = count[:, 0] * count[:, 1] * (np.abs(twice) > 1e-12)
    where, height, sign = [], [], []
    ends = np.cumsum(many)
    start = 0
    while start < len(faces):  # some millions of candidates at a time
        stop = max(int(np.searchsorted(ends, (ends[start - 1] if start else 0) + 4_000_000, "right")), start + 1)
        k = np.repeat(np.arange(start, stop), many[start:stop])
        n = np.arange(len(k)) - np.repeat(np.cumsum(many[start:stop]) - many[start:stop], many[start:stop])
        start = stop
        x, y = first[k, 0] + n % np.maximum(count[k, 0], 1), first[k, 1] + n // np.maximum(count[k, 0], 1)
        u = ((x - a[k, 0]) * (c[k, 1] - a[k, 1]) - (y - a[k, 1]) * (c[k, 0] - a[k, 0])) / twice[k]
        v = ((b[k, 0] - a[k, 0]) * (y - a[k, 1]) - (b[k, 1] - a[k, 1]) * (x - a[k, 0])) / twice[k]
        hit = (u >= 0) & (v >= 0) & (u + v <= 1)
        k, u, v = k[hit], u[hit], v[hit]
        where.append(x[hit] * (2 * COLUMNS) + y[hit])
        height.append(a[k, 2] + u * (b[k, 2] - a[k, 2]) + v * (c[k, 2] - a[k, 2]))
        sign.append(np.sign(twice[k]))
    where, height, sign = np.concatenate(where), np.concatenate(height), np.concatenate(sign)
    if not len(where):
        return 0.0, 0.0
    order = np.lexsort((height, where))
    where, height, sign = where[order], height[order], sign[order]
    starts = np.flatnonzero(np.r_[True, where[1:] != where[:-1]])
    column = np.repeat(np.arange(len(starts)), np.diff(np.r_[starts, len(where)]))
    total = np.add.reduceat(sign, starts)
    before = np.r_[0.0, np.cumsum(sign)[:-1]]
    inside = -(before + sign - before[starts][column])  # solids one is in just above each crossing: down faces enter
    gap = np.r_[np.diff(height), 0.0]
    gap[np.r_[starts[1:] - 1, len(where) - 1]] = 0.0
    if not oriented:
        inside, total = 1 - (np.arange(len(where)) - starts[column]) % 2, np.zeros(len(starts))
    gap[total[column] != 0] = 0.0  # a line that grazes an edge
    cell = float(step[0] * step[1])
    return float((gap * (inside != 0)).sum() * cell), float((gap * inside).sum() * cell)


def _volume(mesh) -> tuple[float, bool, bool]:
    """The volume of a closed mesh, whether it is approximate, and whether it was not checked: exact unless its solids
    overlap, its surface crosses itself or has faces the wrong way. A large solid in one piece is not looked at."""
    v = np.asarray(mesh.vertices, float)
    v = v - v.mean(0)  # map coordinates: the signed volume is the difference of large numbers
    if not _balanced(mesh):
        return _columns(v, np.asarray(mesh.faces), oriented=False)[0], True, False
    tri = v[np.asarray(mesh.faces)]
    signed = float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6)
    if len(mesh.faces) > CHECKED_FACES and mesh.is_watertight and _one_piece(mesh):
        return abs(signed), True, True
    solid, seen = _columns(v, np.asarray(mesh.faces))
    if signed < 0:
        signed, seen = -signed, -seen
    if abs(solid - seen) <= 1e-3 * max(solid, signed):
        return signed, False, False
    return max(signed + solid - seen, 0.0), True, False


def measure(vertices, faces) -> dict:
    """``closed``, ``volume_m3``, ``approximate`` (the volume is an estimate, as its solids overlap), ``unchecked`` (nobody
    looked whether they do), ``area_m2`` (in plan), ``z_top`` and ``z_bottom`` (min, max) of a mesh in world coordinates, as the program measures its proxies."""
    import shapely
    import trimesh

    mesh = trimesh.Trimesh(np.asarray(vertices, float), np.asarray(faces, np.int64), process=True)
    closed = _closed(mesh)
    if not closed:
        v, f = close_holes(mesh.vertices, mesh.faces)
        mended = trimesh.Trimesh(v, f, process=True)
        # holes, not a missing side: a sheet or an open surface closed by its own outline is no solid
        if _closed(mended) and mended.area - mesh.area < 0.75 * mesh.area:
            mesh, closed = mended, True
    volume, approximate, unchecked = _volume(mesh) if closed else (0.0, False, False)
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    normals = np.asarray(mesh.face_normals)
    up, down = normals[:, 2] > 0.2, normals[:, 2] < -0.2

    def heights(mask):
        z = v[np.unique(f[mask])][:, 2] if mask.any() else v[:, 2]
        return [float(z.min()), float(z.max())]

    tri = v[f[up] if up.any() else f][:, :, :2]
    cross = (tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - \
        (tri[:, 1, 1] - tri[:, 0, 1]) * (tri[:, 2, 0] - tri[:, 0, 0])
    tri = tri[np.abs(cross) > 1e-12]
    area = 0.0
    if len(tri):
        rings = np.concatenate([tri, tri[:, :1]], axis=1)
        area = float(shapely.union_all(shapely.polygons(rings)).area)
    return {"closed": closed, "volume_m3": volume, "approximate": approximate, "unchecked": unchecked, "area_m2": area,
            "z_top": heights(up), "z_bottom": heights(down),
            "vertices": v, "faces": f}


def world_of(glb: Path, shift) -> tuple[np.ndarray, np.ndarray]:
    """The vertices and the faces of a glTF sent from Blender, in the CRS of the chunk."""
    import trimesh

    loaded = trimesh.load(str(glb), force="mesh")
    if loaded is None or not len(getattr(loaded, "faces", [])):
        raise ValueError("no mesh in the file")
    return from_gltf(np.asarray(loaded.vertices)) + np.asarray(shift or [0.0, 0.0, 0.0], float), np.asarray(loaded.faces)


def unit_for(matrix: Matrix | None, name: str, node_id: str | None):
    """The unit of the matrix an object sent from Blender stands for: by the id of its node, else by
    its name (exact, or ending with ``.<unit>``: EMtools puts the code of the graph before it)."""
    if matrix is None:
        return None
    if node_id:
        unit = matrix.unit(str(node_id))
        if unit is not None:
            return unit
    exact = matrix.named(name)
    if exact is not None:
        return exact
    found = [u for u in matrix.units if name.endswith("." + u.name)]
    return max(found, key=lambda u: len(u.name)) if found else None


def _fields(name: str) -> dict:
    """Area, type and number read from the name of an object (``1.US12``, ``SCAVO.1.USM3``, ``US12``)."""
    parts = name.split(".")
    for k in range(len(parts)):
        found = _parsed(".".join(parts[k:]))
        if found:
            return found
    return {}


class _NoUnit(Exception):
    """An object sent from Blender that stands for no unit; the text is for the user."""


def _hypothesis(folders: Folders, info: dict, name: str):
    """The accepted reconstruction that what was sent stands for, by the proposal it says or by the name of the
    object; None when it is none. Raises :class:`_NoUnit` for a part of one, for one that is not accepted, for an object
    of PPG Ricostruzioni that is of none, and for what illustrates the context."""
    from .recon import ACCEPTED, Ledger, live

    if info.get("context"):
        raise _NoUnit(t("illustra l'ambiente («{0}»): non è un'unità", "it illustrates the environment ('{0}'): it is no unit").format(CONTEXT))
    proposals = Ledger(folders).all()
    if info.get("proposal"):
        found = next((p for p in proposals if p.id == info["proposal"]), None)
    else:
        found = next((p for p in reversed(proposals) if name in p.objects and live(p)), None)
        if found is None:
            if info.get("recon"):
                raise _NoUnit(t("è in «{0}» ma non è di nessuna ricostruzione accettata: spostalo fuori da lì se è il proxy di un'unità",
                                "it is in '{0}' but of no accepted reconstruction: move it out of there if it is the proxy of a unit").format(RECON))
            return None
    if found is None or found.state != ACCEPTED:
        raise _NoUnit(t("è di una ricostruzione che non è accettata: accettala nel pannello prima di portarla nel chunk",
                        "it is of a reconstruction that is not accepted: accept it in the pane before bringing it into the chunk"))
    if not info.get("proposal") and len(found.objects) > 1:
        raise _NoUnit(t("è solo una parte della ricostruzione {0}: aggiornala dal pannello, che le porta tutte",
                        "it is only a part of the reconstruction {0}: update it from the pane, which brings them all").format(found.unit))
    return found


def _virtual(unit, entry: dict) -> bool:
    """Whether the proxy is of a hypothesis: the attribute of its unit, or the type of the unit."""
    return str(entry.get("tipo") or "").upper() in VIRTUAL or (unit is not None and is_hypothesis(unit))


def _same_unit(entries: list[dict], label: str, area: str, unit) -> dict | None:
    """The entry of the chunk of the same unit: by its node, else by its number and area, the area also before the name as the
    program writes it (``2.US1``), else by its number alone when either has no area."""
    if unit is not None:
        found = next((e for e in entries if e.get("node_id") and e["node_id"] in (unit.id, unit.node_uuid)), None)
        if found is not None:
            return found
    numbered = [e for e in entries if _called(str(e.get("name") or ""), label, area)]

    area = _number(area)

    def said(e) -> str:
        return _number(e.get("area")) or (area if e.get("name") != label else "")

    return next((e for e in numbered if said(e) == area), None) or next((e for e in numbered if not area or not said(e)), None)


def _called(name: str, label: str, area: str) -> bool:
    """Whether ``name`` is one the program, or :func:`take`, gives to the unit ``label`` of ``area``: ``US1``, ``2.US1``, ``2.US1-2``."""
    before = re.fullmatch(r"(.+)\." + re.escape(label) + r"(?:-\d+)?", name)
    return name == label or bool(area) and before is not None and _number(before[1]) == _number(area)


def _number(area) -> str:
    """An area as the program compares it: ``01`` is ``1``."""
    text = str("" if area is None else area).strip()
    return (text.lstrip("0") or "0") if text.isdigit() else text


def _done(glb: Path, desc: Path, raw: bytes) -> None:
    """What was read leaves the inbox - not what was sent meanwhile in its place, which has another description."""
    try:
        if desc.read_bytes() != raw:
            return
    except FileNotFoundError:
        return
    for f in (glb, desc):
        f.unlink(missing_ok=True)


def _file(name: str) -> str:
    """``name`` as a file name."""
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("._")


def _stem(entry: dict) -> str:
    """The name of the file of ``entry`` as the disks of macOS and Windows compare it, "" when it has none."""
    return Path(str(entry.get("file") or "").replace("\\", "/")).stem.casefold()


def _own_file(data: Path, old: dict | None, entries: list[dict]) -> Path | None:
    """The PLY the solid of ``old`` is in, whatever its name: after an exchange of numbers the program leaves US 1 in
    ``US2.ply``. None when it has none, or shares it with another of the ``entries``."""
    path = Path(str((old or {}).get("file") or "").replace("\\", "/"))
    if path.suffix.lower() != ".ply" or path.is_absolute() or ".." in path.parts or any(_stem(e) == _stem(old) for e in entries if e is not old):
        return None
    return data / path


def _free_file(folder: Path, stem: str, entries: list[dict]) -> Path:
    """``stem.ply``, or ``stem-2.ply``...: a file none of the ``entries`` uses and that is not there. One that nobody uses may
    be of another unit in the project as it was saved."""
    taken = {_stem(e) for e in entries} | {f.stem.casefold() for f in folder.iterdir()}
    name, k = stem, 2
    while name.casefold() in taken:
        name, k = f"{stem}-{k}", k + 1
    return folder / f"{name}.ply"


def holders(chunks, ids) -> list[tuple]:
    """The ``(chunk, entry)`` of the proxies whose unit is one of ``ids``, in every one of the ``chunks``."""
    return [(c, e) for c in chunks for e in (c.meta or {}).get("proxies") or [] if e.get("node_id") and e["node_id"] in ids]


def take(chunk, folders: Folders, matrix: Matrix | None = None, progress=None, chunks=()) -> dict:
    """The proxies waiting in the inbox into ``chunk.meta["proxies"]`` - that of a hypothesis into the one of the ``chunks``
    of the project that has it already, when one does: two chunks may be of the same em.json. Returns ``taken`` (the names
    of the entries), ``replaced``, ``open`` (no volume), ``approximate`` (solids that overlap), ``unchecked`` (too
    large to look whether they do), ``errors`` (``{file: reason}``),
    ``republish`` (entries that were published in PyArchInit with another geometry) and ``looks`` (the entries that were given
    the look sent for the web site, :mod:`.site_look`). A hypothesis taken again without a look in the same call loses the
    one it had: it was of the geometry before."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    from . import site_look

    progress = progress or (lambda *a: None)
    report = {"taken": [], "replaced": [], "open": [], "approximate": [], "unchecked": [], "errors": {}, "republish": [], "looks": []}
    waiting = pending(folders)
    if not waiting and not site_look.pending_looks(folders):
        return report
    active, lists, again = chunk, {}, []
    for k, desc in enumerate(waiting):
        progress(k / len(waiting), desc.stem)
        glb = desc.with_suffix(".glb")
        try:
            raw = desc.read_bytes()
            info = json.loads(raw.decode("utf-8"))
            m = measure(*world_of(glb, info.get("shift")))
        except Exception as exc:  # noqa: BLE001 - the file stays in the inbox, the reason is said
            report["errors"][glb.name] = str(exc)
            continue
        name = str(info.get("name") or desc.stem)
        unit, called, hypothesis, chunk = None, name, None, active
        if info.get("recon") is not False or info.get("context") or info.get("proposal"):  # said to be a proxy as any other: not looked for
            try:
                hypothesis = _hypothesis(folders, info, name)
            except _NoUnit as exc:
                report["errors"][glb.name] = str(exc)
                _done(glb, desc, raw)  # not to be said again at every look: the object is still in Blender
                continue
            except Refused as exc:  # the ledger does not open
                report["errors"][glb.name] = str(exc)
                continue
        if hypothesis is not None:
            called = hypothesis.unit
            unit = unit_for(matrix, called, hypothesis.node_id)
            ids = {hypothesis.node_id, unit.id if unit is not None else hypothesis.node_id}
            chunk = next((c for c, _ in holders([active, *chunks], ids)), active)
        else:
            unit = unit_for(matrix, name, info.get("node_id"))
        _, entries = lists.setdefault(id(chunk), (chunk, list((chunk.meta or {}).get("proxies") or [])))
        folder = chunk.data_dir / "proxies"
        folder.mkdir(parents=True, exist_ok=True)
        fields = _fields(unit.name if unit is not None else called)
        tipo = unit.tipo if unit is not None else (fields.get("tipo") or "US")
        us = unit.us if unit is not None else (fields.get("us") or "")
        area = unit.area if unit is not None else (fields.get("area") or "")
        label = f"{tipo}{us}" if us else _file(name) or "proxy"
        old = _same_unit(entries, label, area, unit)
        if old is not None and _called(str(old["name"]), label, area):
            label = old["name"]
        elif any(e.get("name") == label and e is not old for e in entries):
            label = f"{area}.{label}"  # the number is of a unit of another area too
        path = _own_file(chunk.data_dir, old, entries) or _free_file(folder, _file(label) or "proxy", entries)
        # double precision: map coordinates in float32 keep half a metre at 4 500 km
        write_mesh_ply(path, m["vertices"], m["faces"], double=True)
        entry = dict(old or {})
        entry.update({"name": label, "us": us or None, "area": area or None, "tipo": tipo,
                      "sito": (unit.data.get("sito") if unit is not None else None) or entry.get("sito"),
                      "file": str(path.relative_to(chunk.data_dir)), "volume_m3": m["volume_m3"],
                      "area_m2": m["area_m2"], "z_top": m["z_top"], "z_bottom": m["z_bottom"], "base": "blender",
                      "closed": m["closed"], "blender_object": name})
        if unit is not None or hypothesis is not None:
            entry["node_id"] = unit.id if unit is not None else hypothesis.node_id
        if hypothesis is not None or _virtual(unit, entry):
            entry["virtual"] = True
        for key in ("approximate", "unchecked"):
            entry.pop(key, None)
            if m[key]:
                entry[key] = True
        if m["approximate"]:
            report["unchecked" if m["unchecked"] else "approximate"].append(label)
        if old is not None:
            entries[entries.index(old)] = entry
            if "look" in entry:
                again.append((chunk, entry))
            report["replaced"].append(label)
            if old.get("id_media"):
                report["republish"].append(label)
        else:
            entries.append(entry)
        report["taken"].append(label)
        if not m["closed"]:
            report["open"].append(label)
        _done(glb, desc, raw)
    for c, entries in lists.values():
        c.meta["proxies"] = entries
    fresh: set[int] = set()
    every = [active, *(c for c in chunks if c is not active)]
    site_look.take(every + [c for c, _ in lists.values() if all(c is not d for d in every)], folders, report, fresh, matrix)
    for c, entry in again:
        if id(entry) not in fresh and any(e is entry for e in c.meta["proxies"]):
            site_look.drop(c, entry)
    progress(1.0, "proxy")
    return report


__all__ = ["INBOX", "inbox", "pending", "close_holes", "measure", "unit_for", "holders", "take"]
