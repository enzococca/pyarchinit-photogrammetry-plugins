"""Texts of the plugin in the language of the interface.

What is stored in the project (``chunk.meta["anomalies"]``) and in the files is data: targets (``wall``,
``ditch``), outcomes and checks never change with the language; the pane shows them through :func:`target_name` and
:func:`check_name`."""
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


TARGETS = {"wall": ("muro", "wall"), "ditch": ("fossato", "ditch")}


def target_name(target: str) -> str:
    return t(*TARGETS.get(target, (target, target)))


def check_name(check: str) -> str:
    return {"confirmed": t("confermata", "confirmed"), "contradicted": t("smentita", "contradicted"),
            "untested": t("non verificata", "untested")}.get(check, check)


LAYER = "Anomalie concordanti"  # the layer of the view (one name, as the program's own layers)
SITE_WARNING = ("Le anomalie mostrano siti non scavati: pubblicarle può favorire scavi clandestini.",
                "The anomalies show unexcavated sites: publishing them can help illicit digging.")


def site_warning() -> str:
    return t(*SITE_WARNING)
