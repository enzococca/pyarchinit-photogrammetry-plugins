"""From the name of a place to its coordinates, with OpenStreetMap (Nominatim).

Their rules: one request a second, answers kept, a name for the application. Only the name looked for leaves the
computer: nothing on the presentation or on who gives it."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from urllib.parse import urlencode

URL = "https://nominatim.openstreetmap.org/search"
AGENT = "presentation-map/1.0 (interactive use)"
BOX = re.compile(r"-?[\d.]+(,-?[\d.]+){3}")
KEPT = 500
OUTLINE = 120_000  # characters of a border: a longer one is left out


def _rounded(value, digits: int = 5):
    if isinstance(value[0], (int, float)):
        return [round(float(v), digits) for v in value[:2]]
    return [_rounded(v, digits) for v in value]


def place(found: dict) -> dict:
    """An answer of Nominatim as the map wants it."""
    south, north, west, east = (float(v) for v in found["boundingbox"])
    out = {"nome": found.get("name") or found["display_name"].split(",")[0], "per_esteso": found["display_name"],
           "tipo": found.get("addresstype") or found.get("type"), "lon": round(float(found["lon"]), 6),
           "lat": round(float(found["lat"]), 6), "box": [round(v, 6) for v in (west, south, east, north)]}
    shape = found.get("geojson") or {}
    if str(shape.get("type")).endswith("Polygon") and len(json.dumps(shape)) < OUTLINE:
        out["confine"] = {"type": shape["type"], "coordinates": _rounded(shape["coordinates"])}
    return out


class Places:
    def __init__(self, url: str = URL, pause: float = 1.1):
        self.url, self.pause = url, pause
        self._known: OrderedDict[str, dict | None] = OrderedDict()
        self._lock = threading.Lock()  # one request at a time
        self._last = 0.0

    def find(self, name: str, near: str = "") -> dict | None:
        """The place, None when there is none. ``near``: "west,south,east,north", where to look first.

        ``OSError`` or ``ValueError`` when the service does not answer."""
        asked = {"q": name, "format": "jsonv2", "limit": "1", "polygon_geojson": "1", "polygon_threshold": "0.004",
                 "accept-language": "it"}
        if BOX.fullmatch(near):
            asked["viewbox"] = near
        query = urlencode(asked)
        with self._lock:
            if query in self._known:
                self._known.move_to_end(query)
                return self._known[query]
            time.sleep(max(0.0, self._last + self.pause - time.monotonic()))
            self._last = time.monotonic()
            found = self._ask(query)
            self._known[query] = place(found[0]) if found else None
            while len(self._known) > KEPT:
                self._known.popitem(last=False)
            return self._known[query]

    def _ask(self, query: str) -> list:
        from pyarchinit_photogrammetry.updates import _ssl_context

        request = urllib.request.Request(f"{self.url}?{query}", headers={"User-Agent": AGENT})
        with urllib.request.urlopen(request, timeout=12, context=_ssl_context()) as response:
            return json.load(response)
