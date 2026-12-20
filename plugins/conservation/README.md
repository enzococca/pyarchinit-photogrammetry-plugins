# Conservation

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) (1.7.8 or later):
decay mapping on the program's elevations.

* **Vocabulary**: the terms of the ICOMOS-ISCS *Illustrated glossary on stone deterioration patterns* (2008) are the
  codes (`ISCS.CRACK`, `ISCS.CRACK.HAIR_CRACK`, `ISCS.ALVEOLIZATION`, ...); the 27 terms of UNI 11182:2006 are their
  Italian face, each mapped onto the ICOMOS-ISCS term or terms it corresponds to (the mapping is the plugin's: no
  official table exists); masonry and structural symptoms that neither glossary has (out of plumb, bulging, loss of
  mortar, displaced stones, open joint) are local terms, flagged as such; the interventions follow the families of
  EN 15898. Names are the glossaries' own, the one-line definitions the plugin's paraphrases with their source. A
  project can add its own terms.
* **Legend**: the colours and hatches are the plugin's defaults - no standard prescribes them - and can be changed per
  project; they are written as QGIS styles too.
* **Campaigns**: a survey of a face (an elevation of the program) on a date, with the surveyor, the method and the
  EN 16096 condition and urgency classes the surveyor chooses; the recommendation class of the whole object once per
  date.
* **Features**: areas of decay, cracks as lines with their opening, treatments, notes - drawn on the elevation in its
  (u, v) metres, with their extent, intensity, the photos that see them and the stratigraphic units they lie on; in the
  world they are lifted on the surface through the elevation's relief.
* **Walls traced on the plan** (0.3.0, program 2.0.0 or later): an elevation along a wall traced on the plan (the
  program's elevation that follows a polyline round its corners) is a face like any other - campaigns, features,
  plates and tables in its (u, v), a feature across a corner measured on the face; in the 3D GeoPackage the features
  follow the trace round the corner (densified before being placed); in the IFC the host is the masonry plugin's wall
  of the stretch holding most of each feature when the face belongs to one of its walls (a feature across a corner
  said), else a stand-in band along the trace, faceted round each corner, its thickness shortened (and said) where it
  would fold behind a corner; a later survey is built on the same grid (the same frame and map of `u`).
* **In the IFC of the project** (0.4.0, program 2.2.0): the campaigns go into the program's *File > Esporta > IFC del
  progetto (IFC 4.3)* (`ppg ifc-project`); their features adhere to the wall already in the file (the *Masonry*
  plugin's, by its GlobalId, else the wall that holds them where they are) and a stand-in (`PyArchInit_StandIn`) is
  written only when no wall holds the face; one `IfcGroup` per campaign. The plugin's own IFC 4.3 file is written by
  the program's writer with the same GlobalIds (as before with an older program). The set is now
  `PyArchInit_Conservation` (was `Pset_PyArchInit_Conservation`: `Pset_` is buildingSMART's).
* **Comparison**: two campaigns of the same face - in the same chunk, or a later survey in another chunk whose
  elevation is built on the same frame (`compare.ensure_elevation`, also along a wall traced on the plan) - per term the area gained and lost, the cracks
  new, longer or wider, the treated areas that show decay again, the colour change of the orthophoto in CIELAB
  (`change.tif`) and, with two surveys, the change of the relief (`relief_change.tif`, cm); tables and a PDF page in
  `<elevation>/compare_<A>_<B>/`. The two chunks must already be aligned by the program (*Allinea chunk*): the plugin
  checks it (markers on both faces within 1 cm, else a phase-correlation shift of the orthophotos under 2 px) and
  refuses otherwise, writing nothing.
* **Restoration elevations** (0.5.0, program 1.7.8): on one drawing of a wall the original stones (the *Masonry*
  plugin's, on the earlier survey), the parts restored and those lost between two surveys in two aligned chunks, and the
  reconstructive hypotheses as dashed outlines (with their epochs from *Blender and EMtools* 0.5.0). *Restoration:
  propose* finds the restored and lost parts from the two reliefs, as proposals to accept or discard; *Restoration
  elevation* writes the A3 plate, a DXF with a layer per state, the table of the areas and an A4 report with its method.
  When the alignment of the two surveys cannot be verified (years apart, no marker in common, the wall rebuilt) the plugin
  says how far the two reliefs agree and the threshold that takes, and goes on only if the operator accepts it: the report
  states it.
* **Legend of a printed view** (program 2.5.2 or later): on a plate of *Print view...* the areas, the cracks and the treatments have
  the name of their term, not its code, and the parts restored and lost are among the states of the restoration. The tick
  *Show original and hypotheses on the elevation* (off at first) also shows in the view the original stones and the
  reconstructive hypotheses, so that the plate has the four states. The stones are those that *Restoration elevation*
  proposes first. With an older program the tick is not there and nothing changes.

* **Web site** (0.2.0, program 1.10.0 or later): when the program builds the web site of a survey (*File > Export >
  Web site*, `ppg web build`), the layer *Decay* on the plan (the areas of decay coloured with the project's legend, a
  tick per term; on a wall the stretch each covers along the trace of the face, on a floor the area itself) and the
  tabs *Decay: summary* (per campaign and term: features, extent, share of the face) and *Conservation campaigns*
  (date, method, share of the face with decay, widest crack, EN 16096 classes; the surveyor is not published). The
  program puts them in the site's frame (local by default) and cleans every text. Where the program's site hook tells
  the frame of the site (`site_hook` 2) the areas go on the drawings of their elevations, in their (u, v), with their
  heights in those of the site, and the words in both languages. Nothing with an older program.

The guide: [Conservation](https://enzococca.github.io/pyarchinit-photogrammetry/plugins/conservation/) (source in
`docs/` here until it moves into the program's documentation; its legend table is generated by
`scripts/legend_table.py`). `proof/run_proof.py` runs the detectors, a campaign, the outputs and the IFC on a real
elevation and writes a `LEGGIMI.md` with the numbers and the times; it copies the project first and never writes the
original.

The plugin writes only `chunk.meta["conservation"]` and files under `<chunk data>/conservation/<elevation>/`.

Licence: GPL-2.0-or-later.
