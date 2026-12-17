"""A tower that leans: what is said of it, the solid that goes on upright or follows its axis, and what the user must have asked."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest
from shapely.affinity import translate
from shapely.geometry import box as rectangle
from test_recon_batter import OVAL, TAN, leaned, leans, mesh
import test_recon_shapes
from test_recon_shapes import box, built, recess, run, solid

from ppg_blender_em import recon_batter, recon_consent, recon_shapes, scene

blender, session = test_recon_shapes.blender, test_recon_shapes.session  # the fixtures

LEAN = dict(outline="US12", z=[2.0, 5.0], batter=5)
ASK = "Alza la torre fino a 5 m e falle seguire l'inclinazione dei resti"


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
    way = recon_batter.Lean(7.5, 30.0, False).way()
    aside = recon_shapes.sheared(upright, way, 1.0)
    assert np.hypot(*way) == pytest.approx(TAN(7.5)) and way[1] / way[0] == pytest.approx(TAN(30))
    assert solid(aside).is_watertight and solid(aside).volume == pytest.approx(solid(upright).volume, rel=1e-9)
    for z in (1.0005, 2.5, 3.9):
        a, b = (recon_batter.section(*mesh(s), z) for s in (upright, aside))
        assert b.symmetric_difference(translate(a, *(way * (z - 1.0)))).area < 1e-3 and b.area == pytest.approx(a.area, rel=1e-5)


def test_the_plan_says_how_it_leans(session, blender):
    tower(blender)
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert told["axis"]["lean_deg"] == pytest.approx(7.5, abs=0.3) and (told["axis"]["towards_deg"] + 180) % 360 == pytest.approx(180, abs=2)
    for text in ("pende di circa 8 gradi verso est", "scarpa 5 gradi", "diritto", "lean=true", "l'utente"):
        assert text in told["axis"]["says"], text
    assert told["batter"]["outer_deg"] == pytest.approx(5, abs=0.3) and told["batter"]["inner_deg"] == pytest.approx(0, abs=0.3)
    assert told["raise_with"] == {"outline": "US12", "batter": [told["batter"]["outer_deg"], told["batter"]["inner_deg"]]}
    tower(blender, axis=13, batter=0, towards=90)  # more than twenty degrees between two faces are not a ruin of their own
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert "13 gradi verso nord; senza scarpa" in told["axis"]["says"] and "raise_with" not in told
    tower(blender, axis=0)
    assert "axis" not in run(session, "measure", action="plan", objects=["US12"])["plans"][0]


def test_it_is_raised_upright_and_said(session, blender):
    from ppg_blender_em.recon import Ledger

    tower(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN}, epoch="Fase II")
    points, _ = built(blender)
    assert set(np.round(leans(built(blender), 2e-5), 1)) == {0.0, 5.0} and middle(points, 2) == pytest.approx(middle(points, 5), abs=0.01)
    assert middle(points, 2)[0] == pytest.approx(2 * TAN(7.5), abs=0.02)  # on the top of the remains
    note = next(n for n in said["notes"] if "diritto" in n)
    for text in ("«Rialzo»", "pendono di circa 8 gradi verso est", "l'utente", "lean=true"):
        assert text in note, text
    mark, = props(blender)
    assert mark["follows"] is False and mark["degrees"] == pytest.approx(7.5, abs=0.3)
    blender.shapes["Rialzo"] = box(at=(40, 0, 0))
    given = run(session, "recon_propose", name="Torre", completes=["1.US12"], method="prova", epoch="Fase II")
    assert given["axis"] == [mark] == Ledger(blender.folders).all()[-1].axis


def test_it_follows_the_axis_when_the_user_says_so(session, blender):
    tower(blender)
    call = {"tool": "solid", "arguments": {"name": "Rialzo", **LEAN, "lean": True}, "epoch": "Fase II"}
    for request in ("Alza la torre fino a 5 m con la stessa scarpa", "Alza la torre, ma non farla pendere"):
        session.request = request
        error = session.run("build", call)["error"]
        assert "l'utente" in error and "lean" in error and not blender.sent
    session.request = ASK
    said = run(session, "build", **call)
    points, _ = built(blender)
    assert middle(points, 5)[0] - middle(points, 2)[0] == pytest.approx(3 * TAN(7.5), abs=0.04) and abs(middle(points, 5)[1] - middle(points, 2)[1]) < 0.04
    assert middle(points, 2)[0] == pytest.approx(2 * TAN(7.5), abs=0.02)
    note = next(n for n in said["notes"] if "segue" in n)
    assert "8 gradi verso est" in note and props(blender)[0]["follows"] is True


def test_a_yes_to_what_was_offered_is_enough(session, blender):
    tower(blender)
    session.request = "Alza la torre fino a 5 m"
    run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN}, epoch="Fase II")
    for request, done in (("Sì, ma lasciala com'è", False), ("Alza anche il muro est", False), ("", True)):  # "": a program that does not say what was asked
        session.new_turn()
        session.request = request
        assert ("error" not in session.run("build", {"tool": "solid", "arguments": {"name": f"Prova {len(request)}", **LEAN, "lean": True}, "epoch": "Fase II"})) is done
        session._undecided = {("lean", "US12")}
    session.new_turn()
    session.request = "Sì, falla così"
    run(session, "build", tool="solid", arguments={"name": "Come prima", **LEAN, "lean": True}, epoch="Fase II")


def test_the_plan_below_the_top_goes_along_the_axis(session, blender):
    """A tower made again from its foot, or a phase higher up: the plan is that of the top of the remains, put back, or on, as they lean."""
    tower(blender)
    session.request = ASK
    run(session, "build", tool="batch", epoch="Fase II", arguments={"steps": [{"op": "solid", "args": {"name": n, "outline": "US12", "z": z, "batter": 5, "lean": True}}
                                                                              for n, z in (("Tutta", [0, 3]), ("Sopra", [4, 6]))]})
    made = {}
    for create, geometry in zip(blender.sent, blender.sent[1:]):
        if geometry["args"].get("op") == "set_geometry":
            made[create["args"]["name"]] = np.add(geometry["args"]["verts"], create["args"]["location"])
    for name, z in (("Tutta", 0), ("Tutta", 3), ("Sopra", 4), ("Sopra", 6)):
        assert middle(made[name], z)[0] == pytest.approx(z * TAN(7.5), abs=0.05), (name, z)


def test_a_lean_by_its_measures(session, blender):
    session.request = ASK
    ring = {"centre": [0, 0], "inner": 2, "outer": 3, "from": 0, "to": 360}
    for name, shape in (("Anello", {"ring": ring}), ("Pianta", {"outline": [[-1, -1], [1, -1], [1, 1], [-1, 1]]})):
        said = run(session, "build", tool="solid", arguments={"name": name, **shape, "z": [1, 3], "batter": 4, "lean": [10, 90]}, epoch="Fase II")
        points, _ = built(blender)
        assert middle(points, 1) == pytest.approx([0, 0], abs=1e-3) and middle(points, 3) == pytest.approx([0, 2 * TAN(10)], abs=1e-3)
        assert "10 gradi verso nord" in said["notes"][0]
    for arguments, word in (({"ring": ring, "z": [1, 3], "lean": True}, "direzione"), ({"outline": "US13", "z": [0.5, 3], "lean": True}, "non pendono"),
                            ({"arch": {"centre": [0, 0, 2], "inner": 1, "outer": 2, "along": [1, 0], "depth": 1}, "lean": [5, 0]}, "lean"),
                            ({"ring": ring, "z": [1, 3], "lean": 5}, "lean"), ({"ring": ring, "z": [1, 3], "lean": [80, 0]}, "lean")):
        assert word in session.run("build", {"tool": "solid", "arguments": {"name": "No", **arguments}})["error"]


def test_the_rooms_of_a_tower_that_follows_are_open(session, blender):
    """Three metres up its room has gone aside by forty centimetres: it is looked for where it is."""
    tower(blender)
    session.request = ASK
    run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN, "z": [2.0, 6.0], "lean": True}, epoch="Fase II")
    v, f = built(blender)
    blender.shapes["Rialzo"] = mesh((v, f))[0], mesh((v, f))[1], np.eye(4)
    said = run(session, "recon_propose", name="Torre", completes=["1.US12"], method="prova", epoch="Fase II")
    assert not any("iempie" in w for w in said["warnings"])
    full = mesh(recon_shapes.sheared(recon_shapes.prism(rectangle(-6, -6, 6, 6), 2.0, 6.0), recon_batter.Lean(7.5, 0, False).way(), 2.0))
    blender.shapes["Rialzo"] = *full, np.eye(4)
    session.new_turn()
    assert "iempie 1 vano" in session.run("recon_propose", {"name": "Torre", "completes": ["1.US12"], "method": "prova", "objects": ["Rialzo"], "epoch": "Fase II"})["error"]


# -- what the user must have asked -----------------------------------------------------------------

@pytest.mark.parametrize("request_, yes", [
    ("Alza il muro con la pianta regolare", True), ("regolarizza la pianta di USM7", True), ("Make the plan regular", True), ("regularize it", True),
    ("Raddrizza i muri", True), ("raddrizzala", True), ("fallo con i lati dritti", True), ("con i lati ben diritti", True), ("straight sides, please", True),
    ("straighten the walls", True), ("Non lasciarlo storto, raddrizzalo", True), ("Rendi regolare la pianta", True),
    ("regola l'altezza a 4 m", False), ("puoi regolare l'altezza a 4 m?", False), ("regolare la quota della sommità", False), ("non regolarizzare la pianta", False),
    ("lascia la pianta com'è, senza regolarizzarla", False), ("la pianta regolare non la voglio", False), ("do not make it regular", False),
    ("don't straighten anything", False), ("without regular sides", False), ("tieni le irregolarità", False), ("filari disposti regolarmente", False),
    ("Alza il muro", False), ("", False)])
def test_what_asks_for_a_regular_plan(request_, yes):
    assert recon_consent.asks("regular", request_) is yes and recon_consent.asks("regular", request_.upper()) is yes


@pytest.mark.parametrize("request_, yes", [
    ("segui l'inclinazione della torre", True), ("falla pendere come i resti", True), ("che segua l'asse dei resti", True), ("inclinata come adesso", True),
    ("let it lean as the remains do", True), ("follow the tilt of the tower", True), ("along the axis", True),
    ("alza la torre", False), ("non farla pendere", False), ("diritta, senza inclinazione", False), ("with the same batter", False), ("it must not lean", False),
    ("clean the model", False)])
def test_what_asks_for_the_lean(request_, yes):
    assert recon_consent.asks("lean", request_) is yes


def test_a_yes_is_to_what_was_offered():
    for text in ("Sì", "sì, grazie", "Ok, procedi", "va bene", "Yes please", "si, fallo"):
        assert recon_consent.agrees(text), text
    for text in ("", "no", "Sì, ma lasciala com'è", "ok, ma non inclinata", "Ok, ora alza il muro est fino a 4 metri", "quanto è alta?"):
        assert not recon_consent.agrees(text), text


def test_a_regular_plan_far_from_the_remains_is_asked_first(session, blender):
    """Also the first time, before the model has been told of the recess."""
    recess(blender)
    call = {"tool": "solid", "arguments": {"name": "Rialzo", "outline": "US12", "z": [1.5, 4.5], "regular": True}, "epoch": "Fase II"}
    session.request = "Alza il muro e regola l'altezza a 3 m"
    error = session.run("build", call)["error"]
    assert "l'utente" in error and "regular" in error and "31 cm" in error and not blender.sent
    session.request = "Alza il muro e raddrizza i lati"
    run(session, "build", **call)
    assert math.isclose(len(built(blender)[0]), 8)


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
