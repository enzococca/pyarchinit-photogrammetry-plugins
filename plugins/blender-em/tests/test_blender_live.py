"""The live script in a real Blender: the objects of the manifest imported where the program built
them, a proxy built again replaced in place (its object and the material EMtools gave it kept), a
proxy changed in Blender never overwritten, a proxy gone removed.

Blender runs in a process of its own, as when the plugin starts it: ``PPG_TEST_BLENDER`` is a
Blender executable or a Python with the ``bpy`` module (``pip install bpy``); without either the
tests are skipped. The launcher's command line is tested without Blender."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from samples import emjson, project
from studio import isolate

from ppg_blender_em import blender, scene
from ppg_blender_em import emjson as em


@pytest.fixture(autouse=True)
def apart(tmp_path_factory, monkeypatch):
    """Even with its factory settings Blender writes into the user folder: the cache of the extensions and their Python."""
    folder = tmp_path_factory.mktemp("apart")
    isolate(folder, monkeypatch.setenv)
    return folder


def test_blender_keeps_out_of_the_user_folder(apart, tmp_path):
    exe = _bpy_runner()
    if exe is None:
        pytest.skip("no Blender: PPG_TEST_BLENDER is a Blender or a Python with bpy")
    script = tmp_path / "where.py"
    script.write_text("import bpy\nprint('PPG_RESULT', [bpy.utils.user_resource(k) for k in ('CONFIG', 'SCRIPTS', 'EXTENSIONS', 'DATAFILES')])", encoding="utf-8")
    said = subprocess.run([exe, *([] if Path(exe).name.startswith("python") else ["--background", "--factory-startup", "--python"]), str(script)],
                          env=blender.environment(), capture_output=True, close_fds=False, text=True, timeout=120).stdout
    where = next(line for line in said.splitlines() if line.startswith("PPG_RESULT"))
    assert where.count(str(apart)) == 4, where


def _bpy_runner():
    exe = os.environ.get("PPG_TEST_BLENDER")
    if not exe:
        return None
    return exe


DRIVER = textwrap.dedent('''
    import json, sys
    sys.path.insert(0, {package!r})
    import bpy
    import blender_live as live

    def state():
        out = {{}}
        for o in bpy.context.scene.objects:
            if o.type != "MESH":
                continue
            co = [o.matrix_world @ v.co for v in o.data.vertices]
            out[o.name] = {{"min": [min(c[i] for c in co) for i in range(3)],
                           "max": [max(c[i] for c in co) for i in range(3)],
                           "collection": o.users_collection[0].name, "kind": o.get("ppg_kind"),
                           "node_id": o.get("ppg_node_id"), "materials": [m.name for m in o.data.materials],
                           "pointer": o.as_pointer(), "detached": bool(o.get("ppg_detached"))}}
        return out

    step, done = {step!r}, {{}}
    if step == "first":
        bpy.ops.wm.read_factory_settings(use_empty=True)
    else:
        bpy.ops.wm.open_mainfile(filepath={blend!r})
    if step == "edit":  # a material of EMtools on US3, a vertex of USM2 moved by hand
        mat = bpy.data.materials.new("ep_Eta romana")
        o = bpy.data.objects["US3"]
        o.data.materials.clear()
        o.data.materials.append(mat)
        bpy.data.objects["USM2"].data.vertices[0].co.z += 0.5
    else:
        done = live.sync({manifest!r})
    print("PPG_RESULT " + json.dumps({{"done": done, "state": state(),
                                      "shift": list(bpy.context.scene.get("ppg_shift", []))}}))
    bpy.ops.wm.save_as_mainfile(filepath={blend!r})
''')


def _run(exe, tmp_path, manifest, step):
    script = tmp_path / f"driver_{step}.py"
    script.write_text(DRIVER.format(package=str(Path(blender.LIVE_SCRIPT).parent), manifest=str(manifest),
                                    blend=str(tmp_path / "scena.blend"), step=step), encoding="utf-8")
    if Path(exe).name.startswith("python"):
        cmd = [exe, str(script)]
    else:
        cmd = [exe, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env, close_fds=False)
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("PPG_RESULT ")), None)
    assert line is not None, (r.stdout + r.stderr)[-3000:]
    return json.loads(line.split(" ", 1)[1])


def test_the_command_line_of_blender(tmp_path):
    cmd = blender.command("/opt/blender/blender", tmp_path / "ppg_scene.json", tmp_path / "a.blend", emtools=True)
    assert cmd[:4] == ["/opt/blender/blender", str(tmp_path / "a.blend"), "--python", str(blender.LIVE_SCRIPT)]
    assert cmd[4:] == ["--", str((tmp_path / "ppg_scene.json").resolve()), "--emtools"]
    assert blender.LIVE_SCRIPT.exists()
    assert blender.find_blender(str(blender.LIVE_SCRIPT)) == str(blender.LIVE_SCRIPT)  # a configured file wins


def test_the_environment_of_blender(monkeypatch):
    env = {"PATH": "/usr/bin", "PYTHONHOME": "/app", "QT_PLUGIN_PATH": "/app/qt", "LD_LIBRARY_PATH": "/app",
           "LD_LIBRARY_PATH_ORIG": "/usr/local/lib", "DYLD_LIBRARY_PATH": "/app"}
    out = blender.environment(env)
    assert out == {"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/usr/local/lib", "DYLD_LIBRARY_PATH": "/app"}
    monkeypatch.setattr(sys, "frozen", True, raising=False)  # the packaged application, without the originals
    assert blender.environment({"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/app"}) == {"PATH": "/usr/bin"}


@pytest.fixture
def live(monkeypatch):
    """blender_live.py with a bpy that records its calls: what needs no Blender."""
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    bpy = MagicMock()
    bpy.types = SimpleNamespace(**{n: type(n, (), {}) for n in ("Operator", "Panel", "PropertyGroup")})
    bpy.ops.ed.undo_push.return_value = {"FINISHED"}
    bpy.context.window_manager.windows = [SimpleNamespace(screen=SimpleNamespace(areas=[]))]
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    spec = importlib.util.spec_from_file_location("blender_live_alone", Path(blender.LIVE_SCRIPT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Scene(dict):
    """A scene with one camera of the link and one object of it."""

    def __init__(self, *objects):
        super().__init__()
        self.objects = list(objects)

    def __bool__(self):  # as a scene of Blender, also without properties
        return True


def _camera(name="IMG_1"):
    from unittest.mock import MagicMock

    obj = MagicMock()
    obj.get = {"ppg_camera": name}.get
    return obj


def _manifest(tmp_path, **more):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"format": "ppg-blender-em", "objects": [], "cameras": [], **more}), encoding="utf-8")
    return str(path)


def test_a_sync_that_changes_something_is_one_undo_step(live, tmp_path):
    """Or the undo of the assistant, and the user's, would take back the proxy just updated with what was done before."""
    push = live.bpy.ops.ed.undo_push
    live.sync(_manifest(tmp_path), _Scene())
    assert not push.called  # nothing changed
    live.sync(_manifest(tmp_path), _Scene(_camera()))
    assert push.call_count == 1 and "PPG" in push.call_args.kwargs["message"]
    assert live.bpy.context.temp_override.call_args.kwargs == {"window": live.bpy.context.window_manager.windows[0]}


@pytest.mark.parametrize("failure", ["poll", "raises", "cancelled"])
def test_a_context_without_undo_does_not_stop_the_sync(live, tmp_path, failure):
    push = live.bpy.ops.ed.undo_push
    if failure == "poll":
        push.poll.return_value = False
    elif failure == "raises":
        push.side_effect = RuntimeError("context is incorrect")
    else:
        push.return_value = {"CANCELLED"}
    done = live.sync(_manifest(tmp_path), _Scene(_camera()))
    assert done["cameras"]["removed"] == 1 and any("undo" in line for line in live.STATE["log"])


def test_a_sync_that_fails_half_way_still_closes_its_step(live, tmp_path, monkeypatch):
    live.STATE["manifest"] = _manifest(tmp_path)
    monkeypatch.setattr(live, "sync_cameras", lambda *a: 1 / 0)
    assert live._tick() == live.INTERVAL
    assert live.bpy.ops.ed.undo_push.call_count == 1 and "division" in live.STATE["error"]


def test_what_is_sent_says_whether_it_is_a_reconstruction(live, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    class Obj(dict):
        type, select_get, select_set, hide_get = "MESH", lambda self: False, lambda self, on: None, lambda self: False

        def __init__(self, name):
            super().__init__()
            self.name = name

        def __eq__(self, other):
            return self is other

    objs = [Obj(n) for n in ("2.US4", "USM2", "Palma")]
    live.bpy.context.view_layer = SimpleNamespace(objects=MagicMock(__iter__=lambda self: iter(objs)))
    live.bpy.data.collections = {"PPG Ricostruzioni": SimpleNamespace(all_objects=[objs[0]]),
                                 "PPG Contesto ambientale": SimpleNamespace(all_objects=[objs[2]])}
    live.bpy.app.version_string = "5.1"
    live.bpy.ops.export_scene.gltf.side_effect = lambda filepath, **k: Path(filepath).write_bytes(b"")
    monkeypatch.setattr(live, "mesh_signature", lambda o: "x")
    live.send(objs, str(tmp_path / "manifest.json"), scene=_Scene(*objs))
    said = {n: json.loads((tmp_path / "ppg_inbox" / f"{n}.json").read_text()) for n in ("2.US4", "USM2", "Palma")}
    assert {n: (d["recon"], d["context"]) for n, d in said.items()} == {
        "2.US4": (True, False), "USM2": (False, False), "Palma": (False, True)}


class _Original(dict):
    """An object of PPG Ricostruzioni, with its custom properties."""

    type = "MESH"
    made = 100

    def __init__(self, name, of=None):
        super().__init__(of or {})  # a copy takes the custom properties too
        self.name = name
        _Original.made += 1
        self.session_uid = _Original.made  # Blender gives each object its own, and keeps it when it is renamed


def _imports(live, monkeypatch, tmp_path, scene, originals=()):
    """What sync imports of a hypothesis whose objects in Blender are ``Muro`` and ``Merlo``."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    (tmp_path / "p.glb").write_bytes(b"x")
    made = MagicMock(type="MESH", users_collection=[])
    made.data.materials = []
    monkeypatch.setattr(live, "_import", lambda path: [made])
    monkeypatch.setattr(live, "_collection", lambda scene, kind: MagicMock())
    monkeypatch.setattr(live, "mesh_signature", lambda o: "x")
    live.bpy.data.collections = {"PPG Ricostruzioni": SimpleNamespace(all_objects=list(originals))}
    record = {"name": "1.USVs1", "file": "p.glb", "sha1": "a", "kind": "proxy", "virtual": True, "objects": ["Muro", "Merlo"],
              "proposal": "p1"}
    return live.sync(_manifest(tmp_path, objects=[record]), scene)


def test_one_copy_of_a_hypothesis_in_blender(live, tmp_path, monkeypatch):
    """The reconstruction is in PPG Ricostruzioni: its proxy stays out until it is gone from there."""
    from unittest.mock import MagicMock

    muro, merlo = _Original("Muro"), _Original("Merlo")
    done = _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo), [muro, merlo])
    assert not done["imported"] and done["spared"] == ["1.USVs1"] and live.bpy.ops.ed.undo_push.call_count == 1  # of the marks
    assert _imports(live, monkeypatch, tmp_path, _Scene())["imported"] == ["1.USVs1"]
    # a copy that came before the original was back (undo) goes away
    copy = MagicMock(type="MESH")
    copy.name = "1.USVs1"
    copy.get = {"ppg_file": "p.glb", "ppg_sha1": "a", "ppg_sig": "x"}.get
    done = _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo, copy), [muro, merlo])
    assert done["removed"] == ["1.USVs1"] and live.bpy.ops.ed.undo_push.call_count == 3
    # a part of it is not the hypothesis: the whole one comes
    assert _imports(live, monkeypatch, tmp_path, _Scene(muro), [muro])["imported"] == ["1.USVs1"]


def test_an_original_renamed_makes_no_second_copy(live, tmp_path, monkeypatch):
    muro, merlo = _Original("Muro"), _Original("Merlo")
    _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo), [muro, merlo])
    assert muro["ppg_proposal"] == "p1"
    muro.name = "Muro nord, rivisto"
    assert _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo), [muro, merlo])["spared"] == ["1.USVs1"]
    other = _Original("Muro nord, rivisto")  # without the mark it is another object
    assert _imports(live, monkeypatch, tmp_path, _Scene(other, merlo), [other, merlo])["imported"] == ["1.USVs1"]


def _spared(live, monkeypatch, tmp_path, *there) -> bool:
    """Whether the originals are there for the link: else the proxy of the program comes."""
    return bool(_imports(live, monkeypatch, tmp_path, _Scene(*there), there)["spared"])


def test_a_copy_never_stands_for_its_original(live, tmp_path, monkeypatch):
    """Blender copies the marks with the object."""
    muro, merlo = _Original("Muro"), _Original("Merlo")
    assert _spared(live, monkeypatch, tmp_path, muro, merlo)
    copy = _Original("Muro.001", muro)
    assert _spared(live, monkeypatch, tmp_path, muro, merlo, copy)
    assert not _spared(live, monkeypatch, tmp_path, merlo, copy)
    muro.name = "Muro vecchio"  # the original, whatever it is called
    assert _spared(live, monkeypatch, tmp_path, muro, merlo, copy)
    second = _Original("Muro vecchio.001", muro)
    assert not _spared(live, monkeypatch, tmp_path, merlo, copy, second)
    copy.name = "Muro"  # chosen by the user
    assert _spared(live, monkeypatch, tmp_path, merlo, copy, second)
    assert not _spared(live, monkeypatch, tmp_path, merlo, copy, muro)  # which of the two is not known


def test_an_original_renamed_while_nobody_looked_is_not_guessed(live, tmp_path, monkeypatch):
    """The scene was saved, and the object renamed without the link: it looks like a copy whose original is gone."""
    muro, merlo = _Original("Muro"), _Original("Merlo")
    _spared(live, monkeypatch, tmp_path, muro, merlo)
    monkeypatch.setattr(live, "RUN", "another")
    muro.session_uid, muro.name = 9001, "Muro vecchio"
    assert not _spared(live, monkeypatch, tmp_path, muro, merlo)
    muro.name = "Muro"
    assert _spared(live, monkeypatch, tmp_path, muro, merlo)
    muro.name = "Muro vecchio"  # from now on it is followed again
    assert _spared(live, monkeypatch, tmp_path, muro, merlo)
    monkeypatch.setattr(live, "RUN", "a third")  # and a Blender that gives no number
    for o in (muro, merlo):
        o.session_uid = None
    assert _spared(live, monkeypatch, tmp_path, muro, merlo)
    muro.name = "Altro"
    assert not _spared(live, monkeypatch, tmp_path, muro, merlo)


def test_the_original_of_another_hypothesis_is_not_marked_again(live, tmp_path, monkeypatch):
    muro, merlo = _Original("Muro"), _Original("Merlo")
    muro.update(ppg_proposal="p2", ppg_original="Torre", ppg_called="Muro")
    (tmp_path / "t.glb").write_bytes(b"x")
    manifest = live.read_manifest
    other = {"name": "1.USVs2", "file": "t.glb", "sha1": "b", "kind": "proxy", "virtual": True, "objects": ["Torre"], "proposal": "p2"}
    monkeypatch.setattr(live, "read_manifest", lambda path: (d := manifest(path)) and {**d, "objects": [*d["objects"], other]})
    assert _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo), [muro, merlo])["spared"] == ["1.USVs2"]
    assert muro["ppg_proposal"] == "p2"


def test_the_timer_follows_a_new_name_without_a_step(live, tmp_path, monkeypatch):
    """A step of its own after each new name would stand between the user and the undo of it."""
    muro, merlo = _Original("Muro"), _Original("Merlo")
    live.bpy.context.scene = _Scene(muro, merlo)
    _imports(live, monkeypatch, tmp_path, live.bpy.context.scene, [muro, merlo])
    live.STATE.update(manifest=str(tmp_path / "manifest.json"), mtime=(tmp_path / "manifest.json").stat().st_mtime_ns, live=True)
    muro.name = "Muro vecchio"
    live._tick()
    assert muro["ppg_called"] == "Muro vecchio" and live.bpy.ops.ed.undo_push.call_count == 1
    live.STATE["live"] = False  # the updates of the program are off: the names are followed all the same
    muro.name = "Muro"
    live._tick()
    assert muro["ppg_called"] == "Muro"


def test_the_marks_are_one_undo_step(live, tmp_path, monkeypatch):
    """A property written by a timer outside any step would go with the next undo of the user."""
    muro, merlo = _Original("Muro"), _Original("Merlo")
    _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo), [muro, merlo])
    assert muro["ppg_original"] == "Muro" and live.bpy.ops.ed.undo_push.call_count == 1
    _imports(live, monkeypatch, tmp_path, _Scene(muro, merlo), [muro, merlo])
    assert live.bpy.ops.ed.undo_push.call_count == 1  # nothing written, no step


def test_the_hypothesis_comes_when_its_original_goes(live, tmp_path, monkeypatch):
    """Nothing else changes: the manifest is the same, the timer sees that an original is gone, or back."""
    muro, merlo = _Original("Muro"), _Original("Merlo")
    live.bpy.context.scene = _Scene(muro, merlo)
    _imports(live, monkeypatch, tmp_path, live.bpy.context.scene, [muro, merlo])
    live.STATE.update(manifest=str(tmp_path / "manifest.json"), mtime=(tmp_path / "manifest.json").stat().st_mtime_ns, live=True)
    done, sync = [], live.sync
    monkeypatch.setattr(live, "sync", lambda *a: done.append(sync(*a)) or done[-1])
    live._tick()
    assert not done
    there = live.bpy.data.collections["PPG Ricostruzioni"].all_objects
    there.remove(merlo)
    live._tick()
    live._tick()
    assert [d["imported"] for d in done] == [["1.USVs1"]]
    there.append(merlo)
    live._tick()
    assert len(done) == 2 and done[-1]["spared"] == ["1.USVs1"]


def test_the_live_script_in_blender(tmp_path):
    exe = _bpy_runner()
    if exe is None:
        pytest.skip("no Blender: PPG_TEST_BLENDER is a Blender or a Python with bpy")
    doc = project(tmp_path)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    report = scene.export_project(doc.chunk, folders)
    manifest = report["manifest"]
    first = _run(exe, tmp_path, manifest, "first")
    assert sorted(first["done"]["imported"]) == ["Rilievo Chunk 1", "US1", "US3", "USM2"]
    state = first["state"]
    assert state["US1"]["collection"] == "PPG Proxy" and state["Rilievo Chunk 1"]["collection"] == "PPG Rilievo"
    assert first["shift"] == report["shift"]
    # in Blender, Z up and shifted: where the program built the proxy, less the shift
    import numpy as np
    import trimesh

    for entry in doc.chunk.meta["proxies"]:
        world = np.asarray(trimesh.load(str(doc.chunk.data_dir / entry["file"]), process=False, force="mesh").vertices)
        got = state[entry["name"]]
        assert got["min"] == pytest.approx(world.min(0) - report["shift"], abs=1e-3)
        assert got["max"] == pytest.approx(world.max(0) - report["shift"], abs=1e-3)
    # the proxies built again in the program, US3 and USM2 deeper: US3 (given a material of EMtools)
    # changes in place, USM2 (changed by hand in Blender) is left as it is
    _run(exe, tmp_path, manifest, "edit")
    for entry in doc.chunk.meta["proxies"][1:]:
        f = doc.chunk.data_dir / entry["file"]
        mesh = trimesh.load(str(f), process=False, force="mesh")
        mesh.vertices[:, 2] -= 0.2
        mesh.export(str(f))
    assert scene.export_project(doc.chunk, folders)["written"] == ["USM2", "US3"]
    second = _run(exe, tmp_path, manifest, "again")
    assert second["done"]["updated"] == ["US3"] and second["done"]["detached"] == ["USM2"]
    us3 = second["state"]["US3"]
    assert us3["materials"] == ["ep_Eta romana"]  # the material EMtools gave it stays
    assert us3["min"][2] == pytest.approx(state["US3"]["min"][2] - 0.2, abs=1e-3)
    assert second["state"]["USM2"]["detached"]
    # US1 gone from the chunk: gone from Blender
    doc.chunk.meta["proxies"] = doc.chunk.meta["proxies"][1:]
    scene.export_project(doc.chunk, folders)
    third = _run(exe, tmp_path, manifest, "again")
    assert third["done"]["removed"] == ["US1"] and "US1" not in third["state"]


def test_the_names_of_the_matrix_in_blender(tmp_path):
    exe = _bpy_runner()
    if exe is None:
        pytest.skip("no Blender: PPG_TEST_BLENDER is a Blender or a Python with bpy")
    doc = project(tmp_path, model=False)
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path)
    report = scene.export_project(doc.chunk, scene.project_folders(emjson=em_path), em.load(em_path))
    first = _run(exe, tmp_path, report["manifest"], "first")
    assert sorted(first["state"]) == ["1.US1", "1.US3", "1.USM2"]  # the names EMtools pairs with the units
    assert all(v["node_id"] for v in first["state"].values())


ROUND = textwrap.dedent('''
    import json, sys
    sys.path.insert(0, {package!r})
    import bpy
    from mathutils import Vector
    from bpy_extras.object_utils import world_to_camera_view
    import blender_live as live

    step, out = {step!r}, {{}}
    if step == "first":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        out["done"] = live.sync({manifest!r})
        scene = bpy.context.scene
        cam = bpy.data.objects["IMG_0000"]
        dot = Vector({dot!r})
        view = world_to_camera_view(scene, cam, dot)
        out["view"] = [view.x, view.y, view.z]
        out["resolution"] = [scene.render.resolution_x, scene.render.resolution_y]
        out["background"] = cam.data.background_images[0].image.filepath if cam.data.background_images else ""
        out["cameras"] = sorted(o.name for o in bpy.data.collections["PPG Camere"].objects)
        # USM2 modelled by hand (5 cm higher), then sent to the program
        obj = bpy.data.objects["USM2"]
        for v in obj.data.vertices:
            v.co.z += 0.05
        out["sent"] = live.send([obj], {manifest!r})
    else:
        bpy.ops.wm.open_mainfile(filepath={blend!r})
        out["done"] = live.sync({manifest!r})
        obj = bpy.data.objects["USM2"]
        out["usm2"] = {{"detached": bool(obj.get("ppg_detached")), "file": obj.get("ppg_file"),
                        "count": len([o for o in bpy.data.objects if o.name.startswith("USM2")])}}
    print("PPG_RESULT " + json.dumps(out))
    bpy.ops.wm.save_as_mainfile(filepath={blend!r})
''')


def _round(exe, tmp_path, manifest, step, dot):
    script = tmp_path / f"round_{step}.py"
    script.write_text(ROUND.format(package=str(Path(blender.LIVE_SCRIPT).parent), manifest=str(manifest),
                                   blend=str(tmp_path / "giro.blend"), step=step, dot=[float(v) for v in dot]),
                      encoding="utf-8")
    cmd = [exe, str(script)] if Path(exe).name.startswith("python") else \
        [exe, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env, close_fds=False)
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("PPG_RESULT ")), None)
    assert line is not None, (r.stdout + r.stderr)[-3000:]
    return json.loads(line.split(" ", 1)[1])


def test_cameras_and_the_way_back_in_blender(tmp_path):
    exe = _bpy_runner()
    if exe is None:
        pytest.skip("no Blender: PPG_TEST_BLENDER is a Blender or a Python with bpy")
    import numpy as np
    from samples import DOT, add_cameras

    from ppg_blender_em import inbox

    doc = project(tmp_path)
    add_cameras(doc.chunk, tmp_path / "foto", n=2)
    folders = scene.project_folders(root=tmp_path / "Scavo")
    report = scene.export_project(doc.chunk, folders, cameras=True, max_side=320)
    shift = np.asarray(report["shift"])
    first = _round(exe, tmp_path, report["manifest"], "first", DOT - shift)
    assert first["cameras"] == ["IMG_0000", "IMG_0001"] and first["resolution"] == [320, 240]
    assert first["background"].endswith("IMG_0000.jpg")
    # Blender's camera sees the point where the pinhole of the undistorted photo sees it
    record = scene.read_manifest(folders.base)["cameras"][0]
    pose = np.asarray(record["matrix"])
    p = np.linalg.inv(pose) @ np.append(DOT - shift, 1.0)
    u = record["fx"] * p[0] / p[2] + record["cx"]
    v = record["fy"] * p[1] / p[2] + record["cy"]
    assert first["view"][0] == pytest.approx(u / 320, abs=0.004)  # the 1 % of fx and fy aside, a pixel
    assert first["view"][1] == pytest.approx(1 - v / 240, abs=0.004)
    assert first["view"][2] == pytest.approx(p[2], abs=1e-4)
    # the proxy modelled in Blender comes into the chunk, and back in Blender it is adopted, not doubled
    assert first["sent"] == ["USM2"] and [f.stem for f in inbox.pending(folders)] == ["USM2"]
    taken = inbox.take(doc.chunk, folders, None)
    assert taken["taken"] == ["USM2"] and taken["replaced"] == ["USM2"]
    entry = next(e for e in doc.chunk.meta["proxies"] if e["name"] == "USM2")
    assert entry["base"] == "blender" and entry["closed"] and entry["volume_m3"] > 0
    assert "USM2" in scene.export_project(doc.chunk, folders)["written"]
    again = _round(exe, tmp_path, report["manifest"], "again", DOT - shift)
    assert again["done"]["adopted"] == ["USM2"] and again["done"]["detached"] == []
    assert again["usm2"] == {"detached": False, "file": "EM/proxies/USM2.glb", "count": 1}
