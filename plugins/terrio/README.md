# terrio

**[User guide](https://enzococca.github.io/pyarchinit-photogrammetry/plugins/terrio/)**: the point cloud files and sources, the ground classification, the cleaning, colours and values from rasters, ellipsoidal and geoid heights, the reference rasters (also from Microsoft Planetary Computer), the contours and elevation bands, vectors burned into the DEM, virtual point clouds, vector layers from the web, the exports. *[Italiano](README.it.md)*

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(1.1 or later) built on [terrio](https://github.com/opengeos/terrio), geospatial I/O in pure
Rust: no GDAL, PROJ or PDAL to install, one wheel per platform (macOS, Windows x64 and ARM64,
Linux x86_64 and aarch64).

| Where | What |
|---|---|
| *Plugin > terrio > Importa nuvola di punti...* | LAS, LAZ, COPC, EPT, PLY and E57 files (also zipped), on disk or on the web (https, S3, Google Cloud, Azure; remote COPC and EPT are read in place), as the dense cloud of a new chunk (which the window shows as the active one) or of the active one (the current cloud is kept as a version). Colours, intensity (as grey) and classes come with the points; a limit of points, a choice of classes and a reference system for files without one. |
| *Plugin > terrio > Classifica il terreno (SMRF, CSF, PMF)...* | Ground (class 2) and other points (class 1) of the dense cloud with the PDAL-style filters of terrio: Simple Morphological Filter, Cloth Simulation Filter or Progressive Morphological Filter, each with its own defaults (SMRF slope 0.15 and threshold 0.5 m, PMF slope 1.0 and initial distance 0.15 m, CSF threshold 0.5 m); low noise (class 7) found first with ELM; the other points optionally in the ASPRS vegetation classes 3, 4 and 5 by their height above the ground. Only the points in classes 0, 1 and 2 change (and 3, 4, 5 with the vegetation): buildings, walls and the other archaeological classes (64 and up), noise, the classes of an imported lidar and the points labelled by hand stay as they are, and the noise already found is left out of the filters. The vegetation classes take everything above the ground that has no other class - standing walls, sections and spoil heaps too: classify the walls first (class 64) or correct by hand. A DEM built from class 2 is then a DTM. The summary names the classes in the language of the program. |
| *Plugin > terrio > Pulisci la nuvola (LOF, DBSCAN)...* | Isolated points by their local outlier factor (LOF above 3 with 20 neighbours) go to class 7 (noise); detached groups - DBSCAN clusters (radius 4 times the point spacing) holding less than 1 % of the cloud and more than 4 radii from any other point: birds, people, floating fragments - are removed or given a class (18 by default). The points are counted and shown in the 3D view (red, orange) before anything changes; the points labelled by hand never change, those already in classes 7 and 18 are left out; the cloud of before is kept as a version. |
| *Plugin > terrio > Colori e valori da un raster...* | The colours of the orthomosaic of the chunk (or of a version, a file, a COG on the web, in any reference system) for the points it covers - a lidar without colours, a cloud of another program - the cloud of before kept as a version; or a value of a band - the temperature of the thermal orthomosaic, an index (NDVI), the DEM, a band of the reflectance - as a dimension of the points (`temperature`, `ndvi`, `height`: a `float` property of the dense cloud PLY, NaN where the raster has no value), exported with the plugin's LAS, LAZ, COPC, EPT, PLY and E57. The raster is read tile by tile with terrio's `colorization`. |
| *Plugin > terrio > Valori dei punti nella vista 3D...* | such a value in colours (turbo, viridis, inferno, grey...) in the 3D view (program 1.3.4 or later), the cloud's colours untouched; or the dimension taken away |
| *Plugin > terrio > Quote ellissoidiche e sul geoide...* | The active DEM (or a kept version) or the dense cloud moved between ellipsoidal heights (GNSS) and heights above a geoid - EGM2008 (`EPSG:3855`), EGM96 (`EPSG:5773`), a national vertical CRS, or a geoid grid file (`.gtx`, `.tif`) - as a new version. The grids come from the PROJ CDN when missing (downloaded into `<plugin data>/grids`, or read in place); a height no grid moved is an error, never a silent copy. |
| *Plugin > terrio > Raster di riferimento dal web...* | A Cloud Optimized GeoTIFF by URL (or a STAC search, `STACIT:...`, or a file), or a collection of **Microsoft Planetary Computer** (Copernicus DEM GLO-30 and GLO-90, ALOS World 3D, NASADEM, USGS 3DEP, Sentinel-2 L2A, NAIP, or any other collection and asset: searched over the survey, the addresses signed by terrio), read only over the survey plus a margin, reprojected into the chunk's system and kept as a version of the DEM or of the orthomosaic (*Versioni*), named `Riferimento: <file>` (`Reference: <file>` in English) unless a name is given: the active one does not change. A DEM's heights can be moved into the survey's system on the way (the catalogue knows that Copernicus gives EGM2008 heights). |
| *Plugin > terrio > Curve e fasce altimetriche...* | **Elevation bands** (polygons between two levels, with `quota_min` and `quota_max`) and **contour lines** (`quota`) of the active DEM or a kept version, at an interval from a base height, in a GeoPackage of the chunk. terrio reads the DEM in strips, so a DEM larger than memory works too; the program's own *Curve di livello* draws lines only. |
| *Plugin > terrio > Vettori nel DEM...* | The features of a vector layer (file or URL; GeoPackage, FlatGeobuf, GeoParquet, shapefile, GeoJSON) burned into a **copy** of the DEM, a new version: breaklines and spot heights by an attribute (the value takes the place of the height), an excavated area by a depth added to the heights (`--add`, negative), or a constant; an SQL filter (`tipo = 'scavo'`), chosen layers, every cell touched or only those whose centre is inside. A layer in another reference system is brought into the chunk's; cells without data stay without; the active DEM does not change unless asked. |
| *Plugin > terrio > Nuvola virtuale (piu' tasselli o anni)...* | Many LAS, LAZ or COPC tiles - a folder, several folders (surveys of different years), or a `.vpc` already made by QGIS or PDAL - indexed by terrio as a **virtual point cloud** and opened as one dense cloud of a new chunk, reading only the tiles over the survey of the active chunk when asked. Every point keeps the number of its tile as a value (`tile`, *Valori dei punti nella vista 3D*), so the years can be seen apart; the chunk keeps a copy of the index. The tiles must share one reference system. |
| *Plugin > terrio > Layer vettoriale dal web...* | A GeoPackage, FlatGeobuf (with its index), GeoParquet or shapefile (with a `.qix`) on the web (https, s3, gs, az) or on disk, read **only over the survey** plus a margin - by HTTP range requests, so a national layer is not downloaded whole - brought into the chunk's system and kept as a GeoPackage of the chunk. |
| *pannello terrio* (*Vista > Pannelli*) | The steps above as buttons, each saying what it has made in the active chunk, and their **products** in a table: *Mostra* draws a GeoPackage on the 2D view (bands coloured by height, lines, points) or shows a version of the DEM; *QGIS* opens the program's QGIS project, where the products are layers too; *Rimuovi* deletes the product (and its version of the DEM). The products are also listed under *terrio* in the workspace. |
| *Plugin > terrio > Impostazioni di terrio...* | How many threads terrio uses: by default all the cores but one, so the window stays responsive; `--threads` does the same on the command line. |
| *File > Esporta* | the dense cloud as **E57** or as an **EPT** dataset (a folder), the orthomosaic as **PMTiles** or **MBTiles** (Web Mercator tiles for web maps) |
| *Plugin > terrio > Installa terrio...* | the packaged application has no pip: the plugin downloads the terrio wheel of this computer from PyPI (its SHA-256 checked) into its own folder |

From the command line:

```bash
ppg plugin terrio version
ppg plugin terrio install                                   # into the plugin folder, without pip
ppg plugin terrio import scavo.ppg scansione.e57 --label "laser"        # a new chunk; the active one stays
ppg plugin terrio import scavo.ppg scansione.e57 --label "laser" --activate   # ... and becomes the active one
ppg plugin terrio import scavo.ppg https://host/lidar.copc.laz --chunk rilievo --max-points 5000000
ppg plugin terrio ground scavo.ppg --method csf --resolution 0.5 --noise --vegetation
ppg plugin terrio ground scavo.ppg --method pmf             # PMF's defaults: slope 1.0, initial distance 0.15
ppg plugin terrio reference scavo.ppg https://host/dem_regionale.tif --product dem --margin 50 --resolution 1
ppg plugin terrio reference scavo.ppg --collection cop-dem-glo-30 --margin 100 --heights-to ellipsoid
ppg plugin terrio catalogue                                 # the Planetary Computer collections offered by name
ppg plugin terrio clean scavo.ppg --dry-run                 # count only
ppg plugin terrio clean scavo.ppg --remove                  # isolated -> 7, detached groups removed
ppg plugin terrio colour scavo.ppg --list                   # the rasters of the chunk
ppg plugin terrio colour scavo.ppg orthomosaic              # colours
ppg plugin terrio colour scavo.ppg thermal                  # the temperature as a dimension
ppg plugin terrio values scavo.ppg
ppg plugin terrio heights scavo.ppg --from ellipsoid --to EPSG:3855
ppg plugin terrio heights scavo.ppg --product point_cloud --from ellipsoid --to geoide_nazionale.gtx --activate
ppg plugin terrio export scavo.ppg nuvola.e57
ppg plugin terrio export scavo.ppg nuvola.ept               # a folder with ept.json
ppg plugin terrio export scavo.ppg ortofoto.pmtiles
ppg plugin terrio contours scavo.ppg --interval 0.25          # bands and lines of the active DEM
ppg plugin terrio contours scavo.ppg --interval 1 --no-lines --version <id>
ppg plugin terrio burn scavo.ppg scavo.gpkg --attribute prof --add --where "tipo = 'scavo'"
ppg plugin terrio burn scavo.ppg linee.gpkg --attribute quota --all-touched --activate
ppg plugin terrio vector scavo.ppg https://host/catasto.fgb --margin 50
ppg plugin terrio vpc lidar_2023 lidar_2024 --output anni.vpc    # the index only
ppg plugin terrio vpc scavo.ppg lidar_2023 lidar_2024 --label anni --survey rilievo
ppg plugin terrio --threads 4 ground scavo.ppg
```

## What is new in 0.3.0

A transformation or a change of heights that terrio refuses now says why in terrio's own words: which grid,
and whether it is absent, outside the folders of grids, named by a path or too large. With terrio 0.9 the
heights of a cloud that crosses the edge of a geoid grid are converted for the points the grid covers; the
points left out there, and those an import cannot reproject into the system of the chunk, are counted in the
log, in the message and in the parameters of the product, never written at infinity.
*Installa terrio* now updates an older terrio of the plugin folder: when that terrio is in use, the new one is
put in its place at the next start of the program, and the window says to close and reopen it.

## What is new in 0.4.0

* The *terrio* pane, the contours and elevation bands, the vectors into the DEM, the virtual point clouds and
  the vector layers from the web described above.
* Reprojecting a raster (reference rasters, heights of a DEM) shows its progress, and *Annulla* stops terrio's
  work too - the import, the ground filters, the cleaning, the colours, the tiles: nothing half-written is kept.
* terrio uses all the cores but one by default (*Impostazioni di terrio*, `--threads`).
* A classified raster (land cover, a geological map) taken as a reference keeps its classes: resampled by the
  nearest cell, with its colour table, category names and attribute table (`.aux.xml` beside the GeoTIFF, which
  QGIS reads). A classified collection of the Planetary Computer (`esa-worldcover` with `--asset map`,
  `esa-cci-lc`) takes its classes, names and colours from the collection's STAC metadata.
* The results of the program's raster calculator are offered among the rasters whose values go onto the points.
* Reference rasters from ERDAS Imagine (`.img`), PNG and JPEG files with their world files or overviews.
* Not added: a viewshed (the *terrain* plugin has one) and a raster calculator (the program has one).

## Installing

* In the program: *Strumenti > Plugin...*, `terrio`, *Installa / aggiorna*, *Riavvia ora*; then
  *Plugin > terrio > Installa terrio* once (about 30 MB from PyPI); the same action updates an older terrio
  (close and reopen the program when it says so).
* With pip, in the Python environment of the program (terrio comes with it):

  ```bash
  pip install "ppg-terrio @ git+https://github.com/enzococca/pyarchinit-photogrammetry-plugins#subdirectory=plugins/terrio"
  ```

The plugin is written for terrio 0.14.2 and pip installs `terrio>=0.5,<0.15`. An older terrio (0.3.2 and
the 0.4 releases, as the plugin folder of the application may hold) still runs the import, the ground
classification, the reference rasters and the exports; the cleaning, the colours and values, the heights and
the Planetary Computer need 0.5 and say so - the window offers to download it. terrio is young and its API
may still change before 1.0. terrio's licence expression is `MIT AND MPL-2.0` up to the 0.6 releases and
`MIT AND MPL-2.0 AND Apache-2.0` from 0.7.0.

## Notes

* Coordinates: terrio works in the coordinates of the file or of the chunk; the plugin moves the
  points into the internal frame of the chunk (`chunk.transform`) and back. A new chunk made from
  a file takes a round origin as its frame, as the laser scans imported by the program do.
* Transformations: from terrio 0.6, a transformation whose grid is missing (a datum shift grid, a geoid)
  goes on with a rougher one - even a "ballpark" that ignores the datum shift, tens to hundreds of metres -
  with only a warning. The plugin always asks terrio for the best transformation (`only_best`), so a missing
  grid stops the step and says so: allow the network (the grids come from the PROJ CDN) or put the grid in a
  folder of grids. With an older terrio the result is checked against the program's PROJ instead. The grids
  of the PROJ CDN (EGM2008, EGM96, national geoids and datum shifts) are DEFLATE-compressed, which terrio
  0.6 reads; a grid compressed with Zstandard is not read by terrio's wheels and counts as missing.
* E57 files are read with the pose of every scan applied and written as one scan with 16-bit
  colours; the program's own E57 import (`io.scans`, pye57) keeps the scans apart, where pye57
  is available.
* The ground filters run on the whole cloud in memory: a cloud of tens of millions of points
  needs a few gigabytes.
* Cleaning: on photogrammetric clouds of very uneven density, LOF also marks the edges between dense and
  sparse parts (the default threshold, 3, keeps most of them out), and tree canopies without their trunks are
  "detached groups" too: look at the points in the 3D view before applying, and prefer a class to removal.
* The values of the points are not known to the program: when it writes the cloud again (its own
  cleaning, classes, cropping) they go, and are taken again from the raster.
* The bands and lines need terrio 0.12, the vectors into the DEM 0.10, the web layers 0.11, the virtual point
  clouds 0.14; the window says so with an older one.
* Web vector layers: only formats with a spatial index are read by ranges (FlatGeobuf with its index, GeoPackage,
  GeoParquet, a shapefile with its `.qix`). Others on a web server (GeoJSON, files without an index) are downloaded
  whole, once, into a temporary folder; above 50 MB, or when the server does not give the size, the window asks
  first (`--allow-download` on the command line). On s3, gs and az they are left to terrio. With terrio 0.14.0 and
  0.14.1 GeoJSON is read by one thread (they fail reading it by several under a thread limit; fixed in 0.14.2). PROJ's network stays as the program set it.
* The contours and the index of a virtual cloud (`terrio vpc build`) run to their end once started: *Annulla* is
  heard before and after them. Burning vectors holds the DEM in memory, as the program's own DEM tools do.
* Virtual point clouds: a cloud of all the tiles must fit in memory - choose the survey's area, a limit of points
  or classes for large ones.
* Planetary Computer: used without an account, with its rate limits; a subscription key in
  `PC_SDK_SUBSCRIPTION_KEY` is sent when set. Sentinel-2 true-colour files are large: terrio fetches about
  200 MB per item for a window, so the catalogue reads one item (the newest under 10 % of clouds).
* Tests: `pip install -e . pytest` in the environment of the program, then `pytest tests`
  (`PPG_TEST_NETWORK=1` adds the test of the Planetary Computer and of the PROJ CDN).

Licence GPL-2.0-or-later. Author: Enzo Cocca.
