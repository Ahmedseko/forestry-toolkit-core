"""Forest roads: road surface in images, extraction accuracy, and the cheapest route over a terrain model."""
import numpy as np
from scipy import ndimage

from .clearing import EXG, grow, opened
from .common import Feedback, step
from .geoai import check_rgb
from .raster import Raster, read_rgb, rgb_scale

# Initial ExG threshold for road surfaces. Calibrate against local reference lines.
ROAD_EXG = 8.0
ROAD_OPEN_M = 4.0  # the 10 m of a clearing map would erase most forest roads
SMOOTH_M = 8.0  # the ragged edges of a bare strip move its centre line by some metres

# Thin lines: smoothing widths in metres for tracks of about 3 to 8 m, and the smallest ridge strength (0-255 scale).
# Chosen on six areas with mapped OpenStreetMap roads and checked on five others, see docs/BENCHMARKS.md.
RIDGE_SIGMAS, RIDGE_CONTRAST = (1.5, 2.5, 4.0), 10.0

# Steps to 16 directions, one of each opposite pair. Eight directions make a slanting road up to 8 % too long.
_STEPS = ((0, 1), (1, 0), (1, 1), (1, -1), (1, 2), (1, -2), (2, 1), (2, -1))
MAX_CELLS = 4_000_000  # for route(), which needs about 250 bytes per cell


def narrow(mask, width):
    """Mask without the places wider than `width` cells: yards, quarries and clearings beside a road."""
    return mask & ~grow(opened(mask, width / 2), width / 2)


def ridge_mask(path, contrast=RIDGE_CONTRAST, gsd=1.0, bands=(1, 2, 3), feedback=Feedback()):
    """
    (mask, raster): 1 where a thin line is less green than the ground on both sides of it, such as a narrow track.

    The line strength is taken from the Hessian of the bareness -(2G - R - B) at the widths of RIDGE_SIGMAS (Steger
    1998, "An unbiased detector of curvilinear structures"): strongly curved across the line, hardly along it. Ground as
    green as vegetation is left out.
    """
    raster = Raster(path, gsd)
    scale = rgb_scale(raster, bands)
    sigmas = [s / raster.px_m for s in RIDGE_SIGMAS]
    out = np.zeros((raster.height, raster.width), np.uint8)
    tiles = raster.tiles(1024, int(4 * max(sigmas)) + int(5 / raster.px_m) + 2)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        r, g, b, valid = read_rgb(raster, tile, bands, scale)
        if not valid.any():
            continue
        green = np.where(valid, 2 * g - r - b, 0).astype(np.float32)
        strength = np.zeros(green.shape, np.float32)
        for sigma in sigmas:
            rr, cc, rc = (-ndimage.gaussian_filter(green, sigma, order=order) * sigma * sigma
                          for order in ((2, 0), (0, 2), (1, 1)))
            root = np.sqrt((rr - cc) ** 2 + 4 * rc * rc)
            low, high = (rr + cc - root) / 2, (rr + cc + root) / 2
            strength = np.maximum(strength, np.where(low < 0, -low - np.abs(high), 0))
        solid = ndimage.binary_erosion(valid, iterations=max(1, int(5 / raster.px_m)), border_value=1)
        line = solid & (strength > contrast) & (green < EXG)
        top, left = tile.y - tile.ry, tile.x - tile.rx
        out[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = line[top:top + tile.h, left:left + tile.w]
    feedback.setProgress(100)
    return out, raster


def model_mask(path, model, limit=0.5, gsd=1.0, bands=(1, 2, 3), feedback=Feedback(), output="auto"):
    """
    (mask, raster) of the road surface found by a segmentation model, a loaded core.geoai.RgbModel.

    The model takes 1 x 3 x size x size RGB values of 0 to 1 and returns 1 x 1 x size x size probabilities or logits.
    Windows overlap by a quarter and only their middle is used, because a model sees too little at its border.
    """
    raster = Raster(path, gsd)
    check_rgb(raster, bands)
    if not 0 < limit < 1 or output not in ("auto", "probabilities", "logits"):
        raise ValueError("Choose a probability between 0 and 1 and a supported model output type.")
    logit_limit = np.log(limit / (1 - limit))
    scale, margin = rgb_scale(raster, bands), model.size // 8
    mask = np.zeros((raster.height, raster.width), np.uint8)
    tiles = raster.tiles(model.size - 2 * margin, margin)
    for n, tile in enumerate(tiles):
        step(feedback, n, len(tiles))
        *rgb, valid = read_rgb(raster, tile, bands, scale)
        if not valid.any():
            continue
        image = np.zeros((3, model.size, model.size), np.float32)
        for plane, values in zip(image, rgb):
            np.divide(values, 255, out=plane[:tile.rh, :tile.rw], where=valid)
        np.clip(image, 0, 1, out=image)
        out = model.predict(image)
        if out.shape != (1, 1, model.size, model.size):
            raise ValueError(f"Unexpected model output {out.shape}. This tool supports segmentation models with one "
                             f"output of 1 x 1 x {model.size} x {model.size}: the probability of road for each pixel.")
        out = out[0, 0]
        # Explicit logits avoid tile seams when one tile happens to have all scores between zero and one.
        logits = output == "logits" or out.min() < 0 or out.max() > 1
        if logits and output == "probabilities":
            raise ValueError("Model scores fall outside 0–1. Check whether the model produces logits.")
        threshold = logit_limit if logits else limit
        top, left = tile.y - tile.ry, tile.x - tile.rx
        core = np.s_[top:top + tile.h, left:left + tile.w]
        mask[tile.y:tile.y + tile.h, tile.x:tile.x + tile.w] = (out[core] > threshold) & valid[core]
    feedback.setProgress(100)
    return mask, raster


def accuracy(found, found_hit, truth, truth_hit):
    """
    Scores of Wiedemann et al. (1998), "Empirical evaluation of automatically extracted road axes", from lengths.

    found and truth are the lengths of all extracted and all reference lines, *_hit the part of each that lies within
    the buffer around the other. F1 is the harmonic mean of correctness and completeness.
    """
    correct = found_hit / found if found else 0.0
    complete = truth_hit / truth if truth else 0.0
    return {"completeness": complete, "correctness": correct,
            "quality": found_hit / (found + truth - truth_hit) if found or truth else 0.0,
            "f1": 2 * correct * complete / (correct + complete) if correct + complete else 0.0}


def route(height, cell, starts, ends, max_grade, closed, factor=None, streams=None, penalty=0.0, feedback=Feedback()):
    """
    Cheapest way over a terrain model from every start to the end that is cheapest to reach.

    height is the terrain in metres, cell the height and width of a cell in metres, starts and ends are (row, column)
    pairs. A step costs its length x (1 + (grade / max_grade)^2) x the mean of factor, plus `penalty` metres for each
    stream cell; steps above max_grade (rise / run) and through closed cells are not possible. The grade is the one
    along the road and not the slope of the terrain, as in Collischonn and Pilar (2000), "A direction dependent
    least-cost-path algorithm for roads and canals", so a road can climb a steep slope at an angle. The square is an
    assumption: a road at the limit costs twice as much as a level one.

    Returns one (n, 2) array of row and column per start, None where no route exists.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    rows, cols = height.shape
    ids = np.arange(rows * cols, dtype=np.int32).reshape(rows, cols)
    links = []
    for n, (down, right) in enumerate(_STEPS):
        step(feedback, 5 * n, 100)
        side = 1 if right > 0 else -1
        # A long step also runs through the two cells in between.
        between = ((0, side), (1, side)) if abs(right) == 2 else ((1, 0), (1, side)) if down == 2 else ()
        first, last = max(0, -right), cols - max(0, right)

        def at(array, r, c):
            return array[r:rows - down + r, first + c:last + c]
        used = ((0, 0), (down, right), *between)
        length = float(np.hypot(down * cell[0], right * cell[1]))
        grade = np.abs(at(height, down, right) - at(height, 0, 0)) / length
        possible = grade <= max_grade
        for r, c in used:
            possible &= ~at(closed, r, c)
        cost = length * (1 + (grade / max_grade) ** 2)
        if factor is not None:
            cost *= sum(at(factor, r, c) for r, c in used) / len(used)
        if streams is not None:
            cost += penalty / 2 * sum(at(streams, r, c).astype(float) for r, c in used)
        links.append((cost[possible], at(ids, 0, 0)[possible], at(ids, down, right)[possible]))
    cost, start, end = (np.concatenate(v) for v in zip(*links))
    del links
    graph = coo_matrix((cost, (start, end)), shape=(rows * cols, rows * cols)).tocsr()
    del cost, start, end
    step(feedback, 50, 100)
    _, before, _ = dijkstra(graph, directed=False, indices=[r * cols + c for r, c in ends], min_only=True,
                            return_predecessors=True)
    feedback.setProgress(100)
    goals, routes = {r * cols + c for r, c in ends}, []
    for r, c in starts:
        path = [r * cols + c]
        while path[-1] >= 0 and path[-1] not in goals:
            path.append(int(before[path[-1]]))
        routes.append(np.column_stack(divmod(np.array(path), cols)) if path[-1] >= 0 else None)
    return routes


def profile(path, height, cell):
    """(distance, height, grade) along a route: metres from its start and terrain height at every cell, % in between."""
    run = np.hypot(*(np.diff(path, axis=0) * cell).T)
    level = height[path[:, 0], path[:, 1]].astype(float)
    return np.concatenate([[0], np.cumsum(run)]), level, 100 * np.diff(level) / run


def groups(count, links):
    """Number of the connected group (0, 1, ...) of each of `count` things; links are pairs that touch."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    a, b = np.array(links, int).reshape(-1, 2).T
    return connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(count, count)), directed=False)[1]
