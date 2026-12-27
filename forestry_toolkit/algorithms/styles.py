"""Default symbology of the output layers. Colours stay readable over imagery and on a light or dark canvas."""
from qgis.core import (Qgis, QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsFillSymbol, QgsLineSymbol,
                       QgsMarkerSymbol, QgsPalettedRasterRenderer, QgsRasterShader, QgsRendererCategory,
                       QgsSingleBandPseudoColorRenderer, QgsSingleSymbolRenderer)
from qgis.PyQt.QtGui import QColor


def symbol(layer, color, size=2.2, outline="#ffffff"):
    """Marker, line or transparent fill in one colour, whichever fits the layer."""
    kind = layer.geometryType()
    if kind == Qgis.GeometryType.Point:
        return QgsMarkerSymbol.createSimple({"name": "circle", "color": color, "outline_color": outline,
                                             "outline_width": "0.2", "size": str(size)})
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
    layer.setRenderer(QgsCategorizedSymbolRenderer(field, [
        QgsRendererCategory(value, symbol(layer, color), str((labels or {}).get(value, value)))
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


def points_style(layer):
    single(layer, "#ffd600")


def crowns_style(layer):
    single(layer, "#00c853")
