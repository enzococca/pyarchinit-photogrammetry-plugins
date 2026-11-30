"""The em.json of a site built from the US forms of the PyArchInit database the program is connected to.

PyArchInit writes the Extended Matrix of a site with *Extended Matrix > Esporta sito in em.json*; this module
writes the same subset of it the plugin reads (:mod:`.emjson`) and EMtools shows, without leaving the program:

* a **unit** per US form (``us_table``): the node id is the ``node_uuid`` of the form (else
  ``<site>_<us>_<unita_tipo>``, as PyArchInit), the name the composite label ``<area>.<unita_tipo><us>``, the
  node type the kind of unit when the Extended Matrix has it (``US`` otherwise), the stratigraphic description
  as its description, and ``us``, ``area``, ``unita_tipo``, ``sito``, ``node_uuid`` and the periods in ``data``;
* an **epoch** per period and phase (``periodizzazione_table``, and those the forms name): id
  ``epoch_<periodo>_<fase>``, named by ``datazione_estesa``, else ``descrizione``, else period and phase (two
  periods of one label told apart by period and phase, as PyArchInit does), with its dates and a colour;
  ``has_first_epoch`` from each unit to its first period, ``survive_in_epoch`` to the later ones up to its
  last period;
* the **relations** of the forms (``rapporti``) as the edges of the Extended Matrix, by the program's own
  table (:data:`pyarchinit_photogrammetry.archaeo.stratigraphy.RELATION_EDGES`): ``Copre``/``Coperto da`` ->
  ``overlies``, ``Taglia``/``Tagliato da`` -> ``cuts``, ``Riempie``/``Riempito da`` -> ``fills``, ``Si
  appoggia a``/``Gli si appoggia`` -> ``abuts``, ``>``/``<`` -> ``is_after``, ``Uguale a`` -> ``equals``, ``Si
  lega a`` -> ``bonded_to`` (and their English and German words). Each fact is one edge, said from the later
  unit: ``Coperto da 1`` in the form of US 2 is the edge ``Copre 2`` of US 1 already has.

What cannot become an edge is reported, never guessed: a unit of another site or of an area left out, a unit
with no form, a relation the table does not know. A number two forms share (US 2 and USM 2 of one area) is resolved
as PyArchInit's exporter does - the type written in the relation, else the first form - and said; a relation
without its area looks in the other areas when its own has no such unit, as PyArchInit; a form written twice keeps
the first, with the relations of both; a ``node_uuid`` copied into a second form stays with the first.
Cycles of the time order (``A`` later than ``B`` later than ``A``, or a unit later than one it equals) are
reported and the edges written as declared: the matrix is the archaeologist's to correct.
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .emjson import FIRST_EPOCH, UNIT_TYPES
from .texts import t

SURVIVE = "survive_in_epoch"
# the edges that put the start later than the end; equals and bonded_to make two units one moment
LATER = frozenset({"is_after", "overlies", "cuts", "fills", "abuts"})
SAME_TIME = frozenset({"equals", "bonded_to"})
PARADATA = frozenset({">>", "<<"})
# node types of the matrix written as they are (an event, a continuity), beside the units with a body
OTHER_TYPES = frozenset({"SE", "BR"})
# the paradata a US form of PyArchInit can be (graph_projector._PARADATA_UNITA_TIPO): not units
NOT_UNITS = frozenset({"DOC", "COMBINAR", "EXTRACTOR", "PROPERTY"})
# the colours of the epochs, in time order (EMtools keeps its own once the matrix is in it)
EPOCH_COLOURS = ["#C8553D", "#2A9D8F", "#E9C46A", "#3D5A80", "#F4A261", "#8E7DBE", "#6A994E", "#BC4749",
                 "#4D908E", "#F28482"]
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class BuildError(ValueError):
    """Nothing to build (a site without forms), worded for the user."""


@dataclass
class BuildReport:
    site: str
    units: int = 0
    edges: int = 0
    epochs: int = 0
    isolated: list[str] = field(default_factory=list)  # units without a relation (kept)
    no_period: list[str] = field(default_factory=list)  # units without a period (kept, without an epoch)
    outside: list[str] = field(default_factory=list)  # relations to another site or an area left out
    missing: list[str] = field(default_factory=list)  # relations to a unit with no form
    chosen: list[str] = field(default_factory=list)  # relations two forms could mean: the first taken, as PyArchInit
    unknown: list[str] = field(default_factory=list)  # relations the table does not know
    duplicates: list[str] = field(default_factory=list)  # two forms of one unit (the first kept, relations merged)
    shared_uuid: list[str] = field(default_factory=list)  # a node_uuid of two forms (the second given a node id)
    cycles: list[list[str]] = field(default_factory=list)  # units in a loop of the time order

    def problems(self) -> list[str]:
        """The lines of what did not become an edge, or contradicts the time order."""
        out = []
        for key, it, en in (("outside", "fuori dal sito o dall'area", "outside the site or the area"),
                            ("missing", "unità senza scheda", "unit without a form"),
                            ("chosen", "più schede possibili, presa la prima come PyArchInit",
                             "several forms possible, the first taken as PyArchInit does"),
                            ("unknown", "rapporto sconosciuto", "unknown relation"),
                            ("duplicates", "scheda doppia, tenuta la prima con i rapporti di tutte e due",
                             "form twice, the first kept with the relations of both"),
                            ("shared_uuid", "node_uuid di un'altra scheda, non usato",
                             "node_uuid of another form, not used")):
            out += [f"{item}: {t(it, en)}" for item in getattr(self, key)]
        out += [t("Ciclo: {0}", "Cycle: {0}").format(" > ".join(c + c[:1] if len(c) > 1 else c)) for c in self.cycles]
        return out


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _key(value) -> str:
    """A period or phase as a key: ``1`` for ``1``, ``1.0`` and `` 1 ``; the text otherwise."""
    text = _text(value)
    try:
        number = float(text)
    except ValueError:
        return text
    return str(int(number)) if number.is_integer() else text


def _order(key: str):
    try:
        return (0, float(key), "")
    except ValueError:
        return (1, 0.0, key)


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def relations(raw) -> list[list[str]]:
    """The ``rapporti`` of a form as ``[relation, us, area, sito, unita_tipo]`` (the last three may be
    empty): the list PyArchInit stores, or plain text such as ``copre 3; tagliato da 7``."""
    if raw is None or not str(raw).strip():
        return []
    try:
        data = ast.literal_eval(str(raw))
    except (ValueError, SyntaxError):
        data = None
    if not isinstance(data, (list, tuple)):
        from pyarchinit_photogrammetry.pyarchinit.bridge import parse_relationships

        data = parse_relationships(str(raw))
    out = []
    for item in data:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            out.append(([_text(x) for x in item] + [""] * 5)[:5])
    return out


def _name(area: str, tipo: str, us: str) -> str:
    bare = us[len(tipo):].lstrip("_") if tipo and us.upper().startswith(tipo.upper()) and us[len(tipo):] else us
    return f"{area}.{tipo}{bare}" if area else f"{tipo}{bare}"


def default_name(site: str) -> str:
    """The file name of the em.json of ``site`` built here: ``<site>.ppg.em.json``, never the name PyArchInit's
    export (``<site>.em.json``) or EMtools give theirs."""
    return (_UNSAFE.sub("_", _text(site)).strip(" .") or "site") + ".ppg.em.json"


def _phase_of(periods):
    """``(periodo, "") -> (periodo, fase)`` for the periods of the database that have exactly one phase."""
    phases: dict[str, set] = {}
    for p in periods or []:
        per = _key(p.get("periodo"))
        if per:
            phases.setdefault(per, set()).add(_key(p.get("fase")))

    def resolve(key):
        if key[0] and not key[1] and len(phases.get(key[0], ())) == 1:
            return (key[0], next(iter(phases[key[0]])))
        return key

    return resolve


def _epochs(periods, used) -> dict[tuple[str, str], dict]:
    """``{(periodo, fase): epoch node}``: the periods of the site and those the forms name, named as
    PyArchInit names them."""
    info = {}
    for p in periods or []:
        key = (_key(p.get("periodo")), _key(p.get("fase")))
        if key[0]:
            info.setdefault(key, p)
    for key in used:
        info.setdefault(key, {})
    keys = sorted(info, key=lambda k: (_order(k[0]), _order(k[1])))

    def label(key):
        p = info[key]
        text = _text(p.get("datazione_estesa")) or _text(p.get("descrizione"))
        if text:
            return text
        return (t("Periodo {0} fase {1}", "Period {0} phase {1}") if key[1] else t("Periodo {0}", "Period {0}")).format(*key)

    labels = {k: label(k) for k in keys}
    out = {}
    for n, key in enumerate(keys):
        name = labels[key]
        if list(labels.values()).count(name) > 1:
            name = f"{name} " + t("(periodo {0}, fase {1})", "(period {0}, phase {1})").format(*key)
        p = info[key]
        data = {"periodo": key[0], "fase": key[1], "color": EPOCH_COLOURS[n % len(EPOCH_COLOURS)]}
        for src, dst in (("cron_iniziale", "start_time"), ("cron_finale", "end_time")):
            if _number(p.get(src)) is not None:
                data[dst] = _number(p.get(src))
        out[key] = {"id": f"epoch_{key[0]}_{key[1]}", "node_type": "EpochNode", "name": name,
                    "description": _text(p.get("descrizione")), "data": data}
    return out


def _cycles(units: list[str], later: list[tuple[str, str]], same: list[tuple[str, str]]) -> list[list[str]]:
    """The loops of the time order: ``later`` holds ``(later unit, earlier unit)``, ``same`` the units of one
    moment. Each loop as its units, from the first by name, in the order of a path through them."""
    parent = {u: u for u in units}

    def find(u):
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u

    for a, b in same:
        parent[find(a)] = find(b)
    graph: dict[str, set] = {}
    loops = []
    selfloop = set()
    for a, b in later:
        ra, rb = find(a), find(b)
        if ra == rb:
            selfloop.add(ra)
        else:
            graph.setdefault(ra, set()).add(rb)
    # strongly connected classes (Tarjan, without recursion)
    index, low, on, stack, comps, counter = {}, {}, set(), [], [], [0]
    for start in sorted({find(u) for u in units}):
        if start in index:
            continue
        work = [(start, iter(sorted(graph.get(start, ()))))]
        index[start] = low[start] = counter[0]
        counter[0] += 1
        stack.append(start)
        on.add(start)
        while work:
            node, it = work[-1]
            nxt = next(it, None)
            if nxt is not None:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]
                    counter[0] += 1
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(sorted(graph.get(nxt, ())))))
                elif nxt in on:
                    low[node] = min(low[node], index[nxt])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                comps.append(comp)
    members: dict[str, list] = {}
    for u in units:
        members.setdefault(find(u), []).append(u)
    for comp in comps:
        if len(comp) == 1 and comp[0] not in selfloop:
            continue
        if len(comp) == 1:
            loops.append(sorted(members[comp[0]]))
            continue
        # a path through the classes from the first by name, back to it
        inside = set(comp)
        first = min(comp, key=lambda r: min(members[r]))
        path, seen, node = [first], {first}, first
        while True:
            step = sorted(n for n in graph.get(node, ()) if n in inside and n not in seen)
            if not step:
                break
            node = step[0]
            path.append(node)
            seen.add(node)
        rest = sorted(inside - seen, key=lambda r: min(members[r]))
        loops.append([u for r in path + rest for u in sorted(members[r])])
    return sorted(loops)


def from_rows(rows, site: str, periods=None, areas=None) -> tuple[dict, BuildReport]:
    """The em.json document (a container of one graph, ``site``) of the US forms ``rows`` (``us_table`` rows
    as dicts) of ``site``; ``periods``: the rows of ``periodizzazione_table`` of the site; ``areas``: the areas
    to keep (all when None). Returns the document and what was done."""
    from pyarchinit_photogrammetry.archaeo.stratigraphy import RELATION_EDGES

    site = _text(site)
    keep_areas = {_text(a) for a in areas} if areas else None
    report = BuildReport(site)
    units: dict[tuple[str, str, str], dict] = {}  # (area, tipo, us) -> node
    forms: dict[tuple[str, str, str], dict] = {}
    taken: set[str] = set()  # the node ids given
    uuids: dict[str, str] = {}  # node_uuid -> the name of the form that keeps it
    site_rows = [r for r in rows or [] if _text(r.get("sito")) in ("", site)]
    database_ids = {_text(r.get("node_uuid")) for r in site_rows if _text(r.get("node_uuid"))}
    for row in site_rows:
        area, tipo, us = _text(row.get("area")), _text(row.get("unita_tipo")) or "US", _text(row.get("us"))
        if not us or tipo.upper() in NOT_UNITS or (keep_areas is not None and area not in keep_areas):
            continue
        key = (area, tipo, us)
        name = _name(area, tipo, us)
        if key in units:
            if name not in report.duplicates:
                report.duplicates.append(name)
            forms[key].append(row)  # its relations are merged into the unit kept
            continue
        node_uuid = _text(row.get("node_uuid"))
        if node_uuid and node_uuid in uuids:  # copied into a second form: that one is not the node of the uuid
            report.shared_uuid.append(f"{name} ({node_uuid}, " + t("di", "of") + f" {uuids[node_uuid]})")
            node_uuid = ""
        if node_uuid:
            uuids[node_uuid] = name
            uid = node_uuid
        else:  # the id PyArchInit gives a form without node_uuid, never one of the database's or one given
            uid = base = f"{site}_{us}_{tipo}" if f"{site}_{us}_{tipo}" not in taken else f"{site}_{area}_{us}_{tipo}"
            n = 1
            while uid in taken or uid in database_ids:
                n += 1
                uid = f"{base}_{n}"
        taken.add(uid)
        node_type = tipo if tipo in UNIT_TYPES or tipo in OTHER_TYPES else "US"
        data = {"us": us, "area": area, "unita_tipo": tipo, "sito": site}
        if node_uuid:
            data["node_uuid"] = node_uuid
        for col in ("periodo_iniziale", "fase_iniziale", "periodo_finale", "fase_finale", "d_interpretativa"):
            if _text(row.get(col)):
                data[col] = _text(row.get(col))
        units[key] = {"id": uid, "node_type": node_type, "name": name,
                      "description": _text(row.get("d_stratigrafica")) or _text(row.get("descrizione")), "data": data}
        forms[key] = [row]
    if not units:
        raise BuildError(t("Il sito «{0}» non ha schede US da cui costruire la matrice.",
                           "The site '{0}' has no US forms to build the matrix from.").format(site))
    by_number: dict[tuple[str, str], list] = {}  # (area, us) -> the units, in the order of the forms
    by_us: dict[str, list] = {}  # us -> the units of every area
    for key in units:
        by_number.setdefault((key[0], key[2]), []).append(key)
        by_us.setdefault(key[2], []).append(key)

    edges, seen, related = [], set(), set()
    later, same = [], []
    for key, rows_of in forms.items():
        node = units[key]
        declared = []
        for row in rows_of:  # a form written twice: the relations of both, once
            declared += [r for r in relations(row.get("rapporti")) if r not in declared]
        for rel in declared:
            word, us, area, sito, tipo = rel
            word_key = word.lower()
            if not word or not us or word in PARADATA:
                continue
            said = f"{node['name']} {word} {us}"
            if word_key not in RELATION_EDGES:
                report.unknown.append(said)
                continue
            if sito and sito != site:
                report.outside.append(f"{said} ({sito})")
                continue
            declared_area = area
            area = area or key[0]
            candidates = [k for k in by_number.get((area, us), []) if not tipo or k[1] == tipo]
            if not candidates and not declared_area:  # PyArchInit looks for the number in the whole site
                candidates = [k for k in by_us.get(us, []) if not tipo or k[1] == tipo]
            if not candidates:
                outside = keep_areas is not None and area not in keep_areas
                (report.outside if outside else report.missing).append(f"{said} (area {area})")
                continue
            # PyArchInit's exporter (graph_projector._build_rapporti_edges): the first form of the same family,
            # stratigraphic or paradata - every unit here is stratigraphic, so the first form; said when it chose
            other = candidates[0]
            if len(candidates) > 1:
                report.chosen.append(f"{said} -> {units[other]['name']} (" + t("anche", "also") + " "
                                     + ", ".join(units[k]["name"] for k in candidates[1:]) + ")")
            if other == key:
                continue
            _forward, edge_type, inverse = RELATION_EDGES[word_key]
            a, b = (units[other], node) if inverse else (node, units[other])
            fact = (edge_type, *sorted((a["id"], b["id"]))) if inverse is None else (edge_type, a["id"], b["id"])
            related.update((a["id"], b["id"]))
            if fact in seen:
                continue
            seen.add(fact)
            edges.append({"id": f"{a['id']}_{edge_type}_{b['id']}", "edge_type": edge_type, "source": a["id"],
                          "target": b["id"]})
            (later if edge_type in LATER else same if edge_type in SAME_TIME else []).append((a["name"], b["name"]))
    report.edges = len(edges)

    # the epochs: the first period of each unit, and the later ones up to its last
    used = set()
    spans = {}
    phase = _phase_of(periods)
    for key, rows_of in forms.items():
        row = rows_of[0]
        first = phase((_key(row.get("periodo_iniziale")), _key(row.get("fase_iniziale"))))
        if not first[0]:
            report.no_period.append(units[key]["name"])
            continue
        last = phase((_key(row.get("periodo_finale")), _key(row.get("fase_finale"))))
        used.add(first)
        if last[0]:
            used.add(last)
        spans[key] = (first, last if last[0] else first)
    epochs = _epochs(periods, used)
    order = sorted(epochs, key=lambda k: (_order(k[0]), _order(k[1])))
    for key, (first, last) in spans.items():
        uid = units[key]["id"]
        edges.append({"id": f"{uid}_{FIRST_EPOCH}_{epochs[first]['id']}", "edge_type": FIRST_EPOCH, "source": uid,
                      "target": epochs[first]["id"]})
        i, j = order.index(first), order.index(last)
        for k in order[i + 1:j + 1]:
            edges.append({"id": f"{uid}_{SURVIVE}_{epochs[k]['id']}", "edge_type": SURVIVE, "source": uid,
                          "target": epochs[k]["id"]})
    report.units, report.epochs = len(units), len(epochs)
    report.isolated = [n["name"] for n in units.values() if n["id"] not in related]
    report.cycles = _cycles([n["name"] for n in units.values()], later, same)

    from . import __version__

    graph = {"graph_id": site, "name": site, "description": "", "nodes": list(epochs.values()) + list(units.values()),
             "edges": edges, "data": {"sito": site, "areas": sorted(keep_areas) if keep_areas else []}}
    doc = {"header": {"format": "em.json", "version": "1.0", "schema_version": 2,
                      "generator": f"pyarchinit-photogrammetry blender-em {__version__}"},
           "graphs": {site: graph}, "active_graph_id": site}
    return doc, report


def from_pyarchinit(pa, site: str, areas=None) -> tuple[dict, BuildReport]:
    """The em.json of ``site`` from the database of ``pa`` (the program's PyArchInit bridge): its US forms
    and its periods."""
    rows = pa.stratigraphic_units(site)
    try:
        periods = pa.db.query("periodizzazione_table", sito=site) if pa.db.has_table("periodizzazione_table") else []
    except Exception:  # noqa: BLE001 - a database without periods: the epochs come from the forms
        periods = []
    return from_rows(rows, site, periods, areas)


def write(doc: dict, path) -> Path:
    """``doc`` written at ``path`` (its folder made when missing), UTF-8."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def report_text(report: BuildReport) -> str:
    """What was built, in a few lines, then what could not become an edge."""
    lines = [t("Sito «{0}»: {1} unità, {2} rapporti, {3} epoche", "Site '{0}': {1} units, {2} relations, {3} epochs").format(
        report.site, report.units, report.edges, report.epochs)]

    def some(items):
        return ", ".join(items[:12]) + (" ..." if len(items) > 12 else "")

    if report.isolated:
        lines.append(t("Senza rapporti {0}: {1}", "Without relations {0}: {1}").format(len(report.isolated),
                                                                                       some(report.isolated)))
    if report.no_period:
        lines.append(t("Senza periodo {0}: {1}", "Without a period {0}: {1}").format(len(report.no_period),
                                                                                     some(report.no_period)))
    problems = report.problems()
    if problems:
        lines.append(t("Da controllare {0}:", "To check {0}:").format(len(problems)))
        lines += ["  " + p for p in problems[:30]] + (["  ..."] if len(problems) > 30 else [])
    return "\n".join(lines)


__all__ = ["BuildError", "BuildReport", "from_rows", "from_pyarchinit", "write", "report_text", "relations",
           "default_name"]
