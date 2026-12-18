"""A solid raised on remains that lean stays as the user has it: the model neither tilts nor deforms it afterwards, by whatever tool, and
one changed in another way is no longer made again by the buttons of its card."""
from __future__ import annotations

import json

import pytest
import test_recon_shapes
from test_recon_lean import LEAN, chose, tower
from test_recon_shapes import run

from ppg_blender_em import recon_guard

blender, session = test_recon_shapes.blender, test_recon_shapes.session  # the fixtures

TILTS = [
    ("object", {"action": "transform", "objects": ["Rialzo"], "rotation": [0, 0.1309, 0]}),
    ("object", {"action": "transform", "objects": ["Rialzo"], "rotation": [7.5, 0, 0]}),
    ("object", {"action": "transform", "objects": ["Rialzo"], "rotation": [0, -7.5, 30], "relative": True}),
    ("object", {"action": "transform", "objects": ["Rial*"], "location": [0, 0, 1], "rotation": [0, 7.5, 0], "yaw_only": True}),
    ("object", {"action": "duplicate", "objects": ["Rialzo"], "name": "Copia", "rotation": [0, 7.5, 0]}),
    ("set", {"target": "object:Rialzo", "values": {"rotation_euler": [0, 0.1309, 0]}}),
    ("set", {"target": "object:Rialzo", "values": {"rotation_euler[1]": 0.1309}}),
    ("set", {"target": 'objects["Rialzo"]', "values": {"rotation_euler[0]": -0.2}}),
    ("mesh_edit", {"op": "set_geometry", "objects": ["Rialzo"], "verts": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0.4, 0, 3]], "faces": [[0, 1, 2], [0, 1, 3], [1, 2, 3], [2, 0, 3]]}),
    ("mesh_edit", {"op": "extrude", "objects": ["Rialzo"], "delta": [0.4, 0, 3]}),
    ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "SIMPLE_DEFORM", "props": {"deform_method": "BEND", "angle": 0.13}}),
    ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "CAST", "props": {"factor": 0.5}}),
    ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "SHRINKWRAP", "props": {"target": "Rilievo"}}),
    ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "ARRAY", "props": {"use_object_offset": True, "offset_object": "Rilievo"}}),
    ("modifier", {"action": "set", "objects": ["Rialzo"], "name": "Piega", "props": {"deform_method": "BEND", "angle": 0.13}}),
    ("set", {"target": 'objects["Rialzo"].modifiers["Piega"]', "values": {"angle": 0.13}}),
    ("object", {"action": "drape", "objects": ["Rialzo"], "surface": ["Rilievo"], "align_normal": True}),
    ("object", {"action": "scatter", "objects": ["Rialzo"], "surface": ["Rilievo"], "count": 3, "align_normal": True}),
]


def raised(session, blender, **more):
    tower(blender)
    return run(session, "build", tool="solid", arguments={"name": "Rialzo", **LEAN, **more}, epoch="Fase II")


def refused(session, blender, tool, arguments) -> str:
    sent = len(blender.sent)
    error = session.run("build", {"tool": tool, "arguments": arguments, "epoch": "Fase II"})["error"]
    assert len(blender.sent) == sent, error
    return error


@pytest.mark.parametrize("tool, arguments", TILTS, ids=[f"{t} {a.get('action') or a.get('op') or a['target']} {k}" for k, (t, a) in enumerate(TILTS)])
def test_the_model_does_not_tilt_what_was_raised_upright(session, blender, tool, arguments):
    """R31 again: the card says "raised upright", and only the user's button makes it lean. Also in a batch."""
    raised(session, blender)
    for call in ((tool, arguments), ("batch", {"steps": [{"op": tool, "args": arguments}]})):
        error = refused(session, blender, *call)
        assert "soltanto l'utente" in error and "«Segui l'asse dei resti»" in error and "pulsante" in error and "«Rialzo»" in error, error
    mark = json.loads(blender.objects["Rialzo"]["props"]["ppg_axis"])
    assert mark["follows"] is False and "ppg_call" in blender.objects["Rialzo"]["props"]


def test_nor_in_the_build_that_raises_it(session, blender):
    """The marks are not in the scene yet: the same build that makes the solid cannot tilt it."""
    tower(blender)
    error = refused(session, blender, "batch", {"steps": [{"op": "solid", "args": {"name": "Rialzo", **LEAN}},
                                                          {"op": "object", "args": {"action": "transform", "objects": ["Rialzo"], "rotation": [0, 0.1309, 0]}}]})
    assert "Passo 2" in error and "soltanto l'utente" in error and "«Segui l'asse dei resti»" in error


def test_nor_through_what_it_hangs_from(session, blender):
    """An empty it is parented to is not tilted either."""
    raised(session, blender)
    run(session, "build", tool="object", arguments={"action": "create", "kind": "empty", "name": "Perno"}, epoch="Fase II")
    blender.objects["Rialzo"]["parent"] = "Perno"  # as the user did in Blender
    for arguments in ({"action": "transform", "objects": ["Perno"], "rotation": [0, 7.5, 0]}, {"action": "drape", "objects": ["Perno"], "surface": ["Rilievo"], "align_normal": True}):
        error = refused(session, blender, "object", arguments)
        assert "soltanto l'utente" in error and "«Rialzo»" in error
    assert "soltanto l'utente" in refused(session, blender, "set", {"target": "object:Perno", "values": {"rotation_euler[1]": 0.13}})


def test_a_copy_is_not_tilted_either(session, blender):
    """It keeps the mark of how it stands, not the call that makes the first again."""
    raised(session, blender)
    run(session, "build", tool="object", arguments={"action": "duplicate", "objects": ["Rialzo"], "name": "Copia", "location": [30, 0, 0], "rotation": [0, 0, 40]}, epoch="Fase II")
    copy = blender.objects["Copia"]["props"]
    assert json.loads(copy["ppg_axis"])["follows"] is False and "ppg_call" not in copy and "ppg_regular" not in copy
    assert "soltanto l'utente" in refused(session, blender, "object", {"action": "transform", "objects": ["Copia"], "rotation": [0, 7.5, 0]})


def test_what_does_not_tilt_it_is_done(session, blender):
    """Turned about z, moved, made larger; a bevel, a boolean, a modifier that deforms nothing; another solid is tilted as before."""
    raised(session, blender)
    run(session, "build", tool="object", arguments={"action": "create", "kind": "cube", "name": "Trave", "rotation": [0, 30, 0]}, epoch="Fase II")
    for tool, arguments in (("object", {"action": "transform", "objects": ["Rialzo"], "rotation": [0, 0, 30], "location": [1, 0, 2], "scale": [1, 1, 1.2]}),
                            ("object", {"action": "transform", "objects": ["Trave"], "rotation": [10, 30, 0]}),
                            ("set", {"target": "object:Rialzo", "values": {"rotation_euler": [0, 0, 0.5], "location[2]": 2.5}}),
                            ("mesh_edit", {"op": "bevel", "objects": ["Rialzo"], "distance": 0.02}),
                            ("mesh_edit", {"op": "extrude", "objects": ["Rialzo"], "delta": [0, 0, 0.5]}),
                            ("mesh_edit", {"op": "boolean", "objects": ["Rialzo"], "other": "Trave", "keep_other": True, "mode": "difference"}),
                            ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "BEVEL", "props": {"width": 0.02}}),
                            ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "SMOOTH", "props": {"factor": 0.5}}),
                            ("modifier", {"action": "add", "objects": ["Rialzo"], "type": "MIRROR", "props": {"use_axis": [True, False, False]}}),
                            ("modifier", {"action": "add", "objects": ["Trave"], "type": "SIMPLE_DEFORM", "props": {"angle": 0.2}}),
                            ("object", {"action": "drape", "objects": ["Rialzo"], "surface": ["Rilievo"]})):
        run(session, "build", tool=tool, arguments=arguments, epoch="Fase II")
    assert json.loads(blender.objects["Rialzo"]["props"]["ppg_axis"])["follows"] is False  # still said, and still not to be tilted
    assert "soltanto l'utente" in refused(session, blender, "object", {"action": "transform", "objects": ["Rialzo"], "rotation": [0, 7.5, 0]})


@pytest.mark.parametrize("tool, arguments, plan", [
    ("object", {"action": "transform", "objects": ["Rialzo"], "location": [1, 0, 2]}, False),
    ("object", {"action": "transform", "objects": ["Rialzo"], "scale": [1.5, 1, 1]}, False),
    ("set", {"target": "object:Rialzo", "values": {"location[0]": 3.0}}, False),
    ("mesh_edit", {"op": "bevel", "objects": ["Rialzo"], "distance": 0.02}, True),
    ("mesh_edit", {"op": "boolean", "objects": ["Rialzo"], "other": "US13", "keep_other": True, "mode": "difference"}, True),
    ("modifier", {"action": "apply", "objects": ["Rialzo"], "name": "Smusso"}, True),
    ("object", {"action": "join", "objects": ["Rialzo", "Trave"]}, True),
])
def test_a_solid_changed_afterwards_is_not_made_again_by_the_button(session, blender, tool, arguments, plan):
    """The button makes the solid as its call did: it would take the change away, or put back what was moved. The call goes, the model is
    told, and the button with it; what is said of a plan that is no longer where it was goes too."""
    raised(session, blender, regular=False)
    blender.objects["Rialzo"]["props"]["ppg_regular"] = json.dumps({"made": False, "greatest_m": 0.33, "place": {"side": "ne", "end": "", "ring": "", "part": "", "along": 2.0}})
    run(session, "build", tool="object", arguments={"action": "create", "kind": "cube", "name": "Trave"}, epoch="Fase II")
    assert session.state()["choices"] == {"Rialzo": ["lean", "regular"]}
    said = run(session, "build", tool=tool, arguments=arguments, epoch="Fase II")
    props = blender.objects["Rialzo"]["props"]
    assert "ppg_call" not in props and "ppg_axis" in props and ("ppg_regular" in props) == plan
    note, = [n for n in said["notes"] if "pulsant" in n]
    assert "«Rialzo»" in note and "rifatto con solid" in note and "Dillo all'utente" in note
    assert session.state()["choices"] == {}
    with pytest.raises(recon_guard.Refused, match="Nessun solido"):
        session.rebuild(["Rialzo"], "lean")
    later = run(session, "build", tool="object", arguments={"action": "transform", "objects": ["Rialzo"], "location": [0, 0, 9]}, epoch="Fase II").get("notes", [])
    assert not any("pulsant" in n for n in later) and len(later) == plan and "ppg_regular" not in props  # said once; moved, the plan is no longer where its mark says
    assert all("quanto la pianta dista dai resti" in n for n in later)


def test_what_leaves_it_as_its_call_made_it_keeps_the_button(session, blender):
    raised(session, blender)
    for tool, arguments in (("material", {"action": "set", "name": "Pietra", "base_color": [0.6, 0.5, 0.4], "objects": ["Rialzo"]}),
                            ("mesh_edit", {"op": "shade_flat", "objects": ["Rialzo"]}),
                            ("object", {"action": "visibility", "objects": ["Rialzo"], "visible": True}),
                            ("object", {"action": "custom_props", "objects": ["Rialzo"], "props": {"nota": "ipotesi"}})):
        assert "notes" not in run(session, "build", tool=tool, arguments=arguments, epoch="Fase II")
    assert session.state()["choices"] == {"Rialzo": ["lean"]}


def test_what_the_user_made_lean_is_left_as_chosen(session, blender):
    """Once it follows the remains by the user's choice, the model neither turns it nor scales it unevenly: both change how it leans."""
    raised(session, blender)
    chose(session, blender)
    for arguments in ({"rotation": [0, 0, 30]}, {"scale": [1, 1, 2]}, {"scale": [-1, 1, 1]}, {"rotation": [0, 7.5, 0]}):
        error = refused(session, blender, "object", {"action": "transform", "objects": ["Rialzo"], **arguments})
        assert "soltanto l'utente" in error and "«Rialzo»" in error
    for values in ({"rotation_euler[2]": 0.5}, {"scale": [1, 1, 2]}, {"dimensions": [8, 8, 9]}):
        assert "soltanto l'utente" in refused(session, blender, "set", {"target": "object:Rialzo", "values": values})
    for tool, arguments in (("modifier", {"action": "add", "objects": ["Rialzo"], "type": "MIRROR", "props": {"use_axis": [True, False, False]}}),
                            ("mesh_edit", {"op": "symmetrize", "objects": ["Rialzo"], "mode": "POSITIVE_X"})):
        assert "dall'altra parte" in refused(session, blender, tool, arguments)
    run(session, "build", tool="object", arguments={"action": "transform", "objects": ["Rialzo"], "location": [0, 0, 0.1], "scale": [1.1, 1.1, 1.1], "rotation": [0, 0, 0]}, epoch="Fase II")
    mark = json.loads(blender.objects["Rialzo"]["props"]["ppg_axis"])
    assert mark["follows"] is True and mark["by"] == "user"


def test_a_mark_that_cannot_be_read_protects_as_the_strictest(session, blender):
    raised(session, blender)
    blender.objects["Rialzo"]["props"]["ppg_axis"] = "{"
    assert "soltanto l'utente" in refused(session, blender, "object", {"action": "transform", "objects": ["Rialzo"], "rotation": [0, 0, 30]})


def test_no_copies_of_a_solid_with_a_button_are_scattered(session, blender):
    """Each would bear the call of the first: the button would make them all again in its place."""
    run(session, "build", tool="solid", arguments={"name": "Muro", "outline": "US12", "z": [0.8, 3.0]}, epoch="Fase II")
    blender.objects["Muro"]["props"]["ppg_call"] = json.dumps({"tool": "solid", "arguments": {"name": "Muro", "outline": "US12", "z": [0.8, 3.0]}})
    error = refused(session, blender, "object", {"action": "scatter", "objects": ["Muro"], "surface": ["Rilievo"], "count": 3})
    assert "non se ne spargono copie" in error and "duplicalo" in error


def test_it_is_not_hung_from_anything(session, blender):
    """A parent that is turned would tilt it, where the server keeps its place from the parent: not from one made tilted in the same
    batch, nor from one that is there, nor through what it hangs from already. Others may hang from it, and it may be set free."""
    raised(session, blender)
    for kind in ("empty", "cube"):
        error = refused(session, blender, "batch", {"steps": [
            {"op": "object", "args": {"action": "create", "kind": kind, "name": "Storto", "rotation": [0, 7.5, 0]}},
            {"op": "object", "args": {"action": "parent", "objects": ["Rialzo"], "parent": "Storto"}}]})
        assert "Passo 2" in error and "soltanto l'utente" in error and "«Segui l'asse dei resti»" in error and "«Rialzo»" in error, error
    run(session, "build", tool="batch", arguments={"steps": [{"op": "object", "args": {"action": "create", "kind": "empty", "name": n, "rotation": [0, 7.5, 0]}}
                                                             for n in ("Storto", "Perno")]}, epoch="Fase II")
    assert "soltanto l'utente" in refused(session, blender, "object", {"action": "parent", "objects": ["Rial*"], "parent": "Storto"})
    blender.objects["Rialzo"]["parent"] = "Perno"  # as the user did in Blender
    error = refused(session, blender, "object", {"action": "parent", "objects": ["Perno"], "parent": "Storto"})
    assert "soltanto l'utente" in error and "«Rialzo»" in error
    assert "ppg_call" in blender.objects["Rialzo"]["props"]
    run(session, "build", tool="object", arguments={"action": "parent", "objects": ["Storto"], "parent": "Rialzo"}, epoch="Fase II")
    run(session, "build", tool="object", arguments={"action": "parent", "objects": ["Rialzo"], "parent": ""}, epoch="Fase II")
