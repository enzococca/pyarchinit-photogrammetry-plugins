"""Walls made in the tests for :mod:`ppg_blender_em.recon_look`: masonry of known courses and stones painted into the texture
of a model, flat or round, with light, vegetation, holes and shadow; and the measures of a picture the tests trust, written
apart from the module under test."""
from __future__ import annotations

import cv2
import numpy as np

COURSE, STONE, JOINT = 0.25, 0.40, 0.012
SANDSTONE = np.array([[196, 164, 120], [178, 140, 98], [160, 128, 100], [205, 180, 140], [150, 112, 82], [185, 150, 118], [140, 120, 102]], float)


def noise(shape, size: float, rng) -> np.ndarray:
    """Smooth random field of about -1..1, its blobs ``size`` pixels wide."""
    h, w = shape
    small = rng.normal(size=(max(2, int(h / size) + 2), max(2, int(w / size) + 2))).astype(np.float32)
    out = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    return out / max(1e-6, float(out.std())) * 0.5


def masonry(width: float, height: float, texel: float, seed: int = 1, course: float = COURSE, stone: float = STONE, jitter: float = 0.2,
            joint: float = JOINT) -> np.ndarray:
    """RGB (float, 0-255) of a wall ``width`` x ``height`` metres: courses of ``course``, stones ``stone`` long on average
    (``jitter``: how much each differs, 0 a regular bond), every stone with its colour, mortar of ``joint`` metres."""
    rng = np.random.default_rng(seed)
    h, w = int(round(height / texel)), int(round(width / texel))
    y = (np.arange(h) + 0.5) * texel  # from the top; the courses lie from the foot up
    x = (np.arange(w) + 0.5) * texel
    up = height - y
    row = np.floor(up / course).astype(int)
    out = np.empty((h, w, 3), np.float32)
    edge = np.empty((h, w), np.float32)
    wobble = noise((h, w), 0.10 / texel, rng) * 0.003
    for r in range(row.max() + 1):
        rows = np.nonzero(row == r)[0]
        count = int(width / stone) + 3
        ends = (np.arange(count) - 1 + 0.5 * (r % 2)) * stone
        if jitter:
            ends = ends + rng.uniform(-jitter, jitter, count) * stone
        k = np.clip(np.searchsorted(ends, x) - 1, 0, count - 2)
        colour = SANDSTONE[rng.integers(0, len(SANDSTONE), count)] * rng.uniform(0.82, 1.12, (count, 1)) + rng.normal(0, 5, (count, 3))
        out[rows] = colour[k]
        dx = np.minimum(x - ends[k], ends[k + 1] - x)
        dy = np.minimum(up[rows] - r * course, (r + 1) * course - up[rows])
        edge[rows] = np.minimum(dx[None, :], dy[:, None])
    edge += wobble
    grain = 1 + 0.10 * noise((h, w), 0.05 / texel, rng) + 0.07 * noise((h, w), 0.012 / texel, rng) + 0.05 * rng.normal(size=(h, w)).astype(np.float32)
    shade = np.clip(0.62 + 0.38 * (edge - joint / 2) / 0.02, 0.62, 1.0)
    out *= (grain * shade)[..., None]
    mortar = np.array([120, 108, 92], np.float32) * (0.8 + 0.12 * noise((h, w), 0.01 / texel, rng))[..., None]
    out = np.where((edge < joint / 2)[..., None], mortar, out)
    return np.clip(out, 0, 255)


def rubble(width: float, height: float, texel: float, seed: int = 1) -> np.ndarray:
    """RGB of stones of any size laid without courses."""
    from scipy.spatial import cKDTree

    rng = np.random.default_rng(seed)
    h, w = int(round(height / texel)), int(round(width / texel))
    n = int(width * height / 0.035)
    seeds = rng.uniform((0, 0), (width, height), (n, 2))
    yy, xx = np.mgrid[0:h, 0:w]
    d, k = cKDTree(seeds).query(np.column_stack([(xx.ravel() + .5) * texel, (yy.ravel() + .5) * texel]), k=2)
    gap = (d[:, 1] - d[:, 0]).reshape(h, w)
    colour = SANDSTONE[rng.integers(0, len(SANDSTONE), n)] * rng.uniform(0.8, 1.15, (n, 1))
    out = colour[k[:, 0]].reshape(h, w, 3) * (1 + 0.1 * noise((h, w), 0.03 / texel, rng))[..., None]
    out *= np.clip(0.45 + gap / 0.05, 0.45, 1.0)[..., None]
    return np.clip(out, 0, 255)


def foliage(shape, texel: float, seed: int = 5) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.clip(np.array([70, 112, 44], float) * (1 + 0.45 * noise(shape, 0.03 / texel, rng))[..., None], 0, 255)


def box(x0, y0, z0, x1, y1, z1):
    v = np.array([[x, y, z] for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], float)
    f = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return v, f


def grid(us, vs, uv_of):
    """The faces and texture coordinates of a sheet of ``len(vs)`` x ``len(us)`` vertices (rows from the foot up)."""
    nu, nv = len(us), len(vs)
    idx = np.arange(nu * nv).reshape(nv, nu)
    a, b, c, d = (idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel())
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    U, V = np.meshgrid(us, vs)
    uv = np.column_stack([uv_of(U.ravel(), V.ravel())]).reshape(-1, 2)
    return faces, uv[faces].reshape(-1, 6).astype(np.float32)


ORIGIN = np.array([300000.0, 4500000.0, 100.0])
UNIT = {"us": "2", "area": "1", "unita_tipo": "USM", "node_uuid": "u-2", "sito": "Scavo"}


def unit(**data):
    from ppg_blender_em.emjson import Unit

    data = {**UNIT, **data}
    return Unit(data["node_uuid"], f"{data['area']}.{data['unita_tipo']}{data['us']}", "US", data=data)


def chunk_of(tmp_path, vertices, faces, texcoords, picture, proxy, degrees: float = 0.0, origin=ORIGIN, texture: bool = True):
    """A chunk whose model has this geometry (metres, a local frame) and this ``picture`` (RGB) as its texture, set at
    ``origin`` in the world and turned by ``degrees``; the proxy of the unit 1.USM2, ``(vertices, faces)``, beside it."""
    import pyarchinit_photogrammetry as ppg
    from pyarchinit_photogrammetry.io.mesh_ply import MeshData, write_mesh, write_mesh_ply

    doc = ppg.Document()
    chunk = doc.add_chunk()
    doc.chunk = chunk
    chunk.label = "Saggio"
    doc.save(tmp_path / "scavo.ppg")
    a = np.radians(degrees)
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1.0]])
    scale = 2.5  # the internal frame of a survey has a scale and an attitude of its own
    t = np.eye(4)
    t[:3, :3], t[:3, 3] = turn * scale, origin
    chunk.transform = t
    v = np.asarray(vertices, float) / scale
    arr = np.empty(len(v), [("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")])
    arr["x"], arr["y"], arr["z"] = v.T
    arr["red"], arr["green"], arr["blue"] = 180, 140, 90
    path = chunk.data_dir / "model.ply"
    write_mesh(path, MeshData(arr, np.asarray(faces, np.int64), texcoords if texture else None, ["TextureFile model_texture.jpg"] if texture else [], None))
    chunk._set_product("model", path)
    if texture:
        cv2.imwrite(str(chunk.data_dir / "model_texture.jpg"), np.clip(picture, 0, 255).astype(np.uint8)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 95])
        chunk._set_product("model_textured", chunk.data_dir / "model_texture.jpg")
    pv, pf = proxy
    (chunk.data_dir / "proxies").mkdir(exist_ok=True)
    write_mesh_ply(chunk.data_dir / "proxies" / "USM2.ply", np.asarray(pv, float) @ turn.T + origin, pf, double=True)
    chunk.meta["proxies"] = [{"name": "USM2", "us": "2", "area": "1", "tipo": "USM", "sito": "Scavo", "file": "proxies/USM2.ply"}]
    return chunk


def flat(tmp_path, picture, width: float, height: float, step: float = 0.05, hole=None, seed: int = 3, ground: bool = True, **kw):
    """A wall ``width`` long and ``height`` high, 0.6 thick, seen from the south, its face rough by a centimetre; ``hole``:
    ``(u0, v0, u1, v1)`` without surface; ``ground``: the soil at its foot, which is not of the wall."""
    us, vs = np.linspace(0, width, int(round(width / step)) + 1), np.linspace(0, height, int(round(height / step)) + 1)
    faces, uv = grid(us, vs, lambda u, v: np.column_stack([u / width, v / height]))
    U, V = np.meshgrid(us, vs)
    rough = np.random.default_rng(seed).normal(0, 0.006, U.shape)
    v = np.column_stack([U.ravel(), rough.ravel(), V.ravel()])
    if hole is not None:
        c = v[faces].mean(1)
        keep = ~((c[:, 0] > hole[0]) & (c[:, 0] < hole[2]) & (c[:, 2] > hole[1]) & (c[:, 2] < hole[3]))
        faces, uv = faces[keep], uv[keep]
    if ground:
        g, gf = np.array([[-2, -3, 0.02], [width + 2, -3, 0.02], [width + 2, 0.0, 0.02], [-2, 0.0, 0.02]], float), np.array([[0, 1, 2], [0, 2, 3]])
        faces, uv = np.vstack([faces, gf + len(v)]), np.vstack([uv, np.full((2, 6), 0.001, np.float32)])
        v = np.vstack([v, g])
    return chunk_of(tmp_path, v, faces, uv, picture, box(0, -0.02, 0, width, 0.6, height), **kw)


def tower(tmp_path, picture, radius: float, height: float, batter: float, ratio: float = 1.0, step: float = 0.05, inside: bool = False, **kw):
    """A round tower (``ratio`` 1; else oval, its second axis ``ratio`` of the first), its walls leaning in by ``batter``;
    ``picture`` is its face unrolled at half its height, as long as the line round it there. ``inside``: a well, seen from within."""
    th = np.linspace(0, 2 * np.pi, int(2 * np.pi * radius / step) + 1)
    vs = np.linspace(0, height, int(height / step) + 1)
    ring = np.column_stack([radius * np.cos(th), radius * ratio * np.sin(th)])
    run = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(ring, axis=0), axis=1))])
    nu = len(th)
    faces, uv = grid(np.arange(nu), vs, lambda u, v: np.column_stack([run[u.astype(int)] / run[-1], v / height]))
    T, V = np.meshgrid(np.arange(nu), vs)
    R = (radius - batter * (V - height / 2)) / radius + np.random.default_rng(2).normal(0, 0.004, V.shape) / radius
    v = np.column_stack([(ring[T.ravel()] * R.ravel()[:, None]), V.ravel()])
    if inside:
        faces, uv = faces[:, ::-1], uv.reshape(-1, 3, 2)[:, ::-1].copy()
        uv[..., 0] = 1 - uv[..., 0]  # from within it goes the other way round
        uv = uv.reshape(-1, 6)
    foot = radius + batter * height / 2
    n = 48
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    top = radius - batter * height / 2
    pv = np.vstack([np.column_stack([r * np.cos(a), r * ratio * np.sin(a), np.full(n, z)]) for r, z in ((foot, 0.0), (top, height))])
    k = np.arange(n)
    pf = np.vstack([np.column_stack([k, (k + 1) % n, n + (k + 1) % n]), np.column_stack([k, n + (k + 1) % n, n + k])])
    return chunk_of(tmp_path, v, faces, uv, picture, (pv, pf), **kw)


# -- what the tests measure by themselves ----------------------------------------------------------------------------------------

def grey(image) -> np.ndarray:
    return np.asarray(image, np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)


def _correlation(x: np.ndarray, mask: np.ndarray, lag: int) -> float:
    a, b, m = x[lag:], x[:len(x) - lag], mask[lag:] & mask[:len(x) - lag]
    return float((a * b * m).sum() / max(1, m.sum()))


def period(image, mpp: float, near: float, axis: int, times: int = 1, within: float = 0.12, mask=None) -> float:
    """The period, in metres, of the pattern of ``image`` along ``axis`` (0: upwards) next to ``near``: where the picture
    agrees best with itself moved ``times`` periods on, whatever the colours (its edges are compared)."""
    g = cv2.GaussianBlur(grey(image), (0, 0), max(0.6, 0.006 / mpp))
    e = np.abs(cv2.Sobel(g, cv2.CV_32F, axis, 1 - axis))
    e = np.minimum(e, np.percentile(e, 97))
    m = np.ones(e.shape, bool) if mask is None else np.asarray(mask, bool)
    if axis == 1:
        e, m = e.T, m.T
    e = e - e[m].mean()
    lo, hi = int(near * times * (1 - within) / mpp), int(np.ceil(near * times * (1 + within) / mpp))
    lags = np.arange(lo, hi + 1)
    r = np.array([_correlation(e, m, k) for k in lags])
    r = np.convolve(r, [0.25, 0.5, 0.25], "same")
    k = int(np.clip(r[1:-1].argmax() + 1, 1, len(r) - 2))
    bend = r[k - 1] - 2 * r[k] + r[k + 1]
    shift = 0.5 * (r[k - 1] - r[k + 1]) / bend if abs(bend) > 1e-12 else 0.0
    return float((lags[k] + shift) * mpp / times)


def wrap_visible(image) -> tuple[float, float]:
    """How much the edge of a picture shows when it repeats, sideways and upwards: the mean step from the last column (row) to
    the first, over that of the two neighbours inside that differ most."""
    g = np.asarray(image, np.float32)
    out = []
    for axis in (1, 0):
        inner = np.abs(np.diff(g, axis=axis)).mean(axis=(1 - axis, 2)).max()
        out.append(float(np.abs(np.take(g, -1, axis=axis) - np.take(g, 0, axis=axis)).mean() / inner))
    return tuple(out)


def alike(image, paint, mpp: float, texel: float, turn: bool = False) -> float:
    """How well the middle of ``image`` is found in what was painted, 1 the same: both at 2 cm a pixel and without their light.
    ``turn``: the painting goes round, its end beside its beginning."""
    def plain(x, size):
        g = grey(cv2.resize(np.asarray(x, np.float32), None, fx=size / 0.02, fy=size / 0.02, interpolation=cv2.INTER_AREA))
        return g - cv2.GaussianBlur(g, (0, 0), 25)

    a, b = plain(image, mpp), plain(np.concatenate([paint, paint], axis=1) if turn else paint, texel)
    h, w = a.shape
    part = a[h // 5:-(h // 5), w // 4:-(w // 4)]
    return float(cv2.matchTemplate(b, part, cv2.TM_CCOEFF_NORMED).max())


def two_tone(tile) -> float:
    """Metres of cut for a square metre of the tile that run inside a stone (2 cm from any joint) and part two colours."""
    g = cv2.GaussianBlur(tile.image, (0, 0), 0.004 / tile.mpp).astype(np.float32)
    d = max(2, round(0.02 / tile.mpp))
    joints = cv2.morphologyEx(grey(g), cv2.MORPH_BLACKHAT, np.ones((int(0.06 / tile.mpp) | 1,) * 2, np.uint8))
    inside = cv2.dilate(joints, np.ones((2 * d + 1,) * 2, np.uint8)) < 12
    steps = [np.abs(np.roll(g, d, axis) - np.roll(g, -d, axis)).mean(axis=2) for axis in (0, 1)]
    return float((tile.cuts & inside & (np.maximum(*steps) > 15)).sum() * tile.mpp / (tile.width_m * tile.height_m))


# -- more than one wall ------------------------------------------------------------------------------------------------------------

EARTH = np.array([232.0, 96.0, 40.0])  # a red no stone here has: what is of it in a sample came in by mistake


def earth(width: float, height: float, texel: float, seed: int = 9) -> np.ndarray:
    shape = int(round(height / texel)), int(round(width / texel))
    return np.clip(EARTH * (1 + 0.12 * noise(shape, 0.04 / texel, np.random.default_rng(seed)))[..., None], 0, 255)


def red(sample) -> float:
    """The share of what a sample holds good that is :data:`EARTH`."""
    r, g, b = sample.image[sample.mask].astype(float).T
    return float(((r > 1.7 * g) & (r > 2.2 * b)).mean())


def upright(x: float, y: float, z: float, degrees: float = 0.0):
    """Where a wall that starts at ``x``, ``y``, ``z`` and goes ``degrees`` from the east is, for :func:`site`."""
    a = np.radians(degrees)
    return lambda u, v: np.column_stack([x + u * np.cos(a), y + u * np.sin(a), z + v])


def site(tmp_path, patches, proxy, others=(), step: float = 0.05, rough: float = 0.004, **kw):
    """A chunk of several surfaces, ``(where(u, v) -> xyz, width, height, picture)``, each on a page of the texture of its own;
    ``others``: the proxies of other units, ``(us, tipo, (vertices, faces))``."""
    from pyarchinit_photogrammetry.io.mesh_ply import read_mesh, write_mesh, write_mesh_ply

    vs, fs, uvs, pages, n = [], [], [], [], 0
    for k, (where, width, height, _) in enumerate(patches):
        us, up = np.linspace(0, width, int(round(width / step)) + 1), np.linspace(0, height, int(round(height / step)) + 1)
        f, uv = grid(us, up, lambda u, v: np.column_stack([u / width, v / height]))
        U, V = np.meshgrid(us, up)
        p = where(U.ravel(), V.ravel())
        vs.append(p + np.random.default_rng(k).normal(0, rough, p.shape))
        fs.append(f + n)
        uvs.append(uv)
        pages.append(np.full(len(f), k, np.int32))
        n += len(p)
    chunk = chunk_of(tmp_path, np.vstack(vs), np.vstack(fs), np.vstack(uvs), patches[0][3], proxy, **kw)
    names = ["model_texture.jpg"] + [f"model_texture_{k}.jpg" for k in range(1, len(patches))]
    for name, patch in zip(names, patches):
        cv2.imwrite(str(chunk.data_dir / name), np.clip(patch[3], 0, 255).astype(np.uint8)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 95])
    mesh = read_mesh(chunk.product_path("model"))
    mesh.set_texture_files(names)
    mesh.texnumber = np.concatenate(pages)
    write_mesh(chunk.product_path("model"), mesh)
    for us, tipo, (pv, pf) in others:
        write_mesh_ply(chunk.data_dir / "proxies" / f"{tipo}{us}.ply", np.asarray(pv, float) + ORIGIN, pf, double=True)
        chunk.meta["proxies"].append({"name": f"{tipo}{us}", "us": us, "area": "1", "tipo": tipo, "sito": "Scavo", "file": f"proxies/{tipo}{us}.ply"})
    return chunk


def in_plan(chunk, ring, us: str = "2", tipo: str = "USM") -> None:
    """The unit drawn in plan, its corners in metres about :data:`ORIGIN` (with heights: ``(x, y, z)``)."""
    from pyarchinit_photogrammetry.archaeo.stratigraphy import UnitPolygon
    from shapely.geometry import Polygon

    there = chunk.meta.setdefault("drawings", {}).setdefault("units", [])
    ring = [tuple(np.asarray(p, float) + ORIGIN[:len(p)]) for p in ring]
    there.append(UnitPolygon(us=us, area="1", tipo=tipo, geometry=Polygon(ring)).to_dict())


def on_elevation(chunk, polygons) -> None:
    """Units drawn on an elevation along the south face of a wall: ``{us: corners (u, v)}``."""
    from pyarchinit_photogrammetry.archaeo.stratigraphy import units_from_polygons
    from pyarchinit_photogrammetry.engine import elevation_drawings as ed

    chunk.meta["elevations"] = [{"id": "e1", "label": "Prospetto", "crs": chunk.crs, "orthophoto": "elevations/e1/o.tif", "relief": "elevations/e1/r.tif",
                                 "frame": {"kind": "plane", "origin": ORIGIN.tolist(), "u_axis": [1.0, 0.0, 0.0], "v_axis": [0.0, 0.0, 1.0]}}]
    for us, ring in polygons.items():
        assert ed.add_units(chunk, "e1", units_from_polygons([ring], "USM", {"us": us, "area": "1"}, sito="Scavo")) == 1
