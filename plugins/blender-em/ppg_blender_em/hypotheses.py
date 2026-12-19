"""The reconstructive hypotheses of a chunk, for the other plugins: ``from ppg_blender_em import hypotheses``.

They are the virtual proxies of the chunk (the program's ``archaeo.proxies.is_virtual``), each with the epoch of its unit
in the em.json linked to the chunk (and in the overlay of the reconstructions beside it). Neither Blender nor the
interface is needed. The package exports the function under the name of this module."""
from __future__ import annotations

import logging

from .emjson import linked, linked_path, load, match
from .texts import t

log = logging.getLogger(__name__)


def _matrix(chunk):
    """The matrix of the em.json linked to ``chunk``; None without one, or (said in the log) when it cannot be read."""
    path = linked_path(chunk, linked(chunk), "emjson")
    if path is None:
        return None
    try:
        return load(path)
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the file, the hypotheses are still there
        log.warning(t("em.json di «%s» non leggibile, ipotesi senza epoca: %s",
                      "em.json of '%s' not readable, hypotheses without an epoch: %s"), chunk.label, exc)
        return None


def hypotheses(chunk) -> list[dict]:
    """The hypotheses of ``chunk``, in the order of its proxies: ``{"name", "node_id", "epoch", "colour", "mesh"}``.

    ``name`` is the one of the unit in the matrix, else the proxy's; ``node_id`` its node (None when not known);
    ``epoch`` and ``colour`` the name and the colour of the first epoch of the unit (None without an em.json, a unit or
    an epoch, or, said in the log, with several possible units); ``mesh`` the path of the PLY, in world coordinates (the CRS of the chunk). A proxy whose file is not there
    is left out, with a warning in the log; whether the file can be read is for who reads it to find."""
    from pyarchinit_photogrammetry.archaeo.proxies import is_virtual
    from pyarchinit_photogrammetry.io import site_volumes

    entries = site_volumes.entries(chunk) if (chunk.meta or {}).get("proxies") else []
    if not any(map(is_virtual, entries)):
        return []
    matrix = _matrix(chunk)
    out = []
    for m in match(entries, matrix):  # the measured ones too: a unit goes to one proxy only
        if not is_virtual(m.entry):
            continue
        mesh = site_volumes.path(chunk, m.entry)
        if not mesh.is_file():
            log.warning(t("ipotesi «%s» di «%s» saltata: manca %s", "hypothesis '%s' of '%s' left out: %s is missing"),
                        m.name, chunk.label, mesh)
            continue
        node = m.entry.get("node_id")  # written when the proxy came back from Blender: surer than the name
        unit = matrix.unit(matrix.aliases.get(node, node)) if matrix is not None and node else None
        unit = unit or m.unit
        if unit is None and m.problem:
            log.warning(t("ipotesi «%s» di «%s» senza epoca: più unità possibili (%s)",
                          "hypothesis '%s' of '%s' without an epoch: several possible units (%s)"), m.name, chunk.label, m.problem)
        epoch = unit.epoch if unit is not None else None
        out.append({"name": unit.name if unit is not None else m.name,
                    "node_id": unit.id if unit is not None else node or None,
                    "epoch": (epoch.name or None) if epoch is not None else None,
                    "colour": (epoch.color or None) if epoch is not None else None, "mesh": mesh})
    return out


__all__ = ["hypotheses"]
