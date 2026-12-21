"""A fake Ames Stereo Pipeline at the subprocess boundary: :class:`FakeAsp` replaces ``asp.Runner.spawn``, records
every command and writes what each tool would write - camera files, reports, and small rasters of a synthetic
terrain where the plugin reads them back (DEMs, the reference), the CORONA DEMs being the terrain plus a known noise
(so the figures of accuracy are known). No ASP is ever run."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np

NOISE_M = 2.5  # the standard deviation of the fake CORONA DEMs from the terrain


def terrain(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """A plain at 300 m with a mound of 40 m and a gentle tilt (heights on the ellipsoid)."""
    return 300.0 + 0.002 * (x % 100000) + 40.0 * np.exp(-(((x % 20000) - 10000) ** 2 + ((y % 20000) - 10000) ** 2) / 4e5)


def write_dem(path: Path, crs: str, bounds, cell: float, noise: float = 0.0, seed: int = 0) -> None:
    import rasterio
    from rasterio.transform import from_origin

    xmin, ymin, xmax, ymax = bounds
    w, h = max(2, int(round((xmax - xmin) / cell))), max(2, int(round((ymax - ymin) / cell)))
    xs = xmin + cell * (np.arange(w) + 0.5)
    ys = ymax - cell * (np.arange(h) + 0.5)
    z = terrain(xs[None, :], ys[:, None])
    if noise:
        z = z + np.random.default_rng(seed).normal(0.0, noise, z.shape)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32", crs=crs,
                       transform=from_origin(xmin, ymax, cell, cell), nodata=-32768.0) as d:
        d.write(z.astype("float32"), 1)


def write_image(path: Path, crs: str | None = None, bounds=None, cell: float = 2.0) -> None:
    import rasterio
    from rasterio.transform import from_origin

    if bounds is None:
        w = h = 8
        transform = None
    else:
        xmin, ymin, xmax, ymax = bounds
        w, h = max(2, int((xmax - xmin) / cell)), max(2, int((ymax - ymin) / cell))
        transform = from_origin(xmin, ymax, cell, cell)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    kw = {"crs": crs, "transform": transform} if transform is not None else {}
    with rasterio.open(path, "w", driver="GTiff", width=w, height=h, count=1, dtype="uint8", **kw) as d:
        d.write(np.full((h, w), 100, dtype="uint8"), 1)


class _Proc:
    def __init__(self, text: str, code: int = 0):
        self.stdout = io.BytesIO(text.encode())
        self.code = code
        self.pid = -1

    def wait(self, timeout=None):
        return self.code


class FakeAsp:
    """The tools of ASP as the chain calls them; ``box`` and ``crs`` say where the synthetic rasters go."""

    def __init__(self, box, fail: dict | None = None):
        self.box = box
        self.crs = box.crs
        self.commands: list[list[str]] = []
        self.fail = fail or {}
        self.seed = 0
        self.corrected_noise = 1.5  # of the DEMs made with the cameras of jitter_solve

    def tools(self) -> list[str]:
        return [Path(c[0]).name for c in self.commands]

    def calls(self, tool: str) -> list[list[str]]:
        return [c for c in self.commands if Path(c[0]).name == tool]

    def __call__(self, cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        self.commands.append(cmd)
        tool, args = Path(cmd[0]).name, cmd[1:]
        if tool in self.fail:
            return _Proc(self.fail[tool], 1)
        handler = getattr(self, "_" + tool.replace("-", "_"), None)
        text = handler(args) if handler else ""
        return _Proc((text or "") + "\n[*****] 100%\n")

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def opt(args, name, n=1):
        k = args.index(name)
        return args[k + 1] if n == 1 else args[k + 1:k + 1 + n]

    def bounds(self, args):
        for name in ("-te", "--t_projwin"):
            if name in args:
                return tuple(float(v) for v in self.opt(args, name, 4))
        b = self.box.expanded(3000)
        return (b.xmin, b.ymin, b.xmax, b.ymax)

    # ------------------------------------------------------------------ the tools
    def _stereo(self, args):
        return "ASP 3.8.0\nBuild ID: fake"

    def _gdalbuildvrt(self, args):
        Path(args[0]).write_text("<VRTDataset/>")

    def _dem_geoid(self, args):
        prefix = self.opt(args, "-o")
        src = args[-3]
        out = Path(prefix + "-adj.tif")
        try:
            import shutil

            import rasterio

            with rasterio.open(src):
                pass
            shutil.copy2(src, out)
        except Exception:  # the VRT of the fake tiles: the terrain itself
            write_dem(out, self.crs, self.bounds(args), 30.0)

    def _gdalwarp(self, args):
        cell = float(self.opt(args, "-tr")) if "-tr" in args else 30.0
        write_dem(Path(args[-1]), self.crs, self.bounds(args), cell)

    def _dem_mosaic(self, args):
        import shutil

        shutil.copy2(args[-3], self.opt(args, "-o"))

    def _gdaldem(self, args):
        write_image(Path(args[-1]), self.crs, self.bounds(args), 10.0)

    def _cam_gen(self, args):
        out = Path(self.opt(args, "-o"))
        out.write_text("VERSION_4\nOPTICAL_BAR\nimage_size = 10 1\nimage_center = 5 0.5\npitch = 0.000112\n"
                       "f = 0.6096\niC = 6000000.0 1100000.0 2300000.0\n")
        if "--gcp-file" in args:
            Path(self.opt(args, "--gcp-file")).write_text("0 20.2 10.7 450 1 1 1 img.tif 0 0 1 1\n")

    def _mapproject(self, args):
        crs = self.opt(args, "--t_srs")
        b = tuple(float(v) for v in self.opt(args, "--t_projwin", 4)) if "--t_projwin" in args else None
        cell = float(self.opt(args, "--tr"))
        write_image(Path(args[-1]), crs, b, cell * (4 if b and cell < 5 else 1))

    def _bundle_adjust(self, args):
        prefix = self.opt(args, "-o")
        cams = [a for a in args if a.endswith((".tsai", ".json"))]
        for c in cams:
            Path(f"{prefix}-{Path(c).name}").write_text(Path(c).read_text() if Path(c).exists() else "camera\n")
        imgs = [a for a in args if a.endswith(".tif") and "map" not in Path(a).name][:2]
        Path(prefix + "-convergence_angles.txt").write_text(
            "# Convergence angle percentiles\n# left_image right_image 25% 50% 75% num_matches\n"
            f"{imgs[0] if imgs else 'a'} {imgs[1] if len(imgs) > 1 else 'b'} 27.1 28.9 30.3 9518\n")
        Path(prefix + "-final_residuals_stats.txt").write_text(
            "# Pixel reprojection error per camera\n# Image, mean, median, count\na.tif, 10.5, 0.16, 9803\n"
            "b.tif, 10.3, 0.17, 9803\n")
        for suffix in ("-fwd16__aft16-clean.match", "-fwd16__aft16.match"):
            Path(prefix + suffix).write_text("")

    def _parallel_stereo(self, args):
        pos = [a for a in args if not a.startswith("-")]
        # skip the values of options
        skip = set()
        for name in ("--stereo-algorithm", "--subpixel-mode", "--num-matches-from-disparity", "--corr-seed-mode",
                     "--prev-run-prefix"):
            if name in args:
                skip.add(args.index(name) + 1)
        if "--corr-search" in args:
            k = args.index("--corr-search")
            skip.update(range(k + 1, k + 5))
        pos = [a for i, a in enumerate(args) if not a.startswith("-") and i not in skip]
        if "--correlator-mode" in args:
            prefix = pos[2]
            write_image(Path(prefix + "-F.tif"), self.crs, self.bounds([]), 10.0)
            return
        prefix = pos[4]
        Path(prefix).parent.mkdir(parents=True, exist_ok=True)
        write_image(Path(prefix + "-PC.tif"))
        if "--num-matches-from-disparity" in args:
            Path(f"{prefix}-disp-{Path(pos[0]).stem.replace('.map', '')}__{Path(pos[1]).stem.replace('.map', '')}.match").write_text("")

    def _point2dem(self, args):
        prefix = self.opt(args, "-o")
        cell = float(self.opt(args, "--tr"))
        self.seed += 1
        noise = self.corrected_noise if any(k in prefix for k in ("csm2", "tri2")) else NOISE_M
        write_dem(Path(prefix + "-DEM.tif"), self.opt(args, "--t_srs"), self.bounds(args), cell, noise, self.seed)
        if "--errorimage" in args:
            write_image(Path(prefix + "-IntersectionErr.tif"))

    def _pc_align(self, args):
        prefix = self.opt(args, "-o")
        Path(prefix).parent.mkdir(parents=True, exist_ok=True)
        eye = "\n".join(" ".join("1" if i == j else "0" for j in range(4)) for i in range(4)) + "\n"
        Path(prefix + "-transform.txt").write_text(eye)
        Path(prefix + "-inverse-transform.txt").write_text(eye)
        if "--save-transformed-source-points" in args:
            write_image(Path(prefix + "-trans_source.tif"))
        Path(prefix + "-log-pc_align-12-21-0000-1.txt").write_text(
            "Input: error percentile of smallest errors (meters): 16%: 3.1, 50%: 7.7, 84%: 20.0\n"
            "Output: error percentile of smallest errors (meters): 16%: 1.0, 50%: 2.35, 84%: 6.0\n"
            "Translation vector (North-East-Down, meters): Vector3(-121.1,-352.0,-6.8)\n"
            "Translation vector magnitude (meters): 372.3\n"
            "Axis of rotation and angle (degrees): Vector3(0.4,-0.9,-0.2) 0.97\n")

    def _jitter_solve(self, args):
        prefix = self.opt(args, "-o")
        for c in [a for a in args if a.endswith(".json")]:
            Path(f"{prefix}-{Path(c).stem}.adjusted_state.json").write_text("{}")

    def _dem2gcp(self, args):
        Path(self.opt(args, "--output-gcp")).write_text("".join(f"{i} 20.2 10.7 450 5 5 5 a.tif 1 1 1 1\n"
                                                                for i in range(12)))
