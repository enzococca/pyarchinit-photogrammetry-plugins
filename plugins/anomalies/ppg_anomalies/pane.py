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
TUNING = ("layer", "threshold", "weight", "tolerance_m", "wall", "ditch")
OUTCOMES = {"positive": ("positivo", "positive"), "negative": ("negativo", "negative"),
            "unknown": ("ignoto", "unknown")}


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

        box = QGroupBox(t("Regolazioni per livello", "Per-layer settings"))
        box.setToolTip(t("Soglia z e tolleranza a 0: quelle comuni o del livello; segni: -1 valori bassi, +1 valori "
                         "alti, 0 qualsiasi scarto (|z|)", "Threshold z and tolerance at 0: the common ones or the "
                         "layer's; signs: -1 low values, +1 high values, 0 any deviation (|z|)"))
        bl = QVBoxLayout(box)
        self.tuning = QTableWidget(0, len(TUNING))
        self.tuning.setObjectName("anomaliesTuning")
        self.tuning.setHorizontalHeaderLabels([t("Livello", "Layer"), t("Soglia z", "Threshold z"),
                                               t("Peso", "Weight"), t("Tolleranza (m)", "Tolerance (m)"),
                                               t("Segno muro", "Wall sign"), t("Segno fossato", "Ditch sign")])
        self.tuning.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tuning.verticalHeader().setVisible(False)
        bl.addWidget(self.tuning)
        lay.addWidget(box)
        self._signs: dict = {}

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
        self.boreholes = QTableWidget(0, 8)
        self.boreholes.setObjectName("anomaliesBoreholes")
        self.boreholes.setHorizontalHeaderLabels([t("Carotaggio", "Borehole"), t("Esito", "Outcome"),
                                                  t("Distanza (m)", "Distance (m)"), t("C muri", "C walls"),
                                                  t("C fossati", "C ditches"), t("n muri", "n walls"),
                                                  t("n fossati", "n ditches"), t("Gruppi", "Groups")])
        self.boreholes.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.boreholes.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.boreholes.verticalHeader().setVisible(False)
        bl.addWidget(self.boreholes)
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
            # the program's own rasters (a default evidence block) are offered unticked
            default = Qt.CheckState.Unchecked if rec.get("default_evidence") else Qt.CheckState.Checked
            item.setCheckState(before.get(rec["id"], default))
            item.setToolTip(f"{rec['id']}\n{t('Grandezza', 'Quantity')}: {ev.get('quantity', '')}\n"
                            f"{t('Gruppo', 'Group')}: {ev.get('group', '')}")
            self.layers.addItem(item)
        self._fill_tuning(evidence, titles)
        current = self.validation.currentData()
        self.validation.clear()
        self.validation.addItem(t("Nessuno", "None"), None)
        for rec in validation:
            self.validation.addItem(titles.get(rec["id"], rec["id"]), rec["id"])
        k = self.validation.findData(current) if current else (1 if validation else 0)
        self.validation.setCurrentIndex(max(k, 0))
        self._update_buttons()

    def _fill_tuning(self, evidence: list[dict], titles: dict) -> None:
        """One row per evidence layer: its threshold, weight, tolerance and signs (the user's values kept by id)."""
        kept = self._tuning_values()
        self.tuning.setRowCount(len(evidence))
        self._signs = {}
        for i, rec in enumerate(evidence):
            rid = rec["id"]
            signs = {k: int(v or 0) for k, v in ((rec.get("evidence") or {}).get("signs") or {}).items()}
            self._signs[rid] = {T: signs.get(T, 0) for T in engine.TARGETS}
            item = QTableWidgetItem(titles.get(rid, rid))
            item.setData(Qt.ItemDataRole.UserRole, rid)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(rid)
            self.tuning.setItem(i, 0, item)
            old = kept.get(rid, {})
            thr = self._spin(0.0, 20.0, 0.1, old.get("threshold", 0.0), 2)
            thr.setSpecialValueText(t("comune", "common"))
            weight = self._spin(0.0, 10.0, 0.1, old.get("weight", 1.0), 2)
            tol = self._spin(0.0, 100.0, 0.05, old.get("tolerance_m", 0.0), 2)
            tol.setSpecialValueText(t("del livello", "the layer's"))
            for col, w in ((1, thr), (2, weight), (3, tol)):
                self.tuning.setCellWidget(i, col, w)
            for col, T in ((4, "wall"), (5, "ditch")):
                combo = QComboBox()
                for value, label in ((-1, "-1"), (0, t("0 (|z|)", "0 (|z|)")), (1, "+1")):
                    combo.addItem(label, value)
                combo.setCurrentIndex(combo.findData(old.get(T, self._signs[rid][T])))
                self.tuning.setCellWidget(i, col, combo)

    def _tuning_values(self) -> dict:
        out = {}
        for i in range(self.tuning.rowCount()):
            item = self.tuning.item(i, 0)
            if item is None:
                continue
            out[item.data(Qt.ItemDataRole.UserRole)] = {
                "threshold": self.tuning.cellWidget(i, 1).value(), "weight": self.tuning.cellWidget(i, 2).value(),
                "tolerance_m": self.tuning.cellWidget(i, 3).value(),
                "wall": self.tuning.cellWidget(i, 4).currentData(), "ditch": self.tuning.cellWidget(i, 5).currentData()}
        return out

    def overrides(self) -> dict:
        """The user's per-layer settings that differ from the defaults: id -> {threshold, weight, tolerance_m,
        signs}, as :func:`..runs.compute_run` takes them."""
        out = {}
        for rid, v in self._tuning_values().items():
            d = {}
            if v["threshold"] > 0:
                d["threshold"] = round(v["threshold"], 4)
            if abs(v["weight"] - 1.0) > 1e-9:
                d["weight"] = round(v["weight"], 4)
            if v["tolerance_m"] > 0:
                d["tolerance_m"] = round(v["tolerance_m"], 4)
            signs = {T: int(v[T]) for T in engine.TARGETS}
            if signs != self._signs.get(rid):
                d["signs"] = signs
            if d:
                out[rid] = d
        return out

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
        self._fill_boreholes(run)
        if not run:
            self.summary.setText("")
            self._update_buttons()
            return
        polys = run.get("polygons") or []
        # the sources by the names of their layers: the polygons keep the ids of the register
        names = {g.get("key"): g.get("name") or g.get("key") for g in run.get("groups") or []}
        self.table.setRowCount(len(polys))
        for i, p in enumerate(polys):
            values = (p.get("id"), target_name(p.get("target", "")), f"{p.get('area_m2', 0):.1f}",
                      f"{p.get('c_max', 0):.2f}", ", ".join(str(names.get(k) or k) for k in p.get("sources") or []),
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

    def _fill_boreholes(self, run: dict | None) -> None:
        """Per borehole: its outcome, the distance to the nearest anomaly, C and n at its place, the groups on."""
        rows = ((run or {}).get("check") or {}).get("boreholes") or []
        self.boreholes.setRowCount(len(rows))

        def num(v, fmt):
            return "-" if v is None else format(v, fmt)

        for i, b in enumerate(rows):
            c, n = b.get("c") or {}, b.get("n") or {}
            values = (b.get("id"), t(*OUTCOMES.get(b.get("observed"), (b.get("observed"), b.get("observed")))),
                      num(b.get("distance_m"), ".2f"), num(c.get("wall"), ".2f"), num(c.get("ditch"), ".2f"),
                      num(n.get("wall"), "d"), num(n.get("ditch"), "d"), ", ".join(b.get("groups") or []))
            for j, v in enumerate(values):
                self.boreholes.setItem(i, j, QTableWidgetItem(str(v)))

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
