"""What the assistant may change in the Blender scene, decided before Blender hears of it.

The model writes only in ``PPG Ricostruzioni`` (and the collections under it) and in ``PPG Contesto
ambientale``; every other object, collection, mesh and material of the file is read-only. The rule is an
allow-list of the tools of rust-blender-mcp 0.5.7: :func:`judge` knows each action it accepts and each field
of it, and refuses everything else - an unknown field, a name that is not in the listing, a pattern that
reaches one protected object - so that what is not understood is not sent.

:func:`read_scene` lists the scene. What says who may be changed comes from the structured part of the answers
wherever there is one; the two facts only the text has, the collections and the size of an object, are asked
without the custom properties, so that no text anybody can write shares the line with them, and a line that is
not exactly of its form stops everything.
"""
from __future__ import annotations

import contextlib
import copy
import json
import math
import re
import time
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field

import numpy as np
import shapely
from shapely.geometry import MultiPoint, MultiPolygon, Polygon

from . import recon_batter, recon_head, recon_regular, recon_shapes
from .texts import lang, t
from .texts import number as written

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"
LIVE = ("PPG Proxy", "PPG Rilievo", "PPG Camere")  # COLLECTIONS of blender_live.py, which only Blender can import
ILLUSTRATIVE = "illustrative"  # custom property of the objects of the context
LINK = "ppg_"  # the custom properties by which the live link knows its objects, and these tools their own
AXIS = "ppg_axis"  # on a solid that goes on from remains that lean, upright or as they do, or that leans: see leaning_axis
AMISS = 0.25  # of the volume that is missing on its plan: a solid on the remains that is further from it is told
STANDS = "ppg_stands"  # on a solid that stands on the head of the remains of a unit: see standing_on
REGULAR = "ppg_regular"  # on a solid whose plan was made regular, or was not because too much of it would move: see _Judge.even
ASPECT = "PPG aspetto "  # the materials of the two looks (blender_look.py): the plugin's, not of the assistant
SHOWS = "ppg_shows"  # on an empty that instances a collection, with its name: what it shows a second time, it could show tilted
CALL = "ppg_call"  # on a solid whose lean or regular plan the user may still choose, with a button of its card: the call that made it
USER = "user"  # who chose, in a mark: see leaning_axis and regularity
MADE = "ppg_made"  # on the materials made here, with their name: a copy made by the user has that of the first
PAGE = 500  # rows asked at a time
PAGES, SECONDS = 100, 90.0  # of one listing
MAX_STEPS = 100  # of one build: the server takes 200 and the tools add their own - a solid is three or four, and about 45 of them fit
MAX_CORNERS = 1000  # of an outline, and of a face
MAX_FACES = 2_000_000  # triangles a build may add, by a generous estimate; copies do not count
INSPECTS = 150  # names looked up in one call
NAME_BYTES = 63  # of a name in Blender


class Refused(Exception):
    """Something that is not done; the text is for the user and for the model."""


# -- the listing -----------------------------------------------------------------------------------

def _unread(name: str | None = None) -> Refused:
    if name is not None:
        return Refused(t("La riga di «{0}» nell'elenco della scena non si legge: nulla è stato modificato. Dagli un nome più semplice",
                         "The row of '{0}' in the listing of the scene cannot be read: nothing was changed. Give it a simpler name").format(name))
    return Refused(t("L'elenco della scena di Blender non si legge per intero: nulla è stato modificato",
                     "The listing of the Blender scene cannot be read in full: nothing was changed"))


def _collections(answer: dict) -> tuple[str, dict[str, dict]]:
    """The root collection of the scene and, by name, every collection of it: whether it is writable, of the
    context, of the plugin. A collection linked in two places is writable only if both places are."""
    try:
        rows = answer["data"]["view_layers"][0]["collections"]
        root, out, path = rows[0]["name"], {}, []
        for row in rows:
            name, depth = row["name"], row["depth"]
            if not isinstance(name, str) or not 0 <= depth <= len(path) or (depth == 0) != (not path):
                raise _unread()
            path[depth:] = [name]
            kind = {"parent": path[-2] if depth else None, "writable": not {*path} & {*LIVE} and (RECON in path or CONTEXT in path),
                    "context": CONTEXT in path, "ppg": bool({*path} & {RECON, CONTEXT, *LIVE})}
            old = out.setdefault(name, kind)
            out[name] = {**old, "writable": old["writable"] and kind["writable"], "context": old["context"] or kind["context"],
                         "ppg": old["ppg"] or kind["ppg"]}
    except (KeyError, IndexError, TypeError) as exc:
        raise _unread() from exc
    return root, out


def _pages(ask: Callable[[str, dict], dict], tool: str, arguments: dict, key: str, until: float):
    """The pages of a listing, as ``(text, rows)``, until the total it declares; raises when they do not add up."""
    seen, total = 0, None
    for _ in range(PAGES):
        answer = ask(tool, {**arguments, "limit": PAGE, "offset": seen})
        data = answer.get("data")
        rows = data.get(key) if isinstance(data, dict) else None
        if not isinstance(rows, list) or not isinstance(data.get("total"), int) or \
                not all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in rows):
            raise _unread()
        if total not in (None, data["total"]) or data.get("offset", seen) != seen:
            raise _unread()  # the scene changed meanwhile
        total = data["total"]
        seen += len(rows)
        yield str(answer.get("text", "")), rows
        if seen == total:
            return
        if not rows or seen > total or time.monotonic() > until:
            break
    raise _unread()


_TAIL = re.compile(r"(.*)\]  scale \(([^()]*)\)  dims \(([^()]*)\)(?:  \d+t (?:eval|base \(not evaluated: hidden\)))?", re.DOTALL)


def _size(scale: str, dims: str) -> list[float] | None:
    """The size of an object in its own space, None when it has none."""
    try:
        out = [float(d) / abs(float(k)) for k, d in zip(scale.split(", "), dims.split(", "), strict=True)]
    except (ValueError, ZeroDivisionError):
        return None
    return out if len(out) == 3 and all(map(math.isfinite, out)) else None


def _entry(line: str, row: dict, collections: dict) -> dict:
    """One object, from its line ``NAME  TYPE  in [A, B]  scale (..)  dims (..)``: nothing else is on it."""
    head = f"{row['name']}  {row.get('type')}  in ["
    found = _TAIL.fullmatch(line[len(head):]) if line.startswith(head) else None
    if found is None:
        raise _unread(row["name"])
    inside = found[1].split(", ") if found[1] else []
    # a name with ", " may be two: whoever may be in such a collection is protected
    clear = all(c in collections for c in inside) and not any(", " in c and c in found[1] for c in collections)
    kinds = [collections.get(c, {}) for c in inside]
    tris = row.get("tris", 0)
    return {"type": row.get("type"), "collections": inside, "ppg": any(c.get("ppg") for c in kinds),
            "context": any(c.get("context") for c in kinds), "writable": bool(kinds) and clear and all(c.get("writable") for c in kinds),
            "own_data": False, "data": None, "parent": None, "materials": [], "props": {}, "hung": [], "used_by": [],
            "hidden": row.get("tris_evaluated") is False,  # of a mesh: by itself or with its collection, however it was done
            "faces": tris if isinstance(tris, int) else 0, "size": _size(found[2], found[3])}


def _listed(ask: Callable, collections: dict, until: float) -> dict[str, dict]:
    """Every object of the scene, with its collections and custom properties."""
    objects: dict[str, dict] = {}
    order, twice = [], set()
    for text, rows in _pages(ask, "scene", {"fields": ["coll", "scale", "dims", "tris"]}, "objects", until):
        lines = text.split("\n")  # and not splitlines(): a name may hold U+2028, which is no end of a row here
        heads = [i for i, line in enumerate(lines) if re.fullmatch(r"objects \d+-\d+ of \d+:", line)]
        if rows and (len(heads) != 1 or len(lines) < heads[0] + 1 + len(rows)):
            raise _unread()
        for line, row in zip(lines[heads[0] + 1:] if rows else [], rows):
            name = row["name"]
            if name in objects:  # the one of a linked library has the name of another
                twice.add(name)
            objects[name] = _entry(line, row, collections)
            order.append(name)
        rest = lines[heads[0] + 1 + len(rows):] if rows else []
        if any(line and not line.startswith("... ") for line in rest):
            raise _unread()
    seen = []
    for _, rows in _pages(ask, "scene", {"fields": ["props"]}, "objects", until):
        for row in rows:
            seen.append(row["name"])
            o, props = objects.get(row["name"]), row.get("props")
            if o is None:
                raise _unread()
            o["props"] = props if isinstance(props, dict) else {}
            o["context"] = o["context"] or bool(o["props"].get(ILLUSTRATIVE))
            if not isinstance(props, dict) or {LINK + "file", LINK + "kind"} & {*props} or row["name"] in twice:
                o["writable"] = False
    if seen != order:
        raise _unread()  # the scene changed meanwhile
    return objects


def _ties(ask: Callable, objects: dict[str, dict]) -> None:
    """Parents, data and who else refers to the writable objects: what the server says would happen without them.
    The dry run of a deletion changes nothing."""
    names = [n for n, o in objects.items() if o["writable"]]
    if not names:
        return
    data = ask("object", {"action": "delete", "objects": names, "dry_run": True}).get("data")
    try:
        if data["dry_run"] is not True or sorted(i["name"] for i in data["objects"]) != sorted(names):
            raise _unread()
        for item in data["objects"]:
            o = objects[item["name"]]
            o["parent"], o["data"] = item["parent"], item["data"]
            # without the writable objects nobody else would use it
            o["own_data"] = item["data"] is None or item["data_removed"] is True
        for ref in data["references"]:
            objects[ref["object"]]["hung" if ref["kind"] == "child" else "used_by"].append(str(ref["by"]))
    except (KeyError, TypeError) as exc:
        raise _unread() from exc


def marked(text: str, key: str) -> str | None:
    """The custom property ``key`` in what ``inspect`` prints of a block; None when it is not there once."""
    found = [m[1] for m in (re.fullmatch(r' *\["' + key + r'"\]: "([^"]*)"', line) for line in text.split("\n")) if m]
    return found[0] if len(found) == 1 else None


def inspected(ask: Callable, targets: list[str]) -> list[tuple[bool, str]]:
    """What ``inspect`` answers to each target: whether it is there, and the text."""
    out = []
    for i in range(0, len(targets), INSPECTS):
        part = targets[i:i + INSPECTS]
        data = ask("batch", {"steps": [{"op": "inspect", "args": {"target": x, "depth": 0}} for x in part], "atomic": False}).get("data")
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or len(results) != len(part) or not all(isinstance(r, dict) for r in results):
            raise _unread()
        out += [(r.get("ok") is True, str(r.get("text"))) for r in results]
    return out


def absent(kind: str, name: str, answer: tuple[bool, str]) -> bool:
    """Whether ``answer`` of :func:`inspected` says that there is no such block."""
    return not answer[0] and answer[1].startswith(f"Invalid arguments: no {kind} named '{name}'")


def read_scene(ask: Callable[[str, dict], dict], mentioned: Iterable[str] = ()) -> dict:
    """The scene :func:`judge` judges on: ``root``, ``collections``, ``objects``, ``materials`` (by name, True when it
    was made here and nothing protected uses it). ``ask(tool, arguments)`` calls the server and raises when it fails;
    ``mentioned``: the texts of the request, as only the materials named there are looked into."""
    until = time.monotonic() + SECONDS
    root, collections = _collections(ask("scene", {"view_layer_action": "list"}))
    objects = _listed(ask, collections, until)
    _ties(ask, objects)
    materials: dict[str, bool] = {}
    free = []
    for _, rows in _pages(ask, "material", {"action": "list"}, "materials", until):
        for row in rows:
            name, users = row["name"], row.get("users")
            if not isinstance(users, list):
                raise _unread()
            twice = name in materials  # the one of a linked library has the name of another: which is which is not known
            materials[name] = False
            for user in users:
                if user in objects:
                    objects[user]["materials"].append(name)
            if twice:
                free = [n for n in free if n != name]
            elif row.get("user_count") == len(users) and all(objects.get(u, {}).get("writable") for u in users) and \
                    any(name in text for text in mentioned):
                free.append(name)
    for name, (there, text) in zip(free, inspected(ask, [f"material:{n}" for n in free])):
        materials[name] = there and marked(text, MADE) == name
    return {"root": root, "collections": collections, "objects": objects, "materials": materials}


# -- values ----------------------------------------------------------------------------------------

def said(check: Callable, it: str, en: str) -> Callable:
    """``check`` with what it wants in words, for who gave it something else."""
    check.wants = (it, en)
    return check


def wants(check) -> str:
    return t(*getattr(check, "wants", ("un valore di un altro tipo", "a value of another kind")))


def _number(low: float = -1e6, high: float = 1e6) -> Callable:
    def check(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and low <= v <= high
    return said(check, f"un numero da {low:g} a {high:g}", f"a number from {low:g} to {high:g}")


def _int(low: int, high: int) -> Callable:
    return said(lambda v: isinstance(v, int) and not isinstance(v, bool) and low <= v <= high,
                 f"un intero da {low} a {high}", f"an integer from {low} to {high}")


def _bool(v) -> bool:
    return isinstance(v, bool)


def _list(check: Callable, low: int = 0, high: int = 1000) -> Callable:
    it, en = getattr(check, "wants", ("valori", "values"))
    many = f"{low}" if low == high else f"{low}-{high}"
    return said(lambda v: isinstance(v, (list, tuple)) and low <= len(v) <= high and all(check(x) for x in v),
                 f"un elenco ({many}) di: {it}", f"a list ({many}) of: {en}")


def _text(v, size: int = 200) -> bool:
    return isinstance(v, str) and 0 < len(v) <= size and v.isprintable()


def _one(*values: str) -> Callable:
    check = said(lambda v: isinstance(v, str) and v in values, "uno tra " + ", ".join(values), "one of " + ", ".join(values))
    check.values = values
    return check


def _enum(v) -> bool:
    """A value of an enumeration of Blender."""
    return isinstance(v, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", v) is not None


said(_bool, "true o false", "true or false")
said(_text, "un testo breve su una riga", "a short text on one line")
said(_enum, "un valore di Blender, in maiuscolo", "a value of Blender, in capitals")


NUM, POS, UNIT = _number(), _number(0), _number(0, 1)
VEC3, VEC2 = said(_list(NUM, 3, 3), "[x, y, z]", "[x, y, z]"), said(_list(NUM, 2, 2), "[a, b]", "[a, b]")
COLOR = said(_list(UNIT, 3, 4), "[r, g, b] o [r, g, b, a] da 0 a 1", "[r, g, b] or [r, g, b, a] from 0 to 1")
NAMES = said(_list(lambda v: _text(v) and bool(v.strip()), 1, 1000), "un elenco di nomi", "a list of names")
_ANY = object()  # checked by the code of the action

# the options of the add operators that are only numbers and flags
_PRIMITIVE = {"size": POS, "radius": POS, "depth": POS, "radius1": POS, "radius2": POS, "major_radius": POS,
              "minor_radius": POS, "vertices": _int(3, 512), "segments": _int(3, 512), "ring_count": _int(3, 512),
              "major_segments": _int(3, 512), "minor_segments": _int(3, 512), "subdivisions": _int(1, 7),
              "x_subdivisions": _int(1, 500), "y_subdivisions": _int(1, 500), "end_fill_type": _enum, "fill_type": _enum}
# the names a model knows for those of bpy, kind by kind: what is not here is checked as it is
_ALIASES = {"cone": {"radius": "radius1", "bottom_radius": "radius1", "radius_bottom": "radius1", "base_radius": "radius1",
                     "top_radius": "radius2", "radius_top": "radius2", "height": "depth", "segments": "vertices"},
            "cylinder": {"height": "depth", "segments": "vertices"}, "circle": {"segments": "vertices"},
            "sphere": {"vertices": "segments", "rings": "ring_count"}}
_POINTS = _list(_list(NUM, 3, 4), 2, 5000)
_SPLINE = {"points": _POINTS, "type": _enum, "closed": _bool, "handles_left": _POINTS, "handles_right": _POINTS,
           "radius": lambda v: POS(v) or _list(POS, 1, 5000)(v), "tilt": lambda v: NUM(v) or _list(NUM, 1, 5000)(v)}
_KINDS = {**{k: _PRIMITIVE for k in ("cube", "plane", "circle", "sphere", "ico_sphere", "cylinder", "cone", "torus", "grid")},
          "empty": {"radius": POS},
          "text": {"body": lambda v: _text(v.replace("\n", " "), 1000) if isinstance(v, str) else False, "size": POS, "extrude": POS,
                   "align_x": _enum, "align_y": _enum},
          "curve": {"points": _POINTS, "spline_type": _enum, "closed": _bool, "bevel_depth": POS,
                    "bevel_resolution": _int(0, 32), "extrude": POS, "resolution_u": _int(1, 64), "profile": _ANY,
                    "splines": _list(lambda s: isinstance(s, dict) and "points" in s and
                                     all(k in _SPLINE and _SPLINE[k](v) for k, v in s.items()), 1, 200)},
          "instance": {"collection": _ANY}}

_MERGE = {"merge_threshold": POS}
_AXES = {"use_x": _bool, "use_y": _bool, "use_z": _bool}
_FLAGS3 = _list(_bool, 3, 3)
# the properties of the modifiers that are numbers, flags and enumerations; _ANY names an object, only read
MODIFIERS = {
    "ARRAY": {"count": _int(1, 1000), "use_relative_offset": _bool,
              "relative_offset_displace": VEC3, "use_constant_offset": _bool, "constant_offset_displace": VEC3,
              "use_object_offset": _bool, "use_merge_vertices": _bool, "offset_object": _ANY, "start_cap": _ANY,
              "end_cap": _ANY, **_MERGE},
    "BEVEL": {"width": POS, "segments": _int(1, 64), "affect": _enum, "limit_method": _enum, "angle_limit": POS,
              "profile": UNIT, "offset_type": _enum, "use_clamp_overlap": _bool},
    "BOOLEAN": {"object": _ANY, "operation": _enum, "solver": _enum, "use_self": _bool, "double_threshold": UNIT},
    "CAST": {"object": _ANY, "cast_type": _enum, "factor": NUM, "radius": POS, "size": POS, **_AXES},
    "CURVE": {"object": _ANY, "deform_axis": _enum},
    "DECIMATE": {"decimate_type": _enum, "ratio": UNIT, "iterations": _int(0, 100), "angle_limit": POS,
                 "use_collapse_triangulate": _bool},
    "EDGE_SPLIT": {"split_angle": POS, "use_edge_angle": _bool, "use_edge_sharp": _bool},
    "MIRROR": {"mirror_object": _ANY, "use_axis": _FLAGS3, "use_bisect_axis": _FLAGS3, "use_bisect_flip_axis": _FLAGS3,
               "use_clip": _bool, "use_mirror_merge": _bool, **_MERGE},
    "REMESH": {"mode": _enum, "voxel_size": _number(0.005), "octree_depth": _int(1, 9), "scale": UNIT,
               "use_smooth_shade": _bool, "adaptivity": POS},
    "SCREW": {"object": _ANY, "angle": NUM, "steps": _int(1, 512), "render_steps": _int(1, 512), "screw_offset": NUM,
              "iterations": _int(1, 100), "axis": _enum, "use_merge_vertices": _bool, "use_smooth_shade": _bool,
              "use_normal_calculate": _bool, **_MERGE},
    "SHRINKWRAP": {"target": _ANY, "auxiliary_target": _ANY, "wrap_method": _enum, "wrap_mode": _enum, "offset": NUM,
                   "use_project_x": _bool, "use_project_y": _bool, "use_project_z": _bool, "use_negative_direction": _bool,
                   "use_positive_direction": _bool, "project_limit": POS, "subsurf_levels": _int(0, 4)},
    "SIMPLE_DEFORM": {"origin": _ANY, "deform_method": _enum, "angle": NUM, "factor": NUM, "limits": VEC2,
                      "deform_axis": _enum, "lock_x": _bool, "lock_y": _bool, "lock_z": _bool},
    "SMOOTH": {"factor": NUM, "iterations": _int(0, 100), **_AXES},
    "SOLIDIFY": {"thickness": NUM, "offset": NUM, "solidify_mode": _enum, "use_even_offset": _bool, "use_rim": _bool,
                 "use_rim_only": _bool, "use_flip_normals": _bool, "use_quality_normals": _bool},
    "SUBSURF": {"levels": _int(0, 5), "render_levels": _int(0, 5), "subdivision_type": _enum, "use_limit_surface": _bool},
    "TRIANGULATE": {"quad_method": _enum, "ngon_method": _enum, "min_vertices": _int(4, 1000)},
    "WEIGHTED_NORMAL": {"weight": _int(1, 100), "keep_sharp": _bool, "mode": _enum},
    "WELD": {"mode": _enum, **_MERGE},
    "WIREFRAME": {"thickness": NUM, "offset": NUM, "use_replace": _bool, "use_even_offset": _bool, "use_boundary": _bool},
}


def _any_modifier(key: str) -> list:
    """The checks of a property on a modifier whose type is not told (the listing does not say it)."""
    return [m[key] for m in MODIFIERS.values() if key in m]


def _remeshed(size, cell: float) -> int:
    """Triangles of a surface of ``size`` rebuilt with cells of ``cell``, twice and a half those of its box."""
    a, b, c = size
    return int(10 * (a * b + b * c + c * a) / cell**2)


def _modified(kind: str | None, props: dict, faces: int, size) -> int | None:
    """Triangles after a modifier, rather too many than too few; None when its size would be needed and is not known.
    ``kind`` None: an existing one of unknown type, judged by the properties given."""
    def value(of: str, key: str, default):
        return props.get(key, default if kind == of else 0)

    levels = max(value("SUBSURF", "levels", 1), value("SUBSURF", "render_levels", 2))
    bevel = value("BEVEL", "segments", 1)
    steps = max(value("SCREW", "steps", 16), value("SCREW", "render_steps", 16))
    out = faces * max(1, value("ARRAY", "count", 2)) * 4**levels * (1 + 3 * bevel + bevel**2) * max(1, 3 * steps) * \
        (props.get("iterations", 1) if kind == "SCREW" or (kind is None and steps) else 1) * \
        2**sum(value("MIRROR", "use_axis", [True]) or []) * {"SOLIDIFY": 3, "WIREFRAME": 12}.get(kind, 1)
    if kind == "REMESH" or (kind is None and {"voxel_size", "octree_depth"} & {*props}):
        if props.get("mode", "VOXEL") != "VOXEL" or "octree_depth" in props:
            out = max(out, 12 * 4**props.get("octree_depth", 4))
        if props.get("mode", "VOXEL") == "VOXEL":
            if size is None:
                return None
            out = max(out, _remeshed(size, props.get("voxel_size", 0.1)))
    return out


def _created(kind: str, o: dict) -> tuple[int, list[float] | None]:
    """Triangles and size of a new object of ``kind`` with the options ``o``."""
    r, depth, side, n = o.get("radius", 1), o.get("depth", 2), o.get("size", 2), o.get("vertices", 32)
    if kind == "curve":
        splines = o.get("splines") or [{"points": o.get("points", [])}]
        around = 4 * (o.get("bevel_resolution", 4) + 2)
        return sum(len(x["points"]) for x in splines) * o.get("resolution_u", 12) * around * 2, None
    if kind in ("empty", "instance", "text"):
        return (200 * len(o.get("body", "Text")) if kind == "text" else 0), None
    cone = max(o.get("radius1", 1), o.get("radius2", 0))
    ring = o.get("major_radius", 1) + o.get("minor_radius", 0.25)
    return {"cube": (12, [side] * 3), "plane": (2, [side, side, 0]), "circle": (n, [2 * r, 2 * r, 0]),
            "grid": (2 * o.get("x_subdivisions", 10) * o.get("y_subdivisions", 10), [side, side, 0]),
            "sphere": (2 * o.get("segments", 32) * o.get("ring_count", 16), [2 * r] * 3),
            "ico_sphere": (20 * 4**(o.get("subdivisions", 2) - 1), [2 * r] * 3),
            "cylinder": (4 * n, [2 * r, 2 * r, depth]), "cone": (4 * n, [2 * cone, 2 * cone, depth]),
            "torus": (2 * o.get("major_segments", 48) * o.get("minor_segments", 12), [2 * ring] * 3)}[kind]


# the modifiers and the operations after which an object is not larger than before
_DEFORMS = {"CAST", "CURVE", "SCREW", "SHRINKWRAP", "SIMPLE_DEFORM"}  # the modifiers that move a wall aside, or bend it
_FOLLOWS = {"offset_object", "use_object_offset", "mirror_object"}  # and the properties that give a copy the tilt of another object
_BENDS = {k for kind in _DEFORMS for k in MODIFIERS[kind]} - {k for kind in {*MODIFIERS} - _DEFORMS for k in MODIFIERS[kind]} | _FOLLOWS | {"factor"}
_SHADES = {"shade_smooth", "shade_flat", "shade_auto", "set_sharp", "normals"}  # the mesh edits that leave a solid as its call made it
_SAME_SIZE = {"BEVEL", "SUBSURF", "DECIMATE", "TRIANGULATE", "WELD", "SMOOTH", "EDGE_SPLIT", "WEIGHTED_NORMAL", "REMESH"}
_ENLARGES = {"extrude", "inset", "boolean", "symmetrize"}


_PLACE = {"location": VEC3, "rotation": VEC3, "scale": VEC3}
_MODE = _one("move", "create")
# for each action the fields it takes; _ANY is checked where the action is judged
OBJECT = {
    "create": {"kind": _ANY, "name": _ANY, "options": _ANY, "parent": _ANY, "collection": _ANY, "material": _ANY,
               "yaw_only": _bool, **_PLACE},
    "transform": {"objects": NAMES, "relative": _bool, "yaw_only": _bool, **_PLACE},
    "duplicate": {"objects": NAMES, "name": _ANY, "collection": _ANY, "linked": _bool, "relative": _bool,
                  "yaw_only": _bool, **_PLACE},
    "delete": {"objects": NAMES, "include_children": _bool},
    "parent": {"objects": NAMES, "parent": _ANY},
    "join": {"objects": NAMES},
    "apply": {"objects": NAMES, "options": said(lambda v: isinstance(v, dict) and all(k in _PLACE and _bool(x) for k, x in v.items()),
                                                 "un oggetto con location, rotation, scale: true o false",
                                                 "an object with location, rotation, scale: true or false")},
    "origin": {"objects": NAMES, "origin": said(lambda v: VEC3(v) or _one("geometry", "bottom", "center_of_mass")(v),
                                                "[x, y, z] o uno tra geometry, bottom, center_of_mass",
                                                "[x, y, z] or one of geometry, bottom, center_of_mass")},
    "collection": {"objects": NAMES, "collection": _ANY, "parent": _ANY, "mode": _MODE,
                   "options": lambda v: isinstance(v, dict) and {*v} <= {"mode"} and _MODE(v.get("mode", "move"))},
    "visibility": {"objects": NAMES, "visible": _bool},
    "rename": {"objects": NAMES, "name": _ANY},
    "convert": {"objects": NAMES},
    "drop": {"objects": NAMES},
    "custom_props": {"objects": NAMES, "props": _ANY, "unset": _ANY},
    "drape": {"objects": NAMES, "surface": NAMES, "mode": _one("rigid_origin", "rigid_contact", "vertex_project"),
              "offset": NUM, "align_normal": _bool},
    "scatter": {"objects": NAMES, "surface": NAMES, "exclude": NAMES, "collection": _ANY, "count": _int(1, 1000),
                "seed": _int(0, 2**31), "scale_range": _list(_number(0.001, 1000), 2, 2), "yaw_range": VEC2, "min_spacing": POS,
                "align_normal": _bool, "linked": _bool},
}
MODIFIER = {
    "add": {"objects": NAMES, "type": _ANY, "name": _text, "props": _ANY, "viewport": _bool, "render": _bool},
    "set": {"objects": NAMES, "name": _text, "props": _ANY, "viewport": _bool, "render": _bool},
    "apply": {"objects": NAMES, "name": _text},
    "remove": {"objects": NAMES, "name": _text},
    "move": {"objects": NAMES, "name": _text, "index": _int(0, 100)},
}
_SELECT = {"domain": _one("face", "edge", "vert"), "indices": _list(_int(0, 10**8), 0, 20000), "material": _text,
           "bounds": _list(VEC3, 2, 2), "space": _one("world", "local")}
_PART = {"select": said(lambda v: isinstance(v, dict) and all(k in _SELECT and _SELECT[k](x) for k, x in v.items()),
                         "un oggetto con domain (face, edge o vert) e indices, o material, o bounds [[x, y, z], [x, y, z]] con space",
                         "an object with domain (face, edge or vert) and indices, or material, or bounds [[x, y, z], [x, y, z]] with space")}
_NORMALS = {"preserve_normals": _bool}
MESH_EDIT = {op: {"objects": NAMES, **more} for op, more in {
    "set_geometry": {"verts": _list(VEC3, 1, 20000), "faces": _list(_list(_int(0, 20000), 3, 1000), 0, 40000),
                     "edges": _list(_list(_int(0, 20000), 2, 2), 0, 40000), "uvs": _list(VEC2, 0, 160000), "smooth": _bool,
                     "collection": _ANY, "material": _ANY, "location": VEC3},
    "merge": {"distance": POS, **_PART}, "normals": _PART, "flip": _PART, "triangulate": {**_NORMALS, **_PART},
    "quads": {"angle": POS, **_NORMALS, **_PART},
    "decimate": {"ratio": UNIT, "target_tris": _int(1, 10**8), "angle": POS, **_NORMALS},
    "subdivide": {"levels": _int(1, 4), "mode": _one("simple")}, "remesh": {"voxel_size": _number(0.005)},
    "fill_holes": _PART, "delete_loose": {}, "degenerate": {"distance": POS}, "dissolve": {"angle": POS, **_NORMALS, **_PART},
    "shade_smooth": _PART, "shade_flat": _PART, "shade_auto": {"angle": POS, **_NORMALS}, "convex_hull": {},
    "boolean": {"other": _ANY, "keep_other": _bool, "keep_modifier": _bool, "mode": _one("union", "difference", "intersect"),
                "solver": _one("EXACT", "FAST", "MANIFOLD")},
    "symmetrize": {"mode": _enum, "distance": POS}, "separate_loose": {}, "separate_material": {},
    "extrude": {"distance": NUM, "delta": VEC3, "individual": _bool, **_PART},
    "inset": {"distance": NUM, "depth": NUM, "individual": _bool, **_PART},
    "bevel": {"distance": POS, "segments": _int(1, 64), "profile": UNIT, **_PART},
    "set_face_material": {"material": _ANY, **_PART}, "set_sharp": {"angle": POS, "mode": _one("clear"), **_PART},
}.items()}
_FLAT = said(lambda v: VEC2(v) or VEC3(v), "[x, y]", "[x, y]")
_OUTLINE = said(lambda v: _text(v) or _list(_FLAT, 3, 10**6)(v), "il nome del proxy di un'unità o un elenco di [x, y]; un cerchio o un suo tratto va in «ring», un arco in «arch»",
                 "the name of the proxy of a unit or a list of [x, y]; a circle or a stretch of one goes in 'ring', an arch in 'arch'")
_TURN = {"inner": _number(0.001), "outer": _number(0.001), "from": NUM, "to": NUM}
_CURVES = {"ring": {"centre": _FLAT, **_TURN}, "arch": {"centre": VEC3, "along": _FLAT, "depth": _number(0.001), **_TURN}}
_OVAL = {"centre": _FLAT, "axes": said(_list(_number(0.001), 2, 2), "[semiasse lungo l'azimut, semiasse di traverso] in metri",
                                       "[semi-axis along the azimuth, semi-axis across] in metres"),
         "azimuth": NUM, "thickness": _number(0.001)}
_PATH = {"points": said(_list(_FLAT, 2, 1000), "un elenco di almeno due [x, y]", "a list of at least two [x, y]"), "thickness": _number(0.001),
         "closed": said(_bool, "true o false", "true or false")}
_TOP = {"along": said(_list(VEC3, 2, 2), "due punti [[x, y, z], [x, y, z]]", "two points [[x, y, z], [x, y, z]]"),
        "plane": said(_list(VEC3, 3, 3), "tre punti [[x, y, z], [x, y, z], [x, y, z]]", "three points [[x, y, z], [x, y, z], [x, y, z]]"),
        "over": NAMES, "offset": NUM, "spacing": _number(0.05, 50)}
TOP_SPACING = 0.5  # metres between the corners of a top that follows the ground
_LEAN = _number(-60, 60)
_BATTER = said(lambda v: _LEAN(v) or _list(_LEAN, 2, 2)(v), "i gradi dalla verticale delle facce esterne, o [esterne, interne], da -60 a 60",
               "the degrees from the vertical of the outer faces, or [outer, inner], from -60 to 60")
_TILT = _ANY  # the user's, never the model's: see _Judge.aside
# the shapes of the plugin, made of an object and its mesh: what takes the model many tries to list corner by corner
SHAPES = {"solid": {"name": _ANY, "outline": _OUTLINE, "ring": _ANY, "arch": _ANY, "oval": _ANY, "path": _ANY, "on": said(_text, "il nome del proxy di un'unità", "the name of the proxy of a unit"),
                    "faces": said(lambda v: v in ("upright", "trace", "follow"), "upright, trace o follow", "upright, trace or follow"), "top": _ANY, "z": said(_list(NUM, 2, 2), "[base, sommità]", "[bottom, top]"), "batter": _BATTER,
                    "lean": _TILT, "regular": said(_bool, "true o false", "true or false")},
          "surface": {"name": _ANY, "outline": _OUTLINE, "offset": NUM, "over": NAMES, "spacing": _number(0.01, 10)}}
_SURFACE = {"base_color": COLOR, "metallic": UNIT, "roughness": UNIT, "emission": COLOR, "emission_strength": _number(0, 1000),
            "alpha": UNIT, "transmission": UNIT, "ior": _number(0, 10)}
MATERIAL = {
    "set": {"name": _ANY, "objects": NAMES, "slot": _int(0, 100), **_SURFACE},
    "assign": {"name": _ANY, "objects": NAMES, "slot": _int(0, 100)},
    "replace": {"name": _ANY, "replace_with": _ANY, "objects": NAMES},
}
# the properties ``set`` writes; the ones of _MOVES move what hangs from the object
_MOVES = {"location": NUM, "rotation_euler": NUM, "scale": NUM, "dimensions": POS}
_OBJECT_SET = {"hide_render": _bool, "hide_viewport": _bool, "hide_select": _bool, "show_name": _bool, "show_wire": _bool,
               "display_type": _enum, "color": _list(UNIT, 4, 4), "empty_display_size": POS, "empty_display_type": _enum}
_MATERIAL_SET = {"diffuse_color": _list(UNIT, 4, 4), "roughness": UNIT, "metallic": UNIT, "use_backface_culling": _bool}
_RAY = {"origin": VEC3, "direction": VEC3, "max_distance": POS}
MEASURE = {"action": _one("bounds", "distance", "raycast", "overlaps", "islands", "nearest", "camera_pick", "surface_sample",
                          "section", "placement", "check"),
           "objects": NAMES, "points": _list(VEC3, 1, 200), "pixels": _list(_list(UNIT, 2, 2), 1, 200), "camera": _text,
           "rays": _list(lambda r: isinstance(r, dict) and "origin" in r and all(k in _RAY and _RAY[k](v) for k, v in r.items()), 1, 200),
           "bounds": _list(VEC3, 2, 2), "spacing": _number(0.0001), "ground": NAMES, "exclude": NAMES, "max_tilt_deg": POS,
           "tolerance": POS, "profile": _one("general", "game", "print", "scene", "heavy"), "evaluated": _bool,
           "limit": _int(1, 200), "offset": _int(0, 10**6), **_RAY}
_POSE = {"eye": VEC3, "target": VEC3, "lens": _number(1, 1000)}
_CUT = {"point": VEC3, "normal": VEC3}
LOOK = {"view": _one("angles", "camera", "viewpoints", "cameras", "pose", "section"), "targets": NAMES, "isolate": _bool,
        "angles": _list(_one("front", "back", "left", "right", "top", "bottom", "iso", "iso_back"), 1, 8),
        "shading": _one("solid", "material", "xray", "clay", "material_id"), "labels": _bool,
        "pose": lambda v: isinstance(v, dict) and {"eye", "target"} <= {*v} and all(k in _POSE and _POSE[k](x) for k, x in v.items()),
        "section": lambda v: isinstance(v, dict) and {*v} == {*_CUT} and all(_CUT[k](x) for k, x in v.items())}
CHANGES = ("object", "modifier", "mesh_edit", "set", "material", *SHAPES)  # what a build is made of, besides measures


def fields(arguments, table: dict, what: str) -> dict:
    """``arguments`` when each of them is in ``table`` with a value it takes; refused otherwise."""
    if not isinstance(arguments, dict):
        raise Refused(t("{0}: gli argomenti non sono un oggetto JSON", "{0}: the arguments are not a JSON object").format(what))
    for key, value in arguments.items():
        if key not in table:
            raise Refused(t("{0}: il campo «{1}» non è tra quelli offerti ({2})", "{0}: the field '{1}' is not among the offered ones ({2})")
                          .format(what, str(key)[:60], ", ".join(table)))
        if table[key] is not _ANY and not table[key](value):
            raise Refused(t("{0}: «{1}» vuole {2}", "{0}: '{1}' wants {2}").format(what, key, wants(table[key])))
    return arguments


# -- what a model means ----------------------------------------------------------------------------

_ACTIONS = {"object": ("action", OBJECT), "modifier": ("action", MODIFIER), "mesh_edit": ("op", MESH_EDIT), "material": ("action", MATERIAL)}


def _parsed(value):
    """An object written as JSON text, as the object."""
    if isinstance(value, str) and value.lstrip().startswith("{"):
        with contextlib.suppress(ValueError):
            return json.loads(value)
    return value


def tidy(arguments, table: dict):
    """``arguments`` with the slips that have one meaning put right: a name where a list of names goes, capitals."""
    if not isinstance(arguments, dict):
        return arguments
    out = {**arguments}
    if "objects" in table and "object" not in table and "objects" not in out and isinstance(out.get("object"), str):
        out["objects"] = out.pop("object")
    for key, value in out.items():
        check = table.get(key) if isinstance(key, str) else None
        if check is NAMES and isinstance(value, str):
            out[key] = [value]
        elif isinstance(value, str) and value not in getattr(check, "values", (value,)):
            out[key] = next((v for v in check.values if v.casefold() == value.casefold()), value)
    return out


def meant(tool, arguments) -> tuple:
    """A step as it was meant: an action given in place of its tool, arguments as JSON text, and :func:`tidy`. It is
    judged afterwards like any other."""
    arguments = _parsed(arguments)
    if not isinstance(tool, str) or not isinstance(arguments, dict):
        return tool, arguments
    if tool not in (*CHANGES, "measure", "batch"):
        homes = [(name, key) for name, (key, table) in _ACTIONS.items() if tool in table]
        if len(homes) == 1 and homes[0][1] not in arguments:
            arguments = {homes[0][1]: tool, **arguments}
            tool = homes[0][0]
    if tool == "batch":
        steps = arguments.get("steps")
        if isinstance(steps, list):
            steps = [dict(zip(("op", "args"), meant(s.get("op"), s.get("args")))) if isinstance(s, dict) and {*s} == {"op", "args"} else s
                     for s in map(_parsed, steps)]
            arguments = {**arguments, "steps": steps}
        return tool, arguments
    if tool in _ACTIONS:
        key, tables = _ACTIONS[tool]
        table = tables.get(arguments.get(key)) if isinstance(arguments.get(key), str) else None
    else:
        table = MEASURE if tool == "measure" else SHAPES.get(tool)
    return tool, tidy(arguments, table or {})


def matches(pattern: str, name: str) -> bool:
    """The glob of the server: ``*`` and ``?``, whatever the case."""
    parts = (".*" if c == "*" else "." if c == "?" else re.escape(c) for c in re.sub(r"\*+", "*", pattern.lower()))
    return re.fullmatch("".join(parts), name.lower(), re.DOTALL) is not None


# -- the judge -------------------------------------------------------------------------------------

@dataclass
class Plan:
    """What may be sent: the steps with the names in place of the patterns, and what they leave."""

    steps: list[dict] = field(default_factory=list)  # {"op", "args"}, and "step" on those of the model
    names: list[str] = field(default_factory=list)  # the new objects: free in the whole file, or they are not these
    renamed: dict[str, str] = field(default_factory=dict)  # new name -> the one in the listing
    objects: dict[str, dict] = field(default_factory=dict)  # after the steps
    notes: list[str] = field(default_factory=list)  # what is not as it was asked, for the model and the user
    hangs: float = 0.0  # metres along which the solids that stand on remains have the ground below their bottom
    amiss: bool = False  # one of those is far from what is missing on its plan


def with_shapes() -> None:
    """Refused, in plain words, where the shapes cannot be made nor the plans read."""
    if found := recon_shapes.older():
        raise Refused(t("Per le forme e le piante serve shapely 2.1 o successivo, e qui c'è la {0}: aggiorna il programma (con pip: pip install -U shapely)",
                        "The shapes and the plans need shapely 2.1 or later, and this is {0}: update the program (with pip: pip install -U shapely)").format(found))


def reserved(name: str) -> bool:
    """Whether ``name`` is, or reads as, one of the collections of the plugin, or a material of its looks."""
    plain = unicodedata.normalize("NFKC", name).strip().casefold()
    return plain in {n.casefold() for n in (RECON, CONTEXT, *LIVE)} or plain.startswith(ASPECT.casefold())


def _cm(metres: float) -> int | str:
    return max(1, math.ceil(metres * 100 - 1e-6)) if math.isfinite(metres) else "-"


_COMPASS = {"n": ("nord", "north"), "ne": ("nord-est", "north-east"), "e": ("est", "east"), "se": ("sud-est", "south-east"),
            "s": ("sud", "south"), "sw": ("sud-ovest", "south-west"), "w": ("ovest", "west"), "nw": ("nord-ovest", "north-west")}


def _where(place: dict) -> str:
    """In words, a :class:`.recon_regular.Place`."""
    side, end, ring, part = (t(*_COMPASS.get(place[k], (place[k],) * 2)) for k in ("side", "end", "ring", "part"))
    ring = t("della faccia esterna", "of the outer face") if not ring else t("del vano", "of the room") if ring == "." else \
        t("del vano a {0}", "of the room to the {0}").format(ring)
    ring += t(" nel tratto a {0}", " in the stretch to the {0}").format(part) if part else ""
    along = written(place["along"], 1)
    if end:
        return t("sul lato {0} {1}, a {2} m dal capo {3}", "on the {0} side {1}, {2} m from its {3} end").format(side, ring, along, end)
    return t("sulla curva {1}, a {0}, {2} m da est in senso antiorario", "on the curve {1}, to the {0}, {2} m anticlockwise from the east").format(side, ring, along)


def _by(mark: dict) -> str:
    return t(" (scelta dell'utente)", " (the user's choice)") if mark.get("by") == USER else ""


def regularity(mark: dict) -> str:
    """In words, what was done to the uneven plan of a solid: how far it was moved, or would be, and where."""
    place = _where(mark["place"]) if mark.get("place") else ""
    if mark["made"]:
        return t("Pianta regolarizzata, scarto massimo {0} cm, medio {1} cm dai resti", "Plan made regular, at most {0} cm from the remains, {1} cm on average").format(
            _cm(mark["greatest_m"]), _cm(mark["mean_m"])) + (t(": può aver chiuso una rientranza o una sporgenza {0}", ": it may have closed a recess or a projection {0}").format(place) if place else "") + _by(mark)
    return t("Pianta lasciata com'è nei resti: una forma regolare la sposterebbe fino a {0} cm {1}: forse una rientranza o una sporgenza, o una pietra caduta; così le irregolarità dei resti salgono per tutta l'altezza",
             "Plan left as it is in the remains: a regular shape would move it by up to {0} cm {1}: perhaps a recess or a projection, or a fallen stone; so the bumps of the remains go up the whole height").format(_cm(mark["greatest_m"]), place)


def a_regularity(mark) -> bool:
    """Whether ``mark`` is one that :func:`regularity` reads: it goes through a file of Blender and one of the project."""
    measure = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)  # noqa: E731
    if not isinstance(mark, dict) or not isinstance(mark.get("made"), bool) or not measure(mark.get("greatest_m")) or mark["made"] and not measure(mark.get("mean_m")) or \
            mark.get("by", USER) != USER:
        return False
    place = mark.get("place")
    return mark["made"] if place is None else isinstance(place, dict) and all(isinstance(place.get(k), str) for k in ("side", "end", "ring", "part")) and \
        measure(place.get("along"))


def compass(towards: float) -> str:
    """The direction in words, from its bearing: degrees from north, clockwise."""
    return t(*_COMPASS[("n", "ne", "e", "se", "s", "sw", "w", "nw")[round(towards / 45) % 8]])


def _short(way: str) -> str:
    """A direction of :data:`_COMPASS` in letters: NE, SO."""
    return way.upper() if lang() == "en" else way.upper().replace("W", "O")


def to_follow(mark: dict) -> bool:
    """Whether the user may still have a solid follow the remains it was raised upright on: they lean by a number of degrees."""
    return mark["follows"] is False and not mark.get("least")


def to_even(mark: dict) -> bool:
    """Whether the user may still have the plan of a solid made regular: it was left as it is."""
    return not mark["made"] and bool(mark.get("greatest_m"))


def follow_button(mark: dict) -> str:
    """The button of a card that has a solid follow the remains: how much they lean, and where."""
    return t("Segui l'asse dei resti ({0}° verso {1})", "Follow the axis of the remains ({0}° to {1})").format(
        written(mark["degrees"], 1), _short(("n", "ne", "e", "se", "s", "sw", "w", "nw")[round(mark["towards"] / 45) % 8]))


def even_button(mark: dict) -> str:
    """The button of a card that makes the plan of a solid regular: how far it moves it, and where."""
    side = (mark.get("place") or {}).get("side")
    where = t(" a {0}", " to the {0}").format(_short(side)) if side in _COMPASS else ""
    return t("Regolarizza la pianta (sposta fino a {0} cm{1})", "Make the plan regular (moves it by up to {0} cm{1})").format(_cm(mark["greatest_m"]), where)


def leaning_by(degrees: float, towards: float, least: float | None = None) -> str:
    """So many degrees to a direction; from ``least`` when the survey says no more."""
    return t("fra {0} e {1} gradi verso {2}", "by between {0} and {1} degrees to the {2}").format(written(least, 0), written(degrees, 0), compass(towards)) if least else \
        t("di circa {0} gradi verso {1}", "by about {0} degrees to the {1}").format(written(degrees, 0), compass(towards))


def leaning_axis(mark: dict) -> str:
    """In words, how the axis of a solid stands: ``follows`` that of remains that lean or not, or leans as it was asked (None)."""
    how = f"{leaning_by(mark['degrees'], mark['towards'], mark.get('least'))} ({t('azimut', 'bearing')} {written(mark['towards'] % 360, 0)}°)"
    if mark["follows"] is None:
        return t("Inclinato {0}", "Leaning {0}").format(how)
    return t("Segue l'inclinazione dei resti, che pendono {0}", "It follows the remains, which lean {0}").format(how) + _by(mark) if mark["follows"] else \
        t("Alzato diritto: i resti pendono {0}", "Raised upright: the remains lean {0}").format(how)


def an_axis(mark) -> bool:
    """Whether ``mark`` is one that :func:`leaning_axis` reads."""
    return isinstance(mark, dict) and (mark.get("follows") is None or isinstance(mark["follows"], bool)) and "follows" in mark and mark.get("by", USER) == USER and \
        all(isinstance(v := mark.get(k), (int, float)) and not isinstance(v, bool) and math.isfinite(v) for k in ("degrees", "towards", "since", *(["least"] if "least" in mark else [])))


def _thick(mark: dict) -> str:
    """In words, the thickness of a wall traced on both its faces, and for how long its inner one is not preserved."""
    thick = mark.get("thick_m")
    said_ = t(", spessore {0} m (minimo / mediana / massimo)", ", thickness {0} m (least / median / most)").format(" / ".join(written(v, 2) for v in thick)) if thick else ""
    if mark.get("joined_m", [0])[0] >= 0.5:
        said_ += t(", faccia interna non letta, e raccordata, per {0} m su {1}", ", its inner face not read, and joined, along {0} m of {1}").format(
            written(mark["joined_m"][0], 1), written(mark["joined_m"][1], 1))
    if mark.get("fallen_m", 0) >= 0.5:
        said_ += t(", una delle facce caduta per {0} m, rimessa alla distanza dall'altra che ha accanto", ", one of its faces fallen along {0} m, put back as far from the other as it is beside it").format(
            written(mark["fallen_m"], 1))
    return said_


def amiss(mark: dict) -> str:
    """The warning on a solid whose volume is far from that of its plan up to its top, "" when it is not."""
    return t("ATTENZIONE: il solido è di {0} m³, ma sulla sua pianta, dalla testa dei resti alla sommità, ne mancano {1}: o la pianta data non è quella dei resti (più larga, o spostata), o il solido è sbagliato. Guardalo in Blender prima di accettarlo",
             "WARNING: the solid is of {0} m³, but on its plan, from the head of the remains to the top, {1} are missing: either the plan given is not that of the remains (wider, or moved), or the solid is wrong. Look at it in Blender before accepting it").format(
        *(written(v, 1) for v in mark["amiss_m3"])) if mark.get("amiss_m3") else ""


def standing_on(mark: dict) -> str:
    """In words, how a solid stands on the head of its remains."""
    return _stands(mark) + (t("; dietro il paramento su cui è la pianta i resti sono più alti, fino a {0} m, rientrati di {1} cm: se quella è una faccia vera, disegna la pianta su di essa",
                              "; behind the facing the plan is on, the remains stand higher by up to {0} m, set back {1} cm: if that is a true face, draw the plan on it").format(
        written(mark["behind_m"][0], 1), written(100 * mark["behind_m"][1], 0)) if mark.get("behind_m") else "") + (f". {said_}" if (said_ := amiss(mark)) else "")


def _stands(mark: dict) -> str:
    """:func:`standing_on`, without what is to be looked at."""
    said_ = t("Poggia sulla testa dei resti di {0}, letta {1}: facce conservate seguite per il {2}% del contorno, luce al piede {3} cm, incastro {4} cm (95% / massimo)",
             "It stands on the head of the remains of {0}, read {1}: preserved faces followed along {2}% of the outline, gap at the foot {3} cm, sunk {4} cm (95% / most)").format(
        mark["unit"], t("dal rilievo", "from the survey") if mark.get("source") == "survey" else t("dal proxy", "from the proxy"), written(100 * mark["found"], 0),
        *(" / ".join(written(100 * mark[k], 0) for k in (f"{what}_m", f"{what}_most_m") if k in mark) for what in ("gap", "overlap")))
    if not mark.get("upright"):
        return said_
    cm = lambda values: " / ".join(written(100 * v, 0) for v in values)  # noqa: E731
    if mark.get("traced_m") is not None:
        said_ += t("; pianta ricalcata sul bordo conservato, spostata al più di {0} cm da quella data{1}",
                   "; plan traced on the preserved edge, moved by {0} cm at most from the one given{1}").format(written(100 * mark["traced_m"], 0), _thick(mark))
    return said_ + t("; facce verticali: risega dei resti in vista {0} cm, sporgenza sui resti {1} cm (mediana / 95% / massimo), pianta rientrata al più di {2} cm per non sporgere",
                     "; upright faces: ledge of the remains in sight {0} cm, overhang {1} cm (median / 95% / most), plan brought in by {2} cm at most so as not to hang").format(
        cm(mark["ledge_m"]), cm(mark["hang_m"]), written(100 * mark["into_m"], 0))


def a_standing(mark) -> bool:
    """Whether ``mark`` is one that :func:`standing_on` reads."""
    if not isinstance(mark, dict) or not isinstance(mark.get("unit"), str):
        return False
    numbers = [mark.get(k) for k in ("found", "gap_m", "overlap_m")] + [mark[k] for k in ("gap_most_m", "overlap_most_m", "fallen_m") if k in mark]
    for k, size in (("thick_m", 3), ("joined_m", 2), ("behind_m", 2), ("amiss_m3", 2)):
        if k in mark:
            if not isinstance(mark[k], list) or len(mark[k]) != size:
                return False
            numbers += mark[k]
    if mark.get("upright"):
        three = [mark.get(k) for k in ("ledge_m", "hang_m")]
        if not all(isinstance(v, list) and len(v) == 3 for v in three):
            return False
        numbers += [mark.get("into_m"), *three[0], *three[1], *([mark["traced_m"]] if "traced_m" in mark else [])]
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in numbers)


def _lower(text: str) -> str:
    return text[:1].lower() + text[1:]


class _Judge:
    def __init__(self, scene: dict, into: str | None, outline: Callable[[str, float | None], tuple] | None = None,
                 axis: Callable[[str], recon_batter.Lean | None] | None = None, allowed: Callable[[str, str], bool] | None = None,
                 below: Callable[[Polygon, float], str | None] | None = None, ground: Callable[[list[str], np.ndarray], np.ndarray] | None = None,
                 head: Callable[[str, tuple], tuple] | None = None):
        self.head = head
        self.outline, self.axis, self.allowed, self.stands = outline, axis or (lambda name: None), allowed or (lambda what, unit: False), below or (lambda plan, z: None)
        self.ground = ground
        scene = copy.deepcopy(scene)
        self.objects: dict[str, dict] = scene.get("objects") or {}
        self.collections = {k: v if isinstance(v, dict) else {"writable": v is True, "context": k == CONTEXT}
                            for k, v in (scene.get("collections") or {}).items()}
        self.materials: dict[str, bool] = scene.get("materials") or {}
        self.into, self.plan = into, Plan(objects=self.objects)
        self.listed = frozenset(self.objects)
        self.after: list[dict] = []  # what marks the result of the step, right after it
        self.added = 0  # triangles
        self.evened: dict[tuple, recon_regular.Found | recon_regular.Irregular] = {}  # a batch may build many solids on one plan
        self.off: dict | None = None  # what was done to the plan of the solid being made: see :meth:`even`
        self.stood: dict | None = None  # and how its axis stands: see :meth:`aside`
        self.rests: dict | None = None  # and how it stands on its remains: see :meth:`standing`

    # -- names ---------------------------------------------------------------------------------

    def find(self, patterns, what: str = "objects") -> list[str]:
        """The objects named, each pattern as the server expands it."""
        if not NAMES(patterns):
            raise Refused(t("«{0}» vuole un elenco di nomi", "'{0}' wants a list of names").format(what))
        out: dict[str, None] = {}
        for pattern in patterns:
            if pattern in self.objects:
                out[pattern] = None
                continue
            found = [n for n in self.objects if matches(pattern, n)] if re.search(r"[*?]", pattern) else []
            if not found:
                raise Refused(t("«{0}» non c'è nella scena", "'{0}' is not in the scene").format(pattern[:80]))
            out.update(dict.fromkeys(found))
        return list(out)

    def own(self, patterns) -> list[str]:
        """The objects named, all of them writable."""
        names = self.find(patterns)
        for name in names:
            if self.objects[name].get("writable") is not True:
                raise Refused(t("«{0}» è in sola lettura: si modificano solo gli oggetti in {1} e in {2}",
                                "'{0}' is read-only: only the objects in {1} and in {2} are changed").format(name, RECON, CONTEXT))
        return names

    def one(self, name, what: str) -> str:
        if not isinstance(name, str) or not name:
            raise Refused(t("«{0}» vuole il nome di un oggetto", "'{0}' wants the name of an object").format(what))
        found = self.find([name], what)
        if len(found) != 1:
            raise Refused(t("«{0}» vuole un oggetto solo", "'{0}' wants one object only").format(what))
        return found[0]

    def own_data(self, names: list[str]) -> None:
        for name in names:
            if self.objects[name].get("own_data") is not True:
                raise Refused(t("I dati (mesh) di «{0}» sono anche di oggetti in sola lettura: lavora su una copia",
                                "The data (mesh) of '{0}' also belong to read-only objects: work on a copy").format(name))

    def below(self, names: list[str]) -> list[str]:
        """What hangs from the objects, refused when something protected does."""
        out, todo = dict.fromkeys(names), list(names)
        while todo:
            parent = todo.pop()
            hung = self.objects[parent].get("hung") or [n for n, o in self.objects.items() if o.get("parent") == parent and o.get("writable") is not True]
            if hung:
                raise Refused(t("«{0}», in sola lettura, dipende dagli oggetti da modificare («{1}»)",
                                "'{0}', which is read-only, depends on the objects to change ('{1}')").format(hung[0], parent))
            for name, o in self.objects.items():
                if o.get("parent") == parent and name not in out:
                    out[name] = None
                    todo.append(name)
        return [n for n in out if n not in names]

    def consumed(self, names: list[str]) -> None:
        """Objects that will not be there any more: nobody else's modifier, constraint or instance may need them."""
        for name in names:
            used = self.objects[name].get("used_by")
            if used:
                raise Refused(t("«{0}» serve a «{1}», in sola lettura (modificatore, vincolo o istanza): non si toglie",
                                "'{0}' is needed by '{1}', which is read-only (modifier, constraint or instance): it is not taken away").format(name, used[0]))

    def grow(self, name: str, faces: int | None, times: float = 1) -> None:
        """``name`` will have ``faces`` triangles; refused when the build adds more than it is reasonable."""
        o = self.objects[name]
        if faces is None:
            raise Refused(t("La misura di «{0}» cambia in questa stessa costruzione: fai il remesh in una costruzione a parte",
                            "The size of '{0}' changes in this same build: do the remesh in a build of its own").format(name))
        self.added += int(max(0, faces - o.get("faces", 0)) * times)
        o["faces"] = faces
        self.reasonable()

    def reasonable(self) -> None:
        if self.added > MAX_FACES:
            raise Refused(t("La costruzione aggiungerebbe circa {0} facce, più di {1}: usa celle più grandi, meno copie o meno "
                            "suddivisioni; se l'oggetto è già pesante, decima una copia in una costruzione a parte e poi usa quella copia",
                            "The build would add about {0} faces, more than {1}: use larger cells, fewer copies or fewer "
                            "subdivisions; when the object is heavy already, decimate a copy in a build of its own, then use that copy")
                          .format(f"{self.added:,}", f"{MAX_FACES:,}"))

    def new_name(self, name, what: str = "name") -> str:
        if not isinstance(name, str) or not name or name != name.strip() or not name.isprintable() or \
                re.search(r'[*?"\\\[\]]|, |  ', name) or len(name.encode()) > NAME_BYTES:
            raise Refused(t("«{0}» vuole un nome nuovo di al più {1} byte, senza * ? \" \\ [ ] né virgole",
                            "'{0}' wants a new name of at most {1} bytes, without * ? \" \\ [ ] or commas").format(what, NAME_BYTES))
        if reserved(name):
            raise Refused(t("Il nome «{0}» è riservato", "The name '{0}' is reserved").format(name))
        return name

    def free_name(self, name) -> str:
        name = self.new_name(name)
        if name in self.listed and name not in self.plan.names and self.objects.get(name, {"writable": True}).get("writable"):
            raise Refused(t("«{0}» c'è già: per rifarlo con lo stesso nome prima toglilo con una build a sé (object, action delete), poi costruiscilo di nuovo; "
                            "se è un altro oggetto, dagli un altro nome", "'{0}' is already there: to make it again under the same name remove it first with a build of "
                            "its own (object, action delete), then build it again; if it is another object, give it another name").format(name))
        if name in self.objects or name in self.listed or name in self.plan.names:
            raise Refused(t("Il nome «{0}» è già in uso, o lo era prima in questa costruzione: scegline un altro",
                            "The name '{0}' is already used, or was earlier in this build: choose another").format(name))
        return name

    def place(self, args: dict) -> str:
        """The collection new objects go to, written into ``args``."""
        name = args.get("collection", self.into)
        if not isinstance(name, str) or self.collections.get(name, {}).get("writable") is not True:
            raise Refused(t("Gli oggetti nuovi vanno in {0} (o nelle sue collezioni) o in {1}, non in «{2}»",
                            "New objects go into {0} (or its collections) or into {1}, not into '{2}'").format(RECON, CONTEXT, str(name)[:80]))
        args["collection"] = name
        return name

    def same_kind(self, names: list[str], collection: str) -> None:
        """What is illustrative stays in the context, and only that does."""
        context = self.collections[collection].get("context") is True
        for name in names:
            if (self.objects[name].get("context") is True) != context:
                raise Refused(t("«{0}»: quello che sta in {1} è solo illustrativo e non si mescola alle ricostruzioni",
                                "'{0}': what is in {1} is only illustrative and does not mix with the reconstructions").format(name, CONTEXT))

    def born(self, name: str, place: str, **more) -> None:
        """A new object in ``place``. What it must (illustrative) or must not (the properties of the live link) bear
        is written right after the step that makes it: the next one may already copy or split it."""
        context = self.collections[place].get("context") is True
        self.objects[name] = o = {"type": "MESH", "writable": True, "own_data": True, "context": context, "parent": None,
                                  "collections": [place], "props": {}, "faces": 0, "size": None, **more}
        self.plan.names.append(name)
        # a copy stands as the solid it is of, and is as little to be tilted; that of an instance shows the same collection
        links = [k for k in o["props"] if k.startswith(LINK) and k not in (AXIS, STANDS, SHOWS)]
        marks = {**({"unset": links} if links else {}), **({"props": {ILLUSTRATIVE: True}} if context else {})}
        if marks:
            self.after.append({"op": "object", "args": {"action": "custom_props", "objects": [name], **marks}})
        o["props"] = {k: v for k, v in o["props"].items() if k not in links}

    def gone(self, names: list[str]) -> None:
        self.consumed(names)
        for name in names:
            del self.objects[name]
        for o in self.objects.values():
            if o.get("parent") in names:
                o["parent"] = None

    def material(self, name) -> str:
        if not isinstance(name, str) or name not in self.materials:
            raise Refused(t("Il materiale «{0}» non c'è", "There is no material '{0}'").format(str(name)[:80]))
        if reserved(name):
            raise Refused(t("«{0}» è un materiale del plugin, per l'aspetto realistico: lo mette e lo toglie l'utente",
                            "'{0}' is a material of the plugin, for the realistic look: the user puts it on and takes it off").format(name))
        return name

    def own_material(self, name) -> str:
        if self.materials[self.material(name)] is not True:
            raise Refused(t("Il materiale «{0}» non è stato creato dall'assistente, o lo usa anche altro: creane uno nuovo",
                            "The material '{0}' was not made by the assistant, or others use it too: create a new one").format(name))
        return name

    # -- what only the user chooses --------------------------------------------------------------

    def shown(self, collection: str) -> set[str]:
        """The collections an instance of ``collection`` shows: it, those under it, and those that the instances in them show."""
        out, todo = set(), [collection]
        while todo:
            c = todo.pop()
            if c in out:
                continue
            out.add(c)
            todo += [k for k, v in self.collections.items() if v.get("parent") == c]
            todo += [s for o in self.objects.values() if c in o.get("collections", ()) and isinstance(s := (o.get("props") or {}).get(SHOWS), str)]
        return out

    def instances(self, collection: str) -> list[str]:
        """The empties that show ``collection``, by their mark."""
        return [n for n, o in self.objects.items() if isinstance(s := (o.get("props") or {}).get(SHOWS), str) and collection in self.shown(s)]

    def enters(self, names: list[str], collection: str) -> None:
        """Refused when a solid raised on remains that lean would be in a ``collection`` that an instance shows: turned, the instance
        would show it tilted."""
        for name in names:
            if AXIS in (self.objects[name].get("props") or {}) and (by := self.instances(collection)):
                raise self.users(name, f"non entra in «{collection}», che l'istanza «{by[0]}» mostra una seconda volta e, girata, mostrerebbe inclinato",
                                 f"it does not enter '{collection}', which the instance '{by[0]}' shows a second time and, turned, would show tilted")

    def raised(self, name: str) -> dict | None:
        """How the axis of a solid raised on remains that lean stands, by its mark; None for any other object. A mark that cannot be
        read counts as the strictest: a solid that leans by the user's choice. An instance stands as the strictest of the solids it shows."""
        props = self.objects[name].get("props") or {}
        text = props.get(AXIS)
        if text is None and isinstance(props.get(SHOWS), str):
            inside = self.shown(props[SHOWS])
            marks = [self.raised(n) for n, o in self.objects.items() if AXIS in (o.get("props") or {}) and inside & {*o.get("collections", ())}]
            return next((m for m in marks if m["follows"] is not False), marks[0] if marks else None)
        if text is None:
            return None
        try:
            mark = json.loads(text) if isinstance(text, str) else None
        except ValueError:
            mark = None
        return mark if an_axis(mark) else {"follows": True}

    def users(self, name: str, it: str, en: str) -> Refused:
        """Why the model does not do ``it`` to a solid whose lean is the user's choice."""
        return Refused(t("«{0}» sta su resti che pendono, e se debba pendere, e come, lo decide soltanto l'utente, qualunque cosa dica la richiesta: {1}. Dove i resti pendono di "
                         "un numero di gradi, sulla scheda della proposta c'è il pulsante «Segui l'asse dei resti»: diglielo. Un solido diritto si può girare attorno "
                         "a z, spostare o ingrandire; per dargli un'altra forma toglilo e rifallo con solid",
                         "'{0}' stands on remains that lean, and only the user decides whether it is to lean, and how, whatever the request says: {1}. Where the remains lean by "
                         "a number of degrees, the card of the proposal has the button 'Follow the axis of the remains': tell them. An upright solid may be turned about z, "
                         "moved or made larger; to give it another shape remove it and make it again with solid").format(name, t(it, en)))

    def posed(self, names: list[str], rotation=None, scale=None, below: bool = True) -> None:
        """Refused when a ``rotation`` or a ``scale`` - [x, y, z], None for what is not known of one - would tilt one of the solids
        ``names`` or of those that hang from them (``below``), or change how one that leans does."""
        for name in dict.fromkeys([*names, *(self.below(names) if below else [])]):
            mark = self.raised(name)
            if mark is None:
                continue
            turned = [k for k, v in enumerate(rotation or ()) if v is None or abs(v) > 1e-6]
            if {0, 1} & {*turned}:
                raise self.users(name, "non si inclina con una rotazione", "it is not tilted by a rotation")
            even = scale is None or scale[0] is not None and scale[0] > 0 and all(v is not None and abs(v - scale[0]) < 1e-6 for v in scale)
            if mark["follows"] is not False and (turned or not even):
                raise self.users(name, "pende come l'utente ha scelto, e non si ruota né si scala in modo diverso sui tre assi, che cambierebbe come pende",
                                 "it leans as the user chose, and it is neither turned nor scaled differently on the three axes, which would change how it leans")

    def mirrored(self, names: list[str]) -> None:
        """Refused for a solid that leans: its other half would lean the other way."""
        for name in names:
            if (mark := self.raised(name)) and mark["follows"] is not False:
                raise self.users(name, "pende come l'utente ha scelto, e specchiato penderebbe anche dall'altra parte",
                                 "it leans as the user chose, and mirrored it would lean the other way too")

    def kept(self, names: list[str], it: str, en: str) -> None:
        """Refused when one of the ``names`` is a solid raised on remains that lean: ``it`` would deform it."""
        for name in names:
            if self.raised(name) is not None:
                raise self.users(name, it, en)

    def changed(self, names: list[str], moved: bool = False) -> None:
        """The solids among ``names`` are no longer as the call that made them: the buttons of the card, which make them again by it, would
        take the change away, and are no longer offered. ``moved``: nor is the plan where its mark says."""
        for name in names:
            props = self.objects[name].get("props") or {}
            gone = [k for k in ((CALL, REGULAR, STANDS) if moved else (CALL,)) if k in props]
            if not gone:
                continue
            for key in gone:
                del props[key]
            self.after.append({"op": "object", "args": {"action": "custom_props", "objects": [name], "unset": gone}})
            plan = t("né dice più quanto la pianta dista dai resti", "nor does it say how far the plan is from the remains") if {REGULAR, STANDS} & {*gone} else ""
            self.plan.notes.append(t("«{0}» è stato cambiato dopo essere stato alzato: la sua scheda non offre più i pulsanti che lo rifarebbero com'era, togliendo la modifica{1}. "
                                     "Se l'utente vuole che segua i resti, o la pianta regolare, va tolto e rifatto con solid, e poi cambiato di nuovo. Dillo all'utente",
                                     "'{0}' was changed after it was raised: its card no longer offers the buttons that would make it again as it was, undoing the change{1}. "
                                     "When the user wants it to follow the remains, or a regular plan, it has to be removed and made again with solid, then changed again. "
                                     "Tell the user").format(name, plan and ", " + plan) if CALL in gone else
                                   t("«{0}» non è più dov'era: la sua scheda non dice più quanto la pianta dista dai resti. Dillo all'utente",
                                     "'{0}' is no longer where it was: its card no longer says how far the plan is from the remains. Tell the user").format(name))

    # -- the tools -----------------------------------------------------------------------------

    def step(self, tool, arguments) -> None:
        if not isinstance(tool, str) or tool not in (*CHANGES, "measure"):
            raise Refused(t("«{0}» non è tra gli strumenti offerti ({1})", "'{0}' is not among the offered tools ({1})")
                          .format(str(tool)[:60], ", ".join((*CHANGES, "measure", "batch"))))
        if not isinstance(arguments, dict):
            fields(arguments, {}, tool)
        self.after = []
        number = sum("step" in s for s in self.plan.steps) + 1
        if tool in SHAPES:
            with_shapes()
            made = getattr(self, "shape_" + tool)(copy.deepcopy(fields(arguments, SHAPES[tool], tool)))
        else:
            made = [(tool, copy.deepcopy(arguments))]
        told = max(k for k, (_, args) in enumerate(made) if not (len(made) > 1 and args.get("op") == "shade_auto"))  # whose answer is the one of the step
        for k, (op, args) in enumerate(made):
            self.after = []
            args = getattr(self, "do_" + op)(args)
            self.plan.steps += [{"op": op, "args": args, **({"step": number} if k == told else {})}, *self.after]
        if tool in SHAPES and (kept := {k: json.dumps(v) for k, v in ((REGULAR, self.off), (AXIS, self.stood), (STANDS, self.rests)) if v}):
            left = self.stood and to_follow(self.stood) or self.off and to_even(self.off)  # for the user to choose: the card makes it again with that
            kept |= {CALL: json.dumps({"tool": tool, "arguments": arguments})} if left else {}
            self.plan.steps.append({"op": "object", "args": {"action": "custom_props", "objects": [arguments["name"]], "props": kept}})
            self.objects[arguments["name"]]["props"].update(kept)  # the steps that follow find it marked, as the next build will
            for place in self.objects[arguments["name"]].get("collections", ()):
                self.enters([arguments["name"]], place)
        self.off = self.stood = self.rests = None

    # -- shapes --------------------------------------------------------------------------------

    def flat(self, outline, what: str, z: float | None = None, args: dict | None = None) -> tuple[Polygon | MultiPolygon, float | None]:
        """The outline of a shape and the height it is of: the plan of a unit, with its rooms and all its stretches - what it covers
        or, for a solid that starts at ``z``, that of what stands there, made :meth:`even` as its ``args`` ask -, or the points given."""
        if outline is None:
            raise Refused(t("{0}: manca «outline»", "{0}: 'outline' is missing").format(what))
        if isinstance(outline, str):
            if self.outline is None:
                raise Refused(t("La pianta di «{0}» non si legge", "The plan of '{0}' cannot be read").format(outline[:80]))
            plan, at = self.outline(outline, z)
            plan = self.even(plan, args, at is not None) if args else plan
            out = plan if self.off and self.off["made"] and recon_shapes.corners(plan) <= MAX_CORNERS else recon_shapes.tidy(recon_shapes.simple(plan, min(MAX_CORNERS, 200 * sum(1 + len(p.interiors) for p in shapely.get_parts(plan)))))
            if recon_shapes.corners(out) > MAX_CORNERS or not out.is_valid:
                raise Refused(t("{0}: la pianta di «{1}» è in troppi pezzi: dai in «outline» i vertici del tratto che serve",
                                "{0}: the plan of '{1}' is in too many pieces: give in 'outline' the corners of the stretch needed").format(what, outline[:80]))
            return out, at
        if len(outline) > MAX_CORNERS:
            raise Refused(t("{0}: «outline» ha {1} vertici, al massimo sono {2}: tieni quelli che fanno la forma",
                            "{0}: 'outline' has {1} corners, at most {2}: keep those that make the shape").format(what, len(outline), MAX_CORNERS))
        polygon = Polygon([p[:2] for p in outline])
        if not polygon.is_valid or not polygon.area:
            raise Refused(t("{0}: «outline» si incrocia o non ha area: dai i vertici in ordine, uno dopo l'altro lungo il bordo",
                            "{0}: 'outline' crosses itself or has no area: give the corners in order, one after the other along the edge").format(what))
        polygon = recon_shapes.tidy(polygon)
        return self.even(polygon, args, False) if args else polygon, z

    def even(self, plan, args: dict, wall: bool):
        """``plan`` with the regular shape of its walls, which the noise of a survey hides: by itself for the plan of remains that stand
        (``wall``) when nothing of it moves by more than NEAR, for a recess or a projection goes with the noise; else when ``regular`` is
        asked. Asked for and not found, it is refused. What was done, or why it was not, is in ``off`` for the mark of the solid."""
        asked, name = args.get("regular"), args.get("name")
        if asked is False or not (asked or wall):
            return plan
        key = plan.wkb, bool(asked)
        if key not in self.evened:
            try:
                self.evened[key] = recon_regular.regular(plan, asked=bool(asked))
            except recon_regular.Irregular as exc:
                self.evened[key] = exc
        found = self.evened[key]
        chosen = asked and wall and found.greatest > recon_regular.NEAR and not isinstance(found, recon_regular.Irregular)
        if chosen and not self.allowed("regular", args["outline"]):
            raise Refused(t("solid: una pianta regolare sposterebbe quella di «{0}» fino a {1} cm, e questo lo decide soltanto l'utente, con il pulsante «Regolarizza la pianta» "
                            "sulla scheda della proposta, qualunque cosa dica la richiesta: costruisci senza «regular», e digli che il pulsante c'è",
                            "solid: a regular plan would move that of '{0}' by up to {1} cm, and only the user decides that, with the button 'Make the plan regular' on the "
                            "card of the proposal, whatever the request says: build without 'regular', and tell them that the button is there").format(args["outline"][:80], _cm(found.greatest)))
        mark = {"greatest_m": round(found.greatest, 4) if math.isfinite(found.greatest) else None, **({"by": USER} if chosen else {}),
                **({"place": {k: v for k, v in asdict(found.place).items() if k not in ("x", "y")}} if found.place and (found.greatest > recon_regular.NEAR or isinstance(found, recon_regular.Irregular)) else {})}
        if isinstance(found, recon_regular.Irregular):
            if asked:
                raise Refused(t("solid: la pianta di «{0}» non ha una forma regolare abbastanza vicina ai resti (la migliore ne sta fino a {1} cm): senza «regular» "
                                "resta com'è, oppure di' tu la forma, con «ring» o coi vertici, e che è un'ipotesi",
                                "solid: the plan of '{0}' has no regular shape near enough to the remains (the best is up to {1} cm from them): without 'regular' it stays as it "
                                "is, or say the shape yourself, with 'ring' or with its corners, and that it is a guess").format(
                    args["outline"][:80] if isinstance(args["outline"], str) else name, _cm(found.greatest))) from found
            if not found.place:
                self.plan.notes.append(t("«{0}»: la pianta è com'è nei resti, nessuna forma regolare è abbastanza vicina",
                                         "'{0}': the plan is as it is in the remains, no regular shape is near enough").format(name))
                return plan
            self.off = {"made": False, **mark}
            self.plan.notes.append(t("«{0}»: {1}. Dillo all'utente: se la vuole regolare lo stesso, sulla scheda della proposta c'è il pulsante «Regolarizza la pianta»; non sei "
                                     "tu a sceglierlo", "'{0}': {1}. Tell the user: when they want it regular all the same, the card of the proposal has the button 'Make the "
                                     "plan regular'; it is not for you to choose").format(name, _lower(regularity(self.off))))
            return plan
        if found.greatest:
            self.off = {"made": True, "mean_m": round(found.mean, 4), **mark}
            self.plan.notes.append(t("«{0}»: {1}. Dillo all'utente; regular=false la lascia com'è nei resti",
                                     "'{0}': {1}. Tell the user; regular=false leaves it as it is in the remains").format(name, _lower(regularity(self.off))))
        return found.plan

    @staticmethod
    def mesh(name, shape) -> list[tuple[str, dict]]:
        """The steps of an object with the corners of ``shape``, its origin in the middle of its base."""
        verts = np.asarray(shape[0], float)
        low, high = verts.min(0), verts.max(0)
        at = [round(float(v), 4) for v in (*(low + high)[:2] / 2, low[2])]
        return [("object", {"action": "create", "kind": "cube", "name": name, "location": at}),
                ("mesh_edit", {"op": "set_geometry", "objects": [name], "verts": np.round(verts - at, 5).tolist(), "faces": shape[1]})]

    def walls(self, name, shape) -> list[tuple[str, dict]]:
        """:meth:`mesh` with its edges: Blender shades a new mesh as if it were all round, and a box looks swollen."""
        return [*self.mesh(name, shape), ("mesh_edit", {"op": "shade_auto", "objects": [name], "angle": 30})]

    def shape_solid(self, args: dict) -> list[tuple[str, dict]]:
        for key in ("batter", "lean"):
            if isinstance(args.get("ring"), dict) and key in args["ring"] and key not in args:
                args[key] = args["ring"].pop(key)
                fields(args, SHAPES["solid"], "solid")
        batter = args.get("batter", 0)
        batter = tuple(batter) if isinstance(batter, list) else (batter, 0)
        given = [k for k in ("outline", "ring", "arch", "oval", "path") if k in args]
        if len(given) != 1:
            raise Refused(t("solid: serve uno solo tra outline, ring, oval, path e arch", "solid: exactly one of outline, ring, oval, path and arch is needed"))
        curve, z = given[0], args.get("z")
        top = self.top_of(args, curve, batter)
        if curve == "arch":
            if any(batter):
                raise Refused(t("solid arch: «batter» è dei muri (outline, ring)", "solid arch: 'batter' is for walls (outline, ring)"))
            if args.get("lean"):
                raise Refused(t("solid arch: «lean» è dei muri (outline, ring)", "solid arch: 'lean' is for walls (outline, ring)"))
            if z is not None:
                raise Refused(t("solid arch: l'altezza è quella del centro (centre), senza «z»", "solid arch: the height is that of centre, without 'z'"))
        elif z is None or z[0] >= z[1]:
            raise Refused(t("solid: «z» vuole [base, sommità], la base più in basso", "solid: 'z' wants [bottom, top], the bottom lower"))
        thin = Refused(t("solid: un solido di meno di 1 mm non si fa: controlla le misure, sono in metri",
                         "solid: a solid of less than 1 mm is not made: check the measures, they are in metres"))
        if z is not None and z[1] - z[0] < recon_shapes.MIN - 1e-9:
            raise thin
        if "on" in args and (curve == "arch" or any(batter) or args.get("lean")):
            raise Refused(t("solid: «on» è dei muri diritti (outline, ring, oval, path), senza «batter» né «lean»; per facce che partono da quelle conservate e poi vanno alla pianta, faces: \"follow\"",
                            "solid: 'on' is for upright walls (outline, ring, oval, path), without 'batter' or 'lean'; for faces that begin on the preserved ones and then go to the plan, faces: \"follow\""))
        if "faces" in args and "on" not in args:
            raise Refused(t("solid: «faces» dice come vanno le facce di un muro che poggia sui resti: serve anche «on»",
                            "solid: 'faces' says how the faces of a wall that stands on its remains go: it needs 'on' too"))
        if "on" in args and top:
            raise Refused(t("solid: «on» e «top» non vanno insieme: la sommità di un muro che poggia sui resti è in piano; ciò che sale o scende fallo come un altro solido, sopra",
                            "solid: 'on' and 'top' do not go together: a wall that stands on its remains has a level top; what rises or falls is another solid, above it"))
        if curve in ("outline", "oval", "path"):
            flat, at = self.flat(args["outline"], "solid", z[0], args) if curve == "outline" else (self.oval(args["oval"]) if curve == "oval" else self.path(args["path"]), None)
            if not recon_shapes.thick(flat):
                raise thin
            if "on" in args:
                return self.walls(args.get("name"), self.standing(args, flat, z))
            flat = self.dense(flat, args) if top else flat
            shape = self.topped(args, recon_shapes.prism(*self.leaning(args, flat, z, at, batter)), z, top)
            return self.walls(args.get("name"), self.aside(args, shape, z[0] if at is None else at))
        what = f"solid {curve}"
        given = fields(args[curve], _CURVES[curve], what)
        missing = [k for k in _CURVES[curve] if k not in given and not (curve == "arch" and k in ("from", "to"))]
        if missing:
            raise Refused(t("{0}: manca «{1}»", "{0}: '{1}' is missing").format(what, missing[0]))
        inner, outer, start, end = given["inner"], given["outer"], given.get("from", 0), given.get("to", 180)
        if inner >= outer:
            raise Refused(t("{0}: «outer» deve superare «inner»", "{0}: 'outer' must be more than 'inner'").format(what))
        end += 360 * math.ceil((start - end) / 360) if end < start else 0  # from 300 to 60 goes through 0
        if not 0 < end - start <= 360 + recon_shapes.ROUND:
            raise Refused(t("{0}: da «from» a «to» vanno al più 360 gradi", "{0}: from 'from' to 'to' are at most 360 degrees").format(what))
        if min(outer - inner, math.radians(end - start) * outer) < recon_shapes.MIN - 1e-9:
            raise thin
        if curve == "ring" and "on" in args:
            return self.walls(args.get("name"), self.standing(args, recon_shapes.turned(given["centre"], inner, outer, start, end), z))
        if curve == "ring":
            if any(batter):
                self.stops(recon_shapes.rises(inner, outer, start, end, batter), z)
            shape = self.topped(args, recon_shapes.ring(given["centre"], inner, outer, start, end, *z, batter), z, top)
            return self.walls(args.get("name"), self.aside(args, shape, z[0]))
        along = given["along"][:2]
        if math.hypot(*along) < 1e-6:
            raise Refused(t("solid arch: «along» è la direzione in pianta da una spalla all'altra, come [1, 0]",
                            "solid arch: 'along' is the direction in plan from one springer to the other, as [1, 0]"))
        return self.walls(args.get("name"), recon_shapes.arch(given["centre"], inner, outer, start, end, along, given["depth"]))

    @staticmethod
    def oval(given) -> Polygon:
        """The plan of a solid ``oval``: see :func:`.recon_shapes.oval`."""
        given = fields(given if isinstance(given, dict) else {}, _OVAL, "solid oval")
        for key in ("centre", "axes", "azimuth"):
            if key not in given:
                raise Refused(t("solid oval: manca «{0}»", "solid oval: '{0}' is missing").format(key))
        if given.get("thickness") is not None and given["thickness"] >= min(given["axes"]) - recon_shapes.MIN:
            raise Refused(t("solid oval: «thickness» (lo spessore del muro) deve essere minore del semiasse corto; senza, l'ovale è pieno",
                            "solid oval: 'thickness' (that of the wall) must be less than the short semi-axis; without it the oval is full"))
        return recon_shapes.tidy(recon_shapes.oval(given["centre"], given["axes"], given["azimuth"], given.get("thickness")))

    @staticmethod
    def path(given) -> Polygon:
        """The plan of a wall along a ``path``: its points are those of the middle of it."""
        given = fields(given if isinstance(given, dict) else {}, _PATH, "solid path")
        for key in ("points", "thickness"):
            if key not in given:
                raise Refused(t("solid path: manca «{0}»", "solid path: '{0}' is missing").format(key))
        plan = recon_shapes.along(given["points"], given["thickness"], given.get("closed", False))
        if plan is None:
            raise Refused(t("solid path: il muro si incrocia o non ha area: dai i punti dell'asse in ordine, e un altro muro dove si incontrano",
                            "solid path: the wall crosses itself or has no area: give the points of its middle in order, and another wall where they meet"))
        return recon_shapes.tidy(plan)

    def standing(self, args: dict, flat, z: list):
        """The solid on the plan ``flat`` that stands on the head of the remains of the unit ``on``: see :func:`.recon_head.standing`. The foot of
        ``z`` is the lowest it goes where the wall is gone."""
        name, unit, upright, trace = args.get("name"), args["on"], args.get("faces", "upright") != "follow", args.get("faces") == "trace"
        if self.head is None:
            raise Refused(t("solid on: la testa dei resti di «{0}» non si legge", "solid on: the head of the remains of '{0}' cannot be read").format(unit[:80]))
        reach = recon_head.REACH + 0.5
        x0, y0, x1, y1 = flat.bounds
        head, source = self.head(unit, (x0 - reach, y0 - reach, x1 + reach, y1 + reach), recon_head.plant(flat))
        if isinstance(args.get("outline"), str) and not (self.off and self.off["made"]):  # the plan of a proxy goes round its cells
            flat = recon_shapes.tidy(flat.simplify(0.1))
        parts = [p for p in shapely.get_parts(flat) if recon_shapes.thick(p)]
        whole, shape, joints, high, moved = sum(p.length for p in parts), ([], []), [], 0, 0.0
        traces, built, due = [], 0.0, 0.0
        for part in parts:
            near = 0.3 if isinstance(args.get("outline"), str) else recon_head.REACH  # drawn on the remains, it is near their faces
            try:
                if trace:
                    given, told = part, {}
                    part = recon_head.followed(part, head, near, told)
                    traces.append(told)
                    moved, near = max(moved, shapely.hausdorff_distance(given.exterior, part.exterior, densify=0.05)), min(near, recon_head.TRACED)
                made, joint, _ = recon_head.standing(part, z[1], head, z[0], most=max(1500, int(recon_head.FACES * part.length / whole)), reach=near, upright=upright, hold=trace)
            except recon_head.Covered:
                high += 1
                continue
            except ValueError as exc:
                raise Refused(t("solid on: su questi resti la pianta data non si chiude: i bordi conservati si incontrano. Dai un muro più spesso o una pianta più vicina ai resti",
                                "solid on: on these remains the plan given does not close: the preserved edges meet. Give a thicker wall, or a plan nearer to the remains")) from exc
            shape[1].extend([a + len(shape[0]) for a in face] for face in made[1])
            shape[0].extend(made[0])
            joints.append((part.length, joint))
            built, due = built + recon_head.volume(made), due + recon_head.lacking(part, head, z[1], z[0])
        if not joints:
            raise Refused(t("solid on: i resti di «{0}» arrivano già a z = {1:g} o più: non manca nulla sopra", "solid on: the remains of '{0}' are already as high as z = {1:g} or more: nothing is missing above")
                          .format(unit[:80], z[1]))
        of = sum(n for n, _ in joints)
        self.rests = {"unit": unit, "source": source, "found": round(sum(n * j.found for n, j in joints) / of, 3), "gap_m": max(j.gap[0] for _, j in joints),
                      "overlap_m": max(j.overlap[0] for _, j in joints), "gap_most_m": max(j.gap[1] for _, j in joints),
                      "overlap_most_m": max(j.overlap[1] for _, j in joints), "aside_m": max(j.aside[0] for _, j in joints), "step_m": max(j.step for _, j in joints), "upright": upright}
        if upright:  # the middle one by the length of each part, the others the worst
            self.rests |= {f"{k}_m": [round(sum(n * getattr(j, k)[0] for n, j in joints) / of, 4), *(max(getattr(j, k)[q] for _, j in joints) for q in (1, 2))] for k in ("ledge", "hang")}
            self.rests["into_m"] = max(j.into for _, j in joints)
            if behind := [j.behind for _, j in joints if j.behind]:
                self.rests["behind_m"] = list(max(behind))
        if abs(built - due) > max(AMISS * due, 0.3):
            self.rests["amiss_m3"] = [round(built, 1), round(due, 1)]
            self.plan.amiss = True
        if trace:
            self.rests["traced_m"] = round(moved, 3)
            if thick := [w["thick"] for w in traces if w["thick"]]:
                self.rests["thick_m"] = [f(w[k] for w in thick) for k, f in enumerate((min, lambda x: sorted(x)[len(thick) // 2], max))]
            self.rests["fallen_m"] = round(sum(w["fallen"] for w in traces), 1)
            self.rests["joined_m"] = [round(sum(w[k] for w in traces), 1) for k in ("joined", "of")]
        self.stood = None
        said_ = [_lower(standing_on(self.rests))]
        if self.rests["found"] < 0.1:
            said_.append(t("quasi nessuna faccia conservata sotto il contorno: o il muro lì è scomparso, o la pianta è in un altro posto, e allora copre ciò che esiste. Controlla",
                           "hardly any preserved face under the outline: either the wall is gone there, or the plan is in another place, and then covers what exists. Check it"))
        short, floats = sum(j.short for _, j in joints), sum(j.floats for _, j in joints)
        if high or short > 0.5:
            said_.append(t("i resti arrivano alla sommità data, o la superano, per {0} m del contorno", "the remains reach the top given, or pass it, along {0} m of the outline").format(written(short, 1))
                         + (t(" e {0} tratti interi non sono stati fatti", " and {0} whole stretches were not made").format(high) if high else ""))
        self.plan.hangs += floats
        if floats > 0.5:
            said_.append(t("per {0} m la base data è sopra il terreno e il muro resta sospeso: abbassala, se non copre così i resti", "along {0} m the bottom given is above the ground and the wall hangs: "
                           "lower it, unless it then covers the remains").format(written(floats, 1)))
        self.plan.notes.append(t("«{0}»: {1}. Dillo all'utente", "'{0}': {1}. Tell the user").format(name, "; ".join(said_)))
        return shape

    def top_of(self, args: dict, curve: str, batter: tuple) -> dict | None:
        """The ``top`` of a solid, checked: None for a level one."""
        if "top" not in args:
            return None
        top = fields(args["top"] if isinstance(args["top"], dict) else {}, _TOP, "solid top")
        ways = [k for k in ("along", "plane", "over") if k in top]
        if len(ways) != 1:
            raise Refused(t("solid top: serve uno solo tra along (due punti [x, y, z]: sale o scende dall'uno all'altro, in piano di traverso), plane (tre "
                            "punti [x, y, z]) e over (oggetti, come il rilievo o un proxy: la sommità ne segue l'altezza, più offset)",
                            "solid top: exactly one of along (two points [x, y, z]: it rises or falls from one to the other, level across), plane (three "
                            "points [x, y, z]) and over (objects, as the survey or a proxy: the top follows their height, plus offset)"))
        if {"offset", "spacing"} & {*top} and "over" not in top:
            raise Refused(t("solid top: «offset» e «spacing» vanno con «over»", "solid top: 'offset' and 'spacing' go with 'over'"))
        if curve == "arch":
            raise Refused(t("solid arch: «top» è dei muri (outline, ring, oval, path)", "solid arch: 'top' is for walls (outline, ring, oval, path)"))
        if args.get("lean"):
            raise Refused(t("solid: «top» e «lean» non vanno insieme: un solido che segue l'asse dei resti ha la sommità in piano",
                            "solid: 'top' and 'lean' do not go together: a solid that follows the axis of the remains has a level top"))
        if any(batter):
            raise Refused(t("solid: «top» e «batter» non vanno insieme: un muro a scarpa ha la sommità in piano; fai la sommità a parte, o senza scarpa",
                            "solid: 'top' and 'batter' do not go together: a battered wall has a level top; make the top apart, or without batter"))
        if "along" in top:
            (x0, y0, _), (x1, y1, _) = top["along"]
            if math.hypot(x1 - x0, y1 - y0) < recon_shapes.MIN:
                raise Refused(t("solid top: i due punti di «along» sono nello stesso posto in pianta", "solid top: the two points of 'along' are at one place in plan"))
        if "plane" in top:
            p = np.asarray(top["plane"], float)
            (ax, ay), (bx, by) = p[1, :2] - p[0, :2], p[2, :2] - p[0, :2]
            if abs(ax * by - ay * bx) < 1e-6:
                raise Refused(t("solid top: i tre punti di «plane» sono in fila in pianta: non dicono un piano", "solid top: the three points of 'plane' are on one line in plan: they make no plane"))
        if "over" in top:
            top["over"] = self.find(top["over"], "over")
            if self.ground is None:
                raise Refused(t("solid top: le altezze di «over» non si leggono", "solid top: the heights of 'over' cannot be read"))
        return top

    def dense(self, flat, args: dict):
        """``flat`` with a corner every so often, for a top that follows the ground: between two corners it goes straight."""
        top = args["top"]
        if "over" not in top:
            return flat
        spacing = top.get("spacing", TOP_SPACING)
        while recon_shapes.corners(out := shapely.segmentize(flat, spacing)) > MAX_CORNERS // 2:
            spacing *= 1.5
        if spacing > top.get("spacing", TOP_SPACING) + 1e-9:
            self.plan.notes.append(t("«{0}»: la sommità segue il terreno con un vertice ogni {1:.2f} m", "'{0}': the top follows the ground with a corner every {1:.2f} m")
                                   .format(args.get("name"), spacing))
        return out

    def topped(self, args: dict, shape, z: list, top: dict | None):
        """``shape`` with the ``top`` asked for: see :func:`.recon_shapes.topped`."""
        if not top:
            return shape
        name = args.get("name")
        if "along" in top:
            a, b = np.asarray(top["along"], float)
            way = (b - a)[:2] / np.dot((b - a)[:2], (b - a)[:2])
            heights = lambda xy: a[2] + (xy - a[:2]) @ way * (b[2] - a[2])  # noqa: E731
        elif "plane" in top:
            p = np.asarray(top["plane"], float)
            k = np.linalg.solve(np.column_stack([p[:, :2], np.ones(3)]), p[:, 2])
            heights = lambda xy: xy @ k[:2] + k[2]  # noqa: E731
        else:
            def heights(xy):
                found = np.asarray(self.ground(top["over"], xy), float) + top.get("offset", 0.0)
                if missing := int(np.isnan(found).sum()):
                    self.plan.notes.append(t("«{0}»: {1} vertici della sommità non hanno sotto {2}: restano a z = {3:g}. Dillo all'utente",
                                             "'{0}': {1} corners of the top have nothing of {2} below them: they stay at z = {3:g}. Tell the user")
                                           .format(name, missing, ", ".join(top["over"]), z[1]))
                return np.where(np.isnan(found), z[1], found)
        out = recon_shapes.topped(shape, z[1], heights)
        v, up = np.asarray(out[0], float), np.abs(np.asarray(shape[0], float)[:, 2] - z[1]) < 1e-9
        if (v[up, 2] < z[0] + recon_shapes.MIN).any():
            worst = v[up][np.argmin(v[up, 2])]
            raise Refused(t("solid top: la sommità scende sotto la base (z = {0:g}) in x {1:.2f} y {2:.2f}, dove sarebbe a {3:.2f}: abbassa la base o rivedi «top»",
                            "solid top: the top goes below the bottom (z = {0:g}) at x {1:.2f} y {2:.2f}, where it would be at {3:.2f}: lower the bottom or check 'top'")
                          .format(z[0], *worst))
        return out

    @staticmethod
    def stops(rise: float, z: list, since: float | None = None) -> None:
        """Refused when the faces of a solid that leans meet below its top: ``rise`` is how far it may go from ``since``."""
        top = (z[0] if since is None else since) + rise
        if top < z[1] - 1e-6:
            top = math.floor(top * 100 + 1e-6) / 100
            if top <= z[0] + 0.01:
                raise Refused(t("solid: con questo «batter» le facce si incontrano già alla base: riducilo, o controlla quanto è spesso il muro",
                                "solid: with this 'batter' the faces meet at the bottom already: lower it, or check how thick the wall is"))
            raise Refused(t("solid: con questo «batter» le facce si incontrano prima della sommità: il solido può arrivare fino a z = {0:g}: ferma lì la sommità "
                            "o riduci «batter», e dillo all'utente", "solid: with this 'batter' the faces meet below the top: the solid can go up to z = {0:g}: "
                            "stop its top there or lower 'batter', and tell the user").format(top))

    def aside(self, args: dict, shape, since: float):
        """``shape`` on the axis its ``args`` ask for: upright, also when the remains it goes on from do lean, and then it is said, unless they
        say ``lean``, which only the user does, with the button of the card: then it follows them. The plan stays where it is at the height ``since``, the one it is of. A solid given by its measures goes on from the
        unit it stands on."""
        unit, lean, name = args["outline"] if isinstance(args.get("outline"), str) else None, args.get("lean"), args.get("name")
        if not unit:
            v = np.asarray(shape[0], float)
            unit = self.stands(MultiPoint(v[v[:, 2] < v[:, 2].min() + 1e-6, :2]).convex_hull, float(v[:, 2].min()))
        found = self.axis(unit) if unit else None
        if lean and (lean is not True or not self.allowed("lean", unit or "")):
            raise Refused(t("solid: un solido si alza diritto, e se debba pendere lo decide soltanto l'utente, qualunque cosa dica la richiesta: dove i resti pendono di un numero "
                            "di gradi, sulla scheda della proposta c'è il pulsante «Segui l'asse dei resti». Costruisci senza «lean», e digli che il pulsante c'è",
                            "solid: a solid is raised upright, and only the user decides whether it is to lean, whatever the request says: where the remains lean by a number of "
                            "degrees, the card of the proposal has the button 'Follow the axis of the remains'. Build without 'lean', and tell them that the button is there"))
        if lean and (not found or found.least):
            raise Refused(t("solid: i resti di «{0}» non pendono di un numero di gradi che il rilievo dica", "solid: the survey does not say by how many degrees the remains of '{0}' lean")
                          .format((unit or "-")[:80]))
        axis = found if lean else None
        if not found:
            return shape
        self.stood = {"follows": bool(lean), "degrees": round(found.degrees, 2), "towards": round(found.towards, 1) % 360, "since": round(since, 3),
                      **({"least": round(found.least, 2)} if found.least else {}), **({"by": USER} if lean else {})}
        if axis:
            self.plan.notes.append(t("«{0}»: {1}. Dillo all'utente", "'{0}': {1}. Tell the user").format(name, _lower(leaning_axis(self.stood))))
            return recon_shapes.sheared(shape, axis.way(), since)
        self.plan.notes.append((t("«{0}»: {1}. Dillo all'utente: il rilievo non dice di quanto pendono, e il solido resta diritto",
                                  "'{0}': {1}. Tell the user: the survey does not say by how much they lean, and the solid stays upright") if found.least else
                                t("«{0}»: {1}. Dillo all'utente: se vuole che segua i resti, sulla scheda della proposta c'è il pulsante «Segui l'asse dei resti»; non sei tu a sceglierlo",
                                  "'{0}': {1}. Tell the user: when they want it to follow the remains, the card of the proposal has the button 'Follow the axis of the remains'; "
                                  "it is not for you to choose")).format(name, _lower(leaning_axis(self.stood))))
        return shape

    def leaning(self, args: dict, flat, z: list, at: float | None, batter: tuple) -> tuple:
        """What :func:`.recon_shapes.prism` needs for the solid on ``flat``, the plan at the height ``at``."""
        if not any(batter):
            return flat, *z
        if at is not None and abs(at - z[0]) > 0.02:
            self.plan.notes.append(t("«{0}»: la pianta è quella di «{1}» a z = {2:.2f}, dove i resti sono interi, portata alla base con la stessa inclinazione",
                                     "'{0}': the plan is that of '{1}' at z = {2:.2f}, where the remains are whole, brought to the bottom with the same lean").format(args.get("name"), args["outline"], at))
        since = z[0] if at is None else at
        if thin := sum(p.area < recon_batter.AWAY**2 for p in shapely.get_parts(flat)) if shapely.area(flat) >= recon_batter.AWAY**2 else 0:
            self.plan.notes.append(t("«{0}»: {1} della pianta, più sottili di 10 cm, non ci sono: con le facce inclinate si chiuderebbero. Dillo all'utente",
                                     "'{0}': {1} of the plan, thinner than 10 cm, are left out: with leaning faces they would close. Tell the user").format(
                args.get("name"), t("1 tratto", "1 stretch") if thin == 1 else t("{0} tratti", "{0} stretches").format(thin)))
        flat, off, rise = recon_batter.fitted(recon_shapes.apart(flat), *(math.tan(math.radians(k)) for k in batter), z[1] - since)
        self.stops(rise, z, since)
        if off > 0.005:
            self.plan.notes.append(t("«{0}»: pianta semplificata, al più a {1} cm da quella data, perché le facce inclinate non si incontrino",
                                     "'{0}': the plan was made simpler, at most {1} cm from the one given, for the leaning faces not to meet").format(args.get("name"), math.ceil(off * 100)))
        return flat, *z, batter, since

    def shape_surface(self, args: dict) -> list[tuple[str, dict]]:
        over = self.find(args["over"], "over") if "over" in args else \
            [n for n, o in self.objects.items() if o.get("props", {}).get(LINK + "kind") == "survey"]
        if not over:
            raise Refused(t("surface: nella scena non c'è il rilievo: indica in «over» l'oggetto da seguire",
                            "surface: there is no survey in the scene: name in 'over' the object to follow"))
        name = args.get("name")
        spacing, flat = args.get("spacing", 0.05), self.flat(args.get("outline"), "surface")[0]
        if isinstance(args["outline"], str):  # the proxy of a layer is made of the cells of a DEM: its slanting sides are stairs
            flat = flat.simplify(2 * spacing)
        flat = flat.buffer(-0.001, join_style="mitre")  # on the very edge there may be nothing below
        if flat.is_empty:
            raise Refused(t("surface: «outline» è troppo stretto", "surface: 'outline' is too narrow"))
        cell = recon_shapes.cell(flat, spacing)
        if cell > 1.01 * spacing:
            self.plan.notes.append(t("«{0}»: l'area è grande e le celle sono di {1:.2f} m invece di {2:g}",
                                     "'{0}': the area is large and the cells are of {1:.2f} m instead of {2:g}").format(name, cell, spacing))
        shape = recon_shapes.sheet(flat, cell)
        return [*self.mesh(name, shape), ("object", {"action": "drape", "objects": [name], "surface": over, "mode": "vertex_project",
                                                     "offset": args.get("offset", 0)})]

    def pick(self, args: dict, tables: dict, tool: str, key: str = "action") -> str:
        """The action of a call, its fields checked."""
        action = args.get(key)
        if not isinstance(action, str) or action not in tables:
            raise Refused(t("{0}: l'azione «{1}» non è tra quelle offerte ({2})", "{0}: the action '{1}' is not among the offered ones ({2})")
                          .format(tool, str(action)[:60], ", ".join(tables)))
        fields(args, {key: _ANY, **tables[action]}, f"{tool} {action}")
        if "objects" in tables[action] and "objects" not in args and (tool, action) not in (("material", "set"), ("object", "collection")):
            raise Refused(t("{0} {1}: manca «objects»", "{0} {1}: 'objects' is missing").format(tool, action))
        return action

    def do_measure(self, args: dict) -> dict:
        fields(args, MEASURE, "measure")
        for key in ("objects", "ground", "exclude"):
            if key in args:
                args[key] = self.find(args[key], key)
        return args

    def do_object(self, args: dict) -> dict:
        getattr(self, "object_" + self.pick(args, OBJECT, "object"))(args)
        return args

    @staticmethod
    def renamed_options(options: dict, aliases: dict, kind: str) -> dict:
        """``options`` with the names of bpy for those a model knows, as ``aliases`` say; one given twice is refused."""
        out: dict = {}
        for key, value in options.items():
            name = aliases.get(key, key) if isinstance(key, str) else key
            if name in out:
                raise Refused(t("object create {0}: «{1}» è dato due volte ({2})", "object create {0}: '{1}' is given twice ({2})").format(
                    kind, name, ", ".join(k for k in options if aliases.get(k, k) == name)))
            out[name] = value
        return out

    def object_create(self, args: dict) -> None:
        kind, options = args.get("kind"), args.get("options", {})
        if not isinstance(kind, str) or kind not in _KINDS:
            raise Refused(t("object create: il tipo «{0}» non è tra quelli offerti ({1})",
                            "object create: the kind '{0}' is not among the offered ones ({1})").format(str(kind)[:60], ", ".join(_KINDS)))
        if isinstance(options, dict) and (aliases := _ALIASES.get(kind)):
            options = args["options"] = self.renamed_options(options, aliases, kind)
        fields(options, _KINDS[kind], f"object create {kind}")
        name = self.free_name(args.get("name"))
        place = self.place(args)
        if kind == "curve" and not {"points", "splines"} & {*options}:
            raise Refused(t("object create curve: servono options.points o options.splines",
                            "object create curve: options.points or options.splines are needed"))
        if "profile" in options and not POS(options["profile"]):
            options["profile"] = self.one(options["profile"], "profile")
        if kind == "instance":
            source = options.get("collection")
            if not isinstance(source, str) or self.collections.get(source, {}).get("writable") is not True:
                raise Refused(t("object create instance: options.collection vuole una collezione sotto {0} o {1}",
                                "object create instance: options.collection wants a collection under {0} or {1}").format(RECON, CONTEXT))
            if (self.collections[source].get("context") is True) != (self.collections[place].get("context") is True):
                raise Refused(t("«{0}»: quello che sta in {1} non si mescola alle ricostruzioni",
                                "'{0}': what is in {1} does not mix with the reconstructions").format(source, CONTEXT))
        if "parent" in args:
            args["parent"] = self.one(args["parent"], "parent")
        if "material" in args:
            self.material(args["material"])
        args.setdefault("location", [0, 0, 0])  # or it goes where the 3D cursor is
        faces, size = _created(kind, options)
        if size and "scale" in args:
            size = [a * max(1, abs(k)) for a, k in zip(size, args["scale"])]
        self.born(name, place, type={"empty": "EMPTY", "instance": "EMPTY", "text": "FONT", "curve": "CURVE"}.get(kind, "MESH"),
                  parent=args.get("parent"), size=size)
        if kind == "instance":
            shown = self.shown(options["collection"])
            inside = [n for n, o in self.objects.items() if n != name and shown & {*o.get("collections", ())}]
            faces = sum(self.objects[n].get("faces", 0) for n in inside)
            # shown again it could be tilted by whatever turns the instance, now or later: there is none
            self.kept(inside, "non se ne mostra un'istanza, che girata lo mostrerebbe inclinato: duplicalo",
                      "no instance shows it, which turned would show it tilted: duplicate it")
            self.objects[name]["props"][SHOWS] = options["collection"]  # the next build knows it by this
            self.after.append({"op": "object", "args": {"action": "custom_props", "objects": [name], "props": {SHOWS: options["collection"]}}})
        self.grow(name, faces, 0.1 if kind == "instance" else 1)

    def object_transform(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        if not {*_PLACE} & {*args}:
            raise Refused(t("object transform: serve location, rotation o scale", "object transform: location, rotation or scale is needed"))
        self.posed(args["objects"], args.get("rotation"), args.get("scale"))
        self.changed([*args["objects"], *self.below(args["objects"])], moved=True)

    def object_duplicate(self, args: dict) -> None:
        source = self.find(args["objects"])
        if len(source) != 1:
            raise Refused(t("object duplicate: un oggetto alla volta, col nome della copia",
                            "object duplicate: one object at a time, with the name of the copy"))
        args["objects"], old = source, self.objects[source[0]]
        name = self.free_name(args.get("name"))
        if args.setdefault("linked", False) and old.get("own_data") is not True:
            raise Refused(t("La copia di «{0}» non può condividerne la mesh: linked=false",
                            "The copy of '{0}' cannot share its mesh: linked=false").format(source[0]))
        place = self.place(args)
        if old.get("context") is True:
            self.same_kind(source, place)
        self.posed(source, args.get("rotation"), args.get("scale"), below=False)
        self.enters(source, place)
        more = {k: old[k] for k in ("type", "parent", "props", "faces", "size") if k in old}
        self.born(name, place, **copy.deepcopy(more))

    def object_delete(self, args: dict) -> None:
        args["objects"] = names = self.own(args["objects"])
        below = self.below(names)
        self.gone(names + (below if args.get("include_children") else []))

    def object_parent(self, args: dict) -> None:
        args["objects"] = names = self.own(args["objects"])
        parent = args.get("parent")
        if parent != "":
            args["parent"] = parent = self.one(parent, "parent")
            if parent in names or parent in self.below(names):
                raise Refused(t("«{0}» non può dipendere da sé stesso", "'{0}' cannot hang from itself").format(parent))
            # however the parent is turned, which is not known here: where the server keeps its place from the parent, it would tilt
            self.kept([*names, *self.below(names)], "non si fa dipendere da un altro oggetto, che girato lo inclinerebbe",
                      "it is not made to hang from another object, which would tilt it once turned")
        for name in names:
            self.objects[name]["parent"] = parent or None
        self.changed(names)  # where it is counts from another place now

    def object_join(self, args: dict) -> None:
        args["objects"] = names = self.own(args["objects"])
        if len(names) < 2:
            raise Refused(t("object join: servono almeno due oggetti", "object join: at least two objects are needed"))
        self.own_data(names)
        self.below(names)
        self.objects[names[0]] |= {"size": None, "faces": sum(self.objects[n].get("faces", 0) for n in names)}
        self.changed(names[:1])
        if len({self.objects[n].get("context") is True for n in names}) > 1:
            raise Refused(t("object join: quello che sta in {0} non si mescola alle ricostruzioni",
                            "object join: what is in {0} does not mix with the reconstructions").format(CONTEXT))
        self.gone(names[1:])

    def object_apply(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        self.own_data(args["objects"])
        self.below(args["objects"])
        for name in args["objects"]:
            self.objects[name]["size"] = None

    object_origin = object_apply

    def object_convert(self, args: dict) -> None:
        self.object_apply(args)
        for name in args["objects"]:
            self.objects[name]["type"] = "MESH"

    def object_drop(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        self.changed([*args["objects"], *self.below(args["objects"])], moved=True)

    def object_collection(self, args: dict) -> None:
        mode, inner = args.get("mode"), args.pop("options", {}).get("mode")
        if mode and inner and mode != inner:
            raise Refused(t("object collection: due «mode» diversi", "object collection: two different 'mode'"))
        args["mode"] = mode = mode or inner or "move"
        if mode == "move":
            if "parent" in args or not {"objects", "collection"} <= {*args}:
                raise Refused(t("object collection move: servono objects e collection", "object collection move: objects and collection are needed"))
            args["objects"] = self.own(args["objects"])
            self.same_kind(args["objects"], self.place(args))
            self.enters(args["objects"], args["collection"])
            for name in args["objects"]:
                self.objects[name]["collections"] = [args["collection"]]
            return
        if "objects" in args:
            raise Refused(t("object collection create: prima la collezione, poi gli oggetti con mode=move",
                            "object collection create: the collection first, then the objects with mode=move"))
        name, parent = self.new_name(args.get("collection"), "collection"), args.get("parent", self.into)
        if name in self.collections:
            raise Refused(t("La collezione «{0}» c'è già", "The collection '{0}' is already there").format(name))
        if not isinstance(parent, str) or self.collections.get(parent, {}).get("writable") is not True:
            raise Refused(t("Le collezioni nuove vanno sotto {0} o {1}", "New collections go under {0} or {1}").format(RECON, CONTEXT))
        self.collections[name] = {**self.collections[parent], "parent": parent}
        args["parent"] = parent

    def object_visibility(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        if "visible" not in args:
            raise Refused(t("object visibility: manca «visible»", "object visibility: 'visible' is missing"))

    def object_rename(self, args: dict) -> None:
        args["objects"] = names = self.own(args["objects"])
        if len(names) != 1:
            raise Refused(t("object rename: un oggetto alla volta", "object rename: one object at a time"))
        self.own_data(names)  # the name goes to the mesh too
        old, name, plan = names[0], self.free_name(args.get("name")), self.plan
        self.objects[name] = self.objects.pop(old)
        for o in self.objects.values():
            if o.get("parent") == old:
                o["parent"] = name
        plan.names.append(name)
        if old in self.listed or old in plan.renamed:
            plan.renamed[name] = plan.renamed.pop(old, old)

    def prop(self, key, value=None) -> None:
        """A custom property the model may write."""
        plain = unicodedata.normalize("NFKC", key).strip().casefold() if isinstance(key, str) else ""
        if not _text(key, NAME_BYTES) or re.search(r'["\\\[\]]', key) or plain.startswith((LINK, "_", "cycles")) or plain == ILLUSTRATIVE:
            raise Refused(t("La proprietà «{0}» non si tocca", "The property '{0}' is not touched").format(str(key)[:80]))
        if not (value is None or isinstance(value, bool) or NUM(value) or value == "" or _text(value, 1000) or
                _list(NUM, 0, 64)(value)):
            raise Refused(t("La proprietà «{0}» vuole un numero, un testo breve su una riga o un elenco di numeri",
                            "The property '{0}' wants a number, a short text on one line or a list of numbers").format(key))

    def object_custom_props(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        props, unset = args.get("props", {}), args.get("unset", [])
        if not isinstance(props, dict) or not isinstance(unset, list) or not (props or unset):
            raise Refused(t("object custom_props: servono props (un oggetto) o unset (un elenco)",
                            "object custom_props: props (an object) or unset (a list) are needed"))
        for key, value in props.items():
            self.prop(key, value)
        for key in unset:
            self.prop(key)

    def object_drape(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        args["surface"] = self.find(args.get("surface"), "surface")
        below = self.below(args["objects"])
        if args.get("align_normal"):
            self.kept([*args["objects"], *below], "non si posa secondo la pendenza di una superficie (align_normal)", "it is not laid along the slope of a surface (align_normal)")
        if args.get("mode") == "vertex_project":
            self.own_data(args["objects"])
        self.changed([*args["objects"], *below], moved=True)

    def object_scatter(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        args["surface"] = self.find(args.get("surface"), "surface")
        if "exclude" in args:
            args["exclude"] = self.find(args["exclude"], "exclude")
        self.same_kind(args["objects"], self.place(args))
        self.kept(args["objects"], "non se ne spargono copie, che starebbero ognuna a suo modo: duplicalo", "no copies of it are scattered, each of which would stand its own way: duplicate it")
        for name in args["objects"]:
            if {REGULAR, STANDS, CALL} & {*(self.objects[name].get("props") or {})}:  # each copy would bear the call of the first, and its button would put them all in its place
                raise Refused(t("«{0}» è un solido alzato sui resti, e non se ne spargono copie: duplicalo", "'{0}' is a solid raised on the remains, and no copies of it are scattered: duplicate it").format(name))
        each = max(self.objects[n].get("faces", 0) for n in args["objects"])
        self.added += int(each * args.get("count", 20) * (1 if args.get("linked") is False else 0.1))  # linked copies share the mesh
        self.reasonable()

    # -- modifiers, meshes ---------------------------------------------------------------------

    def modifier_props(self, props, checks: Callable[[str], list], what: str) -> dict:
        """``props`` of a modifier: numbers, flags and enumerations, and objects that are only read."""
        if not isinstance(props, dict):
            raise Refused(t("{0}: «props» vuole un oggetto JSON", "{0}: 'props' wants a JSON object").format(what))
        out = {}
        for key, value in props.items():
            found = checks(key) if isinstance(key, str) else []
            if not found:
                raise Refused(t("{0}: la proprietà «{1}» non è tra quelle offerte", "{0}: the property '{1}' is not among the offered ones")
                              .format(what, str(key)[:60]))
            if _ANY in found:
                value = self.one(value, key)
            elif not any(check(value) for check in found):
                raise Refused(t("{0}: «{1}» vuole {2}", "{0}: '{1}' wants {2}").format(what, key, wants(found[0])))
            out[key] = value
        return out

    def modified(self, names: list[str], kind: str | None, props: dict) -> None:
        """The triangles after a modifier added (``kind``) or changed. None that bends a solid raised on remains that lean."""
        if kind in _DEFORMS or (_FOLLOWS if kind else _BENDS) & {*props}:  # of one that is changed only the properties are known
            self.kept(names, "un modificatore che lo piega o lo sposta di lato non gli si dà", "it is given no modifier that bends it or moves it aside")
        if kind == "MIRROR":
            self.mirrored(names)
        for name in names:
            o = self.objects[name]
            faces = _modified(kind, props, o.get("faces", 0), o.get("size"))
            if kind == "BOOLEAN" and "object" in props:
                faces += self.objects[props["object"]].get("faces", 0)
            self.grow(name, faces)
            if kind not in _SAME_SIZE:
                o["size"] = None

    def do_modifier(self, args: dict) -> dict:
        action = self.pick(args, MODIFIER, "modifier")
        args["objects"] = self.own(args["objects"])
        if action in ("set", "move") and "name" not in args:
            raise Refused(t("modifier {0}: manca «name»", "modifier {0}: 'name' is missing").format(action))
        if action == "add":
            kind = args.get("type")
            if not isinstance(kind, str) or kind not in MODIFIERS:
                raise Refused(t("modifier add: il tipo «{0}» non è tra quelli offerti ({1})",
                                "modifier add: the type '{0}' is not among the offered ones ({1})").format(str(kind)[:60], ", ".join(MODIFIERS)))
            known = MODIFIERS[kind]
            args["props"] = self.modifier_props(args.get("props", {}), lambda k: [known[k]] if k in known else [], kind)
            self.modified(args["objects"], kind, args["props"])
        elif action == "set":
            args["props"] = self.modifier_props(args.get("props", {}), _any_modifier, args["name"])
            self.modified(args["objects"], None, args["props"])
        elif action == "apply":
            self.own_data(args["objects"])
            self.changed(args["objects"])
        return args

    def do_mesh_edit(self, args: dict) -> dict:
        op = self.pick(args, MESH_EDIT, "mesh_edit", "op")
        if op == "set_geometry":
            return self.set_geometry(args)
        args["objects"] = names = self.own(args["objects"])
        self.own_data(names)
        if op == "extrude" and (delta := args.get("delta")) and abs(delta[2]) > 1e-6 and max(abs(delta[0]), abs(delta[1])) > 1e-6:
            self.kept(names, "non si estrude di sbieco, che lo farebbe pendere", "it is not extruded aslant, which would make it lean")
        if op == "symmetrize":
            self.mirrored(names)
        if op not in _SHADES:
            self.changed(names)
        if op == "set_face_material":
            self.material(args.get("material"))
        if op == "boolean":
            args["other"] = other = self.one(args.get("other"), "other")
            if other in names:
                raise Refused(t("mesh_edit boolean: «{0}» non si combina con sé stesso", "mesh_edit boolean: '{0}' does not combine with itself").format(other))
            kept = args.get("keep_other") is True and not args.get("keep_modifier")
            if self.objects[other].get("writable") is not True and not kept:
                raise Refused(t("«{0}» è in sola lettura: per usarlo in un'operazione booleana serve keep_other=true, senza keep_modifier",
                                "'{0}' is read-only: to use it in a boolean, keep_other=true is needed, without keep_modifier").format(other))
            for name in names:
                self.grow(name, self.objects[name].get("faces", 0) + self.objects[other].get("faces", 0))
            if not args.get("keep_other") and not args.get("keep_modifier"):
                self.below([other])
                self.gone([other])
        if op == "remesh" and "voxel_size" not in args:
            raise Refused(t("mesh_edit remesh: manca «voxel_size»", "mesh_edit remesh: 'voxel_size' is missing"))
        segments = args.get("segments", 1)
        times = {"subdivide": 4**args.get("levels", 1), "bevel": 1 + 3 * segments + segments**2, "extrude": 4, "inset": 4, "symmetrize": 2}
        for name in names:
            o = self.objects[name]
            size = o.get("size")
            self.grow(name, (_remeshed(size, args["voxel_size"]) if size else None) if op == "remesh" else o.get("faces", 0) * times.get(op, 1))
            if op in _ENLARGES:
                o["size"] = None
        return args

    def set_geometry(self, args: dict) -> dict:
        if len(args["objects"]) != 1 or "verts" not in args:
            raise Refused(t("mesh_edit set_geometry: servono un nome in objects e verts", "mesh_edit set_geometry: one name in objects and verts are needed"))
        name = args["objects"][0]
        if "material" in args:
            self.material(args["material"])
        if name in self.objects:
            self.own([name])
            self.own_data([name])
            self.kept([name], "la sua mesh non si sostituisce con un'altra", "its mesh is not replaced by another")
            self.changed([name])
            if {"collection", "location"} & {*args} or self.objects[name].get("type") != "MESH":
                raise Refused(t("mesh_edit set_geometry: «{0}» c'è già: solo la sua mesh si sostituisce, senza collection né location",
                                "mesh_edit set_geometry: '{0}' is already there: only its mesh is replaced, without collection or location").format(name))
        else:
            self.free_name(name)
            self.born(name, self.place(args))
        self.objects[name]["size"] = [max(v[k] for v in args["verts"]) - min(v[k] for v in args["verts"]) for k in range(3)]
        self.grow(name, sum(len(f) - 2 for f in args.get("faces", [])))
        return args

    # -- materials, set ------------------------------------------------------------------------

    def do_material(self, args: dict) -> dict:
        action = self.pick(args, MATERIAL, "material")
        if "objects" in args:
            args["objects"] = self.own(args["objects"])
            self.own_data(args["objects"])  # the slots are of the mesh
        name = args.get("name")
        if action == "set" and not (isinstance(name, str) and name in self.materials):
            self.materials[self.new_name(name)] = True
            self.after.append({"op": "set", "args": {"target": f"material:{name}", "values": {f'["{MADE}"]': name}}})
        elif action == "set":
            self.own_material(name)
        else:
            self.material(name)
        if action == "replace":
            self.material(args.get("replace_with"))
        return args

    def do_set(self, args: dict) -> dict:
        fields(args, {"target": _ANY, "values": _ANY}, "set")
        target, values = args.get("target"), args.get("values")
        if not isinstance(values, dict) or not values:
            raise Refused(t("set: «values» vuole almeno una proprietà", "set: 'values' wants at least one property"))
        found = re.fullmatch(r'(?:(?P<kind>object|material):(?P<name>[^"\\]+)|'
                             r'(?:bpy\.data\.)?(?P<many>objects|materials)\["(?P<key>[^"\\]+)"\](?:\.modifiers\["(?P<mod>[^"\\]+)"\])?)',
                             target.strip()) if _text(target, 300) else None
        if found is None or (found["mod"] and found["many"] != "objects"):
            raise Refused(t("set: «{0}» non è tra i bersagli offerti: object:Nome, material:Nome, objects[\"Nome\"].modifiers[\"Nome\"]",
                            "set: '{0}' is not among the offered targets: object:Name, material:Name, objects[\"Name\"].modifiers[\"Name\"]")
                          .format(str(target)[:80]))
        name = found["name"].strip() if found["name"] else found["key"]
        if "material" in (found["kind"] or found["many"]):
            self.own_material(name)
            fields(values, _MATERIAL_SET, f"set material:{name}")
            return {"target": f'materials["{name}"]', "values": values}
        if name not in self.objects:
            raise Refused(t("«{0}» non c'è nella scena", "'{0}' is not in the scene").format(name[:80]))
        self.own([name])
        if found["mod"]:
            values = self.modifier_props(values, _any_modifier, found["mod"])
            self.modified([name], None, values)
            return {"target": f'objects["{name}"].modifiers["{found["mod"]}"]', "values": values}
        posed: dict[str, list] = {}
        for key, value in values.items():
            custom = re.fullmatch(r'\["([^"\\]+)"\]', key)
            moves = re.fullmatch(r"(\w+?)(\[[0-2]\])?", key)
            if custom:
                self.prop(custom[1], value)
            elif moves and moves[1] in _MOVES:
                check = _MOVES[moves[1]]
                fields({key: value}, {key: check if moves[2] else _list(check, 3, 3)}, "set")
                self.below([name])
                if moves[2]:  # one of the three: the others stay as they are, and a size says nothing of the scale
                    posed.setdefault(moves[1], [0, 0, 0] if moves[1] == "rotation_euler" else [None] * 3)[int(moves[2][1])] = value
                else:
                    posed[moves[1]] = list(value) if moves[1] in ("rotation_euler", "scale") else [None] * 3
            else:
                fields({key: value}, _OBJECT_SET, f"set object:{name}")
        if posed:
            self.posed([name], posed.get("rotation_euler"), posed.get("scale", posed.get("dimensions")))
            self.changed([name, *self.below([name])], moved=True)
        return {"target": f'objects["{name}"]', "values": values}


def judge(tool: str, arguments: dict, scene: dict, into: str | None = None, outline: Callable[[str, float | None], tuple] | None = None,
          axis: Callable[[str], recon_batter.Lean | None] | None = None, allowed: Callable[[str, str], bool] | None = None,
          below: Callable[[Polygon, float], str | None] | None = None, ground: Callable[[list[str], np.ndarray], np.ndarray] | None = None,
          head: Callable[[str, tuple], tuple] | None = None) -> Plan:
    """The steps a build may send, or :class:`Refused`. ``into``: the collection of the objects that name none;
    ``outline`` and ``axis``: give the plan of the unit whose proxy is named, and how it leans; ``allowed``: whether the user wants what is
    theirs to decide, "regular" or "lean", of a unit; ``below``: the unit a solid with that plan at that height stands on; ``ground``: the
    heights of objects at points (x, y), NaN where they have nothing, for a top that follows them; ``head``: the highest surface of the
    survey about a unit within (x0, y0, x1, y1), a :class:`.recon_head.Head`, and whether it is of the "survey" or of the "proxy"."""
    judge_ = _Judge(scene if isinstance(scene, dict) else {}, into, outline, axis, allowed, below, ground, head)
    if tool != "batch":
        judge_.step(tool, arguments)
        return judge_.plan
    steps = fields(arguments, {"steps": _ANY}, "batch").get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise Refused(t("batch: «steps» vuole da 1 a {0} passi, e al massimo 200 con quelli che aggiunge il plugin (un solid ne vale 3 o 4): dividi il lavoro in più costruzioni",
                        "batch: 'steps' wants 1 to {0} steps, and at most 200 with those the plugin adds (a solid is 3 or 4 of them): split the work into several builds").format(MAX_STEPS))
    for number, step in enumerate(steps, 1):
        try:
            fields(step, {"op": _ANY, "args": _ANY}, "batch")
            judge_.step(step.get("op"), step.get("args"))
        except Refused as exc:
            raise Refused(t("Passo {0}, nessuno è stato eseguito: {1}", "Step {0}, none was run: {1}").format(number, exc)) from exc
    return judge_.plan


def guard(server_tool: str, arguments: dict, scene: dict) -> str | None:
    """Why ``server_tool`` is not called with ``arguments`` on ``scene`` (see :func:`read_scene`), or None when it may.
    Whatever goes wrong while judging is a refusal."""
    try:
        if server_tool == "look":
            fields(arguments, LOOK, server_tool)
        else:
            judge(server_tool, arguments, scene)
    except Refused as exc:
        return str(exc)
    except Exception:  # a shape nobody foresaw
        return t("Richiesta in una forma non riconosciuta: non è stata inviata a Blender",
                 "A request in an unknown form: it was not sent to Blender")
    return None


__all__ = ["RECON", "CONTEXT", "CALL", "LINK", "LOOK", "MEASURE", "MODIFIERS", "Plan", "Refused", "USER", "a_regularity", "a_standing", "absent", "an_axis", "compass", "even_button",
           "fields", "follow_button", "guard", "inspected", "judge", "leaning_axis", "leaning_by", "marked", "regularity", "matches", "meant", "read_scene", "reserved",
           "STANDS", "amiss", "said", "standing_on", "tidy", "to_even", "to_follow", "with_shapes"]
