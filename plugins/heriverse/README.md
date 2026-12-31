# Heriverse

*[Italiano](README.it.md)*

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry): it makes the ZIP
that [Heriverse](https://extendedmatrix.org/tools/heriverse/) (CNR ISPC, built on ATON) imports, to publish the
stratigraphy of a site online in 3D. No Blender needed.

## Steps

1. With *Blender and EMtools*: link or build the em.json, draw the proxies of the units, then *Export into the EM
   project* (this writes `ppg_scene.json`, the proxies and the survey as GLB).
2. *Plugin > Heriverse > Make the ZIP for Heriverse...*, or `ppg plugin heriverse <EM project folder>`.
3. On Heriverse (Digilab login): create a scene, choose its visibility and upload the ZIP. The plugin does not
   upload anything.

## What goes in

The graphs of the em.json (units, relations, epochs, paradata), the proxy of each unit and the survey.
Left out, because the scene is public: the geographic position, the authors, the paths of this computer and the
metadata inside the GLB files. Read your unit descriptions before publishing: they go online as they are.

## Limits of 0.1.0

* The epochs need a start and an end year, or Heriverse does not show the survey in them.
* Not included: the reconstructive hypotheses (`*.recon.em.json`), the DosCo documents, panoramas, 3D Tiles.
* The licence written in the scene is CC-BY-NC-ND (`--license` changes it).
* Not yet tried on the Heriverse platform: the format follows its source code and s3dgraphy's JSON export 1.5.
