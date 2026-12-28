"""
Tree detection and crown measurement.

The RGB detector is the ExG matched filter of LandTree Analyzer (same author), with three changes: tiles are padded
on every side (the original lost trees in a strip at each block seam), points sit on pixel centres, and the image is
read at a tenth of the crown radius, which is all the detail a filter of that width can use.
"""
import numpy as np
from scipy import ndimage

from .common import Feedback, match_points, step
from .geoai import RgbModel, check_rgb
from .raster import Raster, Tile, read_rgb, rgb_scale, textured

# Heuristic filter width and minimum spacing as a share of the crown diameter.
# Check the defaults on local ground truth before using the counts.
SIGMA_SHARE = 0.13
SPACING_SHARE = 0.55
CENTRE_SHARE = 0.18  # width of the window that moves a point to the middle of its crown

# Thresholds are on the 0-255 ExG scale (2G - R - B). diameter: typical crown diameter in metres.
PROFILES = {
    "forest": {"diameter": 10.0, "exg": 18.0, "strength": 10.0, "density": 0.6},
    "palm": {"diameter": 6.5, "exg": 10.0, "strength": 30.0, "density": 0.0},
}


def suppress(x, y, radius, priority):
    """Indices to keep: highest priority first, each kept point removes the others within its own radius."""
    from scipy.spatial import cKDTree
    order = np.argsort(-np.asarray(priority, float), kind="stable")
    if not len(order):
        return order
    points = np.column_stack([x, y])
    index, radii = cKDTree(points), np.broadcast_to(radius, len(points))
    keep, gone = [], np.zeros(len(points), bool)
    for i in order:
        if not gone[i]:
            keep.append(i)
            gone[index.query_ball_point(points[i], radii[i])] = True
    return np.sort(np.array(keep, int))


def _inside(valid, tile, raster, distance):
    """Cells farther than distance pixels from missing data and from the outer edge of the raster."""
    pad = ((int(tile.ry == 0), int(tile.ry + tile.rh == raster.height)),
           (int(tile.rx == 0), int(tile.rx + tile.rw == raster.width)))
    padded = np.pad(valid, pad)
    if padded.all():
        return np.ones_like(valid)
    far = ndimage.distance_transform_edt(padded) > distance
    return far[pad[0][0]:padded.shape[0] - pad[0][1], pad[1][0]:padded.shape[1] - pad[1][1]]


def _peaks(signal, ok, radius, tile, cx, cy):
    """Local maxima of signal inside the tile core, moved to the local centre of mass (cx, cy)."""
    size = 2 * max(1, int(round(radius))) + 1
    rows, cols = np.nonzero((signal == ndimage.maximum_filter(signal, size=size)) & ok)
    core = ((rows >= tile.y - tile.ry) & (rows < tile.y - tile.ry + tile.h)
            & (cols >= tile.x - tile.rx) & (cols < tile.x - tile.rx + tile.w))
    rows, cols = rows[core], cols[core]
    return cx[rows, cols] + tile.rx, cy[rows, cols] + tile.ry, signal[rows, cols]


def _centre_of_mass(weight, sigma):
    """Column and row of the Gaussian-weighted centre of mass around every cell."""
    total = ndimage.gaussian_filter(weight, sigma)
    cols, rows = np.arange(weight.shape[1], dtype=np.float32), np.arange(weight.shape[0], dtype=np.float32)[:, None]
    cx = ndimage.gaussian_filter(weight * cols, sigma)
    cy = ndimage.gaussian_filter(weight * rows, sigma)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (np.where(total > 1e-6, cx / total, cols), np.where(total > 1e-6, cy / total, rows))


def detect_rgb(path, diameter, exg, strength, density, small=0.0, bands=(1, 2, 3), sharp_only=False,
               feedback=Feedback()):
    """
    Tree positions in an RGB orthophoto: peaks of the Gaussian-smoothed excess green index.

    diameter is the typical crown diameter in metres; small adds a second, smaller diameter in the same run.
    Returns a dict of equal-length arrays: x, y (map units), radius (metres, half the diameter that was searched for,
    not a measurement) and score (smoothed ExG at the peak).
    """
    sizes = sorted({d for d in (diameter, small) if d > 0}, reverse=True)
    if not sizes:
        raise ValueError("The crown diameter must be larger than zero.")
    raster = Raster(path, gsd=min(sizes) * SIGMA_SHARE / 8)
    scale = rgb_scale(raster, bands)
    sigmas = [max(1.0, d * SIGMA_SHARE / raster.px_m) for d in sizes]
    edge = max(0.75, diameter * SIGMA_SHARE / 4) / raster.px_m
    tiles = raster.tiles(1024, int(4 * max(sigmas[0], sizes[0] * CENTRE_SHARE / raster.px_m)) + 2)
    parts = []
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        r, g, b, valid = read_rgb(raster, tile, bands, scale)
        if not valid.any():
            continue
        index = 2 * g - r - b
        green = np.where(valid & (index > exg) & textured(r, g, b, raster.px_m), index, 0).astype(np.float32)
        inside = _inside(valid, tile, raster, edge)
        cx, cy = _centre_of_mass(green, max(sizes[-1] * CENTRE_SHARE / raster.px_m, 0.5))
        for size, sigma in zip(sizes, sigmas):
            signal = ndimage.gaussian_filter(green, sigma)
            ok = inside & (signal > strength)
            if density > 0:
                ok &= ndimage.uniform_filter((green > 0).astype(np.float32), size=max(1, int(3 * sigma))) > density
            col, row, score = _peaks(signal, ok, sigma, tile, cx, cy)
            parts.append((col, row, score, np.full(len(col), size)))
    if not parts:
        parts = [(np.zeros(0),) * 4]
    col, row, score, size = (np.concatenate(v) for v in zip(*parts))
    # Large crowns first, so a small-scale peak inside a large crown is not counted as a second tree.
    keep = suppress(col, row, size * SPACING_SHARE / raster.px_m, size * 1e6 + score)
    if sharp_only and len(keep):
        keep = keep[_is_sharp(path, *raster.xy(col[keep], row[keep]), bands)]
    x, y = raster.xy(col[keep], row[keep])
    feedback.setProgress(100)
    return {"x": x, "y": y, "radius": size[keep] / 2, "score": score[keep]}


def _is_sharp(path, x, y, bands, window_m=1.25, minimum=20.0):
    """
    False where the image is blurred: variance of the Laplacian in a small window at full resolution.

    The limit of 20 was picked by eye in the ArcGIS version and has not been checked against ground truth.
    """
    raster = Raster(path)
    scale, half = rgb_scale(raster, bands), max(3, int(window_m / raster.px_m / 2))
    out = np.ones(len(x), bool)
    for i, (col, row) in enumerate(zip(*raster.colrow(x, y))):
        x0, y0 = max(0, col - half), max(0, row - half)
        w, h = min(raster.width, col + half + 1) - x0, min(raster.height, row + half + 1) - y0
        if w > 2 and h > 2:
            grey = raster.read(bands, int(x0), int(y0), int(w), int(h)).mean(axis=0) * scale
            out[i] = ndimage.laplace(grey).var() > minimum
    return out


def detect_chm(path, min_height=5.0, radius_base=1.0, radius_slope=0.1, band=1, feedback=Feedback()):
    """
    Tree tops in a canopy height model: local maxima in a window that grows with height.

    The crown radius expected for a tree of height h is radius_base + radius_slope * h (metres).
    Returns the same dict as detect_rgb plus height; score is the height.
    """
    raster = Raster(path)
    smooth = max(0.6, 0.5 / raster.px_m)
    largest = (radius_base + radius_slope * 60) / raster.px_m
    tiles = raster.tiles(1024, int(largest + 4 * smooth) + 2)
    cols, rows, heights = [], [], []
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        window = (tile.rx, tile.ry, tile.rw, tile.rh)
        chm = np.where(raster.mask((band,), *window), raster.read((band,), *window)[0], 0)
        chm = np.clip(chm, 0, None)
        signal = ndimage.gaussian_filter(chm, smooth)
        peak = (signal == ndimage.maximum_filter(signal, size=3)) & (chm >= min_height)
        r, c = np.nonzero(peak)
        core = ((r >= tile.y - tile.ry) & (r < tile.y - tile.ry + tile.h)
                & (c >= tile.x - tile.rx) & (c < tile.x - tile.rx + tile.w))
        r, c = r[core], c[core]
        cols.append(c + tile.rx)
        rows.append(r + tile.ry)
        heights.append(ndimage.maximum_filter(chm, size=3)[r, c])
    col, row, height = (np.concatenate(v).astype(float) if v else np.zeros(0) for v in (cols, rows, heights))
    size = radius_base + radius_slope * height
    keep = suppress(col, row, size / raster.px_m, height)
    x, y = raster.xy(col[keep], row[keep])
    feedback.setProgress(100)
    return {"x": x, "y": y, "radius": size[keep], "score": height[keep], "height": height[keep]}


def seeded_watershed(surface, allowed, rows, cols, reach):
    """
    Marker-controlled watershed: every allowed cell joins the seed it reaches over the highest pass.

    Computed as a minimum spanning forest rooted at the seeds, which scipy does in compiled code. Cells that are not
    allowed are left out of the graph, so a crown can never leak across bare ground. Returns seed index + 1, or 0.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components, minimum_spanning_tree
    allowed = allowed.copy()
    allowed[rows, cols] = True
    count = int(allowed.sum())
    ids = np.zeros(allowed.shape, np.int64)
    ids[allowed] = np.arange(count)
    height = surface - surface.min()
    links = []
    for a, b in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        both = allowed[a] & allowed[b]
        links.append((ids[a][both], ids[b][both], np.minimum(height[a][both], height[b][both])))
    start, end, low = (np.concatenate(v) for v in zip(*links))
    # A virtual root holds all seeds with the cheapest links; cutting it afterwards leaves one tree per seed.
    seeds = ids[rows, cols]
    weight = np.concatenate([1.0 + height.max() - low.astype(float), np.full(len(seeds), 0.5)])
    start, end = np.concatenate([start, np.full(len(seeds), count)]), np.concatenate([end, seeds])
    tree = minimum_spanning_tree(coo_matrix((weight, (start, end)), shape=(count + 1, count + 1))).tocoo()
    cut = (tree.row != count) & (tree.col != count)
    forest = coo_matrix((tree.data[cut], (tree.row[cut], tree.col[cut])), shape=(count + 1, count + 1))
    parts, part = connected_components(forest, directed=False)
    owner = np.zeros(parts, np.int32)
    owner[part[seeds]] = np.arange(1, len(seeds) + 1)
    out = np.zeros(allowed.shape, np.int32)
    out[allowed] = owner[part[:count]]
    r, c = np.nonzero(out)
    label = out[r, c] - 1
    far = (r - np.asarray(rows)[label]) ** 2 + (c - np.asarray(cols)[label]) ** 2 > reach ** 2
    out[r[far], c[far]] = 0
    return out


def delineate(path, x, y, max_radius, exg=18.0, chm=False, min_height=2.0, bands=(1, 2, 3), feedback=Feedback()):
    """
    One crown per tree point: watershed of the vegetation (or canopy height) surface, seeded at the points.

    A cell belongs to a crown only when it is vegetation (ExG above exg, or height above min_height) and within
    max_radius metres of its tree. Returns (labels, raster): labels holds point index + 1, 0 is background.
    """
    raster = Raster(path, gsd=max_radius / 25)
    labels = np.zeros((raster.height, raster.width), np.int32)
    col, row = raster.colrow(x, y)
    reach = max_radius / raster.px_m
    scale = 1.0 if chm else rgb_scale(raster, bands)
    tiles = raster.tiles(1024, int(2 * reach) + 4)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        near = np.nonzero((col >= tile.rx) & (col < tile.rx + tile.rw) & (row >= tile.ry) & (row < tile.ry + tile.rh))[0]
        if not len(near):
            continue
        if chm:
            window = (tile.rx, tile.ry, tile.rw, tile.rh)
            surface = np.where(raster.mask(bands[:1], *window), raster.read(bands[:1], *window)[0], 0)
            plant = surface >= min_height
        else:
            r, g, b, valid = read_rgb(raster, tile, bands, scale)
            surface = np.where(valid, 2 * g - r - b, 0)
            plant = valid & (surface > exg) & textured(r, g, b, raster.px_m)
        surface = ndimage.gaussian_filter(surface.astype(np.float32), max(1.0, reach / 12))
        local = seeded_watershed(surface, plant, row[near] - tile.ry, col[near] - tile.rx, reach)
        core = local[tile.y - tile.ry:tile.y - tile.ry + tile.h, tile.x - tile.rx:tile.x - tile.rx + tile.w]
        labels[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = np.where(core > 0, near[np.maximum(core, 1) - 1] + 1, 0)
    feedback.setProgress(100)
    return labels, raster


def greenness(path, x, y, radius, bands=(1, 2, 3), feedback=Feedback()):
    """
    Mean colour of the crown at every tree: green share G / (R + G + B) for three bands, the plain value for one band.

    The share of green, unlike ExG, does not change when a cloud makes the picture darker. The mean is taken over a
    square with the area of a circle of radius metres. NaN where the raster has no data.
    """
    raster = Raster(path, gsd=radius / 5)
    scale = rgb_scale(raster, bands) if len(bands) == 3 else 1.0
    col, row = raster.colrow(x, y)
    size = max(1, int(round(radius * np.pi ** 0.5 / raster.px_m)))
    out = np.full(len(col), np.nan)
    tiles = raster.tiles(1024, size + 1)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        here = (col >= tile.x) & (col < tile.x + tile.w) & (row >= tile.y) & (row < tile.y + tile.h)
        if not here.any():
            continue
        if len(bands) == 3:
            r, g, b, valid = read_rgb(raster, tile, bands, scale)
            value = g / np.maximum(r + g + b, 1)
        else:
            window = (tile.rx, tile.ry, tile.rw, tile.rh)
            value, valid = raster.read(bands, *window)[0], raster.mask(bands, *window)
        share = ndimage.uniform_filter(valid.astype(np.float32), size)
        total = ndimage.uniform_filter(np.where(valid, value, 0).astype(np.float32), size)
        r, c = row[here] - tile.ry, col[here] - tile.rx
        out[here] = np.where(share[r, c] > 0.5, total[r, c] / np.maximum(share[r, c], 1e-6), np.nan)
    return out


def exg_inside(path, x, y, radius, bands=(1, 2, 3)):
    """Excess green (0-255 scale) of the pixels inside a circle. x, y and radius are in the CRS of the raster."""
    raster = Raster(path)
    raster = Raster(path, gsd=radius / abs(raster.gt[1]) * raster.px_m / 50)  # a hundred pixels across are enough
    (c0, r0), (c1, r1) = raster.colrow(x - radius, y + radius), raster.colrow(x + radius, y - radius)
    c0, r0 = max(int(c0), 0), max(int(r0), 0)
    w, h = min(int(c1) + 1, raster.width) - c0, min(int(r1) + 1, raster.height) - r0
    if w <= 0 or h <= 0:
        return np.zeros(0)
    r, g, b, valid = read_rgb(raster, Tile(c0, r0, w, h, c0, r0, w, h), bands, rgb_scale(raster, bands))
    px, py = raster.xy(*np.meshgrid(np.arange(c0, c0 + w), np.arange(r0, r0 + h)))
    return (2 * g - r - b)[valid & ((px - x) ** 2 + (py - y) ** 2 <= radius ** 2)]


def exg_limit(crowns, ground):
    """ExG value between the pixels of crowns and those of other ground, or None when their colours overlap too much."""
    low, high = np.percentile(crowns, 25), np.percentile(ground, 90)
    return float(low + high) / 2 if low > high else None


# ---- ONNX detector

class Yolo(RgbModel):
    """A YOLOv8-style detection model (output 1 x (4 + classes) x boxes) run with ONNX Runtime."""

    def __init__(self, path, gpu=False):
        super().__init__(path, gpu)
        self.names = self._class_names()

    def _class_names(self):
        import ast
        text = self.session.get_modelmeta().custom_metadata_map.get("names", "")
        try:
            names = ast.literal_eval(text) if text else {}
            if isinstance(names, dict):
                return {int(k): str(v) for k, v in names.items()}
            return dict(enumerate(names)) if isinstance(names, (list, tuple)) else {}
        except (ValueError, TypeError, SyntaxError):
            return {}

    def boxes(self, image, confidence, iou=0.45):
        """image: float32 (3, size, size) in 0-1. Returns arrays cx, cy, w, h (model pixels), score, class id."""
        out = self.predict(image)
        if out.ndim != 3 or out.shape[0] != 1 or out.shape[1] < 5:
            raise ValueError(f"Unexpected model output {out.shape}. This tool supports YOLOv8-style detection models "
                             "exported to ONNX without built-in NMS (1 x (4 + classes) x boxes).")
        pred = out[0]
        score, kind = pred[4:].max(axis=0), pred[4:].argmax(axis=0)
        if np.any(score > 1) or np.any(score < 0):
            raise ValueError("Expected class probabilities between 0 and 1. Check the ONNX output layout.")
        hit = (score >= confidence) & (pred[2] > 0) & (pred[3] > 0)
        cx, cy, w, h = pred[:4, hit]
        score, kind = score[hit], kind[hit]
        keep = _nms(cx, cy, w, h, score, iou)
        return cx[keep], cy[keep], w[keep], h[keep], score[keep], kind[keep]


def _nms(cx, cy, w, h, score, limit):
    x1, y1, x2, y2, area = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, w * h
    order, keep = np.argsort(-score), []
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(i)
        overlap = (np.clip(np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]), 0, None)
                   * np.clip(np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]), 0, None))
        order = rest[overlap / np.maximum(area[i] + area[rest] - overlap, 1e-9) <= limit]
    return np.array(keep, int)


def detect_onnx(path, model, tile_m=55.0, confidence=0.25, merge_m=2.5, bands=(1, 2, 3), feedback=Feedback()):
    """
    Trees found by a YOLO model run over overlapping square windows of tile_m metres.

    tile_m sets how large a crown looks to the model. Windows overlap by a fifth or more at the edges.
    Detections closer than merge_m metres are one
    tree. Returns the same dict as detect_rgb plus kind (class id); radius comes from the detected box.
    """
    from osgeo import gdal
    raster = Raster(path)
    check_rgb(raster, bands)
    if not np.isfinite([tile_m, confidence, merge_m]).all() or tile_m <= 0 or not 0 <= confidence <= 1 or merge_m < 0:
        raise ValueError("Choose a positive window size, confidence in 0–1 and a non-negative merge distance.")
    scale = rgb_scale(raster, bands)
    width, height = (max(1, round(tile_m / px)) for px in (raster.px_m, raster.py_m))
    xs = _starts(raster.width, width, max(1, int(width * 0.8)))
    ys = _starts(raster.height, height, max(1, int(height * 0.8)))
    starts = ((x, y) for y in ys for x in xs)
    out = [[] for _ in range(5)]
    for n, (x0, y0) in enumerate(starts):
        step(feedback, n, len(xs) * len(ys))
        w, h = min(width, raster.width - x0), min(height, raster.height - y0)
        nw, nh = max(1, round(model.size * w / width)), max(1, round(model.size * h / height))
        image = np.full((3, model.size, model.size), 114 / 255, np.float32)
        valid = np.ones((nh, nw), bool)
        window = dict(xoff=x0, yoff=y0, win_xsize=w, win_ysize=h, buf_xsize=nw, buf_ysize=nh)
        for i, band in enumerate(bands):
            source = raster.ds.GetRasterBand(band)
            values = source.ReadAsArray(**window, resample_alg=gdal.GRIORA_Bilinear)
            if values is None:
                raise ValueError(f"Cannot read band {band} of the input image.")
            valid &= np.isfinite(values)
            if not source.GetMaskFlags() & (gdal.GMF_ALL_VALID | gdal.GMF_ALPHA):
                valid &= source.GetMaskBand().ReadAsArray(**window) > 0
            image[i, :nh, :nw] = values.astype(np.float32) * (scale / 255)
        if raster.alpha:
            valid &= raster.ds.GetRasterBand(raster.alpha).ReadAsArray(**window) > 0
        if not valid.any():
            continue
        image[:, :nh, :nw][:, ~valid] = 114 / 255
        np.clip(image, 0, 1, out=image)
        cx, cy, bw, bh, score, kind = model.boxes(image, confidence)
        inside = np.flatnonzero((cx >= 0) & (cx < nw) & (cy >= 0) & (cy < nh))
        keep = inside[valid[cy[inside].astype(int), cx[inside].astype(int)]]
        if keep.size:
            col, row = x0 + cx.astype(float) * (w / nw), y0 + cy.astype(float) * (h / nh)
            radius = (bw * (w / nw * raster.px_m) + bh * (h / nh * raster.py_m)) / 4
            for store, value in zip(out, (col, row, radius, score, kind)):
                store.append(value[keep])
    col, row, size, score, kind = (np.concatenate(v) if v else np.zeros(0) for v in out)
    step(feedback, 1, 1)
    keep = suppress(col * raster.px_m, row * raster.py_m, merge_m, score)
    # Box centres are continuous pixel positions, xy() expects indices of pixel centres.
    x, y = raster.xy(col[keep] - 0.5, row[keep] - 0.5)
    feedback.setProgress(100)
    return {"x": x, "y": y, "radius": size[keep], "score": score[keep], "kind": kind[keep].astype(int)}


def _starts(length, window, stride):
    if length <= window:
        return [0]
    out = list(range(0, length - window, stride))
    return out + [length - window]


def accuracy(detected, truth, max_dist):
    """
    Point detection scores against ground truth, both (n, 2) arrays in metres.

    Matching is one to one, so two detections on one tree count as one hit and one false alarm.
    """
    i, j, distance = match_points(detected, truth, max_dist)
    return {**scores(len(i), len(detected), len(truth)), "match_detected": i, "match_truth": j, "distance": distance,
            "rmse": float(np.sqrt(np.mean(distance ** 2))) if len(i) else float("nan")}


def scores(hits, n_found, n_truth):
    """Precision, recall, F1 and counting error from the number of one-to-one matches."""
    precision = hits / n_found if n_found else 0.0
    recall = hits / n_truth if n_truth else 0.0
    return {
        "hits": hits, "false_alarms": n_found - hits, "missed": n_truth - hits,
        "precision": precision, "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if hits else 0.0,
        "count_error_pct": 100.0 * (n_found - n_truth) / n_truth if n_truth else float("nan"),
    }
