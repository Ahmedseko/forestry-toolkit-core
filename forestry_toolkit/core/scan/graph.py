"""The skeleton as a planar graph: nodes (line ends and junctions) and the chains of pixels between them."""
import heapq

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..quality import cross

AROUND = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))  # neighbours, clockwise from the north


def groups(count, a, b):
    """Label 0..n-1 of each of `count` items, where every pair a[i], b[i] belongs together."""
    links = coo_matrix((np.ones(len(a), bool), (a, b)), shape=(count, count))
    return connected_components(links, directed=False)[1]


def path_length(points):
    return float(np.hypot(*np.diff(points, axis=0).T).sum())


class Graph:
    """
    Nodes and chains that can be edited.

    chains: id -> [node, node, points (n, 2)], points running from the first node to the second, in pixels
    (the centre of pixel col, row is col + 0.5, row + 0.5). at: node -> ids of its chains, a loop counts twice.
    """

    def __init__(self, chains=()):
        self.chains, self.at, self._next = {}, {}, 0
        for a, b, points in chains:
            self.add(a, b, points)

    def add(self, a, b, points):
        name, self._next = self._next, self._next + 1
        self.chains[name] = [a, b, points]
        self.at.setdefault(a, []).append(name)
        self.at.setdefault(b, []).append(name)
        return name

    def remove(self, name):
        a, b, points = self.chains.pop(name)
        for node in (a, b):
            self.at[node].remove(name)
        return a, b, points

    def degree(self, node):
        return len(self.at[node])

    def join(self, node):
        """Merge the two chains of a node that is no junction any more. Returns the new id, None if nothing merges."""
        if self.degree(node) != 2 or self.at[node][0] == self.at[node][1]:
            return None
        a, b, first = self.remove(self.at[node][0])
        if b != node:
            a, first = b, first[::-1]
        c, d, second = self.remove(self.at[node][0])
        if c != node:
            d, second = c, second[::-1]
        return self.add(a, d, np.vstack([first, second[1:]]))

    def vertices(self):
        """
        (xy, a, b, ids): the position of every node and bend, the edges a-b between them, and the vertex numbers along
        each chain, for place(). Chains that meet in a node share its number.
        """
        number = {node: i for i, node in enumerate(n for n in self.at if self.at[n])}
        count, ids = len(number), []
        for a, b, points in self.chains.values():
            ids.append(np.r_[number[a], np.arange(count, count + len(points) - 2), number[b]])
            count += len(points) - 2
        vertex, points = np.concatenate(ids), np.concatenate([c[2] for c in self.chains.values()])
        xy = np.c_[np.bincount(vertex, points[:, 0]), np.bincount(vertex, points[:, 1])] / np.bincount(vertex)[:, None]
        return xy, np.concatenate([i[:-1] for i in ids]), np.concatenate([i[1:] for i in ids]), ids

    def place(self, ids, xy):
        for chain, i in zip(self.chains.values(), ids):
            chain[2] = xy[i]

    def components(self):
        """Lists of chain ids that hang together."""
        names = list(self.chains)
        nodes = {n: i for i, n in enumerate(self.at)}
        label = groups(len(nodes), [nodes[self.chains[k][0]] for k in names], [nodes[self.chains[k][1]] for k in names])
        found = {}
        for k in names:
            found.setdefault(label[nodes[self.chains[k][0]]], []).append(k)
        return list(found.values())

    def merge(self, keep, gone):
        """Make two nodes one."""
        for name in self.at.pop(gone):
            chain = self.chains[name]
            chain[:2] = [keep if n == gone else n for n in chain[:2]]
            self.at[keep].append(name)

    def split(self, name, segment, xy):
        """Cut a chain at a point on one of its segments. Returns (new node, id of the first part)."""
        a, b, points = self.remove(name)
        node = ("cut", name)
        self.add(node, b, np.vstack([xy, points[segment + 1:]]))
        return node, self.add(a, node, np.vstack([points[:segment + 1], xy]))

    def shorten(self, width_at):
        """Thinning splits the crossing of two wide lines into two junctions with a short link: make them one again."""
        for name in list(self.chains):
            a, b, points = self.chains[name]
            if path_length(points) <= width_at(points[len(points) // 2]) and (
                    a == b or min(self.degree(a), self.degree(b)) > 2):
                self.remove(name)
                if a != b:
                    self.merge(a, b)

    def prune(self, limit_at):
        """
        Remove dead ends shorter than limit_at(point), shortest first: spurs of the thinning, ticks and hatching.

        Shortest first matters: at a forked line end only the smaller prong goes, and the line keeps its length.
        """
        def dead_end(k):
            a, b, p = self.chains[k]
            return (self.degree(a) == 1) != (self.degree(b) == 1)

        queue = [(path_length(c[2]), k) for k, c in self.chains.items() if dead_end(k)]
        heapq.heapify(queue)
        while queue:
            length, k = heapq.heappop(queue)
            if k not in self.chains or not dead_end(k):
                continue
            a, b, p = self.chains[k]
            junction, point = (a, p[0]) if self.degree(b) == 1 else (b, p[-1])
            if length > limit_at(point):
                continue
            self.remove(k)
            merged = self.join(junction)
            if merged is not None and dead_end(merged):
                heapq.heappush(queue, (path_length(self.chains[merged][2]), merged))


def trace(skeleton):
    """Graph of a skeleton (boolean image, one pixel wide)."""
    grid = np.pad(skeleton, 1)
    index = np.flatnonzero(grid)
    if not len(index):
        return Graph()
    offsets = np.array([dy * grid.shape[1] + dx for dy, dx in AROUND])
    wanted = index[:, None] + offsets
    found = np.minimum(np.searchsorted(index, wanted), len(index) - 1)
    linked = index[found] == wanted
    degree = linked.sum(1)
    pixel, slot = np.nonzero(linked)
    neighbour = found[pixel, slot]
    is_node = (degree == 1) | (degree > 2)
    both = is_node[pixel] & is_node[neighbour]
    node = np.where(is_node, groups(len(index), pixel[both], neighbour[both]), -1).tolist()
    row, col = np.divmod(index, grid.shape[1])
    xy = np.c_[col - 0.5, row - 0.5]  # the padding shifts by one pixel, the pixel centre by half of one

    start = np.cumsum(degree) - degree
    through = degree == 2
    one, two = np.full(len(index), -1), np.full(len(index), -1)
    one[through], two[through] = neighbour[start[through]], neighbour[start[through] + 1]
    one, two, used = one.tolist(), two.tolist(), bytearray(len(index))

    def walk(p, q, stop):
        path = [p]
        while not stop(q):
            used[q] = 1
            path.append(q)
            p, q = q, two[q] if one[q] == p else one[q]
        return path + [q]

    graph = Graph()
    leave = is_node[pixel] & ~is_node[neighbour]
    for p, q in zip(pixel[leave].tolist(), neighbour[leave].tolist()):
        if not used[q]:
            path = walk(p, q, lambda i: node[i] >= 0)
            graph.add(node[path[0]], node[path[-1]], xy[path])
    for p in np.flatnonzero(through).tolist():
        if not used[p]:  # a closed line without any junction
            used[p] = 1
            path = np.array(walk(p, one[p], lambda i, first=p: i == first))[:-1]
            away = np.hypot(*(xy[path] - xy[path].mean(0)).T)
            path = np.roll(path, -int(np.argmax(away)))  # start at a corner if there is one
            graph.add(-1 - p, -1 - p, xy[np.r_[path, path[0]]])
    return graph


def simplify(points, tolerance, shortest):
    """
    The points a polyline needs to stay within `tolerance` of all points (Douglas and Peucker 1973).

    No line can be fitted to a piece shorter than `shortest`, so such pieces go too, flattest bend first, unless that
    would move the line by more than half of `shortest`: then it is a real corner.
    """
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        between, chord = points[i + 1:j] - points[i], points[j] - points[i]
        square = chord @ chord
        t = np.clip(between @ chord / square, 0, 1) if square > 0 else np.zeros(len(between))
        away = np.hypot(*(between - t[:, None] * chord).T)
        k = int(np.argmax(away))
        if away[k] > tolerance:
            keep.add(i + 1 + k)
            stack += [(i, i + 1 + k), (i + 1 + k, j)]
    points = points[sorted(keep)]
    while len(points) > 2:
        before, after = points[1:-1] - points[:-2], points[2:] - points[1:-1]
        bend = np.abs(cross(before, after)) / np.maximum(np.hypot(*(before + after).T), 1e-9)
        bend[np.minimum(np.hypot(*before.T), np.hypot(*after.T)) >= shortest] = np.inf
        i = int(np.argmin(bend))
        if bend[i] > shortest / 2:
            break
        points = np.delete(points, i + 1, axis=0)
    return points
