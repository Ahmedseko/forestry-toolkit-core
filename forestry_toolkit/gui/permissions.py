"""What the user has allowed: see it, change it and take it back."""
from urllib.parse import urlsplit

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHeaderView, QLabel, QMessageBox, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout)

from ..ai import providers
from ..assist.gateway import TOOLS
from ..assist.grants import is_local
from ..i18n import tr


def who_text(row):
    """A client in words: "Assistant (host, elsewhere)" or the name of an MCP client."""
    kind, *rest = row.get("who", "").split("|")
    if kind != "assistant" or len(rest) < 3:
        return rest[0] if rest else kind
    known = providers.PROVIDERS.get(rest[0])
    service = tr(known.title) if known and rest[0] != "custom" else urlsplit(rest[1]).hostname or rest[1]
    where = tr("this computer") if rest[2] == "local" else tr("elsewhere")
    return tr("Assistant ({service})").format(service=f"{service}, {where}")


def what_text(row):
    if row["scope"] == "trusted":
        return (tr("Trusted project: runs tools and shares names and totals") if is_local(row["who"])
                else tr("Trusted project: runs tools; each result is still asked"))
    tool = TOOLS.get(row.get("tool", ""))
    title = tr(tool.title) if tool else row.get("tool", "")
    if row.get("algorithm"):
        title = f"{title} ({row['algorithm']})"
    return tr("Share the result: {action}").format(action=title) if row.get("tier") == "data" else title


def where_text(scope, row):
    if scope == "session":
        return tr("Until QGIS or the project closes")
    if scope == "tool":
        return tr("Every project")
    return row.get("name") or tr("This project")


def answer_text(scope, deny, row):
    return (tr("Never: {where}") if deny else tr("Allow: {where}")).format(where=where_text(scope, row))


class PermissionDialog(QDialog):
    def __init__(self, gateway, parent=None):
        super().__init__(parent)
        self.grants = gateway.grants
        self.setWindowTitle(tr("What is allowed"))
        self.resize(780, 340)
        note = QLabel(tr("A choice that lasts until QGIS or the project closes is only held in memory; it also ends "
                         "with “Stop all work”. A choice for a project or for every project, and a trusted project, "
                         "is kept in your user profile, never in a project file. Change an answer in the last "
                         "column. Rows, values, coordinates, pictures, web services, changes and deletions are "
                         "asked every time. A client that runs elsewhere can be remembered for less."))
        note.setWordWrap(True)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("Client"), tr("Allowed"), tr("Answer")])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.list.setAccessibleName(tr("What is allowed"))
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.list.header().setStretchLastSection(False)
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
        self.rows, self.answers = [], []
        self.fill()

    def fill(self):
        self.list.clear()
        self.rows, self.answers = self.grants.saved(), []
        for row in self.rows:
            item = QTreeWidgetItem([who_text(row), what_text(row), ""])
            item.setToolTip(0, item.text(0))
            item.setToolTip(1, item.text(1))
            self.list.addTopLevelItem(item)
            choices = [(s, deny) for deny in (False, True) for s in self.grants.scopes(row, deny)]
            if not choices:  # trust in a project: it can only be taken back
                item.setText(2, row.get("name") or tr("This project"))
                self.answers.append(None)
                continue
            now = (row["scope"], bool(row.get("deny")))
            if now not in choices:
                choices.insert(0, now)
            box = QComboBox()
            box.setAccessibleName(tr("Answer"))
            for scope, deny in choices:
                box.addItem(answer_text(scope, deny, row), (scope, deny))
            box.setCurrentIndex(choices.index(now))
            box.activated.connect(lambda _, b=box, r=row: self._change(r, *b.currentData()))
            self.list.setItemWidget(item, 2, box)
            self.answers.append(box)
        for column in (0, 2):
            self.list.resizeColumnToContents(column)
        self.one.setEnabled(False)
        self.every.setEnabled(bool(self.rows))

    def _change(self, row, scope, deny):
        if (scope, deny) != (row["scope"], bool(row.get("deny"))):
            self.grants.change(row, scope, deny)
            # Not at once: the list cannot be rebuilt while one of its boxes is still sending the signal.
            QTimer.singleShot(0, self.fill)

    def _revoke(self):
        for item in self.list.selectedItems():
            self.grants.revoke(self.rows[self.list.indexOfTopLevelItem(item)])
        self.fill()

    def _revoke_all(self):
        if QMessageBox.question(self, "Forestry Toolkit", tr("Take back everything that was allowed?")) \
                == QMessageBox.StandardButton.Yes:
            self.grants.revoke_all()
            self.fill()
