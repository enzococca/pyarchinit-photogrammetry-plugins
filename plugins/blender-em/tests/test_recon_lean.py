"""A tower that leans: what is said of it, the solid that goes on upright or follows its axis, which only the user chooses."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest
import shapely
from shapely.affinity import translate
from shapely.geometry import box as rectangle
from test_recon_batter import OVAL, ROUND, TAN, WALLS, leaned, leans, mesh, oval, relief, seen_from_above, wall
import test_recon_shapes
from test_recon_shapes import box, built, recess, run, solid

from ppg_blender_em import recon_batter, recon_guard, recon_shapes, scene

blender, session = test_recon_shapes.blender, test_recon_shapes.session  # the fixtures

LEAN = dict(outline="US12", z=[2.0, 5.0], batter=5)
ASK = "Alza la torre fino a 5 m e falle seguire l'inclinazione dei resti"
SAID = [ASK, "Completa la torre e segui i resti", "Segui i resti per la pianta", "Keep the tilt out of it", "Mantieni la pendenza zero", "È sbagliato seguire l'inclinazione",
        "Aggiungi due finestre regolari", "Con merli regolari", "Sì", "Sì, come i resti", "Raddrizza i lati e falla pendere come i resti", "make it lean", ""]


def tower(blender, axis=7.5, batter=5, towards=0.0, plan=OVAL):
    """US12 becomes the first two metres of a tower that leans."""
    v, f = leaned(recon_shapes.prism(plan, 0.0, 2.0, (batter, 0)), axis, towards)
    scene.write_proxy_glb(blender.folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
    blender.shapes["US12"] = v, f, np.eye(4)


def props(blender, key="ppg_axis"):
    return [json.loads(s["args"]["props"][key]) for s in blender.sent if s["op"] == "object" and s["args"]["action"] == "custom_props" and key in s["args"].get("props", {})]


def middle(points, z):
    flat = np.asarray(points)[np.isclose(np.asarray(points)[:, 2], z, atol=1e-3)][:, :2]
    return (flat.min(0) + flat.max(0)) / 2


def test_a_solid_that_follows_the_axis_is_the_same_put_aside():
    """Level by level: the plan at the start is the one given, every section is that of the upright one, and the volume is the same."""
    upright = recon_shapes.prism(OVAL, 1.0, 4.0, (5, 2))
    way = recon_batter.Lean(7.5, 60.0, False).way()
    aside = recon_shapes.sheared(upright, way, 1.0)
    assert np.hypot(*way) == pytest.approx(TAN(7.5)) and way[1] / way[0] == pytest.approx(TAN(30))
    assert solid(aside).is_watertight and solid(aside).volume == pytest.approx(solid(upright).volume, rel=1e-9)
    for z in (1.0005, 2.5, 3.9):
        a, b = (recon_batter.section(*mesh(s), z) for s in (upright, aside))
        assert b.symmetric_difference(translate(a, *(way * (z - 1.0)))).area < 1e-3 and b.area == pytest.approx(a.area, rel=1e-5)


def test_the_plan_says_how_it_leans(session, blender):
    tower(blender)
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert told["axis"]["lean_deg"] == pytest.approx(7.5, abs=0.3) and told["axis"]["towards_deg"] == pytest.approx(90, abs=2)  # from north, clockwise
    for text in ("pende di circa 8 gradi verso est", "scarpa 5 gradi", "diritto", "pulsante «Segui l'asse dei resti»", "l'utente", "non sei tu"):
        assert text in told["axis"]["says"], text
    assert told["batter"]["outer_deg"] == pytest.approx(5, abs=0.3) and told["batter"]["inner_deg"] == pytest.approx(0, abs=0.3)
    assert told["raise_with"] == {"outline": "US12", "batter": [told["batter"]["outer_deg"], told["batter"]["inner_deg"]]}
    tower(blender, axis=13, batter=0, towards=90)  # more than twenty degrees between two faces are not a ruin of their own
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert "13 gradi verso nord; senza scarpa" in told["axis"]["says"] and "raise_with" not in told
    assert told["axis"]["towards_deg"] % 360 == pytest.approx(0, abs=2) or told["axis"]["towards_deg"] == pytest.approx(360, abs=2)
    tower(blender, axis=0)
    assert "axis" not in run(session, "measure", action="plan", objects=["US12"])["plans"][0]


def chose(session, blender, what="lean", *objects):
    """The button of the card: the solids made again as the user chose. Returns the answer, and the shape of the last one."""
    blender.sent.clear()
    return session.rebuild(list(objects or ["Rialzo"]), what), built(blender)


def put(blender, found, name="US12"):
    """``name`` becomes the solid the program makes of a survey."""
    v, f = found
    v = v - [0, 0, v[:, 2].min()]
    scene.write_proxy_glb(blender.folders.proxies / f"{name}.glb", name, v, f, (0, 0, 0))
    blender.shapes[name] = v, f, np.eye(4)


def test_a_lean_that_may_be_batter_is_told_as_it_is(session, blender):
    put(blender, seen_from_above(recon_shapes.prism(WALLS["L"], 0.0, 2.5), 7.5, towards=0.001 + 45))
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert "pende fra 4 e 8 gradi verso nord-est; dal rilievo non si distingue la pendenza dalla scarpa" in told["axis"]["says"]
    assert "raise_with" not in told and "non si distingue" in told["batter"]["outer_deg"] and told["axis"]["lean_deg"] == pytest.approx([4, 7.5], abs=0.4)
    said = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [2.5, 5.0]}, epoch="Fase II")
    assert any("diritto: i resti pendono fra 4 e 8 gradi verso nord-est" in n and "non dice di quanto" in n and "pulsante" not in n for n in said["notes"])
    mark, = props(blender)
    assert mark["follows"] is False and mark["least"] == pytest.approx(4, abs=0.4) and not recon_guard.to_follow(mark)  # no button
    assert "ppg_call" not in blender.objects["Rialzo"]["props"]
    with pytest.raises(recon_guard.Refused, match="Nessun solido"):
        session.rebuild(["Rialzo"], "lean")


def test_the_sides_of_a_cut_are_told_as_such(session, blender):
    """Drawn on the edge of the top, the outline gives upright sides to a tower that leans by 7.8 degrees."""
    shape = recon_shapes.prism(OVAL, 0.0, 2.5, (5, 0))
    crest = recon_batter.Remains(*leaned(shape, 7.8)).at(2.5)
    put(blender, relief(lambda x, y: np.where(shapely.contains_xy(crest, x, y), 2.5, 0.0), within=crest))
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    text = told["batter"]["outer_deg"]
    assert "i lati di questo proxy sono verticali perché è stato tagliato su un contorno: scarpa e pendenza non si leggono da qui" in text and "utente" in text
    assert {*told["batter"]} == {"outer_deg"} and "axis" not in told and "raise_with" not in told


def test_an_inner_face_that_cannot_be_told_is_raised_upright(session, blender):
    put(blender, relief(lambda x, y: wall(x, y, 2.0, 8), within=oval(4.3, 4.3)))
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert "maglie" in told["batter"]["inner_deg"] and told["raise_with"]["batter"] == [pytest.approx(8, abs=0.5), 0]


def test_it_is_raised_upright_and_said(session, blender):
    from ppg_blender_em.recon import Ledger

    tower(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN}, epoch="Fase II")
    points, _ = built(blender)
    assert set(np.round(leans(built(blender), 2e-5), 1)) == {0.0, 5.0} and middle(points, 2) == pytest.approx(middle(points, 5), abs=0.01)
    assert middle(points, 2)[0] == pytest.approx(2 * TAN(7.5), abs=0.02)  # on the top of the remains
    note = next(n for n in said["notes"] if "diritto" in n)
    for text in ("«Rialzo»", "pendono di circa 8 gradi verso est", "l'utente", "pulsante «Segui l'asse dei resti»", "non sei tu"):
        assert text in note, text
    assert json.loads(blender.objects["Rialzo"]["props"]["ppg_call"]) == {"tool": "solid", "arguments": {"name": "Rialzo", **LEAN}}
    mark, = props(blender)
    assert mark["follows"] is False and mark["degrees"] == pytest.approx(7.5, abs=0.3) and mark["towards"] == pytest.approx(90, abs=2)
    blender.shapes["Rialzo"] = box(at=(40, 0, 0))
    given = run(session, "recon_propose", name="Torre", completes=["1.US12"], method="prova", epoch="Fase II")
    assert given["axis"] == [mark] == Ledger(blender.folders).all()[-1].axis


def test_the_model_never_makes_it_lean(session, blender):
    """Whatever the request says: the answer tells of the button of the card, the only way to it."""
    tower(blender)
    for request in SAID:
        session.request = request
        for lean in (True, [6, 45], 1):
            error = session.run("build", {"tool": "solid", "arguments": {"name": "Rialzo", **LEAN, "lean": lean}, "epoch": "Fase II"})["error"]
            assert "soltanto l'utente" in error and "«Segui l'asse dei resti»" in error and "pulsante" in error and not blender.sent, (request, lean)


def test_it_follows_the_axis_when_the_user_presses_the_button(session, blender):
    tower(blender)
    run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN}, epoch="Fase II")
    upright = built(blender)
    made, (points, _) = chose(session, blender)
    assert made["rebuilt"] == ["Rialzo"] and made["axis"] == [props(blender)[-1]] and made["measures"]["height_m"]
    assert middle(points, 5)[0] - middle(points, 2)[0] == pytest.approx(3 * TAN(7.5), abs=0.04) and abs(middle(points, 5)[1] - middle(points, 2)[1]) < 0.04
    assert middle(points, 2) == pytest.approx(middle(upright[0], 2), abs=1e-6) and middle(points, 2)[0] == pytest.approx(2 * TAN(7.5), abs=0.02)
    mark = props(blender)[-1]
    assert mark["follows"] is True and mark["by"] == "user" and "Segue l'inclinazione dei resti" in recon_guard.leaning_axis(mark) and "scelta dell'utente" in recon_guard.leaning_axis(mark)
    assert "ppg_call" not in blender.objects["Rialzo"]["props"] and [s["args"]["action"] for s in blender.sent if s["op"] == "object"][0] == "transform"
    assert not any(s["args"].get("action") == "create" for s in blender.sent)  # the same object, as a retouch
    with pytest.raises(recon_guard.Refused, match="Nessun solido"):
        session.rebuild(["Rialzo"], "lean")  # done already


def test_the_plan_below_the_top_goes_along_the_axis(session, blender):
    """A tower made again from its foot, or a phase higher up: the plan is that of the top of the remains, put back, or on, as they lean."""
    tower(blender)
    run(session, "build", tool="batch", epoch="Fase II", arguments={"steps": [{"op": "solid", "args": {"name": n, "outline": "US12", "z": z, "batter": 5}}
                                                                              for n, z in (("Tutta", [0, 3]), ("Sopra", [4, 6]))]})
    chose(session, blender, "lean", "Tutta", "Sopra")
    made = {}
    for create, geometry in zip(blender.sent, blender.sent[1:]):
        if geometry["args"].get("op") == "set_geometry":
            made[create["args"]["objects"][0]] = np.add(geometry["args"]["verts"], create["args"]["location"])
    for name, z in (("Tutta", 0), ("Tutta", 3), ("Sopra", 4), ("Sopra", 6)):
        assert middle(made[name], z)[0] == pytest.approx(z * TAN(7.5), abs=0.05), (name, z)


def test_no_lean_by_its_measures(session, blender):
    """There is no button for a lean the survey does not give, and the model cannot."""
    ring = {"centre": [0, 0], "inner": 2, "outer": 3, "from": 0, "to": 360}
    for arguments in ({"ring": ring, "z": [1, 3], "lean": [10, 0]}, {"outline": [[-1, -1], [1, -1], [1, 1], [-1, 1]], "z": [1, 3], "lean": True},
                      {"outline": "US13", "z": [0.5, 3], "lean": True}, {"ring": ring, "z": [1, 3], "lean": 5}):
        assert "soltanto l'utente" in session.run("build", {"tool": "solid", "arguments": {"name": "No", **arguments}})["error"]
    assert "lean" in session.run("build", {"tool": "solid", "arguments": {"name": "No", "arch": {"centre": [0, 0, 2], "inner": 1, "outer": 2, "along": [1, 0], "depth": 1},
                                                                          "lean": True}})["error"]
    run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US13", "z": [0.5, 3]}, epoch="Fase II")
    with pytest.raises(recon_guard.Refused, match="Nessun solido"):
        session.rebuild(["Rialzo"], "lean")


def test_the_rooms_of_a_tower_that_follows_are_open(session, blender):
    """Three metres up its room has gone aside by forty centimetres: it is looked for where it is."""
    tower(blender)
    run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN, "z": [2.0, 6.0]}, epoch="Fase II")
    _, (v, f) = chose(session, blender)
    blender.shapes["Rialzo"] = mesh((v, f))[0], mesh((v, f))[1], np.eye(4)
    said = run(session, "recon_propose", name="Torre", completes=["1.US12"], method="prova", epoch="Fase II")
    assert not any("iempie" in w for w in said["warnings"])
    full = mesh(recon_shapes.sheared(recon_shapes.prism(rectangle(-6, -6, 6, 6), 2.0, 6.0), recon_batter.Lean(7.5, 90, False).way(), 2.0))
    blender.shapes["Rialzo"] = *full, np.eye(4)
    session.new_turn()
    assert "iempie 1 vano" in session.run("recon_propose", {"name": "Torre", "completes": ["1.US12"], "method": "prova", "objects": ["Rialzo"], "epoch": "Fase II"})["error"]


# -- what only the user chooses ---------------------------------------------------------------------

def test_a_solid_by_its_measures_over_a_unit_that_leans(session, blender):
    """The same is said as with the name of the unit, and the same marked."""
    tower(blender, plan=ROUND)
    middle_ = [2 * TAN(7.5), 0]
    ring = {"centre": middle_, "inner": 2.8, "outer": 3.8, "from": 0, "to": 360}
    corners = [[middle_[0] + x, y] for x, y in ((-3, -3), (3, -3), (3, 3), (-3, 3))]
    for shape in ({"ring": ring}, {"outline": corners}, {"ring": {**ring, "from": 20, "to": 120}}):
        session.new_turn()
        said = run(session, "build", tool="solid", arguments={"name": f"Rialzo {len(blender.sent)}", **shape, "z": [2.0, 5.0]}, epoch="Fase II")
        note = next(n for n in said["notes"] if "diritto" in n)
        assert "pendono di circa 8 gradi verso est" in note and "Segui l'asse dei resti" in note and props(blender)[-1]["follows"] is False
    for shape, z in (({"ring": {**ring, "centre": [40, 0]}}, [2.0, 5.0]), ({"outline": corners}, [9.0, 12.0])):  # elsewhere, or far above
        assert not any("pendono" in n for n in run(session, "build", tool="solid", arguments={"name": f"Altro {z[0]}", **shape, "z": z}, epoch="Fase II").get("notes", []))
    session.request = ASK
    assert "soltanto l'utente" in session.run("build", {"tool": "solid", "arguments": {"name": "Segue", "ring": ring, "z": [2.0, 5.0], "lean": True}, "epoch": "Fase II"})["error"]
    run(session, "build", tool="solid", arguments={"name": "Segue", "ring": ring, "z": [2.0, 5.0]}, epoch="Fase II")
    _, (points, _) = chose(session, blender, "lean", "Segue")
    assert props(blender)[-1]["follows"] is True and middle(points, 5)[0] - middle(points, 2)[0] == pytest.approx(3 * TAN(7.5), abs=0.04)


def test_the_posts_that_are_not_in_the_plan_are_said(session, blender):
    """One lower than the wall is not at the height of its top; one of eight centimetres is gone when the faces lean."""
    def remains(*posts):
        shapes = [mesh(recon_shapes.prism(p, 0.0, h)) for p, h in ((rectangle(0, 0, 8, 1), 2.0), *posts)]
        first = np.cumsum([0, *(len(v) for v, _ in shapes)])
        v, f = np.concatenate([v for v, _ in shapes]), np.concatenate([f + k for (_, f), k in zip(shapes, first)])
        scene.write_proxy_glb(blender.folders.proxies / "US12.glb", "US12", v, f, (0, 0, 0))
        blender.shapes["US12"] = v, f, np.eye(4)

    remains((rectangle(2, 3, 2.2, 3.2), 1.5), (rectangle(4, 3, 4.2, 3.2), 1.5))
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert "2 " in told["lower"] and "più bass" in told["lower"]
    call = {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [2.0, 4.0]}, "epoch": "Fase II"}
    assert any("2 " in n and "più bass" in n and "utente" in n for n in run(session, "build", **call)["notes"])
    remains((rectangle(2, 3, 2.08, 3.08), 2.0))
    call["arguments"] |= {"name": "Altro", "batter": 3}
    assert any("10 cm" in n and "utente" in n for n in run(session, "build", **call)["notes"])
    remains()
    call["arguments"] |= {"name": "Terzo"}
    assert "lower" not in run(session, "measure", action="plan", objects=["US12"])["plans"][0] and "notes" not in run(session, "build", **call)


def test_a_regular_plan_far_from_the_remains_is_the_users(session, blender):
    """Whatever the request says, the model cannot have it; the button of the card makes it, and the card says who chose."""
    recess(blender)
    call = {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5], "regular": True}, "epoch": "Fase II"}
    for request in (*SAID, "Alza il muro e raddrizza i lati"):
        session.request = request
        error = session.run("build", call)["error"]
        assert "soltanto l'utente" in error and "«Regolarizza la pianta»" in error and "31 cm" in error and not blender.sent, request
    del call["arguments"]["regular"]
    note = run(session, "build", **call)["notes"][0]
    assert "pulsante «Regolarizza la pianta»" in note and len(built(blender)[0]) > 8
    mark = props(blender, "ppg_regular")[-1]
    assert recon_guard.even_button(mark) == "Regolarizza la pianta (sposta fino a 31 cm a N)"
    made, (points, _) = chose(session, blender, "regular")
    assert math.isclose(len(points), 8) and made["regular"][0]["made"] is True and made["regular"][0]["by"] == "user"
    assert "scelta dell'utente" in recon_guard.regularity(made["regular"][0]) and "ppg_call" not in blender.objects["Rialzo"]["props"]


def test_a_bump_may_be_a_fallen_stone(session, blender):
    recess(blender)
    note = run(session, "build", tool="solid", arguments={"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5]}, epoch="Fase II")["notes"][0]
    assert "o una pietra caduta; così le irregolarità dei resti salgono per tutta l'altezza" in note


@pytest.mark.parametrize("name, yes", [
    ("Muro sotto il tetto", False), ("Torre fino alla volta", False), ("Pilastri per la volta", False), ("Muri fino al solaio", False),
    ("Torre senza tetto", False), ("Muro sopra la volta", False), ("Wall under the roof", False), ("Tower up to the vault", False), ("Walls without roof", False),
    ("Wall below the first vault", False), ("Muro sotto il vecchio tetto", False),
    ("Tetto sopra i muri", True), ("Volta del vano 1", True), ("Muri e tetto", True), ("Torre con tetto", True), ("Strato di riempimento", True),
    ("Roof of the tower", True), ("Tetto sotto la cupola", True), ("Vano 2 pavimento", True), ("Layer of infill", True), ("Falda del tetto", True), ("Part of the roof", True)])
def test_a_name_that_only_mentions_a_cover(name, yes):
    from ppg_blender_em import recon_rooms

    assert recon_rooms.covers(name) is yes and recon_rooms.covers(name.replace(" ", "_")) is yes


@pytest.mark.parametrize("by_user", [False, True])
def test_a_button_makes_the_user_s_only_what_the_user_chose(session, blender, monkeypatch, by_user):
    """The call of a solid may say regular=true because the model made a plan regular within its 10 cm: pressing «Segui l'asse dei resti» does
    not make that the user's too, were the remains further off by now. What the marks say the user chose before stays theirs."""
    from test_recon_regular import rough

    tower(blender, plan=rough(OVAL))
    run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN, "regular": True}, epoch="Fase II")
    mark = json.loads(blender.objects["Rialzo"]["props"]["ppg_regular"])
    assert mark["made"] is True and "by" not in mark and json.loads(blender.objects["Rialzo"]["props"]["ppg_call"])["arguments"]["regular"] is True
    if by_user:
        blender.objects["Rialzo"]["props"]["ppg_regular"] = json.dumps({**mark, "by": "user"})
    asked, readers = [], session._readers
    monkeypatch.setattr(session, "_readers", lambda scene, lower, chosen=(): asked.append({*chosen}) or readers(scene, lower, chosen))
    made, _ = chose(session, blender, "lean")
    assert asked == [{"lean", "regular"} if by_user else {"lean"}]
    assert made["axis"][0]["by"] == "user" and made["regular"][0]["made"] is True


def test_a_proposal_keeps_how_its_solids_were_when_proposed(session, blender):
    """Their triangles and their size, of those a button can make again: what a retouch by hand is told by."""
    from ppg_blender_em.recon import Ledger

    tower(blender)
    run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN}, epoch="Fase II")
    run(session, "build", tool="object", arguments={"action": "create", "kind": "cube", "name": "Trave"}, epoch="Fase II")
    asked = dict(name="Torre", type="USVs", method="in continuità", completes=["US12"], objects=["Rialzo", "Trave"])
    session.run("recon_propose", asked)  # it fills the room of the plan: said once
    run(session, "recon_propose", **asked)
    p, = Ledger(blender.folders).all()
    assert p.built == {"Rialzo": [12, [2.0, 1.0, 3.0]]}
    made, _ = chose(session, blender, "lean")
    assert made["built"] == {} and "ppg_call" not in blender.objects["Rialzo"]["props"]
