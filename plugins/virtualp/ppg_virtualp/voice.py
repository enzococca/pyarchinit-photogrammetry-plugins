"""The Italian speech model of the voice commands (Vosk small, Apache 2.0): too big to travel with the plugin, it
is downloaded when asked, checked against its fingerprint and served as ``models/voce-it.tar.gz``."""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

VOICE_URL = ("https://github.com/enzococca/pyarchinit-photogrammetry-plugins/releases/download/"
             "virtualp-voice/voce-it.tar.gz")
VOICE_SHA256 = "c1b7fab782d6c481ea3342404d419a1df1a6bedca247ef3deff213a3bc98a967"
SIZE = 47_000_000  # for the progress bar, when the server does not say


def voice_path(data_dir: Path) -> Path:
    return Path(data_dir) / "models" / "voce-it.tar.gz"


def install_voice(data_dir: Path, url: str = VOICE_URL, progress=None, sha256: str = VOICE_SHA256) -> Path:
    """Download the model into ``data_dir``; ``ValueError`` when it is not the expected file (and none is left)."""
    target = voice_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".parziale")
    digest, done = hashlib.sha256(), 0
    try:
        from pyarchinit_photogrammetry.updates import _ssl_context

        # a packaged program may not find the certificates of the Python it was built with
        with urllib.request.urlopen(url, timeout=60, context=_ssl_context()) as response, partial.open("wb") as out:
            total = int(response.headers.get("Content-Length") or SIZE)
            while block := response.read(1 << 18):
                out.write(block)
                digest.update(block)
                done += len(block)
                if progress is not None:
                    progress(min(done / total, 0.99), "Vosk")
        if digest.hexdigest() != sha256:
            raise ValueError("the downloaded file is not the expected model")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    if progress is not None:
        progress(1.0, "Vosk")
    return target
