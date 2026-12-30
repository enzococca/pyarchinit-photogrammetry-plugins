"""The EM project of a survey (the folder Blender and EMtools use) as the ZIP Heriverse imports.

The folder holds the matrix (``EM/<site>.em.json``), a GLB per unit proxy and one of the survey, listed in
``ppg_scene.json`` (the plugin *Blender and EMtools* writes it, without Blender). Heriverse wants
``project.json`` (the graphs in the form of s3dgraphy's JSON export 1.5) with ``proxies/`` and ``models/``:
each unit linked to a *semantic shape* showing its proxy, the survey a *representation model* of every epoch.

The scene is published online, so nothing that says where the site is or who dug it goes in: no geographic
position, no authors, no paths of this computer, no metadata inside the GLB files.
"""
from __future__ import annotations

import json
import os
import struct
import zipfile
from pathlib import Path

LICENCE = "CC-BY-NC-ND"
UNIT_TYPES = ("US", "USVs", "SF", "USVn", "USD", "VSF", "serSU", "serUSVn", "serUSVs", "TSU", "SE", "unknown")
BUCKETS = {"EpochNode": "epochs", "ActivityNodeGroup": "groups", "TimeBranchNodeGroup": "groups",
           "ParadataNodeGroup": "groups", "property": "properties", "document": "documents",
           "extractor": "extractors", "combiner": "combiners", "link": "links", "license": "licenses",
           "embargo": "embargoes"}  # not geo_position nor author: they stay here
NOT_STUDIES = ("shelf", "corpus")


class HeriverseError(ValueError):
    pass


def _load(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HeriverseError(f"manca {path.name} / {path.name} is missing") from None
    except (OSError, ValueError) as error:
        raise HeriverseError(f"{path.name}: {error}") from None
    if not isinstance(doc, dict):
        raise HeriverseError(f"{path.name}: non e' un oggetto JSON / not a JSON object")
    return doc


def find_emjson(root: Path) -> Path:
    found = sorted(p for p in (root / "EM").glob("*.em.json") if not p.name.endswith(".recon.em.json"))
    if len(found) != 1:
        raise HeriverseError(f"in EM/ ci sono {len(found)} em.json: indicalo / {len(found)} em.json in EM/: say which")
    return found[0]


def _graphs(doc: dict) -> dict[str, dict]:
    if isinstance(doc.get("doc"), dict):
        doc = doc["doc"]
    graphs = doc.get("graphs")
    if not isinstance(graphs, dict):
        single = doc.get("graph")
        graphs = {str(single.get("graph_id") or "graph"): single} if isinstance(single, dict) else {}
    graphs = {str(k): g for k, g in graphs.items()
              if isinstance(g, dict) and (g.get("data") or {}).get("em_collection") not in NOT_STUDIES}
    if not graphs:
        raise HeriverseError("l'em.json non ha grafi / the em.json has no graphs")
    return graphs


def _web(value) -> bool:
    return str(value).lower().startswith(("http://", "https://"))


def _public(data) -> dict:
    """The data of a node without addresses that are paths of this computer."""
    return {k: v for k, v in (data or {}).items() if k not in ("url", "path", "filepath") or _web(v)}


def strip_glb(data: bytes) -> bytes:
    """A GLB without the ``extras`` of its JSON (the program writes there the reference system and the shift)."""
    if data[:4] != b"glTF" or data[16:20] != b"JSON":
        raise HeriverseError("un file GLB non e' valido / a GLB file is not valid")
    size = struct.unpack_from("<I", data, 12)[0]

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k != "extras"}
        return [clean(v) for v in value] if isinstance(value, list) else value

    body = json.dumps(clean(json.loads(data[20:20 + size])), separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    rest = data[20 + size:]
    return (struct.pack("<III", 0x46546C67, 2, 20 + len(body) + len(rest))
            + struct.pack("<II", len(body), 0x4E4F534A) + body + rest)


def _graph(graph_id: str, g: dict, proxies: dict[str, str], models: list[tuple[str, str]], licence: str,
           report: dict) -> dict:
    nodes = {"stratigraphic": {}, "semantic_shapes": {}, "representation_models": {}, "links": {}}
    kept = {}
    for n in g.get("nodes") or []:
        if not isinstance(n, dict) or n.get("id") is None:
            continue
        nid, kind = str(n["id"]), n.get("node_type")
        entry = {"type": kind, "name": n.get("name") or nid, "description": n.get("description") or "",
                 "data": _public(n.get("data"))}
        if kind in UNIT_TYPES:
            nodes["stratigraphic"].setdefault(kind, {})[nid] = entry
        elif kind in BUCKETS:
            nodes.setdefault(BUCKETS[kind], {})[nid] = entry
        else:
            continue
        kept[nid] = entry
    edges: dict[str, list] = {}

    def link(kind: str, source: str, target: str, edge_id: str | None = None) -> None:
        edges.setdefault(kind, []).append({"id": edge_id or f"{source}_{kind}_{target}", "from": source,
                                           "to": target})

    for e in g.get("edges") or []:
        if isinstance(e, dict) and str(e.get("source")) in kept and str(e.get("target")) in kept:
            link(str(e.get("edge_type")), str(e["source"]), str(e["target"]), e.get("id"))

    def show(source: str, edge_kind: str, bucket: str, nid: str, kind: str, name: str, url: str) -> None:
        nodes[bucket][nid] = {"type": kind, "name": name, "description": "",
                              "data": {"url": url} if kind == "semantic_shape" else {}}
        nodes["links"][f"{nid}_link"] = {"type": "link", "name": name, "description": "",
                                         "data": {"url": url, "url_type": "3d_model"}}
        link(edge_kind, source, nid)
        link("has_linked_resource", nid, f"{nid}_link")

    dated = {e["from"] for e in edges.get("has_first_epoch", [])}
    for by_id in nodes["stratigraphic"].values():
        for nid, unit in by_id.items():
            if nid not in proxies:
                report["without_proxy"].append(unit["name"])
                continue
            show(nid, "has_semantic_shape", "semantic_shapes", f"{nid}_shape", "semantic_shape", unit["name"],
                 proxies[nid])
            report["proxies"] += 1
            if nid not in dated:
                report["without_epoch"].append(unit["name"])
    epochs = nodes.get("epochs", {})
    report["undated_epochs"] += [e["name"] for e in epochs.values()
                                 if e["data"].get("start_time") is None or e["data"].get("end_time") is None]
    for k, (name, url) in enumerate(models):
        for epoch, data in epochs.items():  # one model each: Heriverse dates a model by its epoch
            show(epoch, "has_representation_model", "representation_models", f"{graph_id}_rm_{k}_{epoch}",
                 "representation_model", f"{name} ({data['name']})", url)
    return {"name": g.get("name") or graph_id, "description": g.get("description") or "",
            "defaults": {"license": licence, "authors": [], "embargo_until": None, "panorama": ""},
            "nodes": nodes, "edges": edges}


def package(root: str | Path, out: str | Path, emjson: str | Path | None = None, licence: str = LICENCE,
            progress=None) -> dict:
    """Write to ``out`` the Heriverse ZIP of the EM project ``root``. Returns the report: ``proxies`` and
    ``survey`` (how many went in), ``without_proxy``, ``without_epoch`` (in the scene, never shown),
    ``not_in_matrix`` (proxies left out), ``missing`` (files of the manifest not there), ``undated_epochs``
    (without start and end year: Heriverse shows no survey in them)."""
    root, out = Path(root), Path(out)
    progress = progress or (lambda *a: None)
    manifest = _load(root / "ppg_scene.json")
    graphs = _graphs(_load(Path(emjson) if emjson else find_emjson(root)))
    if not any(n.get("node_type") == "EpochNode" for g in graphs.values() for n in g.get("nodes") or []):
        raise HeriverseError("l'em.json non ha epoche: Heriverse non mostrerebbe nulla (dai un periodo alle US) / "
                             "the em.json has no epochs: Heriverse would show nothing")
    report = {"proxies": 0, "survey": 0, "without_proxy": [], "without_epoch": [], "not_in_matrix": [],
              "missing": [], "undated_epochs": []}
    files: dict[str, Path] = {}
    proxies: dict[str, str] = {}
    models: list[tuple[str, str]] = []
    units = {str(n.get("id")) for g in graphs.values() for n in g.get("nodes") or []
             if n.get("node_type") in UNIT_TYPES}
    for obj in manifest.get("objects") or []:
        kind, name, source = obj.get("kind"), str(obj.get("name")), root / str(obj.get("file"))
        if kind not in ("proxy", "survey"):
            continue
        if kind == "proxy" and str(obj.get("node_id")) not in units:
            report["not_in_matrix"].append(name)
            continue
        if not source.is_file():
            report["missing"].append(name)
            continue
        arcname = f"{'proxies' if kind == 'proxy' else 'models'}/{source.name}"
        files[arcname] = source
        if kind == "proxy":
            proxies[str(obj["node_id"])] = arcname
        else:
            models.append((name, arcname))
    if not files:
        raise HeriverseError("nessun modello da mettere nello ZIP / no model to put in the ZIP")
    # the survey is shown once, with the epochs of the first graph
    doc = {"version": "1.5", "graphs": {gid: _graph(gid, g, proxies, models if k == 0 else [], licence, report)
                                        for k, (gid, g) in enumerate(graphs.items())}}
    report["survey"] = len(models)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("project.json", json.dumps(doc, ensure_ascii=False, indent=2))
            for k, (arcname, source) in enumerate(sorted(files.items())):
                progress(k / len(files), arcname)
                z.writestr(arcname, strip_glb(source.read_bytes()))
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    progress(1.0, out.name)
    return report
