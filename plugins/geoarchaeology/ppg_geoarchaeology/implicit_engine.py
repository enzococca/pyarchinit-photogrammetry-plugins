"""The implicit 3D model of the ground: scalar fields fitted by LoopStructural, painted by us.

This file runs only in the worker (:mod:`implicit_worker`), never in the program's process: it
works on plain arrays and knows nothing of the chunk. :func:`run` takes the job (described in
:mod:`implicit_worker`) and the DEM and returns a :class:`Result`.

The fields
    Every series is one scalar field of LoopStructural. A series in ``depth`` space is fitted on
    ``z - DEM(x, y)`` (contacts that follow the ground), one in ``elevation`` space on ``z``. In both
    the vertical is exaggerated by ``k`` (:func:`vertical_scale`), or a layer thinner than an element
    disappears. The values of the contacts are as far apart as the boreholes say they are
    (:func:`contact_values`), so the field grows upwards at about one unit per scaled metre and
    ``(value - field) / (gain k)`` is a distance in metres, positive under the contact. A series of one
    contact has no gradient of its own: a normal is added at the mean of its points
    (:func:`plane_normal`), and so for a series whose positions do not make a plane. The box of a field
    holds each contact over the whole grid (:func:`series_box`); beyond it the field goes on along
    its gradient.

    Fields and data stay independent of each other. The fills of a cut are ordered by rasters of depth
    (:class:`FillTops`), not by a field.

Cuts
    A cut is not a field: a smooth field cannot draw a thin shape from one to three measures. It is a
    plan, a boolean raster (:func:`cut_plan`), and an explicit floor on it, ``z = opening - s(x, y) P(t)``
    (:func:`floors`): ``opening`` where the cut opens, the ground or, under a cover, the top of the first
    fill each hole meets; ``t`` the distance from the edge of the plan over the local half width, ``P`` the
    profile of the cut, ``s`` the measured depths over ``P``, spread by inverse distance, so the floor
    passes through its measures. A row by the edge says how steep the wall is, not how deep the middle
    goes: it takes no part in ``s`` as soon as another row stands away from the edge. Few holes cannot
    tell the shape of a floor: the volume of a cut comes with the three profiles (``volume_range``). Only
    a cut with rows marked ``wall``, which bends back under the ground, is a field of LoopStructural in a
    box of its own (:func:`wall_field`).

The painter (:func:`paint`)
    LoopStructural's stratigraphic column is not used. The column is walked from the bottom up
    keeping, for every entry so far, the signed function of the *cumulative* set "this unit and
    those below it":

    * a layer takes what is under its top and nobody has taken yet: ``max(phi, s_unit)``;
    * a cut clears its inside in every set painted so far: ``min(phi_j, -s_cut)``;
    * a fill takes what is inside its cut and under its top: ``max(phi, min(s_fill, s_cut))``; the
      youngest fill of a cut with no layer over it takes all that is left of the cut;
    * the highest layer takes everything left under the DEM (its top is the ground, whatever its
      contacts say; a fill over it stays inside its cut), and so does the unit at the top of the column;
    * a field keeps a thickness where a unit is not: ``absent`` gives the columns without it. There it takes
      nothing: its voxels go to the nearest layer above it that is there, if one is in its series, and the
      top of the layer under it stays where its own boreholes put it; otherwise to the layer under it, the
      two with one top. Fills and the inside of cuts neither give nor take;
    * a unit whose base is marked erosional clears, in every set painted so far, what lies above that base,
      as a cut with no edge would: ``min(phi_j, s_base)``. The unit marked (and those younger) take that
      space, whatever the older fields say there.

    So no two units overlap by construction, and every voxel under the DEM belongs to one unit.

Unconformities and faults (:func:`run`)
    ``unconformities`` marks the base of a unit as ``erode`` (it cuts down into the older units: an
    erosional channel, colluvium on an eroded surface) or ``onlap`` (younger deposits lap onto an older
    surface). The series are split at a mark, so the deposits above and below it are fields of their own and
    need not be parallel. The base of an erosion is one more contact of the field of the marked unit, its
    points the top of the first older unit each borehole under the marked unit meets; its value is an
    unconformity of LoopStructural on that field (``add_unconformity``). An onlap surface is the top of the
    first older unit (``add_onlap_unconformity`` on its series). The painter does the rest (see above): an
    onlap is already its rule, younger units taking only what is left over the older ones.

    ``faults`` are surfaces from a trace on the ground, a dip and a throw (estimated from the contacts on
    both sides when not given): faults of LoopStructural with the whole throw on the hanging wall
    (:func:`fault_rows`), in the model of every series they displace, before it. A fault ``sealed_by`` a
    unit displaces only what is older; the series are split at that unit too. Cuts and fills are not
    displaced. ``info["relations"]`` says what cuts what (``get_feature_relations``), ``info["faults"]`` the
    throw used, the offsets of the contacts in the data and in the model (``evaluate_feature_block_value``: a
    contact on one side of the fault extended across it), and the warnings check these against the column.

The solver and the verification
    :class:`Solver`: the Python solver of loop-interpolation or its native core, a precision in metres as
    the stop of the solve. :func:`verification` gives the misfit of each contact and orientation and the
    rows LoopStructural dropped (``verification_report``).

Solids (:func:`solids`)
    The function of a unit is ``min(phi_j, -phi_below, ground)``: the function of its top, the
    opposite of the function of the unit under it, and the ground. Two neighbouring units therefore
    change sign on the very same function, with the very same values at the voxels, and marching
    cubes puts their two surfaces at the same position: no gap and no smoothing of labels, which
    would shrink thin units and round the corners of a cut. Outside the box the function is the mirror
    of the last voxel, so a solid closes exactly on the face of the box.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field

import numpy as np

NELEMENTS = 20000
FOLDS = 12
SEED = 20261030
K_MIN, K_MAX = 1.0, 40.0
ELEMENTS_PER_UNIT = 3  # the thinnest unit spans at least these many elements
MAX_VOXELS = 60_000_000  # float32 arrays of it, one per unit
BIG = 1000.0  # a signed function far from its zero (metres)
BATCH = 2_000_000  # points evaluated at a time
JACKKNIFE_CELLS = 40_000  # columns of the rasters of the variance
COLUMN_SAMPLES = 256  # heights looked at along a column for a crossing
COLLINEAR = 0.05  # positions spread across their line less than this share of its length do not make a plane
CUT_ELEMENTS = 120_000  # at most these many elements for the field of a cut with walls
PROFILES = {"flat": lambda t: 1.0 - (1.0 - np.minimum(t / 0.25, 1.0)) ** 2,  # steep walls, flat floor
            "bowl": lambda t: 1.0 - (1.0 - t) ** 3,
            "v": lambda t: t}
RIM_T = 0.25  # rows nearer the edge than this share of the half width do not tell the depth of the floor
P_MIN = 0.25  # with only such rows, the profile at a row counts as this much: its depth at most x4 in the middle
IDW_BATCH = 100_000  # cells of a plan at a time
SOLVERS = ("auto", "python", "native")  # auto: the native core of loop-interpolation when it is there
BENCH_ELEMENTS = 100_000  # elements of the field of the benchmark of the solvers
FAULT_POINTS = 40  # at most these many positions along the trace of a fault
FAULT_LEVELS = 6  # heights of the surface of a fault under each position of its trace
OFFSET_SEEN = 0.25  # metres: an offset of a contact across a fault smaller than this is not one
BASE = "base of "  # the name of the surface of an erosion: the base of the unit marked
GROUND = "\x00ground"  # the ground at the boreholes, the upper contact of the base of an erosion alone


def versions() -> dict:
    """The versions of the libraries of the worker, for the report of a run."""
    import importlib.metadata as md
    import platform

    out = {"python": platform.python_version()}
    for key, package in (("loopstructural", "LoopStructural"), ("numpy", "numpy"), ("pandas", "pandas"),
                         ("scikit-image", "scikit-image"), ("loop-interpolation", "loop-interpolation"),
                         ("loop-interpolation-core", "loop-interpolation-core")):
        try:
            out[key] = md.version(package)
        except Exception:  # noqa: BLE001 - a version is not worth a failure
            out[key] = ""
    return out


LOOP_NEEDED = (1, 12)  # the minor version of LoopStructural the checks, the marks and the solvers are made for


def loop_version() -> str:
    """The version of LoopStructural of this Python ("" when there is none)."""
    import importlib.metadata as md

    try:
        return md.version("LoopStructural")
    except md.PackageNotFoundError:
        return ""


def loop_recent(version: str) -> bool:
    """``version`` is a LoopStructural 1.12.x: the verification, the relations, the unconformities, the faults,
    the native solver and the precision need its API."""
    try:
        return tuple(int(p) for p in str(version).split(".")[:2]) == LOOP_NEEDED
    except ValueError:
        return False


def native_available() -> bool:
    """The native core of loop-interpolation (``loop-interpolation[native]``) is installed: looked up, not
    imported (LoopStructural imports it at the first native solve)."""
    import importlib.util

    try:
        return importlib.util.find_spec("loop_interpolation_core") is not None
    except (ImportError, ValueError):
        return False


class Solver:
    """How the fields are solved in a run, and what each solve did.

    ``choice``: ``python`` the conjugate gradient of loop-interpolation (LoopStructural's default),
    ``native`` the native core (low memory, several times faster), ``auto`` the native core when it is
    installed. A native solve that fails or does not converge is done again in Python, and the record
    says why. ``precision`` (metres, None by default): the conjugate gradient stops when the surfaces
    of the field are estimated within it of the converged ones (``position_tolerance`` of
    LoopStructural 1.12) instead of on its residual; only the Python solver has this stop, so a
    precision asks for it. The fields are fitted in coordinates where the vertical is stretched by
    ``k`` >= 1: a distance there is never shorter than in the world, so the precision holds in metres
    in every direction (it is an estimate of the solver error, not of the error of the model)."""

    def __init__(self, choice: str = "python", precision: float | None = None):
        choice = str(choice or "python")
        if choice not in SOLVERS:
            raise ValueError(f"unknown solver: {choice} ({', '.join(SOLVERS)})")
        if precision is not None and not float(precision) > 0:
            raise ValueError(f"the precision must be a positive length: {precision}")
        self.choice = choice
        self.precision = None if precision is None else float(precision)
        self.records: list = []

    def wanted(self) -> tuple[str, str | None]:
        """The solver to try first, and why it is not the one asked for (None when it is)."""
        if self.precision is not None:
            return "python", ("precision" if self.choice == "native" else None)
        if self.choice == "python":
            return "python", None
        if native_available():
            return "native", None
        return "python", ("not_installed" if self.choice == "native" else None)

    def summary(self) -> dict:
        """What :func:`run` reports: the solver asked for, the one each field used, the time."""
        used = sorted({r["solver"] for r in self.records})
        return {"choice": self.choice, "precision": self.precision, "used": used,
                "native_available": native_available(), "fields": list(self.records),
                "seconds": round(sum(r["seconds"] for r in self.records), 3),
                "fallbacks": [r for r in self.records if r.get("fallback")]}


SOLVER = Solver()  # the one of the run in progress (run() sets it): the worker runs one job


# ---------------------------------------------------------------------- the frame
class Grid:
    """The raster of the job: north up, ``(x0, y0)`` the top-left corner, as ``surfaces.Grid``."""

    def __init__(self, spec: dict):
        self.x0, self.y0, self.cell = float(spec["x0"]), float(spec["y0"]), float(spec["cell"])
        self.width, self.height = int(spec["width"]), int(spec["height"])

    @property
    def xs(self) -> np.ndarray:
        return self.x0 + (np.arange(self.width) + 0.5) * self.cell

    @property
    def ys(self) -> np.ndarray:
        return self.y0 - (np.arange(self.height) + 0.5) * self.cell

    def cell_of(self, x, y) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Rows and columns of the cells of points, the nearest cell for a point off the raster, and
        whether the point is on the raster."""
        row = np.floor((self.y0 - np.asarray(y, dtype=np.float64)) / self.cell).astype(int)
        col = np.floor((np.asarray(x, dtype=np.float64) - self.x0) / self.cell).astype(int)
        within = (row >= 0) & (row < self.height) & (col >= 0) & (col < self.width)
        return np.clip(row, 0, self.height - 1), np.clip(col, 0, self.width - 1), within

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.x0, self.y0 - self.height * self.cell, self.x0 + self.width * self.cell, self.y0


class Dem:
    """The DEM read at any point: bilinear on the cell centres, the cells without a value taking
    the nearest one (a borehole just outside the mask keeps its depth, nothing is drawn there)."""

    def __init__(self, grid: Grid, values: np.ndarray):
        from scipy import ndimage

        self.grid = grid
        self.values = np.asarray(values, dtype=np.float64)
        if self.values.shape != (grid.height, grid.width):
            raise ValueError(f"the DEM is {self.values.shape}, the grid {(grid.height, grid.width)}")
        self.mask = np.isfinite(self.values)
        if not self.mask.any():
            raise ValueError("the DEM has no cell with a value")
        index = ndimage.distance_transform_edt(~self.mask, return_distances=False, return_indices=True)
        self.filled = self.values[tuple(index)]

    def at(self, x, y) -> np.ndarray:
        g = self.grid
        col = np.clip((np.asarray(x, dtype=np.float64) - g.x0) / g.cell - 0.5, 0, g.width - 1)
        row = np.clip((g.y0 - np.asarray(y, dtype=np.float64)) / g.cell - 0.5, 0, g.height - 1)
        c0, r0 = np.minimum(col.astype(int), max(g.width - 2, 0)), np.minimum(row.astype(int), max(g.height - 2, 0))
        c1, r1 = np.minimum(c0 + 1, g.width - 1), np.minimum(r0 + 1, g.height - 1)
        fc, fr = col - c0, row - r0
        top = self.filled[r0, c0] * (1 - fc) + self.filled[r0, c1] * fc
        low = self.filled[r1, c0] * (1 - fc) + self.filled[r1, c1] * fc
        return top * (1 - fr) + low * fr

    def slope(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        """dz/dx and dz/dy (east, north) of the bilinear surface around a point."""
        h = self.grid.cell
        x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
        return (self.at(x + h, y) - self.at(x - h, y)) / (2 * h), (self.at(x, y + h) - self.at(x, y - h)) / (2 * h)


def vertical_scale(thinnest: float | None, extent, nelements: int = NELEMENTS) -> float:
    """The exaggeration ``k`` of the vertical that gives the thinnest unit (mean thickness, m)
    :data:`ELEMENTS_PER_UNIT` elements, in a box of ``extent`` (dx, dy, dz in metres).

    Elements are cubes of side ``h = (dx dy dz k / n) ** (1/3)`` in the scaled box, and the unit
    spans ``t k``: from ``t k = 3 h`` follows ``k = sqrt(27 dx dy dz / (n t^3))``."""
    if not thinnest or thinnest <= 0:
        return K_MIN
    dx, dy, dz = (max(float(v), 1e-6) for v in extent)
    k = math.sqrt(ELEMENTS_PER_UNIT ** 3 * dx * dy * dz / (nelements * thinnest ** 3))
    return float(min(max(k, K_MIN), K_MAX))


def scaled_normal(normal, k: float, slope=(0.0, 0.0)) -> np.ndarray:
    """A world normal in the fitted coordinates ``(x, y, (z - D(x, y)) k)``.

    Normals change with the inverse transpose of the Jacobian of the map, not with the map: a plane
    dipping d degrees has a scaled dip of ``atan(k tan d)``, steeper, while multiplying nz by k would
    make it shallower. ``slope`` is (dD/dx, dD/dy), zero in elevation space. The result is a unit vector
    on the same side of the surface as ``normal``."""
    n = np.asarray(normal, dtype=np.float64).reshape(-1, 3)
    out = np.column_stack([n[:, 0] + slope[0] * n[:, 2], n[:, 1] + slope[1] * n[:, 2], n[:, 2] / k])
    length = np.linalg.norm(out, axis=1, keepdims=True)
    return out / np.where(length > 0, length, 1.0)


def fit_plane(points: np.ndarray, weights: np.ndarray | None = None) -> tuple[np.ndarray, bool]:
    """``(a, b, c)`` of ``z = a x + b y + c`` through ``points`` (N, 3), and whether their positions
    make a plane. Positions that do not, along a line or at one place, give the horizontal: a small
    difference between two close holes must not tilt a whole site."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    w = np.ones(len(pts)) if weights is None else np.asarray(weights, dtype=np.float64)
    mean = np.average(pts, axis=0, weights=w)
    centred = pts - mean
    level = np.array([0.0, 0.0, mean[2]])
    if len(pts) < 3:
        return level, False
    spread = np.linalg.svd(centred[:, :2] * np.sqrt(w)[:, None], compute_uv=False) / math.sqrt(float(w.sum()))
    if spread[0] < 1e-6 or spread[1] < COLLINEAR * spread[0]:
        return level, False
    root = np.sqrt(w)[:, None]
    (a, b), *_rest = np.linalg.lstsq(centred[:, :2] * root, centred[:, 2:] * root, rcond=None)
    a, b = float(a[0]), float(b[0])
    return np.array([a, b, mean[2] - a * mean[0] - b * mean[1]]), True


def plane_normal(points: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """The upward normal of :func:`fit_plane`: the vertical when the positions make no plane."""
    (a, b, _c), _plane = fit_plane(points, weights)
    n = np.array([-a, -b, 1.0])
    return n / np.linalg.norm(n)


def _upward(normal) -> tuple[np.ndarray, bool]:
    """A normal pointing up, and whether it had to be turned round."""
    n = np.asarray(normal, dtype=np.float64)
    return (-n, True) if n[2] < 0 else (n, False)


@dataclass
class Result:
    """What :func:`run` returns: ``labels`` (rows, cols, nz; -1 air, else an index of ``units``; ``k``
    = 0 is the lowest voxel); per unit its top (raster), the jackknife variance when the unit is a
    contact of a series, its solid (vertices in world metres, faces) and its volume."""

    units: list
    labels: np.ndarray
    tops: dict = field(default_factory=dict)
    variance: dict = field(default_factory=dict)
    solids: dict = field(default_factory=dict)
    volumes: dict = field(default_factory=dict)
    loo: dict = field(default_factory=dict)
    info: dict = field(default_factory=dict)


# ---------------------------------------------------------------------- the data of a job
def contact_table(job: dict) -> list:
    """The contacts as ``(unit, x, y, z, weight, hole)``; a row without a hole has one by its position."""
    out = []
    for row in job.get("contacts") or ():
        unit, x, y, z = row[0], float(row[1]), float(row[2]), float(row[3])
        weight = float(row[4]) if len(row) > 4 and row[4] is not None else 1.0
        hole = row[5] if len(row) > 5 and row[5] is not None else f"{x:.3f},{y:.3f}"
        out.append((str(unit), x, y, z, weight, str(hole)))
    return out


def check_column(job: dict) -> list:
    """The column as ``(unit, kind)`` top-down, after the checks the painter relies on."""
    column = [(str(e["unit"]), str(e.get("kind", "layer"))) for e in job["column"]]
    names = [u for u, _k in column]
    if len(set(names)) != len(names):
        raise ValueError(f"a unit is twice in the column: {names}")
    for unit, kind in column:
        if kind not in ("layer", "cut", "fill"):
            raise ValueError(f"unknown kind of unit {unit}: {kind}")
    if not column or column[0][1] == "cut":
        raise ValueError("the top of the column must be a unit with material, not a cut")
    if not any(kind == "layer" for _u, kind in column):
        raise ValueError("the column has no layer")
    fills = {str(a): str(b) for a, b in (job.get("fills") or {}).items()}
    for unit, kind in column:
        if kind == "fill":
            cut = fills.get(unit)
            if cut is None or cut not in names or dict(column)[cut] != "cut":
                raise ValueError(f"the fill {unit} has no cut in the column")
            if names.index(cut) < names.index(unit):
                raise ValueError(f"the fill {unit} is under its cut {cut} in the column")
    return column


def thinnest_unit(contacts: list, column: list, dem: "Dem | None" = None) -> float | None:
    """The smallest mean thickness of a unit, from the holes that see its top and what comes next. A
    thin unit between the ground and the first contact of a hole counts too (``dem``)."""
    order = {u: i for i, (u, _k) in enumerate(column)}
    names = [u for u, _k in column]
    holes: dict = {}
    for unit, x, y, z, _w, hole in contacts:
        if unit in order:
            holes.setdefault(hole, []).append((order[unit], z, unit, x, y))
    seen: dict = {}
    for rows in holes.values():
        rows.sort()
        for (_i, z_a, unit, _x, _y), (_j, z_b, *_rest) in zip(rows, rows[1:]):
            if z_a > z_b:
                seen.setdefault(unit, []).append(z_a - z_b)
        first, z_first, _unit, x, y = rows[0]
        if dem is not None and first > 0:
            depth = float(dem.at(np.array([x]), np.array([y]))[0]) - z_first
            if depth > 0:
                seen.setdefault(names[first - 1], []).append(depth)
    means = [float(np.mean(v)) for v in seen.values()]
    return min(means) if means else None


def column_contradictions(contacts: list, column: list) -> int:
    """How many boreholes show two units in the opposite order of the column."""
    order = {u: i for i, (u, _k) in enumerate(column)}
    holes: dict = {}
    for unit, _x, _y, z, _w, hole in contacts:
        if unit in order and hole is not None:  # a spot height or a row of a file stands alone
            holes.setdefault(hole, []).append((order[unit], z))
    count = 0
    for rows in holes.values():
        rows.sort()
        heights = [z for _i, z in rows]
        if any(a < b - 1e-9 for a, b in zip(heights, heights[1:])):
            count += 1
    return count


class Frame:
    """The voxels of the job: ``nz`` layers of ``dz`` from ``zmin``, on the DEM's grid. ``under`` are
    those below the DEM, ``evaluated`` these and the one above each column (for the crossing there)."""

    def __init__(self, job: dict, dem: np.ndarray):
        self.grid = Grid(job["grid"])
        self.dem = Dem(self.grid, dem)
        self.zmin, self.zmax, self.dz = float(job["zmin"]), float(job["zmax"]), float(job["dz"])
        if self.zmax <= self.zmin or self.dz <= 0:
            raise ValueError(f"bad vertical range: {self.zmin} to {self.zmax} by {self.dz}")
        self.nz = max(int(math.ceil((self.zmax - self.zmin) / self.dz - 1e-9)), 1)
        self.shape = (self.grid.height, self.grid.width, self.nz)
        total = self.shape[0] * self.shape[1] * self.shape[2]
        if total > MAX_VOXELS:
            raise MemoryError(f"Unable to allocate {total} voxels: at most {MAX_VOXELS}")
        self.zc = self.zmin + (np.arange(self.nz) + 0.5) * self.dz
        self.under = self.zc[None, None, :] < np.where(self.dem.mask, self.dem.values, -np.inf)[:, :, None]
        self.evaluated = self.under.copy()
        self.evaluated[:, :, 1:] |= self.under[:, :, :-1]

    def points(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """World coordinates of the voxels of ``evaluated``, in the order of a boolean index."""
        r, c, k = np.nonzero(self.evaluated)
        return self.grid.xs[c], self.grid.ys[r], self.zc[k]

    def volume(self, values: np.ndarray, fill: float = -BIG) -> np.ndarray:
        """A 3-D array from the values at the voxels of ``evaluated``."""
        out = np.full(self.shape, fill, dtype=np.float32)
        out[self.evaluated] = values
        return out

    def ground(self) -> np.ndarray:
        """Height under the DEM (m) of every voxel, negative above it and outside the mask."""
        g = self.dem.values[:, :, None] - self.zc[None, None, :]
        return np.where(self.dem.mask[:, :, None], g, -self.grid.cell).astype(np.float32)


# ---------------------------------------------------------------------- the fields
def _geological_model():
    """LoopStructural's class, imported at the first use: the stub of pyvista is the worker's job."""
    from LoopStructural import GeologicalModel

    return GeologicalModel


@dataclass
class Fitted:
    """A solved field: its coordinates, and the value and the gain of its contacts."""

    feature: object
    space: str
    k: float
    dem: Dem
    zlo: float  # the scaled limits of its box
    zhi: float
    values: dict = field(default_factory=dict)
    gain: float = 1.0  # growth per scaled metre; 0 for a cut, which does not grow upwards
    model: object = None  # the model of LoopStructural that holds the feature (with its faults)
    data: list = field(default_factory=list)  # the rows of the data frame of the feature
    tags: list = field(default_factory=list)  # per row: ("contact", i) / ("orientation", i) of the job, else None
    name: str = ""  # the name of the feature in its model
    faults: list = field(default_factory=list)  # the names of the faults that displace it
    erosion: "Fitted | None" = None  # the field that holds the erosional base of a unit (this one), when it does

    def coordinate(self, x, y, z) -> np.ndarray:
        z = np.asarray(z, dtype=np.float64)
        return (z - self.dem.at(x, y) if self.space == "depth" else z) * self.k

    def evaluate(self, x, y, scaled) -> np.ndarray:
        """The field at scaled heights; beyond its box it goes on from the edge of the box along its
        gradient, so a voxel out of the box stays on the side of the contacts it is on."""
        x, y, scaled = np.broadcast_arrays(np.asarray(x, np.float64), np.asarray(y, np.float64), np.asarray(scaled))
        kept = np.clip(scaled.ravel(), self.zlo, self.zhi)
        pts = np.column_stack([x.ravel(), y.ravel(), kept])
        out = np.empty(len(pts), dtype=np.float64)
        for start in range(0, len(pts), BATCH):
            out[start:start + BATCH] = _raw(self.feature, "evaluate_value", pts[start:start + BATCH])
        return (out + self.gain * (scaled.ravel() - kept)).reshape(x.shape)

    def at(self, x, y, z) -> np.ndarray:
        return self.evaluate(x, y, self.coordinate(x, y, z))


COLUMNS = ["X", "Y", "Z", "val", "interface", "nx", "ny", "nz", "gx", "gy", "gz", "w"]


def _raw(feature, method: str, points):
    """``feature.<method>(points)`` everywhere, also where a region of LoopStructural (the side of an
    unconformity) would give NaN: the painter does the truncation itself."""
    if getattr(feature, "regions", None):
        return getattr(feature, method)(points, ignore_regions=True)
    return getattr(feature, method)(points)


@dataclass
class Built:
    """A model of LoopStructural with its features by name, solved."""

    model: object
    features: dict


def _block_fault():
    """The displacement of a fault of the site: the whole throw on the hanging wall, none on the footwall,
    whatever the distance from the fault (a site is small beside a fault)."""
    from LoopStructural.modelling.features.fault import FaultDisplacement, Ones, Zeros

    return FaultDisplacement(hw=Ones(), fw=Zeros(), scale=1.0)


def _build(lo, hi, steps: list, nelements: int, solver: str, precision: float | None) -> Built:
    import pandas as pd

    frames = []
    for step in steps:
        if step[0] in ("foliation", "fault"):
            data = pd.DataFrame(step[2], columns=COLUMNS, dtype=float)
            data["feature_name"] = step[1]
            frames.append(data)
    model = _geological_model()(np.asarray(lo, dtype=float), np.asarray(hi, dtype=float))
    model.data = pd.concat(frames, ignore_index=True)
    options = {"solver": "native"} if solver == "native" else {}
    if precision is not None:
        options["position_tolerance"] = float(precision)
    features: dict = {}
    for step in steps:
        if step[0] == "fault":
            spec = step[3]
            features[step[1]] = model.create_and_add_fault(
                step[1], float(spec["displacement"]), nelements=int(nelements), fault_slip_vector=spec["slip"],
                faultfunction=_block_fault(), **options)
        elif step[0] == "foliation":
            faults = [features[f] for f in (step[3] if len(step) > 3 else ())]
            features[step[1]] = model.create_and_add_foliation(step[1], nelements=int(nelements), faults=faults,
                                                               **options)
    for step in steps:  # solved now, in the order they were added (a fault before what it displaces)
        if step[0] in ("foliation", "fault"):
            feature = features[step[1]]
            if getattr(feature, "builder", None) is not None:
                feature.builder.up_to_date()
            if solver == "native":
                for part in ([feature[i] for i in range(3)] if step[0] == "fault" else [feature]):
                    report = getattr(getattr(part, "interpolator", None), "latest_native_report", None) or {}
                    if report and not report.get("converged", False):
                        raise RuntimeError(f"the native solver did not converge on {step[1]}: "
                                           f"{report.get('iterations')} iterations")
    return Built(model, features)


def build_model(lo, hi, steps: list, nelements: int, solver: Solver | None = None) -> Built:
    """A model of LoopStructural in the box ``lo``-``hi``, solved: ``steps`` are ``("fault", name, rows,
    {"displacement", "slip"})`` and ``("foliation", name, rows, [faults that displace it])``, rows of the
    data frame (dictionaries), in the order of the events (a fault before what it displaces). The solve
    goes by ``solver`` (the run's): the native core first when it is asked for and there, the Python
    solver after a native solve that fails; the record of each solve goes in ``solver.records``."""
    import time

    solver = solver if solver is not None else SOLVER
    first, why = solver.wanted()
    names = [s[1] for s in steps if s[0] in ("foliation", "fault")]
    t0 = time.perf_counter()
    record = {"fields": names, "solver": first, "fallback": why, "elements": int(nelements),
              "position_tolerance": solver.precision}
    try:
        built = _build(lo, hi, steps, nelements, first, solver.precision)
    except Exception as exc:  # noqa: BLE001 - a native solve that fails is done again in Python
        if first != "native":
            raise
        record.update(solver="python", fallback=f"{type(exc).__name__}: {str(exc)[:300]}")
        built = _build(lo, hi, steps, nelements, "python", solver.precision)
    record["seconds"] = round(time.perf_counter() - t0, 3)
    solver.records.append(record)
    return built


def _peak_mb() -> float | None:
    """The peak resident memory of this process so far, in MB (None where the system does not say: Windows)."""
    try:
        import resource
    except ImportError:
        return None
    peak = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return round(peak / (1024.0 * 1024.0) if sys.platform == "darwin" else peak / 1024.0, 1)


def benchmark(solver: str = "python", nelements: int = BENCH_ELEMENTS) -> dict:
    """One field of a synthetic case solved with ``solver`` (``python`` or ``native``): 36 boreholes on a
    100 m square, three contacts on a gentle dome, the box 20 m deep. The time of the solve, the peak memory
    of the process before and after it (one solver per process, else the second inherits the peak of the
    first), and the misfit of the contacts (the two solvers must give the same field)."""
    import time

    if solver not in ("python", "native"):
        raise ValueError(f"the benchmark compares python and native, not {solver}")
    rows = []
    for x in np.linspace(5.0, 95.0, 6):
        for y in np.linspace(5.0, 95.0, 6):
            dome = 1.5 * np.exp(-((x - 50.0) ** 2 + (y - 50.0) ** 2) / 1200.0)
            for value, z in ((2.0, 15.0), (1.0, 10.0), (0.0, 5.0)):
                rows.append(_row(float(x), float(y), float(z + dome), val=value))
    rows.append(_row(50.0, 50.0, 16.5, normal=(0.0, 0.0, 1.0)))
    before = _peak_mb()
    record = Solver(solver)
    if solver == "native" and not native_available():
        return {"solver": solver, "available": False}
    t0 = time.perf_counter()
    built = build_model([0.0, 0.0, 0.0], [100.0, 100.0, 20.0], [("foliation", "bench", rows)], nelements, record)
    seconds = time.perf_counter() - t0
    feature = built.features["bench"]
    points = np.array([[r["X"], r["Y"], r["Z"]] for r in rows if "val" in r])
    values = np.array([r["val"] for r in rows if "val" in r])
    misfit = float(np.sqrt(np.mean((feature.evaluate_value(points) - values) ** 2)))
    done = record.records[-1]
    return {"solver": done["solver"], "asked": solver, "available": True, "fallback": done.get("fallback"),
            "elements": int(nelements), "seconds": round(seconds, 2), "peak_mb_before": before,
            "peak_mb": _peak_mb(), "misfit": round(misfit, 5)}


def _solve(name: str, rows: list, lo, hi, nelements: int):
    """A foliation of LoopStructural from rows of the data frame (dictionaries), solved."""
    return build_model(lo, hi, [("foliation", name, rows)], nelements).features[name]


def _row(x, y, z, val=None, normal=None, gradient=None, weight=1.0, interface=None) -> dict:
    row = {"X": x, "Y": y, "Z": z, "w": weight}
    if val is not None:
        row["val"] = val
    if interface is not None:
        row["interface"] = interface
    if normal is not None:
        row["nx"], row["ny"], row["nz"] = (float(v) for v in normal)
    if gradient is not None:
        row["gx"], row["gy"], row["gz"] = (float(v) for v in gradient)
    return row


def _monotonic(values: dict, order: list, step: float) -> dict:
    """The contact values strictly decreasing down the column: the means of two contacts seen in
    different boreholes can come out inverted, and a field cannot honour that."""
    out, last = {}, None
    for unit in order:
        if unit not in values:
            continue
        out[unit] = values[unit] if last is None else min(values[unit], last - step)
        last = out[unit]
    return out


def contact_values(seen: list, unit_of: np.ndarray, scaled: np.ndarray, holes: np.ndarray, planes: dict,
                   centres: dict) -> tuple[dict, list]:
    """The value of each contact: how far apart the contacts are, measured in the boreholes that see two
    of them, by least squares, so that a contact seen in few holes keeps its distance from its
    neighbours wherever those holes are (means over different boreholes mix the distance with the
    dip of the site). Returns the values and the contacts that share no hole with the main group: those
    are placed by the plane of the best-seen contact, at their own position."""
    index = {u: i for i, u in enumerate(seen)}
    measured: dict = {}
    for hole in np.unique(holes):
        here = holes == hole
        heights = sorted((index[u], float(np.mean(scaled[here & (unit_of == u)]))) for u in set(unit_of[here].tolist()))
        for (a, z_a), (b, z_b) in zip(heights, heights[1:]):
            measured.setdefault((a, b), []).append(z_a - z_b)
    # a distance that stays the same from hole to hole counts more than one that wanders: else a thick,
    # erratic unit moves the contact next to it (Sultan: 0.63 m of leave-one-out on US 3 against 0.33 m)
    spread = {pair: float(np.var(d)) / len(d) for pair, d in measured.items() if len(d) > 1}
    usual = float(np.median(list(spread.values()))) if spread else 1.0
    least = max(1e-6 * (float(np.ptp(scaled)) ** 2 + 1.0), 1e-9)
    pairs = [(a, b, float(np.mean(d)), 1.0 / math.sqrt(max(spread.get((a, b), usual), least)))
             for (a, b), d in sorted(measured.items())]
    group = list(range(len(seen)))

    def find(i: int) -> int:
        while group[i] != i:
            i = group[i]
        return i

    for a, b, _d, _w in pairs:
        group[find(a)] = find(b)
    roots = [find(i) for i in range(len(seen))]
    counts = [int((unit_of == u).sum()) for u in seen]
    size = {r: sum(c for c, g in zip(counts, roots) if g == r) for r in set(roots)}
    main = max(size, key=lambda r: (size[r], -min(i for i, g in enumerate(roots) if g == r)))
    members = [i for i, g in enumerate(roots) if g == main]
    anchor = max(members, key=lambda i: counts[i])
    rows, right = [], []
    for a, b, d, w in pairs:
        if roots[a] == main:
            row = np.zeros(len(seen))
            row[a], row[b] = w, -w
            rows.append(row)
            right.append(w * d)
    row = np.zeros(len(seen))
    row[anchor] = 1.0
    rows.append(row)
    fixed = float(np.mean(scaled[unit_of == seen[anchor]]))
    right.append(fixed)
    solved = np.linalg.lstsq(np.array(rows), np.array(right), rcond=None)[0]
    values = {seen[i]: float(solved[i]) for i in members}
    apart = [seen[i] for i in range(len(seen)) if i not in members]
    a, b, c = planes[seen[anchor]]
    for unit in apart:
        cx, cy = centres[unit]
        values[unit] = fixed + float(np.mean(scaled[unit_of == unit])) - (a * cx + b * cy + c)
    return values, apart


def series_box(frame: Frame, xy: np.ndarray, scaled: np.ndarray, planes: dict, space: str, k: float):
    """The box of a field, in scaled coordinates: the grid and the data, and vertically each contact
    (its plane, ``planes``) over the whole grid with a margin, within the range of the job. Returns the box
    and the contacts that leave the range of the job somewhere on the grid."""
    x0, y0, x1, y1 = frame.grid.bounds
    margin = 2 * frame.grid.cell
    lo = [min(x0, xy[:, 0].min()) - margin, min(y0, xy[:, 1].min()) - margin]
    hi = [max(x1, xy[:, 0].max()) + margin, max(y1, xy[:, 1].max()) + margin]
    gx, gy = np.meshgrid(np.linspace(x0, x1, 21), np.linspace(y0, y1, 21))
    ground = frame.dem.at(gx, gy) if space == "depth" else np.zeros(gx.shape)
    bottom, top = (frame.zmin - ground) * k, (frame.zmax - ground) * k  # the job's range, in these coordinates
    low, high = float(scaled.min()), float(scaled.max())
    leaving = []
    for unit, (a, b, c) in planes.items():
        height = a * gx + b * gy + c
        if (height < bottom).any() or (height > top).any():
            leaving.append(unit)
        low = min(low, float(np.maximum(height, bottom).min()))
        high = max(high, float(np.minimum(height, top).max()))
    pad = max(3 * frame.dz * k, 0.1 * (high - low))
    zlo = min(max(low - pad, float(bottom.min())), float(scaled.min()) - frame.dz * k)
    zhi = max(min(high + pad, float(top.max())), float(scaled.max()) + frame.dz * k)
    return lo + [zlo], hi + [zhi], leaving


@dataclass
class SeriesRows:
    """The data frame of a series in the coordinates of its field (:func:`series_rows`): its rows and, per
    row, what of the job it comes from (``tags``: ``("contact", row)``, ``("orientation", index)``, None for
    the rows the engine adds), the box, the values of the contacts."""

    space: str
    data: list
    tags: list
    lo: list
    hi: list
    values: dict
    interface: bool
    measured: list
    seen: list
    unit_of: np.ndarray
    xy: np.ndarray
    scaled: np.ndarray
    weight: np.ndarray


def series_rows(frame: Frame, spec: dict, contacts: list, orientations: list, order: list, k: float,
                notes: list) -> SeriesRows | None:
    """The rows of the field of a series (see :func:`fit_series`), None when none of its units has a point."""
    space = str(spec.get("space", "elevation"))
    if space not in ("depth", "elevation"):
        raise ValueError(f"unknown space of series {spec.get('name')}: {space}")
    names = {str(u) for u in spec["units"]}
    rows = [c for c in contacts if c[0] in names]
    if not rows:
        return None
    xy = np.array([(r[1], r[2]) for r in rows], dtype=np.float64)
    z = np.array([r[3] for r in rows], dtype=np.float64)
    weight = np.array([r[4] for r in rows], dtype=np.float64)
    unit_of = np.array([r[0] for r in rows])
    holes = np.array([r[5] for r in rows])
    probe = Fitted(None, space, k, frame.dem, 0.0, 0.0)
    scaled = probe.coordinate(xy[:, 0], xy[:, 1], z)
    seen = [u for u in order if u in names and (unit_of == u).any()]
    measured = []
    for j, o in enumerate(orientations):
        if str(o[0]) not in names:
            continue
        x, y, zo = float(o[1]), float(o[2]), float(o[3])
        normal, turned = _upward(np.array(o[4:7], dtype=np.float64))
        if turned:
            notes.append({"code": "normal_turned_up", "unit": str(o[0])})
        slope = frame.dem.slope(np.array([x]), np.array([y])) if space == "depth" else (0.0, 0.0)
        n = scaled_normal(normal, k, tuple(float(np.ravel(s)[0]) for s in slope))[0]
        measured.append((str(o[0]), x, y, float(probe.coordinate(np.array([x]), np.array([y]), np.array([zo]))[0]), n, j))
    pts = np.column_stack([xy, scaled])
    _whole, positions_plane = fit_plane(np.column_stack([xy, np.zeros(len(xy))]), weight)
    planes, centres, flat = {}, {}, set()
    for unit in seen:
        mine = unit_of == unit
        plane, is_plane = fit_plane(pts[mine], weight[mine])
        if not is_plane:
            flat.add(unit)
        centres[unit] = np.average(xy[mine], axis=0, weights=weight[mine])
        given = [m for m in measured if m[0] == unit] or ([] if is_plane else measured)
        if given and abs(float(np.mean([m[4][2] for m in given]))) > 1e-6:
            n = np.mean([m[4] for m in given], axis=0)
            a, b = -n[0] / n[2], -n[1] / n[2]
            plane = np.array([a, b, float(np.average(pts[mine, 2], weights=weight[mine]))
                              - a * centres[unit][0] - b * centres[unit][1]])
        planes[unit] = plane
    lo, hi, leaving = series_box(frame, xy, scaled, planes, space, k)
    notes.extend({"code": "contact_leaves_box", "unit": u} for u in leaving)
    interface = len(seen) < 2
    values: dict = {}
    if not interface:
        values, apart = contact_values(seen, unit_of, scaled, holes, planes, centres)
        notes.extend({"code": "contact_shares_no_hole", "unit": u} for u in apart)
        values = _monotonic(values, seen, 0.1 * frame.dz * k)
    data, tags = [], []
    for i in range(len(rows)):
        if interface:
            data.append(_row(xy[i, 0], xy[i, 1], scaled[i], interface=0, weight=weight[i]))
        else:
            data.append(_row(xy[i, 0], xy[i, 1], scaled[i], val=values[str(unit_of[i])], weight=weight[i]))
        tags.append(("contact", rows[i]))
    for _unit, x, y, at, n, j in measured:
        # the direction only: the values of two contacts already fix the gradient's size
        data.append(_row(x, y, at, normal=n) if interface else _row(x, y, at, gradient=n))
        tags.append(("orientation", j))
    if not positions_plane and not measured:
        notes.append({"code": "few_holes", "series": str(spec.get("name", "series"))})
    if interface or (not positions_plane and not measured):
        # what says which way the field grows and leans (with several contacts and a measure, the values
        # do): the plane of the points, at their mean, also beside a measure (points that make no plane
        # take it from the measure), and across the grid when they are not a plane themselves, only
        # away from the holes: on a transect a pin on the line would have the weight of the data
        x0, y0, x1, y1 = frame.grid.bounds
        clear = 0.25 * min(x1 - x0, y1 - y0)
        across = [(a, b) for a in (x0, 0.5 * (x0 + x1), x1) for b in (y0, 0.5 * (y0 + y1), y1)
                  if np.hypot(xy[:, 0] - a, xy[:, 1] - b).min() >= clear]
        for unit in seen:
            mine = unit_of == unit
            normal = plane_normal(pts[mine], weight[mine])
            if measured and unit in flat:
                normal = np.array([-planes[unit][0], -planes[unit][1], 1.0])
                normal /= np.linalg.norm(normal)
            data.append(_row(*(float(v) for v in np.average(pts[mine], axis=0, weights=weight[mine])), normal=normal))
            tags.append(None)
            if not positions_plane and not measured:
                a, b, c = planes[unit]
                for px, py in across:
                    height = float(np.clip(a * px + b * py + c, lo[2], hi[2]))
                    data.append(_row(px, py, height, normal=normal))
                    data.append(_row(px, py, height, interface=0) if interface else
                                _row(px, py, height, val=values[unit]))
                    tags.extend([None, None])
    return SeriesRows(space, data, tags, list(lo), list(hi), values, interface, measured, seen, unit_of, xy, scaled,
                      weight)


def _gain(fitted: Fitted, rows: SeriesRows, h: float) -> tuple[float, list]:
    """How fast the field grows upwards at the contacts (median), and at the mean of each contact."""
    xy, scaled, unit_of, weight = rows.xy, rows.scaled, rows.unit_of, rows.weight
    upper = fitted.evaluate(xy[:, 0], xy[:, 1], scaled + h)
    lower = fitted.evaluate(xy[:, 0], xy[:, 1], scaled - h)
    gain = float(np.nanmedian((upper - lower) / (2 * h)))
    pts = np.column_stack([xy, scaled])
    at_mean = []
    for unit in rows.seen:
        mine = unit_of == unit
        cx, cy, cz = (np.array([v]) for v in np.average(pts[mine], axis=0, weights=weight[mine]))
        at_mean.append(float((fitted.evaluate(cx, cy, cz + h) - fitted.evaluate(cx, cy, cz - h))[0]) / (2 * h))
    return gain, at_mean


def _settle(fitted: Fitted, rows: SeriesRows, gain: float) -> Fitted:
    """The gain and the values of the contacts of a solved field."""
    fitted.gain = max(gain, 1e-3) if np.isfinite(gain) and gain > 0 else 1.0
    values = rows.values
    if rows.interface:
        reached = fitted.evaluate(rows.xy[:, 0], rows.xy[:, 1], rows.scaled)
        values = {u: float(np.nanmean(reached[rows.unit_of == u])) for u in rows.seen}
    fitted.values = values
    return fitted


def fault_unit_vectors(fault: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The horizontal direction of dip (east, north), the upward normal of the plane and the unit vector
    up its dip, in the world."""
    d, a = math.radians(float(fault["dip"])), math.radians(float(fault["dip_direction"]))
    towards = np.array([math.sin(a), math.cos(a)])
    normal = np.array([math.sin(d) * towards[0], math.sin(d) * towards[1], math.cos(d)])
    updip = np.array([-math.cos(d) * towards[0], -math.cos(d) * towards[1], math.sin(d)])
    return towards, normal, updip


def fault_trace(frame: Frame, fault: dict) -> np.ndarray:
    """The trace of a fault on the ground (N, 3): its vertices, a point every cell or so (at most
    :data:`FAULT_POINTS`), each at the height of the DEM there."""
    trace = np.asarray(fault["trace"], dtype=np.float64).reshape(-1, 2)
    if len(trace) < 2:
        raise ValueError(f"the fault {fault.get('name')} needs a trace of two points or more")
    lengths = np.hypot(*np.diff(trace, axis=0).T)
    total = float(lengths.sum())
    if total <= 0:
        raise ValueError(f"the trace of the fault {fault.get('name')} has no length")
    at = np.linspace(0.0, total, int(np.clip(total / frame.grid.cell, 2, FAULT_POINTS)))
    run = np.concatenate([[0.0], np.cumsum(lengths)])
    xy = np.column_stack([np.interp(at, run, trace[:, 0]), np.interp(at, run, trace[:, 1])])
    z = frame.dem.at(xy[:, 0], xy[:, 1])
    z = np.where(np.isfinite(z), z, np.nanmean(frame.dem.filled))
    return np.column_stack([xy, z])


def fault_side(frame: Frame, fault: dict, points: np.ndarray) -> np.ndarray:
    """Signed horizontal distance (m) of points from the surface of a fault at their height: positive on the
    hanging wall (the side it dips towards), negative on the footwall."""
    trace = fault_trace(frame, fault)
    towards, _normal, _updip = fault_unit_vectors(fault)
    tan = math.tan(math.radians(float(fault["dip"])))
    p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    nearest = np.argmin(np.hypot(p[:, None, 0] - trace[None, :, 0], p[:, None, 1] - trace[None, :, 1]), axis=1)
    q = trace[nearest]
    shift = (q[:, 2] - p[:, 2]) / tan if tan < 1e12 else 0.0  # how far the surface has moved at that height
    return (p[:, :2] - q[:, :2]) @ towards - shift


def fault_offsets(frame: Frame, fault: dict, contacts: list, units: list) -> dict:
    """The vertical offset (m) of each contact across a fault, from the data: a plane through its points on
    each side, the footwall minus the hanging wall at the middle of the trace (positive for a normal fault);
    only the contacts with points on both sides."""
    trace = fault_trace(frame, fault)
    mid = trace[len(trace) // 2]
    out = {}
    for unit in units:
        rows = np.array([(c[1], c[2], c[3], c[4]) for c in contacts if c[0] == unit], dtype=np.float64).reshape(-1, 4)
        if len(rows) < 2:
            continue
        side = fault_side(frame, fault, rows[:, :3])
        hanging, foot = rows[side > 0], rows[side <= 0]
        if not len(hanging) or not len(foot):
            continue
        (a1, b1, c1), _p = fit_plane(foot[:, :3], foot[:, 3])
        (a2, b2, c2), _q = fit_plane(hanging[:, :3], hanging[:, 3])
        out[unit] = float((a1 * mid[0] + b1 * mid[1] + c1) - (a2 * mid[0] + b2 * mid[1] + c2))
    return out


def fault_rows(frame: Frame, fault: dict, space: str, k: float, lo, hi) -> tuple[list, dict]:
    """The rows of the surface of a fault in the coordinates of a series (``space``, stretched by ``k``)
    inside its box, and its displacement and slip there. The surface: the trace on the ground and the trace
    moved along the dip at :data:`FAULT_LEVELS` heights of the box, value 0, with the normal of the plane at
    the trace. The throw (``fault["throw"]``, metres, positive for a normal fault: the hanging wall down) is
    vertical: the slip goes up the dip, so the displacement along it is ``throw / sin(dip)``, in these
    coordinates the length that moves a point ``throw k`` up."""
    trace = fault_trace(frame, fault)
    towards, normal, updip = fault_unit_vectors(fault)
    tan = math.tan(math.radians(float(fault["dip"])))
    probe = Fitted(None, space, k, frame.dem, 0.0, 0.0)
    rows = []
    for x, y, z0 in trace:
        top = float(probe.coordinate(np.array([x]), np.array([y]), np.array([z0]))[0])
        for s in np.linspace(lo[2], hi[2], FAULT_LEVELS):
            z = s / k + (z0 if space == "depth" else 0.0)  # the world height of this level here
            px, py = np.array([x, y]) + towards * ((z0 - z) / tan if tan < 1e12 else 0.0)
            if not (lo[0] <= px <= hi[0] and lo[1] <= py <= hi[1]):
                continue
            ps = float(probe.coordinate(np.array([px]), np.array([py]), np.array([z]))[0])
            rows.append(_row(float(px), float(py), ps, val=0.0))
        slope = frame.dem.slope(np.array([x]), np.array([y])) if space == "depth" else (0.0, 0.0)
        n = scaled_normal(normal, k, tuple(float(np.ravel(v)[0]) for v in slope))[0]
        rows.append(_row(float(x), float(y), top, gradient=n))
    mid = trace[len(trace) // 2]
    sx, sy = ((float(np.ravel(v)[0]) for v in frame.dem.slope(np.array([mid[0]]), np.array([mid[1]])))
              if space == "depth" else (0.0, 0.0))
    slip = np.array([updip[0], updip[1], (updip[2] - sx * updip[0] - sy * updip[1]) * k])
    slip /= np.linalg.norm(slip)
    if slip[2] < 0.05:
        raise ValueError(f"the fault {fault.get('name')} is too gentle for the model (dip {fault['dip']})")
    return rows, {"displacement": float(fault.get("throw") or 0.0) * k / slip[2], "slip": slip.tolist()}


def fault_feature(name: str) -> str:
    """The name of a fault in the models of LoopStructural (beside the series, which take their own)."""
    return "fault " + str(name)


def fit_series(frame: Frame, spec: dict, contacts: list, orientations: list, order: list, k: float,
               nelements: int, notes: list | None = None, faults=(), erosion: dict | None = None,
               onlap: str | None = None) -> Fitted | None:
    """The field of a series from ``contacts`` and ``orientations`` (of any series): the units of
    ``order`` (top-down) in ``spec``; None when none of them has a point. ``notes`` collects the warnings.

    The way a field grows never rests on a measured dip: at a vertical scale of x30 a dip of a few degrees
    is nearly horizontal, and against the contact's own tilt it would turn the field over. So the plane of
    the points stays at their mean and a measure is added to it; a field that still grows downwards at
    a contact is fitted again without the orientations of its series (``orientation_dropped``).

    Several contacts: every point is asked for the value of its contact (:func:`contact_values`).
    Interface constraints (one unknown value per contact, a normal for the gradient) were tried on the
    18 boreholes of the spike and lose: leave-one-out of the rare contact 0.59 m against 0.29 m, of the
    thick one 1.86 m against 1.56 m (x8). One contact: it has nothing to set the size of the gradient
    but a normal and it is asked only to stay one surface: 0.32 m against 0.79 m with a value at x40.
    Positions that do not make a plane say nothing about the tilt across them: a normal says it,
    as for one contact.

    ``faults`` (dictionaries of the job, with their ``throw``) displace the series: they go into its model
    of LoopStructural before it (:func:`fault_rows`). ``erosion`` (``{"unit", "contacts"}``): the base of
    ``unit``, a unit of this series (or of none: the series is then made for it), is erosional; its points
    ``contacts`` are one more contact of the field, under the unit, and its value becomes an unconformity of
    LoopStructural (``add_unconformity``): the field exists only above it. As a contact of its own field
    the base bends as the boreholes say (a field of one contact cannot: it would be asked only to stay one
    surface); a series of the base alone takes the ground at the same boreholes as its upper contact.
    ``Fitted.erosion`` is then the field itself. ``onlap``: a unit of the series whose top younger deposits
    lap onto (``add_onlap_unconformity``)."""
    notes = notes if notes is not None else []
    first_note = len(notes)
    given = (spec, contacts, order)
    units = [str(u) for u in spec["units"]]
    if erosion is not None:
        unit = str(erosion["unit"])
        surface = BASE + unit
        points = [(surface, *c[1:]) for c in erosion["contacts"]]
        order = list(order)
        if unit in units:
            order.insert(order.index(unit) + 1, surface)
        else:  # the base alone: the ground at its boreholes above it
            points += [(GROUND, c[1], c[2], float(frame.dem.at(np.array([c[1]]), np.array([c[2]]))[0]), c[4], c[5])
                       for c in erosion["contacts"]]
            order = [GROUND, surface] + order
            units.append(GROUND)
        units.append(surface)
        contacts = list(contacts) + [p for p in points if np.isfinite(p[3])]
        spec = {**spec, "units": units}
    main = series_rows(frame, spec, contacts, orientations, order, k, notes)
    if main is None:
        return None
    if erosion is not None:  # the ground at the boreholes is not data of the job
        main.tags = [None if t is not None and t[0] == "contact" and t[1][0] == GROUND else t for t in main.tags]
    name = str(spec.get("name", "series"))
    lo, hi = list(main.lo), list(main.hi)
    steps = []
    for fault in faults:
        rows, spec_fault = fault_rows(frame, fault, main.space, k, lo, hi)
        steps.append(("fault", fault_feature(fault["name"]), rows, spec_fault))
    steps.append(("foliation", name, main.data, [fault_feature(f["name"]) for f in faults]))
    if len(steps) == 1:  # one foliation, as before 0.4.0
        feature = _solve(name, main.data, lo, hi, nelements)
        built = Built(getattr(feature, "model", None), {name: feature})
    else:
        built = build_model(lo, hi, steps, nelements)
    fitted = Fitted(built.features[name], main.space, k, frame.dem, lo[2], hi[2], model=built.model, data=main.data,
                    tags=main.tags, name=name, faults=[str(f["name"]) for f in faults])
    h = 0.5 * (hi[2] - lo[2]) / max(COLUMN_SAMPLES, 1)
    gain, at_mean = _gain(fitted, main, h)
    if gain <= 0 or any(g <= 0 for g in at_mean):  # NaN is no answer: a voxel out of the support, kept below
        if main.measured:
            names_of = {str(u) for u in spec["units"]}
            del notes[first_note:]
            kept = [o for o in orientations if str(o[0]) not in names_of]
            again = fit_series(frame, given[0], given[1], kept, given[2], k, nelements, notes, faults, erosion, onlap)
            notes.extend({"code": "orientation_dropped", "unit": m[0], "x": m[1], "y": m[2]} for m in main.measured)
            if again is not None:  # the tags point at the orientations of the job, not at those kept
                again.tags = [t if t is None or t[0] == "contact" else None for t in again.tags]
            return again
    # with no measure a field can only turn over on boreholes against the column, and column_contradicted says it
    _settle(fitted, main, gain)
    if erosion is not None and BASE + str(erosion["unit"]) in fitted.values and built.model is not None:
        built.model.add_unconformity(fitted.feature, fitted.values[BASE + str(erosion["unit"])])
        fitted.erosion = fitted
    if onlap is not None and onlap in fitted.values and built.model is not None:
        built.model.add_onlap_unconformity(fitted.feature, fitted.values[onlap])
    return fitted


def crossing(fitted: Fitted, value: float, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The height (m) where the field takes ``value`` above each point, the highest crossing of the
    column; NaN when it does not cross inside the box."""
    x, y = np.asarray(x, np.float64), np.asarray(y, np.float64)
    heights = np.linspace(fitted.zlo, fitted.zhi, COLUMN_SAMPLES)
    grid = fitted.evaluate(x[:, None], y[:, None], heights[None, :]) - value
    change = np.sign(grid[:, :-1]) * np.sign(grid[:, 1:]) <= 0
    any_change = change.any(axis=1)
    last = COLUMN_SAMPLES - 2 - np.argmax(change[:, ::-1], axis=1)
    rows = np.arange(len(x))
    a, b = grid[rows, last], grid[rows, last + 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(a != b, a / (a - b), 0.0)
    scaled = heights[last] + t * (heights[1] - heights[0])
    out = scaled / fitted.k + (fitted.dem.at(x, y) if fitted.space == "depth" else 0.0)
    return np.where(any_change, out, np.nan)


# ---------------------------------------------------------------------- the verification of the data
def _stored(rows, bounding_box) -> tuple[np.ndarray, np.ndarray]:
    """Positions (in the coordinates of the field) and the rows of a family of constraints of an interpolator."""
    a = np.array(rows, dtype=np.float64, copy=True)
    if a.ndim != 2 or not len(a):
        return np.zeros((0, 3)), np.zeros((0, 7))
    pos = np.array(a[:, :3], copy=True)
    if bounding_box is not None:
        pos = np.asarray(bounding_box.reproject(pos), dtype=np.float64)
    return pos, a


def _match(ours: np.ndarray, theirs: np.ndarray, size: float) -> np.ndarray:
    """For each of our positions the index of the same position among the stored ones, -1 when it is not there
    (a row LoopStructural dropped)."""
    out = np.full(len(ours), -1, dtype=int)
    if not len(ours) or not len(theirs):
        return out
    from scipy.spatial import cKDTree

    distance, index = cKDTree(theirs).query(ours)
    near = distance <= 1e-6 * max(size, 1.0)
    out[near] = index[near]
    return out


def _restored(feature, points: np.ndarray) -> np.ndarray:
    """``points`` moved back through the faults of ``feature``, as LoopStructural stores its constraints."""
    faults = list(getattr(getattr(feature, "builder", None), "faults", None) or getattr(feature, "faults", None) or [])
    if not faults or not len(points):
        return points
    try:
        from LoopStructural.utils._fault_block import restore_through

        return np.asarray(restore_through(np.array(points, dtype=np.float64), faults), dtype=np.float64)
    except ImportError:  # another 1.12.x: each fault in turn, as the builder does
        out = np.array(points, dtype=np.float64)
        for f in faults:
            out = np.asarray(f.apply_to_points(out), dtype=np.float64)
        return out


def _attributed(feature, rows: list, which: list, stored: np.ndarray, size: float) -> dict:
    """Row index of the data frame -> index among the ``stored`` constraints of its family: by order when
    LoopStructural kept every row (it keeps their order), else by position, the rows moved back through the
    faults first (the stored positions of a hanging wall are restored)."""
    if len(which) == len(stored):
        return {i: j for j, i in enumerate(which)}
    if not which:
        return {}
    ours = np.array([[rows[i]["X"], rows[i]["Y"], rows[i]["Z"]] for i in which], dtype=np.float64)
    found = _match(_restored(feature, ours), stored, size)
    return {i: int(j) for i, j in zip(which, found) if j >= 0}


def world_gradient(fitted: Fitted, x: float, y: float, scaled: float) -> np.ndarray:
    """The gradient of a field at a point, in the world: the fitted coordinates are ``(x, y, (z - D) k)``."""
    g = np.asarray(_raw(fitted.feature, "evaluate_gradient", np.array([[x, y, scaled]])), dtype=np.float64)[0]
    dx, dy = ((float(np.ravel(v)[0]) for v in fitted.dem.slope(np.array([x]), np.array([y])))
              if fitted.space == "depth" else (0.0, 0.0))
    k = fitted.k
    return np.array([g[0] - k * dx * g[2], g[1] - k * dy * g[2], k * g[2]])


def verification(fitted: Fitted, series: str, orientations: list) -> dict:
    """What LoopStructural says of the data of a solved field (``verification_report``,
    ``evaluate_value_residuals``, ``evaluate_gradient_cosines`` of 1.12), row by row of the job:

    * ``rows``: per contact (``kind`` ``contact``; ``base`` for a point of the base of an erosion, ``unit`` the unit marked) the vertical misfit in metres, the model minus the data
      (positive when the modelled surface passes above the contact: the residual of the field over its gain);
      per orientation the angle (degrees) between the measured normal and the gradient of the field, in the
      world (``angle_deg``) and in the stretched coordinates of the fit (``angle_fitted_deg``, what
      LoopStructural measures); ``status`` ``used`` or ``dropped`` with the ``reason``;
    * ``exclusions``: the rows LoopStructural left out, counted by family and reason, with its explanation.

    The rows the engine adds (the plane of a contact, the pins across the grid) are not listed."""
    feature = fitted.feature
    report = feature.verification_report()
    residuals = np.asarray(feature.evaluate_value_residuals(), dtype=np.float64)
    cosines = np.asarray(feature.evaluate_gradient_cosines(), dtype=np.float64)
    interp = feature.interpolator
    box = getattr(interp, "bounding_box", None)
    vpos, _v = _stored(interp.get_value_constraints(), box)
    gpos, _g = _stored(interp.get_gradient_constraints(), box)
    npos, _n = _stored(interp.get_norm_constraints(), box)
    size = float(fitted.zhi - fitted.zlo) + 1.0
    exclusions = [{"series": series, "family": e.family, "reason": e.reason, "count": int(e.count),
                   "explanation": e.explanation} for e in report.exclusions]
    reasons = {}
    for e in exclusions:
        reasons.setdefault(e["family"], []).append(e["reason"])
    rows = []
    scale = max(fitted.gain, 1e-12) * fitted.k
    data = list(fitted.data)
    values = _attributed(feature, data, [i for i, r in enumerate(data) if "val" in r], vpos, size)
    gradients = _attributed(feature, data, [i for i, r in enumerate(data) if "gx" in r], gpos, size)
    normals = _attributed(feature, data, [i for i, r in enumerate(data) if "nx" in r], npos, size)
    for n, (row, tag) in enumerate(zip(data, fitted.tags)):
        if tag is None:
            continue
        pos = np.array([[row["X"], row["Y"], row["Z"]]], dtype=np.float64)
        if tag[0] == "contact":
            unit, x, y, z, _w, hole = tag[1]
            kind = "contact"
            if str(unit).startswith(BASE):  # a point of the base of an erosion: the unit marked, a kind of its own
                kind, unit = "base", str(unit)[len(BASE):]
            out = {"series": series, "kind": kind, "unit": str(unit), "hole": str(hole), "x": float(x),
                   "y": float(y), "z": float(z), "misfit_m": None, "angle_deg": None, "angle_fitted_deg": None,
                   "status": "used", "reason": ""}
            field_here = float(fitted.evaluate(pos[:, 0], pos[:, 1], pos[:, 2])[0])
            if "val" in row:
                j = values.get(n, -1)
                if j < 0 or j >= len(residuals):
                    out.update(status="dropped", reason=", ".join(reasons.get("value", ["unattributed"])))
                else:
                    sign = 1.0 if row["val"] - field_here >= 0 else -1.0
                    out["misfit_m"] = float(sign * residuals[j] / scale)
            else:  # one contact: its value is the mean of the field at its points
                target = fitted.values.get(str(tag[1][0]))
                if target is not None and np.isfinite(field_here):
                    out["misfit_m"] = float((target - field_here) / scale)
            rows.append(out)
        else:
            j = tag[1]
            o = orientations[j]
            out = {"series": series, "kind": "orientation", "unit": str(o[0]), "hole": "", "x": float(o[1]),
                   "y": float(o[2]), "z": float(o[3]), "misfit_m": None, "angle_deg": None, "angle_fitted_deg": None,
                   "status": "used", "reason": ""}
            family = "gradient" if "gx" in row else "normal"
            i = (gradients if family == "gradient" else normals).get(n, -1)
            index = i if family == "gradient" else len(gpos) + i
            if i < 0 or index >= len(cosines):
                out.update(status="dropped", reason=", ".join(reasons.get(family, ["unattributed"])))
            else:
                out["angle_fitted_deg"] = float(np.degrees(np.arccos(np.clip(cosines[index], -1.0, 1.0))))
                measured, _turned = _upward(np.array(o[4:7], dtype=np.float64))
                g = world_gradient(fitted, row["X"], row["Y"], row["Z"])
                norm = float(np.linalg.norm(g) * np.linalg.norm(measured))
                if norm > 0:
                    out["angle_deg"] = float(np.degrees(np.arccos(np.clip(g @ measured / norm, -1.0, 1.0))))
            rows.append(out)
    return {"rows": rows, "exclusions": exclusions}


def left_out(series: str, spec: dict, orientations: list, fitted: Fitted | None) -> list:
    """The orientations of a series the engine left out (a field they turned over): rows of
    :func:`verification` with ``status`` ``dropped``."""
    names = {str(u) for u in spec["units"]}
    kept = {t[1] for t in (fitted.tags if fitted is not None else []) if t is not None and t[0] == "orientation"}
    return [{"series": series, "kind": "orientation", "unit": str(o[0]), "hole": "", "x": float(o[1]), "y": float(o[2]),
             "z": float(o[3]), "misfit_m": None, "angle_deg": None, "angle_fitted_deg": None, "status": "dropped",
             "reason": "turned_the_field_over"}
            for j, o in enumerate(orientations) if str(o[0]) in names and j not in kept and fitted is not None]


# ---------------------------------------------------------------------- cuts and fills
def _rows(rows, columns: int) -> np.ndarray:
    return np.asarray(rows, dtype=np.float64).reshape(-1, columns) if len(rows or ()) else np.zeros((0, columns))


def split_base(rows) -> tuple[np.ndarray, np.ndarray]:
    """The rows of a cut's ``base`` as (N, 3) heights and a boolean array of those marked ``wall``."""
    rows = list(rows or ())
    points = _rows([r[:3] for r in rows], 3)
    return points, np.array([len(r) > 3 and r[3] == "wall" for r in rows], dtype=bool)


def half_cell_lattice(mask: np.ndarray) -> np.ndarray:
    """The plan on a lattice of half cells (``2 rows + 1`` x ``2 cols + 1``): cell centres at odd
    indices, and between them the points that have only cells of the plan around them. The border of the
    raster is not an edge: a plan that leaves the raster goes on past it."""
    m = np.pad(mask, 1, mode="edge")
    out = np.zeros((2 * m.shape[0] + 1, 2 * m.shape[1] + 1), dtype=bool)
    out[1::2, 1::2] = m
    out[1::2, 2:-1:2] = m[:, :-1] & m[:, 1:]
    out[2:-1:2, 1::2] = m[:-1, :] & m[1:, :]
    out[2:-1:2, 2:-1:2] = m[:-1, :-1] & m[:-1, 1:] & m[1:, :-1] & m[1:, 1:]
    return out[2:-2, 2:-2]


def edge_and_width(mask: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray]:
    """On the lattice of :func:`half_cell_lattice`: the distance (m) from the edge of the plan, and the
    local half width: the radius of the widest circle on a ridge of the distance (its local maxima) that
    holds the point, else the width at the nearest point that has one. So an elbow sets the width of the
    elbow, not of the whole ditch, and a hand-drawn outline keeps its width: its small bumps are ridges
    too, and the nearest ridge would be one of them for most of the rim. The half cells keep both right
    on a ditch with an even number of cells: its axis is between two rows of cells."""
    from scipy import ndimage

    lattice = half_cell_lattice(mask)
    if lattice.all():
        return np.full(lattice.shape, BIG), np.full(lattice.shape, BIG)
    reach = ndimage.distance_transform_edt(lattice)
    rows, cols = np.nonzero(lattice & (reach >= ndimage.maximum_filter(reach, size=3)))
    width = np.zeros(lattice.shape)
    for i in np.argsort(-reach[rows, cols], kind="stable"):
        row, col = rows[i], cols[i]
        if width[row, col] > 0:
            continue
        radius = reach[row, col]
        n = int(radius)
        top, left = max(row - n, 0), max(col - n, 0)
        ys, xs = np.ogrid[top - row:min(row + n + 1, lattice.shape[0]) - row,
                          left - col:min(col + n + 1, lattice.shape[1]) - col]
        window = width[top:top + ys.size, left:left + xs.size]
        window[(ys ** 2 + xs ** 2 <= radius ** 2) & (window == 0)] = radius
    index = ndimage.distance_transform_edt(width == 0, return_distances=False, return_indices=True)
    return reach * 0.5 * cell, width[tuple(index)] * 0.5 * cell


@dataclass
class Plan:
    """A cut in plan: ``mask`` its cells on the grid, ``t`` (lattice) the distance from its edge over
    the local half width, up to 1, ``signed`` the distance (m) from its edge at the cells, positive
    inside; ``edge`` ``drawn`` or ``estimated``."""

    mask: np.ndarray
    t: np.ndarray
    signed: np.ndarray
    edge: str

    @classmethod
    def of(cls, mask: np.ndarray, cell: float, edge: str) -> "Plan":
        from scipy import ndimage

        distance, width = edge_and_width(mask, cell)
        t = np.minimum(distance / np.maximum(width, 1e-9), 1.0)
        out = ndimage.distance_transform_edt(~mask) * cell - 0.5 * cell
        return cls(mask, t, np.where(mask, distance[1::2, 1::2], -out).astype(np.float32), edge)

    @property
    def cell_t(self) -> np.ndarray:
        return self.t[1::2, 1::2]


def estimated_plan(inside: np.ndarray, outside: np.ndarray, grid: Grid, deepest: float) -> tuple[np.ndarray, float]:
    """The cells of a cut nobody drew, and the limit used: those nearer to the holes inside than to those
    outside, within the median spacing of the holes inside. A single hole has no spacing: the limit is
    how far the nearest hole outside is, or with no hole at all the depth (nothing else says it)."""
    from scipy.spatial import cKDTree

    holes = np.unique(inside, axis=0)
    tree = cKDTree(holes)
    if len(holes) > 1:
        limit = float(np.median(tree.query(holes, k=2)[0][:, 1]))
    elif len(outside):
        limit = float(cKDTree(outside).query(holes)[0].min())
    else:
        limit = max(deepest, 2 * grid.cell)
    cx, cy = np.meshgrid(grid.xs, grid.ys)
    cells = np.column_stack([cx.ravel(), cy.ravel()])
    near_in = tree.query(cells, distance_upper_bound=limit * (1 + 1e-9))[0]
    keep = np.isfinite(near_in)
    if len(outside):
        keep &= near_in < cKDTree(outside).query(cells)[0]
    mask = keep.reshape(cx.shape)
    rows, cols, within = grid.cell_of(holes[:, 0], holes[:, 1])
    mask[rows[within], cols[within]] = True
    return mask, limit


def cut_plan(spec: dict, grid: Grid, inside: np.ndarray, outside: np.ndarray, deepest: float) -> tuple[Plan, float | None]:
    """The plan of a cut: the raster of ``outline`` (a ``.npy`` on the grid, or the array), else the
    estimate; with the limit of the estimate. ``None`` as limit: it was drawn."""
    outline = spec.get("outline")
    if outline is None:
        mask, limit = estimated_plan(inside, outside, grid, deepest)
        return Plan.of(mask, grid.cell, "estimated"), limit
    mask = np.load(outline, allow_pickle=False) if isinstance(outline, str) else np.asarray(outline)
    if mask.shape != (grid.height, grid.width):
        raise ValueError(f"the outline is {mask.shape}, the grid {(grid.height, grid.width)}")
    return Plan.of(mask.astype(bool), grid.cell, "drawn"), None


@dataclass
class BaseRows:
    """The rows of a floor on a plan: where they count (``x``, ``y``: the row, or the nearest plan cell
    for a row past the edge), their cell, their ``t`` and depth, the distance past the edge."""

    x: np.ndarray
    y: np.ndarray
    rows: np.ndarray
    cols: np.ndarray
    t: np.ndarray
    depth: np.ndarray
    past: np.ndarray


def base_rows(base: np.ndarray, plan: Plan, grid: Grid, opening: Dem) -> BaseRows:
    """The rows on the plan; their depth is under ``opening``, the surface the cut hangs from."""
    from scipy import ndimage

    x, y = base[:, 0].copy(), base[:, 1].copy()
    rows, cols, within = grid.cell_of(x, y)
    nearest = ndimage.distance_transform_edt(~plan.mask, return_distances=False, return_indices=True)
    in_plan = plan.mask[rows, cols] & within
    near_r, near_c = nearest[0][rows, cols], nearest[1][rows, cols]
    lat_r = np.clip(np.rint(2 * (grid.y0 - y) / grid.cell).astype(int), 0, plan.t.shape[0] - 1)
    lat_c = np.clip(np.rint(2 * (x - grid.x0) / grid.cell).astype(int), 0, plan.t.shape[1] - 1)
    t = np.where(in_plan, plan.t[lat_r, lat_c], plan.cell_t[near_r, near_c])
    depth = np.maximum(opening.at(x, y) - base[:, 2], 0.0)
    cx, cy = grid.xs[near_c], grid.ys[near_r]
    past = np.where(in_plan, 0.0, np.maximum(np.hypot(x - cx, y - cy) - 0.5 * grid.cell, 0.0))
    return BaseRows(np.where(in_plan, x, cx), np.where(in_plan, y, cy), near_r, near_c, t, depth, past)


def _spread(x: np.ndarray, y: np.ndarray, at_x: np.ndarray, at_y: np.ndarray, weights: np.ndarray,
            values: np.ndarray) -> np.ndarray:
    """``values`` (rows, n) spread by inverse distance on the points ``x, y``, one row per point, ``weights``
    (rows, n) the share of every row. By blocks: holes x columns is too much at once."""
    out = np.empty((len(x), values.shape[1]))
    for start in range(0, len(x), IDW_BATCH):
        here_x, here_y = x[start:start + IDW_BATCH], y[start:start + IDW_BATCH]
        near = 1.0 / np.maximum((here_x[:, None] - at_x) ** 2 + (here_y[:, None] - at_y) ** 2, 1e-9)
        out[start:start + IDW_BATCH] = (near @ (weights * values)) / (near @ weights)
    return out


def floors(plan: Plan, table: BaseRows, grid: Grid, opening: Dem, base: np.ndarray) -> tuple[dict, dict]:
    """The depth (m, raster, under ``opening``) of the floor for every profile, and which rows are held:
    those the floor does not come to.

    ``depth = s(x, y) P(t)``: the scale of a row is its depth over the profile at its place; between the
    rows it is spread by inverse distance, a row weighing ``P(t)^2``, for a small P blows up an error of
    the drawing. A row by the edge (``t`` under :data:`RIM_T`) does not count when another one stands away
    from the edge: where a wall stands is what it says, not how deep the middle goes, and a height taken
    on the edge says nothing at all. If it is deeper than the profile the wall is steeper than the profile:
    what it wants more is spread around it, so the floor comes to it without touching the rows that do
    count. With a row away from the edge no floor goes deeper than the largest scale of such a row: a
    deep row by the edge is met at its own cell and does not dig the rest (``rim_deeper`` says so).

    With only rows by the edge the depth is a guess (``floor_unmeasured``): each counts, its profile at
    least :data:`P_MIN`. A row that is not held is met exactly at its cell."""
    shares = {name: profile(table.t) for name, profile in PROFILES.items()}
    held = {name: shares[name] < P_MIN for name in PROFILES}
    by_edge = table.t < RIM_T
    measured = bool((~by_edge).any())
    rows, cols = np.nonzero(plan.mask)
    x, y = grid.xs[cols], grid.ys[rows]
    scales = np.column_stack([table.depth / np.maximum(shares[name], P_MIN) for name in PROFILES])
    limits = scales[~by_edge].max(axis=0) if measured else None
    trust = np.column_stack([np.where(by_edge, 0.0, shares[name] ** 2) if measured else np.ones(len(by_edge))
                             for name in PROFILES])
    s = _spread(x, y, table.x, table.y, trust, scales)
    t = plan.cell_t[rows, cols]
    out = {}
    met = table.past == 0.0
    scale_of = np.empty(plan.mask.shape)
    for i, (name, profile) in enumerate(PROFILES.items()):
        here = s[:, i] * profile(t)
        if measured:
            scale_of[rows, cols] = s[:, i]
            steeper = np.where(by_edge, table.depth - scale_of[table.rows, table.cols] * shares[name], 0.0).clip(0.0)
            if steeper.any():
                here = here + _spread(x, y, table.x, table.y, np.ones((len(by_edge), 1)), steeper[:, None])[:, 0]
            held[name] = held[name] & (steeper == 0.0)
            here = np.minimum(here, limits[i])
        depth = np.zeros(plan.mask.shape)
        depth[rows, cols] = here
        exact = met & ~held[name]
        depth[table.rows[exact], table.cols[exact]] = (opening.filled[table.rows, table.cols] - base[:, 2])[exact]
        out[name] = np.maximum(depth, 0.0)
    return out, held


def thinned(xy: np.ndarray, spacing: float) -> np.ndarray:
    """One point (N, 2) per square of side ``spacing``."""
    if not len(xy):
        return xy
    _keys, first = np.unique(np.floor(xy / spacing).astype(np.int64), axis=0, return_index=True)
    return xy[np.sort(first)]


@dataclass
class Box:
    """The box of a field in its coordinates (``z`` scaled by ``k``) and its elements."""

    lo: list
    hi: list
    k: float
    elements: int


def plan_function(frame: Frame, plan: Plan, floor: np.ndarray) -> np.ndarray:
    """The signed function of a cut at the evaluated voxels: positive inside the plan above the ``floor``
    (raster of heights)."""
    floor = np.where(plan.mask, floor, -BIG)  # past the edge only the edge counts: a wall stands on it
    cube = (frame.zc[None, None, :] - floor[:, :, None]).astype(np.float32)
    cube[cube == 0] = -1e-6  # a voxel exactly on the floor is under it: zero would belong to nobody
    return np.minimum(cube, plan.signed[:, :, None])[frame.evaluated]


def wall_field(frame: Frame, name: str, plan: Plan, rows: np.ndarray, inside: np.ndarray, orientations: list,
               nelements: int) -> tuple[Fitted, Box, np.ndarray]:
    """The field of a cut with wall rows, positive inside, in a box of its own, and the positions known
    inside: only a field can bend back under the ground. On its surface the value is zero: the rows,
    and the ground along the edge of the plan. The rest says on which side a point is, with its distance
    from those points as the value: on the ground rings at fixed distances on both sides of the edge,
    following its shape; the columns of the holes inside, positive above their base and negative just
    below it; the columns of rings past the reach of the rows, negative all the way down. A measured wall (an orientation of the cut, its normal pointing into the cut) adds to the data.
    Elements a third of the width, the depth spanning six of them, at most :data:`CUT_ELEMENTS`."""
    from scipy.spatial import cKDTree

    grid, dem, dz = frame.grid, frame.dem, frame.dz
    cell = grid.cell
    inner, outer = np.where(plan.mask, plan.signed, -1.0), np.where(plan.mask, -1.0, -plan.signed)

    def ring(distances, distance, spacing):
        r, c = np.nonzero(np.abs(distances - distance) <= 0.75 * cell)
        return thinned(np.column_stack([grid.xs[c], grid.ys[r]]), spacing)

    def on_ground(xy, lift=0.0):
        return np.column_stack([xy, dem.at(xy[:, 0], xy[:, 1]) + lift])

    r, c = np.nonzero((inner > 0) & (inner <= cell))
    edge = on_ground(thinned(np.column_stack([grid.xs[c], grid.ys[r]]), cell))
    zero = np.vstack([rows, edge])
    row, col, _within = grid.cell_of(rows[:, 0], rows[:, 1])
    passes = float(outer[row, col].max())
    reach = passes if passes > cell else 0.0
    widest = float(inner.max())
    margin = max(4 * cell, min(2 * widest, 0.25 * float(np.ptp(zero[:, :2], axis=0).max())))
    depth = max(float((dem.at(rows[:, 0], rows[:, 1]) - rows[:, 2]).max()), 2 * dz)
    low, high = zero[:, :2].min(axis=0) - margin, zero[:, :2].max(axis=0) + margin
    gx, gy = np.meshgrid(np.linspace(low[0], high[0], 15), np.linspace(low[1], high[1], 15))
    around = dem.at(gx, gy)
    lo = np.array([low[0], low[1], min(float(zero[:, 2].min()) - 0.5 * depth, float(around.min()) - 1.25 * depth)])
    hi = np.array([high[0], high[1], float(around.max()) + 0.4 * depth])
    size = hi - lo
    area = float(size[0] * size[1])
    wanted = min(2 * widest / 3.0, (area * size[2] / nelements) ** (1 / 3))
    k = float(np.clip(6 * wanted / depth, K_MIN, K_MAX))
    count = int(np.clip(area * size[2] * k / wanted ** 3, nelements, max(nelements, CUT_ELEMENTS)))
    spacing = max((area * size[2] * k / count) ** (1 / 3), cell)
    near_in = ring(inner, min(0.2 * margin, 0.5 * widest), spacing)
    positive = [on_ground(near_in), on_ground(ring(inner, 0.5 * widest, spacing))]
    negative = [np.zeros((0, 3))]
    for share in (0.25, 0.5, 0.9):
        negative.append(on_ground(ring(outer, share * margin, spacing)))
        down = ring(outer, reach + share * margin, spacing)
        negative.extend(on_ground(down, f * depth) for f in (0.3, -0.4, -0.8, -1.2))
    for x, y in inside:
        top = float(dem.at(np.array([x]), np.array([y]))[0])
        here = rows[np.hypot(rows[:, 0] - x, rows[:, 1] - y) < 1e-6]
        bottom = float(here[:, 2].max()) if len(here) else top - 0.5 * depth
        positive.append(np.array([(x, y, bottom + f * (top - bottom)) for f in (0.35, 0.65, 1.0, 1.3)]))
        if len(here):
            negative.append(np.array([(x, y, bottom - max(2 * dz, 0.15 * depth))]))
    positive, negative = np.vstack(positive), np.vstack(negative)
    stretch = np.array([1.0, 1.0, k])
    tree = cKDTree(zero * stretch)
    points = np.vstack([zero, positive, negative])
    values = np.concatenate([np.zeros(len(zero)), tree.query(positive * stretch)[0], -tree.query(negative * stretch)[0]])
    data = [_row(p[0], p[1], p[2] * k, val=float(v)) for p, v in zip(points, values)]
    for o in orientations:
        if str(o[0]) == name:
            n = scaled_normal(np.array(o[4:7], dtype=np.float64), k)[0]
            data.append(_row(float(o[1]), float(o[2]), float(o[3]) * k, gradient=n))
    box = Box([float(lo[0]), float(lo[1]), float(lo[2]) * k], [float(hi[0]), float(hi[1]), float(hi[2]) * k], k, count)
    fitted = Fitted(_solve(f"cut {name}", data, box.lo, box.hi, count), "elevation", k, dem, box.lo[2], box.hi[2], gain=0.0)
    return fitted, box, positive[:, :2]


def wall_misses(fitted: Fitted, rows: np.ndarray, reach: float) -> list:
    """How far the surface of a field passes from each row: the zero nearest to it along its column,
    within ``reach`` metres; None without one."""
    heights = np.linspace(-reach, reach, 121)
    grid = fitted.at(rows[:, 0:1], rows[:, 1:2], rows[:, 2:3] + heights[None, :])
    misses: list = []
    for row in grid:
        where = np.nonzero(np.sign(row[:-1]) * np.sign(row[1:]) <= 0)[0]
        t = row[where] / (row[where] - row[where + 1] + 1e-30)
        misses.append(float(np.min(np.abs(heights[where] + t * (heights[1] - heights[0])))) if len(where) else None)
    return misses


def wall_function(frame: Frame, fitted: Fitted, box: Box, seeds: np.ndarray, xyz) -> np.ndarray:
    """The signed function of a field at the evaluated voxels: the field inside its box, negative beyond
    it (under the box too: a field says nothing there), without the bits not joined to a place known
    inside."""
    from scipy import ndimage

    x, y, z = xyz
    inside = (x >= box.lo[0]) & (x <= box.hi[0]) & (y >= box.lo[1]) & (y <= box.hi[1]) & (z >= box.lo[2] / box.k)
    out = np.full(len(x), -BIG, dtype=np.float32)
    out[inside] = fitted.at(x[inside], y[inside], z[inside]).astype(np.float32)
    cube = frame.volume(out)
    positive = (cube > 0) & frame.under
    if positive.any():
        labels, count = ndimage.label(positive)
        rows, cols, _within = frame.grid.cell_of(seeds[:, 0], seeds[:, 1])
        joined = np.unique(labels[rows, cols, :])
        joined = joined[joined > 0]
        if len(joined):
            drop = np.ones(count + 1, dtype=bool)
            drop[joined] = False
            drop[0] = False
            cube[drop[labels]] = -frame.grid.cell
    return cube[frame.evaluated]


@dataclass
class Cut:
    """What a cut gives the painter: its signed function, its report."""

    function: np.ndarray
    info: dict


def _parts_without_rows(plan: Plan, table: BaseRows) -> int:
    """The separate parts of a plan that no row of the floor stands on."""
    from scipy import ndimage

    labels, count = ndimage.label(plan.mask, structure=np.ones((3, 3)))
    return count - len(set(labels[table.rows, table.cols].tolist()) - {0})


def build_cut(frame: Frame, name: str, spec: dict, orientations: list, nelements: int,
              xyz, notes: list, opening: np.ndarray | None = None) -> Cut | None:
    """A cut from its entry in the job, None when there is not enough to place it. The floor is explicit
    on the plan (:func:`floors`) unless rows marked ``wall`` ask for a field (:func:`wall_field`). ``notes``
    collects the warnings; ``opening``: the raster of where the cut opens, the ground without it."""
    grid, dem = frame.grid, frame.dem
    surface = dem if opening is None else Dem(grid, opening)
    points, walls = split_base(spec.get("base"))
    if not len(points):
        return None
    profile = str(spec.get("profile") or "bowl")
    if profile not in PROFILES:
        raise ValueError(f"unknown profile of cut {name}: {profile}")
    base = points[~walls] if (~walls).any() else points
    inside = _rows(spec.get("inside"), 2)
    if not len(inside):
        inside = np.unique(base[:, :2], axis=0)
    outside = _rows(spec.get("outside"), 2)
    deepest = max(float((surface.at(base[:, 0], base[:, 1]) - base[:, 2]).max()), frame.dz)
    plan, limit = cut_plan(spec, grid, inside, outside, deepest)
    if not plan.mask.any():
        return None
    if plan.edge == "estimated":
        notes.append({"code": "edge_estimated", "unit": name, "limit": limit, "effect": "the volume may be overstated"})
    table = base_rows(base, plan, grid, surface)
    depths, held = floors(plan, table, grid, surface, base)
    for x, y, distance in zip(base[:, 0], base[:, 1], table.past):
        if distance > 0:
            notes.append({"code": "base_outside_outline", "unit": name, "x": float(x), "y": float(y),
                          "distance": float(distance)})
    if held[profile].any():
        notes.append({"code": "base_near_edge", "unit": name, "rows": int(held[profile].sum())})
    if float(table.t.max()) < RIM_T:
        notes.append({"code": "floor_unmeasured", "unit": name})
        reached, measure = float(depths[profile].max()), float(table.depth.max())
        if reached > measure + frame.dz:  # with a row away from the edge the deepest measure stops it
            notes.append({"code": "floor_past_measure", "unit": name, "floor": reached, "measure": measure})
    elif float(table.depth[table.t < RIM_T].max(initial=0.0)) > float(table.depth[table.t >= RIM_T].max()) + frame.dz:
        notes.append({"code": "rim_deeper", "unit": name, "depth": float(table.depth[table.t < RIM_T].max()),
                      "measure": float(table.depth[table.t >= RIM_T].max())})
    parts = _parts_without_rows(plan, table)
    if parts:
        notes.append({"code": "plan_part_unmeasured", "unit": name, "parts": parts})
    room = np.maximum(surface.filled - frame.zmin, 0.0)
    if np.any((depths[profile] > room + 1e-9) & plan.mask & dem.mask):
        notes.append({"code": "cut_reaches_zmin", "unit": name})
    within = plan.mask & dem.mask
    depths = {p: np.minimum(depth, room) for p, depth in depths.items()}
    info = {"edge": plan.edge, "profile": profile, "plan_area": float(plan.mask.sum() * grid.cell ** 2),
            "volume_range": {p: float(depth[within].sum() * grid.cell ** 2) for p, depth in depths.items()}}
    info["cut_volume_range"] = dict(info["volume_range"])  # run() puts the painted fills in the other one
    if walls.any():
        fitted, box, seeds = wall_field(frame, name, plan, points, inside, orientations, nelements)
        span = max(float(np.ptp(points[:, 2])), 4 * frame.dz, 1.0)
        info.update(field=True, vertical=box.k, elements=box.elements, base_miss=wall_misses(fitted, points, span),
                    base_capped=[False] * len(points))
        return Cut(wall_function(frame, fitted, box, seeds, xyz), info)
    floor = surface.filled - depths[profile]
    miss = np.abs(floor[table.rows, table.cols] - base[:, 2])
    info.update(field=False, base_miss=[float(v) for v in miss], base_capped=[bool(v) for v in held[profile]])
    return Cut(plan_function(frame, plan, floor), info)


class FillTops:
    """The tops of the fills of a cut: rasters of depth under the ground, each through the holes that saw it,
    by inverse distance. Not a field, for the reason the floor is not one: two or three holes do not tell how a
    contact tilts, and a field across a pit on a slope kept it level, so that a fill came through what covers it
    on one side and sank under it on the other. A depth follows the ground unless the holes say otherwise.

    The first raster is :attr:`opening`, where the cut opens: hole by hole the top of the first fill met,
    whichever it is. It is also the top of the youngest fill, so what covers the cut takes none of its space."""

    def __init__(self, dem: Dem, depths: dict):
        self.dem = dem
        self.values = {unit: Dem(dem.grid, depth) for unit, depth in depths.items()}

    def raster(self, unit: str) -> np.ndarray:
        return self.dem.filled - self.values[unit].filled

    @property
    def opening(self) -> np.ndarray:
        return self.raster(next(iter(self.values)))

    def signed(self, unit: str, x, y, z) -> np.ndarray:
        """Positive under the top of ``unit``."""
        return self.dem.at(x, y) - self.values[unit].at(x, y) - np.asarray(z, dtype=np.float64)


def fit_fills(frame: Frame, fills: list, contacts: list, covered: bool = False) -> FillTops | None:
    """The tops that order the ``fills`` of a cut (top-down), None when they have no contact; one fill
    needs its top only when a layer lies on it (``covered``), else it has all of the cut. The first fill
    with a contact has :attr:`FillTops.opening` as its top; a deeper fill stays under the one above it."""
    if len(fills) < 2 and not covered:
        return None
    rows = [c for c in contacts if c[0] in fills]
    if not rows:
        return None
    grid = frame.grid
    gx, gy = (a.ravel() for a in np.meshgrid(grid.xs, grid.ys))

    def raster(chosen: list) -> np.ndarray:
        x, y = np.array([r[1] for r in chosen], float), np.array([r[2] for r in chosen], float)
        depth = np.maximum(frame.dem.at(x, y) - np.array([r[3] for r in chosen], float), 0.0)
        weight = np.array([r[4] for r in chosen], float)[:, None]
        return _spread(gx, gy, x, y, weight, depth[:, None])[:, 0].reshape(grid.height, grid.width)

    first: dict = {}  # the highest fill top of each hole; a row without a hole stands alone
    for i, r in enumerate(rows):
        key = r[5] if r[5] is not None else ("row", i)
        if key not in first or r[3] > first[key][3]:
            first[key] = r
    depths, last = {}, None
    for unit in fills:
        own = [r for r in rows if r[0] == unit]
        if not own:
            continue
        if last is None:
            depths[unit] = raster(list(first.values()))
        else:
            depths[unit] = np.maximum(raster(own), last + 0.1 * frame.dz)
        last = depths[unit]
    return FillTops(frame.dem, depths)


# ---------------------------------------------------------------------- the painter
@dataclass
class Painted:
    """The units from the top of the column down, with the cumulative function of each one:
    ``phi[i]`` > 0 on the voxels of unit i and of those after it in the list."""

    units: list
    phi: list
    labels: np.ndarray
    removed: dict = field(default_factory=dict)  # unit -> columns taken from it by ``absent``


def absent_rasters(job: dict, grid: Grid) -> dict:
    """``job["absent"]``: unit -> a boolean raster (a ``.npy`` on the grid, or the array) of where the unit is not."""
    out = {}
    for unit, raster in (job.get("absent") or {}).items():
        mask = np.load(raster, allow_pickle=False) if isinstance(raster, str) else np.asarray(raster)
        if mask.shape != (grid.height, grid.width):
            raise ValueError(f"the raster of {unit} is {mask.shape}, the grid {(grid.height, grid.width)}")
        out[str(unit)] = mask.astype(bool)
    return out


def paint(frame: Frame, column: list, fills: dict, series: dict, cuts: dict, fill_fields: dict, xyz,
          absent: dict | None = None, erosions: dict | None = None) -> Painted:
    """The units on the voxels (see the head of this file). ``series``: unit -> :class:`Fitted` of its
    series; ``cuts``: cut -> signed function at the evaluated voxels; ``fill_fields``: cut ->
    :class:`FillTops` of its fills; ``absent``: unit -> raster of the columns without it (see the head of this
    file); ``erosions``: unit -> the :class:`Fitted` that holds its erosional base. Units without a function
    take no voxels."""
    x, y, z = xyz
    raw: dict = {}
    absent = {u: m for u, m in (absent or {}).items() if dict(column).get(u) == "layer"}
    names = [u for u, _kind in column]
    to_above, to_below, removed = {}, {}, {}
    for unit, mask in absent.items():
        there = np.zeros(mask.shape, dtype=bool)
        own_series = series.get(unit)
        for other, kind in column[:names.index(unit)]:
            if kind == "layer" and own_series is not None and series.get(other) is own_series:
                there |= ~absent.get(other, np.zeros(mask.shape, dtype=bool))
        to_above[unit], to_below[unit] = mask & there, mask & ~there

    def on_points(mask: np.ndarray) -> np.ndarray:
        return Dem(frame.grid, mask.astype(np.float64)).at(x, y) > 0.5

    def columns_lost(unit: str, own: np.ndarray, phi: np.ndarray) -> int:
        """The columns of ``absent`` where the unit had voxels of its own under the ground."""
        grid = frame.grid
        mine = (own > 0) & (phi <= 0) & (z < frame.dem.at(x, y))
        cells = np.zeros(absent[unit].shape, dtype=bool)
        rows = np.clip(((grid.y0 - y[mine]) / grid.cell).astype(int), 0, grid.height - 1)
        cols = np.clip(((x[mine] - grid.x0) / grid.cell).astype(int), 0, grid.width - 1)
        cells[rows, cols] = True
        return int((cells & absent[unit]).sum())

    def signed(unit: str, fitted) -> np.ndarray:
        if isinstance(fitted, FillTops):
            return fitted.signed(unit, x, y, z).astype(np.float32)
        key = id(fitted)
        if key not in raw:
            raw[key] = fitted.at(x, y, z).astype(np.float32)
        out = (fitted.values[unit] - raw[key]) / (fitted.gain * fitted.k)
        return np.nan_to_num(out, nan=-BIG).astype(np.float32)

    phi = np.full(len(x), -BIG, dtype=np.float32)
    stages: list = []  # (unit, cumulative function), from the bottom of the column
    highest_layer = next(u for u, kind in column if kind == "layer")
    youngest = {}  # the first fill of each cut, going down the column
    for unit, kind in column:
        if kind == "fill":
            youngest.setdefault(fills[unit], unit)
    for unit, kind in reversed(column):
        if unit in (erosions or {}):  # everything older ends at the base of the unit, as under a cut with no edge
            under = signed(BASE + unit, erosions[unit])
            phi = np.minimum(phi, under)
            stages = [(u, np.minimum(p, under)) for u, p in stages]
        if kind == "cut":
            if unit in cuts:
                against = -cuts[unit]
                phi = np.minimum(phi, against)
                stages = [(u, np.minimum(p, against)) for u, p in stages]
            continue
        if kind == "fill":
            cut = fills[unit]
            if cut not in cuts:
                own = None
            else:
                fitted = fill_fields.get(cut)
                covered = any(k == "layer" for _u, k in column[:names.index(unit)])
                if fitted is None or unit not in fitted.values or (unit == youngest[cut] and not covered):
                    own = cuts[cut]  # all that is left of the cut: nothing younger can have it
                else:
                    own = np.minimum(signed(unit, fitted), cuts[cut])
        elif unit == highest_layer:
            own = np.full(len(x), BIG, dtype=np.float32)  # its top is the ground: it has all that is left
        else:
            fitted = series.get(unit)
            own = signed(unit, fitted) if fitted is not None and unit in fitted.values else None
            if own is not None and unit in absent:
                removed[unit] = columns_lost(unit, own, phi)
                if to_above[unit].any():  # it takes nothing there: the next layer up has that space
                    own = np.where(on_points(to_above[unit]), -BIG, own)
        if own is not None:
            phi = np.maximum(phi, own)
        stages.append((unit, phi.copy()))
    stages[-1] = (stages[-1][0], np.full(len(x), BIG, dtype=np.float32))  # the top: all that is left
    stages.reverse()
    units = [u for u, _p in stages]
    kinds = dict(column)
    for i, (unit, top) in enumerate(stages):
        if unit not in to_below or not to_below[unit].any():
            continue
        at = on_points(to_below[unit])
        below = i + 1
        while below < len(stages):  # the space of a pit is its own, and every set on the way holds what is passed on
            cut = fills.get(units[below]) if kinds.get(units[below]) == "fill" else None
            if cut in cuts:
                top = np.minimum(top, -cuts[cut])
            stages[below] = (units[below], np.where(at, np.maximum(stages[below][1], top), stages[below][1]))
            if cut is None:
                break
            below += 1
    index = np.zeros(len(x), dtype=np.int16)
    for i in range(1, len(stages)):
        index[stages[i][1] > 0] = i
    labels = np.full(frame.shape, -1, dtype=np.int16)
    labels[frame.evaluated] = index
    labels[~frame.under] = -1
    return Painted(units, [p for _u, p in stages], labels, removed)


def top_of(frame: Frame, phi: np.ndarray) -> np.ndarray:
    """The top of a cumulative set on the raster: the highest voxel of the set under the DEM, moved
    to the zero of its function between it and the voxel above (at most the DEM). An overhang keeps
    the highest crossing; NaN outside the DEM and where the set stays below the box."""
    cube = frame.volume(phi)
    mask = frame.under & (cube > 0)
    found = mask.any(axis=2)
    last = frame.nz - 1 - np.argmax(mask[:, :, ::-1], axis=2)
    rows, cols = np.indices(found.shape)
    here = cube[rows, cols, last]
    above = cube[rows, cols, np.minimum(last + 1, frame.nz - 1)]
    z = frame.zc[last].copy()
    with np.errstate(divide="ignore", invalid="ignore"):
        crossed = (above <= 0) & (last + 1 < frame.nz)
        z = np.where(crossed, z + frame.dz * here / (here - above), np.inf)
    z = np.minimum(z, frame.dem.filled)
    return np.where(found & frame.dem.mask, z, np.nan).astype(np.float32)


def _mesh(function: np.ndarray, spacing: tuple, origin: tuple) -> tuple[np.ndarray, np.ndarray]:
    """Marching cubes of a 3-D function positive inside; vertices in world metres (``origin`` the
    centre of its first voxel, rows going south), faces outward. Beyond the array the function is
    the mirror of its border, so the surface closes on the faces of the outer voxels."""
    from skimage import measure

    a = np.pad(function, 1, mode="edge")
    shell = np.ones(a.shape, dtype=bool)
    shell[1:-1, 1:-1, 1:-1] = False
    a[shell] = -np.abs(a[shell])
    a[a == 0] = -1e-6  # a voxel exactly on the level makes triangles without area
    verts, faces, _n, _v = measure.marching_cubes(a, level=0.0, allow_degenerate=True, method="lewiner")
    verts = verts - 1.0
    cell, dz = spacing
    world = np.column_stack([origin[0] + verts[:, 1] * cell, origin[1] - verts[:, 0] * cell,
                             origin[2] + verts[:, 2] * dz])
    faces = faces.astype(np.int32)
    if mesh_volume(world, faces) < 0:
        faces = faces[:, ::-1]
    return world, faces


def mesh_volume(vertices: np.ndarray, faces: np.ndarray) -> float:
    """The signed volume of a closed mesh (positive with the faces outward)."""
    origin = vertices.mean(axis=0)
    a, b, c = (vertices[faces[:, i]] - origin for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def solids(frame: Frame, painted: Painted, progress=None) -> dict:
    """One closed mesh per unit that has voxels: ``{unit: (vertices, faces)}``."""
    out = {}
    ground = frame.ground()
    grid = frame.grid
    for i, unit in enumerate(painted.units):
        mine = painted.labels == i
        if not mine.any():
            continue
        spans = []
        for axis in range(3):
            hit = np.nonzero(mine.any(axis=tuple(a for a in range(3) if a != axis)))[0]
            spans.append(slice(max(int(hit[0]) - 1, 0), min(int(hit[-1]) + 2, frame.shape[axis])))
        spans = tuple(spans)
        s = np.minimum(frame.volume(painted.phi[i], 0.0), ground)
        if i + 1 < len(painted.phi):
            s = np.minimum(s, -frame.volume(painted.phi[i + 1], 0.0))
        s = s[spans]
        origin = (grid.x0 + (spans[1].start + 0.5) * grid.cell, grid.y0 - (spans[0].start + 0.5) * grid.cell,
                  float(frame.zc[spans[2].start]))
        out[unit] = _mesh(s, (grid.cell, frame.dz), origin)
        if progress is not None:
            progress((i + 1) / len(painted.units), unit)
    return out


# ---------------------------------------------------------------------- leave-one-out
def fold_groups(holes: list, folds: int, seed: int = SEED) -> list:
    """The holes in at most ``folds`` groups of about the same size, by a seeded shuffle."""
    order = list(sorted(set(holes)))
    if len(order) < 2:
        return []
    np.random.default_rng(seed).shuffle(order)
    return [list(g) for g in np.array_split(np.array(order, dtype=object), min(int(folds), len(order)))]


def _coarse_cells(grid: Grid) -> tuple[np.ndarray, np.ndarray]:
    """Rows and columns of the coarse raster the jackknife is computed on."""
    step = max(int(math.ceil(math.sqrt(grid.width * grid.height / JACKKNIFE_CELLS))), 1)
    rows = np.arange(step // 2, grid.height, step)
    cols = np.arange(step // 2, grid.width, step)
    return rows, cols


def jackknife(surfaces: list) -> np.ndarray:
    """The jackknife variance of the estimates of a raster, from one surface per group."""
    stack = np.array(surfaces, dtype=np.float64)
    good = np.isfinite(stack).sum(axis=0)
    with np.errstate(all="ignore"):
        spread = np.nansum((stack - np.nanmean(stack, axis=0)) ** 2, axis=0)
        out = (good - 1) / np.maximum(good, 1) * spread
    return np.where(good >= 2, out, np.nan)


def _to_full(coarse: np.ndarray, rows: np.ndarray, cols: np.ndarray, grid: Grid, mask: np.ndarray) -> np.ndarray:
    """A coarse raster on the full grid (bilinear), NaN outside the mask."""
    from scipy import ndimage

    known = np.isfinite(coarse)
    if not known.any():
        return np.full(mask.shape, np.nan, dtype=np.float32)
    index = ndimage.distance_transform_edt(~known, return_distances=False, return_indices=True)
    filled = coarse[tuple(index)]
    r = np.clip(np.interp(np.arange(grid.height), rows, np.arange(len(rows))), 0, len(rows) - 1)
    c = np.clip(np.interp(np.arange(grid.width), cols, np.arange(len(cols))), 0, len(cols) - 1)
    rr, cc = np.meshgrid(r, c, indexing="ij")
    out = ndimage.map_coordinates(filled, [rr, cc], order=1, mode="nearest")
    return np.where(mask, out, np.nan).astype(np.float32)


def leave_one_out(frame: Frame, series: list, contacts: list, orientations: list, order: list, k: float,
                  nelements: int, folds: int, seed: int, progress=None, faults: dict | None = None) -> tuple[dict, dict]:
    """Each group of boreholes left out in turn, the fields fitted again without them: the errors at
    the contacts left out (``{unit: {"rmse", "mae", "n", "nan"}}``), and the jackknife variance of
    every contact on the raster. Cuts and fills stay out of it: they have too few points to lose some.
    ``faults``: series name -> the faults that displace it, with the throw of the whole run."""
    names = {str(u) for s in series for u in s["units"]}
    used = [c for c in contacts if c[0] in names]
    groups = fold_groups([c[5] for c in used], folds, seed)
    if len(groups) < 2:
        return {}, {}
    grid = frame.grid
    rows, cols = _coarse_cells(grid)
    rr, cc = np.meshgrid(rows, cols, indexing="ij")
    wide_x, wide_y = grid.xs[cc].ravel(), grid.ys[rr].ravel()
    errors: dict = {}
    surfaces: dict = {}
    total = len(groups) * len(series)
    done = 0
    for group in groups:
        out = set(group)
        kept = [c for c in contacts if c[5] not in out]
        held = [c for c in used if c[5] in out]
        for spec in series:
            members = {str(u) for u in spec["units"]}
            fitted = None
            if any(c[0] in members for c in kept):
                try:
                    fitted = fit_series(frame, spec, kept, orientations, order, k, nelements,
                                        faults=(faults or {}).get(str(spec.get("name")), ()))
                except Exception:  # noqa: BLE001 - a fold that cannot be solved counts as errors missing
                    fitted = None
            for unit in sorted(members):
                mine = [c for c in held if c[0] == unit]
                if fitted is None or unit not in fitted.values:
                    if mine:
                        errors.setdefault(unit, []).extend([np.nan] * len(mine))
                    continue
                value = fitted.values[unit]
                if mine:
                    x = np.array([c[1] for c in mine])
                    y = np.array([c[2] for c in mine])
                    z = np.array([c[3] for c in mine])
                    errors.setdefault(unit, []).extend((crossing(fitted, value, x, y) - z).tolist())
                surfaces.setdefault(unit, []).append(crossing(fitted, value, wide_x, wide_y).reshape(rr.shape))
            done += 1
            if progress is not None:
                progress(done / total)
    loo = {}
    for unit, values in errors.items():
        e = np.array(values, dtype=np.float64)
        good = e[np.isfinite(e)]
        loo[unit] = {"rmse": float(np.sqrt(np.mean(good ** 2))) if len(good) else None,
                     "mae": float(np.mean(np.abs(good))) if len(good) else None, "n": int(len(good)),
                     "nan": int(len(e) - len(good))}
    variance = {u: _to_full(jackknife(s), rows, cols, grid, frame.dem.mask) for u, s in surfaces.items() if len(s) >= 2}
    return loo, variance


# ---------------------------------------------------------------------- unconformities and faults
def check_marks(job: dict, column: list) -> tuple[dict, list]:
    """``job["unconformities"]`` (``{unit: "erode" | "onlap"}``) and ``job["faults"]`` (dictionaries with
    ``name``, ``trace``, ``dip``, ``dip_direction``, ``throw`` or None, ``sealed_by`` or None), checked."""
    kinds = dict(column)
    marks = {}
    for unit, kind in (job.get("unconformities") or {}).items():
        unit, kind = str(unit), str(kind)
        if kind not in ("erode", "onlap"):
            raise ValueError(f"unknown kind of unconformity at the base of {unit}: {kind} (erode, onlap)")
        if kinds.get(unit) != "layer":
            raise ValueError(f"an unconformity goes at the base of a layer of the column, not of {unit}")
        marks[unit] = kind
    faults, names = [], set()
    for raw in job.get("faults") or ():
        fault = dict(raw)
        fault["name"] = str(fault.get("name") or f"F{len(faults) + 1}")
        if fault["name"] in names:
            raise ValueError(f"two faults are called {fault['name']}")
        names.add(fault["name"])
        dip = float(fault.get("dip", 90.0))
        if not 0.0 < dip <= 90.0:
            raise ValueError(f"the dip of the fault {fault['name']} must be over 0 and at most 90 degrees: {dip}")
        fault["dip"], fault["dip_direction"] = dip, float(fault.get("dip_direction", 0.0)) % 360.0
        sealed = fault.get("sealed_by")
        if sealed is not None and str(sealed) not in kinds:
            raise ValueError(f"the fault {fault['name']} is sealed by {sealed}, not a unit of the column")
        fault["sealed_by"] = None if sealed is None else str(sealed)
        faults.append(fault)
    return marks, faults


def split_series(series: list, order: list, boundaries) -> list:
    """The series cut at each boundary: the units of the column from a boundary up are one part, those under
    it another, so no field spans an unconformity or the seal of a fault. A part keeps the name of the
    series with ``under <boundary>`` after it; with no boundary in a series it is left as it is."""
    position = {u: i for i, u in enumerate(order)}
    cuts = sorted({position[b] for b in boundaries if b in position})
    out = []
    for spec in series:
        groups: dict = {}
        for unit in spec["units"]:
            below = [c for c in cuts if c < position[unit]]  # the boundaries above this unit
            groups.setdefault(below[-1] if below else -1, []).append(unit)
        if len(groups) == 1:
            out.append(spec)
            continue
        for key, units in sorted(groups.items()):
            name = str(spec.get("name")) if key < 0 else f"{spec.get('name')} under {order[key]}"
            out.append({**spec, "name": name, "units": units})
    return out


def older_layers(column: list, unit: str) -> list:
    """The layers under ``unit`` in the column."""
    names = [u for u, _k in column]
    return [u for u, kind in column[names.index(unit) + 1:] if kind == "layer"]


def erosion_contacts(contacts: list, column: list, unit: str) -> list:
    """The points of the base of ``unit``: in each borehole that has its top, the highest contact of an older
    layer, which is where the borehole leaves ``unit`` for what the erosion left."""
    older = set(older_layers(column, unit))
    holes = {c[5] for c in contacts if c[0] == unit}
    best: dict = {}
    for c in contacts:
        if c[5] in holes and c[0] in older and (c[5] not in best or c[3] > best[c[5]][3]):
            best[c[5]] = c
    return list(best.values())


def displaces(fault: dict, unit: str, order: list) -> bool:
    """A fault moves a unit: the unit is older than the unit that seals the fault (all, without a seal)."""
    sealed = fault.get("sealed_by")
    return sealed is None or order.index(unit) > order.index(sealed)


def column_crossing(values: np.ndarray, heights: np.ndarray, value: float) -> float:
    """The highest height where a column of values crosses ``value``, NaN without a crossing."""
    d = values - value
    change = np.nonzero(np.sign(d[:-1]) * np.sign(d[1:]) <= 0)[0]
    change = [i for i in change if np.isfinite(d[i]) and np.isfinite(d[i + 1])]
    if not change:
        return float("nan")
    i = change[-1]
    t = d[i] / (d[i] - d[i + 1]) if d[i] != d[i + 1] else 0.0
    return float(heights[i] + t * (heights[i + 1] - heights[i]))


def model_offsets(frame: Frame, fitted: Fitted, fault: dict) -> dict:
    """The offset of each contact of a faulted series at the middle of the trace, in the model: the contact
    of the footwall extended across the fault minus that of the hanging wall, from
    ``evaluate_feature_block_value`` (each side as a block of its own, at the same column)."""
    trace = fault_trace(frame, fault)
    towards, _n, _u = fault_unit_vectors(fault)
    x, y = trace[len(trace) // 2, :2] + towards * 2 * frame.grid.cell
    heights = np.linspace(fitted.zlo, fitted.zhi, COLUMN_SAMPLES)
    pts = np.column_stack([np.full_like(heights, x), np.full_like(heights, y), heights])
    name = fault_feature(fault["name"])
    sides = {side: np.asarray(fitted.model.evaluate_feature_block_value(fitted.name, pts, {name: side}),
                              dtype=np.float64) for side in (1, -1)}
    out = {}
    for unit, value in fitted.values.items():
        hanging, foot = (column_crossing(sides[s], heights, value) for s in (1, -1))
        if np.isfinite(hanging) and np.isfinite(foot):
            out[unit] = float((foot - hanging) / fitted.k)
    return out


def relations(fields: dict, units_of: dict, marks: dict, faults: list, column: list) -> dict:
    """What cuts what, from ``get_feature_relations`` of every model of the run: per fault the units it
    displaces and the unconformities it ends on; per unconformity its kind, the surface (``base of <unit>``
    for an erosion, the older unit for an onlap), the field of LoopStructural that holds it and its value,
    the units above it and those it truncates (an erosion: every older unit, as the painter does)."""
    out = {"faults": {f["name"]: {"displaces": [], "truncated_by": [], "sealed_by": f.get("sealed_by")}
                      for f in faults},
           "unconformities": {u: {"kind": kind, "truncates": [], "faults": [], "above": [], "surface": None}
                              for u, kind in marks.items()}}
    names = [u for u, _k in column]
    fault_of = {fault_feature(f["name"]): f["name"] for f in faults}
    seen = set()
    for fitted in fields.values():
        if fitted.model is None or id(fitted.model) in seen:
            continue
        seen.add(id(fitted.model))
        rel = fitted.model.get_feature_relations()
        for feature, entry in (rel.get("features") or {}).items():
            units = units_of.get(feature, [])
            for f in entry.get("faults") or ():
                if f in fault_of:
                    out["faults"][fault_of[f]]["displaces"].extend(units)
        made = {}  # the unconformities of this model: name -> the unit marked
        for uc, entry in (rel.get("unconformities") or {}).items():
            feature = str(entry.get("feature"))
            for unit, kind in marks.items():
                below = older_layers(column, unit)
                if kind == "onlap" and entry.get("onlap") and below and below[0] in units_of.get(feature, []):
                    made[uc] = unit
                elif kind == "erode" and not entry.get("onlap") and (unit in units_of.get(feature, [])
                                                                    or feature == BASE + unit):
                    made[uc] = unit
            if uc in made:
                out["unconformities"][made[uc]].update(feature=feature, value=entry.get("value"))
        for f, entry in (rel.get("faults") or {}).items():
            for t in entry.get("truncated_by") or ():
                unit = made.get(str(t.get("unconformity")))
                if f in fault_of and unit is not None:
                    out["faults"][fault_of[f]]["truncated_by"].append(unit)
                    out["unconformities"][unit]["faults"].append(fault_of[f])
    modelled = {u for units in units_of.values() for u in units}
    for unit, entry in out["unconformities"].items():
        entry["above"] = names[:names.index(unit) + 1] if unit in names else []
        if entry.get("kind") == "erode":  # the painter ends every older unit on the base (see paint)
            entry["surface"] = BASE + unit
            entry["truncates"] = [u for u in older_layers(column, unit) if u in modelled]
        elif entry.get("feature") is not None:
            entry["surface"] = older_layers(column, unit)[0]
    for entry in out["faults"].values():
        entry["displaces"] = sorted(set(entry["displaces"]), key=names.index)
        entry["truncated_by"] = sorted(set(entry["truncated_by"]))
    for entry in out["unconformities"].values():
        entry["truncates"] = sorted(set(entry.get("truncates", [])), key=names.index)
        entry["faults"] = sorted(set(entry.get("faults", [])))
    return out


def check_relations(rel: dict, faults: list, column: list, fills: dict, contacts: list, dz: float,
                    frame: Frame) -> tuple[dict, list]:
    """The relations against the column, as a Harris matrix would read them: the offsets of the contacts in
    the data across each fault, and the warnings when they disagree (only warnings: the model is kept).

    * ``fault_cuts_younger``: a fault displaces a unit not older than the unit that seals it;
    * ``fault_offset_above_seal``: a contact younger than the seal is offset in the data;
    * ``fault_offset_disagrees``: a contact the fault displaces is offset the other way, or by under a third
      of the throw;
    * ``fault_ends_under_younger``: an erosion truncates a fault that displaces units above it;
    * ``fault_cut_not_displaced``: a cut older than the fault, which the model does not displace."""
    names = [u for u, _k in column]
    kinds = dict(column)
    notes, offsets = [], {}
    least = max(OFFSET_SEEN, 2 * dz)
    for fault in faults:
        name, sealed = fault["name"], fault.get("sealed_by")
        entry = rel["faults"][name]
        layers = [u for u, k in column if k == "layer"]
        data = fault_offsets(frame, fault, contacts, layers)
        offsets[name] = data
        throw = float(fault.get("throw") or 0.0)
        for unit in entry["displaces"]:
            if not displaces(fault, unit, names):
                notes.append({"code": "fault_cuts_younger", "fault": name, "unit": unit, "sealed": sealed})
        for unit, offset in data.items():
            if not displaces(fault, unit, names) and abs(offset) > least:
                notes.append({"code": "fault_offset_above_seal", "fault": name, "unit": unit, "offset": offset,
                              "sealed": sealed})
            elif displaces(fault, unit, names) and abs(throw) > least and (offset * throw < 0
                                                                          or abs(offset) < abs(throw) / 3):
                notes.append({"code": "fault_offset_disagrees", "fault": name, "unit": unit, "offset": offset,
                              "throw": throw})
        for unit in entry["truncated_by"]:
            if unit in names and any(displaces(fault, u, names) for u in names[:names.index(unit) + 1]
                                     if kinds.get(u) == "layer"):
                notes.append({"code": "fault_ends_under_younger", "fault": name, "unit": unit})
        for unit, kind in column:
            if kind == "cut" and any(fills.get(f) == unit for f in fills) and displaces(fault, unit, names):
                notes.append({"code": "fault_cut_not_displaced", "fault": name, "unit": unit})
    return offsets, notes


# ---------------------------------------------------------------------- the run
def run(job: dict, dem: np.ndarray, progress=None) -> Result:
    """The model of ``job`` on ``dem``; ``progress(fraction, phase, **info)`` says where it is."""
    global SOLVER
    say = progress or (lambda *_a, **_k: None)
    say(0.0, "fit")
    frame = Frame(job, dem)
    column = check_column(job)
    fills = {str(a): str(b) for a, b in (job.get("fills") or {}).items()}
    contacts = contact_table(job)
    orientations = list(job.get("orientations") or ())
    options = job.get("options") or {}
    nelements = int(options.get("nelements") or NELEMENTS)
    SOLVER = Solver(options.get("solver") or "python", options.get("precision"))
    order = [u for u, _k in column]
    series_specs = list(job.get("series") or ())
    if not series_specs:
        raise ValueError("the job has no series")
    for spec in series_specs:
        wrong = [u for u in spec["units"] if u in fills or dict(column).get(u) == "cut" or u not in order]
        if wrong:
            raise ValueError(f"series {spec.get('name')}: {wrong} are not layers of the column")
    marks, faults = check_marks(job, column)
    warnings: list = []
    version = loop_version()
    recent = loop_recent(version)
    if not recent:  # an environment of an older plugin: the model as before 0.4.0, said in a note
        if marks or faults:
            raise ValueError(f"unconformities and faults need LoopStructural 1.12 (this is {version or '?'}): "
                             "install LoopStructural again")
        SOLVER = Solver("python")
        warnings.append({"code": "loopstructural_old", "version": version})
    boundaries = set(marks) | {f["sealed_by"] for f in faults if f["sealed_by"] is not None}
    series_specs = split_series(series_specs, order, boundaries)
    contradicted = column_contradictions(contacts, column)
    if contradicted:
        warnings.append({"code": "column_contradicted", "holes": contradicted})
    x0, y0, x1, y1 = frame.grid.bounds
    k = options.get("vertical")
    if k is None:
        thin = thinnest_unit([c for c in contacts if c[0] not in fills], column, frame.dem)
        k = vertical_scale(thin, (x1 - x0, y1 - y0, frame.zmax - frame.zmin), nelements)
    k = float(k)
    layers = [u for u, kind in column if kind == "layer"]
    for fault in faults:
        if fault.get("throw") is None:
            moved = [u for u in layers if displaces(fault, u, order)]
            seen = fault_offsets(frame, fault, contacts, moved)
            fault["throw"] = float(np.median(list(seen.values()))) if seen else 0.0
            fault["throw_estimated"] = True
            if not seen:
                warnings.append({"code": "fault_throw_unknown", "fault": fault["name"]})
        else:
            fault["throw"], fault["throw_estimated"] = float(fault["throw"]), False
    series_of = {str(u): spec for spec in series_specs for u in spec["units"]}
    faults_of = {str(spec.get("name")): [f for f in faults if all(displaces(f, u, order) for u in spec["units"])]
                 for spec in series_specs}
    erosion_of, onlap_of = {}, {}  # series name -> what it carries
    for unit, kind in marks.items():
        below = [u for u in older_layers(column, unit) if u in series_of]
        if not below:
            warnings.append({"code": "unconformity_without_data", "unit": unit})
            continue
        host = series_of[below[0]]
        if kind == "erode":
            points = erosion_contacts(contacts, column, unit)
            if not points:
                warnings.append({"code": "unconformity_without_data", "unit": unit})
                continue
            young = series_of.get(unit)
            if young is None:  # the unit has no contact of its own (the top of the logs): a series for its base
                young = {"name": BASE + unit, "space": host.get("space", "elevation"), "units": []}
                series_specs.append(young)
                faults_of[young["name"]] = [f for f in faults if displaces(f, unit, order)]
            erosion_of[str(young["name"])] = {"unit": unit, "contacts": points}
        else:
            onlap_of[str(host.get("name"))] = below[0]
    fields: dict = {}
    by_series: dict = {}
    erosions: dict = {}
    for i, spec in enumerate(series_specs):
        name = str(spec.get("name"))
        fitted = fit_series(frame, spec, contacts, orientations, order, k, nelements, warnings,
                            faults_of.get(name, ()), erosion_of.get(name), onlap_of.get(name))
        if fitted is None:
            warnings.append({"code": "series_without_data", "series": name})
            continue
        by_series[name] = fitted
        if fitted.erosion is not None:
            erosions[erosion_of[name]["unit"]] = fitted.erosion
        for unit in spec["units"]:
            fields[str(unit)] = fitted
        say(0.05 + 0.25 * (i + 1) / len(series_specs), "fit")
    for fault in faults:
        if not any(fault in faults_of.get(n, ()) for n in by_series):
            warnings.append({"code": "fault_displaces_nothing", "fault": fault["name"]})
    missing = [u for u in layers[1:] if u not in fields or u not in fields[u].values]
    warnings.extend({"code": "unit_without_contact", "unit": u} for u in missing)
    xyz = frame.points()
    cuts: dict = {}
    fill_fields: dict = {}
    built_cuts: dict = {}
    cut_info: dict = {}
    listed = {str(c) for c in (job.get("cuts") or {})}
    for cut in (u for u, kind in column if kind == "cut" and u not in listed):
        warnings.append({"code": "cut_without_data", "unit": cut})
        cut_info[cut] = {"edge": "none"}
    for cut, spec in (job.get("cuts") or {}).items():
        cut = str(cut)
        own = [u for u, _kind in column if fills.get(u) == cut]
        covered = bool(own) and any(kind == "layer" for u, kind in column[:order.index(own[0])])
        ordered = fit_fills(frame, own, contacts, covered)
        built = build_cut(frame, cut, spec, orientations, nelements, xyz, warnings,
                          ordered.opening if covered and ordered is not None else None)
        if built is None:
            warnings.append({"code": "cut_without_data", "unit": cut})
            cut_info[cut] = {"edge": "none"}
            continue
        cuts[cut] = built.function
        built_cuts[cut] = built
        cut_info[cut] = built.info
        if ordered is not None:
            fill_fields[cut] = ordered
        if len(own) > 1 or covered:
            told = {c[0] for c in contacts}
            warnings.extend({"code": "fill_without_contact", "unit": u, "cut": cut} for u in own if u not in told)
    say(0.35, "paint")
    painted = paint(frame, column, fills, fields, cuts, fill_fields, xyz, absent_rasters(job, frame.grid), erosions)
    say(0.5, "tops")
    tops = {u: top_of(frame, p) for u, p in zip(painted.units, painted.phi)}
    say(0.55, "solids")
    meshes = solids(frame, painted, lambda f, _unit: say(0.55 + 0.15 * f, "solids"))
    volume_of_voxel = frame.grid.cell ** 2 * frame.dz
    volumes = {u: float((painted.labels == i).sum() * volume_of_voxel) for i, u in enumerate(painted.units)}
    for cut, built in built_cuts.items():
        own = [u for u, _kind in column if fills.get(u) == cut]
        if own and not built.info.get("field"):  # the fill the model has: it lies inside its own range
            built.info["volume_range"][built.info["profile"]] = sum(volumes.get(u, 0.0) for u in own)
    check = {"rows": [], "exclusions": []} if recent else None
    for spec in series_specs:
        name = str(spec.get("name"))
        fitted = by_series.get(name)
        if fitted is None or check is None:
            continue
        found = verification(fitted, name, orientations)
        check["rows"] += found["rows"]
        check["exclusions"] += found["exclusions"]
        check["rows"] += left_out(name, spec, orientations, fitted)
    units_of = {name: [str(u) for u in spec["units"]] for spec in series_specs for name in [str(spec.get("name"))]}
    rel, offsets = {}, {}
    if recent:
        rel = relations(by_series, units_of, marks, faults, column)
        offsets, notes = check_relations(rel, faults, column, fills, contacts, frame.dz, frame)
        warnings.extend(notes)
    fault_info = {}
    for fault in faults:
        model = {}
        for name, fitted in by_series.items():
            if fault in faults_of.get(name, ()):
                model.update(model_offsets(frame, fitted, fault))
        fault_info[fault["name"]] = {"throw": fault["throw"], "estimated": bool(fault.get("throw_estimated")),
                                     "dip": fault["dip"], "dip_direction": fault["dip_direction"],
                                     "sealed_by": fault.get("sealed_by"), "data_offsets": offsets.get(fault["name"], {}),
                                     "model_offsets": model}
    loo: dict = {}
    variance: dict = {}
    folds = options.get("folds")
    if folds:
        say(0.7, "loo")
        loo, variance = leave_one_out(frame, series_specs, contacts, orientations, order, k, nelements,
                                      FOLDS if folds is True else int(folds), int(options.get("seed", SEED)),
                                      lambda f: say(0.7 + 0.28 * f, "loo"), faults_of)
    info = {"vertical": k, "voxel": [frame.grid.cell, frame.grid.cell, frame.dz], "shape": list(frame.shape),
            "voxels_under_dem": int(frame.under.sum()), "cuts": cut_info, "warnings": warnings, "absent": painted.removed,
            "contact_values": {u: f.values[u] for u, f in fields.items() if u in f.values},
            "series": [{"name": str(s.get("name")), "space": s.get("space"), "units": list(s["units"])}
                       for s in series_specs],
            "solver": SOLVER.summary(), "verification": check, "relations": rel, "faults": fault_info,
            "unconformities": dict(marks)}
    return Result(painted.units, painted.labels, tops, variance, meshes, volumes, loo, info)
