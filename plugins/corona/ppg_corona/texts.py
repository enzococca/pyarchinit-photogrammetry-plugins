"""Texts of the plugin in the language of the interface.

What is stored in the project (``chunk.meta["corona"]``) and in the files is data: step names, product kinds and
camera systems never change with the language; the pane shows them through :func:`step_name` and
:func:`product_name`."""
from __future__ import annotations


def lang() -> str:
    """``en`` when the interface speaks English, else ``it`` (also without the interface)."""
    try:
        from pyarchinit_photogrammetry.gui import i18n

        return "en" if i18n.current() == "en" else "it"
    except Exception:  # noqa: BLE001 - the program without its interface
        return "it"


def t(it: str, en: str) -> str:
    """The Italian text, or the English one when the interface speaks English."""
    return en if lang() == "en" else it


# the steps of a run: (Italian, English)
STEPS = {
    "scans": ("Scansioni: copie, fotogramma aft ruotato, copie a 1/16", "Scans: copies, aft frame rotated, 1/16 copies"),
    "reference": ("DEM di riferimento sull'ellissoide", "Reference DEM on the ellipsoid"),
    "cameras": ("Camere iniziali dagli angoli", "Initial cameras from the corners"),
    "adjust": ("Compensazione a 1/16", "Bundle adjustment at 1/16"),
    "strip": ("Striscia a 1/16 allineata al DEM di riferimento", "Strip at 1/16 aligned to the reference DEM"),
    "intrinsics": ("Focale e moto del film", "Focal length and film motion"),
    "site_first": ("Area: primo passaggio e allineamento", "Area: first pass and alignment"),
    "site_final": ("Area: DEM e ortofoto con le camere allineate", "Area: DEM and orthophoto with the aligned cameras"),
    "distortion": ("Correzione della deformazione del film", "Correction of the film distortion"),
    "check": ("Verifica su metà riquadro", "Check on half boxes"),
    "products": ("Prodotti e accuratezza", "Products and accuracy"),
}

# the products of a run: (Italian, English)
PRODUCTS = {
    "ortho": ("Ortofoto CORONA", "CORONA orthophoto"),
    "dem5": ("DEM CORONA 5 m", "CORONA DEM 5 m"),
    "dem10": ("DEM CORONA 10 m", "CORONA DEM 10 m"),
    "diff": ("Differenza CORONA - riferimento", "Difference CORONA - reference"),
}


def step_name(step: str) -> str:
    return t(*STEPS.get(step, (step, step)))


def product_name(kind: str) -> str:
    return t(*PRODUCTS.get(kind, (kind, kind)))
