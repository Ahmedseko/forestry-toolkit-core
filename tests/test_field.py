"""Field data tools: coordinates printed on photos, coordinate fields, GPX export and the field database."""
import unittest
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr

from tests import env
import processing
from qgis.core import (NULL, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                       QgsProcessingException, QgsProject, QgsVectorLayer, QgsVectorLayerUtils)
from qgis.PyQt.QtCore import QDateTime
from forestry_toolkit import i18n
from forestry_toolkit.algorithms import field
from forestry_toolkit.core import photos

WGS84 = "EPSG:4326"
LAT, LON = -2.123456, 113.654321


class PrintedCoordinates(unittest.TestCase):
    def check(self, text, lat=LAT, lon=LON, doubt="", crs="", delta=1.5e-6):
        with self.subTest(text):
            found = photos.coordinates(text, crs)
            self.assertIsNotNone(found)
            self.assertAlmostEqual(found["lat"], lat, delta=delta)
            self.assertAlmostEqual(found["lon"], lon, delta=delta)
            self.assertIn(doubt, found["doubt"]) if doubt else self.assertEqual(found["doubt"], "")

    def test_decimal_degrees(self):
        for text in ("Lat -2.123456° Long 113.654321°", "Latitude: -2.123456\nLongitude: 113.654321",
                     "Jl. Raya No 12, Block 7\nLat −2.123456º Lng 113.654321º\n12/05/25 10:14 AM GMT +07:00",
                     "-2.123456, 113.654321", "113.654321 -2.123456", "2.123456°S 113.654321°E",
                     "S 2.123456 E 113.654321", "2,123456° LS, 113,654321° BT", "Lintang -2,123456 Bujur 113,654321",
                     "2. 123456 S 113. 654321 E"):
            self.check(text)
        self.check("1,234567° LU 101,234567° BT", 1.234567, 101.234567)
        self.check("37.774900° N, 122.419400° W", 37.7749, -122.4194)

    def test_degrees_minutes_seconds(self):
        lat, lon = -(2 + 7 / 60 + 24.4 / 3600), 113 + 39 / 60 + 15.6 / 3600
        for text in ("2°07'24.4\"S 113°39'15.6\"E", "2° 7' 24,4\" S, 113° 39' 15,6\" E", "S2°07’24.4” E113°39’15.6”",
                     "2°07'24.4''LS 113°39'15.6''BT"):
            self.check(text, lat, lon)
        self.check("S 2° 07.407'  E 113° 39.259'", -(2 + 7.407 / 60), 113 + 39.259 / 60)
        self.check("S 2° 07.407\" E 113° 39.259?", -(2 + 7.407 / 60), 113 + 39.259 / 60)  # signs read wrongly

    def test_utm(self):
        move = QgsCoordinateTransform(QgsCoordinateReferenceSystem(WGS84), QgsCoordinateReferenceSystem("EPSG:32749"),
                                      QgsProject.instance())
        place = move.transform(QgsPointXY(LON, LAT))
        x, y = round(place.x()), round(place.y())
        for text in (f"49M {x} {y}", f"49 M {x} mE {y} mN", f"UTM 49S E: {x} N: {y}", f"49M {x}.4, {y}.2"):
            self.check(text, delta=1e-5)
        self.check(f"{x} {y}", crs="EPSG:32749", delta=1e-5)
        self.assertIsNone(photos.coordinates(f"{x} {y}"), "without a zone there is no position")
        self.check(f"49N {x} {y}", delta=1e-5, doubt="zone letter")  # this northing only exists in the south
        self.check("48N 500000 2212150", 20.0056, 105, delta=1e-3)  # N for north, not the band of 0 to 8 degrees

    def test_what_needs_a_look_is_marked(self):
        self.check("45.123456, 7.654321", 45.123456, 7.654321, doubt="taken as latitude")
        self.check("2.123456 S 113.654321", doubt="only one")
        self.check("Altitude 45.123 m Lat -2.123456", LAT, 45.123, doubt="only one")
        self.check("Altitude 45.123 m\nLat -2.123456\nLong 113.654321")  # the labelled pair wins

    def test_what_is_not_a_position(self):
        for text in ("", "24/03/25 12:36 AM GMT +07:00\nElevation: 191.5±8 m Accuracy 4.2 m", "0.000000, 0.000000",
                     "Lat 95.123456 Long 113.654321", "2°75'10\"S 113°39'15\"E", "-2.123456", "7°07'39\"S 110.972444"):
            with self.subTest(text):
                self.assertIsNone(photos.coordinates(text))


def printed(path, lines, corner=(60, 700), ink="white", panel=(0, 0, 0, 150), size=44, turn=None):
    """A photo of 1600 x 1200 pixels with noise as scenery and text on a panel, as camera apps make it."""
    from PIL import Image, ImageDraw, ImageFont
    noise = np.random.default_rng(3).normal(110, 25, (300, 400, 3)).clip(0, 255).astype(np.uint8)
    image = Image.fromarray(noise).resize((1600, 1200)).convert("RGBA")
    if lines:
        layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw, font = ImageDraw.Draw(layer), ImageFont.load_default(size)
        x0, y0, x1, y1 = draw.multiline_textbbox(corner, "\n".join(lines), font=font, spacing=18)
        draw.rectangle((x0 - 25, y0 - 25, x1 + 25, y1 + 25), fill=panel)
        draw.multiline_text(corner, "\n".join(lines), font=font, fill=ink, spacing=18)
        image = Image.alpha_composite(image, layer)
    exif = Image.Exif()
    if turn:  # stored lying on its side, with the note that says how to turn it
        image, exif[0x0112] = image.transpose(Image.Transpose.ROTATE_90), 6
    image.convert("RGB").save(path, quality=88, exif=exif)


def has_tesseract():
    try:
        import PIL.ImageFont  # noqa: F401
        return bool(photos.find_tesseract())
    except (ImportError, ValueError):
        return False


@unittest.skipUnless(has_tesseract(), "needs Tesseract and Pillow")
class PhotoOcr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = env.TMP / "foto lapangan é"
        cls.folder.mkdir()
        printed(cls.folder / "a.jpg", ["Desa Tumbang Nusa, Pulang Pisau", "Lat -2.123456° Long 113.654321°",
                                       "12/05/25 10:14 AM GMT +07:00"])
        printed(cls.folder / "b.jpg", ["-2.123556, 113.654421", "Block 7"], corner=(60, 80), turn=True)
        printed(cls.folder / "c.png", ["Lat -2.123656", "Long 113.654521"], ink="black", panel=(255, 255, 255, 235))
        printed(cls.folder / "far.jpg", ["Lat 2.123456 Long 113.654321"])
        printed(cls.folder / "none.jpg", [])
        (cls.folder / "broken.jpg").write_bytes(b"this is not a photo")
        cls.out, cls.log = env.run("photoocr", FOLDER=str(cls.folder))
        cls.rows = {Path(r["photo"]).name: r for r in env.rows(cls.out["OUTPUT"])}
        cls.places = {Path(f["photo"]).name: f.geometry().asPoint() for f in cls.out["OUTPUT"].getFeatures()}

    def test_positions(self):
        for name, lat, lon in (("a.jpg", LAT, LON), ("b.jpg", LAT - 0.0001, LON + 0.0001),
                               ("c.png", LAT - 0.0002, LON + 0.0002)):
            with self.subTest(name):
                self.assertAlmostEqual(self.places[name].y(), lat, places=6)
                self.assertAlmostEqual(self.places[name].x(), lon, places=6)
        self.assertEqual(self.out["OUTPUT"].crs().authid(), WGS84)
        self.assertIn("Pulang Pisau", self.rows["a.jpg"]["text"])
        self.assertFalse(self.rows["a.jpg"]["check"], self.rows["a.jpg"]["reason"])

    def test_a_point_far_from_the_others_is_marked(self):
        self.assertTrue(self.rows["far.jpg"]["check"])
        self.assertIn("far from the other photos", self.rows["far.jpg"]["reason"])

    def test_photos_without_a_position_are_listed(self):
        failed = {Path(r["photo"]).name: r["reason"] for r in env.rows(self.out["FAILED"])}
        self.assertEqual(sorted(failed), ["broken.jpg", "none.jpg"])
        self.assertIn("not a readable image", failed["broken.jpg"])
        self.assertIn("no text", failed["none.jpg"])
        self.assertEqual((self.out["COUNT"], self.out["FAILED_COUNT"]), (4, 2))

    def test_the_layer_shows_the_photo(self):
        layer = self.out["OUTPUT"].clone()
        field.ocr_style(layer)
        self.assertEqual(layer.editorWidgetSetup(layer.fields().indexFromName("photo")).type(), "ExternalResource")
        self.assertIn('"photo"', layer.mapTipTemplate())

    def test_only_tesseract_can_be_started(self):
        with self.assertRaisesRegex(QgsProcessingException, "not the Tesseract program"):
            env.run("photoocr", FOLDER=str(self.folder), TESSERACT=str(self.folder / "a.jpg"))
        self.assertEqual(field.PhotoOcr.LOCKED, ("TESSERACT",))


class PhotoFolder(unittest.TestCase):
    def test_empty_folder(self):
        (env.TMP / "no photos").mkdir(exist_ok=True)
        with self.assertRaisesRegex(QgsProcessingException, "no photos"):
            env.run("photoocr", FOLDER=str(env.TMP / "no photos"))


class CoordinateFields(unittest.TestCase):
    def test_known_place(self):
        # The CN Tower, the example of the Wikipedia article on UTM: zone 17, 630084 m east, 4833438 m north.
        lon, lat = -(79 + 23 / 60 + 13.7 / 3600), 43 + 38 / 60 + 33.24 / 3600
        out, _ = env.run("coordinatefields", INPUT=env.vector("Point", [f"POINT({lon} {lat})"], crs=WGS84))
        row = env.rows(out["OUTPUT"])[0]
        self.assertEqual((row["utm_zone"], row["epsg"]), ("17N", 32617))
        self.assertAlmostEqual(row["easting"], 630084, delta=1)
        self.assertAlmostEqual(row["northing"], 4833438, delta=1)
        self.assertEqual((row["lat_dms"], row["lon_dms"]), ("43°38'33.24\"N", "79°23'13.70\"W"))
        self.assertAlmostEqual(row["lon"], lon, places=7)
        self.assertAlmostEqual(row["lat"], lat, places=7)

    def test_centre_of_the_shape_and_own_fields_stay(self):
        layer = env.vector("Polygon", ["POLYGON((499900 9999800, 500100 9999800, 500100 10000000, 499900 10000000, "
                                       "499900 9999800))", None], "lon:string,plot:integer", [("mine", 7), ("no", 8)])
        out, log = env.run("coordinatefields", INPUT=layer)
        first, second = env.rows(out["OUTPUT"])
        self.assertEqual((first["lon"], first["plot"], first["utm_zone"]), ("mine", 7, "50S"))
        self.assertAlmostEqual(first["lon_2"], 117, places=9)
        self.assertAlmostEqual(first["easting"], 500000, places=2)
        self.assertAlmostEqual(first["northing"], 9999900, places=2)
        self.assertEqual((second["plot"], second["easting"]), (8, NULL))
        self.assertEqual(out["OUTPUT"].crs().authid(), env.UTM)
        self.assertAlmostEqual(next(out["OUTPUT"].getFeatures()).geometry().area(), 40000, places=3)
        self.assertIn("1 features have no geometry", log.text)

    def test_outside_utm(self):
        out, log = env.run("coordinatefields", INPUT=env.vector("Point", ["POINT(20 85)"], crs=WGS84))
        row = env.rows(out["OUTPUT"])[0]
        self.assertEqual((row["lat"], row["utm_zone"], row["easting"]), (85, NULL, NULL))
        self.assertIn("UTM", log.text)

    def test_empty_layer_and_no_crs(self):
        out, _ = env.run("coordinatefields", INPUT=env.vector("Point", []))
        self.assertEqual(out["OUTPUT"].featureCount(), 0)
        bare = env.vector("Point", ["POINT(1 1)"])
        bare.setCrs(QgsCoordinateReferenceSystem())
        with self.assertRaisesRegex(QgsProcessingException, "coordinate reference system"):
            env.run("coordinatefields", INPUT=bare)


class ImportGpx(unittest.TestCase):
    def read(self, xml, **kwargs):
        path = env.TMP / "patrol é.gpx"
        source = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                  '<gpx version="1.1" creator="tests" xmlns="http://www.topografix.com/GPX/1/1">'
                  + xml + '</gpx>')
        path.write_text(source, encoding="utf-8")
        try:
            return env.run("importgpx", INPUT=str(path), **kwargs)
        finally:
            self.assertEqual(path.read_text(encoding="utf-8"), source)

    def test_separate_segments_and_quality_flags(self):
        out, log = self.read(
            '<trk><name>Patrol &amp; survey</name>'
            '<trkseg><trkpt lat="0" lon="117"/><trkpt lat="0" lon="117.001"/></trkseg>'
            '<trkseg><trkpt lat="0" lon="118"/><trkpt lat="0" lon="118"/><trkpt lat="0" lon="118.0001"/></trkseg>'
            '<trkseg><trkpt lat="0" lon="119"/><trkpt lat="0" lon="119"/></trkseg></trk>'
            '<trk><trkseg><trkpt lat="0" lon="120"/><trkpt lat="0" lon="120.0001"/></trkseg></trk>',
            MAX_STEP=100)
        layer = out["OUTPUT"]
        self.assertEqual(layer.crs().authid(), WGS84)
        first, second, third = env.rows(layer)
        self.assertEqual((first["track"], first["segment"], first["name"]), (1, 1, "Patrol & survey"))
        self.assertEqual((second["track"], second["segment"], second["fixes"], second["repeats"]), (1, 2, 3, 1))
        self.assertEqual((third["track"], third["segment"]), (2, 1))
        self.assertEqual([row["check"] for row in (first, second, third)], [True, True, False])
        self.assertAlmostEqual(first["length_m"], 111.31949, places=4)
        self.assertAlmostEqual(second["max_step_m"], 11.13195, places=4)
        self.assertAlmostEqual(second["length_m"], second["max_step_m"])
        self.assertIn("Skipped 1", log.text)

    def test_loaded_layer_has_headings_and_rounded_display(self):
        path = env.TMP / "one.gpx"
        path.write_text('<gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
                        '<trkpt lat="0" lon="117"/><trkpt lat="0" lon="117.001"/></trkseg></trk></gpx>', "utf-8")
        QgsProject.instance().clear()  # other tests may leave layers
        self.addCleanup(QgsProject.instance().clear)
        processing.runAndLoadResults("forestry:importgpx", {"INPUT": str(path), "OUTPUT": "TEMPORARY_OUTPUT"})
        layer, = QgsProject.instance().mapLayers().values()
        column = layer.fields().indexOf("length_m")
        self.assertEqual((layer.fields()[column].name(), layer.attributeDisplayName(column)),
                         ("length_m", "Length (m)"))
        value = next(layer.getFeatures())["length_m"]
        self.assertNotEqual(value, round(value, 2), "the stored value keeps its decimals")
        setup = layer.editorWidgetSetup(column)
        shown = QgsApplication.fieldFormatterRegistry().fieldFormatter(setup.type()).representValue(
            layer, column, setup.config(), None, value)
        self.assertRegex(shown, r"^111[.,]32$")

    def test_export_round_trip(self):
        layer = env.vector("LineString", ["LINESTRING(500000 9900000, 500100 9900000)"])
        export, _ = env.run("exportgpx", INPUT=layer)
        result, _ = env.run("importgpx", INPUT=export["OUTPUT"])
        row = env.rows(result["OUTPUT"])[0]
        self.assertFalse(row["check"])
        self.assertAlmostEqual(row["length_m"], 100.04, places=2)

    def test_bad_tracks_and_non_tracks(self):
        for body, reason in [
            ('<wpt lat="1" lon="2"/>', "No recorded"),
            ('<trk><trkseg><trkpt lat="92" lon="0"/><trkpt lat="0" lon="0"/></trkseg></trk>', "invalid WGS 84"),
            ('<trk><trkseg><trkpt lat="0" lon="-179"/><trkpt lat="0" lon="179"/></trkseg></trk>', "antimeridian")
        ]:
            with self.subTest(reason), self.assertRaisesRegex(QgsProcessingException, reason):
                self.read(body)


class ExportGpx(unittest.TestCase):
    def read(self, out, name):
        """[(attributes, [points])] of one layer of a GPX file, read by GDAL."""
        data = gdal.OpenEx(out["OUTPUT"], gdal.OF_VECTOR, allowed_drivers=["GPX"])
        rows = []
        for feature in data.GetLayerByName(name):
            shape = feature.GetGeometryRef()
            parts = [shape] if shape.GetPointCount() else [shape.GetGeometryRef(i)
                                                           for i in range(shape.GetGeometryCount())]
            rows.append((feature.items(), [p for part in parts for p in part.GetPoints()]))
        return rows

    def test_points_go_out_and_come_back(self):
        layer = env.vector("PointZ", ["POINT Z(500000 9999900 41.5)", "POINT Z(500010 9999900 42)", None],
                           "tag:double,note:string,day:date", [(12.0, 'Ulin <big> & "old"', None),
                                                               (13.5, "a\x0bb", QDateTime(2026, 3, 4, 5, 6).date()),
                                                               (14, "", None)])
        out, _ = env.run("exportgpx", INPUT=layer, NAME="tag", DESCRIPTION="note")
        first, second = self.read(out, "waypoints")
        self.assertEqual((first[0]["name"], first[0]["desc"], first[0]["ele"]), ("12", 'Ulin <big> & "old"', 41.5))
        self.assertEqual((second[0]["name"], second[0]["desc"]), ("13.5", "ab"))
        back = QgsCoordinateTransform(QgsCoordinateReferenceSystem(WGS84), QgsCoordinateReferenceSystem(env.UTM),
                                      QgsProject.instance()).transform(QgsPointXY(*second[1][0][:2]))
        self.assertLess(back.distance(QgsPointXY(500010, 9999900)), 0.01)
        out, _ = env.run("exportgpx", INPUT=layer, NAME="day")
        self.assertEqual([r[0]["name"] for r in self.read(out, "waypoints")], ["1", "2026-03-04"])

    def test_outlines_and_holes_become_tracks(self):
        layer = env.vector("Polygon", ["POLYGON((0 0, 0 1, 1 1, 0 0), (0.2 0.4, 0.2 0.6, 0.4 0.6, 0.2 0.4))"],
                           "name:string", [("Petak 7",)], crs=WGS84)
        out, _ = env.run("exportgpx", INPUT=layer, NAME="name")
        tracks = self.read(out, "tracks")
        self.assertEqual([t[0]["name"] for t in tracks], ["Petak 7", "Petak 7"])
        self.assertEqual([p[:2] for p in tracks[1][1]], [(0.2, 0.4), (0.2, 0.6), (0.4, 0.6), (0.2, 0.4)])
        out, _ = env.run("exportgpx", INPUT=layer, NAME="name", LINES=1)
        self.assertEqual((len(self.read(out, "tracks")), len(self.read(out, "routes"))), (0, 2))

    def test_long_lines_are_split_without_a_gap(self):
        line = "LINESTRING(" + ",".join(f"{i} 0" for i in range(10)) + ")"
        layer = env.vector("LineString", [line, "LINESTRING(0 5, 1 5)"], "name:string", [("trail",), ("short",)],
                           crs=WGS84)
        out, log = env.run("exportgpx", INPUT=layer, NAME="name", LIMIT=4)
        tracks = self.read(out, "tracks")
        self.assertEqual([t[0]["name"] for t in tracks], ["trail (1/3)", "trail (2/3)", "trail (3/3)", "short"])
        self.assertEqual([[p[0] for p in t[1]] for t in tracks[:3]], [[0, 1, 2, 3], [3, 4, 5, 6], [6, 7, 8, 9]])
        self.assertIn("1 lines were split", log.text)

    def test_warning_about_receivers(self):
        line = "LINESTRING(" + ",".join(f"{i / 1000} 0" for i in range(300)) + ")"
        layer = env.vector("LineString", [line], crs=WGS84)
        self.assertNotIn("receivers", env.run("exportgpx", INPUT=layer)[1].text)
        self.assertIn("250", env.run("exportgpx", INPUT=layer, LINES=1)[1].text)

    def test_nothing_to_write(self):
        with self.assertRaisesRegex(QgsProcessingException, "no features"):
            env.run("exportgpx", INPUT=env.vector("Point", []))


class FieldDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, _ = env.run("fielddatabase", SPECIES="Shorea leprosula\n\n Eusideroxylon zwageri \n")
        cls.path = cls.out["OUTPUT"]

    def layer(self, name):
        layer = QgsVectorLayer(f"{self.path}|layername={name}", name, "ogr")
        self.assertTrue(layer.isValid(), name)
        return layer

    def widget(self, layer, name):
        return layer.editorWidgetSetup(layer.fields().indexFromName(name))

    def test_layers_types_and_value_lists_are_in_the_file(self):
        data = gdal.OpenEx(self.path, gdal.OF_VECTOR)
        shapes = {name: data.GetLayerByName(name).GetGeomType() for name in ("plots", "trees", "observations", "tracks")}
        self.assertEqual(shapes, {"plots": ogr.wkbPoint, "trees": ogr.wkbPoint, "observations": ogr.wkbPoint,
                                  "tracks": ogr.wkbLineString})
        trees = data.GetLayerByName("trees").GetLayerDefn()
        kinds = {trees.GetFieldDefn(i).GetName(): trees.GetFieldDefn(i) for i in range(trees.GetFieldCount())}
        self.assertEqual(kinds["dbh_cm"].GetType(), ogr.OFTReal)
        self.assertEqual(kinds["time"].GetType(), ogr.OFTDateTime)
        self.assertEqual(kinds["species"].GetDomainName(), "species")
        self.assertEqual(sorted(data.GetFieldDomain("species").GetEnumeration()),
                         ["Eusideroxylon zwageri", "Shorea leprosula"])
        self.assertIn("alive", data.GetFieldDomain("status").GetEnumeration())

    def test_forms_open_ready_to_use(self):
        trees = self.layer("trees")
        self.assertEqual(self.widget(trees, "species").type(), "ValueMap")
        self.assertEqual(self.widget(trees, "species").config()["map"][1],
                         {"Eusideroxylon zwageri": "Eusideroxylon zwageri"})
        self.assertEqual(self.widget(trees, "uuid").type(), "Hidden")
        self.assertEqual(self.widget(trees, "photo").config()["RelativeStorage"], 1)
        # The only widgets that both QField and Mergin Maps list in their documentation.
        both = {"TextEdit", "Range", "DateTime", "ValueMap", "ExternalResource", "Hidden"}
        for name in field.LAYERS:
            layer = self.layer(name)
            for column in layer.fields():
                self.assertIn(self.widget(layer, column.name()).type(), both, f"{name}.{column.name()}")
                self.assertTrue(column.name() == "fid" or column.alias(), f"{name}.{column.name()} has no label")

    def test_a_new_tree_gets_its_defaults_and_is_saved(self):
        trees = self.layer("trees")
        self.assertTrue(trees.startEditing())
        tree = QgsVectorLayerUtils.createFeature(trees)
        self.assertEqual(len(tree["uuid"]), 38)
        self.assertLess(abs(tree["time"].secsTo(QDateTime.currentDateTime())), 60)
        self.assertEqual(tree["accuracy_m"], NULL)
        tree["species"], tree["dbh_cm"] = "Shorea leprosula", 41.5
        self.assertTrue(trees.addFeature(tree) and trees.commitChanges(), trees.commitErrors())
        self.assertEqual([r["dbh_cm"] for r in env.rows(self.layer("trees"))], [41.5])

    def test_field_data_is_never_overwritten(self):
        before = Path(self.path).stat().st_size
        with self.assertRaisesRegex(QgsProcessingException, "exists already"):
            env.run("fielddatabase", OUTPUT=self.path)
        self.assertEqual(Path(self.path).stat().st_size, before)

    def test_free_species_and_other_crs(self):
        path = str(env.TMP / "utm.gpkg")
        env.run("fielddatabase", OUTPUT=path, CRS=env.crs(env.UTM))
        layer = QgsVectorLayer(f"{path}|layername=trees", "trees", "ogr")
        self.assertEqual(self.widget(layer, "species").type(), "TextEdit")
        self.assertEqual(layer.crs().authid(), env.UTM)

    def test_labels_are_translated(self):
        known = i18n.load("id")
        texts = [label for *_, fields in field.LAYERS.values() for _, label, _ in fields]
        texts += [label for options in field.CHOICES.values() for label in options.values()]
        self.assertEqual([t for t in texts if t not in known], [])


class NativeTools(unittest.TestCase):
    def test_import_of_geotagged_photos_is_in_qgis(self):
        """No tool of our own for that: QGIS makes the points and sets the photo form, see docs of native:importphotos."""
        tool = QgsApplication.processingRegistry().algorithmById("native:importphotos")
        self.assertEqual([o.name() for o in tool.outputDefinitions()], ["OUTPUT", "INVALID"])


if __name__ == "__main__":
    unittest.main()
