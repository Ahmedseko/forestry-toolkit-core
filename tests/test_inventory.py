"""Forest inventory tools against answers computed by hand."""
import math
import unittest

from tests import env
from osgeo import ogr
from qgis.core import (QgsApplication, QgsGeometry, QgsProcessingContext, QgsProcessingException, QgsProject,
                       QgsVectorLayer)
from scipy.stats import t as student

from forestry_toolkit import i18n
from forestry_toolkit.algorithms import inventory
from forestry_toolkit.algorithms.base import number
from forestry_toolkit.core import forestry

E, N = 500000, 9900000


def box(x, y, width, height):
    return f"POLYGON(({x} {y},{x + width} {y},{x + width} {y + height},{x} {y + height},{x} {y}))"


def table(fields, values):
    return env.vector("None", [None] * len(values), fields, values)


def cancelled(name, **parameters):
    """Result of a run that the user has cancelled at once."""
    feedback, context = env.Log(), QgsProcessingContext()
    feedback.cancel()
    context.setProject(QgsProject.instance())
    algorithm = QgsApplication.processingRegistry().algorithmById(f"forestry:{name}").create()
    for output in algorithm.destinationParameterDefinitions():
        parameters.setdefault(output.name(), "TEMPORARY_OUTPUT")
    return algorithm.run(parameters, context, feedback)


class Volume(unittest.TestCase):
    def test_form_factor(self):
        trees = table("dbh_cm:string,bole_m:double,volume_m3:double",
                      [["50", 20, 9.9], ["50,0", 20, None], [None, 20, 1], ["50", None, 1], ["0", 20, 1]])
        out, log = env.run("treevolume", INPUT=trees)
        rows = env.rows(out["OUTPUT"])
        self.assertAlmostEqual(rows[0]["ba_m2"], 0.196350, places=6)  # pi / 16
        self.assertAlmostEqual(rows[0]["vol_est_m3"], 2.7489, places=4)
        self.assertEqual(rows[0]["volume_m3"], 9.9, "a measured volume stays as it is")
        self.assertEqual(rows[1]["vol_est_m3"], rows[0]["vol_est_m3"])
        self.assertEqual([r["vol_est_m3"] for r in rows[2:]], [None] * 3)
        self.assertEqual([r["vol_method"] for r in rows], ["form factor 0.7"] * 2 + [None] * 3)
        self.assertAlmostEqual(rows[3]["ba_m2"], 0.196350, places=6)
        self.assertEqual(out["MISSING_COUNT"], 3)
        self.assertIn("3 trees have no volume", log.text)

    def test_local_equation(self):
        trees = table("d:double,h:double", [[50, 20]])
        out, _ = env.run("treevolume", INPUT=trees, DBH="d", HEIGHT="h", METHOD=1, A=0.0001, B=2, C=1)
        self.assertAlmostEqual(out["VOLUME_M3"], 5.0)
        out, _ = env.run("treevolume", INPUT=trees, DBH="d", METHOD=1, A=0.0002, B=2.5, C=0)
        self.assertAlmostEqual(out["VOLUME_M3"], 0.0002 * 50 ** 2.5)
        for wrong, words in (({"METHOD": 1, "HEIGHT": "h"}, "coefficient a"), ({}, "Choose the height field"),
                             ({"DBH": "x"}, "no field 'x'")):
            with self.assertRaisesRegex(QgsProcessingException, words):
                env.run("treevolume", **{"INPUT": trees, "DBH": "d", **wrong})

    def test_running_it_twice_replaces_the_estimate(self):
        trees = env.vector("Point", [f"POINT({E} {N})"], "dbh_cm:double,bole_m:double", [[50, 20]])
        first, _ = env.run("treevolume", INPUT=trees)
        second, _ = env.run("treevolume", INPUT=first["OUTPUT"], FORM=0.5)
        self.assertEqual([f.name() for f in second["OUTPUT"].fields()],
                         ["dbh_cm", "bole_m", "ba_m2", "vol_est_m3", "vol_method"])
        self.assertAlmostEqual(env.rows(second["OUTPUT"])[0]["vol_est_m3"], 1.9635, places=4)
        self.assertEqual(next(second["OUTPUT"].getFeatures()).geometry().asWkt(), f"Point ({E} {N})")

    def test_logs(self):
        logs = table("l:double,a:double,m:double,b:double", [[4, 40, 36, 30], [4, 40, None, 30]])
        expected = [0.392699, 0.407150, 0.402333, 0.384845]  # pi/40000 x (1250, 1296, 1280.67, 1225) x 4
        for formula, volume in enumerate(expected):
            out, _ = env.run("logvolume", INPUT=logs, FORMULA=formula, LENGTH="l", D1="a", DM="m", D2="b")
            rows = env.rows(out["OUTPUT"])
            self.assertAlmostEqual(rows[0]["log_vol_m3"], volume, places=4)
            self.assertEqual(number(rows[1]["log_vol_m3"]) is None, formula in (1, 2), "the middle is missing")
        with self.assertRaises(QgsProcessingException):
            env.run("logvolume", INPUT=logs, FORMULA=1, LENGTH="l", D1="a")

    def test_empty_layer(self):
        self.assertEqual(env.run("treevolume", INPUT=table("dbh_cm:double,bole_m:double", []))[0]["VOLUME_M3"], 0)


PLOTS = [  # plot, dbh, height, volume, species; three plots of 0.1 ha
    ["1", 20, 10, 0.2, "Shorea"], ["1", 30, 20, 1.0, "Shorea"], ["2", 40, 30, 2.6, "Ulin"],
    ["3", 10, 5, 0.02, "Ulin"], ["3", 20, 10, 0.2, "Ulin"], ["3", 20, 10, 0.2, None]]
FIELDS = "plot:string,dbh_cm:double,height_m:double,vol_est_m3:double,species:string"


class StandTable(unittest.TestCase):
    def test_three_plots(self):
        out, log = env.run("standtable", INPUT=table(FIELDS, PLOTS), PLOT_AREA=1000)
        # 20, 10 and 30 trees per ha: mean 20, standard deviation 10, standard error 10 / sqrt(3), t(2) = 4.302653
        self.assertAlmostEqual(out["TREES_HA"], 20)
        self.assertAlmostEqual(out["TREES_ERROR"], 100 * 4.302653 * 10 / math.sqrt(3) / 20, places=3)
        # sum of d² = 400 + 900 + 1600 + 100 + 400 + 400 = 3800 cm²; per 0.3 ha
        self.assertAlmostEqual(out["BA_HA"], math.pi / 40000 * 3800 / 0.3)
        self.assertAlmostEqual(out["DQ_CM"], math.sqrt(3800 / 6))
        self.assertAlmostEqual(out["VOLUME_HA"], 4.22 / 0.3)
        self.assertAlmostEqual(out["HEIGHT_M"], 85 / 6)
        # (400 x 10 + 900 x 20 + 1600 x 30 + 100 x 5 + 400 x 10 + 400 x 10) / 3800
        self.assertAlmostEqual(out["LOREY_M"], 78500 / 3800)
        plots = env.rows(out["PLOTS"])
        self.assertEqual([(r["plot"], r["trees"], r["trees_ha"]) for r in plots],
                         [("1", 2, 20), ("2", 1, 10), ("3", 3, 30)])
        self.assertAlmostEqual(plots[1]["dq_cm"], 40)
        species = {r["species"]: r for r in env.rows(out["SPECIES_TABLE"])}
        self.assertEqual(list(species), ["Ulin", "Shorea", "(no name)"], "largest basal area first")
        self.assertAlmostEqual(species["Shorea"]["trees_ha"], 2 / 0.3, places=2)
        self.assertAlmostEqual(species["Shorea"]["ba_pct"], 100 * 1300 / 3800, places=2)
        self.assertAlmostEqual(sum(r["vol_pct"] for r in species.values()), 100, delta=0.02)
        classes = env.rows(out["DIAMETER_TABLE"])
        self.assertEqual([(r["class_cm"], r["trees"]) for r in classes],
                         [("10-20", 1), ("20-30", 3), ("30-40", 1), ("40-50", 1)])
        self.assertIn("sampling error 124.2 %", log.text)
        with open(out["REPORT"], encoding="utf-8") as f:
            html = f.read()
        for part in ("124.21", "4.84", "44.84", "25.17", "20.66", "Ulin"):
            self.assertIn(part, html)

    def test_a_plot_without_trees_counts(self):
        out, log = env.run("standtable", INPUT=table(FIELDS, PLOTS + [["4", None, None, None, None]]), PLOT_AREA=1000)
        self.assertAlmostEqual(out["TREES_HA"], 15)
        self.assertEqual(env.rows(out["PLOTS"])[3]["trees"], 0)
        self.assertIn("1 rows have no DBH", log.text)

    def test_one_plot_has_no_error(self):
        out, log = env.run("standtable", INPUT=table(FIELDS, PLOTS[:2]), PLOT_AREA=1000)
        self.assertEqual((out["TREES_HA"], out["TREES_ERROR"]), (20, None))
        self.assertIn("no sampling error", log.text)
        with open(out["REPORT"], encoding="utf-8") as f:
            self.assertIn("no error or confidence interval", f.read())

    def test_no_trees_at_all(self):
        out, _ = env.run("standtable", INPUT=table(FIELDS, [["1", None, None, None, None], ["2"] + [None] * 4]),
                         PLOT_AREA=1000)
        self.assertEqual((out["TREES_HA"], out["DQ_CM"], out["TREES_ERROR"]), (0, None, None))
        with self.assertRaises(QgsProcessingException):
            env.run("standtable", INPUT=table(FIELDS, []), PLOT_AREA=1000)

    def test_plots_of_different_size(self):
        whole, _ = forestry.estimate([10, 60], [0.1, 0.3], ["", ""])
        self.assertAlmostEqual(whole.mean, 70 / 0.4)
        self.assertAlmostEqual(whole.sd, math.sqrt(2 * 7.5 ** 2) / 0.2)  # 10 - 17.5 and 60 - 52.5
        self.assertAlmostEqual(whole.se, whole.sd / math.sqrt(2))
        self.assertEqual(whole.low, 0, "a density cannot be negative")

    def test_strata_are_weighted_by_area(self):
        # 0.1 ha plots. A (60 ha): 100, 120, 140 per ha; B (40 ha): 200, 240 per ha
        whole, parts = forestry.estimate([10, 12, 14, 20, 24], [0.1] * 5, list("AAABB"), {"A": 60, "B": 40})
        self.assertAlmostEqual(whole.mean, 0.6 * 120 + 0.4 * 220)
        self.assertAlmostEqual(parts["A"].sd, 20)
        a, b = 0.36 * 400 / 3 * 0.995, 0.16 * 800 / 2 * 0.995
        self.assertAlmostEqual(whole.se, math.sqrt(a + b))
        df = (a + b) ** 2 / (a ** 2 / 2 + b ** 2)
        self.assertAlmostEqual(whole.high - whole.mean, student.ppf(0.975, df) * math.sqrt(a + b), places=6)
        with self.assertRaisesRegex(ValueError, "more than"):
            forestry.estimate([1, 1], [1, 1], ["", ""], {"": 1.5})

    def test_strata_and_totals_from_polygons(self):
        area = env.vector("Polygon", [box(E, N, 600, 1000), box(E + 600, N, 400, 1000), box(E + 2000, N, 10, 10)],
                          "type:string", [["A"], ["B"], ["C"]])
        counts = ("1", "A", 10), ("2", "A", 12), ("3", "A", 14), ("1", "B", 20), ("2", "B", 24)
        trees = table("plot:string,type:string,dbh_cm:double", [[p, s, 20] for p, s, n in counts for _ in range(n)])
        given = {"INPUT": trees, "PLOT_AREA": 1000, "AREA": area, "STRATUM": "type"}
        out, log = env.run("standtable", **given, AREA_STRATUM="type")
        self.assertAlmostEqual(out["TREES_HA"], 160, delta=0.01)
        self.assertEqual(out["PLOT_COUNT"], 5, "plot 1 of A is not plot 1 of B")
        self.assertIn("No plots in stratum C", log.text)
        with self.assertRaisesRegex(QgsProcessingException, "stratum field of the polygons"):
            env.run("standtable", **given)
        trees = table("plot:string,type:string,dbh_cm:double", [["1", "a", 20]])
        with self.assertRaisesRegex(QgsProcessingException, "have no polygon: a"):
            env.run("standtable", **{**given, "INPUT": trees}, AREA_STRATUM="type")

    def test_complete_inventory_in_degrees(self):
        # 0.001 x 0.001 degrees at the equator is 111.319 x 110.574 m
        area = env.vector("Polygon", [box(116.8, 0, 0.001, 0.001)], crs="EPSG:4326")
        points = ["POINT(116.8002 0.0002)", "POINT(116.8005 0.0005)", "POINT(116.8015 0.0005)", None]
        trees = env.vector("Point", points, "dbh_cm:double,plot:string", [[20, None]] * 4, crs="EPSG:4326")
        out, log = env.run("standtable", INPUT=trees, AREA=area)
        self.assertAlmostEqual(out["TREES_HA"], 2 / 1.230907, places=3)
        self.assertEqual((out["TREES_ERROR"], out["PLOT_COUNT"]), (None, 0))
        self.assertIn("2 rows are left out: outside", log.text)
        with open(out["REPORT"], encoding="utf-8") as f:
            self.assertIn("no sampling error", f.read())

    def test_wrong_input_is_explained(self):
        trees = table("plot:string,dbh_cm:double,size:double", [["1", 20, 100], ["1", 5, 25]])
        with self.assertRaisesRegex(QgsProcessingException, "more than one area"):
            env.run("standtable", INPUT=trees, PLOT_AREA_FIELD="size")
        with self.assertRaisesRegex(QgsProcessingException, "Give the area of the plots"):
            env.run("standtable", INPUT=trees)
        trees = env.vector("Point", [f"POINT({E} {N})", f"POINT({E + 900} {N})"], "plot:string,dbh_cm:double",
                           [["1", 20], ["1", 30]])
        with self.assertRaisesRegex(QgsProcessingException, "trees of plot 1 stand up to 900 m apart"):
            env.run("standtable", INPUT=trees, PLOT_AREA=1000)

    def test_missing_volume_is_reported(self):
        out, log = env.run("standtable", INPUT=table(FIELDS, [["1", 20, 10, None, "a"], ["1", 5, None, 1, "a"]]),
                           PLOT_AREA=1000)
        self.assertIn("1 trees have no volume", log.text)
        self.assertEqual(env.rows(out["DIAMETER_TABLE"])[0]["class_cm"], "0-10", "small trees get their own class")

    def test_no_plot_field(self):
        out, log = env.run("standtable", INPUT=table("dbh_cm:double", [[20], [30]]), PLOT_AREA=1000)
        self.assertEqual((out["PLOT_COUNT"], out["TREES_HA"]), (1, 20))
        self.assertIn("all trees together count as one plot", log.text)

    def test_a_typing_mistake_in_dbh_does_not_fill_the_memory(self):
        with self.assertRaisesRegex(QgsProcessingException, "largest DBH is 1e.09 cm"):
            env.run("standtable", INPUT=table("dbh_cm:double", [[20], [1e9]]), PLOT_AREA=1000)


class Sampling(unittest.TestCase):
    AREA = [box(E, N, 1000, 1000)]

    def place(self, area=None, **parameters):
        layer = area or env.vector("Polygon", self.AREA)
        out, log = env.run("sampleplots", INPUT=layer, **parameters)
        return out, [f.geometry() for f in out["PLOTS"].getFeatures()], log

    def test_systematic(self):
        out, plots, log = self.place(COUNT=25)
        self.assertEqual(len(plots), 25, log.text)
        self.assertAlmostEqual(out["SPACING_M"], 200, delta=20)
        whole = QgsGeometry.fromWkt(self.AREA[0])
        self.assertTrue(all(whole.contains(p) for p in plots))
        self.assertAlmostEqual(plots[0].area(), 500, places=3)
        rows = env.rows(out["CENTRES"])
        self.assertEqual([r["plot"] for r in rows[:2]], ["P001", "P002"])
        again, _, _ = self.place(COUNT=25)
        other, _, _ = self.place(COUNT=25, SEED=2)
        wkt = [[f.geometry().asWkt() for f in o["CENTRES"].getFeatures()] for o in (out, again, other)]
        self.assertEqual(wkt[0], wkt[1])
        self.assertNotEqual(wkt[0], wkt[2])

    def test_intensity_and_rectangles(self):
        out, plots, _ = self.place(INTENSITY=2, DESIGN=1, SHAPE=1, PLOT_AREA=2000, WIDTH=20)
        self.assertEqual(len(plots), 10)  # 2 % of 100 ha is 2 ha
        self.assertAlmostEqual(plots[0].boundingBox().height(), 100, places=6)
        self.assertAlmostEqual(out["INTENSITY_PCT"], 2, delta=0.01)
        self.assertEqual(sum(a.intersection(b).area() > 0 for a in plots for b in plots), 10, "plots overlap")

    def test_strata_get_plots_by_area(self):
        self.assertEqual(forestry.allocate([60, 30, 10], 10), [5, 3, 2])
        self.assertEqual(forestry.allocate([50, 30, 20], 7, 1), [4, 2, 1])
        area = env.vector("Polygon", [box(E, N, 600, 500), box(E + 600, N, 300, 500), box(E + 900, N, 100, 500)],
                          "name:string", [["low"], ["steep"], ["wet"]])
        out, _, _ = self.place(area, DESIGN=2, STRATUM="name", COUNT=10)
        names = [r["stratum"] for r in env.rows(out["CENTRES"])]
        self.assertEqual([names.count(n) for n in ("low", "steep", "wet")], [5, 3, 2])

    def test_plots_across_the_border_know_their_share(self):
        out, plots, _ = self.place(env.vector("Polygon", [box(E, N, 60, 60)]), COUNT=4, DESIGN=1, INSIDE=False)
        whole = QgsGeometry.fromWkt(box(E, N, 60, 60))
        for row, plot in zip(env.rows(out["PLOTS"]), plots):
            self.assertAlmostEqual(row["in_m2"], plot.intersection(whole).area(), places=1)
        self.assertLess(min(r["in_m2"] for r in env.rows(out["PLOTS"])), 500)

    def test_an_area_in_degrees_gives_plots_in_metres(self):
        out, plots, _ = self.place(env.vector("Polygon", [box(116.8, -1.2, 0.01, 0.01)], crs="EPSG:4326"), COUNT=9)
        self.assertEqual(out["PLOTS"].crs().authid(), "EPSG:32750")
        self.assertAlmostEqual(plots[0].area(), 500, places=3)

    def test_impossible_wishes_are_explained(self):
        for wish in ({"COUNT": 3000}, {"PLOT_AREA": 9e5, "COUNT": 1, "DESIGN": 1}):
            with self.assertRaisesRegex(QgsProcessingException, "fit"):
                self.place(**wish)
        with self.assertRaisesRegex(QgsProcessingException, "no polygons"):
            self.place(env.vector("Polygon", []))
        _, plots, log = self.place(env.vector("Polygon", [box(E, N, 60, 60)]), COUNT=50, DESIGN=1)
        self.assertIn(f"Only {len(plots)} of 50 plots fit", log.text)


class GridAndNumbers(unittest.TestCase):
    def test_grid(self):
        self.assertEqual([forestry.column_label(i) for i in (0, 25, 26, 701, 702)], ["A", "Z", "AA", "ZZ", "AAA"])
        # 250 x 150 m without its north-east corner of 100 x 50 m
        shape = f"POLYGON(({E} {N},{E+250} {N},{E+250} {N+100},{E+150} {N+100},{E+150} {N+150},{E} {N+150},{E} {N}))"
        area = env.vector("Polygon", [shape])
        out, _ = env.run("cruisinggrid", INPUT=area, HEIGHT=50)
        rows = {r["cell_id"]: r["area_ha"] for r in env.rows(out["OUTPUT"])}
        self.assertEqual(sorted(rows), ["A1", "A2", "A3", "B1", "B2", "B3", "C2", "C3"])
        ground = 1 / 0.9996 ** 2  # the scale factor in the middle of a UTM zone
        self.assertAlmostEqual(rows["A1"], 0.5 * ground, places=3)
        self.assertAlmostEqual(rows["B1"], 0.25 * ground, places=3)
        self.assertAlmostEqual(sum(rows.values()), 3.25 * ground, places=3)
        out, _ = env.run("cruisinggrid", INPUT=area, HEIGHT=50, CLIP=False)
        self.assertEqual({round(r["area_ha"], 3) for r in env.rows(out["OUTPUT"])}, {0.5})
        with self.assertRaisesRegex(QgsProcessingException, "larger cells"):
            env.run("cruisinggrid", INPUT=area, HEIGHT=0.1, WIDTH=0.1)

    def test_labels(self):
        layer = env.vector("Point", [f"POINT({E} {N})"], "plot:string", [["P001"]])
        inventory._labelled(layer, "plot", "#e53935")
        self.assertEqual((layer.labelsEnabled(), layer.labeling().settings().fieldName), (True, "plot"))

    def test_serpentine(self):
        spots = [(x, y) for y in (0, 10, 20) for x in (0, 10, 20)]
        trees = env.vector("Point", [f"POINT({E + x} {N + y})" for x, y in spots], "no:int", [[i] for i in range(9)])
        out, _ = env.run("treenumbering", INPUT=trees, WIDTH=10, PREFIX="T", START=5)
        rows = env.rows(out["OUTPUT"])
        self.assertEqual([r["no"] for r in rows], [0, 3, 6, 7, 4, 1, 2, 5, 8])  # north, back south, north
        self.assertEqual([r["new_no"] for r in rows[:3]], ["T5", "T6", "T7"])
        self.assertEqual([r["strip"] for r in rows], [1, 1, 1, 2, 2, 2, 3, 3, 3])
        out, _ = env.run("treenumbering", INPUT=trees, WIDTH=10, BEARING=90)
        self.assertEqual([r["no"] for r in env.rows(out["OUTPUT"])], [6, 7, 8, 5, 4, 3, 0, 1, 2])  # strips to the east

    def test_numbers_of_a_layer_in_degrees(self):
        trees = env.vector("Point", ["POINT(116.8 -1.2)", "POINT(116.8 -1.1)", None], crs="EPSG:4326")
        out, log = env.run("treenumbering", INPUT=trees)
        self.assertEqual((out["COUNT"], out["OUTPUT"].crs().authid()), (2, "EPSG:4326"))
        self.assertIn("1 rows without a position", log.text)
        for crs in (env.UTM, "EPSG:4326"):
            self.assertEqual(env.run("treenumbering", INPUT=env.vector("Point", [], crs=crs))[0]["COUNT"], 0)


def csv_file(name, text):
    path = env.TMP / name
    path.write_text(text, encoding="utf-8")
    return str(path)


class Import(unittest.TestCase):
    def test_usual_headers(self):
        # the header row of the template of the ArcGIS add-in this tool replaces
        old = ["LHC No", "Code", "Species", "Diameter (cm)", "Height (m)", "Volume (m3)", "Timber Class",
               "Diameter Class", "Species Group", "Location", "X", "Y", "Direction", "Line No", "Line Length (m)",
               "Status", "Condition"]
        self.assertEqual(forestry.guess_columns(old), {
            "number": 0, "species": 2, "dbh": 3, "height": 4, "volume": 5, "x": 10, "y": 11})
        self.assertEqual(forestry.guess_columns(["No", "NO. POHON", "Petak Ukur", "Jenis", "Tinggi Total (m)", "Bujur",
                                                 "Lintang", "Keliling (cm)", "DBH (mm)"]), {
            "number": 1, "plot": 2, "species": 3, "height": 4, "x": 5, "y": 6})
        own = ["tree_no", "plot", "species", "dbh_cm", "height_m", "volume_m3", "Easting", "Northing"]
        self.assertEqual(sorted(forestry.guess_columns(own).values()), list(range(8)))

    def test_good_and_bad_positions(self):
        path = csv_file("degrees.csv", "Tree No,Species,DBH,Longitude,Latitude,Remarks\n"
                                       "1,Ulin,\"30,5\",116.85,-1.23,ok\n"
                                       "2,Ulin,30,-1.23,116.85,swapped\n"
                                       "3,Ulin,30,\"1°14'04.2\"\"S\",\"116°51'E\",swapped text\n"
                                       "4,Ulin,big,\"116°51'E\",\"1°14'04.2\"\"S\",text\n"
                                       "5,Ulin,30,0,0,empty\n"
                                       "6,Ulin,30,,-1.23,missing\n"
                                       ",,,,,\n"
                                       "8,Ulin,30,500000,9900000,metres\n"
                                       "9,Ulin,30,here,-1.23,words\n")
        out, log = env.run("importinventory", INPUT=path)
        rows = env.rows(out["OUTPUT"])
        self.assertEqual([r["tree_no"] for r in rows], ["1", "2", "3", "4"], log.text)
        self.assertEqual([r["src_row"] for r in rows], [2, 3, 4, 5], "the row in the file, the header is row 1")
        self.assertEqual([r["dbh_cm"] for r in rows], [30.5, 30, 30, None])
        self.assertEqual([r["note"] for r in rows], [None, "X and Y were swapped", "X and Y were swapped",
                                                     "DBH (cm): 'big' is not a number"])
        self.assertEqual(rows[0]["Remarks"], "ok")
        for f in out["OUTPUT"].getFeatures():
            self.assertAlmostEqual(f.geometry().asPoint().x(), 116.85, places=6)
            self.assertAlmostEqual(f.geometry().asPoint().y(), -1.2345, delta=0.005)
        bad = {r["src_row"]: r["reason"] for r in env.rows(out["REJECTED"])}
        self.assertEqual(sorted(bad), [6, 7, 9, 10])
        for row, words in ((6, "empty GPS reading"), (7, "X or Y is empty"), (9, "look like metres"),
                           (10, "Cannot read")):
            self.assertIn(words, bad[row])
        self.assertEqual((out["COUNT"], out["REJECTED_COUNT"], out["SWAPPED_COUNT"], out["BLANK_COUNT"]), (4, 4, 2, 1))

    def test_metres(self):
        path = csv_file("utm.csv", "No,X,Y\n"
                                   "1,500000,9900000\n"
                                   "2,9900000,500000\n"
                                   "3,116.85,-1.23\n"
                                   "4,\"500000,5\",9900000\n")
        out, _ = env.run("importinventory", INPUT=path, CRS=env.UTM)
        xy = [f.geometry().asPoint() for f in out["OUTPUT"].getFeatures()]
        self.assertEqual([(p.x(), p.y()) for p in xy], [(E, N), (E, N), (E + 0.5, N)])
        self.assertIn("look like degrees", env.rows(out["REJECTED"])[0]["reason"])

    def test_csv_from_a_spreadsheet_with_decimal_comma(self):
        path = csv_file("indonesia.csv", "No Pohon;Plot;Jenis Pohon;DBH (cm);Tinggi total;TBC (m);X;Y\n"
                                         "1;A1;Ulin;30,5;18,2;9,5;116,85;-1,23\n"
                                         "2;A1;Meranti;41;;;116°51'0\"T;1°13'48\"S\n")
        out, log = env.run("importinventory", INPUT=path)
        keys = "tree_no", "plot", "species", "dbh_cm", "height_m", "bole_m", "note"
        self.assertEqual([tuple(r[k] for k in keys) for r in env.rows(out["OUTPUT"])], [
            ("1", "A1", "Ulin", 30.5, 18.2, 9.5, None), ("2", "A1", "Meranti", 41, None, None, None)], log.text)
        for f in out["OUTPUT"].getFeatures():
            self.assertAlmostEqual(f.geometry().asPoint().x(), 116.85)
            self.assertAlmostEqual(f.geometry().asPoint().y(), -1.23)

    def test_a_file_without_header(self):
        path = csv_file("bare.csv", "1,500000,9900000\n2,500010,\n")
        with self.assertRaisesRegex(QgsProcessingException, "field_1, field_2, field_3"):
            env.run("importinventory", INPUT=path, CRS=env.UTM)
        out, _ = env.run("importinventory", INPUT=path, CRS=env.UTM, NUMBER="field_1", X="field_2", Y="field_3")
        self.assertEqual([(r["src_row"], r["tree_no"]) for r in env.rows(out["OUTPUT"])], [(1, "1")])
        self.assertEqual([(r["src_row"], r["tree_no"]) for r in env.rows(out["REJECTED"])], [(2, "2")])

    def test_spreadsheet(self):
        path = str(env.TMP / "numbers.xlsx")
        data = ogr.GetDriverByName("XLSX").CreateDataSource(path)
        sheet = data.CreateLayer("Sheet1")
        for name, kind in (("No", ogr.OFTInteger), ("Jenis", ogr.OFTString), ("DBH", ogr.OFTReal),
                           ("Bujur", ogr.OFTReal), ("Lintang", ogr.OFTReal)):
            sheet.CreateField(ogr.FieldDefn(name, kind))
        for cells in ((1, "Ulin", 30.5, 116.85, -1.23), (2, "Meranti", 41.0, 116.85, 91.0)):
            feature = ogr.Feature(sheet.GetLayerDefn())
            for i, value in enumerate(cells):
                feature.SetField(i, value)
            sheet.CreateFeature(feature)
        data = sheet = feature = None
        out, log = env.run("importinventory", INPUT=path)
        self.assertEqual([(r["src_row"], r["tree_no"], r["species"], r["dbh_cm"]) for r in env.rows(out["OUTPUT"])],
                         [(2, "1", "Ulin", 30.5)], log.text)
        self.assertEqual([r["src_row"] for r in env.rows(out["REJECTED"])], [3])

    def test_form_comes_back_in_both_languages(self):
        cells = {"DBH (cm)": "31", "X": "116.85", "Y": "-1.23"}
        for language, extension, stratum in (("en", "xlsx", "Stratum"), ("id", "xlsx", "Strata"),
                                             ("id", "csv", "Strata")):
            with self.subTest(f"{language} {extension}"):
                path = str(env.TMP / f"form_{language}.{extension}")
                try:
                    i18n.set_language(language)
                    env.run("inventorytemplate", OUTPUT=path)
                    headers = [i18n.tr(row[0]) for row in inventory.FORM]
                finally:
                    i18n.set_language("auto")
                row = [cells.get(name, "7" if name == "Tree No" else "a") for name, *_ in inventory.FORM]
                if extension == "csv":
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(",".join(row) + "\n")
                else:
                    data = ogr.Open(path, 1)  # a sheet that only holds text, as in a form with coordinates as text
                    self.assertEqual(data.GetLayer(0).GetName(), "POHON" if language == "id" else "TREES")
                    feature = ogr.Feature(data.GetLayer(0).GetLayerDefn())
                    for i, value in enumerate(row):
                        feature.SetField(i, value)
                    data.GetLayer(0).CreateFeature(feature)
                    data = feature = None
                out, log = env.run("importinventory", INPUT=path)
                rows = env.rows(out["OUTPUT"])
                self.assertEqual(len(rows), 1, log.text)
                self.assertEqual((rows[0]["tree_no"], rows[0]["plot"], rows[0]["species"], rows[0]["dbh_cm"]),
                                 ("7", "a", "a", 31))
                self.assertEqual(rows[0][stratum], "a")
                self.assertIn(stratum, headers)

    def test_the_form_has_no_example_trees(self):
        for extension in ("xlsx", "csv"):
            out, _ = env.run("inventorytemplate", OUTPUT=str(env.TMP / f"empty.{extension}"))
            layer = QgsVectorLayer(out["OUTPUT"], "form", "ogr")
            rows = [f.attributes() for f in layer.getFeatures()]
            self.assertIn([f.name() for f in layer.fields()] if extension == "csv" else rows[0],
                          [[row[0] for row in inventory.FORM]])
            self.assertEqual(len(rows), 0 if extension == "csv" else 1)
        self.assertTrue((env.TMP / "empty_COLUMNS.csv").exists())
        for name, words in (("empty.csv", "may hold field data"), ("form.ods", "extension .xlsx or .csv")):
            with self.assertRaisesRegex(QgsProcessingException, words):
                env.run("inventorytemplate", OUTPUT=str(env.TMP / name))

    def test_point_layer(self):
        trees = env.vector("Point", [f"POINT({E} {N})", None], "No:int,Jenis:string,Plot:double",
                           [[1, " Ulin ", 3.0], [2, "", 3]])
        out, _ = env.run("importinventory", INPUT=trees)
        row = env.rows(out["OUTPUT"])[0]
        self.assertEqual((row["tree_no"], row["species"], row["plot"]), ("1", "Ulin", "3"))
        self.assertEqual(out["OUTPUT"].crs().authid(), env.UTM)
        self.assertEqual(env.rows(out["REJECTED"])[0]["reason"], "X or Y is empty")

    def test_missing_coordinate_columns_are_explained(self):
        with self.assertRaisesRegex(QgsProcessingException, "Choose the X and Y fields"):
            env.run("importinventory", INPUT=csv_file("none.csv", "No,Jenis\n1,Ulin\n"))


class Check(unittest.TestCase):
    def test_each_kind_of_mistake(self):
        good = [[str(i), "1", "Shorea leprosula", 20 + i, 15 + i / 2] for i in range(12)]
        bad = [["1", "1", "Shorea leprosula", 25, 18], ["1", "2", "Shorea leprosulla", 26, 18],
               ["20", "2", "Ulin", 900, 40], ["21", "2", "Ulin", 30, None], ["22", "2", "Ulin", 30, 1.5],
               [None, "3", None, None, None]]
        spots = [f"POINT({E + 10 * i} {N})" for i in range(17)] + [f"POINT({E + 0.2} {N})"]
        layer = env.vector("Point", spots, "tree_no:string,plot:string,species:string,dbh_cm:double,height_m:double",
                           good + bad)
        out, log = env.run("inventorycheck", INPUT=layer)
        found = {}
        for r in env.rows(out["OUTPUT"]):
            found.setdefault(r["issue"], []).append(r["row"])
        self.assertEqual(found, {
            "duplicate position": [1, 18], "duplicate number": [2, 13], "check the spelling": [14],
            "implausible DBH": [15], "unusual height for this DBH": [15, 17], "missing value": [16],
            "no tree data": [18]}, log.text)
        details = [r["detail"] for r in env.rows(out["OUTPUT"])]
        self.assertIn("'Shorea leprosulla' or 'Shorea leprosula' (13 trees)?", details)
        self.assertIn("0.20 m from row 1", details)
        self.assertEqual(out["ROWS_WITH_ISSUES"], 8)
        with open(out["REPORT"], encoding="utf-8") as f:
            self.assertIn("900 cm, expected 1 to 250 cm", f.read())

    def test_names(self):
        counts = {"keruing": 9, "kruing": 1, "Keruing ": 2, "ulin": 5, "sp1": 3, "sp2": 2}
        self.assertEqual(forestry.spelling_variants(counts), {"kruing": "keruing", "Keruing ": "keruing"})
        with self.assertRaisesRegex(QgsProcessingException, "1,001 different values"):
            env.run("inventorycheck", INPUT=table("species:string", [[f"name {i}"] for i in range(1001)]))

    def test_table_empty_layer_and_even_stand(self):
        out, _ = env.run("inventorycheck", INPUT=table("dbh_cm:double,height_m:double", [[20, 15]] * 5 + [[20.1, 15]]))
        self.assertEqual(out["ISSUE_COUNT"], 0, "a small difference in a very even stand is no outlier")
        for crs in (env.UTM, "EPSG:4326"):
            self.assertEqual(env.run("inventorycheck", INPUT=env.vector("Point", [], crs=crs))[0]["ISSUE_COUNT"], 0)


class Cancel(unittest.TestCase):
    def test_every_loop_stops(self):
        points = env.vector("Point", [f"POINT({E} {N})"], "dbh_cm:double,height_m:double,plot:string", [[20, 10, "1"]])
        area = env.vector("Polygon", [box(E, N, 100, 100)])
        for name, given in (("treevolume", {"HEIGHT": "height_m"}),
                            ("logvolume", {"LENGTH": "dbh_cm", "D1": "dbh_cm", "D2": "dbh_cm"}),
                            ("importinventory", {}), ("inventorycheck", {}), ("treenumbering", {}),
                            ("standtable", {"PLOT_AREA": 100}), ("cruisinggrid", {"INPUT": area}),
                            ("sampleplots", {"INPUT": area, "DESIGN": 1})):
            with self.subTest(name):
                self.assertEqual(cancelled(name, **{"INPUT": points, **given}), ({}, True))


class Texts(unittest.TestCase):
    def test_the_form_is_translated(self):
        known = i18n.load("id")
        texts = {t for row in inventory.FORM for t in row if t} | {
            "TREES", "COLUMNS", "Column", "Unit", "Meaning", "Allowed values"}
        self.assertEqual(sorted(t for t in texts if t not in known), [])


if __name__ == "__main__":
    unittest.main()
