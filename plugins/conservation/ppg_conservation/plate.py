"""The plate of a campaign (A3 landscape, as the masonry plugin's plates; matplotlib's Figure API, no pyplot): the
elevation's orthophoto, the features with the legend's colours and hatches, cracks with their opening, treatments
with their own hatches (solid outline when done, dashed when to do), the legend of the terms present with both the
ICOMOS-ISCS and the UNI 11182 names (colours and hatches said to be the plugin's), the title block with the campaign,
its EN 16096 classes, the scale and - on a vertical plane in a map system - the direction the face looks to. SVG and
PDF; PNG when the program's matplotlib has no vector backends.

A restoration elevation is the same plate with ``overlays`` (:func:`.restoration.overlays`): the original stones under
the features, the hypotheses dashed over everything, a legend that begins with the four states. ``paper="A4"`` is a
portrait sheet for a report."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import records
from .texts import day, lang, num, t

SCALES = (10, 20, 25, 50, 100, 200, 250, 500, 1000)
SHEET = (384.0, 199.0)  # the drawing on an A3 sheet (420 x 297 mm, landscape) beside its margins and title block
PAPERS = {"A3": (420.0, 297.0), "A4": (210.0, 297.0)}  # mm
TITLE_MM = 62.0
TITLE_A4_MM = 46.0  # the title block of an A4 sheet, at least: it grows with its legend
MARGIN_MM = 18.0
MIN_WIDTH_MM = 320.0  # the sheet is at least this wide inside its margins: the legend needs it
MARGIN_M = 0.5  # m: around the features' extent, the default frame of a plate
LABELS = 30  # cracks with their opening printed; beyond, the widest and the others by their number
LEFT = 0.40  # the share of the title block for the campaign, the legend in the rest
SWATCH_MM, LEGEND_PT, LINE_MM = (7.0, 3.2), 5.0, 2.7  # the legend and the lines of a block as high as its texts
HYPOTHESIS_DASH = (0, (4.0, 2.0))
TURN_FROM = 200  # a report's A4 at this scale or smaller is turned, if the drawing gains, and followed by details
DETAIL = 100  # the scale of the details of a long wall, the next ones where its height does not fit
OVERLAP_M = 0.5  # m: between two consecutive strips of a long wall
RC = {"svg.fonttype": "none", "pdf.fonttype": 42, "hatch.linewidth": 0.4}  # matplotlib's settings to save a plate
PRINT_DPI = 200  # the orthophoto read at the pixel this resolution needs at the plate's scale


@dataclass
class Leaf:
    """What the A4 pages of a report change in the plate: the dates all written as that of the print, the page turned to
    ``landscape`` (None: from 1:``TURN_FROM``, when the drawing is larger there) and, on the strips of a long wall, its
    ``part``: the number and how many they are."""

    landscape: bool | None = None
    part: tuple[int, int] | None = None


def _o():
    """The shared helpers of :mod:`.outputs` (imported late: :mod:`.outputs` exports this module's functions)."""
    from . import outputs

    return outputs


def _context(chunk, cid):
    return _o()._context(chunk, cid)


def _order(ctx):
    return _o()._order(ctx)


def _codes_present(ctx):
    return _o()._codes_present(ctx)


def _geom(f):
    return _o()._geom(f)


def _parts(geom, kind):
    return _o()._parts(geom, kind)


def _anchor(geom):
    return _o()._anchor(geom)


def _opening(f):
    return _o()._opening(f)


def glossary_names(vocab, code, codes_iscs=None):
    return _o().glossary_names(vocab, code, codes_iscs)


def marks(low: float, high: float) -> list[float]:
    """The round values marked along an axis of a restoration elevation between ``low`` and ``high`` (the heights of the
    DXF are the same)."""
    from matplotlib.ticker import MaxNLocator

    return [float(x) for x in MaxNLocator(nbins=8, steps=[1, 2, 5, 10]).tick_values(low, high) if low <= x <= high]


def marks_text(values) -> list[str]:
    """The values of :func:`marks` in metres: two decimals, more when the step is finer."""
    step = min(np.diff(values), default=1.0)
    return [num(x, max(2, int(np.ceil(-np.log10(step) - 1e-6)))) for x in values]


def choose_scale(width_m: float, height_m: float, sheet=SHEET) -> int:
    """The most detailed standard scale at which the face fits the drawing area of the sheet."""
    for n in SCALES:
        if width_m * 1000.0 / n <= sheet[0] and height_m * 1000.0 / n <= sheet[1]:
            return n
    return int(np.ceil(max(width_m * 1000.0 / sheet[0], height_m * 1000.0 / sheet[1]) / 1000.0) * 1000)


def _bar_length(width_m: float) -> float:
    """A round length for the scale bar, about a fifth of the drawing."""
    target = width_m / 5.0
    e = 10 ** np.floor(np.log10(max(target, 1e-3)))
    return float(max(m * e for m in (1, 2, 5) if m * e <= target) if target >= e else e)


def _path(geom):
    """A matplotlib path of a polygon or multipolygon, holes included (rings oriented as matplotlib fills them)."""
    from matplotlib.path import Path as MPath
    from shapely.geometry.polygon import orient

    verts, codes = [], []
    for part in _parts(geom, "Polygon"):
        part = orient(part, 1.0)
        for ring in [part.exterior, *part.interiors]:
            xy = np.asarray(ring.coords)
            verts += [tuple(p) for p in xy]
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(xy) - 2) + [MPath.CLOSEPOLY]
    return MPath(verts, codes) if verts else None


def _facing(chunk, entry) -> float | None:
    """The azimuth (degrees from grid north, clockwise) the face looks to: only for a vertical plane in a map system
    (on a cylinder, a section or a local system there is no single direction to give)."""
    from pyarchinit_photogrammetry.core import crs as crs_mod

    from .geometry import frame_of

    if entry.get("kind") == "section" or not entry.get("v_is_height"):
        return None
    if crs_mod.is_local(entry.get("crs") or chunk.crs) or (entry.get("frame") or {}).get("kind") != "plane":
        return None
    n = np.asarray(frame_of(chunk, entry).normal, float)
    if np.hypot(n[0], n[1]) < 1e-6:
        return None
    return float(np.degrees(np.arctan2(n[0], n[1])) % 360.0)


def _cardinal(az: float) -> str:
    it = ("N", "NE", "E", "SE", "S", "SO", "O", "NO")
    en = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return t(it[int((az + 22.5) // 45) % 8], en[int((az + 22.5) // 45) % 8])


def legend_line(vocab, code: str) -> str:
    """The line of a term in the plate's legend: its name in the interface, the ICOMOS-ISCS and UNI 11182 names, the
    code (a local term and an intervention said as such)."""
    g = glossary_names(vocab, code)
    own = g["it"] if lang() == "it" else g["en"]
    if g["treatment"]:
        return f"{own} ({vocab.term(code).names['en'] if code in vocab else code}) - " + \
            t("intervento (famiglie di EN 15898)", "intervention (families of EN 15898)") + f"  [{code}]"
    if g["local"]:
        names = (vocab.term(code).names if code in vocab else {"it": code, "en": code})
        return f"{names['it']} / {names['en']} - " + t("termine locale del plugin, non normativo",
                                                       "local term of the plugin, not from a standard") + f"  [{code}]"
    iscs = ", ".join(g["iscs_names"]) or "-"
    uni = g["uni_name"] or "-"
    return f"{own} - ICOMOS-ISCS: {iscs} · UNI 11182: {uni}  [{code}]"


def _wrap(text: str, width: int) -> str:
    import textwrap

    return "\n".join(textwrap.wrap(text, width)) or text


def _fit(text: str, width_mm: float, size: float, weight: str = "normal") -> list[str]:
    """``text`` in lines no wider than ``width_mm`` at ``size`` points, measured with the plate's font; a word
    wider than a line is broken."""
    lines = [""]
    words = []
    for word in text.split():
        while len(word) > 1 and _text_mm(word, size, weight) > width_mm:
            k = next(i for i in range(len(word) - 1, 0, -1) if i == 1 or _text_mm(word[:i], size, weight) <= width_mm)
            words.append(word[:k])
            word = word[k:]
        words.append(word)
    for word in words:
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and _text_mm(longer, size, weight) > width_mm:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def _text_mm(text: str, size: float, weight: str = "normal") -> float:
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextToPath

    width, _h, _d = TextToPath().get_text_width_height_descent(text, FontProperties(size=size, weight=weight), False)
    return width * 25.4 / 72.0


def _legend_grid(texts: list[str], width_mm: float, height_mm: float) -> tuple[list[tuple], float]:
    """The rows of a legend in as few columns as fit in ``height_mm`` (up to three, two on a narrow block;
    else those that need the least): ``[(x, y, lines)]``, mm from the top left corner to the middle of the row, and the
    height they need."""
    best = None
    for cols in (1, 2, 3) if width_mm >= 150.0 else (1, 2):
        col = width_mm / cols
        lines = [_fit(x, col - SWATCH_MM[0] - 4.0, LEGEND_PT) for x in texts]
        heights = [max(SWATCH_MM[1] + 1.4, len(x) * LEGEND_PT * 0.45 + 1.2) for x in lines]
        limit = max(height_mm if cols == 1 else sum(heights) / cols, max(heights, default=0.0))
        while True:
            at, x, y, need = [], 0, 0.0, 0.0
            for row, h in zip(lines, heights):
                if y and y + h > limit + 1e-6:
                    x, y = x + 1, 0.0
                at.append((x * col, y + h / 2.0, row))
                y += h
                need = max(need, y)
            if x < cols:
                break
            limit += 1.0
        if best is None or need < best[1]:
            best = at, need
        if need <= height_mm:
            return at, need
    return best


def _place_label(polygon, text: str, size: float, per_m: float, window, lines, taken: list) -> tuple[float, float]:
    """Where the middle of a label goes, in ``(u, v)``: in the part of ``polygon`` drawn or just over it, off the labels
    ``taken`` (boxes in ``(u, v)``; the new one is added) and off the ``lines`` of the drawing where there is room."""
    from shapely.geometry import box

    w, h = (_text_mm(text, size) + 1.0) / per_m, (size * 0.42 + 1.0) / per_m
    seen = polygon.intersection(box(*window))
    seen = polygon if seen.is_empty else seen
    u0, v0, u1, v1 = seen.bounds
    centre, middle = _anchor(seen), (u0 + u1) / 2.0
    spots = [(centre.x, centre.y), (middle, v1 - 0.8 * h), (middle, v1 + 0.8 * h)]
    spots += [(u0 + a * (u1 - u0), v0 + b * (v1 - v0)) for b in (0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1)
              for a in (0.5, 0.3, 0.7, 0.15, 0.85)]
    best = None
    for x, y in spots:
        x = min(max(x, window[0] + w / 2), window[2] - w / 2)  # never cut by the edge of the drawing
        y = min(max(y, window[1] + h / 2), window[3] - h / 2)
        b = box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
        cost = 10.0 * sum(b.intersection(o).area for o in taken) + w * b.intersection(lines).length + \
            0.5 * b.difference(polygon).area
        if best is None or cost < best[0] - 1e-9:
            best = cost, x, y, b
    taken.append(best[3])
    return best[1], best[2]


def _reach(face, geoms, margin_at_edge: bool) -> tuple:
    """``face`` grown by ``MARGIN_M`` past ``geoms`` on the sides where they go over it (or just reach it, with
    ``margin_at_edge``)."""
    from shapely.ops import unary_union

    if not geoms:
        return tuple(face)
    b, e = unary_union(geoms).bounds, 1e-6 if margin_at_edge else -1e-6
    return tuple(g - MARGIN_M if g < f + e else f for g, f in zip(b[:2], face[:2])) + \
        tuple(g + MARGIN_M if g > f - e else f for g, f in zip(b[2:], face[2:]))


def frame(chunk, cid: str, bounds=None, overlays=None) -> tuple:
    """The window ``(u0, v0, u1, v1)`` a plate draws, within the face: ``bounds`` given (clipped to the face),
    ``"face"`` the whole face, None the extent of the campaign's accepted features plus ``MARGIN_M`` (the whole face
    when it has none). What was lost over or beside the face as it stands makes it larger; with the ``overlays`` of a
    restoration elevation so does everything drawn, and they count in the extent."""
    from shapely.ops import unary_union

    from pyarchinit_photogrammetry.engine.elevation import bounds_of

    from .restoration import on_elevation

    ctx = _context(chunk, cid)
    if overlays is not None:
        ctx = on_elevation(ctx)
    drawn = [g for o in overlays or [] for g in o.geoms]
    beyond = [_geom(f) for f in ctx["features"] if overlays is not None or f["kind"] == "loss"] + drawn
    face = _reach(bounds_of(chunk, ctx["entry"]), beyond, overlays is not None)
    if bounds is None:
        geoms = [_geom(f) for f in ctx["features"]] + drawn
        if not geoms:
            return tuple(face)
        x0, y0, x1, y1 = unary_union(geoms).bounds
        bounds = (x0 - MARGIN_M, y0 - MARGIN_M, x1 + MARGIN_M, y1 + MARGIN_M)
    elif isinstance(bounds, str):
        if bounds != "face":
            raise ValueError(f"bounds: a tuple, None or 'face', not {bounds!r}")
        return tuple(face)
    out = (max(bounds[0], face[0]), max(bounds[1], face[1]), min(bounds[2], face[2]), min(bounds[3], face[3]))
    if out[2] <= out[0] or out[3] <= out[1]:
        raise records.NotReady(t("La finestra della tavola è fuori dalla faccia.",
                                 "The window of the plate is outside the face."))
    return out


def _ortho_window(path, bounds, pixel: float):
    """The orthophoto in ``bounds`` read with a rasterio window at about ``pixel`` m (never finer than the
    raster): ``(rgba, extent)`` or None."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.errors import WindowError
    from rasterio.windows import from_bounds

    with rasterio.open(path) as src:
        w = from_bounds(*bounds, transform=src.transform).round_offsets().round_lengths()
        try:
            w = w.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
        except WindowError:  # wholly outside: over the wall as it stands
            return None
        if w.width < 1 or w.height < 1:
            return None
        res = abs(src.res[0])
        k = max(1.0, pixel / res)
        shape = (src.count, max(1, int(round(w.height / k))), max(1, int(round(w.width / k))))
        img = src.read(window=w, out_shape=shape, resampling=Resampling.average)
        b = rasterio.windows.bounds(w, src.transform)
    rgba = np.moveaxis(img[:4], 0, -1) if img.shape[0] >= 3 else np.repeat(np.moveaxis(img[:1], 0, -1), 3, -1)
    return rgba, (b[0], b[2], b[1], b[3])


def stone_width(scale: float) -> float:
    """The line width (pt) of the stones at 1:``scale``: 0.45 down to 1:100, then thinner - 0.15 at 1:500 -, for the
    small stones not to become a black mass."""
    return 0.45 * min(1.0, (100.0 / scale) ** 0.68)


def _flat(geoms) -> list:
    return [p for g in geoms for p in _parts(g, "Polygon")]


def _kinds(features) -> dict:
    """``{code: kind}`` of the features."""
    out = {}
    for f in features:
        out.setdefault(f["code"], f["kind"])
    return out


def _rows(ctx, overlays, window, style, paper: str) -> list[dict]:
    """The legend of a restoration elevation, or of an A4: ``{"kind", "colour", "hatch", "text"}``, the states drawn in
    the window first (every epoch of the hypotheses with its colour), then the terms of the other features; on an A4
    their names in the interface only."""
    from .restoration import LOST, RESTORED, STATES, state_of

    rest, rows = ctx["features"], []
    if overlays is not None:
        def seen(geoms):
            return any(g.intersects(window) for g in geoms)

        def both(it, en):  # an epoch, the same in the two languages, is written once
            head, colon, epoch = it.partition(": ")
            return f"{head} / {en}" if colon and en.endswith(colon + epoch) else f"{it} / {en}"

        def layer(key, kind):
            return [{"kind": kind, "colour": o.colour, "hatch": None, "text": both(o.legend_it, o.legend_en)}
                    for o in overlays if o.key == key and seen(o.geoms)]

        rows += layer("stones", "original")
        for state, (_kind, code) in (("restored", RESTORED), ("lost", LOST)):
            if seen(_geom(f) for f in rest if state_of(f) == state):
                colour, hatch = style(code)
                rows.append({"kind": "treatment" if state == "restored" else "loss", "colour": colour, "hatch": hatch,
                             "text": " / ".join(STATES[state])})
        rows += layer("hypotheses", "hypothesis")
        rest = [f for f in rest if not state_of(f)]
    kinds = _kinds(rest)
    for code in _codes_present(dict(ctx, features=rest)):
        colour, hatch = style(code)
        if paper == "A3":
            text = legend_line(ctx["vocab"], code)
        else:
            text = glossary_names(ctx["vocab"], code)["it" if lang() == "it" else "en"]
        rows.append({"kind": kinds[code], "colour": colour, "hatch": hatch, "text": text})
    return rows


def _campaign_texts(chunk, ctx, n, states: bool, opening: int, number: int, when=str) -> list[str]:
    """The lines of the title block under the name of the elevation; on a restoration elevation the campaigns compared,
    and of the classes only those chosen. ``when`` writes the dates of the campaigns."""
    from .assess import class_text

    c, language = ctx["campaign"], lang()
    rc = records.assessment(chunk, c["date"]) or {}
    classes = c.get("classes") or {}
    if states:
        from .restoration import caveat, earlier_campaigns, unverified_parts

        lines = [t("Prospetto di restauro", "Restoration elevation")]
        if unverified_parts(chunk, c["id"]):
            lines.append(caveat())
        doc = getattr(chunk, "document", None)
        earlier = earlier_campaigns(doc, chunk, c["id"]) if doc is not None else []
        lines += [t(f"Campagna precedente: {x['name']} del {when(x['date'])}",
                    f"Earlier campaign: {x['name']} of {when(x['date'])}")
                  for x in {x["id"]: x for _chunk, x in earlier}.values()]
        lines.append(t(f"Campagna successiva: {c['name']} del {when(c['date'])}",
                       f"Later campaign: {c['name']} of {when(c['date'])}"))
    else:
        lines = [t(f"Campagna: {c['name']} del {when(c['date'])}", f"Campaign: {c['name']} of {when(c['date'])}")]
    who = [x for x in (c.get("surveyor"), c.get("method")) if x]
    if who:
        lines.append(t("Rilevatore e metodo: ", "Surveyor and method: ") + " · ".join(who))
    lines.append(t(f"Scala 1:{n}  ·  stampata il {time.strftime('%d/%m/%Y')}",
                   f"Scale 1:{n}  ·  printed on {time.strftime('%Y-%m-%d')}"))
    if number:
        lines.append(t(f"Lesioni: aperture delle {opening} più larghe; le altre con il numero della "
                       "tabella Lesioni", f"Cracks: openings of the {opening} widest; the others with "
                       "their number of the Cracks table"))
    chosen = [classes.get("cc"), classes.get("uc"), rc.get("rc")]
    if chosen[0] is not None or not states:
        lines.append(class_text("cc", chosen[0], language) if chosen[0] is not None
                     else t("CC non scelta", "CC not chosen"))
    if chosen[1] is not None or not states:
        lines.append(class_text("uc", chosen[1], language) if chosen[1] is not None
                     else t("UC non scelta", "UC not chosen"))
    if chosen[2] is not None or not states:
        lines.append(class_text("rc", chosen[2], language) + t(" (dell'oggetto, alla data)",
                                                               " (of the object, on the date)")
                     if chosen[2] is not None else t("RC non scelta", "RC not chosen"))
    if classes.get("reason"):
        lines.append(t("Motivo: ", "Reason: ") + str(classes["reason"]))
    if any(x is not None for x in chosen) or not states:
        lines.append(t("Classi EN 16096:2012 scelte dal rilevatore; lessico ICOMOS-ISCS 2008 e UNI 11182:2006",
                       "EN 16096:2012 classes chosen by the surveyor; vocabulary ICOMOS-ISCS 2008 and UNI 11182:2006"))
    return lines


def _draw_hypotheses(ax, layers, features, per_m: float, window, taken: list) -> None:
    """The outlines of the hypotheses over everything, dashed and not filled, then their labels, off the outlines of
    the ``features`` too where there is room."""
    import matplotlib.patches as mpatches
    from shapely.geometry import box
    from shapely.ops import unary_union

    i = 0
    for overlay in layers:
        for g in overlay.geoms:
            path = _path(g)
            if path is not None:
                ax.add_patch(mpatches.PathPatch(path, fc="none", ec=overlay.colour, lw=1.1, ls=HYPOTHESIS_DASH, zorder=4,
                                                gid=f"state-hypothesis-{i}"))
                i += 1
    lines = unary_union([g.boundary if g.geom_type.endswith("Polygon") else g
                         for g in [*features, *(g for o in layers for g in o.geoms)]])
    for overlay in layers:
        for g, label in zip(overlay.geoms, overlay.labels or []):
            parts = [p for p in _flat([g]) if p.intersects(box(*window))]
            if parts:
                x, y = _place_label(max(parts, key=lambda p: p.area), label, 5, per_m, window, lines, taken)
                ax.text(x, y, label, color=overlay.colour, fontsize=5, ha="center", va="center", clip_on=True, zorder=5,
                        bbox={"boxstyle": "round,pad=0.1", "fc": "white", "ec": "none"})


def figure(chunk, cid: str, scale: int | None = None, bounds=None, overlays=None, paper: str = "A3",
           leaf: Leaf | None = None) -> tuple:
    """The plate of :func:`plate` as a matplotlib figure, to be saved with the settings ``RC``, and ``{"scale", "bounds",
    "labels", "numbers"}``. ``leaf``: an A4 page of a report, see :class:`Leaf`."""
    import matplotlib.patches as mpatches
    from matplotlib.colors import to_rgba
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from shapely.geometry import MultiPolygon, box

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    from .restoration import LOST, RESTORED, on_elevation, state_of

    if paper not in PAPERS:
        raise ValueError(t(f"il foglio è uno fra {', '.join(PAPERS)}, non {paper!r}",
                           f"the paper is one of {', '.join(PAPERS)}, not {paper!r}"))
    states, compact = overlays is not None, overlays is not None or paper != "A3"
    ctx = _context(chunk, cid)
    if states:
        ctx = on_elevation(ctx)
    c, entry, vocab, leg = ctx["campaign"], ctx["entry"], ctx["vocab"], ctx["legend"]
    u0, v0, u1, v1 = frame(chunk, cid, bounds, overlays)
    window = box(u0, v0, u1, v1)
    width_m, height_m = u1 - u0, v1 - v0
    # the cracks in the frame: their opening printed, or - too many - the widest ones and the others' numbers
    numbers = _o().crack_numbers(ctx)
    shown = [f for f in ctx["features"] if f["kind"] == "crack" and _geom(f).intersects(window)]
    if len(shown) <= LABELS:
        opening = {f["id"] for f in shown}
    else:
        widest = sorted((f for f in shown if f.get("width_mm") is not None), key=lambda f: -float(f["width_mm"]))
        opening = {f["id"] for f in widest[:LABELS]}
    labels = {"opening": 0, "number": 0}

    def style(code):
        s = leg.get(code) or {"colour": "#808080", "hatch": {"mpl": "//"}}
        return s["colour"], (s.get("hatch") or {}).get("mpl") or None

    title, when = entry.get("name", ""), day if leaf else str
    listed = ctx  # what the legend tells of
    if leaf and leaf.part:
        title += " - " + t("Tratto {} di {}", "Part {} of {}").format(*leaf.part)
        listed = dict(ctx, features=[f for f in ctx["features"] if _geom(f).intersects(window)])

    def campaign_texts(scale, with_opening, with_number):
        out = _campaign_texts(chunk, ctx, scale, states, with_opening, with_number, when)
        if leaf and leaf.part:
            out.insert(0, t(f"u da {num(u0, 2)} a {num(u1, 2)} m lungo la faccia",
                            f"u from {num(u0, 2)} to {num(u1, 2)} m along the face"))
        return out

    # the sheet: on a restoration elevation and on an A4 the title block is as high as its texts need
    title_mm, rows, sheet = TITLE_MM, None, SHEET

    def block(page):  # the title block of a compact sheet, and what it leaves to the drawing
        block_w = MIN_WIDTH_MM if paper == "A3" else page[0] - 2 * MARGIN_MM
        texts = campaign_texts(None, len(opening), len(shown) - len(opening))
        least = TITLE_MM if paper == "A3" else TITLE_A4_MM
        grid, need = _legend_grid([r["text"] for r in rows], (1.0 - LEFT) * block_w - 3.0, least - 16.0 - 11.0)
        name = _fit(title, LEFT * block_w - 4.0, 10, "bold")
        texts = [line for x in texts for line in _fit(x, LEFT * block_w - 4.0, 5.5)]
        title_mm = max(least, 16.0 + need + 11.0, 16.0 + 4.6 * len(name) + LINE_MM * len(texts) + 7.0)
        return block_w, grid, name, title_mm, (page[0] - 2 * MARGIN_MM, page[1] - 2 * MARGIN_MM - title_mm)

    if compact:
        page = PAPERS[paper][::-1] if leaf and leaf.landscape else PAPERS[paper]
        rows = _rows(listed, overlays, window, style, paper)
        block_w, grid, name, title_mm, sheet = block(page)
    n = int(scale or choose_scale(width_m, height_m, sheet))
    if leaf and leaf.landscape is None and paper == "A4" and not scale and n >= TURN_FROM:
        turned = block(page[::-1])
        if min(turned[-1]) > 0 and choose_scale(width_m, height_m, turned[-1]) < n:
            page, (block_w, grid, name, title_mm, sheet) = page[::-1], turned
            n = choose_scale(width_m, height_m, sheet)
    draw_w, draw_h = width_m * 1000.0 / n, height_m * 1000.0 / n
    fig_w = max(draw_w, MIN_WIDTH_MM) + 2 * MARGIN_MM
    fig_h = draw_h + title_mm + 2 * MARGIN_MM
    ax_x, ax_y = MARGIN_MM, MARGIN_MM + title_mm
    if paper != "A3":  # the sheet as it is (larger only for a scale that does not fit), the drawing in its middle
        fig_w, high = max(page[0], draw_w + 2 * MARGIN_MM), max(page[1], fig_h)
        ax_y, fig_h = ax_y + (high - fig_h) / 2.0, high
    if compact:
        ax_x = (fig_w - draw_w) / 2.0
    fig = Figure(figsize=(fig_w / 25.4, fig_h / 25.4))
    ax = fig.add_axes([ax_x / fig_w, ax_y / fig_h, draw_w / fig_w, draw_h / fig_h])
    ortho, _relief = elevation_paths(chunk, entry)
    if ortho.exists():
        got = _ortho_window(ortho, (u0, v0, u1, v1), n * 25.4 / PRINT_DPI / 1000.0)
        if got is not None:
            ax.imshow(got[0], extent=got[1], interpolation="bilinear", alpha=0.85)
    per_m = 1000.0 / n  # mm on the sheet
    taken = []  # the boxes of the labels, for those of the hypotheses to keep off
    for overlay in overlays or []:
        if overlay.key != "hypotheses":
            ax.add_patch(mpatches.PathPatch(_path(MultiPolygon(_flat(overlay.geoms))), fc="none", ec=overlay.colour,
                                            lw=stone_width(n), gid="state-original"))

    notes = 0
    drawn = {"restored": 0, "lost": 0}
    for f in _order(ctx):
        g = _geom(f)
        state = state_of(f)
        colour, hatch = style(f["code"])
        if states and state:  # one colour and one hatch for a state, whatever its term
            colour, hatch = style(RESTORED[1] if state == "restored" else LOST[1])
        if f["kind"] in ("decay", "loss", "treatment") and g.geom_type in ("Polygon", "MultiPolygon"):
            path = _path(g)
            if path is None:
                continue
            if f["kind"] in ("decay", "loss"):
                patch = mpatches.PathPatch(path, fc=to_rgba(colour, 0.30), ec=to_rgba(colour, 1.0), lw=0.6,
                                           hatch=hatch)
            else:
                done = bool((f.get("treatment") or {}).get("done") or (states and state))  # never as a hypothesis
                patch = mpatches.PathPatch(path, fc="none", ec=colour, lw=1.0, hatch=hatch,
                                           ls="-" if done else "--")
            if state == "lost" or (states and state):
                patch.set_gid(f"state-{state}-{drawn[state]}")
                drawn[state] += 1
            ax.add_patch(patch)
        elif f["kind"] in ("crack", "treatment"):
            done = f["kind"] == "crack" or bool((f.get("treatment") or {}).get("done") or (states and state))
            for part in _parts(g, "LineString"):
                xy = np.asarray(part.coords)
                ax.plot(xy[:, 0], xy[:, 1], color=colour, lw=1.2 if f["kind"] == "crack" else 2.4,
                        ls="-" if done else "--", alpha=1.0 if f["kind"] == "crack" else 0.7,
                        solid_capstyle="round")
            if f["kind"] == "crack" and g.intersects(window):
                inside = g.intersection(window)
                a = _anchor(inside if not inside.is_empty and inside.length > 0 else g)
                if f["id"] in opening and _opening(f):
                    text, labels["opening"] = f" {_opening(f)}", labels["opening"] + 1
                elif f["id"] not in opening:
                    text, labels["number"] = f" {numbers[f['id']]}", labels["number"] + 1
                else:
                    text = ""
                if text:
                    ax.text(a.x, a.y, text, color=colour, fontsize=5, va="bottom", clip_on=True,
                            bbox={"boxstyle": "round,pad=0.1", "fc": "white", "ec": "none", "alpha": 0.7})
                    taken.append(box(a.x, a.y, a.x + _text_mm(text, 5) / per_m, a.y + 2.5 / per_m))
        elif f["kind"] == "note":
            notes += 1
            a = _anchor(g)
            ax.plot([a.x], [a.y], marker="o", ms=4, mfc="white", mec=colour, mew=1.0)
            ax.text(a.x, a.y, f"  {notes}", color=colour, fontsize=5, va="center", clip_on=True)
    _draw_hypotheses(ax, [o for o in overlays or [] if o.key == "hypotheses"],
                     [_geom(f) for f in ctx["features"]], per_m, (u0, v0, u1, v1), taken)
    ax.set_xlim(u0, u1)
    ax.set_ylim(v0, v1)
    ax.set_aspect("equal")
    ax.tick_params(labelsize=5)
    if states:
        for axis, low, high in ((ax.xaxis, u0, u1), (ax.yaxis, v0, v1)):
            values = marks(low, high)
            axis.set_ticks(values, marks_text(values))
    ax.set_xlabel(t("u lungo la faccia (m)", "u along the face (m)"), fontsize=6)
    ax.set_ylabel(t("quota (m)", "height (m)") if entry.get("v_is_height") else "v (m)", fontsize=6)
    # the scale bar, in the drawing's metres, below it
    bar = _bar_length(width_m)
    by = (ax_y - 10.0) / fig_h
    bx = ax_x / fig_w
    bw = bar * 1000.0 / n / fig_w
    halves = fig.add_axes([bx, by, bw, 2.0 / fig_h])
    halves.set_axis_off()
    halves.add_patch(mpatches.Rectangle((0, 0), 0.5, 1, color="black"))
    halves.add_patch(mpatches.Rectangle((0.5, 0), 0.5, 1, fc="white", ec="black", lw=0.5))
    halves.set_xlim(0, 1)
    halves.set_ylim(0, 1)
    fig.text(bx, by - 1.0 / fig_h, "0", fontsize=6, va="top")
    fig.text(bx + bw, by - 1.0 / fig_h, f"{num(bar, 2 if bar < 1 else 0)} m", fontsize=6, va="top", ha="center")
    # the direction the face looks to
    az = _facing(chunk, entry)
    if az is not None:
        size = 12.0
        na = fig.add_axes([1 - (MARGIN_MM + size) / fig_w, by - (7.0 if compact else 4.0) / fig_h, size / fig_w,
                           size / fig_h])
        na.set_axis_off()
        na.set_xlim(-1.3, 1.3)
        na.set_ylim(-1.3, 1.3)
        na.set_aspect("equal")
        na.add_patch(mpatches.Circle((0, 0), 1.0, fc="none", ec="black", lw=0.5))
        na.annotate("", xy=(0, 1.0), xytext=(0, 0), arrowprops={"arrowstyle": "-|>", "lw": 0.6, "color": "black"})
        na.text(0, 1.12, "N", ha="center", va="bottom", fontsize=5)
        r = np.radians(az)
        na.annotate("", xy=(np.sin(r), np.cos(r)), xytext=(0, 0),
                    arrowprops={"arrowstyle": "-|>", "lw": 0.9, "color": "#d62728"})
        fig.text(1 - (MARGIN_MM + (size + 1.0 if compact else 0.0)) / fig_w, by - (0.0 if compact else 5.0) / fig_h,
                 t(f"faccia esposta a {num(az, 0)}° ({_cardinal(az)})", f"face looking {num(az, 0)}° "
                   f"({_cardinal(az)})"), fontsize=5, va="top", ha="right", color="#d62728")
    # the title block: the campaign on the left, the legend on the right
    tb_w = fig_w - 2 * MARGIN_MM
    tb_h = title_mm - 16.0
    tb = fig.add_axes([MARGIN_MM / fig_w, MARGIN_MM / fig_h, tb_w / fig_w, tb_h / fig_h])
    tb.set_xticks([])
    tb.set_yticks([])
    for side in tb.spines.values():
        side.set_linewidth(0.8)
    left = LEFT
    tb.axvline(left, color="black", lw=0.5)
    if compact:
        texts = campaign_texts(n, labels["opening"], labels["number"])
        texts = [line for x in texts for line in _fit(x, LEFT * block_w - 4.0, 5.5)]
        for i, line in enumerate(name):
            tb.text(2.0 / tb_w, 1.0 - (2.0 + 4.6 * i) / tb_h, line, fontsize=10, weight="bold", va="top",
                    transform=tb.transAxes)
        for i, line in enumerate(texts):
            tb.text(2.0 / tb_w, 1.0 - (2.5 + 4.6 * len(name) + LINE_MM * i) / tb_h, line, fontsize=5.5, va="top",
                    transform=tb.transAxes)
    else:
        tb.text(0.01, 0.92, entry.get("name", ""), fontsize=10, weight="bold", va="top", transform=tb.transAxes)
        chars = int(left * tb_w / 1.25)
        texts = _campaign_texts(chunk, ctx, n, states, labels["opening"], labels["number"])
        tb.text(0.01, 0.72, "\n".join(_wrap(x, chars) for x in texts), fontsize=5.5, va="top",
                transform=tb.transAxes, linespacing=1.35)
    tb.text(left - 0.01, 1.6 / tb_h if compact else 0.04,
            "pyarchinit-photogrammetry · " + t("Conservazione", "Conservation"), fontsize=4.5,
            ha="right", transform=tb.transAxes, color="#666666")
    # the legend of the terms present
    tb.text(left + (2.0 / tb_w if compact else 0.01), 1.0 - 2.5 / tb_h if compact else 0.94,
            t("Legenda (colori e retini del plugin: nessuna norma li prescrive)",
              "Legend (the plugin's colours and hatches: no standard prescribes them)"),
            fontsize=5.5, weight="bold", va="top", transform=tb.transAxes)

    def swatch(x, y, w, h, kind, colour, hatch):  # the lower left corner, in the block's fractions
        if kind == "crack":
            tb.add_line(Line2D([x, x + w], [y + h / 2, y + h / 2], color=colour, lw=1.2, transform=tb.transAxes))
        elif kind == "note":
            tb.add_line(Line2D([x + w / 2], [y + h / 2], marker="o", ms=3, mfc="white", mec=colour,
                               transform=tb.transAxes))
        else:
            fc = "none" if kind in ("treatment", "original", "hypothesis") else to_rgba(colour, 0.30)
            dashed = {"ls": HYPOTHESIS_DASH, "lw": 1.0} if kind == "hypothesis" else {"lw": 0.5}
            tb.add_patch(mpatches.Rectangle((x, y), w, h, fc=fc, ec=colour, hatch=hatch, transform=tb.transAxes,
                                            **dashed))

    if compact:
        w, h = SWATCH_MM[0] / tb_w, SWATCH_MM[1] / tb_h
        for row, (x, y, lines) in zip(rows, grid):
            x, y = left + 2.0 / tb_w + x / tb_w, 1.0 - (6.5 + y) / tb_h
            swatch(x, y - h / 2, w, h, row["kind"], row["colour"], row["hatch"])
            tb.text(x + w + 1.5 / tb_w, y, "\n".join(lines), fontsize=LEGEND_PT, va="center", transform=tb.transAxes)
    else:
        codes = _codes_present(ctx)
        row_mm = 3.4
        rows = max(1, int((tb_h - 8.0) // row_mm))
        cols = max(1, int(np.ceil(len(codes) / rows)))
        col_w = (1.0 - left - 0.02) / cols
        kinds = _kinds(ctx["features"])
        sw, sh = 5.0 / tb_w, 2.2 / tb_h  # a swatch, in the block's fractions
        for i, code in enumerate(codes):
            col, row = divmod(i, rows)
            x = left + 0.01 + col * col_w
            y = 1.0 - (6.5 + (row + 1) * row_mm) / tb_h
            swatch(x, y, sw, sh, kinds.get(code), *style(code))
            text = legend_line(vocab, code)
            tb.text(x + sw + 0.005, y + sh / 2, _wrap(text, int(col_w * tb_w / 0.95)) if cols > 1 else text,
                    fontsize=4.5, va="center", transform=tb.transAxes)
    if any(f["kind"] == "treatment" and not (states and state_of(f)) for f in listed["features"]):
        tb.text(left + (2.0 / tb_w if compact else 0.01), 1.6 / tb_h if compact else 0.03,
                t("Interventi: contorno continuo = eseguito, tratteggiato = da eseguire",
                  "Treatments: solid outline = done, dashed = to be done"),
                fontsize=4.5, transform=tb.transAxes, color="#444444")
    return fig, {"scale": n, "bounds": (u0, v0, u1, v1), "labels": labels["opening"], "numbers": labels["number"]}


def strips(window, scale: int) -> list[tuple]:
    """The ``window`` cut along u in as few equal windows as fit the width of an A4 in landscape at 1:``scale``, each
    ``OVERLAP_M`` over the next."""
    u0, v0, u1, v1 = window
    widest = (PAPERS["A4"][1] - 2 * MARGIN_MM) * scale / 1000.0
    n = max(1, int(np.ceil((u1 - u0 - OVERLAP_M) / (widest - OVERLAP_M) - 1e-9)))
    step = (u1 - u0 - OVERLAP_M) / n
    return [(u0 + i * step, v0, u1 if i == n - 1 else u0 + (i + 1) * step + OVERLAP_M, v1) for i in range(n)]


def details(chunk, cid: str, overlays, overview: dict) -> tuple[list, list, int]:
    """The strips of a long wall, whose drawing in one page is at 1:``TURN_FROM`` or smaller (``overview``, what
    :func:`figure` says of it): their figures, A4 in landscape, their windows and their scale, ``DETAIL`` or the next one
    at which the height fits; no figures when none is larger than the overview."""
    high = overview["bounds"][3] - overview["bounds"][1]
    for n in SCALES:
        if overview["scale"] < TURN_FROM or not DETAIL <= n < overview["scale"]:
            continue
        if high * 1000.0 / n > PAPERS["A4"][0] - 2 * MARGIN_MM - TITLE_A4_MM:  # whatever the title block
            continue
        windows = strips(overview["bounds"], n)
        figures = []
        for i, w in enumerate(windows, 1):
            fig, _made = figure(chunk, cid, n, w, overlays, "A4", Leaf(True, (i, len(windows))))
            if fig.get_size_inches()[1] * 25.4 > PAPERS["A4"][0] + 0.1:  # its title block leaves no room
                break
            figures.append(fig)
        else:
            return figures, windows, n
    return [], [], 0


def mark_strips(fig, windows, scale: int, page: int) -> None:
    """Over the drawing of ``fig`` where each of the ``windows`` drawn in detail begins and ends, with its number, and
    the pages they are on, from ``page``."""
    ax = fig.axes[0]
    v1, per_mm = ax.get_ylim()[1], 1.0 / (ax.get_position().height * fig.get_size_inches()[1] * 25.4)
    per_mm *= ax.get_ylim()[1] - ax.get_ylim()[0]  # metres for a millimetre on the sheet
    style = {"color": "#333333", "lw": 0.6, "clip_on": False}
    for i, (u0, _v0, u1, _v1) in enumerate(windows):
        y = v1 + (2.0 + 1.2 * (i % 2)) * per_mm  # two heights: the ends of two strips cross
        ax.plot([u0, u0, u1, u1], [v1 + 0.5 * per_mm, y, y, v1 + 0.5 * per_mm], gid=f"strip-{i + 1}", **style)
        ax.text((u0 + u1) / 2.0, v1 + 3.8 * per_mm, str(i + 1), fontsize=6, ha="center", va="bottom", color="#333333")
    n = len(windows)
    ax.text(ax.get_xlim()[0], v1 + 7.5 * per_mm,
            t(f"Tratti 1-{n} alle pagine {page}-{page + n - 1}, scala 1:{scale}",
              f"Parts 1-{n} on pages {page}-{page + n - 1}, scale 1:{scale}"), fontsize=6, va="bottom", color="#333333")


def plate(chunk, cid: str, folder=None, scale: int | None = None, formats=("svg", "pdf"), stem: str = "tavola",
          bounds=None, overlays=None, paper: str = "A3") -> dict:
    """The plate of the campaign ``cid`` (A3 landscape, as the masonry plugin's) in ``folder`` (default the
    campaign's folder), framing ``bounds`` (:func:`frame`: by default the accepted features' extent plus half a
    metre, within the face). The orthophoto is read in that window at the pixel the scale needs at ``PRINT_DPI``.
    The cracks' openings are printed up to ``LABELS`` cracks in the frame; beyond, the ``LABELS`` widest get their
    opening and the others their number of the *Lesioni* table. ``overlays`` (a list, also empty) makes it a restoration
    elevation, framed on all that it draws, and ``paper="A4"`` a portrait sheet: see the module.
    Returns ``{"svg", "pdf", "scale", "bounds",
    "labels", "numbers"}`` (``"png"`` instead of the vector files when matplotlib cannot write them here)."""
    import matplotlib

    fig, out = figure(chunk, cid, scale, bounds, overlays, paper)
    folder = Path(folder) if folder else records.campaign_folder(chunk, records.campaign(chunk, cid)["elevation"], cid)
    folder.mkdir(parents=True, exist_ok=True)
    with matplotlib.rc_context(RC):
        try:
            for ext in formats:
                path = folder / f"{stem}.{ext}"
                fig.savefig(path, format=ext, **({"dpi": 200} if ext == "png" else {}))
                out[ext] = path
        except (ValueError, ImportError):  # a matplotlib without its vector backends (an old packaged program)
            path = folder / f"{stem}.png"
            fig.savefig(path, format="png", dpi=200)
            out["png"] = path
    return out
