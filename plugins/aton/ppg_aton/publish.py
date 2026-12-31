"""A chunk (textured model and unit proxies) as a scene of an ATON 3 server.

ATON has no way to upload through its REST API: the files go by its WebDAV service (digest authentication) into
the user's collection, the scene is made and rewritten through ``/api/v2``.

**Anyone with the address of a scene can open it** (ATON's "private" only hides it from the gallery) and the
files of a collection are served without a login: nothing that says where the site is goes into them.
"""
from __future__ import annotations

import http.cookiejar
import ipaddress
import json
import re
import struct
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DAV_PORT = 8081


class AtonError(RuntimeError):
    pass


def _local(host: str) -> bool:
    if host == "localhost" or host.endswith((".local", ".localhost")):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback


class Server:
    """One user on an ATON server. ``dav``: the address of its WebDAV service (the same host, port 8081,
    by default)."""

    def __init__(self, url: str, user: str, password: str, dav: str | None = None):
        parts = urllib.parse.urlsplit(url.strip().rstrip("/"))
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise AtonError(f"indirizzo non valido / not a valid address: {url}")
        if parts.scheme == "http" and not _local(parts.hostname):
            raise AtonError("fuori dalla rete locale serve https: la password viaggerebbe in chiaro / "
                            "https is needed outside the local network")
        self.url = urllib.parse.urlunsplit(parts).rstrip("/")
        self.dav = (dav or f"{parts.scheme}://{parts.hostname}:{DAV_PORT}").rstrip("/")
        self.user, self._password = user, password
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, self.dav, user, password)
        self._web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self._dav = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(passwords))

    def _call(self, opener, method: str, url: str, body: bytes | None = None, kind: str = "application/json"):
        request = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": kind})
        try:
            with opener.open(request, timeout=600) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, b""
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise AtonError(f"il server non risponde / no answer from {url}: {getattr(error, 'reason', error)}") from None

    def login(self) -> None:
        body = json.dumps({"username": self.user, "password": self._password}).encode()
        status, _ = self._call(self._web, "POST", f"{self.url}/api/v2/login", body)
        if status != 200:
            raise AtonError(f"accesso rifiutato: controlla utente e password / login refused ({status})")

    def sample_users_open(self) -> list[str]:
        """The users of ATON's sample configuration the server still takes (their passwords are in its code)."""
        found = []
        for user, password in (("ra", "ra2020"), ("bastet", "bas2020")):
            fresh = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            body = json.dumps({"username": user, "password": password}).encode()
            if self._call(fresh, "POST", f"{self.url}/api/v2/login", body)[0] == 200:
                found.append(user)
        return found

    def new_scene(self, scene: dict) -> str:
        status, data = self._call(self._web, "POST", f"{self.url}/api/v2/scenes",
                                  json.dumps({"data": scene}).encode())
        sid = json.loads(data) if status == 200 and data else False
        if not isinstance(sid, str):
            raise AtonError(f"la scena non e' stata creata / the scene was not made ({status})")
        return sid

    def rewrite_scene(self, sid: str, scene: dict) -> bool:
        """The models and units of the scene ``sid`` replaced; what was set in ATON's editor (views,
        environment) stays. False when the scene is not there any more."""
        url = f"{self.url}/api/v2/scenes/{urllib.parse.quote(sid)}"
        for patch in ({"mode": "DEL", "data": {"scenegraph": {}, "semanticgraph": {}}},
                      {"mode": "ADD", "data": scene}):
            status, data = self._call(self._web, "PATCH", url, json.dumps(patch).encode())
            if status != 200 or not data or data == b"false":
                return False
        return True

    def put(self, path: str, data: bytes) -> None:
        """``data`` as ``path`` in the user's collection, folders made as needed."""
        base = f"{self.dav}/{urllib.parse.quote(self.user)}-collection"
        folders = path.split("/")[:-1]
        for k in range(len(folders)):
            status, _ = self._call(self._dav, "MKCOL", f"{base}/{urllib.parse.quote('/'.join(folders[:k + 1]))}")
            if status == 401:
                raise AtonError("WebDAV: utente o password rifiutati / user or password refused")
        status, _ = self._call(self._dav, "PUT", f"{base}/{urllib.parse.quote(path)}", data,
                               "application/octet-stream")
        if status not in (200, 201, 204):
            raise AtonError(f"caricamento di {path} rifiutato / upload refused ({status}); il servizio WebDAV "
                            "di ATON e' avviato? / is ATON's WebDAV service running?")


def slug(text: str, keep_case: bool = False) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    plain = re.sub(r"[^A-Za-z0-9._-]+", "-", plain).strip("-.")
    return (plain if keep_case else plain.lower()) or "x"


def _clean_glb(data: bytes) -> bytes:
    """A GLB without the ``extras`` of its JSON (the program writes there the reference system and origin), its
    materials shown unlit."""
    size = struct.unpack_from("<I", data, 12)[0]

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k != "extras"}
        return [clean(v) for v in value] if isinstance(value, list) else value

    doc = clean(json.loads(data[20:20 + size]))
    for material in doc.get("materials", []):  # the photos as they are: no light, and not a metal
        pbr = material.setdefault("pbrMetallicRoughness", {})
        pbr["metallicFactor"] = 0
        if "baseColorTexture" in pbr:
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
        material.setdefault("extensions", {})["KHR_materials_unlit"] = {}
        material["doubleSided"] = True
    if doc.get("materials"):
        doc["extensionsUsed"] = sorted({*doc.get("extensionsUsed", []), "KHR_materials_unlit"})
    body = json.dumps(doc, separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    rest = data[20 + size:]
    return (struct.pack("<III", 0x46546C67, 2, 20 + len(body) + len(rest))
            + struct.pack("<II", len(body), 0x4E4F534A) + body + rest)


def prepare(chunk, user: str, progress=None) -> tuple[dict[str, bytes], dict]:
    """The files of ``chunk`` for the collection of ``user`` (path in it -> GLB) and the scene showing them."""
    import numpy as np
    import trimesh

    progress = progress or (lambda *a: None)
    model = chunk.product_path("model")
    if model is None or not Path(model).exists():
        raise AtonError("il chunk non ha un modello 3D / the chunk has no 3D model")
    folder = f"ppg/{slug(chunk.label)}"
    progress(0.05, "modello / model")
    with tempfile.TemporaryDirectory(prefix="ppg-aton-") as tmp:
        data = Path(chunk.export_model(Path(tmp) / "model.glb")).read_bytes()
    origin = json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]])
    origin = next((e["extras"]["origin"] for e in [*origin.get("scenes", []), origin.get("asset", {})]
                   if (e.get("extras") or {}).get("origin")), (0.0, 0.0, 0.0))
    files = {f"{folder}/model.glb": _clean_glb(data)}
    units = {}
    for entry in (chunk.meta or {}).get("proxies") or []:
        source = chunk.data_dir / str(entry.get("file") or "")
        if not entry.get("file") or not source.is_file():
            continue
        name = slug(str(entry.get("name") or source.stem), keep_case=True)
        mesh = trimesh.load(str(source), process=False, force="mesh")
        local = np.asarray(mesh.vertices, float) - np.asarray(origin, float)
        y_up = np.column_stack([local[:, 0], local[:, 2], -local[:, 1]])  # glTF, as the model
        unit = trimesh.Trimesh(y_up, mesh.faces, process=False)
        path = f"{folder}/{name}.glb"
        files[path] = _clean_glb(trimesh.Scene(unit).export(file_type="glb"))
        units[name] = {"urls": [f"{user}/{path}"]}
    scene = {"title": chunk.label,
             "scenegraph": {"nodes": {"main": {"urls": [f"{user}/{folder}/model.glb"]}},
                            "edges": {".": ["main"]}},
             "semanticgraph": {"nodes": units, "edges": {".": list(units)}}}
    return files, scene


def publish(chunk, server: Server, sid: str | None = None, progress=None) -> dict:
    """Upload ``chunk`` and make its scene, or rewrite the scene ``sid`` (the same address as before)."""
    progress = progress or (lambda *a: None)
    server.login()
    files, scene = prepare(chunk, server.user, progress)
    for k, (path, data) in enumerate(files.items()):
        progress(0.1 + 0.8 * k / len(files), path)
        server.put(path, data)
    own = sid and re.fullmatch(re.escape(server.user) + r"/[A-Za-z0-9._-]+", sid) and ".." not in sid
    if not (own and server.rewrite_scene(sid, scene)):
        sid = server.new_scene(scene)
    progress(1.0, sid)
    return {"sid": sid, "url": f"{server.url}/s/{sid}", "units": len(files) - 1}
