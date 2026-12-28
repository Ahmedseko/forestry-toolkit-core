"""
python-qgis validate_roads.py FOLDER: road extraction against OpenStreetMap roads on public orthophotos.

Images: OpenAerialMap, CC BY 4.0. Reference: highway = track, unclassified or service, (c) OpenStreetMap contributors,
ODbL, read once through the Overpass API and kept in FOLDER (outside the repository). The map is not complete, so the
correctness is a lower bound; compare methods, not absolute values. A point within 10 m of the other side counts.

Areas with an even number were used to choose the settings of the thin-line method ("development"); those with an odd
number were looked at once, after the choice ("test").
"""
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from osgeo import gdal, ogr, osr  # noqa: E402

from forestry_toolkit.core import clearing, roads  # noqa: E402
from forestry_toolkit.core.skeleton import centre_lines  # noqa: E402

gdal.UseExceptions()
SIDE = 800.0  # metres
ROOT = "https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/"
# name, position of the area's centre as fraction of the image width and height, image
AREAS = [
    ("area00", 0.51485, 0.51721, ROOT + "6a15c5c01dd5516785b7fe6f/3/6a15c5c01dd5516785b7fe76.tif"),
    ("area01", 0.61160, 0.44773, ROOT + "6a2be15c5d8297668f095ba6/0/6a2be15c5d8297668f095ba7.tif"),
    ("area02", 0.40206, 0.30319, ROOT + "6a6782bea82ed85eb6b28c07/0/6a6782bea82ed85eb6b28c08.tif"),
    ("area03", 0.40690, 0.68333, ROOT + "6a6f12b7d40172557fd31ac2/0/6a6f12b7d40172557fd31ac7.tif"),
    ("area04", 0.54485, 0.39687, ROOT + "6aa330600c4b534a143addcb/0/6aa330600c4b534a143addcc.tif"),
    ("area05", 0.41573, 0.61282, ROOT + "6a2a92cd8eafd669531b37bb/0/6a2a92cd8eafd669531b37bc.tif"),
    ("area06", 0.33817, 0.28375, ROOT + "6a3a1524422c88a4494c5da4/0/6a3a1524422c88a4494c5da5.tif"),
    ("area07", 0.62198, 0.12465,
     "https://oin-hotosm-temp.s3.amazonaws.com/5c645514eaa5bc0007eea42d/0/5c645514eaa5bc0007eea42e.tif"),
    ("area08", 0.31627, 0.69952, ROOT + "6a82fe4909bfcbdf0ea094f2/0/6a82fe4909bfcbdf0ea094f3.tif"),
    ("area09", 0.91915, 0.70044, ROOT + "6ac27381f62a20dbb293bb68/0/6ac27381f62a20dbb293bb69.tif"),
    ("area10", 0.58286, 0.54325, ROOT + "6aa74b970cae3ffd4298cb61/0/6aa74b970cae3ffd4298cb62.tif"),
]


def spatial(epsg=None, wkt=None):
    s = osr.SpatialReference(wkt) if wkt else osr.SpatialReference()
    if epsg:
        s.ImportFromEPSG(epsg)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def prepare(folder, name, fx, fy, url):
    """The 800 m image at 0.5 m and the mapped roads in it, in the UTM zone of the place. Kept when already there."""
    image, mapped = folder / f"{name}.tif", folder / f"{name}.json"
    if image.exists() and mapped.exists():
        return
    source = gdal.Open("/vsicurl/" + url)
    gt, own, wgs = source.GetGeoTransform(), spatial(wkt=source.GetProjection()), spatial(4326)
    x, y = gt[0] + fx * source.RasterXSize * gt[1], gt[3] + fy * source.RasterYSize * gt[5]
    lon, lat, _ = osr.CoordinateTransformation(own, wgs).TransformPoint(x, y)
    utm = spatial((32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1)
    x, y, _ = osr.CoordinateTransformation(wgs, utm).TransformPoint(lon, lat)
    bounds = (x - SIDE / 2, y - SIDE / 2, x + SIDE / 2, y + SIDE / 2)
    gdal.Warp(str(image), source, dstSRS=utm.ExportToWkt(), xRes=0.5, yRes=0.5, outputBounds=bounds,
              resampleAlg="average", dstAlpha=True, creationOptions=["COMPRESS=DEFLATE"])
    back = osr.CoordinateTransformation(utm, wgs)
    corners = [back.TransformPoint(a, b)[:2] for a in bounds[0::2] for b in bounds[1::2]]
    (w, s), (e, n) = np.min(corners, axis=0), np.max(corners, axis=0)
    query = f'[out:json][timeout:60];way["highway"~"^(track|unclassified|service)$"]({s},{w},{n},{e});out geom;'
    request = urllib.request.Request("https://overpass-api.de/api/interpreter",
                                     data=urllib.parse.urlencode({"data": query}).encode(),
                                     headers={"User-Agent": "forestry-toolkit-benchmark"})
    with urllib.request.urlopen(request, timeout=120) as answer:  # nosec B310  # fixed https address
        ways = json.load(answer)["elements"]
    box = ogr.CreateGeometryFromWkt("POLYGON(({0} {1},{2} {1},{2} {3},{0} {3},{0} {1}))".format(*bounds))
    move, lines = osr.CoordinateTransformation(wgs, utm), []
    for way in ways:
        line = ogr.Geometry(ogr.wkbLineString)
        for p in way["geometry"]:
            line.AddPoint_2D(*move.TransformPoint(p["lon"], p["lat"])[:2])
        part = line.Intersection(box)
        for piece in [part.GetGeometryRef(k) for k in range(part.GetGeometryCount())] or [part]:
            if piece.GetGeometryName() == "LINESTRING" and piece.Length() > 0:
                lines.append([piece.GetPoint_2D(i) for i in range(piece.GetPointCount())])
    mapped.write_text(json.dumps(lines))


def dense(lines):
    """Points every metre along the lines."""
    out = [np.zeros((0, 2))]
    for line in lines:
        line = np.asarray(line, float)
        for a, b in zip(line[:-1], line[1:]):
            n = max(1, int(np.hypot(*(b - a))))
            out.append(a + (b - a) * (np.arange(n) + 0.5)[:, None] / n)
    return np.vstack(out)


def surface(open_m, gsd):
    return lambda path: clearing.bare_ground(path, roads.ROAD_EXG, open_m, clearing.CLOSE_M, None, gsd)


METHODS = {"surface (default)": surface(roads.ROAD_OPEN_M, 1.0), "surface, open 2 m, 0.5 m": surface(2.0, 0.5),
           "thin lines": roads.ridge_mask}


def lines_of(path, method):
    mask, grid = METHODS[method](str(path))
    found = centre_lines(mask > 0, 30.0, (grid.py_m, grid.px_m))
    return [np.column_stack(grid.xy(line[:, 1], line[:, 0])) for line in found]


def reference(folder, name):
    """Mapped roads where the image has pixels: a road outside the picture cannot be found."""
    truth = dense(json.loads((folder / f"{name}.json").read_text()))
    d = gdal.Open(str(folder / f"{name}.tif"))
    gt, alpha = d.GetGeoTransform(), d.GetRasterBand(d.RasterCount).ReadAsArray()
    col = np.clip(((truth[:, 0] - gt[0]) / gt[1]).astype(int), 0, d.RasterXSize - 1)
    row = np.clip(((truth[:, 1] - gt[3]) / gt[5]).astype(int), 0, d.RasterYSize - 1)
    return truth[alpha[row, col] > 0]


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, *rest in AREAS:
        prepare(folder, name, *rest)
    for half, first in (("development", 0), ("test", 1)):
        names = [name for name, *_ in AREAS[first::2]]
        print(f"{half}: {len(names)} areas")
        for method in METHODS:
            total = np.zeros(4)  # found points, found near a road, road points, road points near a found line
            for name in names:
                truth, found = reference(folder, name), dense(lines_of(folder / f"{name}.tif", method))
                if len(found) and len(truth):
                    total += (len(found), (cKDTree(truth).query(found)[0] <= 10).sum(), len(truth),
                              (cKDTree(found).query(truth)[0] <= 10).sum())
                else:
                    total += (len(found), 0, len(truth), 0)
            correct, complete = total[1] / max(total[0], 1), total[3] / max(total[2], 1)
            print(f"  {method:<26} completeness={complete:.3f} correctness={correct:.3f} "
                  f"F1={2 * correct * complete / max(correct + complete, 1e-9):.3f} extracted_km={total[0] / 1000:.1f}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
