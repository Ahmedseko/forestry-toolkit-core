"""
The parts of the conversation: messages, tool cards and the cards of new layers. Colours come from the palette, so
they follow the light and the dark theme of QGIS.
"""
import html
import os
import re
from pathlib import Path

from qgis.core import (NULL, QgsFeatureRequest, QgsProcessingUtils, QgsProject, QgsRasterBandStats, QgsRasterLayer,
                       QgsUnitTypes, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QSize, Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QColor, QDesktopServices, QFontDatabase, QPalette, QTextDocument, QTextOption
from qgis.PyQt.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QSizePolicy, QTextBrowser, QToolButton,
                                 QVBoxLayout, QWidget)

from ..assist import policy
from ..i18n import tr
from .style import colour, muted
from .tools import theme

CARD = "#{name} {{ border: 1px solid palette(mid); border-radius: 6px; }}"
STATUS = {  # symbol, colour, word; the word is there for those who do not see the colour
    "running": ("●", "running", "running"),
    "waiting": ("◔", "warning", "awaiting your permission"),
    "completed": ("✓", "success", "completed"),
    "failed": ("✗", "error", "failed"),
    "denied": ("⊘", "warning", "denied"),
    "cancelled": ("■", "muted", "cancelled"),
}
UNITS = {"_ha": "ha", "_m2": "m²", "_m3": "m³", "_m": "m", "_cm": "cm", "_km": "km", "_kg": "kg", "_t": "t",
         "_pct": "%", "_deg": "°"}
_SYMBOLS = {r"\times": "×", r"\cdot": "·", r"\pi": "π", r"\approx": "≈", r"\leq": "≤", r"\geq": "≥", r"\pm": "±",
            r"\sum": "Σ", r"\rho": "ρ", r"\alpha": "α", r"\beta": "β", r"\Delta": "Δ", r"\mu": "μ", r"\div": "÷",
            r"\ln": "ln", r"\log": "log", r"\exp": "exp", r"\left": "", r"\right": "", r"\,": " ", r"\;": " ",
            r"\quad": " "}
_POWERS = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
_LOWERED = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def readable_math(text):
    """Formulas written for LaTeX, as plain signs: models use it although they are asked not to. Code stays as it is."""
    def plain(formula):
        for _ in range(3):  # a fraction inside a fraction
            formula = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"(\1) / (\2)", formula)
            formula = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\s*\{([^{}]*)\}", r"\1", formula)
        formula = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"√(\1)", formula)
        for name, sign in _SYMBOLS.items():
            formula = formula.replace(name, sign)
        formula = re.sub(r"\^\{?([0-9+-]+)\}?", lambda m: m[1].translate(_POWERS), formula)
        formula = re.sub(r"_\{?([0-9]+)\}?", lambda m: m[1].translate(_LOWERED), formula)
        formula = re.sub(r"_\{([^{}]*)\}", r"_\1", formula)
        return formula.replace("{", "").replace("}", "").strip()

    parts = re.split(r"(```.*?```|`[^`\n]*`)", text, flags=re.DOTALL)
    for i in range(0, len(parts), 2):
        # a number or one letter alone, not money
        parts[i] = re.sub(r"(?<![\w$])\$(\d+(?:[.,]\d+)*|[^\W\d_])\$(?![\w$])", r"\1", parts[i])
        parts[i] = re.sub(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", lambda m: plain(m[1] or m[2]), parts[i], flags=re.DOTALL)
        parts[i] = re.sub(r"\\\((.+?)\\\)|(?<![\w$])\$([^$\n]*[\\^_=][^$\n]*)\$(?![\w$])",
                          lambda m: plain(m[1] or m[2]), parts[i])
    return "".join(parts)


class Text(QTextBrowser):
    """
    Text that is as high as it needs to be. It never loads pictures or opens addresses by itself: it can come from a
    model that read foreign data.
    """

    def __init__(self, mono=False):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.setStyleSheet("QTextBrowser { background: transparent; }")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(40)
        colours = self.palette()
        colours.setColor(QPalette.ColorRole.Link, QColor(colour(self, "link")))
        self.setPalette(colours)
        self.document().setDocumentMargin(2)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        if mono:
            self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.document().documentLayout().documentSizeChanged.connect(lambda _: self._fit())
        self._fit()

    def loadResource(self, kind, url):  # noqa: N802
        return None

    def markdown(self, text):
        feature = QTextDocument.MarkdownFeature
        flags = getattr(QTextDocument, "MarkdownFeatures", feature)  # Qt 5 has an own type for combined flags
        self.document().setMarkdown(readable_math(text), flags(feature.MarkdownNoHTML | feature.MarkdownDialectGitHub))

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        height = int(self.document().size().height()) + 2
        bar = self.horizontalScrollBar()
        if bar.maximum() > 0:  # a table or a line of code that is wider than the dock
            height += bar.sizeHint().height()
        if height != self.height():
            self.setFixedHeight(height)


def _fit_labels(card, buttons):
    """A word beside every icon where it fits; in a narrow dock the icon and its tooltip alone."""
    shown = [b for b in buttons if not b.isHidden()]
    for button in shown:
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    margins = card.layout().contentsMargins()
    if sum(b.sizeHint().width() + 2 for b in shown) + margins.left() + margins.right() > card.width():
        for button in shown:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)


def _button(text, icon=None, parent=None):
    button = QToolButton(parent)
    button.setAutoRaise(True)
    button.setToolTip(text)
    button.setAccessibleName(text)
    if icon:
        button.setIcon(theme(icon))
        button.setIconSize(QSize(16, 16))
    else:
        button.setText(text)
    return button


class UserMessage(QWidget):
    """On the right, as wide as its words, at most most of the dock."""

    def __init__(self, text):
        super().__init__()
        self.kind, self.text = "user", text
        self.bubble = QFrame()
        self.bubble.setObjectName("ForestryBubble")
        # A tint that darkens a light theme and lightens a dark one; the palette of Night Mapping has light bases.
        self.bubble.setStyleSheet("#ForestryBubble { background: rgba(128, 128, 128, 45); "
                                  "border: 1px solid palette(mid); border-radius: 10px; }")
        self.label = Text()
        self.label.setPlainText(text)
        inside = QVBoxLayout(self.bubble)
        inside.setContentsMargins(8, 5, 8, 5)
        inside.addWidget(self.label)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.bubble)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)  # air before a new turn of the conversation
        layout.setSpacing(1)
        layout.addWidget(muted(QLabel(f"<b>{html.escape(tr('You'))}</b>")), 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(row)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        metrics = self.label.fontMetrics()
        words = max((metrics.horizontalAdvance(line) for line in self.text.split("\n")), default=0) + 30
        self.bubble.setFixedWidth(max(60, min(words, int(self.width() * 0.88))))


class AssistantMessage(QWidget):
    """On the left, over the whole width, with Copy and Retry under a finished answer."""
    link = pyqtSignal(QUrl)
    retry = pyqtSignal()

    def __init__(self, text="", finished=True):
        super().__init__()
        self.kind, self.text = "assistant", text
        self.view = Text()
        self.view.anchorClicked.connect(self.link)
        self.copy = _button(tr("Copy"), "/mActionEditCopy.svg")
        self.again = _button(tr("Ask again"), "/mActionRefresh.svg")
        for button, word in ((self.copy, tr("Copy")), (self.again, tr("Ask again"))):
            button.setText(word)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text))
        self.again.clicked.connect(self.retry)
        row = QHBoxLayout()
        row.setSpacing(0)
        row.addWidget(self.copy)
        row.addWidget(self.again)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(muted(QLabel(f"<b>{html.escape(tr('Assistant'))}</b>")))
        layout.addWidget(self.view)
        layout.addLayout(row)
        self.show_text(text, finished)

    def show_text(self, text, finished):
        self.text = text
        self.view.markdown(text if finished else text + " ▍")  # the mark says that more is coming
        self.copy.setVisible(finished)
        self.again.setVisible(finished)


class Note(QWidget):
    """A remark of the panel: a note, or an error with a button to try again."""
    retry = pyqtSignal()

    def __init__(self, kind, text):
        super().__init__()
        self.kind, self.text = kind, text
        label = QLabel()
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if kind == "error":
            frame = QFrame()
            frame.setObjectName("ForestryError")
            frame.setStyleSheet(f"#ForestryError {{ border: 1px solid {colour(self, 'error')}; border-radius: 6px; }}")
            inside = QVBoxLayout(frame)
            label.setText(f"{tr('That did not work.')} {text}")
            inside.addWidget(label)
            self.button = QToolButton()
            self.button.setText(tr("Try again"))
            self.button.clicked.connect(self.retry)
            inside.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
            layout.addWidget(frame)
        else:
            muted(label).setText(text)
            layout.addWidget(label)


class ToolCard(QFrame):
    """One tool call: what, how it stands, and on request what was sent and what came back."""
    cancel = pyqtSignal(int)

    def __init__(self, state):
        super().__init__()
        self.kind, self.key = "tool", state["key"]
        self.setObjectName("ForestryTool")
        self.symbol = QLabel()
        self.head = QToolButton()
        self.head.setAutoRaise(True)
        self.head.setCheckable(True)
        self.head.setArrowType(Qt.ArrowType.RightArrow)
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.stop = _button(tr("Cancel this step"), "/mActionStop.svg")
        self.stop.clicked.connect(lambda: self.cancel.emit(self.key))
        self.sub = muted(QLabel())
        self.sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sub.setTextFormat(Qt.TextFormat.RichText)
        self.detail = Text(mono=True)
        self.detail.hide()
        self.head.toggled.connect(self._toggle)
        top = QHBoxLayout()
        top.addWidget(self.symbol)
        top.addWidget(self.head, 1)
        top.addWidget(self.stop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(1)
        layout.addLayout(top)
        layout.addWidget(self.sub)
        layout.addWidget(self.detail)
        self.update_state(state)

    def update_state(self, state):
        symbol, shade, word = STATUS[state["status"]]
        self.state, self.status, self.title = state, state["status"], state["title"]
        self.symbol.setText(f'<span style="color:{colour(self, shade)}">{symbol}</span>')
        self.head.setText(state["title"])
        self.head.setToolTip(state["title"])
        about = " · ".join(x for x in (tr(word), state["algorithm"]) if x)
        self.sub.setText(f"<small>{html.escape(about)}</small>")
        self.stop.setVisible(state["status"] in ("running", "waiting"))
        edge = colour(self, shade) if state["status"] in ("waiting", "failed") else "palette(mid)"
        self.setStyleSheet(f"#ForestryTool {{ border: 1px solid {edge}; border-radius: 6px; }}")
        parts = [tr("Sent to the tool:"), state["arguments"]]
        if state["result"]:
            parts += ["", tr("Came back:"), state["result"]]
        self.detail.setPlainText("\n".join(parts))
        self.setAccessibleName(f"{state['title']}: {tr(word)}")
        self.text = f"{state['title']} {about}"

    def _toggle(self, open_):
        self.head.setArrowType(Qt.ArrowType.DownArrow if open_ else Qt.ArrowType.RightArrow)
        self.detail.setVisible(open_)


def summary(layer):
    """One or two lines about what a result layer is: kind, size, coordinate system and the units of its fields."""
    crs = layer.crs().authid()
    if isinstance(layer, QgsRasterLayer):
        pixel = f"{layer.rasterUnitsPerPixelX():.4g} {QgsUnitTypes.toAbbreviatedString(layer.crs().mapUnits())}"
        return " · ".join(x for x in (
            tr("{bands} band(s)").format(bands=layer.bandCount()), f"{layer.width()} × {layer.height()} px",
            tr("pixel {size}").format(size=pixel), crs) if x)
    if not layer.isSpatial():
        first = tr("{count} rows").format(count=f"{layer.featureCount():,}")
    else:
        shape = QgsWkbTypes.geometryDisplayString(layer.geometryType())
        first = f"{shape} · " + tr("{count} features").format(count=f"{layer.featureCount():,}") + f" · {crs}"
    units = []
    for field in layer.fields():
        found = next((unit for end, unit in UNITS.items() if field.name().endswith(end)), "")
        if found and found not in units:
            units.append(found)
    return first + ("\n" + tr("Units in the table: {units}").format(units=", ".join(units)) if units else "")


def statistics(layer, limit=100_000):
    """A few lines about the numbers of a layer, computed here; nothing of it is sent anywhere."""
    if isinstance(layer, QgsRasterLayer):
        found = layer.dataProvider().bandStatistics(1, QgsRasterBandStats.Stats.All, layer.extent(), 250_000)
        return tr("Band 1: minimum {min}, maximum {max}, mean {mean}").format(
            min=f"{found.minimumValue:g}", max=f"{found.maximumValue:g}", mean=f"{found.mean:g}")
    numbers = [f for f in layer.fields() if f.isNumeric()][:12]
    totals = {f.name(): [0, 0.0, None, None] for f in numbers}  # count, sum, minimum, maximum
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setLimit(limit)
    for feature in layer.getFeatures(request):
        for name, total in totals.items():
            value = feature[name]
            if value is None or value == NULL:
                continue
            total[0] += 1
            total[1] += value
            total[2] = value if total[2] is None else min(total[2], value)
            total[3] = value if total[3] is None else max(total[3], value)
    lines = [tr("{count} features").format(count=f"{layer.featureCount():,}")]
    for name, (count, total, low, high) in totals.items():
        if count:
            lines.append(tr("{field}: sum {sum}, mean {mean}, minimum {min}, maximum {max}").format(
                field=name, sum=f"{total:,.6g}", mean=f"{total / count:,.6g}", min=f"{low:,.6g}", max=f"{high:,.6g}"))
    if layer.featureCount() > limit:
        lines.append(tr("Only the first {count} features were counted.").format(count=f"{limit:,}"))
    return "\n".join(lines)


def made_file(path):
    """The file a tool wrote, if it is still where the tools may write; a card opens nothing else."""
    real = Path(os.path.realpath(os.path.expanduser(path)))
    roots = (policy.output_dir(), Path(os.path.realpath(QgsProcessingUtils.tempFolder())))
    inside = real.suffix.lower() in policy.OUTPUT_TYPES and any(policy._inside(real, root) for root in roots)
    return real if inside and real.is_file() else None


def _method(layout, text):
    """A line that opens to show the method, the values and the assumptions behind a result."""
    head, body = QToolButton(), Text()
    head.setAutoRaise(True)
    head.setCheckable(True)
    head.setArrowType(Qt.ArrowType.RightArrow)
    head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    head.setText(tr("Method and assumptions"))
    body.setPlainText(text)
    body.hide()
    head.toggled.connect(lambda open_: (body.setVisible(open_),
                                        head.setArrowType(Qt.ArrowType.DownArrow if open_ else Qt.ArrowType.RightArrow)))
    layout.addWidget(head)
    layout.addWidget(body)
    return head, body


def _card(widget, name, kind=""):
    """The frame and the title of a card; returns its layout."""
    widget.setObjectName("ForestryResult")
    widget.setStyleSheet(CARD.format(name="ForestryResult"))
    title = QLabel(f"<b>{html.escape(name)}</b>" + (f" · {html.escape(kind)}" if kind else ""))
    title.setTextFormat(Qt.TextFormat.RichText)
    title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    title.setToolTip(html.escape(name))
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(8, 6, 8, 6)
    layout.setSpacing(4)
    widget.setMinimumWidth(60)  # or the words beside the icons would hold the dock wide
    layout.addWidget(title)
    return layout


class FileCard(QFrame):
    """A file that the assistant made, such as a report, a table or a map picture."""

    def __init__(self, path, name, method=None):
        super().__init__()
        self.kind, self.path, self.text = "result", path, name
        layout = _card(self, name, tr("file"))
        self.open = _button(tr("Open the file"), "/mActionFileOpen.svg")
        self.folder = _button(tr("Open its folder"), "/mIconFolder.svg")
        self.open.setText(tr("Open"))
        self.folder.setText(tr("Folder"))
        self.note = Text()
        self.note.hide()
        self.open.clicked.connect(lambda: self._show(lambda file: file))
        self.folder.clicked.connect(lambda: self._show(lambda file: file.parent))
        row = QHBoxLayout()
        row.setSpacing(2)
        row.addWidget(self.open)
        row.addWidget(self.folder)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.note)
        self.method = _method(layout, method) if method else None

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        _fit_labels(self, (self.open, self.folder))

    def _show(self, what):
        file = made_file(self.path)
        if file is None:
            self.note.setPlainText(tr("The file is no longer where it was written."))
            self.note.show()
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(what(file))))


class ResultCard(QFrame):
    """A layer that the assistant made, with what the user can do with it. Every button is the user's own action."""

    def __init__(self, iface, layer_id, name, method=None):
        super().__init__()
        self.kind, self.iface, self.layer_id, self.text = "result", iface, layer_id, name
        layer = self.layer()
        vector = isinstance(layer, QgsVectorLayer)
        table = vector and not layer.isSpatial()
        layout = _card(self, name, tr("table") if table else tr("raster") if isinstance(layer, QgsRasterLayer) else "")
        self.zoom = _button(tr("Zoom to the layer"), "/mActionZoomToLayer.svg")
        self.table = _button(tr("Open the attribute table"), "/mActionOpenTable.svg")
        self.visible = _button(tr("Show or hide the layer"), "/mActionShowAllLayers.svg")
        self.stats = _button(tr("Show statistics"), "/mActionSum.svg")
        self.export = _button(tr("Export…"), "/mActionFileSaveAs.svg")
        for button, word in ((self.zoom, tr("Zoom")), (self.table, tr("Table")), (self.visible, tr("Show/hide")),
                             (self.stats, tr("Statistics")), (self.export, tr("Export"))):
            button.setText(word)
        self.numbers = Text()
        self.numbers.hide()
        if layer is not None:
            about = muted(QLabel(summary(layer)))
            about.setTextFormat(Qt.TextFormat.PlainText)
            about.setWordWrap(True)
            about.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            layout.addWidget(about)
        row = QHBoxLayout()
        row.setSpacing(2)
        for button, action in ((self.zoom, self._zoom), (self.table, self._table), (self.visible, self._visible),
                               (self.stats, self._stats), (self.export, self._export)):
            button.clicked.connect(lambda _=False, do=action: self._with_layer(do))
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.numbers)
        self.table.setVisible(vector)
        self.zoom.setVisible(not table)
        self.visible.setVisible(not table)
        self.method = _method(layout, method) if method else None

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        _fit_labels(self, (self.zoom, self.table, self.visible, self.stats, self.export))

    def layer(self):
        return QgsProject.instance().mapLayer(self.layer_id)

    def _with_layer(self, action):
        layer = self.layer()
        if layer is None:
            self.numbers.setPlainText(tr("The layer is no longer in the project."))
            self.numbers.show()
        elif self.iface is not None:
            action(layer)

    def _zoom(self, layer):
        canvas = self.iface.mapCanvas()
        box = canvas.mapSettings().layerExtentToOutputCoordinates(layer, layer.extent())
        if not box.isNull():
            box.scale(1.05)
            canvas.setExtent(box)
            canvas.refresh()

    def _table(self, layer):
        self.iface.showAttributeTable(layer)

    def _visible(self, layer):
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node:
            node.setItemVisibilityChecked(not node.itemVisibilityChecked())

    def _stats(self, layer):
        if not self.numbers.isHidden():
            self.numbers.hide()
            return
        self.numbers.setPlainText(statistics(layer))
        self.numbers.show()

    def _export(self, layer):
        self.iface.setActiveLayer(layer)
        self.iface.actionLayerSaveAs().trigger()  # QGIS's own dialog: the user chooses file and format
