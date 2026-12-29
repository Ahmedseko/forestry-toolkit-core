"""The question an AI client has for the user, shown above everything else in the panel."""
import html

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QPushButton, QSizePolicy,
                                 QVBoxLayout)

from ..i18n import tr

# What a permission means, in the words of the user. Also used by the permission settings.
TIER_TEXTS = {
    "info": "See the names and structure of layers and tools",
    "view": "Change the map view, the selection and which layers are visible",
    "data": "Read contents: attribute values, coordinates, statistics, map pictures",
    "write": "Create new layers and files, change styles",
    "network": "Use a web service",
    "edit": "Change existing features, save the project",
    "delete": "Delete features",
}


# How long a yes may be remembered. Which of these a question offers, the permission engine decides.
CHOICE_TEXTS = {
    "session": "Allow for this session",
    "project": "Always allow in this project",
    "tool": "Always allow this tool",
}


class ApprovalPanel(QFrame):
    """Shows the oldest waiting approval. No button is the default one, so Enter never allows anything by accident."""

    def __init__(self, gateway):
        super().__init__()
        self.gateway, self.approval = gateway, None
        self.setObjectName("ForestryApproval")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.setStyleSheet("#ForestryApproval { border: 2px solid #d9822b; border-radius: 4px; }")
        icon = QLabel()
        icon.setPixmap(QgsApplication.getThemeIcon("/mIconWarning.svg").pixmap(QSize(18, 18)))
        self.title, self.meaning = QLabel(), QLabel()
        for label in (self.title, self.meaning):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(170)
        self.detail.setAccessibleName(tr("What will happen"))
        self.once = QPushButton(tr("Allow once"))
        self.more, self.menu = QPushButton(tr("Allow…")), QMenu(self)
        self.more.setMenu(self.menu)
        self.choices = {}
        for choice, text in CHOICE_TEXTS.items():
            self.choices[choice] = action = self.menu.addAction(tr(text))
            action.triggered.connect(lambda _=False, c=choice: self.approval.decide(c))
        self.deny = QPushButton(tr("Deny"))
        top, buttons = QHBoxLayout(), QHBoxLayout()
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.title, 1)
        for button, choice in ((self.once, "once"), (self.more, None), (self.deny, "deny")):
            button.setAutoDefault(False)
            if choice:
                button.clicked.connect(lambda _=False, c=choice: self.approval.decide(c))
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        for widget in (self.meaning, self.picture, self.detail):
            layout.addWidget(widget)
        layout.addLayout(buttons)
        self.hide()
        gateway.changed.connect(self.refresh)

    def refresh(self):
        waiting = list(self.gateway.approvals)
        approval = waiting[0] if waiting else None
        if approval is not self.approval:
            self.approval = approval
            if approval:
                self._show(approval)
            self.setVisible(approval is not None)
        if waiting:
            more = tr(" ({count} more waiting)").format(count=len(waiting) - 1) if len(waiting) > 1 else ""
            self.title.setText(tr("<b>{client}</b> wants to {action}").format(
                client=html.escape(approval.call.client), action=html.escape(tr(approval.call.tool.title))) + more)

    def _show(self, approval):
        shares = approval.tier == "data"
        # Sharing asks in the data tier whatever the tool is, so its permission text would describe the wrong thing.
        self.meaning.setText(tr("This is exactly what would be sent:") if shares else
                             tr("Permission: {permission}.").format(permission=tr(TIER_TEXTS[approval.tier])) + " "
                             + tr("This is what would happen:"))
        self.detail.setPlainText(approval.detail)
        self.more.setVisible(len(approval.choices) > 1)
        for choice, action in self.choices.items():
            action.setVisible(choice in approval.choices)
        self.picture.setVisible(approval.picture is not None)
        if approval.picture:
            image = QPixmap()
            image.loadFromData(approval.picture.png)
            image = image.scaled(QSize(max(200, self.width() - 40), 220), Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            self.picture.setPixmap(image)
            self.picture.setFixedHeight(image.height())
