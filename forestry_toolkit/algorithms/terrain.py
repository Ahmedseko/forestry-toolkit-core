"""Terrain and hydrology: slope, landforms, streams, river buffers, earthwork, erosion, roads and profiles."""
import math
from html import escape
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY,
                       QgsProcessingParameterMultipleLayers, QgsProcessingUtils, QgsRectangle)
from scipy import ndimage

from ..core import hydro, terrain
from ..core.common import Span, step
from ..core.raster import polygonize, rasterize, save
from ..core.report import Report, fmt
from ..i18n import tr
from .base import (LINE, POINT, POLYGON, ForestryAlgorithm, add_feature, features, make_fields, measurer, metric_crs,
                   number, text)
from .styles import categories, ramp, raster_classes, single

SHADES = ("#78c679", "#ffed6f", "#fc8d59", "#d73027")  # slope colours of the ArcGIS version
POSITION_COLORS = ("#8c510a", "#d8b365", "#f6e8c3", "#e0e0e0", "#80cdc1", "#01665e")
LANDFORM_COLORS = ("#08519c", "#3182bd", "#6baed6", "#9ecae1", "#e5f5e0", "#ffffcc", "#fed976", "#fd8d3c", "#e6550d",
                   "#8c2d04")
STREAM_COLORS = ("#6baed6", "#4292c6", "#2171b5", "#08519c", "#08306b")
LISTED = 200  # rows a report shows of a long table; the layer has them all


# ---- helpers

def row_ha(raster, crs, context):
    """Hectares of one cell in every row, measured on the ellipsoid: shape (rows, 1)."""
    measure, (x, y) = measurer(crs, context), raster.xy(raster.width // 2, np.arange(raster.height))
    w, h = abs(raster.gt[1]) / 2, abs(raster.gt[5]) / 2
    return np.array([[measure.measureArea(QgsGeometry.fromRect(QgsRectangle(x - w, v - h, x + w, v + h))) / 10000]
                     for v in y])


def shapes_of(source, crs, context):
    """[(attributes, geometry)] of a source in crs; empty for None."""
    return [] if source is None else [(f.attributes(), f.geometry()) for f in features(source, crs, context)
                                      if f.hasGeometry()]


def wkbs(shapes):
    return [bytes(geometry.asWkb()) for _, geometry in shapes]


def polygon_part(geometry):
    """The polygons of an overlay result as one multipolygon, without the points and lines of a mere touch, or None."""
    parts = [g for g in geometry.asGeometryCollection() if g.type() == Qgis.GeometryType.Polygon and not g.isEmpty()]
    return QgsGeometry.collectGeometry(parts) if parts else None


def class_limits(own, sets, chosen):
    """(limits, class names) from the user's own list of numbers, or from the chosen set when the list is empty."""
    if not own.strip():
        return list(sets.values())[chosen]
    limits = [number(v) for v in (own.split(";") if ";" in own else own.replace(",", " ").split())]
    if not limits or None in limits or limits != sorted(set(limits)) or limits[0] <= 0 or len(limits) > 20:
        raise ValueError(f"'{own}' is not a list of class limits. Write increasing numbers above 0: 10, 20, 35.")
    return limits, [""] * (len(limits) + 1)


def class_labels(limits, names, unit):
    """Legend texts such as 'easy (0-15 %)'."""
    edges = [f"{round(v, 2):g}" for v in limits]
    spans = [f"{a}-{b}{unit}" for a, b in zip(["0"] + edges, edges)] + [f"> {edges[-1]}{unit}"]
    return [f"{name} ({span})" if name else span for name, span in zip(names, spans)]


def width_classes(given):
    """'1: 20, 3: 50' as [(1.0, 20.0), (3.0, 50.0)]: from value 1 on 20 m, from 3 on 50 m."""
    pairs = [[number(v) for v in part.split(":")] for part in given.replace(";", ",").split(",") if part.strip()]
    if any(len(p) != 2 or None in p or p[1] <= 0 for p in pairs):
        raise ValueError(f"'{given}' is not a list of width classes. Write pairs such as 1: 20, 3: 50, 5: 100.")
    return sorted(pairs)


def shades(count):
    """count colours from green to red; four are exactly SHADES."""
    parts = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in SHADES]).T
    return ["#" + "".join(f"{int(round(np.interp(at, range(len(SHADES)), part))):02x}" for part in parts)
            for at in np.linspace(0, len(SHADES) - 1, count)]


def legend(colors, labels):
    """Style of a raster whose classes count from 1."""
    return lambda layer: raster_classes(layer, list(zip(range(1, len(labels) + 1), colors, labels)))


def blend(values, colors):
    """Style of a raster of continuous values, with the colours blended between the given values."""
    return lambda layer: ramp(layer, list(zip(values, colors)))


def add_areas(labels, hectares, feedback, title="", report=None):
    """Area per class in the log and, as bars and a table, in the report."""
    rows = [[label, float(ha), 100 * float(ha / hectares.sum())] for label, ha in zip(labels, hectares)]
    for row in rows:
        feedback.pushInfo("{}: {:,.2f} ha ({:.1f} %)".format(*row))
    if report:
        report.heading(title)
        report.bars([row[:2] for row in rows], "Area of each class", "ha")
        report.table(["Class", "Area (ha)", "Share (%)"], rows)


class _Terrain(ForestryAlgorithm):
    """What the tools of this group share: reading an elevation model, writing rasters and the report."""

    GROUP = "terrain"

    def add_dem(self, name="INPUT", label="Elevation model (DEM)"):
        self.add_raster(name, label)
        self.add_dem_settings()

    def add_dem_settings(self):
        self.add_number("GSD", "Working pixel size (m)", 0.0, 0, 10000, advanced=True,
                        help="A larger size averages the model: faster and with less noise. 0 is automatic.")
        self.add_enum("HEIGHTS", "Unit of the heights", ["As the file states, otherwise metres", "Metres", "Feet"],
                      advanced=True)

    def add_report(self):
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def dem(self, parameters, context, feedback, name="INPUT", finest=0.0):
        """(Raster, metres per height unit, CRS). finest is the working pixel size when the user leaves it at 0."""
        raster = terrain.open_dem(self.raster_path(parameters, name, context),
                                  self.parameterAsDouble(parameters, "GSD", context) or finest)
        feedback.pushInfo(f"{raster.width} x {raster.height} cells of {raster.px_m:.3g} m")
        crs = QgsCoordinateReferenceSystem.fromWkt(raster.wkt)
        return raster, self.unit(raster, parameters, context, feedback), crs

    def unit(self, raster, parameters, context, feedback):
        """Metres per height unit, as chosen or as the file states."""
        choice = self.parameterAsEnum(parameters, "HEIGHTS", context)
        unit = (1.0, terrain.FOOT)[choice - 1] if choice else terrain.height_unit(raster)
        name = Path(raster.path).name
        if unit is None:
            feedback.pushInfo(f"'{name}' does not state the unit of its heights. They are taken as metres.")
        elif unit != 1:
            feedback.pushInfo(f"The heights of '{name}' are converted to metres (factor {unit:.9g}).")
        return unit or 1.0

    def save(self, parameters, name, context, array, like, style):
        """Write an output raster unless the user skipped it. Missing is NaN, and 0 in a class raster (uint8)."""
        path = self.parameterAsOutputLayer(parameters, name, context)
        if path:
            kind, empty = (gdal.GDT_Byte, 0) if array.dtype == np.uint8 else (gdal.GDT_Float32, -9999)
            save(path, np.where(np.isnan(array), empty, array), like, kind, empty)
            self.style(context, path, style)
        return path

    def layer_sink(self, parameters, name, context, source, new, crs):
        """Sink for polygons with the fields of source and the new (name, type) pairs. A taken name gets a number."""
        fields = QgsProcessingUtils.combineFields(source.fields(), make_fields(new))
        return self.sink(parameters, name, context, fields, Qgis.WkbType.MultiPolygon, crs)

    def results(self, parameters, context, report=None, **outputs):
        """Write the report, and leave out the optional outputs that the user skipped."""
        if report:
            outputs["REPORT"] = self.parameterAsFileOutput(parameters, "REPORT", context)
            if outputs["REPORT"]:
                report.save(outputs["REPORT"], "Forestry Toolkit for QGIS")
        return {name: value for name, value in outputs.items() if value not in (None, "")}


# ---- slope and landforms

class SlopeClasses(_Terrain):
    NAME = "slopeclasses"
    TITLE = "Slope classes"
    ICON = "/propertyicons/elevationscale.svg"
    TAGS = "slope,steepness,gradient,access,harvest,fao,lereng,kelerengan,kemiringan,kelas lereng,aksesibilitas"
    HELP = ("Slope classes and their area, for the whole model and for every block, for example to plan harvesting or "
            "access.\n\n"
            "Method: Horn (1981), as in most GIS programs, also for models in degrees or with heights in feet.\n\n"
            "Classes: forestry access, the Indonesian regulation P.32/Menhut-II/2009, or the FAO guidelines for soil "
            "description (2006). They are conventions, not limits for safe work.\n\n"
            "Limits: a coarse model hides short steep slopes. A surface model (DSM) gives the slope of the tree "
            "crowns, so use a terrain model (DTM).")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_dem()
        self.add_enum("CLASSES", "Classes", ["Forestry access: 15, 25, 40 %", "Indonesia P.32/2009: 8, 15, 25, 40 %",
                                             "FAO 2006: ten classes from 0.2 to 60 %"])
        self.add_text("LIMITS", "Own class limits", optional=True,
                      help="Increasing numbers such as 10, 20, 35, in the unit below. Empty uses the classes above.")
        self.add_enum("UNIT", "Slope in", ["Percent", "Degrees"])
        self.add_source("POLYGONS", "Blocks", POLYGON, optional=True,
                        help="Each polygon gets its mean slope and the area of every class; c1_ha is the first class.")
        self.add_raster_out("OUTPUT", "Slope classes")
        self.add_raster_out("SLOPE", "Slope", optional=True, default_on=False)
        self.add_sink("STATS", "Slope per block", POLYGON, optional=True)
        self.add_report()

    def compute(self, parameters, context, feedback):
        raster, unit, crs = self.dem(parameters, context, feedback)
        degrees = self.parameterAsEnum(parameters, "UNIT", context) == 1
        own = self.parameterAsString(parameters, "LIMITS", context)
        limits, names = class_limits(own, terrain.SLOPE_CLASSES, self.parameterAsEnum(parameters, "CLASSES", context))
        if degrees and not own.strip():
            limits = np.degrees(np.arctan(np.divide(limits, 100)))
        labels = class_labels(limits, names, "°" if degrees else " %")
        blocks = self.source(parameters, "POLYGONS", context, optional=True)
        shapes = shapes_of(blocks, crs, context)
        output, slope = (self.parameterAsOutputLayer(parameters, name, context) for name in ("OUTPUT", "SLOPE"))
        hectares, inside, mean = terrain.slope_map(raster, unit, limits, degrees, row_ha(raster, crs, context),
                                                   wkbs(shapes), output, slope, feedback)
        self.style(context, output, legend(shades(len(labels)), labels))
        self.style(context, slope, blend([0, *limits], shades(len(labels))))
        stats = None
        if blocks is not None and parameters.get("STATS"):
            sink, stats = self.layer_sink(parameters, "STATS", context, blocks, [
                ("slope_deg" if degrees else "slope_pct", float),
                *((f"c{i + 1}_ha", float) for i in range(len(labels)))], crs)
            for (attributes, shape), areas, value in zip(shapes, inside, mean):
                add_feature(sink, shape, [*attributes, number(round(value, 2)), *(round(ha, 4) for ha in areas)])
            self.style(context, stats, lambda layer: single(layer, "#1f7a4d"))
        report = Report(self.TITLE, Path(raster.path).name)
        add_areas(labels, hectares, feedback, "Area by slope class", report)
        report.text(f"Slope after Horn (1981) from cells of {raster.px_m:.3g} m. A coarser model gives gentler slopes. "
                    "The classes are a convention, not a limit for safe work.", note=True)
        return self.results(parameters, context, report, OUTPUT=output, SLOPE=slope, STATS=stats)


class Landforms(_Terrain):
    NAME = "landforms"
    TITLE = "Slope position and landforms"
    ICON = "/mesh/Elevation.svg"
    TAGS = "tpi,topographic position,ridge,valley,weiss,landform,punggung bukit,lembah,bentuk lahan,posisi lereng"
    HELP = ("Ridge, upper slope, middle slope, flat, lower slope and valley at two scales, combined into ten landforms "
            "such as canyon, plain or mountain top.\n\n"
            "Method: Weiss (2001). The topographic position index is the height above the mean height within a radius, "
            "divided by its standard deviation in the model: above 1 is a ridge, below -1 a valley. In between, ground "
            "below 5 degrees is flat. The whole circle counts, not a ring.\n\n"
            "Choose radii that fit your hills; 300 m and 2000 m are the example of Weiss. Pixels finer than a "
            "thirtieth of the small radius are averaged.\n\n"
            "Limits: classes are relative to the model, so two areas cannot be compared. Within one radius of the edge "
            "the result is unreliable: use a model that is larger than your area.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_dem()
        self.add_number("SMALL", "Small radius (m)", 300.0, 0.1, 100000)
        self.add_number("LARGE", "Large radius (m)", 2000.0, 0.1, 100000)
        self.add_raster_out("OUTPUT", "Landforms")
        self.add_raster_out("POSITION", "Slope position, small radius", optional=True)
        self.add_raster_out("POSITION_LARGE", "Slope position, large radius", optional=True)
        self.add_report()

    def compute(self, parameters, context, feedback):
        near, far = (self.parameterAsDouble(parameters, name, context) for name in ("SMALL", "LARGE"))
        if near >= far:
            raise ValueError("The large radius must be larger than the small radius.")
        raster, unit, crs = self.dem(parameters, context, feedback, finest=near / 30)
        hydro.check_size(raster)
        if 2 * far > min(raster.width * raster.px_m, raster.height * raster.py_m):
            feedback.pushWarning(f"The circle with a radius of {far:g} m is larger than the elevation model, so every "
                                 "cell is near the edge. Use a larger model or a smaller radius.")
        z, (dx, dy) = terrain.heights(raster, unit), terrain.ground(raster)
        steep = np.hypot(*terrain.gradient(z, dx, dy)) > math.tan(math.radians(5))
        small = terrain.position(raster, z, near, Span(feedback, 0, 45))
        large = terrain.position(raster, z, far, Span(feedback, 45, 90))
        report, cell_ha, paths = Report(self.TITLE, Path(raster.path).name), row_ha(raster, crs, context), {}
        for name, title, kinds, labels, colors in (
                ("OUTPUT", "Landforms", terrain.landform(small, large, steep), terrain.LANDFORMS, LANDFORM_COLORS),
                ("POSITION", f"Slope position within {near:g} m", terrain.slope_position(small, steep),
                 terrain.SLOPE_POSITIONS, POSITION_COLORS),
                ("POSITION_LARGE", f"Slope position within {far:g} m", terrain.slope_position(large, steep),
                 terrain.SLOPE_POSITIONS, POSITION_COLORS)):
            feedback.pushInfo(f"{title}:")
            add_areas(labels, terrain.class_area(kinds, cell_ha, len(labels)), feedback, title, report)
            paths[name] = self.save(parameters, name, context, kinds, raster, legend(colors, labels))
        report.text("Topographic position index after Weiss (2001), relative to the hills of this model. Within one "
                    "radius of the edge the classes are unreliable.", note=True)
        return self.results(parameters, context, report, **paths)


# ---- water

class Watershed(_Terrain):
    NAME = "watershed"
    TITLE = "Streams and catchments"
    ICON = "/algorithms/mAlgorithmNetworkAnalysis.svg"
    TAGS = ("watershed,basin,drainage,flow accumulation,strahler,sink,fill,river,das,daerah aliran sungai,sungai,anak "
            "sungai,tangkapan air")
    HELP = ("Streams with their order, and catchments, from an elevation model. Needs neither GRASS nor SAGA.\n\n"
            "Method: hollows are filled to the brim (Barnes et al. 2014; Cordonnier et al. 2019), water runs to the "
            "steepest neighbour (D8, O'Callaghan and Mark 1984), and a stream starts where enough area drains "
            "together. Stream order after Strahler (1957).\n\n"
            "Each outlet point moves to the largest stream nearby and gets a catchment. total_ha is everything above "
            "the outlet, area_ha the part below the next outlets upstream. Without points, every stream segment gets a "
            "catchment.\n\n"
            "Limits: streams start by area alone, so compare them with a map or the field. Real hollows such as lakes "
            "are filled too, and in a fine model a road without its culvert diverts the water. at_edge marks "
            "catchments that the edge of the model may cut off.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_dem()
        self.add_number("MIN_AREA", "Area that starts a stream (ha)", 10.0, 0.0001, 1e6,
                        help="A smaller area gives more and longer streams.")
        self.add_source("OUTLETS", "Outlet points", POINT, optional=True,
                        help="For example bridges, culverts, water intakes or gauges.")
        self.add_number("SNAP", "Move outlets to a stream within (m)", None, 0, 10000, optional=True,
                        help="Empty uses three pixels.")
        self.add_sink("STREAMS", "Streams", LINE)
        self.add_sink("CATCHMENTS", "Catchments", POLYGON, optional=True)
        self.add_raster_out("ACCUMULATION", "Contributing area (ha)", optional=True, default_on=False)
        self.add_raster_out("FILLED", "Filled elevation model (m)", optional=True, default_on=False)

    def compute(self, parameters, context, feedback):
        raster, unit, crs = self.dem(parameters, context, feedback)
        hydro.check_size(raster)
        start = self.parameterAsDouble(parameters, "MIN_AREA", context)
        if start < 10 * raster.cell_ha:
            raise ValueError(f"A stream needs at least 10 cells above it, which is {10 * raster.cell_ha:.3g} ha in "
                             "this model. Enter a larger area.")
        z, (dx, dy) = terrain.heights(raster, unit), terrain.ground(raster)
        known = ~np.isnan(z)
        gaps, count = ndimage.label(~known)
        rim = np.concatenate([gaps[0], gaps[-1], gaps[:, 0], gaps[:, -1]])
        inner = count - len(np.unique(rim[rim > 0]))
        del gaps
        if inner:
            feedback.pushWarning(f"The elevation model has {inner} gap(s) without data inside. Water that reaches a "
                                 "gap leaves the model, so streams end there. Fill small gaps first with 'Fill NoData "
                                 "cells'.")
        flow = hydro.Flow(z, known, dx, dy, Span(feedback, 0, 60))
        total = flow.accumulate(row_ha(raster, crs, context))
        segments = flow.streams(total, start)
        if not segments:
            feedback.pushWarning(f"No stream found: the largest contributing area is {total.max():.3g} ha. Enter a "
                                 "smaller area to start a stream.")
        streams = self._streams(parameters, context, raster, crs, known, segments, Span(feedback, 60, 70))
        catchments = accumulation = filled = None
        if parameters.get("CATCHMENTS"):
            catchments = self._catchments(parameters, context, raster, crs, (dx, dy), flow, total, start, segments,
                                          Span(feedback, 70, 95))
        if parameters.get("ACCUMULATION"):
            values = 0, start / 10, start, max(float(total.max()), 2 * start)
            accumulation = self.save(parameters, "ACCUMULATION", context, np.where(known, total, np.nan), raster,
                                     blend(values, ("#f7fbff", "#c6dbef", "#4292c6", "#08306b")))
        if parameters.get("FILLED"):
            filled = self.save(parameters, "FILLED", context, flow.surface(), raster, lambda layer: None)
        return self.results(parameters, context, STREAMS=streams, CATCHMENTS=catchments, ACCUMULATION=accumulation,
                            FILLED=filled)

    def _streams(self, parameters, context, raster, crs, known, segments, feedback):
        measure, around, lengths = measurer(crs, context), np.pad(known, 1), {}
        sink, dest = self.sink(parameters, "STREAMS", context, [
            ("stream_id", int), ("strahler", int), ("length_m", float), ("area_ha", float), ("next_id", int)],
            Qgis.WkbType.LineString, crs)
        for n, segment in enumerate(segments):
            if n % 1000 == 0:
                step(feedback, n, len(segments))
            rows, cols = segment.rows, segment.cols
            if segment.after < 0:  # lead the line on to the edge of the model, where the water leaves it
                r, c = next(s for s in hydro.STEPS if not around[rows[-1] + 1 + s[0], cols[-1] + 1 + s[1]])
                rows, cols = np.append(rows, rows[-1] + r / 2), np.append(cols, cols[-1] + c / 2)
            line = QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in zip(*raster.xy(cols, rows))])
            length = measure.measureLength(line)
            lengths[segment.order] = lengths.get(segment.order, 0) + length
            add_feature(sink, line, [n + 1, segment.order, round(length, 2), round(segment.total, 4),
                                     segment.after + 1 if segment.after >= 0 else None])
        for order in sorted(lengths):
            feedback.pushInfo(f"Streams of order {order}: {lengths[order] / 1000:,.2f} km")
        self.style(context, dest, lambda layer: categories(layer, "strahler", {
            order: STREAM_COLORS[min(order, len(STREAM_COLORS)) - 1] for order in sorted(lengths)}))
        return dest

    def _catchments(self, parameters, context, raster, crs, cell, flow, total, start, segments, feedback):
        labels, ends = np.zeros(total.shape, np.int32), []  # ends: (attributes, row, column) of catchment 1, 2, ...
        outlets, measure = self.source(parameters, "OUTLETS", context, optional=True), measurer(crs, context)
        new = [("area_ha", float), ("total_ha", float), ("at_edge", bool)]
        if outlets is None:
            sink, dest = self.sink(parameters, "CATCHMENTS", context, [("stream_id", int), *new],
                                   Qgis.WkbType.MultiPolygon, crs)
            for n, segment in enumerate(segments):
                own = slice(None, -1 if segment.after >= 0 else None)  # the last cell belongs to the next segment
                labels[segment.rows[own], segment.cols[own]] = n + 1
                ends.append(([n + 1], segment.rows[own][-1], segment.cols[own][-1]))
        else:
            sink, dest = self.layer_sink(parameters, "CATCHMENTS", context, outlets, [("moved_m", float), *new], crs)
            reach = self.optional_number(parameters, "SNAP", context)
            for f in features(outlets, crs, context):
                if not f.hasGeometry():
                    continue
                point = f.geometry().centroid().asPoint()
                col, row = (int(v) for v in raster.colrow(point.x(), point.y()))
                if not (0 <= row < raster.height and 0 <= col < raster.width):
                    feedback.pushWarning(f"Outlet {f.id()} is left out: it lies outside the elevation model.")
                    continue
                dx, dy = (float(v[row, 0]) for v in cell)
                row, col = hydro.snap(total, row, col, dx, dy, 3 * max(dx, dy) if reach is None else reach)
                if not total[row, col] or labels[row, col]:
                    why = "it falls on the same cell as another outlet" if labels[row, col] else "there is no data"
                    feedback.pushWarning(f"Outlet {f.id()} is left out: {why}.")
                    continue
                if total[row, col] < start:
                    feedback.pushWarning(f"Outlet {f.id()} drains only {total[row, col]:.3g} ha, so it is not on a stream. "
                                         "Check its position or enlarge the distance to move it.")
                moved = measure.measureLine(point, QgsPointXY(*raster.xy(col, row)))
                ends.append(([*f.attributes(), round(moved, 2)], row, col))
                labels[row, col] = len(ends)
        edge = flow.crop(flow.edge)
        cut = flow.accumulate(edge)
        step(feedback, 1, 4)
        parts = {}
        for value, wkb in polygonize(flow.upstream(labels), raster):
            shape = QgsGeometry()
            shape.fromWkb(wkb)
            parts.setdefault(value, []).append(shape)
        step(feedback, 3, 4)
        for n, (attributes, row, col) in enumerate(ends):
            shape = QgsGeometry.collectGeometry(parts[n + 1])
            add_feature(sink, shape, [
                *attributes, round(measure.measureArea(shape) / 10000, 4), round(total[row, col], 4),
                bool(cut[row, col] > edge[row, col])])  # an outlet that lies at the edge itself cuts nothing off
        feedback.pushInfo(f"Catchments: {len(ends)}")
        self.style(context, dest, lambda layer: single(layer, "#2171b5"))
        return dest


class RiparianBuffer(_Terrain):
    NAME = "riparianbuffer"
    TITLE = "River buffer zones and conflicts"
    ICON = "/algorithms/mAlgorithmBuffer.svg"
    TAGS = "riparian,river,buffer,setback,protection,concession,sempadan sungai,sungai,konflik,kawasan lindung"
    HELP = ("Protection zones along rivers, and where a plan, a concession or a clearing lies inside them.\n\n"
            "The width is one number, a field, or classes of a field such as the stream order from 'Streams and "
            "catchments'. It counts from the line, or from the bank when the rivers are polygons; the water is then "
            "part of the zone. Where zones overlap, the widest counts.\n\n"
            "No width is preset, because the rules differ between countries and change. Examples only: Indonesia, "
            "Government Regulation 38/2011, at least 50 m outside towns and 100 m for catchments above 500 km2; "
            "Brazil, Law 12.651/2012, 30 to 500 m by river width. Check the rule in force and where it measures "
            "from.\n\n"
            "Limits: a line in the middle of a wide river makes the zone too narrow, and a line from a small-scale map "
            "can be many metres off.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("RIVERS", "Rivers", [LINE, POLYGON])
        self.add_number("WIDTH", "Width on each side (m)", None, 0.01, 100000, optional=True,
                        help="Also used for rivers whose field below is empty.")
        self.add_field("FIELD", "Field with the width or the class", "RIVERS", optional=True)
        self.add_text("CLASSES", "Width by class", optional=True,
                      help="Pairs of value and width: 1: 20, 3: 50 gives 20 m from order 1 and 50 m from order 3 on. "
                           "Empty takes the width from the field itself.")
        self.add_source("PLAN", "Plan, concession or clearing", POLYGON, optional=True)
        self.add_field("NAME", "Name field of the plan", "PLAN", optional=True, help="Shown in the report.")
        self.add_sink("ZONES", "River buffer zones", POLYGON)
        self.add_sink("CONFLICTS", "Conflicts", POLYGON, optional=True)
        self.add_report()

    def compute(self, parameters, context, feedback):
        rivers = self.source(parameters, "RIVERS", context)
        crs = metric_crs(rivers.sourceCrs(), rivers.sourceExtent(), context)
        measure, fixed = measurer(crs, context), self.optional_number(parameters, "WIDTH", context)
        field = self.parameterAsString(parameters, "FIELD", context)
        classes = width_classes(self.parameterAsString(parameters, "CLASSES", context))
        if classes and not field:
            raise ValueError("Choose the field that the width classes refer to.")
        if fixed is None and not field:
            raise ValueError("Enter a width, or choose the field that holds it. The right width depends on the rules "
                             "of your country.")
        groups, without = {}, 0
        for n, f in enumerate(features(rivers, crs, context, [field] if field else [])):
            step(Span(feedback, 0, 40), n, rivers.featureCount())
            width = number(f[field]) if field else None
            if classes and width is not None:
                width = next((metres for low, metres in reversed(classes) if width >= low), None)
            width = fixed if width is None else width
            if width is None:
                without += 1
            elif width > 0 and f.hasGeometry():
                groups.setdefault(width, []).append(f.geometry().makeValid().buffer(width, 8))
        if without:
            feedback.pushWarning(f"{without} river(s) have no width and are left out.")
        if not groups:
            raise ValueError("No river has a width, so there are no zones.")
        sink, dest = self.sink(parameters, "ZONES", context, [("buffer_m", float), ("area_ha", float)],
                               Qgis.WkbType.MultiPolygon, crs)
        whole, sizes = QgsGeometry(), []
        # shortcut: two overlays per width, sort the widths into classes when a layer has hundreds of different ones
        for n, width in enumerate(sorted(groups, reverse=True)):
            step(Span(feedback, 40, 70), n, len(groups))
            zone = QgsGeometry.unaryUnion(groups[width])
            own = polygon_part(zone if whole.isNull() else zone.difference(whole))
            whole = zone if whole.isNull() else whole.combine(zone)
            if own is not None:
                sizes.append((width, measure.measureArea(own) / 10000))
                add_feature(sink, own, [width, round(sizes[-1][1], 4)])
                feedback.pushInfo(f"Zone of {width:g} m: {sizes[-1][1]:,.2f} ha")
        self.style(context, dest, lambda layer: single(layer, "#1e88e5"))
        report = Report(self.TITLE, rivers.sourceName())
        report.heading("Zones")
        report.table(["Width (m)", "Area (ha)"], sizes)
        conflicts = self._conflicts(parameters, context, crs, whole, report, Span(feedback, 70, 100))
        report.text("Check the width, and where it is measured from, against the rule in force in your area.",
                    note=True)
        return self.results(parameters, context, report, ZONES=dest, CONFLICTS=conflicts)

    def _conflicts(self, parameters, context, crs, whole, report, feedback):
        plan = self.source(parameters, "PLAN", context, optional=True)
        if plan is None:
            return None
        measure, dest, rows = measurer(crs, context), None, []
        if parameters.get("CONFLICTS"):
            sink, dest = self.layer_sink(parameters, "CONFLICTS", context, plan, [
                ("block_ha", float), ("inside_ha", float), ("inside_pct", float)], crs)
        zone = QgsGeometry.createGeometryEngine(whole.constGet())
        zone.prepareGeometry()
        name = plan.fields().indexOf(self.parameterAsString(parameters, "NAME", context))
        for n, (attributes, shape) in enumerate(shapes_of(plan, crs, context)):
            step(feedback, n, plan.featureCount())
            shape = shape.makeValid()  # the overlay of a polygon that crosses itself fails without a word
            part = polygon_part(shape.intersection(whole)) if zone.intersects(shape.constGet()) else None
            if part is None:
                continue
            block, inside = measure.measureArea(shape) / 10000, measure.measureArea(part) / 10000
            share = 100 * inside / block
            rows.append([text(attributes[name]) if name >= 0 else str(n + 1), block, inside, share, part])
            if dest:
                add_feature(sink, part, [*attributes, round(block, 4), round(inside, 4), round(share, 2)])
        # Areas of the plan may overlap each other; the total counts every place once.
        total = measure.measureArea(QgsGeometry.unaryUnion([r[4] for r in rows])) / 10000 if rows else 0.0
        feedback.pushInfo(f"Plan inside the zones: {total:,.2f} ha in {len(rows)} area(s)")
        report.heading("Plan inside the zones")
        report.facts([("Areas that reach into a zone", len(rows)), ("Total inside (ha), overlaps counted once", total)])
        if rows:
            rows.sort(key=lambda r: -r[2])
            report.table(["Name", "Area (ha)", "Inside (ha)", "Inside (%)"], [r[:4] for r in rows[:LISTED]])
        if len(rows) > LISTED:
            report.text(f"The {LISTED} largest of {len(rows)} areas. The layer has them all.")
        self.style(context, dest, lambda layer: single(layer, "#e53935"))
        return dest


# ---- earthwork and erosion

class CutFill(_Terrain):
    NAME = "cutfill"
    TITLE = "Cut and fill volume"
    ICON = "/mIconSurfaceElevationFillAbove.svg"
    TAGS = "volume,earthwork,excavation,stockpile,dem of difference,road,galian,timbunan,volume tanah,stok"
    HELP = ("Earth volume between two surfaces, for example before and after a road was built, or between a surface "
            "and a level, for example a stockpile or a planned landing.\n\n"
            "Cut is what lies above the second surface or the level, fill is what is missing below it, and net is fill "
            "minus cut. The volume of a stockpile on a level is its cut.\n\n"
            "Small differences are noise. Ignore those below 1.96 times the square root of the sum of both squared "
            "height errors (Brasington et al. 2003; Wheaton et al. 2010). A shift of a whole survey matters more "
            "(Anderson 2019), so the report shows what 1 cm changes.\n\n"
            "Limits: both surfaces need the same height reference; compare them on ground that did not change. In a "
            "surface model, plants and machines count as earth.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_dem("BEFORE", "Surface before (DEM)")
        self.add_raster("AFTER", "Surface after (DEM)", optional=True)
        self.add_number("LEVEL", "Or a level instead of the second surface (m)", None, optional=True)
        self.add_source("AREAS", "Areas to measure", POLYGON, optional=True,
                        help="Each polygon gets its own volumes. Empty measures the whole model.")
        self.add_number("LOD", "Ignore height differences smaller than (m)", 0.0, 0, 100)
        self.add_raster_out("DIFFERENCE", "Height difference (m)", optional=True)
        self.add_sink("VOLUMES", "Volume per area", POLYGON, optional=True)
        self.add_report()

    def compute(self, parameters, context, feedback):
        raster, unit, crs = self.dem(parameters, context, feedback, "BEFORE")
        path = self.raster_path(parameters, "AFTER", context, optional=True)
        level = self.optional_number(parameters, "LEVEL", context)
        limit = self.parameterAsDouble(parameters, "LOD", context)
        if (path is None) == (level is None):
            raise ValueError("Choose a second surface or enter a level, one of the two.")
        after = after_unit = None
        if path:
            after = terrain.on_grid(raster, path)
            after_unit = self.unit(terrain.open_dem(path), parameters, context, feedback)
        source = self.source(parameters, "AREAS", context, optional=True)
        shapes = shapes_of(source, crs, context)
        difference = self.parameterAsOutputLayer(parameters, "DIFFERENCE", context)
        total, inside = terrain.cut_fill(raster, unit, after, after_unit, level, limit, row_ha(raster, crs, context),
                                         wkbs(shapes), difference, feedback)
        if source is not None:
            total = inside.sum(axis=0)
        if not total[2]:
            raise ValueError("The surfaces and areas have no cell in common.")
        volumes, rows, gt = None, [], raster.gt
        box = QgsRectangle(gt[0], gt[3] + raster.height * gt[5], gt[0] + raster.width * gt[1], gt[3])
        if source is not None and parameters.get("VOLUMES"):
            sink, volumes = self.layer_sink(parameters, "VOLUMES", context, source, [
                (name, float) for name in ("cut_m3", "fill_m3", "net_m3", "changed_m2", "data_pct")], crs)
        for n, ((attributes, shape), (cut, fill, compared, changed, _, area)) in enumerate(zip(shapes, inside)):
            valid = shape.makeValid()  # a polygon that crosses itself can have an area of 0
            share = 100 * compared / area * valid.clipped(box).area() / valid.area() if area else 0.0
            rows.append([n + 1, cut, fill, fill - cut, changed, share])
            if volumes:
                add_feature(sink, shape, [*attributes, *(round(v, 2) for v in rows[-1][1:])])
        low = [str(r[0]) for r in rows if r[5] < 99]
        if low:
            feedback.pushWarning(f"{len(low)} area(s) are partly without data, so their volumes are incomplete: number "
                                 + ", ".join(low[:10]) + (", ..." if len(low) > 10 else ""))
        cut, fill, compared, changed, plain, _ = (float(v) for v in total)
        feedback.pushInfo(f"Cut {cut:,.1f} m3, fill {fill:,.1f} m3, net {fill - cut:,.1f} m3 on {changed:,.1f} m2")
        self.style(context, volumes, lambda layer: single(layer, "#1f7a4d"))
        near, far = limit or 0.001, max(limit * 2, 0.5)
        self.style(context, difference, blend((-far, -near, 0, near, far),
                                              ("#b2182b", "#fddbc7", "#ffffff", "#d1e5f0", "#2166ac")))
        target = Path(path).name if path else f"the level {level:g} m"
        report = Report(self.TITLE, f"{Path(raster.path).name} to {target}")
        report.facts([("Cut (m3)", cut), ("Fill (m3)", fill), ("Net, fill minus cut (m3)", fill - cut),
                      ("Area compared (m2)", compared), ("Area with a counted change (m2)", changed)])
        if rows:
            report.heading("Per area")
            report.table(["Area", "Cut (m3)", "Fill (m3)", "Net (m3)", "Changed (m2)", "With data (%)"], rows[:LISTED])
        if len(rows) > LISTED:
            report.text(f"The first {LISTED} of {len(rows)} areas. The layer has them all.")
        report.heading("How sure is this?")
        if limit:
            report.text(f"Differences below {limit:g} m are ignored; with them the net volume is {plain:,.1f} m3. If "
                        "every counted height were wrong by this limit in the same direction, the volume would change "
                        f"by {limit * changed:,.1f} m3.")
        report.text("If one survey lies 1 cm too high as a whole, the net volume changes by "
                    f"{compared * 0.01:,.1f} m3. Such a shift does not cancel out: check both surveys on ground that "
                    "did not change.", note=True)
        return self.results(parameters, context, report, DIFFERENCE=difference, VOLUMES=volumes, CUT_M3=cut,
                            FILL_M3=fill, NET_M3=fill - cut)


FACTORS = (("R", "Rainfall erosivity R, MJ mm/(ha h yr)", None), ("K", "Soil erodibility K, t ha h/(ha MJ mm)", None),
           ("C", "Cover factor C (0-1)", None), ("P", "Support practice factor P (0-1)", 1.0))


class ErosionRisk(_Terrain):
    NAME = "erosionrisk"
    TITLE = "Erosion risk (RUSLE screening)"
    ICON = "/histogram.svg"
    TAGS = "erosion,soil loss,rusle,usle,ls factor,erosi,tanah,bahaya erosi,kehilangan tanah"
    HELP = ("Where rain can wash soil away: A = R x K x LS x C x P, in tonnes per hectare and year (RUSLE).\n\n"
            "LS comes from the elevation model: L after Desmet and Govers (1996), S after McCool et al. (1987), as in "
            "USDA Agriculture Handbook 703 (Renard et al. 1997). R, K, C and P are yours, in SI units, as numbers or "
            "rasters. They differ many times over between climates, soils and land covers.\n\n"
            "This is a screening tool: use it to compare places, not to state tonnes. Water takes one way out of "
            "every cell, which draws streaks, so look at areas and not at single cells. The result is sheet and rill "
            "erosion as a mean over many years. It is not valid for gullies, landslides, river banks or single storms. "
            "RUSLE was not tested on long or very steep slopes, so length counts up to 333 m and steepness up to 50 %.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_dem()
        for name, label, default in FACTORS:
            self.add_number(name, label, default, 0, 1 if name in "CP" else 100000, optional=default is None)
        self.add_enum("CLASSES", "Classes", ["FAO 1979: 20, 50, 200 t/ha/yr",
                                             "Indonesia P.32/2009: 15, 60, 180, 480 t/ha/yr"])
        self.add_text("LIMITS", "Own class limits (t/ha/yr)", optional=True,
                      help="Increasing numbers such as 5, 10, 50. Empty uses the classes above.")
        for name, _, _ in FACTORS:
            self.add_raster(f"{name}_RASTER", f"{name} as a raster", optional=True, advanced=True,
                            help="Takes the place of the number.")
        self.add_raster_out("OUTPUT", "Erosion risk classes")
        self.add_raster_out("SOIL_LOSS", "Soil loss (t/ha/yr)", optional=True)
        self.add_raster_out("LS", "LS factor", optional=True, default_on=False)
        self.add_report()

    def compute(self, parameters, context, feedback):
        raster, unit, crs = self.dem(parameters, context, feedback)
        limits, names = class_limits(self.parameterAsString(parameters, "LIMITS", context), terrain.EROSION_CLASSES,
                                     self.parameterAsEnum(parameters, "CLASSES", context))
        rest, facts = 1.0, []
        for name, label, default in FACTORS:
            path = self.raster_path(parameters, f"{name}_RASTER", context, optional=True)
            if path:
                layer = terrain.on_grid(raster, path)
                value = np.where(layer.mask(), layer.read()[0], np.nan)
            else:
                value = (self.parameterAsDouble if default else self.optional_number)(parameters, name, context)
            if value is None:
                raise ValueError(f"Enter a number for {name} or choose a raster for it (advanced settings).")
            if name == "K" and np.nanmax(value) > 0.1:
                feedback.pushWarning("K is above 0.1. Values from the USA must be multiplied by 0.1317 to get SI units "
                                     "(Foster et al. 1981).")
            rest = rest * value
            facts.append((label, Path(path).name if path else value))
        cell_ha = row_ha(raster, crs, context)
        ls = terrain.erosion_ls(raster, unit, cell_ha, feedback)
        loss = ls * rest
        kinds, labels = terrain.classify(loss, limits), class_labels(limits, names, " t/ha/yr")
        colors, share = shades(len(labels)), cell_ha * (loss >= 0)
        if not share.any():
            raise ValueError("The elevation model and the factor rasters have no cell in common.")
        mean = float(np.nansum(loss * share) / share.sum())
        paths = {name: self.save(parameters, name, context, array, raster, style) for name, array, style in (
            ("OUTPUT", kinds, legend(colors, labels)), ("SOIL_LOSS", loss, blend([0, *limits], colors)),
            ("LS", ls, blend((0, 1, 5, 20), SHADES)))}
        report = Report(self.TITLE, Path(raster.path).name)
        report.text("Screening of sheet and rill erosion with RUSLE, as a mean over many years. Not valid for gullies, "
                    "landslides, river banks or single storms. Compare places with it; do not quote the tonnes without "
                    "field measurements.", note=True)
        add_areas(labels, terrain.class_area(kinds, cell_ha, len(labels)), feedback, "Area by soil loss class", report)
        feedback.pushInfo(f"Mean {mean:,.2f} t/ha/yr. This is a screening of sheet and rill erosion only.")
        report.heading("Input")
        report.facts([*facts, ("Mean LS factor", float(np.nansum(ls * share) / share.sum())),
                      ("Mean soil loss (t/ha/yr)", mean), ("Pixel size (m)", raster.px_m)], 3)
        return self.results(parameters, context, report, MEAN_LOSS=mean, **paths)


# ---- roads and profiles

class RoadSuitability(_Terrain):
    NAME = "roadsuitability"
    TITLE = "Forest road suitability"
    ICON = "/algorithms/mAlgorithmRasterCalculator.svg"
    TAGS = "road,route,overlay,suitability,weights,jalan,kesesuaian,trase,jalan hutan,jalan sarad"
    HELP = ("Rates the ground for a new forest road from 0 to 100: the weighted mean of a gentle side slope, the "
            "distance to streams, and the slope position, because ridges drain better than valleys. Ground steeper "
            "than your limit and excluded areas get 0.\n\n"
            "The weights are expert judgement, not a measured law: change them and see what stays good. The limit of "
            "55 % is where FAO (Conservation Guide 13/5) asks for full-bench construction.\n\n"
            "Limits: this shows where to look first. It does not plan a route and knows nothing about soil, rock, "
            "river crossings, landslides or ownership.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_dem()
        self.add_source("STREAMS", "Streams", LINE, optional=True, help="For example from 'Streams and catchments'.")
        self.add_source("EXCLUDE", "Areas without roads", POLYGON, optional=True,
                        help="For example protected areas, villages, river buffer zones or landslides.")
        self.add_number("STEEPEST", "Steepest side slope (%)", 55.0, 1, 200)
        self.add_number("DISTANCE", "Distance to streams that is far enough (m)", 100.0, 1, 100000)
        self.add_number("RADIUS", "Radius for the slope position (m)", 300.0, 1, 100000, advanced=True)
        self.add_number("W_SLOPE", "Weight of the slope", 50.0, 0, 100)
        self.add_number("W_STREAM", "Weight of the distance to streams", 25.0, 0, 100)
        self.add_number("W_POSITION", "Weight of the slope position", 25.0, 0, 100)
        self.add_raster_out("OUTPUT", "Road suitability (0-100)")

    def compute(self, parameters, context, feedback):
        raster, unit, crs = self.dem(parameters, context, feedback)
        hydro.check_size(raster)
        masks = []
        for name in ("STREAMS", "EXCLUDE"):
            shapes = shapes_of(self.source(parameters, name, context, optional=True), crs, context)
            masks.append(rasterize(wkbs(shapes), raster, touched=True) > 0 if shapes else None)
        radius, steepest, far, *weights = (self.parameterAsDouble(parameters, name, context) for name in (
            "RADIUS", "STEEPEST", "DISTANCE", "W_SLOPE", "W_STREAM", "W_POSITION"))
        if masks[0] is None and weights[1]:
            feedback.pushWarning("Without a stream layer the distance to streams is left out of the score.")
            weights[1] = 0
        score = terrain.road_score(raster, unit, *masks, radius, steepest / 100, far, weights, feedback)
        kinds = np.where(np.isnan(score), 0, np.digitize(score, (0, 25, 50, 75), right=True) + 1)
        add_areas(("Score 0, unsuitable", "Score to 25", "Score to 50", "Score to 75", "Score to 100"),
                  terrain.class_area(kinds, row_ha(raster, crs, context), 5), feedback)
        return {"OUTPUT": self.save(parameters, "OUTPUT", context, score, raster, blend((0, 25, 50, 100), SHADES[::-1]))}


def ticks(low, high):
    """About five round numbers between low and high."""
    size = 10 ** math.floor(math.log10((high - low) / 5))
    size *= next(f for f in (1, 2, 5, 10) if (high - low) / 5 <= size * f * 1.0001)
    return [i * size for i in range(math.ceil(low / size - 1e-9), math.floor(high / size + 1e-9) + 1)]


class _ProfileReport(Report):
    def profile(self, distance, height, title, every):
        """Line chart of height over distance in metres. NaN heights leave a gap; every nth point shows its numbers."""
        known = ~np.isnan(height)
        low, high = float(height[known].min()), float(height[known].max())
        margin = max((high - low) * 0.08, 0.5)
        low, high, end = low - margin, high + margin, float(distance[-1])
        x, y = (lambda v: 64 + 640 * v / end), (lambda v: 220 - 208 * (v - low) / (high - low))
        out = ['<path d="M64 12V220H704" fill=none style="stroke:var(--line)"/>']
        out += [f"<text x={x(v):.1f} y=236 text-anchor=middle>{v:,g}</text>" for v in ticks(0, end)]
        out += [f"<text x=56 y={y(v) + 4:.1f} text-anchor=end>{v:,g}</text>" for v in ticks(low, high)]
        out.append("<text x=384 y=256 text-anchor=middle>Distance along the line (m)</text>"
                   '<text transform="translate(12 116)rotate(-90)" text-anchor=middle>Height (m)</text>')
        for run in np.ma.clump_unmasked(np.ma.masked_invalid(height)):
            points = " ".join(f"{x(d):.1f},{y(h):.1f}" for d, h in zip(distance[run], height[run]))
            out.append(f'<polyline points="{points}" fill=none stroke-width=2 style="stroke:var(--bar)"/>')
        out += [f"<circle cx={x(d):.1f} cy={y(h):.1f} r=5 fill=transparent><title>{fmt(float(d), 1)} m: "
                f"{fmt(float(h), 2)} m</title></circle>"
                for d, h in zip(distance[known][::every], height[known][::every])]
        times = 208 / (high - low) * end / 640
        self._parts.append(f'<svg role=img aria-label="{escape(title)}" width=720 height=262 viewBox="0 0 720 262">'
                           f"{''.join(out)}</svg><p class=soft>Heights are drawn {times:,.1f} times larger than "
                           "distances.</p>")


class ElevationProfile(_Terrain):
    NAME = "elevationprofile"
    TITLE = "Elevation profile along lines"
    ICON = "/mActionElevationProfile.svg"
    TAGS = "profile,cross section,longitudinal,gradient,road,chart,profil,potongan memanjang,kemiringan,jalan"
    HELP = ("Heights along lines such as road alignments, from one or more elevation models: points with distance, "
            "height and slope, and a report with a chart and a table for every line.\n\n"
            "Heights are interpolated between the four nearest pixels. The slope is that of the segment before a "
            "point, positive uphill. Distances are measured on the ellipsoid.\n\n"
            "Limits: a short step shows the noise of the model as steep segments. For road gradients, choose a step of "
            "several pixels.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("LINES", "Lines", LINE)
        self._add(QgsProcessingParameterMultipleLayers("DEMS", tr("Elevation models (DEM)"),
                                                       Qgis.ProcessingSourceType.Raster), "", False)
        self.add_number("STEP", "Distance between points (m)", None, 0.01, 100000, optional=True,
                        help="Empty gives about 200 points per line, but never closer than one pixel.")
        self.add_dem_settings()
        self.add_sink("OUTPUT", "Profile points", POINT)
        self.add_report()

    def compute(self, parameters, context, feedback):
        lines, wanted = self.source(parameters, "LINES", context), self.optional_number(parameters, "STEP", context)
        crs, models = metric_crs(lines.sourceCrs(), lines.sourceExtent(), context), []
        for layer in self.parameterAsLayerList(parameters, "DEMS", context):
            raster, unit, own = self.dem({**parameters, "DEMS": layer}, context, feedback, "DEMS")
            models.append((layer.name(), raster, unit, QgsCoordinateTransform(crs, own, context.transformContext())))
        finest, measure = min(raster.px_m for _, raster, _, _ in models), measurer(crs, context)
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("line_id", int), ("part", int), ("dem", str), ("dist_m", float), ("elev_m", float), ("slope_pct", float)],
            Qgis.WkbType.Point, crs)
        report, charts, empty = _ProfileReport(self.TITLE, lines.sourceName()), 0, 0
        for n, f in enumerate(features(lines, crs, context, [])):
            step(feedback, n, lines.featureCount())
            for part, line in enumerate(f.geometry().asGeometryCollection()):
                length = measure.measureLength(line)
                if not length:
                    continue
                xy = np.array([(p.x(), p.y()) for p in line.asPolyline()])
                along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))])
                at = np.linspace(0, 1, 1 + max(1, round(length / (wanted or max(length / 200, finest)))))
                points = [QgsPointXY(*p) for p in zip(*(np.interp(at * along[-1], along, v) for v in xy.T))]
                distance = at * length
                for name, raster, unit, transform in models:
                    there = [transform.transform(p) for p in points]
                    height = terrain.sample(raster, unit, [p.x() for p in there], [p.y() for p in there])
                    slope = np.concatenate([[np.nan], 100 * np.diff(height) / np.diff(distance)])
                    for p, d, h, s in zip(points, distance, height, slope):
                        add_feature(sink, QgsGeometry.fromPointXY(p), [
                            f.id(), part + 1, name, round(d, 2), number(round(h, 3)), number(round(s, 2))])
                    if np.isnan(height).all():
                        empty += 1
                        continue
                    charts += 1
                    if charts <= 50:
                        self._chart(report, f"Line {f.id()}" + (f", part {part + 1}" if part else "") + f": {name}",
                                    distance, height, slope)
        if empty:
            feedback.pushWarning(f"{empty} line(s) lie outside the elevation model.")
        if charts > 50:
            report.text(f"The first 50 of {charts} profiles. The point layer has them all.")
        self.style(context, dest, lambda layer: single(layer, "#1f7a4d", 1.6))
        return self.results(parameters, context, report, OUTPUT=dest)

    @staticmethod
    def _chart(report, title, distance, height, slope):
        every, rise = math.ceil(len(distance) / LISTED), np.diff(height)
        report.heading(title)
        report.profile(distance, height, title, every)
        report.facts([("Length (m)", float(distance[-1])), ("Lowest (m)", float(np.nanmin(height))),
                      ("Highest (m)", float(np.nanmax(height))), ("Climb (m)", float(rise[rise > 0].sum())),
                      ("Descent (m)", float(-rise[rise < 0].sum())),
                      ("Steepest segment (%)", float(np.abs(slope[~np.isnan(slope)]).max(initial=0)))])
        report.table(["Distance (m)", "Height (m)", "Slope (%)"],
                     [[float(v) for v in row] for row in np.column_stack([distance, height, slope])[::every]])
        if every > 1:
            report.text(f"Every {every}th point. The point layer has them all.")


ALGORITHMS = [SlopeClasses, Landforms, Watershed, RiparianBuffer, CutFill, ErosionRisk, RoadSuitability,
              ElevationProfile]
