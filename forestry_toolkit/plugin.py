"""Plugin lifecycle: what appears in QGIS when the plugin loads, and what must be gone when it unloads."""
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QAction, QIcon

from .algorithms.provider import ForestryProvider
from .i18n import tr
from .paths import icon_path


class ForestryToolkitPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.dock = None
        self.action = None
        self.options = None

    def initProcessing(self):  # noqa: N802 - also called by qgis_process, where there is no interface
        if self.provider is not None:
            return
        provider = ForestryProvider()
        if not QgsApplication.processingRegistry().addProvider(provider):
            raise RuntimeError("Cannot register Forestry Toolkit. Check for another copy of the plugin.")
        self.provider = provider

    def initGui(self):  # noqa: N802
        if self.action is not None:
            return
        self.initProcessing()
        try:
            self._install_gui()
        except Exception:
            self.unload()
            raise

    def _install_gui(self):
        from .gui.dock import ToolkitDock
        from .gui.options import OptionsFactory
        self.options = OptionsFactory()
        self.iface.registerOptionsWidgetFactory(self.options)
        self.dock = ToolkitDock(self.iface, self.provider)
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.action = QAction(QIcon(icon_path("icon.svg")), "Forestry Toolkit", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip(tr("Show or hide the Forestry Toolkit panel"))
        self.dock.setToggleVisibilityAction(self.action)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("Forestry Toolkit", self.action)

    def unload(self):
        if self.dock:
            self.dock.shutdown()  # stops the MCP server and any running assistant request
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
        if self.options:
            self.iface.unregisterOptionsWidgetFactory(self.options)
        if self.action:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("Forestry Toolkit", self.action)
            self.action.deleteLater()
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
        self.dock = self.options = self.action = self.provider = None
