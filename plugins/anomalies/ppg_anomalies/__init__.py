"""Anomaly map - a plugin of pyarchinit-photogrammetry (2.2.0 or later, the register of the layers): the evidence
layers other plugins publish in the register (Sentinel-2 crop marks, geophysical grids, the relative relief of the
DEM) crossed on one grid with a concordance score; where at least two sources agree, an anomaly - a polygon with its
sources and its concordance - checked against the boreholes (the validation points of the register).

* the *Mappa delle anomalie* pane: the evidence layers (all ticked), the targets (walls, ditches) and the
  thresholds, the boreholes, the run in the background; the maps made, their polygons and the check; the polygons on
  the view (layer *Anomalie concordanti*), the GeoPackage, the web site (off; on only by an explicit choice, after a
  warning: the anomalies show unexcavated sites);
* *File > Esporta > Anomalie concordanti (GeoPackage)*;
* ``ppg plugin anomalies layers|run|list|export|site|remove PROJECT ...``.

The method is in :mod:`.engine`, the runs of a chunk in :mod:`.runs` (``<chunk data>/anomalies/<run>/``,
``chunk.meta["anomalies"]["runs"]``). With a program without the register (before 2.2.0) the plugin only says so.
"""
from __future__ import annotations

import argparse
import json
import logging

from pyarchinit_photogrammetry.plugins import Plugin

from .texts import LAYER, TARGETS, site_warning, t

__version__ = "0.1.1"
FEATURE = "layer-register"
log = logging.getLogger(__name__)


def _stderr_progress(fraction: float, message: str = "") -> None:
    """The progress of a command on stderr: its stdout is the JSON of the result."""
    import sys

    print(f"[{fraction * 100:5.1f}%] {message}", file=sys.stderr, flush=True)


class AnomaliesPlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = t("Mappa delle anomalie", "Anomaly map")
        self.description = t("Incrocia i livelli di evidenza del registro (crop mark, geofisica, rilievo) con un "
                             "punteggio di concordanza; le anomalie concordanti come poligoni, verificate con i "
                             "carotaggi", "Crosses the evidence layers of the register (crop marks, geophysics, "
                             "relief) with a concordance score; the concordant anomalies as polygons, checked "
                             "against the boreholes")
        self.context = None
        self.pane = None
        self.enabled = False

    # ------------------------------------------------------------------ activation
    def activate(self, context) -> None:
        from . import runs

        self.context = context
        supports = getattr(context, "supports", None)
        self.enabled = bool(supports is not None and supports(FEATURE) and runs.layers_module() is not None)
        if not self.enabled:
            log.warning("anomalies: the program has no register of the layers (2.2.0): nothing to do")
            context.add_action(t("Mappa delle anomalie (serve il programma 2.2.0)",
                                 "Anomaly map (needs the program 2.2.0)"), self._explain)
            return
        context.add_action(t("Mappa delle anomalie", "Anomaly map"), self.show_pane,
                           tip=t("Il pannello della mappa delle anomalie", "The pane of the anomaly map"))
        context.add_command("anomalies", self.command,
                            help="anomaly map: layers, run, list, export, site, remove")
        context.add_exporter(t("Anomalie concordanti (GeoPackage)", "Concordant anomalies (GeoPackage)"), ".gpkg",
                             self._export)
        if hasattr(context, "add_site_contributions"):
            context.add_site_contributions(self.site)
        window = context.window
        if window is not None:
            self._install_pane(window)
            context.on_refresh(self.refresh_pane)
        if hasattr(context, "add_tree_items"):  # the maps in the project's tree
            context.add_tree_items(self._tree_items)

    def deactivate(self) -> None:
        view = self._view()
        if view is not None and LAYER in getattr(view, "layers", {}):
            view.remove_layer(LAYER)
        self.pane = None

    def _explain(self) -> None:
        self._say(t("Mappa delle anomalie", "Anomaly map"),
                  t("La mappa delle anomalie legge il registro dei livelli del programma, che c'è dalla versione "
                    "2.2.0: aggiorna il programma.", "The anomaly map reads the register of the layers of the "
                    "program, which exists since version 2.2.0: update the program."), "warning")

    def _install_pane(self, window) -> None:
        from .pane import AnomaliesPane

        self.pane = AnomaliesPane()
        if hasattr(self.context, "add_pane"):
            self.context.add_pane(self.pane, t("Anomalie", "Anomalies"), "map", area="right")
        p = self.pane
        p.run_requested.connect(self.run_map)
        p.run_selected.connect(self.select_run)
        p.show_requested.connect(self.draw)
        p.export_requested.connect(self.export_dialog)
        p.remove_requested.connect(self.remove_dialog)
        p.site_toggled.connect(self.site_toggled)
        runner = getattr(window, "runner", None)
        if runner is not None and hasattr(runner, "busy_changed"):
            runner.busy_changed.connect(p.set_busy)
            self.context.contributions.connections.append((runner.busy_changed, p.set_busy))
        self.refresh_pane()

    # ------------------------------------------------------------------ helpers
    def _chunk(self):
        doc = self.context.app.document if self.context is not None else None
        if doc is None:
            return None
        window = self.context.window
        chunk = getattr(window, "chunk", None) if window is not None else None
        return chunk if chunk is not None else getattr(doc, "chunk", None)

    def _view(self):
        window = self.context.window if self.context is not None else None
        return getattr(window, "ortho_view", None) if window is not None else None

    def _drawings(self, chunk) -> list:
        """The free drawings of the plan (their polygons can be the area of a map); none with an older program."""
        getter = getattr(self.context, "free_drawings", None)
        if getter is None:
            return []
        try:
            return [d for d in getter(chunk) if d.get("kind") == "polygon"]
        except Exception:  # noqa: BLE001 - no drawing: the other areas
            return []

    def _say(self, title: str, text: str, kind: str = "info") -> None:
        window = self.context.window if self.context else None
        if window is None:
            print(f"{title}: {text}")
            return
        from pyarchinit_photogrammetry.gui.dialogs import message

        if hasattr(window, "log_pane"):
            (window.log_pane.warning if kind == "warning" else window.log_pane.info)(text)
        message(window, kind, title, text)

    def show_pane(self) -> None:
        if self.pane is None:
            self._say(self.title, t("Il pannello c'è solo nella finestra; dalla riga di comando: ppg plugin "
                                    "anomalies run PROGETTO.ppg", "The pane is in the window only; from the command "
                                    "line: ppg plugin anomalies run PROJECT.ppg"))
            return
        if hasattr(self.context, "show_pane"):
            self.context.show_pane(self.pane)
        self.refresh_pane()

    def refresh_pane(self) -> None:
        from . import runs

        if self.pane is None:
            return
        chunk = self._chunk()
        if chunk is None:
            self.pane.set_records([], [], {})
            self.pane.set_masks([], {})
            self.pane.set_areas([("union", t("Unione dei livelli scelti", "Union of the chosen layers"))])
            self.pane.set_runs([])
            self.pane.show_run(None)
            return
        ev, val = runs.evidence_records(chunk, program=True), runs.validation_records(chunk)
        masks = runs.mask_records(chunk)
        self.pane.set_records(ev, val, {r["id"]: runs.title(r) for r in ev + val})
        self.pane.set_masks(masks, {r["id"]: runs.title(r) for r in masks})
        self.pane.set_areas(runs.area_choices(chunk, self._drawings(chunk)))
        self.pane.set_runs(runs.runs(chunk))
        self.select_run(self.pane.current_run())
        if not ev:
            self.pane.set_status(t("Nessun livello di evidenza nel registro: pubblicali con i plugin Sentinel-2, "
                                   "Geofisica o Terreno", "No evidence layer in the register: publish them with the "
                                   "Sentinel-2, Geophysics or Terrain plugins"))

    def select_run(self, run_id) -> None:
        from . import runs

        chunk = self._chunk()
        run = runs.get_run(chunk, run_id) if chunk is not None and run_id else None
        if self.pane is not None:
            self.pane.show_run(run)
            stale = runs.stale_inputs(chunk, run) if run else []
            self.pane.set_status(t(f"Livelli cambiati dopo la mappa: {', '.join(stale)}",
                                   f"Layers changed after the map: {', '.join(stale)}") if stale else "")

    # ------------------------------------------------------------------ the map
    def run_map(self) -> None:
        from . import runs

        chunk = self._chunk()
        if chunk is None or self.pane is None:
            return
        ids = self.pane.selected_ids()
        if not ids:
            self._say(self.title, t("Scegli almeno un livello di evidenza", "Choose at least one evidence layer"),
                      "warning")
            return
        params = self.pane.params()
        depth = self.pane.borehole_depth()
        overrides = self.pane.overrides()
        try:
            # what the run reads from the project, here in the window's thread; the worker reads files only
            prepared = runs.prepare(chunk, ids, self.pane.validation_id() or None, self.pane.selected_masks())
            area = runs.area_of(chunk, self.pane.area_key(), self._drawings(chunk))
        except ValueError as exc:
            self._say(self.title, str(exc), "warning")
            return

        def work(progress):
            return runs.compute_run(chunk, prepared, params, area, overrides, borehole_depth=depth, progress=progress)

        def done(record):
            if isinstance(record, dict):
                runs.commit_run(chunk, record)  # the project changed in the window's thread only
                self.context.mark_modified()
                self._refresh_tree()
                self.refresh_pane()
                self.pane.set_runs(runs.runs(chunk), record["id"])
                self.select_run(record["id"])
                self.draw(record["id"])

        self.context.run(t("Mappa delle anomalie", "Anomaly map"), work, done)

    def draw(self, run_id: str) -> int:
        """The polygons of ``run_id`` in the layer *Anomalie concordanti* of the view; how many."""
        from . import runs

        view, chunk = self._view(), self._chunk()
        if view is None or chunk is None or getattr(view, "tr", None) is None:
            return 0
        if LAYER in view.layers:
            view.remove_layer(LAYER)
        polys = runs.polygons_of(chunk, run_id)
        named = getattr(self.context, "supports", lambda _f: False)("plate-legend")  # the legend of a printed view
        names = {k: (f"Anomalia concordante: {it}", f"Concordant anomaly: {en}") for k, (it, en) in TARGETS.items() if named}
        with view.batch():
            for p in polys:
                for g in getattr(p["geometry"], "geoms", [p["geometry"]]):
                    view.add_polygon(list(g.exterior.coords), label=str(p.get("id") or ""),
                                     color=runs.COLOURS.get(p.get("target"), "#ff7f0e"), fill_alpha=50, layer=LAYER,
                                     attrs={**{k: v for k, v in p.items() if k != "geometry"},
                                            **({"_legend": names[p["target"]]} if p.get("target") in names else {})})
        return len(polys)

    def export_dialog(self, run_id: str) -> None:
        from PySide6.QtWidgets import QFileDialog

        from . import runs

        chunk = self._chunk()
        if chunk is None:
            return
        path, _ = QFileDialog.getSaveFileName(self.context.window, t("Esporta le anomalie", "Export the anomalies"),
                                              f"anomalie_{run_id}.gpkg", "GeoPackage (*.gpkg)")
        if path:
            runs.export_gpkg(chunk, run_id, path)
            self._say(self.title, t(f"Anomalie esportate in {path}", f"Anomalies exported to {path}"))

    def remove_dialog(self, run_id: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        from pyarchinit_photogrammetry.gui.dialogs import message

        from . import runs

        chunk = self._chunk()
        if chunk is None:
            return
        yes = QMessageBox.StandardButton.Yes
        if message(self.context.window, "question", self.title,
                   t(f"Eliminare la mappa {run_id} e i suoi file?", f"Delete the map {run_id} and its files?"),
                   buttons=yes | QMessageBox.StandardButton.No) != yes:
            return
        runs.remove_run(chunk, run_id)
        self._refresh_tree()
        view = self._view()
        if view is not None and LAYER in view.layers:
            view.remove_layer(LAYER)
        self.context.mark_modified()
        self.refresh_pane()

    def site_toggled(self, run_id: str, on: bool) -> None:
        """The web site for ``run_id``: on only after the user confirms the warning about illicit digging."""
        from . import runs

        chunk = self._chunk()
        if chunk is None:
            return
        if on:
            from PySide6.QtWidgets import QMessageBox

            from pyarchinit_photogrammetry.gui.dialogs import message

            yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
            answer = message(self.context.window, "warning", t("Pubblica le anomalie", "Publish the anomalies"),
                             site_warning() + "\n\n" + t("Pubblicarle comunque sul sito web?",
                                                         "Publish them on the web site all the same?"),
                             buttons=yes | no, default=no)
            if answer != yes:
                self.pane.revert_site(False)
                return
        runs.set_site_publish(chunk, run_id, on)
        self.context.mark_modified()

    # ------------------------------------------------------------------ the project's tree
    def _refresh_tree(self) -> None:
        if hasattr(self.context, "refresh_tree"):
            self.context.refresh_tree()

    def _open_run(self, run_id: str) -> None:
        self.show_pane()
        if self.pane is not None:
            self.pane.set_runs(self.pane_runs(), run_id)
            self.select_run(run_id)
        self.draw(run_id)

    def pane_runs(self) -> list:
        from . import runs

        return runs.runs(self._chunk())

    def _tree_items(self, chunk) -> list[dict]:
        """The *Mappa delle anomalie* node of a chunk: one item per map (double click: shown; menu: show, export,
        delete). Nothing for a chunk without maps. Reads ``chunk.meta`` only."""
        from functools import partial

        from . import runs

        maps = runs.runs(chunk)
        if not maps:
            return []
        children = []
        for r in maps:
            n = len(r.get("polygons") or [])
            children.append({
                "label": t(f"{r['id']}: {n} anomalie", f"{r['id']}: {n} anomalies"), "icon": "index",
                "tooltip": t(f"Fatta il {str(r.get('made', ''))[:16].replace('T', ' ')}, cella {r.get('cell', 0):.2f} m",
                             f"Made on {str(r.get('made', ''))[:16].replace('T', ' ')}, cell {r.get('cell', 0):.2f} m"),
                "activate": partial(self._open_run, r["id"]),
                "actions": [(t("Mostra", "Show"), partial(self._open_run, r["id"])),
                            (t("Esporta GeoPackage...", "Export GeoPackage..."), partial(self.export_dialog, r["id"])),
                            (t("Elimina", "Delete"), partial(self.remove_dialog, r["id"]))]})
        return [{"label": t("Mappa delle anomalie", "Anomaly map"), "icon": "index", "children": children,
                 "expanded": True}]

    # ------------------------------------------------------------------ exports, site
    def _export(self, chunk, path, progress=None):
        from . import runs

        all_runs = runs.runs(chunk)
        if not all_runs:
            raise ValueError(t("Nessuna mappa delle anomalie in questo chunk", "No anomaly map in this chunk"))
        current = self.pane.current_run() if self.pane is not None else None
        if progress:
            progress(0.5, t("Anomalie concordanti", "Concordant anomalies"))
        return runs.export_gpkg(chunk, current or all_runs[-1]["id"], path)

    def site(self, chunk) -> list:
        """The web site: the polygons of the runs the user chose to publish; nothing by default."""
        from . import runs

        return runs.site_contributions(chunk)

    # ------------------------------------------------------------------ command line
    @staticmethod
    def _parser() -> argparse.ArgumentParser:
        from . import engine

        parser = argparse.ArgumentParser(prog="ppg plugin anomalies",
                                         description="The anomaly map of a chunk from the evidence layers of the "
                                                     "register of the layers.")
        sub = parser.add_subparsers(dest="what", required=True)
        sub.add_parser("layers", help="the evidence, mask and validation layers of the register")
        r = sub.add_parser("run", help="compute an anomaly map")
        r.add_argument("--layers", help="evidence layer ids, comma separated (default: all)")
        r.add_argument("--z", type=float, default=engine.Z_MIN, help="least robust z per source (2.0)")
        r.add_argument("--c", type=float, default=engine.C_MIN, help="least concordance (0.5)")
        r.add_argument("--n", type=int, default=engine.N_MIN, help="least agreeing sources (2)")
        r.add_argument("--cell", type=float, default=None, help="cell in metres (default: the finest source's)")
        r.add_argument("--min-area", type=float, default=engine.MIN_AREA_M2, help="least polygon area m2 (4)")
        r.add_argument("--targets", default="wall,ditch", help="wall, ditch or both (default)")
        r.add_argument("--validation", default="auto", help="validation layer id, auto (default) or none")
        r.add_argument("--depth", type=float, default=None,
                       help="a borehole is positive when an archaeological unit begins within this depth (default: "
                            "the max_depth of the validation record, else 2 m)")
        r.add_argument("--area", default="union",
                       help="union of the layers (default), products (extent of the DEM or orthophoto), "
                            "drawing:<id> (a polygon of the plan drawings) or x0,y0,x1,y1")
        r.add_argument("--masks", default=None, help="mask layer ids, comma separated, or none (default: all)")
        sub.add_parser("list", help="the anomaly maps of the chunk")
        e = sub.add_parser("export", help="the polygons of a map into a GeoPackage")
        e.add_argument("run")
        e.add_argument("out")
        s = sub.add_parser("site", help="publish a map on the web site (on) or not (off, the default)")
        s.add_argument("run")
        s.add_argument("state", choices=("on", "off"))
        s.add_argument("--yes", action="store_true", help="confirm the warning about illicit digging (needed for on)")
        d = sub.add_parser("remove", help="delete a map and its files")
        d.add_argument("run")
        return parser

    @staticmethod
    def _project_args(args):
        """``ppg plugin anomalies WHAT PROJECT.ppg ...``: the project right after the subcommand (or ``--project``)
        and ``--chunk`` taken out of the arguments; without a project, the document the program has open."""
        args = [str(a) for a in args]
        rest, project, label, i = [], None, None, 0
        while i < len(args):
            a = args[i]
            if a in ("--project", "--chunk") and i + 1 < len(args):
                project, label = (args[i + 1], label) if a == "--project" else (project, args[i + 1])
                i += 2
                continue
            if project is None and i == 1 and a.lower().endswith(".ppg"):
                project = a
            else:
                rest.append(a)
            i += 1
        return rest, project, label

    def _open(self, project, label):
        if project:
            import pyarchinit_photogrammetry as ppg

            doc = ppg.Document.open(project)
            if self.context is not None:
                self.context.app.document = doc
            chunk = next((c for c in doc.chunks if c.label == label), None) if label else doc.chunk
            return doc, chunk
        doc = self.context.app.document if self.context is not None else None
        chunk = self._chunk()
        if chunk is not None and label:
            chunk = next((c for c in doc.chunks if c.label == label), None)
        return doc, chunk

    def command(self, *args) -> int:
        from . import engine, runs

        if not self.enabled:
            print("the program has no register of the layers (2.2.0)")
            return 1
        rest, project, label = self._project_args(args)
        ns = self._parser().parse_args(rest)
        doc, chunk = self._open(project, label)
        if chunk is None:
            print("no chunk: give the project, ppg plugin anomalies WHAT PROJECT.ppg ...")
            return 1
        changed = False
        try:
            if ns.what == "layers":
                for role, recs in (("evidence", runs.evidence_records(chunk)), ("mask", runs.mask_records(chunk)),
                                   ("validation", runs.validation_records(chunk))):
                    for r in recs:
                        quantity = (r.get("evidence") or {}).get("quantity", "")
                        group = runs.group_of(r) if role == "evidence" else ""
                        print(f"{role:10} {r['id']:40} {group:28} {quantity}")
            elif ns.what == "run":
                params = engine.Params(z_min=ns.z, c_min=ns.c, n_min=ns.n, cell=ns.cell, min_area_m2=ns.min_area,
                                       targets=tuple(x.strip() for x in ns.targets.split(",") if x.strip()))
                ids = [x.strip() for x in ns.layers.split(",") if x.strip()] if ns.layers else None
                validation = None if ns.validation.lower() == "none" else ns.validation
                masks = None if ns.masks is None else (
                    [] if ns.masks.lower() == "none" else [x.strip() for x in ns.masks.split(",") if x.strip()])
                area = runs.area_of(chunk, ns.area, self._drawings(chunk) if self.context is not None else [])
                rec = runs.run(chunk, ids, params, area=area, validation=validation, masks=masks,
                               borehole_depth=ns.depth, progress=_stderr_progress)
                print(json.dumps(rec, indent=1, ensure_ascii=False, default=str))
                changed = True
            elif ns.what == "list":
                print(json.dumps([{k: r.get(k) for k in ("id", "made", "cell", "polygons", "site_publish")}
                                  for r in runs.runs(chunk)], indent=1, ensure_ascii=False, default=str))
            elif ns.what == "export":
                print(runs.export_gpkg(chunk, ns.run, ns.out))
            elif ns.what == "site":
                if ns.state == "on":
                    print(f"warning: {site_warning()}")
                    if not ns.yes:
                        print("not published: add --yes to publish all the same")
                        return 1
                runs.set_site_publish(chunk, ns.run, ns.state == "on")
                changed = True
            elif ns.what == "remove":
                if not runs.remove_run(chunk, ns.run):
                    print(f"no map {ns.run}")
                    return 1
                changed = True
        except ValueError as exc:
            print(exc)
            return 1
        if changed and project and doc is not None:
            doc.save()
        return 0
