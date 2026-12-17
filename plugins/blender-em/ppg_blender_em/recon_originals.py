"""Which objects of Blender are those a reconstruction was built of, renamed or not.

The live link (``blender_live.py``, which has the same rule) writes on each the proposal it is of, its name then and its name at
the last look. Blender copies what is written on an object with it, so that a copy says the name of its original and not its own:
a copy never stands for the original by itself. When it cannot be told, nothing is taken, and the candidates are named.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from .recon_guard import LINK, Refused
from .texts import t

PROPOSAL, ORIGINAL, CALLED = MARKS = LINK + "proposal", LINK + "original", LINK + "called"


def sure(name: str, props: Mapping) -> bool:
    """Whether a marked object is the original its marks speak of: it has the name of then, or that of the last look."""
    return name in (props.get(ORIGINAL), props.get(CALLED))


def of_another(name: str, props: Mapping, proposal: str, live: Iterable[str]) -> bool:
    """Whether an object is the original of one of the ``live`` proposals that is not ``proposal``."""
    return props.get(PROPOSAL) != proposal and props.get(PROPOSAL) in live and sure(name, props)


def originals(objects: Iterable[str], proposal: str, there: Mapping[str, Mapping], others: Mapping[str, Iterable[str]]) -> tuple[dict, dict]:
    """What each of the ``objects`` of ``proposal`` is called now, ``{name then: name now}``, and those of which this is not known,
    ``{name then: [the objects that may be it]}``; those that are gone are in neither. ``there``: the custom properties of the
    objects of PPG Ricostruzioni, by name; ``others``: the objects of the other proposals that stand, by id: none of these is taken."""
    taken = {n for names in others.values() for n in names}
    called, unsure = {}, {}
    for name in objects:
        mine = [n for n, props in there.items() if proposal and props.get(PROPOSAL) == proposal and props.get(ORIGINAL) == name]
        good = [n for n in mine if sure(n, there[n])]
        if not good:
            good = [name] if name in there and name not in mine and not of_another(name, there[name], proposal, others) else []
            good += [n for n in mine if n not in taken]
            if good != [name]:
                if good:
                    unsure[name] = good
                continue
        if len(good) == 1:
            called[name] = good[0]
        else:
            unsure[name] = good
    return called, unsure


def unsure_text(name: str, candidates: list[str]) -> str:
    """What to do when the original ``name`` may be one of the ``candidates``. The pane does not see a new name by itself."""
    return _unsure(name, candidates) + t(", poi premi Rileggi Blender nel pannello", ", then press Read Blender again in the pane")


def _unsure(name: str, candidates: list[str]) -> str:
    listed = ", ".join(t("«{0}»", "'{0}'").format(n) for n in candidates)
    if name in candidates:
        return t("Più oggetti di Blender possono essere «{0}»: {1}. Lascia in «PPG Ricostruzioni» solo quello giusto",
                 "Several objects of Blender may be '{0}': {1}. Leave only the right one in 'PPG Ricostruzioni'").format(name, listed)
    if len(candidates) == 1:
        return t("«{0}» non c'è più in Blender, e {1} può esserne una copia: se è quello giusto, chiamalo «{0}»",
                 "'{0}' is no longer in Blender, and {1} may be a copy of it: if it is the right one, call it '{0}'").format(name, listed)
    return t("«{0}» non c'è più in Blender, e può essere uno di questi, o sono copie: {1}. Chiama «{0}» quello giusto",
             "'{0}' is no longer in Blender, and may be one of these, or they are copies: {1}. Call the right one '{0}'").format(name, listed)


def refuse_unsure(unsure: Mapping[str, list[str]]) -> None:
    if unsure:
        raise Refused(". ".join(unsure_text(n, c) for n, c in unsure.items()))


__all__ = ["MARKS", "sure", "of_another", "originals", "unsure_text", "refuse_unsure"]
