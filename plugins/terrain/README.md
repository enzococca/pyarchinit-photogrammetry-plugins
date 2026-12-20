# Terrain

[Italiano](README.it.md)

**[User guide](https://enzococca.github.io/pyarchinit-photogrammetry/plugins/terrain/)**: the DEM to prepare, the analyses step by step, how to read the results.

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(1.2.2 or later): the terrain analyses of the DEM that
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
* **Micro-relief** (*Microrilievo*, *Micro-relief*): fourteen maps that bring out low walls, banks, ditches and
  mounds, with the numerical modules of [MorphoDEM](https://github.com/jordan-zav/MorphoDEM) by Jordan Zavaleta; they
  need neither WhiteboxTools nor the internet. See [below](#micro-relief).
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
* `ppg plugin terrain hydrology|geomorph|depressions|viewshed|relief|list|export|remove|install ...`.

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
ppg plugin terrain export scavo.ppg terreno.gpkg
```

## Micro-relief

One size is asked for, in metres: the width of the features sought. The search radius (2.5 times the size), the windows
and the light smoothing come from it. Two first choices make three maps each: **walls** (2 m: local relief, multi-scale
relief, local dominance) and **mounds and ditches** (15 m: local relief, difference of the opennesses, red relief).

| Map | `relief ...` | What it shows |
|---|---|---|
| Local relief (SLRM) | `slrm` | the DEM without the slope of the land, in metres: the first map for walls, banks, ditches |
| Local relief of Hesse (LRM) | `lrm_hesse` | the same with the ground taken where nothing stands out: better heights on features wider than the size |
| Multi-scale relief | `msrm` | the mean of the local relief on windows of 2, 6 and 18 times the size: walls and large mounds together |
| Local dominance | `local_dominance` | how far a point looks down on its surroundings: what stands out is light |
| Positive, negative openness, their difference | `openness_pos`, `openness_neg`, `openness_diff` | edges and ridges, ditches and pits, with no light |
| Sky-view factor, along an axis | `svf`, `svf_anisotropic` | the share of sky seen; `--azimuth` for the axis |
| Multidirectional hillshade, hillshade PCA | `multi_hillshade`, `hillshade_pca` | lights from several sides in one map |
| Multi-scale topographic position | `mstp` | in colours: what stands out at a small (blue), middle (green), large (red) scale |
| Red relief (RRIM) | `rrim` | in colours: red where steep, light on ridges, dark in ditches |
| Archaeological blend | `vat` | hillshade, slope, openness and sky-view factor in equal parts: a simplified VAT |

* `--cell` computes on the mean of the DEM over larger cells, as for the other metrics; the first choices take one by
  themselves when the DEM is finer than they need.
* `--smooth`: the maps that read single cells (opennesses, sky-view factors, hillshades, `mstp`, `rrim`, `vat`) smooth the
  grain of the DEM first, by a sixth of the size; 0 for none.
* The DEM is worked in tiles, without seams. Holes stay holes; the maps made of slopes and horizons also lose the ring of
  cells around them. Within a search radius of the edge of the DEM the maps see one side only: on sloping ground the local
  relief there shows part of the slope.
* The maps in colours are GeoTIFFs of three bands of bytes (0: no data): the pane, QGIS and the web site show their own
  colours, without a palette.
* The program has relief maps of its own (sky-view factor, openness, local and multi-scale relief, multidirectional
  hillshade); these are separate products, named `relief_...`, and do not replace them.
* What differs from MorphoDEM, and why, is in [NOTICE.md](ppg_terrain/morphodem/NOTICE.md): the sign of the local
  dominance, the multidirectional hillshade, windows that do not lose the ground around a hole.

The products live in `<chunk data>/terrain/` on the grid and in the frame of the DEM (a local
project stays local: the tools read a copy with a stand-in CRS) and in `chunk.meta["terrain"]`.

Licence: from this version the plugin as distributed is under **GPL-3.0-or-later**, because it carries modules of
MorphoDEM (Jordan Zavaleta, GPL-3.0-or-later, `ppg_terrain/morphodem/` with its licence and notice); the plugin's own
files stay under GPL-2.0-or-later. WhiteboxTools is MIT-licensed and downloaded from whiteboxgeo.com.
