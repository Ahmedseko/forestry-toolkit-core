"""
Slope, landforms, earthwork volumes, erosion, road suitability and profiles from elevation models (DEM).

Heights are float32 arrays in metres with NaN for missing cells. Cell sizes are metres on the ground, one value per
row, because a degree of longitude and a Web Mercator metre both shrink towards the poles.
"""
from collections import namedtuple

import numpy as np
from osgeo import gdal, ogr, osr
from scipy import ndimage, signal

from .common import Feedback, step
from .hydro import STEPS, Flow, check_size
from .raster import Raster, metres_per_degree, rasterize, tiled_output

FOOT = 0.3048
_EARTH = 6378137.0
Window = namedtuple("Window", "width height gt wkt")  # the part of a Raster that rasterize() needs

# Upper limits of slope classes in percent, the last class is open. The first set is that of the ArcGIS version.
SLOPE_CLASSES = {
    "access": ((15, 25, 40), ("easy", "moderate", "difficult", "restricted")),
    # Regulation of the Minister of Forestry P.32/Menhut-II/2009, criteria for critical land.
    "indonesia": ((8, 15, 25, 40), ("flat", "gentle", "moderately steep", "steep", "very steep")),
    # FAO 2006, Guidelines for soil description, 4th edition, table 7.
    "fao": ((0.2, 0.5, 1, 2, 5, 10, 15, 30, 60),
            ("flat", "level", "nearly level", "very gently sloping", "gently sloping", "sloping", "strongly sloping",
             "moderately steep", "steep", "very steep")),
}
# Upper limits of soil loss classes in t/ha/yr.
EROSION_CLASSES = {
    # FAO 1979 as printed in FAO Land and Water Discussion Paper (www.fao.org/4/y5490e, table 26).
    "fao": ((20, 50, 200), ("none to slight", "moderate", "high", "very high")),
    # Regulation of the Minister of Forestry P.32/Menhut-II/2009, table 17.
    "indonesia": ((15, 60, 180, 480), ("very light", "light", "moderate", "heavy", "very heavy")),
}
SLOPE_POSITIONS = ("ridge", "upper slope", "middle slope", "flat", "lower slope", "valley")
LANDFORMS = ("canyon, deeply incised stream", "midslope drainage, shallow valley", "upland drainage, headwater",
             "U-shaped valley", "plain", "open slope", "upper slope, mesa", "local ridge or hill in a valley",
             "midslope ridge, small hill in a plain", "mountain top, high ridge")


# ---- reading

def open_dem(path, gsd=0.0):
    """The DEM as a Raster. An image is refused: its colours would pass as heights without any error."""
    raster = Raster(path, gsd)
    if not raster.wkt:
        raise ValueError(f"'{path}' has no coordinate reference system, so slopes, distances and areas would be wrong. "
                         "Write it into the file first (Raster > Projections > Assign Projection).")
    kinds = [raster.ds.GetRasterBand(i + 1).GetColorInterpretation() for i in range(raster.count)]
    if len(kinds) - kinds.count(gdal.GCI_AlphaBand) > 1:
        raise ValueError(f"'{path}' has {raster.count} bands, so it is an image and not an elevation model. Choose a "
                         "raster with one band of heights.")
    return raster


def height_unit(raster):
    """Metres per height unit as the file states it, in the band unit or a vertical CRS, or None."""
    name = raster.ds.GetRasterBand(1).GetUnitType().strip().lower().replace("_", " ")
    if name:
        if name in ("ft", "foot", "feet", "international foot", "international feet"):
            return FOOT
        if name in ("us survey foot", "us survey feet", "us-ft", "ftus", "ft us", "us ft"):
            return 1200 / 3937
        if name in ("m", "metre", "meter", "metres", "meters"):
            return 1.0
        if name in ("cm", "mm", "dm"):
            return {"cm": 0.01, "mm": 0.001, "dm": 0.1}[name]
        raise ValueError(f"Unknown elevation unit '{name}'. Check the DEM and choose the height unit explicitly.")
    srs = osr.SpatialReference()
    srs.ImportFromWkt(raster.wkt)
    return srs.GetTargetLinearUnits("VERT_CS") if srs.IsVertical() else None


def heights(raster, unit=1.0, x=0, y=0, w=None, h=None):
    """Heights in metres. GDAL masks are in the stored units, before band scale and offset."""
    band = raster.ds.GetRasterBand(1)
    scale, offset = band.GetScale(), band.GetOffset()
    z = raster.read((1,), x, y, w, h)[0]
    invalid = ~raster.mask((1,), x, y, w, h)
    if band.GetNoDataValue() is None:
        invalid |= np.isin(z, (-9999, -32767, -32768))
    z[invalid] = np.nan
    if scale is not None and scale != 1:
        z *= np.float32(scale)
    if offset:
        z += np.float32(offset)
    if unit != 1:
        z *= np.float32(unit)
    z[~np.isfinite(z) | (np.abs(z) > 1e5)] = np.nan
    return z


def ground(raster):
    """Width and height of a cell on the ground in metres, one value per row: two arrays of shape (rows, 1)."""
    y = raster.gt[3] + (np.arange(raster.height) + 0.5) * raster.gt[5]
    if raster.geographic:
        scale = np.array([metres_per_degree(v) for v in y])
    else:
        scale = np.full((raster.height, 2), raster.px_m / abs(raster.gt[1]))
        srs = osr.SpatialReference()
        srs.ImportFromWkt(raster.wkt)
        if (srs.GetAttrValue("PROJECTION") or "").startswith("Mercator"):  # Web Mercator, not Transverse Mercator
            scale /= np.cosh(y * scale[0, 0] / _EARTH)[:, None]
    return scale[:, :1] * abs(raster.gt[1]), scale[:, 1:] * abs(raster.gt[5])


def on_grid(raster, path):
    """Another raster on the grid of raster: averaged where it is finer, interpolated where it is coarser."""
    return raster.aligned(path, "average" if Raster(path).px_m < raster.px_m * 0.99 else "bilinear")


class Zones:
    """Polygons (WKB in the CRS of the raster) to be compared with the raster tile by tile. They may overlap."""

    def __init__(self, raster, wkbs):
        self.raster, self.wkbs = raster, wkbs
        box = np.array([ogr.CreateGeometryFromWkb(bytes(w)).GetEnvelope() for w in wkbs], float).reshape(-1, 4)
        (x0, y0), (x1, y1) = raster.colrow(box[:, 0], box[:, 3]), raster.colrow(box[:, 1], box[:, 2])
        self._box = x0, y0, x1 + 1, y1 + 1

    def cells(self, tile):
        """Yield (polygon index, slices into the core of the tile, mask of the cells whose centre is inside)."""
        x0, y0 = np.maximum(self._box[0], tile.x), np.maximum(self._box[1], tile.y)
        x1, y1 = np.minimum(self._box[2], tile.x + tile.w), np.minimum(self._box[3], tile.y + tile.h)
        gt = self.raster.gt
        for i in np.nonzero((x1 > x0) & (y1 > y0))[0]:
            a, b, c, d = int(x0[i]), int(y0[i]), int(x1[i]), int(y1[i])
            part = Window(c - a, d - b, (gt[0] + a * gt[1], gt[1], 0, gt[3] + b * gt[5], 0, gt[5]), self.raster.wkt)
            yield i, np.s_[b - tile.y:d - tile.y, a - tile.x:c - tile.x], rasterize([self.wkbs[i]], part) > 0


# ---- slope

def _extend(z):
    """
    z with one more cell on every side, where the surface goes on in a straight line; also into missing cells.

    Slopes at the edge then rest on real heights. Leaving the edge out would cost a small block a tenth of its area.
    """
    z = np.pad(z, 3, constant_values=np.nan)
    known = ~np.isnan(z)
    rows, cols = np.nonzero(ndimage.binary_dilation(known, np.ones((3, 3), bool)) & ~known)
    line, near = (np.full((8, len(rows)), np.nan, np.float32) for _ in range(2))
    for i, (r, c) in enumerate(STEPS):
        near[i] = z[rows + r, cols + c]
        line[i] = 2 * near[i] - z[rows + 2 * r, cols + 2 * c]
    line[4:, ~np.isnan(line[:4]).all(axis=0)] = np.nan  # a diagonal only counts where no side leads on
    lone = np.isnan(line).all(axis=0)  # next to a single cell there is no direction to go on in
    line[:, lone] = near[:, lone]
    z[rows, cols] = np.nanmean(line, axis=0)
    return z[2:-2, 2:-2]


def gradient(z, dx, dy):
    """
    Rise over run to the right and downwards (Horn 1981, doi:10.1109/PROC.1981.11918).

    The slope is np.hypot of the two; dx and dy are the cell size in metres of every row, shape (rows, 1).
    """
    wide = _extend(z)
    left, right, up, down = wide[:, :-2], wide[:, 2:], wide[:-2], wide[2:]
    gx = (right[:-2] + 2 * right[1:-1] + right[2:] - left[:-2] - 2 * left[1:-1] - left[2:]) / (8 * dx)
    gy = (down[:, :-2] + 2 * down[:, 1:-1] + down[:, 2:] - up[:, :-2] - 2 * up[:, 1:-1] - up[:, 2:]) / (8 * dy)
    missing = np.isnan(z)
    gx[missing] = gy[missing] = np.nan
    return gx.astype(np.float32), gy.astype(np.float32)


def classify(values, limits):
    """1 up to and including the first limit, 2 up to the second and so on; 0 for NaN."""
    return np.where(np.isnan(values), 0, np.digitize(values, limits, right=True) + 1).astype(np.uint8)


def class_area(classes, cell_ha, count):
    """Hectares of the classes 1 to count; cell_ha holds the area of one cell for every row."""
    return sum(np.bincount(row, minlength=count + 1)[1:] * ha for row, ha in zip(classes, cell_ha))


def slope_map(raster, unit, limits, degrees, cell_ha, wkbs=(), classes_path=None, slope_path=None, feedback=Feedback()):
    """
    Slope in percent or degrees and its classes, written tile by tile.

    Returns hectares per class for the whole DEM, the same for every polygon, and the mean slope of every polygon.
    """
    dx, dy = ground(raster)
    zones, count = Zones(raster, wkbs), len(limits) + 1
    total, inside, weighted = np.zeros(count), np.zeros((len(wkbs), count)), np.zeros(len(wkbs))
    with tiled_output(classes_path, raster, 1, gdal.GDT_Byte, 0, feedback, slope_path) as classes_ds, \
            tiled_output(slope_path, raster, 1, gdal.GDT_Float32, -9999, feedback) as slope_ds:
        tiles = raster.tiles(1024, 3)  # one cell for the slope, two more because _extend() looks that far
        for n, tile in enumerate(tiles):
            step(feedback, n, len(tiles))
            rows = slice(tile.ry, tile.ry + tile.rh)
            rise = np.hypot(*gradient(heights(raster, unit, tile.rx, tile.ry, tile.rw, tile.rh), dx[rows], dy[rows]))
            top, left = tile.y - tile.ry, tile.x - tile.rx
            rise = rise[top:top + tile.h, left:left + tile.w]
            value = np.degrees(np.arctan(rise)) if degrees else rise * 100
            kind, area = classify(value, limits), cell_ha[tile.y:tile.y + tile.h]
            total += class_area(kind, area, count)
            for i, part, mask in zones.cells(tile):
                weight = np.where(mask, area[part[0]], 0.0)
                inside[i] += np.bincount(kind[part].ravel(), weight.ravel(), count + 1)[1:]
                weighted[i] += np.nansum(value[part] * weight)
            if classes_ds:
                classes_ds.GetRasterBand(1).WriteArray(kind, tile.x, tile.y)
            if slope_ds:
                slope_ds.GetRasterBand(1).WriteArray(np.where(kind == 0, -9999, value), tile.x, tile.y)
        feedback.setProgress(100)
        if not total.sum():
            raise ValueError("The elevation model has no data.")
        with np.errstate(invalid="ignore", divide="ignore"):
            return total, inside, weighted / inside.sum(axis=1)


# ---- landforms

def position(raster, z, radius, feedback=Feedback()):
    """
    Topographic position index (Weiss 2001): height above the mean height within radius metres, in standard deviations.

    Weiss used a ring; he names a full circle, as here, as an alternative. Near the edge the circle holds fewer cells.
    """
    if np.isnan(z).all():
        raise ValueError("The elevation model has no data.")
    dx, dy = (float(np.mean(v)) for v in ground(raster))
    rx, ry = int(radius / dx), int(radius / dy)
    if min(rx, ry) < 1:
        raise ValueError(f"The radius of {radius:g} m is smaller than one cell ({max(dx, dy):.3g} m). Enlarge it.")
    # A radius larger than the image diagonal gives the same neighbours everywhere. A literal
    # kernel for 100 km on a one-metre DEM would otherwise need hundreds of gigabytes.
    if radius >= np.hypot((raster.width - 1) * dx, (raster.height - 1) * dy):
        step(feedback, 1, 1)
        return (z - float(np.nanmean(z, dtype=float))) / (float(np.nanstd(z, dtype=float)) or 1)
    rx, ry = min(rx, raster.width - 1), min(ry, raster.height - 1)
    fft_width = min(1024 + 2 * rx, raster.width) + 2 * rx
    fft_height = min(1024 + 2 * ry, raster.height) + 2 * ry
    if fft_width * fft_height > 25_000_000:
        raise ValueError("The radius needs too much memory. Reduce it or increase the working pixel size.")
    y, x = np.ogrid[-ry:ry + 1, -rx:rx + 1]
    circle = ((x * dx) ** 2 + (y * dy) ** 2 <= radius ** 2).astype(float)
    middle, out = np.nanmean(z, dtype=float), np.empty_like(z)
    tiles = raster.tiles(1024, max(rx, ry))
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        # float64 and small numbers, because the Fourier transform spreads the rounding error of the largest height
        part = z[tile.ry:tile.ry + tile.rh, tile.rx:tile.rx + tile.rw].astype(float) - middle
        known = ~np.isnan(part)
        total = signal.fftconvolve(np.where(known, part, 0), circle, "same")
        count = signal.fftconvolve(known, circle, "same")
        core = np.s_[tile.y - tile.ry:tile.y - tile.ry + tile.h, tile.x - tile.rx:tile.x - tile.rx + tile.w]
        out[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = (part - total / np.maximum(count, 1))[core]
    feedback.setProgress(100)
    return (out - float(np.nanmean(out, dtype=float))) / (float(np.nanstd(out, dtype=float)) or 1)


def slope_position(index, steep):
    """Six classes of one position() result (Weiss 2001, figure 3), numbered as in SLOPE_POSITIONS; 0 is no data."""
    return np.select([np.isnan(index), index > 1, index > 0.5, index >= -0.5, index >= -1],
                     [0, 1, 2, np.where(steep, 3, 4), 5], 6).astype(np.uint8)


def landform(small, large, steep):
    """Ten classes from position() at a small and a large radius (Weiss 2001, figure 4), numbered as in LANDFORMS."""
    table = np.array([[1, 2, 3], [4, 6, 7], [8, 9, 10]], np.uint8)  # rows: small below, middle, above; columns: large
    out = table[np.digitize(small, (-1, 1)), np.digitize(large, (-1, 1))]
    out[(out == 6) & ~steep] = 5
    out[np.isnan(small)] = 0
    return out


# ---- earthwork

def cut_fill(before, unit, after, after_unit, level, smallest, cell_ha, wkbs=(), path=None, feedback=Feedback()):
    """
    Volumes between the surface before and a second surface (a Raster on the same grid), or a level in metres.

    Differences below smallest metres are ignored. Returns (whole area, one row per polygon), each with the columns
    cut m3, fill m3, compared area m2, changed area m2, net m3 without the limit, area with and without data m2.
    """
    zones, total, inside = Zones(before, wkbs), np.zeros(6), np.zeros((len(wkbs), 6))
    with tiled_output(path, before, 1, gdal.GDT_Float32, -9999, feedback, after.path if after else None) as ds:
        tiles = before.tiles(1024)
        for n, tile in enumerate(tiles):
            step(feedback, n, len(tiles))
            window = (tile.x, tile.y, tile.w, tile.h)
            new = level if after is None else heights(after, after_unit, *window)
            rise = (new - heights(before, unit, *window)).astype(float)
            known = ~np.isnan(rise)
            rise[~known] = 0
            counted = np.where(np.abs(rise) >= smallest, rise, 0)
            area = cell_ha[tile.y:tile.y + tile.h] * 10000
            layers = np.stack([np.maximum(-counted, 0), np.maximum(counted, 0), known, counted != 0, rise,
                               np.ones_like(rise)]) * area
            total += layers.sum(axis=(1, 2))
            for i, part, mask in zones.cells(tile):
                inside[i] += (layers[(slice(None), *part)] * mask).sum(axis=(1, 2))
            if ds:
                ds.GetRasterBand(1).WriteArray(np.where(known, counted, -9999), tile.x, tile.y)
        feedback.setProgress(100)
    return total, inside


# ---- erosion

def ls_factor(gx, gy, above, dx, dy):
    """
    Slope length and steepness factor of RUSLE for every cell; above is the area in m2 that drains into the cell.

    L: Desmet and Govers 1996 (J. Soil Water Conserv. 51(5):427-433), which puts the contributing area in the place of a
    slope length. S and the length exponent: McCool et al. 1987 and 1989, as in Renard et al. 1997 (USDA Agriculture
    Handbook 703). RUSLE was never tested on long or very steep slopes, so lengths count up to 333 m (McCool et al.
    1997) and slopes up to 50 % (Panagos et al. 2015, doi:10.3390/geosciences5020117).
    """
    rise = np.hypot(gx, gy).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        width = np.where(rise > 0, (np.abs(gx) + np.abs(gy)) / rise, 1.0)  # |sin| + |cos| of the slope direction
    rise = np.minimum(rise, 0.5)
    sine = rise / np.sqrt(1 + rise ** 2)
    steepness = np.where(rise < 0.09, 10.8 * sine + 0.03, 16.8 * sine - 0.5)
    rill = sine / 0.0896 / (3 * sine ** 0.8 + 0.56)
    m, size = rill / (1 + rill), np.sqrt(dx * dy)
    above = np.minimum(above, 333 * size * width)
    length = ((above + size ** 2) ** (m + 1) - above ** (m + 1)) / (size ** (m + 2) * width ** m * 22.13 ** m)
    return length * steepness


def erosion_ls(raster, unit, cell_ha, feedback=Feedback()):
    """ls_factor() of a whole DEM."""
    check_size(raster)
    z, (dx, dy) = heights(raster, unit), ground(raster)
    area = np.broadcast_to(cell_ha * 10000, z.shape)
    flow = Flow(z, ~np.isnan(z), dx, dy, feedback)
    above = np.maximum(flow.accumulate(area) - area, 0)
    del flow
    return ls_factor(*gradient(z, dx, dy), above, dx, dy)


# ---- roads

def road_score(raster, unit, streams, blocked, radius, steepest, far, weights, feedback=Feedback()):
    """
    Suitability for a forest road from 0 to 100, float32, NaN where the DEM has no data.

    Weighted mean of three scores: slope (100 on level ground, 0 at steepest, rise over run), distance to a stream
    (0 at the stream, 100 from far metres on) and slope position (0 in valleys, 100 on ridges, position() from -1 to 1
    at radius). streams and blocked are masks or None. Ground steeper than steepest and blocked cells get 0.
    """
    check_size(raster)
    if min(weights) < 0 or not sum(weights):
        raise ValueError("The weights must not be negative, and at least one must be larger than zero.")
    z, (dx, dy) = heights(raster, unit), ground(raster)
    rise = np.hypot(*gradient(z, dx, dy))
    scores = [1 - rise / steepest, np.ones_like(z), position(raster, z, radius, feedback) / 2 + 0.5]
    if streams is not None and streams.any():
        cell = float(np.mean(dy)), float(np.mean(dx))
        scores[1] = ndimage.distance_transform_edt(~streams, cell) / far
    out = sum(w * np.clip(s, 0, 1) for w, s in zip(weights, scores)) / sum(weights) * 100
    out[rise > steepest] = 0
    if blocked is not None:
        out[blocked] = 0
    out[np.isnan(z)] = np.nan
    return out.astype(np.float32)


# ---- profiles

def sample(raster, unit, x, y):
    """Heights in metres at map coordinates, interpolated between the four nearest cell centres; NaN outside."""
    col = (np.asarray(x, float) - raster.gt[0]) / raster.gt[1] - 0.5
    row = (np.asarray(y, float) - raster.gt[3]) / raster.gt[5] - 0.5
    out = np.full(len(col), np.nan)
    inside = np.nonzero((col >= -0.5) & (row >= -0.5) & (col < raster.width - 0.5) & (row < raster.height - 0.5))[0]
    block = row[inside] // 512 * raster.width + col[inside] // 512  # read small windows, not the box around a long line
    for part in (inside[block == b] for b in np.unique(block)):
        x0, y0 = max(0, int(np.floor(col[part].min()))), max(0, int(np.floor(row[part].min())))
        x1, y1 = min(raster.width, int(col[part].max()) + 2), min(raster.height, int(row[part].max()) + 2)
        z, at = heights(raster, unit, x0, y0, x1 - x0, y1 - y0), np.array([row[part] - y0, col[part] - x0])
        value = ndimage.map_coordinates(z, at, order=1, mode="nearest", output=float)
        nearest = z[tuple(np.rint(np.maximum(at, 0)).astype(int))]  # for points next to missing cells
        out[part] = np.where(np.isnan(value), nearest, value)
    return out
