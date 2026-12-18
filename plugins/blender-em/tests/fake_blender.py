"""A Blender behind rust-blender-mcp, in memory: what the tools of the assistant need of it, answering as
version 0.5.7 does through :class:`ppg_blender_em.mcp_client.McpClient` (prose under ``text``, structure
under ``data``), with one history of undo steps shared by the server and by the user."""
from __future__ import annotations

import copy
import json
import re
import struct
import time

import numpy as np

ROOT = "Scene Collection"
COLLECTION_ERROR = "Invalid arguments: no collection named '{0}'; available: PPG Proxy"


def thing(collection, kind="MESH", data=None, materials=(), parent=None, tris=12, dims=(2, 1, 3), points_at=(), **props) -> dict:
    """``points_at``: the objects its modifiers and constraints refer to."""
    return {"type": kind, "collections": [collection] if isinstance(collection, str) else list(collection),
            "data": data, "materials": list(materials), "parent": parent, "tris": tris, "dims": list(dims),
            "points_at": list(points_at), "props": props}


_NONE = b'{"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[]}]} '
_NONE += b" " * (-len(_NONE) % 4)
GLB_EMPTY = struct.pack("<4sIIII", b"glTF", 2, 20 + len(_NONE), len(_NONE), 0x4E4F534A) + _NONE


def box(size=(2, 1, 3), at=(0, 0, 0), turn=0.0) -> tuple:
    """A box about its own origin, and where it stands: turned by ``turn`` radians about the vertical."""
    import trimesh

    solid = trimesh.creation.box(extents=size)
    matrix = trimesh.transformations.rotation_matrix(turn, [0, 0, 1])
    matrix[:3, 3] = at
    return np.asarray(solid.vertices), np.asarray(solid.faces), matrix


def _num(v) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".").replace("-0", "0" if round(v, 3) == 0 else "-0", 1)


def _ends(points) -> str:
    low, high = points.min(0), points.max(0)
    return " ".join(f"{k} ({', '.join(map(_num, v))})" for k, v in (("min", low), ("max", high), ("size", high - low)))


def _named(raw: bytes) -> bytes:
    """The glTF with its nodes called as the objects, two of the same name too, which trimesh does not write."""
    size = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + size])
    for node in doc["nodes"]:
        node["name"] = node.get("name", "").split("#", 1)[-1]
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    rest = raw[20 + size:]
    return struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest)) + struct.pack("<I4s", len(text), b"JSON") + text + rest


def _placed(matrix) -> np.ndarray:
    """What glTF can say of a place: a rotation and a scale along the axes of the object, no shear."""
    matrix = np.array(matrix, float)
    scale = np.linalg.norm(matrix[:3, :3], axis=0)
    u, _, v = np.linalg.svd(matrix[:3, :3] / scale)
    matrix[:3, :3] = u @ v * scale
    return matrix


class Failed(Exception):
    pass


class FakeBlender:
    """``calls``: every call received; ``sent``: the steps of the batches that changed something."""

    def __init__(self):
        self.state = {
            "tree": {ROOT: ["PPG Proxy", "PPG Rilievo", "PPG Camere", "Collection"]},
            "props": {},  # of the collections
            "material_props": {},
            "materials": ["Mat proxy", "Mat rilievo"],
            "objects": {
                "US12": thing("PPG Proxy", materials=["Mat proxy"], ppg_file="proxy/US12.glb", ppg_sha1="ab",
                              ppg_kind="proxy", ppg_node_id="n12", ppg_us="12", ppg_volume_m3=1.5),
                "US13": thing("PPG Proxy", materials=["Mat proxy"], ppg_file="proxy/US13.glb", ppg_kind="proxy",
                              ppg_shift=[512340.0, 4183760.0, 197.0]),
                "Rilievo": thing("PPG Rilievo", materials=["Mat rilievo"], ppg_file="survey.glb", ppg_kind="survey"),
                "IMG_1": thing("PPG Camere", kind="CAMERA"),
                "Cubo utente": thing("Collection"),
            }}
        self.elsewhere = {}  # objects of the file that are in no scene, and their materials
        self.selected = []
        self.calls, self.sent = [], []
        self.history, self.at = [copy.deepcopy(self.state)], 0
        self.revision, self.running = 3, True
        self.answers = {}  # name of a tool: the answer to give instead
        self.before_batch = None
        self.shift = [300000.0, 4500000.0, 99.0]  # ppg_shift of the scene, None: the live link never ran
        # the proxies stand apart from what is built, which is about the origin
        self.shapes = {"US12": box(at=(50, 0, 0)), "US13": box(at=(60, 0, 0))}  # name: (vertices, faces, 4x4 matrix) of a mesh, Z up; a box when it is not here, None: no faces
        self.places = {}  # the matrix of an empty
        self.hidden = set()
        self.islands = {}  # how many, when not one
        self.opened = set()  # the meshes a check finds open, with an edge of more than two faces
        self.cages = {}  # the bound_box of an object when it is not the box of its surface: (low, high) in its own space
        self.instanced = {}  # an empty: the shape the collection it instances brings, with its name
        self.hang = set()  # the tools that do not answer until they are taken out of here, or the caller gives up
        self.framed = []  # the selections framed in the 3D view
        self.started = self.closed = 0  # how many times, as a client

    # -- of the user -----------------------------------------------------------------------------

    def add(self, name, *args, **kwargs):
        self.state["objects"][name] = thing(*args, **kwargs)
        self.push()

    def collection(self, name, parent=ROOT):
        self.state["tree"].setdefault(parent, []).append(name)
        self.push()

    def user(self, change):
        """A change the user makes by hand: ``change(state)``, one undo step."""
        change(self.state)
        self.push()

    def push(self):
        del self.history[self.at + 1:]
        self.history.append(copy.deepcopy(self.state))
        self.at += 1

    @property
    def objects(self):
        return self.state["objects"]

    def changes(self):
        """The calls that may change the scene."""
        return [c for c in self.calls if c[0] in ("object", "set", "modifier", "material", "mesh_edit", "undo") and
                c[1].get("action") != "list" and not c[1].get("dry_run") or c[0] == "batch" and c[1].get("atomic") is not False]

    # -- the client ------------------------------------------------------------------------------

    def start(self):
        self.started += 1

    def close(self):
        self.closed += 1
        self.running = False

    def alive(self):
        return self.running

    def call(self, name, arguments, check=None, timeout=None):
        self.calls.append((name, copy.deepcopy(arguments)))
        until = time.monotonic() + (60 if timeout is None else timeout)
        while name in self.hang and self.running:
            if check is not None:
                check()
            if time.monotonic() > until:
                return {"error": "Il server MCP non ha risposto"}
            time.sleep(0.01)
        if not self.running:
            return {"error": "Il server MCP non è in funzione"}
        if name in self.answers:
            return copy.deepcopy(self.answers[name])
        try:
            answer = getattr(self, "_" + name)(arguments)
        except Failed as exc:
            return {"error": str(exc)}
        return answer if isinstance(answer, dict) else {"text": answer}

    def _walk(self, name=ROOT, depth=0):
        yield {"name": name, "depth": depth, "exclude": False}
        for child in self.state["tree"].get(name, []):
            yield from self._walk(child, depth + 1)

    def _scene(self, a):
        if a.get("view_layer_action") == "list":
            return {"text": "view layers", "data": {"active": "ViewLayer", "view_layers": [
                {"name": "ViewLayer", "active": True, "collections": list(self._walk())}]}}
        names = sorted(n for n in self.objects if not a.get("selected") or n in self.selected)
        offset, limit = a.get("offset", 0), a.get("limit", 100)
        lines, rows, page = [], [], names[offset:offset + limit]
        for name in page:
            o = self.objects[name]
            parts = [name, o["type"]]
            for f in a.get("fields") or []:
                if f == "coll":
                    parts.append(f"in [{', '.join(o['collections'])}]")
                elif f == "parent" and o["parent"]:
                    parts.append(f"parent {o['parent']}")
                elif f == "data" and o["type"] != "EMPTY":
                    data = self._data(name)
                    parts.append(f"data {data} ({sum(self._data(n) == data for n in self.objects)} users)")
                elif f == "mats" and o["materials"]:
                    parts.append(f"mats [{', '.join(o['materials'])}]")
                elif f == "scale":
                    parts.append("scale (1, 1, 1)")
                elif f == "dims":
                    parts.append(f"dims ({', '.join(map(str, o['dims']))})")
            row = {"name": name, "type": o["type"]}
            if "props" in a.get("fields", []):
                row["props"] = copy.deepcopy(o["props"])
                if o["props"]:  # as serde_json writes them: U+2028 and the like stay as they are
                    parts.append("props " + json.dumps(o["props"], ensure_ascii=False, separators=(",", ":")))
            if "tris" in a.get("fields", []) and o["type"] == "MESH":
                row["tris"], row["tris_evaluated"] = o["tris"], name not in self.hidden
                parts.append(f"{o['tris']}t " + ("base (not evaluated: hidden)" if name in self.hidden else "eval"))
            lines.append("  ".join(parts))
            rows.append(row)
        head = (f'scene "Scene" | frame 1\nfile /Users/someone/scavo.blend | revision: {self.revision}\n'
                "active none | mode OBJECT | selected 0\n")
        head += f"objects {offset + 1}-{offset + len(page)} of {len(names)}:\n" if names else "objects: none match\n"
        data = {"total": len(names), "offset": offset, "objects": rows}
        if offset + len(page) < len(names):
            data["next_offset"] = offset + len(page)
        return {"text": head + "\n".join(lines) + "\n", "data": data}

    def _data(self, name):
        return self.objects[name]["data"] or name + " mesh"

    def _material(self, a):
        assert a["action"] == "list"
        rows = []
        for m in self.state["materials"][a.get("offset", 0):][:a["limit"]]:
            users = [n for n, o in self.objects.items() if m in o["materials"]] + [n for n, found in self.elsewhere.items() if m in found]
            rows.append({"name": m, "users": users[:50], "user_count": len(users)})
        return {"text": "materials", "data": {"materials": rows, "total": len(self.state["materials"])}}

    def _object(self, a):
        """By themselves are called only the dry run of delete, which tells what hangs together and changes nothing, and
        select, one step of undo as in Blender."""
        if a["action"] == "select":
            for n in a["objects"]:
                if n not in self.objects:
                    raise Failed(f"Invalid arguments: no object named '{n}'; available: US12")
                if n in self.hidden:
                    raise Failed(f"Invalid arguments: '{n}' is hidden or not in the active view layer, so operators cannot act on it; make it visible first")
            self.selected = list(a["objects"])
            self.push()
            return f"Selected {len(a['objects'])} object(s)"
        assert a["action"] == "delete" and a["dry_run"] is True
        doomed = a["objects"]
        for n in doomed:
            if n not in self.objects:
                raise Failed(f"Invalid arguments: no object named '{n}'")
        data = [None if self.objects[n]["type"] == "EMPTY" else self._data(n) for n in doomed]
        items = [{"name": n, "type": self.objects[n]["type"], "parent": self.objects[n]["parent"], "data": d,
                  "children": [c for c, o in self.objects.items() if o["parent"] == n],
                  "data_removed": d is not None and all(m in doomed for m in self.objects if self._data(m) == d)}
                 for n, d in zip(doomed, data)]
        references = []
        for by, o in self.objects.items():
            if by in doomed:
                continue
            if o["parent"] in doomed:
                references.append({"object": o["parent"], "kind": "child", "by": by, "detail": "its child: unparented and kept in place"})
            references += [{"object": n, "kind": "modifier", "by": by, "detail": "modifier M.object"} for n in o["points_at"] if n in doomed]
        return {"text": "Dry run", "data": {"dry_run": True, "objects": items, "references": references}}

    def _exec(self, a):
        """The only script of the plugin frames what is selected; it has no name in it."""
        assert a["read_only"] is True and "view_selected" in a["code"] and not any(n in a["code"] for n in self.objects)
        self.framed.append(list(self.selected))
        return "ok (no output)"

    def _inspect(self, a):
        kind, _, name = a["target"].partition(":")
        if a["target"] == "scene":
            lines = ['<Scene "Scene">', "  frame_end: 250"]
            if self.shift is not None:
                lines.append(f"  [\"ppg_shift\"]: ({', '.join(f'{v:.3f}'.rstrip('0').rstrip('.') for v in self.shift)})")
            return "\n".join(lines) + "\n"
        if kind == "material":
            if name not in self.state["materials"]:
                raise Failed(f"Invalid arguments: no material named '{name}'; there are no materials")
            props = self.state["material_props"].get(name, {})
            return "\n".join([f'<Material "{name}">', "  roughness: 0.5"] + [f'  ["{k}"]: "{v}"' for k, v in props.items()]) + "\n"
        if kind in ("mesh", "curve"):
            if kind == "curve" or name not in [self._data(n) for n, o in self.objects.items() if o["type"] == "MESH"]:
                raise Failed(f"Invalid arguments: no {kind} named '{name}'; available: US12 mesh")
            return f'<Mesh "{name}">\n'
        if kind == "object":
            if name not in self.objects and name not in self.elsewhere:
                raise Failed(f"Invalid arguments: no object named '{name}'; available: US12")
            rows = self._world(name)
            rows = " ".join("(" + ", ".join(_num(v) for v in row) + ")" for row in rows)
            parent = self.objects.get(name, {}).get("parent")
            return f'<Object "{name}">\n  type: MESH\n' + (f'  parent: <Object "{parent}">\n' if parent else "") + f"  matrix_world: [{rows}]\n"
        if name not in [c["name"] for c in self._walk()]:
            raise Failed(COLLECTION_ERROR.format(name))
        lines = [f'<Collection "{name}">'] + [f"  {k}: True" for k in self.state.get("flags", {}).get(name, [])] + [f'  ["{k}"]: "{v}"' for k, v in self.state["props"].get(name, {}).items()]
        return "\n".join(lines) + "\n"

    def _measure(self, a):
        if a.get("action") == "raycast":
            return {"text": "rays", "data": {"results": [self._ray(k, r, a.get("objects") or list(self.objects)) for k, r in enumerate(a["rays"])]}}
        if a.get("action") == "check":
            return "".join(f"{n}: 8v 13e 6f 12t | 2 x 1 x 3 | 2 shell(s) | open\n  ERROR 1 non-manifold edges (three or more faces share an edge)\n"
                           if n in self.opened else f"{n}: 8v 12e 6f 12t | 2 x 1 x 3 | 1 shell(s) | watertight\n  info  volume 6000000 cm3\n"
                           for n in a["objects"])
        lines = []
        for n in a.get("objects") or list(self.objects):
            shape = self.shapes.get(n, box()) if self.objects[n]["type"] == "MESH" else self.shapes.get(n)
            vertices, faces, matrix = shape or ([[0, 0, 0]], [], np.eye(4))
            place = np.asarray(matrix, float)
            if a.get("action") == "islands":  # of the surface, modifiers applied; only of the meshes
                if self.objects[n]["type"] == "MESH":
                    used = np.asarray(vertices, float)[np.unique(faces)] @ place[:3, :3].T + place[:3, 3]
                    many = self.islands.get(n, 1)
                    lines.append(f"{n}: {many} island(s)")
                    lines += [f"  #{k + 1}: {len(faces)} face(s), {_ends(used)}" for k in range(min(many, 25))]
                    lines += [f"  ... ({many - 25} more island(s))"] if many > 25 else []
                continue
            # the corners of the bound_box, where they stand
            low, high = self.cages.get(n) or (np.min(vertices, axis=0), np.max(vertices, axis=0))
            corners = np.array([[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])])
            lines.append(f"{n}: {_ends(corners @ place[:3, :3].T + place[:3, 3])}")
        return "\n".join(lines)

    def _ray(self, k, ray, names):
        """The first face a ray meets: by what is left and right of its sides, seen along it."""
        start, way = np.asarray(ray["origin"], float), np.asarray(ray["direction"], float)
        found = {"ray": k, "origin": ray["origin"], "direction": ray["direction"], "hit": False}
        best = np.inf
        for n in names:
            vertices, faces, matrix = self.shapes.get(n) or box()
            corners = (np.asarray(vertices, float) @ np.asarray(matrix, float)[:3, :3].T + np.asarray(matrix, float)[:3, 3])[np.asarray(faces)]
            normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            around = [np.cross(corners[:, (j + 1) % 3] - corners[:, j], start - corners[:, j]) @ way for j in range(3)]
            with np.errstate(divide="ignore", invalid="ignore"):
                far = ((corners[:, 0] - start) * normal).sum(1) / (normal @ way)
            inside = (np.all([a >= 0 for a in around], 0) | np.all([a <= 0 for a in around], 0)) & (np.abs(normal @ way) > 1e-12) & (far > 1e-6)
            if inside.any() and (near := np.where(inside, far, np.inf).argmin()) is not None and far[near] < best:
                best = far[near]
                found |= {"hit": True, "object": n, "distance": float(best), "point": (start + way * best).tolist(),
                          "normal": (normal[near] / np.linalg.norm(normal[near])).tolist()}
        return found

    def _world(self, name) -> np.ndarray:
        shape = self.shapes.get(name)
        return np.asarray(shape[2] if shape else self.places.get(name, np.eye(4)), float)

    def _file(self, a):
        """Export to glTF, as Blender does: Y up, a node per object with its place, single precision."""
        import trimesh

        assert a["action"] == "export" and a["path"].endswith(".glb")
        for n in a["objects"]:
            if n not in self.objects:
                raise Failed(f"Invalid arguments: no object named '{n}'; available: US12")
            if n in self.hidden:
                raise Failed(f"Invalid arguments: '{n}' is hidden or not in the active view layer, so operators cannot act on it; make it visible first")
        up = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1.0]])
        scene = trimesh.Scene()

        def place(n):  # under a parent of the same file, a node says where it is from that
            above = self.objects[n].get("parent")
            while above in self.objects and above not in a["objects"]:
                above = self.objects[above].get("parent")
            if above in a["objects"]:
                return place(above) @ _placed(np.linalg.inv(self._world(above)) @ self._world(n))
            return _placed(self._world(n))

        shapes = [(n, self.shapes.get(n, box()) if self.objects[n]["type"] == "MESH" else self.shapes.get(n)) for n in a["objects"]]
        shapes += [self.instanced[n] for n in a["objects"] if n in self.instanced]
        for k, (n, shape) in enumerate(shapes):
            if shape is not None:
                vertices, faces, matrix = shape
                matrix = place(n) if k < len(a["objects"]) else matrix
                mesh = trimesh.Trimesh(np.asarray(vertices, float) @ up[:3, :3].T, faces, process=False)
                scene.add_geometry(mesh, node_name=f"{k}#{n}", geom_name=f"{k} mesh", transform=up @ np.asarray(matrix, float) @ up.T)
        raw = _named(scene.export(file_type="glb")) if scene.geometry else GLB_EMPTY
        with open(a["path"], "wb") as f:
            f.write(raw)
        return {"text": f"Exported {len(a['objects'])} object(s) to {a['path']}",
                "data": {"path": a["path"], "format": "glb", "bytes": len(raw), "objects": len(a["objects"]), "whole_scene": False}}

    def _look(self, a):
        return {"text": "4 views, solid", "data": {"views": ["iso"], "shading": "solid"}}

    def _undo(self, a):
        step = 1 if a.get("redo") else -1
        done = 0
        for _ in range(a.get("steps", 1)):
            if not 0 <= self.at + step < len(self.history):
                break
            self.at += step
            done += 1
        self.state = copy.deepcopy(self.history[self.at])
        return f"{'Redid' if a.get('redo') else 'Undid'} {done} of {a.get('steps', 1)} step(s)."

    def _batch(self, a):
        if self.before_batch is not None:
            self.before_batch()
        results = []
        if a.get("atomic", True) is False:  # only reads are sent so
            for i, s in enumerate(a["steps"]):
                try:
                    results.append({"index": i, "op": s["op"], "ok": True, "text": getattr(self, "_" + s["op"])(s["args"])})
                except Failed as exc:
                    results.append({"index": i, "op": s["op"], "ok": False, "text": str(exc)})
            return {"text": "Batch ran", "data": {"results": results, "revision_before": self.revision, "revision_after": self.revision}}
        assert a.get("expected_revision") in (None, self.revision)
        before = copy.deepcopy(self.state)
        for i, s in enumerate(a["steps"]):
            try:
                getattr(self, "_do_" + s["op"])(s["args"])
            except (Failed, KeyError) as exc:
                self.state = before
                raise Failed(f"Batch step [{i}] {s['op']} ({s.get('id')}) failed: {exc}\nThe whole batch was rolled back") from exc
            results.append({"index": i, "id": s.get("id"), "op": s["op"], "ok": True, "text": f"{s['op']} done", "data": None})
        self.sent += a["steps"]
        self.revision += 1
        self.push()
        return {"text": "Batch committed", "data": {"results": results, "committed": True}}

    # -- the steps -------------------------------------------------------------------------------

    def _do_object(self, a):
        action, objects = a["action"], self.objects
        for n in a.get("objects", []):
            if n not in objects:
                raise Failed(f"no object named '{n}'")
        if action == "create":
            objects[a["name"]] = thing(a["collection"], kind="EMPTY" if a["kind"] in ("empty", "instance") else "MESH",
                                       materials=[a["material"]] if a.get("material") else [], parent=a.get("parent"))
        elif action == "duplicate":
            new = copy.deepcopy(objects[a["objects"][0]])
            new["collections"], new["data"] = [a["collection"]], None
            objects[a["name"]] = new
        elif action == "scatter":
            for k in range(a.get("count", 20)):
                new = copy.deepcopy(objects[a["objects"][0]])
                new["collections"], new["data"] = [a["collection"]], self._data(a["objects"][0])
                objects[f"{a['objects'][0]}.{k + 1:03d}"] = new
        elif action == "delete":
            self._forget(a["objects"])
        elif action == "join":
            self._forget(a["objects"][1:])
        elif action == "rename":
            objects[a["name"]] = objects.pop(a["objects"][0])
        elif action == "collection":
            mode = (a.get("options") or {}).get("mode") or a.get("mode")
            if mode == "create":
                self.state["tree"].setdefault(a["parent"], []).append(a["collection"])
            elif mode == "move":
                for n in a["objects"]:
                    objects[n]["collections"] = [a["collection"]]
            elif mode == "flags":
                if a["collection"] not in [c["name"] for c in self._walk()]:
                    raise Failed(COLLECTION_ERROR.format(a["collection"]))
                on = {k for k, v in a["options"].items() if v is True}
                off = {k for k, v in a["options"].items() if v is False}
                flags = self.state.setdefault("flags", {})
                flags[a["collection"]] = sorted({*flags.get(a["collection"], [])} - off | on)
        elif action == "custom_props":
            for n in a["objects"]:
                objects[n]["props"].update(a.get("props") or {})
                for k in a.get("unset") or []:
                    objects[n]["props"].pop(k, None)

    def _forget(self, names):
        """Objects taken away: who pointed at them points at nothing."""
        for n in names:
            del self.objects[n]
        for o in self.objects.values():
            o["points_at"] = [n for n in o["points_at"] if n not in names]

    def _do_mesh_edit(self, a):
        if a["op"] == "set_geometry" and a["objects"][0] not in self.objects:
            self.objects[a["objects"][0]] = thing(a["collection"])
        elif a["op"] == "boolean" and not a.get("keep_other"):
            self._forget([a["other"]])
        elif a["op"] == "separate_loose":
            for n in a["objects"]:
                self.objects[n + ".001"] = copy.deepcopy(self.objects[n]) | {"data": None}

    def _do_material(self, a):
        if a["name"] not in self.state["materials"]:
            self.state["materials"].append(a["name"])
        for n in a.get("objects", []):
            self.objects[n]["materials"] = [a["name"]]

    def _do_modifier(self, a):
        pass

    _do_measure = _do_modifier

    def _do_set(self, a):
        found = re.fullmatch(r"collection:(.+)", a["target"])
        if found:
            for key, value in a["values"].items():
                self.state["props"].setdefault(found[1], {})[key[2:-2]] = value
        found = re.fullmatch(r"material:(.+)", a["target"])
        if found:
            assert found[1] in self.state["materials"]
            for key, value in a["values"].items():
                if key.startswith("["):
                    self.state["material_props"].setdefault(found[1], {})[key[2:-2]] = value


__all__ = ["FakeBlender", "box", "thing"]
