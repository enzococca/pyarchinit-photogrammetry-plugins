"""The table of the points of a site before the import: what each is, where it goes, what is left out."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from . import place
from .site import FIND, HEIGHT, LIMIT, OTHER, TARGET, Row, Site, SiteError
from .texts import t

NAME, KIND, ID, US, OUTLINE, CHECK, FIX, PRECISION, NOTE, WHERE = range(10)


def kinds() -> list[tuple[str, str]]:
    return [(TARGET, t("Target", "Target")), (HEIGHT, t("Quota", "Height")), (FIND, t("Reperto", "Find")),
            (LIMIT, t("Limite US", "Unit outline")), (OTHER, t("Altro", "Other"))]


def systems() -> list[tuple[str, str]]:
    """What the coordinates of points that do not say their system can be in."""
    return [("", t("Scegli...", "Choose...")), ("EPSG:6706", t("RDN2008 / ETRF2000 (reti RTK italiane)",
                                                              "RDN2008 / ETRF2000 (Italian RTK networks)")),
            ("EPSG:4258", "ETRS89"), ("EPSG:4326", "WGS 84")]


class SiteDialog(QDialog):
    """:attr:`rows` are changed as the user edits the table."""

    def __init__(self, parent, chunk, site: Site, rows: list[Row], file: str = ""):
        super().__init__(parent)
        self.chunk, self.site, self.rows = chunk, site, rows
        self._filling = True
        self.setWindowTitle(t("Importa dal Giornale di Scavo", "Import from Giornale di Scavo"))
        self.resize(1000, 560)
        lay = QVBoxLayout(self)
        guessed = sum(r.guessed for r in rows)
        text = t("{0} - {1} punti da {2}.", "{0} - {1} points from {2}.").format(site.name or site.code, len(rows),
                                                                             Path(file).name)
        if guessed:
            text += " " + t("Per {0} il tipo è proposto dal nome o dalla nota: controllalo.",
                            "For {0} the type is proposed from the name or the note: check it.").format(guessed)
        if site.skipped:
            text += " " + t("Illeggibili: {0}.", "Unreadable: {0}.").format(", ".join(site.skipped))
        head = QLabel(text)
        head.setTextFormat(Qt.TextFormat.PlainText)
        head.setWordWrap(True)
        lay.addWidget(head)
        self.table = QTableWidget(len(rows), 10, self)
        self.table.setHorizontalHeaderLabels([
            t("Punto", "Point"), t("Tipo", "Type"), t("ID target", "Target ID"), t("US", "Unit"),
            t("Contorno", "Outline"), t("Verifica", "Check"), "Fix", t("Precisione", "Accuracy"), t("Nota", "Note"),
            t("Va in", "Goes to")])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(NOTE, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table)
        self.combos: list[QComboBox] = []
        for i, r in enumerate(rows):
            self._fill(i, r)
        self.table.resizeColumnsToContents()
        self.table.itemChanged.connect(self._edited)
        form = QFormLayout()
        lay.addLayout(form)
        self.crs = QComboBox()
        self.crs.setEditable(True)
        for code, name in systems():
            self.crs.addItem(f"{code} - {name}" if code else name, code)
        self.crs_label = QLabel(t("Sistema dei punti che non lo dichiarano", "System of the points that do not say it"))
        form.addRow(self.crs_label, self.crs)
        self.crs.currentTextChanged.connect(lambda _text: self.refresh())
        self.sea = QCheckBox(t("Usa la quota s.l.m. del ricevitore invece di quella ellissoidica",
                               "Use the receiver's height above the sea instead of the ellipsoidal one"))
        self.sea.setToolTip(t("Solo se le altre quote del progetto sono sullo stesso geoide del ricevitore",
                              "Only when the other heights of the project are above the same geoid as the receiver's"))
        self.sea.toggled.connect(lambda _on: self.refresh())
        form.addRow("", self.sea)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("Importa", "Import"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Annulla", "Cancel"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._filling = False
        self.refresh()

    def _fill(self, i: int, r: Row) -> None:
        p = r.point
        fixed = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        plan, height = (f"{a * 100:.1f}" for a in p.accuracy)
        texts = {NAME: p.name, ID: r.target_id, US: "" if r.us is None else str(r.us), OUTLINE: str(r.outline), CHECK: "",
                 FIX: p.fix or "-", PRECISION: f"{plan} / {height} cm", NOTE: p.note, WHERE: ""}
        for column, text in texts.items():
            item = QTableWidgetItem(text)
            if column in (NAME, CHECK):
                item.setFlags(fixed | Qt.ItemFlag.ItemIsUserCheckable)
                on = r.include if column == NAME else r.check
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            elif column in (ID, US, OUTLINE):
                item.setFlags(fixed | Qt.ItemFlag.ItemIsEditable)
            else:
                item.setFlags(fixed)
            self.table.setItem(i, column, item)
        system = p.crs or t("sistema non dichiarato", "system not declared")
        self.table.item(i, NAME).setToolTip(f"{p.when:%Y-%m-%d %H:%M} UTC, {system}")
        combo = QComboBox()
        for key, label in kinds():
            combo.addItem(label, key)
        combo.setCurrentIndex(combo.findData(r.kind))
        combo.currentIndexChanged.connect(lambda _n, i=i: self._kind_changed(i))
        self.combos.append(combo)
        self.table.setCellWidget(i, KIND, combo)

    def _kind_changed(self, i: int) -> None:
        self.rows[i].kind = self.combos[i].currentData()
        self.rows[i].guessed = False
        self.refresh()

    def _edited(self, item) -> None:
        if self._filling:
            return
        r, text, column = self.rows[item.row()], item.text().strip(), item.column()
        if column == NAME:
            r.include = item.checkState() == Qt.CheckState.Checked
        elif column == CHECK:
            r.check = item.checkState() == Qt.CheckState.Checked
        elif column == ID:
            r.target_id = text
        elif column == US:
            r.us = int(text) if text.isdecimal() else None
        elif column == OUTLINE:
            r.outline = int(text) if text.isdecimal() and int(text) > 0 else 1
        else:
            return
        self.refresh()

    def assumed(self) -> str:
        """The system given for the points without one, as typed or chosen."""
        i = self.crs.findText(self.crs.currentText())
        return str(self.crs.itemData(i)) if i >= 0 else self.crs.currentText().split(" - ")[0].strip().upper()

    def heights(self) -> str:
        return place.SEA if self.sea.isChecked() else place.ELLIPSOID

    def _goes_to(self, r: Row) -> str:
        if not r.include:
            return "-"
        if r.kind == TARGET:
            try:
                m = place.find_marker(self.chunk, r)
            except SiteError:
                return t("più marker!", "several markers!")
            if m is None:
                return t("marker nuovo", "new marker")
            return t("marker {0} ({1} foto)", "marker {0} ({1} photos)").format(m.label, len(m.projections))
        if r.kind == LIMIT:
            if r.us is None:
                return t("manca la US", "unit missing")
            vertices = place.outlines(self.rows).get((r.us, r.outline), [])
            n = next((k for k, v in enumerate(vertices, 1) if v is r), 0)
            return t("US {0}, vertice {1}", "unit {0}, vertex {1}").format(r.us, n)
        return place.layer_name(r.kind)

    def refresh(self) -> None:
        """What each row becomes, and what still has to be corrected."""
        if self._filling:
            return
        self._filling = True
        try:
            for i, r in enumerate(self.rows):
                self.table.item(i, NAME).setCheckState(Qt.CheckState.Checked if r.include else Qt.CheckState.Unchecked)
                self.table.item(i, US).setText("" if r.us is None else str(r.us))
                self.table.item(i, OUTLINE).setText(str(r.outline))
                self.table.item(i, WHERE).setText(self._goes_to(r))
        finally:
            self._filling = False
        self.table.resizeColumnToContents(WHERE)
        missing = bool(place.undeclared(self.rows))
        self.crs.setVisible(missing)
        self.crs_label.setVisible(missing)
        wrong = place.problems(self.rows, self.assumed(), self.heights())
        if not wrong:
            try:
                crs = place.destination(self.chunk, self.rows, self.assumed())
                text = t("I punti arrivano in {0}.", "The points arrive in {0}.").format(crs)
            except Exception as exc:  # noqa: BLE001 - said in the window, the import stays off
                wrong = [str(exc)]
        self.status.setText("\n".join(wrong) if wrong else text)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not wrong)
