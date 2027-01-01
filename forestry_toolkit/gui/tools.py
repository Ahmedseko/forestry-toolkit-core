"""The tool list: every algorithm of the toolkit by topic, with search, favourites and recently used tools."""
import html
import re

from qgis.core import QgsApplication, QgsSettings
from qgis.gui import QgsFilterLineEdit, QgsGui, QgsHelp
from qgis.PyQt.QtCore import QEvent, QSize, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import (QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QToolButton, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout, QWidget)
from qgis.utils import plugins

from ..algorithms.base import GROUPS
from ..i18n import tr
from ..paths import icon_path
from .style import link
from .catalog import shortcuts

# tool id, name of a heading, text to search in, title of a heading
ID, KEY, WORDS, TITLE = (Qt.ItemDataRole.UserRole + i for i in range(4))
EXPANDED = "forestry_toolkit/gui/expanded"
RECENT = 5


def theme(name):
    return QgsApplication.getThemeIcon(name)


def first_paragraph(algorithm):
    text = html.unescape(re.sub(r"<[^>]+>", " ", algorithm.shortHelpString() or algorithm.shortDescription()))
    text = " ".join(text.strip().split("\n")[0].split())
    return text if len(text) <= 320 else text[:320].rsplit(" ", 1)[0] + " …"


class ToolsPanel(QWidget):
    def __init__(self, iface, provider, extras=()):
        """extras: (id, topic, title, help, icon, function) of tools that are not Processing algorithms."""
        super().__init__()
        self.iface, self.provider = iface, provider
        self.extras = {e[0]: e for e in extras}
        self.expanded = set(QgsSettings().value(EXPANDED, "favourites,recent").split(","))
        self.recent, self.favourites = QgsGui.processingRecentAlgorithmLog(), QgsGui.processingFavoriteAlgorithmManager()

        self.search = QgsFilterLineEdit()
        self.search.setShowSearchIcon(True)
        self.search.setPlaceholderText(tr("Search tools"))
        self.search.setAccessibleName(tr("Search tools"))
        self.search.installEventFilter(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.setUniformRowHeights(True)
        self.tree.setAccessibleName(tr("Tools by topic"))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nothing = QLabel()
        self.nothing.setWordWrap(True)
        self.nothing.setTextFormat(Qt.TextFormat.RichText)
        self.nothing.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.nothing.setContentsMargins(6, 12, 6, 6)
        self.nothing.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
        self.nothing.linkActivated.connect(lambda _: self.search.clear())
        self.nothing.hide()
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setTextFormat(Qt.TextFormat.RichText)
        self.about.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.about.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.about.setMinimumHeight(self.about.fontMetrics().lineSpacing() * 6)  # so the list does not jump
        self.open_button = QPushButton(theme("/mActionStart.svg"), tr("Open tool"))
        self.open_button.setToolTip(tr("Open the tool (Enter or double-click)"))
        self.star = self._button("/mIconFavorites.svg", tr("Add to favourites"))
        self.stars = {True: self.star.icon(), False: QIcon(self.star.icon().pixmap(32, 32, QIcon.Mode.Disabled))}
        self.help_button = self._button("/mActionHelpContents.svg", tr("Read about this tool in the user guide"))
        self.missing = QLabel()
        self.missing.setWordWrap(True)
        self.missing.setTextFormat(Qt.TextFormat.RichText)
        self.missing.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the link by keyboard too
        self.missing.linkActivated.connect(lambda _: open_settings(self.iface))

        buttons = QHBoxLayout()
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.star)
        buttons.addWidget(self.help_button)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        for widget in (self.search, self.missing, self.nothing, self.tree, self.about):
            layout.addWidget(widget, 1 if widget is self.tree else 0)
        layout.addLayout(buttons)

        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self._open_first)
        self.tree.itemActivated.connect(lambda item, _: self.open(item.data(0, ID)))
        self.tree.currentItemChanged.connect(lambda *_: self._describe())
        self.tree.itemExpanded.connect(lambda item: self._remember(item, True))
        self.tree.itemCollapsed.connect(lambda item: self._remember(item, False))
        self.tree.customContextMenuRequested.connect(self._menu)
        self.open_button.clicked.connect(lambda: self.open(self.current()))
        self.star.clicked.connect(lambda: self._toggle_favourite(self.current()))
        self.help_button.clicked.connect(lambda: self._help(self.current()))
        # Providers come and go one by one while QGIS starts: rebuild once when it is quiet again.
        self.later = QTimer(self)
        self.later.setSingleShot(True)
        self.later.timeout.connect(self.rebuild)
        registry = QgsApplication.processingRegistry()
        for signal in (registry.providerAdded, registry.providerRemoved, provider.algorithmsLoaded, self.recent.changed,
                       self.favourites.changed):
            signal.connect(self._soon)
        self.rebuild()

    def _button(self, icon, text):
        button = QToolButton()
        button.setIcon(theme(icon))
        button.setToolTip(text)
        button.setAccessibleName(text)
        button.setAutoRaise(True)
        return button

    def _soon(self, *_):
        self.later.start(50)

    # ---- content
    def rebuild(self):
        current = self.current()
        self.tree.blockSignals(True)
        self.tree.clear()
        ours = {a.id(): a for a in self.provider.algorithms()}
        native = {group: shortcuts(group) for group in GROUPS}
        known = {**{a.id(): a for listed in native.values() for a in listed}, **ours}
        favourites = [known[i] for i in self.favourites.favoriteAlgorithmIds() if i in known]
        recent = [known[i] for i in self.recent.recentAlgorithmIds() if i in known][:RECENT]
        for key, title, icon, algorithms in (("favourites", tr("Favourites"), "/mIconFavorites.svg", favourites),
                                             ("recent", tr("Recently used"), "/mIconHistory.svg", recent)):
            if algorithms:
                heading = self._heading(self.tree, key, title, theme(icon))
                for a in algorithms:
                    self._tool(heading, a)
        for group, title in GROUPS.items():
            heading = self._heading(self.tree, group, tr(title), QIcon(icon_path(f"{group}.svg")))
            for a in sorted((a for a in ours.values() if a.groupId() == group), key=lambda a: a.displayName().lower()):
                self._tool(heading, a, title)
            for extra in self.extras.values():
                if extra[1] == group:
                    self._item(heading, extra[0], extra[2], extra[3], extra[4], f"{extra[2]} {extra[3]} {title}")
            if native[group]:
                more = self._heading(heading, f"{group}/qgis", tr("Also in QGIS"), theme("/providerQgis.svg"))
                for a in native[group]:
                    self._tool(more, a, title)
        names = sorted({m.group(1) for text in self.provider.missing.values()
                        for m in [re.search(r"No module named '(?!forestry_toolkit)(\w+)", text)] if m})
        self.missing.setText(tr("Some tools are not available because the Python package {name} is missing.").format(
            name=html.escape(", ".join(names))) + " " + link(self, "#", tr("How to install it")))
        self.missing.setVisible(bool(names))
        self.tree.blockSignals(False)
        self.filter(self.search.text())
        for item in self._items():
            if current and item.data(0, ID) == current and not item.isHidden():
                self.tree.setCurrentItem(item)
                break
        self._describe()

    def _heading(self, parent, key, title, icon):
        item = QTreeWidgetItem(parent, [title])
        item.setIcon(0, icon)
        item.setData(0, KEY, key)
        item.setData(0, TITLE, title)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        if "/" not in key:  # "Also in QGIS" stays light, it is not a topic
            font = self.tree.font()
            font.setBold(True)
            item.setFont(0, font)
        return item

    def _tool(self, parent, algorithm, group=""):
        words = [algorithm.displayName(), getattr(algorithm, "TITLE", ""), algorithm.id(), group, tr(group),
                 *algorithm.tags()]
        self._item(parent, algorithm.id(), algorithm.displayName(), first_paragraph(algorithm), algorithm.icon(),
                   " ".join(words))

    def stop_listening(self):
        """The provider is about to be deleted, so its list must not be read again."""
        self.later.stop()
        registry = QgsApplication.processingRegistry()
        for signal in (registry.providerAdded, registry.providerRemoved, self.provider.algorithmsLoaded,
                       self.recent.changed, self.favourites.changed):
            signal.disconnect(self._soon)

    def _item(self, parent, tool, title, tip, icon, words):
        item = QTreeWidgetItem(parent, [title])
        item.setIcon(0, icon)
        item.setToolTip(0, f"<p><b>{html.escape(title)}</b></p><p>{html.escape(tip)}</p>")
        item.setData(0, ID, tool)
        item.setData(0, WORDS, words.lower())

    def _items(self, parent=None):
        parent = parent or self.tree.invisibleRootItem()
        for i in range(parent.childCount()):
            yield parent.child(i)
            yield from self._items(parent.child(i))

    def current(self):
        item = self.tree.currentItem()
        return item.data(0, ID) if item else None

    def _describe(self):
        tool = self.current()
        title, text = "", tr("Select a tool to see what it does.")
        if tool in self.extras:
            title, text = self.extras[tool][2:4]
        elif tool:
            algorithm = QgsApplication.processingRegistry().algorithmById(tool)
            title, text = algorithm.displayName(), first_paragraph(algorithm)
        self.about.setText((f"<b>{html.escape(title)}</b><br>" if title else "") + html.escape(text))
        starred = bool(tool) and self.favourites.isFavorite(tool)
        self.star.setIcon(self.stars[starred])
        self.star.setToolTip(tr("Remove from favourites") if starred else tr("Add to favourites"))
        self.open_button.setEnabled(bool(tool))
        for button in (self.star, self.help_button):
            button.setEnabled(bool(tool) and tool not in self.extras)

    # ---- search
    def filter(self, text):
        words = text.lower().split()

        def show(item):
            if item.childCount():
                visible = any([show(item.child(i)) for i in range(item.childCount())])
                if words:
                    item.setExpanded(visible)
                else:
                    item.setExpanded(item.data(0, KEY) in self.expanded)
            else:
                visible = not words or (item.data(0, ID) is not None and all(w in item.data(0, WORDS) for w in words))
            item.setHidden(not visible)
            return visible
        self.tree.blockSignals(True)
        root = self.tree.invisibleRootItem()
        found = [show(root.child(i)) for i in range(root.childCount())]
        self.tree.blockSignals(False)
        self.nothing.setVisible(not any(found))
        self.tree.setVisible(any(found))
        if not any(found):
            self.nothing.setText(html.escape(tr("No tool matches “{text}”. Try a shorter word, such as volume, tree or "
                                                "slope.").format(text=text.strip())) +
                                 '<br><br>' + link(self, "#", tr("Show all tools")))
        for i in range(root.childCount()):
            heading = root.child(i)
            if heading.data(0, KEY) in GROUPS:  # "Also in QGIS" is not counted
                count = sum(1 for n in range(heading.childCount())
                            if not heading.child(n).isHidden() and heading.child(n).data(0, ID))
                heading.setText(0, f"{heading.data(0, TITLE)} ({count})")
        current = self.tree.currentItem()
        if words and (current is None or current.isHidden() or not current.data(0, ID)):
            self.tree.setCurrentItem(next((i for i in self._items() if i.data(0, ID) and not i.isHidden()), None))

    def _remember(self, item, expanded):
        # The keys + and * "expand" a tool too, which has no name to remember.
        if self.search.text().strip() or item.data(0, KEY) is None:
            return
        (self.expanded.add if expanded else self.expanded.discard)(item.data(0, KEY))
        QgsSettings().setValue(EXPANDED, ",".join(sorted(self.expanded)))

    def eventFilter(self, widget, event):  # noqa: N802
        if widget is self.search and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Down:
            self.tree.setFocus()
            if self.tree.currentItem() is None:
                self.tree.setCurrentItem(self.tree.topLevelItem(0))
            return True
        return super().eventFilter(widget, event)

    def _open_first(self):
        if self.search.text().strip():
            self.open(self.current())

    # ---- actions
    def open(self, tool, batch=False):
        """Open the dialog of a tool, as the Processing Toolbox does. Headings have no tool."""
        if tool in self.extras:
            self.extras[tool][5]()
        elif tool and "processing" not in plugins:
            self.iface.messageBar().pushWarning("Forestry Toolkit", tr(
                "Switch on the plugin 'Processing' in Plugins > Manage and Install Plugins."))
        elif tool:
            # The dialog runs its own event loop, so it must not start inside a signal of the tree.
            QTimer.singleShot(0, lambda: plugins["processing"].executeAlgorithm(
                tool, self.iface.mainWindow(), False, batch))

    def _toggle_favourite(self, tool):
        (self.favourites.remove if self.favourites.isFavorite(tool) else self.favourites.add)(tool)

    def _help(self, tool):
        algorithm = QgsApplication.processingRegistry().algorithmById(tool)
        native = algorithm.provider().helpId()
        QDesktopServices.openUrl(QUrl(algorithm.helpUrl()) if algorithm.helpUrl() else QgsHelp.helpUrl(
            f"processing_algs/{native}/{algorithm.groupId()}.html#{native}{algorithm.name()}"))

    def _menu(self, position):
        tool = self.current()
        item = self.tree.itemAt(position)
        if item is None or not tool:
            return
        menu = QMenu(self)
        menu.addAction(theme("/mActionStart.svg"), tr("Open"), lambda: self.open(tool))
        if tool not in self.extras:
            menu.addAction(theme("/mActionFileOpen.svg"), tr("Run for many inputs (batch)"), lambda: self.open(tool, True))
            menu.addAction(self.star.icon(), self.star.toolTip(), lambda: self._toggle_favourite(tool))
            menu.addAction(self.help_button.icon(), tr("Help"), lambda: self._help(tool))
        menu.exec(self.tree.viewport().mapToGlobal(position))


def open_settings(iface):
    iface.showOptionsDialog(iface.mainWindow(), currentPage="ForestryToolkitOptions")
