"""Plugin-owned Italian and English text pairs."""
from __future__ import annotations


def t(it: str, en: str) -> str:
    try:
        from pyarchinit_photogrammetry.gui import i18n

        return it if i18n.current() == "it" else en
    except Exception:
        return it
