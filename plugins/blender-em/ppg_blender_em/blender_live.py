"""The live link in Blender: the objects of a manifest of pyarchinit-photogrammetry, kept up to date.

Blender runs this file (``blender --python blender_live.py -- MANIFEST``: *Apri in Blender* of the
plugin starts it so; *Scripting > Apri* and *Esegui* with the manifest chosen in the panel does the
same). It imports the glTF files the manifest lists - the proxies of the units into the collection
``PPG Proxy``, the survey into ``PPG Rilievo`` - and then reads the manifest again every second, as
QGIS redraws the layers of the live link: a proxy built again in pyarchinit-photogrammetry changes
here by itself.

* A proxy keeps its object: only its mesh is replaced, so what EMtools gave it (the material of its
  epoch, its place in the lists) stays.
* An object changed in Blender (its vertices are not those imported) is never replaced nor removed:
  it is *detached* and said in the panel - the work done here wins.
* The shift of the coordinates goes into the scene (``ppg_shift``, and the ``BL_x_shift``... of
  EMtools / 3D Survey Collection when they are installed and not set yet).
* With EMtools 1.6 the em.json of the manifest can be loaded into EMtools from the panel (*Carica
  l'em.json in EMtools*), which pairs the proxies with the units by name.
* *Invia al programma* sends the selected objects (or those changed here) back: a glTF and a
  description each in ``ppg_inbox`` beside the manifest, which the program takes as the proxies of
  their units. When the program writes them again, the objects sent are *adopted* - they stay as
  they are, followed again by the link - instead of being imported a second time.
* The hypotheses have two looks, *Ipotesi* and *Realistico*: the manifest says which is on and what each is made of, and
  ``blender_look.py``, beside this file, makes the materials and puts them on; ``blender_day.py`` hides the proxies of what the model
  shows meanwhile, and lights a scene that has no light.
* What the program asks through ``ppg_ask``, beside the manifest, is answered: whether the look is on, the picture of the view
  (``blender_view.py``), the *Realistico* look of a hypothesis baked for the web site of the program (``blender_bake.py``).
* The cameras of the manifest go into ``PPG Camere``, with their pose, focal length, principal point
  and the undistorted photo behind each: looking through one, the proxies lie on the photo.

Only bpy and the Python of Blender: nothing of pyarchinit-photogrammetry is imported here.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import time
import uuid

import bpy

FORMAT = "ppg-blender-em"
COLLECTIONS = {"proxy": "PPG Proxy", "survey": "PPG Rilievo", "camera": "PPG Camere"}
RECONSTRUCTIONS, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"  # where the assistant builds
INBOX = "ppg_inbox"  # beside the manifest: what Blender sends back to the program
# on an object of a hypothesis: which one, its name then, its name at the last look and the number Blender gives it, in this
# run. Blender copies them with the object: a copy says the name and the number of its original
PROPOSAL, ORIGINAL, CALLED, NUMBER = "ppg_proposal", "ppg_original", "ppg_called", "ppg_number"
RUN = uuid.uuid4().hex[:8]
ASK = "ppg_ask"  # beside the manifest: what the program asks, and the answers
INTERVAL = 1.0  # seconds between two looks at the manifest
STATE = {"manifest": "", "mtime": None, "revision": None, "live": True, "log": [], "detached": [],
         "counts": {}, "error": "", "hypotheses": [], "standing": [],
         "looks": {}, "put": None, "put_on": None, "said": []}  # the looks of the manifest, the one put on last, what was said of them


def log(text: str) -> None:
    STATE["log"] = (STATE["log"] + [time.strftime("%H:%M:%S ") + text])[-12:]
    print("[ppg]", text)


def _beside(*modules: str):
    """The last of the ``modules``, from the folder of this file; None, and said, when they are not there (this file alone, pasted in the
    editor)."""
    here = [os.path.dirname(os.path.abspath(f)) for f in (globals().get("__file__"), *(t.filepath for t in getattr(bpy.data, "texts", ()))) if f]
    folder = next((f for f in here if os.path.isfile(os.path.join(f, modules[-1] + ".py"))), None)
    if folder is None:
        log(f"{modules[-1]}.py is not beside this script: what it does is not done")
        return None
    import importlib

    for name in modules:  # run again, after an update of the plugin
        sys.modules.pop(name, None)
    sys.path.insert(0, folder)
    try:
        return importlib.import_module(modules[-1])
    except Exception as exc:  # noqa: BLE001 - another version of Blender: the rest of the link goes on
        log(f"{modules[-1]}.py does not load: {exc}. What it does is not done")
        return None
    finally:
        sys.path.remove(folder)


def read_manifest(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get("format") == FORMAT else None


def mesh_signature(obj) -> str:
    """The vertices of a mesh in a few characters: changed in Blender, or as imported."""
    import numpy as np

    mesh = obj.data
    n = len(mesh.vertices)
    if not n:
        return "0"
    co = np.empty(n * 3, np.float64)
    mesh.vertices.foreach_get("co", co)
    return f"{n}:{len(mesh.polygons)}:{co.sum():.4f}:{np.abs(co).sum():.4f}"


def _collection(scene, kind: str):
    name = COLLECTIONS.get(kind, "PPG")
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def managed(scene=None) -> dict:
    """The objects this link imported: ``{file: [objects]}``."""
    out = {}
    for obj in (scene or bpy.context.scene).objects:
        rel = obj.get("ppg_file")
        if rel:
            out.setdefault(rel, []).append(obj)
    return out


def _edited(obj) -> bool:
    return obj.type == "MESH" and obj.get("ppg_sig") not in (None, mesh_signature(obj))


def _sent(obj) -> bool:
    """The object was sent to the program as it is now (*Invia al programma*)."""
    return obj.type == "MESH" and bool(obj.get("ppg_sent_sig")) and obj.get("ppg_sent_sig") == mesh_signature(obj)


def _sent_for(scene, record: dict) -> list:
    """Objects of this scene the link did not import, sent to the program and now back in the manifest
    as ``record``: by the id of their node, else by name (also with the code of the graph EMtools puts
    before it)."""
    name, node = record.get("name") or "", record.get("node_id")
    found = [o for o in scene.objects if not o.get("ppg_file") and _sent(o)
             and ((node and o.get("ppg_node_id") == node) or o.name == name or o.name.endswith("." + name))]
    return found[:1]


def _import(path: str) -> list:
    """The objects of a glTF file, imported (the importer selects them and puts them in the active
    collection; they are moved afterwards)."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def _hex(color: str | None):
    text = str(color or "").lstrip("#")
    try:
        return tuple(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (1.0,)
    except ValueError:
        return None


def _tag(obj, record: dict, sha1: str) -> None:
    obj["ppg_file"] = record["file"]
    obj["ppg_sha1"] = sha1
    obj["ppg_kind"] = record.get("kind") or ""
    for key in ("node_id", "us", "area", "tipo", "epoch", "graph_id", "volume_m3", "area_m2"):
        if record.get(key) not in (None, ""):
            obj["ppg_" + key] = record[key]
    if obj.type == "MESH":
        obj["ppg_sig"] = mesh_signature(obj)
    color = _hex(record.get("color"))
    if color is not None:
        obj.color = color


def _drop_mesh(mesh) -> None:
    """A mesh nobody uses any more, with the materials of the link it alone used."""
    if mesh is None or mesh.users:
        return
    mats = [m for m in mesh.materials if m is not None and m.get("ppg")]
    bpy.data.meshes.remove(mesh)
    for m in mats:
        if not m.users:
            bpy.data.materials.remove(m)


def _remove(objs) -> None:
    for obj in objs:
        data = obj.data if obj.type == "MESH" else None
        bpy.data.objects.remove(obj, do_unlink=True)
        _drop_mesh(data)


def _swap_mesh(old, new) -> None:
    """``new``'s mesh into the object ``old``; the materials of ``old`` stay when they are not the
    link's own (EMtools gives the proxies the material of their epoch)."""
    keep = [m for m in old.data.materials] if any(m is not None and not m.get("ppg") for m in old.data.materials) \
        else None
    data_old = old.data
    old.data = new.data
    old.matrix_world = new.matrix_world.copy()
    if keep is not None:
        old.data.materials.clear()
        for m in keep:
            old.data.materials.append(m)
    bpy.data.objects.remove(new, do_unlink=True)
    _drop_mesh(data_old)


def set_shift(scene, manifest: dict) -> None:
    shift = manifest.get("shift") or [0.0, 0.0, 0.0]
    scene["ppg_shift"] = [float(v) for v in shift]
    scene["ppg_crs"] = str(manifest.get("crs") or "")
    # EMtools reads the shift of the scene from 3D Survey Collection: set it when it is not set
    if all(hasattr(scene, a) for a in ("BL_x_shift", "BL_y_shift", "BL_z_shift")):
        if not any((scene.BL_x_shift, scene.BL_y_shift, scene.BL_z_shift)):
            scene.BL_x_shift, scene.BL_y_shift, scene.BL_z_shift = (float(v) for v in shift)
            if hasattr(scene, "BL_epsg") and manifest.get("epsg") and scene.BL_epsg in ("", "NotSet"):
                scene.BL_epsg = str(manifest["epsg"])


def _undo_step(message: str) -> None:
    """Close an undo step on what the link has just changed: a timer makes none by itself, and the next undo
    would take it back with the work of somebody else. Where the context allows none, the sync stands."""
    try:
        windows = list(getattr(bpy.context.window_manager, "windows", None) or [])
        with bpy.context.temp_override(window=windows[0]) if windows else contextlib.nullcontext():
            done = bpy.ops.ed.undo_push.poll() and "FINISHED" in bpy.ops.ed.undo_push(message=message)
        if not done:
            log("no undo step after the sync: Blender does not allow it now")
    except Exception as exc:  # noqa: BLE001 - the objects are in place, with or without their step
        log(f"no undo step after the sync: {exc}")


def sync(path: str, scene=None) -> dict:
    """Bring the scene up to the manifest at ``path``. Returns what happened: ``imported``,
    ``updated``, ``kept``, ``removed``, ``detached`` (changed in Blender: left as they are), ``spared`` (hypotheses whose
    own objects are all in PPG Ricostruzioni: their proxy, the same shape again, stays out until one is gone)."""
    scene = scene or bpy.context.scene
    manifest = read_manifest(path)
    if manifest is None:
        STATE["error"] = f"manifest not readable: {path}"
        return {"error": STATE["error"]}
    STATE["error"] = ""
    base = os.path.dirname(os.path.abspath(path))
    have = managed(scene)
    done = {"imported": [], "updated": [], "kept": [], "removed": [], "detached": [], "adopted": [], "spared": []}
    wanted, left, marked = set(), 0, False  # left: the objects detached now, and not by a sync before
    _follow()
    known = {r["proposal"] for r in manifest.get("objects") or [] if r.get("proposal")}
    for record in manifest.get("objects") or []:
        rel, sha1 = record.get("file"), record.get("sha1") or ""
        if not rel:
            continue
        objs = have.get(rel, [])
        if record.get("virtual") and _standing(record, known):
            marked = _mark(record, known) or marked
            done["spared"].append(record.get("name") or rel)
            continue  # not wanted: a copy that came before goes away below
        wanted.add(rel)
        if objs and all(o.get("ppg_sha1") == sha1 for o in objs):
            done["kept"].append(record.get("name") or rel)
            continue
        adopted = objs if objs and all(_sent(o) for o in objs) else (_sent_for(scene, record) if not objs else [])
        if adopted:  # the geometry came from here: the object stays as it is, the link follows it again
            for o in adopted:
                _tag(o, record, sha1)
                o["ppg_detached"] = False
                del o["ppg_sent_sig"]
            done["adopted"].append(record.get("name") or rel)
            continue
        if any(_edited(o) for o in objs):
            left += sum(not o.get("ppg_detached") for o in objs)
            for o in objs:
                o["ppg_detached"] = True
            done["detached"].append(record.get("name") or rel)
            continue
        file = os.path.join(base, rel)
        if not os.path.exists(file):
            continue
        new = _import(file)
        coll = _collection(scene, record.get("kind") or "")
        for o in new:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            coll.objects.link(o)
            for mat in (o.data.materials if o.type == "MESH" else []):
                if mat is not None:
                    mat["ppg"] = True  # the link's own: replaced with the mesh
        meshes = [o for o in new if o.type == "MESH"]
        if record.get("kind") == "proxy" and len(objs) == 1 and objs[0].type == "MESH" and len(meshes) == 1:
            _swap_mesh(objs[0], meshes[0])
            _remove([o for o in new if o is not meshes[0]])
            _tag(objs[0], record, sha1)
            done["updated"].append(record.get("name") or rel)
            continue
        _remove(objs)
        for o in new:
            _tag(o, record, sha1)
        (done["updated"] if objs else done["imported"]).append(record.get("name") or rel)
    for rel, objs in have.items():
        if rel in wanted:
            continue
        if any(_edited(o) for o in objs):
            left += sum(not o.get("ppg_detached") for o in objs)
            for o in objs:
                o["ppg_detached"] = True
            done["detached"].append(objs[0].name)
        else:
            done["removed"].append(objs[0].name)
            _remove(objs)
    set_shift(scene, manifest)
    hypotheses = [r for r in manifest.get("objects") or [] if r.get("virtual")]
    STATE.update(hypotheses=hypotheses, standing=[_standing(r, known) for r in hypotheses])
    STATE["looks"] = {"said": manifest.get("looks") or {}, "base": base}
    try:
        looked = put_look(scene)
    except Exception as exc:  # noqa: BLE001 - the objects of the manifest are in place, with or without a look
        looked = ""
        log(f"the look was not put on: {exc}")
    done["cameras"] = sync_cameras(scene, manifest, base)
    STATE.update(manifest=path, revision=manifest.get("revision"), detached=done["detached"],
                 counts={k: len(v) for k, v in done.items()})
    changed = {k: v for k, v in done.items() if v and k not in ("kept", "cameras", "spared")}
    if changed:
        log(f"revision {manifest.get('revision')}: " + "; ".join(f"{k} {', '.join(v)}" for k, v in changed.items()))
    if left or marked or {*changed} - {"detached"} or any(done["cameras"].values()):
        _undo_step("PPG: update from the program")
    elif looked:
        _undo_step(looked)
    return done


def put_look(scene) -> str:
    """The look the manifest asks for on the hypotheses of the scene; what was put on already is looked after, as the shapes
    change. The name of a step of undo when it is another look than before, "" when it is not: what is only looked after has none,
    as :func:`_follow`. A look the user took back with Ctrl+Z is left so."""
    if LOOKS is None or not STATE["looks"]:
        return ""
    looks, want = STATE["looks"]["said"], LOOKS.told(STATE["looks"]["said"])
    which = getattr(scene, "session_uid", scene.name)  # in a scene copied with a look on it, nothing was taken back
    there, before = LOOKS.read(scene), STATE["put"] if STATE["put_on"] == which else None
    if before is not None and LOOKS.same(before, want) and not LOOKS.same(there, want):
        return ""

    def say(text: str) -> None:
        if text not in STATE["said"]:
            STATE["said"].append(text)
            log(text)

    if before is None or not LOOKS.same(before, want):
        STATE["said"] = []
    known = {r["proposal"] for r in [*STATE["hypotheses"], *(looks.get("proposals") or [])] if r.get("proposal")}
    LOOKS.put(scene, looks, STATE["looks"]["base"], lambda r: _found(r, known), mesh_signature, say)
    _look_around(scene, want["on"], say)
    STATE.update(put=want, put_on=which)
    if there != want:
        scene[LOOKS.ASPECT] = json.dumps(want, sort_keys=True)
    if LOOKS.same(there, want):
        return ""
    LOOKS.views(want["on"])
    name = "Realistico" if want["on"] else "Ipotesi"
    log(f"look: {name}")
    return f"PPG: {name}"


def _look_around(scene, on: bool, say) -> None:
    """The proxies and the light of the scene while *Realistico* is ``on`` (``blender_day.py``), never the proxy of a hypothesis; the line where the
    hypotheses meet the remains, when their material has one (``blender_edge.py``)."""
    if AROUND is None:
        return
    virtual, built = {r.get("file") for r in STATE["hypotheses"]}, {*_originals()}
    for what, do in (("the proxies", lambda: AROUND.proxies(scene, on, mesh_signature, lambda o: o.get("ppg_file") in virtual or o in built)),
                     ("the light", lambda: AROUND.daylight(scene, on)),
                     ("the joints", lambda: LOOKS.blender_edge.put(scene, AROUND.models(scene) if on else [], mesh_signature, say))):
        try:
            do()
        except Exception as exc:  # noqa: BLE001 - the look is on all the same
            say(f"{what} of the scene stay as they are: {exc}")


def _opened(*_args) -> None:
    """Another file is open: its looks are not those put on here."""
    STATE.update(put=None, said=[])


def _safe(name: str) -> str:
    return "".join("_" if c in '\\/:*?"<>|' else c for c in name).strip(" .") or "proxy"


def _is_in(obj, collection: str) -> bool:
    """Whether an object is in a collection of this name, or in one inside it."""
    found = bpy.data.collections.get(collection)
    return found is not None and any(o == obj for o in found.all_objects)


def _originals() -> list:
    found = bpy.data.collections.get(RECONSTRUCTIONS)
    return list(found.all_objects) if found is not None else []


def _follow() -> None:
    """The marks of the originals say how they are called now: a new name is of the original when the number is its own, and
    never of a copy. Without a step of undo, which would stand between the user and the undo of the new name: one that takes
    the marks back takes the name back too."""
    for o in _originals():
        if not o.get(PROPOSAL) or getattr(o, "library", None) is not None:
            continue
        uid = getattr(o, "session_uid", None)
        number = f"{RUN}:{uid}" if uid is not None else None
        if number is not None and o.get(NUMBER) == number:
            if o.get(CALLED) != o.name:
                o[CALLED] = o.name
        elif o.name in (o.get(CALLED), o.get(ORIGINAL)):  # the scene was opened again, or the user gave it the name back
            if o.get(CALLED) != o.name:
                o[CALLED] = o.name
            if number is not None:
                o[NUMBER] = number


def _sure(obj) -> bool:
    return obj.name in (obj.get(ORIGINAL), obj.get(CALLED))


def _found(record: dict, known) -> dict:
    """The originals of a hypothesis that are in the reconstructions, by their name in the proposal; those of which two
    objects, or only a copy, may be the one are left out. ``known``: the proposals of the manifest, whose objects are not for
    others. The program has the same rule (``recon_originals.py``)."""
    there, key, out = _originals(), record.get("proposal"), {}
    for name in record.get("objects") or ():
        mine = [o for o in there if key and o.get(PROPOSAL) == key and o.get(ORIGINAL) == name]
        sure = [o for o in mine if _sure(o)]
        if not mine:  # not marked yet
            sure = [o for o in there if o.name == name and not (o.get(PROPOSAL) in known and _sure(o))]
        if len(sure) == 1:
            out[name] = sure[0]
    return out


def _standing(record: dict, known=()) -> bool:
    """Whether every object a hypothesis was built of is in the reconstructions, also with another name."""
    return bool(record.get("objects")) and len(_found(record, known)) == len({*record["objects"]})


def _mark(record: dict, known=()) -> bool:
    """The originals of a hypothesis marked as such, to be known under another name too. Whether a mark was written."""
    written = False
    for name, o in _found(record, known).items() if record.get("proposal") else ():
        if o.get(PROPOSAL) != record["proposal"]:
            o[PROPOSAL], o[ORIGINAL], o[CALLED] = record["proposal"], name, o.name
            written = True
    if written:
        _follow()  # their numbers
    return written


def send(objects, path: str, scene=None) -> list[str]:
    """The ``objects`` to the program, each a glTF in ``ppg_inbox`` beside the manifest at ``path``
    (Y-up and shifted, as the files of the project) with a description: the program takes them as the
    proxies of their units, with their volume. An object of the reconstructions, or of the context, is said
    to be one: it is never the proxy of a unit that was dug, whatever its name. The names sent."""
    import json as _json
    from datetime import datetime, timezone

    scene = scene or bpy.context.scene
    folder = os.path.join(os.path.dirname(os.path.abspath(path)), INBOX)
    os.makedirs(folder, exist_ok=True)
    view = bpy.context.view_layer
    before = [o for o in view.objects if o.select_get()], view.objects.active
    sent, hidden = [], []
    try:
        for obj in objects:
            if obj.type != "MESH":
                continue
            stem = os.path.join(folder, _safe(obj.name))
            for o in view.objects:
                o.select_set(False)
            if obj.hide_get():  # one that is hidden is not selected, and the file would be empty
                hidden.append(obj)
                obj.hide_set(False)
            obj.select_set(True)
            view.objects.active = obj
            part = stem + ".part.glb"
            bpy.ops.export_scene.gltf(filepath=part, export_format="GLB", use_selection=True, export_apply=True,
                                      export_yup=True, export_materials="NONE")  # the same file whatever its look
            os.replace(part, stem + ".glb")
            info = {"name": obj.name, "node_id": obj.get("ppg_node_id"), "kind": "proxy",
                    "recon": _is_in(obj, RECONSTRUCTIONS), "context": _is_in(obj, CONTEXT),
                    "shift": list(scene.get("ppg_shift", [0.0, 0.0, 0.0])),
                    "sent": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "blender": bpy.app.version_string}
            with open(stem + ".json.part", "w", encoding="utf-8") as f:
                _json.dump(info, f, ensure_ascii=False)
            os.replace(stem + ".json.part", stem + ".json")
            obj["ppg_sent_sig"] = mesh_signature(obj)
            sent.append(obj.name)
    finally:
        for o in view.objects:
            o.select_set(o in before[0])
        for o in hidden:
            o.hide_set(True)
        view.objects.active = before[1]
    if sent:
        log("sent to the program: " + ", ".join(sent))
    return sent


def _camera_signature(record: dict) -> str:
    import hashlib
    import json as _json

    keys = ("file", "matrix", "width", "height", "fx", "fy", "cx", "cy", "sha1")
    return hashlib.sha1(_json.dumps([record.get(k) for k in keys]).encode()).hexdigest()


def place_camera(obj, record: dict, image_path: str | None) -> None:
    """A camera of the program as a Blender camera: its pose (OpenCV axes: x right, y down, z forward;
    Blender's camera looks along -z with y up), its focal length and principal point on the frame of
    the photo, and the photo - undistorted by the program - behind it."""
    from mathutils import Matrix

    m = Matrix(record["matrix"])
    rot = m.to_3x3() @ Matrix(((1, 0, 0), (0, -1, 0), (0, 0, -1)))
    obj.matrix_world = Matrix.Translation(m.translation) @ rot.to_4x4()
    cam = obj.data
    w, h = float(record["width"]), float(record["height"])
    side = max(w, h)
    cam.sensor_fit = "AUTO"
    cam.sensor_width = 36.0
    cam.lens = 0.5 * (float(record["fx"]) + float(record["fy"])) * cam.sensor_width / side
    cam.shift_x = (w / 2.0 - float(record["cx"])) / side
    cam.shift_y = (float(record["cy"]) - h / 2.0) / side
    cam.display_size = float(record.get("display_size") or 0.3)
    if image_path and os.path.exists(image_path):
        image = bpy.data.images.load(image_path, check_existing=True)
        image.reload()
        bg = cam.background_images[0] if len(cam.background_images) else cam.background_images.new()
        bg.image = image
        bg.frame_method = "STRETCH"
        bg.alpha = 1.0
        cam.show_background_images = True


def sync_cameras(scene, manifest: dict, base: str) -> dict:
    """The cameras of the manifest in the collection ``PPG Camere``: made, moved, or taken away. A
    manifest without the list leaves them as they are."""
    records = manifest.get("cameras")
    done = {"cameras": 0, "removed": 0}
    if records is None:
        return done
    have = {o.get("ppg_camera"): o for o in scene.objects if o.get("ppg_camera")}
    coll = _collection(scene, "camera") if records else None
    for record in records:
        name = record.get("name")
        if not name:
            continue
        sig = _camera_signature(record)
        obj = have.pop(name, None)
        if obj is not None and obj.get("ppg_sig") == sig:
            continue
        if obj is None:
            obj = bpy.data.objects.new(name, bpy.data.cameras.new(name))
            coll.objects.link(obj)
        place_camera(obj, record, os.path.join(base, record["file"]) if record.get("file") else None)
        obj["ppg_camera"] = name
        obj["ppg_sig"] = sig
        obj["ppg_photo"] = record.get("photo") or ""
        done["cameras"] += 1
    for obj in have.values():
        data = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.cameras.remove(data)
        done["removed"] += 1
    size = manifest.get("resolution")
    if records and size and not scene.get("ppg_resolution"):
        # the frame of the photos, once: the user's own resolution is not touched afterwards
        scene.render.resolution_x, scene.render.resolution_y = int(size[0]), int(size[1])
        scene.render.resolution_percentage = 100
        scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
        scene["ppg_resolution"] = [int(size[0]), int(size[1])]
    if done["cameras"] or done["removed"]:
        log(f"cameras: {done['cameras']} placed, {done['removed']} removed")
    return done


def load_in_emtools(path: str) -> str:
    """The em.json of the manifest into EMtools 1.6 (``import.em_emjson``); what happened, in words."""
    manifest = read_manifest(path) or {}
    emjson = manifest.get("emjson")
    if not emjson or not os.path.exists(emjson):
        return "the manifest names no em.json"
    ops = getattr(bpy.ops, "import")
    if not hasattr(ops, "em_emjson"):
        return "EMtools 1.6 is not installed (EMtools 1.5 reads GraphML only)"
    try:
        result = ops.em_emjson(filepath=emjson)
    except Exception as exc:  # noqa: BLE001 - EMtools' own refusal, said in the panel
        return f"EMtools did not load {os.path.basename(emjson)}: {exc}"
    return f"em.json loaded in EMtools: {os.path.basename(emjson)}" if "FINISHED" in result else \
        f"EMtools did not load {os.path.basename(emjson)}"


def _asked() -> list[str]:
    """The questions of the program that wait for an answer."""
    folder = os.path.join(os.path.dirname(STATE.get("manifest") or ""), ASK)
    try:
        return sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".json")) if STATE.get("manifest") else []
    except OSError:
        return []


def _waited(stem: str) -> bool:
    """Whether the program still waits for the answer: it takes ``<id>.wait`` away when it gives up."""
    return os.path.exists(stem + ".wait")


def _answer(question: str) -> None:
    """One of them: what it asks for is ready when the manifest written before it has been followed."""
    stem = question[:-len(".json")]
    with open(question, encoding="utf-8") as f:
        asked = json.load(f)
    os.remove(question)  # another Blender on the same project finds it no more
    if float(asked.get("until") or 0) < time.time():
        return
    try:
        if not STATE.get("live"):
            said = {"error": "off"}
        elif asked.get("what") == "look":
            said = {"on": bool((STATE["put"] or {}).get("on")), "kept": STATE["said"]}
        elif asked.get("what") == "picture" and VIEW is not None:
            said = VIEW.picture(int(asked["size"]), stem + ".npy", lambda: _waited(stem))
        elif asked.get("what") == "bake" and BAKE is not None:
            said = BAKE.bake([str(n) for n in asked["objects"]], str(asked["glb"]), str(asked["png"]),
                             int(asked.get("faces") or 19000), int(asked.get("side") or 1024))
        else:
            said = {"error": f"{asked.get('what')}?"}
    except Exception as exc:  # noqa: BLE001 - who asked says it
        said = {"error": f"{type(exc).__name__}: {exc}"}
    if not _waited(stem):
        return
    with open(stem + ".part", "w", encoding="utf-8") as f:
        json.dump(said, f)
    os.replace(stem + ".part", stem + ".out")


def _tick():
    """The timer: what the manifest says, then what the program asked before that."""
    asked = _asked()
    _follow_manifest()
    for question in asked:
        try:
            _answer(question)
        except Exception as exc:  # noqa: BLE001 - the timer must not die; who asked has gone, and its folder too
            log(f"a question of the program was not answered: {exc}")
    return INTERVAL


def _follow_manifest() -> None:
    """The manifest again when it changed (its modification time), or when the objects of a hypothesis went, or came back: its
    proxy takes their place, or leaves it."""
    path = STATE.get("manifest")
    try:
        _follow()
    except Exception as exc:  # noqa: BLE001 - the timer must not die
        log(f"the objects of the hypotheses were not followed: {exc}")
    if not STATE.get("live") or not path:
        return
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return
    known = {r["proposal"] for r in STATE["hypotheses"] if r.get("proposal")}
    standing = [_standing(r, known) for r in STATE["hypotheses"]]
    if mtime != STATE.get("mtime") or standing != STATE["standing"]:
        STATE["mtime"], STATE["standing"] = mtime, standing
        try:
            sync(path)
        except Exception as exc:  # noqa: BLE001 - the timer must not die
            STATE["error"] = str(exc)
            log(f"error: {exc}")
            _undo_step("PPG: update from the program, interrupted")  # what was done before the error
        _redraw()
    else:
        try:
            put_look(bpy.context.scene)
        except Exception as exc:  # noqa: BLE001 - the timer must not die
            log(f"the look was not looked after: {exc}")


def _redraw() -> None:
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def start(path: str) -> None:
    """Follow the manifest at ``path`` (the timer survives the opening of another .blend)."""
    STATE["manifest"] = os.path.abspath(path)
    STATE["mtime"] = None
    if _opened.__name__ not in [getattr(f, "__name__", "") for f in bpy.app.handlers.load_post]:
        bpy.app.handlers.load_post.append(bpy.app.handlers.persistent(_opened))
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.1, persistent=True)


LOOKS = _beside("look_map", "blender_edge", "blender_look")
AROUND = _beside("blender_day")
VIEW = _beside("blender_view")
BAKE = _beside("blender_bake")


# ---------------------------------------------------------------------- the panel (3D view, N)
class PPG_OT_reload(bpy.types.Operator):
    bl_idname = "ppg.reload"
    bl_label = "Aggiorna ora"
    bl_description = "Read the manifest of pyarchinit-photogrammetry again"

    def execute(self, context):
        if not STATE.get("manifest"):
            self.report({"WARNING"}, "no manifest")
            return {"CANCELLED"}
        sync(STATE["manifest"], context.scene)
        return {"FINISHED"}


class PPG_OT_live(bpy.types.Operator):
    bl_idname = "ppg.live"
    bl_label = "Aggiornamento dal vivo"
    bl_description = "Follow the changes of pyarchinit-photogrammetry, or stop"

    def execute(self, context):
        STATE["live"] = not STATE.get("live")
        STATE["mtime"] = None
        return {"FINISHED"}


class PPG_OT_choose(bpy.types.Operator):
    bl_idname = "ppg.choose"
    bl_label = "Scegli il manifest..."
    bl_description = "The ppg_scene.json pyarchinit-photogrammetry wrote in the EM project"
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")  # type: ignore
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})  # type: ignore

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if read_manifest(self.filepath) is None:
            self.report({"ERROR"}, "not a manifest of pyarchinit-photogrammetry")
            return {"CANCELLED"}
        start(self.filepath)
        return {"FINISHED"}


class PPG_OT_send(bpy.types.Operator):
    bl_idname = "ppg.send"
    bl_label = "Invia al programma"
    bl_description = ("The selected objects (or those changed here, when none is selected) to "
                      "pyarchinit-photogrammetry, as the proxies of their units, with their volume")

    def execute(self, context):
        if not STATE.get("manifest"):
            self.report({"WARNING"}, "no manifest")
            return {"CANCELLED"}
        objs = [o for o in context.selected_objects if o.type == "MESH"] or \
            [o for o in context.scene.objects if o.type == "MESH" and o.get("ppg_detached")]
        if not objs:
            self.report({"WARNING"}, "select the proxies to send")
            return {"CANCELLED"}
        names = send(objs, STATE["manifest"], context.scene)
        self.report({"INFO"}, f"{len(names)} sent to pyarchinit-photogrammetry")
        return {"FINISHED"}


class PPG_OT_emtools(bpy.types.Operator):
    bl_idname = "ppg.load_emtools"
    bl_label = "Carica l'em.json in EMtools"
    bl_description = "The em.json of the EM project into EMtools 1.6, which pairs the proxies with the units"

    def execute(self, context):
        text = load_in_emtools(STATE.get("manifest") or "")
        log(text)
        self.report({"INFO"}, text)
        return {"FINISHED"}


class PPG_PT_panel(bpy.types.Panel):
    bl_label = "pyarchinit-photogrammetry"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PPG"

    def draw(self, context):
        layout = self.layout
        path = STATE.get("manifest")
        if not path:
            layout.operator("ppg.choose", icon="FILE_FOLDER")
            return
        layout.label(text=os.path.basename(os.path.dirname(path)) or path, icon="FILE")
        layout.label(text=f"revisione {STATE.get('revision')}")
        row = layout.row()
        row.operator("ppg.live", text="Dal vivo: sì" if STATE.get("live") else "Dal vivo: no",
                     icon="PLAY" if STATE.get("live") else "PAUSE")
        row.operator("ppg.reload", text="", icon="FILE_REFRESH")
        layout.operator("ppg.send", icon="EXPORT")
        layout.operator("ppg.load_emtools", icon="NODETREE")
        if STATE.get("error"):
            layout.label(text=STATE["error"], icon="ERROR")
        if STATE.get("detached"):
            box = layout.box()
            box.label(text="Modificati qui, non sostituiti:", icon="INFO")
            for name in STATE["detached"][:8]:
                box.label(text=name)
        for line in STATE.get("log", [])[-4:]:
            layout.label(text=line)
        layout.operator("ppg.choose", text="Altro manifest...", icon="FILE_FOLDER")


CLASSES = (PPG_OT_reload, PPG_OT_live, PPG_OT_choose, PPG_OT_send, PPG_OT_emtools, PPG_PT_panel)


def register() -> None:
    for cls in CLASSES:
        try:
            bpy.utils.register_class(cls)
        except ValueError:  # registered already (the script run twice)
            bpy.utils.unregister_class(cls)
            bpy.utils.register_class(cls)


def main(argv=None) -> None:
    argv = list(sys.argv if argv is None else argv)
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    register()
    path = args[0] if args else os.environ.get("PPG_BLENDER_MANIFEST", "")
    if path:
        start(path)
        try:
            sync(STATE["manifest"])
            STATE["mtime"] = os.stat(STATE["manifest"]).st_mtime_ns
        except Exception as exc:  # noqa: BLE001 - the panel says it, the timer tries again
            STATE["error"] = str(exc)
            log(f"error: {exc}")
        if "--emtools" in args:
            log(load_in_emtools(STATE["manifest"]))


if __name__ == "__main__":
    main()
