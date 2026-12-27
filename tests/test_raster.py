"""Raster access: other grids, missing data, tiles."""
import unittest

import numpy as np

from tests import env
from osgeo import gdal

from forestry_toolkit.core.raster import Raster


class Aligned(unittest.TestCase):
    """The part that the other raster does not cover must be masked, however that raster marks its missing data."""

    def setUp(self):
        self.big = Raster(env.raster(np.full((60, 80), 5, np.float32), 1.0))

    def check(self, path, inside, resample="near"):
        other = self.big.aligned(path, resample)
        self.assertTrue(self.big.same_grid(other))
        mask = other.mask()
        expected = np.zeros((60, 80), bool)
        expected[inside] = True
        np.testing.assert_array_equal(mask, expected)
        self.assertEqual(set(np.unique(other.read()[0][mask])), {7})

    def test_without_nodata(self):
        for kind in (np.uint8, np.float32):
            self.check(env.raster(np.full((20, 30), 7, kind), 1.0, origin=(500010.0, 9899990.0)), np.s_[10:30, 10:40])
        self.check(env.raster(np.full((2, 20, 30), 7, np.uint8), 1.0), np.s_[:20, :30])

    def test_finer_and_coarser(self):
        self.check(env.raster(np.full((80, 120), 7, np.uint8), 0.25), np.s_[:20, :30], "average")
        self.check(env.raster(np.full((5, 10), 7, np.float32), 4.0), np.s_[:20, :40], "bilinear")

    def test_with_nodata(self):
        array = np.full((20, 30), 7, np.float32)
        array[:5] = -9999
        self.check(env.raster(array, 1.0, nodata=-9999), np.s_[5:20, :30])

    def test_with_alpha_and_with_mask(self):
        path = env.raster(np.full((2, 20, 30), 7, np.uint8), 1.0)
        ds = gdal.Open(path, gdal.GA_Update)
        alpha = np.full((20, 30), 255, np.uint8)
        alpha[:, :10] = 0
        ds.GetRasterBand(2).WriteArray(alpha)
        ds.GetRasterBand(2).SetColorInterpretation(gdal.GCI_AlphaBand)
        del ds
        self.check(path, np.s_[:20, 10:30])
        path = env.raster(np.full((20, 30), 7, np.uint8), 1.0)
        ds = gdal.Open(path, gdal.GA_Update)
        ds.CreateMaskBand(gdal.GMF_PER_DATASET)
        ds.GetRasterBand(1).GetMaskBand().WriteArray(alpha)
        del ds
        self.check(path, np.s_[:20, 10:30])


class Tiles(unittest.TestCase):
    def test_tiles_cover_once(self):
        raster, seen = Raster(env.raster(np.zeros((53, 71), np.uint8))), np.zeros((53, 71), int)
        for t in raster.tiles(20, 4):
            seen[t.y:t.y + t.h, t.x:t.x + t.w] += 1
            self.assertTrue(t.rx <= t.x and t.ry <= t.y and t.rx + t.rw <= 71 and t.ry + t.rh <= 53)
        self.assertTrue((seen == 1).all())


if __name__ == "__main__":
    unittest.main()
