"""The photogrammetric model of the chunk around the units, reduced and with its texture baked from the full one:
what is there today, under the volumes and the reconstructions."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import trimesh

FACES = 200_000
TEXTURE = 4096
MARGIN = 0.15  # around the units, as a share of their larger side


def survey_glb(chunk, low, high, origin, name: str, progress=None, cache: Path | None = None) -> bytes | None:
    """The model of ``chunk`` inside the box of the units (``low``, ``high``, world), in the frame of the parts
    (Y up around ``origin``); None when the chunk has no model there. ``cache``: where it is kept, so that it is
    baked again only when the model or the units change."""
    product = getattr(chunk, "product_path", None)
    path = product("model") if product else None
    if path is None or not path.exists():
        return None
    import cv2
    from PIL import Image

    from pyarchinit_photogrammetry.core.progress import as_progress
    from pyarchinit_photogrammetry.engine.normalmap import bake_maps, decimate
    from pyarchinit_photogrammetry.engine.texturing import display_texture, texture_pages
    from pyarchinit_photogrammetry.io.mesh_ply import read_mesh

    progress = as_progress(progress)
    pages = texture_pages(chunk) if "model_textured" in chunk.products else []
    seen = [(f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in [path, *pages] if f.exists()]
    key = hashlib.sha1(repr((seen, np.round(low, 3).tolist(), np.round(high, 3).tolist(), np.round(origin, 3).tolist(),
                             np.asarray(chunk.transform).tolist(), FACES, TEXTURE, name)).encode()).hexdigest()[:16]
    kept = None if cache is None else Path(cache) / f"{name}-{key}.glb"
    if kept is not None and kept.is_file():
        return kept.read_bytes()
    progress(0.0, "VirtualP")
    mesh = read_mesh(path)
    faces = np.asarray(mesh.faces, np.int64)
    world = mesh.xyz @ chunk.transform[:3, :3].T + chunk.transform[:3, 3]
    margin = max(MARGIN * float(np.max((high - low)[:2])), 1.0)
    flat = world[:, :2]  # corner by corner: the whole (faces, 3, 3) array would not fit for a large model
    centres = (flat[faces[:, 0]] + flat[faces[:, 1]] + flat[faces[:, 2]]) / 3
    inside = np.all((centres >= low[:2] - margin) & (centres <= high[:2] + margin), axis=1)
    if not inside.any():
        return None
    image, texcoords = None, None
    if pages and pages[0].suffix.lower() != ".obj" and mesh.texcoords is not None:
        with tempfile.TemporaryDirectory(prefix="virtualp-") as tmp:
            # the pages in one image, made here: in the chunk's folder it would replace that of the 3D view
            aside = Path(tmp) if cache is None else Path(cache)
            aside.mkdir(parents=True, exist_ok=True)
            source, texcoords = display_texture(SimpleNamespace(product_path=chunk.product_path, data_dir=aside),
                                                mesh.texcoords, mesh.texnumber)
            image = cv2.imread(str(source), cv2.IMREAD_COLOR)
        texcoords = texcoords[inside]
    used, cut = np.unique(faces[inside], return_inverse=True)
    verts, cut = mesh.xyz[used], cut.reshape(-1, 3)
    colours = None if mesh.colors is None else mesh.colors[used]
    small_v, small_f = decimate(verts, cut, FACES) if len(cut) > FACES else (verts, cut)
    progress(0.3, "VirtualP")
    colour, _, uv, _ = bake_maps(verts, cut, small_v, small_f, TEXTURE, colours,
                                 texcoords if image is not None else None, image, normals=False,
                                 progress=progress.sub(0.35, 0.6))
    at = small_v @ chunk.transform[:3, :3].T + chunk.transform[:3, 3] - origin
    corner = small_f.reshape(-1)
    up = np.column_stack([at[:, 0], at[:, 2], -at[:, 1]])[corner]
    material = trimesh.visual.material.PBRMaterial(
        baseColorTexture=Image.fromarray(cv2.cvtColor(colour, cv2.COLOR_BGR2RGB)),
        metallicFactor=0.0, roughnessFactor=1.0)
    visual = trimesh.visual.TextureVisuals(uv=uv.reshape(-1, 2), material=material)
    light = trimesh.Trimesh(up, np.arange(len(corner)).reshape(-1, 3), visual=visual, process=False)
    scene = trimesh.Scene()
    scene.add_geometry(light, node_name=name, geom_name=name)
    data = scene.export(file_type="glb")
    if kept is not None:
        kept.parent.mkdir(parents=True, exist_ok=True)
        for old in kept.parent.glob(f"{name}-*.glb"):
            old.unlink()
        kept.write_bytes(data)
    progress(1.0, "VirtualP")
    return data
