"""
Tree crowns in an RGB image held as arrays: numpy and scipy only, so that every host finds the same trees.

The ExG matched filter of LandTree Analyzer (same author), with tiles padded on every side and points on pixel
centres. trees.detect_rgb reads the pixels with GDAL; hosts/rustgis reads them with rasterio.
"""
import numpy as np
from scipy import ndimage

# Heuristic filter width and minimum spacing as a share of the crown diameter.
# Check the defaults on local ground truth before using the counts.
SIGMA_SHARE = 0.13
SPACING_SHARE = 0.55
CENTRE_SHARE = 0.18  # width of the window that moves a point to the middle of its crown

# Thresholds are on the 0-255 ExG scale (2G - R - B). diameter: typical crown diameter in metres.
PROFILES = {
    "forest": {"diameter": 10.0, "exg": 18.0, "strength": 10.0, "density": 0.6},
    "palm": {"diameter": 6.5, "exg": 10.0, "strength": 30.0, "density": 0.0},
}


def suppress(x, y, radius, priority):
    """Indices to keep: highest priority first, each kept point removes the others within its own radius."""
    from scipy.spatial import cKDTree
    order = np.argsort(-np.asarray(priority, float), kind="stable")
    if not len(order):
        return order
    points = np.column_stack([x, y])
    index, radii = cKDTree(points), np.broadcast_to(radius, len(points))
    keep, gone = [], np.zeros(len(points), bool)
    for i in order:
        if not gone[i]:
            keep.append(i)
            gone[index.query_ball_point(points[i], radii[i])] = True
    return np.sort(np.array(keep, int))


def _inside(valid, tile, width, height, distance):
    """Cells farther than distance pixels from missing data and from the outer edge of the raster."""
    pad = ((int(tile.ry == 0), int(tile.ry + tile.rh == height)),
           (int(tile.rx == 0), int(tile.rx + tile.rw == width)))
    padded = np.pad(valid, pad)
    if padded.all():
        return np.ones_like(valid)
    far = ndimage.distance_transform_edt(padded) > distance
    return far[pad[0][0]:padded.shape[0] - pad[0][1], pad[1][0]:padded.shape[1] - pad[1][1]]


def _peaks(signal, ok, radius, tile, cx, cy):
    """Local maxima of signal inside the tile core, moved to the local centre of mass (cx, cy)."""
    size = 2 * max(1, int(round(radius))) + 1
    rows, cols = np.nonzero((signal == ndimage.maximum_filter(signal, size=size)) & ok)
    core = ((rows >= tile.y - tile.ry) & (rows < tile.y - tile.ry + tile.h)
            & (cols >= tile.x - tile.rx) & (cols < tile.x - tile.rx + tile.w))
    rows, cols = rows[core], cols[core]
    return cx[rows, cols] + tile.rx, cy[rows, cols] + tile.ry, signal[rows, cols]


def _centre_of_mass(weight, sigma):
    """Column and row of the Gaussian-weighted centre of mass around every cell."""
    total = ndimage.gaussian_filter(weight, sigma)
    cols, rows = np.arange(weight.shape[1], dtype=np.float32), np.arange(weight.shape[0], dtype=np.float32)[:, None]
    cx = ndimage.gaussian_filter(weight * cols, sigma)
    cy = ndimage.gaussian_filter(weight * rows, sigma)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (np.where(total > 1e-6, cx / total, cols), np.where(total > 1e-6, cy / total, rows))


FLAT = 2.0  # brightness deviation (0-255) within 3 m; flat water measured 1, tree crowns 13 to 23


def textured(r, g, b, px_m):
    """
    False on smooth surfaces: calm or turbid water and paint can be as green as leaves, but leaves cast shadows.

    Only for pixels of 1 m or finer: a closed canopy in satellite imagery can be smooth.

    shortcut: waves, grass and crops have texture too and still pass; a near-infrared band would tell water apart.
    """
    if px_m > 1.01:
        return np.ones(r.shape, bool)
    light = (r.astype(np.float64) + g + b) / 3
    size = max(3, int(round(3 / px_m)) | 1)
    mean = ndimage.uniform_filter(light, size)
    return ndimage.uniform_filter(light * light, size) - mean * mean > FLAT * FLAT


def working_sizes(diameter, small=0.0):
    """The crown diameters searched for, largest first, and the pixel size in metres the image is read at."""
    sizes = sorted({d for d in (diameter, small) if d > 0}, reverse=True)
    if not sizes:
        raise ValueError("The crown diameter must be larger than zero.")
    return sizes, min(sizes) * SIGMA_SHARE / 8


def margin(sizes, px_m):
    """Padding of a tile in pixels."""
    return int(4 * max(max(1.0, sizes[0] * SIGMA_SHARE / px_m), sizes[0] * CENTRE_SHARE / px_m)) + 2


def tile_peaks(r, g, b, valid, tile, width, height, px_m, sizes, diameter, exg, strength, density):
    """
    Candidate trees of one padded tile of a width x height image, on a 0-255 scale.

    Returns one (column, row, score, size) group of arrays per size, to be joined by merge().
    """
    if not valid.any():
        return []
    edge = max(0.75, diameter * SIGMA_SHARE / 4) / px_m
    index = 2 * g - r - b
    green = np.where(valid & (index > exg) & textured(r, g, b, px_m), index, 0).astype(np.float32)
    inside = _inside(valid, tile, width, height, edge)
    cx, cy = _centre_of_mass(green, max(sizes[-1] * CENTRE_SHARE / px_m, 0.5))
    parts = []
    for size in sizes:
        sigma = max(1.0, size * SIGMA_SHARE / px_m)
        signal = ndimage.gaussian_filter(green, sigma)
        ok = inside & (signal > strength)
        if density > 0:
            ok &= ndimage.uniform_filter((green > 0).astype(np.float32), size=max(1, int(3 * sigma))) > density
        col, row, score = _peaks(signal, ok, sigma, tile, cx, cy)
        parts.append((col, row, score, np.full(len(col), size)))
    return parts


def merge(parts, px_m):
    """(column, row, score, size) of the trees among the candidates of all tiles."""
    if not parts:
        parts = [(np.zeros(0),) * 4]
    col, row, score, size = (np.concatenate(v) for v in zip(*parts))
    # Large crowns first, so a small-scale peak inside a large crown is not counted as a second tree.
    keep = suppress(col, row, size * SPACING_SHARE / px_m, size * 1e6 + score)
    # float64: in float32 a map coordinate added to a column is only good to a metre
    return col[keep].astype(float), row[keep].astype(float), score[keep], size[keep]
