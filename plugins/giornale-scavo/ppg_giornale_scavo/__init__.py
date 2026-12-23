"""Giornale di Scavo - a plugin of pyarchinit-photogrammetry: the RTK points surveyed with the app Giornale di Scavo
(iPhone, Android) into the project.

* *Plugin > Giornale di Scavo > Importa un sito...*: the ZIP the app exports, its points in a table to be checked, then
  targets on their markers, spot heights and finds as 3D points, outlines as stratigraphic units;
* ``ppg plugin giornale-scavo PROJECT SITE.zip``: the same from the command line.
"""
from __future__ import annotations

from pyarchinit_photogrammetry.plugins import Plugin

from .texts import t

__version__ = "0.1.0"


class GiornaleScavoPlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = t("Giornale di Scavo", "Giornale di Scavo")
        self.description = t("I punti RTK dell'app Giornale di Scavo: target, quote, reperti e limiti di US",
                             "The RTK points of the app Giornale di Scavo: targets, heights, finds and unit outlines")
        self.context = None

    def activate(self, context) -> None:
        self.context = context
        context.add_action(t("Importa un sito...", "Import a site..."), self.open_site, processing=True,
                           tip=t("I punti RTK dello ZIP esportato dall'app: target, quote, reperti e limiti di US",
                                 "The RTK points of the ZIP exported by the app: targets, heights, finds and unit outlines"))
        context.add_command("giornale-scavo", self.command, help="import the RTK points of a site of Giornale di Scavo")
        context.on_refresh(self._settle)

    def _settle(self) -> None:
        """Surveyed points stay where they were measured when the georeference of the model changes."""
        from . import place

        doc = self.context.app.document
        chunk = None if doc is None else doc.chunk
        if chunk is not None and place.settle(chunk):
            self.context.mark_modified()
            redraw = getattr(self.context.window, "_draw_free", None)
            if redraw is not None:
                redraw()

    # ------------------------------------------------------------------ window
    def open_site(self) -> None:
        from pyarchinit_photogrammetry.gui.dialogs import message
        from PySide6.QtWidgets import QFileDialog

        window, doc = self.context.window, self.context.app.document
        if window is None:
            return
        if doc is None or doc.chunk is None:
            message(window, "warning", self.title, t("Apri prima un progetto.", "Open a project first."))
            return
        settings = self.context.settings
        path, _filter = QFileDialog.getOpenFileName(window, t("Sito del Giornale di Scavo", "Site of Giornale di Scavo"),
                                                    settings.get("folder", ""), "ZIP (*.zip)")
        if path:
            self.import_file(path)

    def import_file(self, path) -> None:
        from pathlib import Path

        from pyarchinit_photogrammetry.gui.dialogs import message

        from .dialog import SiteDialog
        from .site import SiteError, propose, read_site

        window, chunk = self.context.window, self.context.app.document.chunk
        try:
            site = read_site(path)
        except (SiteError, OSError) as exc:
            message(window, "warning", self.title, str(exc))
            return
        self.context.settings["folder"] = str(Path(path).parent)
        self.context.save_settings()
        if not site.points:
            message(window, "info", self.title, t("Il sito non ha punti con coordinate.",
                                                  "The site has no points with coordinates."))
            return
        dialog = SiteDialog(window, chunk, site, [propose(p) for p in site.points], str(path))
        if dialog.exec() == dialog.DialogCode.Accepted:
            self.apply(chunk, site, dialog.rows, dialog.assumed(), dialog.heights())

    def apply(self, chunk, site, rows, assumed: str = "", heights: str = "ellipsoid") -> None:
        from pyarchinit_photogrammetry.gui.dialogs import message

        from . import place

        window = self.context.window
        self.context.store_drawings()  # the units drawn in the window, before others join them in the project
        try:
            job = place.Import(chunk, site, rows, assumed, heights)
            job.targets()
        except ValueError as exc:  # SiteError, and the grid of a geoid that is missing
            message(window, "warning", self.title, str(exc))
            return

        def fit(progress):
            progress(0.1, t("georeferenziazione", "georeference"))
            try:
                chunk.update_transform()
            except Exception as exc:  # noqa: BLE001 - said in the report: the coordinates are in the markers anyway
                return str(exc)
            return ""

        def done(error="") -> None:
            if error:
                job.report["fit_error"] = error
            report = job.drawings()
            for name in ("_reload_drawings", "_draw_free", "refresh_all"):
                method = getattr(window, name, None)
                if method is not None:
                    method()
            self.context.mark_modified()
            message(window, "info", self.title, place.describe(report))

        if job.fit:
            self.context.run(t("Georeferenziazione sui target", "Georeference on the targets"), fit, done)
        else:
            done()

    # ------------------------------------------------------------------ command line
    def command(self, *args) -> int:
        import argparse

        import pyarchinit_photogrammetry as ppg

        from . import place
        from .site import propose, read_site

        parser = argparse.ArgumentParser(prog="ppg plugin giornale-scavo",
                                         description="Import the RTK points of a site of Giornale di Scavo.")
        parser.add_argument("project", help="the .ppg project")
        parser.add_argument("site", help="the ZIP exported by the app")
        parser.add_argument("--chunk", help="label of the chunk (the active one by default)")
        parser.add_argument("--crs", default="", help="system of the points that do not declare one, as EPSG:6706")
        parser.add_argument("--sea-level", action="store_true",
                            help="the heights of the receiver above the sea, not those above the ellipsoid")
        parser.add_argument("--all", action="store_true", help="also the points that are not RTK fixed")
        parser.add_argument("--dry-run", action="store_true", help="list the points and what they become; change nothing")
        a = parser.parse_args(list(args))
        try:
            site = read_site(a.site)
            rows = [propose(p) for p in site.points]
            for r in rows:
                r.include = r.include or a.all
            if a.dry_run:
                for r in rows:
                    p = r.point
                    print("\t".join([p.name, r.kind + ("?" if r.guessed else ""), r.target_id or "-",
                                     "-" if r.us is None else f"US {r.us}", p.fix or "-", p.crs or "?",
                                     "" if r.include else t("escluso", "left out")]).rstrip())
                return 0
            doc = ppg.Document.open(a.project)
            chunk = doc.chunk if not a.chunk else next((c for c in doc.chunks if c.label == a.chunk), None)
            if chunk is None:
                print(f"no chunk {a.chunk or ''} in {a.project}")
                return 2
            job = place.Import(chunk, site, rows, a.crs, place.SEA if a.sea_level else place.ELLIPSOID)
            job.targets()
        except (ValueError, OSError) as exc:
            print(exc)
            return 2
        if job.fit:
            try:
                chunk.update_transform()
            except Exception as exc:  # noqa: BLE001 - said in the report
                job.report["fit_error"] = str(exc)
        print(place.describe(job.drawings()))
        doc.save()
        return 1 if job.report.get("fit_error") else 0
