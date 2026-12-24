"""VirtualP - a plugin of pyarchinit-photogrammetry: live presentations of an excavation with hand gestures and voice,
from the data of the project."""
from __future__ import annotations

from pathlib import Path

from pyarchinit_photogrammetry.plugins import Plugin

__version__ = "0.1.0"
WEB = Path(__file__).parent / "web"  # the application built from app/ (app/build.sh)
EXAMPLE = Path(__file__).parent / "example"  # an invented tower: model and em.json


class VirtualPPlugin(Plugin):
    version = __version__
    title = "VirtualP"
    description = "Live presentations of an excavation with hand gestures and voice"
