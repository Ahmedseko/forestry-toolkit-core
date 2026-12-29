"""
Files for flight apps and GPS receivers: Litchi CSV, KML, DJI WPML (KMZ) and GPX 1.1.

All coordinates are WGS 84 longitude and latitude in degrees. No QGIS import.
"""
import csv
import re
import xml.etree.ElementTree as ET  # nosec B405  # only writes XML, never parses
import zipfile
from collections import namedtuple

# height: metres above the take-off point; photo_m: metres between photos on the way to the next waypoint, 0 for none
Waypoint = namedtuple("Waypoint", "lon lat height heading photo_m")

KML = "http://www.opengis.net/kml/2.2"
WPML = "http://www.dji.com/wpmz/1.0.2"  # as in the sample of the DJI documentation; later versions stay compatible

# Name, drone type, drone sub type, camera type and the lens whose photos are kept, from "Product Support" and
# "Common Element" of the DJI Cloud API documentation. "visable" is DJI's own spelling.
DRONES = (
    ("DJI Mavic 3 Enterprise", 77, 0, 66, "visable"),
    ("DJI Mavic 3 Thermal", 77, 1, 67, "visable"),
    ("DJI Mavic 3 Multispectral", 77, 2, 68, "visable,narrow_band"),
    ("DJI Matrice 4E", 99, 0, 88, "visable"),
    ("DJI Matrice 4T", 99, 1, 89, "visable"),
    ("DJI Matrice 30", 67, 0, 52, "wide"),
    ("DJI Matrice 30T", 67, 1, 53, "wide"),
    ("DJI Matrice 300 RTK with Zenmuse H20T", 60, 0, 43, "wide"),
    ("DJI Matrice 350 RTK with Zenmuse H20T", 89, 0, 43, "wide"),
    ("DJI Matrice 350 RTK with Zenmuse H30T", 89, 0, 83, "wide"),
    ("DJI Matrice 400 with Zenmuse H30T", 103, 0, 83, "wide"),
)


# The C0 controls that XML 1.0 forbids (all but tab, line feed, carriage return) and two non-characters. CodeQL's
# py/overly-large-range flags the range \x0e-\x1f as suspicious; it is meant, and test_drone checks every code point.
_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")  # one of these makes a whole XML file unreadable


def _fill(parent, content):
    """Add (name, value) pairs as child elements; a list as value holds children of its own."""
    for name, value in content:
        child = ET.SubElement(parent, name)
        if isinstance(value, list):
            _fill(child, value)
        else:
            child.text = _FORBIDDEN.sub("", str(value))


def _wpml(**elements):
    return [(f"wpml:{name}", value) for name, value in elements.items()]


def _document(content, **namespaces):
    root = ET.Element("kml", {"xmlns": KML, **{f"xmlns:{k}": v for k, v in namespaces.items()}})
    _fill(root, [("Document", content)])
    ET.indent(root)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


def kml(path, parts, title):
    """
    One line per part for Google Earth and other map viewers.

    Heights count from the take-off point but are drawn above the ground, because KML knows no take-off point.
    """
    content = [("name", title)]
    for i, waypoints in enumerate(parts):
        line = " ".join(f"{p.lon:.8f},{p.lat:.8f},{p.height:.1f}" for p in waypoints)
        content.append(("Placemark", [("name", f"Part {i + 1}"), ("LineString", [
            ("altitudeMode", "relativeToGround"), ("coordinates", line)])]))
    with open(path, "wb") as f:
        f.write(_document(content))


def litchi(path, waypoints, speed):
    """
    Litchi mission with the 46 columns Litchi writes itself. Camera straight down, heights above the take-off point.

    In a column that is not used, -1 means "none". Path mode, heading mode and the action at the end are settings of the
    mission in Litchi, the file cannot hold them.
    """
    if max(p.photo_m for p in waypoints) > 100:
        raise ValueError("Litchi takes photos at most 100 m apart. Raise the front overlap or fly lower.")
    header = ["latitude", "longitude", "altitude(m)", "heading(deg)", "curvesize(m)", "rotationdir", "gimbalmode",
              "gimbalpitchangle"]
    header += [f"{kind}{i}" for i in range(1, 16) for kind in ("actiontype", "actionparam")]
    header += ["altitudemode", "speed(m/s)", "poi_latitude", "poi_longitude", "poi_altitude(m)", "poi_altitudemode",
               "photo_timeinterval", "photo_distinterval"]
    with open(path, "w", newline="", encoding="ascii") as f:
        out = csv.writer(f)
        out.writerow(header)
        for p in waypoints:
            # gimbal mode 2 is "interpolate": -90 at every waypoint keeps the camera down all the way
            out.writerow([f"{p.lat:.8f}", f"{p.lon:.8f}", f"{p.height:.1f}", f"{p.heading:.1f}", 0, 0, 2, -90]
                         + [-1, 0] * 15 + [0, f"{speed:.1f}", 0, 0, 0, 0, -1, f"{p.photo_m:.2f}" if p.photo_m else -1])


def dji(path, waypoints, speed, height, drone):
    """
    DJI waypoint route as a KMZ that holds wpmz/template.kml. drone is a row of DRONES.

    DJI Pilot 2 and FlightHub 2 make the second file of the format, waylines.wpml, from this one. The drone takes off
    straight up to the flying height, stops at the ends of a line, passes other points without stopping, takes photos by
    distance, and flies home when the route ends or the remote control signal is lost.
    """
    _, kind, sub_kind, camera, lens = drone
    mission = _wpml(
        flyToWaylineMode="safely", finishAction="goHome", exitOnRCLost="executeLostAction",
        executeRCLostAction="goBack", takeOffSecurityHeight=round(max(height, 20.0), 1),
        globalTransitionalSpeed=round(speed, 1), droneInfo=_wpml(droneEnumValue=kind, droneSubEnumValue=sub_kind),
        payloadInfo=_wpml(payloadEnumValue=camera, payloadSubEnumValue=0, payloadPositionIndex=0))
    folder = _wpml(
        templateType="waypoint", templateId=0, waylineCoordinateSysParam=_wpml(
            coordinateMode="WGS84", heightMode="relativeToStartPoint", positioningType="GPS"),
        autoFlightSpeed=round(speed, 1), globalHeight=round(height, 1), caliFlightEnable=0, gimbalPitchMode="manual",
        globalWaypointHeadingParam=_wpml(
            waypointHeadingMode="followWayline", waypointHeadingAngle=0, waypointPoiPoint="0.000000,0.000000,0.000000",
            waypointHeadingPathMode="followBadArc", waypointHeadingPoiIndex=0),
        globalWaypointTurnMode="toPointAndStopWithDiscontinuityCurvature", globalUseStraightLine=1)
    groups = 0
    for i, p in enumerate(waypoints):
        on_line, was_on_line = p.photo_m > 0, i > 0 and waypoints[i - 1].photo_m > 0
        point = [("Point", [("coordinates", f"{p.lon:.8f},{p.lat:.8f}")])] + _wpml(
            index=i, ellipsoidHeight=round(p.height, 1), height=round(p.height, 1), useGlobalHeight=0, useGlobalSpeed=1,
            useGlobalHeadingParam=1)
        if i > 0 and on_line == was_on_line:
            point += _wpml(useGlobalTurnParam=0, waypointTurnParam=_wpml(
                waypointTurnMode="toPointAndPassWithContinuityCurvature", waypointTurnDampingDist=1))
        else:
            point += _wpml(useGlobalTurnParam=1)
        point += _wpml(useStraightLine=1)
        actions = []
        if i == 0:
            actions.append((0, [("wpml:actionTriggerType", "reachPoint")], "gimbalRotate", _wpml(
                gimbalHeadingYawBase="north", gimbalRotateMode="absoluteAngle", gimbalPitchRotateEnable=1,
                gimbalPitchRotateAngle=-90, gimbalRollRotateEnable=0, gimbalRollRotateAngle=0, gimbalYawRotateEnable=0,
                gimbalYawRotateAngle=0, gimbalRotateTimeEnable=0, gimbalRotateTime=0, payloadPositionIndex=0)))
        if on_line and not was_on_line:
            last = next(j for j in range(i, len(waypoints)) if not waypoints[j].photo_m)
            actions.append((last, _wpml(actionTriggerType="multipleDistance", actionTriggerParam=round(p.photo_m, 2)),
                            "takePhoto", _wpml(payloadPositionIndex=0, fileSuffix="map", useGlobalPayloadLensIndex=1)))
        for last, trigger, function, settings in actions:
            point += _wpml(actionGroup=_wpml(
                actionGroupId=groups, actionGroupStartIndex=i, actionGroupEndIndex=last, actionGroupMode="sequence",
                actionTrigger=trigger, action=_wpml(actionId=0, actionActuatorFunc=function,
                                                    actionActuatorFuncParam=settings)))
            groups += 1
        folder.append(("Placemark", point + _wpml(isRisky=0)))
    folder += _wpml(payloadParam=_wpml(payloadPositionIndex=0, imageFormat=lens))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("wpmz/template.kml", _document(_wpml(missionConfig=mission) + [("Folder", folder)], wpml=WPML))


def gpx(path, items, kind):
    """
    GPX 1.1 for GPS receivers. kind is "wpt" (waypoints), "rte" (routes) or "trk" (tracks).

    items are (name, description, points), points being (lon, lat) or (lon, lat, height) tuples.
    """
    root = ET.Element("gpx", {"xmlns": "http://www.topografix.com/GPX/1/1", "version": "1.1",
                              "creator": "Forestry Toolkit for QGIS"})
    for name, description, points in items:
        texts = [(tag, value) for tag, value in (("name", name), ("desc", description)) if value]
        if kind != "wpt":
            parent = ET.SubElement(root, kind)
            _fill(parent, texts)
            parent = ET.SubElement(parent, "trkseg") if kind == "trk" else parent
        for lon, lat, *height in points:
            point = ET.SubElement(root if kind == "wpt" else parent, kind if kind == "wpt" else kind + "pt",
                                  lat=f"{lat:.8f}", lon=f"{lon:.8f}")
            _fill(point, [("ele", f"{h:.2f}") for h in height] + (texts if kind == "wpt" else []))
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
