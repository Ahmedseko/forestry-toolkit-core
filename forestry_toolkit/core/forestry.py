"""Forest inventory: volume, sampling statistics, plot layout, field forms and data checks. No QGIS import."""
import csv
import math
import os
import re
from collections import Counter, namedtuple
from difflib import get_close_matches

import numpy as np
from osgeo import ogr

from .common import Feedback, step

NAN = float("nan")


# ---- volume
def basal_area(diameter):
    """Cross-section in m² of a stem or log with a diameter in cm."""
    return math.pi * (diameter / 200) ** 2


def log_volume(formula, length, end1=None, end2=None, middle=None):
    """
    Volume of a log in m³ from its length in m and its diameters in cm. A is the area of a cross-section:

    smalian (A1 + A2) / 2 x L, huber Am x L, newton (A1 + 4 Am + A2) / 6 x L, and the metric brereton formula
    0.7854 x D² x L / 10000, where D is the mean of the two end diameters.
    """
    if formula == "smalian":
        return (basal_area(end1) + basal_area(end2)) / 2 * length
    if formula == "huber":
        return basal_area(middle) * length
    if formula == "newton":
        return (basal_area(end1) + 4 * basal_area(middle) + basal_area(end2)) / 6 * length
    return basal_area((end1 + end2) / 2) * length


# ---- sampling statistics
Estimate = namedtuple("Estimate", "n mean sd cv se low high error")  # cv and error in percent of the mean


def _with_interval(n, mean, sd, se, df):
    """Adds the 95 % confidence interval of Student's t. nan where one plot leaves the variation unknown."""
    from scipy.special import stdtrit
    half = float(stdtrit(df, 0.975)) * se if df > 0 else NAN
    share = 100 / mean if mean > 0 else NAN
    return Estimate(n, mean, sd, sd * share, se, max(mean - half, 0.0), mean + half, half * share)


def stratum_weights(areas, strata, sizes=None):
    """{stratum: (share of the whole area, sampled ha)}. Without sizes the sampled areas have to stand for them."""
    sampled = {}
    for name, area in zip(strata, areas):
        sampled[name] = sampled.get(name, 0.0) + area
    for name, area in sampled.items():
        if sizes and area > sizes[name] * 1.001:
            raise ValueError(f"The plots {f'of stratum {name} ' if name else ''}cover {area:.4f} ha, more than the "
                             f"{sizes[name]:.4f} ha of the area polygons. Check the plot area.")
    whole = sum(sizes[name] if sizes else area for name, area in sampled.items())
    return {name: ((sizes[name] if sizes else area) / whole, area) for name, area in sampled.items()}


def estimate(values, areas, strata, sizes=None):
    """
    Mean per hectare with its sampling error: (whole sample, {stratum: its own estimate}).

    values are plot totals, areas plot areas in ha, strata one name per plot, sizes {stratum: ha} when known.

    Within a stratum this is the ratio of means (sum of values / sum of areas), so plots may differ in size; with equal
    plots it is the ordinary mean and standard error. Strata are combined with their areas as weights, and the degrees
    of freedom follow Satterthwaite (Cochran 1977, Sampling Techniques, chapters 2, 5 and 6). The finite population
    correction makes the error smaller when the plots cover a real part of the area.
    """
    values, areas = np.asarray(values, float), np.asarray(areas, float)
    weights, parts = stratum_weights(areas, strata, sizes), {}
    for name, (_, sampled) in weights.items():
        chosen = np.array([s == name for s in strata])
        y, a, n = values[chosen], areas[chosen], int(chosen.sum())
        mean, sd, se = float(y.sum() / sampled), NAN, NAN
        if n > 1:
            sd = float(np.sqrt(((y - mean * a) ** 2).sum() / (n - 1)) / a.mean())
            se = sd * math.sqrt(max(1 - sampled / sizes[name], 0) / n if sizes else 1 / n)
        parts[name] = _with_interval(n, mean, sd, se, n - 1)
    share = [weights[name][0] for name in parts]
    variance = [(w * p.se) ** 2 for w, p in zip(share, parts.values())]
    free = [p.n - 1 for p in parts.values()]
    df = sum(variance) ** 2 / sum(v ** 2 / f for v, f in zip(variance, free)) if sum(variance) > 0 else sum(free)
    return _with_interval(len(values), sum(w * p.mean for w, p in zip(share, parts.values())),
                          math.sqrt(sum(w * p.sd ** 2 for w, p in zip(share, parts.values()))),
                          math.sqrt(sum(variance)), df), parts


Stand = namedtuple("Stand", "trees ba volume strata plots groups classes dq height lorey")


def stand(plot, dbh, height, volume, species, areas, strata, sizes=None, width=10.0, start=10.0):
    """
    Stand values per hectare from trees in sample plots.

    plot: index into areas (ha) and strata (names) for every tree; dbh in cm; height (m) and volume (m³) may be nan.
    Returns the estimates of trees, basal area (m²) and volume per ha for the whole sample and per stratum; rows of
    (number of trees, trees, m², m³) per plot (totals), per species and per diameter class (per ha); the quadratic mean
    diameter; the mean height; and Lorey's height, which weights every tree with its basal area.
    """
    if len(dbh) and dbh.max() > start + 500 * width:  # a typing mistake would fill the memory with empty classes
        raise ValueError(f"The largest DBH is {dbh.max():g} cm. Correct it (DBH must be in cm), or use wider diameter "
                         "classes.")
    values = np.column_stack([np.ones(len(dbh)), basal_area(dbh), np.nan_to_num(volume)])
    weights = stratum_weights(areas, strata, sizes)
    # How many trees per hectare of the whole stand one measured tree represents
    factor = np.array([weights[s][0] / weights[s][1] for s in strata])[plot]

    def table(group, count, weight):
        return np.column_stack([np.bincount(group, minlength=count)]
                               + [np.bincount(group, column * weight, count) for column in values.T])

    def mean(value, weight):
        known = np.isfinite(value)
        total = weight[known].sum()
        return float((value[known] * weight[known]).sum() / total) if total > 0 else NAN

    plots = table(plot, len(areas), 1.0)
    results, by_stratum = zip(*(estimate(plots[:, k], areas, strata, sizes) for k in (1, 2, 3)))
    names, group = np.unique(np.asarray(species, str), return_inverse=True)
    bins = np.floor((dbh - start) / width + 1e-9).astype(int)
    first = min(bins.min(), 0) if len(bins) else 0
    counts = table(bins - first, 1, factor)
    return Stand(*results, {name: [part[name] for part in by_stratum] for name in weights}, plots,
                 list(zip(names.tolist(), table(group, len(names), factor))),
                 [(start + (first + i) * width, start + (first + i + 1) * width, row) for i, row in enumerate(counts)],
                 200 * math.sqrt(mean(values[:, 1], factor) / math.pi), mean(height, factor),
                 mean(height, factor * values[:, 1]))


# ---- sampling design
def allocate(sizes, count, least=2):
    """Plots per stratum in proportion to its size (Sainte-Laguë), at least `least` each: one plot has no error."""
    plots = np.full(len(sizes), least)
    while plots.sum() < count:
        plots[np.argmax(np.asarray(sizes) / (2 * plots + 1))] += 1
    return plots.tolist()


def plot_ring(area, width=None, corners=72):
    """Corners of a plot around 0, 0: a rectangle `width` m wide, or a circle drawn with exactly this area."""
    if width:
        w, h = width / 2, area / width / 2
        return [(-w, -h), (w, -h), (w, h), (-w, h)]
    radius, turn = math.sqrt(2 * area / (corners * math.sin(2 * math.pi / corners))), 2 * math.pi / corners
    return [(radius * math.cos(i * turn), radius * math.sin(i * turn)) for i in range(corners)]


def systematic(count, bounds, fits, smallest, shift, feedback=Feedback()):
    """
    Square grid with about `count` positions for which fits(x, y) is true: (spacing in m, [(x, y)]).

    shift: two random numbers from 0 to 1 that move the grid; the random start makes it a probability sample.
    The count changes in jumps with the spacing, so the spacing (never below `smallest`) is searched by halving.
    """
    x0, y0, x1, y1 = bounds
    low, high, best = smallest, max(x1 - x0, y1 - y0) + smallest, (0.0, [])
    for i in range(25):
        spacing = (low + high) / 2
        points = [(x, y) for y in np.arange(y0 + shift[1] * spacing, y1, spacing).tolist()
                  for x in np.arange(x0 + shift[0] * spacing, x1, spacing).tolist() if fits(x, y)]
        if abs(len(points) - count) < abs(len(best[1]) - count):
            best = spacing, points
        if len(points) == count or high - low < 0.001 * low:
            break
        low, high = (spacing, high) if len(points) > count else (low, spacing)
        step(feedback, i, 25)
    return best


def without_overlap(candidates, count, fits, clash):
    """The first `count` candidates that fit and do not overlap an earlier plot, told by clash(dx, dy) of arrays."""
    chosen = np.empty((0, 2))
    for x, y in candidates:
        if len(chosen) == count:
            break
        if fits(x, y) and not clash(np.abs(chosen[:, 0] - x), np.abs(chosen[:, 1] - y)).any():
            chosen = np.vstack([chosen, (x, y)])
    return [tuple(p) for p in chosen.tolist()]


def walking_order(x, y, width, bearing=0.0):
    """
    Serpentine walk over points in metres: (indexes in walking order, strip number of every point).

    Strips of `width` metres run along `bearing` (degrees from north), and every second one is walked back. The first
    strip is centred on the outermost point, so a planting row that is not quite straight stays in one strip.
    """
    x, y, a = np.asarray(x, float), np.asarray(y, float), math.radians(bearing)
    along, across = x * math.sin(a) + y * math.cos(a), x * math.cos(a) - y * math.sin(a)
    strip = np.unique(np.floor((across - across.min()) / width + 0.5), return_inverse=True)[1]
    return np.lexsort((np.where(strip % 2, -along, along), strip)), strip


def column_label(i):
    """0 -> A, 25 -> Z, 26 -> AA, like the columns of a spreadsheet."""
    label, i = "", i + 1
    while i:
        i, rest = divmod(i - 1, 26)
        label = chr(65 + rest) + label
    return label


# ---- field forms and their import
def write_form(path, sheets):
    """Write {sheet name: rows of text} to an .xlsx file, or to one .csv file per sheet."""
    if os.path.exists(path):
        raise ValueError(f"{path} exists already and may hold field data, so it is not replaced. Choose another name.")
    if path.lower().endswith(".csv"):
        for i, (name, rows) in enumerate(sheets.items()):
            # utf-8-sig: without the byte order mark Excel shows m³ as garbage
            with open(path if i == 0 else f"{path[:-4]}_{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerows(rows)
        return
    try:
        data = ogr.GetDriverByName("XLSX").CreateDataSource(path)
        for name, rows in sheets.items():
            layer = data.CreateLayer(name)
            # The driver writes no header for a sheet without data. With its own placeholder names Field1, Field2 it
            # adds none at all, so the headers go in as an ordinary row.
            for i in range(len(rows[0])):
                layer.CreateField(ogr.FieldDefn(f"Field{i + 1}", ogr.OFTString))
            for row in rows:
                feature = ogr.Feature(layer.GetLayerDefn())
                for i, cell in enumerate(row):
                    feature.SetField(i, cell)
                layer.CreateFeature(feature)
        data = layer = feature = None  # closes the file
    except (AttributeError, RuntimeError) as e:  # None without, RuntimeError with GDAL exceptions
        raise ValueError(f"Cannot write {path}. Check the folder, and use the extension .xlsx or .csv.") from e


COLUMNS = {  # header names in English and Indonesian, the most telling one first
    "number": "tree no,tree number,tree id,no pohon,nomor pohon,id pohon,lhc no,no lhc,number,nomor,no,id",
    "plot": "plot,plot no,plot number,plot id,no plot,nomor plot,petak ukur,no petak ukur,petak,no petak,pu,no pu",
    "species": "species,species name,scientific name,spesies,jenis,jenis pohon,nama jenis,nama ilmiah,nama pohon,local "
               "name,nama lokal",
    "dbh": "dbh,dbh ob,diameter,diam,d",
    "height": "total height,height,tree height,tinggi total,tinggi,tinggi pohon,h,t",
    "bole": "bole height,clear bole height,merchantable height,commercial height,tinggi bebas cabang,tbc,tinggi komersial",
    "volume": "volume,vol,v",
    "x": "x,x coord,x coordinate,coord x,koordinat x,point x,easting,timur,longitude,long,lon,lng,bujur",
    "y": "y,y coord,y coordinate,coord y,koordinat y,point y,northing,utara,latitude,lat,lintang",
}


def _plain(header):
    """'DBH (cm)', 'dbh_cm' and 'Dbh' all become 'dbh'. Other units stay, so 'DBH (mm)' is not taken for cm."""
    words = re.findall(r"[^\W_]+", header.lower())
    while len(words) > 1 and words[-1] in ("cm", "m", "m3", "m³"):
        words.pop()
    return "".join(words)


def guess_columns(headers):
    """{key of COLUMNS: index of the header}. Only whole names count: 'Diameter Class' is not a diameter."""
    plain, found = [_plain(h) for h in headers], {}
    for key, names in COLUMNS.items():
        for name in names.split(","):
            if name.replace(" ", "") in plain:
                found[key] = plain.index(name.replace(" ", ""))
                plain[found[key]] = ""  # every column is used once
                break
    return found


def settle_position(x, y, geographic, fits):
    """
    (x, y, swapped) from two (value, axis) pairs as coords.parse_angle gives them. fits(x, y) tells whether a position
    lies in the area the coordinate system is made for. ValueError gives the reason why the pair is no position.
    """
    (x, axis_x), (y, axis_y) = x, y
    if axis_x and axis_x == axis_y:
        raise ValueError(f"both values are {'latitudes' if axis_x == 'lat' else 'longitudes'}")
    if x == 0 and y == 0:
        raise ValueError("0, 0 is an empty GPS reading")
    swapped = axis_x == "lat" or axis_y == "lon"  # the letters N, S, E and W leave no doubt
    if not (axis_x or axis_y):
        swapped = not fits(x, y) and fits(y, x)
    if swapped:
        x, y = y, x
    if not fits(x, y):
        hint = ""
        if geographic and max(abs(x), abs(y)) > 360:
            hint = "; the values look like metres, choose their UTM zone"
        elif not geographic and abs(x) <= 180 and abs(y) <= 180:
            hint = "; the values look like degrees, choose a CRS in degrees such as EPSG:4326"
        raise ValueError(f"the position is outside the area of the chosen CRS{hint}")
    return x, y, swapped


# ---- checks
def ratio_outliers(dbh, height, limit=3.5):
    """
    Which trees have a height / DBH ratio far from the others: modified z-score with median and MAD, limit 3.5
    (Iglewicz and Hoaglin 1993), on the logarithm, so twice the usual ratio counts as much as half of it.
    """
    value = np.log(np.asarray(height, float) / np.asarray(dbh, float))
    away = np.abs(value - np.median(value))
    # At least 5 % spread: in a very even plantation ordinary trees would stand out otherwise
    return away > limit * max(1.4826 * float(np.median(away)), 0.05)


def spelling_variants(counts, similar=0.85):
    """{name: more frequent name it resembles} for counts {name: number of trees}. Names with other digits differ."""
    def plain(name):
        return " ".join(name.casefold().split())

    variants, earlier = {}, {}
    for name in sorted(counts, key=lambda n: (-counts[n], n)):
        digits = re.findall(r"\d+", name)
        match = get_close_matches(plain(name), [p for p, n in earlier.items() if re.findall(r"\d+", n) == digits], 1,
                                  similar)
        if match:
            variants[name] = earlier[match[0]]
        else:
            earlier[plain(name)] = name
    return variants


Tree = namedtuple("Tree", "row number plot species dbh height xy")  # "" or None where a value is missing


def inventory_issues(trees, used, dbh_range, height_range, ratio, distance, similar, feedback=Feedback()):
    """
    [(tree index, issue, detail)]. used: {Tree field: its name in the report} for the columns that must be filled.
    ratio, distance (m) and similar switch their check off when they are 0.
    """
    numbers = Counter((t.plot, t.number.casefold()) for t in trees if t.number)
    names = Counter(t.species for t in trees if t.species)
    if similar and len(names) > 1000:  # every name is compared with every other
        raise ValueError(f"The species field has {len(names):,} different values. Choose the right field, or set the "
                         "similarity of names to 0.")
    variants = spelling_variants(names, similar) if similar else {}
    both = [i for i, t in enumerate(trees) if t.dbh and t.height and t.dbh > 0 and t.height > 0]
    odd = {}
    if ratio and both:
        slender = np.array([100 * trees[i].height / trees[i].dbh for i in both])
        flags = ratio_outliers([trees[i].dbh for i in both], [trees[i].height for i in both], ratio)
        odd = {i: s for i, s, flag in zip(both, slender, flags) if flag}
        usual = float(np.median(slender))
    placed = [i for i, t in enumerate(trees) if t.xy]
    near = {}
    if distance and len(placed) > 1:
        from scipy.spatial import cKDTree
        gaps, others = cKDTree([trees[i].xy for i in placed]).query([trees[i].xy for i in placed], k=2)
        for i, gap, other in zip(placed, gaps, others):
            if gap[1] <= distance:
                near[i] = gap[1], placed[other[1] if placed[other[1]] != i else other[0]]
    issues = []
    for i, t in enumerate(trees):
        if i % 1000 == 0:
            step(feedback, i, len(trees))
        found = []
        missing = [title for name, title in used.items() if getattr(t, name) in (None, "")]
        if t.plot and not (t.number or t.species or t.dbh or t.height):
            found.append(("no tree data", "right only when this plot has no trees"))
        elif missing:
            found.append(("missing value", ", ".join(missing)))
        if t.number and numbers[t.plot, t.number.casefold()] > 1:
            found.append(("duplicate number", f"{t.number} is used {numbers[t.plot, t.number.casefold()]} times"
                                              f"{f' in plot {t.plot}' if t.plot else ''}"))
        if i in near:
            found.append(("duplicate position", f"{near[i][0]:.2f} m from row {trees[near[i][1]].row}"))
        for issue, value, (low, high), unit in (("implausible DBH", t.dbh, dbh_range, "cm"),
                                                ("implausible height", t.height, height_range, "m")):
            if value is not None and not low <= value <= high:
                found.append((issue, f"{value:g} {unit}, expected {low:g} to {high:g} {unit}"))
        if i in odd:
            found.append(("unusual height for this DBH", f"height / DBH = {odd[i]:.0f}, usual here {usual:.0f}"))
        if t.species in variants:
            other = variants[t.species]
            found.append(("check the spelling", f"'{t.species}' or '{other}' ({names[other]} trees)?"))
        issues += [(i, *issue) for issue in found]
    return issues
