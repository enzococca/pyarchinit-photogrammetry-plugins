"""Plugin of pyarchinit-photogrammetry: publish the survey and the units to your own ATON server
(:mod:`.publish`). The password is asked every time and never written anywhere."""
from __future__ import annotations

import os

from pyarchinit_photogrammetry.plugins import Plugin

from .publish import AtonError, Server, publish

__version__ = "0.1.0"


def t(it: str, en: str) -> str:
    try:
        from pyarchinit_photogrammetry.gui import i18n

        return en if i18n.current() == "en" else it
    except Exception:  # the program without its interface
        return it


def open_chunk(project, label):
    import pyarchinit_photogrammetry as ppg

    doc = ppg.Document.open(project)
    chunk = doc.chunk if not label else next((c for c in doc.chunks if c.label == label), None)
    if chunk is None:
        raise AtonError(f"nessun chunk / no chunk {label!r} in {project}")
    return chunk


def report_text(report: dict, open_users: list[str]) -> str:
    lines = [report["url"],
             t(f"modello e {report['units']} US pubblicati", f"model and {report['units']} units published"),
             t("Chiunque abbia questo indirizzo puo' aprire la scena.",
               "Anyone with this address can open the scene.")]
    if open_users:
        lines.append(t(f"ATTENZIONE: il server accetta ancora gli utenti di esempio di ATON ({', '.join(open_users)}), "
                       "con password pubbliche: cambiali in config/users.json.",
                       f"WARNING: the server still takes ATON's sample users ({', '.join(open_users)}), whose "
                       "passwords are public: change config/users.json."))
    return "\n".join(lines)


class AtonPlugin(Plugin):
    version = __version__

    def __init__(self):
        self.title = "ATON"
        self.description = t("Pubblica rilievo e US sul tuo server ATON",
                             "Publish the survey and the units to your own ATON server")
        self.context = None

    def activate(self, context) -> None:
        self.context = context
        context.add_action(t("Pubblica su ATON...", "Publish to ATON..."), self.publish_dialog)
        context.add_command("aton", self.command, help="publish a chunk to your ATON server")

    def publish_dialog(self) -> None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit

        from pyarchinit_photogrammetry.gui.dialogs import message

        window = self.context.window
        doc = self.context.app.document
        chunk = None if doc is None else doc.chunk
        if chunk is None:
            return
        settings = self.context.settings
        dialog = QDialog(window)
        dialog.setWindowTitle(t("Pubblica su ATON", "Publish to ATON"))
        form = QFormLayout(dialog)
        server = QLineEdit(settings.get("server", "http://localhost:8080"))
        user, password = QLineEdit(settings.get("user", "")), QLineEdit()
        password.setEchoMode(QLineEdit.Password)
        form.addRow(t("Server", "Server"), server)
        form.addRow(t("Utente", "User"), user)
        form.addRow("Password", password)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        url, name, secret = server.text().strip(), user.text().strip(), password.text()
        settings["server"], settings["user"] = url, name
        self.context.save_settings()
        scenes = settings.setdefault("scenes", {})
        key = f"{url}|{name}|{doc.path}|{chunk.label}"

        def work(progress):
            try:
                target = Server(url, name, secret)
                report = publish(chunk, target, scenes.get(key), progress)
                return report, report_text(report, target.sample_users_open())
            except AtonError as error:
                return None, str(error)

        def done(result):
            report, text = result
            if report:
                scenes[key] = report["sid"]
                self.context.save_settings()
            message(window, "info" if report else "warning", self.title, text)

        self.context.run(t("Pubblicazione su ATON", "Publishing to ATON"), work, done)

    def command(self, *args) -> int:
        import argparse
        import getpass

        parser = argparse.ArgumentParser(prog="ppg plugin aton", description="Publish a chunk to an ATON server.",
                                         epilog="The password is asked, or read from PPG_ATON_PASSWORD.")
        parser.add_argument("project")
        parser.add_argument("--server", required=True)
        parser.add_argument("--user", required=True)
        parser.add_argument("--chunk")
        parser.add_argument("--scene", help="publish again to this scene (user/id): same address")
        parser.add_argument("--dav", help="address of ATON's WebDAV service (port 8081 of the server by default)")
        a = parser.parse_args(list(args))
        try:
            password = os.environ.get("PPG_ATON_PASSWORD") or getpass.getpass("Password ATON: ")
            server = Server(a.server, a.user, password, a.dav)
            report = publish(open_chunk(a.project, a.chunk), server, a.scene)
            print(report_text(report, server.sample_users_open()))
        except AtonError as error:
            print(error)
            return 2
        return 0
