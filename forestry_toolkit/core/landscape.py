"""Forest cover as a pattern: canopy cover, canopy gaps, patches, edges and core forest."""
from types import SimpleNamespace

import numpy as np
from osgeo import gdal
from scipy import ndimage

from .common import Feedback, step
from .raster import Raster, rasterize, read_rgb, rgb_scale, textured

NO_DATA = 255
OPEN, CORE, EDGE, PERFORATION, ISLET = range(5)
_EIGHT = np.ones((3, 3), bool)
# Distances are computed for the whole map at once and need about 45 bytes per cell.
MAX_CELLS = 40_000_000


def canopy(path, limit, height_model=False, gsd=0.5, bands=(1, 2, 3), feedback=Feedback()):
    """
    (cover, raster): 1 canopy, 0 open, NO_DATA, one byte per cell on the grid of raster.

    A cell is canopy when a height model is at least `limit` metres there, or when the excess green (2G - R - B, 0-255
    scale) of an RGB image is above `limit`.
    """
    raster = Raster(path, gsd)
    scale = 1.0 if height_model else rgb_scale(raster, bands)
    cover = np.full((raster.height, raster.width), NO_DATA, np.uint8)
    tiles = raster.tiles(2048)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        if height_model:
            window = (tile.x, tile.y, tile.w, tile.h)
            valid, high = raster.mask(bands[:1], *window), raster.read(bands[:1], *window)[0] >= limit
        else:
            r, g, b, valid = read_rgb(raster, tile, bands, scale)
            high = (2 * g - r - b > limit) & textured(r, g, b, raster.px_m)
        cover[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = np.where(valid, high, NO_DATA)
    feedback.setProgress(100)
    return cover, raster


def cover_inside(cover, raster, wkb, box):
    """
    (mean cover, cells with data) in a polygon given as WKB with its bounding box (x min, y min, x max, y max).

    Reads only the window around the polygon: ten times faster than the zonal statistics of QGIS on 1600 squares.
    """
    (left, right), (top, bottom) = raster.colrow([box[0], box[2]], [box[3], box[1]])
    left, top = max(int(left), 0), max(int(top), 0)
    window = cover[top:max(bottom + 1, 0), left:max(right + 1, 0)]
    if not window.size:
        return None, 0
    gt = raster.gt
    grid = SimpleNamespace(width=window.shape[1], height=window.shape[0], wkt=raster.wkt,
                           gt=(gt[0] + left * gt[1], gt[1], 0, gt[3] + top * gt[5], 0, gt[5]))
    inside = window[rasterize([wkb], grid) > 0]
    inside = inside[inside != NO_DATA]
    return (float(inside.mean()) if len(inside) else None), len(inside)


def sized(mask, low, high=np.inf):
    """Mask without its 4-connected parts of fewer than low or more than high cells."""
    labels, _ = ndimage.label(mask)
    cells = np.bincount(labels.ravel())
    keep = (cells >= low) & (cells <= high)
    keep[0] = False
    return keep[labels]


def read_mask(path, cell):
    """
    (mask, valid, raster) of a ready map: every value above 0 of its first band counts.

    cell > 0 brings a finer raster to this cell size in metres, where the most frequent value wins.
    """
    raster = Raster(path)
    if cell > raster.px_m * 1.01:
        x_res, y_res = (abs(raster.gt[i]) * cell / size for i, size in ((1, raster.px_m), (5, raster.py_m)))
        view = gdal.Translate("", str(path), format="VRT", resampleAlg="mode", xRes=x_res, yRes=y_res)
        raster = Raster(view.GetMetadata("xml:VRT")[0])
    check_size(raster.width, raster.height)
    valid = raster.mask()
    return (raster.read()[0] > 0) & valid, valid, raster


def check_size(width, height, most=MAX_CELLS):
    if width * height > most:
        raise ValueError(f"The map would have {width:,} x {height:,} cells. This tool handles up to {most // 1000000} "
                         "million: enter a larger cell size or use a smaller area.")


def fragmentation(forest, valid, cell, depth, feedback=Feedback()):
    """
    Pattern of a forest map: (classes, facts). cell is the height and width of a cell in metres.

    Patches are 8-connected. Core forest is more than `depth` metres from open land. The metrics are those of FRAGSTATS
    (McGarigal and Marks 1995): the border of the map and missing data do not count as edge, edge length follows the
    cell sides, and the distance between two patches is measured between the centres of their nearest cells.

    The classes simplify the morphological classes of Vogt et al. (2007), Landscape Ecology 22: OPEN, CORE, EDGE along
    the outside of a patch, PERFORATION around an opening inside a patch, and ISLET for a patch without any core.
    """
    forest = forest & valid
    if not forest.any():
        raise ValueError("There is no forest in the map: no cell has a value above 0.")
    patches, count = ndimage.label(forest, _EIGHT)
    step(feedback, 10, 100)
    height, width = cell
    hectare = height * width / 10000
    size = np.bincount(patches.ravel(), minlength=count + 1)[1:] * hectare
    openings = valid & ~forest
    edge_m = (width * np.count_nonzero(forest[1:] & openings[:-1] | openings[1:] & forest[:-1])
              + height * np.count_nonzero(forest[:, 1:] & openings[:, :-1] | openings[:, 1:] & forest[:, :-1]))
    classes = np.where(forest, CORE, OPEN).astype(np.uint8)
    if openings.any():
        # Distances run between cell centres, the border lies half a cell closer.
        distance, nearest = ndimage.distance_transform_edt(~openings, sampling=cell, return_indices=True)
        near = np.nonzero(forest & (distance <= depth + min(cell) / 2))
        del distance
        step(feedback, 40, 100)
        inside = _enclosed(openings, valid, patches)
        classes[near] = np.where(inside[tuple(nearest[(slice(None), *near)])] == patches[near], PERFORATION, EDGE)
        del nearest
    with_core = np.bincount(patches[classes == CORE], minlength=count + 1) > 0
    with_core[0] = True
    classes[~with_core[patches]] = ISLET
    step(feedback, 60, 100)
    apart = _neighbour_distance(patches, count, cell)
    classes[~valid] = NO_DATA
    part = np.bincount(classes.ravel(), minlength=5) * hectare
    land, total = valid.sum() * hectare, float(size.sum())
    feedback.setProgress(100)
    return classes, {
        "land_ha": float(land), "forest_ha": total, "forest_pct": 100 * total / land, "patches": count,
        "mean_ha": total / count, "largest_ha": float(size.max()), "largest_pct": 100 * float(size.max()) / land,
        "core_ha": part[CORE], "core_pct": 100 * part[CORE] / total, "edge_ha": part[EDGE],
        "perforation_ha": part[PERFORATION], "islet_ha": part[ISLET], "edge_m_ha": edge_m / land, "neighbour_m": apart}


def _enclosed(openings, valid, patches):
    """For every open cell the patch that surrounds its opening on all sides, or 0."""
    holes, count = ndimage.label(openings)
    around = np.zeros(count + 1, patches.dtype)
    # The cell above the first cell of an opening, in reading order, lies on the outer side of its border.
    at = np.flatnonzero(holes)
    first = np.zeros(count + 1, np.int64)
    first[holes.ravel()[at[::-1]]] = at[::-1]
    above = first - holes.shape[1]
    around[above >= 0] = patches.ravel()[above[above >= 0]]
    missing = np.pad(~valid, 1, constant_values=True)
    around[np.unique(holes[ndimage.binary_dilation(missing)[1:-1, 1:-1]])] = 0
    return around[holes]


def _neighbour_distance(patches, count, cell):
    """Mean distance in metres from a patch to the nearest other one, None when there is only one."""
    if count < 2:
        return None
    # Halfway to its nearest neighbour a patch meets the land that is nearest to that neighbour.
    row, col = ndimage.distance_transform_edt(patches == 0, sampling=cell, return_distances=False, return_indices=True)
    owner = patches[row, col]
    best = np.full(count + 1, np.inf)
    for a, b in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1], np.s_[1:])):
        border = owner[a] != owner[b]
        apart = np.hypot((row[a][border] - row[b][border]) * cell[0], (col[a][border] - col[b][border]) * cell[1])
        np.minimum.at(best, owner[a][border], apart)
        np.minimum.at(best, owner[b][border], apart)
    return float(best[1:].mean())
