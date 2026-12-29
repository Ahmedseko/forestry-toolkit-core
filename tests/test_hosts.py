"""The RustGIS host (hosts/rustgis) speaks its JSON line protocol, reuses core/ and needs no QGIS."""
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "hosts" / "rustgis"
FOREST, GRAVEL = (80, 100, 78), (190, 165, 140)  # ExG 42 and 0
UTM = (500000.0, 9900000.0, 32750)  # west, north, EPSG: near 117 E, 0.9 S
DEGREES = (117.0, -0.9, 4326)


def read_manifest():
    return json.loads((HOST / "plugin.json").read_text(encoding="utf-8"))


def ask(folder=HOST, tool="narrow-tracks", layers=None, lang="en", **params):
    request = {"abi": 1, "kind": "tool", "id": tool, "lang": lang, "params": params, "layers": layers or {}}
    done = subprocess.run([sys.executable, "main.py"], cwd=folder, input=json.dumps(request) + "\n",
                          capture_output=True, text=True, timeout=120)
    return json.loads(done.stdout.strip().splitlines()[-1])


class Manifest(unittest.TestCase):
    def test_every_text_shown_while_running_has_its_indonesian(self):
        code = (HOST / "main.py").read_text(encoding="utf-8")
        texts = re.findall(r'\btr\(\s*"((?:[^"\\]|\\.)*)"', code)
        self.assertGreater(len(texts), 10)
        known = read_manifest()["i18n"]["id"]
        self.assertEqual([t for t in texts if t not in known], [])
        for english, indonesian in known.items():
            self.assertEqual(sorted(re.findall(r"{\w+}", english)), sorted(re.findall(r"{\w+}", indonesian)), english)

    def test_it_asks_only_for_the_file_permission_and_pins_its_packages(self):
        manifest = read_manifest()
        self.assertEqual((manifest["runtime"], manifest["permissions"]), ("process", ["files"]))
        self.assertEqual([t["id"] for t in manifest["tools"]], ["count-trees", "narrow-tracks", "plantation-rows"])
        self.assertEqual(manifest["run"], ["python", "main.py"])
        requirements = (HOST / manifest["python"]["requirements"]).read_text(encoding="utf-8").split("\n")
        for line in filter(lambda v: v and not v.startswith("#"), requirements):
            self.assertRegex(line, r"^[a-z0-9-]+==[0-9.]+$")


@unittest.skipUnless(importlib.util.find_spec("rasterio"), "needs rasterio, the raster reader of the RustGIS host")
class RustGis(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def image(self, rectangles, px=1.0, frame=UTM, size=(300, 200)):
        """Forest with coloured rectangles (x0, y0, x1, y1 in metres from the top left) as a GeoTIFF."""
        import numpy as np
        import rasterio

        image = np.empty((3, round(size[1] / px), round(size[0] / px)), np.float32)
        for x0, y0, x1, y1, colour in [(0, 0, *size, FOREST), *rectangles]:
            image[:, round(y0 / px):round(y1 / px), round(x0 / px):round(x1 / px)] = np.reshape(colour, (3, 1, 1))
        rng = np.random.default_rng(5)
        image += rng.normal(0, 4, image.shape) + rng.normal(0, 8, image.shape[1:])
        west, north, epsg = frame
        step = px / 111000 if epsg == 4326 else px
        path = self.folder / "photo.tif"
        with rasterio.open(path, "w", driver="GTiff", width=image.shape[2], height=image.shape[1], count=3,
                           dtype="uint8", crs=f"EPSG:{epsg}" if epsg else None,
                           transform=rasterio.transform.from_origin(west, north, step, step)) as out:
            out.write(np.clip(image, 1, 239).astype(np.uint8))
        return str(path)

    def check_track(self, answer, lon, lat):
        self.assertIn("ok", answer)
        (layer,) = answer["ok"]["layers"]
        (feature,) = layer["geojson"]["features"]
        self.assertAlmostEqual(feature["properties"]["length_m"], 290, delta=20)
        for x, y in feature["geometry"]["coordinates"]:
            self.assertAlmostEqual(x, lon, delta=0.01)
            self.assertAlmostEqual(y, lat, delta=0.01)

    def test_a_track_comes_back_as_a_line_in_longitude_and_latitude(self):
        self.check_track(ask(image=self.image([(0, 60, 300, 63, GRAVEL)])), 117.0, -0.905)

    def test_fine_pixels_are_averaged_to_one_metre_first(self):
        self.check_track(ask(image=self.image([(0, 60, 300, 63, GRAVEL)], px=0.25)), 117.0, -0.905)

    def test_the_working_pixels_are_one_metre_and_inside_the_image(self):
        import rasterio

        spec = importlib.util.spec_from_file_location("rustgis_host", HOST / "main.py")
        host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(host)
        host.say = lambda message: None
        with rasterio.open(self.image([], px=0.3, size=(100.2, 60.0))) as src:  # 334 x 200 pixels of 0.3 m
            mask, (_, _, step_x, step_y), metres = host.track_mask(src, 10.0)
        self.assertEqual(mask.shape, (60, 100))
        self.assertEqual([round(v, 6) for v in (step_x, -step_y, *metres)], [1.0, 1.0, 1.0, 1.0])

    def test_an_image_in_degrees_is_measured_in_metres(self):
        self.check_track(ask(image=self.image([(0, 60, 300, 63, GRAVEL)], frame=DEGREES)), 117.0, -0.905)

    def test_forest_gives_no_line(self):
        answer = ask(image=self.image([]))
        self.assertEqual(answer["ok"]["layers"][0]["geojson"]["features"], [])

    def test_a_missing_file_or_system_is_an_error_without_a_traceback(self):
        for path in (str(self.folder / "no_such.tif"), self.image([], frame=(500000.0, 9900000.0, 0))):
            answer = ask(image=path)
            self.assertIn("error", answer)
            self.assertNotIn("Traceback", answer["error"])

    def test_only_a_geotiff_is_read(self):
        source = self.image([(0, 60, 300, 63, GRAVEL)])
        virtual = self.folder / "virtual.tif"  # a virtual raster could point anywhere, also to a web address
        virtual.write_text(f'<VRTDataset rasterXSize="300" rasterYSize="200"><VRTRasterBand band="1"><SimpleSource>'
                           f'<SourceFilename>{source}</SourceFilename></SimpleSource></VRTRasterBand></VRTDataset>')
        self.assertIn("error", ask(image=str(virtual)))

    def test_messages_and_layer_names_follow_the_language_of_the_app(self):
        answer = ask(tool="count-trees", lang="id", image=self.image([]), diameter=6.5, exg=60)
        self.assertEqual(answer["ok"]["layers"][0]["name"], "Pohon")
        self.assertIn("Pohon ditemukan: 0", answer["ok"]["messages"][0])
        refused = ask(tool="count-trees", lang="id", image=self.image([]), diameter=99)["error"]
        self.assertIn("harus dari 0.3 sampai 60", refused)

    def test_crowns_are_counted_where_they_are(self):
        from rasterio.warp import transform

        spots = [(20 + 18 * i, 20 + 18 * j) for j in range(5) for i in range(8)]  # metres from the top left
        answer = ask(tool="count-trees", image=self.crowns(spots), stand="Oil palm or other regular plantation")
        self.assertIn("ok", answer, answer)
        found = answer["ok"]["layers"][0]["geojson"]["features"]
        self.assertEqual(len(found), len(spots))
        self.assertEqual(found[0]["properties"]["crown_r_m"], 3.25)
        lon, lat = zip(*[f["geometry"]["coordinates"] for f in found])
        x, y = transform("EPSG:4326", "EPSG:32750", lon, lat)
        for east, north in spots:
            off = min((500000 + east - a) ** 2 + (9900000 - north - b) ** 2 for a, b in zip(x, y)) ** 0.5
            self.assertLess(off, 0.3)  # float32 columns would be a metre off at this northing
        nothing = ask(tool="count-trees", image=self.image([]), diameter=6.5, exg=60)
        self.assertEqual(nothing["ok"]["layers"][0]["geojson"]["features"], [])
        for params, words in (({"stand": "moon"}, "one of"), ({"diameter": 99}, "0.3 to 60")):
            self.assertIn(words, ask(tool="count-trees", image=self.image([]), **params).get("error", ""))

    def crowns(self, spots, px=0.25, size=(170, 110)):
        """Bare ground with round green crowns of 6 m at the given places."""
        import numpy as np
        import rasterio

        yy, xx = np.mgrid[0:round(size[1] / px), 0:round(size[0] / px)] * px
        green = np.zeros(xx.shape, bool)
        for x, y in spots:
            green |= (xx - x) ** 2 + (yy - y) ** 2 <= 9
        image = np.where(green, np.reshape((60, 120, 50), (3, 1, 1)), np.reshape((150, 130, 110), (3, 1, 1)))
        image = image + np.random.default_rng(3).normal(0, 6, xx.shape)  # texture: smooth green counts as water
        path = self.folder / "crowns.tif"
        with rasterio.open(path, "w", driver="GTiff", width=xx.shape[1], height=xx.shape[0], count=3, dtype="uint8",
                           crs="EPSG:32750", transform=rasterio.transform.from_origin(500000, 9900000, px, px)) as out:
            out.write(np.clip(image, 1, 239).astype(np.uint8))
        return str(path)

    def test_the_package_runs_on_its_own_and_is_the_same_every_time(self):
        def build():
            done = subprocess.run([sys.executable, str(ROOT / "scripts" / "package_rustgis.py"), str(self.folder)],
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            (package,) = self.folder.glob("*.rgplugin")
            return package, hashlib.sha256(package.read_bytes()).hexdigest()

        package, first = build()
        self.assertEqual(build()[1], first)
        with zipfile.ZipFile(package) as archive:
            names = archive.namelist()
            archive.extractall(self.folder / "installed")
        self.assertIn("plugin.json", names)
        self.assertIn("LICENSE", names)
        self.assertFalse([n for n in names if "qgis" in n or n.endswith((".pyc", "raster.py"))], names)
        # -I and a folder outside the repository: nothing but the package and the installed libraries can be imported.
        self.check_track(ask(self.folder / "installed", image=self.image([(0, 60, 300, 63, GRAVEL)])), 117.0, -0.905)
        counted = ask(self.folder / "installed", "count-trees", image=self.crowns([(40, 40), (80, 60)]))
        self.assertIn("ok", counted, counted)
        rows = ask(self.folder / "installed", "plantation-rows", {"palms": PlantationRows().trees()}, trees="palms")
        self.assertEqual(len(rows["ok"]["layers"][0]["geojson"]["features"]), 8, rows)


@unittest.skipUnless(importlib.util.find_spec("rasterio"), "needs rasterio, the projection library of the RustGIS host")
class PlantationRows(unittest.TestCase):
    """Eight rows of twelve trees, 8 m in the row and 9 m between rows, near 117 E, 0.9 S; three trees are missing."""
    GONE = [(2, 5), (4, 7), (4, 8)]  # (row, position)

    def trees(self, keep=lambda row, place: (row, place) not in PlantationRows.GONE):
        from rasterio.warp import transform

        cells = [(row, place) for row in range(8) for place in range(12) if keep(row, place)]
        xs, ys = [500000 + 8 * place for _, place in cells], [9900000 + 9 * row for row, _ in cells]
        lon, lat = transform("EPSG:32750", "EPSG:4326", xs, ys)
        features = [{"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [x, y]}}
                    for x, y in zip(lon, lat)]
        return {"type": "FeatureCollection", "name": "palms", "features": features}

    def ask(self, collection, **params):
        return ask(tool="plantation-rows", layers={"palms": collection}, trees="palms", **params)

    def test_rows_and_empty_positions_come_back_where_the_trees_are_missing(self):
        from rasterio.warp import transform

        answer = self.ask(self.trees())
        self.assertIn("ok", answer, answer)
        layers = {layer["name"]: layer["geojson"]["features"] for layer in answer["ok"]["layers"]}
        rows, gaps = layers["Planting rows"], layers["Missing trees"]
        # numbered from north to south, as in QGIS
        self.assertEqual([f["properties"]["trees"] for f in rows], [12, 12, 12, 10, 12, 11, 12, 12])
        self.assertEqual([f["properties"]["missing"] for f in rows], [0, 0, 0, 2, 0, 1, 0, 0])
        self.assertAlmostEqual(rows[0]["properties"]["length_m"], 88, delta=0.5)
        self.assertAlmostEqual(rows[0]["properties"]["azimuth"], 90, delta=0.5)
        lon, lat = zip(*[f["geometry"]["coordinates"] for f in gaps])
        found = sorted(zip(*[[round(v) for v in axis] for axis in transform("EPSG:4326", "EPSG:32750", lon, lat)]))
        self.assertEqual(found, sorted((500000 + 8 * p, 9900000 + 9 * r) for r, p in self.GONE))
        (summary,) = answer["ok"]["tables"]
        values = summary["geojson"]["features"][0]["properties"]
        self.assertEqual((values["trees"], values["missing"], values["rows"]), (93, 3, 8))
        self.assertAlmostEqual(values["in_row_m"], 8, delta=0.05)
        self.assertAlmostEqual(values["between_m"], 9, delta=0.05)
        self.assertEqual(values["pattern"], "rectangular")

    def test_input_that_cannot_work_is_an_error_without_a_traceback(self):
        few = self.trees(lambda row, place: row == 0 and place < 5)
        line = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {
            "type": "LineString", "coordinates": [[117, -0.9], [117.001, -0.9]]}}]}
        for collection, params, words in ((few, {}, "at least 10"), (line, {}, "point"),
                                          (self.trees(), {"max_gap": 99}, "1 to 10"),
                                          (self.trees(), {"azimuth": 400}, "0 to 360")):
            with self.subTest(words):
                answer = self.ask(collection, **params)
                self.assertIn(words, answer.get("error", ""), answer)


if __name__ == "__main__":
    unittest.main()
