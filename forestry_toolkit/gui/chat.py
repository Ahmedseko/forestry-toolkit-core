"""The conversation with the optional assistant."""
import html

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QDateTime, QEvent, QLocale, QRect, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QBoxLayout, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox,
                                 QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout,
                                 QWidget)

from ..ai import history, providers
from ..ai.session import Session
from ..assist import policy
from ..assist.grants import is_local
from ..i18n import tr
from .messages import AssistantMessage, FileCard, Note, ResultCard, ToolCard, UserMessage
from .options import settings_applied
from .style import colour, link, muted
from .tools import open_settings, theme

SUGGESTIONS = (
    "Which layers are in this project, and what can I do with them?",
    "Which tool do I need to count the trees in my orthophoto?",
    "Check the active layer for problems and explain them to me.",
    "Help me to write an expression that classifies trees by diameter.",
)
MODES = (
    ("read_only", "Read only", "The assistant looks and explains. It changes nothing."),
    ("ask", "Ask before execution", "Every run, change and result is asked for first."),
    ("trusted", "Trusted project", "In this saved project, tools that only add new layers run without asking."),
    ("agent", "Agent mode", "Longer tasks without asking at every step. Ends when QGIS or the project closes."),
)
SPINNER = "·✢✳✶✻✽✻✶✳✢"
NARROW = 340  # below this width the two lists, and the status and token count, get a line each


def _tool_button(text, icon):
    button = QToolButton()
    button.setIcon(theme(icon))
    button.setAutoRaise(True)
    button.setToolTip(text)
    button.setAccessibleName(text)
    return button


class ChatPanel(QWidget):
    def __init__(self, iface, gateway):
        super().__init__()
        self.iface, self.gateway, self.session = iface, gateway, Session(gateway)
        self.entries, self.chat_id = [], history.new_id()  # entries: [[kind, text]], for the history
        self.items, self.cards = [], {}                    # the widgets of the conversation
        self._streaming, self._pieces, self._destination, self._follow, self._frame = None, "", None, True, 0
        self._build()
        self.reload()

        self.provider.currentIndexChanged.connect(self._choose_provider)
        self.model.currentTextChanged.connect(self._choose_model)
        self.mode.activated.connect(self._choose_mode)
        self.clear.clicked.connect(self._clear)
        self.past.clicked.connect(self._history_menu)
        self.rights.clicked.connect(self._permissions)
        self.button.clicked.connect(self._button)
        self.input.textChanged.connect(self._grow)
        self.session.added.connect(self._add)
        self.session.partial.connect(self._partial)
        self.session.tool.connect(self._tool)
        self.session.changed.connect(self._update)
        self._listening = [(signal, slot) for signal, slot in (
            (gateway.changed, self._waiting),
            (settings_applied.changed, self.reload),  # the settings can be opened from the menu too
            (QgsProject.instance().cleared, self._show_mode),
            (QgsProject.instance().readProject, self._show_mode),
            (QgsProject.instance().fileNameChanged, self._show_mode))]
        for signal, slot in self._listening:
            signal.connect(slot)

    def shutdown(self):
        """The plugin is unloaded: keep the chat, stop working and listening."""
        for signal, slot in self._listening:
            signal.disconnect(slot)
        self._listening = []
        self.animation.stop()
        self.redraw.stop()
        self._save()
        self.session.close()

    def _build(self):
        self.provider, self.model, self.mode = QComboBox(), QComboBox(), QComboBox()
        self.provider.setAccessibleName(tr("Service"))
        self.provider.setToolTip(tr("The service that runs the model. Changing it starts a new conversation."))
        self.provider.addItem(tr("Choose a service"), "")
        for key, p in providers.PROVIDERS.items():
            self.provider.addItem(tr(p.title), key)
        self.model.setEditable(True)
        self.model.setAccessibleName(tr("Model"))
        self.model.setToolTip(tr("The model that answers. Test the connection in the settings to fill this list."))
        self.model.lineEdit().setPlaceholderText(tr("Model"))
        self.mode.setAccessibleName(tr("What the assistant may do"))
        for value, label, about in MODES:
            self.mode.addItem(tr(label), value)
            self.mode.setItemData(self.mode.count() - 1, tr(about), Qt.ItemDataRole.ToolTipRole)
        for combo in (self.provider, self.model, self.mode):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            combo.setMinimumWidth(50)
        self.clear = _tool_button(tr("New chat"), "/mActionAdd.svg")
        self.past = _tool_button(tr("Earlier chats"), "/mIconHistory.svg")
        self.rights = _tool_button(tr("Permission Manager"), "/mIconCertificate.svg")
        self.rights.setText(tr("Permissions"))
        self.rights.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setAccessibleName(tr("Conversation"))
        page = QWidget()
        self.column = QVBoxLayout(page)
        self.column.setContentsMargins(2, 2, 6, 2)
        self.column.setSpacing(8)
        self.welcome = QLabel()
        self.welcome.setWordWrap(True)
        self.welcome.setTextFormat(Qt.TextFormat.RichText)
        self.welcome.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.welcome.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
        self.welcome.linkActivated.connect(lambda link: self._link(QUrl(link)))
        self.column.addWidget(self.welcome)
        self.column.addStretch(1)
        self.area.setWidget(page)
        bar = self.area.verticalScrollBar()
        # The view follows the answer only while the user looks at its end.
        bar.valueChanged.connect(lambda value: setattr(self, "_follow", value >= bar.maximum() - 30))
        bar.rangeChanged.connect(lambda _, end: self._follow and bar.setValue(end))

        self.spinner, self.status, self.tokens = QLabel(), QLabel(), QLabel()
        for label in (self.status, self.tokens):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        muted(self.tokens)
        self.tokens.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.animation = QTimer(self)
        self.animation.setInterval(120)
        self.animation.timeout.connect(self._animate)
        self.redraw = QTimer(self)  # a growing answer is drawn a few times a second, not for every piece
        self.redraw.setSingleShot(True)
        self.redraw.setInterval(90)
        self.redraw.timeout.connect(self._draw_stream)

        composer = QFrame()
        composer.setObjectName("ForestryComposer")
        composer.setStyleSheet("#ForestryComposer { border: 1px solid palette(mid); border-radius: 8px; }")
        self.input = QPlainTextEdit()
        self.input.setFrameShape(QFrame.Shape.NoFrame)
        self.input.setStyleSheet("QPlainTextEdit { background: transparent; }")
        self.input.setPlaceholderText(tr("Ask something about your project"))
        self.input.setToolTip(tr("Enter sends the message, Shift+Enter starts a new line"))
        self.input.setAccessibleName(tr("Message"))
        self.input.setTabChangesFocus(True)
        self.input.installEventFilter(self)
        self.button = QPushButton()
        self.button.setAutoDefault(False)
        inside = QHBoxLayout(composer)
        inside.setContentsMargins(6, 3, 3, 3)
        inside.addWidget(self.input, 1)
        inside.addWidget(self.button, 0, Qt.AlignmentFlag.AlignBottom)

        first, second = QBoxLayout(QBoxLayout.Direction.LeftToRight), QHBoxLayout()
        state, doing = QBoxLayout(QBoxLayout.Direction.LeftToRight), QHBoxLayout()
        self.stacking = (first, state)
        first.addWidget(self.provider, 1)
        first.addWidget(self.model, 1)
        second.addWidget(self.mode, 1)
        for button in (self.clear, self.past, self.rights):
            second.addWidget(button)
        doing.addWidget(self.spinner)
        doing.addWidget(self.status, 1)
        state.addLayout(doing, 1)
        state.addWidget(self.tokens, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(first)
        layout.addLayout(second)
        layout.addWidget(self.area, 1)
        layout.addLayout(state)
        layout.addWidget(composer)
        self._grow()

    # ---- service, model and mode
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
        self.model.blockSignals(False)
        self._update()
        self._show_mode()
        if not self.items:
            self._welcome()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.reload()

    def _choose_provider(self):
        policy.set_setting("provider", self.provider.currentData())
        self._clear()
        self.reload()

    def _choose_model(self, name):
        if self.provider.currentData():
            policy.set_setting(f"model_{self.provider.currentData()}", name.strip())

    def _show_mode(self, *_):
        chosen = bool(self.provider.currentData())
        current = self.gateway.grants.mode(self.session.destination()) if chosen else "read_only"
        self.mode.setCurrentIndex(self.mode.findData(current))
        self.mode.setEnabled(chosen and not self.session.busy)
        self.mode.setToolTip(self.mode.itemData(self.mode.currentIndex(), Qt.ItemDataRole.ToolTipRole))

    def _choose_mode(self, index):
        mode, who = self.mode.itemData(index), self.session.destination()
        if mode in ("trusted", "agent") and not self._confirm_mode(mode):
            self._show_mode()
            return
        try:
            self.gateway.grants.set_mode(who, mode)
        except ValueError:
            QMessageBox.information(self, "Forestry Toolkit",
                                    tr("Save the project first: trust belongs to one saved project."))
        self._show_mode()

    def _confirm_mode(self, mode):
        start = (tr("Trust this project?") if mode == "trusted"
                 else tr("Start agent mode for this project?"))
        local = is_local(self.session.destination())
        if local:
            without = tr("The model runs on this computer. Without asking: changing the view, running tools that add new "
                         "layers or files, and giving the model the names, structure and totals of the results.")
        elif mode == "trusted":
            without = tr("The model runs elsewhere. Without asking: changing the view and running tools that add new "
                         "layers or files. Each result is still shown to you before it is sent.")
        else:
            without = tr("The model runs elsewhere. Without asking: changing the view, running tools that add new layers "
                         "or files, and sending the service the names, structure and totals of the results.")
        still = tr("Still asked every time: rows, attribute values, coordinates and map pictures, web services, changing "
                   "or deleting data, saving the project, and a method that is new or has changed.")
        answer = QMessageBox.question(self, "Forestry Toolkit", "\n\n".join((start, without, still)),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def _permissions(self):
        from .permissions import PermissionDialog
        PermissionDialog(self.gateway, self).exec()
        self._show_mode()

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
        problem = self._problem()
        if problem:
            text, (target, label) = problem
            first = f'<p>{text}</p><p>{link(self, target, label)}</p>'
        else:
            first = "<p>" + html.escape(tr("The assistant looks at your project, explains tools and runs them when you "
                                           "allow it. It can be wrong: check what matters.")) + "</p>"
        # Shown before a service is chosen too: picking one writes it into the message box and sends nothing.
        self.welcome.setText(first + "<p><b>" + html.escape(tr("For example:")) + "</b></p>" + "".join(
            f'<p>› {link(self, f"ask:{i}", tr(s))}</p>' for i, s in enumerate(SUGGESTIONS)))
        self.welcome.show()

    def text(self):
        """Everything that the conversation shows, as words."""
        if not self.items:
            return self.welcome.text()
        return "\n".join(item.text for item in self.items)

    # ---- conversation
    def _update(self):
        busy, (sent, received) = self.session.busy, self.session.tokens
        self.button.setText(tr("Stop") if busy else tr("Send"))
        self.button.setIcon(theme("/mActionStop.svg" if busy else "/mActionArrowRight.svg"))
        self.provider.setEnabled(not busy)
        self.model.setEnabled(not busy and bool(self.provider.currentData()))
        self.mode.setEnabled(not busy and bool(self.provider.currentData()))
        self.past.setEnabled(not busy)
        self._waiting()
        self.tokens.setText(tr("{sent} tokens sent, {received} received").format(
            sent=f"{sent:,}", received=f"{received:,}") if sent or received else "")
        self.tokens.setToolTip(self.tokens.text())
        if busy and not self.animation.isActive():
            self.animation.start()
        elif not busy:
            self.animation.stop()
            self._end_stream()
            self._save()

    def _waiting(self):
        """The status line and the running card say when the answer waits for the user."""
        busy = self.session.busy
        asked = busy and any(a.call.who == self.session.who for a in self.gateway.approvals)
        activity = tr("Awaiting your permission (see above)") if asked else self.session.activity
        self.status.setText(activity)
        self.status.setToolTip(activity)
        # Colour and symbol repeat what the words say: working, waiting for the user, done, failed or stopped.
        symbol, shade = {"completed": ("✓", "success"), "failed": ("✗", "error"),
                         "cancelled": ("■", "muted")}.get(self.session.outcome, ("", "muted"))
        if busy:
            symbol, shade = ("◔", "warning") if asked else (SPINNER[self._frame], "running")
        style = f"QLabel {{ color: {colour(self, shade)}; }}"
        self.status.setStyleSheet(style)
        self.spinner.setStyleSheet(style)
        self.spinner.setText(symbol)
        self.spinner.setVisible(bool(activity))
        for card in self.cards.values():
            if card.status == ("running" if asked else "waiting"):
                card.update_state({**card.state, "status": "waiting" if asked else "running"})

    def _animate(self):
        self._frame = (self._frame + 1) % len(SPINNER)
        if self.spinner.text() != "◔":  # waiting for the user does not spin
            self.spinner.setText(SPINNER[self._frame])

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
        if self.items and not self.session.chat:  # an earlier chat is shown: the new message starts its own
            self._clear()
        self._follow = True
        try:
            self.session.send(text)
        except ValueError as e:
            self._add("error", str(e))
            return
        self.input.clear()

    def _clear(self):
        """A new chat; the one before stays in the history."""
        self._save()
        self.session.clear()
        for item in self.items:
            item.setParent(None)
            item.deleteLater()
        self.items, self.cards, self.entries, self.chat_id = [], {}, [], history.new_id()
        self._streaming, self._pieces = None, ""
        self._welcome()
        self._update()

    def _append(self, widget):
        self.welcome.hide()
        self.column.insertWidget(self.column.count() - 1, widget)
        self.items.append(widget)
        return widget

    def _answer(self, text, finished):
        widget = AssistantMessage(text, finished)
        widget.link.connect(self._link)
        widget.retry.connect(self._ask_again)
        return self._append(widget)

    def _partial(self, text):
        self._pieces += text
        if self._streaming is None:
            self._streaming = self._answer(self._pieces, False)
        if not self.redraw.isActive():
            self.redraw.start()

    def _draw_stream(self):
        if self._streaming is not None:
            self._streaming.show_text(self._pieces, False)

    def _end_stream(self):
        """An answer that was stopped stays as far as it came."""
        if self._streaming is not None:
            self._streaming.show_text(self._pieces, True)
            self.entries.append(["assistant", self._pieces])
        self._streaming, self._pieces = None, ""

    def _add(self, kind, text):
        if kind == "tool":  # shown by its card
            return
        if kind == "assistant" and self._streaming is not None:
            self._streaming.show_text(text, True)
            self._streaming, self._pieces = None, ""
        elif kind == "assistant":
            self._end_stream()
            self._answer(text, True)
        else:
            self._end_stream()
            if kind == "user":
                self._append(UserMessage(text))
            else:
                note = self._append(Note(kind, (tr("Also sent: ") if kind == "context" else "") + text))
                note.retry.connect(self._try_again)
        self.entries.append([kind, text])

    def _tool(self, state):
        card = self.cards.get(state["key"])
        if card is None:
            self._end_stream()
            card = self.cards[state["key"]] = self._append(ToolCard(state))
            card.cancel.connect(self.session.cancel_tool)
        else:
            card.update_state(state)
        if state["status"] != "running":
            self.entries.append(["note", f"{state['title']}: {tr(state['status'])}"])
            for made in state["outputs"]:
                self._append(FileCard(made["file"], made["name"], made.get("method")) if "file" in made
                             else ResultCard(self.iface, made["id"], made["name"], made.get("method")))

    def _try_again(self):
        if self.session.busy or not self.items or self.items[-1].kind != "error" or self._problem():
            return
        try:
            self.session.send("")
        except ValueError as e:
            self._add("error", str(e))

    def _ask_again(self):
        last = next((text for kind, text in reversed(self.entries) if kind == "user"), "")
        self._send(last)

    # ---- history
    def _save(self):
        if self.session.chat and policy.setting("keep_history", True):
            history.save(self.chat_id, self.entries)

    def _history_menu(self):
        menu = QMenu(self)
        saved = history.chats()
        for chat, title in saved[:20]:
            started = QDateTime.fromString(chat[:15], "yyyyMMdd-HHmmss")  # the id of a chat is when it began
            when = QLocale().toString(started, QLocale.FormatType.ShortFormat)
            menu.addAction(f"{when}  ·  {title}").triggered.connect(lambda _=False, c=chat: self._open(c))
        if not saved:
            menu.addAction(tr("No earlier chats")).setEnabled(False)
        menu.addSeparator()
        shown = self.chat_id in [chat for chat, _ in saved]
        one = menu.addAction(tr("Delete the chat that is shown"))
        one.setEnabled(shown)
        one.triggered.connect(self._delete_shown)
        every = menu.addAction(tr("Delete all history…"))
        every.setEnabled(bool(saved))
        every.triggered.connect(self._delete_all)
        menu.exec(self.past.mapToGlobal(self.past.rect().bottomLeft()))

    def _open(self, chat):
        """Show an earlier chat. It is for reading: the service does not get it back."""
        _, entries = history.load(chat)
        if not entries:
            return
        self._clear()
        for kind, text in entries:
            self._add(kind, text)
        self._add("note", tr("This is an earlier chat. A new message starts a new one."))
        self.entries, self.chat_id = entries, chat

    def _delete_shown(self):
        history.delete(self.chat_id)
        self.entries = []  # or _clear would save it again
        self._clear()

    def _delete_all(self):
        if QMessageBox.question(self, "Forestry Toolkit", tr("Delete all earlier chats from this computer?")) \
                == QMessageBox.StandardButton.Yes:
            history.delete_all()
            self.entries = []
            self._clear()

    # ----
    def _link(self, url):
        kind = url.scheme()
        if kind == "ask" and not self.items and url.path() in {str(i) for i in range(len(SUGGESTIONS))}:
            if self._problem():
                self.input.setPlainText(tr(SUGGESTIONS[int(url.path())]))
                self.input.setFocus()
            else:
                self._send(tr(SUGGESTIONS[int(url.path())]))
        elif kind == "settings":
            open_settings(self.iface)
            self.reload()
        elif kind == "consent" and not self.items and self._destination:
            name, address = self._destination
            policy.set_setting(f"consent_url_{name}", address)
            self._welcome()
            self.input.setFocus()
        elif kind in ("http", "https") and QMessageBox.question(self, "Forestry Toolkit", tr(
                "Open this address in the browser?") + "\n\n" + url.toString()) == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(url)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        narrow = self.width() < NARROW
        for row in self.stacking:
            row.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self._grow()

    def _grow(self):
        """One line, and up to six when the message or, while empty, the hint is longer."""
        line = self.input.fontMetrics().lineSpacing()
        needed = int(self.input.document().size().height())
        if self.input.document().isEmpty():
            room = QRect(0, 0, max(60, self.input.viewport().width() - 10), 1000)
            hint = self.input.fontMetrics().boundingRect(room, Qt.TextFlag.TextWordWrap, self.input.placeholderText())
            needed = round(hint.height() / line)
        lines = max(1, min(6, needed))
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if lines < 6
                                              else Qt.ScrollBarPolicy.ScrollBarAsNeeded)  # themes add padding
        self.input.setFixedHeight(line * lines + 14)

    def eventFilter(self, widget, event):  # noqa: N802
        if (widget is self.input and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self._send(self.input.toPlainText().strip())
            return True
        return super().eventFilter(widget, event)
