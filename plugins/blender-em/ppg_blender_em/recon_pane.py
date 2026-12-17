"""The section *Ricostruzioni* of the pane: the link with Blender, a card for each proposal of the assistant, the environment.

It shows what :class:`.recon_steps.Steps` says and asks it for what is pressed. What waits for Blender or for PyArchInit runs
in the worker of the program, one step at a time; the look at the scene runs in a thread of its own, as nothing depends on it.
Widgets are touched in the thread of the interface only.
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from pyarchinit_photogrammetry.core.progress import Cancelled
from pyarchinit_photogrammetry.gui.flow_layout import FlowLayout

from . import blender, server
from .emjson import stamp
from .recon import Ledger
from .recon_guard import CONTEXT, Refused
from .recon_link import FAILED, READY, STARTING
from .recon_steps import Row, Steps
from .texts import plural, t

log = logging.getLogger(__name__)

NEEDED = "2.4.0"  # the first program whose assistant takes the tools of a plugin
TICK = 2000  # ms between two looks at the processes and at the files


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
    """A list of a pane that scrolls: the wheel goes to the pane, not to the choice."""

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt
        event.ignore()


class Card(QFrame):
    """One proposal. The widgets a state does not have are None."""

    def __init__(self, row: Row, section: ReconSection):
        super().__init__()
        self.setObjectName("card")
        self.row = row
        self.b_accept = self.b_retouch = self.b_discard = self.b_deliver = self.b_withdraw = None
        self.c_type = self.c_epoch = self.c_area = self.c_later = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        head = _label(row.title)
        font = head.font()
        font.setBold(True)
        head.setFont(font)
        lay.addWidget(head)
        state = t("Da decidere", "To decide") if not row.accepted else t("Accettata, non ancora completa", "Accepted, not complete yet") if row.due \
            else t("Accettata: è nella matrice e nel chunk", "Accepted: it is in the matrix and in the chunk")
        lay.addWidget(_label(state, "sectionTitle"))
        for line in row.lines:
            lay.addWidget(_label(line))
        if row.text:
            lay.addWidget(_label(t("Su cosa si basa: {0}", "What it is based on: {0}").format(row.text)))
        if row.warnings:
            lay.addWidget(_label("\n".join(f"⚠ {w}" for w in row.warnings), "hintBox"))
        (self._accepted if row.accepted else self._pending)(lay, row, section)

    def _pending(self, lay: QVBoxLayout, row: Row, section: ReconSection) -> None:
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)

        def choice(title: str, options: list[tuple], now, picked) -> QComboBox:
            combo = _Combo()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)
            if now is None or now not in [v for v, _ in options]:
                combo.addItem(t("- da scegliere -", "- to choose -"), None)
            for value, label in options:
                combo.addItem(label, value)
                if value == now:
                    combo.setCurrentIndex(combo.count() - 1)
            combo.activated.connect(lambda i: picked(options[i - (combo.count() - len(options))][0])
                                    if i >= combo.count() - len(options) else None)
            grid.addWidget(_label(title), grid.rowCount(), 0)
            grid.addWidget(combo, grid.rowCount() - 1, 1)
            return combo

        pick = lambda **what: section.choose(row.id, **what)  # noqa: E731
        self.c_type = choice(t("Tipo", "Type"), row.kinds, row.kind, lambda v: pick(node_type=v))
        self.c_epoch = choice(t("Epoca", "Epoch"), row.epochs, row.epoch, lambda v: pick(epoch=v))
        self.c_area = choice(t("Area", "Area"), row.areas, row.area, lambda v: pick(area=v[0], graph_id=v[1]))
        lay.addLayout(grid)
        self.c_later = QCheckBox(t("Aggiunta posteriore a quelle unità", "Later addition to those units"))
        self.c_later.setToolTip(t("Non è del tempo delle unità che completa, ma di una fase successiva: cambia il rapporto nella matrice",
                                  "It is not of the time of the units it completes, but of a later phase: the relation in the matrix changes"))
        self.c_later.setChecked(row.later)
        self.c_later.clicked.connect(lambda on: pick(later=bool(on)))
        lay.addWidget(self.c_later)
        if row.missing:
            lay.addWidget(_label(t("Per accettare manca: {0}", "Missing before accepting: {0}").format(", ".join(row.missing))))
        self.b_accept = _button(t("Accetta", "Accept"), t("Diventa un'unità virtuale della matrice, e la sua geometria un proxy del chunk",
                                                         "It becomes a virtual unit of the matrix, and its geometry a proxy of the chunk"),
                                "" if row.missing else "primary")  # the theme paints a primary button as if it could be pressed
        self.b_accept.setEnabled(not row.missing)
        self.b_retouch = self._retouch()
        self.b_discard = _button(t("Scarta", "Discard"), t("Toglie anche i suoi oggetti da Blender", "Takes its objects out of Blender too"))
        self.b_accept.clicked.connect(lambda: section.accept(row.id))
        self.b_retouch.clicked.connect(lambda: section.retouch(row.id))
        self.b_discard.clicked.connect(lambda: section.discard(row))
        lay.addWidget(_bar(self.b_accept, self.b_retouch, self.b_discard))

    def _accepted(self, lay: QVBoxLayout, row: Row, section: ReconSection) -> None:
        if row.due:
            lacking = {"geometry": t("la geometria nel chunk", "the geometry in the chunk"), "form": t("la scheda in PyArchInit", "the form in PyArchInit")}
            lay.addWidget(_label(t("Manca ancora: {0}", "Still missing: {0}").format(", ".join(lacking[k] for k in row.due))))
        self.b_deliver = _button(t("Riprova", "Retry") if row.due else t("Aggiorna da Blender", "Update from Blender"),
                                 t("Porta nel chunk la forma che ha ora in Blender", "Brings into the chunk the shape it has in Blender now"),
                                 "primary" if row.due else "")
        self.b_retouch = self._retouch()
        self.b_withdraw = _button(t("Ritira", "Withdraw"), t("Toglie l'unità dalla matrice e il suo proxy dal chunk",
                                                             "Takes the unit out of the matrix and its proxy out of the chunk"))
        self.b_deliver.clicked.connect(lambda: section.deliver(row))
        self.b_retouch.clicked.connect(lambda: section.retouch(row.id))
        self.b_withdraw.clicked.connect(lambda: section.withdraw(row))
        lay.addWidget(_bar(self.b_deliver, self.b_retouch, self.b_withdraw))

    @staticmethod
    def _retouch() -> QPushButton:
        return _button(t("Ritocca in Blender", "Retouch in Blender"), t("Seleziona e inquadra i suoi oggetti in Blender",
                                                                       "Selects and frames its objects in Blender"))


class ReconSection(QWidget):
    """``plugin`` is the plugin, for its messages, its questions and the chunk; ``hook``: whether the program takes the tools."""

    def __init__(self, plugin, steps: Steps, hook: bool):
        super().__init__()
        self.plugin, self.steps, self.hook = plugin, steps, hook
        self.cards: dict[str, Card] = {}
        self.looking = False
        self._again = self._closed = False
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
        self.c_form = QCheckBox(t("Scrivi anche la scheda US in PyArchInit", "Write the US form in PyArchInit too"))
        self.l_form = _label()
        lay.addWidget(self.c_form)
        lay.addWidget(self.l_form)
        self.l_empty = _label()
        lay.addWidget(self.l_empty)
        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        lay.addLayout(self._list)
        self.context_box = QFrame()
        self.context_box.setObjectName("card")
        inner = QVBoxLayout(self.context_box)
        inner.setContentsMargins(12, 10, 12, 10)
        self.l_context = _label()
        inner.addWidget(_label(t("Ambiente, solo illustrativo", "Environment, illustrative only"), "sectionTitle"))
        inner.addWidget(self.l_context)
        self.b_context = _button("")
        self.b_empty = _button(t("Svuota...", "Empty..."))
        inner.addWidget(_bar(self.b_context, self.b_empty))
        self.context_box.hide()
        lay.addWidget(self.context_box)
        self.b_install.clicked.connect(self.install)
        self.b_restart.clicked.connect(self.restart)
        self.b_doctor.clicked.connect(self.doctor)
        self.b_refresh.clicked.connect(self.look)
        self.b_context.clicked.connect(self.show_context)
        self.b_empty.clicked.connect(self.empty_context)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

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
            self.steps.seen = None
        self.refresh()

    def refresh(self) -> None:
        if self._closed:
            return
        self._show_state()
        problem, rows = "", []
        try:
            rows = self.steps.rows()
        except Refused as exc:
            problem = str(exc)
        if rows != self._shown:  # or a list that is open would close under the mouse
            self._shown = rows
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
        self.l_empty.setVisible(bool(problem) or (not rows and self.hook))
        self._show_form()
        self._show_context()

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
        elif link.state == STARTING:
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
            text = t("Premi Apri in Blender qui sopra: l'assistente può costruire solo nel Blender aperto da qui.",
                     "Press Open in Blender above: the assistant can build only in the Blender opened from here.")
        self.l_state.setText(text)
        name = "hintBox" if link.state == FAILED or (self.hook and not installed) else ""  # a box for what needs a look
        if self.l_state.objectName() != name:
            self.l_state.setObjectName(name)
            self.l_state.style().unpolish(self.l_state)
            self.l_state.style().polish(self.l_state)
        for b in (self.b_install, self.b_restart, self.b_doctor, self.b_refresh):
            b.setVisible(b in shown)

    def _show_form(self) -> None:
        there = self._bridge() is not None
        self.c_form.setEnabled(there)
        if not there:
            self.c_form.setChecked(False)
        self.l_form.setText(t("Nessun database PyArchInit collegato: collegalo nel pannello PyArchInit.",
                              "No PyArchInit database connected: connect it in the PyArchInit pane."))
        useful = self.hook or bool(self.cards)
        self.c_form.setVisible(useful)
        self.l_form.setVisible(useful and not there)

    def _show_context(self) -> None:
        seen = self.steps.seen
        names = seen["context"] if seen is not None else []
        self.context_box.setVisible(bool(names))
        if names:
            self.l_context.setText(t("In «{0}»: {1} {2}. Piante, terreno, acqua che aiutano a leggere la scena: sono illustrative, non ipotesi né unità, e "
                                     "non entrano nel chunk né nella matrice.",
                                     "In '{0}': {1} {2}. Plants, ground, water that help to read the scene: they are illustrative, neither hypotheses "
                                     "nor units, and go neither into the chunk nor into the matrix.").format(
                CONTEXT, len(names), plural(len(names), t("oggetto", "object"), t("oggetti", "objects"))))
            self.b_context.setText(t("Mostra", "Show") if seen["hidden"] else t("Nascondi", "Hide"))

    def _bridge(self):
        return getattr(self.plugin.context.window, "pa", None)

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
        """The assistant proposed something: from its thread."""
        self.plugin.context.call_in_gui(lambda: (self.refresh(), self.look()))

    # -- doing ----------------------------------------------------------------------------------

    def _run(self, title: str, step, done=None) -> None:
        """``step(progress)`` in the worker, then ``done(result)`` here and everything shown again. What goes wrong is said."""
        def work(progress):
            try:
                return step(progress)
            except Cancelled:
                raise
            except (Refused, RuntimeError) as exc:
                return exc
            except Exception as exc:  # said in plain words; the rest is in the log
                log.exception("%s", title)
                return RuntimeError(t("Errore imprevisto ({0}): i particolari sono nel registro", "Unexpected error ({0}): the details are in the log")
                                    .format(type(exc).__name__))

        def after(result):
            if self._closed:
                return
            if isinstance(result, Exception):
                self.plugin._message("warning", str(result))
            elif done is not None:
                done(result)
            self._settled()

        if self.plugin.context.run(title, work, after) is False:
            self.plugin._message("info", t("Il programma sta lavorando: riprova quando ha finito.", "The program is working: try again when it is done."))

    def _settled(self) -> None:
        self._stamp = self._files()
        self.plugin.refresh_pane()
        self.look()

    def choose(self, key: str, **what) -> None:
        try:
            self.steps.choose(key, **what)
        except Refused as exc:
            self.plugin._message("warning", str(exc))
            self._shown = None  # the widget says what was picked: back to what is so
        self._settled()

    def accept(self, key: str) -> None:
        form = self.c_form.isChecked()

        def done(why: str) -> None:
            if form:  # only now: one that was refused has no form to write
                self.steps.ask_form(key)
            self._delivered(key, why)

        self._run(t("Ricostruzione accettata", "Reconstruction accepted"), lambda p: self.steps.accept(key), done)

    def _delivered(self, key: str, why: str = "") -> None:
        """The objects are in the inbox: into the chunk; then the form, when it was asked for."""
        if why:
            self.plugin._message("warning", why)
        else:
            self.plugin.take_from_blender(quiet=True)
        self._form(key)

    def _form(self, key: str) -> None:
        if key not in self.steps._due():
            return
        bridge, window = self._bridge(), self.plugin.context.window
        if bridge is None:
            self.plugin._message("warning", t("La scheda non è stata scritta: nessun database PyArchInit è collegato.",
                                              "The form was not written: no PyArchInit database is connected."))
            return
        try:
            site = self.steps.site(key) or self.plugin._site_to_build(self.plugin._chunk(), bridge)
        except Refused as exc:
            self.plugin._message("warning", str(exc))
            return
        step = lambda p: self.steps.form(key, bridge, site)  # noqa: E731
        # the step before is still ending: one at a time
        QTimer.singleShot(0, window, lambda: self._run(t("Scheda US in PyArchInit", "US form in PyArchInit"), step,
                                                       lambda text: self.plugin._message("info", text)))

    def deliver(self, row: Row) -> None:
        if self.c_form.isChecked():
            self.steps.ask_form(row.id)
        if row.due == ["form"]:  # its geometry is in the chunk
            self._form(row.id)
            return
        self._run(t("Geometria da Blender", "Geometry from Blender"), lambda p: self.steps.deliver(row.id), lambda _: self._delivered(row.id))

    def retouch(self, key: str) -> None:
        self._run(t("Ritocca in Blender", "Retouch in Blender"), lambda p: self.steps.retouch(key))

    def discard(self, row: Row) -> None:
        here = self.steps.link.state == READY and not self.steps.elsewhere()
        text = t("Scarto «{0}»? I suoi oggetti vengono tolti da Blender, anche se li hai ritoccati a mano. In Blender un solo Ctrl+Z li rimette.",
                 "Discard '{0}'? Its objects are taken out of Blender, also when you retouched them by hand. In Blender one Ctrl+Z brings them back.") \
            if here else t("Scarto «{0}»? Blender non è collegato: i suoi oggetti restano in Blender, in «PPG Ricostruzioni», da togliere a mano.",
                           "Discard '{0}'? Blender is not connected: its objects stay in Blender, in 'PPG Ricostruzioni', to be removed by hand.")
        if not self.plugin._confirm(text.format(row.title), t("Scarta", "Discard")):
            return

        def step(progress):
            objects = self.steps.discard(row.id)
            if not here or not objects:
                return ""
            try:
                return self.steps.remove(objects)
            except Refused as exc:
                return t("«{0}» è scartata, ma i suoi oggetti sono rimasti in Blender ({1}): {2}",
                         "'{0}' is discarded, but its objects stayed in Blender ({1}): {2}").format(row.title, ", ".join(objects), exc)

        self._run(t("Proposta scartata", "Proposal discarded"), step, lambda said: said and self.plugin._message("info", said))

    def withdraw(self, row: Row) -> None:
        if not self.plugin._confirm(t("Ritiro «{0}»? L'unità esce dalla matrice e il suo proxy dal chunk. Gli oggetti restano in Blender, in «PPG "
                                      "Ricostruzioni».", "Withdraw '{0}'? The unit goes out of the matrix and its proxy out of the chunk. The objects "
                                      "stay in Blender, in 'PPG Ricostruzioni'.").format(row.title), t("Ritira", "Withdraw")):
            return
        try:
            said = self.steps.withdraw(row.id)  # files only; the list of the proxies belongs to this thread
        except Refused as exc:
            self.plugin._message("warning", str(exc))
        else:
            self.plugin._proxies_changed(self.plugin._chunk())
            if said:
                self.plugin._message("info", said)
        self._settled()

    def show_context(self) -> None:
        shown = bool(self.steps.seen and self.steps.seen["hidden"])
        self._run(t("Ambiente", "Environment"), lambda p: self.steps.session().show_context(shown))

    def empty_context(self) -> None:
        count = len(self.steps.seen["context"]) if self.steps.seen else 0
        if not self.plugin._confirm(t("Tolgo da Blender tutti gli oggetti di «{0}» ({1})? In Blender un solo Ctrl+Z li rimette.",
                                      "Take all the objects of '{0}' ({1}) out of Blender? In Blender one Ctrl+Z brings them back.").format(CONTEXT, count),
                                    t("Svuota", "Empty")):
            return

        def done(result):
            if result[1]:
                self.plugin._message("info", t("{0} oggetti restano: sono anche in altre collezioni.", "{0} objects stay: they are in other collections too.")
                                     .format(result[1]))

        self._run(t("Ambiente", "Environment"), lambda p: self.steps.session().empty_context(), done)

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
