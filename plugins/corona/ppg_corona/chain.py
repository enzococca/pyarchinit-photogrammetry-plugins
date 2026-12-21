"""The processing chain of a CORONA fore/aft pair for one site, with Ames Stereo Pipeline.

Site by site: the cameras of the whole frames are oriented at 1/16 of the resolution against the reference DEM
(Copernicus covers the strip), then the box of the site is processed at full resolution and aligned to the reference
there. The steps (from the trial on a KH-4B pair, after the KH-9 recipe of the ASP manual and Ghuffar et al. 2022):

1. ``scans``: tiled copies of the scans, the aft frame turned by 180 degrees (the IGEOLO order of the corners then
   fits both frames), exact 1/16 copies;
2. ``reference``: Copernicus tiles over both frames (or more), on the WGS84 ellipsoid (``dem_geoid
   --reverse-adjustment``), on the processing grid at 30 m, a blurred copy for mapprojection; the reference of the
   site (Copernicus or the user's DEM, on the ellipsoid);
3. ``cameras``: ``cam_gen --camera-type opticalbar --refine-camera`` from the corners (and their GCP files);
4. ``adjust``: 1/16 images mapprojected for matching, ``bundle_adjust`` with the corner GCP, heights from the DEM
   (10 km of uncertainty: only to hold the solution) and the motion of the film (``other_intrinsics``);
5. ``strip``: 1/16 stereo over the overlap of the frames, DEM at 60 m, ``pc_align`` point-to-plane to the reference;
6. ``intrinsics``: ``bundle_adjust`` again from that alignment, focal length and film motion free, the optical
   centre fixed (free, it wanders by thousands of pixels without changing the DEM), heights from the DEM at 50 m;
7. ``site_first``: cameras to full resolution; the box with a margin mapprojected at 4 m, stereo, DEM at 20 m,
   ``pc_align`` to the site reference, the transform applied to the cameras;
8. ``site_final``: the box mapprojected at 2 m with the aligned cameras (with cameras still off, the edge of the
   box fell outside the stereo overlap and made a blunder), ``asp_mgm`` stereo, a last small alignment, DEMs at 5
   and 10 m, the orthophoto of the forward frame at 2 m on the CORONA DEM;
9. ``distortion`` (off by default): the cameras as CSM linescan cameras cropped to the box, ``dem2gcp`` (ground control
   from the hillshades of the CORONA and the reference DEMs) and ``jitter_solve`` (a pose every 300 lines), stereo
   again, its DEMs and orthophoto: removes the bands of the film distortion near the control;
10. ``check``: the hold-out check, four ways: aligned (and corrected) with the reference of one half of the box only,
    measured on the other half. It decides whether the corrected model is delivered;
11. ``products``: the DEMs (back to EGM2008 heights) and the orthophoto of that model, the difference from the
    reference, the figures on stable ground.

Every step is resumable: what it writes is checked and a step done is not done again (``run.json``). All the
files are reached through a path without spaces or symbols (:func:`..asp.nospace`).
"""
from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path

from . import asp, camera, imaging, refdem, scans, stats
from .area import Box
from .texts import step_name, t

SUB = 16  # the reduction of the orientation of the whole frames
STEPS = ("scans", "reference", "cameras", "adjust", "strip", "intrinsics", "site_first", "site_final", "distortion",
         "check", "products")
WEIGHTS = {"scans": 2, "reference": 4, "cameras": 1, "adjust": 11, "strip": 9, "intrinsics": 11, "site_first": 11,
           "site_final": 27, "distortion": 75, "check": 10, "products": 1}  # tens of seconds on the trial box
CHECK_CORRECTED = 165  # the check with the correction of the film distortion, solved four times
GSD = 2.0  # metres: orthophoto and the stereo of the site
FIRST_GSD = 4.0  # metres: the first pass over the site
MARGIN = 2000.0  # metres around the box in the first pass (cameras may be a km off before it)
REF_MARGIN = 3000.0  # metres of reference around the box
JITTER_LINES = 300  # lines per pose sample of jitter_solve (~600 m on the ground at 2 m)
JITTER_MATCHES = 30000  # dense matches jitter_solve keeps (its default is 10,000)
JITTER_MAX_INITIAL_PX = 20  # matches off by more pixels before the solve are dropped


class ChainError(RuntimeError):
    pass


def default_config() -> dict:
    return {"forward": None, "aft": None, "forward_corners": None, "aft_corners": None, "box": None,
            "reference": {"kind": "copernicus"}, "distortion": False, "pitch": None, "focal": 0.6096,
            "mission": "", "date": None, "system": "", "label": ""}


class Run:
    """One run of the chain in its work folder (``run.json`` keeps the configuration and the steps done)."""

    def __init__(self, work: Path, config: dict | None = None, bin_dir: Path | None = None, cache: Path | None = None):
        self.real = Path(work)
        self.real.mkdir(parents=True, exist_ok=True)
        self.state_path = self.real / "run.json"
        state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        old = state.get("config") or {}
        self.config = {**default_config(), **old, **(config or {})}
        if state.get("steps") and _plain(self.config) != _plain({**default_config(), **old}):
            raise ChainError(t("La cartella di lavoro contiene un'altra elaborazione, con altre scansioni o un altro "
                               "riquadro: scegline una nuova.", "The work folder holds another run, with other scans "
                               "or another box: choose a new one."))
        self.steps: dict = state.get("steps") or {}
        self.results: dict = state.get("results") or {}
        self.bin_dir = bin_dir
        self.cache = Path(cache) if cache else self.real / "cache"
        self.w = asp.nospace(self.real)
        self.runner: asp.Runner | None = None
        if config is not None and not state:
            self.save()  # a run stopped in its first step goes on from here

    # ------------------------------------------------------------------ state
    def save(self) -> None:
        self.state_path.write_text(json.dumps({"config": self.config, "steps": self.steps, "results": self.results},
                                              indent=1, default=str))

    def done(self, step: str) -> bool:
        return bool(self.steps.get(step, {}).get("done"))

    def box(self) -> Box:
        return Box.from_dict(self.config["box"])

    @property
    def crs(self) -> str:
        return self.box().crs

    def p(self, *parts) -> Path:
        """A path of the work folder, reached without spaces."""
        path = self.w.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def weight(self, step: str) -> int:
        return CHECK_CORRECTED if step == "check" and self.config.get("distortion") else WEIGHTS[step]

    def todo(self) -> list[str]:
        return [s for s in STEPS if (s != "distortion" or self.config.get("distortion")) and not self.done(s)]

    # ------------------------------------------------------------------ running
    def execute(self, progress=None, steps: list[str] | None = None) -> dict:
        """Run the steps not done yet (or ``steps``), in order; returns the results."""
        if self.bin_dir is None:
            self.bin_dir = asp.ensure(progress)
        wanted = [s for s in STEPS if (s != "distortion" or self.config.get("distortion"))]
        total = sum(self.weight(s) for s in wanted)
        offset = 0.0
        shown = [0.0]
        for step in wanted:
            share = self.weight(step) / total
            if (steps is None and self.done(step)) or (steps is not None and step not in steps):
                offset += share
                continue

            def sub(f, m="", _o=offset, _s=share, _step=step):
                # the tools of a step report their own share; the bar only grows
                if progress is not None:
                    shown[0] = max(shown[0], min(_o + _s * max(0.0, min(f, 1.0)), 1.0))
                    progress(shown[0], m or step_name(_step))

            self.runner = asp.Runner(self.bin_dir, self.real / "logs", progress=sub)
            t0 = time.monotonic()
            sub(0.0, step_name(step))
            info = getattr(self, f"step_{step}")(sub) or {}
            self.steps[step] = {"done": True, "seconds": round(time.monotonic() - t0, 1), "info": info,
                                "calls": self.runner.calls}
            self.save()
            offset += share
        if progress is not None:
            progress(1.0, t("CORONA: fatto", "CORONA: done"))
        return self.results

    def tool(self, name: str, args, label: str = "", start: float = 0.0, end: float = 1.0, expect=()) -> list[str]:
        return self.runner.run(name, args, label=label, start=start, end=end, expect=expect)

    # ------------------------------------------------------------------ 1. scans
    def scan(self, which: str) -> scans.Scan:
        return scans.read_scan(self.config[which], corners=self.config.get(f"{which}_corners"))

    def step_scans(self, progress) -> dict:
        info = {}
        for k, which in enumerate(("forward", "aft")):
            s = self.scan(which)
            key = "fwd" if which == "forward" else "aft"
            full = self.p("scans", f"{key}.tif")
            small = self.p("scans", f"{key}16.tif")
            if not full.exists():
                imaging.convert(s.path, full, rotate180=(which == "aft"),
                                progress=lambda f, m, k=k: progress((k + 0.7 * f) / 2.0, m),
                                msg=t(f"Copia della scansione {s.label}", f"Copy of the scan {s.label}"))
            if not small.exists():
                imaging.downsample(full, small, SUB, progress=lambda f, m, k=k: progress((k + 0.7 + 0.3 * f) / 2.0, m),
                                   msg=t(f"Copia a 1/{SUB} di {s.label}", f"1/{SUB} copy of {s.label}"))
            w, h = _size(full)
            sw, sh = _size(small)
            info[key] = {"label": s.label, "width": w, "height": h, "small": [sw, sh], "corners": s.corners,
                         "corners_source": s.corners_source, "rotated": which == "aft"}
        self.results["scans"] = info
        return info

    # ------------------------------------------------------------------ 2. reference
    def strip_bounds(self) -> tuple[float, float, float, float]:
        """Longitudes and latitudes holding both frames, with a margin."""
        polys = [self.scan("forward").footprint, self.scan("aft").footprint]
        w = min(p.bounds[0] for p in polys) - 0.05
        s = min(p.bounds[1] for p in polys) - 0.05
        e = max(p.bounds[2] for p in polys) + 0.05
        n = max(p.bounds[3] for p in polys) + 0.05
        return w, s, e, n

    def step_reference(self, progress) -> dict:
        from pyproj import Transformer

        from .area import _crs

        lon0, lat0, lon1, lat1 = self.strip_bounds()
        names = refdem.tiles_for(lon0, lat0, lon1, lat1)
        files, missing = refdem.download(names, self.cache / "copernicus", progress=lambda f, m: progress(0.35 * f, m))
        if not files:
            raise ChainError(t("Nessuna tessera Copernicus sopra i fotogrammi", "No Copernicus tile under the frames"))
        tiles = self.p("ref", "tiles", "x").parent
        for f in files:
            link = tiles / f.name
            if not link.exists():
                try:
                    link.symlink_to(f.resolve())
                except OSError:
                    shutil.copy2(f, link)
        vrt = self.p("ref", "cop.vrt")
        self.tool("gdalbuildvrt", [vrt] + [tiles / f.name for f in files], start=0.35, end=0.4, expect=(vrt,))
        ell = self.p("ref", "cop_ell")
        self.tool("dem_geoid", ["--geoid", "egm2008", "--reverse-adjustment", vrt, "-o", ell],
                  label=t("Copernicus sull'ellissoide", "Copernicus on the ellipsoid"), start=0.4, end=0.6,
                  expect=(Path(str(ell) + "-adj.tif"),))
        tr = Transformer.from_crs(_crs("EPSG:4326"), _crs(self.crs), always_xy=True)
        xs, ys = tr.transform([lon0, lon1, lon1, lon0], [lat0, lat0, lat1, lat1])
        ref = self.p("ref", "ref.tif")
        self.tool("gdalwarp", ["-overwrite", "-t_srs", self.crs, "-tr", "30", "30", "-r", "cubic", "-te",
                               f"{min(xs):.0f}", f"{min(ys):.0f}", f"{max(xs):.0f}", f"{max(ys):.0f}",
                               "-co", "TILED=YES", "-co", "COMPRESS=DEFLATE", "-co", "BIGTIFF=IF_SAFER",
                               "-dstnodata", "-32768", Path(str(ell) + "-adj.tif"), ref],
                  label=t("Riferimento sulla griglia", "Reference on the grid"), start=0.6, end=0.75, expect=(ref,))
        blur = self.p("ref", "ref_blur.tif")
        self.tool("dem_mosaic", ["--dem-blur-sigma", "3", ref, "-o", blur], start=0.75, end=0.85, expect=(blur,))
        site = self.site_reference(ref, progress)
        info = {"tiles": [f.name for f in files], "missing": missing, "site_reference": self.config["reference"]["kind"],
                "site_coverage": round(refdem.covers(site, self.box()), 3)}
        if info["site_coverage"] < 0.8:
            raise ChainError(t(f"Il DEM di riferimento copre solo il {info['site_coverage']:.0%} del riquadro",
                               f"The reference DEM covers only {info['site_coverage']:.0%} of the box"))
        self.results["reference"] = info
        return info

    def site_reference(self, ref: Path, progress) -> Path:
        """The reference of the box (with a margin) on the ellipsoid: a crop of Copernicus or the user's DEM."""
        b = self.box().expanded(REF_MARGIN)
        out = self.p("ref", "site_ref.tif")
        if self.config["reference"].get("kind", "copernicus") != "file":
            self.tool("gdalwarp", ["-overwrite", "-t_srs", self.crs, "-tr", "30", "30", "-r", "cubic", "-te"]
                      + b.projwin() + ["-dstnodata", "-32768", "-co", "TILED=YES", ref, out],
                      label=t("Riferimento del riquadro", "Reference of the box"), start=0.92, end=1.0, expect=(out,))
            return out
        datum = self.config["reference"].get("datum", "egm2008")
        grid = self.p("ref", "user_grid.tif")
        progress(0.85, t("Riferimento del riquadro", "Reference of the box"))
        try:
            refdem.prepare(self.config["reference"]["path"], grid, self.crs, (b.xmin, b.ymin, b.xmax, b.ymax))
        except (OSError, ValueError) as exc:
            raise ChainError(t(f"Il DEM di riferimento non si può usare: {exc}",
                               f"The reference DEM cannot be used: {exc}")) from exc
        if datum in ("egm2008", "egm96"):
            pre = self.p("ref", "user_ell")
            self.tool("dem_geoid", ["--geoid", datum, "--reverse-adjustment", grid, "-o", pre], start=0.9, end=1.0,
                      expect=(Path(str(pre) + "-adj.tif"),))
            grid = Path(str(pre) + "-adj.tif")
        shutil.copy2(grid, out)
        return out

    # ------------------------------------------------------------------ 3. cameras
    def step_cameras(self, progress) -> dict:
        info = {}
        for k, key in enumerate(("fwd", "aft")):
            which = "forward" if key == "fwd" else "aft"
            s = self.scan(which)
            small = self.p("scans", f"{key}16.tif")
            sw, sh = _size(small)
            full_w = self.results["scans"][key]["width"]
            pitch = scans.pitch_of(full_w, self.config.get("pitch")) * SUB
            sample = self.p("cam16", f"sample_{key}.tsai")
            sample.write_text(camera.sample(sw, sh, pitch, float(self.config.get("focal") or 0.6096)))
            out = self.p("cam16", f"{key}.tsai")
            gcp = self.p("cam16", f"{key}.gcp")
            lonlat = " ".join(f"{lon:.6f} {lat:.6f}" for lon, lat in s.corners)
            self.tool("cam_gen", ["--sample-file", sample, "--camera-type", "opticalbar", "--lon-lat-values", lonlat,
                                  small, "--reference-dem", self.p("ref", "ref.tif"), "--refine-camera",
                                  "--gcp-file", gcp, "-o", out],
                      label=t(f"Camera iniziale {key}", f"Initial camera {key}"), start=k / 2, end=(k + 1) / 2,
                      expect=(out, gcp))
            info[key] = {"pitch_m": pitch / SUB, "height_km": _camera_height_km(out)}
        self.results["cameras"] = info
        return info

    # ------------------------------------------------------------------ 4. adjust
    def map16(self, key: str, cam: Path, folder: str, start: float, end: float) -> Path:
        out = self.p(folder, f"{key}16.map.tif")
        self.tool("mapproject", ["--tr", f"{GSD * SUB:.0f}", "--t_srs", self.crs, self.p("ref", "ref_blur.tif"),
                                 self.p("scans", f"{key}16.tif"), cam, out],
                  label=t(f"Proiezione a 1/{SUB} di {key}", f"1/{SUB} mapprojection of {key}"), start=start, end=end,
                  expect=(out,))
        return out

    def step_adjust(self, progress) -> dict:
        maps = [self.map16(k, self.p("cam16", f"{k}.tsai"), "ba16", 0.15 * i, 0.15 * (i + 1))
                for i, k in enumerate(("fwd", "aft"))]
        prefix = self.p("ba16", "run")
        self.tool("bundle_adjust", [self.p("scans", "fwd16.tif"), self.p("scans", "aft16.tif"),
                                    self.p("cam16", "fwd.tsai"), self.p("cam16", "aft.tsai"),
                                    "--mapprojected-data", f"{maps[0]} {maps[1]}",
                                    self.p("cam16", "fwd.gcp"), self.p("cam16", "aft.gcp"),
                                    "--inline-adjustments", "--solve-intrinsics",
                                    "--intrinsics-to-float", "other_intrinsics", "--intrinsics-to-share", "none",
                                    "--heights-from-dem", self.p("ref", "ref.tif"),
                                    "--heights-from-dem-uncertainty", "10000",
                                    "--ip-per-image", "100000", "--ip-inlier-factor", "1000",
                                    "--remove-outliers-params", "75 3 1000 1000", "--num-iterations", "250",
                                    "-o", prefix],
                  label=t("Compensazione a 1/16", "Bundle adjustment at 1/16"), start=0.3, end=1.0,
                  expect=(self.p("ba16", "run-fwd.tsai"), self.p("ba16", "run-aft.tsai")))
        info = _ba_report(self.p("ba16", "run"))
        self.results["adjust"] = info
        return info

    # ------------------------------------------------------------------ 5. strip
    def step_strip(self, progress) -> dict:
        cams = [self.p("ba16", f"run-{k}.tsai") for k in ("fwd", "aft")]
        maps = [self.map16(k, cams[i], "strip16", 0.1 * i, 0.1 * (i + 1)) for i, k in enumerate(("fwd", "aft"))]
        st = self.p("strip16", "st", "run")
        self.tool("parallel_stereo", ["--stereo-algorithm", "asp_mgm", "--subpixel-mode", "9", maps[0], maps[1],
                                      cams[0], cams[1], st, self.p("ref", "ref_blur.tif")],
                  label=t("Stereo della striscia a 1/16", "Stereo of the strip at 1/16"), start=0.2, end=0.75,
                  expect=(Path(str(st) + "-PC.tif"),))
        dem = self.p("strip16", "dem60")
        self.tool("point2dem", ["--tr", "60", "--t_srs", self.crs, Path(str(st) + "-PC.tif"), "-o", dem],
                  start=0.75, end=0.82, expect=(Path(str(dem) + "-DEM.tif"),))
        al = self.p("strip16", "al", "run")
        self.tool("pc_align", ["--max-displacement", "1500", "--alignment-method", "point-to-plane",
                               self.p("ref", "ref.tif"), Path(str(dem) + "-DEM.tif"), "-o", al],
                  label=t("Allineamento della striscia", "Alignment of the strip"), start=0.82, end=1.0,
                  expect=(Path(str(al) + "-transform.txt"),))
        info = _transform_info(Path(str(al) + "-transform.txt"))
        before = _quick_nmad(Path(str(dem) + "-DEM.tif"), self.p("ref", "ref.tif"))
        info["nmad_before_m"] = before
        self.results["strip"] = info
        return info

    # ------------------------------------------------------------------ 6. intrinsics
    def step_intrinsics(self, progress) -> dict:
        prefix = self.p("ba16b", "run")
        self.tool("bundle_adjust", [self.p("scans", "fwd16.tif"), self.p("scans", "aft16.tif"),
                                    self.p("ba16", "run-fwd.tsai"), self.p("ba16", "run-aft.tsai"),
                                    "--initial-transform", self.p("strip16", "al", "run-transform.txt"),
                                    "--clean-match-files-prefix", self.p("ba16", "run"),
                                    "--inline-adjustments", "--solve-intrinsics",
                                    "--intrinsics-to-float", "focal_length other_intrinsics",
                                    "--intrinsics-to-share", "none",
                                    "--heights-from-dem", self.p("ref", "ref.tif"),
                                    "--heights-from-dem-uncertainty", "50",
                                    "--num-iterations", "250", "-o", prefix],
                  label=t("Focale e moto del film", "Focal length and film motion"), start=0.0, end=0.9,
                  expect=(self.p("ba16b", "run-run-fwd.tsai"), self.p("ba16b", "run-run-aft.tsai")))
        info = _ba_report(prefix)
        for key in ("fwd", "aft"):
            w, h = self.results["scans"][key]["width"], self.results["scans"][key]["height"]
            camera.rescale(self.p("ba16b", f"run-run-{key}.tsai"), self.p("cams", f"{key}.tsai"), w, h, SUB)
            info[f"focal_{key}_m"] = camera.numbers(self.p("cams", f"{key}.tsai"), "f")[0]
        self.results["intrinsics"] = info
        return info

    # ------------------------------------------------------------------ 7. site, first pass
    def mapproject(self, key: str, cam: Path, dem: Path, out: Path, box: Box, gsd: float, start: float,
                   end: float, label: str = "") -> Path:
        self.tool("mapproject", ["--tr", f"{gsd:g}", "--t_srs", self.crs, "--t_projwin"] + box.projwin()
                  + [dem, self.p("scans", f"{key}.tif"), cam, out],
                  label=label or t(f"Proiezione di {key}", f"Mapprojection of {key}"), start=start, end=end,
                  expect=(out,))
        return out

    def apply_transform(self, cams: list[Path], transform: Path, prefix: Path, at: float) -> list[Path]:
        images = [self.p("scans", "fwd.tif"), self.p("scans", "aft.tif")]
        self.tool("bundle_adjust", list(images) + list(cams) + ["--initial-transform", transform,
                                                                 "--apply-initial-transform-only",
                                                                 "--inline-adjustments", "-o", prefix],
                  label=t("Camere allineate", "Cameras aligned"), start=at, end=at)
        out = [Path(f"{prefix}-{Path(c).name}") for c in cams]
        missing = [p for p in out if not p.exists()]
        if missing:
            raise ChainError(f"bundle_adjust wrote no {missing[0].name}")
        return out

    def step_site_first(self, progress) -> dict:
        box = self.box().expanded(MARGIN)
        cams = [self.p("cams", "fwd.tsai"), self.p("cams", "aft.tsai")]
        maps = [self.mapproject(k, cams[i], self.p("ref", "ref_blur.tif"), self.p("site1", f"{k}.map.tif"), box,
                                FIRST_GSD, 0.12 * i, 0.12 * (i + 1)) for i, k in enumerate(("fwd", "aft"))]
        st = self.p("site1", "st", "run")
        self.tool("parallel_stereo", ["--stereo-algorithm", "asp_mgm", "--subpixel-mode", "9", maps[0], maps[1],
                                      cams[0], cams[1], st, self.p("ref", "ref_blur.tif")],
                  label=t("Stereo del riquadro, primo passaggio", "Stereo of the box, first pass"), start=0.24,
                  end=0.8, expect=(Path(str(st) + "-PC.tif"),))
        dem = self.p("site1", "dem20")
        self.tool("point2dem", ["--tr", "20", "--t_srs", self.crs, Path(str(st) + "-PC.tif"), "-o", dem],
                  start=0.8, end=0.85, expect=(Path(str(dem) + "-DEM.tif"),))
        before = _quick_nmad(Path(str(dem) + "-DEM.tif"), self.p("ref", "site_ref.tif"))
        al = self.p("site1", "al", "run")
        self.tool("pc_align", ["--max-displacement", "1000", "--alignment-method", "point-to-plane",
                               self.p("ref", "site_ref.tif"), Path(str(dem) + "-DEM.tif"), "-o", al],
                  label=t("Allineamento del riquadro", "Alignment of the box"), start=0.85, end=0.95,
                  expect=(Path(str(al) + "-transform.txt"),))
        aligned = self.apply_transform(cams, Path(str(al) + "-transform.txt"), self.p("cams_al", "run"), 0.95)
        for src, key in zip(aligned, ("fwd", "aft")):
            shutil.copy2(src, self.p("cams_al", f"{key}.tsai"))
        info = _transform_info(Path(str(al) + "-transform.txt")) | before
        self.results["site_first"] = info
        return info

    # ------------------------------------------------------------------ 8. site, final pass
    def stereo_box(self, folder: str, cams: list[Path], images=None, start: float = 0.0, end: float = 1.0,
                   dense: bool = False) -> Path:
        """Mapprojection of the box at 2 m with ``cams`` and asp_mgm stereo; the point cloud."""
        box = self.box()
        keys = ("fwd", "aft")
        span = end - start
        maps = []
        for i, k in enumerate(keys):
            out = self.p(folder, f"{k}.map.tif")
            if images is None:
                maps.append(self.mapproject(k, cams[i], self.p("ref", "ref_blur.tif"), out, box, GSD,
                                            start + span * 0.1 * i, start + span * 0.1 * (i + 1)))
            else:
                self.tool("mapproject", ["--tr", f"{GSD:g}", "--t_srs", self.crs, "--t_projwin"] + box.projwin()
                          + [self.p("ref", "ref_blur.tif"), images[i], cams[i], out],
                          start=start + span * 0.1 * i, end=start + span * 0.1 * (i + 1), expect=(out,))
                maps.append(out)
        st = self.p(folder, "st", "run")
        args = ["--stereo-algorithm", "asp_mgm", "--subpixel-mode", "9"]
        if dense:
            args += ["--num-matches-from-disparity", "100000"]
        self.tool("parallel_stereo", args + [maps[0], maps[1], cams[0], cams[1], st, self.p("ref", "ref_blur.tif")],
                  label=t("Stereo del riquadro a 2 m", "Stereo of the box at 2 m"), start=start + span * 0.2,
                  end=start + span * 0.9, expect=(Path(str(st) + "-PC.tif"),))
        return Path(str(st) + "-PC.tif")

    def dems(self, folder: str, cloud: Path, start: float, end: float) -> dict:
        box = self.box()
        out = {}
        for i, (cell, name) in enumerate(((5, "dem5"), (10, "dem10"))):
            prefix = self.p(folder, name)
            args = ["--tr", str(cell), "--t_srs", self.crs, "--t_projwin"] + box.projwin()
            if cell == 5:
                args.append("--errorimage")
            self.tool("point2dem", args + [cloud, "-o", prefix], start=start + (end - start) * i / 2,
                      end=start + (end - start) * (i + 1) / 2, expect=(Path(str(prefix) + "-DEM.tif"),))
            out[name] = Path(str(prefix) + "-DEM.tif")
        return out

    def step_site_final(self, progress) -> dict:
        cams = [self.p("cams_al", "fwd.tsai"), self.p("cams_al", "aft.tsai")]
        cloud = self.stereo_box("site2", cams, start=0.0, end=0.6)
        d10 = self.p("site2", "pre10")
        self.tool("point2dem", ["--tr", "10", "--t_srs", self.crs, cloud, "-o", d10], start=0.6, end=0.65,
                  expect=(Path(str(d10) + "-DEM.tif"),))
        al = self.p("site2", "al", "run")
        self.tool("pc_align", ["--max-displacement", "200", "--alignment-method", "point-to-plane",
                               "--save-transformed-source-points", self.p("ref", "site_ref.tif"), cloud, "-o", al],
                  label=t("Allineamento fine", "Fine alignment"), start=0.65, end=0.75,
                  expect=(Path(str(al) + "-trans_source.tif"),))
        dems = self.dems("site2", Path(str(al) + "-trans_source.tif"), 0.75, 0.85)
        final = self.apply_transform(cams, Path(str(al) + "-transform.txt"), self.p("cams_final", "run"), 0.85)
        for src, key in zip(final, ("fwd", "aft")):
            shutil.copy2(src, self.p("cams_final", f"{key}.tsai"))
        self.orthophoto("site2", dems["dem5"], self.p("scans", "fwd.tif"), self.p("cams_final", "fwd.tsai"), 0.85, 1.0)
        info = _transform_info(Path(str(al) + "-transform.txt"))
        info["dems"] = {k: str(v.relative_to(self.w)) for k, v in dems.items()}
        self.results["site_final"] = info
        return info

    def orthophoto(self, folder: str, dem5: Path, image: Path, cam: Path, start: float, end: float) -> Path:
        """The forward image on the DEM it goes with (holes filled), at 2 m: ``<folder>/ortho.tif``."""
        mid = start + (end - start) * 0.2
        filled = self.p(folder, "dem5_filled.tif")
        self.tool("dem_mosaic", ["--hole-fill-length", "50", dem5, "-o", filled], start=start, end=mid, expect=(filled,))
        out = self.p(folder, "ortho.tif")
        self.tool("mapproject", ["--tr", f"{GSD:g}", "--t_srs", self.crs, "--t_projwin"] + self.box().projwin()
                  + [filled, image, cam, out], label=t("Ortofoto", "Orthophoto"), start=mid, end=end, expect=(out,))
        return out

    # ------------------------------------------------------------------ 9. distortion
    def step_distortion(self, progress) -> dict:
        """The film distortion corrected on the whole box, the DEMs and the orthophoto of the corrected cameras. A
        tool that fails does not lose the run: the panoramic model is delivered and the note says so."""
        try:
            images, jcams, info = self.linescan([self.p("cams_final", "fwd.tsai"), self.p("cams_final", "aft.tsai")],
                                                "csm", 0.0, 0.08)
            cloud = self.stereo_box("csm1", jcams, images=images, start=0.08, end=0.32, dense=True)
            solved = self.jitter("csm1", "jitter", "gcp", cloud, images, jcams, self.p("ref", "site_ref.tif"),
                                 self.p("ref", "ref.tif"), 0.32, 0.68)
            cloud2 = self.stereo_box("csm2", solved, images=images, start=0.68, end=0.9)
            dems = self.dems("csm2", cloud2, 0.9, 0.95)
            ortho = self.orthophoto("csm2", dems["dem5"], images[0], solved[0], 0.95, 1.0)
        except (asp.ToolError, ChainError) as exc:
            info = {"failed": str(exc)[:600]}
        else:
            info["dems"] = {k: str(v.relative_to(self.w)) for k, v in dems.items()}
            info["ortho"] = str(ortho.relative_to(self.w))
            info["gcp"] = _count_lines(self.p("gcp", "dem.gcp"))
        self.results["distortion"] = info
        return info

    def linescan(self, cams: list[Path], folder: str, start: float, end: float) -> tuple[list[Path], list[Path], dict]:
        """CSM linescan cameras over the columns of the box from optical bar ones, and the turned crops of the scans
        they see (``csm/*_rot.tif``, the same for every set of cameras)."""
        images, out = [], []
        info: dict = {}
        step = (end - start) / 4.0
        for i, key in enumerate(("fwd", "aft")):
            full = self.p(folder, f"{key}_full.json")
            self.tool("cam_gen", ["--camera-type", "linescan", self.p("scans", f"{key}.tif"), "--input-camera", cams[i],
                                  "-o", full], start=start + 2 * i * step, end=start + (2 * i + 1) * step, expect=(full,))
            c0, c1 = self.columns_of_box(key, self.box().expanded(500))
            w, h = self.results["scans"][key]["width"], self.results["scans"][key]["height"]
            crop, whole = self.p("csm", f"{key}_rot.tif"), self.p("csm", f"{key}_whole.vrt")
            if not whole.exists():  # written last
                imaging.rotated_crop(self.p("scans", f"{key}.tif"), crop, c0, c1)
                imaging.sized_vrt(whole, h, w, crop, c0)
            cam = self.p(folder, f"{key}.json")
            self.tool("cam_gen", ["--camera-type", "linescan", whole, "--input-camera", full, "--linescan-crop",
                                  str(c0), str(c1 - c0), "--linescan-crop-margin", "500", "-o", cam],
                      start=start + (2 * i + 1) * step, end=start + (2 * i + 2) * step, expect=(cam,))
            images.append(crop)
            out.append(cam)
            info[f"{key}_columns"] = [c0, c1]
        return images, out, info

    def jitter(self, folder: str, solve: str, gcp: str, cloud: Path, images, cams, site_ref: Path, strip_ref: Path,
               start: float, end: float) -> list[Path]:
        """The pose of every scan line solved (``jitter_solve``) with control from two references: ``site_ref`` for
        the control points, ``strip_ref`` for the heights and the anchor points. Where they have no data (the half of
        the box kept for the check) nothing constrains the cameras. The corrected cameras.

        The heights and the anchors come from the reference of the whole strip, not from the box's: the pose samples
        hold the full width of the scan, and with anchors only around the box their roll is free (DEM errors of 20 m
        at the edges of the box). More matches than the default 10,000 and a tight cut of the initial outliers, as in
        the trial."""
        span = end - start
        dem = self.p(folder, "dem10")
        self.tool("point2dem", ["--tr", "10", "--t_srs", self.crs, "--t_projwin"] + self.box().projwin()
                  + [cloud, "-o", dem], start=start, end=start + span * 0.05, expect=(Path(str(dem) + "-DEM.tif"),))
        points = self.dem_gcp(Path(str(dem) + "-DEM.tif"), images, cams, gcp, site_ref, start + span * 0.05,
                              start + span * 0.4)
        prefix = self.p(solve, "run")
        solved = tuple(Path(f"{prefix}-{Path(c).stem}.adjusted_state.json") for c in cams)
        self.tool("jitter_solve", images + cams + [points, "--match-files-prefix", self.p("csm1", "st", "run-disp"),
                                                   "--max-pairwise-matches", str(JITTER_MATCHES),
                                                   "--num-lines-per-position", str(JITTER_LINES),
                                                   "--num-lines-per-orientation", str(JITTER_LINES),
                                                   "--heights-from-dem", strip_ref,
                                                   "--heights-from-dem-uncertainty", "10",
                                                   "--heights-from-dem-robust-threshold", "0.5",
                                                   "--num-anchor-points", "20000",
                                                   "--anchor-dem", strip_ref,
                                                   "--anchor-dem-uncertainty", "20",
                                                   "--camera-position-uncertainty", "100,100",
                                                   "--gcp-robust-threshold", "3",
                                                   "--max-initial-reprojection-error", str(JITTER_MAX_INITIAL_PX),
                                                   "--num-iterations", "50", "-o", prefix],
                  label=t("Correzione della deformazione del film", "Correction of the film distortion"),
                  start=start + span * 0.4, end=end, expect=solved)
        return list(solved)

    def columns_of_box(self, key: str, box: Box) -> tuple[int, int]:
        """The columns of the scan ``key`` that see the box, from the share of the frame it covers along the scan
        (between the middles of the two short sides), with a generous margin."""
        s = self.scan("forward" if key == "fwd" else "aft")
        w = self.results["scans"][key]["width"]
        import numpy as np
        from pyproj import Transformer

        from .area import _crs

        # along the strip the columns go from the UL-LL side (column 0) to the UR-LR side (last column)
        ul, ur, lr, ll = (np.array(c, float) for c in s.corners)
        start, end = (ul + ll) / 2.0, (ur + lr) / 2.0
        tr = Transformer.from_crs(_crs(box.crs), _crs("EPSG:4326"), always_xy=True)
        xs, ys = tr.transform([box.xmin, box.xmax, box.xmax, box.xmin], [box.ymin, box.ymin, box.ymax, box.ymax])
        ground = np.array([math.cos(math.radians((start[1] + end[1]) / 2.0)), 1.0])  # degrees of the same length
        axis = (end - start) * ground
        fr = [float(np.dot((np.array([x, y]) - start) * ground, axis) / np.dot(axis, axis)) for x, y in zip(xs, ys)]
        # the panoramic scan is not linear in the ground: a generous margin of 4 % of the frame each side
        c0 = max(0, int(math.floor((min(fr) - 0.04) * w)))
        c1 = min(w, int(math.ceil((max(fr) + 0.04) * w)))
        return c0, c1

    def dem_gcp(self, dem: Path, images, cams, folder: str, site_ref: Path, start: float, end: float) -> Path:
        """GCP from the misregistration of the CORONA DEM with the reference (hillshades correlated)."""
        box = self.box()
        span = end - start
        blur = self.p(folder, "corona_blur.tif")
        self.tool("dem_mosaic", ["--dem-blur-sigma", "2", dem, "-o", blur], start=start, end=start + span * 0.1,
                  expect=(blur,))
        ref10 = self.p(folder, "ref10.tif")
        self.tool("gdalwarp", ["-overwrite", "-t_srs", self.crs, "-tr", "10", "10", "-r", "cubicspline", "-te"]
                  + box.projwin() + ["-dstnodata", "-32768", site_ref, ref10], start=start + span * 0.1,
                  end=start + span * 0.2, expect=(ref10,))
        hills = []
        for src in (blur, ref10):
            out = self.p(folder, Path(src).stem + "_hill.tif")
            self.tool("gdaldem", ["hillshade", "-multidirectional", "-compute_edges", src, out], start=start + span * 0.2,
                      end=start + span * 0.3, expect=(out,))
            hills.append(out)
        corr = self.p(folder, "corr", "run")
        self.tool("parallel_stereo", ["--correlator-mode", "--stereo-algorithm", "asp_mgm", "--subpixel-mode", "9",
                                      "--corr-seed-mode", "0", "--corr-search", "-15", "-15", "15", "15",
                                      hills[0], hills[1], corr],
                  label=t("Disparità tra DEM CORONA e riferimento", "Disparity between CORONA and reference DEMs"),
                  start=start + span * 0.3, end=start + span * 0.8, expect=(Path(str(corr) + "-F.tif"),))
        out = self.p(folder, "dem.gcp")
        self.tool("dem2gcp", ["--warped-dem", blur, "--ref-dem", ref10,
                              "--warped-to-ref-disparity", Path(str(corr) + "-F.tif"),
                              "--left-image", images[0], "--right-image", images[1],
                              "--left-camera", cams[0], "--right-camera", cams[1],
                              "--match-file", _match_file(self.p("csm1", "st", "run"), images),
                              "--max-pairwise-matches", "50000", "--max-num-gcp", "20000", "--gcp-sigma", "5",
                              "--output-gcp", out],
                  label="dem2gcp", start=start + span * 0.8, end=end, expect=(out,))
        return out

    # ------------------------------------------------------------------ 10. check
    HALVES = (("west_to_east", "x", 0), ("east_to_west", "x", 1), ("south_to_north", "y", 0), ("north_to_south", "y", 1))

    def step_check(self, progress) -> dict:
        """The hold-out check: the work done with the reference of one half of the box only, measured on the other
        half, four ways. For the panoramic model the alignment of the box is done again; for the corrected one the
        alignment, the control points and ``jitter_solve`` too, the reference of the measured half taken out of all
        of them. The orientation of the whole strip at 1/16 (its alignment, the focal length, the motion of the film)
        is not done again: it saw the reference of the whole strip, both halves with it."""
        corrected = bool(self.config.get("distortion")) and "dems" in (self.results.get("distortion") or {})
        out: dict = {"panoramic": {}}
        if corrected:
            out["corrected"] = {}
        box = self.box()
        for k, (name, axis, first) in enumerate(self.HALVES):
            halves = box.halves(axis)
            fit, chk = halves[first], halves[1 - first]
            a, b = k / 4.0, (k + 1) / 4.0
            mid = a + (b - a) * (0.15 if corrected else 1.0)
            progress(a, t("Verifica su metà riquadro", "Check on half boxes"))
            pre, ref_half, figures = self.aligned_on_half(name, fit, chk, a, mid)
            out["panoramic"][name] = figures
            if corrected and "failed" not in out:
                try:
                    out["corrected"][name] = self.corrected_on_half(name, chk, pre, ref_half, mid, b)
                except (asp.ToolError, ChainError) as exc:  # not proved on ground it has not seen: not delivered
                    out["failed"] = str(exc)[:600]
        for model in ("panoramic", "corrected"):
            if model in out:
                out[model].update(_worst(out[model]))
        self.results["check"] = out
        return out

    def measure(self, dem: Path, box: Box, diff: Path) -> dict:
        d, r, cell = stats.difference(dem, self.p("ref", "site_ref.tif"), diff)
        return stats.rounded(stats.summary(d, r, cell, stats.window_mask(dem, box)))

    def aligned_on_half(self, name: str, fit: Box, chk: Box, start: float, end: float) -> tuple[Path, Path, dict]:
        """The final cloud taken back to before the alignment of the box and aligned on ``fit`` only: the prefix of
        the alignment, the reference of that half, the figures on ``chk``."""
        span = end - start
        ref_half = self.p("holdout", name, "ref.tif")
        self.tool("gdalwarp", ["-overwrite", "-te"] + fit.projwin() + ["-dstnodata", "-32768",
                                                                        self.p("ref", "site_ref.tif"), ref_half],
                  start=start, end=start + span * 0.1, expect=(ref_half,))
        pre = self.p("holdout", name, "run")
        self.tool("pc_align", ["--max-displacement", "1000", "--alignment-method", "point-to-plane",
                               "--initial-transform", self.p("site1", "al", "run-inverse-transform.txt"),
                               "--save-transformed-source-points", ref_half, self.p("site2", "st", "run-PC.tif"),
                               "-o", pre], start=start + span * 0.1, end=start + span * 0.7,
                  expect=(Path(str(pre) + "-trans_source.tif"), Path(str(pre) + "-transform.txt")))
        dem = self.p("holdout", name, "dem10")
        self.tool("point2dem", ["--tr", "10", "--t_srs", self.crs, "--t_projwin"] + self.box().projwin()
                  + [Path(str(pre) + "-trans_source.tif"), "-o", dem], start=start + span * 0.7, end=end,
                  expect=(Path(str(dem) + "-DEM.tif"),))
        return pre, ref_half, self.measure(Path(str(dem) + "-DEM.tif"), chk, self.p("holdout", name, "diff.tif"))

    def corrected_on_half(self, name: str, chk: Box, pre: Path, ref_half: Path, start: float, end: float) -> dict:
        """The correction of the film distortion done as for the product, from the cameras aligned on the other half
        and without the reference of ``chk``; its figures on ``chk``. The images are matched once for all
        (``csm1``: the matches do not depend on the reference), only the triangulation is done again."""
        span = end - start
        base = f"holdout/{name}/"
        aligned = self.apply_transform([self.p("cams_al", "fwd.tsai"), self.p("cams_al", "aft.tsai")],
                                       Path(str(pre) + "-transform.txt"), self.p(base + "cams", "run"), start)
        images, cams, _info = self.linescan(aligned, base + "csm", start, start + span * 0.05)
        strip_ref = _without(self.p("ref", "ref.tif"), chk, self.p(base + "strip_ref.tif"))
        cloud = self.triangulate(base + "tri1", cams, start + span * 0.05, start + span * 0.25)
        solved = self.jitter(base + "tri1", base + "jitter", base + "gcp", cloud, images, cams, ref_half, strip_ref,
                             start + span * 0.25, start + span * 0.75)
        cloud = self.triangulate(base + "tri2", solved, start + span * 0.75, start + span * 0.95)
        dem = self.p(base + "tri2", "dem10")
        self.tool("point2dem", ["--tr", "10", "--t_srs", self.crs, "--t_projwin"] + self.box().projwin()
                  + [cloud, "-o", dem], start=start + span * 0.95, end=end, expect=(Path(str(dem) + "-DEM.tif"),))
        return self.measure(Path(str(dem) + "-DEM.tif"), chk, self.p(base + "diff_corrected.tif"))

    def triangulate(self, folder: str, cams, start: float, end: float) -> Path:
        """The cloud of the stereo ``csm1`` with other cameras: its correlation reused, the triangulation new."""
        st = self.p(folder, "st", "run")
        self.tool("parallel_stereo", ["--stereo-algorithm", "asp_mgm", "--subpixel-mode", "9",
                                      "--prev-run-prefix", self.p("csm1", "st", "run"),
                                      self.p("csm1", "fwd.map.tif"), self.p("csm1", "aft.map.tif"),
                                      cams[0], cams[1], st, self.p("ref", "ref_blur.tif")],
                  label=t("Triangolazione della verifica", "Triangulation of the check"), start=start, end=end,
                  expect=(Path(str(st) + "-PC.tif"),))
        return Path(str(st) + "-PC.tif")

    # ------------------------------------------------------------------ 11. products
    def delivered(self) -> tuple[str, dict]:
        """``(model, decision)``: the corrected model when, on the halves of the box it had not seen, its error (the
        mean over the four of ``hypot(NMAD, bias)`` on stable ground) is smaller than the panoramic one's; else the
        panoramic model."""
        if not self.config.get("distortion"):
            return "panoramic", {"tried": False, "used": False}
        check = self.results.get("check") or {}
        plain, corr = check.get("panoramic") or {}, check.get("corrected") or {}
        failed = (self.results.get("distortion") or {}).get("failed") or check.get("failed")
        a, b = corr.get("error"), plain.get("error")
        used = not failed and a is not None and b is not None and a < b
        decision = {"tried": True, "used": used, "error_with": a, "error_without": b,
                    "nmad_with": corr.get("worst_nmad"), "bias_with": corr.get("worst_bias"),
                    "nmad_without": plain.get("worst_nmad"), "bias_without": plain.get("worst_bias")}
        if failed:
            decision["failed"] = failed
        return ("corrected" if used else "panoramic"), decision

    def step_products(self, progress) -> dict:
        out = self.p("products", "x").parent
        model, decision = self.delivered()
        source = self.results["distortion" if model == "corrected" else "site_final"]
        dems = {k: self.w / v for k, v in source["dems"].items()}
        made = {}
        for i, name in enumerate(("dem5", "dem10")):
            pre = self.p("products", f"{name}_egm")
            self.tool("dem_geoid", ["--geoid", "egm2008", dems[name], "-o", pre], start=0.4 * i, end=0.4 * (i + 1),
                      expect=(Path(str(pre) + "-adj.tif"),))
            target = out / f"corona_{name}.tif"
            shutil.move(str(pre) + "-adj.tif", target)
            made[name] = target
        made["ortho"] = out / "corona_ortho.tif"
        shutil.copy2(self.w / source.get("ortho", "site2/ortho.tif"), made["ortho"])
        made["diff"] = out / "corona_diff.tif"
        fitted = self.measure(dems["dem10"], self.box(), made["diff"])
        info = {"files": {k: v.name for k, v in made.items()}, "fitted": fitted, "model": model,
                "holdout": (self.results.get("check") or {}).get(model) or {},
                "distortion": decision["used"], "distortion_check": decision}
        self.results["products"] = info
        return info

    # ------------------------------------------------------------------ cleaning
    def remove_work(self, keep=("products", "logs", "cams", "cams_al", "cams_final", "run.json")) -> int:
        """Remove the big intermediate files of the work folder (the copies of the scans, the stereo runs), keeping
        the products, the logs and the cameras; the bytes freed."""
        freed = 0
        for child in self.real.iterdir():
            if child.name in keep:
                continue
            if child.is_dir() and not child.is_symlink():
                freed += sum(f.stat().st_size for f in child.rglob("*") if f.is_file() and not f.is_symlink())
                shutil.rmtree(child, ignore_errors=True)
        if not self.done("products"):  # a stopped run cannot go on from files that are gone: from the start
            self.steps = {}
        self.save()
        return freed


# ---------------------------------------------------------------- helpers
def _size(path) -> tuple[int, int]:
    import warnings

    import rasterio
    import rasterio.errors

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(path) as s:
            return s.width, s.height


def _plain(config: dict) -> str:
    """A configuration as text, to compare one with that of ``run.json``."""
    return json.dumps(config, sort_keys=True, default=str)


def _worst(halves: dict) -> dict:
    """The worst NMAD and bias of the four halves and ``error``, the mean of ``hypot(NMAD, bias)``; {} unless all
    four were measured."""
    pairs = [(v.get("stable_nmad"), v.get("stable_median")) for v in halves.values()]
    if len(pairs) < 4 or any(a is None or b is None for a, b in pairs):
        return {}
    return {"worst_nmad": max(a for a, _b in pairs), "worst_bias": max(abs(b) for _a, b in pairs),
            "error": round(sum(math.hypot(a, b) for a, b in pairs) / len(pairs), 2)}


def _without(dem: Path, box: Box, out: Path) -> Path:
    """A copy of a DEM (in the system of ``box``) with no data inside the box."""
    import rasterio

    with rasterio.open(dem) as src:
        a, profile = src.read(1), src.profile
        nodata = src.nodata if src.nodata is not None else -32768.0
    a[stats.window_mask(dem, box)] = nodata
    profile.update(nodata=nodata)
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(a, 1)
    return out


def _camera_height_km(tsai: Path) -> float | None:
    try:
        x, y, z = camera.numbers(tsai, "iC")
    except (KeyError, ValueError):
        return None
    r = math.sqrt(x * x + y * y + z * z)
    lat = math.asin(z / r) if r else 0.0
    a, b = 6378137.0, 6356752.314245
    earth = math.sqrt(((a * a * math.cos(lat)) ** 2 + (b * b * math.sin(lat)) ** 2) /
                      ((a * math.cos(lat)) ** 2 + (b * math.sin(lat)) ** 2))
    return round((r - earth) / 1000.0, 1)


def _transform_info(path: Path) -> dict:
    """The translation (north, east, down and its length, m) and the rotation (degrees) of a ``pc_align`` transform,
    from the log ``pc_align`` writes beside it."""
    import re

    out: dict = {}
    logs = sorted(Path(path).parent.glob(Path(path).name.replace("-transform.txt", "") + "-log-pc_align-*.txt"))
    if not logs:
        return out
    text = logs[-1].read_text(errors="replace")

    def vec(label):
        m = re.search(re.escape(label) + r".*?Vector3\(([^)]*)\)", text)
        return [float(x) for x in m.group(1).split(",")] if m else None

    ned = vec("Translation vector (North-East-Down, meters)")
    if ned:
        out["shift_ned_m"] = [round(v, 1) for v in ned]
    m = re.search(r"Translation vector magnitude \(meters\):\s*([-0-9.eE+]+)", text)
    if m:
        out["shift_m"] = round(float(m.group(1)), 1)
    m = re.search(r"Axis of rotation and angle \(degrees\):\s*Vector3\([^)]*\)\s*([-0-9.eE+]+)", text)
    if m:
        angle = float(m.group(1)) % 360.0
        out["rotation_deg"] = round(min(angle, 360.0 - angle), 4)
    for tag, label in (("before", "Input: error percentile of smallest errors (meters)"),
                       ("after", "Output: error percentile of smallest errors (meters)")):
        m = re.search(re.escape(label) + r":.*?50%:\s*([-0-9.eE+]+)", text)
        if m:
            out[f"median_error_{tag}_m"] = round(float(m.group(1)), 2)
    return out


def _quick_nmad(dem: Path, ref: Path) -> dict:
    """NMAD and median of a DEM minus the reference on its grid, before any alignment (a diagnosis)."""
    import numpy as np

    try:
        c, _tr, cell = stats.read(dem)
        r = stats.read_on_grid(ref, dem)
    except Exception:  # noqa: BLE001
        return {}
    d = c - r
    v = d[np.isfinite(d)]
    if v.size == 0:
        return {}
    return {"before_median_m": round(float(np.median(v)), 2), "before_nmad_m": round(stats.nmad(v), 2)}


def _ba_report(prefix: Path) -> dict:
    """The median convergence angle and the reprojection errors of a bundle adjustment, from its report files."""
    import numpy as np

    out: dict = {}
    conv = Path(f"{prefix}-convergence_angles.txt")
    if conv.exists():
        for line in conv.read_text().splitlines():
            parts = line.split()
            if len(parts) >= 6 and not line.startswith("#"):
                try:
                    out["convergence_deg"] = round(float(parts[3]), 1)  # left right 25% 50% 75% num
                    out["matches"] = int(float(parts[-1]))
                except ValueError:
                    pass
    for name in ("final_residuals_stats.txt",):
        f = Path(f"{prefix}-{name}")
        if f.exists():
            meds = []
            for line in f.read_text().splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 4 and not line.startswith("#"):
                    try:
                        meds.append(float(parts[2]))
                    except ValueError:
                        pass
            if meds:
                out["median_reprojection_px"] = round(float(np.median(meds)), 2)
    return out


def _match_file(prefix: Path, images) -> Path:
    """The dense match file parallel_stereo writes from the disparity (``<prefix>-disp-<left>__<right>.match``)."""
    a, b = (Path(i).stem for i in images)
    return Path(f"{prefix}-disp-{a}__{b}.match")


def _count_lines(path: Path) -> int:
    try:
        return sum(1 for line in Path(path).read_text().splitlines() if line.strip() and not line.startswith("#"))
    except OSError:
        return 0
