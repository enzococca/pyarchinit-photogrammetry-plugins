"""The optical bar (panoramic) camera files of ASP (``.tsai``, :numref:`panoramic` of its manual): the sample camera
``cam_gen`` starts from, and the change of resolution of a camera.

The sample follows the newer optical bar model of ASP (the KH-9 recipe after Ghuffar et al. 2022): a 3D velocity
solved for, a pose at the start and at the end of the scan, scan time and speed absorbed in the motion compensation
factor, no forward tilt (the tilt is in the pose). ``cam_gen`` writes the image size, the centre and the pose; the
focal length (609.6 mm for every KH-4 camera) and the pitch of the scan times the reduction are ours.

A camera made at 1/k of the resolution works at full resolution with the pitch divided by k, the image size of the
full image and the centre moved as pixel centres move: ``c_full = (c_small + 0.5) k - 0.5`` (the small image is the
exact k x k block average of the full one, :func:`..imaging.downsample`).
"""
from __future__ import annotations

from pathlib import Path


def sample(width: int, height: int, pitch_m: float, focal_m: float = 0.6096) -> str:
    """The sample optical bar camera of an image ``width`` x ``height`` with pixels of ``pitch_m`` (already
    multiplied by the reduction)."""
    return "\n".join([
        "VERSION_4", "OPTICAL_BAR",
        f"image_size = {int(width)} {int(height)}",
        f"image_center = {width / 2.0:.1f} {height / 2.0:.1f}",
        f"pitch = {pitch_m:.9g}",
        f"f = {focal_m:.6f}",
        "scan_time = 1", "forward_tilt = 0", "iC = 0 0 0", "iR = 1 0 0 0 1 0 0 0 1", "speed = 0",
        "mean_earth_radius = 6371000", "mean_surface_elevation = 0", "motion_compensation_factor = 0",
        "scan_dir = right", "velocity = 0 0 0", ""])


def read(path) -> dict:
    """The ``key = value`` lines of a ``.tsai`` (values as text, in order); the two header lines under ``_head``."""
    out: dict = {"_head": []}
    for line in Path(path).read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
        elif line.strip():
            out["_head"].append(line.strip())
    return out


def write(values: dict, path) -> Path:
    lines = list(values.get("_head") or ["VERSION_4", "OPTICAL_BAR"])
    lines += [f"{k} = {v}" for k, v in values.items() if k != "_head"]
    Path(path).write_text("\n".join(lines) + "\n")
    return Path(path)


def rescale(src, dst, width: int, height: int, factor: float) -> Path:
    """The camera ``src`` (made on an image ``factor`` times smaller) for the image of ``width`` x ``height``."""
    v = read(src)
    cx, cy = (float(x) for x in v["image_center"].split())
    v["image_size"] = f"{int(width)} {int(height)}"
    v["image_center"] = f"{(cx + 0.5) * factor - 0.5:.6f} {(cy + 0.5) * factor - 0.5:.6f}"
    pitch = v["pitch"].split()
    v["pitch"] = " ".join(f"{float(p) / factor:.9g}" for p in pitch)
    return write(v, dst)


def numbers(path, key: str) -> list[float]:
    return [float(x) for x in read(path)[key].split()]
