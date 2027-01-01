"""Workflow tools: deliver many layers at once, document a project with its processing steps, ready-made styles."""
import hashlib
import json
import platform
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.core import (NULL, Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsClassificationQuantile,
                       QgsCoordinateReferenceSystem, QgsExpression, QgsFeature, QgsFeatureSink, QgsFields,
                       QgsGradientColorRamp, QgsGraduatedSymbolRenderer, QgsPalLayerSettings, QgsProcessingAlgorithm,
                       QgsProcessingOutputNumber, QgsProcessingOutputString, QgsProcessingParameterCrs,
                       QgsProcessingParameterExpression, QgsProcessingParameterFolderDestination,
                       QgsProcessingParameterMapLayer, QgsProcessingParameterMultipleLayers, QgsProcessingUtils,
                       QgsProperty, QgsRendererCategory, QgsSingleSymbolRenderer, QgsSymbolLayer,
                       QgsTextBufferSettings, QgsTextFormat, QgsVectorFileWriter, QgsVectorLayerSimpleLabeling,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QDateTime
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtXml import QDomDocument

from ..core.common import Cancelled, step
from ..core.report import Report
from ..i18n import tr
from ..paths import version
from .base import ForestryAlgorithm, features
from .styles import ramp, single, symbol

WGS84 = "EPSG:4326"
VECTORS = (  # title, GDAL driver, file type, layer options
    ("GeoPackage", "GPKG", "gpkg", []),
    ("GeoJSON", "GeoJSON", "geojson", ["RFC7946=YES"]),
    ("KML (Google Earth)", "KML", "kml", []),
    ("Shapefile", "ESRI Shapefile", "shp", ["ENCODING=UTF-8"]),
    ("FlatGeobuf", "FlatGeobuf", "fgb", []),
    ("CSV table", "CSV", "csv", ["CREATE_CSVT=YES"]),
)


def software():
    """Versions that decide whether a result can be reproduced."""
    import scipy
    return {"Forestry Toolkit": version(), "QGIS": Qgis.version(), "GDAL": gdal.__version__,
            "GEOS": Qgis.geosVersion(), "Python": platform.python_version(), "NumPy": np.__version__,
            "SciPy": scipy.__version__, "System": platform.platform()}


def sha256(path, feedback):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            if feedback.isCanceled():
                raise Cancelled()
            digest.update(block)
    return digest.hexdigest()


def _now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ExportLayers(ForestryAlgorithm):
    NAME = "exportlayers"
    TITLE = "Export many layers at once"
    GROUP = "automation"
    ICON = "/mActionSharingExport.svg"
    TAGS = "batch,save,convert,deliver,geopackage,geojson,kml,shapefile,cog,geotiff,ekspor,simpan"
    HELP = ("Saves every chosen layer as its own file in one folder, vector and raster layers together.\n\n"
            "Next to the files it writes a list (layers.json) with the source, coordinate system, size and checksum of "
            "each file, so the receiver can check that nothing was lost.\n\n"
            "Existing files are never replaced: a number is added to the name. Web maps and other layers without a file "
            "are skipped and named in the messages.\n\n"
            "To put all vector layers into one GeoPackage, use 'Package layers' of QGIS.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self._add(QgsProcessingParameterMultipleLayers("LAYERS", tr("Layers"), Qgis.ProcessingSourceType.MapLayer),
                  "", False)
        self.add_enum("VECTOR", "Format of vector layers", [v[0] for v in VECTORS],
                      help="Shapefile cuts field names to 10 characters. CSV writes coordinates only for points.")
        self.add_enum("RASTER", "Format of rasters", ["Cloud Optimized GeoTIFF (COG)", "GeoTIFF"],
                      help="A COG is a GeoTIFF with overviews, made for the web. Both are compressed without loss.")
        self._add(QgsProcessingParameterCrs("CRS", tr("Coordinate system of the files"), None, True),
                  "Empty keeps the system of each layer. GeoJSON and KML are always written in WGS 84.", False)
        self.add_bool("STYLES", "Save the style of each layer as a .qml file", True, advanced=True)
        self.addParameter(QgsProcessingParameterFolderDestination("FOLDER", tr("Folder for the files")))
        self.addOutput(QgsProcessingOutputNumber("COUNT", tr("Number of files")))

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802
        """On the main thread: take everything that belongs to the layers of the project."""
        self.jobs = []
        for layer in self.parameterAsLayerList(parameters, "LAYERS", context):
            job = {"name": layer.name(), "crs": layer.crs(), "from": layer.publicSource()}
            if layer.type() == Qgis.LayerType.Vector:
                job["vector"] = QgsProcessingUtils.variantToSource(layer, context)
            elif layer.type() == Qgis.LayerType.Raster and layer.providerType() == "gdal":
                job["raster"] = layer.source()
                job["classes"] = layer.renderer() is not None and layer.renderer().type() == "paletted"
            document = QDomDocument()
            layer.exportNamedStyle(document)
            job["style"] = document.toString(1)
            self.jobs.append(job)
        return True

    def compute(self, parameters, context, feedback):
        folder = Path(self.parameterAsString(parameters, "FOLDER", context))
        folder.mkdir(parents=True, exist_ok=True)
        _, driver, suffix, options = VECTORS[self.parameterAsEnum(parameters, "VECTOR", context)]
        cog = self.parameterAsEnum(parameters, "RASTER", context) == 0
        wanted, files = self.parameterAsCrs(parameters, "CRS", context), []
        for i, job in enumerate(self.jobs):
            step(feedback, i, len(self.jobs))
            crs = wanted if wanted.isValid() else job["crs"]
            if "vector" in job:
                path = free_path(folder, job["name"], suffix)
                if driver in ("GeoJSON", "KML"):
                    crs = QgsCoordinateReferenceSystem(WGS84)
                size = {"features": write_vector(job["vector"], path, driver, options, crs, context, feedback)}
            elif "raster" in job:
                path = free_path(folder, job["name"], "tif")
                size = write_raster(job["raster"], path, cog, crs if crs != job["crs"] else None, job["classes"], feedback)
            else:
                feedback.pushWarning(f"'{job['name']}' has no file of its own and was skipped.")
                continue
            if self.parameterAsBool(parameters, "STYLES", context):
                path.with_suffix(".qml").write_text(job["style"], encoding="utf-8")
            files.append({"layer": job["name"], "file": path.name, "source": job["from"],
                          "crs": crs.authid() or crs.toWkt(), **size, "sha256": sha256(path, feedback)})
            feedback.pushInfo(f"{path.name}: {', '.join(f'{v} {k}' for k, v in size.items())}")
        free_path(folder, "layers", "json").write_text(json.dumps(
            {"exported": _now(), "software": software(), "files": files}, indent=1, ensure_ascii=False), encoding="utf-8")
        return {"FOLDER": str(folder), "COUNT": len(files)}


def free_path(folder, name, suffix):
    """A path in folder that does not exist yet, with a name that every file system accepts."""
    stem = re.sub(r"[^\w.()-]+", "_", name).strip("._")[:80] or "layer"
    if stem.upper() in ("CON", "PRN", "AUX", "NUL") or re.fullmatch(r"(?i)(COM|LPT)\d", stem):  # names of Windows
        stem += "_"
    for i in range(1, 10_000):
        path = folder / (f"{stem}.{suffix}" if i == 1 else f"{stem}_{i}.{suffix}")
        if not path.exists():
            return path
    raise ValueError(f"The folder is full of files called {stem}. Choose an empty folder.")


def write_vector(source, path, driver, options, crs, context, feedback):
    """Returns the number of features."""
    kind, fields = source.wkbType(), QgsFields()
    if driver == "CSV" and QgsWkbTypes.geometryType(kind) == Qgis.GeometryType.Point:
        options = [*options, "GEOMETRY=AS_XY"]
    keep = [i for i, f in enumerate(source.fields()) if driver != "GPKG" or f.name().lower() != "fid"]
    for i in keep:  # a GeoPackage makes its own fid, and refuses values that are there twice
        fields.append(source.fields()[i])
    if driver == "ESRI Shapefile" and any(len(f.name()) > 10 for f in fields):
        feedback.pushWarning(f"{path.name}: a Shapefile keeps only 10 characters of each field name.")
    save = QgsVectorFileWriter.SaveVectorOptions()
    save.driverName, save.layerName, save.fileEncoding, save.layerOptions = driver, path.stem, "UTF-8", options
    writer = QgsVectorFileWriter.create(str(path), fields, kind, crs, context.transformContext(), save)
    count = 0
    if writer.hasError() == QgsVectorFileWriter.WriterError.NoError:
        for feature in features(source, crs, context):
            if feedback.isCanceled():
                raise Cancelled()
            values, copy = feature.attributes(), QgsFeature(fields)
            copy.setGeometry(feature.geometry())
            copy.setAttributes([values[i] for i in keep])
            if not writer.addFeature(copy, QgsFeatureSink.Flag.FastInsert):
                break
            count += 1
    failed, reason = writer.hasError() != QgsVectorFileWriter.WriterError.NoError, writer.errorMessage()
    del writer  # closes the file
    if failed:
        raise ValueError(f"{path.name} could not be written completely: {reason}")
    return count


def write_raster(source, path, cog, crs, classes, feedback):
    """Returns the size. crs: only when it changes; classes: numbers are codes, so never mix neighbours."""
    creation = ["COMPRESS=DEFLATE", "BIGTIFF=IF_SAFER", "NUM_THREADS=ALL_CPUS"]
    creation += ["PREDICTOR=YES", f"OVERVIEW_RESAMPLING={'NEAREST' if classes else 'AVERAGE'}"] if cog else ["TILED=YES"]
    common = {"format": "COG" if cog else "GTiff", "creationOptions": creation,
              "callback": lambda *_: 0 if feedback.isCanceled() else 1}
    gdal.ErrorReset()
    try:
        done = gdal.Translate(str(path), source, **common) if crs is None else gdal.Warp(
            str(path), source, dstSRS=crs.toWkt(), resampleAlg="near" if classes else "bilinear", multithread=True,
            **common)
        size = done and {"columns": done.RasterXSize, "rows": done.RasterYSize, "bands": done.RasterCount}
        del done
    except RuntimeError:  # another plugin may have switched GDAL to exceptions
        size = None
    if feedback.isCanceled():
        path.unlink(missing_ok=True)
        raise Cancelled()
    if not size:
        raise ValueError(f"{path.name} could not be written: {gdal.GetLastErrorMsg()}")
    return size


class ProjectReport(ForestryAlgorithm):
    NAME = "projectreport"
    TITLE = "Report of the project and its processing steps"
    GROUP = "automation"
    ICON = "/mIconReport.svg"
    TAGS = "documentation,metadata,provenance,reproducible,history,log,parameters,laporan,riwayat"
    HELP = ("Writes down what a result is based on: the layers of the open project with their sources and coordinate "
            "systems, problems such as missing coordinate systems, the processing steps of the last days with all "
            "parameters and results, and the versions of the software.\n\n"
            "The JSON file holds the complete parameters. To repeat a step, copy its 'parameters' and choose Advanced > "
            "Paste Settings in the window of the tool.\n\n"
            "The steps come from the processing history of this QGIS profile, so they can include work for other "
            "projects. The report names files and folders of your computer: read it before you pass it on.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_text("AUTHOR", "Author", optional=True)
        self.add_text("NOTES", "Purpose and remarks", optional=True, multiline=True)
        self.add_number("DAYS", "Processing steps of the last (days)", 7, 0, 3650, integer=True, help="0 leaves them out.")
        self.add_bool("CHECKSUMS", "Add checksums of the files", False, advanced=True,
                      help="Shows later whether a source file was changed. Reading big rasters takes time.")
        self.add_file_out("OUTPUT", "Report", "HTML (*.html)")
        self.add_file_out("JSON", "Report as data", "JSON (*.json)", optional=True)

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802
        """On the main thread, because the project and the history belong to it."""
        project = context.project()
        if project is None:
            raise ValueError("There is no project to describe.")
        days = self.parameterAsInt(parameters, "DAYS", context)
        self.facts = {
            "title": project.title() or Path(project.fileName()).stem or "Untitled project",
            "file": project.fileName(), "crs": _crs(project.crs()), "ellipsoid": project.ellipsoid(),
            "layers": [_layer_facts(node) for node in project.layerTreeRoot().findLayers() if node.layer()],
            "steps": _steps(days) if days else []}
        return True

    def compute(self, parameters, context, feedback):
        facts = {**self.facts, "author": self.parameterAsString(parameters, "AUTHOR", context).strip(),
                 "notes": self.parameterAsString(parameters, "NOTES", context).strip(), "created": _now(),
                 "software": software()}
        layers, steps = facts["layers"], facts["steps"]
        if self.parameterAsBool(parameters, "CHECKSUMS", context):
            for i, layer in enumerate(layers):
                step(feedback, i, len(layers))
                path = Path(layer["source"].split("|")[0])
                if layer["source"] and path.is_file():
                    layer["sha256"] = sha256(path, feedback)
        report = Report(facts["title"], facts["file"] or "Not saved yet")
        report.facts([(k, v) for k, v in (("Author", facts["author"]), ("Coordinate system", facts["crs"]),
                                          ("Ellipsoid for measuring", facts["ellipsoid"])) if v])
        for line in facts["notes"].splitlines():
            report.text(line)
        report.heading(f"Layers ({len(layers)})")
        report.table(["Layer", "Type", "Content", "Coordinate system", "Source"],
                     [[x["name"], x["type"], x["content"], x["crs"], x["source"]] for x in layers])
        if any("sha256" in x for x in layers):
            report.table(["Layer", "SHA-256 of the file"], [[x["name"], x["sha256"]] for x in layers if "sha256" in x])
        problems = [f"{x['name']}: {p}" for x in layers for p in x["problems"]]
        if problems:
            report.heading("Check these")
            for problem in problems:
                report.text(problem, note=True)
        if steps:
            report.heading(f"Processing steps ({len(steps)})")
            report.table(["Time", "Tool", "State", "Parameters", "Results"],
                         [[s["time"][:16].replace("T", " "), f"{s['title']} ({s['algorithm_id']})", s["state"],
                           _short(s["parameters"].get("inputs", {})), _short(s["results"])] for s in steps])
        report.heading("Software")
        report.facts(facts["software"].items())
        path = self.parameterAsFileOutput(parameters, "OUTPUT", context)
        report.save(path, f"Forestry Toolkit {version()}")
        out = {"OUTPUT": path}
        data = self.parameterAsFileOutput(parameters, "JSON", context)
        if data:
            Path(data).write_text(json.dumps(facts, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
            out["JSON"] = data
        feedback.pushInfo(f"{len(layers)} layers, {len(steps)} processing steps, {len(problems)} problems")
        return out


def _crs(crs):
    return f"{crs.authid()} {crs.description()}".strip() if crs.isValid() else ""


def _layer_facts(node):
    layer, problems = node.layer(), []
    facts = {"name": layer.name(), "type": "Other", "content": "", "crs": _crs(layer.crs()),
             "source": layer.publicSource(), "problems": problems}
    if not layer.isValid():
        problems.append("The source cannot be opened. Repair the path or remove the layer.")
    elif layer.type() == Qgis.LayerType.Vector:
        facts["type"] = QgsWkbTypes.displayString(layer.wkbType()) if layer.isSpatial() else "Table"
        facts["content"] = f"{layer.featureCount():,} features"
        facts["fields"] = [{"name": f.name(), "type": f.typeName()} for f in layer.fields()]
        if layer.subsetString():
            facts["filter"] = layer.subsetString()
            problems.append(f"Only a part is shown and used, because of the filter: {layer.subsetString()}")
        if layer.providerType() == "memory":
            problems.append("Temporary layer: it is lost when QGIS closes. Save it to a file.")
    elif layer.type() == Qgis.LayerType.Raster:
        facts["type"] = "Raster" if layer.providerType() == "gdal" else f"Web map ({layer.providerType()})"
        if layer.providerType() == "gdal":
            facts["content"] = (f"{layer.width():,} x {layer.height():,} pixels of "
                                f"{layer.rasterUnitsPerPixelX():g}, {layer.bandCount()} bands")
    if layer.isValid() and layer.isSpatial() and not layer.crs().isValid():
        problems.append("No coordinate system. Distances, areas and overlays with other layers are wrong until you set it.")
    return facts


def _steps(days):
    """Entries of the processing history, oldest first."""
    if QgsApplication.instance().platform() == "qgis_process":  # no window system, so no history either
        return []
    from qgis.gui import QgsGui
    registry, steps = QgsApplication.processingRegistry(), []
    since = QDateTime.currentDateTime().addDays(-days)
    for entry in QgsGui.historyProviderRegistry().queryEntries(since, QDateTime(), "processing"):
        run = entry.entry
        if not run.get("algorithm_id"):  # entries of old QGIS versions hold only a command
            continue
        algorithm = registry.algorithmById(run["algorithm_id"])
        results = run.get("results") or {}
        steps.append({
            "time": entry.timestamp.toString("yyyy-MM-ddTHH:mm:ss"), "algorithm_id": run["algorithm_id"],
            "title": algorithm.displayName() if algorithm else run["algorithm_id"],
            "state": "done" if results else "failed or stopped", "parameters": run.get("parameters") or {},
            "results": results, "client": run.get("client", ""),
            "log": " ".join(re.sub(r"<[^>]+>", " ", run.get("log") or "").split())[:5000]})
    return sorted(steps, key=lambda s: s["time"])


def _short(values):
    text = "; ".join(f"{k} = {v}" for k, v in values.items() if v not in (None, "", "TEMPORARY_OUTPUT"))
    return text if len(text) <= 400 else text[:399] + "…"


PALETTE = ("#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02", "#a6761d", "#1f78b4", "#b2182b", "#6a3d9a",
           "#00a6a6", "#666666")
INDEX = ((-0.2, "#8c510a"), (0.0, "#d8b365"), (0.2, "#f6e8c3"), (0.4, "#a6d96a"), (0.6, "#4dac26"), (0.8, "#1b7837"),
         (1.0, "#00441b"))
HEIGHT = ("#f7fcf5", "#c7e9c0", "#74c476", "#238b45", "#00441b")
CHANGE = ("#b2182b", "#f4a582", "#f7f7f7", "#92c5de", "#2166ac")


def _field_name(layer, text):
    """The dialog gives a quoted field name, scripts and saved models a plain one."""
    if text in ("", "NULL") or not isinstance(layer, QgsVectorLayer):
        return ""
    parsed = QgsExpression(text)
    return next(iter(parsed.referencedColumns())) if layer.fields().lookupField(text) < 0 and parsed.isField() else text


class LayerStyle(ForestryAlgorithm):
    NAME = "layerstyle"
    TITLE = "Forestry style for a layer"
    GROUP = "automation"
    ICON = "/propertyicons/symbology.svg"
    TAGS = "symbology,colour,color,legend,preset,theme,ndvi,canopy height,crown,simbol,warna,gaya"
    HELP = ("Gives a layer of the project a ready-made style. It changes only how the layer looks, never its data.\n\n"
            "Points, lines and polygons: one colour; circles with the true size of the crown (needs a field with the "
            "radius in metres, such as crown_r_m); one colour for each value of a field; or five classes of a number "
            "field with equal numbers of features.\n\n"
            "Rasters: vegetation index with fixed colours from -0.2 to 1, so that maps of different dates can be "
            "compared; canopy height from 0 to the highest values; and change with white at zero, red for losses and "
            "blue for gains.\n\n"
            "Save your own style with right-click > Export > Save as QGIS Layer Style File.")
    STYLES = ("One colour", "Circles with the true crown size", "One colour for each value", "Five classes of a number",
              "Vegetation index", "Canopy height", "Change (loss and gain)")

    def initAlgorithm(self, config=None):  # noqa: N802
        self._add(QgsProcessingParameterMapLayer("LAYER", tr("Layer")), "", False)
        self.add_enum("STYLE", "Style", self.STYLES)
        # Not a field parameter: QGIS's field widget crashes the whole program when LAYER is a raster.
        for name, label in (("FIELD", "Field (crown radius in metres, value or number)"),
                            ("LABEL", "Label the features with this field")):
            self._add(QgsProcessingParameterExpression(name, tr(label), None, "LAYER", True), "", False)
        self.add_text("COLOR", "Colour for the style with one colour", "#ffd600", advanced=True)
        self.addOutput(QgsProcessingOutputString("LAYER", tr("Styled layer ID")))

    def flags(self):
        # The layer belongs to the project, so the work must be done on the main thread.
        return super().flags() | QgsProcessingAlgorithm.Flag.FlagNoThreading

    def compute(self, parameters, context, feedback):
        layer = self.parameterAsLayer(parameters, "LAYER", context)
        if layer is None or not layer.isValid():
            raise ValueError("Choose a valid project layer.")
        style = self.parameterAsEnum(parameters, "STYLE", context)
        field, label = (_field_name(layer, self.parameterAsString(parameters, n, context)) for n in ("FIELD", "LABEL"))
        if style >= 4:
            if layer.type() != Qgis.LayerType.Raster or layer.providerType() != "gdal":
                raise ValueError(f"The style '{self.STYLES[style]}' is for rasters. Choose a raster or another style.")
            self._raster(layer, style)
        else:
            if layer.type() != Qgis.LayerType.Vector or not layer.isSpatial():
                raise ValueError(f"The style '{self.STYLES[style]}' is for points, lines and polygons. Choose such a layer "
                                 "or another style.")
            for name in (field, label):
                if name and layer.fields().lookupField(name) < 0:
                    raise ValueError(f"The layer has no field named '{name}'.")
            self._vector(layer, style, field, self.parameterAsString(parameters, "COLOR", context))
            if label:
                _label(layer, label)
        layer.triggerRepaint()
        layer.emitStyleChanged()
        return {"LAYER": layer.id()}

    def _vector(self, layer, style, field, color):
        if style == 0:
            if not QColor(color).isValid():
                raise ValueError(f"'{color}' is not a colour. Write it like #ffd600.")
            single(layer, color)
            return
        if not field:
            raise ValueError(f"The style '{self.STYLES[style]}' needs a field.")
        index = layer.fields().lookupField(field)
        if style in (1, 3) and not layer.fields()[index].isNumeric():
            raise ValueError(f"'{field}' does not hold numbers.")
        if style == 1:
            if layer.geometryType() != Qgis.GeometryType.Point:
                raise ValueError("Circles with the true crown size need a point layer.")
            circle = symbol(layer, "#00c853")
            fill = QColor("#00c853")
            fill.setAlpha(50)
            part = circle.symbolLayer(0)
            part.setColor(fill)
            part.setStrokeColor(QColor("#00c853"))
            part.setStrokeWidth(0.4)
            part.setSizeUnit(Qgis.RenderUnit.MetersInMapUnits)
            part.setDataDefinedProperty(QgsSymbolLayer.Property.PropertySize, QgsProperty.fromExpression(f'2 * "{field}"'))
            layer.setRenderer(QgsSingleSymbolRenderer(circle))
        elif style == 2:
            values = sorted((v for v in layer.uniqueValues(index, 41) if v != NULL), key=str)
            if len(values) > 40:
                raise ValueError(f"'{field}' has more than 40 different values. Choose the style with five classes, or "
                                 "another field.")
            layer.setRenderer(QgsCategorizedSymbolRenderer(field, [
                QgsRendererCategory(v, symbol(layer, PALETTE[i % len(PALETTE)]), str(v)) for i, v in enumerate(values)]))
        else:
            renderer = QgsGraduatedSymbolRenderer(field)
            renderer.setSourceSymbol(symbol(layer, "#238b45"))
            renderer.setSourceColorRamp(QgsGradientColorRamp(QColor("#c7e9c0"), QColor("#00441b")))
            renderer.setClassificationMethod(QgsClassificationQuantile())
            renderer.updateClasses(layer, 5)
            layer.setRenderer(renderer)

    def _raster(self, layer, style):
        if style == 4:
            ramp(layer, INDEX)
            return
        low, high = layer.dataProvider().cumulativeCut(1, 0.02, 0.98)  # so that a few wrong pixels change nothing
        top = max(high, 1e-6) if style == 5 else max(abs(low), abs(high), 1e-6)
        start = 0 if style == 5 else -top
        ramp(layer, [(start + (top - start) * i / 4, c) for i, c in enumerate(HEIGHT if style == 5 else CHANGE)])


def _label(layer, field):
    settings, text, halo = QgsPalLayerSettings(), QgsTextFormat(), QgsTextBufferSettings()
    halo.setEnabled(True)
    halo.setSize(0.8)
    halo.setColor(QColor("#ffffff"))
    text.setSize(8)
    text.setColor(QColor("#202420"))
    text.setBuffer(halo)
    settings.fieldName = field
    settings.setFormat(text)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


ALGORITHMS = [ExportLayers, ProjectReport, LayerStyle]
