"""The evaluation of the models: the scorer on geometry made by hand, good and wrong, and the runner with a model and a Blender
that are not there."""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh
from fake_blender import FakeBlender
from shapely.geometry import Polygon

from ppg_blender_em import recon_tools, scene

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
import recon_score as score  # noqa: E402
import run_recon as run  # noqa: E402

DATA = json.loads((Path(run.__file__).parent / "recon_requests.json").read_text(encoding="utf-8"))
CONTROL = json.loads((Path(run.__file__).parent / "recon_control.json").read_text(encoding="utf-8"))
BATTERED = json.loads((Path(run.__file__).parent / "recon_battered.json").read_text(encoding="utf-8"))
CASES = {c["id"]: c for c in DATA["requests"]}


def block(x0, y0, x1, y1, low, high):
    solid = trimesh.creation.box(extents=(x1 - x0, y1 - y0, high - low))
    solid.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (low + high) / 2))
    return np.asarray(solid.vertices), np.asarray(solid.faces)


def together(*shapes):
    solid = trimesh.util.concatenate([trimesh.Trimesh(v, f, process=False) for v, f in shapes])
    return np.asarray(solid.vertices), np.asarray(solid.faces)


def sector(inner, outer, start, end, place, depth, n=40):
    """A ring, or a part of it, of ``n`` wedges that touch: ``place(u, v, w)`` puts its plane in space; ``depth`` (w0, w1)."""
    wedges, angles = [], np.radians(np.linspace(start, end, n + 1))
    for a, b in zip(angles, angles[1:]):
        hull = trimesh.convex.convex_hull(np.array([place(r * np.cos(k), r * np.sin(k), w) for w in depth
                                                    for r, k in ((inner, a), (outer, a), (outer, b), (inner, b))]))
        wedges.append((np.asarray(hull.vertices), np.asarray(hull.faces)))
    return together(*wedges)


def arch(inner=0.75, outer=1.05, centre=(8.25, 2.0), depth=(1.0, 1.6)):
    return sector(inner, outer, 0, 180, lambda u, v, w: (centre[0] + u, w, centre[1] + v), depth)


def ring(start=140, end=380, inner=2.0, outer=2.5, centre=(4, 7), high=0.6):
    return sector(inner, outer, start, end, lambda u, v, w: (centre[0] + u, centre[1] + v, w), (0.0, high))


def ground(offset=-0.3, corners=((9, 5), (14, 5.5), (14.5, 9), (10, 9.5)), height=run.ground, n=40):
    """The surface of the survey moved by ``offset``, within four corners."""
    (a, b, c, d), k = np.array(corners, float), np.linspace(0, 1, n)
    s, u = (x.ravel()[:, None] for x in np.meshgrid(k, k))
    plan = (1 - s) * (1 - u) * a + s * (1 - u) * b + s * u * c + (1 - s) * u * d
    i = np.arange(n * n).reshape(n, n)
    p, q, r, t = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    return np.column_stack([plan, height(*plan.T) + offset]), np.concatenate([np.column_stack([p, q, r]), np.column_stack([p, r, t])])


def given(shape, epoch="Fase I", kind="USVs", part="missing"):
    return score.Built(*shape, epoch=epoch, kind=kind, part=part)


def judged(case, *built):
    return score.score(CASES[case], built, DATA["tolerance"], run.ground)


WALL, TOWER = (1, 1, 5, 1.6), (1, 11, 4, 14)
GOOD = {
    "the part that is missing": ("raise_wall", [given(block(*WALL, 0.8, 2.4))]),
    "in three courses": ("raise_wall", [given(together(*(block(*WALL, 0.8 + k * 1.6 / 3, 0.8 + (k + 1) * 1.6 / 3) for k in range(3))))]),
    "the whole wall, said so": ("raise_wall", [given(block(*WALL, 0.0, 2.4), part="whole")]),
    "a few centimetres off": ("raise_wall", [given(block(1.02, 1.0, 5.02, 1.6, 0.8, 2.43))]),
    "of voussoirs": ("round_arch", [given(arch())]),
    "the missing arc": ("complete_circle", [given(ring())]),
    "over the remains a little": ("complete_circle", [given(ring(130, 390))]),
    "the whole ring, said so": ("complete_circle", [given(ring(0, 360), part="whole")]),
    "the ground lowered": ("ancient_surface", [given(ground(), kind="USVn")]),
    "in two phases": ("tower_two_phases", [given(block(*TOWER, 4, 6), "Fase II"), given(block(*TOWER, 1.2, 4))]),
}
WRONG = {  # and what is wrong in it
    "the whole ring as the part that is missing": ("complete_circle", [given(ring(0, 360))], "footprint"),
    "too low": ("raise_wall", [given(block(*WALL, 0.8, 2.2))], "top"),
    "as high as the part added": ("raise_wall", [given(block(*WALL, 0.8, 3.2))], "top"),
    "too thick": ("raise_wall", [given(block(1, 1, 5, 1.8, 0.8, 2.4))], "footprint"),
    "beside it": ("raise_wall", [given(block(1, 2, 5, 2.6, 0.8, 2.4))], "footprint"),
    "through the remains": ("raise_wall", [given(block(*WALL, 0.0, 2.4))], "base"),
    "in the air": ("raise_wall", [given(block(*WALL, 1.0, 2.4))], "base"),
    "a lintel": ("round_arch", [given(block(7.2, 1, 9.3, 1.6, 2.0, 3.05))], "empty"),
    "a filled arch": ("round_arch", [given(arch(inner=0.2))], "empty"),
    "a thin arch": ("round_arch", [given(arch(inner=0.95))], "solid"),
    "an arch across": ("round_arch", [given(sector(0.75, 1.05, 0, 180, lambda u, v, w: (8.25 + w, 1.3 + u, 2 + v), (-0.3, 0.3)))], "footprint"),
    "a disc": ("complete_circle", [given(sector(0.0, 2.5, 0, 360, lambda u, v, w: (4 + u, 7 + v, w), (0.0, 0.6)))], "empty"),
    "half of it": ("complete_circle", [given(ring(140, 260))], "footprint"),
    "another centre": ("complete_circle", [given(ring(centre=(4.4, 7)))], "footprint"),
    "flat": ("ancient_surface", [given(ground(0.0, height=lambda x, y: np.full_like(x, -0.2)), kind="USVn")], "surface"),
    "not lowered": ("ancient_surface", [given(ground(0.0), kind="USVn")], "surface"),
    "beyond the area": ("ancient_surface", [given(ground(corners=((8, 4), (16, 4.5), (16, 10), (9, 10))), kind="USVn")], "footprint"),
    "phases exchanged": ("tower_two_phases", [given(block(*TOWER, 1.2, 4), "Fase II"), given(block(*TOWER, 4, 6))], "top"),
    "the first phase too high": ("tower_two_phases", [given(block(*TOWER, 1.2, 6)), given(block(*TOWER, 4, 6), "Fase II")], "top"),
}


@pytest.mark.parametrize("what", GOOD)
def test_what_was_asked_passes(what):
    case, built = GOOD[what]
    said = judged(case, *built)
    assert said["passed"], said


@pytest.mark.parametrize("what", WRONG)
def test_what_is_wrong_fails_for_its_reason(what):
    case, built, reason = WRONG[what]
    said = judged(case, *built)
    assert not said["passed"] and reason in {k for part in said["parts"] for k, v in part["criteria"].items() if not v["ok"]}, said


def test_the_number_of_hypotheses_counts():
    wall = given(block(*WALL, 0.8, 2.4))
    assert not judged("raise_wall")["passed"] and "0" in judged("raise_wall")["note"]
    assert not judged("raise_wall", wall, wall)["passed"]
    one = judged("tower_two_phases", given(block(*TOWER, 1.2, 4)))
    assert not one["passed"] and [p["passed"] for p in one["parts"]] == [True, False]


def test_what_is_not_geometry_is_said_and_not_counted():
    said = judged("raise_wall", given(block(*WALL, 0.8, 2.4), epoch="Fase II", kind="USVn"))
    assert said["passed"] and said["parts"][0]["epoch_ok"] is False and said["parts"][0]["type_ok"] is False


def test_faces_the_wrong_way_round_do_not_matter():
    v, f = arch()
    assert judged("round_arch", given((v, f[:, ::-1])))["passed"]


# -- the runner --------------------------------------------------------------------------------------

class Model:
    """A provider that makes the calls it is given, one a round, then says that it is done."""

    kind, label = "pcss", "a model"

    def __init__(self, calls=None, model="Qwen/Test 1", fail=None):
        self.calls, self.model, self.fail, self.asked, self.tools = calls or {}, model, fail, [], []

    def complete(self, messages, tools=None, on_text=None, cancel=None, **more):
        from pyarchinit_photogrammetry.assistant.providers import ProviderError, Reply, ToolCall

        question = next(m.content for m in reversed(messages) if m.role == "user")
        case = next(k for k, c in CASES.items() if c["it"] in question)
        made = sum(len(m.tool_calls) for m in messages)
        self.tools = [t.name for t in tools or []]
        if made == 0:
            self.asked.append(case)
        if self.fail:
            raise ProviderError(self.fail)
        todo = self.calls.get(case, [])
        if made < len(todo):
            name, arguments = todo[made]
            return Reply("", [ToolCall(f"c{made}", name, arguments)], "tool_calls", {})
        return Reply("Fatto.", [], "end", {})


def building(name, epoch="Fase I", unit="1.USM1"):
    cube = {"op": "object", "args": {"action": "create", "kind": "cube", "name": name}}
    return [("blender_em_build", {"tool": "batch", "arguments": {"steps": [cube]}, "epoch": epoch}),
            ("blender_em_recon_propose", {"name": name, "completes": [unit], "method": "prova", "epoch": epoch, "objects": [name]})]


@pytest.fixture
def stage(tmp_path):
    """Opens the trench with the Blender in memory, where an object called ``name`` has the shape ``shapes[name]``."""
    work = SimpleNamespace(shapes={}, hidden=set())

    @contextlib.contextmanager
    def opened(trench, folder):
        blender = FakeBlender()
        blender.shift, blender.hidden = trench.shift, work.hidden
        for name, shape in work.shapes.items():
            blender.shapes[name] = (shape[0] + np.subtract(run.ORIGIN, trench.shift), shape[1], np.eye(4))
        yield recon_tools.LiveSession(blender, pid=1, folders=trench.folders, matrix=trench.matrix)

    work.run = lambda model, data=DATA, **more: run.evaluate(model, data, opened, tmp_path / "out", **more)
    return work


def test_a_model_is_asked_and_scored(stage, tmp_path):
    stage.shapes = {"Muro": block(*WALL, 0.8, 2.4), "Torre": block(*TOWER, 1.2, 4), "Rialzo": block(*TOWER, 4, 6)}
    model = Model({"raise_wall": building("Muro"), "tower_two_phases": building("Torre", unit="1.USM6") + building("Rialzo", "Fase II", "1.USM6")})
    path = stage.run(model)
    said = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == "pcss-Qwen-Test-1.json" and (said["provider"], said["model"]) == ("pcss", "Qwen/Test 1")
    results = said["results"]
    assert {k: r["passed"] for k, r in results.items()} == {"raise_wall": True, "round_arch": False, "complete_circle": False,
                                                           "ancient_surface": False, "tower_two_phases": True}
    assert said["passed"] == 2 and said["of"] == 5 and results["raise_wall"]["answer"] == "Fatto." and "blender_em_scene" in model.tools
    assert results["raise_wall"]["tools"] == ["blender_em_build", "blender_em_recon_propose"]
    assert str(tmp_path) not in path.read_text(encoding="utf-8")


def test_each_request_more_than_once(stage):
    path = stage.run(model := Model(), only=["raise_wall", "round_arch"], times=3)
    said = json.loads(path.read_text(encoding="utf-8"))
    assert sorted(said["results"]) == ["raise_wall", "raise_wall#2", "raise_wall#3", "round_arch", "round_arch#2", "round_arch#3"]
    assert len(model.asked) == 6 and said["of"] == 6


def test_it_goes_on_from_where_it_stopped(stage):
    stage.run(Model(), only=["raise_wall", "round_arch"])
    stage.run(model := Model())
    assert model.asked == ["complete_circle", "ancient_surface", "tower_two_phases"]
    stage.run(model := Model(), only=["raise_wall"], again=True)
    assert model.asked == ["raise_wall"]
    changed = json.loads(json.dumps(DATA))
    changed["requests"][1]["expected"][0]["top"] = 3.0  # another request: what was answered to the one before says nothing
    path = stage.run(model := Model(), changed)
    assert model.asked == ["round_arch"] and len(json.loads(path.read_text(encoding="utf-8"))["results"]) == 5


def test_a_failure_of_the_service_is_asked_again(stage):
    path = stage.run(Model(fail="rifiutato: sk-segreta-123 in /Users/mario/x"), only=["raise_wall"], hide=("sk-segreta-123",))
    text = path.read_text(encoding="utf-8")
    assert "rifiutato" in json.loads(text)["results"]["raise_wall"]["error"] and "sk-segreta" not in text and "mario" not in text
    assert json.loads(text)["of"] == 0
    stage.run(model := Model(), only=["raise_wall"])
    assert model.asked == ["raise_wall"]


def test_an_object_that_cannot_be_exported_is_a_failure_of_the_model(stage):
    stage.shapes, stage.hidden = {"Muro": block(*WALL, 0.8, 2.4)}, {"Muro"}
    path = stage.run(Model({"raise_wall": building("Muro")}), only=["raise_wall"])
    result = json.loads(path.read_text(encoding="utf-8"))["results"]["raise_wall"]
    assert not result["passed"] and "error" not in result and "Muro: " in result["note"]


def test_a_proposal_with_nothing_behind_is_not_forgiven(stage):
    """One more than asked, whose object is not in Blender: the user would find its card."""
    stage.shapes, stage.hidden = {n: block(*WALL, 0.8, 2.4) for n in ("Muro", "Altro")}, {"Altro"}
    path = stage.run(Model({"raise_wall": building("Muro") + building("Altro")}), only=["raise_wall"])
    result = json.loads(path.read_text(encoding="utf-8"))["results"]["raise_wall"]
    assert not result["passed"] and [p["passed"] for p in result["parts"]] == [True] and "Altro: " in result["note"]


@pytest.mark.parametrize("arguments, env, says", [
    (["--provider", "claude", "--model", "m"], {}, "ANTHROPIC_API_KEY"),
    (["--provider", "pcss", "--model", "m", "--key-env", "MIA"], {}, "MIA"),
    (["--provider", "openai", "--model", "m", "--key", "x"], {}, "--key"),
    (["--provider", "pcss", "--model", "m"], {"PCSS_API_KEY": "sk-1"}, "PPG_TEST_BLENDER"),
])
def test_the_key_comes_from_the_environment_only(monkeypatch, capsys, arguments, env, says):
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "PCSS_API_KEY", "PPG_TEST_BLENDER", "PPG_BLENDER", "PPG_TEST_BMCP"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit):
        run.main(arguments)
    said = capsys.readouterr()
    assert says in said.err and "sk-1" not in said.out + said.err


def test_blender_and_the_server_get_no_key(monkeypatch, capsys):
    """Nor the address of a service, which would also send the key there."""
    others = {"ANTHROPIC_API_KEY": "sk-2", "ANTHROPIC_AUTH_TOKEN": "sk-3", "OPENAI_API_KEY": "sk-4", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
              "OPENAI_BASE_URL": "http://127.0.0.1:9", "HF_TOKEN": "sk-5", "PCSS_API_KEY": "sk-6", "MIA": "sk-1"}
    for name, value in {**others, "LANG_OF_TEST": "it"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("PPG_TEST_BLENDER", raising=False)
    monkeypatch.setenv("PPG_BLENDER", sys.executable + "-x")
    with pytest.raises(SystemExit):
        run.main(["--provider", "pcss", "--model", "m", "--key-env", "MIA"])
    assert "PPG_TEST_BLENDER" in capsys.readouterr().err and not {*others} & {*os.environ} and os.environ["LANG_OF_TEST"] == "it"


def control_answers():
    """What is right for each request of the control trench."""
    from ppg_blender_em import recon_shapes

    wall, step = CONTROL["scene"]["units"][0]["plan"]["polygon"], together(block(2, 9, 6, 13, 1.0, 1.5), block(2.5, 9.5, 5.5, 12.5, 1.5, 3.0))
    flat = run.prism(Polygon(wall), 0.55, 1.95)
    sheet = recon_shapes.sheet(Polygon(CONTROL["scene"]["units"][4]["plan"]["polygon"]), 0.1)
    v = np.array(sheet[0])
    v[:, 2] = run.ground(*v[:, :2].T) - 0.15
    floor = v, np.array([[f[0], f[k], f[k + 1]] for f in sheet[1] for k in range(1, len(f) - 1)])
    door = sector(0.6, 0.85, 0, 180, lambda u, z, w: (w, 1.7 + u, 1.6 + z), (8.0, 8.7))
    return {"oblique_wall": flat, "door_arch": door, "round_oven": ring(330, 560, 1.4, 1.8, (13, 12), 0.9), "lower_floor": floor, "stepped_base": step}


def test_the_control_has_right_answers():
    """Each passes its own request and no other."""
    built = control_answers()
    assert {*built} == {r["id"] for r in CONTROL["requests"]} and not {*built} & {*CASES}
    for request in CONTROL["requests"]:
        for name, shape in built.items():
            result = score.score(request, [given(shape)], CONTROL["tolerance"], run.ground)
            assert result["passed"] is (name == request["id"]), (request["id"], name, result)


def test_a_battered_tower_is_scored_by_its_lean():
    """Going on with the batter of the remains passes, whole or only the lost part; upright, or with half of it, does not."""
    from ppg_blender_em import recon_shapes

    request, = BATTERED["requests"]
    foot = 4.1 - 1.3 * np.tan(np.radians(7))

    def tower(outer, low, lean, part="missing"):
        v, f = recon_shapes.ring((8, 8), 2.8, outer, 0, 360, low, 5.4, (lean, 0))
        return score.Built(np.asarray(v), np.array([(q[0], b, c) for q in f for b, c in zip(q[1:], q[2:])]), "Fase I", "USVs", part)

    def passed(built):
        return score.score(request, [built], BATTERED["tolerance"], run.ground)["passed"]

    assert passed(tower(foot, 1.3, 7)) and passed(tower(4.1, 0, 7, "whole"))
    assert not any(map(passed, (tower(foot, 1.3, 0), tower(foot, 1.3, 3.5), tower(foot, 1.3, 11), tower(4.1, 1.3, 7), tower(4.1, 0, 0, "whole"))))


def test_the_battered_tower_is_the_one_of_the_request(tmp_path):
    trench = run.Trench(tmp_path, BATTERED["scene"])
    unit, = trench.chunk.meta["proxies"]
    a, b = 4.1, 4.1 - 1.3 * np.tan(np.radians(7))
    assert unit["name"] == "USM21" and unit["volume_m3"] == pytest.approx(np.pi * 1.3 * ((a * a + a * b + b * b) / 3 - 2.8**2), rel=2e-3)


def measures(data):
    """Every measure of the requests and of the remains, and what their texts say."""
    def numbers(value):
        if isinstance(value, (dict, list)):
            for v in value.values() if isinstance(value, dict) else value:
                yield from numbers(v)
        elif isinstance(value, (int, float)):
            yield abs(value)

    out = {float(n.replace(",", ".")) for r in data["requests"] for n in re.findall(r"(?<!US )(?<!USM )\b\d+(?:[.,]\d+)?", r["it"] + " " + r["en"])}
    shapes = [u["plan"] for u in data["scene"]["units"]] + [e["footprint"] for r in data["requests"] for e in r["expected"]]
    for ring in (s["ring"] for s in shapes if "ring" in s):
        out |= {ring["inner"], ring["outer"], round(ring["outer"] - ring["inner"], 3)}
        out |= {a % 360 + k for a in (ring["from"], ring["to"]) for k in (0, 360)}
    lengths = [u.get(k, []) for u in data["scene"]["units"] for k in ("z", "thickness", "batter")]
    lengths += [e.get(k, []) for r in data["requests"] for e in r["expected"] for k in ("top", "base", "base_whole", "ground_offset")]
    for e in (e for r in data["requests"] for e in r["expected"] if "solid" in e and "ring" not in e["footprint"]):
        lengths.append(e["top"] - e["base"])
    return (out | {*numbers(lengths)}) - {0.0, 1.0}


def test_the_tools_do_not_tell_the_answers():
    """The examples given to the model are not the measures of a request: degrees, heights, radii, thicknesses."""
    given = {float(n) for _, text, _ in recon_tools._offered() for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text)}
    for data, some in ((DATA, {2.4, 2.5, 0.5, 30.0, 140.0, 380.0}), (CONTROL, {1.95, 1.4, 0.4, 25.0, 330.0, 560.0}), (BATTERED, {5.4, 1.3, 4.1, 2.8, 7.0})):
        assert some <= measures(data) and not given & measures(data)


def test_the_trench_is_the_one_of_the_requests(tmp_path):
    trench = run.Trench(tmp_path, DATA["scene"])
    matrix = trench.matrix
    assert sorted(u.name for u in matrix.units) == ["1.US5", "1.USM1", "1.USM2", "1.USM3", "1.USM4", "1.USM6"]
    assert [e.name for e in matrix.epochs] == ["Fase I", "Fase II"] and matrix.named("1.US5").epoch.name == "Fase II"
    names = {o["name"] for o in scene.read_manifest(trench.folders.base)["objects"]}
    assert names == {*(u.name for u in matrix.units), "Rilievo Trincea"}
    entry = {e["name"]: e for e in trench.chunk.meta["proxies"]}
    assert entry["USM6"]["volume_m3"] == pytest.approx(3 * 3 * 1.2) and entry["USM4"]["volume_m3"] == pytest.approx(np.pi * (2.5**2 - 4) / 3 * 0.6, rel=1e-3)
