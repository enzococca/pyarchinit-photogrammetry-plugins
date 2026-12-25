"""VirtualP - a plugin of pyarchinit-photogrammetry: live presentations of an excavation with hand gestures and voice,
from the data of the project.

* *Plugin > VirtualP > Presenta in VirtualP*: the units of the active chunk (their proxies) become a presentation,
  opened in the browser;
* *Plugin > VirtualP > Apri l'esempio*: an invented tower;
* *Plugin > VirtualP > Scarica la voce*: the speech model of the voice commands;
* ``ppg plugin virtualp PROJECT``: the same from the command line.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import webbrowser
import threading
from pathlib import Path

from pyarchinit_photogrammetry.plugins import Plugin

from .texts import t

__version__ = "0.2.1"
WEB = Path(__file__).parent / "web"  # the application built from app/ (app/build.sh)
EXAMPLE = Path(__file__).parent / "example"  # an invented tower: a presentation with model, plan and attachments


def no_units() -> str:
    return t("Nel chunk non ci sono volumi delle US da mostrare: creali con il pannello Proxy US.",
             "The chunk has no unit volumes to show: make them with the Proxy US pane.")


def _mark(value) -> str:
    return hashlib.sha256(value).hexdigest()


def _copy_example(root: Path) -> None:
    """The example in ``root/esempio``; brought up to date with the plugin's one only while nothing was done on it."""
    copy, stamp = root / "esempio", root / ".origine.json"
    shipped = _mark(b"".join(f.relative_to(EXAMPLE).as_posix().encode() + f.read_bytes()
                             for f in sorted(EXAMPLE.rglob("*")) if f.is_file()))

    def deck() -> str:
        data = json.loads((copy / "presentazione.json").read_text(encoding="utf-8"))
        return _mark(json.dumps(data, sort_keys=True).encode())

    if (copy / "presentazione.json").is_file():
        try:
            before = json.loads(stamp.read_text(encoding="utf-8"))
            if before["shipped"] == shipped or before["deck"] != deck():
                return
        except (OSError, ValueError, KeyError, TypeError):
            return  # not known where it comes from: it stays
    shutil.copytree(EXAMPLE, copy, dirs_exist_ok=True)
    stamp.write_text(json.dumps({"shipped": shipped, "deck": deck()}), encoding="utf-8")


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
        context.add_action(t("Scarica la voce (47 MB)", "Download the voice (47 MB)"), self.download_voice,
                           tip=t("Il modello italiano dei comandi a voce (Vosk, Apache 2.0)",
                                 "The Italian model of the voice commands (Vosk, Apache 2.0)"))
        context.add_command("virtualp", self.command, help="prepare the presentation of a project for VirtualP")
        context.on_refresh(self._follow)

    def _follow(self) -> None:
        """Another project: the server of the one before stops (that of the example stays)."""
        if self.server is None or self.server.presentations == (self.context.data_dir / "esempio").resolve():
            return
        doc = self.context.app.document
        here = doc.files_dir / "virtualp" if doc is not None and doc.path is not None else None
        if here is None or here.resolve() != self.server.presentations:
            self.deactivate()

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
            self.server = serve(root, web=WEB, extra=self.context.data_dir, jarvis=self._jarvis(root))
        # after the #: the pass of this run for Jarvis, which the page keeps and no other program sees
        url = f"{self.server.url}/costruttore.html?p={pid}#jarvis={self.server.jarvis.token}"
        webbrowser.open(url)
        return url

    def _jarvis(self, root: Path):
        """Jarvis for the presentations of ``root``: with the tools of the open project when they are its own."""
        from .jarvis import Jarvis

        app, window = self.context.app, self.context.window
        doc = app.document
        own = doc is not None and doc.path is not None and (doc.files_dir / "virtualp").resolve() == Path(root).resolve()
        return Jarvis(Path(root) / "registrazioni", document=lambda: app.document, project=doc.path if own else None,
                      pa=lambda: getattr(window, "pa", None),
                      sito=str(doc.meta.get("sito") or "") or None if own else None,
                      view=None if window is None else self._view, window=window,
                      gui=None if window is None else self.context.call_in_gui)

    def _view(self) -> bytes | None:
        """The view shown by the program now as a PNG; asked from the server's thread."""
        done, out = threading.Event(), []

        def grab():
            try:
                from PySide6.QtCore import QBuffer, QByteArray, QIODevice
                from PySide6.QtGui import QImage

                widget = self.context.window.tabs.currentWidget()
                widget = getattr(widget, "canvas", widget)  # the 3D view draws on its canvas
                if hasattr(widget, "grab_array"):  # the 3D view: its own frame
                    rgb = widget.grab_array().copy(order="C")
                    image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], 3 * rgb.shape[1], QImage.Format.Format_RGB888)
                else:
                    image = widget.grab().toImage()
                data = QByteArray()
                buffer = QBuffer(data)
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                image.save(buffer, "PNG")
                out.append(bytes(data))
            finally:
                done.set()

        self.context.call_in_gui(grab)
        done.wait(10)
        return out[0] if out else None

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
            progress(0.0, t("preparo la presentazione", "preparing the presentation"))
            try:
                return generate(chunk, root, title, pa, sito, progress)
            except NothingToShow as exc:
                return exc

        def done(result) -> None:
            if isinstance(result, NothingToShow):
                self._say("\n".join([no_units(), *result.notes[:12]]))
                return
            pid, notes = result
            self._open(root, pid)
            if notes:
                self._say(t("Non inclusi:\n", "Left out:\n") + "\n".join(notes[:12]), "info")

        self.context.run("VirtualP", work, done)

    def open_example(self) -> None:
        root = self.context.data_dir / "esempio"
        _copy_example(root)
        self._open(root, "esempio")

    def download_voice(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        from pyarchinit_photogrammetry.gui.dialogs import message

        from .voice import install_voice, voice_path

        if self.context.window is None:
            return
        if voice_path(self.context.data_dir).is_file():
            self._say(t("La voce è già installata.", "The voice is already installed."), "info")
            return
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        question = t("Scaricare da GitHub il modello italiano per i comandi a voce (47 MB)?",
                     "Download the Italian model of the voice commands from GitHub (47 MB)?")
        if message(self.context.window, "question", self.title, question, buttons=yes | no, default=no) != yes:
            return

        def work(progress):
            try:
                install_voice(self.context.data_dir, progress=progress)
            except (OSError, ValueError) as exc:
                return str(exc)
            return None

        def done(error) -> None:
            if error:
                self._say(t("Il download non è riuscito: ", "The download failed: ") + error)
            else:
                self._say(t("Voce installata: ricarica la pagina di VirtualP.",
                            "Voice installed: reload the VirtualP page."), "info")

        self.context.run(t("Scarico la voce", "Downloading the voice"), work, done)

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
            pa, sito = None, str(doc.meta.get("sito") or "") or None
            if sito or any(e.get("sito") for e in chunk.meta.get("proxies") or []):
                try:  # the forms of the units, from the PyArchInit of config.cfg; only read
                    from pyarchinit_photogrammetry.pyarchinit import PyArchInit

                    pa = PyArchInit.connect()
                except Exception as exc:  # noqa: BLE001 - without it the model goes without its forms
                    print(f"PyArchInit: {exc}")
            pid, notes = generate(chunk, root, doc.path.stem, pa, sito)
        except NothingToShow as exc:
            print("\n".join([no_units(), *exc.notes]))
            return 2
        except (ValueError, OSError) as exc:
            print(exc)
            return 2
        for note in notes:
            print(note)
        print(root / pid)
        if a.no_open:
            return 0
        from .jarvis import Jarvis

        jarvis = Jarvis(root / "registrazioni", document=lambda: doc, project=doc.path, pa=lambda: pa, sito=sito)
        server = serve(root, web=WEB, extra=self.context.data_dir, jarvis=jarvis)
        url = f"{server.url}/costruttore.html?p={pid}#jarvis={jarvis.token}"
        print(f"{url}\n" + t("Ctrl+C per chiudere.", "Ctrl+C to stop."))
        webbrowser.open(url)
        try:
            import threading

            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        server.close()
        return 0
