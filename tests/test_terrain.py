"""Terrain and hydrology on synthetic surfaces whose answer is known."""
import unittest
from heapq import heappop, heappush
from pathlib import Path
from unittest import mock

import numpy as np
from osgeo import gdal
from qgis.core import QgsProcessingException

from tests import env
from forestry_toolkit.algorithms.base import number
from forestry_toolkit.core import hydro, terrain


def flood(z):
    """Priority-Flood of Barnes et al. (2014) cell by cell with a queue: slow, but plainly right."""
    around = lambda r, c: [(r + a, c + b) for a, b in hydro.STEPS]  # noqa: E731
    known = lambda r, c: 0 <= r < z.shape[0] and 0 <= c < z.shape[1] and not np.isnan(z[r, c])  # noqa: E731
    out, seen = np.full(z.shape, np.nan, np.float32), np.zeros(z.shape, bool)
    queue = [(z[r, c], r, c) for r, c in np.argwhere(~np.isnan(z)) if not all(known(*n) for n in around(r, c))]
    queue.sort()
    for _, r, c in queue:
        seen[r, c] = True
    while queue:
        height, r, c = heappop(queue)
        out[r, c] = height
        for n in around(r, c):
            if known(*n) and not seen[n]:
                seen[n] = True
                heappush(queue, (max(height, z[n]), *n))
    return out


def rough(seed, shape=(37, 52), step=0.0):
    """Random surface with pits, a hole and a missing corner. step > 0 rounds the heights, which makes many flats."""
    rng = np.random.default_rng(seed)
    z = (rng.normal(0, 1, shape) + np.add.outer(np.sin(np.arange(shape[0]) / 5), np.cos(np.arange(shape[1]) / 7)) * 2
         ).astype(np.float32)
    z[10:14, 20:23] = z[:5, :4] = np.nan
    return np.round(z / step) * np.float32(step) if step else z


def read(path):
    return gdal.Open(path).ReadAsArray()


def surface(rows, cols, height, px=2.0, crs=env.UTM, origin=(500000.0, 9900000.0), size=None, unit=None, name=None):
    """
    DEM whose cell centres get height(x, y) with x, y in metres from the top left corner, y downwards.

    size is the cell size in metres when px is in degrees. NaN becomes NoData.
    """
    dx, dy = size or (px, px)
    y, x = np.mgrid[:rows, :cols] + 0.5
    z = np.broadcast_to(height(x * dx, y * dy), (rows, cols)).astype(np.float32)
    path = env.raster(np.where(np.isnan(z), np.float32(-9999), z), px, origin, crs, -9999, name)
    if unit:
        ds = gdal.Open(path, gdal.GA_Update)
        ds.GetRasterBand(1).SetUnitType(unit)
        ds.FlushCache()
    return path


def box(x0, y0, x1, y1, px=1.0, origin=(500000.0, 9900000.0)):
    """Polygon between metres (times px) from the top left corner, y downwards."""
    x0, x1, y0, y1 = origin[0] + x0 * px, origin[0] + x1 * px, origin[1] - y0 * px, origin[1] - y1 * px
    return f"POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))"


class Slope(unittest.TestCase):
    def test_plane_has_its_slope_everywhere_in_any_crs_and_unit(self):
        rise = lambda x, y: 100 + 0.09 * x + 0.12 * y  # noqa: E731 - 15 % in total
        degree = 78846.8, 111132.0  # metres per degree of longitude and latitude at 45 degrees
        mercator = 1 / np.cosh(8399737.9 / 6378137)  # metres on the ground per map unit at 60 degrees north
        for name, options in {
            "metres": dict(height=rise),
            "feet": dict(height=lambda x, y: rise(x, y) / 0.3048, unit="ft"),
            "degrees": dict(height=rise, px=2e-5, crs="EPSG:4326", origin=(9.0, 45.0003),
                            size=(2e-5 * degree[0], 2e-5 * degree[1])),
            "web mercator": dict(height=rise, px=4.0, crs="EPSG:3857", origin=(1e6, 8399737.9 + 60),
                                 size=(4 * mercator, 4 * mercator)),
            "map and heights in US feet": dict(height=lambda x, y: rise(x, y) / 0.3048, px=2 / 0.3048006, crs="EPSG:2227",
                                               origin=(6e6, 2.1e6), size=(2, 2), unit="US survey foot"),
            "with a hole": dict(height=lambda x, y: np.where(np.hypot(x - 25, y - 25) < 5, np.nan, rise(x, y))),
        }.items():
            with self.subTest(name):
                result, _ = env.run("slopeclasses", INPUT=surface(30, 40, **options))
                slope = read(result["SLOPE"])
                self.assertEqual((slope == -9999).any(), name == "with a hole")
                np.testing.assert_allclose(slope[slope != -9999], 15, atol=0.02)

    def test_degrees_and_classes(self):
        # Three strips of 10, 20 and 45 degrees, 20 cells wide each.
        tilt = np.tan(np.radians([10, 20, 45]))
        path = surface(60, 60, lambda x, y: x * 0 + y * tilt[np.minimum(x // 40, 2).astype(int)])
        result, _ = env.run("slopeclasses", INPUT=path, UNIT=1, LIMITS="15; 30,5")
        slope, kinds = read(result["SLOPE"]), read(result["OUTPUT"])
        for strip, angle in enumerate((10, 20, 45)):
            inner = np.s_[:, strip * 20 + 2:strip * 20 + 18]
            np.testing.assert_allclose(slope[inner], angle, atol=0.01)
            self.assertTrue((kinds[inner] == strip + 1).all())
        # The preset is in percent; 15 % is 8.53 degrees, so 10 degrees is the second class.
        kinds = read(env.run("slopeclasses", INPUT=path, UNIT=1)[0]["OUTPUT"])
        self.assertEqual([kinds[30, c] for c in (10, 30, 50)], [2, 3, 4])

    def test_area_per_class_and_block(self):
        # 40 % on the left and 10 % on the right half of 100 x 60 m.
        path = surface(30, 50, lambda x, y: y * np.where(x < 50, 0.4, 0.1))
        blocks = env.vector("Polygon", [box(0, 0, 40, 60), box(60, 0, 140, 60), box(300, 0, 310, 10)], "name:string",
                            [["left"], ["right"], ["outside"]])
        result, log = env.run("slopeclasses", INPUT=path, POLYGONS=blocks, LIMITS="5, 20, 60")
        left, right, outside = env.rows(result["STATS"])
        self.assertEqual([(r["name"], r["slope_pct"]) for r in (left, right)], [("left", 40), ("right", 10)])
        self.assertAlmostEqual(left["c3_ha"], 0.24, delta=3e-4)  # UTM lengths are up to 0.04 % too short
        self.assertAlmostEqual(right["c2_ha"], 0.24, delta=3e-4)
        self.assertEqual((number(outside["slope_pct"]), outside["c1_ha"]), (None, 0))
        self.assertIn("20-60 %", log.text)
        self.assertIn("5-20 %", Path(result["REPORT"]).read_text(encoding="utf-8"))

    def test_same_slope_as_gdal(self):
        path = env.raster(np.random.default_rng(1).normal(0, 1, (60, 70)).astype(np.float32), 3.0)
        slope = read(env.run("slopeclasses", INPUT=path)[0]["SLOPE"])
        other = gdal.DEMProcessing("", path, "slope", format="MEM", slopeFormat="percent", computeEdges=True)
        alike = np.abs(slope - other.ReadAsArray()) < 1e-3
        self.assertEqual(np.argwhere(~alike).tolist(), [[0, 0], [0, 69], [59, 0], [59, 69]])  # GDAL guesses its corners

    def test_cone_and_presets(self):
        path = surface(81, 81, lambda x, y: 500 - 0.3 * np.hypot(x - 81, y - 81))
        result, _ = env.run("slopeclasses", INPUT=path)
        slope, kinds = read(result["SLOPE"]), read(result["OUTPUT"])
        y, x = np.mgrid[:81, :81] - 40
        self.assertLess(np.abs(slope[np.hypot(x, y) > 5] - 30).max(), 0.6)
        self.assertEqual(set(np.unique(kinds[np.hypot(x, y) > 5])), {3})
        for preset, kind in ((1, 4), (2, 8)):
            kinds = read(env.run("slopeclasses", INPUT=path, CLASSES=preset)[0]["OUTPUT"])
            self.assertIn(kind, np.unique(kinds))

    def test_wrong_input_is_refused_with_a_reason(self):
        image = env.raster(np.zeros((3, 9, 9), np.uint8))
        plain, empty = surface(9, 9, lambda x, y: x), surface(9, 9, lambda x, y: x * np.nan)
        for parameters, message in ((dict(INPUT=image), "image"), (dict(INPUT=plain, LIMITS="20, 10"), "increasing"),
                                    (dict(INPUT=plain, LIMITS="a"), "not a list"),
                                    (dict(INPUT=plain, LIMITS=","), "not a list"), (dict(INPUT=empty), "no data")):
            with self.assertRaisesRegex(QgsProcessingException, message):
                env.run("slopeclasses", **parameters)
        for name in ("landforms", "watershed", "roadsuitability"):
            with self.assertRaisesRegex(QgsProcessingException, "no data"):
                env.run(name, INPUT=empty)


class Position(unittest.TestCase):
    def test_ridges_valleys_and_flat_ground(self):
        # Ridges and valleys that run down the page, 400 m apart, next to a wide plain.
        def height(x, y):
            return np.where(x < 2400, 100 * np.cos(x / 400 * 2 * np.pi), 0)
        path = surface(150, 480, height, px=10.0)
        result, _ = env.run("landforms", INPUT=path, SMALL=100, LARGE=900)
        for name in ("POSITION", "POSITION_LARGE"):
            kinds = read(result[name])[75]
            self.assertEqual([terrain.SLOPE_POSITIONS[kinds[c] - 1] for c in (80, 100, 90)],
                             ["ridge", "valley", "middle slope"])
        self.assertEqual(terrain.SLOPE_POSITIONS[read(result["POSITION"])[75, 400] - 1], "flat")
        forms = read(result["OUTPUT"])[75]
        self.assertEqual([terrain.LANDFORMS[forms[c] - 1] for c in (80, 100, 400)],
                         ["mountain top, high ridge", "canyon, deeply incised stream", "plain"])

    def test_position_equals_the_direct_formula(self):
        rng = np.random.default_rng(2)
        z = rng.normal(0, 5, (40, 45)).astype(np.float32)
        z[12:15, 20:22] = np.nan
        raster = terrain.open_dem(env.raster(np.where(np.isnan(z), np.float32(-9999), z), 2.0, nodata=-9999))
        y, x = np.mgrid[:40, :45] * 2.0
        expected = np.full(z.shape, np.nan)
        for r, c in np.argwhere(~np.isnan(z)):
            expected[r, c] = z[r, c] - np.nanmean(z[np.hypot(y - y[r, c], x - x[r, c]) <= 9])
        expected = (expected - np.nanmean(expected)) / np.nanstd(expected)
        np.testing.assert_allclose(terrain.position(raster, terrain.heights(raster), 9), expected, atol=1e-4)

    def test_radius_must_fit(self):
        path = surface(20, 20, lambda x, y: x, px=10.0)
        with self.assertRaisesRegex(QgsProcessingException, "larger than the small"):
            env.run("landforms", INPUT=path, SMALL=100, LARGE=100)
        with self.assertRaisesRegex(QgsProcessingException, "smaller than one cell"):
            env.run("landforms", INPUT=path, SMALL=5, LARGE=100)
        self.assertIn("larger than the elevation model", env.run("landforms", INPUT=path, SMALL=30, LARGE=150)[1].text)


class Hydrology(unittest.TestCase):
    def test_filled_surface_equals_priority_flood(self):
        for seed in range(6):
            for step in (0, 0.5, 2):
                z = rough(seed, step=step)
                flow = hydro.Flow(z, ~np.isnan(z), 2, 3)
                np.testing.assert_array_equal(flow.crop(flow.z), flood(z), f"seed {seed}, step {step}")

    def test_all_water_finds_a_way_out(self):
        for step in (0, 0.5, 2):
            z = rough(7, step=step)
            flow = hydro.Flow(z, ~np.isnan(z), 2, 3)
            self.assertEqual(sum(map(len, flow.levels)), (~np.isnan(z)).sum())  # a loop would leave cells out
            surface = np.pad(flow.surface(), 1, constant_values=np.nan)
            lower = np.zeros(z.shape, bool)
            for r, c in hydro.STEPS:
                near = surface[1 + r:surface.shape[0] - 1 + r, 1 + c:surface.shape[1] - 1 + c]
                lower |= np.isnan(near) | (near < surface[1:-1, 1:-1])
            self.assertTrue(lower[~np.isnan(z)].all())
            np.testing.assert_allclose(surface[1:-1, 1:-1], flood(z), atol=1e-4)

    def test_accumulation_and_catchments_follow_the_same_paths(self):
        z = rough(3, step=0.5)
        flow = hydro.Flow(z, ~np.isnan(z), 1, 1)
        weight = np.random.default_rng(0).uniform(1, 2, z.shape)
        labels = np.zeros(z.shape, np.int32)
        labels[20, 30], labels[30, 10], labels[5, 40] = 1, 2, 3
        total, owner = np.zeros(z.size), np.zeros(z.shape, int)
        to, wide = flow.to, z.shape[1] + 2
        for r, c in np.argwhere(~np.isnan(z)):
            at = (r + 1) * wide + c + 1
            while at:
                here = at // wide - 1, at % wide - 1
                total[here[0] * z.shape[1] + here[1]] += weight[r, c]
                owner[r, c] = owner[r, c] or labels[here]
                at = to[at]
        np.testing.assert_allclose(flow.accumulate(weight), total.reshape(z.shape))
        np.testing.assert_array_equal(flow.upstream(labels), owner)

    def test_steepest_way_uses_real_distances(self):
        z = np.array([[9, 9, 9], [9, 9, 7.7], [9, 8, 7]], np.float32)
        for dx, dy, offset in ((1, 1, 6), (1, 0.4, 5), (0.5, 3, 1)):  # diagonal, down, right
            with self.subTest(dx=dx, dy=dy):
                self.assertEqual(hydro.Flow(z, np.ones(z.shape, bool), dx, dy).to[12], 12 + offset)

    def test_strahler_order_and_segments(self):
        # Two springs join in row 5, a third one comes in from the side in row 8.
        z = np.full((12, 11), 50, np.float32)
        z[:, 5] = 20 - np.arange(12)
        z[:5, 5] = 50
        for i in range(5):
            z[i, i] = z[i, 10 - i] = z[8, i] = 30 - i
        flow = hydro.Flow(z, np.ones(z.shape, bool), 1, 1)
        found = flow.streams(np.where(z < 50, flow.accumulate(1), 0), 1)
        self.assertEqual([s.order for s in found], [1, 1, 1, 2, 2])
        self.assertEqual([s.after for s in found][-2:], [4, -1])
        for n, segment in enumerate(found[:-1]):
            below = found[segment.after]
            self.assertGreater(segment.after, n)
            self.assertEqual((segment.rows[-1], segment.cols[-1]), (below.rows[0], below.cols[0]))
        self.assertEqual((found[-1].rows[-1], found[-1].cols[-1]), (11, 5))

    def test_empty_model_and_bad_threshold(self):
        with self.assertRaisesRegex(ValueError, "no data"):
            hydro.Flow(np.zeros((4, 4), np.float32), np.zeros((4, 4), bool), 1, 1)
        flow = hydro.Flow(np.zeros((4, 4), np.float32), np.ones((4, 4), bool), 1, 1)
        with self.assertRaisesRegex(ValueError, "larger than zero"):
            flow.streams(flow.accumulate(1), 0)
        self.assertEqual(flow.streams(flow.accumulate(1), 100), [])


def valley(x, y):
    """
    Valley along x = 305 m that falls down the page from y = 105 m, between two ridges 150 m to its sides.

    Everything runs sideways to the valley first. On a ridge both sides are equally steep; the way right is tried first,
    so the left ridge belongs to the valley and the right one does not: 30 cells of 10 m drain into every row.
    """
    side = np.abs(x - 305)
    return 200 - 0.05 * np.abs(y - 105) + 0.5 * np.minimum(side, 300 - side)


class Streams(unittest.TestCase):
    """Valley of 61 x 60 cells of 10 m."""

    def near(self, value, expected):
        self.assertAlmostEqual(value, expected, delta=expected * 0.001)  # UTM areas are 0.08 % too small here

    def test_known_stream_and_catchment(self):
        path = surface(60, 61, valley, px=10.0)
        result, log = env.run("watershed", INPUT=path, MIN_AREA=3)
        features = {f["stream_id"]: f for f in result["STREAMS"].getFeatures()}
        main = max(features.values(), key=lambda f: f["area_ha"])
        line = main.geometry().asPolyline()
        self.assertEqual({round(p.x(), 3) for p in line}, {500305.0})
        self.assertEqual((line[0].y(), line[-1].y()), (9900000 - 195, 9900000 - 600))  # from the 10th row of the valley
        self.near(main["length_m"], 405)
        self.near(main["area_ha"], 0.3 * 50)
        self.assertEqual((main["strahler"], number(main["next_id"])), (1, None))
        self.assertIn("order 1", log.text)

    def test_outlets_are_snapped_and_may_be_nested(self):
        path = surface(60, 61, valley, px=10.0)
        # 15 m beside the stream in row 50, on the stream in row 30, again in row 30, outside, behind the right ridge
        points = env.vector("Point", [f"POINT({500000 + x} {9900000 - y})" for x, y in (
            (290, 505), (305, 305), (306, 304), (-50, 0), (550, 300))], "name:string",
            [["low"], ["high"], ["twice"], ["out"], ["dry"]])
        result, log = env.run("watershed", INPUT=path, MIN_AREA=3, OUTLETS=points, SNAP=20)
        low, high, _ = env.rows(result["CATCHMENTS"])
        self.assertEqual((low["name"], high["name"], low["at_edge"], high["at_edge"]), ("low", "high", False, False))
        # Within 20 m the largest area is two rows down the stream (row 31 or 52): rows 10 to there drain through it.
        self.near(high["total_ha"], 0.3 * 23)
        self.near(high["area_ha"], 0.3 * 23)
        self.near(low["total_ha"], 0.3 * (int(round(low["total_ha"] / 0.3))))
        self.near(low["area_ha"], low["total_ha"] - high["total_ha"])
        self.assertLessEqual(low["moved_m"], 21)
        self.assertIn("5 drains only", log.text)
        self.assertIn("same cell", log.text)
        self.assertIn("outside", log.text)

    def test_model_in_degrees(self):
        width, height = 78846.8 * 1e-4, 111132.0 * 1e-4
        path = surface(60, 41, lambda x, y: 0.5 * np.abs(x - 20.5 * width) - 0.05 * y, px=1e-4, crs="EPSG:4326",
                       origin=(9.0, 45.003), size=(width, height))
        result, _ = env.run("watershed", INPUT=path, MIN_AREA=1)
        stream, = env.rows(result["STREAMS"])
        self.near(stream["area_ha"], 41 * width * 60 * height / 1e4)
        catchment, = env.rows(result["CATCHMENTS"])
        self.near(catchment["area_ha"], stream["area_ha"])
        self.assertTrue(catchment["at_edge"])

    def test_segments_make_a_network_that_covers_everything(self):
        rng = np.random.default_rng(4)
        z = np.cumsum(np.cumsum(rng.normal(0, 1, (80, 90)), 0), 1).astype(np.float32)
        z[40:43, 50:55] = -9999
        result, log = env.run("watershed", INPUT=env.raster(z, 5.0, nodata=-9999), MIN_AREA=0.1)
        streams = {f["stream_id"]: f for f in result["STREAMS"].getFeatures()}
        catchments = {r["stream_id"]: r for r in env.rows(result["CATCHMENTS"])}
        self.assertEqual(set(streams), set(catchments))
        self.assertGreater(max(f["strahler"] for f in streams.values()), 1)
        above = dict.fromkeys(streams, 0.0)
        for n, f in streams.items():
            if number(f["next_id"]) is not None:
                self.assertEqual(f.geometry().asPolyline()[-1], streams[f["next_id"]].geometry().asPolyline()[0])
                above[f["next_id"]] += catchments[n]["total_ha"]
        for n, c in catchments.items():
            self.assertAlmostEqual(c["total_ha"], c["area_ha"] + above[n], places=3)
        self.assertIn("1 gap(s)", log.text)

    def test_filled_model_and_area_raster(self):
        # A bowl 3 m deep in a slope of 10 %: its lowest rim cell decides how full it gets.
        path = surface(40, 40, lambda x, y: 50 - 0.1 * y - 3 * (np.hypot(x - 40, y - 40) < 12), name="bowl.tif")
        result, _ = env.run("watershed", INPUT=path, MIN_AREA=0.05)
        before, after, area = read(path), read(result["FILLED"]), read(result["ACCUMULATION"])
        np.testing.assert_allclose(after, flood(before), atol=1e-3)
        self.assertGreater((after - before).max(), 2)
        self.near(area[-1].sum(), 0.64)  # all water leaves at the lower edge

    def test_limits_are_explained(self):
        path = surface(60, 60, lambda x, y: x + y)
        with self.assertRaisesRegex(QgsProcessingException, "at least 10 cells"):
            env.run("watershed", INPUT=path, MIN_AREA=0.001)
        self.assertIn("No stream found", env.run("watershed", INPUT=path, MIN_AREA=100)[1].text)
        with mock.patch.object(hydro, "MAX_CELLS", 1000):
            with self.assertRaisesRegex(QgsProcessingException, "working pixel size to 3.9 m"):
                env.run("watershed", INPUT=path, MIN_AREA=0.05)
            env.run("watershed", INPUT=path, MIN_AREA=0.05, GSD=3.9)

    def test_cancel_gives_no_result(self):
        with mock.patch.object(env.Log, "isCanceled", lambda self: True):
            for name, parameters in (("watershed", {}), ("slopeclasses", {}), ("landforms", dict(SMALL=10, LARGE=20))):
                result, _ = env.run(name, INPUT=surface(30, 30, lambda x, y: x + y), **parameters)
                self.assertFalse(result.get("OUTPUT") or result.get("STREAMS"))


def at(*points):
    """WKT coordinates of metres from the origin, y upwards."""
    return ",".join(f"{500000 + x} {9900000 + y}" for x, y in points)


def round_line(length, width):
    """Area within width of a straight line; the round ends together are a polygon with 32 corners."""
    return 2 * width * length + 16 * np.sin(np.pi / 16) * width ** 2


class Buffers(unittest.TestCase):
    def zones(self, **parameters):
        result, log = env.run("riparianbuffer", **parameters)
        return {r["buffer_m"]: r["area_ha"] * 1e4 for r in env.rows(result["ZONES"])}, result, log

    def near(self, value, expected):
        self.assertAlmostEqual(value, expected, delta=expected * 0.002)

    def test_one_width_and_conflicts(self):
        river = env.vector("LineString", [f"LINESTRING({at((0, 0), (100, 0))})"])
        plan = env.vector("Polygon", [f"POLYGON(({at(*ring)}))" for ring in (
            ((0, 0), (50, 0), (50, 40), (0, 40), (0, 0)), ((40, 0), (60, 0), (60, 10), (40, 10), (40, 0)),
            ((0, 200), (50, 200), (50, 240), (0, 240), (0, 200)))], "name:string", [["A <b>"], ["B"], ["far"]])
        zones, result, log = self.zones(RIVERS=river, WIDTH=20, PLAN=plan, NAME="name")
        self.near(zones[20], round_line(100, 20))
        a, b = env.rows(result["CONFLICTS"])
        self.near(a["block_ha"], 0.2)
        self.near(a["inside_ha"], 0.1)
        self.assertAlmostEqual(a["inside_pct"], 50, delta=0.1)
        self.assertAlmostEqual(b["inside_pct"], 100, delta=0.1)
        self.assertIn("0.11 ha in 2 area(s)", log.text)  # the two overlap on 100 m2, which count once
        page = Path(result["REPORT"]).read_text(encoding="utf-8")
        self.assertIn("A &lt;b&gt;", page)

    def test_polygons_that_cross_themselves_still_count(self):
        # Two triangles that meet at a point; QGIS stops on such polygons only if the user did not switch that off.
        crossed = env.vector("Polygon", [f"POLYGON(({at((0, -50), (100, 50), (100, -50), (0, 50), (0, -50))}))"])
        river = env.vector("LineString", [f"LINESTRING({at((0, 0), (100, 0))})"])
        block, = env.rows(self.zones(RIVERS=river, WIDTH=10, PLAN=crossed)[1]["CONFLICTS"])
        self.near(block["block_ha"], 0.5)
        self.near(block["inside_ha"], 0.18)
        self.assertGreater(self.zones(RIVERS=crossed, WIDTH=1)[0][1], 5000)

    def test_width_from_a_field_or_classes(self):
        lines = [f"LINESTRING({at((0, y), (100, y))})" for y in (0, 30, 500, 1000)]
        river = env.vector("LineString", lines, "w:double", [[10], [20], [0], [None]])
        zones, _, log = self.zones(RIVERS=river, FIELD="w")
        self.assertEqual(set(zones), {10, 20})
        self.near(zones[20], round_line(100, 20))
        self.near(zones[10], round_line(100, 10))  # 30 m apart they only touch
        self.assertIn("1 river(s) have no width", log.text)
        self.assertEqual(set(self.zones(RIVERS=river, FIELD="w", WIDTH=5)[0]), {5, 10, 20})
        near = env.vector("LineString", lines[:2], "order:int", [[1], [4]])
        zones, _, _ = self.zones(RIVERS=near, FIELD="order", CLASSES="3: 50; 1: 25")
        self.near(zones[50], round_line(100, 50))
        both = 16 * np.sin(np.pi / 16)
        self.assertLess(zones[25], round_line(100, 25) - 100 * 45 + both)  # only what the wide zone leaves

    def test_river_polygon_in_degrees(self):
        river = env.vector("Polygon", ["POLYGON((9 45,9.001 45,9.001 45.0002,9 45.0002,9 45))"], crs="EPSG:4326")
        zones, result, _ = self.zones(RIVERS=river, WIDTH=10)
        w, h = 78.8468, 22.2264
        self.near(zones[10], w * h + 20 * (w + h) + 16 * np.sin(np.pi / 16) * 100)
        self.assertEqual(result["ZONES"].crs().authid(), "EPSG:32632")

    def test_missing_settings_are_explained(self):
        river = env.vector("LineString", [f"LINESTRING({at((0, 0), (100, 0))})"], "w:double", [[None]])
        for parameters, message in ((dict(), "Enter a width"), (dict(CLASSES="1: 20"), "Choose the field"),
                                    (dict(FIELD="w", CLASSES="1-20"), "not a list of width"),
                                    (dict(FIELD="w"), "No river has a width")):
            with self.assertRaisesRegex(QgsProcessingException, message):
                env.run("riparianbuffer", RIVERS=river, **parameters)


class Earthwork(unittest.TestCase):
    """Level ground at 100 m, 60 x 80 m. Afterwards 10 x 10 m lie 2 m higher and 5 x 10 m lie 1 m lower."""

    @staticmethod
    def after(x, y):
        raised, lowered = (x > 10) & (x < 20) & (y > 10) & (y < 20), (x > 40) & (x < 45) & (y > 10) & (y < 20)
        return 100 + 2.0 * raised - 1.0 * lowered + 0.0 * x

    def near(self, value, expected):
        self.assertAlmostEqual(value, expected, delta=max(abs(expected) * 0.001, 1e-6))

    def test_known_volumes(self):
        before = surface(60, 80, lambda x, y: 100 + 0 * x, px=1.0)
        finer = surface(240, 320, self.after, px=0.25)
        feet = surface(60, 80, lambda x, y: self.after(x, y) / 0.3048, px=1.0, unit="ft")
        for after in (finer, feet):
            result, _ = env.run("cutfill", BEFORE=before, AFTER=after)
            self.near(result["CUT_M3"], 50)
            self.near(result["FILL_M3"], 200)
            self.near(result["NET_M3"], 150)
        difference = read(result["DIFFERENCE"])
        self.assertAlmostEqual(float(difference[15, 15]), 2, places=4)
        self.assertAlmostEqual(float(difference[15, 42]), -1, places=4)
        page = Path(result["REPORT"]).read_text(encoding="utf-8")
        self.assertIn("1 cm too high", page)
        self.assertIn("48.0 m3", page)  # 1 cm on 4800 m2

    def test_level_and_areas(self):
        pile = surface(60, 80, lambda x, y: np.where(x > 70, np.nan, self.after(x, y)), px=1.0)
        crossed = "POLYGON((500030 9899970,500050 9899950,500050 9899970,500030 9899950,500030 9899970))"
        areas = env.vector("Polygon", [box(5, 5, 25, 25), box(60, 0, 80, 20), box(70, 50, 90, 60), box(500, 0, 510, 9),
                                       crossed], "name:string", [["pile"], ["half"], ["none"], ["out"], ["crossed"]])
        result, log = env.run("cutfill", BEFORE=pile, LEVEL=100, AREAS=areas)
        rows = env.rows(result["VOLUMES"])
        self.near(rows[0]["cut_m3"], 200)
        self.near(rows[0]["net_m3"], -200)
        self.assertEqual([round(number(r["data_pct"]) or 0) for r in rows], [100, 50, 0, 0, 100])
        self.assertIn("3 area(s) are partly without data", log.text)
        self.near(result["CUT_M3"], 200)  # the lowered part lies outside the areas

    def test_small_differences_are_ignored(self):
        noise = np.random.default_rng(3).uniform(-0.05, 0.05, (60, 80))
        before = surface(60, 80, lambda x, y: 100 + 0 * x, px=1.0)
        after = surface(60, 80, lambda x, y: self.after(x, y) + noise, px=1.0)
        result, _ = env.run("cutfill", BEFORE=before, AFTER=after, LOD=0.06)
        self.assertAlmostEqual(result["FILL_M3"], 200, delta=1)
        self.assertAlmostEqual(result["CUT_M3"], 50, delta=1)
        self.assertGreater(env.run("cutfill", BEFORE=before, AFTER=after)[0]["CUT_M3"], 100)

    def test_one_of_two_surfaces(self):
        before = surface(9, 9, lambda x, y: x)
        for parameters in (dict(), dict(AFTER=before, LEVEL=3)):
            with self.assertRaisesRegex(QgsProcessingException, "one of the two"):
                env.run("cutfill", BEFORE=before, **parameters)
        elsewhere = surface(9, 9, lambda x, y: x, origin=(600000.0, 9900000.0))
        with self.assertRaisesRegex(QgsProcessingException, "no cell in common"):
            env.run("cutfill", BEFORE=before, AFTER=elsewhere)


class Erosion(unittest.TestCase):
    def test_uniform_slope_gives_the_rusle_value(self):
        # Desmet and Govers (1996): the mean of all cells of a uniform slope is the LS of the whole slope.
        for rise, rows in ((0.1, 11), (0.2, 100)):
            sine, length = rise / np.hypot(1, rise), rows * 2.0
            rill = sine / 0.0896 / (3 * sine ** 0.8 + 0.56)
            expected = (length / 22.13) ** (rill / (1 + rill)) * (16.8 * sine - 0.5)
            path = surface(rows, 30, lambda x, y: 500 - rise * y)
            result, _ = env.run("erosionrisk", INPUT=path, R=1000, K=0.03, C=0.1)
            self.assertAlmostEqual(result["MEAN_LOSS"] / (3 * expected), 1, delta=0.002)
            self.assertAlmostEqual(float(read(result["LS"])[:, 5:-5].mean() / expected), 1, delta=0.002)
        # 9 % over 22.13 m is the unit plot of the equation: LS is 1 by definition.
        plot = env.run("erosionrisk", INPUT=surface(11, 30, lambda x, y: 9 - 0.09 * y, px=2.0118), R=1, K=1, C=1)[0]
        self.assertAlmostEqual(plot["MEAN_LOSS"], 1, delta=0.01)

    def test_slope_length_is_capped(self):
        path = surface(250, 10, lambda x, y: 500 - 0.2 * y)  # 500 m long, 333 m is row 166
        ls = read(env.run("erosionrisk", INPUT=path, R=1, K=0.01, C=1)[0]["LS"])[:, 5]
        self.assertTrue((np.diff(ls[2:165]) > 0).all())
        np.testing.assert_allclose(ls[170:-2], ls[170], rtol=1e-3)

    def test_factor_rasters_classes_and_warnings(self):
        path = surface(50, 40, lambda x, y: 500 - 0.2 * y)
        cover = surface(25, 20, lambda x, y: np.where(x < 40, 0.001, 1.0), px=4.0)
        result, log = env.run("erosionrisk", INPUT=path, R=5000, K=0.3, C_RASTER=cover, CLASSES=1)
        loss, kinds = read(result["SOIL_LOSS"]), read(result["OUTPUT"])
        self.assertAlmostEqual(float(loss[30, 35] / loss[30, 5]), 1000, delta=1)
        self.assertEqual((kinds[30, 5], kinds[30, 35]), (1, 5))
        self.assertIn("0.1317", log.text)
        self.assertIn("landslides", Path(result["REPORT"]).read_text(encoding="utf-8"))
        with self.assertRaisesRegex(QgsProcessingException, "Enter a number for R"):
            env.run("erosionrisk", INPUT=path, K=0.03, C=0.1)


class Roads(unittest.TestCase):
    def test_score_follows_the_rules(self):
        # Level ground on the left, 27.5 % in the middle and 80 % on the right, all running down the page.
        tilt = np.array([0, 0.275, 0.8])
        path = surface(120, 300, lambda x, y: x * 0 + (y - 120) * tilt[np.minimum(x // 200, 2).astype(int)])
        keep_out = env.vector("Polygon", [box(20, 20, 60, 60)])
        flat = dict(INPUT=path, W_SLOPE=1, W_POSITION=0, RADIUS=50)
        score = read(env.run("roadsuitability", EXCLUDE=keep_out, **flat)[0]["OUTPUT"])
        self.assertEqual([round(float(score[60, c])) for c in (50, 150, 250)], [100, 50, 0])
        self.assertEqual(float(score[20, 20]), 0)
        # A stream along x = 100 m: nothing at the stream, half at 50 m, all from 100 m on.
        stream = env.vector("LineString", ["LINESTRING(500100 9900000,500100 9899760)"])
        score = read(env.run("roadsuitability", STREAMS=stream, W_STREAM=1, **{**flat, "W_SLOPE": 0})[0]["OUTPUT"])
        self.assertEqual([round(float(score[60, c]), -1) for c in (50, 75, 110)], [0, 50, 100])

    def test_weights_and_missing_streams(self):
        path = surface(60, 60, lambda x, y: 5 + 0 * x)
        result, log = env.run("roadsuitability", INPUT=path, RADIUS=20)
        self.assertAlmostEqual(float(read(result["OUTPUT"])[30, 30]), 100 * (50 + 25 / 2) / 75, delta=0.01)
        self.assertIn("left out of the score", log.text)
        with self.assertRaisesRegex(QgsProcessingException, "at least one"):
            env.run("roadsuitability", INPUT=path, RADIUS=20, W_SLOPE=0, W_STREAM=0, W_POSITION=0)


class Profile(unittest.TestCase):
    def test_heights_slopes_and_report(self):
        # 10 % up for 100 m, then 20 % down; the second model lies 5 m higher and is in degrees.
        path = surface(20, 100, lambda x, y: np.where(x < 100, 0.1 * x, 10 - 0.2 * (x - 100)) + 50, name="one.tif")
        line = env.vector("LineString", [f"LINESTRING({at(*ends)})" for ends in (
            ((11, -21), (191, -21)), ((0, 900), (9, 900)))])
        result, log = env.run("elevationprofile", LINES=line, DEMS=[path], STEP=10)
        rows = [r for r in env.rows(result["OUTPUT"]) if number(r["elev_m"]) is not None]
        self.assertEqual(len(rows), 19)
        self.assertEqual([number(r["slope_pct"]) for r in rows[:3]], [None, 10, 10])
        self.assertAlmostEqual(rows[8]["elev_m"], 59.1, delta=0.02)
        self.assertAlmostEqual(rows[8]["dist_m"], 80, delta=0.04)
        self.assertAlmostEqual(rows[-1]["slope_pct"], -20, delta=0.02)
        self.assertIn("1 line(s) lie outside", log.text)
        page = Path(result["REPORT"]).read_text(encoding="utf-8")
        for part in ("<polyline", "Distance along the line (m)", "Height (m)", " m</title>", "Steepest segment"):
            self.assertIn(part, page)

    def test_several_models_on_one_line(self):
        degree = 78846.8, 111132.0
        size = dict(crs="EPSG:4326", px=2e-5, origin=(9.0, 45.0005), size=(2e-5 * degree[0], 2e-5 * degree[1]))
        low = surface(50, 100, lambda x, y: 0.1 * x, name="low.tif", **size)
        high = surface(50, 100, lambda x, y: np.where(x > 100, np.nan, 5 + 0.1 * x), name="high.tif", **size)
        line = env.vector("LineString", ["LINESTRING(9.0001 45.0001,9.0018 45.0001)"], crs="EPSG:4326")
        rows = env.rows(env.run("elevationprofile", LINES=line, DEMS=[low, high])[0]["OUTPUT"])
        first, second = ([r for r in rows if r["dem"] == name] for name in ("low", "high"))
        self.assertEqual(len(first), len(second))
        self.assertAlmostEqual(second[3]["elev_m"] - first[3]["elev_m"], 5, places=3)
        self.assertAlmostEqual(first[-1]["dist_m"], 0.0017 * degree[0], delta=0.05)
        self.assertAlmostEqual(first[20]["slope_pct"], 10, delta=0.05)
        self.assertIsNone(number(second[-1]["elev_m"]))


if __name__ == "__main__":
    unittest.main()
