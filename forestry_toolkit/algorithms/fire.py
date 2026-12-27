"""Fire monitoring tools: hotspots of NASA FIRMS."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from qgis.core import (NULL, Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
                       QgsGeometry, QgsGradientColorRamp, QgsGradientStop, QgsHeatmapRenderer, QgsMemoryProviderUtils,
                       QgsPoint, QgsPointXY, QgsProcessingParameterDateTime, QgsProcessingParameterExtent,
                       QgsProcessingParameterString, QgsProcessingUtils, QgsSpatialIndex)
from qgis.PyQt.QtCore import QDateTime, Qt
from qgis.PyQt.QtGui import QColor

from .. import net, secrets_store
from ..core import firms
from ..core.common import step
from ..core.report import Report
from . import base
from .base import (POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, features, make_fields, measurer, metric_crs,
                   text)
from .styles import categories, single


class _KeyParameter(QgsProcessingParameterString):
    """Text that Processing leaves empty in its log, its history and in copied commands."""

    def valueAsPythonString(self, value, context):  # noqa: N802
        return "''"

    def valueAsJsonObject(self, value, context):  # noqa: N802
        return ""

    def valueAsString(self, value, context):  # noqa: N802
        return "", True

    def valueAsStringList(self, value, context):  # noqa: N802
        return [], True


class FirmsHotspots(ForestryAlgorithm):
    NAME = "firmshotspots"
    TITLE = "Download hotspots (NASA FIRMS)"
    GROUP = "fire"
    ICON = "/rendererHeatmapSymbol.svg"
    TAGS = "fire,hotspot,firms,viirs,modis,nasa,active fire,burning,karhutla,titik panas,kebakaran,api"
    NETWORK = "NASA FIRMS"
    LOCKED = ("MAP_KEY",)
    HELP = ("Downloads the hotspots that the VIIRS and MODIS satellites saw in an area and a period, from NASA FIRMS. "
            "All satellites are chosen by default: each one passes only a few times a day and can miss a fire.\n\n"
            "Needs internet and your own free MAP_KEY. Request it at https://firms.modaps.eosdis.nasa.gov/api/map_key/ "
            "and save it in the settings of this plugin. NASA receives the key, the search box and the dates.\n\n"
            "Days are UTC days, so 2 days means yesterday and today until now. Near real-time points are used for "
            "recent days, the better calibrated standard products for older days; those also name volcanoes and other "
            "static sources in the field 'type'.\n\n" + firms.NOTE + "\n\n" + firms.CREDIT)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("AREA", "Area of interest", POLYGON, optional=True,
                        help="Only hotspots inside these polygons, or as close to them as you allow below, are kept.")
        self._add(QgsProcessingParameterExtent("EXTENT", base.tr("Or an extent to search in"), None, True),
                  "Used when no area layer is given.", False)
        self.add_number("BUFFER", "Also search around the area (km)", 25.0, 0, 1000)
        self.add_number("DAYS", "Days to look back", 2, 1, 3660, integer=True,
                        help="Counted from the last day, which is included. Not used when you give a first day.")
        kind = Qgis.ProcessingDateTimeParameterDataType.Date
        self._add(QgsProcessingParameterDateTime("START", base.tr("First day (UTC)"), kind, None, True), "", False)
        self._add(QgsProcessingParameterDateTime("END", base.tr("Last day (UTC)"), kind, None, True),
                  "Empty means today.", False)
        self.add_enum("SATELLITES", "Satellites", list(firms.PRODUCTS), list(range(len(firms.PRODUCTS))), multiple=True)
        self.add_enum("CONFIDENCE", "Confidence of the detection", ["All", "Nominal and high", "Only high"],
                      help="VIIRS gives these classes itself. MODIS gives a percentage: from 30 % it is nominal, from "
                           "80 % high.")
        self._add(_KeyParameter("MAP_KEY", base.tr("MAP_KEY of NASA FIRMS"), "", False, True),
                  "Empty uses the key from the settings of this plugin. A key typed here stays out of the log and the "
                  "history, but a model saves it in its file: leave it empty in models.", True)
        self.add_sink("OUTPUT", "Hotspots", POINT)

    def compute(self, parameters, context, feedback):
        key = self.parameterAsString(parameters, "MAP_KEY", context).strip() or secrets_store.get_secret("firms")
        if not key:
            raise ValueError("This tool needs a free MAP_KEY of NASA FIRMS. Request one at "
                             "https://firms.modaps.eosdis.nasa.gov/api/map_key/ and save it in the settings of this "
                             "plugin.")
        if not (key.isascii() and key.isalnum()):
            raise ValueError("A MAP_KEY has only letters and digits. Copy it again from the e-mail of NASA FIRMS.")
        box, inside = self._area(parameters, context)
        first, last = self._period(parameters, context)

        def ask(url):
            # The server can repeat the key in a message, and messages end up in the log.
            return net.get(url, feedback=feedback).replace(key.encode(), b"***")

        left, limit = firms.parse_status(ask(firms.status_url(key)))
        available = firms.parse_availability(ask(firms.availability_url(key)))
        products = [list(firms.PRODUCTS.values())[i] for i in self.parameterAsEnums(parameters, "SATELLITES", context)]
        requests, gaps = firms.plan(products, first, last, available)
        for product, a, b in gaps:
            feedback.pushInfo(f"FIRMS has no data of {product} from {a} to {b}")
        if not requests:
            raise ValueError(f"FIRMS has no data of these satellites from {first} to {last}.")
        cost = sum(days for _, _, days in requests)
        if cost > left:
            raise ValueError(f"This search can take {cost} transactions, but your MAP_KEY has {left} of {limit} left "
                             "at the moment. Choose a shorter period or fewer satellites, or wait 10 minutes.")

        accepted = firms.CONFIDENCE[self.parameterAsEnum(parameters, "CONFIDENCE", context):]
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("acq_date", str), ("acq_time", str), ("utc", datetime), ("satellite", str), ("instrument", str),
            ("confidence", str), ("conf_pct", int), ("frp_mw", float), ("daynight", str), ("type", str),
            ("source", str)], Qgis.WkbType.Point, QgsCoordinateReferenceSystem("EPSG:4326"))
        seen, counts = set(), Counter()
        for n, (source, start, days) in enumerate(requests):
            step(feedback, n, len(requests))
            for fire in firms.parse_fires(ask(firms.area_url(key, source, box, start, days))):
                same = (fire.satellite, fire.utc, fire.lat, fire.lon)
                if same in seen or fire.confidence not in accepted or not inside(fire.lon, fire.lat):
                    continue
                seen.add(same)
                counts[source] += 1
                add_feature(sink, QgsGeometry.fromPointXY(QgsPointXY(fire.lon, fire.lat)), [
                    f"{fire.utc:%Y-%m-%d}", f"{fire.utc:%H:%M}", _qt(fire.utc), fire.satellite, fire.instrument,
                    fire.confidence, fire.percent, fire.frp, fire.daynight, fire.kind, source])
        for source in dict.fromkeys(source for source, _, _ in requests):
            feedback.pushInfo(f"{source}: {counts[source]}")
        feedback.pushInfo(f"Hotspots from {first} to {last} (UTC): {len(seen)}")
        if not seen:
            feedback.pushWarning(f"No hotspots found. Searched from longitude {box[0]:.3f} to {box[2]:.3f} and from "
                                 f"latitude {box[1]:.3f} to {box[3]:.3f}. Clouds and smoke can hide a fire.")
        feedback.pushInfo(firms.CREDIT)
        self.style(context, dest, _heat_map)
        return {"OUTPUT": dest, "COUNT": len(seen)}

    def _area(self, parameters, context):
        """The box to search in degrees, and a function that tells whether a longitude and latitude are in the area."""
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        km = self.parameterAsDouble(parameters, "BUFFER", context)
        source = self.source(parameters, "AREA", context, optional=True)
        if source is None:
            extent = self.parameterAsExtent(parameters, "EXTENT", context, wgs84)
            if extent.isEmpty():
                raise ValueError("Choose where to search: an area layer or an extent.")
            return firms.search_box(extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum(),
                                    km), lambda lon, lat: True
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        zone = QgsGeometry.unaryUnion([f.geometry() for f in features(source, crs, context, [])]).buffer(km * 1000, 16)
        if zone.isEmpty():
            raise ValueError("The area layer has no polygons.")
        transform = QgsCoordinateTransform(wgs84, crs, context.transformContext())
        extent = transform.transformBoundingBox(zone.boundingBox(), Qgis.TransformDirection.Reverse)
        engine = QgsGeometry.createGeometryEngine(zone.constGet())
        engine.prepareGeometry()
        # The engine only borrows zone, the default argument keeps it alive.
        return (firms.search_box(extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()),
                lambda lon, lat, _zone=zone: engine.contains(QgsPoint(transform.transform(QgsPointXY(lon, lat)))))

    def _period(self, parameters, context):
        def day(name):
            value = self.parameterAsDateTime(parameters, name, context)
            return value.date().toPyDate() if value.isValid() else None

        today = datetime.now(timezone.utc).date()
        last = min(day("END") or today, today)
        first = day("START") or last - timedelta(self.parameterAsInt(parameters, "DAYS", context) - 1)
        if first > last:
            raise ValueError(f"There are no days to search: the first day is {first}, the last day is {last}.")
        return first, last


class HotspotAnalysis(ForestryAlgorithm):
    NAME = "hotspotanalysis"
    TITLE = "Analyse hotspots by event and area"
    GROUP = "fire"
    ICON = "/rendererPointClusterSymbol.svg"
    TAGS = "fire,hotspot,cluster,dbscan,distance,forest boundary,report,karhutla,titik panas,kebakaran,laporan"
    HELP = ("Groups hotspots that are close in space and time into fire events, and shows which of your areas (forest "
            "blocks, concessions, villages) they hit or come close to. Works offline with any hotspot layer that has "
            "a date.\n\n"
            "Method: density-based clustering in space and time (ST-DBSCAN of QGIS). Event 1 has the most hotspots. "
            "The distance runs from the centre of the hotspot pixel to the boundary of the nearest area; inside an "
            "area it is 0. The fire itself can be half a pixel or more away from that centre, so also look at hotspots "
            "just outside the boundary.\n\n"
            "The outline of an event only connects the pixel centres. It shows where to look, not what has burned.\n\n"
            + firms.NOTE + "\n\n" + firms.CREDIT)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Hotspots", POINT)
        self.add_field("DATE", "Field with the date, or date and time", "INPUT", "utc")
        self.add_field("TIME", "Field with the time, when the date has none", "INPUT", optional=True,
                       help="For example ACQ_TIME (0634 or 06:34) in the files of the FIRMS website.")
        self.add_source("AREAS", "Areas to check", POLYGON, optional=True)
        self.add_field("AREA_NAME", "Area name field", "AREAS", optional=True)
        self.add_number("NEAR", "Close to an area: distance up to (m)", 1000.0, 0, 100000)
        self.add_number("DISTANCE", "Same event: distance up to (m)", 1000.0, 1, 100000,
                        help="Neighbouring pixels are about 400 m (VIIRS) or 1 km (MODIS) apart, more at the edge of "
                             "the satellite image.")
        self.add_number("HOURS", "Same event: time between hotspots up to (hours)", 48.0, 0, 8760,
                        help="Clouds can hide a fire for a day or longer.")
        self.add_number("MINIMUM", "Smallest event (hotspots)", 2, 1, 1000, integer=True, advanced=True)
        self.add_sink("OUTPUT", "Checked hotspots", POINT)
        self.add_sink("EVENTS", "Fire events", POLYGON)
        self.add_sink("SUMMARY", "Hotspots per area", TABLE)
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        found = [f for f in source.getFeatures() if f.hasGeometry()]
        if not found:
            raise ValueError("The hotspot layer has no points.")
        to_metric = QgsCoordinateTransform(source.sourceCrs(), crs, context.transformContext())
        points = [to_metric.transform(f.geometry().centroid().asPoint()) for f in found]
        times = self._times(parameters, context, feedback, source, found)
        event_of = self._cluster(parameters, context, feedback, points, times, crs)
        names, near = self._nearest_areas(parameters, context, feedback, points, crs)

        known = sorted(t for t in times if t)
        report = Report("Hotspot analysis", source.sourceName())
        inside, close = (sum(n[0] == s for n in near) if near else None for s in ("inside", "near"))
        events = max((e for e in event_of if e), default=0)
        report.facts([("Hotspots", len(found)), ("First (UTC)", f"{known[0]:%Y-%m-%d %H:%M}"),
                      ("Last (UTC)", f"{known[-1]:%Y-%m-%d %H:%M}"), ("Fire events", events),
                      ("Hotspots outside events", event_of.count(None))]
                     + ([("Inside the areas", inside), ("Close to the areas", close)] if near else []))
        report.text(firms.NOTE, note=True)
        if not any(t.hour or t.minute for t in known):
            warning = ("No hotspot has a time of day, so every time reads 00:00 UTC. If the layer has a field with the "
                       "time, choose it and run the tool again.")
            feedback.pushWarning(warning)
            report.text(warning, note=True)

        extra = [("event", int)] + ([("status", str), ("area", str), ("dist_m", float)] if near else [])
        sink, dest = self.sink(parameters, "OUTPUT", context, QgsProcessingUtils.combineFields(
            source.fields(), make_fields(extra)), source.wkbType(), source.sourceCrs())
        for i, f in enumerate(found):
            add_feature(sink, f.geometry(), f.attributes() + [event_of[i]] + (_place(near[i]) if near else []))

        _per_day(report, known)
        events_dest = self._write_events(parameters, context, report, points, times, event_of, near, crs)
        summary_dest = self._write_summary(parameters, context, report, times, event_of, names, near)
        report.heading("Data")
        report.text(firms.CREDIT)
        results = {"OUTPUT": dest, "EVENTS": events_dest, "SUMMARY": summary_dest, "EVENT_COUNT": events}
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        if path:
            report.save(path, "Forestry Toolkit for QGIS")
            results["REPORT"] = path

        feedback.pushInfo(f"Hotspots: {len(found)}   fire events: {events}   outside events: {event_of.count(None)}")
        if near:
            results.update(INSIDE_COUNT=inside, NEAR_COUNT=close)
            feedback.pushInfo(f"Inside the areas: {inside}   close to the areas: {close}")
            self.style(context, dest, lambda layer: categories(layer, "status", {
                "inside": "#e53935", "near": "#fb8c00", "outside": "#9e9e9e"}))
        else:
            self.style(context, dest, lambda layer: single(layer, "#e53935"))
        self.style(context, events_dest, lambda layer: single(layer, "#b71c1c"))
        return results

    def _times(self, parameters, context, feedback, source, found):
        day, clock = (self.parameterAsString(parameters, name, context) for name in ("DATE", "TIME"))
        for name in (day, clock):
            if name and source.fields().lookupField(name) < 0:
                raise ValueError(f"The hotspot layer has no field '{name}'. Choose the field with the date.")

        def written(value):  # a QDateTime keeps its time zone in this text
            return value.toString(Qt.DateFormat.ISODate) if hasattr(value, "toString") else text(value)

        times = [firms.moment(written(f[day]), written(f[clock]) if clock else "") for f in found]
        missing = times.count(None)
        if missing == len(times):
            raise ValueError(f"The field '{day}' has no readable date. Expected for example 2026-12-01 or "
                             "2026-12-01 05:30.")
        if missing:
            feedback.pushWarning(f"{missing} hotspots have no readable date and are in no fire event.")
        return times

    def _cluster(self, parameters, context, feedback, points, times, crs):
        """Event number of every point, 1 for the largest event, None outside events."""
        layer = QgsMemoryProviderUtils.createMemoryLayer("hotspots", make_fields([("n", int), ("t", datetime)]),
                                                         Qgis.WkbType.Point, crs)
        dated = []
        for i, (point, when) in enumerate(zip(points, times)):
            if when:
                feature = QgsFeature(layer.fields())
                feature.setGeometry(QgsGeometry.fromPointXY(point))
                feature.setAttributes([i, _qt(when)])
                dated.append(feature)
        layer.dataProvider().addFeatures(dated)
        tool = QgsApplication.processingRegistry().createAlgorithmById("native:stdbscanclustering")
        result, ok = tool.run({
            "INPUT": layer, "DATETIME_FIELD": "t", "MIN_SIZE": self.parameterAsInt(parameters, "MINIMUM", context),
            "EPS": self.parameterAsDouble(parameters, "DISTANCE", context),
            "EPS2": self.parameterAsDouble(parameters, "HOURS", context) * 3600000,  # milliseconds
            "OUTPUT": "memory:"}, context, feedback)
        step(feedback, 1, 2)
        if not ok:
            raise ValueError("The clustering tool of QGIS failed. See the messages above.")
        clustered = context.takeResultLayer(result["OUTPUT"])
        number_of = {f["n"]: f["CLUSTER_ID"] for f in clustered.getFeatures() if f["CLUSTER_ID"] != NULL}
        by_size = {old: n + 1 for n, (old, _) in enumerate(Counter(number_of.values()).most_common())}
        return [by_size.get(number_of.get(i)) for i in range(len(points))]

    def _nearest_areas(self, parameters, context, feedback, points, crs):
        """({area id: name}, (status, area names, distance in metres) of every point), or (None, None) without areas."""
        areas = self.source(parameters, "AREAS", context, optional=True)
        if areas is None:
            return None, None
        field = self.parameterAsString(parameters, "AREA_NAME", context)
        limit = self.parameterAsDouble(parameters, "NEAR", context)
        index, names = QgsSpatialIndex(QgsSpatialIndex.Flag.FlagStoreFeatureGeometries), {}
        for f in features(areas, crs, context):
            if f.hasGeometry():
                index.addFeature(f)
                names[f.id()] = text(f[field]) if field else str(f.id())
        if not names:
            raise ValueError("The area layer has no polygons.")
        measure, out = measurer(crs, context), []
        for i, point in enumerate(points):
            if i % 200 == 0:
                step(feedback, len(points) + i, 2 * len(points))
            ids = index.nearestNeighbor(point, 1)  # all of them when areas overlap here
            edge = index.geometry(ids[0]).nearestPoint(QgsGeometry.fromPointXY(point)).asPoint()
            metres = measure.measureLine(point, edge)
            out.append(("inside" if metres < 0.05 else "near" if metres <= limit else "outside",
                        sorted({names[j] for j in ids}), metres))
        return names, out

    def _write_events(self, parameters, context, report, points, times, event_of, near, crs):
        members = defaultdict(list)
        for i, event in enumerate(event_of):
            if event:
                members[event].append(i)
        fields = [("event", int), ("hotspots", int), ("first_utc", datetime), ("last_utc", datetime), ("hours", float)]
        sink, dest = self.sink(parameters, "EVENTS", context, fields + (
            [("status", str), ("area", str), ("dist_m", float)] if near else []), Qgis.WkbType.Polygon, crs)
        rows = []
        for event, group in sorted(members.items()):
            first, last = min(times[i] for i in group), max(times[i] for i in group)
            place = _place(min((near[i] for i in group), key=lambda n: n[2])) if near else []
            # Half a VIIRS pixel around the centres, so that one or two hotspots have an outline too.
            hull = QgsGeometry.fromMultiPointXY([points[i] for i in group]).convexHull().buffer(187.5, 8)
            add_feature(sink, hull, [event, len(group), _qt(first), _qt(last),
                                     round((last - first).total_seconds() / 3600, 1)] + place)
            rows.append([event, len(group), f"{first:%Y-%m-%d %H:%M}", f"{last:%Y-%m-%d %H:%M}"] + place[1:])
        if rows:
            report.heading("Largest fire events" if len(rows) > 20 else "Fire events")
            report.table(["Event", "Hotspots", "First (UTC)", "Last (UTC)"] + (
                ["Nearest area", "Distance (m)"] if near else []), rows[:20], 0)
        return dest

    def _write_summary(self, parameters, context, report, times, event_of, names, near):
        groups = {name: [] for name in names.values()} if near else {"all": range(len(times))}
        for i, (status, areas, _) in enumerate(near or []):
            if status != "outside":
                for name in areas:
                    groups[name].append(i)
        sink, dest = self.sink(parameters, "SUMMARY", context, [
            ("area", str), ("hotspots", int), ("near", int), ("events", int), ("first_utc", datetime),
            ("last_utc", datetime)], Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem())
        rows = []
        for name, group in groups.items():
            close = sum(near[i][0] == "near" for i in group) if near else 0
            dates = [times[i] for i in group if times[i]]
            rows.append([name, len(group) - close, close, len({event_of[i] for i in group} - {None}),
                         min(dates, default=None), max(dates, default=None)])
        rows.sort(key=lambda r: (-r[1], -r[2], r[0]))
        for row in rows:
            add_feature(sink, None, row[:4] + [_qt(t) if t else None for t in row[4:]])
        if near:
            hit = [row[:4] + [f"{t:%Y-%m-%d %H:%M}" if t else "" for t in row[4:]] for row in rows if row[1] + row[2]]
            report.heading("Hotspots per area")
            report.text(f"{len(hit)} of {len(rows)} areas have hotspots inside or close to them.")
            if hit:
                report.table(["Area", "Inside", "Close", "Events", "First (UTC)", "Last (UTC)"], hit)
        return dest


def _place(near):
    """Attribute values of one item of _nearest_areas()."""
    status, areas, metres = near
    return [status, "; ".join(areas), round(metres, 1)]


def _per_day(report, times):
    """Bars per day, or per month when the period is too long to read as days. Days without hotspots are shown too."""
    days = [times[0].date() + timedelta(n) for n in range((times[-1].date() - times[0].date()).days + 1)]
    name = "%Y-%m-%d" if len(days) <= 62 else "%Y-%m"
    counts = Counter(t.strftime(name) for t in times)
    report.heading("Hotspots per day" if len(days) <= 62 else "Hotspots per month")
    labels = dict.fromkeys(d.strftime(name) for d in days)
    report.bars([(label, counts[label]) for label in labels], "Hotspots, UTC days", digits=0)


def _qt(utc):
    return QDateTime.fromString(utc.isoformat(timespec="seconds") + "Z", Qt.DateFormat.ISODate)


def _heat_map(layer):
    """Density of the hotspots from transparent over dark red to yellow, so the busiest places stand out."""
    renderer = QgsHeatmapRenderer()
    renderer.setRadius(5)  # mm
    renderer.setColorRamp(QgsGradientColorRamp(QColor(139, 0, 0, 0), QColor(255, 255, 0), False, [
        QgsGradientStop(0.15, QColor(139, 0, 0, 200)), QgsGradientStop(0.55, QColor(255, 120, 0, 230))]))
    layer.setRenderer(renderer)


ALGORITHMS = [FirmsHotspots, HotspotAnalysis]
