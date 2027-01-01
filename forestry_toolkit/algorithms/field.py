"""Field data tools: coordinates printed on photos, coordinate fields, GPX exchange and a database for field apps."""
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDefaultValue,
                       QgsEditorWidgetSetup, QgsGeometry, QgsPointXY, QgsProcessingContext, QgsProcessingParameterCrs,
                       QgsProcessingUtils, QgsSettings, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import Qt

from ..core import missions, photos
from ..core.common import step
from ..core.coords import format_dms, utm_epsg
from . import base
from .base import ANY_GEOMETRY, POINT, TABLE, ForestryAlgorithm, add_feature, features, make_fields, measurer, text
from .styles import categories, decimals, single


def _crs(source):
    """CRS of a source. A layer without one would give wrong positions without a word."""
    if not source.sourceCrs().isValid():
        raise ValueError("The layer has no coordinate reference system. Set it first (right-click the layer > Layer "
                         "CRS), otherwise the positions would be wrong.")
    return source.sourceCrs()


def _photo_form(layer):
    """The photo in the form, set as in the QGIS tool for geotagged photos, and under the mouse as a map tip."""
    layer.setEditorWidgetSetup(layer.fields().indexFromName("photo"), QgsEditorWidgetSetup("ExternalResource", {
        "DocumentViewer": 1, "FileWidget": True, "FullUrl": True, "UseLink": True}))
    layer.setMapTipTemplate('<img src="file:///[% "photo" %]" width="400"><br>[% "text" %]')


def ocr_style(layer):
    categories(layer, "check", {False: "#00c853", True: "#ff6d00"}, {False: "read well", True: "compare with the photo"})
    _photo_form(layer)


class PhotoOcr(ForestryAlgorithm):
    NAME = "photoocr"
    TITLE = "Read coordinates printed on photos"
    GROUP = "field"
    ICON = "/mActionTextAnnotation.svg"
    LOCKED = ("TESSERACT",)  # it is started as a program, so only a person may choose it
    TAGS = "photo,ocr,tesseract,gps map camera,timestamp,whatsapp,watermark,foto,koordinat,stempel"
    HELP = ("Makes points from photos that have their coordinates printed on the picture, as GPS Map Camera and similar "
            "apps do. Use it for photos that lost their GPS data, for example because they were sent by WhatsApp. For "
            "photos that still have it, the QGIS tool 'Import geotagged photos' is exact and much faster.\n\n"
            "It needs Tesseract, a free program that reads text in images. Everything stays on this computer. Decimal "
            "degrees, degrees with minutes and seconds, UTM with a zone, and the letters N, S, E, W, LU, LS, BT and BB "
            "are understood.\n\n"
            "Every photo is read twice. When both readings differ, or the text leaves a doubt, the field 'check' is true "
            "and 'reason' says why: compare those points with the photo, which the form shows. Photos without a result "
            "go to a second table. In a test with 120 synthetic photos, 41 of 42 with the text on a dark panel were read "
            "right, but only 33 of 78 with text straight on the picture. The 3 wrong readings were all marked.\n\n"
            "A minus sign that was not read moves a point across the equator and cannot be seen in the text. Points more "
            "than 50 km from the middle of the others are therefore marked as well.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_file("FOLDER", "Folder with photos", folder=True)
        self.add_bool("RECURSIVE", "Also look in subfolders", True)
        self._add(QgsProcessingParameterCrs("CRS", base.tr("Coordinate system of eastings and northings"), None, True),
                  "Only for photos that show metres without a UTM zone.", advanced=True)
        self.add_file("TESSERACT", "Tesseract program", optional=True, advanced=True,
                      help="Empty looks in the usual folders and on PATH.")
        self.add_sink("OUTPUT", "Photo positions", POINT)
        self.add_sink("FAILED", "Photos without coordinates", TABLE, optional=True)

    def compute(self, parameters, context, feedback):
        files = photos.find(self.parameterAsFile(parameters, "FOLDER", context),
                            self.parameterAsBool(parameters, "RECURSIVE", context))
        if not files:
            raise ValueError("There are no photos (JPEG, PNG, TIFF or WebP) in this folder.")
        tesseract = photos.find_tesseract(self.parameterAsFile(parameters, "TESSERACT", context)
                                          or QgsSettings().value("forestry_toolkit/tesseract", ""))
        photos.read_text(np.full((40, 200), 255), tesseract)  # says at once when Tesseract itself does not work
        metres = self.parameterAsCrs(parameters, "CRS", context)
        metres = metres.toWkt() if metres.isValid() else ""

        found, failed = [], []
        pool = ThreadPoolExecutor(os.cpu_count())
        try:
            for i, reading in enumerate(pool.map(lambda file: photos.read_position(file, tesseract, metres), files)):
                step(feedback, i, len(files))
                (failed if reading["lat"] is None else found).append((files[i], reading))
        finally:
            pool.shutdown(cancel_futures=True)

        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        measure = measurer(wgs84, context)
        middle = QgsPointXY(*np.median([(r["lon"], r["lat"]) for _, r in found], axis=0)) if len(found) > 2 else None
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("photo", str), ("text", str), ("confidence", float), ("check", bool), ("reason", str)],
            Qgis.WkbType.Point, wgs84)
        doubtful = 0
        for file, reading in found:
            place, reasons = QgsPointXY(reading["lon"], reading["lat"]), [reading["doubt"]] if reading["doubt"] else []
            if middle and measure.measureLine(middle, place) > 50000:
                reasons.append("far from the other photos")
            doubtful += bool(reasons)
            add_feature(sink, QgsGeometry.fromPointXY(place), [
                file, reading["text"], round(reading["sure"], 1), bool(reasons), "; ".join(reasons)])
        feedback.pushInfo(f"Photos: {len(files)}   positions: {len(found)}")
        if doubtful:
            feedback.pushWarning(f"{doubtful} points need a look: compare them with the photo (field 'check').")
        if failed:
            feedback.pushWarning(f"{len(failed)} photos have no position.")
        self.style(context, dest, ocr_style)
        result = {"OUTPUT": dest, "COUNT": len(found), "CHECK_COUNT": doubtful, "FAILED_COUNT": len(failed)}
        if parameters.get("FAILED"):
            table, result["FAILED"] = self.sink(parameters, "FAILED", context, [
                ("photo", str), ("reason", str), ("text", str)], Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem())
            for file, reading in failed:
                add_feature(table, None, [file, reading["doubt"], reading["text"]])
            self.style(context, result["FAILED"], _photo_form)
        return result


class CoordinateFields(ForestryAlgorithm):
    NAME = "coordinatefields"
    TITLE = "Add coordinate fields"
    GROUP = "field"
    ICON = "/algorithms/mAlgorithmAddGeometryAttributes.svg"
    TAGS = "utm,zone,dms,latitude,longitude,easting,northing,epsg,lintang,bujur,koordinat"
    HELP = ("Adds the position of every feature to a copy of the layer: longitude and latitude in decimal degrees and in "
            "degrees, minutes and seconds, the UTM zone with its EPSG code, and easting and northing in metres. All of "
            "them are WGS 84, whatever the coordinate system of the layer is.\n\n"
            "Lines and polygons get the position of their centroid, which can lie outside a curved shape. The letter of "
            "the zone is N for north or S for south of the equator, as in the names of the coordinate systems. North of "
            "84° and south of 80° there is no UTM, so those fields stay empty.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Layer", ANY_GEOMETRY)
        self.add_sink("OUTPUT", "Layer with coordinates", ANY_GEOMETRY)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        to_wgs84, to_utm = QgsCoordinateTransform(_crs(source), wgs84, context.transformContext()), {}
        fields = QgsProcessingUtils.combineFields(source.fields(), make_fields([
            ("lon", float), ("lat", float), ("lon_dms", str), ("lat_dms", str), ("utm_zone", str), ("epsg", int),
            ("easting", float), ("northing", float)]))
        sink, dest = self.sink(parameters, "OUTPUT", context, fields, source.wkbType(), source.sourceCrs())
        empty = outside = 0
        for i, feature in enumerate(source.getFeatures()):
            step(feedback, i, source.featureCount())
            geometry, degrees, utm = None, [None] * 4, [None] * 4
            if feature.hasGeometry() and not feature.geometry().isEmpty():
                geometry = feature.geometry()
                place = to_wgs84.transform(geometry.centroid().asPoint())
                lon, lat = place.x(), place.y()
                degrees = [round(lon, 8), round(lat, 8), format_dms(lon, "lon"), format_dms(lat, "lat")]
                try:
                    epsg = utm_epsg(lon, lat)
                    if epsg not in to_utm:
                        to_utm[epsg] = QgsCoordinateTransform(wgs84, QgsCoordinateReferenceSystem(f"EPSG:{epsg}"),
                                                              context.transformContext())
                    there = to_utm[epsg].transform(place)
                    utm = [f"{epsg % 100}{'N' if lat >= 0 else 'S'}", epsg, round(there.x(), 3), round(there.y(), 3)]
                except ValueError:
                    outside += 1
            else:
                empty += 1
            add_feature(sink, geometry, feature.attributes() + degrees + utm)
        if empty:
            feedback.pushWarning(f"{empty} features have no geometry, their new fields are empty.")
        if outside:
            feedback.pushWarning(f"{outside} features lie outside the UTM zones, their UTM fields are empty.")
        return {"OUTPUT": dest}


def _label(value):
    """Text for the small screen of a receiver: 12.0 as 12 and dates as 2026-03-04."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value.toString(Qt.DateFormat.ISODate) if hasattr(value, "toString") else text(value)


class ImportGpx(ForestryAlgorithm):
    NAME = "importgpx"
    TITLE = "Import and check GPX tracks"
    GROUP = "field"
    ICON = "/mIconGps.svg"
    TAGS = "gps,gpx,track,patrol,survey,import,jejak,jalur,patroli,survei"
    HELP = ("Reads recorded tracks from a GPX file. Each segment becomes a separate 2D line in WGS 84. "
            "The length and longest step between fixes are horizontal distances in metres on the WGS 84 ellipsoid. "
            "Pauses between segments add no distance.\n\n"
            "Review lines marked 'check' for repeated positions or steps above your limit. The original fixes stay "
            "in the line. Segments with fewer than two distinct positions are skipped. Routes, waypoints, heights "
            "and times are omitted. Tracks crossing the antimeridian must be split there first.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_file("INPUT", "GPX file", extension="gpx")
        self.add_number("MAX_STEP", "Flag steps longer than (m)", None, 0.01, optional=True,
                        help="Leave empty to check for repeated positions only.")
        self.add_sink("OUTPUT", "Recorded track segments", base.LINE)

    def compute(self, parameters, context, feedback):
        path = self.parameterAsFile(parameters, "INPUT", context)
        limit = self.optional_number(parameters, "MAX_STEP", context)
        if not os.path.isfile(path):
            raise ValueError("Choose a local GPX file.")
        try:
            data = gdal.OpenEx(path, gdal.OF_VECTOR, allowed_drivers=["GPX"])
        except RuntimeError as error:
            raise ValueError("Cannot read this GPX file.") from error
        tracks = data.GetLayerByName("tracks") if data else None
        if tracks is None:
            raise ValueError("Cannot read this GPX file. Check the file and the GDAL GPX driver.")
        crs = QgsCoordinateReferenceSystem("EPSG:4326")
        measure = measurer(crs, context)
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("track", int), ("segment", int), ("name", str), ("fixes", int), ("length_m", float),
            ("max_step_m", float), ("repeats", int), ("check", bool)], Qgis.WkbType.LineString, crs)
        self.style(context, dest, lambda layer: decimals(layer, ("length_m", "max_step_m")))
        count = flagged = skipped = 0
        # Asking the GPX driver to count every feature first would parse the whole file twice.
        total = tracks.GetFeatureCount(0)
        for i, track in enumerate(tracks):
            step(feedback, i if total > 0 else 0, total)
            geometry = track.GetGeometryRef()
            if geometry is None:
                skipped += 1
                continue
            for j in range(geometry.GetGeometryCount()):
                part = geometry.GetGeometryRef(j)
                points, repeats, longest, length = [], 0, 0.0, 0.0
                for k in range(part.GetPointCount()):
                    if k and k % 1024 == 0:
                        step(feedback, i if total > 0 else 0, total)
                    lon, lat = part.GetPoint_2D(k)
                    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                        raise ValueError(f"Track {i + 1}, segment {j + 1} has an invalid WGS 84 position.")
                    position = QgsPointXY(lon, lat)
                    if points:
                        if abs(lon - points[-1].x()) > 180:
                            raise ValueError(f"Split track {i + 1} at the antimeridian before importing it.")
                        distance = measure.measureLine(points[-1], position)
                        repeats += distance == 0
                        longest = max(longest, distance)
                        length += distance
                    points.append(position)
                if length == 0:
                    skipped += 1
                    continue
                review = repeats > 0 or (limit is not None and longest > limit)
                add_feature(sink, QgsGeometry.fromPolylineXY(points), [
                    i + 1, j + 1, track.GetField("name") or "", len(points), length, longest, repeats, review])
                count += 1
                flagged += review
        if not count:
            raise ValueError("No recorded track segments with two distinct positions. Check for routes or waypoints.")
        if skipped:
            feedback.pushWarning(f"Skipped {skipped} segments without two distinct positions.")
        feedback.pushInfo(f"Track segments: {count}   check: {flagged}")
        feedback.setProgress(100)
        return {"OUTPUT": dest}


class ExportGpx(ForestryAlgorithm):
    NAME = "exportgpx"
    TITLE = "Export to GPX for GPS receivers"
    GROUP = "field"
    ICON = "/mIconGps.svg"
    TAGS = "gpx,garmin,gps,waypoint,track,route,receiver,ekspor,titik,jalur,rute"
    HELP = ("Writes a layer to a GPX file for GPS receivers and phone apps. Points become waypoints; lines and the "
            "outlines of polygons, holes included, become tracks or routes. The positions are always turned into WGS 84, "
            "which GPX asks for, and heights are kept when the layer has them.\n\n"
            "Receivers only show a track, while they guide you along a route from point to point. Older receivers cut "
            "long lines: Garmin states 10 000 points per track for the eTrex and 250 points per route for the GPSMAP 66. "
            "A limit splits longer lines into parts that share their end point, so nothing is lost.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Layer", ANY_GEOMETRY)
        self.add_field("NAME", "Name", "INPUT", optional=True, help="Empty numbers the features.")
        self.add_field("DESCRIPTION", "Description", "INPUT", optional=True)
        self.add_enum("LINES", "Write lines and outlines as", ["Tracks", "Routes"])
        self.add_number("LIMIT", "Most points in one track or route", None, 2, 1000000, integer=True, optional=True,
                        help="Empty writes every line in one piece.", advanced=True)
        self.add_file_out("OUTPUT", "GPX file", "GPX (*.gpx)")

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        _crs(source)
        name, about = (self.parameterAsString(parameters, key, context) for key in ("NAME", "DESCRIPTION"))
        points = QgsWkbTypes.geometryType(source.wkbType()) == Qgis.GeometryType.Point
        kind = "wpt" if points else ("trk", "rte")[self.parameterAsEnum(parameters, "LINES", context)]
        limit = None if points else self.optional_number(parameters, "LIMIT", context)
        items, split = [], 0
        for i, feature in enumerate(features(source, QgsCoordinateReferenceSystem("EPSG:4326"), context)):
            step(feedback, i, source.featureCount())
            if not feature.hasGeometry():
                continue
            title = name and _label(feature[name]) or str(i + 1)
            shape = Qgis.WkbType.Point if points else Qgis.WkbType.LineString
            if feature.geometry().constGet().is3D():
                shape = QgsWkbTypes.addZ(shape)
            for part in feature.geometry().coerceToType(shape):  # polygons become their rings
                line = [(p.x(), p.y(), p.z()) if p.is3D() and p.z() == p.z() else (p.x(), p.y())
                        for p in part.vertices()]
                pieces = [line]
                if limit and len(line) > limit:
                    split, size = split + 1, int(limit)
                    pieces = [line[k:k + size] for k in range(0, len(line) - 1, size - 1)]
                for k, piece in enumerate(pieces):
                    items.append((title if len(pieces) == 1 else f"{title} ({k + 1}/{len(pieces)})",
                                  _label(feature[about]) if about else "", piece))
        if not items:
            raise ValueError("The layer has no features with a geometry, so there is nothing to export.")
        path = self.parameterAsFileOutput(parameters, "OUTPUT", context)
        missions.gpx(path, items, kind)
        feedback.pushInfo({"wpt": "Waypoints", "trk": "Tracks", "rte": "Routes"}[kind] + f": {len(items)}")
        if split:
            feedback.pushWarning(f"{split} lines were split because they have more than {int(limit)} points.")
        longest, most = max(len(piece) for *_, piece in items), {"trk": 10000, "rte": 250}.get(kind)
        if most and longest > most:
            feedback.pushWarning(f"The longest line has {longest} points. Some GPS receivers cut it after {most}: enter "
                                 "a limit under Advanced.")
        return {"OUTPUT": path, "COUNT": len(items)}


# Lists of the forms: stored value and label. The values stay English, so that every report can rely on them.
CHOICES = {
    "shape": {"circle": "Circle", "square": "Square", "rectangle": "Rectangle"},
    "cover": {"forest": "Natural forest", "plantation": "Plantation", "agroforest": "Agroforest", "shrub": "Shrub",
              "grass": "Grassland", "crops": "Cropland", "bare": "Bare land", "built": "Built-up", "water": "Water"},
    "status": {"alive": "Alive", "dead": "Standing dead", "fallen": "Fallen", "stump": "Stump",
               "missing": "Not found"},
    "health": {"good": "Healthy", "damaged": "Damaged", "sick": "Pests or disease", "dying": "Dying"},
    "kind": {"wildlife": "Wildlife or its signs", "logging": "Tree cutting", "clearing": "Land clearing",
             "fire": "Fire or burn scar", "sick": "Pests or disease", "erosion": "Erosion or landslide",
             "marker": "Boundary marker", "other": "Other"},
    "purpose": {"patrol": "Patrol", "boundary": "Boundary", "trail": "Trail", "road": "Road", "river": "River",
                "other": "Other"},
}
# Kinds of fields: type in the file, form widget, its settings, default value. Only widgets that the documentation of
# QField and of Mergin Maps both list, and photo paths relative to the project, which both ask for.
KINDS = {
    "text": (ogr.OFTString, "TextEdit", {}, None),
    "notes": (ogr.OFTString, "TextEdit", {"IsMultiline": True}, None),
    "photo": (ogr.OFTString, "ExternalResource", {"DocumentViewer": 1, "FileWidget": True, "FileWidgetButton": True,
                                                  "RelativeStorage": 1, "StorageMode": 0}, None),
    "time": (ogr.OFTDateTime, "DateTime", {"display_format": "yyyy-MM-dd HH:mm", "field_format": "yyyy-MM-dd HH:mm:ss",
                                           "calendar_popup": True, "allow_null": True}, QgsDefaultValue("now()")),
    "uuid": (ogr.OFTString, "Hidden", {}, QgsDefaultValue("uuid()")),
    "accuracy": (ogr.OFTReal, "TextEdit", {}, QgsDefaultValue("round(@position_horizontal_accuracy, 1)")),
    "length": (ogr.OFTReal, "TextEdit", {}, QgsDefaultValue("round($length, 1)", True)),
}
_ALWAYS = (("notes", "Notes", "notes"), ("observer", "Observer", "text"), ("time", "Time", "time"),
           ("uuid", "ID", "uuid"))
_POINT = (("photo", "Photo", "photo"), ("accuracy_m", "GPS accuracy (m)", "accuracy"), *_ALWAYS)
# Geometry, colour and fields (name, label, kind). A kind is a key of CHOICES or KINDS, or (highest value, decimals).
# The names are the ones that the inventory tools suggest.
LAYERS = {
    "plots": (ogr.wkbPoint, "#2962ff", (
        ("plot", "Plot", "text"), ("stratum", "Stratum", "text"), ("shape", "Plot shape", "shape"),
        ("area_m2", "Plot area (m²)", (100000, 1)), ("slope_deg", "Slope (degrees)", (90, 0)),
        ("cover", "Land cover", "cover"), *_POINT)),
    "trees": (ogr.wkbPoint, "#00c853", (
        ("plot", "Plot", "text"), ("tree_no", "Tree number", (1000000, 0)), ("species", "Species", "species"),
        ("dbh_cm", "DBH (cm)", (500, 1)), ("height_m", "Height (m)", (120, 1)), ("status", "Status", "status"),
        ("health", "Health", "health"), *_POINT)),
    "observations": (ogr.wkbPoint, "#ff6d00", (("kind", "Type", "kind"), *_POINT)),
    "tracks": (ogr.wkbLineString, "#d500f9", (
        ("purpose", "Purpose", "purpose"), ("length_m", "Length (m)", "length"), *_ALWAYS)),
}


def _kind(kind, choices):
    """Entry of KINDS for a field. A species field without a list is plain text."""
    if kind in choices:
        return ogr.OFTString, "ValueMap", {"map": [{base.tr(v): k} for k, v in choices[kind].items()]}, None
    if isinstance(kind, tuple):
        highest, decimals = kind
        return ogr.OFTReal if decimals else ogr.OFTInteger, "Range", {
            "Min": 0, "Max": highest, "Step": 10.0 ** -decimals, "Precision": decimals, "AllowNull": True,
            "Style": "SpinBox"}, None
    return KINDS.get(kind, KINDS["text"])


class FieldDatabase(ForestryAlgorithm):
    NAME = "fielddatabase"
    TITLE = "Create a field database"
    GROUP = "field"
    ICON = "/mActionNewGeoPackageLayer.svg"
    TAGS = "geopackage,gpkg,qfield,mergin maps,form,survey,mobile,phone,basis data,lapangan,formulir,survei"
    HELP = ("Makes a GeoPackage with layers for plots, trees, observations and tracks, ready for work with QField or "
            "Mergin Maps. The forms have lists to choose from, limits for numbers and a photo field; the time, the GPS "
            "accuracy and an ID fill themselves. The field names are the ones the inventory tools of this plugin "
            "suggest.\n\n"
            "1. Run this tool. The four layers open with their forms.\n"
            "2. Save the project in the folder of the database, because photos are stored relative to the project.\n"
            "3. Send it to the phone with the QFieldSync or the Mergin Maps plugin.\n\n"
            "QField can record a track into the layer 'tracks' when tracking is switched on for it. Mergin Maps records "
            "tracks into a layer of its own. The forms only use widgets that the documentation of both apps lists; they "
            "were not tried on a phone. An existing file is never overwritten.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_text("SPECIES", "Species to choose from, one on each line", optional=True, multiline=True,
                      help="Empty leaves a text field for the species.")
        self._add(QgsProcessingParameterCrs("CRS", base.tr("Coordinate system"), "EPSG:4326"),
                  "WGS 84 is a safe choice, GPS receivers use it too.", advanced=True)
        self.add_file_out("OUTPUT", "Field database", "GeoPackage (*.gpkg)")

    def compute(self, parameters, context, feedback):
        path = self.parameterAsFileOutput(parameters, "OUTPUT", context)
        if os.path.exists(path):
            raise ValueError(f"{path} exists already. Choose a new file name, so that no field data is lost.")
        species = [s.strip() for s in self.parameterAsString(parameters, "SPECIES", context).splitlines() if s.strip()]
        choices = {**CHOICES, "species": dict(zip(species, species))} if species else CHOICES
        self._create(path, self.parameterAsCrs(parameters, "CRS", context), choices)

        for name, (_, color, columns) in LAYERS.items():
            uri = f"{path}|layername={name}"
            layer = QgsVectorLayer(uri, name, "ogr")
            layer.setEditorWidgetSetup(layer.fields().indexFromName("fid"), QgsEditorWidgetSetup("Hidden", {}))
            for column, label, kind in columns:
                index, (_, widget, settings, default) = layer.fields().indexFromName(column), _kind(kind, choices)
                layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup(widget, settings))
                layer.setFieldAlias(index, base.tr(label))
                if default:
                    layer.setDefaultValueDefinition(index, default)
            single(layer, color)
            # shortcut: deprecated in QGIS 4.0, use saveStyleToDatabaseV2 when QGIS 3.40 is no longer supported
            problem = layer.saveStyleToDatabase(name, "Forestry Toolkit for QGIS", True, "")
            if problem:
                raise ValueError(f"The form of the layer {name} could not be saved: {problem}")
            context.addLayerToLoadOnCompletion(uri, QgsProcessingContext.LayerDetails(name, context.project()))
            self.style(context, uri, lambda loaded: loaded.loadDefaultStyle())
        feedback.pushInfo("Layers: " + ", ".join(LAYERS))
        return {"OUTPUT": path}

    @staticmethod
    def _create(path, crs, choices):
        """The empty layers. The lists go in as GeoPackage field domains too, for programs that do not read QGIS styles."""
        srs = osr.SpatialReference()
        srs.ImportFromWkt(crs.toWkt())
        database = gdal.GetDriverByName("GPKG").Create(path, 0, 0, 0, gdal.GDT_Unknown)
        if database is None:
            raise ValueError(f"Could not write {path}: {gdal.GetLastErrorMsg()}")
        for name, options in choices.items():
            database.AddFieldDomain(ogr.CreateCodedFieldDomain(
                name, "", ogr.OFTString, ogr.OFSTNone, {value: base.tr(label) for value, label in options.items()}))
        for name, (shape, _, columns) in LAYERS.items():
            table = database.CreateLayer(name, srs, shape)
            for column, label, kind in columns:
                definition = ogr.FieldDefn(column, _kind(kind, choices)[0])
                definition.SetAlternativeName(base.tr(label))
                if kind in choices:
                    definition.SetDomainName(kind)
                table.CreateField(definition)


ALGORITHMS = [PhotoOcr, CoordinateFields, ImportGpx, ExportGpx, FieldDatabase]
