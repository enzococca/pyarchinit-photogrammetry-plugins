"""The photogrammetric model of the chunk around the units, reduced and with its texture baked from the full one:
what is there today, under the volumes and the reconstructions."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh

FACES = 200_000
TEXTURE = 4096
MARGIN = 0.15  # around the units, as a share of their larger side


def survey_glb(chunk, low, high, origin, name: str) -> bytes | None:
    """The model of ``chunk`` inside the box of the units (``low``, ``high``, world), in the frame of the parts
    (Y up around ``origin``); None when the chunk has no model there."""
    product = getattr(chunk, "product_path", None)
    path = product("model") if product else None
    if path is None or not path.exists():
        return None
    import cv2
    from PIL import Image

    from pyarchinit_photogrammetry.engine.normalmap import bake_maps, decimate
    from pyarchinit_photogrammetry.engine.texturing import display_texture, texture_pages
    from pyarchinit_photogrammetry.io.mesh_ply import read_mesh

    mesh = read_mesh(path)
    faces = np.asarray(mesh.faces, np.int64)
    world = mesh.xyz @ chunk.transform[:3, :3].T + chunk.transform[:3, 3]
    margin = max(MARGIN * float(np.max((high - low)[:2])), 1.0)
    centres = world[faces].mean(axis=1)[:, :2]
    inside = np.all((centres >= low[:2] - margin) & (centres <= high[:2] + margin), axis=1)
    if not inside.any():
        return None
    image, texcoords = None, None
    pages = texture_pages(chunk) if "model_textured" in chunk.products else []
    if pages and pages[0].suffix.lower() != ".obj" and mesh.texcoords is not None:
        source, texcoords = display_texture(chunk, mesh.texcoords, mesh.texnumber)  # the pages in one image
        image = cv2.imread(str(source), cv2.IMREAD_COLOR)
        texcoords = texcoords[inside]
    used, cut = np.unique(faces[inside], return_inverse=True)
    verts, cut = mesh.xyz[used], cut.reshape(-1, 3)
    colours = None if mesh.colors is None else mesh.colors[used]
    small_v, small_f = decimate(verts, cut, FACES) if len(cut) > FACES else (verts, cut)
    colour, _, uv, _ = bake_maps(verts, cut, small_v, small_f, TEXTURE, colours,
                                 texcoords if image is not None else None, image, normals=False)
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
    return scene.export(file_type="glb")
