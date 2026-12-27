"""
Planting pattern of a plantation: rows, spacing and gaps, read from the tree positions alone.

In a planted stand the vectors between neighbouring trees pile up at a few lengths and directions. The strongest short
ones are the planting vectors. They are estimated in small windows, so rows may bend and blocks may differ in direction.
"""
from collections import deque

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from .common import Feedback, step

CELL = 8       # window size, in tree spacings
REACH = 4      # longest planting vector that is looked for, in tree spacings
BINS = 8       # histogram bins per tree spacing
SNAP = 0.4     # a tree belongs to a planting position when it is within this share of the spacing


def _peaks(vectors, trees, unit):
    """Planting vectors in one window, one of each +/- pair: (k, 2) array and the share of trees that have each."""
    edges = np.arange(-REACH * BINS, REACH * BINS + 2) - 0.5
    count, _, _ = np.histogram2d(vectors[:, 0] / unit * BINS, vectors[:, 1] / unit * BINS, bins=(edges, edges))
    smooth = ndimage.gaussian_filter(count, 1.0, mode="constant")
    top = (smooth == ndimage.maximum_filter(smooth, size=5)) & (smooth > 0.25 * smooth.max())
    found, share = [], []
    for i, j in np.argwhere(top):
        guess = np.array([i - REACH * BINS, j - REACH * BINS]) * unit / BINS
        if guess[0] < 0 or (guess[0] == 0 and guess[1] < 0) or np.hypot(*guess) < 0.5 * unit:
            continue
        near = vectors[np.hypot(*(vectors - guess).T) < 0.25 * unit]
        if len(near):
            found.append(near.mean(axis=0))
            share.append(len(near) / trees)
    share = np.array(share)
    keep = share >= 0.5 * share.max() if len(share) else []
    return np.array(found)[keep] if len(share) else np.zeros((0, 2)), share[keep] if len(share) else share


def _cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _choose(peaks, share, direction):
    """The row vector among the peaks: the shortest, or the one along direction (unit vector) when it is given."""
    length = np.hypot(*peaks.T)
    if direction is not None:
        along = np.abs(peaks @ direction) / length > np.cos(np.radians(12))
        if along.any():
            return np.nonzero(along)[0][np.argmin(length[along])]
    short = np.nonzero(length <= 1.15 * length.min())[0]
    return short[np.argmax(share[short])]


def pattern(points, azimuth=None, feedback=Feedback()):
    """
    Row vector and cross-row vector at every tree, both (n, 2) in metres; NaN where the trees show no pattern.

    azimuth is the row direction in degrees from north, or None to take the direction of the closest spacing.
    """
    index = cKDTree(points)
    unit = float(np.median(index.query(points, k=2)[0][:, 1]))
    if unit <= 0:
        raise ValueError("Most trees lie on top of each other. Remove duplicate points first.")
    direction = None if azimuth is None else np.array([np.sin(np.radians(azimuth)), np.cos(np.radians(azimuth))])
    cell = np.floor((points - points.min(axis=0)) / (CELL * unit)).astype(int)
    cells = {}
    for i, key in enumerate(map(tuple, cell)):
        cells.setdefault(key, []).append(i)
    window = {}
    for n, (key, members) in enumerate(cells.items()):
        step(feedback, n, 2 * len(cells))
        centre = points.min(axis=0) + (np.array(key) + 0.5) * CELL * unit
        near = index.query_ball_point(centre, (CELL / 2 + 2) * unit * 1.2)
        pairs = index.query_ball_point(points[near], REACH * unit)
        start = np.repeat(near, [len(p) for p in pairs])
        vectors = points[np.concatenate(pairs).astype(int)] - points[start]
        vectors = vectors[np.abs(vectors).sum(axis=1) > 0]
        if len(near) >= 6 and len(vectors):
            window[key] = _peaks(vectors, len(near), unit) + (len(members),)
    window = {k: v for k, v in window.items() if len(v[0])}
    # From the clearest window outwards, each window follows its neighbour, so a triangular pattern with three equally
    # good directions keeps the same one, also when the rows bend.
    rows, across = {}, {}
    for key in sorted(window, key=lambda k: -window[k][1].max() * window[k][2]):
        if key in rows:
            continue
        rows[key] = window[key][0][_choose(*window[key][:2], direction)]
        queue = deque([key])
        while queue:
            here = queue.popleft()
            for there in ((here[0] + dx, here[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                if there in rows or there not in window:
                    continue
                peaks = window[there][0]
                peaks = np.where((peaks @ rows[here] < 0)[:, None], -peaks, peaks)
                gap = np.hypot(*(peaks - rows[here]).T)
                if gap.min() < 0.25 * np.hypot(*rows[here]):
                    rows[there] = peaks[gap.argmin()]
                    queue.append(there)
    for key, row in rows.items():
        peaks = window[key][0]
        side = peaks[np.abs(_cross(peaks, row)) > 0.4 * np.hypot(*peaks.T) * np.hypot(*row)]
        if len(side):
            across[key] = side[np.argmin(np.hypot(*side.T))]
    a, b = np.full(points.shape, np.nan), np.full(points.shape, np.nan)
    for key, members in cells.items():
        a[members], b[members] = rows.get(key, np.nan), across.get(key, np.nan)
    return _follow(points, index, a), b


def _follow(points, index, a):
    """Replace the window's row vector by the mean of what the nine nearest trees really have: follows bends."""
    near = index.query(points, k=min(9, len(points)))[1]
    for _ in range(3):
        known = np.nonzero(np.isfinite(a[:, 0]))[0]
        own = np.full(points.shape, np.nan)
        for sign in (1, -1):
            todo = known[np.isnan(own[known, 0])]
            dist, hit = index.query(points[todo] + sign * a[todo])
            good = dist < SNAP * np.hypot(*a[todo].T)
            own[todo[good]] = sign * (points[hit[good]] - points[todo[good]])
        around = own[near]
        around = np.where((np.einsum("ijk,ik->ij", around, a) < 0)[..., None], -around, around)
        count = np.isfinite(around[..., 0]).sum(axis=1)
        good = count >= 3
        a = a.copy()
        a[good] = np.nansum(around[good], axis=1) / count[good, None]
    return a


def _links(points, index, a, max_gap):
    """Row neighbours as (tree, tree, steps); a tree has at most one neighbour on each side."""
    known = np.nonzero(np.isfinite(a[:, 0]))[0]
    size = np.hypot(*a.T)
    offers = []
    for steps in range(1, max_gap + 2):
        for side, sign in enumerate((1, -1)):
            dist, hit = index.query(points[known] + sign * steps * a[known])
            good = (dist < SNAP * size[known]) & (hit != known)
            i, j = known[good], hit[good]
            back = np.where(np.einsum("ij,ij->i", a[i], a[j]) >= 0, 1 - side, side)  # the side of j that faces i
            offers.append(np.column_stack([np.full(len(i), steps), dist[good] / size[i], i, np.full(len(i), side), j, back]))
    offers = np.concatenate(offers)
    offers = offers[np.lexsort((offers[:, 1], offers[:, 0]))]
    taken, links = np.zeros((len(points), 2), bool), []
    for steps, _, i, side, j, back in offers:
        i, side, j, back = int(i), int(side), int(j), int(back)
        if not taken[i, side] and not taken[j, back]:
            taken[i, side] = taken[j, back] = True
            links.append((i, j, int(steps)))
    return links


def rows_and_gaps(points, azimuth=None, max_gap=2, min_trees=3, feedback=Feedback()):
    """
    Planting rows and the empty positions in them. points: (n, 2) array in metres.

    max_gap is the largest number of trees missing in a row that is still counted as a gap and not as the end of the row.
    Returns a dict: rows (lists of tree indices in order), missing (m, 2), missing_row, spacing (distance along the row
    per tree position), across (distance between rows), per_ha (planting density of the pattern), shape and in_rows
    (share of the trees that belong to a row; well below 1 means the stand is not planted regularly).
    """
    points = np.asarray(points, float).reshape(-1, 2)
    if len(points) < 10:
        raise ValueError(f"Only {len(points)} trees: at least 10 are needed to recognise a planting pattern.")
    a, b = pattern(points, azimuth, feedback)
    index = cKDTree(points)
    links = _links(points, index, a, max_gap)
    neighbours, steps_of = [[] for _ in points], {}
    for i, j, steps in links:
        neighbours[i].append(j)
        neighbours[j].append(i)
        steps_of[min(i, j), max(i, j)] = steps
    rows, seen = [], np.zeros(len(points), bool)
    for start in sorted(range(len(points)), key=lambda i: len(neighbours[i])):  # row ends first
        if seen[start]:
            continue
        chain, here = [], start
        while here is not None:
            seen[here] = True
            chain.append(here)
            here = next((k for k in neighbours[here] if not seen[k]), None)
        if len(chain) >= min_trees:
            rows.append(chain)
    if not rows:
        raise ValueError("The trees do not form rows. This tool is for planted stands with a regular spacing.")
    mean = np.nanmean(np.where((a[:, :1] < 0) | ((a[:, :1] == 0) & (a[:, 1:] < 0)), -a, a), axis=0)
    normal = np.array([mean[1], -mean[0]]) / np.hypot(*mean)
    rows = [r if (points[r[-1]] - points[r[0]]) @ mean >= 0 else r[::-1] for r in rows]
    rows.sort(key=lambda r: float((points[r] @ normal).mean()))
    missing, owner, spacing = [], [], []
    for n, chain in enumerate(rows):
        step(feedback, len(rows) + n, 2 * len(rows))
        for i, j in zip(chain[:-1], chain[1:]):
            steps = steps_of[min(i, j), max(i, j)]
            spacing.append(np.hypot(*(points[j] - points[i])) / steps)
            for k in range(1, steps):
                missing.append(points[i] + (points[j] - points[i]) * k / steps)
                owner.append(n)
    missing, spacing = np.array(missing).reshape(-1, 2), float(np.median(spacing))
    if len(missing):  # a stray tree close by means the position is planted, only off its line
        free = index.query(missing)[0] > 0.5 * spacing
        missing, owner = missing[free], np.array(owner)[free]
    with np.errstate(invalid="ignore"):
        area = float(np.nanmedian(np.abs(_cross(a, b)))) if np.isfinite(b).any() else float("nan")
    return {"rows": rows, "missing": missing, "missing_row": np.asarray(owner, int), "spacing": spacing,
            "across": area / spacing, "per_ha": 10000 / area, "shape": _shape(a, b),
            "in_rows": sum(map(len, rows)) / len(points)}


def _shape(a, b):
    """Name of the pattern, from the length ratio of the two planting vectors and the angle between them."""
    with np.errstate(invalid="ignore"):
        la, lb = np.hypot(*a.T), np.hypot(*b.T)
        ratio = np.nanmedian(lb / la)
        angle = np.degrees(np.arccos(np.clip(np.nanmedian(np.abs(np.einsum("ij,ij->i", a, b)) / (la * lb)), 0, 1)))
    if not np.isfinite(ratio):
        return "single row"
    if angle > 80:
        return "square" if 0.9 < ratio < 1.1 else "rectangular"
    return "triangular" if abs(angle - 60) < 8 and 0.85 < ratio < 1.15 else "staggered"


def neighbourhood(points, radius):
    """Distance to the nearest other tree and number of trees per hectare within radius metres, for every tree."""
    points = np.asarray(points, float).reshape(-1, 2)
    if len(points) < 2:
        raise ValueError("At least two trees are needed.")
    index = cKDTree(points)
    count = index.query_ball_point(points, radius, return_length=True)
    return index.query(points, k=2)[0][:, 1], count * 10000 / (np.pi * radius ** 2)


def clark_evans(nearest, area):
    """Clark and Evans (1954) index: about 1 for a random pattern, below 1 clustered, up to 2.15 regular."""
    return float(np.mean(nearest) * 2 * np.sqrt(len(nearest) / area))


def relative_score(points, values, neighbours=30):
    """
    How far each tree differs from the trees around it: robust z-score from the median and MAD of its neighbours.

    Comparing with neighbours, not with the whole block, cancels differences in light between flight lines.
    """
    values = np.asarray(values, float)
    known = np.nonzero(np.isfinite(values))[0]
    if len(known) < 10:
        raise ValueError(f"Only {len(known)} trees have a value: at least 10 are needed for a comparison.")
    points = np.asarray(points, float)[known]
    near = cKDTree(points).query(points, k=min(neighbours + 1, len(known)))[1][:, 1:]
    around = values[known][near]
    middle = np.median(around, axis=1)
    spread = 1.4826 * np.median(np.abs(around - middle[:, None]), axis=1)
    overall = 1.4826 * np.median(np.abs(values[known] - np.median(values[known])))
    out = np.full(len(values), np.nan)
    # Few neighbours can agree by chance, so the local spread never counts for less than half the overall one.
    out[known] = (values[known] - middle) / np.maximum(np.maximum(spread, 0.5 * overall), 1e-9)
    return out
