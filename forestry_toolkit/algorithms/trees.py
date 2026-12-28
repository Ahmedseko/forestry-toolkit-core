"""Tree and plantation tools."""
import numpy as np
from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsGeometry, QgsPoint, QgsPointXY, QgsSpatialIndex, QgsWkbTypes
from scipy.spatial import cKDTree

from ..core import plantation, trees
from ..core.raster import Raster, polygonize
from .base import (POINT, POLYGON, ForestryAlgorithm, add_feature, features, measurer, metric_crs, number, text)
from .styles import categories, crowns_style, points_style, single

BANDS = ("RED", "GREEN", "BLUE")


class _FromRaster(ForestryAlgorithm):
    """Shared by the detectors: RGB bands, exclusion polygons and the output layer."""

    GROUP = "trees"
    ICON = "/mActionCapturePoint.svg"

    def add_rgb(self):
        for name, label, default in zip(BANDS, ("Red band", "Green band", "Blue band"), (1, 2, 3)):
            self.add_band(name, label, "INPUT", default, advanced=True)

    def add_exclude(self):
        self.add_source("EXCLUDE", "Areas to skip", POLYGON, optional=True,
                        help="Polygons around roads, ponds, weeds or cleared ground. Masking is the most reliable way "
                             "to remove false trees.")

    def rgb(self, parameters, context):
        return tuple(self.parameterAsInt(parameters, name, context) for name in BANDS)

    def write(self, parameters, context, feedback, path, found, method, names=None):
        crs = QgsCoordinateReferenceSystem.fromWkt(Raster(path).wkt)
        outside = self._outside(parameters, context, crs)
        fields = [("tree_id", int), ("crown_r_m", float), ("score", float), ("method", str)]
        extra = [k for k in ("height", "kind") if k in found]
        fields += [{"height": ("height_m", float), "kind": ("class", str)}[k] for k in extra]
        sink, dest = self.sink(parameters, "OUTPUT", context, fields, Qgis.WkbType.Point, crs)
        count = skipped = 0
        for i in range(len(found["x"])):
            point = QgsPointXY(float(found["x"][i]), float(found["y"][i]))
            if not outside(point):
                skipped += 1
                continue
            count += 1
            row = [count, round(float(found["radius"][i]), 2), round(float(found["score"][i]), 3), method]
            for k in extra:
                value = found[k][i]
                row.append(round(float(value), 2) if k == "height" else str((names or {}).get(int(value), int(value))))
            add_feature(sink, QgsGeometry.fromPointXY(point), row)
        if skipped:
            feedback.pushInfo(f"Skipped inside the excluded areas: {skipped}")
        feedback.pushInfo(f"Trees found: {count}")
        self.style(context, dest, points_style)
        return {"OUTPUT": dest, "COUNT": count}

    def _outside(self, parameters, context, crs):
        source = self.source(parameters, "EXCLUDE", context, optional=True) if self.parameterDefinition("EXCLUDE") else None
        if source is None:
            return lambda point: True
        area = QgsGeometry.unaryUnion([f.geometry() for f in features(source, crs, context, [])])
        engine = QgsGeometry.createGeometryEngine(area.constGet())
        engine.prepareGeometry()
        # The engine only borrows `area`, so the default argument keeps it alive. QgsPoint, not a temporary
        # QgsGeometry: its inner geometry is freed before contains() reads it, which crashes QGIS.
        return lambda point, _area=area: not engine.contains(QgsPoint(point))


class TreeDetection(_FromRaster):
    NAME = "treedetection"
    TITLE = "Detect trees (RGB orthophoto)"
    TAGS = "tree,count,crown,drone,exg,palm,sawit,pohon,forest,plantation"
    HELP = ("Finds tree positions in an RGB drone orthophoto. Works offline and needs no model or GPU.\n\n"
            "Method: excess green index (2G - R - B), smoothed at the scale of the crown; every peak is one tree.\n\n"
            "Measure a few crowns on the map and enter their typical diameter: it is the setting that matters most.\n\n"
            "Limits: grass and shrubs can look like trees, and grey or white crowns are missed. Skip such areas with "
            "polygons and check the result with 'Assess detection accuracy' before you use a count.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Orthophoto (RGB)")
        self.add_enum("PROFILE", "Type of stand", ["Natural forest", "Oil palm or other regular plantation"])
        self.add_number("DIAMETER", "Typical crown diameter (m)", None, 0.3, 60, optional=True,
                        help="Empty uses 10 m for forest and 6.5 m for palm.")
        self.add_exclude()
        self.add_number("SMALL", "Also look for smaller crowns of this diameter (m)", 0.0, 0, 60, advanced=True,
                        help="For stands with young and old trees. 0 turns it off.")
        self.add_number("EXG", "Minimum greenness (ExG, 0-255 scale)", None, 0, 255, optional=True, advanced=True,
                        help="Empty uses 18 for forest and 10 for palm.")
        self.add_number("STRENGTH", "Minimum peak strength", None, 0, 255, optional=True, advanced=True,
                        help="Raise it when weeds are detected as trees. Empty uses 10 for forest and 30 for palm.")
        self.add_number("DENSITY", "Minimum share of vegetation around a tree (0-1)", None, 0, 1, optional=True,
                        advanced=True, help="Rejects single shrubs in open land. Empty uses 0.6 for forest, 0 for palm.")
        self.add_bool("SHARP", "Skip blurred parts of the image", False, advanced=True,
                      help="Experimental: the blur limit has not been checked against ground truth.")
        self.add_rgb()
        self.add_sink("OUTPUT", "Trees", POINT)

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        profile = trees.PROFILES[("forest", "palm")[self.parameterAsEnum(parameters, "PROFILE", context)]]

        def value(name):
            given = self.optional_number(parameters, name, context)
            return profile[name.lower()] if given is None else given

        found = trees.detect_rgb(path, value("DIAMETER"), value("EXG"), value("STRENGTH"), value("DENSITY"),
                                 self.parameterAsDouble(parameters, "SMALL", context), self.rgb(parameters, context),
                                 self.parameterAsBool(parameters, "SHARP", context), feedback)
        return self.write(parameters, context, feedback, path, found, "exg")


class TreeDetectionOnnx(_FromRaster):
    NAME = "treedetectiononnx"
    TITLE = "Detect trees (your own ONNX model)"
    TAGS = "tree,count,yolo,onnx,ai,deep learning,palm,sawit,geoai"
    HELP = ("Runs a YOLOv8-style detection model that you supply as an .onnx file. The image stays on this computer.\n\n"
            "No model is included, because the licence of a trained model and its training images is separate from "
            "the licence of this plugin. See docs/MODEL_LICENSES.md.\n\n"
            "Needs the Python package onnxruntime. Runs on the CPU; a GPU is used only when you ask for it and the "
            "installed onnxruntime supports it.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Orthophoto (RGB)")
        self.add_file("MODEL", "Model file (.onnx)", file_filter="ONNX (*.onnx)")
        self.add_number("CONFIDENCE", "Minimum confidence", 0.25, 0.01, 0.99)
        self.add_number("WINDOW", "Window size on the ground (m)", 55.0, 1, 2000,
                        help="How much ground the model sees at once. Use the ground size of the training images.")
        self.add_exclude()
        self.add_number("MERGE", "Merge detections closer than (m)", 2.5, 0, 100, advanced=True)
        self.add_bool("GPU", "Use the GPU when available", False, advanced=True)
        self.add_rgb()
        self.add_sink("OUTPUT", "Trees", POINT)

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        model = trees.Yolo(self.parameterAsFile(parameters, "MODEL", context),
                           self.parameterAsBool(parameters, "GPU", context))
        feedback.pushInfo(f"Running on {model.provider}, model input {model.size} px")
        found = trees.detect_onnx(path, model, self.parameterAsDouble(parameters, "WINDOW", context),
                                  self.parameterAsDouble(parameters, "CONFIDENCE", context),
                                  self.parameterAsDouble(parameters, "MERGE", context),
                                  self.rgb(parameters, context), feedback)
        return self.write(parameters, context, feedback, path, found, "onnx", model.names)


class TreeDetectionChm(_FromRaster):
    NAME = "treedetectionchm"
    TITLE = "Detect trees (canopy height model)"
    TAGS = "tree,chm,lidar,height,treetop,dsm,dtm"
    HELP = ("Finds tree tops as local maxima of a canopy height model (surface model minus terrain model), with a "
            "search window that grows with tree height. Also writes the height of each tree.\n\n"
            "Expected crown radius = base + slope x height. Broadleaved crowns are wider than conifer crowns, so "
            "adjust the two numbers to a few trees you know.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Canopy height model (m)")
        self.add_number("MIN_HEIGHT", "Minimum tree height (m)", 5.0, 0.1, 150)
        self.add_number("BASE", "Crown radius: base (m)", 1.0, 0, 50)
        self.add_number("SLOPE", "Crown radius: growth per metre of height", 0.1, 0, 2)
        self.add_exclude()
        self.add_band("BAND", "Band", "INPUT", 1, advanced=True)
        self.add_sink("OUTPUT", "Trees", POINT)

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        base, slope = (self.parameterAsDouble(parameters, n, context) for n in ("BASE", "SLOPE"))
        if base + slope <= 0:
            raise ValueError("Base and growth cannot both be zero.")
        found = trees.detect_chm(path, self.parameterAsDouble(parameters, "MIN_HEIGHT", context), base, slope,
                                 self.parameterAsInt(parameters, "BAND", context), feedback)
        return self.write(parameters, context, feedback, path, found, "chm")


class CrownDelineation(_FromRaster):
    NAME = "crowndelineation"
    TITLE = "Delineate tree crowns"
    TAGS = "crown,canopy,segment,diameter,area,tajuk,watershed"
    ICON = "/mActionAddPolygon.svg"
    HELP = ("Draws one crown polygon per tree point and measures its area and diameter. Crowns grow from the points "
            "over the vegetation (or canopy height) surface and stop at bare ground, at neighbouring crowns and at "
            "the maximum radius.\n\n"
            "Crown diameter is the diameter of a circle with the same area. Where crowns touch, the border follows "
            "the darkest line between them, which is an estimate.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Orthophoto (RGB) or canopy height model")
        self.add_source("TREES", "Trees", POINT)
        self.add_enum("KIND", "Raster type", ["RGB orthophoto", "Canopy height model"])
        self.add_number("RADIUS", "Maximum crown radius (m)", 6.0, 0.3, 40)
        self.add_number("MINIMUM", "Smallest crown to keep (m²)", 0.5, 0, 1000, advanced=True)
        self.add_number("THRESHOLD", "Vegetation limit (ExG for RGB, metres for height)", None, 0, 255, optional=True,
                        advanced=True, help="Empty uses ExG 18 or a height of 2 m.")
        self.add_rgb()
        self.add_sink("OUTPUT", "Crowns", POLYGON)

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        source = self.source(parameters, "TREES", context)
        chm = self.parameterAsEnum(parameters, "KIND", context) == 1
        limit = self.optional_number(parameters, "THRESHOLD", context)
        limit = (2.0 if chm else 18.0) if limit is None else limit
        crs = QgsCoordinateReferenceSystem.fromWkt(Raster(path).wkt)
        points, ids = [], []
        for f in features(source, crs, context):
            if f.hasGeometry():
                centre = f.geometry().centroid().asPoint()
                points.append((centre.x(), centre.y()))
                ids.append(f.id())
        if not points:
            raise ValueError("The tree layer has no points.")
        x, y = zip(*points)
        labels, raster = trees.delineate(path, x, y, self.parameterAsDouble(parameters, "RADIUS", context), limit, chm,
                                         limit, self.rgb(parameters, context), feedback)
        measure, smallest = measurer(crs, context), self.parameterAsDouble(parameters, "MINIMUM", context)
        parts = {}
        for value, wkb in polygonize(labels, raster):
            geometry = QgsGeometry()
            geometry.fromWkb(wkb)
            # A crown can fall apart into pieces along a thin branch: the largest piece is the crown.
            if value not in parts or geometry.area() > parts[value].area():
                parts[value] = geometry
        fields = [("tree_id", int), ("area_m2", float), ("diam_m", float)]
        sink, dest = self.sink(parameters, "OUTPUT", context, fields, Qgis.WkbType.Polygon, crs)
        total = count = 0
        for value, geometry in sorted(parts.items()):
            geometry = geometry.simplify(abs(raster.gt[1]))
            area = measure.measureArea(geometry)
            if geometry.isEmpty() or area < smallest:
                continue
            geometry.convertToSingleType()
            add_feature(sink, geometry, [ids[value - 1], round(area, 2), round((4 * area / 3.141592653589793) ** 0.5, 2)])
            total, count = total + area, count + 1
        feedback.pushInfo(f"Crowns: {count} of {len(points)} trees, total crown area {total / 10000:.4f} ha")
        self.style(context, dest, crowns_style)
        return {"OUTPUT": dest, "COUNT": count, "AREA_HA": total / 10000}


class DetectionAccuracy(ForestryAlgorithm):
    NAME = "detectionaccuracy"
    TITLE = "Assess detection accuracy"
    GROUP = "trees"
    ICON = "/algorithms/mAlgorithmCheckGeometry.svg"
    TAGS = "accuracy,precision,recall,f1,iou,validation,ground truth,uji akurasi"
    HELP = ("Compares detected trees with trees you digitized or surveyed yourself and reports precision, recall, F1 "
            "score, counting error and position error.\n\n"
            "Draw the ground truth inside a sample area and give that area here, so trees outside it do not count as "
            "false alarms. Matching is one to one, best pairs first.\n\n"
            "Points match within a distance. When both layers are crown polygons, they match by overlap (IoU: shared "
            "area divided by total area).")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("DETECTED", "Detected trees or crowns", [POINT, POLYGON])
        self.add_source("TRUTH", "Ground truth trees or crowns", [POINT, POLYGON])
        self.add_source("AREA", "Sample area where the ground truth is complete", POLYGON, optional=True)
        self.add_number("DISTANCE", "Maximum match distance for points (m)", 2.0, 0.01, 1000)
        self.add_number("IOU", "Minimum overlap for crowns (IoU, 0-1)", 0.5, 0.01, 1, advanced=True)
        self.add_sink("OUTPUT", "Checked trees", POINT)

    def compute(self, parameters, context, feedback):
        detected, truth = (self.source(parameters, n, context) for n in ("DETECTED", "TRUTH"))
        area = self.source(parameters, "AREA", context, optional=True)
        crs = metric_crs(truth.sourceCrs(), truth.sourceExtent(), context)
        inside = None
        if area is not None:
            inside = QgsGeometry.unaryUnion([f.geometry() for f in features(area, crs, context, [])])

        def read(source):
            shapes = [f.geometry() for f in features(source, crs, context, []) if f.hasGeometry()]
            pairs = [(g.centroid().asPoint(), g) for g in shapes]
            pairs = [(p, g) for p, g in pairs if inside is None or inside.contains(p)]
            return [(p.x(), p.y()) for p, _ in pairs], [g for _, g in pairs]

        (a, crowns_a), (b, crowns_b) = read(detected), read(truth)
        if not b:
            raise ValueError("There are no ground truth trees to compare with (inside the sample area).")
        polygons = all(QgsWkbTypes.geometryType(source.wkbType()) == Qgis.GeometryType.Polygon
                       for source in (detected, truth))
        if polygons:
            overlap = _match_crowns(crowns_a, crowns_b, self.parameterAsDouble(parameters, "IOU", context))
            result = trees.scores(len(overlap), len(a), len(b))
            result["mean_iou"] = float(np.mean([v for _, v in overlap.values()])) if overlap else float("nan")
            hit = {i: v for i, (_, v) in overlap.items()}
            matched = {j for j, _ in overlap.values()}
        else:
            result = trees.accuracy(a, b, self.parameterAsDouble(parameters, "DISTANCE", context))
            hit = dict(zip(result["match_detected"].tolist(), result["distance"].tolist()))
            matched = set(result["match_truth"].tolist())
        sink, dest = self.sink(parameters, "OUTPUT", context,
                               [("result", str), ("iou" if polygons else "distance_m", float)], Qgis.WkbType.Point, crs)
        for i, (px, py) in enumerate(a):
            add_feature(sink, QgsGeometry.fromPointXY(QgsPointXY(px, py)),
                        ["found" if i in hit else "false alarm", round(hit[i], 3) if i in hit else None])
        for j in sorted(set(range(len(b))) - matched):
            add_feature(sink, QgsGeometry.fromPointXY(QgsPointXY(*b[j])), ["missed", None])
        feedback.pushInfo(f"Ground truth: {len(b)}   detected: {len(a)}")
        feedback.pushInfo(f"Found: {result['hits']}   false alarms: {result['false_alarms']}   missed: {result['missed']}")
        feedback.pushInfo(f"Precision: {result['precision']:.1%}   recall: {result['recall']:.1%}   F1: {result['f1']:.1%}")
        feedback.pushInfo(f"Counting error: {result['count_error_pct']:+.1f} %")
        if polygons:
            feedback.pushInfo(f"Mean overlap of matched crowns (IoU): {result['mean_iou']:.2f}")
        else:
            feedback.pushInfo(f"Position error (RMSE): {result['rmse']:.2f} m")
        self.style(context, dest, lambda layer: categories(layer, "result", {
            "found": "#2e7d32", "false alarm": "#c62828", "missed": "#f9a825"}))
        keys = ("hits", "false_alarms", "missed", "precision", "recall", "f1", "count_error_pct", "rmse", "mean_iou")
        return {"OUTPUT": dest, **{k.upper(): number(result[k]) for k in keys if k in result}}


def _match_crowns(found, truth, minimum):
    """{index in found: (index in truth, IoU)}, one to one, largest overlap first."""
    index = QgsSpatialIndex()
    for j, crown in enumerate(truth):
        index.addFeature(j, crown.boundingBox())
    pairs = []
    for i, crown in enumerate(found):
        for j in index.intersects(crown.boundingBox()):
            shared = crown.intersection(truth[j]).area()
            iou = shared / max(crown.area() + truth[j].area() - shared, 1e-12)
            if iou >= minimum:
                pairs.append((iou, i, j))
    match, used = {}, set()
    for iou, i, j in sorted(pairs, reverse=True):
        if i not in match and j not in used:
            match[i] = (j, iou)
            used.add(j)
    return match


class PlantationRows(ForestryAlgorithm):
    NAME = "plantationrows"
    TITLE = "Plantation rows and missing trees"
    GROUP = "trees"
    ICON = "/algorithms/mAlgorithmCreateGrid.svg"
    TAGS = "row,gap,missing,replant,spacing,density,palm,baris,sawit,pokok kosong,sisip,jarak tanam"
    HELP = ("Recognises the planting pattern from the tree points alone, draws the rows and marks empty positions "
            "between two trees of the same row, for example for replanting.\n\n"
            "Works with square, rectangular and triangular spacing, bent rows and blocks with different directions. A "
            "triangular pattern has three equally good row directions: enter the direction to choose one.\n\n"
            "Limits: gaps at the end of a row are not found, and a road that crosses the rows can look like a gap. Give "
            "block polygons to keep rows inside their block. Trees that the detection missed appear as gaps too, so "
            "check a sample in the field or on the image. To sort them, run the same detection again with a lower "
            "limit and give it as weaker detections: a gap with a detection there is marked as a possibly missed "
            "tree.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", POINT)
        self.add_source("BLOCKS", "Planting blocks", POLYGON, optional=True,
                        help="Each block is analysed on its own. Trees outside all blocks are left out.")
        self.add_field("BLOCK_ID", "Block name field", "BLOCKS", optional=True)
        self.add_number("AZIMUTH", "Row direction (degrees from north)", None, 0, 360, optional=True,
                        help="Empty takes the direction with the closest spacing.")
        self.add_number("MAX_GAP", "Largest gap in a row (trees)", 2, 1, 10, integer=True,
                        help="Wider openings end the row. They are usually roads, ponds or unplanted land.")
        self.add_number("MIN_TREES", "Shortest row (trees)", 3, 2, 100, integer=True, advanced=True)
        self.add_source("SUPPORT", "Weaker detections", POINT, optional=True,
                        help="For example the same detection with a lower minimum confidence. Gaps with one of these "
                             "points are marked as possibly missed trees, the others stay candidates for empty "
                             "positions. Neither is proof: check them.")
        self.add_sink("ROWS", "Rows", Qgis.ProcessingSourceType.VectorLine)
        self.add_sink("MISSING", "Missing trees", POINT)
        self.add_sink("SUMMARY", "Summary per block", Qgis.ProcessingSourceType.Vector)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        points = [f.geometry().centroid().asPoint() for f in features(source, crs, context, []) if f.hasGeometry()]
        blocks = self.source(parameters, "BLOCKS", context, optional=True)
        groups = []
        if blocks is None:
            groups.append(("", None, points))
        else:
            index = QgsSpatialIndex()
            for i, p in enumerate(points):
                index.addFeature(i, QgsGeometry.fromPointXY(p).boundingBox())
            name = self.parameterAsString(parameters, "BLOCK_ID", context)
            for f in features(blocks, crs, context):
                area = f.geometry()
                near = [points[i] for i in index.intersects(area.boundingBox()) if area.contains(points[i])]
                groups.append((text(f[name]) if name else str(f.id()), area, near))
        rows, rows_id = self.sink(parameters, "ROWS", context, [
            ("block", str), ("row_id", int), ("trees", int), ("missing", int), ("length_m", float),
            ("azimuth", float)], Qgis.WkbType.LineString, crs)
        support = self.source(parameters, "SUPPORT", context, optional=True)
        weak = [] if support is None else [f.geometry().centroid().asPoint()
                                           for f in features(support, crs, context, []) if f.hasGeometry()]
        weak = cKDTree([(p.x(), p.y()) for p in weak]) if weak else None
        gaps, gaps_id = self.sink(parameters, "MISSING", context, [("block", str), ("row_id", int), ("status", str)],
                                  Qgis.WkbType.Point, crs)
        summary, summary_id = self.sink(parameters, "SUMMARY", context, [
            ("block", str), ("pattern", str), ("trees", int), ("missing", int), ("stand_pct", float), ("rows", int),
            ("in_row_m", float), ("between_m", float), ("area_ha", float), ("trees_ha", float), ("plan_ha", float)],
            Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem())
        measure, total = measurer(crs, context), [0, 0, 0]
        azimuth = self.optional_number(parameters, "AZIMUTH", context)
        for label, area, members in groups:
            title = f"Block {label}: " if label else ""
            try:
                found = plantation.rows_and_gaps(
                    [(p.x(), p.y()) for p in members], azimuth, self.parameterAsInt(parameters, "MAX_GAP", context),
                    self.parameterAsInt(parameters, "MIN_TREES", context), feedback)
            except ValueError as e:
                if blocks is None:
                    raise
                feedback.pushWarning(f"{title}{e}")
                continue
            if found["in_rows"] < 0.6:
                feedback.pushWarning(f"{title}only {found['in_rows']:.0%} of the trees stand in rows. The stand may not "
                                     "be planted regularly, so do not rely on the missing trees.")
            lost = np.bincount(found["missing_row"], minlength=len(found["rows"]))
            for n, chain in enumerate(found["rows"]):
                line = QgsGeometry.fromPolylineXY([members[i] for i in chain])
                heading = members[chain[0]].azimuth(members[chain[-1]]) % 180
                add_feature(rows, line, [label, n + 1, len(chain), lost[n], round(measure.measureLength(line), 2),
                                         round(heading, 1)])
            seen = np.zeros(len(found["missing"]), bool)
            if weak is not None and len(seen):
                seen = weak.query(found["missing"])[0] <= plantation.SNAP * found["spacing"]
                feedback.pushInfo(f"{title}{seen.sum()} of the gaps have a weaker detection: possibly missed trees.")
            for (px, py), n, hit in zip(found["missing"], found["missing_row"], seen):
                add_feature(gaps, QgsGeometry.fromPointXY(QgsPointXY(px, py)),
                            [label, int(n) + 1, "possible missed tree" if hit else "empty position candidate"])
            count, empty = len(members), len(found["missing"])
            hectares = measure.measureArea(area) / 10000 if area is not None else None
            add_feature(summary, None, [
                label, found["shape"], count, empty, round(100 * count / (count + empty), 1), len(found["rows"]),
                round(found["spacing"], 2), number(round(found["across"], 2)),
                None if hectares is None else round(hectares, 4),
                None if hectares is None else round(count / hectares, 1), number(round(found["per_ha"], 1))])
            feedback.pushInfo(f"{title}{count} trees in {len(found['rows'])} rows, {empty} missing. Pattern: "
                              f"{found['shape']}, {found['spacing']:.2f} m in the row, {found['across']:.2f} m between rows")
            total = [total[0] + count, total[1] + empty, total[2] + len(found["rows"])]
        self.style(context, rows_id, lambda layer: single(layer, "#1f7a4d", 1.2))
        self.style(context, gaps_id, lambda layer: categories(layer, "status", {
            "empty position candidate": "#e53935", "possible missed tree": "#fb8c00"}))
        return {"ROWS": rows_id, "MISSING": gaps_id, "SUMMARY": summary_id, "TREE_COUNT": total[0],
                "MISSING_COUNT": total[1], "ROW_COUNT": total[2]}


class TreeSpacing(ForestryAlgorithm):
    NAME = "treespacing"
    TITLE = "Tree spacing and local density"
    GROUP = "trees"
    ICON = "/mActionMeasure.svg"
    TAGS = "spacing,density,nearest,distance,thinning,competition,jarak,kerapatan,penjarangan"
    HELP = ("Adds to every tree the distance to its nearest neighbour and the number of trees per hectare around it, "
            "and marks trees that stand closer together than you allow, for example for thinning.\n\n"
            "The log shows the Clark and Evans (1954) index: about 1 for a random stand, less than 1 when trees grow in "
            "groups, up to 2.15 for a regular plantation. It needs the area polygon and is slightly too high for "
            "small areas.\n\n"
            "Trees near the edge of the data have fewer neighbours, so their density is underestimated.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", POINT)
        self.add_number("RADIUS", "Radius for the local density (m)", 20.0, 0.5, 1000)
        self.add_number("CLOSE", "Mark trees closer together than (m)", 0.0, 0, 1000, help="0 marks nothing.")
        self.add_source("AREA", "Stand area", POLYGON, optional=True)
        self.add_sink("OUTPUT", "Trees with spacing", POINT)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        points = [(f.id(), f.geometry().centroid().asPoint()) for f in features(source, crs, context, [])
                  if f.hasGeometry()]
        area = self.source(parameters, "AREA", context, optional=True)
        if area is not None:
            stand = QgsGeometry.unaryUnion([f.geometry() for f in features(area, crs, context, [])])
            points = [(i, p) for i, p in points if stand.contains(p)]
        nearest, density = plantation.neighbourhood([(p.x(), p.y()) for _, p in points],
                                                    self.parameterAsDouble(parameters, "RADIUS", context))
        limit = self.parameterAsDouble(parameters, "CLOSE", context)
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("tree_id", int), ("nearest_m", float), ("trees_ha", float), ("too_close", bool)], Qgis.WkbType.Point, crs)
        for (i, p), near, per_ha in zip(points, nearest, density):
            add_feature(sink, QgsGeometry.fromPointXY(p), [i, round(near, 2), round(per_ha, 1), bool(near < limit)])
        feedback.pushInfo(f"Trees: {len(points)}   nearest neighbour: median {np.median(nearest):.2f} m, "
                          f"smallest {nearest.min():.2f} m, largest {nearest.max():.2f} m")
        result = {"OUTPUT": dest, "MEDIAN_M": float(np.median(nearest)), "CLOSE_COUNT": int((nearest < limit).sum())}
        if limit > 0:
            feedback.pushInfo(f"Trees closer than {limit:g} m to another tree: {result['CLOSE_COUNT']}")
        if area is not None:
            square = measurer(crs, context).measureArea(stand)
            result.update(TREES_HA=len(points) * 10000 / square, CLARK_EVANS=plantation.clark_evans(nearest, square))
            feedback.pushInfo(f"Area {square / 10000:.4f} ha, {result['TREES_HA']:.1f} trees/ha, "
                              f"Clark-Evans index {result['CLARK_EVANS']:.2f}")
        self.style(context, dest, lambda layer: categories(
            layer, "too_close", {False: "#2e7d32", True: "#e53935"}, {False: "spacing ok", True: "too close"}))
        return result


class TreeVigour(ForestryAlgorithm):
    NAME = "treevigour"
    TITLE = "Find trees that look weaker than their neighbours"
    GROUP = "trees"
    ICON = "/mIconColorSwatches.svg"
    TAGS = "health,vigour,stress,disease,ndvi,ganoderma,kesehatan,vigor,penyakit"
    HELP = ("Compares the colour of every crown with the 30 trees around it and marks crowns that are clearly less green. "
            "Use it to plan a field visit.\n\n"
            "This is a screening tool, not a diagnosis: shade, age, species, flowers, soil seen through the crown and a "
            "point beside the crown give the same signal as disease or drought. It has not been validated against field "
            "data.\n\n"
            "From an RGB image it uses the share of green, G / (R + G + B). An index with near infrared, such as NDVI or "
            "NDRE, is more sensitive: make it with 'Spectral indices' and choose it here.\n\n"
            "The score is a robust z-score (median and MAD of the neighbours): -2 means two standard deviations below.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Orthophoto (RGB) or index raster")
        self.add_enum("KIND", "Raster type", ["RGB orthophoto", "Vegetation index in one band"])
        self.add_source("TREES", "Trees", POINT)
        self.add_number("RADIUS", "Part of the crown to look at: radius (m)", 2.0, 0.1, 30,
                        help="Smaller than the crown, so that no soil or neighbouring crown is included.")
        self.add_number("LIMIT", "Mark trees with a score below", -2.0, -20, 0)
        self.add_band("BAND", "Index band", "INPUT", 1, advanced=True)
        for name, label, default in zip(BANDS, ("Red band", "Green band", "Blue band"), (1, 2, 3)):
            self.add_band(name, label, "INPUT", default, advanced=True)
        self.add_sink("OUTPUT", "Trees with score", POINT)

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        names = ("BAND",) if self.parameterAsEnum(parameters, "KIND", context) == 1 else BANDS
        crs = QgsCoordinateReferenceSystem.fromWkt(Raster(path).wkt)
        trees_in = [(f.id(), f.geometry().centroid().asPoint())
                    for f in features(self.source(parameters, "TREES", context), crs, context, []) if f.hasGeometry()]
        if not trees_in:
            raise ValueError("The tree layer has no points.")
        x, y = zip(*((p.x(), p.y()) for _, p in trees_in))
        value = trees.greenness(path, x, y, self.parameterAsDouble(parameters, "RADIUS", context),
                                tuple(self.parameterAsInt(parameters, n, context) for n in names), feedback)
        score = plantation.relative_score(np.column_stack([x, y]), value)
        limit = self.parameterAsDouble(parameters, "LIMIT", context)
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("tree_id", int), ("value", float), ("score", float), ("class", str)], Qgis.WkbType.Point, crs)
        for (i, p), v, z in zip(trees_in, value, score):
            known = np.isfinite(z)
            add_feature(sink, QgsGeometry.fromPointXY(p), [
                i, round(float(v), 4) if known else None, round(float(z), 2) if known else None,
                "no data" if not known else "weaker" if z < limit else "similar"])
        weak = int(np.nansum(score < limit))
        feedback.pushInfo(f"Trees compared: {int(np.isfinite(score).sum())}   weaker than their neighbours: {weak}")
        self.style(context, dest, lambda layer: categories(layer, "class", {
            "similar": "#2e7d32", "weaker": "#e53935", "no data": "#9e9e9e"}))
        return {"OUTPUT": dest, "WEAK_COUNT": weak}


ALGORITHMS = [TreeDetection, TreeDetectionOnnx, TreeDetectionChm, CrownDelineation, PlantationRows, TreeSpacing,
              TreeVigour, DetectionAccuracy]
