"""The tools for AI clients, called the way a client calls them: from another thread, with the user answering."""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from tests import env
from qgis.core import (NULL, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer,
                       QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsGui, QgsMapCanvas
from qgis.PyQt.QtCore import QSize

from forestry_toolkit.assist import gateway as gate
from forestry_toolkit.assist import methods, policy
from forestry_toolkit.assist.gateway import TOOLS, Gateway, Picture, Refused, scrub

SQUARE = "POLYGON((500000 9900000,500010 9900000,500010 9900010,500000 9900010,500000 9900000))"


class Bed(unittest.TestCase):
    def setUp(self):
        policy.set_setting("read_only", False)
        self.addCleanup(policy.set_setting, "read_only", None)
        project = QgsProject.instance()
        project.clear()
        project.setCrs(QgsCoordinateReferenceSystem(env.UTM))
        self.trees = env.vector("Point", [f"POINT({500000 + i} {9900000 + i})" for i in range(30)],
                                "name:string,dbh:double,plot:integer",
                                [[f"t{i}", 10.0 + i if i else NULL, i % 3] for i in range(30)], name="trees")
        project.addMapLayer(self.trees)
        self.canvas = QgsMapCanvas()
        self.canvas.resize(QSize(400, 300))
        self.canvas.setDestinationCrs(project.crs())
        self.canvas.setLayers([self.trees])
        self.canvas.setExtent(QgsRectangle(500000, 9900000, 500040, 9900030))
        self.gateway = Gateway(canvas=self.canvas)
        self.seen, self.asked = [], []  # approval texts, and the approvals themselves

    def tearDown(self):
        self.gateway.close()
        QgsProject.instance().clear()

    def use(self, name, answer="once", /, client="test", during=None, **arguments):
        """Call a tool from another thread and answer its approval request; None expects that nothing is asked."""
        box = {}

        def work():
            try:
                box["result"] = self.gateway.call(name, arguments, client)
            except Exception as e:  # noqa: BLE001 - raised again below
                box["error"] = e
        thread = threading.Thread(target=work)
        thread.start()
        until = time.time() + 30
        while thread.is_alive():
            self.assertLess(time.time(), until, f"{name} hangs")
            env.APP.processEvents()
            for approval in list(self.gateway.approvals):
                if approval.answer.done():
                    continue
                self.seen.append(approval.detail)
                self.asked.append(approval)
                self.assertIsNotNone(answer, f"{name} asked: {approval.detail}")
                if answer != "wait":
                    approval.decide(answer)
            if during:
                during()
            time.sleep(0.002)
        if "error" in box:
            raise box["error"]
        return box["result"]


class Asking(Bed):
    def test_structure_and_contents_need_consent(self):
        self.assertEqual(self.use("list_layers")["layers"][0]["name"], "trees")
        self.assertIn("trees", self.seen[-1])
        self.assertEqual(len(self.use("layer_fields", layer="trees")["fields"]), 3)
        rows = self.use("layer_features", layer="trees", limit=2)
        self.assertIn('"name": "t1"', self.seen[-1], "the user sees exactly what is shared")
        self.assertEqual((len(rows["rows"]), rows["more"]), (2, True))
        with self.assertRaisesRegex(Refused, "declined"):
            self.use("layer_features", "deny", layer="trees")

    def test_no_blanket_approval_for_data(self):
        self.use("layer_features", "session", layer="trees")
        self.use("layer_features", layer="trees")
        with self.assertRaisesRegex(Refused, "declined"):
            self.use("layer_features", "deny", client="someone else", layer="trees")
        self.gateway.stop()
        self.use("layer_features", layer="trees")
        self.assertEqual(len(self.seen), 4)

    def test_structure_can_be_allowed_for_the_session_and_ends_with_the_project(self):
        self.use("list_layers", "session")
        self.use("list_layers", None)
        with self.assertRaisesRegex(Refused, "declined"):
            self.use("list_layers", "deny", client="someone else")
        QgsProject.instance().clear()
        self.use("list_layers")

    def test_a_project_change_ends_a_waiting_question(self):
        def change():
            if self.gateway.approvals:
                QgsProject.instance().clear()
        with self.assertRaisesRegex(Refused, "declined|project was changed"):
            self.use("layer_features", "wait", layer="trees", during=change)

    def test_edits_ask_every_time(self):
        for _ in range(2):
            self.use("update_attributes", "session", layer="trees", ids=[1], values={"dbh": 1})
        self.assertEqual(len(self.seen), 3)  # each change is asked; the review of its result can be remembered

    def test_write_permission_changes_abort_pending_requests(self):
        def restrict():
            if self.gateway.approvals:
                policy.set_setting("read_only", True)
                self.gateway.approvals[0].decide("once")
        with self.assertRaisesRegex(Refused, "cancelled"):
            self.use("create_layer", "wait", during=restrict, name="never", geometry="point")
        self.assertFalse(QgsProject.instance().mapLayersByName("never"))

    def test_refused_when_nobody_answers_or_the_client_leaves(self):
        policy.set_setting("approval_seconds", 1)
        try:
            with self.assertRaisesRegex(Refused, "in time"):
                self.use("layer_features", "wait", layer="trees")
        finally:
            policy.set_setting("approval_seconds", 300)
        with self.assertRaisesRegex(Refused, "cancelled"):
            self.use("layer_features", "wait", layer="trees",
                     during=lambda: [c.cancel() for c in list(self.gateway.calls.values()) if self.gateway.approvals])
        self.assertEqual(self.gateway.approvals, [])

    def test_pause_stop_and_read_only(self):
        self.gateway.set_paused(True)
        with self.assertRaisesRegex(Refused, "paused"):
            self.use("list_layers")
        self.gateway.set_paused(False)
        with self.assertRaisesRegex(Refused, "declined|cancelled"):
            self.use("layer_features", "wait", layer="trees",
                     during=lambda: self.gateway.approvals and self.gateway.stop())
        policy.set_setting("read_only", True)
        try:
            with self.assertRaisesRegex(Refused, "switched off"):
                self.use("create_layer", None, name="x", geometry="point")
            self.use("list_layers")
        finally:
            policy.set_setting("read_only", False)

    def test_rate_limit(self):
        policy.set_setting("calls_per_minute", 5)
        try:
            for _ in range(5):
                self.use("project_crs")
            with self.assertRaisesRegex(Refused, "Too many"):
                self.use("project_crs", None)
            self.use("project_crs", client="another")
        finally:
            policy.set_setting("calls_per_minute", 120)

    def test_arguments_are_checked_against_the_schema(self):
        for arguments in ({}, {"layer": 5}, {"layer": "trees", "limit": 0}, {"layer": "trees", "limit": True},
                          {"layer": "trees", "nope": 1}, {"layer": "x" * 501}, {"layer": "trees", "fields": [1]}):
            with self.subTest(str(arguments)[:40]), self.assertRaises(Refused):
                self.use("layer_features", None, **arguments)
        with self.assertRaises(KeyError):
            self.use("run_python")

    def test_every_argument_says_what_it_is(self):
        """A schema without a type accepts anything and some clients reject the tool (MCP Inspector)."""
        def untyped(schema, path):
            if "anyOf" in schema:
                for branch in schema["anyOf"]:
                    yield from untyped(branch, path)
            elif not {"type", "enum"} & set(schema) or isinstance(schema.get("type"), list):
                yield path
            for key, part in schema.get("properties", {}).items():
                yield from untyped(part, f"{path}.{key}")
            if "items" in schema:
                yield from untyped(schema["items"], f"{path}[]")
        self.assertEqual([p for used in TOOLS.values() for p in untyped(used.schema, used.name)], [])

    def test_every_call_is_in_the_audit_log(self):
        self.use("layer_features", layer="trees", where='"name" != \'private-attribute\'')
        with self.assertRaises(Refused):
            self.use("layer_features", "deny", layer="trees")
        lines = [json.loads(line) for line in gate.log_path().read_text(encoding="utf-8").splitlines()][-2:]
        self.assertEqual([(x["client"], x["tool"], x["tier"], x["status"]) for x in lines],
                         [("test", "layer_features", "data", "done"), ("test", "layer_features", "data", "refused")])
        self.assertNotIn("t1", json.dumps(lines), "contents of the data are not logged")
        self.assertNotIn("private-attribute", json.dumps(lines))

    def test_every_tool_of_the_specification_exists(self):
        wanted = """project_info project_layers project_crs project_save map_extent map_zoom map_pan map_refresh map_render
            map_screenshot list_layers layer_info layer_fields layer_features layer_statistics layer_add layer_visibility
            layer_style layer_labels layer_select layer_filter selection_clear processing_search
            processing_algorithm_info processing_run processing_history processing_status processing_cancel create_layer
            add_features update_attributes edit_geometry digitize_features delete_features list_layouts layout_info
            layout_export report_generate map_export""".split()
        self.assertEqual([n for n in wanted if n not in TOOLS], [])
        for used in TOOLS.values():
            self.assertIn(used.tier, policy.TIERS)
            self.assertRegex(used.name, r"^[a-z_]{3,64}$")


class ProjectAndMap(Bed):
    def test_info_hides_the_home_folder(self):
        info = self.use("project_info")
        self.assertEqual((info["layers"], info["crs"]), (1, env.UTM))
        self.assertNotIn(str(gate.Path.home()), json.dumps(info).replace("\\\\", "\\"))

    def test_view(self):
        self.use("map_zoom", layer="trees")
        self.assertTrue(self.canvas.extent().contains(QgsRectangle(500000, 9900000, 500029, 9900029)))
        self.use("map_zoom", scale=500)
        self.assertAlmostEqual(self.canvas.scale(), 500, delta=1)
        self.use("map_pan", x=117.0, y=-0.9, crs="EPSG:4326")
        self.assertAlmostEqual(self.canvas.center().x(), 500000, delta=1)
        extent = self.use("map_extent", layer="trees")
        self.assertEqual(extent["extent"], [500000, 9900000, 500029, 9900029])
        self.assertAlmostEqual(extent["lon_lat"][0], 117.0, places=4)
        with self.assertRaises(Refused):
            self.use("map_zoom", extent=[1, 1, 0, 0])
        with self.assertRaises(Refused):
            self.use("map_zoom", extent=[0, 0, 1, 1], crs="EPSG:99999999")

    def test_pictures_and_digitizing(self):
        picture = self.use("map_render", extent=[500000, 9900000, 500040, 9900030], width=400, height=300)
        self.assertIsInstance(picture, Picture)
        self.assertTrue(picture.png.startswith(b"\x89PNG"))
        self.assertEqual((picture.facts["width"], picture.facts["metres_per_pixel"]), (400, 0.1))
        self.use("create_layer", name="plots", geometry="polygon", fields=[{"name": "code", "type": "text"}])
        out = self.use("digitize_features", layer="plots", screen=picture.facts["screen"], shapes=[
            {"pixels": [[0, 0], [100, 0], [100, 100], [0, 100]], "attributes": {"code": "A"}}])
        self.assertEqual((out["added"], out["saved"]), (1, True))
        plot = next(QgsProject.instance().mapLayersByName("plots")[0].getFeatures())
        box = plot.geometry().boundingBox()
        np.testing.assert_allclose([box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()],
                                   [500000, 9900020, 500010, 9900030], atol=0.11)
        self.assertEqual(plot["code"], "A")

    def test_no_full_path_or_account_name_leaves(self):
        info = self.use("project_info")
        for name in [*info["readable_folders"], info["output_folder"]]:
            self.assertNotIn("\\", name)
            self.assertNotIn("/", name)
        self.assertIn(policy.output_dir().name, info["readable_folders"])
        (policy.output_dir() / "plots.csv").write_text("a\n1\n")
        self.assertEqual(policy.readable("plots.csv"), policy.output_dir() / "plots.csv")  # no folder needed
        for name in ("../plots.csv", "../../x.csv"):
            with self.subTest(name), self.assertRaises(Refused):
                policy.readable(name)
        home = Path.home()
        forms = [str(home), str(home).upper() if os.name == "nt" else str(home), home.as_posix()]
        if os.name == "nt":
            forms.append(tempfile.gettempdir())  # may be the short form, AHMEDS~1
        for form in forms:
            with self.subTest(form=len(form)):
                self.assertNotIn(home.name.lower()[:6], scrub({"log": f"wrote {form}"})["log"].lower())

    def test_files_are_written_once_and_only_in_the_output_folder(self):
        out = self.use("map_export", file="picture.png", width=200, height=100)
        self.assertTrue((policy.output_dir() / "picture.pgw").exists(), out)
        self.use("report_generate", file="r.html", title="T", sections=[
            {"heading": "H", "text": "<script>alert(1)</script>", "columns": ["a", "b"], "rows": [["1"], ["2", 3, 4]]}])
        html = (policy.output_dir() / "r.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", html)
        self.assertIn("Written with the AI client test", html)
        for name in ("picture.png", "../x.png", "C:/x.png", "x.exe"):
            with self.subTest(name), self.assertRaises(Refused):
                self.use("map_export", file=name)

    def test_layouts(self):
        from qgis.core import QgsLayoutItemLabel, QgsPrintLayout
        layout = QgsPrintLayout(QgsProject.instance())
        layout.initializeDefaults()
        layout.setName("A4")
        label = QgsLayoutItemLabel(layout)
        label.setText("hello")
        layout.addLayoutItem(label)
        QgsProject.instance().layoutManager().addLayout(layout)
        self.assertEqual(self.use("list_layouts")["layouts"], [{"name": "A4", "pages": 1, "atlas": False}])
        info = self.use("layout_info", layout="A4")
        self.assertEqual((info["pages"][0]["width"], info["items"][0]["type"]), (297.0, "Label"))
        self.use("layout_export", layout="A4", file="a4.pdf")
        self.assertTrue((policy.output_dir() / "a4.pdf").read_bytes().startswith(b"%PDF"))

    def test_the_project_is_only_saved_to_its_own_file(self):
        with self.assertRaisesRegex(Refused, "never been saved"):
            self.use("project_save")
        QgsProject.instance().write(str(env.TMP / "p.qgz"))
        self.assertTrue(self.use("project_save")["saved"])


class Layers(Bed):
    def test_statistics(self):
        out = self.use("layer_statistics", layer="trees", field="dbh")
        self.assertEqual((out["count"], out["empty"], out["minimum"], out["maximum"]), (30, 1, 11, 39))
        out = self.use("layer_statistics", layer="trees", field="name", where='"plot" = 1')
        self.assertEqual((out["count"], out["different"]), (10, 10))
        layer = QgsRasterLayer(env.raster(np.arange(100, dtype=np.float32).reshape(10, 10)), "dem")
        QgsProject.instance().addMapLayer(layer)
        self.assertAlmostEqual(self.use("layer_statistics", layer="dem")["mean"], 49.5)

    def test_rows_with_filter_offset_and_geometry(self):
        out = self.use("layer_features", layer="trees", where='"dbh" > 30', fields=["dbh"], limit=5, offset=2,
                       geometry=True)
        self.assertEqual([r["dbh"] for r in out["rows"]], [33, 34, 35, 36, 37])
        self.assertTrue(out["rows"][0]["geometry"].startswith("Point"))
        with self.assertRaisesRegex(Refused, "no field"):
            self.use("layer_features", layer="trees", where='"nope" > 30')
        with self.assertRaisesRegex(Refused, "not available"):
            self.use("layer_features", layer="trees", where="env('PATH') = 'x'")

    def test_expression_preview(self):
        out = self.use("expression_preview", layer="trees", expression='"dbh" * 2', limit=3)
        self.assertEqual([r["result"] for r in out["results"]], [None, 22, 24])

    def test_select_filter_style_and_labels(self):
        self.assertEqual(self.use("layer_select", layer="trees", where='"dbh" > 30')["selected"], 9)
        self.assertEqual(self.use("layer_select", layer="trees", ids=[1, 2], method="add")["selected"], 11)
        self.use("selection_clear")
        self.assertEqual(self.trees.selectedFeatureCount(), 0)
        self.assertEqual(self.use("layer_filter", layer="trees", where='"plot" = 1')["features"], 10)
        self.assertEqual(self.use("layer_filter", layer="trees", where="")["features"], 30)
        self.use("layer_style", layer="trees", mode="graduated", field="dbh", classes=4, opacity=0.5)
        self.assertEqual((len(self.trees.renderer().ranges()), self.trees.opacity()), (4, 0.5))
        self.use("layer_style", layer="trees", mode="categories", field="plot", colors={"1": "#ff0000"})
        colors = {c.label(): c.symbol().color().name() for c in self.trees.renderer().categories()}
        self.assertEqual((len(colors), colors["1"]), (3, "#ff0000"))
        self.use("layer_labels", layer="trees", field="name")
        self.assertTrue(self.trees.labelsEnabled())
        self.use("layer_visibility", layer="trees", visible=False)
        self.assertFalse(self.use("list_layers")["layers"][0]["visible"])

    def test_edits_of_the_users_layer_stay_unsaved(self):
        out = self.use("update_attributes", layer="trees", where='"plot" = 1', values={"name": "x"})
        self.assertEqual((out["changed"], out["saved"]), (10, False))
        self.assertIn("Features: 10 of 30", self.seen[-2])
        self.assertTrue(self.trees.isEditable())
        self.trees.rollBack()
        self.assertEqual({f["name"] for f in self.trees.getFeatures('"plot" = 1')}, {f"t{i}" for i in range(1, 30, 3)})

    def test_deleting_is_off_until_allowed(self):
        with self.assertRaisesRegex(Refused, "switched off"):
            self.use("delete_features", None, layer="trees", ids=[1])
        policy.set_setting("tier_delete", "ask")
        try:
            self.assertEqual(self.use("delete_features", layer="trees", ids=[1, 2])["deleted"], 2)
            self.assertEqual(self.trees.featureCount(), 28)
            self.trees.undoStack().undo()
            self.assertEqual(self.trees.featureCount(), 30)
        finally:
            policy.set_setting("tier_delete", "deny")

    def test_new_layer_and_wrong_input(self):
        self.use("create_layer", name="new", geometry="polygon", file="new.gpkg",
                 fields=[{"name": "a", "type": "integer"}])
        self.assertTrue((policy.output_dir() / "new.gpkg").exists())
        self.use("add_features", layer="new", features=[{"geometry": SQUARE, "attributes": {"a": 5}}])
        geojson = {"type": "Polygon", "coordinates": [[[117, -0.9], [117.001, -0.9], [117.001, -0.899], [117, -0.9]]]}
        self.use("add_features", layer="new", features=[{"geometry": geojson}], crs="EPSG:4326")
        layer = QgsProject.instance().mapLayersByName("new")[0]
        areas = sorted(f.geometry().area() for f in layer.getFeatures())
        self.assertAlmostEqual(areas[0], 100)
        self.assertAlmostEqual(areas[1], 111.3 * 110.6 / 2, delta=30)
        self.use("edit_geometry", layer="new", id=1, geometry=SQUARE.replace("500010", "500020"))
        self.assertAlmostEqual(layer.getFeature(1).geometry().area(), 200)
        bow_tie = "POLYGON((0 0,10 10,10 0,0 10,0 0))"
        for feature in ({"geometry": "POINT(0 0)"}, {"geometry": bow_tie}, {"geometry": "nonsense"},
                        {"geometry": SQUARE, "attributes": {"a": "many"}}, {"attributes": {"b": 1}}):
            with self.subTest(str(feature)), self.assertRaises(Refused):
                self.use("add_features", layer="new", features=[feature])
        self.assertEqual(layer.featureCount(), 2)

    def test_a_geometry_is_an_object_or_text(self):
        self.use("create_layer", name="shapes", geometry="polygon", file="shapes.gpkg")
        for wrong in (5, True, [500000, 9900000]):
            with self.subTest(wrong):
                with self.assertRaisesRegex(Refused, "geometry must be of type object or string"):
                    self.use("add_features", None, layer="shapes", features=[{"geometry": wrong}])
        with self.assertRaisesRegex(Refused, "geometry must be of type object or string"):
            self.use("edit_geometry", None, layer="shapes", id=1, geometry=None)
        self.use("add_features", layer="shapes", features=[{"geometry": None}])  # a row without geometry, as before
        self.assertEqual(QgsProject.instance().mapLayersByName("shapes")[0].featureCount(), 1)

    def test_layer_add_only_from_allowed_folders(self):
        path = policy.output_dir() / "points.csv"
        path.write_text("x,y\n1,2\n")
        self.assertEqual(self.use("layer_add", file=str(path))["name"], "points")
        outside = env.TMP / "outside.csv"
        outside.write_text("x,y\n1,2\n")
        with self.assertRaisesRegex(Refused, "outside the folders"):
            self.use("layer_add", file=str(outside))


class Processing(Bed):
    def test_a_layer_in_degrees_comes_with_the_metric_system_to_use(self):
        layer = env.vector("Point", ["POINT(117 -0.9)"], "n:integer", [[1]], crs="EPSG:4326", name="geographic")
        QgsProject.instance().addMapLayers([layer, QgsVectorLayer("Point?crs=EPSG:4326", "empty", "memory")])
        self.assertEqual(self.use("layer_info", layer="geographic")["metric_crs"], "EPSG:32750")
        self.assertNotIn("metric_crs", self.use("layer_info", layer="empty"))
        self.assertNotIn("metric_crs", self.use("layer_info", layer="trees"))

    def test_the_method_comes_with_the_result_and_is_not_changed_in_silence(self):
        first = self.use("processing_run", algorithm="forestry:treevolume",
                         parameters={"INPUT": "trees", "DBH": "dbh", "HEIGHT": "dbh"})
        method = first["method"]
        # Every value with its unit, once: this goes to the model again with every later step of the conversation.
        self.assertEqual(set(method), {"name", "quantity", "values", "chosen_by_assistant", "assumptions"})
        self.assertEqual((method["quantity"], method["values"]["Form factor"]), ("volume", 0.7))
        self.assertEqual(method["chosen_by_assistant"], ["DBH (cm)", "Height (m)"])
        self.assertIn("Height (m): dbh\n", methods.lines(method))
        self.assertTrue(method["assumptions"])
        self.assertIn("chose", self.seen[0].lower(), "a value that is not the default is pointed out")
        self.seen.clear()
        self.use("processing_run", algorithm="forestry:treevolume",
                 parameters={"INPUT": "trees", "DBH": "dbh", "HEIGHT": "dbh", "FORM": 0.5})
        self.assertIn("differs from the one used before", self.seen[0])

    def test_a_confirmed_method_and_the_permission_to_run_are_separate(self):
        volume = {"algorithm": "forestry:treevolume", "parameters": {"INPUT": "trees", "DBH": "dbh", "HEIGHT": "dbh"}}
        self.use("processing_run", "session", **volume)
        first = self.asked[0]
        self.assertEqual((first.method, first.allowed, "session" in first.choices), (True, False, True))
        self.use("processing_run", None, **volume)  # the same run again: nothing to allow, nothing to confirm
        self.asked.clear()
        self.use("processing_run", "session", algorithm="forestry:treevolume",
                 parameters={**volume["parameters"], "FORM": 0.5})
        changed = self.asked[0]  # running stays allowed, the other method does not
        self.assertEqual((changed.method, changed.allowed, changed.choices), (True, True, ("once",)))
        self.use("processing_run", None, algorithm="forestry:treevolume",
                 parameters={**volume["parameters"], "FORM": 0.5, "OUTPUT": "again.gpkg"})  # only the output differs
        other = self.trees.clone()
        other.setName("other trees")
        QgsProject.instance().addMapLayer(other)
        self.asked.clear()
        self.use("processing_run", algorithm="forestry:treevolume",
                 parameters={**volume["parameters"], "FORM": 0.5, "INPUT": "other trees"})
        self.assertEqual((self.asked[0].method, self.asked[0].allowed), (True, True), "another input layer")
        self.gateway.stop()
        self.asked.clear()
        self.use("processing_run", algorithm="forestry:treevolume",
                 parameters={**volume["parameters"], "FORM": 0.5, "INPUT": "other trees"})
        self.assertEqual((self.asked[0].method, self.asked[0].allowed), (True, False), "nothing survives Stop all work")

    def test_a_method_is_confirmed_before_it_is_first_used(self):
        registry = QgsApplication.processingRegistry()
        for name, (_, parameters, _) in methods.METHODS.items():
            algorithm = registry.algorithmById(name)
            self.assertEqual([p for p in parameters if not algorithm.parameterDefinition(p)], [], name)
            found = methods.method(algorithm, {})  # defaults only: still not a choice of the user
            self.assertIn("Confirm", "".join(methods.notes(found, None)), name)
            self.assertEqual(methods.notes(found, found), [], name)
        self.assertLessEqual({"forestry:sampleplots", "forestry:slopeclasses", "forestry:erosionrisk",
                              "forestry:treedetection"}, set(methods.METHODS))

    def test_search_and_info(self):
        found = self.use("processing_search", None, query="buffer")
        self.assertIn("native:buffer", [a["id"] for a in found["algorithms"]])
        self.assertEqual(self.use("processing_search", None, query="execute sql")["algorithms"], [])
        info = self.use("processing_algorithm_info", None, algorithm="forestry:treedetection")
        self.assertTrue(info["allowed"])
        kinds = {p["name"]: p for p in info["parameters"]}
        self.assertEqual(kinds["PROFILE"]["options"][0], "Natural forest")
        self.assertIn("trees", self.use("forestry_tools", None)["topics"])
        with self.assertRaisesRegex(Refused, "The topics are: .*trees"):
            self.use("forestry_tools", None, topic="nothing")

    def test_info_says_when_the_mode_does_not_let_it_run(self):
        policy.set_setting("read_only", True)
        info = self.use("processing_algorithm_info", None, algorithm="native:buffer")
        self.assertFalse(info["allowed"])
        self.assertIn("read only", info["reason"].lower())

    def test_run_adds_a_layer(self):
        out = self.use("processing_run", algorithm="native:buffer",
                       parameters={"INPUT": "trees", "DISTANCE": 5, "OUTPUT": "buffers.gpkg"})
        self.assertEqual(out["status"], "finished", out)
        self.assertIn("Input layer: trees", self.seen[-2])
        self.assertIn("buffers", self.seen[-1])
        layer = QgsProject.instance().mapLayer(out["results"]["OUTPUT"]["layer"])
        self.assertEqual(layer.featureCount(), 30)
        self.assertTrue((policy.output_dir() / "buffers.gpkg").exists())
        self.assertEqual(self.use("processing_history")["runs"][0]["run"], out["run"])
        entry = QgsGui.historyProviderRegistry().queryEntries(providerId="processing")[-1].entry
        self.assertEqual((entry["algorithm_id"], entry["client"]), ("native:buffer", "test"))
        self.assertIn("native:buffer", entry["python_command"])
        with self.assertRaises(Refused):
            self.use("processing_status", None, client="someone else", run=out["run"])

    def test_our_algorithm_with_numbers_in_the_result(self):
        path, truth = env.orthophoto([(10, 10), (20, 20), (10, 22)], 6.5, (30, 30))
        QgsProject.instance().addMapLayer(QgsRasterLayer(path, "photo"))
        out = self.use("processing_run", algorithm="forestry:treedetection", parameters={"INPUT": "photo", "PROFILE": 1})
        self.assertEqual((out["status"], out["results"]["COUNT"]), ("finished", 3), out)

    def test_cancel(self):
        big = env.raster(np.random.default_rng(0).random((3000, 3000)).astype(np.float32))
        QgsProject.instance().addMapLayer(QgsRasterLayer(big, "big"))
        out = self.use("processing_run", algorithm="native:rasterlayerzonalstats", wait_seconds=0,
                       parameters={"INPUT": "big", "ZONES": "big"})
        self.assertEqual(out["status"], "running")
        self.use("processing_cancel", run=out["run"])
        until = time.time() + 20
        while self.use("processing_status", run=out["run"])["status"] == "running" and time.time() < until:
            time.sleep(0.05)
        self.assertEqual(self.use("processing_status", run=out["run"])["status"], "cancelled")

    def test_dangerous_runs_are_refused_before_anyone_is_asked(self):
        for name, parameters in (("native:executesql", {}), ("gdal:rastercalculator", {}), ("nope:nope", {}),
                                 ("native:buffer", {"INPUT": "C:/Windows/win.ini"}),
                                 ("native:buffer", {"INPUT": "trees", "OUTPUT": "C:/x.gpkg"})):
            with self.subTest(name), self.assertRaises(Refused):
                self.use("processing_run", None, algorithm=name, parameters=parameters)


if __name__ == "__main__":
    unittest.main()
