"""The local server that keeps the presentations and serves the application."""
import http.client
import json
from urllib.parse import quote

import pytest
from ppg_virtualp.server import serve


@pytest.fixture
def server(tmp_path):
    web = tmp_path / "web"
    (web / "wasm").mkdir(parents=True)
    (web / "index.html").write_text("<p>app</p>")
    (web / "wasm" / "a.wasm").write_bytes(b"\0asm")
    s = serve(tmp_path / "Extreme Pro" / "città", web=web)
    yield s
    s.close()


def ask(server, method, path, body=None, host=None, header=True):
    port = int(server.url.rsplit(":", 1)[1])
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"X-VirtualP": "1"} if header else {}
    if host:
        headers["Host"] = host
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    c.request(method, path, body=body, headers=headers)
    r = c.getresponse()
    data, kind = r.read(), r.getheader("Content-Type")
    c.close()
    return r.status, data, kind


def test_create_read_save_trash(server):
    status, data, _ = ask(server, "POST", "/api/presentazioni", {"titolo": "Prova è"})
    assert status == 201 and json.loads(data) == {"id": "prova-e"}
    assert ask(server, "POST", "/api/presentazioni", {"titolo": "Prova è"})[1] == b'{"id": "prova-e-2"}'
    assert ask(server, "PUT", "/api/presentazioni/prova-e/modelli/a/em.json", b'{"x": 1}')[0] == 201
    assert ask(server, "GET", "/presentazioni/prova-e/modelli/a/em.json")[1:] == (b'{"x": 1}', "application/json")
    assert ask(server, "PUT", "/api/presentazioni/prova-e", {"titolo": "Nuovo", "scene": [{}]})[0] == 200
    listed = json.loads(ask(server, "GET", "/api/presentazioni")[1])
    assert {(v["id"], v["titolo"], v["scene"]) for v in listed} >= {("prova-e", "Nuovo", 1)}
    assert json.loads(ask(server, "POST", "/api/presentazioni/prova-e/duplica")[1]) == {"id": "nuovo-copia"}
    assert ask(server, "DELETE", "/api/presentazioni/prova-e")[0] == 200
    assert ask(server, "GET", "/api/presentazioni/prova-e")[0] == 404
    assert [p.name.startswith("prova-e-") for p in (server.presentations / ".cestino").iterdir()] == [True]


def test_the_pieces_of_a_model(server):
    ask(server, "POST", "/api/presentazioni", {"titolo": "p"})
    for name in ("US%2010.glb", "US%202.glb", "nota.json"):
        assert ask(server, "PUT", f"/api/presentazioni/p/modelli/m/EM/proxies/{name}", b"x")[0] == 201
    assert json.loads(ask(server, "GET", "/api/presentazioni/p/modelli/m")[1]) == ["US 2", "US 10"]
    assert json.loads(ask(server, "GET", "/api/presentazioni/p/modelli/other")[1]) == []
    for bad in ("immagini", "modelli/..", "..%2fq%2fmodelli", "modelli/a/b"):
        assert ask(server, "GET", f"/api/presentazioni/p/{bad}")[0] == 400, bad


def test_refused(server):
    ask(server, "POST", "/api/presentazioni", {"titolo": "p"})
    assert ask(server, "POST", "/api/presentazioni", {"titolo": "q"}, header=False)[0] == 403
    assert ask(server, "GET", "/api/presentazioni", host="example.com")[0] == 403
    assert ask(server, "GET", "/index.html", host="example.com")[0] == 403
    for bad in ("modelli/..%2f..%2fx.json", "modelli/.hidden.json", "modelli/a.exe", "altro/a.json"):
        assert ask(server, "PUT", f"/api/presentazioni/p/{bad}", b"x")[0] == 400, bad
    assert ask(server, "GET", "/presentazioni/p/..%2f..%2fpresentazione.json")[0] == 400
    assert ask(server, "GET", "/%2e%2e/%2e%2e/etc/hosts")[0] == 404
    assert ask(server, "PUT", "/api/presentazioni/p", {"titolo": 3})[0] == 400


def test_folder_with_spaces_and_accents(server):
    ask(server, "POST", "/api/presentazioni", {"titolo": "p"})
    ask(server, "PUT", f"/api/presentazioni/p/modelli/{quote('muro città.glb')}", b"glTF")
    assert ask(server, "GET", f"/presentazioni/p/modelli/{quote('muro città.glb')}") == (200, b"glTF", "model/gltf-binary")
    assert ask(server, "GET", "/")[:2] == (200, b"<p>app</p>")
    assert ask(server, "GET", "/wasm/a.wasm")[2] == "application/wasm"
    assert ask(server, "GET", "/api/presentazioni/p")[0] == 200


def test_voice_model_from_the_extra_folder(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "extra" / "models").mkdir(parents=True)
    (tmp_path / "extra" / "models" / "voce-it.tar.gz").write_bytes(b"vosk")
    s = serve(tmp_path / "p", web=tmp_path / "web", extra=tmp_path / "extra")
    try:
        assert ask(s, "GET", "/models/voce-it.tar.gz")[:2] == (200, b"vosk")
    finally:
        s.close()


def test_videos_are_served_in_pieces(server):
    ask(server, "POST", "/api/presentazioni", {"titolo": "p"})
    for name in ("v.mp4", "d.pdf"):
        assert ask(server, "PUT", f"/api/presentazioni/p/immagini/{name}", b"0123456789")[0] == 201
    assert ask(server, "GET", "/presentazioni/p/immagini/d.pdf")[2] == "application/pdf"
    port = int(server.url.rsplit(":", 1)[1])
    for wanted, status, body, span in (("bytes=2-4", 206, b"234", "bytes 2-4/10"), ("bytes=-3", 206, b"789", "bytes 7-9/10"),
                                       ("bytes=8-", 206, b"89", "bytes 8-9/10"), ("bytes=20-", 416, b"", "bytes */10")):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/presentazioni/p/immagini/v.mp4", headers={"Range": wanted})
        r = c.getresponse()
        assert (r.status, r.read(), r.getheader("Content-Range"), r.getheader("Content-Type")) == (
            status, body, span, "video/mp4"), wanted
        c.close()
