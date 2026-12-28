"""The RustGIS host (hosts/rustgis) speaks its JSON line protocol and reuses core/."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests.test_monitoring import photo
from tests.test_roads import GRAVEL

HOST = Path(__file__).resolve().parent.parent / "hosts" / "rustgis"


def ask(**params):
    request = {"abi": 1, "kind": "tool", "id": "narrow-tracks", "params": params, "layers": {}}
    done = subprocess.run([sys.executable, "main.py"], cwd=HOST, input=json.dumps(request) + "\n",
                          capture_output=True, text=True, timeout=120)
    return json.loads(done.stdout.strip().splitlines()[-1])


class RustGis(unittest.TestCase):
    def test_a_track_comes_back_as_a_line_in_longitude_and_latitude(self):
        answer = ask(image=photo([(0, 60, 300, 63, GRAVEL)], (300, 200), shade=8))
        (layer,) = answer["ok"]["layers"]
        (feature,) = layer["geojson"]["features"]
        self.assertAlmostEqual(feature["properties"]["length_m"], 290, delta=20)
        for lon, lat in feature["geometry"]["coordinates"]:  # UTM 50S at 500 000, 9 900 000 is near 117 E, 0.9 S
            self.assertAlmostEqual(lon, 117.0, delta=0.01)
            self.assertAlmostEqual(lat, -0.905, delta=0.01)

    def test_forest_gives_no_line(self):
        answer = ask(image=photo([], (300, 200), shade=8))
        self.assertEqual(answer["ok"]["layers"][0]["geojson"]["features"], [])

    def test_a_missing_file_is_an_error_without_a_traceback(self):
        answer = ask(image=str(HOST / "no_such.tif"))
        self.assertIn("error", answer)
        self.assertNotIn("Traceback", answer["error"])

    @unittest.skipUnless(os.name == "nt", "the launcher for Windows")
    def test_the_launcher_of_the_manifest_starts_the_plugin(self):
        command = json.loads((HOST / "plugin.json").read_text(encoding="utf-8"))["run"]["windows"]
        # Windows can be set not to search the working folder for programs; the command must not depend on it.
        environment = dict(os.environ, NoDefaultCurrentDirectoryInExePath="1", FTK_PYTHON=sys.executable)
        done = subprocess.run(command, cwd=HOST, env=environment, input='{"id": "none"}\n', capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1]), {"error": "Unknown tool."}, done.stderr)

    def test_the_manifest_asks_only_for_the_file_permission(self):
        manifest = json.loads((HOST / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["runtime"], manifest["permissions"]), ("process", ["files"]))
        self.assertEqual([t["id"] for t in manifest["tools"]], ["narrow-tracks"])
