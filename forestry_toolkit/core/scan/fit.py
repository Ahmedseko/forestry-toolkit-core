"""Sub-pixel lines: fitted to the grey values of the sheet, not to the pixels of the skeleton."""
import numpy as np
from scipy import ndimage as ndi

from .graph import groups

PULL = 0.005  # weight of the old position: (0.1 px error of a fitted line / 1.5 px error of the skeleton) squared
CUT = 33      # samples across a stroke


def medians(values, group, count):
    """Median of the values in each group, NaN for an empty group."""
    size = np.bincount(group, minlength=count)
    if not len(values):
        return np.full(count, np.nan)
    ordered, first = values[np.lexsort((values, group))], np.cumsum(size) - size
    last = len(values) - 1
    below, above = (ordered[np.minimum(first + k, last)] for k in (np.maximum(size - 1, 0) // 2, size // 2))
    return np.where(size > 0, (below + above) / 2, np.nan)


def stations(p, q, margin, spacing=1.0):
    """Points along every segment p[i]-q[i], away from its ends: (xy, segment index, unit normals of the segments)."""
    along = q - p
    length = np.maximum(np.hypot(*along.T), 1e-9)
    along = along / length[:, None]
    margin = np.minimum(margin, length / 4)
    count = np.clip((length - 2 * margin) / spacing, 1, 500).astype(int) + 1
    piece = np.repeat(np.arange(len(p)), count)
    place = np.arange(len(piece)) - np.repeat(np.cumsum(count) - count, count)
    t = margin[piece] + (length - 2 * margin)[piece] * place / (count - 1)[piece]
    return p[piece] + t[:, None] * along[piece], piece, np.c_[-along[:, 1], along[:, 0]]


def strokes(dark, xy, normal, reach, level):
    """
    (offset, width) of the stroke nearest to each station, from the grey values on a cut across it, in pixels.

    The offset is the centre of gravity of the ink, the width is taken at half of its depth, so blur does not count.
    NaN where the cut shows no clear stroke: nothing drawn, or ink up to the end of the cut (a junction or a blot).
    """
    offset, width = np.full(len(xy), np.nan), np.full(len(xy), np.nan)
    cut, column = np.linspace(-1, 1, CUT), np.arange(CUT)
    for i in range(0, len(xy), 100000):
        s = slice(i, i + 100000)
        t = cut * reach[s, None]
        at = [xy[s, k, None] + t * normal[s, k, None] - 0.5 for k in (1, 0)]
        value = ndi.map_coordinates(dark, at, np.float32, order=1, mode="nearest") - level
        ink = value > 0
        middle = np.where(ink, np.abs(cut), 9).argmin(1)[:, None]
        left = np.where(~ink & (column < middle), column, -1).max(1)
        right = np.where(~ink & (column > middle), column, CUT).min(1)
        weight = np.where((column > left[:, None]) & (column < right[:, None]), value, 0)
        clear = ink.any(1) & (left >= 0) & (right < CUT)
        offset[s][clear] = ((weight * t).sum(1)[clear] / weight.sum(1)[clear])
        half = np.maximum(weight.max(1) - level, 0) / 2  # weight is the ink above `level`
        width[s][clear] = ((weight > half[:, None]).sum(1) * reach[s] * 2 / (CUT - 1))[clear]
    return offset, width


def measure(dark, widths, p, q, level, margin, spacing=1.0):
    """
    Cuts across the strokes under the segments p-q. widths: image of the local stroke width.

    Returns (segment index, distance from p, offset of the stroke centre, stroke width) per cut; see strokes().
    """
    xy, piece, normal = stations(p, q, margin, spacing)
    row, col = (np.clip(xy[:, k].astype(int), 0, widths.shape[1 - k] - 1) for k in (1, 0))
    local = np.nan_to_num(medians(widths[row, col].astype(float), piece, len(p)))
    offset, width = strokes(dark, xy, normal[piece], local[piece] + 3, level)
    return piece, np.hypot(*(xy - p[piece]).T), offset, width


def refine(graph, dark, widths, level, margin):
    """Fit a line to the stroke centres under every edge, and move each vertex to where the lines of its edges meet."""
    xy, a, b, ids = graph.vertices()
    count, along = len(a), xy[b] - xy[a]
    piece, t, offset, _ = measure(dark, widths, xy[a], xy[b], level, margin)
    seen = np.isfinite(offset)
    keep = seen
    for _ in range(4):  # least squares, each time without the cuts that lie off: junctions, text that touches the line
        n, st, sc, stt, stc = (np.bincount(piece[keep], v[keep], count)
                               for v in (np.ones(len(t)), t, offset, t * t, t * offset))
        spread = n * stt - st * st
        # A few lucky cuts are no evidence: then the edge stays where it is.
        good = (n >= np.maximum(3, 0.25 * np.bincount(piece, minlength=count))) & (spread > 1)
        slope = np.where(good, (n * stc - st * sc) / np.where(good, spread, 1), 0)
        base = np.where(good, (sc - slope * st) / np.maximum(n, 1), 0)
        away = np.abs(offset - base[piece] - slope[piece] * t)
        keep = seen & (away <= np.maximum(0.5, 2.5 * medians(away[keep], piece[keep], count))[piece])

    along = along / np.maximum(np.hypot(*along.T), 1e-9)[:, None]
    normal = np.c_[-along[:, 1], along[:, 0]]
    turned = normal - slope[:, None] * along
    turned /= np.maximum(np.hypot(*turned.T), 1e-9)[:, None]
    # Least squares position on all lines of a vertex, with a slight pull to where it was.
    end, (nx, ny) = np.r_[a, b], np.tile(turned, (2, 1)).T
    miss = ((np.tile(xy[a] + base[:, None] * normal, (2, 1)) - xy[end]) * np.c_[nx, ny]).sum(1)
    xx, yy = (PULL + np.bincount(end, v * v, len(xy)) for v in (nx, ny))
    both, bx, by = (np.bincount(end, v, len(xy)) for v in (nx * ny, nx * miss, ny * miss))
    det = xx * yy - both * both
    move = np.c_[(yy * bx - both * by) / det, (xx * by - both * bx) / det]
    # Nearly parallel lines meet far away: no vertex may jump past its neighbours.
    shortest = np.full(len(xy), np.inf)
    np.minimum.at(shortest, end, np.tile(np.hypot(*(xy[b] - xy[a]).T), 2))
    move[np.hypot(*move.T) > 2 + shortest / 2] = 0
    graph.place(ids, xy + move)


def stroke_ends(dark, xy, direction, reach, level):
    """Line ends moved outwards to where the ink stops: a skeleton stops about half a line width early."""
    t = np.arange(0, 1.0001, 0.02) * reach[:, None]
    at = [xy[:, k, None] + t * direction[:, k, None] - 0.5 for k in (1, 0)]
    paper = ndi.map_coordinates(dark, at, np.float32, order=1, mode="nearest") < level
    first = np.where(paper.any(1), paper.argmax(1), 0)  # ink all the way: the end lies in a blot, leave it
    return xy + t[np.arange(len(t)), first][:, None] * direction


def straighten(graph, limit):
    """
    Make edges that are nearly parallel or perpendicular to the main direction of their part of the drawing exactly so.

    limit: largest shift in pixels. In a frame turned to the main direction such an edge only asks that its two ends
    share one coordinate, so the least squares answer is the mean of all vertices that are tied together.
    """
    xy, a, b, ids = graph.vertices()
    part = groups(len(xy), a, b)
    d = xy[b] - xy[a]
    length, angle = np.hypot(*d.T), np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 90
    axis = np.zeros(part.max() + 1)
    for i in np.unique(part[a]):
        mine = part[a] == i
        votes = np.bincount(np.minimum(angle[mine], 89).astype(int), length[mine], 90)
        peak = np.argmax(votes + np.roll(votes, 1) + np.roll(votes, -1)) + 0.5
        # Only edges near the most common direction count, and long ones most: a leftover tick must not turn the axis.
        off = (angle[mine] - peak + 45) % 90 - 45
        weight = np.where(np.abs(off) < 3, length[mine] ** 2, 0)
        axis[i] = np.radians(peak + (off * weight).sum() / max(weight.sum(), 1e-9))
    cos, sin = np.cos(axis[part]), np.sin(axis[part])
    turned = np.c_[cos * xy[:, 0] + sin * xy[:, 1], cos * xy[:, 1] - sin * xy[:, 0]]
    d = turned[b] - turned[a]
    skew, run = np.abs(d).min(1), np.abs(d).max(1)
    near = (skew <= 2 * limit) & (skew <= 0.09 * run) & (run >= 10)  # 0.09: five degrees
    for k in (0, 1):
        tied = near & (np.abs(d[:, 1 - k]) >= np.abs(d[:, k]))  # runs along the other axis, so coordinate k is shared
        same = groups(len(xy), a[tied], b[tied])
        mean = (np.bincount(same, turned[:, k]) / np.bincount(same))[same]
        worst = np.zeros(same.max() + 1)
        np.maximum.at(worst, same, np.abs(mean - turned[:, k]))
        turned[:, k] = np.where(worst[same] <= limit, mean, turned[:, k])
    graph.place(ids, np.c_[cos * turned[:, 0] - sin * turned[:, 1], sin * turned[:, 0] + cos * turned[:, 1]])
