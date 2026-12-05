"""Roboflow over HTTP with the standard library: no package beyond those the program carries, so the plugin installs
in the packaged application too.

* :func:`infer`: a tile to a model, ``POST {server}/{project}/{version}`` with the JPEG in base64 - the hosted
  serverless API, a dedicated deployment or the Inference server on this computer (same API).
* :func:`run_workflow`: a tile to a Workflow, ``POST {server}/{workspace}/workflows/{workflow}``.
* :func:`predictions`: the objects of an answer - boxes, or polygons of a segmentation model - in the pixels of the
  tile, whatever block of a Workflow gave them.
* :func:`upload`: a tile into a project of the Roboflow platform, to be labelled there (multipart ``POST
  https://api.roboflow.com/{workspace}/{project}/upload``).

Busy servers (429, 5xx) and broken connections are tried again a few times; the errors are told in words, the key
taken out of them.
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .access import PLATFORM, is_local, redact
from .texts import t

TIMEOUT = 90  # seconds: a cold start of a serverless model can take a while
RETRIES = 3
RETRY_STATUS = (429, 500, 502, 503, 504)
MODEL_ID = re.compile(r"^[A-Za-z0-9][\w.-]*/\d+$")  # project/version
WORKFLOW_ID = re.compile(r"^[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*$")  # workspace/workflow
PROJECT_ID = WORKFLOW_ID  # workspace/project


class RoboflowError(RuntimeError):
    """A request Roboflow refused or that did not get through; ``status`` the HTTP status, when there was one."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def check_id(kind: str, value: str) -> str:
    """``value`` as the model (``project/version``), the Workflow or the project (``workspace/name``) of a request;
    ``ValueError`` in words when it is not one."""
    value = (value or "").strip().strip("/")
    if kind == "model" and not MODEL_ID.match(value):
        raise ValueError(t("Il modello si indica come progetto/versione, per esempio cocci-scavo/3",
                           "The model is given as project/version, for example pottery-sherds/3"))
    if kind in ("workflow", "project") and not WORKFLOW_ID.match(value):
        raise ValueError(t("Il Workflow e il progetto si indicano come workspace/nome, per esempio mio-workspace/cocci",
                           "The Workflow and the project are given as workspace/name, for example my-workspace/sherds"))
    return value


def jpeg(image, quality: int = 92) -> bytes:
    """An RGB image ``(H, W, 3)`` of 8 bits as JPEG."""
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(image).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _opener(url: str):
    """A server of this computer or the local network is reached directly, never through a proxy of the system."""
    if is_local(url):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _detail(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - the body is only a detail
        return ""
    try:
        data = json.loads(body)
    except ValueError:
        return body.strip()[:300]
    if isinstance(data, dict):
        for key in ("message", "error", "detail"):
            value = data.get(key)
            if isinstance(value, dict):
                value = value.get("message") or value.get("code")
            if value:
                return str(value)[:300]
    return body.strip()[:300]


def message_for(status: int, detail: str = "") -> str:
    """An HTTP status of Roboflow in words."""
    texts = {
        401: t("La API key non è valida o manca.", "The API key is missing or not valid."),
        403: t("La API key non ha accesso a questo modello, Workflow o progetto.",
               "The API key has no access to this model, Workflow or project."),
        404: t("Modello, Workflow o progetto non trovato: controlla il nome e la versione.",
               "Model, Workflow or project not found: check the name and the version."),
        409: t("Immagine già presente nel progetto.", "The image is already in the project."),
        413: t("Il tassello è troppo grande: riduci la dimensione dei tasselli.",
               "The tile is too large: make the tiles smaller."),
        422: t("Roboflow non ha accettato la richiesta.", "Roboflow did not accept the request."),
        429: t("Troppe richieste o crediti esauriti: riprova più tardi o controlla il piano Roboflow.",
               "Too many requests or no credits left: try again later or check the Roboflow plan."),
    }
    text = texts.get(status, t("Il server ha risposto con l'errore {0}.", "The server answered with error {0}.").format(status))
    return f"{text} ({detail})" if detail else text


def _wait(exc, attempt: int) -> float:
    try:
        after = float(exc.headers.get("Retry-After"))
    except (AttributeError, TypeError, ValueError):
        after = 0.0
    return min(max(after, 1.5 * (attempt + 1)), 30.0)


def request(url: str, data: bytes | None = None, headers: dict | None = None, key: str | None = None,
            timeout: float = TIMEOUT, sleep=None):
    """``POST`` (with ``data``) or ``GET`` ``url``; the answer as JSON. :class:`RoboflowError` with the key taken out of
    its message."""
    method = "POST" if data is not None else "GET"
    sleep = sleep or time.sleep
    for attempt in range(RETRIES + 1):
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        try:
            with _opener(url).open(req, timeout=timeout) as answer:
                body = answer.read()
        except urllib.error.HTTPError as exc:
            if exc.code in RETRY_STATUS and attempt < RETRIES:
                sleep(_wait(exc, attempt))
                continue
            raise RoboflowError(redact(message_for(exc.code, _detail(exc)), key), exc.code) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            if attempt < RETRIES:
                sleep(1.5 * (attempt + 1))
                continue
            host = urllib.parse.urlsplit(url).netloc
            reason = getattr(exc, "reason", exc)
            raise RoboflowError(redact(t("Il server {0} non risponde: {1}", "The server {0} does not answer: {1}").format(
                host, reason), key)) from None
        try:
            return json.loads(body.decode("utf-8") or "{}")
        except ValueError:
            raise RoboflowError(t("Il server non ha risposto in JSON: è un server Roboflow?",
                                  "The server did not answer in JSON: is it a Roboflow server?")) from None
    raise RoboflowError(t("Il server non risponde.", "The server does not answer."))  # pragma: no cover


def infer(image: bytes, model: str, *, server: str, key: str | None, confidence: float = 0.4, overlap: float = 0.3,
          timeout: float = TIMEOUT, sleep=None) -> dict:
    """The answer of the model ``project/version`` for the JPEG ``image``; ``confidence`` and ``overlap`` 0-1."""
    model = check_id("model", model)
    query = {"confidence": int(round(confidence * 100)), "overlap": int(round(overlap * 100)), "format": "json"}
    if key:
        query["api_key"] = key
    url = f"{server.rstrip('/')}/{model}?{urllib.parse.urlencode(query)}"
    return request(url, base64.b64encode(image), {"Content-Type": "application/x-www-form-urlencoded"}, key, timeout,
                   sleep)


def run_workflow(image: bytes, workflow: str, *, server: str, key: str | None, image_input: str = "image",
                 parameters: dict | None = None, timeout: float = TIMEOUT, sleep=None) -> dict:
    """The answer of the Workflow ``workspace/workflow`` for the JPEG ``image``, given as its input ``image_input``."""
    workspace, name = check_id("workflow", workflow).split("/")
    inputs = {**(parameters or {}), image_input: {"type": "base64", "value": base64.b64encode(image).decode("ascii")}}
    body = {"inputs": inputs}
    if key:
        body["api_key"] = key
    url = f"{server.rstrip('/')}/{workspace}/workflows/{name}"
    return request(url, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"}, key, timeout, sleep)


def _is_prediction(p) -> bool:
    return isinstance(p, dict) and all(k in p for k in ("x", "y", "width", "height"))


def _lists(answer):
    """Every list of predictions in an answer: ``predictions`` of a model, the outputs of the blocks of a Workflow."""
    if isinstance(answer, dict):
        found = answer.get("predictions")
        if isinstance(found, list) and any(_is_prediction(p) for p in found):
            yield found
            return
        for value in answer.values():
            yield from _lists(value)
    elif isinstance(answer, list):
        for value in answer:
            yield from _lists(value)


def is_classification(answer) -> bool:
    """Whether the answer is of a classification model: one class for the whole tile, no place for it."""
    if not isinstance(answer, dict):
        return False
    kind = str(answer.get("prediction_type") or "")
    preds = answer.get("predictions")
    return kind.startswith("Classification") or "top" in answer or isinstance(preds, dict) or (
        isinstance(preds, list) and bool(preds) and not any(_is_prediction(p) for p in preds))


def predictions(answer) -> list[dict]:
    """The objects of an answer: dicts ``label``, ``score``, ``box`` ``(x0, y0, x1, y1)`` and ``points`` (the outline
    of a segmentation model, ``[(x, y), ...]``, else None), in the pixels of the image sent. The same object given by
    two outputs of a Workflow is kept once."""
    out, seen = [], set()
    for found in _lists(answer):
        for p in found:
            if not _is_prediction(p):
                continue
            x, y, w, h = (float(p[k]) for k in ("x", "y", "width", "height"))
            points = None
            if isinstance(p.get("points"), list) and len(p["points"]) >= 3:
                try:
                    points = [(float(q["x"]), float(q["y"])) for q in p["points"]]
                except (KeyError, TypeError, ValueError):
                    points = None
            label = str(p.get("class") if p.get("class") is not None else p.get("class_name", "?"))
            score = float(p.get("confidence") or 0.0)
            key = (label, round(x, 1), round(y, 1), round(w, 1), round(h, 1))
            if key in seen:
                continue
            seen.add(key)
            out.append({"label": label, "score": score, "box": (x - w / 2, y - h / 2, x + w / 2, y + h / 2),
                        "points": points})
    return out


def _multipart(fields: dict, file_name: str, data: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
                 f"Content-Type: image/jpeg\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload(image: bytes, name: str, project: str, *, key: str | None, split: str = "train", batch: str | None = None,
           tags=(), server: str | None = None, timeout: float = TIMEOUT, sleep=None) -> dict:
    """The JPEG ``image`` named ``name`` into the project ``workspace/project`` of the Roboflow platform, in
    ``batch`` with ``tags``, to be labelled there. A duplicate (409) is no error: ``{"duplicate": True}``."""
    workspace, proj = check_id("project", project).split("/")
    query = [("split", split)] + ([("batch", batch)] if batch else []) + [("tag", tg) for tg in tags if tg]
    if key:
        query.append(("api_key", key))
    url = f"{(server or PLATFORM).rstrip('/')}/{workspace}/{proj}/upload?{urllib.parse.urlencode(query)}"
    body, kind = _multipart({"name": name, "split": split}, name, image)
    try:
        return request(url, body, {"Content-Type": kind}, key, timeout, sleep)
    except RoboflowError as exc:
        if exc.status == 409:
            return {"duplicate": True}
        raise
