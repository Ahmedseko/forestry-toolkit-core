"""Control panel of the MCP server: on and off, clients and their tokens, permissions, and what clients did."""
import html
import time

from qgis.core import QgsSettings
from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt.QtCore import QSize, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QFontDatabase
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                                 QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                                 QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..assist import policy
from ..assist.gateway import TOOLS, log_path
from ..i18n import tr
from ..mcp import clients
from ..mcp.server import DEFAULT_PORT, PORT
from .approvals import TIER_TEXTS
from .style import link
from .tools import open_settings, theme

MODES = {"allow": "Allow", "ask": "Ask", "deny": "Never"}
HOW = {
    "claude_code": "Run this command in a terminal, in the folder where you use Claude Code:",
    "claude_desktop": "Add this to the file claude_desktop_config.json (in Claude Desktop: Settings > Developer > Edit "
                      "Config). Then restart Claude Desktop:",
    "codex": "Add this to the file config.toml in the folder .codex of your home folder:",
    "other": "Settings for clients that read a JSON file with mcpServers. The client must support Streamable HTTP:",
}
STATUS = {"done": ("/mIconSuccess.svg", "done"), "failed": ("/mIconCritical.svg", "failed"),
          "refused": ("/mIconWarning.svg", "refused"), "cancelled": ("/mTaskTerminated.svg", "stopped")}
RUNNING, CALL = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


def ago(moment):
    seconds = time.time() - moment
    if seconds < 90:
        return tr("just now")
    if seconds < 5400:
        return tr("{n} minutes ago").format(n=round(seconds / 60))
    return tr("{n} hours ago").format(n=round(seconds / 3600))


def table(columns, stretch):
    tree = QTreeWidget()
    tree.setHeaderLabels(columns)
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    tree.setIconSize(QSize(14, 14))
    header = tree.header()
    header.setStretchLastSection(False)
    for i in range(len(columns)):
        header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch if i == stretch
                                    else QHeaderView.ResizeMode.ResizeToContents)
    return tree


def group(title, key, collapsed=False):
    """A section that the user can fold; QGIS remembers its state."""
    box = QgsCollapsibleGroupBox(tr(title))
    box.setObjectName(f"forestryToolkit_{key}")
    box.setCollapsed(collapsed)
    return box


class Permissions(QWidget):
    """What AI clients and the assistant may do. Every change counts from the next call on."""

    def __init__(self):
        super().__init__()
        self.setObjectName("forestryPermissions")
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)  # beside a list, long wrapped labels are cut off
        self.read_only = QCheckBox(tr("Read only"))
        note = QLabel(tr("Refuses everything that creates, changes or deletes something, and every web service."))
        note.setWordWrap(True)
        note.setIndent(self.read_only.iconSize().width() + 6)
        self.read_only.setChecked(policy.setting("read_only", True))
        self.read_only.toggled.connect(self._read_only)
        form.addRow(self.read_only)
        form.addRow(note)
        self.combos = {}
        for tier, modes in policy.TIERS.items():
            combo = QComboBox()
            for mode in sorted(modes, key=list(MODES).index):
                combo.addItem(tr(MODES[mode]), mode)
            saved = policy.setting(f"tier_{tier}", modes[0])
            combo.setCurrentIndex(combo.findData(saved if saved in modes else modes[0]))
            combo.currentIndexChanged.connect(
                lambda _, t=tier, c=combo: policy.set_setting(f"tier_{t}", c.currentData()))
            label = QLabel(tr(TIER_TEXTS[tier]))
            label.setWordWrap(True)
            label.setBuddy(combo)
            form.addRow(label, combo)
            self.combos[tier] = combo
        self._read_only(self.read_only.isChecked())

    def _read_only(self, on):
        """A blocked kind of action says so; the saved choice comes back when Read only is switched off."""
        policy.set_setting("read_only", on)
        for tier in policy.READ_ONLY_BLOCKS:
            combo = self.combos[tier]
            combo.blockSignals(True)
            if combo.findData("blocked") >= 0:
                combo.removeItem(combo.findData("blocked"))
            if on:
                combo.insertItem(0, tr("Blocked (Read only)"), "blocked")
                combo.setCurrentIndex(0)
            else:
                saved = policy.setting(f"tier_{tier}", policy.TIERS[tier][0])
                combo.setCurrentIndex(combo.findData(saved if saved in policy.TIERS[tier] else policy.TIERS[tier][0]))
            combo.blockSignals(False)
            combo.setEnabled(not on)


class AddClient(QDialog):
    """Creates a token and shows once how to connect with it."""

    def __init__(self, parent, url):
        super().__init__(parent)
        self.url = url
        self.setWindowTitle(tr("Add an AI client"))
        self.setMinimumWidth(520)
        self.kind, self.name = QComboBox(), QLineEdit()
        for kind, title in clients.KINDS.items():
            self.kind.addItem(tr(title), kind)
        self.kind.currentTextChanged.connect(self.name.setText)
        self.name.setText(self.kind.currentText())
        self.name.setMaxLength(40)
        self.how, self.text = QLabel(), QPlainTextEdit()
        self.how.setWordWrap(True)
        self.text.setReadOnly(True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.warning = QLabel(tr("The text contains the token of this client and is shown only now. Whoever has it can use "
                                 "the tools from a program on this computer, within your permissions. Do not share it "
                                 "and do not put it in a file that you publish."))
        self.warning.setWordWrap(True)
        self.create = QPushButton(tr("Create token"))
        self.copy = QPushButton(theme("/mActionEditCopy.svg"), tr("Copy"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(self.create, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.copy, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        self.create.clicked.connect(self._create)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        rights = QLabel(tr("The program can then see the list of tools. QGIS shows you everything from your project "
                           "before it is sent to the program, and asks before the program changes something."))
        rights.setWordWrap(True)
        form, layout = QFormLayout(), QVBoxLayout(self)
        layout.addWidget(rights)
        form.addRow(tr("Program"), self.kind)
        form.addRow(tr("Name in this panel"), self.name)
        layout.addLayout(form)
        for widget in (self.how, self.text, self.warning, buttons):
            layout.addWidget(widget)
        for widget in (self.how, self.text, self.warning, self.copy):
            widget.hide()

    def _create(self):
        kind = self.kind.currentData()
        name, token = clients.add(self.name.text().strip() or tr(clients.KINDS[kind]))
        self.name.setText(name)
        self.how.setText(tr(HOW[kind]))
        self.text.setPlainText(clients.config(kind, self.url, token)[1])
        for widget in (self.kind, self.name, self.create):
            widget.setEnabled(False)
        for widget in (self.how, self.text, self.warning, self.copy):
            widget.show()
        self.copy.setFocus()


class McpPanel(QWidget):
    def __init__(self, iface, gateway, server):
        super().__init__()
        self.iface, self.gateway, self.server = iface, gateway, server
        self.state, self.address = QLabel(), QLineEdit()
        self.state.setTextFormat(Qt.TextFormat.RichText)
        self.state.setWordWrap(True)
        self.address.setReadOnly(True)
        self.address.setToolTip(tr("Address for clients on this computer"))
        self.address.setAccessibleName(self.address.toolTip())
        self.power = QPushButton()
        self.pause = QPushButton()
        self.pause.setToolTip(tr("Refuse new calls for a while. Clients stay connected."))
        self.halt = QPushButton(theme("/mTaskCancel.svg"), tr("Stop all work"))
        self.halt.setToolTip(tr("Cancel everything that AI clients started, decline waiting questions and forget what you "
                                "allowed until QGIS closes"))
        self.power.clicked.connect(self._power)
        self.pause.clicked.connect(lambda: gateway.set_paused(not gateway.paused))
        self.halt.clicked.connect(gateway.stop)
        row = QHBoxLayout()
        for button in (self.power, self.pause):
            row.addWidget(button)
        self.allowed = QPushButton(theme("/mIconCertificate.svg"), tr("Permission Manager…"))
        self.allowed.setToolTip(tr("See, change and take back what you allowed"))
        self.allowed.clicked.connect(self._allowed)

        self.clients = table([tr("Client"), tr("Last request")], 0)
        self.clients.setMaximumHeight(110)
        self.no_clients = QLabel(tr("No client yet. Add one to get its token and the text for its settings."))
        self.no_clients.setWordWrap(True)
        add = QPushButton(theme("/symbologyAdd.svg"), tr("Add client…"))
        self.revoke = QPushButton(theme("/symbologyRemove.svg"), tr("Remove"))
        self.revoke.setToolTip(tr("The token of this client stops working at once"))
        add.clicked.connect(self._add)
        self.revoke.clicked.connect(self._revoke)
        self.clients.currentItemChanged.connect(lambda item, _: self.revoke.setEnabled(item is not None))
        clients_box = group("Clients", "clients")
        # Refreshes show and hide these widgets. One level down, that cannot undo the folding of the section.
        inside = QWidget()
        QVBoxLayout(clients_box).addWidget(inside)
        clients_layout, client_row = QVBoxLayout(inside), QHBoxLayout()
        clients_layout.setContentsMargins(0, 0, 0, 0)
        client_row.addWidget(add)
        client_row.addWidget(self.revoke)
        client_row.addStretch()
        for widget in (self.no_clients, self.clients):
            clients_layout.addWidget(widget)
        clients_layout.addLayout(client_row)

        permissions = group("Permissions", "permissions", collapsed=True)
        permissions_layout = QVBoxLayout(permissions)
        note = QLabel(html.escape(tr("What each kind of action may do. Read only is for MCP clients; the assistant has "
                                     "its own mode on its tab.")) + " " + link(self, "#", tr("Folders and limits")))
        note.setWordWrap(True)
        note.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
        note.linkActivated.connect(lambda _: open_settings(iface))
        permissions_layout.addWidget(note)
        permissions_layout.addWidget(Permissions())
        self.permissions = permissions

        self.activity = table([tr("Time"), tr("Action"), tr("Result")], 1)
        self.activity.setMinimumHeight(140)
        self.cancel = QPushButton(theme("/mTaskCancel.svg"), tr("Cancel"))
        self.cancel.setToolTip(tr("Cancel the selected running call"))
        log = QPushButton(theme("/mIconFolderOpen.svg"), tr("Open the log"))
        log.setToolTip(tr("All calls are recorded in this file on your computer"))
        self.cancel.clicked.connect(self._cancel)
        log.clicked.connect(self._open_log)
        self.activity.currentItemChanged.connect(lambda *_: self._can_cancel())
        activity_box = group("Activity", "activity")
        activity_layout, activity_row = QVBoxLayout(activity_box), QHBoxLayout()
        activity_row.addWidget(self.cancel)
        activity_row.addWidget(log)
        activity_row.addStretch()
        activity_layout.addWidget(self.activity)
        activity_layout.addLayout(activity_row)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        for box in (clients_box, permissions):
            layout.addWidget(box)
        layout.addWidget(activity_box, 1)
        layout.addStretch()  # takes the room when the sections are folded, so the status stays at the top
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # Above the scrolling part: the state and the ways to stop stay in sight.
        outer.addWidget(self.state)
        outer.addWidget(self.address)
        outer.addLayout(row)
        outer.addWidget(self.halt)  # its own line, so that a narrow panel can never cut it off
        outer.addWidget(self.allowed)
        outer.addWidget(scroll, 1)

        self.later = QTimer(self)  # calls can change many times a second
        self.later.setSingleShot(True)
        self.later.timeout.connect(self.refresh)
        gateway.changed.connect(self._soon)
        self.clock = QTimer(self)
        self.clock.timeout.connect(lambda: self.isVisible() and self._clients())
        self.clock.start(30_000)
        self.refresh()

    def _soon(self):
        if not self.later.isActive():
            self.later.start(200)

    # ---- content
    def refresh(self):
        running, paused = self.server.running, self.gateway.paused
        colour, text = ("#d9822b", tr("Paused: new calls are refused")) if paused else (
            ("#4c9a4f", tr("On: listening on this computer only")) if running else ("#8a8f94", tr("Off")))
        self.state.setText(f'<span style="color:{colour}; font-size:large">●</span> <b>{text}</b>')
        self.address.setText(self.server.url)
        self.address.setVisible(running)
        self.power.setText(tr("Switch off") if running else tr("Switch on"))
        self.power.setIcon(theme("/mActionStop.svg" if running else "/mActionStart.svg"))
        self.pause.setText(tr("Continue") if paused else tr("Pause"))
        self.pause.setIcon(theme("/temporal_navigation/forward.svg" if paused else "/temporal_navigation/pause.svg"))
        self._clients()
        self._activity()

    def _clients(self):
        current = self.clients.currentItem().text(0) if self.clients.currentItem() else None
        known, seen = clients.load(), self.server.last_seen()
        self.clients.clear()
        for client in known:
            name = client["name"]
            item = QTreeWidgetItem(self.clients, [name, ago(seen[name]) if name in seen else "–"])
            item.setToolTip(0, tr("Added on {date}").format(date=client["created"]))
            if name == current:
                self.clients.setCurrentItem(item)
        self.clients.setVisible(bool(known))
        self.no_clients.setVisible(not known)
        self.revoke.setVisible(bool(known))
        self.revoke.setEnabled(self.clients.currentItem() is not None)

    def _activity(self):
        current = self.activity.currentItem().data(0, CALL) if self.activity.currentItem() else None
        self.activity.clear()
        for running in [*(r for r in self.gateway.runs.values() if r.status == "running"),
                        *(c for c in list(self.gateway.calls.values()) if c.tool.name != "processing_run")]:
            tool = getattr(running, "tool", None)
            title = tr(tool.title) if tool else running.algorithm.displayName()
            percent = "…" if running.percent is None else f"{running.percent:.0f} %"
            self._row(running.started, running.client, title, percent, "/mTaskRunning.svg", running.message,
                      str(running.id), running)
        for i, entry in enumerate(reversed(self.gateway.history)):
            icon, status = STATUS[entry["status"]]
            tool = TOOLS.get(entry["tool"])
            tip = "\n".join(x for x in (entry["tool"], entry["arguments"], entry["note"],
                                        tr("{seconds} seconds").format(seconds=entry["seconds"])) if x)
            self._row(entry["time"], entry["client"], tr(tool.title) if tool else entry["tool"], tr(status), icon, tip,
                      f"h{len(self.gateway.history) - i}", None)
        for i in range(self.activity.topLevelItemCount()):
            if current and self.activity.topLevelItem(i).data(0, CALL) == current:
                self.activity.setCurrentItem(self.activity.topLevelItem(i))
        self._can_cancel()

    def _row(self, moment, client, title, status, icon, tip, key, running):
        when = moment[11:16] if isinstance(moment, str) else time.strftime("%H:%M", time.localtime(moment))
        item = QTreeWidgetItem(self.activity, [when, f"{client}: {title}", status])
        item.setIcon(2, theme(icon))
        for column in range(3):
            item.setToolTip(column, f"{client}: {title}\n{tip}".strip())
        item.setData(0, CALL, key)
        item.setData(0, RUNNING, running)

    def _can_cancel(self):
        item = self.activity.currentItem()
        self.cancel.setEnabled(item is not None and item.data(0, RUNNING) is not None)

    # ---- actions
    def _power(self):
        if self.server.running:
            self.server.stop()
        else:
            try:
                self.server.start()
            except ValueError as e:
                QMessageBox.warning(self, "Forestry Toolkit", str(e))
        self.refresh()

    def _add(self):
        port = QgsSettings().value(PORT, DEFAULT_PORT, type=int)
        AddClient(self, self.server.url or f"http://127.0.0.1:{port}/mcp").exec()
        self._clients()

    def _revoke(self):
        name = self.clients.currentItem().text(0)
        if QMessageBox.question(self, "Forestry Toolkit", tr(
                "Remove '{name}'? Its token stops working at once.").format(name=name)) == QMessageBox.StandardButton.Yes:
            clients.remove(name)
            self.gateway.grants.revoke_client(f"mcp|{name}")  # a new client of the same name starts with nothing
            self._clients()

    def _allowed(self):
        from .permissions import PermissionDialog
        PermissionDialog(self.gateway, self).exec()

    def _cancel(self):
        self.activity.currentItem().data(0, RUNNING).cancel()

    def _open_log(self):
        path = log_path()
        path.touch()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
