"""What the user has allowed: see it and take it back."""
from urllib.parse import urlsplit

from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QMessageBox, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout)

from ..assist.gateway import TOOLS
from ..i18n import tr


def who_text(row):
    """A client in words: "Assistant (host)" or the name of an MCP client."""
    kind, _, rest = row.get("who", "").partition("|")
    if kind == "assistant":
        return tr("Assistant ({service})").format(service=urlsplit(rest).hostname or rest)
    return rest


def what_text(row):
    if row["scope"] == "trusted":
        return tr("Trusted project: runs tools and shares names and totals")
    tool = TOOLS.get(row.get("tool", ""))
    title = tr(tool.title) if tool else row.get("tool", "")
    if row.get("algorithm"):
        title = f"{title} ({row['algorithm']})"
    return tr("Share the result: {action}").format(action=title) if row.get("tier") == "data" else title


def where_text(row):
    if row["scope"] == "session":
        return tr("Until QGIS or the project closes")
    if row["scope"] == "tool":
        return tr("Every project")
    return row.get("name") or tr("One project")


class PermissionDialog(QDialog):
    def __init__(self, gateway, parent=None):
        super().__init__(parent)
        self.grants = gateway.grants
        self.setWindowTitle(tr("What is allowed"))
        self.resize(620, 320)
        note = QLabel(tr("These are remembered in your user profile, never in a project file. Rows, values, "
                         "coordinates, pictures, web services, changes and deletions are asked every time."))
        note.setWordWrap(True)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("Client"), tr("Allowed"), tr("Where")])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.list.setAccessibleName(tr("What is allowed"))
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        role = QDialogButtonBox.ButtonRole.ActionRole
        self.one = buttons.addButton(tr("Revoke selected"), role)
        self.every = buttons.addButton(tr("Revoke all"), role)
        self.one.clicked.connect(self._revoke)
        self.every.clicked.connect(self._revoke_all)
        buttons.rejected.connect(self.reject)
        self.list.itemSelectionChanged.connect(lambda: self.one.setEnabled(bool(self.list.selectedItems())))
        layout = QVBoxLayout(self)
        for widget in (note, self.list, buttons):
            layout.addWidget(widget)
        self.rows = []
        self.fill()

    def fill(self):
        self.list.clear()
        self.rows = self.grants.saved()
        for row in self.rows:
            item = QTreeWidgetItem([who_text(row), what_text(row), where_text(row)])
            item.setToolTip(1, item.text(1))
            self.list.addTopLevelItem(item)
        self.list.resizeColumnToContents(0)
        self.one.setEnabled(False)
        self.every.setEnabled(bool(self.rows))

    def _revoke(self):
        for item in self.list.selectedItems():
            self.grants.revoke(self.rows[self.list.indexOfTopLevelItem(item)])
        self.fill()

    def _revoke_all(self):
        if QMessageBox.question(self, "Forestry Toolkit", tr("Take back everything that was allowed?")) \
                == QMessageBox.StandardButton.Yes:
            self.grants.revoke_all()
            self.fill()
