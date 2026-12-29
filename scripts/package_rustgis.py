"""Build dist/<id>-<version>.rgplugin: the RustGIS host and the core modules it uses. Contacts no server."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "hosts" / "rustgis"
# Named one by one: a package is reviewed file by file, so nothing enters it by accident.
CORE = ("__init__.py", "core/__init__.py", "core/common.py", "core/coords.py", "core/crowns.py",
        "core/plantation.py", "core/ridge.py",
        "core/skeleton.py")


def write_zip(files, package):
    """A zip of {name: path} that is the same every time the files are."""
    package.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package, "w") as archive:
        for name, path in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2024, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o100644 << 16
            # Line endings as in the repository, whatever the checkout turned them into.
            archive.writestr(info, path.read_bytes().replace(b"\r\n", b"\n"))
    print(package.name, len(files), "files", hashlib.sha256(package.read_bytes()).hexdigest())
    return package


def build(folder=ROOT / "dist"):
    manifest = json.loads((HOST / "plugin.json").read_text(encoding="utf-8"))
    files = {name: HOST / name for name in ("plugin.json", "main.py", "requirements.txt")}
    files["LICENSE"] = ROOT / "LICENSE"
    files.update({f"forestry_toolkit/{name}": ROOT / "forestry_toolkit" / name for name in CORE})
    return write_zip(files, Path(folder) / f"{manifest['id']}-{manifest['version']}.rgplugin")


if __name__ == "__main__":
    build(*sys.argv[1:2])
