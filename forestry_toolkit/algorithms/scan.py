"""Scanned plans and maps: tracing the lines, pixel to ground, and boundaries from bearings and distances."""
from collections import Counter
from pathlib import Path

import numpy as np
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY,
                       QgsProcessingParameterCrs, QgsProcessingParameterPoint, QgsRectangle)
from qgis.PyQt.QtGui import QTransform

from ..core.raster import Raster
from ..core.report import Report
from ..core.scan.calibrate import KINDS, apply, calibrate, warp
from ..core.scan.traverse import azimuth, traverse
from ..core.scan.vectorize import vectorize
from . import base
from .base import (LINE, POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, measurer, metric_crs, number, text)
from .styles import categories, single


def pixel_grid(raster):
    """Geotransform of a raster. QGIS draws an image without one with its rows downwards from y = 0."""
    return raster.ds.GetGeoTransform(can_return_null=True) or (0.0, 1.0, 0.0, 0.0, 0.0, -1.0)


class ScanVectorize(ForestryAlgorithm):
    NAME = "scanvectorize"
    TITLE = "Trace the lines of a scanned plan or map"
    GROUP = "quality"
    ICON = "/algorithms/mAlgorithmPolygonToLine.svg"
    TAGS = "scan,digitize,vectorize,trace,plan,map,parcel,cadastre,cogo,pdf,digitasi,pindaian,vektorisasi,peta,persil"
    HELP = ("Turns a scanned line drawing, such as a parcel map or a site plan, into lines and closed areas. Areas "
            "that share a border use the same line, so there are no gaps or overlaps between them.\n\n"
            "Method: ink is separated from the paper by its contrast to the paper around it, thinned to a line (Guo "
            "and Hall 1989) and traced. Straight edges are then fitted to the grey values across each stroke, which "
            "places them more precisely than one pixel. Breaks and dashes are closed, open corners are joined, and "
            "text, ticks and dirt are removed. All limits follow the line width measured on the sheet; the log shows "
            "the values that were used, so you can change them.\n\n"
            "The result needs a check by eye. The issue points show open ends, lines that nearly meet and lines "
            "without clear ink below them. The report gives the distance between the lines and the middle of the "
            "strokes. That is the error of tracing only, not of the paper, the drawing or the position on the "
            "ground.\n\n"
            "Limits: text that touches a line is taken for a part of it, circles that mark a corner merge when they "
            "overlap, and curves become short straight edges. Photos and shaded maps are not suitable.\n\n"
            "The image does not need coordinates: give it some later with 'Give a scan coordinates', or do that "
            "first. A PDF page can be used as a raster layer; GDAL draws it at 150 dpi. For finer drawings, load the "
            "page with the option DPI = 300 and save it as GeoTIFF first.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Scanned plan or map")
        self.add_number("GAP", "Close breaks up to (pixels)", None, 0, optional=True,
                        help="Empty uses 6 times the line width, enough for normal dashed lines.")
        self.add_number("DEAD_END", "Remove loose ends up to (pixels)", None, 0, optional=True,
                        help="Empty uses 8 times the line width. This removes ticks and hatching.")
        self.add_number("MARK", "Remove separate pieces with less line than (pixels)", None, 0, optional=True,
                        help="Empty uses 30 times the line width. This removes text, symbols and dirt.")
        self.add_number("STRAIGHT", "Make edges parallel and perpendicular, largest shift (pixels)", 0.0, 0, 100,
                        help="0 keeps the measured directions. 1 to 3 suits buildings. Leave it off for land boundaries.")
        self.add_number("SMALLEST", "Smallest area (square pixels)", None, 0, optional=True, advanced=True,
                        help="Smaller loops, such as a circle around a corner, become one point. Empty uses 25 times the "
                             "square of the line width.")
        self.add_number("THRESHOLD", "Ink threshold (0-255, darker than the paper)", None, 1, 254, optional=True,
                        advanced=True, help="Lower it when faint lines are missed, raise it when the paper itself is "
                                            "traced. Empty finds a value from the sheet.")
        self.add_band("BAND", "Band", "INPUT", None, optional=True, advanced=True,
                      help="Empty uses the brightness of all colours. One band can hide a colour: red lines nearly vanish "
                           "in the red band.")
        self.add_sink("LINES", "Traced lines", LINE)
        self.add_sink("POLYGONS", "Traced areas", POLYGON)
        self.add_sink("ISSUES", "Places to check", POINT)
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def compute(self, parameters, context, feedback):
        raster = Raster(self.raster_path(parameters, "INPUT", context))
        band = self.optional_number(parameters, "BAND", context)
        result = vectorize(raster, None if band is None else int(band), *(
            self.optional_number(parameters, n, context) for n in ("THRESHOLD", "GAP", "DEAD_END", "MARK", "SMALLEST")),
            self.parameterAsDouble(parameters, "STRAIGHT", context), feedback)
        grid, crs = pixel_grid(raster), QgsCoordinateReferenceSystem.fromWkt(raster.wkt)
        # One transformation for all outputs, so points that are equal in pixels stay equal on the map.
        to_map = QTransform(grid[1], grid[4], grid[2], grid[5], grid[0], grid[3])
        measure, known = measurer(crs, context), crs.isValid()

        def size(value, digits=2):
            return None if value is None or value != value else round(float(value), digits)

        lines, lines_id = self.sink(parameters, "LINES", context, [
            ("line_id", int), ("width_px", float), ("offset_px", float), ("inked_pct", float)]
            + [("length_m", float)] * known, Qgis.WkbType.LineString, crs)
        for i, (points, width, offset, inked) in enumerate(result["lines"], 1):
            line = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in points.tolist()])
            line.transform(to_map)
            add_feature(lines, line, [i, size(width), size(offset, 3), size(100 * inked, 1)]
                        + [size(measure.measureLength(line))] * known)
        areas, areas_id = self.sink(parameters, "POLYGONS", context, [
            ("area_id", int), ("area_m2" if known else "area_px", float)], Qgis.WkbType.Polygon, crs)
        for i, (pixels, wkb) in enumerate(result["faces"], 1):
            shape = QgsGeometry()
            shape.fromWkb(wkb)
            shape.transform(to_map)
            add_feature(areas, shape, [i, size(measure.measureArea(shape) if known else pixels)])
        issues, issues_id = self.sink(parameters, "ISSUES", context, [
            ("type", str), ("line_id", int), ("other_id", int), ("dist_px", float)], Qgis.WkbType.Point, crs)
        for kind, x, y, line, other, distance in result["issues"]:
            point = QgsGeometry.fromPointXY(QgsPointXY(x, y))
            point.transform(to_map)
            add_feature(issues, point, [kind, line + 1, None if other is None else other + 1, size(distance)])

        used, counts = result["settings"], Counter(i[0] for i in result["issues"])
        settings = [("Line width (pixels)", used["width"]), ("Breaks closed up to (pixels)", used["gap"]),
                    ("Loose ends removed up to (pixels)", used["dead_end"]),
                    ("Separate pieces removed below (pixels of line)", used["mark"]),
                    ("Smallest area (square pixels)", used["smallest"])]
        found = [("Lines", len(result["lines"])), ("Areas", len(result["faces"])),
                 ("Open ends", counts["open end"]), ("Lines that nearly meet", counts["near miss"]),
                 ("Lines without clear ink", counts["off the ink"])]
        if result["lines"]:
            for name, value in settings:
                feedback.pushInfo(f"{name}: {value:,.1f}")
            for name, value in found:
                feedback.pushInfo(f"{name}: {value:,}")
        else:
            feedback.pushWarning("No lines were found. Check that the drawing is darker than the paper, or lower the ink "
                                 "threshold and the length of pieces that are removed.")
        quality = result["quality"]
        if quality:
            feedback.pushInfo(f"Distance from the middle of the strokes: mean {quality['mean_offset']:.2f} pixels, 95 % "
                              f"within {quality['p95_offset']:.2f} pixels")
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        if path:
            report = Report("Traced drawing", Path(raster.path).name)
            report.facts([("Image (pixels)", f"{raster.width:,} x {raster.height:,}"), *found])
            if quality:
                report.heading("How well the lines follow the drawing")
                report.facts([("Mean distance from the middle of the stroke (pixels)", quality["mean_offset"]),
                              ("95 % of the places within (pixels)", quality["p95_offset"]),
                              ("Length with ink below it (%)", 100 * quality["inked"])]
                             + [("One pixel on the ground (m)", (raster.px_m * raster.py_m) ** 0.5)] * known, 3)
                report.text("This is the error of tracing. Errors of the drawing, the paper and the coordinates of the "
                            "image are not included. Dashed lines have ink below about two thirds of their length.",
                            note=True)
            report.heading("Settings that were used")
            report.facts(settings, 1)
            report.save(path, "Forestry Toolkit for QGIS")
        self.style(context, lines_id, lambda layer: single(layer, "#e53935", 1.6))
        self.style(context, areas_id, lambda layer: single(layer, "#1e88e5"))
        self.style(context, issues_id, lambda layer: categories(layer, "type", {
            "open end": "#1e88e5", "near miss": "#e53935", "off the ink": "#fb8c00"}))
        return {"LINES": lines_id, "POLYGONS": areas_id, "ISSUES": issues_id, **({"REPORT": path} if path else {}),
                "LINE_COUNT": len(result["lines"]), "AREA_COUNT": len(result["faces"]),
                "ISSUE_COUNT": len(result["issues"]), "MEAN_OFFSET_PX": quality.get("mean_offset")}


class ScanCalibrate(ForestryAlgorithm):
    NAME = "scancalibrate"
    TITLE = "Give a scan coordinates (control points)"
    GROUP = "quality"
    ICON = "/georeferencer/mActionAddGCPPoint.svg"
    TAGS = "georeference,georeferencer,control points,gcp,rms,residual,scan,titik kontrol,koordinat,georeferensi"
    HELP = ("Places a scanned map on the ground with control points, tells you how good the fit is and which point is "
            "probably wrong. Use it when the points are already in a table, for many sheets in batch mode or in a "
            "model; the Georeferencer of QGIS is the tool for clicking points on the image.\n\n"
            "Give the ground coordinates in two fields. The position on the image comes from two fields with the "
            "pixel column and row, counted from the top left corner, or from points that you drew on the image in "
            "QGIS while it had no coordinates.\n\n"
            "Transformations, fitted by least squares: similarity (shift, turn, one scale) needs 2 points, affine "
            "(also different stretch in two directions) 3, projective (also the perspective of a photo) 4. With only "
            "that many points the fit is always perfect and says nothing: use at least three more, spread over the "
            "sheet.\n\n"
            "The field 'without_m' is the error at a point when the others alone define the fit. It is a better "
            "measure of accuracy than the residual. A point is marked as suspect when chance does not explain its "
            "error (F-test, p below 0.01 divided by the number of points). Ground coordinates in degrees are fitted "
            "in the UTM zone.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Scanned map")
        self.add_source("POINTS", "Control points", TABLE)
        self.add_field("X", "Ground X or longitude field", "POINTS")
        self.add_field("Y", "Ground Y or latitude field", "POINTS")
        self._add(QgsProcessingParameterCrs("CRS", base.tr("CRS of the ground coordinates"), "ProjectCrs"), "", False)
        self.add_field("COLUMN", "Pixel column field", "POINTS", optional=True,
                       help="Empty takes the position of each point on the image.")
        self.add_field("ROW", "Pixel row field", "POINTS", optional=True)
        self.add_enum("KIND", "Transformation", ["Similarity", "Affine", "Projective"], 1)
        self.add_raster_out("OUTPUT", "Scan with coordinates")
        self.add_sink("RESIDUALS", "Control points with errors", POINT)

    def compute(self, parameters, context, feedback):
        raster = Raster(self.raster_path(parameters, "INPUT", context))
        source = self.source(parameters, "POINTS", context)
        given = self.parameterAsCrs(parameters, "CRS", context)
        x_field, y_field, column, row = (self.parameterAsString(parameters, n, context)
                                         for n in ("X", "Y", "COLUMN", "ROW"))
        if bool(column) != bool(row):
            raise ValueError("Choose both the pixel column and the pixel row field, or neither.")
        grid = pixel_grid(raster)
        ids, pixel, ground, skipped = [], [], [], []
        for f in source.getFeatures():
            place = [number(f[x_field]), number(f[y_field])]
            if column:
                spot = [number(f[column]), number(f[row])]
            else:
                p = f.geometry().centroid().asPoint() if f.hasGeometry() else None
                spot = [None] if p is None else [(p.x() - grid[0]) / grid[1], (p.y() - grid[3]) / grid[5]]
            if None in place + spot:
                skipped.append(str(f.id()))
                continue
            ids.append(f.id())
            pixel.append(spot)
            ground.append(place)
        if skipped:
            feedback.pushWarning(f"Points without a number in every field were left out: {', '.join(skipped[:20])}")
        if not ids:
            raise ValueError("No control point has both a position on the image and ground coordinates.")
        pixel, ground = np.array(pixel, float), np.array(ground, float)
        if column and (pixel[:, 1] <= 0).all():  # the Georeferencer of QGIS saves rows as negative numbers
            pixel[:, 1] *= -1
        if ((pixel < -1) | (pixel > [raster.width + 1, raster.height + 1])).any(1).mean() > 0.5:
            raise ValueError("Most control points lie outside the image. Pixel columns and rows count from its top left "
                             "corner; points on the image must be drawn before it has coordinates.")
        crs = metric_crs(given, QgsRectangle(*ground.min(0).tolist(), *ground.max(0).tolist()), context)
        if crs != given:
            change = QgsCoordinateTransform(given, crs, context.transformContext())
            ground = np.array([change.transform(QgsPointXY(*p)) for p in ground.tolist()])
        kind = list(KINDS)[self.parameterAsEnum(parameters, "KIND", context)]
        fit = calibrate(kind, pixel, ground)

        sink, dest = self.sink(parameters, "RESIDUALS", context, [
            ("point", int), ("column", float), ("row", float), ("dx_m", float), ("dy_m", float), ("error_m", float),
            ("without_m", float), ("suspect", bool)], Qgis.WkbType.Point, crs)
        errors = np.hypot(*fit["residuals"].T)
        without = np.full(len(ids), np.nan) if fit["without"] is None else fit["without"]
        for i, name in enumerate(ids):
            add_feature(sink, QgsGeometry.fromPointXY(QgsPointXY(*ground[i].tolist())), [
                name, *pixel[i].round(2), *fit["residuals"][i].round(3), errors[i].round(3),
                number(without[i].round(3)), bool(fit["suspect"][i])])
        middle = np.array([raster.width, raster.height]) / 2
        centre, right, down = apply(fit["matrix"], [middle, middle + [1, 0], middle + [0, 1]])
        across, along = np.hypot(*(right - centre)), np.hypot(*(down - centre))
        feedback.pushInfo(f"{kind.capitalize()} transformation with {len(ids)} points")
        feedback.pushInfo(f"Pixel size: {across:.4g} m across, {along:.4g} m down. Turned by "
                          f"{np.degrees(np.arctan2(right[1] - centre[1], right[0] - centre[0])):.2f}°")
        feedback.pushInfo(f"RMS error of the points: {fit['rms']:.3f} m ({fit['rms'] / (across * along) ** 0.5:.2f} pixels)")
        honest = float(np.nanmean(without ** 2) ** 0.5) if np.isfinite(without).any() else None
        if honest is None:
            feedback.pushWarning("There are not enough points to judge the accuracy. Add at least one more.")
        else:
            feedback.pushInfo(f"RMS error of points that were not used for the fit: {honest:.3f} m")
        for i in np.flatnonzero(fit["suspect"]):
            feedback.pushWarning(f"Point {ids[i]} is probably wrong: it is {without[i]:.2f} m away from where the others "
                                 "put it. Check its coordinates and its position on the image.")
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        warp(raster, fit["matrix"], crs.toWkt(), out, feedback)
        self.style(context, dest, lambda layer: categories(layer, "suspect", {False: "#2e7d32", True: "#e53935"},
                                                           {False: "fits", True: "probably wrong"}))
        return {"OUTPUT": out, "RESIDUALS": dest, "RMS_M": float(fit["rms"]), "WITHOUT_RMS_M": honest,
                "SUSPECT_COUNT": int(fit["suspect"].sum())}


class TraversePolygon(ForestryAlgorithm):
    NAME = "traversepolygon"
    TITLE = "Boundary from bearings and distances"
    GROUP = "quality"
    ICON = "/mActionAddPolygon.svg"
    TAGS = "cogo,traverse,bearing,azimuth,distance,deed,parcel,bowditch,compass,survey,azimut,jarak,poligon,batas,ukur"
    HELP = ("Draws a parcel, a block or a trail from a table with one row per leg: the bearing and the distance to "
            "the next corner. Shows how well the traverse closes and can spread the closure error over the legs.\n\n"
            "Bearings: azimuths from north, clockwise, as 125.504 or 125 30 15 (degrees, minutes, seconds), or "
            "quadrant bearings such as N 45 30 00 E or S 88-16-11 E. The Indonesian letters U, S, T and B work "
            "too.\n\n"
            "Closure error: the distance between the end of the last leg and the start. The ratio 1 : n compares it "
            "with the length of all legs. If it is larger than your instruments allow, look for a wrong quadrant or a "
            "mistyped leg before you adjust anything.\n\n"
            "Adjustment: the compass rule (Bowditch 1808) shifts every corner in proportion to the length walked so "
            "far. It hides small errors evenly and does not correct a mistake.\n\n"
            "Distances are drawn on the map plane as given. In UTM that differs from the ground by up to 0.1 %. The "
            "area is the area on the map plane, as in a deed.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Table with one row per leg", TABLE)
        self.add_field("BEARING", "Bearing field", "INPUT")
        self.add_field("DISTANCE", "Distance field", "INPUT")
        self.add_field("ORDER", "Order field", "INPUT", optional=True, help="Empty uses the order of the table.")
        self._add(QgsProcessingParameterPoint("START", base.tr("Start point")), "", False)
        self._add(QgsProcessingParameterCrs("CRS", base.tr("CRS of the result"), "ProjectCrs"),
                  "A CRS in degrees is replaced by the UTM zone of the start point.", False)
        self.add_bool("CLOSED", "The last leg returns to the start", True)
        self.add_bool("ADJUST", "Spread the closure error over the legs (compass rule)", False)
        self.add_number("ROTATION", "Correction added to every bearing (degrees)", 0.0, -360, 360, advanced=True,
                        help="For compass bearings the magnetic declination, east positive.")
        self.add_number("UNIT", "Metres per unit of distance", 1.0, 0.000001, advanced=True,
                        help="0.3048 for feet, 20.1168 for chains.")
        self.add_sink("OUTPUT", "Boundary", POLYGON, optional=True)
        self.add_sink("LEGS", "Legs", LINE)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        bearing, distance, order = (self.parameterAsString(parameters, n, context) for n in ("BEARING", "DISTANCE", "ORDER"))
        closed, adjust = (self.parameterAsBool(parameters, n, context) for n in ("CLOSED", "ADJUST"))
        turn, unit = (self.parameterAsDouble(parameters, n, context) for n in ("ROTATION", "UNIT"))
        wanted = self.parameterAsCrs(parameters, "CRS", context)
        start = self.parameterAsPoint(parameters, "START", context, wanted)
        crs = metric_crs(wanted, QgsRectangle(start, start), context)
        start = QgsCoordinateTransform(wanted, crs, context.transformContext()).transform(start)
        rows = list(source.getFeatures())
        if order:
            if any(number(f[order]) is None for f in rows):
                raise ValueError(f"The order field '{order}' must hold a number in every row.")
            rows.sort(key=lambda f: number(f[order]))
        if len(rows) < (3 if closed else 1):
            raise ValueError("A closed boundary needs at least 3 legs." if closed else "The table has no legs.")
        azimuths, lengths = [], []
        for i, f in enumerate(rows, 1):
            length = number(f[distance])
            if length is None or length <= 0:
                raise ValueError(f"Leg {i}: the distance '{text(f[distance])}' is not a number above 0.")
            try:
                azimuths.append((azimuth(text(f[bearing])) + turn) % 360)
            except ValueError as e:
                raise ValueError(f"Leg {i}: {e}") from e
            lengths.append(length * unit)
        path, closure = traverse(azimuths, lengths, closed, adjust)
        corners = [QgsPointXY(start.x() + x, start.y() + y) for x, y in path.tolist()]

        legs, legs_id = self.sink(parameters, "LEGS", context, [
            ("leg", int), ("bearing", str), ("azimuth", float), ("dist_m", float), ("adj_az", float), ("adj_dist", float)],
            Qgis.WkbType.LineString, crs)
        for i, (f, a, b) in enumerate(zip(rows, corners, corners[1:])):
            add_feature(legs, QgsGeometry.fromPolylineXY([a, b]), [
                i + 1, text(f[bearing]), round(azimuths[i], 5), round(lengths[i], 3), round(a.azimuth(b) % 360, 5),
                round(a.distance(b), 3)])
        self.style(context, legs_id, lambda layer: single(layer, "#1e88e5", 1.6))
        feedback.pushInfo(f"Legs: {len(rows)}, together {closure['length']:,.3f} m")
        result = {"LEGS": legs_id, "LENGTH_M": closure["length"]}
        if not closed:
            return result
        ratio = closure["ratio"]
        feedback.pushInfo("The traverse closes exactly." if ratio is None else
                          f"Closure error: {closure['error']:.3f} m, 1 : {ratio:,.0f}, direction {closure['direction']:.1f}°"
                          + (". Spread over the legs." if adjust else ""))
        # Without adjustment the end of the last leg is a corner of its own, unless it is the start.
        exact = adjust or closure["error"] < 0.001
        shape = QgsGeometry.fromPolygonXY([(corners[:-1] if exact else corners) + corners[:1]])
        if not shape.isGeosValid():
            feedback.pushWarning("The boundary crosses itself. Check the order of the legs and the quadrants of the "
                                 "bearings.")
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("area_m2", float), ("perim_m", float), ("error_m", float), ("ratio", float)], Qgis.WkbType.Polygon, crs)
        area = shape.area()  # on the map plane, because the legs were drawn there as they were given
        add_feature(sink, shape, [round(area, 3), round(shape.length(), 3), round(closure["error"], 4),
                                  None if ratio is None else round(ratio, 1)])
        feedback.pushInfo(f"Area: {area:,.2f} m² ({area / 10000:.4f} ha)")
        self.style(context, dest, lambda layer: single(layer, "#2e7d32"))
        return {"OUTPUT": dest, **result, "AREA_M2": area, "ERROR_M": closure["error"], "RATIO": ratio}


ALGORITHMS = [ScanVectorize, ScanCalibrate, TraversePolygon]
