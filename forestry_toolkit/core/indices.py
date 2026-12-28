"""
Spectral indices, burn severity and cloud masks.

All formulas expect surface reflectance (0 to 1). A normalised difference such as NDVI does not mind a missing scale
factor, but a missing offset makes it wrong; EVI, EVI2 and SAVI need both, because they contain constants.
"""
import numpy as np
from osgeo import gdal

from .common import Feedback, step
from .raster import Raster, rasterize, tiled_output

NODATA = -9999.0

# Band numbers in common files
SENSORS = {
    "Sentinel-2, 10 bands (B2 to B8, B8A, B11, B12)": dict(blue=1, green=2, red=3, nir=7, swir1=9, swir2=10),
    "Sentinel-2, 12 bands (B1 to B8, B8A, B9, B11, B12)": dict(blue=2, green=3, red=4, nir=8, swir1=11, swir2=12),
    "Landsat 8 or 9, 7 bands (SR_B1 to SR_B7)": dict(blue=2, green=3, red=4, nir=5, swir1=6, swir2=7),
    "Planet, 4 bands (blue, green, red, near infrared)": dict(blue=1, green=2, red=3, nir=4),
    "Red, green, blue, near infrared": dict(red=1, green=2, blue=3, nir=4),
    "Red, green, blue": dict(red=1, green=2, blue=3),
}

# (scale, offset): reflectance = value * scale + offset
# Sentinel-2: https://sentiwiki.copernicus.eu/web/s2-processing ; Landsat: https://www.usgs.gov/landsat-missions/
# landsat-collection-2-level-2-science-products
SCALES = {
    "As they are: reflectance from 0 to 1, or RGB from 0 to 255": (1.0, 0.0),
    "Value / 10000: Planet, Sentinel-2 before 25 January 2022, from Earth Search or harmonized": (0.0001, 0.0),
    "(Value - 1000) / 10000: Sentinel-2 since 25 January 2022 (baseline 04.00)": (0.0001, -0.1),
    "Value x 0.0000275 - 0.2: Landsat Collection 2 level 2": (0.0000275, -0.2),
}
AS_IS, HARMONIZED, SENTINEL2, LANDSAT = SCALES  # the names, in this order


def _nd(a, b):
    return (a - b) / (a + b)


# (what it shows, bands, formula). Sources: NDVI Rouse 1974, GNDVI Gitelson 1996, EVI Huete 2002, EVI2 Jiang 2008, SAVI
# Huete 1988 with L = 0.5, NDWI McFeeters 1996, NDMI Wilson and Sader 2002 (Gao 1996 used 1.24 µm), MNDWI Xu 2006, NBR
# Key and Benson 2006, ExG Woebbecke 1995 on colour shares, VARI Gitelson 2002.
INDICES = {
    "NDVI": ("green vegetation", "nir red", lambda b: _nd(b["nir"], b["red"])),
    "GNDVI": ("chlorophyll", "nir green", lambda b: _nd(b["nir"], b["green"])),
    "EVI": ("dense vegetation", "nir red blue",
            lambda b: 2.5 * (b["nir"] - b["red"]) / (b["nir"] + 6 * b["red"] - 7.5 * b["blue"] + 1)),
    "EVI2": ("dense vegetation, without blue band", "nir red",
             lambda b: 2.5 * (b["nir"] - b["red"]) / (b["nir"] + 2.4 * b["red"] + 1)),
    "SAVI": ("sparse vegetation on bare soil", "nir red",
             lambda b: 1.5 * (b["nir"] - b["red"]) / (b["nir"] + b["red"] + 0.5)),
    "NDWI": ("open water (McFeeters)", "green nir", lambda b: _nd(b["green"], b["nir"])),
    "NDMI": ("water in the leaves (Gao)", "nir swir1", lambda b: _nd(b["nir"], b["swir1"])),
    "MNDWI": ("open water, also near buildings", "green swir1", lambda b: _nd(b["green"], b["swir1"])),
    "NBR": ("burned area", "nir swir2", lambda b: _nd(b["nir"], b["swir2"])),
    "ExG": ("greenness from RGB", "green red blue",
            lambda b: (2 * b["green"] - b["red"] - b["blue"]) / (b["red"] + b["green"] + b["blue"])),
    "VARI": ("greenness from RGB, less sensitive to haze", "green red blue",
             lambda b: (b["green"] - b["red"]) / (b["green"] + b["red"] - b["blue"])),
}
NEED_REFLECTANCE = {"EVI", "EVI2", "SAVI"}

# Key and Benson (2006), Landscape Assessment, USDA RMRS-GTR-164-CD, table LA-2: class n reaches from LIMITS[n - 1] to
# LIMITS[n]. Beyond the outer limits they expect clouds or shifted images, not fire.
LIMITS = (-0.55, -0.25, -0.1, 0.1, 0.27, 0.44, 0.66, 1.35)
SEVERITY = {1: ("Regrowth, high", "#1b7837"), 2: ("Regrowth, low", "#7fbf7b"), 3: ("Unburned", "#d9d9d9"),
            4: ("Low severity", "#ffeda0"), 5: ("Moderate-low severity", "#feb24c"),
            6: ("Moderate-high severity", "#f03b20"), 7: ("High severity", "#7a0177"),
            8: ("Not plausible (cloud, shadow, shifted images)", "#4d4d4d")}
BURNED = (4, 5, 6, 7)

# What can be masked, with the Sentinel-2 SCL classes (https://sentiwiki.copernicus.eu/web/s2-processing) and the
# Landsat QA_PIXEL bits (https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands)
CLOUD_KINDS = {"Clouds": ((8, 9), (1, 3)), "Cloud shadows": ((3,), (4,)), "Thin clouds (cirrus)": ((10,), (2,)),
               "Snow and ice": ((11,), (5,))}


def read_data(raster, bands, tile):
    """
    (values, valid) of a tile, values as float32 (bands, rows, columns). A pixel with 0 in all of several bands is
    empty: satellite products and most mosaics mark missing data like that, often without saying so in the file.
    """
    window = tile.x, tile.y, tile.w, tile.h
    values, valid = raster.read(bands, *window), raster.mask(bands, *window)
    if len(bands) > 1:
        valid &= (values != 0).any(axis=0)
    return values, valid


def value_range(raster, bands):
    """(low, high): 1st percentile of the darkest and 99th of the brightest band, from a thinned-out reading."""
    size, low, high = dict(buf_xsize=min(raster.width, 500), buf_ysize=min(raster.height, 500)), [], []
    for number in bands:
        band = raster.ds.GetRasterBand(number)
        data = band.ReadAsArray(**size)
        data = data[(band.GetMaskBand().ReadAsArray(**size) > 0) & np.isfinite(data) & (data != 0)]
        if data.size:
            low.append(np.percentile(data, 1))
            high.append(np.percentile(data, 99))
    if not low:
        raise ValueError(f"'{raster.path}' holds no data in the bands {', '.join(map(str, bands))}.")
    return float(min(low)), float(max(high))


def likely_scale(low, high):
    """
    Key of SCALES that fits the result of value_range(). Zero reflectance is 7273 in Landsat and 1000 in new Sentinel-2
    files, so their darkest pixels stay near those values. A scene without any dark pixel (snow, desert) can mislead it.
    """
    return AS_IS if high <= 255 else LANDSAT if low >= 6500 else SENTINEL2 if low >= 900 else HARMONIZED


def _reflectance(values, scale):
    """Noise can push dark pixels below zero; at 0 a normalised difference stays between -1 and 1."""
    return np.maximum(values * np.float32(scale[0]) + np.float32(scale[1]), 0)


def calculate(path, out_path, names, bands, scale, feedback=Feedback()):
    """Write one band per index in names. bands maps blue, green, red, nir, swir1 and swir2 to band numbers."""
    raster = Raster(path)
    roles = sorted({role for name in names for role in INDICES[name][1].split()})
    numbers = [bands[role] for role in roles]
    with tiled_output(out_path, raster, len(names), gdal.GDT_Float32, NODATA, feedback) as out:
        for i, name in enumerate(names):
            out.GetRasterBand(i + 1).SetDescription(name)
        tiles = raster.tiles()
        for n, tile in enumerate(tiles):
            step(feedback, n, len(tiles))
            values, valid = read_data(raster, numbers, tile)
            colours = dict(zip(roles, _reflectance(values, scale)))
            for i, name in enumerate(names):
                with np.errstate(divide="ignore", invalid="ignore"):
                    index = INDICES[name][2](colours)
                index[~valid | ~np.isfinite(index)] = NODATA
                out.GetRasterBand(i + 1).WriteArray(index, tile.x, tile.y)


def burn_severity(before, after, change_path, class_path, bands, scales, feedback=Feedback(), green=None,
                  unburned=()):
    """
    Write dNBR = NBR before - NBR after, with RBR = dNBR / (NBR before + 1.001) (Parks et al. 2014) as second band, and
    the severity classes. bands are the numbers of near infrared and short-wave infrared 2, or one band that holds NBR.
    scales has one (scale, offset) per image.

    green is the number of the green band: cells with (green - SWIR2) / (green + SWIR2) above 0 in either image are
    open water (the MNDWI of Xu 2006, with SWIR2) and get no data, because a shore that dries out looks like a burn.
    unburned holds WKB polygons, in the CRS of `before`, of land that did not burn: their mean dNBR, the change from
    season and weather, is taken off every cell (the "dNBR offset" of Key 2006 and Parks et al. 2018).

    Returns (hectares per class, {"offset": taken off, "water_ha": left out as water}).
    """
    first, second = Raster(before), Raster(after)
    if not first.same_grid(second) or first.wkt != second.wkt:
        second = first.aligned(after)
    tiles, offset, water = first.tiles(), 0.0, 0
    if unburned:
        inside, total, count = rasterize(unburned, first) > 0, 0.0, 0
        for tile in tiles:
            old, new, valid, _ = _dnbr(first, second, bands, scales, green, tile)
            use = valid & inside[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w]
            total, count = total + (old - new)[use].sum(), count + use.sum()
        if not count:
            raise ValueError("There are no valid pixels in the unburned area. Draw it inside both images.")
        offset = float(total / count)
    with tiled_output(change_path, first, 2, gdal.GDT_Float32, NODATA, feedback, after, class_path) as change, \
            tiled_output(class_path, first, 1, gdal.GDT_Byte, 0, feedback, after) as classes:
        for i, name in enumerate(("dNBR", "RBR")):
            change.GetRasterBand(i + 1).SetDescription(name)
        counts = np.zeros(9, int)
        for n, tile in enumerate(tiles):
            step(feedback, n, len(tiles))
            old, new, valid, wet = _dnbr(first, second, bands, scales, green, tile)
            water += wet.sum()
            dnbr = np.where(valid, old - new - offset, NODATA)
            severity = np.digitize(dnbr, LIMITS)
            severity[severity == 0] = 8
            severity[~valid] = 0
            counts += np.bincount(severity.ravel(), minlength=9)
            change.GetRasterBand(1).WriteArray(dnbr.astype(np.float32), tile.x, tile.y)
            rbr = np.where(valid, dnbr / (old + 1.001), NODATA)
            change.GetRasterBand(2).WriteArray(rbr.astype(np.float32), tile.x, tile.y)
            classes.GetRasterBand(1).WriteArray(severity.astype(np.uint8), tile.x, tile.y)
        if not counts[1:].any():
            raise ValueError("The two images have no valid pixels in common. Check that they show the same place.")
    return ({value: float(counts[value] * first.cell_ha) for value in SEVERITY},
            {"offset": offset, "water_ha": float(water * first.cell_ha)})


def _dnbr(first, second, bands, scales, green, tile):
    """(NBR before, NBR after, valid in both and not water, water that was left out) of one tile."""
    (old, valid), (new, valid_new) = (_nbr(r, bands, tile, s) for r, s in zip((first, second), scales))
    valid &= valid_new
    wet = np.zeros(valid.shape, bool)
    if green:
        for r, scale in zip((first, second), scales):
            values, known = read_data(r, (green, bands[-1]), tile)
            level, swir = _reflectance(values, scale)
            wet |= known & (level > swir)
        wet &= valid
    return old, new, valid & ~wet, wet


def _nbr(raster, bands, tile, scale):
    """(NBR, valid); NBR is 0 where it is not valid."""
    values, valid = read_data(raster, bands, tile)
    if len(bands) == 1:
        nbr = values[0]
        if valid.any() and np.abs(nbr[valid]).max() > 1.01:
            raise ValueError(f"'{raster.path}' does not hold NBR: the values are not between -1 and 1.")
    else:
        with np.errstate(divide="ignore", invalid="ignore"):
            nbr = _nd(*_reflectance(values, scale))
        valid &= np.isfinite(nbr)
    return np.where(valid, nbr, 0), valid


def mask_clouds(path, quality_path, out_path, landsat, kinds, feedback=Feedback()):
    """
    Copy the image with the chosen kinds (keys of CLOUD_KINDS) set to NoData. The quality raster may have another pixel
    size or CRS. Fill and defective pixels always go. Returns (share of the image that was masked, NoData value).
    """
    raster = Raster(path)
    quality = raster.aligned(quality_path)
    codes = [code for kind in kinds for code in CLOUD_KINDS[kind][landsat]]
    highest = value_range(quality, (1,))[1]
    if (highest > 11) != landsat:
        raise ValueError("The quality raster does not fit its type: scene classification (SCL) has the values 0 to 11, "
                         f"QA_PIXEL has larger ones. This raster goes up to {highest:.0f}.")
    source = raster.ds.GetRasterBand(1)
    nodata = source.GetNoDataValue()
    if nodata is None:
        nodata = 0 if source.DataType in (gdal.GDT_Byte, gdal.GDT_UInt16, gdal.GDT_UInt32) else NODATA
    with tiled_output(out_path, raster, raster.count, source.DataType, nodata, feedback, quality_path) as out:
        for i in range(1, raster.count + 1):  # names, and the scale that some files carry
            a, b = raster.ds.GetRasterBand(i), out.GetRasterBand(i)
            b.SetDescription(a.GetDescription())
            b.SetColorInterpretation(a.GetColorInterpretation())
            if a.GetScale() is not None:
                b.SetScale(a.GetScale())
                b.SetOffset(a.GetOffset() or 0)
        del b  # release the last output band before closing the dataset
        seen = masked = 0
        tiles = raster.tiles()
        for n, tile in enumerate(tiles):
            step(feedback, n, len(tiles))
            window = tile.x, tile.y, tile.w, tile.h
            code = quality.read((1,), *window, dtype=np.uint16)[0]
            if landsat:
                bad = (code == 0) | (code & sum(1 << bit for bit in {0, *codes}) != 0)
            else:
                bad = np.isin(code, [0, 1, *codes])
            valid = raster.mask((1,), *window)
            seen, masked = seen + valid.sum(), masked + (valid & bad).sum()
            for i in range(1, raster.count + 1):
                data = raster.ds.GetRasterBand(i).ReadAsArray(*window)
                data[bad] = nodata
                out.GetRasterBand(i).WriteArray(data, tile.x, tile.y)
    return masked / max(seen, 1), nodata
