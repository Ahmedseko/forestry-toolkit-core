"""
NASA FIRMS active fire points: which requests to send and strict reading of the answers. It sends nothing itself.

Read in December 2026 at https://firms.modaps.eosdis.nasa.gov: /api/area/, /api/data_availability/, /api/openapi.yaml,
/content/descriptions/FIRMS_VIIRS_Firehotspots.html and FIRMS_MODIS_Firehotspots.html.
"""
import csv
import json
import re
from collections import namedtuple
from datetime import date, datetime, timedelta
from itertools import groupby

from .raster import metres_per_degree

API = "https://firms.modaps.eosdis.nasa.gov/"
MAX_DAYS = 5  # longest period of one request
PRODUCTS = {"VIIRS NOAA-20": "VIIRS_NOAA20", "VIIRS NOAA-21": "VIIRS_NOAA21", "VIIRS S-NPP": "VIIRS_SNPP",
            "MODIS Terra and Aqua": "MODIS"}
CONFIDENCE = ("low", "nominal", "high")

NOTE = ("A hotspot is a thermal anomaly somewhere in a pixel of about 375 m (VIIRS) or 1 km (MODIS). It is not proof "
        "of a fire and not a burned area: volcanoes, gas flares, factories and hot bare ground give hotspots too, and "
        "clouds, smoke or a short, small fire can hide one. Check it in the field or on a detailed image.")
CREDIT = ("We acknowledge the use of data and/or imagery from NASA's Fire Information for Resource Management System "
          "(FIRMS) (https://earthdata.nasa.gov/firms), part of NASA's Land, Atmosphere Near real-time Capability for "
          "Earth observations (LANCE) and NASA's Earth Science Data and Information System (ESDIS).")

Fire = namedtuple("Fire", "lat lon utc satellite instrument confidence percent frp daynight kind")

_COLUMNS = ("latitude", "longitude", "acq_date", "acq_time", "satellite", "instrument", "confidence", "frp", "daynight")
_SATELLITES = {"N": "S-NPP", "N20": "NOAA-20", "N21": "NOAA-21", "T": "Terra", "A": "Aqua"}
# Column "type" of the standard products
_KINDS = {"0": "vegetation fire", "1": "volcano", "2": "other static source", "3": "offshore"}


# ---- requests
def status_url(key):
    return f"{API}mapserver/mapkey_status/?MAP_KEY={key}"


def availability_url(key):
    return f"{API}api/data_availability/csv/{key}/ALL"


def area_url(key, source, box, first, days):
    """Fires of days days, starting with first. box is (west, south, east, north) in degrees."""
    return f"{API}api/area/csv/{key}/{source}/{','.join(f'{v:.5f}' for v in box)}/{days}/{first.isoformat()}"


def search_box(west, south, east, north, km=0.0):
    """
    The box enlarged by km on every side and cut at the edge of the map.

    shortcut: nothing is searched beyond the 180° meridian, search both sides separately when an area lies across it.
    """
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):  # also refuses NaN
        raise ValueError("The search area has no valid position on the globe. Check the coordinate reference system of "
                         "the layer or map.")
    dx, dy = metres_per_degree(min(max(abs(south), abs(north)), 89.0))
    dx, dy = km * 1000 / dx, km * 1000 / dy
    return max(west - dx, -180.0), max(south - dy, -90.0), min(east + dx, 180.0), min(north + dy, 90.0)


def plan(products, first, last, available):
    """
    ([(source, first day, days)], [(product, first day, last day)]): the requests, and the periods without data.

    The standard product (SP) is better calibrated and replaces the near real-time one (NRT) after some months, so it is
    used for every day it has. available is the result of parse_availability().
    """
    def source_of(product, day):
        for source in (product + "_SP", product + "_NRT"):
            if source in available and available[source][0] <= day <= available[source][1]:
                return source

    requests, gaps = [], []
    for product in products:
        days = [first + timedelta(n) for n in range((last - first).days + 1)]
        for source, period in groupby(days, lambda day: source_of(product, day)):
            period = list(period)
            if source is None:
                gaps.append((product, period[0], period[-1]))
                continue
            for i in range(0, len(period), MAX_DAYS):
                requests.append((source, period[i], len(period[i:i + MAX_DAYS])))
    return requests, gaps


# ---- answers
def parse_status(data):
    """(transactions left, limit per 10 minutes) of a MAP_KEY."""
    try:
        status = json.loads(data)
        return int(status["transaction_limit"]) - int(status["current_transactions"]), int(status["transaction_limit"])
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"FIRMS does not accept this MAP_KEY. {_said(data)}") from e


def parse_availability(data):
    """{source: (first day, last day)}. One day is added to NRT, because the list can lag behind the newest points."""
    days = {row["data_id"]: (date.fromisoformat(row["min_date"]), date.fromisoformat(row["max_date"]))
            for _, row in _table(data, ("data_id", "min_date", "max_date"))}
    return {k: (a, b + timedelta(1) if k.endswith("_NRT") else b) for k, (a, b) in days.items()}


def parse_fires(data):
    """List of Fire. A line that cannot be read is an error, because a fire must never get lost silently."""
    fires = []
    for line, row in _table(data, _COLUMNS):
        try:
            lat, lon, utc = float(row["latitude"]), float(row["longitude"]), moment(row["acq_date"], row["acq_time"])
            if utc is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("date or position")
            level, percent = confidence(row["confidence"])
            frp = float(row["frp"]) if row["frp"] else None
        except ValueError as e:
            raise ValueError(f"Line {line} of the FIRMS answer cannot be read ({e}): {','.join(row.values())}") from e
        fires.append(Fire(lat, lon, utc, _SATELLITES.get(row["satellite"], row["satellite"]), row["instrument"], level,
                          percent, frp, {"D": "day", "N": "night"}.get(row["daynight"], row["daynight"]),
                          _KINDS.get(row.get("type"))))
    return fires


def confidence(text):
    """
    (class, percent). VIIRS gives a letter and no percent; MODIS gives 0-100 %, with the classes of table 11 in its user
    guide: https://modis-land.gsfc.nasa.gov/pdf/MODIS_C6_C6.1_Fire_User_Guide_1.0.pdf
    """
    if text.isdigit() and int(text) <= 100:
        return CONFIDENCE[(int(text) >= 30) + (int(text) >= 80)], int(text)
    for name in CONFIDENCE:
        if text.lower() in (name, name[0]):
            return name, None
    raise ValueError(f"unknown confidence '{text}'")


def moment(day, clock=""):
    """
    UTC datetime of a date text with an optional time, or None. Reads "2026-12-01", "2026/12/01 05:30:00+07" and
    "2026-12-01T05:30:00Z"; a text without zone is taken as UTC. clock is "634", "0634" or "06:34" for a date alone.
    """
    day, clock = day.strip(), clock.strip()
    if clock.isdigit():
        clock = f"{clock.zfill(4)[:2]}:{clock.zfill(4)[2:]}"
    found = re.fullmatch(r"(\d{4})[-/](\d\d?)[-/](\d\d?)(?:[T ](\d\d?):(\d\d)(?::(\d\d)(?:\.\d+)?)?"
                         r" ?(?:Z|UTC|([+-]\d\d):?(\d\d)?)?)?", f"{day[:10]} {clock}" if clock else day)
    if not found:
        return None
    *numbers, zone_h, zone_m = found.groups(default="0")
    try:
        local = datetime(*map(int, numbers))
    except ValueError:
        return None
    return local - timedelta(hours=int(zone_h), minutes=int(zone_h[0] + zone_m if zone_h[0] in "+-" else 0))


def _table(data, columns):
    """(line number, {column: text}) per line. FIRMS sends its error messages as plain text with HTTP status 200."""
    lines = csv.reader(data.decode("utf-8-sig", "replace").strip().splitlines())
    header = next(lines, [])
    if not set(columns) <= set(header):
        raise ValueError(f"FIRMS sent a message instead of data. {_said(data)}")
    for number, line in enumerate(lines, 2):
        if len(line) != len(header):
            raise ValueError(f"Line {number} of the FIRMS answer is incomplete. The download was probably cut off, so "
                             "run the tool again.")
        yield number, dict(zip(header, line))


def _said(data):
    text = " ".join(re.sub(r"<[^>]*>", " ", data.decode("utf-8", "replace")).split())
    return f'It says: "{text[:300]}"' if text else "The answer is empty."
