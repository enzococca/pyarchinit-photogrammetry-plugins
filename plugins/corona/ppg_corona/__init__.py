"""CORONA - a plugin of pyarchinit-photogrammetry (2.2.0 or later): historical orthophotos and DEMs from the
declassified CORONA KH-4, KH-4A and KH-4B stereo scans, site by site, with NASA Ames Stereo Pipeline.

* the *CORONA* pane, in steps: Ames Stereo Pipeline (downloaded once into a folder without spaces), the scans and
  their fore/aft pair, the box of the site (a few km), the reference DEM (Copernicus GLO-30 or your own), the
  processing in the background (cancellable, resumable), the products with their accuracy;
* ``ppg plugin corona status|install|scans|run|list|clean|remove ...``;
* the runs in the project's tree; the products in the register of the layers (``corona:<run>_<kind>``).

The chain is in :mod:`.chain`, the runs of a chunk in :mod:`.project` (``<chunk data>/corona/<run>/``,
``chunk.meta["corona"]``). ASP is a separate program (Apache-2.0), never bundled: :mod:`.asp`.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from pyarchinit_photogrammetry.plugins import Plugin

from .texts import t

__version__ = "0.1.0"
log = logging.getLogger(__name__)
SCAN_SUFFIXES = (".ntf", ".tif", ".tiff", ".img")


def _stderr_progress(fraction: float, message: str = "", _said=[""]) -> None:  # noqa: B006 - the line said last
    """The progress of a command on stderr (a line said once): its stdout is the JSON of the result."""
    line = f"[{fraction * 100:5.1f}%] {message}"
    if line != _said[0]:
        _said[0] = line
        print(line, file=sys.stderr, flush=True)


def box_of(chunk, pair, bounds=None, crs=None, centre=None, size_km=(8.0, 8.0)):
    """The box of the site: ``bounds`` (xmin, ymin, xmax, ymax in ``crs``, default the system of the products) or
    ``centre`` (lon, lat) with ``size_km``. The products are made in the chunk's system when it is projected,
    else in the UTM zone of the site."""
    from . import area

    if centre is None:
        lon, lat = pair.forward.footprint.intersection(pair.aft.footprint).centroid.coords[0]
    else:
        lon, lat = centre
    system = area.processing_crs(getattr(chunk, "crs", None), lon, lat)
    if bounds is not None:
        code = area.horizontal_code(crs) if crs else system
        if code is None:  # a system the products cannot be made in: the box around it in UTM
            from pyproj import Transformer

            tr = Transformer.from_crs(area._horizontal(area._crs(crs)), area._crs(system), always_xy=True)
            bounds, code = tr.transform_bounds(*bounds, densify_pts=21), system
        return area.box_from_bounds(*bounds, crs=code)
    w = float(size_km[0]) * 1000.0
    h = float(size_km[1] if len(size_km) > 1 else size_km[0]) * 1000.0
    return area.box_from_centre(lon, lat, w, h, system)


def scans_in(paths) -> tuple[list, list[str]]:
    """The CORONA scans among ``paths`` (files or folders) and the problems of those that could not be read."""
    from . import scans

    found, problems = [], []
    for p in map(Path, paths):
        files = sorted(x for x in p.iterdir() if x.suffix.lower() in SCAN_SUFFIXES) if p.is_dir() else [p]
        for f in files:
            if p.is_dir() and scans.parse_name(f) is None:
                continue
            try:
                found.append(scans.read_scan(f))
            except Exception as exc:  # noqa: BLE001 - said, the others kept
                problems.append(f"{f.name}: {exc}")
    return found, problems


class CoronaPlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = "CORONA"
        self.description = t("Ortofoto e DEM storici dalle scansioni stereo CORONA KH-4/4A/4B, sito per sito, con "
                             "Ames Stereo Pipeline; l'accuratezza misurata sul terreno stabile",
                             "Historical orthophotos and DEMs from the CORONA KH-4/4A/4B stereo scans, site by site, "
                             "with Ames Stereo Pipeline; the accuracy measured on stable ground")
        self.context = None
        self.pane = None
        self.scans: list = []

    # ------------------------------------------------------------------ activation
    def activate(self, context) -> None:
        from . import asp

        self.context = context
        asp.configure(context)
        context.add_action(t("CORONA: ortofoto e DEM storici", "CORONA: historical orthophotos and DEMs"),
                           self.show_pane, tip=t("Il pannello CORONA", "The CORONA pane"))
        context.add_action(t("Installa Ames Stereo Pipeline", "Install Ames Stereo Pipeline"), self.install,
                           processing=True)
        context.add_command("corona", self.command,
                            help="CORONA stereo scans: status, install, scans, run, list, clean, remove")
        if context.window is not None:
            self._install_pane()
            if hasattr(context, "on_refresh"):
                context.on_refresh(self.refresh_pane)
        if hasattr(context, "add_tree_items"):
            context.add_tree_items(self._tree_items)

    def deactivate(self) -> None:
        self.pane = None

    def _install_pane(self) -> None:
        from .pane import CoronaPane

        self.pane = p = CoronaPane()
        if hasattr(self.context, "add_pane"):
            self.context.add_pane(p, "CORONA", "relief", area="right")
        p.install_requested.connect(self.install)
        p.add_scans_requested.connect(self.add_scans_dialog)
        p.pair_changed.connect(lambda _k: self.check_area())
        p.area_changed.connect(self.check_area)
        p.draw_requested.connect(self.draw_area)
        p.reference_file_requested.connect(self.reference_dialog)
        p.process_requested.connect(self.process)
        p.show_requested.connect(self.show_product)
        p.resume_requested.connect(self.resume_run)
        p.clean_requested.connect(self.clean_run)
        p.remove_requested.connect(self.remove_run_dialog)
        self.refresh_pane()

    # ------------------------------------------------------------------ helpers
    def _chunk(self):
        doc = self.context.app.document if self.context is not None else None
        return getattr(doc, "chunk", None) if doc is not None else None

    def _say(self, text: str, kind: str = "info") -> None:
        window = self.context.window if self.context else None
        if window is None:
            print(f"CORONA: {text}", file=sys.stderr)
            return
        from pyarchinit_photogrammetry.gui.dialogs import message

        message(window, kind, "CORONA", text)

    def _modified(self) -> None:
        self.context.mark_modified()
        if hasattr(self.context, "refresh_tree"):
            try:
                self.context.refresh_tree()
            except Exception:  # noqa: BLE001 - the tree is filled again at the next refresh
                pass

    def show_pane(self) -> None:
        if self.pane is None:
            self._say(t("Il pannello c'è solo nella finestra; dalla riga di comando: ppg plugin corona run ...",
                        "The pane is in the window only; from the command line: ppg plugin corona run ..."))
            return
        if hasattr(self.context, "show_pane"):
            self.context.show_pane(self.pane)
        self.refresh_pane()

    def refresh_pane(self) -> None:
        from . import asp, project

        if self.pane is None:
            return
        line, tip = asp.status_text()
        self.pane.set_asp(line, tip, can_install=asp.can_install(),
                          ready=asp.find() is not None and asp.problem_of(asp.find()) is None)
        chunk = self._chunk()
        records = project.runs(chunk)
        self.pane.set_runs(records, [project.summary_line(r) for r in records])
        dem = getattr(chunk, "dem_path", None) if chunk is not None else None
        self.pane.set_chunk_dem(bool(dem is not None and Path(dem).exists()
                                     and str(getattr(chunk, "crs", "") or "LOCAL").upper() != "LOCAL"))

    # ------------------------------------------------------------------ ASP
    def install(self) -> None:
        from . import asp

        problem = asp.unsupported()
        if problem:
            self._say(problem, "warning")
            return
        root, fallback = asp.install_root()
        if fallback:
            self._say(t(f"Il percorso della cartella del plugin contiene spazi, con cui ASP non funziona: lo installo "
                        f"in {root}.", f"The path of the plugin's folder has spaces, where ASP cannot work: it goes "
                        f"into {root}."))
        self.context.run(t("Installa Ames Stereo Pipeline", "Install Ames Stereo Pipeline"),
                         lambda p: asp.install(p, root), lambda _b: self.refresh_pane())

    # ------------------------------------------------------------------ scans and area
    def add_scans_dialog(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        paths, _ = QFileDialog.getOpenFileNames(self.context.window, t("Scansioni CORONA", "CORONA scans"), "",
                                                "CORONA (*.ntf *.NTF *.tif *.tiff *.img);;*")
        if paths:
            self.add_scans(paths)

    def add_scans(self, paths) -> list:
        from . import scans

        found, problems = scans_in(paths)
        for s in found:
            self.scans = [x for x in self.scans if x.path != s.path] + [s]
        pairs = scans.find_pairs(self.scans)
        if self.pane is not None:
            self.pane.set_scans([s.summary() for s in self.scans], [p.summary() for p in pairs])
            self.check_area()
        if problems:
            self._say("\n".join(problems), "warning")
        return pairs

    def pair(self):
        from . import scans

        pairs = scans.find_pairs(self.scans)
        k = self.pane.pair_index() if self.pane is not None else 0
        return pairs[k] if 0 <= k < len(pairs) else None

    def box(self, pair):
        v = self.pane.area_values()
        if v.get("bounds"):
            return box_of(self._chunk(), pair, bounds=v["bounds"], crs=v.get("crs"))
        centre = (v["lon"], v["lat"]) if v.get("lon") is not None else None
        return box_of(self._chunk(), pair, centre=centre, size_km=(v["width_km"], v["height_km"]))

    def check_area(self):
        from . import area

        if self.pane is None:
            return None
        pair = self.pair()
        if pair is None:
            self.pane.set_area_check([], [])
            return None
        try:
            box = self.box(pair)
        except Exception as exc:  # noqa: BLE001 - shown in the pane
            self.pane.set_area_check([str(exc)], [])
            return None
        problems, warnings = area.check_box(box, pair)
        self.pane.set_area_check(problems, warnings, box)
        return box

    def draw_area(self) -> None:
        """The box dragged on the 2D view, in the coordinates of a projected chunk."""
        from . import area

        chunk = self._chunk()
        crs = str(getattr(chunk, "crs", "") or "")
        if chunk is None or not crs or crs.upper() == "LOCAL" or not area._in_metres(crs):
            self._say(t("Il riquadro si disegna solo su un chunk in un sistema proiettato (UTM): altrimenti indica il "
                        "centro in longitudine e latitudine.", "The box can be drawn only on a chunk in a projected "
                        "system (UTM): else give its centre in longitude and latitude."))
            return

        def finished(points):
            xs = [float(q[0]) for q in points]
            ys = [float(q[1]) for q in points]
            self.pane.set_bounds((min(xs), min(ys), max(xs), max(ys)), crs)
            self.check_area()

        if not self.context.request_polygon(finished, hint=t("Disegna il riquadro del sito", "Draw the box of the site")):
            self._say(t("Non c'è una vista 2D su cui disegnare", "There is no 2D view to draw on"))

    def reference_dialog(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(self.context.window, t("DEM di riferimento", "Reference DEM"), "",
                                              "GeoTIFF (*.tif *.tiff);;*")
        if path:
            self.pane.set_reference_file(path)

    # ------------------------------------------------------------------ processing
    def process(self) -> None:
        from . import area, asp

        chunk = self._chunk()
        pair = self.pair() if self.pane is not None else None
        if chunk is None or pair is None:
            self._say(t("Servono un progetto aperto e una coppia di fotogrammi avanti/indietro.",
                        "An open project and a fore/aft pair are needed."), "warning")
            return
        problem = asp.unsupported()
        if problem:
            self._say(problem, "warning")
            return
        try:
            box = self.box(pair)
        except Exception as exc:  # noqa: BLE001
            self._say(str(exc), "warning")
            return
        problems, _warnings = area.check_box(box, pair)
        if problems:
            self._say("\n".join(problems), "warning")
            return
        ref = self.pane.reference()
        if ref.get("kind") == "chunk":
            ref = {"kind": "file", "path": str(chunk.dem_path), "datum": ref.get("datum", "egm2008")}
        config = {"forward": str(pair.forward.path), "aft": str(pair.aft.path), "box": box.to_dict(),
                  "reference": ref, "distortion": self.pane.distortion(), "date": self.pane.date() or None}
        self.start(chunk, pair, config)

    def start(self, chunk, pair, config: dict, work_root=None):
        """A new run of ``pair`` with ``config`` in ``chunk``: recorded, then processed with :meth:`Context.run`."""
        from . import project

        run_id = project.new_id(chunk)
        work = project.work_dir(chunk, run_id, work_root or self.context.settings.get("work_root"))
        record = project.record_for(chunk, run_id, config, pair.forward, pair.aft, work)
        try:
            project.make_work(chunk, record)
        except OSError as exc:
            self._say(str(exc), "warning")
            return None
        project.add_run(chunk, record)
        self._modified()
        self.refresh_pane()  # the run is listed at once: stopped, it can be resumed
        return self.resume(chunk, record, config)

    def resume_run(self, run_id: str):
        """Go on with a run stopped or failed, from the step it had reached."""
        from . import project

        chunk = self._chunk()
        record = project.get_run(chunk, run_id) if chunk is not None else None
        if record is None or record.get("status") == "done":
            return None
        if not project.is_ours(chunk, record):
            try:  # its folder is gone: from the start
                project.make_work(chunk, record)
            except OSError as exc:
                self._say(str(exc), "warning")
                return None
        return self.resume(chunk, record, record["config"])

    def resume(self, chunk, record: dict, config: dict | None = None):
        from . import chain, project

        cache = Path(self.context.data_dir) / "cache"
        work = project.work_of(chunk, record)

        def job(progress):
            run = chain.Run(work, config, cache=cache)
            return run, run.execute(progress)

        def done(out):
            if not out:
                return
            run, results = out
            project.commit(chunk, record, results, run.real / "products", run.steps)
            self._modified()
            self.refresh_pane()
            if self.context.window is not None:
                self.show_product(record["id"], "dem10")
                bar = getattr(self.context.window, "statusBar", None)
                if callable(bar):
                    bar().showMessage(project.summary_line(record), 20000)

        return self.context.run(t("CORONA: DEM e ortofoto", "CORONA: DEM and orthophoto"), job, done)

    def show_product(self, run_id: str, kind: str = "dem10") -> bool:
        from . import project

        chunk = self._chunk()
        record = project.get_run(chunk, run_id) if chunk is not None else None
        path = project.product_path(chunk, record, kind) if record else None
        if path is None or not path.exists():
            return False
        return bool(self.context.show_raster("ortho" if kind == "ortho" else "dem", chunk=chunk, path=path))

    def clean_run(self, run_id: str) -> None:
        freed = self._clean(self._chunk(), run_id)
        if freed is not None:
            self._modified()
            self.refresh_pane()
            self._say(t(f"File di lavoro rimossi: {freed / 1e9:.1f} GB", f"Work files removed: {freed / 1e9:.1f} GB"))

    @staticmethod
    def _clean(chunk, run_id: str):
        from . import chain, project

        record = project.get_run(chunk, run_id) if chunk is not None else None
        if record is None or not project.is_ours(chunk, record):
            return None
        freed = chain.Run(project.work_of(chunk, record)).remove_work()
        record["work_removed"] = True
        return freed

    def remove_run_dialog(self, run_id: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        from pyarchinit_photogrammetry.gui.dialogs import message

        from . import project

        chunk = self._chunk()
        if chunk is None:
            return
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        if message(self.context.window, "question", "CORONA",
                   t(f"Rimuovere {run_id} con i suoi prodotti e i file di lavoro?",
                     f"Remove {run_id} with its products and work files?"), buttons=yes | no, default=no) == yes:
            project.remove_run(chunk, run_id)
            self._modified()
            self.refresh_pane()

    # ------------------------------------------------------------------ the project's tree
    def _tree_items(self, chunk) -> list[dict]:
        from . import project
        from .texts import lang

        items = []
        for r in project.runs(chunk):
            children = [{"label": project.product_label(k), "icon": "ortho" if k == "ortho" else "dem",
                         "tooltip": project.note(r, lang()),
                         "activate": (lambda rid=r["id"], kk=k: self.show_product(rid, kk))}
                        for k in (r.get("products") or {})]
            resume = [] if r.get("status") == "done" else [(t("Riprendi", "Resume"),
                                                            lambda rid=r["id"]: self.resume_run(rid))]
            items.append({"label": r.get("label") or r["id"], "icon": "dem", "tooltip": project.summary_line(r),
                          "children": children,
                          "actions": resume + [(t("Rimuovi i file di lavoro", "Remove the work files"),
                                       lambda rid=r["id"]: self.clean_run(rid))]})
        return [{"label": "CORONA", "icon": "dem", "children": items}] if items else []

    # ------------------------------------------------------------------ command line
    def command(self, *argv) -> int:
        parser = argparse.ArgumentParser(prog="ppg plugin corona",
                                         description="Historical DEMs and orthophotos from CORONA stereo scans (ASP)")
        sub = parser.add_subparsers(dest="what", required=True)
        sub.add_parser("status", help="Ames Stereo Pipeline: found or not, which version")
        sub.add_parser("install", help="download Ames Stereo Pipeline")
        s = sub.add_parser("scans", help="the scans given (files or folders) and their fore/aft pairs")
        s.add_argument("paths", nargs="+")
        r = sub.add_parser("run", help="process a fore/aft pair over a box; the products go into the project")
        r.add_argument("project")
        r.add_argument("--forward", help="the forward scan (not with --resume)")
        r.add_argument("--aft", help="the aft scan (not with --resume)")
        g = r.add_mutually_exclusive_group()
        g.add_argument("--box", nargs=4, type=float, metavar=("XMIN", "YMIN", "XMAX", "YMAX"))
        g.add_argument("--centre", nargs=2, type=float, metavar=("LON", "LAT"))
        r.add_argument("--size", nargs="+", type=float, default=[8.0], help="km: width [height] around the centre")
        r.add_argument("--crs", help="the system of --box (default: the chunk's when projected, else UTM)")
        r.add_argument("--reference", help="a DEM of your own (GeoTIFF) for the box; default Copernicus GLO-30")
        r.add_argument("--datum", default="egm2008", choices=("egm2008", "egm96", "ellipsoid"),
                       help="the heights of --reference")
        r.add_argument("--distortion", action=argparse.BooleanOptionalAction, default=False,
                       help="correct the film distortion (jitter_solve; experimental, off by default)")
        r.add_argument("--date", help="the date of the photographs (YYYY-MM-DD, from the USGS metadata)")
        r.add_argument("--work", help="a folder for the work files (default: inside the project)")
        r.add_argument("--chunk", help="the label of the chunk (default: the active one)")
        r.add_argument("--resume", metavar="RUN", help="go on with a run stopped before its end")
        for name in ("list", "clean", "remove"):
            c = sub.add_parser(name, help={"list": "the runs of the project", "clean": "remove the work files of a run",
                                           "remove": "remove a run with its products"}[name])
            c.add_argument("project")
            c.add_argument("--chunk")
            if name != "list":
                c.add_argument("run")
        a = parser.parse_args([str(x) for x in argv])
        return getattr(self, f"_cmd_{a.what}")(a)

    def _cmd_status(self, a) -> int:
        from . import asp

        line, tip = asp.status_text()
        b, ver = asp.where()
        print(json.dumps({"status": line, "folder": tip, "found": b is not None, "version": ver,
                          "release": asp.VERSION}, indent=1))
        return 0

    def _cmd_install(self, a) -> int:
        from . import asp

        problem = asp.unsupported()
        if problem:
            print(problem, file=sys.stderr)
            return 2
        root, fallback = asp.install_root()
        if fallback:
            print(f"the plugin's folder has spaces in its path: ASP goes into {root}", file=sys.stderr)
        b = asp.install(_stderr_progress, root)
        print(json.dumps({"bin": str(b), "version": asp.version(b)}))
        return 0

    def _cmd_scans(self, a) -> int:
        from . import scans

        found, problems = scans_in(a.paths)
        for p in problems:
            print(p, file=sys.stderr)
        print(json.dumps({"scans": [s.summary() for s in found],
                          "pairs": [p.summary() for p in scans.find_pairs(found)]}, indent=1))
        return 0

    @staticmethod
    def _open(path: str, label: str | None = None):
        from pyarchinit_photogrammetry.core.document import Document

        doc = Document.open(path)
        chunk = doc.chunk_by_label(label) if label else doc.chunk
        if chunk is None:
            raise SystemExit("the project has no chunk")
        return doc, chunk

    def _cmd_run(self, a) -> int:
        from . import area, chain, project, scans

        doc, chunk = self._open(a.project, a.chunk)
        if a.resume:
            record = project.get_run(chunk, a.resume)
            if record is None:
                print(f"no run {a.resume}", file=sys.stderr)
                return 2
            if record.get("status") == "done":
                print(f"{a.resume} is finished", file=sys.stderr)
                return 2
            if not project.is_ours(chunk, record):
                project.make_work(chunk, record)
            config = record["config"]
        else:
            if not (a.forward and a.aft):
                print("--forward and --aft are needed (or --resume RUN)", file=sys.stderr)
                return 2
            fwd, aft = scans.read_scan(a.forward), scans.read_scan(a.aft)
            pair = scans.Pair(fwd, aft, scans.overlap_of(fwd, aft))
            if a.box:
                box = box_of(chunk, pair, bounds=a.box, crs=a.crs)
            else:
                box = box_of(chunk, pair, centre=a.centre, size_km=a.size)
            problems, warnings = area.check_box(box, pair)
            for w in warnings:
                print(f"warning: {w}", file=sys.stderr)
            if problems:
                print("\n".join(problems), file=sys.stderr)
                return 2
            ref = ({"kind": "file", "path": str(Path(a.reference).resolve()), "datum": a.datum} if a.reference
                   else {"kind": "copernicus"})
            config = {"forward": str(fwd.path.resolve()), "aft": str(aft.path.resolve()), "box": box.to_dict(),
                      "reference": ref, "distortion": bool(a.distortion), "date": a.date}
            run_id = project.new_id(chunk)
            work = project.work_dir(chunk, run_id, a.work)
            record = project.record_for(chunk, run_id, config, fwd, aft, work)
            project.make_work(chunk, record)
            project.add_run(chunk, record)
            doc.save()
        run = chain.Run(project.work_of(chunk, record), config, cache=Path(self.context.data_dir) / "cache")
        results = run.execute(_stderr_progress)
        project.commit(chunk, record, results, run.real / "products", run.steps)
        doc.save()
        print(json.dumps({"id": record["id"], "label": record["label"], "products": record["products"],
                          "accuracy": project.accuracy(results), "seconds": record.get("seconds"),
                          "note": project.note(record, "en")}, indent=1))
        return 0

    def _cmd_list(self, a) -> int:
        from . import project

        _doc, chunk = self._open(a.project, a.chunk)
        print(json.dumps([{"id": r["id"], "label": r.get("label"), "status": r.get("status"),
                           "accuracy": project.accuracy(r.get("results") or {}), "products": r.get("products")}
                          for r in project.runs(chunk)], indent=1))
        return 0

    def _cmd_clean(self, a) -> int:
        doc, chunk = self._open(a.project, a.chunk)
        freed = self._clean(chunk, a.run)
        if freed is None:
            print(f"no work files for {a.run}", file=sys.stderr)
            return 2
        doc.save()
        print(json.dumps({"freed_gb": round(freed / 1e9, 2)}))
        return 0

    def _cmd_remove(self, a) -> int:
        from . import project

        doc, chunk = self._open(a.project, a.chunk)
        if not project.remove_run(chunk, a.run):
            print(f"no run {a.run}", file=sys.stderr)
            return 2
        doc.save()
        return 0
