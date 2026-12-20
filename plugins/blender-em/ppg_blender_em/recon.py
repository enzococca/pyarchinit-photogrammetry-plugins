"""The reconstructive hypotheses proposed in Blender: their ledger, and the virtual units of those accepted.

A proposal (:class:`Proposal`) is what the assistant built for a request, with what it completes or rests on, its
epoch, its measures and the words of the request. ``recon.json``, in the EM project, keeps them all
(:class:`Ledger`): proposed, accepted, discarded - the last ones too, so that a number once given is never given to
another hypothesis - and superseded. A new proposal on the objects of one nobody has accepted yet takes its place
(«make it higher»): its number too, when the type and the area are the same, and what the user had chosen.

Only the user accepts. :func:`accept` writes the unit - USVs, USVn or VSF - into ``<site>.recon.em.json`` beside the
em.json, which is never touched: PyArchInit and EMtools write that again whole. The overlay has the format of an
em.json, and :func:`.emjson.load` adds it to the matrix. Per hypothesis it holds

* the unit, named by the first free number of its type in the area of the units it is about, in every graph: the
  forms of PyArchInit are one per site, area, number and type;
* ``has_first_epoch``; ``has_same_time`` with the units it completes or rests on, ``is_after`` when the request says
  that it is a later addition - ``later`` - or puts it in a later epoch than theirs. With a unit of a later epoch than
  its own it has no relation, and the proposal says so (``warnings``);
* ``is_after`` between the hypotheses on the same element in successive epochs;
* a document, ``has_documentation``: the request, the provider and the model, the date, the parameters. The overlay travels
  with the em.json: the request and the method are there after the rules of :mod:`.recon_private`, the request as it was
  written only in the ledger, and the description of the unit does not tell it.

:func:`withdraw` takes exactly that away. No relation written closes a cycle of time: one that would is left out, and the
proposal says so. Every writing reads the file again first, under one lock, and replaces it whole.
"""
from __future__ import annotations

import json
import logging
import os
import re
import textwrap
import threading
import uuid
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timezone
from pathlib import Path

from .build import LATER, _name
from .build import SAME_TIME as SAME  # equals, bonded_to
from .emjson import (FIRST_EPOCH, OVERLAY, EmJsonError, Epoch, Matrix, Unit, check_overlay, graph_sections, load, overlay_path,
                     read_or_set_aside)
from .recon_guard import CONTEXT, Refused, a_regularity, a_standing, an_axis
from .recon_private import model_name, plain_name, plain_words
from .scene import Folders
from .texts import number, t

log = logging.getLogger(__name__)

TYPES = ("USVs", "USVn", "VSF")  # the virtual units of the Extended Matrix a proposal may be
LEDGER = "recon.json"
FORMAT, VERSION = "ppg-recon", 1
PROPOSED, ACCEPTED, DISCARDED, SUPERSEDED = "proposed", "accepted", "discarded", "superseded"
AFTER, SAME_TIME, DOCUMENTED = "is_after", "has_same_time", "has_documentation"
DOCUMENT = "document"  # the node_type of the DocumentNode of s3dgraphy
_LOCK = threading.RLock()  # the assistant proposes in a thread of its own


class ReconError(Refused):
    """A proposal that cannot be recorded, accepted or withdrawn; the text is for the user."""


class AmbiguousArea(ReconError):
    """The units are in several areas, or graphs: ``places``, the ``(area, graph_id)`` to choose from."""

    def __init__(self, places: Iterable[tuple[str, str]]):
        self.places = sorted(places)
        several = len({g for _, g in self.places}) > 1
        super().__init__(t("Le unità sono in più aree: scegli prima l'area dell'ipotesi ({0})",
                           "The units are in several areas: choose the area of the hypothesis first ({0})").format(
            ", ".join(f"{a or '-'} [{g}]" if several else a or "-" for a, g in self.places)))


@dataclass
class Proposal:
    """A hypothesis. ``epoch``: ``{"id", "name"}``, None while the user has to choose it, as ``area`` (with its
    ``graph_id``) when the units are in several; ``completes`` and ``rests_on``: ``{"id", "name"}`` of units;
    ``site``: the site of those units; ``warnings``: what the user should know before accepting; ``unit``: the name it
    has or would have in the matrix; ``node_id``: its unit once accepted, kept when it is withdrawn (then it is
    ``discarded``). Volume in m3, height in m, footprint of the box in m2; None: not measured; ``approximate``: not all
    of them are exact. ``chosen``: what the user chose (``type``, ``epoch``, ``later``, ``area`` with ``graph_id``);
    ``form``: the ``site``, the ``name`` and the ``date`` of its form in PyArchInit, once it was written, and in which
    ``database`` (its name, and ``database_id``);
    ``replaced_by``: the id of the proposal that took its place; ``left``: the objects of those it replaced that are not
    its own."""

    id: str
    name: str
    node_type: str
    epoch: dict | None
    completes: list[dict] = field(default_factory=list)
    rests_on: list[dict] = field(default_factory=list)
    part: str = "missing"
    request: str = ""
    provider: str = ""
    model: str = ""
    objects: list[str] = field(default_factory=list)
    volume: float | None = None
    height: float | None = None
    footprint: float | None = None
    state: str = PROPOSED
    node_id: str = ""
    method: str = ""
    later: bool = False  # the request says that it is a later addition to the units
    area: str | None = None
    graph_id: str = ""
    unit: str = ""
    collections: list[str] = field(default_factory=list)  # of Blender, where the objects are
    created: str = ""
    overlay: str = ""  # the file of its unit, from the folder of the ledger
    site: str = ""
    warnings: list[str] = field(default_factory=list)
    site_said: bool = False  # by the form of a unit; else it is how the graph is called
    approximate: bool = False
    chosen: dict = field(default_factory=dict)
    replaced_by: str = ""
    left: list[str] = field(default_factory=list)
    form: dict = field(default_factory=dict)
    doubts: list[str] = field(default_factory=list)  # of its shape, found when it was proposed: always among the warnings
    regular: list[dict] = field(default_factory=list)  # the uneven plans of the remains, made regular or left: see recon_guard.regularity
    look: str = ""  # what it is shown made of in the Realistico look (:mod:`.recon_aspect`); "": as it comes
    axis: list[dict] = field(default_factory=list)  # of remains that lean, followed or not: see recon_guard.leaning_axis
    stands: list[dict] = field(default_factory=list)  # on the head of which remains, and how well: see recon_guard.standing_on
    hides: dict = field(default_factory=dict)  # of the preserved faces of each unit, by its name, the share it covered when it was proposed: hidden, outside, inside
    built: dict = field(default_factory=dict)  # of its solids that a button can make again, [triangles, [x, y, z] of its size] when last made: a retouch by hand shows

    @property
    def to_choose(self) -> list[str]:
        """What the user must still choose before accepting: ``epoch``, ``area``."""
        return [k for k in ("epoch", "area") if getattr(self, k) is None]


def live(p: Proposal) -> bool:
    """Whether ``p`` stands, proposed or accepted: its objects are its own."""
    return p.state in (PROPOSED, ACCEPTED)


# -- files -----------------------------------------------------------------------------------------

def _failed(path: Path, exc: OSError) -> ReconError:
    return ReconError(t("{0} non si legge o non si scrive: {1}", "{0} cannot be read or written: {1}").format(
        path.name, exc.strerror or type(exc).__name__))


def _read(path: Path, check) -> dict | None:
    try:
        return read_or_set_aside(path, check)
    except OSError as exc:
        raise _failed(path, exc) from exc


def _write(path: Path, doc: dict) -> None:
    """``doc`` at ``path``, whole or not at all, also when the power goes."""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        raise _failed(path, exc) from exc
    finally:
        tmp.unlink(missing_ok=True)


# -- the ledger ------------------------------------------------------------------------------------

_FIELDS = frozenset(f.name for f in fields(Proposal))


def _check_ledger(doc) -> None:
    if not isinstance(doc, dict) or not isinstance(doc.get("proposals"), list):
        raise ValueError("no list of proposals")


def _proposal(row) -> Proposal:
    """An entry of the ledger; raises when it is not of the shape written here."""
    if not isinstance(row, dict):
        raise TypeError("not an object")
    p = Proposal(**{k: v for k, v in row.items() if k in _FIELDS})

    def texts(value) -> bool:
        return isinstance(value, list) and all(isinstance(x, str) for x in value)

    def named(value) -> bool:
        return isinstance(value, dict) and all(isinstance(value.get(k), str) for k in ("id", "name"))

    for key, right in (("regular", a_regularity), ("axis", an_axis), ("stands", a_standing)):  # how its solids were raised: what is not understood is not said
        marks = getattr(p, key)
        kept = [m for m in marks if right(m)] if isinstance(marks, list) else []
        if kept != marks:
            log.warning("proposal %s: what its '%s' says is not understood, and is left out", p.id if isinstance(p.id, str) else "?", key)
            setattr(p, key, kept)
    if not isinstance(p.hides, dict) or not all(isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("hidden"), (int, float)) for k, v in p.hides.items()):
        p.hides = {}
    if not isinstance(p.built, dict) or not all(isinstance(k, str) and isinstance(v, list) and len(v) == 2 for k, v in p.built.items()):
        p.built = {}  # nothing to tell a retouch by: the buttons are offered as before
    if not texts([p.id, p.name, p.node_type, p.state, p.node_id, p.unit, p.site, p.graph_id, p.overlay, p.request, p.method, p.provider,
                  p.model, p.created, p.replaced_by, p.look]) or not all(map(texts, (p.objects, p.collections, p.warnings, p.doubts, p.left))) or \
            not all(isinstance(x, list) and all(map(named, x)) for x in (p.completes, p.rests_on)) or \
            not (p.epoch is None or named(p.epoch)) or not (p.area is None or isinstance(p.area, str)) or not isinstance(p.chosen, dict) or \
            not (p.chosen.get("epoch") is None or named(p.chosen["epoch"])) or \
            not isinstance(p.form, dict) or (p.form and not all(isinstance(p.form.get(k), str) for k in ("site", "name", "date")) or
                                                      not all(isinstance(v, str) for v in p.form.values())):
        raise TypeError("a field of an unexpected type")
    return p


class Ledger:
    """The proposals of an EM project, in its ``recon.json``: of every site of the folder. Nothing is kept in memory: each call reads the file."""

    def __init__(self, folders: Folders):
        self.path = Path(folders.base) / LEDGER

    def _doc(self) -> dict:
        return _read(self.path, _check_ledger) or {"format": FORMAT, "version": VERSION, "proposals": []}

    def all(self) -> list[Proposal]:
        out = []
        with _LOCK:
            rows = self._doc()["proposals"]
        for row in rows:
            try:
                out.append(_proposal(row))
            except TypeError as exc:
                log.warning("%s: an entry that is not a proposal left out (%s)", self.path.name, exc)
        return out

    def get(self, key: str) -> Proposal | None:
        return next((p for p in self.all() if p.id == key), None)

    def add(self, proposal: Proposal, replacing: Iterable[Proposal] = ()) -> Proposal:
        """A new proposal, with an id when it has none, in the place of those ``replacing``: in one writing."""
        _check(proposal)
        with _LOCK:
            proposal.id = proposal.id or str(uuid.uuid4())
            proposal.created = proposal.created or datetime.now(timezone.utc).isoformat(timespec="seconds")
            if self.get(proposal.id) is not None:
                raise ReconError(t("La proposta «{0}» c'è già", "The proposal '{0}' is already there").format(proposal.name))
            self._put(proposal, *(replace(old, state=SUPERSEDED, replaced_by=proposal.id) for old in replacing))
        return proposal

    def save(self, proposal: Proposal) -> None:
        """What changed in ``proposal``. From proposed it may become discarded, and then nothing else of it changes; the
        other changes of state are of :func:`accept` and :func:`withdraw`."""
        _check(proposal)
        with _LOCK:
            stored = self.get(proposal.id)
            if stored is None:
                raise ReconError(t("La proposta «{0}» non c'è nel registro", "The proposal '{0}' is not in the ledger").format(proposal.name))
            self.standing(stored)
            if proposal.state != stored.state and (stored.state, proposal.state) != (PROPOSED, DISCARDED):
                raise ReconError(t("La proposta «{0}» nel frattempo è cambiata: rileggila", "The proposal '{0}' has changed meanwhile: read it again")
                                 .format(proposal.name))
            self._put(proposal if proposal.state == stored.state else replace(stored, state=DISCARDED))

    def standing(self, proposal: Proposal) -> None:
        """Raises when another proposal took the place of this one, naming the last that did."""
        if proposal.state != SUPERSEDED:
            return
        by, rows, seen = proposal, {p.id: p for p in self.all()}, set()
        while by.replaced_by in rows and by.id not in seen:
            seen.add(by.id)
            by = rows[by.replaced_by]
        raise ReconError(t("La proposta «{0}» è stata sostituita da «{1}» ({2}): decidi su quella",
                           "The proposal '{0}' was replaced by '{1}' ({2}): decide on that one").format(
            proposal.name, by.name, by.unit or by.created[:16].replace("T", " ")))

    def _put(self, *proposals: Proposal) -> None:
        doc = self._doc()
        rows = {row.get("id"): row for row in doc["proposals"] if isinstance(row, dict)}
        for proposal in proposals:
            if proposal.id in rows:
                rows[proposal.id].update(asdict(proposal))
            else:
                doc["proposals"].append(asdict(proposal))
        _write(self.path, doc)

    def names(self, site: str, but: Collection[str] = (), said: bool = False) -> set[str]:
        """The names given to the proposals of a site, discarded ones too, except those with an id in ``but`` and the
        superseded ones, whose number never reached the matrix. Those of another site do
        not count only when the forms say both: ``said`` for ``site``, ``site_said`` for theirs."""
        return {p.unit for p in self.all() if p.unit and p.id not in but and p.state != SUPERSEDED and not (said and p.site_said and p.site != site)}


def _check(p: Proposal) -> None:
    if CONTEXT in p.collections:
        raise ReconError(t("Gli oggetti di «{0}» illustrano l'ambiente: non diventano unità virtuali",
                           "The objects of '{0}' illustrate the environment: they do not become virtual units").format(CONTEXT))
    if p.node_type not in TYPES:
        raise ReconError(t("Il tipo di un'ipotesi è uno tra {0}", "The type of a hypothesis is one of {0}").format(", ".join(TYPES)))
    if not p.objects:
        raise ReconError(t("La proposta «{0}» non ha oggetti", "The proposal '{0}' has no objects").format(p.name))
    if not p.completes and not p.rests_on:
        raise ReconError(t("La proposta «{0}» non dice quali unità completa o su quali poggia",
                           "The proposal '{0}' does not say which units it completes or rests on").format(p.name))


# -- place and number --------------------------------------------------------------------------------

def _site(unit: Unit) -> str:
    """The site of a unit: as its form says, else as the graph of PyArchInit is called (``site`` or ``site|saggio``)."""
    return str(unit.data.get("sito") or unit.graph_id.split("|")[0]).strip()


def _same_site(p: Proposal, matrix: Matrix) -> None:
    """Raises when ``matrix`` is of another site than ``p``: the ledger of a folder is of all its sites."""
    said = {str(u.data["sito"]).strip() for u in matrix.units if u.data.get("sito")}
    if not p.site or p.site in (said or {_site(u) for u in matrix.units}):
        return
    if not (said and p.site_said) and all(matrix.unit(u["id"]) for u in (*p.completes, *p.rests_on)):
        return  # a site known by the name of a graph only, with the very units of the proposal
    raise ReconError(t("La proposta «{0}» è del sito «{1}», non di quello di questo em.json: collega il suo",
                       "The proposal '{0}' is of the site '{1}', not of that of this em.json: link its own").format(p.name, p.site))


def _find(matrix: Matrix, ref: dict, site: str = "") -> Unit | None:
    """The unit ``ref`` (``{"id", "name"}``) of the matrix: by its id, else by its name in the same site."""
    return matrix.unit(matrix.aliases.get(ref["id"], ref["id"])) or \
        next((u for u in matrix.units if u.name == ref["name"] and (not site or _site(u) == site)), None)


def _linked(p: Proposal, matrix: Matrix, refs: list[dict] | None = None) -> list[Unit]:
    """The units ``p`` completes or rests on (or ``refs``), as the matrix has them: by their id, else by their name in
    the same site."""
    out = []
    for ref in (*p.completes, *p.rests_on) if refs is None else refs:
        unit = _find(matrix, ref, p.site)
        if unit is None:
            raise ReconError(t("L'unità {0} non c'è più nella matrice", "The unit {0} is no longer in the matrix").format(ref["name"]))
        if unit not in out:
            out.append(unit)
    return out


def places(proposal: Proposal, matrix: Matrix) -> list[tuple[str, str]]:
    """The ``(area, graph_id)`` of the units of ``proposal``: what the user chooses from when they are several."""
    return sorted({(u.area, u.graph_id) for u in _linked(proposal, matrix)})


def _used(matrix: Matrix, node_type: str, area: str, taken: Iterable[str]) -> set[int]:
    """The numbers of this type in the area: of the units of the matrix, in every graph, and of the names ``taken``."""
    digits = [re.search(r"\d+", u.us) for u in matrix.units if u.area == area and node_type in (u.node_type, u.tipo)]
    start = _name(area, node_type, "")
    digits += [re.match(r"\d+", name[len(start):]) for name in taken if name.startswith(start)]
    return {int(m[0]) for m in digits if m}


def next_name(matrix: Matrix, node_type: str, area: str | Collection[str], graph_id: str, taken: Iterable[str] = ()) -> str:
    """The name of a new unit of this type: the first number free in the area (``1.USVs3``), in all the graphs of the
    file and beside the names already ``taken`` (:meth:`Ledger.names`). ``area`` may be the areas of several units, of
    the graph ``graph_id``: :class:`AmbiguousArea` when they are not one."""
    areas = {area} if isinstance(area, str) else {*area}
    if len(areas) != 1:
        raise AmbiguousArea((a, graph_id) for a in areas)
    [area] = areas
    used, n = _used(matrix, node_type, area, taken), 1
    while n in used:
        n += 1
    return _name(area, node_type, str(n))


def _settle(p: Proposal, matrix: Matrix, ledger: Ledger, replacing: Iterable[Proposal] = ()) -> None:
    """The area, the graph and the name of ``p``; the name it has stays while it is free, or of one it is
    ``replacing``. Raises :class:`AmbiguousArea` when the area has to be chosen."""
    there = places(p, matrix)
    fit = [x for x in there if (p.area is None or x[0] == p.area) and (x[1] == p.graph_id or p.graph_id not in matrix.graphs)]
    if len(fit) != 1:
        raise AmbiguousArea(fit or there)
    p.area, p.graph_id = fit[0]
    taken = ledger.names(p.site, but={p.id, *(x.id for x in replacing)}, said=p.site_said)
    start = _name(p.area, p.node_type, "")
    number = p.unit[len(start):] if p.unit.startswith(start) else ""
    if not number.isdecimal() or int(number) in _used(matrix, p.node_type, p.area, taken):
        p.unit = next_name(matrix, p.node_type, p.area, p.graph_id, taken)


# -- the order of time -----------------------------------------------------------------------------

def _epoch(matrix: Matrix, ref: str, name: str = "", graph_id: str = "") -> Epoch:
    """The epoch of the matrix with this id, else with this name; of ``graph_id``, when the matrix has it."""
    here = [e for e in matrix.epochs if graph_id not in matrix.graphs or graph_id in e.graphs]
    found = next((e for e in here if e.id == ref), None) or \
        next((e for e in here if e.name.strip().casefold() == (name or ref).strip().casefold()), None)
    if found is None:
        raise ReconError(t("L'epoca «{0}» non c'è nella matrice di queste unità: scegline un'altra ({1})",
                           "The epoch '{0}' is not in the matrix of these units: choose another ({1})").format(
            name or ref, ", ".join(e.name for e in here) or "-"))
    return found


def _later(a: Epoch | None, b: Epoch | None) -> bool | None:
    """Whether the epoch ``a`` is later than ``b``; None when their dates do not say. From 0 to 0 is no date: PyArchInit
    writes so a period without one."""
    if a is None or b is None:
        return None
    if a.id == b.id:
        return False
    if not (a.start or a.end) or not (b.start or b.end):
        return None
    for x, y in ((a.start, b.start), (a.end, b.end)):
        if x is None or y is None:
            return None
        if x != y:
            return x > y
    return None


def _hypotheses(matrix: Matrix) -> dict[str, Epoch | None]:
    """The hypotheses of the matrix, accepted here or with their form in PyArchInit, and their epochs: of the matrix, else
    as the overlay has it."""
    said = {matrix.aliases.get(nid, nid): data.get("epoch") or {} for nid, data in matrix.overlay.items()}
    return {u.id: u.epoch or next((e for e in matrix.epochs if u.id in said and (e.id == said[u.id].get("id") or e.name == said[u.id].get("name"))), None)
            for u in matrix.units if u.id in said or u.node_type in TYPES}


def _phases(p: Proposal, epoch: Epoch, matrix: Matrix) -> tuple[list[str], list[str], list[str]]:
    """The hypotheses on the same element in the epoch before that of ``p`` and in the one after, and the names of those
    whose order is not known. The element: the units completed, also through another hypothesis that completes them."""
    here = {nid: matrix.aliases.get(nid, nid) for nid in matrix.overlay}  # their ids in the matrix
    completed = {here[nid]: [u.id for c in data.get("completes") or [] if (u := _find(matrix, c, p.site))] for nid, data in matrix.overlay.items()}
    phases = _hypotheses(matrix)

    def element(ids: Iterable[str]) -> set[str]:
        out, todo = set(), [*ids]
        while todo:
            x = todo.pop()
            if x not in out:
                out.add(x)
                todo += completed.get(x, [])
        return out

    mine = element(u.id for u in _linked(p, matrix, p.completes))
    before, after, unknown = [], [], []
    for nid, data in matrix.overlay.items():
        unit = matrix.unit(here[nid])
        if unit is None or data.get("proposal") == p.id or not mine & element([unit.id]):
            continue
        theirs = phases.get(unit.id)
        if theirs is not None and theirs.id == epoch.id:
            continue
        order = _later(epoch, theirs)
        if order is None:
            unknown.append(unit.name)
        else:
            (before if order else after).append((unit.id, theirs))
    return ([i for i, e in before if not any(_later(x, e) for _, x in before)],
            [i for i, e in after if not any(_later(e, x) for _, x in after)], unknown)


def _in_time(matrix: Matrix) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """What the edges of the matrix say: per unit, those it is after, and those of its same time (said both ways)."""
    earlier, same = {}, {}
    for e in matrix.edges:
        if e.edge_type in LATER:
            earlier.setdefault(e.source, []).append(e.target)
        elif e.edge_type == SAME_TIME or e.edge_type in SAME:
            same.setdefault(e.source, []).append(e.target)
            same.setdefault(e.target, []).append(e.source)
    return earlier, same


def _back(starts: Iterable[tuple[str, bool]], earlier: dict[str, list[str]], same: dict[str, list[str]]) -> set[tuple[str, bool]]:
    """The units reached from ``starts`` going back in time or staying in it: ``(unit, whether a step went back)``."""
    seen, todo = set(), [*starts]
    while todo:
        x, gone_back = todo.pop()
        if (x, gone_back) not in seen:
            seen.add((x, gone_back))
            todo += [(y, True) for y in earlier.get(x, ())]
            todo += [(y, gone_back) for y in same.get(x, ())]
    return seen


def _leftover(p: Proposal) -> list[str]:
    """What the user should know of the objects of ``p``, whatever its relations: its doubts, and those of the proposals it replaced that
    are not in it."""
    left = t("Della proposta precedente restano in Blender, fuori da questa: {0}",
             "Of the proposal before, these remain in Blender, outside this one: {0}").format(", ".join(p.left))
    return [*(d[:1].upper() + d[1:] for d in p.doubts), *([left] if p.left else [])]


def _relations(p: Proposal, matrix: Matrix) -> tuple[dict[str, str], list[str]]:
    """The relations of ``p``, whose epoch is chosen: ``{unit: edge type}`` from it, and the units that come after it.
    Writes ``p.warnings``. Raises only when the dates contradict the request of a later addition: a relation that the
    matrix contradicts - it may have cycles of its own - is left out and said, and one at least remains."""
    epoch = _epoch(matrix, p.epoch["id"], p.epoch["name"], p.graph_id)
    before, after, unknown = _phases(p, epoch, matrix)
    earlier, same = _in_time(matrix)
    phases = {u.id: u.epoch for u in matrix.units if u.epoch is not None} | _hypotheses(matrix)
    links: dict[str, str] = {}
    p.warnings = _leftover(p)

    def elsewhere(u: Unit) -> bool:
        if p.graph_id not in matrix.graphs or u.graph_id == p.graph_id:
            return False
        p.warnings.append(t("{0} è in un altro grafo della matrice: il rapporto non si scrive",  # an edge stays within its graph
                            "{0} is in another graph of the matrix: the relation is not written").format(u.name))
        return True

    before, after = ([i for i in ids if not elsewhere(matrix.unit(i))] for ids in (before, after))
    for u in _linked(p, matrix):
        when = phases.get(u.id)
        if _later(when, epoch):
            if p.later:
                raise ReconError(t("«{0}» non può essere un'aggiunta posteriore a {1}: l'epoca scelta è «{2}», quella dell'unità «{3}»",
                                   "'{0}' cannot be a later addition to {1}: its epoch is '{2}', the one of the unit '{3}'").format(
                    p.name, u.name, epoch.name, when.name))
            if u.id not in after:
                p.warnings.append(t("{0} è di un'epoca posteriore («{1}»): nessun rapporto di tempo con l'ipotesi",
                                    "{0} is of a later epoch ('{1}'): no relation of time with the hypothesis").format(u.name, when.name))
        elif not elsewhere(u):
            if p.later or _later(epoch, when):
                links[u.id] = AFTER
                continue
            if when is None:  # of the phase of what is of its time, the hypotheses accepted before too
                dated = {x: phases[x] for x, _ in sorted(_back([(u.id, False)], {}, same)) if phases.get(x) is not None}
                if dated and all(_later(epoch, e) for e in dated.values()):
                    links[u.id] = AFTER
                    continue
                other = next((x for x, e in dated.items() if e.id != epoch.id), None)
                if other is not None:
                    p.warnings.append(t("{0} non ha un'epoca ed è già contemporanea a {1} («{2}»): nessun rapporto di tempo con l'ipotesi",
                                        "{0} has no epoch and is already contemporary with {1} ('{2}'): no relation of time with the hypothesis")
                                      .format(u.name, matrix.unit(other).name, dated[other].name))
                    continue
            links[u.id] = SAME_TIME
    if unknown:
        p.warnings.append(t("Le date delle epoche non dicono l'ordine tra l'ipotesi e {0}: nessun rapporto tra le fasi",
                            "The dates of the epochs do not say the order of the hypothesis and {0}: no relation between the phases")
                          .format(", ".join(unknown)))
    links.update(dict.fromkeys(before, AFTER))

    # no cycle of time closes through the hypothesis, out of it by one relation and in by another: of the two the one of the
    # same time is left out, else that of what comes after. A cycle that one relation alone meets is of the matrix
    reach = {x: _back([(x, kind == AFTER)], earlier, same) for x, kind in links.items()}

    def left_out(x: str, other: str) -> None:
        p.warnings.append(t("Nella matrice {0} viene prima di {1}, o ne è contemporanea, e con l'ipotesi farebbe un ciclo: il suo rapporto non si scrive",
                            "In the matrix {0} comes before {1}, or is contemporary with it, and would make a cycle with the hypothesis: its relation "
                            "is not written").format(matrix.unit(x).name, matrix.unit(other).name))

    for y in [*after]:
        if (x := next((x for x, kind in links.items() if kind == AFTER and (y, True) in reach[x]), None)) is not None:
            after.remove(y)
            left_out(y, x)
    for x in [x for x, kind in links.items() if kind == SAME_TIME]:
        if (y := next((y for y in after if {(y, True), (y, False)} & reach[x]), None)) is not None:
            del links[x]
            p.warnings.append(t("Nella matrice {0} viene dopo {1}, o ne è contemporanea, che è posteriore all'ipotesi: il suo rapporto non si scrive",
                                "In the matrix {0} comes after {1}, or is contemporary with it, which is after the hypothesis: its relation is not written")
                              .format(matrix.unit(x).name, matrix.unit(y).name))
    while found := next(((x, other) for x, kind in reversed(links.items()) if kind == SAME_TIME
                         for other in links if other != x and (x, True) in reach[other]), None):
        del links[found[0]]  # a wall and its footing completed together: of the time of the upper one
        x, other = found
        if any(y == other for y, _ in reach[x]):  # the matrix has them each before the other: a cycle of its own
            left_out(x, other)
        else:  # nothing is lost: of the time of the later one, the hypothesis comes after the earlier one through it
            p.warnings.append(t("Nella matrice {0} viene prima di {1}: l'ipotesi, contemporanea a {1}, è quindi posteriore a {0}, e la matrice lo dice già "
                                "attraverso {1}; il rapporto con {0} non si scrive una seconda volta (non è un errore: un'ipotesi non può essere "
                                "contemporanea a due unità che la matrice mette una dopo l'altra)",
                                "In the matrix {0} comes before {1}: the hypothesis, of the time of {1}, is so after {0}, and the matrix says it already "
                                "through {1}; the relation with {0} is not written a second time (no error: a hypothesis cannot be of the time of two "
                                "units that the matrix puts one after the other)").format(matrix.unit(x).name, matrix.unit(other).name))
    p.warnings = list(dict.fromkeys(p.warnings))
    return links, after


# -- proposing -------------------------------------------------------------------------------------

def _overlays(base: Path, *first: Path | None) -> list[Path]:
    """The overlays of an EM project, beside the em.json of its sites; the ``first`` ones before."""
    return [*dict.fromkeys([*(x for x in first if x), *sorted(base.glob("*" + OVERLAY)), *sorted((base / "EM").glob("*" + OVERLAY))])]


def _in_matrix(p: Proposal, matrix: Matrix | None, folders: Folders) -> bool:
    """Whether the unit of ``p`` is written already, by an accept that did not come to the ledger."""
    if matrix is not None and any(data.get("proposal") == p.id for data in matrix.overlay.values()):
        return True
    beside = overlay_path(matrix.path) if matrix is not None and matrix.path else None
    return any((n.get("data") or {}).get("proposal") == p.id for path in _overlays(Path(folders.base), beside)
               for n in _rows(_read(path, check_overlay), "nodes"))


def _not_half_accepted(p: Proposal, matrix: Matrix | None, folders: Folders) -> None:
    """Raises when the unit of ``p``, proposed in the ledger, is in the matrix already: accepting it again completes it."""
    if _in_matrix(p, matrix, folders):
        raise ReconError(t("«{0}» ({1}) è già nella matrice, ma l'accettazione si è interrotta: accettala di nuovo per completarla",
                           "'{0}' ({1}) is already in the matrix, but accepting it was interrupted: accept it again to complete it").format(p.name, p.unit))


def _no_longer(kind: str, value: str) -> str:
    """The warning for a choice of the user that does not fit the proposal in the place of the one it was made on."""
    return t("La scelta fatta sulla proposta precedente non vale per questa ed è stata tolta: {0}",
             "The choice made on the proposal before does not fit this one and was dropped: {0}").format(
        {"epoch": t("epoca «{0}»", "epoch '{0}'"), "area": t("area {0}", "area {0}"), "later": t("aggiunta posteriore", "later addition")}[kind].format(value))


def _inherited(given: dict, replaced: list[Proposal]) -> dict:
    """What the user had chosen on the ``replaced`` proposals, the first of them before, and ``given`` does not say."""
    chosen: dict = {}
    for old in reversed(replaced):
        chosen.update(old.chosen)
    return {k: v for k, v in chosen.items() if given.get(k) is None}


def _asked(request: str, replaced: Iterable[Proposal]) -> str:
    """The request with the ones of the proposals ``replaced``, a line each: «higher» alone says nothing of what was built."""
    before = list(dict.fromkeys(x.request for x in replaced if x.request))
    said = "\n".join(before)
    return said if not request or said == request or said.endswith("\n" + request) else "\n".join([*before, request])


def propose(given: dict, matrix: Matrix, folders: Folders, request: str = "", provider: str = "", model: str = "") -> dict:
    """A proposal of the assistant (:meth:`.recon_tools.LiveSession`) into the ledger. ``type``, ``epoch`` and ``later``
    missing or None are not said: then they are those the user chose on the proposal it replaces, where they still fit, else ``built_in`` - the
    epoch its objects are in - for the epoch. It replaces those still to decide on any of its objects, or whose objects the
    assistant has ``deleted`` to build them again for the same units; on objects of an accepted one it is refused. Returns its ``id``, the name it would have (``unit``), its ``type``, ``epoch`` and
    ``later``, the names of those it ``replaces`` and what it ``kept`` of them, what the user has to choose first
    (``to_choose``; the ``places`` when it is the area) and should know (``warnings``)."""
    measures = given.get("measures") or {}
    ledger = Ledger(folders)
    with _LOCK:
        standing = [x for x in ledger.all() if live(x)]
        mine, deleted = list(given.get("objects") or []), {*(given.get("deleted") or ())}
        about = {u["id"] for k in ("completes", "rests_on") for u in given.get(k) or ()}

        def again(x: Proposal) -> bool:  # its objects were taken away to make them anew, for the same units
            return x.state != ACCEPTED and {*x.objects} <= deleted and bool(about & {u["id"] for u in (*x.completes, *x.rests_on)})

        old = [x for x in standing if {*mine} & {*x.objects} or again(x)]
        for x in old:
            if x.state != ACCEPTED:
                _not_half_accepted(x, matrix, folders)
            else:
                raise ReconError(t("{0}: è già della ricostruzione accettata «{1}» ({2}). Va ritirata prima, oppure costruisci altri oggetti",
                                   "{0}: already of the accepted reconstruction '{1}' ({2}). Withdraw that first, or build other objects").format(
                    ", ".join(n for n in mine if n in x.objects), x.name, x.unit))
        kept = _inherited(given, old)
        look = next((x.chosen["look"] for x in old if x.chosen.get("look")), "")  # the user's, whatever the assistant says
        kept |= {"look": look} if look else {}
        dropped = []
        p = Proposal("", given["name"], given.get("type") or kept.get("type") or TYPES[0],
                     given.get("epoch"), list(given.get("completes") or []),
                     list(given.get("rests_on") or []), given.get("part", "missing"), _asked(request, old), provider, model_name(model), mine,
                     measures.get("volume_m3"), measures.get("height_m"), measures.get("box_footprint_m2"), method=given.get("method", ""),
                     later=bool(kept.get("later") if given.get("later") is None else given["later"]),
                     collections=list(given.get("collections") or []), approximate=bool(measures.get("approximate")),
                     unit=old[0].unit if old else "", doubts=list(given.get("doubts") or []), regular=list(given.get("regular") or []), axis=list(given.get("axis") or []),
                     stands=list(given.get("stands") or []), hides=dict(given.get("hides") or {}), built=dict(given.get("built") or {}),
                     look=look or given.get("look") or next((x.look for x in old if x.look), ""))
        _check(p)
        p.left = [n for n in dict.fromkeys(n for x in old for n in (*x.left, *x.objects)) if n not in mine and n not in deleted and
                  not any(n in x.objects for x in standing if x not in old)]
        answer = {"replaces": [x.name for x in old]} if old else {}
        first = _linked(p, matrix)[0]
        p.site, p.site_said = _site(first), bool(first.data.get("sito"))
        if "area" in kept:
            if any(a == kept["area"] and (g == kept.get("graph_id") or kept.get("graph_id") not in matrix.graphs) for a, g in places(p, matrix)):
                p.area, p.graph_id = kept["area"], kept.get("graph_id") or ""
            else:
                dropped.append(_no_longer("area", kept.pop("area") or "-"))
        if "area" not in kept:
            kept.pop("graph_id", None)
        p.chosen = kept
        p.warnings = _leftover(p)
        try:
            _settle(p, matrix, ledger, old)
        except AmbiguousArea as exc:
            answer["places"], p.unit = exc.places, ""
        for epoch in (kept.get("epoch"), given.get("built_in")) if p.epoch is None else ():
            try:
                found = _epoch(matrix, epoch["id"], epoch["name"], p.graph_id) if epoch else None
            except ReconError:  # gone, or of another graph than these units
                if epoch is kept.get("epoch"):
                    dropped.append(_no_longer("epoch", kept.pop("epoch")["name"]))
                continue
            if found is not None:
                p.epoch = {"id": found.id, "name": found.name}
                break
        if p.epoch is not None:
            try:
                _relations(p, matrix)
            except ReconError:
                if not kept.get("later"):
                    raise
                p.later = not kept.pop("later")  # nobody said it of this proposal
                _relations(p, matrix)
                dropped.append(_no_longer("later", ""))
        p.warnings += dropped
        ledger.add(p, replacing=old)
    said = {k: v["name"] if k == "epoch" else v for k, v in kept.items() if k not in ("graph_id", "look")}
    return {"id": p.id, "unit": p.unit, "type": p.node_type, "epoch": p.epoch["name"] if p.epoch else None, "later": p.later,
            "to_choose": p.to_choose, "warnings": p.warnings, **({"look": p.look} if p.look else {}), **answer, **({"kept": said} if said else {})}


def choose(proposal: Proposal, matrix: Matrix, folders: Folders, *, epoch: str | None = None, area: str | None = None,
           graph_id: str | None = None, node_type: str | None = None, later: bool | None = None) -> Proposal:
    """What the user chooses of a proposal - the epoch by its id or name, the area (and graph) of its units, the
    type, whether it is a later addition - written into the ledger. The name and the warnings follow."""
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(proposal.id)
        if p is not None:
            ledger.standing(p)
        if p is None or p.state != PROPOSED:
            raise ReconError(t("La proposta «{0}» non è più da decidere", "The proposal '{0}' is no longer to be decided").format(proposal.name))
        _same_site(p, matrix)
        if later is not None:
            p.later = p.chosen["later"] = bool(later)
        if node_type is not None:
            p.node_type = p.chosen["type"] = node_type
            _check(p)
        if area is not None:
            p.area, p.graph_id = area, graph_id or ""
        try:
            _settle(p, matrix, ledger)
        except AmbiguousArea:
            if area is not None:
                raise
        if area is not None:
            p.chosen |= {"area": p.area, "graph_id": p.graph_id}
        if epoch is not None:
            found = _epoch(matrix, epoch, graph_id=p.graph_id)
            p.epoch = p.chosen["epoch"] = {"id": found.id, "name": found.name}
        if p.epoch is not None:
            _relations(p, matrix)
        ledger.save(p)
    return p


def reshaped(proposal: Proposal, folders: Folders, made: dict) -> Proposal:
    """The solids of a proposal still to decide made again in Blender, as the user chose with a button of its card, or as they are back
    after an undo there: how they were made (``regular``, ``axis``, whose marks say when the user chose) and, when they are given, their
    ``measures`` (see :meth:`.recon_tools.LiveSession.rebuild`), written into the ledger."""
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(proposal.id)
        if p is not None:
            ledger.standing(p)
        if p is None or p.state != PROPOSED:
            raise ReconError(t("La proposta «{0}» non è più da decidere", "The proposal '{0}' is no longer to be decided").format(proposal.name))
        p.regular, p.axis, p.stands = (list(made.get(k) or []) for k in ("regular", "axis", "stands"))
        if "built" in made:
            p.built = dict(made["built"])
        if measures := made.get("measures"):
            p.volume, p.height, p.footprint = measures.get("volume_m3"), measures.get("height_m"), measures.get("box_footprint_m2")
            p.approximate = bool(measures.get("approximate"))
        ledger.save(p)
    return p


def remade(proposal: Proposal, folders: Folders, made: dict, measured: dict | None = None, paper: bool = True) -> Proposal | None:
    """An accepted proposal as its solids are in Blender now: how they were made (``regular``, ``axis``: none, when they bear the marks no
    more), when given how they are (``built``, the one a look baked later is compared with) and the fields ``measured`` on what was exported, in one save. ``paper``: also in its document in the overlay, which
    otherwise goes on saying how they were raised. None when it is no longer in the ledger."""
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(proposal.id)
        if p is None:
            return None
        new = replace(p, **(measured or {}), regular=list(made.get("regular") or []), axis=list(made.get("axis") or []), stands=list(made.get("stands") or []),
                      built=dict(made["built"]) if "built" in made else p.built) if p.state == ACCEPTED else replace(p, **(measured or {}))
        if new != p:
            ledger.save(new)
        if paper and p.state == ACCEPTED and p.overlay:  # whatever the ledger said: a look at Blender may have brought it up to date already
            path = Path(folders.base) / p.overlay
            doc = _read(path, check_overlay)
            papers = {e["target"] for e in _rows(doc, "edges") if e.get("edge_type") == DOCUMENTED and e.get("source") == p.node_id}
            changed = False
            for node in _rows(doc, "nodes"):
                parameters = (node.get("data") or {}).get("parameters")
                if node.get("id") in papers and isinstance(parameters, dict):
                    said = {k: v for k, v in parameters.items() if k not in ("regular_plan", "axis", "stands_on")} | \
                        {k: v for k, v in (("regular_plan", new.regular), ("axis", new.axis), ("stands_on", new.stands)) if v}
                    changed = changed or said != parameters
                    node["data"]["parameters"] = said
            if changed:
                _write(path, doc)
    return new


def discard(proposal: Proposal, folders: Folders) -> list[str]:
    """A proposal the user does not want. Returns its objects, which may go from Blender; none when it was discarded
    already, or superseded: those are of the proposal that took its place, or of the user. An accepted one is withdrawn."""
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(proposal.id)
        if p is not None and p.state in (SUPERSEDED, DISCARDED):
            return []
        if p is not None and p.state == PROPOSED:
            _not_half_accepted(p, None, folders)
        if p is not None and p.state == ACCEPTED:
            raise ReconError(t("La ricostruzione «{0}» è già nella matrice: va ritirata", "The reconstruction '{0}' is already in the matrix: withdraw it")
                             .format(p.name))
        ledger.save(replace(p or proposal, state=DISCARDED))
        return list(p.objects)


# -- accepting -------------------------------------------------------------------------------------

def _sections(doc: dict | None) -> list[dict]:
    return list(graph_sections(doc)[0].values()) if doc else []


def _rows(doc: dict | None, key: str) -> list[dict]:
    return [x for g in _sections(doc) for x in g.get(key) or [] if isinstance(x, dict)]


def _section(doc: dict, graph_id: str) -> dict:
    """The graph ``graph_id`` of the overlay, made when missing."""
    if not isinstance(doc.get("graphs"), dict):  # a single graph, as another program may have written it
        single = doc.pop("graph", None)
        doc["graphs"] = {str(single.get("graph_id") or graph_id): single} if isinstance(single, dict) else {}
        doc["active_graph_id"] = next(iter(doc["graphs"]), graph_id)
    g = doc["graphs"].get(graph_id) or {"graph_id": graph_id, "name": graph_id, "description": "", "nodes": [], "edges": [], "data": {}}
    doc["graphs"][graph_id] = g
    g["nodes"], g["edges"] = g.get("nodes") or [], g.get("edges") or []
    return g


def _document(p: Proposal, epoch: Epoch, units: dict[str, str]) -> dict:
    """The document of a hypothesis: what was asked, to whom, when, and how the shape was made."""
    parameters = {"method": p.method, "type": p.node_type, "part": p.part, "later": p.later, "epoch": epoch.name,
                  "completes": [units.get(u["id"], u["name"]) for u in p.completes], "rests_on": [units.get(u["id"], u["name"]) for u in p.rests_on],
                  "objects": p.objects, "volume_m3": p.volume, "height_m": p.height, "box_footprint_m2": p.footprint,
                  "approximate": p.approximate or None,
                  "regular_plan": p.regular or None, "axis": p.axis or None, "stands_on": p.stands or None, "hides": p.hides or None}
    data = {"request": p.request, "provider": p.provider, "model": model_name(p.model), "date": p.created, "acquired": p.created[:10],
            "content_nature": "2d_object", "parameters": {k: v for k, v in parameters.items() if v is not None}}
    who = " ".join(x for x in (p.provider, model_name(p.model)) if x)
    return {"id": str(uuid.uuid4()), "node_type": DOCUMENT, "name": t("Ricostruzione su richiesta", "Reconstruction on request") + f" {p.unit}",
            "description": f"{p.request or p.method} ({', '.join(x for x in (who, p.created[:10]) if x)})", "data": data}


def _load(path: Path) -> Matrix:
    try:
        return load(path)
    except EmJsonError as exc:
        raise ReconError(t("L'em.json non si legge: {0}", "The em.json cannot be read: {0}").format(exc)) from exc


def accept(proposal: Proposal, matrix: Matrix, folders: Folders, document=None) -> str:
    """The proposal as a virtual unit in the overlay beside the em.json of ``matrix``, which is read again and never
    written. The proposal is the one of the ledger, whatever changed in ``proposal`` since, which is brought up to it.
    Returns the id of the node; of an accepted one, the one it has. Whoever holds a matrix reads it again. ``document``: that of
    the program, whose people and places do not go into the overlay."""
    if matrix is None or matrix.path is None:
        raise ReconError(t("Per accettare serve l'em.json del sito: collegalo al chunk",
                           "The em.json of the site is needed to accept: link it to the chunk"))
    ledger, path = Ledger(folders), overlay_path(matrix.path)
    with _LOCK:
        p = ledger.get(proposal.id) or replace(proposal)
        ledger.standing(p)
        if p.state == DISCARDED:
            raise ReconError(t("La proposta «{0}» è stata scartata", "The proposal '{0}' was discarded").format(p.name))
        _check(p)
        matrix = _load(matrix.path)
        _same_site(p, matrix)
        if p.state != ACCEPTED or not (matrix.unit(p.node_id) or p.node_id in matrix.aliases or matrix.named(p.unit)):
            doc = _read(path, check_overlay)
            # written already, by an accept that did not come to the ledger
            node = next((n for n in _rows(doc, "nodes") if (n.get("data") or {}).get("proposal") == p.id), None)
            if node is None:
                if p.epoch is None:
                    raise ReconError(t("Scegli prima l'epoca di «{0}»", "Choose the epoch of '{0}' first").format(p.name))
                node, doc = _unit(p, matrix, ledger, doc, document)
                _write(path, doc)
            base = Path(folders.base).resolve()
            p = replace(p, state=ACCEPTED, node_id=node["id"], unit=node["name"], area=node["data"]["area"],
                        overlay=path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path))
            ledger._put(p)
        vars(proposal).update(vars(p))
        return p.node_id


def _stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def form_written(key: str, folders: Folders, site: str, name: str, database: dict | None = None, again: bool = False) -> None:
    """The form of the proposal ``key`` is in PyArchInit: kept in the ledger, with the day it was first known to be there, or
    with today when it was written ``again``, and the ``database`` (:func:`.recon_back.database`)."""
    ledger, database = Ledger(folders), database or {}
    with _LOCK:
        p = ledger.get(key)
        if p is None:
            return
        same = (p.form.get("site"), p.form.get("name")) == (site, name) and p.form.get("database_id") in (None, database.get("id"))
        form = {"site": site, "name": name, "date": p.form["date"] if same and not again else _stamp()}
        if database:
            form |= {"database": database["name"], "database_id": database["id"]}
            if database.get("folder"):
                form["database_folder"] = database["folder"]
        if form != p.form:
            p.form = form
            ledger._put(p)


def _about(p: Proposal, name: str, method: str) -> str:
    """What the unit is, for who reads the matrix or the form: never what was asked."""
    sizes = [text.format(number(value)) for value, text in (
        (p.height, t("altezza {0} m", "height {0} m")), (p.footprint, t("ingombro {0} m²", "footprint {0} m²")),
        (p.volume, t("volume {0} m³", "volume {0} m³"))) if value]
    about = [t("ipotesi ricostruttiva", "reconstructive hypothesis"),
             *(f"{what}: {', '.join(x['name'] for x in refs)}"
               for what, refs in ((t("completa", "completes"), p.completes), (t("poggia su", "rests on"), p.rests_on)) if refs)]
    if sizes:
        about.append((t("circa: ", "about: ") if p.approximate else "") + ", ".join(sizes))
    return f"{name}: {'; '.join(about)}. {textwrap.shorten(method, 300, placeholder=' ...')}".strip()


def _unit(p: Proposal, matrix: Matrix, ledger: Ledger, doc: dict | None, document=None) -> tuple[dict, dict]:
    """The node of ``p``, and the overlay ``doc`` with it, its document and their edges."""
    from . import __version__

    p.created = p.created or datetime.now(timezone.utc).isoformat(timespec="seconds")
    _settle(p, matrix, ledger)
    units, (links, after) = _linked(p, matrix), _relations(p, matrix)
    epoch = _epoch(matrix, p.epoch["id"], p.epoch["name"], p.graph_id)
    p.epoch = {"id": epoch.id, "name": epoch.name}
    nid = p.node_id or str(uuid.uuid4())
    data = {"us": p.unit[len(_name(p.area, p.node_type, "")):], "area": p.area, "unita_tipo": p.node_type, "node_uuid": nid,
            "proposal": p.id, "part": p.part, "completes": [{"id": u.id, "name": u.name} for u in _linked(p, matrix, p.completes)],
            "rests_on": [{"id": u.id, "name": u.name} for u in _linked(p, matrix, p.rests_on)], "epoch": dict(p.epoch)}
    site = next((str(u.data["sito"]) for u in units if u.data.get("sito")), "")
    if site:
        data["sito"] = site
    # the overlay travels; the site is said in it already
    said = replace(p, name=plain_name(p.name) or p.unit, objects=[n for x in p.objects if (n := plain_name(x))],
                   **{k: plain_words(getattr(p, k), document, sites=(site, p.site)) for k in ("request", "method")})
    data["d_interpretativa"] = said.name
    node = {"id": nid, "node_type": p.node_type, "name": p.unit, "data": data,
            "description": _about(p, said.name, said.method)}
    paper = _document(said, epoch, {u.id: u.name for u in units})

    def edge(kind: str, source: str, target: str) -> dict:
        return {"id": str(uuid.uuid4()), "edge_type": kind, "source": source, "target": target}

    if doc is None:
        doc = {"header": {"format": "em.json", "version": "1.0", "schema_version": 2,
                          "generator": f"pyarchinit-photogrammetry blender-em {__version__}"}, "graphs": {}, "active_graph_id": p.graph_id}
    section = _section(doc, p.graph_id)
    section["nodes"] += [node, paper]
    section["edges"] += [edge(FIRST_EPOCH, nid, epoch.id), *(edge(kind, nid, x) for x, kind in links.items()),
                         *(edge(AFTER, x, nid) for x in after), edge(DOCUMENTED, nid, paper["id"])]
    return node, doc


def _in_emjson(node_id: str, overlay: Path, linked: Path | None) -> Unit | None:
    """The unit the em.json of ``overlay`` has for its hypothesis ``node_id``: the em.json ``linked`` when it is of that
    site, else the last one written beside the overlay. The others say nothing."""
    if linked is None or overlay_path(linked) != overlay.resolve():
        files = [f for f in (*overlay.parent.glob("*.json"), *overlay.parent.glob("*.emj"))
                 if f.is_file() and not f.name.lower().endswith(OVERLAY) and overlay_path(f) == overlay.resolve()]
        if not files:
            return None
        linked = max(files, key=lambda f: f.stat().st_mtime_ns)
    matrix = _load(linked)
    return matrix.unit(matrix.aliases[node_id]) if node_id in matrix.aliases else None


def withdraw(node_id: str, folders: Folders, matrix: Matrix | None = None) -> Unit | None:
    """The accepted hypothesis ``node_id`` out of the overlay, with its edges and its document; the ledger keeps the
    proposal as discarded. When the em.json of ``matrix``, the one linked, has the unit by now - its form is in
    PyArchInit - that unit remains, and is returned: the relations with the other hypotheses stay, said of that one.
    That file is read again; without ``matrix`` it is the last one written for the site."""
    ledger, base = Ledger(folders), Path(folders.base)
    with _LOCK:
        p = next((p for p in ledger.all() if p.node_id == node_id), None)
        found, remains = False, None
        for path in _overlays(base, base / p.overlay if p and p.overlay else None):
            doc = _read(path, check_overlay)
            if not any(n["id"] == node_id for n in _rows(doc, "nodes")):
                continue
            found, remains = True, _in_emjson(node_id, path, matrix.path if matrix is not None else None)
            papers = {e["target"] for e in _rows(doc, "edges") if e["edge_type"] == DOCUMENTED and e["source"] == node_id}
            papers -= {e["target"] for e in _rows(doc, "edges") if e["source"] != node_id}  # someone else's too
            gone = {node_id, *papers}
            others = {n["id"] for n in _rows(doc, "nodes") if n["node_type"] in TYPES} - gone
            for g in _sections(doc):
                g["nodes"] = [n for n in g.get("nodes") or [] if n["id"] not in gone]
                kept = []
                for e in g.get("edges") or []:
                    if remains is not None and e["target"] == node_id and e["source"] not in gone:
                        kept.append({**e, "target": remains.id})
                    elif remains is not None and e["source"] == node_id and e["target"] in others:
                        kept.append({**e, "source": remains.id})
                    elif not {e["source"], e["target"]} & gone:
                        kept.append(e)
                g["edges"] = kept
            _write(path, doc)
            break
        if not found and (p is None or p.state != ACCEPTED):
            raise ReconError(t("Questa ipotesi non è tra quelle accettate", "This hypothesis is not among the accepted ones"))
        if p is not None:
            p.state = DISCARDED
            ledger._put(p)
    return remains


__all__ = ["Proposal", "Ledger", "ReconError", "AmbiguousArea", "TYPES", "live", "propose", "choose", "reshaped", "discard", "places", "next_name", "accept", "form_written",
           "withdraw", "overlay_path"]
