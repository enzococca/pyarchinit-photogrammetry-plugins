"""The section *Ricostruzioni* of the pane: the link with Blender, a card for each proposal of the assistant, the environment.

It shows what :class:`.recon_steps.Steps` says and asks it for what is pressed. What waits for Blender or for PyArchInit runs
in the worker of the program, one step at a time, and *Annulla* gives it up; the look at the scene, and what only shows
something in Blender, run in a thread of their own and leave the window free.
Widgets are touched in the thread of the interface only.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout, QLabel, QMenu, QPushButton, QStyledItemDelegate,
                               QToolButton, QVBoxLayout, QWidget)

from pyarchinit_photogrammetry.core.progress import Cancelled
from pyarchinit_photogrammetry.gui.flow_layout import FlowLayout

from . import blender, recon_aspect, recon_back, recon_picture, server
from .checks import Check
from .emjson import stamp
from .recon import Ledger
from .recon_ask import sweep
from .recon_guard import CONTEXT, Refused
from .recon_link import FAILED, READY, STARTING
from .recon_steps import Project, Row, Steps, day, in_database, was_written
from .texts import plural, t

log = logging.getLogger(__name__)

NEEDED = "2.4.0"  # the first program whose assistant takes the tools of a plugin
TICK = 2000  # ms between two looks at the processes and at the files
PICTURES = "recon_pictures"  # setting: the folder of the last picture that was saved
FORMS_EVERY = 30.0  # seconds between two looks at the forms in PyArchInit, while the pane is seen


def _label(text: str = "", name: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)  # names and texts of the model: never read as HTML
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if name:
        label.setObjectName(name)
    return label


def _button(text: str, tip: str = "", name: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setToolTip(tip)
    if name:
        button.setObjectName(name)
    return button


def _bar(*widgets) -> QWidget:
    holder = QWidget()
    bar = FlowLayout(holder)
    for w in widgets:
        bar.addWidget(w)
    return holder


class _Combo(QComboBox):
    """A list of a pane that scrolls: the wheel goes to the pane, not to the choice. With its arrow, which the theme of the
    program does not draw."""

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.4)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Text), 1.6))
        x, y = self.width() - 14.0, self.height() / 2
        painter.drawPolyline(QPolygonF([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)]))

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt
        event.ignore()


class _Entries(QStyledItemDelegate):
    """The entries of a list, those that are off paler: the theme paints them as the others."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)  # the theme says the colour behind the one chosen, not that of its words
        option.palette.setColor(QPalette.ColorRole.HighlightedText, self.parent().palette().color(QPalette.ColorRole.Text))

    def sizeHint(self, option, index) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(size.height(), option.fontMetrics.height() + 8))

    def paint(self, painter, option, index) -> None:
        painter.save()
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            painter.setOpacity(0.5)
        super().paint(painter, option, index)
        painter.restore()


def _choice(grid: QGridLayout, title: QLabel, options: list[tuple], now, picked, off=()) -> _Combo:
    """A row of ``grid``: ``options`` as ``(value, label)``, those ``off`` shown and not to be chosen; ``picked(value)``: by the user."""
    combo = _Combo()
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    values = [v for v, _ in options]
    if now not in values:
        combo.addItem(t("- da scegliere -", "- to choose -"), None)
        values.insert(0, now)
    for value, label in options:
        combo.addItem(label, value)
        if value in off:
            combo.model().item(combo.count() - 1).setEnabled(False)
    if off:
        combo.setItemDelegate(_Entries(combo))
    combo.setCurrentIndex(values.index(now))
    combo.activated.connect(lambda i: picked(values[i]) if values[i] != now else None)
    row = grid.rowCount()
    grid.addWidget(title, row, 0)
    grid.addWidget(combo, row, 1)
    return combo


@dataclass
class _Kind:
    """The objects of the environment of one kind, as they are shown: ``Palma (3)`` and its material."""

    label: QLabel
    combo: _Combo


def _stem(name: str) -> str:
    """What objects of one kind have in common: the name without the number at its end."""
    return re.sub(r"[\s._-]*\d+$", "", name) or name


class Card(QFrame):
    """One proposal. The widgets a state does not have are None."""

    def __init__(self, row: Row, section: ReconSection):
        super().__init__()
        self.setObjectName("card")
        self.row = row
        self.b_accept = self.b_retouch = self.b_discard = self.b_deliver = self.b_withdraw = self.b_site = None
        self.b_choices: dict[str, QPushButton] = {}  # what only the user decides of the solids: "lean", "regular"
        self.c_type = self.c_epoch = self.c_area = self.c_later = None
        self.c_form = self.c_look = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        head = _label(row.title)
        font = head.font()
        font.setBold(True)
        head.setFont(font)
        lay.addWidget(head)
        state = t("Da decidere", "To decide") if not row.accepted else t("Accettata, non ancora completa", "Accepted, not complete yet") if row.due \
            else t("Accettata: è nella matrice e nel chunk «{0}»", "Accepted: it is in the matrix and in the chunk '{0}'").format(row.where)
        lay.addWidget(_label(state, "sectionTitle"))
        for line in row.lines:
            lay.addWidget(_label(line))
        if row.text:
            lay.addWidget(_label(t("Su cosa si basa: {0}", "What it is based on: {0}").format(row.text)))
        warnings = [*([row.refused] if row.refused else []), *row.warnings]
        if warnings:
            lay.addWidget(_label("\n".join(f"⚠ {w}" for w in warnings), "hintBox"))
        (self._accepted if row.accepted else self._pending)(lay, row, section)

    def _pending(self, lay: QVBoxLayout, row: Row, section: ReconSection) -> None:
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)

        pick = lambda **what: section.choose(row.id, **what)  # noqa: E731
        self.c_type = _choice(grid, _label(t("Tipo", "Type")), row.kinds, row.kind, lambda v: pick(node_type=v))
        self.c_epoch = _choice(grid, _label(t("Epoca", "Epoch")), row.epochs, row.epoch, lambda v: pick(epoch=v))
        self.c_area = _choice(grid, _label(t("Area", "Area")), row.areas, row.area, lambda v: pick(area=v[0], graph_id=v[1]))
        self._look(grid, row, section)
        lay.addLayout(grid)
        self.c_later = Check(t("Aggiunta posteriore a quelle unità", "Later addition to those units"))
        self.c_later.setToolTip(t("Non è del tempo delle unità che completa, ma di una fase successiva: cambia il rapporto nella matrice",
                                  "It is not of the time of the units it completes, but of a later phase: the relation in the matrix changes"))
        self.c_later.setChecked(row.later)
        self.c_later.clicked.connect(lambda on: pick(later=bool(on)))
        lay.addWidget(self.c_later)
        self._form(lay, row, section)
        for what, text in row.choices:
            self.b_choices[what] = button = _button(text, row.withheld or t("Rifà in Blender i suoi solidi così: lo decidi tu, non l'assistente, e la scheda dirà che è una tua scelta. "
                                                            "In Blender un solo Ctrl+Z la annulla", "Makes its solids again so in Blender: you decide it, not the assistant, "
                                                            "and the card will say that it is your choice. In Blender one Ctrl+Z undoes it") if row.retouch else
                                                    t("Serve Blender collegato, con i suoi oggetti", "Blender has to be connected, with its objects in it"))
            button.setEnabled(row.retouch and not row.withheld)
            button.clicked.connect(lambda _=False, what=what: section.follow(row.id, what))
        if self.b_choices:
            lay.addWidget(_bar(*self.b_choices.values()))
        if row.missing:
            lay.addWidget(_label(t("Per accettare manca: {0}", "Missing before accepting: {0}").format(", ".join(row.missing))))
        self.b_accept = _button(t("Accetta", "Accept"), t("Diventa un'unità virtuale della matrice, e la sua geometria un proxy del chunk",
                                                         "It becomes a virtual unit of the matrix, and its geometry a proxy of the chunk"),
                                "" if row.missing or row.refused or section.working else "primary")  # the theme paints a primary button as if it could be pressed
        self.b_accept.setEnabled(not row.missing and not row.refused)
        self.b_retouch = self._retouch(row)
        self.b_discard = _button(t("Scarta", "Discard"), t("Toglie anche i suoi oggetti da Blender", "Takes its objects out of Blender too"))
        self.b_accept.clicked.connect(lambda: section.accept(row.id))
        self.b_retouch.clicked.connect(lambda: section.retouch(row.id))
        self.b_discard.clicked.connect(lambda: section.discard(row))
        lay.addWidget(_bar(self.b_accept, self.b_retouch, self.b_discard))

    def _look(self, grid: QGridLayout, row: Row, section: ReconSection) -> None:
        """What it is made of, while *Realistico* is on: the masonry of the units it completes, those without good photographs too, and
        why; then the palette."""
        if not section.steps.realistic:
            return
        title = _label(t("Materiale", "Material"))
        if row.looks is None or row.look is None:
            self.c_look = _choice(grid, title, [("", t("Guardo le fotografie...", "Looking at the photographs..."))], "", lambda v: None)
            self.c_look.setEnabled(False)
            return
        bad = [c for c in row.looks if not c["usable"]]
        options = [(c["key"], c["name"] if c["usable"] else t("{0} (non usabile)", "{0} (not usable)").format(c["name"])) for c in row.looks]
        name, has = row.look
        if has not in [k for k, _ in options]:
            options.insert(0, (has, name))
        self.c_look = _choice(grid, title, options, has, lambda v: section.set_look(row.id, v), {c["key"] for c in bad})
        self.c_look.setEnabled(section.steps.linked)
        if not section.steps.linked:
            self.c_look.setToolTip(t("Per cambiarlo serve Blender collegato", "To change it Blender has to be connected"))
        note = next((c["note"] for c in row.looks if c["key"] == has and c["usable"]), "")
        about = [*([note[0].upper() + note[1:]] if note else []),
                 *(t("{0} non usabile: {1}", "{0} not usable: {1}").format(recon_aspect.short(c["name"]), c["note"]) for c in bad),
                 *([t("Resta un'ipotesi a tinta unita: {0}", "It stays a hypothesis in one colour: {0}").format(row.plain)] if row.plain else [])]
        if about:
            grid.addWidget(_label("\n".join(about)), grid.rowCount(), 0, 1, 2)

    def _accepted(self, lay: QVBoxLayout, row: Row, section: ReconSection) -> None:
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self._look(grid, row, section)
        if self.c_look is not None:
            lay.addLayout(grid)
        if row.due:
            lacking = {"geometry": t("la geometria nel chunk", "the geometry in the chunk"), "form": t("la scheda in PyArchInit", "the form in PyArchInit")}
            lay.addWidget(_label(t("Manca ancora: {0}", "Still missing: {0}").format(", ".join(lacking[k] for k in row.due))))
        self._form(lay, row, section)
        geometry = t("Porta nel chunk la forma che ha ora in Blender", "Brings into the chunk the shape it has in Blender now")
        again = {"geometry": geometry, "form": t("Scrive la scheda US in PyArchInit", "Writes the US form in PyArchInit")}
        self.b_deliver = _button(t("Riprova", "Retry") if row.due else t("Aggiorna da Blender", "Update from Blender"),
                                 "\n".join(again[k] for k in row.due) or geometry, "primary" if row.due and not section.working else "")
        if row.unsure and "form" not in row.due:  # the form does not wait for the geometry
            self.b_deliver.setEnabled(False)
            self.b_deliver.setObjectName("")
            self.b_deliver.setToolTip(t("Prima si deve sapere quale oggetto di Blender è l'originale: lo dice l'avviso qui sopra",
                                        "Which object of Blender is the original has to be known first: the warning above says how"))
        self.b_retouch = self._retouch(row)
        self.b_withdraw = _button(t("Ritira", "Withdraw"), t("Toglie l'unità dalla matrice e il suo proxy dal chunk",
                                                             "Takes the unit out of the matrix and its proxy out of the chunk"))
        self.b_site = self._site(row, section)
        self.b_deliver.clicked.connect(lambda: section.deliver(row))
        self.b_retouch.clicked.connect(lambda: section.retouch(row.id))
        self.b_withdraw.clicked.connect(lambda: section.withdraw(row))
        self.b_site.clicked.connect(lambda: section.bake_looks([row.id]))
        if row.baked:
            lay.addWidget(_label(t("Ha il suo aspetto per il sito web", "It has its look for the web site")))
        lay.addWidget(_bar(self.b_deliver, self.b_retouch, self.b_withdraw, self.b_site))

    @staticmethod
    def _site(row: Row, section: ReconSection) -> QPushButton:
        """*Aspetto per il sito*: with *Realistico* on, its geometry in a chunk and Blender connected; its tooltip says why it is off."""
        why = t("Accendi «Realistico» per prepararlo", "Turn on 'Realistic' to prepare it") if not section.steps.realistic else \
            t("Prima la sua geometria deve essere nel chunk: premi «Riprova»", "Its geometry has to be in the chunk first: press 'Retry'") \
            if "geometry" in row.due else "" if section.steps.linked else t("Serve Blender collegato", "Blender has to be connected")
        button = _button(t("Aspetto per il sito", "Look for the web site"), why or t(
            "Prepara come appare in Blender, per il sito web del rilievo: una texture e una pianta, accanto al suo proxy",
            "Prepares how it looks in Blender for the web site of the survey: a texture and a plan, beside its proxy"))
        button.setEnabled(not why)
        return button

    def _form(self, lay: QVBoxLayout, row: Row, section: ReconSection) -> None:
        """What is known of the form, and whether it is wanted, or wanted again: one that is there is never written over."""
        there, again = section.bridge() is not None, False
        if row.form:
            about = row.form["name"], day(row.form["date"]), in_database(row.form)
            again = row.written in ("", "there")
            lay.addWidget(_label((
                t("Scheda {0} in PyArchInit: era stata scritta il {1}, ma non c'è più", "Form {0} in PyArchInit: it had been written on {1}, but is no longer there")
                if row.written == "gone" else
                t("Scheda {0}: scritta il {1} in un altro database ({2}), non in quello collegato",
                  "Form {0}: written on {1} in another database ({2}), not in the one connected") if row.written == "elsewhere" else
                t("Scheda {0} in PyArchInit: scritta il {1}", "Form {0} in PyArchInit: written on {1}") if row.written == "there" or not row.form.get("database") else
                t("Scheda {0} in PyArchInit: scritta il {1} (database {2})", "Form {0} in PyArchInit: written on {1} (database {2})")).format(*about)))
        self.c_form = Check(t("Scrivi di nuovo la scheda US, se non c'è più", "Write the US form again, if it is no longer there") if again else
                            t("Scrivi anche la scheda US in PyArchInit", "Write the US form in PyArchInit too"))
        self.c_form.setToolTip(t("Una scheda che c'è già resta com'è", "A form that is already there is left as it is"))
        self.c_form.setChecked("form" in row.due if row.accepted else row.id in section.forms)
        self.c_form.setEnabled(there or self.c_form.isChecked())  # one that is due can always be given up
        self.c_form.clicked.connect(lambda on: section.want_form(row, bool(on)))
        lay.addWidget(self.c_form)
        if not there:
            lay.addWidget(_label(t("Nessun database PyArchInit collegato: collegalo nel pannello PyArchInit.",
                                   "No PyArchInit database connected: connect it in the PyArchInit pane.")))

    @staticmethod
    def _retouch(row: Row) -> QPushButton:
        button = _button(t("Ritocca in Blender", "Retouch in Blender"),
                         t("Seleziona e inquadra i suoi oggetti in Blender", "Selects and frames its objects in Blender") if row.retouch else
                         t("Serve Blender collegato, con i suoi oggetti", "Blender has to be connected, with its objects in it"))
        button.setEnabled(row.retouch)
        return button


class ReconSection(QWidget):
    """``plugin`` is the plugin, for its messages, its questions and the chunk; ``hook``: whether the program takes the tools."""

    def __init__(self, plugin, steps: Steps, hook: bool):
        super().__init__()
        self.plugin, self.steps, self.hook = plugin, steps, hook
        self.cards: dict[str, Card] = {}
        self.forms: set[str] = set()  # the pending ones whose form is wanted too
        self.looking = self.working = self.checking = False  # a look at the scene, something to show in Blender, at the forms: each in its thread
        self._checked_in, self._check_at = None, 0.0  # the database whose forms were looked for, and when to look again
        self.dressing = False  # the looks followed, in a thread of their own
        self._looks_of = None  # what they were followed for
        self._again = self._closed = False
        self._swept = None  # the folder where the answers nobody waited for were removed
        self._shown = self._stamp = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(_label(t("Ricostruzioni", "Reconstructions").upper(), "sectionTitle"))
        self.l_state = _label()
        lay.addWidget(self.l_state)
        self.b_install = _button(t("Installa rust-blender-mcp...", "Install rust-blender-mcp..."))
        self.b_restart = _button(t("Riavvia", "Start again"), t("Il collegamento con Blender; se Blender è chiuso, lo apre",
                                                                 "The link with Blender; when Blender is closed, it opens it"), "primary")
        self.b_doctor = _button(t("Controlla l'installazione", "Check the installation"))
        self.b_refresh = _button(t("Rileggi Blender", "Read Blender again"), t("Guarda quali oggetti ci sono ora", "Looks at which objects are there now"))
        lay.addWidget(_bar(self.b_restart, self.b_install, self.b_doctor, self.b_refresh))
        self.l_empty = _label()
        lay.addWidget(self.l_empty)
        self._aspect_box(lay)
        self.b_all = _button("", t("Ognuna diventa un'unità virtuale della matrice e un proxy del chunk; con «Realistico» gli aspetti per il sito si preparano "
                                   "insieme alla fine. Quelle a cui manca una scelta restano da decidere",
                                   "Each becomes a virtual unit of the matrix and a proxy of the chunk; with 'Realistic' the looks for the web site are prepared "
                                   "together at the end. Those that lack a choice stay to be decided"))
        self.b_all.clicked.connect(self.accept_all)
        self.b_all.hide()
        lay.addWidget(self.b_all, 0, Qt.AlignmentFlag.AlignLeft)
        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        lay.addLayout(self._list)
        self.left_box = QFrame()
        self.left_box.setObjectName("card")
        inner = QVBoxLayout(self.left_box)
        inner.setContentsMargins(12, 10, 12, 10)
        self.l_left = _label()
        self.b_remove = _button(t("Togli da Blender", "Take out of Blender"),
                                t("Un solo Ctrl+Z in Blender li rimette", "One Ctrl+Z in Blender brings them back"))
        inner.addWidget(_label(t("Rimasti dalle proposte scartate", "Left by the discarded proposals"), "sectionTitle"))
        inner.addWidget(self.l_left)
        inner.addWidget(_bar(self.b_remove))
        self.left_box.hide()
        lay.addWidget(self.left_box)
        self.context_box = QFrame()
        self.context_box.setObjectName("card")
        inner = QVBoxLayout(self.context_box)
        inner.setContentsMargins(12, 10, 12, 10)
        self.l_context = _label()
        inner.addWidget(_label(t("Ambiente, solo illustrativo", "Environment, illustrative only"), "sectionTitle"))
        inner.addWidget(self.l_context)
        self.context_rows: list[_Kind] = []
        self._kinds, self._kinds_shown = QVBoxLayout(), None
        inner.addLayout(self._kinds)
        self.b_context = _button("")
        self.b_empty = _button(t("Svuota...", "Empty..."))
        inner.addWidget(_bar(self.b_context, self.b_empty))
        self.context_box.hide()
        lay.addWidget(self.context_box)
        self.b_install.clicked.connect(self.install)
        self.b_restart.clicked.connect(self.restart)
        self.b_doctor.clicked.connect(self.doctor)
        self.b_refresh.clicked.connect(self.look)
        self.b_remove.clicked.connect(self.remove_left)
        self.b_context.clicked.connect(self.show_context)
        self.b_empty.clicked.connect(self.empty_context)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

    def _aspect_box(self, lay: QVBoxLayout) -> None:
        """*Aspetto: Ipotesi | Realistico*, for the whole scene, and *Salva immagine...*"""
        self.aspect_box = QWidget()
        inner = QVBoxLayout(self.aspect_box)
        inner.setContentsMargins(0, 0, 0, 0)
        self.b_hypothesis, self.b_realistic = QToolButton(), QToolButton()
        self._aspects = QButtonGroup(self)
        for button, text, tip in (
                (self.b_hypothesis, t("Ipotesi", "Hypothesis"), t("Ogni ricostruzione nel colore della sua epoca", "Each reconstruction in the colour of its epoch")),
                (self.b_realistic, t("Realistico", "Realistic"),
                 t("Le ricostruzioni con la muratura dei resti, presa dalle fotografie, o con un altro materiale. I proxy delle unità che il modello "
                   "fotografico mostra si nascondono, e una scena senza luci ha quella del giorno: con Ipotesi tutto torna come l'avevi. Cambia solo "
                   "come si vede in Blender",
                   "The reconstructions with the masonry of the remains, taken from the photographs, or with another material. The proxies of the units "
                   "that the photographic model shows are hidden, and a scene without lights has that of a day: with Hypothesis all is as you had it. "
                   "Only how Blender shows it changes"))):
            button.setText(text)
            button.setToolTip(tip)
            button.setCheckable(True)
            self._aspects.addButton(button)
        self.b_picture = _button(t("Salva immagine...", "Save a picture..."),
                                 t("La vista di Blender come PNG, con scritto che è una ricostruzione ipotetica",
                                   "The view of Blender as a PNG, on which it is written that it is a hypothetical reconstruction"))
        menu = QMenu(self.b_picture)
        for size in recon_picture.SIZES:
            menu.addAction(t("{0} pixel", "{0} pixels").format(size)).triggered.connect(lambda _=False, size=size: self.save_picture(size))
        self.b_picture.setMenu(menu)
        self.l_aspect = _label(t("Per cambiare aspetto e salvare un'immagine serve Blender collegato.",
                                 "To change the look and to save a picture Blender has to be connected."))
        self.b_looks = _button(t("Aspetti per il sito", "Looks for the web site"), "")
        self.b_looks.clicked.connect(lambda: self.bake_looks(None))
        inner.addWidget(_bar(_label(t("Aspetto:", "Look:")), self.b_hypothesis, self.b_realistic, self.b_picture, self.b_looks))
        inner.addWidget(self.l_aspect)
        self.l_around = _label(t(
            "In Blender i proxy delle unità che il modello fotografico mostra sono nascosti; quelli delle unità scavate, che il modello non ha più, si "
            "vedono. Se la scena non ha luci tue c'è la luce del giorno, e la lampada iniziale di Blender intanto è spenta; quello che cambi in PPG Sole "
            "e in PPG Cielo si perde tornando a Ipotesi.",
            "In Blender the proxies of the units that the photographic model shows are hidden; those of the units dug away, which the model no longer "
            "has, are seen. A scene without lights of yours has daylight, and the lamp Blender starts with is off meanwhile; what you change in PPG "
            "Sole and in PPG Cielo is lost when you go back to Hypothesis."))
        inner.addWidget(self.l_around)
        self.b_hypothesis.clicked.connect(lambda: self.set_aspect(False))
        self.b_realistic.clicked.connect(lambda: self.set_aspect(True))
        self.aspect_box.hide()
        lay.addWidget(self.aspect_box)

    def close_section(self) -> None:
        """Nothing more is shown: the plugin is going."""
        self._closed = True
        self._timer.stop()

    # -- showing --------------------------------------------------------------------------------

    def tick(self) -> None:
        """The two processes, and the files somebody else may have written: the assistant, EMtools, PyArchInit."""
        if self._closed:
            return
        before = self.steps.link.state
        self.steps.link.check()
        if self.steps.link.state != before:
            self._link_changed()
        now = self._files()
        if now != self._stamp:
            matrix_changed = self._stamp is None or now[1:] != self._stamp[1:]
            self._stamp = now
            if matrix_changed:
                self._guarded(self.steps.recompute)
                self._stamp = self._files()
                self.look()  # with the matrix of now: the assistant reads that one
            self.refresh()
        self.follow_looks()
        if self.bridge() is not self._checked_in or (self.isVisible() and time.monotonic() > self._check_at):
            self.check_forms()

    def check_forms(self) -> None:
        """Whether the forms that were written are still in the database, asked in a thread."""
        if self._closed or self.checking:
            return
        self._checked_in, self._check_at = self.bridge(), time.monotonic() + FORMS_EVERY
        if self._checked_in is None:
            self.refresh()
            return
        self.checking = True

        def work():
            try:
                self.steps.check_forms()
            except Exception as exc:  # the cards go on with what they knew
                log.info("the forms were not looked for (%s)", type(exc).__name__)
            self.plugin.context.call_in_gui(checked)

        def checked():
            self.checking = False
            self.refresh()

        threading.Thread(target=work, name="blender-em-forms", daemon=True).start()

    def follow_looks(self) -> None:
        """The materials of the cards, and those Blender shows, when something they come from changed: a hypothesis made, accepted or
        withdrawn, the matrix, the model."""
        now = self.steps.project()
        if self._closed or self.dressing or now is None:
            return
        model = now.chunk.product_path("model_textured") if hasattr(now.chunk, "product_path") else None
        of = (self._files(), id(now.chunk), [(e.get("name"), e.get("sha1")) for e in (now.chunk.meta or {}).get("proxies") or []],
              stamp(model) if model is not None and model.exists() else 0)
        if of == self._looks_of:
            return
        self.dressing, self._looks_of = True, of

        def work():
            try:
                self.steps.follow_looks(now)
            except Refused as exc:
                log.info("looks: %s", exc)
                self.steps.looks_failed(now, str(exc))
            except Exception as exc:  # the cards go on with what they knew, the others with the palette
                log.exception("the looks of the reconstructions")
                self.steps.looks_failed(now, t("le fotografie non si sono potute guardare ({0})", "the photographs could not be looked at ({0})").format(type(exc).__name__))
            self.plugin.context.call_in_gui(followed)

        def followed():
            self.dressing = False
            self.refresh()

        threading.Thread(target=work, name="blender-em-looks", daemon=True).start()

    def _files(self) -> tuple:
        now = self.steps.project()
        if now is None:
            return (None,)
        try:
            ledger = Ledger(now.folders).path.stat().st_mtime_ns
        except OSError:
            ledger = 0
        path = now.matrix.path if now.matrix is not None else None
        return ledger, str(now.folders.base), str(path), stamp(path) if path is not None else 0

    def _guarded(self, step) -> None:
        try:
            step()
        except Refused as exc:  # the rows say it
            log.info("reconstructions: %s", exc)

    def link_changed(self) -> None:
        """The link has another state: from any thread."""
        self.plugin.context.call_in_gui(self._link_changed)

    def _link_changed(self) -> None:
        if self._closed:
            return
        if self.steps.link.state == READY:
            self.look()
        else:
            self.steps.forget()
        self.refresh()

    def refresh(self) -> None:
        if self._closed:
            return
        self._show_state()
        now = self.steps.project()
        if now is not None and now.folders.base != self._swept:
            self._swept = now.folders.base
            sweep(now.folders)
        problem, rows = "", []
        try:
            rows = self.steps.rows()
        except Refused as exc:
            problem = str(exc)
        shown = (rows, self.bridge() is not None, self.working, self.steps.linked, self.steps.realistic)
        if shown != self._shown:  # or a list that is open would close under the mouse
            self._shown = shown
            while (item := self._list.takeAt(0)) is not None:
                item.widget().hide()
                item.widget().deleteLater()
            self.cards = {row.id: Card(row, self) for row in rows}
            for card in self.cards.values():
                self._list.addWidget(card)
        self.l_empty.setText(problem or t("Nessuna ricostruzione. Seleziona un'unità in Blender e chiedi all'assistente, per esempio: «ricostruisci "
                                          "questo muro fino a 3 m, per simmetria con quello a est».",
                                          "No reconstruction yet. Select a unit in Blender and ask the assistant, for example: 'rebuild this "
                                          "wall up to 3 m, by symmetry with the one to the east'."))
        works = self.hook and server.supported() and self.steps.link.binary() is not None  # else the assistant cannot build
        self.l_empty.setVisible(bool(problem) or (not rows and works))
        ready = self._ready()
        self.b_all.setVisible(len(ready) > 1)
        self.b_all.setText(t("Accetta le {0} pronte...", "Accept the {0} that are ready...").format(len(ready)))
        self._show_left(bool(problem))
        self._show_context()
        self._show_aspect(bool(rows))
        for w in (*self.cards.values(), self.left_box, self.context_box, self.b_all, self.b_refresh, self.b_restart, self.b_install, self.b_doctor):
            w.setEnabled(not self.working)

    def open_on(self, project: Project) -> bool:
        """Whether ``project`` is the one open now: of another one nothing is shown."""
        return not self._closed and project.same(self.steps.project())

    def _show_state(self) -> None:
        link, text, shown = self.steps.link, "", set()
        installed = link.binary() is not None
        if not self.hook:
            import pyarchinit_photogrammetry as ppg

            text = t("Per costruire ricostruzioni con l'assistente serve pyarchinit-photogrammetry {0} o successivo: questo è il {1}. Il resto "
                     "del pannello funziona come sempre.", "Building reconstructions with the assistant needs pyarchinit-photogrammetry {0} or "
                     "later: this is {1}. The rest of the pane works as always.").format(NEEDED, ppg.__version__)
        elif not server.supported():
            text = t("rust-blender-mcp, il programma che collega l'assistente a Blender, non c'è per questo computer (Windows ARM64): le "
                     "ricostruzioni si possono fare su un altro computer e rivedere qui.",
                     "rust-blender-mcp, the program that links the assistant to Blender, has no build for this computer (Windows ARM64): the "
                     "reconstructions can be made on another computer and reviewed here.")
        elif not installed:
            text = t("Per far costruire all'assistente in Blender serve rust-blender-mcp, un programma libero che va installato una volta sola.",
                     "To let the assistant build in Blender, rust-blender-mcp is needed: a free program, to be installed once.")
            shown = {self.b_install}
        elif link.state == FAILED:
            text, shown = link.error, {self.b_restart, self.b_doctor} | ({self.b_install} if link.unanswered else set())
        elif link.state == STARTING or self.working:
            text = t("Aspetto Blender...", "Waiting for Blender...")
        elif self.steps.elsewhere() and link.blender_open():
            text = t("Blender è aperto su un altro progetto EM: premi Apri in Blender per questo chunk.",
                     "Blender is open on another EM project: press Open in Blender for this chunk.")
        elif link.state == READY:
            text = t("Blender è collegato: l'assistente può costruire ipotesi, che compaiono qui sotto.",
                     "Blender is connected: the assistant can build hypotheses, which appear below.")
            shown = {self.b_refresh}
        elif link.blender_open():
            text = t("Blender è aperto, ma senza collegamento.", "Blender is open, but not linked.")
            shown = {self.b_restart}
        else:
            text = t("Premi Apri in Blender qui sopra: l'assistente può costruire solo nel Blender aperto da qui. Uno rimasto aperto da una "
                     "sessione precedente del programma non viene riconosciuto: salva e chiudilo prima.",
                     "Press Open in Blender above: the assistant can build only in the Blender opened from here. One left open by an earlier "
                     "session of the program is not recognised: save and close it first.")
        name = "hintBox" if link.state == FAILED or (self.hook and not installed) else ""  # a box for what needs a look
        if self.l_state.objectName() != name:
            self.l_state.setObjectName(name)
            self.l_state.style().unpolish(self.l_state)
            self.l_state.style().polish(self.l_state)
            QApplication.sendEvent(self.l_state, QEvent(QEvent.Type.StyleChange))  # or it keeps the size of the other look
        self.l_state.setText(text)
        for b in (self.b_install, self.b_restart, self.b_doctor, self.b_refresh):
            b.setVisible(b in shown)

    def _show_aspect(self, there: bool) -> None:
        on, linked = self.steps.realistic, self.steps.linked
        self.aspect_box.setVisible(there or on or not self.context_box.isHidden())
        (self.b_realistic if on else self.b_hypothesis).setChecked(True)
        for b in (self.b_hypothesis, self.b_realistic, self.b_picture):
            b.setEnabled(linked and not self.working)
        self.b_looks.setEnabled(on and linked and not self.working)
        self.b_looks.setToolTip(t("Prepara l'aspetto per il sito web di ogni ipotesi accettata che è nel chunk: una texture e una pianta, accanto al suo proxy",
                                  "Prepares the look for the web site of each accepted hypothesis that is in the chunk: a texture and a plan, beside its proxy")
                                if on else t("Accendi «Realistico» per prepararli", "Turn on 'Realistic' to prepare them"))
        self.l_aspect.setVisible(not linked)
        self.l_around.setVisible(on and linked)

    def _show_kinds(self, names: list[str]) -> None:
        """The materials of the environment: one for each kind of object, in both looks."""
        looks = self.steps.context_looks()
        kinds: dict[tuple, list[str]] = {}
        for n in sorted(names):
            kinds.setdefault((_stem(n), looks.get(n)), []).append(n)
        shown = (kinds, self.steps.linked, self.working)
        if shown == self._kinds_shown:  # or a list that is open would close under the mouse
            return
        self._kinds_shown, self.context_rows = shown, []
        while (item := self._kinds.takeAt(0)) is not None:
            item.widget().hide()
            item.widget().deleteLater()
        if not kinds:
            return
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        options = [(None, t("Nessuno", "None")), *((k, t(*names)) for k, names in recon_aspect.PALETTE.items())]
        for (stem, has), mine in kinds.items():
            label = _label(f"{stem} ({len(mine)})" if len(mine) > 1 else mine[0])
            combo = _choice(grid, label, options, has, lambda v, mine=mine: self.set_context(mine, v))
            combo.setToolTip(t("Il materiale, in tutti e due gli aspetti", "The material, in both looks"))
            combo.setEnabled(self.steps.linked and not self.working)
            self.context_rows.append(_Kind(label, combo))
        self._kinds.addWidget(holder)

    def _show_context(self) -> None:
        seen = self.steps.seen
        names = seen["context"] if seen is not None else []
        self.context_box.setVisible(bool(names))
        self._show_kinds(names)
        if names:
            self.l_context.setText(t("In «{0}»: {1} {2}. Piante, terreno, acqua che aiutano a leggere la scena: sono illustrative, non ipotesi né unità, e "
                                     "non entrano nel chunk né nella matrice.",
                                     "In '{0}': {1} {2}. Plants, ground, water that help to read the scene: they are illustrative, neither hypotheses "
                                     "nor units, and go neither into the chunk nor into the matrix.").format(
                CONTEXT, len(names), plural(len(names), t("oggetto", "object"), t("oggetti", "objects"))))
            self.b_context.setText(t("Mostra", "Show") if seen["hidden"] else t("Nascondi", "Hide"))

    def bridge(self):
        """The PyArchInit database the program is connected to, or None."""
        return self.steps.bridge()

    # -- looking at Blender ---------------------------------------------------------------------

    def look(self) -> None:
        """What is in Blender now, read in a thread; asked twice, it is read once more at the end."""
        if self._closed or self.steps.link.state != READY:
            return
        if self.looking:
            self._again = True
            return
        self.looking = True

        def work():
            try:
                self.steps.look()
            except Exception:  # the section goes on with what it knew
                log.exception("the scene of Blender was not read")
            self.plugin.context.call_in_gui(self._looked)

        threading.Thread(target=work, name="blender-em-look", daemon=True).start()

    def _looked(self) -> None:
        self.looking = False
        self.refresh()
        if self._again:
            self._again = False
            self.look()

    def proposed(self) -> None:
        """The assistant proposed something, or gave the environment a material: from its thread."""
        self.plugin.context.call_in_gui(lambda: (self.refresh(), self.look(), self.follow_looks()))

    # -- doing ----------------------------------------------------------------------------------

    def _run(self, title: str, step, done=None, now: Project | None = None) -> None:
        """``step(progress)`` in the worker, then ``done(result)`` here and everything shown again. What goes wrong is said -
        unless the project ``now``, the one it was pressed on, is no longer the one open."""
        def work(progress):
            try:
                return step(progress)
            except Cancelled:  # what was done before is shown
                self.plugin.context.call_in_gui(self._settled)
                raise
            except (Refused, RuntimeError) as exc:
                return exc
            except Exception as exc:  # said in plain words; the rest is in the log
                log.exception("%s", title)
                return RuntimeError(t("Errore imprevisto ({0}): i particolari sono nel registro", "Unexpected error ({0}): the details are in the log")
                                    .format(type(exc).__name__))

        if self.plugin.context.run(title, work, lambda result: self._after(result, done, now)) is False:
            self.plugin._message("info", t("Il programma sta lavorando: riprova quando ha finito.", "The program is working: try again when it is done."))

    def _say(self, kind: str, text: str, now: Project | None = None) -> None:
        """A message, when the project it is about is the one open: elsewhere the card says what is missing, at the return."""
        if now is None or self.open_on(now):
            self.plugin._message(kind, text)
        else:
            log.info("not shown, another project is open: %s", text)

    def _after(self, result, done=None, now: Project | None = None) -> None:
        if self._closed:
            return
        if isinstance(result, Exception):
            self._say("warning", str(result), now)
        elif done is not None:
            done(result)
        self._settled()

    def _light(self, step) -> None:
        """``step(now)`` that only shows something in Blender, in a thread of its own: no window to wait in front of, and the
        buttons off until it has answered. ``now``: the project open when it was pressed."""
        now = self.steps.project()
        if self.working or now is None:
            return
        self.working = True
        self.refresh()

        def work():
            try:
                step(now)
                result = None
            except (Refused, RuntimeError) as exc:
                result = exc
            except Exception as exc:  # said in plain words; the rest is in the log
                log.exception("blender-em")
                result = RuntimeError(t("Errore imprevisto ({0}): i particolari sono nel registro",
                                        "Unexpected error ({0}): the details are in the log").format(type(exc).__name__))
            self.plugin.context.call_in_gui(shown, result)

        def shown(result):
            self.working = False
            self._after(result, now=now)

        threading.Thread(target=work, name="blender-em-show", daemon=True).start()

    def _settled(self) -> None:
        if self._closed:
            return
        self._stamp = self._files()
        self.plugin.refresh_pane()
        self.look()

    def _dress(self, title: str, step) -> None:
        """``step(progress, now)``, which says what Blender does not show yet. The photographs may have to be looked at: it can be cancelled."""
        now = self.steps.project()
        self._run(title, lambda p: step(p, now), lambda said: said and self._say("warning", said, now), now)
        self._shown = self._kinds_shown = None  # until it is done, and if it is given up, what is so and not what was picked
        self.refresh()

    def set_aspect(self, realistic: bool) -> None:
        if realistic != self.steps.realistic:
            self._dress(t("Aspetto delle ricostruzioni", "Look of the reconstructions"), lambda p, now: self.steps.set_aspect(realistic, p, now))

    def set_look(self, key: str, look: str) -> None:
        self._dress(t("Materiale della ricostruzione", "Material of the reconstruction"), lambda p, now: self.steps.set_look(key, look, p, now))

    def set_context(self, names: list[str], look: str | None) -> None:
        self._dress(t("Materiale dell'ambiente", "Material of the environment"), lambda p, now: self.steps.set_context(names, look, p, now))

    def save_picture(self, size: int) -> None:
        """The view of Blender into a file the user names. The dialog asks before another is written over; for a name completed here it
        is asked here."""
        now, settings = self.steps.project(), self.plugin.context.settings
        folder = Path(settings.get(PICTURES) or Path.home())
        name = t("ricostruzione", "reconstruction") + f"-{date.today().isoformat()}"
        start = next(p for k in range(1, 1000) if not (p := (folder if folder.is_dir() else Path.home()) / f"{name}{f'-{k}' if k > 1 else ''}.png").exists())
        picked, _ = QFileDialog.getSaveFileName(self.plugin.context.window, t("Salva immagine", "Save a picture"), str(start), "PNG (*.png)")
        if not picked or now is None:
            return
        path = Path(picked)
        if path.suffix.lower() != ".png":
            path = path.with_name(path.name + ".png")
            if path.exists() and not self.plugin._confirm(t("{0} c'è già. Sostituirlo?", "{0} is already there. Replace it?").format(path.name),
                                                          t("Sostituisci", "Replace")):
                return
        settings[PICTURES] = str(path.parent)
        self.plugin.context.save_settings()
        over = path.exists()
        self._run(t("Immagine della ricostruzione", "Picture of the reconstruction"), lambda p: self.steps.picture(size, path, over, p, now),
                  lambda _: self._say("info", t("Immagine salvata: {0}", "Picture saved: {0}").format(path), now), now)

    def choose(self, key: str, **what) -> None:
        try:
            self.steps.choose(key, **what)
        except Refused as exc:
            self.plugin._message("warning", str(exc))
            self._shown = None  # the widget says what was picked: back to what is so
        self._settled()

    def accept(self, key: str) -> None:
        form, now = key in self.forms, self.steps.project()
        self._run(t("Ricostruzione accettata", "Reconstruction accepted"), lambda p: self.steps.accept(key, form, p.check, now),
                  lambda why: self._delivered(key, why, now), now)

    def _ready(self) -> list[Row]:
        """The pending ones that can be accepted as they are, nothing left for the user to choose."""
        return [c.row for c in self.cards.values() if not (c.row.accepted or c.row.missing or c.row.refused or c.row.choices)]

    def accept_all(self) -> None:
        """Every one that is ready, then their looks together. What went wrong with one is said at the end."""
        rows, now = self._ready(), self.steps.project()
        names = [r.title for r in rows[:12]] + ([t("e altre {0}", "and {0} more").format(len(rows) - 12)] if len(rows) > 12 else [])
        if not rows or now is None or not self.plugin._confirm(
                t("Accetto queste {0} ipotesi?", "Accept these {0} hypotheses?").format(len(rows)) + "\n" + "\n".join(f"- {n}" for n in names), t("Accetta", "Accept")):
            return
        keys, forms = [r.id for r in rows], {*self.forms}

        def done(result: dict) -> None:
            accepted, why = result["accepted"], result["why"]
            self.forms.difference_update(accepted)  # each is due on its card
            self.plugin.take_from_blender(quiet=True, project=now)
            if result["stopped"]:
                self._say("warning" if why else "info", t("Interrotto: accettate {0} di {1}. Gli aspetti per il sito non sono stati preparati",
                                                          "Stopped: {0} of {1} accepted. The looks for the web site were not prepared").format(len(accepted), len(keys))
                          + "".join(f"\n- {n}: {w}" for n, w in why.items()), now)
            elif why:
                self._say("warning", t("Non tutto è andato:", "Not everything went:") + "\n" + "\n".join(f"- {n}: {w}" for n, w in why.items()), now)
            if accepted and self.steps.realistic and not result["stopped"]:  # the step before is still ending: one at a time
                QTimer.singleShot(0, self.plugin.context.window, lambda: self.bake_looks(accepted) if self.open_on(now) else None)

        self._run(t("Ricostruzioni accettate", "Reconstructions accepted"), lambda p: self.steps.accept_all(keys, forms, p.check, now), done, now)

    def want_form(self, row: Row, on: bool) -> None:
        """The check of a card: of a pending one it waits for *Accetta*, of an accepted one it is something still to do."""
        if row.accepted:
            (self.steps.ask_form if on else self.steps.give_up_form)(row.id)
            self.refresh()
        else:
            (self.forms.add if on else self.forms.discard)(row.id)

    def _delivered(self, key: str, why: str, now: Project) -> None:
        """The objects are in the inbox: into the chunk; then the form, when it was asked for, whether or not they came. A look for the
        web site that was not baked with them is said."""
        self.forms.discard(key)
        if why:
            self._say("warning", why, now)
        else:
            self.plugin.take_from_blender(quiet=True, project=now)
            if failed := recon_back.LOOK_FAILED.get(key):
                self._say("warning", t("La geometria è nel chunk, ma l'aspetto per il sito non è stato preparato: {0}",
                                       "The geometry is in the chunk, but the look for the web site was not prepared: {0}").format(failed), now)
        self._form(key, now)

    def bake_looks(self, keys: list[str] | None) -> None:
        """*Aspetto per il sito* of a card, or *Aspetti per il sito* for all (``keys`` None): Blender bakes them into the inbox, then they
        are taken beside their proxies; why one was not is said."""
        now = self.steps.project()
        if now is None:
            return

        def done(result: dict) -> None:
            self.plugin.take_from_blender(quiet=True, project=now)
            if result["refused"]:
                self._say("warning", t("Aspetto per il sito non preparato:", "Look for the web site not prepared:") + "\n" +
                          "\n".join(f"- {unit}: {why}" for unit, why in result["refused"].items()), now)
            elif not result["baked"]:
                self._say("info", t("Nessuna ipotesi accettata da preparare.", "No accepted hypothesis to prepare."), now)

        self._run(t("Aspetto per il sito", "Look for the web site"), lambda p: self.steps.bake_looks(keys, p.check, now), done, now)

    def _form(self, key: str, now: Project) -> None:
        if key not in self.steps._due() or not self.open_on(now):  # it stays due, on its card
            return
        bridge, window = self.bridge(), self.plugin.context.window
        if bridge is None:
            self.plugin._message("warning", t("La scheda non è stata scritta: nessun database PyArchInit è collegato.",
                                              "The form was not written: no PyArchInit database is connected."))
            return
        try:
            site = self.steps.site(key, now) or self.plugin._site_to_build(now.chunk, bridge)
        except Refused as exc:
            self.plugin._message("warning", str(exc))
            return
        step = lambda p: self.steps.form(key, bridge, site, now)  # noqa: E731
        # the step before is still ending: one at a time
        QTimer.singleShot(0, window, lambda: self._run(t("Scheda US in PyArchInit", "US form in PyArchInit"), step,
                                                       lambda text: self._say("info", text, now), now))

    def deliver(self, row: Row) -> None:
        """What an accepted one lacks, or its shape again. What waits in the inbox is taken before Blender is asked."""
        now = self.steps.project()
        if now is None:
            return
        self.plugin.take_from_blender(quiet=True, project=now)
        try:
            fresh = next((r for r in self.steps.rows() if r.id == row.id), None)
        except Refused as exc:
            self.plugin._message("warning", str(exc))
            return
        if fresh is not None and row.due and "geometry" not in fresh.due:  # it is in the chunk, or has just come
            self._form(row.id, now)
            self._settled()
            return
        self._run(t("Geometria da Blender", "Geometry from Blender"), lambda p: self.steps.renew(row.id, p.check, now),
                  lambda why: self._delivered(row.id, why, now), now)

    def retouch(self, key: str) -> None:
        self._light(lambda now: self.steps.retouch(key, now))

    def follow(self, key: str, what: str) -> None:
        """A button of a card: its solids made again as the user chose."""
        now = self.steps.project()
        self._run(t("Ricostruzione rifatta come hai scelto", "Reconstruction made again as you chose"), lambda p: self.steps.follow(key, what, p.check, now), now=now)

    def discard(self, row: Row) -> None:
        now = self.steps.project()
        here = self.steps.link.state == READY and not self.steps.elsewhere()
        text = t("Scarto «{0}»? I suoi oggetti vengono tolti da Blender, anche se li hai ritoccati a mano. In Blender un solo Ctrl+Z li rimette.",
                 "Discard '{0}'? Its objects are taken out of Blender, also when you retouched them by hand. In Blender one Ctrl+Z brings them back.") \
            if here else t("Scarto «{0}»? Blender non è collegato: i suoi oggetti restano in «PPG Ricostruzioni», e potrai toglierli da qui quando lo sarà.",
                           "Discard '{0}'? Blender is not connected: its objects stay in 'PPG Ricostruzioni', and can be taken out from here when it is.")
        if not self.plugin._confirm(text.format(row.title), t("Scarta", "Discard")):
            return

        def step(progress):
            objects = self.steps.discard(row.id, now)
            if not here or not objects:
                return ""
            try:
                return self.steps.remove([row.id], progress.check, now)
            except Refused as exc:
                return t("«{0}» è scartata, ma i suoi oggetti sono rimasti in Blender ({1}): {2}",
                         "'{0}' is discarded, but its objects stayed in Blender ({1}): {2}").format(row.title, ", ".join(objects), exc) + \
                    "\n" + t("Puoi toglierli più tardi da questo pannello.", "You can take them out later from this pane.")

        self._run(t("Proposta scartata", "Proposal discarded"), step, lambda said: said and self._say("info", said, now), now)

    def _show_left(self, problem: bool) -> None:
        left = {} if problem else self.steps.left()
        self.left_box.setVisible(bool(left))
        self.l_left.setText(t("Ancora in Blender: {0}", "Still in Blender: {0}").format(", ".join(n for names in left.values() for n in names)))

    def remove_left(self) -> None:
        keys, now = [*self.steps.left()], self.steps.project()
        self._run(t("Proposta scartata", "Proposal discarded"), lambda p: self.steps.remove(keys, p.check, now),
                  lambda said: said and self._say("info", said, now), now)

    def withdraw(self, row: Row) -> None:
        now = self.steps.project()
        stays = "" if not row.form or row.written == "gone" else \
            t(" La sua scheda {0} resta in PyArchInit.", " Its form {0} stays in PyArchInit.").format(row.form["name"]) if row.written == "there" else \
            " " + was_written(row.form) + t(": se c'è ancora, resta lì.", ": if it is still there, it stays.")
        if not self.plugin._confirm(t("Ritiro «{0}»? L'unità esce dalla matrice e il suo proxy dal chunk. Gli oggetti restano in Blender, in «PPG "
                                      "Ricostruzioni».", "Withdraw '{0}'? The unit goes out of the matrix and its proxy out of the chunk. The objects "
                                      "stay in Blender, in 'PPG Ricostruzioni'.").format(row.title) + stays, t("Ritira", "Withdraw")):
            return
        try:
            said = self.steps.withdraw(row.id, now)  # files only; the list of the proxies belongs to this thread
        except Refused as exc:
            self.plugin._message("warning", str(exc))
        else:
            self.plugin._proxies_changed(now.chunk)
            if said:
                self.plugin._message("info", said)
        self._settled()

    def show_context(self) -> None:
        shown = bool(self.steps.seen and self.steps.seen["hidden"])
        self._light(lambda now: self.steps.session(now).show_context(shown))

    def empty_context(self) -> None:
        now = self.steps.project()
        count = len(self.steps.seen["context"]) if self.steps.seen else 0
        if not self.plugin._confirm(t("Tolgo da Blender tutti gli oggetti di «{0}» ({1})? In Blender un solo Ctrl+Z li rimette.",
                                      "Take all the objects of '{0}' ({1}) out of Blender? In Blender one Ctrl+Z brings them back.").format(CONTEXT, count),
                                    t("Svuota", "Empty")):
            return

        def done(result):
            if result[1]:
                self._say("info", t("{0} oggetti restano: sono anche in altre collezioni.", "{0} objects stay: they are in other collections too.")
                          .format(result[1]), now)

        self._run(t("Ambiente", "Environment"), lambda p: self.steps.session(now).empty_context(p.check), done, now)

    # -- the server -----------------------------------------------------------------------------

    def restart(self) -> None:
        if self.steps.link.blender_open() and not self.steps.elsewhere():
            self.steps.link.start()
        else:
            self.plugin.open_blender()

    def _blender(self) -> str | None:
        exe = blender.find_blender(self.plugin.context.settings.get("blender"))
        if exe is None:
            self.plugin._message("warning", t("Blender non trovato: installalo (blender.org) o indicalo con Scegli il programma Blender...",
                                              "Blender not found: install it (blender.org) or point to it with Choose the Blender program..."))
        return exe

    def install(self) -> None:
        """The server and its extension, after a question that says what comes from where and what changes in Blender."""
        close = t("Chiudi Blender, poi riprova: l'estensione non si può installare mentre è aperto.",
                  "Close Blender, then try again: the extension cannot be installed while it is open.")
        if self.steps.link.blender_open():
            self.plugin._message("warning", close)
            return
        exe = self._blender()
        if exe is None:
            return
        comes = t("Scarico rust-blender-mcp {0} da {1} ({2} MB, programma libero, licenza Apache-2.0) e ne controllo l'impronta.",
                  "rust-blender-mcp {0} is downloaded from {1} ({2} MB, free software, Apache-2.0 licence) and its checksum is verified.").format(
            server.VERSION, server.HOME, t(f"{server.megabytes():.1f}".replace(".", ","), f"{server.megabytes():.1f}"))
        changes = t("Nel tuo Blender ({0}) viene installata e attivata l'estensione «Blender MCP (Rust)», che da allora parte con Blender. La puoi "
                    "togliere da Modifica > Preferenze > Estensioni.\n\nSe Blender è aperto, chiudilo prima. Procedo?",
                    "In your Blender ({0}) the extension 'Blender MCP (Rust)' is installed and enabled, and from then on starts with Blender. You can "
                    "remove it in Edit > Preferences > Extensions.\n\nIf Blender is open, close it first. Go on?").format(exe)
        have = self.steps.link.binary() is not None
        if not self.plugin._confirm(changes if have else f"{comes}\n\n{changes}", t("Installa", "Install")):
            return
        folder = self.plugin.context.data_dir

        def step(progress):
            try:
                server.install(folder, exe, progress)
            except RuntimeError as exc:
                raise RuntimeError(f"{close}\n\n{exc}" if "Close it first" in str(exc) else str(exc)) from exc

        self._run(t("Installazione di rust-blender-mcp", "Installing rust-blender-mcp"), step, lambda _: self.steps.link.reset())

    def doctor(self) -> None:
        exe, binary = self._blender(), self.steps.link.binary()
        if exe is not None and binary is not None:
            self._run(t("Controllo di rust-blender-mcp", "Check of rust-blender-mcp"), lambda p: server.doctor(binary, exe),
                      lambda text: self.plugin._message("info", t("Esito del controllo:", "Result of the check:") + "\n\n" + text))


__all__ = ["ReconSection", "Card", "NEEDED"]
