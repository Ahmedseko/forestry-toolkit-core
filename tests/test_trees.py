"""Tree detection on synthetic imagery with known answers."""
import unittest

import numpy as np

from tests import env
from forestry_toolkit.core import landscape, trees

SPACING, DIAMETER = 9.0, 6.5


def grid(nx, ny, spacing=SPACING, start=8.0):
    return [(start + i * spacing + (spacing / 2 if j % 2 else 0), start + j * spacing * 0.866)
            for j in range(ny) for i in range(nx)]


class NotVegetation(unittest.TestCase):
    """Surfaces without trees. Colour alone would count turbid water and green paint as canopy."""

    SURFACES = {"turbid water": ((104, 126, 123), 1), "flat green surface": ((60, 120, 50), 1),
                "bare soil": ((150, 118, 95), 12), "gravel road": ((165, 158, 150), 12),
                "roof": ((180, 90, 80), 3)}

    def test_no_tree_and_no_canopy(self):
        rng = np.random.default_rng(5)
        for name, (colour, noise) in self.SURFACES.items():
            # brightness varies (shade, grain) far more than hue does
            shade, grain = rng.normal(0, noise, (300, 300)), rng.normal(0, 1, (3, 300, 300))
            image = np.array(colour, float)[:, None, None] + shade + grain
            path = env.raster(np.clip(image, 1, 239).astype(np.uint8), 0.5)
            with self.subTest(name):
                out, _ = env.run("treedetection", INPUT=path, PROFILE=0)
                self.assertEqual(out["COUNT"], 0)
                cover, _ = landscape.canopy(path, 20)
                self.assertEqual(int((cover == 1).sum()), 0)


class DetectRgb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path, cls.truth = env.orthophoto(grid(8, 8), DIAMETER, (84, 80))

    def test_finds_every_palm_at_its_centre(self):
        out, log = env.run("treedetection", INPUT=self.path, PROFILE=1)
        points = [f.geometry().asPoint() for f in out["OUTPUT"].getFeatures()]
        score = trees.accuracy([(p.x(), p.y()) for p in points], self.truth, 1.0)
        self.assertEqual((score["hits"], score["false_alarms"], score["missed"]), (64, 0, 0), log.text)
        self.assertLess(score["rmse"], 0.15)
        self.assertEqual(out["COUNT"], 64)

    def test_no_tree_is_lost_or_doubled_at_tile_seams(self):
        # One 2048 px wide strip processed in small tiles must give the same trees as in one piece.
        from forestry_toolkit.core.raster import Raster
        original = Raster.tiles
        try:
            Raster.tiles = lambda self, size=2048, margin=0: original(self, 97, margin)
            small = trees.detect_rgb(self.path, DIAMETER, 10, 30, 0)
        finally:
            Raster.tiles = original
        whole = trees.detect_rgb(self.path, DIAMETER, 10, 30, 0)
        np.testing.assert_allclose(np.sort(small["x"]), np.sort(whole["x"]), atol=0.02)
        np.testing.assert_allclose(np.sort(small["y"]), np.sort(whole["y"]), atol=0.02)

    def test_excluded_area_and_other_crs(self):
        x, y = self.truth[0]
        box = env.vector("Polygon", [f"POLYGON(({x-2} {y-2},{x+2} {y-2},{x+2} {y+2},{x-2} {y+2},{x-2} {y-2}))"])
        out, log = env.run("treedetection", INPUT=self.path, PROFILE=1, EXCLUDE=box)
        self.assertEqual(out["COUNT"], 63)
        self.assertIn("excluded areas: 1", log.text)

    def test_empty_ground_gives_an_empty_layer(self):
        path, _ = env.orthophoto([], DIAMETER, (30, 30))
        out, _ = env.run("treedetection", INPUT=path, PROFILE=1)
        self.assertEqual(out["COUNT"], 0)

    def test_16_bit_imagery_gives_the_same_count(self):
        from osgeo import gdal
        data = gdal.Open(self.path).ReadAsArray().astype(np.uint16) * 40
        out, _ = env.run("treedetection", INPUT=env.raster(data, 0.1), PROFILE=1)
        self.assertEqual(out["COUNT"], 64)

    def test_result_has_the_raster_crs_when_it_is_in_degrees(self):
        path, truth = env.orthophoto([(10, 10), (20, 20)], DIAMETER, (30, 30))
        from osgeo import gdal
        warped = str(env.TMP / "degrees.tif")
        gdal.Warp(warped, path, dstSRS="EPSG:4326", dstNodata=0)
        out, _ = env.run("treedetection", INPUT=warped, PROFILE=1)
        self.assertEqual(out["OUTPUT"].crs().authid(), "EPSG:4326")
        self.assertEqual(out["COUNT"], len(truth))


class CrownsAndHeights(unittest.TestCase):
    def test_crown_size(self):
        path, truth = env.orthophoto(grid(4, 4, 10), 6.0, (50, 46))
        points = env.vector("Point", [f"POINT({x} {y})" for x, y in truth])
        out, log = env.run("crowndelineation", INPUT=path, TREES=points)
        sizes = [r["diam_m"] for r in env.rows(out["OUTPUT"])]
        self.assertEqual(len(sizes), 16, log.text)
        self.assertAlmostEqual(float(np.mean(sizes)), 6.0, delta=0.6)

    def test_tree_tops_and_heights_from_a_height_model(self):
        yy, xx = np.mgrid[0:200, 0:200] * 0.25
        chm = np.zeros((200, 200), np.float32)
        tops = [(10, 10, 12.0), (25, 12, 20.0), (15, 30, 25.0), (38, 38, 8.0), (30, 5, 3.0)]
        for x, y, h in tops:
            chm = np.maximum(chm, h - 1.5 * ((xx + 0.125 - x) ** 2 + (yy + 0.125 - y) ** 2) ** 0.5 * h / 12)
        out, log = env.run("treedetectionchm", INPUT=env.raster(chm.astype(np.float32), 0.25), MIN_HEIGHT=5)
        heights = sorted(r["height_m"] for r in env.rows(out["OUTPUT"]))
        self.assertEqual(len(heights), 4, log.text)
        np.testing.assert_allclose(heights, [8, 12, 20, 25], atol=0.8)


class Accuracy(unittest.TestCase):
    def test_counts(self):
        truth = env.vector("Point", ["POINT(0 0)", "POINT(10 0)", "POINT(20 0)", "POINT(30 0)"])
        found = env.vector("Point", ["POINT(0.5 0)", "POINT(10 1)", "POINT(10 0.5)", "POINT(50 0)"])
        out, _ = env.run("detectionaccuracy", DETECTED=found, TRUTH=truth)
        self.assertEqual((out["HITS"], out["FALSE_ALARMS"], out["MISSED"]), (2, 2, 2))
        self.assertAlmostEqual(out["F1"], 0.5)
        self.assertAlmostEqual(out["RMSE"], 0.5)

    def test_crowns_match_by_overlap(self):
        def box(x, y=0, size=10):
            return f"POLYGON(({x} {y},{x+size} {y},{x+size} {y+size},{x} {y+size},{x} {y}))"
        truth = env.vector("Polygon", [box(0), box(20), box(40)])
        # shifted by 2 of 10 m: IoU 80 / 120; shifted by 6: 40 / 160, too little
        found = env.vector("Polygon", [box(2), box(26), box(40)])
        out, _ = env.run("detectionaccuracy", DETECTED=found, TRUTH=truth)
        self.assertEqual((out["HITS"], out["FALSE_ALARMS"], out["MISSED"]), (2, 1, 1))
        self.assertAlmostEqual(out["MEAN_IOU"], (80 / 120 + 1) / 2)

    def test_closest_pair_wins(self):
        # The first detection is near both trees; list-order matching would take the wrong one and lose a pair.
        score = trees.accuracy([(1.0, 0), (0.1, 0)], [(0, 0), (2.5, 0)], 2.0)
        self.assertEqual(score["hits"], 2)


def planting(a, b, rotation, lost=(), size=100.0, jitter=0.0, bend=0.0):
    """Planting positions inside a square of +/- size metres; returns (trees, removed) at UTM coordinates."""
    n = int(size / 2) + 5
    i, j = np.mgrid[-n:n + 1, -n:n + 1]
    points = i.ravel()[:, None] * np.array(a, float) + j.ravel()[:, None] * np.array(b, float)
    points = points[(np.abs(points) < size).all(axis=1)]
    gone = np.zeros(len(points), bool)
    for p in lost:
        gone[np.argmin(np.hypot(*(points - p).T))] = True
    if bend:
        points = np.column_stack([points[:, 0], points[:, 1] + points[:, 0] ** 2 / (2 * bend)])
    t = np.radians(rotation)
    points = points @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]])
    points += np.random.default_rng(3).normal(0, jitter, points.shape) + [500000, 9900000]
    return points[~gone], points[gone]


def layer_of(points):
    return env.vector("Point", [f"POINT({x} {y})" for x, y in points])


class Plantation(unittest.TestCase):
    LOST = [(0, 0), (27, 31), (-40, 12), (45, -50), (-9, -60), (0.1, 62)]

    def check(self, a, b, shape, spacing, across, per_ha, **kwargs):
        points, gone = planting(a, b, lost=self.LOST, **kwargs)
        out, log = env.run("plantationrows", INPUT=layer_of(points))
        found = np.array([f.geometry().asPoint() for f in out["MISSING"].getFeatures()]).reshape(-1, 2)
        score = trees.accuracy(found, gone, 0.4 * spacing)
        self.assertEqual((score["hits"], score["false_alarms"], score["missed"]), (6, 0, 0), log.text)
        row = env.rows(out["SUMMARY"])[0]
        self.assertEqual((row["pattern"], row["trees"], row["missing"]), (shape, len(points), 6))
        self.assertAlmostEqual(row["in_row_m"], spacing, delta=0.03 * spacing)
        self.assertAlmostEqual(row["between_m"], across, delta=0.03 * across)
        self.assertAlmostEqual(row["plan_ha"], per_ha, delta=0.04 * per_ha)
        in_rows = sum(r["trees"] for r in env.rows(out["ROWS"]))
        self.assertGreaterEqual(in_rows, len(points) - 4, "only the corners may be too short for a row")
        return env.rows(out["ROWS"])

    def test_triangular(self):
        self.check((9, 0), (4.5, 7.794), "triangular", 9, 7.794, 142.6, rotation=23, jitter=0.3)

    def test_rectangular(self):
        rows = self.check((2, 0), (0, 4), "rectangular", 2, 4, 1250, rotation=0, jitter=0.1, size=70)
        self.assertEqual({round(r["azimuth"]) % 180 for r in rows if r["trees"] > 50}, {90})

    def test_bent_rows(self):
        self.check((9, 0), (4.5, 7.794), "triangular", 9, 7.794, 142.6, rotation=10, jitter=0.2, bend=400.0)

    def test_the_given_direction_is_used(self):
        points, _ = planting((9, 0), (4.5, 7.794), 0)
        for azimuth in (30, 90, 150):  # the three directions of a triangular pattern
            out, _ = env.run("plantationrows", INPUT=layer_of(points), AZIMUTH=azimuth)
            self.assertEqual({round(r["azimuth"]) for r in env.rows(out["ROWS"])}, {azimuth})

    def test_blocks_are_separate_and_rows_stay_inside(self):
        points, _ = planting((3, 0), (0, 3), 0, size=45)

        def half(sign):
            x0, x1 = 500000 + sign * 1.5, 500000 + sign * 50
            return f"POLYGON(({x0} 9899900,{x1} 9899900,{x1} 9900100,{x0} 9900100,{x0} 9899900))"
        blocks = env.vector("Polygon", [half(-1), half(1)], "name:string", [["west"], ["east"]])
        out, log = env.run("plantationrows", INPUT=layer_of(points), BLOCKS=blocks, BLOCK_ID="name", AZIMUTH=90)
        self.assertEqual([r["block"] for r in env.rows(out["SUMMARY"])], ["west", "east"], log.text)
        self.assertEqual({r["trees"] for r in env.rows(out["ROWS"])}, {14})
        self.assertEqual(out["MISSING_COUNT"], 0)

    def test_a_weak_detection_at_a_gap_is_reported_as_a_missed_tree(self):
        lost = [(0, 0), (27, 27), (-45, 9), (45, -54)]
        points, gone = planting((9, 0), (0, 9), 0, lost=lost)
        weak = np.vstack([gone[:2] + 1.5, points[:20], gone[2] + (6, 0)])  # two near a gap, one too far from its gap
        out, log = env.run("plantationrows", INPUT=layer_of(points), SUPPORT=layer_of(weak))
        found = {}
        for f in out["MISSING"].getFeatures():
            p = f.geometry().asPoint()
            found[int(np.hypot(*(gone - (p.x(), p.y())).T).argmin())] = f["status"]
        self.assertEqual([found[i] for i in range(4)],
                         ["possible missed tree"] * 2 + ["empty position candidate"] * 2, log.text)
        out, _ = env.run("plantationrows", INPUT=layer_of(points))
        self.assertEqual({f["status"] for f in out["MISSING"].getFeatures()}, {"empty position candidate"})

    def test_a_natural_stand_gives_a_warning(self):
        points = np.random.default_rng(0).random((800, 2)) * 200 + [500000, 9900000]
        _, log = env.run("plantationrows", INPUT=layer_of(points))
        self.assertIn("may not be planted regularly", log.text)

    def test_spacing_and_density(self):
        points, _ = planting((5, 0), (0, 5), 0, size=52)
        area = env.vector("Polygon", [
            "POLYGON((499947.5 9899947.5,500052.5 9899947.5,500052.5 9900052.5,499947.5 9900052.5,499947.5 9899947.5))"])
        out, log = env.run("treespacing", INPUT=layer_of(np.vstack([points, [500001, 9900000]])), CLOSE=2, AREA=area)
        self.assertEqual(out["CLOSE_COUNT"], 2, log.text)
        self.assertAlmostEqual(out["MEDIAN_M"], 5.0, places=3)
        self.assertAlmostEqual(out["TREES_HA"], 400, delta=2)
        self.assertAlmostEqual(out["CLARK_EVANS"], 2.0, delta=0.03)  # a square lattice has exactly 2

    def test_weak_trees_stand_out_even_when_the_light_changes(self):
        path, truth = env.orthophoto(grid(8, 8), DIAMETER, (84, 80))
        from osgeo import gdal
        image = gdal.Open(path).ReadAsArray().astype(np.float32)
        light = np.linspace(0.5, 1.0, image.shape[2])  # half as bright on the left
        yellow = [10, 37, 52]
        for i in yellow:
            col, row = (truth[i][0] - 500000) / 0.1, (9900000 - truth[i][1]) / 0.1
            image[0, int(row) - 32:int(row) + 32, int(col) - 32:int(col) + 32] += 50
        path = env.raster(np.clip(image * light, 0, 255).astype(np.uint8), 0.1)
        out, log = env.run("treevigour", INPUT=path, TREES=layer_of(truth), LIMIT=-5)
        weak = [i for i, r in enumerate(env.rows(out["OUTPUT"])) if r["class"] == "weaker"]
        self.assertEqual(weak, yellow, log.text)


if __name__ == "__main__":
    unittest.main()
