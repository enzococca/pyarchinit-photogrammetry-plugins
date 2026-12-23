# Terrain

[Italiano](README.it.md)

**[User guide](https://enzococca.github.io/pyarchinit-photogrammetry/plugins/terrain/)**: the DEM to prepare, the analyses step by step, how to read the results.

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(1.3.4 or later): the terrain analyses of the DEM that
[WhiteboxTools](https://www.whiteboxgeo.com/) makes, on the DEM of the chunk and back into the
project. WhiteboxTools (John Lindsay, University of Guelph, MIT) is a program: its binary for this
computer (macOS Apple Silicon and Intel, Windows, Linux) is downloaded once into the plugin's
folder at the first analysis, about 40 MB; `PPG_WBT` names a binary of your own.

* **Hydrology**: the depressions of the DEM breached (least cost) or filled, D8 flow directions
  and accumulation, the stream network of the cells draining at least a given area, the basins.
  Products: the flow accumulation (log10 of the cells), the stream links and the basins as
  rasters; the network as lines and the basins as polygons in `terrain/hydrology.gpkg`, with the
  drained area and length of every link and the area of every basin.
* **Geomorphometry**: relative topographic position (TPI) and deviation from the mean height on a
  window, geomorphons (the ten landforms: flat, peak, ridge, shoulder, spur, slope, hollow,
  footslope, valley, pit) with a search distance, profile and plan curvature, ruggedness index,
  time in daylight over the year (a georeferenced project: the horizon angles of WhiteboxTools and a
  solar almanac of the plugin, open level ground at 1). Any metric can be computed on a coarser cell
  than the DEM's (the landforms of a field at 1 m, not its furrows at 5 cm): the cell goes into the
  name of the product (`geomorphons_30_c1`).
* **Depressions and mounds**: the nested depressions of the DEM by the level-set method (Wu et al.
  2019): every sink of the filled DEM is sliced from its spill level down and, at each level, the
  connected parts under it are the depressions of that level, nested in the ones above - with
  level, depth, area, volume, elongation and the polygon it lies in; the mounds (hills, tumuli)
  from the same on the inverted DEM. Rasters of the depth and of the nesting levels; the polygons
  in `terrain/depressioni.gpkg` / `terrain/rilievi.gpkg`. Written in NumPy and SciPy: no GDAL
  bindings needed.
* **Viewshed** from a point of the DEM with the height of the eye.
* **Micro-relief** (*Microrilievo*, *Micro-relief*): eight maps that bring out low walls, banks, ditches and
  mounds, with the numerical modules of [MorphoDEM](https://github.com/jordan-zav/MorphoDEM) by Jordan Zavaleta; they
  need neither WhiteboxTools nor the internet. See [below](#micro-relief).
* **Rain and flooding**: where the water of a rain stands, after how many hours, where it spills and how much is
  left; [below](#rain-and-flooding).
* The products in the *Terreno* (*Terrain*) pane (with the program 1.3.4 a pane of its own beside the workspace, from *Vista > Pannelli*; before, a tab of the project dock), named in the language of the
  interface, overlaid on the orthomosaic or DEM with palette and opacity (greys, diverging around
  zero, earth, heat, water, a colour per class), the vectors as layers of the view, exports as
  GeoTIFF and GeoPackage (*File > Esporta*), the rasters and tables in the QGIS project of the
  program. The progress bar follows every tool of WhiteboxTools while it runs; *Remove* asks
  first and keeps a GeoPackage another product still uses.
* Since 0.2.0, with the program 2.2.0 or later: every product in the register of the layers of the
  project, with its name in both languages, its colours and legend (diverging metrics around zero,
  the ten landforms of the geomorphons, the viewshed): the web site of the survey (*Pubblica sul
  web*, `ppg web build --raster terrain_<id>`) offers it as a layer of the plan with its legend.
  With an older program nothing changes.
* `ppg plugin terrain hydrology|geomorph|depressions|viewshed|relief|flood|list|export|remove|install ...`.

```bash
pip install "ppg-terrain @ git+https://github.com/enzococca/pyarchinit-photogrammetry-plugins#subdirectory=plugins/terrain"
ppg plugin terrain hydrology scavo.ppg --threshold 20
ppg plugin terrain geomorph scavo.ppg tpi --size 15
ppg plugin terrain depressions scavo.ppg --min-area 0.5 --min-depth 0.1
ppg plugin terrain depressions scavo.ppg --mounds
ppg plugin terrain viewshed scavo.ppg 500120.5 4500812.0 --height 1.7
ppg plugin terrain relief scavo.ppg walls
ppg plugin terrain relief scavo.ppg rrim --size 15 --cell 0.5
ppg plugin terrain relief maps
ppg plugin terrain flood scavo.ppg --rain 50 --hours 2 --infiltration 5 --gif
ppg plugin terrain export scavo.ppg terreno.gpkg
```

## Micro-relief

The program makes the sky-view factor, the positive and negative openness, the local (SLRM) and multi-scale (MSRM) relief and
the multidirectional hillshade: *Tools > DEM and terrain > Relief visualisations...*, `ppg relief`. The plugin adds the
eight maps below, and two first choices that take the best of both.

One size is asked for, in metres: the width of the features sought. The search radius (2.5 times the size), the windows
and the light smoothing come from it. The first choices make three maps each:

| First choice | The program's maps | The plugin's |
|---|---|---|
| `walls` - low walls and structures, 2 m | local relief, multi-scale relief | local dominance |
| `mounds` - mounds and ditches, 15 m | local relief | difference of the opennesses, red relief |

The program's land among its own products, in the workspace: the local relief with a radius of 2.5 times the size, the
multi-scale one for features from the size to ten times it. One the plugin asked for with the same sizes, from a DEM whose
contents have not changed, is taken as it is; otherwise it is made again. The project holds one of each, so **one made with other sizes is never overwritten**: the plugin makes Hesse's local
relief in place of the local relief, skips the multi-scale one, and says so. The same when the DEM is too fine for the 400
cells the program searches. A first choice stopped or failed half-way leaves the project as it was.

| Map | `relief ...` | What it shows |
|---|---|---|
| Local relief of Hesse (LRM) | `lrm_hesse` | the DEM without the slope of the land, as the program's local relief, but with the ground taken where the relief is nil: to check whether the ditch beside a wall is real, its false halo is about half; to find walls use the program's |
| Difference of the opennesses | `openness_diff` | positive minus negative: ridges light and hollows dark, with no light |
| Anisotropic sky-view factor | `svf_anisotropic` | the share of sky seen, weighed along an axis (`--azimuth`) |
| Hillshade PCA | `hillshade_pca` | what most sets sixteen lights apart, in one map |
| Local dominance | `local_dominance` | how far a point looks down on its surroundings: what stands out is light |
| Multi-scale topographic position | `mstp` | in colours: what stands out at a small (blue), middle (green), large (red) scale |
| Red relief (RRIM) | `rrim` | in colours: red where steep, light on ridges, dark in ditches |
| Archaeological blend | `vat` | hillshade, slope, openness and sky-view factor in equal parts: a simplified VAT |

**Both local reliefs give less than the true height**: on a wall as wide as the size about 70 % with Hesse's, 80 % with the
program's. Measure heights on the DEM, not on these maps. On very smooth ground that slopes and bends Hesse's finds no nil
relief in reach and shows steps and swells that are not there: use the program's. The middle of a mound wider than
five times the size drops in a step as well: give the size of the mound.

* `--cell` computes on the mean of the DEM over larger cells, as for the other metrics; the first choices take one by
  themselves when the DEM is finer than they need. The program's maps (local and multi-scale relief) are always on the cells of
  the DEM. A search too wide for the memory moves to a coarser cell by itself and says so.
* Sizes are in metres also when the DEM is in feet; heights stay in the unit of the DEM, taken to be the
  horizontal unit of its CRS.
* `--smooth`: the maps that read single cells (all but `lrm_hesse` and `local_dominance`) smooth the grain of the
  DEM first, by a sixth of the size; 0 for none.
* The DEM is worked in tiles, without seams. Holes stay holes; the maps made of slopes and horizons also lose the ring of
  cells around them. Within a search radius of the edge of the DEM the maps see one side only: on sloping ground the local
  relief there shows part of the slope.
* The maps in colours are GeoTIFFs of three bands of bytes (0: no data): the pane, QGIS and the web site show their own
  colours, without a palette.
* What differs from MorphoDEM, and why, is in [NOTICE.md](ppg_terrain/morphodem/NOTICE.md): the sign of the local
  dominance, windows that do not lose the ground around a hole.

## Rain and flooding

A rain (millimetres and hours, even in time) runs down the DEM and fills the basins; a full basin spills into the next. The
computation is the fill-spill-merge simulation of [lidar-rs](https://github.com/opengeos/lidar-rs) (Qiusheng Wu), downloaded
the first time from PyPI (about 20 MB, its SHA-256 checked; it needs Python 3.11, which the application has).

| Product | What it holds |
|---|---|
| Hours to flooding | raster: hours from the beginning of the rain until the water reaches the cell; empty where it does not |
| `terrain/allagamento.gpkg`, `conche_allagate` | per basin: area, depth, level of the bottom and of the spill, capacity (`capacity_m3`), water at the end of the rain (`water_m3`, `filled_pct`), hour it is full (`fill_h`), water spilled (`spilled_m3`) |
| `terrain/allagamento.gpkg`, `sfiori` | the path of the water from a full basin (`from_id`) to the one that takes it (`to_id`; 0: out of the DEM) |
| `terrain/allagamento_curve.csv` | per basin: at every level the area flooded and the cubic metres, for example to size a pump |
| `terrain/allagamento.gif` | on request, the water rising |

*Export...* puts the CSV and the GIF beside the GeoTIFF. A new simulation replaces the one before.

* Nested basins: when two basins (`level` 1) join, at the hour `merge_h`, the water passes to the one that holds them
  (`parent`). Their `water_m3` stays that of the joining: for the total do not add it to that of the basin that holds them.
* The infiltration is taken from the rain over the whole DEM. 0 is ground that is impervious or already soaked, the worst case.
* **It is a scenario, not a forecast.** A photogrammetric DEM includes vegetation, tarpaulins, spoil heaps and tools: they can
  act as dams or make basins that are not there; a DEM of the bare ground is better. The water coming from outside the survey
  is not counted, and what reaches the edge or a hole of the DEM leaves it. Nothing is computed after the end of the rain.
* Beyond 16 million cells the computation takes a larger cell, and says so; `--cell` chooses it. The DEM must be in a projected
  or local system; the levels stay in the unit of the DEM, the rest is in metres.

The products live in `<chunk data>/terrain/` on the grid and in the frame of the DEM (a local
project stays local: the tools read a copy with a stand-in CRS) and in `chunk.meta["terrain"]`.

Licence: from this version the plugin as distributed is under **GPL-3.0-or-later**, because it carries modules of
MorphoDEM (Jordan Zavaleta, GPL-3.0-or-later, `ppg_terrain/morphodem/` with its licence and notice) and `relief_filters.py`, adapted from it; the plugin's other
files may also be used under GPL-2.0-or-later. WhiteboxTools is MIT-licensed and downloaded from whiteboxgeo.com; lidar-rs
is MIT, its wheels GPL-3.0 because they hold richdem.
