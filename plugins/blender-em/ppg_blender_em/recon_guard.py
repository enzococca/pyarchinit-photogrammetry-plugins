"""What the assistant may change in the Blender scene, decided before Blender hears of it.

The model writes only in ``PPG Ricostruzioni`` (and the collections under it) and in ``PPG Contesto
ambientale``; every other object, collection, mesh and material of the file is read-only. The rule is an
allow-list of the tools of rust-blender-mcp 0.5.7: :func:`judge` knows each action it accepts and each field
of it, and refuses everything else - an unknown field, a name that is not in the listing, a pattern that
reaches one protected object - so that what is not understood is not sent.

:func:`read_scene` lists the scene as the server tells it. What it cannot read is taken as protected.
"""
from __future__ import annotations

import copy
import math
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from .texts import t

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"
LIVE = ("PPG Proxy", "PPG Rilievo", "PPG Camere")  # COLLECTIONS of blender_live.py, which only Blender can import
ILLUSTRATIVE = "illustrative"  # custom property of the objects of the context
LINK = "ppg_"  # the custom properties by which the live link knows its objects
PAGE = 500  # rows asked at a time
PAGES, SECONDS = 100, 90.0  # of one listing
MAX_STEPS = 100  # of one build: the server takes 200 and the tools add their own
NAME_BYTES = 63  # of a name in Blender


class Refused(Exception):
    """Something that is not done; the text is for the user and for the model."""


# -- the listing -----------------------------------------------------------------------------------

def _unread() -> Refused:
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


_DATA = re.compile(r"data (.+) \((\d+) users\)")


def _row(line: str | None, row: dict, collections: dict) -> dict:
    """One object of the listing. ``parent`` is ``"?"`` and ``materials`` None when the line is not understood:
    such an object is protected, and may depend on any other."""
    kind, props = row.get("type"), row.get("props")
    entry = {"type": kind, "writable": False, "context": False, "ppg": False, "own_data": False, "data": None,
             "users": 0, "parent": "?", "materials": None, "collections": [], "props": props if isinstance(props, dict) else {}}
    head = f"{row['name']}  {kind}  "
    if line is None or not line.startswith(head) or not isinstance(props, dict) or "\n" in row["name"]:
        return entry
    found: dict[str, str] = {}
    for part in line[len(head):].split("  "):
        if part.startswith("props {"):
            break
        key = next((k for k in ("in", "parent", "data", "mats") if part.startswith(k + " ") and k not in found), None)
        if key is None:
            return entry
        found[key] = part[len(key) + 1:]

    def names(text: str, known) -> list[str] | None:
        if not (text.startswith("[") and text.endswith("]")):
            return None
        if any(", " in k and k in text for k in known):  # one name or two?
            return None
        return text[1:-1].split(", ") if text != "[]" else []

    inside = names(found.get("in", ""), collections)
    materials = names(found["mats"], ()) if "mats" in found else []
    data = _DATA.fullmatch("data " + found["data"]) if "data" in found else None
    if inside is None or materials is None or ("data" in found and data is None):
        return entry
    kinds = [collections.get(c, {}) for c in inside]
    entry |= {"collections": inside, "parent": found.get("parent"), "materials": materials,
              "ppg": any(c.get("ppg") for c in kinds),
              "context": any(c.get("context") for c in kinds) or bool(props.get(ILLUSTRATIVE)),
              "writable": bool(kinds) and all(c.get("writable") for c in kinds) and not
              {LINK + "file", LINK + "kind"} & {*props}}
    if data:
        entry["data"], entry["users"] = data[1], int(data[2])
    return entry


def read_scene(ask: Callable[[str, dict], dict], made: frozenset | set = frozenset()) -> dict:
    """The scene :func:`judge` judges on: ``root``, ``revision``, ``collections``, ``objects``, ``materials`` (by
    name, True when nothing protected uses it). ``ask(tool, arguments)`` calls the server and raises when it
    fails; ``made``: the materials the assistant created, its own even while nothing uses them."""
    until = time.monotonic() + SECONDS
    root, collections = _collections(ask("scene", {"view_layer_action": "list"}))
    objects: dict[str, dict] = {}
    twice, revision = set(), None
    for text, rows in _pages(ask, "scene", {"fields": ["coll", "parent", "data", "mats", "props"]}, "objects", until):
        lines = text.splitlines()
        found = re.search(r"\| revision: (\d+)", text)
        revision = int(found[1]) if found and revision is None else revision
        start = next((i + 1 for i, line in enumerate(lines) if re.fullmatch(r"objects \d+-\d+ of \d+:", line)), len(lines))
        for i, row in enumerate(rows):
            if row["name"] in objects:  # the one of a linked library has the name of another
                twice.add(row["name"])
            objects[row["name"]] = _row(lines[start + i] if start + i < len(lines) else None, row, collections)
    for name in twice:
        objects[name] |= {"writable": False, "parent": "?", "materials": None}
    for o in objects.values():
        if o["parent"] not in (None, "?") and o["parent"] not in objects:
            o["parent"] = "?"
    sharing = Counter((o["type"], o["data"]) for o in objects.values() if o["writable"] and o["data"])
    for o in objects.values():
        o["own_data"] = o["writable"] and (not o["data"] or o["users"] == sharing[o["type"], o["data"]])
    protected = [o["materials"] for o in objects.values() if not o["writable"]]
    readable = None not in protected
    used = Counter(m for o in objects.values() for m in {*(o["materials"] or ())})
    held = {m for found in protected for m in found or ()}
    materials = {}
    for _, rows in _pages(ask, "material", {"action": "list"}, "materials", until):
        for row in rows:
            name, users = row["name"], row.get("user_count")
            materials[name] = name not in materials and readable and name not in held and users == used[name] and \
                (users > 0 or name in made)
    return {"root": root, "revision": revision, "collections": collections, "objects": objects, "materials": materials}


# -- values ----------------------------------------------------------------------------------------

def _number(low: float = -1e6, high: float = 1e6) -> Callable:
    def check(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and low <= v <= high
    return check


def _int(low: int, high: int) -> Callable:
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def _bool(v) -> bool:
    return isinstance(v, bool)


def _list(check: Callable, low: int = 0, high: int = 1000) -> Callable:
    return lambda v: isinstance(v, (list, tuple)) and low <= len(v) <= high and all(check(x) for x in v)


def _text(v, size: int = 200) -> bool:
    return isinstance(v, str) and 0 < len(v) <= size and v.isprintable()


def _one(*values: str) -> Callable:
    return lambda v: isinstance(v, str) and v in values


def _enum(v) -> bool:
    """A value of an enumeration of Blender."""
    return isinstance(v, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", v) is not None


NUM, POS, UNIT = _number(), _number(0), _number(0, 1)
VEC3, VEC2, COLOR = _list(NUM, 3, 3), _list(NUM, 2, 2), _list(UNIT, 3, 4)
NAMES = _list(lambda v: isinstance(v, str) and bool(v.strip()), 1, 1000)
_ANY = object()  # checked by the code of the action

# the options of the add operators that are only numbers and flags
_PRIMITIVE = {"size": POS, "radius": POS, "depth": POS, "radius1": POS, "radius2": POS, "major_radius": POS,
              "minor_radius": POS, "vertices": _int(3, 512), "segments": _int(3, 512), "ring_count": _int(3, 512),
              "major_segments": _int(3, 512), "minor_segments": _int(3, 512), "subdivisions": _int(1, 7),
              "x_subdivisions": _int(1, 500), "y_subdivisions": _int(1, 500), "end_fill_type": _enum, "fill_type": _enum}
_POINTS = _list(_list(NUM, 3, 4), 2, 5000)
_SPLINE = {"points": _POINTS, "type": _enum, "closed": _bool, "handles_left": _POINTS, "handles_right": _POINTS,
           "radius": lambda v: POS(v) or _list(POS, 1, 5000)(v), "tilt": lambda v: NUM(v) or _list(NUM, 1, 5000)(v)}
_KINDS = {**{k: _PRIMITIVE for k in ("cube", "plane", "circle", "sphere", "ico_sphere", "cylinder", "cone", "torus", "grid")},
          "empty": {"radius": POS},
          "text": {"body": lambda v: isinstance(v, str) and len(v) <= 1000, "size": POS, "extrude": POS,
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
    "ARRAY": {"count": _int(1, 1000), "fit_type": _enum, "fit_length": POS, "use_relative_offset": _bool,
              "relative_offset_displace": VEC3, "use_constant_offset": _bool, "constant_offset_displace": VEC3,
              "use_object_offset": _bool, "use_merge_vertices": _bool, "offset_object": _ANY, "start_cap": _ANY,
              "end_cap": _ANY, "curve": _ANY, **_MERGE},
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
    "apply": {"objects": NAMES, "options": lambda v: isinstance(v, dict) and all(k in _PLACE and _bool(x) for k, x in v.items())},
    "origin": {"objects": NAMES, "origin": lambda v: VEC3(v) or _one("geometry", "bottom", "center_of_mass")(v)},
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
_PART = {"select": lambda v: isinstance(v, dict) and all(k in _SELECT and _SELECT[k](x) for k, x in v.items())}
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
CHANGES = ("object", "modifier", "mesh_edit", "set", "material")  # what a build is made of, besides measures


def fields(arguments, table: dict, what: str) -> dict:
    """``arguments`` when each of them is in ``table`` with a value it takes; refused otherwise."""
    if not isinstance(arguments, dict):
        raise Refused(t("{0}: gli argomenti non sono un oggetto JSON", "{0}: the arguments are not a JSON object").format(what))
    for key, value in arguments.items():
        if key not in table:
            raise Refused(t("{0}: il campo «{1}» non è tra quelli offerti ({2})", "{0}: the field '{1}' is not among the offered ones ({2})")
                          .format(what, str(key)[:60], ", ".join(table)))
        if table[key] is not _ANY and not table[key](value):
            raise Refused(t("{0}: il valore di «{1}» non è ammesso", "{0}: the value of '{1}' is not accepted").format(what, key))
    return arguments


def matches(pattern: str, name: str) -> bool:
    """The glob of the server: ``*`` and ``?``, whatever the case."""
    parts = (".*" if c == "*" else "." if c == "?" else re.escape(c) for c in re.sub(r"\*+", "*", pattern.lower()))
    return re.fullmatch("".join(parts), name.lower(), re.DOTALL) is not None


# -- the judge -------------------------------------------------------------------------------------

@dataclass
class Plan:
    """What may be sent: the steps with the names in place of the patterns, and what they leave."""

    steps: list[dict] = field(default_factory=list)  # {"op", "args"}
    names: list[str] = field(default_factory=list)  # the new objects: free in the whole file, or they are not these
    renamed: dict[str, str] = field(default_factory=dict)  # new name -> the one in the listing
    materials: list[str] = field(default_factory=list)  # created
    objects: dict[str, dict] = field(default_factory=dict)  # after the steps
    fresh: list[str] = field(default_factory=list)  # the objects of these the steps made


class _Judge:
    def __init__(self, scene: dict, into: str | None):
        scene = copy.deepcopy(scene)
        self.objects: dict[str, dict] = scene.get("objects") or {}
        self.collections = {k: v if isinstance(v, dict) else {"writable": v is True, "context": k == CONTEXT}
                            for k, v in (scene.get("collections") or {}).items()}
        self.materials: dict[str, bool] = scene.get("materials") or {}
        self.into, self.plan = into, Plan(objects=self.objects)
        self.taken = {o.get("data") for o in self.objects.values()} - {None}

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
        out, todo = {}, list(names)
        while todo:
            parent = todo.pop()
            for name, o in self.objects.items():
                if o.get("parent") == parent and name not in out and name not in names:
                    out[name] = None
                    todo.append(name)
        for name, o in self.objects.items():
            if o.get("parent") == "?" or (name in out and o.get("writable") is not True):
                raise Refused(t("«{0}», in sola lettura, dipende (o può dipendere) dagli oggetti da modificare",
                                "'{0}', which is read-only, depends (or may depend) on the objects to change").format(name))
        return list(out)

    def new_name(self, name, what: str = "name") -> str:
        if not isinstance(name, str) or not name or name != name.strip() or not name.isprintable() or \
                re.search(r'[*?"\\\[\]]|, |  ', name) or len(name.encode()) > NAME_BYTES:
            raise Refused(t("«{0}» vuole un nome nuovo di al più {1} byte, senza * ? \" \\ [ ] né virgole",
                            "'{0}' wants a new name of at most {1} bytes, without * ? \" \\ [ ] or commas").format(what, NAME_BYTES))
        return name

    def free_name(self, name) -> str:
        name = self.new_name(name)
        if name in self.objects or name in self.taken:
            raise Refused(t("Il nome «{0}» è già in uso nel file: scegline un altro",
                            "The name '{0}' is already used in the file: choose another").format(name))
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

    def born(self, name: str, context: bool, **more) -> None:
        self.objects[name] = {"type": "MESH", "writable": True, "own_data": True, "context": context, "parent": None,
                              "materials": [], "collections": [], "props": {}, "data": name, **more}
        self.plan.names.append(name)
        self.plan.fresh.append(name)

    def gone(self, names: list[str]) -> None:
        for name in names:
            del self.objects[name]
            self.plan.fresh = [n for n in self.plan.fresh if n != name]
        for o in self.objects.values():
            if o.get("parent") in names:
                o["parent"] = None

    def material(self, name) -> str:
        if not isinstance(name, str) or name not in self.materials:
            raise Refused(t("Il materiale «{0}» non c'è", "There is no material '{0}'").format(str(name)[:80]))
        return name

    def own_material(self, name) -> str:
        if self.materials[self.material(name)] is not True:
            raise Refused(t("Il materiale «{0}» non è solo delle ricostruzioni: creane uno nuovo",
                            "The material '{0}' is not of the reconstructions only: create a new one").format(name))
        return name

    # -- the tools -----------------------------------------------------------------------------

    def step(self, tool, arguments) -> None:
        if not isinstance(tool, str) or tool not in (*CHANGES, "measure"):
            raise Refused(t("«{0}» non è tra gli strumenti offerti ({1})", "'{0}' is not among the offered tools ({1})")
                          .format(str(tool)[:60], ", ".join((*CHANGES, "measure", "batch"))))
        if not isinstance(arguments, dict):
            fields(arguments, {}, tool)
        self.plan.steps.append({"op": tool, "args": getattr(self, "do_" + tool)(copy.deepcopy(arguments))})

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

    def object_create(self, args: dict) -> None:
        kind, options = args.get("kind"), args.get("options", {})
        if not isinstance(kind, str) or kind not in _KINDS:
            raise Refused(t("object create: il tipo «{0}» non è tra quelli offerti ({1})",
                            "object create: the kind '{0}' is not among the offered ones ({1})").format(str(kind)[:60], ", ".join(_KINDS)))
        fields(options, _KINDS[kind], f"object create {kind}")
        name = self.free_name(args.get("name"))
        context = self.collections[self.place(args)].get("context") is True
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
            if (self.collections[source].get("context") is True) != context:
                raise Refused(t("«{0}»: quello che sta in {1} non si mescola alle ricostruzioni",
                                "'{0}': what is in {1} does not mix with the reconstructions").format(source, CONTEXT))
        if "parent" in args:
            args["parent"] = self.one(args["parent"], "parent")
        if "material" in args:
            self.material(args["material"])
        args.setdefault("location", [0, 0, 0])  # or it goes where the 3D cursor is
        self.born(name, context, type={"empty": "EMPTY", "instance": "EMPTY", "text": "FONT", "curve": "CURVE"}.get(kind, "MESH"),
                  parent=args.get("parent"), materials=[args["material"]] if "material" in args else [])

    def object_transform(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        if not {*_PLACE} & {*args}:
            raise Refused(t("object transform: serve location, rotation o scale", "object transform: location, rotation or scale is needed"))
        self.below(args["objects"])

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
        more = {k: old.get(k) for k in ("type", "parent", "materials", "props")}
        self.born(name, self.collections[place].get("context") is True, **copy.deepcopy(more),
                  **({"data": old.get("data")} if args["linked"] else {}))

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
        for name in names:
            self.objects[name]["parent"] = parent or None

    def object_join(self, args: dict) -> None:
        args["objects"] = names = self.own(args["objects"])
        if len(names) < 2:
            raise Refused(t("object join: servono almeno due oggetti", "object join: at least two objects are needed"))
        self.own_data(names)
        self.below(names)
        if len({self.objects[n].get("context") is True for n in names}) > 1:
            raise Refused(t("object join: quello che sta in {0} non si mescola alle ricostruzioni",
                            "object join: what is in {0} does not mix with the reconstructions").format(CONTEXT))
        self.gone(names[1:])

    def object_apply(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        self.own_data(args["objects"])
        self.below(args["objects"])

    object_origin = object_apply

    def object_convert(self, args: dict) -> None:
        self.object_apply(args)
        for name in args["objects"]:
            self.objects[name]["type"] = "MESH"

    def object_drop(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        self.below(args["objects"])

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
            return
        if "objects" in args:
            raise Refused(t("object collection create: prima la collezione, poi gli oggetti con mode=move",
                            "object collection create: the collection first, then the objects with mode=move"))
        name, parent = self.new_name(args.get("collection"), "collection"), args.get("parent", self.into)
        if name in self.collections:
            raise Refused(t("La collezione «{0}» c'è già", "The collection '{0}' is already there").format(name))
        if not isinstance(parent, str) or self.collections.get(parent, {}).get("writable") is not True:
            raise Refused(t("Le collezioni nuove vanno sotto {0} o {1}", "New collections go under {0} or {1}").format(RECON, CONTEXT))
        self.collections[name] = dict(self.collections[parent])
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
        self.objects[name]["data"] = name
        for o in self.objects.values():
            if o.get("parent") == old:
                o["parent"] = name
        plan.names.append(name)
        if old in plan.fresh:
            plan.fresh = [name if n == old else n for n in plan.fresh]
        else:
            plan.renamed[name] = plan.renamed.pop(old, old)

    def prop(self, key, value=None) -> None:
        """A custom property the model may write."""
        if not _text(key, NAME_BYTES) or re.search(r'["\\\[\]]', key) or key.startswith((LINK, "_", "cycles")) or key == ILLUSTRATIVE:
            raise Refused(t("La proprietà «{0}» non si tocca", "The property '{0}' is not touched").format(str(key)[:80]))
        if not (value is None or isinstance(value, bool) or NUM(value) or (isinstance(value, str) and len(value) <= 1000) or
                _list(NUM, 0, 64)(value)):
            raise Refused(t("La proprietà «{0}» vuole un numero, un testo breve o un elenco di numeri",
                            "The property '{0}' wants a number, a short text or a list of numbers").format(key))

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
        self.below(args["objects"])
        if args.get("mode") == "vertex_project":
            self.own_data(args["objects"])

    def object_scatter(self, args: dict) -> None:
        args["objects"] = self.own(args["objects"])
        args["surface"] = self.find(args.get("surface"), "surface")
        if "exclude" in args:
            args["exclude"] = self.find(args["exclude"], "exclude")
        self.same_kind(args["objects"], self.place(args))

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
                raise Refused(t("{0}: il valore di «{1}» non è ammesso", "{0}: the value of '{1}' is not accepted").format(what, key))
            out[key] = value
        return out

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
        elif action == "set":
            args["props"] = self.modifier_props(args.get("props", {}), _any_modifier, args["name"])
        elif action == "apply":
            self.own_data(args["objects"])
        return args

    def do_mesh_edit(self, args: dict) -> dict:
        op = self.pick(args, MESH_EDIT, "mesh_edit", "op")
        if op == "set_geometry":
            return self.set_geometry(args)
        args["objects"] = names = self.own(args["objects"])
        self.own_data(names)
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
            if not args.get("keep_other") and not args.get("keep_modifier"):
                self.below([other])
                self.gone([other])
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
            if {"collection", "location"} & {*args} or self.objects[name].get("type") != "MESH":
                raise Refused(t("mesh_edit set_geometry: «{0}» c'è già: solo la sua mesh si sostituisce, senza collection né location",
                                "mesh_edit set_geometry: '{0}' is already there: only its mesh is replaced, without collection or location").format(name))
        else:
            self.free_name(name)
            self.born(name, self.collections[self.place(args)].get("context") is True,
                      materials=[args["material"]] if "material" in args else [])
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
            self.plan.materials.append(name)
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
                             target.strip()) if isinstance(target, str) else None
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
            return {"target": f'objects["{name}"].modifiers["{found["mod"]}"]',
                    "values": self.modifier_props(values, _any_modifier, found["mod"])}
        for key, value in values.items():
            custom = re.fullmatch(r'\["([^"\\]+)"\]', key)
            moves = re.fullmatch(r"(\w+?)(\[[0-2]\])?", key)
            if custom:
                self.prop(custom[1], value)
            elif moves and moves[1] in _MOVES:
                check = _MOVES[moves[1]]
                fields({key: value}, {key: check if moves[2] else _list(check, 3, 3)}, "set")
                self.below([name])
            else:
                fields({key: value}, _OBJECT_SET, f"set object:{name}")
        return {"target": f'objects["{name}"]', "values": values}


def judge(tool: str, arguments: dict, scene: dict, into: str | None = None) -> Plan:
    """The steps a build may send, or :class:`Refused`. ``into``: the collection of the objects that name none."""
    judge_ = _Judge(scene if isinstance(scene, dict) else {}, into)
    if tool != "batch":
        judge_.step(tool, arguments)
        return judge_.plan
    steps = fields(arguments, {"steps": _ANY}, "batch").get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise Refused(t("batch: «steps» vuole da 1 a {0} passi", "batch: 'steps' wants 1 to {0} steps").format(MAX_STEPS))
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


__all__ = ["RECON", "CONTEXT", "ILLUSTRATIVE", "LINK", "LOOK", "MEASURE", "MODIFIERS", "Plan", "Refused", "fields", "guard",
           "judge", "matches", "read_scene"]
