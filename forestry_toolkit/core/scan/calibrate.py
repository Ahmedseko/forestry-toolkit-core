"""From pixels to ground coordinates: a transformation fitted to control points, with an honest error report."""
import numpy as np
from osgeo import gdal
from scipy.optimize import least_squares
from scipy.stats import f as f_distribution

from ..common import Cancelled, Feedback

KINDS = {"similarity": 4, "affine": 6, "projective": 8}  # number of parameters


def apply(matrix, xy):
    """Positions after a 3 x 3 transformation."""
    out = np.c_[np.asarray(xy, float), np.ones(len(xy))] @ matrix.T
    return out[:, :2] / out[:, 2:]


def _scaled(xy):
    """Matrix that moves points to a centre of 0 and a size of about 1, so the equations are well conditioned."""
    centre = xy.mean(0)
    scale = 1 / max(np.abs(xy - centre).max(), 1e-9)
    return np.array([[scale, 0, -scale * centre[0]], [0, scale, -scale * centre[1]], [0, 0, 1]])


def _fit(kind, pixel, ground):
    before, after = _scaled(pixel), _scaled(ground)
    (u, v), (x, y) = apply(before, pixel).T, apply(after, ground).T
    one, none = np.ones(len(u)), np.zeros(len(u))
    if kind == "similarity":  # rows count downwards, so the image is mirrored: x = a u + b v + c, y = b u - a v + d
        rows = np.r_[np.c_[u, v, one, none], np.c_[-v, u, none, one]]
    elif kind == "affine":
        rows = np.r_[np.c_[u, v, one, none, none, none], np.c_[none, none, none, u, v, one]]
    else:
        rows = np.r_[np.c_[u, v, one, none, none, none, -u * x, -v * x],
                     np.c_[none, none, none, u, v, one, -u * y, -v * y]]
    p, _, rank, _ = np.linalg.lstsq(rows, np.r_[x, y], rcond=1e-9)
    if rank < rows.shape[1]:
        raise ValueError("The control points lie on one line or on top of each other. Add points in other corners of "
                         "the sheet.")
    if kind == "similarity":
        a, b, c, d = p
        matrix = np.array([[a, b, c], [b, -a, d], [0, 0, 1]])
    elif kind == "affine":
        matrix = np.vstack([p.reshape(2, 3), [0, 0, 1]])
    else:
        # The linear solution weights the points unevenly, so it is only the start: minimise the errors on the ground.
        p = least_squares(lambda q: (apply(np.r_[q, 1].reshape(3, 3), np.c_[u, v]) - np.c_[x, y]).ravel(), p).x
        matrix = np.r_[p, 1].reshape(3, 3)
    return np.linalg.inv(after) @ matrix @ before


def calibrate(kind, pixel, ground):
    """
    Least squares transformation from pixel (column, row) to ground (x, y) in metres.

    Returns a dictionary: matrix (3 x 3), residuals (n, 2) given minus computed, rms, without (n): error at a point when
    it is not used for the fit, which shows the accuracy better than its residual, and suspect (n): True where one point
    fits so badly that chance is no explanation (F-test, p < 0.01 / n). without is None when too few points remain.
    """
    pixel, ground = np.asarray(pixel, float), np.asarray(ground, float)
    count, parameters = len(pixel), KINDS[kind]
    if count < parameters // 2:
        raise ValueError(f"A {kind} transformation needs at least {parameters // 2} control points, there are {count}.")
    matrix = _fit(kind, pixel, ground)
    residuals = ground - apply(matrix, pixel)
    square, free = float((residuals ** 2).sum()), 2 * count - parameters
    without, suspect = None, np.zeros(count, bool)
    if free >= 2:
        without = np.full(count, np.nan)
        for i in range(count):
            others = np.arange(count) != i
            try:
                other = _fit(kind, pixel[others], ground[others])
            except ValueError:  # this point is the only one off the line of the others
                continue
            without[i] = np.hypot(*(ground[i] - apply(other, pixel[i:i + 1])[0]))
            rest = float(((ground[others] - apply(other, pixel[others])) ** 2).sum())
            if free > 2 and without[i] > 1e-6 * np.ptp(ground, axis=0).max():
                ratio = (square - rest) / 2 / max(rest / (free - 2), 1e-300)
                suspect[i] = f_distribution.sf(ratio, 2, free - 2) < 0.01 / count
        # A wrong point pulls the fit and makes good ones look bad: only the worst can be named with certainty.
        if suspect.any():
            suspect &= without == np.nanmax(without[suspect])
    return {"matrix": matrix, "residuals": residuals, "rms": (square / count) ** 0.5, "without": without,
            "suspect": suspect}


def warp(raster, matrix, wkt, out_path, feedback=Feedback()):
    """Write the image as a north-up GeoTIFF in the CRS `wkt`, with an alpha band for the corners outside the sheet."""
    # GDAL gets the transformation as a grid of exact control points. A first order polynomial reproduces a straight
    # (affine) transformation, a thin plate spline follows the perspective between the points to well below a pixel.
    grid = np.array([(c, r) for r in np.linspace(0, raster.height, 15) for c in np.linspace(0, raster.width, 15)])
    points = [gdal.GCP(x, y, 0, c, r) for (c, r), (x, y) in zip(grid.tolist(), apply(matrix, grid).tolist())]
    indexed = raster.ds.GetRasterBand(1).GetColorTable() is not None
    placed = gdal.Translate("", raster.ds, format="VRT", outputSRS=wkt, GCPs=points,
                            rgbExpand="rgb" if indexed else None)
    straight = np.allclose(matrix[2, :2], 0)

    def progress(done, *_):
        feedback.setProgress(100 * done)
        return 0 if feedback.isCanceled() else 1

    problem = ""
    try:
        result = gdal.Warp(str(out_path), placed, dstSRS=wkt, dstAlpha=True, resampleAlg="cubic", multithread=True,
                           tps=not straight, polynomialOrder=1 if straight else None, callback=progress,
                           creationOptions=["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"])
    except RuntimeError as e:  # GDAL raises or returns None, depending on a switch that other plugins may flip
        result, problem = None, str(e)
    if feedback.isCanceled():
        raise Cancelled()
    if result is None:
        raise ValueError(f"Could not write '{out_path}': {problem or gdal.GetLastErrorMsg()}")
    result.FlushCache()
