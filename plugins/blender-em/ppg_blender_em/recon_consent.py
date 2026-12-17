"""What a request of the user asks for by itself: a plan made regular where that may take something away, a solid that leans as the
remains do. The model is told to leave both to the user; here it is read whether they said so, in Italian or in English.

Only words, and in doubt no: what is not understood is asked again."""
from __future__ import annotations

import re

_REMAINS = r"(?:i resti|le rovine|il rudere|i ruderi|the remains|the ruins?)\b"
_PARTS = r"\b(?:mur[oi]|facc\w+|pareti?|scarp\w+|lat[oi]|tett\w+|fald\w+|scal\w+|ramp\w+|terren\w+|walls?|faces?|sides?|batters?|roofs?|stairs?|ground)\b"
_SLOPE = r"(?:inclinazione|pendenza|strapiombo|lean|tilt|inclination)\b"
_ASKS = {
    "regular": (r"\b(?:regolar(?!mente\b|e (?:(?:la|le|il|lo|gli|i) |l')?(?:altezz|quot|sommit|cim|spessor|batter|inclinaz))\w*|raddrizz\w+|regular(?!ly\b)\w*|straighten\w*)",
                r"\b(?:lat[oi]|bord[oi]|contorn[oi]|line[ae]) (?:\w+ )?di?ritt[oiea]\b|\bstraight (?:sides?|edges?|lines?|outlines?)\b"),
    "lean": (  # to follow how the remains stand
        rf"\b(?:segu\w+|mant\w+|conserv\w+|rispett\w+|prosegu\w+|con|stess\w|follow\w*|keep\w*|with|same)(?: [\w']+){{0,3}}? (?:\w+')?{_SLOPE}(?! (?:(?:by|from|of|a|d\w+) )?\d)(?! \w+[ '](?:the )?{_PARTS[2:]})",
        r"\b(?:segu\w+|follow\w*) (?:l'|the )(?:asse|axis)\b(?! (?:de\w+[ ']|of (?:the )?)(?!the |rest|rovin|ruder|torr|edific|remains|ruin|tower|building))",
        rf"\b(?:segu(?:i|e|a|endo|ire|ano)|follow(?:ing|s)?) {_REMAINS}(?!'| in p)",
        # to lean
        r"\b(?:pendere|penda|pendano|inclinal[aoie]|inclinarl[aoie])\b(?! (?:i|il|le|la) (?:mur|facc|paret))",
        r"\b(?:let|make|have|should|must)(?: (?:it|them|the (?!walls?\b|faces?\b|sides?\b)\w+))? (?:lean|tilt)\b",
        r"\b(?:fall[aoie]|lascial[aoie]|tienil[aoie]|rendil[aoie]|(?:ri)?alzal[aoie]|costruiscil[aoie]|voglio|(?:make|keep|raise|build) it) (?:pendent[ei]|inclinat[aoie]|stort[aoie]|leaning|tilted)\b",
        # leaning as they do
        rf"\b(?:pendent[ei]|inclinat[aoie]|stort[aoie]|fuori (?:di )?piombo|leaning|tilted|out of plumb) (?:come|quanto|as|like) (?:(?:lo )?sono )?(?:{_REMAINS}|la torre\b|the tower\b|adesso|ora|oggi|now|it is)")}
_NOT = r"\b(?:non|senza|n[eé]|mai|evita\w*|not|no|nor|never|without|avoid\w*|cannot|\w+n't)\b"
_CLAUSE = r"[.,;:!?()\n]|\b(?:ma|però|invece|but|instead)\b"
_UPRIGHT = r"\b(?:di?ritt|vertical|upright)\w*"
_ELSE = r"\b(?:filar\w+|cors[oi]|conc[io]|blocch\w+|pietr\w+|mattoni?|intervall\w+|distanz\w+|courses?|blocks?|stones?|bricks?|intervals?|spac\w+)\b"  # that may be regular too
_YES = r"s[iì]|ok|okay|va bene|va benissimo|certo|certamente|d'accordo|esatto|procedi|fall[aoie]|fai pure|yes|sure|go ahead|do it|agreed"
_MORE = r"grazie|per favore|per piacere|pure|così|please|thanks|thank you|like (?:this|that)"
_AS = rf"(?:come|segui|segua|seguendo|as|like|follow|following) {_REMAINS}(?: do\b)?"
_BY = r"(?:(?:di|by) )?(?:(?:circa|about) )?\d+(?:[.,]\d+)? ?(?:gradi|degrees|°)(?: (?:verso|to the|towards|to) (?:nord|sud|est|ovest|north|south|east|west)(?:[- ]?(?:est|ovest|east|west))?)?"
WORDS = 6  # before what is asked: a "not" farther back is of something else


def _plain(request: str) -> str:
    return " ".join(request.replace("\u2019", "'").lower().split())


def _only(text: str, *words: str) -> bool:
    """Whether there is nothing but these ``words`` in ``text``."""
    return bool(re.fullmatch(rf"\W*(?:(?:{'|'.join(words)})(?!\w)\W*)+", text))


def asks(what: str, request: str) -> bool:
    """Whether the ``request`` asks for ``what`` - "regular", "lean" -, and neither for its contrary nor for something else that is called so."""
    text = _plain(request)
    if what == "lean":
        if re.search(_UPRIGHT, re.sub(rf"{_NOT} (?:\w+ )?{_UPRIGHT}", "", text)):
            return False
        if _only(text, _YES, _MORE, _AS) and re.search(_AS, text):
            return True
    for pattern in _ASKS[what]:
        for found in re.finditer(pattern, text):
            before, after = re.split(_CLAUSE, text[:found.start()])[-1].split()[-WORDS:], text[found.end():]
            beside = " ".join(before[-2:])
            if re.search(_NOT, " ".join(before)) or re.match(rf"\s*(?:\w+ )?{_NOT}", after):
                continue
            if what == "lean" and re.search(_PARTS, found[0] if not re.match(r"inclinat|pendent|stort|leaning|tilted", found[0]) else beside) or what == "regular" and re.search(_ELSE, f"{beside} {' '.join(after.split()[:1])}"):
                continue
            return True
    return False


def agrees(what: str, request: str) -> bool:
    """Whether it is a yes to what was said before, with nothing else; to a lean also "as the remains", or by how many degrees."""
    text = _plain(request)
    return _only(text, _YES, _MORE) and bool(re.search(rf"\b(?:{_YES})(?!\w)", text)) or \
        what == "lean" and (asks(what, request) or _only(text, _YES, _MORE, _BY) and bool(re.search(_BY, text)))


def allows(what: str, request: str, offered: bool) -> bool:
    """Whether the user wants ``what`` is theirs to decide: the ``request`` asks for it, or agrees to it when it was ``offered`` just
    before. An empty one is of a program that does not say what was asked."""
    return asks(what, request) or offered and (agrees(what, request) or not request.strip())


__all__ = ["agrees", "allows", "asks"]
