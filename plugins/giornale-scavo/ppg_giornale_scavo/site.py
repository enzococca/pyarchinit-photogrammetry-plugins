"""The site exported by the app Giornale di Scavo: the ZIP both its versions (iPhone, Android) write, with a
``manifest.json`` (``docs/formato-scambio-zip.md`` of the app, ``versioneFormato`` 1). Only the manifest is read, and
nothing is written. The coordinates of a point are those of the antenna: :meth:`Point.ground` brings them to the tip of the
pole."""
from __future__ import annotations

import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .forms import Form, read_forms
from .texts import t

FORMAT = 1
MAX_MANIFEST = 200 * 1024 * 1024  # bytes unpacked: a manifest holds text only
TARGET, HEIGHT, FIND, LIMIT, OTHER = "target", "quota", "reperto", "limiteUS", "altro"
KINDS = (TARGET, HEIGHT, FIND, LIMIT, OTHER)


class SiteError(ValueError):
    """The file is not a site of Giornale di Scavo this plugin can read."""


@dataclass
class Point:
    name: str
    when: datetime
    lat: float  # degrees, of the antenna
    lon: float
    ellipsoidal: float  # metres, of the antenna
    sea_level: float | None = None  # as the receiver gives it, of the antenna
    accuracy: tuple[float, float] = (0.0, 0.0)  # plan, height
    fix: str = ""
    satellites: int = 0
    pole: float = 0.0
    tilt: float = 0.0  # degrees from the vertical
    azimuth: float = 0.0  # degrees from north, towards the tip
    tilt_applied: bool = False
    note: str = ""
    crs: str = ""  # "": not declared
    crs_from: str = ""
    geoid: str = ""
    kind: str | None = None
    target_id: str = ""
    us: int | None = None
    check: bool = False
    uid: str = ""

    @property
    def fixed(self) -> bool:
        """An RTK position with its ambiguities fixed: centimetres."""
        text = self.fix.casefold()
        return "rtk" in text and "fix" in text

    def ground(self) -> tuple[float, float, float, float | None]:
        """Longitude, latitude, ellipsoidal height and height above the sea of the tip of the pole. The heights go down
        by ``pole * cos(tilt)`` always; the plan moves by ``pole * sin(tilt)`` only where the app says the compass was
        good (``correzioneInclinazioneApplicata``)."""
        lon, lat, angle = self.lon, self.lat, math.radians(self.tilt)
        if self.tilt_applied and self.pole and self.tilt:
            from pyproj import Geod

            lon, lat, _back = Geod(ellps="GRS80").fwd(lon, lat, self.azimuth, self.pole * math.sin(angle))
        drop = self.pole * math.cos(angle)
        return lon, lat, self.ellipsoidal - drop, None if self.sea_level is None else self.sea_level - drop


@dataclass
class Site:
    name: str
    code: str
    key: str  # the same for every export of the site
    points: list[Point] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # points that could not be read, with the reason
    forms: list[Form] = field(default_factory=list)  # of the stratigraphic units
    forms_skipped: list[str] = field(default_factory=list)


def _number(d: dict, key: str, default=None):
    value = d.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        if default is None:
            raise ValueError(key)
        return default
    return float(value)


def _text(d: dict, key: str) -> str:
    value = d.get(key)
    return value.strip() if isinstance(value, str) else ""


def _when(text) -> datetime:
    when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _point(d: dict, site: dict) -> Point:
    lat, lon = _number(d, "latitudine"), _number(d, "longitudine")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("latitudine, longitudine")
    tilt = _number(d, "inclinazioneGradi", 0.0)
    if not 0 <= tilt < 90:
        raise ValueError("inclinazioneGradi")
    own = d.get("sistemaRiferimento")
    crs = own if isinstance(own, str) else site.get("sistemaRiferimento")  # absent: a point of before, the site's
    us = d.get("numeroUS")
    kind = d.get("tipoPunto")
    sea = d.get("quotaOrtometrica")
    return Point(
        name=_text(d, "nome"), when=_when(d.get("data")), lat=lat, lon=lon, ellipsoidal=_number(d, "quotaEllissoidica"),
        sea_level=None if sea is None else _number(d, "quotaOrtometrica"),
        accuracy=(_number(d, "precisioneOrizzontale", 0.0), _number(d, "precisioneVerticale", 0.0)),
        fix=_text(d, "tipoFix"), satellites=int(_number(d, "numSatelliti", 0.0)),
        pole=_number(d, "altezzaAntenna", 0.0), tilt=tilt, azimuth=_number(d, "azimutInclinazioneGradi", 0.0),
        tilt_applied=d.get("correzioneInclinazioneApplicata") is True, note=_text(d, "note"),
        crs=crs.strip() if isinstance(crs, str) else "", crs_from=_text(d, "origineSistema"),
        geoid=_text(d, "geoideQuota") or _text(site, "geoideQuota"), kind=kind if kind in KINDS else None,
        target_id=_text(d, "idTarget"), us=us if isinstance(us, int) and not isinstance(us, bool) else None,
        check=d.get("puntoControllo") is True)


def read_site(path: str | Path) -> Site:
    """The site in the ZIP ``path``; its points in the order they were taken. A point that cannot be read is named in
    ``skipped`` and does not stop the others. :class:`SiteError` for another file."""
    foreign = t("{0} non è un sito esportato dal Giornale di Scavo", "{0} is not a site exported by Giornale di Scavo")
    name = Path(path).name
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("manifest.json")
            if info.file_size > MAX_MANIFEST:
                raise SiteError(foreign.format(name))
            manifest = json.loads(z.read(info).decode("utf-8"))
    except (KeyError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SiteError(foreign.format(name)) from exc
    site = manifest.get("sito") if isinstance(manifest, dict) else None
    if not isinstance(site, dict) or not isinstance(site.get("punti"), list):
        raise SiteError(foreign.format(name))
    version = manifest.get("versioneFormato")
    if version != FORMAT:
        raise SiteError(t("{0}: formato {1}, il plugin legge il formato {2}: aggiorna il plugin",
                          "{0}: format {1}, the plugin reads format {2}: update the plugin").format(name, version, FORMAT))
    out = Site(_text(site, "nome"), _text(site, "codice"),
               "|".join(_text(site, k) for k in ("codice", "nome", "dataCreazione")))
    out.forms, out.forms_skipped = read_forms(site.get("unitaStratigrafiche"))
    seen: dict[str, int] = {}
    for i, d in enumerate(site["punti"], 1):
        label = (_text(d, "nome") if isinstance(d, dict) else "") or f"#{i}"
        try:
            p = _point(d, site)
        except (ValueError, TypeError, AttributeError) as exc:
            out.skipped.append(f"{label} ({exc})")
            continue
        p.name = p.name or label
        base = f"{out.key}|{p.when.astimezone(timezone.utc).isoformat()}"  # the instant: a name can be corrected in the app
        seen[base] = seen.get(base, 0) + 1
        p.uid = base if seen[base] == 1 else f"{base}|{seen[base]}"
        out.points.append(p)
    out.points.sort(key=lambda p: p.when)
    return out


@dataclass
class Row:
    """A point and what to do with it: what the table shows and the user corrects."""

    point: Point
    kind: str
    include: bool
    target_id: str = ""
    us: int | None = None
    outline: int = 1  # of a unit with several
    check: bool = False
    guessed: bool = False  # the kind comes from the name or the note


_US = re.compile(r"\bUS[\s_.-]*(\d+)", re.IGNORECASE)
_VERTEX = re.compile(r"^US[\s_.-]*(\d+)[\s_.-]+(?:v|p)?\d+$", re.IGNORECASE)
_NAMES = ((TARGET, re.compile(r"^(t|tg|target|gcp|cp|chk|marker)[\s_.-]*\d+$", re.IGNORECASE)),
          (HEIGHT, re.compile(r"^(q|quota)[\s_.-]*\d+$", re.IGNORECASE)),
          (FIND, re.compile(r"^(r|rep|rp|reperto)[\s_.-]*\d+$", re.IGNORECASE)))
_NOTES = ((LIMIT, re.compile(r"\blimit[ei]\b", re.IGNORECASE)),
          (TARGET, re.compile(r"\b(target|gcp|marker)\b", re.IGNORECASE)),
          (FIND, re.compile(r"\brepert[oi]\b", re.IGNORECASE)), (HEIGHT, re.compile(r"\bquot[ae]\b", re.IGNORECASE)))


def propose(point: Point) -> Row:
    """The row of ``point``: its type of the app, else the one its name, then its note, suggest. A point that is not RTK
    fixed is left out, until the user says otherwise."""
    kind, us, guessed = point.kind, point.us, False
    if kind is None:
        guessed = True
        vertex = _VERTEX.match(point.name)
        if vertex:
            kind, us = LIMIT, int(vertex.group(1)) if us is None else us
        else:
            kind = next((k for k, rx in _NAMES if rx.match(point.name)), None) \
                or next((k for k, rx in _NOTES if rx.search(point.note)), OTHER)
    if us is None and kind != TARGET:
        found = _US.search(point.note) or _US.search(point.name)
        us = int(found.group(1)) if found else None
    return Row(point, kind, point.fixed, point.target_id if kind == TARGET else "", us,
               check=point.check and kind == TARGET, guessed=guessed)
