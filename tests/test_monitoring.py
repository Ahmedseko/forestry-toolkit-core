"""Monitoring tools on synthetic images, rasters and polygons with known areas."""
import unittest
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.core import (QgsCoordinateTransform, QgsGeometry, QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer,
                       QgsVectorLayer)
from qgis.PyQt.QtGui import QColor

from tests import env
from forestry_toolkit.algorithms.base import ForestryAlgorithm, number
from forestry_toolkit.core import change, clearing, landscape
from forestry_toolkit.core.common import Cancelled, Feedback
from forestry_toolkit.core.raster import Raster

WEST, NORTH = 500000.0, 9900000.0
FOREST, SOIL, WATER, GRASS = (80, 100, 78), (195, 173, 141), (75, 96, 96), (95, 140, 80)  # ExG 42, 10, 21, 105


def box(x0, y0, x1, y1):
    """WKT of a rectangle in metres from the left and from the top of the test images."""
    west, east, south, north = WEST + x0, WEST + x1, NORTH - y1, NORTH - y0
    return f"POLYGON(({west} {south},{east} {south},{east} {north},{west} {north},{west} {south}))"


def boxes(*sizes, fields="", values=None, crs=env.UTM):
    return env.vector("Polygon", [box(*size) for size in sizes], fields, values, crs)


def paint(array, px, rectangles):
    """Write (x0, y0, x1, y1, value) rectangles, in metres, into the last two axes of an array."""
    for x0, y0, x1, y1, value in rectangles:
        window = array[..., round(y0 / px):round(y1 / px), round(x0 / px):round(x1 / px)]
        window[:] = np.reshape(value, (-1, 1, 1)) if array.ndim == 3 else value
    return array


def photo(rectangles, size=(200, 160), px=1.0, noise=4.0, name=None, shade=0.0, **kwargs):
    """RGB image of a forest with coloured rectangles. Returns its path."""
    image = np.empty((3, round(size[1] / px), round(size[0] / px)), np.float32)
    paint(image, px, [(0, 0, *size, FOREST), *rectangles])
    image += np.random.default_rng(5).normal(0, noise, image.shape) * (image.max(axis=0) > 0)
    image += np.random.default_rng(6).normal(0, shade, image.shape[1:]) * (image.max(axis=0) > 0)  # same in every band
    return env.raster(np.clip(image, 0, 239).astype(np.uint8), px, name=name, **kwargs)


def run(name, **parameters):
    """env.run() that also gives every output its style. QGIS only does that when it loads the layers."""
    styles, original = [], ForestryAlgorithm.style
    ForestryAlgorithm.style = lambda self, context, dest, function: styles.append((dest, function))
    try:
        out, log = env.run(name, **parameters)
    finally:
        ForestryAlgorithm.style = original
    layers = {v.id(): v for v in out.values() if isinstance(v, QgsVectorLayer)}
    for dest, function in styles:
        file = QgsRasterLayer if dest.endswith(".tif") else QgsVectorLayer
        function(layers.get(dest) or file(dest, "layer"))
    return out, log


def in_small_tiles(function, size=97):
    original = Raster.tiles
    Raster.tiles = lambda self, _=2048, margin=0: original(self, size, margin)
    try:
        return function()
    finally:
        Raster.tiles = original


class Cancel(Feedback):
    def isCanceled(self):  # noqa: N802
        return True


class Clearing(unittest.TestCase):
    CLEARED = [(40, 40, 120, 90, SOIL), (70, 60, 78, 68, FOREST)]  # 4000 m² with one tree left in it

    def test_the_area_does_not_depend_on_the_pixel_size(self):
        found = []
        for px in (0.2, 0.5, 1.0):
            out, log = run("landclearing", INPUT=photo(self.CLEARED, px=px))
            self.assertEqual(out["COUNT"], 1, log.text)
            found.append(out["AREA_HA"])
        np.testing.assert_allclose(found, 0.4, rtol=0.04)  # the rounded corners take about 2 %
        self.assertLess(max(found) - min(found), 0.004)
        row = env.rows(out["OUTPUT"])[0]
        self.assertAlmostEqual(row["area_ha"], found[-1], places=3)

    def test_the_outline_is_drawn_like_by_hand(self):
        out, _ = run("landclearing", INPUT=photo(self.CLEARED))
        shape = next(out["OUTPUT"].getFeatures()).geometry()
        self.assertTrue(shape.isGeosValid())
        self.assertLess(shape.constGet().nCoordinates(), 60)  # the cells have more than 250 corners
        self.assertEqual(shape.constGet().numInteriorRings(), 0)
        kept, _ = run("landclearing", INPUT=photo([(20, 20, 180, 140, SOIL), (60, 50, 120, 110, FOREST)]))
        self.assertEqual(next(kept["OUTPUT"].getFeatures()).geometry().constGet().numInteriorRings(), 1)

    def test_water_strips_specks_and_missing_data_are_not_clearings(self):
        path = photo([(20, 20, 80, 60, WATER), (100, 20, 180, 26, SOIL), (20, 100, 26, 106, SOIL),
                      (120, 80, 200, 160, 0)])
        out, log = run("landclearing", INPUT=path)
        self.assertEqual((out["COUNT"], out["AREA_HA"]), (0, 0), log.text)

    def test_known_areas_and_the_ring_around_them(self):
        # The known clearing lies between two new ones: one grows from it, the other is 40 m away.
        path = photo([(20, 40, 100, 100, SOIL), (140, 40, 180, 100, SOIL)])
        known = boxes((20, 40, 60, 100))
        out, _ = run("landclearing", INPUT=path, EXCLUDE=known)
        self.assertEqual(out["COUNT"], 2)
        self.assertAlmostEqual(out["AREA_HA"], 0.24 + 0.24, delta=0.02)
        out, _ = run("landclearing", INPUT=path, EXCLUDE=known, RING=20)
        self.assertEqual(out["COUNT"], 1)
        self.assertAlmostEqual(out["AREA_HA"], 0.12, delta=0.01)
        # The same known area in degrees gives the same ring.
        degrees = env.vector("Polygon", [_to_degrees(box(20, 40, 60, 100))], crs="EPSG:4326")
        again, _ = run("landclearing", INPUT=path, EXCLUDE=degrees, RING=20)
        self.assertAlmostEqual(again["AREA_HA"], out["AREA_HA"], places=3)
        with self.assertRaisesRegex(Exception, "needs a layer with known areas"):
            run("landclearing", INPUT=path, RING=20)

    def test_an_image_in_degrees_gives_the_same_hectares(self):
        path, warped = photo(self.CLEARED, px=0.5), str(env.TMP / "clearing_degrees.tif")
        gdal.Warp(warped, path, dstSRS="EPSG:4326", dstNodata=0)
        out, _ = run("landclearing", INPUT=warped)
        self.assertEqual(out["OUTPUT"].crs().authid(), "EPSG:4326")
        self.assertAlmostEqual(out["AREA_HA"], 0.4, delta=0.015)

    def test_fresh_soil_only(self):
        path = photo([(20, 20, 80, 80, SOIL), (110, 20, 170, 80, (100, 96, 85))])  # the second is dark and dull
        self.assertEqual(run("landclearing", INPUT=path)[0]["COUNT"], 2)
        self.assertEqual(run("landclearing", INPUT=path, SOIL=120)[0]["COUNT"], 1)

    def test_tiles_leave_no_seam_and_cancel_works(self):
        path = photo(self.CLEARED)
        whole, small = (run(lambda: clearing.bare_ground(path)[0]) for run in (lambda f: f(), in_small_tiles))
        np.testing.assert_array_equal(whole, small)
        with self.assertRaises(Cancelled):
            clearing.bare_ground(path, feedback=Cancel())

    def test_a_clearing_at_the_border_of_the_image_is_not_eaten(self):
        mask, _ = clearing.bare_ground(photo([(0, 0, 200, 160, SOIL)]))
        self.assertEqual(mask.min(), 1)


def _to_degrees(wkt):
    shape = QgsGeometry.fromWkt(wkt)
    shape.transform(QgsCoordinateTransform(env.crs(), env.crs("EPSG:4326"), QgsProject.instance()))
    return shape.asWkt(12)


class Trees(unittest.TestCase):
    OLD = [(0, 0), (10, 0), (20, 0), (30, 0), (200, 0)]
    NEW = [(0.5, 0), (10.4, 0), (11, 0), (40, 0)]

    def layer(self, points):
        return env.vector("Point", [f"POINT({WEST + x} {NORTH + y})" for x, y in points])

    def test_lost_new_and_unchanged(self):
        out, log = run("treechange", OLD=self.layer(self.OLD), NEW=self.layer(self.NEW), DISTANCE=3)
        self.assertEqual((out["UNCHANGED_COUNT"], out["LOST_COUNT"], out["NEW_COUNT"]), (2, 3, 2), log.text)
        rows = env.rows(out["OUTPUT"])
        self.assertEqual(sorted(r["moved_m"] for r in rows if r["status"] == "unchanged"), [0.4, 0.5])
        self.assertIn("+0.45 m to the east", log.text)

    def test_only_the_area_that_both_surveys_cover_counts(self):
        out, _ = run("treechange", OLD=self.layer(self.OLD), NEW=self.layer(self.NEW), AREA=boxes((-5, -5, 100, 5)))
        self.assertEqual((out["UNCHANGED_COUNT"], out["LOST_COUNT"], out["NEW_COUNT"]), (2, 2, 2))

    def test_an_empty_survey(self):
        out, _ = run("treechange", OLD=self.layer(self.OLD), NEW=self.layer([]))
        self.assertEqual((out["UNCHANGED_COUNT"], out["LOST_COUNT"], out["NEW_COUNT"]), (0, 5, 0))


class Areas(unittest.TestCase):
    def test_gained_lost_and_unchanged(self):
        # 100 x 100 m moves 40 m to the right; the second layer has the overlap twice.
        after = boxes((40, 0, 140, 100), (40, 0, 60, 100))
        out, log = run("areachange", BEFORE=boxes((0, 0, 100, 100)), AFTER=after)
        found = [out[k] for k in ("GAINED_HA", "LOST_HA", "UNCHANGED_HA")]
        # The scale of UTM makes 0.08 % of difference to the ellipsoid here.
        np.testing.assert_allclose(found, [0.4, 0.4, 0.6], rtol=1e-3, err_msg=log.text)
        row = env.rows(out["TABLE"])[0]
        self.assertAlmostEqual(row["before_ha"], 1, places=2)
        self.assertAlmostEqual(row["net_ha"], 0, places=3)

    def test_every_class_on_its_own_and_layers_in_degrees(self):
        fields, crs = "kind:string", "EPSG:4326"
        before = env.vector("Polygon", [_to_degrees(box(0, 0, 100, 100)), _to_degrees(box(100, 0, 200, 100))], fields,
                            [["forest"], ["palm"]], crs)
        after = boxes((0, 0, 50, 100), (50, 0, 200, 100), fields=fields, values=[["forest"], ["palm"]])
        out, _ = run("areachange", BEFORE=before, BEFORE_CLASS="kind", AFTER=after, AFTER_CLASS="kind")
        rows = {r["class"]: r for r in env.rows(out["TABLE"])}
        self.assertAlmostEqual(rows["forest"]["lost_ha"], 0.5, places=2)
        self.assertAlmostEqual(rows["palm"]["gained_ha"], 0.5, places=2)
        self.assertAlmostEqual(rows["palm"]["same_ha"], 1.0, places=2)
        self.assertEqual(sorted((r["change"], r["class"]) for r in env.rows(out["OUTPUT"])),
                         [("gained", "palm"), ("lost", "forest"), ("unchanged", "forest"), ("unchanged", "palm")])
        with self.assertRaisesRegex(Exception, "of both layers, or of neither"):
            run("areachange", BEFORE=before, BEFORE_CLASS="kind", AFTER=after)

    def test_self_crossing_polygons_and_an_empty_layer(self):
        bow = env.vector("Polygon", [f"POLYGON(({WEST} {NORTH},{WEST + 100} {NORTH + 100},{WEST + 100} {NORTH},"
                                     f"{WEST} {NORTH + 100},{WEST} {NORTH}))"])
        out, _ = run("areachange", BEFORE=bow, AFTER=boxes())
        self.assertAlmostEqual(out["LOST_HA"], 0.5, places=2)  # two triangles
        self.assertEqual((out["GAINED_HA"], out["UNCHANGED_HA"]), (0, 0))


class Vegetation(unittest.TestCase):
    """0.8 everywhere; 0.2 on 0.24 ha (loss), 1.0 on 0.06 ha (gain) and 0.7 on 0.12 ha (too little to count)."""

    CHANGES = [(10, 10, 70, 50, 0.2), (100, 10, 130, 30, 1.0), (100, 60, 140, 90, 0.7)]

    def raster(self, changes=(), px=1.0, size=(200, 160), **kwargs):
        array = np.full((round(size[1] / px), round(size[0] / px)), 0.8, np.float32)
        return env.raster(paint(array, px, changes), px, **kwargs)

    def test_loss_and_gain_with_a_fixed_limit(self):
        out, log = run("vegetationchange", BEFORE=self.raster(), AFTER=self.raster(self.CHANGES), MINIMUM=700)
        found = [out[k] for k in ("LOSS_HA", "GAIN_HA", "STABLE_HA")]
        np.testing.assert_allclose(found, [0.24, 0.06, 2.9], atol=1e-9, err_msg=log.text)
        self.assertEqual([r["change"] for r in env.rows(out["OUTPUT"])], ["loss"])  # the gain is smaller than 700 m²
        classes = gdal.Open(out["RASTER"]).ReadAsArray()
        self.assertEqual([classes[20, 20], classes[20, 110], classes[70, 110]],
                         [change.LOSS, change.GAIN, change.STABLE])
        page = Path(out["REPORT"]).read_text(encoding="utf-8")
        self.assertIn("Vegetation change", page)
        self.assertIn("0.24", page)

    def test_a_season_that_shifts_everything_is_taken_off_with_an_unchanged_area(self):
        drier = [(0, 0, 200, 160, 0.55), (10, 10, 70, 50, 0.05)]  # everything drops 0.25, one place really cleared
        paths = dict(BEFORE=self.raster(), AFTER=self.raster(drier))
        out, log = run("vegetationchange", **paths)
        np.testing.assert_allclose(out["LOSS_HA"], 3.2, atol=1e-9)
        self.assertIn("whole map changed", log.text)
        out, log = run("vegetationchange", UNCHANGED=boxes((100, 0, 200, 160)), **paths)
        np.testing.assert_allclose([out["LOSS_HA"], out["GAIN_HA"]], [0.24, 0], atol=1e-9, err_msg=log.text)
        self.assertAlmostEqual(out["OFFSET"], -0.25, places=5)

    def test_rasters_of_different_size_and_extent(self):
        # The second one is finer and ends 100 m earlier: what it does not cover is no change.
        fine = self.raster(self.CHANGES, px=0.5, size=(100, 160))
        out, _ = run("vegetationchange", BEFORE=self.raster(), AFTER=fine)
        np.testing.assert_allclose([out["LOSS_HA"], out["GAIN_HA"], out["STABLE_HA"]], [0.24, 0, 1.36], atol=1e-9)

    def test_limits_from_the_standard_deviation(self):
        rng = np.random.default_rng(3)
        old = rng.normal(0.6, 0.05, (200, 200)).astype(np.float32)
        new = old - 0.1 + rng.normal(0, 0.05, old.shape).astype(np.float32)  # the whole image is a bit darker
        new[:20, :20] -= 0.5
        classes, _, facts = change.difference(env.raster(old), env.raster(new), 0.2, 3.0)
        self.assertAlmostEqual(facts["mean"], -0.105, delta=0.002)
        self.assertAlmostEqual(facts["high"] - facts["mean"], 3 * facts["std"])
        self.assertGreater((classes[:20, :20] == change.LOSS).mean(), 0.99)
        self.assertLess((classes[20:] != change.STABLE).mean(), 0.001)

    def test_nothing_in_common_and_a_zero_limit(self):
        far = self.raster(origin=(600000.0, NORTH))
        with self.assertRaisesRegex(Exception, "no valid cells in common"):
            run("vegetationchange", BEFORE=self.raster(), AFTER=far)
        with self.assertRaisesRegex(Exception, "larger than 0"):
            run("vegetationchange", BEFORE=self.raster(), AFTER=self.raster(), LIMIT=0)


class LandCover(unittest.TestCase):
    def test_transitions_use_the_names_of_the_legend(self):
        old = np.full((100, 100), 2001, np.int32)
        new = paint(old.copy(), 1.0, [(0, 0, 100, 20, 20071), (0, 20, 100, 30, 2014), (0, 90, 100, 100, -9)])
        before, after = QgsRasterLayer(env.raster(old), "before"), QgsRasterLayer(env.raster(new, nodata=-9), "after")
        after.setRenderer(QgsPalettedRasterRenderer(after.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(v, QColor(c), n) for v, c, n in (
                (2001, "#006400", "Primary forest"), (20071, "#ffd700", "Shrub"), (2014, "#ff0000", "Bare land"))]))
        out, log = run("landcoverchange", BEFORE=before, AFTER=after)
        self.assertEqual([(r["value"], r["from_name"], r["to_name"], r["area_ha"]) for r in env.rows(out["TABLE"])], [
            (0, "Primary forest", "Primary forest", 0.6), (1, "Primary forest", "Bare land", 0.1),
            (2, "Primary forest", "Shrub", 0.2)], log.text)
        self.assertAlmostEqual(out["CHANGED_HA"], 0.3)
        codes = gdal.Open(out["RASTER"]).ReadAsArray()
        self.assertEqual([codes[5, 5], codes[25, 5], codes[50, 5], codes[95, 5]], [2, 1, change.SAME, change.UNKNOWN])
        self.assertIn("Transition matrix", Path(out["REPORT"]).read_text(encoding="utf-8"))

    def test_an_index_is_refused_and_tiles_agree(self):
        index = env.raster(np.random.default_rng(1).random((50, 50)).astype(np.float32))
        with self.assertRaisesRegex(Exception, "whole class numbers"):
            run("landcoverchange", BEFORE=index, AFTER=index)
        rng = np.random.default_rng(2)
        a, b = (env.raster(rng.integers(1, 6, (200, 230)).astype(np.uint8)) for _ in range(2))
        whole, small = change.transitions(a, b), in_small_tiles(lambda: change.transitions(a, b))
        np.testing.assert_array_equal(whole[0], small[0])
        np.testing.assert_allclose(whole[2], small[2])


class Pattern(unittest.TestCase):
    """1000 x 1000 m of forest in 2000 x 2000 m of land, cells of 10 m, edge depth 100 m."""

    def forest(self, *extra):
        return paint(np.zeros((200, 200), np.uint8), 10.0, [(500, 500, 1500, 1500, 1), *extra])

    def test_one_patch(self):
        out, log = run("fragmentation", INPUT=env.raster(self.forest(), 10.0))
        self.assertEqual((out["PATCHES"], out["FOREST_HA"], out["CORE_HA"], out["EDGE_HA"]), (1, 100, 64, 36), log.text)
        self.assertAlmostEqual(out["EDGE_M_HA"], 10)  # 4000 m on 400 ha
        self.assertAlmostEqual(out["LARGEST_PCT"], 25)
        self.assertIn("Mean patch", Path(out["REPORT"]).read_text(encoding="utf-8"))

    def test_an_opening_an_islet_and_the_distance_between_patches(self):
        cells = self.forest((900, 900, 1100, 1100, 0), (980, 980, 1020, 1020, 1), (1700, 500, 1800, 1500, 1))
        classes, facts = landscape.fragmentation(cells > 0, np.ones(cells.shape, bool), (10, 10), 100)
        self.assertEqual([classes[100, x] for x in (55, 85, 75, 100, 175, 5)], [
            landscape.EDGE, landscape.PERFORATION, landscape.CORE, landscape.ISLET, landscape.ISLET, landscape.OPEN])
        self.assertEqual(facts["patches"], 3)
        # centre to centre: 80 m of open land and half a cell on each side; the strip lies 200 m away
        self.assertAlmostEqual(facts["neighbour_m"], (90 + 90 + 210) / 3)

    def test_missing_data_is_not_an_edge(self):
        cells = np.ones((100, 100), np.uint8)
        cells[:, 60:] = 255
        out, log = run("fragmentation", INPUT=env.raster(cells, 10.0, nodata=255))
        self.assertEqual((out["LAND_HA"], out["CORE_HA"], out["EDGE_M_HA"]), (60, 60, 0))
        self.assertIn("no open land", log.text)

    def test_polygons_a_study_area_and_a_finer_raster(self):
        out, _ = run("fragmentation", INPUT=boxes((503, 503, 1503, 1503)), AREA=boxes((0, 0, 2000, 2000)))
        self.assertAlmostEqual(out["CORE_HA"], 64, delta=1)
        self.assertAlmostEqual(out["LAND_HA"], 400, delta=1)
        alone, _ = run("fragmentation", INPUT=boxes((500, 500, 1500, 1500)))
        self.assertEqual((alone["CORE_HA"], alone["EDGE_HA"]), (64, 36))  # the land around the polygon is not forest
        fine, _ = run("fragmentation", INPUT=env.raster(np.kron(self.forest(), np.ones((4, 4), np.uint8)), 2.5))
        self.assertEqual((fine["FOREST_HA"], fine["CORE_HA"]), (100, 64))

    def test_no_forest_and_too_many_cells(self):
        with self.assertRaisesRegex(Exception, "no forest"):
            run("fragmentation", INPUT=env.raster(np.zeros((20, 20), np.uint8), 10.0))
        with self.assertRaisesRegex(Exception, "larger cell size"):
            run("fragmentation", INPUT=boxes((0, 0, 100000, 100000)), CELL=1)


class Canopy(unittest.TestCase):
    """A height model of 100 x 100 m, 20 m high, with openings of 9, 100 and 1600 m²."""

    HOLES = [(10, 10, 13, 13, 1.0), (30, 10, 40, 20, 0.5), (50, 50, 90, 90, 3.0)]

    def model(self, px=0.5, **kwargs):
        return env.raster(paint(np.full((round(100 / px),) * 2, 20, np.float32), px, self.HOLES), px, **kwargs)

    def test_gaps_between_the_smallest_and_the_largest(self):
        for px in (0.25, 1.0):
            out, log = run("canopygaps", INPUT=self.model(px))
            row, = env.rows(out["OUTPUT"])  # 9 m² is too small, 3 m is too high for a gap
            self.assertAlmostEqual(row["area_m2"], 100, delta=0.2)
            self.assertAlmostEqual(row["share_pct"], 1.0, delta=0.01)
        out, _ = run("canopygaps", INPUT=self.model(), HEIGHT=5, AREA=boxes((0, 0, 100, 50)))
        self.assertEqual(out["COUNT"], 1)
        self.assertAlmostEqual(out["SHARE_PCT"], 2.0, delta=0.01)
        out, _ = run("canopygaps", INPUT=self.model(), HEIGHT=5, MAXIMUM=1000)
        self.assertEqual(out["COUNT"], 1)

    def test_gaps_in_an_image(self):
        out, _ = run("canopygaps", INPUT=photo([(30, 30, 40, 50, SOIL)], px=0.25, noise=1), KIND=1)
        self.assertEqual(out["COUNT"], 1)
        self.assertAlmostEqual(out["AREA_HA"], 0.02, delta=0.0005)

    def test_cover_of_stands_and_of_grid_cells(self):
        path = self.model(nodata=-1)
        stands = boxes((45, 45, 95, 95), (0, 50, 40, 90), (90, 0, 110, 20), (300, 0, 310, 10), fields="stand:string",
                       values=[["a"], ["b"], ["edge"], ["outside"]])
        out, log = run("canopycover", INPUT=path, ZONES=stands)
        rows = {r["stand"]: (r["cover_pct"], r["data_pct"]) for r in env.rows(out["OUTPUT"])}
        self.assertEqual([rows[k] for k in ("a", "b", "edge")], [(36.0, 100), (100, 100), (100, 50)], log.text)
        self.assertEqual((number(rows["outside"][0]), rows["outside"][1]), (None, 0))
        out, _ = run("canopycover", INPUT=path, GRID=50)
        self.assertEqual(sorted(r["cover_pct"] for r in env.rows(out["OUTPUT"])), [36.0, 95.64, 100, 100])
        self.assertAlmostEqual(out["COVER_PCT"], 100 * (1 - 1709 / 10000), places=3)

    def test_cover_from_an_image_in_degrees(self):
        path, warped = photo([(0, 0, 100, 160, SOIL)], px=0.5, noise=1, shade=8), str(env.TMP / "cover_degrees.tif")
        gdal.Warp(warped, path, dstSRS="EPSG:4326", dstNodata=0)
        out, _ = run("canopycover", INPUT=warped, KIND=1, ZONES=boxes((50, 20, 150, 120)))
        row, = env.rows(out["OUTPUT"])
        self.assertAlmostEqual(row["cover_pct"], 50, delta=1)
        self.assertAlmostEqual(row["data_pct"], 100, delta=0.2)


if __name__ == "__main__":
    unittest.main()
