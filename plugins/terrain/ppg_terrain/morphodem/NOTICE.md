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
| `rvt.py` | `core_py/morphodem_core/rvt.py` | none |
| `rrim_rgb.py` | `_compose_rgb` of `qgis_plugin/rrim_rgb_composer.py` | the function alone, unchanged |
| `focal.py` | `core_py/morphodem_core/focal.py` | written again, see below |
| `../relief_filters.py` (`local_relief_hesse`) | `core_py/morphodem_core/local_models.py` | adapted: Fourier transforms in place of the loops, see below; GPL-3.0-or-later |

The files marked "none" are whole, so that they can be compared with the original: some of their functions are not used.
The program has a sky-view factor, opennesses, a local and a multi-scale relief and a multidirectional hillshade of its own:
the plugin offers only what the program lacks.

Changes of `focal.py` (2026-12-20): the Rust kernels and the statistic `relief` (unused here) removed; running sums of
SciPy instead of a view per cell (the same numbers on a DEM without holes, in a time that does not grow with the
window); the mean and the deviation are those of the cells with data in the window, where the original loses every
cell whose window touches a hole.

What `ppg_terrain/relief.py` does differently from MorphoDEM, without touching the files of this folder:

- **local dominance**: the sign is turned. MorphoDEM gives the mean angle from the cell *up* to its surroundings, so a
  mound comes out negative and a ditch positive; the usual reading (Hesse 2016) is the angle at which the cell looks
  *down* on its surroundings: what dominates is positive, bright.
- **Hesse's local relief**: the formulas of `local_models.py`, worked with Fourier transforms (2026-12-20). A crossing
  of zero is within the radius when the middle of its edge is, not when the crossing itself is: against
  the original the median difference was half a millimetre. Where no crossing is in reach the
  simple relief is left, as in MorphoDEM.
- **hillshade PCA**: the same component from the covariance summed by tiles; compared with `rvt.hillshade_pca`.
- **multi-scale topographic position**: three maps of `terrain.dev` as the red, green and blue of a picture (Lindsay et al.
  2015); the `mstp` of MorphoDEM gives one signed band.
- **red relief**: slope and differential openness coloured by `_compose_rgb`; MorphoDEM's `rrim_baseline` is a grey
  composite of another kind and is not here.
- **light smoothing**: not in MorphoDEM. The maps that read single cells get a Gaussian of a sixth of the size of the
  features first: chosen in `tests/test_relief.py` on low walls under the grain of a photogrammetric DEM.
- **sign of the hillshade PCA**: the one that lights the ground from the north-west; MorphoDEM follows the mean of the
  hillshades, which hardly says which side is lit.
