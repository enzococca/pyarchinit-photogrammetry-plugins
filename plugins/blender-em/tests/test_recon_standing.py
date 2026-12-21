"""``solid`` on the head of the remains, through the tools: what is read, what is made, what is said when a hypothesis covers what exists."""
from __future__ import annotations

import json

import numpy as np
import pytest
from fake_blender import box
from shapely.geometry import box as rectangle
from test_recon_shapes import blender, put, run, session, solid, steps  # noqa: F401

from ppg_blender_em import recon_guard, recon_shapes, recon_tools, scene
from ppg_blender_em.recon import Ledger
from ppg_blender_em.recon_guard import STANDS

PLAN = rectangle(0, 0, 8, 1)


def surveyed(blender):  # noqa: F811
    """A wall 8 m long that stands 2 m high but from 3 to 5, where it is gone: its proxy, and the survey of it with the ground about."""
    put(blender, "US12", PLAN, 0, 2)
    v, f = [], []
    for part, low, high in ((rectangle(-3, -3, 11, 4), -0.5, 0), (rectangle(0, 0.1, 3, 1), 0, 2), (rectangle(5, 0.1, 8, 1), 0, 2)):
        shape = recon_shapes.prism(part, low, high)
        f += [[a + len(v) for a in t] for face in shape[1] for t in ([face[0], face[k], face[k + 1]] for k in range(1, len(face) - 1))]
        v += shape[0]
    scene.write_proxy_glb(blender.folders.base / "survey.glb", "Rilievo", np.array(v), np.array(f), (0, 0, 0))
    blender.shapes["Rilievo"] = np.array(v, float), np.array(f), np.eye(4)


def made(blender, name):  # noqa: F811
    """What the last build made, put where Blender would have it."""
    create, geometry = [s for s in steps(blender) if s["args"].get("name") == name or s["args"].get("objects") == [name]][:2]
    v = np.add(geometry["args"]["verts"], create["args"]["location"])
    blender.shapes[name] = v, np.array([[face[0], face[k], face[k + 1]] for face in geometry["args"]["faces"] for k in range(1, len(face) - 1)]), np.eye(4)
    return v, solid((v.tolist(), geometry["args"]["faces"]))


@pytest.mark.parametrize("plan", [{"outline": [[0, 0], [8, 0], [8, 1], [0, 1]]}, {"path": {"points": [[0, 0.5], [8, 0.5]], "thickness": 1.0}}, {"outline": "US12"}])
def test_a_wall_on_its_remains(session, blender, plan):  # noqa: F811
    surveyed(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Alzata", **plan, "z": [-0.2, 4], "on": "US12"}, epoch="Fase II")
    v, mesh = made(blender, "Alzata")
    assert mesh.is_watertight and v[:, 2].max() == pytest.approx(4) and -0.1 < v[:, 2].min() < 0
    assert mesh.volume == pytest.approx(8 * 0.9 * 4 - 6 * 0.9 * 2, rel=0.08)  # only what is missing: the breach and what is above
    assert "US12" in " ".join(said["notes"]) and "rilievo" in " ".join(said["notes"])
    mark = json.loads(blender.objects["Alzata"]["props"][STANDS])
    assert mark["source"] == "survey" and mark["gap_m"] < 0.01 and mark["found"] > 0.6


def propose(session, name):  # noqa: F811
    return run(session, "recon_propose", name=name, completes=["US12"], epoch="Fase II", method="prova", objects=[name])


def test_a_proposal_that_covers_the_remains_is_told_and_one_on_them_is_not(session, blender):  # noqa: F811
    surveyed(blender)
    run(session, "build", tool="solid", arguments={"name": "Tutto", "outline": "US12", "z": [0.0, 4]}, epoch="Fase II")
    made(blender, "Tutto")
    session.run("recon_propose", {"name": "Tutto", "completes": ["US12"], "epoch": "Fase II", "method": "prova", "objects": ["Tutto"]})  # refused once, for its box
    told = propose(session, "Tutto")
    (found,) = told["hides"].values()
    assert found["hidden"] > 0.4 and any("copre" in w.lower() for w in told["warnings"])
    session.new_turn()
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [-0.2, 4], "on": "US12"}, epoch="Fase II")
    made(blender, "Alzata")
    told = propose(session, "Alzata")
    (found,) = told["hides"].values()
    assert found["hidden"] <= 0.02 and found["faces_m2"] > 15 and not any("copre" in w.lower() for w in told.get("warnings", []))
    kept = next(p for p in Ledger(blender.folders).all() if p.name == "Alzata")
    assert kept.stands[0]["unit"] == "US12" and kept.hides == told["hides"]
    assert "Poggia sulla testa" in recon_guard.standing_on(kept.stands[0])


def test_without_a_survey_the_proxy_is_read(session, blender):  # noqa: F811
    put(blender, "US12", PLAN, 0, 2)
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [0, 4], "on": "US12"}, epoch="Fase II")
    v, mesh = made(blender, "Alzata")
    assert json.loads(blender.objects["Alzata"]["props"][STANDS])["source"] == "proxy"
    assert mesh.volume == pytest.approx(8 * 2, rel=0.07) and v[:, 2].min() > 1.9


def test_a_survey_moved_in_blender_is_not_read(session, blender):  # noqa: F811
    surveyed(blender)
    blender.shapes["Rilievo"][2][2, 3] = 0.5
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [0, 4], "on": "US12"}, epoch="Fase II")
    assert json.loads(blender.objects["Alzata"]["props"][STANDS])["source"] == "proxy"


@pytest.mark.parametrize("more, says", [({"batter": 3}, "batter"), ({"top": {"plane": [[0, 0, 4], [1, 0, 4], [0, 1, 4]]}}, "top"), ({"on": "nessuno"}, "nessuno"),
                                        ({"z": [0, 1.5], "outline": [[0.5, 0.3], [2.5, 0.3], [2.5, 0.9], [0.5, 0.9]]}, "1.5")])
def test_what_cannot_stand(session, blender, more, says):  # noqa: F811
    surveyed(blender)
    error = session.run("build", {"tool": "solid", "arguments": {"name": "A", "outline": "US12", "z": [0, 4], "on": "US12", **more}, "epoch": "Fase II"})["error"]
    assert says in error


def test_the_faces_are_upright_or_follow_the_remains(session, blender):  # noqa: F811
    """The preserved face is 10 cm further in than the plan on one side."""
    surveyed(blender)
    marks = {}
    for faces in (None, "upright", "follow"):
        more = {} if faces is None else {"faces": faces}
        run(session, "build", tool="solid", arguments={"name": f"Alzata {faces}", "outline": [[0, 0], [8, 0], [8, 1], [0, 1]], "z": [-0.2, 4], "on": "US12", **more}, epoch="Fase II")
        marks[faces] = json.loads(blender.objects[f"Alzata {faces}"]["props"][STANDS])
    assert marks[None] == marks["upright"] and marks[None]["upright"] is True and not marks["follow"].get("upright")
    assert marks[None]["into_m"] == pytest.approx(0.05, abs=0.07) and marks[None]["hang_m"][1] <= 0.08 and recon_guard.a_standing(marks[None])
    assert "verticali" in recon_guard.standing_on(marks[None]) and "verticali" not in recon_guard.standing_on(marks["follow"])
    assert not recon_guard.a_standing({**marks[None], "ledge_m": [0, "x", 1]})
    for wrong, says in (({"on": "US12", "faces": "storte"}, "upright"), ({"faces": "upright"}, "on")):
        assert says in session.run("build", {"tool": "solid", "arguments": {"name": "B", "outline": "US12", "z": [0, 4], **wrong}, "epoch": "Fase II"})["error"]


@pytest.mark.parametrize("path, says", [({"points": [[0, 0]], "thickness": 1}, "points"), ({"points": [[0, 0], [1, 0]]}, "thickness"),
                                        ({"points": [[0, 0], [4, 4], [4, 0], [0, 4]], "thickness": 0.3}, "incrocia")])
def test_a_path_that_makes_no_wall(session, blender, path, says):  # noqa: F811
    assert says in session.run("build", {"tool": "solid", "arguments": {"name": "A", "path": path, "z": [0, 4]}, "epoch": "Fase II"})["error"]


def test_a_wall_along_a_path():
    assert recon_shapes.along([[0, 0], [4, 0], [4, 3]], 0.5).area == pytest.approx(3.5)
    ring = recon_shapes.along([[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]], 0.5, True)
    assert ring.area == pytest.approx(8.0) and len(ring.interiors) == 1
    assert recon_shapes.turned((1, 1), 1, 2, 0, 360).area == pytest.approx(np.pi * 3, rel=0.01)


def test_a_mark_moved_is_gone(session, blender):  # noqa: F811
    surveyed(blender)
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [0, 4], "on": "US12"}, epoch="Fase II")
    blender.shapes["Alzata"] = box()
    run(session, "build", tool="object", arguments={"action": "transform", "objects": ["Alzata"], "relative": True, "location": [1, 0, 0]}, epoch="Fase II")
    assert STANDS not in blender.objects["Alzata"]["props"]
    assert recon_tools.shapes({"Alzata": blender.objects["Alzata"]["props"]}).get("stands") is None


def test_the_plan_is_traced_on_the_remains(session, blender):  # noqa: F811
    """The plan given is 15 cm out of the preserved wall on both sides of it: it is moved onto it, and the answer says so."""
    surveyed(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": [[0, 0.15], [8, 0.15], [8, 1.15], [0, 1.15]], "z": [-0.2, 4], "on": "US12", "faces": "trace"}, epoch="Fase II")
    mark = json.loads(blender.objects["Alzata"]["props"][STANDS])
    assert mark["upright"] is True and 0.05 < mark["traced_m"] < 0.3 and recon_guard.a_standing(mark) and "ricalcata" in recon_guard.standing_on(mark)
    assert "ricalcata" in json.dumps(said, ensure_ascii=False)
    assert not recon_guard.a_standing({**mark, "traced_m": "x"})
    said = recon_guard.standing_on({**mark, "joined_m": [3.0, 9.0], "fallen_m": 2.0, "into_m": 0.0})
    assert "non letta" in said and "non conservata" not in said and "caduta per 2" in said and "al più di 0 cm" in said
    assert not recon_guard.a_standing({**mark, "fallen_m": "x"})


def test_a_plan_out_of_place_is_refused(session, blender):  # noqa: F811
    put(blender, "US12", PLAN, 0, 2)
    ring = recon_shapes.oval((0, 0), (5, 5), 0, 1.0)
    remains(blender, (ring, 2))
    error = session.run("build", {"tool": "solid", "epoch": "Fase II", "arguments": {
        "name": "Alzata", "ring": {"centre": [1.5, 0], "inner": 4, "outer": 5, "from": 0, "to": 360}, "z": [-0.2, 4], "on": "US12", "faces": "trace"}})["error"]
    assert "più vicina ai resti" in error and "Alzata" not in blender.objects


def remains(blender, *parts):  # noqa: F811
    """The survey of the plans ``parts``, each with its height, on a level ground."""
    v, f = [], []
    x0, y0, x1, y1 = (f_(p.bounds[k] for p, _ in parts) for k, f_ in enumerate((min, min, max, max)))
    for part, low, high in ((rectangle(x0 - 3, y0 - 3, x1 + 3, y1 + 3), -0.5, 0), *((p, 0, h) for p, h in parts)):
        shape = recon_shapes.prism(part, low, high)
        f += [[a + len(v) for a in t] for face in shape[1] for t in ([face[0], face[k], face[k + 1]] for k in range(1, len(face) - 1))]
        v += shape[0]
    scene.write_proxy_glb(blender.folders.base / "survey.glb", "Rilievo", np.array(v), np.array(f), (0, 0, 0))
    blender.shapes["Rilievo"] = np.array(v, float), np.array(f), np.eye(4)


def test_a_thin_wall_is_read_as_a_wall(session, blender):  # noqa: F811
    thin = rectangle(0, 0, 8, 0.25)
    put(blender, "US12", thin, 0, 2)
    remains(blender, (thin, 2))
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [-0.2, 4], "on": "US12"}, epoch="Fase II")
    _, mesh = made(blender, "Alzata")
    assert mesh.volume == pytest.approx(4, rel=0.1) and json.loads(blender.objects["Alzata"]["props"][STANDS])["found"] > 0.8
    (found,) = propose(session, "Alzata")["hides"].values()
    assert found["hidden"] < 0.02 and found["faces_m2"] > 20


def test_a_plan_where_there_are_no_remains_is_told(session, blender):  # noqa: F811
    surveyed(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Altrove", "outline": [[0, 2.2], [8, 2.2], [8, 3.2], [0, 3.2]], "z": [-0.2, 4], "on": "US12"}, epoch="Fase II")
    assert "quasi nessuna faccia" in json.dumps(said, ensure_ascii=False)


def test_remains_without_faces_are_not_said_to_be_free(session, blender):  # noqa: F811
    put(blender, "US12", PLAN, 0, 0.1)
    remains(blender, (PLAN, 0.1))
    run(session, "build", tool="solid", arguments={"name": "Tutto", "outline": "US12", "z": [0.2, 4]}, epoch="Fase II")
    made(blender, "Tutto")
    told = propose(session, "Tutto")
    assert "hides" not in told and "US12" in told["not_measured"]


def test_a_solid_far_from_what_is_missing_is_told_when_made_and_when_proposed(session, blender, monkeypatch):  # noqa: F811
    surveyed(blender)
    build = {"tool": "solid", "epoch": "Fase II", "arguments": {"name": "Alzata", "outline": "US12", "z": [-0.2, 4], "on": "US12"}}
    assert "ATTENZIONE" not in json.dumps(run(session, "build", **build), ensure_ascii=False)
    assert "amiss_m3" not in json.loads(blender.objects["Alzata"]["props"][STANDS])
    real = recon_tools.recon_head.lacking
    monkeypatch.setattr(recon_tools.recon_head, "lacking", lambda *a: 2 * real(*a))  # as if half of it had gone lost
    build["arguments"]["name"] = "Mezza"
    assert "ATTENZIONE" in json.dumps(run(session, "build", **build), ensure_ascii=False)
    mark = json.loads(blender.objects["Mezza"]["props"][STANDS])
    assert recon_guard.a_standing(mark) and "ATTENZIONE" in recon_guard.standing_on(mark) and not recon_guard.a_standing({**mark, "amiss_m3": 3})
    made(blender, "Mezza")
    told = propose(session, "Mezza")
    assert any("ATTENZIONE" in w and "Mezza" in w for w in told["warnings"])


def test_a_traced_plan_moved_onto_the_remains_is_no_wrong_solid(session, blender):  # noqa: F811
    surveyed(blender)
    said = run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": [[0, 0.7], [8, 0.7], [8, 1.7], [0, 1.7]], "z": [-0.2, 4], "on": "US12", "faces": "trace"}, epoch="Fase II")
    mark = json.loads(blender.objects["Alzata"]["props"][STANDS])
    assert "amiss_m3" not in mark and "ATTENZIONE" not in json.dumps(said, ensure_ascii=False)


def test_a_core_behind_the_facing_is_told(session, blender):  # noqa: F811
    plan = rectangle(0, 0, 8, 2)
    put(blender, "US12", plan, 0, 1.5)
    remains(blender, (plan, 1.5), (rectangle(0.3, 0.3, 7.7, 1.7), 2.3))
    said = run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": [[0, 0], [8, 0], [8, 2], [0, 2]], "z": [-0.2, 4], "on": "US12"}, epoch="Fase II")
    assert "rientrati di 30 cm: se quella è una faccia vera, disegna la pianta su di essa" in json.dumps(said, ensure_ascii=False)


def test_a_pier_has_no_thickness_to_say(session, blender):  # noqa: F811
    pier = rectangle(0, 0, 1, 1)
    put(blender, "US12", pier, 0, 2)
    remains(blender, (pier, 2))
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": [[0, 0], [1, 0], [1, 1], [0, 1]], "z": [-0.2, 4], "on": "US12", "faces": "trace"}, epoch="Fase II")
    mark = json.loads(blender.objects["Alzata"]["props"][STANDS])
    assert recon_guard.a_standing(mark) and "spessore" not in recon_guard.standing_on(mark)


def call_in(error: str) -> dict:
    """The call a refusal gives ready to be made."""
    return json.loads(error[error.index("{"):error.rindex("}") + 1])


def test_a_proposal_that_covers_much_is_refused_once_with_the_call_that_covers_less(session, blender):  # noqa: F811
    """The proxy is 50 cm wider than the wall of the survey on each side: a solid on its plan goes down to the ground before the faces that are there."""
    plan, wall = rectangle(0, 0, 8, 1.6), rectangle(0, 0.5, 8, 1.1)
    put(blender, "US12", plan, 0, 2)
    remains(blender, (wall, 2))
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [0, 4], "on": "US12"}, epoch="Fase II")
    made(blender, "Alzata")
    sent = len(blender.sent)
    asked = {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova"}
    error = session.run("recon_propose", asked)["error"]
    assert len(blender.sent) == sent  # only worked out, nothing was built
    assert "facce conservate" in error and "US12" in error and "ripeti la proposta com'è" in error
    call = call_in(error)
    deleted, solid_ = call["arguments"]["steps"]
    assert call["tool"] == "batch" and call["epoch"] == "Fase II" and deleted["args"] == {"action": "delete", "objects": ["Alzata"]}
    assert solid_["args"]["on"] == "US12" and solid_["args"]["z"] == [2.0, 4] and solid_["args"]["name"] != "Alzata"
    run(session, "build", **call)
    name = solid_["args"]["name"]
    made(blender, name)
    told = run(session, "recon_propose", **{**asked, "name": name})
    (found,) = told["hides"].values()
    assert found["hidden"] < 0.05 and told["objects"] == [name]


def test_the_same_proposal_again_is_taken(session, blender):  # noqa: F811
    put(blender, "US12", rectangle(0, 0, 8, 1.6), 0, 2)
    remains(blender, (rectangle(0, 0.5, 8, 1.1), 2))
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [0, 4], "on": "US12"}, epoch="Fase II")
    made(blender, "Alzata")
    assert "facce conservate" in session.run("recon_propose", {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova"})["error"]
    told = propose(session, "Alzata")
    (found,) = told["hides"].values()
    assert found["hidden"] > 0.4 and told["warnings"]


def test_a_solid_without_the_field_on_is_given_it(session, blender):  # noqa: F811
    surveyed(blender)
    run(session, "build", tool="batch", arguments={"steps": [{"op": "solid", "args": {"name": "Tutto", "outline": "US12", "z": [0.0, 4]}}]}, epoch="Fase II")
    made(blender, "Tutto")
    error = session.run("recon_propose", {"name": "Tutto", "completes": ["US12"], "epoch": "Fase II", "method": "prova"})["error"]
    given = call_in(error)["arguments"]["steps"][1]["args"]
    assert given["on"] == "US12" and given["z"] == [0.0, 4]  # the breach is filled down to the ground, as it covers nothing


def test_what_was_changed_after_it_was_made_has_no_call(session, blender):  # noqa: F811
    surveyed(blender)
    run(session, "build", tool="solid", arguments={"name": "Tutto", "outline": "US12", "z": [0.0, 4]}, epoch="Fase II")
    made(blender, "Tutto")
    run(session, "build", tool="object", arguments={"action": "transform", "objects": ["Tutto"], "relative": True, "location": [0.1, 0, 0]}, epoch="Fase II")
    error = session.run("recon_propose", {"name": "Tutto", "completes": ["US12"], "epoch": "Fase II", "method": "prova", "objects": ["Tutto"]})["error"]
    assert "{" not in error  # refused for its box, as before


def test_a_solid_refused_for_another_doubt_and_made_again_is_looked_at_too(session, blender):  # noqa: F811
    surveyed(blender)
    ring = {"outline": [[-1, -1], [9, -1], [9, 2], [-1, 2]], "z": [0, 4], "top": {"over": ["US12"], "offset": 2}}
    asked = {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova", "objects": ["Alzata"]}
    for k, args in enumerate((ring, {"outline": "US12", "z": [0.0, 4]})):
        run(session, "build", tool="solid", arguments={"name": "Alzata", **args}, epoch="Fase II")
        made(blender, "Alzata")
        error = session.run("recon_propose", asked)["error"]
        assert ("{" in error) is bool(k), error  # the first, whose top is not level, has no better one to offer
        if not k:
            run(session, "build", tool="object", arguments={"action": "delete", "objects": ["Alzata"]}, epoch="Fase II")
            blender.shapes.pop("Alzata", None)


def test_a_solid_that_took_another_name_is_looked_at_too(session, blender):  # noqa: F811
    surveyed(blender)
    run(session, "build", tool="solid", arguments={"name": "Alzata v2", "outline": "US12", "z": [0.0, 4]}, epoch="Fase II")
    made(blender, "Alzata v2")
    run(session, "build", tool="object", arguments={"action": "rename", "objects": ["Alzata v2"], "name": "Alzata"}, epoch="Fase II")
    blender.shapes["Alzata"] = blender.shapes.pop("Alzata v2")
    error = session.run("recon_propose", {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova", "objects": ["Alzata"]}).get("error", "")
    assert '"objects": ["Alzata"]' in error and '"name": "Alzata 2"' in error


def test_a_solid_that_hangs_above_the_remains_is_refused_once_too(session, blender):  # noqa: F811
    """It covers nothing, and stands on nothing: started from the highest of the remains, or above them."""
    surveyed(blender)
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [3.0, 4], "on": "US12"}, epoch="Fase II")
    made(blender, "Alzata")
    asked = {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova", "objects": ["Alzata"]}
    error = session.run("recon_propose", asked)["error"]
    given = call_in(error)["arguments"]["steps"][1]["args"]
    assert "sospeso" in error and "copre" not in error.split("Provato")[0] and given["on"] == "US12" and given["z"][0] < 2 and given["z"][1] == 4
    assert "error" not in session.run("recon_propose", asked)  # when it is wanted so


def test_a_solid_that_hangs_over_a_breach_alone_is_taken(session, blender):  # noqa: F811
    surveyed(blender)
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [1.5, 4], "on": "US12"}, epoch="Fase II")
    made(blender, "Alzata")
    assert "error" not in session.run("recon_propose", {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova", "objects": ["Alzata"]})


def test_a_plan_with_no_solid_in_it_leaves_the_proposal_alone(session, blender, monkeypatch):  # noqa: F811
    """What :func:`.recon_guard.judge` gives back for a trial without the steps of a solid: nothing to offer, no refusal for it."""
    put(blender, "US12", rectangle(0, 0, 8, 1.6), 0, 2)
    remains(blender, (rectangle(0, 0.5, 8, 1.1), 2))
    run(session, "build", tool="solid", arguments={"name": "Alzata", "outline": "US12", "z": [0, 4], "on": "US12"}, epoch="Fase II")
    made(blender, "Alzata")
    monkeypatch.setattr(recon_tools, "judge", lambda *a, **k: recon_guard.Plan(objects={}))
    asked = {"name": "Alzata", "completes": ["US12"], "epoch": "Fase II", "method": "prova"}
    error = session.run("recon_propose", asked).get("error", "")
    assert "{" not in error and "imprevisto" not in error  # the doubts there were before, and no build offered
    (found,) = propose(session, "Alzata")["hides"].values()
    assert found["hidden"] > 0.4
