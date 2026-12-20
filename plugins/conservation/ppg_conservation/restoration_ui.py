"""The restoration elevation in the window (the *Restauro: proponi* and *Prospetto di restauro* buttons): the plugin's
handlers live here, as those of the comparison in :mod:`.compare_ui`; the engine is :mod:`.restoration`. Each function
takes the plugin."""
from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path

from .compare_ui import chunk_by_key, document
from .texts import num, plural, t

LOG = logging.getLogger("ppg_conservation")


def campaigns_of(plugin) -> list[tuple]:
    """``(chunk, campaign)`` of every chunk of the project, by date."""
    from . import records

    found = [(ch, c) for ch in getattr(document(plugin), "chunks", None) or [] for c in records.campaigns(ch)]
    return sorted(found, key=lambda x: x[1]["date"])


def can_propose(plugin) -> bool:
    """Whether the project has campaigns of two surveys (two chunks) to compare."""
    return len({str(ch.key) for ch, _c in campaigns_of(plugin)}) > 1


def _key(chunk, c: dict) -> str:
    return f"{chunk.key}:{c['id']}"


def _label(plugin, chunk, c: dict) -> str:
    """Chunk, name and date; the elevation too where the chunk has campaigns on several."""
    from . import records

    text = f"«{chunk.label}»: {c['name']}, {c['date']}"
    if len({x["elevation"] for x in records.campaigns(chunk)}) > 1:
        entry = next((e for e in plugin._elevations(chunk) if e["id"] == c["elevation"]), None)
        text += f" ({plugin._elevation_label(chunk, entry) if entry else c['elevation']})"
    return text


def _earlier_default(plugin, chunk, entry: dict, c: dict, found: list) -> str:
    """The most recent campaign of another survey before ``c``, one of the same wall first; any other one of another
    survey when none is before."""
    from .restoration import same_wall

    def same(ch, x) -> bool:
        e = next((e for e in plugin._elevations(ch) if e["id"] == x["elevation"]), None)
        return e is not None and same_wall(chunk, entry, ch, e)

    others = [(ch, x) for ch, x in found if ch is not chunk]
    before = [(ch, x) for ch, x in others if x["date"] < c["date"]]
    ch, x = next((p for p in reversed(before) if same(*p)), None) or (before[-1] if before else others[0])
    return _key(ch, x)


def _readable(work):
    """``work(progress)`` with what a user can meet given back as ``{"refused": text}``, not raised."""
    from pyarchinit_photogrammetry.core.progress import Cancelled
    from pyarchinit_photogrammetry.gui.i18n import engine

    from .records import NotReady

    def run(progress):
        try:
            return work(progress)
        except Cancelled:
            raise
        except PermissionError as exc:
            LOG.warning("conservation: %s", exc)
            where = exc.filename or exc
            return {"refused": t(f"Non si può scrivere in {where}: manca il permesso, o il file è aperto in un altro "
                                 "programma.", f"Cannot write to {where}: no permission, or the file is open in another "
                                 "program.")}
        except (RuntimeError, ValueError, OSError) as exc:  # NotReady is a RuntimeError
            LOG.warning("conservation: %s", exc, exc_info=not type(exc).__module__.startswith("ppg_"))
            text = str(exc) or type(exc).__name__
            if not isinstance(exc, NotReady):  # the engine's words, or a library's
                text = t("Il lavoro non è riuscito: ", "The work did not succeed: ") + engine(text)
            return {"refused": text}

    return run


def do_propose(plugin) -> None:
    """*Restauro: proponi*: the earlier and the later campaign, chosen over the whole project, and the threshold; the
    restored and lost parts join the later one as proposals, in the background. A work refused or cancelled leaves the
    project as it was."""
    from pyarchinit_photogrammetry.gui.dialogs import Field

    from . import records

    chunk, entry, c = plugin._need_campaign()
    found = campaigns_of(plugin)
    if not can_propose(plugin):
        raise records.NotReady(t("Servono le campagne di due rilievi (due chunk) della stessa faccia: quella prima del "
                                 "restauro e quella dopo.", "Campaigns of two surveys (two chunks) of the same face are "
                                 "needed: the one before the restoration and the one after."))
    options = [(_key(ch, x), _label(plugin, ch, x)) for ch, x in found]
    v = plugin._ask(t("Restauro: proponi", "Restoration: propose"), [
        Field("earlier", t("Campagna precedente", "Earlier campaign"),
              _earlier_default(plugin, chunk, entry, c, found), choices=options),
        Field("later", t("Campagna successiva", "Later campaign"), _key(chunk, c), choices=options),
        Field("threshold", t("Soglia (cm)", "Threshold (cm)"), 3.0, minimum=0.5, maximum=50.0, decimals=1,
              tip=t("Di quanto la faccia deve sporgere (restaurata) o rientrare (persa) per essere proposta",
                    "How far the face must stand out (restored) or lie back (lost) to be proposed"))],
        intro=t("Il plugin confronta i rilievi delle due campagne e propone le parti restaurate e quelle perse. "
                "Entrano nella campagna successiva come proposte: vanno accettate prima del prospetto di restauro.\n"
                "Le proposte non ancora accettate di un confronto precedente fra le stesse campagne sono sostituite.",
                "The plugin compares the reliefs of the two campaigns and proposes the restored and the lost parts. "
                "They join the later campaign as proposals: accept them before making the restoration elevation.\n"
                "The proposals not yet accepted of an earlier run on the same campaigns are replaced."))
    if v is None:
        return
    (key_a, cid_a), (key_b, cid_b) = (str(v[k]).rsplit(":", 1) for k in ("earlier", "later"))
    if cid_a == cid_b:
        raise records.NotReady(t("Scegli due campagne diverse.", "Choose two different campaigns."))
    first, later = chunk_by_key(plugin, key_a), chunk_by_key(plugin, key_b)
    if first is later:  # one model: no difference to find
        raise records.NotReady(t(
            f"Le due campagne sono sullo stesso rilievo («{later.label}»): scegline una di un altro rilievo, o disegna le "
            "parti a mano (Intervento (area), o Area con il termine della perdita).",
            f"The two campaigns are on the same survey (“{later.label}”): choose one of another survey, or draw the "
            "parts by hand (Treatment (area), or Area with the term of the loss)."))
    a, b = records.campaign(first, cid_a), records.campaign(later, cid_b)
    if b["date"] < a["date"]:
        raise records.NotReady(t(
            f"La campagna successiva, «{b['name']}» ({b['date']}), è di prima della precedente, «{a['name']}» "
            f"({a['date']}): scambiale.", f"The later campaign, “{b['name']}” ({b['date']}), is dated before the "
            f"earlier one, “{a['name']}” ({a['date']}): swap them."))
    threshold = float(v["threshold"])
    before = plugin._snapshot(later)

    def start(threshold: float, kept: Kept | None = None) -> bool:
        def work(progress):
            return _propose(first, cid_a, later, cid_b, threshold, progress, kept)

        return plugin.context.run(
            t("Conservazione: parti restaurate e perse", "Conservation: restored and lost parts"), _readable(work),
            lambda out: plugin._guarded(answered, out, threshold)) is not False

    def answered(out: dict, threshold: float) -> None:
        if "unverified" not in out:
            proposed(plugin, later, b, before, threshold, out)
            return
        kept, started = out["kept"], False
        try:
            accepted = ask_unverified(plugin, out["unverified"], threshold)
            started = accepted is not None and start(accepted, kept)
        finally:
            if not started:
                kept.clear()

    start(threshold)


class Kept:
    """The elevations a run makes on the union of the two faces, taken away when the work ends: they would show beside
    the user's with the same name, and a later run would read the relief of a model made again since. While the user is
    asked whether to go on they are set aside, out of the project, so that they are not built twice."""

    def __init__(self, chunks):
        self.there = [(ch, self._ids(ch)) for ch in chunks]
        self.aside: list = []

    @staticmethod
    def _ids(ch) -> set:  # a build stopped half way has its folder only
        folder = ch.data_dir / "elevations"
        return {e["id"] for e in ch.meta.get("elevations") or []} | \
            ({p.name for p in folder.iterdir() if p.is_dir()} if folder.is_dir() else set())

    def set_aside(self) -> None:
        for ch, known in self.there:
            entries = ch.meta.get("elevations") or []
            self.aside.append((ch, [e for e in entries if e["id"] not in known]))
            ch.meta["elevations"] = [e for e in entries if e["id"] in known]

    def put_back(self) -> None:
        for ch, entries in self.aside:
            ch.meta["elevations"] = [*(ch.meta.get("elevations") or []), *entries]
        self.aside = []

    def clear(self) -> None:
        from pyarchinit_photogrammetry.engine.elevation import remove_elevation

        for ch, known in self.there:
            for eid in self._ids(ch) - known:
                if not remove_elevation(ch, eid):
                    shutil.rmtree(ch.data_dir / "elevations" / eid, ignore_errors=True)


def _propose(first, cid_a: str, later, cid_b: str, threshold: float, progress, kept: Kept | None = None) -> dict:
    """The proposals; ``{"unverified", "kept"}`` when the alignment was not verified and the user must say whether to go
    on: ``kept`` then makes the second run, the alignment accepted, on the same elevations. Ended in any other way, the
    work leaves none of them."""
    from .restoration import Unverified, propose_restoration

    accepted = kept is not None
    kept = kept or Kept((first, later))
    asked = False
    try:
        kept.put_back()
        return propose_restoration(first, cid_a, cid_b, other=later, threshold_cm=threshold, progress=progress,
                                   unverified=accepted)
    except Unverified as exc:
        kept.set_aside()
        asked = True
        return {"unverified": exc, "kept": kept}
    finally:
        if not asked:
            kept.clear()


def ask_unverified(plugin, found, threshold: float) -> float | None:
    """Whether to go on although the alignment was not verified (``found``: the engine's :class:`.restoration.Unverified`):
    what the check says, how far the two reliefs agree, the threshold that takes. The threshold to use, None to stop."""
    from PySide6.QtWidgets import QDialog, QDialogButtonBox

    from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

    from .restoration import NEAR_CM, advised_threshold

    measured, advised = found.agreement, advised_threshold(found.agreement)
    near, chosen = num(NEAR_CM, 0), num(threshold, 1)
    text, fields = [str(found)], []
    if advised is None:
        text.append(t(f"Dove entrambi i rilievi vedono il muro, le due facce distano ovunque {near} cm o più: non c'è una "
                      "parte rimasta uguale che dica se i rilievi combaciano.",
                      f"Where both surveys see the wall the two faces are {near} cm or more apart everywhere: no part "
                      "left as it was tells whether the surveys match."))
    else:
        median, spread = num(measured["median_cm"], 1), num(measured["spread_cm"], 1)
        share, least = num(100 * measured["share"], 0), num(advised, 1)
        text.append(t(f"Dove le due facce distano meno di {near} cm ({share} % delle celle in comune) la successiva è a "
                      f"{median} cm dalla precedente (mediana; positivo verso chi guarda), con una "
                      f"dispersione di {spread} cm.",
                      f"Where the two faces are less than {near} cm apart ({share} % of the cells in common) the later "
                      f"one is {median} cm from the earlier (median; positive towards the viewer), with a "
                      f"spread of {spread} cm."))
        advice = t(f"Con questi scarti serve una soglia di almeno {least} cm (|mediana| + 2 × dispersione)",
                   f"With these gaps a threshold of at least {least} cm is needed (|median| + 2 × spread)")
        if threshold < advised:
            text.append(advice + t(f": con {chosen} cm molte proposte sarebbero solo lo scarto fra i rilievi.",
                                   f": with {chosen} cm many proposals would only be the gap between the surveys."))
            fields.append(Field("threshold", t("Soglia", "Threshold"), advised, choices=[
                (threshold, t(f"{chosen} cm (scelta)", f"{chosen} cm (chosen)")),
                (advised, t(f"{least} cm (consigliata)", f"{least} cm (advised)"))]))
        else:
            text.append(advice + t(f": quella scelta, {chosen} cm, basta.", f": the one chosen, {chosen} cm, is enough."))
    text.append(t("Se continui, i rilievi non vengono spostati. La relazione scrive che cosa ha trovato la verifica e che "
                  "il confronto è stato accettato dall'operatore; la tavola, il DXF e la tabella portano un avviso.",
                  "If you continue, the surveys are not moved. The report states what the check found and that the "
                  "operator accepted the comparison; the plate, the DXF and the table carry a warning."))
    dialog = ParamDialog(t("Allineamento non verificato", "Alignment not verified"), fields, plugin.context.window,
                         "\n\n".join(text))
    box = dialog.findChild(QDialogButtonBox)
    go, stop = (box.button(x) for x in (QDialogButtonBox.StandardButton.Ok, QDialogButtonBox.StandardButton.Cancel))
    go.setText(t("Continua senza verifica", "Continue without verification"))
    stop.setText(t("Annulla", "Cancel"))
    go.setAutoDefault(False)
    go.setDefault(False)
    stop.setDefault(True)
    stop.setFocus()
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return float(dialog.values()["threshold"]) if fields else threshold


def proposed(plugin, chunk, c: dict, before, threshold: float, out: dict) -> None:
    """The later campaign shown with its proposals (one entry of the undo), and how many they are."""
    if out.get("refused"):
        plugin._message("warning", out["refused"])
        return
    show(plugin, chunk, c)
    plugin._changed(chunk, before, t("parti restaurate e perse proposte", "restored and lost parts proposed"))
    restored, lost = len(out["restored"]), len(out["lost"])
    if not restored and not lost:
        plugin._message("information", t(
            f"Nessuna parte restaurata o persa da proporre con la soglia di {num(threshold, 1)} cm. Una ricostruzione a "
            "filo della faccia non si trova con il confronto: disegnala con Intervento (area).",
            f"No restored or lost part to propose with a threshold of {num(threshold, 1)} cm. Rebuilding flush with the "
            "face is not found by the comparison: draw it with Treatment (area)."))
        return
    a = plural(restored, ("parte restaurata", "parti restaurate"), ("restored part", "restored parts"))
    b = plural(lost, ("parte persa", "parti perse"), ("lost part", "lost parts"))
    plugin._message("information", t(
        f"Proposte in «{c['name']}» ({c['date']}): {a} e {b}.\nVanno accettate per entrare nel prospetto di restauro: "
        "Accetta, Accetta tutte o Scarta. Scarta quelle dove uno dei due rilievi non vedeva il muro.",
        f"Proposed in “{c['name']}” ({c['date']}): {a} and {b}.\nThey must be accepted to be in the restoration "
        "elevation: Accept, Accept all or Discard. Discard those where one of the two surveys did not see the wall."))


def show(plugin, chunk, c: dict) -> None:
    """The campaign ``c`` of ``chunk`` in the pane and its elevation in the view; the chunk made the active one."""
    window = plugin.context.window
    if chunk is not plugin._chunk() and hasattr(window, "_activate_chunk"):
        window._activate_chunk(chunk)
    if plugin.pane is None or chunk is not plugin._chunk():
        return
    plugin.refresh_pane()
    plugin.pane.select_elevation(c["elevation"])
    plugin.pane.select_campaign(c["id"])
    plugin._show(plugin._entry(chunk, c["elevation"]))


def stones_choices(plugin, chunk, entry: dict, c: dict) -> list[tuple]:
    """``(eid, label, original)`` of the elevations of this wall with stones drawn, in any chunk, the likeliest first:
    that of the earlier campaign the accepted parts come from, then those surveyed before ``c``. ``original`` is False
    for those only surveyed on its date or later (the dates of their campaigns, else that of the chunk, when it is another
    one): their stones are not the wall as it was found."""
    from pyarchinit_photogrammetry.archaeo.timeline import phase_date

    from . import records
    from .restoration import same_wall, earlier_campaigns

    try:
        from ppg_masonry.stones import face_stones
    except ImportError:
        return []
    doc = document(plugin)
    paired = [x["elevation"] for _ch, x in earlier_campaigns(doc, chunk, c["id"])]
    out: dict = {}
    for ch in doc.chunks:
        for e in plugin._elevations(ch):
            if e["id"] in out or not same_wall(chunk, entry, ch, e):
                continue
            n = len(face_stones(ch, e["id"]))
            if not n:
                continue
            dates = [x["date"] for x in records.campaigns(ch, e["id"])]
            when = None if dates or ch is chunk else phase_date(ch)
            if when is not None:
                dates = [when.date().isoformat()]
            original = e["id"] in paired or any(d < c["date"] for d in dates) or (not dates and ch is not chunk)
            count = plural(n, ("pietra", "pietre"), ("stone", "stones"))
            out[e["id"]] = (e["id"], f"«{ch.label}»: {plugin._elevation_label(ch, e)}, {count}", original)
    return sorted(out.values(), key=lambda x: (paired.index(x[0]) if x[0] in paired else len(paired), not x[2]))


class _Once(logging.Filter):
    """While it is on, a line already said at the last refresh is not said again in the logs of the hypotheses: a file
    that is missing is told once, and again only if it came back meanwhile. The other threads log as they like."""

    LOGS = ("ppg_conservation", "ppg_blender_em", "ppg_blender_em.hypotheses")

    def __init__(self):
        super().__init__()
        self.before, self.now, self.thread = set(), set(), None

    def filter(self, record) -> bool:
        if record.thread != self.thread:
            return True
        line = record.getMessage()
        new = line not in self.before and line not in self.now
        self.now.add(line)
        return new

    def __enter__(self):
        self.now, self.thread = set(), threading.get_ident()
        for name in self.LOGS:
            logging.getLogger(name).addFilter(self)

    def __exit__(self, *_exc):
        for name in self.LOGS:
            logging.getLogger(name).removeFilter(self)
        self.before = self.now


def _kept(plugin, name: str, stamp: str, make):
    """``make()``, done again only when ``stamp`` changes; a failure is kept as well, and raised each time."""
    kept = plugin.__dict__.setdefault("_states_kept", {})
    if name not in kept or kept[name][0] != stamp:
        try:
            kept[name] = stamp, make(), None
        except Exception as exc:  # noqa: BLE001 - raised below
            kept[name] = stamp, None, exc
    _stamp, value, failure = kept[name]
    if failure is not None:
        raise failure.with_traceback(None)
    return value


def forget_failures(plugin) -> None:
    """What could not be read is tried again (the user asks for it again)."""
    kept = plugin.__dict__.get("_states_kept", {})
    for name in [n for n, x in kept.items() if x[2] is not None]:
        del kept[name]


def _outlines(doc, chunk, entry: dict) -> list[dict]:
    """The meshes of the hypotheses read and projected, with the wait cursor: seconds for a big one."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from . import restoration

    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return restoration.hypothesis_outlines(doc, chunk, entry)
    finally:
        QApplication.restoreOverrideCursor()


def states_shown(plugin, chunk, entry: dict, c: dict) -> list:
    """The :func:`.restoration.overlays` of the campaign ``c`` for the view, with the stones *Prospetto di restauro*
    proposes first; kept until something they are made from changes. The outlines of the hypotheses are kept on their
    own: a feature added or changed does not read the meshes again. What cannot be read raises, the same at each
    refresh, without being tried again (see :func:`forget_failures`)."""
    import json

    from . import records, restoration
    from .vocabulary import legend

    doc = document(plugin)
    found = stones_choices(plugin, chunk, entry, c)
    eid = found[0][0] if found and found[0][2] else None

    def mesh(h):
        stat = Path(h["mesh"]).stat()
        return h["name"], h["epoch"], h["colour"], str(h["mesh"]), stat.st_mtime_ns, stat.st_size

    with plugin.__dict__.setdefault("_states_said", _Once()):
        read = json.dumps([id(doc), str(chunk.key), entry,
                           [(x.label, str(x.crs), str(getattr(x, "transform", None)),
                             [mesh(h) for h in restoration._hypotheses(x)]) for x in doc.chunks]], default=str)
        outlines = _kept(plugin, "outlines", read, lambda: _outlines(doc, chunk, entry))
        stamp = json.dumps([
            read, c["id"], eid, legend(chunk),
            [(f["id"], f["status"], f["code"], f.get("pair")) for f in records.features(chunk, c["id"])],
            [[f.get("stones") for f in ((x.meta.get("drawings") or {}).get("frames") or {}).values()]
             for x in doc.chunks]], default=str)
        return _kept(plugin, "overlays", stamp, lambda: restoration.overlays(doc, chunk, c["id"], eid, outlines))


def do_outputs(plugin) -> None:
    """*Prospetto di restauro* of the campaign chosen, the later one: whose stones to draw when there is a choice, the
    proposals left out said, the files in the background and their folder opened."""
    from pyarchinit_photogrammetry.core.progress import Cancelled
    from pyarchinit_photogrammetry.gui.dialogs import Field

    from . import records, restoration

    chunk, entry, c = plugin._need_campaign()
    plugin.context.store_drawings()  # the stones just drawn in the window
    waiting = len(records.features(chunk, c["id"], status="proposed"))
    if waiting and plugin._choose(
            plural(waiting, ("proposta non ancora accettata resterà fuori dal prospetto di restauro.",
                             "proposte non ancora accettate resteranno fuori dal prospetto di restauro."),
                   ("proposal not yet accepted will be left out of the restoration elevation.",
                    "proposals not yet accepted will be left out of the restoration elevation.")),
            [t("Continua", "Go on")]) is None:
        return
    found = stones_choices(plugin, chunk, entry, c)
    stones_eid, notes = None, []
    if len(found) > 1:
        v = plugin._ask(t("Prospetto di restauro", "Restoration elevation"), [
            Field("stones", t("Pietre originali", "Original stones"), found[0][0],
                  choices=[(eid, label) for eid, label, _original in found])],
            intro=t("Questo muro ha le pietre disegnate su più prospetti: scegli quelle dell'originale, cioè del rilievo "
                    "prima del restauro.", "This wall has stones drawn on several elevations: choose those of the "
                    "original, that is of the survey before the restoration."))
        if v is None:
            return
        stones_eid = v["stones"]
    elif found and found[0][2]:
        stones_eid = found[0][0]
    elif found:
        label = found[0][1]
        notes.append(t(f"Pietre lasciate fuori: {label}. Quel prospetto è del rilievo successivo, o è stato "
                       "rilevato alla data della campagna o dopo, quindi non sono l'originale. Se invece lo sono, fai su "
                       "quel prospetto una campagna con una data precedente; altrimenti disegna le pietre sul prospetto del "
                       "rilievo precedente.",
                       f"Stones left out: {label}. That elevation belongs to the later survey, or was "
                       "surveyed on the date of the campaign or later, so they are not the original. If they are, make a "
                       "campaign with an earlier date on that elevation; otherwise draw the stones on the elevation of the "
                       "earlier survey."))
    features = records.features(chunk, c["id"], status="accepted")
    planned = sum(map(restoration.is_planned, features))
    if planned:
        notes.append(plural(
            planned, ("reintegrazione non segnata «Eseguito» è lasciata fuori: aprila con Modifica... se è già fatta.",
                      "reintegrazioni non segnate «Eseguito» sono lasciate fuori: aprile con Modifica... se sono già "
                      "fatte."),
            ("reintegration not marked “Done” is left out: open it with Edit... if it is done already.",
             "reintegrations not marked “Done” are left out: open them with Edit... if they are done already.")))
    doc = document(plugin)

    def work(progress):
        progress(0.0, t("Prospetto di restauro", "Restoration elevation"))
        if not any(map(restoration.state_of, features)) and not restoration.overlays(doc, chunk, c["id"], stones_eid):
            return {"missing": True}
        files = restoration.restoration_outputs(doc, chunk, c["id"], stones_eid=stones_eid)
        try:
            progress(1.0, t("File scritti", "Files written"))
        except Cancelled:
            folder = next(iter(files.values())).parent
            plugin.context.call_in_gui(plugin._message, "information", t(
                f"Annullato: i file già scritti restano in {folder}", f"Cancelled: the files already written remain in "
                f"{folder}"))
            raise
        return {"files": files}

    plugin.context.run(t("Conservazione: prospetto di restauro", "Conservation: restoration elevation"),
                       _readable(work), lambda out: plugin._guarded(written, plugin, out, "\n".join(notes)))


def written(plugin, out: dict, note: str) -> None:
    from .outputs_ui import done_files, open_folder

    if out.get("refused"):
        plugin._message("warning", out["refused"])
        return
    if out.get("missing"):
        text = t("Niente da disegnare nel prospetto di restauro: la campagna non ha parti restaurate o perse accettate, e "
                 "su questo muro non ci sono né le pietre disegnate di un rilievo precedente né ipotesi ricostruttive.\n"
                 "Usa Restauro: proponi e accetta le proposte, oppure disegna le parti a mano.",
                 "Nothing to draw in the restoration elevation: the campaign has no accepted restored or lost part, and "
                 "this wall has neither stones drawn on an earlier survey nor reconstructive hypotheses.\n"
                 "Use Restoration: propose and accept the proposals, or draw the parts by hand.")
        plugin._message("information", "\n".join(x for x in (text, note) if x))
        return
    files = list(out["files"].values())
    open_folder(files[0].parent)
    done_files(plugin, t("Prospetto di restauro:", "Restoration elevation:"), files, note)


__all__ = ["campaigns_of", "can_propose", "do_propose", "proposed", "show", "stones_choices", "do_outputs", "forget_failures",
           "states_shown", "written"]
