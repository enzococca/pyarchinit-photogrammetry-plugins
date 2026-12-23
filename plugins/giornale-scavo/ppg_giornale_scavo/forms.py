"""The forms of the stratigraphic units of a site of Giornale di Scavo, with their relationships, into the US form of
PyArchInit (``us_table``), only when the user asks. A form that is already in the database is never overwritten: at most
its empty fields are filled, and relationships it does not have are added. The relationships are written in both forms, as
PyArchInit does; the app keeps each of them once."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .texts import t

# the words of the app and those of the US form
RELATIONS = {"Copre": "Copre", "Coperta da": "Coperto da", "Taglia": "Taglia", "Tagliata da": "Tagliato da",
             "Riempie": "Riempie", "Riempita da": "Riempito da", "Si appoggia a": "Si appoggia a",
             "Le si appoggia": "Gli si appoggia", "Si lega a": "Si lega a", "Uguale a": "Uguale a"}
MASONRY, CUT = "Struttura muraria (USM)", "Taglio"
# columns of us_table that are short in PyArchInit: a longer text goes whole into the observations
NAMES = {"d_stratigrafica": "Definizione", "colore": "Colore", "consistenza": "Consistenza",
         "metodo_di_scavo": "Metodo di scavo"}
LENGTHS = {"d_stratigrafica": 255, "colore": 20, "consistenza": 20, "metodo_di_scavo": 20}


@dataclass
class Form:
    number: int
    kind: str = ""
    area: str = ""
    opened: datetime | None = None
    closed: datetime | None = None
    values: dict = field(default_factory=dict)  # the other fields as the app writes them
    relations: list[tuple[str, int]] = field(default_factory=list)  # (word of the app, number of the other unit)

    @property
    def unit_type(self) -> str:
        return "USM" if self.kind == MASONRY else "US"

    @property
    def definition(self) -> str:
        return str(self.values.get("definizione") or "")


def _date(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def read_forms(items) -> tuple[list[Form], list[str]]:
    """The forms in ``unitaStratigrafiche``, by the rules of the format: one that cannot be read is left out alone (named
    in the second list), a number that comes twice counts the first time, a relationship with itself, of an unknown kind
    or of a pair already given is dropped."""
    forms: dict[int, Form] = {}
    skipped = []
    for i, d in enumerate(items if isinstance(items, list) else [], 1):
        number = d.get("numero") if isinstance(d, dict) else None
        opened = _date(d.get("dataApertura")) if isinstance(d, dict) else None
        if not isinstance(number, int) or isinstance(number, bool) or opened is None:
            skipped.append(f"US {number}" if isinstance(number, int) else f"#{i}")
            continue
        if number in forms:
            continue
        values = {}
        for k, v in d.items():
            if isinstance(v, str) and v.strip():
                values[k] = v.strip()
            elif isinstance(v, (bool, int, float)):
                values[k] = v
        forms[number] = Form(number, values.get("tipo", ""), values.get("area", ""), opened, _date(d.get("dataChiusura")),
                             values)
    pairs = set()
    for number, form in forms.items():
        d = next(x for x in items if isinstance(x, dict) and x.get("numero") == number and _date(x.get("dataApertura")))
        for r in d.get("rapporti") if isinstance(d.get("rapporti"), list) else []:
            word, other = (r.get("tipo"), r.get("verso")) if isinstance(r, dict) else (None, None)
            pair = frozenset((number, other)) if isinstance(other, int) else frozenset()
            if word not in RELATIONS or len(pair) < 2 or pair in pairs:
                continue
            pairs.add(pair)
            form.relations.append((word, other))
    return [forms[n] for n in sorted(forms)], skipped


def _number(values: dict, key: str) -> float | None:
    v = values.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def columns(form: Form) -> dict:
    """The columns of ``us_table`` for ``form``; what has no column of its own goes, with its name, in the observations.
    Always in Italian: it is what the form says, not the interface."""
    v = form.values
    masonry = form.unit_type == "USM"
    out = {"d_stratigrafica": form.definition or form.kind, "descrizione": v.get("descrizione"),
           "interpretazione": v.get("interpretazione"), "datazione": v.get("datazione"),
           "elem_datanti": v.get("elementiDatanti"), "colore": v.get("colore"), "consistenza": v.get("consistenza"),
           "quad_par": v.get("quadrato"), "saggio": v.get("trincea"), "responsabile_us": v.get("responsabile"),
           "metodo_di_scavo": v.get("metodoScavo"), "anno_scavo": str(form.opened.year) if form.opened else None,
           "quota_min_abs": _number(v, "quotaMin"), "quota_max_abs": _number(v, "quotaMax"),
           ("lunghezza_usm" if masonry else "lunghezza_max"): _number(v, "lunghezza")}
    notes = [v["note"]] if v.get("note") else []

    def say(name, value) -> None:
        if value not in (None, ""):
            notes.append(f"{name}: {value}")

    if v.get("metodoScavo") == "Non scavata":
        out["metodo_di_scavo"], out["scavato"] = None, "No"
    elif form.closed:
        out["scavato"] = "Si"
    if form.definition or masonry:
        say("Tipo", form.kind)
    if masonry:
        out["spessore_usm"] = _number(v, "spessore")
        say("Larghezza (m)", _number(v, "larghezza"))
    else:
        out["larghezza_media"] = _number(v, "larghezza")
        say("Potenza (m)", _number(v, "spessore"))
    for name, key in (("Sottotipo", "sottotipo"), ("Fase", "fase"), ("Attività", "attivita"), ("Munsell", "munsell"),
                      ("Componenti", "componenti"), ("Tipo di sedimento", "tipoSedimento"),
                      ("Struttura del deposito", "strutturaDeposito"), ("Reperti presenti", "repertiPresenti")):
        say(name, v.get(key))
    for name, key in (("Sigillata", "sigillata"), ("Bioturbazione", "bioturbazione"),
                      ("Superficie alterata", "superficieAlterata")):
        if isinstance(v.get(key), bool):
            say(name, "sì" if v[key] else "no")
    say("Aperta il", form.opened and f"{form.opened:%Y-%m-%d}")
    say("Chiusa il", form.closed and f"{form.closed:%Y-%m-%d}")
    for column, longest in LENGTHS.items():
        text = out.get(column)
        if text and len(text) > longest:
            say(NAMES[column], text)
            out[column] = text[:longest]
    out["osservazioni"] = "\n".join(notes)
    return {k: x for k, x in out.items() if x not in (None, "")}


# ---------------------------------------------------------------- the database
@dataclass
class Plan:
    """What :func:`save` would do with one form."""

    form: Form
    area: str
    record: dict | None  # the form already in the database
    include: bool = True

    @property
    def name(self) -> str:
        return f"{self.unit_type} {self.form.number}"

    @property
    def unit_type(self) -> str:
        return str((self.record or {}).get("unita_tipo") or self.form.unit_type)


def _is(record: dict, number: int) -> bool:
    return str(record.get("us") or "").strip() == str(number)


def plan(pa, forms: list[Form], sito: str, area: str = "1") -> list[Plan]:
    """Each form with its area and its record in the database. A form without an area is that of the site with the same
    number, when there is only one; else it takes ``area``."""
    rows = pa.stratigraphic_units(sito) if sito else []
    out = []
    for f in forms:
        same = [r for r in rows if _is(r, f.number)]
        if f.area:
            record = next((r for r in same if str(r.get("area") or "") == f.area), None)
            out.append(Plan(f, f.area, record))
        elif len(same) == 1:
            out.append(Plan(f, str(same[0].get("area") or ""), same[0]))
        else:
            out.append(Plan(f, area, next((r for r in same if str(r.get("area") or "") == area), None)))
    return out


def _empty(value) -> bool:
    return value is None or str(value).strip() in ("", "[]", "None")


def save(pa, plans: list[Plan], sito: str, fill: bool = False) -> dict:
    """The forms ticked in ``plans`` into the database, then their relationships in both forms. A form already there keeps
    everything it says; with ``fill`` its empty fields take what the app says. A pair of units already in relation in the
    database keeps that relation. Returns ``{"created", "filled", "kept", "relations", "different", "missing"}``."""
    from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit, parse_relationships

    report = {"created": [], "filled": [], "kept": [], "relations": 0, "different": [], "missing": []}
    used = [p for p in plans if p.include]
    where: dict[int, tuple[str, str]] = {}
    for p in used:
        values = columns(p.form)
        if p.record is None:
            pa.create_us(sito, p.area, str(p.form.number), p.form.unit_type, **values)
            report["created"].append(p.name)
        else:
            new = {k: v for k, v in values.items() if k in p.record and _empty(p.record[k])} if fill else {}
            if new:
                pa.update_us(int(p.record["id_us"]), **new)
            report["filled" if new else "kept"].append(p.name)
        where[p.form.number] = (p.area, p.unit_type)
    rows = pa.stratigraphic_units(sito)
    for p in used:
        for word, other in p.form.relations:
            name = f"{p.form.number} {word.lower()} {other}"
            if other not in where:  # a unit left out, or without a form in the app: the one of the database, if it is clear
                same = [r for r in rows if _is(r, other)]
                if len(same) != 1:
                    report["missing"].append(name)
                    continue
                where[other] = (str(same[0].get("area") or ""), str(same[0].get("unita_tipo") or "US"))
            relation = RELATIONS[word]
            ends = ((p.form.number, other, relation), (other, p.form.number, PyArchInit.INVERSE[relation]))
            wanted, clash = [], False
            for a, b, rel in ends:
                record = pa.us_record(sito, where[a][0], str(a), where[a][1])
                for old in parse_relationships((record or {}).get("rapporti")):
                    if old[1] == str(b) and (old[2] or where[b][0]) == where[b][0] and (old[3] or sito) == sito \
                            and old[0].strip().casefold() != rel.casefold():
                        clash = True
                wanted.append((a, [(rel, str(b), where[b][0], sito)]))
            if clash:
                report["different"].append(name)
                continue
            added = [pa.add_relationships(sito, where[a][0], str(a), rels, where[a][1]) for a, rels in wanted]
            report["relations"] += any(added)
    return report


def describe(report: dict) -> str:
    lines = []
    for key, it, en in (("created", "Schede create: {0}", "Forms created: {0}"),
                        ("filled", "Schede completate nei campi vuoti: {0}", "Forms completed in their empty fields: {0}"),
                        ("kept", "Schede già presenti, lasciate com'erano: {0}",
                         "Forms already there, left as they were: {0}")):
        if report[key]:
            lines.append(t(it, en).format(", ".join(report[key])))
    lines.append(t("Rapporti aggiunti: {0}", "Relationships added: {0}").format(report["relations"]))
    if report["different"]:
        lines.append(t("Nel database c'è già un altro rapporto, non cambiato: {0}",
                       "The database already has another relationship, not changed: {0}")
                     .format(", ".join(report["different"])))
    if report["missing"]:
        lines.append(t("Rapporti saltati, l'altra US non ha una scheda sola: {0}",
                       "Relationships skipped, the other unit has no single form: {0}")
                     .format(", ".join(report["missing"])))
    return "\n".join(lines)
