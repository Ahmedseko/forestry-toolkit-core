"""A scanned plan or map as lines and closed faces that share their borders exactly."""
import struct

import numpy as np
from osgeo import ogr
from scipy.spatial import cKDTree

from ..common import Feedback, Span
from ..quality import check_nodes, cross
from ..skeleton import thin
from .fit import PULL, measure, medians, refine, straighten, stroke_ends
from .graph import path_length, simplify, trace
from .ink import contrast, ink_mask, stroke_widths, thresholds

AXES = np.array([np.cos(np.radians(range(0, 180, 5))), np.sin(np.radians(range(0, 180, 5)))])


def _outwards(graph, name, node, width):
    """(position, unit direction) with which a chain arrives at a node. The very tip is often bent: look further in."""
    a, _, p = graph.chains[name]
    p = p if a == node else p[::-1]
    far = np.flatnonzero(np.hypot(*(p - p[0]).T) >= 3 * width)
    away = p[0] - p[far[0] if len(far) else -1]
    return p[0], away / max(np.hypot(*away), 1e-9)


def _free_ends(graph, width):
    """(nodes, positions, outward directions) of the loose line ends."""
    found = [(node, *_outwards(graph, names[0], node, width)) for node, names in graph.at.items() if len(names) == 1]
    nodes, xy, out = zip(*found) if found else ((), (), ())
    return list(nodes), np.array(xy, float).reshape(-1, 2), np.array(out, float).reshape(-1, 2)


def _move_end(graph, node, xy):
    a, _, points = graph.chains[graph.at[node][0]]
    points[0 if a == node else -1] = xy


def _close_gaps(graph, gap, width):
    """Join loose ends that continue each other across a break, like two dashes, or that meet in a missing corner."""
    nodes, xy, out = _free_ends(graph, width)
    if len(nodes) < 2:
        return
    i, j = cKDTree(xy).query_pairs(1.5 * gap, output_type="ndarray").T
    between = xy[j] - xy[i]
    distance = np.hypot(*between.T)
    ahead = np.minimum((between * out[i]).sum(1), -(between * out[j]).sum(1))
    aside = np.maximum(np.abs(cross(out[i], between)), np.abs(cross(out[j], between)))
    turn, facing = cross(out[i], out[j]), -(out[i] * out[j]).sum(1)
    on = (facing > 0.94) & (distance <= gap) & (aside <= width + 0.1 * distance) & (ahead > -width)  # 0.94: 20 degrees
    with np.errstate(divide="ignore", invalid="ignore"):
        first, second = cross(between, out[j]) / turn, cross(between, out[i]) / turn
    corner = ~on & (np.abs(turn) > 0.34) & (np.minimum(first, second) > -width) & (np.maximum(first, second) <= gap)
    cost = np.where(on, distance, np.abs(first) + np.abs(second))
    fits = np.flatnonzero(on | corner)
    used = set()
    for k in fits[np.argsort(cost[fits], kind="stable")]:
        a, b = nodes[i[k]], nodes[j[k]]
        if a in used or b in used:
            continue
        used.update((a, b))
        if corner[k]:
            for node in (a, b):
                _move_end(graph, node, xy[i[k]] + first[k] * out[i[k]])
            graph.merge(a, b)
        else:
            graph.add(a, b, np.array([xy[i[k]], xy[j[k]]]))
            graph.join(b)
        graph.join(a)


def _is_dash(graph, end, width, dead_end):
    """
    Is the short piece with this loose end a dash that begins at a crossing line, and no tick or hatching?

    A dash carries on a longer line beyond its junction. Ticks leave at an angle, or stick out on both sides.
    """
    name = graph.at[end][0]
    a, b, _ = graph.chains[name]
    junction = b if a == end else a
    way = _outwards(graph, name, junction, width)[1]
    for other in graph.at[junction]:
        c, d, points = graph.chains[other]
        if other != name and _outwards(graph, other, junction, width)[1] @ way < -0.94 and (
                path_length(points) > dead_end or min(graph.degree(c), graph.degree(d)) > 1):
            return True
    return False


def _close_tees(graph, gap, width, dead_end=None):
    """Run loose ends on until they hit a line. With dead_end only those of dashes, see _is_dash()."""
    nodes, xy, out = _free_ends(graph, width)
    if dead_end is not None:
        keep = [_is_dash(graph, node, width, dead_end) for node in nodes]
        nodes, xy, out = [n for n, k in zip(nodes, keep) if k], xy[keep], out[keep]
    names = list(graph.chains)
    if not nodes:
        return
    paths = [graph.chains[k][2] for k in names]
    start, end = np.concatenate([p[:-1] for p in paths]), np.concatenate([p[1:] for p in paths])
    owner = np.repeat(np.arange(len(names)), [len(p) - 1 for p in paths])
    segment = np.concatenate([np.arange(len(p) - 1) for p in paths])
    low, high = np.minimum(start, end), np.maximum(start, end)
    hits = {}
    for node, p, d in zip(nodes, xy, out):
        q = p + gap * d
        near = np.flatnonzero(((high >= np.minimum(p, q)) & (low <= np.maximum(p, q))).all(1))
        along = end[near] - start[near]
        turn = cross(d, along)
        clear = np.abs(turn) > 0.3 * np.hypot(*along.T)  # not nearly parallel; also leaves out the end's own segment
        near, along, turn = near[clear], along[clear], turn[clear]
        t, s = cross(start[near] - p, along) / turn, cross(start[near] - p, d) / turn
        good = np.flatnonzero((t >= 0) & (t <= gap) & (s >= 0) & (s <= 1))
        if len(good):
            k = good[np.argmin(t[good])]
            hits.setdefault(names[owner[near[k]]], []).append((segment[near[k]] + s[k], node, p, p + t[k] * d))
    for name, ends in hits.items():
        for where, node, p, at in sorted(ends, key=lambda e: -e[0]):  # far ones first, so the others stay in place
            a, b, points = graph.chains[name]
            to_a, to_b = (np.hypot(*(at - points[k])) for k in (0, -1))
            if min(to_a, to_b) <= width:
                target, at = (a, points[0]) if to_a <= to_b else (b, points[-1])
            else:
                target, name = graph.split(name, int(where), at)
            if target != node:
                graph.add(node, target, np.array([p, at]))


def _tidy(graph, tolerance, shortest):
    """Merge what is one line, and leave out the points it does not need."""
    for node in list(graph.at):
        graph.join(node)
    for name, (a, b, points) in list(graph.chains.items()):
        if a == b and graph.degree(a) == 2:  # let a closed line start at a corner
            away = np.hypot(*(points[:-1] - points[:-1].mean(0)).T)
            points = np.roll(points[:-1], -int(np.argmax(away)), axis=0)
            points = np.vstack([points, points[:1]])
        points = simplify(points, tolerance, shortest)
        if a == b and len(points) < 4:  # a loop that encloses nothing
            graph.remove(name)
        else:
            graph.chains[name][2] = points


def _drop_writing(graph, height):
    """
    Remove letters, numbers and words up to about `height`, at any angle.

    Writing has loose ends and lines close together: 0.26 x height apart on average in an H. A closed ring, an O or a
    small building, counts as a letter only beside a letter or a stroke of its own size.
    """
    letters, rings, strokes = [], [], []
    for names in graph.components():
        lines = [graph.chains[k][2] for k in names]
        points, total = np.concatenate(lines), sum(map(path_length, lines))
        sides = np.ptp(points @ AXES, axis=0).reshape(2, -1)
        short, long = np.sort(sides[:, sides.prod(0).argmin()])  # of the smallest box around it
        if len(names) == 1 and len(points) <= 3:
            strokes.append((names, points, short, long))  # a 1 or a 7, but also every dash of a dashed line
        elif short <= height and total > 1.5 * long and short * long < 0.26 * height * total:
            loose = any(graph.degree(node) == 1 for k in names for node in graph.chains[k][:2])
            (letters if loose else rings).append((names, points, short, long))
    known = letters + strokes
    while known and rings:
        tree = cKDTree(np.concatenate([k[1] for k in known]))
        owner = np.repeat(np.arange(len(known)), [len(k[1]) for k in known])
        found = []
        for ring in rings:
            _, points, _, size = ring
            near = {owner[i] for hits in tree.query_ball_point(points, size) for i in hits}
            if any(0.75 * size < side < 1.33 * size and (np.ptp(known[k][1], axis=0) > 0).any()
                   and (np.abs(known[k][1].mean(0) - points.mean(0)) > np.ptp(points, axis=0) / 2).any()
                   for k in near for side in known[k][2:]):
                found.append(ring)
        letters, known, rings = letters + found, found, [r for r in rings if not any(r is f for f in found)]
    for names, *_ in letters:
        for name in names:
            graph.remove(name)


def _drop_marks(graph, shortest, dash=np.inf):
    """
    Remove pieces of drawing whose lines add up to less than `shortest`: text, dots, dirt.

    A single stroke longer than `dash` with at most one corner stays, because it can be part of a dashed line.
    """
    for names in graph.components():
        total = sum(path_length(graph.chains[k][2]) for k in names)
        if total < shortest and (len(names) > 1 or len(graph.chains[names[0]][2]) > 3 or total < dash):
            for name in names:
                graph.remove(name)


def _planar(lines):
    """(lines cut at every crossing, polygons between them). Both come from the same points."""
    drawing = ogr.Geometry(ogr.wkbMultiLineString)
    for p in lines:
        wkb = struct.pack("<BII", 1, ogr.wkbLineString, len(p)) + np.ascontiguousarray(p, "<f8").tobytes()
        drawing.AddGeometry(ogr.CreateGeometryFromWkb(wkb))
    drawing = drawing.Union(drawing)
    parts = [drawing] if drawing.GetGeometryCount() == 0 else [drawing.GetGeometryRef(i)
                                                               for i in range(drawing.GetGeometryCount())]
    faces = drawing.Polygonize()
    polygons = [faces.GetGeometryRef(i) for i in range(faces.GetGeometryCount())] if faces else []
    return ([np.array(part.GetPoints())[:, :2] for part in parts if part.GetPointCount() > 1],
            [(polygon.GetArea(), bytes(polygon.ExportToWkb())) for polygon in polygons])


def _collapse(graph, smallest):
    """
    Turn compact loops smaller than `smallest` into the point where the lines around them meet.

    Such loops are circles that mark a corner, letters that touch a line, or ticks across a corner.
    """
    first = {frozenset(map(tuple, c[2][:2].tolist())): name for name, c in graph.chains.items()}
    for area, wkb in _planar([c[2] for c in graph.chains.values()])[1]:
        if area >= smallest:
            continue
        polygon = ogr.CreateGeometryFromWkb(wkb)  # must outlive its ring, or GDAL reads freed memory
        ring = np.array(polygon.GetGeometryRef(0).GetPoints())
        edges = map(frozenset, zip(map(tuple, ring[:-1].tolist()), map(tuple, ring[1:].tolist())))
        sides = {first.get(edge) for edge in edges} & set(graph.chains)
        if not sides or np.ptp(ring, axis=0).max() > 2 * smallest ** 0.5:
            continue
        for name in sides:
            node, other, _ = graph.remove(name)
            if node != other:
                graph.merge(node, other)
        # Least squares meeting point of the last segment of every line that arrives here, without the bends next to it.
        centre, ends = ring[:-1].mean(0), []
        for name in set(graph.at[node]):
            a, b, p = graph.chains[name]
            keep = np.hypot(*(p - centre).T) > smallest ** 0.5
            keep[[0, -1]] = True
            p = graph.chains[name][2] = p[keep]
            ends += [(p, k) for k, at in ((0, a), (-1, b)) if at == node]
        matrix, right = PULL * np.eye(2), np.zeros(2)
        for p, k in ends:
            along = p[k] - p[1 if k == 0 else -2]
            normal = np.array([-along[1], along[0]]) / max(np.hypot(*along), 1e-9)
            matrix += np.outer(normal, normal)
            right += normal * (normal @ (p[k] - centre))
        move = np.linalg.solve(matrix, right)
        for p, k in ends:
            p[k] = centre + (move if np.hypot(*move) <= 2 * smallest ** 0.5 else 0)


def vectorize(raster, band=None, threshold=None, gap=None, dead_end=None, mark=None, smallest=None, straight=0.0,
              feedback=Feedback()):
    """
    Lines and closed faces of a scanned drawing, in pixel coordinates (x = column, y = row, from the top left corner).

    All lengths are in pixels; None takes a multiple of the line width measured on the sheet.
      gap       breaks up to this long are closed
      dead_end  loose ends at a junction shorter than this are removed (ticks, hatching)
      mark      isolated drawing with less line than this is removed (text, dirt)
      smallest  closed loops smaller than this many square pixels become a point (corner circles)
      straight  largest shift to make edges exactly parallel or perpendicular, 0 = off
    Returns a dictionary: lines [(points, width, offset, inked share)], faces [(area, wkb)], issues, settings, quality.
    """
    dark = contrast(raster, band, Span(feedback, 0, 50))
    low, high = thresholds(dark, threshold)
    mask = ink_mask(dark, low, high)
    feedback.setProgress(60)
    skeleton, widths = thin(mask, feedback), stroke_widths(mask)
    del mask
    feedback.setProgress(70)
    result = {"lines": [], "faces": [], "issues": [], "quality": {},
              "settings": {"width": 0.0, "gap": gap, "dead_end": dead_end, "mark": mark, "smallest": smallest}}
    graph = trace(skeleton)
    if not graph.chains:
        return result

    # First pass: a rough graph of everything, to learn the line width and the direction of the loose ends.
    rough = float(np.median(widths[skeleton]))
    graph.shorten(lambda p: widths[int(p[1]), int(p[0])])
    graph.prune(lambda p: widths[int(p[1]), int(p[0])])  # spurs that thinning leaves at corners and rough edges
    _tidy(graph, 1 + 0.1 * rough, 2 * rough)
    refine(graph, dark, widths, low, rough / 2 + 1)
    xy, a, b, _ = graph.vertices()
    width = max(float(np.nanmedian(np.r_[measure(dark, widths, xy[a], xy[b], low, rough / 2 + 1)[3], rough])), 1.0)
    gap, dead_end, mark = (k * width if v is None else v for v, k in ((gap, 6), (dead_end, 8), (mark, 30)))
    smallest = (5 * width) ** 2 if smallest is None else smallest
    result["settings"] = {"width": width, "gap": gap, "dead_end": dead_end, "mark": mark, "smallest": smallest}
    feedback.setProgress(80)

    # Topology: what belongs together, what can go.
    _drop_writing(graph, mark / 2)
    _drop_marks(graph, mark, 2 * width)
    nodes, xy, out = _free_ends(graph, width)
    if nodes:
        for node, end in zip(nodes, stroke_ends(dark, xy, out, np.full(len(xy), 2 * width), low)):
            _move_end(graph, node, end)
    _close_gaps(graph, gap, width)
    _close_tees(graph, gap, width, dead_end)
    graph.prune(lambda p: dead_end)
    _drop_marks(graph, mark)
    _close_tees(graph, gap, width)
    _tidy(graph, 0.5 + 0.05 * width, 2 * width)
    _collapse(graph, smallest)
    _tidy(graph, 0.5 + 0.05 * width, 2 * width)
    if not graph.chains:
        return result

    # Second pass: whole edges, dashed ones too, give a better fit than their pieces.
    refine(graph, dark, widths, low, width / 2 + 1)
    if straight:
        straighten(graph, straight)
    feedback.setProgress(90)
    lines, result["faces"] = _planar([points for _, _, points in graph.chains.values()])
    size = [len(p) - 1 for p in lines]
    piece, _, offset, wide = measure(dark, widths, np.concatenate([p[:-1] for p in lines]),
                                     np.concatenate([p[1:] for p in lines]), low, 1.0, 2.0)
    line = np.repeat(np.arange(len(lines)), size)[piece]
    seen = np.isfinite(offset)
    away = np.abs(offset[seen])
    shift, wide = (medians(v, line[seen], len(lines)) for v in (away, wide[seen]))
    inked = np.bincount(line[seen], minlength=len(lines)) / np.bincount(line, minlength=len(lines))
    result["lines"] = list(zip(lines, wide, shift, inked))
    result["issues"] = [issue for issue in check_nodes(lines, range(len(lines)), [False] * len(lines), gap)
                        if issue[0] in ("open end", "near miss")]
    result["issues"] += [("off the ink", *lines[i][len(lines[i]) // 2], i, None, None) for i in range(len(lines))
                         if inked[i] < 0.4 or shift[i] > 1 + width / 4]
    if len(away):
        result["quality"] = {"mean_offset": float(away.mean()), "p95_offset": float(np.percentile(away, 95)),
                             "inked": float(seen.mean())}
    return result
