"""
RustGIS process plugin (ABI 1): one request as a JSON line on stdin, the answer as the last line on stdout.

The calculation is forestry_toolkit/core: the copy beside this file in a package, the repository when run from source.
Rasters are read with rasterio, so neither QGIS nor its Python is needed.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "forestry_toolkit").is_dir() else HERE.parents[1]))
SHORTEST_M = 30.0  # the default of the QGIS tool
WORKING_M = 1.0  # the pixel size the ridge widths were chosen at; finer images are averaged to it
BANDS = (1, 2, 3)
STANDS = ("Natural forest", "Oil palm or other regular plantation")  # as the QGIS tool


LANGUAGE = {}  # English text to the interface language: the i18n table of plugin.json, chosen for each request


def tr(text, **values):
    text = LANGUAGE.get(text, text)
    return text.format(**values) if values else text


def say(message):
    print(json.dumps(message), flush=True)


def rgb_reader(src, working_m):
    """
    (width, height, grid, metres, read) of an RGB image on pixels of about working_m metres; finer ones are averaged.

    grid is (west, north, pixel width, pixel height) in map units, the last negative for north up; metres the size of
    a pixel on the ground, (width, height). read(tile) gives (rgb, valid) of a padded window, rgb on a 0-255 scale.
    """
    import numpy as np
    from rasterio.enums import ColorInterp, MaskFlags, Resampling
    from rasterio.windows import Window

    from forestry_toolkit.core.common import metres_per_degree, not_collar, value_scale

    gt = src.transform
    if src.count < 3:
        raise ValueError(tr("Choose an RGB image with at least three bands."))
    if src.crs is None:
        raise ValueError(tr("The image has no coordinate reference system."))
    if gt.b or gt.d:
        raise ValueError(tr("This raster is rotated. Warp it to a north-up grid first."))
    if src.crs.is_geographic:
        mx, my = metres_per_degree(gt.f + gt.e * src.height / 2)
    else:
        mx = my = src.crs.linear_units_factor[1]
    width, height, fx, fy = src.width, src.height, 1.0, 1.0
    if working_m > abs(gt.a) * mx * 1.01:
        # Pixels of exactly this size from the top left corner, as GDAL makes them for the QGIS tools. GDAL rounds the
        # size; rounding down keeps every pixel inside the image, at the cost of up to one pixel at two edges.
        fx, fy = min(working_m / (abs(gt.a) * mx), src.width), min(working_m / (abs(gt.e) * my), src.height)
        width, height = max(1, int(src.width / fx + 1e-6)), max(1, int(src.height / fy + 1e-6))

    scale = 1.0
    if src.dtypes[0] != "uint8":
        step = max(1, int(max(width, height) / 512))
        shape = (max(1, height // step), max(1, width // step))
        scale = value_scale((src.read(b, out_shape=shape), src.nodatavals[b - 1]) for b in BANDS)
    alpha = src.count if src.colorinterp[-1] == ColorInterp.alpha else 0
    flags = [src.mask_flag_enums[b - 1] for b in BANDS]
    has_mask = bool(alpha) or any(f != [MaskFlags.all_valid] for f in flags)

    def read(tile):
        window = Window(tile.rx * fx, tile.ry * fy, tile.rw * fx, tile.rh * fy)
        shape = (tile.rh, tile.rw)
        rgb = src.read(BANDS, window=window, out_shape=(3, *shape), resampling=Resampling.average).astype(np.float32)
        valid = src.read(alpha, window=window, out_shape=shape) > 0 if alpha else np.ones(shape, bool)
        for band, flag in zip(BANDS, flags):
            if not {MaskFlags.all_valid, MaskFlags.alpha} & set(flag):
                valid &= src.read_masks(band, window=window, out_shape=shape) > 0
        valid &= np.isfinite(rgb).all(axis=0)
        rgb *= scale
        if not has_mask:
            valid &= not_collar(rgb)
        return rgb, valid

    grid = (gt.c, gt.f, gt.a * fx, gt.e * fy)
    return width, height, grid, (abs(gt.a) * fx * mx, abs(gt.e) * fy * my), read


def geotiff(params):
    """The chosen image, opened. A local GeoTIFF only: GDAL would also follow web addresses and virtual rasters."""
    import rasterio

    image = Path(params["image"])
    if not image.is_file():
        raise ValueError(tr("No such file: {path}", path=image))
    return rasterio.open(image, driver="GTiff")


def track_mask(src, contrast):
    """(mask, grid, metres): thin lines on a grid of about 1 m pixels; grid and metres as rgb_reader gives them."""
    import numpy as np

    from forestry_toolkit.core import ridge
    from forestry_toolkit.core.common import windows

    width, height, grid, (px_m, py_m), read = rgb_reader(src, WORKING_M)
    out = np.zeros((height, width), bool)
    tiles = windows(width, height, ridge.TILE, ridge.margin(px_m))
    for n, tile in enumerate(tiles):
        say({"progress": tr("Looking for thin lines {percent} %", percent=100 * n // len(tiles))})
        rgb, valid = read(tile)
        if not valid.any():
            continue
        line = ridge.lines(*rgb, valid, px_m, contrast)
        top, left = tile.y - tile.ry, tile.x - tile.rx
        out[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = line[top:top + tile.h, left:left + tile.w]
    return out, grid, (px_m, py_m)


def narrow_tracks(params):
    """Thin lines less green than their surroundings, as longitude and latitude."""
    import numpy as np
    from rasterio.warp import transform

    from forestry_toolkit.core import ridge
    from forestry_toolkit.core.skeleton import centre_lines, smooth

    with geotiff(params) as src:
        mask, (west, north, step_x, step_y), (px_m, py_m) = track_mask(
            src, float(params.get("contrast") or ridge.RIDGE_CONTRAST))
        cell = abs(step_x)
        bend = max(ridge.SMOOTH_M / px_m, 3) * cell
        features = []
        for n, line in enumerate(centre_lines(mask, SHORTEST_M, (py_m, px_m)), 1):
            x, y = west + (line[:, 1] + 0.5) * step_x, north + (line[:, 0] + 0.5) * step_y
            xy = smooth(np.column_stack((x, y)), cell, bend)
            # shortcut: metres from the pixel size, right for north-up rasters only; use geodesic length if that matters
            steps = np.diff(xy, axis=0) / np.abs([step_x, step_y]) * [px_m, py_m]
            lon, lat = transform(src.crs, "EPSG:4326", xy[:, 0].tolist(), xy[:, 1].tolist())
            features.append({
                "type": "Feature",
                "properties": {"road_id": n, "length_m": round(float(np.hypot(*steps.T).sum()), 2)},
                "geometry": {"type": "LineString",
                             "coordinates": [[round(a, 7), round(b, 7)] for a, b in zip(lon, lat)]},
            })
    return {"layers": [{"name": tr("Narrow tracks"), "geojson": {"type": "FeatureCollection", "features": features}}],
            "messages": [tr("{count} line(s). A draft: check every line against the image.", count=len(features))]}


def _number(params, name, default, low, high):
    value = params.get(name)
    if value in (None, ""):
        return default
    value = float(value)
    if not low <= value <= high:
        label = tr(name.replace("_", " ").capitalize())
        raise ValueError(tr("{name} must be from {low} to {high}.", name=label, low=low, high=high))
    return value


def count_trees(params):
    """Tree and palm crowns in an RGB orthophoto: the calculation of the QGIS tool treedetection."""
    from rasterio.warp import transform

    from forestry_toolkit.core import crowns
    from forestry_toolkit.core.common import windows

    stand = params.get("stand") or STANDS[0]
    if stand not in STANDS:
        raise ValueError(tr("Type of stand must be one of: {names}.", names=", ".join(map(tr, STANDS))))
    profile = crowns.PROFILES[("forest", "palm")[STANDS.index(stand)]]
    diameter = _number(params, "diameter", profile["diameter"], 0.3, 60)
    small = _number(params, "small", 0.0, 0, 60)
    exg = _number(params, "exg", profile["exg"], 0, 255)
    strength = _number(params, "strength", profile["strength"], 0, 255)
    sizes, working_m = crowns.working_sizes(diameter, small)
    with geotiff(params) as src:
        width, height, (west, north, step_x, step_y), (px_m, _), read = rgb_reader(src, working_m)
        tiles = windows(width, height, 1024, crowns.margin(sizes, px_m))
        parts = []
        for n, tile in enumerate(tiles):
            say({"progress": tr("Looking for crowns {percent} %", percent=100 * n // len(tiles))})
            rgb, valid = read(tile)
            parts += crowns.tile_peaks(*rgb, valid, tile, width, height, px_m, sizes, diameter, exg, strength,
                                       profile["density"])
        col, row, score, size = crowns.merge(parts, px_m)
        lon, lat = [], []
        if len(col):
            lon, lat = transform(src.crs, "EPSG:4326", (west + (col + 0.5) * step_x).tolist(),
                                 (north + (row + 0.5) * step_y).tolist())
    features = [{"type": "Feature",
                 "properties": {"tree_id": n, "crown_r_m": round(float(d) / 2, 2), "score": round(float(v), 3),
                                "method": "exg"},
                 "geometry": {"type": "Point", "coordinates": [round(x, 7), round(y, 7)]}}
                for n, (x, y, d, v) in enumerate(zip(lon, lat, size, score), 1)]
    return {"layers": [{"name": tr("Trees"), "geojson": {"type": "FeatureCollection", "features": features}}],
            "messages": [tr("Trees found: {count}. A draft count: check it against the image before you use it.",
                         count=len(features))]}


def plantation_rows(params, layers):
    """Planting rows and empty positions from tree points: the calculation of the QGIS tool treerows."""
    import numpy as np
    from rasterio.warp import transform

    from forestry_toolkit.core import plantation
    from forestry_toolkit.core.coords import utm_epsg

    azimuth = _number(params, "azimuth", None, 0, 360)
    max_gap = int(_number(params, "max_gap", 2, 1, 10))
    min_trees = int(_number(params, "min_trees", 3, 2, 100))
    shapes = [f.get("geometry") for f in layers.get(params.get("trees"), {}).get("features", [])]
    shapes = [g for g in shapes if g]
    if not shapes or any(g["type"] != "Point" for g in shapes):
        raise ValueError(tr("Choose a point layer with one point for every tree."))
    lon, lat = zip(*[g["coordinates"][:2] for g in shapes])  # RustGIS sends longitude and latitude
    zone = f"EPSG:{utm_epsg((min(lon) + max(lon)) / 2, (min(lat) + max(lat)) / 2)}"
    points = np.column_stack(transform("EPSG:4326", zone, lon, lat))
    found = plantation.rows_and_gaps(points, azimuth, max_gap, min_trees)

    def degrees(xy):
        x, y = transform(zone, "EPSG:4326", [float(v) for v in xy[:, 0]], [float(v) for v in xy[:, 1]])
        return [[round(a, 7), round(b, 7)] for a, b in zip(x, y)]

    def collection(features):
        return {"type": "FeatureCollection",
                "features": [{"type": "Feature", "geometry": g, "properties": p} for g, p in features]}

    lost = np.bincount(found["missing_row"], minlength=len(found["rows"]))
    rows = []
    for n, chain in enumerate(found["rows"]):
        line = points[chain]
        dx, dy = line[-1] - line[0]
        # shortcut: length in the UTM plane, within 0.1 % of the ellipsoidal length that QGIS reports
        length = float(np.hypot(*np.diff(line, axis=0).T).sum())
        rows.append(({"type": "LineString", "coordinates": degrees(line)},
                     {"row_id": n + 1, "trees": len(chain), "missing": int(lost[n]), "length_m": round(length, 2),
                      "azimuth": round(float(np.degrees(np.arctan2(dx, dy))) % 180, 1)}))
    spots = degrees(found["missing"]) if len(found["missing"]) else []
    gaps = [({"type": "Point", "coordinates": xy}, {"row_id": int(n) + 1, "status": "empty position candidate"})
            for xy, n in zip(spots, found["missing_row"])]
    count, empty = len(points), len(gaps)

    def finite(value, digits):  # one row of trees has no distance between rows
        return round(float(value), digits) if np.isfinite(value) else None

    summary = {"pattern": found["shape"], "trees": count, "missing": empty,
               "stand_pct": round(100 * count / (count + empty), 1), "rows": len(rows),
               "in_row_m": round(found["spacing"], 2), "between_m": finite(found["across"], 2),
               "plan_ha": finite(found["per_ha"], 1)}
    messages = [tr("{count} trees in {rows} rows, {empty} empty positions. Candidates: check them in the field.",
                   count=count, rows=len(rows), empty=empty)]
    if found["in_rows"] < 0.6:
        messages.append(tr("Only {share} of the trees stand in rows: do not rely on the missing trees.",
                           share=f"{found['in_rows']:.0%}"))
    return {"layers": [{"name": tr("Planting rows"), "geojson": collection(rows)},
                       {"name": tr("Missing trees"), "geojson": collection(gaps)}],
            "tables": [{"name": tr("Planting summary"), "geojson": collection([(None, summary)])}],
            "messages": messages}


TOOLS = {"narrow-tracks": lambda request: narrow_tracks(request["params"]),
         "count-trees": lambda request: count_trees(request["params"]),
         "plantation-rows": lambda request: plantation_rows(request["params"], request.get("layers") or {})}


def main():
    try:
        request = json.loads(sys.stdin.readline())
        texts = json.loads((HERE / "plugin.json").read_text(encoding="utf-8"))["i18n"]
        LANGUAGE.clear()
        LANGUAGE.update(texts.get(request.get("lang"), {}))
        run = TOOLS.get(request.get("id"))
        if not run:
            raise ValueError(tr("Unknown tool."))
        say({"ok": run(request)})
    except Exception as error:  # the protocol wants every failure as an answer
        say({"error": tr(str(error)) if str(error) in LANGUAGE else str(error) or type(error).__name__})


if __name__ == "__main__":
    main()
