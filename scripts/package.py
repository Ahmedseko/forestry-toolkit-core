"""Build a reproducible, source-only QGIS plugin ZIP. Never contact a registry."""
import configparser
import hashlib
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "forestry_toolkit"
DOCS = ("LICENSE", "README.md", "THIRD_PARTY_NOTICES.md")
MODULES = {"", "ai", "algorithms", "assist", "core", "core/scan", "geoai", "gui", "i18n", "mcp"}


def sources():
    for path in sorted(PACKAGE.rglob("*")):
        relative = path.relative_to(PACKAGE)
        if path.is_symlink():
            raise ValueError(f"Linked path in plugin: {relative}")
        if "__pycache__" in relative.parts or path.is_dir():
            continue
        directory = "/".join(relative.parts[:-1])
        if not ((directory in MODULES and path.suffix == ".py")
                or (directory == "resources" and path.suffix == ".svg")
                or (directory == "i18n/id" and path.suffix == ".json")
                or relative.as_posix() in {"assist/algorithms.json", "metadata.txt"}):
            raise ValueError(f"Unexpected file in plugin: {relative}")
        data = path.read_text(encoding="utf-8")
        if path.suffix == ".py":
            compile(data, str(relative), "exec")
        elif path.suffix == ".json":
            json.loads(data)
        if re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:sk-|ftk_)[A-Za-z0-9_-]{32,}", data):
            raise ValueError(f"Check credentials in {relative}")
        yield relative.as_posix(), data
    for name in DOCS:
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or linked document: {name}")
        yield name, path.read_text(encoding="utf-8")


def build():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(PACKAGE / "metadata.txt", encoding="utf-8")
    meta = parser["general"]
    for key in ("name", "description", "about", "author", "email", "changelog", "homepage", "tracker", "repository",
                "license", "qgisMinimumVersion", "qgisMaximumVersion", "experimental"):
        if not meta.get(key, "").strip():
            raise ValueError(f"Missing metadata: {key}")
    if not re.fullmatch(r"\d+\.\d+\.\d+", meta["version"]):
        raise ValueError("Use a three-part version in metadata.txt")
    files = dict(sources())
    for path in ("__init__.py", "plugin.py", "algorithms/provider.py", meta["icon"], "assist/algorithms.json"):
        if not files.get(path):
            raise ValueError(f"Missing {path}")
    destination = ROOT / "dist" / f"{PACKAGE.name}-{meta['version']}.zip"
    destination.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destination, "w") as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(f"{PACKAGE.name}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(destination) as archive:
        if destination.stat().st_size > 25_000_000:
            raise ValueError("Plugin ZIP exceeds 25 MB")
        if archive.testzip() or archive.namelist() != [f"{PACKAGE.name}/{name}" for name in sorted(files)]:
            raise ValueError("ZIP integrity check failed")
    print(destination.name, len(files), "files", hashlib.sha256(destination.read_bytes()).hexdigest())
    return destination


if __name__ == "__main__":
    build()
