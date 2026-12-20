# MorphoDEM, the part used here

- Program: **MorphoDEM** 1.0.1, by Jordan Zavaleta (Jordan Zav)
- Address: https://github.com/jordan-zav/MorphoDEM
- Commit: `1d2cc0ff75746e8871b3ded52f6166ec2a72c72e` (2026-12-20)
- Licence: GPL-3.0-or-later (`LICENSE` in this folder)

Why a copy: MorphoDEM is not on PyPI, its build asks for Rust (optional kernels not needed here), and the plugin
installs nothing at its first use. Only the numerical modules of the relief maps are here: no QGIS, no command line, no
reading of files, no network.

| File here | Origin | Changes |
|---|---|---|
| `execution.py` | `core_py/morphodem_core/execution.py` | none |
| `terrain.py` | `core_py/morphodem_core/terrain.py` | none |
| `local_models.py` | `core_py/morphodem_core/local_models.py` | none |
| `rvt.py` | `core_py/morphodem_core/rvt.py` | none |
| `rrim_rgb.py` | `_compose_rgb` of `qgis_plugin/rrim_rgb_composer.py` | the function alone, unchanged |
| `focal.py` | `core_py/morphodem_core/focal.py` | written again, see below |

Changes of `focal.py` (2026-12-20): the Rust kernels and the statistic `relief` (unused here) removed; running sums of
SciPy instead of a view per cell (the same numbers on a DEM without holes, in a time that does not grow with the
window); the mean and the deviation are those of the cells with data in the window, where the original loses every
cell whose window touches a hole.

What `ppg_terrain/relief.py` does differently from MorphoDEM, without touching these files:

- **local dominance**: the sign is turned. MorphoDEM gives the mean angle from the cell *up* to its surroundings, so a
  mound comes out negative and a ditch positive; the usual reading (Hesse 2016) is the angle at which the cell looks
  *down* on its surroundings: what dominates is positive, bright.
- **multidirectional hillshade**: not MorphoDEM's. The plain mean of lights evenly spaced over the whole circle is, on any
  slope the lights all reach, `sin(altitude) * cos(slope)`: the directions cancel out and level ground is the lightest
  of all. The plugin weights four lights from the west and north (Mark 1992, USGS), each made by `terrain.hillshade`.
- **simple and Hesse's local relief**: the same formulas computed with Fourier transforms; the tests compare them
  with `local_models.slrm` and `local_models.lrm_hesse`. In Hesse's, where a feature is wider than the search circle
  MorphoDEM falls back to the simple relief and leaves a step in the middle of the mound: here the trend comes from
  the cells around, up to twice the radius away.
- **hillshade PCA**: the same component from the covariance summed by tiles; compared with `rvt.hillshade_pca`.
- **multi-scale topographic position**: three maps of `terrain.dev` as the red, green and blue of a picture (Lindsay et al.
  2015); `local_models.mstp` gives one signed band and is not used.
- **red relief**: slope and differential openness coloured by `_compose_rgb`; MorphoDEM's `rrim_baseline` is a grey
  composite of another kind and is not here.
- **light smoothing**: not in MorphoDEM. The maps that read single cells get a Gaussian of a sixth of the size of the
  features first: chosen in `tests/test_relief.py` on low walls under the grain of a photogrammetric DEM.
- **sign of the hillshade PCA**: the one that lights the ground from the north-west; MorphoDEM follows the mean of the
  hillshades, which hardly says which side is lit.
