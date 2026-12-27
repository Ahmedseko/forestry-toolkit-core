"""Scan tools on drawn sheets, control points and traverses whose answer is known."""
import math
import unittest

from tests import env
import numpy as np
from osgeo import gdal
from qgis.core import (QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProcessingException, QgsProject,
                       QgsRasterLayer)
from scipy import ndimage

from forestry_toolkit.core.raster import Raster
from forestry_toolkit.core.scan.calibrate import apply, calibrate
from forestry_toolkit.core.scan.traverse import azimuth, traverse
from forestry_toolkit.core.scan.vectorize import vectorize

# The site plan of the self-test that the tracing code of the ArcGIS add-in came with, on a sheet of 2000 x 1500 pixels.
HOUSE = [(300, 300), (900, 300), (900, 560), (1180, 560), (1180, 900), (300, 900)]
PORCH = [(300, 620), (300, 840), (230, 840), (230, 620)]
STOOP = [(520, 300), (520, 230), (700, 230), (700, 300)]
STEPS = [(1180, 640), (1250, 640), (1250, 820), (1180, 820)]
LOT = [(120, 150), (1500, 150), (1500, 1250), (120, 1250)]
LETTERS = {"H": [[(0, 0), (0, 10)], [(7, 0), (7, 10)], [(0, 5), (7, 5)]], "O": [[(0, 0), (7, 0), (7, 10), (0, 10), (0, 0)]],
           "U": [[(0, 0), (0, 10), (7, 10), (7, 0)]], "S": [[(7, 0), (0, 0), (0, 5), (7, 5), (7, 10), (0, 10)]],
           "E": [[(7, 0), (0, 0), (0, 10), (7, 10)], [(0, 5), (5, 5)]]}


def sheet(size, strokes, noise=6.0, blur=1.0, discs=(), seed=1):
    """Grey scan of strokes [(points, width)] whose middle lies exactly on the points. discs are cut out of the ink first."""
    w, h = size
    ink, rng = np.zeros((h, w), np.float32), np.random.default_rng(seed)

    def stroke(points, width):
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            a, b = (max(int(min(p) - width), 0) for p in ((x0, x1), (y0, y1)))
            c, d = (int(max(p) + width) + 2 for p in ((x0, x1), (y0, y1)))
            part = ink[b:d, a:c]
            y, x = np.mgrid[:part.shape[0], :part.shape[1]] + 0.5
            x, y, dx, dy = x + a - x0, y + b - y0, x1 - x0, y1 - y0
            t = np.clip((x * dx + y * dy) / max(dx * dx + dy * dy, 1e-9), 0, 1)
            np.maximum(part, np.clip(width / 2 + 0.5 - np.hypot(x - t * dx, y - t * dy), 0, 1), out=part)

    for points, width in strokes:
        stroke(points, width)
    turn = np.linspace(0, 2 * np.pi, 41)
    for x, y, r in discs:
        yy, xx = np.ogrid[:h, :w]
        ink[(xx + 0.5 - x) ** 2 + (yy + 0.5 - y) ** 2 < r * r] = 0
        stroke(list(zip(x + r * np.cos(turn), y + r * np.sin(turn))), 2)
    grey = ndimage.gaussian_filter((245 - np.linspace(0, 6, w)) * (1 - ink), blur)
    return np.clip(grey + rng.normal(0, noise, (h, w)), 0, 255).astype(np.uint8)


def site_plan(degrees=0.4):
    """(strokes, function that turns plan coordinates into sheet coordinates): walls, porch, steps, dashes, ticks, text."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    place = np.array([[1.002 * c, -s, 37.3], [0.999 * s, 0.999 * c, 21.6]])

    def on_sheet(points):
        return [tuple(p) for p in (np.c_[np.array(points, float), np.ones(len(points))] @ place.T).tolist()]

    strokes = [(HOUSE + HOUSE[:1], 8), (PORCH + PORCH[:1], 4), (STOOP + STOOP[:1], 4), (STEPS + STEPS[:1], 4)]
    strokes += [([(1180, y), (1250, y)], 3) for y in (680, 720, 760, 800)]
    strokes += [([(x, 300), (x + 22, 328)], 3) for x in range(330, 880, 55)]  # hatching on two walls
    strokes += [([(1180, y), (1152, y + 18)], 3) for y in range(600, 880, 55)]
    for a, b in zip(np.array(LOT, float), np.array(LOT[1:] + LOT[:1], float)):
        length = np.hypot(*(b - a))
        strokes += [([a + (b - a) * t / length, a + (b - a) * min(t + 46, length) / length], 5)
                    for t in range(0, int(length), 68)]
    strokes += [([(100, y), (1450, y)], 3) for y in (1100, 1160)]
    for word_x, word_y in ((520, 640), (380, 1000), (700, 90)):
        strokes += [([(word_x + 24 * i + 2.4 * x, word_y + 2.4 * y) for x, y in line], 2)
                    for i, letter in enumerate("HOUSE") for line in LETTERS[letter]]
    return [(on_sheet(points), width) for points, width in strokes], on_sheet


def plain_image(array, name):
    """PNG without coordinates."""
    memory = gdal.GetDriverByName("MEM").Create("", array.shape[1], array.shape[0], 1, gdal.GDT_Byte)
    memory.GetRasterBand(1).WriteArray(array)
    path = str(env.TMP / name)
    gdal.GetDriverByName("PNG").CreateCopy(path, memory)
    return path


def polygon(points):
    return QgsGeometry.fromPolygonXY([[QgsPointXY(*p) for p in [*points, points[0]]]])


def shapes_of(result):
    out = []
    for _, wkb in result["faces"]:
        out.append(QgsGeometry())
        out[-1].fromWkb(wkb)
    return out


def compare(found, truth):
    """(intersection over union, mean and largest distance between the borders)."""
    a, b = (QgsGeometry(g.constGet().boundary()) for g in (found, truth))
    away = []
    for line, other in ((a, b), (b, a)):
        dense = line.densifyByDistance(2)  # needs a name: vertices() of a temporary geometry reads freed memory
        away += [other.distance(QgsGeometry.fromPointXY(QgsPointXY(v))) for v in dense.vertices()]
    return (found.intersection(truth).area() / found.combine(truth).area(), float(np.mean(away)), max(away))


def covered(shapes, truth):
    """Union of the shapes that lie mostly inside the true polygon."""
    return QgsGeometry.unaryUnion([s for s in shapes if s.intersection(truth).area() > 0.6 * s.area()])


class Tracing(unittest.TestCase):
    def test_site_plan(self):
        for degrees, noise, blur in ((0.4, 6, 1.0), (0.4, 18, 1.6), (3.0, 6, 1.0)):
            with self.subTest(degrees=degrees, noise=noise):
                strokes, on_sheet = site_plan(degrees)
                path = plain_image(sheet((2000, 1500), strokes, noise, blur), f"plan_{degrees}_{noise}.png")
                result = vectorize(Raster(path))
                shapes = shapes_of(result)
                self.assertEqual(len(shapes), 9)  # house, porch, stoop, 5 steps and the lot around them
                extra = [covered(shapes, polygon(on_sheet(p))) for p in (PORCH, STOOP, STEPS)]
                for found, part in zip(extra, (PORCH, STOOP, STEPS)):
                    iou, mean, worst = compare(found, polygon(on_sheet(part)))
                    self.assertGreater(iou, 0.99)
                    self.assertLess(mean, 0.15)
                house = next(s for s in shapes if s.contains(QgsPointXY(*on_sheet([(600, 700)])[0])))
                iou, mean, worst = compare(house, polygon(on_sheet(HOUSE)))
                self.assertGreater(iou, 0.999)
                self.assertLess(mean, 0.15)
                self.assertLess(worst, 0.6)
                # The dashed border closes, and all areas together fill it without gaps or overlaps.
                whole = QgsGeometry.unaryUnion(shapes)
                self.assertGreater(compare(whole, polygon(on_sheet(LOT)))[0], 0.999)
                self.assertAlmostEqual(sum(s.area() for s in shapes), whole.area(), 5)
                self.assertLess(result["quality"]["mean_offset"], 0.15)
                self.assertAlmostEqual(result["settings"]["width"], 5, delta=1.5)

    def test_straight_edges_become_exactly_perpendicular(self):
        strokes, on_sheet = site_plan(3.0)
        result = vectorize(Raster(plain_image(sheet((2000, 1500), strokes), "straight.png")), straight=3)
        house = next(s for s in shapes_of(result) if s.contains(QgsPointXY(*on_sheet([(600, 700)])[0])))
        self.assertGreater(compare(house, polygon(on_sheet(HOUSE)))[0], 0.998)
        ring = np.array([(p.x(), p.y()) for p in house.asPolygon()[0]])
        angles = np.degrees(np.arctan2(*np.diff(ring, axis=0).T)) % 90
        self.assertLess(np.ptp((angles + 45 - angles[0]) % 90), 1e-6)

    def parcels(self):
        """Four parcels with a circle on every corner."""
        x, y = (100.4, 402.7, 700.2), (80.3, 300.6, 520.9)
        lines = [([(a, y[0]), (a, y[2])], 3) for a in x] + [([(x[0], b), (x[2], b)], 3) for b in y]
        return sheet((800, 600), lines, discs=[(a, b, 8) for a in x for b in y]), x, y

    def test_circles_around_corners(self):
        image, x, y = self.parcels()
        shapes = shapes_of(vectorize(Raster(plain_image(image, "circles.png"))))
        self.assertEqual(len(shapes), 4)
        for i in range(2):
            for j in range(2):
                truth = polygon([(x[i], y[j]), (x[i + 1], y[j]), (x[i + 1], y[j + 1]), (x[i], y[j + 1])])
                iou, mean, worst = compare(covered(shapes, truth), truth)
                self.assertGreater(iou, 0.998)
                self.assertLess(worst, 0.4)

    def test_map_coordinates_and_exact_borders(self):
        image, x, y = self.parcels()
        path = env.raster(image, px=0.5)
        result, log = env.run("scanvectorize", INPUT=path)
        areas = env.rows(result["POLYGONS"])
        self.assertEqual((result["AREA_COUNT"], len(areas), result["ISSUE_COUNT"]), (4, 4, 0))
        expected = (x[2] - x[0]) * (y[2] - y[0]) * 0.25
        self.assertAlmostEqual(sum(a["area_m2"] for a in areas) / expected, 1.0008, 3)
        box = QgsGeometry.unaryUnion([f.geometry() for f in result["POLYGONS"].getFeatures()]).boundingBox()
        for value, truth in ((box.xMinimum(), 500000 + x[0] / 2), (box.xMaximum(), 500000 + x[2] / 2),
                             (box.yMaximum(), 9900000 - y[0] / 2), (box.yMinimum(), 9900000 - y[2] / 2)):
            self.assertAlmostEqual(value, truth, delta=0.2)
        # The checks of this toolkit find nothing: neighbours share every vertex.
        check, _ = env.run("overlapsgaps", INPUT=result["POLYGONS"], MIN_AREA=0)
        self.assertEqual((check["OVERLAP_M2"] < 1e-6, check["GAP_M2"] < 1e-6), (True, True))
        nodes, _ = env.run("nodecheck", INPUT=result["POLYGONS"], TOLERANCE=1)
        self.assertEqual([nodes[k + "_COUNT"] for k in ("NEAR_MISS", "UNSNAPPED_VERTEX", "MISSING_VERTEX", "CROSSING")],
                         [0] * 4)
        self.assertIn("Line width (pixels): ", log.text)

    def test_image_without_coordinates_lies_on_itself(self):
        image, x, y = self.parcels()
        path = plain_image(image, "plain.png")
        result, _ = env.run("scanvectorize", INPUT=path)
        layer, lines = QgsRasterLayer(path, "scan"), result["LINES"]
        self.assertFalse(lines.crs().isValid())
        self.assertTrue(layer.extent().contains(lines.extent()))
        self.assertAlmostEqual(lines.extent().yMaximum(), -y[0], delta=0.4)
        self.assertIn("area_px", [f.name() for f in result["POLYGONS"].fields()])

    def test_pages_without_a_drawing(self):
        noise = np.random.default_rng(1).normal(235, 6, (300, 400)).clip(0, 255).astype(np.uint8)
        for name, image in (("noise", noise), ("white", np.full((300, 400), 255, np.uint8)),
                            ("black", np.zeros((300, 400), np.uint8))):
            with self.subTest(name):
                result, log = env.run("scanvectorize", INPUT=plain_image(image, f"{name}.png"))
                self.assertEqual((result["LINE_COUNT"], result["AREA_COUNT"]), (0, 0))
                self.assertIn("No lines were found", log.text)

    def test_page_of_a_pdf(self):
        driver, image = gdal.GetDriverByName("PDF"), self.parcels()[0]
        if driver is None:
            self.skipTest("this GDAL has no PDF driver")
        path = str(env.TMP / "page.pdf")
        driver.CreateCopy(path, gdal.Open(plain_image(image, "page.png")), options=["DPI=150"]).FlushCache()
        self.assertEqual(env.run("scanvectorize", INPUT=f"PDF:1:{path}")[0]["AREA_COUNT"], 4)


class Calibration(unittest.TestCase):
    PIXEL = np.array([(100, 80), (1900, 120), (1850, 1400), (150, 1380), (1000, 750), (600, 300), (1500, 900), (400, 1100)],
                     float)
    MATRICES = {"similarity": [[0.5, 0.05, 500000], [0.05, -0.5, 9900000], [0, 0, 1]],
                "affine": [[0.5, 0.06, 500000], [0.04, -0.52, 9900000], [0, 0, 1]],
                "projective": [[0.5 + 5, 0.06 + 10, 500000], [0.04 + 99, -0.52 + 198, 9900000], [1e-5, 2e-5, 1]]}

    def test_finds_the_exact_transformation(self):
        for kind, matrix in self.MATRICES.items():
            with self.subTest(kind):
                ground = apply(np.array(matrix, float), self.PIXEL)
                fit = calibrate(kind, self.PIXEL, ground)
                corners = np.array([(0, 0), (2000, 0), (2000, 1500), (0, 1500)], float)
                self.assertLess(np.abs(apply(fit["matrix"], corners) - apply(np.array(matrix), corners)).max(), 1e-4)
                self.assertLess(fit["rms"], 1e-4)
                self.assertFalse(fit["suspect"].any())

    def test_names_the_wrong_point_and_only_that(self):
        rng, alarms = np.random.default_rng(5), 0
        ground = apply(np.array(self.MATRICES["affine"]), self.PIXEL)
        for _ in range(60):
            alarms += calibrate("affine", self.PIXEL, ground + rng.normal(0, 0.1, ground.shape))["suspect"].any()
        self.assertLess(alarms, 4)  # 1 % of 60 are expected
        for kind in ("similarity", "affine"):
            given = apply(np.array(self.MATRICES[kind]), self.PIXEL) + rng.normal(0, 0.1, ground.shape)
            given[2] += (3, -4)
            fit = calibrate(kind, self.PIXEL, given)
            self.assertEqual(np.flatnonzero(fit["suspect"]).tolist(), [2])
            self.assertAlmostEqual(fit["without"][2], 5, delta=0.6)
            self.assertLess(np.hypot(*fit["residuals"][2]), 4)  # its residual hides a part of the error

    def test_needs_enough_points(self):
        with self.assertRaisesRegex(ValueError, "at least 3 control points, there are 2"):
            calibrate("affine", self.PIXEL[:2], self.PIXEL[:2])
        line = np.array([(0, 0), (10, 10), (20, 20), (30, 30)], float)
        with self.assertRaisesRegex(ValueError, "on one line"):
            calibrate("affine", line, line)
        self.assertIsNone(calibrate("affine", self.PIXEL[:3], self.PIXEL[:3])["without"])

    def test_writes_the_scan_in_the_right_place(self):
        image = np.full((300, 400), 230, np.uint8)
        image[95:105, 245:255] = 0  # a square around column 250, row 100
        path, pixel = plain_image(image, "square.png"), np.array([(20, 30), (380, 25), (390, 280), (15, 290), (200, 150)])
        for number, (kind, matrix) in enumerate(self.MATRICES.items()):
            for by in ("fields", "positions", "degrees"):
                with self.subTest(kind=kind, by=by):
                    matrix = np.array(matrix, float)
                    ground, crs = apply(matrix, pixel), env.UTM
                    if by == "degrees":
                        change = QgsCoordinateTransform(env.crs(), env.crs("EPSG:4326"), QgsProject.instance())
                        ground = np.array([list(change.transform(QgsPointXY(*p))) for p in ground.tolist()])
                        crs = "EPSG:4326"
                    drawn = by == "positions"
                    points = env.vector("Point" if drawn else "None", [f"Point({c} {-r})" if drawn else None
                                                                       for c, r in pixel],
                                        "gx:double,gy:double,c:double,r:double",
                                        [[*g, c, -r] for g, (c, r) in zip(ground.tolist(), pixel.tolist())], crs="")
                    where = {} if drawn else {"COLUMN": "c", "ROW": "r"}
                    result, log = env.run("scancalibrate", INPUT=path, POINTS=points, X="gx", Y="gy", CRS=crs, KIND=number,
                                          **where)
                    self.assertLess(result["RMS_M"], 0.01)
                    self.assertEqual(result["SUSPECT_COUNT"], 0)
                    out = Raster(result["OUTPUT"])
                    seen, dark = out.read((2,))[0] > 0, out.read((1,))[0] < 115
                    row, col = np.nonzero(seen & dark)
                    x, y = out.xy(col.mean(), row.mean())
                    expected = apply(matrix, [(250, 100)])[0]
                    self.assertLess(math.hypot(x - expected[0], y - expected[1]), 0.15)  # a third of a pixel
                    self.assertEqual(result["RESIDUALS"].crs(), env.crs())


class Traverse(unittest.TestCase):
    def test_bearings(self):
        for value, degrees in ((125.504, 125.504), ("125 30 15", 125.504166667), ("125°30'15\"", 125.504166667),
                               ("N 45 30 00 E", 45.5), ("S 88-16-11 E", 91.730277778), ("S 45.5° W", 225.5),
                               ("N 10°15' W", 349.75), ("n10w", 350), ("U 45 T", 45), ("S 45 B", 225), ("N 0 E", 0),
                               (360, 0)):
            with self.subTest(value):
                self.assertAlmostEqual(azimuth(value), degrees, 8)
        for value in ("", "north", "N 95 E", "-5", "400", "N 45", "45 E", "N 45 70 00 E"):
            with self.subTest(value), self.assertRaises(ValueError):
                azimuth(value)

    def test_closure_and_compass_rule(self):
        path, closure = traverse([0, 90, 180, 270], [100, 100, 100, 99.7])
        self.assertAlmostEqual(closure["error"], 0.3)
        self.assertAlmostEqual(closure["direction"], 90)
        self.assertAlmostEqual(closure["ratio"], 399.7 / 0.3, 6)
        adjusted, _ = traverse([0, 90, 180, 270], [100, 100, 100, 99.7], adjust=True)
        self.assertEqual(adjusted[-1].tolist(), [0, 0])
        for corner, walked in ((1, 100), (2, 200), (3, 300)):  # every corner moves by its share of the length
            np.testing.assert_allclose(adjusted[corner] - path[corner], [-0.3 * walked / 399.7, 0], atol=1e-12)
        self.assertIsNone(traverse([0, 90, 180, 270], [5, 5, 5, 5])[1]["ratio"])

    def table(self):
        legs = [(3, "S 0 00 00 E", 80), (1, "N 0 0 0 E", 80), (2, "N 90 0 0 E", 120), (4, "S 90 0 0 W", 119.8)]
        return env.vector("None", [None] * 4, "leg:integer,bearing:string,dist:double", legs, crs="")

    def test_parcel_from_a_table(self):
        basic = {"INPUT": self.table(), "BEARING": "bearing", "DISTANCE": "dist", "ORDER": "leg", "CRS": env.UTM,
                 "START": "500000,9900000 [EPSG:32750]"}
        result, log = env.run("traversepolygon", **basic, ADJUST=True)
        shape = next(result["OUTPUT"].getFeatures()).geometry()
        self.assertAlmostEqual(result["ERROR_M"], 0.2)
        self.assertAlmostEqual(shape.area(), 80 * 119.9, delta=0.05)
        self.assertEqual(len(shape.asPolygon()[0]), 5)
        self.assertEqual(shape.vertexAt(0).x(), 500000)
        self.assertEqual([r["leg"] for r in env.rows(result["LEGS"])], [1, 2, 3, 4])
        raw = next(env.run("traversepolygon", **basic)[0]["OUTPUT"].getFeatures()).geometry()
        self.assertEqual(len(raw.asPolygon()[0]), 6)  # the open end stays visible
        feet, _ = env.run("traversepolygon", **basic, UNIT=0.3048, ROTATION=90)
        first = env.rows(feet["LEGS"])[0]
        self.assertAlmostEqual(first["dist_m"], 80 * 0.3048, 3)
        self.assertAlmostEqual(first["azimuth"], 90)
        path, _ = env.run("traversepolygon", **basic, CLOSED=False)
        self.assertNotIn("AREA_M2", path)
        self.assertEqual(path["LEGS"].featureCount(), 4)

    def test_start_point_in_degrees(self):
        result, _ = env.run("traversepolygon", INPUT=self.table(), BEARING="bearing", DISTANCE="dist", ORDER="leg",
                            CRS="EPSG:4326", START="117.0,-0.9")
        self.assertEqual(result["OUTPUT"].crs().authid(), "EPSG:32750")
        self.assertAlmostEqual(result["OUTPUT"].extent().xMinimum(), 500000, delta=0.3)

    def test_mistakes_are_explained(self):
        for bearing, distance, message in (("N 95 E", 10, "Leg 1.*between 0 and 90"), ("N 45 E", 0, "Leg 1.*above 0")):
            bad = env.vector("None", [None] * 3, "b:string,d:double", [[bearing, distance]] * 3, crs="")
            with self.assertRaisesRegex(QgsProcessingException, message):
                env.run("traversepolygon", INPUT=bad, BEARING="b", DISTANCE="d", CRS=env.UTM, START="500000,9900000")


if __name__ == "__main__":
    unittest.main()
