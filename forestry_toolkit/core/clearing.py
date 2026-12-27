"""
Bare ground in RGB orthophotos: cleared land, and the surface of unpaved roads.

Ported from LandTree Analyzer (same author). The original counted its filters in pixels, so the same settings gave a
different result at another resolution. Here every width is in metres, and finer images are averaged to the pixel size
the settings were tuned on.
"""
import numpy as np
from scipy import ndimage

from .common import Feedback, step
from .raster import Raster, read_rgb, rgb_scale

# 26 found 93 % of 110 bare ground samples of one site, the older 18 only 48 % (721 colour samples in 6 classes).
EXG = 26.0
# Brightness limit of water. Turbid rivers are brighter than clean water: 90 caught none of 61 samples, 150 caught 43.
WATER_MAX = 150.0
# Tuned against digitised clearings on 1 m imagery: opening by 6 and closing by 15 cells with a diamond, which lets
# strips of 9 to 13 m pass depending on their direction. These widths give an octagon of the same area.
OPEN_M, CLOSE_M = 10.0, 24.0
# Width of the smoothing: the tuned 3 m for a clearing map. It follows the opening, or it would blur away the narrow
# strips that a road map has to keep.
SMOOTH_SHARE = 0.3

_CROSS, _BOX = ndimage.generate_binary_structure(2, 1), ndimage.generate_binary_structure(2, 2)


def grow(mask, radius):
    """Mask dilated by an octagon of `radius` cells. ~grow(~mask, radius) shrinks it and leaves the image edge alone."""
    size = int(round(radius))
    square = int(round(0.414 * size))
    for shape, times in ((_BOX, square), (_CROSS, size - square)):
        if times:  # scipy reads 0 as "repeat until nothing changes"
            mask = ndimage.binary_dilation(mask, shape, times)
    return mask


def opened(mask, radius):
    """Mask without its parts narrower than 2 x radius cells."""
    return grow(~grow(~mask, radius), radius)


def closed(mask, radius):
    """Mask with the gaps narrower than 2 x radius cells closed."""
    return ~grow(~grow(mask, radius), radius)


def bare_ground(path, exg=EXG, open_m=OPEN_M, close_m=CLOSE_M, soil_min=None, gsd=1.0, bands=(1, 2, 3),
                feedback=Feedback()):
    """
    (mask, raster): 1 byte per cell, 1 where the ground has no green cover, on the grid of raster.

    A cell is bare when its smoothed excess green (2G - R - B, 0-255 scale) is below exg, unless it is water: dark and
    at least as blue as red. soil_min keeps only fresh soil: brighter than this and at least as red as blue. Then
    strips narrower than open_m metres are removed and gaps narrower than close_m metres are closed.
    """
    raster = Raster(path, gsd)
    scale = rgb_scale(raster, bands)
    sigma, opening, closing = (v / raster.px_m for v in (open_m * SMOOTH_SHARE, open_m / 2, close_m / 2))
    out = np.zeros((raster.height, raster.width), np.uint8)
    tiles = raster.tiles(1024, int(4 * sigma + 2 * opening + 2 * closing) + 4)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        r, g, b, valid = read_rgb(raster, tile, bands, scale)
        light = (r + g + b) / 3
        # Divided by the smoothed valid cells, or the black collar of a mosaic would turn the forest beside it bare.
        with np.errstate(invalid="ignore", divide="ignore"):
            green = (ndimage.gaussian_filter(np.where(valid, 2 * g - r - b, 0), sigma)
                     / ndimage.gaussian_filter(valid.astype(np.float32), sigma))
        bare = valid & (green < exg) & ~((light < WATER_MAX) & (b >= r))
        if soil_min is not None:
            bare &= (light > soil_min) & (r >= b)
        if bare.any():
            bare = closed(opened(bare, opening), closing) & valid
            top, left = tile.y - tile.ry, tile.x - tile.rx
            out[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = bare[top:top + tile.h, left:left + tile.w]
    feedback.setProgress(100)
    return out, raster
