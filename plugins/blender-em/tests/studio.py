"""A real Blender on an EM project, for the tests: with a user folder and a home of its own, so that the settings, the
extensions and the files of who runs them are neither read nor written.

The live script runs as *Apri in Blender* runs it. Beside it runs this file, which does in Blender what a test writes for
the user (:meth:`Studio.user`): Python left in a folder, the answer beside it. A Blender in the background has no loop of events and no timers: there this
file takes their place and calls the timer of the live link itself, between one thing and the next; with a window the timers are Blender's.

Nothing is installed but, in that throwaway user folder, the extension of rust-blender-mcp, when the tests are given a server.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import textwrap
import time
from pathlib import Path

WAIT = 120.0  # seconds for Blender to come up, and for each answer


def blender_program() -> str | None:
    """The Blender to test with: only the one named for the tests, as they start it. Not ``PPG_BLENDER``, the one of the user."""
    path = os.environ.get("PPG_TEST_BLENDER")
    return path if path and os.path.isfile(path) and not Path(path).name.lower().startswith("python") else None


def server_program() -> Path | None:
    """The rust-blender-mcp named by PPG_TEST_BMCP, else the one the plugin has installed. Never installed from here."""
    from ppg_blender_em import server

    if named := os.environ.get("PPG_TEST_BMCP"):
        return Path(named) if Path(named).is_file() else None
    from pyarchinit_photogrammetry.plugins.manager import plugins_dir

    return server.binary(plugins_dir() / "blender-em")


NO_BLENDER = "no Blender: PPG_TEST_BLENDER is the program (a Python with bpy is not enough for these tests)"
NO_SERVER = "no rust-blender-mcp: PPG_TEST_BMCP is the program, else it is the one installed from the pane of the plugin"


USER = ("BLENDER_USER_RESOURCES", "BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS", "BLENDER_USER_DATAFILES")
MARK = "of-the-tests"  # a file in the user folder of Blender made by isolate()


def isolate(folder: Path, setenv=os.environ.__setitem__) -> None:
    """From now on Blender, and the server, see ``folder`` as the home, and a user folder of Blender in it. The folders Blender lets
    the user name one by one are set too: where they are, they count more than ``BLENDER_USER_RESOURCES``. And the temporary folder: a Blender with a window that ends leaves there the
    ``quit.blend`` of *Recover Last Session*, over the one of the user."""
    for name, where in (("BLENDER_USER_RESOURCES", "blender"), ("BLENDER_USER_CONFIG", "blender/config"), ("BLENDER_USER_SCRIPTS", "blender/scripts"),
                        ("BLENDER_USER_EXTENSIONS", "blender/extensions"), ("BLENDER_USER_DATAFILES", "blender/datafiles"),
                        ("HOME", "home"), ("USERPROFILE", "home"), ("XDG_DATA_HOME", "home/data"),
                        ("XDG_CONFIG_HOME", "home/config"), ("XDG_CACHE_HOME", "home/cache"), ("APPDATA", "home/roaming"),
                        ("LOCALAPPDATA", "home/local"), ("TMPDIR", "temp"), ("TEMP", "temp"), ("TMP", "temp")):
        (folder / where).mkdir(parents=True, exist_ok=True)
        setenv(name, str(folder / where))
    (folder / "blender" / MARK).touch()


def not_isolated(env=None) -> list[str]:
    """The user folders of Blender that in ``env`` are not those of :func:`isolate`: with one of them Blender reads and writes files
    of who runs the tests."""
    env = os.environ if env is None else env
    return [n for n in USER if not env.get(n) or not any((f / MARK).is_file() for f in (Path(env[n]), Path(env[n]).parent))]


def starts_blender(command, executable=None) -> bool:
    """Whether a ``command`` is Blender, or the server that opens it (``--blender`` is its option), not a file with that name in it."""
    words = [os.fsdecode(w) for w in ([command] if isinstance(command, (str, bytes, os.PathLike)) else command)]
    if len(words) == 1:  # a line for the shell, or a program in a folder with spaces
        words += words[0].split()
    names = [w.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower() for w in words]
    named = {os.environ[k] for k in ("PPG_TEST_BLENDER", "PPG_TEST_BMCP") if os.environ.get(k)}
    return "blender" in names[0] or bool({"blender", "blender.exe", "blender.app", "--blender"} & {*names}) or bool(named & {*words}) or \
        executable is not None and starts_blender([executable])


class Studio:
    """Blender open on the ``manifest``; ``folder`` for the files of this class; ``window`` False: in the background."""

    def __init__(self, exe: str, manifest: Path, folder: Path, window: bool = False, blend: Path | None = None):
        from ppg_blender_em import blender

        if found := not_isolated():
            raise RuntimeError(f"isolate() first: {', '.join(found)} of the user")
        self.box, self._count = folder / f"user-{time.monotonic_ns()}", 0
        self.box.mkdir(parents=True)
        command = blender.command(exe, manifest, blend)
        at = command.index("--python")
        mode = [] if window else ["--background", "--factory-startup"]
        command = [command[0], *mode, *command[1:at + 2], "--python", str(Path(__file__).resolve()), *command[at + 2:], "--studio", str(self.box)]
        self._log = open(self.box / "log.txt", "wb")
        self.process = subprocess.Popen(command, env=blender.environment(), stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT,
                                        close_fds=False, cwd=str(folder))
        try:
            self.user("pass")
        except BaseException:  # nobody else would close it
            self.close()
            raise

    def log(self) -> str:
        return (self.box / "log.txt").read_text(encoding="utf-8", errors="replace")[-4000:]

    def user(self, code: str, **values):
        """``code`` run in Blender, with ``live`` (the names of blender_live.py), ``bpy`` and the ``values``: what it leaves
        in ``out``. In the background the live link looks at its manifest just before."""
        self._count += 1
        ask, answer = self.box / f"{self._count:03d}.json", self.box / f"{self._count:03d}.out"
        part = ask.with_suffix(".part")
        part.write_text(json.dumps({"code": textwrap.dedent(code), "values": values}), encoding="utf-8")
        part.replace(ask)
        end = time.monotonic() + WAIT
        while not answer.exists():
            if self.process.poll() is not None or time.monotonic() > end:
                raise AssertionError(f"Blender did not answer ({self.process.poll()}):\n{self.log()}")
            time.sleep(0.02)
        said = json.loads(answer.read_text(encoding="utf-8"))
        assert "error" not in said, said["error"]
        return said["out"]

    def objects(self) -> dict:
        """The meshes of the scene: the box where they stand, the collection, the custom properties of the link."""
        return self.user("out = meshes()")

    def close(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self._log.close()


# in the background Blender has no loop of events: the extension answers from the sleeps of ours
BRIDGE = """
import glob, importlib.util, os, sys, time
if "bmcp_bridge" not in sys.modules:
    found = [p for end in ("so", "pyd") for p in glob.glob(os.environ["BLENDER_USER_EXTENSIONS"] + f"/**/bmcp_bridge*.{end}", recursive=True)]
    spec = importlib.util.spec_from_file_location("bmcp_bridge", found[0])
    sys.modules["bmcp_bridge"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["bmcp_bridge"])
bridge = sys.modules["bmcp_bridge"]
bridge.start(headless=True)
slept, state = time.sleep, {"in": False, "last": 0.0}
def sleep(seconds):
    if not state["in"]:
        state["in"] = True
        try:
            bridge.tick()
            if time.monotonic() - state["last"] > 0.5:
                live["_tick"]()
                state["last"] = time.monotonic()
        finally:
            state["in"] = False
    slept(min(seconds, 0.005))
time.sleep = sleep
"""


@contextlib.contextmanager
def linked_studio(exe: str, bmcp: Path, manifest: Path, folder: Path, folders, matrix, window: bool = True):
    """A Blender with a window, or without, and the session of the assistant in it, as ``(studio, session)``. To be called after :func:`isolate`:
    the extension is installed in the user folder of Blender, whichever that is."""
    from ppg_blender_em import recon_tools, server
    from ppg_blender_em.mcp_client import McpClient

    if not_isolated():
        raise RuntimeError("isolate() first: the extension would go into the Blender of the user")
    server._into_blender(bmcp, exe, lambda *a: None)
    studio, client = Studio(exe, manifest, folder, window=window), None
    try:
        if not window:
            studio.user(BRIDGE)
        client = McpClient(server.command(bmcp, studio.process.pid), server.environment())
        client.start()
        session = recon_tools.LiveSession(client, pid=studio.process.pid, folders=folders, matrix=matrix)
        end = time.monotonic() + WAIT
        while why := session.answers():
            assert time.monotonic() < end, f"{why}\n{studio.log()}"
            time.sleep(0.5)
        session.new_turn()
        yield studio, session
    finally:
        try:
            if client is not None:
                client.close()
        finally:
            studio.close()


# -- in Blender ------------------------------------------------------------------------------------

def _meshes() -> dict:
    import bpy

    out = {}
    for o in bpy.context.scene.objects:
        if o.type == "MESH":
            co = [o.matrix_world @ v.co for v in o.data.vertices] or [o.matrix_world.translation]
            out[o.name] = {"min": [min(c[i] for c in co) for i in range(3)], "max": [max(c[i] for c in co) for i in range(3)],
                           "collections": sorted(c.name for c in o.users_collection),
                           "props": {k: v for k, v in o.items() if isinstance(v, (str, int, float, bool))}}
    return out


def _make(name: str, size=(1, 1, 1), at=(0, 0, 0), into: str = "PPG Ricostruzioni"):
    """A box, as a step of undo of its own."""
    import bpy

    coll = bpy.data.collections.get(into) or bpy.data.collections.new(into)
    if coll.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(coll)
    mesh = bpy.data.meshes.new(name)
    x, y, z = (v / 2 for v in size)
    mesh.from_pydata([(a * x, b * y, c * z) for c in (-1, 1) for b in (-1, 1) for a in (-1, 1)], [],
                     [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)])
    obj = bpy.data.objects.new(name, mesh)
    obj.location = at
    coll.objects.link(obj)
    _push(f"made {name}")
    return obj


def _push(message: str) -> None:
    import bpy

    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        bpy.ops.ed.undo_push(message=message)


def _undo(redo: bool = False) -> None:
    """Ctrl+Z."""
    import bpy

    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        (bpy.ops.ed.redo if redo else bpy.ops.ed.undo)()


def _picture(path: str, size=(1000, 700)) -> None:
    """The reconstructions (orange) with the proxies (grey) and the survey, from the south-west and above, in a PNG. What covers the
    reconstructions - the ground over an older floor - is left out, else there would be nothing to see."""
    import bpy
    from mathutils import Vector

    scene = bpy.context.scene
    mine = {o for c in bpy.data.collections if c.name == "PPG Ricostruzioni" for o in c.all_objects}
    others = [o for o in scene.objects if o.get("ppg_kind") == "proxy"]
    for o in scene.objects:
        o.color = (0.9, 0.4, 0.1, 1) if o in mine else (0.5, 0.5, 0.55, 1) if o in others else (0.75, 0.68, 0.55, 1)
        o.hide_render = o not in mine and not o.get("ppg_kind")  # the cube every new scene of Blender has
    corners = [o.matrix_world @ Vector(c) for o in (mine or others) if o.type == "MESH" for c in o.bound_box]
    low, high = (Vector([f(c[i] for c in corners) for i in range(3)]) for f in (min, max))
    camera = bpy.data.objects.new("picture", bpy.data.cameras.new("picture"))
    scene.collection.objects.link(camera)
    away = Vector((-0.5, -0.8, 0.55)).normalized()
    camera.location = (low + high) / 2 + away * max(3.0, (high - low).length * 1.7)
    camera.rotation_euler = away.to_track_quat("Z", "Y").to_euler()
    scene.camera, scene.render.engine = camera, "BLENDER_WORKBENCH"
    scene.display.shading.color_type, scene.display.shading.show_cavity = "OBJECT", True
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = *size, 100
    scene.render.image_settings.file_format, scene.render.filepath = "PNG", path
    covering = []
    for _ in range(6):
        bpy.context.view_layer.update()
        hits, points = [], [o.matrix_world @ v.co for o in mine if o.type == "MESH" for v in o.data.vertices]
        points = points[::max(1, len(points) // 500)]
        for p in points:
            way = p - camera.location
            found, _at, _normal, _face, o, _matrix = scene.ray_cast(bpy.context.evaluated_depsgraph_get(), camera.location, way, distance=way.length - 0.01)
            hits += [o.original] if found and o.original not in mine else []
        if len(hits) < 0.5 * max(1, len(points)):
            break
        o = max({*hits}, key=hits.count)
        covering.append(o)
        o.hide_render = o.hide_viewport = True
    bpy.ops.render.render(write_still=True)
    for o in covering:
        o.hide_viewport = False


def _daylight(path: str, size=(1600, 1100), away=(-0.45, -0.8, 0.75)) -> None:
    """The reconstructions on the remains in the light of a day, from the south-west and high enough to look into the rooms, in a PNG."""
    import math

    import bpy
    from mathutils import Vector

    scene = bpy.context.scene
    shown = [o for o in scene.objects if o.type == "MESH" and not o.hide_render]
    mine = {o for c in bpy.data.collections if c.name == "PPG Ricostruzioni" for o in c.all_objects}

    def material(name, colour):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value, shader.inputs["Roughness"].default_value = (*colour, 1), 0.9
        return m

    wall, remains, ground = material("wall", (0.58, 0.38, 0.20)), material("remains", (0.22, 0.20, 0.19)), material("ground", (0.24, 0.22, 0.13))
    for o in shown:
        o.data.materials.clear()
        o.data.materials.append(wall if o in mine else remains)
    corners = [o.matrix_world @ Vector(c) for o in shown for c in o.bound_box]
    low, high = (Vector([f(c[i] for c in corners) for i in range(3)]) for f in (min, max))
    middle, large = (low + high) / 2, (high - low).length
    field = bpy.data.meshes.new("ground")
    field.from_pydata([(middle.x + a * 40 * large, middle.y + b * 40 * large, low.z + 0.005) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [], [(0, 1, 2, 3)])
    field.materials.append(ground)
    sun, camera = bpy.data.lights.new("sun", "SUN"), bpy.data.cameras.new("daylight")
    sun.energy, sun.angle, sun.color, camera.lens = 3.2, math.radians(0.6), (1, 0.95, 0.86), 50
    made = {k: bpy.data.objects.new(k, d) for k, d in (("ground", field), ("sun", sun), ("daylight", camera))}
    for o in made.values():
        scene.collection.objects.link(o)
    made["sun"].rotation_euler = Vector((-0.75, -0.2, 0.75)).to_track_quat("Z", "Y").to_euler()
    away = Vector(away).normalized()
    made["daylight"].location = middle + away * large * 1.75
    made["daylight"].rotation_euler = away.to_track_quat("Z", "Y").to_euler()
    scene.world = bpy.data.worlds.new("sky")
    scene.world.use_nodes = True
    sky = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    sky.inputs["Color"].default_value, sky.inputs["Strength"].default_value = (0.45, 0.62, 0.9, 1), 0.5
    scene.camera, scene.render.engine = made["daylight"], "CYCLES"
    scene.cycles.device, scene.cycles.samples, scene.cycles.use_denoising = "CPU", 96, True
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = *size, 100
    scene.render.image_settings.file_format, scene.render.filepath = "PNG", path
    bpy.ops.render.render(write_still=True)


def _asked(box: Path) -> list[Path]:
    return sorted(p for p in box.glob("*.json") if not p.with_suffix(".out").exists())


def _answer(box: Path, live: dict) -> None:
    import traceback

    import bpy

    for path in _asked(box):
        ask = json.loads(path.read_text(encoding="utf-8"))
        names = {"bpy": bpy, "live": live, "meshes": _meshes, "make": _make, "push": _push, "undo": _undo, "picture": _picture, "daylight": _daylight, "out": None, **ask["values"]}
        try:
            exec(compile(ask["code"], path.name, "exec"), names)
            bpy.context.view_layer.update()
            text = json.dumps({"out": names["out"]})
        except Exception:
            text = json.dumps({"error": traceback.format_exc()})
        part = path.with_suffix(".tmp")
        part.write_text(text, encoding="utf-8")
        part.replace(path.with_suffix(".out"))


def _serve(box: Path) -> None:
    import bpy

    live = bpy.types.PPG_OT_reload.execute.__globals__  # of the live script, which Blender ran before this one
    if bpy.app.background:  # no timers: as if a second passed before each thing the user does
        while True:
            if _asked(box):
                live["_tick"]()
                _answer(box, live)
            time.sleep(0.02)
    live["INTERVAL"] = 0.2
    bpy.app.timers.register(lambda: (_answer(box, live), 0.05)[1], persistent=True)


if __name__ == "__main__":
    import sys

    _serve(Path(sys.argv[sys.argv.index("--studio") + 1]))
