"""Tools that read, style, filter, create and edit layers."""
import json

from qgis.core import (NULL, Qgis, QgsCategorizedSymbolRenderer, QgsClassificationJenks, QgsCoordinateTransform,
                       QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsField,
                       QgsGeometry, QgsGraduatedSymbolRenderer, QgsJsonUtils, QgsPalLayerSettings, QgsPointXY,
                       QgsProject, QgsRasterLayer, QgsRendererCategory, QgsSingleSymbolRenderer,
                       QgsStatisticalSummary, QgsStyle, QgsTextFormat, QgsVectorFileWriter, QgsVectorLayer,
                       QgsVectorLayerSimpleLabeling, QgsVectorLayerUtils)
from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, QMetaType, QTime
from qgis.PyQt.QtGui import QColor

from ..algorithms.styles import symbol
from ..core.coords import utm_epsg
from ..i18n import tr
from . import policy
from .gateway import tool
from .policy import Refused, find_layer
from .tools_project import CRS, LAYER, crs_of

MAX_EDITS = 1000
FIELD = {"type": "string", "maxLength": 200, "description": "Field name."}
COLOR = {"type": "string", "maxLength": 9, "description": "Colour as #rrggbb."}
WHERE = {"type": "string", "maxLength": 5000, "description": "QGIS expression, for example \"dbh\" > 30."}
IDS = {"type": "array", "items": {"type": "integer"}, "maxItems": MAX_EDITS, "description": "Feature ids."}
GEOMETRY = {"anyOf": [{"type": "object"}, {"type": "string"}], "description": "GeoJSON geometry object or WKT text."}
KINDS = {"point": "Point", "line": "LineString", "polygon": "Polygon", "table": "None"}
FIELD_TYPES = {"text": QMetaType.Type.QString, "integer": QMetaType.Type.LongLong, "decimal": QMetaType.Type.Double,
               "boolean": QMetaType.Type.Bool, "date": QMetaType.Type.QDate, "datetime": QMetaType.Type.QDateTime}


def vector(name):
    layer = find_layer(name)
    if not isinstance(layer, QgsVectorLayer):
        raise Refused(f"'{layer.name()}' is not a vector layer.")
    return layer


def plain(value):
    """A field value as JSON can hold it."""
    if value is None or value == NULL:
        return None
    if isinstance(value, (QDate, QDateTime, QTime)):
        return value.toString("yyyy-MM-dd" if isinstance(value, QDate) else
                              "HH:mm:ss" if isinstance(value, QTime) else "yyyy-MM-ddTHH:mm:ss")
    if isinstance(value, (QByteArray, bytes)):
        return f"({len(value)} bytes)"
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value[:100]]
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in list(value.items())[:100]}
    if isinstance(value, str):
        return value if len(value) <= 500 else value[:500] + "…"
    return value if isinstance(value, (bool, int, float)) else str(value)


def field_names(layer, names):
    unknown = [n for n in names if layer.fields().lookupField(n) < 0]
    if unknown:
        raise Refused(f"'{layer.name()}' has no field {', '.join(unknown)}. It has: "
                      f"{', '.join(f.name() for f in layer.fields())}.")
    return [layer.fields()[layer.fields().lookupField(n)].name() for n in names]


def matching(layer, where):
    """Feature request for a checked expression, which must be valid for this layer."""
    request = QgsFeatureRequest()
    if where:
        parsed = policy.expression(where)
        field_names(layer, [c for c in parsed.referencedColumns() if c != QgsFeatureRequest.ALL_ATTRIBUTES])
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        if not parsed.prepare(context) or parsed.hasEvalError():
            raise Refused(f"The expression does not fit this layer: {parsed.evalErrorString()}")
        request.setFilterExpression(where).setExpressionContext(context)
    return request


# ---- reading

def _brief(layer):
    entry = {"id": layer.id(), "name": layer.name(), "crs": layer.crs().authid(),
             "type": Qgis.LayerType(layer.type()).name.lower()}
    node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
    entry["visible"] = bool(node and node.isVisible())
    if not layer.isValid():
        entry["problem"] = "the data source cannot be opened"
    if isinstance(layer, QgsVectorLayer):
        entry.update(geometry=Qgis.GeometryType(layer.geometryType()).name.lower(), features=layer.featureCount())
    elif isinstance(layer, QgsRasterLayer):
        entry.update(columns=layer.width(), rows=layer.height(), bands=layer.bandCount())
    return entry


@tool("list_layers", "info", "list the layers",
      "All layers of the project with id, name, type, coordinate system, size and visibility.",
      {"type": {"type": "string", "enum": ["vector", "raster"]},
       "search": {"type": "string", "maxLength": 200, "description": "Part of the layer name."}})
def list_layers(call, type=None, search=""):  # noqa: A002
    found = [_brief(layer) for layer in QgsProject.instance().mapLayers().values()]
    return {"layers": [x for x in found if type in (None, x["type"]) and search.lower() in x["name"].lower()]}


@tool("layer_info", "info", "read how a layer is built",
      "Structure of one layer: kind, size, coordinate system, fields or bands, filter, selection, editability. No "
      "contents: use layer_features or layer_statistics for those.", {"layer": LAYER}, ["layer"])
def layer_info(call, layer):
    found = find_layer(layer)
    info = {**_brief(found), "stored_as": found.providerType(), "metric": found.crs().mapUnits() == Qgis.DistanceUnit.Meters}
    if found.crs().isGeographic() and not found.extent().isNull():
        # A model guesses the UTM zone wrong; the position itself is not sent, a projected layer tells as much.
        centre = found.extent().center()
        try:
            info["metric_crs"] = f"EPSG:{utm_epsg(centre.x(), centre.y())}"
        except ValueError:
            pass  # polar areas have no UTM zone
    if isinstance(found, QgsVectorLayer):
        info.update(layer_fields(call, layer), editing=found.isEditable(), read_only=found.readOnly(),
                    filter=found.subsetString(), selected=found.selectedFeatureCount())
    elif isinstance(found, QgsRasterLayer):
        info["pixel_size"] = [found.rasterUnitsPerPixelX(), found.rasterUnitsPerPixelY()]
        info["band_names"] = [found.bandName(i + 1) for i in range(found.bandCount())][:50]
    return info


@tool("layer_fields", "info", "read the fields of a layer", "Names, types and aliases of the fields of a vector layer.",
      {"layer": LAYER}, ["layer"])
def layer_fields(call, layer):
    return {"fields": [{"name": f.name(), "type": f.friendlyTypeString(), "alias": f.alias()}
                       for f in vector(layer).fields()]}


@tool("layer_features", "data", "read rows of a layer",
      "Rows of a vector layer: feature id, attributes and, on request, geometry as WKT in the layer's coordinate "
      "system. Reads 20 rows by default; use offset for the next ones.",
      {"layer": LAYER, "where": WHERE, "fields": {"type": "array", "items": FIELD, "maxItems": 100},
       "limit": {"type": "integer", "minimum": 1, "maximum": 500},
       "offset": {"type": "integer", "minimum": 0}, "geometry": {"type": "boolean"},
       "selected": {"type": "boolean", "description": "Only the selected features."}}, ["layer"])
def layer_features(call, layer, where="", fields=None, limit=20, offset=0, geometry=False, selected=False):
    found = vector(layer)
    names = field_names(found, fields) if fields else [f.name() for f in found.fields()][:100]
    request = matching(found, where)
    if not geometry and not where:
        request.setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    if not selected:
        request.setLimit(offset + limit + 1)
    rows, more = [], False
    for i, feature in enumerate(found.getSelectedFeatures(request) if selected else found.getFeatures(request)):
        if i >= offset + limit:
            more = True
            break
        if i >= offset:
            row = {"id": feature.id(), **{n: plain(feature[n]) for n in names}}
            if geometry:
                wkt = feature.geometry().asWkt(6 if found.crs().isGeographic() else 2)
                row["geometry"] = wkt if len(wkt) <= 20_000 else f"too long ({len(wkt)} characters)"
            rows.append(row)
    return {"rows": rows, "more": more}


@tool("layer_statistics", "data", "read statistics of a layer",
      "Statistics of one field of a vector layer (count, empty, minimum, maximum, mean, median, sum, standard "
      "deviation, or the most frequent values of a text), or of one band of a raster.",
      {"layer": LAYER, "field": FIELD, "where": WHERE, "band": {"type": "integer", "minimum": 1}}, ["layer"])
def layer_statistics(call, layer, field=None, where="", band=1):
    found = find_layer(layer)
    if isinstance(found, QgsRasterLayer):
        if band > found.bandCount():
            raise Refused(f"The raster has {found.bandCount()} bands.")
        s = found.dataProvider().bandStatistics(band, extent=found.extent(), sampleSize=250_000)
        return {"band": found.bandName(band), "minimum": s.minimumValue, "maximum": s.maximumValue, "mean": s.mean,
                "standard_deviation": s.stdDev, "note": "estimated from a sample of at most 250 000 pixels"}
    found = vector(layer)
    if field is None:
        raise Refused(f"Give a field: {', '.join(f.name() for f in found.fields())}.")
    name = field_names(found, [field])[0]
    values = [feature[name] for feature in found.getFeatures(
        matching(found, where).setSubsetOfAttributes([name], found.fields()))]
    known = [v for v in values if v is not None and v != NULL]
    out = {"field": name, "count": len(values), "empty": len(values) - len(known)}
    if found.fields()[found.fields().lookupField(name)].isNumeric():
        s = QgsStatisticalSummary()
        s.calculate([float(v) for v in known])
        if known:
            out.update(minimum=s.min(), maximum=s.max(), mean=s.mean(), median=s.median(), sum=s.sum(),
                       standard_deviation=s.sampleStDev() if len(known) > 1 else None)
        return out
    counts = {}
    for v in known:
        counts[str(plain(v))] = counts.get(str(plain(v)), 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:20]
    return {**out, "different": len(counts), "most_frequent": [{"value": k, "count": n} for k, n in top]}


@tool("expression_preview", "data", "test an expression",
      "Check a QGIS expression and show its result for the first features of a layer. Use it before you suggest an "
      "expression to the user or use one in another tool.",
      {"layer": LAYER, "expression": WHERE, "limit": {"type": "integer", "minimum": 1, "maximum": 20}},
      ["layer", "expression"])
def expression_preview(call, layer, expression, limit=5):
    found = vector(layer)
    matching(found, expression)
    parsed = QgsExpression(expression)
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(found))
    parsed.prepare(context)
    rows = []
    for feature in found.getFeatures(QgsFeatureRequest().setLimit(limit)):
        context.setFeature(feature)
        value = parsed.evaluate(context)
        rows.append({"id": feature.id(), "error": parsed.evalErrorString()} if parsed.hasEvalError()
                    else {"id": feature.id(), "result": plain(value)})
    return {"valid": True, "results": rows}


# ---- display

@tool("layer_add", "write", "add a layer from a file",
      "Add a vector or raster file from the readable folders (see project_info) to the project.",
      {"file": {"type": "string", "maxLength": 1000}, "name": {"type": "string", "maxLength": 200},
       "sublayer": {"type": "string", "maxLength": 200, "description": "Table inside a GeoPackage or Excel file."}},
      ["file"])
def layer_add(call, file, name="", sublayer=""):
    path = policy.data_file(file)
    name = name or path.stem
    if path.suffix.lower() in (".tif", ".tiff", ".jp2", ".img", ".asc", ".png", ".jpg", ".jpeg"):
        layer = QgsRasterLayer(str(path), name)
    else:
        if sublayer and not sublayer.replace("_", "").replace(" ", "").isalnum():
            raise Refused("sublayer may contain letters, digits, spaces and _ only.")
        layer = QgsVectorLayer(str(path) + (f"|layername={sublayer}" if sublayer else ""), name, "ogr")
    if not layer.isValid():
        raise Refused(f"QGIS cannot open '{path.name}'.")
    QgsProject.instance().addMapLayer(layer)
    return _brief(layer)


@tool("layer_visibility", "view", "show or hide a layer", "Show or hide a layer in the map.",
      {"layer": LAYER, "visible": {"type": "boolean"}}, ["layer", "visible"])
def layer_visibility(call, layer, visible):
    node = QgsProject.instance().layerTreeRoot().findLayer(find_layer(layer).id())
    if node is None:
        raise Refused("The layer is not in the layer panel.")
    node.setItemVisibilityCheckedParentRecursive(True) if visible else node.setItemVisibilityChecked(False)
    return {"visible": node.isVisible()}


@tool("layer_style", "write", "change the style of a layer",
      "Style of a vector layer: one colour, one colour per value of a field (categories), or a colour ramp over a "
      "number field (graduated). Opacity also works for rasters.",
      {"layer": LAYER, "mode": {"type": "string", "enum": ["single", "categories", "graduated"]}, "field": FIELD,
       "color": COLOR, "colors": {"type": "object", "description": "For categories: {value: #rrggbb}."},
       "ramp": {"type": "string", "maxLength": 50, "description": "Name of a QGIS colour ramp, for example Greens."},
       "classes": {"type": "integer", "minimum": 2, "maximum": 12},
       "size": {"type": "number", "minimum": 0.1, "maximum": 50, "description": "Marker size or line width scale."},
       "opacity": {"type": "number", "minimum": 0, "maximum": 1}}, ["layer"])
def layer_style(call, layer, mode=None, field=None, color=None, colors=None, ramp="Greens", classes=5, size=2.2,
                opacity=None):
    found = find_layer(layer)
    if opacity is not None:
        found.setOpacity(opacity)
    mode = mode or ("single" if color else None)
    if mode:
        if not isinstance(found, QgsVectorLayer) or not found.isSpatial():
            raise Refused("Only the opacity of this layer can be changed.")
        for value in [color, *(colors or {}).values()]:
            if value is not None and not QColor(str(value)).isValid():
                raise Refused(f"'{value}' is not a colour. Use #rrggbb.")
        chosen = QgsStyle.defaultStyle().colorRamp(ramp)
        if mode != "single":
            if field is None:
                raise Refused("Give the field to colour by.")
            field = field_names(found, [field])[0]
            if chosen is None:
                raise Refused(f"There is no colour ramp '{ramp}'. Examples: Greens, Blues, Reds, Spectral, Viridis.")
        if mode == "single":
            renderer = QgsSingleSymbolRenderer(symbol(found, color or "#2e7d32", size))
        elif mode == "categories":
            values = sorted((v for v in found.uniqueValues(found.fields().lookupField(field), 101) if v != NULL), key=str)
            if len(values) > 100:
                raise Refused("The field has more than 100 different values. Use mode graduated or another field.")
            palette = colors or {}
            renderer = QgsCategorizedSymbolRenderer(field, [QgsRendererCategory(
                v, symbol(found, palette.get(str(plain(v))) or chosen.color((i + 1) / len(values)).name(), size),
                str(plain(v))) for i, v in enumerate(values)])
        else:
            if not found.fields()[found.fields().lookupField(field)].isNumeric():
                raise Refused(f"'{field}' is not a number field. Use mode categories.")
            renderer = QgsGraduatedSymbolRenderer(field)
            renderer.setSourceSymbol(symbol(found, "#2e7d32", size))
            renderer.setSourceColorRamp(chosen)
            renderer.setClassificationMethod(QgsClassificationJenks())
            renderer.updateClasses(found, classes)
        found.setRenderer(renderer)
    _redraw(call, found)
    return {"styled": found.name()}


def _redraw(call, layer):
    layer.triggerRepaint()
    if call.gateway.iface:
        call.gateway.iface.layerTreeView().refreshLayerSymbology(layer.id())


@tool("layer_labels", "write", "change the labels of a layer", "Switch labels on for a field, or off.",
      {"layer": LAYER, "field": FIELD, "visible": {"type": "boolean"},
       "size": {"type": "number", "minimum": 4, "maximum": 72}}, ["layer"])
def layer_labels(call, layer, field=None, visible=True, size=9):
    found = vector(layer)
    if visible:
        if field is None:
            raise Refused("Give the field to show.")
        settings, text = QgsPalLayerSettings(), QgsTextFormat()
        settings.fieldName, settings.isExpression = field_names(found, [field])[0], False
        text.setSize(size)
        text.buffer().setEnabled(True)
        settings.setFormat(text)
        found.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    found.setLabelsEnabled(visible)
    _redraw(call, found)
    return {"labels": visible}


@tool("layer_select", "view", "select features",
      "Select features by expression or by id. method: new, add, remove.",
      {"layer": LAYER, "where": WHERE, "ids": IDS, "method": {"type": "string", "enum": ["new", "add", "remove"]}},
      ["layer"])
def layer_select(call, layer, where="", ids=None, method="new"):
    found = vector(layer)
    if not where and ids is None:
        raise Refused("Give an expression (where) or feature ids.")
    if where:
        request = matching(found, where).setSubsetOfAttributes(
            [found.fields().lookupField(c) for c in QgsExpression(where).referencedColumns()
             if found.fields().lookupField(c) >= 0])
        ids = [f.id() for f in found.getFeatures(request)]
    kind = Qgis.SelectBehavior
    found.selectByIds(ids, {"new": kind.SetSelection, "add": kind.AddToSelection,
                            "remove": kind.RemoveFromSelection}[method])
    return {"selected": found.selectedFeatureCount()}


@tool("selection_clear", "view", "clear the selection", "Deselect everything in all layers.")
def selection_clear(call):
    for layer in QgsProject.instance().mapLayers().values():
        if isinstance(layer, QgsVectorLayer):
            layer.removeSelection()
    return {"cleared": True}


@tool("layer_filter", "write", "filter a layer",
      "Show only features that match a simple filter (fields, values and operators, no functions). All tools then work "
      "on the filtered layer. An empty filter shows everything again.",
      {"layer": LAYER, "where": WHERE}, ["layer", "where"])
def layer_filter(call, layer, where):
    found = vector(layer)
    if found.providerType() != "memory":
        raise Refused("Layer filters are limited to memory layers. Use layer_features for other providers.")
    if where:
        matching(found, policy.plain_filter(where))
    if found.isEditable():
        raise Refused("The layer is being edited. The user must finish that first.")
    if not found.setSubsetString(where):
        raise Refused("This layer does not accept the filter.")
    return {"features": found.featureCount()}


# ---- creating and editing

def _impact(arguments):
    """Approval text for a change of existing features: which layer, how many features, and what happens to them."""
    layer = vector(arguments["layer"])
    ids = [arguments["id"]] if "id" in arguments else _targets(layer, arguments.get("ids"), arguments.get("where", ""))
    lines = [tr("Layer: {name}").format(name=layer.name()),
             tr("Features: {count} of {total}").format(count=len(ids), total=layer.featureCount())]
    if arguments.get("where"):
        lines.append(tr("Chosen by: {expression}").format(expression=arguments["where"]))
    return "\n".join(lines + [f"{k} = {v}" for k, v in arguments.get("values", {}).items()])


def _additions(arguments):
    count = len(arguments.get("features", arguments.get("shapes", ())))
    return "\n".join([tr("Layer: {name}").format(name=vector(arguments["layer"]).name()),
                      tr("New features: {count}").format(count=count)])


def _geometry(layer, given, crs=""):
    """A valid geometry that fits the layer, from GeoJSON or WKT."""
    if isinstance(given, dict):
        geometry = QgsJsonUtils.geometryFromGeoJson(json.dumps(given))
    else:
        geometry = QgsGeometry.fromWkt(str(given))
    if geometry.isNull():
        raise Refused("A geometry could not be read. Use WKT or a GeoJSON geometry.")
    if crs:
        geometry.transform(QgsCoordinateTransform(crs_of(crs), layer.crs(), QgsProject.instance()))
    fitting = geometry.coerceToType(layer.wkbType())
    if len(fitting) != 1 or geometry.type() != layer.geometryType():
        raise Refused(f"The layer needs {Qgis.GeometryType(layer.geometryType()).name.lower()} geometries, one each.")
    if not fitting[0].isGeosValid():
        raise Refused(f"A geometry is not valid: {fitting[0].lastError() or 'its outline crosses itself'}")
    return fitting[0]


def _values(layer, given):
    """{field index: value} for a {name: value} dict, converted to the field types."""
    out = {}
    for name, value in given.items():
        index = layer.fields().lookupField(field_names(layer, [name])[0])
        ok = layer.fields()[index].convertCompatible(value) if value is not None else NULL
        ok = ok[1] if isinstance(ok, tuple) and ok[0] is True else ok[0] if isinstance(ok, tuple) else ok
        if value is not None and (ok is None or ok == NULL):
            raise Refused(f"'{value}' does not fit the field {name} ({layer.fields()[index].friendlyTypeString()}).")
        out[index] = ok
    return out


def _edit(call, layer, title, work):
    """Run work() as one undoable step. The user's layers stay in edit mode: only the user can save them."""
    own = not layer.isEditable() and call.gateway.created.get((call.client, layer.id())) is layer
    if not layer.isEditable() and not layer.startEditing():
        raise Refused(f"'{layer.name()}' cannot be edited.")
    layer.beginEditCommand(f"{call.client}: {title}")
    try:
        done = work()
    except Exception:
        layer.destroyEditCommand()
        raise
    layer.endEditCommand()
    layer.triggerRepaint()
    if own:
        if not layer.commitChanges():
            raise Refused("; ".join(layer.commitErrors()))
        return {**done, "saved": True}
    return {**done, "saved": False, "note": "The layer is in edit mode. The user can undo the change or save it with "
                                            "Save Layer Edits."}


@tool("create_layer", "write", "create a layer",
      "Create an empty vector layer, in memory or as a new GeoPackage in the output folder, and add it to the project.",
      {"name": {"type": "string", "maxLength": 100}, "geometry": {"type": "string", "enum": list(KINDS)}, "crs": CRS,
       "fields": {"type": "array", "maxItems": 100, "items": {
           "type": "object", "required": ["name", "type"], "additionalProperties": False, "properties": {
               "name": {"type": "string", "maxLength": 60}, "type": {"type": "string", "enum": list(FIELD_TYPES)}}}},
       "file": {"type": "string", "maxLength": 200, "description": "New file name ending in .gpkg."}},
      ["name", "geometry"])
def create_layer(call, name, geometry, crs="", fields=(), file=""):
    crs = crs_of(crs) if crs else QgsProject.instance().crs()
    layer = QgsVectorLayer(f"{KINDS[geometry]}?crs={crs.authid()}", name, "memory")
    layer.dataProvider().addAttributes([QgsField(f["name"], FIELD_TYPES[f["type"]]) for f in fields])
    layer.updateFields()
    if file:
        path, options = policy.writable(file, (".gpkg",)), QgsVectorFileWriter.SaveVectorOptions()
        options.driverName, options.layerName = "GPKG", "layer"
        error = QgsVectorFileWriter.writeAsVectorFormatV3(layer, str(path), QgsProject.instance().transformContext(),
                                                          options)
        if error[0] != QgsVectorFileWriter.WriterError.NoError:
            raise Refused(f"The file could not be written: {error[1]}")
        layer = QgsVectorLayer(f"{path}|layername=layer", name, "ogr")
    call.gateway.created[(call.client, layer.id())] = layer
    QgsProject.instance().addMapLayer(layer)
    return _brief(layer)


FEATURES = {"type": "array", "maxItems": MAX_EDITS, "items": {
    "type": "object", "additionalProperties": False,
    "properties": {"geometry": GEOMETRY, "attributes": {"type": "object"}}}}


@tool("add_features", "edit", "add features",
      "Add features to a vector layer. Coordinates are in the layer's coordinate system unless crs is given.",
      {"layer": LAYER, "features": FEATURES, "crs": CRS}, ["layer", "features"], preview=_additions)
def add_features(call, layer, features, crs=""):
    found, new = vector(layer), []
    for given in features:
        geometry = _geometry(found, given["geometry"], crs) if given.get("geometry") else QgsGeometry()
        new.append(QgsVectorLayerUtils.createFeature(found, geometry, _values(found, given.get("attributes", {}))))
    return _add(call, found, new)


def _add(call, layer, new):
    def work():
        if not layer.addFeatures(new):
            raise Refused("The features could not be added.")
        return {"added": len(new)}
    return _edit(call, layer, f"add {len(new)} features", work)


@tool("digitize_features", "edit", "draw features from a map picture",
      "Add features traced on a picture from map_screenshot or map_render. Give pixel positions [column, row] from the "
      "top left corner of that picture; they become map coordinates. Check the result with a new picture.",
      {"layer": LAYER, "screen": {"type": "string", "maxLength": 40, "description": "Screen id of the picture."},
       "shapes": {"type": "array", "maxItems": 200, "items": {
           "type": "object", "required": ["pixels"], "additionalProperties": False, "properties": {
               "pixels": {"type": "array", "maxItems": 2000,
                          "items": {"type": "array", "maxItems": 2, "items": {"type": "number"}}},
               "attributes": {"type": "object"}}}}}, ["layer", "screen", "shapes"], preview=_additions)
def digitize_features(call, layer, screen, shapes):
    found = vector(layer)
    if (call.client, screen) not in call.gateway.screens:
        raise Refused("This picture is no longer known. Take a new one with map_screenshot or map_render.")
    to_ground, crs, zoom = call.gateway.screens[call.client, screen]
    transform, new = QgsCoordinateTransform(crs, found.crs(), QgsProject.instance()), []
    for shape in shapes:
        if any(len(p) != 2 for p in shape["pixels"]):
            raise Refused("Every pixel position is [column, row].")
        points = [transform.transform(to_ground.toMapCoordinatesF(c / zoom, r / zoom)) for c, r in shape["pixels"]]
        kind, need = found.geometryType(), {Qgis.GeometryType.Point: 1, Qgis.GeometryType.Line: 2}.get(
            found.geometryType(), 3)
        if len(points) < need or (kind == Qgis.GeometryType.Point and len(points) > 1):
            raise Refused(f"A shape for this layer needs {need if need > 1 else 'exactly 1'} positions.")
        geometry = (QgsGeometry.fromPointXY(QgsPointXY(points[0])) if need == 1 else
                    QgsGeometry.fromPolylineXY(points) if need == 2 else QgsGeometry.fromPolygonXY([points]))
        new.append(QgsVectorLayerUtils.createFeature(found, _geometry(found, geometry.asWkt()),
                                                     _values(found, shape.get("attributes", {}))))
    return _add(call, found, new)


@tool("update_attributes", "edit", "change attribute values",
      "Set attribute values of features chosen by id or by expression. The same values go to all of them.",
      {"layer": LAYER, "ids": IDS, "where": WHERE, "values": {"type": "object", "description": "{field: value}"}},
      ["layer", "values"], preview=_impact)
def update_attributes(call, layer, values, ids=None, where=""):
    found, new = vector(layer), _values(vector(layer), values)
    ids = _targets(found, ids, where)

    def work():
        for fid in ids:
            if not found.changeAttributeValues(fid, new):
                raise Refused(f"Feature {fid} could not be changed.")
        return {"changed": len(ids)}
    return _edit(call, found, f"change {', '.join(values)} of {len(ids)} features", work)


def _targets(layer, ids, where):
    if (ids is None) == (not where):
        raise Refused("Choose the features either by ids or by an expression (where).")
    if where:
        ids = [f.id() for f in layer.getFeatures(matching(layer, where))]
    else:
        known = {f.id() for f in layer.getFeatures(QgsFeatureRequest().setFilterFids(ids).setFlags(
            Qgis.FeatureRequestFlag.NoGeometry))}
        if set(ids) - known:
            raise Refused(f"There is no feature with id {sorted(set(ids) - known)[0]}.")
    if not ids:
        raise Refused("No feature matches.")
    if len(ids) > MAX_EDITS:
        raise Refused(f"{len(ids)} features match; at most {MAX_EDITS} can be changed at once.")
    return ids


@tool("edit_geometry", "edit", "change the shape of a feature", "Replace the geometry of one feature.",
      {"layer": LAYER, "id": {"type": "integer"}, "geometry": GEOMETRY, "crs": CRS}, ["layer", "id", "geometry"],
      preview=_impact)
def edit_geometry(call, layer, id, geometry, crs=""):  # noqa: A002
    found = vector(layer)
    _targets(found, [id], "")
    new = _geometry(found, geometry, crs)

    def work():
        if not found.changeGeometry(id, new):
            raise Refused(f"Feature {id} could not be changed.")
        return {"changed": 1}
    return _edit(call, found, "change a geometry", work)


@tool("delete_features", "delete", "delete features",
      "Delete features chosen by id or by expression. Switched off unless the user allows it in the settings.",
      {"layer": LAYER, "ids": IDS, "where": WHERE}, ["layer"], preview=_impact)
def delete_features(call, layer, ids=None, where=""):
    found = vector(layer)
    ids = _targets(found, ids, where)

    def work():
        if not found.deleteFeatures(ids):
            raise Refused("The features could not be deleted.")
        return {"deleted": len(ids)}
    return _edit(call, found, f"delete {len(ids)} features", work)
