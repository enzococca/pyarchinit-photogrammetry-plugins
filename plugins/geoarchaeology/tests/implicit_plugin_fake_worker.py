"""A worker for the tests of the plugin side of the implicit model: it speaks the protocol of the real one,
with its very code, and answers any job with flat layers under the DEM, half a metre apart, and a tetrahedron
per unit. ``PPG_GEOARCH_FAKE=fail`` makes it raise after a while, as a model that does not solve.

    python -u implicit_plugin_fake_worker.py JOB.json
"""
from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ppg_geoarch_worker_plugin_fake", HERE.parent / "ppg_geoarchaeology" /
                                               "implicit_worker.py")
worker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(worker)


@dataclass
class Result:
    units: list
    labels: np.ndarray
    tops: dict = field(default_factory=dict)
    variance: dict = field(default_factory=dict)
    solids: dict = field(default_factory=dict)
    volumes: dict = field(default_factory=dict)
    loo: dict = field(default_factory=dict)
    info: dict = field(default_factory=dict)


def build(job, dem, progress):
    progress(0.1, "fit")
    if os.environ.get("PPG_GEOARCH_FAKE") == "fail":
        raise ValueError("the fake model does not solve")
    units = [e["unit"] for e in job["column"] if e["kind"] != "cut"]
    zmin, dz = job["zmin"], job["dz"]
    nz = max(int(np.ceil((job["zmax"] - zmin) / dz - 1e-9)), 1)
    zc = zmin + (np.arange(nz) + 0.5) * dz
    tops = {u: dem.astype(np.float32) - 0.5 * i for i, u in enumerate(units)}
    labels = np.full(dem.shape + (nz,), -1, dtype=np.int16)
    for i, u in enumerate(units):
        under = zc[None, None, :] < np.nan_to_num(tops[u], nan=-1e9)[:, :, None]
        labels[under] = i
    grid = job["grid"]
    x, y = grid["x0"] + grid["cell"], grid["y0"] - grid["cell"]
    solids = {}
    for i, u in enumerate(units):
        vertices = np.array([[x, y, 0], [x + 1, y, 0], [x, y + 1, 0], [x, y, 1]], dtype=np.float64) + [0, 0, zmin + i]
        faces = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]], dtype=np.int32)
        solids[u] = (vertices, faces)
    cuts = {}
    for cut, spec in (job.get("cuts") or {}).items():
        cuts[cut] = {"edge": "drawn" if spec.get("outline") else "estimated", "profile": spec.get("profile"), "field": False,
                     "plan_area": 50.0, "volume_range": {"flat": 100.0, "bowl": 80.0, "v": 50.0},
                     "cut_volume_range": {"flat": 120.0, "bowl": 100.0, "v": 70.0},
                     "base_miss": [0.0] * len(spec.get("base") or ()), "base_capped": [False] * len(spec.get("base") or ())}
    series = [u for s in job["series"] for u in s["units"]]
    return Result(units, labels, tops, {u: np.full(dem.shape, 0.01, np.float32) for u in series}, solids,
                  {u: float((labels == i).sum() * grid["cell"] ** 2 * dz) for i, u in enumerate(units)},
                  {u: {"rmse": 0.25, "mae": 0.2, "n": 4, "nan": 0} for u in series} if job["options"].get("folds") else {},
                  {"vertical": 8.0, "cuts": cuts, "warnings": [{"code": "few_holes", "series": "ground"}],
                   **_checks(job)})


def _checks(job):
    """What the engine says of the data, the solver and the faults: made up, in its shape."""
    options = job["options"]
    rows = [{"kind": "contact", "series": "ground", "unit": c[0], "hole": c[5] if len(c) > 5 else None, "x": c[1],
             "y": c[2], "z": c[3], "misfit_m": 0.1 * (-1) ** k, "residual": 0.01, "status": "used", "reason": None}
            for k, c in enumerate(job["contacts"])]
    rows += [{"kind": "orientation", "series": "ground", "unit": o[0], "hole": None, "x": o[1], "y": o[2], "z": o[3],
              "angle_deg": 12.0, "angle_fitted_deg": None, "status": "dropped", "reason": "turned_the_field_over"}
             for o in job.get("orientations") or ()]
    rows += [{"kind": "base", "series": "ground", "unit": u, "hole": "S1", "x": c[1], "y": c[2], "z": c[3],
              "misfit_m": 0.3, "angle_deg": None, "angle_fitted_deg": None, "status": "used", "reason": ""}
             for u, k in (job.get("unconformities") or {}).items() if k == "erode" for c in job["contacts"][:2]]
    solver = options.get("solver") or "python"
    used = "python" if solver != "native" else "native"
    faults = {f["name"]: {"throw": f.get("throw") or 2.0, "estimated": f.get("throw") is None, "dip": f["dip"],
                          "dip_direction": f["dip_direction"], "sealed_by": f.get("sealed_by"),
                          "data_offsets": {"US 2": 2.0}, "model_offsets": {"US 2": 1.9}}
              for f in job.get("faults") or ()}
    relations = {"faults": {name: {"displaces": ["US 2", "US 3"], "truncated_by": [], "sealed_by": f["sealed_by"]}
                            for name, f in faults.items()},
                 "unconformities": {u: {"kind": k, "truncates": ["US 3"], "faults": [], "above": ["US 1", u],
                                        "surface": "base of " + u if k == "erode" else "US 3"}
                                    for u, k in (job.get("unconformities") or {}).items()}}
    return {"solver": {"choice": solver, "precision": options.get("precision"), "used": [used],
                       "native_available": used == "native", "seconds": 1.5,
                       "fields": [{"fields": ["ground"], "solver": used, "fallback": None,
                                   "elements": options.get("nelements") or 20000,
                                   "position_tolerance": options.get("precision"), "seconds": 1.5}],
                       "fallbacks": []},
            "verification": {"rows": rows, "exclusions": [{"series": "ground", "family": "value", "reason": "nan",
                                                           "count": 0, "explanation": "none"}][:0]},
            "relations": relations, "faults": faults,
            "series": job["series"]}


def bench(solver="python", nelements=1000):
    return {"solver": solver, "asked": solver, "available": True, "elements": nelements,
            "seconds": 10.0 if solver == "python" else 2.5, "peak_mb_before": 30.0,
            "peak_mb": 800.0 if solver == "python" else 190.0, "misfit": 0.001}


if __name__ == "__main__":
    sys.exit(worker.main(sys.argv[1:], build=build, versions=lambda: {"loopstructural": "0.0-fake", "python": "3"},
                         bench=bench))
