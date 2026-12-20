"""An accepted reconstruction back into the project: its proxy into the chunk, its form into PyArchInit.

Accepting (:func:`.recon.accept`) writes the unit into the matrix and nothing else. Then, in this order and each one
only when asked:

* :func:`deliver` exports the objects of the hypothesis from Blender into the inbox of the EM project, as *Invia al
  programma* does with a proxy: :func:`.inbox.take` makes of them one proxy of the virtual unit;
* :func:`to_pyarchinit` writes the US form of the unit, when PyArchInit has none.

Either may fail and be tried again: what was done before stays valid, what is missing is done, and doing it twice
changes nothing.

The relations of the form are the edges of the matrix in the words PyArchInit reads them back from: ``>`` on the form
of the later unit and ``<`` on the other, never a physical relation made of one of time. PyArchInit has no word for
«of the same time» (``has_same_time``): «Si lega a» and «Uguale a» would say that the hypothesis is bonded to the wall,
or is the wall. That is left to the text of the form, and said.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from pyarchinit_photogrammetry.core.progress import Cancelled

from . import recon_aspect, site_look
from .build import _key, _name
from .emjson import Epoch, Matrix, Unit
from .inbox import inbox, measure, world_of
from .recon import _LOCK, ACCEPTED, SAME_TIME, Ledger, Proposal, ReconError, _find, remade
from .recon_guard import Refused
from .recon_private import plain_name, plain_words
from .scene import _UNSAFE, Folders, _replace, read_manifest
from .texts import t

log = logging.getLogger(__name__)


def _accepted(proposal: Proposal, folders: Folders) -> Proposal:
    """``proposal`` as the ledger has it now; raises when it is not accepted."""
    p = Ledger(folders).get(proposal.id)
    if p is None or p.state != ACCEPTED:
        raise ReconError(t("La ricostruzione «{0}» non è accettata", "The reconstruction '{0}' is not accepted").format(proposal.name))
    return p


# -- into the chunk --------------------------------------------------------------------------------

LOOK_FAILED: dict[str, str] = {}  # why the look of an accepted proposal was not baked when it was last sent, by its id


def epoch_name(p: Proposal, matrix: Matrix | None) -> str | None:
    """The name of the epoch of the unit of ``p`` in the matrix, as the look for the web site says it; that of the proposal
    when the matrix does not have the unit yet."""
    unit = None
    if matrix is not None:
        unit = matrix.unit(p.node_id) or matrix.unit(matrix.aliases.get(p.node_id) or "")
    if unit is not None:
        return unit.epoch.name if unit.epoch is not None else None
    return (p.epoch or {}).get("name") or None


def _drop_look(folders: Folders, stem: str) -> None:
    """A look of ``stem`` waiting in the inbox, of a geometry of before: the description first, so it is never taken half."""
    for f in reversed(site_look.inbox_paths(folders, stem)):
        with contextlib.suppress(OSError):
            f.unlink(missing_ok=True)


def deliver(proposal: Proposal, session, check=None, look: bool | None = None, areas: dict[str, float] | None = None) -> Path:
    """The objects of an accepted reconstruction, as they are now in the Blender of ``session`` (:class:`.recon_tools.
    LiveSession`), into the inbox of the EM project: one glTF with its description, called as the unit. Returns the glTF;
    :func:`.inbox.take` brings it into the chunk. The measures of the proposal become those of the
    file. Raises :class:`.recon_guard.Refused`, and then nothing was written. It
    waits for Blender: not to be called in the thread of the interface; ``check()``, called while it waits, raises to give up.

    ``look``: whether Blender bakes its look for the web site too (:func:`.site_look.ask_bake`), beside the geometry; None:
    when *Realistico* is on. A bake that is refused, fails or is cancelled does not stop the geometry: the reason is kept in
    :data:`LOOK_FAILED` until a bake works. A look of before still waiting in the inbox is taken away.

    ``areas``: the surfaces of the other looks of the chunk by proposal (:func:`.site_look.surface`), with which this one shares the room."""
    p = _accepted(proposal, session.folders)
    folder = inbox(session.folders)
    stem = _UNSAFE.sub("_", p.unit)
    target, desc = folder / f"{stem}.glb", folder / f"{stem}.json"
    token = uuid.uuid4().hex[:8]
    part, said = folder / f".{stem}.{token}.part.glb", folder / f".{stem}.{token}.part"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shift = session.export(p.objects, part, check, proposal=p.id)
        exact = (read_manifest(session.folders.base) or {}).get("shift")  # Blender says it to the millimetre
        if isinstance(exact, list) and len(exact) == 3 and all(abs(a - b) <= 0.00051 for a, b in zip(exact, shift)):
            shift = [float(v) for v in exact]
        info = {"name": p.unit, "node_id": p.node_id, "kind": "proxy", "shift": shift, "virtual": True, "proposal": p.id,
                "sent": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        said.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        measured = _measured(part)
        _accepted(p, session.folders)  # not withdrawn while Blender was writing
        desc.unlink(missing_ok=True)  # the description last: without it the inbox does not look at the glTF
        _replace(part, target)
        _replace(said, desc)
    except OSError as exc:
        raise ReconError(t("{0} non si scrive: {1}", "{0} cannot be written: {1}").format(target.name, exc.strerror or type(exc).__name__)) from exc
    finally:
        for f in (part, said):
            f.unlink(missing_ok=True)
    made = None
    try:
        if hasattr(session, "shaped"):  # as they are now: a card does not go on saying how they were raised before
            made = session.shaped(p.objects, proposal=p.id)
    except Refused as exc:
        log.warning("%s: how its solids are made was not read: %s", p.unit, exc)
    try:
        if made is not None:
            remade(p, session.folders, made, measured)
        elif measured:
            with _LOCK:
                now = Ledger(session.folders).get(p.id)
                if now is not None:
                    Ledger(session.folders).save(replace(now, **measured))
    except ReconError as exc:  # the proxy is in the inbox, which measures it again
        log.warning("%s: the measures were not written: %s", p.unit, exc)
    _drop_look(session.folders, stem)
    if look is None:
        try:
            look = recon_aspect.aspect(session.folders) == recon_aspect.REALISTIC
        except Refused:
            look = False
    if not look:
        LOOK_FAILED.pop(p.id, None)
        return target
    objects = list(getattr(session, "exported", None) or p.objects)  # renamed in Blender, as the export found them
    try:
        site_look.ask_bake(session.folders, p, objects, stem, shift, epoch_name(p, getattr(session, "matrix", None)), check,
                           site_look.sides({**(areas or {}), p.id: site_look.surface(target, p.look in recon_aspect.PALETTE, bool(p.stands))})[p.id])
    except Exception as exc:  # noqa: BLE001 - a bake that fails, or is given up, never fails the delivery of the geometry
        if isinstance(exc, Cancelled):
            why = t("annullato", "cancelled")
        elif isinstance(exc, Refused):
            why = str(exc)
        else:
            log.exception("%s: the bake of the look failed", p.unit)
            why = t("errore imprevisto ({0}): i particolari sono nel registro", "unexpected error ({0}): the details are in the log").format(type(exc).__name__)
        log.warning("%s: the look for the web site was not baked: %s", p.unit, why)
        LOOK_FAILED[p.id] = why
    else:
        LOOK_FAILED.pop(p.id, None)
    return target


def _measured(glb: Path) -> dict:
    """The fields of a proposal measured on what was exported: Blender may say the box of the control points of a curve."""
    try:
        vertices, faces = world_of(glb, None)
        m = measure(vertices, faces)
    except Exception as exc:  # noqa: BLE001 - the inbox says what is wrong with the file
        log.warning("%s was not measured (%s)", glb.name, type(exc).__name__)
        return {}
    size = np.ptp(vertices[np.unique(faces)], axis=0)
    return {"height": round(float(size[2]), 3), "footprint": round(float(size[0] * size[1]), 3),
            "volume": round(float(m["volume_m3"]), 4) if m["closed"] else None, "approximate": bool(m["approximate"])}


# -- the form of PyArchInit ------------------------------------------------------------------------

@dataclass
class Form:
    """What :func:`to_pyarchinit` did: the form and its name, whether it was ``created`` now (else it was there and is as
    it was), whether it is of this hypothesis (``mine``) and not of another unit with its number, the ``relations`` written - on the form, or now on those of the other units - what was ``left_out`` and the
    ``warnings``, in words for the user."""

    name: str
    id_us: int
    created: bool
    relations: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    mine: bool = True

    def text(self) -> str:
        first = t("Scheda {0} creata in PyArchInit", "Form {0} created in PyArchInit") if self.created else \
            t("La scheda {0} c'è già in PyArchInit: è rimasta com'era", "The form {0} is already in PyArchInit: it was left as it is")
        lines = [first.format(self.name)]
        if self.relations:
            lines.append(t("Rapporti: {0}", "Relations: {0}").format("; ".join(self.relations)))
        if self.left_out:
            lines += [t("Non scritto:", "Not written:"), *(f"- {x}" for x in self.left_out)]
        lines += self.warnings
        return "\n".join(lines)


def _cause(exc: Exception) -> str:
    """Why a database failed, in plain words: its own may say paths, servers and users."""
    said = str(getattr(exc, "orig", None) or exc).lower()
    if "locked" in said or "lock timeout" in said or "deadlock" in said:
        return t("il database è bloccato da un altro programma: chiudi la scheda in PyArchInit e riprova",
                 "the database is locked by another program: close the form in PyArchInit and try again")
    if "readonly" in said or "read-only" in said or "permission denied" in said or "read only" in said:
        return t("il database è in sola lettura, o non hai il permesso di scriverci", "the database is read-only, or you may not write in it")
    if any(x in said for x in ("connect", "closed", "server", "unable to open", "timed out", "timeout", "network")):
        return t("la connessione al database è caduta: collegalo di nuovo e riprova", "the connection to the database was lost: connect it again and retry")
    return t("errore del database ({0})", "an error of the database ({0})").format(type(exc).__name__)


@contextlib.contextmanager
def _database(what: str):
    """A failure of the database as a :class:`.recon.ReconError` that says ``what`` was not done."""
    try:
        yield
    except (ReconError, FileExistsError):
        raise
    except Exception as exc:
        log.warning("PyArchInit: %s (%s)", what, type(exc).__name__)
        raise ReconError(f"{what}: {_cause(exc)}") from exc


def database(bridge) -> dict[str, str]:
    """Which database ``bridge`` is connected to: its ``name`` and an ``id`` made of where it is, without the user, the password
    or the address; of a file also its ``folder``, the last two of its path, to tell two of one name. Empty when there is none.
    It asks the database nothing."""
    try:
        db, url = bridge.db, bridge.db.engine.url
        if db.is_postgres:
            name, where, folder = str(url.database), f"{(url.host or '').lower()}:{url.port or 5432}/{url.database}", ""
        else:
            path = Path(db.sqlite_path).resolve()
            name, where, folder = path.name, str(path), _folder(path.parent)
    except (AttributeError, TypeError, OSError):
        return {}
    return {"id": hashlib.sha256(where.encode("utf-8")).hexdigest()[:16], "name": name, **({"folder": folder} if folder else {})}


def _folder(path: Path) -> str:
    """The last two folders of ``path``; the one of the user is ``~``, as its name is that of a person."""
    with contextlib.suppress(ValueError, RuntimeError, OSError):  # not in it, or no home
        return "/".join(("~", *path.relative_to(Path.home().resolve()).parts)[-2:])
    return "/".join([p for p in path.parts if p != path.anchor][-2:])


def form_there(ids, sito: str, bridge) -> bool | None:
    """Whether a form of the site has one of the node ``ids``; None when the database does not say. It waits for the database."""
    try:
        return any(bridge.db.query("us_table", sito=sito, node_uuid=x) for x in ids if x)
    except Exception as exc:  # noqa: BLE001 - gone, closed, older: the card does without
        log.info("PyArchInit was not asked for a form (%s)", type(exc).__name__)
        return None


def words() -> dict[str, str]:
    """The word of PyArchInit for each edge of the matrix, said from its source: the inverse of the table by which the
    program and :mod:`.build` read the relations of a form (``is_after``: ``>``, ``overlies``: ``Copre``...)."""
    from pyarchinit_photogrammetry.archaeo.stratigraphy import RELATION_EDGES
    from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit

    out: dict[str, str] = {}
    for word in PyArchInit.RELATIONS:
        _, edge, inverse = RELATION_EDGES.get(word.lower(), (None, None, True))
        if edge and inverse is not True:
            out.setdefault(edge, word)
    return out


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _place(row: dict) -> tuple[str, str, str]:
    """Area, number and type of a form."""
    return _text(row.get("area")), _text(row.get("us")), _text(row.get("unita_tipo")) or "US"


def _called(row: dict) -> str:
    area, us, tipo = _place(row)
    return _name(area, tipo, us)


def _form_of(unit: Unit, rows: list[dict]) -> dict | None:
    """The form of a unit of the matrix: by its ``node_uuid``, when one form only has it, else by area, number and type."""
    found = [r for r in rows if _text(r.get("node_uuid")) == unit.node_uuid]
    if len(found) == 1:
        return found[0]
    return next((r for r in rows if _place(r) == (unit.area, unit.us, unit.tipo)), None)


def _period(epoch: Epoch | None, bridge, sito: str, rows: list[dict]) -> tuple[str, str] | None:
    """The period and the phase of an epoch, when this database has them."""
    if epoch is None or epoch.phase is None:
        return None
    wanted = tuple(map(_key, epoch.phase))
    there = {(_key(r.get(f"periodo_{w}")), _key(r.get(f"fase_{w}"))) for r in rows for w in ("iniziale", "finale")}
    if bridge.db.has_table("periodizzazione_table"):
        there |= {(_key(r.get("periodo")), _key(r.get("fase"))) for r in bridge.db.query("periodizzazione_table", sito=sito)}
    return wanted if wanted in there else None


def _plain(raw) -> bool:
    """Whether the program writes the relations of a form again as they were: a list of rows of at most four texts."""
    if not _text(raw):
        return True
    try:
        rows = ast.literal_eval(str(raw))
    except (ValueError, SyntaxError):
        return False
    return isinstance(rows, (list, tuple)) and all(isinstance(r, (list, tuple)) and 2 <= len(r) <= 4 for r in rows)


def to_pyarchinit(proposal: Proposal, bridge, sito: str, matrix: Matrix, folders: Folders) -> Form:
    """The US form of an accepted reconstruction in the site ``sito`` of the database of ``bridge`` (the program's
    ``PyArchInit``), with its relations and, on the forms of the other units, the same said from their side. ``matrix``
    is the one read after accepting. A form that is there already is left as it is; when it is the one of this
    hypothesis, the relations it says are added to the other forms that lack them. A relation is written only where
    PyArchInit reads it as it is meant: it says a number and an area, not the type of the unit."""
    if bridge is None:
        raise ReconError(t("Collega prima il database di PyArchInit", "Connect the PyArchInit database first"))
    p, sito = _accepted(proposal, folders), _text(sito)
    unit = matrix.unit(matrix.aliases.get(p.node_id, p.node_id)) if matrix is not None else None
    if unit is None:
        raise ReconError(t("L'unità {0} non c'è nella matrice: ricarica l'em.json", "The unit {0} is not in the matrix: load the em.json again").format(p.unit))
    if p.site_said and p.site != sito:
        raise ReconError(t("La ricostruzione «{0}» è del sito «{1}», non di «{2}»", "The reconstruction '{0}' is of the site '{1}', not of '{2}'")
                         .format(p.name, p.site, sito))
    unread = t("Le schede di PyArchInit non si leggono", "The forms of PyArchInit cannot be read")
    with _database(unread):
        if not sito or not bridge.site_exists(sito):  # the program would create it
            raise ReconError(t("Il sito «{0}» non c'è in questo database di PyArchInit", "The site '{0}' is not in this PyArchInit database").format(sito))
        rows = bridge.stratigraphic_units(sito)
    there = _form_of(unit, rows)
    if there is not None:
        return _as_it_is(there, unit, matrix, bridge, sito, rows)

    done = Form(_name(unit.area, unit.tipo, unit.us), 0, True)
    if not p.site_said and not any(_form_of(u, rows) for x in (*p.completes, *p.rests_on) if (u := _find(matrix, x, p.site))):
        done.warnings.append(t("Attenzione: nessuna delle unità della ricostruzione ha una scheda nel sito «{0}»: controlla che sia il sito giusto",
                               "Careful: none of the units of the reconstruction has a form in the site '{0}': check that it is the right site").format(sito))
    with _database(unread):
        period = _period(unit.epoch, bridge, sito, rows)
    if period is None:
        name = unit.epoch.name if unit.epoch else (p.epoch or {}).get("name") or "-"
        done.left_out.append(t("il periodo e la fase: l'epoca «{0}» non è un periodo di questo database",
                               "the period and the phase: the epoch '{0}' is not a period of this database").format(name))
    mine, others, contemporary = _relations(unit, (unit.area, unit.us), matrix, sito, rows, done)
    done.left_out += [t("che è contemporanea di {0}: PyArchInit non ha un rapporto che lo dica, è nell'interpretazione",
                        "that it is contemporary with {0}: PyArchInit has no relation to say it, it is in the interpretation").format(x) for x in contemporary]
    about = [(t("Completa", "Completes"), [x["name"] for x in p.completes]), (t("Poggia su", "Rests on"), [x["name"] for x in p.rests_on]),
             (t("Contemporanea di", "Contemporary with"), contemporary)]
    # the words of the overlay: the privacy rules of the program went over them when it was accepted
    method = ((matrix.documents.get(unit.id) or matrix.documents.get(p.node_id) or {}).get("data") or {}).get("parameters", {}).get("method")
    said = [plain_words(p.method, sites=(sito,)) if method is None else str(method), *(f"{what}: {', '.join(names)}" for what, names in about if names)]
    values = {"node_uuid": unit.node_uuid, "descrizione": unit.description, "d_interpretativa": str(unit.data.get("d_interpretativa") or plain_name(p.name))[:255],
              "interpretazione": ". ".join(x.strip().rstrip(".") for x in said if x.strip()), "rapporti": [row for row, _ in mine]}
    if period is not None:
        values |= {"periodo_iniziale": period[0], "fase_iniziale": period[1] or None}
    try:
        with _database(t("La scheda {0} non si scrive", "The form {0} cannot be written").format(done.name)):
            done.id_us = bridge.create_us(sito, unit.area, unit.us, unit.tipo, **values)
    except FileExistsError:  # written meanwhile by someone else
        with _database(unread):
            rows = bridge.stratigraphic_units(sito)
        return _as_it_is(next(r for r in rows if _place(r) == (unit.area, unit.us, unit.tipo)), unit, matrix, bridge, sito, rows)
    done.relations = [text for _, text in mine]
    _reciprocals(others, bridge, done)
    return done


def _as_it_is(form: dict, unit: Unit, matrix: Matrix, bridge, sito: str, rows: list[dict]) -> Form:
    """A form that was there, and stays so. Of this very hypothesis: the relations it says go on the other forms that
    lack them, as when a writing before stopped half way."""
    out = Form(_called(form), int(form["id_us"]), False)
    if _text(form.get("node_uuid")) != unit.node_uuid:
        out.mine = False
        out.left_out += [t("quella scheda è di un'altra unità della matrice (node_uuid diverso): controlla se è davvero questa ipotesi",
                           "that form is of another unit of the matrix (another node_uuid): check whether it is this hypothesis"),
                         t("i rapporti dell'ipotesi: in una scheda che c'è già non si aggiunge nulla",
                           "the relations of the hypothesis: nothing is added to a form that is already there")]
        return out
    said = _rows(form)
    _, others, _ = _relations(unit, _place(form)[:2], matrix, sito, rows, Form(out.name, 0, False), said)
    _reciprocals(others, bridge, out)
    return out


def _rows(form: dict) -> set[tuple[str, str, str]]:
    """What a form says of the others: word, number and area."""
    from pyarchinit_photogrammetry.pyarchinit.bridge import parse_relationships, relation_word

    return {(relation_word(r[0]), r[1].strip(), r[2].strip() or _place(form)[0]) for r in parse_relationships(form.get("rapporti"))}


def _reciprocals(others: list[tuple], bridge, done: Form) -> None:
    """The relations said on the forms of the other units, each read again and written by its own id: the number, or the
    number and the type, may be of another form. One that says anything of the hypothesis already is left as it is: two
    relations between the same units would contradict each other."""
    from pyarchinit_photogrammetry.pyarchinit.bridge import parse_relationships

    for form, row, text in others:
        name, why = _called(form), ""
        try:
            now = next(iter(bridge.db.query("us_table", id_us=form["id_us"])), None)
            if now is None or (_place(now), _text(now.get("sito")), _text(now.get("node_uuid"))) != \
                    (_place(form), _text(form.get("sito")), _text(form.get("node_uuid"))):
                why = t("nel frattempo è cambiata", "it has changed meanwhile")
            elif not _plain(now.get("rapporti")):
                why = t("i suoi rapporti non sono scritti come li scrive PyArchInit", "its relations are not written as PyArchInit writes them")
            elif (row[0], row[1], row[2]) in _rows(now):
                pass
            elif already := [r[0].strip() for r in parse_relationships(now.get("rapporti"))
                             if (r[1].strip(), r[2].strip() or _place(now)[0]) == (row[1], row[2])]:
                why = t("dice già «{0}» di questa unità, e resta com'è", "it already says '{0}' of this unit, and stays so").format(", ".join(already))
            else:
                if bridge.update_us(now["id_us"], rapporti=[*parse_relationships(now.get("rapporti")), row]) != 1:
                    why = t("non è stata scritta", "it was not written")
                elif not done.created:
                    done.relations.append(text)
        except Exception as exc:  # the form of the hypothesis is written: the rest is said
            log.warning("%s: the relation with %s was not written (%s)", name, done.name, type(exc).__name__)
            why = _cause(exc)
        if why:
            done.left_out.append(t("«{0}» sulla scheda {1}: {2}", "'{0}' on the form {1}: {2}").format(text, name, why))


def _relations(unit: Unit, number: tuple[str, str], matrix: Matrix, sito: str, rows: list[dict], done: Form,
               said: set | None = None) -> tuple[list, list, list]:
    """The relations of ``unit`` in the matrix, ``number`` its area and number in the database: the rows of its own form,
    as ``(row, text)``; those of the other forms, as ``(form, row, text)``; the names of the units of its same time. With
    ``said``, what its form says already (:func:`_rows`), only those. What cannot be said goes into ``done.left_out``."""
    from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit

    first: dict[tuple[str, str], dict] = {}  # the form PyArchInit reads for a number: the first of the area
    for r in rows:
        first.setdefault(_place(r)[:2], r)
    taken = first.get(number)
    if taken is not None and _text(taken.get("node_uuid")) == unit.node_uuid:
        taken = None  # it is its own form
    vocabulary, mine, others, contemporary, seen = words(), [], [], [], set()
    for e in matrix.edges:
        fact = (e.edge_type, e.source, e.target)
        if unit.id not in fact[1:] or fact in seen:
            continue
        seen.add(fact)
        outgoing = e.source == unit.id
        other = matrix.unit(e.target if outgoing else e.source)
        if other is None or other is unit:
            continue
        if e.edge_type == SAME_TIME:
            if other.name not in contemporary:
                contemporary.append(other.name)
            continue
        word = vocabulary.get(e.edge_type)
        if word is None:
            done.left_out.append(t("il rapporto {0} con {1}: PyArchInit non ha una parola per dirlo", "the relation {0} with {1}: PyArchInit has no word for it")
                                 .format(e.edge_type, other.name))
            continue
        back = PyArchInit.INVERSE[word]
        here, theirs = (word, back) if outgoing else (back, word)
        text, reverse = f"{done.name} {here} {other.name}", f"{other.name} {theirs} {done.name}"
        form = _form_of(other, rows)
        if form is None:
            done.left_out.append(t("«{0}»: {1} non ha una scheda in questo database", "'{0}': {1} has no form in this database").format(text, other.name))
            continue
        area, us, _ = _place(form)
        ours, problems = first[(area, us)] is form, []
        if said is not None and (not ours or (here, us, area) not in said):
            continue
        if ours:
            mine.append(([here, us, area, sito], text))
        else:
            problems.append(t("sulla scheda nuova: il numero {0} dell'area {1} si legge come {2}", "on the new form: the number {0} of the area {1} reads as {2}")
                            .format(us, area, _called(first[(area, us)])))
        if taken is not None:
            problems.append(t("sulla scheda {0}: il numero {1} dell'area {2} si legge come {3}", "on the form {0}: the number {1} of the area {2} reads as {3}")
                            .format(_called(form), number[1], number[0], _called(taken)))
        else:
            others.append((form, [theirs, number[1], number[0], sito], reverse))
        if problems:
            done.left_out.append(f"«{text}» " + "; ".join(problems))
    return mine, others, contemporary


__all__ = ["deliver", "to_pyarchinit", "database", "form_there", "Form", "words"]
