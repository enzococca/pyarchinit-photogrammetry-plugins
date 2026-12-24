"""VirtualP - a plugin of pyarchinit-photogrammetry: live presentations of an excavation with hand gestures and voice,
from the data of the project.

* *Plugin > VirtualP > Presenta in VirtualP*: the units of the active chunk (their proxies) become a presentation,
  opened in the browser;
* *Plugin > VirtualP > Apri l'esempio*: an invented tower;
* ``ppg plugin virtualp PROJECT``: the same from the command line.
"""
from __future__ import annotations

import json
import shutil
import webbrowser
from pathlib import Path

from pyarchinit_photogrammetry.plugins import Plugin

from .texts import t

__version__ = "0.1.0"
WEB = Path(__file__).parent / "web"  # the application built from app/ (app/build.sh)
EXAMPLE = Path(__file__).parent / "example"  # an invented tower: model and em.json
EXAMPLE_MODEL = "modelli/torre-esempio"


def no_units() -> str:
    return t("Nel chunk non ci sono volumi delle US da mostrare: creali con il pannello Proxy US.",
             "The chunk has no unit volumes to show: make them with the Proxy US pane.")


class VirtualPPlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = "VirtualP"
        self.description = t("Presentazioni dal vivo di uno scavo, con le mani e con la voce",
                             "Live presentations of an excavation, with hand gestures and voice")
        self.context = None
        self.server = None

    def activate(self, context) -> None:
        self.context = context
        context.add_action(t("Presenta in VirtualP", "Present in VirtualP"), self.present,
                           tip=t("Le ricostruzioni del chunk attivo, da smontare con le mani davanti alla webcam",
                                 "The reconstructions of the active chunk, to take apart with your hands"))
        context.add_action(t("Apri l'esempio", "Open the example"), self.open_example,
                           tip=t("Una torre inventata, per provare i gesti", "An invented tower, to try the gestures"))
        context.add_command("virtualp", self.command, help="prepare the presentation of a project for VirtualP")

    def deactivate(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None

    def _say(self, text: str, kind: str = "warning") -> None:
        from pyarchinit_photogrammetry.gui.dialogs import message

        message(self.context.window, kind, self.title, text)

    def _open(self, root: Path, pid: str) -> str:
        """The builder of ``pid``, served from ``root``: one server, moved when the folder changes."""
        from .server import serve

        if self.server is not None and self.server.presentations != Path(root).resolve():
            self.deactivate()
        if self.server is None:
            self.server = serve(root, web=WEB, extra=self.context.data_dir)
        url = f"{self.server.url}/costruttore.html?p={pid}"
        webbrowser.open(url)
        return url

    # ------------------------------------------------------------------ window
    def present(self) -> None:
        window, doc = self.context.window, self.context.app.document
        if window is None:
            return
        if doc is None or doc.path is None or doc.chunk is None:
            self._say(t("Apri e salva prima un progetto.", "Open and save a project first."))
            return
        from .deck import NothingToShow, generate

        chunk, root, title = doc.chunk, doc.files_dir / "virtualp", doc.path.stem
        pa, sito = getattr(window, "pa", None), str((getattr(doc, "meta", None) or {}).get("sito") or "") or None

        def work(progress):
            progress(0.1, t("preparo la presentazione", "preparing the presentation"))
            try:
                return generate(chunk, root, title, pa, sito)
            except NothingToShow:
                return None

        def done(result) -> None:
            if result is None:
                self._say(no_units())
                return
            pid, notes = result
            self._open(root, pid)
            if notes:
                self._say(t("Non inclusi:\n", "Left out:\n") + "\n".join(notes[:12]), "info")

        self.context.run("VirtualP", work, done)

    def open_example(self) -> None:
        root = self.context.data_dir / "esempio"
        folder = root / "esempio"
        if not (folder / "presentazione.json").is_file():  # kept as it is, with what was done on it
            shutil.copytree(EXAMPLE, folder / EXAMPLE_MODEL, dirs_exist_ok=True)
            title = t("Torre di esempio (inventata)", "Example tower (invented)")
            scene = {"tipo": "modello", "titolo": title, "progetto": EXAMPLE_MODEL, "posto": "sinistra", "schede": {}}
            (folder / "presentazione.json").write_text(
                json.dumps({"titolo": title, "scene": [scene]}, indent=1, ensure_ascii=False), encoding="utf-8")
        self._open(root, "esempio")

    # ------------------------------------------------------------------ command line
    def command(self, *args) -> int:
        import argparse

        import pyarchinit_photogrammetry as ppg

        from .deck import NothingToShow, generate
        from .server import serve

        parser = argparse.ArgumentParser(prog="ppg plugin virtualp",
                                         description="Prepare the presentation of a project for VirtualP.")
        parser.add_argument("project", help="the .ppg project")
        parser.add_argument("--chunk", help="label of the chunk (the active one by default)")
        parser.add_argument("--no-open", action="store_true", help="only write the presentation")
        a = parser.parse_args(list(args))
        try:
            doc = ppg.Document.open(a.project)
            chunk = doc.chunk if not a.chunk else next((c for c in doc.chunks if c.label == a.chunk), None)
            if chunk is None:
                print(f"no chunk {a.chunk or ''} in {a.project}")
                return 2
            root = doc.files_dir / "virtualp"
            pid, notes = generate(chunk, root, doc.path.stem)
        except NothingToShow:
            print(no_units())
            return 2
        except (ValueError, OSError) as exc:
            print(exc)
            return 2
        for note in notes:
            print(note)
        print(root / pid)
        if a.no_open:
            return 0
        server = serve(root, web=WEB, extra=self.context.data_dir)
        print(f"{server.url}/costruttore.html?p={pid}\n" + t("Ctrl+C per chiudere.", "Ctrl+C to stop."))
        webbrowser.open(f"{server.url}/costruttore.html?p={pid}")
        try:
            import threading

            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        server.close()
        return 0
