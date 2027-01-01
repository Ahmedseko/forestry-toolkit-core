"""The question an AI client has for the user, shown above everything else in the panel."""
import html
from urllib.parse import urlsplit

from qgis.core import QgsApplication, QgsProject
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import (QAbstractScrollArea, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
                                 QPushButton, QRadioButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout,
                                 QWidget)

from ..i18n import tr
from .style import colour, link, muted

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
EFFECTS = {
    "info": "Nothing changes.",
    "view": "Changes what the map shows. Your data does not change.",
    "data": "Nothing changes.",
    "write": "Adds a new layer or file, or changes a style. Existing data does not change.",
    "network": "Uses a web service and adds the result. Existing data does not change.",
    "edit": "Changes existing data, or saves the project.",
    "delete": "Deletes features from a layer.",
}
AFTER = {
    "ask": "Nothing yet. You are asked again before the result goes to the client.",
    "allow": "Names, counts and totals of the result go to the client without another question.",
    "deny": "Nothing: sharing is switched off.",
    "": "Nothing from your project.",
}
# How long a yes may last: (label, what it covers). Which of these a question offers, the permission engine decides.
CHOICES = {
    "once": ("Allow once", "Only this request."),
    "session": ("Allow for this session",
                "This client, this tool: until QGIS or the project closes, or “Stop all work”."),
    "project": ("Always allow in this project", "This client, this tool, this saved project."),
    "tool": ("Always allow this tool", "This client, this tool, in every project."),
}


def _plain(value):
    return "–" if value is None or value == [] or value == {} or value == "" else str(value)


def _flat(value):
    return not isinstance(value, (dict, list)) or (isinstance(value, dict)
                                                   and not any(isinstance(v, (dict, list)) for v in value.values()))


def readable(value, pad=""):
    """Data as lines that a person can read. Every value stays: this is what the user is asked to approve."""
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                lines += [f"{pad}{key}:", readable(item, pad + "    ")]
            else:
                lines.append(f"{pad}{key}: {_plain(item)}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not any(isinstance(item, (dict, list)) for item in value):
            return pad + ", ".join(map(_plain, value))
        if all(isinstance(item, dict) and _flat(item) for item in value):
            return "\n".join(f"{pad}{n}. " + "  ·  ".join(f"{k} {_plain(v)}" for k, v in item.items())
                             for n, item in enumerate(value, 1))
        return "\n".join(readable(item, pad) for item in value)
    return pad + _plain(value)


def destination(who):
    """Where what is shared ends up."""
    kind, *rest = who.split("|")
    if kind != "assistant" or len(rest) < 3:
        return tr("A program on this computer that connects over MCP. It may send on what it receives.")
    if rest[2] == "local":
        return tr("A model that runs on this computer.")
    return tr("Outside this computer: {host}").format(host=urlsplit(rest[1]).hostname or "?")


def _names(arguments):
    """The layers or files that a call names, by their names."""
    found = []
    for key in ("layer", "layers", "file"):
        values = arguments.get(key)
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, str) and value:
                layer = QgsProject.instance().mapLayer(value)
                found.append(layer.name() if layer else value)
    return ", ".join(found)


def _amount(content):
    """A few words about how much a result holds."""
    if not isinstance(content, dict):
        return tr("the result below")
    names = [f"{key} ({len(value)})" if isinstance(value, list) and value else str(key) for key, value in content.items()]
    return ", ".join(names[:8]) + (" …" if len(names) > 8 else "")


class ApprovalPanel(QFrame):
    """Shows the oldest waiting approval. No button is the default one, so Enter never allows anything by accident."""

    def __init__(self, gateway):
        super().__init__()
        self.gateway, self.approval = gateway, None
        self.setObjectName("ForestryApproval")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        icon = QLabel()
        icon.setPixmap(QgsApplication.getThemeIcon("/mIconWarning.svg").pixmap(QSize(18, 18)))
        self.title, self.facts, self.heading = QLabel(), QLabel(), QLabel()
        for label in (self.title, self.facts, self.heading):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.summary, self.detail = QPlainTextEdit(), QPlainTextEdit()
        for box, name in ((self.summary, tr("What will happen")), (self.detail, tr("Technical details"))):
            box.setReadOnly(True)
            box.setTabChangesFocus(True)
            box.setAccessibleName(name)
        self.more = QToolButton()
        self.more.setText(tr("Technical details"))
        self.more.setToolTip(tr("The exact text that the client sent, or that it would receive"))
        self.more.setAutoRaise(True)
        self.more.setCheckable(True)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more.toggled.connect(self._technical)

        content = QWidget()
        inside = QVBoxLayout(content)
        inside.setContentsMargins(0, 0, 4, 0)
        inside.setSpacing(4)
        for widget in (self.facts, self.heading, self.picture, self.summary, self.more, self.detail):
            inside.addWidget(widget)
        inside.addStretch()
        # The choice and its buttons stay outside the scroll area: what is being decided is never scrolled away.
        decision = QVBoxLayout()
        decision.setSpacing(2)
        self.question, self.separate = QLabel(), QLabel()
        for label in (self.question, self.separate):
            label.setWordWrap(True)
            decision.addWidget(label)
        self.group, self.choices = QButtonGroup(self), {}
        for choice, (label, about) in CHOICES.items():
            self.choices[choice] = button = QRadioButton(tr(label))
            button.setToolTip(tr(about))
            button.toggled.connect(lambda on, c=choice: on and self.about.setText(tr(CHOICES[c][1])))
            self.group.addButton(button)
            decision.addWidget(button)
        self.about, self.why = muted(QLabel()), muted(QLabel())
        for label in (self.about, self.why):
            label.setWordWrap(True)
            decision.addWidget(label)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(content)
        # The description gives way when the panel is short; a fixed height would push widgets over each other.
        self.scroll.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        self.scroll.setMinimumHeight(60)

        self.allow, self.deny = QPushButton(tr("Allow")), QPushButton(tr("Deny"))
        self.allow.setIcon(QgsApplication.getThemeIcon("/mIconSuccess.svg"))
        self.deny.setIcon(QgsApplication.getThemeIcon("/mTaskCancel.svg"))
        buttons = QHBoxLayout()
        for button in (self.allow, self.deny):
            button.setAutoDefault(False)
            buttons.addWidget(button, 1)
        self.allow.clicked.connect(self._allow)
        self.deny.clicked.connect(lambda: self.approval.decide("deny"))
        self.manage = QLabel()
        self.manage.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
        self.manage.linkActivated.connect(lambda _: self._manage())

        top = QHBoxLayout()
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.title, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.scroll)
        layout.addLayout(decision)
        layout.addLayout(buttons)
        layout.addWidget(self.manage, 0, Qt.AlignmentFlag.AlignRight)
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
        shares = approval.content is not None or approval.tier == "data"
        arguments, tool = approval.call.arguments, approval.call.tool
        self.setStyleSheet(f"#ForestryApproval {{ border: 2px solid {colour(self, 'warning')}; border-radius: 4px; }}")
        action = tr(tool.title)
        if arguments.get("algorithm"):
            action += f" ({arguments['algorithm']})"
        sent = (tr("The result below: {what}").format(what=_amount(approval.content)) if shares
                else tr(AFTER[approval.then]))
        rows = [(tr("Asked by"), approval.call.client), (tr("Goes to"), destination(approval.call.who)),
                (tr("Action"), action), (tr("Input"), _names(arguments)),
                (tr("Permission"), tr("Send a result to the client") if shares else tr(TIER_TEXTS[approval.tier])),
                (tr("Data sent"), sent), (tr("Your project"), tr(EFFECTS["data" if shares else approval.tier]))]
        self.facts.setText("".join(f"<p style='margin:1px 0'><b>{html.escape(name)}:</b> {html.escape(str(value))}</p>"
                                   for name, value in rows if value))
        self.heading.setText(f"<b>{html.escape(tr('This is what would be sent:') if shares else tr('What would happen:'))}"
                             "</b>")
        if shares:
            text = readable(approval.content) if approval.content is not None else approval.detail
        else:
            text = approval.preview or readable(arguments) or tr("No further details.")
        self.summary.setPlainText(text)
        self.detail.setPlainText(approval.detail)
        self.more.setChecked(False)
        self._technical(False)
        reasons = []
        for choice, button in self.choices.items():
            allowed = choice in approval.choices
            reason = "" if allowed else tr(self.gateway.grants.why_not(choice, approval.tier, approval.raw,
                                                                       approval.call.who))
            button.setEnabled(allowed)
            button.setToolTip(reason or tr(CHOICES[choice][1]))
            if reason and reason not in reasons:
                reasons.append(reason)
        self.choices["once"].setChecked(True)  # never a choice that lasts unless the user picks it
        self.about.setText(tr(CHOICES["once"][1]))
        self.why.setText("\n".join(reasons))
        question = tr("Running this is already allowed.") if approval.allowed else tr("How long may this be allowed?")
        self.question.setText(f"<b>{html.escape(question)}</b>")
        separate = ""
        if approval.method:
            separate = (tr("Only the method needs your confirmation. You are asked again when the method, a value or "
                           "an input layer changes.") if approval.allowed else
                        tr("The choice is for running the tool. The method is confirmed separately."))
        self.separate.setText(separate)
        self.separate.setVisible(bool(separate))
        for widget in (*self.choices.values(), self.about):
            widget.setVisible(not approval.allowed)
        self.why.setVisible(bool(reasons) and not approval.allowed)
        self.allow.setText(tr("Confirm method") if approval.allowed else tr("Allow"))
        self.manage.setText(link(self, "#", tr("Manage permissions")))
        self.picture.setVisible(approval.picture is not None)
        if approval.picture:
            image = QPixmap()
            image.loadFromData(approval.picture.png)
            image = image.scaled(QSize(max(200, self.width() - 60), 200), Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            self.picture.setPixmap(image)
            self.picture.setFixedHeight(image.height())
        for box, most in ((self.summary, 160), (self.detail, 200)):
            lines = box.document().blockCount()
            box.setFixedHeight(min(most, box.fontMetrics().lineSpacing() * (lines + 1) + 12))
        self.scroll.verticalScrollBar().setValue(0)
        self._fit()

    def _technical(self, on):
        self.more.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.detail.setVisible(on)
        self._fit()

    def _fit(self):
        """As high as its content, but the tabs below keep their status and stop buttons in sight."""
        window = self.window().height() if self.window() is not self else 900
        wanted = self.scroll.widget().sizeHint().height() + 4
        self.scroll.setMaximumHeight(min(wanted, max(200, int(window * 0.45))))
        self.scroll.updateGeometry()

    def _allow(self):
        self.approval.decide(next(c for c, button in self.choices.items() if button.isChecked()))

    def _manage(self):
        from .permissions import PermissionDialog
        PermissionDialog(self.gateway, self).exec()
