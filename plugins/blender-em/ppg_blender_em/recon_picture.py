"""*Salva immagine...*: what Blender shows, as a PNG that says by itself that it is a hypothesis.

The view is drawn by Blender (``blender_view.py``, asked through :mod:`.recon_ask`); here a caption is written in a corner: *Ricostruzione
ipotetica*, the units, the look, the day. The same words are in the file, and nothing else: no coordinates, no folders and none of the
free text of the proposals - their names and requests may hold the name of a person.
"""
from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from pathlib import Path

import numpy as np

from . import recon_aspect
from .recon import live
from .recon_ask import ask
from .recon_guard import Refused
from .scene import Folders, read_manifest
from .texts import t

SIZES = (1600, 3200)  # pixels, along the longer side
UNITS = 12  # named in the caption, at most


def _label(p) -> str:
    """A hypothesis by the units of the matrix, never by the name it was given."""
    if p.unit:
        return p.unit
    names = ", ".join(u["name"] for u in p.completes)
    return t("completamento di {0}", "completion of {0}").format(names) if names else t("ipotesi da decidere", "hypothesis to be decided")


def _shown(rows: list, objects: list[dict], matrix) -> tuple[list[tuple], int]:
    """``(proposal, whether it has its look on)`` of those in sight, the accepted ones first; and how many other shapes of
    PPG Ricostruzioni are: refused and not yet removed, or built and not proposed."""
    out, known = [], {p.id for p in rows}
    others = [o for o in objects if o.get("built") and not o["context"]]
    for p in rows:
        nodes = {p.node_id, matrix.aliases.get(p.node_id) if matrix is not None else None} - {None, ""}
        mine = [o for o in objects if o.get("proposal") == p.id or (o.get("node_id") and o["node_id"] in nodes) or
                (o["name"] in p.objects and o.get("built", True) and o.get("proposal") not in known)]
        if mine:
            out.append((p, any(o["dressed"] for o in mine)))
            others = [o for o in others if o not in mine]
    return sorted(out, key=lambda x: not x[0].unit), len(others)


def _several(names: list[str]) -> str:
    names = [*dict.fromkeys(names)]
    more = len(names) - UNITS
    return ", ".join(names[:UNITS]) + (t(" e altre {0}", " and {0} more").format(more) if more > 0 else "")


def caption(rows: list, objects: list[dict], aspect: str, matrix, day: date, looks: dict[str, str] | None = None) -> list[str]:
    """The lines of the caption, none when no hypothesis is among the ``objects`` in sight. ``looks``: what each is made of, by the id
    of the proposal, as Blender was told."""
    there, others = _shown(rows, objects, matrix)
    if not there:
        return []
    title = t("Ricostruzione ipotetica", "Hypothetical reconstruction")
    if any(o["context"] for o in objects):
        title += t(", con ambiente illustrativo", ", with an illustrative environment")
    plain, how = t("Ipotesi", "Hypothesis"), ""
    on = [p for p, dressed in there if dressed and aspect == recon_aspect.REALISTIC]
    if on:
        names = [recon_aspect.name_of(key, matrix) for p in on if (key := (looks or {}).get(p.id) or p.look)]
        how = t("Realistico", "Realistic") + (f" ({_several([n[0].lower() + n[1:] for n in names])})" if names else "")
        if off := [_label(p) for p, _ in there if p not in on]:
            how += "; " + t("Ipotesi per {0}", "Hypothesis for {0}").format(_several(off))
    more = "" if not others else t(" e un'altra forma non proposta", " and another shape not proposed") if others == 1 else \
        t(" e altre {0} forme non proposte", " and {0} other shapes not proposed").format(others)
    return [title, _several([_label(p) for p, _ in there]) + more,
            t("Aspetto: {0}", "Look: {0}").format(how or plain) + " · " + day.strftime(t("%d/%m/%Y", "%Y-%m-%d"))]


def _written(picture: np.ndarray, lines: list[str]) -> bytes:
    """The PNG of ``picture`` with ``lines`` on a dark box in its lower left corner, and in its text."""
    from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

    pixels = np.ascontiguousarray(picture[..., :3])
    high, wide = pixels.shape[:2]
    image = QImage(pixels.data, wide, high, 3 * wide, QImage.Format.Format_RGB888).copy()
    scale = max(high, wide) / 1600
    edge, flags, boxes, y, long = 14 * scale, int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft), [], 0.0, 0.0
    for k, line in enumerate(lines):
        font = QFont()
        font.setPixelSize(round((19 if k == 0 else 16) * scale))
        font.setBold(k == 0)
        box = QFontMetricsF(font).boundingRect(QRectF(0, 0, wide - 2 * edge, high), flags, line)
        tall, long = box.height(), max(long, box.width())
        boxes.append((font, line, y, tall))
        y += tall + 2 * scale
    top = high - y - 1.4 * edge
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.fillRect(QRectF(0, top, min(wide, long + 2 * edge), high - top), QColor(0, 0, 0, 150))
    painter.setPen(QColor(255, 255, 255))
    for font, line, at, tall in boxes:
        painter.setFont(font)
        painter.drawText(QRectF(edge, top + 0.7 * edge + at, wide - 2 * edge, tall + scale), flags, line)
    painter.end()
    image.setText("Title", t("Ricostruzione ipotetica", "Hypothetical reconstruction"))
    image.setText("Description", "\n".join(lines))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("the picture was not made")
    return bytes(buffer.data())


def save(folders: Folders, rows: list, matrix, size: int, path: Path, check: Callable[[], None] | None = None, over: bool = False,
         day: date | None = None) -> list[str]:
    """The view of Blender, ``size`` pixels along its longer side, into ``path``. ``rows``: the proposals of the ledger; ``over``: a file
    that is there may be replaced, as the user was asked. Returns the caption. It waits for Blender."""
    path = Path(path)
    if path.exists() and not over:
        raise _there(path)
    said = ask(folders, {"what": "picture", "size": int(size)}, check)
    looks = (read_manifest(folders.base) or {}).get("looks") or {}
    lines = caption([p for p in rows if live(p)], said["objects"], recon_aspect.aspect(folders), matrix, day or date.today(),
                    {r["proposal"]: r["look"] for r in looks.get("proposals") or []})
    if not lines:
        raise Refused(t("Nella vista di Blender non si vede nessuna ricostruzione: inquadrane una e riprova",
                        "No reconstruction is seen in the view of Blender: frame one and try again"))
    data = _written(said["picture"], lines)
    if check is not None:
        check()
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.part")  # its own: two saves, or a file left there, do not meet
    claimed = False
    try:
        part.write_bytes(data)
        if not over:  # the name is taken with an empty file, which works on every disk, also where there are no links
            open(path, "xb").close()
            claimed = True
        os.replace(part, path)
    except FileExistsError:  # somebody wrote it meanwhile
        _remove(part)
        raise _there(path) from None
    except OSError as exc:
        _remove(part, *([path] if claimed else []))
        raise Refused(t("L'immagine {0} non si è potuta scrivere: {1}", "The picture {0} could not be written: {1}").format(path.name, exc.strerror or exc)) from exc
    return lines


def _remove(*paths: Path) -> None:
    for path in paths:
        with suppress(OSError):
            path.unlink(missing_ok=True)


def _there(path: Path) -> Refused:
    return Refused(t("{0} c'è già: scegli un altro nome", "{0} is already there: choose another name").format(path.name))


__all__ = ["SIZES", "caption", "save"]
