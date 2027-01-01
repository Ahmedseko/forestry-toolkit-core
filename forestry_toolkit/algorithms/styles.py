"""Default symbology of the output layers. Colours stay readable over imagery and on a light or dark canvas."""
from qgis.core import (Qgis, QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsEditorWidgetSetup, QgsFillSymbol,
                       QgsLineSymbol, QgsMarkerSymbol, QgsPalettedRasterRenderer, QgsRasterShader,
                       QgsRendererCategory, QgsSingleBandPseudoColorRenderer, QgsSingleSymbolRenderer)
from qgis.PyQt.QtGui import QColor


def symbol(layer, color, size=2.2, outline="#1f1f1f"):
    """Marker, line or transparent fill in one colour, whichever fits the layer."""
    kind = layer.geometryType()
    if kind == Qgis.GeometryType.Point:
        return QgsMarkerSymbol.createSimple({"name": "circle", "color": color, "outline_color": outline,
                                             "outline_width": "0.4", "size": str(size)})
    if kind == Qgis.GeometryType.Line:
        return QgsLineSymbol.createSimple({"color": color, "width": str(size * 0.3), "capstyle": "round"})
    fill = QColor(color)
    fill.setAlpha(60)
    return QgsFillSymbol.createSimple({"color": fill.name(QColor.NameFormat.HexArgb), "outline_color": color,
                                       "outline_width": "0.5"})


def single(layer, color, size=2.2):
    layer.setRenderer(QgsSingleSymbolRenderer(symbol(layer, color, size)))


def categories(layer, field, colors, labels=None):
    """colors maps each value of field to a colour; labels optionally maps it to the legend text."""
    size = 3.2 if layer.geometryType() == Qgis.GeometryType.Point else 2.2  # findings must be visible on the map
    layer.setRenderer(QgsCategorizedSymbolRenderer(field, [
        QgsRendererCategory(value, symbol(layer, color, size), str((labels or {}).get(value, value)))
        for value, color in colors.items()]))


def raster_classes(layer, classes):
    """Paletted style for a class raster: classes is a list of (value, colour, label)."""
    layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, [
        QgsPalettedRasterRenderer.Class(value, QColor(color), label) for value, color, label in classes]))


def ramp(layer, stops):
    """Smooth colours for a number raster: stops is a list of (value, colour) from low to high."""
    function = QgsColorRampShader(stops[0][0], stops[-1][0])
    function.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), f"{v:.3g}") for v, c in stops])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(function)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader))


def decimals(layer, names, places=2):
    """Show these columns rounded. The stored values keep all their decimals.

    shortcut: a value the user edits by hand is saved with `places` decimals, which is enough for metres.
    """
    for name in names:
        index = layer.fields().indexOf(name)
        if index >= 0:
            layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup(
                "Range", {"Style": "SpinBox", "Precision": places, "AllowNull": True}))


def points_style(layer):
    single(layer, "#ffd600", 3)


def crowns_style(layer):
    single(layer, "#00c853")
