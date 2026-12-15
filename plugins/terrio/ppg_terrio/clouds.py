"""Point clouds through terrio: any format terrio reads brought into the project, the ground
classified with the PDAL-style filters, the dense cloud written as E57 or EPT.

Coordinates: terrio works in world coordinates (the CRS of the file or of the chunk); the chunk
keeps its cloud in the internal frame, ``chunk.transform`` away from the world. A new chunk made
from a file takes a round origin as its internal frame, as the laser scans of the program do.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from pyarchinit_photogrammetry.core.pointcloud import PointCloud
from pyarchinit_photogrammetry.core.progress import as_progress

from . import cloudfile, environment, runtime
from .texts import num, t

log = logging.getLogger("pyarchinit_photogrammetry.plugins.terrio")  # the plugin's own (its context's ``log``)
METHODS = ("smrf", "csf", "pmf")
NOISE, GROUND, OTHER = 7, 2, 1
VEGETATION = ((0.5, 3), (2.0, 4), (np.inf, 5))  # height above the ground -> ASPRS low, medium, high vegetation
CHANGEABLE = (0, 1, 2)  # never classified, unclassified, ground: the classes the ground filters may change
VEGETATION_CLASSES = (3, 4, 5)  # changed too when the vegetation classes are asked for
# the defaults of the filters (terrio's, as PDAL's): the slope, and the height threshold - for PMF its
# initial distance, the first height step of its growing windows
DEFAULTS = {"smrf": {"slope": 0.15, "threshold": 0.5}, "csf": {"threshold": 0.5},
            "pmf": {"slope": 1.0, "threshold": 0.15}}
CLOUD_SUFFIXES = (".las", ".laz", ".ply", ".e57", ".ept", ".json")


def _raw(points) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None, np.ndarray | None]:
    """``(xyz, colours, intensity, classification)`` of a terrio point cloud as the file has them (colours as
    numbers of 8 or 16 bits, ``None`` where the file has none): :func:`_scale` makes colours of them."""
    d = points.to_dict()
    xyz = np.column_stack([np.asarray(d["x"], np.float64), np.asarray(d["y"], np.float64),
                           np.asarray(d["z"], np.float64)])
    colours = intensity = None
    if all(k in d for k in ("red", "green", "blue")):
        colours = np.column_stack([d["red"], d["green"], d["blue"]]).astype(np.float32)
    elif "intensity" in d:
        intensity = np.asarray(d["intensity"], np.float32)
    cls = np.asarray(d["classification"], np.uint8) if "classification" in d else None
    return xyz, colours, intensity, cls


def _scale(colours, intensity, sixteen: bool | None = None, span=None) -> np.ndarray | None:
    """8-bit colours of :func:`_raw`'s: 16-bit colours divided by 257 (``sixteen``: whether they are, else when any
    is above 255), else greys of the intensity stretched over ``span`` (``(low, high)``, else its own range). The
    tiles of a virtual cloud are scaled with the ``sixteen`` and ``span`` of all of them: no seams between tiles."""
    if colours is not None:
        c = colours.astype(np.float64)
        if sixteen if sixteen is not None else bool(c.size and c.max() > 255):
            c = c / 257.0
        return np.clip(np.round(c), 0, 255).astype(np.uint8)
    if intensity is not None:
        v = intensity.astype(np.float64)
        lo, hi = span if span is not None else ((float(v.min()), float(v.max())) if len(v) else (0.0, 1.0))
        grey = np.clip((v - lo) / max(hi - lo, 1e-12) * 255, 0, 255).astype(np.uint8)
        return np.repeat(grey[:, None], 3, axis=1)
    return None


def _arrays(points) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    """``(xyz, rgb, classification)`` of a terrio point cloud: colours from the 16-bit LAS
    colours, else grey from the intensity; ``None`` where the file has none."""
    xyz, colours, intensity, cls = _raw(points)
    return xyz, _scale(colours, intensity), cls


def read(source, max_points: int | None = None, classes=None, progress=None, bounds=None):
    """``(xyz, rgb, classification, crs)`` of a point cloud file or URL, in its own coordinates;
    ``max_points``: about that many (COPC and EPT read fewer octree levels, other files are
    thinned); ``classes``: only those classifications; ``bounds``: only within ``(x0, y0, x1, y1)``."""
    terrio = environment.load()
    progress = as_progress(progress)
    progress(0.0, f"Reading {Path(str(source)).name}")
    f = terrio.open_points(str(source))
    crs = f.crs or None
    kw = {}
    if max_points:
        kw["max_points"] = int(max_points)
    if classes:
        kw["classes"] = [int(c) for c in classes]
    if bounds:
        kw["bounds"] = tuple(float(v) for v in bounds)
    xyz, rgb, cls = _arrays(f.read(**kw))
    if max_points and len(xyz) > int(max_points):  # COPC and EPT give whole octree levels: thin the rest here
        keep = np.sort(np.random.default_rng(0).choice(len(xyz), int(max_points), replace=False))
        xyz, rgb, cls = xyz[keep], (None if rgb is None else rgb[keep]), (None if cls is None else cls[keep])
    progress(1.0, f"{len(xyz):,} points")
    return xyz, rgb, cls, crs


def _same_crs(a: str, b: str) -> bool:
    if a == b:
        return True
    try:
        from pyarchinit_photogrammetry.core.crs import to_pyproj

        return to_pyproj(a) == to_pyproj(b)
    except MemoryError:  # not a system that cannot be read
        raise
    except Exception:
        return False


def _to_chunk_crs(xyz, source_crs: str, chunk, name: str):
    """The points of the file ``name`` from ``source_crs`` into the CRS of ``chunk``. From the program 1.6.1 they carry
    no frame epoch for it: between two European frames (ETRF2014 or ETRF2020 and ETRF2000 - RDN2008, ETRS89 -) they go
    through ITRF2020 at the epoch of the survey of the chunk, and from or to ITRF2020 as the program converts the points
    of a chunk, with its warning; an older program converts them as before."""
    from pyarchinit_photogrammetry.core import crs as crs_mod

    try:
        from pyarchinit_photogrammetry.gnss.frames import Legacy
    except ImportError:  # a program before the reference frames and epochs (1.6.1)
        return crs_mod.transform_points(xyz, source_crs, chunk.crs)
    return crs_mod.transform_points(xyz, source_crs, chunk.crs, legacy=Legacy(f"the points of {name}", chunk))


@runtime.bounded
def import_cloud(doc, source, chunk=None, label: str | None = None, crs: str | None = None,
                 max_points: int | None = None, classes=None, progress=None, bounds=None):
    """The cloud of ``source`` as the dense cloud of a new chunk (its CRS the one of the file, or
    ``crs``, else local; internal frame from a round origin), or in place of the dense cloud of
    ``chunk``, which is kept as a version (the coordinates reprojected into the chunk CRS when the
    two are known and differ). Returns the chunk.

    The points that come back from the reprojection without numbers (outside what a projection
    takes) are never written: they are left out with their colours and classes, and how many is
    in the log and in ``chunk.meta["terrio_import"]`` (``not_transformed``, when above zero;
    ``points`` is how many were written). No point with numbers: a ``ValueError``, the chunk as it was.

    A virtual point cloud (a ``.vpc``, :mod:`.vpc`) comes in as one cloud of its tiles - those over ``bounds``
    only, when given (in the system of the tiles) -, each point with the number of its tile as the dimension
    ``tile``; the index is kept among the products of the chunk."""
    from pyarchinit_photogrammetry.core import crs as crs_mod

    progress = as_progress(progress)
    left_out = 0
    tile = names = None
    if str(source).lower().endswith(".vpc"):
        from . import vpc

        xyz, rgb, cls, file_crs, tile, names = vpc.read(source, bounds=bounds, max_points=max_points, classes=classes,
                                                        progress=progress.sub(0.0, 0.7))
    else:
        xyz, rgb, cls, file_crs = read(source, max_points, classes, progress.sub(0.0, 0.7), bounds=bounds)
    if not len(xyz):
        raise ValueError(f"{Path(str(source)).name}: no point")
    name = Path(str(source)).name
    source_crs = crs or file_crs
    if chunk is None:
        chunk = doc.add_chunk(label or name)
        chunk.crs = source_crs or crs_mod.LOCAL
        origin = np.floor(xyz.min(0))
        chunk.transform = np.eye(4)
        chunk.transform[:3, 3] = origin
        chunk.point_cloud = PointCloud(xyz - origin, rgb, classification=cls)
        chunk.meta["levelled"] = True
        chunk.meta["metric"] = True
    else:
        from pyarchinit_photogrammetry.core import versions

        if source_crs and crs_mod.is_local(chunk.crs):
            raise ValueError(f"{chunk.label} has no reference system and the file has one ({source_crs}): "
                             "import it into a new chunk")
        if source_crs and not _same_crs(source_crs, chunk.crs):
            progress(0.75, f"Reprojecting from {source_crs} to {chunk.crs}")
            xyz = np.asarray(_to_chunk_crs(xyz, source_crs, chunk, name), np.float64)
            moved = np.isfinite(xyz).all(axis=1)
            left_out = len(xyz) - int(moved.sum())
            if not moved.any():  # nothing to import: said before anything of the chunk is touched
                raise ValueError(t(
                    "{0}: nessuno dei suoi {1} punti si trasforma da {2} a {3} (il sistema del chunk): la nuvola non "
                    "e' stata importata",
                    "{0}: none of its {1} points can be transformed from {2} to {3} (the system of the chunk): the "
                    "cloud was not imported").format(name, num(len(xyz)), source_crs, chunk.crs))
            if left_out:  # never written without numbers: left out with their colours and classes, and counted
                log.warning("import of %s: %d points of %d not transformed from %s to %s, left out of the cloud of %s",
                            name, left_out, len(xyz), source_crs, chunk.crs, chunk.label)
                xyz, rgb, cls = xyz[moved], (None if rgb is None else rgb[moved]), (None if cls is None else cls[moved])
                tile = None if tile is None else tile[moved]
        old = chunk.product_path("point_cloud")
        if old is not None and old.exists():
            versions.keep_active(chunk, "point_cloud", move=True)
        chunk.point_cloud = PointCloud(chunk.to_internal(xyz), rgb, classification=cls)
    chunk.meta["point_cloud_source"] = f"terrio: {name}"
    chunk.meta["terrio_import"] = {"source": str(source), "points": int(len(xyz)), "crs": file_crs or "",
                                   "max_points": int(max_points or 0), "classes": [int(c) for c in classes or []]}
    if left_out:
        chunk.meta["terrio_import"]["not_transformed"] = left_out
    if tile is not None:
        _keep_tiles(chunk, source, tile, names)
    progress(1.0, f"{len(xyz):,} points in {chunk.label}")
    return chunk


def _keep_tiles(chunk, source, tile, names) -> None:
    """The tiles of a virtual cloud imported into ``chunk``: the dimension ``tile`` of its points, their files in
    what the project keeps of the import, the index among the products (its tiles by their full path)."""
    import json
    from datetime import datetime

    from . import products

    path = chunk.product_path("point_cloud")
    cloudfile.add_properties(path, {"tile": np.asarray(tile, np.float32)})
    used = np.unique(tile)
    chunk.meta.setdefault("terrio_values", {})["tile"] = {
        "source": str(source), "label": t("Tassello della nuvola virtuale", "Tile of the virtual cloud"),
        "band": 0, "points": int(len(tile)), "range": [float(used.min()), float(np.median(tile)), float(used.max())]
        if len(used) else None, "created": datetime.now().isoformat(timespec="seconds")}
    chunk.meta["terrio_import"]["tiles"] = [str(n) for n in names]
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    for f in data.get("features", []):  # the tiles by their full path: the index works from the chunk folder
        asset = (f.get("assets") or {}).get("data") or {}
        href = str(asset.get("href", ""))
        if href and "://" not in href and not Path(href).is_absolute():
            asset["href"] = str((Path(source).parent / href).resolve())
    pid = products.new_id("vpc")
    out = products.folder(chunk, "vpc") / f"{pid}.vpc"
    out.write_text(json.dumps(data), encoding="utf-8")
    products.add(chunk, "vpc", Path(source).stem, file=out, pid=pid,
                 params={"tiles": int(len(used)), "points": int(len(tile)), "source": str(source)})


@runtime.bounded
def ground(chunk, method: str = "smrf", cell: float = 1.0, slope: float | None = None,
           threshold: float | None = None, window: float | None = None, resolution: float = 1.0, rigidness: int = 3,
           noise: bool = False, vegetation: bool = False, progress=None) -> dict:
    """Ground (class 2) and other points (class 1) of the dense cloud, with PDAL's SMRF, CSF or
    PMF filters run by terrio. Only the points in classes 0, 1 and 2 change (and 3, 4 and 5 with
    ``vegetation``): every other class - buildings, walls and the other archaeological classes
    (64 and up), noise, the classes of an imported lidar - stays as it is, and so do the points
    labelled by hand. The points already classed as noise (7, 18) are left out of the filters.
    ``slope`` and ``threshold`` (PMF: its initial distance) default to those of the filter
    (:data:`DEFAULTS`). ``noise``: low noise (class 7) found first with ELM and left out;
    ``vegetation``: the other points get the ASPRS vegetation classes 3, 4 and 5 by their height
    above the nearest ground points (below 0.5 m, below 2 m, above) - also walls, sections and
    spoil heaps that are not classified otherwise. Returns the classes counted."""
    from pyarchinit_photogrammetry.ai.classify import keep_manual_labels
    from pyarchinit_photogrammetry.core.pointcloud import NOISE_CLASSES

    terrio = environment.load()
    progress = as_progress(progress)
    if method not in METHODS:
        raise ValueError(f"method {method!r}: one of {', '.join(METHODS)}")
    pc = chunk.point_cloud
    if pc is None:
        raise RuntimeError("build the dense cloud first")
    defaults = DEFAULTS[method]
    slope = float(defaults.get("slope", 0.15) if slope is None else slope)
    threshold = float(defaults.get("threshold", 0.5) if threshold is None else threshold)
    before = pc.classification.copy()
    manual = pc.manual if pc.manual is not None else np.zeros(len(pc), bool)
    changeable = np.isin(before, CHANGEABLE + (VEGETATION_CLASSES if vegetation else ())) & ~manual
    used = np.nonzero(~np.isin(before, NOISE_CLASSES))[0]  # the noise found before is neither ground nor surface
    progress(0.05, f"{method.upper()}: {len(pc):,} points")
    codes = before.copy()
    if len(used):
        world = chunk.to_world(pc.xyz[used])
        cloud = terrio.PointCloud.from_dict({"x": world[:, 0], "y": world[:, 1], "z": world[:, 2]})
        ignore = None
        if noise:
            cloud = cloud.elm(cell=max(float(cell), 1.0), threshold=1.0, classification=NOISE)
            ignore = f"Classification[{NOISE}:{NOISE}]"
        if method == "smrf":
            kw = {"cell": float(cell), "slope": slope, "threshold": threshold}
            if window:
                kw["window"] = float(window)
            cloud = cloud.smrf(ignore=ignore, ground_class=GROUND, other_class=OTHER, **kw)
        elif method == "csf":
            cloud = cloud.csf(resolution=float(resolution), rigidness=int(rigidness), threshold=threshold,
                              ignore=ignore, ground_class=GROUND, other_class=OTHER)
        else:
            kw = {"cell_size": float(cell), "slope": slope, "initial_distance": threshold}
            if window:
                kw["max_window_size"] = float(window)
            cloud = cloud.pmf(ignore=ignore, ground_class=GROUND, other_class=OTHER, **kw)
        progress(0.7, "Classes")
        found = np.asarray(cloud.to_dict()["classification"], np.uint8)
        if len(found) != len(used):
            raise RuntimeError(f"terrio returned {len(found)} points for {len(used)}")
        proposed = before.copy()
        proposed[used] = found
        codes[changeable] = proposed[changeable]
        if vegetation:
            progress(0.8, "Height above the ground")
            # above the ground points of the result: those found now and those of other classes kept as ground
            ground_cloud = terrio.PointCloud.from_dict({"x": world[:, 0], "y": world[:, 1], "z": world[:, 2],
                                                        "classification": codes[used]})
            hag = np.asarray(ground_cloud.hag_nn(ground_class=GROUND).to_dict()["height_above_ground"], np.float64)
            veg = np.full(len(used), VEGETATION[-1][1], np.uint8)
            for limit, code in reversed(VEGETATION[:-1]):
                veg[hag < limit] = code
            other = changeable[used] & (codes[used] == OTHER)
            codes[used[other]] = veg[other]
    keep_manual_labels(pc, codes)
    pc.classification = codes
    cloudfile.write(chunk, pc, cloudfile.read_extras(chunk.product_path("point_cloud")))  # the plugin's dimensions stay
    counts = {int(c): int(n) for c, n in zip(*np.unique(codes, return_counts=True))}
    kept = int((~changeable).sum())
    chunk.meta["terrio_ground"] = {"method": method, "cell": cell, "slope": slope, "threshold": threshold,
                                   "window": window, "resolution": resolution, "rigidness": rigidness,
                                   "noise": noise, "vegetation": vegetation, "kept": kept,
                                   "counts": {str(k): v for k, v in counts.items()}}
    progress(1.0, f"Ground: {counts.get(GROUND, 0):,} of {len(codes):,} points")
    return {"method": method, "counts": counts, "points": int(len(codes)), "changed": int((before != codes).sum()),
            "kept": kept, "labels": dict(chunk.meta.get("classes") or {})}


@runtime.bounded
def export_cloud(chunk, path, progress=None) -> Path:
    """The dense cloud in world coordinates written by terrio: E57 (``.e57``), an EPT dataset in
    the folder ``path`` (``ept.json`` inside) when ``path`` ends with ``.ept``, or LAS, LAZ, COPC
    (``.copc.laz``) and PLY. Colours and classes go with the points, and the values the plugin gave
    them (temperature, index...) as extra dimensions of their own."""
    from pyarchinit_photogrammetry.core import crs as crs_mod

    terrio = environment.load()
    progress = as_progress(progress)
    pc = chunk.point_cloud
    if pc is None:
        raise RuntimeError("build the dense cloud first")
    progress(0.1, f"{len(pc):,} points")
    world = chunk.to_world(pc.xyz)
    arrays = {"x": world[:, 0], "y": world[:, 1], "z": world[:, 2], "classification": pc.classification}
    if pc.rgb is not None:
        colours = pc.rgb.astype(np.uint16) * 257
        arrays.update({"red": colours[:, 0], "green": colours[:, 1], "blue": colours[:, 2]})
    path = Path(path)
    for name, values in cloudfile.read_extras(chunk.product_path("point_cloud")).items():
        arrays.setdefault(name, np.asarray(values, np.float32))
    cloud = terrio.PointCloud.from_dict(arrays, crs=None if crs_mod.is_local(chunk.crs) else chunk.crs)
    progress(0.4, f"Writing {path.name}")
    if path.suffix.lower() == ".ept" or path.name == "ept.json":
        folder = path if path.suffix.lower() == ".ept" else path.parent
        folder.mkdir(parents=True, exist_ok=True)
        cloud.write(str(folder / "ept.json"))
        progress(1.0, f"EPT in {folder}")
        return folder
    path.parent.mkdir(parents=True, exist_ok=True)
    cloud.write(str(path))
    progress(1.0, str(path))
    return path
