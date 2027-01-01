"""The settings page of the toolkit in Settings > Options."""
import html

from qgis.core import QgsSettings
from qgis.gui import QgsFileWidget, QgsOptionsPageWidget, QgsOptionsWidgetFactory, QgsPasswordLineEdit
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                                 QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout,
                                 QWidget)

from ..ai import providers
from ..ai.session import MAX_STEPS, TOKEN_BUDGET
from ..assist import policy
from ..deps import PACKAGES, install_command, installed
from ..i18n import SETTING as LANGUAGE
from ..i18n import set_language, tr
from ..mcp.server import DEFAULT_PORT, PORT
from ..paths import icon_path
from ..secrets_store import delete_secret, get_secret, has_secret, set_secret
from ..threads import Worker
from .mcp_panel import group
from .style import link

TESSERACT = "forestry_toolkit/tesseract"
VISIBLE, AUTOSTART = "forestry_toolkit/assist/visible", "forestry_toolkit/mcp/autostart"


class _Applied(QObject):
    changed = pyqtSignal()  # OK was pressed in the settings of the plugin


settings_applied = _Applied()


class OptionsFactory(QgsOptionsWidgetFactory):
    def __init__(self):
        super().__init__()
        self.setTitle("Forestry Toolkit")

    def icon(self):
        return QIcon(icon_path("icon.svg"))

    def createWidget(self, parent):  # noqa: N802
        return OptionsPage(parent)


class KeyField(QWidget):
    """An API key. It is written to the encrypted store of QGIS on Apply and never shown again."""

    def __init__(self, name):
        super().__init__()
        self.edit, self.remove = QgsPasswordLineEdit(), QPushButton(tr("Remove"))
        self.remove.clicked.connect(self._remove)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.remove)
        self.show_key(name)

    def show_key(self, name):
        self.name = name
        self.edit.clear()
        try:
            saved, hint = has_secret(name), ""
        except ValueError as e:
            saved, hint = False, str(e)
        self.edit.setPlaceholderText(hint or (tr("Saved. Type a new one to replace it.") if saved else tr("Not set")))
        self.remove.setEnabled(saved)

    def value(self):
        """What the user typed, or the saved key."""
        return self.edit.text().strip() or get_secret(self.name)

    def save(self):
        if self.edit.text().strip():
            set_secret(self.name, self.edit.text().strip())
            self.show_key(self.name)

    def _remove(self):
        delete_secret(self.name)
        self.show_key(self.name)


class OptionsPage(QgsOptionsPageWidget):
    tested = pyqtSignal(str, object)  # provider, list of models or the error text

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("ForestryToolkitOptions")
        content = QWidget()
        layout = QVBoxLayout(content)
        for box in (self._general(), self._services(), self._assistant(), self._access(), self._packages()):
            layout.addWidget(box)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    # ---- sections
    def _general(self):
        box = group("General", "general")
        form, s = QFormLayout(box), QgsSettings()
        self.language = QComboBox()
        for title, code in ((tr("Same as QGIS"), "auto"), ("English", "en"), ("Bahasa Indonesia", "id")):
            self.language.addItem(title, code)
        self.language.setCurrentIndex(max(0, self.language.findData(s.value(LANGUAGE, "auto"))))
        self.visible = QCheckBox(tr("Show the tabs for the assistant and for MCP clients"))
        self.visible.setChecked(s.value(VISIBLE, True, type=bool))
        form.addRow(tr("Language"), self.language)
        form.addRow(_note(tr("This changes the texts of the plugin only. Texts that belong to QGIS, such as Run, Log and "
                             "Advanced, follow the language of QGIS (Settings > Options > General).")))
        form.addRow(self.visible)
        form.addRow(_note(tr("Both changes appear when QGIS starts again.")))
        return box

    def _services(self):
        box = group("Data services and programs", "services")
        form = QFormLayout(box)
        self.firms = KeyField("firms")
        self.tesseract = QgsFileWidget()
        self.tesseract.setFilePath(QgsSettings().value(TESSERACT, ""))
        self.tesseract.lineEdit().setPlaceholderText(tr("Found automatically when it is installed"))
        form.addRow(tr("NASA FIRMS key"), self.firms)
        form.addRow(_note(tr("For fire hotspots. The key is free: {link}").format(
            link=link(self, "https://firms.modaps.eosdis.nasa.gov/api/map_key/", "firms.modaps.eosdis.nasa.gov"))))
        form.addRow(tr("Tesseract program"), self.tesseract)
        form.addRow(_note(tr("Reads text in scanned maps and photos. It runs on your computer.")))
        return box

    def _assistant(self):
        box = group("Assistant", "assistant")
        form = QFormLayout(box)
        form.addRow(_note(tr("Optional. All other tools work without it. You need your own key, or a program that runs "
                             "models on your computer.")))
        self.provider = QComboBox()
        self.provider.addItem(tr("None (assistant off)"), "")  # pressing OK must not pick a service by itself
        for key, p in providers.PROVIDERS.items():
            self.provider.addItem(tr(p.title), key)
        self.provider.setCurrentIndex(max(0, self.provider.findData(policy.setting("provider", ""))))
        self.url, self.key, self.hint = QLineEdit(), KeyField("ai_anthropic"), _note("")
        self.model = QComboBox()
        self.model.setEditable(True)
        self.test, self.answer = QPushButton(tr("Test the connection")), _note("")
        self.hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
        form.addRow(tr("Service"), self.provider)
        form.addRow(tr("Address"), self.url)
        form.addRow(tr("API key"), self.key)
        form.addRow(self.hint)
        form.addRow(tr("Model"), self.model)
        form.addRow(self.test, self.answer)
        self.steps = _spin(1, 50, int(policy.setting("max_steps", MAX_STEPS)))
        self.budget = _spin(0, 10_000, int(policy.setting("token_budget", TOKEN_BUDGET)) // 1000)
        self.budget.setSuffix(tr(" thousand"))
        self.budget.setSpecialValueText(tr("No limit"))
        self.history = QCheckBox(tr("Keep earlier chats on this computer"))
        self.history.setChecked(policy.setting("keep_history", True))
        form.addRow(tr("Steps per question, at most"), self.steps)
        form.addRow(tr("Tokens per chat, at most"), self.budget)
        form.addRow(self.history)
        self.provider.currentIndexChanged.connect(self._show_provider)
        self.test.clicked.connect(self._test)
        self.tested.connect(self._tested)
        self._show_provider()
        return box

    def _access(self):
        box = group("Access for AI programs", "access")
        form, s = QFormLayout(box), QgsSettings()
        self.autostart = QCheckBox(tr("Switch the MCP server on when QGIS starts"))
        self.autostart.setChecked(s.value(AUTOSTART, False, type=bool))
        self.port = _spin(1024, 65535, s.value(PORT, DEFAULT_PORT, type=int))
        self.output = QgsFileWidget()
        self.output.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.output.setFilePath(policy.setting("output_dir", ""))
        self.output.lineEdit().setPlaceholderText(str(policy.output_dir()))
        self.folders = QPlainTextEdit(policy.setting("folders", "").replace("|", "\n"))
        self.folders.setTabChangesFocus(True)  # Tab goes on to the next field
        self.folders.setFixedHeight(self.folders.fontMetrics().lineSpacing() * 3 + 14)
        # A text box asks for spare height by default, which opens gaps in this section on a tall window.
        self.folders.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.folders.setPlaceholderText(tr("One folder per line"))
        self.per_minute = _spin(1, 1000, policy.setting("calls_per_minute", 120))
        self.waiting = _spin(1, 60, round(policy.setting("approval_seconds", 300) / 60))
        form.addRow(self.autostart)
        form.addRow(tr("Port of the MCP server"), self.port)
        form.addRow(tr("Folder for new files"), self.output)
        form.addRow(tr("Other folders to read from"), self.folders)
        form.addRow(_note(tr("AI programs may read files in the project folder, in the folder for new files and in the "
                             "folders listed here. They can never overwrite a file.")))
        form.addRow(tr("Calls per minute, at most"), self.per_minute)
        form.addRow(tr("Minutes to wait for your approval"), self.waiting)
        return box

    def _packages(self):
        box = group("Optional packages", "packages")
        layout = QVBoxLayout(box)
        for package, purpose in PACKAGES.items():
            version = installed(package)
            text = f"<b>{package}</b> – {tr(purpose)}: " + (
                tr("installed ({version})").format(version=version) if version else tr("missing"))
            if not version:
                where, command = install_command(package)
                text += f"<br>{tr(where)}<br><code>{html.escape(command)}</code><br>" + tr(
                    "Then start QGIS again. The plugin never installs anything by itself.")
            layout.addWidget(_note(text))
        return box

    # ---- assistant
    def _show_provider(self):
        name = self.provider.currentData()
        for widget in (self.url, self.key, self.model, self.test, self.hint):
            widget.setEnabled(bool(name))
        if not name:
            self.url.clear()
            self.hint.clear()
            self.answer.clear()
            self._show_models([], "")
            return
        provider = providers.PROVIDERS[name]
        self.url.setText(providers.address(name))
        self.url.setEnabled(name in providers.CHANGEABLE)
        self.key.show_key(f"ai_{name}")
        self.hint.setText(tr("Create a key: {link}. The service may charge you for its use.").format(
            link=link(self, provider.key_page, provider.key_page)) if provider.key_page else tr(
            "A program on this computer needs no key. Set its context length to 32000 tokens or more, otherwise the "
            "model forgets which tools it has.") if name != "custom" else tr("The key is optional here."))
        self._show_models(policy.setting(f"models_{name}", "").split("\n"),
                          policy.setting(f"model_{name}", provider.model))
        self.answer.clear()

    def _show_models(self, names, chosen):
        self.model.clear()
        self.model.addItems([n for n in names if n])
        self.model.setEditText(chosen)

    def _test(self):
        name = self.provider.currentData()
        try:
            address = providers.check_url(self.url.text())
            key = self.key.value() if address == providers.address(name) else self.key.edit.text().strip()
            service = providers.Service(name, address, key, "")
        except ValueError as e:
            self.answer.setText(html.escape(tr(str(e))))
            return
        self.test.setEnabled(False)
        self.answer.setText(tr("Asking {host} …").format(host=html.escape(service.url)))

        def work():
            try:
                result = providers.models(service)
            except ValueError as e:
                result = str(e)
            try:
                self.tested.emit(name, result)
            except RuntimeError:  # the page was closed in the meantime
                pass
        Worker(work)

    def _tested(self, name, result):
        self.test.setEnabled(True)
        if name != self.provider.currentData():
            return
        if isinstance(result, str):
            self.answer.setText(html.escape(result))
            return
        policy.set_setting(f"models_{name}", "\n".join(result))
        self._show_models(result, self.model.currentText() or (result[0] if len(result) == 1 else ""))
        text = tr("Connected. {count} models found, choose one.").format(count=len(result))
        if self.key.edit.text().strip():  # the test used what was typed, which only OK stores
            text += " <b>" + tr("Press OK to save the key you typed; it is not saved yet.") + "</b>"
        self.answer.setText(text)

    # ----
    def apply(self):
        s, name = QgsSettings(), self.provider.currentData()
        try:
            url = providers.check_url(self.url.text()) if name and self.url.text().strip() else ""
            if (name in providers.CHANGEABLE and url != providers.address(name)
                    and not self.key.edit.text().strip() and has_secret(self.key.name)):
                raise ValueError("Remove the previous key or enter a new one before changing the address.")
            for key in (self.firms, self.key) if name else (self.firms,):
                key.save()
        except ValueError as e:
            QMessageBox.warning(self, "Forestry Toolkit", tr(str(e)))
            return
        if self.language.currentData() != s.value(LANGUAGE, "auto"):
            set_language(self.language.currentData())
        s.setValue(VISIBLE, self.visible.isChecked())
        s.setValue(TESSERACT, self.tesseract.filePath().strip())
        s.setValue(AUTOSTART, self.autostart.isChecked())
        s.setValue(PORT, self.port.value())
        policy.set_setting("output_dir", self.output.filePath().strip())
        policy.set_setting("folders", "|".join(x.strip() for x in self.folders.toPlainText().split("\n") if x.strip()))
        policy.set_setting("calls_per_minute", self.per_minute.value())
        policy.set_setting("approval_seconds", self.waiting.value() * 60)
        policy.set_setting("max_steps", self.steps.value())
        policy.set_setting("token_budget", self.budget.value() * 1000)
        policy.set_setting("keep_history", self.history.isChecked())
        if name in providers.CHANGEABLE:
            policy.set_setting(f"url_{name}", url)
        if name:
            policy.set_setting(f"model_{name}", self.model.currentText().strip())
        policy.set_setting("provider", name)
        settings_applied.changed.emit()


def _note(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    if "<a " in text:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
    return label


def _spin(low, high, value):
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setValue(value)
    return spin
