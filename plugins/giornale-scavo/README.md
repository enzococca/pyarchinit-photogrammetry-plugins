# Giornale di Scavo

*Italiano: [README.it.md](README.it.md)*

The RTK points surveyed with the app Giornale di Scavo (iPhone and Android) into a pyarchinit-photogrammetry project,
without a CSV and its columns.

In the app export the site (ZIP); in the program *Plugins > Giornale di Scavo > Import a site...* and choose it. A table
shows each point, what it is and where it goes; correct it, then *Import*.

| Point | In the project |
|---|---|
| Target | the marker with the printed ID (else with the same name), as a control or a check point |
| Height, find, other | a 3D point in a layer of its kind, with unit, note, fix and accuracy |
| Unit outline | a stratigraphic unit, its vertices in the order of the survey; type, area and definition from its form |

*Plugins > Giornale di Scavo > Unit forms into PyArchInit...* writes the unit forms of the ZIP, with their relationships,
into the PyArchInit database the program is connected to. A table says which forms are new. What is already written in
PyArchInit is never changed: on request only the empty fields are completed. The relationships go into both forms.

- **Type.** The one chosen in the app. For a site exported before the app had types it is proposed from the name (`T1`, `Q1`,
  `R1`, `US12_1`) or the note: check it.
- **Fix.** Points that are not *RTK Fix* start left out; tick them to import them.
- **Ground.** The app keeps the position of the antenna: the plugin takes away the pole, tilted too.
- **System.** From the system declared by each point to the one of the chunk. A point that does not declare it is never taken
  for WGS 84: the plugin asks. A chunk still local takes the UTM zone of the place on the datum of the points.
- **Heights.** From the ellipsoidal ones. The receiver's height above the sea stays as an attribute, and is used only on
  request. In a chunk with heights above EGM2008 the program needs the grid of the geoid.
- **Again.** The same site imported again updates its points, with no doubles. Detect the targets in the photos after the
  import, and import again: the coordinates go to the markers found.
- **Several outlines of one unit** are not told apart in the ZIP: number them in the column *Outline*.

Photos, diary, benchmarks and levelling points are not imported.

Command line: `ppg plugin giornale-scavo PROJECT.ppg SITE.zip [--dry-run] [--crs EPSG:6706] [--all] [--sea-level]`
and `ppg plugin giornale-scavo-us SITE.zip --database DATABASE [--sito SITE] [--area 1] [--fill] [--dry-run]`

Needs pyarchinit-photogrammetry 2.5.5. Licence: GPL-2.0-or-later. Author: Enzo Cocca.
