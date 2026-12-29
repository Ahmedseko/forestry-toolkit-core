"""Flight plans, mission files, photo footprints and survey coverage with known answers."""
import csv
import math
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np

from tests import env
from osgeo import gdal, ogr
from qgis.core import Qgis, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProcessingException, QgsProject
from forestry_toolkit.core import flight, missions

X, Y = 500000.0, 9900000.0
# The outline of a real site from the author's ArcGIS Pro add-in: long from west to east and slightly concave.
SITE = [(254174.35, 9642745.51), (254215.05, 9642254.52), (253947.93, 9642137.49), (253177.10, 9641941.60),
        (251655.78, 9642028.10), (251370.85, 9642460.58), (251416.64, 9642661.56), (253146.57, 9642521.64)]
SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]
U_SHAPE = [(0, 0), (300, 0), (300, 300), (200, 300), (200, 100), (100, 100), (100, 300), (0, 300)]
# A camera whose photo covers 20 x 20 m from 50 m, so half overlap gives lines and photos 10 m apart.
SQUARE_CAMERA = {"CAMERA": len(flight.CAMERAS), "SENSOR_W": 10, "SENSOR_H": 10, "FOCAL": 25, "IMAGE_W": 1000,
                 "IMAGE_H": 1000, "INTERVAL": 1, "HEIGHT": 50, "FRONT": 50, "SIDE": 50}


def ring(points):
    return np.array(points + points[:1], float)


def wkt(points, dx=X, dy=Y):
    return "POLYGON((" + ",".join(f"{x + dx} {y + dy}" for x, y in points + points[:1]) + "))"


def covered(points, lines, spacing, bearing):
    """True for each point that lies in the strip of a line, as wide as the spacing and as long as the line."""
    a = math.radians(bearing)
    along, across = np.array([math.sin(a), math.cos(a)]), np.array([math.cos(a), -math.sin(a)])
    ok = np.zeros(len(points), bool)
    for line in lines:
        s, reach = points @ along, sorted(line @ along)
        ok |= (abs((points - line[0]) @ across) <= spacing * 0.53) & (s >= reach[0] - 0.01) & (s <= reach[1] + 0.01)
    return ok


class Cameras(unittest.TestCase):
    def test_presets_match_the_field_of_view_dji_states(self):
        # Diagonal field of view in degrees from the specification pages, in the order of CAMERAS.
        stated = (84, 84, 73.91, 84, 88, 77, 82, 83, 63.5)
        for camera, fov in zip(flight.CAMERAS, stated):
            diagonal = 2 * math.degrees(math.atan(math.hypot(camera.width, camera.height) / 2 / camera.focal))
            self.assertAlmostEqual(diagonal, fov, delta=2.0, msg=camera.name)
            self.assertAlmostEqual(
                camera.width / camera.height, camera.columns / camera.rows, delta=0.01, msg=camera.name)
        self.assertEqual(len(stated), len(flight.CAMERAS))

    def test_resolution_of_the_phantom_4_rtk(self):
        # DJI states: ground resolution in cm per pixel = height in m / 36.5
        phantom = next(c for c in flight.CAMERAS if "Phantom 4 RTK" in c.name)
        self.assertAlmostEqual(flight.resolution(phantom, 100), 100 / 36.5, delta=0.02)


class Lines(unittest.TestCase):
    def test_direction_is_a_compass_bearing(self):
        for bearing in (0, 30, 90, 150):
            (x1, y1), (x2, y2) = flight.survey_lines([ring(SQUARE)], 20, bearing)[0]
            self.assertAlmostEqual(math.degrees(math.atan2(x2 - x1, y2 - y1)) % 180, bearing, places=6)

    def test_square_is_covered_by_evenly_spaced_centred_lines(self):
        lines = flight.survey_lines([ring(SQUARE)], 10, 0)
        np.testing.assert_allclose([line[0, 0] for line in lines], np.arange(5, 100, 10))
        np.testing.assert_allclose([line[:, 1] for line in lines], [[0, 100]] * 10)

    def test_every_place_in_the_area_lies_in_a_strip(self):
        # This is what goes wrong when lines are cut under the line itself: slanted edges lose their corners.
        rng = np.random.default_rng(1)
        hole = [(120, 20), (180, 20), (180, 60), (120, 60)]
        for shape, spacing in ((SQUARE, 13), ([(0, 0), (100, 0), (100, 100)], 10), (U_SHAPE, 35), (SITE, 60)):
            rings = [ring(shape)] + ([ring(hole)] if shape is U_SHAPE else [])
            low, high = rings[0].min(axis=0), rings[0].max(axis=0)
            points = low + rng.random((4000, 2)) * (high - low)
            points = points[flight.inside(points, rings)]
            for bearing in (0, 37, 90, 142):
                lines = flight.survey_lines(rings, spacing, bearing)
                share = covered(points, lines, spacing, bearing).mean()
                self.assertEqual(share, 1.0, f"{len(shape)} corners, bearing {bearing}")

    def test_lines_stop_at_gaps_and_holes(self):
        across_arms = flight.survey_lines([ring(U_SHAPE)], 20, 90)
        self.assertEqual(len(across_arms), 5 + 2 * 10)  # five over the base, ten over each arm
        hole = [(40, 40), (60, 40), (60, 60), (40, 60)]
        with_hole = flight.survey_lines([ring(SQUARE), ring(hole)], 10, 0)
        self.assertEqual(len(with_hole), 10 + 2)

    def test_area_narrower_than_one_strip_gets_one_line(self):
        lines = flight.survey_lines([ring([(0, 0), (20, 0), (20, 20), (0, 20)])], 60, 0)
        self.assertEqual(len(lines), 1)
        np.testing.assert_allclose(lines[0][:, 0], 10)

    def test_inside_a_ring_with_a_hole(self):
        rings = [ring(SQUARE), ring([(40, 40), (60, 40), (60, 60), (40, 60)])]
        self.assertEqual(flight.inside(np.array([(10.0, 10.0), (50.0, 50.0), (150.0, 50.0)]), rings).tolist(),
                         [True, False, False])

    def test_best_direction_follows_the_long_side(self):
        a = math.radians(37.5)
        long_side, short_side = np.array([math.sin(a), math.cos(a)]), np.array([math.cos(a), -math.sin(a)])
        box = [tuple(u * long_side + v * short_side) for u, v in ((0, 0), (500, 0), (500, 100), (0, 100))]
        self.assertAlmostEqual(flight.best_direction([ring(box)], 25), 37.5, places=1)
        spacing = 5 / 100 * 4000 * (1 - 0.7)  # 5 cm resolution, 4000 pixels wide, 70 % side overlap
        best = flight.best_direction([ring(SITE)], spacing)
        self.assertTrue(80 <= best <= 105, best)
        self.assertLess(len(flight.survey_lines([ring(SITE)], spacing, best)),
                        len(flight.survey_lines([ring(SITE)], spacing, 0)))


class Order(unittest.TestCase):
    @staticmethod
    def between(lines):
        return [math.dist(a[-1], b[0]) for a, b in zip(lines, lines[1:])]

    def test_square_is_flown_back_and_forth(self):
        order = flight.order_lines(flight.survey_lines([ring(SQUARE)], 10, 0))
        np.testing.assert_allclose(self.between(order), 10)

    def test_starts_near_the_take_off_point(self):
        lines, home = flight.survey_lines([ring(SQUARE)], 10, 0), np.array([120.0, 110.0])
        self.assertEqual(flight.order_lines(lines, home)[0][0].tolist(), [95, 100])
        there_and_back = flight.order_lines(lines, home, home)
        self.assertEqual({there_and_back[0][0][1], there_and_back[-1][-1][1]}, {100}, "both ends on the near side")

    def test_no_long_way_leaves_the_area(self):
        for shape, spacing, bearing in ((SITE, 60, 0), (SITE, 60, 90), (SITE, 60, 92), (U_SHAPE, 20, 90)):
            room = QgsGeometry.fromWkt(wkt(shape, 0, 0)).buffer(spacing, 8).asPolygon()
            room = [np.array([(p.x(), p.y()) for p in one]) for one in room]
            lines = flight.survey_lines([ring(shape)], spacing, bearing)
            order = flight.order_lines(lines, rings=room, spacing=spacing)
            outside = sum(flight.outside_length(a[-1], b[0], room, spacing) for a, b in zip(order, order[1:]))
            self.assertLess(outside, 2 * spacing, f"bearing {bearing}")
        self.assertEqual(len(order), 25)


class Battery(unittest.TestCase):
    def setUp(self):
        lines = flight.survey_lines([ring(SQUARE)], 10, 0)
        self.lines = [flight.stretch(line, 10.0) for line in flight.order_lines(lines)]

    def test_one_part_when_the_battery_lasts(self):
        parts = flight.split(self.lines, 10.0, 5.0, 3600)
        self.assertEqual(len(parts), 1)
        # 10 lines of 100 m and 9 turns of 10 m at 5 m/s, and a stop at both ends of every line
        self.assertAlmostEqual(parts[0][1], (1000 + 90) / 5 + 20 * flight.TURN)

    def test_no_part_is_longer_than_the_battery_and_no_photo_is_lost(self):
        wanted = {tuple(np.round(p[:2], 6)) for line in self.lines for p in flight.photo_positions(line, 10.0)}
        start = np.array([-50.0, -50.0])
        for budget, home in ((60, None), (90, None), (150, start)):
            parts = flight.split(self.lines, 10.0, 5.0, budget, 20.0, home)
            self.assertGreater(len(parts), 2)
            taken = set()
            for part, seconds in parts:
                self.assertLessEqual(seconds, budget + 1e-6)
                path = np.concatenate(part)
                length = float(np.hypot(*np.diff(path, axis=0).T).sum())
                if home is not None:
                    length += math.dist(home, path[0]) + math.dist(home, path[-1])
                self.assertAlmostEqual(seconds, 20 + length / 5 + 2 * len(part) * flight.TURN)
                taken |= {tuple(np.round(p[:2], 6)) for line in part for p in flight.photo_positions(line, 10.0)}
            self.assertEqual(taken, wanted)

    def test_a_cut_line_goes_on_where_it_stopped(self):
        parts = flight.split(self.lines, 10.0, 5.0, 60)
        ends = [math.dist(a[0][-1][-1], b[0][0][0]) for a, b in zip(parts, parts[1:])]
        self.assertTrue(all(d < 1e-6 or abs(d - 10) < 1e-6 for d in ends), ends)
        self.assertIn(0.0, np.round(ends, 6))

    def test_too_far_away_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "not enough"):
            flight.split(self.lines, 10.0, 5.0, 120, 0.0, np.array([5000.0, 0.0]))


class Route(unittest.TestCase):
    def test_flat_route_has_two_waypoints_per_line(self):
        lines = [np.array([(0.0, 0.0), (0.0, 100.0)]), np.array([(10.0, 100.0), (10.0, 0.0)])]
        rows = flight.route(lines, 50, 10.0)
        np.testing.assert_allclose(rows[:, 2], 50)
        np.testing.assert_allclose(rows[:, 3], [0, 90, 180, 180])
        np.testing.assert_allclose(rows[:, 4], [10, 0, 10, 0])
        np.testing.assert_allclose(rows[:, 5], [1, 1, 2, 2])

    def test_long_legs_are_divided(self):
        rows = flight.route([np.array([(0.0, 0.0), (0.0, 5000.0)])], 50, 10.0)
        self.assertLess(np.diff(rows[:, 1]).max(), 2000)
        np.testing.assert_allclose(rows[:-1, 4], 10)

    def test_points_that_dji_would_skip_are_left_out(self):
        bend = np.array([(0.0, 0.0), (0.0, 50.0), (0.5, 51.0), (50.0, 51.0)])
        rows = flight.route([bend, bend[::-1] + 0.5], 50, 10.0)
        gaps = np.hypot(*np.diff(rows[:, :2], axis=0).T)
        self.assertGreaterEqual(gaps.min(), 2.0)
        self.assertTrue((rows[:-1, 4] == 10).all(), "the photos must go on over the point that was left out")

    def test_terrain_is_followed(self):
        def ground(points):  # a ridge of 80 m across the way
            return 200 + 80 * np.exp(-((points[:, 1] - 500) / 120) ** 2)
        line = np.array([(0.0, 0.0), (0.0, 1000.0)])
        rows = flight.route([line], 60, 20.0, ground, base=200)
        y = np.linspace(0, 1000, 500)
        above = np.interp(y, rows[:, 1], rows[:, 2]) + 200 - ground(np.column_stack([y * 0, y]))
        self.assertTrue((abs(above - 60) < 4).all(), (above.min(), above.max()))
        self.assertLess(len(rows), 30)


def plan(**parameters):
    """Run flightplan over the square with the simple camera, due north and without a battery limit."""
    given = {"INPUT": env.vector("Polygon", [wkt(SQUARE)]), **SQUARE_CAMERA, "DIRECTION": 0, "BATTERY": None}
    given.update(parameters)
    return env.run("flightplan", **given)


def text_of(element, name):
    """Text of the first child or grandchild with this local name."""
    return next(e.text for e in element.iter() if e.tag.split("}")[-1] == name)


class FlightPlan(unittest.TestCase):
    def test_square(self):
        out, log = plan()
        rows = env.rows(out["WAYPOINTS"])
        points = [f.geometry().asPoint() for f in out["WAYPOINTS"].getFeatures()]
        self.assertEqual(len(rows), 20)
        self.assertEqual(sorted({round(p.x() - X, 3) for p in points}), list(range(5, 100, 10)))
        self.assertEqual({round(p.y() - Y, 3) for p in points}, {0, 100})
        self.assertEqual({r["height_m"] for r in rows}, {50})
        self.assertEqual([r["photo_m"] for r in rows], [10, 0] * 10)
        self.assertEqual([r["waypoint"] for r in rows], list(range(1, 21)))
        self.assertEqual({r["heading"] % 180 for r in rows[::2]}, {0})
        self.assertEqual((out["PHOTO_COUNT"], out["PART_COUNT"], out["GSD_CM"]), (110, 1, 2.0), log.text)
        path = env.rows(out["PATH"])
        self.assertEqual(len(path), 1)
        self.assertAlmostEqual(path[0]["length_m"], 1090, delta=1)
        self.assertEqual(out["PHOTOS"].featureCount(), 110)

    def test_area_in_degrees_gives_the_same_plan(self):
        square = QgsGeometry.fromWkt(wkt(SQUARE))
        to_degrees = QgsCoordinateTransform(env.crs(), env.crs("EPSG:4326"), QgsProject.instance())
        square.transform(to_degrees)
        out, _ = plan(INPUT=env.vector("Polygon", [square.asWkt(12)], crs="EPSG:4326"))
        self.assertEqual(out["WAYPOINTS"].crs().authid(), env.UTM)
        points = [f.geometry().asPoint() for f in out["WAYPOINTS"].getFeatures()]
        for a, b in zip(points, [f.geometry().asPoint() for f in plan()[0]["WAYPOINTS"].getFeatures()]):
            self.assertLess(a.distance(b), 0.01)

    def test_planned_photos_show_every_place_often_enough(self):
        out, _ = plan(MARGIN=10)
        area = env.vector("Polygon", [wkt(SQUARE)])
        check, log = env.run("surveycoverage", INPUT=out["PHOTOS"], AREA=area, MINIMUM=4)
        self.assertEqual(check["COVERED_PCT"], 100, log.text)
        self.assertGreater(check["ENOUGH_PCT"], 99.5)

    def test_resolution_sets_the_height(self):
        out, _ = plan(GSD=4)
        self.assertAlmostEqual(out["HEIGHT_M"], 100)
        self.assertEqual({r["photo_m"] for r in env.rows(out["WAYPOINTS"])}, {20, 0})

    def test_empty_direction_takes_the_long_side(self):
        out, log = plan(INPUT=env.vector("Polygon", [wkt([(0, 0), (300, 0), (300, 40), (0, 40)])]), DIRECTION=None)
        self.assertIn("Flight direction (degrees from north): 90.00", log.text)
        self.assertEqual({r["line"] for r in env.rows(out["WAYPOINTS"])}, {1, 2, 3, 4})

    def test_second_grid_doubles_the_lines(self):
        out, _ = plan(CROSS=True)
        rows = env.rows(out["WAYPOINTS"])
        self.assertEqual(len(rows), 40)
        self.assertEqual({r["heading"] % 180 for r in rows[:20:2]}, {0})
        self.assertEqual({r["heading"] % 180 for r in rows[20::2]}, {90})

    def test_way_out_and_back_belongs_to_every_flight(self):
        out, _ = plan(START=f"{X - 100},{Y} [{env.UTM}]", BATTERY=3, SPEED=5)
        paths = list(out["PATH"].getFeatures())
        self.assertGreater(len(paths), 1)
        for f in paths:
            line = f.geometry().asPolyline()
            self.assertEqual((line[0].x(), line[0].y()), (X - 100, Y))
            self.assertEqual(line[0], line[-1])
            self.assertLessEqual(f["minutes"], 3)

    def test_terrain_is_followed_from_the_take_off_point(self):
        # Rises to the north by 0.5 m on every metre.
        slope = np.repeat(np.arange(400, 0, -1)[:, None] * 0.5 + 100.25, 400, axis=1).astype(np.float32)
        dem = env.raster(slope, 1.0, (X - 150, Y + 250), name="slope.tif")
        with self.assertRaisesRegex(QgsProcessingException, "take-off point"):
            plan(DEM=dem)
        out, log = plan(DEM=dem, START=f"{X + 50},{Y} [{env.UTM}]")
        for f in out["WAYPOINTS"].getFeatures():
            self.assertAlmostEqual(f["height_m"], 50 + 0.5 * (f.geometry().asPoint().y() - Y), delta=2.6)
        self.assertNotIn("climb or descend", log.text)
        self.assertIn("climb or descend", plan(DEM=dem, START=f"{X + 50},{Y} [{env.UTM}]", SPEED=10)[1].text)
        with self.assertRaisesRegex(QgsProcessingException, "does not cover"):
            plan(DEM=dem, START=f"{X + 50},{Y} [{env.UTM}]", MARGIN=200)

    def test_warnings_and_report(self):
        out, log = plan(HEIGHT=130, SPEED=15, FRONT=90)  # a photo every 5.2 m at 15 m/s is too fast for one per second
        self.assertIn("Fly at 5.2 m/s or slower", log.text)
        self.assertIn("120 m above the ground", log.text)
        report = Path(out["REPORT"]).read_text(encoding="utf-8")
        for words in ("Fly at 5.2 m/s", "take-off point", "airspace", "DJI Fly app cannot import", "Litchi Hub"):
            self.assertIn(words, report)
        self.assertNotIn("Fly at", plan()[1].text)

    def test_a_long_way_over_other_land_is_reported(self):
        two = env.vector("Polygon", [wkt(SQUARE), wkt(SQUARE, X + 1000)])
        self.assertIn("crosses land outside the area 1 times", plan(INPUT=two)[1].text)
        self.assertNotIn("crosses land", plan()[1].text)

    def test_bad_input_is_explained(self):
        for wrong, message in (({"INPUT": env.vector("Polygon", [])}, "no polygons"),
                               ({"START": f"{X + 9000},{Y} [{env.UTM}]", "BATTERY": 5}, "not enough")):
            with self.assertRaisesRegex(QgsProcessingException, message):
                plan(**wrong)


class MissionFiles(unittest.TestCase):
    def test_only_characters_that_xml_forbids_are_removed(self):
        """XML 1.0, production Char; surrogates are left out, a Python str from QGIS does not hold them."""
        def allowed(c):
            return c in (9, 10, 13) or 0x20 <= c <= 0xD7FF or 0xE000 <= c <= 0xFFFD or c >= 0x10000

        points = [c for c in range(0x110000) if not 0xD800 <= c <= 0xDFFF]
        kept = set(missions._FORBIDDEN.sub("", "".join(map(chr, points))))
        self.assertEqual([hex(c) for c in points if (chr(c) in kept) != allowed(c)], [])

    @classmethod
    def setUpClass(cls):
        cls.out, cls.log = plan(BATTERY=3, SPEED=5, DRONE=3, **{
            name: str(env.TMP / f"mission.{end}") for name, end in (("DJI", "kmz"), ("LITCHI", "csv"), ("KML", "kml"))})
        to_wgs84 = QgsCoordinateTransform(env.crs(), env.crs("EPSG:4326"), QgsProject.instance())
        cls.parts = {}
        for f in cls.out["WAYPOINTS"].getFeatures():
            place = to_wgs84.transform(f.geometry().asPoint())
            cls.parts.setdefault(f["part"], []).append(
                (place.x(), place.y(), f["height_m"], f["heading"], f["photo_m"]))

    def test_one_file_per_flight(self):
        self.assertGreater(len(self.parts), 1)
        self.assertEqual(self.out["DJI"], str(env.TMP / "mission_part1.kmz"))
        for end in ("kmz", "csv"):
            self.assertEqual(len(list(env.TMP.glob(f"mission_part*.{end}"))), len(self.parts))

    def test_files_of_an_older_plan_are_pointed_out(self):
        old = env.TMP / f"mission_part{len(self.parts) + 1}.csv"
        old.write_text("old", encoding="utf-8")
        try:
            _, log = plan(BATTERY=3, SPEED=5, LITCHI=str(env.TMP / "mission.csv"))
            self.assertIn("earlier plan", log.text)
        finally:
            old.unlink()
        self.assertNotIn("earlier plan", self.log.text)

    def test_litchi_file(self):
        for number, points in self.parts.items():
            with open(env.TMP / f"mission_part{number}.csv", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), len(points))
            for row, (lon, lat, height, heading, photo) in zip(rows, points):
                self.assertEqual(len(row), 46)
                self.assertAlmostEqual(float(row["longitude"]), lon, places=7)
                self.assertAlmostEqual(float(row["latitude"]), lat, places=7)
                self.assertEqual((float(row["altitude(m)"]), float(row["speed(m/s)"])), (height, 5))
                self.assertAlmostEqual(float(row["heading(deg)"]), heading, places=1)
                self.assertEqual((row["gimbalmode"], row["gimbalpitchangle"], row["altitudemode"]), ("2", "-90", "0"))
                self.assertEqual(float(row["photo_distinterval"]), photo or -1)

    def test_dji_file(self):
        for number, points in self.parts.items():
            with zipfile.ZipFile(env.TMP / f"mission_part{number}.kmz") as archive:
                self.assertEqual(archive.namelist(), ["wpmz/template.kml"])
                root = ET.fromstring(archive.read("wpmz/template.kml"))
            self.assertEqual(root.tag, f"{{{missions.KML}}}kml")
            self.assertEqual((text_of(root, "droneEnumValue"), text_of(root, "payloadEnumValue")), ("99", "88"))
            self.assertEqual(text_of(root, "heightMode"), "relativeToStartPoint")
            marks = list(root.iter(f"{{{missions.KML}}}Placemark"))
            self.assertEqual([int(text_of(m, "index")) for m in marks], list(range(len(points))))
            photographed, ids = set(), []
            for mark, (lon, lat, height, _, _) in zip(marks, points):
                x, y = map(float, text_of(mark, "coordinates").split(","))
                self.assertAlmostEqual(x, lon, places=7)
                self.assertAlmostEqual(y, lat, places=7)
                self.assertEqual(float(text_of(mark, "height")), height)
                for group in mark.iter(f"{{{missions.WPML}}}actionGroup"):
                    ids.append(int(text_of(group, "actionGroupId")))
                    first, last = (int(text_of(group, f"actionGroup{end}Index")) for end in ("Start", "End"))
                    self.assertEqual(first, int(text_of(mark, "index")))
                    if text_of(group, "actionActuatorFunc") == "takePhoto":
                        self.assertEqual(text_of(group, "actionTriggerType"), "multipleDistance")
                        self.assertEqual(float(text_of(group, "actionTriggerParam")), 10)
                        photographed |= set(range(first, last))
                    else:
                        self.assertEqual((first, text_of(group, "gimbalPitchRotateAngle")), (0, "-90"))
            self.assertEqual(photographed, {i for i, p in enumerate(points) if p[4] > 0})
            self.assertEqual(ids, list(range(len(ids))))

    def test_kml_file_can_be_read(self):
        source = ogr.Open(str(env.TMP / "mission.kml"))
        lines = [f.GetGeometryRef().Clone() for f in source.GetLayer(0)]
        self.assertEqual(len(lines), len(self.parts))
        self.assertAlmostEqual(lines[0].GetX(0), self.parts[1][0][0], places=7)
        self.assertEqual(lines[0].GetZ(0), 50)

    def test_litchi_limit_is_explained(self):
        with self.assertRaisesRegex(QgsProcessingException, "100 m"):
            plan(HEIGHT=600, LITCHI=str(env.TMP / "far.csv"))


class CorridorPlan(unittest.TestCase):
    LINE = f"LINESTRING({X} {Y},{X} {Y + 200},{X + 200} {Y + 200})"

    def test_lanes_follow_the_bend(self):
        out, log = env.run("corridorplan", INPUT=env.vector("LineString", [self.LINE]), WIDTH=40, **SQUARE_CAMERA)
        centre = QgsGeometry.fromWkt(self.LINE)
        points = [f.geometry() for f in out["WAYPOINTS"].getFeatures()]
        away = sorted({round(p.distance(centre)) for p in points})
        # A line end may be stretched to the next photo, and a mitred corner is further away.
        self.assertLessEqual(max(away), 15 + 8)
        self.assertIn("Lines side by side: 4", log.text)
        corridor = env.vector("Polygon", [centre.buffer(20, 1, Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Bevel, 2).asWkt()])
        check, _ = env.run("surveycoverage", INPUT=out["PHOTOS"], AREA=corridor, MINIMUM=1)
        self.assertGreater(check["COVERED_PCT"], 99.9)

    def test_narrow_corridor_warns_about_a_single_line(self):
        out, log = env.run("corridorplan", INPUT=env.vector("LineString", [self.LINE]), WIDTH=8, **SQUARE_CAMERA)
        self.assertEqual(out["WAYPOINTS"].featureCount(), 3)
        self.assertIn("ground control points", log.text)
        self.assertEqual([r["photo_m"] for r in env.rows(out["WAYPOINTS"])], [10, 10, 0])

    def test_empty_layer(self):
        with self.assertRaisesRegex(QgsProcessingException, "no lines"):
            env.run("corridorplan", INPUT=env.vector("LineString", []), **SQUARE_CAMERA)


def photo(path, lon=None, lat=None, xmp="", **exif):
    """Small JPEG with EXIF tags written by GDAL and DJI XMP data put in as its own segment."""
    def angle(value):
        value = abs(value)
        return f"({int(value)}) ({int(value % 1 * 60)}) ({value * 60 % 1 * 60:.5f})"
    image = gdal.GetDriverByName("MEM").Create("", 80, 60, 3)
    tags = {f"EXIF_{k}": str(v) for k, v in exif.items()}
    if lon is not None:
        tags.update(EXIF_GPSLongitude=angle(lon), EXIF_GPSLongitudeRef="E" if lon >= 0 else "W",
                    EXIF_GPSLatitude=angle(lat), EXIF_GPSLatitudeRef="N" if lat >= 0 else "S")
    image.SetMetadata(tags)
    gdal.GetDriverByName("JPEG").CreateCopy(str(path), image)
    if xmp:
        data = Path(path).read_bytes()
        body = b"http://ns.adobe.com/xap/1.0/\0" + (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description xmlns:drone-dji="http://www.dji.com/drone-dji/1.0/" {xmp}/></rdf:RDF></x:xmpmeta>'
        ).encode()
        Path(path).write_bytes(data[:2] + b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body + data[2:])


class PhotoFootprints(unittest.TestCase):
    LON, LAT = 116.5, -1.25

    @classmethod
    def setUpClass(cls):
        cls.folder = env.TMP / "drone_photos"
        (cls.folder / "more").mkdir(parents=True)

        def dji(yaw, pitch, height="+100.00"):
            return (f'drone-dji:RelativeAltitude="{height}" drone-dji:GimbalYawDegree="{yaw}" '
                    f'drone-dji:GimbalPitchDegree="{pitch}" drone-dji:CalibratedFocalLength="50"')
        photo(cls.folder / "down.jpg", cls.LON, cls.LAT, dji("+90.00", "-90.00"),
              DateTimeOriginal="2026:03:04 05:06:07")
        photo(cls.folder / "tilted.jpg", cls.LON, cls.LAT, dji("+0.00", "-60.00"))
        photo(cls.folder / "horizon.jpg", cls.LON, cls.LAT, dji("+0.00", "-10.00"))
        photo(cls.folder / "nowhere.jpg")
        # Another make: no XMP, only the 35 mm equivalent focal length, flying east
        for i in range(2):
            photo(cls.folder / "more" / f"plain{i}.jpg", cls.LON + 0.001 * i, cls.LAT, FocalLengthIn35mmFilm=24,
                  DateTimeOriginal=f"2026:03:04 06:00:0{i}")
        (cls.folder / "broken.jpg").write_bytes(b"not an image")

    def run_tool(self, **parameters):
        out, log = env.run("photofootprints", FOLDER=str(self.folder), **parameters)
        return {Path(f["photo"]).stem: f for f in out["OUTPUT"].getFeatures()}, out, log

    def test_shape_and_direction(self):
        found, out, log = self.run_tool()
        self.assertEqual(out["OUTPUT"].crs().authid(), "EPSG:32750")
        place = QgsCoordinateTransform(env.crs("EPSG:4326"), env.crs(), QgsProject.instance()).transform(
            QgsPointXY(self.LON, self.LAT))
        # 80 x 60 pixels and a focal length of 50 pixels show 160 x 120 m from 100 m; the top of the image points east.
        box = found["down"].geometry().boundingBox()
        self.assertAlmostEqual(box.width(), 120, places=2)
        self.assertAlmostEqual(box.height(), 160, places=2)
        self.assertLess(box.center().distance(place), 0.02)
        self.assertEqual(found["down"]["yaw_from"], "photo")
        self.assertEqual(found["down"]["time"].toString("yyyy-MM-dd HH:mm:ss"), "2026-03-04 05:06:07")
        # Tilted by 30 degrees to the north: the edges are at 30 -+ atan(0.6) degrees from straight down.
        box, half = found["tilted"].geometry().boundingBox(), math.degrees(math.atan(0.6))
        self.assertAlmostEqual(box.yMinimum() - place.y(), 100 * math.tan(math.radians(30 - half)), places=1)
        self.assertAlmostEqual(box.yMaximum() - place.y(), 100 * math.tan(math.radians(30 + half)), places=1)

    def test_photos_that_cannot_be_drawn_are_listed_with_the_reason(self):
        found, out, log = self.run_tool()
        reasons = {Path(r["photo"]).stem: r["reason"] for r in env.rows(out["SKIPPED"])}
        self.assertEqual(set(reasons), {"horizon", "nowhere", "broken", "plain0", "plain1"})
        self.assertEqual((reasons["nowhere"], reasons["broken"]), ("no GPS position", "not a readable image"))
        self.assertIn("horizon", reasons["horizon"])
        self.assertIn("flying height", reasons["plain0"])
        self.assertEqual((out["COUNT"], out["SKIPPED_COUNT"]), (2, 5))

    def test_other_drones_need_the_height_and_use_the_course(self):
        found, out, _ = self.run_tool(HEIGHT=100)
        for name in ("plain0", "plain1"):
            self.assertEqual(found[name]["yaw_from"], "course")
            self.assertAlmostEqual(found[name]["yaw"], 90, delta=0.5)
            box = found[name].geometry().boundingBox()  # 24 mm on film of 43.27 mm diagonal, image of 80 x 60
            self.assertAlmostEqual(box.height(), 100 * 0.8 * 43.27 / 24, delta=1)
        box = self.run_tool(HEIGHT=100, CAMERA=4)[0]["plain0"].geometry().boundingBox()  # Phantom 4: 13.2 x 8.8, 8.8 mm
        self.assertAlmostEqual(box.height(), 150, delta=1)

    def test_folders_without_photos_or_positions(self):
        empty = env.TMP / "empty_folder"
        empty.mkdir(exist_ok=True)
        with self.assertRaisesRegex(QgsProcessingException, "no photos"):
            env.run("photofootprints", FOLDER=str(empty))
        photo(empty / "a.jpg")
        with self.assertRaisesRegex(QgsProcessingException, "GPS position"):
            env.run("photofootprints", FOLDER=str(empty))


class SurveyCoverage(unittest.TestCase):
    def test_counts_and_gaps(self):
        # Two photos of 60 x 100 m over a square of 100 x 100 m: 60 m from the left, and 60 m from x = 20 on.
        prints = env.vector("Polygon", [wkt([(0, 0), (60, 0), (60, 100), (0, 100)]),
                                        wkt([(20, 0), (80, 0), (80, 100), (20, 100)])])
        area = env.vector("Polygon", [wkt(SQUARE)])
        out, log = env.run("surveycoverage", INPUT=prints, AREA=area, MINIMUM=2, CELL=0.5)
        self.assertAlmostEqual(out["COVERED_PCT"], 80, places=6)
        self.assertAlmostEqual(out["ENOUGH_PCT"], 40, places=6)
        self.assertAlmostEqual(out["GAP_HA"], 0.6, delta=0.001)
        gaps = {}
        for r in env.rows(out["OUTPUT"]):
            gaps[r["class"]] = gaps.get(r["class"], 0) + r["area_ha"]
        self.assertAlmostEqual(gaps["no photo"], 0.2, places=4)
        self.assertAlmostEqual(gaps["too few photos"], 0.4, places=4)
        count = gdal.Open(out["COUNT"]).ReadAsArray()
        self.assertEqual((count[100, 10], count[100, 80], count[100, 190]), (1, 2, 0))

    def test_no_footprints(self):
        with self.assertRaisesRegex(QgsProcessingException, "no polygons"):
            env.run("surveycoverage", INPUT=env.vector("Polygon", []), AREA=env.vector("Polygon", [wkt(SQUARE)]))


if __name__ == "__main__":
    unittest.main()
