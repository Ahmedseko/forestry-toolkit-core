"""
python-qgis validate_change.py FOLDER: burn severity and vegetation change on Sentinel-2 pairs whose answer is known
to be "nothing happened", next to one real fire.

Data: contains modified Copernicus Sentinel data, L2A from Earth Search on AWS, kept in FOLDER (outside the
repository). Each window is 5 x 5 km. Clouds, shadows, cirrus and snow are removed with the scene classification
before the tools run. The "reference area" is the north-west 1 x 1 km of the window: it stands for the area that a user
knows to be unchanged, so it is used only on the pairs where nothing happened. (On the fire pair that square burned,
and taking "its change" off would halve the burned area; the tool warns when the offset is larger than 0.1.)
"""
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from osgeo import gdal, ogr, osr  # noqa: E402

from forestry_toolkit.core import change, indices  # noqa: E402

gdal.UseExceptions()
SEARCH = "https://earth-search.aws.element84.com/v1/search"
BANDS = ("blue", "green", "red", "nir", "swir22", "scl")  # band 1 to 6 of the files
SITES = {"fire": (-120.95, 40.12), "beech": (10.45, 51.08)}  # a 2021 wildfire in California; Hainich forest, Germany
PERIODS = {  # site and label: (from, to)
    "fire 2019-06": ("2019-06-01", "2019-07-10"), "fire 2020-06": ("2020-06-01", "2020-07-10"),
    "fire 2020-10": ("2020-09-25", "2020-10-31"), "fire 2021-06": ("2021-06-01", "2021-07-10"),
    "fire 2021-10": ("2021-09-25", "2021-10-31"), "beech 2020-07": ("2020-07-01", "2020-08-20"),
    "beech 2022-06": ("2022-06-01", "2022-07-15"), "beech 2020-10": ("2020-10-01", "2020-11-05"),
}
PAIRS = [  # before, after, what happened
    ("fire 2021-06", "fire 2021-10", "a wildfire"),
    ("fire 2019-06", "fire 2020-06", "nothing, same season"),
    ("fire 2020-06", "fire 2020-10", "nothing, summer to autumn"),
    ("beech 2020-07", "beech 2022-06", "nothing, same season"),
    ("beech 2020-07", "beech 2020-10", "leaf fall only"),
]


def window(folder, label):
    path = folder / (label.replace(" ", "_") + ".tif")
    if path.exists():
        return path
    lon, lat = SITES[label.split()[0]]
    first, last = PERIODS[label]
    body = {"collections": ["sentinel-2-l2a"], "intersects": {"type": "Point", "coordinates": [lon, lat]},
            "datetime": f"{first}T00:00:00Z/{last}T23:59:59Z", "limit": 100, "query": {"eo:cloud_cover": {"lt": 20}}}
    request = urllib.request.Request(SEARCH, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as answer:  # nosec B310  # fixed https address
        items = sorted(json.load(answer)["features"], key=lambda f: f["properties"]["eo:cloud_cover"])
    for item in items[:8]:
        zone = item["properties"].get("proj:epsg") or int(item["properties"]["proj:code"].split(":")[1])
        wgs, utm = osr.SpatialReference(), osr.SpatialReference()
        wgs.ImportFromEPSG(4326)
        wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        utm.ImportFromEPSG(zone)
        x, y, _ = osr.CoordinateTransformation(wgs, utm).TransformPoint(lon, lat)
        x, y = round(x / 20) * 20, round(y / 20) * 20
        layers = []
        for band in BANDS:
            asset = item["assets"][band]
            view = gdal.Warp("", "/vsicurl/" + asset["href"], format="MEM",
                             outputBounds=(x - 2560, y - 2560, x + 2560, y + 2560), xRes=10, yRes=10)
            values = view.ReadAsArray().astype("float32")
            if band != "scl":
                info = (asset.get("raster:bands") or [{}])[0]
                offset = 0.0 if item["properties"].get("earthsearch:boa_offset_applied") else info.get("offset", 0.0)
                values = values * info.get("scale", 0.0001) + offset
            layers.append((view, values))
        if (layers[2][1] <= 0).mean() > 0.01:  # edge of the swath
            continue
        out = gdal.GetDriverByName("GTiff").Create(str(path), 512, 512, len(BANDS), gdal.GDT_Float32)
        out.SetGeoTransform(layers[0][0].GetGeoTransform())
        out.SetProjection(layers[0][0].GetProjection())
        for i, (_, values) in enumerate(layers, 1):
            out.GetRasterBand(i).WriteArray(values)
        out = None
        print(f"{label}: scene of {item['properties']['datetime'][:10]}")
        return path
    raise RuntimeError(f"no usable scene for {label}")


def masked(folder, label):
    """The stack with cloud, shadow, cirrus, snow and unusable pixels as NoData."""
    source = gdal.Open(str(window(folder, label)))
    values = source.ReadAsArray()
    values[:5, np.isin(values[5].round(), (0, 1, 3, 8, 9, 10, 11))] = -9999
    path = str(folder / (label.replace(" ", "_") + "_masked.tif"))
    out = gdal.GetDriverByName("GTiff").CreateCopy(path, source)
    for i in range(5):
        out.GetRasterBand(i + 1).WriteArray(values[i])
        out.GetRasterBand(i + 1).SetNoDataValue(-9999)
    out = None
    return path, values


def ndvi(folder, label, values, pair):
    red, nir = values[2], values[3]
    with np.errstate(divide="ignore", invalid="ignore"):
        index = np.where((red != -9999) & (nir != -9999), (nir - red) / (nir + red), -9999)
    path = str(folder / f"{label.replace(' ', '_')}_ndvi{pair}.tif")  # the last pair may still hold the file open
    like = gdal.Open(str(folder / (label.replace(" ", "_") + ".tif")))
    out = gdal.GetDriverByName("GTiff").Create(path, 512, 512, 1, gdal.GDT_Float32)
    out.SetGeoTransform(like.GetGeoTransform())
    out.SetProjection(like.GetProjection())
    out.GetRasterBand(1).SetNoDataValue(-9999)
    out.GetRasterBand(1).WriteArray(np.nan_to_num(index, nan=-9999))
    out = None
    return path


def corner(path):
    """WKB of the north-west 1 x 1 km."""
    x0, px, _, y0, _, _ = gdal.Open(path).GetGeoTransform()
    x1, y1 = x0 + 100 * px, y0 - 100 * px
    return bytes(ogr.CreateGeometryFromWkt(f"POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))")
                 .ExportToWkb())


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    scales = [(1.0, 0.0)] * 2
    for pair, (before, after, truth) in enumerate(PAIRS):
        (first, a), (second, b) = masked(folder, before), masked(folder, after)
        print(f"{before} -> {after} ({truth})")
        water = (a[5].round() == 6) | (b[5].round() == 6)  # the scene classification, not the tool's own water test
        area = corner(first)
        quiet = truth != "a wildfire"
        for label, extra in (("as in 0.1.1", {}), ("water left out", {"green": 2}),
                             *([("water out, offset", {"green": 2, "unburned": [area]})] if quiet else [])):
            out, classes = str(folder / "dnbr.tif"), str(folder / "classes.tif")
            hectares, facts = indices.burn_severity(first, second, out, classes, (4, 5), scales, **extra)
            found = gdal.Open(classes).ReadAsArray()
            burned = np.isin(found, indices.BURNED)
            total = sum(hectares.values())
            print(f"  burn, {label:<18} burned={100 * sum(hectares[v] for v in indices.BURNED) / total:5.1f} % "
                  f"burned on SCL water={burned[water].sum() / 100:6.1f} ha offset={facts['offset']:+.3f}")
        indexes = ndvi(folder, before, a, pair), ndvi(folder, after, b, pair)
        for label, extra in (("as in 0.1.1", {}), *([("unchanged area", {"unchanged": [area]})] if quiet else [])):
            _, _, facts = change.difference(*indexes, 0.2, **extra)
            total = facts["loss_ha"] + facts["stable_ha"] + facts["gain_ha"]
            print(f"  NDVI change, {label:<14} loss={100 * facts['loss_ha'] / total:5.1f} % "
                  f"gain={100 * facts['gain_ha'] / total:5.1f} % offset={facts['offset']:+.3f}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
