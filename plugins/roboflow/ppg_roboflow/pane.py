"""The Roboflow pane: which model or Workflow, on which server (where the tiles go, said under it), the API key for the
session, on which raster and where, the confidence, the resolution and the tiles; the runs of the active chunk (each a
layer of proposals on the 2D view) with what to make of them - units, classes of the dense cloud, a GeoPackage - and
the tiles to send back to Roboflow to be labelled."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFormLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from pyarchinit_photogrammetry.gui.flow_layout import FlowLayout

from .access import ENV_KEY, KEYS_URL, LOCAL, SERVERLESS, notice
from .texts import number, t

AREAS = (("all", ("Tutto il raster", "The whole raster")),
         ("polygon", ("Un poligono da disegnare", "A polygon to draw")),
         ("view", ("La parte visibile nella vista 2D", "The part shown in the 2D view")))
MODES = (("model", ("Modello (progetto/versione)", "Model (project/version)")),
         ("workflow", ("Workflow (workspace/workflow)", "Workflow (workspace/workflow)")))
SERVERS = ((SERVERLESS, ("Roboflow (serverless, in rete)", "Roboflow (serverless, online)")),
           (LOCAL, ("Server Inference su questo computer", "Inference server on this computer")))
TILES = (512, 640, 800, 1024)


class RoboflowPane(QWidget):
    find_requested = Signal(dict)
    visibility_changed = Signal(str, bool)
    zoom_requested = Signal(str)
    units_requested = Signal(str)
    classes_requested = Signal(str)
    export_requested = Signal(list)
    upload_requested = Signal(str)
    remove_requested = Signal(str)
    settings_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        intro = QLabel(t("Cerca nell'ortofoto, o in un altro raster del chunk, gli oggetti che un modello Roboflow "
                         "addestrato da te riconosce: ogni ricerca è un layer di proposte nella vista 2D, da "
                         "controllare e poi trasformare in US, in classi della nuvola densa o in un GeoPackage.",
                         "Look in the orthomosaic, or in another raster of the chunk, for the objects a Roboflow model "
                         "you trained knows: every run is a layer of proposals on the 2D view, to check and then turn "
                         "into units, classes of the dense cloud or a GeoPackage."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.form_holder = QWidget()
        form = QFormLayout(self.form_holder)
        form.setContentsMargins(0, 0, 0, 0)
        self.c_mode = QComboBox()
        for key, text in MODES:
            self.c_mode.addItem(t(*text), key)
        form.addRow(t("Cosa", "What"), self.c_mode)
        self.e_target = QLineEdit()
        form.addRow(t("Nome", "Name"), self.e_target)
        self.e_image_input = QLineEdit("image")
        self.e_image_input.setToolTip(t("L'input del Workflow che riceve l'immagine", "The input of the Workflow that "
                                        "takes the image"))
        self.l_image_input = QLabel(t("Input immagine", "Image input"))
        form.addRow(self.l_image_input, self.e_image_input)
        self.c_server = QComboBox()
        self.c_server.setEditable(True)
        for url, text in SERVERS:
            self.c_server.addItem(url, url)
            self.c_server.setItemData(self.c_server.count() - 1, t(*text), Qt.ItemDataRole.ToolTipRole)
        self.c_server.setToolTip(t("Il serverless di Roboflow, il server Inference su questo computer (Docker, porta "
                                   "9001), un dispositivo della rete locale o un deployment dedicato",
                                   "Roboflow's serverless, the Inference server on this computer (Docker, port 9001), "
                                   "a device of the local network or a dedicated deployment"))
        form.addRow(t("Server", "Server"), self.c_server)
        self.l_notice = QLabel("")
        self.l_notice.setWordWrap(True)
        self.l_notice.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(self.l_notice)
        self.e_key = QLineEdit()
        self.e_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.e_key.setPlaceholderText(t("API key (solo questa sessione; o {0})", "API key (this session only; or {0})")
                                      .format(ENV_KEY))
        self.e_key.setToolTip(t("La API key del workspace Roboflow. Il plugin non la salva nel progetto, nelle "
                                "impostazioni o nei log. Vuota: la variabile d'ambiente {0}.",
                                "The API key of the Roboflow workspace. The plugin does not save it in projects, "
                                "settings or logs. Empty: the environment variable {0}.").format(ENV_KEY))
        form.addRow(t("API key", "API key"), self.e_key)
        link = QLabel(f'<a href="{KEYS_URL}">{t("Dove trovare la API key", "Where to find the API key")}</a>')
        link.setOpenExternalLinks(True)
        form.addRow(link)
        self.e_classes = QLineEdit()
        self.e_classes.setPlaceholderText(t("tutte", "all"))
        self.e_classes.setToolTip(t("Solo queste classi del modello, separate da virgole", "Only these classes of the "
                                    "model, separated by commas"))
        form.addRow(t("Classi", "Classes"), self.e_classes)
        self.c_raster = QComboBox()
        form.addRow(t("Raster", "Raster"), self.c_raster)
        self.c_area = QComboBox()
        for key, text in AREAS:
            self.c_area.addItem(t(*text), key)
        form.addRow(t("Dove", "Where"), self.c_area)
        self.s_confidence = QDoubleSpinBox()
        self.s_confidence.setRange(0.05, 0.95)
        self.s_confidence.setSingleStep(0.05)
        self.s_confidence.setDecimals(2)
        self.s_confidence.setValue(0.40)
        self.s_confidence.setToolTip(t("La confidenza minima del modello: più alta, meno proposte e più sicure",
                                       "The least confidence of the model: higher, fewer and surer proposals"))
        form.addRow(t("Confidenza minima", "Least confidence"), self.s_confidence)
        self.s_resolution = QDoubleSpinBox()
        self.s_resolution.setRange(0.0, 1000.0)
        self.s_resolution.setDecimals(2)
        self.s_resolution.setSuffix(" cm/px")
        self.s_resolution.setSpecialValueText(t("automatica", "automatic"))
        self.s_resolution.setToolTip(t("Usa la risoluzione delle immagini con cui il modello è stato addestrato. "
                                       "Automatica: quella del raster, non più fine di 1 cm/px.",
                                       "Use the resolution of the images the model was trained on. Automatic: the "
                                       "raster's, not finer than 1 cm/px."))
        form.addRow(t("Risoluzione", "Resolution"), self.s_resolution)
        self.c_tile = QComboBox()
        for px in TILES:
            self.c_tile.addItem(f"{px} px", px)
        self.c_tile.setCurrentIndex(TILES.index(640))
        self.c_tile.setToolTip(t("Il lato dei tasselli inviati al modello (si sovrappongono di 128 px)",
                                 "The side of the tiles sent to the model (they overlap by 128 px)"))
        form.addRow(t("Tasselli", "Tiles"), self.c_tile)
        self.s_min = QDoubleSpinBox()
        self.s_max = QDoubleSpinBox()
        for s in (self.s_min, self.s_max):
            s.setRange(0.0, 1e6)
            s.setDecimals(3)
            s.setSpecialValueText(t("nessun limite", "no limit"))
        form.addRow(t("Area minima (m²)", "Smallest area (m²)"), self.s_min)
        form.addRow(t("Area massima (m²)", "Largest area (m²)"), self.s_max)
        lay.addWidget(self.form_holder)
        self.b_find = QPushButton(t("Trova", "Find"))
        self.b_find.clicked.connect(lambda: self.find_requested.emit(self.values()))
        lay.addWidget(self.b_find)
        lay.addWidget(QLabel(t("Ricerche del chunk attivo", "Runs of the active chunk")))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([t("Ricerca", "Run"), t("Oggetti", "Objects"), t("Classi", "Classes"),
                                              t("Data", "Date")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setToolTip(t("La casella mostra o nasconde il layer della ricerca; doppio clic: lo inquadra",
                                "The box shows or hides the layer of the run; double click: zooms to it"))
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._emit(self.zoom_requested, r))
        lay.addWidget(self.table, 1)
        holder = QWidget()
        bar = FlowLayout(holder)
        self.b_units = QPushButton(t("US...", "Units..."))
        self.b_units.setToolTip(t("Le proposte (tutte, o quelle selezionate nella vista) diventano US, con la classe e "
                                  "il punteggio; poi «Proponi US e rapporti» le numera",
                                  "The proposals (all, or those selected on the view) become units, with the class "
                                  "and the score; then 'Proponi US e rapporti' numbers them"))
        self.b_units.clicked.connect(lambda: self._emit(self.units_requested))
        self.b_classes = QPushButton(t("Classi della nuvola", "Classes of the cloud"))
        self.b_classes.setToolTip(t("I punti della nuvola densa dentro le proposte prendono la classe del modello",
                                    "The points of the dense cloud inside the proposals get the class of the model"))
        self.b_classes.clicked.connect(lambda: self._emit(self.classes_requested))
        self.b_export = QPushButton(t("GeoPackage...", "GeoPackage..."))
        self.b_export.setToolTip(t("Le ricerche selezionate (tutte, se nessuna) in un GeoPackage, un layer ciascuna",
                                   "The runs selected (all, when none) into a GeoPackage, a layer each"))
        self.b_export.clicked.connect(lambda: self.export_requested.emit(self.selected_runs()))
        self.b_upload = QPushButton(t("Invia a Roboflow...", "Send to Roboflow..."))
        self.b_upload.setToolTip(t("I tasselli dove il modello è incerto (o tutti) in un progetto Roboflow, da "
                                   "etichettare là e addestrare una nuova versione del modello",
                                   "The tiles where the model is unsure (or all) into a Roboflow project, to label "
                                   "there and train a new version of the model"))
        self.b_upload.clicked.connect(lambda: self._emit(self.upload_requested))
        self.b_zoom = QPushButton(t("Inquadra", "Zoom to"))
        self.b_zoom.clicked.connect(lambda: self._emit(self.zoom_requested))
        self.b_remove = QPushButton(t("Rimuovi", "Remove"))
        self.b_remove.setToolTip(t("La ricerca, il suo layer e i suoi file; le US già fatte restano",
                                   "The run, its layer and its files; the units already made stay"))
        self.b_remove.clicked.connect(lambda: self._emit(self.remove_requested))
        for b in (self.b_units, self.b_classes, self.b_export, self.b_upload, self.b_zoom, self.b_remove):
            bar.addWidget(b)
        lay.addWidget(holder)
        self.l_last = QLabel("")
        self.l_last.setWordWrap(True)
        lay.addWidget(self.l_last)
        self._ids: list[str] = []
        self._filling = False
        self._holders = (self.form_holder, holder)
        self.c_mode.currentIndexChanged.connect(self._mode_changed)
        self.c_server.currentTextChanged.connect(self._server_changed)
        for w in (self.c_mode, self.c_tile, self.c_area):
            w.currentIndexChanged.connect(lambda _i: self.settings_changed.emit())
        for w in (self.e_target, self.e_image_input, self.e_classes):
            w.editingFinished.connect(self.settings_changed)
        for s in (self.s_confidence, self.s_resolution, self.s_min, self.s_max):
            s.editingFinished.connect(self.settings_changed)
        self._mode_changed()
        self._server_changed()
        self._selection_changed()

    # ------------------------------------------------------------------ what to ask
    def mode(self) -> str:
        return self.c_mode.currentData() or "model"

    def server(self) -> str:
        return " ".join(self.c_server.currentText().split()).rstrip("/") or SERVERLESS

    def session_key(self) -> str | None:
        """The key typed for this session: deliberately kept apart from :meth:`values`, the settings and the runs."""
        return self.e_key.text().strip() or None

    def _mode_changed(self) -> None:
        workflow = self.mode() == "workflow"
        self.e_target.setPlaceholderText(t("mio-workspace/cocci", "my-workspace/sherds") if workflow
                                         else t("cocci/3", "sherds/3"))
        self.e_image_input.setVisible(workflow)
        self.l_image_input.setVisible(workflow)
        self.settings_changed.emit()

    def _server_changed(self, *_a) -> None:
        self.l_notice.setText(notice(self.server()))
        self.settings_changed.emit()

    def values(self) -> dict:
        """What the user asked - never the key: ``mode``, ``target``, ``image_input``, ``server``, ``classes`` (a list,
        empty: all), ``raster``, ``area``, ``threshold``, ``resolution`` (m/px, None: automatic), ``tile``,
        ``min_area``, ``max_area``."""
        cm = self.s_resolution.value()
        classes = [c.strip() for c in self.e_classes.text().split(",") if c.strip()]
        return {"mode": self.mode(), "target": self.e_target.text().strip().strip("/"),
                "image_input": self.e_image_input.text().strip() or "image", "server": self.server(),
                "classes": classes, "raster": self.c_raster.currentData(), "area": self.c_area.currentData(),
                "threshold": round(self.s_confidence.value(), 3), "resolution": cm / 100.0 if cm > 0 else None,
                "tile": int(self.c_tile.currentData()), "min_area": self.s_min.value(), "max_area": self.s_max.value()}

    def settings(self) -> dict:
        """What is kept between sessions (no key, no raster)."""
        v = self.values()
        return {k: v[k] for k in ("mode", "target", "image_input", "server", "classes", "area", "threshold",
                                  "resolution", "tile", "min_area", "max_area")}

    def load_settings(self, s: dict) -> None:
        widgets = (self.c_mode, self.c_server, self.c_area, self.c_tile, self.e_target, self.e_image_input,
                   self.e_classes, self.s_confidence, self.s_resolution, self.s_min, self.s_max)
        for w in widgets:
            w.blockSignals(True)
        try:
            for combo, key in ((self.c_mode, "mode"), (self.c_area, "area"), (self.c_tile, "tile")):
                k = combo.findData(s.get(key))
                if k >= 0:
                    combo.setCurrentIndex(k)
            if s.get("server"):
                self.c_server.setCurrentText(str(s["server"]))
            self.e_target.setText(str(s.get("target") or ""))
            self.e_image_input.setText(str(s.get("image_input") or "image"))
            self.e_classes.setText(", ".join(s.get("classes") or []))
            if s.get("threshold"):
                self.s_confidence.setValue(float(s["threshold"]))
            self.s_resolution.setValue(float(s["resolution"]) * 100 if s.get("resolution") else 0.0)
            self.s_min.setValue(float(s.get("min_area") or 0.0))
            self.s_max.setValue(float(s.get("max_area") or 0.0))
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._mode_changed()
        self._server_changed()

    def set_rasters(self, rasters: list[tuple[str, str]]) -> None:
        """The rasters of the chunk, ``(name, label)``: the one chosen stays when it is still there."""
        current = self.c_raster.currentData()
        self.c_raster.blockSignals(True)
        self.c_raster.clear()
        for name, label in rasters:
            self.c_raster.addItem(label, name)
        k = self.c_raster.findData(current)
        self.c_raster.setCurrentIndex(k if k >= 0 else 0)
        self.c_raster.blockSignals(False)
        self.b_find.setEnabled(bool(rasters) and self.form_holder.isEnabled())

    # ------------------------------------------------------------------ the runs
    def set_runs(self, runs: list[dict]) -> None:
        selected = set(self.selected_runs())
        self._filling = True
        self.table.setRowCount(0)
        self._ids = []
        for run in runs:
            r = self.table.rowCount()
            self.table.insertRow(r)
            first = QTableWidgetItem(run.get("name", "?"))
            first.setFlags(first.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            first.setCheckState(Qt.CheckState.Checked if run.get("visible", True) else Qt.CheckState.Unchecked)
            first.setToolTip(f"{run.get('target', '')} · {run.get('server', '')}")
            self.table.setItem(r, 0, first)
            self.table.setItem(r, 1, QTableWidgetItem(number(int(run.get("count", 0)))))
            classes = ", ".join(f"{lab} {c}" for lab, c in (run.get("classes") or {}).items())
            self.table.setItem(r, 2, QTableWidgetItem(classes))
            self.table.setItem(r, 3, QTableWidgetItem(str(run.get("time", "")).replace("T", " ")[:16]))
            self._ids.append(run["id"])
            if run["id"] in selected:
                self.table.selectRow(r)
        self._filling = False
        self._selection_changed()

    def selected_runs(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self._ids[r] for r in rows if r < len(self._ids)]

    def current_run(self) -> str | None:
        r = self.table.currentRow()
        chosen = self.selected_runs()
        if 0 <= r < len(self._ids) and self._ids[r] in chosen:
            return self._ids[r]
        return chosen[0] if chosen else None

    def select_run(self, run_id: str) -> None:
        if run_id in self._ids:
            self.table.selectRow(self._ids.index(run_id))

    def _emit(self, signal, row: int | None = None) -> None:
        run_id = self._ids[row] if row is not None and 0 <= row < len(self._ids) else self.current_run()
        if run_id is not None:
            signal.emit(run_id)

    def _item_changed(self, item) -> None:
        if self._filling or item.column() != 0 or item.row() >= len(self._ids):
            return
        self.visibility_changed.emit(self._ids[item.row()], item.checkState() == Qt.CheckState.Checked)

    def _selection_changed(self) -> None:
        one = self.current_run() is not None
        for b in (self.b_units, self.b_classes, self.b_upload, self.b_zoom, self.b_remove):
            b.setEnabled(one)
        self.b_export.setEnabled(bool(self._ids))

    def set_busy(self, busy: bool) -> None:
        """While a step of the program runs, the buttons wait (one step at a time)."""
        for h in self._holders:
            h.setEnabled(not busy)
        self.b_find.setEnabled(not busy and self.c_raster.count() > 0)

    def set_last(self, text: str) -> None:
        self.l_last.setText(text)
