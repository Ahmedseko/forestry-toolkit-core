"""Tiled raster access with GDAL and numpy. Nothing here loads a whole orthophoto into memory."""
import math
import tempfile
import weakref
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from scipy import ndimage

from .common import Cancelled

# Core window (written once) and the padded window to read so filters see real data across tile edges.
Tile = namedtuple("Tile", "x y w h rx ry rw rh")


def _open(path):
    # GDAL returns None or raises depending on a process-wide switch that other plugins may have flipped.
    try:
        ds = gdal.Open(str(path))
    except RuntimeError as e:
        raise ValueError(f"Cannot open raster '{path}': {e}") from e
    if ds is None:
        raise ValueError(f"Cannot open raster '{path}': {gdal.GetLastErrorMsg()}")
    return ds


def metres_per_degree(lat):
    """Length in metres of one degree of longitude and of latitude at this latitude (WGS 84 series)."""
    p = math.radians(lat)
    return (111412.84 * math.cos(p) - 93.5 * math.cos(3 * p) + 0.118 * math.cos(5 * p),
            111132.92 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p))


class Raster:
    """
    An open raster and the numbers every tool needs.

    gsd > 0 asks for a working pixel size in metres: a finer source is averaged down on the fly, a coarser one
    is left alone. px_m and py_m are the pixel size in metres, also for rasters in degrees or feet.
    """

    def __init__(self, path, gsd=0.0):
        self.path = str(path)
        self.ds = _open(path)
        self._describe()
        if gsd and gsd > self.px_m * 1.01:
            x_res, y_res = abs(self.gt[1]) * gsd / self.px_m, abs(self.gt[5]) * gsd / self.py_m
            # Never coarser than the raster itself, or GDAL would build an empty grid.
            x_res, y_res = min(x_res, abs(self.gt[1]) * self.width), min(y_res, abs(self.gt[5]) * self.height)
            self._source = self.ds
            self.ds = gdal.Translate("", self._source, format="VRT", xRes=x_res, yRes=y_res, resampleAlg="average")
            if self.ds is None:
                raise ValueError(f"Cannot resample '{path}': {gdal.GetLastErrorMsg()}")
            self._describe()

    def _describe(self):
        ds = self.ds
        self.width, self.height, self.count = ds.RasterXSize, ds.RasterYSize, ds.RasterCount
        # GDAL itself uses an alpha band as mask only behind one or three bands of whole numbers.
        self.alpha = self.count if ds.GetRasterBand(self.count).GetColorInterpretation() == gdal.GCI_AlphaBand else 0
        self.gt = ds.GetGeoTransform()
        self.wkt = ds.GetProjection()
        if self.gt[2] or self.gt[4]:
            raise ValueError("This raster is rotated. Warp it to a north-up grid first (Raster > Projections > Warp).")
        self.geographic, unit = False, 1.0
        if self.wkt:
            srs = osr.SpatialReference()
            srs.ImportFromWkt(self.wkt)
            self.geographic = bool(srs.IsGeographic())
            unit = 1.0 if self.geographic else srs.GetLinearUnits()
        if self.geographic:
            mx, my = metres_per_degree(self.gt[3] + self.gt[5] * self.height / 2)
        else:
            mx = my = unit
        self.px_m, self.py_m = abs(self.gt[1]) * mx, abs(self.gt[5]) * my
        self.cell_ha = self.px_m * self.py_m / 10000.0

    def tiles(self, size=2048, margin=0):
        """Windows that cover the raster exactly once, each padded by margin pixels on every side."""
        out = []
        for y in range(0, self.height, size):
            for x in range(0, self.width, size):
                w, h = min(size, self.width - x), min(size, self.height - y)
                rx, ry = max(0, x - margin), max(0, y - margin)
                out.append(Tile(x, y, w, h, rx, ry, min(self.width, x + w + margin) - rx,
                                min(self.height, y + h + margin) - ry))
        return out

    def read(self, bands=(1,), x=0, y=0, w=None, h=None, dtype=np.float32):
        """Array of shape (len(bands), h, w)."""
        w, h = w or self.width - x, h or self.height - y
        out = np.empty((len(bands), h, w), dtype)
        for i, number in enumerate(bands):
            if not 1 <= number <= self.count:
                raise ValueError(f"Band {number} does not exist: '{self.path}' has {self.count} band(s).")
            data = self.ds.GetRasterBand(number).ReadAsArray(x, y, w, h)
            if data is None:
                raise ValueError(f"Cannot read band {number} of '{self.path}': {gdal.GetLastErrorMsg()}")
            out[i] = data
        return out

    def mask(self, bands=(1,), x=0, y=0, w=None, h=None):
        """True where every band holds data, from the raster's own NoData value, alpha band or mask."""
        w, h = w or self.width - x, h or self.height - y
        ok = self.ds.GetRasterBand(self.alpha).ReadAsArray(x, y, w, h) > 0 if self.alpha else np.ones((h, w), bool)
        for number in bands:
            band = self.ds.GetRasterBand(number)
            if not band.GetMaskFlags() & (gdal.GMF_ALL_VALID | gdal.GMF_ALPHA):
                ok &= band.GetMaskBand().ReadAsArray(x, y, w, h) > 0
            if band.DataType in (gdal.GDT_Float32, gdal.GDT_Float64):
                ok &= np.isfinite(band.ReadAsArray(x, y, w, h))
        return ok

    def has_mask(self, bands=(1,)):
        return bool(self.alpha) or any(self.ds.GetRasterBand(b).GetMaskFlags() != gdal.GMF_ALL_VALID for b in bands)

    def xy(self, col, row):
        """
        Map coordinates of a pixel position; col, row are pixel indices, so the centre is index + 0.5.

        Always float64: float32 is only good to a metre at a UTM northing of 9 900 000.
        """
        gt = self.gt
        return gt[0] + (np.asarray(col, float) + 0.5) * gt[1], gt[3] + (np.asarray(row, float) + 0.5) * gt[5]

    def colrow(self, x, y):
        """Pixel indices under map coordinates (may fall outside the raster)."""
        gt = self.gt
        return (np.floor((np.asarray(x, float) - gt[0]) / gt[1]).astype(int),
                np.floor((np.asarray(y, float) - gt[3]) / gt[5]).astype(int))

    def same_grid(self, other):
        """True when both rasters share size, origin and pixel size, so arrays line up cell by cell."""
        tol = abs(self.gt[1]) * 0.01
        return (self.width, self.height) == (other.width, other.height) and all(
            abs(a - b) <= tol for a, b in zip(self.gt, other.gt))

    def aligned(self, path, resample="near"):
        """
        Another raster warped on the fly onto this raster's grid, returned as an open Raster.

        mask() is False where the other raster has no pixels. Without the extra alpha band GDAL would fill that part
        with a valid-looking 0.
        """
        x0, y1 = self.gt[0], self.gt[3]
        x1, y0 = x0 + self.gt[1] * self.width, y1 + self.gt[5] * self.height
        source = _open(path)
        ds = gdal.Warp("", source, format="VRT", dstSRS=self.wkt or None, outputBounds=(x0, y0, x1, y1),
                       width=self.width, height=self.height, resampleAlg=resample,
                       dstAlpha=source.GetRasterBand(1).GetNoDataValue() is None)
        if ds is None:
            raise ValueError(f"Cannot align '{path}': {gdal.GetLastErrorMsg()}")
        out = Raster.__new__(Raster)
        out.path, out.ds, out._source = str(path), ds, source
        out._describe()
        return out


def rgb_scale(raster, bands=(1, 2, 3)):
    """Factor that brings RGB values to the 0-255 range the vegetation thresholds were tuned on."""
    if raster.ds.GetRasterBand(bands[0]).DataType == gdal.GDT_Byte:
        return 1.0
    top = 0.0
    for number in bands:
        band = raster.ds.GetRasterBand(number)
        step = max(1, int(max(raster.width, raster.height) / 512))
        data = band.ReadAsArray(buf_xsize=max(1, raster.width // step), buf_ysize=max(1, raster.height // step))
        nodata = band.GetNoDataValue()
        data = data[np.isfinite(data) & (data != nodata if nodata is not None else True)]
        if data.size:
            top = max(top, float(np.percentile(data, 99)))
    return 255.0 / top if top > 0 else 1.0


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


def read_rgb(raster, tile, bands=(1, 2, 3), scale=1.0):
    """
    (r, g, b, valid) for a tile's padded window, on a 0-255 scale.

    Without NoData or alpha, pure black and pure white are taken as the collar that mosaicking software leaves.
    """
    window = (tile.rx, tile.ry, tile.rw, tile.rh)
    rgb = raster.read(bands, *window)
    if scale != 1.0:
        rgb *= scale
    valid = raster.mask(bands, *window)
    if not raster.has_mask(bands):
        valid &= (rgb.max(axis=0) > 0) & (rgb.min(axis=0) <= 240)
    return rgb[0], rgb[1], rgb[2], valid


def create(path, like, count=1, dtype=gdal.GDT_Float32, nodata=None):
    """New GeoTIFF on the same grid as `like` (a Raster); write tiles with GetRasterBand(i).WriteArray(a, x, y)."""
    options = ["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"]
    ds = gdal.GetDriverByName("GTiff").Create(str(path), like.width, like.height, count, dtype, options)
    if ds is None:
        raise ValueError(f"Cannot create '{path}': {gdal.GetLastErrorMsg()}")
    ds.SetGeoTransform(like.gt)
    ds.SetProjection(like.wkt)
    for i in range(count):
        if nodata is not None:
            ds.GetRasterBand(i + 1).SetNoDataValue(nodata)
    return ds


@contextmanager
def tiled_output(path, like, count, dtype, nodata, feedback, *reserved):
    """Stage a local GeoTIFF beside its target. Cancel or failure leaves the previous result intact."""
    if not path:
        yield None
        return
    target = Path(path)
    if target.resolve() in {Path(p).resolve() for p in (like.path, *reserved) if p}:
        raise ValueError("Choose a separate file for each raster input and output.")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".ftk-") as folder:
        pending = Path(folder) / "result.tif"
        ds = create(pending, like, count, dtype, nodata)
        try:
            # Keep the only strong reference here so Windows releases the file even on older GDAL.
            yield weakref.proxy(ds)
            if feedback.isCanceled():
                raise Cancelled()
            if ds.FlushCache() not in (None, gdal.CE_None):
                raise ValueError(gdal.GetLastErrorMsg())
        finally:
            ds = None
        pending.replace(target)


def save(path, array, like, dtype=gdal.GDT_Float32, nodata=None):
    """Write one full-size array on the grid of `like`."""
    ds = create(path, like, 1, dtype, nodata)
    ds.GetRasterBand(1).WriteArray(array)
    ds.FlushCache()


def memory_layer(name, wkt, geom_type):
    """(dataset, layer) in memory. GDAL 3.11 merged the vector 'Memory' driver into 'MEM'."""
    driver = ogr.GetDriverByName("MEM" if int(gdal.VersionInfo()) >= 3110000 else "Memory")
    ds = driver.CreateDataSource(name)
    srs = None
    if wkt:
        srs = osr.SpatialReference()
        srs.ImportFromWkt(wkt)
    return ds, ds.CreateLayer(name, srs, geom_type)


def polygonize(array, like, connect8=False):
    """Yield (value, wkb) for each connected region of non-zero cells in an integer array on the grid of `like`."""
    mem = gdal.GetDriverByName("MEM").Create("", like.width, like.height, 1, gdal.GDT_Int32)
    mem.SetGeoTransform(like.gt)
    band = mem.GetRasterBand(1)
    band.WriteArray(array.astype(np.int32))
    ds, layer = memory_layer("polygons", "", ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(band, band, layer, 0, ["8CONNECTED=8"] if connect8 else [])
    for feature in layer:
        yield feature.GetField(0), bytes(feature.GetGeometryRef().ExportToWkb())
    del ds


def rasterize(wkbs, like, touched=False, values=None):
    """uint8 mask (or int32 labels when values are given) of WKB geometries, in the CRS of `like`, on its grid."""
    mem = gdal.GetDriverByName("MEM").Create("", like.width, like.height, 1,
                                             gdal.GDT_Byte if values is None else gdal.GDT_Int32)
    mem.SetGeoTransform(like.gt)
    mem.SetProjection(like.wkt)
    ds, layer = memory_layer("burn", like.wkt, ogr.wkbUnknown)
    layer.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    for i, wkb in enumerate(wkbs):
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(ogr.CreateGeometryFromWkb(bytes(wkb)))
        feature.SetField(0, 1 if values is None else int(values[i]))
        layer.CreateFeature(feature)
    gdal.RasterizeLayer(mem, [1], layer, options=["ATTRIBUTE=v"] + (["ALL_TOUCHED=TRUE"] if touched else []))
    out = mem.GetRasterBand(1).ReadAsArray()
    del ds
    return out
