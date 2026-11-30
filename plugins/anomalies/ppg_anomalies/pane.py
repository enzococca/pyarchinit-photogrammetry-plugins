"""The *Mappa delle anomalie* pane: the evidence layers of the register to cross (all ticked), the targets and the
thresholds, the validation points, the run; the maps made with their polygons and the check with the boreholes;
the view, the GeoPackage, the web site (off, with the warning about illicit digging). Qt only: the command line never
imports it. The pane only says what the user asks; the plugin does it."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import engine
from .texts import check_name, site_warning, t, target_name

COLUMNS = ("id", "target", "area_m2", "c_max", "sources", "boreholes", "check")


class AnomaliesPane(QWidget):
    run_requested = Signal()
    run_selected = Signal(str)
    show_requested = Signal(str)
    export_requested = Signal(str)
    remove_requested = Signal(str)
    site_toggled = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("anomaliesPane")
        lay = QVBoxLayout(self)
        intro = QLabel(t("Incrocia i livelli di evidenza del registro (crop mark, geofisica, rilievo): dove almeno due "
                         "fonti concordano nasce un'anomalia.", "Crosses the evidence layers of the register (crop "
                         "marks, geophysics, relief): where at least two sources agree, an anomaly."))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        box = QGroupBox(t("Livelli di evidenza", "Evidence layers"))
        bl = QVBoxLayout(box)
        self.layers = QListWidget()
        self.layers.setObjectName("anomaliesLayers")
        bl.addWidget(self.layers)
        lay.addWidget(box)

        box = QGroupBox(t("Bersagli e soglie", "Targets and thresholds"))
        form = QFormLayout(box)
        row = QHBoxLayout()
        self.wall = QCheckBox(t("Muri", "Walls"))
        self.ditch = QCheckBox(t("Fossati", "Ditches"))
        for c in (self.wall, self.ditch):
            c.setChecked(True)
            row.addWidget(c)
        form.addRow(t("Bersagli", "Targets"), row)
        self.z_min = self._spin(0.5, 10.0, 0.1, engine.Z_MIN, 2)
        self.z_min.setToolTip(t("Scarto minimo (z robusto) perché una fonte veda qualcosa",
                                "The least deviation (robust z) for a source to see something"))
        form.addRow(t("z minimo per fonte", "Least z per source"), self.z_min)
        self.c_min = self._spin(0.0, 1.0, 0.05, engine.C_MIN, 2)
        form.addRow(t("Concordanza minima C", "Least concordance C"), self.c_min)
        self.n_min = QSpinBox()
        self.n_min.setRange(1, engine.MAX_GROUPS)
        self.n_min.setValue(engine.N_MIN)
        form.addRow(t("Fonti concordi almeno", "At least agreeing sources"), self.n_min)
        self.min_area = self._spin(0.0, 1e6, 1.0, engine.MIN_AREA_M2, 1)
        form.addRow(t("Area minima (m²)", "Least area (m²)"), self.min_area)
        self.cell = self._spin(0.0, 100.0, 0.05, 0.0, 2)
        self.cell.setSpecialValueText(t("automatica", "automatic"))
        form.addRow(t("Cella (m)", "Cell (m)"), self.cell)
        self.area = QComboBox()
        self.area.setObjectName("anomaliesArea")
        form.addRow(t("Area", "Area"), self.area)
        self.validation = QComboBox()
        form.addRow(t("Carotaggi", "Boreholes"), self.validation)
        self.depth = self._spin(0.0, 50.0, 0.1, 0.0, 2)
        self.depth.setSpecialValueText(t("dal registro", "from the register"))  # 0: the record's max_depth
        self.depth.setToolTip(t("Un carotaggio è positivo se incontra un'unità archeologica entro questa profondità",
                                "A borehole is positive when it meets an archaeological unit within this depth"))
        form.addRow(t("Profondità dei carotaggi (m)", "Borehole depth (m)"), self.depth)
        lay.addWidget(box)

        box = QGroupBox(t("Maschere", "Masks"))
        box.setToolTip(t("Le celle sotto una maschera (es. depositi oltre 0,5 m) restano fuori",
                         "The cells under a mask (e.g. deposits over 0.5 m) are left out"))
        bl = QVBoxLayout(box)
        self.masks = QListWidget()
        self.masks.setMaximumHeight(80)
        bl.addWidget(self.masks)
        lay.addWidget(box)

        self.run_button = QPushButton(t("Calcola la mappa delle anomalie", "Compute the anomaly map"))
        self.run_button.clicked.connect(self.run_requested)
        lay.addWidget(self.run_button)

        box = QGroupBox(t("Mappe", "Maps"))
        bl = QVBoxLayout(box)
        self.runs = QComboBox()
        self.runs.currentIndexChanged.connect(self._run_changed)
        bl.addWidget(self.runs)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([t("Id", "Id"), t("Bersaglio", "Target"), t("Area (m²)", "Area (m²)"),
                                              t("C max", "Max C"), t("Fonti", "Sources"),
                                              t("Carotaggi", "Boreholes"), t("Verifica", "Check")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        bl.addWidget(self.table)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(self.summary)
        row = QHBoxLayout()
        self.show_button = QPushButton(t("Mostra sulla vista", "Show on the view"))
        self.export_button = QPushButton(t("Esporta GeoPackage...", "Export GeoPackage..."))
        self.remove_button = QPushButton(t("Elimina", "Delete"))
        for b, signal in ((self.show_button, self.show_requested), (self.export_button, self.export_requested),
                          (self.remove_button, self.remove_requested)):
            b.clicked.connect(lambda _c=False, s=signal: self._emit(s))
            row.addWidget(b)
        bl.addLayout(row)
        self.site = QCheckBox(t("Pubblica sul sito web", "Publish on the web site"))
        self.site.setToolTip(site_warning())
        self.site.toggled.connect(self._site_toggled)
        bl.addWidget(self.site)
        warn = QLabel(site_warning())
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #b00020;")
        bl.addWidget(warn)
        lay.addWidget(box)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        lay.addStretch(1)
        self._quiet = False
        self._busy = False
        self._update_buttons()

    @staticmethod
    def _spin(lo, hi, step, value, decimals):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(decimals)
        s.setValue(value)
        return s

    # ------------------------------------------------------------------ inputs
    def set_records(self, evidence: list[dict], validation: list[dict], titles: dict) -> None:
        """The evidence records (ticked, those unticked by the user kept so) and the validation records."""
        before = {self.layers.item(i).data(Qt.ItemDataRole.UserRole): self.layers.item(i).checkState()
                  for i in range(self.layers.count())}
        self.layers.clear()
        for rec in evidence:
            ev = rec.get("evidence") or {}
            item = QListWidgetItem(titles.get(rec["id"], rec["id"]))
            item.setData(Qt.ItemDataRole.UserRole, rec["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(before.get(rec["id"], Qt.CheckState.Checked))
            item.setToolTip(f"{rec['id']}\n{t('Grandezza', 'Quantity')}: {ev.get('quantity', '')}\n"
                            f"{t('Gruppo', 'Group')}: {ev.get('group', '')}")
            self.layers.addItem(item)
        current = self.validation.currentData()
        self.validation.clear()
        self.validation.addItem(t("Nessuno", "None"), None)
        for rec in validation:
            self.validation.addItem(titles.get(rec["id"], rec["id"]), rec["id"])
        k = self.validation.findData(current) if current else (1 if validation else 0)
        self.validation.setCurrentIndex(max(k, 0))
        self._update_buttons()

    def set_areas(self, choices) -> None:
        """``(key, label)`` of the areas (the current one kept when still there)."""
        keep = self.area.currentData()
        self.area.clear()
        for key, label in choices:
            self.area.addItem(label, key)
        k = self.area.findData(keep) if keep else 0
        self.area.setCurrentIndex(max(k, 0))

    def area_key(self) -> str:
        return self.area.currentData() or "union"

    def set_masks(self, records: list[dict], titles: dict) -> None:
        """The mask records (ticked, those unticked by the user kept so)."""
        before = {self.masks.item(i).data(Qt.ItemDataRole.UserRole): self.masks.item(i).checkState()
                  for i in range(self.masks.count())}
        self.masks.clear()
        for rec in records:
            item = QListWidgetItem(titles.get(rec["id"], rec["id"]))
            item.setData(Qt.ItemDataRole.UserRole, rec["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(before.get(rec["id"], Qt.CheckState.Checked))
            self.masks.addItem(item)

    def selected_masks(self) -> list[str]:
        return [self.masks.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.masks.count())
                if self.masks.item(i).checkState() == Qt.CheckState.Checked]

    def selected_ids(self) -> list[str]:
        return [self.layers.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.layers.count())
                if self.layers.item(i).checkState() == Qt.CheckState.Checked]

    def params(self) -> engine.Params:
        targets = tuple(T for T, box in (("wall", self.wall), ("ditch", self.ditch)) if box.isChecked())
        return engine.Params(z_min=self.z_min.value(), c_min=self.c_min.value(), n_min=self.n_min.value(),
                             min_area_m2=self.min_area.value(), cell=self.cell.value() or None,
                             targets=targets or engine.TARGETS)

    def borehole_depth(self):
        """The depth of the check chosen by the user, None: that of the validation record."""
        return self.depth.value() or None

    def validation_id(self):
        return self.validation.currentData()

    # ------------------------------------------------------------------ maps
    def set_runs(self, runs: list[dict], current: str | None = None) -> None:
        self._quiet = True
        keep = current or self.runs.currentData()
        self.runs.clear()
        for r in runs:
            self.runs.addItem(f"{r['id']} - {r.get('made', '')[:16].replace('T', ' ')}", r["id"])
        k = self.runs.findData(keep) if keep else self.runs.count() - 1
        self.runs.setCurrentIndex(k if k >= 0 else self.runs.count() - 1)
        self._quiet = False
        self._update_buttons()

    def current_run(self) -> str | None:
        return self.runs.currentData()

    def show_run(self, run: dict | None) -> None:
        """The polygons of ``run`` in the table, its check and its notes below."""
        self._quiet = True
        self.table.setRowCount(0)
        self.site.setChecked(bool(run and run.get("site_publish")))
        self._quiet = False
        if not run:
            self.summary.setText("")
            self._update_buttons()
            return
        polys = run.get("polygons") or []
        self.table.setRowCount(len(polys))
        for i, p in enumerate(polys):
            values = (p.get("id"), target_name(p.get("target", "")), f"{p.get('area_m2', 0):.1f}",
                      f"{p.get('c_max', 0):.2f}", ", ".join(p.get("sources") or []),
                      ", ".join(p.get("boreholes") or []), check_name(p.get("check", "")))
            for j, v in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        lines = [t(f"{len(polys)} anomalie, cella {run.get('cell', 0):.2f} m",
                   f"{len(polys)} anomalies, cell {run.get('cell', 0):.2f} m")]
        check = run.get("check")
        if check:
            tb = check["table"]
            prec = "-" if tb["precision"] is None else f"{tb['precision']:.2f}"
            rec = "-" if tb["recall"] is None else f"{tb['recall']:.2f}"
            lines.append(t(f"Carotaggi: VP {tb['tp']}, FP {tb['fp']}, FN {tb['fn']}, VN {tb['tn']}, "
                           f"precisione {prec}, richiamo {rec} (n = {tb['n']})",
                           f"Boreholes: TP {tb['tp']}, FP {tb['fp']}, FN {tb['fn']}, TN {tb['tn']}, "
                           f"precision {prec}, recall {rec} (n = {tb['n']})"))
            if tb.get("warning"):
                lines.append(tb["warning"])
            for row in check.get("per_source") or []:
                lines.append(t(f"  {row['name']}: VP {row['tp']} FP {row['fp']} FN {row['fn']} VN {row['tn']}",
                               f"  {row['name']}: TP {row['tp']} FP {row['fp']} FN {row['fn']} TN {row['tn']}"))
            lines += list(check.get("notes") or [])
        lines += list(run.get("notes") or [])
        self.summary.setText("\n".join(lines))
        self._update_buttons()

    # ------------------------------------------------------------------ state
    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._update_buttons()

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def _update_buttons(self) -> None:
        has_run = self.runs.count() > 0
        self.run_button.setEnabled(not self._busy and self.layers.count() > 0)
        for b in (self.show_button, self.export_button, self.remove_button, self.site):
            b.setEnabled(has_run and not self._busy)

    def _emit(self, signal) -> None:
        rid = self.current_run()
        if rid:
            signal.emit(rid)

    def _run_changed(self, _index: int) -> None:
        if not self._quiet and self.current_run():
            self.run_selected.emit(self.current_run())

    def _site_toggled(self, on: bool) -> None:
        if not self._quiet and self.current_run():
            self.site_toggled.emit(self.current_run(), bool(on))

    def revert_site(self, on: bool) -> None:
        """The box put back without saying it (the user did not confirm)."""
        self._quiet = True
        self.site.setChecked(bool(on))
        self._quiet = False
