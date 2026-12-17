"""What the user decides of the reconstructions, step by step, without a widget: :mod:`.recon_pane` shows it.

:class:`Steps` holds the link with Blender (:mod:`.recon_link`), gives the assistant its tools, says what to show of each
proposal (:class:`Row`) and carries out what is chosen. The proposals are in the ledger (:mod:`.recon`), read at each step;
kept here are only what was last seen in Blender and the forms still to be written. Every step raises
:class:`.recon_guard.Refused` with a text for the user, and can be asked again. Those said to wait for Blender are not to be
called in the thread of the interface.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import recon
from .inbox import pending
from .recon import ACCEPTED, PROPOSED, Ledger, Proposal
from .recon_back import deliver, to_pyarchinit
from .recon_guard import Refused
from .recon_link import READY, Link
from .recon_tools import assistant_tools
from .texts import t

log = logging.getLogger(__name__)

REQUEST = 2000  # characters of the request of the user that are recorded
FORMS = "recon_forms_due"  # setting: the accepted proposals whose form in PyArchInit was asked for and not written


@dataclass
class Project:
    """What the steps work on: the chunk, the folders of its EM project and its matrix, the overlay included."""

    chunk: object
    folders: object
    matrix: object


@dataclass
class Row:
    """A proposal as it is shown. ``lines``: what it is, one thing a line; ``text``: how it was made; ``missing``: what stops
    *Accetta*, in words; ``due``: what an accepted one still lacks (``geometry``, ``form``). The choices are
    ``(value, label)``, the value chosen beside them, None when there is none yet."""

    id: str
    title: str
    accepted: bool
    lines: list[str] = field(default_factory=list)
    text: str = ""
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    due: list[str] = field(default_factory=list)
    kinds: list[tuple] = field(default_factory=list)
    kind: str = ""
    epochs: list[tuple] = field(default_factory=list)
    epoch: str | None = None
    areas: list[tuple] = field(default_factory=list)
    area: tuple | None = None
    later: bool = False


def kinds() -> list[tuple[str, str]]:
    return [("USVs", t("USVs - strutturale, poggia su resti", "USVs - structural, rests on remains")),
            ("USVn", t("USVn - non strutturale", "USVn - not structural")),
            ("VSF", t("VSF - reperto speciale virtuale", "VSF - virtual special find"))]


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _names(refs: list[dict]) -> str:
    return ", ".join(r["name"] for r in refs)


class Steps:
    """``project() -> Project | None``: the chunk open now, None without an EM project; ``settings`` and ``save``: those of
    the plugin; ``asked() -> (request, provider, model)``: of the conversation of the assistant, "" what is not known."""

    def __init__(self, project: Callable[[], Project | None], link: Link, settings: dict, save: Callable[[], None] = lambda: None,
                 asked: Callable[[], tuple[str, str, str]] = lambda: ("", "", ""), proposed: Callable[[], None] = lambda: None):
        self.project, self.link, self.settings, self._save, self._asked = project, link, settings, save, asked
        self._proposed = proposed
        self.seen: dict | None = None  # what Blender had at the last look; None: not known

    # -- Blender --------------------------------------------------------------------------------

    def elsewhere(self) -> bool:
        """Whether the Blender opened here is on another project than the one of the chunk."""
        now = self.project()
        return self.link.base is not None and self.link.process is not None and (now is None or Path(now.folders.base) != self.link.base)

    def session(self, project: Project | None = None):
        """The session with the Blender of this project, with its matrix as it is now; raises when there is none."""
        session, now = self.link.session, project or self.project()
        if session is None or self.link.state != READY:
            raise Refused(t("Blender non è collegato: aprilo da questo pannello", "Blender is not connected: open it from this pane"))
        if now is None or self.elsewhere():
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
        return assistant_tools(session)

    def _record(self, session, given: dict) -> dict:
        answer = session._record(given)
        if self.seen is not None:  # measured just now: they are there, whatever the last look saw
            self.seen = {**self.seen, "there": [*self.seen["there"], *(given.get("objects") or [])]}
        self._proposed()
        return answer

    def look(self) -> None:
        """What is in Blender now, for the rows and for the environment. It waits for Blender."""
        try:
            self.seen = self.session().state()
        except Refused as exc:
            log.debug("Blender not looked at: %s", exc)
            self.seen = None

    # -- what is shown --------------------------------------------------------------------------

    def rows(self) -> list[Row]:
        """The proposals of the site that are pending, then the accepted ones. Raises when the ledger cannot be read."""
        now = self.project()
        if now is None:
            return []
        mine = [p for p in Ledger(now.folders).all() if p.state in (PROPOSED, ACCEPTED) and self._here(p, now.matrix)]
        return [self._row(p, now) for p in sorted(mine, key=lambda p: p.state == ACCEPTED)]

    @staticmethod
    def _here(p: Proposal, matrix) -> bool:
        """The folder may be of several sites: one of another is for when its em.json is linked."""
        try:
            if matrix is not None:
                recon._same_site(p, matrix)
        except Refused:
            return False
        return True

    def _row(self, p: Proposal, now: Project) -> Row:
        accepted = p.state == ACCEPTED
        entry = self._entry(p, now) or {}
        row = Row(p.id, f"{p.unit} - {p.name}" if p.unit else p.name, accepted, text=p.method, warnings=list(p.warnings), kind=p.node_type,
                  epoch=p.epoch["id"] if p.epoch else None, area=(p.area, p.graph_id) if p.area is not None else None, later=p.later)
        what = [p.node_type, p.epoch["name"] if p.epoch else "", t("area {0}", "area {0}").format(p.area) if p.area else ""]
        about = [t("Completa: {0}", "Completes: {0}").format(_names(p.completes)) if p.completes else "",
                 t("poggia su: {0}", "rests on: {0}").format(_names(p.rests_on)) if p.rests_on else "",
                 t("con i resti dentro", "with the remains inside") if p.part == "whole" else "",
                 t("aggiunta posteriore", "later addition") if p.later and accepted else ""]
        row.lines = [x for x in ((" · ".join(w for w in what if w) if accepted else ""), " · ".join(a for a in about if a), self._size(p, entry),
                                 t("Richiesta: «{0}»", "Request: '{0}'").format(" ".join(p.request.split())[:300]) if p.request else "") if x]
        gone = [n for n in p.objects if n not in self.seen["there"]] if self.seen is not None else []
        if gone:
            row.warnings.insert(0, t("Non più in Blender: {0}", "No longer in Blender: {0}").format(", ".join(gone)))
        if accepted:
            row.due = [*([] if entry else ["geometry"]), *(["form"] if p.id in self._due() else [])]
            return row
        row.kinds = kinds()
        row.missing = [{"epoch": t("l'epoca", "the epoch"), "area": t("l'area", "the area")}[k] for k in p.to_choose]
        if gone:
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
    def _size(p: Proposal, entry: dict) -> str:
        """Height, footprint and volume, each said to be rough when it is."""
        about = t("circa {0}", "about {0}") if p.approximate else "{0}"

        def said(value, unit: str) -> str:
            return about.format(f"{_number(value)} {unit}")

        volume = entry.get("volume_m3") if entry else p.volume
        if entry and entry.get("unchecked"):
            last = t("volume {0} m³, non controllato", "volume {0} m³, not checked").format(_number(volume or 0))
        elif volume and (not entry or entry.get("closed", True)):
            last = t("volume {0}", "volume {0}").format(said(volume, "m³"))
        else:
            last = t("volume non misurato: una superficie è aperta", "volume not measured: a surface is open")
        return " · ".join([t("Altezza {0}", "Height {0}").format(said(p.height, "m"))] * (p.height is not None) +
                          [t("ingombro {0}", "footprint {0}").format(said(p.footprint, "m²"))] * (p.footprint is not None) + [last])

    @staticmethod
    def _entry(p: Proposal, now: Project) -> dict | None:
        """The proxy of an accepted reconstruction in the chunk."""
        ids = {p.node_id, now.matrix.aliases.get(p.node_id) if now.matrix is not None else None} - {None, ""}
        return next((e for e in (now.chunk.meta or {}).get("proxies") or [] if e.get("node_id") in ids), None)

    # -- what is chosen -------------------------------------------------------------------------

    def _now(self) -> Project:
        now = self.project()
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

    def recompute(self) -> None:
        """The relations of the pending proposals worked out again on the matrix of now, which writes their warnings."""
        now = self.project()
        if now is None or now.matrix is None:
            return
        for p in Ledger(now.folders).all():
            if p.state == PROPOSED and self._here(p, now.matrix):
                try:
                    recon.choose(p, now.matrix, now.folders)
                except Refused as exc:  # said when it is accepted, too
                    log.info("%s: %s", p.unit or p.name, exc)

    def accept(self, key: str) -> str:
        """The proposal into the matrix, then its objects into the inbox of the project, from where the chunk takes them. Returns
        why the objects did not come, "" when they did: the reconstruction is accepted all the same. It waits for Blender."""
        now = self._now()
        recon.accept(self.proposal(key, now), now.matrix, now.folders)
        self.recompute()
        try:
            self.deliver(key)
        except Refused as exc:
            return t("La ricostruzione è accettata, ma la sua geometria non è arrivata: {0}\nRimedia, poi premi Riprova.",
                     "The reconstruction is accepted, but its geometry did not arrive: {0}\nMend it, then press Retry.").format(exc)
        return ""

    def deliver(self, key: str) -> None:
        """The objects of an accepted reconstruction, as they are now in Blender, into the inbox. It waits for Blender."""
        now = self._now()
        deliver(self.proposal(key, now), self.session(now))

    def retouch(self, key: str) -> None:
        """Its objects selected and framed in Blender, for which it waits."""
        now = self._now()
        self.session(now).select(self.proposal(key, now).objects)

    def discard(self, key: str) -> list[str]:
        """The proposal is not wanted: the objects that may go from Blender."""
        now = self._now()
        objects = recon.discard(self.proposal(key, now), now.folders)
        self.recompute()
        return objects

    def remove(self, objects: list[str]) -> str:
        """The objects of a discarded proposal out of Blender, in one step of undo. Returns what to say of those that stay. It
        waits for Blender."""
        _, left = self.session().remove(objects)
        return t("Restano in Blender, perché non sono più soltanto in «PPG Ricostruzioni»: {0}",
                 "These stay in Blender, as they are no longer only in 'PPG Ricostruzioni': {0}").format(", ".join(left)) if left else ""

    def withdraw(self, key: str) -> str:
        """An accepted reconstruction out of the matrix and its proxy out of the chunk. Returns what remains, in words."""
        now = self._now()
        p = self.proposal(key, now)
        entry = self._entry(p, now)
        unit = recon.withdraw(p.node_id, now.folders, matrix=now.matrix)
        self._forget_form(p.id)
        self._drop_waiting(p, now)
        said = []
        if entry is not None:
            now.chunk.meta["proxies"] = [e for e in now.chunk.meta["proxies"] if e is not entry]
            try:
                (Path(now.chunk.data_dir) / str(entry.get("file") or "-")).unlink(missing_ok=True)
            except OSError as exc:
                log.warning("the file of %s was not deleted: %s", p.unit, exc)
            if entry.get("id_media"):
                said.append(t("Il suo modello pubblicato in PyArchInit resta lì.", "Its model published in PyArchInit stays there."))
        if unit is not None:
            said.insert(0, t("La scheda {0} resta in PyArchInit: da qui non si cancella mai. Se non serve più, eliminala lì.",
                             "The form {0} stays in PyArchInit: it is never deleted from here. If it is no longer needed, delete it there.").format(unit.name))
        self.recompute()
        return "\n".join(said)

    @staticmethod
    def _drop_waiting(p: Proposal, now: Project) -> None:
        """What was delivered and not yet taken into the chunk."""
        import json

        for desc in pending(now.folders):
            try:
                if json.loads(desc.read_text(encoding="utf-8")).get("proposal") == p.id:
                    for f in (desc, desc.with_suffix(".glb")):
                        f.unlink(missing_ok=True)
            except (OSError, ValueError, AttributeError) as exc:
                log.warning("%s not read: %s", desc.name, exc)

    # -- PyArchInit -----------------------------------------------------------------------------

    def _due(self) -> list[str]:
        return [x for x in self.settings.get(FORMS) or [] if isinstance(x, str)]

    def ask_form(self, key: str) -> None:
        """The form of this one is to be written: remembered until it is."""
        if key not in self._due():
            self.settings[FORMS] = [*self._due(), key]
            self._save()

    def _forget_form(self, key: str) -> None:
        if key in self._due():
            self.settings[FORMS] = [x for x in self._due() if x != key]
            self._save()

    def site(self, key: str) -> str:
        """The site of the proposal, when the forms of its units say it."""
        p = self.proposal(key, self._now())
        return p.site if p.site_said else ""

    def form(self, key: str, bridge, site: str) -> str:
        """The form of an accepted reconstruction in PyArchInit: what was written, in words. It waits for the database."""
        now = self._now()
        done = to_pyarchinit(self.proposal(key, now), bridge, site, now.matrix, now.folders)
        self._forget_form(key)
        return done.text()


__all__ = ["Steps", "Project", "Row", "kinds"]
