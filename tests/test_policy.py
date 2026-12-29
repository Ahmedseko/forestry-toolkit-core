"""The rules that protect the user's files and project from an AI client."""
import json
import os
import unittest
from pathlib import Path

import numpy

from tests import env
from qgis.core import QgsApplication, QgsExpression, QgsProject, QgsRasterLayer, qgsfunction

from forestry_toolkit.assist import policy
from forestry_toolkit.assist.policy import Refused


def algorithm(name):
    return QgsApplication.processingRegistry().algorithmById(name)


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = policy.output_dir()
        cls.secret = env.TMP / "secret"
        cls.secret.mkdir(exist_ok=True)
        (cls.secret / "a.csv").write_text("x")
        (cls.out / "mine.csv").write_text("x")

    def test_only_allowed_folders_are_readable(self):
        self.assertEqual(policy.readable(self.out / "mine.csv").name, "mine.csv")
        for path in (self.secret / "a.csv", self.out / ".." / ".." / ".." / ".." / "secret" / "a.csv",
                     str(self.out) + "x/mine.csv", "C:/Windows/win.ini", "/etc/passwd"):
            with self.subTest(str(path)), self.assertRaises(Refused):
                policy.readable(path)

    def test_a_folder_the_user_added_is_readable(self):
        policy.set_setting("folders", str(self.secret))
        try:
            self.assertEqual(policy.readable(self.secret / "a.csv").name, "a.csv")
        finally:
            policy.set_setting("folders", "")

    def test_strange_paths(self):
        for path in ("//server/share/a.tif", "\\\\server\\share\\a.tif", "\\\\?\\C:\\a.tif", "/vsicurl/http://x/a.tif",
                     "/vsizip/a.zip", "http://example.org/a.tif", "a.csv:hidden", "", "a\0.csv", "WFS:url=x"):
            with self.subTest(path):
                with self.assertRaises(Refused):
                    policy.readable(path)
                with self.assertRaises(Refused):
                    policy.writable(path)

    def test_links_cannot_lead_out(self):
        link = self.out / "link"
        try:
            os.symlink(self.secret, link, target_is_directory=True)
        except OSError:
            import subprocess  # Windows without the right to make symlinks: a junction needs none
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.secret)], check=True, capture_output=True)
        try:
            with self.assertRaises(Refused):
                policy.readable(link / "a.csv")
            with self.assertRaises(Refused):
                policy.writable("link/new.csv")
        finally:
            os.rmdir(link) if os.name == "nt" else os.unlink(link)
        self.assertTrue((self.secret / "a.csv").exists())

    def test_new_files_only_in_the_output_folder(self):
        self.assertEqual(policy.writable("result 1.gpkg").parent, self.out)
        self.assertEqual(policy.writable("sub/result.tif").parent, self.out / "sub")
        for name in ("mine.csv", "../x.csv", "x.exe", "x.py", "x.bat", "noext", "a&b.csv", "a;b.csv", "$(x).csv",
                     str(self.secret / "x.csv"), "x.csv.", "-x.csv", "NUL.csv", "aux/new.gpkg"):
            with self.subTest(name), self.assertRaises(Refused):
                policy.writable(name)


class Expressions(unittest.TestCase):
    def test_normal_expressions_pass(self):
        for text in ('"dbh" > 30', "$area / 10000", "round(pi() * (\"dbh\" / 200) ^ 2, 3)", "upper(\"name\")",
                     "sum(\"volume\", \"plot\")", "area(@geometry)", "CASE WHEN \"a\" IS NULL THEN 0 ELSE 1 END"):
            with self.subTest(text):
                policy.expression(text)

    def test_functions_that_reach_outside_are_refused(self):
        for text in ("env('PATH')", "eval('1')", "file_exists('C:/x')", "load_layer('C:/x.shp', 'ogr')",
                     "layer_property('a', 'source')", "@user_full_name", "@project_path", "var('project_path')",
                     "var('project' || '_path')", "with_variable('a', 1, @a)", "exif('C:/x.jpg')",
                     "coalesce(1, env('PATH'))", "1 +", "raster_value('dem', 1, @geometry)"):
            with self.subTest(text), self.assertRaises(Refused):
                policy.expression(text)

    def test_python_functions_are_refused(self):
        @qgsfunction(args="auto", group="Math", register=False)
        def ftk_evil(value, feature, parent):
            return value
        QgsExpression.registerFunction(ftk_evil)
        try:
            self.assertFalse(QgsExpression("ftk_evil(1)").hasParserError())
            with self.assertRaises(Refused):
                policy.expression("ftk_evil(1)")
        finally:
            QgsExpression.unregisterFunction("ftk_evil")

    def test_layer_filters_have_no_functions(self):
        self.assertEqual(policy.plain_filter('"plot" = \'A\' AND "dbh" >= 10'), '"plot" = \'A\' AND "dbh" >= 10')
        for text in ("upper(\"a\") = 'X'", "\"a\" = @value", "1; DROP TABLE trees"):
            with self.subTest(text), self.assertRaises(Refused):
                policy.plain_filter(text)


class Algorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.layer = env.vector("Polygon", ["POLYGON((0 0,10 0,10 10,0 10,0 0))"], "name:string", [["a"]], name="plots")
        QgsProject.instance().addMapLayer(cls.layer)

    @classmethod
    def tearDownClass(cls):
        QgsProject.instance().removeAllMapLayers()

    def test_code_sql_and_network_are_refused(self):
        for name in ("qgis:advancedpythonfieldcalculator", "gdal:rastercalculator", "gdal:executesql", "qgis:executesql",
                     "native:executesql", "native:postgisexecutesql", "native:spatialiteexecutesql",
                     "native:filedownloader", "native:fileuploader", "native:httprequest", "native:openurl",
                     "native:batchnominatimgeocoder", "native:truncatetable", "native:definecurrentprojection",
                     "native:setprojectvariable", "native:package", "gdal:assignprojection", "gdal:overviews",
                     "native:exportlayersinformation", "native:bookmarkstolayer", "native:loadlayer"):
            found = algorithm(name)
            if found is not None:
                with self.subTest(name):
                    self.assertTrue(policy.algorithm_problem(found))

    def test_a_distance_in_degrees_is_not_taken_for_metres(self):
        buffer = algorithm("native:buffer")
        degrees = env.vector("Point", ["POINT(117 -1)"], "n:integer", [[1]], crs="EPSG:4326", name="geographic")
        QgsProject.instance().addMapLayer(degrees)
        for given in ({"INPUT": "geographic", "DISTANCE": 10}, {"INPUT": "geographic"}):  # the default is 10 too
            with self.subTest(str(given)), self.assertRaisesRegex(Refused, "degrees.*reproject.*metric_crs"):
                policy.algorithm_parameters(buffer, given)
        policy.algorithm_parameters(buffer, {"INPUT": "geographic", "DISTANCE": 0.0001})
        policy.algorithm_parameters(buffer, {"INPUT": "plots", "DISTANCE": 10})

    def test_a_coordinate_system_must_cover_the_data(self):
        degrees = env.vector("Point", ["POINT(117 -0.9)"], "n:integer", [[1]], crs="EPSG:4326", name="kalimantan")
        QgsProject.instance().addMapLayer(degrees)
        reproject = algorithm("native:reprojectlayer")
        for code in ("EPSG:32750", "EPSG:32649", "EPSG:3857"):  # its zone, a neighbour, the whole world
            policy.algorithm_parameters(reproject, {"INPUT": "kalimantan", "TARGET_CRS": code})
        with self.assertRaisesRegex(Refused, "does not lie in the area.*metric_crs"):
            policy.algorithm_parameters(reproject, {"INPUT": "kalimantan", "TARGET_CRS": "EPSG:32748"})
        with self.assertRaisesRegex(Refused, "does not move"):
            policy.algorithm_parameters(algorithm("native:assignprojection"),
                                        {"INPUT": "kalimantan", "CRS": "EPSG:32750"})

    def test_distances_areas_and_slopes_of_data_in_degrees(self):
        degrees = env.vector("Polygon", ["POLYGON((117 -1,117.01 -1,117.01 -1.01,117 -1))"], "n:integer", [[1]],
                             crs="EPSG:4326", name="shapes")
        dem = QgsRasterLayer(env.raster(numpy.ones((5, 5)), px=0.001, origin=(117.0, -0.9), crs="EPSG:4326"), "dem")
        QgsProject.instance().addMapLayers([degrees, dem])
        for name, given, words in (
                ("gdal:buffervectors", {"INPUT": "shapes", "DISTANCE": 10}, "degrees"),
                ("native:deleteholes", {"INPUT": "shapes", "MIN_AREA": 100}, "square degrees"),
                ("native:slope", {"INPUT": "dem"}, "longitude and latitude"),
                ("gdal:slope", {"INPUT": "dem"}, "longitude and latitude")):
            with self.subTest(name), self.assertRaisesRegex(Refused, words):
                policy.algorithm_parameters(algorithm(name), given)

    def test_values_that_decide_volume_and_carbon_are_checked(self):
        trees = env.vector("Point", ["POINT(500000 9900000)"], "dbh_cm:double,dbh_mm:double,bole_m:double",
                           [[30, 300, 12]], name="measured")
        many = env.vector("Point", ["POINT(500000 9900000)"], "dbh_cm:double,bole_m:double", [[450, 1200]],
                          name="wrong_units")
        QgsProject.instance().addMapLayers([trees, many])
        volume, carbon = algorithm("forestry:treevolume"), algorithm("forestry:volumebiomass")
        policy.algorithm_parameters(volume, {"INPUT": "measured", "FORM": 0.6})
        for alg, given, words in (
                (volume, {"INPUT": "measured", "FORM": 0.95}, "FORM.*outside"),
                (volume, {"INPUT": "measured", "DBH": "dbh_mm"}, "millimetres"),
                (volume, {"INPUT": "wrong_units"}, "dbh_cm.*millimetres|bole_m.*metres"),
                (carbon, {"INPUT": "measured", "VOLUME": "bole_m", "FRACTION": 0.9}, "FRACTION.*outside"),
                (carbon, {"INPUT": "measured", "VOLUME": "bole_m", "DENSITY": 1.8}, "DENSITY.*outside")):
            with self.subTest(str(given)), self.assertRaisesRegex(Refused, words):
                policy.algorithm_parameters(alg, given)

    def test_only_reviewed_algorithms_pass(self):
        names = ["native:buffer", "gdal:warpreproject", "native:zonalstatisticsfb"]
        for name in names + ["forestry:" + name for name in policy._ALGORITHMS["forestry"]]:
            with self.subTest(name):
                self.assertEqual(policy.algorithm_problem(algorithm(name)), "")
        # Directory exports, side-effecting styles, project reports, folder scans and user-supplied models
        # require human operation. A new Processing tool must never silently become callable.
        for name in ("exportlayers", "layerstyle", "projectreport", "photoocr", "photofootprints",
                     "roadextraction", "treedetectiononnx"):
            with self.subTest(name):
                self.assertIn("reviewed", policy.algorithm_problem(algorithm("forestry:" + name)))
        for item in env.PROVIDER.algorithms():
            with self.subTest(item.id()):
                self.assertEqual(not policy.algorithm_problem(item), item.name() in policy._ALGORITHMS["forestry"])

    def test_nothing_on_the_list_takes_python_or_sql(self):
        # The list was reviewed by hand; this catches a later addition of an algorithm that runs code.
        for provider, names in json.loads(Path(policy.__file__).with_name("algorithms.json").read_text()).items():
            for name in names:
                self.assertNotRegex(name, "sql|python|download|upload|http|url|geocod|rastercalculator|truncate")

    def test_parameters_are_checked(self):
        buffer = algorithm("native:buffer")
        good = policy.algorithm_parameters(buffer, {"INPUT": "plots", "DISTANCE": 5, "OUTPUT": "buffer.gpkg"})
        self.assertEqual(good["INPUT"], self.layer)
        self.assertEqual(Path(good["OUTPUT"]).parent, policy.output_dir())
        self.assertEqual(policy.algorithm_parameters(buffer, {"INPUT": self.layer.id()})["OUTPUT"], "TEMPORARY_OUTPUT")
        named = {"INPUT": self.layer.id(), "OUTPUT": "memory:trees_volume"}  # models like to name a memory layer
        self.assertEqual(policy.algorithm_parameters(buffer, named)["OUTPUT"], "TEMPORARY_OUTPUT")
        with self.assertRaisesRegex(Refused, "leave OUTPUT out"):  # a name without a file type
            policy.algorithm_parameters(buffer, {"INPUT": "plots", "OUTPUT": "trees_volume"})
        for given in ({"INPUT": "C:/Windows/win.ini"}, {"INPUT": "postgres://host/db"}, {"INPUT": "plots", "NOPE": 1},
                      {"INPUT": "plots", "OUTPUT": "C:/x.gpkg"}, {"INPUT": "plots", "OUTPUT": "postgis:table"},
                      {"INPUT": "plots", "DISTANCE": {"type": "expression", "expression": "env('PATH')"}},
                      {"INPUT": "plots", "DISTANCE": "expression:2 + 3"}):
            with self.subTest(str(given)), self.assertRaises(Refused):
                policy.algorithm_parameters(buffer, given)

    def test_expressions_inside_parameters_are_checked(self):
        calculator = algorithm("native:fieldcalculator")
        given = {"INPUT": "plots", "FIELD_NAME": "x", "FORMULA": "$area"}
        policy.algorithm_parameters(calculator, given)
        with self.assertRaises(Refused):
            policy.algorithm_parameters(calculator, {**given, "FORMULA": "env('PATH')"})

    def test_gdal_command_lines_cannot_be_extended(self):
        QgsProject.instance().addMapLayer(self.layer)
        dissolve = algorithm("gdal:dissolve")
        policy.algorithm_parameters(dissolve, {"INPUT": "plots", "FIELD": "name"})
        for given in ({"OPTIONS": "--config GDAL_DRIVER_PATH C:/x"}, {"FIELD": 'name" & calc & "'}):
            with self.subTest(str(given)), self.assertRaises(Refused):
                policy.algorithm_parameters(dissolve, {"INPUT": "plots", **given})


class Tiers(unittest.TestCase):
    def setUp(self):
        policy.set_setting("read_only", None)
        self.addCleanup(policy.set_setting, "read_only", None)

    def test_defaults_and_read_only(self):
        self.assertEqual([policy.mode(t) for t in policy.READ_ONLY_BLOCKS], ["deny"] * len(policy.READ_ONLY_BLOCKS))
        policy.set_setting("read_only", False)
        self.assertEqual([policy.mode(t) for t in ("info", "data", "write", "edit", "delete")],
                         ["allow", "ask", "ask", "ask", "deny"])
        policy.set_setting("read_only", True)
        try:
            self.assertEqual([policy.mode(t) for t in ("info", "data", "write", "network", "edit", "delete")],
                             ["allow", "ask", "deny", "deny", "deny", "deny"])
        finally:
            policy.set_setting("read_only", False)

    def test_a_tampered_setting_cannot_skip_the_question(self):
        policy.set_setting("read_only", False)
        for tier in ("write", "network", "data"):
            policy.set_setting(f"tier_{tier}", "allow")
            self.addCleanup(policy.set_setting, f"tier_{tier}", None)
            self.assertEqual(policy.mode(tier), "ask")
        policy.set_setting("tier_edit", "allow")
        policy.set_setting("tier_delete", "allow")
        try:
            self.assertEqual((policy.mode("edit"), policy.mode("delete")), ("ask", "deny"))
        finally:
            policy.set_setting("tier_edit", "ask")
            policy.set_setting("tier_delete", "deny")


if __name__ == "__main__":
    unittest.main()
