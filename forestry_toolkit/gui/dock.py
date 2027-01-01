"""The panel of the toolkit. MCP and the assistant are built when they are first used, never at start-up."""
from qgis.core import Qgis, QgsSettings
from qgis.gui import QgsDockWidget, QgsProcessingHistoryDialog
from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMenu, QPushButton,
                                 QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr
from ..paths import REPOSITORY, icon_path, version
from .style import link
from .tools import ToolsPanel, open_settings, theme


class Tabs(QTabWidget):
    """Never narrower than its titles and corner buttons: a dark theme would push the last tab out of sight."""

    def minimumSizeHint(self):  # noqa: N802
        size = super().minimumSizeHint()
        size.setWidth(max(size.width(), self.tabBar().sizeHint().width() + self.cornerWidget().sizeHint().width()))
        return size


class ToolkitDock(QgsDockWidget):
    def __init__(self, iface, provider):
        super().__init__("Forestry Toolkit", iface.mainWindow())
        self.setObjectName("ForestryToolkitDock")
        self.iface = iface
        self.gateway = self.server = self.chat = self.sampler = None
        self._closed = False
        self.body = QVBoxLayout()
        self.body.setContentsMargins(6, 6, 6, 6)
        self.tabs = Tabs()
        self.tabs.setDocumentMode(True)
        self.tabs.setCornerWidget(self._corner())
        self.tools = ToolsPanel(iface, provider, [(
            "gui:sampler", "trees", tr("Measure crowns on the orthophoto"),
            tr("Draw some crowns on the map to find the crown diameter and the greenness limit for 'Detect trees'."),
            theme("/mActionMeasure.svg"), self._sample)])
        self.tabs.addTab(self.tools, tr("Tools"))
        self.pages = {}
        if QgsSettings().value("forestry_toolkit/assist/visible", True, type=bool):
            for key, title in (("assistant", tr("Assistant")), ("mcp", "MCP")):  # no icons: a narrow dock must fit
                self.pages[self.tabs.addTab(QWidget(), title)] = key
        self.tabs.currentChanged.connect(self._build)
        self.body.addWidget(self.tabs)
        content = QWidget()
        content.setLayout(self.body)
        self.setWidget(content)
        if self.pages and QgsSettings().value("forestry_toolkit/mcp/autostart", False, type=bool):
            QTimer.singleShot(0, self._autostart)

    def _corner(self):
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.setSpacing(0)
        menu = QMenu(self)
        menu.addAction(theme("/mActionHelpContents.svg"), tr("User guide"), lambda: QDesktopServices.openUrl(
            QUrl(REPOSITORY + "/blob/develop/docs/USER_GUIDE.md")))
        menu.addAction(theme("/mIconHistory.svg"), tr("Processing history"), self._history)
        menu.addAction(theme("/mIconWarning.svg"), tr("Report a problem"), lambda: QDesktopServices.openUrl(
            QUrl(REPOSITORY + "/issues")))
        menu.addAction(theme("/mIconInfo.svg"), tr("About Forestry Toolkit"), lambda: About(self).exec())
        for icon, text, action in (("/mActionOptions.svg", tr("Settings"), lambda: open_settings(self.iface)),
                                   ("/mActionHelpContents.svg", tr("Help"), menu)):
            button = QToolButton()
            button.setIcon(theme(icon))
            button.setToolTip(text)
            button.setAccessibleName(text)
            button.setAutoRaise(True)
            if isinstance(action, QMenu):
                button.setMenu(action)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            else:
                button.clicked.connect(action)
            layout.addWidget(button)
        return bar

    def _history(self):
        dialog = QgsProcessingHistoryDialog(self.iface.mainWindow())
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def _sample(self):
        from .sampler import Sampler
        self.sampler = self.sampler or Sampler(self.iface)
        self.sampler.show()
        self.sampler.raise_()

    # ---- optional parts
    def connect_ai(self):
        """Create the gateway and the MCP server object, once. The server stays off."""
        if self.gateway:
            return
        from ..assist.gateway import Gateway
        from ..mcp.server import Server
        from .approvals import ApprovalPanel
        self.gateway = Gateway(self.iface)
        self.server = Server(self.gateway, version())
        self.body.insertWidget(0, ApprovalPanel(self.gateway))
        self.gateway.asked.connect(self._alert)

    def _build(self, index):
        key = self.pages.pop(index, None)
        if key is None:
            return
        self.connect_ai()
        if key == "mcp":
            from .mcp_panel import McpPanel
            panel = McpPanel(self.iface, self.gateway, self.server)
        else:
            from .chat import ChatPanel
            panel = self.chat = ChatPanel(self.iface, self.gateway)
        page = QVBoxLayout(self.tabs.widget(index))
        page.setContentsMargins(0, 6, 0, 0)
        page.addWidget(panel)

    def _autostart(self):
        if self._closed:
            return
        self.connect_ai()
        try:
            self.server.start()
        except ValueError as e:
            self.iface.messageBar().pushWarning("Forestry Toolkit", str(e))

    def _alert(self, approval):
        """A question waits: say so in the main window when the panel cannot be seen."""
        if not self.visibleRegion().isEmpty():
            return
        bar = self.iface.messageBar()
        item = bar.createMessage("Forestry Toolkit", tr("{client} waits for your approval.").format(
            client=approval.call.client))
        button = QPushButton(tr("Show"))
        button.clicked.connect(lambda: (self.setUserVisible(True), bar.popWidget(item)))
        item.layout().addWidget(button)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)
        QApplication.alert(self.iface.mainWindow())

    def shutdown(self):
        """Called when the plugin is unloaded: nothing may keep running or listening."""
        self._closed = True
        self.tools.stop_listening()
        if self.sampler:
            self.sampler.close()
            self.sampler.deleteLater()
        if self.gateway:
            self.gateway.close()
            self.server.stop()
        if self.chat:
            self.chat.shutdown()


class About(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("About Forestry Toolkit"))
        picture = QLabel()
        picture.setPixmap(QIcon(icon_path("icon.svg")).pixmap(64, 64))
        text = QLabel(f"<h3>Forestry Toolkit {version()}</h3>" + "".join(f"<p>{p}</p>" for p in (
            tr("Tools for forest inventory, monitoring and mapping in QGIS. Free software under the GNU General Public "
               "License, version 3."),
            tr("Results are estimates. Check them in the field before you make decisions with them."),
            tr("Parts of this plugin were written with the help of generative AI and tested in QGIS. The repository "
               "explains which parts and how."),
            link(self, REPOSITORY, REPOSITORY), "© 2026 Ahmed Seko")))
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setMinimumWidth(380)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        top, layout = QHBoxLayout(), QVBoxLayout(self)
        top.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(text, 1)
        layout.addLayout(top)
        layout.addWidget(buttons)
