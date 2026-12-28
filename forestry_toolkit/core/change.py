"""Change between two rasters of the same place: index differences and land cover transitions."""
import math
from collections import defaultdict

import numpy as np
from osgeo import gdal

from .common import Feedback, Span, step
from .raster import Raster, metres_per_degree, rasterize

NO_DATA, LOSS, STABLE, GAIN = 0, 1, 2, 3
SAME, UNKNOWN = 0, 65535  # values of a transition map that are not a change
_WIDE = 2 ** 32  # two classes as one number, before * _WIDE + after: 30 times faster to sort than two columns


def with_nodata(path, band=1):
    """
    The raster itself, or a view of it with a NoData value when it has none.

    Warping fills the cells outside a raster with its NoData value, and with a valid-looking 0 when there is none.
    Everything outside the smaller raster would then count as change.
    """
    if Raster(path).has_mask((band,)):
        return path
    view = gdal.Translate("", str(path), format="VRT", outputType=gdal.GDT_Float64, noData=-1e30)
    return view.GetMetadata("xml:VRT")[0]


def pair(before, after, bands=(1, 1), resample="average", gsd=0.0):
    """Both rasters on the grid of the coarser one, in the order given."""
    first, second = Raster(before, gsd), Raster(after, gsd)
    if first.same_grid(second) and first.wkt == second.wkt:
        return first, second
    if first.px_m >= second.px_m:
        return first, first.aligned(with_nodata(after, bands[1]), resample)
    return second.aligned(with_nodata(before, bands[0]), resample), second


def cell_ha(raster, tile):
    """Area of a cell in this tile. In degrees a cell shrinks towards the poles, so one value per raster is too few."""
    if not raster.geographic:
        return raster.cell_ha
    mx, my = metres_per_degree(raster.gt[3] + raster.gt[5] * (tile.y + tile.h / 2))
    return abs(raster.gt[1] * raster.gt[5]) * mx * my / 10000


def _values(first, second, bands, feedback):
    """Per tile: (tile, before, after, valid in both)."""
    tiles = first.tiles(1024)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        window = (tile.x, tile.y, tile.w, tile.h)
        a, b = (r.read((band,), *window, dtype=np.float64)[0] for r, band in zip((first, second), bands))
        yield tile, a, b, first.mask(bands[:1], *window) & second.mask(bands[1:], *window)


def difference(before, after, limit, deviations=None, bands=(1, 1), gsd=0.0, feedback=Feedback(), unchanged=()):
    """
    Loss and gain of an index between two rasters.

    A cell is a loss when it drops by at least `limit`. With `deviations` the limits are the mean of all differences
    minus and plus that many standard deviations instead (Singh 1989, "Digital change detection techniques using
    remotely-sensed data", Int. J. Remote Sensing 10). Returns (classes, raster, facts): classes is a uint8 array of
    NO_DATA, LOSS, STABLE and GAIN on the grid of raster, facts holds offset, mean, std, low, high and hectares per
    class.

    unchanged holds WKB polygons, in the CRS of the raster grid used, of land that did not change: the median difference
    there is season, haze or sensor, and is taken off every cell before the limits apply (relative normalisation on
    unchanged places, Hall et al. 1991).
    """
    first, second = pair(before, after, bands, "average", gsd)
    offset = 0.0
    if unchanged:
        inside, parts = rasterize(unchanged, first) > 0, []
        for tile, a, b, valid in _values(first, second, bands, Span(feedback, 0, 20)):
            parts.append((b - a)[valid & inside[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w]])
        parts = np.concatenate(parts)
        if not parts.size:
            raise ValueError("There are no valid pixels in the unchanged area. Draw it inside both rasters.")
        offset = float(np.median(parts))
    count = total = squares = 0
    for _, a, b, valid in _values(first, second, bands, Span(feedback, 20, 50)):
        change = (b - a)[valid] - offset
        count, total, squares = count + change.size, total + change.sum(), squares + (change ** 2).sum()
    if not count:
        raise ValueError("The two rasters have no valid cells in common. Check that they cover the same place.")
    mean = float(total / count)
    std = math.sqrt(max(squares / count - mean ** 2, 0))
    low, high = (-limit, limit) if deviations is None else (mean - deviations * std, mean + deviations * std)
    classes, area = np.zeros((first.height, first.width), np.uint8), np.zeros(4)
    for tile, a, b, valid in _values(first, second, bands, Span(feedback, 50, 100)):
        # Rounded, or a drop from 0.8 to 0.6 would be 0.2000000000000001 or 0.1999999 depending on the file type.
        change = np.round(b - a - offset, 6)
        found = np.where(change <= low, LOSS, np.where(change >= high, GAIN, STABLE))
        if low == high:  # no spread at all: nothing changed
            found[:] = STABLE
        found[~valid] = NO_DATA
        classes[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = found
        area += np.bincount(found.ravel(), minlength=4) * cell_ha(first, tile)
    facts = {"offset": offset, "mean": mean, "std": std, "low": low, "high": high,
             "loss_ha": area[LOSS], "stable_ha": area[STABLE], "gain_ha": area[GAIN]}
    return classes, first, facts


def transitions(before, after, bands=(1, 1), feedback=Feedback()):
    """
    Land cover change between two class rasters.

    Returns (codes, raster, table). table is a list of (code, class before, class after, hectares) sorted by class.
    codes is a uint16 array on the grid of raster: SAME where the class stayed, 1, 2, ... for each kind of change in
    table, UNKNOWN where either raster has no data.
    """
    first, second = pair(before, after, bands, "mode")
    codes, number, area = np.zeros((first.height, first.width), np.uint16), {}, defaultdict(float)
    for tile, a, b, valid in _values(first, second, bands, feedback):
        a, b = a[valid], b[valid]
        if any((v != np.round(v)).any() or (np.abs(v) >= _WIDE / 2).any() for v in (a, b)):
            raise ValueError("One of the rasters does not hold whole class numbers. For an index such as NDVI use "
                             "'Vegetation change between two rasters'.")
        kinds, where, cells = np.unique(a.astype(np.int64) * _WIDE + b.astype(np.int64), return_inverse=True,
                                        return_counts=True)
        kinds = kinds.tolist()
        for kind, count in zip(kinds, cells.tolist()):
            number.setdefault(kind, len(number) + 1)
            area[kind] += count * cell_ha(first, tile)
        if len(number) > 5000:
            raise ValueError("The rasters have more than 5000 different pairs of values. They do not look like class "
                             "maps with a limited number of classes.")
        window = codes[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w]
        window[valid] = np.array([number[kind] for kind in kinds], np.uint16)[where]
    if not number:
        raise ValueError("The two rasters have no valid cells in common. Check that they cover the same place.")
    code, table, changes = np.full(len(number) + 1, UNKNOWN, np.uint16), [], 0
    for kind in sorted(number):
        old, new = divmod(kind + _WIDE // 2, _WIDE)
        new -= _WIDE // 2
        changes += old != new
        code[number[kind]] = SAME if old == new else changes
        table.append((int(code[number[kind]]), old, new, area[kind]))
    return code[codes], first, table
