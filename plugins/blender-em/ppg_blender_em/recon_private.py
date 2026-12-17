"""What the reconstructions may say outside the computer of the user: the words of a request, where they travel.

The em.json and its overlay are given to others, and a form of PyArchInit is read by others. What the user wrote to the
assistant stays, as it was written, in ``recon.json``, which is of this computer; elsewhere go its words after the rules of
the assistant of the program (:class:`pyarchinit_photogrammetry.assistant.privacy.Filter`: names, paths, addresses, systems of
coordinates), and without the absolute coordinates, which those rules know by the name of a field and not in a sentence.
"""
from __future__ import annotations

import re

from .mcp_client import _without_folders
from .texts import t

_N = r"[-+]?\d{1,3}(?:[.,]\d+)?"
_COORDINATES = re.compile("|".join((
    r"\b(?:MULTI)?(?:POINT|LINESTRING|POLYGON)\s*Z?M?\s*\(+[^()]*\)+",  # WKT
    _N + r"\s*°\s*\d{1,2}(?:[.,]\d+)?\s*['′’]\s*(?:\d{1,2}(?:[.,]\d+)?\s*(?:[\"″”]|''|’’))?(?:\s*(?-i:[NSEWO])\b)?",  # degrees and minutes
    r"(?<![\w.,])[-+]?\d{1,3}[.,]\d+\s*°?\s*(?-i:[NSEWO])\b",  # 41.9° N; "2.5 e" is not one
    r"\b(?:lat|lon|lng|long)(?:itud(?:ine|e)|gitud(?:ine|e))?\.?\s*[:=]?\s*" + _N + r"(?![\d.,]*\d|\s*(?:[cm]?m|met\w+)\b)\s*°?",  # not "long 2 m"
    r"(?<![\w.,])[-+]?\d{1,3}[.,]\d{4,}(?!\w)\s*°?",  # decimal degrees: no measure has four decimals
    r"(?<![\w.,])[-+]?(?:\d{6,}|[1-9]\d{0,2}(?:[.']\d{3}){2,}|[1-9]\d? \d{3} \d{3}|[1-9]\d{2}[.']\d{3})(?:[.,]\d+)?(?!\w|[.,]\d|\s*m[²³])",  # metres of a map, 100 000 and up
    _N.replace("{1,3}", "{1,4}") + r"\s*(?:m|metri|metres|meters)?\s*(?:s\.?\s?l\.?\s?m\b\.?|a\.?\s?s\.?\s?l\b\.?)",  # above the sea
)), re.IGNORECASE)


def plain_words(text: str, document=None) -> str:
    """``text`` to be read by others: without folders, addresses, systems and absolute coordinates, and with placeholders for
    the names the ``document`` of the program holds (the site, the places, the people, the chunks)."""
    text = _without_folders(str(text or ""))
    try:
        from pyarchinit_photogrammetry.assistant.privacy import Filter
    except ImportError:  # a program without the assistant, which cannot have made the request either
        pass
    else:
        text = Filter(document).outgoing(text)
    return _COORDINATES.sub(t("[coordinate omesse]", "[coordinates left out]"), text)


def model_name(model: str) -> str:
    """The name of a model: of one kept in a folder, its file."""
    return re.split(r"[\\/]", str(model or "").rstrip("\\/"))[-1]


__all__ = ["plain_words", "model_name"]
