"""The window of the steps of 0.4.0: the *terrio* pane, the dialogs of its steps (bands and contours, vectors into the
DEM, virtual point clouds, layers of the web), the products in the workspace, on the 2D view and in QGIS.

:class:`StepsMixin` is a part of :class:`ppg_terrio.TerrioPlugin`: it uses its ``context``, ``_chunk``, ``_ready``,
``_run`` and ``_info``.
"""
from __future__ import annotations

from pathlib import Path

from .texts import num, t

VIEW_FEATURES = 5000  # features drawn on the 2D view at most, a layer
BAND_RAMP = ("#2b83ba", "#80bfab", "#c7e8ad", "#ffffbf", "#fdc980", "#f07c4a", "#d7191c")


def _gui_running() -> bool:
    """A QApplication runs: a pane can be made (a window of the tests without one gets none)."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return False
    return QApplication.instance() is not None


def _split(text: str) -> list[str]:
    return [p.strip() for p in str(text or "").replace("\n", ";").split(";") if p.strip()]


class StepsMixin:
    pane = None
    _shown: dict | None = None  # product id -> view layer names drawn (polygons and dots go with a raster reload)

    # ------------------------------------------------------------------ pane, workspace, QGIS
    def _install_steps(self, context) -> None:
        from . import products

        self._shown = {}
        window = context.window
        if window is None:
            return
        if hasattr(context, "add_pane") and _gui_running():
            from .pane import TerrioPane

            self.pane = TerrioPane()
            context.add_pane(self.pane, "terrio", "plugin", area="right")
            p = self.pane
            p.step_requested.connect(self.step)
            p.show_requested.connect(self.show_product)
            p.remove_requested.connect(self.remove_product)
            p.qgis_requested.connect(self.open_qgis)
            runner = getattr(window, "runner", None)
            if runner is not None and hasattr(runner, "busy_changed"):  # no second step while one runs
                runner.busy_changed.connect(p.set_busy)
                context.contributions.connections.append((runner.busy_changed, p.set_busy))
            context.add_action(t("Pannello terrio", "terrio pane"), lambda: context.show_pane(self.pane),
                               tip=t("I passi che fanno prodotti e i prodotti del chunk",
                                     "The steps that make products and the products of the chunk"))
        if hasattr(context, "on_refresh"):
            context.on_refresh(self.refresh_pane)
        if hasattr(context, "add_tree_items"):
            context.add_tree_items(self._tree_items)
        if hasattr(context, "on_raster_loaded"):
            context.on_raster_loaded(self._redraw)
        window.qgis_providers = list(getattr(window, "qgis_providers", [])) + [self._qgis_entries]
        self.refresh_pane()
        del products

    def deactivate(self) -> None:
        window = self.context.window if self.context else None
        if window is not None:
            window.qgis_providers = [q for q in getattr(window, "qgis_providers", []) if q != self._qgis_entries]
        self.pane = None

    def _qgis_entries(self):
        from . import products

        chunk = self._chunk()
        return products.qgis_entries(chunk) if chunk is not None else ([], [])

    def refresh_pane(self) -> None:
        from . import products

        chunk = self._chunk()
        if self.pane is not None:
            self.pane.set_products(products.products(chunk) if chunk is not None else [],
                                   chunk.label if chunk is not None else "")

    def _changed(self) -> None:
        """After a step: the pane, the workspace and the title of the window (changes to save)."""
        self.refresh_pane()
        if hasattr(self.context, "refresh_tree"):
            self.context.refresh_tree()
        if hasattr(self.context, "mark_modified"):
            self.context.mark_modified()

    def _tree_items(self, chunk) -> list:
        from . import products

        entries = products.products(chunk)
        if not entries:
            return []
        children = []
        for e in entries:
            pid = e["id"]
            children.append({
                "label": e["name"], "icon": "contours" if e["kind"] == "contours" else "plugin",
                "tooltip": f"{products.kind_label(e['kind'])}: {products.describe(e)}",
                "activate": lambda pid=pid: self.show_product(pid),
                "actions": [(t("Mostra nella vista 2D", "Show on the 2D view"), lambda pid=pid: self.show_product(pid)),
                            (t("Apri in QGIS", "Open in QGIS"), self.open_qgis),
                            (t("Rimuovi...", "Remove..."), lambda pid=pid: self.remove_product(pid))]})
        return [{"label": "terrio", "icon": "plugin", "children": children, "expanded": True,
                 "tooltip": t("I prodotti del plugin terrio", "The products of the terrio plugin")}]

    def open_qgis(self) -> None:
        window = self.context.window
        if window is not None and hasattr(window, "open_in_qgis"):
            window.open_in_qgis()

    def step(self, key: str) -> None:
        {"contours": self.contours_dialog, "burn": self.burn_dialog, "vpc": self.vpc_dialog,
         "vector": self.web_layer_dialog, "reference": self.reference_dialog,
         "settings": self.settings_dialog}[key]()

    # ------------------------------------------------------------------ products on the 2D view
    def show_product(self, pid: str) -> None:
        from . import products

        chunk = self._chunk()
        if chunk is None:
            return
        try:
            e = products.get(chunk, pid)
        except KeyError:
            self.refresh_pane()
            return
        path = products.path(chunk, e)
        if path is None or not path.exists():
            self._info(t("Il file del prodotto non c'e' piu'.", "The file of the product is gone."), "warning")
            return
        if e["kind"] == "dem_version":
            if hasattr(self.context, "show_raster"):
                self.context.show_raster("dem", path=path)
            return
        if e["kind"] == "vpc":
            self._info(t("{0}: {1}. La nuvola e' nel chunk in cui e' stata importata (dimensione tile: Valori dei punti "
                         "nella vista 3D).",
                         "{0}: {1}. The cloud is in the chunk it was imported into (dimension tile: Values of the "
                         "points in the 3D view).").format(e["name"], products.describe(e)))
            return
        self._draw(chunk, e, path)
        window = self.context.window
        if hasattr(window, "show_view"):  # the 2D tab when asked for, never on a reload of its raster
            window.show_view(window.ortho_view)

    def _forget(self, names) -> None:
        """The layers ``names`` taken off the 2D view and out of the window's line layers."""
        window = self.context.window
        view = getattr(window, "ortho_view", None)
        for name in names:
            if view is not None and name in getattr(view, "layers", {}):
                view.remove_layer(name)
            lines = getattr(window, "line_layers", None)
            if lines is not None:
                lines.pop(name, None)

    def _draw(self, chunk, e: dict, path: Path) -> None:
        """The layers of a GeoPackage of the plugin on the 2D view: lines kept across reloads of the raster (the
        window's own line layers), polygons and points drawn again after one (:meth:`_redraw`)."""
        import json

        import numpy as np

        from . import environment

        window = self.context.window
        view = getattr(window, "ortho_view", None)
        if view is None or getattr(view, "tr", None) is None:
            self._info(t("Mostra prima l'ortofoto o il DEM nella vista 2D.",
                         "Show the orthomosaic or the DEM on the 2D view first."), "warning")
            return
        terrio = environment.load()
        names = []
        data = {lay.name: lay for lay in terrio.open_vector(str(path)).layers}
        for meta in e.get("layers") or []:
            layer = data.get(meta["table"])
            if layer is None:
                continue
            name = f"terrio: {e['name']} - {meta.get('label') or meta['table']}"[:80]
            if name in getattr(view, "layers", {}):
                view.remove_layer(name)
            lines = getattr(window, "line_layers", None)
            if lines is not None and name in lines:
                lines.pop(name, None)
            gj = layer.to_geojson()
            gj = json.loads(gj) if isinstance(gj, (str, bytes)) else gj
            features = gj.get("features", [])[:VIEW_FEATURES]
            values = [f["properties"].get("quota_min") for f in features if f.get("properties")]
            values = [v for v in values if v is not None]
            lo, hi = (min(values), max(values)) if values else (0.0, 1.0)
            batch = view.batch() if hasattr(view, "batch") else None
            if batch is not None:
                batch.__enter__()
            try:
                for f in features:
                    g, props = f.get("geometry") or {}, dict(f.get("properties") or {})
                    kind, coords = g.get("type", ""), g.get("coordinates") or []
                    label = ""
                    if "quota" in props and props["quota"] is not None:
                        label = f"{float(props['quota']):.2f}"
                    if kind in ("LineString", "MultiLineString"):
                        for part in ([coords] if kind == "LineString" else coords):
                            if len(part) >= 2 and hasattr(window, "_add_line_feature"):
                                window._add_line_feature(name, np.asarray(part, float), "#8d5524", "", props, width=1.2)
                    elif kind in ("Polygon", "MultiPolygon"):
                        colour = "#c2a35a"
                        if props.get("quota_min") is not None and hi > lo:
                            k = int((float(props["quota_min"]) - lo) / (hi - lo) * (len(BAND_RAMP) - 1) + 0.5)
                            colour = BAND_RAMP[max(0, min(len(BAND_RAMP) - 1, k))]
                        for poly in ([coords] if kind == "Polygon" else coords):
                            if poly and len(poly[0]) >= 3:
                                view.add_polygon([tuple(p[:2]) for p in poly[0]], label=label, color=colour,
                                                 fill_alpha=90, layer=name, attrs=props)
                    elif kind in ("Point", "MultiPoint") and hasattr(view, "add_dots"):
                        pts = [coords] if kind == "Point" else coords
                        view.add_dots(np.asarray([p[:2] for p in pts], float), "#1f78b4", layer=name, attrs=props)
            finally:
                if batch is not None:
                    batch.__exit__(None, None, None)
            names.append(name)
        self._shown[e["id"]] = names

    def _redraw(self) -> None:
        from . import products

        chunk = self._chunk()
        if chunk is None or not self._shown:
            return
        for pid in list(self._shown):
            try:
                e = products.get(chunk, pid)
            except KeyError:  # a product of another chunk (or removed): its drawings go with it
                self._forget(self._shown.pop(pid, []))
                continue
            path = products.path(chunk, e)
            if path is None or not path.exists():
                self._forget(self._shown.pop(pid, []))
                continue
            try:
                self._draw(chunk, e, path)
            except Exception:  # noqa: BLE001 - a layer that cannot be drawn again is left out of the view
                self._forget(self._shown.pop(pid, []))

    def remove_product(self, pid: str) -> None:
        from pyarchinit_photogrammetry.gui import dialogs

        from . import products

        chunk = self._chunk()
        if chunk is None:
            return
        try:
            e = products.get(chunk, pid)
        except KeyError:
            self.refresh_pane()
            return
        what = t("e la sua versione del DEM", "and its version of the DEM") if e["kind"] == "dem_version" else \
            t("e il suo file", "and its file")
        if dialogs.choice(self.context.window, "question", self.title,
                          t("Rimuovere \"{0}\" {1}?", "Remove \"{0}\" {1}?").format(e["name"], what),
                          [t("Rimuovi", "Remove")], cancel=t("Annulla", "Cancel")) != 0:
            return
        self._forget((self._shown or {}).pop(pid, []))
        products.remove(chunk, pid)
        self._changed()

    # ------------------------------------------------------------------ the dialogs of the steps
    def _dem_chunk(self, feature: str, minimum):
        from . import surfaces

        chunk = self._chunk()
        if self.context.window is None or chunk is None or not self._ready(minimum, feature):
            return None, []
        dems = surfaces.dem_choices(chunk)
        if not dems:
            self._info(t("Il chunk non ha un DEM.", "The chunk has no DEM."), "warning")
            return None, []
        return chunk, dems

    def contours_dialog(self) -> None:
        from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

        from . import surfaces

        chunk, dems = self._dem_chunk(t("Le fasce altimetriche", "The elevation bands"), surfaces.CONTOURS_SINCE)
        if chunk is None:
            return
        s = self.context.settings
        suggested = float(s.get("contours_interval", 0.0))
        if not suggested:
            try:
                from pyarchinit_photogrammetry.archaeo import terrain

                suggested = float(terrain.suggest_interval(chunk.dem_path, 20)) if chunk.dem_path else 1.0
            except Exception:  # noqa: BLE001 - only a default
                suggested = 1.0
        v = ParamDialog.ask(self.context.window, t("Curve e fasce altimetriche (terrio)",
                                                   "Contours and elevation bands (terrio)"), [
            Field("dem", t("DEM", "DEM"), dems[0][0], choices=dems),
            Field("interval", t("Equidistanza (m)", "Interval (m)"), suggested, minimum=0.001, maximum=10000.0,
                  decimals=3),
            Field("base", t("Quota di partenza (m)", "Base height (m)"), float(s.get("contours_base", 0.0)),
                  minimum=-100000.0, maximum=100000.0, decimals=3),
            Field("bands", t("Fasce altimetriche (poligoni fra due livelli)", "Elevation bands (polygons between two "
                                                                               "levels)"),
                  bool(s.get("contours_bands", True))),
            Field("lines", t("Anche le curve di livello", "The contour lines too"), bool(s.get("contours_lines", True))),
            Field("name", t("Nome (vuoto = dall'equidistanza)", "Name (empty: from the interval)"), "", kind="text"),
        ], intro=t("terrio legge il DEM a strisce, senza tenerlo tutto in memoria: anche DEM troppo grandi per le Curve "
                   "di livello del programma. Le fasce (quota_min, quota_max) e le curve (quota) vanno in un "
                   "GeoPackage del chunk: nella vista 2D, in QGIS, nel pannello terrio.",
                   "terrio reads the DEM in strips, without holding it whole in memory: DEMs too large for the "
                   "program's Contour lines too. The bands (quota_min, quota_max) and the lines (quota) go into a "
                   "GeoPackage of the chunk: on the 2D view, in QGIS, in the terrio pane."))
        if v is None:
            return
        if not (v["bands"] or v["lines"]):
            self._info(t("Scegli le fasce, le curve o entrambe.", "Choose the bands, the lines or both."), "warning")
            return
        s.update({"contours_interval": v["interval"], "contours_base": v["base"], "contours_bands": v["bands"],
                  "contours_lines": v["lines"]})
        self.context.save_settings()

        def job(progress):
            return surfaces.contours(chunk, v["interval"], base=v["base"], dem=v["dem"], bands=v["bands"],
                                     lines=v["lines"], name=v["name"].strip() or None, progress=progress)

        def done(entry):
            self._changed()
            self.show_product(entry["id"])

        self._run(t("Curve e fasce altimetriche", "Contours and elevation bands"), job, done)

    def burn_dialog(self) -> None:
        from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

        from . import surfaces
        from .vectors import VECTOR_FILTER

        chunk, dems = self._dem_chunk(t("I vettori nel DEM", "Vectors into the DEM"), surfaces.BURN_SINCE)
        if chunk is None:
            return
        s = self.context.settings
        v = ParamDialog.ask(self.context.window, t("Vettori nel DEM (terrio)", "Vectors into the DEM (terrio)"), [
            Field("dem", t("DEM da copiare", "DEM to copy"), dems[0][0], choices=dems),
            Field("file", t("Layer vettoriale", "Vector layer"), s.get("burn_file", ""), kind="file_open",
                  filter=VECTOR_FILTER),
            Field("url", t("Oppure URL", "Or URL"), "", kind="text"),
            Field("layers", t("Solo i layer (separati da ;)", "Only the layers (separated by ;)"), "", kind="text"),
            Field("what", t("Che cosa bruciare", "What to burn"), s.get("burn_what", "attribute"),
                  choices=[("attribute", t("i valori di un attributo (sotto)", "the values of an attribute (below)")),
                           ("value", t("un valore costante (sotto)", "a constant value (below)"))]),
            Field("attribute", t("Attributo (es. quota, prof)", "Attribute (e.g. quota, prof)"),
                  s.get("burn_attribute", "quota"), kind="text"),
            Field("value", t("Valore (m)", "Value (m)"), float(s.get("burn_value", 0.0)), minimum=-100000.0,
                  maximum=100000.0, decimals=3),
            Field("add", t("Sommare alle quote del DEM (es. profondita' di scavo, negativa)",
                           "Add to the heights of the DEM (e.g. depth of an excavation, negative)"),
                  bool(s.get("burn_add", False)),
                  tip=t("Altrimenti il valore prende il posto della quota (linee di discontinuita', punti quotati)",
                        "Else the value takes the place of the height (breaklines, spot heights)")),
            Field("where", t("Solo gli oggetti con (SQL, es. tipo = 'scavo')", "Only the features with (SQL, e.g. "
                                                                               "tipo = 'scavo')"), "", kind="text"),
            Field("all_touched", t("Tutte le celle toccate (non solo quelle col centro dentro)",
                                   "Every cell touched (not only those whose centre is inside)"), False),
            Field("name", t("Nome della versione (vuoto = dal layer)", "Name of the version (empty: from the layer)"),
                  "", kind="text"),
            Field("activate", t("Farne il DEM attivo", "Make it the active DEM"), False),
        ], intro=t("Le geometrie entrano in una copia del DEM, una nuova versione (menu Versioni): il DEM attivo non "
                   "cambia. Un layer in un altro sistema viene portato in quello del chunk. Le celle senza dato restano "
                   "senza dato.",
                   "The geometries go into a copy of the DEM, a new version (Versions menu): the active DEM does not "
                   "change. A layer in another system is brought into the chunk's. Cells without data stay without."))
        if v is None:
            return
        source = (v["url"] or "").strip() or v["file"]
        if not source:
            self._info(t("Scegli un file o un URL.", "Choose a file or a URL."), "warning")
            return
        if v["what"] == "attribute" and not v["attribute"].strip():
            self._info(t("Scrivi l'attributo.", "Write the attribute."), "warning")
            return
        s.update({"burn_file": v["file"], "burn_what": v["what"], "burn_attribute": v["attribute"],
                  "burn_value": v["value"], "burn_add": v["add"]})
        self.context.save_settings()

        def job(progress):
            return surfaces.burn(chunk, source, attribute=v["attribute"].strip() if v["what"] == "attribute" else None,
                                 value=v["value"] if v["what"] == "value" else None, add=v["add"],
                                 where=v["where"].strip() or None, layers=_split(v["layers"]) or None,
                                 all_touched=v["all_touched"], dem=v["dem"], name=v["name"].strip() or None,
                                 activate=v["activate"], progress=progress)

        def done(out):
            self._changed()
            self._info(t("Versione \"{0}\": {1} celle cambiate.", "Version \"{0}\": {1} cells changed.")
                       .format(out["name"], num(out["cells"])), "info" if out["cells"] else "warning")

        self._run(t("Vettori nel DEM", "Vectors into the DEM"), job, done)

    def vpc_dialog(self) -> None:
        from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

        from . import vpc

        window = self.context.window
        doc = self.context.app.document
        if window is None or doc is None or not self._ready(vpc.SINCE, vpc._feature()):
            return
        s = self.context.settings
        active = doc.chunk
        v = ParamDialog.ask(window, t("Nuvola virtuale (terrio)", "Virtual point cloud (terrio)"), [
            Field("folder", t("Cartella dei tasselli (LAS, LAZ)", "Folder of the tiles (LAS, LAZ)"),
                  s.get("vpc_folder", ""), kind="dir"),
            Field("files", t("Oppure file o cartelle (separati da ;), anche di anni diversi, o un .vpc",
                             "Or files or folders (separated by ;), also of different years, or a .vpc"), "",
                  kind="text"),
            Field("label", t("Nome del nuovo chunk (vuoto = dalla cartella)", "Name of the new chunk (empty: from the "
                                                                              "folder)"), "", kind="text"),
            Field("area", t("Area", "Area"), "all",
                  choices=[("all", t("tutti i tasselli", "all the tiles")),
                           ("survey", t("solo sul rilievo del chunk attivo (piu' 20 m)",
                                        "only over the survey of the active chunk (plus 20 m)"))]),
            Field("max_points", t("Punti al massimo (0 = tutti)", "Points at most (0: all)"),
                  int(s.get("vpc_max_points", 0)), maximum=2_000_000_000),
            Field("classes", t("Solo le classi (es. 2,6; vuoto = tutte)", "Only these classes (e.g. 2,6; empty: all)"),
                  "", kind="text"),
        ], intro=t("terrio fa l'indice dei tasselli (un .vpc, come QGIS e PDAL) e il plugin li apre come una nuvola "
                   "sola in un nuovo chunk, leggendo solo quelli sull'area. Ogni punto tiene il numero del suo "
                   "tassello (dimensione tile): con piu' anni, Valori dei punti nella vista 3D li mostra separati. "
                   "I tasselli devono essere nello stesso sistema di riferimento.",
                   "terrio indexes the tiles (a .vpc, as QGIS and PDAL make) and the plugin opens them as one cloud in "
                   "a new chunk, reading only those over the area. Every point keeps the number of its tile "
                   "(dimension tile): with several years, Values of the points in the 3D view shows them apart. The "
                   "tiles must be in one reference system."))
        if v is None:
            return
        sources = _split(v["files"]) or ([v["folder"]] if v["folder"] else [])
        if not sources:
            self._info(t("Scegli una cartella o dei file.", "Choose a folder or some files."), "warning")
            return
        if v["area"] == "survey" and active is None:
            self._info(t("Nessun chunk attivo.", "No active chunk."), "warning")
            return
        s.update({"vpc_folder": v["folder"], "vpc_max_points": v["max_points"]})
        self.context.save_settings()
        classes = [int(c) for c in v["classes"].replace(";", ",").split(",") if c.strip()] or None
        label = v["label"].strip() or Path(sources[0]).stem or "vpc"
        work = Path(self.context.data_dir) / "vpc"  # the index of the tiles made on the way, in a folder of its own

        def job(progress):
            return import_tiles(doc, sources, work, label=label, survey=active if v["area"] == "survey" else None,
                                max_points=v["max_points"] or None, classes=classes, progress=progress)

        def done(chunk):
            if hasattr(self.context, "activate_chunk"):
                self.context.activate_chunk(chunk)
            self._changed()
            info = chunk.meta.get("terrio_import") or {}
            self._info(t("{0} punti da {1} tasselli in {2}.", "{0} points from {1} tiles in {2}.")
                       .format(num(info.get("points", 0)), len(info.get("tiles") or []), chunk.label))

        self._run(t("Nuvola virtuale", "Virtual point cloud"), job, done)

    def web_layer_dialog(self) -> None:
        from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

        from . import vectors

        chunk = self._chunk()
        if self.context.window is None or chunk is None or not self._ready(vectors.SINCE, t(
                "I layer vettoriali dal web", "Vector layers from the web")):
            return
        s = self.context.settings
        v = ParamDialog.ask(self.context.window, t("Layer vettoriale dal web (terrio)", "Vector layer from the web "
                                                                                         "(terrio)"), [
            Field("url", t("URL (https, s3, gs, az)", "URL (https, s3, gs, az)"), s.get("vector_url", ""), kind="text",
                  tip=t("GeoPackage, FlatGeobuf con indice, GeoParquet, shapefile con .qix: solo la parte sul rilievo "
                        "viaggia in rete",
                        "GeoPackage, FlatGeobuf with an index, GeoParquet, shapefile with a .qix: only the part over "
                        "the survey travels on the network")),
            Field("file", t("Oppure un file", "Or a file"), "", kind="file_open", filter=vectors.VECTOR_FILTER),
            Field("layers", t("Solo i layer (separati da ;)", "Only the layers (separated by ;)"), "", kind="text"),
            Field("margin", t("Margine intorno al rilievo (m)", "Margin around the survey (m)"),
                  float(s.get("vector_margin", 20.0)), minimum=0.0, maximum=100000.0, decimals=1),
            Field("name", t("Nome (vuoto = dal file)", "Name (empty: from the file)"), "", kind="text"),
        ], intro=t("Un GeoPackage, un GeoParquet, un FlatGeobuf con il suo indice o uno shapefile con il suo .qix "
                   "vengono letti solo sul rilievo (con richieste a intervalli: un layer nazionale non viene scaricato "
                   "intero); gli altri file del web (GeoJSON, file senza indice) si scaricano interi, una volta, e "
                   "sopra i {0} MB la finestra chiede prima. Il layer viene portato nel sistema del chunk e tenuto in "
                   "un GeoPackage del chunk: nella vista 2D, in QGIS, nel pannello terrio. La rete di PROJ resta come "
                   "l'ha impostata il programma.",
                   "A GeoPackage, a GeoParquet, a FlatGeobuf with its index or a shapefile with its .qix is read over "
                   "the survey only (by range requests: a national layer is not downloaded whole); other files on the "
                   "web (GeoJSON, files without an index) are downloaded whole, once, and above {0} MB the window "
                   "asks first. The layer is brought into the chunk's system and kept in a GeoPackage of the chunk: on "
                   "the 2D view, in QGIS, in the terrio pane. PROJ's network stays as the program set it.")
                 .format(vectors.WHOLE_LIMIT // 2 ** 20))
        if v is None:
            return
        source = (v["url"] or "").strip() or v["file"]
        if not source:
            self._info(t("Scegli un URL o un file.", "Choose a URL or a file."), "warning")
            return
        s.update({"vector_url": v["url"].strip(), "vector_margin": v["margin"]})
        self.context.save_settings()
        allow = False
        try:
            whole = vectors.whole_download(source)
        except Exception:  # noqa: BLE001 - the server does not answer: the step says why
            whole = None
        if whole is not None and (whole < 0 or whole > vectors.WHOLE_LIMIT):
            from pyarchinit_photogrammetry.gui import dialogs

            if dialogs.choice(self.context.window, "question", self.title, str(vectors.TooLarge(source, whole)) + " " +
                              t("Scaricarlo?", "Download it?"), [t("Scarica", "Download")],
                              cancel=t("Annulla", "Cancel")) != 0:
                return
            allow = True

        def job(progress):
            return vectors.web_layer(chunk, source, margin=v["margin"], layers=_split(v["layers"]) or None,
                                     name=v["name"].strip() or None, progress=progress, allow_whole=allow)

        def done(entry):
            self._changed()
            self.show_product(entry["id"])
            self._info(products_line(entry))

        self._run(t("Layer dal web", "Layer from the web"), job, done)


def products_line(entry: dict) -> str:
    from .products import describe

    return f"\"{entry['name']}\": {describe(entry)}."


def safe_name(text: str, default: str = "tiles") -> str:
    """``text`` as the name of a file: letters, digits, ``-`` and ``_`` only, never a path."""
    import re

    name = re.sub(r"[^\w-]+", "_", Path(str(text or "")).name, flags=re.UNICODE).strip("._")
    return name[:60] or default


def import_tiles(doc, sources, work: Path | None = None, label: str | None = None, survey=None, margin: float = 20.0,
                 max_points: int | None = None, classes=None, progress=None):
    """Tiles (files, folders, or a ``.vpc`` already made) as the dense cloud of a new chunk: their index built in a
    private temporary folder (inside ``work`` when given, a folder of the plugin) and deleted after the import (the
    chunk keeps its own copy), read over the survey of the chunk ``survey`` plus ``margin`` metres when given.
    Returns the new chunk."""
    import shutil
    import tempfile

    from pyarchinit_photogrammetry.core.progress import as_progress

    from . import clouds, environment, vpc
    from .vectors import bbox_in

    progress = as_progress(progress)
    sources = [str(s) for s in sources if str(s).strip()]
    if not sources:
        raise ValueError(t("Scegli dei tasselli (file o cartelle) o un .vpc.", "Choose some tiles (files or folders) "
                                                                             "or a .vpc."))
    temp = None
    try:
        if len(sources) == 1 and sources[0].lower().endswith(vpc.SUFFIX):
            index = Path(sources[0])
        else:
            if work is not None:
                Path(work).mkdir(parents=True, exist_ok=True)
            temp = Path(tempfile.mkdtemp(prefix="vpc_", dir=str(work) if work is not None else None))
            index = vpc.build(sources, temp / f"{safe_name(label)}{vpc.SUFFIX}", progress=progress.sub(0.0, 0.1))
        bounds = None
        if survey is not None:
            info = vpc.read_index(index)
            bounds = bbox_in(environment.load(), survey, vpc.one_system(info), margin)
        return clouds.import_cloud(doc, index, label=label, max_points=max_points, classes=classes, bounds=bounds,
                                   progress=progress.sub(0.1, 0.9))
    finally:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)
