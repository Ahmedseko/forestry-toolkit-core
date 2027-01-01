"""Colours of the panel that follow the theme of QGIS and stay readable on it (at least 4.5 : 1 for text)."""
import html

from qgis.core import QgsApplication

COLOURS = {  # on a light theme, on a dark theme
    "link": ("#0b57d0", "#8ab4f8"),
    "muted": ("#53585c", "#c3c7cb"),
    "success": ("#1c7331", "#74c987"),
    "warning": ("#8a5100", "#f0b35a"),
    "error": ("#b3261e", "#ff9d94"),
    "running": ("#1a5fb4", "#8ab4f8"),
}


def dark(widget):
    # Night Mapping is a style sheet: the palette does not say that it is dark.
    return QgsApplication.themeName() == "Night Mapping" or widget.palette().window().color().lightness() < 128


def colour(widget, name):
    return COLOURS[name][dark(widget)]


def link(widget, href, text):
    return f'<a href="{href}" style="color:{colour(widget, "link")}">{html.escape(text)}</a>'


def muted(label):
    """Secondary text. Not setEnabled(False): the grey of a disabled widget is too faint to read."""
    label.setStyleSheet(f"QLabel {{ color: {colour(label, 'muted')}; }}")
    return label
