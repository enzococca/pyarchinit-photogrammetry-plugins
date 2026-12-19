"""The restoration elevation in the window (the *Restauro: proponi* and *Prospetto di restauro* buttons): the plugin's
handlers live here, as those of the comparison in :mod:`.compare_ui`; the engine is :mod:`.restoration`. Each function
takes the plugin."""
from __future__ import annotations

import logging

from .compare_ui import chunk_by_key, document
from .texts import num, plural, t

LOG = logging.getLogger("ppg_conservation")


def campaigns_of(plugin) -> list[tuple]:
    """``(chunk, campaign)`` of every chunk of the project, by date."""
    from . import records

    found = [(ch, c) for ch in getattr(document(plugin), "chunks", None) or [] for c in records.campaigns(ch)]
    return sorted(found, key=lambda x: x[1]["date"])


def can_propose(plugin) -> bool:
    """Whether the project has two campaigns to compare."""
    return len({c["id"] for _ch, c in campaigns_of(plugin)}) > 1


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
    """The most recent campaign before ``c``, one of the same wall first; any other one when none is before."""
    from .restoration import _same_wall

    def same(ch, x) -> bool:
        e = next((e for e in plugin._elevations(ch) if e["id"] == x["elevation"]), None)
        return e is not None and _same_wall(chunk, entry, ch, e)

    others = [(ch, x) for ch, x in found if x["id"] != c["id"]]
    before = [(ch, x) for ch, x in others if x["date"] < c["date"]]
    ch, x = next((p for p in reversed(before) if same(*p)), None) or (before[-1] if before else others[0])
    return _key(ch, x)


def _readable(work):
    """``work(progress)`` with what a user can meet given back as ``{"refused": text}``, not raised."""
    from pyarchinit_photogrammetry.core.progress import Cancelled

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
            return {"refused": str(exc) or type(exc).__name__}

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
        raise records.NotReady(t("Servono due campagne della stessa faccia: quella prima del restauro e quella dopo.",
                                 "Two campaigns of the same face are needed: the one before the restoration and the "
                                 "one after."))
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
    a, b = records.campaign(first, cid_a), records.campaign(later, cid_b)
    if b["date"] < a["date"]:
        raise records.NotReady(t(
            f"La campagna successiva, «{b['name']}» ({b['date']}), è di prima della precedente, «{a['name']}» "
            f"({a['date']}): scambiale.", f"The later campaign, “{b['name']}” ({b['date']}), is dated before the "
            f"earlier one, “{a['name']}” ({a['date']}): swap them."))
    threshold = float(v["threshold"])
    before = plugin._snapshot(later)
    plugin.context.run(t("Conservazione: parti restaurate e perse", "Conservation: restored and lost parts"),
                       _readable(lambda progress: _propose(first, cid_a, later, cid_b, threshold, progress)),
                       lambda out: plugin._guarded(proposed, plugin, later, b, before, threshold, out))


def _propose(first, cid_a: str, later, cid_b: str, threshold: float, progress) -> dict:
    """The proposals; the elevations made on the union of the two faces go again when the work does not end."""
    from pyarchinit_photogrammetry.engine.elevation import remove_elevation

    from .restoration import propose_restoration

    chunks = [first] if later is first else [first, later]
    there = [{e["id"] for e in ch.meta.get("elevations") or []} for ch in chunks]
    try:
        return propose_restoration(first, cid_a, cid_b, other=later, threshold_cm=threshold, progress=progress)
    except BaseException:
        for ch, known in zip(chunks, there):
            for eid in [e["id"] for e in ch.meta.get("elevations") or [] if e["id"] not in known]:
                remove_elevation(ch, eid)
        raise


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
    for those only surveyed on its date or later: their stones are not the wall as it was found."""
    from . import records
    from .restoration import _same_wall, earlier_campaigns

    try:
        from ppg_masonry.stones import face_stones
    except ImportError:
        return []
    doc = document(plugin)
    paired = [x["elevation"] for _ch, x in earlier_campaigns(doc, chunk, c["id"])]
    out: dict = {}
    for ch in doc.chunks:
        for e in plugin._elevations(ch):
            if e["id"] in out or not _same_wall(chunk, entry, ch, e):
                continue
            n = len(face_stones(ch, e["id"]))
            if not n:
                continue
            dates = [x["date"] for x in records.campaigns(ch, e["id"])]
            original = e["id"] in paired or any(d < c["date"] for d in dates) or (not dates and ch is not chunk)
            count = plural(n, ("pietra", "pietre"), ("stone", "stones"))
            out[e["id"]] = (e["id"], f"«{ch.label}»: {plugin._elevation_label(ch, e)}, {count}", original)
    return sorted(out.values(), key=lambda x: (paired.index(x[0]) if x[0] in paired else len(paired), not x[2]))


def do_outputs(plugin) -> None:
    """*Prospetto di restauro* of the campaign chosen, the later one: whose stones to draw when there is a choice, the
    proposals left out said, the files in the background and their folder opened."""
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
    stones_eid = None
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
    features = records.features(chunk, c["id"], status="accepted")
    planned = sum(map(restoration._planned, features))
    note = plural(planned, ("reintegrazione non segnata «Eseguito» è lasciata fuori: aprila con Modifica... se è già "
                            "fatta.", "reintegrazioni non segnate «Eseguito» sono lasciate fuori: aprile con Modifica... "
                            "se sono già fatte."),
                  ("reintegration not marked “Done” is left out: open it with Edit... if it is done already.",
                   "reintegrations not marked “Done” are left out: open them with Edit... if they are done already.")) \
        if planned else ""
    doc = document(plugin)

    def work(progress):
        progress(0.0, t("Prospetto di restauro", "Restoration elevation"))
        if not any(map(restoration.state_of, features)) and not restoration.overlays(doc, chunk, c["id"], stones_eid):
            return {"missing": True}
        return {"files": restoration.restoration_outputs(doc, chunk, c["id"], stones_eid=stones_eid)}

    plugin.context.run(t("Conservazione: prospetto di restauro", "Conservation: restoration elevation"),
                       _readable(work), lambda out: plugin._guarded(written, plugin, out, note))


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


__all__ = ["campaigns_of", "can_propose", "do_propose", "proposed", "show", "stones_choices", "do_outputs", "written"]
