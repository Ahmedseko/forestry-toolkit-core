"""
Open QGIS to try the AI Assistant: run with the QGIS Python launcher. The profile and the data are made up.

    python-qgis scripts/assistant_trial.py [folder]

The folder (default: Documents/ftk_gemini_test) keeps the profile, so a key entered there stays for the next run. This
script never reads the key. The plugin is the package already in dist/; it is not rebuilt. After QGIS is closed, the
tool calls of the assistant are listed: tool, permission tier and status, without any data.
"""
import configparser
import json
import os
import random
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def made_up_data(folder):
    """Thirty trees and two blocks, as GeoJSON files that QGIS opens from the command line."""
    random.seed(7)

    def feature(kind, coordinates, **properties):
        return {"type": "Feature", "properties": properties,
                "geometry": {"type": kind, "coordinates": coordinates}}

    trees = [feature("Point", [117 + (i % 6) * 0.001, -0.9 - (i // 6) * 0.001], tree=i + 1,
                     dbh_cm=round(random.uniform(10, 60), 1), height_m=round(random.uniform(8, 30), 1))
             for i in range(30)]
    blocks = [feature("Polygon", [[[x, -0.8995], [x + 0.0025, -0.8995], [x + 0.0025, -0.9045], [x, -0.9045],
                                   [x, -0.8995]]], block=name)
              for x, name in ((116.9995, "A"), (117.0025, "B"))]
    paths = []
    for name, features in (("trees", trees), ("blocks", blocks)):
        paths.append(folder / f"{name}.geojson")
        paths[-1].write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    return paths


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else Path.home() / "Documents" / "ftk_gemini_test").resolve()
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read(ROOT / "forestry_toolkit" / "metadata.txt", encoding="utf-8")
    package = ROOT / "dist" / f"forestry_toolkit-{metadata['general']['version']}.zip"
    if not package.is_file():
        raise SystemExit(f"No {package.name} in dist/. Build it first: python scripts/package.py")
    profile = folder / "profiles" / "trial"
    with zipfile.ZipFile(package) as archive:
        archive.extractall(profile / "python" / "plugins")
    (profile / "QGIS").mkdir(parents=True, exist_ok=True)
    for major in (3, 4):
        ini = profile / "QGIS" / f"QGIS{major}.ini"
        if not ini.exists():  # later runs keep what was chosen in QGIS
            ini.write_text("[app]\nshow-welcome-page=false\nnews-feed\\items\\httpsfeedqgisorg\\disabled=true\n\n"
                           "[PythonPlugins]\nforestry_toolkit=true\n", encoding="utf-8")
    executable = Path(os.environ["OSGEO4W_ROOT"]) / "bin" / f"{Path(os.environ['QGIS_PREFIX_PATH']).name}-bin.exe"
    env = os.environ.copy()
    for name in ("QGIS_PLUGINPATH", "PYQGIS_STARTUP", "QGIS_AUTH_DB_URI", "QGIS_AUTH_PASSWORD_FILE", "QT_QPA_PLATFORM"):
        env.pop(name, None)
    env.update(QGIS_CUSTOM_CONFIG_PATH=str(folder), QGIS_AUTH_DB_DIR_PATH=str(folder), PYTHONDONTWRITEBYTECODE="1")
    print(f"Package {package.name}, profile in {folder}", flush=True)
    subprocess.run([str(executable), "--profiles-path", str(folder), "--profile", "trial", "--noversioncheck",
                    "--nologo", *map(str, made_up_data(folder)), *sys.argv[2:]], cwd=folder, env=env, check=False)
    for path in folder.rglob("audit.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            print(entry["time"], entry["client"], entry["tool"], entry["tier"], entry["status"])


if __name__ == "__main__":
    main()
