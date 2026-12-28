"""Remote sensing tools on small images whose answer can be worked out by hand. Nothing here uses the internet."""
import json
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from osgeo import gdal

from tests import env
from qgis.core import (QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsProcessingException,
                       QgsRasterLayer)
from forestry_toolkit import net
from forestry_toolkit.algorithms import remote
from forestry_toolkit.core import classify, indices, stac
from forestry_toolkit.core.common import Cancelled, Feedback

COLOURS = dict(blue=0.04, green=0.08, red=0.05, nir=0.45, swir1=0.20, swir2=0.10)
EXPECTED = {  # from COLOURS with a pocket calculator
    "NDVI": 0.8, "GNDVI": 0.698113, "EVI": 0.689655, "EVI2": 0.636943, "SAVI": 0.6, "NDWI": -0.698113, "NDMI": 0.384615,
    "MNDWI": -0.428571, "NBR": 0.636364, "ExG": 0.411765, "VARI": 0.333333}
EVERY = list(range(len(EXPECTED)))
SENSORS, SCALES = list(indices.SENSORS), list(indices.SCALES)


def read(path):
    return gdal.Open(str(path)).ReadAsArray()


def image(sensor, scale=(1.0, 0.0), kind=np.uint16, colours=COLOURS, size=4, **kwargs):
    """A plain image in the band order of a sensor, with reflectance stored as (value - offset) / scale."""
    order = indices.SENSORS[SENSORS[sensor]]
    values = np.full((max(order.values()) if sensor != 1 else 12, size, size), 0.3, float)
    for role, band in order.items():
        values[band - 1] = colours[role]
    stored = (values - scale[1]) / scale[0]
    return env.raster(stored.astype(kind) if kind == np.float32 else np.rint(stored).astype(kind), 10.0, **kwargs)


class Indices(unittest.TestCase):
    def test_every_formula_in_every_file_format(self):
        for sensor, (name, scale) in ((0, (SCALES[1], (0.0001, 0.0))), (1, (SCALES[2], (0.0001, -0.1))),
                                      (2, (SCALES[3], (0.0000275, -0.2))), (0, (SCALES[0], (1.0, 0.0)))):
            with self.subTest(name):
                path = image(sensor, scale, np.float32 if scale[0] == 1 else np.uint16)
                out, log = env.run("spectralindex", INPUT=path, INDICES=EVERY, SENSOR=sensor)
                self.assertIn(f": {name}", log.text)
                self.assertNotIn("looks more like", log.text)
                result = gdal.Open(out["OUTPUT"])
                for i, (index, value) in enumerate(EXPECTED.items()):
                    band = result.GetRasterBand(i + 1)
                    self.assertEqual(band.GetDescription(), index)
                    np.testing.assert_allclose(band.ReadAsArray(), value, atol=1e-3 if sensor == 2 else 1e-5,
                                               err_msg=index)

    def test_empty_pixels_and_reflectance_below_zero(self):
        data = np.full((4, 2, 3), 2000, np.uint16)  # red, green, blue, near infrared with an offset of 1000
        data[:, 0, 0] = 0  # empty in every band
        data[3, 0, 1] = 65535  # NoData in one band
        data[0, 0, 2] = 900  # red below zero counts as zero
        out, _ = env.run("spectralindex", INPUT=env.raster(data, nodata=65535), SENSOR=4, VALUES=3, INDICES=[0])
        result = gdal.Open(out["OUTPUT"])
        np.testing.assert_allclose(result.ReadAsArray(), [[-9999, -9999, 1], [0, 0, 0]], atol=1e-6)
        self.assertEqual(result.GetRasterBand(1).GetNoDataValue(), -9999)
        # Zero in both bands has no ratio, even though another band has data.
        data = np.full((4, 1, 2), 100, np.uint8)
        data[[0, 3], 0, 0] = 0
        out, _ = env.run("spectralindex", INPUT=env.raster(data), SENSOR=4, INDICES=[0])
        np.testing.assert_allclose(read(out["OUTPUT"]), [[-9999, 0]])

    def test_wrong_settings_are_noticed(self):
        path = image(0, (0.0001, -0.1))
        _, log = env.run("spectralindex", INPUT=path, SENSOR=0, VALUES=2)
        self.assertIn("looks more like '(Value - 1000) / 10000", log.text)
        rgb = image(5, (1 / 400, 0), np.uint8)
        _, log = env.run("spectralindex", INPUT=rgb, SENSOR=5, INDICES=[9, 10])
        self.assertNotIn("wrong", log.text)
        _, log = env.run("spectralindex", INPUT=image(4, (1 / 400, 0), np.uint8), SENSOR=4, INDICES=[2])
        self.assertIn("EVI, EVI2 and SAVI need reflectance", log.text)
        with self.assertRaisesRegex(QgsProcessingException, "Near infrared band: images of the chosen kind"):
            env.run("spectralindex", INPUT=rgb, SENSOR=5, INDICES=[0])
        with self.assertRaisesRegex(QgsProcessingException, r"band 7 does not exist, '.*' has 3 band"):
            env.run("spectralindex", INPUT=rgb, SENSOR=0, INDICES=[0])

    def test_own_band_numbers_and_style(self):
        out, log = env.run("spectralindex", INPUT=image(0, (0.0001, 0.0)), SENSOR=5, NIR=7, RED=3, INDICES=[0])
        np.testing.assert_allclose(read(out["OUTPUT"]), 0.8, atol=1e-5)
        self.assertIn("Near infrared band: 7", log.text)
        layer = QgsRasterLayer(env.raster(np.linspace(0, 1, 40000, dtype=np.float32).reshape(200, 200)), "index")
        remote._index_style(layer)
        items = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
        self.assertEqual(len(items), 5)
        self.assertLess(abs(items[2].value - 0.5), 0.03)


class Burn(unittest.TestCase):
    # NBR before and after, severity class. The last pair has no data.
    PIXELS = [(0.0, 0.6, 8), (0.1, 0.4, 1), (0.1, 0.25, 2), (0.5, 0.5, 3), (0.5, 0.3, 4), (0.5, 0.2, 5), (0.5, 0.0, 6),
              (0.6, -0.2, 7), (0.7, -0.7, 8), (0.5, -9999, 0)]

    def test_classes_areas_and_report(self):
        before, after, classes = (np.array([list(v)], np.float32) for v in zip(*self.PIXELS))
        report = str(env.TMP / "burn.html")
        out, log = env.run("burnseverity", BEFORE=env.raster(before, 100.0, nodata=-9999), KIND=1, REPORT=report,
                           AFTER=env.raster(after, 100.0, nodata=-9999))
        np.testing.assert_array_equal(read(out["CLASSES"]), classes)
        dnbr, rbr = read(out["CHANGE"])
        np.testing.assert_allclose(dnbr[0, [5, 9]], [0.3, -9999], atol=1e-6)
        np.testing.assert_allclose(rbr[0, [5, 9]], [0.3 / 1.501, -9999], atol=1e-6)
        self.assertEqual([(r["class"], r["area_ha"]) for r in env.rows(out["SUMMARY"])],
                         [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1), (8, 2)])
        self.assertAlmostEqual(out["BURNED_HA"], 4.0)
        html = Path(report).read_text(encoding="utf-8")
        self.assertIn("Validate them in the field", html)
        self.assertIn("shift with the vegetation", html)

    def test_images_with_different_formats_and_grids(self):
        # NBR 0.35 / 0.55 before (values / 10000), -0.15 / 0.45 after (offset of 1000, larger, shifted by 5 pixels).
        burned = dict(COLOURS, nir=0.15, swir2=0.30)
        before = image(0, (0.0001, 0.0), origin=(500000.0, 9900000.0))
        after = image(0, (0.0001, -0.1), colours=burned, size=20, origin=(499950.0, 9900050.0))
        out, log = env.run("burnseverity", BEFORE=before, AFTER=after)
        np.testing.assert_allclose(read(out["CHANGE"])[0], 0.35 / 0.55 + 0.15 / 0.45, atol=1e-5)
        self.assertEqual(read(out["CLASSES"]).shape, (4, 4))
        self.assertIn(SCALES[1], log.text)
        self.assertIn(SCALES[2], log.text)

    def test_water_that_dries_out_is_not_a_burn(self):
        # One cell of open water before the fire that is bare mud after it, and one cell of forest that burned.
        green, nir, swir2 = (indices.SENSORS[SENSORS[0]][k] - 1 for k in ("green", "nir", "swir2"))
        before, after = np.full((10, 1, 2), 0.3, np.float32), np.full((10, 1, 2), 0.3, np.float32)
        before[[green, nir, swir2], 0, 0], before[[green, nir, swir2], 0, 1] = (0.06, 0.03, 0.01), (0.08, 0.45, 0.10)
        after[[green, nir, swir2], 0, 0], after[[green, nir, swir2], 0, 1] = (0.10, 0.15, 0.25), (0.08, 0.15, 0.30)
        paths = dict(BEFORE=env.raster(before, 10.0), AFTER=env.raster(after, 10.0))
        out, log = env.run("burnseverity", **paths)
        np.testing.assert_array_equal(read(out["CLASSES"]), [[0, 7]], log.text)
        out, _ = env.run("burnseverity", WATER=False, **paths)
        np.testing.assert_array_equal(read(out["CLASSES"]), [[7, 7]])

    def test_the_change_of_an_unburned_area_is_taken_off(self):
        at = dict(origin=(500000.0, 9900000.0))
        before = env.raster(np.full((4, 4), 0.6, np.float32), 10.0, **at)
        after = env.raster(np.array([[0.45, 0.45, 0.05, 0.05]] * 4, np.float32), 10.0, **at)  # left half only senesced
        left = env.vector("Polygon", ["POLYGON((500000 9899960,500020 9899960,500020 9900000,500000 9900000,"
                                      "500000 9899960))"])
        out, log = env.run("burnseverity", BEFORE=before, AFTER=after, KIND=1, UNBURNED=left)
        np.testing.assert_allclose(read(out["CHANGE"])[0], [[0, 0, 0.4, 0.4]] * 4, atol=1e-6)
        np.testing.assert_array_equal(read(out["CLASSES"]), [[3, 3, 5, 5]] * 4)
        self.assertAlmostEqual(out["OFFSET"], 0.15, places=6)
        away = env.vector("Polygon", ["POLYGON((600000 9899960,600020 9899960,600020 9900000,600000 9899960))"])
        with self.assertRaisesRegex(QgsProcessingException, "no valid pixels in the unburned area"):
            env.run("burnseverity", BEFORE=before, AFTER=after, KIND=1, UNBURNED=away)

    def test_input_that_does_not_fit(self):
        nbr, far = env.raster(np.full((4, 4), 0.5, np.float32)), dict(origin=(600000.0, 9900000.0))
        for nodata in (-9999, None):
            with self.assertRaisesRegex(QgsProcessingException, "no valid pixels in common"):
                env.run("burnseverity", BEFORE=nbr, KIND=1,
                        AFTER=env.raster(np.full((4, 4), 0.5, np.float32), nodata=nodata, **far))
        with self.assertRaisesRegex(QgsProcessingException, "no valid pixels in common"):
            env.run("burnseverity", BEFORE=image(0, (0.0001, 0.0)), AFTER=image(0, (0.0001, 0.0), **far))
        with self.assertRaisesRegex(QgsProcessingException, "does not hold NBR"):
            env.run("burnseverity", BEFORE=nbr, KIND=1, AFTER=env.raster(np.full((4, 4), 350, np.float32)))
        with self.assertRaisesRegex(QgsProcessingException, "2.2 µm: images of the chosen kind"):
            env.run("burnseverity", BEFORE=image(3), AFTER=image(3), SENSOR=3)


class Clouds(unittest.TestCase):
    def mask(self, codes, kind=np.uint8, data=None, px=20.0, **parameters):
        data = np.full((2, 4, 4), 700, np.uint16) if data is None else data
        out, log = env.run("cloudmask", INPUT=env.raster(data, 10.0), QUALITY=env.raster(np.array(codes, kind), px),
                           **parameters)
        return gdal.Open(out["OUTPUT"]), out["MASKED_PCT"], log

    def test_scene_classification_on_a_coarser_grid(self):
        result, share, log = self.mask([[4, 9], [3, 11]])
        expected = np.full((4, 4), 700)
        expected[:2, 2:] = expected[2:, :2] = 0  # cloud and shadow; snow stays
        np.testing.assert_array_equal(result.ReadAsArray(), [expected, expected])
        self.assertEqual((share, result.GetRasterBand(1).GetNoDataValue()), (50, 0))
        self.assertIn("Removed: 50.0%", log.text)
        self.assertEqual(self.mask([[4, 9], [3, 11]], MASK=[3])[1], 25)
        self.assertEqual(self.mask([[0, 1], [10, 6]], MASK=[0])[1], 50)

    def test_landsat_bits(self):
        # Clear, cloud, dilated cloud, shadow, cirrus, snow, water, fill (values as they occur in QA_PIXEL files)
        codes = np.array([[21824, 22280, 21826, 23888], [54596, 30048, 21952, 1]], np.uint16)
        data = np.full((1, 2, 4), 9000, np.uint16)
        for kinds, removed in (([0, 1, 2], [1, 2, 3, 4, 7]), ([0], [1, 2, 7]), ([1], [3, 7]), ([2], [4, 7]),
                               ([3], [5, 7])):
            result, _, _ = self.mask(codes, np.uint16, data, 10.0, KIND=1, MASK=kinds)
            self.assertEqual(np.flatnonzero(result.ReadAsArray() == 0).tolist(), removed, kinds)

    def test_what_the_image_carries_is_kept(self):
        data = np.array([[[1.5, np.nan]], [[2.5, 3.5]]], np.float32)
        path = env.raster(data, 10.0, nodata=-1)
        source = gdal.Open(path, gdal.GA_Update)
        source.GetRasterBand(2).SetDescription("B8")
        source.GetRasterBand(2).SetScale(0.5)
        source.GetRasterBand(2).SetOffset(-3)
        source = None
        out, _ = env.run("cloudmask", INPUT=path, QUALITY=env.raster(np.array([[9, 4]], np.uint8), 10.0))
        result = gdal.Open(out["OUTPUT"])
        band = result.GetRasterBand(2)
        self.assertEqual((band.GetDescription(), band.GetScale(), band.GetOffset()), ("B8", 0.5, -3))
        self.assertEqual((band.GetNoDataValue(), band.DataType), (-1, gdal.GDT_Float32))
        np.testing.assert_array_equal(band.ReadAsArray(), [[-1, 3.5]])

    def test_wrong_type_of_quality_layer(self):
        with self.assertRaisesRegex(QgsProcessingException, "goes up to 9"):
            self.mask([[4, 9], [3, 8]], KIND=1)
        with self.assertRaisesRegex(QgsProcessingException, "does not fit its type"):
            self.mask([[21824, 22280], [21824, 1]], np.uint16)


def landscape(noise=0.01):
    """
    Four bands, 60 x 60 pixels of 10 m: water on the left, forest in the middle, bare soil on the right, an empty
    corner. Returns (path, true classes 1 to 3 with 0 for empty).
    """
    truth = np.repeat([[1, 2, 3]], 20, axis=1).repeat(60, axis=0)
    truth[:10, :10] = 0
    colours = np.array([[0, 0, 0, 0], [0.03, 0.05, 0.03, 0.02], [0.03, 0.06, 0.04, 0.40], [0.12, 0.16, 0.22, 0.30]])
    data = colours[truth].transpose(2, 0, 1) + np.random.default_rng(5).normal(0, noise, (4, 60, 60)) * (truth > 0)
    return env.raster(np.where(truth > 0, np.maximum(data, 0.001), 0).astype(np.float32), 10.0), truth


def square(col, row, size=5):
    x, y = 500000 + col * 10, 9900000 - row * 10
    s = size * 10
    return f"POLYGON(({x} {y},{x + s} {y},{x + s} {y - s},{x} {y - s},{x} {y}))"


class Classes(unittest.TestCase):
    PLACES = [(3, 15), (12, 30), (5, 50), (23, 15), (32, 30), (25, 50), (43, 15), (52, 30), (45, 50)]
    NAMES = ["water"] * 3 + ["forest"] * 3 + ["soil"] * 3

    def test_cancel_after_first_tile_keeps_previous_result(self):
        class CancelDuringWrite(Feedback):
            progress = 0

            def setProgress(self, percent):
                self.progress = percent

            def isCanceled(self):
                return self.progress > 0

        source = env.raster(np.tile(np.arange(1, 201, dtype=np.uint8), (8, 12)))
        target = env.TMP / "cancel-classification.tif"
        for previous in (None, b"previous result"):
            if previous:
                target.write_bytes(previous)
            with self.assertRaises(Cancelled):
                classify.unsupervised(source, target, 2, [1], CancelDuringWrite())
            self.assertEqual(target.read_bytes() if target.exists() else None, previous)
            self.assertFalse(list(env.TMP.glob(".ftk-*")))

    def test_failed_burn_map_discards_both_outputs(self):
        source = env.raster(np.full((10, 10), 3, np.float32))
        outputs = [env.TMP / name for name in ("bad-change.tif", "bad-classes.tif")]
        with self.assertRaisesRegex(ValueError, "NBR"):
            indices.burn_severity(source, source, *outputs, [1], [(1, 0)] * 2)
        self.assertFalse(any(path.exists() for path in outputs))

    def test_classification_cannot_replace_input(self):
        source, _ = landscape()
        original = Path(source).read_bytes()
        with self.assertRaisesRegex(ValueError, "separate file"):
            classify.unsupervised(source, source, 2, [1])
        self.assertEqual(Path(source).read_bytes(), original)

    def test_kmeans_finds_the_three_surfaces(self):
        path, truth = landscape()
        out, log = env.run("unsupervised", INPUT=path, CLASSES=3)
        found = read(out["OUTPUT"])
        np.testing.assert_array_equal(found, truth)  # water is the darkest, bare soil the brightest
        self.assertIn("Class 1: 11.00 ha", log.text)  # 1100 pixels of 100 m²
        np.testing.assert_array_equal(read(env.run("unsupervised", INPUT=path, CLASSES=3)[0]["OUTPUT"]), found)
        with self.assertRaisesRegex(QgsProcessingException, "Choose fewer classes"):
            env.run("unsupervised", INPUT=env.raster(np.ones((1, 8, 8), np.uint8)), CLASSES=2)
        with self.assertRaisesRegex(QgsProcessingException, "no valid pixels"):
            env.run("unsupervised", INPUT=env.raster(np.zeros((3, 8, 8), np.uint8)), CLASSES=2)

    def test_training_polygons(self):
        path, truth = landscape()
        polygons = env.vector("Polygon", [square(*p) for p in self.PLACES], "name:string", [[n] for n in self.NAMES])
        report = str(env.TMP / "classes.html")
        out, log = env.run("supervised", INPUT=path, TRAINING=polygons, FIELD="name", REPORT=report)
        # Numbered from A to Z: forest 1, soil 2, water 3
        np.testing.assert_array_equal(read(out["OUTPUT"]), np.array([0, 3, 1, 2])[truth])
        self.assertEqual((out["OVERALL"], out["KAPPA"]), (1, 1), log.text)
        html = Path(report).read_text(encoding="utf-8")
        for words in ("Training polygons</th><td class=n>6", "Test polygons</th><td class=n>3", "forest",
                      "randomly placed"):
            self.assertIn(words, html)
        self.assertNotIn("Few training pixels", log.text)

    def test_numbered_classes_in_degrees_and_special_cases(self):
        path, truth = landscape()
        import processing
        places = [square(*p) for p in self.PLACES[:4]] + [square(43, 15, 0.4), square(200, 0)]
        polygons = env.vector("Polygon", places, "code:int", [[7], [7], [7], [20], [30], [30]])
        degrees = processing.run("native:reprojectlayer", {"INPUT": polygons, "TARGET_CRS": "EPSG:4326",
                                                           "OUTPUT": "memory:"})["OUTPUT"]
        out, log = env.run("supervised", INPUT=path, TRAINING=degrees, FIELD="code", SHARE=34)
        self.assertEqual(set(np.unique(read(out["OUTPUT"]))), {0, 7, 20, 30})
        self.assertGreater((read(out["OUTPUT"]) == np.array([0, 7, 20, 30])[truth]).mean(), 0.9)
        self.assertIn("1 training polygons lie outside", log.text)
        self.assertIn("smallest distance decides: 20, 30", log.text)  # 25 pixels and 1 pixel for four bands
        self.assertIn("only one polygon: 20, 30", log.text)
        out, log = env.run("supervised", INPUT=path, TRAINING=degrees, FIELD="code", SHARE=0)
        self.assertNotIn("OVERALL", out)
        with self.assertRaisesRegex(QgsProcessingException, "At least two classes"):
            env.run("supervised", INPUT=path, TRAINING=env.vector("Polygon", places[:2], "code:int", [[1], [1]]),
                    FIELD="code")

    def test_held_back_polygons_do_not_train(self):
        # The third forest polygon lies on bare soil: whichever role it gets, it must cost accuracy or a warning.
        path, _ = landscape()
        places = self.PLACES[:5] + [(43, 30)] + self.PLACES[6:]
        polygons = env.vector("Polygon", [square(*p) for p in places], "name:string", [[n] for n in self.NAMES])
        raster_share = [env.run("supervised", INPUT=path, TRAINING=polygons, FIELD="name", SHARE=s)[0]["OVERALL"]
                        for s in (30, 60)]
        self.assertLess(min(raster_share), 0.9)

    def test_maximum_likelihood_boundary(self):
        # Variance 1 around 0 and variance 9 around 4: x² = (x - 4)² / 9 + ln 9 gives x = 1.673.
        base = np.random.default_rng(0).normal(size=(500, 1))
        base = (base - base.mean()) / base.std(ddof=1)
        model, few = classify.fit([base, 4 + 3 * base])
        self.assertEqual(model(np.array([[1.64], [1.71]])).tolist(), [0, 1])
        self.assertFalse(few.any())
        # Nine pixels are too few for one band: with a common variance the boundary lies in the middle.
        small = base[:9] - base[:9].mean()
        model, few = classify.fit([small, 4 + small])
        self.assertEqual(model(np.array([[1.99], [2.01]])).tolist(), [0, 1])
        self.assertTrue(few.all())

    def test_accuracy_of_the_example_of_congalton(self):
        score = classify.accuracy([[65, 4, 22, 24], [6, 81, 5, 8], [0, 11, 85, 19], [4, 7, 3, 90]])
        self.assertAlmostEqual(score["overall"], 321 / 434)
        self.assertAlmostEqual(score["kappa"], 0.65, places=2)
        np.testing.assert_allclose(score["user"], [65 / 115, 81 / 100, 85 / 115, 90 / 104])
        np.testing.assert_allclose(score["producer"], [65 / 75, 81 / 103, 85 / 115, 90 / 141])


# ---- STAC. Shortened from real answers of both services.
def item(name, day="2024-09-24", cloud=9.2, assets=None):
    properties = {"datetime": f"{day}T02:58:23.701000Z", "platform": "sentinel-2b"}
    if cloud is not None:
        properties["eo:cloud_cover"] = cloud
    tiff = "image/tiff; application=geotiff; profile=cloud-optimized"
    return {"type": "Feature", "id": name, "collection": "sentinel-2-l2a", "properties": properties,
            "geometry": {"type": "Polygon", "coordinates": [[[113, -3], [114, -3], [114, -2], [113, -2], [113, -3]]]},
            "assets": assets or {
                "red": {"href": f"https://sentinel-cogs.s3.us-west-2.amazonaws.com/{name}/B04.tif", "type": tiff},
                "red-jp2": {"href": f"s3://sentinel-s2-l2a/{name}/B04.jp2", "type": "image/jp2"},
                "thumbnail": {"href": f"https://example.org/{name}.jpg", "type": "image/jpeg"}}}


class Stac(unittest.TestCase):
    def search(self, answers, **parameters):
        """Results, log and the (address, body) of every request, with a service that gives these answers in turn."""
        asked, queue = [], list(answers)

        def answer(url, body=None, **kwargs):
            asked.append((url, body))
            return queue.pop(0)
        with mock.patch.object(net, "post_json", answer), mock.patch.object(net, "get_json", answer):
            out, log = env.run("stacsearch", **{"EXTENT": "113.9,114,-2.3,-2.2 [EPSG:4326]", **parameters})
        return out, log, asked

    def test_two_pages_of_earth_search(self):
        more = {"rel": "next", "method": "POST", "href": "https://earth-search.aws.element84.com/v1/search",
                "merge": False, "body": {"collections": ["sentinel-2-l2a"], "next": "2024-09-19,S2A"}}
        out, log, asked = self.search([{"features": [item("A"), item("B", "2023-01-05", 55)], "links": [more]},
                                       {"features": [item("C")], "links": []}],
                                      START="2024-08-01", END="2024-09-30", CLOUD=40)
        self.assertEqual(asked, [("https://earth-search.aws.element84.com/v1/search", {
            "collections": ["sentinel-2-l2a"], "bbox": [113.9, -2.3, 114.0, -2.2], "limit": 100,
            "datetime": "2024-08-01T00:00:00Z/2024-09-30T23:59:59Z", "query": {"eo:cloud_cover": {"lte": 40}}}),
            (more["href"], more["body"])])
        rows = env.rows(out["OUTPUT"])
        self.assertEqual([(r["item_id"], r["date"], r["cloud_pct"]) for r in rows],
                         [("A", "2024-09-24", 9.2), ("C", "2024-09-24", 9.2)], log.text)  # B has too many clouds
        self.assertEqual(json.loads(rows[0]["assets"]),
                         {"red": "/vsicurl/https://sentinel-cogs.s3.us-west-2.amazonaws.com/A/B04.tif"})
        self.assertEqual(rows[0]["credit"], "Contains modified Copernicus Sentinel data 2024")
        self.assertAlmostEqual(next(out["OUTPUT"].getFeatures()).geometry().area(), 1)
        # The expression in the help text
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(out["OUTPUT"]))
        context.setFeature(next(out["OUTPUT"].getFeatures()))
        self.assertEqual(QgsExpression("from_json(\"assets\")['red']").evaluate(context),
                         json.loads(rows[0]["assets"])["red"])

    def test_limit_and_signed_links_of_the_planetary_computer(self):
        blob = {"map": {"href": "https://ai4edataeuwest.blob.core.windows.net/esa worldcover/N00.tif",
                        "type": "image/tiff"}}
        more = {"rel": "next", "method": "GET", "href": "https://planetarycomputer.microsoft.com/page2"}
        page = {"features": [item(name, "2021-01-01", None, blob) for name in "AB"], "links": [more]}
        out, log, asked = self.search([page, page], COLLECTION=4, SERVICE=1, LIMIT=3, START="2024-01-01")
        self.assertEqual(asked, [("https://planetarycomputer.microsoft.com/api/stac/v1/search", {
            "collections": ["esa-worldcover"], "bbox": [113.9, -2.3, 114.0, -2.2], "limit": 3}), (more["href"], None)])
        self.assertEqual(out["COUNT"], 3)
        self.assertIn("stopped at 3 images, there are more", log.text)
        row = env.rows(out["OUTPUT"])[0]
        self.assertEqual(json.loads(row["assets"])["map"], "/vsicurl?pc_url_signing=yes&url=https%3A%2F%2F"
                         "ai4edataeuwest.blob.core.windows.net%2Fesa%20worldcover%2FN00.tif")
        self.assertIn("(2021) processed by ESA", row["credit"])

    def test_another_service_and_collection(self):
        about = {"license": "CC-BY-4.0", "providers": [{"name": "Agency"}], "links": [
            {"rel": "license", "href": "https://example.org/licence"}]}
        links = {"b1": {"href": "s3://bucket/a.tif", "type": "image/tiff"}}
        out, log, asked = self.search([about, {"features": [item("A", assets=links)]}], URL="https://example.org/stac/",
                                      COLLECTION_ID="my maps", END="2024-12-31")
        self.assertEqual([url for url, _ in asked], ["https://example.org/stac/collections/my%20maps",
                                                     "https://example.org/stac/search"])
        self.assertEqual(asked[1][1]["datetime"], "../2024-12-31T23:59:59Z")
        self.assertNotIn("query", asked[1][1])
        row = env.rows(out["OUTPUT"])[0]
        self.assertEqual((row["licence"], row["credit"]), ("CC-BY-4.0 https://example.org/licence", "Agency"))
        self.assertEqual(json.loads(row["assets"]), {"b1": "/vsis3/bucket/a.tif"})
        self.assertIn("need an Amazon account", log.text)

    def test_nothing_found_and_wrong_answers(self):
        out, log, _ = self.search([{"features": [], "links": [{"rel": "next", "href": "https://example.org"}]}])
        self.assertEqual(out["COUNT"], 0)
        self.assertIn("No images found", log.text)
        with self.assertRaisesRegex(QgsProcessingException, "did not send a list of images.*bad bbox"):
            self.search([{"code": "BadRequest", "description": "bad bbox"}])
        with self.assertRaisesRegex(QgsProcessingException, "does not follow the STAC standard"):
            self.search([{"features": [{"id": "A"}]}])
        out, _, _ = self.search([{"features": [dict(item("A"), geometry=None)]}])  # the standard allows this
        self.assertFalse(next(out["OUTPUT"].getFeatures()).hasGeometry())
        with self.assertRaisesRegex(QgsProcessingException, "does not have ESA WorldCover"):
            self.search([], COLLECTION=4)

    def test_paging_with_merge(self):
        link = {"rel": "next", "method": "POST", "href": "https://example.org/s", "merge": True,
                "body": {"token": "t2"}}
        self.assertEqual(stac.next_page({"links": [link]}, {"limit": 5, "token": "t1"}),
                         ("https://example.org/s", {"limit": 5, "token": "t2"}))


if __name__ == "__main__":
    unittest.main()
