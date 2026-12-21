"""The runs of a chunk and their products in the project.

A run is one fore/aft pair over one box: its record in ``chunk.meta["corona"]["runs"]`` (the scans, the box, the
reference, what was measured) and its folder ``<chunk data>/corona/<run>/`` with ``products/`` (orthophoto, DEMs,
difference, a ``README.txt`` with the accuracy) and, by default, ``work/`` (the copies of the scans and the stereo
runs, several GB: removable once the products are made). The work can go elsewhere (``work_root``, for a project on
a small disk): the products are always copied into the chunk's folder, the register of the layers wants them there.

Each product goes into the register of the layers (program 2.2.0, ``corona:<run>_<kind>``) with its legend and the
note: CORONA, mission, date, panoramic model, the NMAD measured on stable ground in the box and on the half not used
for the alignment, valid only near the box. The figures are those measured; none is ever rounded down.
"""
from __future__ import annotations

import logging
import re
import shutil
import uuid
from pathlib import Path

from . import refdem, scans
from .texts import product_name, t

log = logging.getLogger(__name__)
OWNER = "corona"
META = "corona"
KINDS = ("ortho", "dem5", "dem10", "diff")
_ID = re.compile(r"run-\d+$")
MARK = "corona-run.txt"  # in every work folder the plugin makes: only a folder with it is ever deleted
DIFF_RANGE = 10.0  # metres: the ends of the legend of the difference


def _meta(chunk) -> dict:
    return chunk.meta.setdefault(META, {"runs": []})


def runs(chunk) -> list[dict]:
    return list((chunk.meta.get(META) or {}).get("runs") or []) if chunk is not None else []


def get_run(chunk, run_id: str) -> dict | None:
    return next((r for r in runs(chunk) if r.get("id") == run_id), None)


def new_id(chunk) -> str:
    """An id never given before in the chunk: not that of a run removed, nor of a folder left on the disk by a
    session that was not saved (its results would be taken for those of the new run)."""
    meta = _meta(chunk)
    k = max([int(meta.get("last") or 0)] + [int(r["id"].rsplit("-", 1)[-1]) for r in runs(chunk) if _ID.match(str(r.get("id")))])
    k += 1
    while run_dir(chunk, f"run-{k}").exists():
        k += 1
    meta["last"] = k
    return f"run-{k}"


def run_dir(chunk, run_id: str) -> Path:
    return Path(chunk.data_dir) / "corona" / run_id


def work_dir(chunk, run_id: str, work_root=None) -> Path:
    """Where the work of a new run goes: ``<run folder>/work``, or a folder of its own in ``work_root``,
    ``<project>-chunk<key>-<run>-<random>``. Absolute."""
    if work_root:
        doc = getattr(chunk, "document", None)
        stem = Path(doc.path).stem if doc is not None and doc.path else "project"
        root = Path(work_root).expanduser().resolve()
        return root / f"{stem}-chunk{chunk.key}-{run_id}-{uuid.uuid4().hex[:8]}"
    return run_dir(chunk, run_id) / "work"


def make_work(chunk, record: dict) -> Path:
    """The work folder of a new run, made and marked as the plugin's; it must be new or empty."""
    work = work_of(chunk, record)
    if work.exists() and any(work.iterdir()):
        raise FileExistsError(t(f"La cartella di lavoro esiste già: {work}", f"The work folder is there already: {work}"))
    work.mkdir(parents=True, exist_ok=True)
    (work / MARK).write_text(str(record["uid"]))
    return work


def work_of(chunk, record: dict) -> Path:
    """The work folder recorded for a run (relative to the chunk's folder when inside it: a project can move)."""
    work = Path(record["work"])
    return work if work.is_absolute() else Path(chunk.data_dir) / work


def is_ours(chunk, record: dict) -> bool:
    """Whether the work folder of a run is there and is the one the plugin made for it."""
    try:
        return bool(record.get("uid")) and (work_of(chunk, record) / MARK).read_text().strip() == record["uid"]
    except (OSError, KeyError, TypeError):
        return False


def label_of(pair_or_scans, date: str | None = None) -> str:
    """``DS1117 KH-4B 1967-05-20``, or ``DS1117 KH-4B`` without a date (the same in every language)."""
    fwd = pair_or_scans[0]
    mission = f"DS{fwd.name.mission:04d}" if fwd.name else fwd.label
    system = fwd.system or "CORONA"
    return f"{mission} {system} {date}" if date else f"{mission} {system}"


def record_for(chunk, run_id: str, config: dict, forward: scans.Scan, aft: scans.Scan, work: Path) -> dict:
    """The record of a new run (before it is processed)."""
    date = config.get("date") or forward.date or aft.date
    try:
        work = Path(work).relative_to(Path(chunk.data_dir))
    except ValueError:  # elsewhere: absolute
        work = Path(work).resolve()
    return {"id": run_id, "uid": uuid.uuid4().hex, "label": label_of([forward, aft], date), "status": "new",
            "forward": forward.summary(), "aft": aft.summary(), "mission": forward.name.mission if forward.name else None,
            "system": forward.system, "date": date, "box": config["box"], "reference": config["reference"],
            "distortion": bool(config.get("distortion")), "work": work.as_posix(), "config": dict(config), "products": {}, "results": {}}


def add_run(chunk, record: dict) -> dict:
    meta = _meta(chunk)
    meta["runs"] = [r for r in meta.get("runs") or [] if r.get("id") != record["id"]] + [record]
    return record


def _fmt(v) -> str:
    return "?" if v is None else f"{v:.1f}"


def accuracy(results: dict) -> dict:
    """The figures to state: fitted NMAD and median on stable ground, the worst hold-out NMAD and bias."""
    p = results.get("products") or {}
    fitted = p.get("fitted") or {}
    hold = p.get("holdout") or {}
    return {"fitted_nmad": fitted.get("stable_nmad"), "fitted_median": fitted.get("stable_median"),
            "coverage": fitted.get("coverage"), "holdout_nmad": hold.get("worst_nmad"),
            "holdout_bias": hold.get("worst_bias"), "distortion": bool(p.get("distortion"))}


def note(record: dict, lang: str = "en") -> str:
    """The note of every product of a run, in one language."""
    a = accuracy(record.get("results") or {})
    d = ((record.get("results") or {}).get("products") or {}).get("distortion_check") or {}
    ref = record.get("reference") or {}
    ref_name = "Copernicus GLO-30" if ref.get("kind", "copernicus") == "copernicus" else (
        "il DEM dato" if lang == "it" else "the DEM given")
    b = record["box"]
    side = f"{(b['xmax'] - b['xmin']) / 1000.0:.1f} x {(b['ymax'] - b['ymin']) / 1000.0:.1f}"
    head = f"CORONA {record.get('label', '')}"
    if not record.get("date"):
        head += ", data sconosciuta" if lang == "it" else ", date unknown"
    if lang == "it":
        text = (f"{head}, modello panoramico (ottica a barra di ASP, sperimentale per il KH-4B). Accuratezza in quota: "
                f"NMAD {_fmt(a['fitted_nmad'])} m sul terreno stabile (pendenza < 5°) nel riquadro di {side} km "
                f"allineato a {ref_name}")
        if a["holdout_nmad"] is not None:
            text += (f"; {_fmt(a['holdout_nmad'])} m, con uno scarto medio fino a {_fmt(a['holdout_bias'])} m, sulla "
                     "metà del riquadro tenuta fuori dal controllo (la peggiore di quattro prove; l'orientamento della "
                     "striscia intera ha usato il riferimento di entrambe le metà)")
        if a["distortion"]:
            text += (f"; deformazione del film corretta col DEM di riferimento (senza: {_fmt(d.get('nmad_without'))} m, "
                     f"scarto fino a {_fmt(d.get('bias_without'))} m, sulla metà di verifica)")
        elif d.get("failed"):
            text += "; la correzione della deformazione del film non è riuscita"
        elif d.get("tried"):
            text += (f"; la correzione della deformazione del film non migliorava la metà di verifica (NMAD "
                     f"{_fmt(d.get('nmad_with'))} m, scarto fino a {_fmt(d.get('bias_with'))} m) e non è stata tenuta")
        text += (". Vale solo vicino al riquadro allineato: lontano (oltre pochi km) gli errori arrivano a 15 m e oltre. "
                 "Le differenze col DEM moderno comprendono anche i cambiamenti reali e gli errori del riferimento.")
    else:
        text = (f"{head}, panoramic model (ASP optical bar, experimental for KH-4B). Height accuracy: NMAD "
                f"{_fmt(a['fitted_nmad'])} m on stable ground (slope < 5°) in the {side} km box aligned to {ref_name}")
        if a["holdout_nmad"] is not None:
            text += (f"; {_fmt(a['holdout_nmad'])} m, with a bias up to {_fmt(a['holdout_bias'])} m, on the half of the "
                     "box left out of the control (the worst of four trials; the orientation of the whole strip used "
                     "the reference of both halves)")
        if a["distortion"]:
            text += (f"; film distortion corrected with the reference DEM (without: {_fmt(d.get('nmad_without'))} m, bias "
                     f"up to {_fmt(d.get('bias_without'))} m, on the check half)")
        elif d.get("failed"):
            text += "; the correction of the film distortion failed"
        elif d.get("tried"):
            text += (f"; the correction of the film distortion did not improve the check half (NMAD "
                     f"{_fmt(d.get('nmad_with'))} m, bias up to {_fmt(d.get('bias_with'))} m) and was not kept")
        text += (". Holds only near the aligned box: far from it (beyond a few km) errors reach 15 m and more. The "
                 "differences from the modern DEM also hold real change and the errors of the reference.")
    return text


def _legend(kind: str, path: Path) -> tuple[dict, str, str]:
    """``(legend, record kind, units)`` of a product."""
    if kind == "diff":
        return {"ramp": "diverging", "min": -DIFF_RANGE, "max": DIFF_RANGE, "symmetric": True}, "continuous", "m"
    if kind == "ortho":
        return {"ramp": "greys"}, "continuous", ""
    return {"ramp": "terrain"}, "continuous", "m"


def publish(chunk, record: dict) -> int:
    """The products of a run in the register of the layers; how many went (0 with a program without it)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return 0
    if not hasattr(layers, "publish"):
        return 0
    same_crs = _heights_fit(getattr(chunk, "crs", None), record.get("box", {}).get("crs"))
    n = 0
    for kind, rel in (record.get("products") or {}).items():
        path = Path(chunk.data_dir) / rel
        legend, rkind, units = _legend(kind, path)
        rec = {"id": f"{OWNER}:{record['id']}_{kind}", "owner": OWNER,
               "name": {"it": f"{product_name_in(kind, 'it')} {record['label']}",
                        "en": f"{product_name_in(kind, 'en')} {record['label']}"},
               "path": rel, "band": 1, "kind": rkind, "legend": legend, "units": units,
               "heights": bool(kind in ("dem5", "dem10") and same_crs), "role": "context",
               "note": {"it": note(record, "it"), "en": note(record, "en")},
               "site": {"publish": False}}
        if record.get("date"):
            rec["date"] = record["date"]
        try:
            layers.publish(chunk, rec, owner=OWNER)
            n += 1
        except Exception as exc:  # noqa: BLE001 - the product is kept all the same
            log.warning("corona: %s not in the register of the layers: %s", rec["id"], exc)
    return n


def _heights_fit(chunk_crs, crs) -> bool:
    """Whether the DEMs (in ``crs``, EGM2008 heights) can stand for the heights of the chunk: the same horizontal
    system and, when the chunk's names a vertical one, EGM2008."""
    from .area import _crs, horizontal_code

    code = horizontal_code(chunk_crs) if chunk_crs else None
    if code is None or code != str(crs):
        return False
    vertical = [c for c in _crs(chunk_crs).sub_crs_list if c.is_vertical]
    return all(c.to_epsg() == 3855 for c in vertical)


def withdraw(chunk, run_id: str) -> None:
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return
    for kind in KINDS:
        try:
            layers.withdraw(chunk, f"{OWNER}:{run_id}_{kind}")
        except Exception:  # noqa: BLE001
            pass


def product_name_in(kind: str, lang: str) -> str:
    from .texts import PRODUCTS

    it, en = PRODUCTS.get(kind, (kind, kind))
    return it if lang == "it" else en


def commit(chunk, record: dict, results: dict, products_dir: Path, steps: dict | None = None) -> dict:
    """A run processed: its products copied into the chunk's folder when the work was elsewhere, tagged with the
    note, written in the record and published in the register. In the window's thread (it changes the project)."""
    import rasterio

    target = run_dir(chunk, record["id"]) / "products"
    target.mkdir(parents=True, exist_ok=True)
    files = (results.get("products") or {}).get("files") or {}
    rels = {}
    record["results"] = results
    record["status"] = "done"
    record["seconds"] = round(sum((s or {}).get("seconds", 0) for s in (steps or {}).values()), 1)
    for kind, name in files.items():
        src = Path(products_dir) / name
        dst = target / name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        try:
            with rasterio.open(dst, "r+") as d:
                d.update_tags(TIFFTAG_IMAGEDESCRIPTION=note(record, "en"), CORONA_NOTE=note(record, "en"),
                              COPERNICUS=refdem.NOTICE if (record.get("reference") or {}).get("kind", "copernicus")
                              == "copernicus" else "")
        except Exception as exc:  # noqa: BLE001 - the note is in the README and the register all the same
            log.warning("corona: no tags in %s: %s", dst.name, exc)
        rels[kind] = dst.relative_to(Path(chunk.data_dir)).as_posix()
    record["products"] = rels
    (target / "README.txt").write_text(readme(record))
    add_run(chunk, record)
    publish(chunk, record)
    return record


def readme(record: dict) -> str:
    a = accuracy(record.get("results") or {})
    lines = [f"CORONA {record.get('label', '')}", "", note(record, "en"), "", note(record, "it"), "",
             "Files: " + ", ".join(Path(p).name for p in (record.get("products") or {}).values()),
             "Heights: metres above the EGM2008 geoid (WGS84 horizontal datum); the difference is CORONA minus the "
             "reference.",
             f"Figures (m): fitted NMAD {a['fitted_nmad']}, fitted median {a['fitted_median']}, hold-out NMAD "
             f"{a['holdout_nmad']}, hold-out bias {a['holdout_bias']}, coverage {a['coverage']}.",
             "Made with NASA Ames Stereo Pipeline (Apache-2.0): Beyer, Alexandrov, McMichael (2018), Earth and Space "
             "Science 5, 537-548, doi:10.1029/2018EA000409."]
    if (record.get("reference") or {}).get("kind", "copernicus") == "copernicus":
        lines.append(refdem.NOTICE)
    return "\n".join(lines) + "\n"


def remove_run(chunk, run_id: str, files: bool = True) -> bool:
    record = get_run(chunk, run_id)
    if record is None:
        return False
    withdraw(chunk, run_id)
    meta = _meta(chunk)
    meta["runs"] = [r for r in meta.get("runs") or [] if r.get("id") != run_id]
    if files:
        if is_ours(chunk, record):  # the folder recorded, and only when the plugin made it for this run
            shutil.rmtree(work_of(chunk, record), ignore_errors=True)
        if _ID.match(run_id):
            shutil.rmtree(run_dir(chunk, run_id), ignore_errors=True)
    return True


def product_path(chunk, record: dict, kind: str) -> Path | None:
    rel = (record.get("products") or {}).get(kind)
    return Path(chunk.data_dir) / rel if rel else None


def summary_line(record: dict) -> str:
    a = accuracy(record.get("results") or {})
    if record.get("status") != "done":
        return t(f"{record.get('label', '')}: non finita, da riprendere", f"{record.get('label', '')}: not finished, to resume")
    text = t(f"NMAD {_fmt(a['fitted_nmad'])} m nel riquadro", f"NMAD {_fmt(a['fitted_nmad'])} m in the box")
    if a["holdout_nmad"] is not None:
        text += t(f", {_fmt(a['holdout_nmad'])} m (scarto fino a {_fmt(a['holdout_bias'])} m) sulla metà di verifica",
                  f", {_fmt(a['holdout_nmad'])} m (bias up to {_fmt(a['holdout_bias'])} m) on the check half")
    return f"{record.get('label', '')}: {text}"


def product_label(kind: str) -> str:
    return product_name(kind)
