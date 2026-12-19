"""The synthetic face of the tests, with its truths: a flat wall 6 m long and 3 m high (the masonry plugin's wall mesh,
without lean and bulge) in a project whose chunk has a rotated and scaled transform; its elevation built by the program
at 1 cm/px; then ``elevation.tif`` painted (a stone-like texture, a black crust, a green patch, a white efflorescence,
a dark crack) and ``relief.tif`` carved (a 3 cm deep hole, a groove of 3 mm x 1 cm along the crack, a patch with no
value) with rasterio. Everything in (u, v) metres of the elevation: ``u`` along the wall from its start, ``v`` the
height (world Z)."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

WORLD = np.array([712345.678, 4567890.123, 312.5])
CRS = "EPSG:32633"
Z0 = float(WORLD[2])
WALL_LENGTH, WALL_HEIGHT = 6.0, 3.0
RESOLUTION = 0.01
DATE = "2026-05-14T10:00"

# painted on elevation.tif: (u0, v0, u1, v1) and colour
BLACK_CRUST = (0.5, Z0 + 0.5, 1.5, Z0 + 1.3)
BLACK_RGB = (38, 36, 34)
GREEN_PATCH = (4.2, Z0 + 0.4, 5.2, Z0 + 1.0)
GREEN_RGB = (62, 128, 48)
EFFLORESCENCE = (2.0, Z0 + 0.2, 3.0, Z0 + 0.6)
WHITE_RGB = (236, 234, 228)
CRACK_RGB = (22, 20, 18)
# carved in relief.tif
HOLE = (2.5, Z0 + 1.8, 2.9, Z0 + 2.2)
HOLE_DEPTH = 0.03  # metres, away from the viewer
GROOVE = ((0.8, Z0 + 2.0), (2.0, Z0 + 2.6))  # the crack: a line in (u, v)
GROOVE_WIDTH, GROOVE_DEPTH = 0.01, 0.003
NO_RELIEF = (4.0, Z0 + 2.0, 4.8, Z0 + 2.6)  # the relief has no value here


def box(b):
    from shapely.geometry import box as _box

    return _box(*b)


def groove():
    from shapely.geometry import LineString

    return LineString(GROOVE)


def wall_mesh(base=None, step: float = 0.025, height: float = WALL_HEIGHT, patch=None):
    """The face of a flat wall along +x from ``base`` (world), seen from -y, ``height`` high: (vertices, faces).
    ``patch``: ``((s0, h0, s1, h1), d)`` - the vertices between ``s0`` and ``s1`` metres along the wall and ``h0`` and
    ``h1`` above its foot moved ``d`` metres towards the viewer (-y)."""
    base = WORLD if base is None else np.asarray(base, np.float64)
    nu, nv = int(round(WALL_LENGTH / step)) + 1, int(round(height / step)) + 1
    s, t = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv), indexing="ij")
    along, up = s.ravel() * WALL_LENGTH, t.ravel() * height
    y = np.zeros(s.size)
    if patch is not None:
        (s0, h0, s1, h1), d = patch
        y[(along >= s0) & (along <= s1) & (up >= h0) & (up <= h1)] = -d
    verts = base + np.column_stack([along, y, up])
    idx = np.arange(nu * nv).reshape(nu, nv)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return verts, faces


def transform():
    from pyarchinit_photogrammetry.core.geometry import compose_similarity

    a, b = np.radians(30.0), np.radians(2.0)
    rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return compose_similarity(2.5, rz @ rx, WORLD)


def project(folder: Path, label: str = "Muro"):
    """A saved project with one chunk holding the wall as its model (no cameras)."""
    import pyarchinit_photogrammetry as ppg
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    doc = ppg.Document()
    doc.save(Path(folder) / "conservazione.ppg")
    ch = doc.add_chunk(label)
    ch.crs = CRS
    ch.transform = transform()
    verts, faces = wall_mesh()
    internal = ch.to_internal(np.asarray(verts, np.float64))
    path = write_mesh_ply(ch.data_dir / "model.ply", internal, np.asarray(faces), double=True)
    ch._set_product("model", path)
    ch.meta["metric"] = True
    ch.meta["date"] = DATE
    doc.chunk = ch
    doc.save()
    return doc, ch


def _cells(src):
    """The (u, v) of the centres of the cells of a raster."""
    t = src.transform
    cols, rows = np.meshgrid(np.arange(src.width), np.arange(src.height))
    return t.c + (cols + 0.5) * t.a, t.f + (rows + 0.5) * t.e


def _inside(u, v, geom):
    import shapely

    return shapely.contains_xy(geom, u, v)


def paint(chunk, entry) -> None:
    """The truths written into the elevation's two rasters."""
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    ortho, relief = elevation_paths(chunk, entry)
    with rasterio.open(ortho, "r+") as dst:
        u, v = _cells(dst)
        rng = np.random.default_rng(7)
        base = np.array([168, 150, 122], np.float64)
        noise = rng.normal(0.0, 9.0, u.shape)
        rgb = np.clip(base[:, None, None] + noise[None], 0, 255)
        for b, colour in ((BLACK_CRUST, BLACK_RGB), (GREEN_PATCH, GREEN_RGB), (EFFLORESCENCE, WHITE_RGB)):
            m = _inside(u, v, box(b))
            rgb[:, m] = np.array(colour, np.float64)[:, None] + noise[m][None] * 0.3
        m = _inside(u, v, groove().buffer(GROOVE_WIDTH / 2, cap_style="flat"))
        rgb[:, m] = np.array(CRACK_RGB, np.float64)[:, None]
        alpha = np.full((1,) + u.shape, 255.0)
        dst.write(np.concatenate([rgb, alpha]).astype(np.uint8))
    with rasterio.open(relief, "r+") as dst:
        u, v = _cells(dst)
        d = dst.read(1)
        d[_inside(u, v, box(HOLE))] -= HOLE_DEPTH
        d[_inside(u, v, groove().buffer(GROOVE_WIDTH / 2, cap_style="flat"))] -= GROOVE_DEPTH
        d[_inside(u, v, box(NO_RELIEF))] = np.nan
        dst.write(d.astype(np.float32), 1)


def build(folder: Path):
    """``(doc, chunk, entry)``: the project, its chunk and the painted elevation of the wall's face."""
    from pyarchinit_photogrammetry.engine.elevation import build_elevation, plane_from_line, with_heights

    doc, ch = project(folder)
    a, b = WORLD[:2], WORLD[:2] + [WALL_LENGTH, 0.0]
    frame = with_heights(plane_from_line(ch, a, b, side=WORLD[:2] + [3.0, -5.0]))
    entry = build_elevation(ch, frame, RESOLUTION, "Prospetto sud", depth=(-0.5, 0.5),
                            bounds=(0.0, Z0, WALL_LENGTH, Z0 + WALL_HEIGHT))
    paint(ch, entry)
    doc.save()
    return doc, ch, entry


_CACHE: dict = {}


def face(folder: Path):
    """As :func:`build`, built once per session and copied into ``folder`` (the tests change their copy)."""
    import pyarchinit_photogrammetry as ppg

    if "path" not in _CACHE:
        import tempfile

        root = Path(tempfile.mkdtemp(prefix="ppg-conservation-face-"))
        doc, ch, entry = build(root)
        _CACHE.update(path=Path(doc.path), root=root)
    src = _CACHE["path"]
    Path(folder).mkdir(parents=True, exist_ok=True)  # iterdir's order is the file system's: a file may come first
    for item in src.parent.iterdir():
        target = Path(folder) / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)
    doc = ppg.Document.open(Path(folder) / src.name)
    ch = doc.chunk
    return doc, ch, ch.meta["elevations"][0]


def put_units(chunk, eid: str, units: dict, tipo: str = "US", sito: str = "Saggio") -> None:
    """Units drawn on the elevation ``eid`` as the window keeps them (``{us: polygon in (u, v)}``)."""
    frames = chunk.meta.setdefault("drawings", {}).setdefault("frames", {})
    data = frames.setdefault(eid, {})
    data["units"] = [{"wkt": g.wkt, "us": us, "tipo": tipo, "area": "1", "sito": sito, "attributes": {}}
                     for us, g in units.items()]


def cleanup() -> None:
    root = _CACHE.pop("root", None)
    _CACHE.pop("path", None)
    if root is not None:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ a round tower (from the masonry plugin's samples)
TOWER_RADIUS, TOWER_HEIGHT, TOWER_LEAN_DEG, TOWER_LEAN_AZIMUTH = 3.0, 6.0, 1.0, 60.0
OUT_OF_ROUND = 0.01  # peak to valley of the radius


def _grid(f, nu: int, nv: int):
    """A mesh of the surface ``f(s, t)`` (s, t in [0, 1]), (nu x nv) vertices, two triangles per cell."""
    s, t = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv), indexing="ij")
    verts = f(s.ravel(), t.ravel())
    idx = np.arange(nu * nv).reshape(nu, nv)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return verts, faces


def tower_axis():
    """The unit axis of the round tower (leaning ``TOWER_LEAN_DEG`` towards the azimuth ``TOWER_LEAN_AZIMUTH``)."""
    a, z = np.radians(TOWER_LEAN_AZIMUTH), np.radians(TOWER_LEAN_DEG)
    return np.array([np.sin(a) * np.sin(z), np.cos(a) * np.sin(z), np.cos(z)])


def _tower_basis():
    axis = tower_axis()
    e1 = np.cross(axis, [0.0, 0.0, 1.0])
    e1 = e1 / np.linalg.norm(e1)
    return axis, e1, np.cross(axis, e1)


def tower_radius(phi):
    """The true radius of the tower at the angle ``phi`` about its axis (from ``e1`` towards ``e2``)."""
    return TOWER_RADIUS + OUT_OF_ROUND / 2 * np.cos(2 * (np.asarray(phi) - np.radians(20.0)))


def round_tower(base=None):
    """An open tube on ``base``: radius :func:`tower_radius` across its leaning axis, ``TOWER_HEIGHT`` high."""
    base = WORLD if base is None else np.asarray(base, np.float64)
    axis, e1, e2 = _tower_basis()

    def f(s, t):
        phi = s * 2 * np.pi
        r = tower_radius(phi)
        h = t * TOWER_HEIGHT / axis[2]
        return base + h[:, None] * axis + (r * np.cos(phi))[:, None] * e1 + (r * np.sin(phi))[:, None] * e2

    v, faces = _grid(f, 721, 61)
    n = 61  # the seam: the last column of vertices is the first one
    v = v[:-n]
    faces = np.where(faces >= len(v), faces - len(v), faces)
    return v, faces


def off_the_tower(points) -> np.ndarray:
    """How far (m) the world ``points`` are from the tower's true surface, across its axis."""
    axis, e1, e2 = _tower_basis()
    p = np.asarray(points, np.float64) - WORLD
    across = p - (p @ axis)[:, None] * axis
    return np.linalg.norm(across, axis=1) - tower_radius(np.arctan2(across @ e2, across @ e1))


def tower(folder: Path, resolution: float = 0.02):
    """``(doc, chunk, entry)``: a project holding the round tower and the developed elevation of a stretch of it (a
    vertical cylinder through a circle of the tower at 3 m, 3 m of arc, from 1 to 3 m above the base)."""
    import pyarchinit_photogrammetry as ppg
    from pyarchinit_photogrammetry.engine.elevation import build_elevation, cylinder_from_circle
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    doc = ppg.Document()
    doc.save(Path(folder) / "torre.ppg")
    ch = doc.add_chunk("Torre")
    ch.crs = CRS
    ch.transform = transform()
    verts, faces = round_tower()
    internal = ch.to_internal(np.asarray(verts, np.float64))
    path = write_mesh_ply(ch.data_dir / "model.ply", internal, np.asarray(faces), double=True)
    ch._set_product("model", path)
    ch.meta["metric"] = True
    ch.meta["date"] = DATE
    doc.chunk = ch
    axis, e1, e2 = _tower_basis()
    h = 3.0 / axis[2]
    rim = [WORLD + h * axis + tower_radius(p) * (np.cos(p) * e1 + np.sin(p) * e2)
           for p in np.radians(np.arange(0.0, 360.0, 15.0))]
    frame = cylinder_from_circle(ch, rim, inside=False)
    entry = build_elevation(ch, frame, resolution, "Sviluppo della torre", depth=(-0.15, 0.15),
                            bounds=(0.0, Z0 + 1.0, 3.0, Z0 + 3.0))
    doc.save()
    return doc, ch, entry


# ------------------------------------------------------------------ a second survey of the same face (another chunk)
def second_chunk(doc, label: str = "Muro 2027", offset: float = 0.0, shift_u: float = 0.0, date: str = "2027-05-14",
                 height: float = WALL_HEIGHT, patch=None):
    """A chunk of ``doc`` holding the wall again, moved ``offset`` metres towards the viewer (-y) and ``shift_u``
    metres along it (+x): in the same system as the first chunk (the program's *Allinea chunk* done) when
    ``shift_u`` is 0. ``height`` and ``patch`` as in :func:`wall_mesh` (a wall raised, a patch standing out)."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    ch = doc.add_chunk(label)
    ch.crs = CRS
    ch.transform = transform()
    verts, faces = wall_mesh(base=WORLD + np.array([shift_u, -offset, 0.0]), height=height, patch=patch)
    internal = ch.to_internal(np.asarray(verts, np.float64))
    path = write_mesh_ply(ch.data_dir / "model.ply", internal, np.asarray(faces), double=True)
    ch._set_product("model", path)
    ch.meta["metric"] = True
    ch.meta["date"] = date
    return ch


def copy_orthophoto(chunk_a, entry_a, chunk_b, entry_b, shift_u: float = 0.0) -> None:
    """The painted orthophoto of ``entry_a`` written into ``entry_b`` (the same grid), its content moved ``shift_u``
    metres along u (the photos of a survey that was not aligned): the cells uncovered stay transparent."""
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    with rasterio.open(elevation_paths(chunk_a, entry_a)[0]) as src:
        data = src.read()
    n = int(round(shift_u / float(entry_a["resolution"])))
    if n:
        moved = np.zeros_like(data)
        if n > 0:
            moved[:, :, n:] = data[:, :, :-n]
        else:
            moved[:, :, :n] = data[:, :, -n:]
        data = moved
    with rasterio.open(elevation_paths(chunk_b, entry_b)[0], "r+") as dst:
        dst.write(data)


def put_marker(chunk, label: str, u: float, v: float, d: float = 0.0, du: float = 0.0) -> None:
    """A marker of ``chunk`` on the face of the wall at ``(u + du, v)`` of the elevation (``d`` towards the viewer)."""
    world = WORLD + np.array([u + du, -d, v - Z0])
    chunk.add_marker(label, position=chunk.to_internal(world[None])[0])


# ------------------------------------------------------------------ a wall traced on the plan: an L
L_A, L_B, L_HEIGHT = 4.0, 3.0, 3.0  # the first stretch along +x seen from -y, then 3 m along +y seen from +x


def l_mesh(base=None, step: float = 0.025):
    """The outer face of an L wall: ``L_A`` metres along +x from ``base`` (seen from -y), then ``L_B`` along +y (seen
    from +x), plumb, ``L_HEIGHT`` high: (vertices, faces)."""
    base = WORLD if base is None else np.asarray(base, np.float64)
    verts, faces = [], []
    for start, along, length in ((np.zeros(2), np.array([1.0, 0.0]), L_A),
                                 (np.array([L_A, 0.0]), np.array([0.0, 1.0]), L_B)):
        nu, nv = int(round(length / step)) + 1, int(round(L_HEIGHT / step)) + 1
        s, t = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv), indexing="ij")
        xy = start + (s.ravel() * length)[:, None] * along
        v = base + np.column_stack([xy, t.ravel() * L_HEIGHT])
        idx = np.arange(nu * nv).reshape(nu, nv)
        a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
        faces.append(np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])]) + sum(map(len, verts)))
        verts.append(v)
    return np.concatenate(verts), np.concatenate(faces)


def l_trace():
    return np.array([WORLD[:2], WORLD[:2] + [L_A, 0.0], WORLD[:2] + [L_A, L_B]])


def off_the_l(points) -> np.ndarray:
    """The distance of world points from the outer face of the L (within its two stretches)."""
    p = np.asarray(points, np.float64)[:, :2] - WORLD[:2]
    da = np.where((p[:, 0] >= -1e-9) & (p[:, 0] <= L_A + 1e-9), np.abs(p[:, 1]), np.inf)
    db = np.where((p[:, 1] >= -1e-9) & (p[:, 1] <= L_B + 1e-9), np.abs(p[:, 0] - L_A), np.inf)
    return np.minimum(da, db)


def add_l_chunk(doc, label: str, offset: float = 0.0):
    """A chunk of ``doc`` holding the L wall (moved ``offset`` metres towards -y)."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    ch = doc.add_chunk(label)
    ch.crs = CRS
    ch.transform = transform()
    verts, faces = l_mesh(WORLD + np.array([0.0, -offset, 0.0]))
    path = write_mesh_ply(ch.data_dir / "model.ply", ch.to_internal(verts), faces, double=True)
    ch._set_product("model", path)
    ch.meta["metric"] = True
    ch.meta["date"] = DATE
    return ch


def traced(folder: Path, resolution: float = 0.02):
    """``(doc, chunk, entry)``: a project holding the L wall and the program's elevation along its trace on the
    plan (the trace not snapped: it is on the face)."""
    import pyarchinit_photogrammetry as ppg
    from pyarchinit_photogrammetry.engine.elevation import build_elevation
    from pyarchinit_photogrammetry.engine.wall_trace import path_from_trace

    doc = ppg.Document()
    doc.save(Path(folder) / "muro_a_l.ppg")
    ch = add_l_chunk(doc, "Muro a L")
    doc.chunk = ch
    frame, _report = path_from_trace(ch, l_trace(), side="right", snap=False)
    entry = build_elevation(ch, frame, resolution, "Muro tracciato")
    doc.save()
    return doc, ch, entry
