"""The em.json of the parts: the forms, the phases and the relations of PyArchInit, in the format VirtualP reads."""
from __future__ import annotations

from pyarchinit_photogrammetry.pyarchinit.bridge import parse_relationships

# PyArchInit's words -> (edge of the em.json, from the other side)
EDGES = {"copre": ("overlies", False), "coperto da": ("overlies", True), "taglia": ("cuts", False),
         "tagliato da": ("cuts", True), "riempie": ("fills", False), "riempito da": ("fills", True),
         "si appoggia a": ("abuts", False), "gli si appoggia": ("abuts", True), "si lega a": ("is_bonded_to", False),
         "uguale a": ("equals", False)}
PHOTOS = 4  # as many as a card shows
COLOURS = ["#d9a35f", "#cf6f4c", "#8f9b6a", "#6f8fae", "#a7779b", "#c9b458", "#7aa59a", "#b5654a"]


def _text(value) -> str:
    return str(value or "").strip()


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _order(value: str) -> tuple:
    roman = {"I": 1, "V": 5, "X": 10, "L": 50}
    n = _number(value)
    if n is None and value and all(c in roman for c in value.upper()):
        digits = [roman[c] for c in value.upper()]
        n = sum(-d if i + 1 < len(digits) and digits[i + 1] > d else d for i, d in enumerate(digits))
    return (0, n, "") if n is not None else (1, 0, value.lower())


def _form(rows: list[dict], entry: dict) -> dict | None:
    same = [r for r in rows if _text(r.get("us")) == _text(entry.get("us"))
            and _text(r.get("area")) in (_text(entry.get("area")), "")]
    tipo = _text(entry.get("tipo")) or "US"
    exact = [r for r in same if (_text(r.get("unita_tipo")) or "US") == tipo]
    return (exact or same or [None])[0]


def em_document(name: str, parts: list[dict], pa=None, sito: str | None = None) -> dict:
    """The em.json of ``parts`` (:func:`.parts.write_parts`). A node is named after its GLB, as VirtualP loads it."""
    forms: dict[str, list] = {}
    dates: dict[tuple, dict] = {}

    def rows_of(site: str) -> list[dict]:
        if site not in forms:
            forms[site] = pa.db.query("us_table", sito=site)
            for r in pa.db.query("periodizzazione_table", sito=site):
                dates[(_text(r.get("periodo")), _text(r.get("fase")))] = r
        return forms[site]

    nodes, epochs, found, units = [], {}, [], []
    for part in parts:
        entry = part["entry"]
        if entry is None:  # the model of the chunk itself
            nodes.append({"id": f"u-{part['stem']}", "node_type": "US", "name": part["stem"],
                          "description": "Il modello fotogrammetrico: quello che c'è oggi.",
                          "data": {"unita_tipo": "Stato di fatto", "definizione": "Rilievo fotogrammetrico",
                                   "stato_di_fatto": True}})
            continue
        tipo = _text(entry.get("tipo")) or "US"
        site = sito or _text(entry.get("sito"))
        form = _form(rows_of(site), entry) if pa is not None and site and _text(entry.get("us")) else None
        form = form or {}
        # VirtualP skips the types it does not know: every hypothesis is one of its two, the rest a unit
        kind = "USVn" if tipo == "USVn" else "USVs" if tipo.upper().startswith("USV") else "US"
        node = {"id": f"u-{part['stem']}", "node_type": kind, "name": part["stem"],
                "description": _text(form.get("descrizione")) or _text(form.get("d_interpretativa")),
                "data": {"us": _text(entry.get("us")), "area": _text(entry.get("area")), "unita_tipo": tipo,
                         "definizione": _text(form.get("d_stratigrafica")), "volume": entry.get("volume_m3")}}
        if form.get("id_us") is not None:
            units.append((node, int(form["id_us"])))
        if part.get("veil"):
            node["data"]["velo"] = True
        nodes.append(node)
        period, phase = _text(form.get("periodo_iniziale")), _text(form.get("fase_iniziale"))
        if not period:  # a hypothesis has no form: the epoch of its look, if it says one
            period, phase = _text((entry.get("look") or {}).get("epoch")), ""
        if period:
            epochs.setdefault((period, phase), []).append(node["id"])
        found.append((node, entry, form))

    rows = pa.media_rows([i for _, i in units]) if units else {}  # once: each call reads every link
    for node, id_us in units:
        photos = []
        for row in rows.get(id_us, []):
            file = row.get("resize") or row.get("original") or row.get("thumb")
            if file is not None:  # where it is now: the deck copies it beside the model
                photos.append({"file": str(file), "titolo": _text(row.get("descrizione"))})
        if photos:
            node["data"]["media"] = photos[:PHOTOS]

    edges = []
    for n, key in enumerate(sorted(epochs, key=lambda k: (_order(k[0]), _order(k[1]))), 1):
        period, phase = key
        row = dates.get(key) or {}
        label = period if not phase and _number(period) is None else f"Periodo {period}" + (f", fase {phase}" if phase else "")
        epoch = {"id": f"epoch-{n}", "node_type": "EpochNode", "name": label,
                 "description": _text(row.get("descrizione")),
                 "data": {"periodo": period, "fase": phase, "color": COLOURS[(n - 1) % len(COLOURS)],
                          "start_time": _number(row.get("cron_iniziale")), "end_time": _number(row.get("cron_finale"))}}
        nodes.append(epoch)
        edges += [{"edge_type": "has_first_epoch", "source": unit, "target": epoch["id"]} for unit in epochs[key]]

    by_number = {(_text(e.get("area")), _text(e.get("us"))): node["id"] for node, e, _ in found if _text(e.get("us"))}
    seen = set()
    for node, entry, form in found:
        for relation in parse_relationships(form.get("rapporti")):
            edge = EDGES.get(_text(relation[0]).lower())
            area = _text(relation[2]) if len(relation) > 2 and _text(relation[2]) else _text(entry.get("area"))
            other = by_number.get((area, _text(relation[1])))
            if edge is None or other is None or other == node["id"]:
                continue
            kind, reverse = edge
            a, b = (other, node["id"]) if reverse else (node["id"], other)
            symmetric = kind in ("is_bonded_to", "equals")
            key = (kind, frozenset((a, b)) if symmetric else (a, b))
            if key not in seen:
                seen.add(key)
                edges.append({"edge_type": kind, "source": a, "target": b})
    for edge in edges:
        edge["id"] = f"{edge['source']}-{edge['edge_type']}-{edge['target']}"
    graph = {"graph_id": "progetto", "name": name, "nodes": nodes, "edges": edges}
    return {"header": {"format": "em.json"}, "active_graph_id": "progetto", "graphs": {"progetto": graph}}
