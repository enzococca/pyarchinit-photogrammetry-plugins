"""The epochs of the em.json as groups of the unit volumes on the web site of a survey.

Since program 2.1.0 (site hook 3) a plugin can group the stratigraphic units of a chunk; the site colours their
volumes by group and gives a switch per group. The groups here are the epochs of the em.json paired with the chunk
(each unit in the group of its ``has_first_epoch``; the hypotheses of an epoch in a group of their own, never among the
units that were dug). Since site hook 4 it also says what the hypotheses are called. Only names, colours and unit numbers are given: nothing of the
Blender scene (its manifest, paths, reference system or shift) reaches the site.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from .emjson import is_hypothesis
from .recon_private import plain_name, plain_words

_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
TITLE = {"it": "Epoche", "en": "Epochs"}
KIN = {"completes": ("Completa", "Completes"), "rests_on": ("Poggia su", "Rests on")}
GUESSED = {"it": "ipotesi", "en": "hypotheses"}


def _unit(unit) -> dict | None:
    """A unit as the site names it: type and number, with the area when known; None without a number."""
    us = unit.us
    if not us:
        return None
    out = {"tipo": unit.tipo or "US", "us": us}
    if unit.area:
        out["area"] = unit.area
    return out


def unit_groups(matrix) -> list[dict]:
    """The ``unit_groups`` contribution of a matrix (:class:`..emjson.Matrix`): one group per epoch that holds
    units - two when it holds hypotheses too - ordered by start time (epochs without one last) then name; ``[]`` without a matrix or epochs. Units
    without an epoch are not sent: the site keeps them in its own group with the program's colours."""
    if matrix is None or not matrix.epochs:
        return []
    members: dict[str, list] = {}  # by epoch, the units dug and the hypotheses
    guessed: dict[str, list] = {}
    graphs: dict[str, set] = {}
    epochs = {}
    for unit in matrix.units:
        if unit.epoch is None:
            continue
        named = _unit(unit)
        if named is None:
            continue
        epochs[unit.epoch.id] = unit.epoch
        into = (guessed if is_hypothesis(unit) else members).setdefault(unit.epoch.id, [])
        if named not in into:
            into.append(named)
        graphs.setdefault(unit.epoch.id, set()).add(unit.graph_id)
    if not epochs:
        return []

    def label(epoch) -> str:
        return (epoch.name or "").strip() or epoch.id

    order = sorted(epochs.values(), key=lambda e: (e.start is None, e.start or 0.0, label(e), e.id))
    counts: dict[str, int] = {}
    for e in order:
        counts[label(e)] = counts.get(label(e), 0) + 1
    groups, used = [], set()
    for e in order:
        name = label(e)
        if counts[name] > 1:  # one name in several graphs (a site split per saggio): kept apart
            where = sorted(g for g in graphs.get(e.id, ()) if g)
            name = f"{name} ({', '.join(where) or e.id})"
            if name in used:
                name = f"{label(e)} ({e.id})"
        used.add(name)
        both = [{"name": name, "units": members[e.id]}] if e.id in members else []
        if e.id in guessed:
            titles = {k: f"{name} ({v})" for k, v in GUESSED.items()}
            both.append({"name": titles["it"], "title": titles, "units": guessed[e.id]})
        for group in both:
            if isinstance(e.color, str) and _COLOUR.match(e.color.strip()):
                group["colour"] = e.color.strip()
            groups.append(group)
    return [{"kind": "unit_groups", "id": "epochs", "title": dict(TITLE), "groups": groups}]


def unit_names(matrix, document=None, withheld: list | None = None) -> list[dict]:
    """The ``unit_names`` contribution of a matrix (site hook 4): what each hypothesis is called in the list of the 3D view - its definition,
    as the user accepted it - and its family, the unit it completes or rests on by its type and number only: what that unit is belongs to its record, which the
    site may not publish, and a plugin is not told. Units dug are left to their records. A name with that of a person of ``document``, a folder or a position is not
    given at all; ``withheld``, when given, has the unit put in. ``[]`` without hypotheses."""
    if matrix is None:
        return []
    # the people only: a tower of a project in the folder «Torre» keeps its name
    document = SimpleNamespace(meta={}, path=None, chunks=list(getattr(document, "chunks", None) or []))

    def said(text, site: str) -> str:
        text = " ".join(str(text or "").split())
        return text if text and plain_name(text) == text and plain_words(text, document, sites=(site,)) == text else ""

    units = []
    for unit in matrix.units:
        named = _unit(unit) if is_hypothesis(unit) else None
        if named is None:
            continue
        site = str(unit.data.get("sito") or "").strip()
        words = unit.data.get("d_interpretativa")
        title = {k: s for k in ("it", "en") if (s := said(words.get(k), site))} if isinstance(words, dict) else said(words, site)
        if title:
            named["title"] = title
        if withheld is not None and (any(str(words.get(k) or "").strip() and k not in (title or ()) for k in ("it", "en")) if isinstance(words, dict) else str(words or "").strip() and not title):
            withheld.append(f"{named['tipo']} {named['us']}")
        for key, (it, en) in KIN.items():
            first = next((r for r in unit.data.get(key) or [] if isinstance(r, dict)), None)
            of = first and (matrix.unit(str(first.get("id"))) or matrix.named(str(first.get("name"))))
            if not of or not of.us:
                continue
            what = f"{of.tipo or 'US'} {of.us}"
            named["family"] = {"it": f"{it} {what}", "en": f"{en} {what}"}
            break
        if "title" in named or "family" in named:
            units.append((named, site))
    # the site only where two have the number: the program knows that of a unit by its polygon, which a hypothesis does not have, or by the project
    places: dict[tuple, set] = {}
    for named, site in units:
        places.setdefault((named["tipo"], named["us"], named.get("area")), set()).add(site)
    units = [{**named, "sito": site} if site and len(places[named["tipo"], named["us"], named.get("area")]) > 1 else named for named, site in units]
    return [{"kind": "unit_names", "id": "em", "units": units}] if units else []
