"""Something asked of the Blender that follows the manifest, and its answer, by way of files.

Beside the manifest, in ``ppg_ask``: a question ``<id>.json``, the answer ``<id>.out``, with a picture ``<id>.npy`` beside it. The
live link (``blender_live.py``) looks there every second, after it put on what the manifest says. Nothing stays: whatever happens the
files of a question, and the folder, are gone when it ends. ``<id>.wait`` is there as long as the answer is waited for: without it Blender
writes nothing, and what it wrote in that very moment goes with the next question, or when the pane opens the project again (:func:`sweep`).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable
from contextlib import suppress

import numpy as np

from .recon_guard import Refused
from .scene import Folders
from .texts import t

FOLDER = "ppg_ask"
SECONDS = 30.0  # to wait for a Blender that does not take the question: one that is rendering does not
BEGUN = 240.0  # for one that has taken it: a picture of a rendered view is a render


def ask(folders: Folders, what: dict, check: Callable[[], None] | None = None, seconds: float | None = None) -> dict:
    """The answer of Blender to ``what``; a picture is under ``picture``, its rows from the top. ``check``: raises to give up.
    ``seconds``: for Blender to take the question, which it removes when it does."""
    seconds = SECONDS if seconds is None else seconds
    folder, name = folders.base / FOLDER, uuid.uuid4().hex
    question, answer, picture, part, waiting = (folder / f"{name}{end}" for end in (".json", ".out", ".npy", ".part", ".wait"))
    try:
        sweep(folders)
        folder.mkdir(exist_ok=True)
        waiting.touch()
        part.write_text(json.dumps({**what, "until": time.time() + seconds}), encoding="utf-8")
        part.replace(question)
        end, taken = time.monotonic() + seconds, False
        while not answer.exists():
            if not taken and not question.exists():
                taken, end = True, time.monotonic() + BEGUN
            if check is not None:
                check()
            if time.monotonic() > end:
                raise Refused(t("Blender non ha risposto: forse sta lavorando, o aspetta una risposta in una sua finestra. Riprova tra poco",
                                "Blender gave no answer: it may be working, or waiting for an answer in a window of its own. Try again soon"))
            time.sleep(0.05)
        said = json.loads(answer.read_text(encoding="utf-8"))
        if why := said.get("error"):
            raise Refused(_why(why))
        if picture.exists():
            said["picture"] = np.load(picture)[::-1]
        return said
    except OSError as exc:
        raise Refused(t("La cartella del progetto EM non si può usare: {0}", "The folder of the EM project cannot be used: {0}").format(exc.strerror or exc)) from exc
    finally:
        for f in (waiting, question, answer, picture, part):  # first the one that says to Blender not to write the others
            with suppress(OSError):
                f.unlink(missing_ok=True)
        with suppress(OSError):  # somebody else's question is there
            os.rmdir(folder)


def sweep(folders: Folders) -> None:
    """Without the answers of questions nobody waits for: given up as Blender wrote, or asked by a program that was closed."""
    folder = folders.base / FOLDER
    with suppress(OSError):
        files, old = [*folder.iterdir()], time.time() - SECONDS - BEGUN
        there = {f.stem for f in files if f.suffix == ".wait" and f.stat().st_mtime > old}
        for f in files:
            if f.name.split(".")[0] not in there:
                f.unlink(missing_ok=True)
        if not there:
            os.rmdir(folder)


def _why(error: str) -> str:
    if error == "off":
        return t("In Blender l'aggiornamento dal vivo è spento: riaccendilo con «Dal vivo», nella scheda PPG della vista 3D (tasto N)",
                 "In Blender the live update is off: turn it on with 'Dal vivo', in the PPG tab of the 3D view (key N)")
    if error == "no_view":
        return t("In Blender non c'è una vista 3D aperta: aprine una e riprova", "No 3D view is open in Blender: open one and try again")
    return t("Blender non ci è riuscito: {0}", "Blender could not do it: {0}").format(error)


__all__ = ["FOLDER", "ask", "sweep"]
