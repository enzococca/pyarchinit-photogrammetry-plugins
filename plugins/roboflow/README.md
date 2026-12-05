# Roboflow

*[Italiano](README.it.md)*

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(1.5.1 or later): the objects a [Roboflow](https://roboflow.com) model knows - one you trained on your own
excavations (pottery sherds, stones, bones, tesserae...) or a public one from Roboflow Universe - found in the
orthomosaic of the chunk, or in any raster the raster calculator reads, tile by tile.

The plugin needs nothing beyond the program: the requests go with Python's own `urllib`, so it installs in the
packaged application too.

## Where the tiles go

| Server | What happens to the tiles |
|---|---|
| `https://serverless.roboflow.com` (default) | Sent to Roboflow's servers; every tile uses credits of the account. The pane says so, and a run of more than 50 tiles asks first (`--yes` in the command line) |
| `http://localhost:9001`, or a device of the local network | The [Roboflow Inference server](https://inference.roboflow.com) (Docker) on this computer or in the field: the tiles **never leave the local network**. Use it for unpublished excavation data, or data bound by agreements with the authorities |
| A dedicated deployment (`https://<name>.roboflow.cloud`) | As the serverless API, on a GPU of your own |

## The API key

The key of the Roboflow workspace (*Workspace settings > API keys*) is typed in the pane, where it is kept **for the
session only**, or read from the environment variable `ROBOFLOW_API_KEY`. The plugin never saves it - not in the
project, not in the settings, not in the record of a run, not in the log - and takes it out of every error message.
In the command line it is read from `ROBOFLOW_API_KEY` only, never from the arguments.

## A run

* **what**: a model, `project/version` (object detection or instance segmentation - a classification model says
  what a whole tile is, not where, and is refused), or a Workflow, `workspace/workflow`, with the name of its image
  input;
* **the raster**: the orthomosaic, or any raster of the chunk;
* **where**: the whole raster, a polygon you draw, or the part shown in the 2D view;
* the **least confidence** (0.40), the **classes** to keep (all by default), the smallest and largest **area**;
* the **resolution**: give the one of the images the model was trained on, so the objects have the size it knows
  (automatic: the raster's, not finer than 1 cm/px);
* the **tiles**: 512, 640 (default), 800 or 1024 px, overlapping by 128 px.

An object cut by the border of a tile is joined with its other part from the next tile, class by class (boxes into
the box around both); the duplicates are dropped, the best score kept.

## What a run gives

| | |
|---|---|
| **The layer** `roboflow: <name>` | The objects coloured by class, each with its number, class, score and area; drawn again on every raster the view shows; a proposal deleted on the view (*Seleziona* and Del) leaves the run too |
| **Units** | The proposals (those selected on the view, those not yet units, or all; of one class or all) become stratigraphic units of the chunk, of the kind chosen (US, USM...), with `roboflow_class`, `roboflow_score`, `roboflow_model`, `roboflow_run` as attributes: in the live QGIS link, numbered by *Proponi US e rapporti*, in the US forms of PyArchInit; one entry of *Edit > Undo* for all |
| **Classes of the dense cloud** | The points inside the proposals (in plan) get one class per class of the model, `roboflow: <class>` (codes from 200); the points classified by hand keep theirs |
| **GeoPackage** | The runs chosen, a layer each (`MULTIPOLYGON`: `n`, `label`, `score`, `kind`, `area_m2`, `tile`) |
| **The mask** | The objects numbered in a GeoTIFF the raster calculator finds by itself; with the program 2.2.0 or later also in the register of the layers, coloured by class, for the web site of the survey |
| **Send to Roboflow** | The tiles where the model was unsure (an object under a score, 0.6 by default), those where it found something, or all of them, read again exactly as the model saw them, into a Roboflow project (`workspace/project`, `train`/`valid`/`test`) in a batch named after the run: label them there, train a new version of the model, run it here again |

## Command line

```bash
export ROBOFLOW_API_KEY=...            # never on the command line itself
ppg plugin roboflow status [--server URL]
ppg plugin roboflow detect PROJECT cocci-scavo/3 [--server http://localhost:9001] [--resolution 0.005]
                          [--tile 640] [--threshold 0.4] [--classes coccio,osso] [--area X0,Y0,X1,Y1]
                          [--min-area M2] [--max-area M2] [--name NAME] [--units] [--yes] [--json]
ppg plugin roboflow detect PROJECT my-workspace/sherds --workflow [--image-input image]
ppg plugin roboflow list PROJECT [--json]
ppg plugin roboflow export PROJECT OUT.gpkg [--run NAME]
ppg plugin roboflow upload PROJECT RUN my-workspace/sherds [--which unsure|found|all] [--unsure 0.6] [--split train]
ppg plugin roboflow remove PROJECT RUN
```

## Tests

`pytest -q tests` with pyarchinit-photogrammetry installed: a fake Roboflow server on 127.0.0.1 answers as the hosted
API does (models, segmentation, Workflows, uploads, errors and busy servers); the tests never reach the network.

Licence: GPL-2.0-or-later. Author: Enzo Cocca. Roboflow is a service of Roboflow, Inc.; this plugin is not made or
endorsed by it, and its use is subject to Roboflow's terms and to the licence of each model.
