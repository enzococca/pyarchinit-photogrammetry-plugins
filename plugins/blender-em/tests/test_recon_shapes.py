"""The shapes the plugin makes for the assistant, the plan of the remains, and the slips of a model that are read for what they mean."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest
import shapely
import trimesh
from fake_blender import FakeBlender, box
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry import box as rectangle

from ppg_blender_em import recon, recon_guard, recon_shapes, recon_tools, scene
from ppg_blender_em.recon_guard import Refused

L = ((0, 0), (3, 0), (3, 1), (1, 1), (1, 2), (0, 2))  # concave


def solid(shape) -> trimesh.Trimesh:
    v, f = shape
    return trimesh.Trimesh(v, [t for face in f for t in triangles(np.asarray(v), face)], process=True)


def triangles(v, face):
    """A face of many corners in triangles: here by ears, as Blender does."""
    if len(face) == 3:
        return [face]
    normal = sum(np.cross(v[a], v[b]) for a, b in zip(face, face[1:] + face[:1]))
    left, out = list(face), []
    while len(left) > 3:
        for k in range(len(left)):
            a, b, c = left[k - 1], left[k], left[(k + 1) % len(left)]
            ear = np.cross(v[b] - v[a], v[c] - v[b])
            others = [o for o in left if o not in (a, b, c)]
            if ear @ normal > 1e-12 and not any(all(np.cross(v[q] - v[p], v[o] - v[p]) @ normal >= -1e-12 for p, q in ((a, b), (b, c), (c, a))) for o in others):
                out.append([a, b, c])
                left.pop(k)
                break
        else:
            raise AssertionError("no ear")
    return [*out, left]


# -- shapes ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("outline", [L, L[::-1]])
def test_a_prism_is_closed_and_looks_outwards(outline):
    mesh = solid(recon_shapes.prism(outline, 1.0, 3.0))
    assert mesh.is_watertight and mesh.volume == pytest.approx(8.0) and mesh.bounds.tolist() == [[0, 0, 1], [3, 2, 3]]


def disc(radius, n=64, centre=(6, 6)):
    k = np.radians(np.arange(n) * 360 / n)
    return Polygon(np.column_stack([np.cos(k), np.sin(k)]) * radius + centre)


ROOM = rectangle(0, 0, 6, 5).difference(rectangle(0.6, 0.6, 5.4, 4.4))  # a closed room: the walls cover 11.76 of its 30 square metres
PLANS = {
    "room": (ROOM, 1),
    "round tower": (disc(3).difference(disc(2.4)), 1),
    "wall in two stretches": (MultiPolygon([rectangle(0, 0, 2, 0.6), rectangle(3, 0, 5, 0.6)]), 2),
    "a room and a wall": (MultiPolygon([ROOM, rectangle(8, 0, 9, 3)]), 2),
    "tower with inner walls": (disc(3).difference(disc(2.4)).union(rectangle(5.8, 3.3, 6.2, 8.7)).union(rectangle(3.3, 5.8, 8.7, 6.2)), 1),
    "rooms that meet at a corner": (rectangle(0, 0, 4, 4).difference(rectangle(1, 1, 2, 2)).difference(rectangle(2, 2, 3, 3)), 1),
    "a hole that touches the edge": (Polygon([(0, 0), (4, 0), (4, 4), (0, 4)], [[(2, 0), (3, 2), (1, 2)]]), 1),
}


@pytest.mark.parametrize("what", PLANS)
def test_a_prism_keeps_rooms_and_stretches(what):
    """Each stretch a closed solid of its own, the holes open, the faces flat."""
    plan, bodies = PLANS[what]
    v, f = recon_shapes.prism(plan, 1.0, 3.0)
    mesh = solid((v, f))
    assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume == pytest.approx(2 * plan.area, rel=1e-3)
    assert len(mesh.split(only_watertight=True)) == bodies
    level = np.asarray(v)
    for face in f:
        z = level[face][:, 2]
        assert len({*z}) == 1 or len(face) == 4 and sorted(z) == [1, 1, 3, 3]  # caps level, sides upright


def test_a_prism_of_any_plan_is_closed():
    """Rooms of any shape, with corners on one line, in pieces."""
    rng = np.random.default_rng(3)
    for _ in range(60):
        around = np.sort(rng.uniform(0, 2 * np.pi, 24))
        plan = Polygon(np.column_stack([np.cos(around), np.sin(around)]) * rng.uniform(3, 6, (24, 1))).buffer(0)
        for x, y, a, b in zip(*rng.integers(-4, 4, (2, 6)), *rng.integers(1, 4, (2, 6))):
            plan = plan.difference(rectangle(x, y, x + a / 2, y + b / 2))
        mesh = solid(recon_shapes.prism(plan, 0.0, 1.0))
        assert mesh.is_watertight and mesh.volume == pytest.approx(plan.area, rel=2e-3)


def test_a_surface_keeps_its_holes():
    """Also a hole smaller than a cell."""
    plan = MultiPolygon([ROOM.difference(rectangle(0.22, 0.22, 0.28, 0.28)), rectangle(8, 0, 9, 3)])
    v, f = recon_shapes.sheet(plan, 0.2)
    assert sum(Polygon(np.asarray(v)[face][:, :2]).area for face in f) == pytest.approx(plan.area)


def test_the_cells_of_a_surface_are_counted_before_they_are_made():
    for shape in (rectangle(0, 0, 1e6, 0.01), rectangle(0, 0, 1e6, 1e6), rectangle(0, 0, 3, 3)):
        spacing = recon_shapes.cell(shape, 0.01)
        x0, y0, x1, y1 = shape.bounds
        assert np.ceil((x1 - x0) / spacing) * np.ceil((y1 - y0) / spacing) <= recon_shapes.CELLS
    assert recon_shapes.cell(rectangle(0, 0, 3, 3), 0.05) == 0.05


@pytest.mark.parametrize("start, end", [(140, 380), (0, 360), (-90, 90)])
def test_a_ring_is_closed_and_looks_outwards(start, end):
    mesh = solid(recon_shapes.ring((4, 7), 2.0, 2.5, start, end, 0.0, 0.6))
    assert mesh.is_watertight and mesh.volume == pytest.approx(np.pi * 2.25 * (end - start) / 360 * 0.6, rel=2e-3)


@pytest.mark.parametrize("along", [(1, 0), (0, 1), (-1, 1)])
def test_an_arch_stands_on_its_springers(along):
    mesh = solid(recon_shapes.arch((8.25, 1.3, 2.0), 0.75, 1.05, 0, 180, along, 0.6))
    assert mesh.is_watertight and mesh.volume == pytest.approx(np.pi * (1.05**2 - 0.75**2) / 2 * 0.6, rel=2e-3)
    assert mesh.bounds[:, 2].tolist() == pytest.approx([2.0, 3.05])
    flat = mesh.vertices[:, :2] - (8.25, 1.3)
    assert np.abs(flat @ np.array(along) / np.hypot(*along)).max() == pytest.approx(1.05)


def test_a_sheet_covers_its_outline():
    v, f = recon_shapes.sheet(Polygon(L), 0.13)
    area = sum(Polygon(np.asarray(v)[face][:, :2]).area for face in f)
    assert area == pytest.approx(4.0) and all(p[2] == 0 for p in v) and len({tuple(p) for p in v}) == len(v)
    assert all(Polygon(np.asarray(v)[face][:, :2]).exterior.is_ccw for face in f)  # it looks up


# -- the plan --------------------------------------------------------------------------------------

def arc(inner, outer, start, end, centre=(4, 7), n=60, rough=0.0):
    rng, k = np.random.default_rng(1), np.radians(np.linspace(start, end, n))
    ring = lambda r: np.column_stack([np.cos(k), np.sin(k)]) * (r + rough * rng.uniform(-1, 1, (n, 1))) + centre  # noqa: E731
    return Polygon(np.concatenate([ring(outer), ring(inner)[::-1]]))


@pytest.mark.parametrize("rough", [0.0, 0.03])
def test_the_circle_of_a_stretch_of_wall(rough):
    found = recon_shapes.circle(arc(2.0, 2.5, 20, 140, rough=rough))
    assert found["centre"] == pytest.approx([4, 7], abs=0.01 + rough) and found["outer_radius"] == pytest.approx(2.5, abs=0.01 + rough)
    assert found["inner_radius"] == pytest.approx(2.0, abs=0.01 + rough) and [found["from_deg"], found["to_deg"]] == pytest.approx([20, 140], abs=2)


def test_a_whole_ring_and_a_disc():
    whole = recon_shapes.circle(Point(1, 1).buffer(3, 32).difference(Point(1, 1).buffer(2, 32)))
    assert whole["centre"] == pytest.approx([1, 1], abs=0.01) and whole["inner_radius"] == pytest.approx(2, abs=0.02) and whole["to_deg"] - whole["from_deg"] == 360
    disc = recon_shapes.circle(Point(1, 1).buffer(3, 32))
    assert disc["outer_radius"] == pytest.approx(3, abs=0.02) and "inner_radius" not in disc


@pytest.mark.parametrize("shape", [rectangle(1, 1, 5, 1.6), rectangle(0, 0, 3, 3), Polygon(L), Polygon([(9, 5), (14, 5.5), (14.5, 9), (10, 9.5)])])
def test_what_is_not_round_has_no_circle(shape):
    assert recon_shapes.circle(shape) is None


def test_the_plan_tells_rooms_and_stretches():
    def told(plan):
        v, f = recon_shapes.prism(plan, 0.0, 1.0)
        return recon_shapes.plan(v, [t for face in f for t in triangles(np.asarray(v), face)])

    room = told(ROOM)
    assert room["area_m2"] == 11.76 and len(room["outline"]) == 4 and [len(h) for h in room["holes"]] == [4] and "parts" not in room
    tower = told(PLANS["round tower"][0])
    assert tower["circle"]["inner_radius"] == pytest.approx(2.4, abs=0.02) and len(tower["holes"]) == 1
    both = told(PLANS["a room and a wall"][0])
    assert both["area_m2"] == 14.76 and "outline" not in both
    assert [(p["area_m2"], len(p["outline"]), len(p.get("holes", ()))) for p in both["parts"]] == [(11.76, 4, 1), (3.0, 4, 0)]
    curved = told(MultiPolygon([arc(2.0, 2.5, 20, 100), arc(2.0, 2.5, 150, 250)]))
    assert all(p["circle"]["centre"] == pytest.approx([4, 7], abs=0.05) for p in curved["parts"])


def test_the_outline_is_short_and_true():
    steps = [(x, y) for k in range(400) for x, y in ((k / 100, (k // 3) / 1000), ((k + 1) / 100, (k // 3) / 1000))]
    rough = Polygon([*steps, (4, 2), (0, 2)])
    short = recon_shapes.simple(rough, 60)
    assert len(short.exterior.coords) <= 61 and short.symmetric_difference(rough).area < 0.05


# -- through the tools -----------------------------------------------------------------------------

@pytest.fixture
def blender(tmp_path):
    blender, folders = FakeBlender(), scene.project_folders(root=tmp_path)

    def proxy(name, polygon, low, high):
        v, f = recon_shapes.prism(shapely.get_coordinates(polygon.exterior)[:-1], low, high)
        f = [t for face in f for t in triangles(np.asarray(v), face)]
        scene.write_proxy_glb(folders.proxies / f"{name}.glb", name, np.asarray(v), np.asarray(f), (0, 0, 0))
        blender.add(name, "PPG Proxy", ppg_kind="proxy", ppg_node_id="n" + name[2:],
                    ppg_file=(folders.proxies / f"{name}.glb").relative_to(folders.base).as_posix())
        blender.shapes[name] = (np.asarray(v, float), np.asarray(f), np.eye(4))

    blender.state["objects"].pop("US12"), blender.state["objects"].pop("US13")
    blender.state["objects"]["Rilievo"]["props"]["ppg_kind"] = "survey"
    proxy("US12", rectangle(1, 1, 5, 1.6), 0, 0.8)
    proxy("US13", arc(2.0, 2.5, 20, 140), 0, 0.6)
    blender.folders = folders
    return blender


@pytest.fixture
def session(blender):
    from test_recon_tools import matrix

    return recon_tools.LiveSession(blender, pid=1, folders=blender.folders, matrix=matrix())


def run(session, name, /, **arguments):
    answer = session.run(name, arguments)
    assert "error" not in answer, answer["error"]
    return answer


def steps(blender):
    return [s for s in blender.sent if not (s["op"] == "object" and s["args"]["action"] in ("collection", "custom_props")) and s["op"] != "set"]


def test_the_plan_of_the_remains(session, blender):
    wall, circle = run(session, "measure", action="plan", objects=["US12", "US13"])["plans"]
    assert wall["object"] == "US12" and wall["z"] == [0.0, 0.8] and wall["area_m2"] == 2.4 and len(wall["outline"]) == 4 and "circle" not in wall
    assert circle["circle"]["centre"] == pytest.approx([4, 7], abs=0.01) and circle["circle"]["inner_radius"] == pytest.approx(2, abs=0.01)


def test_the_plan_is_of_proxies(session, blender):
    blender.add("Muro", recon_guard.RECON)
    assert "US12" in session.run("measure", {"action": "plan", "objects": ["Rilievo"]})["error"]
    blender.state["objects"]["US12"]["props"]["ppg_detached"] = True
    assert "Blender" in session.run("measure", {"action": "plan", "objects": ["US12"]})["error"]  # its file is not its shape any more
    outside = blender.folders.base.parent / f"{blender.folders.base.name}-x.glb"  # the same shape, but not a file of the project
    outside.write_bytes((blender.folders.proxies / "US12.glb").read_bytes())
    blender.state["objects"]["US12"]["props"] |= {"ppg_detached": False, "ppg_file": f"../{outside.name}"}
    assert "error" in session.run("measure", {"action": "plan", "objects": ["US12"]})


def test_the_plan_is_where_the_proxy_stands(session, blender):
    """Moved by the user, its file says another place."""
    blender.shapes["US12"][2][0, 3] = 1.0
    assert "section" in session.run("measure", {"action": "plan", "objects": ["US12"]})["error"]
    assert "section" in session.run("build", {"tool": "solid", "arguments": {"name": "A", "outline": "US12", "z": [0.8, 2]}})["error"]


def put(blender, name, plan, low, high, batter=(0, 0)):
    """The proxy ``name`` with another plan."""
    v, f = recon_shapes.prism(plan, low, high, batter)
    f = np.asarray([t for face in f for t in triangles(np.asarray(v), face)])
    scene.write_proxy_glb(blender.folders.proxies / f"{name}.glb", name, np.asarray(v), f, (0, 0, 0))
    blender.shapes[name] = np.asarray(v, float), f, np.eye(4)


@pytest.mark.parametrize("what", PLANS)
def test_a_wall_raised_keeps_the_rooms_of_the_remains(session, blender, what):
    plan, bodies = PLANS[what]
    put(blender, "US12", plan, 0, 0.8)
    run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [0.8, 2.8]}, epoch="Fase II")
    _, geometry, _ = steps(blender)
    mesh = solid((geometry["args"]["verts"], geometry["args"]["faces"]))
    assert mesh.is_watertight and mesh.volume == pytest.approx(2 * plan.area, rel=2e-3) and len(mesh.split()) == bodies


TOWER = disc(5, 120).difference(disc(3.8, 120))  # of the first metre and a half, 8 degrees of batter are left


def leaning(blender):
    """US12 becomes what is left of a battered tower."""
    put(blender, "US12", TOWER, 0, 1.5, (8, 0))


def radius(points, z):
    """Of the outer face at a height."""
    flat = np.asarray(points)[np.isclose(np.asarray(points)[:, 2], z, atol=1e-3)][:, :2] - (6, 6)
    return np.hypot(*flat.T).max()


def built(blender):
    create, geometry = steps(blender)[-3:-1]
    return np.add(geometry["args"]["verts"], create["args"]["location"]), geometry["args"]["faces"]


def test_the_plan_tells_height_and_batter(session, blender):
    leaning(blender)
    top, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert top["circle"]["at_z"] == 1.5  # beside its radii: they were taken for those of the foot
    assert top["z"] == [0, 1.5] and top["outline_z"] == 1.5 and top["circle"]["outer_radius"] == pytest.approx(5 - 1.5 * np.tan(np.radians(8)), abs=0.01)
    assert top["batter"]["outer_deg"] == pytest.approx(8, abs=0.2) and top["batter"]["outer_spread_deg"] < 0.3 and top["batter"]["inner_deg"] == pytest.approx(0, abs=0.2)
    assert top["raise_with"]["outline"] == "US12" and top["raise_with"]["batter"] == [top["batter"]["outer_deg"], top["batter"]["inner_deg"]]
    assert "raise_with" not in run(session, "measure", action="plan", objects=["US13"])["plans"][0]  # upright
    low, = run(session, "measure", action="plan", objects=["US12"], z=0.2)["plans"]
    assert low["outline_z"] == low["circle"]["at_z"] == 0.2 and low["circle"]["outer_radius"] == pytest.approx(5 - 0.2 * np.tan(np.radians(8)), abs=0.01)
    error = session.run("measure", {"action": "plan", "objects": ["US12"], "z": 1.7})["error"]
    assert "1.5" in error and "1.7" in error


def test_faces_that_lean_differently_are_told(session, blender):
    """A straight wall with one face of 8 degrees and the other upright: its one batter would have been 0, and it would be raised upright."""
    from test_recon_batter import sides

    v, f = sides(1.5, 0, 0, 8, 0)
    scene.write_proxy_glb(blender.folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    blender.shapes["US12"] = v, f, np.eye(4)
    plan = run(session, "measure", action="plan", objects=["US12"])["plans"][0]
    said = plan["batter"]["outer_deg"]
    assert "in modo diverso" in said and "da 0 a 8 gradi" in said and "l'utente" in said
    assert "raise_with" not in plan and "outer_spread_deg" not in plan["batter"]


def test_the_batter_of_low_remains_is_not_told(session, blender):
    put(blender, "US12", TOWER, 0, 0.3, (8, 0))
    batter = run(session, "measure", action="plan", objects=["US12"])["plans"][0]["batter"]
    assert "non misurabile" in batter["outer_deg"] and "outer_spread_deg" not in batter


@pytest.mark.parametrize("batter", [8, [8, 0], 8.0])
def test_a_battered_tower_goes_on_from_its_remains(session, blender, batter):
    """Its foot is as wide as the top of the remains, not as their foot."""
    leaning(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [1.5, 6], "batter": batter}, epoch="Fase II")
    points, faces = built(blender)
    lean = np.tan(np.radians(8))
    assert radius(points, 1.5) == pytest.approx(5 - 1.5 * lean, abs=0.01) and radius(points, 6) == pytest.approx(5 - 6 * lean, abs=0.02)
    (a, b), h = (5 - 1.5 * lean, 5 - 6 * lean), 4.5
    assert solid((points, faces)).volume == pytest.approx(np.pi * h * ((a * a + a * b + b * b) / 3 - 3.8**2), rel=0.01) and "notes" not in said


def test_the_phase_above_goes_on_with_the_lean(session, blender):
    leaning(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Seconda fase", "outline": "US12", "z": [4, 6], "batter": 8}, epoch="Fase II")
    assert radius(built(blender)[0], 4) == pytest.approx(5 - 4 * np.tan(np.radians(8)), abs=0.02) and "1.5" in said["notes"][0]


def test_the_whole_tower_from_its_foot(session, blender):
    leaning(blender)
    run(session, "build", tool="solid", arguments={"name": "Torre", "outline": "US12", "z": [0, 6], "batter": 8}, epoch="Fase II")
    assert radius(built(blender)[0], 0) == pytest.approx(5, abs=0.01) and radius(built(blender)[0], 6) == pytest.approx(5 - 6 * np.tan(np.radians(8)), abs=0.02)


def uneven(blender, plan=None, by=0.025, **more):
    """US12 becomes what a survey gives of a wall on that ``plan``: its outline is rough."""
    from test_recon_regular import TOWER as OVAL
    from test_recon_regular import rough

    plan = OVAL if plan is None else plan
    put(blender, "US12", found := rough(plan, by, **more), 0, 1.5)
    return plan, found


def marks(blender):
    return [s["args"]["props"]["ppg_regular"] for s in blender.sent if s["op"] == "object" and s["args"]["action"] == "custom_props" and "ppg_regular" in s["args"].get("props", {})]


def test_the_plan_of_a_unit_is_made_regular(session, blender):
    """Walls are regular: the noise of a survey would go up the whole height, as flutes."""
    from test_recon_batter import leans

    plan, found = uneven(blender)
    answer = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5]}, epoch="Fase II")
    mesh, sides = solid(built(blender)), leans(built(blender), 2e-5)
    assert mesh.is_watertight and mesh.volume == pytest.approx(3 * plan.area, rel=0.015)
    assert len(sides) < 72 + 2 * 45  # of the curves; the outline has some hundreds
    note = next(n for n in answer["notes"] if "regolarizzata" in n)
    worst, mean = json.loads(marks(blender)[0])["greatest_m"], json.loads(marks(blender)[0])["mean_m"]
    assert f"scarto massimo {math.ceil(worst * 100)} cm" in note and 0.02 < worst < 0.1 and 0 < mean < 0.03 and "«Rialzo»" in note


def test_the_plan_as_it_is_when_asked(session, blender):
    plan, found = uneven(blender)
    answer = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5], "regular": False}, epoch="Fase II")
    assert not answer.get("notes") and not marks(blender) and solid(built(blender)).volume == pytest.approx(3 * found.area, rel=2e-3)


def test_a_regular_battered_tower(session, blender):
    """The plan at the top of the remains, regular, then with the lean: every side of the outer curve has the same."""
    from test_recon_batter import leans
    from test_recon_regular import TOWER as OVAL

    uneven(blender)
    run(session, "build", tool="solid", arguments={"name": "Torre", "outline": "US12", "z": [1.5, 6], "batter": 7}, epoch="Fase II")
    found = leans(built(blender), 2e-5)
    assert solid(built(blender)).is_watertight and {round(k) for k in found} == {0, 7} and 60 <= sum(k > 6.9 for k in found) <= 80
    rooms = sum(Polygon(r).area for r in OVAL.interiors)
    areas = [Polygon(OVAL.exterior).buffer(-h * math.tan(math.radians(7))).area - rooms for h in (0, 2.25, 4.5)]
    assert solid(built(blender)).volume == pytest.approx(4.5 / 6 * (areas[0] + 4 * areas[1] + areas[2]), rel=0.03)


def test_a_plan_with_no_regular_shape(session, blender):
    """By itself it stays as it is, and it is said; when it is asked, it is refused."""
    uneven(blender, disc(1.5, 72), 0.2, within=0.3)
    call = {"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5]}
    error = session.run("build", {"tool": "solid", "arguments": {**call, "regular": True}})["error"]
    assert "regular" in error and "US12" in error
    answer = run(session, "build", tool="solid", arguments=call)
    assert any("com'è" in n for n in answer["notes"]) and not marks(blender)


def test_regular_is_for_plans_of_walls(session, blender):
    """The corners the model gives are those it wants, a surface lies where the layer was, and what is regular is not touched."""
    from test_recon_regular import rough

    corners = np.round(shapely.get_coordinates(rough(rectangle(0, 0, 4, 1), 0.02))[:-1], 3).tolist()
    for name, outline in (("Dato", corners), ("Netto", "US12")):
        assert not run(session, "build", tool="solid", arguments={"name": name, "outline": outline, "z": [0.8, 2]}).get("notes")
    put(blender, "US12", rectangle(0, 0, 8, 1).union(rectangle(3, 1, 3.5, 1.08)), 0, 0.8)  # drawn with that step
    assert not run(session, "build", tool="solid", arguments={"name": "Disegnato", "outline": "US12", "z": [0.8, 2]}).get("notes")
    assert not marks(blender) and len(built(blender)[0]) == 16
    run(session, "build", tool="solid", arguments={"name": "Chiesto", "outline": corners, "z": [0.8, 2], "regular": True})
    assert len(marks(blender)) == 1 and len(steps(blender)[-2]["args"]["verts"]) == 8
    run(session, "build", tool="solid", arguments={"name": "Tondo", "ring": {"centre": [0, 0], "inner": 2, "outer": 3, "from": 0, "to": 360}, "z": [0, 1], "regular": True})
    assert "true o false" in session.run("build", {"tool": "solid", "arguments": {"name": "X", "outline": "US12", "z": [0.8, 2], "regular": "si"}})["error"]


def test_the_card_tells_how_far_the_regular_plan_is(session, blender):
    from ppg_blender_em.recon import Ledger

    uneven(blender)
    call = {"completes": ["1.US12"], "method": "prova", "epoch": "Fase II"}
    run(session, "build", tool="batch", epoch="Fase II", arguments={"steps": [
        {"op": "solid", "args": {"name": n, "outline": "US12", "z": z, **more}} for n, z, more in (("Sotto", [1.5, 3], {}), ("Sopra", [3, 4], {"regular": False}))]})
    blender.shapes |= {n: box(at=(40, 0, 0)) for n in ("Sotto", "Sopra")}  # this Blender does not keep what is built
    said = run(session, "recon_propose", name="Torre", **call)
    mark = json.loads(marks(blender)[0])
    assert mark["made"] and said["regular"] == [mark] == Ledger(blender.folders).all()[-1].regular
    said = run(session, "recon_propose", name="Torre", objects=["Sopra"], **call)
    assert "regular" not in said and Ledger(blender.folders).all()[-1].regular == []


def recess(blender):
    """US12 becomes a wall with a recess 30 cm deep, as a survey gives it."""
    return uneven(blender, rectangle(0, 0, 8, 1).difference(rectangle(3, 0.7, 4, 1)), 0.015, seed=0)


def test_a_recess_is_not_taken_away_unasked(session, blender):
    """The plan stays as it is; the answer and the card say how far a regular shape would move it, and where."""
    from ppg_blender_em.recon import Ledger

    _, found = recess(blender)
    answer = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5]}, epoch="Fase II")
    assert solid(built(blender)).volume == pytest.approx(3 * found.area, rel=2e-3)
    note = answer["notes"][0]
    for text in ("«Rialzo»", "com'è nei resti", "fino a 31 cm", "lato nord", "dal capo ovest", "rientranza", "l'utente", "pulsante «Regolarizza la pianta»", "non sei tu"):
        assert text in note, text
    mark = json.loads(marks(blender)[0])
    assert not mark["made"] and mark["greatest_m"] == pytest.approx(0.31, abs=0.005) and mark["place"]["side"] == "n" and 3 <= mark["place"]["along"] <= 4
    blender.shapes["Rialzo"] = box(at=(40, 0, 0))
    said = run(session, "recon_propose", name="Muro", completes=["1.US12"], method="prova", epoch="Fase II")
    assert said["regular"] == [mark] == Ledger(blender.folders).all()[-1].regular


def test_the_model_does_not_ask_for_it(session, blender):
    """Told of the recess, the model tells the user, who has the button of the card: whatever is asked, regular=true is refused."""
    recess(blender)
    call = {"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5]}
    run(session, "build", tool="solid", arguments=call, epoch="Fase II")
    for request in ("", "Alza il muro, con la pianta regolare anche se la nicchia si perde", "Sì, rendila regolare"):
        session.new_turn()
        session.request = request
        for arguments in ({"tool": "solid", "arguments": {**call, "name": "Altro", "regular": True}},
                          {"tool": "batch", "arguments": {"steps": [{"op": "solid", "args": {**call, "name": "Altro", "regular": True}}]}}):
            error = session.run("build", arguments)["error"]
            assert "soltanto l'utente" in error and "regular" in error and "US12" in error and "pulsante" in error
    blender.sent.clear()
    session.rebuild(["Rialzo"], "regular")
    assert len(built(blender)[0]) == 8
    mark = json.loads(marks(blender)[-1])
    assert mark["made"] and mark["greatest_m"] > 0.3 and mark["place"]["side"] == "n" and mark["by"] == "user"


def test_many_solids_on_a_plan_that_stays_take_no_longer(session, blender, monkeypatch):
    from ppg_blender_em import recon_regular

    recess(blender)
    asked, regular = [], recon_regular.regular
    monkeypatch.setattr(recon_regular, "regular", lambda *a, **k: asked.append(1) or regular(*a, **k))
    said = run(session, "build", tool="batch", arguments={"steps": [{"op": "solid", "args": {"name": f"S{k}", "outline": "US12", "z": [1.5 + k, 2.5 + k]}} for k in range(6)]}, epoch="Fase II")
    assert len(asked) == 1 and len(said["notes"]) == 6


def test_a_ring_with_batter(session, blender):
    ring = {"centre": [6, 6], "inner": 3.8, "outer": 5, "from": 0, "to": 360}
    for name, given in (("A", {"ring": ring, "batter": [8, 2]}), ("B", {"ring": {**ring, "batter": [8, 2]}})):  # also where a model may put it
        run(session, "build", tool="solid", arguments={"name": name, "z": [0, 4], **given}, epoch="Fase II")
        points, faces = built(blender)
        assert radius(points, 4) == pytest.approx(5 - 4 * np.tan(np.radians(8)), abs=0.01) and solid((points, faces)).is_watertight


def test_a_plan_made_simple_is_said(session, blender):
    """The outline of a survey, in steps: told how far from it the solid is."""
    k = np.arange(-5.2, 5.2, 0.05) + 6
    x, y = (a.ravel() for a in np.meshgrid(k, k))
    inside = shapely.contains_xy(TOWER, x + 0.025, y + 0.025)
    put(blender, "US12", shapely.union_all(shapely.box(x[inside], y[inside], x[inside] + 0.05, y[inside] + 0.05), grid_size=1e-6), 0, 1.5)
    notes = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [1.5, 6], "batter": 8}, epoch="Fase II")["notes"]
    assert "cm" in notes[0] and solid(built(blender)).is_watertight


@pytest.mark.parametrize("arguments, height", [
    ({"outline": [[0, 0], [8, 0], [8, 1], [0, 1]], "batter": 8}, 3.54),
    ({"ring": {"centre": [0, 0], "inner": 2, "outer": 3, "from": 0, "to": 360}, "batter": [8, 8]}, 3.54),
    ({"ring": {"centre": [0, 0], "inner": 2, "outer": 3, "from": 20, "to": 300}, "batter": [0, -30]}, 3.44),
    ({"outline": "US12", "batter": 8}, 2.1),
])
def test_faces_that_meet_say_where(session, blender, arguments, height):
    """The height told is one it can be made of."""
    error = session.run("build", {"tool": "solid", "arguments": {"name": "A", "z": [0, 6], **arguments}})["error"]
    told = float(error.split("z = ")[1].split()[0].rstrip(",:;."))
    assert "batter" in error and told == pytest.approx(height, abs=0.03) and not blender.sent
    run(session, "build", tool="solid", arguments={"name": "A", "z": [0, told], **arguments}, epoch="Fase II")
    assert solid(built(blender)).is_watertight


def test_a_batter_that_is_none(session, blender):
    arch = {"centre": [8, 1, 2], "inner": 0.7, "outer": 1, "along": [1, 0], "depth": 0.6}
    assert "batter" in session.run("build", {"tool": "solid", "arguments": {"name": "A", "arch": arch, "batter": 5}})["error"]
    for batter in (80, [5], "5", [5, 5, 5], True):
        assert "batter" in session.run("build", {"tool": "solid", "arguments": {"name": "A", "outline": "US12", "z": [0, 1], "batter": batter}})["error"]
    assert not blender.sent


def test_a_solid_made_again_under_its_name(session, blender):
    """A model told only that the name is taken changed the corners by hand, and put the tower elsewhere."""
    again = {"op": "solid", "args": {"name": "Torre", "outline": "US12", "z": [0.8, 4]}}
    run(session, "build", tool="solid", arguments={"name": "Torre", "outline": "US12", "z": [0, 4]}, epoch="Fase II")
    take = {"op": "object", "args": {"action": "delete", "objects": ["Torre"]}}
    for tool, arguments in (("solid", again["args"]), ("batch", {"steps": [take, again]})):
        error = session.run("build", {"tool": tool, "arguments": arguments, "epoch": "Fase II"})["error"]
        assert "Torre" in error and "delete" in error
    run(session, "build", tool="object", arguments=take["args"])
    assert run(session, "build", tool="solid", arguments=again["args"], epoch="Fase II")["created"] == ["Torre"]
    assert "scegline un altro" in session.run("build", {"tool": "solid", "arguments": {**again["args"], "name": "US13"}})["error"]


def test_a_surface_in_two_stretches(session, blender):
    plan = PLANS["a room and a wall"][0]
    put(blender, "US12", plan, 0, 0.8)
    run(session, "build", tool="surface", arguments={"name": "Piano", "outline": "US12"}, epoch="Fase II")
    v, f = (steps(blender)[1]["args"][k] for k in ("verts", "faces"))
    assert sum(Polygon(np.asarray(v)[face][:, :2]).area for face in f) == pytest.approx(plan.area, rel=0.01)


def test_a_large_surface_says_its_cells(session, blender):
    said = run(session, "build", tool="surface", arguments={"name": "Piano", "outline": [[0, 0], [90, 0], [90, 90], [0, 90]]}, epoch="Fase II")
    assert "0.05" in said["notes"][0] and len(steps(blender)[1]["args"]["faces"]) <= recon_shapes.CELLS


@pytest.mark.parametrize("start, end", [(0, 360), (0.1, 360.1), (33.3, 393.3), (90, 449.995), (-180, 180), (200, 560.004), (17, 16.995)])
def test_a_ring_that_goes_all_round_has_no_cut(session, blender, start, end):
    """Within a hundredth of a degree, whatever it starts from: else two faces touch in the middle of the wall."""
    run(session, "build", tool="solid", arguments={"name": "A", "ring": {"centre": [4, 7], "inner": 2, "outer": 2.5, "from": start, "to": end}, "z": [0, 0.6]})
    mesh = solid((steps(blender)[1]["args"][k] for k in ("verts", "faces")))
    assert mesh.is_watertight and mesh.euler_number == 0 and mesh.volume == pytest.approx(np.pi * 2.25 * 0.6, rel=2e-3)


def test_an_older_shapely_is_said(session, blender, monkeypatch):
    monkeypatch.delattr(shapely, "constrained_delaunay_triangles")
    for tool, arguments in (("build", {"tool": "solid", "arguments": {"name": "A", "outline": "US12", "z": [0, 1]}}), ("measure", {"action": "plan", "objects": ["US12"]})):
        error = session.run(tool, arguments)["error"]
        assert "shapely 2.1" in error and shapely.__version__ in error
    assert not blender.sent


def test_repeated_corners_are_dropped(session, blender):
    outline = [[0, 0], [0, 0], [2, 0], [2, 0.0004], [2, 1], [0, 1], [0, 0]]
    run(session, "build", tool="solid", arguments={"name": "A", "outline": outline, "z": [0, 1]})
    assert len(steps(blender)[1]["args"]["verts"]) == 8


def test_an_outline_of_many_corners(session, blender):
    def call(n):
        return {"tool": "solid", "arguments": {"name": f"A{n}", "outline": shapely.get_coordinates(disc(5, n).exterior)[:-1].tolist(), "z": [0, 1]}}

    assert "error" not in session.run("build", call(1000))
    for n in (1001, 6000):
        error = session.run("build", call(n))["error"]
        assert str(n) in error and "1000" in error


def test_a_solid_on_the_plan_of_a_unit(session, blender):
    said = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [0.8, 2.4]}, epoch="Fase II")
    create, geometry, shade = steps(blender)
    assert shade["args"] == {"op": "shade_auto", "objects": ["Rialzo"], "angle": 30}
    assert said["created"] == ["Rialzo"] and said["collection"] == "Fase II" and [s["step"] for s in said["steps"]] == [1]
    assert create["args"]["location"] == [3, 1.3, 0.8] and geometry["args"]["op"] == "set_geometry"
    world = np.add(geometry["args"]["verts"], create["args"]["location"])
    assert world.min(0).tolist() == pytest.approx([1, 1, 0.8]) and world.max(0).tolist() == pytest.approx([5, 1.6, 2.4])


def test_the_solids_of_a_batch_keep_their_numbers(session, blender):
    said = run(session, "build", tool="batch", arguments={"steps": [
        {"op": "solid", "args": {"name": "A", "outline": [[0, 0], [1, 0], [1, 1]], "z": [0, 1]}},
        {"op": "solid", "args": {"name": "B", "ring": {"centre": [4, 7], "inner": 2, "outer": 2.5, "from": 140, "to": 380}, "z": [0, 0.6]}},
        {"op": "solid", "args": {"name": "C", "arch": {"centre": [8, 1, 2], "inner": 0.7, "outer": 1, "along": [1, 0], "depth": 0.6}}},
        {"op": "object", "args": {"action": "transform", "objects": ["A"], "location": [0, 0, 1]}}]})
    assert [s["step"] for s in said["steps"]] == [1, 2, 3, 4] and {*said["created"]} == {"A", "B", "C"}


def test_a_surface_follows_the_survey(session, blender):
    said = run(session, "build", tool="surface", arguments={"name": "Calpestio", "outline": "US12", "offset": -0.3}, epoch="Fase II")
    assert "Calpestio" in said["notes"][0] and "nascondere" in said["notes"][0]  # it is under the ground
    create, geometry, drape = steps(blender)
    assert drape["args"] == {"action": "drape", "objects": ["Calpestio"], "surface": ["Rilievo"], "mode": "vertex_project", "offset": -0.3}
    assert len(geometry["args"]["faces"]) > 500


def test_the_edge_of_a_surface_is_not_in_steps(session, blender):
    """The proxy of a layer comes from the cells of a DEM: its slanting sides are stairs."""
    cells = [(x, y) for x in np.arange(0, 4, 0.1) for y in np.arange(0, 4, 0.1) if y < 1 + 0.5 * x]
    stairs = shapely.union_all([rectangle(x, y, x + 0.1, y + 0.1) for x, y in cells], grid_size=1e-6)
    v, f = recon_shapes.prism(shapely.get_coordinates(stairs.exterior)[:-1], 0, 0.5)
    f = np.asarray([t for face in f for t in triangles(np.asarray(v), face)])
    scene.write_proxy_glb(blender.folders.proxies / "US12.glb", "US12", np.asarray(v), f, (0, 0, 0))
    blender.shapes["US12"] = np.asarray(v, float), f, np.eye(4)
    run(session, "build", tool="surface", arguments={"name": "Calpestio", "outline": "US12"}, epoch="Fase II")
    create, geometry, _ = steps(blender)
    made = recon_shapes.footprint(geometry["args"]["verts"], [t for q in geometry["args"]["faces"] for t in triangles(np.asarray(geometry["args"]["verts"]), q)])
    assert len(made.simplify(0.01).exterior.coords) < 10 and made.area == pytest.approx(stairs.area, rel=0.03)


def test_a_surface_off_the_survey_is_said(session, blender, monkeypatch):
    """The server leaves where they are, at height 0, the points with nothing below them."""
    plain = blender._batch

    def batch(a):
        answer = plain(a)
        for r in answer["data"]["results"] if a.get("atomic") else ():
            r["text"] = "Calpestio: 900 vertices projected onto the surface" + missing
        return answer

    monkeypatch.setattr(blender, "_batch", batch)
    for missing, name in (("", "A"), (", 40 with nothing below left in place", "B")):
        said = run(session, "build", tool="surface", arguments={"name": name, "outline": "US12"}, epoch="Fase II")
        assert ("40" in str(said.get("warnings"))) is bool(missing) and "notes" not in said


@pytest.mark.parametrize("tool, arguments, says", [
    ("solid", {"name": "A", "z": [0, 1]}, "outline"),
    ("solid", {"name": "A", "outline": "US12"}, "z"),
    ("solid", {"name": "A", "outline": "US12", "z": [1, 1]}, "z"),
    ("solid", {"name": "A", "outline": "US99", "z": [0, 1]}, "US99"),
    ("solid", {"name": "A", "outline": [[0, 0], [1, 1], [1, 0], [0, 1]], "z": [0, 1]}, "outline"),  # it crosses itself
    ("solid", {"name": "US12", "outline": [[0, 0], [1, 0], [1, 1]], "z": [0, 1]}, "US12"),
    ("solid", {"name": "A", "ring": {"centre": [0, 0], "inner": 2, "outer": 1, "from": 0, "to": 90}, "z": [0, 1]}, "outer"),
    ("solid", {"name": "A", "arch": {"centre": [0, 0, 0], "inner": 1, "outer": 2, "along": [0, 0], "depth": 1}}, "along"),
    ("surface", {"name": "A", "outline": "US12", "over": ["US13", "nessuno"]}, "nessuno"),
    ("solid", {"name": "A", "outline": "US12", "z": [1, 1.0005]}, "1 mm"),
    ("solid", {"name": "A", "outline": [[0, 0], [3, 0], [3, 0.0005]], "z": [0, 1]}, "1 mm"),
    ("solid", {"name": "A", "ring": {"centre": [0, 0], "inner": 2, "outer": 2.0005, "from": 0, "to": 90}, "z": [0, 1]}, "1 mm"),
    ("solid", {"name": "A", "ring": {"centre": [0, 0], "inner": 2, "outer": 3, "from": 0, "to": 0.01}, "z": [0, 1]}, "1 mm"),
    ("solid", {"name": "A", "arch": {"centre": [0, 0, 0], "inner": 1, "outer": 1.0005, "along": [1, 0], "depth": 1}}, "1 mm"),
    ("batch", {"steps": [{"op": "solid", "args": {"name": f"A{k}", "outline": "US12", "z": [1, 2]}} for k in range(70)]}, "200"),
])
def test_shapes_that_cannot_be_made(session, blender, tool, arguments, says):
    assert says in session.run("build", {"tool": tool, "arguments": arguments})["error"] and not blender.sent


# -- what a model writes ---------------------------------------------------------------------------

def test_a_refusal_says_what_is_wanted():
    for table, key, value, says in ((recon_guard.OBJECT["drape"], "mode", "nearest", "rigid_contact"), (recon_guard.OBJECT["transform"], "location", [1, 2], "[x, y, z]"),
                                    (recon_guard.MEASURE, "limit", 3000, "200"), (recon_guard.OBJECT["drape"], "surface", 3, "nomi"),
                                    (recon_guard.MESH_EDIT["set_geometry"], "verts", [[1, 2]], "[x, y, z]"), (recon_guard.OBJECT["delete"], "include_children", "sì", "true")):
        with pytest.raises(Refused, match="vuole") as said:
            recon_guard.fields({key: value}, table, "x")
        assert says in str(said.value)


def sent(session, blender, call):
    blender.sent.clear()
    answer = session.run("build", call)
    assert "error" not in answer, answer["error"]
    return steps(blender)


def test_a_curve_in_the_wrong_field_is_shown_the_right_one(session, blender):
    curve = {"centre": [4, 7], "inner": 2, "outer": 2.5, "from": 250, "to": 390}
    assert "«ring»" in session.run("build", {"tool": "solid", "arguments": {"name": "A", "outline": curve, "z": [0, 1]}})["error"]


def test_text_that_is_not_json_is_said_so(session, blender):
    for arguments in ('{"steps": [{"op": "solid"}}]}', "steps"):
        assert "JSON" in session.run("build", {"tool": "batch", "arguments": arguments})["error"]
    assert "true" in session.run("build", {"tool": "batch", "arguments": {"steps": []}, "context": "forse"})["error"]


def test_the_answer_of_a_solid_is_of_its_mesh(session, blender):
    plain = blender._batch

    def batch(a):
        answer = plain(a)
        for s, r in zip(a["steps"], answer["data"]["results"]) if a.get("atomic") else ():
            r["text"] = s["args"].get("op") or s["op"]
        return answer

    blender._batch = batch
    said = run(session, "build", tool="solid", arguments={"name": "A", "outline": "US12", "z": [0, 1]})
    assert [s["text"] for s in said["steps"]] == ["set_geometry"]


def test_slips_that_have_one_meaning(session, blender):
    cube = {"action": "create", "kind": "cube", "name": "Muro"}
    made = sent(session, blender, {"tool": "batch", "arguments": {"epoch": "Fase II", "steps": [{"op": "object", "args": cube}]}})
    assert made[0]["args"]["collection"] == "Fase II"
    assert sent(session, blender, {"tool": "batch", "arguments": json.dumps({"steps": [{"op": "object", "args": {**cube, "name": "Due"}}]})})[0]["args"]["name"] == "Due"
    one = sent(session, blender, {"tool": "batch", "arguments": {"steps": [
        {"op": "rename", "args": {"object": "Muro", "name": "Muro nord"}},
        {"op": "boolean", "args": {"objects": "Muro nord", "other": "Due", "mode": "DIFFERENCE"}},
        {"op": "delete", "args": {"objects": "Muro nord"}}]}})
    assert [(s["op"], s["args"].get("action") or s["args"]["op"]) for s in one] == [("object", "rename"), ("mesh_edit", "boolean"), ("object", "delete")]
    assert one[0]["args"]["objects"] == ["Muro"] and one[1]["args"]["mode"] == "difference"


def test_what_is_read_for_its_meaning_is_judged_all_the_same(session, blender):
    for call in ({"tool": "batch", "arguments": {"steps": [{"op": "delete", "args": {"objects": "US12"}}]}},
                 {"tool": "batch", "arguments": {"epoch": "Fase II", "steps": [{"op": "rename", "args": {"object": "Cubo utente", "name": "x"}}]}},
                 {"tool": "object", "arguments": '{"action": "delete", "objects": ["US*"]}'}):
        assert "sola lettura" in session.run("build", call)["error"]
    assert not blender.sent
    assert "error" in session.run("build", {"tool": "batch", "epoch": "Fase I", "arguments": {"epoch": "Fase II", "steps": [
        {"op": "object", "args": {"action": "create", "kind": "cube", "name": "A"}}]}})


def test_the_fields_are_in_the_description():
    text = next(d for n, d, _ in recon_tools._offered() if n == "build")
    for part in ("rename(objects, name", "boolean(objects, other", "drape(objects, surface", "solid", "surface", "apply(objects, name)"):
        assert part in text, part


def test_a_whole_proposed_as_the_missing_part_is_said(session, blender):
    """Its box holds all the remains it completes: either it is the whole, or it is built through them. Refused once: the box may be
    around the remains without touching them, and then the same proposal again is taken, with the doubt said."""
    from ppg_blender_em.recon import Ledger

    for name, (low, high), part, warned, how in (
            ("Tutto", (0, 2.4), "missing", True, "completes"), ("Sopra", (0.8, 2.4), "missing", False, "completes"),
            ("Intero", (0, 2.4), "whole", False, "completes"), ("Appoggiato", (0, 2.4), "missing", True, "rests_on")):
        blender.shapes[name] = box((4, 0.6, high - low), (3, 1.3, (low + high) / 2))
        run(session, "build", tool="object", arguments={"action": "create", "kind": "cube", "name": name})
        call = dict(name=name, **{how: ["1.US12"]}, method="prova", objects=[name], part=part, epoch="Fase II")
        if warned:
            before = len(Ledger(blender.folders).all())
            error = session.run("recon_propose", call)["error"]
            assert "whole" in error and "0.8" in error and len(Ledger(blender.folders).all()) == before
        said = run(session, "recon_propose", **call)
        assert any("whole" in w for w in said["warnings"]) is warned, name


ROOMS = rectangle(0, 0, 8, 5).difference(shapely.union_all([rectangle(0.6, 0.6, 3.7, 4.4), rectangle(4.3, 0.6, 7.4, 4.4)]))


def stands(session, blender, name, plan, low, high, batter=(0, 0)):
    """An object built in this request, with this shape."""
    run(session, "build", tool="object", arguments={"action": "create", "kind": "cube", "name": name}, epoch="Fase II")
    v, f = recon_shapes.prism(plan, low, high, batter)
    blender.shapes[name] = np.asarray(v, float), np.asarray([t for face in f for t in triangles(np.asarray(v), face)]), np.eye(4)


FULL = rectangle(0, 0, 8, 5)
FILLS = {  # name: (the objects - plan, bottom, top -, the rooms filled)
    "Torre piena": ([(FULL, 0.8, 4)], 2),
    "Alzato": ([(ROOMS, 0.8, 4)], 0),
    "Metà piena": ([(FULL.difference(rectangle(0.6, 0.6, 3.7, 4.4)), 0.8, 4)], 1),
    "Un tramezzo in più": ([(ROOMS.union(rectangle(0.6, 2, 3.7, 2.6)), 0.8, 4)], 1),
    "Vani poco più stretti": ([(ROOMS.buffer(0.05, join_style="mitre"), 0.8, 4)], 0),
    "Muri e solaio": ([(ROOMS, 0.8, 4), (FULL, 4, 4.3)], 0),  # its shape says it
    "Muri e tetto": ([(ROOMS, 0.8, 4), (FULL, 4, 6)], 0),  # its name
    "Due blocchi": ([(rectangle(0, 0, 4, 5), 0.8, 4), (rectangle(4, 0, 8, 5), 0.8, 4)], 2),
    "Altrove": ([(rectangle(20, 0, 28, 5), 0.8, 4)], 0)}


@pytest.mark.parametrize("name", FILLS)
def test_a_proposal_that_fills_the_rooms_is_said(session, blender, name):
    """A model that copies the corners of a plan loses its rooms. Said to it once, so that it can mend it; then on the card: the user may
    want it so."""
    from ppg_blender_em.recon import Ledger

    made, rooms = FILLS[name]
    put(blender, "US12", ROOMS, 0, 0.8)
    names = [f"{name} {k}" if k == 0 or "tetto" not in name else f"Tetto {k}" for k in range(len(made))]
    for n, (plan, low, high) in zip(names, made):
        stands(session, blender, n, plan, low, high)
    call = dict(name="Elevato", completes=["1.US12"], method="prova", objects=names, epoch="Fase II")
    if rooms:
        error = session.run("recon_propose", call)["error"]
        assert ("riempie 2 vani della pianta di 1.US12" if rooms == 2 else "riempie 1 vano della pianta di 1.US12") in error
        assert "outline" in error and "US12" in error and not Ledger(blender.folders).all()
    said = run(session, "recon_propose", **call)
    card = Ledger(blender.folders).all()[0]
    assert [w for w in card.warnings if "Riempie 2 vani" in w or "vano della" in w] == [w for w in said["warnings"] if "Riempie 2 vani" in w or "vano della" in w]
    assert len([w for w in card.warnings if "Riempie 2 vani" in w or "vano della" in w]) == bool(rooms)
    # the relations worked out again leave it there
    recon.choose(card, session.matrix, blender.folders)
    assert any("Riempie" in w for w in Ledger(blender.folders).all()[0].warnings) is bool(rooms)


def test_shapes_that_are_to_cover_the_rooms(session, blender):
    """Floors, roofs and fills: their name says it, or that of the proposal, or the shape, thin or narrower going up."""
    put(blender, "US12", ROOMS, 0, 0.8)
    for title, name, high, batter in (("Copertura della torre", "Parte", 3, 0), ("Riempimento", "Strati", 3, 0), ("Parte alta", "Cupola", 3, 0),
                                      ("Roof", "Part", 3, 0), ("Parte alta", "Cuspide", 2.8, 50), ("Parte alta", "Lastra", 1.2, 0)):
        stands(session, blender, name, FULL, 0.8, high, (batter, 0))
        said = run(session, "recon_propose", name=title, completes=["1.US12"], method="prova", objects=[name], epoch="Fase II")
        assert not any("Riempie" in w for w in said["warnings"]), name
        blender.user(lambda state: state["objects"].pop(name))


def test_the_whole_tower_filled_through_the_remains(session, blender):
    """Both doubts are told at once, and the proposal as it is goes on."""
    put(blender, "US12", ROOMS, 0, 0.8)
    stands(session, blender, "Torre", FULL, 0, 4)
    call = dict(name="Torre", completes=["1.US12"], method="prova", objects=["Torre"], epoch="Fase II")
    error = session.run("recon_propose", call)["error"]
    assert "part=whole" in error and "riempie 2 vani" in error
    assert len([w for w in run(session, "recon_propose", **call)["warnings"] if "Riempie 2 vani" in w or "part=whole" in w]) == 2


def test_a_surface_fills_no_room(session, blender):
    """An ancient ground laid over a mound goes across the hole of a layer: it has no inside, however high it climbs."""
    put(blender, "US12", ROOMS, 0, 0.8)
    run(session, "build", tool="object", arguments={"action": "create", "kind": "cube", "name": "Piano antico"}, epoch="Fase II")
    v, f = recon_shapes.sheet(FULL, 0.5)
    v = np.asarray(v, float)
    v[:, 2] = np.where(v[:, 0] < 0.5, 0.8, 2.0)
    blender.shapes["Piano antico"] = v, np.asarray([t for face in f for t in triangles(v, face)]), np.eye(4)
    said = run(session, "recon_propose", name="Piano antico", completes=["1.US12"], method="prova", objects=["Piano antico"], epoch="Fase II")
    assert not any("iempie" in w for w in said["warnings"])


COVERS = ("Tetto della torre", "Copertura", "Solaio", "Pavimento 1", "Volta", "Cupola", "Riempimento dei vani", "Terrapieno", "Massicciata", "Roof", "Tower roof",
          "Floor", "Floor 2", "Stone floor", "Floor of the tower", "Ceiling", "Vault", "Dome", "Slab", "Backfill", "Paving", "roof_2")
WALLS = ("Domestic building", "Domus", "Rubble wall", "Platform", "Filled tower", "Fill", "First floor", "Second floor", "Ground floor", "Upper floor", "Wall floor 1",
         "Tower floor", "Floor wall", "Piattaforma", "Muro coperto", "Torre", "Recovered wall", "Discovery", "Volterra", "Tettonica", "Pavimentale", "Infilled wall", "1st floor")


@pytest.mark.parametrize("name, yes", [*((n, True) for n in COVERS), *((n, False) for n in WALLS)])
def test_the_words_for_what_covers_a_room(name, yes):
    from ppg_blender_em import recon_rooms

    assert recon_rooms.covers(name) is yes and recon_rooms.covers(name.upper()) is yes


def test_a_block_in_thin_courses_is_a_block(session, blender):
    """Each course is as thin as a floor: it is the stack that fills the rooms. Floors with air between them do not, nor a roof in steps."""
    put(blender, "US12", ROOMS, 0, 0.8)

    def said(title, made):
        for n, (plan, low, high) in made.items():
            stands(session, blender, n, plan, low, high)
        call = dict(name=title, completes=["1.US12"], method="prova", objects=[*made], epoch="Fase II")
        answer = session.run("recon_propose", call)
        for n in made:
            blender.user(lambda state, n=n: state["objects"].pop(n))
        return answer.get("error", "")

    courses = {f"Filare {k}": (FULL, 0.8 + 0.3 * k, 1.1 + 0.3 * k) for k in range(6)}
    assert "riempie 2 vani" in said("Blocco", courses)
    half = {f"Corso {k}": (rectangle(0, 0, 4, 5), 0.8 + 0.3 * k, 1.09 + 0.3 * k) for k in range(6)}  # with a joint
    assert "riempie 1 vano" in said("Metà", half)
    bond = {f"{k}{side}": (rectangle(a, 0, b, 5), 0.8 + 0.3 * k, 1.1 + 0.3 * k) for k in range(6) for side, a, b in (("a", 0, 2 + 4 * (k % 2)), ("b", 2 + 4 * (k % 2), 8))}
    assert "riempie 2 vani" in said("Conci", bond)
    assert not said("Piani", {f"Piano {k}": (FULL, 0.8 + 2 * k, 1.1 + 2 * k) for k in range(3)})
    assert not said("Gradoni", {f"Giro {k}": (FULL.buffer(-0.6 * k, join_style="mitre"), 0.8 + 0.3 * k, 1.1 + 0.3 * k) for k in range(4)})


def test_a_proposal_deleted_to_be_made_again_leaves_no_card(session, blender):
    """The model takes away what it had proposed and builds it under another name: one card, not one more with nothing in Blender."""
    from ppg_blender_em.recon import Ledger, live

    def made(name, **more):
        run(session, "build", tool="solid", arguments={"name": name, "outline": "US12", "z": [0.8, 2]}, epoch="Fase II")
        return run(session, "recon_propose", **{"name": name, "completes": ["1.US12"], "method": "prova", "objects": [name], "epoch": "Fase II", **more})

    def cards():
        return [p.name for p in Ledger(blender.folders).all() if live(p)]

    made("Prima")
    made("Altra")
    blender.user(lambda state: state["objects"].pop("Altra"))  # by the user: its card stays, and says so
    run(session, "build", tool="delete", arguments={"objects": ["Prima"]})
    made("Di US13", completes=["1.US13"])  # of something else
    assert cards() == ["Prima", "Altra", "Di US13"]
    said = made("Seconda")
    assert cards() == ["Altra", "Di US13", "Seconda"] and said["replaces"] == ["Prima"]
    assert not any("Prima" in w for w in said["warnings"])  # it does not remain in Blender


# -- stretches that touch -----------------------------------------------------------------------------

TOUCHING = {
    "at a corner": MultiPolygon([rectangle(0, 0, 2, 1), rectangle(2, 1, 4, 2)]),
    "a room and a wall at its corner": MultiPolygon([ROOM, rectangle(6, 5, 7, 8)]),
    "three at one corner": MultiPolygon([rectangle(0, 0, 1, 1), rectangle(1, 1, 2, 2), Polygon([(1, 1), (2, 0.5), (2, 1)])]),
    "one stretch pinched at a corner": MultiPolygon([Polygon([(0, 0), (1, 0), (1, 1), (2, 1), (2, 2), (1, 2), (1 - 1e-7, 1 + 1e-7), (0, 1)])]),
    "one stretch pinched at a side": MultiPolygon([Polygon([(0, 0), (3, 0), (3, 1), (2, 1), (1.5, 1e-7), (1, 1), (0, 1)])]),
}


@pytest.mark.parametrize("what", TOUCHING)
def test_stretches_that_touch_share_no_corner(what):
    """Blender's boolean welds corners at one place: two bodies that touched there would share an edge of four faces,
    and the solid cut would not be closed. They are kept a hair apart."""
    plan = TOUCHING[what]
    v, f = recon_shapes.prism(plan, 0.0, 2.0)
    mesh = solid((v, f))
    bodies = mesh.split(only_watertight=False)
    assert len(bodies) >= len(plan.geoms) and all(b.is_watertight for b in bodies)
    from scipy.spatial import cKDTree

    assert not cKDTree(np.asarray(v)).query_pairs(1e-5)  # no two corners at one place
    assert mesh.volume == pytest.approx(2 * plan.area, rel=1e-3)


def _cut(solver=None):
    return {"steps": [{"op": "solid", "args": {"name": "Muro", "outline": "US12", "z": [0.8, 2.4]}},
                      {"op": "object", "args": {"action": "create", "kind": "cube", "name": "Taglio", "location": [2, 1.3, 2], "options": {"size": 1}}},
                      {"op": "mesh_edit", "args": {"op": "boolean", "objects": ["Muro"], "other": "Taglio", "mode": "difference",
                                                   **({"solver": solver} if solver else {})}}]}


@pytest.mark.parametrize("solver, other", [(None, "MANIFOLD"), ("EXACT", "MANIFOLD"), ("MANIFOLD", "EXACT")])
def test_a_boolean_that_leaves_a_solid_open_is_said(session, blender, solver, other):
    """Its volume would not be measured: the answer says so at once, and which solver to try."""
    blender.opened = {"Muro"}
    said = run(session, "build", tool="batch", arguments=_cut(solver), epoch="Fase II")
    warning = " ".join(said.get("warnings", []))
    assert "Muro" in warning and other in warning and "undo" in warning


def test_a_boolean_that_leaves_a_solid_closed_says_nothing(session, blender):
    said = run(session, "build", tool="batch", arguments=_cut(), epoch="Fase II")
    assert "warnings" not in said


def test_the_solvers_of_a_boolean_are_in_the_description():
    build = next(d for n, d, _ in recon_tools._offered() if n == "build")
    assert "MANIFOLD" in build and "closed" in build


# -- the options of a primitive, by the names a model knows --------------------------------------------

@pytest.mark.parametrize("kind, given, sent", [
    ("cone", {"radius": 1, "top_radius": 0.2, "height": 3, "segments": 16}, {"radius1": 1, "radius2": 0.2, "depth": 3, "vertices": 16}),
    ("cone", {"bottom_radius": 1, "radius_top": 0}, {"radius1": 1, "radius2": 0}),
    ("cylinder", {"radius": 0.3, "height": 2, "segments": 12}, {"radius": 0.3, "depth": 2, "vertices": 12}),
    ("sphere", {"radius": 1, "vertices": 24, "rings": 12}, {"radius": 1, "segments": 24, "ring_count": 12}),
    ("circle", {"radius": 1, "segments": 8}, {"radius": 1, "vertices": 8}),
    ("cone", {"radius1": 1, "radius2": 0.5, "depth": 2}, {"radius1": 1, "radius2": 0.5, "depth": 2}),
])
def test_the_options_of_a_primitive_by_their_usual_names(session, blender, kind, given, sent):
    run(session, "build", tool="object", arguments={"action": "create", "kind": kind, "name": "P", "options": given}, epoch="Fase II")
    create = next(s for s in blender.sent if s["op"] == "object" and s["args"]["action"] == "create")
    assert create["args"]["options"] == sent


def test_an_option_given_twice_is_refused(session, blender):
    error = session.run("build", {"tool": "object", "arguments": {"action": "create", "kind": "cone", "name": "P",
                                                                  "options": {"radius": 1, "radius1": 2}}})["error"]
    assert "radius1" in error and not blender.sent


def test_the_options_of_the_primitives_are_in_the_description():
    build = next(d for n, d, _ in recon_tools._offered() if n == "build")
    assert "radius1" in build and "ring_count" in build and "top_radius" in build


# -- an oval ring ------------------------------------------------------------------------------------

def _ellipse_perimeter(a, b):
    h = ((a - b) / (a + b)) ** 2
    return math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))


@pytest.mark.parametrize("azimuth", [90, 60, 0, 120])
def test_an_oval_ring_of_constant_thickness(session, blender, azimuth):
    """The outer face an ellipse, the long axis to the bearing given (from north, clockwise), the wall as thick all round."""
    oval = {"centre": [3, 4], "axes": [7.5, 5.0], "azimuth": azimuth, "thickness": 0.8}
    said = run(session, "build", tool="solid", arguments={"name": "Anello", "oval": oval, "z": [10.0, 18.0]}, epoch="Fase II")
    create, geometry, _ = steps(blender)
    v = np.add(geometry["args"]["verts"], create["args"]["location"])
    mesh = solid((v.tolist(), geometry["args"]["faces"]))
    area = _ellipse_perimeter(7.5, 5.0) * 0.8 - math.pi * 0.8**2
    assert mesh.is_watertight and mesh.volume == pytest.approx(area * 8.0, rel=5e-3) and said["created"] == ["Anello"]
    way = np.array([math.sin(math.radians(azimuth)), math.cos(math.radians(azimuth))])
    flat = v[:, :2] - (3, 4)
    assert np.abs(flat @ way).max() == pytest.approx(7.5, abs=0.01) and np.abs(flat @ np.array([way[1], -way[0]])).max() == pytest.approx(5.0, abs=0.01)
    inner = np.hypot(*flat.T).min()
    assert inner == pytest.approx(4.2, abs=0.02)


@pytest.mark.parametrize("oval, says", [({"centre": [0, 0], "axes": [5, 4], "azimuth": 0, "thickness": 4}, "thickness"),
                                        ({"centre": [0, 0], "axes": [5], "azimuth": 0, "thickness": 1}, "axes"),
                                        ({"centre": [0, 0], "axes": [5, 4], "thickness": 1}, "azimuth")])
def test_an_oval_that_cannot_be_made(session, blender, oval, says):
    assert says in session.run("build", {"tool": "solid", "arguments": {"name": "A", "oval": oval, "z": [0, 1]}})["error"] and not blender.sent


def test_a_full_oval_without_thickness(session, blender):
    run(session, "build", tool="solid", arguments={"name": "Piatto", "oval": {"centre": [0, 0], "axes": [2, 1], "azimuth": 90}, "z": [0, 1]})
    create, geometry, _ = steps(blender)
    mesh = solid((np.add(geometry["args"]["verts"], create["args"]["location"]).tolist(), geometry["args"]["faces"]))
    assert mesh.is_watertight and mesh.volume == pytest.approx(math.pi * 2, rel=5e-3)


# -- a top that slopes or follows the ground ----------------------------------------------------------

WALL = [[1, 0], [9, 0], [9, 1], [1, 1]]


def _made(blender):
    create, geometry, *_ = steps(blender)
    v = np.add(geometry["args"]["verts"], create["args"]["location"])
    return v, solid((v.tolist(), geometry["args"]["faces"]))


def test_a_top_that_rises_along_a_line(session, blender):
    top = {"along": [[1, 0.5, 2.0], [9, 0.5, 4.0]]}
    run(session, "build", tool="solid", arguments={"name": "Spalletta", "outline": WALL, "z": [0, 3], "top": top}, epoch="Fase II")
    v, mesh = _made(blender)
    assert mesh.is_watertight and mesh.volume == pytest.approx(8 * 1 * 3.0, rel=1e-6)
    up = v[v[:, 2] > 0]
    assert up[:, 2] == pytest.approx(2.0 + (up[:, 0] - 1) * 0.25)


def test_a_top_on_a_plane_of_three_points(session, blender):
    top = {"plane": [[0, 0, 2], [10, 0, 2], [0, 10, 4]]}  # level along x, up 0.2 m a metre to the north
    run(session, "build", tool="solid", arguments={"name": "Recinto", "outline": WALL, "z": [0, 3], "top": top}, epoch="Fase II")
    v, mesh = _made(blender)
    assert mesh.is_watertight and mesh.volume == pytest.approx(8 * 2.1, rel=1e-6)


def test_a_top_that_follows_the_ground(session, blender):
    """2 m above the survey, a tent here: its ridge at x 5 is followed, also between the corners of the plan."""
    xs = np.linspace(0, 10, 21)
    grid = np.array([[x, y, 1 - abs(x - 5) * 0.2] for x in xs for y in (-5, 5)])
    faces = [[2 * k, 2 * k + 2, 2 * k + 3] for k in range(20)] + [[2 * k, 2 * k + 3, 2 * k + 1] for k in range(20)]
    blender.shapes["Rilievo"] = (grid, np.array(faces), np.eye(4))
    top = {"over": ["Rilievo"], "offset": 2.0}
    said = run(session, "build", tool="solid", arguments={"name": "Recinto", "outline": WALL, "z": [-1, 2], "top": top}, epoch="Fase II")
    v, mesh = _made(blender)
    up = v[v[:, 2] > -1]
    assert mesh.is_watertight and up[:, 2] == pytest.approx(3 - np.abs(up[:, 0] - 5) * 0.2, abs=1e-6)
    assert up[:, 2].max() == pytest.approx(3.0)
    assert "Recinto" not in " ".join(said.get("notes", []))  # every corner has the ground below


def test_a_top_off_the_ground_is_said(session, blender):
    blender.shapes["Rilievo"] = (np.array([[0, -5, 0], [5, -5, 0], [5, 5, 0], [0, 5, 0]]), np.array([[0, 1, 2], [0, 2, 3]]), np.eye(4))
    said = run(session, "build", tool="solid", arguments={"name": "Recinto", "outline": WALL, "z": [-1, 2.5],
                                                          "top": {"over": ["Rilievo"], "offset": 1.0}}, epoch="Fase II")
    v, mesh = _made(blender)
    assert mesh.is_watertight and {*np.round(v[v[:, 2] > -1][:, 2], 6)} == {1.0, 2.5}
    assert "Recinto" in " ".join(said["notes"]) and "2.5" in " ".join(said["notes"])


@pytest.mark.parametrize("top, says", [({"along": [[0, 0, 1]]}, "along"), ({"plane": [[0, 0, 1], [1, 1, 1], [2, 2, 1]]}, "plane"),
                                       ({"along": [[1, 0.5, -3], [9, 0.5, 4]]}, "z = 0"), ({"over": ["nessuno"]}, "nessuno"),
                                       ({"slope": 3}, "along")])
def test_a_top_that_cannot_be_made(session, blender, top, says):
    error = session.run("build", {"tool": "solid", "arguments": {"name": "A", "outline": WALL, "z": [0, 3], "top": top}})["error"]
    assert says in error and not blender.sent


def test_a_top_and_a_batter_are_not_together(session, blender):
    error = session.run("build", {"tool": "solid", "arguments": {"name": "A", "outline": WALL, "z": [0, 3], "batter": 5,
                                                                 "top": {"along": [[1, 0.5, 2], [9, 0.5, 3]]}}})["error"]
    assert "batter" in error and "top" in error


def test_the_top_and_the_oval_are_in_the_description():
    build = next(d for n, d, _ in recon_tools._offered() if n == "build")
    assert "oval" in build and "top" in build and "along" in build and "over" in build


def test_the_plan_of_a_proxy_is_worked_out_once(monkeypatch):
    made = []
    monkeypatch.setattr(recon_shapes.recon_batter, "Remains", lambda *a, real=recon_shapes.recon_batter.Remains: made.append(1) or real(*a))
    v, f, _ = box()
    v = np.asarray(v, float) + [11.3, 0, 0]  # of no other test
    f = [t for face in f for t in triangles(v, list(face))]
    recon_shapes.standing(v, f), recon_shapes.standing(v.copy(), [*f], 0.5)
    assert len(made) == 1
    taller = v * [1, 1, 2]
    assert recon_shapes.standing(taller, f)[2].high == pytest.approx(v[:, 2].max() * 2) and len(made) == 2  # another shape, not the one of before
    for k in range(recon_shapes.KEPT + 3):
        recon_shapes.standing(v + [k + 20, 0, 0], f)
    recon_shapes.standing(v, f)
    assert len(made) == recon_shapes.KEPT + 6
