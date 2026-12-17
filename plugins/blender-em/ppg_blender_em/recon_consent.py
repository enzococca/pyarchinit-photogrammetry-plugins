"""What a request of the user asks for by itself: a plan made regular where that may take something away, a solid that leans as the
remains do. The model is told to leave both to the user; here it is read whether they said so, in Italian or in English.

Only words: what is not understood is not asked, and the model tells the user that it can be."""
from __future__ import annotations

import re

_ASKS = {
    "regular": r"\b(?:regolar(?!mente\b|e (?:(?:la|le|il|lo|gli|i) |l')?(?:altezz|quot|sommit|cim|spessor|batter|inclinaz))\w*|raddrizz\w+|regular(?!ly\b)\w*|straighten\w*)|"
               r"\b(?:lat[oi]|bord[oi]|contorn[oi]|line[ae]) (?:\w+ )?di?ritt[oiea]\b|\bstraight (?:sides?|edges?|lines?|outlines?)\b",
    "lean": r"\b(?:pend(?:e|ono|ente|enti|enza|ere|a|ano)|inclina\w*|strapiomb\w*|fuori (?:di )?piombo|stort[oaie]|asse|lean(?:s|ing|ed)?|tilt\w*|axis|out of plumb)\b"}
_NOT = r"\b(?:non|senza|n[eé]|mai|evita\w*|not|no|nor|never|without|avoid\w*|cannot|\w+n't)\b"
_CLAUSE = r"[.,;:!?()\n]|\b(?:ma|però|invece|but|instead)\b"
_AGREES = r"^\W*(?:s[iì]|ok|okay|va bene|va benissimo|certo|certamente|d'accordo|esatto|procedi|fallo|falla|fai pure|yes|sure|go ahead|do it|agreed)\b"
WORDS = 6  # of a plain yes: more are another request


def _plain(request: str) -> str:
    return " ".join(request.replace("\u2019", "'").lower().split())


def mentions(what: str, request: str) -> bool:
    return bool(re.search(_ASKS[what], _plain(request)))


def asks(what: str, request: str) -> bool:
    """Whether the ``request`` asks for ``what`` - "regular", "lean" -, and not for its contrary."""
    text = _plain(request)
    for found in re.finditer(_ASKS[what], text):
        before = re.split(_CLAUSE, text[:found.start()])[-1].split()[-WORDS:]
        if not re.search(_NOT, " ".join(before)) and not re.match(rf"\s*(?:\w+ )?{_NOT}", text[found.end():]):
            return True
    return False


def agrees(request: str) -> bool:
    """Whether it is a plain yes to what was said before."""
    text = _plain(request)
    return bool(re.search(_AGREES, text)) and len(re.findall(r"[\w']+", text)) <= WORDS and not re.search(_NOT + r"|\bcom'è\b|\blascia\w*|\bleave\b|\bas (?:it|they) (?:is|are)\b", text)


__all__ = ["agrees", "asks", "mentions"]
