"""Export of many layers, project report and ready-made styles."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from tests import env
from osgeo import gdal
from qgis.core import (Qgis, QgsPalettedRasterRenderer, QgsProcessingContext, QgsProcessingException, QgsProject,
                       QgsRasterLayer, QgsVectorLayer)
from qgis.gui import QgsGui, QgsHistoryProviderRegistry, QgsProcessingContextGenerator, QgsProcessingGui
from qgis.PyQt.QtGui import QColor

from forestry_toolkit.algorithms.automation import VECTORS, free_path


def folder():
    return Path(tempfile.mkdtemp(dir=env.TMP))


def in_project(*layers):
    QgsProject.instance().clear()
    for layer in layers:
        QgsProject.instance().addMapLayer(layer)
    return list(layers)


class Export(unittest.TestCase):
    def points(self, name="Pohon / plot: 1"):
        return env.vector("Point", ["POINT(500000 9900000)", "POINT(500100 9900050)"],
                          "fid:integer,species:string,diameter_at_breast:double", [[7, "meranti é", 31.5], [7, "", 12.25]],
                          name=name)

    def test_every_vector_format_can_be_read_again(self):
        for i, (title, driver, suffix, _) in enumerate(VECTORS):
            with self.subTest(title):
                out = folder()
                result, log = env.run("exportlayers", LAYERS=in_project(self.points()), VECTOR=i, FOLDER=str(out))
                self.assertEqual(result["COUNT"], 1)
                path = out / f"Pohon_plot_1.{suffix}"
                back = QgsVectorLayer(str(path), "back", "ogr")
                self.assertTrue(back.isValid())
                rows = sorted(env.rows(back), key=lambda r: -len(r["species"] or ""))  # FlatGeobuf sorts by place
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0]["species"], "meranti é")
                value = rows[0]["diameter_a" if driver == "ESRI Shapefile" else "diameter_at_breast"]
                self.assertEqual(float(value), 31.5)
                if driver == "CSV":
                    self.assertAlmostEqual(float(rows[1]["X"]), 500100)
                    continue
                self.assertEqual(back.crs().authid(), "EPSG:4326" if driver in ("GeoJSON", "KML") else env.UTM)
                point = min((f.geometry().asPoint() for f in back.getFeatures()), key=lambda p: p.x())
                if back.crs().isGeographic():
                    self.assertAlmostEqual(point.x(), 117, 5)  # central meridian of zone 50
                    self.assertAlmostEqual(point.y(), -0.9047, 3)
                else:
                    self.assertAlmostEqual(point.y(), 9900000, 3)
                if driver == "ESRI Shapefile":
                    self.assertIn("10 characters", log.text)

    def test_rasters_keep_their_values(self):
        rng = np.random.default_rng(1)
        height = QgsRasterLayer(env.raster(rng.random((700, 900)).astype(np.float32) * 30, 0.5, nodata=-9999), "chm")
        codes = QgsRasterLayer(env.raster(rng.choice([1, 7], (700, 900)).astype(np.uint8), 0.5), "classes")
        codes.setRenderer(QgsPalettedRasterRenderer(codes.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(1, QColor("red"), "a"),
            QgsPalettedRasterRenderer.Class(7, QColor("blue"), "b")]))
        out = folder()
        env.run("exportlayers", LAYERS=in_project(height, codes), FOLDER=str(out))
        for layer, name in ((height, "chm.tif"), (codes, "classes.tif")):
            written, source = gdal.Open(str(out / name)), gdal.Open(layer.source())
            self.assertEqual(written.GetMetadataItem("LAYOUT", "IMAGE_STRUCTURE"), "COG")
            self.assertGreater(written.GetRasterBand(1).GetOverviewCount(), 0)
            np.testing.assert_array_equal(written.ReadAsArray(), source.ReadAsArray())
            self.assertEqual(written.GetGeoTransform(), source.GetGeoTransform())
        written = gdal.Open(str(out / "classes.tif"))
        small = written.GetRasterBand(1).GetOverview(0).ReadAsArray()
        self.assertEqual(set(np.unique(small)), {1, 7}, "codes were mixed")

        env.run("exportlayers", LAYERS=[codes], RASTER=1, CRS="EPSG:4326", FOLDER=str(out))
        moved = gdal.Open(str(out / "classes_2.tif"))
        self.assertIn("4326", moved.GetProjection())
        self.assertLessEqual(set(np.unique(moved.ReadAsArray())), {0, 1, 7})

    def test_nothing_is_replaced_and_the_list_is_right(self):
        out = folder()
        layers = in_project(self.points("a"), self.points("a"), env.vector("None", [None], "n:integer", [[1]], name="t"))
        (out / "a.gpkg").write_text("mine")
        result, _ = env.run("exportlayers", LAYERS=layers, FOLDER=str(out))
        self.assertEqual(result["COUNT"], 3)
        self.assertEqual((out / "a.gpkg").read_text(), "mine")
        listed = json.loads((out / "layers.json").read_text(encoding="utf-8"))
        self.assertEqual([f["file"] for f in listed["files"]], ["a_2.gpkg", "a_3.gpkg", "t.gpkg"])
        for f in listed["files"]:
            self.assertEqual(f["sha256"], hashlib.sha256((out / f["file"]).read_bytes()).hexdigest())
            self.assertIn("<qgis", (out / f["file"]).with_suffix(".qml").read_text(encoding="utf-8"))
        self.assertEqual(listed["software"]["Forestry Toolkit"], "0.1.2")

    def test_file_names(self):
        out = folder()
        for name, expected in (("CON", "CON_.csv"), ("../../x", "x.csv"), ("  ", "layer.csv"),
                               ("a" * 200, "a" * 80 + ".csv"), ("Blok A.1", "Blok_A.1.csv"), ("com1", "com1_.csv")):
            self.assertEqual(free_path(out, name, "csv").name, expected)


class Documentation(unittest.TestCase):
    def test_report(self):
        broken = QgsVectorLayer("C:/nowhere/x.shp", "broken", "ogr")
        no_crs = env.vector("Polygon", ["POLYGON((0 0,1 0,1 1,0 0))"], name="<b>blok</b>", crs="")
        raster = QgsRasterLayer(env.raster(np.ones((10, 20), np.uint8)), "ortho")
        in_project(broken, no_crs, raster)
        QgsProject.instance().setTitle("Survey 2026")
        # Other tests run real Processing jobs in the shared disposable profile.
        history = QgsHistoryProviderRegistry(useMemoryDatabase=True)
        registry = patch.object(QgsGui, "historyProviderRegistry", return_value=history)
        registry.start()
        self.addCleanup(registry.stop)
        history.addEntry("processing", {
            "algorithm_id": "native:buffer", "parameters": {"inputs": {"DISTANCE": 5, "OUTPUT": "TEMPORARY_OUTPUT"}},
            "results": {"OUTPUT": "C:/x.gpkg"}, "log": "<p>Done &amp; dusted</p>"})
        history.addEntry("processing", {"python_command": "processing.run('old')"})
        result, log = env.run("projectreport", AUTHOR="Tester", NOTES="Line 1\nLine 2", CHECKSUMS=True)
        page = Path(result["OUTPUT"]).read_text(encoding="utf-8")
        data = json.loads(Path(result["JSON"]).read_text(encoding="utf-8"))
        for text in ("Survey 2026", "Tester", "Line 2", "&lt;b&gt;blok&lt;/b&gt;", "native:buffer", "DISTANCE = 5",
                     "20 x 10 pixels of 1, 1 bands", "cannot be opened", "No coordinate system", "Temporary layer"):
            self.assertIn(text, page)
        self.assertNotIn("<b>blok", page)
        self.assertEqual([s["parameters"]["inputs"]["DISTANCE"] for s in data["steps"]], [5])
        self.assertEqual(len([x for x in data["layers"] if "sha256" in x]), 1)
        self.assertIn("3 layers, 1 processing steps", log.text)
        result, _ = env.run("projectreport", DAYS=0)
        self.assertNotIn("native:buffer", Path(result["OUTPUT"]).read_text(encoding="utf-8"))


class Styles(unittest.TestCase):
    def setUp(self):
        self.trees = env.vector("Point", [f"POINT({i} {i})" for i in range(20)],
                                "species:string,crown_r_m:double", [["ab"[i % 2], 1 + i / 4] for i in range(20)])
        array = np.linspace(-0.5, 2, 10_000, dtype=np.float32).reshape(100, 100)
        array[0, 0] = 5000  # one wrong pixel
        self.raster = QgsRasterLayer(env.raster(array), "values")
        in_project(self.trees, self.raster)

    def apply(self, layer, style, **more):
        result, _ = env.run("layerstyle", LAYER=layer, STYLE=style, **more)
        self.assertEqual(result["LAYER"], layer.id())
        return layer.renderer()

    def test_vector_styles(self):
        self.assertEqual(self.apply(self.trees, 0, COLOR="#ff0000", LABEL="species").symbol().color().name(), "#ff0000")
        self.assertTrue(self.trees.labelsEnabled())
        circle = self.apply(self.trees, 1, FIELD="crown_r_m").symbol().symbolLayer(0)
        self.assertEqual(circle.dataDefinedProperties().property(circle.Property.PropertySize).expressionString(),
                         '2 * "crown_r_m"')
        self.assertEqual(len(self.apply(self.trees, 2, FIELD="species").categories()), 2)
        ranges = self.apply(self.trees, 3, FIELD="crown_r_m").ranges()
        self.assertEqual((len(ranges), ranges[0].lowerValue()), (5, 1))

    def test_raster_styles(self):
        def stops():
            function = self.raster.renderer().shader().rasterShaderFunction()
            return [(i.value, i.color.name()) for i in function.colorRampItemList()]
        self.apply(self.raster, 4)
        self.assertEqual((stops()[0][0], stops()[-1][0]), (-0.2, 1.0))
        self.apply(self.raster, 5)
        self.assertEqual(stops()[0][0], 0)
        self.apply(self.raster, 6)
        self.assertEqual(stops()[2], (0, "#f7f7f7"))
        self.assertAlmostEqual(stops()[0][0], -stops()[-1][0])

    def test_field_as_the_dialog_writes_it(self):
        circle = self.apply(self.trees, 1, FIELD='"crown_r_m"', LABEL="NULL").symbol().symbolLayer(0)
        self.assertEqual(circle.dataDefinedProperties().property(circle.Property.PropertySize).expressionString(),
                         '2 * "crown_r_m"')
        with self.assertRaisesRegex(QgsProcessingException, "no field named"):
            env.run("layerstyle", LAYER=self.trees, STYLE=1, FIELD='"crown_r_m" * 2')

    def test_dialog_survives_every_kind_of_layer(self):
        """A crash here ends the test run: QGIS's field widget does that when its parent layer is a raster."""
        for algorithm in env.PROVIDER.algorithms():
            for parameter in algorithm.parameterDefinitions():
                if parameter.type() in ("field", "band"):
                    parent = algorithm.parameterDefinition(parameter.parentLayerParameterName())
                    self.assertNotIn(parent and parent.type(), ("layer", "multilayer"), algorithm.name())
        context, project = QgsProcessingContext(), QgsProject.instance()
        context.setProject(project)

        class Generator(QgsProcessingContextGenerator):
            def processingContext(self):  # noqa: N802
                return context

        generator, algorithm = Generator(), env.PROVIDER.algorithm("layerstyle")
        modes = getattr(QgsProcessingGui, "WidgetType", None) or Qgis.ProcessingMode
        cases = ((), ("raster",), ("vector",), ("raster", "vector", "raster"), ("vector", "raster", "vector"))
        for names in cases:
            for mode in (modes.Standard, modes.Batch):
                with self.subTest(layers=names, mode=mode):
                    self.setUp()
                    layers = {"raster": self.raster.id(), "vector": self.trees.id()}
                    project.removeMapLayers([key for name, key in layers.items() if name not in names])
                    wrappers, widgets = [], []
                    for name in ("LAYER", "FIELD", "LABEL"):
                        wrapper = QgsGui.processingGuiRegistry().createParameterWidgetWrapper(
                            algorithm.parameterDefinition(name), mode)
                        wrapper.registerProcessingContextGenerator(generator)
                        widgets += [wrapper.createWrappedWidget(context), wrapper.createWrappedLabel()]
                        wrappers.append(wrapper)
                    for wrapper in wrappers:
                        wrapper.postInitialize(wrappers)
                    for name in names:  # the user picks one layer after another in the open dialog
                        wrappers[0].setParameterValue(layers[name], context)
                        wrappers[1].parameterValue()

    def test_wrong_choices_are_explained(self):
        for layer, style, more, words in (
                (self.trees, 4, {}, "is for rasters"), (self.raster, 0, {}, "is for points"),
                (self.trees, 2, {}, "needs a field"), (self.trees, 3, {"FIELD": "species"}, "does not hold numbers"),
                (self.trees, 0, {"COLOR": "zz"}, "not a colour")):
            with self.subTest(words), self.assertRaisesRegex(QgsProcessingException, words):
                env.run("layerstyle", LAYER=layer, STYLE=style, **more)


if __name__ == "__main__":
    unittest.main()
