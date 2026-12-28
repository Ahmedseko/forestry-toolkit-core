"""The GeoLibre plugin (hosts/geolibre) is a JavaScript copy of core/biomass.py: these tests keep the two equal."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from forestry_toolkit.core import biomass

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "hosts" / "geolibre"
NODE = shutil.which("node")
SIZES = [(5, 3, 0.4, -0.1), (30.5, 21, 0.6, 0.2), (55, 8, 0.35, 0.0), (250, 60, 0.9, 0.5)]  # d, h, rho, e


def javascript(expression, data=None):
    """Value of an expression with `plugin` (the module) and `data` in scope."""
    code = (f"const plugin = await import({json.dumps((HOST / 'index.mjs').as_uri())});\n"
            "let text = ''; for await (const part of process.stdin) text += part;\n"
            "const data = JSON.parse(text);\n"
            f"try {{ console.log(JSON.stringify({{ok: {expression}}})); }}\n"
            "catch (error) { console.log(JSON.stringify({error: error.message})); }\n")
    done = subprocess.run([NODE, "--input-type=module", "-e", code], input=json.dumps(data), capture_output=True,
                          encoding="utf-8", timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


def trees(*properties):
    return [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [117.0, -0.9]}, "properties": p}
            for p in properties]


def options(**changes):
    return {"equation": 0, "dbh": "dbh_cm", "height": "height_m", "densityField": "", "density": 0.6, "stress": None,
            "root": 0.21, "fraction": 0.47, **changes}


@unittest.skipUnless(NODE, "needs Node.js")
class Parity(unittest.TestCase):
    def test_every_equation_is_the_one_of_the_core(self):
        found = javascript("plugin.EQUATIONS.map(q => ({title: q.title, needs: q.needs, dbh: q.dbh, height: q.height,"
                           " agb: data.map(s => q.agb(...s)), inside: data.map(s => plugin.inRange(q, s[0], s[1]))}))",
                           SIZES)["ok"]
        self.assertEqual(len(found), len(biomass.EQUATIONS))
        for js, py in zip(found, biomass.EQUATIONS):
            with self.subTest(py.title):
                self.assertEqual((js["title"], js["needs"]), (py.title, py.needs))
                self.assertEqual((js["dbh"], js["height"]),
                                 (list(py.dbh), None if py.height is None else list(py.height)))
                for value, size in zip(js["agb"], SIZES):
                    self.assertAlmostEqual(value / py.agb(*size), 1, delta=1e-12)
                self.assertEqual(js["inside"], [biomass.in_range(py, d, h) for d, h, _, _ in SIZES])

    def test_a_layer_is_calculated_like_the_qgis_tool(self):
        data = trees({"dbh_cm": "30,5", "height_m": 21, "wd": None, "name": "a"},
                     {"dbh_cm": 250, "height_m": 60, "wd": 0.71},
                     {"dbh_cm": "", "height_m": 10},
                     {"dbh_cm": 20},
                     {"dbh_cm": "0x1A", "height_m": 10},
                     {"dbh_cm": -4, "height_m": 10})
        out = javascript("plugin.calculate(data.features, data.options)",
                         {"features": data, "options": options(densityField="wd")})["ok"]
        self.assertEqual((out["count"], out["missing"], out["outside"]), (2, 4, 1))
        first, second, *rest = [f["properties"] for f in out["collection"]["features"]]
        equation = biomass.EQUATIONS[0]
        for row, size, origin, inside in ((first, (30.5, 21, 0.6), "constant", True),
                                          (second, (250, 60, 0.71), "field", False)):
            agb = equation.agb(*size, None)
            below, carbon, co2e = biomass.pools(agb, 0.21, 0.47)
            self.assertEqual([row[k] for k in ("agb_kg", "bgb_kg", "carbon_kg", "co2e_kg")],
                             [round(v, 3) for v in (agb, below, carbon, co2e)])
            self.assertEqual((row["bio_method"], row["rho_source"], row["in_range"]), (equation.title, origin, inside))
        self.assertEqual(first["name"], "a")  # the fields of the tree stay
        for row in rest:
            self.assertEqual([row[k] for k in ("agb_kg", "co2e_kg", "bio_method", "in_range")], [None] * 4)
        total = sum(equation.agb(*size, None) for size in ((30.5, 21, 0.6), (250, 60, 0.71))) / 1000
        self.assertAlmostEqual(out["agb_t"], total, delta=1e-9)
        self.assertAlmostEqual(out["co2e_t"], biomass.pools(total, 0.21, 0.47)[2], delta=1e-9)

    def test_an_equation_without_density_or_height_needs_neither(self):
        brown = [e.title for e in biomass.EQUATIONS].index("Brown 1997, moist forest (DBH only)")
        out = javascript("plugin.calculate(data.features, data.options)",
                         {"features": trees({"dbh_cm": 20}), "options": options(equation=brown, height="")})["ok"]
        row = out["collection"]["features"][0]["properties"]
        self.assertEqual((out["count"], row["rho_source"]), (1, None))

    def test_wrong_input_is_refused(self):
        one = trees({"dbh_cm": 20, "height_m": 10, "wd": 600})
        for changes, word in (({"densityField": "wd"}, "g/cm³"), ({"height": ""}, "height"), ({"equation": 1}, "stress"),
                              ({"density": 0}, "density"), ({"dbh": ""}, "DBH")):
            with self.subTest(changes):
                answer = javascript("plugin.calculate(data.features, data.options)",
                                    {"features": one, "options": options(**changes)})
                self.assertIn(word, answer.get("error", ""))

    def test_the_manifest_matches_the_module_which_imports_nothing(self):
        manifest = json.loads((HOST / "plugin.json").read_text(encoding="utf-8"))
        exported = javascript("Object.fromEntries(['id', 'name', 'version', 'pluginApiVersion']"
                              ".map(k => [k, plugin.default[k]]))")["ok"]
        self.assertEqual(exported, {k: manifest[k] for k in exported})
        self.assertEqual(manifest["entry"], "index.mjs")
        self.assertNotRegex((HOST / "index.mjs").read_text(encoding="utf-8"), r"(?m)^\s*import\b|\bimport\(")

    def test_every_text_has_the_indonesian_of_the_repository(self):
        texts = javascript("({english: plugin.TEXTS, equations: plugin.EQUATIONS.map(q => q.title),"
                           " indonesian: plugin.INDONESIAN})")["ok"]
        known = json.loads((ROOT / "forestry_toolkit" / "i18n" / "id" / "biomass.json").read_text(encoding="utf-8"))
        for text in [*texts["english"].values(), *texts["equations"]]:
            self.assertIn(text, texts["indonesian"])
            if text in known:
                self.assertEqual(texts["indonesian"][text], known[text])

    def test_the_package_is_the_same_every_time(self):
        with tempfile.TemporaryDirectory() as folder:
            hashes = []
            for _ in range(2):
                subprocess.run([sys.executable, str(ROOT / "scripts" / "package_geolibre.py"), folder], check=True,
                               capture_output=True, timeout=60)
                (package,) = Path(folder).glob("*.zip")
                hashes.append(hashlib.sha256(package.read_bytes()).hexdigest())
            self.assertEqual(hashes[0], hashes[1])
            with zipfile.ZipFile(package) as archive:
                self.assertEqual(sorted(archive.namelist()), ["LICENSE", "index.mjs", "plugin.json"])


if __name__ == "__main__":
    unittest.main()
