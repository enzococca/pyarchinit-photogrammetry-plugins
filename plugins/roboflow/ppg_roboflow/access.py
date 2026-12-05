"""The API key and where the tiles go.

The key is never saved by the plugin - not in the project, not in the settings, not in the record of a run, not in
the log: it is typed in the pane for the session, or read from ``ROBOFLOW_API_KEY``. Every message that could carry
it (an error of the server, a URL) goes through :func:`redact` first.

A server on this computer or on the local network (the Roboflow Inference server in Docker, a device in the field)
keeps the tiles there; the hosted serverless API sends them to Roboflow's servers: :func:`is_local` tells which, and
:func:`notice` says it in the pane and in the command line.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.parse

from .texts import t

ENV_KEY = "ROBOFLOW_API_KEY"
SERVERLESS = "https://serverless.roboflow.com"
LOCAL = "http://localhost:9001"
PLATFORM = "https://api.roboflow.com"
KEYS_URL = "https://app.roboflow.com/settings/api"


def api_key(session: str | None = None) -> str | None:
    """The key typed in the pane for this session, else ``ROBOFLOW_API_KEY``; None when there is neither."""
    key = (session or "").strip() or (os.environ.get(ENV_KEY) or "").strip()
    return key or None


def redact(text, key: str | None = None) -> str:
    """``text`` without the key: the one given, the one of the environment, and any ``api_key=...`` of a URL."""
    text = str(text)
    for secret in (key, os.environ.get(ENV_KEY)):
        if secret and len(secret.strip()) >= 4:
            text = text.replace(secret.strip(), "[REDACTED]")
    text = re.sub(r"(api_key=)[^&\s\"']+", r"\1[REDACTED]", text)
    return re.sub(r"(\"api_key\"\s*:\s*\")[^\"]*", r"\1[REDACTED]", text)


def is_local(url: str) -> bool:
    """Whether the server of ``url`` is this computer or the local network: the tiles stay there.

    A name is looked up (a device of the field network named ``jetson.local``); a name that does not resolve counts as
    remote."""
    host = (urllib.parse.urlsplit(str(url).strip()).hostname or "").lower()
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addresses = {ipaddress.ip_address(info[4][0].split("%")[0])
                         for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)}
        except (OSError, ValueError):
            return False
    return bool(addresses) and all(a.is_loopback or a.is_private or a.is_link_local for a in addresses)


def notice(url: str) -> str:
    """Where the tiles of a run go with the server ``url``."""
    if is_local(url):
        return t("Server locale: i tasselli dell'ortofoto restano su questo computer o sulla rete locale.",
                 "Local server: the tiles of the orthomosaic stay on this computer or on the local network.")
    return t("Server remoto: i tasselli dell'ortofoto vengono inviati ai server di Roboflow e ogni tassello consuma "
             "crediti del tuo account. Per dati di scavo non pubblicati, o legati ad accordi con le autorità, usa un "
             "server Inference locale (http://localhost:9001).",
             "Remote server: the tiles of the orthomosaic are sent to Roboflow's servers and every tile uses credits "
             "of your account. For unpublished excavation data, or data bound by agreements with the authorities, use "
             "a local Inference server (http://localhost:9001).")
