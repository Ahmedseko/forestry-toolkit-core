"""Progress, cancellation and matching helpers shared by the core algorithms."""
import numpy as np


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
