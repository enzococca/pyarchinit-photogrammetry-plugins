# CORONA

*[Italiano](README.it.md)*

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) 2.2.0 or later.

It makes historical orthophotos and DEMs from the declassified CORONA stereo photographs (KH-4, KH-4A and KH-4B,
1962-1972), site by site, with [NASA Ames Stereo Pipeline](https://github.com/NeoGeographyToolkit/StereoPipeline)
(ASP). The DEM shows the ground as it was before modern ploughing, building and dams. It is aligned to a modern DEM
and its accuracy is measured, never assumed.

## Steps

1. **Ames Stereo Pipeline.** ASP is a separate program, licensed Apache-2.0. The plugin downloads the official
   release once (macOS arm64 and x86_64, Linux x86_64 and aarch64; the archive's SHA-256 is checked). ASP does not
   work in a path with spaces or symbols, so it goes into the plugin's folder or, when that path has them, into
   `~/.ppg-corona/asp` (the plugin says so). An ASP of your own is used when `PPG_ASP` names it, or when
   `parallel_stereo` is on the PATH. ASP has no Windows build: on Windows, use WSL or Linux.
2. **Scans and pair.** Add the scans downloaded from USGS Earth Explorer: NITF (`.ntf`), or a GeoTIFF or IMG with
   its corners. The name gives the mission, camera and frame (`DS1117-9999DF501`: forward `F`, aft `A`). The corners
   come from the NITF header (IGEOLO), from the GCP of a GeoTIFF or from the Earth Explorer metadata. The plugin
   finds the fore/aft pairs of the same pass that overlap.
3. **Box of the site.** A box of a few km (1 to 30 km a side; 8 km by default): a centre in longitude and latitude,
   or a box drawn on a chunk in a projected system. The products are made in the chunk's system when it is in metres,
   otherwise in the UTM zone of the site. A box near the edge of the frames, or larger than 12 km, gets a warning.
4. **Reference DEM.** Copernicus GLO-30, downloaded from its public bucket on AWS, or a DEM of your own (the
   chunk's DEM or a GeoTIFF in any reference system, in metres or feet; EGM2008, EGM96 or ellipsoidal heights). It
   is converted to ellipsoidal heights for the processing.
5. **Processing.** In the background, with progress and cancellation; a stopped run resumes where it was
   (*Resume* in the pane, `--resume RUN`).
   * The scans at 1/16: the panoramic (optical bar) cameras from the corners, bundle adjustment, a coarse DEM of the
     whole strip aligned to the reference.
   * The focal length and the film motion refined, with the heights of the reference.
   * The box at full resolution: a first pass at 4 m with a margin, then the cameras aligned and a final pass
     at 2 m.
   * Experimental, off by default (`--distortion`): correct the film distortion (CSM linescan cameras, `jitter_solve` with control points made
     from the reference DEM). With its check it takes about 35 minutes more on an 8 km box. The corrected DEMs
     and orthophoto are delivered only when they improve the half of the box left out of the control; otherwise
     both figures go into the note.

   Each tool writes its log in `logs/` (`NN-tool.log`, with the command).
6. **Products.** In `<chunk data>/corona/<run>/products/`, all with heights above the EGM2008 geoid:
   * `corona_ortho.tif`: the orthophoto, 2 m.
   * `corona_dem5.tif` and `corona_dem10.tif`: the DEMs, 5 m and 10 m.
   * `corona_diff.tif`: CORONA minus the reference, with a diverging legend from -10 to +10 m.
   * `README.txt`: the note, the figures and the credits.

   Each product goes into the register of the layers (`corona:<run>_<kind>`) with its note. Each run is an item of
   the project's tree. The work files (about 11 GB for an 8 km box) can be removed once the products are made.

## Accuracy

Every product carries the figures measured for it:

* the NMAD of the difference from the reference on stable ground (slope under 5 degrees) in the box;
* the worst NMAD and bias of the hold-out check, for the model delivered. The reference of one half of the box is
  taken out, the box is aligned (and the film distortion corrected) with the other half, and the DEM is measured on
  the half taken out, four ways. The check does not undo the orientation of the whole strip at 1/16 (its alignment,
  the focal length and the film motion), which used the reference of both halves: the figures on really unseen ground
  can be somewhat worse.

On the trial pair (KH-4B, an 8.5 x 9 km box on gently rolling ground):

* before alignment: bias of about 50 m, NMAD about 11 m;
* panoramic model (delivered): NMAD 2.6 m in the box, and 3.1-3.5 m with biases up to 5.3 m on the
  hold-out halves;
* film distortion corrected: NMAD 2.2 m in the box it was fitted to, but 2.9-5.7 m on the hold-out
  halves, with biases up to 4.7 m: no better on ground it had not seen, so not delivered;
* far from the box (beyond a few km): errors of 15 m and more.

The figures hold only near the aligned box. The differences from a modern DEM include the errors of the reference
(Copernicus GLO-30 is a surface model, with buildings and trees) and real change since the 1960s. On rough ground,
in deep shadow or with few features, expect worse.

The CORONA panoramic camera is modelled with ASP's optical bar model, developed for KH-9 and documented for KH-4B as
well. The defaults are those of KH-4/4A/4B: focal length 609.6 mm, scans at 7 microns, convergence of about 30
degrees between the fore and aft cameras. For KH-4B this is experimental: the camera's own calibration is not public,
and the film motion and focal length are solved from the photographs themselves. KH-4 and KH-4A have the same optics;
their ground resolution is coarser (7.6 m and 2.7 m), so their DEMs are coarser too.

## Command line

```
ppg plugin corona status
ppg plugin corona install
ppg plugin corona scans FOLDER
ppg plugin corona run PROJECT.ppg --forward FWD.ntf --aft AFT.ntf --centre LON LAT --size 8 [--date YYYY-MM-DD]
        [--box XMIN YMIN XMAX YMAX --crs EPSG:...] [--reference DEM.tif --datum egm2008] [--no-distortion]
        [--work FOLDER] [--resume RUN]
ppg plugin corona list|clean|remove PROJECT.ppg [RUN]
```

## Credits

Ames Stereo Pipeline: Beyer, R. A., Alexandrov, O., and McMichael, S. (2018). The Ames Stereo Pipeline: NASA's open
source software for deriving and processing terrain data. *Earth and Space Science*, 5, 537-548,
doi:10.1029/2018EA000409. Apache-2.0.

Copernicus DEM GLO-30: produced using Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space
GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.

CORONA imagery: courtesy of the U.S. Geological Survey.

Licence GPL-2.0-or-later.
