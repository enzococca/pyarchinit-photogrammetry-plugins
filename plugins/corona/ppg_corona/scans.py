"""The CORONA scans: their names, the camera system of the mission, the corners of the frame on the ground and the
fore/aft pairs that cover the same ground.

**Names.** The USGS entity ids of the Declassified 1 collection are ``DS<mission>-<pass><camera><frame>``: for
example ``DS1117-9999DA502`` is mission 1117, pass 9999, aft camera (``DA``; ``DF`` is the forward camera), frame
016. Files may carry suffixes (``_a`` parts of a scan cut in pieces, ``_reg_cut`` of a registered copy) and any case.

**Systems.** The mission number tells the system: 9031-9062 KH-4 (1962-1963), 1001-1052 KH-4A (1963-1969),
1101-1117 KH-4B (1967-1972). All three carried two panoramic cameras with 24-inch (609.6 mm) lenses, one tilted
forward and one aft by 15 degrees (30 degrees of convergence), scanning 70 degrees across the track; they differ in
the ground resolution (about 7.6, 2.7 and 1.8 m at the centre of the frame). Sources: McDonald, R. A. (1995),
*CORONA: success for space reconnaissance, a look into the Cold War, and a revolution for intelligence*,
Photogrammetric Engineering & Remote Sensing 61(6), 689-720; USGS EROS, *Declassified Satellite Imagery - 1*
(1995) data set description; Ghuffar, S. et al. (2022), *A pipeline for automated processing of declassified
Corona KH-4 (1962-1972) stereo imagery*, IEEE TGRS 60 (arXiv:2201.07756); the KH-4B example of the Ames Stereo
Pipeline documentation.

**Scans.** USGS scans the film at 7 µm (3600 dpi) or 14 µm (1800 dpi): a whole KH-4B frame (about 757 mm of film)
is ~108,000 pixels long at 7 µm, half that at 14 µm, which tells the pitch when the user does not.

**Corners.** A NITF of USGS has them in its IGEOLO field (upper-left, upper-right, lower-right, lower-left of the
raw image; GDAL also gives them as GCPs). A GeoTIFF or IMG may have corner GCPs; else the metadata table of Earth
Explorer saved beside the scan (``<entity>.txt``: ``NW Corner Lat dec`` ...) or the corners typed by the user.
The NITF date (IDATIM, FDT) is when the film was scanned, not when the photograph was taken: it is never used as the
date; the date comes from the metadata table or from the user.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

NAME = re.compile(r"ds0*(?P<mission>\d{4})-0*(?P<pass>\d{1,4})(?P<camera>d[af])(?P<frame>\d{3})(?![0-9])(?:_?(?P<part>[a-z])(?![a-z0-9]))?",
                  re.IGNORECASE)

SOURCES = ("McDonald 1995, PE&RS 61(6):689-720", "USGS EROS Declassified Satellite Imagery - 1",
           "Ghuffar et al. 2022, IEEE TGRS 60 (arXiv:2201.07756)", "Ames Stereo Pipeline documentation, KH-4B example")
SYSTEMS = {
    "KH-4": {"missions": (9031, 9062), "years": "1962-1963", "camera": "C''' (Mural)", "focal_m": 0.6096,
             "convergence_deg": 30.0, "scan_deg": 70.0, "resolution_m": 7.6, "sources": SOURCES},
    "KH-4A": {"missions": (1001, 1052), "years": "1963-1969", "camera": "J-1", "focal_m": 0.6096,
              "convergence_deg": 30.0, "scan_deg": 70.0, "resolution_m": 2.7, "sources": SOURCES},
    "KH-4B": {"missions": (1101, 1117), "years": "1967-1972", "camera": "J-3 (constant rotator)", "focal_m": 0.6096,
              "convergence_deg": 30.0, "scan_deg": 70.0, "resolution_m": 1.8, "sources": SOURCES},
}
FRAME_LENGTH_M = 0.757  # film of a whole panoramic frame (29.8 in)
PITCHES = (7e-6, 14e-6)  # the USGS scanning steps
WGS84_E2 = 0.00669437999014
CORNERS = ("UL", "UR", "LR", "LL")
CAMERAS = {"da": "aft", "df": "forward"}


class PartOfScan(ValueError):
    """One of the pieces (``_a``, ``_b`` ...) a scan was cut into: the camera model needs the whole frame."""


class NoCorners(ValueError):
    """The scan has no corners on the ground: no IGEOLO, no GCP, no metadata table, none given."""


@dataclass(frozen=True)
class Name:
    entity: str
    mission: int
    pass_id: str
    camera: str  # "forward" or "aft"
    frame: int
    part: str = ""

    @property
    def system(self) -> str:
        return system_of(self.mission)


def system_of(mission: int) -> str:
    """``KH-4``, ``KH-4A``, ``KH-4B`` or "" for a mission number outside them."""
    for name, s in SYSTEMS.items():
        lo, hi = s["missions"]
        if lo <= int(mission) <= hi:
            return name
    return ""


def parse_name(path) -> Name | None:
    """The entity id in a file name, None when it holds none."""
    m = NAME.search(Path(str(path)).name)
    if not m:
        return None
    mission = int(m.group("mission"))
    cam = m.group("camera").lower()
    pass_id = m.group("pass")
    entity = f"DS{mission:04d}-{pass_id.zfill(3)}{cam.upper()}{m.group('frame')}"
    return Name(entity=entity, mission=mission, pass_id=pass_id.zfill(3), camera=CAMERAS[cam],
                frame=int(m.group("frame")), part=(m.group("part") or "").lower())


def pitch_of(width: int, override: float | None = None) -> float:
    """The scanning step in metres: ``override``, else the USGS step nearest to frame length / width."""
    if override:
        return float(override)
    guess = FRAME_LENGTH_M / max(int(width), 1)
    return min(PITCHES, key=lambda p: abs(p - guess))


def _dms(text: str, hemi: str, degrees: int) -> float:
    d, m, s = int(text[:degrees]), int(text[degrees:degrees + 2]), int(text[degrees + 2:degrees + 4])
    v = d + m / 60.0 + s / 3600.0
    return -v if hemi.upper() in ("S", "W") else v


def parse_igeolo(igeolo: str, icords: str = "G") -> list[tuple[float, float]]:
    """The four corners ``(lon, lat)`` of an IGEOLO field (UL, UR, LR, LL): ``G`` degrees, minutes and seconds
    (``ddmmssXdddmmssY``), ``C`` the same with geocentric latitudes (NITF 2.0; made geodetic here), ``D`` decimal
    degrees (``±dd.ddd±ddd.ddd``)."""
    text = (igeolo or "").strip()
    if len(text) != 60:
        raise ValueError(f"IGEOLO of {len(text)} characters, 60 wanted")
    out = []
    for k in range(4):
        part = text[15 * k:15 * (k + 1)]
        if icords.upper() == "D":
            lat, lon = float(part[:7]), float(part[7:])
        elif icords.upper() in ("G", "C"):
            lat = _dms(part[:6], part[6], 2)
            lon = _dms(part[7:14], part[14], 3)
            if icords.upper() == "C":
                lat = math.degrees(math.atan(math.tan(math.radians(lat)) / (1.0 - WGS84_E2)))
        else:
            raise ValueError(f"IGEOLO with ICORDS {icords!r}: only geographic corners (G, C, D) are read")
        out.append((lon, lat))
    return out


def read_metadata(path) -> dict:
    """The metadata table of Earth Explorer saved beside a scan (``<name>.txt`` or ``<entity>.txt``): its
    ``corners`` (UL, UR, LR, LL from NW, NE, SE, SW) and ``date`` (ISO) when present; {} when there is none."""
    path = Path(path)
    name = parse_name(path)
    candidates = [path.with_suffix(".txt"), path.parent / (path.stem + ".txt")]
    if name is not None:
        candidates += [path.parent / f"{name.entity}.txt", path.parent / f"{name.entity.lower()}.txt"]
    for c in candidates:
        if c.is_file():
            break
    else:
        return {}
    values: dict[str, str] = {}
    for line in c.read_text(errors="replace").splitlines():
        parts = re.split(r"\t|\s{2,}|,", line.strip(), maxsplit=1)
        if len(parts) == 2:
            values[parts[0].strip().lower()] = parts[1].strip()
    out: dict = {}
    try:
        corners = [(float(values[f"{k} corner long dec"]), float(values[f"{k} corner lat dec"]))
                   for k in ("nw", "ne", "se", "sw")]
        out["corners"] = corners
    except (KeyError, ValueError):
        pass
    date = values.get("acquisition date")
    if date:
        m = re.match(r"(\d{4})[/-](\d{2})[/-](\d{2})", date)
        if m:
            out["date"] = "-".join(m.groups())
    return out


@dataclass
class Scan:
    path: Path
    name: Name | None
    width: int
    height: int
    corners: list  # (lon, lat) of UL, UR, LR, LL of the raw image
    corners_source: str  # igeolo, gcp, metadata, given
    date: str | None = None
    meta: dict = field(default_factory=dict)

    @property
    def system(self) -> str:
        return self.name.system if self.name else ""

    @property
    def camera(self) -> str:
        return self.name.camera if self.name else ""

    @property
    def footprint(self):
        from shapely.geometry import Polygon

        return Polygon(self.corners)

    @property
    def label(self) -> str:
        return self.name.entity if self.name else self.path.stem

    def summary(self) -> dict:
        return {"label": self.label, "file": self.path.name, "camera": self.camera, "system": self.system,
                "width": self.width, "height": self.height, "corners": [list(c) for c in self.corners],
                "corners_source": self.corners_source, "date": self.date}


def _corners_of_gcps(gcps, width: int, height: int):
    """UL, UR, LR, LL from GCPs at (or near) the four corners of the raw image."""
    if not gcps or len(gcps) < 4:
        return None
    targets = [(0, 0), (width, 0), (width, height), (0, height)]
    out = []
    for tx, ty in targets:
        g = min(gcps, key=lambda p: (p.col - tx) ** 2 + (p.row - ty) ** 2)
        if (g.col - tx) ** 2 + (g.row - ty) ** 2 > (0.05 * max(width, height)) ** 2:
            return None
        out.append((float(g.x), float(g.y)))
    return out


def read_scan(path, corners=None, date: str | None = None) -> Scan:
    """A scan and its corners: ``corners`` given (UL, UR, LR, LL as ``(lon, lat)``), else the IGEOLO of a NITF,
    the corner GCPs of the file, the metadata table beside it; :class:`NoCorners` when none says them."""
    import warnings

    import rasterio
    import rasterio.errors

    path = Path(path)
    name = parse_name(path)
    if name is not None and name.part:
        raise PartOfScan(f"{path.name}: part '{name.part}' of a scan cut in pieces; the whole frame is needed (join the "
                         "pieces first, or download the NITF)")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(path) as src:
            width, height = src.width, src.height
            tags = src.tags()
            gcps, gcp_crs = src.gcps
    meta = read_metadata(path)
    found, source = None, ""
    if corners is not None:
        found, source = [tuple(map(float, c)) for c in corners], "given"
    if found is None and tags.get("NITF_IGEOLO"):
        try:
            found, source = parse_igeolo(tags["NITF_IGEOLO"], tags.get("NITF_ICORDS", "G")), "igeolo"
        except ValueError:
            found = None
    if found is None and gcps and (gcp_crs is None or gcp_crs.is_geographic):
        found = _corners_of_gcps(gcps, width, height)
        source = "gcp" if found else ""
    if found is None and meta.get("corners"):
        found, source = meta["corners"], "metadata"
    if found is None:
        raise NoCorners(f"{path.name}: no corners on the ground (no IGEOLO, GCP or metadata table)")
    if len(found) != 4:
        raise NoCorners(f"{path.name}: {len(found)} corners, four wanted")
    return Scan(path=path, name=name, width=width, height=height, corners=list(found),
                corners_source=source, date=date or meta.get("date"), meta={"nitf": bool(tags.get("NITF_FHDR"))})


@dataclass
class Pair:
    forward: Scan
    aft: Scan
    overlap: float  # area of the common footprint / area of the smaller footprint

    def summary(self) -> dict:
        return {"forward": self.forward.label, "aft": self.aft.label, "overlap": round(self.overlap, 3)}


def overlap_of(a: Scan, b: Scan) -> float:
    fa, fb = a.footprint, b.footprint
    if not fa.is_valid or not fb.is_valid:
        fa, fb = fa.buffer(0), fb.buffer(0)
    common = fa.intersection(fb).area
    smaller = min(fa.area, fb.area)
    return float(common / smaller) if smaller > 0 else 0.0


def find_pairs(scans: list, min_overlap: float = 0.5) -> list[Pair]:
    """Fore/aft pairs covering the same ground, best first, each scan in one pair at most. The two frames of a pair
    are of the same mission and pass (another pass is another day); their footprints overlap by ``min_overlap`` at least (the share of the smaller one)."""
    forwards = [s for s in scans if s.camera == "forward"]
    afts = [s for s in scans if s.camera == "aft"]
    candidates = []
    for f in forwards:
        for a in afts:
            if f.name and a.name and (f.name.mission, f.name.pass_id) != (a.name.mission, a.name.pass_id):
                continue
            ov = overlap_of(f, a)
            if ov >= min_overlap:
                candidates.append(Pair(f, a, ov))
    candidates.sort(key=lambda p: -p.overlap)
    used: set = set()
    out = []
    for p in candidates:
        if id(p.forward) in used or id(p.aft) in used:
            continue
        used.update((id(p.forward), id(p.aft)))
        out.append(p)
    out.sort(key=lambda p: (p.forward.name.frame if p.forward.name else 0))
    return out
