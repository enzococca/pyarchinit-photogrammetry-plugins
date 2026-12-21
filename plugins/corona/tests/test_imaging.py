"""The pixels: copies of the scans (the aft frame turned), exact block averages, rotated crops, the sized VRT; and
the camera files (the sample of cam_gen, the change of resolution)."""
from __future__ import annotations

import numpy as np
import pytest
import synth

from ppg_corona import camera, imaging


def _read(path):
    import rasterio

    with rasterio.open(path) as s:
        return s.read(1)


def test_copies_of_the_scans_and_the_aft_frame_turned(tmp_path, monkeypatch):
    monkeypatch.setattr(imaging, "STRIP", 5)  # several strips on a tiny image
    src = synth.write_nitf(tmp_path / "DS1117-9999DA502.ntf", synth.AFT_CORNERS, width=37, height=13)
    data = _read(src)
    assert imaging.convert(src, tmp_path / "fwd.tif") == (37, 13)
    assert np.array_equal(_read(tmp_path / "fwd.tif"), data)
    seen = []
    imaging.convert(src, tmp_path / "aft.tif", rotate180=True, progress=lambda f, m: seen.append(f))
    assert np.array_equal(_read(tmp_path / "aft.tif"), data[::-1, ::-1])
    assert seen[-1] == 1.0 and not (tmp_path / "aft.tif.part").exists()


def test_exact_block_averages(tmp_path, monkeypatch):
    monkeypatch.setattr(imaging, "STRIP", 8)
    src = synth.write_tif(tmp_path / "a.tif", width=70, height=35)
    data = _read(src).astype(float)
    assert imaging.downsample(src, tmp_path / "a4.tif", factor=4) == (17, 8)
    small = _read(tmp_path / "a4.tif")
    want = np.rint(data[:32, :68].reshape(8, 4, 17, 4).mean(axis=(1, 3)))
    assert np.array_equal(small, want.astype(np.uint8))


def test_rotated_crops_and_the_sized_vrt(tmp_path):
    src = synth.write_tif(tmp_path / "a.tif", width=50, height=9)
    data = _read(src)
    assert imaging.rotated_crop(src, tmp_path / "r.tif", 10, 30) == (9, 20)
    r = _read(tmp_path / "r.tif")
    assert np.array_equal(r[0], data[::-1, 10])  # line 0 is column 10, read upwards (clockwise turn)
    assert np.array_equal(r[19], data[::-1, 29])
    vrt = imaging.sized_vrt(tmp_path / "whole.vrt", 9, 50, tmp_path / "r.tif", 10)
    whole = _read(vrt)
    assert whole.shape == (50, 9) and np.array_equal(whole[10:30], r) and not whole[:10].any()


def test_the_sample_camera_and_its_rescaling(tmp_path):
    text = camera.sample(6805, 473, 7e-6 * 16)
    assert "OPTICAL_BAR" in text and "f = 0.609600" in text and "pitch = 0.000112" in text
    assert "velocity = 0 0 0" in text and "image_size = 6805 473" in text
    (tmp_path / "s.tsai").write_text(text)
    v = camera.read(tmp_path / "s.tsai")
    assert v["_head"] == ["VERSION_4", "OPTICAL_BAR"] and v["scan_dir"] == "right"
    v["image_center"] = "3402.0 236.0"
    camera.write(v, tmp_path / "small.tsai")
    camera.rescale(tmp_path / "small.tsai", tmp_path / "full.tsai", 108000, 7500, 16)
    full = camera.read(tmp_path / "full.tsai")
    assert full["image_size"] == "108000 7500"
    cx, cy = camera.numbers(tmp_path / "full.tsai", "image_center")
    assert (cx, cy) == pytest.approx(((3402.0 + 0.5) * 16 - 0.5, (236.0 + 0.5) * 16 - 0.5))
    assert camera.numbers(tmp_path / "full.tsai", "pitch")[0] == pytest.approx(7e-6)
    assert full["velocity"] == "0 0 0" and list(full)[:3] == ["_head", "image_size", "image_center"]


def test_a_16_bit_scan_is_stretched_not_wrapped(tmp_path):
    import rasterio

    a = np.tile(np.linspace(300, 40000, 400).astype("uint16"), (20, 1))
    a[:, :5] = 0  # outside the film
    with rasterio.open(tmp_path / "deep.tif", "w", driver="GTiff", width=400, height=20, count=1, dtype="uint16") as d:
        d.write(a, 1)
    imaging.convert(tmp_path / "deep.tif", tmp_path / "out.tif")
    out = _read(tmp_path / "out.tif").astype(int)
    assert out.dtype != "uint16" and not out[:, :5].any() and out[0, 5] <= 6 and out[0, -1] == 255
    assert (np.diff(out[0, 5:]) >= 0).all()  # brighter stays brighter
