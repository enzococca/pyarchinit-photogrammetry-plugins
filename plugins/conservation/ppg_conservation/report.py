"""The pages of a restoration report after its drawing (A4 portrait, matplotlib's Figure API, the plate's font): the
campaigns compared, the method with the settings and the alignment the comparison was really made with
(:func:`.records.restoration_runs`), the areas of the four states, the hypotheses with their epochs. The texts flow from
one page to the next: a row of a table is never cut, and its head comes again."""
from __future__ import annotations

from . import records
from .compare import MARKER_TOLERANCE, PHASE_MIN_RESPONSE, PHASE_TOLERANCE
from .plate import HYPOTHESIS_DASH, MARGIN_MM, PAPERS, _fit
from .texts import day, num, plural, t

WIDTH, HEIGHT = PAPERS["A4"]
COLUMN = WIDTH - 2 * MARGIN_MM
BODY, HEAD, SMALL = 8.5, 10.5, 7.5  # pt
PAD = 1.4  # mm in the cells of a table
GREY = "#555555"


def _line(size: float) -> float:
    """The height of a line (mm) at ``size`` points."""
    return size * 25.4 / 72.0 * 1.4


class _Flow:
    """The pages, filled from the top; ``y`` is where the next thing goes, mm from the top of the page."""

    def __init__(self):
        self.pages = []
        self.new_page()

    def new_page(self) -> None:
        from matplotlib.figure import Figure

        self.pages.append(Figure(figsize=(WIDTH / 25.4, HEIGHT / 25.4)))
        self.y = MARGIN_MM

    def room(self, height: float) -> bool:
        """Whether ``height`` mm are left on the page; a new one is begun when they are not."""
        if self.y + height <= HEIGHT - MARGIN_MM or self.y <= MARGIN_MM:
            return True
        self.new_page()
        return False

    def write(self, x: float, y: float, text: str, size: float, **more) -> None:
        """A line whose top is at ``y``: placed by its baseline, the same with and without accents."""
        self.pages[-1].text(x / WIDTH, 1.0 - (y + size * 25.4 / 72.0) / HEIGHT, text, fontsize=size, va="baseline",
                            parse_math=False, **more)

    def rule(self, y: float, width: float = 0.5, colour: str = "#999999") -> None:
        from matplotlib.lines import Line2D

        fig = self.pages[-1]
        fig.add_artist(Line2D([MARGIN_MM / WIDTH, 1.0 - MARGIN_MM / WIDTH], [1.0 - y / HEIGHT] * 2, lw=width,
                              color=colour))

    def paragraph(self, text: str, size: float = BODY, weight: str = "normal", after: float = 1.6, **more) -> None:
        for line in _fit(text, COLUMN, size, weight):
            self.room(_line(size))
            self.write(MARGIN_MM, self.y, line, size, weight=weight, **more)
            self.y += _line(size)
        self.y += after

    def heading(self, text: str, keep: float = 16.0) -> None:
        """A heading, on the same page as the first ``keep`` mm of what it names."""
        if self.y > MARGIN_MM:
            self.y += 4.0
        self.room(_line(HEAD) + 1.5 + keep)
        self.paragraph(text, HEAD, "bold", after=1.5)

    def table(self, headers: list, rows: list, widths: list, right=(), dashes=None) -> None:
        """A table with the columns ``widths`` (mm; those of ``right`` aligned on the right); ``dashes``: the colours of
        a dashed line drawn in the first cell of each row."""
        from matplotlib.lines import Line2D
        from matplotlib.patches import Rectangle

        def cells(row, weight="normal"):
            lines = [_fit(str(x), w - 2 * PAD, SMALL, weight) for x, w in zip(row, widths)]
            return lines, max(map(len, lines)) * _line(SMALL) + 2 * PAD

        def put(lines, weight="normal"):
            x = MARGIN_MM
            for i, (cell, w) in enumerate(zip(lines, widths)):
                at, side = (x + w - PAD, "right") if i in right else (x + PAD, "left")
                for k, line in enumerate(cell):
                    self.write(at, self.y + PAD + k * _line(SMALL), line, SMALL, ha=side, weight=weight)
                x += w

        head, head_h = cells(headers, "bold")

        def top():
            self.pages[-1].add_artist(Rectangle(
                (MARGIN_MM / WIDTH, 1.0 - (self.y + head_h) / HEIGHT), sum(widths) / WIDTH, head_h / HEIGHT,
                fc="#eeeeee", ec="none", zorder=0))
            put(head, "bold")
            self.y += head_h
            self.rule(self.y, 0.8, "black")

        ready = [cells(row) for row in rows]
        self.room(head_h + (ready[0][1] if ready else 0.0))
        top()
        for i, (lines, h) in enumerate(ready):
            if not self.room(h):
                top()
            if dashes:
                y = 1.0 - (self.y + PAD + _line(SMALL) / 2.0) / HEIGHT
                self.pages[-1].add_artist(Line2D([(MARGIN_MM + PAD) / WIDTH, (MARGIN_MM + widths[0] - PAD) / WIDTH],
                                                 [y, y], color=dashes[i], lw=1.1, ls=HYPOTHESIS_DASH))
            put(lines)
            self.y += h
            self.rule(self.y, 0.3)
        self.y += 2.0


def _exact(value, least: int = 0) -> str:
    """A setting with the decimals it has, ``least`` of them at least and four at most."""
    value = float(value)
    return num(value, next((d for d in range(least, 4) if abs(value - round(value, d)) < 1e-9), 4))


def _alignment(a: dict) -> str:
    """What :func:`.compare.check_alignment` found, in the language of the report."""
    if a.get("method") == "same":
        return t("Allineamento: le due campagne sono sullo stesso rilievo, non c'è nulla da verificare.",
                 "Alignment: the two campaigns are on the same survey, there is nothing to check.")
    if a.get("method") == "markers":
        n, gap, limit = int(a["markers"]), num(a["shift_m"] * 100, 1), num(MARKER_TOLERANCE * 100, 0)
        seen = plural(n, ("marker visto", "marker visti"), ("marker", "markers"))
        return t(f"Allineamento dei due rilievi verificato con {seen} sulle due facce: scarto massimo {gap} cm "
                 f"(limite {limit} cm).",
                 f"Alignment of the two surveys checked with {seen} seen on both faces: largest gap {gap} cm "
                 f"(limit {limit} cm).")
    px, cm, limit = num(a["shift_px"], 1), num(a["shift_m"] * 100, 1), num(PHASE_TOLERANCE, 0)
    return t(f"Allineamento dei due rilievi verificato sulle ortofoto, per correlazione di fase (nessun marker in "
             f"comune): spostamento {px} pixel, {cm} cm (limite {limit} pixel).",
             f"Alignment of the two surveys checked on the orthophotos, by phase correlation (no marker in common): "
             f"shift {px} pixels, {cm} cm (limit {limit} pixels).")


def _accepted(run: dict) -> str:
    """The alignment of a comparison made although the check refused it: that the two surveys were found not aligned, or
    that it could not tell; that the operator accepted it, how far the two reliefs agree, the threshold."""
    from .restoration import NEAR_CM

    a, measured = run["alignment"], run.get("agreement") or {}
    measured_gap = True
    if a.get("method") == "markers":
        n, gap, limit = int(a["markers"]), num(a["shift_m"] * 100, 1), num(MARKER_TOLERANCE * 100, 0)
        seen = plural(n, ("marker visto", "marker visti"), ("marker", "markers"))
        found = t(f"{seen} sulle due facce: scarto massimo {gap} cm, oltre il limite di {limit} cm.",
                  f"{seen} seen on both faces: largest gap {gap} cm, over the limit of {limit} cm.")
    elif a.get("shift_px") is None:
        measured_gap = False
        found = t("nessun marker in comune, e le ortofoto hanno troppo poco in comune per la correlazione di fase.",
                  "no marker in common, and the orthophotos have too little in common for the phase correlation.")
    elif a.get("response") is not None and a["response"] < PHASE_MIN_RESPONSE:
        measured_gap = False
        response, limit = num(a["response"], 3), num(PHASE_MIN_RESPONSE, 2)
        found = t(f"nessun marker in comune, e la correlazione di fase delle ortofoto è troppo debole ({response}; "
                  f"minimo {limit}).",
                  f"no marker in common, and the phase correlation of the orthophotos is too weak ({response}; least "
                  f"{limit}).")
    else:
        px, cm, limit = num(a["shift_px"], 1), num(a["shift_m"] * 100, 1), num(PHASE_TOLERANCE, 0)
        found = t(f"nessun marker in comune, e per correlazione di fase le ortofoto sono spostate di {px} pixel, {cm} cm, "
                  f"oltre il limite di {limit} pixel.",
                  f"no marker in common, and by phase correlation the orthophotos are {px} pixels, {cm} cm apart, over "
                  f"the limit of {limit} pixels.")
    if measured_gap:
        text = t("La verifica dell'allineamento ha trovato i due rilievi NON allineati: ",
                 "The check of the alignment found the two surveys NOT aligned: ") + found + t(
            " Il confronto è stato accettato dall'operatore. ", " The comparison was accepted by the operator. ")
    else:
        text = t("L'allineamento dei due rilievi NON è stato verificato: il confronto è stato accettato dall'operatore. "
                 "Esito della verifica: ",
                 "The alignment of the two surveys was NOT verified: the comparison was accepted by the operator. "
                 "Outcome of the check: ") + found + " "
    near = num(NEAR_CM, 0)
    if measured.get("median_cm") is not None:
        median, spread = num(measured["median_cm"], 1), num(measured["spread_cm"], 1)
        share = num(100 * measured["share"], 0)
        text += t(f"Nelle celle rilevate da entrambi e distanti meno di {near} cm ({share} % di quelle in comune) la "
                  f"faccia successiva è a {median} cm dalla precedente (mediana; positivo verso chi guarda), con una "
                  f"dispersione di {spread} cm (1,4826 volte lo scarto assoluto mediano). ",
                  f"In the cells both surveyed and less than {near} cm apart ({share} % of those in common) the later "
                  f"face is {median} cm from the earlier one (median; positive towards the viewer), with a spread of "
                  f"{spread} cm (1.4826 times the median absolute deviation). ")
    elif measured:
        text += t(f"Nessuna cella rilevata da entrambi è distante meno di {near} cm. ",
                  f"No cell both surveyed is less than {near} cm apart. ")
    cm = _exact(run["threshold_cm"], 1)
    return text + t(f"I rilievi non sono stati spostati. Soglia usata: {cm} cm.",
                    f"The surveys were not moved. Threshold used: {cm} cm.")


def _method(chunk, cid: str, names: dict) -> list[str]:
    """The paragraphs of the method: each comparison recorded, with its settings, and where the accepted parts come
    from; ``names``: the earlier campaigns by id."""
    from .restoration import SOURCE, _state_lines, _state_polygons, state_of

    later = records.campaign(chunk, cid)["name"]
    features = [f for f in records.features(chunk, cid, status="accepted") if state_of(f)]

    def count(found) -> int:  # polygons, as the table counts them
        return sum(len(_state_polygons([f], state_of(f))) for f in found)

    def lines(state) -> int:
        return len(_state_lines(features, state))

    compared = [f for f in features if f.get("source") == SOURCE]
    out, told = [], set()
    for run in records.restoration_runs(chunk, cid):
        first = names.get(run["pair"][0]) or {}
        mine = [f for f in compared if f.get("pair") == run["pair"]]
        told |= {f["id"] for f in mine}
        own = [f for f in mine if f["id"] in (run.get("proposals") or [])]
        cell, cm = _exact(run["resolution"] * 100, 1), _exact(run["threshold_cm"], 1)
        narrow = run.get("min_width_m")
        narrow = t(f", larghezza minima {_exact(narrow * 100)} cm", f", least width {_exact(narrow * 100)} cm") \
            if narrow else ""
        out.append(t(
            f"Confronto fra «{first.get('name') or run['pair'][0]}» e «{later}», fatto il {day(run['date'])}: i rilievi "
            f"delle due facce sono messi sulla stessa griglia (celle di {cell} cm) e confrontati cella per cella nella "
            f"profondità. Soglia: {cm} cm. È proposto come restaurato ciò che nella faccia successiva sporge di almeno "
            f"{cm} cm o c'è dove prima non c'era (o non era rilevato); come perso ciò che rientra di almeno {cm} cm o "
            f"non c'è più (o non è rilevato). Area minima di una parte: {_exact(run['min_area_m2'], 2)} m²{narrow}.",
            f"Comparison of «{first.get('name') or run['pair'][0]}» with «{later}», made on {day(run['date'])}: the "
            f"reliefs of the two faces are put on one grid (cells of {cell} cm) and compared cell by cell in depth. "
            f"Threshold: {cm} cm. What stands out by at least {cm} cm in the later face, or is there where nothing was "
            f"before (or was not surveyed), is proposed as restored; what lies at least {cm} cm further back, or is no "
            f"longer there (or not surveyed), as lost. Least area of a part: {_exact(run['min_area_m2'], 2)} "
            f"m²{narrow}."))
        out.append(_accepted(run) if run["alignment"].get("ok") is False else _alignment(run["alignment"]))
        if count(own):
            out.append(plural(count(own), ("parte proposta da questo confronto e accettata.",
                                           "parti proposte da questo confronto e accettate."),
                              ("part proposed by this comparison and accepted.",
                               "parts proposed by this comparison and accepted.")))
        else:
            out.append(t("Nessuna parte proposta da questo confronto è fra quelle accettate.",
                         "No part proposed by this comparison is among those accepted."))
        doubtful = [f for f in mine if f not in own and f["id"] in (run.get("unverified") or [])]
        if count(doubtful):
            out.append(plural(count(doubtful), (
                "parte accettata viene da un confronto precedente il cui allineamento NON era verificato, accettato "
                "dall'operatore.", "parti accettate vengono da un confronto precedente il cui allineamento NON era "
                "verificato, accettato dall'operatore."), (
                "accepted part comes from an earlier comparison whose alignment was NOT verified, accepted by the "
                "operator.", "accepted parts come from an earlier comparison whose alignment was NOT verified, accepted "
                "by the operator.")))
        older = count(mine) - count(own) - count(doubtful)
        if older:
            out.append(plural(older, ("parte accettata da un confronto precedente fra le stesse campagne, i cui "
                                      "parametri non sono registrati.",
                                      "parti accettate da un confronto precedente fra le stesse campagne, i cui "
                                      "parametri non sono registrati."),
                              ("part accepted from an earlier comparison of the same campaigns, whose settings are "
                               "not recorded.",
                               "parts accepted from an earlier comparison of the same campaigns, whose settings are "
                               "not recorded.")))
    unknown = count(f for f in compared if f["id"] not in told)
    if unknown:
        out.append(plural(unknown, ("parte accettata da un confronto i cui parametri non sono registrati.",
                                    "parti accettate da un confronto i cui parametri non sono registrati."),
                          ("part accepted from a comparison whose settings are not recorded.",
                           "parts accepted from a comparison whose settings are not recorded.")))
    rest = [f for f in features if f.get("source") != SOURCE]
    other = [f for f in rest if str(f.get("source") or "").startswith("proposed:")]
    hand = count(rest) - count(other)
    if hand:
        out.append(plural(hand, ("parte restaurata o persa disegnata a mano sul prospetto.",
                                 "parti restaurate o perse disegnate a mano sul prospetto."),
                          ("restored or lost part drawn by hand on the elevation.",
                           "restored or lost parts drawn by hand on the elevation.")))
    if count(other):
        out.append(plural(count(other), ("parte proposta da altri strumenti del plugin e accettata.",
                                         "parti proposte da altri strumenti del plugin e accettate."),
                          ("part proposed by other tools of the plugin and accepted.",
                           "parts proposed by other tools of the plugin and accepted.")))
    for n, it, en in ((lines("restored"), ("restaurata", "restaurate"), "restored"),
                      (lines("lost"), ("persa", "perse"), "lost")):
        if n:
            out.append(plural(n, (f"parte {it[0]} disegnata a linea, contata con la sua lunghezza e non nell'area.",
                                  f"parti {it[1]} disegnate a linea, contate con la loro lunghezza e non nell'area."),
                              (f"{en} part drawn as a line, counted by its length and not in the area.",
                               f"{en} parts drawn as lines, counted by their length and not in the area.")))
    if not count(features) and not lines("restored") and not lines("lost"):
        out.append(t("Nessuna parte restaurata o persa accettata.", "No restored or lost part accepted."))
    if compared or records.restoration_runs(chunk, cid):
        out.append(t("Il confronto non trova i rifacimenti a filo della vecchia faccia né la ristilatura dei giunti: "
                     "si disegnano a mano.",
                     "The comparison does not find rebuilding flush with the old face or repointed joints: they are "
                     "drawn by hand."))
    return out


def _earlier(doc, chunk, cid: str, stones: dict | None) -> tuple[dict, int]:
    """The earlier campaigns of the accepted parts, of the comparisons recorded and of the ``stones`` drawn, ``{id:
    campaign}`` by date, and how many of them are no longer in the project."""
    from .restoration import state_of

    wanted = [f["pair"][0] for f in records.features(chunk, cid, status="accepted") if state_of(f) and f.get("pair")]
    wanted = dict.fromkeys(wanted + [r["pair"][0] for r in records.restoration_runs(chunk, cid)])
    found = {c["id"]: c for x in doc.chunks for c in records.campaigns(x) if c["id"] in wanted}
    gone = len(wanted) - len(found)
    if stones:
        found.setdefault(stones["id"], stones)
    return dict(sorted(found.items(), key=lambda x: str(x[1].get("date") or ""))), gone


def text_pages(doc, chunk, cid: str, layers: list, table: dict, stones_eid: str | None = None, before: int = 1) -> list:
    """The figures of the pages after the ``before`` ones of the drawing: ``layers`` as :func:`.restoration.overlays`
    gives them for ``stones_eid``, ``table`` the areas of :func:`.restoration.states_table`."""
    from pyarchinit_photogrammetry.io.tables import number_format

    from .restoration import STATES, _stones_campaign, state_of

    later = records.campaign(chunk, cid)
    entry = records._elevation(chunk, later["elevation"])
    flow = _Flow()
    flow.paragraph(t("Prospetto di restauro", "Restoration elevation"), 15, "bold", after=1.0)
    flow.paragraph(str(entry.get("name") or entry["id"]), 11, after=2.0, color=GREY)

    flow.heading(t("Campagne confrontate", "Campaigns compared"))
    stones = _stones_campaign(doc, chunk, cid, stones_eid) if any(o.key == "stones" for o in layers) else None
    earlier, gone = _earlier(doc, chunk, cid, stones)
    parts = [f for f in records.features(chunk, cid, status="accepted") if state_of(f)]
    which = [f"A{i}" if len(earlier) > 1 else "A" for i in range(1, len(earlier) + 1)]
    rows = [[f"{k} - {t('precedente', 'earlier')}", c["name"], day(c["date"])] for k, c in zip(which, earlier.values())]
    rows.append([f"B - {t('successiva', 'later')}", later["name"], day(later["date"])])
    flow.table([t("Campagna", "Campaign"), t("Nome", "Name"), t("Data", "Date")], rows, [34.0, COLUMN - 60.0, 26.0])
    if gone:
        flow.paragraph(plural(gone, ("campagna precedente non è più nel progetto.",
                                     "campagne precedenti non sono più nel progetto."),
                              ("earlier campaign is no longer in the project.",
                               "earlier campaigns are no longer in the project.")))
    elif parts and not any(f.get("pair") for f in parts) and not records.restoration_runs(chunk, cid):
        flow.paragraph(t("Le parti disegnate non indicano una campagna precedente.",
                         "The parts drawn do not name an earlier campaign."))

    flow.heading(t("Metodo", "Method"))
    for text in _method(chunk, cid, earlier):
        flow.paragraph(text)

    # the figures of the table with the decimals its Excel sheet shows
    areas = [r[3] for r in table["rows"] if r[3] is not None]
    decimals = len((number_format(areas) or "").partition(".")[2])
    rows, lines = [], any(r[4] for r in table["rows"])
    for state, row in zip(STATES, table["rows"]):
        area = "–" if row[3] is None else num(row[3], decimals)
        if state == "hypothesis" and row[3] is not None:
            area += t(" (ipotetica)", " (hypothetical)")
        dates = "; ".join(day(x) for x in (row[7] or "").split("; "))
        first = " ".join(x for x in (row[6], dates and f"({dates})") if x)
        more = ["–" if row[4] is None else row[4], "–" if row[5] is None else num(row[5], 2)] if lines else []
        rows.append([" / ".join(STATES[state]), row[1], "–" if row[2] is None else row[2], area, *more, first or "–",
                     row[10]])
    head = table["headers"]
    # the two columns of the lines only when there are any
    widths = [30.0, 12.0, 14.0, 19.0, 12.0, 20.0, 31.0] if lines else [33.0, 13.0, 15.0, 22.0, 41.0]
    more = head[4:6] if lines else []
    flow.heading(t("Aree per stato", "Areas by state"), keep=30.0)
    flow.table([*head[:4], *more, head[6], head[10]], rows, [*widths, COLUMN - sum(widths)],
               right=(1, 2, 3, 4, 5) if lines else (1, 2, 3))

    flow.heading(t("Ipotesi ricostruttive", "Reconstructive hypotheses"))
    units = [(o.colour, name, epoch) for o in layers if o.key == "hypotheses"
             for name, epoch in (o.units or [(x, None) for x in o.labels or []])]
    if units:
        flow.table([t("Segno", "Line"), t("Ipotesi", "Hypothesis"), t("Epoca", "Epoch")],
                   [["", name, epoch or t("non indicata", "not stated")] for _c, name, epoch in units],
                   [16.0, 98.0, COLUMN - 114.0], dashes=[c for c, _n, _e in units])
    else:
        flow.paragraph(t("Nessuna ipotesi su questo prospetto.", "No hypothesis on this elevation."))

    total = len(flow.pages) + before
    for i, fig in enumerate(flow.pages, before + 1):
        y = 10.0 / HEIGHT
        fig.text(MARGIN_MM / WIDTH, y, "pyarchinit-photogrammetry · " + t("Conservazione", "Conservation"), fontsize=6,
                 color=GREY)
        fig.text(1.0 - MARGIN_MM / WIDTH, y, t(f"pagina {i} di {total}", f"page {i} of {total}"), fontsize=6, ha="right",
                 color=GREY)
    return flow.pages
