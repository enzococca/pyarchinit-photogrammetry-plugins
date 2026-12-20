"""The features of a campaign drawn on the window's raster view while it shows their elevation.

The program does not keep a plugin's layers: they are drawn again whenever the view loads the elevation, on the
window's refresh and after every change, and taken away when the view leaves the elevation. Each feature's attributes
carry ``fid`` and ``code``, so a deletion with the window's *Seleziona* + Canc maps back to the records.

With a program that has the legend of the drawings on a printed view (``supports("plate-legend")``) they also carry what
the legend says of them (:func:`words`), and two more layers can be shown: the original stones and the reconstructive
hypotheses of the restoration elevation (:func:`draw_states`). An older program takes a layer whose attributes begin
with ``_`` for one of its own: there they are never written."""
from __future__ import annotations

import numpy as np

LAYERS = {"decay": "Degrado", "crack": "Lesioni", "treatment": "Interventi", "note": "Note", "loss": "Perso",
          "proposed": "Proposte"}
STATE_LAYERS = {"stones": "Originale (pietre)", "hypotheses": "Ipotesi ricostruttive"}  # by the key of restoration.Overlay
FILL_ALPHA = round(0.35 * 255)
PROPOSED_ALPHA = round(0.15 * 255)
# matplotlib hatches of the legend -> the Qt brush drawn over the fill on the view
QT_HATCH = (("x", "DiagCrossPattern"), ("+", "CrossPattern"), ("/", "BDiagPattern"), ("\\", "FDiagPattern"),
            ("|", "VerPattern"), ("-", "HorPattern"), (".", "Dense6Pattern"), ("o", "Dense6Pattern"),
            ("O", "Dense5Pattern"), ("*", "Dense5Pattern"))


def hatch_style(hatch: str):
    from PySide6.QtCore import Qt

    for sign, style in QT_HATCH:
        if sign in (hatch or ""):
            return getattr(Qt.BrushStyle, style)
    return None


def shown_eid(window, context=None) -> str | None:
    """The elevation the window's view shows, None on the plan (or without a window): ``context.shown_elevation()``
    when the program has it (1.10.0), the window's ``drawings_frame`` before."""
    if window is None:
        return None
    if context is not None and hasattr(context, "shown_elevation"):
        eid = context.shown_elevation()
    else:
        eid = getattr(window, "drawings_frame", None)
    version = getattr(window, "_raster_version", None)
    if eid is None or (version is not None and version != ("elevation", eid)):
        return None
    return eid


def drop(view) -> None:
    """The plugin's layers taken away from ``view``."""
    if view is not None:
        for layer in (*LAYERS.values(), *STATE_LAYERS.values()):
            view.remove_layer(layer)


def words(vocab, feature: dict) -> dict:
    """What the legend of a printed view says of a feature: ``_state`` for a restored or lost part, whose words are the
    program's; else ``_legend``, the term in Italian and in English, never its code."""
    from .restoration import state_of

    proposed = feature["status"] == "proposed"
    state = None if proposed else state_of(feature)
    if state is not None:
        return {"_state": state}
    code = feature["code"]
    names = [vocab.name(code, lang) if code in vocab else code for lang in ("it", "en")]
    if proposed:
        more = ("proposta", "proposed")
    elif feature["kind"] == "treatment" and not (feature.get("treatment") or {}).get("done"):
        more = ("da eseguire", "to be done")
    else:
        return {"_legend": tuple(names)}
    return {"_legend": tuple(f"{name} ({m})" for name, m in zip(names, more))}


def dress(item, style: dict, kind: str, proposed: bool, done: bool) -> None:
    """The hatch of the term over the fill (a child of the polygon: it goes with it), a dashed outline for a
    proposal and for a treatment still to do."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QPen
    from PySide6.QtWidgets import QGraphicsPathItem

    hatch = hatch_style((style.get("hatch") or {}).get("mpl", ""))
    if hatch is not None and not proposed:
        child = QGraphicsPathItem(item.path(), item)
        child.setPen(QPen(Qt.PenStyle.NoPen))
        child.setBrush(QBrush(QColor(style["colour"]), hatch))
    if proposed or (kind == "treatment" and not done):
        pen = QPen(item.pen())
        pen.setStyle(Qt.PenStyle.DashLine)
        item.setPen(pen)


def with_holes(view, item, polygon) -> None:
    """The path of a polygon drawn by the view (its outer ring only) given its holes too: the interior rings as
    sub-paths, filled odd-even (a segment of SAM around a stone leaves the stone unfilled)."""
    from PySide6.QtCore import Qt

    from pyarchinit_photogrammetry.gui.image_views import polyline_path

    path = item.path()
    for ring in polygon.interiors:
        xy = np.asarray(ring.coords)[:-1]
        path.addPath(polyline_path([view.scene_pt(float(x), float(y)) for x, y in xy], close=True))
    path.setFillRule(Qt.FillRule.OddEvenFill)
    item.setPath(path)


def draw(view, chunk, cid: str, named: bool = False, states=()) -> bool:
    """The layers of the campaign ``cid`` on ``view`` (which shows its elevation): polygons (with their holes) filled
    with the legend's colour and its hatch, lines in the term's colour, notes as discs; the proposals apart, pale and marked "?".
    ``named``: the program has the legend of the drawings (:func:`words`); ``states``: the layers of
    :func:`.restoration.overlays` to show too. Returns whether anything could be drawn (the view has a raster)."""
    from shapely import get_parts, wkt

    from . import records
    from .geometry import disc
    from .vocabulary import legend, load

    drop(view)
    if view is None or view.tr is None:
        return False
    colours, vocab = legend(chunk), load(chunk)
    with view.batch():
        draw_states(view, [s for s in states if s.key == "stones"])  # under the features
        for f in records.features(chunk, cid):
            style = colours.get(f["code"], {"colour": "#808080", "hatch": {"mpl": ""}})
            colour = style["colour"]
            proposed = f["status"] == "proposed"
            layer = LAYERS["proposed" if proposed else f["kind"]]
            attrs = {"fid": f["id"], "code": f["code"], **(words(vocab, f) if named else {})}
            label = "?" if proposed else ""
            geom = wkt.loads(f["geometry"])
            if f["kind"] == "note":
                geom = disc(geom)
            done = bool((f.get("treatment") or {}).get("done"))
            for part in get_parts(geom):
                if part.geom_type == "Polygon":
                    xy = np.asarray(part.exterior.coords)[:-1]
                    item = view.add_polygon(xy, label, colour, PROPOSED_ALPHA if proposed else FILL_ALPHA,
                                            layer=layer, attrs=attrs)
                    if part.interiors:
                        with_holes(view, item, part)
                    dress(item, style, f["kind"], proposed, done)
                elif part.geom_type == "LineString":
                    view.add_line(np.asarray(part.coords), colour, label, layer=layer, attrs=attrs, width=3.0,
                                  dash=proposed or (f["kind"] == "treatment" and not done))
        draw_states(view, [s for s in states if s.key == "hypotheses"])  # over everything
    return True


def draw_states(view, states) -> None:
    """The original stones and the hypotheses as a restoration elevation draws them: outlines never filled, the
    hypotheses dashed and with their name."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPen
    from shapely import get_parts

    for state in states:
        original = state.key == "stones"
        attrs = {"_state": "original" if original else "hypothesis", "_legend": (state.legend_it, state.legend_en)}
        for geom, label in zip(state.geoms, state.labels or [""] * len(state.geoms)):
            for i, part in enumerate(p for p in get_parts(geom) if p.geom_type == "Polygon"):
                item = view.add_polygon(np.asarray(part.exterior.coords)[:-1], "" if i else label, state.colour, 0,
                                        layer=STATE_LAYERS[state.key], attrs={**attrs, "nome": label} if label else attrs)
                if part.interiors:
                    with_holes(view, item, part)
                if state.style == "dashed":
                    pen = QPen(item.pen())
                    pen.setStyle(Qt.PenStyle.DashLine)
                    item.setPen(pen)
