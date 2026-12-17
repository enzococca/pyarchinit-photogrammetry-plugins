"""The reconstructive hypotheses proposed in Blender: their ledger, and the virtual units of those accepted.

A proposal (:class:`Proposal`) is what the assistant built for a request, with what it completes or rests on, its
epoch, its measures and the words of the request. ``recon.json``, in the EM project, keeps them all
(:class:`Ledger`): proposed, accepted, discarded - the last ones too, so that a number once given is never given to
another hypothesis.

Only the user accepts. :func:`accept` writes the unit - USVs, USVn or VSF - into ``<site>.recon.em.json`` beside the
em.json, which is never touched: PyArchInit and EMtools write that again whole. The overlay has the format of an
em.json, and :func:`.emjson.load` adds it to the matrix. Per hypothesis it holds

* the unit, named by the first free number of its type in the area (and graph) of the units it is about;
* ``has_first_epoch``; ``has_same_time`` with the units it completes or rests on, ``is_after`` when the request says
  that it is a later addition - ``later`` - or puts it in a later epoch than theirs;
* ``is_after`` between the hypotheses on the same element in successive epochs;
* a document, ``has_documentation``: the request, the provider and the model, the date, the parameters.

:func:`withdraw` takes exactly that away. Every writing reads the file again first, under one lock, and replaces it whole.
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

from .build import _name
from .emjson import (FIRST_EPOCH, EmJsonError, Epoch, Matrix, Unit, check_graphs, graph_sections, load, overlay_path,
                     read_or_set_aside)
from .mcp_client import _without_folders
from .recon_guard import CONTEXT, Refused
from .scene import Folders
from .texts import t

log = logging.getLogger(__name__)

TYPES = ("USVs", "USVn", "VSF")  # the virtual units of the Extended Matrix a proposal may be
LEDGER = "recon.json"
FORMAT, VERSION = "ppg-recon", 1
PROPOSED, ACCEPTED, DISCARDED = "proposed", "accepted", "discarded"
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
    ``unit``: the name it has or would have in the matrix; ``node_id``: its unit once accepted, kept when it is
    withdrawn (then it is ``discarded``). Volume in m3, height in m, footprint of the box in m2; None: not measured."""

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

    @property
    def to_choose(self) -> list[str]:
        """What the user must still choose before accepting: ``epoch``, ``area``."""
        return [k for k in ("epoch", "area") if getattr(self, k) is None]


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


class Ledger:
    """The proposals of an EM project, in its ``recon.json``. Nothing is kept in memory: each call reads the file."""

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
                out.append(Proposal(**{k: v for k, v in row.items() if k in _FIELDS}))
            except (TypeError, AttributeError):
                log.warning("%s: an entry that is not a proposal left out", self.path.name)
        return out

    def get(self, key: str) -> Proposal | None:
        return next((p for p in self.all() if p.id == key), None)

    def add(self, proposal: Proposal) -> Proposal:
        """A new proposal, with an id when it has none."""
        _check(proposal)
        with _LOCK:
            proposal.id = proposal.id or str(uuid.uuid4())
            proposal.created = proposal.created or datetime.now(timezone.utc).isoformat(timespec="seconds")
            if self.get(proposal.id) is not None:
                raise ReconError(t("La proposta «{0}» c'è già", "The proposal '{0}' is already there").format(proposal.name))
            self._put(proposal)
        return proposal

    def save(self, proposal: Proposal) -> None:
        """What changed in ``proposal``. From proposed it may become discarded; the other changes of state are of
        :func:`accept` and :func:`withdraw`."""
        _check(proposal)
        with _LOCK:
            stored = self.get(proposal.id)
            if stored is None:
                raise ReconError(t("La proposta «{0}» non c'è nel registro", "The proposal '{0}' is not in the ledger").format(proposal.name))
            if proposal.state != stored.state and (stored.state, proposal.state) != (PROPOSED, DISCARDED):
                raise ReconError(t("La proposta «{0}» nel frattempo è cambiata: rileggila", "The proposal '{0}' has changed meanwhile: read it again")
                                 .format(proposal.name))
            self._put(proposal)

    def _put(self, proposal: Proposal) -> None:
        doc = self._doc()
        for row in doc["proposals"]:
            if isinstance(row, dict) and row.get("id") == proposal.id:
                row.update(asdict(proposal))
                break
        else:
            doc["proposals"].append(asdict(proposal))
        _write(self.path, doc)

    def names(self, matrix: Matrix, graph_id: str, but: str = "") -> set[str]:
        """The names given in a graph, whatever became of the proposals, except the one of proposal ``but``; those of
        a graph the matrix no longer has count in every graph."""
        return {p.unit for p in self.all() if p.unit and p.id != but and (p.graph_id == graph_id or p.graph_id not in matrix.graphs)}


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

def _linked(p: Proposal, matrix: Matrix) -> list[Unit]:
    """The units ``p`` completes or rests on, as the matrix has them."""
    out = []
    for ref in (*p.completes, *p.rests_on):
        unit = matrix.unit(ref["id"]) or matrix.named(ref["name"])
        if unit is None:
            raise ReconError(t("L'unità {0} non c'è più nella matrice", "The unit {0} is no longer in the matrix").format(ref["name"]))
        if unit not in out:
            out.append(unit)
    return out


def places(proposal: Proposal, matrix: Matrix) -> list[tuple[str, str]]:
    """The ``(area, graph_id)`` of the units of ``proposal``: what the user chooses from when they are several."""
    return sorted({(u.area, u.graph_id) for u in _linked(proposal, matrix)})


def _used(matrix: Matrix, node_type: str, area: str, graph_id: str, taken: Iterable[str]) -> set[int]:
    """The numbers of this type in the area: of the units of the matrix, and of the names ``taken``."""
    digits = [re.search(r"\d+", u.us) for u in matrix.units
              if u.graph_id == graph_id and u.area == area and node_type in (u.node_type, u.tipo)]
    start = _name(area, node_type, "")
    digits += [re.match(r"\d+", name[len(start):]) for name in taken if name.startswith(start)]
    return {int(m[0]) for m in digits if m}


def next_name(matrix: Matrix, node_type: str, area: str | Collection[str], graph_id: str, taken: Iterable[str] = ()) -> str:
    """The name of a new unit of this type: the first number free in the area of that graph (``1.USVs3``), beside the
    names already ``taken`` (:meth:`Ledger.names`). ``area`` may be the areas of several units: :class:`AmbiguousArea`
    when they are not one."""
    areas = {area} if isinstance(area, str) else {*area}
    if len(areas) != 1:
        raise AmbiguousArea((a, graph_id) for a in areas)
    [area] = areas
    used, n = _used(matrix, node_type, area, graph_id, taken), 1
    while n in used:
        n += 1
    return _name(area, node_type, str(n))


def _settle(p: Proposal, matrix: Matrix, ledger: Ledger) -> None:
    """The area, the graph and the name of ``p``; the name it has stays while it is free. Raises
    :class:`AmbiguousArea` when the area has to be chosen."""
    there = places(p, matrix)
    fit = [x for x in there if (p.area is None or x[0] == p.area) and (x[1] == p.graph_id or p.graph_id not in matrix.graphs)]
    if len(fit) != 1:
        raise AmbiguousArea(fit or there)
    p.area, p.graph_id = fit[0]
    taken = ledger.names(matrix, p.graph_id, but=p.id)
    used, start = _used(matrix, p.node_type, p.area, p.graph_id, taken), _name(p.area, p.node_type, "")
    number = p.unit[len(start):] if p.unit.startswith(start) else ""
    if not number.isdecimal() or int(number) in used:
        p.unit = next_name(matrix, p.node_type, p.area, p.graph_id, taken)


def _epoch(matrix: Matrix, ref: str, name: str = "", graph_id: str = "") -> Epoch:
    """The epoch of the matrix with this id, else with this name; of ``graph_id``, when given."""
    here = [e for e in matrix.epochs if not graph_id or graph_id in e.graphs]
    found = next((e for e in here if e.id == ref), None) or \
        next((e for e in here if e.name.strip().casefold() == (name or ref).strip().casefold()), None)
    if found is None:
        raise ReconError(t("L'epoca «{0}» non c'è nella matrice di queste unità: scegline un'altra ({1})",
                           "The epoch '{0}' is not in the matrix of these units: choose another ({1})").format(
            name or ref, ", ".join(e.name for e in here) or "-"))
    return found


# -- proposing -------------------------------------------------------------------------------------

def propose(given: dict, matrix: Matrix, folders: Folders, request: str = "", provider: str = "", model: str = "") -> dict:
    """A proposal of the assistant (:meth:`.recon_tools.LiveSession`) into the ledger. Returns its ``id``, the name
    it would have (``unit``), and what the user has to choose first (``to_choose``)."""
    measures = given.get("measures") or {}
    p = Proposal("", given["name"], given["type"], given.get("epoch"), list(given.get("completes") or []), list(given.get("rests_on") or []),
                 given.get("part", "missing"), request, provider, model, list(given.get("objects") or []),
                 measures.get("volume_m3"), measures.get("height_m"), measures.get("box_footprint_m2"),
                 method=given.get("method", ""), later=bool(given.get("later")), collections=list(given.get("collections") or []))
    _check(p)
    ledger = Ledger(folders)
    with _LOCK:
        answer = {}
        try:
            _settle(p, matrix, ledger)
        except AmbiguousArea as exc:
            answer["areas"] = [a for a, _ in exc.places]
        ledger.add(p)
    return {"id": p.id, "unit": p.unit, "to_choose": p.to_choose, **answer}


def choose(proposal: Proposal, matrix: Matrix, folders: Folders, *, epoch: str | None = None, area: str | None = None,
           graph_id: str | None = None, node_type: str | None = None) -> Proposal:
    """What the user chooses of a proposal - the epoch by its id or name, the area (and graph) of its units, the
    type - written into the ledger. The name follows."""
    ledger = Ledger(folders)
    with _LOCK:
        p = ledger.get(proposal.id)
        if p is None or p.state != PROPOSED:
            raise ReconError(t("La proposta «{0}» non è più da decidere", "The proposal '{0}' is no longer to be decided").format(proposal.name))
        if node_type is not None:
            p.node_type = node_type
            _check(p)
        if area is not None:
            p.area, p.graph_id = area, graph_id or ""
        if epoch is not None:
            found = _epoch(matrix, epoch, graph_id=p.graph_id)
            p.epoch = {"id": found.id, "name": found.name}
        try:
            _settle(p, matrix, ledger)
        except AmbiguousArea:
            if area is not None:
                raise
        ledger.save(p)
    return p


# -- accepting -------------------------------------------------------------------------------------

def _later(a: Epoch | None, b: Epoch | None) -> bool | None:
    """Whether the epoch ``a`` is later than ``b``; None when their dates do not say."""
    if a is None or b is None:
        return None
    if a.id == b.id:
        return False
    for x, y in ((a.start, b.start), (a.end, b.end)):
        if x is None or y is None:
            return None
        if x != y:
            return x > y
    return None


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
    g = doc["graphs"].setdefault(graph_id, {"graph_id": graph_id, "name": graph_id, "description": "", "nodes": [], "edges": [], "data": {}})
    g.setdefault("nodes", [])
    g.setdefault("edges", [])
    return g


def _phases(p: Proposal, epoch: Epoch, matrix: Matrix, doc: dict | None) -> tuple[list[str], list[str]]:
    """The hypotheses on the same element - a unit both complete - in the epoch before that of ``p`` and in the one after."""
    mine = {c["id"] for c in p.completes}
    known = {e.id: e for e in matrix.epochs}
    epochs = {str(e.get("source")): known.get(str(e.get("target"))) for e in _rows(doc, "edges") if e.get("edge_type") == FIRST_EPOCH}
    before, after = [], []
    for n in _rows(doc, "nodes"):
        data, theirs = n.get("data"), epochs.get(str(n.get("id")))
        if not isinstance(data, dict) or not mine & {*(data.get("completes") or ())}:
            continue
        order = _later(epoch, theirs)
        if order is None:
            log.warning("the epochs of %s and %s have no dates to tell which is later: not linked", p.unit, n.get("name"))
        elif order:
            before.append((str(n["id"]), theirs))
        elif theirs.id != epoch.id:
            after.append((str(n["id"]), theirs))
    return ([i for i, e in before if not any(_later(x, e) for _, x in before)],
            [i for i, e in after if not any(_later(e, x) for _, x in after)])


def _document(p: Proposal, epoch: Epoch, units: dict[str, str]) -> dict:
    """The document of a hypothesis: what was asked, to whom, when, and how the shape was made."""
    parameters = {"method": p.method, "type": p.node_type, "part": p.part, "later": p.later, "epoch": epoch.name,
                  "completes": [units.get(u["id"], u["name"]) for u in p.completes], "rests_on": [units.get(u["id"], u["name"]) for u in p.rests_on],
                  "objects": p.objects, "volume_m3": p.volume, "height_m": p.height, "box_footprint_m2": p.footprint}
    data = {"request": p.request, "provider": p.provider, "model": p.model, "date": p.created, "acquired": p.created[:10],
            "content_nature": "2d_object", "parameters": {k: v for k, v in parameters.items() if v is not None}}
    who = " ".join(x for x in (p.provider, p.model) if x)
    return {"id": str(uuid.uuid4()), "node_type": DOCUMENT, "name": t("Ricostruzione su richiesta", "Reconstruction on request") + f" {p.unit}",
            "description": f"{p.request or p.method} ({', '.join(x for x in (who, p.created[:10]) if x)})", "data": data}


def accept(proposal: Proposal, matrix: Matrix, folders: Folders) -> str:
    """The proposal as a virtual unit in the overlay beside the em.json of ``matrix``, which is read again and never
    written. Returns the id of the node; of an accepted one, the one it has. Whoever holds a matrix reads it again."""
    if matrix is None or matrix.path is None:
        raise ReconError(t("Per accettare serve l'em.json del sito: collegalo al chunk",
                           "The em.json of the site is needed to accept: link it to the chunk"))
    ledger, path = Ledger(folders), overlay_path(matrix.path)
    with _LOCK:
        stored = ledger.get(proposal.id)
        if (stored or proposal).state == DISCARDED:
            raise ReconError(t("La proposta «{0}» è stata scartata", "The proposal '{0}' was discarded").format(proposal.name))
        proposal.node_id = stored.node_id if stored else proposal.node_id
        _check(proposal)
        try:
            matrix = load(matrix.path)
        except EmJsonError as exc:
            raise ReconError(t("L'em.json non si legge: {0}", "The em.json cannot be read: {0}").format(exc)) from exc
        if proposal.node_id and matrix.unit(proposal.node_id) is not None:
            return proposal.node_id
        doc = _read(path, check_graphs)
        # written already, by an accept that did not come to the ledger
        node = next((n for n in _rows(doc, "nodes") if isinstance(n.get("data"), dict) and n["data"].get("proposal") == proposal.id), None)
        if node is None:
            if proposal.epoch is None:
                raise ReconError(t("Scegli prima l'epoca di «{0}»", "Choose the epoch of '{0}' first").format(proposal.name))
            node, doc = _unit(proposal, matrix, ledger, doc)
            _write(path, doc)
        base = Path(folders.base).resolve()
        done = replace(proposal, state=ACCEPTED, node_id=str(node["id"]), unit=node["name"], area=node["data"]["area"],
                       overlay=path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path))
        ledger._put(done)
        vars(proposal).update(vars(done))
        return proposal.node_id


def _unit(p: Proposal, matrix: Matrix, ledger: Ledger, doc: dict | None) -> tuple[dict, dict]:
    """The node of ``p``, and the overlay ``doc`` with it, its document and their edges."""
    from . import __version__

    p.created = p.created or datetime.now(timezone.utc).isoformat(timespec="seconds")
    units = _linked(p, matrix)
    _settle(p, matrix, ledger)
    epoch = _epoch(matrix, p.epoch["id"], p.epoch["name"], p.graph_id)
    nid = p.node_id or str(uuid.uuid4())
    links = {}
    for u in units:
        if u.graph_id != p.graph_id:  # an edge stays within its graph
            log.warning("%s: %s is in the graph %s, not linked", p.unit, u.name, u.graph_id)
        else:
            links[u.id] = AFTER if p.later or _later(epoch, u.epoch) else SAME_TIME
    before, after = _phases(p, epoch, matrix, doc)
    links.update(dict.fromkeys(before, AFTER))
    data = {"us": p.unit[len(_name(p.area, p.node_type, "")):], "area": p.area, "unita_tipo": p.node_type, "node_uuid": nid,
            "proposal": p.id, "part": p.part, "completes": [u["id"] for u in p.completes]}
    site = next((u.data["sito"] for u in units if u.data.get("sito")), None)
    if site:
        data["sito"] = site
    said = replace(p, **{k: _without_folders(getattr(p, k)) for k in ("name", "request", "method")},  # the overlay travels
                   objects=[_without_folders(n) for n in p.objects])
    data["d_interpretativa"] = said.name
    node = {"id": nid, "node_type": p.node_type, "name": p.unit, "data": data,
            "description": f"{said.name}: {textwrap.shorten(said.request or said.method, 300, placeholder=' ...')}"}
    paper = _document(said, epoch, {u.id: u.name for u in units})

    def edge(kind: str, source: str, target: str) -> dict:
        return {"id": str(uuid.uuid4()), "edge_type": kind, "source": source, "target": target}

    if doc is None:
        doc = {"header": {"format": "em.json", "version": "1.0", "schema_version": 2,
                          "generator": f"pyarchinit-photogrammetry blender-em {__version__}"}, "graphs": {}, "active_graph_id": p.graph_id}
    section = _section(doc, p.graph_id)
    section["nodes"] += [node, paper]
    section["edges"] += [edge(FIRST_EPOCH, nid, epoch.id), *(edge(kind, nid, x) for x, kind in links.items()),
                         *(edge(AFTER, x, nid) for x in after if x not in links), edge(DOCUMENTED, nid, paper["id"])]
    return node, doc


def withdraw(node_id: str, folders: Folders) -> None:
    """The accepted hypothesis ``node_id`` out of the overlay, with its edges and its document; the ledger keeps the
    proposal as discarded. Its form in PyArchInit, when there is one, stays."""
    ledger, base = Ledger(folders), Path(folders.base)
    with _LOCK:
        p = next((p for p in ledger.all() if p.node_id == node_id), None)
        found = False
        for path in dict.fromkeys([*([base / p.overlay] if p and p.overlay else []), *sorted(base.glob("*.recon.em.json")),
                                   *sorted((base / "EM").glob("*.recon.em.json"))]):
            doc = _read(path, check_graphs)
            if not any(n.get("id") == node_id for n in _rows(doc, "nodes")):
                continue
            found = True
            papers = {e.get("target") for e in _rows(doc, "edges") if e.get("edge_type") == DOCUMENTED and e.get("source") == node_id}
            papers -= {e.get("target") for e in _rows(doc, "edges") if e.get("source") != node_id}  # someone else's too
            gone = {node_id, *papers}
            for g in _sections(doc):
                g["nodes"] = [n for n in g.get("nodes") or [] if not (isinstance(n, dict) and n.get("id") in gone)]
                g["edges"] = [e for e in g.get("edges") or [] if not (isinstance(e, dict) and {e.get("source"), e.get("target")} & gone)]
            _write(path, doc)
            break
        if not found and (p is None or p.state != ACCEPTED):
            raise ReconError(t("Questa ipotesi non è tra quelle accettate", "This hypothesis is not among the accepted ones"))
        if p is not None:
            p.state = DISCARDED
            ledger._put(p)


__all__ = ["Proposal", "Ledger", "ReconError", "AmbiguousArea", "TYPES", "propose", "choose", "places", "next_name", "accept",
           "withdraw", "overlay_path"]
