"""
Photos: position and camera direction from EXIF and DJI XMP, the ground a photo shows, and coordinates printed on it.

GDAL reads the images and their tags, so no extra package is needed. No QGIS import.
"""
import math
import os
import re
import subprocess  # nosec B404  # runs the Tesseract the user chose
from datetime import datetime
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from scipy import ndimage

from .raster import memory_layer

SUFFIXES = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")
_NUMBER = r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?"


def find(folder, recursive=True):
    """Photo files of a folder in name order."""
    pattern = "**/*" if recursive else "*"
    return sorted(str(p) for p in Path(folder).glob(pattern) if p.suffix.lower() in SUFFIXES and p.is_file())


def _open(path):
    try:
        # An empty sibling list keeps GDAL from listing a folder of a thousand photos again for every photo.
        return gdal.OpenEx(str(path), gdal.OF_RASTER, sibling_files=[])
    except RuntimeError:
        return None


# ---- tags

def read_tags(path):
    """
    What a photo says about itself, as a dictionary; None when the file is not a readable image.

    lon, lat: WGS 84 degrees. relative: height above the take-off point in metres (DJI). yaw: where the top of the image
    points, degrees from north. pitch: -90 is straight down. view: width and height of the ground seen from 1 m straight
    above it. time: datetime. Anything the photo does not say is None.
    """
    ds = _open(path)
    if ds is None:
        return None
    exif = {k[5:]: v for k, v in (ds.GetMetadata() or {}).items() if k.startswith("EXIF_")}
    xmp = "".join(ds.GetMetadata("xml:XMP") or [])

    def number(tag):
        found = re.search(_NUMBER, exif.get(tag, ""), re.IGNORECASE)
        return float(found.group()) if found else None

    def dji(tag):
        found = re.search(rf"drone-dji:{tag}(?:=\"|>)\s*({_NUMBER})", xmp, re.IGNORECASE)
        return float(found.group(1)) if found else None

    def angle(tag):
        parts = [float(v) for v in re.findall(_NUMBER, exif.get(tag, ""), re.IGNORECASE)]
        if len(parts) != 3:
            return None
        value = parts[0] + parts[1] / 60 + parts[2] / 3600
        return -value if exif.get(tag + "Ref", "").strip().upper() in ("S", "W") else value

    lon, lat = angle("GPSLongitude"), angle("GPSLatitude")
    if lon is None or lat is None or lon == lat == 0:  # cameras without a fix often write 0, 0
        lon = lat = None
    try:
        time = datetime.strptime(exif.get("DateTimeOriginal", exif.get("DateTime", ""))[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        time = None
    return {"lon": lon, "lat": lat, "time": time, "relative": dji("RelativeAltitude"),
            "yaw": number("GPSImgDirection") if dji("GimbalYawDegree") is None else dji("GimbalYawDegree"),
            "pitch": dji("GimbalPitchDegree"),
            "view": _view(ds.RasterXSize, ds.RasterYSize, dji("CalibratedFocalLength"),
                          number("FocalLengthIn35mmFilm"))}


def _view(columns, rows, calibrated, equivalent):
    """
    Image width and height divided by the focal length.

    DJI survey drones write the calibrated focal length in pixels. Otherwise the 35 mm equivalent gives it by the image
    diagonal, 43.27 mm on film; cameras round that number, which can make the result wrong by about 4 %.
    """
    if calibrated and 0.3 < columns / calibrated < 4:
        focal = calibrated
    elif equivalent:
        focal = equivalent * math.hypot(columns, rows) / 43.27
    else:
        return None
    return columns / focal, rows / focal


def ground_corners(height, yaw, pitch, view):
    """
    Corners of the photo on flat ground as east and north offsets in metres from the point below the camera.

    None when the camera looks so far up that a corner is near or above the horizon. The camera is taken to be level
    from side to side, which a gimbal takes care of.
    """
    a, b = math.radians(yaw), math.radians(pitch)
    forward = np.array([math.cos(b) * math.sin(a), math.cos(b) * math.cos(a), math.sin(b)])
    right = np.array([math.cos(a), -math.sin(a), 0.0])
    up = np.array([-math.sin(b) * math.sin(a), -math.sin(b) * math.cos(a), math.cos(b)])
    corners = []
    for x, y in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
        ray = forward + right * x * view[0] / 2 + up * y * view[1] / 2
        if -ray[2] < 0.1 * np.linalg.norm(ray):
            return None
        corners.append(ray[:2] * height / -ray[2])
    return np.array(corners)


def overlap(wkbs, like):
    """Number of polygons over each cell of the grid of `like` (width, height, gt and wkt)."""
    grid = gdal.GetDriverByName("MEM").Create("", like.width, like.height, 1, gdal.GDT_Int32)
    grid.SetGeoTransform(like.gt)
    grid.SetProjection(like.wkt)
    ds, layer = memory_layer("footprints", like.wkt, ogr.wkbUnknown)
    for wkb in wkbs:
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(ogr.CreateGeometryFromWkb(wkb))
        layer.CreateFeature(feature)
    gdal.RasterizeLayer(grid, [1], layer, burn_values=[1], options=["MERGE_ALG=ADD"])
    del ds
    return grid.GetRasterBand(1).ReadAsArray()


# ---- coordinates printed on the photo

def find_tesseract(path=""):
    """Path of the Tesseract program: the given one, or the one in the usual folders or on PATH."""
    name = "tesseract.exe" if os.name == "nt" else "tesseract"
    if path:
        if Path(path).name.lower() != name or not Path(path).is_file():
            raise ValueError(f"'{path}' is not the Tesseract program. Choose the file {name} or leave the field empty.")
        return str(path)
    if os.name == "nt":
        usual = [os.path.join(os.environ.get("ProgramFiles", ""), "Tesseract-OCR"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR")]
    else:
        usual = ["/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"]
    # Not shutil.which: on Windows it looks in the current folder first, where anybody can put a program of that name.
    for folder in usual + os.environ.get("PATH", "").split(os.pathsep):
        if os.path.isabs(folder) and os.path.isfile(os.path.join(folder, name)):
            return os.path.join(folder, name)
    raise ValueError(
        "Tesseract was not found. It is a free program that reads text in images. Install it (Windows: "
        "https://github.com/UB-Mannheim/tesseract/wiki, Linux: package tesseract-ocr, macOS: brew install tesseract), "
        "or choose the program file in the advanced settings.")


def read_text(image, tesseract, timeout=60):
    """
    Text that Tesseract sees in a grey image (rows, columns), and for each character the confidence (0-100) of its word.

    The image goes in through standard input, so nothing is written to the disk and nothing leaves the computer.
    """
    data = b"P5 %d %d 255\n" % (image.shape[1], image.shape[0]) + image.astype(np.uint8).tobytes()
    try:
        done = subprocess.run(  # nosec B603  # no shell; program name checked, only a person picks it
            [tesseract, "stdin", "stdout", "--psm", "6", "--dpi", "300", "-l", "eng", "-c", "tessedit_create_tsv=1"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={**os.environ, "OMP_THREAD_LIMIT": "1"})  # several photos are read at once, one core for each is faster
    except subprocess.TimeoutExpired:
        raise ValueError(f"Tesseract needed more than {timeout} s.") from None
    if done.returncode:
        raise ValueError(f"Tesseract stopped with an error: {done.stderr.decode('utf-8', 'replace').strip()[:300]}")
    text, sure, last = "", [], None
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or not cells[11].strip():
            continue
        gap = "" if last is None else " " if cells[1:5] == last else "\n"
        text, last = text + gap + cells[11], cells[1:5]
        sure += [100.0] * len(gap) + [float(cells[10])] * len(cells[11])
    return text, sure


def _text_lines(value):
    """
    Text of an image whose letters are bright, cut out: black on white. None when nothing looks like a line of text.

    Letters are strokes much brighter than what is around them, as high as the text of camera apps, and side by side.
    Everything else in the photo would only slow Tesseract down and add wrong signs.
    """
    lift = value - ndimage.grey_opening(value, size=(31, 31))
    strokes = (value > 225) & (lift > 40)
    labels, count = ndimage.label(strokes, np.ones((3, 3)))
    if not count:
        return None
    boxes = ndimage.find_objects(labels)
    tall, wide = (np.array([box[axis].stop - box[axis].start for box in boxes]) for axis in (0, 1))
    clear = ndimage.mean(lift, labels, np.arange(1, count + 1)) > 100
    letters = np.append(False, clear & (tall >= 16) & (tall <= 110) & (wide <= 300))
    lines, _ = ndimage.label(ndimage.maximum_filter1d(letters[labels].astype(np.uint8), 101, axis=1))
    inside = np.zeros(value.shape, bool)
    for rows, cols in ndimage.find_objects(lines):
        if rows.stop - rows.start <= 160 and cols.stop - cols.start >= 350:
            inside[max(0, rows.start - 8):rows.stop + 8, cols] = True  # brings back dots, signs and commas
    if not inside.any():
        return None
    rows, cols = np.flatnonzero(inside.any(axis=1)), np.flatnonzero(inside.any(axis=0))
    text = (strokes & inside)[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    return np.pad(np.where(text, 0, 255).astype(np.uint8), 20, constant_values=255)


def read_position(path, tesseract, crs=""):
    """
    Coordinates printed on a photo by a camera app: the dictionary of coordinates() with "text" and "sure" added.

    Every photo is read at two sizes. Tesseract seldom makes the same mistake twice, while its own confidence is low for
    every text with degree signs. doubt says why a person should look; it is empty when both readings agree. text is all
    that was read, sure the confidence (0-100) of the least certain word of the coordinates. lon and lat are None when no
    coordinates were found.
    """
    nothing = {"lon": None, "lat": None, "text": "", "sure": 0.0, "doubt": "no text found"}
    ds = _open(path)
    if ds is None:
        return {**nothing, "doubt": "not a readable image"}
    turn = {"3": 2, "6": 3, "8": 1}.get(ds.GetMetadataItem("EXIF_Orientation"), 0)
    zoom = 2400 / (ds.RasterYSize if turn % 2 else ds.RasterXSize)  # the sizes in _text_lines belong to this width
    size = {"buf_xsize": round(ds.RasterXSize * zoom), "buf_ysize": round(ds.RasterYSize * zoom),
            "resample_alg": gdal.GRIORA_Cubic, "buf_type": gdal.GDT_Byte}
    # The brightest channel makes white and yellow letters equally bright.
    bands = [ds.GetRasterBand(i + 1).ReadAsArray(**size) for i in range(min(3, ds.RasterCount))]
    value = np.rot90(np.max(bands, axis=0), turn)
    for picture in (value, 255 - value):  # light letters, then dark ones
        lines, readings = _text_lines(picture), []
        for image in () if lines is None else (lines, ndimage.zoom(lines, 0.6, order=1)):
            try:
                text, sure = read_text(image, tesseract)
            except ValueError as error:  # it crashes on some images, the others can still be read
                nothing["doubt"] = str(error)
                continue
            found = coordinates(text, crs)
            if found:
                readings.append({**found, "text": text, "sure": min(sure[found["start"]:found["end"]])})
            elif len(text) > len(nothing["text"]):
                nothing.update(text=text, doubt="no coordinates in the text")
        if readings:
            first, last = readings[0], readings[-1]
            if len(readings) < 2 or max(abs(first[k] - last[k]) for k in ("lon", "lat")) > 2e-5:  # about 2 m
                first["doubt"] = first["doubt"] or "a second reading did not give the same"
            return first
    return nothing


_LETTERS = {"N": ("lat", 1), "U": ("lat", 1), "LU": ("lat", 1), "S": ("lat", -1), "LS": ("lat", -1),
            "E": ("lon", 1), "T": ("lon", 1), "BT": ("lon", 1), "W": ("lon", -1), "B": ("lon", -1), "BB": ("lon", -1)}
_LETTER = r"(?<![A-Za-z])(?:LS|LU|BT|BB|[NSEWUTB])(?![A-Za-z])"
# One angle: decimal degrees with three or more decimals, degrees and minutes with decimals, or degrees, minutes and
# seconds. The sign after decimal minutes is often misread and may be missing. The letter of the hemisphere stands before
# or after the angle, never both: after "N 3.123" an E belongs to the next number.
_ANGLE = re.compile(
    rf"(?:(?P<label>lat|lon|lng|lintang|bujur)[a-z]*[\s:.=]*)?(?P<before>{_LETTER})?[\s:]*(?P<minus>-)?\s?(?<![\d.,])"
    r"(?:(?P<d>\d{1,3})\s?°\s?(?:(?P<minutes>\d{1,2}[.,]\d{2,})\s?['\"]?"
    r"|(?P<m>\d{1,2})\s?'(?:\s?(?P<s>\d{1,2}(?:[.,]\d+)?)\s?(?:\"|''))?)"
    rf"|(?P<value>\d{{1,3}}(?:[.,]|\.\s)\d{{3,}})\s?°?)(?(before)|(?:\s?(?P<after>{_LETTER}))?)", re.IGNORECASE)
_METRES = r"(\d{6}(?:[.,]\d{1,3})?)\s?(?:m\s?)?E?[\s,;:=NYm]+(\d{4,8}(?:[.,]\d{1,3})?)(?!\d)"
_UTM = re.compile(r"(?<![\d.,])(\d{1,2})\s?([C-HJ-NP-X])[\s,;:=EX]+" + _METRES)
_METRES = re.compile(r"(?<![\d.,])" + _METRES)
# Signs that look alike. Tesseract reads the zero with a dot or a stroke of some typefaces as @.
_SAME = str.maketrans("º˚’‘′`”“″−–—@", "°°''''" + '"""---0')


def _to_degrees(x, y, crs):
    """(lon, lat) of projected coordinates; crs is anything GDAL understands."""
    source, target = osr.SpatialReference(), osr.SpatialReference()
    source.SetFromUserInput(crs)
    target.ImportFromEPSG(4326)
    for srs in (source, target):
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return osr.CoordinateTransformation(source, target).TransformPoint(x, y)[:2]


def coordinates(text, crs=""):
    """
    First pair of coordinates in a text: {"lon", "lat", "start", "end", "doubt"}, or None.

    Reads decimal degrees, degrees with minutes and seconds, hemisphere letters in English and Indonesian, and UTM with
    a zone such as 50M. Two numbers in metres without a zone are read when crs names their projection. doubt says why a
    person should look at the result; it is empty when the text leaves no choice.
    """
    text = text.translate(_SAME)

    def result(lon, lat, start, end, doubt):
        if abs(lat) > 90 or abs(lon) > 180 or lon == lat == 0:
            return None
        return {"lon": lon, "lat": lat, "start": start, "end": end, "doubt": doubt}

    for m in _UTM.finditer(text):
        zone, band, x, y = int(m[1]), m[2], *(float(v.replace(",", ".")) for v in m.group(3, 4))
        if not 1 <= zone <= 60 or not 1e5 <= x <= 9e5:
            continue
        # The letter is a latitude band (C to M are south), but many people write N and S for north and south. Band S, 32
        # to 40 degrees north, only has northings between 3.5 and 4.5 million metres. Above 9.35 million there is only
        # the south and below 1.1 million only the north, whatever the letter says.
        south = y > 9.35e6 or y > 1.1e6 and (band < "N" or band == "S" and not 3.5e6 < y < 4.5e6)
        lon, lat = _to_degrees(x, y, f"EPSG:{(32700 if south else 32600) + zone}")
        real = "CDEFGHJKLMNPQRSTUVWXX"[int((min(max(lat, -80), 84) + 80) // 8)]
        return result(lon, lat, m.start(), m.end(),
                      "" if band in (real, "S" if south else "N") else f"zone letter {band} does not fit the northing")
    if crs:
        m = _METRES.search(text)
        if m:
            lon, lat = _to_degrees(*(float(v.replace(",", ".")) for v in m.groups()), crs)
            return result(lon, lat, m.start(), m.end(), "")

    angles = []
    for m in _ANGLE.finditer(text):
        degrees, minutes, seconds, value = (
            float((v or "0").replace(",", ".").replace(" ", ""))
            for v in (m["d"], m["minutes"] or m["m"], m["s"], m["value"]))
        if minutes < 60 and seconds < 60:
            letter, label = (m["before"] or m["after"] or "").upper(), (m["label"] or "").lower()
            axis, sign = _LETTERS.get(letter, (None, -1 if m["minus"] else 1))
            axis = axis or {"": None, "lat": "lat", "lintang": "lat"}.get(label, "lon")
            style = m["d"] is None, m["s"] is None
            angles.append((sign * (value or degrees + minutes / 60 + seconds / 3600), axis, bool(letter), style,
                           m.start(), m.end()))
    # Pairs that say what they are go first: an altitude with three decimals can stand before the coordinates.
    for (a, axis_a, letter_a, style_a, start, _), (b, axis_b, letter_b, style_b, _, end) in sorted(
            zip(angles, angles[1:]), key=lambda pair: (pair[0][1], pair[1][1]).count(None)):
        if axis_a == axis_b and axis_a is not None or style_a != style_b:  # both are always printed in the same way
            continue
        unknown = axis_a is None and axis_b is None
        doubt = ""
        if letter_a != letter_b or (axis_a is None) != (axis_b is None):
            doubt = "only one of the two numbers says its direction"
        elif unknown and max(abs(a), abs(b)) <= 90:
            doubt = "the first number is taken as latitude"
        swap = axis_a == "lon" or axis_b == "lat" or unknown and abs(a) > 90
        found = result(*((a, b) if swap else (b, a)), start, end, doubt)
        if found:
            return found
    return None
