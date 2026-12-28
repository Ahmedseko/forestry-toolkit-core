"""Build dist/forestry-toolkit-geolibre-<version>.zip, the file GeoLibre installs. Contacts no server."""
import json
import sys
from pathlib import Path

from package_rustgis import ROOT, write_zip

HOST = ROOT / "hosts" / "geolibre"


def build(folder=ROOT / "dist"):
    manifest = json.loads((HOST / "plugin.json").read_text(encoding="utf-8"))
    files = {name: HOST / name for name in ("plugin.json", "index.mjs")}
    files["LICENSE"] = ROOT / "LICENSE"
    write_zip(files, Path(folder) / f"{manifest['id']}-geolibre-{manifest['version']}.zip")


if __name__ == "__main__":
    build(*sys.argv[1:2])
