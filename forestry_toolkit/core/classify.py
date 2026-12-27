"""Land cover classes of an image: k-means without training data, Gaussian maximum likelihood with it."""
from collections import namedtuple

import numpy as np
from osgeo import gdal, ogr
from scipy.cluster.vq import kmeans2, vq

from .common import Feedback, step
from .indices import read_data
from .raster import Raster, rasterize, tiled_output

SEED = 1  # the same input always gives the same map
_Window = namedtuple("_Window", "x y w h width height gt wkt")


def usable_bands(raster):
    """All bands except transparency."""
    return [i for i in range(1, raster.count + 1)
            if raster.ds.GetRasterBand(i).GetColorInterpretation() != gdal.GCI_AlphaBand]


def _write(raster, bands, out_path, assign, feedback):
    """Class raster (0 = no data). assign turns pixel values (n, bands) into classes. Returns the pixels per class."""
    counts, tiles = np.zeros(256, int), raster.tiles(1024)
    with tiled_output(out_path, raster, 1, gdal.GDT_Byte, 0, feedback) as out:
        for n, tile in enumerate(tiles):
            step(feedback, n, len(tiles))
            values, valid = read_data(raster, bands, tile)
            classes = np.zeros((tile.h, tile.w), np.uint8)
            if valid.any():
                classes[valid] = assign(values[:, valid].T)
            out.GetRasterBand(1).WriteArray(classes, tile.x, tile.y)
            counts += np.bincount(classes.ravel(), minlength=256)
    return counts


# ---- without training data
def unsupervised(path, out_path, count, bands, feedback=Feedback()):
    """
    k-means on standardised bands, so that a bright band does not outweigh the others. Class 1 is the darkest.
    Returns [(pixels, mean value of every band)] per class.
    """
    raster, rng = Raster(path), np.random.default_rng(SEED)
    pixels = _sample(raster, bands, 50000, rng, feedback)
    if len(np.unique(pixels, axis=0)) < count:
        raise ValueError(f"The image has fewer than {count} different pixel values. Choose fewer classes.")
    mean, spread = pixels.mean(axis=0), pixels.std(axis=0)
    spread[spread == 0] = 1
    data, best = (pixels - mean) / spread, None
    for _ in range(5):  # k-means ends in a local optimum, so keep the best of a few starts
        centres = kmeans2(data, _starts(data, count, rng), 50, minit="matrix")[0]
        error = (vq(data, centres)[1] ** 2).sum()
        if best is None or error < best[0]:
            best = error, centres
    centres = best[1][np.argsort(best[1].sum(axis=1))]
    counts = _write(raster, bands, out_path, lambda v: vq((v - mean) / spread, centres)[0] + 1, feedback)
    return [(int(counts[i + 1]), c * spread + mean) for i, c in enumerate(centres)]


def _sample(raster, bands, wanted, rng, feedback):
    """About `wanted` random pixels (n, bands) from random tiles; reads further tiles while many are empty."""
    tiles = raster.tiles(256)
    each, found, total = int(np.ceil(wanted / min(len(tiles), 400))), [], 0
    for i in rng.permutation(len(tiles)):
        step(feedback, 0, 1)
        values, valid = read_data(raster, bands, tiles[i])
        pixels = values[:, valid].T
        found.append(pixels[rng.permutation(len(pixels))[:each]])
        total += len(found[-1])
        if total >= wanted:
            break
    if not total:
        raise ValueError("The image has no valid pixels.")
    return np.concatenate(found).astype(float)


def _starts(data, count, rng):
    """k-means++ (Arthur and Vassilvitskii 2007): a point is chosen more often the further it is from the others."""
    centres = data[[rng.integers(len(data))]]
    while len(centres) < count:
        distance = vq(data, centres)[1] ** 2
        centres = np.vstack([centres, data[rng.choice(len(data), p=distance / distance.sum())]])
    return centres


# ---- with training data
def supervised(path, out_path, polygons, codes, share, bands, feedback=Feedback()):
    """
    polygons are WKB in the CRS of the image, codes their classes (1-255). share of the polygons of every class is held
    back for the test: whole polygons, because neighbouring pixels are alike and would make the test too easy.

    Returns a dictionary: classes (sorted codes), matrix (test pixels, map in rows, truth in columns), counts (pixels
    per code), train and test (polygons per class), few (classes with too few training pixels), empty (polygons without
    data).
    """
    raster, rng = Raster(path), np.random.default_rng(SEED)
    pixels = []
    for i, wkb in enumerate(polygons):
        step(feedback, i, 4 * len(polygons))
        pixels.append(_inside(raster, bands, wkb, rng))
    filled = np.array([len(p) > 0 for p in pixels], bool)
    codes = np.asarray(codes)
    classes = np.unique(codes[filled])
    if len(classes) < 2:
        raise ValueError("At least two classes need training polygons that lie on the image.")
    test = np.zeros(len(codes), bool)
    for code in classes:
        members = rng.permutation(np.flatnonzero(filled & (codes == code)))
        held = max(round(share * len(members)), 1) if share > 0 else 0
        test[members[:min(held, len(members) - 1)]] = True

    def collect(chosen):
        return [np.concatenate([np.zeros((0, len(bands)))] + [pixels[i] for i in np.flatnonzero(chosen & (codes == c))])
                for c in classes]

    model, few = fit(collect(filled & ~test))
    matrix = np.zeros((len(classes), len(classes)), int)
    for truth, values in enumerate(collect(filled & test)):
        matrix[:, truth] = np.bincount(model(values), minlength=len(classes))
    counts = _write(raster, bands, out_path, lambda v: classes[model(v)], feedback)
    return {"classes": classes.tolist(), "matrix": matrix, "counts": counts[classes].tolist(),
            "train": [int((filled & ~test & (codes == c)).sum()) for c in classes],
            "test": [int((test & (codes == c)).sum()) for c in classes],
            "few": classes[few].tolist(), "empty": int((~filled).sum())}


def _inside(raster, bands, wkb, rng, most=20000):
    """
    Values (n, bands) of the pixels whose centre lies in the polygon, at most `most` of them; of the touched pixels when
    the polygon contains no centre.

    shortcut: the whole window of the polygon is read at once, read tiles when polygons get wider than 5000 pixels.
    """
    x0, x1, y0, y1 = ogr.CreateGeometryFromWkb(bytes(wkb)).GetEnvelope()
    (left, right), (top, bottom) = raster.colrow([x0, x1], [y1, y0])
    left, top = max(left, 0), max(top, 0)
    w, h = min(right + 1, raster.width) - left, min(bottom + 1, raster.height) - top
    if w <= 0 or h <= 0:
        return np.zeros((0, len(bands)))
    gt = raster.gt
    window = _Window(int(left), int(top), int(w), int(h), int(w), int(h),
                     (gt[0] + left * gt[1], gt[1], 0, gt[3] + top * gt[5], 0, gt[5]), raster.wkt)
    values, valid = read_data(raster, bands, window)
    inside = rasterize([wkb], window) > 0
    if not inside.any():
        inside = rasterize([wkb], window, touched=True) > 0
    pixels = values[:, valid & inside].T
    return pixels[rng.permutation(len(pixels))[:most]].astype(float)


def fit(groups):
    """
    (model, few) from one (n, bands) array per class. model(pixels) gives the index of the class for every pixel.

    Gaussian maximum likelihood with equal prior probabilities: the class with the smallest ln|C| + (x - m)' C^-1
    (x - m), see Richards, Remote Sensing Digital Image Analysis, chapter 8. A class with fewer than 10 pixels per band
    has no reliable covariance C of its own; it uses the mean covariance of all classes, a minimum distance rule.
    """
    everything = np.concatenate(groups)
    size = everything.shape[1]
    centre, spread = everything.mean(axis=0), everything.std(axis=0)
    spread[spread == 0] = 1
    groups = [(g - centre) / spread for g in groups]
    means = [g.mean(axis=0) for g in groups]
    scatter = [(g - m).T @ (g - m) for g, m in zip(groups, means)]
    pooled = sum(scatter) / max(len(everything) - len(groups), 1)
    few, rules = np.array([len(g) < 10 * size for g in groups]), []
    for g, m, s, small in zip(groups, means, scatter, few):
        # The small addition keeps the matrix invertible when a band is constant within a class.
        lower = np.linalg.cholesky((pooled if small else s / (len(g) - 1)) + 1e-3 * np.eye(size))
        rules.append((m, np.linalg.inv(lower).T, 2 * np.log(np.diag(lower)).sum()))

    def model(pixels):
        x = (pixels - centre) / spread
        return np.argmin([(((x - m) @ whiten) ** 2).sum(axis=1) + log_det for m, whiten, log_det in rules], axis=0)

    return model, few


def accuracy(matrix):
    """
    Overall, user's and producer's accuracy (0-1) and Cohen's kappa of a confusion matrix with the map in rows and the
    truth in columns (Congalton 1991, Remote Sensing of Environment 37). NaN where a class has no pixels.
    """
    m = np.asarray(matrix, float)
    rows, columns, total = m.sum(axis=1), m.sum(axis=0), m.sum()
    with np.errstate(divide="ignore", invalid="ignore"):
        agree, chance = np.trace(m) / total, (rows * columns).sum() / total ** 2
        return {"overall": float(agree), "kappa": float((agree - chance) / (1 - chance)), "user": np.diag(m) / rows,
                "producer": np.diag(m) / columns}
