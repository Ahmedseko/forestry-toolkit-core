"""The GeoLibre plugin (hosts/geolibre) is a JavaScript copy of core/biomass.py and volume.py: kept equal here."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from forestry_toolkit.core import biomass, volume as volumes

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

    def test_biomass_from_volume_is_the_one_of_the_core(self):
        data = trees({"vol": "1,5", "wd": None}, {"vol": 2, "wd": 0.71}, {"vol": 0}, {})
        chosen = options(equation="volume", volume="vol", bef=1.74, densityField="wd", dbh="", height="")
        out = javascript("plugin.calculate(data.features, data.options)", {"features": data, "options": chosen})["ok"]
        self.assertEqual((out["count"], out["missing"]), (2, 2))
        first, second, *rest = [f["properties"] for f in out["collection"]["features"]]
        for row, volume, rho, origin in ((first, 1.5, 0.6, "constant"), (second, 2, 0.71, "field")):
            agb = biomass.from_volume(volume, rho, 1.74)
            self.assertEqual([row[k] for k in ("agb_kg", "bgb_kg", "carbon_kg", "co2e_kg")],
                             [round(v, 3) for v in (agb, *biomass.pools(agb, 0.21, 0.47))])
            self.assertEqual((row["bio_method"], row["rho_source"]), ("volume x density x BEF 1.74", origin))
            self.assertNotIn("in_range", row)  # as in QGIS: a volume has no diameter range
        self.assertEqual([row["agb_kg"] for row in rest], [None, None])
        for changes, word in (({"volume": ""}, "volume"), ({"bef": 0.5}, "1 to 20")):
            with self.subTest(changes):
                answer = javascript("plugin.calculate(data.features, data.options)",
                                    {"features": data, "options": {**chosen, **changes}})
                self.assertIn(word, answer.get("error", ""))

    def test_the_panel_calculates_from_dbh_and_from_volume(self):
        """A stand-in for the page: enough of the DOM to build the panel, choose fields and press Calculate."""
        script = """(() => {
          const node = () => ({style: {}, on: {}, value: "", children: [],
            append(...all) { for (const c of all) if (typeof c === "object") { c.parentElement = this;
              this.children.push(c); } },
            replaceChildren(...all) { this.children = all; this.value = all[0]?.value ?? ""; },
            addEventListener(type, run) { this.on[type] = run; }, setAttribute() {}, remove() {},
            get valueAsNumber() { return this.value === "" ? NaN : Number(this.value); }});
          globalThis.document = {createElement: node};
          globalThis.Option = function (text, value) { return {text, value}; };
          let panel, added = [];
          plugin.default.activate({getLocale: () => "en", listLayers: () => [{id: "a", name: "Trees"}],
            getLayerFeatures: () => data, addGeoJsonLayer: (name, collection) => added.push(collection),
            registerRightPanel: (spec) => { panel = spec; return () => {}; }});
          const page = node();
          panel.render(page);
          const form = page.children[0];
          const controls = form.children.filter((c) => c.children?.length).map((label) => label.children[0]);
          const [tool, , equation, dbh, , volume] = controls;
          const press = () => { form.on.submit({preventDefault() {}}); return form.children.at(-1).textContent; };
          const fromDbh = press();
          equation.value = "volume"; equation.on.change(); volume.value = "vol";
          const fromVolume = press();
          const hidden = dbh.parentElement.style.display;
          tool.value = "tree"; tool.on.change();
          const fromTrees = press();
          tool.value = "log"; tool.on.change();
          const noLogs = press();
          return {fromDbh, fromVolume, hidden, fromTrees, noLogs, shown: dbh.parentElement.style.display,
            made: added.map((c) => c.features[0].properties.bio_method)};
        })()"""
        out = javascript(script, trees({"dbh_cm": 20, "height_m": 15, "vol": 0.3}))["ok"]
        self.assertEqual(out["made"], [biomass.EQUATIONS[0].title, "volume x density x BEF 1.74", None])
        self.assertIn("Outside the sizes", out["fromDbh"])
        self.assertIn("Above-ground", out["fromVolume"])
        self.assertNotIn("Outside", out["fromVolume"])
        self.assertEqual((out["hidden"], out["shown"]), ("none", "none"))
        self.assertIn("Basal area", out["fromTrees"])
        self.assertIn("length field", out["noLogs"])

    def test_tree_volume_is_the_one_of_the_core(self):
        data = trees({"dbh_cm": "30,5", "height_m": 21}, {"dbh_cm": 55, "height_m": 8}, {"dbh_cm": 20}, {})
        for chosen, given, method in (
                ({"local": False, "form": 0.7}, {"form": 0.7}, "form factor 0.7"),
                ({"local": True, "a": 0.00012, "b": 2.3, "c": 0.8}, {"a": 0.00012, "b": 2.3, "c": 0.8},
                 "0.00012 x D^2.3 x H^0.8")):
            with self.subTest(method):
                out = javascript("plugin.treeVolume(data.features, data.options)", {
                    "features": data, "options": {"dbh": "dbh_cm", "height": "height_m", **chosen}})["ok"]
                rows = [f["properties"] for f in out["collection"]["features"]]
                for row, (d, h) in zip(rows, ((30.5, 21), (55, 8))):
                    self.assertEqual((row["ba_m2"], row["vol_est_m3"], row["vol_method"]),
                                     (round(volumes.basal_area(d), 6), round(volumes.tree_volume(d, h, **given), 6),
                                      method))
                self.assertEqual((out["count"], out["missing"]), (2, 2))
                self.assertEqual((rows[2]["ba_m2"], rows[2]["vol_est_m3"]), (round(volumes.basal_area(20), 6), None))
        without = javascript("plugin.treeVolume(data.features, data.options)", {
            "features": trees({"dbh_cm": 20}), "options": {"dbh": "dbh_cm", "height": "", "local": True, "a": 0.0002,
                                                           "b": 2.4, "c": 0}})["ok"]
        self.assertEqual(without["collection"]["features"][0]["properties"]["vol_est_m3"],
                         round(volumes.tree_volume(20, None, a=0.0002, b=2.4, c=0), 6))

    def test_log_volume_is_the_one_of_the_core(self):
        data = trees({"length_m": "4,2", "d1_cm": 60, "dm_cm": 52, "d2_cm": 45}, {"length_m": 4})
        fields = {"length": "length_m", "d1": "d1_cm", "dm": "dm_cm", "d2": "d2_cm"}
        for formula in ("smalian", "huber", "newton", "brereton"):
            with self.subTest(formula):
                out = javascript("plugin.logVolume(data.features, data.options)",
                                 {"features": data, "options": {"formula": formula, **fields}})["ok"]
                first, second = [f["properties"] for f in out["collection"]["features"]]
                self.assertEqual((first["log_vol_m3"], first["log_method"]),
                                 (round(volumes.log_volume(formula, 4.2, 60, 45, 52), 6), formula))
                self.assertEqual((second["log_vol_m3"], out["count"], out["missing"]), (None, 1, 1))

    def test_wrong_volume_input_is_refused(self):
        one = trees({"dbh_cm": 20, "height_m": 10})
        tree = {"dbh": "dbh_cm", "height": "height_m", "local": False, "form": 0.7, "a": None, "b": 2, "c": 1}
        for call, chosen, word in (("treeVolume", {**tree, "dbh": ""}, "DBH"), ("treeVolume", {**tree, "form": 7}, "0.1"),
                                   ("treeVolume", {**tree, "local": True}, "coefficient a"),
                                   ("treeVolume", {**tree, "height": ""}, "height"),
                                   ("logVolume", {"formula": "huber", "length": "height_m", "dm": ""}, "middle")):
            with self.subTest(word):
                answer = javascript(f"plugin.{call}(data.features, data.options)", {"features": one, "options": chosen})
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
        folder = ROOT / "forestry_toolkit" / "i18n" / "id"
        known = {}
        for name in ("inventory.json", "biomass.json"):  # biomass wins where both translate a text
            known.update(json.loads((folder / name).read_text(encoding="utf-8")))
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
