"""A Blender behind rust-blender-mcp, in memory: what the tools of the assistant need of it, answering as
version 0.5.7 does through :class:`ppg_blender_em.mcp_client.McpClient` (prose under ``text``, structure
under ``data``), with one history of undo steps shared by the server and by the user."""
from __future__ import annotations

import copy
import re

ROOT = "Scene Collection"
COLLECTION_ERROR = "Invalid arguments: no collection named '{0}'; available: PPG Proxy"


def thing(collection, kind="MESH", data=None, materials=(), parent=None, **props) -> dict:
    return {"type": kind, "collections": [collection] if isinstance(collection, str) else list(collection),
            "data": data, "materials": list(materials), "parent": parent, "props": props}


class Failed(Exception):
    pass


class FakeBlender:
    """``calls``: every call received; ``sent``: the steps of the batches that changed something."""

    def __init__(self):
        self.state = {
            "tree": {ROOT: ["PPG Proxy", "PPG Rilievo", "PPG Camere", "Collection"]},
            "props": {},  # of the collections
            "materials": ["Mat proxy", "Mat rilievo"],
            "objects": {
                "US12": thing("PPG Proxy", materials=["Mat proxy"], ppg_file="proxy/US12.glb", ppg_sha1="ab",
                              ppg_kind="proxy", ppg_node_id="n12", ppg_us="12", ppg_volume_m3=1.5),
                "US13": thing("PPG Proxy", materials=["Mat proxy"], ppg_file="proxy/US13.glb", ppg_kind="proxy",
                              ppg_shift=[486298.0, 2577982.0, 197.0]),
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
                c[1].get("action") != "list" or c[0] == "batch" and c[1].get("atomic") is not False]

    # -- the client ------------------------------------------------------------------------------

    def alive(self):
        return self.running

    def call(self, name, arguments):
        self.calls.append((name, copy.deepcopy(arguments)))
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
            if "props" in a.get("fields", []) and o["props"]:
                parts.append("props {...  in JSON}")
            lines.append("  ".join(parts))
            rows.append({"name": name, "type": o["type"], "props": copy.deepcopy(o["props"])})
        head = (f'scene "Scene" | frame 1\nfile /Users/someone/scavo.blend (unsaved changes) | revision: {self.revision}\n'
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
        rows = [{"name": m, "user_count": sum(m in o["materials"] for o in self.objects.values()) +
                 sum(m in found for found in self.elsewhere.values())}
                for m in self.state["materials"]][a.get("offset", 0):][:a["limit"]]
        return {"text": "materials", "data": {"materials": rows, "total": len(self.state["materials"])}}

    def _inspect(self, a):
        kind, _, name = a["target"].partition(":")
        if kind == "object":
            if name not in self.objects and name not in self.elsewhere:
                raise Failed(f"Invalid arguments: no object named '{name}'; available: US12")
            return f'<Object "{name}">\n'
        if name not in [c["name"] for c in self._walk()]:
            raise Failed(COLLECTION_ERROR.format(name))
        lines = [f'<Collection "{name}">'] + [f'  ["{k}"]: "{v}"' for k, v in self.state["props"].get(name, {}).items()]
        return "\n".join(lines) + "\n"

    def _measure(self, a):
        if a.get("action") == "check":
            return "".join(f"{n}: 8v 12e 6f 12t | 2 x 1 x 3 | 1 shell(s) | watertight\n  info  volume 6000000 cm3\n"
                           for n in a["objects"])
        names = a.get("objects") or list(self.objects)
        return "\n".join(f"{n}: min (0, 0, 1) max (2, 1, 4) size (2, 1, 3)" for n in names)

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
            return {"text": "Batch ran", "data": {"results": results}}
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
            for n in a["objects"]:
                del objects[n]
        elif action == "rename":
            objects[a["name"]] = objects.pop(a["objects"][0])
        elif action == "collection":
            mode = (a.get("options") or {}).get("mode") or a.get("mode")
            if mode == "create":
                self.state["tree"].setdefault(a["parent"], []).append(a["collection"])
            elif mode == "move":
                for n in a["objects"]:
                    objects[n]["collections"] = [a["collection"]]
        elif action == "custom_props":
            for n in a["objects"]:
                objects[n]["props"].update(a.get("props") or {})
                for k in a.get("unset") or []:
                    objects[n]["props"].pop(k, None)

    def _do_mesh_edit(self, a):
        if a["op"] == "set_geometry" and a["objects"][0] not in self.objects:
            self.objects[a["objects"][0]] = thing(a["collection"])
        elif a["op"] == "boolean" and not a.get("keep_other"):
            del self.objects[a["other"]]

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


__all__ = ["FakeBlender", "thing"]
