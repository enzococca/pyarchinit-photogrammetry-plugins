"""The table of the unit forms of a site before they are written into PyArchInit."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHeaderView, QLabel,
                               QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import forms as F
from .texts import t

UNIT, AREA, KIND, DEFINITION, RELATIONS, STATE = range(6)


class FormsDialog(QDialog):
    def __init__(self, parent, pa, site, sito: str, area: str = "1"):
        super().__init__(parent)
        self.pa, self.site = pa, site
        self.plans: list[F.Plan] = []
        self._off: set[int] = set()  # the numbers the user left out
        self._filling = False
        self.setWindowTitle(t("Schede US in PyArchInit", "Unit forms into PyArchInit"))
        self.resize(900, 480)
        lay = QVBoxLayout(self)
        text = t("{0} schede US di {1}, da scrivere nel database {2}.",
                 "{0} unit forms of {1}, to be written into the database {2}.").format(
                     len(site.forms), site.name or site.code, pa.label)
        if site.forms_skipped:
            text += " " + t("Illeggibili: {0}.", "Unreadable: {0}.").format(", ".join(site.forms_skipped))
        head = QLabel(text)
        head.setTextFormat(Qt.TextFormat.PlainText)
        head.setWordWrap(True)
        lay.addWidget(head)
        form = QFormLayout()
        lay.addLayout(form)
        self.sito, self.area = QLineEdit(sito), QLineEdit(area)
        form.addRow(t("Sito di PyArchInit", "Site of PyArchInit"), self.sito)
        form.addRow(t("Area delle schede che non la dicono", "Area of the forms that do not say it"), self.area)
        self.sito.editingFinished.connect(self.refresh)
        self.area.editingFinished.connect(self.refresh)
        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels([t("US", "Unit"), t("Area", "Area"), t("Tipo", "Type"),
                                              t("Definizione", "Definition"), t("Rapporti", "Relationships"),
                                              t("Nel database", "In the database")])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(DEFINITION, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._ticked)
        lay.addWidget(self.table)
        self.fill = QCheckBox(t("Completa i campi vuoti delle schede già presenti",
                                "Complete the empty fields of the forms already there"))
        self.fill.setToolTip(t("Quello che è già scritto in PyArchInit non viene mai cambiato",
                               "What is already written in PyArchInit is never changed"))
        lay.addWidget(self.fill)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("Scrivi in PyArchInit", "Write into PyArchInit"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Annulla", "Cancel"))
        self.buttons.accepted.connect(self._accepted)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.refresh()

    def _accepted(self) -> None:
        self.refresh()  # a site just typed: its forms are read before anything is written
        if self.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled():
            self.accept()

    def site_name(self) -> str:
        return self.sito.text().strip()

    def _ticked(self, item) -> None:
        if self._filling or item.column() != UNIT:
            return
        p = self.plans[item.row()]
        p.include = item.checkState() == Qt.CheckState.Checked
        (self._off.discard if p.include else self._off.add)(p.form.number)
        self._say()

    def refresh(self) -> None:
        self.plans = F.plan(self.pa, self.site.forms, self.site_name(), self.area.text().strip() or "1")
        self._filling = True
        try:
            self.table.setRowCount(len(self.plans))
            for i, p in enumerate(self.plans):
                p.include = p.form.number not in self._off
                relations = ", ".join(f"{w.lower()} {n}" for w, n in p.form.relations)
                state = t("nuova", "new") if p.record is None else t("già presente", "already there")
                for column, text in ((UNIT, p.name), (AREA, p.area), (KIND, p.form.kind), (DEFINITION, p.form.definition),
                                     (RELATIONS, relations), (STATE, state)):
                    item = QTableWidgetItem(text)
                    if column == UNIT:
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setCheckState(Qt.CheckState.Checked if p.include else Qt.CheckState.Unchecked)
                    self.table.setItem(i, column, item)
            for column in (UNIT, AREA, KIND, RELATIONS, STATE):
                self.table.resizeColumnToContents(column)
        finally:
            self._filling = False
        self._say()

    def _say(self) -> None:
        site, used = self.site_name(), any(p.include for p in self.plans)
        if not site:
            text = t("Scrivi il sito di PyArchInit.", "Write the site of PyArchInit.")
        elif not used:
            text = t("Nessuna scheda scelta.", "No form is chosen.")
        elif self.pa.site_exists(site):
            text = t("Le schede vanno nel sito {0}.", "The forms go into the site {0}.").format(site)
        else:
            text = t("Il sito {0} non esiste in PyArchInit: verrà creato.",
                     "The site {0} is not in PyArchInit: it will be created.").format(site)
        self.status.setText(text)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(site) and used)
