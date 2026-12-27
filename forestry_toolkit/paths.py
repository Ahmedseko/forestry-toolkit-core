"""Locations inside the plugin and in the user's profile."""
import configparser
from pathlib import Path

from qgis.core import QgsApplication

PLUGIN_DIR = Path(__file__).parent
REPOSITORY = "https://github.com/Ahmedseko/forestry-toolkit-qgis"


def icon_path(name):
    return str(PLUGIN_DIR / "resources" / name)


def user_dir():
    """Folder in the active QGIS profile for caches, logs and tokens."""
    path = Path(QgsApplication.qgisSettingsDirPath()) / "forestry_toolkit"
    path.mkdir(parents=True, exist_ok=True)
    return path


def version():
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read(PLUGIN_DIR / "metadata.txt", encoding="utf-8")
    return metadata["general"]["version"]
