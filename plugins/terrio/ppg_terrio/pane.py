"""The *terrio* pane: the steps of the plugin that make products (elevation bands and contours, vectors burned into the
DEM, virtual point clouds, layers of the web) as buttons with what each one has made in the chunk, the products in a
table - shown on the 2D view, in QGIS, removed - beside the workspace, where they are listed too."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .texts import t

# (key, button, tip, kinds of product it makes)
STEPS = (
    ("contours", ("Curve e fasce...", "Contours and bands..."),
     ("Fasce altimetriche e curve di livello del DEM in un GeoPackage", "Elevation bands and contour lines of the DEM "
                                                                        "in a GeoPackage"), ("contours",)),
    ("burn", ("Vettori nel DEM...", "Vectors into the DEM..."),
     ("Linee di discontinuita', quote, aree scavate in una nuova versione del DEM",
      "Breaklines, spot heights, excavated areas into a new version of the DEM"), ("dem_version",)),
    ("vpc", ("Nuvola virtuale...", "Virtual point cloud..."),
     ("Piu' tasselli LAS/LAZ/COPC o piu' anni come una nuvola sola", "Several LAS/LAZ/COPC tiles or years as one "
                                                                     "cloud"), ("vpc",)),
    ("vector", ("Layer dal web...", "Layer from the web..."),
     ("GeoPackage, FlatGeobuf, GeoParquet o shapefile letti solo sul rilievo", "GeoPackage, FlatGeobuf, GeoParquet or "
                                                                               "shapefile read over the survey only"),
     ("vector",)),
)
COLS = (("Nome", "Name"), ("Tipo", "Kind"))  # the details and the date in the tooltip: the dock stays narrow


class TerrioPane(QWidget):
    step_requested = Signal(str)  # a key of STEPS, or "reference", "settings"
    show_requested = Signal(str)  # product id
    remove_requested = Signal(str)
    qgis_requested = Signal()

    def __init__(self, parent=None):
        try:
            from pyarchinit_photogrammetry.gui.flow_layout import FlowLayout
        except ImportError:  # an older program: one row
            FlowLayout = QHBoxLayout  # noqa: N806

        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        intro = QLabel(t("I passi di terrio che fanno prodotti del chunk: ogni passo dice che cosa ha gia' fatto. I "
                         "prodotti si vedono nella vista 2D, vanno in QGIS e sono anche nell'Area di lavoro.",
                         "The steps of terrio that make products of the chunk: each step says what it has made. The "
                         "products are shown on the 2D view, go into QGIS and are listed in the workspace too."))
        intro.setWordWrap(True)
        intro.setMinimumWidth(10)  # wraps in a narrow dock instead of widening it
        lay.addWidget(intro)
        holder = QWidget()
        bar = FlowLayout(holder)  # onto more lines in a narrow dock
        self.buttons = {}
        for key, label, tip, _kinds in STEPS:
            b = QPushButton(t(*label))
            b.setToolTip(t(*tip))
            b.clicked.connect(lambda _=False, k=key: self.step_requested.emit(k))
            bar.addWidget(b)
            self.buttons[key] = b
        for key, label in (("reference", ("Raster di riferimento...", "Reference raster...")),
                           ("settings", ("Impostazioni...", "Settings..."))):
            b = QPushButton(t(*label))
            b.clicked.connect(lambda _=False, k=key: self.step_requested.emit(k))
            bar.addWidget(b)
            self.buttons[key] = b
        lay.addWidget(holder)
        self.l_steps = QLabel("")
        self.l_steps.setWordWrap(True)
        self.l_steps.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.l_steps)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels([t(*c) for c in COLS])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self._emit(self.show_requested))
        lay.addWidget(self.table, 1)
        below = QWidget()
        row = FlowLayout(below)  # onto two lines in a narrow dock too
        self.b_show = QPushButton(t("Mostra", "Show"))
        self.b_show.setToolTip(t("Nella vista 2D (una versione del DEM: come raster)",
                                 "On the 2D view (a version of the DEM: as the raster)"))
        self.b_qgis = QPushButton("QGIS")
        self.b_qgis.setToolTip(t("Il progetto QGIS del programma, con i prodotti di terrio",
                                 "The QGIS project of the program, with the products of terrio"))
        self.b_remove = QPushButton(t("Rimuovi", "Remove"))
        for b in (self.b_show, self.b_qgis, self.b_remove):
            row.addWidget(b)
        lay.addWidget(below)
        self.b_show.clicked.connect(lambda: self._emit(self.show_requested))
        self.b_remove.clicked.connect(lambda: self._emit(self.remove_requested))
        self.b_qgis.clicked.connect(self.qgis_requested)
        self.entries: list[dict] = []
        self._busy = False
        self._selection_changed()

    def current_id(self) -> str | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def _emit(self, signal) -> None:
        pid = self.current_id()
        if pid:
            signal.emit(pid)

    def _selection_changed(self) -> None:
        chosen = self.current_id() is not None and not self._busy
        self.b_show.setEnabled(chosen)
        self.b_remove.setEnabled(chosen)
        self.b_qgis.setEnabled(bool(self.entries) and not self._busy)

    def set_busy(self, busy: bool) -> None:
        """No second step while one runs."""
        self._busy = bool(busy)
        for b in self.buttons.values():
            b.setEnabled(not self._busy)
        self._selection_changed()

    def set_products(self, entries: list[dict], chunk_label: str = "") -> None:
        """The products of the active chunk, and the state of every step."""
        from .products import describe, kind_label

        self.entries = list(entries)
        lines = []
        for key, label, _tip, kinds in STEPS:
            n = sum(1 for e in entries if e.get("kind") in kinds)
            state = (t("1 prodotto", "1 product") if n == 1 else t("{0} prodotti", "{0} products").format(n)) if n \
                else t("non ancora", "not yet")
            lines.append(f"{t(*label).rstrip('.')}: {state}")
        self.l_steps.setText((chunk_label + "\n" if chunk_label else "") + "\n".join(lines))
        keep = self.current_id()
        self.table.setRowCount(0)
        for e in self.entries:
            r = self.table.rowCount()
            self.table.insertRow(r)
            tip = f"{e.get('name', '')}\n{describe(e)}\n{str(e.get('created', '')).replace('T', ' ')}"
            for c, text in enumerate((e.get("name", ""), kind_label(e.get("kind", "")))):
                item = QTableWidgetItem(str(text))
                item.setToolTip(tip)
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, e["id"])
                self.table.setItem(r, c, item)
            if e["id"] == keep:
                self.table.selectRow(r)
        self._selection_changed()
