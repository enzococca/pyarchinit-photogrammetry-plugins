"""A fake Roboflow server on 127.0.0.1 for the tests: the same URLs and answers as the hosted API, the bright blobs of
an image being the objects (NumPy and SciPy in place of a model).

* ``POST /<project>/<version>``: a model - the JPEG in base64 in the body, ``api_key``, ``confidence`` (0-100) in the
  query; ``seg/<n>`` answers with outlines (``points``), ``classify/<n>`` as a classification model; the class of a
  blob is ``stone``, its confidence its brightness.
* ``POST /<workspace>/workflows/<workflow>``: a Workflow - JSON with ``api_key`` and ``inputs``; the objects in the
  output ``detections`` of the first item of ``outputs``.
* ``POST /<workspace>/<project>/upload``: an image into a project (multipart); the same name twice: 409.

``fail`` makes the next requests answer that status (503 to test the retries); ``requests`` keeps what came.
"""
from __future__ import annotations

import base64
import io
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

KEY = "test-key-0123456789"


def blobs(jpeg: bytes, confidence: float = 0.0, outline: bool = False) -> list[dict]:
    from PIL import Image
    from scipy import ndimage

    img = np.asarray(Image.open(io.BytesIO(jpeg)).convert("L"), dtype=float)
    labels, n = ndimage.label(img > 200)
    out = []
    for k, sl in enumerate(ndimage.find_objects(labels), 1):
        if sl is None:
            continue
        ys, xs = sl
        part = labels[sl] == k
        if part.sum() < 12:
            continue
        score = float(img[sl][part].mean()) / 255.0
        if score < confidence:
            continue
        x0, x1, y0, y1 = xs.start, xs.stop, ys.start, ys.stop
        p = {"x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "width": x1 - x0, "height": y1 - y0, "class": "stone",
             "class_id": 0, "confidence": round(score, 4), "detection_id": f"d{k}"}
        if outline:
            cx, cy, rx, ry = p["x"], p["y"], (x1 - x0) / 2, (y1 - y0) / 2
            a = np.linspace(0, 2 * np.pi, 24, endpoint=False)
            p["points"] = [{"x": float(cx + rx * np.cos(v)), "y": float(cy + ry * np.sin(v))} for v in a]
        out.append(p)
    return out


class Server:
    def __init__(self):
        self.requests: list[dict] = []
        self.uploaded: list[dict] = []
        self.fail: list[int] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):  # noqa: N802
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                parts = [p for p in url.path.split("/") if p]
                server.requests.append({"path": url.path, "query": query, "type": self.headers.get("Content-Type")})
                if server.fail:
                    return self._answer(server.fail.pop(0), {"message": "busy"})
                if len(parts) == 3 and parts[1] == "workflows":
                    data = json.loads(body)
                    if data.get("api_key") != KEY:
                        return self._answer(401, {"message": f"bad key {data.get('api_key')}"})
                    image = base64.b64decode(data["inputs"]["image"]["value"])
                    preds = blobs(image)
                    return self._answer(200, {"outputs": [{"count": len(preds), "detections": {
                        "image": {"width": 0, "height": 0}, "predictions": preds}}]})
                if len(parts) == 3 and parts[2] == "upload":
                    if query.get("api_key") != KEY:
                        return self._answer(401, {"message": "no key"})
                    name = body.split(b'name="name"\r\n\r\n', 1)[1].split(b"\r\n", 1)[0].decode()
                    if any(u["name"] == name for u in server.uploaded):
                        return self._answer(409, {"message": "duplicate"})
                    server.uploaded.append({"name": name, "project": "/".join(parts[:2]), "batch": query.get("batch"),
                                            "split": query.get("split"), "jpeg": b"\xff\xd8" in body})
                    return self._answer(200, {"success": True, "id": f"img{len(server.uploaded)}"})
                if len(parts) == 2:
                    if query.get("api_key") != KEY:
                        return self._answer(401, {"message": f"api_key={query.get('api_key')} not valid"})
                    image = base64.b64decode(body)
                    if parts[0] == "classify":
                        return self._answer(200, {"predictions": [{"class": "trench", "confidence": 0.9}],
                                                  "top": "trench", "confidence": 0.9})
                    if parts[0] == "missing":
                        return self._answer(404, {"message": "not found"})
                    preds = blobs(image, float(query.get("confidence", 0)) / 100, outline=parts[0] == "seg")
                    return self._answer(200, {"predictions": preds, "image": {"width": 0, "height": 0}})
                return self._answer(404, {"message": "unknown"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
