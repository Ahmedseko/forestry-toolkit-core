"""Checks of a vector layer: one full check, overlaps and gaps, slivers, nodes, and a preview of repaired geometry."""
import math
from collections import Counter

import numpy as np
from qgis.analysis import QgsInternalGeometrySnapper
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsFeatureRequest,
                       QgsGeometry, QgsPointXY, QgsProcessingUtils, QgsRectangle, QgsSpatialIndex, QgsWkbTypes)
from qgis.PyQt.QtGui import QTransform

from ..core import quality
from ..core.common import step
from ..core.report import Report
from .base import (LINE, POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, make_fields, measurer, metric_crs, text)
from .styles import categories

SEVERITY = {
    "no CRS": "error", "wrong CRS": "error", "outside CRS area": "warning", "no geometry": "error",
    "broken coordinates": "error", "invalid geometry": "error", "duplicate geometry": "warning",
    "duplicate ID": "error", "empty field": "error", "far away": "warning", "small part": "warning",
    "multipart": "note",
    "near miss": "error", "crossing": "error", "unsnapped vertex": "warning", "missing vertex": "warning",
    "open end": "note"}
COLORS = {"error": "#e53935", "warning": "#fb8c00", "note": "#1e88e5"}


def raw(source, feedback):
    """Features as they are, with progress. By default Processing stops at the first invalid geometry."""
    request, flag = QgsFeatureRequest(), Qgis.ProcessingFeatureSourceFlag.SkipGeometryValidityChecks
    for i, f in enumerate(source.getFeatures(request, flag)):
        if i % 500 == 0:
            step(feedback, i, source.featureCount())
        yield f


def metres_per_unit(crs, centre, context):
    """
    Size of one map unit in metres, (x, y), around `centre`.

    These tools scale coordinates and do not reproject them: a straight edge of 1 km between two reprojected points can
    pass 2 cm beside a vertex that lies on it, and that would look like a gap.
    """
    if metric_crs(crs, QgsRectangle(centre, centre), context) == crs:
        return 1.0, 1.0
    measure, unit = measurer(crs, context), 0.001 if crs.isGeographic() else 100.0
    return tuple(measure.measureLine(centre, QgsPointXY(centre.x() + dx, centre.y() + dy)) / unit
                 for dx, dy in ((unit, 0), (0, unit)))


def polygon_parts(geometry):
    return [part for part in geometry.asGeometryCollection() if part.type() == Qgis.GeometryType.Polygon]


def crs_problem(crs, x, y, context):
    """(issue, message) when the coordinates in the middle of a layer do not fit its CRS, else None."""
    degrees, place, name = abs(x) <= 180 and abs(y) <= 90, f"{x:.7g}, {y:.7g}", crs.userFriendlyIdentifier()
    if not crs.isValid():
        return "no CRS", (f"The layer has no coordinate reference system. Its coordinates ({place}) look like " +
                          ("degrees, probably EPSG:4326." if degrees else "metres, for example of a UTM zone."))
    if crs.isGeographic() and not degrees:
        swapped = abs(x) <= 90 and abs(y) <= 180
        return "wrong CRS", (f"{name} uses degrees, but the coordinates ({place}) " +
                             ("have longitude and latitude swapped." if swapped else "look like metres."))
    if degrees and not crs.isGeographic():
        return "wrong CRS", f"{name} does not use degrees, but the coordinates ({place}) look like degrees."
    area, wgs84 = crs.bounds(), QgsCoordinateReferenceSystem("EPSG:4326")
    try:
        point = QgsCoordinateTransform(crs, wgs84, context.transformContext()).transform(QgsPointXY(x, y))
    except QgsCsException:
        return "wrong CRS", f"The coordinates ({place}) do not exist in {name}."
    away = max(area.xMinimum() - point.x(), point.x() - area.xMaximum(),
               area.yMinimum() - point.y(), point.y() - area.yMaximum())
    if not area.isEmpty() and away > 1:  # one degree: a zone is often used a little beyond its edge
        return "outside CRS area", (f"The layer lies {away:.0f}° outside the area for which {name} is made. Distances "
                                    "are distorted there, or the CRS is wrong.")
    return None


class _Quality(ForestryAlgorithm):
    GROUP = "quality"

    def write_issues(self, parameters, context, name, fields, rows, wkb_type, crs):
        """Issue layer coloured by severity, worst first. rows: (point or None, attributes with the severity)."""
        place = [n for n, _ in fields].index("severity")
        sink, dest = self.sink(parameters, name, context, fields, wkb_type, crs)
        for point, row in sorted(rows, key=lambda r: list(COLORS).index(r[1][place])):
            add_feature(sink, None if point is None else QgsGeometry.fromPointXY(point), row)
        self.style(context, dest, lambda layer: categories(layer, "severity", COLORS))
        return dest


class LayerCheck(_Quality):
    NAME = "layercheck"
    TITLE = "Check a layer"
    ICON = "/algorithms/mAlgorithmCheckGeometry.svg"
    TAGS = "quality,validity,crs,duplicate,null,empty,outlier,attribute,periksa,kualitas,data ganda,kosong,rusak"
    HELP = ("Checks one layer in one run and says clearly whether it is ready to use. Every finding becomes a point "
            "with the feature id, the problem and how serious it is, and a summary goes to an HTML report. The layer "
            "itself is not changed.\n\n"
            "Errors: no or wrong CRS (for example degrees in a CRS with metres), features without a shape, invalid "
            "shapes with the reason and place, an ID that is used twice, empty required fields.\n"
            "Warnings: a CRS that is made for another part of the world, the same shape twice, features far away from "
            "all others, very small parts.\n"
            "Notes: features that consist of several parts.\n\n"
            "Far away means beyond the far-out fence of Tukey (1977), measured from the middle of the layer. The "
            "report also shows how complete each attribute field is.\n\n"
            "A layer without problems here can still be wrong: overlaps, gaps and lines that do not meet have their "
            "own tools, and no tool can see that a boundary was drawn in the wrong place.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Layer to check", TABLE)
        self.add_field("ID_FIELD", "ID field, must be filled in and unique", "INPUT", optional=True)
        self.add_field("REQUIRED", "Fields that must be filled in", "INPUT", optional=True, multiple=True)
        self.add_number("SMALL", "Smallest part: area of a polygon (m²) or length of a line (m)", 1.0, 0)
        self.add_sink("OUTPUT", "Issues", TABLE)
        self.add_file_out("REPORT", "Report", "HTML (*.html)")

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs, fields, wkb = source.sourceCrs(), source.fields(), source.wkbType()
        spatial, kind = wkb != Qgis.WkbType.NoGeometry, QgsWkbTypes.geometryType(wkb)
        key = fields.lookupField(self.parameterAsString(parameters, "ID_FIELD", context))
        required = {fields.lookupField(n) for n in self.parameterAsStrings(parameters, "REQUIRED", context)} | {key}
        smallest, measure = self.parameterAsDouble(parameters, "SMALL", context), measurer(crs, context)
        size, unit = (measure.measureArea, "m²") if kind == Qgis.GeometryType.Polygon else (measure.measureLength, "m")
        issues, small, places, count = [], [], [], 0  # issues: (feature id or None, type, message, point or None)
        filled, ids, shapes = [0] * len(fields), {}, {}
        for f in raw(source, feedback):
            count += 1
            shape, point = f.geometry(), None
            if spatial and shape.isEmpty():
                issues.append((f.id(), "no geometry", "The feature has no shape.", None))
            elif spatial and not (shape.boundingBox().isFinite() and math.isfinite(shape.length())):
                issues.append((f.id(), "broken coordinates", "A coordinate is not a number.", None))
            elif spatial:
                point = shape.boundingBox().center()
                places.append((f.id(), point.x(), point.y()))
                errors = shape.validateGeometry(Qgis.GeometryValidationEngine.Geos)
                issues += [(f.id(), "invalid geometry", e.what(), e.where() if e.hasWhere() else point) for e in errors]
                same = QgsGeometry(shape)
                same.convertToMultiType()
                same.normalize()  # the same start and direction, so equal shapes get equal bytes
                first = shapes.setdefault(hash(same.asWkb().data()), f.id())
                if first != f.id():
                    issues.append((f.id(), "duplicate geometry", f"Same shape as feature {first}.", point))
                parts = shape.asGeometryCollection()
                if len(parts) > 1:
                    issues.append((f.id(), "multipart", f"{len(parts)} parts", point))
                if kind != Qgis.GeometryType.Point and not errors:  # an invalid shape has no reliable size
                    small += [(f.id(), "small part", f"{size(p):.3g} {unit}", p.boundingBox().center())
                              for p in parts if size(p) < smallest]
            for i, value in enumerate(f.attributes()):
                value = text(value)
                filled[i] += value != ""
                if i in required and not value:
                    issues.append((f.id(), "empty field", f"'{fields[i].name()}' is empty.", point))
                elif i == key and ids.setdefault(value, f.id()) != f.id():
                    issues.append((f.id(), "duplicate ID", f"'{value}' is also feature {ids[value]}.", point))

        if places:
            xy = np.array([p[1:] for p in places])
            middle = QgsPointXY(*np.median(xy, axis=0).tolist())
            problem = crs_problem(crs, middle.x(), middle.y(), context)
            unit, scale = "map units", (1.0, 1.0)
            if problem:
                issues.append((None, *problem, middle))
            if not problem or problem[0] == "outside CRS area":  # otherwise sizes in metres mean nothing
                unit, scale = "m", metres_per_unit(crs, middle, context)
                issues += small
            far, distance, fence = quality.far_away(xy * scale)
            issues += [(places[i][0], "far away", f"{distance[i]:,.0f} {unit} from the middle of the layer. Beyond "
                        f"{fence:,.0f} {unit} is unusual for this layer.", QgsPointXY(*xy[i].tolist()))
                       for i in np.flatnonzero(far)]

        dest = self.write_issues(parameters, context, "OUTPUT", [
            ("feature", int), ("type", str), ("severity", str), ("message", str)],
            [(point, [i, t, SEVERITY[t], message]) for i, t, message, point in issues],
            Qgis.WkbType.Point if spatial else Qgis.WkbType.NoGeometry, crs)
        found = Counter(SEVERITY[t] for _, t, *_ in issues)
        verdict = ("The layer is empty." if not count else
                   f"Not ready to use. Errors to fix first: {found['error']}" if found["error"] else
                   f"Usable, but look at the warnings first: {found['warning']}" if found["warning"] else
                   "Ready to use: this check found no problems.")
        feedback.pushInfo(verdict)
        report = Report("Layer check", source.sourceName())
        report.text(verdict, note=True)
        report.facts([("Features", count), ("Type", QgsWkbTypes.displayString(wkb)),
                      ("CRS", crs.userFriendlyIdentifier() if crs.isValid() else "none"),
                      *((name.capitalize() + "s", found[name]) for name in COLORS)])
        if issues:
            report.heading("Issues")
            report.table(("Issue", "Severity", "Count"), [
                (t, SEVERITY[t], n) for t, n in sorted(Counter(i[1] for i in issues).items(),
                                                       key=lambda i: list(SEVERITY).index(i[0]))])
            report.table(("Feature", "Issue", "Message"), [
                ("" if i is None else str(i), t, message)
                for i, t, message, _ in sorted(issues, key=lambda i: list(SEVERITY).index(i[1]))[:200]])
            if len(issues) > 200:
                report.text(f"These are the first 200 of {len(issues)} issues. The issue layer has them all.")
        if count and len(fields):
            report.heading("How complete the attributes are")
            report.table(("Field", "Type", "Filled in", "Empty", "Filled in (%)"), [
                (field.name(), field.typeName(), n, count - n, 100 * n / count) for field, n in zip(fields, filled)], 1)
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        report.save(path, "Forestry Toolkit for QGIS")
        return {"OUTPUT": dest, "REPORT": path, "ERROR_COUNT": found["error"], "WARNING_COUNT": found["warning"],
                "NOTE_COUNT": found["note"]}


class OverlapsGaps(_Quality):
    NAME = "overlapsgaps"
    TITLE = "Overlaps and gaps between polygons"
    ICON = "/algorithms/mAlgorithmIntersect.svg"
    TAGS = "topology,overlap,gap,sliver,boundary,parcel,block,tumpang tindih,celah,batas,persil,topologi"
    HELP = ("Finds places where two polygons of a layer cover the same ground, and narrow openings between "
            "neighbours, also those that are open at one end. Each place becomes a polygon with its area on the "
            "ellipsoid and the polygons it lies between.\n\n"
            "An opening counts as a gap when it is narrower than the given width and touches at least two polygons. "
            "Wider openings are taken as intended, such as a road or a river.\n\n"
            "Areas below the minimum are rounding noise and are left out. Invalid polygons are repaired in memory for "
            "this check only; the layer is not changed.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Polygons", POLYGON)
        self.add_field("ID_FIELD", "Name field for the result", "INPUT", optional=True,
                       help="Empty uses the feature id.")
        self.add_number("MIN_AREA", "Smallest overlap or gap (m²)", 0.1, 0)
        self.add_number("MAX_GAP", "Widest gap (m)", 2.0, 0, help="0 looks for overlaps only.")
        self.add_sink("OUTPUT", "Overlaps and gaps", POLYGON)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs, extent = source.sourceCrs(), source.sourceExtent()
        smallest, widest = (self.parameterAsDouble(parameters, n, context) for n in ("MIN_AREA", "MAX_GAP"))
        field = self.parameterAsString(parameters, "ID_FIELD", context)
        centre = extent.center()
        sx, sy = (1.0, 1.0) if extent.isNull() else metres_per_unit(crs, centre, context)
        # Metres from the centre of the layer: GEOS may round a buffer to 12 digits, which is 0.1 mm at x = 12 000 000.
        plane = QTransform(sx, 0, 0, sy, -sx * centre.x(), -sy * centre.y())
        shapes, names, index, repaired = [], [], QgsSpatialIndex(), 0
        for f in raw(source, feedback):
            shape = f.geometry()
            if shape.isEmpty():
                continue
            shape.transform(plane)
            if not shape.isGeosValid():
                shape, repaired = shape.makeValid(Qgis.MakeValidMethod.Structure, False), repaired + 1
            index.addFeature(len(shapes), shape.boundingBox())
            shapes.append(shape)
            names.append(text(f[field]) if field else str(f.id()))
        if repaired:
            feedback.pushWarning(f"Invalid polygons, repaired for this check only: {repaired}. 'Check a layer' shows "
                                 "where they are.")

        def real(p):  # rounding leaves openings of some nanometres along whole borders
            return p.area() >= max(smallest, quality.TOUCH * p.length())

        found = []  # (kind, polygon, indices of the polygons it lies between)
        for i, shape in enumerate(shapes):
            if i % 100 == 0:
                step(feedback, i, len(shapes))
            box = shape.boundingBox()
            for j in index.intersects(box):
                # Neighbours that only share a border are the usual case: their boxes hardly overlap.
                if j > i and box.intersect(shapes[j].boundingBox()).area() >= smallest:
                    found += [("overlap", p, (i, j)) for p in polygon_parts(shape.intersection(shapes[j])) if real(p)]
        if widest > 0 and shapes:
            # Everything grown and shrunk again fills what is narrower than the width. Sharp corners (mitre) come back
            # as they were, down to 11 degrees; round ones would leave a crumb in every corner.
            whole = QgsGeometry.unaryUnion(shapes)
            corner = 8, Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter, 10.0
            closed = whole.buffer(widest / 2, *corner).buffer(-widest / 2, *corner)
            if closed.isEmpty():
                raise ValueError(f"The gaps could not be computed: {whole.lastError() or closed.lastError()}")
            for p in polygon_parts(closed.difference(whole)):
                if real(p):
                    near = [j for j in index.intersects(p.boundingBox().buffered(0.01))
                            if p.distance(shapes[j]) < 0.001]
                    if len(near) > 1:
                        found.append(("gap", p, sorted(near)))
        sink, dest = self.sink(parameters, "OUTPUT", context, [("kind", str), ("area_m2", float), ("ids", str)],
                               Qgis.WkbType.Polygon, crs)
        measure, total = measurer(crs, context), {"overlap": [0, 0.0], "gap": [0, 0.0]}
        for kind, shape, between in found:
            shape.transform(plane.inverted()[0])
            area, more = measure.measureArea(shape), " ..." if len(between) > 20 else ""
            add_feature(sink, shape, [kind, round(area, 3), ", ".join(names[k] for k in between[:20]) + more])
            total[kind][0] += 1
            total[kind][1] += area
        for kind, (n, area) in total.items():
            feedback.pushInfo(f"{kind.capitalize()}s: {n}, together {area:,.2f} m²")
        self.style(context, dest, lambda layer: categories(layer, "kind", {"overlap": "#e53935", "gap": "#1e88e5"}))
        return {"OUTPUT": dest, "OVERLAP_COUNT": total["overlap"][0], "GAP_COUNT": total["gap"][0],
                "OVERLAP_M2": total["overlap"][1], "GAP_M2": total["gap"][1]}


class Slivers(_Quality):
    NAME = "slivers"
    TITLE = "Find sliver polygons"
    ICON = "/algorithms/mAlgorithmDissolve.svg"
    TAGS = "sliver,fragment,thin,small,overlay,clip,intersect,serpihan,poligon kecil,sisa"
    HELP = ("Finds small and thin leftovers, such as those of an intersection or a clip, among the parts of a polygon "
            "layer. It needs no sizes from you: the median part of the same layer is the measure.\n\n"
            "A part is small when its area is below a share of the median area, and thin when its thinness is below a "
            "share of the median thinness. Thinness is the isoperimetric quotient 4 x pi x area / perimeter²: 1 for a "
            "circle, 0.79 for a square, close to 0 for a strip. The result also has the mean width (2 x area / "
            "perimeter).\n\n"
            "Real small or long features, such as ponds and roads, are flagged too, so look before you delete. In a "
            "layer where most parts are slivers, the median itself is a sliver and nothing is found.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Polygons", POLYGON)
        self.add_number("SMALL", "Small: area below this share of the median (0-1)", 0.1, 0, 1)
        self.add_number("THIN", "Thin: thinness below this share of the median (0-1)", 0.5, 0, 1)
        self.add_sink("OUTPUT", "Slivers", POLYGON)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs, measure = source.sourceCrs(), measurer(source.sourceCrs(), context)
        parts = [(f.id(), n, part) for f in raw(source, feedback)
                 for n, part in enumerate(f.geometry().asGeometryCollection(), 1)]
        single = QgsWkbTypes.singleType(source.wkbType())
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("feature", int), ("part", int), ("area_m2", float), ("width_m", float), ("thinness", float),
            ("reason", str)], single, crs)
        count = 0
        if parts:
            areas, borders = ([f(p) for *_, p in parts] for f in (measure.measureArea, measure.measurePerimeter))
            small, thin, limits = quality.slivers(areas, borders, *(
                self.parameterAsDouble(parameters, n, context) for n in ("SMALL", "THIN")))
            for (i, n, part), area, border, is_small, is_thin in zip(parts, areas, borders, small, thin):
                if is_small or is_thin:
                    reason = "small and thin" if is_small and is_thin else "small" if is_small else "thin"
                    add_feature(sink, part, [i, n, round(area, 3), round(2 * area / max(border, 1e-9), 3),
                                             round(quality.thinness(area, border), 4), reason])
                    count += 1
            feedback.pushInfo(f"Median part: {limits['median_area']:,.2f} m², thinness {limits['median_thinness']:.2f}")
            feedback.pushInfo(f"Limits: {limits['area']:,.2f} m², thinness {limits['thinness']:.2f}")
        feedback.pushInfo(f"Slivers: {count} of {len(parts)} parts")
        self.style(context, dest, lambda layer: categories(layer, "reason", {
            "small": "#fb8c00", "thin": "#8e24aa", "small and thin": "#e53935"}))
        return {"OUTPUT": dest, "COUNT": count}


class NodeCheck(_Quality):
    NAME = "nodecheck"
    TITLE = "Lines and borders that do not meet"
    ICON = "/algorithms/mAlgorithmLineIntersections.svg"
    TAGS = "topology,dangle,undershoot,overshoot,snap,node,network,road,river,simpul,menggantung,jalan,sungai,topologi"
    HELP = ("Checks how the lines of a network, or the borders of polygons, meet. Run it before routing, before you "
            "build polygons from lines and before you calculate areas of neighbouring blocks.\n\n"
            "Errors: a line end that stops just short of another line or runs just past it (near miss), and lines "
            "that cross where neither has a vertex (crossing; a bridge is correct like that).\n"
            "Warnings: a vertex close to a neighbour but not on it (unsnapped vertex), and a vertex on another line "
            "that has no vertex there (missing vertex).\n"
            "Notes: line ends that touch nothing (open end). At the end of a road or river that is normal.\n\n"
            "Distances are measured in metres in any CRS. Choose a tolerance below the shortest real distance between "
            "two vertices, or correct details are reported too.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Lines or polygons", [LINE, POLYGON])
        self.add_number("TOLERANCE", "Tolerance (m)", 0.5, 0.001, 1000)
        self.add_sink("OUTPUT", "Node issues", POINT)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs, extent = source.sourceCrs(), source.sourceExtent()
        scale = (1.0, 1.0) if extent.isNull() else metres_per_unit(crs, extent.center(), context)
        polygons = QgsWkbTypes.geometryType(source.wkbType()) == Qgis.GeometryType.Polygon
        lines, owners = [], []
        for f in raw(source, feedback):
            shape = f.geometry()
            if shape.isEmpty():
                continue
            shape.convertToMultiType()
            for path in [ring for p in shape.asMultiPolygon() for ring in p] if polygons else shape.asMultiPolyline():
                lines.append(np.array([(p.x(), p.y()) for p in path]) * scale)
                owners.append(f.id())
        found = quality.check_nodes(lines, owners, [polygons] * len(lines),
                                    self.parameterAsDouble(parameters, "TOLERANCE", context))
        dest = self.write_issues(parameters, context, "OUTPUT", [
            ("feature", int), ("other", int), ("type", str), ("severity", str), ("dist_m", float)],
            [(QgsPointXY(x / scale[0], y / scale[1]),
              [i, other, kind, SEVERITY[kind], None if gap is None else round(float(gap), 4)])
             for kind, x, y, i, other, gap in found], Qgis.WkbType.Point, crs)
        counts = Counter(kind for kind, *_ in found)
        for kind, n in counts.most_common():
            feedback.pushInfo(f"{kind}: {n}")
        if not found:
            feedback.pushInfo("All lines meet as they should.")
        return {"OUTPUT": dest, **{k.upper().replace(" ", "_") + "_COUNT": counts[k] for k in (
            "near miss", "crossing", "unsnapped vertex", "missing vertex", "open end")}}


def cleaned(shape, epsilon):
    """(valid shape without repeated vertices, list of what was done)."""
    done = ["repeated vertices removed"] if shape.removeDuplicateNodes(epsilon) else []
    problems = shape.validateGeometry(Qgis.GeometryValidationEngine.Geos)
    if problems:
        kind, shape = shape.type(), shape.makeValid(Qgis.MakeValidMethod.Structure, False)
        shape.convertGeometryCollectionToSubclass(kind)
        done.append(f"made valid ({problems[0].what()})")
    return shape, done


NO_SIZE = 0.01  # m² or m: below this a shape has no size that a percentage could refer to


class RepairPreview(_Quality):
    NAME = "repairpreview"
    TITLE = "Preview repaired geometry"
    ICON = "/algorithms/mAlgorithmSimplify.svg"
    TAGS = "repair,fix,valid,snap,clean,sliver,topology,perbaiki,geometri,rapikan"
    HELP = ("Proposes repaired shapes as a new layer, so you can compare them with the original before you replace "
            "anything. Every feature is written, with all its attributes, what was changed and the difference in area "
            "or length.\n\n"
            "Steps: repeated vertices are removed, invalid shapes are made valid (rings keep their meaning, GEOS "
            "'structure' method), vertices closer to a neighbour than the tolerance are moved onto it, and on request "
            "very small parts of a feature are removed.\n\n"
            "Features marked 'check' need a look: the size changed by more than 1 %, or no valid shape could be made "
            "and the original was kept. The size of an invalid shape is not reliable, so its difference is not "
            "either. diff_pct is empty when the original has no size at all, as in a bow-tie shape.\n\n"
            "The first of two neighbours stays where it is and the other one moves. Choose a tolerance well below the "
            "smallest real detail.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Lines or polygons", [LINE, POLYGON])
        self.add_number("SNAP", "Move vertices onto neighbours closer than (m)", 0.05, 0, 100, help="0 moves nothing.")
        self.add_number("SMALL", "Remove polygon parts smaller than (m²)", 0.0, 0,
                        help="0 keeps all parts. The last part of a feature is never removed.")
        self.add_sink("OUTPUT", "Repaired preview")

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs, extent, measure = source.sourceCrs(), source.sourceExtent(), measurer(source.sourceCrs(), context)
        snap, smallest = (self.parameterAsDouble(parameters, n, context) for n in ("SNAP", "SMALL"))
        # The larger scale, so in a layer in degrees nothing moves farther than the tolerance in any direction.
        unit = 1.0 if extent.isNull() else max(metres_per_unit(crs, extent.center(), context))
        polygons = QgsWkbTypes.geometryType(source.wkbType()) == Qgis.GeometryType.Polygon
        size, name = (measure.measureArea, "area_m2") if polygons else (measure.measureLength, "length_m")
        snapper = QgsInternalGeometrySnapper(snap / unit)
        sink, dest = self.sink(parameters, "OUTPUT", context, QgsProcessingUtils.combineFields(
            source.fields(), make_fields([("status", str), ("change", str), (name, float), ("diff", float),
                                          ("diff_pct", float)])), QgsWkbTypes.multiType(source.wkbType()), crs)
        total, difference = Counter(), 0.0
        for f in raw(source, feedback):
            old = f.geometry()
            if old.isEmpty():
                add_feature(sink, None, f.attributes() + ["check", "no geometry", None, None, None])
                total["check"] += 1
                continue
            new, done = cleaned(f.geometry(), quality.TOUCH / unit)
            if snap > 0 and not new.isEmpty():
                f.setGeometry(new)
                moved = snapper.snapFeature(f)
                if not moved.constGet().fuzzyEqual(new.constGet(), quality.TOUCH / unit):  # more than rounding
                    new, more = cleaned(moved, quality.TOUCH / unit)
                    done += [f"moved onto a neighbour within {snap:g} m"] + [m for m in more if m not in done]
            if smallest > 0 and polygons:
                parts = new.asGeometryCollection()
                kept = [p for p in parts if measure.measureArea(p) >= smallest]
                if kept and len(kept) < len(parts):
                    new = QgsGeometry.collectGeometry(kept)
                    done.append(f"{len(parts) - len(kept)} small parts removed")
            failed = new.isEmpty()
            if failed:
                new = QgsGeometry(old)
                done.append("not repaired, original kept")
            before, after = size(old), size(new)
            # A bow tie has no size to compare with: a percentage of it would be a huge, meaningless number.
            percent = None
            if before > NO_SIZE:
                percent = round(100 * (after - before) / before, 4)
            else:
                done.append("original has no size, no percentage")
            doubtful = failed or percent is None or abs(percent) > 1
            status = "check" if doubtful else "repaired" if done else "unchanged"
            new.convertToMultiType()
            add_feature(sink, new, f.attributes() + [status, "; ".join(done), round(after, 3), round(after - before, 3),
                                                     percent])
            total[status] += 1
            difference += after - before
        for status in ("unchanged", "repaired", "check"):
            feedback.pushInfo(f"{status}: {total[status]}")
        feedback.pushInfo(f"Total difference: {difference:,.3f} {'m²' if polygons else 'm'}")
        self.style(context, dest, lambda layer: categories(layer, "status", {
            "unchanged": "#9e9e9e", "repaired": "#2e7d32", "check": "#e53935"}))
        return {"OUTPUT": dest, "UNCHANGED_COUNT": total["unchanged"], "REPAIRED_COUNT": total["repaired"],
                "CHECK_COUNT": total["check"]}


ALGORITHMS = [LayerCheck, OverlapsGaps, Slivers, NodeCheck, RepairPreview]
