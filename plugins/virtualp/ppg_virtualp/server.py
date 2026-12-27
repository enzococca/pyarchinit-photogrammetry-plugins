"""The server of the application, on this computer only: the built pages, and the presentations kept as folders
``<presentations>/<id>/`` (presentazione.json, immagini/, modelli/). Routes, checks and messages are those of
``server/archivio.mjs`` of VirtualP."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .places import Places

WEB = Path(__file__).parent / "web"
TYPES = {".json": "application/json", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".gif": "image/gif", ".glb": "model/gltf-binary",
         ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf"}  # what a presentation may hold
PAGE_TYPES = {**TYPES, ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript",
              ".css": "text/css", ".wasm": "application/wasm", ".svg": "image/svg+xml",
              ".task": "application/octet-stream", ".tflite": "application/octet-stream", ".gz": "application/gzip"}
MAX_UPLOAD = 1024 ** 3
MAX_RECORDING = 4 << 30  # a long talk, filmed
MAX_JSON = 20_000_000
LOCAL_HOST = re.compile(r"^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")
# names Windows reads as devices, whatever their ending
RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.IGNORECASE)
ROUTE = re.compile(r"^/(api/presentazioni|presentazioni|api/pdf)(?:/([^/]+))?(?:/(.*))?$")


class Refused(Exception):
    def __init__(self, status: int, text: str):
        super().__init__(text)
        self.status = status


def id_from_title(title: str, used=()) -> str:
    plain = unicodedata.normalize("NFD", title).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:50] or "presentazione"
    if RESERVED.match(base):
        base = f"{base}-p"
    name, n = base, 2
    while name in used:
        name, n = f"{base}-{n}", n + 1
    return name


class Archive:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def folder(self, pid: str) -> Path:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", pid):
            raise Refused(400, "Nome di presentazione non valido")
        return self.root / pid

    def file(self, pid: str, path: str) -> Path:
        """A file of a presentation: never outside its folder, and only of the types it may hold."""
        base, pieces = self.folder(pid), path.split("/")
        if any(not p or p.startswith(".") or re.search(r"[\\\0:]|[. ]$", p)
               or RESERVED.match(p) for p in pieces) \
                or Path(path).suffix.lower() not in TYPES:
            raise Refused(400, "File non ammesso")
        return base.joinpath(*pieces)

    def ids(self) -> list[str]:
        self.root.mkdir(parents=True, exist_ok=True)
        return [d.name for d in self.root.iterdir() if d.is_dir() and re.match(r"[a-z0-9]", d.name)]

    def read(self, pid: str) -> dict:
        try:
            return json.loads((self.folder(pid) / "presentazione.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise Refused(404, "Presentazione non trovata") from None
        except ValueError:
            raise Refused(500, "Il file della presentazione è rovinato") from None

    def parts(self, pid: str, model: str) -> list[str]:
        """The names of the pieces of a model, for the builder to choose which to show."""
        if not re.fullmatch(r"modelli/[^/]+", model):
            raise Refused(400, "Modello non valido")
        folder = self.file(pid, f"{model}/EM/proxies/x.glb").parent
        names = [f.stem for f in folder.iterdir()
                 if f.suffix.lower() == ".glb" and not f.name.startswith(".")] if folder.is_dir() else []
        return sorted(names, key=lambda n: [(0, int(x), "") if x.isdecimal() else (1, 0, x)
                                            for x in re.split(r"(\d+)", n.lower()) if x])

    def write(self, pid: str, data) -> None:
        if not isinstance(data, dict) or not isinstance(data.get("titolo"), str) or not isinstance(data.get("scene"), list):
            raise Refused(400, "Presentazione non valida")
        folder = self.folder(pid)
        if not folder.is_dir():
            raise Refused(404, "Presentazione non trovata")
        new = folder / f"presentazione.json.{os.getpid()}-{threading.get_ident()}"
        new.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        new.replace(folder / "presentazione.json")  # all or nothing

    def listed(self) -> list[dict]:
        out = []
        for pid in self.ids():
            try:
                data = self.read(pid)
                changed = (self.folder(pid) / "presentazione.json").stat().st_mtime * 1000
                out.append({"id": pid, "titolo": data["titolo"], "scene": len(data["scene"]), "modificata": changed})
            except (Refused, OSError, KeyError, TypeError):
                continue  # a broken folder does not hide the others
        return sorted(out, key=lambda v: -v["modificata"])

    def create(self, title) -> str:
        name = str(title or "").strip() or "Nuova presentazione"
        pid = id_from_title(name, self.ids())
        self.folder(pid).mkdir()
        self.write(pid, {"titolo": name, "scene": []})
        return pid

    def duplicate(self, pid: str) -> str:
        data = self.read(pid)
        title = f"{data['titolo']} (copia)"
        new = id_from_title(title, self.ids())
        shutil.copytree(self.folder(pid), self.folder(new))
        self.write(new, {**data, "titolo": title})
        return new

    def trash(self, pid: str) -> None:
        """Nothing is deleted: the folder goes into ``.cestino``."""
        self.read(pid)
        bin_ = self.root / ".cestino"
        bin_.mkdir(exist_ok=True)
        self.folder(pid).rename(bin_ / f"{pid}-{int(time.time() * 1000)}")


def pptx_to_pdf(data: bytes) -> bytes:
    """PowerPoint to PDF with LibreOffice, in a temporary folder."""
    with tempfile.TemporaryDirectory(prefix="virtualp-") as tmp:
        deck = Path(tmp) / "slide.pptx"
        deck.write_bytes(data)
        for program in ("soffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice", "libreoffice"):
            try:
                subprocess.run([program, f"-env:UserInstallation={(Path(tmp) / 'profilo').as_uri()}", "--headless",
                                "--convert-to", "pdf", "--outdir", tmp, str(deck)],
                               check=True, capture_output=True, timeout=180, close_fds=False)
            except FileNotFoundError:
                continue
            except (subprocess.SubprocessError, OSError):
                raise Refused(422, "La conversione non è riuscita. Esporta la presentazione in PDF da PowerPoint "
                                   "e importa quello.") from None
            pdf = Path(tmp) / "slide.pdf"
            if not pdf.is_file():
                raise Refused(422, "LibreOffice non riesce ad aprire questo file. Prova a esportarlo in PDF da PowerPoint.")
            return pdf.read_bytes()
    raise Refused(501, "Per i file PowerPoint serve LibreOffice. In alternativa esporta in PDF e importa quello.")


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._handle()

    do_HEAD = do_POST = do_PUT = do_DELETE = do_GET

    def _send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, value, status: int = 200) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json")

    def _file(self, path: Path) -> None:
        """The file, or the piece of it asked with ``Range`` (videos are read in pieces)."""
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        wanted = re.match(r"^bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if wanted and (wanted[1] or wanted[2]):
            if wanted[1]:
                start, end = int(wanted[1]), min(end, int(wanted[2])) if wanted[2] else end
            else:
                start = max(0, size - int(wanted[2]))
            status = 206 if start <= end else 416
        length = max(0, end - start + 1) if status != 416 else 0
        self.send_response(status)
        if status != 200:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}" if status == 206 else f"bytes */{size}")
        self.send_header("Content-Type", PAGE_TYPES.get(path.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            with path.open("rb") as f:
                f.seek(start)
                while length and (block := f.read(min(length, 1 << 20))):
                    self.wfile.write(block)
                    length -= len(block)

    def _length(self, most: int) -> int:
        if self.headers.get("Transfer-Encoding") or (self.command == "PUT" and self.headers.get("Content-Length") is None):
            raise Refused(411, "Invio senza lunghezza: non è ammesso")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "Dati non leggibili") from None
        if n < 0 or n > most:
            raise Refused(413, "File troppo grande")
        return n

    def _body(self) -> dict:
        try:
            data = json.loads(self.rfile.read(self._length(MAX_JSON)).decode("utf-8") or "{}")
        except ValueError:
            raise Refused(400, "Dati non leggibili") from None
        return data

    def _handle(self):
        try:
            # only from this computer, and changes only from the application's pages (other sites cannot send the header)
            if not LOCAL_HOST.match(self.headers.get("Host") or ""):
                raise Refused(403, "Accesso non consentito")
            read = self.command in ("GET", "HEAD")
            if not read and self.headers.get("X-VirtualP") != "1":
                raise Refused(403, "Accesso non consentito")
            path = urlsplit(self.path).path
            if path == "/api/jarvis" or path.startswith("/api/jarvis/"):
                return self._jarvis(path[len("/api/jarvis/"):], read)
            if path == "/api/luoghi":
                return self._place(read)
            m = ROUTE.match(path)
            if m is None:
                return self._static(path, read)
            what, pid, rest = m[1], unquote(m[2] or ""), unquote(m[3] or "")
            archive = self.server.archive
            if what == "presentazioni":
                if not read or not pid or not rest:
                    raise Refused(404, "Non trovato")
                f = archive.file(pid, rest)
                if not f.is_file():
                    raise Refused(404, f"File non trovato: {rest}")
                return self._file(f)
            if what == "api/pdf":
                if self.command != "POST":
                    raise Refused(405, "Metodo non ammesso")
                return self._send(200, pptx_to_pdf(self.rfile.read(self._length(MAX_UPLOAD))), "application/pdf")
            kind = (self.command, bool(pid), "" if not rest else "duplica" if rest == "duplica" else "file")
            if kind == ("GET", False, ""):
                return self._json(archive.listed())
            if kind == ("POST", False, ""):
                return self._json({"id": archive.create(self._body().get("titolo"))}, 201)
            if kind == ("GET", True, ""):
                return self._json(archive.read(pid))
            if kind == ("GET", True, "file"):
                return self._json(archive.parts(pid, rest))
            if kind == ("PUT", True, ""):
                archive.write(pid, self._body())
                return self._json({"ok": True})
            if kind == ("DELETE", True, ""):
                archive.trash(pid)
                return self._json({"ok": True})
            if kind == ("POST", True, "duplica"):
                return self._json({"id": archive.duplicate(pid)}, 201)
            if kind == ("PUT", True, "file"):
                return self._upload(pid, rest)
            raise Refused(405, "Metodo non ammesso")
        except Refused as exc:
            self._json({"errore": str(exc)}, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self._json({"errore": "Errore nel salvataggio su disco"}, 500)

    def _place(self, read: bool) -> None:
        if self.headers.get("X-VirtualP") != "1":  # it asks a service of others: only for the application's pages
            raise Refused(403, "Accesso non consentito")
        if not read:
            raise Refused(405, "Metodo non ammesso")
        asked = parse_qs(urlsplit(self.path).query)
        name = asked.get("q", [""])[0].strip()[:160]
        if not name:
            raise Refused(400, "Manca il nome del luogo")
        try:
            found = self.server.places.find(name, asked.get("vicino", [""])[0])
        except (OSError, ValueError, KeyError):
            raise Refused(502, "La ricerca dei luoghi non risponde: controlla la connessione") from None
        if found is None:
            raise Refused(404, f'Non trovo "{name}" sulla mappa')
        self._json(found)

    def _jarvis(self, what: str, read: bool) -> None:
        jarvis = self.server.jarvis
        if jarvis is None:
            raise Refused(404, "Non trovato")
        if read and not what:
            return self._json({**jarvis.status(), "strumenti": jarvis.specs() + jarvis.actions()})
        # what spends, reads the project or acts: only the page opened by this program (not any process on it)
        if jarvis.token and not secrets.compare_digest(self.headers.get("X-Jarvis") or "", jarvis.token):
            raise Refused(403, "Per usare Jarvis apri la presentazione dal programma")
        if self.command == "PUT" and what.startswith("file/"):
            return self._recording(jarvis, what[len("file/"):])
        if self.command != "POST":
            raise Refused(405, "Metodo non ammesso")
        body = self._body()
        if not isinstance(body, dict):
            raise Refused(400, "Dati non leggibili")
        if what == "segreto":
            return self._json(jarvis.secret(str(body.get("modello")), str(body.get("lingua")),
                                            str(body.get("contesto") or ""), body.get("dove") == "costruttore"))
        work = {"live": jarvis.live, "traduci": jarvis.translate, "cerca": jarvis.search, "visita": jarvis.tour,
                "scrivi": jarvis.rewrite}.get(what)
        if work is not None:
            return self._json(work(body))
        if what == "strumento":
            return self._json(jarvis.run(str(body.get("nome")), body.get("argomenti")))
        if what == "vista":
            return self._json(jarvis.shot())
        if what == "azione":
            return self._json(jarvis.act(str(body.get("nome")), body.get("argomenti"),
                                         body.get("confermata") is True, body.get("chunk")))
        if what == "azione/stato":
            return self._json(jarvis.job(str(body.get("lavoro"))))
        if what == "azione/ferma":
            return self._json(jarvis.stop())
        raise Refused(404, "Non trovato")

    def _recording(self, jarvis, name: str) -> None:
        left = self._length(MAX_RECORDING)
        f = jarvis.place(unquote(name))
        try:
            with f.open("wb") as out:
                while left:
                    block = self.rfile.read(min(left, 1 << 20))
                    if not block:
                        raise Refused(400, "Invio interrotto")
                    out.write(block)
                    left -= len(block)
        except (Refused, OSError):
            f.unlink(missing_ok=True)
            raise
        self._json({"file": f.name}, 201)

    def _upload(self, pid: str, rest: str) -> None:
        archive = self.server.archive
        archive.read(pid)
        if not re.match(r"(immagini|modelli)/", rest):
            raise Refused(400, "File non ammesso")
        left = self._length(MAX_UPLOAD)
        f = archive.file(pid, rest)
        f.parent.mkdir(parents=True, exist_ok=True)
        partial = f.with_name(f.name + ".parziale")
        try:
            with partial.open("wb") as out:
                while left:
                    block = self.rfile.read(min(left, 1 << 20))
                    if not block:
                        raise Refused(400, "Invio interrotto")
                    out.write(block)
                    left -= len(block)
            partial.replace(f)
        finally:
            partial.unlink(missing_ok=True)
        self._json({"ok": True}, 201)

    def _static(self, path: str, read: bool) -> None:
        if not read:
            raise Refused(404, "Non trovato")
        rel = unquote(path).lstrip("/") or "index.html"
        pieces = rel.split("/")
        if any(not p or p.startswith(".") or re.search(r"[\\\0:]", p) for p in pieces):
            raise Refused(404, "Non trovato")
        for root in (self.server.extra if pieces[0] == "models" else None, self.server.web):
            if root is not None and root.joinpath(*pieces).is_file():
                return self._file(root.joinpath(*pieces))
        raise Refused(404, "Non trovato")


class Server:
    def __init__(self, httpd: ThreadingHTTPServer):
        self._httpd = httpd
        self.jarvis = httpd.jarvis
        self.url = f"http://127.0.0.1:{httpd.server_address[1]}"
        self.presentations: Path = httpd.archive.root
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64  # a page asks for many files at once: with the usual 5 some were refused


def serve(presentations: Path, web: Path = WEB, extra: Path | None = None, port: int = 0, jarvis=None) -> Server:
    """The application on 127.0.0.1 (``port`` 0: a free one), in a thread of its own."""
    httpd = _Server(("127.0.0.1", port), _Handler)
    httpd.archive = Archive(presentations)
    httpd.web, httpd.extra = Path(web), None if extra is None else Path(extra)
    httpd.jarvis, httpd.places = jarvis, Places()
    return Server(httpd)
