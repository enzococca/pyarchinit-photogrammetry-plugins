"""Rain and flooding: where the water of a rain stands on the DEM, after how many hours, where it spills and how much is
left at the end, with the fill-spill-merge simulation of lidar-rs (Wu et al. 2019; :mod:`.lidar`).

lidar-rs counts in cells and cm/h; here everything is in metres, millimetres and hours, whatever the unit of the DEM. The
things it would get wrong for a single rain on an excavation are settled here:

* the rain is given as a hyetograph: with a constant intensity lidar-rs lets it rain on after the end until all is full;
* the basins always spill into the next ones (``routing="fsm"``): its static mode reports spills of basins not full;
* the infiltration is taken from the rain over the whole ground: lidar-rs takes it only under the water that stands;
* a basin reaches up to its spill level: lidar-rs measures it up to its highest ground cell, so that a trench with vertical
  walls and a flat floor would have no depth and be left out (:func:`_reach_the_spill`), and its curves would stop at the
  floor: the spill level, the depth and the curves are computed here, from the cells and the capacity (:func:`_basins`).

It is a scenario, not a forecast: vegetation and the edges of the DEM make basins that are not there, the water that comes
from outside the survey is not counted, and what reaches the edge or a hole of the DEM leaves it.
"""
from __future__ import annotations

import csv
import math
import time
from pathlib import Path

import numpy as np

from . import lidar, terrain, vectors
from .texts import t

PID = "flood_hours"
GPKG, CURVES, GIF = "allagamento.gpkg", "allagamento_curve.csv", "allagamento.gif"
MAX_CELLS = 16_000_000  # about 3 GB of memory in lidar-rs: a finer DEM is averaged on a larger cell
FRAMES = 24  # of the animation, besides the dry one
GIF_SIDE = 900  # pixels
CURVE_POINTS = 101  # at most, for a basin: one a centimetre up to a metre
STAGES = {"extract_sinks": ("Ricerca delle conche", "Finding the basins"),
          "delineate": ("Conche annidate", "Nested basins"),
          "catchments": ("Terreno che alimenta le conche", "Ground feeding the basins")}


def _round_up(value: float) -> float:
    """The next number with two significant figures."""
    unit = 10.0 ** (math.floor(math.log10(value)) - 1)
    return round(math.ceil(value / unit - 1e-9) * unit, 12)


def _check(**values) -> None:
    for name, (value, zero) in values.items():
        if not math.isfinite(value) or value < 0 or (value == 0 and not zero):
            raise ValueError(t("{0}: serve un numero maggiore di zero", "{0}: a number greater than zero is wanted").format(name)
                             if not zero else t("{0}: serve zero o un numero maggiore", "{0}: zero or more is wanted").format(name))


def _heights(chunk, info: dict, cell: float | None) -> tuple[np.ndarray, object]:
    """``(heights with NaN, transform)`` of the DEM, averaged on ``cell`` (in its unit) when given."""
    import rasterio

    path = info["path"]
    if cell is not None:
        from .relief import _average

        path = terrain.work_path(chunk, "flood_dem.tif")
        _average(info["path"], path, cell)
    with rasterio.open(path) as src:
        return src.read(1, masked=True).astype(np.float64).filled(np.nan), src.transform


def simulate(chunk, rain_mm: float = 50.0, hours: float = 2.0, infiltration_mm_h: float = 0.0, min_area_m2: float = 1.0,
             min_depth: float = 0.05, cell_m: float = 0.0, gif: bool = False, progress=None) -> dict:
    """A rain of ``rain_mm`` in ``hours``, even in time, on the DEM of ``chunk``. The product ``flood_hours`` (hours from the
    beginning of the rain until the water reaches the cell), ``terrain/allagamento.gpkg`` (basins, spill paths),
    ``allagamento_curve.csv`` (level, area and volume of every basin) and, with ``gif``, the animation. The results of
    before are replaced only when all the new ones are made."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    _check(**{t("pioggia", "rain"): (rain_mm, False), t("durata", "duration"): (hours, False),
              t("infiltrazione", "infiltration"): (infiltration_mm_h, True), t("conca minima", "least basin"): (min_area_m2, False),
              t("profondità minima", "least depth"): (min_depth, False), t("cella", "cell"): (cell_m, True)})
    net_mm = rain_mm - infiltration_mm_h * hours  # what the ground does not take
    if net_mm <= 1e-9:
        raise ValueError(t("il terreno assorbe tutta la pioggia ({0:g} mm/h contro {1:g} mm/h): niente si allaga",
                           "the ground takes all the rain ({0:g} mm/h against {1:g} mm/h): nothing floods")
                         .format(infiltration_mm_h, rain_mm / hours))
    progress = as_progress(progress)
    info = terrain.dem_info(chunk)
    if info["crs"] is not None and info["crs"].is_geographic:
        raise RuntimeError(t("il DEM è in coordinate geografiche (gradi): serve un sistema proiettato, in metri",
                             "the DEM is in geographic coordinates (degrees): a projected system, in metres, is wanted"))
    engine = lidar.ensure(progress.sub(0.0, 0.1))

    unit = terrain.unit_of(info["crs"])[1]  # metres in a unit of the DEM
    tr = info["transform"]
    cx, cy = abs(tr.a) * unit, abs(tr.e) * unit
    cell, note = max(cx, cy, cell_m), ""
    if info["width"] * info["height"] * cx * cy / cell**2 > MAX_CELLS:
        cell = _round_up(math.sqrt(info["width"] * info["height"] * cx * cy / MAX_CELLS))
        note = t("DEM molto fitto: calcolato su celle di {0:g} m", "very fine DEM: computed on cells of {0:g} m").format(cell)
    coarse = cell > min(cx, cy) * (1 + 1e-6)
    progress(0.1, t("Lettura del DEM", "Reading the DEM"))
    z, transform = _heights(chunk, info, cell / unit if coarse else None)
    z *= unit
    valid = np.isfinite(z)

    said = [0.0, ""]
    inner = progress.sub(0.12, 0.5)

    def report(stage, fraction, _message):  # called from the threads of lidar-rs, many times a second
        inner.check()
        now = time.monotonic()
        if stage != said[1] or now - said[0] > 0.2:
            text = t(*STAGES.get(stage, ("Pioggia e allagamento", "Rain and flooding"))) if stage != said[1] else ""
            said[:] = [now, stage]
            inner(float(fraction), text)
        return True

    least = max(1, round(min_area_m2 / cell**2)) - 1  # lidar-rs keeps what has more cells than this
    try:
        z = np.ascontiguousarray(_reach_the_spill(engine, z, least, cell))
        progress.check()
        r = engine.simulate_inundation_array(
            z, kernel_size=1, min_size=least, min_depth=min_depth,
            interval=max(0.01, min_depth / 2), rain_intensity_cm_h=0.0, rain_duration_h=hours, time_step_h=hours / FRAMES,
            hyetograph=[(hours, net_mm / 10.0 / hours)], routing="fsm", cell_size=cell, progress_callback=report)
    except BaseException:
        progress.check()  # stopped by the user: said as the program says it
        raise
    if not r["depressions"]:
        raise RuntimeError(t("Nessuna conca di almeno {0:g} m² e {1:g} m di profondità: su questo DEM l'acqua non ristagna",
                             "No basin of {0:g} m² or more, {1:g} m deep or more: the water does not stand on this DEM")
                           .format(min_area_m2, min_depth))

    progress(0.65, t("Conche e sfiori", "Basins and spills"))
    basins, curves = _basins(r, z, transform, unit, cell, progress.sub(0.65, 0.1))
    spills = _spills(r, transform, unit, cell, hours)
    fill = np.where((r["fill_time"] >= 0) & valid, r["fill_time"], np.nan)

    folder = terrain.folder(chunk)
    made = {GPKG: terrain.work_path(chunk, GPKG), CURVES: terrain.work_path(chunk, CURVES)}
    vectors.write_flood(made[GPKG], basins, spills, info["crs"])
    _write_curves(made[CURVES], curves)
    if gif:
        made[GIF] = terrain.work_path(chunk, GIF)
        _animate(made[GIF], z, fill, hours, cell, progress.sub(0.75, 0.15))
    progress(0.92, t("Scrittura", "Writing"))  # the last point where it can be stopped
    if coarse:  # back onto the cells of the DEM: the coarse grid has the same corner
        rows = np.minimum((np.arange(info["height"]) + 0.5) * cy / cell, fill.shape[0] - 1).astype(int)
        cols = np.minimum((np.arange(info["width"]) + 0.5) * cx / cell, fill.shape[1] - 1).astype(int)
        fill = fill[np.ix_(rows, cols)]
        fill[~np.isfinite(_heights(chunk, info, None)[0])] = np.nan
    if not gif:
        (folder / GIF).unlink(missing_ok=True)  # of another rain
    for name, path in made.items():
        path.replace(folder / name)

    ground = float(valid.sum()) * cell**2
    balance = r["fsm_mass_balance"]
    water = {"rain_m3": ground * rain_mm / 1000, "infiltrated_m3": ground * (rain_mm - net_mm) / 1000,
             "ponded_m3": float(balance["total_stored_m3"]), "left_m3": float(balance["total_boundary_outflow_m3"])}
    params = {"rain_mm": float(rain_mm), "hours": float(hours), "infiltration_mm_h": float(infiltration_mm_h),
              "min_area_m2": float(min_area_m2), "min_depth": float(min_depth), "cell_m": float(cell), "water": water}
    rel = lambda name: str((folder / name).relative_to(chunk.data_dir))  # noqa: E731
    entry = terrain.store(chunk, fill, PID, terrain.name_of(PID), "hours", params, vector=rel(GPKG),
                          description="hours from the beginning of the rain until the water reaches the cell")
    entry["files"] = [rel(n) for n in made if n != GPKG]
    if note:
        entry["note"] = note
    progress(1.0, t("Allagamento: {0} conche, {1} sfiori", "Flooding: {0} basins, {1} spills").format(len(basins), len(spills)))
    return {"basins": len(basins), "spills": len(spills), "water": water, "cell_m": float(cell), "note": note,
            "flooded_m2": float(np.isfinite(r["fill_time"][r["fill_time"] >= 0]).sum() * cell**2),
            "gpkg": str(folder / GPKG), "curves": str(folder / CURVES), "gif": str(folder / GIF) if gif else None}


def _reach_the_spill(engine, z: np.ndarray, least: int, cell: float) -> np.ndarray:
    """The heights with the highest cell of every basin raised to just under its spill level. On sloping ground that cell is
    there already; in a trench with vertical walls it is one cell of the floor, the water over which is not counted."""
    from scipy import ndimage

    s = engine.extract_sinks_array(np.ascontiguousarray(z), min_size=least, cell_size=cell)
    region, filled = np.maximum(s["region"], 0), s["dem_filled"]
    n = int(region.max())
    if not n:
        return z
    at = ndimage.maximum_position(np.where(np.isfinite(z), z, -np.inf), region, np.arange(1, n + 1))
    rows, cols = np.array([p for p in at if p]).T
    out = z.copy()
    out[rows, cols] = np.maximum(z[rows, cols], filled[rows, cols] - 1e-6)
    return out


def _basins(r: dict, z: np.ndarray, transform, unit: float, cell: float, progress) -> tuple[list[dict], list[tuple]]:
    """The basins with their polygons (a basin that holds others covers them too), and the points of their curves:
    ``(basin, level, depth, area, volume)`` from the bottom to the spill level."""
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform
    from scipy import ndimage

    ids = np.maximum(r["depression_id"], 0)
    boxes = ndimage.find_objects(ids)
    routed = {b["dep_id"]: b for b in r["fsm_basins"]}
    deps = {d["id"]: d for d in r["depressions"]}
    out, curves = [], []
    for k, d in enumerate(r["depressions"]):
        if k % 50 == 0:
            progress(k / len(deps))
        members, todo = [], [d["id"]]
        while todo:
            i = todo.pop()
            members.append(i)
            todo.extend(deps[i]["children_ids"])
        there = [boxes[i - 1] for i in members if i <= len(boxes) and boxes[i - 1] is not None]
        if not there:
            continue
        r0, r1 = min(b[0].start for b in there), max(b[0].stop for b in there)
        c0, c1 = min(b[1].start for b in there), max(b[1].stop for b in there)
        mask = np.isin(ids[r0:r1, c0:c1], members)
        geometry = vectors._polygons(np.where(mask, 1.0, np.nan), window_transform(Window(c0, r0, c1 - c0, r1 - r0), transform)).get(1)
        if geometry is None:
            continue
        b = routed[d["id"]]
        capacity, water = float(b["capacity_m3"]), float(b["final_volume_m3"])
        ground = np.sort(z[r0:r1, c0:c1][mask])
        total = np.concatenate([[0.0], np.cumsum(ground - ground[0])])
        depth = (capacity / cell**2 + total[-1]) / ground.size  # full to this height over the bottom, it holds its capacity
        for h in np.linspace(0.0, depth, min(CURVE_POINTS, max(2, math.ceil(depth / 0.01) + 1))):
            n = int(np.searchsorted(ground, ground[0] + h, side="right"))
            curves.append((d["id"], (ground[0] + h) / unit, h, n * cell**2, max(0.0, n * h - total[n]) * cell**2))
        out.append({"geometry": geometry, "id": d["id"], "parent": d["parent_id"], "level": d["level"],
                    "area_m2": float(ground.size * cell**2), "depth_max": float(depth), "bottom": float(ground[0]) / unit,
                    "spill_level": float(ground[0] + depth) / unit, "capacity_m3": capacity,
                    "fill_h": b["fill_time_h"], "merge_h": b["merge_time_h"], "water_m3": water,
                    "filled_pct": 100.0 * water / capacity if capacity > 0 else 0.0,
                    "spilled_m3": float(b["spilled_volume_m3"])})
    return out, curves


def _spills(r: dict, transform, unit: float, cell: float, hours: float) -> list[dict]:
    """The paths of the water from a full basin to the next one (0: out of the DEM)."""
    out = []
    for s in r["spill_paths"]:
        if s["spill_time_h"] > hours or len(s["cells"]) < 2:
            continue
        a = transform
        points = [(a.c + a.a * (c + 0.5) + a.b * (row + 0.5), a.f + a.d * (c + 0.5) + a.e * (row + 0.5)) for c, row in s["cells"]]  # (column, row)
        length = sum(math.dist(a, b) for a, b in zip(points, points[1:])) * unit
        out.append({"points": points, "from_id": s["from_dep_id"], "to_id": s["to_dep_id"], "spill_h": float(s["spill_time_h"]),
                    "spill_level": s["spill_elev"] / unit, "length_m": length})
    return out


def _write_curves(path: Path, points: list[tuple]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["basin", "level", "depth_m", "area_m2", "volume_m3"])
        for basin, *values in points:
            out.writerow([basin, *(f"{v:.4f}" for v in values)])


def _animate(path: Path, z: np.ndarray, fill: np.ndarray, hours: float, cell: float, progress) -> None:
    """The water rising over the shaded ground, the hour written on every frame."""
    from PIL import Image, ImageDraw, ImageFont

    step = max(1, math.ceil(max(z.shape) / GIF_SIDE))
    z, fill, cell = z[::step, ::step], fill[::step, ::step], cell * step
    if min(z.shape) >= 2:
        dy, dx = np.gradient(np.where(np.isfinite(z), z, np.nanmin(z)), cell)
    else:
        dy = dx = np.zeros(z.shape)
    light = (0.7071 + 0.5 * dx + 0.5 * dy) / np.sqrt(1 + dx**2 + dy**2)  # the sun at north-west, 45 degrees
    grey = np.where(np.isfinite(z), 60 + 180 * np.clip(light, 0, 1), 255)
    ground = np.repeat(grey[..., None], 3, axis=2)
    zoom = max(1, 400 // max(z.shape))
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:  # Pillow before 10.1
        font = ImageFont.load_default()
    frames = []
    for k in range(FRAMES + 1):
        progress(k / (FRAMES + 1), t("Animazione", "Animation") if k == 0 else "")
        now = hours * k / FRAMES
        rgb = ground.copy()
        if k:
            under = np.isfinite(fill) & (fill <= now + 1e-9)
            rgb[under] = 0.35 * rgb[under] + 0.65 * np.array([20.0, 90.0, 220.0])
        im = Image.fromarray(rgb.astype(np.uint8))
        im = im.resize((im.width * zoom, im.height * zoom), Image.Resampling.NEAREST)
        draw = ImageDraw.Draw(im)
        text = f"{now:.2f} h"
        box = draw.textbbox((8, 6), text, font=font)
        draw.rectangle((box[0] - 4, box[1] - 3, box[2] + 4, box[3] + 3), fill=(255, 255, 255))
        draw.text((8, 6), text, fill=(0, 0, 0), font=font)
        frames.append(im.quantize(128))
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[200] * FRAMES + [2000], loop=0, optimize=False,
                   disposal=1)
