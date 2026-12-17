"""A tile of the preserved masonry: a picture that repeats both ways without a seam, for the *Realistico* look.

* :func:`tile` makes it of a :class:`.recon_look.Sample` by image quilting: pieces of the sample that agree where they
  overlap, cut along the line where they differ least (between stones, mostly). The courses are level, and when their height
  can be measured the pieces move by whole courses only, so that it stays the height it is.
* :func:`save` writes it in ``RB/looks`` of the EM project.

The same sample and the same seed give the same picture. All of it comes from the sample, but a cut may join two stones into a
longer one or leave a piece of one, above all where the sample is small: it shows how the masonry looks, it is no survey of it.
Nor is the height map, guessed from light and dark for a light relief. Metres throughout; numpy and OpenCV.
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from .recon import ReconError
from .recon_look import SMALLEST_M, Sample, _among, _scaled, _shrunk, _small
from .scene import _UNSAFE, Folders, _replace
from .texts import t

TILE_PX = 2048
TILE_M, ENOUGH_M2 = (6.0, 4.0), 6.0  # the tile, when there is so much good wall; smaller from less


@dataclass
class Tile:
    """A picture that repeats both ways: ``image`` RGB, ``height`` 0-1 (a guess, for a light relief), ``mpp`` metres per pixel,
    ``course`` the height of the courses in metres (None when there are none to measure), ``joint`` how far above its lower edge
    their bed joints are and ``level`` how high the highest of the wall is, less all the whole courses below it: by these the courses of a
    reconstruction go on from those of the remains. ``cuts`` where its pieces meet."""

    image: np.ndarray
    height: np.ndarray
    mpp: float
    course: float | None = None
    unit: str = ""
    joint: float = 0.0
    level: float = 0.0
    cuts: np.ndarray | None = field(default=None, repr=False)

    @property
    def width_m(self) -> float:
        return self.image.shape[1] * self.mpp

    @property
    def height_m(self) -> float:
        return self.image.shape[0] * self.mpp


# -- the courses -------------------------------------------------------------------------------------------------------------------

LUMA = np.array([0.299, 0.587, 0.114], np.float32)  # of RGB


def _profiles(image: np.ndarray, mask: np.ndarray, cell: float, wide: float) -> list[np.ndarray]:
    """How much of each row of a wall is a level joint, in strips ``wide`` metres across, where enough of the strip is good."""
    level = _joints(image.astype(np.float32), cell)[..., 2]
    n = max(4, int(wide / cell))
    out = []
    for c in range(0, max(1, level.shape[1] - n // 2), max(1, n // 2)):
        m = mask[:, c:c + n].astype(np.float32)
        full = m.sum(1)
        rows = np.concatenate([[False], full > 0.5 * min(n, m.shape[1]), [False]])
        edges = np.flatnonzero(np.diff(rows.astype(np.int8)))
        if not len(edges):
            continue
        k = np.diff(edges)[::2].argmax()
        r = slice(*edges[2 * k:2 * k + 2])
        if (r.stop - r.start) * cell < 0.3:
            continue
        p = (level[r, c:c + n] * m[r]).sum(1) / full[r]
        p = cv2.GaussianBlur(p[:, None].astype(np.float32), (0, 0), max(0.7, 0.006 / cell))[:, 0].astype(float) - p.mean()
        if p.std() > 1e-3:
            out.append(p / p.std())
    return out


def _course(image: np.ndarray, mask: np.ndarray, mpp: float) -> float | None:
    """The height of the courses in metres, from how the rows of the wall repeat (their autocorrelation); None when they do not
    repeat clearly, twice at least: stones laid without courses, or courses each of its own height."""
    profiles = _profiles(image, mask, mpp, 1.0)
    longest = max((len(p) for p in profiles), default=0)
    lags = np.arange(int(longest * 0.5) + 1)
    total, weight = np.zeros(len(lags)), np.zeros(len(lags))
    for p in profiles:
        n = len(p)
        power = np.abs(np.fft.rfft(p, 2 * n)) ** 2
        r = np.fft.irfft(power)[:min(n // 2 + 1, len(lags))]
        total[:len(r)] += r
        weight[:len(r)] += n - np.arange(len(r))
    if not len(profiles) or longest * mpp < 0.45:
        return None
    r = np.convolve(total / np.maximum(weight, 1), [0.25, 0.5, 0.25], "same")

    def peak(lo: int, hi: int) -> tuple[float, float]:
        """The highest place of ``r`` between two lags, to a fraction of a pixel, and how high."""
        lo, hi = max(lo, 1), min(hi, len(r) - 2)
        if hi <= lo:
            return 0.0, -1.0
        k = lo + int(r[lo:hi + 1].argmax())
        if not (r[k] >= r[k - 1] and r[k] >= r[k + 1]):
            return 0.0, -1.0
        bend = r[k - 1] - 2 * r[k] + r[k + 1]
        return k + (0.5 * (r[k - 1] - r[k + 1]) / bend if bend < 0 else 0.0), float(r[k])

    start = int(0.06 / mpp)
    tops = [k for k in range(max(start, 1), len(r) - 1) if r[k] >= r[k - 1] and r[k] > r[k + 1] and r[k] > 0.2]
    if not tops:
        return None
    best = max(r[k] for k in tops)
    first = next(k for k in tops if r[k] > 0.75 * best)
    lag, high = peak(first - 1, first + 1)
    low = float(r[max(1, first // 3):first].min())
    if high < 0.3 or high - low < 0.45:  # between two joints the rows must differ from them
        return None
    for times in range(2, 12):  # many courses on, the height of one is known better
        found, up = peak(int(lag * times - 0.2 * lag), int(np.ceil(lag * times + 0.2 * lag)))
        if up < 0.5 * high:
            break
        lag = found / times
    # and best by the comb whose teeth fall on all the joints at once
    tries = lag * np.linspace(0.96, 1.04, 81)
    got = np.zeros(len(tries))
    for p in profiles:
        for tooth in (1, 2, 3):
            got += np.abs(np.exp(2j * np.pi * tooth * np.arange(len(p)) / tries[:, None]) @ p)
    return float(tries[got.argmax()] * mpp)


def _tilt(image: np.ndarray, mask: np.ndarray, mpp: float) -> float:
    """How much the courses climb to the right (metres for each metre), 0 when they are level or there are none: walls settle,
    and follow the ground. Between strips moved by it the rows of joints agree best."""
    by = max(1, int(round(0.01 / mpp)))
    grey, m = _shrunk(image.astype(np.float32) @ LUMA, by), _shrunk(mask.astype(np.float32), by) > 0.9
    grey = np.where(m, grey - _among(grey, m, 0.25 / (mpp * by)), 0)

    def sharp(slope: float) -> float:
        turn = np.array([[1, 0, 0], [slope, 1, -slope * grey.shape[1] / 2]], np.float32)
        size = grey.shape[1], grey.shape[0]
        g, w = cv2.warpAffine(grey.astype(np.float32), turn, size), cv2.warpAffine(m.astype(np.float32), turn, size)
        n = max(4, int(1.5 / (mpp * by)))
        s = [(g[:, c:c + n].sum(1), w[:, c:c + n].sum(1)) for c in range(0, max(1, g.shape[1] - n // 2), n)]
        return float(sum(((a / np.maximum(b, 1)) ** 2 * b)[b > 0.5 * min(n, g.shape[1])].sum() for a, b in s))

    level = sharp(0.0)
    slopes = np.arange(-0.2, 0.2001, 0.01)
    got = np.array([sharp(x) for x in slopes])
    best = slopes[got.argmax()]
    fine = best + np.arange(-0.01, 0.0101, 0.0025)
    best = float(fine[np.argmax([sharp(x) for x in fine])])
    return best if abs(best) > 0.012 and abs(best) < 0.19 and sharp(best) > 1.15 * level else 0.0


def _rectangle(good: np.ndarray) -> tuple[int, int, int, int]:
    """The largest rectangle ``(row, column, height, width)`` of a mask, 0 high when there is none."""
    best, where = 0, (0, 0, 0, 0)
    heights = np.zeros(good.shape[1] + 1, np.int64)
    for r, row in enumerate(good):
        heights[:-1] = (heights[:-1] + 1) * row
        stack: list[tuple[int, int]] = []
        for c, h in enumerate(heights.tolist()):
            start = c
            while stack and stack[-1][1] >= h:
                start, tall = stack.pop()
                if tall * (c - start) > best:
                    best, where = tall * (c - start), (r - tall + 1, start, tall, c - start)
            if h:
                stack.append((start, h))
    return where


# -- the tile ----------------------------------------------------------------------------------------------------------------------

def _best_cut(e: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The lines from the top to the foot of the bands ``e`` (K, rows, width) that cross the least difference, going sideways as
    far as they like: round a stone, along its joints. ``(cost (K,), where the line is in each row (K, rows))``."""
    k, rows, width = e.shape
    run = np.cumsum(e, axis=2)
    cost = np.empty_like(e)
    cost[:, 0] = e[:, 0]
    for r in range(1, rows):
        c = run[:, r]
        right = np.minimum.accumulate(cost[:, r - 1] - c, axis=1) + c
        left = np.minimum.accumulate((cost[:, r - 1] + c)[:, ::-1], axis=1)[:, ::-1] - c
        cost[:, r] = e[:, r] + np.minimum(right, left)
    at = np.empty((k, rows), np.int64)
    each = np.arange(k)
    at[:, -1] = cost[:, -1].argmin(1)
    total = cost[each, -1, at[:, -1]]
    for r in range(rows - 1, 0, -1):
        c = run[:, r]
        at[:, r - 1] = (cost[:, r - 1] + np.abs(c - c[each, at[:, r]][:, None])).argmin(1)
    return total, at


def _joints(image: np.ndarray, mpp: float) -> np.ndarray:
    """Where the joints between the stones are, 0-1, in three layers: all of them, the upright ones, the level ones. Thin lines
    darker than both their sides, or paler where the mortar is."""
    grey = cv2.GaussianBlur(image @ LUMA, (0, 0), max(0.6, 0.003 / mpp))
    n = max(3, int(0.05 / mpp) | 1)
    across, along = np.ones((1, n), np.uint8), np.ones((n, 1), np.uint8)
    found = [np.stack([cv2.morphologyEx(grey, how, k) for k in (across, along)], axis=-1) for how in (cv2.MORPH_BLACKHAT, cv2.MORPH_TOPHAT)]
    lines = max(found, key=lambda x: np.percentile(x, 97))
    lines = np.clip(lines / max(1.0, float(np.percentile(lines, 97))), 0, 1)
    # a line goes on for a while: a dark grain does not
    long = max(3, int(0.08 / mpp))
    lines = np.stack([np.minimum(lines[..., 0], 2 * cv2.blur(lines[..., 0], (1, long))), np.minimum(lines[..., 1], 2 * cv2.blur(lines[..., 1], (long, 1)))], axis=-1)
    return np.concatenate([lines.max(-1, keepdims=True), lines], axis=-1).astype(np.float32)


def _beside(x: np.ndarray, near: int, far: int, back: bool) -> np.ndarray:
    """The most of ``x`` (K, rows, columns) from ``near`` to ``far`` columns before (``back``) or after each."""
    x = x if back else x[:, :, ::-1]
    n = max(1, far - near + 1)
    pad = np.pad(x, ((0, 0), (0, 0), (near + n - 1, 0)))[:, :, :x.shape[2] + n - 1]
    out = np.lib.stride_tricks.sliding_window_view(pad, n, axis=2).max(-1)
    return out if back else out[:, :, ::-1]


def _join(old: np.ndarray, new: np.ndarray, bands: tuple[int, int, int, int], cell: float) -> tuple[np.ndarray, np.ndarray]:
    """Where the pieces ``new`` (K, h, w, 6: colours and :func:`_joints`) take the place of ``old`` (h, w, 6) when they overlap by
    ``bands`` pixels of ``cell`` metres on the left, the top, the right and the foot (0: nothing is there yet): ``(how much the
    cuts show (K,), the masks (K, h, w))``. A cut does not show where the two agree, nor beside a joint that stays: there a stone
    ends. It is kept from leaving a sliver between itself and the next joint."""
    k, h, w = new.shape[:3]
    diff = np.minimum(((new[..., :3] - old[None, ..., :3]) ** 2).sum(-1) / 600.0, 6.0)
    diff = np.stack([cv2.blur(d, (3, 3)) for d in diff])
    mask = np.ones((k, h, w), bool)
    total, length = np.zeros(k), 0
    near, far = max(1, int(0.03 / cell)), max(2, int(0.12 / cell))
    for side, band in enumerate(bands):
        if not band:
            continue
        level = side % 2  # a cut along the courses

        def facing(x):  # what was there first on the left, the cut from the top to the foot
            x = x.transpose(0, 2, 1) if level else x
            return x[:, :, ::-1] if side >= 2 else x

        reach = min(band + far, w if not level else h)
        e, was, now = (facing(x)[:, :, :reach] for x in (diff, old[None, ..., 3], new[..., 3]))
        line_was, line_now = (facing(x)[:, :, :reach] for x in (old[None, ..., 4 + level], new[..., 4 + level]))
        was = np.concatenate([was[:, :, :1], was[:, :, :-1]], axis=2)
        agree = np.minimum(1.0, e)  # where the two are the same there is nothing to cut off
        e = np.where(e > 0.05, np.maximum(e, 0.3), e)  # two stones of one colour are still two: cut there they make a long one
        sliver = agree * (_beside(line_was, near, far, True) + _beside(line_now, near, far, False))
        e = (e * (1 - 0.93 * np.maximum(was, now)) + 0.3 * sliver + 0.02)[:, :, :band]
        cost, at = _best_cut(np.ascontiguousarray(e))
        m = np.arange(w if not level else h)[None, None, :] >= at[:, :, None]
        m = m[:, :, ::-1] if side >= 2 else m
        mask &= m.transpose(0, 2, 1) if level else m
        total += cost
        length += e.shape[1]
    return total / max(1, length), mask


def _wrapped(x: np.ndarray, r: int, c: int, h: int, w: int) -> tuple[np.ndarray, np.ndarray]:
    """The rows and columns of a window of a picture that repeats, as indices for ``np.ix_``."""
    return np.arange(r, r + h) % x.shape[0], np.arange(c, c + w) % x.shape[1]


def _size(size_m, area: float) -> tuple[float, float]:
    """The width and height of a tile in metres: as asked, else as much as the good wall fills without showing itself too often."""
    if size_m is not None:
        width, height = size_m if isinstance(size_m, (tuple, list)) else (size_m, size_m)
        return max(SMALLEST_M, float(width)), max(SMALLEST_M, float(height))
    part = min(1.0, max(0.3, math.sqrt(area / ENOUGH_M2)))
    return TILE_M[0] * part, TILE_M[1] * part


def _rng(seed) -> np.random.Generator:
    return np.random.default_rng(int.from_bytes(hashlib.sha256(str(seed).encode("utf-8")).digest()[:8], "big"))


def tile(sample: Sample, seed, size_m=None) -> Tile:
    """A picture of the masonry of ``sample`` that repeats both ways without a seam. ``seed`` (a number or a text, such as the id
    of the unit): another one lays the same stones another way. ``size_m``: its width, or ``(width, height)``, in metres; the height
    is rounded to whole courses. Raises :class:`.recon.ReconError` for a sample that is not usable."""
    if not sample.usable:
        raise ReconError(t("Nessuna muratura da ripetere: {0}", "No masonry to repeat: {0}").format(sample.reason))
    rng = _rng(seed)
    image, good, mpp = sample.image, sample.mask, sample.mpp
    width, height = _size(size_m, float(good.sum()) * mpp ** 2)
    by = max(1.0, width / mpp / TILE_PX, height / mpp / TILE_PX)
    if by > 1:
        wide = image.shape[1]
        image, good = _scaled(image, by), _scaled(good.astype(np.float32), by) > 0.99
        mpp *= wide / image.shape[1]
    slope = _tilt(image, good, mpp)
    if slope:
        turn = np.array([[1, 0, 0], [slope, 1, -slope * image.shape[1] / 2]], np.float32)
        size = image.shape[1], image.shape[0]
        image = cv2.warpAffine(image, turn, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        good = cv2.warpAffine(good.astype(np.uint8), turn, size, flags=cv2.INTER_NEAREST) > 0
    course = _course(image, good, mpp)
    f = int(np.clip(round(0.010 / mpp), 1, 6))  # the pieces are sought on a grid of about a centimetre
    rows = max(2, round(height / course)) * course if course else height
    if rows / mpp > TILE_PX:
        rows -= course or 0
    shape = min(TILE_PX // f, max(1, round(rows / mpp / f))), min(TILE_PX // f, max(1, round(width / mpp / f)))
    laid, cuts = _laid(image, good, mpp, course, f, shape, rng)
    laid = _level(laid, mpp)
    joint = level = 0.0
    if course:
        joint = _bed(laid, np.ones(laid.shape[:2], bool), mpp, course)
        first = _bed(image, good, mpp, course)
        top = first + math.floor((len(good) * mpp - first) / course) * course  # the highest: from there a reconstruction goes on
        level = (sample.foot + top / sample.rise) % course
    return Tile(laid, _height(laid, mpp, _sunk(sample)), float(mpp), course, sample.unit, joint, level, cuts)


def _bed(image: np.ndarray, mask: np.ndarray, mpp: float, course: float) -> float:
    """How far above the lower edge of a wall its bed joints are, less the whole courses: where the rows agree best."""
    level = _joints(image.astype(np.float32), mpp)[..., 2] * mask
    full = mask.sum(1)
    rows = np.where(full > 0.1 * mask.shape[1], level.sum(1) / np.maximum(full, 1), 0.0)
    turn = np.exp(2j * np.pi * (len(rows) - np.arange(len(rows)) - 0.5) * mpp / course)
    at = np.arange(0, course, mpp / 4)
    # a joint is a thin line: the period and its halves and thirds
    found = sum((np.exp(-2j * np.pi * k * at / course) * (rows * turn ** k).sum()).real for k in (1, 2, 3))
    return float(at[int(found.argmax())])


CANDIDATES = 48


def _laid(image, good, mpp: float, course: float | None, f: int, shape: tuple[int, int], rng) -> tuple[np.ndarray, np.ndarray]:
    """The quilt: pieces of ``image`` on a picture that repeats, ``f`` times the ``shape`` of the search grid; and its cuts."""
    cell = mpp * f
    h, w = (n // f * f for n in image.shape[:2])
    fine, good = image[:h, :w].astype(np.float32), good[:h, :w]
    fine = np.concatenate([fine, _joints(fine, mpp)], axis=-1)  # the colours, then the joints
    small, free = _halves(fine, f), (_shrunk(good.astype(np.float32), f) > 0.999)
    by = max(1, int(round(0.03 / cell)))
    *_, rh, rw = _rectangle(_shrunk(free.astype(np.float32), by) > 0.999)
    rh, rw = rh * by * cell, rw * by * cell
    size = np.array([np.clip(0.55 * rh, 0.36, 1.2), np.clip(0.5 * rw, min(0.75, 0.75 * rw), 1.4)])
    over = np.array([min(0.95 * course, 0.35) if course else 0.22, np.clip(2.2 * course, 0.25, 0.6) if course else 0.4])
    H, W = shape
    size = np.minimum(size, np.array([H, W]) * cell * 0.95)  # a piece does not go round the tile onto itself
    least, found = np.minimum(size, [0.45, 0.65]), None
    while True:  # large pieces keep the wall as it is, but they must reach most of it: else the same few stones come back
        ph, pw = np.maximum(8, np.round(size / cell).astype(int))
        ok = _fits(free, ph, pw)
        if ok is not None and ok.any():
            found = ph, pw, ok
            if _reached(ok, ph, pw, free.shape).sum() > 0.8 * free.sum():
                break
        if found and (size <= least).all():
            break
        if size.min() < 0.25:
            raise ReconError(t("Nessuna muratura da ripetere: {0}", "No masonry to repeat: {0}").format(_small()))
        size = size * 0.9 if not found else np.maximum(size * 0.9, least)
    ph, pw, ok = found
    bands = [max(3, int(min(o / cell, 0.46 * n))) for o, n in zip(over, (ph, pw))]
    n = [max(2, int(np.ceil(total / (p - b)))) for total, p, b in zip((H, W), (ph, pw), bands)]
    p_rows, p_cols = [np.round(np.arange(k) * total / k).astype(int) for k, total in zip(n, (H, W))]

    out, coarse = np.zeros((H * f, W * f, 6), np.float32), np.zeros((H, W, 6), np.float32)
    cuts = np.zeros((H * f, W * f), bool)
    used, strange = np.zeros(free.shape, np.float32), _strange(small[..., :3], free, cell)
    sums = cv2.integral(strange)
    laid = []  # what lies where: row and column of the tile, of the sample
    phase = None
    for j, top in enumerate(p_rows):
        for i, left in enumerate(p_cols):
            # the seams lie inside the picture and not on its edges, and those of a row not over those of the next
            r, c = int(top + H / n[0] / 2), int(left + (j % 2) * W / n[1] / 2 + W / n[1] / 3)
            # how far this piece goes over what is there already
            band = (int(p_cols[i - 1] + pw - left) if i else 0, int(p_rows[j - 1] + ph - top) if j else 0,
                    int(left + pw - W) if i == n[1] - 1 else 0, int(top + ph - H) if j == n[0] - 1 else 0)
            allowed = ok.copy()
            if course and phase is not None:
                off = (np.arange(ok.shape[0]) - r - phase) * cell / course
                rows = np.abs(off - np.round(off)) < 0.12
                if allowed[rows].any():
                    allowed &= rows[:, None]
            y, x = _choose(small, coarse, used, (laid, sums), allowed, (r, c, ph, pw), band, cell, rng)
            if phase is None:
                phase = y - r
            win = _wrapped(coarse, r, c, ph, pw)
            fwin = _wrapped(out, r * f, c * f, ph * f, pw * f)
            fband = tuple(b * f for b in band)
            old = out[np.ix_(*fwin)]
            Y, X = _nudged(fine, good, old, (y * f, x * f), fband, f)
            new = fine[Y:Y + ph * f, X:X + pw * f]
            _, mask = _join(old, new[None], fband, mpp)
            mask = mask[0]
            soft = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), max(0.8, 0.004 / mpp))[..., None]
            there = _there((ph * f, pw * f), fband)[..., None]
            out[np.ix_(*fwin)] = np.where(there, old * (1 - soft) + new * soft, new)
            line = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
            cuts[np.ix_(*fwin)] = np.where(mask & ~line, False, cuts[np.ix_(*fwin)]) | (line & there[..., 0])
            coarse[np.ix_(*win)] = _halves(out[np.ix_(*fwin)], f)
            laid.append((r, c, y, x))
            inside = slice(y + band[1], y + ph - band[3]), slice(x + band[0], x + pw - band[2])
            used[inside] += strange[inside]
    return np.clip(out[..., :3] + 0.5, 0, 255).astype(np.uint8), cuts


def _fits(free: np.ndarray, ph: int, pw: int) -> np.ndarray | None:
    """Where a piece may have its upper left corner, all of it on good masonry."""
    if ph > free.shape[0] or pw > free.shape[1]:
        return None
    s = cv2.integral(free.astype(np.uint8))
    return (s[ph:, pw:] - s[:-ph, pw:] - s[ph:, :-pw] + s[:-ph, :-pw]) == ph * pw


def _reached(ok: np.ndarray, ph: int, pw: int, shape) -> np.ndarray:
    """The places of the sample that one of the pieces ``ok`` holds."""
    s = cv2.integral(np.pad(ok, ((ph - 1, ph - 1), (pw - 1, pw - 1))).astype(np.uint8))
    return (s[ph:, pw:] - s[:-ph, pw:] - s[ph:, :-pw] + s[:-ph, :-pw])[:shape[0], :shape[1]] > 0


def _halves(x: np.ndarray, by: int) -> np.ndarray:
    return np.concatenate([_shrunk(x[..., :3], by), _shrunk(x[..., 3:], by)], axis=-1) if by > 1 else x


def _there(shape: tuple[int, int], bands) -> np.ndarray:
    """Where in its window a piece goes over something."""
    m = np.zeros(shape, bool)
    left, top, right, foot = bands
    m[:, :left] = m[:top] = True
    if right:
        m[:, -right:] = True
    if foot:
        m[-foot:] = True
    return m


def _choose(small, coarse, used, laid, allowed, window, band, cell, rng) -> tuple[int, int]:
    """The row and column of the sample of the piece that goes best into ``window``: of those that agree most where they overlap,
    the one whose cuts show least; stones laid already count against it."""
    r, c, ph, pw = window
    if not any(band):
        at = np.argwhere(allowed)
        return tuple(int(v) for v in at[rng.integers(len(at))])
    old = coarse[np.ix_(*_wrapped(coarse, r, c, ph, pw))]
    over = _there((ph, pw), band).astype(np.float32)
    cost = cv2.matchTemplate(small[..., :3], old[..., :3], cv2.TM_SQDIFF, mask=np.repeat(over[..., None], 3, 2)) / over.sum()
    s = cv2.integral(used)
    again = (s[ph:, pw:] - s[:-ph, pw:] - s[ph:, :-pw] + s[:-ph, :-pw]) / (ph * pw)
    # only from what came least so far: the stone that agrees with everything would come at every metre
    allowed = allowed & (again <= np.percentile(again[allowed], 25))
    cost = np.where(allowed, (np.maximum(cost, 0) + 20) * (1 + 0.5 * again), np.inf).astype(np.float64)
    reach = max(2, int(0.15 * pw)), max(2, int(0.1 * ph))
    found = []
    while len(found) < CANDIDATES and np.isfinite(cost.min()):
        y, x = np.unravel_index(cost.argmin(), cost.shape)
        found.append((int(y), int(x)))
        cost[max(0, y - reach[1]):y + reach[1] + 1, max(0, x - reach[0]):x + reach[0] + 1] = np.inf
    shows, _ = _join(old, np.stack([small[y:y + ph, x:x + pw] for y, x in found]), band, cell)
    shows = (shows + 0.1) * (1 + np.array([_seen_near(at, *laid, window, coarse.shape, 1.5 / cell) for at in found])) * rng.uniform(1, 1.1, len(found))
    return found[int(shows.argmin())]


def _strange(colours: np.ndarray, mask: np.ndarray, cell: float) -> np.ndarray:
    """How much each place of the wall stands out of it, 1 on average: it is by its one dark stone that a repeated wall shows."""
    lab = cv2.cvtColor((np.clip(colours, 0, 255) / 255).astype(np.float32), cv2.COLOR_RGB2LAB)
    soft = np.stack([_among(lab[..., k], mask, 0.05 / cell) for k in range(3)], axis=-1)
    off = np.linalg.norm(soft - np.median(soft[mask], axis=0), axis=-1) ** 2
    return np.clip(off / max(1e-6, float(off[mask].mean())), 0.2, 6).astype(np.float32)


def _seen_near(at, laid, sums, window, shape, reach: float) -> float:
    """How much of the piece ``at`` (row, column of the sample) is in the tile already, more when it is near and when it stands out
    (``sums``: the integral of :func:`_strange`): the eye finds two equal stones side by side at once. The same stones going on where
    they are do not count."""
    (y, x), (r, c, ph, pw), total = at, window, 0.0
    for r0, c0, y0, x0 in laid:
        top, left, foot, right = max(y, y0), max(x, x0), min(y, y0) + ph, min(x, x0) + pw
        if foot > top and right > left:
            shared = (sums[foot, right] - sums[top, right] - sums[foot, left] + sums[top, left]) / (ph * pw)
            away = [(a + n / 2) % n - n / 2 for a, n in zip(((r - y) - (r0 - y0), (c - x) - (c0 - x0)), shape)]
            far = math.hypot(*away)
            total += shared * (0.5 + 3.0 * math.exp(-far / reach)) if far > 2 else 0.0
    return total


def _nudged(fine, good, old, at, band, f: int) -> tuple[int, int]:
    """``at`` moved by less than a cell of the grid to where the piece agrees best with what it goes over."""
    (ph, pw), (y, x) = old.shape[:2], at
    if not any(band) or f == 1:
        return y, x
    y0, x0 = max(0, y - f), max(0, x - f)
    part = fine[y0:min(fine.shape[0], y + ph + f), x0:min(fine.shape[1], x + pw + f)]
    over = _there((ph, pw), band).astype(np.float32)
    cost = cv2.matchTemplate(part[..., :3], old[..., :3], cv2.TM_SQDIFF, mask=np.repeat(over[..., None], 3, 2))
    s = cv2.integral((~good[y0:y0 + part.shape[0], x0:x0 + part.shape[1]]).astype(np.uint8))
    bad = s[ph:, pw:] - s[:-ph, pw:] - s[ph:, :-pw] + s[:-ph, :-pw]
    cost = np.where(bad == 0, cost, np.inf)
    if not np.isfinite(cost).any():
        return y, x
    dy, dx = np.unravel_index(cost.argmin(), cost.shape)
    return y0 + int(dy), x0 + int(dx)


def _repeated_blur(x: np.ndarray, sigma: float) -> np.ndarray:
    """A picture that repeats, smoothed across its edges too."""
    pad = min(int(3 * sigma) + 1, *x.shape[:2])
    return cv2.GaussianBlur(cv2.copyMakeBorder(x, pad, pad, pad, pad, cv2.BORDER_WRAP), (0, 0), sigma)[pad:-pad, pad:-pad]


def _level(image: np.ndarray, mpp: float) -> np.ndarray:
    """The tile without its large light and dark places, by which the eye finds where it repeats."""
    by = max(1, int(0.03 / mpp))
    grey = image.astype(np.float32) @ LUMA
    small = cv2.resize(grey, (max(1, grey.shape[1] // by), max(1, grey.shape[0] // by)), interpolation=cv2.INTER_AREA)
    wide = _repeated_blur(small, 0.5 / (mpp * by))
    gain = (small.mean() / np.maximum(wide, 1)) ** 0.7
    pad = cv2.copyMakeBorder(gain.astype(np.float32), 1, 1, 1, 1, cv2.BORDER_WRAP)
    h, w = grey.shape
    y, x = np.meshgrid((np.arange(h) + 0.5) * small.shape[0] / h + 0.5, (np.arange(w) + 0.5) * small.shape[1] / w + 0.5, indexing="ij")
    full = cv2.remap(pad, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LINEAR)
    return np.clip(image * full[..., None] + 0.5, 0, 255).astype(np.uint8)


def _sunk(sample: Sample) -> float:
    """1 when what is dark lies deeper on this wall, -1 when it stands out (mortar paler than the stones it lies behind): the
    surface of the model says it, as far as it is fine enough."""
    if sample.relief is None:
        return 1.0
    by = max(1, int(round(0.01 / sample.mpp)))
    m = _shrunk((sample.mask & np.isfinite(sample.relief)).astype(np.float32), by) > 0.99
    if m.sum() < 500:
        return 1.0
    cell = sample.mpp * by
    a = _shrunk(sample.image.astype(np.float32) @ LUMA, by)
    b = _shrunk(np.nan_to_num(sample.relief), by)
    a, b = (x - _among(x, m, 0.06 / cell) for x in (a, b))
    both = float((a * b)[m].mean() / max(1e-9, a[m].std() * b[m].std()))
    return -1.0 if both < -0.15 else 1.0


def _height(image: np.ndarray, mpp: float, sign: float) -> np.ndarray:
    grey = _repeated_blur(image.astype(np.float32) @ LUMA, max(0.8, 0.004 / mpp))
    rough = sign * (grey - _repeated_blur(grey, 0.06 / mpp))
    lo, hi = np.percentile(rough, [1, 99])
    return np.clip((rough - lo) / max(1e-3, hi - lo), 0, 1).astype(np.float32)


# -- the files ---------------------------------------------------------------------------------------------------------------------

def save(tile: Tile, folders: Folders, unit) -> Path:
    """``tile`` in ``RB/looks`` of the EM project: ``<unit>-<sha>.jpg``, its height map beside it (PNG, 16 bits) and a json that
    says the unit, the scale and the date. No coordinates, no paths and no name of the project in them. The same tile is written once.
    Returns the path of the picture."""
    folder = folders.survey / "looks"
    name = str(getattr(unit, "name", "") or tile.unit)
    stem = _UNSAFE.sub("_", name).encode("utf-8")[:60].decode("utf-8", "ignore").strip(" ._") or "muratura"
    sha = hashlib.sha256(tile.image.tobytes() + tile.height.tobytes() + repr((tile.image.shape, tile.mpp, name)).encode()).hexdigest()[:8]
    path = folder / f"{stem}-{sha}.jpg"
    relief, said = folder / f"{stem}-{sha}-h.png", path.with_suffix(".json")
    if path.exists() and relief.exists() and said.exists():
        return path
    info = {"unit": name, "metres_per_pixel": tile.mpp, "width_m": round(tile.width_m, 4), "height_m": round(tile.height_m, 4),
            "course_m": tile.course, "joint_m": tile.joint, "level_m": tile.level, "height_map": relief.name,
            "height_map_is": "guessed from light and dark, for a light relief only", "date": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    tall = np.round(tile.height * 65535).astype(np.uint16)
    what = {relief: cv2.imencode(".png", tall)[1].tobytes(), said: json.dumps(info, ensure_ascii=False, indent=1).encode("utf-8"),
            path: cv2.imencode(".jpg", tile.image[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 94])[1].tobytes()}
    token = uuid.uuid4().hex[:8]
    try:
        for target, data in what.items():  # the picture last: who sees it finds the rest
            part = target.with_name(f".{target.name}.{token}.part")
            try:
                folder.mkdir(parents=True, exist_ok=True)
                part.write_bytes(data)
                _replace(part, target)
            finally:
                part.unlink(missing_ok=True)
    except OSError as exc:
        raise ReconError(t("{0} non si scrive: {1}", "{0} cannot be written: {1}").format(path.name, exc.strerror or type(exc).__name__)) from exc
    return path


__all__ = ["Tile", "tile", "save"]
