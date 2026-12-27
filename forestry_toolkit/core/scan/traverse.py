"""Boundaries from bearings and distances, the way a deed or a field book gives them (COGO)."""
import re

import numpy as np

from ..coords import parse_angle

# U, T and B are the Indonesian letters for north, east and west; S is south in both languages.
_QUADRANT = re.compile(r"\s*([NSU])\s*(\d.*?)\s*([EWTB])\s*", re.IGNORECASE)


def azimuth(value):
    """
    Degrees clockwise from north, from an azimuth (125.504, "125 30 15", "125°30'15\"") or a quadrant bearing
    ("N 45 30 00 E", "S 88-16-11 E", "S 45.5° W").
    """
    text = re.sub(r"(?<=\d)\s*-\s*(?=\d)", " ", str(value))  # 88-16-11 is degrees, minutes, seconds
    quadrant = _QUADRANT.fullmatch(text)
    angle, axis = parse_angle(quadrant[2] if quadrant else text)
    if quadrant:
        if not 0 <= angle <= 90:
            raise ValueError(f"'{value}': the angle of a quadrant bearing lies between 0 and 90 degrees.")
        north, east = quadrant[1].upper() != "S", quadrant[3].upper() in "ET"
        angle = angle if north else 180 - angle
        return angle if east else (360 - angle) % 360
    if axis or not 0 <= angle <= 360:
        raise ValueError(f"'{value}' is no bearing. Write an azimuth from 0 to 360 degrees or a quadrant bearing such "
                         "as N 45 30 00 E.")
    return angle % 360


def traverse(azimuths, distances, closed=True, adjust=False):
    """
    Corner points relative to the start, one more than there are legs, and what the closure looks like.

    adjust spreads the closure error over the legs in proportion to their length: the compass rule of Bowditch (1808),
    which assumes that angles and distances are equally accurate. Returns (points (n + 1, 2), dictionary with length,
    error, direction of the error in degrees, and ratio: length / error, None when it closes exactly).
    """
    angle, distances = np.radians(np.asarray(azimuths, float)), np.asarray(distances, float)
    path = np.vstack([[0.0, 0.0], np.cumsum(np.c_[np.sin(angle), np.cos(angle)] * distances[:, None], axis=0)])
    total, miss = float(distances.sum()), path[-1].copy()
    error = float(np.hypot(*miss))
    if closed and adjust:
        path -= miss * (np.r_[0, np.cumsum(distances)] / total)[:, None]
        path[-1] = 0
    return path, {"length": total, "error": error, "direction": float(np.degrees(np.arctan2(*miss)) % 360),
                  "ratio": total / error if error > 1e-9 * total else None}
