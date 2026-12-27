"""Drone mapping tools: flight plans with mission files, photo footprints and survey coverage."""
import math
import os
from collections import Counter
from datetime import datetime
from types import SimpleNamespace

import numpy as np
from osgeo import gdal
from qgis.core import (NULL, Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY,
                       QgsProcessingParameterPoint)
from qgis.PyQt.QtCore import QDateTime

from ..core import flight, missions, photos
from ..core.common import step
from ..core.coords import utm_epsg
from ..core.raster import polygonize, rasterize, save
from ..core.report import Report
from . import base
from .base import LINE, POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, features, measurer, metric_crs
from .styles import categories, single

PART_COLORS = ("#00b0ff", "#ff6d00", "#d500f9", "#00c853", "#ffd600", "#ff1744")
OTHER_CAMERA = ("SENSOR_W", "SENSOR_H", "FOCAL", "IMAGE_W", "IMAGE_H", "INTERVAL")

FILES = (
    "DJI KMZ (WPML): opens in DJI Pilot 2 and DJI FlightHub 2, for DJI Enterprise drones such as Mavic 3E, 3T and "
    "3M, Matrice 4E, 4T, 30, 300, 350 and 400.",
    "Litchi CSV: import it in Litchi Hub on the web. The Litchi apps fly for example Mini 2, Air 2S, Mavic 2 and "
    "Phantom 4, and Mini 3, Mini 4 Pro and Mavic 3 Enterprise.",
    "KML: the flight lines for Google Earth and other map viewers. It holds no camera actions.",
    "The DJI Fly app cannot import missions. For drones that only work with DJI Fly, such as Mavic 3 Classic, Air 3 "
    "and Mini 5 Pro, Litchi Hub offers an export of its own.",
)
FLIGHT_HELP = (
    "\n\nHeights count from the take-off point. In hilly land give a terrain model too, otherwise the drone does not "
    "follow the ground.\n\n"
    "Mission files, one per battery:\n- " + "\n- ".join(FILES) + "\n\n"
    "The files were checked against the published formats, not in a real flight. Check the route in the app before you "
    "take off. You stay responsible for airspace rules, obstacles, terrain and the return height.")


class _FlightPlan(ForestryAlgorithm):
    """Shared by both planners: camera, overlap, batteries, terrain and every output."""

    GROUP = "drone"

    def add_flight(self):
        self.add_enum("CAMERA", "Camera", [c.name for c in flight.CAMERAS] + ["Another camera (values under Advanced)"])
        self.add_number("HEIGHT", "Flying height above the ground (m)", 100.0, 5, 3000)
        self.add_number("GSD", "Resolution on the ground, GSD (cm per pixel)", None, 0.05, 500, optional=True,
                        help="When given, the flying height is calculated from it.")
        self.add_number("FRONT", "Front overlap (%)", 80.0, 0, 95)
        self.add_number("SIDE", "Side overlap (%)", 70.0, 0, 95)
        self.add_number("SPEED", "Flying speed (m/s)", 8.0, 1, 15)
        self.add_number("BATTERY", "Usable flying time per battery (min)", 20.0, 1, 600, optional=True,
                        help="Leave a reserve for wind and the way home. Empty plans one flight without a limit.")
        self._add(QgsProcessingParameterPoint("START", base.tr("Take-off point"), None, True),
                  "With it, the way out and back counts in the time of every battery.", advanced=False)
        self.add_raster("DEM", "Terrain model to follow (m)", optional=True,
                        help="Elevation raster in metres. The drone then keeps its height above the ground within 5 %. "
                             "Use a surface model with trees when you fly low. Needs the take-off point.")

    def add_flight_outputs(self):
        self.add_enum("DRONE", "Drone for the DJI file", [d[0] for d in missions.DRONES], advanced=True)
        for name, label, default, low in zip(OTHER_CAMERA, (
                "Another camera: sensor width (mm)", "Another camera: sensor height (mm)",
                "Another camera: real focal length (mm)", "Another camera: image width (pixels)",
                "Another camera: image height (pixels)", "Another camera: shortest time between photos (s)"),
                (13.2, 8.8, 8.8, 5472, 3648, 2.0), (0.1, 0.1, 0.1, 100, 100, 0.1)):
            self.add_number(name, label, default, low, 100000, advanced=True)
        self.add_sink("PATH", "Flight path", LINE)
        self.add_sink("WAYPOINTS", "Waypoints", POINT)
        self.add_sink("PHOTOS", "Planned photo footprints", POLYGON, optional=True, default_on=False)
        self.add_file_out("DJI", "DJI mission (KMZ)", "KMZ (*.kmz)", optional=True, default_on=False)
        self.add_file_out("LITCHI", "Litchi mission (CSV)", "CSV (*.csv)", optional=True, default_on=False)
        self.add_file_out("KML", "Flight path as KML", "KML (*.kml)", optional=True, default_on=False)
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def lines(self, parameters, context, feedback, source, crs, plan):
        """(lines in flying order, rings of the area with room to turn or None, extra facts for the report)."""
        raise NotImplementedError

    def compute(self, parameters, context, feedback):
        def number(name):
            return self.parameterAsDouble(parameters, name, context)

        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        index = self.parameterAsEnum(parameters, "CAMERA", context)
        camera = (flight.CAMERAS[index] if index < len(flight.CAMERAS)
                  else flight.Camera("Another camera", *map(number, OTHER_CAMERA)))
        gsd = self.optional_number(parameters, "GSD", context)
        height = number("HEIGHT") if gsd is None else gsd / flight.resolution(camera, 1)
        wide, deep = flight.footprint(camera, height)
        plan = SimpleNamespace(spacing=wide * (1 - number("SIDE") / 100), trigger=deep * (1 - number("FRONT") / 100),
                               start=None)
        # Lines are cut and lengthened by whole photo distances, and by several when one is too short for a waypoint.
        plan.unit = plan.trigger * math.ceil(flight.SHORTEST_LEG / plan.trigger)
        if parameters.get("START") not in (None, NULL, ""):
            point = self.parameterAsPoint(parameters, "START", context, crs)
            plan.start = np.array([point.x(), point.y()])
        ground = self._ground(parameters, context, crs)
        if ground and plan.start is None:
            raise ValueError("Give the take-off point as well: the drone counts its height from there.")

        lines, rings, facts = self.lines(parameters, context, feedback, source, crs, plan)
        speed, minutes = number("SPEED"), self.optional_number(parameters, "BATTERY", context)
        parts = flight.split(lines, plan.unit, speed, minutes and 60 * minutes, 2 * height / flight.CLIMB, plan.start)
        take_off = ground(plan.start[None])[0] if ground else 0.0
        routes = [flight.route(part, height, plan.trigger, ground, take_off) for part, _ in parts]

        result, table = {}, []
        path, result["PATH"] = self.sink(parameters, "PATH", context, [
            ("part", int), ("lines", int), ("photos", int), ("length_m", float), ("minutes", float)],
            Qgis.WkbType.LineString, crs)
        points, result["WAYPOINTS"] = self.sink(parameters, "WAYPOINTS", context, [
            ("part", int), ("waypoint", int), ("line", int), ("height_m", float), ("heading", float),
            ("photo_m", float)], Qgis.WkbType.Point, crs)
        if parameters.get("PHOTOS"):
            prints, result["PHOTOS"] = self.sink(parameters, "PHOTOS", context, [
                ("part", int), ("photo", int), ("heading", float)], Qgis.WkbType.Polygon, crs)
            view = (camera.width / camera.focal, camera.height / camera.focal)
        measure = measurer(crs, context)
        for i, ((part, seconds), rows) in enumerate(zip(parts, routes)):
            step(feedback, i, len(parts))
            home = [] if plan.start is None else [QgsPointXY(*plan.start)]
            line = QgsGeometry.fromPolylineXY(home + [QgsPointXY(x, y) for x, y in rows[:, :2].tolist()] + home)
            taken = np.concatenate([flight.photo_positions(one, plan.trigger) for one in part])
            table.append([i + 1, len(part), len(taken), round(measure.measureLength(line), 1), round(seconds / 60, 1)])
            add_feature(path, line, table[-1])
            for j, (x, y, z, heading, photo, n) in enumerate(rows.tolist()):
                add_feature(points, QgsGeometry.fromPointXY(QgsPointXY(x, y)), [
                    i + 1, j + 1, int(n), round(z, 1), round(heading, 1), round(photo, 2)])
            if parameters.get("PHOTOS"):
                for j, (x, y, heading) in enumerate(taken.tolist()):
                    corners = photos.ground_corners(height, heading, -90, view) + (x, y)
                    add_feature(prints, _polygon(corners), [i + 1, j + 1, round(heading, 1)])

        result.update(self._files(parameters, context, feedback, crs, routes, speed, height, source.sourceName()))
        total = [sum(column) for column in zip(*table)]
        result.update(HEIGHT_M=height, GSD_CM=flight.resolution(camera, height), PART_COUNT=len(parts),
                      PHOTO_COUNT=total[2], DISTANCE_M=total[3])
        warnings = self._warnings(camera, plan, speed, height, parts, routes, rings, ground)
        facts = [("Camera", camera.name), ("Flying height (m)", height),
                 ("Resolution (cm per pixel)", result["GSD_CM"]),
                 ("Ground in one photo (m)", f"{wide:.0f} x {deep:.0f}"),
                 ("Distance between lines (m)", plan.spacing), ("Distance between photos (m)", plan.trigger),
                 ("Flying speed (m/s)", speed)] + facts
        for label, value in facts:
            feedback.pushInfo(f"{label}: {value:.2f}" if isinstance(value, float) else f"{label}: {value}")
        feedback.pushInfo(f"Photos: {total[2]}   distance: {total[3] / 1000:.2f} km   flights: {len(parts)}")
        for warning in warnings:
            feedback.pushWarning(warning)
        report = self.parameterAsFileOutput(parameters, "REPORT", context)
        if report:
            self._report(report, source.sourceName(), crs, facts, table, total, warnings, camera, height, plan)
            result["REPORT"] = report
        colors = {i + 1: PART_COLORS[i % len(PART_COLORS)] for i in range(len(parts))}
        self.style(context, result["PATH"], lambda layer: categories(
            layer, "part", colors, {i: f"Part {i}" for i in colors}))
        self.style(context, result["WAYPOINTS"], lambda layer: single(layer, "#ffffff", 1.4))
        self.style(context, result.get("PHOTOS"), lambda layer: single(layer, "#ffd600"))
        return result

    def _ground(self, parameters, context, crs):
        """Function that gives the elevation of (n, 2) points in crs, or None without a terrain model."""
        path = self.raster_path(parameters, "DEM", context, optional=True)
        if path is None:
            return None
        from ..core import terrain
        raster = terrain.open_dem(path)
        unit = terrain.height_unit(raster) or 1.0
        move = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem.fromWkt(raster.wkt), context.transformContext())

        def elevation(points):
            moved = [move.transform(QgsPointXY(x, y)) for x, y in points.tolist()]
            z = terrain.sample(raster, unit, [p.x() for p in moved], [p.y() for p in moved])
            if not np.isfinite(z).all():
                raise ValueError("The terrain model does not cover the whole flight. Check its extent and NoData cells.")
            return z
        return elevation

    def _files(self, parameters, context, feedback, crs, routes, speed, height, title):
        """Write the mission files that were asked for. Several flights become several files, except in KML."""
        to_wgs84 = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), context.transformContext())
        parts = []
        for rows in routes:
            places = [to_wgs84.transform(QgsPointXY(x, y)) for x, y in rows[:, :2].tolist()]
            parts.append([missions.Waypoint(p.x(), p.y(), *row[2:5]) for p, row in zip(places, rows.tolist())])
        drone = missions.DRONES[self.parameterAsEnum(parameters, "DRONE", context)]
        written = {}
        for name, write in (("DJI", lambda file, part: missions.dji(file, part, speed, height, drone)),
                            ("LITCHI", lambda file, part: missions.litchi(file, part, speed))):
            file = self.parameterAsFileOutput(parameters, name, context)
            if file:
                stem, suffix = os.path.splitext(file)
                files = [file] if len(parts) == 1 else [f"{stem}_part{i + 1}{suffix}" for i in range(len(parts))]
                for one, part in zip(files, parts):
                    write(one, part)
                feedback.pushInfo("Mission files: " + ", ".join(files))
                old = f"{stem}_part{len(parts) + 1}{suffix}"
                if len(parts) > 1 and os.path.exists(old):
                    feedback.pushWarning(f"{old} is from an earlier plan. Do not fly it.")
                written[name] = files[0]
        file = self.parameterAsFileOutput(parameters, "KML", context)
        if file:
            missions.kml(file, parts, title)
            written["KML"] = file
        return written

    @staticmethod
    def _warnings(camera, plan, speed, height, parts, routes, rings, ground):
        out = []
        if plan.trigger / speed < camera.interval:
            out.append(f"At {speed:g} m/s the camera has {plan.trigger / speed:.1f} s between two photos but needs "
                       f"{camera.interval:g} s, so photos will be missing. Fly at "
                       f"{plan.trigger / camera.interval:.1f} m/s or slower.")
        if height > 120:
            out.append(f"The flying height is {height:.0f} m. Many countries allow 120 m above the ground without a "
                       "special permit: check the rule where you fly.")
        ways = [(a[-1], b[0]) for part, _ in parts for a, b in zip(part, part[1:])] if rings else []
        outside = [metres for metres in (flight.outside_length(a, b, rings, plan.spacing) for a, b in ways) if metres]
        if outside:
            out.append(f"Between two lines the drone crosses land outside the area {len(outside)} times, "
                       f"{sum(outside):.0f} m in total. Look for obstacles there.")
        if ground:
            slope = max(float((abs(np.diff(r[:, 2])) / np.hypot(*np.diff(r[:, :2], axis=0).T)).max()) for r in routes)
            if slope * speed > flight.CLIMB:
                out.append(f"On the steepest slope the drone has to climb or descend {slope * speed:.1f} m/s. Fly "
                           "slower there or increase the height.")
        return out

    @staticmethod
    def _report(file, name, crs, facts, table, total, warnings, camera, height, plan):
        report = Report("Flight plan", f"{name}, {crs.authid()} {crs.description()}")
        report.facts(facts)
        report.heading("Flights")
        report.table(["Flight", "Lines", "Photos", "Distance (m)", "Time (min)"],
                     table + ([["All", *total[1:]]] if len(table) > 1 else []), 1)
        report.text(f"The time counts climbing and landing at {flight.CLIMB:g} m/s and {flight.TURN:g} s for each stop "
                    "at the end of a line" + (
                        ", but not the way from the take-off point to the first line and back, because no take-off "
                        "point was given." if plan.start is None else
                        ", and the way from the take-off point and back.") + " It does not count wind.")
        if warnings:
            report.heading("Warnings")
            for warning in warnings:
                report.text(warning, note=True)
        report.heading("Before you fly")
        wide, deep = flight.footprint(camera, height)
        if height > 40:
            top = height / (height - 30)
            report.text(f"The overlap holds for the ground. At the top of trees of 30 m it is only "
                        f"{100 - 100 * plan.trigger * top / deep:.0f} % to the front and "
                        f"{100 - 100 * plan.spacing * top / wide:.0f} % to the side.")
        report.text("Heights count from the take-off point. Take off there, or from ground at the same elevation. "
                    "Without a terrain model the drone does not follow the ground.")
        report.text("Look for the tallest trees, masts and power lines: the flight must clear them with room to spare.")
        report.text("You stay responsible for airspace rules, permits, obstacles, terrain and a safe return height. "
                    "The mission files were not tested in a real flight: check the route in the app before take-off.")
        report.heading("Which app reads which file")
        for line in FILES:
            report.text(line)
        report.save(file, "Forestry Toolkit for QGIS")


class FlightPlan(_FlightPlan):
    NAME = "flightplan"
    TITLE = "Plan a mapping flight over an area"
    ICON = "/mActionCapturePolygon.svg"
    TAGS = "drone,uav,mission,survey,waypoint,litchi,dji,wpml,kmz,overlap,gsd,battery,misi terbang,jalur terbang"
    HELP = ("Plans parallel photo lines over an area with the overlap you ask for, in parts that fit one battery each. "
            "Concave areas and holes are followed.\n\n"
            "Method: resolution = height x sensor width / (focal length x image width); the size of a photo on the "
            "ground and the overlap give the distance between lines and photos. Without a direction, the one with the "
            "fewest lines is used. The overlap holds for the ground, it is smaller at the top of tall trees."
            + FLIGHT_HELP)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Survey area", POLYGON)
        self.add_flight()
        self.add_number("DIRECTION", "Flight direction (degrees from north)", None, 0, 360, optional=True,
                        help="Empty takes the direction with the fewest lines.", advanced=True)
        self.add_bool("CROSS", "Fly a second grid at right angles", False, advanced=True,
                      help="For 3D models of buildings and dense forest. Doubles the flying time.")
        self.add_number("MARGIN", "Margin around the area (m)", 0.0, 0, 10000, advanced=True,
                        help="Places at the edge appear in fewer photos. A margin of one line distance prevents that.")
        self.add_flight_outputs()

    def lines(self, parameters, context, feedback, source, crs, plan):
        area = QgsGeometry.unaryUnion([f.geometry() for f in features(source, crs, context, []) if f.hasGeometry()])
        if area.isEmpty():
            raise ValueError("The area layer has no polygons.")
        hectares = measurer(crs, context).measureArea(area) / 10000
        area = area.buffer(self.parameterAsDouble(parameters, "MARGIN", context), 8)
        rings, room = _rings(area), _rings(area.buffer(plan.spacing, 8))
        direction = self.optional_number(parameters, "DIRECTION", context)
        if direction is None:
            direction = flight.best_direction(rings, plan.spacing, feedback)
        turns = (0, 90) if self.parameterAsBool(parameters, "CROSS", context) else (0,)
        lines, here = [], plan.start
        for turn in turns:
            grid = [flight.stretch(line, plan.unit)
                    for line in flight.survey_lines(rings, plan.spacing, (direction + turn) % 180)]
            lines += flight.order_lines(grid, here, plan.start if turn == turns[-1] else None, room, plan.spacing)
            here = lines[-1][-1]
        return lines, room, [("Area (ha)", hectares), ("Lines", len(lines)),
                             ("Flight direction (degrees from north)", float(direction))]


class CorridorPlan(_FlightPlan):
    NAME = "corridorplan"
    TITLE = "Plan a mapping flight along a line"
    ICON = "/mActionCaptureLine.svg"
    TAGS = "drone,uav,mission,corridor,river,road,power line,pipeline,litchi,dji,wpml,koridor,sungai,jalan"
    HELP = ("Plans photo lines along a river, road, power line or boundary: as many parallel lines as the corridor "
            "width needs for the side overlap you ask for, in parts that fit one battery each.\n\n"
            "The line is smoothed by up to a tenth of the distance between two flight lines, so that small bends do "
            "not slow the drone down. At sharp bends the inner lines are shorter; a wider corridor covers the corner "
            "better."
            + FLIGHT_HELP)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Centre line", LINE)
        self.add_number("WIDTH", "Corridor width (m)", 100.0, 1, 20000)
        self.add_flight()
        self.add_flight_outputs()

    def lines(self, parameters, context, feedback, source, crs, plan):
        centre = QgsGeometry.unaryUnion([f.geometry() for f in features(source, crs, context, []) if f.hasGeometry()])
        if centre.isEmpty():
            raise ValueError("The line layer has no lines.")
        centre = centre.mergeLines().simplify(plan.spacing / 10)
        width = self.parameterAsDouble(parameters, "WIDTH", context)
        count = max(1, math.ceil(width / plan.spacing - flight.SLIVER))
        lanes = []
        for i in range(count):
            offset = (i - (count - 1) / 2) * plan.spacing
            for part in centre.asGeometryCollection():
                lane = part.offsetCurve(offset, 8, Qgis.JoinStyle.Miter, 2) if offset else part
                for piece in lane.asGeometryCollection():
                    line = np.array([(p.x(), p.y()) for p in piece.asPolyline()])
                    if len(line) > 1 and flight.distances(line)[-1] > plan.spacing / 10:
                        lanes.append(flight.stretch(line, plan.unit))
        if not lanes:
            raise ValueError("The line is too short to plan a flight.")
        lines = flight.order_lines(lanes, plan.start, plan.start)
        facts = [("Corridor width (m)", width), ("Lines side by side", count)]
        if count == 1:
            feedback.pushWarning("One line of photos covers the corridor. A model from a single line can bend: measure "
                                 "ground control points, or plan at least two lines with a wider corridor.")
        return lines, None, facts


def _rings(area):
    """All outer and inner rings of a polygon geometry as (n, 2) arrays."""
    polygons = area.asMultiPolygon() if area.isMultipart() else [area.asPolygon()]
    return [np.array([(p.x(), p.y()) for p in ring]) for polygon in polygons for ring in polygon]


def _polygon(corners):
    points = [QgsPointXY(x, y) for x, y in corners]
    return QgsGeometry.fromPolygonXY([points + points[:1]])


class PhotoFootprints(ForestryAlgorithm):
    NAME = "photofootprints"
    TITLE = "Ground footprints of drone photos"
    GROUP = "drone"
    ICON = "/mActionAddImage.svg"
    TAGS = "drone,uav,photo,exif,xmp,footprint,coverage,jejak foto,cakupan"
    HELP = ("Draws the piece of ground that every photo of a folder shows, from the GPS position, height and camera "
            "direction in the photo files. Use it to see what a flight covered, and as input for 'Check photo overlap "
            "and gaps'.\n\n"
            "DJI drones write the height above the take-off point and the direction of the camera into every photo. "
            "For other drones enter the flying height; without a direction in the photo, the way to the next photo is "
            "used and the field yaw_from says 'course'.\n\n"
            "The ground is taken as flat and level with the take-off point, so footprints are too large over hills and "
            "too small over valleys. The size comes from the 35 mm equivalent focal length in the photo, which can be "
            "wrong by about 4 %; choose the camera for a better value.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_file("FOLDER", "Folder with photos", folder=True)
        self.add_bool("RECURSIVE", "Also look in subfolders", True)
        self.add_number("HEIGHT", "Flying height above the ground (m)", None, 1, 10000, optional=True,
                        help="Empty uses the height above the take-off point that DJI drones write into the photo.")
        self.add_enum("CAMERA", "Camera", ["Read from the photo"] + [c.name for c in flight.CAMERAS], advanced=True)
        self.add_sink("OUTPUT", "Photo footprints", POLYGON)
        self.add_sink("SKIPPED", "Photos without a footprint", TABLE, optional=True)

    def compute(self, parameters, context, feedback):
        files = photos.find(self.parameterAsFile(parameters, "FOLDER", context),
                            self.parameterAsBool(parameters, "RECURSIVE", context))
        if not files:
            raise ValueError("There are no photos (JPEG, PNG, TIFF or WebP) in this folder.")
        found, skipped = [], []
        for i, file in enumerate(files):
            step(feedback, i, len(files))
            tags = photos.read_tags(file)
            if tags is None or tags["lon"] is None:
                skipped.append((file, "not a readable image" if tags is None else "no GPS position"))
            else:
                found.append((file, tags))
        if not found:
            raise ValueError(f"None of the {len(files)} photos has a GPS position.")
        found.sort(key=lambda pair: (pair[1]["time"] or datetime.min, pair[0]))
        crs = QgsCoordinateReferenceSystem(f"EPSG:{utm_epsg(found[0][1]['lon'], found[0][1]['lat'])}")
        move = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), crs, context.transformContext())
        places = [move.transform(QgsPointXY(tags["lon"], tags["lat"])) for _, tags in found]
        given = self.optional_number(parameters, "HEIGHT", context)
        index = self.parameterAsEnum(parameters, "CAMERA", context)
        camera = flight.CAMERAS[index - 1] if index else None
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("photo", str), ("time", datetime), ("height_m", float), ("yaw", float), ("pitch", float),
            ("yaw_from", str)], Qgis.WkbType.Polygon, crs)
        count = 0
        for i, ((file, tags), place) in enumerate(zip(found, places)):
            height = tags["relative"] if given is None else given
            view = (camera.width / camera.focal, camera.height / camera.focal) if camera else tags["view"]
            yaw, origin = tags["yaw"], "photo"
            if yaw is None and len(places) > 1:
                a, b = (places[i], places[i + 1]) if i + 1 < len(places) else (places[i - 1], places[i])
                yaw, origin = a.azimuth(b), "course"
            pitch = -90.0 if tags["pitch"] is None else tags["pitch"]
            reason = ("no height: enter the flying height" if not height or height <= 0 else
                      "no focal length: choose the camera" if view is None else
                      "no camera direction" if yaw is None else "")
            corners = None if reason else photos.ground_corners(height, yaw, pitch, view)
            if corners is None:
                skipped.append((file, reason or "the camera looks at the horizon"))
                continue
            count += 1
            add_feature(sink, _polygon(corners + (place.x(), place.y())), [
                file, tags["time"] and QDateTime(tags["time"]), round(height, 1), round(yaw % 360, 1), round(pitch, 1),
                origin])
        feedback.pushInfo(f"Photos: {len(files)}   footprints: {count}")
        for reason, number in Counter(reason for _, reason in skipped).most_common():
            feedback.pushWarning(f"{number} photos were left out: {reason}")
        self.style(context, dest, lambda layer: single(layer, "#00b0ff"))
        result = {"OUTPUT": dest, "COUNT": count, "SKIPPED_COUNT": len(skipped)}
        if parameters.get("SKIPPED"):
            table, result["SKIPPED"] = self.sink(parameters, "SKIPPED", context, [("photo", str), ("reason", str)],
                                                 Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem())
            for row in skipped:
                add_feature(table, None, row)
        return result


class SurveyCoverage(ForestryAlgorithm):
    NAME = "surveycoverage"
    TITLE = "Check photo overlap and gaps"
    GROUP = "drone"
    ICON = "/algorithms/mAlgorithmUnion.svg"
    TAGS = "drone,uav,overlap,coverage,gap,quality,photogrammetry,tumpang tindih,celah,cakupan"
    HELP = ("Counts how many photos show each place of an area and draws the places with too few. Use the planned "
            "photo footprints of a flight plan before the flight, or the footprints of the real photos while you are "
            "still in the field.\n\n"
            "Plan for five photos or more at every place: the quality report of Pix4Dmapper shows such places in green "
            "and warns that places with fewer can give poor results. The count uses a grid of about four million "
            "cells, so the edges are exact to one cell.\n\n"
            "It only looks at the geometry. Blurred photos, wind in the trees or water can still make a model fail.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Photo footprints", POLYGON)
        self.add_source("AREA", "Area that must be covered", POLYGON)
        self.add_number("MINIMUM", "Photos needed for every place", 5, 1, 1000, integer=True)
        self.add_number("CELL", "Cell size (m)", None, 0.01, 1000, optional=True, advanced=True,
                        help="Empty chooses it from the size of the area, 0.25 m or more.")
        self.add_sink("OUTPUT", "Places with too few photos", POLYGON)
        self.add_raster_out("COUNT", "Number of photos", optional=True, default_on=False)

    def compute(self, parameters, context, feedback):
        source, area_source = (self.source(parameters, name, context) for name in ("INPUT", "AREA"))
        if not source.sourceCrs().isValid():
            raise ValueError("Set the footprint layer's coordinate reference system before checking coverage.")
        crs = metric_crs(area_source.sourceCrs(), area_source.sourceExtent(), context)
        area = QgsGeometry.unaryUnion([
            f.geometry() for f in features(area_source, crs, context, []) if f.hasGeometry()])
        if area.isEmpty():
            raise ValueError("The area layer has no polygons.")
        box, minimum = area.boundingBox(), self.parameterAsInt(parameters, "MINIMUM", context)
        cell = self.optional_number(parameters, "CELL", context)
        cell = max(0.25, math.sqrt(box.width() * box.height() / 4e6)) if cell is None else cell
        grid = SimpleNamespace(width=math.ceil(box.width() / cell), height=math.ceil(box.height() / cell),
                               gt=(box.xMinimum(), cell, 0.0, box.yMaximum(), 0.0, -cell), wkt=crs.toWkt())
        if grid.width * grid.height > 1e8:
            raise ValueError("The cell size is too small for this area. Leave it empty or enter a larger one.")
        prints = [bytes(f.geometry().asWkb()) for f in features(source, crs, context, []) if f.hasGeometry()]
        if not prints:
            raise ValueError("The footprint layer has no polygons.")
        feedback.pushInfo(f"Footprints: {len(prints)}   cell size: {cell:.2f} m")
        step(feedback, 1, 4)
        inside = rasterize([bytes(area.asWkb())], grid) > 0
        if not inside.any():
            raise ValueError("No grid cell centre lies inside the area. Use a smaller cell size.")
        step(feedback, 2, 4)
        count = photos.overlap(prints, grid)
        step(feedback, 3, 4)
        few = inside & (count < minimum)
        covered, enough = (float((count[inside] >= n).mean()) for n in (1, minimum))
        hectares = measurer(crs, context).measureArea(area) / 10000

        sink, dest = self.sink(parameters, "OUTPUT", context, [("class", str), ("area_ha", float)],
                               Qgis.WkbType.Polygon, crs)
        for value, wkb in polygonize(np.where(few, np.where(count > 0, 2, 1), 0), grid):
            step(feedback, 3, 4)
            geometry = QgsGeometry()
            geometry.fromWkb(wkb)
            add_feature(sink, geometry, [
                "too few photos" if value == 2 else "no photo", round(geometry.area() / 10000, 4)])
        feedback.pushInfo(f"Area: {hectares:.2f} ha")
        feedback.pushInfo(f"In at least one photo: {covered:.1%}")
        feedback.pushInfo(f"In at least {minimum} photos: {enough:.1%}, too few on {hectares * (1 - enough):.2f} ha")
        feedback.pushInfo(f"Photos per place: median {np.median(count[inside]):.0f}, most {count[inside].max()}")
        self.style(context, dest, lambda layer: categories(layer, "class", {
            "no photo": "#d50000", "too few photos": "#ff9100"}))
        result = {"OUTPUT": dest, "COVERED_PCT": 100 * covered, "ENOUGH_PCT": 100 * enough,
                  "GAP_HA": hectares * (1 - enough)}
        if parameters.get("COUNT"):
            result["COUNT"] = self.parameterAsOutputLayer(parameters, "COUNT", context)
            save(result["COUNT"], np.where(inside, count, -1), grid, gdal.GDT_Int32, -1)
        feedback.setProgress(100)
        return result


ALGORITHMS = [FlightPlan, CorridorPlan, PhotoFootprints, SurveyCoverage]
