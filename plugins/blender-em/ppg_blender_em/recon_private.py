"""What the reconstructions may say outside the computer of the user: the words of a request, where they travel.

The em.json and its overlay are given to others, and a form of PyArchInit is read by others. What the user wrote to the
assistant stays, as it was written, in ``recon.json``, which is of this computer. Elsewhere go

* the names of the units and of the objects (:func:`plain_name`) without folders, e-mail addresses and positions;
* the request and the method (:func:`plain_words`) also after the rules of the assistant of the program
  (:class:`pyarchinit_photogrammetry.assistant.privacy.Filter`): people, places, systems of coordinates. The chunks, and the
  site the em.json names by itself, stay.

The text of an excavation is full of numbers, and has to stay whole: only what is plainly a position is taken out
(:func:`without_positions`). What can get through, on purpose: a coordinate alone and without a letter beside it (``4183760``), a
latitude or a longitude alone, degrees with fewer than four decimals, or with four and neither a sign nor a letter, degrees and whole minutes without seconds, an elevation,
a pair written in another way (``512340 - 4183760``, ``512340/4183760``), a pair of whole numbers after a word such as *US*, *punti*
or *budget* or before one such as *mattoni*, *euro* or *a.C.*, and numbers of a local frame.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import SimpleNamespace

from .mcp_client import _without_folders
from .texts import t

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]*\w")
_BEGINS = r"(?<![\w.,/'\-])(?<!\d:)"  # not inside a number, a date, a scale
_LETTER = r"(?![\w\-/'’°])"  # after E, N: not those of N-S
# a coordinate of a map: 6 or 7 digits before the decimals, also in groups of three. Two groups alone (``half``) may be a
# measure with three decimals
_PROJECTED = re.compile(r"""
    (?P<before>(?:\b(?:easting|northing|east|north|est|nord)\b|\b(?-i:[ENXY])\b)\s*[:=]?\s*|\b[xy]\s*[:=]\s*)?
    [-+]?(?:(?P<full>\d{6,7}|[1-9](?P<group>[.,'\ ])\d{3}(?P=group)\d{3})|(?P<half>[1-9]\d{2}[.,'\ ]\d{3}))
    (?P<decimals>\.\d{1,9}|,\d{1,4}(?!\d))?(?!\d|[.']\d|,\d{1,5}(?!\d))
    (?(before)|(?P<after>\s?(?:m\s?)?(?-i:[EN])""" + _LETTER + r"""|\s(?:m\s)?(?:east|north|est|nord)\b(?!-))?)
    (?P<unit>\s?(?:m|metri|metres|meters)(?![\w²³]))?(?!\w)""", re.IGNORECASE | re.VERBOSE)
_DEGREES = re.compile(r"""
    (?P<said>\b(?:lat(?:itud(?:ine|e))?|lon(?:g(?:itud(?:ine|e))?)?|lng)\b\.?\s*[:=]?\s*)?(?P<before>\b(?-i:[NSEWO])\s*)?
    [-+]?(?P<value>\d{1,3}[.,]\d{4,})(?!\d|[.,]\d)\s*(?P<sign>°)?
    (?(before)|(?P<after>\s*(?-i:[NSEWO])""" + _LETTER + r""")?)(?!\w)""", re.IGNORECASE | re.VERBOSE)
_SEXAGESIMAL = re.compile(r"""
    (?P<before>\b[NSEWO]\s*)?\d{1,3}\s*°\s*(?:\d{1,2}[.,]\d+\s*['′’]|\d{1,2}\s*['′’]\s*\d{1,2}(?:[.,]\d+)?\s*(?:["″”]|''|’’|′′))
    (?(before)|\s*(?P<after>[NSEWO])""" + _LETTER + ")", re.VERBOSE)
_NEXT = re.compile(r"\s*[,;|&]\s*|\s+(?:e|ed|and)\s+|\s+")
_LISTED = re.compile(  # the number of something
    r"(?:\b(?:US[A-Z]{0,3}|SU|SF|UT|RA|TMA|n|nn|nr|no|nos|num|numer[oi]|inv|cat|id|cod|codic[ei]|tel|figg?|tavv?|fot[oi]|photos?|img|dsc|file|sched[ae]|"
    r"reperti?|finds?|sacchett[oi]|cassett[ae]|bust[ae]|particell[ae]|mappal[ei]|fogli[oi]?|units?|unità|punti|points)\.?|[№#°])\s*(?:n+\.?\s*)?$", re.IGNORECASE)
_MONEY = r"(?:[€$£]|\b(?:euro|EUR|USD|GBP|dollar[io]|dollars?|sterline|pounds?|budget)\b)"
_PAID = re.compile(_MONEY + r"(?:\s|:|=|\bdi\b|\bof\b|\btotale\b)*$", re.IGNORECASE)
_PAYS = re.compile(r"\s*" + _MONEY, re.IGNORECASE)
_COUNTED = re.compile(  # a date, a quantity
    r"\s*(?:(?:[ad]\.?\s?C\b|BCE?\b|CE\b|AD\b|BP\b|ann[oi]\b|years?\b)|(?:matton[ei]|laterizi|tegole|coppi|pietr[ae]|conc[io]|blocchi|ciottoli|framment[oi]|frr|"
    r"pezz[oi]|repert[oi]|cocci|tessere|ossa|semi|monete|punti|foto|facce|vertici|bricks?|tiles?|stones?|blocks?|fragments?|sherds?|pieces?|finds|tesserae|"
    r"bones|seeds|coins|points|photos|faces|vertices|persone|people|abitanti|euro|ettari|hectares|litri|lit(?:re|er)s|tonnellate|quintali)\b|"
    r"(?:[kcdm]?m[qc]?|k?g|ha|l|t|q)(?:[²³]|\b(?!\s?[EN]\b))|[€%°])", re.IGNORECASE)


def _run(pattern: re.Pattern, text: str, start: int) -> list[re.Match]:
    """The numbers of ``pattern`` one after the other from ``start``."""
    out = []
    while (found := pattern.match(text, start)) is not None:
        out.append(found)
        gap = _NEXT.match(text, found.end())
        if gap is None:
            break
        start = gap.end()
    return out


def _on_a_map(run: list[re.Match], text: str) -> int:
    """How many of the numbers of ``run``, from the first, are a position: two that stand together, or one with its letter."""
    grouped = any(m["group"] for m in run)
    sure = 0
    while sure < len(run) and (run[sure]["full"] or run[sure]["decimals"] or grouped):
        sure += 1
    if not sure:
        return 0
    first, last = run[0], run[(sure if sure > 1 else 1) - 1]
    if _PAID.search(text[:first.start()]) or _PAYS.match(text, last.end()):
        return 0
    named = first["before"] or first["after"]
    if not first["decimals"] and not first["before"] and _LISTED.search(text[:first.start()]):
        return sure if len(run) == sure and sure > 1 and any(m["decimals"] for m in run) else 0
    if not last["decimals"] and not last["after"] and not (last["unit"] and sure > 1) and _COUNTED.match(text, last.end("unit") if last["unit"] else last.end()):
        return 0
    if sure > 1:
        return sure
    return 1 if named and not first["unit"] and (first["after"] or not _COUNTED.match(text, first.end())) else 0


def _on_the_earth(run: list[re.Match], text: str) -> int:
    values = [float(m["value"].replace(",", ".")) for m in run]
    signed = any(m["said"] or m["before"] or m["sign"] or m["after"] for m in run)
    precise = all(len(re.split(r"[.,]", m["value"])[1]) >= 5 for m in run)
    return len(run) if len(run) > 1 and (signed or precise) and 1 <= max(values) <= 180 and not re.match(r"\s*(?:[cmk]?m|k?g)\b", text[run[-1].end():]) else 0


def _sexagesimal(run: list[re.Match], text: str) -> int:
    letters = [(m["before"] or m["after"]).strip() for m in run[:2]]
    return 2 if len(letters) == 2 and len({x in "NS" for x in letters}) == 2 else 0


def without_positions(text: str, instead: str) -> str:
    """``text`` with ``instead`` in the place of what is plainly a position: two coordinates of a map together, one with its
    letter or word (E, N, X, Y, Est, Nord, easting, northing), a pair of degrees with four decimals and a sign or a letter, or with five, a pair of degrees with
    minutes, seconds and the letter."""
    begins, out, at = re.compile(_BEGINS + r"(?=[-+\dA-Za-z])"), [], 0
    position = 0
    while (here := begins.search(text, position)) is not None:
        position = here.start()
        for pattern, judge in ((_SEXAGESIMAL, _sexagesimal), (_DEGREES, _on_the_earth), (_PROJECTED, _on_a_map)):
            run = _run(pattern, text, position)
            if not run:
                continue
            many = judge(run, text)
            if many:
                out += [text[at:position], instead]
                at = position = run[many - 1].end()
            else:
                position = run[-1].end()  # seen as a whole: its tail is not looked at again
            break
        else:
            word = re.compile(r"[-+]|\d+|[^\W\d]+").match(text, position)
            position = max(word.end(), position + 1)
    return "".join(out) + text[at:]


def plain_name(text: str) -> str:
    """The name of a unit, or of an object, to be read by others: without folders, addresses and positions, and nothing in their
    place."""
    text = str(text or "")
    said = without_positions(_EMAIL.sub("", _without_folders(text)), "")
    return text if said == text else re.sub(r"\s+([,;.)])", r"\1", re.sub(r"\(\s*\)", "", " ".join(said.split()))).strip(" ,;")


def _without(value, names: set[str]):
    """The records of ``value`` without the texts that are one of ``names``."""
    if isinstance(value, Mapping):
        return {k: _without(v, names) for k, v in value.items() if not (isinstance(v, str) and v.strip().casefold() in names)}
    return [_without(v, names) for v in value] if isinstance(value, (list, tuple)) else value


def _known(document, sites: Iterable[str]):
    """``document`` as the rules of the program read the names from it, without the ``sites`` already said and the chunks."""
    if document is None:
        return None
    said = {s.strip().casefold() for s in sites if s and s.strip()}
    chunks = list(getattr(document, "chunks", None) or [])
    path = getattr(document, "path", None)
    kept = said | {str(getattr(c, "label", "") or "").strip().casefold() for c in chunks}
    if path is not None:  # a project, or its folder, called just as the site or as a chunk: not that name, the other one is
        folder, stem = ("x" if n.strip().casefold() in kept else n for n in (path.parent.name, path.stem))
        path = Path(folder or "x") / f"{stem}.ppg"
    return SimpleNamespace(meta=_without(getattr(document, "meta", None) or {}, said), path=path, chunks=[
        SimpleNamespace(label=None, cameras=getattr(c, "cameras", None) or [],
                        meta={"drawings": _without((getattr(c, "meta", None) or {}).get("drawings") or {}, said)}) for c in chunks])


def plain_words(text: str, document=None, sites: Iterable[str] = ()) -> str:
    """A request, or a method, to be read by others: without folders, addresses, systems of coordinates and positions, and with
    placeholders for the people and the places the ``document`` of the program holds. Not for its chunks, nor for the ``sites``
    that are said beside it."""
    text = without_positions(_without_folders(str(text or "")), t("[coordinate omesse]", "[coordinates left out]"))
    try:
        from pyarchinit_photogrammetry.assistant.privacy import Filter
    except ImportError:  # a program without the assistant, which cannot have made the request either
        return _EMAIL.sub("", text)
    return Filter(_known(document, sites)).outgoing(text)


def model_name(model: str) -> str:
    """The name of a model: of one kept in a folder, its file."""
    return re.split(r"[\\/]", str(model or "").rstrip("\\/"))[-1]


__all__ = ["plain_name", "plain_words", "without_positions", "model_name"]
