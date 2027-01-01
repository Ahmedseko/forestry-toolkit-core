"""Tools for the project, the map window, layouts and reports."""
import re

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsLayoutExporter,
                       QgsLayoutItemMap, QgsLayoutItemRegistry, QgsMapRendererParallelJob, QgsMapSettingsUtils,
                       QgsPointXY, QgsPrintLayout, QgsProject, QgsRectangle, QgsUnitTypes)
from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, QSize

from . import policy
from .gateway import Picture, tool
from .policy import Refused, find_layer

LAYER = {"type": "string", "maxLength": 500, "description": "Layer id or unique layer name, see list_layers."}
CRS = {"type": "string", "maxLength": 30, "description": "Coordinate system code, for example EPSG:4326."}
SIZE = {"type": "integer", "minimum": 64, "maximum": 2000}
EXTENT = {"type": "array", "items": {"type": "number"}, "maxItems": 4,
          "description": "[xmin, ymin, xmax, ymax] in the coordinate system given by crs."}


def crs_of(code):
    crs = QgsCoordinateReferenceSystem(code)
    if not crs.isValid():
        raise Refused(f"'{code}' is not a known coordinate system. Use a code such as EPSG:32750.")
    return crs


def to_map(call, extent, crs):
    """[xmin, ymin, xmax, ymax] in crs (default: the project's) as a rectangle in the map's coordinate system."""
    if len(extent) != 4 or extent[0] >= extent[2] or extent[1] >= extent[3]:
        raise Refused("extent must be [xmin, ymin, xmax, ymax] with xmin < xmax and ymin < ymax.")
    target = call.gateway.canvas().mapSettings().destinationCrs()
    transform = QgsCoordinateTransform(crs_of(crs) if crs else target, target, QgsProject.instance())
    return transform.transformBoundingBox(QgsRectangle(*extent))


def layer_extent(call, layer):
    transform = QgsCoordinateTransform(layer.crs(), call.gateway.canvas().mapSettings().destinationCrs(),
                                       QgsProject.instance())
    box = transform.transformBoundingBox(layer.extent())
    if box.isEmpty():
        box.grow(1)
    return box


# ---- project

@tool("project_info", "info", "read the project overview",
      "The open QGIS project: title, file name, coordinate system, number of layers, unsaved changes, QGIS version, "
      "and the names of the folders for files (give a file by its name or its path inside one of them). Start here.")
def project_info(call):
    project = QgsProject.instance()
    return {"title": project.title(), "file": project.fileName().rsplit("/", 1)[-1], "crs": project.crs().authid(),
            "layers": len(project.mapLayers()), "unsaved_changes": project.isDirty(), "qgis": Qgis.QGIS_VERSION,
            "readable_folders": [p.name for p in policy.allowed_dirs()], "output_folder": policy.output_dir().name}


@tool("project_layers", "info", "read the layer tree",
      "The layer panel as a tree: groups, order from top to bottom and visibility.")
def project_layers(call):
    def branch(node):
        out = []
        for child in node.children():
            entry = {"name": child.name(), "visible": child.isVisible()}
            if hasattr(child, "layerId"):
                entry["layer"] = child.layerId()
            else:
                entry["children"] = branch(child)
            out.append(entry)
        return out
    return {"tree": branch(QgsProject.instance().layerTreeRoot())}


@tool("project_crs", "info", "read the coordinate system of the project",
      "The project's coordinate system: code, name, units, and whether distances in map units are metres.")
def project_crs(call):
    crs = QgsProject.instance().crs()
    return {"crs": crs.authid(), "name": crs.description(), "geographic": crs.isGeographic(),
            "units": QgsUnitTypes.toString(crs.mapUnits())}


@tool("project_save", "edit", "save the project",
      "Save the open project to its file. Layer edits are not saved by this. Refused when the project has no file yet.")
def project_save(call):
    project = QgsProject.instance()
    if not project.fileName():
        raise Refused("The project has never been saved. Ask the user to save it once with a file name.")
    if not project.write():
        raise Refused(f"QGIS could not save the project: {project.error()}")
    return {"saved": True}


# ---- map window

@tool("map_extent", "data", "read where the map or a layer is",
      "Extent of the map window, or of one layer, in the project's coordinate system and in longitude/latitude, with "
      "the map scale. This tells where the project is.", {"layer": LAYER})
def map_extent(call, layer=None):
    canvas = call.gateway.canvas()
    box = layer_extent(call, find_layer(layer)) if layer else canvas.extent()
    crs = canvas.mapSettings().destinationCrs()
    degrees = QgsCoordinateTransform(crs, crs_of("EPSG:4326"), QgsProject.instance()).transformBoundingBox(box)
    return {"crs": crs.authid(), "extent": rounded(box, 3), "lon_lat": rounded(degrees, 6),
            "scale": round(canvas.scale())}


def rounded(box, digits):
    return [round(v, digits) for v in (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())]


@tool("map_zoom", "view", "zoom the map",
      "Zoom the map window to a layer, to its selected features, to an extent, or to a scale.",
      {"layer": LAYER, "selected": {"type": "boolean"}, "extent": EXTENT, "crs": CRS,
       "scale": {"type": "number", "minimum": 1, "maximum": 1e9}})
def map_zoom(call, layer=None, selected=False, extent=None, crs=None, scale=None):
    canvas = call.gateway.canvas()
    if layer:
        found = find_layer(layer)
        if selected:
            canvas.zoomToSelected(found)
        else:
            box = layer_extent(call, found)
            box.scale(1.05)
            canvas.setExtent(box)
    elif extent:
        canvas.setExtent(to_map(call, extent, crs))
    elif scale is None:
        raise Refused("Give a layer, an extent or a scale.")
    if scale is not None:
        canvas.zoomScale(scale)
    canvas.refresh()
    return {"scale": round(canvas.scale())}


@tool("map_pan", "view", "move the map",
      "Centre the map window on a point, or move it by a share of its width and height (for example dx 0.5 = half a "
      "window to the right).",
      {"x": {"type": "number"}, "y": {"type": "number"}, "crs": CRS,
       "dx": {"type": "number", "minimum": -10, "maximum": 10},
       "dy": {"type": "number", "minimum": -10, "maximum": 10}})
def map_pan(call, x=None, y=None, crs=None, dx=0, dy=0):
    canvas = call.gateway.canvas()
    target = canvas.mapSettings().destinationCrs()
    centre = canvas.center()
    if x is not None and y is not None:
        centre = QgsCoordinateTransform(crs_of(crs) if crs else target, target,
                                        QgsProject.instance()).transform(QgsPointXY(x, y))
    canvas.setCenter(QgsPointXY(centre.x() + dx * canvas.extent().width(), centre.y() + dy * canvas.extent().height()))
    canvas.refresh()
    return {"moved": True}


@tool("map_refresh", "view", "redraw the map", "Redraw the map window, for example after a style change.")
def map_refresh(call):
    call.gateway.canvas().refreshAllLayers()
    return {"refreshed": True}


def _settings(call, layers, extent, crs, width, height):
    canvas = call.gateway.canvas()
    settings = canvas.mapSettings()
    if width or height:
        size = canvas.size()
        width = width or round(height * size.width() / max(size.height(), 1))
        height = height or round(width * size.height() / max(size.width(), 1))
        settings.setOutputSize(QSize(width, height))
    if layers:
        settings.setLayers([find_layer(name) for name in layers])
        if not extent:
            box = QgsRectangle()
            for layer in settings.layers():
                box.combineExtentWith(layer_extent(call, layer))
            box.scale(1.05)
            settings.setExtent(box)
    if extent:
        settings.setExtent(to_map(call, extent, crs))
    size = settings.outputSize()
    if size.width() < 1 or size.height() < 1 or settings.extent().isEmpty():
        raise Refused("The map is empty. Zoom to a layer first or give an extent and a size.")
    return settings


def _draw(settings):
    job = QgsMapRendererParallelJob(settings)
    job.start()
    job.waitForFinished()
    return job.renderedImage()


def _png(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def _picture(call, image, settings):
    """The image plus an id, so that digitize_features can turn its pixels into map positions."""
    screens = call.gateway.screens
    name = f"screen{call.id}"
    screens[call.client, name] = (settings.mapToPixel(), settings.destinationCrs(),
                                  image.width() / settings.outputSize().width())
    while len(screens) > 20:
        screens.popitem(last=False)
    return Picture(_png(image), {
        "screen": name, "width": image.width(), "height": image.height(),
        "metres_per_pixel": round(settings.mapUnitsPerPixel() * settings.outputSize().width() / image.width()
                                  * QgsUnitTypes.fromUnitToUnitFactor(settings.destinationCrs().mapUnits(),
                                                                      Qgis.DistanceUnit.Meters), 4),
        "layers": [layer.name() for layer in settings.layers()]})


PICTURE = {"layers": {"type": "array", "items": LAYER, "maxItems": 50,
                      "description": "Layers to draw, top first. Empty draws the visible layers."},
           "extent": EXTENT, "crs": CRS, "width": SIZE, "height": SIZE}


@tool("map_screenshot", "data", "see the map window",
      "Picture of the map window as the user sees it, at most 1280 pixels wide. Pixel positions in it can be used in "
      "digitize_features through the returned screen id.")
def map_screenshot(call):
    canvas = call.gateway.canvas()
    settings = canvas.mapSettings()
    image = canvas.grab().toImage() if canvas.isVisible() else _draw(settings)
    if image.width() > 1280:
        image = image.scaledToWidth(1280)
    return _picture(call, image, settings)


@tool("map_render", "data", "see a map picture",
      "Draw chosen layers and extent as a picture without changing the map window. Pixel positions in it can be used "
      "in digitize_features through the returned screen id.", PICTURE)
def map_render(call, layers=None, extent=None, crs=None, width=1024, height=None):
    settings = _settings(call, layers, extent, crs, width, height)
    return _picture(call, _draw(settings), settings)


@tool("map_export", "write", "save a map picture",
      "Save a georeferenced map picture (PNG or JPG with a world file) in the output folder. You do not see it.",
      {"file": {"type": "string", "maxLength": 200, "description": "New file name, for example map.png."}, **PICTURE},
      ["file"])
def map_export(call, file, layers=None, extent=None, crs=None, width=2000, height=None):
    path = policy.writable(file, (".png", ".jpg"))
    settings = _settings(call, layers, extent, crs, width, height)
    if not _draw(settings).save(str(path)):
        raise Refused(f"'{path.name}' could not be written.")
    world = path.with_suffix(".pgw" if path.suffix.lower() == ".png" else ".jgw")
    world.write_text(QgsMapSettingsUtils.worldFileContent(settings), encoding="ascii")
    return {"file": str(path), "crs": settings.destinationCrs().authid()}


# ---- layouts and reports

def _layout(name):
    layout = QgsProject.instance().layoutManager().layoutByName(name)
    if not isinstance(layout, QgsPrintLayout):
        raise Refused(f"There is no print layout '{name}'. See list_layouts.")
    return layout


NAME = {"type": "string", "maxLength": 300, "description": "Layout name, see list_layouts."}


@tool("list_layouts", "info", "list the print layouts", "Print layouts of the project.")
def list_layouts(call):
    return {"layouts": [{"name": x.name(), "pages": x.pageCollection().pageCount(), "atlas": x.atlas().enabled()}
                        for x in QgsProject.instance().layoutManager().printLayouts()]}


@tool("layout_info", "info", "read a print layout", "Page sizes, items and map scales of a print layout.",
      {"layout": NAME}, ["layout"])
def layout_info(call, layout):
    found, registry = _layout(layout), QgsLayoutItemRegistry
    pages = [found.pageCollection().page(i).pageSize() for i in range(found.pageCollection().pageCount())]
    items = []
    for item in found.items():
        if hasattr(item, "displayName") and hasattr(item, "uuid") and item.type() != registry.ItemType.LayoutPage:
            entry = {"id": item.id(), "name": item.displayName(), "type": type(item).__name__[len("QgsLayoutItem"):]}
            if isinstance(item, QgsLayoutItemMap):
                entry["scale"] = round(item.scale())
            items.append(entry)
    return {"name": found.name(), "items": items, "pages": [
        {"width": s.width(), "height": s.height(), "units": QgsUnitTypes.toAbbreviatedString(s.units())}
        for s in pages]}


@tool("layout_export", "write", "export a print layout",
      "Export a print layout to a PDF, PNG or JPG in the output folder.",
      {"layout": NAME, "file": {"type": "string", "maxLength": 200, "description": "New file name, e.g. map.pdf."},
       "dpi": {"type": "integer", "minimum": 50, "maximum": 600}}, ["layout", "file"])
def layout_export(call, layout, file, dpi=200):
    found, path = _layout(layout), policy.writable(file, (".pdf", ".png", ".jpg"))
    exporter = QgsLayoutExporter(found)
    if path.suffix.lower() == ".pdf":
        options = QgsLayoutExporter.PdfExportSettings()
        options.dpi = dpi
        result = exporter.exportToPdf(str(path), options)
    else:
        options = QgsLayoutExporter.ImageExportSettings()
        options.dpi = dpi
        result = exporter.exportToImage(str(path), options)
    if result != QgsLayoutExporter.ExportResult.Success:
        raise Refused(f"The layout could not be exported: {exporter.errorMessage() or 'unknown reason'}")
    return {"file": str(path)}


@tool("report_generate", "write", "write a report",
      "Write an HTML report in the output folder from headings, paragraphs and tables that you supply. Say in the text "
      "where the numbers come from; the report is marked as written with an AI client.",
      {"file": {"type": "string", "maxLength": 200, "description": "New file name, for example report.html."},
       "title": {"type": "string", "maxLength": 200},
       "sections": {"type": "array", "maxItems": 50, "items": {
           "type": "object", "properties": {
               "heading": {"type": "string", "maxLength": 200}, "text": {"type": "string", "maxLength": 10000},
               "columns": {"type": "array", "maxItems": 20, "items": {"type": "string", "maxLength": 100}},
               "rows": {"type": "array", "maxItems": 1000, "items": {"type": "array", "maxItems": 20}}},
           "additionalProperties": False}}}, ["file", "title", "sections"])
def report_generate(call, file, title, sections):
    from ..core.report import Report
    path = policy.writable(file, (".html",))
    report = Report(title)
    for section in sections:
        if section.get("heading"):
            report.heading(section["heading"])
        for paragraph in filter(None, re.split(r"\n\s*\n", section.get("text", ""))):
            report.text(paragraph)
        if section.get("columns"):
            n = len(section["columns"])
            report.table(section["columns"], [(row + [""] * n)[:n] for row in section.get("rows", [])])
    report.save(path, f"Written with the AI client {call.client} through Forestry Toolkit. Check the content.")
    return {"file": str(path)}
