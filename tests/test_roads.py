"""Road tools: thinning against known shapes, roads in synthetic images, routes over terrain with a known answer."""
import importlib.util
import struct
import unittest
from pathlib import Path

import numpy as np
from osgeo import gdal
from scipy import ndimage

from tests import env
from tests.test_monitoring import NORTH, WEST, Cancel, _to_degrees, box, boxes, photo, run
from forestry_toolkit.core import skeleton
from forestry_toolkit.core.common import Cancelled


GRAVEL = (190, 165, 140)  # ExG 0


def lines(*paths, fields="", values=None, crs=env.UTM):
    """Line layer; each path is a list of (x, y) in metres from the left and from the top of the test images."""
    texts = [f"LINESTRING({','.join(f'{WEST + x} {NORTH - y}' for x, y in path)})" for path in paths]
    return env.vector("LineString", [t if crs == env.UTM else _to_degrees(t) for t in texts], fields, values, crs)


def full_scan(mask):
    """Guo and Hall thinning by the book: every pass looks at every cell."""
    grid, rules = np.pad(mask, 1).astype(np.uint8), skeleton._guo_hall()
    while True:
        before = grid.sum()
        for rule in rules:
            code = sum(np.roll(grid, (-r, -c), (0, 1)).astype(int) << bit for bit, (r, c) in enumerate(skeleton._RING))
            grid[(grid == 1) & rule[code]] = 0
        if grid.sum() == before:
            return grid[1:-1, 1:-1].astype(bool)


class Thinning(unittest.TestCase):
    def test_bar_cross_and_ring(self):
        bar = np.zeros((50, 200), bool)
        bar[20:31, 10:190] = True
        thin = skeleton.thin(bar)
        self.assertEqual(set(np.nonzero(thin)[0]), {25})
        self.assertEqual(len(skeleton.trace(thin)), 1)

        cross = np.zeros((201, 201), bool)
        cross[96:105, 20:181] = cross[20:181, 96:105] = True
        branches = skeleton.trace(skeleton.thin(cross))
        self.assertEqual(len(branches), 4)
        ends = np.array([b[k] for b in branches for k in (0, -1)])
        self.assertEqual((np.abs(ends - 100).max(axis=1) <= 1).sum(), 4)  # they meet in the middle

        y, x = np.mgrid[-70:71, -70:71]
        ring = np.abs(np.hypot(x, y) - 55) < 5
        branches = skeleton.trace(skeleton.thin(ring))
        self.assertEqual(len(branches), 1)
        np.testing.assert_array_equal(branches[0][0], branches[0][-1])
        self.assertAlmostEqual(skeleton._length(branches[0]), 2 * np.pi * 55, delta=20)

    def test_noise_gives_the_same_skeleton_as_a_full_scan(self):
        for seed, density in enumerate((0.2, 0.5, 0.8)):
            mask = np.random.default_rng(seed).random((90, 110)) < density
            thin = skeleton.thin(mask)
            np.testing.assert_array_equal(thin, full_scan(mask))
            for connection in (np.ones((3, 3)), None):  # parts stay, and so do holes
                parts = [ndimage.label(m if connection is not None else ~np.pad(m, 1), connection)[1] for m in (mask, thin)]
                self.assertEqual(*parts)

    def test_a_large_mask_and_cancel(self):
        blobs = ndimage.gaussian_filter(np.random.default_rng(4).normal(size=(700, 900)), 6) > 0.03
        self.assertLess(skeleton.thin(blobs).sum(), blobs.sum() / 5)
        with self.assertRaises(Cancelled):
            skeleton.thin(blobs, Cancel())

    def test_smoothing_keeps_ends_and_areas(self):
        stairs = np.array([(i // 2 * 2.0, (i + 1) // 2 * 1.0) for i in range(80)]) + [WEST, NORTH]
        line = skeleton.smooth(stairs, 1.0, 8.0)
        np.testing.assert_allclose(line[[0, -1]], stairs[[0, -1]])
        straight = np.interp(line[:, 0], *stairs[[0, -1]].T)
        self.assertLess(np.abs(line[:, 1] - straight).max(), 0.7)


class Extraction(unittest.TestCase):
    """A road of 8 m from left to right with a branch of 100 m to the bottom, on an image of 300 x 200 m."""

    ROAD = [(0, 60, 300, 68, GRAVEL), (150, 60, 158, 200, GRAVEL)]

    LENGTH = 0.3 + 0.136 - 3 * 0.004  # each of the three ends stops half a road width early

    def check(self, out, log, off=1.6):
        self.assertEqual(out["COUNT"], 3, log.text)  # left, right and down from the junction
        self.assertAlmostEqual(out["LENGTH_KM"], self.LENGTH, delta=0.01)
        for f in out["OUTPUT"].getFeatures():
            for vertex in f.geometry().vertices():
                x, y = vertex.x() - WEST, NORTH - vertex.y()
                self.assertLess(min(abs(y - 64), abs(x - 154)), off)

    def test_the_network_at_two_resolutions(self):
        for px in (0.25, 1.0):
            self.check(*run("roadextraction", INPUT=photo(self.ROAD, (300, 200), px)))

    def test_a_narrow_track_is_found_as_a_thin_line(self):
        for px in (0.5, 1.0):
            track = photo([(0, 60, 300, 63, GRAVEL)], (300, 200), px, shade=8)
            out, log = run("roadextraction", INPUT=track, KIND=3)
            self.assertEqual(out["COUNT"], 1, log.text)
            self.assertAlmostEqual(out["LENGTH_KM"], 0.29, delta=0.02)
            for f in out["OUTPUT"].getFeatures():
                for vertex in f.geometry().vertices():
                    self.assertLess(abs(NORTH - vertex.y() - 61.5), 2)
        self.assertEqual(run("roadextraction", INPUT=track)[0]["COUNT"], 0)  # the surface method drops it

    def test_thin_lines_are_not_found_where_there_is_no_track(self):
        for name, rectangles in (("forest", []), ("field", [(60, 40, 220, 160, GRAVEL)])):
            with self.subTest(name):
                out, log = run("roadextraction", INPUT=photo(rectangles, (300, 200), shade=8), KIND=3)
                self.assertEqual(out["COUNT"], 0, log.text)

    def test_short_branches_specks_and_wide_places_are_left_out(self):
        extra = [(60, 68, 68, 80, GRAVEL), (20, 150, 40, 170, GRAVEL)]
        self.check(*run("roadextraction", INPUT=photo(self.ROAD + extra, (300, 200))), off=4)  # a stub leaves a small bend
        yard = photo([(0, 60, 300, 68, GRAVEL), (200, 30, 280, 110, GRAVEL)], (300, 200))
        out, _ = run("roadextraction", INPUT=yard, WIDTH=25)
        xy = np.array([(v.x() - WEST, NORTH - v.y()) for f in out["OUTPUT"].getFeatures() for v in f.geometry().vertices()])
        self.assertEqual(out["COUNT"], 1)
        self.assertLess(xy[:, 0].max(), 200)

    def test_a_ready_mask_in_degrees_and_an_empty_one(self):
        image = gdal.Open(photo(self.ROAD, (300, 200), noise=0)).ReadAsArray()
        path, warped = env.raster((image[0] > 150).astype(np.uint8)), str(env.TMP / "mask_degrees.tif")
        self.check(*run("roadextraction", INPUT=path, KIND=2))
        gdal.Warp(warped, path, dstSRS="EPSG:4326")
        out, _ = run("roadextraction", INPUT=warped, KIND=2)
        self.assertEqual(out["COUNT"], 3)
        self.assertAlmostEqual(out["LENGTH_KM"], self.LENGTH, delta=0.01)
        out, _ = run("roadextraction", INPUT=env.raster(np.zeros((50, 50), np.uint8)), KIND=2)
        self.assertEqual(out["COUNT"], 0)

    @unittest.skipUnless(importlib.util.find_spec("onnxruntime"), "onnxruntime is not installed")
    def test_a_model_of_the_user(self):
        image = photo(self.ROAD, (300, 200))
        # Road where red is above 137 of 255: a 1 x 1 convolution with weights (40, 0, 0) and offset -21.5, no sigmoid.
        for size in (64, None):
            model = env.TMP / f"road{size}.onnx"
            model.write_bytes(tiny_model((40, 0, 0), -21.5, size))
            self.check(*run("roadextraction", INPUT=image, KIND=1, MODEL=str(model)))
        model.write_bytes(tiny_model((40, 0, 0), -21.5, 64, channels=2))
        with self.assertRaisesRegex(Exception, "one output of 1 x 1 x 64 x 64"):
            run("roadextraction", INPUT=image, KIND=1, MODEL=str(model))
        with self.assertRaisesRegex(Exception, "Choose the model file"):
            run("roadextraction", INPUT=image, KIND=1)


def tiny_model(weights, offset, size, channels=1):
    """Bytes of an ONNX file with one convolution, written by hand because the onnx package is not part of QGIS."""
    def number(value):
        out = b""
        while value > 127:
            out, value = out + bytes([value & 127 | 128]), value >> 7
        return out + bytes([value])

    def field(key, value):
        if isinstance(value, int):
            return number(key << 3) + number(value)
        value = value.encode() if isinstance(value, str) else value
        return number(key << 3 | 2) + number(len(value)) + value

    def tensor(name, dims, values):
        return field(1, b"".join(map(number, dims))) + field(2, 1) + field(8, name) + field(
            9, struct.pack(f"<{len(values)}f", *values))

    def value_info(name, bands):
        dims = [field(1, 1), field(1, bands)] + [field(1, size) if size else field(2, "side")] * 2
        return field(1, name) + field(2, field(1, field(1, 1) + field(2, b"".join(field(1, d) for d in dims))))

    node = field(1, "x") + field(1, "w") + field(1, "b") + field(2, "y") + field(4, "Conv")
    graph = (field(1, node) + field(2, "g") + field(5, tensor("w", (channels, 3, 1, 1), weights * channels))
             + field(5, tensor("b", (channels,), (offset,) * channels)) + field(11, value_info("x", 3))
             + field(12, value_info("y", channels)))
    return field(1, 7) + field(8, field(2, 13)) + field(7, graph)


class Accuracy(unittest.TestCase):
    TRUTH = [[(0, 0), (1000, 0)]]

    def test_lengths_inside_the_buffer(self):
        # 600 m lie 4 m beside the road, 300 m of another line 50 m away; the first line is there twice.
        found = lines([(0, 4), (600, 4)], [(0, 50), (300, 50)], [(0, 4), (600, 4)])
        out, log = run("roadaccuracy", FOUND=found, TRUTH=lines(*self.TRUTH), BUFFER=10)
        self.assertAlmostEqual(out["CORRECTNESS"], 600 / 900, places=3, msg=log.text)
        self.assertAlmostEqual(out["COMPLETENESS"], (600 + 84 ** 0.5) / 1000, places=3)
        self.assertAlmostEqual(out["QUALITY"], 600 / (900 + 1000 - 600 - 84 ** 0.5), places=3)
        self.assertEqual({r["result"] for r in env.rows(out["OUTPUT"])}, {"found", "false alarm", "missed"})
        out, _ = run("roadaccuracy", FOUND=found, TRUTH=lines(*self.TRUTH, crs="EPSG:4326"), AREA=boxes((0, -20, 500, 20)))
        self.assertAlmostEqual(out["F1"], 1, places=3)

    def test_nothing_found_and_nothing_to_compare_with(self):
        out, _ = run("roadaccuracy", FOUND=lines(), TRUTH=lines(*self.TRUTH))
        self.assertEqual((out["F1"], out["COMPLETENESS"], out["QUALITY"]), (0, 0, 0))
        with self.assertRaisesRegex(Exception, "no real roads"):
            run("roadaccuracy", FOUND=lines(*self.TRUTH), TRUTH=lines())


class Density(unittest.TestCase):
    def test_length_per_area_and_class(self):
        ways = lines([(0, 500), (3000, 500)], [(500, 0), (500, 1000)], fields="kind:string", values=[["main"], ["branch"]])
        areas = boxes((0, 0, 1000, 1000), (1000, 0, 2000, 1000), (0, 5000, 1000, 6000), fields="name:string",
                      values=[["A"], ["B"], ["C"]])
        out, log = run("roaddensity", ROADS=ways, ZONES=areas, NAME="name", CLASS="kind")
        rows = {r["name"]: r for r in env.rows(out["OUTPUT"])}
        for name, km in (("A", 2), ("B", 1), ("C", 0)):
            self.assertAlmostEqual(rows[name]["road_km"], km, delta=0.002, msg=log.text)
            self.assertAlmostEqual(rows[name]["km_per_km2"], km, delta=0.002)
        self.assertEqual([(r["area"], r["class"], round(r["road_km"], 2)) for r in env.rows(out["TABLE"])],
                         [("A", "branch", 1.0), ("A", "main", 1.0), ("B", "main", 1.0)])
        self.assertAlmostEqual(out["KM_PER_KM2"], 1, delta=0.002)

    def test_layers_in_degrees_and_a_geopackage(self):
        ways = lines([(0, 500), (3000, 500)], crs="EPSG:4326")
        areas = env.vector("PolygonZ", [_to_degrees(box(0, 0, 1000, 1000))], crs="EPSG:4326")
        path = str(env.TMP / "density.gpkg")
        out, _ = run("roaddensity", ROADS=ways, ZONES=areas, OUTPUT=path)
        self.assertAlmostEqual(out["KM_PER_KM2"], 1, delta=0.002)
        self.assertTrue(Path(path).exists())


class Crossings(unittest.TestCase):
    def test_place_angle_name_and_order(self):
        ways = lines([(0, 100), (1000, 100)])
        # The first stream is split exactly at the road, the second one crosses at 45 degrees, the last one only comes near.
        streams = lines([(200, 0), (200, 100)], [(200, 100), (200, 300)], [(500, 0), (700, 200)], [(800, 0), (800, 95)],
                        fields="name:string,strahler:int", values=[["Alo", 2], ["Alo", 3], ["Bia", 1], ["Cik", 1]])
        out, log = run("streamcrossings", ROADS=ways, STREAMS=streams, NAME="name", ORDER="strahler")
        rows = env.rows(out["OUTPUT"])
        self.assertEqual([(r["stream"], r["strm_order"], r["angle_deg"]) for r in rows], [("Alo", 3, 90), ("Bia", 1, 45)],
                         log.text)
        point = [f.geometry().asPoint() for f in out["OUTPUT"].getFeatures()][1]
        self.assertAlmostEqual(point.x() - WEST, 600, places=3)

    def test_a_road_on_the_stream_is_reported(self):
        out, log = run("streamcrossings", ROADS=lines([(0, 0), (100, 0)]), STREAMS=lines([(50, 0), (80, 0)]))
        self.assertEqual(out["COUNT"], 0)
        self.assertIn("exactly on a stream", log.text)


class Route(unittest.TestCase):
    def terrain(self, slope=0.0, size=(100, 100), **kwargs):
        """Ground that rises from the bottom to the top; cells of 10 m."""
        rows = np.arange(size[0], dtype=np.float32)[::-1, None] * 10 * slope
        return env.raster(np.repeat(rows, size[1], axis=1).astype(np.float32), 10.0, **kwargs)

    def points(self, *places):
        return env.vector("Point", [f"POINT({WEST + x} {NORTH - y})" for x, y in places])

    def plan(self, dem, start=(105, 505), end=(905, 505), **kwargs):
        return run("leastcostroute", DEM=dem, START=f"{WEST + start[0]},{NORTH - start[1]} [EPSG:32750]",
                   END=f"{WEST + end[0]},{NORTH - end[1]} [EPSG:32750]", **kwargs)

    def test_level_land_gives_a_straight_line(self):
        out, log = self.plan(self.terrain())
        row, = env.rows(out["OUTPUT"])
        self.assertEqual((row["length_m"], row["max_grade"], row["crossings"]), (800, 0, 0), log.text)

    def test_a_steep_slope_is_climbed_within_the_limit(self):
        # 200 m to climb with at most 10 %: the road needs at least 2 km for a distance of 1 km.
        out, _ = self.plan(self.terrain(0.2, (120, 120)), (605, 1105), (605, 105), GRADE=10)
        row, = env.rows(out["OUTPUT"])
        self.assertLessEqual(row["max_grade"], 10)
        self.assertTrue(2000 <= row["length_m"] < 2400, row)
        self.assertAlmostEqual(row["climb_m"], 200, places=2)
        shape = next(out["OUTPUT"].getFeatures()).geometry()
        self.assertAlmostEqual(shape.vertexAt(0).z(), 18, places=3)  # the line carries the heights
        page = Path(out["REPORT"]).read_text(encoding="utf-8")
        self.assertIn("not a road design", page)
        self.assertIn("Steepest (%)", page)

    def test_areas_to_avoid_missing_data_and_costs(self):
        # Closed land from the top down to y = 700, so the shortest way passes below it.
        wall = boxes((480, 0, 520, 700))
        shortest = 2 * np.hypot(395, 200)
        out, _ = self.plan(self.terrain(), AVOID=wall)
        self.assertTrue(shortest < out["LENGTH_KM"] * 1000 < 1.06 * shortest, out)
        dem = np.zeros((100, 100), np.float32)
        dem[:70, 48:52] = -999
        same, _ = self.plan(env.raster(dem, 10.0, nodata=-999))
        self.assertEqual(same["LENGTH_KM"], out["LENGTH_KM"])
        cost = np.ones((100, 100), np.float32)
        cost[:70, 48:52] = 50
        same, _ = self.plan(self.terrain(), COST=env.raster(cost, 10.0))
        self.assertAlmostEqual(same["LENGTH_KM"], out["LENGTH_KM"], places=1)
        with self.assertRaisesRegex(Exception, "above 0 everywhere"):
            self.plan(self.terrain(), COST=env.raster(cost - 1, 10.0))
        with self.assertRaisesRegex(Exception, "No route stays"):
            self.plan(self.terrain(), AVOID=boxes((480, -10, 520, 1010)))
        with self.assertRaisesRegex(Exception, "start point 1 lies outside"):
            self.plan(self.terrain(), AVOID=boxes((50, 400, 200, 600)))

    def test_a_stream_is_crossed_only_when_the_detour_is_longer(self):
        stream = lines([(500, -10), (500, 945)])  # the way around it is 400 m longer
        for cost, crossings in ((100, 1), (2000, 0)):
            out, _ = self.plan(self.terrain(), STREAMS=stream, CROSSING=cost)
            self.assertEqual(env.rows(out["OUTPUT"])[0]["crossings"], crossings)

    def test_every_start_goes_to_the_nearest_end(self):
        out, _ = run("leastcostroute", DEM=self.terrain(), STARTS=self.points((105, 105), (105, 805)),
                     ENDS=self.points((905, 105), (505, 805)))
        self.assertEqual([r["length_m"] for r in env.rows(out["OUTPUT"])], [800, 400])
        with self.assertRaisesRegex(Exception, "Choose the end of the road"):
            run("leastcostroute", DEM=self.terrain(), STARTS=self.points((105, 105)))

    def test_a_terrain_model_in_degrees_and_one_that_is_too_large(self):
        warped = str(env.TMP / "dem_degrees.tif")
        gdal.Warp(warped, self.terrain(), dstSRS="EPSG:4326", dstNodata=-999)
        out, _ = self.plan(warped)
        self.assertAlmostEqual(out["LENGTH_KM"], 0.8, delta=0.02)
        with self.assertRaisesRegex(Exception, "larger cell size"):
            self.plan(self.terrain(size=(2100, 2100)))


class Network(unittest.TestCase):
    def test_networks_gaps_and_dead_ends(self):
        ways = lines([(0, 0), (100, 0)], [(50, 0), (50, 80)], [(53, 80), (200, 80)], [(500, 0), (500, 900)],
                     [(300, 0), (400, 0), (400, 50), (350, 50), (350, 0)], fields="id:int", values=[[i] for i in range(5)])
        out, log = run("networkcheck", INPUT=ways)
        # Road 1 ends in the middle of road 0; road 2 starts 3 m beside the end of road 1; road 4 is a loop with a tail.
        rows = {r["id"]: (r["network"], round(r["network_km"], 2)) for r in env.rows(out["OUTPUT"])}
        self.assertEqual(rows, {0: (3, 0.18), 1: (3, 0.18), 2: (4, 0.15), 3: (1, 0.9), 4: (2, 0.25)}, log.text)
        problems = sorted((r["road_id"], r["problem"], None if r["problem"] == "dead end" else r["gap_m"])
                          for r in env.rows(out["PROBLEMS"]))
        self.assertEqual([p[1:] for p in problems if p[1] == "gap"], [("gap", 3.0)] * 2)
        self.assertEqual((out["NETWORKS"], out["GAPS"], out["DEAD_ENDS"]), (4, 2, 6))

    def test_a_ring_has_no_ends_and_an_empty_layer_is_an_error(self):
        out, _ = run("networkcheck", INPUT=lines([(0, 0), (3, 0), (3, 3), (0, 0)], crs="EPSG:4326"))
        self.assertEqual((out["NETWORKS"], out["GAPS"], out["DEAD_ENDS"]), (1, 0, 0))
        with self.assertRaisesRegex(Exception, "no lines"):
            run("networkcheck", INPUT=lines())


if __name__ == "__main__":
    unittest.main()
