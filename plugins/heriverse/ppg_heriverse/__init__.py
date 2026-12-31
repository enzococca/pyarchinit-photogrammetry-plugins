"""Plugin of pyarchinit-photogrammetry: the EM project as the ZIP Heriverse imports (:mod:`.package`)."""
from __future__ import annotations

from pathlib import Path

from pyarchinit_photogrammetry.plugins import Plugin

from .package import LICENCE, HeriverseError, package

__version__ = "0.1.0"


def t(it: str, en: str) -> str:
    try:
        from pyarchinit_photogrammetry.gui import i18n

        return it if i18n.current() == "it" else en
    except Exception:  # the program without its interface
        return it


def report_text(report: dict, out) -> str:
    lines = [f"{out}", t(f"nello ZIP: {report['proxies']} proxy e {report['survey']} rilievo",
                         f"in the ZIP: {report['proxies']} proxies and {report['survey']} survey")]
    for key, it, en in (("without_epoch", "US senza epoca (non si vedranno)", "units without an epoch (not shown)"),
                        ("without_proxy", "US senza proxy", "units without a proxy"),
                        ("not_in_matrix", "proxy non nella matrice (esclusi)", "proxies not in the matrix (left out)"),
                        ("missing", "file mancanti", "missing files"),
                        ("undated_epochs", "epoche senza anni (il rilievo non si vedra': metti gli anni nella periodizzazione)",
                         "epochs without years (the survey will not show: give them years in the periodisation)")):
        if report[key]:
            names = ", ".join(report[key][:12]) + (" ..." if len(report[key]) > 12 else "")
            lines.append(f"{t(it, en)}: {len(report[key])} ({names})")
    return "\n".join(lines)


class HeriversePlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = "Heriverse"
        self.description = t("Lo ZIP da caricare su Heriverse per pubblicare la scena online",
                             "The ZIP to upload to Heriverse to publish the scene online")
        self.context = None

    def activate(self, context) -> None:
        self.context = context
        context.add_action(t("Crea lo ZIP per Heriverse...", "Make the ZIP for Heriverse..."), self.make_zip)
        context.add_command("heriverse", self.command, help="the Heriverse ZIP of an EM project folder")

    def make_zip(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        from pyarchinit_photogrammetry.gui.dialogs import message

        window = self.context.window
        root = QFileDialog.getExistingDirectory(
            window, t("Cartella del progetto EM (con ppg_scene.json)", "EM project folder (with ppg_scene.json)"),
            self.context.settings.get("root", ""))
        if not root:
            return
        out, _ = QFileDialog.getSaveFileName(window, t("Salva lo ZIP", "Save the ZIP"),
                                             str(Path(root).parent / f"{Path(root).name}-heriverse.zip"), "ZIP (*.zip)")
        if not out:
            return
        self.context.settings["root"] = root
        self.context.save_settings()

        def work(progress):
            try:
                return report_text(package(root, out, progress=progress), out), True
            except HeriverseError as error:
                return str(error), False

        def done(result):
            text, ok = result
            message(window, "info" if ok else "warning", self.title, text)

        self.context.run(t("ZIP per Heriverse", "ZIP for Heriverse"), work, done)

    def command(self, *args) -> int:
        import argparse

        parser = argparse.ArgumentParser(prog="ppg plugin heriverse", description="Heriverse ZIP of an EM project.")
        parser.add_argument("folder", help="the EM project folder (holds ppg_scene.json)")
        parser.add_argument("--emjson", help="the matrix, when EM/ holds more than one")
        parser.add_argument("--out", help="the ZIP (beside the folder by default)")
        parser.add_argument("--license", default=LICENCE, help=f"licence of the scene ({LICENCE})")
        a = parser.parse_args(list(args))
        root = Path(a.folder).resolve()
        out = Path(a.out) if a.out else root.parent / f"{root.name}-heriverse.zip"
        try:
            print(report_text(package(root, out, a.emjson, a.license), out))
        except HeriverseError as error:
            print(error)
            return 2
        return 0
