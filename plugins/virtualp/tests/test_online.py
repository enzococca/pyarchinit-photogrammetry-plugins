"""What goes out of the computer when Jarvis works: to OpenAI and to the map service, and what comes back."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from ppg_virtualp import online, places
from ppg_virtualp.jarvis import Jarvis
from ppg_virtualp.server import serve
from test_server import ask


class Fake(BaseHTTPRequestHandler):
    """OpenAI and Nominatim: keeps what it is asked, answers what the test wants."""
    seen, answers = [], {}

    def _reply(self, body=b""):
        path = self.path.split("?")[0]
        type(self).seen.append((self.path, dict(self.headers), body))
        status, out = self.answers.get(path, (404, {}))
        out = out.encode() if isinstance(out, str) else json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self._reply()

    def do_POST(self):
        self._reply(self.rfile.read(int(self.headers["Content-Length"])))

    def log_message(self, *a):
        pass


@pytest.fixture
def world(tmp_path):
    Fake.seen, Fake.answers = [], {}
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    jarvis = Jarvis(tmp_path / "r", get_key=lambda k: "sk-vera", url=f"{base}/v1/realtime/client_secrets", token="")
    s = serve(tmp_path / "p", web=tmp_path, jarvis=jarvis)
    s.base = base
    yield s
    s.close()
    httpd.shutdown()
    httpd.server_close()


def said(text, notes=()):
    return {"output": [{"type": "web_search_call"},
                       {"type": "message", "content": [{"type": "output_text", "text": json.dumps(text),
                                                        "annotations": list(notes)}]}]}


def test_a_search_comes_back_with_its_sources_numbered(world):
    link = "([museo.it](https://www.museo.it/a?utm_source=openai&x=1))"
    found = {"titolo": "Torri", "risposta": f"Sono molte {link}.", "punti": [f"Una **alta** {link}.", "Due."]}
    note = {"type": "url_citation", "url": "https://www.museo.it/a?x=1", "title": "Il museo"}
    Fake.answers = {"/v1/responses": (200, said(found, [note]))}
    status, data, _ = ask(world, "POST", "/api/jarvis/cerca", {"domanda": "torri", "dove": "archivi"})
    assert status == 200 and json.loads(data) == {
        "titolo": "Torri", "risposta": "Sono molte.", "punti": ["Una alta [1].", "Due."],
        "fonti": [{"titolo": "Il museo", "url": "https://www.museo.it/a?x=1", "sito": "museo.it"}]}
    _, headers, body = Fake.seen[0]
    sent = json.loads(body)
    assert headers["Authorization"] == "Bearer sk-vera" and sent["store"] is False
    assert "europeana.eu" in sent["tools"][0]["filters"]["allowed_domains"]
    assert ask(world, "POST", "/api/jarvis/cerca", {"domanda": " "})[0] == 400


def test_links_that_are_not_pages_are_not_sources():
    text = {"titolo": "t", "risposta": "r", "punti": ["a"]}
    notes = [{"type": "url_citation", "url": u} for u in ("javascript:alert(1)", "https://[rotto", "ftp://x.it/a")]
    assert online.with_sources(said(text, notes))["fonti"] == []


def test_the_tour_and_the_second_look_at_the_slides(world):
    stops = [{"slide": 1, "mossa": "smonta", "mostra": "", "racconto": "Ecco."}]
    Fake.answers = {"/v1/responses": (200, said({"tappe": stops}))}
    status, data, _ = ask(world, "POST", "/api/jarvis/visita", {"minuti": 99, "materiale": "m", "lingua": "en"})
    assert status == 200 and json.loads(data) == {"tappe": stops}
    sent = json.loads(Fake.seen[0][2])
    assert "Durata: 15 minuti" in sent["input"] and "in inglese" in sent["instructions"]
    slide = [{"titolo": "t", "righe": ["a"], "appunti": ""}]
    Fake.answers = {"/v1/responses": (200, said({"slide": slide}))}
    assert json.loads(ask(world, "POST", "/api/jarvis/scrivi", {"slide": slide})[1]) == {"slide": slide}
    Fake.answers = {"/v1/responses": (200, {"output": []})}
    status, data, _ = ask(world, "POST", "/api/jarvis/scrivi", {"slide": slide})
    assert status == 502 and "revisione" in json.loads(data)["errore"]


def test_the_open_conversation_has_the_tools_of_the_page_and_says_no_key(world):
    Fake.answers = {"/v1/live/sessions": (200, {"transport": {"sdp": "v=0 risposta"}})}
    tool = {"name": "mostra", "description": "d", "parameters": {"type": "object", "properties": {}}}
    body = {"sdp": "v=0 offerta", "voce": "lino", "lingua": "en", "contesto": "La torre",
            "strumenti": [tool, tool, {"name": "con spazio"}, "x"]}
    status, data, _ = ask(world, "POST", "/api/jarvis/live", body)
    assert status == 200 and json.loads(data) == {"sdp": "v=0 risposta"}
    sent = json.loads(Fake.seen[0][2])
    session, work = sent["session"], sent["session"]["delegation"]["responses"]
    assert sent["transport"] == {"type": "webrtc", "sdp": "v=0 offerta"}
    assert session["audio"]["output"]["voice"] == "lino" and "La torre" in session["instructions"]
    assert [t["name"] for t in work["tools"]] == ["mostra", "chiudi_conversazione"]
    assert "in inglese" in work["instructions"] and "La torre" in work["instructions"]
    assert b"sk-vera" not in data
    assert ask(world, "POST", "/api/jarvis/live", {"sdp": "altro"})[0] == 400


def test_the_translation_uses_its_own_brief_secret(world):
    Fake.answers = {"/v1/realtime/translations/client_secrets": (200, {"value": "ek_t"}),
                    "/v1/realtime/translations/calls": (200, "v=0 tradotto")}
    status, data, _ = ask(world, "POST", "/api/jarvis/traduci", {"sdp": "v=0 o", "lingua": "de"})
    assert status == 200 and json.loads(data) == {"sdp": "v=0 tradotto"}
    assert [s[1]["Authorization"] for s in Fake.seen] == ["Bearer sk-vera", "Bearer ek_t"]
    assert Fake.seen[1][2] == b"v=0 o" and Fake.seen[1][1]["Content-Type"] == "application/sdp"
    assert ask(world, "POST", "/api/jarvis/traduci", {"sdp": "v=0 o", "lingua": "klingon"})[0] == 400


def test_every_request_to_openai_needs_the_pass_of_the_page(tmp_path):
    s = serve(tmp_path, web=tmp_path, jarvis=Jarvis(tmp_path / "r", get_key=lambda k: "sk-x", token="segreto"))
    try:
        for what in ("live", "traduci", "cerca", "visita", "scrivi"):
            assert ask(s, "POST", f"/api/jarvis/{what}", {"sdp": "v=0", "domanda": "x"})[0] == 403, what
    finally:
        s.close()


FOUND = {"name": "San Gimignano", "display_name": "San Gimignano, Siena, Toscana", "addresstype": "town",
         "lat": "43.4677", "lon": "11.0432", "boundingbox": ["43.38", "43.53", "10.94", "11.11"],
         "geojson": {"type": "Polygon", "coordinates": [[[10.94123456, 43.4], [11, 43.4], [11, 43.5]]]}}


def test_a_place_is_found_once_and_only_its_name_goes_out(world):
    world._httpd.places = places.Places(f"{world.base}/search", pause=0)
    Fake.answers = {"/search": (200, [FOUND])}
    path = "/api/luoghi?q=San%20Gimignano&vicino=10,43,12,44"
    status, data, _ = ask(world, "GET", path)
    out = json.loads(data)
    assert status == 200 and out["nome"] == "San Gimignano" and out["box"] == [10.94, 43.38, 11.11, 43.53]
    assert out["confine"]["coordinates"][0][0] == [10.94123, 43.4] and (out["lon"], out["lat"]) == (11.0432, 43.4677)
    ask(world, "GET", path)
    assert len(Fake.seen) == 1 and "viewbox=10%2C43%2C12%2C44" in Fake.seen[0][0]
    assert Fake.seen[0][1]["User-Agent"] == places.AGENT and "Referer" not in Fake.seen[0][1]
    assert ask(world, "GET", path, header=False)[0] == 403 and ask(world, "GET", "/api/luoghi?q=")[0] == 400
    Fake.answers = {"/search": (200, [])}
    assert ask(world, "GET", "/api/luoghi?q=nessuno")[0] == 404
    Fake.answers = {"/search": (503, {})}
    status, data, _ = ask(world, "GET", "/api/luoghi?q=altro")
    assert status == 502 and "connessione" in json.loads(data)["errore"]
