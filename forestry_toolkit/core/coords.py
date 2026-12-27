"""UTM zones and coordinate text. No QGIS import."""
import re


def utm_zone(lon, lat):
    """UTM zone number, with the Norway and Svalbard exceptions."""
    if not (-180 <= lon <= 180 and -80 <= lat <= 84):
        raise ValueError(f"UTM is not defined at longitude {lon:.4f}, latitude {lat:.4f} (valid: 80 S to 84 N).")
    if 56 <= lat < 64 and 3 <= lon < 12:
        return 32
    if lat >= 72 and 0 <= lon < 42:
        return 31 if lon < 9 else 33 if lon < 21 else 35 if lon < 33 else 37
    return min(int((lon + 180) // 6) + 1, 60)


def utm_epsg(lon, lat):
    """EPSG code of the WGS 84 UTM zone that contains the point."""
    return (32600 if lat >= 0 else 32700) + utm_zone(lon, lat)


_NUMBER = r"[-+]?\d+(?:[.,]\d+)?"
_LETTER = "LS|LU|BT|BB|[NSEWUTB]"
_ANGLE = re.compile(
    rf"(?P<h1>{_LETTER})?\s*(?P<d>{_NUMBER})\s*(?:[°ºd]|deg)?\s*"
    rf"(?:(?P<m>\d+(?:[.,]\d+)?)\s*['′’m]\s*)?(?:(?P<s>\d+(?:[.,]\d+)?)\s*(?:\"|″|”|''|s)\s*)?(?P<h2>{_LETTER})?",
    re.IGNORECASE)


def parse_angle(text):
    """
    Decimal degrees from "-1.2345", "1 14 4.2 S" style text with degree signs, or "S 1° 14.07'".

    Returns (value, axis), axis being "lat", "lon" or None when the text has no hemisphere letter.
    """
    text = str(text).strip()
    match = _ANGLE.fullmatch(text)
    if not match:
        parts = re.fullmatch(rf"({_LETTER})?\s*({_NUMBER})\s+(\d+(?:[.,]\d+)?)(?:\s+(\d+(?:[.,]\d+)?))?\s*({_LETTER})?",
                             text, re.IGNORECASE)
        if not parts:
            raise ValueError(f"Cannot read '{text}' as an angle.")
        h1, d, m, s, h2 = parts.groups()
    else:
        h1, d, m, s, h2 = match.group("h1", "d", "m", "s", "h2")
    d, m, s = (float(v.replace(",", ".")) if v else 0.0 for v in (d, m, s))
    if m >= 60 or s >= 60:
        raise ValueError(f"Minutes and seconds must be below 60 in '{text}'.")
    letter = (h1 or h2 or "").upper()
    letter = {"LS": "S", "LU": "N", "BT": "E", "BB": "W"}.get(letter, letter)  # as on Indonesian maps
    value = abs(d) + m / 60 + s / 3600
    # U/T/B are the Indonesian letters for north, east and west; S is south in both languages.
    if letter in ("S", "W", "B") or (not letter and (d < 0 or text.startswith("-"))):
        value = -value
    axis = "lat" if letter in ("N", "S", "U") else "lon" if letter in ("E", "W", "T", "B") else None
    return value, axis


def format_dms(value, axis):
    """12.5 -> 12°30'00.00"N (axis "lat") or ...E (axis "lon")."""
    hundredths = round(abs(value) * 360000)
    degrees, rest = divmod(hundredths, 360000)
    minutes, seconds = divmod(rest, 6000)
    letter = ("N" if value >= 0 else "S") if axis == "lat" else ("E" if value >= 0 else "W")
    return f"{degrees}°{minutes:02d}'{seconds / 100:05.2f}\"{letter}"
