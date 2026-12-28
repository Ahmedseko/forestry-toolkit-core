"""Progress, cancellation and matching helpers shared by the core algorithms."""
import math
from collections import namedtuple

import numpy as np

# 2G - R - B (0-255 scale) from which a pixel counts as green vegetation. 26 found 93 % of 110 bare ground samples of
# one site, the older 18 only 48 % (721 colour samples in 6 classes).
EXG = 26.0


def metres_per_degree(lat):
    """Length in metres of one degree of longitude and of latitude at this latitude (WGS 84 series)."""
    p = math.radians(lat)
    return (111412.84 * math.cos(p) - 93.5 * math.cos(3 * p) + 0.118 * math.cos(5 * p),
            111132.92 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p))


def value_scale(samples):
    """
    Factor that brings values to 0-255, from the 99th percentile of the bands.

    samples are (array, nodata) pairs, one for each band.
    """
    top = 0.0
    for data, nodata in samples:
        data = data[np.isfinite(data) & (data != nodata if nodata is not None else True)]
        if data.size:
            top = max(top, float(np.percentile(data, 99)))
    return 255.0 / top if top > 0 else 1.0


def not_collar(rgb):
    """False on pure black and pure white, the collar that mosaicking software leaves. rgb is (3, rows, columns)."""
    return (rgb.max(axis=0) > 0) & (rgb.min(axis=0) <= 240)


# Core window (written once) and the padded window to read so filters see real data across tile edges.
Tile = namedtuple("Tile", "x y w h rx ry rw rh")


def windows(width, height, size=2048, margin=0):
    """Windows that cover a grid exactly once, each padded by margin pixels on every side."""
    out = []
    for y in range(0, height, size):
        for x in range(0, width, size):
            w, h = min(size, width - x), min(size, height - y)
            rx, ry = max(0, x - margin), max(0, y - margin)
            out.append(Tile(x, y, w, h, rx, ry, min(width, x + w + margin) - rx, min(height, y + h + margin) - ry))
    return out


class Cancelled(Exception):
    """The user cancelled the run."""


class Feedback:
    """Silent stand-in for QgsProcessingFeedback: same method names, no QGIS needed."""

    def setProgress(self, percent):  # noqa: N802 - mirrors the QGIS method names
        pass

    def isCanceled(self):  # noqa: N802
        return False

    def pushInfo(self, text):  # noqa: N802
        pass

    def pushWarning(self, text):  # noqa: N802
        pass


class Span:
    """Maps a step's own 0-100 % onto the lo-hi range of the whole run."""

    def __init__(self, feedback, lo, hi):
        self._feedback, self._lo, self._hi = feedback, lo, hi

    def setProgress(self, percent):  # noqa: N802
        self._feedback.setProgress(self._lo + (self._hi - self._lo) * percent / 100.0)

    def __getattr__(self, name):
        return getattr(self._feedback, name)


def step(feedback, done, total):
    """Report progress and stop here if the user cancelled. Call it once per block, tile or feature batch."""
    if feedback.isCanceled():
        raise Cancelled()
    feedback.setProgress(100.0 * done / max(total, 1))


def match_points(a, b, max_dist):
    """
    One-to-one matching of two (n, 2) point arrays, closest pairs first.

    Returns (index_in_a, index_in_b, distance) arrays. Closest-first matters: taking each point's nearest
    neighbour in list order can steal the partner of a better pair and inflate "lost" and "new" counts.
    """
    from scipy.spatial import cKDTree
    a, b = np.asarray(a, float).reshape(-1, 2), np.asarray(b, float).reshape(-1, 2)
    none = np.zeros(0, int)
    if not len(a) or not len(b):
        return none, none, np.zeros(0)
    pairs = cKDTree(a).sparse_distance_matrix(cKDTree(b), max_dist, output_type="coo_matrix")
    order = np.argsort(pairs.data, kind="stable")
    used_a, used_b, keep = np.zeros(len(a), bool), np.zeros(len(b), bool), []
    for k in order:
        i, j = pairs.row[k], pairs.col[k]
        if not used_a[i] and not used_b[j]:
            used_a[i] = used_b[j] = True
            keep.append(k)
    keep = np.array(keep, int)
    return pairs.row[keep].astype(int), pairs.col[keep].astype(int), pairs.data[keep]
