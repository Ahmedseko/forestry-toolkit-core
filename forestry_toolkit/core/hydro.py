"""
Surface hydrology with numpy and scipy only: QGIS has tools of its own only since 4.4, and GRASS may not be installed.

Depressions are solved as a graph instead of cell by cell. Every cell follows the steepest slope down to a pit, the
passes between the basins of those pits are the links of a graph, and its minimum spanning tree tells over which pass
each basin spills (Cordonnier, Bovy and Braun 2019, doi:10.5194/esurf-7-549-2019). The filled surface is the one that
Priority-Flood gives (Barnes, Lehman and Mulla 2014, doi:10.1016/j.cageo.2013.04.024), without a queue in Python.
"""
from collections import namedtuple

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order, minimum_spanning_tree

from .common import Feedback, step

STEPS = ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, -1), (-1, 1))  # (row, column), sides before corners
MAX_CELLS = 25_000_000  # a rough surface needs about 130 bytes per cell at the peak, so this is 3 GB

# rows and cols lead from the upper end to the first cell of the next segment; after is its index, or -1 at an outlet.
Segment = namedtuple("Segment", "rows cols order total after")


def check_size(raster):
    """Refuse a DEM that would fill the memory, and say which pixel size works."""
    cells = raster.width * raster.height
    if cells > MAX_CELLS:
        size = raster.px_m * (cells / MAX_CELLS) ** 0.5 * 1.01  # GDAL rounds the number of cells up
        digits = 10.0 ** (len(str(int(size))) - 2)
        raise ValueError(f"The elevation model has {cells / 1e6:,.0f} million cells, this tool can take "
                         f"{MAX_CELLS / 1e6:.0f} million. Set the working pixel size to "
                         f"{np.ceil(size / digits) * digits:g} m or more, or clip the model to your area.")


class Flow:
    """
    The filled surface of a DEM and its D8 drainage (O'Callaghan and Mark 1984: all water of a cell takes the
    steepest way to one of its eight neighbours).

    Water leaves the DEM at its edge and at missing cells. Inside this class arrays are flat and have a border of one
    missing cell, so a neighbour is always index + offset: to[i] is the cell that i drains into, and 0, a corner of
    that border, stands for the outside. levels lists the cells from the ridges down, each after all its donors.
    """

    def __init__(self, dem, valid, dx, dy, feedback=Feedback()):
        """dx and dy are the cell size in metres: numbers, or one value per row for a DEM in degrees."""
        rows, cols = dem.shape
        self.shape = rows + 2, cols + 2
        dx, dy = (np.broadcast_to(np.reshape(v, (-1, 1)), (rows, 1)).astype(np.float32) for v in (dx, dy))
        self._per_metre = {(0, 1): 1 / dx, (1, 0): 1 / dy, (1, 1): 1 / np.hypot(dx, dy)}
        self._offsets = [r * self.shape[1] + c for r, c in STEPS]
        z = self._pad(np.where(valid, dem, np.nan).astype(np.float32), np.nan)
        self.ok = np.isfinite(z)
        if not self.ok.any():
            raise ValueError("The elevation model has no data.")
        inside, size = self.ok.copy(), z.size
        for k in self._offsets:
            inside[max(0, -k):size - max(0, k)] &= self.ok[max(0, k):size - max(0, -k)]
        self.edge = self.ok & ~inside
        del inside
        step(feedback, 1, 10)
        self.z = self._fill(z, feedback)
        step(feedback, 6, 10)
        self.to = self._steepest(self.z)
        flat = self.ok & (self.to == np.arange(size, dtype=np.int32))
        self.to[~self.ok | (flat & self.edge)] = 0
        step(feedback, 7, 10)
        self._cross_flats(flat & ~self.edge, feedback)
        step(feedback, 8, 10)
        self._sort(feedback)
        step(feedback, 10, 10)

    def _pad(self, array, border=0):
        out = np.full(self.shape, border, array.dtype)
        out[1:-1, 1:-1] = array
        return out.ravel()

    def crop(self, array):
        """A flat array of this class as rows x cols, for example edge: the cells where water can leave the DEM."""
        return array.reshape(self.shape)[1:-1, 1:-1]

    def _steepest(self, z, share_level=False):
        """
        The neighbour down the steepest slope for every cell, or the cell itself where no neighbour is lower.

        share_level sends level cells to a level neighbour with a lower index, so a lake is one basin, not thousands.
        """
        h, w = self.shape
        z, to = z.reshape(h, w), np.arange(z.size, dtype=np.int32).reshape(h, w)
        with np.errstate(invalid="ignore"):
            for y in range(1, h - 1, 128):  # blocks of rows that stay in the processor cache
                y1 = min(y + 128, h - 1)
                here = z[y:y1, 1:-1]
                best, pick = np.zeros(here.shape, np.float32), np.zeros(here.shape, np.int32)
                for (r, c), k in zip(STEPS, self._offsets):
                    near = z[y + r:y1 + r, 1 + c:w - 1 + c]
                    drop = (here - near) * self._per_metre[abs(r), abs(c)][y - 1:y1 - 1]
                    better = drop > best  # never true next to a missing cell, which is NaN
                    np.copyto(best, drop, where=better)
                    np.copyto(pick, k, where=better)
                if share_level:
                    for r, c in ((0, -1), (-1, 0), (-1, -1), (-1, 1)):
                        level = (pick == 0) & (here == z[y + r:y1 + r, 1 + c:w - 1 + c])
                        np.copyto(pick, r * w + c, where=level)
                to[y:y1, 1:-1] += pick
        return to.ravel()

    def _fill(self, z, feedback):
        """The surface after every depression is full to the brim."""
        root = self._steepest(z, share_level=True)
        while True:
            onward = root[root]
            if np.array_equal(onward, root):
                break
            root = onward
        step(feedback, 3, 10)
        # Basins count from 1. Basin 0 is the outside, together with all ground that drains to the edge by itself.
        pits = np.flatnonzero((root == np.arange(z.size, dtype=np.int32)) & self.ok & ~self.edge)
        if not len(pits):
            return z
        basin = np.zeros(z.size, np.int32)
        basin[pits] = np.arange(1, len(pits) + 1)
        basin = basin[root]
        links = []
        for k in self._offsets[:2] + self._offsets[4:6]:  # each pair of neighbours once
            pair = np.flatnonzero((basin[:-k] != basin[k:]) & self.ok[:-k] & self.ok[k:])
            links.append((basin[pair], basin[pair + k], np.maximum(z[pair], z[pair + k])))
        rim = np.flatnonzero(self.edge & (basin > 0))
        links.append((basin[rim], np.zeros(len(rim), np.int32), z[rim]))
        a, b, height = (np.concatenate(v) for v in zip(*links))
        del links
        step(feedback, 4, 10)
        # Two basins may be linked many times. The tree takes their lowest pass by itself, so all links stay in.
        count, order, low = len(pits) + 1, np.argsort(a), float(height.min()) - 1  # weight 0 would mean "no link"
        start = np.concatenate([[0], np.cumsum(np.bincount(a, minlength=count))])
        tree = minimum_spanning_tree(csr_matrix((height[order].astype(float) - low, b[order], start), (count, count)))
        parent = breadth_first_order(tree, 0, directed=False)[1]
        tree = tree.tocoo()
        level = np.full(count, -np.inf)
        level[np.where(parent[tree.row] == tree.col, tree.row, tree.col)] = tree.data + low
        parent[0] = 0
        while parent.any():  # the highest pass on the way out; every round looks twice as far
            level, parent = np.maximum(level, level[parent]), parent[parent]
        return np.maximum(z, level.astype(np.float32)[basin])

    def _cross_flats(self, todo, feedback):
        """Lead level ground to its nearest outlet, ring by ring from the outlets inwards."""
        z, cells = self.z, np.flatnonzero(todo)
        front = [near[~todo[near] & (z[near] == z[cells])] for near in (cells + k for k in self._offsets)]
        front, ring = np.unique(np.concatenate(front)), 0
        while front.size:
            found, ring = [], ring + 1
            for k in self._offsets:
                near = front + k
                new = todo[near] & (z[near] == z[front])
                near = near[new]
                self.to[near] = front[new]
                todo[near] = False
                found.append(near)
            front = np.concatenate(found)
            if ring % 200 == 0:
                step(feedback, 7, 10)

    def _sort(self, feedback):
        inflow = np.bincount(self.to, minlength=self.to.size).astype(np.uint8)
        front, self.levels = np.flatnonzero(self.ok & (inflow == 0)).astype(np.int32), []
        last = np.empty(self.to.size, np.int32)
        while front.size:
            self.levels.append(front)
            down = self.to[front]
            down = down[down > 0]
            np.subtract.at(inflow, down, np.uint8(1))
            down = down[inflow[down] == 0]
            # A cell whose last donors come in the same round is listed once per donor. This is faster than np.unique.
            turn = np.arange(len(down), dtype=np.int32)
            last[down] = turn
            front = down[last[down] == turn]
            if len(self.levels) % 500 == 0:
                step(feedback, 8, 10)

    def surface(self):
        """
        The filled DEM with the smallest possible gradient towards the outlets (Priority-Flood + epsilon), so that other
        tools find a way down from every cell. NaN where the DEM has no data.
        """
        z = self.z.copy()
        for front in reversed(self.levels):
            z[front] = np.fmax(z[front], np.nextafter(z[self.to[front]], np.float32(np.inf)))
        return self.crop(z)

    def accumulate(self, weight):
        """Sum of weight over each cell and everything that drains through it."""
        total = self._pad(np.where(self.crop(self.ok), weight, 0.0))
        for front in self.levels:
            np.add.at(total, self.to[front], total[front])
        return self.crop(total)

    def upstream(self, labels):
        """Spread labels (0 = none) from labelled cells to all cells that drain into them, up to the next label."""
        out = self._pad(labels)
        for front in reversed(self.levels):
            mine = out[front]
            out[front] = np.where(mine > 0, mine, out[self.to[front]])
        return self.crop(out)

    def streams(self, total, minimum):
        """
        Stream segments (list of Segment) where an accumulate() total reaches minimum, upstream segments first.

        A segment runs from a spring or confluence to the next confluence. Order after Strahler (1957): where two
        streams of the same highest order meet, the order grows by one.
        """
        if minimum <= 0:
            raise ValueError("The contributing area where a stream starts must be larger than zero.")
        total = self._pad(total)
        cells = np.flatnonzero(total >= minimum)
        cells = cells[np.argsort(total[cells])]  # the total grows on the way down, so this is upstream first
        place = np.zeros(total.size, np.int32)
        place[cells] = np.arange(len(cells))
        down = self.to[cells]
        first = np.bincount(down, minlength=total.size)[cells] != 1
        above = np.arange(len(cells))
        above[place[down[down > 0]]] = np.flatnonzero(down > 0)
        above[first] = np.flatnonzero(first)
        while not first[above].all():
            above = above[above]
        segment = (np.cumsum(first) - 1)[above]
        ends = np.cumsum(np.bincount(segment))
        out, highest, twice = [], np.zeros(len(ends), int), np.zeros(len(ends), bool)
        for n, part in enumerate(np.split(cells[np.argsort(segment, kind="stable")], ends[:-1]) if len(ends) else []):
            order, after = max(1, int(highest[n]) + int(twice[n])), -1
            if self.to[part[-1]]:
                part = np.append(part, self.to[part[-1]])
                after = int(segment[place[part[-1]]])
                if order > highest[after]:
                    highest[after], twice[after] = order, False
                elif order == highest[after]:
                    twice[after] = True
            rows, cols = np.divmod(part, self.shape[1])
            out.append(Segment(rows - 1, cols - 1, order, float(total[part[-1 if after < 0 else -2]]), after))
        return out


def snap(total, row, col, dx, dy, reach):
    """(row, col) of the largest total within reach metres of a cell of dx by dy metres."""
    r, c = int(reach / dy), int(reach / dx)
    top, left = max(0, row - r), max(0, col - c)
    window = total[top:row + r + 1, left:col + c + 1]
    y, x = np.ogrid[top - row:top - row + window.shape[0], left - col:left - col + window.shape[1]]
    near = np.where(np.hypot(y * dy, x * dx) <= reach, window, -1)
    best = np.unravel_index(np.argmax(near), near.shape)
    return top + int(best[0]), left + int(best[1])
