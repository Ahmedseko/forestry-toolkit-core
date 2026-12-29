"""The conversation with the optional assistant."""
import html

from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtGui import QColor, QDesktopServices, QTextCursor, QTextDocument, QTextDocumentFragment
from qgis.PyQt.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy,
                                 QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from ..ai import providers
from ..ai.session import Session
from ..assist import policy
from ..i18n import tr
from .tools import open_settings, theme

SUGGESTIONS = (
    "Which layers are in this project, and what can I do with them?",
    "Which tool do I need to count the trees in my orthophoto?",
    "Check the active layer for problems and explain them to me.",
    "Help me to write an expression that classifies trees by diameter.",
)


class Transcript(QTextBrowser):
    """Never loads pictures or opens addresses by itself: the text comes from a model that read foreign data."""

    def loadResource(self, kind, url):  # noqa: N802
        return None


class ChatPanel(QWidget):
    def __init__(self, iface, gateway):
        super().__init__()
        self.iface, self.session = iface, Session(gateway)
        self.provider, self.model = QComboBox(), QComboBox()
        self.provider.setAccessibleName(tr("Service"))
        self.provider.setToolTip(tr("The service that runs the model. Changing it starts a new conversation."))
        self.provider.addItem(tr("Choose a service"), "")
        for key, p in providers.PROVIDERS.items():
            self.provider.addItem(tr(p.title), key)
        self.provider.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model.setEditable(True)
        self.model.setAccessibleName(tr("Model"))
        self.model.setToolTip(tr("The model that answers. Test the connection in the settings to fill this list."))
        self.model.lineEdit().setPlaceholderText(tr("Model"))
        self.model.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.clear = QToolButton()
        self.clear.setIcon(theme("/console/iconClearConsole.svg"))
        self.clear.setAutoRaise(True)
        self.clear.setToolTip(tr("New conversation: delete this one"))
        self.clear.setAccessibleName(self.clear.toolTip())
        self.view = Transcript()
        self.view.setOpenLinks(False)
        self.view.setAccessibleName(tr("Conversation"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText(tr("Ask something about your project"))
        self.input.setToolTip(tr("Enter sends the message, Shift+Enter starts a new line"))
        self.input.setAccessibleName(tr("Message"))
        self.input.setFixedHeight(self.input.fontMetrics().lineSpacing() * 3 + 14)
        self.input.setTabChangesFocus(True)
        self.input.installEventFilter(self)
        self.button = QPushButton()

        top, bottom = QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.provider, 1)
        top.addWidget(self.model, 1)
        top.addWidget(self.clear)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.input)
        layout.addLayout(bottom)

        self.log = []  # (kind, text) of this conversation, to draw it again
        self.reload()
        self.provider.currentIndexChanged.connect(self._choose_provider)
        self.model.currentTextChanged.connect(self._choose_model)
        self.clear.clicked.connect(self._clear)
        self.button.clicked.connect(self._button)
        self.view.anchorClicked.connect(self._link)
        self.session.added.connect(self._add)
        self.session.changed.connect(self._update)

    # ---- service and model
    def reload(self):
        """Take over the settings, for example after the settings page was closed."""
        chosen = policy.setting("provider", "")
        if chosen not in providers.PROVIDERS:
            chosen = ""
        self.provider.blockSignals(True)
        self.provider.setCurrentIndex(max(0, self.provider.findData(chosen)))
        self.provider.blockSignals(False)
        self.model.blockSignals(True)
        self.model.clear()
        if chosen:
            self.model.addItems([m for m in policy.setting(f"models_{chosen}", "").split("\n") if m])
            self.model.setEditText(policy.setting(f"model_{chosen}", providers.PROVIDERS[chosen].model))
        self.model.setEnabled(bool(chosen))
        self.model.blockSignals(False)
        self._update()
        if not self.log:
            self._welcome()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.reload()

    def event(self, event):
        if event.type() == QEvent.Type.WindowActivate:  # the settings window, opened from anywhere, was just closed
            self.reload()
        return super().event(event)

    def _choose_provider(self):
        policy.set_setting("provider", self.provider.currentData())
        self._clear()
        self.reload()

    def _choose_model(self, name):
        if self.provider.currentData():
            policy.set_setting(f"model_{self.provider.currentData()}", name.strip())

    # ---- what is needed before the first message
    def _problem(self):
        """(text, link) of what the user has to do first, or None."""
        self._destination = None
        try:
            service = providers.current()
        except ValueError as e:
            return html.escape(tr(str(e))), ("settings:", tr("Open the settings"))
        if not providers.is_local(service.url) and policy.setting(f"consent_url_{service.provider}", "") != service.url:
            self._destination = (service.provider, service.url)
            text = tr(
                "<b>Your messages will go to {service} ({host}).</b><br>Review each project result before sharing "
                "it. Approved results stay in the conversation and are sent again with later messages until you "
                "clear it. Check the service's privacy and pricing terms first.")
            return text.format(service=providers.PROVIDERS[service.provider].title,
                               host=html.escape(service.url)), ("consent:", tr("I understand, start"))
        return None

    def _welcome(self):
        self.view.clear()
        problem = self._problem()
        if problem:
            text, (link, label) = problem
            self.view.setHtml(f'<p>{text}</p><p><a href="{link}">{html.escape(label)}</a></p>')
        else:
            self.view.setHtml("<p>" + html.escape(tr(
                "The assistant looks at your project, explains tools and runs them when you allow it. It can be wrong: "
                "check what matters.")) + "</p><p>" + html.escape(tr("For example:")) + "</p><ul>" + "".join(
                f'<li><a href="ask:{i}">{html.escape(tr(s))}</a></li>' for i, s in enumerate(SUGGESTIONS)) + "</ul>")

    # ---- conversation
    def _update(self):
        busy, (sent, received) = self.session.busy, self.session.tokens
        self.button.setText(tr("Stop") if busy else tr("Send"))
        self.button.setIcon(theme("/mActionStop.svg" if busy else "/mActionArrowRight.svg"))
        self.provider.setEnabled(not busy)
        self.model.setEnabled(not busy and bool(self.provider.currentData()))
        tokens = tr("{sent} tokens sent, {received} received").format(
            sent=f"{sent:,}", received=f"{received:,}") if sent or received else ""
        self.status.setText(" · ".join(x for x in (self.session.activity, tokens) if x))

    def _button(self):
        if self.session.busy:
            self.session.stop()
        else:
            self._send(self.input.toPlainText().strip())

    def _send(self, text):
        if not text or self.session.busy:
            return
        if self._problem():
            self._clear()
            return
        if not self.log:
            self.view.clear()
        try:
            self.session.send(text)
        except ValueError as e:
            self._add("error", str(e))
            return
        self.input.clear()

    def _clear(self):
        self.session.clear()
        self.log.clear()
        self._welcome()
        self._update()

    def _add(self, kind, text):
        if not self.log:
            self.view.clear()
        self.log.append((kind, text))
        bar = self.view.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 4
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if len(self.log) > 1:
            cursor.insertBlock()
        plain = html.escape(text).replace("\n", "<br>")
        muted = self.palette().color(self.foregroundRole())
        muted = QColor(muted.red(), muted.green(), muted.blue(), 170).name(QColor.NameFormat.HexArgb)
        if kind == "assistant":
            document = QTextDocument()
            document.setDefaultFont(self.view.font())
            feature = QTextDocument.MarkdownFeature
            flags = getattr(QTextDocument, "MarkdownFeatures", feature)  # Qt 5 has an own type for combined flags
            document.setMarkdown(text, flags(feature.MarkdownNoHTML | feature.MarkdownDialectGitHub))
            cursor.insertFragment(QTextDocumentFragment(document))
        elif kind == "user":
            back = self.palette().alternateBase().color().name()
            cursor.insertHtml(f'<table width="100%" cellpadding="6" bgcolor="{back}"><tr><td>{plain}</td></tr></table>')
        elif kind == "error":
            cursor.insertHtml(f'<b>{tr("That did not work.")}</b> {plain} <a href="retry:">{tr("Try again")}</a>')
        else:
            prefix = tr("Also sent: ") if kind == "context" else ""
            cursor.insertHtml(f'<span style="color:{muted}"><small>{prefix}{plain}</small></span>')
        if follow or kind == "user":
            bar.setValue(bar.maximum())

    def _link(self, url):
        kind = url.scheme()
        if kind == "ask" and not self.log and url.path() in {str(i) for i in range(len(SUGGESTIONS))}:
            self._send(tr(SUGGESTIONS[int(url.path())]))
        elif kind == "retry" and self.log and self.log[-1][0] == "error" and not self._problem():
            try:
                self.session.send("")
            except ValueError as e:
                self._add("error", str(e))
        elif kind == "settings":
            open_settings(self.iface)
            self.reload()
        elif kind == "consent" and not self.log and self._destination:
            name, address = self._destination
            policy.set_setting(f"consent_url_{name}", address)
            self._welcome()
            self.input.setFocus()
        elif kind in ("http", "https") and QMessageBox.question(self, "Forestry Toolkit", tr(
                "Open this address in the browser?") + "\n\n" + url.toString()) == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(url)

    def eventFilter(self, widget, event):  # noqa: N802
        if (widget is self.input and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self._send(self.input.toPlainText().strip())
            return True
        return super().eventFilter(widget, event)
