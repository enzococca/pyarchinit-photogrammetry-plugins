"""What the user decides of the reconstructions, step by step, without a widget: :mod:`.recon_pane` shows it.

:class:`Steps` holds the link with Blender (:mod:`.recon_link`), gives the assistant its tools, says what to show of each
proposal (:class:`Row`) and carries out what is chosen. The proposals are in the ledger (:mod:`.recon`), read at each step;
kept here are what was last seen in Blender and what the matrix of now refuses; in the settings of the plugin the forms still
to be written and the discarded ones whose objects are still in Blender. What is pressed is done on the project of that moment
(``now``), whatever chunk is open when its turn comes. Every step raises
:class:`.recon_guard.Refused` with a text for the user, and can be asked again. Those said to wait for Blender are not to be
called in the thread of the interface; their ``check()``, called while they wait, raises to give up.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

from . import recon, recon_aspect, recon_picture, site_look
from .inbox import holders, inbox, pending
from .recon import ACCEPTED, DISCARDED, PROPOSED, Ledger, Proposal, live
from .recon_ask import ask
from .recon_back import database, deliver, epoch_name, form_there, to_pyarchinit
from .recon_guard import Refused, even_button, fields, follow_button, leaning_axis, regularity, said, standing_on, to_even, to_follow
from .recon_link import READY, Link
from .recon_originals import of_another, originals, unsure_text
from .recon_tools import assistant_tools, plugin_tool, retouched, retouched_text, shapes
from .scene import _UNSAFE, read_manifest
from .texts import number, t

log = logging.getLogger(__name__)

ASPECT_SECONDS = 240.0  # for the assistant to change the look of the scene: longer, and it is given up
_ASPECT = ("How Blender shows the reconstructions, for the whole scene: the switch 'Aspetto' of the pane of the plugin. on: realistic (Realistico) - each one wears the "
           "masonry of the remains it completes, taken from the photographs of the survey, in daylight - or hypothesis (Ipotesi) - the plain colour of its epoch. Use it when "
           "the user asks to make, see or show the reconstructions realistic, with their stones, masonry or texture, or to go back to the plain colours: not a material of "
           "build, which is not the masonry of the photographs. Only when asked. It shows what is already proposed (recon_propose) or accepted, and changes no shape, volume or "
           "unit. The first time it takes some ten seconds for each unit. The answer says what each reconstruction is made of and, in plain, why one is still shown as a "
           "hypothesis: tell the user.")
REQUEST = 2000  # characters of the request of the user that are recorded
FORMS = "recon_forms_due"  # setting: the accepted proposals whose form in PyArchInit was asked for and not written
LEFT = "recon_left"  # setting: the discarded proposals whose objects were not taken out of Blender


@dataclass
class Project:
    """What the steps work on: the chunk, the folders of its EM project and its matrix, the overlay included, and the document
    of the program, whose chunks may be of the same em.json."""

    chunk: object
    folders: object
    matrix: object
    document: object = None
    read: Callable[[object], object] | None = None  # the matrix of a chunk, as its files are now

    def fresh(self) -> Project:
        """The same project with the matrix read again: the steps before may have written it."""
        return replace(self, matrix=self.read(self.chunk)) if self.read is not None else self

    @property
    def chunks(self) -> list:
        return [self.chunk, *(c for c in getattr(self.document, "chunks", None) or [] if c is not self.chunk)]

    def same(self, other: Project | None) -> bool:
        """Whether ``other`` is the same EM project, also seen from another chunk."""
        return other is not None and other.document is self.document and Path(other.folders.base) == Path(self.folders.base) and \
            getattr(other.matrix, "path", None) == getattr(self.matrix, "path", None)


@dataclass
class Row:
    """A proposal as it is shown. ``lines``: what it is, one thing a line; ``text``: how it was made; ``missing``: what stops
    *Accetta*, in words, ``refused`` why the matrix does, ``where`` the chunk the proxy of an accepted one is in, ``retouch``
    whether something of it can be selected in Blender, ``unsure`` whether an original is not known for sure; ``choices``: what only the user
    decides of how its solids are made, and was not done - "lean", "regular" -, with the text of the button that does it, and ``withheld`` why the buttons are off (a retouch by hand they would take away); ``due``: what an accepted one still lacks (``geometry``, ``form``); ``form``: its form
    in PyArchInit, when it was written, and ``written`` what is known of it now: ``there``, ``gone``, ``elsewhere`` (the database
    connected is another one), "" when nobody looked. The choices are
    ``(value, label)``, the value chosen beside them, None when there is none yet. With *Realistico* on, ``looks`` are the materials it
    may have (:func:`.recon_aspect.choices`), None as long as the photographs are being looked at, ``look`` the one it has by its name and key, and ``plain`` why Blender shows
    it without. ``baked``: whether the proxy of an accepted one has its look for the web site (:mod:`.site_look`)."""

    id: str
    title: str
    accepted: bool
    lines: list[str] = field(default_factory=list)
    text: str = ""
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    refused: str = ""
    where: str = ""
    retouch: bool = False
    unsure: bool = False
    due: list[str] = field(default_factory=list)
    form: dict = field(default_factory=dict)
    written: str = ""
    kinds: list[tuple] = field(default_factory=list)
    kind: str = ""
    epochs: list[tuple] = field(default_factory=list)
    epoch: str | None = None
    areas: list[tuple] = field(default_factory=list)
    area: tuple | None = None
    later: bool = False
    looks: list[dict] | None = None
    look: tuple[str, str] | None = None
    plain: str = ""
    choices: list[tuple[str, str]] = field(default_factory=list)
    withheld: str = ""
    baked: bool = False


def kinds() -> list[tuple[str, str]]:
    return [("USVs", t("USVs - strutturale, poggia su resti", "USVs - structural, rests on remains")),
            ("USVn", t("USVn - non strutturale", "USVn - not structural")),
            ("VSF", t("VSF - reperto speciale virtuale", "VSF - virtual special find"))]


def day(stamp: str) -> str:
    """The day of a date of the ledger, as it is written in the language of the interface."""
    try:
        return datetime.fromisoformat(stamp).strftime(t("%d/%m/%Y", "%Y-%m-%d"))
    except ValueError:
        return stamp[:10]


def in_database(form: dict) -> str:
    """The database a form was written in: its name, and for a file the folder it is in."""
    name, folder = form.get("database") or "-", form.get("database_folder")
    return f"{name} in {folder}" if folder else name


def was_written(form: dict) -> str:
    """When a form was written, and in which database, for who cannot say whether it is still there."""
    text = t("La scheda {0} era stata scritta il {1} in PyArchInit", "The form {0} had been written on {1} in PyArchInit").format(form["name"], day(form["date"]))
    return text + (f" (database {in_database(form)})" if form.get("database") else "")


def _names(refs: list[dict]) -> str:
    return ", ".join(r["name"] for r in refs)


class Steps:
    """``project() -> Project | None``: the chunk open now, None without an EM project; ``settings`` and ``save``: those of
    the plugin; ``asked() -> (request, provider, model)``: of the conversation of the assistant, "" what is not known;
    ``bridge()``: the PyArchInit database the program is connected to, or None."""

    def __init__(self, project: Callable[[], Project | None], link: Link, settings: dict, save: Callable[[], None] = lambda: None,
                 asked: Callable[[], tuple[str, str, str]] = lambda: ("", "", ""), proposed: Callable[[], None] = lambda: None,
                 bridge: Callable[[], object] = lambda: None):
        self.project, self.link, self.settings, self._save, self._asked = project, link, settings, save, asked
        self._proposed, self.bridge = proposed, bridge
        self._checked: tuple[str, dict] = ("", {})  # the database last looked into, and which of the forms written there are there
        self._meanwhile: list[tuple[str, str]] = []  # the forms written since the last look began, as (database, proposal)
        self._forms = threading.Lock()  # of these two: the look and the writing are in two threads
        self._seen: tuple[Path, dict] | None = None  # the EM project of the last look at Blender, and what there was
        self._refused: dict[str, str] = {}  # why the matrix of now refuses a pending one, by its id
        self._looks: dict[tuple, tuple[list[dict], str]] = {}  # by the EM project and the proposal, its materials and the one it has
        self._plain: dict[tuple, str] = {}  # by the same, why Blender shows it as a hypothesis though Realistico is on

    # -- Blender --------------------------------------------------------------------------------

    def elsewhere(self, now: Project | None = None) -> bool:
        """Whether the Blender opened here is on another project than ``now``, the one of the chunk."""
        now = now or self.project()
        return self.link.base is not None and self.link.process is not None and (now is None or Path(now.folders.base) != self.link.base)

    @property
    def linked(self) -> bool:
        """Whether the Blender of this project is there and answers."""
        return self.link.state == READY and not self.elsewhere()

    def session(self, project: Project | None = None):
        """The session with the Blender of this project, with its matrix as it is now; raises when there is none."""
        session, now = self.link.session, project or self.project()
        if session is None or self.link.state != READY:
            raise Refused(t("Blender non è collegato: aprilo da questo pannello", "Blender is not connected: open it from this pane"))
        if now is None or self.elsewhere(now):
            raise Refused(t("Blender è aperto su un altro progetto EM: aprilo di nuovo da qui",
                            "Blender is open on another EM project: open it again from here"))
        session.matrix = now.matrix
        return session

    def tools(self, document) -> list:
        """The tools of the assistant for one request of the user: none without a Blender to build in. Called in the thread of
        the assistant."""
        try:
            session = self.session()
        except Refused:
            return []
        session.request, session.provider, session.model = self._asked()
        session.propose = lambda given: self._record(session, given)
        session.dressed = self._proposed
        return [*assistant_tools(session), self._aspect_tool()]

    def _aspect_tool(self):
        """The switch *Ipotesi | Realistico* for the assistant."""
        names = {recon_aspect.REALISTIC: t("Realistico", "Realistic"), recon_aspect.HYPOTHESIS: t("Ipotesi", "Hypothesis")}

        def run(arguments: dict) -> dict:
            try:
                return self._aspect(arguments)
            except Cancelled:
                return {"error": t("L'aspetto Realistico non è pronto dopo {0:g} secondi: lasciato com'era. Di' all'utente di premere «Realistico» nel pannello del plugin",
                                   "The Realistic look is not ready after {0:g} seconds: left as it was. Tell the user to press 'Realistic' in the pane of the plugin").format(ASPECT_SECONDS)}
            except Refused as exc:
                return {"error": str(exc)}

        return plugin_tool("aspect", _ASPECT, {"type": "object", "properties": {"on": {"type": "string", "enum": [*names]}}, "required": ["on"], "additionalProperties": False}, run,
                           lambda arguments, answer: None if answer.get("already") else t("aspetto «{0}» in Blender", "look '{0}' in Blender").format(names[answer["on"]]))

    def _aspect(self, arguments: dict) -> dict:
        """:meth:`set_aspect` as the assistant asks it, in its thread: what it answers."""
        ways = (recon_aspect.REALISTIC, recon_aspect.HYPOTHESIS)
        if "on" not in fields(arguments, {"on": said(lambda v: v in ways, " o ".join(ways), " or ".join(ways))}, "aspect"):
            raise Refused(t("aspect: manca «on» ({0})", "aspect: 'on' is missing ({0})").format(", ".join(ways)))
        now, on = self._now(), arguments["on"]
        there = [p for p in Ledger(now.folders).all() if live(p) and self._here(p, now.matrix)]
        if not there and not self.realistic:
            raise Refused(t("Non c'è ancora una ricostruzione proposta: costruiscila e proponila (recon_propose), poi cambia l'aspetto",
                            "No reconstruction is proposed yet: build it and propose it (recon_propose), then change the look"))
        if (on == recon_aspect.REALISTIC) == self.realistic:
            return {"on": on, "already": True}
        progress = Progress()
        late = threading.Timer(ASPECT_SECONDS, progress.cancel)
        late.daemon = True
        late.start()
        try:
            why = self.set_aspect(on == recon_aspect.REALISTIC, progress, now)
        finally:
            late.cancel()
            self._proposed()  # the pane shows what is so now
        rows, base = [], Path(now.folders.base)
        for p in there if on == recon_aspect.REALISTIC else ():
            look, plain = self._looks.get((base, p.id), ([], ""))[1], self._plain.get((base, p.id))
            rows.append({"name": p.name, **({"made_of": recon_aspect.name_of(look, now.matrix)} if look else {}), **({"plain": plain} if plain else {})})
        return {"on": on, **({"reconstructions": rows} if rows else {}), **({"warning": why} if why else {})}

    def _record(self, session, given: dict) -> dict:
        answer = session._record(given)
        if (seen := self._seen) is not None:  # measured just now: they are there, whatever the last look saw
            self._seen = (seen[0], {**seen[1], "there": [*dict.fromkeys([*seen[1]["there"], *(given.get("objects") or [])])]})
        self._proposed()
        return answer

    @property
    def seen(self) -> dict | None:
        """What the Blender of this project had at the last look; None: not known."""
        seen = self._seen
        now = self.project() if seen is not None else None
        return seen[1] if now is not None and seen[0] == Path(now.folders.base) else None

    def forget(self) -> None:
        """Blender is gone: what was seen there says nothing any more."""
        self._seen = None

    def look(self) -> None:
        """What is in Blender now, for the rows and for the environment. It waits for Blender."""
        try:
            session = self.session()
            self._seen = (Path(session.folders.base), session.state())
        except Refused as exc:
            log.debug("Blender not looked at: %s", exc)
            self._seen = None
            return
        self._shaped(session)
        if self._kept(LEFT):  # those that are gone are done with: the name may be given to another object
            there = {*self._seen[1]["there"]}
            for p in Ledger(session.folders).all():
                if p.id in self._kept(LEFT) and not there & {*p.objects}:
                    self._drop(LEFT, p.id)

    def _shaped(self, session) -> None:
        """The ledger as the solids of the proposals are in Blender: an undo there takes back what the user chose on a card. Of the accepted
        ones only what the card says of how they were raised: their measures and their document are those of what was last sent."""
        found = self._seen[1].get("shaped") or {}
        for p in Ledger(session.folders).all():
            if p.state not in (PROPOSED, ACCEPTED) or not p.objects or not {*p.objects} <= {*self._seen[1]["there"]}:
                continue
            made = shapes({n: found[n] for n in p.objects if n in found})  # none, when a change took away what was said of them
            if made.get("regular", []) != p.regular or made.get("axis", []) != p.axis or made.get("stands", []) != p.stands:
                try:
                    if p.state == ACCEPTED:
                        recon.remade(p, session.folders, made, paper=False)
                    else:
                        now = self._seen[1].get("built") or {}
                        recon.reshaped(p, session.folders, {**made, "measures": session.measures(p.objects), "built": {n: now[n] for n in p.objects if n in now}})
                except Refused as exc:
                    log.debug("%s not brought up to date: %s", p.name, exc)

    # -- what is shown --------------------------------------------------------------------------

    def rows(self) -> list[Row]:
        """The proposals of the site that are pending, then the accepted ones. Raises when the ledger cannot be read."""
        now = self.project()
        if now is None:
            return []
        seen, linked = self.seen, self.linked
        every = Ledger(now.folders).all()
        mine = [p for p in every if p.state in (PROPOSED, ACCEPTED) and self._here(p, now.matrix)]
        standing = {p.id: p.objects for p in every if live(p)}
        rows = [self._row(p, now, seen, linked, standing) for p in sorted(mine, key=lambda p: p.state == ACCEPTED)]
        if recon_aspect.aspect(now.folders) == recon_aspect.REALISTIC:
            for row in rows:
                key = Path(now.folders.base), row.id
                row.looks, has = self._looks.get(key) or (None, "")
                row.look = (recon_aspect.name_of(has, now.matrix), has) if has else None
                row.plain = self._plain.get(key, "")
        return rows

    @staticmethod
    def _here(p: Proposal, matrix) -> bool:
        """The folder may be of several sites: one of another is for when its em.json is linked."""
        try:
            if matrix is not None:
                recon._same_site(p, matrix)
        except Refused:
            return False
        return True

    def _row(self, p: Proposal, now: Project, seen: dict | None, linked: bool, standing: dict) -> Row:
        accepted = p.state == ACCEPTED
        held = self._entries(p, now)
        entry = held[0][1] if held else {}
        row = Row(p.id, f"{p.unit} - {p.name}" if p.unit else p.name, accepted, text=p.method, warnings=list(p.warnings), kind=p.node_type,
                  epoch=p.epoch["id"] if p.epoch else None, area=(p.area, p.graph_id) if p.area is not None else None, later=p.later)
        what = [p.node_type, p.epoch["name"] if p.epoch else "", t("area {0}", "area {0}").format(p.area) if p.area else ""]
        about = [t("Completa: {0}", "Completes: {0}").format(_names(p.completes)) if p.completes else "",
                 t("poggia su: {0}", "rests on: {0}").format(_names(p.rests_on)) if p.rests_on else "",
                 t("con i resti dentro", "with the remains inside") if p.part == "whole" else "",
                 t("aggiunta posteriore", "later addition") if p.later and accepted else ""]
        row.lines = [x for x in ((" · ".join(w for w in what if w) if accepted else ""), " · ".join(a for a in about if a), self._size(p, entry),
                                 *map(regularity, p.regular), *map(leaning_axis, p.axis), *map(standing_on, p.stands),
                                 t("Richiesta: «{0}»", "Request: '{0}'").format(" ".join(p.request.split())[:300]) if p.request else "") if x]
        called, unsure = {n: n for n in p.objects}, {}
        if seen is not None:
            called, unsure = originals(p.objects, p.id, {n: seen["marks"].get(n, {}) for n in seen["there"]},
                                       {k: v for k, v in standing.items() if k != p.id})
        row.lines += [t("«{0}» ora si chiama «{1}»", "'{0}' is now called '{1}'").format(k, n) for k, n in called.items() if k != n]
        gone = [n for n in p.objects if n not in called and n not in unsure]
        unseen = [n for n in called.values() if seen is not None and n in seen["unseen"]]
        row.retouch, row.unsure = linked and bool(called) and not unsure, bool(unsure)
        if unseen:
            row.warnings.insert(0, t("Nascosto in Blender: {0}. Finché resta nascosto l'ipotesi non si vede, e la sua geometria non si può portare nel chunk",
                                     "Hidden in Blender: {0}. As long as it is hidden the hypothesis is not seen, and its geometry cannot be brought into "
                                     "the chunk").format(", ".join(unseen)))
        for n, candidates in unsure.items():
            row.warnings.insert(0, unsure_text(n, candidates))
        if gone:
            row.warnings.insert(0, t("Non più in Blender: {0}", "No longer in Blender: {0}").format(", ".join(gone)) +
                                self._replaced([*called.values()], self._nodes(p, now) & {*seen["copies"]}))
        if accepted:
            row.form, row.written = dict(p.form), self._written(p)
            row.where = getattr(held[0][0], "label", "") if held else ""
            row.baked = isinstance(entry.get("look"), dict)
            row.due = [*([] if entry else ["geometry"]), *(["form"] if p.id in self._due() else [])]
            return row
        row.kinds = kinds()
        # a button makes a solid again by the call it bears: none for one that has it no more, or never had it; without Blender, as the ledger has it
        offered = None if seen is None else {what for n in called.values() for what in seen.get("choices", {}).get(n, ())}
        row.choices = [(what, text) for what, text in (*(("lean", follow_button(m)) for m in p.axis if to_follow(m)), *(("regular", even_button(m)) for m in p.regular if to_even(m)))
                       if offered is None or what in offered]
        if seen is not None and (edited := retouched(called.values(), {called[k]: v for k, v in p.built.items() if k in called}, seen.get("built") or {})):
            row.withheld = retouched_text(edited)
        row.refused = self._refused.get(p.id, "")
        row.missing = [{"epoch": t("l'epoca", "the epoch"), "area": t("l'area", "the area")}[k] for k in p.to_choose]
        if gone or unsure:
            row.missing.append(t("gli oggetti in Blender", "the objects in Blender"))
        if now.matrix is None or now.matrix.path is None:
            row.missing.append(t("l'em.json del sito", "the em.json of the site"))
        if now.matrix is not None:
            names = set()
            for e in now.matrix.epochs:
                here = p.graph_id not in now.matrix.graphs or p.graph_id in e.graphs
                if (here and e.name not in names) or e.id == row.epoch:
                    names.add(e.name)
                    row.epochs.append((e.id, e.name))
            try:
                found = recon.places(p, now.matrix)
            except Refused as exc:
                found = []
                row.warnings.append(str(exc))
            several = len({g for _, g in found}) > 1
            row.areas = [((a, g), (a or "-") + (f" ({g.split('|')[-1]})" if several else "")) for a, g in found]
        return row

    @staticmethod
    def _replaced(left: list[str], copy: set[str]) -> str:
        """What stands in Blender for the objects that are gone: the proxy of the program, when the live link brought it."""
        if not copy:
            return ""
        if not left:
            # two steps of undo: the link made one of its own when it brought the copy
            return t(". Al posto degli originali c'è la copia del programma, in «PPG Proxy»: per rimetterli premi Ctrl+Z due volte in Blender (la "
                     "prima toglie la copia)", ". In the place of the originals there is the copy of the program, in 'PPG Proxy': to bring them "
                     "back press Ctrl+Z twice in Blender (the first takes the copy away)")
        text = t(". Resta {0}", ". {0} is left") if len(left) == 1 else t(". Restano {0}", ". {0} are left")
        return text.format(", ".join(left)) + t(", insieme alla copia del programma, che è intera («PPG Proxy»): si sovrappongono",
                                                ", together with the copy of the program, which is whole ('PPG Proxy'): they overlap")

    @staticmethod
    def _size(p: Proposal, entry: dict) -> str:
        """Height, footprint and volume, each said to be rough when it is."""
        about = t("circa {0}", "about {0}") if p.approximate else "{0}"

        def said(value, unit: str) -> str:
            return about.format(f"{number(value)} {unit}")

        volume = entry.get("volume_m3") if entry else p.volume
        if entry and entry.get("unchecked"):
            last = t("volume {0} m³, non controllato", "volume {0} m³, not checked").format(number(volume or 0))
        elif volume and (not entry or entry.get("closed", True)):
            last = t("volume {0}", "volume {0}").format(said(volume, "m³"))
        else:
            last = t("volume non misurato: una superficie è aperta", "volume not measured: a surface is open")
        return " · ".join([t("Altezza {0}", "Height {0}").format(said(p.height, "m"))] * (p.height is not None) +
                          [t("ingombro {0}", "footprint {0}").format(said(p.footprint, "m²"))] * (p.footprint is not None) + [last])

    @staticmethod
    def _nodes(p: Proposal, now: Project) -> set[str]:
        """The ids the unit of an accepted reconstruction has, in the overlay and in the em.json."""
        return {p.node_id, now.matrix.aliases.get(p.node_id) if now.matrix is not None else None} - {None, ""}

    @classmethod
    def _entries(cls, p: Proposal, now: Project) -> list[tuple]:
        """The proxy of an accepted reconstruction, as ``(chunk, entry)``: in the chunk of now first, else in another of the
        document."""
        return holders(now.chunks, cls._nodes(p, now))

    # -- what is chosen -------------------------------------------------------------------------

    def _now(self, now: Project | None = None) -> Project:
        """``now``, the project of when a button was pressed, else the one open; with its matrix of this moment."""
        now = now.fresh() if now is not None else self.project()
        if now is None:
            raise Refused(t("Il chunk non ha un progetto EM: collega l'em.json del sito", "The chunk has no EM project: link the em.json of the site"))
        return now

    def proposal(self, key: str, now: Project) -> Proposal:
        p = Ledger(now.folders).get(key)
        if p is None:
            raise Refused(t("La proposta non c'è più nel registro", "The proposal is no longer in the ledger"))
        return p

    def choose(self, key: str, **what) -> None:
        now = self._now()
        recon.choose(self.proposal(key, now), now.matrix, now.folders, **what)
        self.recompute()

    def recompute(self, now: Project | None = None) -> None:
        """The relations of the pending proposals worked out again on the matrix of now, which writes their warnings. One that
        the matrix refuses has the reason on its row."""
        now = now.fresh() if now is not None else self.project()
        if now is None or now.matrix is None:
            return
        for p in Ledger(now.folders).all():
            if p.state == PROPOSED and self._here(p, now.matrix):
                try:
                    recon.choose(p, now.matrix, now.folders)
                    self._refused.pop(p.id, None)
                except Refused as exc:
                    self._refused[p.id] = str(exc)

    def accept_all(self, keys: list[str], forms=(), check=None, now: Project | None = None) -> dict:
        """:meth:`accept` of each of ``keys``, with no look baked: :meth:`bake_looks` does them together once their proxies are in the chunk, so that
        all share the room and none is baked twice. One that goes wrong does not stop the others; given up, it ends with the one it is at, and no look is to be baked then. Returns ``accepted``, the ids, ``why``,
        what went wrong by name, and whether it was ``stopped``."""
        now, accepted, why, stopped = self._now(now), [], {}, False

        def taken(key: str) -> bool:  # into the matrix before it went wrong: its objects are still to come
            p = next((p for p in Ledger(now.folders).all() if p.id == key), None)
            return p is not None and p.state == ACCEPTED

        later = t("Accettata, ma i suoi oggetti non sono arrivati: «Riprova» sulla sua scheda", "Accepted, but its objects did not come: 'Retry' on its card")
        for key in keys:
            name = key
            try:
                if check is not None:
                    check()
                name = self.proposal(key, now).name
                if said := self.accept(key, key in forms, check, now, look=False):
                    why[name] = said
                accepted.append(key)
            except Cancelled:
                stopped = True
                if taken(key):
                    accepted.append(key)
                    why[name] = later
                break
            except Refused as exc:
                why[name] = str(exc)
            except Exception as exc:  # a disk that is full, a file in use: said of this one, and the others go on
                log.exception("%s not accepted as it should", name)
                why[name] = t("errore imprevisto ({0}): i particolari sono nel registro", "unexpected error ({0}): the details are in the log").format(type(exc).__name__)
                if taken(key):
                    accepted.append(key)
                    why[name] += ". " + later
        return {"accepted": accepted, "why": why, "stopped": stopped}

    def accept(self, key: str, form: bool = False, check=None, now: Project | None = None, look: bool | None = None) -> str:
        """The proposal into the matrix, then its objects into the inbox of the project, from where the chunk takes them;
        ``form``: its form is to be written too, which is remembered before Blender is asked; ``look`` as in :meth:`deliver`. Returns
        why the objects did not come, "" when they did: the reconstruction is accepted all the same. It waits for Blender."""
        now = self._now(now)
        recon.accept(self.proposal(key, now), now.matrix, now.folders, document=now.document)
        if form:
            self.ask_form(key)
        self.recompute(now)
        why = self.renew(key, check, now, look)
        return t("La ricostruzione è accettata. {0}", "The reconstruction is accepted. {0}").format(why) if why else ""

    def renew(self, key: str, check=None, now: Project | None = None, look: bool | None = None) -> str:
        """:meth:`deliver`, with the reason why it did not arrive returned, "" when it did."""
        try:
            self.deliver(key, check=check, now=now, look=look)
        except Refused as exc:
            return t("La geometria non è arrivata: {0}\nRimedia, poi premi Riprova.",
                     "The geometry did not arrive: {0}\nMend it, then press Retry.").format(exc)
        return ""

    def deliver(self, key: str, check=None, now: Project | None = None, look: bool | None = None) -> None:
        """The objects of an accepted reconstruction, as they are now in Blender, into the inbox; with *Realistico* on its look for
        the web site too (:func:`.recon_back.deliver`), unless ``look`` is False. It waits for Blender."""
        now = self._now(now)
        deliver(self.proposal(key, now), self.session(now), check, look, self._areas(now) if self.realistic and look is not False else None)

    def _areas(self, now: Project) -> dict[str, float]:
        """The surfaces of the accepted hypotheses in the chunk: their looks share what the site takes, also when only one is baked."""
        return {p.id: site_look.surface(held[0][0].data_dir / str(held[0][1].get("file")), recon_aspect.look_of(held[0][0], p, now.matrix) in recon_aspect.PALETTE,
                                        bool(p.stands)) for p in Ledger(now.folders).all()
                if p.state == ACCEPTED and self._here(p, now.matrix) and (held := self._entries(p, now))}

    def bake_looks(self, keys: list[str] | None, check=None, now: Project | None = None) -> dict:
        """The looks for the web site of the accepted hypotheses ``keys`` - all those of the site when None - baked by Blender into
        the inbox, from where :func:`.inbox.take` brings each beside its proxy. Only of one whose proxy is in a chunk, with *Realistico*
        on, and whose solids are as they were sent: a look is of the geometry in the chunk. Returns ``baked``, the units, and
        ``refused``, why the others were not, by unit. It waits for Blender."""
        now = self._now(now)
        chosen = [p for p in Ledger(now.folders).all() if p.state == ACCEPTED and self._here(p, now.matrix) and (keys is None or p.id in keys)]
        baked, refused = [], {}
        if not chosen:
            return {"baked": baked, "refused": refused}
        if recon_aspect.aspect(now.folders) != recon_aspect.REALISTIC:
            off = t("Accendi «Realistico» per prepararlo", "Turn on 'Realistic' to prepare it")
            return {"baked": baked, "refused": {p.unit: off for p in chosen}}
        session = self.session(now)
        shift = (read_manifest(now.folders.base) or {}).get("shift")
        if not (isinstance(shift, list) and len(shift) == 3):
            raise Refused(t("La scena di Blender non è collegata al progetto EM: aggiornala dal pannello PPG, poi riprova",
                            "The Blender scene is not linked to the EM project: update it from the PPG panel, then try again"))
        seen = session.state()
        standing = {p.id: p.objects for p in Ledger(now.folders).all() if live(p)}
        side = site_look.sides(self._areas(now))
        for p in chosen:
            if not self._entries(p, now):
                refused[p.unit] = t("la sua geometria non è nel chunk: premi prima «Riprova»", "its geometry is not in the chunk: press 'Retry' first")
                continue
            called, unsure = originals(p.objects, p.id, {n: seen["marks"].get(n, {}) for n in seen["there"]},
                                       {k: v for k, v in standing.items() if k != p.id})
            gone = [n for n in p.objects if n not in called and n not in unsure]
            if unsure or gone:  # a look of a part of it
                refused[p.unit] = unsure_text(*next(iter(unsure.items()))) if unsure else \
                    t("Non più in Blender: {0}", "No longer in Blender: {0}").format(", ".join(gone))
                continue
            edited = retouched(called.values(), {called[k]: v for k, v in p.built.items() if k in called}, seen.get("built") or {})
            if edited:
                refused[p.unit] = t("{0} è stato cambiato in Blender dopo che è stato mandato nel chunk: premi prima «Aggiorna da Blender», perché "
                                    "l'aspetto sia di quella forma", "{0} was changed in Blender after it was sent to the chunk: press 'Update from "
                                    "Blender' first, so that the look is of that shape").format(", ".join(f"«{n}»" for n in edited))
                continue
            stem = _UNSAFE.sub("_", p.unit)
            try:
                site_look.ask_bake(now.folders, p, [called[n] for n in p.objects if n in called], stem, shift, epoch_name(p, now.matrix), check, side[p.id])
            except Refused as exc:
                refused[p.unit] = str(exc)
                continue
            baked.append(p.unit)
        return {"baked": baked, "refused": refused}

    # -- the looks ------------------------------------------------------------------------------

    @property
    def realistic(self) -> bool:
        """Which of the two is on; a ledger that cannot be read, which :meth:`rows` says, is *Ipotesi*."""
        now = self.project()
        try:
            return now is not None and recon_aspect.aspect(now.folders) == recon_aspect.REALISTIC
        except Refused:
            return False

    def context_looks(self) -> dict[str, str]:
        """The materials of the objects of the environment, by their name."""
        now = self.project()
        try:
            return recon_aspect.context(now.folders) if now is not None else {}
        except Refused:
            return {}

    def follow_looks(self, now: Project, progress=None) -> None:
        """The materials each hypothesis may have, and in the manifest those they have: nothing to do with *Ipotesi* on and an
        environment without materials. Not to be called in the thread of the interface: the photographs are looked at."""
        on = recon_aspect.aspect(now.folders) == recon_aspect.REALISTIC
        if not on and not recon_aspect.context(now.folders) and not recon_aspect.told(now.folders):
            return
        left = recon_aspect.update(now.chunk, now.folders, now.matrix, progress)["left"]
        base = Path(now.folders.base)
        for p in Ledger(now.folders).all() if on else ():
            if live(p) and self._here(p, now.matrix):
                rows = recon_aspect.choices(now.chunk, p, now.matrix, getattr(progress, "check", None) or (lambda: None))
                self._looks[base, p.id] = rows, recon_aspect.look_of(now.chunk, p, now.matrix, rows)
                self._plain[base, p.id] = left.get(p.id, "")

    def looks_failed(self, now: Project, why: str) -> None:
        """The photographs could not be looked at: the hypotheses nothing is known of have the palette alone, and ``why``, rather than
        wait for ever."""
        base = Path(now.folders.base)
        palette = [{"key": k, "name": recon_aspect.name_of(k, now.matrix), "usable": True, "note": ""} for k in recon_aspect.PALETTE]
        try:
            every = Ledger(now.folders).all()
        except Refused:  # the rows say it
            return
        for p in every:
            if live(p) and self._here(p, now.matrix) and (base, p.id) not in self._looks:
                self._looks[base, p.id] = palette, p.look or ("plaster" if p.volume else "ground")
                self._plain[base, p.id] = why

    def _dress(self, now: Project, progress, back: Callable[[], None]) -> str:
        """What was chosen, in Blender: returns what to say when it has not shown it yet. ``back``: takes the choice back, when it is
        given up before Blender knew of it."""
        try:
            self.follow_looks(now, progress)
        except BaseException:
            back()
            raise
        progress(0.95, t("Aspetto Blender...", "Waiting for Blender..."))
        try:
            ask(now.folders, {"what": "look"}, progress.check)
        except Refused as exc:
            return t("L'aspetto è scelto, ma Blender non lo mostra ancora. {0}", "The look is chosen, but Blender does not show it yet. {0}").format(exc)
        except Cancelled:  # the choice is made and kept: what is said is what Blender shows
            return t("L'aspetto è scelto, ma Blender non lo mostra ancora: non si è aspettato che lo facesse. Premi di nuovo il pulsante per mostrarlo",
                     "The look is chosen, but Blender does not show it yet: it was not waited for. Press the button again to show it")
        return ""

    def set_aspect(self, realistic: bool, progress, now: Project | None = None) -> str:
        """*Realistico* or *Ipotesi*, for the whole scene. Returns what to say, "" when Blender shows it. It waits for Blender."""
        now = self._now(now)
        self.session(now)
        before = recon_aspect.aspect(now.folders)
        recon_aspect.set_aspect(now.folders, recon_aspect.REALISTIC if realistic else recon_aspect.HYPOTHESIS)
        return self._dress(now, progress, lambda: recon_aspect.set_aspect(now.folders, before))

    def set_look(self, key: str, look: str, progress, now: Project | None = None) -> str:
        """What a hypothesis is made of. Returns what to say, "" when Blender shows it. It waits for Blender."""
        now = self._now(now)
        self.session(now)
        before = self.proposal(key, now)
        recon_aspect.set_look(now.folders, key, look)
        return self._dress(now, progress, lambda: recon_aspect.put_back(now.folders, before))

    def set_context(self, names: list[str], look: str | None, progress, now: Project | None = None) -> str:
        """What objects of the environment are made of, None: nothing of these. As :meth:`set_look`."""
        now = self._now(now)
        self.session(now)
        return self._dress(now, progress, recon_aspect.set_context(now.folders, dict.fromkeys(names, look)))

    def picture(self, size: int, path: Path, over: bool, progress, now: Project | None = None) -> None:
        """What Blender shows into ``path``, with its caption. It waits for Blender."""
        now = self._now(now)
        self.session(now)
        progress(0.1, t("Aspetto Blender...", "Waiting for Blender..."))
        recon_picture.save(now.folders, Ledger(now.folders).all(), now.matrix, size, path, progress.check, over)

    # -- the objects in Blender -----------------------------------------------------------------

    def retouch(self, key: str, now: Project | None = None) -> None:
        """Its objects selected and framed in Blender, for which it waits."""
        now = self._now(now)
        p = self.proposal(key, now)
        self.session(now).select(p.objects, proposal=p.id if p.state == ACCEPTED else "")

    def follow(self, key: str, what: str, check=None, now: Project | None = None) -> None:
        """The solids of a pending proposal made again as the user chose with a button of its card: ``what`` is "lean", to follow the
        remains, or "regular", for a plan made regular. It waits for Blender."""
        now = self._now(now)
        p = self.proposal(key, now)
        if p.state != PROPOSED:
            raise Refused(t("La proposta «{0}» non è più da decidere", "The proposal '{0}' is no longer to be decided").format(p.name))
        made = self.session(now).rebuild(p.objects, what, check, built=p.built)
        recon.reshaped(p, now.folders, made)
        self.recompute(now)

    def discard(self, key: str, now: Project | None = None) -> list[str]:
        """The proposal is not wanted: the objects that may go from Blender, remembered until they do (:meth:`remove`)."""
        now = self._now(now)
        objects = recon.discard(self.proposal(key, now), now.folders)
        if objects:
            self._keep(LEFT, key)
        self.recompute(now)
        return objects

    def left(self) -> dict[str, list[str]]:
        """The objects of the discarded proposals that are still in Blender, by the id of the proposal. None of a proposal
        that stands: the name may be of another object by now."""
        now, seen = self.project(), self.seen
        kept = self._kept(LEFT)
        if not kept or now is None or seen is None:
            return {}
        rows = Ledger(now.folders).all()
        standing = {p.id for p in rows if live(p)}
        taken = {n for p in rows if live(p) for n in p.objects} | {n for n, m in seen["marks"].items() if of_another(n, m, "", standing)}
        out = {p.id: [n for n in p.objects if n in seen["there"] and n not in taken] for p in rows if p.id in kept and p.state == DISCARDED}
        return {k: v for k, v in out.items() if v}

    def remove(self, keys: list[str], check=None, now: Project | None = None) -> str:
        """The objects of discarded proposals out of Blender, in one step of undo. Returns what to say of those that stay. It
        waits for Blender."""
        now = self._now(now)
        rows = Ledger(now.folders).all()
        taken = {n for p in rows if live(p) for n in p.objects}
        _, stay = self.session(now).remove([n for p in rows if p.id in keys and p.state == DISCARDED for n in p.objects if n not in taken], check)
        for key in keys:
            self._drop(LEFT, key)
        return t("Restano in Blender, perché non sono più soltanto in «PPG Ricostruzioni»: {0}",
                 "These stay in Blender, as they are no longer only in 'PPG Ricostruzioni': {0}").format(", ".join(stay)) if stay else ""

    def withdraw(self, key: str, now: Project | None = None) -> str:
        """An accepted reconstruction out of the matrix and its proxy out of the chunk that has it, whichever it is. Returns what
        remains, in words."""
        now = self._now(now)
        p = self.proposal(key, now)
        held = self._entries(p, now)
        unit = recon.withdraw(p.node_id, now.folders, matrix=now.matrix)
        self.give_up_form(p.id)
        self._drop_waiting(p, now)
        said = []
        for chunk, entry in held:
            site_look.drop(chunk, entry)  # the look made for the web site, with its files
            chunk.meta["proxies"] = [e for e in chunk.meta["proxies"] if e is not entry]
            if str(entry.get("file")).casefold() in {str(e.get("file")).casefold() for e in chunk.meta["proxies"]}:
                continue  # the solid of another unit too
            try:
                folder = Path(chunk.data_dir).resolve()
                file = (folder / str(entry.get("file") or "-")).resolve()
                if folder in file.parents:  # the entry says where: nothing outside the chunk is deleted on its word
                    file.unlink(missing_ok=True)
                else:
                    log.warning("the file of %s is not in the folder of its chunk: left where it is", p.unit)
            except (OSError, ValueError) as exc:
                log.warning("the file of %s was not deleted: %s", p.unit, exc)
            if entry.get("id_media"):
                said.append(t("Il suo modello pubblicato in PyArchInit resta lì.", "Its model published in PyArchInit stays there."))
        state = self._written(p)
        if unit is not None or state == "there":
            said.insert(0, t("La scheda {0} resta in PyArchInit: da qui non si cancella mai. Se non serve più, eliminala lì.",
                             "The form {0} stays in PyArchInit: it is never deleted from here. If it is no longer needed, delete it there.")
                        .format(p.form.get("name") or unit.name))
        elif p.form and state != "gone":
            said.insert(0, was_written(p.form) + t(": da qui non si cancella mai. Se c'è ancora e non serve più, eliminala lì.",
                                                   ": it is never deleted from here. If it is still there and no longer needed, delete it there."))
        self.recompute(now)
        return "\n".join(said)

    @staticmethod
    def _drop_waiting(p: Proposal, now: Project) -> None:
        """What was delivered and not yet taken into the chunk: its geometry and its look."""
        import json

        folder = inbox(now.folders)
        looks = sorted(folder.glob(f"*{site_look.MARK}.json")) if folder.is_dir() else []
        for desc in [*pending(now.folders), *looks]:
            try:
                if json.loads(desc.read_text(encoding="utf-8")).get("proposal") == p.id:
                    for f in (desc, desc.with_suffix(".glb"), *([desc.with_suffix(".png")] if desc in looks else [])):
                        f.unlink(missing_ok=True)
            except (OSError, ValueError, AttributeError) as exc:
                log.warning("%s not read: %s", desc.name, exc)

    # -- PyArchInit -----------------------------------------------------------------------------

    def _kept(self, setting: str) -> list[str]:
        return [x for x in self.settings.get(setting) or [] if isinstance(x, str)]

    def _keep(self, setting: str, key: str) -> None:
        if key not in self._kept(setting):
            self.settings[setting] = [*self._kept(setting), key]
            self._save()

    def _drop(self, setting: str, key: str) -> None:
        if key in self._kept(setting):
            self.settings[setting] = [x for x in self._kept(setting) if x != key]
            self._save()

    def _due(self) -> list[str]:
        return self._kept(FORMS)

    def ask_form(self, key: str) -> None:
        """The form of this one is to be written: remembered until it is."""
        self._keep(FORMS, key)

    def give_up_form(self, key: str) -> None:
        self._drop(FORMS, key)

    def _written(self, p: Proposal) -> str:
        """What is known of the form of ``p`` (:class:`Row`)."""
        here = database(self.bridge()).get("id") if p.form else None
        if here is None:
            return ""
        if p.form.get("database_id") not in (None, here):
            return "elsewhere"
        there = self._checked[1].get(p.id) if self._checked[0] == here else None
        return "" if there is None else "there" if there else "gone"

    def check_forms(self) -> None:
        """Whether the forms written in the database connected now are still there. It waits for the database."""
        now, bridge = self.project(), self.bridge()
        here = database(bridge).get("id")
        if now is None or here is None:
            return
        with self._forms:
            self._meanwhile = []
        found = {p.id: form_there(self._nodes(p, now), p.form["site"], bridge) for p in Ledger(now.folders).all()
                 if p.state == ACCEPTED and p.form and p.form.get("database_id") in (None, here)}
        with self._forms:  # what was written while the database was asked is newer than its answer
            if all(where == here for where, _ in self._meanwhile):
                self._checked = (here, {**found, **{key: True for _, key in self._meanwhile}})

    def site(self, key: str, now: Project | None = None) -> str:
        """The site of the proposal, when the forms of its units say it."""
        p = self.proposal(key, self._now(now))
        return p.site if p.site_said else ""

    def form(self, key: str, bridge, site: str, now: Project | None = None) -> str:
        """The form of an accepted reconstruction in PyArchInit: what was written, in words. When it is there, the ledger
        knows it. It waits for the database."""
        now = self._now(now)
        done = to_pyarchinit(self.proposal(key, now), bridge, site, now.matrix, now.folders)
        if done.mine:
            where = database(bridge)
            recon.form_written(key, now.folders, site=site, name=done.name, database=where, again=done.created)
            if where:
                with self._forms:
                    self._meanwhile.append((where["id"], key))
                    self._checked = (where["id"], {**(self._checked[1] if self._checked[0] == where["id"] else {}), key: True})
        self.give_up_form(key)
        return done.text()


__all__ = ["Steps", "Project", "Row", "kinds", "day", "in_database", "was_written"]
