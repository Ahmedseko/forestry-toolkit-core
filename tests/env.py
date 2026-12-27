"""
Test bed: a QGIS application with its own throw-away profile, plus synthetic data.

Import this module before anything else from qgis. The user's real QGIS profile is never opened.
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="forestry_toolkit_test_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(TMP / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(TMP)
os.environ.pop("QGIS_AUTH_DB_URI", None)
os.environ.pop("QGIS_AUTH_PASSWORD_FILE", None)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from osgeo import gdal, osr  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,  # noqa: E402
                       QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsVectorLayer)

gdal.DontUseExceptions()
APP = QgsApplication([], True)
APP.initQgis()
if TMP.resolve() not in Path(APP.qgisSettingsDirPath()).resolve().parents:
    raise RuntimeError("Refusing to test against a real QGIS profile")
auth = APP.authManager()
if TMP.resolve() not in Path(APP.qgisAuthDatabaseFilePath()).resolve().parents:
    raise RuntimeError("Refusing to test against an external authentication database")
auth.setPasswordHelperEnabled(False)
if not auth.setMasterPassword("only for this test", True):
    raise RuntimeError("Cannot initialize the isolated authentication database")
sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from forestry_toolkit.algorithms.provider import ForestryProvider  # noqa: E402

PROVIDER = ForestryProvider()
QgsApplication.processingRegistry().addProvider(PROVIDER)
UTM = "EPSG:32750"


@atexit.register
def _clean():
    shutil.rmtree(TMP, ignore_errors=True)


class Log(QgsProcessingFeedback):
    """Keeps what an algorithm said, so a test can check it."""

    def __init__(self):
        super().__init__(False)
        self.lines = []

    def pushInfo(self, text):  # noqa: N802
        self.lines.append(text)

    def pushWarning(self, text):  # noqa: N802
        self.lines.append(text)

    @property
    def text(self):
        return "\n".join(self.lines)


def run(name, **parameters):
    """Run forestry:<name>. Unnamed outputs go to temporary files or memory layers. Returns (results, log)."""
    import processing
    alg = QgsApplication.processingRegistry().algorithmById(f"forestry:{name}")
    if alg is None:
        raise AssertionError(f"forestry:{name} is not registered; missing modules: {PROVIDER.missing}")
    for output in alg.destinationParameterDefinitions():
        parameters.setdefault(output.name(), "TEMPORARY_OUTPUT")
    log, context = Log(), QgsProcessingContext()
    context.setProject(QgsProject.instance())
    context.setTransformContext(QgsProject.instance().transformContext())
    return processing.run(alg, parameters, feedback=log, context=context), log


def rows(layer):
    """Attributes of every feature as dictionaries."""
    names = [f.name() for f in layer.fields()]
    return [dict(zip(names, f.attributes())) for f in layer.getFeatures()]


def vector(kind, geometries, fields="", values=None, crs=UTM, name="layer"):
    """Memory layer. kind: Point, LineString, Polygon or None; fields: "a:double,b:string"; geometries: WKT."""
    uri = f"{kind}?crs={crs}" + "".join(f"&field={f}" for f in fields.split(",") if f)
    layer = QgsVectorLayer(uri, name, "memory")
    features = []
    for i, wkt in enumerate(geometries):
        feature = QgsFeature(layer.fields())
        if wkt:
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
        if values:
            feature.setAttributes(list(values[i]))
        features.append(feature)
    ok, _ = layer.dataProvider().addFeatures(features)
    assert ok, "test layer could not be filled"
    layer.updateExtents()
    return layer


def raster(array, px=1.0, origin=(500000.0, 9900000.0), crs=UTM, nodata=None, name=None):
    """Write an array (rows, cols) or (bands, rows, cols) as a GeoTIFF; origin is the top left corner. Returns its path."""
    array = np.atleast_3d(array) if array.ndim == 3 else array[None]
    path = str(TMP / (name or f"r{len(list(TMP.glob('*.tif')))}.tif"))
    kinds = {"uint8": gdal.GDT_Byte, "uint16": gdal.GDT_UInt16, "int16": gdal.GDT_Int16, "int32": gdal.GDT_Int32,
             "float32": gdal.GDT_Float32, "float64": gdal.GDT_Float64}
    ds = gdal.GetDriverByName("GTiff").Create(path, array.shape[2], array.shape[1], array.shape[0],
                                              kinds[array.dtype.name])
    ds.SetGeoTransform((origin[0], px, 0, origin[1], 0, -px))
    srs = osr.SpatialReference()
    srs.SetFromUserInput(crs)
    ds.SetProjection(srs.ExportToWkt())
    for i, band in enumerate(array):
        ds.GetRasterBand(i + 1).WriteArray(band)
        if nodata is not None:
            ds.GetRasterBand(i + 1).SetNoDataValue(nodata)
    ds.FlushCache()
    return path


def orthophoto(positions, diameter, size=(60.0, 60.0), px=0.1, seed=1, origin=(500000.0, 9900000.0), **kwargs):
    """
    Synthetic RGB orthophoto of round green crowns on bare soil.

    positions are metres from the left and from the top. Returns (path, map coordinates of the crowns).
    """
    rng = np.random.default_rng(seed)
    h, w = int(size[1] / px), int(size[0] / px)
    yy, xx = np.mgrid[0:h, 0:w]
    image = np.empty((3, h, w), np.float32)
    image[0], image[1], image[2] = 150, 120, 95
    for x, y in positions:
        dome = 1 - (((xx + 0.5) * px - x) ** 2 + ((yy + 0.5) * px - y) ** 2) / (diameter / 2) ** 2
        crown = dome > 0
        for band, (low, gain) in enumerate(((20, 60), (60, 110), (15, 40))):
            image[band][crown] = low + gain * dome[crown]
    image = np.clip(image + rng.normal(0, 5, image.shape), 1, 239).astype(np.uint8)
    path = raster(image, px, origin, **kwargs)
    return path, [(origin[0] + x, origin[1] - y) for x, y in positions]


def crs(code=UTM):
    return QgsCoordinateReferenceSystem(code)
