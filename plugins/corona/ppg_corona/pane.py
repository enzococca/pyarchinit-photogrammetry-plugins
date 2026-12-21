"""The *CORONA* pane, in six steps, each with its state: Ames Stereo Pipeline, the scans and their pair, the box of
the site, the reference DEM, the processing, the products with their accuracy. Qt only: the command line never
imports it. The pane only says what the user asks; the plugin does it."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QRadioButton,
                               QVBoxLayout, QWidget)

from .texts import product_name, t

DONE, TODO, PROBLEM = "\u2713", "\u2022", "!"


def _label(text: str = "", name: str = "") -> QLabel:
    w = QLabel(text)
    w.setWordWrap(True)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if name:
        w.setObjectName(name)
    return w


class CoronaPane(QWidget):
    install_requested = Signal()
    add_scans_requested = Signal()
    pair_changed = Signal(int)
    area_changed = Signal()
    draw_requested = Signal()
    reference_file_requested = Signal()
    process_requested = Signal()
    show_requested = Signal(str, str)
    resume_requested = Signal(str)
    clean_requested = Signal(str)
    remove_requested = Signal(str)

    TITLES = {"asp": ("1. Ames Stereo Pipeline", "1. Ames Stereo Pipeline"),
              "scans": ("2. Scansioni e coppia", "2. Scans and pair"),
              "area": ("3. Riquadro del sito", "3. Box of the site"),
              "reference": ("4. DEM di riferimento", "4. Reference DEM"),
              "process": ("5. Elaborazione", "5. Processing"),
              "products": ("6. Prodotti", "6. Products")}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("coronaPane")
        self.groups: dict[str, QGroupBox] = {}
        self.states: dict[str, str] = {}
        self._bounds = None
        self._records: list[dict] = []
        lay = QVBoxLayout(self)
        intro = _label(t("Ortofoto e DEM storici dalle scansioni stereo CORONA (KH-4, KH-4A, KH-4B), su un riquadro "
                         "di pochi km attorno al sito, allineati a un DEM moderno.", "Historical orthophotos and DEMs "
                         "from the CORONA stereo scans (KH-4, KH-4A, KH-4B), over a box of a few km around the site, "
                         "aligned to a modern DEM."))
        lay.addWidget(intro)

        # 1. ASP
        g = self._group("asp", lay)
        gl = QVBoxLayout(g)
        self.asp_line = _label(name="coronaAsp")
        gl.addWidget(self.asp_line)
        self.install_button = QPushButton(t("Scarica e installa", "Download and install"))
        self.install_button.setToolTip(t("La versione ufficiale della NASA (licenza Apache-2.0), una volta sola, in "
                                         "una cartella senza spazi", "The official NASA release (Apache-2.0 licence), "
                                         "once, into a folder without spaces"))
        self.install_button.clicked.connect(self.install_requested)
        gl.addWidget(self.install_button)

        # 2. scans and pair
        g = self._group("scans", lay)
        gl = QVBoxLayout(g)
        self.scan_list = QListWidget()
        self.scan_list.setObjectName("coronaScans")
        self.scan_list.setMaximumHeight(90)
        gl.addWidget(self.scan_list)
        row = QHBoxLayout()
        b = QPushButton(t("Aggiungi scansioni...", "Add scans..."))
        b.setToolTip(t("NITF (.ntf) di USGS Earth Explorer, o GeoTIFF; il nome dà missione, camera e fotogramma",
                       "NITF (.ntf) from USGS Earth Explorer, or GeoTIFF; the name gives mission, camera and frame"))
        b.clicked.connect(self.add_scans_requested)
        row.addWidget(b)
        self.pair_box = QComboBox()
        self.pair_box.setObjectName("coronaPair")
        self.pair_box.currentIndexChanged.connect(self.pair_changed)
        row.addWidget(self.pair_box, 1)
        gl.addLayout(row)
        self.pair_line = _label(name="coronaPairLine")
        gl.addWidget(self.pair_line)

        # 3. area
        g = self._group("area", lay)
        form = QFormLayout(g)
        self.lon = self._spin(-180, 180, 0.001, 0.0, 5)
        self.lat = self._spin(-90, 90, 0.001, 0.0, 5)
        row = QHBoxLayout()
        row.addWidget(self.lon)
        row.addWidget(self.lat)
        self.centre_check = QCheckBox(t("centro dato", "centre given"))
        self.centre_check.setToolTip(t("Senza centro: il centro della parte comune ai due fotogrammi",
                                       "Without a centre: the centre of the part common to the two frames"))
        row.addWidget(self.centre_check)
        form.addRow(t("Centro (lon, lat)", "Centre (lon, lat)"), row)
        self.width_km = self._spin(1, 30, 0.5, 8.0, 1)
        self.height_km = self._spin(1, 30, 0.5, 8.0, 1)
        row = QHBoxLayout()
        row.addWidget(self.width_km)
        row.addWidget(self.height_km)
        form.addRow(t("Lati (km)", "Sides (km)"), row)
        self.draw_button = QPushButton(t("Disegna sulla mappa", "Draw on the map"))
        self.draw_button.clicked.connect(self.draw_requested)
        form.addRow(self.draw_button)
        self.area_line = _label(name="coronaArea")
        form.addRow(self.area_line)
        for w in (self.lon, self.lat, self.width_km, self.height_km):
            w.valueChanged.connect(self._area_edited)
        self.centre_check.toggled.connect(self._area_edited)

        # 4. reference
        g = self._group("reference", lay)
        gl = QVBoxLayout(g)
        self.ref_group = QButtonGroup(self)
        self.ref_cop = QRadioButton(t("Copernicus GLO-30 (scaricato da AWS, pubblico)",
                                      "Copernicus GLO-30 (downloaded from AWS, public)"))
        self.ref_chunk = QRadioButton(t("Il DEM del chunk", "The chunk's DEM"))
        self.ref_file = QRadioButton(t("Un file:", "A file:"))
        self.ref_cop.setChecked(True)
        for k, b in enumerate((self.ref_cop, self.ref_chunk, self.ref_file)):
            self.ref_group.addButton(b, k)
        gl.addWidget(self.ref_cop)
        gl.addWidget(self.ref_chunk)
        row = QHBoxLayout()
        row.addWidget(self.ref_file)
        self.ref_path = QLineEdit()
        self.ref_path.setReadOnly(True)
        row.addWidget(self.ref_path, 1)
        b = QPushButton("...")
        b.clicked.connect(self.reference_file_requested)
        row.addWidget(b)
        gl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("Quote del file", "Heights of the file")))
        self.datum = QComboBox()
        for key, text in (("egm2008", "EGM2008"), ("egm96", "EGM96"), ("ellipsoid", t("ellissoide", "ellipsoid"))):
            self.datum.addItem(text, key)
        row.addWidget(self.datum)
        gl.addLayout(row)
        self.ref_line = _label(t("Il riferimento allinea il DEM storico: le cifre di accuratezza sono misurate su di "
                                 "esso, nel riquadro.", "The reference aligns the historical DEM: the figures of "
                                 "accuracy are measured against it, in the box."))
        gl.addWidget(self.ref_line)

        # 5. process
        g = self._group("process", lay)
        form = QFormLayout(g)
        self.distortion_check = QCheckBox(t("Correggi la deformazione del film (sperimentale)",
                                             "Correct the film distortion (experimental)"))
        self.distortion_check.setToolTip(t("jitter_solve con punti dal DEM di riferimento: tolte le ondulazioni del "
                                           "film; tenuta solo se migliora la metà del riquadro non usata (circa +35 min)",
                                           "jitter_solve with points from the reference DEM: the waves of the film "
                                           "go; kept only when it improves the half of the box left out (about +35 min)"))
        self.distortion_check.setChecked(False)
        form.addRow(self.distortion_check)
        self.date_edit = QLineEdit()
        self.date_edit.setPlaceholderText(t("AAAA-MM-GG (dai metadati USGS)", "YYYY-MM-DD (from the USGS metadata)"))
        form.addRow(t("Data delle foto", "Date of the photos"), self.date_edit)
        self.process_button = QPushButton(t("Elabora", "Process"))
        self.process_button.setObjectName("coronaProcess")
        self.process_button.clicked.connect(self.process_requested)
        form.addRow(self.process_button)
        form.addRow(_label(t("Per un riquadro di 8 km circa 50 minuti (15 senza la correzione) e 11 GB di file di "
                             "lavoro, rimovibili a fine elaborazione.", "For a box of 8 km about 50 minutes (15 without "
                             "the correction) and 11 GB of work files, removable at the end.")))

        # 6. products
        g = self._group("products", lay)
        gl = QVBoxLayout(g)
        self.runs_list = QListWidget()
        self.runs_list.setObjectName("coronaRuns")
        self.runs_list.currentRowChanged.connect(self._run_selected)
        gl.addWidget(self.runs_list)
        self.run_note = _label(name="coronaNote")
        gl.addWidget(self.run_note)
        row = QHBoxLayout()
        self.product_buttons = {}
        for kind in ("dem10", "dem5", "ortho", "diff"):
            b = QPushButton(product_name(kind))
            b.clicked.connect(lambda _c=False, k=kind: self._show(k))
            self.product_buttons[kind] = b
            row.addWidget(b)
        gl.addLayout(row)
        row = QHBoxLayout()
        self.resume_button = QPushButton(t("Riprendi", "Resume"))
        self.resume_button.setObjectName("coronaResume")
        self.resume_button.setToolTip(t("Riprende un'elaborazione fermata o fallita dal passo che aveva raggiunto",
                                        "Goes on with a run stopped or failed, from the step it had reached"))
        self.resume_button.clicked.connect(lambda: self._emit_run(self.resume_requested))
        row.addWidget(self.resume_button)
        self.clean_button = QPushButton(t("Rimuovi i file di lavoro", "Remove the work files"))
        self.clean_button.clicked.connect(lambda: self._emit_run(self.clean_requested))
        self.remove_button = QPushButton(t("Elimina", "Remove"))
        self.remove_button.clicked.connect(lambda: self._emit_run(self.remove_requested))
        row.addWidget(self.clean_button)
        row.addWidget(self.remove_button)
        gl.addLayout(row)
        lay.addStretch(1)
        self._run_selected(-1)
        self.set_state("area", TODO)

    # ------------------------------------------------------------------ building
    def _group(self, key: str, lay) -> QGroupBox:
        g = QGroupBox()
        g.setObjectName(f"coronaStep_{key}")
        self.groups[key] = g
        lay.addWidget(g)
        self.set_state(key, TODO)
        return g

    @staticmethod
    def _spin(lo, hi, step, value, decimals) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(decimals)
        s.setValue(value)
        return s

    def set_state(self, key: str, state: str) -> None:
        self.states[key] = state
        it, en = self.TITLES[key]
        self.groups[key].setTitle(f"{state}  {t(it, en)}")

    # ------------------------------------------------------------------ 1. ASP
    def set_asp(self, line: str, tooltip: str, can_install: bool, ready: bool = False) -> None:
        self.asp_line.setText(line)
        self.asp_line.setToolTip(tooltip)
        self.install_button.setVisible(can_install)
        self.set_state("asp", DONE if ready else (TODO if can_install else PROBLEM))

    # ------------------------------------------------------------------ 2. scans
    def set_scans(self, scans: list[dict], pairs: list[dict]) -> None:
        self.scan_list.clear()
        for s in scans:
            text = f"{s['label']}  {s.get('system') or ''}  {s.get('camera') or ''}".strip()
            item = QListWidgetItem(text)
            item.setToolTip(f"{s['file']}: {s['width']} x {s['height']} px, " + t("angoli da ", "corners from ")
                            + str(s.get("corners_source")))
            self.scan_list.addItem(item)
        self.pair_box.blockSignals(True)
        self.pair_box.clear()
        for p in pairs:
            self.pair_box.addItem(f"{p['forward']} + {p['aft']}  ({p['overlap'] * 100:.0f}%)")
        self.pair_box.blockSignals(False)
        if pairs:
            self.pair_line.setText(t("Avanti + indietro, sovrapposizione al suolo tra parentesi",
                                     "Forward + aft, overlap on the ground in brackets"))
        else:
            self.pair_line.setText(t("Nessuna coppia: servono un fotogramma avanti (…F/DF) e uno indietro (…A/DA) "
                                     "della stessa missione che si sovrappongano", "No pair: a forward frame (…F/DF) "
                                     "and an aft one (…A/DA) of the same mission that overlap are needed")
                                   if scans else "")
        self.set_state("scans", DONE if pairs else TODO)
        self.pair_changed.emit(self.pair_box.currentIndex())

    def pair_index(self) -> int:
        return self.pair_box.currentIndex()

    # ------------------------------------------------------------------ 3. area
    def _area_edited(self, *_a) -> None:
        self._bounds = None
        self.area_changed.emit()

    def area_values(self) -> dict:
        v = {"width_km": self.width_km.value(), "height_km": self.height_km.value(), "lon": None, "lat": None}
        if self.centre_check.isChecked():
            v["lon"], v["lat"] = self.lon.value(), self.lat.value()
        if self._bounds is not None:
            v["bounds"], v["crs"] = self._bounds
        return v

    def set_centre(self, lon: float, lat: float) -> None:
        for w, value in ((self.lon, lon), (self.lat, lat)):
            w.blockSignals(True)
            w.setValue(value)
            w.blockSignals(False)
        self.centre_check.setChecked(True)
        self._area_edited()

    def set_bounds(self, bounds, crs: str) -> None:
        """A box drawn on the map (in ``crs``): it wins over the centre and the sides until they are edited."""
        self._bounds = (tuple(bounds), crs)
        for w, value in ((self.width_km, (bounds[2] - bounds[0]) / 1000.0),
                         (self.height_km, (bounds[3] - bounds[1]) / 1000.0)):
            w.blockSignals(True)
            w.setValue(max(w.minimum(), min(w.maximum(), value)))
            w.blockSignals(False)

    def set_area_check(self, problems, warnings, box=None) -> None:
        lines = list(problems) + list(warnings)
        if box is not None and not problems:
            lines.insert(0, t(f"{box.width / 1000:.1f} x {box.height / 1000:.1f} km in {box.crs}",
                              f"{box.width / 1000:.1f} x {box.height / 1000:.1f} km in {box.crs}"))
        self.area_line.setText("\n".join(lines))
        self.set_state("area", PROBLEM if problems else (DONE if box is not None else TODO))
        self.process_button.setEnabled(not problems)

    # ------------------------------------------------------------------ 4. reference
    def set_reference_file(self, path: str) -> None:
        self.ref_path.setText(path)
        self.ref_file.setChecked(True)

    def set_chunk_dem(self, has: bool) -> None:
        self.ref_chunk.setEnabled(has)
        if not has and self.ref_chunk.isChecked():
            self.ref_cop.setChecked(True)
        self.set_state("reference", DONE)

    def reference(self) -> dict:
        if self.ref_chunk.isChecked():
            return {"kind": "chunk", "datum": self.datum.currentData()}
        if self.ref_file.isChecked() and self.ref_path.text():
            return {"kind": "file", "path": self.ref_path.text(), "datum": self.datum.currentData()}
        return {"kind": "copernicus"}

    # ------------------------------------------------------------------ 5. process
    def distortion(self) -> bool:
        return self.distortion_check.isChecked()

    def date(self) -> str:
        return self.date_edit.text().strip()

    # ------------------------------------------------------------------ 6. products
    def set_runs(self, records: list[dict], lines: list[str]) -> None:
        current = self.current_run()
        self._records = list(records)
        self.runs_list.blockSignals(True)
        self.runs_list.clear()
        for r, line in zip(records, lines):
            item = QListWidgetItem(line)
            item.setData(Qt.ItemDataRole.UserRole, r["id"])
            self.runs_list.addItem(item)
        self.runs_list.blockSignals(False)
        ids = [r["id"] for r in records]
        self.runs_list.setCurrentRow(ids.index(current) if current in ids else len(ids) - 1)
        self._run_selected(self.runs_list.currentRow())
        done = any(r.get("status") == "done" for r in records)
        self.set_state("process", DONE if done else TODO)
        self.set_state("products", DONE if done else TODO)

    def current_run(self) -> str | None:
        item = self.runs_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _record(self) -> dict | None:
        rid = self.current_run()
        return next((r for r in self._records if r["id"] == rid), None)

    def _run_selected(self, _row) -> None:
        from . import project

        r = self._record()
        have = (r or {}).get("products") or {}
        for kind, b in self.product_buttons.items():
            b.setEnabled(kind in have)
        self.resume_button.setEnabled(bool(r and r.get("status") != "done"))
        self.clean_button.setEnabled(bool(r and r.get("status") == "done" and not r.get("work_removed")))
        self.remove_button.setEnabled(r is not None)
        self.run_note.setText(project.note(r, "it" if t("it", "en") == "it" else "en") if r and r.get("status") == "done"
                              else "")

    def _show(self, kind: str) -> None:
        rid = self.current_run()
        if rid:
            self.show_requested.emit(rid, kind)

    def _emit_run(self, signal) -> None:
        rid = self.current_run()
        if rid:
            signal.emit(rid)
