"""
Flight planning for mapping drones: what the camera sees, survey lines, their order, and parts that fit one battery.

Points are metres in a projected CRS. Directions are compass bearings, degrees clockwise from north. No QGIS import.
"""
import math
from collections import namedtuple
from functools import lru_cache

import numpy as np

from .common import Feedback, step

# Sensor size in use and focal length in mm, image size in pixels, shortest time between two photos in seconds.
# Image size, field of view and photo interval come from the specification pages of dji.com, the focal length from the
# EXIF data of the camera. tests/test_drone.py checks every preset against the field of view that DJI states.
Camera = namedtuple("Camera", "name width height focal columns rows interval")
CAMERAS = (
    Camera("DJI Mavic 3 Enterprise, Mavic 3M (RGB), Matrice 4E", 17.42, 13.05, 12.29, 5280, 3956, 0.7),
    Camera("DJI Mavic 3, Mavic 3 Classic", 17.42, 13.05, 12.29, 5280, 3956, 2.0),
    Camera("DJI Mavic 3M (multispectral)", 5.184, 3.888, 4.38, 2592, 1944, 2.0),
    Camera("DJI Phantom 4 Pro, Phantom 4 RTK", 13.2, 8.8, 8.8, 5472, 3648, 2.5),
    Camera("DJI Air 2S", 13.13, 8.76, 8.38, 5472, 3648, 2.0),
    Camera("DJI Mavic 2 Pro", 13.2, 8.8, 10.26, 5472, 3648, 2.0),
    Camera("DJI Air 3, Mini 4 Pro (12 MP)", 9.68, 7.26, 6.72, 4032, 3024, 2.0),
    Camera("DJI Mini 2", 6.3, 4.72, 4.49, 4000, 3000, 2.0),
    Camera("DJI Zenmuse P1 (35 mm lens)", 35.9, 24.0, 35.0, 8192, 5460, 0.7),
)

TURN = 5.0  # seconds lost at each end of a line for braking, turning and speeding up; an estimate for DJI drones
CLIMB = 4.0  # m/s, a cautious mean of climbing and landing speed
SHORTEST_LEG = 3.0  # m, DJI skips a waypoint that is closer than 2 m to the one before
LONGEST_LEG = 1900.0  # m, Litchi refuses legs of 2 km and more
SLIVER = 0.05  # share of the line spacing that is not worth another line, because the photos overlap by more than that


def footprint(camera, height):
    """Ground in metres that one vertical photo covers: across the flight line (long image side) and along it."""
    return height * camera.width / camera.focal, height * camera.height / camera.focal


def resolution(camera, height):
    """Ground size of a pixel in cm: height x sensor width / (focal length x image width)."""
    return 100 * height * camera.width / (camera.focal * camera.columns)


def _to_lines(x, y, bearing):
    """Distance along and across flight lines with this bearing."""
    a = math.radians(bearing)
    return x * math.sin(a) + y * math.cos(a), x * math.cos(a) - y * math.sin(a)


def _strip(s1, t1, s2, t2, low, high):
    """
    Where the area touches the strip between two distances across, as sorted (start, end) pairs along the line.

    s and t are the coordinates of the edges along and across the line. The strip is cut at every corner of the area.
    Between two cuts the edges are straight, so the reach of each piece is found at the cuts themselves.
    """
    near = (np.minimum(t1, t2) < high) & (np.maximum(t1, t2) > low)
    s1, t1, s2, t2 = s1[near], t1[near], s2[near], t2[near]
    cuts = np.unique(np.clip(np.concatenate([[low, high], t1, t2]), low, high))
    reach = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        hit = (t1 <= (a + b) / 2) != (t2 <= (a + b) / 2)
        slope = (s2[hit] - s1[hit]) / (t2[hit] - t1[hit])
        at_a, at_b = s1[hit] + (a - t1[hit]) * slope, s1[hit] + (b - t1[hit]) * slope
        order = np.argsort(at_a + at_b)
        reach += zip(np.minimum(at_a, at_b)[order][::2], np.maximum(at_a, at_b)[order][1::2])
    merged = []
    for start, end in sorted(reach):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def survey_lines(rings, spacing, bearing):
    """
    Parallel flight lines over an area, as (2, 2) arrays of start and end point.

    rings holds every outer and inner ring of the area as a closed (n, 2) array; a place is inside the area when it lies
    in an odd number of them. The lines are centred on the area. Each one is as long as the area is anywhere in its
    strip, not only under the line itself: otherwise slanted edges would lose their corners.
    """
    start, end = np.concatenate([r[:-1] for r in rings]), np.concatenate([r[1:] for r in rings])
    s1, t1 = _to_lines(start[:, 0], start[:, 1], bearing)
    s2, t2 = _to_lines(end[:, 0], end[:, 1], bearing)
    low, high = t1.min(), t1.max()
    count = _strips(high - low, spacing)
    a, half_strip, lines = math.radians(bearing), spacing * (1 - SLIVER) / 2, []
    for i in range(count):
        across = (low + high) / 2 + (i - (count - 1) / 2) * spacing
        for s in _strip(s1, t1, s2, t2, across - half_strip, across + half_strip):
            middle, half = (s[0] + s[1]) / 2, max((s[1] - s[0]) / 2, 0.5)
            along = np.array([middle - half, middle + half])
            lines.append(np.column_stack([along * math.sin(a) + across * math.cos(a),
                                          along * math.cos(a) - across * math.sin(a)]))
    return lines


def _strips(width, spacing):
    return max(1, math.ceil(width / spacing - SLIVER))


def best_direction(rings, spacing, feedback=Feedback()):
    """
    Bearing (0-180) that needs the fewest flight lines, and among those the shortest.

    Tries every full degree and every side of the convex hull: a shape is narrowest along one of those sides.
    """
    from scipy.spatial import ConvexHull
    points = np.concatenate(rings)
    points = points - points[0]  # Qhull loses precision at a UTM northing of millions
    hull = points[ConvexHull(points).vertices]
    side = np.roll(hull, -1, axis=0) - hull
    bearings = np.unique(np.concatenate([np.arange(180.0),
                                         np.round(np.degrees(np.arctan2(side[:, 0], side[:, 1])) % 180, 2) % 180]))
    strips = [_strips(np.ptp(_to_lines(hull[:, 0], hull[:, 1], b)[1]), spacing) for b in bearings]
    best = (math.inf,)
    for i, (count, bearing) in enumerate(sorted(zip(strips, bearings))):
        if count > best[0]:
            break  # gaps can only add lines, never remove them
        step(feedback, i, len(bearings))
        lines = survey_lines(rings, spacing, bearing)
        best = min(best, (len(lines), sum(math.dist(*line) for line in lines), float(bearing)))
    return best[2]


def inside(points, rings):
    """True for each (n, 2) point that lies in the area (in an odd number of its rings)."""
    x, y = points[:, :1], points[:, 1:]
    x1, y1 = np.concatenate([r[:-1] for r in rings]).T
    x2, y2 = np.concatenate([r[1:] for r in rings]).T
    with np.errstate(divide="ignore", invalid="ignore"):
        crossed = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return crossed.sum(axis=1) % 2 == 1


def outside_length(a, b, rings, every):
    """Metres of the straight leg from a to b outside the area, checked at points up to `every` metres apart."""
    length = math.dist(a, b)
    count = max(1, math.ceil(length / every))
    at = (np.arange(count)[:, None] + 0.5) / count
    return length * float(np.mean(~inside(a + at * (b - a), rings)))


def order_lines(lines, start=None, end=None, rings=None, spacing=0.0):
    """
    The lines in flying order, each one turned the right way round, with little flying in between.

    From both ends of every line (above 60 lines only the outer ones) a tour is made that always goes on to the best of
    the six nearest ends that are left; the shortest tour wins. Metres outside rings, the area with some room around it,
    count double. start and end are where the drone comes from and goes to.
    """
    n = len(lines)
    ends = np.array([line[0] for line in lines] + [line[-1] for line in lines])  # end k belongs to line k % n

    @lru_cache(maxsize=None)
    def leg(j, k):
        return math.dist(ends[j], ends[k]) + (outside_length(ends[j], ends[k], rings, spacing) if rings else 0.0)

    def tour(k):
        order, left, cost = [], np.ones(2 * n, bool), 0.0 if start is None else math.dist(start, ends[k])
        while True:
            order.append(lines[k] if k < n else lines[k - n][::-1])
            here = (k + n) % (2 * n)
            left[[k, here]] = False
            rest = np.flatnonzero(left)
            if not len(rest):
                return cost + (0.0 if end is None else math.dist(ends[here], end)), order
            near = rest[np.argsort(np.hypot(*(ends[rest] - ends[here]).T), kind="stable")[:6]]
            k = min(near.tolist(), key=lambda other: leg(here, other))
            cost += leg(here, k)

    outer = range(n) if n <= 60 else (0, 1, n - 2, n - 1)
    return min((tour(k) for i in outer for k in (i, i + n)), key=lambda found: found[0])[1]


def distances(line):
    """Distance of each vertex from the start of the line."""
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))])


def stretch(line, unit):
    """Lengthen a line at both ends to a whole number of units, so that photos sit on its first and last point."""
    length = distances(line)[-1]
    extra = (max(1, math.ceil(length / unit - 0.01)) * unit - length) / 2
    before, after = line[0] - line[1], line[-1] - line[-2]
    line = line.copy()
    line[0] += before / math.hypot(*before) * extra
    line[-1] += after / math.hypot(*after) * extra
    return line


def split(lines, unit, speed, budget=None, climb=0.0, start=None):
    """
    Cut the ordered lines into parts that each fit one battery. Returns a list of (lines, seconds).

    Lines are only cut a whole number of units from their start, so no photo is lost, and the next part begins where the
    last one stopped. The time counts flying, TURN at both ends of a line, climb (seconds up and down) and, when the
    start point is known, the way out and back for every part. budget is in seconds.
    """
    def home(points):
        return 0.0 if start is None else np.hypot(*(np.atleast_2d(points) - start).T) / speed

    parts, part, here, used = [], [], None, climb
    for line in lines:
        along = distances(line)
        total, done = round(along[-1] / unit), 0
        while done < total:
            at = np.arange(done, total + 1) * unit
            points = np.column_stack([np.interp(at, along, line[:, 0]), np.interp(at, along, line[:, 1])])
            begin = used + TURN + (home(points[:1]) if here is None else math.dist(here, points[0]) / speed)
            leave = begin + TURN + (at - at[0]) / speed
            fits = total - done
            if budget is not None:
                fits = int(np.count_nonzero(leave[1:] + home(points[1:]) <= budget))
            if not fits:
                if here is None:
                    raise ValueError(f"One battery of {budget / 60:.0f} minutes is not enough to fly to the area, take "
                                     "photos and return. Start closer to the area, fly faster, or allow more minutes.")
                parts.append((part, float(used + np.sum(home(here)))))
                part, here, used = [], None, climb
                continue
            middle = line[(along > at[0] + 0.01) & (along < at[fits] - 0.01)]
            part.append(np.vstack([points[:1], middle, points[fits:fits + 1]]))
            here, used, done = points[fits], float(leave[fits]), done + fits
    parts.append((part, float(used + np.sum(home(here)))))
    return parts


def _knots(at, z, tolerance):
    """Indices of the profile points that keep a straight connection within the tolerance (Douglas-Peucker)."""
    keep, todo = {0, len(at) - 1}, [(0, len(at) - 1)]
    while todo:
        a, b = todo.pop()
        off = np.abs(z[a:b + 1] - np.interp(at[a:b + 1], at[[a, b]], z[[a, b]]))
        worst = a + int(off.argmax())
        if off[worst - a] > tolerance:
            keep.add(worst)
            todo += [(a, worst), (worst, b)]
    return sorted(keep)


def route(lines, height, trigger, ground=None, base=0.0):
    """
    Waypoints of one part, one row each: x, y, height above the take-off point, bearing to the next waypoint, metres
    between photos on the way there (0 for none), number of the line.

    ground is a function that gives the elevation of (n, 2) points, base the elevation of the take-off point. With them
    the drone stays within 5 % of the height above ground, and waypoints are added where that needs a change of climb.
    """
    points = np.concatenate(lines)
    number = np.repeat(np.arange(len(lines)) + 1, [len(line) for line in lines])
    photos = np.append(number[1:] == number[:-1], False)  # on the leg after each point
    stops = [0]
    for i in range(1, len(points) - 1):
        near_next = math.dist(points[i], points[i + 1]) < SHORTEST_LEG
        if photos[i - 1] and (near_next or photos[i] and math.dist(points[stops[-1]], points[i]) < SHORTEST_LEG):
            continue  # a bend or line end right beside its neighbour: DJI would skip one of the two and its photos
        stops.append(i)
    rows = []
    for i, j in zip(stops, stops[1:] + [len(points) - 1]):
        here, way = points[i], points[j] - points[i]
        length = math.hypot(*way)
        bearing = math.degrees(math.atan2(*way)) % 360
        cuts = np.linspace(0, length, math.ceil(length / LONGEST_LEG) + 1)
        for a, b in zip(cuts[:-1], cuts[1:]):
            at = np.linspace(a, b, 2 if ground is None else max(2, int((b - a) / 5) + 1))
            xy = here + way * (at / length)[:, None]
            z = np.full(len(at), float(height)) if ground is None else ground(xy) - base + height
            knots = _knots(at, z, 0.05 * height)
            rows += [[*xy[k], z[k], bearing, trigger if photos[i] else 0.0, number[i]] for k in knots[:-1]]
    rows.append([*points[-1], z[-1], bearing, 0.0, number[-1]])
    return np.array(rows)


def photo_positions(line, trigger):
    """x, y and flying direction of every photo on a line, the first and the last one at its ends."""
    along = distances(line)
    at = np.arange(round(along[-1] / trigger) + 1) * trigger
    leg = np.clip(np.searchsorted(along, at, side="right") - 1, 0, len(line) - 2)
    way = np.diff(line, axis=0)[leg]
    return np.column_stack([np.interp(at, along, line[:, 0]), np.interp(at, along, line[:, 1]),
                            np.degrees(np.arctan2(way[:, 0], way[:, 1])) % 360])
