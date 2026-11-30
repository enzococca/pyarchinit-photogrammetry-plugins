# Anomaly map

*[Italiano](README.it.md)*

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) 2.2.0 or later.

It reads the evidence layers that other plugins publish in the program's register of layers: Sentinel-2 crop-mark
maps, placed geophysical grids, and the relative relief of the DEM. It crosses them on one grid. For each source it
computes a robust z-score (the background removed, `(r - median) / (1.4826 MAD)`). A source counts as evidence where
the score passes the threshold (z >= 2), widened by the source's positional tolerance. The layers of one group cast
one vote. The plugin then computes a weighted concordance per target, walls or ditches. An anomaly is a group of cells
where at least two sources agree and the concordance is at least 0.5. All thresholds can be changed.

* Files go in `<chunk data>/anomalies/<run>/`:
  * `concordance.tif`: walls and ditches, float32.
  * `count.tif`: how many sources agree.
  * `support.tif`: how many sources cover the cell.
  * `sources.tif`: which groups agree, one bit per group.
  * `anomalies.gpkg`: the polygons, with their concordance, sources and borehole check.
* The concordance goes back into the register as a derived layer.
* The boreholes come from a validation layer of the register. A borehole is positive when an archaeological unit
  begins within 2 m of the surface; the depth can be changed. The plugin gives a confusion table (TP, FP, FN, TN,
  precision, recall) and the same table for each source.
* The polygons are shown on the view as the layer *Anomalie concordanti*, and each map is an item of the project
  tree.
* The pane sets, for each layer, its threshold, weight, tolerance and signs. It chooses the area: the union of the
  layers, the extent of the DEM or orthophoto, or a polygon drawn on the plan. It also chooses the masks (for
  example, deposits over 0.5 m).
* The program's thermal anomalies and multispectral indices can be added as evidence. They are offered unticked.
* Nothing goes on the web site unless the user explicitly chooses it, after a warning: the anomalies show
  unexcavated sites.
* From the command line: `ppg plugin anomalies layers|run|list|export|site|remove PROJECT.ppg ...`. `run` takes
  `--area` (union, products, `drawing:<id>` or `x0,y0,x1,y1`) and `--masks`. `site RUN on` publishes only with `--yes`.

Licence GPL-2.0-or-later.
