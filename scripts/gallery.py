"""Run tools on synthetic data and draw the results for the README. Run with the QGIS Python."""
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsColorRampShader, QgsFillSymbol, QgsLineSymbol, QgsMapRendererParallelJob,
                       QgsMapSettings, QgsMarkerSymbol, QgsRasterLayer, QgsRasterShader, QgsSingleBandPseudoColorRenderer,
                       QgsSingleSymbolRenderer, QgsVectorLayer)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
app = QgsApplication([], False)
app.initQgis()
sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

from forestry_toolkit.algorithms.provider import ForestryProvider  # noqa: E402

Processing.initialize()
provider = ForestryProvider()
QgsApplication.processingRegistry().addProvider(provider)
work = Path(tempfile.mkdtemp(prefix="ftk_gallery_"))
SIZE, PIXEL, X, Y = 400, 0.5, 500000.0, 9900000.0


def raster(name, data):
    path = str(work / name)
    out = gdal.GetDriverByName("GTiff").Create(path, SIZE, SIZE, 1, gdal.GDT_Float32)
    out.SetGeoTransform((X, PIXEL, 0, Y + SIZE * PIXEL, 0, -PIXEL))
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(32750)
    out.SetProjection(crs.ExportToWkt())
    out.GetRasterBand(1).WriteArray(data.astype(np.float32))
    out = None
    return QgsRasterLayer(path, name)


def colours(layer, low, high, names):
    ramp = QgsColorRampShader(low, high)
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(low + (high - low) * i / (len(names) - 1), QColor(c))
                               for i, c in enumerate(names)])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader))
    return layer


def draw(layer, symbol, style):
    layer.setRenderer(QgsSingleSymbolRenderer(symbol.createSimple(style)))
    return layer


def picture(name, layers):
    settings = QgsMapSettings()
    settings.setLayers(layers)
    settings.setDestinationCrs(layers[-1].crs())
    settings.setExtent(layers[-1].extent())
    settings.setOutputSize(QSize(600, 600))
    job = QgsMapRendererParallelJob(settings)
    job.start()
    job.waitForFinished()
    assert job.renderedImage().save(str(ROOT / "docs" / "images" / f"result-{name}.png"))


def run(tool, **parameters):
    return processing.run(f"forestry:{tool}", parameters)


rows, cols = np.mgrid[0:SIZE, 0:SIZE]
rng = np.random.default_rng(7)
chm, planted = np.zeros((SIZE, SIZE)), 0
for r in range(18, SIZE - 10, 18):
    for c in range(18, SIZE - 10, 18):
        cr, cc = r + rng.integers(-2, 3), c + rng.integers(-2, 3)
        if (cr - 140) ** 2 + (cc - 260) ** 2 < 55 ** 2:
            continue  # an opening in the stand
        height, radius = rng.uniform(9, 18), rng.uniform(13, 15)
        chm = np.maximum(chm, height * (1 - ((rows - cr) ** 2 + (cols - cc) ** 2) / radius ** 2 * 0.8).clip(0)
                         * ((rows - cr) ** 2 + (cols - cc) ** 2 < radius ** 2))
        planted += 1
canopy = raster("chm.tif", chm)
green = ["#2b2018", "#4d7c32", "#d9ef8b"]

trees = run("treedetectionchm", INPUT=canopy, OUTPUT="TEMPORARY_OUTPUT")["OUTPUT"]
picture("trees", [draw(trees, QgsMarkerSymbol, {"color": "#ff3b30", "size": "1.8", "outline_color": "white"}),
                  colours(canopy, 0, 18, green)])
gaps = run("canopygaps", INPUT=canopy, MINIMUM=100.0, OUTPUT="TEMPORARY_OUTPUT")["OUTPUT"]
picture("gaps", [draw(gaps, QgsFillSymbol, {"color": "255,193,7,110", "outline_color": "#ffc107",
                                             "outline_width": "0.8"}), colours(canopy, 0, 18, green)])

valley = np.abs(cols - SIZE / 2 - 40 * np.sin(rows / 60)) * 0.12
side = np.abs((rows + 0.8 * np.abs(cols - SIZE / 2)) % 130 - 65) * -0.05
dem = raster("dem.tif", 100 + valley + side + (SIZE - rows) * 0.03)
water = run("watershed", INPUT=dem, MIN_AREA=0.2, STREAMS="TEMPORARY_OUTPUT", CATCHMENTS="TEMPORARY_OUTPUT",
            ACCUMULATION="TEMPORARY_OUTPUT", FILLED="TEMPORARY_OUTPUT")
picture("streams", [draw(water["STREAMS"], QgsLineSymbol, {"color": "#0b63ce", "width": "1.0"}),
                    colours(dem, 98, 135, ["#1a6b3c", "#e8dc8a", "#9c6b3f"])])
print("trees planted", planted, "detected", trees.featureCount())
print("gaps", gaps.featureCount(), "stream lines", water["STREAMS"].featureCount())
