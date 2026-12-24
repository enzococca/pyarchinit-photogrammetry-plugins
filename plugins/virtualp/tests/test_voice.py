"""The Italian speech model, downloaded on demand and checked."""
import hashlib

import pytest
from ppg_virtualp.voice import VOICE_SHA256, VOICE_URL, install_voice, voice_path
from test_server import ask


@pytest.fixture
def source(tmp_path):
    f = tmp_path / "release" / "voce-it.tar.gz"
    f.parent.mkdir()
    f.write_bytes(b"model" * 1000)
    return f


def test_downloads_and_checks(tmp_path, source):
    steps = []
    path = install_voice(tmp_path / "dati", url=source.as_uri(), sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                         progress=lambda f, m="": steps.append(f))
    assert path == voice_path(tmp_path / "dati") and path.read_bytes() == source.read_bytes()
    assert steps and steps[-1] == 1.0


def test_wrong_file_is_refused_and_removed(tmp_path, source):
    with pytest.raises(ValueError):
        install_voice(tmp_path / "dati", url=source.as_uri())
    assert not list((tmp_path / "dati" / "models").iterdir())
    assert len(VOICE_SHA256) == 64 and VOICE_URL.endswith("/virtualp-voice/voce-it.tar.gz")


def test_served_under_models(tmp_path, source):
    from ppg_virtualp.server import serve

    (tmp_path / "web").mkdir()
    server = serve(tmp_path / "p", web=tmp_path / "web", extra=tmp_path / "dati")
    try:
        assert ask(server, "GET", "/models/voce-it.tar.gz")[0] == 404
        install_voice(tmp_path / "dati", url=source.as_uri(), sha256=hashlib.sha256(source.read_bytes()).hexdigest())
        assert ask(server, "GET", "/models/voce-it.tar.gz")[:2] == (200, source.read_bytes())
    finally:
        server.close()


def test_the_certificates_of_the_program_are_used(tmp_path, source, monkeypatch):
    import urllib.request

    from pyarchinit_photogrammetry import updates

    seen, real = [], urllib.request.urlopen
    monkeypatch.setattr(updates, "_ssl_context", lambda: "the program's")
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout, context=None: seen.append(context) or real(url))
    install_voice(tmp_path / "dati", url=source.as_uri(), sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    assert seen == ["the program's"]
