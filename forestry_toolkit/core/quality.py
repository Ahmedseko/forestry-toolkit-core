"""Checks on geometry and attributes: slivers, far-away features, loose ends and lines that do not meet."""
import math

import numpy as np

TOUCH = 1e-6  # metres; closer than this counts as touching, it is rounding


def thinness(area, perimeter):
    """Isoperimetric quotient 4 pi A / P2: 1 for a circle, 0.785 for a square, towards 0 the thinner the shape."""
    return 4 * math.pi * area / perimeter ** 2 if perimeter > 0 else 0.0


def slivers(areas, perimeters, small=0.1, thin=0.5):
    """
    Which polygon parts are fragments, judged by the median part of the same layer.

    small: flag parts below this share of the median area; thin: flag parts below this share of the median thinness.
    Two signals, because a long thin sliver can have an ordinary area. Returns (is_small, is_thin, limits).
    """
    areas = np.asarray(areas, float)
    quotient = np.array([thinness(a, p) for a, p in zip(areas, perimeters)])
    limits = {"median_area": float(np.median(areas)), "median_thinness": float(np.median(quotient))}
    limits["area"], limits["thinness"] = small * limits["median_area"], thin * limits["median_thinness"]
    return areas < limits["area"], quotient < limits["thinness"], limits


def far_away(xy):
    """
    Positions far outside the rest: beyond the far-out fence of Tukey (1977), Q3 + 3 (Q3 - Q1), of the distance to the
    median centre. Quartiles do not move when up to a quarter of the positions is wrong.

    Returns (is_far, distance, fence).
    """
    xy = np.asarray(xy, float).reshape(-1, 2)
    if len(xy) < 5:  # no meaningful quartiles
        return np.zeros(len(xy), bool), np.zeros(len(xy)), float("inf")
    distance = np.hypot(*(xy - np.median(xy, axis=0)).T)
    lower, upper = np.percentile(distance, (25, 75))
    fence = float(upper + 3 * (upper - lower))
    return distance > max(fence, TOUCH), distance, fence


def close_pairs(a, b, reach):
    """
    Index pairs (i < j) of segments a[i]-b[i] whose bounding boxes come within `reach` of each other.

    Segments are cut into pieces no longer than a grid cell, so a few very long ones do not fill the whole grid.
    """
    length = np.hypot(*(b - a).T)
    cell = max(float(length.mean()), 2 * reach, 1e-9)
    count = np.maximum(np.ceil(length / cell), 1).astype(int)
    owner = np.repeat(np.arange(len(a)), count)
    place = np.arange(len(owner)) - np.repeat(np.cumsum(count) - count, count)
    along = (b - a)[owner] / count[owner, None]
    p = a[owner] + place[:, None] * along
    q = p + along
    origin = np.minimum(a, b).min(0) - reach
    low = np.floor((np.minimum(p, q) - reach - origin) / cell).astype(np.int64)
    high = np.floor((np.maximum(p, q) + reach - origin) / cell).astype(np.int64)
    rows = int(high[:, 1].max()) + 1
    cells, segments = [], []
    for i in range(int((high - low)[:, 0].max()) + 1):
        for j in range(int((high - low)[:, 1].max()) + 1):
            here = (low[:, 0] + i <= high[:, 0]) & (low[:, 1] + j <= high[:, 1])
            cells.append((low[here, 0] + i) * rows + low[here, 1] + j)
            segments.append(owner[here])
    cells, segments = np.concatenate(cells), np.concatenate(segments)
    order = np.lexsort((segments, cells))
    cells, segments = cells[order], segments[order]
    found, at, shift = [np.zeros(0, np.int64)], np.arange(len(cells)), 0
    while len(at):
        shift += 1
        at = at[at + shift < len(cells)]
        at = at[cells[at + shift] == cells[at]]
        i, j = segments[at], segments[at + shift]
        found.append(np.unique(i[i != j].astype(np.int64) * len(a) + j[i != j]))
    i, j = np.divmod(np.unique(np.concatenate(found)), len(a))
    low, high = np.minimum(a, b) - reach / 2, np.maximum(a, b) + reach / 2
    near = ((low[i] <= high[j]) & (low[j] <= high[i])).all(1)
    return i[near], j[near]


def cross(u, v):
    return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]


def check_nodes(lines, owners, closed, tolerance):
    """
    Where lines or polygon borders do not meet as they should.

    lines: list of (n, 2) arrays in metres; owners: feature of each line; closed: True for polygon rings.
    Returns a list of (kind, x, y, owner, other owner or None, distance in metres):
      open end          a line end that touches nothing
      near miss         a line end that stops short of, or runs past, another line by less than the tolerance
      unsnapped vertex  another vertex that lies close to a neighbour but not on it
      missing vertex    a vertex lies on another line that has no vertex there
      crossing          two lines cross where neither has a vertex
    """
    lines = [np.asarray(p, float) for p in lines]
    keep = [i for i, p in enumerate(lines) if len(p) > 1]
    if not keep:
        return []
    size = np.array([len(lines[i]) for i in keep])
    points = np.concatenate([lines[i] for i in keep])
    line = np.repeat(np.arange(len(keep)), size)
    first = np.ones(len(points), bool)
    first[np.cumsum(size) - 1] = False
    a, b = np.flatnonzero(first), np.flatnonzero(first) + 1
    real = (points[a] != points[b]).any(1)  # repeated vertices are no segments
    a, b = a[real], b[real]
    if not len(a):
        return []
    _, vertex = np.unique(points, axis=0, return_inverse=True)
    vertex = vertex.ravel()
    degree = np.bincount(np.r_[vertex[a], vertex[b]], minlength=vertex.max() + 1)
    ring = np.array([bool(closed[i]) for i in keep])
    tip = np.zeros(len(points), bool)
    tip[np.r_[np.cumsum(size) - 1, np.cumsum(size) - size]] = True
    end = np.zeros(len(degree), bool)
    end[vertex[tip & ~ring[line]]] = True
    end &= degree == 1
    owner = np.array([owners[i] for i in keep], dtype=object)

    i, j = close_pairs(points[a], points[b], tolerance)
    # Every end point of one segment of a pair against the other segment.
    p = np.r_[a[i], b[i], a[j], b[j]]
    s = np.r_[j, j, i, i]
    p, s = (v[(vertex[p] != vertex[a[s]]) & (vertex[p] != vertex[b[s]])] for v in (p, s))
    along = points[b[s]] - points[a[s]]
    t = np.clip(((points[p] - points[a[s]]) * along).sum(1) / (along ** 2).sum(1), 0, 1)
    foot = points[a[s]] + t[:, None] * along
    gap = np.hypot(*(points[p] - foot).T)
    # Within one line only an end that comes back to the line counts, not a vertex next to a short segment.
    walked = np.r_[0, np.cumsum(np.hypot(*np.diff(points, axis=0).T))]
    apart = np.abs(walked[p] - walked[a[s]] - t * np.hypot(*along.T))
    other = (line[p] != line[a[s]]) | (end[vertex[p]] & (apart > 3 * tolerance))
    near = other & (gap <= tolerance)
    p, s, t, gap = p[near], s[near], t[near], gap[near]
    order = np.lexsort((gap, vertex[p]))
    p, s, t, gap = p[order], s[order], t[order], gap[order]

    out, reported = [], set()
    touching = np.zeros(len(degree), bool)
    _, nearest = np.unique(vertex[p], return_index=True)
    for k in nearest.tolist():
        v = vertex[p[k]]
        name, neighbour = owner[line[p[k]]], owner[line[a[s[k]]]]
        x, y = points[p[k]]
        touching[v] = True
        if gap[k] <= TOUCH:
            # Vertices that differ by rounding only are the same vertex.
            if min(np.hypot(*(points[p[k]] - points[c[s[k]]])) for c in (a, b)) > TOUCH:
                out.append(("missing vertex", x, y, name, neighbour, 0.0))
            continue
        if t[k] in (0, 1):  # two vertices that miss each other are one problem, not two
            u = vertex[a[s[k]] if t[k] == 0 else b[s[k]]]
            if (u, v) in reported:
                continue
            reported.add((v, u))
        out.append(("near miss" if end[v] else "unsnapped vertex", x, y, name, neighbour, gap[k]))
    loose = tip & end[vertex] & ~touching[vertex]
    out += [("open end", *points[k], owner[line[k]], None, None) for k in np.flatnonzero(loose)]

    free = (vertex[a[i]] != vertex[a[j]]) & (vertex[a[i]] != vertex[b[j]]) & (vertex[b[i]] != vertex[a[j]]) \
        & (vertex[b[i]] != vertex[b[j]])
    i, j = i[free], j[free]
    d, e, w = points[b[i]] - points[a[i]], points[b[j]] - points[a[j]], points[a[j]] - points[a[i]]
    turn = cross(d, e)
    with np.errstate(divide="ignore", invalid="ignore"):
        t, u = cross(w, e) / turn, cross(w, d) / turn
    inside = (t > 0) & (t < 1) & (u > 0) & (u < 1)
    i, j, t = i[inside], j[inside], t[inside]
    at = points[a[i]] + t[:, None] * (points[b[i]] - points[a[i]])
    # A crossing right next to an end is the near miss reported above.
    clear = np.min([np.hypot(*(points[k] - at).T) for k in (a[i], b[i], a[j], b[j])], axis=0) > tolerance
    out += [("crossing", *at[k], owner[line[a[i[k]]]], owner[line[a[j[k]]]], None) for k in np.flatnonzero(clear)]
    return out
