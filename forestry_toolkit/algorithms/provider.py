"""The Processing provider. A topic whose Python packages are missing is skipped, never the whole plugin."""
from importlib import import_module

from qgis.core import Qgis, QgsMessageLog, QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from ..paths import icon_path

PROVIDER_ID = "forestry"
MODULES = ("inventory", "trees", "monitoring", "remote", "fire", "terrain", "drone", "roads", "biomass", "field",
           "quality", "scan", "automation")


class ForestryProvider(QgsProcessingProvider):
    def __init__(self):
        super().__init__()
        self.missing = {}  # module name -> message, shown in the dock

    def id(self):
        return PROVIDER_ID

    def name(self):
        return "Forestry Toolkit"

    def icon(self):
        return QIcon(icon_path("icon.svg"))

    def loadAlgorithms(self):  # noqa: N802
        self.missing.clear()
        for name in MODULES:
            try:
                module = import_module(f".{name}", __package__)
            except ImportError as e:
                self.missing[name] = str(e)
                QgsMessageLog.logMessage(f"Tools of '{name}' are not available: {e}", "Forestry Toolkit",
                                         Qgis.MessageLevel.Warning)
                continue
            for algorithm in module.ALGORITHMS:
                self.addAlgorithm(algorithm())
