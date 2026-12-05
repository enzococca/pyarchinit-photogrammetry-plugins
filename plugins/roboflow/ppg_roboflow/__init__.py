"""Roboflow - a plugin of pyarchinit-photogrammetry: the objects a Roboflow model knows, found in the orthomosaic.

A model trained on Roboflow (object detection or instance segmentation: ``project/version``), or a Workflow
(``workspace/workflow``), is asked tile by tile over the orthomosaic of the chunk or any raster the raster calculator
reads - on the hosted serverless API, on a dedicated deployment, or on the Roboflow Inference server of this computer
or of the local network, where the tiles never leave it. Every run is a layer of proposals on the 2D view, coloured by
class, checked there (what is wrong is deleted with the program's *Seleziona*), and then made into stratigraphic units
(``context.add_units``), classes of the dense cloud (one per class of the model) or a GeoPackage; its mask is a
GeoTIFF the raster calculator reads. The tiles where the model was unsure go back to a Roboflow project, to be
labelled there and to train the next version of the model.

No package beyond the program: the requests are made with Python's own ``urllib``. The API key is typed in the pane
for the session or read from ``ROBOFLOW_API_KEY``, never saved.

The *Roboflow* pane and the *Plugin > Roboflow* menu in the window, the runs in the workspace;
``ppg plugin roboflow status|detect|list|export|upload|remove`` from the command line.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from pyarchinit_photogrammetry.plugins import Plugin

from .texts import number, plural, t

__version__ = "0.1.0"
CONFIRM_TILES = 50  # more tiles than this sent to a remote server: the user says yes first (credits, data)


def plan_shown(context) -> bool:
    """The plan in the 2D view before units in the coordinates of the chunk are added (see the Samgeo plugin): while
    the window shows an elevation or a section ``context.add_units`` would put them into its drawings; the chunk's
    orthophoto or DEM is shown again first. False when there is neither."""
    window = getattr(context, "window", None)
    if window is None or plan_units(context):
        return True
    if hasattr(context, "shown_elevation"):
        shown = context.shown_elevation()
    else:
        shown = getattr(window, "drawings_frame", None)
    return shown is None or bool(context.show_raster(None))


def plan_units(context) -> dict:
    """What ``context.add_units`` takes to put the units on the plan whatever the window shows (program 1.10.1)."""
    supports = getattr(context, "supports", None)
    if supports is not None and supports("plan-units-while-elevation"):
        return {"elevation": context.PLAN}
    return {}


class RoboflowPlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = "Roboflow"
        self.description = t("Gli oggetti che un modello Roboflow riconosce, trovati nell'ortofoto: proposte da "
                             "controllare, poi US, classi della nuvola o GeoPackage",
                             "The objects a Roboflow model knows, found in the orthomosaic: proposals to check, then "
                             "units, classes of the cloud or a GeoPackage")
        self.context = None
        self.pane = None
        self._hooked: set[str] = set()
        self._busy_signal = None

    # ------------------------------------------------------------------ activation
    def activate(self, context) -> None:
        self.context = context
        context.add_action(t("Pannello Roboflow", "Roboflow pane"), self.show_pane,
                           tip=t("Cerca con un modello Roboflow nell'ortofoto; le ricerche del chunk",
                                 "Look in the orthomosaic with a Roboflow model; the runs of the chunk"))
        context.add_command("roboflow", self.command,
                            help="the objects a Roboflow model knows, found in the orthomosaic: status, detect, list, "
                                 "export, upload, remove")
        if context.window is not None:
            self._install_pane(context.window)
            context.on_raster_loaded(self._raster_loaded)
            context.on_refresh(self.refresh_pane)
            context.add_tree_items(self._tree_items)

    def deactivate(self) -> None:
        signal, self._busy_signal = self._busy_signal, None
        if signal is not None:
            try:
                signal.disconnect(self._busy)
            except (RuntimeError, TypeError):  # already gone with the window
                pass
        view = self._view()
        chunk = self._chunk()
        if view is not None and chunk is not None:
            from .runs import layer, records

            for run in records(chunk):  # the runs stay in the project
                if layer(run) in getattr(view, "layers", {}):
                    view.remove_layer(layer(run))
        self._hooked = set()
        if self.pane is not None:
            self.pane.e_key.clear()
        self.pane = None

    def _install_pane(self, window) -> None:
        from .pane import RoboflowPane

        self.pane = RoboflowPane()
        self.pane.load_settings(dict(self.context.settings.get("pane") or {}))
        self.context.add_pane(self.pane, "Roboflow", "plugin", area="right")
        self.pane.find_requested.connect(self.find)
        self.pane.visibility_changed.connect(self.set_visible)
        self.pane.zoom_requested.connect(self.zoom)
        self.pane.units_requested.connect(self.units_dialog)
        self.pane.classes_requested.connect(self.classes)
        self.pane.export_requested.connect(self.export_dialog)
        self.pane.upload_requested.connect(self.upload_dialog)
        self.pane.remove_requested.connect(self.remove_dialog)
        self.pane.settings_changed.connect(self._save_settings)
        signal = getattr(getattr(window, "runner", None), "busy_changed", None)
        if signal is not None:  # one step at a time: the buttons wait while the program works
            signal.connect(self._busy)
            self._busy_signal = signal
        self.refresh_pane()
        self._draw_all()

    def _busy(self, busy: bool) -> None:
        if self.pane is not None:
            self.pane.set_busy(bool(busy))

    def _save_settings(self) -> None:
        if self.pane is not None and self.context is not None:
            self.context.settings["pane"] = self.pane.settings()  # never the key: it is not among them
            self.context.save_settings()

    def show_pane(self) -> None:
        if self.pane is not None:
            self.context.show_pane(self.pane)

    def refresh_pane(self) -> None:
        from . import register
        from .runs import records

        if self.pane is None:
            return
        chunk = self._chunk()
        if register.publish_missing(chunk, records(chunk)):
            self.context.mark_modified()  # runs made before the register of the layers (program 2.2.0) put in it
        self.pane.set_rasters([(r["name"], r["label"]) for r in self._rasters(chunk)])
        self.pane.set_runs(records(chunk))
        for run in records(chunk):
            self._hook(run)

    # ------------------------------------------------------------------ helpers
    def _chunk(self):
        doc = self.context.app.document if self.context is not None else None
        return None if doc is None else doc.chunk

    def _view(self):
        window = self.context.window if self.context is not None else None
        return getattr(window, "ortho_view", None) if window is not None else None

    def _message(self, kind: str, text: str, details: str = "") -> None:
        window = self.context.window if self.context else None
        if window is None:
            print(text)
            return
        from pyarchinit_photogrammetry.gui.dialogs import message

        message(window, kind, self.title, text, details)

    def _status(self, text: str) -> None:
        window = self.context.window if self.context else None
        if self.pane is not None:
            self.pane.set_last(text)
        if window is None:
            return
        log = getattr(window, "log_pane", None)
        if log is not None:
            log.info(text)
        window.statusBar().showMessage(text, 15000)

    def _rasters(self, chunk) -> list[dict]:
        """The rasters of the chunk to look in: the orthomosaic first, the masks of the runs left out."""
        from .runs import folder

        if chunk is None:
            return []
        try:
            found = self.context.rasters(chunk)
        except Exception as exc:  # noqa: BLE001 - an unreadable raster never takes the pane down
            self.context.log.warning("the rasters of the chunk: %s", exc)
            return []
        own = folder(chunk).resolve()
        names = {"orthomosaic": t("Ortofoto", "Orthomosaic"), "dem": "DEM"}
        out = []
        for r in found:
            try:
                if Path(r["path"]).resolve().is_relative_to(own):
                    continue
            except (OSError, ValueError):
                continue
            out.append({**r, "label": names.get(r["name"], r["label"])})
        out.sort(key=lambda r: (r["name"] != "orthomosaic", r.get("source") != "product"))
        return out

    def _hook(self, run: dict) -> None:
        """The program tells the plugin the proposals the user deletes in the layer of ``run``."""
        from .runs import layer

        name = layer(run)
        if name not in self._hooked:
            self.context.on_features_deleted(name, lambda feats, name=name: self._deleted(name, feats))
            self._hooked.add(name)

    def _draw_all(self) -> None:
        from .view import draw_all

        chunk = self._chunk()
        if chunk is not None:
            draw_all(self._view(), chunk)

    def _raster_loaded(self) -> None:
        if self.pane is not None:
            self._draw_all()

    def _changed(self, chunk) -> None:
        """The runs of ``chunk`` changed: the project is to be saved, the pane and the workspace show it."""
        self.context.mark_modified()
        self.refresh_pane()
        self.context.refresh_tree()

    def _deleted(self, name: str, features) -> None:
        """Proposals deleted on the view (the program's *Seleziona* and Canc): out of their run too."""
        from .runs import layer, records, remove_objects

        chunk = self._chunk()
        run = next((r for r in records(chunk) if layer(r) == name), None)
        numbers = {int(f.get("n") or 0) for f in features} - {0}
        if run is None or not numbers:
            return
        gone = remove_objects(chunk, run, numbers)
        view = self._view()
        if view is not None and any(int(f.get("n") or 0) in numbers for f in view.features(name)):
            from PySide6.QtCore import QTimer

            from .view import draw

            QTimer.singleShot(0, lambda: draw(self._view(), chunk, run))  # the other parts of an object deleted
        if gone:
            self._changed(chunk)
            self._status(t("{0}: {1} proposte eliminate, ne restano {2}", "{0}: {1} proposals deleted, {2} left").format(
                run["name"], gone, run["count"]))

    # ------------------------------------------------------------------ a run
    def detector(self, params: dict, key: str | None):
        from .detect import Detector

        return Detector(params.get("mode") or "model", params.get("target") or "", params.get("server") or "",
                        key=key, confidence=float(params.get("threshold") or 0.4),
                        image_input=params.get("image_input") or "image")

    def find(self, params: dict) -> None:
        """A run from the pane: ``params`` as :meth:`.pane.RoboflowPane.values` gives them."""
        from .access import api_key, is_local

        chunk = self._chunk()
        if chunk is None:
            return
        key = api_key(self.pane.session_key() if self.pane is not None else None)
        try:
            detector = self.detector(params, key)
        except ValueError as exc:
            self._message("warning", str(exc))
            return
        if key is None and not is_local(detector.server):
            self._message("warning", t("Serve la API key del workspace Roboflow: scrivila nel pannello (resta solo per "
                                       "questa sessione) o mettila nella variabile d'ambiente ROBOFLOW_API_KEY.",
                                       "The API key of the Roboflow workspace is needed: write it in the pane (it is "
                                       "kept for this session only) or put it in the environment variable "
                                       "ROBOFLOW_API_KEY."))
            return
        raster = next((r for r in self._rasters(chunk) if r["name"] == params.get("raster")), None)
        if raster is None:
            self._message("warning", t("Il chunk non ha un'ortofoto o un raster in cui cercare: costruisci prima "
                                       "l'ortofoto.", "The chunk has no orthomosaic or raster to look in: build the "
                                                      "orthomosaic first."))
            return
        area = params.get("area", "all")
        if area == "polygon":
            started = self.context.request_polygon(
                lambda xy: self._start(chunk, raster, params, detector, polygon=xy),
                hint=t("Disegna l'area in cui cercare: trascina un riquadro, oppure clic per i vertici e doppio clic "
                       "per chiudere; Esc annulla",
                       "Draw the area to look in: drag a box, or click the vertices and double click to close; Esc "
                       "cancels"))
            if not started:
                self._message("warning", t("Non c'è niente su cui disegnare: mostra prima l'ortofoto.",
                                           "There is nothing to draw on: show the orthomosaic first."))
            return
        bounds = None
        if area == "view":
            view = self._view()
            bounds = view.visible_world_bounds() if view is not None else None
            if bounds is None:
                self._message("warning", t("La vista 2D non mostra niente: mostra prima l'ortofoto.",
                                           "The 2D view shows nothing: show the orthomosaic first."))
                return
        self._start(chunk, raster, params, detector, bounds=bounds)

    def _start(self, chunk, raster: dict, params: dict, detector, bounds=None, polygon=None) -> None:
        from . import tiles
        from .access import is_local

        try:
            the_plan = tiles.plan(raster["path"], bounds=bounds, resolution=params.get("resolution"), polygon=polygon,
                                  tile=int(params.get("tile") or tiles.TILE))
        except ValueError as exc:  # the area outside the raster, or too many tiles
            self._message("warning", t("Roboflow: {0}.", "Roboflow: {0}.").format(exc))
            return
        n = len(the_plan.tiles)
        if not is_local(detector.server) and n > CONFIRM_TILES and self.context.window is not None:
            from pyarchinit_photogrammetry.gui import dialogs

            text = t("La ricerca invia {0} tasselli a {1}: i dati escono dal computer e ogni tassello consuma crediti "
                     "Roboflow. Continuare?",
                     "The run sends {0} tiles to {1}: the data leave the computer and every tile uses Roboflow "
                     "credits. Go on?").format(number(n), detector.server)
            if dialogs.choice(self.context.window, "question", self.title, text, [t("Invia", "Send")]) != 0:
                return
        info = run_info(params, raster, detector)
        self._status(t("Roboflow: {0} su {1} {2} a {3} cm/px", "Roboflow: {0} on {1} {2} at {3} cm/px").format(
            detector.target, n, plural(n, t("tassello", "tile"), t("tasselli", "tiles")),
            number(the_plan.resolution * 100, 1)))
        self.context.run(t("Roboflow: {0}", "Roboflow: {0}").format(detector.target),
                         lambda p: run_job(chunk, the_plan, info, detector, p), lambda run: self._found(chunk, run))

    def _found(self, chunk, run: dict) -> None:
        """In the interface thread after a run: into the project, its layer on the view."""
        from .runs import add, layer
        from .view import draw

        add(chunk, run)
        self._hook(run)
        if chunk is self._chunk():
            draw(self._view(), chunk, run)
        self._changed(chunk)
        if self.pane is not None:
            self.pane.select_run(run["id"])
            self.show_pane()
        self._status(t("Roboflow: {0}, {1} {2} nel layer «{3}» ({4:.0f} s). Controllale nella vista, elimina quelle "
                       "sbagliate (Seleziona e Canc), poi US, classi o GeoPackage.",
                       "Roboflow: {0}, {1} {2} in the layer '{3}' ({4:.0f} s). Check them on the view, delete the "
                       "wrong ones (Select and Del), then units, classes or GeoPackage.").format(
            run["target"], run["count"], plural(run["count"], t("proposta", "proposal"), t("proposte", "proposals")),
            layer(run), run.get("seconds", 0.0)))

    # ------------------------------------------------------------------ what the runs become
    def _run_of(self, run_id: str):
        from .runs import record

        chunk = self._chunk()
        run = record(chunk, run_id) if chunk is not None else None
        return chunk, run

    def set_visible(self, run_id: str, visible: bool) -> None:
        from .view import draw

        chunk, run = self._run_of(run_id)
        if run is None or bool(run.get("visible", True)) == bool(visible):
            return
        run["visible"] = bool(visible)
        draw(self._view(), chunk, run)
        self.context.mark_modified()

    def zoom(self, run_id: str) -> None:
        from .runs import layer, records
        from .view import draw

        chunk, run = self._run_of(run_id)
        view = self._view()
        if run is None or view is None:
            return
        if view.tr is None:
            self.context.show_raster()  # its layers are drawn on it (on_raster_loaded)
        if not run.get("visible", True):
            self.set_visible(run_id, True)
            if self.pane is not None:
                self.pane.set_runs(records(chunk))
        if layer(run) not in view.layers:
            draw(view, chunk, run)
        self.context.window.show_view(view)
        view.zoom_to_layer(layer(run))

    def units_dialog(self, run_id: str) -> None:
        """The proposals of a run (all, those selected on the view, or those not yet units) into units."""
        from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

        from .runs import features
        from .view import selected

        chunk, run = self._run_of(run_id)
        if run is None:
            return
        if not hasattr(self.context, "add_units"):
            self._message("warning", t("Per fare le US serve pyarchinit-photogrammetry 1.5.0 o successivo: aggiorna il "
                                       "programma.", "Making units needs pyarchinit-photogrammetry 1.5.0 or later: "
                                                     "update the program."))
            return
        rows = features(chunk, run)
        if not rows:
            self._message("info", t("La ricerca non ha più proposte.", "The run has no proposals left."))
            return
        chosen = selected(self._view(), run)
        made = set(run.get("units_made") or [])
        left = [(g, a) for g, a in rows if int(a.get("n") or 0) not in made]
        which = []
        if chosen:
            which.append(("selected", t("Le {0} selezionate nella vista", "The {0} selected on the view").format(
                len(chosen))))
        if left and made:
            which.append(("left", t("Le {0} non ancora US", "The {0} not yet units").format(len(left))))
        which.append(("all", t("Tutte le {0} proposte", "All the {0} proposals").format(len(rows))
                      + (t(" (anche quelle già US)", " (also those already units)") if made else "")))
        labels = sorted({str(a.get("label") or "") for _g, a in rows})
        fields = [Field("which", t("Quali", "Which"), which[0][0], choices=which)]
        if len(labels) > 1:
            fields.append(Field("label", t("Classe", "Class"), "", choices=[("", t("Tutte", "All"))]
                                + [(lab, lab) for lab in labels]))
        fields.append(Field("tipo", t("Tipo", "Kind"), "US", choices=[(k, k) for k in ("US", "USM", "USR", "USD", "USV")]))
        v = ParamDialog.ask(self.context.window, t("US da «{0}»", "Units from '{0}'").format(run["name"]), fields,
                            intro=t("Ogni proposta diventa un'US del chunk attivo, con la classe e il punteggio; senza "
                                    "numero: «Proponi US e rapporti» le numera. Modifica > Annulla le toglie tutte "
                                    "insieme. Le proposte già US restano nel layer con il solo contorno.",
                                    "Every proposal becomes a unit of the active chunk, with the class and the score; "
                                    "without a number: 'Proponi US e rapporti' numbers them. Edit > Undo takes them "
                                    "all away together. The proposals already units stay in the layer as outlines."))
        if not v:
            return
        if v["which"] == "selected":
            rows = [(g, a) for g, a in rows if int(a.get("n") or 0) in chosen]
        elif v["which"] == "left":
            rows = left
        if v.get("label"):
            rows = [(g, a) for g, a in rows if str(a.get("label") or "") == v["label"]]
        self.make_units(run_id, rows, v["tipo"])

    def make_units(self, run_id: str, rows, tipo: str = "US") -> int:
        from .runs import layer, unit_rows
        from .view import draw

        chunk, run = self._run_of(run_id)
        if run is None or not rows:
            return 0
        if not plan_shown(self.context):
            self._message("warning", t("Le proposte sono nelle coordinate della pianta: mostra prima l'ortofoto o il "
                                       "DEM (ora la vista mostra un prospetto o una sezione).",
                                       "The proposals are in the coordinates of the plan: show the orthophoto or the "
                                       "DEM first (the view shows an elevation or a section now)."))
            return 0
        geoms, attrs = unit_rows(run, rows)
        made = self.context.add_units(geoms, tipo=tipo, attributes=attrs, chunk=chunk, **plan_units(self.context))
        run["units"] = int(run.get("units") or 0) + made
        run["units_made"] = sorted(set(run.get("units_made") or []) | {int(a.get("n") or 0) for _g, a in rows})
        if len(run["units_made"]) >= int(run.get("count") or 0):  # all of them are units: the layer goes out of the way
            run["visible"] = False
        draw(self._view(), chunk, run)  # those made units as outlines
        self._changed(chunk)
        self._status(t("{0} US da «{1}» (tipo {2}); il layer «{3}» resta tra le ricerche",
                       "{0} units from '{1}' (kind {2}); the layer '{3}' stays among the runs").format(
            made, run["name"], tipo, layer(run)))
        return made

    def classes(self, run_id: str) -> None:
        """The points of the dense cloud inside the proposals (all, or those selected) get the class of their label."""
        from . import runs
        from .view import selected

        chunk, run = self._run_of(run_id)
        if run is None:
            return
        path = chunk.product_path("point_cloud")
        if path is None or not path.exists():
            self._message("warning", t("Il chunk non ha la nuvola densa: costruiscila prima.",
                                       "The chunk has no dense cloud: build it first."))
            return
        numbers = selected(self._view(), run) or None

        def done(result):
            run["cloud_classes"] = {c["name"]: {"code": c["code"], "points": c["points"]} for c in result["classes"]}
            self._changed(chunk)
            window = self.context.window
            if window is not None and hasattr(window, "show_classes"):
                window.show_classes()
            self._status(t("Classi della nuvola densa: {0}", "Classes of the dense cloud: {0}").format(", ".join(
                f"{c['code']} «{c['name']}» {number(c['points'])}" for c in result["classes"])))

        self.context.run(t("Roboflow: classi della nuvola", "Roboflow: classes of the cloud"),
                         lambda p: runs.classify(chunk, run, numbers, progress=p), done)

    def export_dialog(self, run_ids: list) -> None:
        from PySide6.QtWidgets import QFileDialog

        chunk = self._chunk()
        window = self.context.window
        if chunk is None or window is None:
            return
        doc = self.context.app.document
        base = (Path(doc.path).parent if getattr(doc, "path", None) else Path.home()) / "roboflow.gpkg"
        path, _f = QFileDialog.getSaveFileName(window, t("Esporta le ricerche", "Export the runs"), str(base),
                                               "GeoPackage (*.gpkg)")
        if path:
            self.export(path, run_ids or None)

    def export(self, path, run_ids=None) -> Path | None:
        from .runs import export

        try:
            out = export(self._chunk(), path, run_ids)
        except (ValueError, FileExistsError, OSError) as exc:
            self._message("warning", str(exc))
            return None
        self._status(t("Scritto {0}", "Written {0}").format(out))
        return out

    def upload_dialog(self, run_id: str) -> None:
        """The tiles of a run into a Roboflow project, to be labelled there."""
        from pyarchinit_photogrammetry.gui.dialogs import Field, ParamDialog

        from .access import api_key
        from .upload import UNSURE

        chunk, run = self._run_of(run_id)
        if run is None:
            return
        key = api_key(self.pane.session_key() if self.pane is not None else None)
        if key is None:
            self._message("warning", t("Per inviare i tasselli serve la API key del workspace Roboflow.",
                                       "Sending the tiles needs the API key of the Roboflow workspace."))
            return
        default = self.context.settings.get("upload_project") or ""
        if not default and run.get("mode") == "workflow":
            default = str(run.get("target", "")).split("/")[0] + "/"  # the workspace of the Workflow
        v = ParamDialog.ask(self.context.window, t("Invia a Roboflow «{0}»", "Send to Roboflow '{0}'").format(run["name"]), [
            Field("project", t("Progetto (workspace/progetto)", "Project (workspace/project)"), default, kind="text"),
            Field("which", t("Quali tasselli", "Which tiles"), "unsure", choices=[
                ("unsure", t("Dove il modello è incerto", "Where the model is unsure")),
                ("found", t("Dove ha trovato qualcosa", "Where it found something")),
                ("all", t("Tutti", "All"))]),
            Field("unsure", t("Incerto sotto la confidenza", "Unsure under the confidence"), UNSURE, minimum=0.05,
                  maximum=0.99, decimals=2),
            Field("split", t("Insieme", "Split"), "train", choices=[("train", "train"), ("valid", "valid"),
                                                                     ("test", "test")])],
            intro=t("I tasselli della ricerca, letti come il modello li ha visti, vanno nel progetto Roboflow scelto, in "
                    "un batch con il nome della ricerca: etichettali là e addestra una nuova versione del modello. "
                    "Le immagini escono dal computer.",
                    "The tiles of the run, read as the model saw them, go into the Roboflow project chosen, in a batch "
                    "named after the run: label them there and train a new version of the model. The images leave the "
                    "computer."))
        if not v:
            return
        self.context.settings["upload_project"] = str(v["project"]).strip()
        self.context.save_settings()
        self.upload(run_id, v["project"], key, which=v["which"], unsure=float(v["unsure"]), split=v["split"])

    def upload(self, run_id: str, project: str, key: str, which: str = "unsure", unsure: float = 0.6,
               split: str = "train") -> None:
        from . import upload
        from .client import RoboflowError

        chunk, run = self._run_of(run_id)
        raster = next((r for r in self._rasters(chunk) if r["name"] == run.get("raster")), None)
        if raster is None:
            self._message("warning", t("Il raster della ricerca non c'è più.", "The raster of the run is gone."))
            return

        def job(p):
            try:
                return upload.send(chunk, run, raster["path"], project, key, which, unsure, split, progress=p)
            except (RoboflowError, ValueError) as exc:
                return {"error": str(exc)}

        def done(result):
            if result.get("error"):
                self._message("warning", result["error"])
                return
            run.setdefault("uploads", []).append({**result, "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            self._changed(chunk)
            self._status(t("Roboflow: {0} tasselli inviati a {1} ({2} già presenti)",
                           "Roboflow: {0} tiles sent to {1} ({2} already there)").format(
                result["sent"], result["project"], result["duplicates"]))

        self.context.run(t("Roboflow: invio dei tasselli", "Roboflow: sending the tiles"), job, done)

    def remove_dialog(self, run_id: str) -> None:
        from pyarchinit_photogrammetry.gui import dialogs

        chunk, run = self._run_of(run_id)
        if run is None:
            return
        text = t("Rimuovere la ricerca «{0}», il suo layer e i suoi file? Le US già fatte restano.",
                 "Remove the run '{0}', its layer and its files? The units already made stay.").format(run["name"])
        if dialogs.choice(self.context.window, "question", self.title, text, [t("Rimuovi", "Remove")]) != 0:
            return
        self.remove(run_id)

    def remove(self, run_id: str) -> None:
        from .runs import layer, remove

        chunk, run = self._run_of(run_id)
        if run is None:
            return
        view = self._view()
        if view is not None and layer(run) in view.layers:
            view.remove_layer(layer(run))
        remove(chunk, run_id)
        self._changed(chunk)

    # ------------------------------------------------------------------ the workspace
    def _tree_items(self, chunk) -> list[dict]:
        from .runs import records, summary

        items = records(chunk)
        if not items:
            return []
        children = []
        for run in items:
            rid = run["id"]
            children.append({"label": f"{run['name']} ({run.get('count', 0)})", "icon": "plugin", "tooltip": summary(run),
                             "activate": lambda rid=rid: self.zoom(rid),
                             "actions": [(t("Inquadra", "Zoom to"), lambda rid=rid: self.zoom(rid)),
                                         (t("US...", "Units..."), lambda rid=rid: self.units_dialog(rid)),
                                         (t("Classi della nuvola", "Classes of the cloud"), lambda rid=rid: self.classes(rid)),
                                         (t("GeoPackage...", "GeoPackage..."), lambda rid=rid: self.export_dialog([rid])),
                                         (t("Invia a Roboflow...", "Send to Roboflow..."),
                                          lambda rid=rid: self.upload_dialog(rid)),
                                         (t("Rimuovi...", "Remove..."), lambda rid=rid: self.remove_dialog(rid))]})
        return [{"label": "Roboflow", "icon": "plugin", "tooltip": t("Le ricerche con un modello Roboflow del chunk",
                                                                     "The runs with a Roboflow model of the chunk"),
                 "children": children, "activate": self.show_pane}]

    # ------------------------------------------------------------------ command line
    def command(self, *args) -> int:
        from . import runs, tiles, upload
        from .access import ENV_KEY, LOCAL, SERVERLESS, api_key, is_local, notice
        from .client import RoboflowError

        parser = argparse.ArgumentParser(prog="ppg plugin roboflow",
                                         description="The objects a Roboflow model or Workflow knows, found in the "
                                                     "orthomosaic (or another raster) of a chunk; every run kept in the "
                                                     f"project, its objects in a GeoPackage and a mask. The API key "
                                                     f"is read from {ENV_KEY}, never from the arguments.")
        sub = parser.add_subparsers(dest="what", required=True)
        p = sub.add_parser("status", help="the key, the server and where the tiles go")
        p.add_argument("--server", default=SERVERLESS)
        p = sub.add_parser("detect", help="look for the objects of MODEL (project/version) in the orthomosaic")
        p.add_argument("project")
        p.add_argument("model", help="project/version of a model, or workspace/workflow with --workflow")
        p.add_argument("--workflow", action="store_true", help="MODEL is a Workflow (workspace/workflow)")
        p.add_argument("--image-input", default="image", help="the input of the Workflow that takes the image")
        p.add_argument("--server", default=SERVERLESS, help=f"{SERVERLESS} (default), {LOCAL} or another URL")
        p.add_argument("--chunk", help="the label of the chunk (the active one by default)")
        p.add_argument("--raster", default="orthomosaic", help="the name of the raster in the raster calculator")
        p.add_argument("--area", help="X0,Y0,X1,Y1 in the coordinates of the chunk (the whole raster by default)")
        p.add_argument("--resolution", type=float, help="metres per pixel: the one the model was trained at "
                                                         "(the raster's, at least 0.01, by default)")
        p.add_argument("--tile", type=int, default=tiles.TILE, help="pixels of a tile")
        p.add_argument("--threshold", type=float, default=0.4, help="the least confidence (0-1)")
        p.add_argument("--classes", help="only these classes, separated by commas")
        p.add_argument("--min-area", type=float, default=0.0, help="m2")
        p.add_argument("--max-area", type=float, default=0.0, help="m2 (0: no limit)")
        p.add_argument("--name", help="the name of the run (the model by default)")
        p.add_argument("--units", action="store_true", help="the objects found become units of the chunk")
        p.add_argument("--yes", action="store_true", help=f"send more than {CONFIRM_TILES} tiles to a remote server")
        p.add_argument("--json", action="store_true")
        for name, text in (("list", "the runs of the chunk"), ("export", "runs into a GeoPackage"),
                           ("upload", "tiles of a run into a Roboflow project, to label"),
                           ("remove", "a run and its files")):
            p = sub.add_parser(name, help=text)
            p.add_argument("project")
            p.add_argument("--chunk")
            if name == "export":
                p.add_argument("output", help="the GeoPackage to write")
                p.add_argument("--run", action="append", help="a run (its name or id); all by default")
            if name in ("remove", "upload"):
                p.add_argument("run", help="its name or id")
            if name == "upload":
                p.add_argument("to", help="the Roboflow project, workspace/project")
                p.add_argument("--which", choices=upload.WHICH, default="unsure")
                p.add_argument("--unsure", type=float, default=upload.UNSURE)
                p.add_argument("--split", choices=["train", "valid", "test"], default="train")
            if name == "list":
                p.add_argument("--json", action="store_true")
        ns = parser.parse_args([str(a) for a in args])
        if ns.what == "status":
            key = api_key()
            print(t("API key: {0}", "API key: {0}").format(t("da {0}", "from {0}").format(ENV_KEY) if key else
                                                          t("manca ({0} non è impostata)", "missing ({0} is not set)")
                                                          .format(ENV_KEY)))
            print(f"{ns.server}: {notice(ns.server)}")
            return 0 if key or is_local(ns.server) else 1
        import pyarchinit_photogrammetry as ppg

        doc = ppg.Document.open(ns.project)
        self.context.app.document = doc
        chunk = next((c for c in doc.chunks if c.label == ns.chunk), None) if ns.chunk else doc.chunk
        if chunk is None:
            print(f"no chunk {ns.chunk!r} in the project")
            return 1
        if ns.what == "list":
            items = runs.records(chunk)
            if ns.json:
                print(json.dumps(items, indent=1))
            for run in [] if ns.json else items:
                print(f"{run['id']}: {runs.summary(run)}, {run.get('time', '')}")
            return 0
        if ns.what == "export":
            chosen = None
            if ns.run:
                found = [runs.find_record(chunk, name) for name in ns.run]
                if None in found:
                    print(f"no run {ns.run[found.index(None)]!r} in the chunk")
                    return 1
                chosen = [r["id"] for r in found]
            try:
                print(runs.export(chunk, ns.output, chosen))
            except (ValueError, FileExistsError) as exc:
                print(exc)
                return 1
            return 0
        if ns.what in ("remove", "upload"):
            run = runs.find_record(chunk, ns.run)
            if run is None:
                print(f"no run {ns.run!r} in the chunk")
                return 1
            if ns.what == "remove":
                runs.remove(chunk, run["id"])
                doc.save()
                print(f"removed {run['name']}")
                return 0
            key = api_key()
            if key is None:
                print(t("Manca la API key: impostare {0}", "The API key is missing: set {0}").format(ENV_KEY))
                return 1
            raster = next((r for r in self._rasters(chunk) if r["name"] == run.get("raster")), None)
            if raster is None:
                print(f"the raster {run.get('raster')!r} of the run is gone")
                return 1
            try:
                result = upload.send(chunk, run, raster["path"], ns.to, key, ns.which, ns.unsure, ns.split,
                                     progress=_print_progress)
            except (RoboflowError, ValueError) as exc:
                print(exc)
                return 1
            run.setdefault("uploads", []).append({**result, "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            doc.save()
            print(f"{result['sent']} tiles sent to {result['project']}, {result['duplicates']} already there")
            return 0
        # detect
        key = api_key()
        params = {"mode": "workflow" if ns.workflow else "model", "target": ns.model, "server": ns.server,
                  "image_input": ns.image_input, "threshold": ns.threshold,
                  "classes": [c for c in (ns.classes or "").split(",") if c.strip()], "min_area": ns.min_area,
                  "max_area": ns.max_area, "name": ns.name}
        try:
            detector = self.detector(params, key)
        except ValueError as exc:
            print(exc)
            return 1
        print(notice(detector.server))
        if key is None and not is_local(detector.server):
            print(t("Manca la API key: impostare {0}", "The API key is missing: set {0}").format(ENV_KEY))
            return 1
        rasters = self._rasters(chunk)
        raster = next((r for r in rasters if r["name"] == ns.raster), None)
        if raster is None:
            print(f"no raster {ns.raster!r} in the chunk: " + ", ".join(r["name"] for r in rasters))
            return 1
        bounds = None
        if ns.area:
            try:
                bounds = [float(v) for v in ns.area.split(",")]
                assert len(bounds) == 4
            except (ValueError, AssertionError):
                print("--area: X0,Y0,X1,Y1")
                return 1
        params["area"] = "bounds" if bounds else "all"
        try:
            the_plan = tiles.plan(raster["path"], bounds=bounds, resolution=ns.resolution, tile=ns.tile)
        except ValueError as exc:
            print(exc)
            return 1
        n = len(the_plan.tiles)
        print(f"{n} tiles of {the_plan.tile} px at {the_plan.resolution:g} m/px", flush=True)
        if not is_local(detector.server) and n > CONFIRM_TILES and not ns.yes:
            print(f"{n} tiles would go to {detector.server}: add --yes to send them")
            return 1
        try:
            run = run_job(chunk, the_plan, run_info(params, raster, detector), detector, _print_progress)
        except (RoboflowError, ValueError) as exc:
            print(exc)
            return 1
        runs.add(chunk, run)
        made = 0
        if ns.units and run["count"]:
            geoms, attrs = runs.unit_rows(run, runs.features(chunk, run))
            if hasattr(self.context, "add_units"):
                made = self.context.add_units(geoms, attributes=attrs, chunk=chunk, **plan_units(self.context))
                run["units"] = made
            else:
                print("--units needs pyarchinit-photogrammetry 1.5.0 or later")
        doc.save()
        if ns.json:
            print(json.dumps(run, indent=1))
        else:
            print(runs.summary(run) + (f", {made} units" if made else ""))
            print(runs.path_of(chunk, run, "gpkg"))
        return 0


def run_info(params: dict, raster: dict, detector) -> dict:
    """What a run asked and how, for its record: never the key."""
    from .access import is_local

    info = {"mode": detector.mode, "target": detector.target, "server": detector.server,
            "local": is_local(detector.server), "raster": raster["name"],
            "raster_label": raster.get("label", raster["name"]), "threshold": float(params.get("threshold") or 0.4),
            "classes_asked": list(params.get("classes") or []), "min_area": float(params.get("min_area") or 0.0),
            "max_area": float(params.get("max_area") or 0.0), "area": params.get("area", "all"), "plugin": __version__}
    if detector.mode == "workflow":
        info["image_input"] = detector.image_input
    if params.get("name"):
        info["name"] = str(params["name"])
    return info


def run_job(chunk, the_plan, info: dict, detector, progress=None) -> dict:
    """A run, in the background in the window: the tiles to the detector, the objects found, the files written.
    Returns the record of the run (into the project with :func:`.runs.add`)."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    from . import detect, runs

    progress = as_progress(progress)
    t0 = time.monotonic()
    objects = detect.find(detector, the_plan, threshold=info["threshold"], min_area=info["min_area"],
                          max_area=info["max_area"], classes=info.get("classes_asked"), progress=progress)
    run = runs.write(chunk, the_plan, objects, info)
    run["seconds"] = round(time.monotonic() - t0, 1)
    return run


def _print_progress(fraction: float, message: str) -> None:
    print(f"[{fraction * 100:5.1f}%] {message}", flush=True)
