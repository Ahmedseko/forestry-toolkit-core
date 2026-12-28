"""
RustGIS process plugin (ABI 1): one request as a JSON line on stdin, the answer as the last line on stdout.

The calculation is forestry_toolkit/core, imported from the repository this folder sits in: nothing is copied.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
SHORTEST_M = 30.0  # the default of the QGIS tool


def say(message):
    print(json.dumps(message), flush=True)


def narrow_tracks(params):
    """Thin lines less green than their surroundings, as longitude and latitude."""
    import numpy as np
    from osgeo import osr

    from forestry_toolkit.core import roads
    from forestry_toolkit.core.skeleton import centre_lines, smooth

    say({"progress": "Looking for thin lines"})
    mask, raster = roads.ridge_mask(params["image"], float(params.get("contrast") or roads.RIDGE_CONTRAST))
    source, target = osr.SpatialReference(), osr.SpatialReference()
    if not raster.ds.GetProjection():
        raise ValueError("The image has no coordinate reference system.")
    source.ImportFromWkt(raster.ds.GetProjection())
    target.ImportFromEPSG(4326)
    for reference in (source, target):
        reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_degrees = osr.CoordinateTransformation(source, target)
    cell = abs(raster.gt[1])
    bend = max(roads.SMOOTH_M / raster.px_m, 3) * cell
    features = []
    for n, line in enumerate(centre_lines(mask > 0, SHORTEST_M, (raster.py_m, raster.px_m)), 1):
        xy = smooth(np.column_stack(raster.xy(line[:, 1], line[:, 0])), cell, bend)
        # shortcut: metres from the pixel size, right for north-up rasters only; use geodesic length if that matters
        steps = np.diff(xy, axis=0) / np.abs([raster.gt[1], raster.gt[5]]) * [raster.px_m, raster.py_m]
        features.append({
            "type": "Feature",
            "properties": {"road_id": n, "length_m": round(float(np.hypot(*steps.T).sum()), 2)},
            "geometry": {"type": "LineString", "coordinates": [
                [round(x, 7), round(y, 7)] for x, y, *_ in to_degrees.TransformPoints(xy.tolist())]},
        })
    return {"layers": [{"name": "Narrow tracks", "geojson": {"type": "FeatureCollection", "features": features}}],
            "messages": [f"{len(features)} line(s). A draft: check every line against the image."]}


def main():
    try:
        request = json.loads(sys.stdin.readline())
        if request.get("id") != "narrow-tracks":
            raise ValueError("Unknown tool.")
        say({"ok": narrow_tracks(request["params"])})
    except Exception as error:  # the protocol wants every failure as an answer
        say({"error": str(error) or type(error).__name__})


if __name__ == "__main__":
    main()
