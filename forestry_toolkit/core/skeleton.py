"""From cells to lines: thinning, centre lines as a clean network, and smoothing of lines and outlines."""
from collections import defaultdict

import numpy as np
from scipy import ndimage

from .common import Cancelled, Feedback

_RING = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))  # clockwise from north
# The skeleton of a square road end runs 1.41 half-widths into each corner. Side roads have to run farther than that.
CORNER = 1.5


def _guo_hall():
    """For each of the 256 neighbourhoods: may the centre cell go in the first and in the second half-pass?"""
    n, ne, e, se, s, sw, w, nw = ((np.arange(256) >> k & 1).astype(bool) for k in range(8))
    crossings = np.sum([~n & (ne | e), ~e & (se | s), ~s & (sw | w), ~w & (nw | n)], axis=0)
    around = np.minimum(np.sum([nw | n, ne | e, se | s, sw | w], axis=0),
                        np.sum([n | ne, e | se, s | sw, w | nw], axis=0))
    border = (crossings == 1) & (around >= 2) & (around <= 3)
    return border & ~((s | sw | ~nw) & w), border & ~((n | ne | ~se) & e)


def thin(mask, feedback=Feedback()):
    """
    One-cell-wide, 8-connected skeleton of a mask that keeps its connections and holes: Guo and Hall (1989), "Parallel
    thinning with two-subiteration algorithms", Communications of the ACM 32(3).

    Only cells whose neighbourhood changed are looked at again, so the time depends on the area of the mask and not on
    the number of passes times the size of the image.
    """
    rules = _guo_hall()
    grid = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), np.uint8)
    grid[1:-1, 1:-1] = mask
    cells = grid.ravel()  # a view. 1: part of the mask, 3: also waiting for the next half-pass
    moves = [r * grid.shape[1] + c for r, c in _RING]
    front = np.flatnonzero(grid.astype(bool) & ~ndimage.binary_erosion(grid, np.ones((3, 3))))
    while len(front):
        if feedback.isCanceled():
            raise Cancelled()
        waiting = []
        for rule in rules:
            front = np.concatenate([front[cells[front] == 1], *waiting])
            code = np.zeros(len(front), np.uint8)
            for bit, move in enumerate(moves):
                code |= (cells[front + move] & 1) << bit
            gone = front[rule[code]]
            cells[gone] = 0
            for move in moves:
                near = gone + move
                near = near[cells[near] == 1]
                cells[near] = 3
                waiting.append(near)
        front = np.concatenate(waiting)
        front = front[cells[front] > 0]
        cells[front] = 1
    return grid[1:-1, 1:-1].astype(bool)


def trace(skeleton):
    """
    Split a skeleton at its ends and junctions: list of (n, 2) row, column arrays, one per branch.

    Diagonal neighbours count as linked only when no cell links them at a right angle. Without that rule every step in
    a slanting line looks like a junction.
    """
    grid = np.pad(skeleton, 1)
    row, col = np.nonzero(grid)
    flat, start, end = row * grid.shape[1] + col, [], []
    for down, right in ((0, 1), (1, 0), (1, 1), (1, -1)):
        linked = grid[row + down, col + right]
        if down and right:
            linked = linked & ~grid[row + down, col] & ~grid[row, col + right]
        start.append(np.flatnonzero(linked))
        end.append(np.searchsorted(flat, flat[linked] + down * grid.shape[1] + right))
    start, end = np.concatenate(start), np.concatenate(end)
    both = np.concatenate([start, end])
    degree = np.bincount(both, minlength=len(row))
    # The neighbours of cell i are other[first[i]:first[i + 1]]. Lists, because the walk reads them one by one.
    other = np.concatenate([end, start])[np.argsort(both, kind="stable")].tolist()
    first = np.concatenate([[0], np.cumsum(degree)]).tolist()
    passing = (degree == 2).tolist()
    left, walked, branches = set(np.flatnonzero(degree == 2).tolist()), set(), []

    def walk(cell, following):
        path = [cell, following]
        while passing[following] and following != path[0]:
            a, b = other[first[following]:first[following + 1]]
            cell, following = following, b if a == cell else a
            path.append(following)
        walked.add((path[-1], path[-2]))
        left.difference_update(path)
        branches.append(np.column_stack([row[path], col[path]]) - 1)

    for cell in np.flatnonzero(degree != 2).tolist():
        for following in other[first[cell]:first[cell + 1]]:
            if (cell, following) not in walked:
                walk(cell, following)
    while left:  # rings without a junction
        cell = left.pop()
        walk(cell, other[first[cell]])
    return branches


def _length(path):
    return float(np.hypot(*np.diff(path, axis=0).T).sum())


def _join(lines):
    """One line of two that meet at a node where no third line ends."""
    at = defaultdict(list)
    for i, (a, b, _) in enumerate(lines):
        at[a].append(i)
        at[b].append(i)
    for node, pair in at.items():
        if len(pair) == 2 and pair[0] != pair[1]:
            (a, b, path), (c, d, more) = lines[pair[0]], lines[pair[1]]
            if a == node:
                a, path = b, path[::-1]
            if d == node:
                d, more = c, more[::-1]
            lines[pair[0]], lines[pair[1]] = (a, d, np.vstack([path, more[1:]])), None
            at[d][at[d].index(pair[1])] = pair[0]
    return [line for line in lines if line]


def _bend(path, target):
    """Path that starts at target instead. The part near the old start is skipped, or the line would get a hook."""
    distance = np.hypot(*(path - target).T)
    far = distance > 2 * distance[0]
    far[-1] = True
    return np.vstack([target, path[np.argmax(far):]])


def _merge(lines, bridges, place, half):
    """Replace each bridge (index into lines) by one junction halfway, shortest first."""
    moved = {}
    for i in sorted(bridges, key=lambda i: _length(lines[i][2])):
        a, b, _ = lines[i]
        if a not in moved and b not in moved:  # a neighbour that changed length waits for the next round
            moved[a] = moved[b] = len(place)
            place.append((place[a] + place[b]) / 2)
            half.append(max(half[a], half[b]))
            lines[i] = None
    out = []
    for a, b, path in filter(None, lines):
        if a in moved:
            a, path = moved[a], _bend(path, place[moved[a]])
        if b in moved:
            b, path = moved[b], _bend(path[::-1], place[moved[b]])[::-1]
        out.append((a, b, path))
    return out


def centre_lines(mask, minimum, cell=(1.0, 1.0), feedback=Feedback()):
    """
    Centre lines of a mask as a network: (n, 2) arrays of row and column, one per line between ends and junctions.

    cell is the height and width of a cell in metres. Side branches that stick out of the mask less than `minimum`
    metres go, and so do loose pieces that short and holes smaller than its square. Junctions so near that they lie
    inside the same width of road become one, and lines that then continue each other are joined.
    """
    from scipy.spatial import cKDTree
    cell = np.array(cell, float)
    holes, _ = ndimage.label(~mask)
    fill = np.bincount(holes.ravel()) * cell.prod() < minimum ** 2
    fill[0] = False
    mask = mask | fill[holes]
    branches = trace(thin(mask, feedback))
    outside = np.argwhere(ndimage.binary_dilation(mask) & ~mask)
    if not branches or not len(outside):
        return []
    nodes, ends = np.unique(np.vstack([b[[0, -1]] for b in branches]), axis=0, return_inverse=True)
    place = list(nodes * cell)
    half = cKDTree(outside * cell).query(nodes * cell)[0].tolist()  # half the width of the mask at each node
    lines = [(a, b, path * cell) for (a, b), path in zip(ends.reshape(-1, 2).tolist(), branches)]
    before = None
    while len(lines) != before:
        if feedback.isCanceled():
            raise Cancelled()
        before = len(lines)
        degree = np.bincount([node for line in lines for node in line[:2]], minlength=len(place))
        kept, bridges = [], []
        for a, b, path in lines:
            length, corner, fewest = _length(path), CORNER * max(half[a], half[b]), min(degree[a], degree[b])
            if a == b and length < 2 * corner or fewest == 1 and length < corner + minimum:
                continue
            if a != b and fewest > 2 and length < corner:
                bridges.append(len(kept))
            kept.append((a, b, path))
        lines = _join(_merge(kept, bridges, place, half))
    return [path / cell for _, _, path in lines]


def smooth(xy, spacing, sigma):
    """
    A line, or a closed ring when the ends meet, redrawn the way a person would trace it.

    Points every `spacing` map units move to a quadratic fit of their neighbours along the line, weighted by a Gaussian
    of `sigma` map units; the ends of an open line stay put. This is the idea of PAEK (Bodansky, Gribov and Pilouk
    2002). A plain average or corner cutting shrinks what it smooths: corner cutting lost up to 14 % of the area of
    rectangles, this under 4 % of a disc of 6 cells radius and nothing measurable from 20 cells on.
    """
    xy = np.asarray(xy, float)
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))])
    share = np.linspace(0, 1, max(9, int(along[-1] / spacing) + 1))
    chord = xy[0] + share[:, None] * (xy[-1] - xy[0])
    offset = np.column_stack([np.interp(share * along[-1], along, v) for v in xy.T]) - chord
    # An open line is mirrored through its ends, which makes it a ring that crosses the chord at both of them.
    closed = (xy[0] == xy[-1]).all()
    ring = offset[:-1] if closed else np.vstack([offset[:-1], -offset[:0:-1]])
    width = sigma * (len(share) - 1) / along[-1]
    # truncate=6: the default cuts the second derivative kernel so early that it no longer sums to zero.
    mean, curve = (ndimage.gaussian_filter1d(ring, width, axis=0, order=k, mode="wrap", truncate=6) for k in (0, 2))
    ring = mean - width ** 2 / 2 * curve
    return chord + (np.vstack([ring, ring[:1]]) if closed else ring[:len(share)])
