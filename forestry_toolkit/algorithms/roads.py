"""Forest roads: extraction from images, accuracy, density, stream crossings, route planning and network check."""
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from qgis.core import (NULL, Qgis, QgsGeometry, QgsLineString, QgsPoint, QgsPointXY,
                       QgsProcessingParameterPoint, QgsProcessingUtils, QgsSpatialIndex)

from ..core import clearing, landscape, roads
from ..core.change import with_nodata
from ..core.common import Span, step
from ..core.raster import Raster, rasterize
from ..core.report import Report
from ..core.skeleton import centre_lines, smooth
from . import base
from .base import (LINE, POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, features, make_fields, measurer,
                   metric_crs, number, text)
from .monitoring import _Monitoring, checked, crs_of, shaded, union_of, valid
from .styles import categories, single

TOUCH_M = 0.01  # lines this close are connected: coordinates in degrees are often stored to about a centimetre


def lines_of(source, crs, context, attributes=None):
    """(feature, single line) of every part of the lines of a source, in crs."""
    return [(f, part) for f in features(source, crs, context, attributes) if f.hasGeometry()
            for part in f.geometry().asGeometryCollection() if part.length() > 0]


def meetings(a, b):
    """The separate points and lines where two geometries meet."""
    return [part for part in a.intersection(b).asGeometryCollection() if not part.isEmpty()]


def index_of(geometries):
    index = QgsSpatialIndex()
    for i, geometry in enumerate(geometries):
        index.addFeature(i, geometry.boundingBox())
    return index


class RoadExtraction(_Monitoring):
    NAME = "roadextraction"
    TITLE = "Extract road lines from an image"
    GROUP = "roads"
    ICON = "/mActionCaptureLine.svg"
    TAGS = "road,trail,centre line,centerline,skeleton,onnx,unet,geoai,jalan,jalan hutan,jalan sarad,ekstraksi jalan"
    HELP = ("Draws the centre lines of unpaved roads in an RGB orthophoto as a first draft for digitising.\n\n"
            "Method: land without green is taken as road surface (excess green index 2G - R - B), thinned to a line "
            "(Guo and Hall 1989) and traced from junction to junction. Short side branches and loose pieces are "
            "dropped, and lines that continue each other are joined. Instead of the image colour you can use your own "
            "ONNX model or a road mask that you already have. For narrow tracks choose thin lines: it looks for lines that "
            "are less green than both sides (Steger 1998), whatever their surroundings.\n\n"
            "Try several greenness limits and measure the result against local reference lines with "
            "'Assess road accuracy'.\n\n"
            "Limits: clearings, yards, river banks and bare fields give lines too, and roads under trees are missed. "
            "A model needs the Python package onnxruntime. No model is included.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Orthophoto (RGB) or road mask")
        self.add_enum("KIND", "Find the road surface with", [
            "Bare land in the image", "Your own ONNX model", "The raster is a ready mask (above 0 is road)",
            "Thin lines less green than their surroundings (narrow tracks)"])
        self.add_number("CONTRAST", "Smallest contrast of a thin line", roads.RIDGE_CONTRAST, 0.1, 255, advanced=True,
                        help="Only for thin lines. Raise it for fewer false lines, lower it to find fainter tracks.")
        self.add_number("EXG", "Greenness limit (ExG, 0-255 scale)", roads.ROAD_EXG, -100, 255,
                        help="Land below it is bare. Raise it when roads are missed, lower it when grass or thin "
                             "forest is taken for road.")
        self.add_number("MINIMUM", "Shortest side road or loose piece (m)", 30.0, 0, 10000)
        self.add_number("WIDTH", "Leave out places wider than (m)", None, 1, 1000, optional=True,
                        help="Yards, quarries and clearings beside a road. Must be larger than the bare strip of the "
                             "road with its shoulders, which can be 50 m wide. Empty keeps everything.")
        self.add_file("MODEL", "Model file (.onnx)", file_filter="ONNX (*.onnx)", optional=True,
                      help="Segmentation model with an input of 1 x 3 x size x size (RGB, 0-1) and an output of 1 x 1 "
                           "x size x size (probability of road).")
        self.add_number("PROBABILITY", "Minimum probability of the model (0-1)", 0.5, 0.01, 0.99, advanced=True)
        self.add_enum("SCORES", "Model output", ["Automatic per tile", "Probabilities", "Logits"], advanced=True,
                      help="Choose the output used in training. Automatic mode can misread logits between 0 and 1.")
        self.add_bool("GPU", "Use the GPU when available", False, advanced=True)
        self.add_number("OPEN", "Drop strips narrower than (m)", roads.ROAD_OPEN_M, 0, 1000, advanced=True)
        self.add_number("CLOSE", "Close gaps narrower than (m)", clearing.CLOSE_M, 0, 1000, advanced=True)
        self.add_number("GSD", "Working pixel size (m)", 1.0, 0, 100, advanced=True,
                        help="Finer rasters are brought to this size. For a model, enter the pixel size of its "
                             "training images.")
        self.add_rgb()
        self.add_sink("OUTPUT", "Road lines", LINE)

    def compute(self, parameters, context, feedback):
        path, kind = self.raster_path(parameters, "INPUT", context), self.parameterAsEnum(parameters, "KIND", context)
        exg, minimum, probability, opening, closing, gsd = (
            self.parameterAsDouble(parameters, name, context)
            for name in ("EXG", "MINIMUM", "PROBABILITY", "OPEN", "CLOSE", "GSD"))
        bands, part = self.rgb(parameters, context), Span(feedback, 0, 70)
        if kind == 0:
            mask, raster = clearing.bare_ground(path, exg, opening, closing, None, gsd, bands, part)
        elif kind == 1:
            file = self.parameterAsFile(parameters, "MODEL", context)
            if not file:
                raise ValueError("Choose the model file (.onnx).")
            from ..core.geoai import RgbModel
            model = RgbModel(file, self.parameterAsBool(parameters, "GPU", context))
            scores = ("auto", "probabilities", "logits")[self.parameterAsEnum(parameters, "SCORES", context)]
            feedback.pushInfo(f"Running on {model.provider}, model input {model.size} px, scores: {scores}")
            mask, raster = roads.model_mask(path, model, probability, gsd, bands, part, scores)
        elif kind == 2:
            mask, _, raster = landscape.read_mask(path, gsd)
        else:
            contrast = self.parameterAsDouble(parameters, "CONTRAST", context)
            mask, raster = roads.ridge_mask(path, contrast, gsd, bands, part)
        mask, width = mask > 0, self.optional_number(parameters, "WIDTH", context)
        if width:
            mask = roads.narrow(mask, width / raster.px_m)
        lines = centre_lines(mask, minimum, (raster.py_m, raster.px_m), Span(feedback, 70, 100))
        crs, cell = crs_of(raster), abs(raster.gt[1])
        bend = max(roads.SMOOTH_M / raster.px_m, 3) * cell
        sink, dest = self.sink(parameters, "OUTPUT", context, [("road_id", int), ("length_m", float)],
                               Qgis.WkbType.LineString, crs)
        measure, total = measurer(crs, context), 0.0
        for n, line in enumerate(lines):
            xy = smooth(np.column_stack(raster.xy(line[:, 1], line[:, 0])), cell, bend)
            shape = QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in xy.tolist()]).simplify(cell / 4)
            length = measure.measureLength(shape)
            total += length
            add_feature(sink, shape, [n + 1, round(length, 2)])
        feedback.pushInfo(f"Road lines: {len(lines)}, {total / 1000:.3f} km. Check them against the image.")
        self.style(context, dest, lambda layer: single(layer, "#ff1744", 2.6))
        return {"OUTPUT": dest, "COUNT": len(lines), "LENGTH_KM": total / 1000}


class RoadAccuracy(ForestryAlgorithm):
    NAME = "roadaccuracy"
    TITLE = "Assess road accuracy"
    GROUP = "roads"
    ICON = "/mActionMeasure.svg"
    TAGS = "accuracy,completeness,correctness,quality,f1,buffer,validation,uji akurasi,akurasi jalan"
    HELP = ("Compares extracted road lines with lines that you digitised or surveyed, and reports how much of the "
            "real road was found (completeness) and how much of the extracted length is road (correctness).\n\n"
            "Method: buffer method of Wiedemann et al. 1998. A piece of line is right when it lies within the buffer "
            "around the other layer. Quality is the matched length divided by all extracted and missed length; F1 is "
            "the harmonic mean of correctness and completeness.\n\n"
            "Give the area where you digitised every road, so that lines outside it do not count as false alarms. "
            "State the buffer width with the result: a wider buffer always gives better numbers.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("FOUND", "Extracted roads", LINE)
        self.add_source("TRUTH", "Real roads (digitised or surveyed)", LINE)
        self.add_number("BUFFER", "Largest distance between the lines (m)", 10.0, 0.1, 1000)
        self.add_source("AREA", "Area where the real roads are complete", POLYGON, optional=True)
        self.add_sink("OUTPUT", "Checked roads", LINE)

    def compute(self, parameters, context, feedback):
        found, truth = (self.source(parameters, name, context) for name in ("FOUND", "TRUTH"))
        crs = metric_crs(truth.sourceCrs(), truth.sourceExtent(), context)
        area = self.source(parameters, "AREA", context, optional=True)
        area = None if area is None else union_of(area, crs, context)

        def read(source):
            # One geometry, so that a road drawn twice counts once.
            shapes = [line for _, line in lines_of(source, crs, context, [])]
            shape = checked(QgsGeometry.unaryUnion(shapes), f"'{source.sourceName()}'") if shapes else None
            if shape is not None and area is not None:
                shape = shape.intersection(area)
            return None if shape is None or shape.isEmpty() else shape

        a, b = read(found), read(truth)
        if b is None:
            raise ValueError("There are no real roads to compare with (inside the area).")
        reach, pieces = self.parameterAsDouble(parameters, "BUFFER", context), {"missed": b}
        if a is not None:
            near_a, near_b = a.buffer(reach, 16), b.buffer(reach, 16)
            pieces = {"found": a.intersection(near_b), "false alarm": a.difference(near_b),
                      "missed": b.difference(near_a)}
        sink, dest = self.sink(parameters, "OUTPUT", context, [("result", str), ("length_m", float)],
                               Qgis.WkbType.LineString, crs)
        measure, length = measurer(crs, context), defaultdict(float)
        for result, shape in pieces.items():
            checked(shape, "the two layers")
            for line in (shape.mergeLines() if shape.isMultipart() else shape).asGeometryCollection():
                if line.type() == Qgis.GeometryType.Line:
                    size = measure.measureLength(line)
                    length[result] += size
                    add_feature(sink, line, [result, round(size, 2)])
        real = measure.measureLength(b)
        score = roads.accuracy(length["found"] + length["false alarm"], length["found"], real, real - length["missed"])
        feedback.pushInfo(f"Real roads: {real / 1000:.3f} km, extracted: "
                          f"{(length['found'] + length['false alarm']) / 1000:.3f} km, buffer {reach:g} m")
        feedback.pushInfo(f"Completeness: {score['completeness']:.1%}   correctness: {score['correctness']:.1%}   "
                          f"quality: {score['quality']:.1%}   F1: {score['f1']:.1%}")
        self.style(context, dest, lambda layer: categories(layer, "result", {
            "found": "#2e7d32", "false alarm": "#c62828", "missed": "#f9a825"}))
        return {"OUTPUT": dest, **{key.upper(): value for key, value in score.items()}}


class RoadDensity(ForestryAlgorithm):
    NAME = "roaddensity"
    TITLE = "Road density"
    GROUP = "roads"
    ICON = "/mActionSum.svg"
    TAGS = "road,length,density,km,compartment,concession,kerapatan jalan,panjang jalan,petak,kompartemen"
    HELP = ("Adds up the length of the roads in each compartment, concession or catchment and divides it by the area: "
            "km and km per km². With a class field, for example surface or main and branch road, the table lists "
            "every class on its own.\n\n"
            "To compare with a value in metres per hectare, multiply by 10. Lengths and areas are measured on the "
            "ellipsoid.\n\n"
            "Limits: a road that is drawn twice counts twice, and a road that follows the border of two areas counts "
            "for both.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("ROADS", "Roads", LINE)
        self.add_source("ZONES", "Areas", POLYGON)
        self.add_field("NAME", "Name field of the areas", "ZONES", optional=True)
        self.add_field("CLASS", "Class field of the roads", "ROADS", optional=True)
        self.add_sink("OUTPUT", "Road density", POLYGON)
        self.add_sink("TABLE", "Road length per class", TABLE)

    def compute(self, parameters, context, feedback):
        lines, zones = (self.source(parameters, name, context) for name in ("ROADS", "ZONES"))
        kind, name = (self.parameterAsString(parameters, key, context) for key in ("CLASS", "NAME"))
        crs = metric_crs(zones.sourceCrs(), zones.sourceExtent(), context)
        found = lines_of(lines, crs, context, [kind] if kind else [])
        index, measure = index_of([line for _, line in found]), measurer(crs, context)
        sink, dest = self.sink(parameters, "OUTPUT", context, QgsProcessingUtils.combineFields(
            zones.fields(), make_fields([("road_km", float), ("km_per_km2", float)])), Qgis.WkbType.MultiPolygon, crs)
        table, table_id = self.sink(parameters, "TABLE", context, [
            ("area", str), ("class", str), ("road_km", float), ("km_per_km2", float)], Qgis.WkbType.NoGeometry, crs)
        total = land = highest = 0.0
        areas = [f for f in features(zones, crs, context) if f.geometry().area() > 0]
        for n, f in enumerate(areas):
            step(feedback, n, len(areas))
            shape, length = valid(f.geometry()), defaultdict(float)
            for i in index.intersects(shape.boundingBox()):
                road, line = found[i]
                inside = measure.measureLength(line.intersection(shape)) / 1000
                if inside > 0:
                    length[text(road[kind]) if kind else "all"] += inside
            km, size = sum(length.values()), measure.measureArea(shape) / 1e6
            total, land, highest = total + km, land + size, max(highest, km / size)
            drawn = f.geometry()
            drawn.convertToMultiType()
            add_feature(sink, drawn, [*f.attributes(), round(km, 4), round(km / size, 3)])
            for key, value in sorted(length.items()):
                add_feature(table, None, [text(f[name]) if name else str(f.id()), key, round(value, 4),
                                          round(value / size, 3)])
        if not land:
            raise ValueError("The layer with the areas has no polygons.")
        feedback.pushInfo(f"Roads: {total:.3f} km on {land:.3f} km², {total / land:.2f} km/km²")
        limits = np.linspace(0, highest or 1, 6)
        self.style(context, dest, lambda layer: shaded(
            layer, "km_per_km2", limits, ("#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"), "km/km²"))
        return {"OUTPUT": dest, "TABLE": table_id, "ROAD_KM": total, "KM_PER_KM2": total / land}


class StreamCrossings(ForestryAlgorithm):
    NAME = "streamcrossings"
    TITLE = "Find stream crossings"
    GROUP = "roads"
    ICON = "/mIconSnappingIntersection.svg"
    TAGS = "bridge,culvert,river,road,crossing,angle,jembatan,gorong-gorong,sungai,penyeberangan"
    HELP = ("Marks every place where a road crosses a stream, with the angle between them and, when the stream layer "
            "has them, the name and order of the stream. Use it to list bridges and culverts and to plan field "
            "checks.\n\n"
            "The angle is measured from 5 m before to 5 m after the crossing: 90 is a right angle, which gives the "
            "shortest crossing.\n\n"
            "Limits: a crossing is only as good as both layers. Where a digitised road runs along a stream, small "
            "errors of position give crossings that do not exist.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("ROADS", "Roads", LINE)
        self.add_source("STREAMS", "Streams", LINE)
        self.add_field("NAME", "Name field of the streams", "STREAMS", optional=True)
        self.add_field("ORDER", "Stream order field", "STREAMS", optional=True, numeric=True)
        self.add_sink("OUTPUT", "Stream crossings", POINT)

    def compute(self, parameters, context, feedback):
        ways, streams = (self.source(parameters, name, context) for name in ("ROADS", "STREAMS"))
        name, order = (self.parameterAsString(parameters, key, context) for key in ("NAME", "ORDER"))
        crs = metric_crs(ways.sourceCrs(), ways.sourceExtent(), context)
        rivers, ways = lines_of(streams, crs, context), lines_of(ways, crs, context, [])
        index, crossings, along = index_of([line for _, line in rivers]), {}, 0
        for n, (road, line) in enumerate(ways):
            step(feedback, n, len(ways))
            for i in index.intersects(line.boundingBox()):
                stream, river = rivers[i]
                for place in meetings(line, river):
                    if place.type() != Qgis.GeometryType.Point:
                        along += 1
                        continue
                    level = number(stream[order]) if order else None
                    point = place.asPoint()
                    # Where a stream is split at the road, both of its parts cross here: the larger one is kept.
                    key = (round(point.x(), 1), round(point.y(), 1))
                    if key not in crossings or (level or 0) > (crossings[key][-1] or 0):
                        crossings[key] = (point, road.id(), _angle(line, river, place),
                                          text(stream[name]) if name else None, level)
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("cross_id", int), ("road_id", int), ("angle_deg", float), ("stream", str), ("strm_order", float)],
            Qgis.WkbType.Point, crs)
        for n, (point, *rest) in enumerate(crossings.values()):
            add_feature(sink, QgsGeometry.fromPointXY(point), [n + 1, *rest])
        feedback.pushInfo(f"Stream crossings: {len(crossings)}")
        if along:
            feedback.pushWarning(f"In {along} places a road lies exactly on a stream line. They are not counted.")
        self.style(context, dest, lambda layer: single(layer, "#00b0ff", 2.8))
        return {"OUTPUT": dest, "COUNT": len(crossings)}


def _angle(road, river, place, reach=5.0):
    """Angle in degrees (0-90) between two lines at a point where they cross."""
    heading = []
    for line in (road, river):
        at = line.lineLocatePoint(place)
        a, b = (line.interpolate(v).asPoint() for v in (max(at - reach, 0), min(at + reach, line.length())))
        heading.append(a.azimuth(b))
    angle = abs(heading[0] - heading[1]) % 180
    return round(min(angle, 180 - angle), 1)


class LeastCostRoute(_Monitoring):
    NAME = "leastcostroute"
    TITLE = "Plan a forest road route"
    GROUP = "roads"
    ICON = "/mActionTracing.svg"
    TAGS = "least cost path,road,route,grade,gradient,dem,alignment,trase jalan,rencana jalan,kelerengan,rute"
    HELP = ("Finds the cheapest route for a forest road over a terrain model, between two points or from each point "
            "of a layer to the point of another layer that is cheapest to reach. Writes the length and grade of each "
            "route and a report with its profile.\n\n"
            "Method: least-cost path in 16 directions (Dijkstra). A step costs its length x (1 + (grade / steepest "
            "grade)²), so a road at the limit costs twice as much as a level one; this shape is an assumption. The "
            "grade is that along the road, not the slope of the terrain (Collischonn and Pilar 2000), so the route "
            "climbs steep slopes at an angle. Steeper steps than the limit are not allowed.\n\n"
            "This is a planning aid, not a road design. Small zigzags mark a slope that is steeper than the limit, "
            "where a real road needs hairpin bends or another line. The tool knows nothing of soil, landslides, cut "
            "and fill, property or protected areas unless you give them as areas to avoid or as cost. Walk the route "
            "before you decide.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("DEM", "Terrain model (heights in metres)")
        for point, layer, one, many in (("START", "STARTS", "Start on the map", "Or a layer with start points"),
                                        ("END", "ENDS", "End on the map", "Or a layer with end points")):
            self._add(QgsProcessingParameterPoint(point, base.tr(one), None, True), "", advanced=False)
            self.add_source(layer, many, POINT, optional=True)
        self.add_number("GRADE", "Steepest grade (%)", 12.0, 0.5, 100,
                        help="Take it from the road standard that applies to you.")
        self.add_source("AVOID", "Areas to avoid", POLYGON, optional=True)
        self.add_source("STREAMS", "Streams", LINE, optional=True)
        self.add_number("CROSSING", "Cost of crossing a stream (m of level road)", 500.0, 0, 1000000,
                        help="The route makes a detour of up to this length to save a bridge or culvert.")
        self.add_raster("COST", "Cost factor", optional=True, advanced=True,
                        help="1 is normal, 2 is twice as expensive. The route does not enter cells without data.")
        self.add_number("GSD", "Working cell size (m)", 10.0, 0, 1000, advanced=True,
                        help="A finer terrain model is averaged to this size, which also removes its noise.")
        self.add_sink("OUTPUT", "Road routes", LINE)
        self.add_report()

    def compute(self, parameters, context, feedback):
        path, gsd = self.raster_path(parameters, "DEM", context), self.parameterAsDouble(parameters, "GSD", context)
        limit, crossing = (self.parameterAsDouble(parameters, name, context) for name in ("GRADE", "CROSSING"))
        raster = Raster(path, gsd)
        landscape.check_size(raster.width, raster.height, roads.MAX_CELLS)
        crs, cell = crs_of(raster), (raster.py_m, raster.px_m)
        height = np.where(raster.mask(), raster.read()[0], np.nan)
        closed, factor, rivers, wet = np.isnan(height), None, None, None
        avoid, streams = (self.source(parameters, name, context, optional=True) for name in ("AVOID", "STREAMS"))
        if avoid is not None:
            closed |= rasterize([union_of(avoid, crs, context).asWkb()], raster, touched=True) > 0
        if streams is not None:
            rivers = [line for _, line in lines_of(streams, crs, context, [])]
            # Touched cells form a closed chain, so that no step can slip through between two of them.
            wet = rasterize([line.asWkb() for line in rivers], raster, touched=True) > 0
            rivers = QgsGeometry.unaryUnion(rivers) if rivers else None
        cost = self.raster_path(parameters, "COST", context, optional=True)
        if cost:
            other = raster.aligned(with_nodata(cost), "average")
            factor = other.read()[0]
            closed |= ~other.mask()
            if (factor[~closed] <= 0).any():
                raise ValueError("The cost factor must be above 0 everywhere: 1 is normal, 2 is twice as expensive.")
        starts, ends = (self.places(parameters, context, crs, raster, closed, *names) for names in (
            ("START", "STARTS", "start"), ("END", "ENDS", "end")))
        found = roads.route(height, cell, starts, ends, limit / 100, closed, factor, wet, crossing, feedback)
        sink, dest = self.sink(parameters, "OUTPUT", context, [("route_id", int)] + [(name, float) for name in (
            "length_m", "mean_grade", "max_grade", "climb_m", "descent_m")] + [("crossings", int)],
            Qgis.WkbType.LineStringZ, crs)
        report = Report(self.TITLE, f"{Path(path).name}, cells of {raster.px_m:.3g} m, steepest grade {limit:g} %")
        report.text("A planning aid, not a road design. Walk the route before you decide.", note=True)
        rows, profiles = [], []
        for n, cells in enumerate(found):
            if cells is None or len(cells) < 2:
                problem = "has no route within these limits" if cells is None else "lies in the same cell as an end point"
                feedback.pushWarning(f"Start point {n + 1} {problem}.")
                continue
            along, level, grade = roads.profile(cells, height, cell)
            x, y = raster.xy(cells[:, 1], cells[:, 0])
            line = QgsGeometry(QgsLineString([QgsPoint(*p) for p in zip(x.tolist(), y.tolist(), level.tolist())]))
            rise, length = np.diff(level), along[-1]
            numbers = (length, 100 * np.abs(rise).sum() / length, np.abs(grade).max(), rise[rise > 0].sum(),
                       np.abs(rise[rise < 0]).sum())
            rows.append([n + 1, *(round(float(v), 2) for v in numbers), len(meetings(line, rivers)) if rivers else 0])
            add_feature(sink, line, rows[-1])
            profiles.append((along, level, grade))
        if not rows:
            raise ValueError(f"No route stays below a grade of {limit:g} % and outside the closed areas. Allow a "
                             "steeper grade, try another cell size, or open an area that you avoid.")
        for route, length, mean, steepest, _, _, crossed in rows:
            feedback.pushInfo(f"Route {route}: {length:.0f} m, mean grade {mean:.1f} %, steepest {steepest:.1f} %, "
                              f"stream crossings: {crossed}")
        report.table(["Route", "Length (m)", "Mean grade (%)", "Steepest grade (%)", "Climb (m)", "Descent (m)",
                      "Stream crossings"], rows, 1)
        for row, line in list(zip(rows, profiles))[:20]:  # a page for each of hundreds of routes helps nobody
            _describe(report, row[0], limit, *line)
        self.style(context, dest, lambda layer: single(layer, "#d500f9", 3))
        return {"OUTPUT": dest, "COUNT": len(rows), "LENGTH_KM": sum(row[1] for row in rows) / 1000,
                "MAX_GRADE": max(row[3] for row in rows), **self.save_report(parameters, context, report)}

    def places(self, parameters, context, crs, raster, closed, point, layer, label):
        """[(row, column)] of the point on the map and of the points of the layer."""
        source = self.source(parameters, layer, context, optional=True)
        found = [] if source is None else [f.geometry().centroid().asPoint() for f in features(source, crs, context, [])
                                           if f.hasGeometry()]
        if parameters.get(point) not in (None, NULL, ""):
            found.append(self.parameterAsPoint(parameters, point, context, crs))
        if not found:
            raise ValueError(f"Choose the {label} of the road: a point on the map or a layer with points.")
        col, row = raster.colrow([p.x() for p in found], [p.y() for p in found])
        cells = list(zip(row.tolist(), col.tolist()))
        for n, (row, col) in enumerate(cells):
            if not (0 <= row < raster.height and 0 <= col < raster.width) or closed[row, col]:
                raise ValueError(f"The {label} point {n + 1} lies outside the terrain model, on missing data or in an "
                                 "area to avoid.")
        return cells


def _describe(report, name, limit, along, level, grade):
    """Grade classes and profile of one route."""
    report.heading(f"Route {name}")
    run, steep = np.diff(along), np.abs(grade)
    edges = np.linspace(0, limit, 5)
    share = np.bincount(np.clip(np.searchsorted(edges, steep) - 1, 0, 3), run, 4)
    report.bars([(f"{a:.3g} - {b:.3g} %", v) for a, b, v in zip(edges, edges[1:], share)],
                "Length in each grade class", "m")
    unit = 10 ** math.floor(math.log10(along[-1] / 20))  # about twenty rows, at round distances
    size = unit * next(k for k in (1, 2, 5, 10) if k * unit >= along[-1] / 20)
    stops = np.append(np.arange(0, along[-1] - unit / 1000, size), along[-1])
    heights, middle = np.interp(stops, along, level), (along[1:] + along[:-1]) / 2
    rows = []
    for a, b, low, high in zip(stops, stops[1:], heights, heights[1:]):
        here = steep[(middle >= a) & (middle < b)]
        rows.append([float(a), float(b), float(high), float(100 * (high - low) / (b - a)),
                     float(here.max()) if len(here) else None])
    report.table(["From (m)", "To (m)", "Height at the end (m)", "Grade (%)", "Steepest (%)"], rows, 1)


class NetworkCheck(ForestryAlgorithm):
    NAME = "networkcheck"
    TITLE = "Check a road network"
    GROUP = "roads"
    ICON = "/mIconTopologicalEditing.svg"
    TAGS = "network,topology,gap,dangle,dead end,connected,undershoot,jaringan jalan,topologi,buntu,terputus"
    HELP = ("Checks which roads are connected before you use a layer for routes, service areas or transport planning. "
            "Numbers the separate networks (1 is the longest) and marks dead ends and small gaps, which are often "
            "digitising errors.\n\n"
            "Lines closer than 1 cm count as connected, also where they meet or cross without a common vertex. The "
            "network tools of QGIS need a vertex at each junction: run 'Split with lines' on the layer with itself "
            "first.\n\n"
            "Limits: the tool cannot know whether a dead end is real, or whether two roads that cross are joined or "
            "pass over each other.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Roads", LINE)
        self.add_number("TOLERANCE", "Mark gaps up to (m)", 5.0, 0.01, 1000)
        self.add_sink("OUTPUT", "Roads with network number", LINE)
        self.add_sink("PROBLEMS", "Gaps and dead ends", POINT)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        reach = self.parameterAsDouble(parameters, "TOLERANCE", context)
        found = lines_of(source, crs, context)
        if not found:
            raise ValueError("The layer has no lines.")
        lines = [line for _, line in found]
        index, measure, links, problems = index_of(lines), measurer(crs, context), [], []
        for i, line in enumerate(lines):
            step(feedback, i, len(lines))
            links += [(i, j) for j in index.intersects(line.boundingBox().buffered(TOUCH_M))
                      if j > i and line.distance(lines[j]) <= TOUCH_M]
            curve = line.constGet()
            for end, inner in ((curve.startPoint(), (2 * reach, line.length())),
                               (curve.endPoint(), (0, line.length() - 2 * reach))):
                point, near = QgsGeometry(end.clone()), [0 if curve.isClosed() else math.inf]
                near += [point.distance(lines[j]) for j in index.intersects(point.boundingBox().buffered(reach))
                         if j != i]
                if inner[1] > inner[0]:  # the end of a loop can meet the rest of its own line
                    near.append(point.distance(QgsGeometry(curve.curveSubstring(*inner))))
                if min(near) > TOUCH_M:
                    gap = min(near) if min(near) <= reach else None
                    problems.append((point, "dead end" if gap is None else "gap", gap, found[i][0].id()))
        group = roads.groups(len(lines), links)
        size = np.bincount(group, [measure.measureLength(line) / 1000 for line in lines])
        rank = np.empty(len(size), int)
        rank[np.argsort(-size, kind="stable")] = np.arange(1, len(size) + 1)
        sink, dest = self.sink(parameters, "OUTPUT", context, QgsProcessingUtils.combineFields(
            source.fields(), make_fields([("network", int), ("network_km", float)])), Qgis.WkbType.LineString, crs)
        for (f, line), g in zip(found, group):
            add_feature(sink, line, [*f.attributes(), rank[g], round(float(size[g]), 4)])
        points, points_id = self.sink(parameters, "PROBLEMS", context, [
            ("problem", str), ("gap_m", float), ("road_id", int)], Qgis.WkbType.Point, crs)
        for point, problem, gap, road in problems:
            add_feature(points, QgsGeometry.fromPointXY(point.asPoint()), [
                problem, None if gap is None else round(gap, 3), road])
        gaps = sum(problem == "gap" for _, problem, _, _ in problems)
        feedback.pushInfo(f"Separate networks: {len(size)}. The longest has {size.max():.3f} of {size.sum():.3f} km "
                          f"({100 * size.max() / size.sum():.1f} %)")
        feedback.pushInfo(f"Line ends at a gap: {gaps}   dead ends: {len(problems) - gaps}")
        colors = ("#1f7a4d", "#ff6d00", "#d500f9", "#00b0ff", "#ffd600")
        self.style(context, dest, lambda layer: categories(layer, "network", {
            n + 1: colors[n % len(colors)] for n in range(min(len(size), 100))}))
        self.style(context, points_id, lambda layer: categories(
            layer, "problem", {"gap": "#d50000", "dead end": "#ffab00"}))
        return {"OUTPUT": dest, "PROBLEMS": points_id, "NETWORKS": len(size), "GAPS": gaps,
                "DEAD_ENDS": len(problems) - gaps}


ALGORITHMS = [RoadExtraction, RoadAccuracy, RoadDensity, StreamCrossings, LeastCostRoute, NetworkCheck]
