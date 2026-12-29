"""
python-qgis validate_neon.py FOLDER: tree detection and canopy gaps against the NeonTreeEvaluation plots that
fetch_neon.py wrote to FOLDER.

Trees: a detection inside an annotated crown box counts once. Gaps: the reference is LiDAR canopy height below 2 m
(Brokaw 1982 counts an opening that reaches down to 2 m), both sides without openings under 20 m2.

The sites are split before any tuning: every second site in alphabetical order is "test" and must not steer a change.
"0.1.1" runs the same code without the texture requirement that came after that release.
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from osgeo import gdal  # noqa: E402

from forestry_toolkit.core import crowns as detector, landscape, trees  # noqa: E402

gdal.UseExceptions()
CURRENT = landscape.textured


def site(name):
    return re.search(r"(?<![A-Z])[A-Z]{4}(?![A-Z])", name).group(0)


def boxes(path):
    return np.array([[float(o.find("bndbox").find(k).text) for k in ("xmin", "ymin", "xmax", "ymax")]
                     for o in ET.parse(path).getroot().iter("object")]).reshape(-1, 4)  # nosec B314  # expat limits entities


def inside(cols, rows, crowns):
    """Number of crowns that get a detection of their own inside, small crowns first."""
    used, hits = np.zeros(len(cols), bool), 0
    for x0, y0, x1, y1 in sorted(crowns.tolist(), key=lambda b: (b[2] - b[0]) * (b[3] - b[1])):
        near = np.nonzero(~used & (cols >= x0) & (cols <= x1) & (rows >= y0) & (rows <= y1))[0]
        if len(near):
            used[near[np.hypot(cols[near] - (x0 + x1) / 2, rows[near] - (y0 + y1) / 2).argmin()]] = True
            hits += 1
    return hits


def low_canopy(image, height_model, grid):
    """True where the LiDAR height is below 2 m, on the grid that canopy() used for the image."""
    d = gdal.Open(image)
    gt = d.GetGeoTransform()
    bounds = (gt[0], gt[3] + gt[5] * d.RasterYSize, gt[0] + gt[1] * d.RasterXSize, gt[3])
    low = gdal.Warp("", height_model, format="MEM", outputBounds=bounds, width=grid.width, height=grid.height,
                    resampleAlg="bilinear", outputType=gdal.GDT_Float32).ReadAsArray()
    return low < 2.0


def scores(hit, found, truth):
    p, r = hit / max(found, 1), hit / max(truth, 1)
    return f"P={p:.3f} R={r:.3f} F1={2 * p * r / max(p + r, 1e-9):.3f}"


def evaluate(folder, names):
    profile = trees.PROFILES["forest"]
    total = {}
    for name in names:
        image = str(folder / "rgb" / f"{name}.tif")
        crowns = boxes(folder / "boxes" / f"{name}.xml")
        d = gdal.Open(image)
        gt = d.GetGeoTransform()
        if d.RasterCount < 3 or not len(crowns):
            continue
        for version, textured in (("0.1.1", lambda r, g, b, px: np.ones(r.shape, bool)), ("candidate", CURRENT)):
            detector.textured = landscape.textured = textured
            for diameter in (10.0, 5.0):
                found = trees.detect_rgb(image, diameter, profile["exg"], profile["strength"], profile["density"])
                cols, rows = (found["x"] - gt[0]) / gt[1], (found["y"] - gt[3]) / gt[5]
                total.setdefault((f"trees {diameter:g} m", version), np.zeros(3))
                total[f"trees {diameter:g} m", version] += (inside(cols, rows, crowns), len(cols), len(crowns))
            cover, grid = landscape.canopy(image, 18.0)
            cell = grid.px_m * grid.py_m
            truth = landscape.sized(low_canopy(image, str(folder / "chm" / f"{name}_CHM.tif"), grid), 20 / cell)
            found = landscape.sized(cover == 0, 20 / cell)
            truth &= cover != landscape.NO_DATA
            total.setdefault(("gaps (area)", version), np.zeros(3))
            total["gaps (area)", version] += ((found & truth).sum(), found.sum(), truth.sum())
    detector.textured = landscape.textured = CURRENT
    return total


def main(folder):
    names = sorted(p.stem for p in (folder / "rgb").glob("*.tif"))
    sites = sorted({site(n) for n in names})
    for half, offset in (("development", 0), ("test", 1)):
        chosen = set(sites[offset::2])
        part = [n for n in names if site(n) in chosen]
        print(f"{half}: {len(part)} plots, sites {' '.join(sorted(chosen))}")
        for (task, version), values in sorted(evaluate(folder, part).items()):
            print(f"  {task:<14} {version:<10} {scores(*values)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
