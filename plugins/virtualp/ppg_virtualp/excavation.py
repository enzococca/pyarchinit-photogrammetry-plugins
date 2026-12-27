"""Questions on the PyArchInit database connected to the program, only read.

What is asked is never SQL: names of forms and fields that exist, and values. The names of the people who filled in the
forms, and the service fields, stay out of the answers."""
from __future__ import annotations

import re

FORMS = {"siti": "site_table", "us": "us_table", "reperti": "inventario_materiali_table", "ceramica": "pottery_table",
         "periodi": "periodizzazione_table", "strutture": "struttura_table", "tombe": "tomba_table",
         "campioni": "campioni_table", "individui": "individui_table"}
FIRST = {  # the fields shown when none is asked
    "siti": ["sito", "comune", "definizione_sito"],
    "us": ["area", "us", "unita_tipo", "d_stratigrafica", "d_interpretativa", "periodo_iniziale", "fase_iniziale",
           "datazione"],
    "reperti": ["numero_inventario", "area", "us", "tipo_reperto", "definizione", "datazione_reperto",
                "totale_frammenti"],
    "ceramica": ["id_number", "area", "us", "form", "ware", "fabric", "qty"],
    "periodi": ["periodo", "fase", "datazione_estesa", "descrizione"],
    "strutture": ["sigla_struttura", "numero_struttura", "definizione_struttura", "datazione_estesa"],
    "tombe": ["area", "nr_scheda_taf", "rito", "tipo_sepoltura", "datazione_estesa"],
    "campioni": ["nr_campione", "tipo_campione", "area", "us"],
    "individui": ["nr_individuo", "area", "us", "sesso", "classi_eta"]}
FREQUENT = {"sito", "area", "unita_tipo", "d_stratigrafica", "d_interpretativa", "periodo_iniziale", "datazione",
            "tipo_reperto", "criterio_schedatura", "definizione", "datazione_reperto", "form", "ware", "fabric",
            "categoria_struttura", "rito", "tipo_campione", "sesso", "classi_eta", "datazione_estesa", "periodo",
            "fase"}
PRIVATE = re.compile(r"schedator|respons|diretto|compilat|editing|modified|audit|uuid|version_number|geom|cod_ente|"
                     r"path|find_check|^id_(?!number)", re.IGNORECASE)
NUMBER = r"^\s*-?\d+(\.\d+)?\s*$"
HOW = ["contiene", "uguale", "diverso", "maggiore", "minore", "pieno", "vuoto"]
_text = {"type": "string"}
_list = {"type": "array", "items": _text}
ASK = {"type": "function", "name": "interroga_scavo",
       "description": "Interroga il database PyArchInit dello scavo (schede US, reperti, ceramica, periodi, strutture, "
                      "tombe, campioni, individui), in sola lettura. Per le domande sullo scavo: quante, quali, dove, "
                      "elenchi, conteggi. Per le US divise per periodo raggruppa per datazione, che ha i nomi dei "
                      "periodi: periodo_iniziale è solo un numero. Quali US hanno ceramica si chiede alle schede "
                      "reperti o ceramica, raggruppando per area e us. I campi e i valori che esistono sono nelle "
                      "istruzioni, in «Database dello scavo».",
       "parameters": {"type": "object", "properties": {
           "scheda": {"type": "string", "enum": list(FORMS)},
           "dove": {"type": "array", "description": "Condizioni, tutte da soddisfare. Vuoto per tutte le schede.",
                    "items": {"type": "object", "properties": {
                        "campo": _text, "come": {"type": "string", "enum": HOW},
                        "valore": {"type": "string", "description": "Alternative separate da |"}},
                        "required": ["campo", "come", "valore"]}},
           "campi": {**_list, "description": "Campi da leggere, vuoto per i principali"},
           "raggruppa": {**_list, "description": "Campi per cui contare, vuoto per avere le singole schede"},
           "somma": {"type": "string", "description": "Campo numerico da sommare, vuoto se non serve"},
           "mostra": {"type": "boolean", "description": "true se chiedono di mostrare, elencare o far vedere: il "
                                                        "risultato compare in una tabella sullo schermo"},
           "titolo": {"type": "string", "description": "Titolo breve della tabella"}},
           "required": ["scheda", "dove", "campi", "raggruppa", "somma", "mostra", "titolo"]}}


class Wrong(ValueError):
    """The question names something that is not there: the text goes back to who asked."""


def _as_text(column):
    from sqlalchemy import String, cast, func

    return func.trim(func.coalesce(cast(column, String), ""))


def _as_number(column, db):
    from sqlalchemy import Float, String, case, cast

    if not db.is_postgres:
        return cast(column, Float)
    words = cast(column, String)  # PostgreSQL stops at the first text that is not a number
    return case((words.regexp_match(NUMBER), cast(words, Float)))


def _table(db, form: str):
    """The table of a form and the names of the fields that may be read."""
    name = FORMS.get(form)
    if name is None:
        raise Wrong(f"Scheda sconosciuta. Ci sono: {', '.join(FORMS)}")
    if not db.has_table(name):
        raise Wrong(f"In questo database non c'è la scheda {form}")
    table, shapes = db.table(name), db.geometry_columns(name)
    return table, [c.name for c in table.c if not PRIVATE.search(c.name) and c.name not in shapes]


def _of_site(table, site: str | None) -> list:
    return [table.c["sito"] == site] if site and "sito" in table.c else []


def _condition(table, db, field, how: str, value: str):
    from sqlalchemy import Float, and_, func, literal, or_

    column = table.c[field]
    words, empty = _as_text(column), ("", "[]")
    if how == "pieno":
        return words.not_in(empty)
    if how == "vuoto":
        return words.in_(empty)
    choices = [v.strip() for v in value.split("|")]
    if how in ("maggiore", "minore"):
        try:
            numbers = [float(v.replace(",", ".")) for v in choices]
        except ValueError:
            raise Wrong(f"«{value}» non è un numero") from None
        column = _as_number(column, db)
        return or_(*[column > literal(n, Float) if how == "maggiore" else column < literal(n, Float) for n in numbers])
    if how == "uguale":
        return or_(*[func.lower(words) == v.lower() for v in choices])
    if how == "diverso":
        return and_(*[func.lower(words) != v.lower() for v in choices])
    return or_(*[words.icontains(v, autoescape=True) for v in choices])


def _short(row) -> dict:
    out = {}
    for key, value in row._mapping.items():
        if value is None or value == "":
            continue
        out[str(key)] = value[:500] + "…" if isinstance(value, str) and len(value) > 500 else value
    return out


def ask(db, question: dict, site: str | None = None) -> dict:
    """The forms, or how many by group, that answer ``question`` (:data:`ASK`), of ``site`` when given."""
    from sqlalchemy import desc, func, select

    form = str(question.get("scheda") or "")
    table, fields = _table(db, form)

    def known(name) -> str:
        if name not in fields:
            raise Wrong(f"Il campo «{name}» non c'è nella scheda {form}. Campi: {', '.join(fields)}")
        return name

    def several(key: str, most: int) -> list:
        value = question.get(key) or []
        return (value if isinstance(value, list) else [value])[:most]

    where = _of_site(table, site)
    for c in several("dove", 8):
        if not isinstance(c, dict):
            raise Wrong("Le condizioni hanno campo, come e valore")
        where.append(_condition(table, db, known(c.get("campo")), str(c.get("come")), str(c.get("valore") or "")))
    try:
        most = min(60, max(1, int(question.get("quanti") or 30)))
    except (TypeError, ValueError):
        most = 30
    total = str(question.get("somma") or "")
    summed = func.sum(_as_number(table.c[known(total)], db)) if total else None
    groups = [table.c[known(g)] for g in several("raggruppa", 3)]
    with db.engine.connect() as conn:
        out = {"scheda": form, "totale": conn.execute(select(func.count()).select_from(table).where(*where)).scalar()}
        if summed is not None:
            out["somma"] = conn.execute(select(summed).where(*where)).scalar() or 0
        if groups:
            count = func.count().label("quante")
            columns = [*groups, count] + ([summed.label(f"somma_{total}")] if summed is not None else [])
            grouped = select(*columns).where(*where).group_by(*groups)
            out["gruppi"] = conn.execute(select(func.count()).select_from(grouped.subquery())).scalar()
            rows = conn.execute(grouped.order_by(desc(columns[-1])).limit(most))
        else:
            chosen = [known(c) for c in several("campi", 10)] or [c for c in FIRST[form] if c in fields] or fields[:8]
            rows = conn.execute(select(*[table.c[c] for c in chosen]).where(*where).limit(most))
        out["righe"] = [_short(r) for r in rows]
    return out


def overview(db, site: str | None = None) -> dict:
    """What there is: the forms, the fields filled in and their most frequent values, to ask the right questions."""
    from sqlalchemy import case, desc, func, select

    out = {}
    with db.engine.connect() as conn:
        for form in FORMS:
            try:
                table, fields = _table(db, form)
            except Wrong:
                continue
            where = _of_site(table, site)
            many = conn.execute(select(func.count()).select_from(table).where(*where)).scalar()
            if not many or not fields:
                continue
            some = select(*[table.c[f] for f in fields]).where(*where).limit(5000).subquery()
            filled = conn.execute(select(*[func.count(case((_as_text(some.c[f]) != "", 1))) for f in fields])).one()
            used = [f for f, n in zip(fields, filled) if n]
            values = {}
            for f in used:
                if f in FREQUENT:
                    count = func.count().label("n")
                    rows = conn.execute(select(table.c[f], count).where(*where, _as_text(table.c[f]) != "")
                                        .group_by(table.c[f]).order_by(desc(count)).limit(12))
                    values[f] = [f"{str(v)[:50]} ({n})" for v, n in rows]
            out[form] = {"quante": many, "campi": used, "valori": values}
    return out
