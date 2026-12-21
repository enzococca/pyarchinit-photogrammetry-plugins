"""The tools the assistant of the program builds reconstructions with, in the Blender opened by the plugin.

:func:`assistant_tools` gives the program six tools - ``scene``, ``measure``, ``look``, ``build``, ``undo`` and
``recon_propose`` - over a :class:`LiveSession`: the MCP client of rust-blender-mcp, the Blender it speaks to and
the Extended Matrix of the site. They are a curated part of the server's own tools: no Python, no files, no
renders. What ``build`` may change is judged by :mod:`.recon_guard` on a listing of the scene read just before;
what is refused never reaches Blender.

A build is one batch of the server, all or nothing and one step of undo: the collections that are missing, the
steps of the model, each followed by the marks of what it made and, last, a number written on ``PPG Ricostruzioni``.
By that number :meth:`LiveSession` undoes its own builds and never a change of the user.

The tools run in the thread of the assistant: nothing here touches Qt, and every wait has an end.
"""
from __future__ import annotations

import contextlib
import copy
import functools
import json
import logging
import math
import re
import struct
import threading
import time
import uuid
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import shapely

from . import recon_aspect, recon_batter, recon_head, recon_rooms, recon_shapes
from .emjson import Epoch, Matrix, Unit, _parsed
from .inbox import world_of
from .mcp_client import _without_folders
from .recon import TYPES, Ledger, live, propose
from .recon_guard import (AXIS, CALL, CONTEXT, LINK, LOOK, MEASURE, MESH_EDIT, MODIFIER, MODIFIERS, NAME_BYTES, NUM, OBJECT, RECON, REGULAR, STANDS, USER, Refused,
                          a_regularity, a_standing, absent, amiss, an_axis, fields, guard, inspected, judge, leaning_by, marked, matches, meant, read_scene, reserved, said, tidy,
                          to_even, to_follow, with_shapes)
from .recon_originals import MARKS, of_another, originals, refuse_unsure
from .texts import t

log = logging.getLogger(__name__)

ANSWER = 3600  # characters of an answer: the program cuts a longer one anywhere (TOOL_RESULT_CHARS)
SECONDS = 240.0  # of one tool, over all its calls to the server
BRIEF = 10.0  # of what the user asks to see at once: a selection, a collection shown
ISLAND_FACES = 500_000  # above, the surfaces of the objects are not looked at for their measures
ROUNDS = 40  # tool calls the program grants a request
STEP = "ppg_step"  # custom property of PPG Ricostruzioni: the last build
_DEAD = re.compile(r"no (reachable )?Blender|Lost the connection to Blender|no instance with pid", re.IGNORECASE)
_HIDDEN = re.compile(r"shift|epsg|geo_?position|(^|_)crs(_|$)", re.IGNORECASE)  # where the scene lies on Earth
# the custom properties that serve the live link, not the reader
_LINKS = {LINK + k for k in ("file", "sha1", "sig", "sent_sig", "node_id", "graph_id", "proposal", "original", "called", "number", "tint", "regular", "axis", "stands", "call", "shows")}
HIDES = 0.02  # the share of the preserved faces a hypothesis may hide before it is said
MUCH = 0.15  # above this share a proposal is refused once, when the same solid can be made to cover half as much or less
FLOATS = 0.35  # or when it has the ground below its bottom along more than this share of its plan
RAYS = 360  # by which it is measured, for each unit


def _ours(prop: str) -> bool:
    """Whether a custom property is of the live link, or of the looks."""
    return prop in _LINKS or prop.startswith(LINK + "look")


def _dead() -> Refused:
    return Refused(t("Blender non risponde: riaprilo dal pannello del plugin e riprova",
                     "Blender does not answer: open it again from the pane of the plugin and retry"))


def _slow() -> Refused:
    return Refused(t("Blender non risponde: forse sta lavorando, o aspetta una risposta in una sua finestra. Riprova tra poco",
                     "Blender does not answer: it may be working, or waiting for an answer in a window of its own. Try again soon"))


def _gone() -> str:
    return t("In Blender non ci sono più, o hanno un altro nome: {0}", "They are no longer in Blender, or have another name: {0}")


def _hidden(exc: Refused) -> Refused:
    """What the server says of an object that is hidden, in plain words; else ``exc``."""
    found = re.search(r"'(.+)' is hidden or not in the active view layer", str(exc))
    return Refused(t("«{0}» è nascosto in Blender: mostralo, poi riprova",
                     "'{0}' is hidden in Blender: show it, then try again").format(found[1])) if found else exc


# -- answers ---------------------------------------------------------------------------------------

def _texts(value):
    """Every text in a request, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _texts(v)


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str))


def _clean(value):
    """``value`` without the folders of the paths and without the shift of the scene."""
    if isinstance(value, str):
        return _without_folders(value)
    if isinstance(value, dict):
        return {_without_folders(str(k)): _clean(v) for k, v in value.items() if not _HIDDEN.search(str(k))}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def _cut(value, rows: int, chars: int):
    """``value`` with the long lists and texts cut, each saying how much is left out; a vector stays whole."""
    if isinstance(value, str):
        return value if len(value) <= chars else f"{value[:chars]} ... (+{len(value) - chars})"
    if isinstance(value, dict):
        out = {}
        for key, v in value.items():
            out[key] = _cut(v, rows, chars)
            if isinstance(v, list) and len(v) > max(rows, 4):
                out[f"{key}_left_out"] = len(v) - len(out[key])
        return out
    if isinstance(value, list):
        return [_cut(v, rows, chars) for v in (value if len(value) <= 4 else value[:max(rows, 4)])]
    return value


def _bounded(answer: dict, limit: int = ANSWER) -> dict:
    """``answer`` within ``limit`` characters of JSON."""
    if _size(answer) <= limit:
        return answer
    for rows, chars in ((60, 1500), (30, 1000), (15, 600), (8, 300), (4, 150), (4, 60)):
        out = _cut(answer, rows, chars)
        if _size(out) <= limit:
            return out
    return {"text": json.dumps(answer, ensure_ascii=False, default=str)[:limit // 2], "cut": True}


def _inside(collection: str, collections: dict) -> bool:
    """Whether a collection is PPG Ricostruzioni, or in it."""
    while collection in collections and collection != RECON:
        collection = collections[collection]["parent"]
    return collection == RECON


def _shift(text) -> list[float] | None:
    """The shift the live link wrote into the scene (``ppg_shift``), as ``inspect`` prints it."""
    found = [m[1] for line in str(text).split("\n") if (m := re.fullmatch(r' *\["ppg_shift"\]: [(\[]([^()\[\]]*)[)\]]', line))]
    try:
        out = [float(v) for v in found[0].split(",")] if len(found) == 1 else []
    except ValueError:
        return None
    return out if len(out) == 3 and all(map(math.isfinite, out)) else None


def _solids(path: Path) -> list[str] | None:
    """The names of the nodes of a glTF file that have faces, in their scene. None when the file cannot be read."""
    try:
        with open(path, "rb") as f:
            magic, _, _, size, kind = struct.unpack("<4sIIII", f.read(20))
            doc = json.loads(f.read(size)) if magic == b"glTF" and kind == 0x4E4F534A else None
        out, todo = [], [*doc["scenes"][doc.get("scene", 0)].get("nodes", [])]
        while todo:
            node = doc["nodes"][todo.pop()]
            todo += node.get("children", [])
            if "mesh" in node and any(p.get("mode", 4) >= 4 and doc["accessors"][p["attributes"]["POSITION"]]["count"] >= 3
                                      for p in doc["meshes"][node["mesh"]]["primitives"]):
                out.append(str(node.get("name")))
        return out
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error):
        return None


def _world(text: str) -> np.ndarray | None:
    """The ``matrix_world`` of an object as ``inspect`` prints it, with three decimals."""
    found = re.search(r"^  matrix_world: \[(\(.*\))\]$", text, re.M)
    rows = [[float(v) for v in row.split(",")] for row in re.findall(r"\(([-\d., ]+)\)", found[1])] if found else []
    return np.array(rows) if [len(r) for r in rows] == [4] * 4 else None


def _sheared(text: str, above: str | None = None) -> bool:
    """Whether an object, as ``inspect`` prints it, has a shear, which a node of glTF cannot say: the axes of its matrix are
    not perpendicular - the one from its parent when that, ``above``, is in the file too. When the scale is too small for
    the three decimals to tell, an object that follows another counts as sheared, as nothing would say it later; one alone
    has no shear."""
    world, parent = _world(text), _world(above) if above else np.eye(4)
    if world is None or parent is None:
        return True
    tied = re.search(r"^  (parent: <|constraints: \[[1-9])", text, re.M) is not None
    if not np.linalg.norm(parent[:3, :3], axis=0).all() or abs(np.linalg.det(parent[:3, :3])) < 1e-12:
        return True
    back = np.linalg.inv(parent[:3, :3])
    axes, blur = (back @ world[:3, :3]).T, 0.0005 * np.linalg.norm(back, 2)
    sizes = np.linalg.norm(axes, axis=1)
    for i, j in ((0, 1), (0, 2), (1, 2)):
        unsure = blur * (1 / sizes[i] + 1 / sizes[j] + (2 if above else 0)) if sizes[i] and sizes[j] else 1.0
        if unsure > 0.05:
            if tied:
                return True
        elif abs(axes[i] @ axes[j]) / (sizes[i] * sizes[j]) > 0.01 + unsure:
            return True
    return False


# -- the session -----------------------------------------------------------------------------------

@dataclass
class _Build:
    """A build of the session that can be undone: its mark, the mark before it, the turn and its objects then."""

    mark: str
    before: str | None
    turn: int
    objects: list[str]


class LiveSession:
    """The Blender a conversation builds in.

    ``client`` answers ``call(name, arguments) -> dict`` and ``alive()``, as :class:`.mcp_client.McpClient`;
    ``pid`` is the Blender it must speak to (without it nothing is done); ``folders`` the ones of the project, where
    the ledger of the proposals is; ``matrix`` the Extended Matrix, None without an em.json (whoever accepts a
    proposal gives the new one). ``propose(dict) -> dict`` takes a proposal and returns its ``id``: unless one is
    given, :func:`.recon.propose` writes it into the ledger, with ``request``, ``provider`` and ``model``, which the
    owner of the session sets at each request of the user. ``turn_objects`` are the objects built since :meth:`new_turn`.
    """

    def __init__(self, client, pid: int | None = None, folders=None, matrix: Matrix | None = None,
                 propose: Callable[[dict], dict] | None = None):
        self.client, self.pid, self.folders, self.matrix = client, pid, folders, matrix
        self.propose = propose or self._record
        self.request = self.provider = self.model = ""
        self.dressed: Callable[[], None] = lambda: None  # told when something of the environment was given a material
        self.turn_objects: list[str] = []
        self._turn = 0
        self._token, self._count = uuid.uuid4().hex[:8], 0
        self._builds: list[_Build] = []
        self._doubted: set[tuple] = set()  # the proposals refused once, by turn
        self._solids: dict[str, tuple[dict, str | None, float]] = {}  # how the solids built here were asked, their epoch and the metres along which they hang, while they are as they were made
        self._unread: list[str] = []  # the units whose preserved faces the last proposal could not measure
        self._heads: dict[tuple, recon_head.Head] = {}  # the surface of the survey, by its file
        self._deleted: set[str] = set()  # by the builds of this session
        self._late: _Build | None = None  # sent, and not known to have ended
        self._lock = threading.Lock()
        self._until = 0.0
        self._assistant = False  # it is the assistant that holds the session
        self._check: Callable[[], None] | None = None  # raises when the user gives up what is being done
        self._brief = False
        self.exported: list[str] | None = None  # the objects the last export wrote, by the names they have now in Blender
        self._tools = {"scene": self._scene, "measure": self._measure, "look": self._look, "build": self._build,
                       "undo": self._undo, "recon_propose": self._propose}

    def new_turn(self) -> None:
        """A new request of the user: what is built from now on is what it proposes."""
        self.turn_objects = []
        self._turn += 1

    def run(self, tool: str, arguments: dict) -> dict:
        """The answer of one of the tools, ``{"error": ...}`` when it is refused or fails; never raises."""
        with self._lock:
            self._until = time.monotonic() + SECONDS
            self._assistant = True
            try:
                if tool not in self._tools:
                    raise Refused(t("Lo strumento «{0}» non c'è", "There is no tool '{0}'").format(tool))
                if not isinstance(arguments, dict):
                    fields(arguments, {}, tool)
                answer = self._tools[tool](arguments)
            except Refused as exc:
                answer = {"error": str(exc)}
            except Exception as exc:  # the conversation goes on
                log.exception("the assistant tool %s failed", tool)
                answer = {"error": t("{0}: errore imprevisto ({1})", "{0}: unexpected error ({1})").format(tool, type(exc).__name__)}
            finally:
                self._assistant = False
            return _bounded(_clean(answer))

    def _ask(self, tool: str, arguments: dict) -> dict:
        """The answer of the server; raises :class:`Refused` with its error."""
        if self.client is None or not self.client.alive():
            raise _dead()
        if not isinstance(self.pid, int):  # the server would take whichever Blender is open
            raise Refused(t("Non si sa quale Blender usare: aprilo dal pannello del plugin",
                            "Which Blender to use is not known: open it from the pane of the plugin"))
        if self._check is not None:
            self._check()
        left = self._until - time.monotonic()
        if left < 0:
            raise _slow() if self._brief else Refused(t("Blender è troppo lento: operazione interrotta",
                                                        "Blender is too slow: the operation was given up"))
        more = {**({"check": self._check} if self._check is not None else {}), **({"timeout": left} if self._brief else {})}
        answer = self.client.call(tool, {**arguments, "instance": self.pid}, **more)
        if not isinstance(answer, dict):
            raise Refused(t("Risposta non riconosciuta di Blender", "An unknown answer of Blender"))
        if "error" in answer:
            error = str(answer["error"])
            if self._brief and time.monotonic() >= self._until and self.client.alive():
                raise _slow()
            raise _dead() if not self.client.alive() or _DEAD.search(error) else Refused(error)
        return answer

    def _listing(self, request=None) -> dict:
        return read_scene(self._ask, [*_texts(request)])

    @staticmethod
    def _built(scene: dict) -> dict[str, dict]:
        """The custom properties of the objects of PPG Ricostruzioni: the only place where an original is looked for."""
        return {n: o["props"] for n, o in scene["objects"].items()
                if not o["context"] and any(_inside(c, scene["collections"]) for c in o["collections"])}

    def _others(self, proposal: str) -> dict[str, list[str]]:
        """The objects of the proposals that stand, but for ``proposal``."""
        return {p.id: p.objects for p in Ledger(self.folders).all() if live(p) and p.id != proposal} if self.folders is not None else {}

    def _now_called(self, objects: list[str], proposal: str, scene: dict) -> dict[str, str]:
        """What each of the ``objects`` of a reconstruction is called now; those not found are left out. Raises when it cannot be told."""
        called, unsure = originals(objects, proposal, self._built(scene), self._others(proposal))
        refuse_unsure(unsure)
        return called

    # -- of the user, not offered to the model ---------------------------------------------------

    @contextlib.contextmanager
    def _held(self, check: Callable[[], None] | None = None, seconds: float = SECONDS, patient: bool = False):
        """The session for one thing asked from the pane, for ``seconds`` at most. While the assistant is building it is
        refused at once, unless ``patient``. ``check()``, called also while waiting, raises when the user gives up."""
        until = time.monotonic() + seconds
        while not self._lock.acquire(timeout=0.1):
            if check is not None:
                check()
            if self._assistant and not patient:
                raise Refused(t("L'assistente sta lavorando in Blender: riprova quando ha finito",
                                "The assistant is working in Blender: try again when it has finished"))
            if time.monotonic() > until:
                raise _slow()
        try:
            self._until, self._check, self._brief = until, check, seconds < SECONDS
            yield
        finally:
            self._check, self._brief = None, False
            self._lock.release()

    def answers(self) -> str:
        """Why the Blender of the session does not answer, "" when it does."""
        with self._held(patient=True):
            try:
                self._ask("scene", {"limit": 1})
            except Refused as exc:
                return str(exc)
        return ""

    def state(self) -> dict:
        """What the pane shows of the scene: the objects that are in PPG Ricostruzioni (``there``) and which of them are not
        seen in the view (``unseen``), those that illustrate the environment (``context``), and whether these are ``hidden``;
        ``marks``, what the live link wrote on the originals, by object; ``shaped``, how the solids were made (see :func:`shapes`); ``choices``, what the user may still
        choose of each solid with a button of its card ("lean", "regular": see :meth:`rebuild`); ``built``, the triangles and the size of those (:func:`as_built`); ``copies``, the nodes of the proxies of the program that are there. The
        materials of objects of the environment that are gone are dropped. It waits for the assistant to finish."""
        with self._held(patient=True):
            scene = self._listing()
            context = [n for n, o in scene["objects"].items() if o["context"]]
            if context and self.folders is not None:  # with none, the file of Blender may be one that is still to be opened
                recon_aspect.keep_context(self.folders, {*context, *self._deleted})  # what the assistant deletes it may be making again
            text = inspected(self._ask, [f"collection:{CONTEXT}"])[0][1] if CONTEXT in scene["collections"] else ""
            built = self._built(scene)
            there = [*built]
            marks = {n: {k: props[k] for k in MARKS if k in props} for n, props in built.items() if MARKS[0] in props}
            shaped = {n: {k: props[k] for k in (REGULAR, AXIS, STANDS) if k in props} for n, props in built.items() if {REGULAR, AXIS, STANDS} & {*props}}
            copies = {str(o["props"][LINK + "node_id"]) for o in scene["objects"].values()
                      if o["props"].get(LINK + "kind") == "proxy" and o["props"].get(LINK + "node_id")}
            choices = {n: [*found] for n in built if (found := _choices(scene["objects"][n]))}
            return {"marks": marks, "shaped": shaped, "choices": choices, "built": as_built({n: scene["objects"][n] for n in built}), "copies": sorted(copies), "there": there, "unseen": [n for n in there if scene["objects"][n]["hidden"]],
                    "context": context, "hidden": re.search(r"^ *hide_viewport: True$", text, re.M) is not None}

    def measures(self, names: list[str]) -> dict:
        """The measures of a proposal made of the ``names``: see :meth:`_measures`. It waits for the assistant to finish."""
        with self._held(patient=True):
            return self._measures(names)

    def shaped(self, objects: list[str], proposal: str = "") -> dict:
        """How the ``objects`` of a reconstruction were made, by the marks they bear now (:func:`shapes`): nothing for those that have
        them no more; and ``built``, by their names in the proposal, how those a button could make again are now (:func:`as_built`).
        ``proposal``: the accepted one they are of, to find those renamed in Blender. It waits for the assistant to finish."""
        with self._held(patient=True):
            scene = self._listing()
            called = self._now_called(objects, proposal, scene)
            there = {n: called.get(n, n) for n in objects if called.get(n, n) in scene["objects"]}
            built = as_built({n: scene["objects"][now] for n, now in there.items()})
            return {**shapes({n: scene["objects"][now]["props"] for n, now in there.items()}), "built": built}

    def _delete(self, names: list[str], label: str) -> None:
        """One step of undo, or nothing. Whatever was built before it is no longer undone by the model."""
        if names:
            self._ask("batch", {"steps": [{"op": "object", "args": {"action": "delete", "objects": names}}], "atomic": True, "label": label})
            self.turn_objects = [n for n in self.turn_objects if n not in names]

    def remove(self, objects: list[str], check: Callable[[], None] | None = None) -> tuple[list[str], list[str]]:
        """The objects of a proposal nobody wants out of Blender. Returns them, and those left there because they were moved
        out of PPG Ricostruzioni, or are used elsewhere too; those that are no longer there are in neither."""
        with self._held(check):
            found = self._listing()["objects"]
            here = [n for n in dict.fromkeys(objects) if n in found]
            others = self._others("")
            here = [n for n in here if not of_another(n, found[n]["props"], "", others)]  # renamed, it has the name of one of these
            mine = [n for n in here if found[n]["writable"] and not found[n]["context"]]
            self._delete(mine, "PPG discard")
            return mine, [n for n in here if n not in mine]

    def empty_context(self, check: Callable[[], None] | None = None) -> tuple[int, int]:
        """The environment out of Blender: how many objects, and how many are left as they are in other collections too."""
        with self._held(check):
            found = {n: o for n, o in self._listing()["objects"].items() if o["context"]}
            mine = [n for n, o in found.items() if o["writable"]]
            self._delete(mine, "PPG context")
            if self.folders is not None:
                recon_aspect.keep_context(self.folders, {*found} - {*mine})
            return len(mine), len(found) - len(mine)

    def show_context(self, shown: bool) -> None:
        """The collection of the environment seen, or hidden in the views and in the renders."""
        with self._held(seconds=BRIEF):
            self._ask("batch", {"steps": [{"op": "object", "args": {
                "action": "collection", "collection": CONTEXT, "options": {"mode": "flags", "hide_viewport": not shown, "hide_render": not shown}}}],
                "atomic": True, "label": "PPG context"})

    def select(self, objects: list[str], proposal: str = "") -> None:
        """The ``objects`` selected in Blender, and framed in its largest 3D view; those of an accepted ``proposal`` also when they
        were renamed, and then those that are left."""
        with self._held(seconds=BRIEF):
            called = self._now_called(objects, proposal, self._listing())
            gone = [n for n in objects if n not in called]
            if gone and not (proposal and called):
                raise Refused(_gone().format(", ".join(gone)))
            objects = [*called.values()]
            try:
                self._ask("object", {"action": "select", "objects": [*objects]})
            except Refused as exc:
                raise _hidden(exc) from None
            # the server has no tool that moves the view of the user; nothing of the scene or of the user is in the script
            self._ask("exec", {"code": "bpy.ops.view3d.view_selected()", "read_only": True, "timeout_s": 5})

    def rebuild(self, objects: list[str], what: str, check: Callable[[], None] | None = None, built: dict | None = None) -> dict:
        """The solids among the ``objects`` of a proposal made again as the user chose with a button of its card: ``what`` is "lean", to
        follow the remains they were raised upright on, or "regular", for the plan that was left as it is. Each keeps its name, its
        collection and its material, and takes the shape that the call that made it gives with that, as a retouch would: one step of undo
        in Blender. Returns those made again (``rebuilt``), the ``measures`` of all the objects, how their solids were made (``regular``,
        ``axis``) and how those that can still be made again are now (``built``). ``built``: how they were when last made, by
        :func:`as_built`; one that is no longer so was changed since - retouched by hand, or removed and made again under its name -, which this would take away: refused. Not offered to the model."""
        with self._held(check):
            _, revision = self._mark()
            scene = self._listing()
            found = scene["objects"]
            again, steps = [], []
            for name in dict.fromkeys(objects):
                o = found.get(name)
                call = _choices(o).get(what) if o else None
                if not call:
                    continue
                if retouched([name], built or {}, as_built({name: o})):
                    raise Refused(retouched_text([name]))
                arguments = {**call["arguments"], "name": name, what: True}
                others = {**scene, "objects": {n: v for n, v in found.items() if n != name}}  # its name is taken again
                # the call may say regular=true by the model, within what it may do: only what the marks say the user chose is theirs
                theirs = {k for k, prop, right in (("lean", AXIS, an_axis), ("regular", REGULAR, a_regularity))
                          if arguments.get(k) is True and (_mark_of(o["props"].get(prop), right) or {}).get("by") == USER}
                plan = judge("solid", arguments, others, o["collections"][0], *self._readers(others, {}, {what} | theirs))
                steps += _in_place(plan.steps, name, o["props"])
                again.append(name)
            if not again:
                raise Refused(t("Nessun solido di questa proposta si può rifare così: è già com'è stato scelto, o è stato cambiato in Blender",
                                "No solid of this proposal can be made again so: it is already as chosen, or it was changed in Blender"))
            call = {"steps": steps, "atomic": True, "label": "PPG choice"}
            if revision is not None:
                call["expected_revision"] = revision
            self._ask("batch", call)
            there = [n for n in dict.fromkeys(objects) if n in found]
            after = self._listing()["objects"]
            return {"rebuilt": again, "measures": self._measures(there), **shapes({n: after[n]["props"] for n in there if n in after}),
                    "built": as_built({n: after[n] for n in there if n in after})}

    def export(self, objects: list[str], path: Path, check: Callable[[], None] | None = None, proposal: str = "") -> list[float]:
        """The ``objects`` of a reconstruction, and nothing else, into the glTF file ``path``. Returns the shift of the
        scene. It changes nothing in Blender, and is not offered to the model. ``proposal``: the accepted one they are of, to find
        those renamed in Blender. Raises :class:`Refused` when one of them
        is not there, is not of PPG Ricostruzioni, is of the context, is hidden or has no faces, when something else came
        along, and when a shape in the file is not the one in Blender."""
        with self._held(check):
            self.exported = None
            scene = self._listing()
            called = self._now_called(objects, proposal, scene)
            objects = [called.get(n, n) for n in objects]
            found = {n: scene["objects"].get(n) for n in objects}
            for wrong, text in (
                    ([n for n, o in found.items() if o is None], _gone()),
                    ([n for n, o in found.items() if o and o["context"]],
                     t("Illustrano l'ambiente («" + CONTEXT + "»), non sono un'unità: {0}",
                       "They illustrate the environment ('" + CONTEXT + "'), they are no unit: {0}")),
                    ([n for n, o in found.items() if o and not any(_inside(c, scene["collections"]) for c in o["collections"])],
                     t("Non sono più in «" + RECON + "»: {0}", "They are no longer in '" + RECON + "': {0}"))):
                if wrong:
                    raise Refused(text.format(", ".join(wrong)))
            shift = _shift(self._ask("inspect", {"target": "scene", "depth": 0}).get("text"))
            if shift is None:
                raise Refused(t("La scena di Blender non è collegata al progetto EM: aggiornala dal pannello PPG, poi riprova",
                                "The Blender scene is not linked to the EM project: update it from the PPG panel, then try again"))
            try:
                self._ask("file", {"action": "export", "path": str(path), "objects": [*objects],
                                   "options": {"export_yup": True, "export_apply": True, "export_materials": "NONE"}})
            except Refused as exc:
                raise _hidden(exc) from None
            names = _solids(path)
            if names is None:
                raise Refused(t("Blender non ha scritto il file della ricostruzione", "Blender did not write the file of the reconstruction"))
            empty = [n for n, o in found.items() if o["type"] == "MESH" and n not in names]
            if empty or not names:
                raise Refused(t("Senza geometria: {0}", "Without geometry: {0}").format(", ".join(empty or objects)))
            more = sorted({n for n in names if n not in found or names.count(n) > 1})
            if more:  # an empty that instances a collection
                raise Refused(t("Con gli oggetti della ricostruzione Blender ha esportato anche {0}: togli le istanze di collezione, o rendile reali "
                                "(Oggetto > Applica > Rendi reali le istanze)", "With the objects of the reconstruction Blender exported {0} too: "
                                "remove the collection instances, or make them real (Object > Apply > Make Instances Real)").format(", ".join(more)))
            # the file says where each is from the nearest of those above it that is in the file
            above = {n: self._above(n, scene["objects"], found) for n in found}
            for name in names:
                if above[name] and above[name] not in names:
                    names.append(above[name])
            seen = dict(zip(names, inspected(self._ask, [f"object:{n}" for n in names])))
            for name, (here, text) in seen.items():
                if not here or _sheared(text, seen.get(above[name], (True, None))[1]):
                    raise Refused(t("«{0}» nel file non avrebbe la forma che ha in Blender: applica la scala a lui e agli oggetti da cui dipende "
                                    "(Ctrl+A > Scala), poi riprova", "'{0}' would not have in the file the shape it has in Blender: apply the scale "
                                    "to it and to its parents (Ctrl+A > Scale), then try again").format(name))
            self.exported = objects
            return shift

    @staticmethod
    def _above(name: str, objects: dict, exported: dict) -> str | None:
        """The nearest of the objects above ``name`` that is ``exported``."""
        seen = {name}
        while (name := objects.get(name, {}).get("parent")) is not None and name not in seen:
            if name in exported:
                return name
            seen.add(name)
        return None

    # -- reading -------------------------------------------------------------------------------

    def _scene(self, arguments: dict) -> dict:
        fields(arguments, {"names": MEASURE["objects"], "epoch": lambda v: isinstance(v, str),
                           "offset": MEASURE["offset"]}, "scene")
        names, offset = arguments.get("names"), arguments.get("offset", 0)
        epoch = self._epoch(arguments["epoch"]) if arguments.get("epoch") else None
        scene = self._listing()
        objects = {n: o for n, o in scene["objects"].items() if o["ppg"]}
        proxies = {o["props"].get(LINK + "node_id"): n for n, o in reversed(objects.items())}
        chosen = self._ask("scene", {"fields": ["props"], "selected": True, "limit": 200}).get("data")
        chosen = {o.get("name") for o in chosen["objects"]} if isinstance(chosen, dict) and isinstance(chosen.get("objects"), list) else set()

        def wanted(*labels) -> bool:
            return names is None or any(matches(p, label) for p in names for label in labels if label)

        units = [u for u in (self.matrix.units if self.matrix else []) if (epoch is None or u.epoch is epoch) and
                 wanted(u.name, proxies.get(u.id))]
        if epoch is not None:
            of_epoch = {proxies.get(u.id) for u in units}
            objects = {n: o for n, o in objects.items() if n in of_epoch or {*o["collections"]} & {*self._folders_of(epoch)}}
        rows = [("units", self._unit(u, proxies)) for u in units]
        rows += [("objects", self._object(n, o)) for n, o in objects.items() if wanted(n)]
        answer: dict = {"units": [], "units_total": len(units), "objects": [], "objects_total": len(rows) - len(units)}
        if offset == 0:
            mine = [u.name for u in (self.matrix.units if self.matrix else []) if proxies.get(u.id) in chosen]
            answer["selected_units"] = mine[:40]
            answer["epochs"] = [{"name": e.name, "start": e.start, "end": e.end} for e in (self.matrix.epochs if self.matrix else [])][:30]
            if self.matrix is None:
                answer["note"] = "no Extended Matrix (em.json): units, epochs and relations are unknown"
        room, at = ANSWER - _size(answer) - 60, offset
        for kind, row in rows[offset:]:
            row = _bounded(_clean(row), 900)
            room -= _size(row) + 2
            if room < 0 and at > offset:
                answer["next_offset"] = at
                break
            answer[kind].append(row)
            at += 1
        return answer

    def _unit(self, unit: Unit, proxies: dict) -> dict:
        names = {u.id: u.name for u in self.matrix.units}
        relations: dict[str, list] = {}
        for e in self.matrix.edges:
            if e.source == unit.id and e.target in names:
                relations.setdefault(e.edge_type, []).append(names[e.target])
            elif e.target == unit.id and e.source in names:
                relations.setdefault(f"{e.edge_type} (inverse)", []).append(names[e.source])
        out = {"name": unit.name, "type": unit.tipo, "area": unit.area, "epoch": unit.epoch.name if unit.epoch else None,
               "relations": relations, "description": unit.description[:200], "object": proxies.get(unit.id)}
        return {k: v for k, v in out.items() if v or k in ("epoch", "relations")}

    @staticmethod
    def _object(name: str, o: dict) -> dict:
        props = {k: v for k, v in o["props"].items() if not _ours(k) and isinstance(v, (bool, int, float, str))}
        out = {"name": name, "type": o["type"], "collection": ", ".join(o["collections"]), "writable": o["writable"],
               "parent": o["parent"], "materials": o["materials"], "properties": props}
        return {k: v for k, v in out.items() if v or k == "writable"}

    def _read(self, tool: str, arguments: dict) -> dict:
        answer = self._ask(tool, arguments)
        return {k: answer[k] for k in ("data", "text") if answer.get(k)} or answer

    def _proxy(self, name: str, objects: dict) -> tuple[np.ndarray, np.ndarray]:
        """The mesh of the proxy of a unit, from the file the program wrote it into: the server has no way to give it whole.
        Refused when the object in Blender is no longer where, or what, the file says."""
        o = objects.get(name)
        if o is None or o["props"].get(LINK + "kind") != "proxy":
            known = [n for n, x in objects.items() if x["props"].get(LINK + "kind") == "proxy"]
            raise Refused(t("«{0}» non è il proxy di un'unità: la pianta si legge dei proxy ({1})",
                            "'{0}' is not the proxy of a unit: the plan is read of the proxies ({1})").format(name[:80], ", ".join(known[:30]) or "-"))
        changed = Refused(t("La forma di «{0}» in Blender non è quella del suo file, e la pianta non si legge: misuralo con measure section",
                            "The shape of '{0}' in Blender is not the one of its file, and its plan cannot be read: use measure section").format(name))
        if self.folders is None or o["props"].get(LINK + "detached"):
            raise changed
        path = (self.folders.base / str(o["props"].get(LINK + "file"))).resolve()
        if path.suffix != ".glb" or not path.is_relative_to(self.folders.base.resolve()) or not path.is_file():
            raise changed
        try:
            vertices, faces = world_of(path, None)
        except Exception as exc:  # whatever a broken file makes the reader say
            raise changed from exc
        used = vertices[np.unique(faces)]
        if np.abs(np.array(self._boxes([name])[name]) - (used.min(0), used.max(0))).max() > 0.02:
            raise changed
        return vertices, faces

    def _head(self, name: str, box: tuple, objects: dict, plant: float = recon_head.PLANT) -> tuple[recon_head.Head, str]:
        """The highest surface about the unit whose proxy is ``name`` within ``box``, cleaned of what is thinner than ``plant``, and where it was read: "survey", from the model of the
        chunk as it is, or "proxy" where there is none, with the foot of the proxy for a ground."""
        vertices, faces = self._proxy(name, objects)
        survey: dict[Path, list[str]] = {}
        for n, o in objects.items():
            if o["props"].get(LINK + "kind") == "survey" and not o["props"].get(LINK + "detached") and self.folders is not None:
                path = (self.folders.base / str(o["props"].get(LINK + "file"))).resolve()
                if path.suffix == ".glb" and path.is_relative_to(self.folders.base.resolve()) and path.is_file():
                    survey.setdefault(path, []).append(n)
        used = vertices[np.unique(faces)]
        for path, names in survey.items():
            boxes = self._boxes(names).values()
            ends = [np.min([low for low, _ in boxes], axis=0), np.max([high for _, high in boxes], axis=0)]
            if (used.min(0)[:2] < ends[1][:2]).all() and (used.max(0)[:2] > ends[0][:2]).all() and (head := self._surveyed(path, ends, box, plant)) is not None:
                return head, "survey"
        head = recon_head.raster(vertices, faces, box)
        head.z = np.where(np.isfinite(head.z), head.z, used[:, 2].min())
        return head.cleaned(plant), "proxy"

    def _surveyed(self, path: Path, ends: list, box: tuple, plant: float) -> recon_head.Head | None:
        """The survey in ``path`` within ``box``; None when it has nothing there, or was moved in Blender, where it fills ``ends``. A small one is read once."""
        stamp = path, path.stat().st_mtime_ns
        small = float(np.prod(np.asarray(ends[1])[:2] - np.asarray(ends[0])[:2])) < recon_head.CELLS * recon_head.CELL**2
        key = (*stamp, None if small else tuple(np.round(box, 2)))
        if key not in self._heads:
            try:
                vertices, faces = world_of(path, None)
            except Exception as exc:  # whatever a broken file makes the reader say
                log.warning("the survey %s cannot be read: %s", path.name, exc)
                return None
            there = [vertices.min(0), vertices.max(0)]
            if np.abs(np.array(there) - ends).max() > 0.02:
                log.warning("the survey %s was moved in Blender: the head of the remains is read from the proxy", path.name)
                return None
            self._heads = {k: h for k, h in self._heads.items() if k[:2] == stamp}
            self._heads[key] = recon_head.raster(vertices, faces, box if not small else (*there[0][:2], *there[1][:2]))
        head = self._heads[key]
        if small:
            i0, j0 = (max(0, int((b - a) / head.cell)) for a, b in zip((head.x0, head.y0), box[:2]))
            i1, j1 = (int(math.ceil((b - a) / head.cell)) for a, b in zip((head.x0, head.y0), box[2:]))
            z, low = (q[j0:max(j1, 0), i0:max(i1, 0)] for q in (head.z, head.low))
            head = recon_head.Head(z, head.x0 + i0 * head.cell, head.y0 + j0 * head.cell, head.cell, low)
        return head.cleaned(plant) if min(head.z.shape) > 1 and np.isfinite(head.z).any() else None

    def _hides(self, names: list[str], units: list[dict], known: dict) -> dict[str, dict]:
        """How much of the preserved faces of each of the ``units`` the objects ``names`` hide, by its name: see :func:`.recon_head.hidden`.
        Nothing for a unit whose proxy or whose faces are not known: those are in ``_unread``."""
        names, called, out = [n for n in names if known[n]["type"] == "MESH"], {u["id"]: u["name"] for u in units}, {}
        self._unread = []
        for proxy, o in known.items() if names and not recon_shapes.older() else ():
            unit = str(o["props"].get(LINK + "node_id"))
            if o["props"].get(LINK + "kind") != "proxy" or unit not in called:
                continue
            try:
                found = self._preserved(proxy, known)
            except (Refused, ValueError) as exc:  # changed in Blender: its faces are not known
                log.debug("%s: its preserved faces are not read: %s", proxy, exc)
                self._unread.append(called[unit])
                continue
            if found is None:
                continue
            area, found = found
            if area < 0.5:
                self._unread.append(called[unit])
                continue
            found = recon_head.hidden(found, lambda o, w, reach: self._struck(names, o, w, reach))
            out[called[unit]] = {"hidden": found["share"], "outside": found["outside"], "inside": found["inside"], "faces_m2": round(area, 1)}
        return out

    def _preserved(self, proxy: str, known: dict) -> tuple[float, tuple] | None:
        """The preserved faces of the unit whose proxy is ``proxy``: their square metres, and the places on them a hypothesis is looked at from,
        as :func:`.recon_head.hidden` wants them. None when the proxy covers nothing."""
        plan = recon_shapes.footprint(*self._proxy(proxy, known))
        if plan is None:
            return None
        thin = recon_head.plant(plan)
        x0, y0, x1, y1 = (plan := plan.buffer(0.3)).bounds
        points, ways, areas, away, ends = recon_head.faces(self._head(proxy, (x0 - 1, y0 - 1, x1 + 1, y1 + 1), known, thin)[0], plan)
        if not (area := float(areas.sum())):
            return 0.0, ()
        some = np.random.default_rng(0).choice(len(areas), min(RAYS, len(areas)), p=areas / area, replace=True)
        return area, (points[some], ways[some], np.ones(len(some)), away[some], ends[some])

    def _better(self, names: list[str], hides: dict[str, dict], units: list[dict], scene: dict) -> str:
        """What to say of a hypothesis that covers much of the preserved faces of a unit, when the same solid can be made to cover half as much or
        less, or that hangs above the remains it is to stand on: from which height it is to start and how its faces are to go, with the call ready.
        Worked out here, nothing is built. "" otherwise."""
        unit, worst = max(hides.items(), key=lambda x: x[1]["hidden"], default=("", {"hidden": 0}))
        known = scene["objects"]
        proxy = next((n for n, o in known.items() for u in units if u["name"] == unit and o["props"].get(LINK + "kind") == "proxy" and str(o["props"].get(LINK + "node_id")) == u["id"]), None)
        if len(names) != 1 or names[0] not in self._solids or proxy is None:
            return ""
        asked, epoch, hung = self._solids[names[0]]
        if worst["hidden"] <= MUCH and not hung:
            return ""
        if any(asked.get(k) for k in ("arch", "batter", "lean", "top")) or asked.get("on", proxy) != proxy or not isinstance(asked.get("z"), list):
            return ""
        low, top = asked["z"]
        name = next(n for k in range(2, 100) if (n := f"{names[0]} {k}") not in known)
        try:
            flat = recon_shapes.footprint(*self._proxy(proxy, known))
            if not (covers := worst["hidden"] > MUCH) and (flat is None or hung <= FLOATS * flat.length):
                return ""
            measured = recon_shapes.plan(*self._proxy(proxy, known), None)
            at = measured["outline_z"]  # the plan is the one it has there: lower the faces may be elsewhere
            foot = low if covers else min(low, measured["z"][0])
            _, found = self._preserved(proxy, known)
        except (Refused, ValueError, TypeError, KeyError):
            return ""
        own = asked.get("faces", "upright")
        starts = sorted({foot, *((round((foot + at) / 2, 2), round(at, 2)) if foot < at < top - 0.1 else ())})
        tried = []
        for start in starts:
            for faces in dict.fromkeys((own, "trace")):
                if (start, faces, proxy) == (low, own, asked.get("on")):
                    continue  # the one that was made
                args = {**asked, "name": name, "on": proxy, "z": [start, top], **({"faces": faces} if faces != "upright" else {})}
                try:
                    plan = judge("solid", args, copy.deepcopy(scene), next(iter(known[names[0]]["collections"]), None), *self._readers(scene, {}))
                except Refused as exc:
                    log.debug("%s from %s, %s: %s", name, start, faces, exc)
                    continue
                place, shape = (next((s["args"] for s in plan.steps if s["args"].get(k) == v), None) for k, v in (("action", "create"), ("op", "set_geometry")))
                if place is None or shape is None:  # not a solid as it is made now: nothing to offer of it
                    continue
                verts = np.add(shape["verts"], place["location"])
                share = recon_head.hidden(found, lambda o, w, reach: recon_head.struck((verts, shape["faces"]), o, w, reach))["share"]
                if covers or plan.hangs < hung / 2:
                    tried.append((share, plan.amiss, start, faces != own, args, plan.hangs))
        least = min((x[0] for x in tried), default=1)
        if least > (worst["hidden"] / 2 if covers else MUCH):
            return ""
        share, _, start, _, args, hangs = min((x for x in tried if x[0] <= least + 0.02), key=lambda x: x[1:4])
        call = {"tool": "batch", **({"epoch": epoch} if epoch else {}),
                "arguments": {"steps": [{"op": "object", "args": {"action": "delete", "objects": names}}, {"op": "solid", "args": args}]}}
        said_ = (t("«{0}» copre il {1}% delle facce conservate di {2}, e ciò che esiste non va coperto", "'{0}' covers {1}% of the preserved faces of {2}, and what exists is not to be covered").format(
            names[0], round(100 * worst["hidden"]), unit) if covers else
                 t("«{0}» non poggia sui resti di {2}: per {1:g} m resta sospeso sopra di loro", "'{0}' does not stand on the remains of {2}: along {1:g} m it hangs above them").format(
            names[0], round(hung, 1), unit)) + t(
            ". Provato senza costruirlo: con la base a z = {0:g}, on = {1} e faces = {2} copre il {3}% delle facce conservate. Rifallo così e proponi quello: build {4}",
            ". Tried without building it: with its bottom at z = {0:g}, on = {1} and faces = {2} it covers {3}% of the preserved faces. Make it again so, and propose that one: build {4}").format(
            start, proxy, args.get("faces", "upright"), round(100 * share), json.dumps(call, ensure_ascii=False))
        if hangs > 0.5:
            said_ += t(". Per {0} m, dove i resti sono più bassi, la sua base resta sopra il terreno: dillo all'utente", ". Along {0} m, where the remains are lower, its bottom stays above the ground: tell "
                       "the user").format(round(hangs, 1))
        return said_ + t(". Se l'utente lo vuole proprio com'è, ripeti la proposta com'è", ". When the user really wants it as it is, repeat the proposal as it is")

    def _struck(self, names: list[str], origins: np.ndarray, ways: np.ndarray, reach: float) -> np.ndarray:
        """Which rays meet the objects ``names`` in Blender."""
        out: list[bool] = []
        for k in range(0, len(origins), 24):  # a long answer is cut
            rays = [{"origin": o, "direction": w, "max_distance": reach} for o, w in zip(np.round(origins[k:k + 24], 4).tolist(), np.round(ways[k:k + 24], 5).tolist())]
            data = self._ask("measure", {"action": "raycast", "objects": names, "rays": rays}).get("data")
            found = data.get("results") if isinstance(data, dict) else None
            if not isinstance(found, list) or len(found) != len(rays):
                raise Refused(t("Le misure degli oggetti non si leggono", "The measures of the objects cannot be read"))
            out += [bool(r.get("hit")) for r in found]
        return np.array(out, bool)

    def _plans(self, arguments: dict) -> dict:
        arguments = fields({k: v for k, v in arguments.items() if k != "action"}, {"objects": MEASURE["objects"], "z": NUM}, "measure plan")
        with_shapes()
        objects = self._listing(arguments)["objects"]
        patterns = arguments.get("objects")
        if patterns is None:
            raise Refused(t("measure plan: manca «objects»", "measure plan: 'objects' is missing"))
        names = dict.fromkeys(n for p in patterns for n in ([p] if p in objects else [x for x in objects if matches(p, x)] or [p]))
        rows = []
        for name in [*names][:10]:
            v, f = self._proxy(name, objects)
            low, high = v[np.unique(f), 2].min(), v[np.unique(f), 2].max()
            z = arguments.get("z")
            if z is not None and not low - 0.01 <= z <= high + 0.01:
                raise Refused(t("«{0}» sta tra z {1:.3g} e {2:.3g}: a {3:g} non ha una pianta", "'{0}' is between z {1:.3g} and {2:.3g}: it has no plan at {3:g}")
                              .format(name, low, high, z))
            found = recon_shapes.plan(v, f, z)
            if found is None:
                raise Refused(t("«{0}» visto dall'alto non copre nulla", "'{0}' covers nothing seen from above").format(name))
            leans = [found.get("batter", {}).get(f"{side}_deg", 0.0) for side in ("outer", "inner")]
            if not isinstance(leans[0], str) and found.get("batter", {}).get("inner_deg") in (recon_shapes.untold("cells"), recon_shapes.untold("uneven")):
                leans[1] = 0.0  # upright, for all that is known
            if not any(isinstance(k, str) for k in leans) and max(map(abs, leans)) >= 1:
                found = {"raise_with": {"outline": name, "batter": leans}, **found}  # ready to use: a model that works the radii out gets them wrong
            if lean := found.get("axis"):
                least, most = lean["lean_deg"] if isinstance(lean["lean_deg"], list) else (None, lean["lean_deg"])
                batter = t("dal rilievo non si distingue la pendenza dalla scarpa", "the survey does not tell the lean from the batter") if least else \
                    t("scarpa non misurabile", "batter not measurable") if isinstance(leans[0], str) else \
                    t("scarpa {0} gradi", "batter {0} degrees").format(round(leans[0])) if leans[0] >= 1 else t("senza scarpa", "no batter")
                lean["says"] = t("«{0}» pende {1}; {2}. Un solido si alza comunque diritto, e lo dici all'utente: {3}",
                                 "'{0}' leans {1}; {2}. A solid is raised upright all the same, and you tell the user: {3}").format(
                    name, leaning_by(most, lean["towards_deg"], least), batter,
                    t("il rilievo non dice di quanto pendono", "the survey does not say by how much they lean") if least else
                    t("se vuole che segua l'inclinazione, sulla scheda della proposta c'è il pulsante «Segui l'asse dei resti»; non sei tu a sceglierlo",
                      "when they want it to follow the lean, the card of the proposal has the button 'Follow the axis of the remains'; it is not for you to choose"))
            rows.append({"object": name, **found})
        return {"plans": rows, **({"left_out": [*names][10:]} if len(names) > 10 else {})}

    def _measure(self, arguments: dict) -> dict:
        arguments = tidy(arguments, MEASURE)
        if arguments.get("action") == "plan":
            return self._plans(arguments)
        return self._read("measure", fields(arguments, MEASURE, "measure"))

    def _look(self, arguments: dict) -> dict:
        arguments = tidy(arguments, LOOK)
        refusal = guard("look", arguments, {})
        if refusal:
            raise Refused(refusal)
        return self._read("look", {**arguments, "size": 256})  # the picture stays behind: a small one is enough

    # -- the matrix ----------------------------------------------------------------------------

    def _epoch(self, name) -> Epoch:
        epochs = self.matrix.epochs if self.matrix else []
        wanted = str(name or "").strip().casefold()
        found = next((e for e in epochs if wanted and wanted in (e.name.strip().casefold(), e.id.casefold())), None)
        if found is None:
            raise Refused(t("L'epoca «{0}» non c'è nella matrice. Epoche: {1}", "There is no epoch '{0}' in the matrix. Epochs: {1}")
                          .format(str(name or "")[:80], ", ".join(e.name for e in epochs) or "-"))
        return found

    @staticmethod
    def _folders_of(epoch: Epoch) -> list[str]:
        """The names the collection of an epoch may have: its own, or another when the user has one of that name."""
        name = re.sub(r"[^\S ]|\s{2,}", " ", epoch.name).replace(", ", " - ").strip() or epoch.id
        name = "".join(c for c in name if c.isprintable())
        while len(name.encode()) > NAME_BYTES - 19:
            name = name[:-1].rstrip()
        return [*([] if reserved(name) else [name]), f"{name} (ricostruzioni)", *(f"{name} (ricostruzioni {k})" for k in range(2, 6))]

    def _unit_named(self, name) -> dict:
        """The unit of the matrix called ``name``: its name, its id, or the number alone when one unit has it."""
        wanted = str(name).strip()
        exact = [u for u in self.matrix.units if wanted and wanted.casefold() in (u.name.casefold(), u.id.casefold())]
        if not exact:
            part = _parsed(wanted) or {"us": wanted}
            exact = [u for u in self.matrix.units if part["us"] and u.us.casefold() == part["us"].casefold() and
                     (not part.get("area") or part["area"] == u.area) and
                     ((part.get("tipo") or "US").upper() == "US" or part["tipo"].casefold() == u.tipo.casefold())]
        if len(exact) != 1:
            raise Refused(t("L'unità «{0}» non c'è nella matrice", "There is no unit '{0}' in the matrix").format(wanted[:80]) if not exact else
                          t("L'unità «{0}» non è una sola: {1}", "'{0}' is more than one unit: {1}").format(wanted[:80], ", ".join(u.name for u in exact[:8])))
        return {"id": exact[0].id, "name": exact[0].name}

    # -- building ------------------------------------------------------------------------------

    def _free(self, kinds: tuple[str, ...], names: list[str]) -> set[str]:
        """The names no block of these kinds has in the whole file: the listing only knows the scene that is open."""
        pairs = [(k, n) for n in names for k in kinds]
        taken = {n for (k, n), a in zip(pairs, inspected(self._ask, [f"{k}:{n}" for k, n in pairs])) if not absent(k, n, a)}
        return {*names} - taken

    def _mark(self) -> tuple[str | None, int | None]:
        """The mark of the last build, None without any, and the revision of the scene."""
        data = self._ask("batch", {"steps": [{"op": "inspect", "args": {"target": f"collection:{RECON}", "depth": 0}}], "atomic": False}).get("data")
        try:
            result, revision = data["results"][0], data.get("revision_before")
            answer = (result["ok"] is True, str(result["text"]))
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise Refused(t("Lo stato delle costruzioni non si legge in Blender", "The state of the builds cannot be read in Blender")) from exc
        if not answer[0] and not absent("collection", RECON, answer):
            raise Refused(answer[1])
        return marked(answer[1], STEP) if answer[0] else None, revision if isinstance(revision, int) else None

    def _where(self, scene: dict, epoch, context: bool) -> tuple[str, list[dict]]:
        """The collection of the new objects, and the steps that create the missing ones (added to ``scene``)."""
        collections, steps = scene["collections"], []

        def make(name: str, parent: str, illustrative: bool) -> None:
            if not self._free(("collection",), [name]):
                raise Refused(t("La collezione «{0}» c'è nel file ma non in questa scena: rimettila nella scena e riprova",
                                "The collection '{0}' is in the file but not in this scene: put it back and retry").format(name))
            steps.append({"op": "object", "args": {"action": "collection", "collection": name, "parent": parent, "options": {"mode": "create"}}})
            collections[name] = {"parent": parent, "writable": True, "context": illustrative, "ppg": True}

        if RECON not in collections:  # it also bears the mark of the build
            make(RECON, scene["root"], False)
        if context:
            if CONTEXT not in collections:
                make(CONTEXT, scene["root"], True)
            return CONTEXT, steps
        if epoch is None:
            return RECON, steps
        for name in self._folders_of(self._epoch(epoch)):
            there = collections.get(name)
            if there is None and self._free(("collection",), [name]):
                make(name, RECON, False)
                return name, steps
            if there and there["writable"] and there["parent"] == RECON:
                return name, steps
        raise Refused(t("Nessun nome libero per la collezione dell'epoca «{0}»", "No free name for the collection of the epoch '{0}'").format(epoch))

    @staticmethod
    def _meant(arguments: dict) -> dict:
        """The call with the slips that have one meaning put right: see :func:`.recon_guard.meant`; the epoch and the context
        may be among the arguments of the tool."""
        if not {"tool", "arguments"} <= {*arguments}:
            return arguments
        tool, inner = meant(arguments["tool"], arguments["arguments"])
        out = {**arguments, "tool": tool, "arguments": inner}
        for key in ("epoch", "context", "look") if isinstance(inner, dict) else ():
            if key in inner and inner[key] == out.setdefault(key, inner[key]):
                out["arguments"] = {k: v for k, v in out["arguments"].items() if k != key}
        return out

    def _readers(self, scene: dict, lower: dict[str, int], chosen: Collection[str] = ()) -> tuple:
        """What :func:`.recon_guard.judge` reads the units of ``scene`` with: the plan of one at a height, how it leans, and what a solid by its
        measures stands on; whether the user chose, with a button of a card, what is theirs ("lean", "regular"): the model never does. ``lower``
        gets the stretches each plan leaves out."""

        def outline(name: str, z: float | None):
            shape = self._proxy(name, scene["objects"])
            found, at, *remains = (recon_shapes.footprint(*shape), None) if z is None else recon_shapes.standing(*shape, z)
            if found is None:
                raise Refused(t("«{0}» visto dall'alto non copre nulla", "'{0}' covers nothing seen from above").format(name[:80]))
            if at is not None and (count := remains[0].lower(found, at)):
                lower[name] = count
            return found, at

        @functools.cache
        def remains(name: str):
            return recon_shapes.remains_of(*self._proxy(name, scene["objects"]))

        @functools.cache
        def axis(name: str):
            if (found := remains(name)).top is None:
                return None
            if found.axis is None:
                found.axis = recon_batter.measured(found, recon_shapes.circle).get("axis") or ()
            return found.axis or None

        @functools.cache
        def boxes() -> dict:
            proxies = [n for n, o in scene["objects"].items() if o["props"].get(LINK + "kind") == "proxy"]
            return self._boxes(proxies) if proxies else {}

        def below(flat, z: float) -> str | None:
            """The unit that leans a solid by its measures goes on from: it starts within its height, on the same place."""
            best = None
            for name, (low, high) in boxes().items():
                if low[2] - 0.05 <= z <= high[2] + 0.05 and flat.intersects(shapely.box(*low[:2], *high[:2])):
                    with contextlib.suppress(Refused):  # changed in Blender: how it leans is not known
                        if remains(name).top is not None and axis(name):
                            stands = remains(name).plan(z)[0].convex_hull
                            share = stands.intersection(flat).area / max(1e-9, min(stands.area, flat.area))
                            best = max(best or (0.5, ""), (share, name))
            return best[1] or None if best else None

        def mine(what: str, unit: str) -> bool:
            return what in chosen

        return outline, axis, mine, below, self._ground, lambda name, box, plant: self._head(name, box, scene["objects"], plant)

    def _build(self, arguments: dict) -> dict:
        arguments = self._meant(arguments)
        words = said(lambda v: isinstance(v, str), "un testo", "a text")
        fields(arguments, {"tool": words, "arguments": said(lambda v: isinstance(v, dict), "un oggetto JSON (il testo dato non è un JSON valido)",
                                                            "a JSON object (the text given is not valid JSON)"),
                           "epoch": words, "look": words, "context": said(lambda v: isinstance(v, bool), "true o false", "true or false")}, "build")
        if not {"tool", "arguments"} <= {*arguments}:
            raise Refused(t("build: servono «tool» e «arguments»", "build: 'tool' and 'arguments' are needed"))
        epoch, context = arguments.get("epoch") or None, arguments.get("context", False)
        if epoch and context:
            raise Refused(t("build: o un'epoca o il contesto ambientale, non tutti e due", "build: an epoch or the environment, not both"))
        look = self._look_named(arguments["look"], [], "build") if arguments.get("look") else None
        if look and not context:
            raise Refused(t("build: look è per l'ambiente (context=true); quello di un'ipotesi si dice in recon_propose",
                            "build: look is for the environment (context=true); that of a hypothesis is said in recon_propose"))
        if epoch:
            self._epoch(epoch)
        mark, revision = self._sync()  # the revision first: what changes through the server from now on stops the build
        scene = self._listing(arguments["arguments"])
        before = {*scene["objects"]}
        into, steps = self._where(scene, epoch, context)
        lower: dict[str, int] = {}
        plan = judge(arguments["tool"], arguments["arguments"], scene, into, *self._readers(scene, lower))
        plan.notes += [t("Da «{0}»: {1}. Dillo all'utente", "From '{0}': {1}. Tell the user").format(n, recon_shapes.lower(count)) for n, count in lower.items()]
        # the name goes to the mesh too, or to the curve
        taken = {*plan.names} - self._free(("object", "mesh", "curve"), plan.names)
        if taken:
            raise Refused(t("Il nome «{0}» è già in uso nel file: scegline un altro",
                            "The name '{0}' is already used in the file: choose another").format(sorted(taken)[0]))
        first = len(steps)
        steps += [{"op": s["op"], "args": s["args"], **({"id": f"step {s['step']}"} if "step" in s else {})} for s in plan.steps]
        self._count += 1
        build = _Build(f"{self._token}-{self._count}", mark, self._turn, list(self.turn_objects))
        steps.append({"op": "set", "args": {"target": f"collection:{RECON}", "values": {f'["{STEP}"]': build.mark}}})
        if len(steps) > 200:
            raise Refused(t("Troppi passi in una costruzione sola ({0} con quelli che aggiunge il plugin, al massimo 200; un solid ne vale 3 o 4): dividila",
                            "Too many steps in one build ({0} with those the plugin adds, at most 200; a solid is 3 or 4 of them): split it").format(len(steps)))
        call = {"steps": steps, "atomic": True, "label": "PPG assistant"}
        if revision is not None:
            call["expected_revision"] = revision
        self._late = build
        results: list = []
        try:
            data = self._ask("batch", call).get("data")
            results = data.get("results") if isinstance(data, dict) and isinstance(data.get("results"), list) else []
        except Refused:
            try:  # it may have ended after the time given to it
                done = self._mark()[0] == build.mark
            except Refused:
                done = False
            if not done:
                raise
        self._builds.append(build)
        self._late = None
        try:
            after = {n: o for n, o in self._listing()["objects"].items() if o["writable"]}
        except Refused:
            after = plan.objects
        created = [n for n in after if n not in before and n not in plan.renamed]
        self._deleted |= before - {*after} - {*plan.renamed.values()} - {n for n, o in scene["objects"].items() if not o["writable"]}
        back = {old: new for new, old in plan.renamed.items()}
        kept = [back.get(n, n) for n in self.turn_objects]
        self.turn_objects = [n for n in dict.fromkeys(kept + created) if n in after]
        self._remember(arguments, plan, epoch)
        answer: dict = {"done": True, "created": created}
        if look and created and self.folders is not None:
            recon_aspect.set_context(self.folders, dict.fromkeys(created, look), user=False)
            if theirs := sorted({*created} & {*recon_aspect.chosen(self.folders)}):
                answer["look"] = t("il materiale di questi l'ha scelto l'utente e resta quello: {0}",
                                   "the user chose the material of these, and it stays: {0}").format(", ".join(theirs))
            self.dressed()
        places = {c for n in created for c in after[n]["collections"]}
        if len(places) == 1:
            answer["collection"] = places.pop()
        answer["steps"] = [{"step": s["step"], "tool": s["op"], **{k: r[k] for k in ("text", "data") if r.get(k)}}
                           for s, r in zip(plan.steps, results[first:]) if "step" in s and isinstance(r, dict)]
        off = [m for s in answer["steps"] for m in re.findall(r"^(.+): \d+ vertices projected onto the surface, (\d+) with nothing below", str(s.get("text")), re.M)]
        if off:
            answer["warnings"] = [t("«{0}»: {1} punti non hanno il rilievo sotto e sono rimasti fuori posto: rifalla con un contorno tutto sul rilievo",
                                    "'{0}': {1} points have no survey below them and were left out of place: make it again with an outline all on the "
                                    "survey").format(*m) for m in off]
        if opened := self._opened(plan.steps, after):
            answer["warnings"] = [*answer.get("warnings", []), *opened]
        under = [n for s in plan.steps if s["op"] == "object" and s["args"].get("action") == "drape" and s["args"].get("offset", 0) < 0 for n in s["args"]["objects"]]
        if plan.notes:
            answer["notes"] = plan.notes
        if under:
            answer["notes"] = [*plan.notes, t("«{0}» sta sotto il rilievo, che la copre: di' all'utente che per vederla deve nascondere in Blender il rilievo e "
                                 "i proxy che le stanno sopra (l'occhio nell'elenco degli oggetti)",
                                 "'{0}' is under the survey, which covers it: tell the user that to see it they have to hide in Blender the survey and "
                                 "the proxies above it (the eye in the list of the objects)").format(", ".join(under))]
        return answer

    def _remember(self, arguments: dict, plan, epoch: str | None) -> None:
        """How each solid of a build was asked: under its new name for one that was renamed, no longer for an object a step has changed."""
        called = arguments["arguments"].get("steps") if arguments["tool"] == "batch" else [{"op": arguments["tool"], "args": arguments["arguments"]}]
        touched = {str(n) for s in called if s["op"] not in ("solid", "surface", "measure") and isinstance(s.get("args"), dict) and s["args"].get("action") != "rename"
                   for k in ("objects", "target", "name") for n in (s["args"].get(k) if isinstance(s["args"].get(k), list) else [s["args"].get(k)]) if n}
        self._solids |= {s["args"]["name"]: (s["args"], epoch, plan.hangs if sum(x["op"] == "solid" for x in called) == 1 else 0.0) for s in called if s["op"] == "solid"}
        self._solids |= {new: ({**self._solids[old][0], "name": new}, *self._solids[old][1:]) for new, old in plan.renamed.items() if old in self._solids}
        for name in [n for n in self._solids if n not in plan.objects or any(matches(x, n) or n in x for x in touched)]:
            del self._solids[name]

    def _opened(self, steps: list[dict], after: dict) -> list[str]:
        """What to tell of the meshes a boolean of ``steps`` left open: an edge of more than two faces, or a hole. Their volume would
        not be measured, and the model learns it only when it proposes them."""
        solvers: dict[str, str] = {}
        for s in steps:
            if s["op"] == "mesh_edit" and s["args"].get("op") == "boolean":
                solvers |= dict.fromkeys(s["args"]["objects"], s["args"].get("solver", "EXACT"))
        names = [n for n in solvers if n in after]
        if not names:
            return []
        try:
            text = str(self._ask("measure", {"action": "check", "profile": "print", "objects": names}).get("text", ""))
        except Refused:
            return []
        out = []
        for name in (m[1] for m in re.finditer(r"^(.+?): \d+v .*\| open$", text, re.M)):
            if name in solvers:
                other = "EXACT" if solvers[name] == "MANIFOLD" else "MANIFOLD"
                out.append(t("«{0}» dopo l'operazione booleana ({1}) non è chiuso, e il suo volume non si misura: annulla la costruzione (undo) e rifalla con "
                             "\"solver\": \"{2}\" (MANIFOLD vuole due solidi chiusi; uno aperto lo lascia com'è); se non basta, taglia un pezzo alla volta "
                             "(mesh_edit separate_loose, poi la booleana su ognuno), o di' all'utente che resta aperto",
                             "'{0}' is not closed after the boolean ({1}), and its volume is not measured: undo the build and do it again with "
                             "\"solver\": \"{2}\" (MANIFOLD wants two closed solids; it leaves an open one as it is); when that is not enough, cut one "
                             "piece at a time (mesh_edit separate_loose, then the boolean on each), or tell the user it stays open").format(name, solvers[name], other))
        return out

    # -- undoing -------------------------------------------------------------------------------

    def _sync(self) -> tuple[str | None, int | None]:
        """:meth:`_mark`, after which the builds the user has undone by hand are forgotten."""
        mark, revision = self._mark()
        if self._late is not None and mark == self._late.mark:  # it ended, after all
            self._builds.append(self._late)
        self._late = None
        while self._builds and self._builds[-1].mark != mark:
            self._builds.pop()
        return mark, revision

    def _undo(self, arguments: dict) -> dict:
        fields(arguments, {"steps": lambda v: isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 64}, "undo")
        self._sync()
        undone, why = 0, t("Non c'è nulla da annullare di questa sessione", "There is nothing of this session to undo")
        for _ in range(arguments.get("steps", 1)):
            if not self._builds:
                break
            build = self._builds[-1]
            said = re.match(r"Undid (\d+)", str(self._ask("undo", {"steps": 1}).get("text", "")))
            if self._mark()[0] != build.before:
                if said is None or int(said[1]):  # the last step was not of this session: done again
                    self._ask("undo", {"steps": 1, "redo": True})
                why = t("Dopo l'ultima costruzione c'è una modifica dell'utente o del collegamento dal vivo col programma, che non si annulla "
                        "da qui: togli con build quello che non serve, o usa Ctrl+Z in Blender",
                        "After the last build there is a change of the user or of the live link with the program, which is not undone "
                        "from here: remove what is not needed with build, or use Ctrl+Z in Blender")
                break
            self._builds.pop()
            undone += 1
            if build.turn == self._turn:
                self.turn_objects = build.objects
        if not undone:
            raise Refused(why)
        return {"undone": undone, "left": len(self._builds)}

    # -- proposals -----------------------------------------------------------------------------

    def _record(self, proposal: dict) -> dict:
        if self.folders is None:
            raise Refused(t("Il chunk non ha un progetto EM in cui tenere le proposte: collega l'em.json del sito",
                            "The chunk has no EM project to keep the proposals in: link the em.json of the site"))
        return propose(proposal, self.matrix, self.folders, request=self.request, provider=self.provider, model=self.model)

    def _propose(self, arguments: dict) -> dict:
        arguments = {k: [v] if k in ("completes", "rests_on", "objects") and isinstance(v, str) else v for k, v in arguments.items()}
        words = lambda v: isinstance(v, str) and bool(v.strip())  # noqa: E731
        refs = lambda v: isinstance(v, list) and len(v) <= 50 and all(map(words, v))  # noqa: E731
        fields(arguments, {"name": words, "type": lambda v: isinstance(v, str), "completes": refs, "rests_on": refs,
                           "epoch": lambda v: v is None or isinstance(v, str), "part": lambda v: v in ("missing", "whole"),
                           "later": lambda v: isinstance(v, bool), "method": words, "look": words, "objects": MEASURE["objects"]}, "recon_propose")
        for key in ("name", "method"):
            if key not in arguments:
                raise Refused(t("recon_propose: manca «{0}»", "recon_propose: '{0}' is missing").format(key))
        kind, part = arguments.get("type"), arguments.get("part", "missing")  # None: not said
        if kind is not None and kind not in TYPES:
            raise Refused(t("recon_propose: il tipo è uno tra {0}", "recon_propose: the type is one of {0}").format(", ".join(TYPES)))
        if self.matrix is None:
            raise Refused(t("Senza un em.json del sito non c'è matrice in cui proporre la ricostruzione",
                            "Without an em.json of the site there is no matrix to propose the reconstruction in"))
        epoch = self._epoch(arguments["epoch"]) if arguments.get("epoch") else None  # None: the user chooses it
        completes, rests_on = ([self._unit_named(n) for n in arguments.get(k, [])] for k in ("completes", "rests_on"))
        if not completes and not rests_on:
            raise Refused(t("recon_propose: di' quali unità completa (completes) o su quali poggia (rests_on)",
                            "recon_propose: say which units it completes (completes) or rests on (rests_on)"))
        look = self._look_named(arguments["look"], [*completes, *rests_on], "recon_propose") if "look" in arguments else ""
        scene = self._listing()
        known = scene["objects"]
        names = self.turn_objects if "objects" not in arguments else \
            [n for p in arguments["objects"] for n in ([p] if p in known else [n for n in known if matches(p, n)] or [p])]
        names = list(dict.fromkeys(names))
        context = [n for n in names if n in known and known[n]["context"]]
        if known.get(arguments["name"], {}).get("context") or (context and ("objects" in arguments or len(context) == len(names))):
            raise Refused(t("Gli oggetti di «{0}» illustrano l'ambiente (piante, terreno, acqua): non sono ipotesi su un'unità e non si "
                            "propongono come unità virtuali", "The objects of '{0}' illustrate the environment (plants, ground, water): "
                            "they are no hypothesis on a unit and are not proposed as virtual units").format(CONTEXT))
        names = [n for n in names if n not in context]
        if not names:
            raise Refused(t("In questa richiesta non è stato costruito nulla: indica gli oggetti in «objects»",
                            "Nothing was built in this request: name the objects in 'objects'"))
        of_epoch = {f: e for e in self.matrix.epochs for f in self._folders_of(e)}
        built_in = {}
        for name in names:
            if name not in known or not known[name]["writable"]:
                raise Refused(t("«{0}» non è tra gli oggetti di {1}", "'{0}' is not among the objects of {1}").format(name[:80], RECON))
            built_in.update({e.id: e for c in known[name]["collections"] if (e := of_epoch.get(c))})
            other = next((e.name for e in built_in.values() if epoch and e is not epoch), None)
            if other:
                raise Refused(t("«{0}» è costruito nell'epoca «{1}», non in «{2}»", "'{0}' is built in the epoch '{1}', not in '{2}'")
                              .format(name, other, epoch.name))
        doubt = self._holding(names, {u["id"] for u in (*completes, *rests_on)}, known) if part == "missing" else ""
        filled = self._filled(arguments["name"], names, completes, known)
        hides = self._hides(names, [*completes, *rests_on], known)
        once = ("covers", self._turn, *names)  # apart from the other doubts: the solid may have been made again under its name since
        if part == "missing" and once not in self._doubted and (better := self._better(names, hides, [*completes, *rests_on], scene)):
            self._doubted |= {once, *([] if filled else [(self._turn, *names)])}  # what it covers says what the box would
            raise Refused(better)
        if (doubt or filled) and (self._turn, *names) not in self._doubted:  # once: a box may be around the remains without touching them
            self._doubted.add((self._turn, *names))
            raise Refused(" ".join(x for x in (doubt, *([t("Questa proposta {0}. La pianta dei resti ha lì dei vani: se devono restare aperti rifai il solido con outline = "
                                                          "\"{1}\" (il nome, non i vertici: da solo il contorno non li ha), se invece sono davvero da chiudere ripeti la proposta com'è",
                                                          "This proposal {0}. The plan of the remains has rooms there: when they are to stay open make the solid again with outline = "
                                                          "\"{1}\" (the name, not the corners: the outline alone has none), when they really are to be closed repeat the proposal as it is")
                                                        .format("; ".join(filled.values()), next(iter(filled)))] if filled else [])) if x))
        ref = lambda e: {"id": e.id, "name": e.name} if e else None  # noqa: E731
        built = next(iter(built_in.values())) if len(built_in) == 1 else None  # they were built for that epoch
        proposal = {"name": arguments["name"].strip(), "type": kind, "part": part, "later": arguments.get("later"), "epoch": ref(epoch),
                    "completes": completes, "rests_on": rests_on, "method": arguments["method"].strip(), "objects": names,
                    "measures": self._measures(names), **({"look": look} if look else {})}
        if hides:
            proposal["hides"] = hides
        over = [hiding(name, found, all(STANDS in known[n]["props"] for n in names)) for name, found in hides.items() if found["hidden"] > HIDES]
        over += [f"{n}: {said_}" for n in names if (mark := _mark_of(known[n]["props"].get(STANDS), a_standing)) and (said_ := amiss(mark))]
        proposal |= shapes({n: known[n]["props"] for n in names})
        proposal["built"] = as_built({n: known[n] for n in names})
        taken = self.propose({**proposal, "doubts": [*filled.values(), *over], "deleted": sorted(self._deleted - {*known}), "built_in": ref(built), "collections": sorted({c for n in names for c in known[n]["collections"]})})
        if "error" in taken:
            return {"error": taken["error"]}
        if taken.get("places"):  # the graphs of PyArchInit are called as the site: only the saggio is for the model
            areas = {f"{a or '-'} ({g.split('|', 1)[1]})" if "|" in g else a or "-" for a, g in taken.pop("places")}
            taken["areas"] = sorted(areas)
        answer = {**proposal, **{k: v for k, v in taken.items() if k != "id"}, "proposal": taken.get("id"),
                  "completes": [u["name"] for u in completes], "rests_on": [u["name"] for u in rests_on]}
        if answer.get("look"):
            answer["look"] = recon_aspect.name_of(answer["look"], self.matrix)
        if doubt:
            answer["warnings"] = [*answer.get("warnings", []), doubt]
        if self._unread:
            answer["not_measured"] = t("quanto copre di {0} non è stato misurato: non se ne leggono facce conservate alte almeno 30 cm, o il suo proxy è cambiato in Blender. Guarda tu",
                                       "how much of {0} it covers was not measured: no preserved faces at least 30 cm high are read, or its proxy has changed in Blender. Look yourself").format(
                ", ".join(dict.fromkeys(self._unread)))
        if context:
            answer["left_out"] = context
        return answer

    @staticmethod
    def _look_named(name: str, completes: list[dict], tool: str) -> str:
        """The material called so; of the units only those the proposal completes or rests on (``completes``)."""
        key = recon_aspect.key_of(name, completes)
        if key is None:
            raise Refused(t("{0}: look è uno tra {1}", "{0}: look is one of {1}").format(tool, ", ".join([*recon_aspect.PALETTE, *(u["name"] for u in completes)])))
        return key

    def _holding(self, names: list[str], units: set[str], known: dict) -> str:
        """The doubt on a missing part that seems to be the whole: the proxies of the ``units`` inside the box of the objects. "" without any."""
        proxies = [n for n, o in known.items() if o["props"].get(LINK + "kind") == "proxy" and str(o["props"].get(LINK + "node_id")) in units]
        if not proxies:
            return ""
        boxes = self._boxes([*names, *proxies])
        low, high = np.min([boxes[n][0] for n in names], axis=0) - 0.02, np.max([boxes[n][1] for n in names], axis=0) + 0.02
        stands = [_mark_of(known[x]["props"].get(STANDS), a_standing) or {} for x in names]
        inside = [n for n in proxies if not all(n == m.get("unit") and m["found"] >= 0.1 for m in stands) and (np.array(boxes[n][0]) >= low).all() and (np.array(boxes[n][1]) <= high).all()]
        return t("Questi oggetti occupano anche il posto dei resti ({0}) ma sono proposti come parte mancante (part=missing), e il volume li conterebbe: "
                 "se deve essere solo ciò che manca rifalli da dove finiscono i resti, se rifanno tutta l'unità proponili con part=whole. Se i resti "
                 "ne sono davvero fuori, ripeti la proposta com'è",
                 "These objects also fill the place of the remains ({0}) but are proposed as the missing part (part=missing), and the volume would count them: "
                 "when only what is lost is meant make them again from where the remains end, when they make the whole unit propose them with part=whole. "
                 "When the remains are really outside them, repeat the proposal as it is").format(
            ", ".join(f"{n}: z {boxes[n][0][2]:g} - {boxes[n][1][2]:g}" for n in inside)) if inside else ""

    def _filled(self, title: str, names: list[str], units: list[dict], known: dict) -> dict[str, str]:
        """What to say of the rooms the objects close in the plans of the ``units`` they complete, by the name of the proxy."""
        names = [n for n in names if known[n]["type"] == "MESH" and not recon_rooms.covers(n)]
        if not names or recon_rooms.covers(title, 2) or recon_shapes.older():
            return {}
        ways = {n: (recon_batter.Lean(mark["degrees"], mark["towards"], False).way(), mark["since"]) for n in names
                if (mark := _mark_of(known[n]["props"].get(AXIS), an_axis)) and mark["follows"] is not False}

        def inside(name: str, points: np.ndarray) -> np.ndarray:  # the rooms go aside with the walls
            way, since = ways.get(name, (np.zeros(2), 0.0))
            return self._inside(name, points + np.column_stack([(points[:, 2:] - since) * way, np.zeros(len(points))]))

        called, out = {u["id"]: u["name"] for u in units}, {}
        for proxy, o in known.items():
            unit = str(o["props"].get(LINK + "node_id"))
            if o["props"].get(LINK + "kind") != "proxy" or unit not in called:
                continue
            try:
                plan = recon_shapes.standing(*self._proxy(proxy, known))[0]
            except Refused:  # changed in Blender: its plan is not known
                continue
            rooms = recon_rooms.rooms(plan) if plan is not None else []
            count = recon_rooms.closed([recon_rooms.points(r) for r in rooms], self._boxes(names), inside) if rooms else 0
            if count:
                out[proxy] = (t("riempie 1 vano della pianta di {1}", "fills 1 room of the plan of {1}") if count == 1 else
                              t("riempie {0} vani della pianta di {1}", "fills {0} rooms of the plan of {1}")).format(count, called[unit])
        return out

    def _ground(self, names: list[str], points: np.ndarray) -> np.ndarray:
        """The height of the first of the objects ``names`` met going down at each point (x, y); NaN where there is none. A corner on
        the very edge of what is below - the top of a wall raised on its remains - is missed by a ray: then the nearest of a few around
        it, at 5 and 20 cm, is taken."""
        boxes = self._boxes(names)
        start = max(b[1][2] for b in boxes.values()) + 1.0
        reach = start - min(b[0][2] for b in boxes.values()) + 1.0

        def down(at: np.ndarray) -> np.ndarray:
            out: list[float] = []
            for k in range(0, len(at), 24):  # a long answer is cut
                rays = [{"origin": [*p, start], "direction": [0, 0, -1], "max_distance": reach} for p in np.round(at[k:k + 24], 4).tolist()]
                data = self._ask("measure", {"action": "raycast", "objects": names, "rays": rays}).get("data")
                found = data.get("results") if isinstance(data, dict) else None
                if not isinstance(found, list) or len(found) != len(rays):
                    raise Refused(t("Le misure degli oggetti non si leggono", "The measures of the objects cannot be read"))
                out += [float(r["point"][2]) if r.get("hit") and isinstance(r.get("point"), list) else math.nan for r in found]
            return np.array(out, float)

        points = np.asarray(points, float).reshape(-1, 2)
        heights = down(points) if len(points) else np.zeros(0)
        around = np.radians(np.arange(0, 360, 45))
        for radius in (0.05, 0.2):
            missed = np.flatnonzero(np.isnan(heights))
            if not len(missed):
                break
            ring = np.column_stack([np.cos(around), np.sin(around)]) * radius
            near = down((points[missed][:, None, :] + ring[None]).reshape(-1, 2)).reshape(len(missed), len(around))
            first = np.where(np.isnan(near).all(1), math.nan, near[np.arange(len(missed)), np.argmax(~np.isnan(near), 1)])
            heights[missed] = first
        return heights

    def _inside(self, name: str, points: np.ndarray) -> np.ndarray:
        """Which of the ``points`` are inside the solid ``name``: going up from there, and down, its surface is met from within. An open one,
        as a ground laid on the survey, has no inside."""
        out: list[bool] = []
        for k in range(0, len(points), 12):  # a long answer is cut
            rays = [{"origin": p, "direction": [0, 0, way]} for p in np.round(points[k:k + 12], 4).tolist() for way in (1, -1)]
            data = self._ask("measure", {"action": "raycast", "objects": [name], "rays": rays}).get("data")
            found = data.get("results") if isinstance(data, dict) else None
            if not isinstance(found, list) or len(found) != len(rays):
                raise Refused(t("Le misure degli oggetti non si leggono", "The measures of the objects cannot be read"))
            met = [bool(r.get("hit")) and float(r["normal"][2]) * ray["direction"][2] > 0 for r, ray in zip(found, rays)]
            out += [up and down for up, down in zip(met[::2], met[1::2])]
        return np.array(out, bool)

    def _boxes(self, names: list[str]) -> dict[str, list]:
        """The two ends of the box of each object in the scene."""
        boxes: dict[str, list] = {}
        for k in range(0, len(names), 100):  # a long answer is cut
            part = names[k:k + 100]
            text = str(self._ask("measure", {"action": "bounds", "objects": part, "limit": len(part)}).get("text", ""))
            for line in text.split("\n"):
                found = re.fullmatch(r"(.+): min \((.+?)\) max \((.+?)\) size \(.+?\)", line)
                if found and found[1] in part:
                    boxes[found[1]] = [[float(x) for x in found[i].split(", ")] for i in (2, 3)]
        if {*boxes} != {*names}:
            raise Refused(t("Le misure degli oggetti non si leggono", "The measures of the objects cannot be read"))
        return boxes

    def _surfaces(self, names: list[str]) -> dict[str, list]:
        """The two ends of the box of the surface of each mesh, modifiers applied, where the server says it: the bounds of a
        subdivided mesh are those of its cage. It knows no more than 25 pieces of an object."""
        out: dict[str, list] = {}
        for k in range(0, len(names), 20):  # a long answer is cut
            lines = str(self._ask("measure", {"action": "islands", "objects": names[k:k + 20]}).get("text", "")).split("\n")
            for i, line in enumerate(lines):
                head = re.fullmatch(r"(.+): (\d+) island\(s\)", line)
                if not head or head[1] not in names:
                    continue
                count = int(head[2])
                parts = [re.fullmatch(r"  #\d+: \d+ face\(s\), min \((.+?)\) max \((.+?)\) size \(.+?\)", x) for x in lines[i + 1:i + 1 + count]]
                if 0 < count <= 25 and len(parts) == count and all(parts):
                    ends = np.array([[[float(v) for v in p[i].split(", ")] for i in (1, 2)] for p in parts])
                    out[head[1]] = [ends[:, 0].min(0).tolist(), ends[:, 1].max(0).tolist()]
        return out

    def _measures(self, names: list[str]) -> dict:
        """Size, height, footprint of the box and, when every mesh is closed, volume of the objects together;
        ``approximate`` names the objects whose box is not the one of their surface for sure."""
        boxes = self._boxes(names)
        text = str(self._ask("measure", {"action": "check", "profile": "print", "objects": names}).get("text", ""))
        faces = {m[1]: int(m[2]) for m in (re.match(r"(.+): \d+v \d+e (\d+)f ", line) for line in text.split("\n")) if m}
        small = [n for n in names if n in faces]
        if sum(faces[n] for n in small) > ISLAND_FACES:  # the server walks them one by one
            small = []
        surfaces = self._surfaces(small) if small else {}
        boxes.update(surfaces)
        low, high = [min(p) for p in zip(*(a for a, _ in boxes.values()))], [max(p) for p in zip(*(b for _, b in boxes.values()))]
        size = [round(h - a, 3) for a, h in zip(low, high)]
        out: dict = {"size_m": size, "height_m": size[2], "box_footprint_m2": round(size[0] * size[1], 3)}
        volumes = [m[1] for m in (re.fullmatch(r"  info  volume (\d+(?:\.\d+)?) cm3", line) for line in text.split("\n")) if m]
        if len(volumes) == len(names):
            out["volume_m3"] = round(sum(map(float, volumes)) / 1e6, 4)
        else:
            out["volume"] = "not measured: not every mesh is closed"
        rough = [n for n in names if n not in surfaces]
        if rough:
            out["approximate"] = "size, height and footprint may be larger than the true ones: only the bounding box is known of " + \
                ", ".join(rough[:20]) + (f" and {len(rough) - 20} more" if len(rough) > 20 else "")
        return out


def hiding(unit: str, found: dict, stands: bool = False) -> str:
    """In words, that a hypothesis covers the remains of a ``unit``; ``stands``: it starts from their head already."""
    if stands:
        return t("passa ancora davanti al {0}% delle facce conservate di {1}, benché parta dalla loro testa: dove i resti hanno facce o piani diversi da quelli della pianta data. Guarda dove, e "
                 "avvicina la pianta ai resti", "still passes before {0}% of the preserved faces of {1}, though it starts from their head: where the remains have faces or levels other than those of "
                 "the plan given. Look where, and bring the plan nearer to the remains").format(round(100 * found["hidden"]), unit)
    return t("copre il {0}% delle facce conservate di {1}: ciò che è ricostruito va fatto partire dalla testa dei resti (solid, campo «on»), senza passare davanti a ciò che esiste",
             "covers {0}% of the preserved faces of {1}: what is reconstructed is to start from the head of the remains (solid, field 'on'), without passing before what exists").format(
        round(100 * found["hidden"]), unit)


def _in_place(steps: list[dict], name: str, props: dict) -> list[dict]:
    """The ``steps`` that make the solid ``name`` turned into those that give its shape to the object that has that name already, with the
    ``props`` it bears: it is put where the new one would be, straight, and its marks are those of the new one."""
    out = []
    for s in steps:
        op, args = s["op"], s["args"]
        if op == "object" and args.get("action") == "create":
            out.append({"op": "object", "args": {"action": "transform", "objects": [name], "location": args["location"], "rotation": [0, 0, 0], "scale": [1, 1, 1]}})
        elif op == "object" and args.get("action") == "custom_props":
            gone = [k for k in (REGULAR, AXIS, STANDS, CALL) if k in props and k not in (args.get("props") or {})]
            out.append({"op": op, "args": {**args, **({"unset": [*args.get("unset", []), *gone]} if gone else {})}})
        else:
            out.append({"op": op, "args": args})
    if not any(s["op"] == "object" and s["args"].get("action") == "custom_props" for s in out):
        if gone := [k for k in (REGULAR, AXIS, STANDS, CALL) if k in props]:
            out.append({"op": "object", "args": {"action": "custom_props", "objects": [name], "unset": gone}})
    return out


def _choices(o: dict) -> dict[str, dict]:
    """What the user may still choose of the object ``o`` of a scene, with a button of its card, and the call that makes it again so: "lean"
    for a solid raised upright on remains that lean by a number of degrees, "regular" for one whose plan was left as it is. Only a solid
    that still bears the call that made it: one made before the buttons, or changed since, cannot be made again."""
    props = o["props"]
    call = _mark_of(props.get(CALL), lambda v: isinstance(v, dict) and v.get("tool") == "solid" and isinstance(v.get("arguments"), dict)) \
        if o["writable"] and not o["context"] and o["collections"] else None
    if call is None:
        return {}
    axis, plan = _mark_of(props.get(AXIS), an_axis), _mark_of(props.get(REGULAR), a_regularity)
    return {**({"lean": call} if axis and to_follow(axis) else {}), **({"regular": call} if plan and to_even(plan) else {})}


def as_built(objects: dict[str, dict]) -> dict[str, list]:
    """Of the ``objects`` of a scene that a button of a card can make again, by name: the triangles and the size Blender lists. Kept with the
    proposal when they are made, they tell a retouch by hand, which bears no mark."""
    return {n: [o.get("faces"), [round(v, 4) for v in o["size"]] if o.get("size") else None] for n, o in objects.items() if _choices(o)}


def retouched(names: Iterable[str], before: dict, now: dict) -> list[str]:
    """Those of the ``names`` that are no longer as they were when last made (:func:`as_built`): edited by hand since, or removed and made again under their name. None of those
    nothing was kept of."""
    return [n for n in names if n in before and n in now and before[n] != now[n]]


def retouched_text(names: list[str]) -> str:
    return t("{0} è stato cambiato in Blender dopo che è stato fatto: il pulsante lo rifarebbe com'era, e la modifica andrebbe persa. Annulla la modifica in Blender, "
             "oppure chiedi all'assistente di rifarlo come vuoi e di proporlo di nuovo", "{0} was changed in Blender after it was made: the button would make it again as it was, "
             "and the change would be lost. Undo the change in Blender, or ask the assistant to make it again as you want and to propose it again").format(", ".join(f"«{n}»" for n in names))


def shapes(props: dict[str, dict]) -> dict[str, list[dict]]:
    """What a proposal keeps of how its solids were made, from their custom ``props`` by name: the ``regular`` plans, the ``axis`` and the
    remains it ``stands`` on, of each kind the one that moves most - one left as it is, one made regular; one upright, one that leans."""
    out = {}
    for key, prop, right, kind, size in (("regular", REGULAR, a_regularity, "made", "greatest_m"), ("axis", AXIS, an_axis, "follows", "degrees"), ("stands", STANDS, a_standing, "unit", "gap_m")):
        marks = sorted(filter(None, (_mark_of(p.get(prop), right) for p in props.values())), key=lambda m: m[size])
        worst = {m[kind]: m for m in marks}
        if worst:
            out[key] = [worst[k] for k in sorted(worst, key=str)]
    return out


def _mark_of(text, right: Callable[[object], bool]) -> dict | None:
    """What the mark of a solid says, when it is ``right``: see :func:`.recon_guard.regularity` and :func:`.recon_guard.leaning_axis`."""
    try:
        mark = json.loads(str(text or ""))
    except ValueError:
        return None
    return mark if right(mark) else None


# -- the tools offered -----------------------------------------------------------------------------

_LIMIT = f"You write only in the collection '{RECON}' (one child collection per epoch) and in '{CONTEXT}'; proxies, survey, " \
         "cameras and everything else in the file are read-only."
_NAMES = {"type": "array", "items": {"type": "string"}, "description": "object names, or globs with * and ?"}
_V3 = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}


def _schema(properties: dict, *required: str) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _actions(tables: dict) -> str:
    """The actions of a tool with the fields each takes, as its guard knows them."""
    return ", ".join(f"{name}({', '.join(table)})" for name, table in tables.items())


def _offered() -> list[tuple[str, str, dict]]:
    """Name, description and parameters of the tools, for the model."""
    number, flag, text = {"type": "number"}, {"type": "boolean"}, {"type": "string"}
    return [
        ("scene",
         "What is in the Blender scene: the stratigraphic units of the Extended Matrix (type, area, epoch, relations, the "
         "object that is their proxy), the epochs, the units the user selected in Blender, and the objects of the project "
         "with their custom properties and whether you may change them. Coordinates are metres in a local frame, Z up. "
         "Call it first; a long list comes in pages: pass next_offset as offset.",
         _schema({"names": {**_NAMES, "description": "only the units and objects of these names or globs"},
                  "epoch": {**text, "description": "only what belongs to this epoch"}, "offset": {"type": "integer", "minimum": 0}})),
        ("measure",
         "Measure in Blender, changing nothing. action: plan (the proxies of units in objects: outline as [x, y] corners at outline_z - "
         "the top of what is whole, or the height z when you give it -, "
         "z [bottom, top], area, holes - the rooms inside the walls - and, for a round or curved wall, its circle: centre, inner and outer radius, from "
         "which to which degree it stands, anticlockwise from x - outline, holes and radii are those at outline_z, so a solid that starts there takes them as they are -; remains in separate stretches come as parts, each with its own; batter: how many degrees the outer faces and the inner ones lean into the wall going up, and their spread from stretch to stretch, or words when one batter does not describe them; axis, when the whole leans as a tower whose ground gave way: how many degrees - from and to when the survey does not say more - and where to, a bearing from north, clockwise, the batter being that of the faces about it: tell the user; lower, when stretches that end below are not in the outline: tell the user; raise_with, when they lean: outline and batter for a solid that goes on as they do, better than radii worked out: start from this), bounds (boxes of objects), distance (first two objects), raycast (origin, "
         "direction or rays), nearest (points), surface_sample (heights of a surface on a grid), section (cut by the plane through "
         "origin of normal direction), overlaps, islands, placement (objects on ground), check (closed mesh, volume with "
         "profile=print), camera_pick. Measure the remains before you build on them.",
         _schema({"action": {"type": "string", "enum": ["plan", "bounds", "distance", "raycast", "nearest", "surface_sample", "section",
                                                        "overlaps", "islands", "placement", "check", "camera_pick"]},
                  "objects": _NAMES, "origin": _V3, "direction": _V3, "max_distance": number, "z": {**number, "description": "plan: the height of the outline"},
                  "points": {"type": "array", "items": _V3}, "spacing": number, "bounds": {"type": "array", "items": _V3},
                  "rays": {"type": "array", "items": _schema({"origin": _V3, "direction": _V3, "max_distance": number}, "origin")},
                  "ground": _NAMES, "exclude": _NAMES, "max_tilt_deg": number, "tolerance": number, "camera": text,
                  "pixels": {"type": "array", "items": {"type": "array", "items": number}},
                  "profile": {"type": "string", "enum": ["general", "game", "print", "scene", "heavy"]}, "evaluated": flag,
                  "limit": {"type": "integer"}, "offset": {"type": "integer"}})),
        ("look",
         "Frame objects in Blender and get a description in words: what is in view and, with labels=true, where each target "
         "falls in the picture. You do not receive the picture: judge shapes with measure. view: angles (default), camera, "
         "cameras, viewpoints, pose (eye, target, lens), section (point, normal).",
         _schema({"view": {"type": "string", "enum": ["angles", "camera", "cameras", "viewpoints", "pose", "section"]}, "targets": _NAMES,
                  "isolate": flag, "labels": flag, "angles": {"type": "array", "items": text},
                  "shading": {"type": "string", "enum": ["solid", "material", "xray", "clay", "material_id"]},
                  "pose": _schema({"eye": _V3, "target": _V3, "lens": number}, "eye", "target"),
                  "section": _schema({"point": _V3, "normal": _V3}, "point", "normal")})),
        ("build",
         f"Build or change a reconstruction in Blender. {_LIMIT} A call that touches anything else is refused whole.\n"
         "tool and its arguments (objects is always a list of names; prefer solid to a list of faces):\n"
         "- solid: a closed solid by its measures, the way to make walls, towers, curved walls and arches. name and one of: outline (the name "
         "of the proxy of a unit, for the plan it has - its rooms stay open and all its stretches rise -, or a list of [x, y], for a plan without "
         "holes) with z [bottom, top]; the plan of a unit that a survey left uneven is made regular by itself - straight sides, true curves - when nothing "
         "of it moves by more than 10 cm; the answer tells you that it was done and how far it is from the remains (when it does not, it was not done, and you do not say it was), or that "
         "the plan was left as it is and where a recess or a projection may be: tell the user. Only the user makes it regular all the same, with a button on the card of the proposal: "
         "regular=true is refused where it moves the plan more than 10 cm, whatever the request says; regular=false keeps every bump; batter for walls that lean: how many degrees from the vertical the outer faces go into the wall going up, "
         "or [outer, inner] when those of the rooms lean too (a negative number leans out of the wall: a room closes going up; of a straight wall all the faces are outer); to go on as "
         "the remains do give their name as outline and the outer_deg of plan as batter; on remains that lean as a whole (axis in plan) a solid is raised upright all the "
         "same, and the answer says so: tell the user, and that the card of the proposal has a button that makes it follow them. lean is the user's, never yours: it is refused "
         "whatever the request says; ring {centre [x, y], inner, outer, from, "
         "to} with z, and batter if it leans - radii in metres at the bottom, degrees anticlockwise from x: what is missing of a wall standing from 35 to 250 goes from 250 to 395; "
         "arch {centre [x, y, z], inner, outer, along [x, y], depth}: centre in the middle of the opening and of the depth, at the height of "
         "the springers; inner half the opening; along the direction from one springer to the other; oval {centre [x, y], axes [a, b], azimuth, "
         "thickness} with z, for an oval wall or tower: the outer face an ellipse with the semi-axes a (to the bearing azimuth, degrees from "
         "north, clockwise) and b (across), the wall thickness metres thick all round; without thickness the oval is full. Never list the points "
         "of an ellipse; path {points [[x, y], ...], thickness, closed} with z, for a wall along a line, its points those of the middle of it. "
         "on, for outline, ring, oval and path: the name of the proxy of the unit whose remains it stands on. Always give it when a wall that still stands in part is completed: what exists is "
         "never covered by what is reconstructed. Give the plan of the whole wall, gaps included, and z [lowest, top]: the solid has only what is missing - its underside follows the head of the remains stone by "
         "stone and goes down to the ground where the wall is gone, no lower than z says. Its faces are upright on the plan given: a ledge of the remains stays in sight where they are further out, and the "
         "plan comes in where they are further in. With faces: \"trace\" they are upright too, but the plan itself is moved onto the preserved edge as a regular curve, and a "
         "wall that goes round a place is as thick as its remains; where nothing is preserved the plan given, or what is beside it, holds: for a wall whose preserved faces are the original ones, not as regular as the plan. With faces: \"follow\" they start on the preserved ones, as those lean, and then go to the plan; only when the user asks for it. "
         "The answer says how well it fits. part is then missing. Not with batter, lean or top. top, for outline, ring and oval, when the top is not level: {along: [[x, y, z], [x, y, z]]} rises or falls from one point "
         "to the other, level across (a ramp, a stair string); {plane: [[x, y, z], [x, y, z], [x, y, z]]}; {over: [objects], offset} follows the "
         "height of the objects below (the survey, a proxy, a ground you made) plus offset metres, a corner every spacing metres (default half a metre): "
         "z is still [bottom, top], top being where nothing is below. Not with batter or lean. Bearings are from the north of the scene (+y)\n"
         "- surface: an ancient ground. name, outline as above, offset (metres from the survey, negative is lower), over (default the survey)\n"
         f"- object: action {_actions(OBJECT)}. kind of create: cube, cylinder, cone, sphere, plane, grid, torus, curve, text, empty, "
         "instance; options (those of bpy; the names in brackets are taken too): cube, plane, grid size (grid x_subdivisions, y_subdivisions); "
         "cylinder radius, depth (height), vertices (segments); cone radius1 (radius, bottom_radius), radius2 (top_radius; 0 for a point), depth "
         "(height), vertices (segments); sphere radius, segments (vertices), ring_count (rings); ico_sphere radius, subdivisions; torus "
         "major_radius, minor_radius; a primitive is centred on its location; rotation in degrees\n"
         f"- mesh_edit: op {_actions(MESH_EDIT)}. verts are relative to the location of the object; a proxy as other of a boolean needs "
         "keep_other=true. boolean solver: EXACT (default) for any mesh; MANIFOLD when both are closed solids - it leaves an open mesh "
         "uncut -; FAST leaves holes. The answer warns when a boolean leaves a solid open: then undo and try the other solver\n"
         f"- modifier: action {_actions(MODIFIER)}; type one of {', '.join(MODIFIERS)}. A proxy may be the object or target "
         "of a modifier: it is only read\n"
         '- set: target "object:Name", "material:Name" or objects["Name"].modifiers["Name"]; values\n'
         "- material: action set (name, base_color, roughness, metallic, alpha, objects), assign (name, objects), replace; no image files\n"
         "- batch: steps [{op: one of the tools above or measure, args: its arguments}], all or nothing. Prefer it. Limits: at most 100 steps, and at most twice "
         "as many counting those the plugin adds (a solid or a surface is three or four, each new object one or two more): about 45 solids; "
         "for more, split the work into several builds of the same epoch. Example: "
         '{"tool": "batch", "epoch": "...", "arguments": {"steps": [{"op": "solid", "args": {"name": "Wall", "outline": "1.USM7", '
         '"z": [0.35, 2.7]}}, {"op": "object", "args": {"action": "rename", "objects": ["Old"], "name": "New"}}]}}\n'
         "A height the user gives from the base counts from the bottom of the remains, not from their top; only the lost part starts where "
         "the remains end.\n"
         "Every new object needs a new name of its own; to delete and create the same name in one batch is refused. Materials: you edit "
         "only those you made; others you may assign, not change. A build that would add more than about two million faces is refused: when an "
         "object is heavy, decimate a copy in a build of its own, then use that copy. epoch: the epoch of the matrix the reconstruction belongs to; its objects "
         f"go into the collection of that epoch. context=true: plants, water, people and other surroundings, which go into '{CONTEXT}' "
         "marked as illustrative and are never proposed as units: every tree, field, canal or ground that only sets the scene goes there, "
         f"never in the collection of an epoch. With it, look: what the objects made are shown as, one of {', '.join(recon_aspect.PALETTE)}; "
         "make what is of another material in another build.\n"
         "An object you change keeps its name: built again under a new name, it leaves the old one, and its proposal, behind.\n"
         "A solid raised on remains that lean is never tilted or bent by you afterwards: a rotation that is not about z, another mesh, a modifier "
         "that deforms it, an extrusion aslant are refused, and so is an instance of a collection that holds it (duplicate it); one that the user made follow the remains is not turned at all. Any other change of a solid whose "
         "card has a button takes the button away: the answer says so, tell the user.\n"
         "For an ancient ground do not invent the relief: surface lays it on the survey, within the outline.",
         _schema({"tool": {"type": "string", "enum": ["batch", "solid", "surface", "object", "mesh_edit", "modifier", "set", "material"]},
                  "arguments": {"type": "object", "description": "the arguments of the tool; for batch {\"steps\": [{\"op\", \"args\"}]}"},
                  "epoch": text, "context": flag, "look": {"type": "string", "enum": [*recon_aspect.PALETTE]}}, "tool", "arguments")),
        ("undo",
         "Undo your own last builds of this session, one step per build. Never a change of the user or of the live link with the "
         "program: when one came after your build, it is refused.",
         _schema({"steps": {"type": "integer", "minimum": 1, "maximum": 64}})),
        ("recon_propose",
         "Propose what you built in this request as a virtual unit of the Extended Matrix: the user then accepts, retouches or "
         "discards it. A reconstruction in phases is proposed one phase at a time: build one, propose it, then go on to the next. Measures marked approximate are to be told as such. "
         "type: USVs (default, a structural hypothesis resting on remains), USVn (a non structural hypothesis), VSF (a virtual "
         "special find). completes: the units it completes; rests_on: the units it rests on; at least one of the two. "
         "part: missing (default, only the lost part) or whole (remains included). method: in one or two sentences what the shape is "
         "based on - measures, symmetry, comparisons - and what is guessed. epoch: the one the request is about; leave it out only when "
         "the request does not say it. look: what it was made of, to show it so beside the plain hypothesis: the name of a unit it "
         "completes (the masonry of its photographs, the default when they are good enough) or rests on (a new element - a stair, a ramp, a USVn "
         f"- of that masonry: only when asked) or one of {', '.join(recon_aspect.PALETTE)}; say it only "
         "when the request or the comparisons do. It is a suggestion: the user decides. later=true only when the request says that the hypothesis is a later addition to those units, not "
         "of their time. Objects of a proposal the user has not accepted yet: the new one replaces that, and what you do "
         "not say of type, epoch and later stays as the user chose (kept); those of an accepted one are refused. "
         "hides in the answer is how much of the preserved faces of each unit it covers (hidden, 0 to 1): when a warning says it covers them, make it again with the field on. "
         "The answer says in to_choose what the user still has to choose: ask; and in warnings what to tell the user. "
         f"Objects of '{CONTEXT}' are never proposed.",
         _schema({"name": text, "type": {"type": "string", "enum": list(TYPES)}, "completes": {"type": "array", "items": text},
                  "rests_on": {"type": "array", "items": text}, "epoch": text, "part": {"type": "string", "enum": ["missing", "whole"]},
                  "later": flag, "method": text, "look": text, "objects": {**_NAMES, "description": "default: what you built in this request"}},
                 "name", "method")),
    ]


def _quoted(names: Iterable) -> str:
    return ", ".join(f"«{n}»" for n in dict.fromkeys(map(str, names)))


def _built_words(arguments: dict, answer: dict) -> str:
    """What a build changed, for the user: what it made, took away, and touched otherwise."""
    call = arguments.get("arguments")
    steps = call.get("steps") if isinstance(call, dict) and arguments.get("tool") == "batch" else [{"op": arguments.get("tool"), "args": call}]
    gone, touched = [], []
    for s in steps if isinstance(steps, list) else ():
        args = s.get("args") if isinstance(s, dict) else None
        if not isinstance(args, dict) or s.get("op") in ("solid", "surface", "measure") or args.get("action") == "create":
            continue
        names = args.get("objects") or args.get("target") or args.get("name") or []
        (gone if args.get("action") == "delete" else touched).extend(names if isinstance(names, list) else [names])
    made = answer.get("created") or []
    touched = [n for n in touched if n not in made]
    return "; ".join(text.format(_quoted(names)) for text, names in (
        (t("costruito in Blender {0}", "built {0} in Blender"), made), (t("tolto {0}", "removed {0}"), gone), (t("cambiato {0}", "changed {0}"), touched)) if names) \
        or t("una modifica in Blender", "a change in Blender")


# what each of the tools changed, for the line the program writes under the answer (its ``PluginTool.changes``); False: nothing, it reads
_CHANGES: dict[str, Callable[[dict, dict], str | None] | bool] = {
    "scene": False, "measure": False, "look": False, "build": _built_words,
    "undo": lambda arguments, answer: (t("annullata 1 costruzione in Blender", "undid 1 build in Blender") if answer.get("undone") == 1 else
                                       t("annullate {0} costruzioni in Blender", "undid {0} builds in Blender").format(answer.get("undone"))),
    "recon_propose": lambda arguments, answer: t("proposta la ricostruzione {0}", "proposed the reconstruction {0}").format(_quoted([answer.get("name") or arguments.get("name")]))}


def plugin_tool(name: str, description: str, parameters: dict, run: Callable[[dict], dict], changes):
    """A tool for the assistant of the program; what it ``changes`` is told to a program that asks (2.5.4, ``assistant_hook`` 2)."""
    from pyarchinit_photogrammetry.assistant.plugin_tools import PluginTool
    from pyarchinit_photogrammetry.assistant.providers import ToolSpec

    more = {"changes": changes, "where": "Blender"} if "changes" in PluginTool.__dataclass_fields__ else {}
    return PluginTool(ToolSpec(name, description, parameters), run, local_frame=True, rounds=ROUNDS, **more)


def assistant_tools(session: LiveSession) -> list:
    """The tools of ``session`` for the assistant of the program, which asks for them at every request of the user:
    each call begins a new turn. Raises ``ImportError`` on a program without tools of plugins."""
    from pyarchinit_photogrammetry.assistant.plugin_tools import PluginTool  # noqa: F401 - without it there is nothing to give

    session.new_turn()

    def run(name: str) -> Callable[[dict], dict]:
        return lambda arguments: session.run(name, arguments)

    return [plugin_tool(name, description, parameters, run(name), _CHANGES[name]) for name, description, parameters in _offered()]


__all__ = ["LiveSession", "assistant_tools", "plugin_tool", "guard", "ANSWER", "ROUNDS", "TYPES"]
