"""Coordinate text and UTM zones."""
import unittest

from tests import env
from forestry_toolkit.core.coords import format_dms, parse_angle, utm_epsg


class Angles(unittest.TestCase):
    def test_notations(self):
        south = -(1 + 14 / 60 + 4.2 / 3600)
        for text, value, axis in (
                ("-1.2345", -1.2345, None), ("116,5", 116.5, None),
                ("1°14'4.2\"S", south, "lat"), ("S 1 14 4.2", south, "lat"),
                ("1° 14' 4,2\" LS", south, "lat"), ("LS 1°14'4.2\"", south, "lat"), ("1 14 4.2 ls", south, "lat"),
                ("116°30' BT", 116.5, "lon"), ("116.5 BT", 116.5, "lon"), ("5°30' LU", 5.5, "lat"), ("10 BB", -10, "lon"),
                ("116.5 T", 116.5, "lon"), ("10 B", -10, "lon"), ("-0 30 0", -0.5, None)):
            with self.subTest(text):
                found, which = parse_angle(text)
                self.assertAlmostEqual(found, value, 9)
                self.assertEqual(which, axis)

    def test_nonsense_is_refused(self):
        for text in ("", "abc", "1 75 0 S", "12 X", "1 2 3 4"):
            with self.subTest(text), self.assertRaises(ValueError):
                parse_angle(text)

    def test_there_and_back(self):
        for value, axis in ((-1.234567, "lat"), (116.999999, "lon"), (-0.00001, "lat"), (59.99999999, "lat")):
            self.assertAlmostEqual(parse_angle(format_dms(value, axis))[0], value, 5)

    def test_zones(self):
        for lon, lat, code in ((117, -1, 32750), (106.8, -6.2, 32748), (5, 60, 32632), (10, 78, 32633), (180, 1, 32660)):
            self.assertEqual(utm_epsg(lon, lat), code)
        self.assertRaises(ValueError, utm_epsg, 0, 89)


class EmptyLayer(unittest.TestCase):
    def test_message(self):
        from qgis.core import QgsProcessingContext
        from forestry_toolkit.algorithms.base import metric_crs
        layer = env.vector("Point", [], crs="EPSG:4326")
        with self.assertRaisesRegex(ValueError, "empty"):
            metric_crs(layer.crs(), layer.extent(), QgsProcessingContext())


if __name__ == "__main__":
    unittest.main()
