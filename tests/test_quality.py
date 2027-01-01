"""Layer checks on small layers with known mistakes."""
import time
import unittest
from pathlib import Path

from tests import env
import numpy as np
import processing
from qgis.core import (Qgis, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsLineString, QgsPointXY,
                       QgsProcessingContext, QgsProject)

from forestry_toolkit.core import quality


def box(x, y, w, h, x0=500000, y0=9900000):
    x, y = x + x0, y + y0
    return f"Polygon(({x} {y}, {x + w} {y}, {x + w} {y + h}, {x} {y + h}, {x} {y}))"


def in_degrees(wkts, kind="Polygon"):
    """Layer with the same shapes, every vertex reprojected to longitude and latitude."""
    change, out = QgsCoordinateTransform(env.crs(), env.crs("EPSG:4326"), QgsProject.instance()), []
    for wkt in wkts:
        shape = QgsGeometry.fromWkt(wkt)
        shape.transform(change)
        out.append(shape.asWkt(17))
    return env.vector(kind, out, crs="EPSG:4326")


class Core(unittest.TestCase):
    def test_slivers_judge_by_the_median_part(self):
        areas = [100.0] * 9 + [5.0, 100.0]
        borders = [40.0] * 9 + [9.0, 210.0]  # the last one is a strip of 1 m x 104 m
        small, thin, limits = quality.slivers(areas, borders)
        self.assertEqual(np.flatnonzero(small).tolist(), [9])
        self.assertEqual(np.flatnonzero(thin).tolist(), [10])
        self.assertAlmostEqual(limits["median_thinness"], np.pi / 4)

    def test_far_away_does_not_blame_a_wide_layer(self):
        rng = np.random.default_rng(1)
        spread = rng.uniform(0, 1000, (200, 2))
        self.assertFalse(quality.far_away(spread)[0].any())
        self.assertEqual(np.flatnonzero(quality.far_away(np.vstack([spread, [[90000, 0]]]))[0]).tolist(), [200])

    def test_lines_that_do_not_meet(self):
        main = [(0, 0), (10, 0)]
        for name, line, kind, where, gap in (
                ("stops short", [(5, 5), (5, 0.3)], "near miss", (5, 0.3), 0.3),
                ("runs past", [(5, 5), (5, -0.3)], "near miss", (5, -0.3), 0.3),
                ("touches", [(5, 5), (5, 0)], "missing vertex", (5, 0), 0.0),
                ("crosses", [(5, 5), (5, -5)], "crossing", (5, 0), None)):
            with self.subTest(name):
                found = [f for f in quality.check_nodes([main, line], "AB", [False] * 2, 0.5) if f[0] != "open end"]
                self.assertEqual([(f[0], f[1], f[2]) for f in found], [(kind, *where)])
                self.assertEqual({found[0][3], found[0][4]}, {"A", "B"})
                if gap is not None:
                    self.assertAlmostEqual(found[0][5], gap)

    def test_lines_that_meet_are_fine(self):
        square = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
        self.assertEqual(quality.check_nodes([square, [(0, 0), (10, 10)]], "AB", [False] * 2, 0.5), [])
        self.assertEqual(quality.check_nodes([], "", [], 0.5), [])


class LayerCheck(unittest.TestCase):
    def check(self, layer, **parameters):
        result, log = env.run("layercheck", INPUT=layer, **parameters)
        return env.rows(result["OUTPUT"]), result, log, Path(result["REPORT"]).read_text(encoding="utf-8")

    def test_finds_every_planted_mistake(self):
        shapes = [box(i * 20, 0, 10, 10) for i in range(10)]
        shapes += ["Polygon((500000 9900100, 500010 9900110, 500010 9900100, 500000 9900110, 500000 9900100))",  # 11
                   None,  # 12
                   box(0, 0, 10, 10),  # 13, same as 1
                   box(20, 0, 0.5, 0.5),  # 14
                   box(900000, 0, 10, 10),  # 15
                   "MultiPolygon(((500000 9900200, 500010 9900200, 500010 9900210, 500000 9900200)),"
                   "((500020 9900200, 500030 9900200, 500030 9900210, 500020 9900200)))"]  # 16
        values = [[f"B{i}", "Shorea" if i != 3 else " "] for i in range(16)]
        values[7][0] = "B2"
        layer = env.vector("MultiPolygon", shapes, "block:string,species:string", values)
        rows, result, log, html = self.check(layer, ID_FIELD="block", REQUIRED=["species"])
        self.assertEqual({(r["type"], r["feature"]) for r in rows}, {
            ("empty field", 4), ("duplicate ID", 8), ("invalid geometry", 11), ("no geometry", 12),
            ("duplicate geometry", 13), ("small part", 14), ("far away", 15), ("multipart", 16)})
        self.assertEqual((result["ERROR_COUNT"], result["WARNING_COUNT"], result["NOTE_COUNT"]), (4, 3, 1))
        self.assertEqual([r["severity"] for r in rows], ["error"] * 4 + ["warning"] * 3 + ["note"])
        reason = next(r["message"] for r in rows if r["type"] == "invalid geometry")
        self.assertIn("elf-intersection", reason)
        place = next(f.geometry().asPoint() for f in result["OUTPUT"].getFeatures() if f["type"] == "invalid geometry")
        self.assertAlmostEqual(place.distance(QgsPointXY(500005, 9900105)), 0, 6)
        self.assertIn("Not ready to use. Errors to fix first: 4", log.text)
        self.assertIn("Not ready to use", html)
        self.assertIn("93.8", html)  # 15 of 16 species filled in

    def test_a_good_layer_is_ready(self):
        rows, result, log, html = self.check(env.vector("Polygon", [box(i * 10, 0, 10, 10) for i in range(8)]))
        self.assertEqual((rows, result["ERROR_COUNT"]), ([], 0))
        self.assertIn("Ready to use", log.text)

    def test_empty_layer_and_table(self):
        self.assertIn("The layer is empty", self.check(env.vector("Polygon", []))[2].text)
        table = env.vector("None", [None] * 3, "id:integer", [[1], [2], [2]], crs="")
        rows, *_ = self.check(table, ID_FIELD="id")
        self.assertEqual([r["type"] for r in rows], ["duplicate ID"])

    def test_wrong_crs(self):
        metres, degrees = ["Point(500000 9900000)"], ["Point(117.1 -0.9)"]
        for name, points, crs, kind, words in (
                ("none", metres, "", "no CRS", "look like metres"),
                ("none, degrees", degrees, "", "no CRS", "EPSG:4326"),
                ("metres in degrees", metres, "EPSG:4326", "wrong CRS", "look like metres"),
                ("swapped", ["Point(-0.9 117.1)"], "EPSG:4326", "wrong CRS", "swapped"),
                ("degrees in metres", degrees, "EPSG:32750", "wrong CRS", "look like degrees"),
                ("north instead of south", metres, "EPSG:32650", "outside CRS area", "outside the area")):
            with self.subTest(name):
                rows, *_ = self.check(env.vector("Point", points, crs=crs))
                self.assertEqual([r["type"] for r in rows], [kind])
                self.assertIn(words, rows[0]["message"])
        for crs, points in (("EPSG:32750", metres), ("EPSG:4326", degrees)):
            self.assertEqual(self.check(env.vector("Point", points, crs=crs))[0], [])

    def test_sizes_are_in_metres_in_a_layer_in_degrees(self):
        layer = in_degrees([box(0, 0, 10, 10), box(20, 0, 0.9, 0.9)])
        self.assertEqual([(r["type"], r["feature"]) for r in self.check(layer)[0]], [("small part", 2)])

    def test_a_broken_coordinate_is_reported(self):
        layer = env.vector("LineString", ["LineString(500000 9900000, 500010 9900000)"])
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry(QgsLineString([500000.0, float("nan")], [9900000.0, 9900000.0])))
        layer.dataProvider().addFeatures([feature])
        self.assertEqual([r["type"] for r in self.check(layer)[0]], ["broken coordinates"])

    def test_the_processing_setting_for_invalid_shapes_does_not_stop_the_tools(self):
        layer = env.vector("Polygon", ["Polygon((0 0, 10 10, 10 0, 0 10, 0 0))", "Polygon((20 0, 30 0, 30 9, 20 0))"])
        for name in ("layercheck", "overlapsgaps", "slivers", "nodecheck", "repairpreview"):
            with self.subTest(name):
                context = QgsProcessingContext()
                context.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.AbortOnInvalid)
                parameters = {"INPUT": layer, "OUTPUT": "TEMPORARY_OUTPUT"}
                if name == "layercheck":
                    parameters["REPORT"] = "TEMPORARY_OUTPUT"
                self.assertTrue(processing.run(f"forestry:{name}", parameters, feedback=env.Log(), context=context))


class OverlapsGaps(unittest.TestCase):
    def find(self, layer, **parameters):
        result, log = env.run("overlapsgaps", INPUT=layer, **parameters)
        return sorted((r["kind"], r["area_m2"], r["ids"]) for r in env.rows(result["OUTPUT"])), result, log

    def test_known_overlaps_and_gaps(self):
        # 2 overlaps 1 by 1 m x 100 m; between 2 and 3 a gap of 0.5 m, open at both ends; 4 is 5 m away: a road.
        # 5 to 8 lie around a hole of 1.5 m x 1.5 m.
        shapes = [box(0, 0, 100, 100), box(99, 0, 101, 100), box(200.5, 0, 100, 100), box(305.5, 0, 100, 100),
                  box(0, 200, 60, 50), box(61.5, 200, 60, 50), box(0, 251.5, 60, 50), box(61.5, 251.5, 60, 50)]
        layer = env.vector("Polygon", shapes, "name:string", [[f"P{i}"] for i in range(1, 9)])
        found, result, log = self.find(layer, ID_FIELD="name", MIN_AREA=0.1, MAX_GAP=2)
        kinds = [(k, ids) for k, _, ids in found]
        self.assertEqual(kinds, [("gap", "P2, P3"), ("gap", "P5, P6, P7, P8"), ("overlap", "P1, P2")])
        # The ellipsoid is 0.08 % larger than the UTM map in the middle of a zone.
        for (_, area, _), expected in zip(found, (50, 60 * 1.5 * 2 + 50 * 1.5 * 2 + 1.5 ** 2, 100)):
            self.assertAlmostEqual(area / expected, 1.0008, 3)
        self.assertEqual((result["OVERLAP_COUNT"], result["GAP_COUNT"]), (1, 2))

    def test_corners_and_notches_are_no_gaps(self):
        # Two triangles that touch in one point leave two notches of 28 degrees; a star has deep corners of its own.
        shapes = ["Polygon((0 0, 40 10, 40 -10, 0 0))", "Polygon((0 0, -40 10, -40 -10, 0 0))",
                  "Polygon((100 0, 110 40, 120 0, 115 30, 140 35, 115 25, 100 0))"]
        self.assertEqual(self.find(env.vector("Polygon", shapes), MIN_AREA=0.001)[0], [])

    def test_the_same_answer_in_degrees(self):
        shapes = [box(0, 0, 1000, 1000), box(999, 0, 1001, 1000), box(2000.5, 0, 1000, 1000)]
        found, *_ = self.find(in_degrees(shapes), MIN_AREA=1)
        self.assertEqual([k for k, *_ in found], ["gap", "overlap"])
        for (_, area, _), expected in zip(found, (500, 1000)):
            self.assertAlmostEqual(area / expected, 1.0008, 3)

    def test_long_shared_edges_in_degrees_give_no_noise(self):
        # A slanting edge of 3 km with a corner of a neighbour in the middle: reprojecting it would open a sliver.
        shapes = ["Polygon((110 -7, 110.03 -6.98, 110.03 -7, 110 -7))",
                  "Polygon((110 -7, 110.015 -6.99, 110 -6.98, 110 -7))",
                  "Polygon((110.015 -6.99, 110.03 -6.98, 110 -6.98, 110.015 -6.99))"]
        self.assertEqual(self.find(env.vector("Polygon", shapes, crs="EPSG:4326"), MIN_AREA=0.01)[0], [])

    def test_empty_layer(self):
        self.assertEqual(self.find(env.vector("Polygon", []))[0], [])

    def test_ten_thousand_polygons(self):
        shapes = [box(x * 50, y * 50, 50.2 if (x, y) == (7, 7) else 50, 50) for x in range(100) for y in range(100)]
        layer = env.vector("Polygon", shapes)
        start = time.time()
        found, *_ = self.find(layer)
        self.assertEqual([(k, round(a, 1)) for k, a, _ in found], [("overlap", 10.0)])
        self.assertLess(time.time() - start, 30)


class SliversAndNodes(unittest.TestCase):
    def test_slivers_of_an_overlay(self):
        shapes = [box(i * 100, 0, 100, 100) for i in range(9)] + [box(0, 200, 300, 0.4), box(0, 300, 5, 5)]
        result, log = env.run("slivers", INPUT=env.vector("Polygon", shapes))
        rows = env.rows(result["OUTPUT"])
        self.assertEqual([(r["feature"], r["reason"]) for r in rows], [(10, "small and thin"), (11, "small")])
        self.assertAlmostEqual(rows[0]["width_m"], 0.4, 2)
        self.assertEqual(result["COUNT"], 2)
        again, _ = env.run("slivers", INPUT=in_degrees(shapes))
        self.assertEqual([r["reason"] for r in env.rows(again["OUTPUT"])], ["small and thin", "small"])
        self.assertEqual(env.run("slivers", INPUT=env.vector("Polygon", []))[0]["COUNT"], 0)

    def test_road_network(self):
        roads = ["LineString(500000 9900000, 500100 9900000)", "LineString(500050 9900100, 500050 9900000.4)",
                 "LineString(500020 9899950, 500020 9900050)", "LineString(500100 9900000, 500200 9900000)"]
        for layer in (env.vector("LineString", roads), in_degrees(roads, kind="LineString")):
            result, _ = env.run("nodecheck", INPUT=layer, TOLERANCE=0.5)
            rows = env.rows(result["OUTPUT"])
            self.assertEqual([(r["type"], r["feature"], r["other"]) for r in rows if r["type"] != "open end"],
                             [("near miss", 2, 1), ("crossing", 1, 3)])
            self.assertAlmostEqual(rows[0]["dist_m"], 0.4, 2)
            self.assertEqual((result["NEAR_MISS_COUNT"], result["CROSSING_COUNT"], result["OPEN_END_COUNT"]), (1, 1, 5))

    def test_polygon_borders(self):
        shapes = [box(0, 0, 100, 100), box(100, 0, 100, 50), box(100, 50, 100, 50)]
        result, _ = env.run("nodecheck", INPUT=env.vector("Polygon", shapes))
        self.assertEqual({(r["type"], r["other"]) for r in env.rows(result["OUTPUT"])}, {("missing vertex", 1)})
        self.assertEqual(env.rows(env.run("nodecheck", INPUT=env.vector("Polygon", []))[0]["OUTPUT"]), [])


class RepairPreview(unittest.TestCase):
    def test_repairs_and_reports(self):
        shapes = [box(0, 0, 100, 100),  # 1 is fine, 2 starts 3 cm beside it and ends 2 cm inside
                  "Polygon((500100.03 9900000, 500200 9900000, 500200 9900100, 500099.98 9900100, 500100.03 9900000))",
                  "Polygon((500300 9900000, 500310 9900010, 500310 9900000, 500300 9900010, 500300 9900000))",  # a bow
                  "Polygon((500400 9900000, 500400 9900000, 500410 9900000, 500410 9900010, 500400 9900000))",
                  None]
        layer = env.vector("Polygon", shapes, "name:string", [[c] for c in "abcde"])
        result, log = env.run("repairpreview", INPUT=layer, SNAP=0.05)
        rows, out = env.rows(result["OUTPUT"]), result["OUTPUT"]
        self.assertEqual([(r["name"], r["status"]) for r in rows], [
            ("a", "unchanged"), ("b", "repaired"), ("c", "check"), ("d", "repaired"), ("e", "check")])
        self.assertIn("moved onto a neighbour", rows[1]["change"])
        self.assertIn("elf-intersection", rows[2]["change"])
        self.assertIn("repeated vertices", rows[3]["change"])
        self.assertAlmostEqual(rows[2]["area_m2"], 50, 1)
        # The bow had no area: no percentage, and the row says why.
        self.assertFalse(rows[2]["diff_pct"])
        self.assertIn("no percentage", rows[2]["change"])
        self.assertEqual([round(r["diff_pct"], 4) for r in (rows[0], rows[3])], [0, 0])
        fixed = [f.geometry() for f in out.getFeatures() if f.hasGeometry()]
        self.assertTrue(all(g.isGeosValid() for g in fixed))
        self.assertEqual(fixed[0].intersection(fixed[1]).area(), 0)
        self.assertAlmostEqual(fixed[0].distance(fixed[1]), 0)
        self.assertAlmostEqual(rows[1]["diff"], 0.5, 2)  # the mean of 3 cm and -2 cm, over 100 m
        self.assertEqual([f.geometry().asWkt() for f in layer.getFeatures()][0], QgsGeometry.fromWkt(shapes[0]).asWkt())

    def test_small_parts(self):
        two = ("MultiPolygon(((500000 9900000, 500100 9900000, 500100 9900100, 500000 9900000)),"
               "((500200 9900000, 500201 9900000, 500201 9900001, 500200 9900000)))")
        layer = env.vector("MultiPolygon", [two, box(0, 500, 1, 1)])
        rows = env.rows(env.run("repairpreview", INPUT=layer, SMALL=5)[0]["OUTPUT"])
        self.assertEqual([r["change"] for r in rows], ["1 small parts removed", ""])  # the last part always stays
        self.assertAlmostEqual(rows[0]["diff"], -0.5, 2)

    def test_layer_in_degrees_and_lines(self):
        layer = in_degrees([box(0, 0, 100, 100), box(100.03, 0, 100, 100), box(300, 0, 100, 100)])
        rows = env.rows(env.run("repairpreview", INPUT=layer)[0]["OUTPUT"])
        self.assertEqual([r["status"] for r in rows], ["unchanged", "repaired", "unchanged"])
        self.assertAlmostEqual(rows[1]["diff"], 3.0, 1)
        lines = env.vector("LineString", ["LineString(500000 9900000, 500100 9900000)",
                                          "LineString(500100.02 9900000, 500200 9900000)"])
        result, log = env.run("repairpreview", INPUT=lines)
        self.assertAlmostEqual(env.rows(result["OUTPUT"])[1]["diff"], 0.02, 3)
        self.assertEqual(env.rows(env.run("repairpreview", INPUT=env.vector("Polygon", []))[0]["OUTPUT"]), [])


if __name__ == "__main__":
    unittest.main()
