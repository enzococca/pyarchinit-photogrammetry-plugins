"""Micro-relief: the maps of the DEM that bring out low walls, banks, ditches and mounds (MorphoDEM by Jordan Zavaleta,
the copy of its numerical modules in ``morphodem/``), made without WhiteboxTools and kept as the other products.

Only those the program does not make itself: its own are the sky-view factor, the opennesses, the local (slrm) and
multi-scale (msrm) relief and the multidirectional hillshade (``chunk.build_relief``). The first choices ask the program
for slrm and msrm, so a project has one map of each name; one made with other sizes is never overwritten.

Everything is asked for in metres (and turned into the unit of the DEM, where it is another): the **size of the features** sought gives the radius of every
map (:data:`REACH` times the size), the windows of the multi-scale ones and the light smoothing of those that read single
cells, where the grain of a photogrammetric DEM would cover what is sought. The DEM is worked by tiles with the margin a map
needs - the tiles leave no seam - several at a time; a coarser cell works on an average of the DEM and the map comes back onto
its grid. A cell without data stays without data.
"""
from __future__ import annotations

import copy
import hashlib
import logging
import math
import os
import shutil
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import relief_filters as filters
from .texts import t

REACH = 2.5  # radius of a map over the size of the features: a wall of 2 m is read against the 5 m around it
SMOOTH = 1 / 6  # deviation of the light smoothing over the size: chosen on a noisy low wall (tests/test_relief.py)
WIDEST = 10  # the multi-scale relief of the program: features from the size to ten times it
MSTP_SCALES = (2, 6, 18)  # local (blue), middle (green), broad (red)
DIRECTIONS = 16
MAX_RADIUS = 400  # cells: a horizon searched farther takes hours
MAX_MARGIN = 800  # cells read around a tile: more would take gigabytes, for detail the smoothing has taken away
TILE = 1024
HEAVY = ("lrm_hesse", "hillshade_pca", "svf_anisotropic", "vat", "mstp")  # many arrays at once: smaller tiles

MAPS = {
    # key: (name it, name en, kind of the values, smoothed, what it shows it, en)
    "lrm_hesse": ("Rilievo locale di Hesse (LRM)", "Local relief of Hesse (LRM)", "diverging", False,
                  "Per controllare se il fosso accanto a un muro è vero: il suo alone falso è circa la metà; per trovare i muri usa "
                  "quello del programma. Altezze minori del vero (circa il 70 % per un muro). Su pendii molto lisci mostra "
                  "rilievi che non ci sono.",
                  "To check whether the ditch beside a wall is real: its false halo is about half; to find walls use the program's. "
                  "Heights below the true ones (about 70 % for a wall). On very smooth slopes it shows relief that is not "
                  "there."),
    "local_dominance": ("Dominanza locale", "Local dominance", "grey", False,
                        "Quanto ogni punto guarda dall'alto ciò che ha intorno: chiari muri e dossi, scuri fossi e "
                        "conche. Buona su terreni quasi piani.",
                        "How far each point looks down on its surroundings: walls and mounds light, ditches and hollows "
                        "dark. Good on nearly level ground."),
    "openness_diff": ("Differenza delle aperture", "Difference of the opennesses", "grey", True,
                      "Positiva meno negativa, divisa per due: creste chiare e avvallamenti scuri in una mappa sola.",
                      "Positive minus negative, halved: ridges light and hollows dark in one map."),
    "svf_anisotropic": ("Cielo visibile lungo un asse (ASVF)", "Anisotropic sky-view factor (ASVF)", "grey", True,
                        "Come il cielo visibile, ma pesato lungo un asse: scegli l'azimut perpendicolare alle strutture "
                        "cercate, che risaltano meglio sul terreno piano.",
                        "As the sky-view factor, but weighed along an axis: choose the azimuth across the features "
                        "sought, which stand out better on level ground."),
    "hillshade_pca": ("Ombreggiature in componente principale (PCA)", "Hillshades, principal component (PCA)", "grey",
                      True,
                      "Ciò che più distingue sedici luci diverse, in una mappa: la luce si dispone da sé sulla "
                      "direzione dominante del rilievo, che cambia da un DEM all'altro.",
                      "What most sets sixteen lights apart, in one map: the light settles by itself on the main "
                      "direction of the relief, which changes from one DEM to another."),
    "mstp": ("Posizione topografica multiscala (MSTP)", "Multi-scale topographic position (MSTP)", "rgb", True,
             "A colori: blu ciò che spicca a scala piccola, verde a scala media, rosso a scala grande; sporgenze e "
             "incavi hanno lo stesso colore. Per inquadrare le strutture nel paesaggio.",
             "In colours: blue what stands out at a small scale, green at a middle one, red at a large one; heights and "
             "hollows have the same colour. To set the features in their landscape."),
    "rrim": ("Mappa rossa del rilievo (RRIM)", "Red relief image map (RRIM)", "rgb", True,
             "Rosso dove il terreno è ripido, chiaro sulle creste e scuro nei fossi: forma e pendenza insieme, senza "
             "una direzione della luce.",
             "Red where the ground is steep, light on ridges and dark in ditches: shape and slope together, with no "
             "direction of the light."),
    "vat": ("Fusione archeologica (VAT semplificata)", "Archaeological blend (simplified VAT)", "grey", True,
            "Ombreggiatura, pendenza, apertura e cielo visibile in parti uguali: una mappa d'insieme da sfogliare prima "
            "delle altre.",
            "Hillshade, slope, openness and sky-view factor in equal parts: an overall map to browse before the "
            "others."),
}
PROGRAM = {
    # the maps of the program a first choice asks for: (name it, name en)
    "slrm": ("Rilievo locale (SLRM, del programma)", "Local relief (SLRM, the program's)"),
    "msrm": ("Rilievo multiscala (MSRM, del programma)", "Multi-scale relief (MSRM, the program's)"),
}
PRESETS = {
    # key: (name it, name en, size of the features, the maps, what for it, en)
    "walls": ("Muri e strutture basse", "Walls and low structures", 2.0, ("slrm", "msrm", "local_dominance"),
              "Muri, fondazioni, terrapieni stretti larghi 1-3 m.", "Walls, foundations, narrow banks 1-3 m wide."),
    "mounds": ("Dossi e fossati", "Mounds and ditches", 15.0, ("slrm", "openness_diff", "rrim"),
               "Tumuli, dossi, fossati e terrapieni larghi 10-30 m.", "Tumuli, mounds, ditches and banks 10-30 m wide."),
}
HORIZONS = ("local_dominance", "openness_diff", "svf_anisotropic", "rrim", "vat")


# ------------------------------------------------------------------ names
def _tag(v: float) -> str:
    return f"{v:g}".replace(".", "_").replace("-", "m")


def product_id(key: str, size_m: float, cell_m: float | None = None, smooth_m: float | None = None,
               azimuth: float = 315.0) -> str:
    """``relief_rrim_2``, ``relief_rrim_15_c0_5`` (a coarser cell), ``_s0_4`` (a smoothing of one's own), ``_az45``."""
    pid = f"relief_{key}_{_tag(size_m)}"
    if cell_m:
        pid += f"_c{_tag(cell_m)}"
    if smooth_m is not None:
        pid += f"_s{_tag(smooth_m)}"
    if key == "svf_anisotropic" and azimuth % 360 != 315:
        pid += f"_az{_tag(azimuth % 360)}"
    return pid


def name_of(params: dict, language: str = "it") -> str | None:
    """The name of a map from the parameters of its product, None when they are not of a map of this module."""
    entry = MAPS.get(str(params.get("relief")))
    if entry is None:
        return None
    en = language == "en"
    name = f"{entry[1 if en else 0]} {float(params.get('size_m', 0.0)):g} m"
    if params.get("relief") == "svf_anisotropic":
        name += (", azimuth " if en else ", azimut ") + f"{float(params.get('azimuth_deg', 315.0)):g}°"
    if params.get("coarse"):
        name += (", cell " if en else ", cella ") + f"{float(params['cell_m']):g} m"
    if params.get("smooth_asked"):
        name += (", smoothing " if en else ", levigatura ") + f"{float(params['smooth_m']):g} m"
    return name


def says(key: str) -> str:
    """What a map (or a first choice) shows and when to use it, in the language of the interface."""
    if key in PRESETS:
        p = PRESETS[key]
        maps = ", ".join(t(*(PROGRAM.get(k) or MAPS[k])[:2]) for k in p[3])
        return f"{t(p[4], p[5])} {t('Crea', 'It makes')}: {maps}."
    return t(MAPS[key][4], MAPS[key][5])


def elsewhere() -> str:
    """Where the relief maps that are not here are found."""
    return t("Cielo visibile, aperture, rilievo locale e multiscala, ombreggiatura da più direzioni sono nel programma: "
             "Strumenti > DEM e terreno > Visualizzazioni del rilievo.",
             "Sky-view factor, opennesses, local and multi-scale relief and the multidirectional hillshade are in the program: "
             "Tools > DEM and terrain > Relief visualisations.")


def suggested_cell(size_m: float) -> float:
    """A round cell that gives about twenty cells across a feature of ``size_m``: a finer DEM only adds time."""
    v = size_m / 20.0
    mag = 10.0 ** math.floor(math.log10(v) + 1e-9)
    return float(f"{max((m * mag for m in (1, 2, 2.5, 5) if m * mag <= v * (1 + 1e-9)), default=mag):g}")


# ------------------------------------------------------------------ the maps of an array
class Plan:
    """One map on cells of ``cell`` (rows, columns): its radius, windows, smoothing and margin, all in cells. Sizes and cell
    are in the unit of the DEM, ``unit`` metres long."""

    def __init__(self, key: str, size_m: float, cell: tuple[float, float], smooth_m: float = 0.0, azimuth: float = 315.0,
                 unit: float = 1.0):
        self.key, self.size_m, self.cell = key, float(size_m) * unit, cell
        self.azimuth = float(azimuth) % 360.0
        least = min(cell)
        self.radius = max(2, int(round(REACH * size_m / least)))
        self.inner = max(1, self.radius // 2)
        scales = MSTP_SCALES if key == "mstp" else ()
        self.windows = []
        for k in scales:
            n = max(3, int(round(k * size_m / least)) | 1)
            self.windows.append(max(n, self.windows[-1] + 2) if self.windows else n)
        self.sigma = tuple(smooth_m / c for c in cell)
        self.reach = filters.reach_of(max(self.sigma))
        if key in HORIZONS and self.radius > MAX_RADIUS:
            raise ValueError(self._too_many(self.radius))
        own = {"lrm_hesse": 2 * self.radius + 3, "hillshade_pca": 2}.get(
            key, self.windows[-1] // 2 + 1 if scales else self.radius + 2)
        self.margin = own + self.reach
        if self.margin > MAX_MARGIN:
            raise ValueError(self._too_many(self.margin))

    def _too_many(self, cells: int) -> str:
        return t("una dimensione di {0:g} m vuol dire cercare fino a {1} celle del DEM: scegli una cella di calcolo più "
                 "grande (per esempio {2:g} m)",
                 "a size of {0:g} m means searching up to {1} cells of the DEM: choose a coarser cell of the computation "
                 "(for example {2:g} m)").format(self.size_m, cells, suggested_cell(self.size_m))

    def prepared(self, z: np.ndarray) -> np.ndarray:
        return filters.smoothed(z, self.sigma, self.reach) if self.reach else z

    def compute(self, z: np.ndarray) -> np.ndarray:
        """The map of ``z`` (float64, NaN without data). The red relief gives the two layers its colours come from,
        the hillshade PCA its sixteen hillshades, the topographic position its three deviations."""
        from .morphodem import rvt, terrain

        z = self.prepared(z)
        key, r, cell = self.key, self.radius, self.cell
        if key == "lrm_hesse":
            return filters.local_relief_hesse(z, r, cell)
        if key == "mstp":
            return np.stack([terrain.dev(z, window=w) for w in self.windows])
        valid = np.isfinite(z)
        # single precision from here on: heights near zero keep their digits
        z = (z - (float(z[valid].mean()) if valid.any() else 0.0)).astype(np.float32)
        rays = {"radius": r, "directions": DIRECTIONS, "cell_size": cell}
        if key == "local_dominance":  # MorphoDEM looks up at the surroundings: turned, what dominates is positive
            return -rvt.local_dominance(z, min_radius=self.inner, max_radius=r, directions=DIRECTIONS, cell_size=cell)
        if key == "openness_diff":
            return terrain.openness_difference(z, **rays)
        if key == "svf_anisotropic":
            return rvt.anisotropic_svf(z, azimuth_deg=self.azimuth, **rays)
        if key == "vat":
            return rvt.vat(z, **rays)
        if key == "rrim":
            return np.stack([terrain.slope_deg(z, cell_size=cell), terrain.openness_difference(z, **rays)])
        if key == "hillshade_pca":
            return np.stack([terrain.hillshade(z, azimuth_deg=360.0 * k / DIRECTIONS, cell_size=cell)
                             for k in range(DIRECTIONS)])
        raise ValueError(f"unknown map {key!r}: " + ", ".join(MAPS))


def red_relief(layers: np.ndarray, ends: dict) -> np.ndarray:
    """The colours of slope and differential openness (``(2, h, w)``), bytes from 1, 0 without data."""
    from .morphodem.rrim_rgb import _compose_rgb

    ok = np.isfinite(layers).all(axis=0)
    slope, openness = (np.where(ok, a, 0.0) for a in layers)
    rgb = _compose_rgb(slope, openness, ends["slope_max_deg"], -ends["openness_max_deg"], ends["openness_max_deg"])
    return np.where(ok, np.maximum(rgb, 1), 0).astype(np.uint8)


def position_colours(dev: np.ndarray) -> np.ndarray:
    """The deviations at three scales (local, middle, broad) as blue, green and red (Lindsay et al. 2015), each ``512 (1 /
    (1 + exp(-1.2 |dev|)) - 1/2)``; bytes from 1, 0 without data."""
    ok = np.isfinite(dev).all(axis=0)
    v = 512.0 * (1.0 / (1.0 + np.exp(-1.2 * np.abs(np.where(ok, dev, 0.0)))) - 0.5)
    return np.where(ok, np.clip(np.rint(v), 1, 255), 0).astype(np.uint8)[::-1]


# ------------------------------------------------------------------ the DEM by tiles
def _tiles(width: int, height: int, tile: int):
    return [(c, r, min(tile, width - c), min(tile, height - r)) for r in range(0, height, tile)
            for c in range(0, width, tile)]


def _by_tiles(src, plan: Plan, progress, message: str, take, tile: int | None = None, workers: int | None = None) -> None:
    """``take((col, row, width, height), values)`` for every tile of the DEM open in ``src``, in order and in this thread;
    ``values`` is the map of the tile (``plan.compute``), None where the DEM has no data. A few tiles at a time
    are computed by threads: no more than that is ever in memory."""
    from pyarchinit_photogrammetry.core.progress import Cancelled
    from rasterio.windows import Window

    from .morphodem.execution import execution_scope

    m = plan.margin
    if tile is None:
        tile = TILE if plan.key not in HEAVY else max(1, TILE * 3 // 4)
    if workers is None:  # wide margins make large pieces: fewer at a time, the same memory
        workers = min(4, os.cpu_count() or 1, int((3.5e6 if plan.key in HEAVY else 6e6) / (tile + 2 * m) ** 2))
    workers = max(1, workers)
    lock, stop = threading.Lock(), threading.Event()

    def work(box):
        c, r, w, h = box
        c0, r0, c1, r1 = max(0, c - m), max(0, r - m), min(src.width, c + w + m), min(src.height, r + h + m)
        with lock:  # a rasterio dataset is not for several threads at once
            z = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), masked=True).astype(np.float64).filled(np.nan)
        z[~np.isfinite(z)] = np.nan
        inside = (slice(r - r0, r - r0 + h), slice(c - c0, c - c0 + w))
        if not np.isfinite(z[inside]).any():
            return None
        with execution_scope(lambda: stop.is_set() or progress.cancel_requested), np.errstate(invalid="ignore"):
            return plan.compute(z)[(..., *inside)].copy()

    boxes = _tiles(src.width, src.height, tile)
    waiting: deque = deque()
    todo = iter(boxes)
    with ThreadPoolExecutor(workers) as pool:
        try:
            for done in range(1, len(boxes) + 1):
                while len(waiting) <= workers and (box := next(todo, None)) is not None:
                    waiting.append((box, pool.submit(work, box)))
                box, job = waiting.popleft()
                take(box, job.result())
                progress(done / len(boxes), message)
        except InterruptedError as exc:
            raise Cancelled(message) from exc
        finally:  # an error or a cancellation: what waits is not begun, what runs stops at its next check
            stop.set()
            for _box, job in waiting:
                job.cancel()


def _average(dem: Path, out: Path, cell: float) -> None:
    """The DEM averaged over cells of ``cell``, from the same corner (a cell has data when any of the DEM's has)."""
    import rasterio
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, reproject

    with rasterio.open(dem) as src:
        a = src.transform
        fx, fy = cell / abs(a.a), cell / abs(a.e)
        width, height = max(1, math.ceil(src.width / fx - 1e-9)), max(1, math.ceil(src.height / fy - 1e-9))
        transform = Affine(a.a * fx, a.b * fy, a.c, a.d * fx, a.e * fy, a.f)
        crs = src.crs or "EPSG:3857"  # the same frame on both sides: any projected one does
        with rasterio.open(out, "w", driver="GTiff", width=width, height=height, count=1, dtype="float32", crs=crs,
                           transform=transform, nodata=float("nan"), tiled=True, BIGTIFF="IF_SAFER") as dst:
            reproject(rasterio.band(src, 1), rasterio.band(dst, 1), src_crs=crs, dst_crs=crs, src_transform=a,
                      src_nodata=float("nan") if src.nodata is None else src.nodata, dst_nodata=float("nan"), resampling=Resampling.average)


def _onto(src, bands: int, fx: float, fy: float, box, rgb: bool) -> np.ndarray:
    """The map open in ``src`` (cells ``fx`` by ``fy`` times larger, the same corner) read on the box of the DEM's grid:
    bilinear between the cells that have data, ``(bands, h, w)`` with NaN."""
    from rasterio.windows import Window

    c, r, w, h = box
    x = np.clip((np.arange(c, c + w) + 0.5) / fx - 0.5, 0, src.width - 1)
    y = np.clip((np.arange(r, r + h) + 0.5) / fy - 0.5, 0, src.height - 1)
    x0, y0 = int(x[0]), int(y[0])
    x1, y1 = min(src.width, int(x[-1]) + 2), min(src.height, int(y[-1]) + 2)
    a = src.read(window=Window(x0, y0, x1 - x0, y1 - y0)).astype(np.float64)
    ok = (a != 0).all(axis=0) if rgb else np.isfinite(a).all(axis=0)
    a = np.where(ok, a, 0.0)
    ix, iy = np.minimum((x - x0).astype(int), a.shape[2] - 1), np.minimum((y - y0).astype(int), a.shape[1] - 1)
    jx, jy = np.minimum(ix + 1, a.shape[2] - 1), np.minimum(iy + 1, a.shape[1] - 1)
    tx, ty = (x - x0 - ix)[None, :], (y - y0 - iy)[:, None]
    total, out = np.zeros((h, w)), np.zeros((bands, h, w))
    for yy, wy in ((iy, 1 - ty), (jy, ty)):
        for xx, wx in ((ix, 1 - tx), (jx, tx)):
            part = wy * wx * ok[np.ix_(yy, xx)]
            total += part
            out += part * a[:, yy][:, :, xx]
    return np.where(total > 1e-6, out / np.maximum(total, 1e-6), np.nan)


class _Sample:
    """Values taken evenly from the tiles: the percentiles of a large map without keeping it."""

    def __init__(self):
        self.parts = []

    def add(self, v: np.ndarray) -> None:
        v = v[np.isfinite(v)]
        if v.size:
            self.parts.append(v[::max(1, v.size // 50000)].astype(np.float32))

    def percentiles(self, q):
        return [float(x) for x in np.percentile(np.concatenate(self.parts), q)] if self.parts else [0.0] * len(q)


# ------------------------------------------------------------------ a product
def _usable(info: dict, size_m: float, cell_m: float = 0.0, smooth_m: float | None = None, azimuth: float = 315.0) -> None:
    if not (math.isfinite(size_m) and size_m > 0):
        raise ValueError(t("la dimensione deve essere un numero maggiore di zero", "the size must be a number larger than zero"))
    if not (math.isfinite(cell_m or 0.0) and (cell_m or 0.0) >= 0):
        raise ValueError(t("la cella deve essere un numero, zero o più", "the cell must be a number, zero or more"))
    if smooth_m is not None and not (math.isfinite(smooth_m) and smooth_m >= 0):
        raise ValueError(t("la levigatura deve essere un numero, zero o più", "the smoothing must be a number, zero or more"))
    if not math.isfinite(azimuth):
        raise ValueError(t("l'azimut deve essere un numero", "the azimuth must be a number"))
    if info["crs"] is not None and info["crs"].is_geographic:
        raise RuntimeError(t("il DEM è in gradi: riproiettalo in un sistema in metri per le mappe di microrilievo",
                             "the DEM is in degrees: reproject it to a system in metres for the micro-relief maps"))


class _Undo:
    """What a first choice has put in the project so far, to take it out when it does not get to the end: the files it
    was about to replace are kept aside in ``terrain/_work``."""

    def __init__(self):
        self.steps, self.kept = [], []

    def aside(self, chunk, path: Path) -> Path | None:
        """``path`` out of the way; where it is now, None when there is none."""
        from . import terrain

        if not path.exists():
            return None
        there = terrain.work_path(chunk, f"{path.stem}_before{path.suffix}")
        _shift(path, there)
        self.kept.append(there)
        return there

    def back(self) -> None:
        for step in reversed(self.steps):
            step()
        self.done()

    def done(self) -> None:
        for p in self.kept:
            _drop(p)


BESIDE = (".aux.xml", ".ovr")  # what GDAL keeps beside a map: its statistics, which set its colours, and its overviews


def _drop(path: Path) -> None:
    """``path`` and what GDAL keeps beside it deleted."""
    path.unlink(missing_ok=True)
    for x in BESIDE:
        try:
            Path(f"{path}{x}").unlink(missing_ok=True)
        except OSError as exc:  # Windows, held open by another program
            logging.getLogger("pyarchinit_photogrammetry").warning("terrain: %s%s not deleted: %s", path.name, x, exc)


def _put(source: Path, target: Path) -> None:
    """``source`` in the place of ``target``, what GDAL keeps beside it with it: nothing of the old map is left."""
    try:
        from pyarchinit_photogrammetry.io.files import replace_file  # Windows: also under RustGIS or QGIS reading the map
    except ImportError:  # an older program
        replace_file = os.replace
    replace_file(source, target)
    for x in BESIDE:
        old, new = Path(f"{source}{x}"), Path(f"{target}{x}")
        try:
            if old.exists():
                replace_file(old, new)
            else:
                new.unlink(missing_ok=True)
        except OSError as exc:
            logging.getLogger("pyarchinit_photogrammetry").warning("terrain: %s not brought up to date: %s", new.name, exc)


def _shift(source: Path, target: Path) -> None:
    try:
        _put(source, target)
    except PermissionError:  # held open by a program that lets nobody move it: its contents
        shutil.copyfile(source, target)


def microrelief(chunk, key: str = "lrm_hesse", size_m: float = 2.0, cell_m: float = 0.0, smooth_m: float | None = None,
                azimuth: float = 315.0, progress=None, undo: _Undo | None = None) -> dict:
    """One of :data:`MAPS` from the DEM for features of ``size_m``; ``cell_m``: computed on the DEM averaged to this cell
    when larger than the DEM's (0: the DEM's); ``smooth_m``: deviation of the smoothing before the map (None: a
    sixth of the size for the maps that read single cells, none for the others; 0: none); ``azimuth`` for the
    anisotropic sky-view factor. Registered as the other products; returns the entry."""
    import rasterio
    from pyarchinit_photogrammetry.core.progress import as_progress
    from rasterio.windows import Window

    from . import terrain

    progress = as_progress(progress)
    if key not in MAPS:
        raise ValueError(f"unknown map {key!r}: " + ", ".join(MAPS))
    info = terrain.dem_info(chunk)
    _usable(info, size_m, cell_m, smooth_m, azimuth)
    title = t(MAPS[key][0], MAPS[key][1])
    kind, rgb = MAPS[key][2], MAPS[key][2] == "rgb"
    a = info["transform"]
    unit = terrain.unit_of(info["crs"])[1]  # metres in a unit of the DEM: from here on ``cell`` and the plan are in units
    dem_cell = (float(abs(a.e)), float(abs(a.a)))
    asked = float(cell_m or 0.0)
    coarse = asked > max(dem_cell) * unit * (1.0 + 1e-6)
    smooth = float(smooth_m) if smooth_m is not None else (SMOOTH * size_m if MAPS[key][3] else 0.0)

    def planned():
        cell = (asked / unit, asked / unit) if coarse else dem_cell
        return cell, Plan(key, size_m / unit, cell, smooth / unit, azimuth, unit)

    note = ""
    try:
        cell, plan = planned()
    except ValueError:
        if asked > 0:
            raise
        asked, coarse = suggested_cell(size_m), True
        cell, plan = planned()
        note = t("il DEM è troppo fine per questa dimensione: calcolato su celle di {0:g} m",
                 "the DEM is too fine for this size: computed on cells of {0:g} m").format(asked)
    pid = product_id(key, size_m, asked if coarse else None, smooth_m, azimuth)
    if asked > 0 and not coarse:
        note = t("cella di calcolo di {0:g} m non più grande di quella del DEM ({1:.3g} m): calcolato sulle celle del DEM",
                 "a cell of the computation of {0:g} m is not larger than the DEM's ({1:.3g} m): computed on the "
                 "cells of the DEM").format(asked, max(dem_cell) * unit)
    if note:
        progress.message(note)
    params = {"relief": key, "size_m": float(size_m), "cell_m": float(max(cell) * unit), "dem_cell_m": float(dem_cell[1] * unit),
              "coarse": bool(coarse), "smooth_m": smooth, "engine": "MorphoDEM 1.0.1"}
    if smooth_m is not None:
        params["smooth_asked"] = True
    if plan.windows:
        params["windows_cells"] = plan.windows
    elif key != "hillshade_pca":
        params["radius_cells"] = plan.radius
    if key == "svf_anisotropic":
        params["azimuth_deg"] = plan.azimuth

    grid, first, last = (terrain.work_path(chunk, f"{pid}{s}.tif") for s in ("_dem", "_map", "_out"))
    bands = {"rrim": 2, "hillshade_pca": 1, "mstp": 3}.get(key, 1)
    dtype = "uint8" if key == "mstp" else "float32"
    try:
        dem = info["path"]
        if coarse:
            progress(0.0, t("DEM a {0:g} m", "DEM at {0:g} m").format(asked))
            _average(dem, grid, asked / unit)
            dem = grid
        progress(0.05, title)
        with rasterio.open(dem) as src:
            profile = {"driver": "GTiff", "width": src.width, "height": src.height, "tiled": True, "blockxsize": 256,
                       "blockysize": 256, "BIGTIFF": "IF_SAFER", "transform": src.transform}

            def to_file(dst, bar, convert=lambda v: v, take=lambda v: None):
                empty = np.full((), 0 if dst.dtypes[0] == "uint8" else np.nan)

                def write(box, v):
                    c, r, w, h = box
                    if v is None:
                        out = np.broadcast_to(empty, (dst.count, h, w)).astype(dst.dtypes[0])
                    else:
                        take(v)
                        out = convert(v)
                        out = (out if out.ndim == 3 else out[None]).astype(dst.dtypes[0])
                    dst.write(out, window=Window(c, r, w, h))

                _by_tiles(src, plan, bar, title, write)

            if key == "hillshade_pca":
                loadings = _loadings(src, plan, progress.sub(0.05, 0.4), title)
                with rasterio.open(first, "w", count=1, dtype="float32", nodata=float("nan"), **profile) as dst:
                    to_file(dst, progress.sub(0.45, 0.4), lambda v: np.tensordot(loadings, v - 180.0, axes=1))
            else:
                slopes, opens = _Sample(), _Sample()

                def look(v):
                    if key == "rrim":
                        slopes.add(v[0]), opens.add(np.abs(v[1]))

                with rasterio.open(first, "w", count=bands, dtype=dtype, nodata=0 if dtype == "uint8" else float("nan"),
                                   **profile) as dst:
                    to_file(dst, progress.sub(0.05, 0.8), position_colours if key == "mstp" else (lambda v: v), look)
                if key == "rrim":  # the ends of the colours from the whole DEM: the same in every tile, kept with the map
                    params["slope_max_deg"] = round(max(slopes.percentiles([98])[0], 1.0), 2)
                    params["openness_max_deg"] = round(max(opens.percentiles([98])[0], 0.5), 2)
        stats = _finish(info, first, last, rgb, params if key == "rrim" else None, progress.sub(0.85, 0.14))
        if key == "hillshade_pca" and stats["cells"]:  # 0 to 1 over the whole DEM
            stats = _scaled(last, stats)
        if not stats["cells"]:
            raise RuntimeError(t("la mappa è vuota: il DEM non ha abbastanza celle con dati",
                                 "the map is empty: the DEM has too few cells with data"))
        out = terrain.folder(chunk) / f"{pid}.tif"
        with rasterio.open(last, "r+") as dst:
            if not rgb:
                dst.set_band_description(1, MAPS[key][1])
        progress.check()
        if undo is not None:
            old = terrain.entry(chunk, pid)
            place = next((i for i, x in enumerate(terrain.entries(chunk)) if x.get("id") == pid), None)
            kept = undo.aside(chunk, out)
            undo.steps.append(lambda: _unmake(chunk, pid, out, old, place, kept))
        _put(last, out)
    finally:
        for p in (grid, first, last):
            p.unlink(missing_ok=True)
    e = terrain.register_product(chunk, out, pid, name_of(params, "it"), kind, params, stats)
    if note:
        e["note"] = note
    progress(1.0, t("{0}: fatto", "{0}: done").format(terrain.display_name(e)))
    return e


def _loadings(src, plan: Plan, progress, message: str) -> np.ndarray:
    """The weight of each of the sixteen hillshades in their first principal component, from the covariance summed over
    the tiles; the sign that lights the ground from the north-west, as a map is usually read."""
    n, total, cross = 0, np.zeros(DIRECTIONS), np.zeros((DIRECTIONS, DIRECTIONS))

    def add(_box, v):
        nonlocal n
        if v is None:
            return
        x = v.reshape(DIRECTIONS, -1)
        x = x[:, np.isfinite(x).all(axis=0)].astype(np.float64) - 180.0  # near the mean: the products keep their digits
        n += x.shape[1]
        total[:] += x.sum(axis=1)
        cross[:] += x @ x.T

    _by_tiles(src, plan, progress, message, add)
    cov = cross / max(n, 1) - np.outer(total, total) / max(n, 1) ** 2
    values, vectors = np.linalg.eigh(cov)
    if n < 2 or values[-1] < 1e-3:  # less than the rounding of the heights gives
        raise RuntimeError(t("il terreno ha ovunque la stessa pendenza: le ombreggiature non hanno nulla da distinguere",
                             "the ground slopes the same everywhere: the hillshades have nothing to set apart"))
    v = vectors[:, -1]
    return v if v[int(round(315.0 / 360.0 * DIRECTIONS))] >= 0 else -v


def _finish(info: dict, path: Path, out: Path, rgb: bool, ends: dict | None, progress) -> dict:
    """The map of ``path`` on the grid of the DEM, without data where the DEM has none, written to ``out``; its
    statistics (the percentiles from a sample of its cells). ``ends``: the colours of the red relief."""
    import rasterio
    from rasterio.windows import Window

    sample, cells, total, low, high = _Sample(), 0, 0.0, math.inf, -math.inf
    with rasterio.open(info["path"]) as dem, rasterio.open(path) as src:
        fx, fy = src.transform.a / dem.transform.a, src.transform.e / dem.transform.e
        same = (src.width, src.height) == (dem.width, dem.height)
        profile = {"driver": "GTiff", "width": dem.width, "height": dem.height, "count": 3 if rgb else 1,
                   "dtype": "uint8" if rgb else "float32", "nodata": 0 if rgb else float("nan"), "crs": info["crs"],
                   "transform": info["transform"], "compress": "deflate", "tiled": True, "blockxsize": 256,
                   "blockysize": 256, "BIGTIFF": "IF_SAFER"}
        if rgb:
            profile["photometric"] = "RGB"
        boxes = _tiles(dem.width, dem.height, TILE)
        with rasterio.open(out, "w", **profile) as dst:
            for i, box in enumerate(boxes):
                w = Window(*box)
                z = dem.read(1, window=w, masked=True)
                ok = ~np.ma.getmaskarray(z) & np.isfinite(z.filled(np.nan) if z.dtype.kind == "f" else z.filled(0))
                bytes_in = src.dtypes[0] == "uint8"
                if same:
                    v = src.read(window=w)
                    v = np.where(v == 0, np.nan, v.astype(np.float32)) if bytes_in else v
                else:
                    v = _onto(src, src.count, fx, fy, box, bytes_in)
                ok &= np.isfinite(v).all(axis=0)
                v = np.where(ok, v, np.nan)
                if ends is not None:
                    v = red_relief(v, ends)
                elif rgb:
                    v = np.where(ok, np.clip(np.rint(np.where(ok, v, 1)), 1, 255), 0).astype(np.uint8)
                else:
                    v = v.astype(np.float32)
                    got = v[0][ok]
                    if got.size:
                        low, high = min(low, float(got.min())), max(high, float(got.max()))
                        total += float(got.sum(dtype=np.float64))
                        sample.add(got)
                cells += int(ok.sum())
                dst.write(v, window=w)
                progress((i + 1) / len(boxes), t("Scrittura della mappa", "Writing the map"))
    stats = {"cells": cells}
    if cells and not rgb:
        p2, median, p98 = sample.percentiles([2, 50, 98])
        stats.update(min=low, max=high, mean=total / cells, p2=p2, p98=p98, median=median)
    return stats


def _scaled(path: Path, stats: dict) -> dict:
    """The map of ``path`` brought from 0 to 1, in its file; its statistics too."""
    import rasterio
    from rasterio.windows import Window

    low, span = stats["min"], max(stats["max"] - stats["min"], 1e-12)
    with rasterio.open(path, "r+") as dst:
        for box in _tiles(dst.width, dst.height, TILE):
            dst.write(((dst.read(window=Window(*box)) - low) / span).astype(np.float32), window=Window(*box))
    return {k: v if k == "cells" else (v - low) / span for k, v in stats.items()}


def _unmake(chunk, pid: str, out: Path, old: dict | None, place: int | None, kept: Path | None) -> None:
    from . import register, terrain

    terrain.remove(chunk, pid)
    if kept is not None:
        _shift(kept, out)
    else:
        _drop(out)
    if old is not None:
        chunk.meta["terrain"]["products"].insert(place, old)
        register.publish(chunk, old)


def _digest(path: Path, progress) -> str:
    """Of the contents of a file: the date and the size of a DEM edited, or of a version brought back, say nothing."""
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as f:
        while block := f.read(1 << 24):
            h.update(block)
            progress.check()
    return h.hexdigest()


def _of_the_program(chunk, method: str, size_m: float, dem: str, progress, undo: _Undo) -> tuple[dict | None, str]:
    """The map ``method`` of the program for features of ``size_m``, through ``chunk.build_relief``. One with the same sizes
    is taken as it is when it is the one made here from the DEM of digest ``dem``, and made again otherwise; None and
    the reason when the map would overwrite one made with other sizes, or when the DEM is too fine for it."""
    from pyarchinit_photogrammetry.archaeo import relief as own

    from . import terrain

    name = t(*PROGRAM[method])
    info = terrain.dem_info(chunk)
    unit = terrain.unit_of(info["crs"])[1]  # the program counts in units of the DEM
    if method == "slrm":
        how, far = {"radius": REACH * size_m / unit}, REACH * size_m / unit
    else:
        how = {"min_size": size_m / unit, "max_size": WIDEST * size_m / unit, "scaling": 2.0}
        far = how["max_size"] / 2
    entry = {"program": method, "name": name, "reused": False}
    rec = (chunk.meta.get("relief") or {}).get(method)
    path = chunk.product_path(method)
    if path is not None and Path(path).exists():
        rec = rec or {}
        keys = {"radius": "radius_m", "min_size": "min_size_m", "max_size": "max_size_m", "scaling": "scaling"}
        if not all(isinstance(rec.get(keys[k]), (int, float)) and math.isclose(rec[keys[k]], v, rel_tol=1e-6)
                   for k, v in how.items()):
            made = (t("con raggio {0:g} m", "with a radius of {0:g} m").format(float(f"{rec['radius_m'] * unit:.4g}"))
                    if method == "slrm" and rec.get("radius_m") else t("con altre misure", "with other sizes"))
            return None, t("{0}: ce n'è già una fatta {1}, lasciata com'è", "{0}: there is one already, made {1}, left as it is"
                           ).format(name, made)
        known = ((chunk.meta.get("terrain") or {}).get("program_relief") or {}).get(method) or {}
        if known.get("dem") == dem and known.get("map") == _digest(Path(path), progress):
            progress(1.0, name)
            return {**entry, "reused": True}, ""
    cells = round(far / info["cell"])
    if cells > own.MAX_RADIUS_CELLS:
        return None, t("{0}: il programma cerca fino a {1} celle, qui ne servirebbero {2}",
                       "{0}: the program searches up to {1} cells, here {2} would be needed"
                       ).format(name, own.MAX_RADIUS_CELLS, cells)
    out = Path(chunk.data_dir) / "terrain" / f"{method}.tif"
    old = [(chunk.products, chunk.products.get(method)), (chunk.meta.setdefault("relief", {}), copy.deepcopy(rec)),
           (chunk.meta.setdefault("terrain", {}).setdefault("program_relief", {}),
            (chunk.meta["terrain"]["program_relief"]).get(method))]
    kept = undo.aside(chunk, out)  # it writes over the map there is: half of it, if it is stopped

    def back():
        _drop(out) if kept is None else _shift(kept, out)
        for where, value in old:
            if value is None:
                where.pop(method, None)
            else:
                where[method] = value
        for where, key in ((chunk.meta["terrain"], "program_relief"), (chunk.meta, "relief"), (chunk.meta, "terrain")):
            if not where.get(key):
                where.pop(key, None)

    undo.steps.append(back)
    made = chunk.build_relief(method, progress=progress, **how)
    chunk.meta["terrain"]["program_relief"][method] = {"dem": dem, "map": _digest(Path(made), progress)}
    return entry, ""


def make(chunk, what: str, size_m: float | None = None, cell_m: float = 0.0, smooth_m: float | None = None,
         azimuth: float = 315.0, progress=None) -> list[dict]:
    """A map of :data:`MAPS`, or the maps of a first choice of :data:`PRESETS` (its size when none is given, and for the
    plugin's a cell that suits the size when the DEM is finer); the entries, in the order they are best looked at.
    The maps of the program (``{"program": "slrm", ...}``) land among its own products, always on the cells of the DEM;
    where one with other sizes is there already it stays, and Hesse's local relief is made in place of slrm, nothing in
    place of msrm: the ``note`` of the first entry says so. A first choice that fails or is cancelled leaves the project
    as it was."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    if what not in PRESETS:
        return [microrelief(chunk, what, 2.0 if size_m is None else size_m, cell_m, smooth_m, azimuth, progress)]
    from . import terrain

    _it, _en, size, maps = PRESETS[what][:4]
    size = float(size if size_m is None else size_m)
    info = terrain.dem_info(chunk)
    _usable(info, size, cell_m, smooth_m, azimuth)
    if not cell_m and suggested_cell(size) > 1.5 * info["cell"] * terrain.unit_of(info["crs"])[1]:
        cell_m = suggested_cell(size)
    made, notes, undo = [], [], _Undo()
    try:
        dem = _digest(info["path"], progress)
        for i, key in enumerate(maps):
            part = progress.sub(i / len(maps), 1 / len(maps))
            if key in PROGRAM:
                e, why = _of_the_program(chunk, key, size, dem, part, undo)
                if e is not None:
                    made.append(e)
                    continue
                if key != "slrm":
                    notes.append(why)
                    continue
                key = "lrm_hesse"
                notes.append(why + "; " + t("al suo posto: {0}; su pendii molto lisci mostra rilievi che non ci sono",
                                              "in its place: {0}; on very smooth slopes it shows relief that is not there"
                                              ).format(t(*MAPS[key][:2])))
            e = dict(microrelief(chunk, key, size, cell_m, smooth_m, azimuth, part, undo))
            if e.get("note"):
                notes.append(e.pop("note"))
            made.append(e)
    except BaseException:
        undo.back()
        raise
    undo.done()
    if notes:
        made[0]["note"] = ". ".join(dict.fromkeys(notes))
    return made


__all__ = ["MAPS", "PRESETS", "PROGRAM", "elsewhere", "microrelief", "make", "name_of", "product_id", "says", "suggested_cell"]
