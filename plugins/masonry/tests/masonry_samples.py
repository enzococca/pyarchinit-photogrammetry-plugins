"""Synthetic scenes of the tests, with their truths: a wall leaning 2 degrees towards the viewer with a Gaussian bulge
of
3 cm, a round tower of radius 3 m leaning 1 degree with an out-of-round of 1 cm, a hexagonal tower, two surveys of a
wall 2 cm apart. Everything in world coordinates (a projected CRS far from the origin); :func:`project` puts the meshes
in a project whose chunk has a rotated and scaled transform, so the model.ply holds small internal coordinates."""
from __future__ import annotations

from pathlib import Path

import numpy as np

WORLD = np.array([712345.678, 4567890.123, 312.5])
CRS = "EPSG:32633"
LEAN_DEG = 2.0
BULGE = 0.03  # metres
BULGE_AT = (3.0, 1.5)  # (along the wall, height above the base)
BULGE_SIGMA = 0.45
WALL_LENGTH, WALL_HEIGHT = 6.0, 3.0
TOWER_RADIUS, TOWER_HEIGHT, TOWER_LEAN_DEG, TOWER_LEAN_AZIMUTH = 3.0, 6.0, 1.0, 60.0
OUT_OF_ROUND = 0.01  # peak to valley of the radius
HEX_RADIUS, HEX_HEIGHT = 2.5, 4.0
STEP = 0.02


def bulge_truth(u, h):
    """The bulge (metres, towards the viewer) at ``u`` along the wall and ``h`` above its base."""
    return BULGE * np.exp(-((u - BULGE_AT[0]) ** 2 + (h - BULGE_AT[1]) ** 2) / (2 * BULGE_SIGMA ** 2))


def _grid(f, nu: int, nv: int):
    """A mesh of the surface ``f(s, t)`` (s, t in [0, 1]), (nu x nv) vertices, two triangles per cell."""
    s, t = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv), indexing="ij")
    verts = f(s.ravel(), t.ravel())
    idx = np.arange(nu * nv).reshape(nu, nv)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return verts, faces


def wall(base=None, offset: float = 0.0, lean: bool = True, bulge: bool = True):
    """The face of a wall along +x from ``base`` (world), seen from -y; the face leans ``LEAN_DEG`` towards the viewer
    (-y) and bulges towards it; ``offset`` moves it all towards the viewer. Returns (vertices, faces)."""
    base = WORLD if base is None else np.asarray(base, np.float64)
    k = np.tan(np.radians(LEAN_DEG)) if lean else 0.0

    def f(s, t):
        u, h = s * WALL_LENGTH, t * WALL_HEIGHT
        y = -h * k - (bulge_truth(u, h) if bulge else 0.0) - offset
        return base + np.column_stack([u, y, h])

    return _grid(f, 241, 121)


def tower_axis():
    """The unit axis of the round tower (leaning ``TOWER_LEAN_DEG`` towards the azimuth ``TOWER_LEAN_AZIMUTH``)."""
    a, z = np.radians(TOWER_LEAN_AZIMUTH), np.radians(TOWER_LEAN_DEG)
    return np.array([np.sin(a) * np.sin(z), np.cos(a) * np.sin(z), np.cos(z)])


def round_tower(base=None):
    """An open tube: radius ``TOWER_RADIUS`` + ``OUT_OF_ROUND``/2 cos 2(phi - 20 degrees) across the axis."""
    base = WORLD if base is None else np.asarray(base, np.float64)
    axis = tower_axis()
    e1 = np.cross(axis, [0.0, 0.0, 1.0])
    e1 = e1 / np.linalg.norm(e1) if np.linalg.norm(e1) > 1e-9 else np.array([1.0, 0.0, 0.0])
    e2 = np.cross(axis, e1)

    def f(s, t):
        phi = s * 2 * np.pi
        r = TOWER_RADIUS + OUT_OF_ROUND / 2 * np.cos(2 * (phi - np.radians(20.0)))
        h = t * TOWER_HEIGHT / axis[2]
        return base + h[:, None] * axis + (r * np.cos(phi))[:, None] * e1 + (r * np.sin(phi))[:, None] * e2

    v, faces = _grid(f, 721, 61)
    # the seam: the last column of vertices is the first one
    n = 61
    v = v[:-n]
    faces = np.where(faces >= len(v), faces - len(v), faces)
    return v, faces


def hex_tower(base=None):
    """A hexagonal prism (open top and bottom), circumradius ``HEX_RADIUS``, a corner at azimuth 0 (+y)."""
    base = WORLD if base is None else np.asarray(base, np.float64)
    corners = [np.array([np.sin(a), np.cos(a)]) * HEX_RADIUS for a in np.radians(np.arange(0, 360, 60))]
    verts, faces = [], []
    for i in range(6):
        p, q = corners[i], corners[(i + 1) % 6]

        def f(s, t, p=p, q=q):
            xy = p + s[:, None] * (q - p)
            return base + np.column_stack([xy, t * HEX_HEIGHT])

        v, fc = _grid(f, 51, 41)
        faces.append(fc + sum(len(x) for x in verts))
        verts.append(v)
    return np.concatenate(verts), np.concatenate(faces)


def hex_normals():
    """The outward normals (x, y) of the six sides."""
    mids = [np.radians(a + 30.0) for a in range(0, 360, 60)]
    return [np.array([np.sin(a), np.cos(a)]) for a in mids]


def transform():
    from pyarchinit_photogrammetry.core.geometry import compose_similarity

    a, b = np.radians(30.0), np.radians(2.0)
    rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return compose_similarity(2.5, rz @ rx, WORLD)


def add_chunk(doc, label: str, mesh):
    """A chunk of ``doc`` holding ``mesh`` (world vertices, faces) as its model."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    ch = doc.add_chunk(label)
    ch.crs = CRS
    ch.transform = transform()
    verts, faces = mesh
    internal = ch.to_internal(np.asarray(verts, np.float64))
    path = write_mesh_ply(ch.data_dir / "model.ply", internal, np.asarray(faces), double=True)
    ch._set_product("model", path)
    ch.meta["metric"] = True
    return ch


def project(folder: Path, mesh, label: str = "Muro"):
    import pyarchinit_photogrammetry as ppg

    doc = ppg.Document()
    doc.save(Path(folder) / "murature.ppg")
    # the default chunk of a new document, if any, is replaced by ours
    ch = add_chunk(doc, label, mesh)
    doc.chunk = ch
    doc.save()
    return doc, ch


# ------------------------------------------------------------------ stones and units drawn on a face
COURSES, PITCH, JOINT_H, JOINT_V, CHAMFER = 5, 0.35, 0.025, 0.025, 0.02
LENGTHS = (0.42, 0.55, 0.48, 0.60, 0.38, 0.51, 0.45)
STONE_WALL = 6.0


def _stone(u0, v0, u1, v1, c=CHAMFER):
    from shapely.geometry import Polygon

    return Polygon([(u0 + c, v0), (u1 - c, v0), (u1, v0 + c), (u1, v1 - c), (u1 - c, v1), (u0 + c, v1), (u0, v1 - c),
                    (u0, v0 + c)])


def stone_pattern(v_base: float, hole=None):
    """Stones in ``COURSES`` courses of pitch ``PITCH`` from ``v_base`` along ``STONE_WALL`` metres (``u`` from 0),
    joints of ``JOINT_H`` and ``JOINT_V``, the lengths of ``LENGTHS`` in turn; none whose centre falls in ``hole`` (a
    shapely polygon). Returns ``(polygons, truths)``: ``truths`` = per stone (width, height, course centre)."""
    from shapely.geometry import Point

    polys, truths = [], []
    k = 0
    for course in range(COURSES):
        v0 = v_base + course * PITCH + JOINT_H / 2
        v1 = v0 + PITCH - JOINT_H
        u = JOINT_V / 2  # the joints stagger: the lengths go on from the course below
        while True:
            length = LENGTHS[k % len(LENGTHS)]
            k += 1
            room = STONE_WALL - JOINT_V / 2 - u
            if room < 0.25:
                break
            length = min(length, room)  # the last stone of a course cut to the end of the wall
            p = _stone(u, v0, u + length, v1)
            if hole is None or not hole.contains(Point(p.centroid.x, p.centroid.y)):
                polys.append(p)
                truths.append((length, v1 - v0, (v0 + v1) / 2))
            u += length + JOINT_V
    return polys, truths


def irregular_stones(v_base: float, n: int = 60, seed: int = 3):
    """Stones scattered without courses: ellipse-like outlines of random size (0.12-0.4 m) and rotation."""
    from shapely import affinity
    from shapely.geometry import Point

    rng = np.random.default_rng(seed)
    out = []
    while len(out) < n:
        a, b = rng.uniform(0.08, 0.2), rng.uniform(0.03, 0.08)
        p = affinity.rotate(affinity.scale(Point(0, 0).buffer(1.0, 8), a, b), rng.uniform(0, 180))
        p = affinity.translate(p, rng.uniform(0.3, STONE_WALL - 0.3), v_base + rng.uniform(0.3, 1.5))
        if all(not p.intersects(q.buffer(0.01)) for q in out):
            out.append(p)
    return out


def usm_layout(v_base: float):
    """Four USM on a face (``u`` from 0): USM 10 the coursed wall with a notch, USM 12 the patch in the notch (it cuts
    the courses of 10), USM 11 a block on top of 10, USM 13 lying on the top of 11 and wider than it."""
    from shapely.geometry import box

    top = v_base + COURSES * PITCH
    notch = box(4.0, v_base + 0.5, 5.0, top)
    u10 = box(0.0, v_base, STONE_WALL, top).difference(notch)
    u11 = box(0.5, top, 2.5, top + 0.8)
    u13 = box(0.0, top + 0.8, 3.0, top + 1.4)
    return {"10": u10, "11": u11, "12": notch, "13": u13}, notch


def put_drawings(ch, eid: str, stones=(), units=None, sito: str = "Saggio"):
    """The stones and the units drawn on the elevation ``eid`` as the window keeps them."""
    frames = ch.meta.setdefault("drawings", {}).setdefault("frames", {})
    data = frames.setdefault(eid, {})
    data["stones"] = {eid: [p.wkt for p in stones]}
    if units is not None:
        data["units"] = [{"wkt": g.wkt, "us": us, "tipo": "USM", "area": "1", "sito": sito,
                          "attributes": {"d_stratigrafica": f"Muratura {us}"}} for us, g in units.items()]


def broken_tower(keep_deg=None, gaps_deg=((30, 70), (120, 150), (200, 260), (300, 320)), base=None):
    """The round tower with its ring broken: the triangles whose direction from the axis (degrees from +x,
    anticlockwise) falls in ``gaps_deg`` taken away - or, with ``keep_deg`` (from, to), only those within it kept."""
    v, f = round_tower(base)
    b = WORLD if base is None else np.asarray(base, np.float64)
    c = v[f].mean(axis=1)
    axis = tower_axis()
    t = (c - b) @ axis
    radial = c - b - t[:, None] * axis
    ang = np.degrees(np.arctan2(radial[:, 1], radial[:, 0])) % 360.0
    if keep_deg is not None:
        ok = (ang >= keep_deg[0]) & (ang <= keep_deg[1])
    else:
        ok = np.ones(len(f), bool)
        for a0, a1 in gaps_deg:
            ok &= ~((ang >= a0) & (ang <= a1))
    return v, f[ok]


def ellipse_tower(a: float = 3.3, b: float = 2.7, height: float = 6.0, base=None):
    """An upright tower of elliptic plan (semi-axes ``a`` along x, ``b`` along y): not a cylinder."""
    base = WORLD if base is None else np.asarray(base, np.float64)

    def f(s, t):
        phi = s * 2 * np.pi
        return base + np.column_stack([a * np.cos(phi), b * np.sin(phi), t * height])

    v, faces = _grid(f, 361, 41)
    n = 41
    v = v[:-n]
    return v, np.where(faces >= len(v), faces - len(v), faces)


def cone_tower(r0: float = 3.4, r1: float = 2.6, height: float = 6.0, base=None):
    """An upright battered tower: radius ``r0`` at its foot, ``r1`` at its top."""
    base = WORLD if base is None else np.asarray(base, np.float64)

    def f(s, t):
        phi = s * 2 * np.pi
        r = r0 + (r1 - r0) * t
        return base + np.column_stack([r * np.cos(phi), r * np.sin(phi), t * height])

    v, faces = _grid(f, 361, 41)
    n = 41
    v = v[:-n]
    return v, np.where(faces >= len(v), faces - len(v), faces)


# ------------------------------------------------------------------ a drawing of beds and joints on a face
DRAWN_COURSES, DRAWN_PITCH, DRAWN_JOINTS, DRAWN_LENGTH = 6, 0.25, 0.55, 2.75


def _noisy(rng, pts, sigma=0.003, steps=6):
    """A line through ``pts`` with ``steps`` vertices per piece, each moved by ``sigma`` (drawn by hand)."""
    pts = np.asarray(pts, float)
    out = []
    for a, b in zip(pts[:-1], pts[1:]):
        for k in range(steps):
            out.append(a + (b - a) * k / steps)
    out.append(pts[-1])
    return np.asarray(out) + rng.normal(0, sigma, (len(out), 2))


def bed_and_joint_lines(v_base: float, u_base: float = 0.0, seed: int = 2, ends: bool = True):
    """An ashlar wall drawn by its lines in a face's ``(u, v)``: ``DRAWN_COURSES`` + 1 bed lines ``DRAWN_PITCH``
    apart from ``v_base``, ``DRAWN_LENGTH`` long from ``u_base``; four joints in each course every ``DRAWN_JOINTS``,
    staggered by half a stone from one course to the next (five stones per course: 30 stones); the two ends of the
    wall as vertical lines through all the courses (``ends``); 3 mm of noise."""
    rng = np.random.default_rng(seed)
    top = DRAWN_COURSES * DRAWN_PITCH
    lines = [_noisy(rng, [(u_base, v_base + DRAWN_PITCH * i), (u_base + DRAWN_LENGTH, v_base + DRAWN_PITCH * i)],
                    steps=20) for i in range(DRAWN_COURSES + 1)]
    for c in range(DRAWN_COURSES):
        start = DRAWN_JOINTS if c % 2 == 0 else DRAWN_JOINTS / 2
        for j in range(4):
            u = u_base + start + DRAWN_JOINTS * j
            lines.append(_noisy(rng, [(u, v_base + DRAWN_PITCH * c), (u, v_base + DRAWN_PITCH * (c + 1))], steps=3))
    if ends:
        for u in (u_base, u_base + DRAWN_LENGTH):
            lines.append(_noisy(rng, [(u, v_base), (u, v_base + top)], steps=12))
    return lines


def put_lines(ch, eid: str, lines, kind: str = "soft"):
    """``lines`` (``(n, 2)`` arrays in the face's ``(u, v)``) drawn on the elevation ``eid`` as the window keeps
    them."""
    from pyarchinit_photogrammetry.archaeo import breaklines

    frames = ch.meta.setdefault("drawings", {}).setdefault("frames", {})
    data = frames.setdefault(eid, {})
    data["lines"] = [breaklines.new_record(kind, [(float(x), float(y)) for x, y in ln]) for ln in lines]


# ------------------------------------------------------------------ a wall traced on the plan: two stretches
def _meet(p, t, q, s):
    """The plan point where the line ``p`` + a ``t`` meets the line ``q`` + b ``s``."""
    m = np.column_stack([t, -s])
    a, _b = np.linalg.solve(m, q - p)
    return p + a * t


def bent_wall(start, along, lengths, turn_deg: float, leans=(0.0, 0.0), height: float = 3.0, bulge=None):
    """The face of a wall of two straight stretches traced on the plan from ``start`` (plan, world) towards ``along``:
    ``lengths`` (m, of the trace at the foot) and a corner turning ``turn_deg`` (positive to the left: the viewer, on
    the right of the travel, stands outside a convex corner; negative: inside a re-entrant one). Each stretch leans by
    its ``leans`` (degrees, positive towards the viewer - an overhang -, negative away from it - a batter), its foot on
    the trace; the two faces meet on the line where their planes cross. ``bulge``: ``(stretch, u, h, size, sigma)``,
    a Gaussian bulge towards the viewer on that stretch at ``u`` metres from its start and ``h`` above the foot.

    Returns ``(vertices, faces, truth)``: ``truth`` = ``{"trace": (3, 2) plan points, "normals": the two horizontal
    normals towards the viewer, "leans", "corner_at": the corner's plan point at each height (a function of h)}``."""
    p0 = np.asarray(start, np.float64)[:2]
    t1 = np.asarray(along, np.float64)[:2] / np.linalg.norm(along[:2])
    a = np.radians(turn_deg)
    t2 = np.array([t1[0] * np.cos(a) - t1[1] * np.sin(a), t1[0] * np.sin(a) + t1[1] * np.cos(a)])
    n1, n2 = np.array([t1[1], -t1[0]]), np.array([t2[1], -t2[0]])  # on the right of the travel
    c0 = p0 + lengths[0] * t1
    p2 = c0 + lengths[1] * t2
    k1, k2 = (np.tan(np.radians(x)) for x in leans)
    z0 = float(WORLD[2])

    def corner(h):
        return _meet(p0 + h * k1 * n1, t1, c0 + h * k2 * n2, t2)

    def bump(stretch, u, h):
        if bulge is None or bulge[0] != stretch:
            return 0.0
        _k, bu, bh, size, sigma = bulge
        return size * np.exp(-((u - bu) ** 2 + (h - bh) ** 2) / (2 * sigma ** 2))

    def f1(s, t):
        h = t * height
        out = []
        for si, hi in zip(s, h):
            end = corner(hi)
            a0 = p0 + hi * k1 * n1
            length = (end - a0) @ t1
            u = si * length
            xy = a0 + u * t1 + bump(0, u, hi) * n1
            out.append([xy[0], xy[1], z0 + hi])
        return np.asarray(out)

    def f2(s, t):
        h = t * height
        out = []
        for si, hi in zip(s, h):
            b0 = corner(hi)
            b1 = p2 + hi * k2 * n2
            length = (b1 - b0) @ t2
            u = si * length
            xy = b0 + u * t2 + bump(1, u, hi) * n2
            out.append([xy[0], xy[1], z0 + hi])
        return np.asarray(out)

    n_u = [max(int(round(x / 0.025)), 2) + 1 for x in lengths]
    n_v = int(round(height / 0.025)) + 1
    v1, fc1 = _grid(f1, n_u[0], n_v)
    v2, fc2 = _grid(f2, n_u[1], n_v)
    faces = np.concatenate([fc1, fc2 + len(v1)])
    truth = {"trace": np.array([p0, c0, p2]), "normals": (n1, n2), "leans": tuple(leans), "corner_at": corner}
    return np.concatenate([v1, v2]), faces, truth


def path_elevation(ch, trace, side="right", resolution: float = 0.02, name: str = "Muro tracciato", **kw):
    """The program's elevation along the wall traced on the plan through ``trace`` (the viewer on ``side`` of it),
    as its *Muro tracciato in pianta* makes it: the trace not snapped (it is on the face already)."""
    from pyarchinit_photogrammetry.engine.elevation import build_elevation
    from pyarchinit_photogrammetry.engine.wall_trace import path_from_trace

    frame, _report = path_from_trace(ch, np.asarray(trace, np.float64), side=side, snap=False)
    return build_elevation(ch, frame, resolution, name, **kw)
