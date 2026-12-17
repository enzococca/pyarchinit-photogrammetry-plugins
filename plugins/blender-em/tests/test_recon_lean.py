"""A tower that leans: what is said of it, the solid that goes on upright or follows its axis, and what the user must have asked."""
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
    for text in ("pende di circa 8 gradi verso est", "scarpa 5 gradi", "diritto", "lean=true", "l'utente"):
        assert text in told["axis"]["says"], text
    assert told["batter"]["outer_deg"] == pytest.approx(5, abs=0.3) and told["batter"]["inner_deg"] == pytest.approx(0, abs=0.3)
    assert told["raise_with"] == {"outline": "US12", "batter": [told["batter"]["outer_deg"], told["batter"]["inner_deg"]]}
    tower(blender, axis=13, batter=0, towards=90)  # more than twenty degrees between two faces are not a ruin of their own
    told, = run(session, "measure", action="plan", objects=["US12"])["plans"]
    assert "13 gradi verso nord; senza scarpa" in told["axis"]["says"] and "raise_with" not in told
    assert told["axis"]["towards_deg"] % 360 == pytest.approx(0, abs=2) or told["axis"]["towards_deg"] == pytest.approx(360, abs=2)
    tower(blender, axis=0)
    assert "axis" not in run(session, "measure", action="plan", objects=["US12"])["plans"][0]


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
    assert any("diritto: i resti pendono fra 4 e 8 gradi verso nord-est" in n and "[gradi, direzione]" in n for n in said["notes"])
    mark, = props(blender)
    assert mark["follows"] is False and mark["least"] == pytest.approx(4, abs=0.4)
    session.request = ASK
    error = session.run("build", {"tool": "solid", "arguments": {"name": "Segue", "outline": "US12", "z": [2.5, 5.0], "lean": True}, "epoch": "Fase II"})["error"]
    assert "fra 4 e 8 gradi" in error and "[gradi, direzione]" in error and "l'utente" in error
    run(session, "build", tool="solid", arguments={"name": "Segue", "outline": "US12", "z": [2.5, 5.0], "lean": [6, 45]}, epoch="Fase II")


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
    for text in ("«Rialzo»", "pendono di circa 8 gradi verso est", "l'utente", "lean=true"):
        assert text in note, text
    mark, = props(blender)
    assert mark["follows"] is False and mark["degrees"] == pytest.approx(7.5, abs=0.3) and mark["towards"] == pytest.approx(90, abs=2)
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
        said = run(session, "build", tool="solid", arguments={"name": name, **shape, "z": [1, 3], "batter": 4, "lean": [10, 0]}, epoch="Fase II")
        points, _ = built(blender)
        assert middle(points, 1) == pytest.approx([0, 0], abs=1e-3) and middle(points, 3) == pytest.approx([0, 2 * TAN(10)], abs=1e-3)
        assert "10 gradi verso nord" in said["notes"][0]
    for arguments, word in (({"ring": ring, "z": [1, 3], "lean": True}, "direzione"), ({"outline": "US13", "z": [0.5, 3], "lean": True}, "non pendono"),
                            ({"arch": {"centre": [0, 0, 2], "inner": 1, "outer": 2, "along": [1, 0], "depth": 1}, "lean": [5, 90]}, "lean"),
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
    full = mesh(recon_shapes.sheared(recon_shapes.prism(rectangle(-6, -6, 6, 6), 2.0, 6.0), recon_batter.Lean(7.5, 90, False).way(), 2.0))
    blender.shapes["Rialzo"] = *full, np.eye(4)
    session.new_turn()
    assert "iempie 1 vano" in session.run("recon_propose", {"name": "Torre", "completes": ["1.US12"], "method": "prova", "objects": ["Rialzo"], "epoch": "Fase II"})["error"]


# -- what the user must have asked -----------------------------------------------------------------

R, L, BOTH = "regular", "lean", "regular lean"
SAID = [  # the request, what it asks for by itself, and what it allows when both had been left to the user just before
    # a plain yes, alone or with "as they are"
    ("Sì", "", BOTH), ("sì, grazie", "", BOTH), ("Si, fallo", "", BOTH), ("Ok, procedi", "", BOTH), ("Va bene", "", BOTH), ("Sì, falla così", "", BOTH), ("Sì, così", "", BOTH),
    ("D'accordo, procedi pure.", "", BOTH), ("Falla", "", BOTH), ("Yes", "", BOTH), ("Yes please", "", BOTH), ("OK, go ahead", "", BOTH), ("yes, like that", "", BOTH),
    ("", "", BOTH),  # a program that does not say what was asked
    ("Sì, come i resti", L, L), ("come i resti", L, L), ("seguendo i resti", L, L), ("Sì, seguendo i resti", L, L), ("Falla come i resti", L, L), ("Ok, segui i resti", L, L),
    ("Yes, as the remains", L, L), ("like the remains", L, L), ("follow the remains", L, L), ("Sure, following the remains", L, L),
    ("6 gradi verso nord-est", "", L), ("Sì, di 6,5 gradi", "", L), ("Yes, 6 degrees to the north", "", L), ("scarpa di 6 gradi", "", ""), ("6 m", "", ""),  # of how much, when the survey does not say
    # with something else, or against it
    ("Falla più alta", "", ""), ("Ok, ora il tetto", "", ""), ("Sì, diritta", "", ""), ("Sì, dritta", "", ""), ("Yes, upright", "", ""), ("Ok, ora alza il muro est fino a 4 metri", "", ""),
    ("Sì, ma lasciala com'è", "", ""), ("ok, ma non inclinata", "", ""), ("Sì, ma più bassa", "", ""), ("Perfetto", "", ""), ("no", "", ""), ("No, diritta", "", ""), ("quanto è alta?", "", ""),
    ("Ok, now the roof", "", ""), ("Yes, but leave it as it is", "", ""), ("Make it taller", "", ""), ("Sì, alta 5 m", "", ""),
    # to lean, said in full
    ("segui l'inclinazione della torre", L, L), ("falla pendere come i resti", L, L), ("che segua l'asse dei resti", L, L), ("segue l'asse", L, L), ("inclinata come adesso", L, L),
    ("pendente come i resti", L, L), ("Alza la torre a 5 m, pendente come i resti", L, L), ("Alza la torre seguendo i resti", L, L), ("Sì, falla pendere", L, L), ("fagli seguire la pendenza dei resti", L, L),
    ("Alza il muro e fallo pendere come i resti", L, L), ("Alza la torre con la stessa inclinazione dei resti", L, L), ("Non diritta: falla pendere come i resti", L, L), ("rialzala inclinata come sono i resti", L, L),
    ("let it lean as the remains do", L, L), ("follow the tilt of the tower", L, L), ("follow the axis of the remains", L, L), ("raise it leaning like the remains", L, L), ("make it lean", L, L),
    ("with the same lean as the remains", L, L),
    # words of it that ask for something else, or tell how things are
    ("muri inclinati di 5 gradi", "", ""), ("Alza i muri inclinati di 5 gradi", "", ""), ("con le facce inclinate di 5 gradi", "", ""), ("con una scarpa inclinata di 5 gradi", "", ""), ("in asse con il muro", "", ""),
    ("diritta anche se i resti pendono", "", ""), ("I resti pendono: alza la torre diritta", "", ""), ("La torre pende, alzala di 3 m", "", ""), ("Alza la torre pendente", "", ""),
    ("un tetto inclinato come quello accanto", "", ""), ("Colonne lungo l'asse della strada", "", ""), ("non farla pendere", "", ""), ("diritta, senza inclinazione", "", ""), ("non seguire i resti", "", ""),
    ("Alza il muro", "", ""), ("alza la torre", "", ""), ("walls leaning by 5 degrees", "", ""), ("upright, even if the remains lean", "", ""), ("along the axis", "", ""), ("it must not lean", "", ""),
    ("with the same batter", "", ""), ("clean the model", "", ""), ("the remains lean", "", ""), ("in pietra come i resti", "", ""), ("in stone like the remains", "", ""),
    ("Alza la torre con i muri in pendenza", "", ""), ("con un'inclinazione del 5%", "", ""), ("segui la pendenza del terreno", "", ""), ("follow the slope of the ground", "", ""),
    ("let the walls lean", "", ""), ("segui l'asse della strada", "", ""), ("seguendo la pianta dei resti", "", ""),
    # a regular plan
    ("Alza il muro con la pianta regolare", R, R), ("regolarizza la pianta di USM7", R, R), ("Raddrizza i muri", R, R), ("raddrizzala", R, R), ("fallo con i lati dritti", R, R), ("con i lati ben diritti", R, R),
    ("Non lasciarlo storto, raddrizzalo", R, R), ("Rendi regolare la pianta", R, R), ("Sì, regolare", R, R), ("Make the plan regular", R, R), ("regularize it", R, R), ("straight sides, please", R, R),
    ("straighten the walls", R, R),
    ("regola l'altezza a 4 m", "", ""), ("puoi regolare l'altezza a 4 m?", "", ""), ("regolare la quota della sommità", "", ""), ("non regolarizzare la pianta", "", ""),
    ("lascia la pianta com'è, senza regolarizzarla", "", ""), ("la pianta regolare non la voglio", "", ""), ("tieni le irregolarità", "", ""), ("filari disposti regolarmente", "", ""),
    ("muratura a filari regolari", "", ""), ("finestre a intervalli regolari", "", ""), ("do not make it regular", "", ""), ("don't straighten anything", "", ""), ("without regular sides", "", ""),
    ("windows at regular intervals", "", ""),
    ("Raddrizza i lati e falla pendere come i resti", BOTH, BOTH)]


@pytest.mark.parametrize("request_, asked, allowed", SAID, ids=[k[0] or "-" for k in SAID])
def test_what_the_user_has_said(request_, asked, allowed):
    for text in (request_, request_.upper(), request_.replace("'", "\u2019") + "."):
        for what in ("regular", "lean"):
            assert recon_consent.allows(what, text if request_ else "", offered=False) is (what in asked.split()), (what, text)
            assert recon_consent.allows(what, text if request_ else "", offered=True) is (what in allowed.split()), (what, text)


def test_a_refusal_is_an_offer(session, blender):
    """The model asked for it before the user did: a plain yes, the next time, is to that."""
    tower(blender)
    call = {"tool": "solid", "arguments": {"name": "Rialzo", **LEAN, "lean": True}, "epoch": "Fase II"}
    for number, request in enumerate(("Sì", "Sì, come i resti", "seguendo i resti")):
        session.new_turn()
        session.new_turn()
        session.request = "Alza la torre fino a 5 m"
        assert "l'utente" in session.run("build", call)["error"] and not blender.sent
        session.new_turn()
        session.request = "Falla più alta"
        assert "error" in session.run("build", call)
        session.new_turn()
        session.request = request
        call["arguments"]["name"] = f"Rialzo {number}"
        run(session, "build", **call)
        blender.sent.clear()
    recess(blender)
    call = {"tool": "solid", "arguments": {"name": "Muro", "outline": "US12", "z": [1.5, 4.5], "regular": True}, "epoch": "Fase II"}
    session.new_turn()
    session.request = "Alza il muro"
    assert "error" in session.run("build", call)
    session.new_turn()
    session.request = "Sì"
    run(session, "build", **call)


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
        assert "pendono di circa 8 gradi verso est" in note and "lean=true" in note and props(blender)[-1]["follows"] is False
    for shape, z in (({"ring": {**ring, "centre": [40, 0]}}, [2.0, 5.0]), ({"outline": corners}, [9.0, 12.0])):  # elsewhere, or far above
        assert not any("pendono" in n for n in run(session, "build", tool="solid", arguments={"name": f"Altro {z[0]}", **shape, "z": z}, epoch="Fase II").get("notes", []))
    session.request = ASK
    run(session, "build", tool="solid", arguments={"name": "Segue", "ring": ring, "z": [2.0, 5.0], "lean": True}, epoch="Fase II")
    assert props(blender)[-1]["follows"] is True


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
