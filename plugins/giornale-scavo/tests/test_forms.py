"""The unit forms of the app into a PyArchInit 5 database made by the program."""
from __future__ import annotations

import pytest
from pyarchinit_photogrammetry.pyarchinit import demo_db
from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit, parse_relationships
from test_giornale import chunk_in, run, site_zip, square

from ppg_giornale_scavo import GiornaleScavoPlugin, forms
from ppg_giornale_scavo.site import read_site

SITO = "Saggio"


def form(number, kind="Strato", relations=(), **kw):
    d = {"numero": number, "tipo": kind, "definizione": "", "area": "", "dataApertura": "2026-12-22T08:00:00.000Z",
         "rapporti": [{"tipo": w, "verso": n} for w, n in relations]}
    d.update(kw)
    return d


@pytest.fixture
def pa(tmp_path):
    cfg = demo_db.create_demo_database(tmp_path / "home", demo_content=False)
    return PyArchInit.connect(config_path=cfg, media_root=tmp_path / "media")


def read(tmp_path, *items):
    return read_site(site_zip(tmp_path / "s.zip", [], unitaStratigrafiche=list(items)))


def relations(pa, us, area="1"):
    return {tuple(r) for r in parse_relationships(pa.us_record(SITO, area, str(us))["rapporti"])}


def test_the_forms_are_read_one_by_one(tmp_path):
    site = read(tmp_path, form(2, relations=[("Copre", 1), ("Copre", 2), ("Ignora", 3), ("Coperta da", 1)]), form("3"),
                form(1, relations=[("Coperta da", 2)]), form(2, "Taglio"), form(4, dataApertura="x"), 7)
    assert [(f.number, f.kind) for f in site.forms] == [(1, "Strato"), (2, "Strato")]
    assert len(site.forms_skipped) == 3
    assert sum((f.relations for f in site.forms), []) in ([("Copre", 1)], [("Coperta da", 2)])  # the pair once
    assert read_site(site_zip(tmp_path / "old.zip", [])).forms == []


def test_the_fields_go_to_their_columns(tmp_path):
    f = read(tmp_path, form(5, definizione="Battuto", colore="bruno scuro molto lungo da scrivere", munsell="10YR 4/3",
                            quotaMin=12.1, quotaMax=12.5, spessore=0.4, sigillata=True, note="nota", quadrato="B2",
                            metodoScavo="Manuale", dataChiusura="2026-12-23T08:00:00.000Z")).forms[0]
    c = forms.columns(f)
    assert (c["d_stratigrafica"], c["quota_min_abs"], c["quota_max_abs"], c["quad_par"]) == ("Battuto", 12.1, 12.5, "B2")
    assert (c["anno_scavo"], c["scavato"], c["metodo_di_scavo"]) == ("2026", "Si", "Manuale")
    assert len(c["colore"]) == 20
    text = c["osservazioni"].split("\n")
    assert text[0] == "nota" and "Munsell: 10YR 4/3" in text and "Potenza (m): 0.4" in text and "Sigillata: sì" in text
    assert "Colore: bruno scuro molto lungo da scrivere" in text and "descrizione" not in c
    wall = forms.columns(read(tmp_path, form(6, "Struttura muraria (USM)", spessore=0.6, lunghezza=3.0)).forms[0])
    assert (wall["spessore_usm"], wall["lunghezza_usm"]) == (0.6, 3.0) and wall["d_stratigrafica"].startswith("Struttura")


def test_forms_and_relationships_both_ways_and_again(tmp_path, pa):
    site = read(tmp_path, form(12, definizione="Battuto", relations=[("Tagliata da", 13)]), form(13, "Taglio"),
                form(20, "Struttura muraria (USM)", relations=[("Le si appoggia", 12)]))
    out = forms.save(pa, forms.plan(pa, site.forms, SITO), SITO)
    assert out["created"] == ["US 12", "US 13", "USM 20"] and out["relations"] == 2 and not out["missing"]
    assert relations(pa, 12) == {("Tagliato da", "13", "1", SITO), ("Si appoggia a", "20", "1", SITO)}
    assert relations(pa, 13) == {("Taglia", "12", "1", SITO)}
    assert relations(pa, 20) == {("Gli si appoggia", "12", "1", SITO)}
    assert pa.site_exists(SITO)
    out = forms.save(pa, forms.plan(pa, site.forms, SITO), SITO, fill=True)
    assert out["created"] == [] and out["relations"] == 0 and len(out["kept"]) == 3
    assert len(pa.stratigraphic_units(SITO)) == 3


def test_what_is_in_pyarchinit_is_never_changed(tmp_path, pa):
    pa.create_us(SITO, "A", "12", d_stratigrafica="Mio strato", rapporti=[("Copre", "13", "A", SITO)])
    pa.create_us(SITO, "A", "13", "US", rapporti=[("Coperto da", "12", "A", SITO)])
    site = read(tmp_path, form(12, definizione="Altro", descrizione="dal giornale", relations=[("Tagliata da", 13)]),
                form(13, "Taglio", relations=[("Copre", 99)]))
    plans = forms.plan(pa, site.forms, SITO)
    assert [(p.area, p.record is None) for p in plans] == [("A", False), ("A", False)]  # the area of the only one there
    before = pa.stratigraphic_units(SITO)
    out = forms.save(pa, plans, SITO)
    assert pa.stratigraphic_units(SITO) == before
    assert out["kept"] == ["US 12", "US 13"]
    assert out["different"] == ["12 tagliata da 13"] and out["missing"] == ["13 copre 99"]
    assert forms.save(pa, forms.plan(pa, site.forms, SITO), SITO, fill=True)["filled"] == ["US 12", "US 13"]
    rec = pa.us_record(SITO, "A", "12")
    assert (rec["d_stratigrafica"], rec["descrizione"]) == ("Mio strato", "dal giornale")


def test_a_form_left_out_is_not_written(tmp_path, pa):
    site = read(tmp_path, form(1, relations=[("Copre", 2)]), form(2))
    plans = forms.plan(pa, site.forms, SITO)
    plans[1].include = False
    out = forms.save(pa, plans, SITO)
    assert out["created"] == ["US 1"] and out["missing"] == ["1 copre 2"] and len(pa.stratigraphic_units(SITO)) == 1


def test_the_drawn_unit_knows_its_form(tmp_path):
    ch = chunk_in()
    path = site_zip(tmp_path / "s.zip", square(13, 1) + square(14, 11, d=5e-5), unitaStratigrafiche=[
        form(13, "Taglio", definizione="Taglio di fossa", area="A"), form(14, "Struttura muraria (USM)")])
    assert run(ch, path)["forms"] == 2
    cut, wall = ch.meta["drawings"]["units"]
    assert (cut["area"], cut["tipo"], cut["attributes"]["definizione"]) == ("A", "US", "Taglio di fossa")
    assert cut["attributes"]["stratigraph_index_us"] == 2 and wall["tipo"] == "USM"
    cut["area"] = "B"  # corrected in the program: kept
    run(ch, path)
    assert ch.meta["drawings"]["units"][0]["area"] == "B"


def test_the_window_asks_and_writes(tmp_path, pa, monkeypatch):
    from types import SimpleNamespace

    import pyarchinit_photogrammetry.gui.dialogs as gui
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog

    from ppg_giornale_scavo import forms_dialog

    _app = QApplication.instance() or QApplication([])
    said, seen = [], []
    monkeypatch.setattr(gui, "message", lambda _w, kind, _title, text: said.append((kind, text)))
    path = site_zip(tmp_path / "s.zip", [], unitaStratigrafiche=[form(1, relations=[("Copre", 2)]), form(2), form(3)])

    class Fake(forms_dialog.FormsDialog):
        def __init__(self, _parent, *args):
            super().__init__(None, *args)

        def exec(self):
            seen.append(self.status.text())
            self.table.item(2, 0).setCheckState(Qt.CheckState.Unchecked)
            self.sito.setText("")
            self.refresh()
            assert not self.buttons.button(self.buttons.StandardButton.Ok).isEnabled()
            self.sito.setText(SITO)
            self._accepted()  # what was unticked stays so after a change of the site
            return self.result() or QDialog.DialogCode.Rejected

    monkeypatch.setattr(forms_dialog, "FormsDialog", Fake)
    plugin = GiornaleScavoPlugin()
    plugin.context = SimpleNamespace(window=SimpleNamespace(pa=pa), app=SimpleNamespace(document=None), settings={},
                                     save_settings=lambda: None, run=lambda _t, f, done: done(f(lambda *a: None)))
    plugin.write_forms(path)
    assert "verrà creato" in seen[0] and said[-1][0] == "info" and "Schede create: US 1, US 2" in said[-1][1]
    assert len(pa.stratigraphic_units(SITO)) == 2
    plugin.context.window.pa = None
    plugin.open_forms()
    assert said[-1][0] == "warning"


def test_the_command_line(tmp_path, pa, capsys):
    plugin = GiornaleScavoPlugin()
    path = site_zip(tmp_path / "s.zip", [], unitaStratigrafiche=[form(1, relations=[("Copre", 2)]), form(2)])
    where = ["--database", str(pa.db.sqlite_path)]
    assert plugin.forms_command(str(path), *where, "--dry-run") == 0
    assert "copre 2\tnuova" in capsys.readouterr().out and not pa.stratigraphic_units(SITO)
    assert plugin.forms_command(str(path), *where, "--area", "5") == 0
    assert "Schede create: US 1, US 2" in capsys.readouterr().out
    assert relations(pa, 1, "5") == {("Copre", "2", "5", SITO)}
    with pytest.raises(SystemExit):  # the database is always said, never guessed
        plugin.forms_command(str(path))
