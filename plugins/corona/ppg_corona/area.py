"""The area of a site: a box of a few km around it, in the projected system of the chunk (metres) or, for a chunk
in a local or geographic system, in the UTM zone of its centre; its sides snapped to a 10 m grid, so that the
orthophoto (2 m), the DEMs (5 and 10 m) and the reference share one grid.

A CORONA DEM is good only near where it was aligned to a modern DEM (the strip warps by 15-40 m over 10-20 km):
the box is kept to a few km (warning beyond 12 km a side, refused beyond 30 km), and it must lie where both frames
see the ground, away from their ends (the corners of the metadata are known to within a km or so).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .texts import t

SNAP = 10.0  # metres: the corners of the box on this grid
MIN_SIDE = 1000.0
WARN_SIDE = 12000.0
MAX_SIDE = 30000.0
EDGE = 2000.0  # metres: the box should stay this far inside the common footprint


def utm_epsg(lon: float, lat: float) -> int:
    """The EPSG code of the WGS84 UTM zone of a point."""
    zone = int(math.floor((float(lon) + 180.0) / 6.0)) % 60 + 1
    return (32600 if lat >= 0 else 32700) + zone


def _crs(text):
    from pyproj import CRS

    return CRS.from_user_input(text)


def _horizontal(c):
    """The horizontal part of a system (a compound one adds a vertical datum, a bound one a transformation)."""
    while c.is_bound or c.is_compound:
        c = c.source_crs if c.is_bound else c.sub_crs_list[0]
    return c


def horizontal_code(crs) -> str | None:
    """``EPSG:n`` of the horizontal part of a system projected in metres on the WGS84 or GRS80 ellipsoid, None for
    any other: ASP takes the system on command lines (a WKT breaks them) and its heights are on the ellipsoid of the
    system, which must be that of the reference."""
    if not _in_metres(crs):
        return None
    c = _horizontal(_crs(crs))
    code = c.to_epsg()
    if code is None or c.ellipsoid is None or abs(c.ellipsoid.semi_major_metre - 6378137.0) > 0.5:
        return None
    return f"EPSG:{code}"


def _in_metres(crs) -> bool:
    try:
        c = _crs(crs)
    except Exception:  # noqa: BLE001
        return False
    c = _horizontal(c)
    if not c.is_projected:
        return False
    unit = (c.axis_info[0].unit_name or "").lower() if c.axis_info else ""
    return unit in ("metre", "meter", "m")


def processing_crs(chunk_crs, lon: float, lat: float) -> str:
    """The system the products are made in: the horizontal part of the chunk's, when :func:`horizontal_code` has one;
    else UTM."""
    text = str(chunk_crs or "").strip()
    if text and text.upper() not in ("LOCAL", "NONE"):
        code = horizontal_code(text)
        if code:
            return code
    return f"EPSG:{utm_epsg(lon, lat)}"


@dataclass(frozen=True)
class Box:
    crs: str
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    @property
    def width(self) -> float:
        return self.xmax - self.xmin

    @property
    def height(self) -> float:
        return self.ymax - self.ymin

    def to_dict(self) -> dict:
        return {"crs": self.crs, "xmin": self.xmin, "ymin": self.ymin, "xmax": self.xmax, "ymax": self.ymax}

    @classmethod
    def from_dict(cls, d: dict) -> "Box":
        return cls(str(d["crs"]), float(d["xmin"]), float(d["ymin"]), float(d["xmax"]), float(d["ymax"]))

    def projwin(self) -> list[str]:
        """``--t_projwin`` of the ASP tools: xmin ymin xmax ymax."""
        return [f"{v:.1f}" for v in (self.xmin, self.ymin, self.xmax, self.ymax)]

    def expanded(self, margin: float) -> "Box":
        return Box(self.crs, self.xmin - margin, self.ymin - margin, self.xmax + margin, self.ymax + margin)

    def halves(self, axis: str = "x") -> tuple["Box", "Box"]:
        """West and east (``x``) or south and north (``y``) halves, split on the grid."""
        if axis == "x":
            mid = math.floor((self.xmin + self.xmax) / 2.0 / SNAP) * SNAP
            return (Box(self.crs, self.xmin, self.ymin, mid, self.ymax), Box(self.crs, mid, self.ymin, self.xmax, self.ymax))
        mid = math.floor((self.ymin + self.ymax) / 2.0 / SNAP) * SNAP
        return (Box(self.crs, self.xmin, self.ymin, self.xmax, mid), Box(self.crs, self.xmin, mid, self.xmax, self.ymax))

    def polygon(self):
        from shapely.geometry import box

        return box(self.xmin, self.ymin, self.xmax, self.ymax)

    def polygon_lonlat(self, step: float = 500.0):
        """The box in longitude and latitude, its sides bent as they should."""
        import numpy as np
        import shapely
        from pyproj import Transformer

        tr = Transformer.from_crs(_crs(self.crs), _crs("EPSG:4326"), always_xy=True)
        geom = shapely.segmentize(self.polygon(), step)

        def move(xy):
            x, y = tr.transform(xy[:, 0], xy[:, 1])
            return np.column_stack([x, y])

        return shapely.transform(geom, move)

    def centre_lonlat(self) -> tuple[float, float]:
        from pyproj import Transformer

        tr = Transformer.from_crs(_crs(self.crs), _crs("EPSG:4326"), always_xy=True)
        lon, lat = tr.transform((self.xmin + self.xmax) / 2.0, (self.ymin + self.ymax) / 2.0)
        return float(lon), float(lat)


def box_from_bounds(xmin: float, ymin: float, xmax: float, ymax: float, crs: str, snap: float = SNAP) -> Box:
    """A box from its bounds in a projected system in metres, grown to the grid."""
    if not _in_metres(crs):
        raise ValueError(t(f"{crs}: serve un sistema proiettato in metri (UTM)", f"{crs}: a projected system in metres "
                           "(UTM) is needed"))
    if not (xmax > xmin and ymax > ymin):
        raise ValueError(t("Riquadro vuoto: il minimo deve stare sotto il massimo",
                           "Empty box: the minimum must be below the maximum"))
    return Box(str(crs), math.floor(xmin / snap) * snap, math.floor(ymin / snap) * snap,
               math.ceil(xmax / snap) * snap, math.ceil(ymax / snap) * snap)


def box_from_centre(lon: float, lat: float, width_m: float, height_m: float, crs: str | None = None,
                    snap: float = SNAP) -> Box:
    """A box of ``width_m`` x ``height_m`` centred on a point given in longitude and latitude."""
    from pyproj import Transformer

    crs = crs or f"EPSG:{utm_epsg(lon, lat)}"
    x, y = Transformer.from_crs(_crs("EPSG:4326"), _crs(crs), always_xy=True).transform(lon, lat)
    return box_from_bounds(x - width_m / 2.0, y - height_m / 2.0, x + width_m / 2.0, y + height_m / 2.0, crs, snap)


def box_from_lonlat(lon0: float, lat0: float, lon1: float, lat1: float, crs: str | None = None) -> Box:
    """The box in the processing system that holds a box of longitudes and latitudes."""
    from pyproj import Transformer

    lon_c, lat_c = (lon0 + lon1) / 2.0, (lat0 + lat1) / 2.0
    crs = crs or f"EPSG:{utm_epsg(lon_c, lat_c)}"
    tr = Transformer.from_crs(_crs("EPSG:4326"), _crs(crs), always_xy=True)
    xs, ys = tr.transform([lon0, lon1, lon1, lon0], [lat0, lat0, lat1, lat1])
    return box_from_bounds(min(xs), min(ys), max(xs), max(ys), crs)


def common_footprint(pair, crs: str):
    """The ground both frames see, in ``crs``."""
    import numpy as np
    import shapely
    from pyproj import Transformer

    common = pair.forward.footprint.intersection(pair.aft.footprint)
    tr = Transformer.from_crs(_crs("EPSG:4326"), _crs(crs), always_xy=True)
    geom = shapely.segmentize(common, 0.01)

    def move(xy):
        x, y = tr.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geom, move)


def check_box(box: Box, pair) -> tuple[list[str], list[str]]:
    """``(problems, warnings)`` of a box for a pair: a problem stops the run, a warning is said."""
    problems, warnings = [], []
    side = max(box.width, box.height)
    if min(box.width, box.height) < MIN_SIDE:
        problems.append(t(f"Riquadro troppo piccolo: almeno {MIN_SIDE / 1000:.0f} km per lato (serve terreno per "
                          "l'allineamento al DEM di riferimento)", f"Box too small: at least {MIN_SIDE / 1000:.0f} km a "
                          "side (the alignment to the reference DEM needs ground)"))
    if side > MAX_SIDE:
        problems.append(t(f"Riquadro di {side / 1000:.1f} km: al massimo {MAX_SIDE / 1000:.0f} km per lato. Il DEM "
                          "CORONA vale solo vicino a dove è allineato: lavora sito per sito.",
                          f"Box of {side / 1000:.1f} km: at most {MAX_SIDE / 1000:.0f} km a side. A CORONA DEM holds "
                          "only near where it is aligned: work site by site."))
    elif side > WARN_SIDE:
        warnings.append(t(f"Riquadro di {side / 1000:.1f} km: oltre {WARN_SIDE / 1000:.0f} km le deformazioni del "
                          "film crescono e l'accuratezza peggiora", f"Box of {side / 1000:.1f} km: beyond "
                          f"{WARN_SIDE / 1000:.0f} km the warps of the film grow and the accuracy worsens"))
    common = common_footprint(pair, box.crs)
    poly = box.polygon()
    if not common.intersects(poly) or common.intersection(poly).area < 0.5 * poly.area:
        problems.insert(0, t("Il riquadro è fuori dal terreno visto da entrambi i fotogrammi",
                             "The box is outside the ground both frames see"))
    elif not common.buffer(-EDGE).contains(poly):
        warnings.insert(0, t(f"Il riquadro è a meno di {EDGE / 1000:.0f} km dal bordo del terreno comune ai due "
                             "fotogrammi: gli angoli dei metadati sono approssimati, la parte esterna può mancare",
                             f"The box is less than {EDGE / 1000:.0f} km from the edge of the ground the two frames "
                             "share: the corners of the metadata are approximate, the outer part may be missing"))
    return problems, warnings
