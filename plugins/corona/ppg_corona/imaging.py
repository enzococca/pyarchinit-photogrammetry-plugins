"""The pixels of the scans, in strips (a KH-4B frame at 7 µm is ~108,000 x 7,500 pixels, 0.8 GB): tiled GeoTIFF
copies of the raw scans (the aft frame rotated by 180 degrees, as the ASP manual says: the scanner wrote it the other
way round), exact block averages at 1/k (each small pixel the mean of k x k full ones, so that cameras rescale
exactly), the 90-degree rotated crops the CSM linescan cameras need (scan lines along the image lines), and a VRT of
the size of a whole rotated image holding only its crop (``cam_gen --linescan-crop`` reads the size of the uncropped
image)."""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np

STRIP = 512  # rows read at a time
PROFILE = {"driver": "GTiff", "dtype": "uint8", "count": 1, "tiled": True, "blockxsize": 512, "blockysize": 512,
           "compress": "lzw", "BIGTIFF": "IF_SAFER"}


def _open(path):
    import rasterio
    import rasterio.errors

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        return rasterio.open(path)


def _quiet():
    import rasterio.errors

    w = warnings.catch_warnings()
    w.__enter__()
    warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
    return w


def _tick(progress, k: int, n: int, msg: str) -> None:
    if progress is not None and (k % 8 == 0 or k == n - 1):
        progress((k + 1) / n, msg)


def _stretch(src):
    """The function that brings the pixels of a scan to 8 bits: as they are when 8 bits already, else from the 0.1 to
    the 99.9 percentile of a reduced copy onto 1-255 (0, the frame outside the film, stays 0)."""
    if src.dtypes[0] == "uint8":
        return lambda a: a
    k = max(1, int(np.ceil(max(src.width, src.height) / 4000.0)))
    small = src.read(1, out_shape=(max(1, src.height // k), max(1, src.width // k))).astype("float64")
    v = small[np.isfinite(small) & (small > 0)]
    if v.size == 0:
        raise ValueError(f"{Path(src.name).name}: no pixels with a value")
    lo, hi = (float(q) for q in np.percentile(v, (0.1, 99.9)))
    gain = 254.0 / (hi - lo) if hi > lo else 0.0

    def to8(a):
        b = np.nan_to_num(a.astype("float32"), nan=0.0)
        return np.where(b > 0, np.clip(np.rint(1.0 + (b - lo) * gain), 1, 255), 0).astype(np.uint8)

    return to8


def convert(src, dst, rotate180: bool = False, progress=None, msg: str = "") -> tuple[int, int]:
    """A tiled GeoTIFF of the first band of ``src`` in 8 bits (a deeper scan stretched, :func:`_stretch`), turned by
    180 degrees when asked; its size."""
    import rasterio

    w = _quiet()
    try:
        with _open(src) as s:
            width, height = s.width, s.height
            to8 = _stretch(s)
            profile = dict(PROFILE, width=width, height=height)
            tmp = Path(str(dst) + ".part")
            with rasterio.open(tmp, "w", **profile) as d:
                n = (height + STRIP - 1) // STRIP
                for k in range(n):
                    r0 = k * STRIP
                    rows = min(STRIP, height - r0)
                    if rotate180:  # output rows r0..r0+rows are input rows height-r0-rows..height-r0, reversed
                        block = s.read(1, window=((height - r0 - rows, height - r0), (0, width)))
                        block = block[::-1, ::-1]
                    else:
                        block = s.read(1, window=((r0, r0 + rows), (0, width)))
                    d.write(np.ascontiguousarray(to8(block)), 1,
                            window=((r0, r0 + rows), (0, width)))
                    _tick(progress, k, n, msg)
            tmp.replace(dst)
    finally:
        w.__exit__(None, None, None)
    return width, height


def downsample(src, dst, factor: int = 16, progress=None, msg: str = "") -> tuple[int, int]:
    """The exact ``factor`` x ``factor`` block average of ``src`` (the last partial blocks left out); its size."""
    import rasterio

    w = _quiet()
    try:
        with _open(src) as s:
            width, height = s.width // factor, s.height // factor
            profile = dict(PROFILE, width=width, height=height, blockxsize=256, blockysize=256)
            tmp = Path(str(dst) + ".part")
            rows_per = max(1, STRIP // factor)
            with rasterio.open(tmp, "w", **profile) as d:
                n = (height + rows_per - 1) // rows_per
                for k in range(n):
                    o0 = k * rows_per
                    orows = min(rows_per, height - o0)
                    block = s.read(1, window=((o0 * factor, (o0 + orows) * factor), (0, width * factor)))
                    small = block.reshape(orows, factor, width, factor).mean(axis=(1, 3))
                    d.write(np.clip(np.rint(small), 0, 255).astype(np.uint8), 1, window=((o0, o0 + orows), (0, width)))
                    _tick(progress, k, n, msg)
            tmp.replace(dst)
    finally:
        w.__exit__(None, None, None)
    return width, height


def rotated_crop(src, dst, col0: int, col1: int) -> tuple[int, int]:
    """Columns ``col0:col1`` of ``src`` turned 90 degrees clockwise: image line ``r`` of the result is column
    ``col0 + r`` of ``src``; its size ``(height of src, col1 - col0)``."""
    import rasterio

    w = _quiet()
    try:
        with _open(src) as s:
            col0, col1 = max(0, int(col0)), min(s.width, int(col1))
            block = s.read(1, window=((0, s.height), (col0, col1)))
        out = np.ascontiguousarray(np.rot90(block, k=-1))
        profile = dict(PROFILE, width=out.shape[1], height=out.shape[0])
        with rasterio.open(dst, "w", **profile) as d:
            d.write(out, 1)
    finally:
        w.__exit__(None, None, None)
    return out.shape[1], out.shape[0]


def sized_vrt(dst, width: int, height: int, source, line0: int) -> Path:
    """A VRT of ``width`` x ``height`` (a whole rotated image) holding ``source`` from line ``line0`` on, nothing
    elsewhere: what ``cam_gen --linescan-crop`` needs to know the uncropped image without writing it."""
    w = _quiet()
    try:
        with _open(source) as s:
            sw, sh = s.width, s.height
    finally:
        w.__exit__(None, None, None)
    xml = (f'<VRTDataset rasterXSize="{int(width)}" rasterYSize="{int(height)}">\n'
           '  <VRTRasterBand dataType="Byte" band="1">\n    <NoDataValue>0</NoDataValue>\n'
           f'    <SimpleSource>\n      <SourceFilename relativeToVRT="0">{Path(source)}</SourceFilename>\n'
           '      <SourceBand>1</SourceBand>\n'
           f'      <SrcRect xOff="0" yOff="0" xSize="{sw}" ySize="{sh}"/>\n'
           f'      <DstRect xOff="0" yOff="{int(line0)}" xSize="{sw}" ySize="{sh}"/>\n'
           '    </SimpleSource>\n  </VRTRasterBand>\n</VRTDataset>\n')
    Path(dst).write_text(xml)
    return Path(dst)
