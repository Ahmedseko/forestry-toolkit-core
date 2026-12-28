"""Forest monitoring: clearings, change between two dates, fragmentation, canopy gaps and canopy cover."""
import math
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from osgeo import gdal
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry,
                       QgsGraduatedSymbolRenderer, QgsPalettedRasterRenderer, QgsPointXY,
                       QgsProcessingParameterMapLayer, QgsProcessingUtils, QgsRasterLayer, QgsRectangle,
                       QgsRendererRange)

from ..core import change, clearing, landscape
from ..core.common import Span, match_points, step
from ..core.raster import Raster, polygonize, rasterize, save
from ..core.report import Report
from ..core.skeleton import smooth
from . import base
from .base import (POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, features, make_fields, measurer, metric_crs,
                   text)
from .styles import categories, raster_classes, single, symbol
from .trees import _FromRaster

LOST, SAME, GAINED = "#c62828", "#9e9e9e", "#2e7d32"
PATTERN = ((landscape.CORE, "#1b5e20", "Core"), (landscape.EDGE, "#ff8f00", "Edge"),
           (landscape.PERFORATION, "#1e88e5", "Perforation"), (landscape.ISLET, "#8e24aa", "Islet"))
PALETTE = ("#e53935", "#1e88e5", "#fdd835", "#8e24aa", "#fb8c00", "#00897b", "#d81b60", "#6d4c41", "#7cb342", "#3949ab",
           "#00acc1", "#c0ca33")


# ---- geometry helpers, also used by the road tools

def valid(geometry):
    return geometry if geometry.isGeosValid() else geometry.makeValid()


def parts_of(geometry):
    """The single polygons of a geometry. Overlays and repairs can also leave points, lines and nested collections."""
    return [p for g in geometry.asGeometryCollection() for p in g.asGeometryCollection()
            if p.type() == Qgis.GeometryType.Polygon]


def checked(geometry, layers):
    """An overlay result. GEOS returns a null geometry when it fails, which would silently count as no area."""
    if geometry.isNull():
        raise ValueError(f"The shapes of {layers} could not be combined: {geometry.lastError() or 'unknown error'}. "
                         "Repair them with 'Fix geometries' first.")
    return geometry


def union_of(source, crs, context):
    """All polygons of a source as one geometry in crs."""
    shapes = [valid(f.geometry()) for f in features(source, crs, context, []) if f.hasGeometry()]
    if not shapes:
        raise ValueError(f"The layer '{source.sourceName()}' has no polygons.")
    return checked(QgsGeometry.unaryUnion(shapes), f"'{source.sourceName()}'")


def shapes_of(array, raster):
    """(value, polygon) of every connected region of an array on the grid of raster."""
    for value, wkb in polygonize(array, raster):
        shape = QgsGeometry()
        shape.fromWkb(wkb)
        yield value, shape


def redrawn(polygon, cell):
    """A polygon that follows the edges of cells, with its outlines redrawn the way a person would digitise them."""
    rings = [[QgsPointXY(x, y) for x, y in smooth([(p.x(), p.y()) for p in ring], cell / 2, 3 * cell)]
             for ring in polygon.asPolygon()]
    return valid(QgsGeometry.fromPolygonXY(rings).simplify(cell / 4))


def crs_of(raster):
    return QgsCoordinateReferenceSystem.fromWkt(raster.wkt)


def shaded(layer, field, limits, colors, unit):
    """One colour for each range of a number field, between limits that grow."""
    layer.setRenderer(QgsGraduatedSymbolRenderer(field, [
        QgsRendererRange(low, high, symbol(layer, color), f"{low:.3g} - {high:.3g} {unit}")
        for low, high, color in zip(limits, limits[1:], colors)]))


class _Monitoring(_FromRaster):
    """Shared by the tools of this group: study area, choice between height model and image, and the report."""

    GROUP = "monitoring"

    def add_area(self, help):  # noqa: A002
        self.add_source("AREA", "Study area", POLYGON, optional=True, help=help)

    def within(self, parameters, context, raster):
        """Mask of the study area on the grid of raster; everything when there is none."""
        area = self.source(parameters, "AREA", context, optional=True)
        if area is None:
            return np.ones((raster.height, raster.width), bool)
        return rasterize([union_of(area, crs_of(raster), context).asWkb()], raster) > 0

    def add_canopy(self, label, height):
        self.add_raster("INPUT", "Canopy height model or orthophoto (RGB)")
        self.add_enum("KIND", "Raster type", ["Canopy height model", "RGB orthophoto"])
        self.add_number("HEIGHT", label, height, 0.01, 100, help="Only for a height model.")

    def add_canopy_settings(self):
        self.add_number("EXG", "Greenness limit for an RGB image (ExG, 0-255 scale)", 18.0, 0, 255, advanced=True,
                        help="Pixels above it are canopy.")
        self.add_number("GSD", "Working pixel size (m)", 0.5, 0, 100, advanced=True,
                        help="Finer rasters are averaged to this size, so that the space between leaves does not "
                             "count.")
        self.add_rgb()

    def canopy(self, parameters, context, feedback):
        """(cover, raster) of core.landscape.canopy with the settings of the user."""
        model = self.parameterAsEnum(parameters, "KIND", context) == 0
        limit = self.parameterAsDouble(parameters, "HEIGHT" if model else "EXG", context)
        gsd = self.parameterAsDouble(parameters, "GSD", context)
        return landscape.canopy(self.raster_path(parameters, "INPUT", context), limit, model, gsd,
                                self.rgb(parameters, context), feedback)

    def add_report(self):
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def save_report(self, parameters, context, report):
        """{"REPORT": path}, or nothing when the user skipped the report."""
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        if not path:
            return {}
        report.save(path, "Forestry Toolkit for QGIS")
        return {"REPORT": path}


class LandClearing(_Monitoring):
    NAME = "landclearing"
    TITLE = "Detect cleared and bare land"
    ICON = "/mActionAddPolygon.svg"
    TAGS = "clearing,deforestation,bare soil,exg,drone,opening,bukaan lahan,lahan terbuka,pembukaan lahan,tanah terbuka"
    HELP = ("Draws cleared and bare land in an RGB orthophoto as polygons with their area. Works offline and needs no "
            "model or GPU.\n\n"
            "Method: land is bare where the excess green index (2G - R - B), averaged over a few metres, is low, "
            "unless the colour is that of water (dark, and at least as blue as red). Narrow strips are dropped, "
            "narrow gaps are closed, and the outline is smoothed like one that is drawn by hand.\n\n"
            "The settings were tuned on one site in Indonesia with images of 1 m, so finer images are averaged to 1 "
            "m. They are not made for satellite images with pixels of several metres.\n\n"
            "Limits: the tool only sees colour. Roads, roofs, dry grass, burnt land and leafless trees also look "
            "bare, and a clearing that is green again is not found. Compare the result with the image before you use "
            "an area. To see what is new, compare two dates with 'Compare areas of two dates'.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Orthophoto (RGB)")
        self.add_number("EXG", "Greenness limit (ExG, 0-255 scale)", clearing.EXG, -100, 255,
                        help="Land below it is bare. Raise it when clearings are missed, lower it when grass or thin "
                             "forest is taken for bare land.")
        self.add_number("MINIMUM", "Smallest area to keep (m²)", 100.0, 0)
        self.add_source("EXCLUDE", "Known areas to skip", POLYGON, optional=True,
                        help="For example older clearings, roads, yards and ponds.")
        self.add_number("RING", "Only next to the known areas: up to (m)", None, 0.1, 100000, optional=True,
                        help="For clearings that grow from an existing edge. Bare land farther away is left out.")
        self.add_number("HOLES", "Fill holes up to (m²)", 2000.0, 0, advanced=True,
                        help="Single trees and shrubs that were left standing inside a clearing.")
        self.add_number("SOIL", "Only fresh soil: minimum brightness (0-255)", None, 0, 255, optional=True,
                        help="Keeps only land that is brighter than this and at least as red as blue. Try 120. Empty "
                             "keeps all bare land.", advanced=True)
        self.add_number("OPEN", "Drop strips narrower than (m)", clearing.OPEN_M, 0, 1000, advanced=True)
        self.add_number("CLOSE", "Close gaps narrower than (m)", clearing.CLOSE_M, 0, 1000, advanced=True)
        self.add_number("GSD", "Working pixel size (m)", 1.0, 0, 100, advanced=True,
                        help="Finer images are averaged to this size. 1 m is what the other settings were tuned on.")
        self.add_rgb()
        self.add_sink("OUTPUT", "Cleared land", POLYGON)

    def compute(self, parameters, context, feedback):
        known = self.source(parameters, "EXCLUDE", context, optional=True)
        ring = self.optional_number(parameters, "RING", context)
        if ring and known is None:
            raise ValueError("'Only next to the known areas' needs a layer with known areas.")
        minimum, holes = (self.parameterAsDouble(parameters, name, context) for name in ("MINIMUM", "HOLES"))
        mask, raster = clearing.bare_ground(
            self.raster_path(parameters, "INPUT", context),
            *(self.parameterAsDouble(parameters, name, context) for name in ("EXG", "OPEN", "CLOSE")),
            self.optional_number(parameters, "SOIL", context), self.parameterAsDouble(parameters, "GSD", context),
            self.rgb(parameters, context), Span(feedback, 0, 70))
        crs = crs_of(raster)
        skip = near = None
        if known is not None:
            skip = union_of(known, crs, context)
        if ring:
            flat = metric_crs(known.sourceCrs(), known.sourceExtent(), context)
            near = union_of(known, flat, context).buffer(ring, 16)
            near.transform(QgsCoordinateTransform(flat, crs, context.transformContext()))
            near = checked(near.difference(skip), "the known areas")
        sink, dest = self.sink(parameters, "OUTPUT", context, [("clear_id", int), ("area_ha", float)],
                               Qgis.WkbType.Polygon, crs)
        measure, cell = measurer(crs, context), abs(raster.gt[1])
        holes *= cell * abs(raster.gt[5]) / (raster.cell_ha * 10000)  # from square metres to square map units
        found, count, total = list(shapes_of(mask, raster)), 0, 0.0
        for n, (_, shape) in enumerate(found):
            step(Span(feedback, 70, 100), n, len(found))
            shape = redrawn(shape.removeInteriorRings(holes), cell)
            if shape.isEmpty():
                continue
            if near is not None:
                shape = checked(shape.intersection(near), "the known areas")
            elif skip is not None:
                shape = checked(shape.difference(skip), "the known areas")
            for part in parts_of(shape):
                area = measure.measureArea(part) / 10000
                if area * 10000 >= minimum:
                    count, total = count + 1, total + area
                    add_feature(sink, part, [count, round(area, 4)])
        feedback.pushInfo(f"Cleared or bare: {count} areas, {total:.4f} ha in total")
        self.style(context, dest, lambda layer: single(layer, "#ff6d00"))
        return {"OUTPUT": dest, "COUNT": count, "AREA_HA": total}


class TreeChange(ForestryAlgorithm):
    NAME = "treechange"
    TITLE = "Compare trees of two dates"
    GROUP = "monitoring"
    ICON = "/mActionMergeFeatures.svg"
    TAGS = "tree,change,lost,felled,new,mortality,pohon hilang,pohon baru,tebang,perubahan"
    HELP = ("Matches the trees of two surveys and marks them as lost, new or unchanged. An unchanged tree also gets "
            "the distance between its two positions.\n\n"
            "Method: one tree of the first date belongs to at most one of the second, and the closest pairs are "
            "matched first.\n\n"
            "Limits: a tree that a detector misses on one date looks lost or new. Check the accuracy of both "
            "detections before you report a loss. The log shows how far the two surveys are shifted against each "
            "other: when that is close to the matching distance, align the images first.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("OLD", "Trees of the first date", POINT)
        self.add_source("NEW", "Trees of the second date", POINT)
        self.add_number("DISTANCE", "Largest distance between two positions of one tree (m)", 3.0, 0.01, 1000,
                        help="Less than half the distance between neighbouring trees.")
        self.add_source("AREA", "Area that both surveys cover", POLYGON, optional=True,
                        help="Trees outside it are left out. Without it, land that only one survey covers looks like "
                             "lost or new trees.")
        self.add_sink("OUTPUT", "Tree changes", POINT)

    def compute(self, parameters, context, feedback):
        old, new = (self.source(parameters, name, context) for name in ("OLD", "NEW"))
        crs = metric_crs(old.sourceCrs(), old.sourceExtent(), context)
        area = self.source(parameters, "AREA", context, optional=True)
        area = None if area is None else union_of(area, crs, context)

        def read(source):
            trees = [(f.id(), f.geometry().centroid().asPoint()) for f in features(source, crs, context, [])
                     if f.hasGeometry()]
            trees = [(i, p) for i, p in trees if area is None or area.contains(p)]
            return [i for i, _ in trees], np.array([(p.x(), p.y()) for _, p in trees]).reshape(-1, 2)

        (old_ids, a), (new_ids, b) = read(old), read(new)
        i, j, distance = match_points(a, b, self.parameterAsDouble(parameters, "DISTANCE", context))
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("status", str), ("old_id", int), ("new_id", int), ("moved_m", float)], Qgis.WkbType.Point, crs)
        rows = [(b[n], ["unchanged", old_ids[m], new_ids[n], round(d, 2)])
                for m, n, d in zip(i.tolist(), j.tolist(), distance.tolist())]
        rows += [(a[m], ["lost", old_ids[m], None, None]) for m in sorted(set(range(len(a))) - set(i.tolist()))]
        rows += [(b[n], ["new", None, new_ids[n], None]) for n in sorted(set(range(len(b))) - set(j.tolist()))]
        for (x, y), row in rows:
            add_feature(sink, QgsGeometry.fromPointXY(QgsPointXY(x, y)), row)
        lost, found = len(a) - len(i), len(b) - len(j)
        feedback.pushInfo(f"Trees on the first date: {len(a)}   on the second: {len(b)}")
        feedback.pushInfo(f"Unchanged: {len(i)}   lost: {lost}   new: {found}")
        if len(i):
            east, north = np.median(b[j] - a[i], axis=0)
            feedback.pushInfo(f"Shift between the surveys (median): {east:+.2f} m to the east, {north:+.2f} m to the "
                              "north")
        self.style(context, dest, lambda layer: categories(
            layer, "status", {"lost": LOST, "new": "#1e88e5", "unchanged": GAINED}))
        return {"OUTPUT": dest, "UNCHANGED_COUNT": len(i), "LOST_COUNT": lost, "NEW_COUNT": found}


class AreaChange(ForestryAlgorithm):
    NAME = "areachange"
    TITLE = "Compare areas of two dates"
    GROUP = "monitoring"
    ICON = "/mActionSplitFeatures.svg"
    TAGS = "change,overlay,clearing,forest loss,land use,gain,loss,perubahan luas,tutupan lahan,bukaan lahan"
    HELP = ("Compares two polygon layers of the same place, for example clearings, forest or land use of two years, "
            "and draws what was gained, lost and unchanged, with the areas in a table.\n\n"
            "With a class field in both layers, every class is compared on its own: land that changed from forest to "
            "oil palm is lost for one class and gained for the other. For a full 'from - to' table of rasters use "
            "'Land cover change'.\n\n"
            "Areas are measured on the ellipsoid. Polygons of one class that overlap are counted once.\n\n"
            "Limits: borders that were digitised twice never match exactly and give thin strips of gain and loss. "
            "Sort the result by area to find them.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("BEFORE", "Areas of the first date", POLYGON)
        self.add_field("BEFORE_CLASS", "Class field of the first date", "BEFORE", optional=True)
        self.add_source("AFTER", "Areas of the second date", POLYGON)
        self.add_field("AFTER_CLASS", "Class field of the second date", "AFTER", optional=True)
        self.add_sink("OUTPUT", "Area changes", POLYGON)
        self.add_sink("TABLE", "Area change table", TABLE)

    def compute(self, parameters, context, feedback):
        before, after = (self.source(parameters, name, context) for name in ("BEFORE", "AFTER"))
        fields = [self.parameterAsString(parameters, name, context) for name in ("BEFORE_CLASS", "AFTER_CLASS")]
        if bool(fields[0]) != bool(fields[1]):
            raise ValueError("Choose the class field of both layers, or of neither.")
        crs = metric_crs(before.sourceCrs(), before.sourceExtent(), context)

        def read(source, field):
            groups = defaultdict(list)
            for f in features(source, crs, context, [field] if field else []):
                if f.hasGeometry():
                    groups[text(f[field]) if field else "all"].append(valid(f.geometry()))
            return {name: checked(QgsGeometry.unaryUnion(shapes), f"'{source.sourceName()}'")
                    for name, shapes in groups.items()}

        old, new = read(before, fields[0]), read(after, fields[1])
        sink, dest = self.sink(parameters, "OUTPUT", context, [("change", str), ("class", str), ("area_ha", float)],
                               Qgis.WkbType.Polygon, crs)
        table, table_id = self.sink(parameters, "TABLE", context, [("class", str)] + [(name, float) for name in (
            "before_ha", "after_ha", "gained_ha", "lost_ha", "same_ha", "net_ha")], Qgis.WkbType.NoGeometry,
            QgsCoordinateReferenceSystem())
        measure, total = measurer(crs, context), {"gained": 0.0, "lost": 0.0, "unchanged": 0.0}
        names = sorted(set(old) | set(new))
        for n, name in enumerate(names):
            step(feedback, n, len(names))
            a, b, area = old.get(name), new.get(name), dict.fromkeys(total, 0.0)
            if a is None or b is None:
                shapes = {"gained": b} if a is None else {"lost": a}
            else:
                shapes = {"gained": b.difference(a), "lost": a.difference(b), "unchanged": a.intersection(b)}
            for kind, shape in shapes.items():
                for part in parts_of(checked(shape, "the two layers")):
                    hectares = measure.measureArea(part) / 10000
                    if hectares > 1e-6:  # reprojection leaves slivers of less than 0.01 m²
                        area[kind] += hectares
                        add_feature(sink, part, [kind, name, round(hectares, 4)])
                total[kind] += area[kind]
            add_feature(table, None, [name] + [round(v, 4) for v in (
                area["lost"] + area["unchanged"], area["gained"] + area["unchanged"], area["gained"], area["lost"],
                area["unchanged"], area["gained"] - area["lost"])])
            feedback.pushInfo(f"{name}: gained {area['gained']:.4f} ha, lost {area['lost']:.4f} ha, unchanged "
                              f"{area['unchanged']:.4f} ha")
        self.style(context, dest, lambda layer: categories(
            layer, "change", {"gained": GAINED, "lost": LOST, "unchanged": SAME}))
        return {"OUTPUT": dest, "TABLE": table_id, **{f"{kind.upper()}_HA": ha for kind, ha in total.items()}}


class VegetationChange(_Monitoring):
    NAME = "vegetationchange"
    TITLE = "Vegetation change between two rasters"
    ICON = "/mActionShowRasterCalculator.png"
    TAGS = "ndvi,change,difference,index,loss,gain,degradation,perubahan vegetasi,selisih,kerapatan"
    HELP = ("Subtracts a vegetation index of the first date from that of the second and draws where it fell (loss) or "
            "rose (gain) by more than a limit. Works with NDVI, EVI, ExG, canopy height and any other raster of "
            "continuous values. Rasters of different pixel size or coordinate system are brought to the coarser "
            "one.\n\n"
            "The limit is a fixed difference or a number of standard deviations around the mean difference (Singh "
            "1989, International Journal of Remote Sensing 10, 989-1003). The second way also removes a general "
            "change of light, but it always finds some change, even where nothing happened.\n\n"
            "Limits: season, haze, shadow and a different sensor change an index too. Use images of the same season, "
            "mask clouds and their shadows first ('Mask clouds and shadows'), and check the limit on places you know: "
            "0.2 is a value to start with for NDVI, not a standard. To take off a shift of season or light, draw an "
            "area that certainly did not change.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("BEFORE", "Index raster of the first date")
        self.add_raster("AFTER", "Index raster of the second date")
        self.add_number("LIMIT", "Smallest change that counts (index units)", 0.2, 0)
        self.add_number("DEVIATIONS", "Or: standard deviations from the mean change", None, 0.1, 10, optional=True,
                        help="Replaces the fixed limit. 1.5 to 2 is common.")
        self.add_number("MINIMUM", "Smallest polygon (m²)", 1000.0, 0,
                        help="Smaller places stay in the raster and in the report, but get no polygon.")
        self.add_band("BEFORE_BAND", "Band of the first raster", "BEFORE", 1, advanced=True)
        self.add_band("AFTER_BAND", "Band of the second raster", "AFTER", 1, advanced=True)
        self.add_number("GSD", "Working pixel size (m)", 0.0, 0, 10000, advanced=True,
                        help="0 keeps the pixel size of the coarser raster.")
        self.add_source("UNCHANGED", "Area that did not change", POLYGON, optional=True,
                        help="Its median difference (season, haze, sensor) is taken off the whole map before the "
                             "limits apply.")
        self.add_raster_out("RASTER", "Vegetation change")
        self.add_sink("OUTPUT", "Vegetation change areas", POLYGON)
        self.add_report()

    def compute(self, parameters, context, feedback):
        paths = [self.raster_path(parameters, name, context) for name in ("BEFORE", "AFTER")]
        limit, minimum, gsd = (self.parameterAsDouble(parameters, n, context) for n in ("LIMIT", "MINIMUM", "GSD"))
        deviations = self.optional_number(parameters, "DEVIATIONS", context)
        if deviations is None and limit <= 0:
            raise ValueError("The smallest change that counts must be larger than 0.")
        bands = tuple(self.parameterAsInt(parameters, name, context) for name in ("BEFORE_BAND", "AFTER_BAND"))
        unchanged = self.source(parameters, "UNCHANGED", context, optional=True)
        areas = []
        if unchanged is not None:
            first, second = (Raster(path, gsd) for path in paths)  # the grid of the coarser one is used
            grid = first if first.px_m >= second.px_m else second
            areas = [bytes(f.geometry().asWkb()) for f in features(unchanged, crs_of(grid), context, [])]
        classes, raster, facts = change.difference(*paths, limit, deviations, bands, gsd, Span(feedback, 0, 80), areas)
        if unchanged is not None:
            feedback.pushInfo(f"Median difference of the unchanged area, taken off every cell: {facts['offset']:+.3f}")
        elif deviations is None and abs(facts["mean"]) > limit / 2:
            feedback.pushWarning(f"The whole map changed by {facts['mean']:+.3f} on average. Check season, haze and "
                                 "sensor, or give an area that did not change.")
        out = self.parameterAsOutputLayer(parameters, "RASTER", context)
        save(out, classes, raster, gdal.GDT_Byte, change.NO_DATA)
        crs = crs_of(raster)
        sink, dest = self.sink(parameters, "OUTPUT", context, [("change", str), ("area_ha", float)],
                               Qgis.WkbType.Polygon, crs)
        # Specks go before polygons are made, at half the size: cells of a raster in degrees do not all have one area.
        cells, large = minimum / (raster.cell_ha * 10000) / 2, np.zeros_like(classes)
        for value in (change.LOSS, change.GAIN):
            large[landscape.sized(classes == value, cells)] = value
        measure, count = measurer(crs, context), 0
        for value, shape in shapes_of(large, raster):
            hectares = measure.measureArea(shape) / 10000
            if hectares * 10000 >= minimum:
                count += 1
                add_feature(sink, shape, ["loss" if value == change.LOSS else "gain", round(hectares, 4)])
        rows = [(name, facts[key]) for name, key in (("Loss", "loss_ha"), ("Stable", "stable_ha"), ("Gain", "gain_ha"))]
        feedback.pushInfo(f"Mean change {facts['mean']:+.3f}, standard deviation {facts['std']:.3f}. Loss below "
                          f"{facts['low']:+.3f}, gain above {facts['high']:+.3f}")
        feedback.pushInfo("   ".join(f"{name}: {ha:.4f} ha" for name, ha in rows) + f"   polygons: {count}")
        total = sum(ha for _, ha in rows)
        report = Report(self.TITLE, f"{Path(paths[0]).name} to {Path(paths[1]).name}")
        report.bars(rows, "Area of each class", "ha")
        report.table(["Class", "Area (ha)", "Share (%)"], [(name, ha, 100 * ha / total) for name, ha in rows])
        report.heading("Limits")
        report.text("Fixed limit." if deviations is None else f"Mean change and {deviations:g} standard deviations.")
        report.facts([("Taken off (unchanged area)", facts["offset"]),
                      ("Mean change", facts["mean"]), ("Standard deviation", facts["std"]),
                      ("Loss at or below", facts["low"]), ("Gain at or above", facts["high"])], 3)
        report.text(f"The areas include every pixel. The map layer shows the {count} places of {minimum:g} m² and "
                    "more. Season, haze, shadow and a different sensor also change an index, so check places you know.",
                    True)
        self.style(context, out, lambda layer: raster_classes(layer, [
            (change.LOSS, LOST, "Loss"), (change.STABLE, "#e0e0e0", "Stable"), (change.GAIN, GAINED, "Gain")]))
        self.style(context, dest, lambda layer: categories(layer, "change", {"loss": LOST, "gain": GAINED}))
        return {"RASTER": out, "OUTPUT": dest, "COUNT": count, "LOSS_HA": facts["loss_ha"], "GAIN_HA": facts["gain_ha"],
                "STABLE_HA": facts["stable_ha"], "OFFSET": facts["offset"],
                **self.save_report(parameters, context, report)}


class LandCoverChange(_Monitoring):
    NAME = "landcoverchange"
    TITLE = "Land cover change"
    ICON = "/mIconColorSwatches.svg"
    TAGS = "transition matrix,class,change,land use,from to,matriks transisi,tutupan lahan,perubahan lahan,klhk"
    HELP = ("Compares two class rasters of the same place and reports which class became which: a transition table in "
            "hectares, a map with one value for each kind of change, and the gains and losses of every class.\n\n"
            "Class names and colours come from the legend of the layers when they are drawn with 'Paletted/Unique "
            "values'. On the map, a change has the colour of the new class. Rasters of different pixel size are "
            "brought to the coarser one, where the most frequent class wins.\n\n"
            "Limits: errors of both maps add up. With two maps that are 85 % correct, much of a small change can be "
            "error, so check a sample of the changes on images before you report them.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("BEFORE", "Land cover of the first date")
        self.add_raster("AFTER", "Land cover of the second date")
        self.add_band("BEFORE_BAND", "Band of the first raster", "BEFORE", 1, advanced=True)
        self.add_band("AFTER_BAND", "Band of the second raster", "AFTER", 1, advanced=True)
        self.add_raster_out("RASTER", "Land cover change")
        self.add_sink("TABLE", "Land cover change table", TABLE)
        self.add_report()

    def prepareAlgorithm(self, parameters, context, feedback):  # noqa: N802
        self.legend = {}  # read here, because only this method runs on the thread that owns the layers
        for name in ("BEFORE", "AFTER"):
            layer = self.parameterAsRasterLayer(parameters, name, context)
            if layer is not None and isinstance(layer.renderer(), QgsPalettedRasterRenderer):
                self.legend.update({int(c.value): (c.label, c.color.name()) for c in layer.renderer().classes()})
        return True

    def compute(self, parameters, context, feedback):
        paths = [self.raster_path(parameters, name, context) for name in ("BEFORE", "AFTER")]
        bands = tuple(self.parameterAsInt(parameters, name, context) for name in ("BEFORE_BAND", "AFTER_BAND"))
        codes, raster, table = change.transitions(*paths, bands, feedback)
        out = self.parameterAsOutputLayer(parameters, "RASTER", context)
        save(out, codes, raster, gdal.GDT_UInt16, change.UNKNOWN)
        kinds = sorted({kind for _, old, new, _ in table for kind in (old, new)})
        names = {kind: self.legend.get(kind, (str(kind),))[0] for kind in kinds}
        colors = {kind: self.legend.get(kind, ("", PALETTE[n % len(PALETTE)]))[1] for n, kind in enumerate(kinds)}
        sink, dest = self.sink(parameters, "TABLE", context, [
            ("value", int), ("from_class", int), ("to_class", int), ("from_name", str), ("to_name", str),
            ("area_ha", float)], Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem())
        for value, old, new, ha in table:
            add_feature(sink, None, [value, old, new, names[old], names[new], round(ha, 4)])
        areas = {(old, new): ha for _, old, new, ha in table}
        total, changed = sum(areas.values()), sum(ha for (old, new), ha in areas.items() if old != new)
        feedback.pushInfo(f"Changed: {changed:.4f} of {total:.4f} ha ({100 * changed / total:.1f} %)")

        report = Report(self.TITLE, f"{Path(paths[0]).name} to {Path(paths[1]).name}")
        report.facts([("Compared (ha)", total), ("Changed (ha)", changed), ("Changed (%)", 100 * changed / total)])
        report.heading("Classes")
        rows = []
        for kind in kinds:
            before, after = (sum(ha for pair, ha in areas.items() if pair[side] == kind) for side in (0, 1))
            same = areas.get((kind, kind), 0.0)
            rows.append([names[kind], before, after, after - same, before - same, after - before])
        report.table(["Class", "Before (ha)", "After (ha)", "Gained (ha)", "Lost (ha)", "Net (ha)"], rows)
        largest = sorted(((ha, *pair) for pair, ha in areas.items() if pair[0] != pair[1]), reverse=True)[:20]
        if largest:
            report.heading("Largest changes")
            report.bars([(f"{names[old]} → {names[new]}", ha) for ha, old, new in largest], "Area", "ha")
            report.table(["From", "To", "Area (ha)"], [[names[old], names[new], ha] for ha, old, new in largest])
        if len(kinds) <= 12:  # wider tables do not fit on a page; the table layer has all of it
            report.heading("Transition matrix (ha)")
            report.text("Rows are the classes of the first date, columns those of the second.")
            report.table(["", *(names[new] for new in kinds)],
                         [[names[old], *(areas.get((old, new), 0.0) for new in kinds)] for old in kinds])
        self.style(context, out, lambda layer: raster_classes(layer, [(change.SAME, "#eeeeee", "unchanged")] + [
            (value, colors[new], f"{names[old]} → {names[new]}") for value, old, new, _ in table if old != new]))
        return {"RASTER": out, "TABLE": dest, "CHANGED_HA": changed, "TOTAL_HA": total,
                **self.save_report(parameters, context, report)}


class Fragmentation(_Monitoring):
    NAME = "fragmentation"
    TITLE = "Forest fragmentation"
    ICON = "/mIconRaster.svg"
    TAGS = "patch,edge,core,landscape,fragstats,mspa,habitat,connectivity,fragmentasi,hutan inti,tepi hutan"
    HELP = ("Measures how a forest is broken up: number and size of its patches, core forest, edge density and the "
            "distance between patches. Draws the forest as core, edge (outside of a patch), perforation (around an "
            "opening inside a patch) and islet (a patch without core).\n\n"
            "Input: a raster where every value above 0 is forest and open land is 0, or forest polygons. Missing data "
            "and the border of the map do not count as edge.\n\n"
            "Metrics as in FRAGSTATS (McGarigal and Marks 1995), with patches that also connect diagonally. The map "
            "classes simplify those of Vogt et al. 2007, Landscape Ecology 22, 171-177: narrow connections between "
            "two patches count as edge.\n\n"
            "Limits: all numbers depend on cell size, so compare dates and places only with the same cell size and "
            "edge depth. Edge length follows the sides of the cells and is longer than a smooth line. How far an edge "
            "reaches into the forest differs between species and climates; 100 m is a common choice, not a rule.")

    def initAlgorithm(self, config=None):  # noqa: N802
        kinds = Qgis.ProcessingSourceType
        self._add(QgsProcessingParameterMapLayer("INPUT", base.tr("Forest (raster with values above 0, or polygons)"),
                                                 None, False, [kinds.Raster, kinds.VectorPolygon]), "", advanced=False)
        self.add_number("DEPTH", "Edge depth (m)", 100.0, 0, 10000)
        self.add_number("CELL", "Cell size (m)", 10.0, 0.01, 10000,
                        help="A finer raster is brought to this size, where the majority wins. A coarser one keeps "
                             "its own cells.")
        self.add_area("Without it, the land is the whole raster or the rectangle around the polygons.")
        self.add_raster_out("RASTER", "Forest pattern")
        self.add_report()

    def compute(self, parameters, context, feedback):
        cell, depth = (self.parameterAsDouble(parameters, name, context) for name in ("CELL", "DEPTH"))
        layer = self.parameterAsLayer(parameters, "INPUT", context)
        if isinstance(layer, QgsRasterLayer):
            forest, land, raster = landscape.read_mask(self.raster_path(parameters, "INPUT", context), cell)
        else:
            forest, land, raster = self.drawn(parameters, context, cell)
        land &= self.within(parameters, context, raster)
        if not (land & ~forest).any():
            feedback.pushWarning("There is no open land in the map, so the forest has no edge. If open land is NoData "
                                 "in your raster, give it the value 0 first with 'Fill NoData cells'.")
        if 0 < depth < raster.px_m:
            feedback.pushWarning(f"The edge depth is smaller than a cell of {raster.px_m:.3g} m. Use smaller cells.")
        classes, facts = landscape.fragmentation(forest, land, (raster.py_m, raster.px_m), depth, feedback)
        out = self.parameterAsOutputLayer(parameters, "RASTER", context)
        save(out, classes, raster, gdal.GDT_Byte, landscape.NO_DATA)
        feedback.pushInfo(f"Forest: {facts['forest_ha']:.2f} ha in {facts['patches']} patches, "
                          f"{facts['core_pct']:.1f} % core forest")
        report = Report(self.TITLE, f"{layer.name()}, cells of {raster.px_m:.3g} m, edge depth {depth:g} m")
        report.facts([(label, facts[key]) for label, key in (
            ("Mapped land (ha)", "land_ha"), ("Forest (ha)", "forest_ha"), ("Forest (% of the land)", "forest_pct"),
            ("Patches", "patches"), ("Mean patch (ha)", "mean_ha"), ("Largest patch (ha)", "largest_ha"),
            ("Largest patch (% of the land)", "largest_pct"), ("Core forest (% of the forest)", "core_pct"),
            ("Edge density (m per ha of land)", "edge_m_ha"),
            ("Mean distance to the nearest patch (m)", "neighbour_m"))])
        report.heading("Forest pattern")
        areas = [(name, facts[f"{name.lower()}_ha"]) for _, _, name in PATTERN]
        report.bars(areas, "Area of each class", "ha")
        report.table(["Class", "Area (ha)", "Share of the forest (%)"],
                     [(name, ha, 100 * ha / facts["forest_ha"]) for name, ha in areas])
        report.text("Core: farther than the edge depth from open land. Edge: along the outside of a patch. "
                    "Perforation: around an opening inside a patch. Islet: a patch without core.")
        report.text("Sources: McGarigal and Marks 1995 (FRAGSTATS); Vogt et al. 2007, Landscape Ecology 22, 171-177. "
                    "Compare only results with the same cell size and edge depth.", True)
        self.style(context, out, lambda layer: raster_classes(
            layer, [(landscape.OPEN, "#fafafa", "Open land"), *PATTERN]))
        return {"RASTER": out, **{key.upper(): value for key, value in facts.items()},
                **self.save_report(parameters, context, report)}

    def drawn(self, parameters, context, cell):
        """(forest, land, grid) of forest polygons, with one open cell around them: what lies outside is not forest."""
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        forest = union_of(source, crs, context)
        area = self.source(parameters, "AREA", context, optional=True)
        box = (forest if area is None else union_of(area, crs, context)).boundingBox()
        west, north = (math.floor(box.xMinimum() / cell) - 1) * cell, (math.ceil(box.yMaximum() / cell) + 1) * cell
        width = math.ceil((box.xMaximum() - west) / cell) + 1
        height = math.ceil((north - box.yMinimum()) / cell) + 1
        landscape.check_size(width, height)
        grid = SimpleNamespace(width=width, height=height, gt=(west, cell, 0, north, 0, -cell), wkt=crs.toWkt(),
                               px_m=cell, py_m=cell)
        return rasterize([forest.asWkb()], grid) > 0, np.ones((height, width), bool), grid


class CanopyGaps(_Monitoring):
    NAME = "canopygaps"
    TITLE = "Find canopy gaps"
    ICON = "/mActionAddRing.svg"
    TAGS = "gap,opening,chm,lidar,canopy,windthrow,logging,celah,rumpang,tajuk"
    HELP = ("Finds openings in the canopy, from a canopy height model or an RGB orthophoto, and draws them with their "
            "size and their share of the mapped area.\n\n"
            "In a height model a gap is lower than 2 m, the definition of Brokaw 1982 (Biotropica 14, 158-160). The "
            "size limits keep out single pixels between crowns and large open land, which is not a gap in a "
            "forest.\n\n"
            "In an RGB image a gap is a place without green. Gaps with shrubs, grass or young trees are green and are "
            "missed, and deep shadow can look like a gap: use a height model when you have one.\n\n"
            "A gap that reaches the border of the raster counts with the part that is visible.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_canopy("Gaps are lower than (m)", 2.0)
        self.add_number("MINIMUM", "Smallest gap (m²)", 20.0, 0)
        self.add_number("MAXIMUM", "Largest gap (m²)", 10000.0, 0.01)
        self.add_area("The share of the gaps refers to it. Without it, the whole raster counts.")
        self.add_canopy_settings()
        self.add_sink("OUTPUT", "Canopy gaps", POLYGON)

    def compute(self, parameters, context, feedback):
        low, high = (self.parameterAsDouble(parameters, name, context) for name in ("MINIMUM", "MAXIMUM"))
        if low > high:
            raise ValueError("The smallest gap is larger than the largest gap.")
        cover, raster = self.canopy(parameters, context, Span(feedback, 0, 80))
        cover[~self.within(parameters, context, raster)] = landscape.NO_DATA
        crs, cell = crs_of(raster), raster.cell_ha * 10000
        mapped = np.count_nonzero(cover != landscape.NO_DATA) * raster.cell_ha
        if not mapped:
            raise ValueError("The raster has no data in the study area.")
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("gap_id", int), ("area_m2", float), ("share_pct", float)], Qgis.WkbType.Polygon, crs)
        measure, sizes = measurer(crs, context), []
        for _, shape in shapes_of(landscape.sized(cover == 0, low / cell / 2, 2 * high / cell), raster):
            area = measure.measureArea(shape)
            if low <= area <= high:
                sizes.append(area)
                add_feature(sink, shape, [len(sizes), round(area, 2), round(area / mapped / 100, 4)])
        share = sum(sizes) / mapped / 100
        feedback.pushInfo(f"Gaps: {len(sizes)}, {sum(sizes) / 10000:.4f} ha of {mapped:.4f} ha ({share:.2f} %)")
        if sizes:
            feedback.pushInfo(f"Median gap: {np.median(sizes):.1f} m²   largest: {max(sizes):.1f} m²")
        self.style(context, dest, lambda layer: single(layer, "#ffab00"))
        return {"OUTPUT": dest, "COUNT": len(sizes), "AREA_HA": sum(sizes) / 10000, "SHARE_PCT": share}


class CanopyCover(_Monitoring):
    NAME = "canopycover"
    TITLE = "Canopy cover"
    ICON = "/mActionCalculateField.svg"
    TAGS = "crown cover,canopy density,percent,fao,stand,chm,tutupan tajuk,kerapatan tajuk,persen"
    HELP = ("Calculates how much of each stand, plot or grid cell lies under tree crowns, in percent, from a canopy "
            "height model or an RGB orthophoto.\n\n"
            "With a height model, canopy is everything higher than 5 m, the tree height of the FAO forest definition "
            "(Global Forest Resources Assessment 2020). With an RGB image it is everything greener than a limit, so "
            "shrubs, grass and crops count as canopy too.\n\n"
            "data_pct tells how much of the polygon the raster covers. Do not use the cover of a polygon where it is "
            "low.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_canopy("Lowest height of the canopy (m)", 5.0)
        self.add_source("ZONES", "Stands or plots", POLYGON, optional=True, help="Empty uses a square grid.")
        self.add_number("GRID", "Size of the grid cells (m)", 100.0, 0.1, 100000)
        self.add_canopy_settings()
        self.add_raster_out("MASK", "Canopy map")
        self.add_sink("OUTPUT", "Canopy cover", POLYGON)

    def compute(self, parameters, context, feedback):
        zones = self.source(parameters, "ZONES", context, optional=True)
        cover, raster = self.canopy(parameters, context, Span(feedback, 0, 70))
        known = cover != landscape.NO_DATA
        if not known.any():
            raise ValueError("The raster has no data.")
        share = 100 * float(cover[known].mean())
        feedback.pushInfo(f"Canopy cover of the whole raster: {share:.1f} %")
        mask = self.parameterAsOutputLayer(parameters, "MASK", context)
        save(mask, cover, raster, gdal.GDT_Byte, landscape.NO_DATA)
        crs, (west, width, _, north, _, height) = crs_of(raster), raster.gt
        extent = QgsRectangle(west, north + raster.height * height, west + raster.width * width, north)
        flat = metric_crs(crs, extent, context)
        back = QgsCoordinateTransform(flat, crs, context.transformContext())
        if zones is None:
            fields, polygons = make_fields([]), self.grid(parameters, context, extent, back)
        else:
            fields = zones.fields()
            polygons = [(f.attributes(), f.geometry()) for f in features(zones, flat, context) if f.hasGeometry()]
        sink, dest = self.sink(parameters, "OUTPUT", context, QgsProcessingUtils.combineFields(
            fields, make_fields([("cover_pct", float), ("data_pct", float)])), Qgis.WkbType.MultiPolygon, flat)
        count = 0
        for n, (attributes, shape) in enumerate(polygons):
            step(Span(feedback, 70, 100), n, len(polygons))
            place = QgsGeometry(shape)
            place.transform(back)
            box = place.boundingBox()
            mean, cells = landscape.cover_inside(cover, raster, place.asWkb(), (
                box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()))
            if not cells and zones is None:
                continue
            count += 1
            shape.convertToMultiType()
            add_feature(sink, shape, [*attributes, round(100 * mean, 2) if cells else None,
                                      round(min(100 * cells * width * -height / place.area(), 100), 1)])
        self.style(context, mask, lambda layer: raster_classes(layer, [(0, "#efebe9", "Open"), (1, GAINED, "Canopy")]))
        self.style(context, dest, lambda layer: shaded(
            layer, "cover_pct", (0, 10, 40, 70, 100), ("#d7ccc8", "#dce775", "#7cb342", "#1b5e20"), "%"))
        return {"MASK": mask, "OUTPUT": dest, "COUNT": count, "COVER_PCT": share}

    def grid(self, parameters, context, extent, back):
        """[([], square)] of cells over an extent, in the source CRS of back. They start at round coordinates."""
        size = self.parameterAsDouble(parameters, "GRID", context)
        box = back.transformBoundingBox(extent, Qgis.TransformDirection.Reverse)
        west, south = (math.floor(v / size) for v in (box.xMinimum(), box.yMinimum()))
        columns, rows = math.ceil(box.xMaximum() / size) - west, math.ceil(box.yMaximum() / size) - south
        if columns * rows > 500000:
            raise ValueError(f"The grid would have {columns * rows:,} cells. Enter a larger size.")
        return [([], QgsGeometry.fromRect(QgsRectangle(x * size, y * size, (x + 1) * size, (y + 1) * size)))
                for y in range(south, south + rows) for x in range(west, west + columns)]


ALGORITHMS = [LandClearing, TreeChange, AreaChange, VegetationChange, LandCoverChange, Fragmentation, CanopyGaps,
              CanopyCover]
