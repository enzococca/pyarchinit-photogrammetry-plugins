"""The restoration elevation drawn: the plate (SVG, PDF) with the four states - original stones, restored, lost,
hypothesis -, the DXF with a layer per state and the table of their areas; on a plane and on a wall traced on the plan."""
from __future__ import annotations

import logging
import re
import sys

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the outputs live on the program's elevations")
trimesh = pytest.importorskip("trimesh", reason="the meshes of the hypotheses")

import conservation_samples as S  # noqa: E402
from ppg_conservation import compare, outputs, records, restoration, vocabulary  # noqa: E402
from ppg_conservation import plate as plate_mod  # noqa: E402

Z0 = S.Z0
TOP = Z0 + S.WALL_HEIGHT
RAISED = (0.0, TOP, 6.0, TOP + 0.5)  # courses built over the old top
LOST = (4.6, Z0 + 0.8, 5.6, Z0 + 1.6)
HYPOTHESIS = (1.0, TOP + 0.5, 2.5, TOP + 2.0)  # over the wall as it stands
STATES = ("Originale (pietre) / Original (stones)", "Restaurato / Restored", "Perso / Lost", "Ipotesi / Hypothesis")


def stones(u0=0.0, v0=Z0, length=S.WALL_LENGTH, height=S.WALL_HEIGHT, w=0.5, h=0.25, joint=0.02):
    """Courses of squared stones, staggered, with their joints."""
    out = []
    for r in range(int(round(height / h))):
        x = u0 - (w / 2 if r % 2 else 0.0)
        while x < u0 + length - 1e-9:
            a, b = max(x, u0) + joint / 2, min(x + w, u0 + length) - joint / 2
            if b - a > 0.05:
                out.append(S.box((a, v0 + r * h + joint / 2, b, v0 + (r + 1) * h - joint / 2)))
            x += w
    return out


def put_stones(chunk, eid, polygons):
    frames = chunk.meta.setdefault("drawings", {}).setdefault("frames", {})
    frames.setdefault(eid, {}).setdefault("stones", {})[eid] = [p.wkt for p in polygons]


def put_hypothesis(chunk, name, b, d=(-0.3, 0.1)):
    """A virtual proxy: a solid on the wall of the samples over the box ``b`` of the elevation."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    x, y = S.WORLD[:2]
    mesh = trimesh.creation.box(bounds=[[x + b[0], y - d[1], b[1]], [x + b[2], y - d[0], b[3]]])
    (chunk.data_dir / "proxies").mkdir(parents=True, exist_ok=True)
    write_mesh_ply(chunk.data_dir / "proxies" / f"{name}.ply", np.asarray(mesh.vertices, float),
                   np.asarray(mesh.faces), double=True)
    chunk.meta.setdefault("proxies", []).append({"name": name, "tipo": "USVs", "us": name[4:], "area": None,
                                                 "file": f"proxies/{name}.ply", "virtual": True})


def restored(chunk, cid, geom, pair, **more):
    return records.add_feature(chunk, cid, "treatment", "INT.REINTEGRATION", geom, pair=pair,
                               treatment={"technique": "INT.REINTEGRATION", "done": True}, **more)


def lost(chunk, cid, geom, pair, **more):
    return records.add_feature(chunk, cid, "loss", "LOSS.MATERIAL", geom, pair=pair, **more)


def wall(tmp_path):
    """``(doc, earlier chunk, its campaign, later chunk, its campaign)``: the wall of 2017 with its stones, raised by
    half a metre in 2024, with a restored band, a loss and a hypothesis over the top."""
    doc, ch, entry = S.face(tmp_path)
    other = S.second_chunk(doc, label="Muro 2024", height=S.WALL_HEIGHT + 0.5)
    taller = compare.ensure_elevation(other, dict(entry, bounds=[0.0, Z0, S.WALL_LENGTH, TOP + 0.5]))
    a = records.new_campaign(ch, entry["id"], date="2017-05-14", name="Rilievo 2017")
    b = records.new_campaign(other, taller["id"], date="2024-05-14", name="Rilievo 2024")
    put_stones(ch, entry["id"], stones())
    pair = [a["id"], b["id"]]
    restored(other, b["id"], S.box(RAISED), pair)
    lost(other, b["id"], S.box(LOST), pair)
    put_hypothesis(other, "USVs101", HYPOTHESIS)
    return doc, ch, a, other, b


def svg_of(made) -> str:
    return made["svg"].read_text(encoding="utf-8")


def group(svg: str, gid: str) -> str:
    """The element of the plate with the id ``gid``, up to the end of its first path."""
    found = re.search(rf'<g id="{gid}">.*?</g>', svg, re.S)
    assert found, gid
    return found.group(0)


def test_overlays_hold_stones_and_hypotheses(tmp_path):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    s, h = restoration.overlays(doc, other, b["id"])
    assert (s.key, s.style, s.layer, s.labels) == ("stones", "solid", "ORIGINALE_PIETRE", None)
    assert len(s.geoms) == len(stones())
    assert (h.key, h.style, h.layer, h.labels) == ("hypotheses", "dashed", "IPOTESI", ["USVs101"])
    assert h.geoms[0].symmetric_difference(S.box(HYPOTHESIS)).area < 1e-3
    used = {vocabulary.legend(other)[c]["colour"] for c in ("INT.REINTEGRATION", "LOSS.MATERIAL")}
    assert s.colour != h.colour and not {s.colour, h.colour} & used


def test_plate_has_four_states_in_legend(tmp_path):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")
    assert set(made) == {"svg", "pdf", "dxf", "xlsx", "report"} and made["pdf"].read_bytes()[:4] == b"%PDF"
    svg = svg_of(made)
    at = [svg.index(x) for x in STATES]
    assert at == sorted(at)
    assert all(svg.count(x) == 1 for x in STATES)
    assert "Rilievo 2017" in svg and "2017-05-14" in svg and "Rilievo 2024" in svg  # the campaigns compared
    assert "INT.REINTEGRATION" not in svg and "LOSS.MATERIAL" not in svg  # one line per state
    # the default folder is the campaign's
    default = restoration.restoration_outputs(doc, other, b["id"])
    assert default["xlsx"].parent == records.campaign_folder(other, b["elevation"], b["id"]) / "restauro"


def test_legend_lists_only_the_states_present(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    lost(ch, b["id"], S.box(LOST), None)
    svg = svg_of(outputs.plate(ch, b["id"], tmp_path / "o", formats=("svg",),
                               overlays=restoration.overlays(doc, ch, b["id"])))
    assert [x in svg for x in STATES] == [False, False, True, False]
    window = (0.0, Z0, 2.0, Z0 + 1.0)  # the loss is out of it
    svg = svg_of(outputs.plate(ch, b["id"], tmp_path / "w", formats=("svg",), bounds=window, overlays=[]))
    assert not any(x in svg for x in STATES)


def test_other_features_keep_their_legend(tmp_path):
    doc, _ch, _a, other, b = wall(tmp_path)
    records.add_feature(other, b["id"], "decay", "ISCS.CRUST.BLACK_CRUST", S.box(S.BLACK_CRUST))
    svg = svg_of(outputs.plate(other, b["id"], tmp_path / "o", formats=("svg",),
                               overlays=restoration.overlays(doc, other, b["id"])))
    assert svg.index("Perso / Lost") < svg.index("ISCS.CRUST.BLACK_CRUST")


def test_hypothesis_drawn_dashed_last(tmp_path):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    made = outputs.plate(other, b["id"], tmp_path / "o", overlays=restoration.overlays(doc, other, b["id"]))
    svg = svg_of(made)
    ids = ["state-original", "state-restored", "state-lost", "state-hypothesis"]
    at = [svg.index(f'id="{x}') for x in ids]
    assert at[0] < min(at[1:3]) and max(at[1:3]) < at[3]
    hyp, orig = group(svg, "state-hypothesis-0"), group(svg, "state-original")
    assert "stroke-dasharray" in hyp and "fill: none" in hyp and "fill: url" not in hyp
    assert "stroke-dasharray" not in orig and "fill: none" in orig and "fill: url" not in orig
    assert "USVs101" in svg
    # never clipped upwards: the frame grows, and the scale with it
    assert made["bounds"][3] > HYPOTHESIS[3]
    u0, v0, u1, v1 = made["bounds"]
    assert (v1 - v0) * 1000.0 / made["scale"] <= plate_mod.SHEET[1]


def test_bounds_of_the_face_grow_to_the_hypotheses(tmp_path):
    doc, _ch, _a, other, b = wall(tmp_path)
    over = restoration.overlays(doc, other, b["id"])
    assert plate_mod.frame(other, b["id"], "face")[3] == pytest.approx(TOP + 0.5)
    assert plate_mod.frame(other, b["id"], "face", overlays=over)[3] > HYPOTHESIS[3]


@pytest.mark.parametrize("bounds", [(0.5, TOP + 1.0, 3.0, TOP + 2.2)])
def test_a_window_over_the_face_has_no_orthophoto(tmp_path, bounds):
    doc, _ch, _a, other, b = wall(tmp_path)
    made = outputs.plate(other, b["id"], tmp_path / "o", formats=("svg",), bounds=bounds,
                         overlays=restoration.overlays(doc, other, b["id"]))
    assert made["bounds"] == pytest.approx(bounds) and "state-hypothesis" in svg_of(made)


def test_epochs_in_the_legend_and_colours_of_their_own(tmp_path, monkeypatch):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    restored(ch, b["id"], S.box(LOST), None)  # its colour is in use
    taken = vocabulary.legend(ch)["INT.REINTEGRATION"]["colour"]

    def h(name, epoch, colour, u):
        return {"name": name, "epoch": epoch, "colour": colour, "outline": S.box((u, Z0, u + 0.5, TOP)), "chunk": "x"}

    monkeypatch.setattr(restoration, "hypothesis_outlines", lambda *_a: [
        h("USV1", "Fase I", "#CC6633", 0.5), h("USV2", "Fase II", taken.upper(), 1.5), h("USV3", None, None, 2.5),
        h("USV4", "Fase I", "#CC6633", 3.5), h("USV5", "Fase III", "#FFFFFF", 4.5), h("USV6", "Fase IV", "red?", 5.0)])
    over = [o for o in restoration.overlays(doc, ch, b["id"]) if o.key == "hypotheses"]
    assert [o.labels for o in over] == [["USV1 (Fase I)", "USV4 (Fase I)"], ["USV2 (Fase II)"],
                                        ["USV3", "USV5 (Fase III)", "USV6 (Fase IV)"]]
    assert over[0].colour.lower() == "#cc6633" and over[1].colour.lower() != taken.lower()
    assert len({o.colour.lower() for o in over}) == 3
    svg = svg_of(outputs.plate(ch, b["id"], tmp_path / "o", formats=("svg",), overlays=over))
    assert "Ipotesi / Hypothesis: Fase I<" in svg and "Ipotesi / Hypothesis: Fase II<" in svg
    assert "USV4 (Fase I)" in svg


def test_dxf_has_the_four_layers(tmp_path):
    import ezdxf

    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    d = ezdxf.readfile(restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")["dxf"])
    assert {"ORIGINALE_PIETRE", "RESTAURO", "PERSO", "IPOTESI", "BORDO", "QUOTE"} <= {x.dxf.name for x in d.layers}
    msp = d.modelspace()
    assert len(msp.query('LWPOLYLINE[layer=="ORIGINALE_PIETRE"]')) == len(stones())
    (hyp,) = msp.query('LWPOLYLINE[layer=="IPOTESI"]')
    assert hyp.dxf.linetype == "DASHED" and hyp.closed and d.layers.get("IPOTESI").dxf.linetype == "DASHED"
    assert max(p[1] for p in hyp.get_points()) == pytest.approx(HYPOTHESIS[3], abs=1e-4)
    assert not msp.query('HATCH[layer=="IPOTESI"]') and not msp.query('HATCH[layer=="ORIGINALE_PIETRE"]')
    assert [x.dxf.text for x in msp.query('TEXT[layer=="IPOTESI"]')] == ["USVs101"]
    patterns = {msp.query(f'HATCH[layer=="{x}"]')[0].dxf.pattern_name for x in ("RESTAURO", "PERSO")}
    assert len(patterns) == 2
    # the heights: a line and its value in metres
    lines, texts = msp.query('LINE[layer=="QUOTE"]'), msp.query('TEXT[layer=="QUOTE"]')
    assert len(lines) == len(texts) >= 3
    for line, text in zip(lines, texts):
        assert line.dxf.start.y == line.dxf.end.y == pytest.approx(float(text.dxf.text.replace(",", ".")), abs=0.006)
    # the hypotheses over everything
    layers = [e.dxf.layer for e in msp]
    assert layers.index("ORIGINALE_PIETRE") < layers.index("RESTAURO") < layers.index("IPOTESI")


def test_plate_on_a_wall_path(tmp_path):
    import ezdxf

    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, ch, entry = S.traced(tmp_path)
    assert entry["frame"]["kind"] == "path"
    a = records.new_campaign(ch, entry["id"], date="2017-05-14", name="2017")
    b = records.new_campaign(ch, entry["id"], date="2024-05-14", name="2024")
    put_stones(ch, entry["id"], stones(length=S.L_A + S.L_B))
    pair = [a["id"], b["id"]]
    restored(ch, b["id"], S.box((3.0, TOP - 0.5, 5.0, TOP)), pair)  # round the corner
    lost(ch, b["id"], S.box((6.0, Z0 + 1.0, 6.6, Z0 + 1.6)), pair)
    put_hypothesis(ch, "USVs7", (1.0, TOP, 2.0, TOP + 1.0))
    made = restoration.restoration_outputs(doc, ch, b["id"], tmp_path / "out")
    svg = svg_of(made)
    assert all(x in svg for x in STATES) and "USVs7" in svg
    d = ezdxf.readfile(made["dxf"])
    assert {"ORIGINALE_PIETRE", "RESTAURO", "PERSO", "IPOTESI"} <= {x.dxf.name for x in d.layers}


def test_without_masonry_no_stones_layer(tmp_path, monkeypatch, caplog):
    import ezdxf

    doc, _ch, _a, other, b = wall(tmp_path)
    for name in [m for m in sys.modules if m.split(".")[0] == "ppg_masonry"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "ppg_masonry", None)  # importing it fails
    with caplog.at_level(logging.INFO, "ppg_conservation"):
        made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")
    assert "murature" in caplog.text
    svg = svg_of(made)
    assert [x in svg for x in STATES] == [False, True, True, True]
    assert "ORIGINALE_PIETRE" not in {x.dxf.name for x in ezdxf.readfile(made["dxf"]).layers}


def test_stones_of_another_frame_are_never_drawn(tmp_path, caplog):
    from pyarchinit_photogrammetry.engine.elevation import build_elevation, plane_from_line, with_heights

    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, ch, a, other, b = wall(tmp_path)
    p = S.WORLD[:2]
    moved = build_elevation(ch, with_heights(plane_from_line(ch, p + [1.0, 0.0], p + [5.0, 0.0],
                                                             side=p + [3.0, -5.0])), S.RESOLUTION, "Altro",
                            depth=(-0.5, 0.5), bounds=(0.0, Z0, 4.0, TOP))
    put_stones(ch, moved["id"], stones(length=4.0))
    assert [o.key for o in restoration.overlays(doc, other, b["id"], stones_eid=a["elevation"])] == \
        ["stones", "hypotheses"]
    with caplog.at_level(logging.WARNING, "ppg_conservation"):
        assert [o.key for o in restoration.overlays(doc, other, b["id"], stones_eid=moved["id"])] == ["hypotheses"]
    assert "pietre" in caplog.text
    ch.crs = "EPSG:32634"  # the same numbers in another system
    assert [o.key for o in restoration.overlays(doc, other, b["id"])] == ["hypotheses"]


def test_the_most_recent_earlier_campaign_gives_the_stones(tmp_path, caplog):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, ch, a, other, b = wall(tmp_path)
    entry = other.meta["elevations"][0]
    mid = records.new_campaign(other, entry["id"], date="2020-05-14", name="2020")
    put_stones(other, entry["id"], stones()[:3])
    lost(other, b["id"], S.box((0.2, Z0, 0.5, Z0 + 0.3)), [mid["id"], b["id"]])
    with caplog.at_level(logging.INFO, "ppg_conservation"):
        s = restoration.overlays(doc, other, b["id"])[0]
    assert s.key == "stones" and len(s.geoms) == 3 and "2020" in caplog.text


def test_areas_table(tmp_path):
    import openpyxl

    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, a, other, b = wall(tmp_path)
    u0, v0, u1, v1 = LOST
    lost(other, b["id"], S.box((u0, v0, u1, v1 + 0.2)), [a["id"], b["id"]])  # over the first: counted once
    lost(other, b["id"], S.box((0, Z0, 1, TOP)), [a["id"], b["id"]], status="proposed")  # not accepted: left out
    sheet = openpyxl.load_workbook(restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")["xlsx"])
    assert sheet.sheetnames == ["Stati"]
    head, *rows = [list(r) for r in sheet["Stati"].iter_rows(values_only=True)]
    at = {name: head.index(name) for name in ("Stato", "Parti", "Pietre", "Area (m²)", "Campagna precedente",
                                              "Campagna successiva", "Note")}
    by = {r[at["Stato"]]: r for r in rows}
    assert list(by) == ["Originale", "Restaurato", "Perso", "Ipotesi"]
    n = len(stones())
    assert by["Originale"][at["Pietre"]] == n
    assert by["Originale"][at["Area (m²)"]] == pytest.approx(sum(p.area for p in stones()), abs=1e-3)
    assert by["Restaurato"][at["Parti"]] == 1 and by["Restaurato"][at["Area (m²)"]] == pytest.approx(3.0)
    assert by["Perso"][at["Parti"]] == 2 and by["Perso"][at["Area (m²)"]] == pytest.approx(1.0)
    for name in ("Restaurato", "Perso"):
        assert by[name][at["Campagna precedente"]] == "Rilievo 2017"
        assert by[name][at["Campagna successiva"]] == "Rilievo 2024"
        assert "2017-05-14" in by[name] and "2024-05-14" in by[name]
    assert by["Ipotesi"][at["Area (m²)"]] == pytest.approx(2.25, abs=1e-3)
    assert "ipotetica" in by["Ipotesi"][at["Note"]]
    original = by["Originale"]
    assert original[at["Campagna precedente"]] == "Rilievo 2017" and "2017-05-14" in original
    assert original[at["Campagna successiva"]] is None


def test_a4_is_portrait_and_cuts_nothing(tmp_path):
    doc, _ch, _a, other, b = wall(tmp_path)
    over = restoration.overlays(doc, other, b["id"])
    made = outputs.plate(other, b["id"], tmp_path / "o", formats=("svg",), overlays=over, paper="A4")
    size = [float(x) / 72 * 25.4 for x in re.search(r'<svg[^>]*width="([0-9.]+)pt" height="([0-9.]+)pt"',
                                                    svg_of(made)).groups()]
    assert size == pytest.approx([210.0, 297.0], abs=0.1)
    u0, _v0, u1, _v1 = made["bounds"]
    assert (u1 - u0) * 1000.0 / made["scale"] <= 210.0 - 2 * plate_mod.MARGIN_MM
    with pytest.raises(ValueError):
        outputs.plate(other, b["id"], tmp_path / "o", paper="A5")


def test_ordinary_plate_draws_losses(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    lost(ch, b["id"], S.box((2.0, TOP - 0.5, 3.0, TOP + 0.4)), None)  # the top that fell: over the later face
    leg = vocabulary.legend(ch)["LOSS.MATERIAL"]
    made = outputs.plate(ch, b["id"], tmp_path / "o", formats=("svg",))
    svg = svg_of(made)
    assert f"stroke: {leg['colour']}" in group(svg, "state-lost-0") and "fill: url" in group(svg, "state-lost-0")
    assert made["bounds"][3] >= TOP + 0.4
    assert "[LOSS.MATERIAL]" in svg and "Perso / Lost" not in svg  # the ordinary legend
    out = outputs.export_campaign(ch, b["id"], tmp_path / "x")
    assert 'id="state-lost' in out["plate_svg"].read_text(encoding="utf-8")


def test_without_overlays_nothing_changes(tmp_path):
    import ezdxf

    doc, _ch, _a, other, b = wall(tmp_path)
    svg = svg_of(outputs.plate(other, b["id"], tmp_path / "o", formats=("svg",)))
    assert not any(x in svg for x in STATES) and "INT.REINTEGRATION" in svg
    names = {x.dxf.name for x in ezdxf.readfile(outputs.dxf(other, b["id"], tmp_path / "o.dxf")).layers}
    assert {"RESTAURO", "PERSO", "BORDO"} <= names and not {"QUOTE", "IPOTESI", "ORIGINALE_PIETRE"} & names


def _by_hand(tmp_path, done):
    """The wall with one more part drawn by hand, without a pair: a reintegration done, or planned."""
    doc, ch, a, other, b = wall(tmp_path)
    part = (2.0, Z0 + 1.0, 3.0, Z0 + 1.5)
    records.add_feature(other, b["id"], "treatment", "INT.REINTEGRATION", S.box(part),
                        treatment={"technique": "INT.REINTEGRATION", "done": done})
    return doc, ch, a, other, b


def _states(made) -> dict:
    import openpyxl

    head, *rows = openpyxl.load_workbook(made["xlsx"])["Stati"].iter_rows(values_only=True)
    return {r[0]: dict(zip(head, r)) for r in rows}


def test_a_part_restored_by_hand_is_restored_everywhere(tmp_path):
    import ezdxf

    doc, _ch, _a, other, b = _by_hand(tmp_path, done=True)
    made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")
    svg = svg_of(made)
    assert svg.count("Restaurato / Restored") == 1 and "INT.REINTEGRATION" not in svg  # one swatch
    assert 'id="state-restored-1"' in svg
    d = ezdxf.readfile(made["dxf"])
    assert "INTERVENTI" not in {x.dxf.name for x in d.layers}
    assert len(d.modelspace().query('HATCH[layer=="RESTAURO"]')) == 2
    row = _states(made)["Restaurato"]
    assert row["Parti"] == 2 and row["Area (m²)"] == pytest.approx(3.5)
    # the ordinary drawing keeps its layer: no pair, an intervention
    plain = ezdxf.readfile(outputs.dxf(other, b["id"], tmp_path / "o.dxf"))
    assert len(plain.modelspace().query('HATCH[layer=="INTERVENTI"]')) == 1


def test_a_planned_reintegration_is_left_out(tmp_path, caplog):
    import ezdxf

    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    lost(ch, b["id"], S.box(LOST), None)
    records.add_feature(ch, b["id"], "treatment", "INT.REINTEGRATION", S.box((0.6, Z0 + 1.0, 1.0, Z0 + 1.5)),
                        treatment={"technique": "INT.REINTEGRATION", "done": False})
    with caplog.at_level(logging.INFO, "ppg_conservation"):
        made = restoration.restoration_outputs(doc, ch, b["id"], tmp_path / "out")
    assert "1 reintegrazion" in caplog.text
    svg = svg_of(made)
    assert "Restaurato" not in svg and "INT.REINTEGRATION" not in svg and "Interventi:" not in svg
    assert {"RESTAURO", "INTERVENTI"}.isdisjoint(x.dxf.name for x in ezdxf.readfile(made["dxf"]).layers)
    assert _states(made)["Restaurato"]["Parti"] == 0
    assert plate_mod.frame(ch, b["id"], overlays=[])[0] > 2.0  # nor does it count in the frame
    assert "INT.REINTEGRATION" in svg_of(outputs.plate(ch, b["id"], tmp_path / "o", formats=("svg",)))


@pytest.mark.parametrize("code, done", [("INT.REINTEGRATION", False), ("INT.REPOINTING", True)])
def test_dxf_draws_every_restored_part_as_the_state(tmp_path, code, done):
    import ezdxf

    doc, _ch, a, other, b = wall(tmp_path)
    records.add_feature(other, b["id"], "treatment", code, S.box((2.0, Z0 + 1.0, 3.0, Z0 + 1.5)),
                        treatment={"technique": code, "done": done}, pair=[a["id"], b["id"]])
    made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")
    msp = ezdxf.readfile(made["dxf"]).modelspace()
    lines, hatches = msp.query('LWPOLYLINE[layer=="RESTAURO"]'), msp.query('HATCH[layer=="RESTAURO"]')
    assert len(lines) == len(hatches) == 2
    leg = vocabulary.legend(other)["INT.REINTEGRATION"]
    assert {h.dxf.pattern_name for h in hatches} == {leg["hatch"]["dxf"]}
    assert {outputs._rgb(leg["colour"])} == {e.rgb for e in (*lines, *hatches)}
    assert all(e.dxf.linetype.upper() != "DASHED" for e in lines)


def test_dxf_texts_are_2_mm_on_the_plate(tmp_path):
    import ezdxf

    doc, _ch, _a, other, b = wall(tmp_path)
    for scale in (50, 200):
        made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / str(scale), scale=scale)
        msp = ezdxf.readfile(made["dxf"]).modelspace()
        for layer in ("QUOTE", "IPOTESI"):
            heights = [e.dxf.height for e in msp.query(f'TEXT[layer=="{layer}"]')]
            assert heights and heights == pytest.approx([0.002 * scale] * len(heights))


def test_stone_lines_thinner_at_small_scales():
    widths = [plate_mod.stone_width(n) for n in (20, 100, 200, 500, 1000)]
    assert widths[:2] == [0.45, 0.45] and widths[3] == pytest.approx(0.15, abs=0.005)
    assert widths[1] > widths[2] > widths[3] >= widths[4] > 0


def test_stones_of_a_chosen_elevation(tmp_path):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    entry = other.meta["elevations"][0]
    mid = records.new_campaign(other, entry["id"], date="2020-05-14", name="2020")
    put_stones(other, entry["id"], stones()[:3])
    made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out", stones_eid=entry["id"])
    row = _states(made)["Originale"]
    assert row["Pietre"] == 3 and row["Campagna precedente"] == "2020" and row["Data precedente"] == mid["date"]
