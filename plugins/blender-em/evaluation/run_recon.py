"""Asks a model the reconstructions of ``recon_requests.json`` and scores what it builds.

Every request starts from the same small trench, made here, in a Blender of its own with a window, through the tools the assistant of
the program gives the model. A JSON for each model is written after every request: run again, it asks only what is not in it yet
(or what failed for the service or for Blender, not for the model). With ``--control`` the trench and the requests are those of
``recon_control.json``: the tools were improved on the first trench, and one that only suits that fails here. The control is not wholly
apart: two messages of the tools were mended after a failure seen on it (see ``about`` in it). ::

    export PPG_TEST_BLENDER=/path/to/blender PPG_TEST_BMCP=/path/to/rust-blender-mcp     # the program, with its bridge beside it
    PCSS_API_KEY=... python evaluation/run_recon.py --provider pcss --model Qwen4-35B-A3B --times 3
    ANTHROPIC_API_KEY=... python evaluation/run_recon.py --provider claude --model claude-opus-5-5
    python evaluation/run_recon.py --provider local --base-url http://localhost:1234/v1 --model qwen4

The key is read from the environment, never from the keyring or from the command line, and is not written. Blender and the server get
neither it nor any other key, token or address of a service in the environment.
Blender and the server see a home and a user folder of their own, in the folder of the work. Needs the program with the tools of plugins
(``PYTHONPATH`` with its ``src`` and this plugin)."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "tests", HERE.parent):  # the scorer; the Blender of the tests; the plugin
    if str(folder) not in sys.path:
        sys.path.append(str(folder))

import recon_score  # noqa: E402

ORIGIN = (300000.0, 4500000.0, 100.0)  # of the trench, in the CRS of its chunk: made up
KEYS = {"claude": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "pcss": "PCSS_API_KEY", "local": None}
OWNER = "blender-em"
_PRIVATE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS|BASE_URL)$")  # of the variables not for Blender and the server
_PATH = re.compile(r"(?:/(?:Users|home|private|var|tmp|Volumes|root)/|[A-Za-z]:[\\/]+)[^\s\"'»”,;)]*")


# -- the trench ------------------------------------------------------------------------------------

def ground(x, y):
    """The height of the ground of the trench: level at the base of the walls, a mound where US 5 is."""
    return 0.7 * np.exp(-((np.asarray(x) - 11.7) ** 2 + (np.asarray(y) - 7.2) ** 2) / 6.0)


def prism(polygon, low: float, high: float) -> tuple[np.ndarray, np.ndarray]:
    """``polygon`` as a solid between two heights."""
    import shapely

    ring = np.asarray(shapely.geometry.polygon.orient(polygon).exterior.coords)[:-1, :2]
    n, index = len(ring), {tuple(p): k for k, p in enumerate(ring)}
    caps = np.array([[index[tuple(p)] for p in np.asarray(t.exterior.coords)[:3, :2]] for t in shapely.constrained_delaunay_triangles(polygon).geoms])
    a, b, c = (ring[caps[:, k]] for k in range(3))
    turned = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]) < 0
    caps[turned] = caps[turned][:, ::-1]
    k, after = np.arange(n), np.roll(np.arange(n), -1)
    sides = np.concatenate([np.column_stack([k, after, after + n]), np.column_stack([k, after + n, k + n])])
    return np.concatenate([np.column_stack([ring, np.full(n, z)]) for z in (low, high)]), np.concatenate([caps[:, ::-1], caps + n, sides])


class Trench:
    """The project of the requests in ``folder``: proxies, survey and em.json, exported for Blender."""

    def __init__(self, folder: Path, about: dict):
        import pyarchinit_photogrammetry as ppg
        from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

        from ppg_blender_em import emjson, inbox, scene

        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.doc = ppg.Document()
        self.chunk = chunk = self.doc.add_chunk()
        self.doc.chunk, chunk.label, chunk.crs = chunk, "Trincea", "EPSG:32633"
        self.doc.save(folder / "trincea.ppg")
        dem = self._survey(about["extent"])
        entries = []
        for unit in about["units"]:
            v, f = self._proxy(unit, dem)
            path = chunk.data_dir / "proxies" / f"1.{unit['type']}{unit['us']}.ply"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_mesh_ply(path, v, f, double=True)
            m = inbox.measure(v - ORIGIN, f)
            entries.append({"name": unit["type"] + unit["us"], "us": unit["us"], "area": "1", "tipo": unit["type"], "sito": "Trincea",
                            "file": str(path.relative_to(chunk.data_dir)), "volume_m3": m["volume_m3"], "area_m2": m["area_m2"],
                            **{k: [z + ORIGIN[2] for z in m[k]] for k in ("z_top", "z_bottom")}, "base": "thickness"})
        chunk.meta["proxies"] = entries
        self.doc.save()
        self.path = folder / "Trincea" / "EM" / "Trincea.em.json"
        self._matrix(about)
        self.matrix = emjson.load(self.path)
        self.folders = scene.project_folders(emjson=self.path)
        report = scene.export_project(chunk, self.folders, self.matrix)
        self.manifest, self.shift = report["manifest"], report["shift"]

    def _survey(self, extent, step: float = 0.1) -> Path:
        """The DEM and the model of the ground."""
        import rasterio
        from pyarchinit_photogrammetry.io.mesh_ply import MeshData, write_mesh
        from rasterio.transform import from_origin

        x0, y0, x1, y1 = extent
        nx, ny, fine = round((x1 - x0) / step) + 1, round((y1 - y0) / step) + 1, step / 2
        dem = self.chunk.data_dir / "dem.tif"
        x, y = np.meshgrid(np.arange(x0 + fine / 2, x1, fine), np.arange(y1 - fine / 2, y0, -fine))
        with rasterio.open(dem, "w", driver="GTiff", width=x.shape[1], height=x.shape[0], count=1, dtype="float32", crs=self.chunk.crs,
                           transform=from_origin(ORIGIN[0] + x0, ORIGIN[1] + y1, fine, fine), nodata=-9999) as out:
            out.write((ground(x, y) + ORIGIN[2]).astype(np.float32), 1)
        self.chunk._set_product("dem", dem)
        x, y = (k.ravel() for k in np.meshgrid(np.linspace(x0, x1, nx), np.linspace(y0, y1, ny)))
        i = np.arange(nx * ny).reshape(ny, nx)
        a, b, c, d = (k.ravel() for k in (i[:-1, :-1], i[:-1, 1:], i[1:, :-1], i[1:, 1:]))
        points = np.empty(len(x), [("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")])
        points["x"], points["y"], points["z"], points["red"], points["green"], points["blue"] = x, y, ground(x, y), 180, 150, 110
        self.chunk.transform = np.eye(4)
        self.chunk.transform[:3, 3] = ORIGIN
        model = self.chunk.data_dir / "model.ply"
        write_mesh(model, MeshData(points, np.concatenate([np.column_stack([a, b, d]), np.column_stack([a, d, c])]).astype(np.int64), None, [], None))
        self.chunk._set_product("model", model)
        return dem

    @staticmethod
    def _proxy(unit: dict, dem: Path) -> tuple[np.ndarray, np.ndarray]:
        from pyarchinit_photogrammetry.archaeo.proxies import unit_proxy
        from shapely.affinity import translate

        shape = recon_score.plan(unit["plan"])
        if "thickness" in unit:
            mesh = unit_proxy(dem, translate(shape, *ORIGIN[:2]), thickness=unit["thickness"], us=unit["us"], area="1", tipo=unit["type"]).mesh
            return np.asarray(mesh.vertices), np.asarray(mesh.faces)
        if "batter" in unit:
            from ppg_blender_em import recon_shapes

            v, f = recon_shapes.prism(shape, *unit["z"], (unit["batter"], 0))
            return np.asarray(v) + ORIGIN, np.array([(face[0], b, c) for face in f for b, c in zip(face[1:], face[2:])])
        v, f = prism(shape, *unit["z"])
        return v + ORIGIN, f

    def _matrix(self, about: dict) -> None:
        ids = {u["us"]: str(uuid.uuid5(uuid.NAMESPACE_URL, f"trincea/{u['us']}")) for u in about["units"]}
        nodes = [{"id": "geo_Trincea", "name": "geo_position", "node_type": "geo_position",
                  "data": {**dict(zip(("shift_x", "shift_y", "shift_z"), ORIGIN)), "rotation": 0.0}}]
        nodes += [{"id": e["id"], "name": e["name"], "node_type": "EpochNode",
                   "data": {"start_time": e["start"], "end_time": e["end"], "color": e["color"]}} for e in about["epochs"]]
        nodes += [{"id": ids[u["us"]], "name": f"1.{u['type']}{u['us']}", "node_type": "US", "description": u["description"],
                   "data": {"us": u["us"], "area": "1", "unita_tipo": u["type"], "node_uuid": ids[u["us"]], "sito": "Trincea"}} for u in about["units"]]
        edges = [{"id": f"e{u['us']}", "edge_type": "has_first_epoch", "source": ids[u["us"]], "target": u["epoch"]} for u in about["units"]]
        edges += [{"id": f"r{k}", "edge_type": kind, "source": ids[a], "target": ids[b]} for k, (a, kind, b) in enumerate(about["relations"])]
        doc = {"header": {"format": "em.json", "version": "1.0", "schema_version": 2}, "active_graph_id": "Trincea",
               "graphs": {"Trincea": {"graph_id": "Trincea", "name": "Trincea", "nodes": nodes, "edges": edges}}}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")


# -- one request -----------------------------------------------------------------------------------

def _scrubbed(value, hide):
    """``value`` without the keys in ``hide`` and the folders of who runs this."""
    if isinstance(value, dict):
        return {k: _scrubbed(v, hide) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrubbed(v, hide) for v in value]
    if not isinstance(value, str):
        return value
    for secret in hide:
        value = value.replace(secret, "***") if secret else value
    return _PATH.sub("<path>", value)


def _built(session, trench: Trench, folder: Path) -> tuple[list[recon_score.Built], str]:
    """The proposals that stand, exported as *Accetta* exports them, and why one could not be."""
    from ppg_blender_em import inbox, recon
    from ppg_blender_em.recon_guard import Refused

    out, why = [], []
    for k, p in enumerate(p for p in recon.Ledger(trench.folders).all() if recon.live(p)):
        path = folder / f"hypothesis-{k + 1}.glb"
        try:
            vertices, faces = inbox.world_of(path, session.export(p.objects, path))
        except (Refused, ValueError) as exc:
            why.append(f"{p.name}: {exc}")
            continue
        out.append(recon_score.Built(vertices - ORIGIN, faces, (p.epoch or {}).get("name"), p.node_type, p.part))
    return out, "; ".join(why)


def ask(provider, request: dict, data: dict, opened, folder: Path, language: str = "it", index=None) -> tuple[dict, list]:
    """The result of one request, and the calls the model made with their answers."""
    from pyarchinit_photogrammetry.assistant import plugin_tools
    from pyarchinit_photogrammetry.assistant.session import Assistant

    from ppg_blender_em import recon_tools

    trench, calls, started = Trench(folder, data["scene"]), [], time.monotonic()
    with opened(trench, folder) as session:
        session.request, session.provider, session.model = request[language], provider.kind, provider.model

        def recorded(tool):
            run = tool.run

            def call(arguments):
                answer = run(arguments)
                calls.append({"tool": f"blender_em_{tool.spec.name}", "arguments": arguments, "answer": answer})
                return answer
            tool.run = call
            return tool

        entry = plugin_tools.register(lambda document: [recorded(tool) for tool in recon_tools.assistant_tools(session)], owner=OWNER)
        try:
            assistant = Assistant(provider, lambda: trench.doc, index, language=language)
            turn = assistant.ask(request[language], act=lambda name, arguments: {"error": "not available in this evaluation"})
        finally:
            plugin_tools.unregister(entry)
        result = {"answer": turn.text, "tools": [c["tool"] for c in calls], "seconds": round(time.monotonic() - started),
                  "refused": [f"{c['tool']}: {c['answer']['error']}" for c in calls if "error" in c["answer"]]}
        if turn.error:
            return {**result, "passed": False, "error": turn.error}, calls
        built, why = _built(session, trench, folder)
        said = recon_score.score(request, built, data["tolerance"], ground)
        if picture := getattr(session, "picture", None):
            picture(folder / "picture.png")
    return {**said, "passed": said["passed"] and not why, "note": "; ".join(filter(None, (said["note"], why))), **result}, calls


# -- all of them -----------------------------------------------------------------------------------

def _mark(request: dict, data: dict, language: str) -> str:
    """Changes when the request, the trench or the tolerances do: an answer to another question is not kept."""
    asked = [request[language], request["expected"], data["scene"], data["tolerance"]]
    return hashlib.sha256(json.dumps(asked, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _write(path: Path, doc: dict) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)


def evaluate(provider, data: dict, opened, out: Path, only=None, times: int = 1, again: bool = False, hide=(), language: str = "it",
             index=None, keep: bool = False, say=lambda text: None) -> Path:
    """The requests of ``data`` (``only`` those ids, each ``times`` times) asked to ``provider``, scored and written; returns the file.
    ``opened(trench, folder)`` gives the session of the tools; ``keep``: the calls, the models and the picture of each stay in ``out``."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    name = f"{provider.kind}-" + re.sub(r"[^A-Za-z0-9.]+", "-", provider.model).strip("-")
    path = out / f"{name}.json"
    results = json.loads(path.read_text(encoding="utf-8"))["results"] if path.exists() else {}
    for turn in range(1, times + 1):
        for request in data["requests"]:
            if only and request["id"] not in only:
                continue
            key, mark = request["id"] + (f"#{turn}" if turn > 1 else ""), _mark(request, data, language)
            before = results.get(key)
            if before and before["request"] == mark and "error" not in before and not again:
                continue
            calls: list = []
            with tempfile.TemporaryDirectory(prefix="recon-", ignore_cleanup_errors=True) as work:
                folder = out / name / key.replace("#", "-") if keep else Path(work)
                if keep and folder.exists():
                    import shutil

                    shutil.rmtree(folder)
                try:
                    result, calls = ask(provider, request, data, opened, folder, language, index)
                except Exception as exc:  # of Blender or of this script: not of the model
                    result = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
                if keep:
                    folder.mkdir(parents=True, exist_ok=True)
                    _write(folder / "calls.json", _scrubbed({"calls": calls}, hide))
            results[key] = _scrubbed({"request": mark, "date": datetime.now(timezone.utc).date().isoformat(), **result}, hide)
            counted = [r for r in results.values() if "error" not in r]
            _write(path, {"provider": provider.kind, "model": provider.model, "language": language, "passed": sum(r["passed"] for r in counted),
                          "of": len(counted), "results": results})
            say(f"{key}: " + ("error" if "error" in result else "passed" if result["passed"] else "failed"))
    return path


# -- the real Blender ------------------------------------------------------------------------------

@contextlib.contextmanager
def real(exe: str, server: Path, trench: Trench, folder: Path):
    from studio import linked_studio

    with linked_studio(exe, server, trench.manifest, folder, trench.folders, trench.matrix) as (studio, session):
        session.picture = lambda path: studio.user("picture(path)", path=str(path))
        yield session


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description="Reconstructions asked to a model and scored on their geometry", allow_abbrev=False)
    parser.add_argument("--provider", choices=sorted(KEYS), required=True)
    parser.add_argument("--model", default="", help="the default of the program when it has one")
    parser.add_argument("--base-url", default="", help="of a local or an OpenAI compatible service")
    parser.add_argument("--key-env", default="", help="the environment variable that holds the key, when it is not the usual one")
    parser.add_argument("--only", nargs="+", help="the ids of the requests to ask")
    parser.add_argument("--control", action="store_true", help="the second trench, recon_control.json: the tools were improved on the first, but for two messages mended on this")
    parser.add_argument("--battered", action="store_true", help="a battered round tower, recon_battered.json: apart, not in the published figures")
    parser.add_argument("--times", type=int, default=1)
    parser.add_argument("--again", action="store_true", help="also what is already in the results")
    parser.add_argument("--language", choices=("it", "en"), default="it")
    parser.add_argument("--keep", action="store_true", help="keep the calls, the models and a picture of each")
    parser.add_argument("--out", type=Path, default=Path("recon-results"))
    said = parser.parse_args(arguments)
    if said.control and said.battered:
        parser.error("--control or --battered, not both")
    data = _requests("recon_control" if said.control else "recon_battered" if said.battered else "recon_requests")
    unknown = {*(said.only or ())} - {r["id"] for r in data["requests"]}
    if unknown:
        parser.error("no request " + ", ".join(sorted(unknown)))
    if said.base_url and said.provider in ("claude", "pcss"):
        parser.error("--base-url is for a local or an OpenAI compatible service")  # the key goes to the service it is of
    variable = said.key_env or KEYS[said.provider]
    key = os.environ.pop(variable, "").strip() if variable else ""
    for name in [n for n in os.environ if _PRIVATE.search(n.upper())]:  # an ANTHROPIC_BASE_URL would also send the key there
        del os.environ[name]
    if not key and variable:
        parser.error(f"the key of {said.provider} is read from the environment variable {variable}, which is empty")

    from studio import NO_BLENDER, NO_SERVER, blender_program, isolate, server_program

    exe = blender_program()
    server = server_program() if exe else None
    if exe is None or server is None:
        parser.error(NO_BLENDER if exe is None else NO_SERVER)
    from pyarchinit_photogrammetry.assistant.knowledge import default_index
    from pyarchinit_photogrammetry.assistant.providers import make_provider

    provider = make_provider(said.provider, said.model, said.base_url, key or None)
    with tempfile.TemporaryDirectory(prefix="recon-home-", ignore_cleanup_errors=True) as home:
        isolate(Path(home))
        path = evaluate(provider, data, lambda trench, folder: real(exe, server, trench, folder), said.out, said.only, said.times, said.again,
                        (key,), said.language, default_index(said.language), said.keep, print)
    doc = json.loads(path.read_text(encoding="utf-8"))
    print(f"{doc['passed']} of {doc['of']}: {path}")
    return 0


def _requests(name: str) -> dict:
    return json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    sys.exit(main())
