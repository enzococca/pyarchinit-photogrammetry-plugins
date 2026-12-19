"""The Extended Matrix of the site as an em.json, read without s3dgraphy.

PyArchInit (*Extended Matrix > Esporta sito in em.json*), EMStudio and EMtools 1.6 write the matrix as an em.json: a
container ``{"header", "graphs": {id: graph}, "active_graph_id"}`` of one or more graphs (one per
saggio when PyArchInit splits the site), or the single graph of the files before the container
and of the snapshots of the live sync, ``{"header", "graph"}``. A graph is a flat list of nodes
``{id, node_type, name, description, data}`` and of edges ``{id, edge_type, source, target}``.

This module only reads it (:mod:`.build` writes one from the US forms of a PyArchInit database). The virtual units
of the reconstructions accepted in the program are in a file of their own beside it, ``<site>.recon.em.json``, of the
same format (:mod:`.recon` writes it): :func:`load` adds them to the matrix. It needs

* the stratigraphic units: their id (for PyArchInit the ``node_uuid`` of the US form), their name
  (``1.US12``, the composite label of PyArchInit; the name EMtools pairs a proxy object with) and
  the ``us``, ``area`` and ``unita_tipo`` PyArchInit writes into ``data``;
* the epoch of each unit (its ``has_first_epoch`` edge) with its colour, for the colours in Blender;
* the shift of the coordinates of the project (the ``geo_position`` node), when it has one;
* the relations between the units (``overlies``, ``cuts``, ``is_after``...), as :class:`Edge`.

:func:`match` pairs the proxies of the chunk (``chunk.meta["proxies"]``: name, us, area, tipo) with
the units: by the ``node_uuid`` of their US form when the program knows it, else by the fields of
the form, else by name; a unit goes to one proxy only, and what stays ambiguous is said.
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

# the stratigraphic node types of s3dgraphy (s3Dgraphy_node_datamodel.json, stratigraphic_nodes)
# that stand for a unit with a body; BR (continuity) and SE (event) have no proxy
UNIT_TYPES = frozenset({"US", "USVs", "USVn", "SF", "VSF", "RSF", "serSU", "serUSD", "serUSVn", "serUSVs",
                        "serVSF", "USD", "TSU", "UL", "USN", "USNt"})
FIRST_EPOCH = "has_first_epoch"
DOCUMENTED, CONTEMPORARY = "has_documentation", "has_same_time"
NOT_STUDIES = ("ShelfGraph", "DTCCorpus")  # the em_collection of the members that hold no units
# a composite label of PyArchInit (area.unita_tipo + us) or a bare one (US12, USVs101)
_NAME = re.compile(r"^(?:(?P<area>[^.]*)\.)?(?P<tipo>[A-Za-z]+)_?(?P<us>[0-9][^\s]*)$")

META = "blender_em"  # chunk.meta: the em.json linked and the EM project of the chunk


class EmJsonError(ValueError):
    """A file that is not an em.json this plugin can read, worded for the user."""


@dataclass
class Epoch:
    id: str
    name: str
    start: float | None = None
    end: float | None = None
    color: str | None = None
    graphs: tuple[str, ...] = ()  # the graphs that have it: a site split per saggio repeats its epochs
    phase: tuple[str, str] | None = None  # the period and the phase of PyArchInit, when the epoch comes from them


@dataclass
class Edge:
    """A relation between two units of the matrix (``overlies``, ``cuts``, ``is_after``...)."""

    id: str
    edge_type: str
    source: str
    target: str
    graph_id: str = ""


@dataclass
class Unit:
    """A stratigraphic unit of the matrix."""

    id: str
    name: str
    node_type: str
    description: str = ""
    data: dict = field(default_factory=dict)
    graph_id: str = ""
    epoch: Epoch | None = None

    @property
    def us(self) -> str:
        value = self.data.get("us")
        return str(value).strip() if value not in (None, "") else (_parsed(self.name).get("us") or "")

    @property
    def area(self) -> str:
        value = self.data.get("area")
        return str(value).strip() if value not in (None, "") else (_parsed(self.name).get("area") or "")

    @property
    def tipo(self) -> str:
        """The ``unita_tipo`` of the US form (USM, USR...), else the node type of the matrix."""
        value = self.data.get("unita_tipo")
        if value not in (None, ""):
            return str(value).strip()
        return _parsed(self.name).get("tipo") or self.node_type

    @property
    def node_uuid(self) -> str:
        return str(self.data.get("node_uuid") or self.id)

    @property
    def color(self) -> str | None:
        return self.epoch.color if self.epoch is not None else None


@dataclass
class Matrix:
    """What the plugin reads of an em.json."""

    path: Path | None
    graph_id: str
    name: str
    code: str | None
    units: list[Unit]
    epochs: list[Epoch]
    shift: tuple[float, float, float] | None = None  # the shift of geo_position, when not zero
    epsg: str | None = None
    graphs: list[str] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)  # the relations between units
    aliases: dict[str, str] = field(default_factory=dict)  # units of the overlay that the em.json has too: id there -> id here
    documents: dict[str, dict] = field(default_factory=dict)  # the document node of a unit, by the id of the unit
    overlay: dict[str, dict] = field(default_factory=dict)  # the data of every unit of the overlay, by its id there

    def unit(self, node_id: str) -> Unit | None:
        return next((u for u in self.units if u.id == node_id or u.node_uuid == node_id), None)

    def named(self, name: str) -> Unit | None:
        return next((u for u in self.units if u.name == name), None)


VIRTUAL = frozenset({"USVS", "USVN", "VSF", "SERUSVS", "SERUSVN", "SERVSF"})  # the types of the hypotheses, in capitals


def is_hypothesis(unit: Unit) -> bool:
    """Whether a unit of the matrix was reconstructed, not dug: by its type, by its attribute, or because it was accepted here."""
    return bool({unit.tipo.upper(), unit.node_type.upper()} & VIRTUAL) or unit.data.get("virtual") in (True, "true", "True", "1") or \
        bool(unit.data.get("recon"))


def _parsed(name: str) -> dict:
    m = _NAME.match(str(name or "").strip())
    return m.groupdict() if m else {}


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _phase(epoch_id: str, data: dict) -> tuple[str, str] | None:
    """The period and the phase an epoch was made of: as :mod:`.build` writes them into its data, else as PyArchInit
    writes them into its id (``epoch_<period>_<phase>``, ``epoch::<site>::<period>::<phase>``)."""
    if data.get("periodo") not in (None, ""):
        return str(data["periodo"]).strip(), str(data.get("fase") if data.get("fase") is not None else "").strip()
    found = re.fullmatch(r"epoch_([^_]+)_([^_]*)", epoch_id) or re.fullmatch(r"epoch::.*::([^:]+)::([^:]*)", epoch_id)
    return (found[1].strip(), found[2].strip()) if found else None


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):  # a name in several languages
        return str(value.get("default") or next(iter(value.values()), "") or "")
    return str(value)


def graph_sections(doc: dict) -> tuple[dict[str, dict], str]:
    """The graphs of an em.json document and the id of the active one: a container
    (``graphs``), the single ``graph`` of the files before it, or a live-sync snapshot
    (``{"doc": ...}``)."""
    if isinstance(doc, dict) and isinstance(doc.get("doc"), dict):  # a snapshot of the sync
        doc = doc["doc"]
    if not isinstance(doc, dict):
        raise EmJsonError("not an em.json document")
    header = doc.get("header") or {}
    if header and header.get("format") not in (None, "em.json"):
        raise EmJsonError(f"not an em.json document (format {header.get('format')!r})")
    if isinstance(doc.get("graphs"), dict):
        graphs = {str(k): v for k, v in doc["graphs"].items() if isinstance(v, dict)}
        active = str(doc.get("active_graph_id") or next(iter(graphs), ""))
    elif isinstance(doc.get("graph"), dict):
        g = doc["graph"]
        graphs = {str(g.get("graph_id") or "graph"): g}
        active = next(iter(graphs))
    else:
        raise EmJsonError("an em.json without graphs")
    # the shelf (the library of assets) and the documentation corpus are members of the container
    # that are not a matrix, told by their marker, never by their id
    graphs = {k: v for k, v in graphs.items() if (v.get("data") or {}).get("em_collection") not in NOT_STUDIES}
    if not graphs:
        raise EmJsonError("an em.json without graphs")
    if active not in graphs:
        active = next(iter(graphs))
    return graphs, active


def read(doc: dict, path: Path | None = None) -> Matrix:
    """The units, epochs and shift of an em.json document (already parsed)."""
    graphs, active = graph_sections(doc)
    units, epochs, shift, epsg, edges, documents = [], {}, None, None, [], {}
    for graph_id, g in graphs.items():
        nodes = [n for n in g.get("nodes") or [] if isinstance(n, dict) and n.get("id") is not None]
        by_id = {str(n["id"]): n for n in nodes}
        local_epochs = {}
        for n in nodes:
            if n.get("node_type") == "EpochNode":
                data = n.get("data") or {}
                local_epochs[str(n["id"])] = Epoch(str(n["id"]), _text(n.get("name")), _number(data.get("start_time")),
                                                   _number(data.get("end_time")),
                                                   data.get("color") or data.get("fill_color"),
                                                   (*(epochs[str(n["id"])].graphs if str(n["id"]) in epochs else ()), graph_id),
                                                   _phase(str(n["id"]), data))
            elif n.get("node_type") == "geo_position" and graph_id == active:
                data = n.get("data") or {}
                xyz = tuple(_number(data.get(k)) or 0.0 for k in ("shift_x", "shift_y", "shift_z"))
                if any(xyz):
                    shift = xyz
                if data.get("epsg") not in (None, "", "NotSet", 0, "0"):
                    epsg = str(data.get("epsg"))
        epochs.update(local_epochs)
        first = {}
        for e in g.get("edges") or []:
            if isinstance(e, dict) and e.get("edge_type") == FIRST_EPOCH and str(e.get("target")) in local_epochs:
                first.setdefault(str(e.get("source")), local_epochs[str(e.get("target"))])
        for nid, n in by_id.items():
            if n.get("node_type") in UNIT_TYPES:
                units.append(Unit(nid, _text(n.get("name")) or nid, str(n["node_type"]), _text(n.get("description")),
                                  dict(n.get("data") or {}), graph_id, first.get(nid)))
        here = {nid for nid, n in by_id.items() if n.get("node_type") in UNIT_TYPES}
        for k, e in enumerate(g.get("edges") or []):
            if isinstance(e, dict) and e.get("edge_type") == DOCUMENTED and str(e.get("source")) in here and str(e.get("target")) in by_id:
                documents.setdefault(str(e["source"]), by_id[str(e["target"])])
            if isinstance(e, dict) and str(e.get("source")) in here and str(e.get("target")) in here:
                edges.append(Edge(str(e.get("id") or f"{graph_id}:{k}"), str(e.get("edge_type") or ""),
                                  str(e["source"]), str(e["target"]), graph_id))
    g = graphs[active]
    code = g.get("code") or None
    return Matrix(path, active, _text(g.get("name")) or active, str(code) if code else None, units,
                  list(epochs.values()), shift, epsg, list(graphs), edges, documents=documents)


def load(path: str | Path) -> Matrix:
    """The em.json at ``path`` (see :func:`read`), with the virtual units of the overlay beside it: their ``data`` has
    ``recon`` True. One that the em.json has by now, by its ``node_uuid`` or by its name, is only there once, as the
    em.json has it, with what only the overlay says of it: the relations of time that the em.json does not decide, its
    epoch when it has none, its document. An overlay that cannot be read never stops the matrix."""
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EmJsonError(f"{path.name}: {exc}") from exc
    graphs, active = graph_sections(doc)
    aliases, data = {}, {}
    if not path.name.lower().endswith(OVERLAY):
        overlay, added = overlay_path(path), None
        try:
            added = read_or_set_aside(overlay, check_overlay)
        except OSError as exc:
            log.warning("%s not read: %s", overlay.name, exc)
        if added is not None:
            aliases, data = _merge(graphs, active, graph_sections(added)[0], overlay.name)
    matrix = read(doc, path.resolve())
    matrix.aliases, matrix.overlay = aliases, data
    return matrix


# -- the em.json linked to a chunk --------------------------------------------------------------------

def linked(chunk) -> dict:
    """What the chunk keeps of its EM project: ``emjson``, ``root`` and their paths relative to the project."""
    return dict((chunk.meta or {}).get(META) or {}) if chunk is not None else {}


def linked_path(chunk, stored: dict, key: str) -> Path | None:
    """A path kept for the chunk: as written, else relative to the project (a project moved with its
    EM project)."""
    value = stored.get(key)
    if not value:
        return None
    path = Path(value)
    if path.exists():
        return path
    doc = getattr(chunk, "document", None)
    rel = stored.get(key + "_rel")
    if rel and doc is not None and getattr(doc, "path", None):
        other = (Path(doc.path).parent / rel).resolve()
        if other.exists():
            return other
    return path


# -- the overlay of the reconstructions --------------------------------------------------------------

OVERLAY = ".recon.em.json"


def overlay_path(emjson_path: str | Path) -> Path:
    """The file of the virtual units beside an em.json (beside the file itself, when the path is a link to it):
    ``<site>.recon.em.json``, with the site as PyArchInit writes it in the names of its files, so that its em.json
    (``Scavo_archeologico.em.json``) and the one built here (``Scavo archeologico.ppg.em.json``) have the same."""
    path = Path(emjson_path).resolve()
    stem = re.sub(r"(\.em\.json|\.emj|\.json)$", "", path.name, flags=re.IGNORECASE)
    stem = unicodedata.normalize("NFC", re.sub(r"(\.ppg|\.recon)$", "", stem, flags=re.IGNORECASE))
    stem = re.sub(r"_+", "_", re.sub(r"[^\w\-.]+", "_", stem)).strip("_.")
    return path.with_name((stem or "sito") + OVERLAY)


def stamp(emjson_path: str | Path) -> tuple[int, int]:
    """The times of the em.json and of its overlay (0: not there): the matrix is another when they change."""
    def when(path: Path) -> int:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0
    return when(Path(emjson_path)), when(overlay_path(emjson_path))


def check_overlay(doc) -> None:
    """Raises when ``doc`` is no em.json document with nodes, edges and data of the shape :mod:`.recon` writes."""
    def rows(g: dict, key: str, *texts: str) -> list[dict]:
        found = g.get(key) or []
        if not isinstance(found, list) or not all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in texts) for x in found):
            raise EmJsonError(f"{key} of an unexpected shape")
        return found

    for g in graph_sections(doc)[0].values():
        rows(g, "edges", "edge_type", "source", "target")
        for n in rows(g, "nodes", "id", "node_type"):
            data = n.get("data") or {}
            if not isinstance(data, dict) or not isinstance(data.get("epoch") or {}, dict) or not all(
                    isinstance(refs, list) and all(isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("name"), str) for x in refs)
                    for refs in (data.get("completes") or [], data.get("rests_on") or [])):
                raise EmJsonError(f"the data of {n['id']} of an unexpected shape")


def read_or_set_aside(path: Path, check: Callable) -> dict | None:
    """The JSON document at ``path``, None when there is none. A damaged one - ``check(doc)`` raises - is renamed
    ``<name>.damaged-<time>``, said in the log, and counts as none. ``OSError`` when the file cannot be read or renamed."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
        check(doc)
        return doc
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        name = base = f"{path.name}.damaged-{datetime.now():%Y%m%d-%H%M%S}"
        n = 1
        while path.with_name(name).exists():
            n += 1
            name = f"{base}-{n}"
        os.replace(path, path.with_name(name))
        log.warning("%s is damaged (%s): kept as %s", path.name, exc, name)
        return None


def _site_of(graph_id: str) -> str:
    """The site of a graph as PyArchInit calls it: ``site``, or ``site|saggio``."""
    return graph_id.split("|")[0].strip()


def _named(data: dict) -> list[dict]:
    """The units a hypothesis completes or rests on, ``{"id", "name"}``."""
    return [*(data.get("completes") or []), *(data.get("rests_on") or [])]


def _merge(graphs: dict[str, dict], active: str, added: dict[str, dict], name: str) -> tuple[dict[str, str], dict[str, dict]]:
    """The units of the overlay ``added``, and their edges, into the ``graphs`` of an em.json just read. Returns the ids
    of the units of the overlay that the em.json has by now, with the id they have there, and the data of all of them."""
    from .build import LATER, SAME_TIME  # it reads this module

    def rows(g: dict, key: str) -> list[dict]:
        return [x for x in g.get(key) or [] if isinstance(x, dict)]

    there = {gid: {str(n["id"]): n for n in rows(g, "nodes") if n.get("id") is not None} for gid, g in graphs.items()}
    where, uuids, names, sites, called = {}, {}, {}, set(), set()  # the sites as the units say them, and as the graphs are called
    for gid, nodes in there.items():
        for nid, n in nodes.items():
            if n.get("node_type") in UNIT_TYPES:
                data = n.get("data") or {}
                where[nid] = gid
                uuids[str(data.get("node_uuid") or nid)] = nid
                names.setdefault(_text(n.get("name")).casefold(), nid)
                sites.add(str(data.get("sito") or "").strip())
                called.add(_site_of(gid))
    sites.discard("")

    everyone = {n["id"]: n.get("data") or {} for g in added.values() for n in rows(g, "nodes") if n["node_type"] in UNIT_TYPES}

    def of_here(nid: str) -> bool:
        """Whether the em.json has a unit that the hypothesis ``nid`` names, also through another hypothesis."""
        seen, todo = set(), [nid]
        while todo:
            x = todo.pop()
            if x in uuids or x in where:
                return True
            if x not in seen:
                seen.add(x)
                todo += [c["id"] for c in _named(everyone.get(x) or {})]
        return False

    # the units: in the em.json by now, or still of the overlay only
    alias, own, all_data, left_out = {}, {}, {}, set()  # own: id -> (its graph in the overlay, node)
    papers, same_unit = {}, set()  # the documents; the units of the alias that are the same by their id
    for gid, g in added.items():
        for n in rows(g, "nodes"):
            nid, data = n["id"], n.get("data") or {}
            if n["node_type"] not in UNIT_TYPES:
                papers[nid] = n
                continue
            said = str(data.get("sito") or "").strip()
            if called and (said not in (sites or called) if said else _site_of(gid) not in sites | called) and not of_here(nid):
                log.warning("%s: %s is of another site, left out", name, _text(n.get("name")))
                left_out.add(nid)
                continue
            all_data[nid] = data
            same = uuids.get(str(data.get("node_uuid") or nid)) or uuids.get(nid) or (nid if nid in where else None)
            if same is not None:
                same_unit.add(nid)
            elif (same := names.get(_text(n.get("name")).casefold())) is not None:
                log.warning("%s: the em.json has another unit called %s (%s): that of the reconstruction (%s) is not shown", name,
                            _text(n.get("name")), same, nid)
            if same is not None:
                alias[nid] = same
            else:
                own[nid] = (gid, n)

    def there_is(nid: str, hypotheses: Iterable[str]) -> str:
        """The id in the em.json of the node ``nid`` of an edge; by the name those ``hypotheses`` have for it, when the ids changed."""
        if (found := alias.get(nid) or uuids.get(nid)) or nid in where:
            return found or nid
        known = (c["name"] for h in hypotheses for c in _named(all_data.get(h) or {}) if c["id"] == nid)
        return next((names[k] for name in known if (k := name.casefold()) in names), nid)

    links, near = [], {nid: [] for nid in own}
    for g in added.values():
        for e in rows(g, "edges"):
            ends = {e["source"], e["target"]}
            # between units of the em.json it is said of the hypotheses that are there, not of who has only their name
            if not ends & left_out and (ends & {*own} or (ends & same_unit and not ends & ({*alias} - same_unit))):
                a, b = (x if x in own else there_is(x, (e["source"], e["target"])) for x in (e["source"], e["target"]))
                links.append((e, a, b))
                for x, other in ((a, b), (b, a)):
                    if x in near:
                        near[x].append(other)

    # the graph of each: where the units it speaks of are, as PyArchInit splits a site by saggio, and joins it again
    homes: dict[str, str] = {}
    left = [*own]
    while left:
        known = {nid: found for nid in left if (found := [k for x in near[nid] if (k := where.get(x) or homes.get(x))])}
        for nid, found in (known or {left[0]: []}).items():
            homes[nid] = max(graphs, key=lambda k: (found.count(k), k == own[nid][0], sum(x in there[k] for x in near[nid]), k == active))
        left = [nid for nid in left if nid not in homes]
    for nid, home in homes.items():
        n = own[nid][1]
        graphs[home]["nodes"] = [*(graphs[home].get("nodes") or []), {**n, "data": {**all_data[nid], "recon": True}}]

    earlier, same_time = {}, {}  # what the em.json says of the order of its units, and then also what is added

    def in_time(e: dict) -> None:
        a, b, kind = str(e.get("source")), str(e.get("target")), e.get("edge_type")
        if kind in LATER:
            earlier.setdefault(a, []).append(b)
        elif kind == CONTEMPORARY or kind in SAME_TIME:
            same_time.setdefault(a, []).append(b)
            same_time.setdefault(b, []).append(a)

    def reaches(a: str, b: str, back: bool) -> bool:
        """Whether ``b`` is before ``a``; without ``back``, or of its time."""
        seen, todo = set(), [(a, False)]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo += [(y, True) for y in earlier.get(x[0], ())] + [(y, x[1]) for y in same_time.get(x[0], ())]
        return (b, True) in seen or (not back and (b, False) in seen)

    def decided(e: dict, a: str, b: str, home: str | None) -> bool:
        """Whether the em.json has the last word on an edge of a unit that it has: it says the same, or the contrary."""
        kind = e["edge_type"]
        if kind == FIRST_EPOCH:
            return any(x.get("edge_type") == kind and str(x.get("source")) == a for x in rows(graphs.get(home) or {}, "edges"))
        if kind == CONTEMPORARY:
            return reaches(a, b, True) or reaches(b, a, True) or any(
                x.get("edge_type") == kind and {str(x.get("source")), str(x.get("target"))} == {a, b} for g in graphs.values() for x in rows(g, "edges"))
        return kind in LATER and (b in earlier.get(a, ()) or reaches(b, a, False))

    for g in graphs.values():
        for e in rows(g, "edges"):
            in_time(e)
    for e, a, b in sorted(links, key=lambda link: not {*link[1:]} & {*own}):  # those of the units of the overlay only, first
        home = homes.get(a) or where.get(a)
        if home and b in papers:
            graphs[home]["nodes"] = [*(graphs[home].get("nodes") or []), papers[b]]
            there[home][b] = papers.pop(b)
        if not {a, b} & {*own} and decided(e, a, b, home):
            continue
        if e["edge_type"] == FIRST_EPOCH and home and b not in there[home]:  # the ids of the epochs are of who wrote the em.json
            epoch = _text((all_data.get(e["source"], {}).get("epoch") or {}).get("name")).strip().casefold()
            b = next((i for i, n in there[home].items() if epoch and n.get("node_type") == "EpochNode" and
                      _text(n.get("name")).strip().casefold() == epoch), b)
        if home and all(x in there[home] or homes.get(x) == home for x in (a, b)):
            graphs[home]["edges"] = [*(graphs[home].get("edges") or []), {**e, "source": a, "target": b}]
            in_time({**e, "source": a, "target": b})
        else:
            log.warning("%s: %s from %s to %s left out, the em.json has no such node now, or in another graph", name, e["edge_type"], a, b)
    return alias, all_data


@dataclass
class Match:
    """A proxy of the chunk and the unit of the matrix it stands for (None: not in the matrix)."""

    entry: dict
    unit: Unit | None
    how: str  # "node_uuid", "form", "name", "" when not found
    problem: str = ""
    warning: str = ""  # the node_uuid of its form is shared by another form of the database: not used

    @property
    def name(self) -> str:
        """The name of the proxy in the EM project: the unit's, else the one the program gave it."""
        return self.unit.name if self.unit is not None else str(self.entry.get("name") or "")


def _same(a, b) -> bool:
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def match(entries: list[dict], matrix: Matrix | None, node_uuids: dict | None = None) -> list[Match]:
    """The proxies of the chunk paired with the units of ``matrix``. ``node_uuids``: the ``node_uuid``
    of the US form of each proxy (``{(area, tipo, us): uuid}``), when a PyArchInit database is at
    hand; a uuid two forms share is not used (``Match.warning`` names them) and the pairing goes on by the
    forms. A unit is claimed by one proxy at most; two candidates for one proxy are a problem, said, not a
    guess."""
    out = [Match(e, None, "") for e in entries]
    if matrix is None:
        return out
    claimed: set[str] = set()

    def claim(m: Match, candidates: list[Unit], how: str) -> bool:
        free = [u for u in candidates if u.id not in claimed]
        if len(free) == 1:
            m.unit, m.how = free[0], how
            claimed.add(free[0].id)
            return True
        if len(free) > 1:
            m.problem = ", ".join(sorted(u.name for u in free))
        return False

    shared: dict[str, list] = {}
    for form, uid in (node_uuids or {}).items():
        if uid:
            shared.setdefault(str(uid), []).append(form)
    for m in out:  # 1. the node_uuid of the US form, when no other form of the database has it
        e = m.entry
        uid = (node_uuids or {}).get((str(e.get("area") or ""), str(e.get("tipo") or "US"), str(e.get("us") or "")))
        if uid and len(shared.get(str(uid), ())) > 1:
            m.warning = "node_uuid {0}: {1}".format(uid, ", ".join(
                f"{a}.{t}{u}" if a else f"{t}{u}" for a, t, u in sorted(shared[str(uid)])))
            continue
        if uid:
            claim(m, [u for u in matrix.units if uid in (u.id, u.node_uuid)], "node_uuid")
    for m in out:  # 2. the fields of the form
        if m.unit is not None or not m.entry.get("us"):
            continue
        e = m.entry
        found = [u for u in matrix.units if u.data.get("us") not in (None, "") and _same(u.us, e.get("us"))
                 and _same(u.tipo, e.get("tipo") or "US")
                 and (not e.get("area") or not u.area or _same(u.area, e.get("area")))]
        claim(m, found, "form")
    for m in out:  # 3. the name
        if m.unit is not None or m.problem:
            continue
        e = m.entry
        bare = f"{e.get('tipo') or 'US'}{e.get('us') or ''}" if e.get("us") else str(e.get("name") or "")
        names = {bare, str(e.get("name") or "")} | ({f"{e['area']}.{bare}"} if e.get("area") else set())
        found = [u for u in matrix.units if u.name in names]
        if not found:
            found = [u for u in matrix.units if u.name.endswith("." + bare)]
        claim(m, found, "name")
    return out


__all__ = ["Edge", "Epoch", "Unit", "Matrix", "Match", "EmJsonError", "UNIT_TYPES", "read", "load", "match",
           "VIRTUAL", "is_hypothesis", "META", "linked", "linked_path", "graph_sections",
           "overlay_path", "stamp", "check_overlay", "read_or_set_aside"]
