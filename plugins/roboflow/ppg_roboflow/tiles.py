"""Where a run looks: the area asked (the whole raster, a polygon drawn or the part shown) in square tiles at the
resolution chosen, and each tile read as the RGB image of 8 bits a Roboflow model reads.

A model sees the ground at the resolution its images had when it was trained: give the run the same (in cm/px) and
the objects have the size the model knows. The tiles overlap, so that an object cut by the border of one is whole in
the next; :mod:`.detect` joins the parts.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

TILE = 640  # pixels: the input of most Roboflow models
OVERLAP = 128
DEFAULT_RESOLUTION = 0.01  # m/px: the default never reads a finer raster finer than this
MAX_TILES = 4000  # a run of more tiles than this is refused: a coarser resolution or a smaller area


@dataclass
class Plan:
    """``bounds`` (xmin, ymin, xmax, ymax) at ``resolution`` (m/px) in ``tiles`` (their bounds) of ``tile`` pixels, on
    the raster ``path`` (``native``: its own pixel; ``crs``: its CRS as WKT)."""

    path: str
    bounds: tuple
    resolution: float
    native: float
    tiles: list = field(default_factory=list)
    crs: str | None = None
    polygon: object = None  # the shapely polygon drawn, when one was
    tile: int = TILE
    overlap: int = OVERLAP

    @property
    def size(self) -> tuple[int, int]:
        """Columns and rows of the area at the resolution of the run."""
        x0, y0, x1, y1 = self.bounds
        return max(1, int(math.ceil((x1 - x0) / self.resolution))), max(1, int(math.ceil((y1 - y0) / self.resolution)))


def tiles_of(bounds, resolution: float, tile: int = TILE, overlap: int = OVERLAP) -> list[tuple]:
    """World bounds of square tiles of ``tile`` pixels at ``resolution`` overlapping by ``overlap`` pixels; the last ones
    of a row or a column are pushed back inside the area."""
    x0, y0, x1, y1 = bounds
    size, step = tile * resolution, (tile - overlap) * resolution
    nx = max(1, int(math.ceil(max(x1 - x0 - size, 0) / step - 1e-9)) + 1)
    ny = max(1, int(math.ceil(max(y1 - y0 - size, 0) / step - 1e-9)) + 1)
    out = []
    for j in range(ny):
        for i in range(nx):
            tx0 = min(x0 + i * step, max(x1 - size, x0))
            ty1 = max(y1 - j * step, min(y0 + size, y1))
            out.append((tx0, max(ty1 - size, y0), min(tx0 + size, x1), ty1))
    return out


def plan(path, bounds=None, resolution: float | None = None, polygon=None, tile: int = TILE,
         overlap: int | None = None) -> Plan:
    """The tiles of a run on the raster ``path``: ``bounds`` (the whole raster when None) or the bounds of ``polygon``
    (``(N, 2)`` vertices or a shapely polygon), clipped to the raster; ``resolution`` m/px (None: the raster's, at least
    :data:`DEFAULT_RESOLUTION`; never finer than the raster); ``overlap`` pixels (None: :data:`OVERLAP`, at most a
    quarter of a tile). Tiles that do not touch the polygon are left out. ``ValueError`` when the area is outside the
    raster or the tiles are too many."""
    import rasterio
    from shapely.geometry import Polygon, box
    from shapely.geometry.base import BaseGeometry

    if overlap is None:
        overlap = min(OVERLAP, int(tile) // 4)
    if not 64 <= int(tile) <= 4096 or not 0 <= int(overlap) < int(tile) // 2:
        raise ValueError("tiles of 64-4096 px, overlapping by less than half of a tile")
    with rasterio.open(path) as src:
        b = src.bounds
        native = float(min(abs(src.res[0]), abs(src.res[1])))
        crs = src.crs.to_wkt() if src.crs else None
    full = (b.left, b.bottom, b.right, b.top)
    shape = None
    if polygon is not None:
        shape = polygon if isinstance(polygon, BaseGeometry) else Polygon(np.asarray(polygon, float)[:, :2])
        if not shape.is_valid:  # an outline crossing itself: its parts
            from shapely.validation import make_valid

            shape = make_valid(shape)
            shape = shape.buffer(0) if shape.geom_type == "GeometryCollection" else shape
        if shape.is_empty or shape.area <= 0:
            raise ValueError("the polygon encloses no area")
        bounds = shape.bounds
    area = full if bounds is None else (max(bounds[0], full[0]), max(bounds[1], full[1]),
                                        min(bounds[2], full[2]), min(bounds[3], full[3]))
    if area[2] <= area[0] or area[3] <= area[1]:
        raise ValueError("the area is outside the raster")
    res = max(float(resolution) if resolution else DEFAULT_RESOLUTION, native)
    tiles = tiles_of(area, res, int(tile), int(overlap))
    if shape is not None:
        tiles = [tb for tb in tiles if shape.intersects(box(*tb))]
    if len(tiles) > MAX_TILES:
        raise ValueError(f"{len(tiles)} tiles of {tile} px at {res * 100:g} cm/px are too many (at most {MAX_TILES}): "
                         "a coarser resolution or a smaller area")
    return Plan(str(path), tuple(float(v) for v in area), res, native, tiles, crs, shape, int(tile), int(overlap))


def _bands(src) -> list[int]:
    """The three bands shown as red, green and blue: those named so, else the first three; one band for a raster of
    one or two (the second being its alpha)."""
    if src.count < 3:
        return [1]
    names = [str(d or "").lower() for d in src.descriptions]
    found = [next((k + 1 for k, n in enumerate(names) if n.startswith(c) or n == c[0]), None)
             for c in ("red", "green", "blue")]
    return found if all(found) else [1, 2, 3]


def _window(src, bounds):
    from rasterio.errors import WindowError
    from rasterio.windows import Window, from_bounds

    try:
        return from_bounds(*bounds, transform=src.transform).intersection(Window(0, 0, src.width, src.height))
    except WindowError as exc:
        raise ValueError("the area is outside the raster") from exc


def stretch(path, bounds, side: int = 1024) -> list[tuple[float, float]] | None:
    """The 2nd and the 98th percentile of each band shown, in ``bounds``, read at most ``side`` pixels on the long
    side; None for three bands of 8 bits, sent as they are."""
    import rasterio
    from rasterio.enums import Resampling

    with rasterio.open(path) as src:
        bands = _bands(src)
        if len(bands) == 3 and all(src.dtypes[b - 1] == "uint8" for b in bands):
            return None
        win = _window(src, bounds)
        f = max(1.0, max(win.width, win.height) / side)
        shape = (len(bands), max(1, int(win.height / f)), max(1, int(win.width / f)))
        data = src.read(bands, window=win, out_shape=shape, resampling=Resampling.average, masked=True)
    out = []
    for k in range(len(bands)):
        v = np.ma.compressed(data[k]).astype(float)
        v = v[np.isfinite(v)]
        if not len(v):
            out.append((0.0, 1.0))
            continue
        lo, hi = np.percentile(v, [2, 98])
        out.append((float(lo), float(hi) if hi > lo else float(lo) + 1.0))
    return out


def read_tile(path, bounds, resolution: float, levels=None):
    """The tile ``bounds`` of the raster at ``resolution`` m/px: an RGB image of 8 bits ``(H, W, 3)``, the mask of its
    valid pixels and its transform. ``levels``: the stretch of :func:`stretch`."""
    import rasterio
    from affine import Affine
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds

    x0, y0, x1, y1 = bounds
    w = max(1, int(round((x1 - x0) / resolution)))
    h = max(1, int(round((y1 - y0) / resolution)))
    tr = Affine(resolution, 0.0, x0, 0.0, -resolution, y1)
    with rasterio.open(path) as src:
        bands = _bands(src)
        win = from_bounds(x0, y0, x1, y1, transform=src.transform)
        coarser = resolution > float(min(abs(src.res[0]), abs(src.res[1]))) * 1.01
        rs = Resampling.average if coarser else Resampling.bilinear
        data = src.read(bands, window=win, out_shape=(len(bands), h, w), resampling=rs, boundless=True, fill_value=0,
                        masked=False).astype(np.float32)
        valid = src.read_masks(1, window=win, out_shape=(h, w), resampling=Resampling.nearest, boundless=True) > 0
    if levels is None:
        img = np.clip(data, 0, 255)
    else:
        img = np.stack([(data[k] - lo) / (hi - lo) * 255.0 for k, (lo, hi) in enumerate(levels)])
    img = np.clip(np.nan_to_num(img), 0, 255).astype(np.uint8)
    valid &= np.all(np.isfinite(data), axis=0)
    if img.shape[0] == 1:
        img = np.repeat(img, 3, axis=0)
    img = np.moveaxis(img, 0, -1)
    img[~valid] = 0
    return np.ascontiguousarray(img), valid, tr
