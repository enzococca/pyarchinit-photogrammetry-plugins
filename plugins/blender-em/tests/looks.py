"""Looks of hypotheses as the bake in Blender makes them, written in the test: a textured box as a GLB (Y up, centred on
its origin, one JPEG embedded, one buffer, neutral names) and the picture of its plan (a PNG with a transparent border)."""
from __future__ import annotations

import io
import json
import struct

import numpy as np


def jpeg(side: int) -> bytes:
    """A plain JPEG of ``side`` px."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (side, side), (180, 150, 110)).save(out, "JPEG", quality=90)
    return out.getvalue()


def png_rgba(w: int, h: int) -> bytes:
    """A PNG RGBA of ``w`` x ``h`` px, opaque inside and transparent on a border of a tenth of each side."""
    from PIL import Image

    a = np.zeros((h, w, 4), np.uint8)
    bx, by = max(w // 10, 1), max(h // 10, 1)
    a[by:h - by, bx:w - bx] = (200, 180, 150, 255)
    out = io.BytesIO()
    Image.fromarray(a, "RGBA").save(out, "PNG")
    return out.getvalue()


def _pad(b: bytes, fill: bytes = b"\0") -> bytes:
    return b + fill * (-len(b) % 4)


def look_glb(size=(3.0, 0.6, 2.0), side: int = 256) -> bytes:
    """A box of ``size`` (world x, y, z, metres) centred on 0, as glTF 2.0 binary, Y up: world (x, y, z) is (x, z, -y)."""
    import trimesh

    half = np.asarray(size, float) / 2
    mesh = trimesh.creation.box(bounds=[-half, half])
    v = np.asarray(mesh.vertices, float)
    pos = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]]).astype(np.float32)
    uv = ((v[:, :2] + half[:2]) / (2 * half[:2])).astype(np.float32)
    idx = np.asarray(mesh.faces, np.uint32).ravel()
    parts = [idx.tobytes(), pos.tobytes(), uv.tobytes(), jpeg(side)]
    views, blob = [], b""
    for p in parts:
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(p)})
        blob += _pad(p)
    gltf = {
        "asset": {"version": "2.0", "generator": "look"},
        "scene": 0, "scenes": [{"name": "look", "nodes": [0]}],
        "nodes": [{"name": "look", "mesh": 0}],
        "meshes": [{"name": "look", "primitives": [{"attributes": {"POSITION": 1, "TEXCOORD_0": 2}, "indices": 0, "material": 0}]}],
        "materials": [{"name": "look", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"source": 0}],
        "images": [{"name": "look", "bufferView": 3, "mimeType": "image/jpeg"}],
        "accessors": [
            {"bufferView": 0, "componentType": 5125, "count": int(idx.size), "type": "SCALAR"},
            {"bufferView": 1, "componentType": 5126, "count": len(pos), "type": "VEC3",
             "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
            {"bufferView": 2, "componentType": 5126, "count": len(uv), "type": "VEC2"}],
        "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    text = _pad(json.dumps(gltf).encode("utf-8"), b" ")
    total = 12 + 8 + len(text) + 8 + len(blob)
    return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
