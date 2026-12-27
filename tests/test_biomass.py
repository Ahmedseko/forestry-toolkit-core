"""Biomass and carbon tools against a published table and answers worked out by hand from the printed equations."""
import math
import unittest

from tests import env
from tests.test_inventory import E, N, box, cancelled, table
from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsProcessingException, QgsProject

from forestry_toolkit.core import biomass

GROUND = 1 / 0.9996 ** 2  # true area of one map unit² in the middle of a UTM zone
OWN = len(biomass.EQUATIONS)


class Equations(unittest.TestCase):
    def test_every_equation(self):
        cases = ((0, 30, 20, 0.6, None, 581.616), (1, 30, None, 0.6, 0.1, 570.405),
                 (1, 30, None, 0.6, -0.1, 693.359), (2, 30, None, 0.6, None, 482.464),
                 (3, 50, None, 0.6, None, 2640.661), (4, 50, None, 0.6, None, 1775.016),
                 (5, 20, None, 0.6, None, 176.613), (6, 50, None, None, None, 2352.934),
                 (7, 50, None, 0.6, None, 2368.540), (8, 50, None, None, None, 1711.454),
                 (9, 53, 8, None, None, 404.382))
        self.assertEqual({case[0] for case in cases}, set(range(OWN)))
        for i, d, h, rho, stress, kg in cases:
            with self.subTest(biomass.EQUATIONS[i].title):
                self.assertAlmostEqual(biomass.EQUATIONS[i].agb(d, h, rho, stress), kg, places=3)

    def test_brown_agrees_with_the_published_example(self):
        # FAO Forestry Paper 134, section 3.2, biomass of the tree in the middle of each diameter class
        for d, kg in ((12.5, 70.5), (30, 646), (50, 2353), (75, 6563), (105, 15375), (135, 29038), (155, 41187)):
            self.assertAlmostEqual(biomass.EQUATIONS[6].agb(d, None, None, None), kg, delta=1)


class Trees(unittest.TestCase):
    def test_from_dbh(self):
        trees = table("dbh_cm:double,height_m:double,rho:double", [
            [30, 20, 0.6], [30, 20, None], [300, 40, 0.6], [None, 20, 0.6], [30, None, 0.6]])
        out, log = env.run("treebiomass", INPUT=trees, DENSITY_FIELD="rho", DENSITY=0.5)
        rows = env.rows(out["OUTPUT"])
        self.assertAlmostEqual(rows[0]["agb_kg"], 581.616, places=3)
        self.assertAlmostEqual(rows[0]["bgb_kg"], 122.139, places=3)  # x 0.21
        self.assertAlmostEqual(rows[0]["carbon_kg"], 330.765, places=3)  # x 1.21 x 0.47
        self.assertAlmostEqual(rows[0]["co2e_kg"], 1212.806, places=3)  # x 44 / 12
        self.assertAlmostEqual(rows[1]["agb_kg"] / rows[0]["agb_kg"], (0.5 / 0.6) ** 0.976, places=5)
        self.assertEqual([r["rho_source"] for r in rows], ["field", "constant", "field", None, None])
        self.assertEqual([r["in_range"] for r in rows], [True, True, False, None, None])
        self.assertEqual([r["agb_kg"] for r in rows[3:]], [None, None])
        self.assertEqual((out["COUNT"], out["MISSING_COUNT"], out["OUTSIDE_COUNT"]), (3, 2, 1))
        self.assertAlmostEqual(out["CARBON_T"], sum(r["carbon_kg"] for r in rows[:3]) / 1000, places=5)
        self.assertIn("1 trees are outside the sizes the equation was made from (DBH 5 to 212 cm)", log.text)
        self.assertIn("2 trees have no result", log.text)

    def test_own_equation(self):
        trees = table("dbh_cm:double,height_m:double", [[30, 20]])
        out, _ = env.run("treebiomass", INPUT=trees, EQUATION=OWN, A=0.1, B=2, C=1, D=1)
        row = env.rows(out["OUTPUT"])[0]
        self.assertAlmostEqual(row["agb_kg"], 0.1 * 900 * 20 * 0.6)
        self.assertEqual(row["bio_method"], "0.1 x D^2 x H^1 x r^1")
        out, _ = env.run("treebiomass", INPUT=trees, HEIGHT="", EQUATION=OWN, A=0.1, B=2)
        row = env.rows(out["OUTPUT"])[0]
        self.assertAlmostEqual(row["agb_kg"], 90)
        self.assertEqual(row["rho_source"], None, "the density was not used")

    def test_missing_input_is_explained(self):
        trees = table("dbh_cm:double,height_m:double,rho:double", [[30, 20, 600]])
        for given, words in (({"EQUATION": 1}, "environmental stress"), ({"HEIGHT": ""}, "needs the tree height"),
                             ({"EQUATION": OWN}, "coefficient a"), ({"DENSITY_FIELD": "rho"}, "divide kg/m³ by 1000")):
            with self.assertRaisesRegex(QgsProcessingException, words):
                env.run("treebiomass", INPUT=trees, **given)

    def test_from_volume(self):
        trees = table("vol_est_m3:double,rho:double", [[10, None], [10, 0.8], [None, 0.6]])
        out, _ = env.run("volumebiomass", INPUT=trees, DENSITY_FIELD="rho", BEF=1.5, ROOT=0.37)
        rows = env.rows(out["OUTPUT"])
        # 10 x 0.6 x 1000 x 1.5 = 9000; x 0.37; (9000 + 3330) x 0.47; x 44 / 12
        self.assertEqual([rows[0][k] for k in ("agb_kg", "bgb_kg", "carbon_kg", "co2e_kg")],
                         [9000, 3330, 5795.1, 21248.7])
        self.assertEqual((rows[1]["agb_kg"], rows[1]["rho_source"]), (12000, "field"))
        self.assertEqual((rows[2]["agb_kg"], out["MISSING_COUNT"]), (None, 1))
        # example of FAO Forestry Paper 134, section 3.1: 300 m³/ha of density 0.65 give 339 t/ha
        out, _ = env.run("volumebiomass", INPUT=table("vol_est_m3:double", [[300]]), DENSITY=0.65)
        self.assertAlmostEqual(out["AGB_T"], 339.3)

    def test_empty_layers(self):
        self.assertEqual(env.run("treebiomass", INPUT=table("dbh_cm:double,height_m:double", []))[0]["AGB_T"], 0)
        self.assertEqual(env.run("volumebiomass", INPUT=table("vol_est_m3:double", []))[0]["AGB_T"], 0)


class Stock(unittest.TestCase):
    AREAS = [box(E, N, 600, 1000), box(E + 600, N, 400, 1000), box(E + 2000, N, 100, 100)]

    def test_plots_are_weighted_by_the_area_of_their_polygon(self):
        area = env.vector("Polygon", self.AREAS, "name:string", [["A"], ["B"], ["C"]])
        spots = [(100, 100), (300, 500), (500, 900), (700, 100), (900, 900), (5000, 0)]
        plots = env.vector("Point", [f"POINT({E + x} {N + y})" for x, y in spots], "c_t_ha:double",
                           [[100], [120], [140], [200], [240], [999]])
        given = {"INPUT": plots, "KIND": 2, "CARBON": "c_t_ha", "PLOT_AREA": 1000, "AREA": area, "AREA_NAME": "name"}
        out, log = env.run("carbonstock", **given)
        self.assertAlmostEqual(out["C_T_HA"], 0.6 * 120 + 0.4 * 220, places=2)
        self.assertAlmostEqual(out["C_T"], 160 * 100 * GROUND, delta=1)
        self.assertAlmostEqual(out["CO2E_T"], out["C_T"] * 44 / 12)
        a, b, c = env.rows(out["OUTPUT"])
        half = 4.302653 * 20 / math.sqrt(3) * math.sqrt(1 - 0.3 / (60 * GROUND))  # t(2), finite population
        self.assertAlmostEqual(a["c_low"], 120 - half, places=2)
        self.assertAlmostEqual(a["error_pct"], 100 * half / 120, places=2)
        self.assertEqual((a["name"], a["count"], b["count"]), ("A", 3, 2))
        self.assertEqual((c["count"], c["c_t_ha"], c["c_t"]), (0, None, None))
        self.assertIn("1 plots lie outside the polygons", log.text)
        self.assertIn("1 polygons have no plots", log.text)
        with open(out["REPORT"], encoding="utf-8") as f:
            html = f.read()
        self.assertIn("160.00", html)
        self.assertIn("not a carbon certification", html)
        with self.assertRaisesRegex(QgsProcessingException, "area of one plot"):
            env.run("carbonstock", **{**given, "PLOT_AREA": None})

    def test_trees_in_plots(self):
        area = env.vector("Polygon", self.AREAS[:1])
        spots = [(100, 100), (110, 100), (300, 500), (500, 900), (0, 0)]
        values = [[500, "1"], [500, "1"], [2000, "2"], [None, "3"], [70, None]]
        trees = env.vector("Point", [f"POINT({E + x} {N + y})" for x, y in spots], "carbon_kg:double,plot:string",
                           values)
        out, log = env.run("carbonstock", INPUT=trees, KIND=1, PLOT_AREA=1000, AREA=area)
        self.assertAlmostEqual(out["C_T_HA"], 10)  # plots with 10, 20 and 0 t/ha
        self.assertAlmostEqual(out["ERROR_PCT"], 100 * 4.302653 / math.sqrt(3), delta=0.7)
        self.assertIn("1 rows have no position or no plot", log.text)
        self.assertIn("1 rows have no carbon value", log.text)
        twice = env.vector("Point", [f"POINT({E + x} {N})" for x in (0, 500)], "carbon_kg:double,plot:string",
                           [[1, "1"], [1, "1"]])
        with self.assertRaisesRegex(QgsProcessingException, "Give every plot its own name"):
            env.run("carbonstock", INPUT=twice, KIND=1, PLOT_AREA=1000, AREA=area)

    def test_all_trees_with_polygons_in_degrees(self):
        # 0.001 x 0.001 degrees at the equator is 1.230907 ha; the trees are in UTM
        area = env.vector("Polygon", [box(116.9995, 0, 0.001, 0.001), box(116.99, 0, 0.001, 0.001)], crs="EPSG:4326")
        spots = ["POINT(500000 10000050)", "POINT(500020 10000060)", "POINT(501000 10000050)", None]
        trees = env.vector("Point", spots, "carbon_kg:double", [[600], [400], [9], [9]])
        out, log = env.run("carbonstock", INPUT=trees, AREA=area)
        first, second = env.rows(out["OUTPUT"])
        self.assertAlmostEqual(first["c_t_ha"], 1 / 1.230907, places=3)
        self.assertEqual((first["c_t"], first["co2e_t"], first["c_low"]), (1, 3.667, None))
        self.assertEqual((second["count"], second["c_t"]), (0, 0), "every tree was measured, so there is none")
        self.assertAlmostEqual(out["C_T_HA"], 0.5 / 1.230907, places=4)
        self.assertIsNone(out["ERROR_PCT"])
        self.assertIn("1 trees lie outside", log.text)
        with self.assertRaisesRegex(QgsProcessingException, "No tree or plot lies inside"):
            env.run("carbonstock", INPUT=env.vector("Point", [], "carbon_kg:double"), AREA=area)
        with self.assertRaisesRegex(QgsProcessingException, "no polygons"):
            env.run("carbonstock", INPUT=trees, AREA=env.vector("Polygon", [], crs="EPSG:4326"))


class Change(unittest.TestCase):
    def dates(self, before, after, **kwargs):
        """Hectare squares in a row, one for every (id, t/ha)."""
        def layer(stocks, **kwargs):
            return env.vector("Polygon", [box(E + 200 * "ABCDEF".index(i), N, 100, 100) for i, _ in stocks],
                              "id:string,c_t_ha:double", stocks, **kwargs)
        return {"BEFORE": layer(before), "ID_BEFORE": "id", "AFTER": layer(after), "ID_AFTER": "id", **kwargs}

    def test_gain_loss_and_no_match(self):
        out, log = env.run("carbonchange", YEARS=5, **self.dates(
            [["A", 100], ["B", 50], ["C", 80], ["D", 30], ["E", None]],
            [["B", 20], ["A", 110], ["D", 30], ["E", 7], ["F", 60]]))
        rows = {r["id"]: r for r in env.rows(out["OUTPUT"])}
        self.assertEqual({i: r["status"] for i, r in rows.items()}, {
            "A": "gain", "B": "loss", "C": "only before", "D": "no change", "E": "no value", "F": "only after"})
        a = rows["A"]
        self.assertAlmostEqual(a["area_ha"], GROUND, places=4)
        self.assertEqual((a["c_before"], a["c_after"], a["dc_t_ha"]), (100, 110, 10))
        self.assertAlmostEqual(a["dc_t_yr"], 2 * GROUND, places=3)
        self.assertAlmostEqual(a["co2e_t_yr"], 2 * GROUND * 44 / 12, places=3)
        self.assertEqual((rows["C"]["c_before"], rows["C"]["c_after"], rows["C"]["dc_t"]), (80, None, None))
        self.assertEqual((rows["F"]["c_before"], rows["F"]["c_after"], rows["F"]["dc_t"]), (None, 60, None))
        self.assertAlmostEqual(out["CHANGE_T"], (10 - 30) * GROUND, places=3)
        self.assertAlmostEqual(out["COMPARED_HA"], 3 * GROUND, places=4)
        self.assertNotIn("differs by more than", log.text)

    def test_wrong_input_is_explained(self):
        for before, after, words in (([["A", 1], ["A", 2]], [["A", 1]], "'A' occurs more than once"),
                                     ([["A", 1]], [["B", 1]], "No ID occurs at both dates"),
                                     ([], [["B", 1]], "No ID occurs at both dates")):
            with self.assertRaisesRegex(QgsProcessingException, words):
                env.run("carbonchange", **self.dates(before, after))

    def test_the_second_date_in_another_crs(self):
        given = self.dates([["A", 100]], [["A", 90]])
        turn = QgsCoordinateTransform(env.crs(), env.crs("EPSG:4326"), QgsProject.instance())
        for width, warned in ((100, False), (102, True)):
            square = QgsGeometry.fromWkt(box(E, N, width, 100))
            square.transform(turn)
            given["AFTER"] = env.vector("Polygon", [square.asWkt(12)], "id:string,c_t_ha:double", [["A", 90]],
                                        crs="EPSG:4326")
            out, log = env.run("carbonchange", **given)
            self.assertAlmostEqual(out["CHANGE_T"], -10 * GROUND, places=3)
            self.assertEqual("differs by more than 1 %" in log.text, warned)

    def test_the_whole_chain(self):
        area = env.vector("Polygon", [box(E, N, 100, 100)], "block:string", [["1"]])
        stocks = []
        for size in (30, 33):
            trees = env.vector("Point", [f"POINT({E + 50} {N + 50})"], "dbh_cm:double,height_m:double", [[size, 20]])
            out, _ = env.run("treebiomass", INPUT=trees)
            stocks.append(env.run("carbonstock", INPUT=out["OUTPUT"], AREA=area)[0]["OUTPUT"])
        out, _ = env.run("carbonchange", BEFORE=stocks[0], ID_BEFORE="block", AFTER=stocks[1], ID_AFTER="block")
        self.assertAlmostEqual(out["CHANGE_T"], 0.330765 * ((33 / 30) ** (2 * 0.976) - 1), delta=0.001)


class Cancel(unittest.TestCase):
    def test_every_tool_stops(self):
        trees = env.vector("Point", [f"POINT({E} {N})"], "dbh_cm:double,height_m:double", [[20, 10]])
        area = env.vector("Polygon", [box(E, N, 100, 100)], "id:string,c_t_ha:double", [["A", 1]])
        for name, given in (("treebiomass", {"INPUT": trees}), ("volumebiomass", {"INPUT": trees, "VOLUME": "dbh_cm"}),
                            ("carbonstock", {"INPUT": trees, "CARBON": "dbh_cm", "AREA": area}),
                            ("carbonchange", {"BEFORE": area, "ID_BEFORE": "id", "AFTER": area, "ID_AFTER": "id"})):
            with self.subTest(name):
                self.assertEqual(cancelled(name, **given), ({}, True))


if __name__ == "__main__":
    unittest.main()
