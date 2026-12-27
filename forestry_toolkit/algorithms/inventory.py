"""Forest inventory tools: field forms and import, volume, stand tables, sample plots, grids, numbering and checks."""
import math
import random
import re
from collections import Counter
from itertools import chain

import numpy as np
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsField,
                       QgsGeometry, QgsPalLayerSettings, QgsPoint, QgsPointXY, QgsProcessingParameterCrs, QgsRectangle,
                       QgsVectorLayerSimpleLabeling, QgsWkbTypes)

from ..core import forestry
from ..core.common import step
from ..core.coords import parse_angle
from ..core.report import Report
from ..i18n import tr
from . import base
from .base import (POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, features, make_fields, measurer, metric_crs,
                   number, text)
from .styles import points_style, single
from .tables import (NO_POLYGONS, Areas, add_columns, cell, check_plot_names, column, extended, label, point_of,
                     positive, prepared, rounded, shape, walk)

NAN = float("nan")
NO_CRS = QgsCoordinateReferenceSystem()
# parameter: label, key in core.forestry.COLUMNS, name in the output of the import, type
TREE_FIELDS = {"NUMBER": ("Tree number", "number", "tree_no", str), "PLOT": ("Plot", "plot", "plot", str),
               "SPECIES": ("Species", "species", "species", str), "DBH": ("DBH (cm)", "dbh", "dbh_cm", float),
               "HEIGHT": ("Height (m)", "height", "height_m", float),
               "BOLE": ("Bole height (m)", "bole", "bole_m", float),
               "VOLUME": ("Volume (m³)", "volume", "volume_m3", float)}


def _labelled(layer, field, color):
    single(layer, color)
    settings = QgsPalLayerSettings()
    settings.fieldName = field
    if layer.geometryType() == Qgis.GeometryType.Point:
        settings.dist = 1.2  # mm, beside the marker and not over it
    style = settings.format()
    halo = style.buffer()
    halo.setEnabled(True)
    style.setBuffer(halo)
    style.setSize(8)
    settings.setFormat(style)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


# ---- field data
FORM = (  # column, unit, meaning, allowed values; written in the user's language
    ("Tree No", "", "Number painted or tagged on the tree", "Used once within a plot"),
    ("Plot", "", "Number of the sample plot",
     "Empty when every tree of the area is measured. A plot without trees also needs one row: fill in only the plot, "
     "the stratum and X and Y"),
    ("Stratum", "", "Forest type, block or other part of the area with its own result", "Always written the same way"),
    ("Species", "", "Scientific or local name", "Always written the same way"),
    ("DBH (cm)", "cm", "Diameter at breast height: 1.3 m above the ground, or above the buttresses", "Number above 0"),
    ("Height (m)", "m", "Total height from the ground to the top of the crown",
     "Number above 1.3, empty when not measured"),
    ("Bole height (m)", "m", "Height from the ground to the first main branch, for the timber volume",
     "Number above 0, or empty"),
    ("Volume (m3)", "m³", "Only when it was measured or read from a local table", "Number above 0, or empty"),
    ("X", "", "Easting in metres, or longitude", "Number, or text such as 116°51'20.5\"E"),
    ("Y", "", "Northing in metres, or latitude", "Number, or text such as 1°14'04.2\"S"),
    ("Condition", "", "Health and shape of the tree", "For example healthy, damaged, leaning, dead"),
    ("Remarks", "", "Anything else", "Text"),
)


class InventoryTemplate(ForestryAlgorithm):
    NAME = "inventorytemplate"
    TITLE = "Field form for a tree inventory"
    GROUP = "inventory"
    ICON = "/mActionOpenTable.svg"
    TAGS = "form,template,excel,xlsx,csv,tally sheet,cruising,formulir,buku ukur,pohon,LHC"
    HELP = ("Writes an empty spreadsheet for a tree inventory, to print or to fill in on a tablet. A second sheet (or "
            "a second .csv file) explains every column with its unit and the allowed values.\n\n"
            "Fill in one row per tree. Leave a value empty when it was not measured: do not enter 0. A plot without "
            "trees needs a row too, otherwise the stand table overestimates the forest.\n\n"
            "'Import field data as tree points' recognises the columns of this form by itself. An existing file is "
            "never replaced, because it may already hold field data.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_file_out("OUTPUT", "Field form", "Excel (*.xlsx);;CSV (*.csv)")

    def compute(self, parameters, context, feedback):
        path = self.parameterAsFileOutput(parameters, "OUTPUT", context)
        help_rows = [("Column", "Unit", "Meaning", "Allowed values"), *FORM]
        forestry.write_form(path, {tr("TREES"): [[tr(row[0]) for row in FORM]],
                                   tr("COLUMNS"): [[tr(t) for t in row] for row in help_rows]})
        return {"OUTPUT": path}


class ImportInventory(ForestryAlgorithm):
    NAME = "importinventory"
    TITLE = "Import field data as tree points"
    GROUP = "inventory"
    ICON = "/mActionSharingImport.svg"
    TAGS = "excel,xlsx,csv,spreadsheet,gps,dms,latitude,longitude,impor,data lapangan,koordinat,bujur,lintang,LHC"
    HELP = ("Makes a clean tree point layer from a spreadsheet, a text table or a point layer. Choose an .xlsx or .csv "
            "file directly with the ... button.\n\n"
            "Columns with usual English or Indonesian names are recognised, and the log lists them. Choose other "
            "columns yourself; those of the trees are under the advanced parameters. All remaining columns are kept. "
            "Coordinates can be numbers or text such as 1°14'04.2\"S.\n\n"
            "Rows without a usable position go to the table of rejected rows, with their row number and the reason. "
            "Swapped X and Y are corrected and noted, but only when the letters N, S, E, W or the area of the "
            "coordinate system leave no doubt. A wrong UTM zone, or a wrong position inside the right area, is not "
            "noticed: check the points on the map.\n\n"
            "Diameters must be in cm and heights in m. A girth is not recognised: divide it by 3.1416 first.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Field data (.xlsx, .csv, table or points)", TABLE)
        self.add_field("X", "X (easting or longitude)", "INPUT", optional=True,
                       help="Empty looks for a column with a usual name. A point layer uses its own points.")
        self.add_field("Y", "Y (northing or latitude)", "INPUT", optional=True)
        self._add(QgsProcessingParameterCrs("CRS", base.tr("Coordinate reference system of X and Y"), "EPSG:4326"),
                  "EPSG:4326 for degrees from a GPS. For metres choose the UTM zone that was set in the GPS.", False)
        for name, (title, *_) in TREE_FIELDS.items():
            self.add_field(name, title, "INPUT", optional=True, advanced=True)
        self.add_sink("OUTPUT", "Trees", POINT)
        self.add_sink("REJECTED", "Rejected rows", TABLE)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        names, rows = [f.name() for f in source.fields()], walk(source, context, feedback)
        columns = {key: column(self, parameters, name, source, context) for name, key in
                   [("X", "x"), ("Y", "y")] + [(name, spec[1]) for name, spec in TREE_FIELDS.items()]}
        # GDAL sees no header when a sheet only holds text, and calls the columns Field1, Field2 (field_1 in a .csv)
        headless = names and all(re.fullmatch(r"(?i)field_?\d+", n) for n in names)
        first = next(rows, None) if headless else None
        if first is not None:
            cells = [label(v) for v in first.attributes()]
            if forestry.guess_columns(cells):
                names = [c or n for c, n in zip(cells, names)]
                feedback.pushInfo("The first row was read as the column names.")
            else:
                rows = chain([first], rows)
        points = (columns["x"] is None and columns["y"] is None
                  and QgsWkbTypes.geometryType(source.wkbType()) == Qgis.GeometryType.Point)
        chosen = set(columns.values())
        for key, i in forestry.guess_columns(["" if i in chosen else n for i, n in enumerate(names)]).items():
            if columns[key] is None and not (points and key in ("x", "y")):
                columns[key] = i
        if not points and None in (columns["x"], columns["y"]):
            raise ValueError("No columns with coordinates were found. Choose the X and Y fields. The columns are: "
                             f"{', '.join(names)}.")
        crs = source.sourceCrs() if points else self.parameterAsCrs(parameters, "CRS", context)
        if not crs.isValid():
            raise ValueError("The coordinates have no coordinate reference system. Choose the one they were measured "
                             "in.")
        for key, i in columns.items():
            origin = "from the points" if points and key in ("x", "y") else "-" if i is None else names[i]
            feedback.pushInfo(f"{key}: {origin}")

        used = {columns[spec[1]] for spec in TREE_FIELDS.values()}
        others = [i for i in range(len(names)) if i not in used]
        fields = make_fields([("src_row", int)] + [spec[2:] for spec in TREE_FIELDS.values()] + [("note", str)])
        taken = {f.name().lower() for f in fields}
        for i in others:
            field, name, n = QgsField(source.fields()[i]), names[i], 2
            while name.lower() in taken:
                name, n = f"{names[i]}_{n}", n + 1
            taken.add(name.lower())
            field.setName(name)
            fields.append(field)
        sink, dest = self.sink(parameters, "OUTPUT", context, fields, Qgis.WkbType.Point, crs)
        rejected, rejected_id = self.sink(parameters, "REJECTED", context, [
            ("src_row", int), ("tree_no", str), ("plot", str), ("x", str), ("y", str), ("reason", str)],
            Qgis.WkbType.NoGeometry, NO_CRS)
        layer = self.parameterAsVectorLayer(parameters, "INPUT", context)
        # GDAL numbers the records of a .csv file without its header; in a spreadsheet the row is the feature id
        shift = int(not headless and layer is not None and layer.dataProvider().storageType() == "CSV")
        fits, count, blank, swaps, reasons = _area_of_use(crs, context), 0, 0, 0, Counter()
        for f in rows:
            cells = f.attributes()
            if not f.hasGeometry() and not any(text(c) for c in cells):
                blank += 1
                continue
            values, notes = [], []
            for title, key, _, kind in TREE_FIELDS.values():
                given = cell(cells, columns[key])
                values.append((label(given) or None) if kind is str else number(given))
                if values[-1] is None and text(given):
                    notes.append(f"{title}: '{text(given)}' is not a number")
            pair = point_of(f) if points else [cells[columns["x"]], cells[columns["y"]]]
            try:
                x, y, swapped = forestry.settle_position(*(_coordinate(v, crs) for v in pair), crs.isGeographic(), fits)
            except ValueError as e:
                reasons[str(e)] += 1
                add_feature(rejected, None, [f.id() + shift, *values[:2], *(text(v) for v in pair), str(e)])
                continue
            if swapped:
                notes.append("X and Y were swapped")
                swaps += 1
            count += 1
            add_feature(sink, QgsGeometry.fromPointXY(QgsPointXY(x, y)),
                        [f.id() + shift, *values, "; ".join(notes) or None, *(cells[i] for i in others)])
        feedback.pushInfo(f"Trees: {count}   rejected rows: {sum(reasons.values())}   blank rows: {blank}")
        if swaps:
            feedback.pushWarning(f"X and Y were swapped in {swaps} rows and have been corrected, see the field 'note'.")
        if reasons:
            feedback.pushWarning(f"{sum(reasons.values())} rows were rejected, see the table. Most frequent reason: "
                                 f"{reasons.most_common(1)[0][0]}.")
        self.style(context, dest, points_style)
        return {"OUTPUT": dest, "REJECTED": rejected_id, "COUNT": count, "REJECTED_COUNT": sum(reasons.values()),
                "SWAPPED_COUNT": swaps, "BLANK_COUNT": blank}


def _coordinate(value, crs):
    """(number, axis) of one cell; axis is 'lat' or 'lon' when a hemisphere letter tells it."""
    if not text(value):
        raise ValueError("X or Y is empty")
    if number(value) is not None:
        return number(value), None
    if not crs.isGeographic():
        raise ValueError(f"'{text(value)}' is not a number")
    return parse_angle(value)


def _area_of_use(crs, context):
    """fits(x, y): does a position lie in the area the CRS is made for, or up to 3° (half a UTM zone) beside it?"""
    to_degrees = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), context.transformContext())
    area = crs.bounds()
    if area.isEmpty():  # the area is not known
        area = QgsRectangle(-180, -90, 180, 90)
    area.grow(3)

    def fits(x, y):
        try:
            p = to_degrees.transform(x, y)
        except QgsCsException:
            return False
        return abs(p.x()) <= 180 and abs(p.y()) <= 90 and area.contains(p)
    return fits


# ---- volume
class TreeVolume(ForestryAlgorithm):
    NAME = "treevolume"
    TITLE = "Tree volume and basal area"
    GROUP = "inventory"
    ICON = "/mActionCalculateField.svg"
    TAGS = "volume,basal area,form factor,dbh,height,angka bentuk,lbds,luas bidang dasar,diameter,kubikasi"
    HELP = ("Adds basal area and standing volume to every tree.\n\n"
            "Basal area = pi x (DBH / 200)², in m². Volume = basal area x height x form factor, or a local volume "
            "equation a x DBH^b x height^c with DBH in cm, height in m and volume in m³.\n\n"
            "The form factor 0.7 is a planning value and not universal. It was found for the bole height of dipterocarps, "
            "from the ground to the first main branch (Taufiq 2009, Universitas Gadjah Mada). With the total height the "
            "volume becomes too large: factors of tropical trees in Asia range from 0.33 to 0.68 (Oluwajuwon et al. "
            "2025, doi:10.3390/f16010029). Use a local equation when there is one.\n\n"
            "The results go to new fields, and vol_method tells how they were made. A volume you measured is not "
            "touched. Trees without DBH or height get no volume and are counted in the log.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", TABLE)
        self.add_field("DBH", "DBH (cm)", "INPUT", "dbh_cm")
        self.add_field("HEIGHT", "Height (m)", "INPUT", "bole_m", optional=True,
                       help="The height that belongs to the form factor or equation. 0.7 needs the height up to the first "
                            "main branch.")
        self.add_enum("METHOD", "Volume from", ["Basal area x height x form factor",
                                                "Local equation a x DBH^b x height^c"])
        self.add_number("FORM", "Form factor", 0.7, 0.1, 1)
        self.add_number("A", "Local equation: a", None, optional=True)
        self.add_number("B", "Local equation: b", 2.0)
        self.add_number("C", "Local equation: c", 1.0, help="0 for an equation without height.")
        self.add_sink("OUTPUT", "Trees with volume", TABLE)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        d, h = (column(self, parameters, n, source, context) for n in ("DBH", "HEIGHT"))
        a = self.optional_number(parameters, "A", context)
        b, c, form = (self.parameterAsDouble(parameters, n, context) for n in ("B", "C", "FORM"))
        local = self.parameterAsEnum(parameters, "METHOD", context) == 1
        if local and a is None:
            raise ValueError("Enter the coefficient a of the local equation.")
        needs_height = not local or c != 0
        if needs_height and h is None:
            raise ValueError("Choose the height field: the bole height for a form factor of 0.7. Only a local equation "
                             "with c = 0 works without height.")
        method = f"{a:g} x D^{b:g} x H^{c:g}" if local else f"form factor {form:g}"
        total = area = missing = 0

        def calculate(cells):
            nonlocal total, area, missing
            dbh, height = positive(cells[d]), positive(cell(cells, h))
            ba = None if dbh is None else forestry.basal_area(dbh)
            area += ba or 0
            if dbh is None or (needs_height and height is None):
                missing += 1
                return [rounded(ba, 6), None, None]
            volume = a * dbh ** b * (height ** c if c else 1) if local else ba * height * form
            total += volume
            return [rounded(ba, 6), round(volume, 6), method]

        dest = add_columns(self, parameters, context, feedback, source, [
            ("ba_m2", float), ("vol_est_m3", float), ("vol_method", str)], calculate)
        feedback.pushInfo(f"Volume: {total:.3f} m³   basal area: {area:.3f} m²")
        if missing:
            feedback.pushWarning(f"{missing} trees have no volume, because DBH or height is missing.")
        return {"OUTPUT": dest, "VOLUME_M3": total, "BASAL_AREA_M2": area, "MISSING_COUNT": missing}


class LogVolume(ForestryAlgorithm):
    NAME = "logvolume"
    TITLE = "Log volume"
    GROUP = "inventory"
    ICON = "/mActionCalculateField.svg"
    TAGS = "log,timber,scaling,smalian,huber,newton,brereton,kubikasi,kayu bulat,volume log,pangkal,ujung"
    HELP = ("Adds the volume in m³ of felled logs, from diameters in cm and the length L in m. A is the area of a "
            "cross-section.\n\n"
            "Smalian: (A1 + A2) / 2 x L, from both ends.\n"
            "Huber: Am x L, from the middle.\n"
            "Newton: (A1 + 4 Am + A2) / 6 x L, from both ends and the middle.\n"
            "Brereton, metric: 0.7854 x D² x L / 10000, where D is the mean of the two end diameters in cm. It is "
            "common in the trade of tropical timber in Southeast Asia.\n\n"
            "Logs taper: Newton is closest to the true volume, Smalian is usually too high and Huber slightly too low. "
            "Official scaling rules also round the diameters and the length and deduct defects. This tool does "
            "neither, so do not use it in place of an official measurement.")
    FORMULAS = {"smalian": ("D1", "D2"), "huber": ("DM",), "newton": ("D1", "DM", "D2"), "brereton": ("D1", "D2")}

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Logs", TABLE)
        self.add_enum("FORMULA", "Formula", ["Smalian (both ends)", "Huber (middle)", "Newton (both ends and middle)",
                                             "Brereton, metric (both ends)"])
        self.add_field("LENGTH", "Length (m)", "INPUT")
        self.add_field("D1", "Diameter of the large end (cm)", "INPUT", optional=True)
        self.add_field("DM", "Diameter in the middle (cm)", "INPUT", optional=True)
        self.add_field("D2", "Diameter of the small end (cm)", "INPUT", optional=True)
        self.add_sink("OUTPUT", "Logs with volume", TABLE)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        formula, needs = list(self.FORMULAS.items())[self.parameterAsEnum(parameters, "FORMULA", context)]
        length = column(self, parameters, "LENGTH", source, context)
        diameters = {n: column(self, parameters, n, source, context) for n in ("D1", "D2", "DM")}
        for name in needs:
            if diameters[name] is None:
                raise ValueError(f"This formula needs the field '{self.parameterDefinition(name).description()}'.")
        total = missing = 0

        def calculate(cells):
            nonlocal total, missing
            metres, size = positive(cells[length]), {n: positive(cell(cells, i)) for n, i in diameters.items()}
            if metres is None or any(size[n] is None for n in needs):
                missing += 1
                return [None, None]
            volume = forestry.log_volume(formula, metres, size["D1"], size["D2"], size["DM"])
            total += volume
            return [round(volume, 6), formula]

        dest = add_columns(self, parameters, context, feedback, source, [("log_vol_m3", float), ("log_method", str)],
                           calculate)
        feedback.pushInfo(f"Volume ({formula}): {total:.3f} m³")
        if missing:
            feedback.pushWarning(f"{missing} logs have no volume, because a diameter or the length is missing.")
        return {"OUTPUT": dest, "VOLUME_M3": total, "MISSING_COUNT": missing}


# ---- stand table
class StandTable(ForestryAlgorithm):
    NAME = "standtable"
    TITLE = "Stand table and sampling error"
    GROUP = "inventory"
    ICON = "/mActionSum.svg"
    TAGS = ("inventory,plot,sampling,basal area,volume per hectare,confidence interval,lorey,diameter distribution,"
            "species,stratified,inventarisasi,petak ukur,potensi,kelas diameter,galat,komposisi jenis,timber cruising")
    HELP = ("Trees, basal area and volume per hectare from an inventory, with species composition, diameter classes "
            "and an HTML report.\n\n"
            "Sample plots: give the plot field and the plot area. The report shows mean, standard deviation, "
            "coefficient of variation, standard error, 95 % confidence interval (Student's t) and sampling error. Give "
            "the area polygons to get totals too, and the stratum fields to weight each stratum with its area.\n\n"
            "Complete inventory: leave the plot fields empty and give the polygons in which every tree was measured. "
            "Such a result has no sampling error, but errors of measurement and of the volume equation remain.\n\n"
            "Limits: the error only means something when the plots were placed at random or on a grid with a random "
            "start, not where the forest looked typical. One plot gives no error at all. Record a plot without trees "
            "as a row without DBH, otherwise the result is too high. For nested plots run the tool once per size "
            "class.\n\n"
            "Method: ratio of means and stratified sampling after Cochran (1977), quadratic mean diameter, and Lorey's "
            "height, which is the mean height weighted by basal area.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", TABLE)
        self.add_field("DBH", "DBH (cm)", "INPUT", "dbh_cm")
        self.add_field("PLOT", "Plot", "INPUT", "plot", optional=True)
        self.add_number("PLOT_AREA", "Area of one plot (m²)", None, 0.1, 1e7, optional=True)
        self.add_field("VOLUME", "Volume (m³)", "INPUT", "vol_est_m3", optional=True)
        self.add_field("HEIGHT", "Height (m)", "INPUT", "height_m", optional=True)
        self.add_field("SPECIES", "Species", "INPUT", "species", optional=True)
        self.add_source("AREA", "Area polygons", POLYGON, optional=True,
                        help="The whole stand for sample plots, or the area in which every tree was measured.")
        self.add_field("PLOT_AREA_FIELD", "Plot area field (m²), when plots differ in size", "INPUT", optional=True,
                       advanced=True)
        self.add_field("STRATUM", "Stratum field of the trees", "INPUT", optional=True, advanced=True)
        self.add_field("AREA_STRATUM", "Stratum field of the polygons", "AREA", optional=True, advanced=True)
        self.add_number("WIDTH", "Width of the diameter classes (cm)", 10.0, 0.5, 100, advanced=True)
        self.add_number("START", "Lower limit of the first diameter class (cm)", 10.0, 0, 200, advanced=True)
        self.add_sink("PLOTS", "Results per plot", TABLE)
        self.add_sink("SPECIES_TABLE", "Species composition", TABLE)
        self.add_sink("DIAMETER_TABLE", "Diameter distribution", TABLE)
        self.add_file_out("REPORT", "Report", "HTML (*.html)")

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        columns = {n: column(self, parameters, n, source, context) for n in (
            "DBH", "HEIGHT", "VOLUME", "SPECIES", "PLOT", "PLOT_AREA_FIELD", "STRATUM")}
        trees, areas, strata, names, sizes, census = self._read(parameters, context, feedback, source, columns)
        index = np.array([t[0] for t in trees], int)
        dbh, height, volume = np.array([t[1:4] for t in trees], float).reshape(-1, 3).T
        width, start = (self.parameterAsDouble(parameters, n, context) for n in ("WIDTH", "START"))
        result = forestry.stand(index, dbh, height, volume, [t[4] for t in trees], areas, strata, sizes, width, start)
        with_volume = columns["VOLUME"] is not None
        if with_volume and np.isnan(volume).any():
            feedback.pushWarning(f"{int(np.isnan(volume).sum())} trees have no volume and count as 0 m³, so the volume "
                                 "per hectare is too low.")

        per_ha = [("trees", int), ("trees_ha", float), ("ba_m2_ha", float), ("vol_m3_ha", float)]

        def values(row, hectares=1.0):
            stems, ba, vol = (float(v) / hectares for v in row[1:])
            return [int(row[0]), round(stems, 2), round(ba, 4), round(vol, 4) if with_volume else None]

        def write(output, pairs, rows):
            sink, dest = self.sink(parameters, output, context, pairs, Qgis.WkbType.NoGeometry, NO_CRS)
            for row in rows:
                add_feature(sink, None, row)
            return dest

        plot_rows = [[stratum, name, round(area * 10000, 2), *values(row, area),
                      round(200 * math.sqrt(row[2] / row[1] / math.pi), 2) if row[1] else None]
                     for name, stratum, area, row in zip(names, strata, areas, result.plots)]
        means = result.trees.mean, result.ba.mean, result.volume.mean if with_volume else 0
        species_rows = [[name or "(no name)", *values(row),
                         *(round(100 * float(v) / total, 2) if total else None for v, total in zip(row[1:], means))]
                        for name, row in sorted(result.groups, key=lambda group: -group[1][2])]
        class_rows = [[f"{low:g}-{high:g}", low, high, *values(row)] for low, high, row in result.classes]
        found = {name: write(name, [*before, *per_ha, *after], rows) for name, before, after, rows in (
            ("PLOTS", [("stratum", str), ("plot", str), ("area_m2", float)], [("dq_cm", float)], plot_rows),
            ("SPECIES_TABLE", [("species", str)], [("trees_pct", float), ("ba_pct", float), ("vol_pct", float)],
             species_rows),
            ("DIAMETER_TABLE", [("class_cm", str), ("from_cm", float), ("to_cm", float)], [], class_rows))}

        estimates = [("Trees", result.trees), ("Basal area (m²)", result.ba)]
        estimates += [("Volume (m³)", result.volume)] if with_volume else []
        for title, e in estimates:
            error = f"sampling error {e.error:.1f} %" if not census and e.error == e.error else "no sampling error"
            feedback.pushInfo(f"{title} per hectare: {e.mean:.2f}, {error}")
        found["REPORT"] = self.parameterAsFileOutput(parameters, "REPORT", context)
        self._report(found["REPORT"], source.sourceName(), result, estimates, areas, sizes, census, species_rows,
                     class_rows)
        found.update(PLOT_COUNT=0 if census else len(areas), DQ_CM=result.dq, HEIGHT_M=result.height,
                     LOREY_M=result.lorey)
        for key, (_, e) in zip(("TREES", "BA", "VOLUME"), estimates):
            found.update({f"{key}_HA": e.mean, f"{key}_ERROR": NAN if census else e.error})
        return {k: number(v) if isinstance(v, float) else v for k, v in found.items()}

    def _read(self, parameters, context, feedback, source, columns):
        """
        (trees, areas, strata, names, sizes, census): trees as (plot index, dbh, height, volume, species); area in ha,
        stratum and name of every plot; {stratum: ha} when known. In a complete inventory each polygon is a plot.
        """
        constant = self.optional_number(parameters, "PLOT_AREA", context)
        polygons = self.source(parameters, "AREA", context, optional=True)
        rows = [(f.attributes(), *point_of(f)) for f in walk(source, context, feedback)]
        if not any(label(cell(cells, columns["PLOT"])) for cells, _, _ in rows):
            columns["PLOT"] = None  # the import writes an empty plot column when there were no plots
        sized = constant is not None or columns["PLOT_AREA_FIELD"] is not None
        census = polygons is not None and columns["PLOT"] is None and not sized
        if not census and not sized:
            raise ValueError("Give the area of the plots, or leave the plot field empty and give the polygons in which "
                             "every tree was measured. Without an area there are no values per hectare.")
        if columns["PLOT"] is None and not census:
            feedback.pushWarning("No plot field is used, so all trees together count as one plot.")
        shapes, plots, areas, sizes = [], {}, [], Counter()
        if polygons is not None:
            field = column(self, parameters, "AREA_STRATUM", polygons, context)
            if columns["STRATUM"] is not None and field is None and not census:
                raise ValueError("Choose the stratum field of the polygons too, so each stratum gets its own area.")
            crs = source.sourceCrs() if source.sourceCrs().isValid() else polygons.sourceCrs()
            measure = measurer(crs, context)
            for f in features(polygons, crs, context):
                if f.hasGeometry():
                    shapes.append(f.geometry())
                    stratum, hectares = label(cell(f.attributes(), field)), measure.measureArea(shapes[-1]) / 10000
                    sizes[stratum if census or columns["STRATUM"] is not None else ""] += hectares
                    if census:
                        plots[stratum, str(f.id())] = len(plots)
                        areas.append(hectares)
            if not shapes:
                raise ValueError(NO_POLYGONS)
        trees, spots, inside, lost, no_dbh = [], {}, Areas(shapes), 0, 0
        for cells, x, y in rows:
            i, key = None, (label(cell(cells, columns["STRATUM"])), label(cell(cells, columns["PLOT"])))
            if census:
                i = None if x is None else inside.find(x, y)
            elif columns["PLOT"] is None or key[1]:
                area = constant if columns["PLOT_AREA_FIELD"] is None else positive(cells[columns["PLOT_AREA_FIELD"]])
                i = plots.setdefault(key, len(plots))
                if area is None:
                    raise ValueError(f"Plot {key[1]} has a row without a plot area.")
                if i == len(areas):
                    areas.append(area / 10000)
                elif abs(areas[i] * 10000 - area) > 0.001 * area:
                    raise ValueError(f"Plot {key[1]} has more than one area ({areas[i] * 10000:g} and {area:g} m²). "
                                     "For nested plots run the tool once per size class.")
                if x is not None and columns["PLOT"] is not None:
                    spots.setdefault(" ".join(key).strip(), []).append((x, y))
            dbh = positive(cells[columns["DBH"]])
            if i is None:
                lost += 1
            elif dbh is None:
                no_dbh += 1
            else:
                trees.append((i, dbh, positive(cell(cells, columns["HEIGHT"])) or NAN,
                              positive(cell(cells, columns["VOLUME"])) or NAN, label(cell(cells, columns["SPECIES"]))))
        if not plots:
            raise ValueError("The layer has no rows with a plot.")
        if source.sourceCrs().isValid():
            check_plot_names(spots, {" ".join(key).strip(): areas[i] * 10000 for key, i in plots.items()},
                             source.sourceCrs(), context)
        if lost:
            feedback.pushWarning(f"{lost} rows are left out: "
                                 f"{'outside the area polygons' if census else 'no plot name'}.")
        if no_dbh:
            feedback.pushWarning(f"{no_dbh} rows have no DBH and are not counted as trees. That is right for a plot "
                                 "without trees only.")
        strata, names = zip(*plots)
        if census:
            sizes = None
        elif sizes:
            unknown, unused = sorted(set(strata) - set(sizes)), sorted(set(sizes) - set(strata))
            if unknown:
                raise ValueError("These strata of the trees have no polygon: "
                                 f"{', '.join(n or '(empty)' for n in unknown)}. The polygons have: "
                                 f"{', '.join(n or '(empty)' for n in sizes)}.")
            if unused:
                feedback.pushWarning(f"No plots in stratum {', '.join(n or '(empty)' for n in unused)}: this area is "
                                     "not part of the result.")
            sizes = {name: sizes[name] for name in strata}
        elif len(set(strata)) > 1:
            feedback.pushWarning("Without area polygons the strata are weighted by their sampled area. That is only "
                                 "right when every stratum was sampled with the same intensity.")
        return trees, areas, strata, names, sizes, census

    def _report(self, path, layer, result, estimates, areas, sizes, census, species_rows, class_rows):
        report, whole = Report("Stand table", layer), sum(sizes.values()) if sizes else None
        facts = [("Trees measured", int(result.plots[:, 0].sum())),
                 ("Area measured completely (ha)" if census else "Area of the plots (ha)", sum(areas))]
        facts += [] if census else [("Plots", len(areas))]
        facts += [("Stand area (ha)", whole), ("Sampled share (%)", 100 * sum(areas) / whole)] if whole else []
        report.facts(facts, 4)
        report.heading("Values per hectare")
        header = "Mean", "Std. deviation", "CV (%)", "Std. error", "95 % from", "95 % to", "Sampling error (%)"
        if census:
            report.table(("", "Per hectare", "Total"), [(title, e.mean, e.mean * sum(areas)) for title, e in estimates])
            report.text("Every tree of the area was measured, so there is no sampling error. Errors of measurement and "
                        "of the volume equation remain and are not shown.", note=True)
        else:
            report.table(("", *header), [(title, *e[1:]) for title, e in estimates])
            if result.trees.se != result.trees.se:
                report.text("A single plot shows no variation, so no error or confidence interval can be given. Every "
                            "stratum needs at least two plots.", note=True)
        if whole:
            report.heading("Totals for the stand area")
            report.table(("", "Total", "95 % from", "95 % to"), [
                (title, e.mean * whole, e.low * whole, e.high * whole) for title, e in estimates])
        report.heading("Tree sizes")
        report.facts([("Quadratic mean diameter (cm)", result.dq), ("Mean height (m)", result.height),
                      ("Lorey's height (m)", result.lorey)])
        if len(result.strata) > 1 and not census:
            report.heading("Strata, per hectare")
            for i, (title, _) in enumerate(estimates):
                report.table((title, "Plots", *header), [(name or "(empty)", *parts[i])
                                                         for name, parts in result.strata.items()])
        titles = "Trees", "Trees per ha", "Basal area (m²/ha)", "Volume (m³/ha)"
        report.heading("Species composition")
        report.table(("Species", *titles, "Trees (%)", "Basal area (%)", "Volume (%)"), species_rows)
        report.heading("Diameter distribution")
        report.bars([(row[0], row[4]) for row in class_rows], "Trees per hectare by DBH class in cm")
        report.table(("DBH (cm)", *titles), [(row[0], *row[3:]) for row in class_rows])
        report.heading("Method")
        if census:
            report.text("Sum of all trees inside the polygons, divided by their area on the ellipsoid.")
        else:
            report.text("The mean per hectare is the sum of the plot values divided by the sum of the plot areas"
                        + ("; strata are weighted with their area" if len(result.strata) > 1 else "")
                        + ". The confidence interval uses Student's t (Cochran 1977, Sampling Techniques) and assumes "
                          "plots placed at random or on a grid with a random start."
                        + (" It takes into account which part of the area was sampled." if whole else ""))
        report.text("Lorey's height is the mean height weighted by basal area. A class such as 10-20 holds trees from "
                    "10 cm to just below 20 cm.")
        report.save(path, "Forestry Toolkit for QGIS")


# ---- sampling design, grid and numbering
class SamplePlots(ForestryAlgorithm):
    NAME = "sampleplots"
    TITLE = "Place sample plots"
    GROUP = "inventory"
    ICON = "/algorithms/mAlgorithmRandomPointsWithinPolygon.svg"
    TAGS = "sampling,plot,design,systematic,random,stratified,intensity,petak ukur,petak contoh,intensitas,strata"
    HELP = ("Places sample plots inside polygons and writes their centres and outlines, numbered in walking order.\n\n"
            "Systematic: square grid with a random start; the spacing is chosen to come as close as possible to the "
            "number of plots. Random: every position has the same chance, and plots do not overlap. Random within "
            "strata: the plots are divided over the strata by area, at least two each, because one plot gives no "
            "sampling error.\n\n"
            "The same random seed and settings always give the same plots. Do not try seeds until you like the result: "
            "that would bias the sample.\n\n"
            "Plots that must lie fully inside sample the edge of the area a little less. When you allow plots across "
            "the border, the field in_m2 has the part inside: use it as plot area in 'Stand table and sampling error'.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Area", POLYGON)
        self.add_enum("DESIGN", "Design", ["Systematic grid with a random start", "Random", "Random within strata"])
        self.add_field("STRATUM", "Stratum field", "INPUT", optional=True,
                       help="Without a field every polygon is a stratum of its own.")
        self.add_number("COUNT", "Number of plots", None, 1, 10000, integer=True, optional=True,
                        help="Empty uses the sampling intensity.")
        self.add_number("INTENSITY", "Sampling intensity (% of the area)", 2.0, 0.0001, 100)
        self.add_enum("SHAPE", "Plot shape", ["Circle", "Rectangle"])
        self.add_number("PLOT_AREA", "Area of one plot (m²)", 500.0, 0.1, 1e6)
        self.add_number("WIDTH", "Width of a rectangular plot, west to east (m)", None, 0.1, 10000, optional=True,
                        help="Empty makes a square.")
        self.add_bool("INSIDE", "Keep plots fully inside the area", True)
        self.add_number("SEED", "Random seed", 1, 1, 2000000000, integer=True, advanced=True)
        self.add_sink("CENTRES", "Plot centres", POINT)
        self.add_sink("PLOTS", "Plots", POLYGON)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        design = self.parameterAsEnum(parameters, "DESIGN", context)
        seed = self.parameterAsInt(parameters, "SEED", context)
        field, groups = column(self, parameters, "STRATUM", source, context), {}
        for f in features(source, crs, context):
            if f.hasGeometry():
                name = label(f.attributes()[field]) if field is not None else str(f.id()) if design == 2 else ""
                groups.setdefault(name, []).append(f.geometry())
        strata = {name: QgsGeometry.unaryUnion(shapes) for name, shapes in groups.items()}
        if not strata or any(region.isEmpty() for region in strata.values()):
            raise ValueError(NO_POLYGONS)
        regions = strata if design == 2 else {None: QgsGeometry.unaryUnion(list(strata.values()))}
        measure, size = measurer(crs, context), self.parameterAsDouble(parameters, "PLOT_AREA", context)
        square = [measure.measureArea(region) for region in regions.values()]
        count = self.optional_number(parameters, "COUNT", context)
        if count is None:
            count = max(self.parameterAsDouble(parameters, "INTENSITY", context) / 100 * sum(square) / size, 1)
        counts = forestry.allocate(square, round(count)) if design == 2 else [round(count)]
        rectangle = self.parameterAsEnum(parameters, "SHAPE", context) == 1
        width = (self.optional_number(parameters, "WIDTH", context) or math.sqrt(size)) if rectangle else None
        reach = (width, size / width) if rectangle else (2 * math.sqrt(size / math.pi),) * 2
        inside = self.parameterAsBool(parameters, "INSIDE", context)

        model = QgsGeometry.fromPolygonXY([[QgsPointXY(*p) for p in forestry.plot_ring(size, width)]])

        def outline(x, y):
            plot = QgsGeometry(model)
            plot.translate(x, y)
            return plot

        def clash(dx, dy):
            return (dx < reach[0]) & (dy < reach[1]) if rectangle else np.hypot(dx, dy) < reach[0]

        rng, spacing, placed = random.Random(seed), None, []  # nosec B311  # repeatable plot layout
        for i, ((name, region), wanted, area) in enumerate(zip(regions.items(), counts, square)):
            def fits(x, y, engine=prepared(region)):
                if not engine.contains(QgsPoint(x, y)):
                    return False
                plot = outline(x, y)
                return not inside or engine.contains(plot.constGet())

            if design:
                step(feedback, i, len(regions))
                # Rejected positions cost candidates: outside the area, or too close to an earlier plot
                candidates = region.randomPointsInPolygon(wanted * 20 + 500, seed + i)
                found = forestry.without_overlap([(p.x(), p.y()) for p in candidates], wanted, fits, clash)
                if len(found) < wanted:
                    feedback.pushWarning(f"Only {len(found)} of {wanted} plots fit"
                                         f"{f' in stratum {name}' if design == 2 else ''}.")
            else:
                if wanted * max(reach) ** 2 > area:
                    raise ValueError(f"{wanted} plots of this size do not fit in {area / 10000:.2f} ha. Use fewer or "
                                     "smaller plots.")
                box = region.boundingBox()
                spacing, found = forestry.systematic(
                    wanted, (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()), fits, max(reach),
                    (rng.random(), rng.random()), feedback)
            placed += [(x, y, name) for x, y in found]
        if not placed:
            raise ValueError("No plot of this size fits in the area. Use a smaller plot or allow plots across the "
                             "border.")
        x, y, _ = zip(*placed)
        order, _ = forestry.walking_order(x, y, spacing or math.sqrt(sum(square) / len(placed)))
        fields = [("plot", str), ("stratum", str), ("area_m2", float), ("in_m2", float)]
        points, points_id = self.sink(parameters, "CENTRES", context, fields, Qgis.WkbType.Point, crs)
        plots, plots_id = self.sink(parameters, "PLOTS", context, fields, Qgis.WkbType.Polygon, crs)
        owners, names, sampled, digits = Areas(list(strata.values())), list(strata), 0.0, max(3, len(str(len(placed))))
        for n, i in enumerate(order):
            x, y, stratum = placed[i]
            plot, owner = outline(x, y), owners.find(x, y)
            part = size if inside else plot.intersection(regions[stratum]).area()
            sampled += part
            if stratum is None:  # the design ignored the strata, the plots still belong to one
                stratum = "" if owner is None else names[owner]
            row = [f"P{n + 1:0{digits}d}", stratum, round(size, 2), round(part, 2)]
            add_feature(points, QgsGeometry.fromPointXY(QgsPointXY(x, y)), row)
            add_feature(plots, plot, row)
        share = 100 * sampled / sum(square)
        feedback.pushInfo(f"Plots: {len(placed)} (asked for {round(count)}) in {sum(square) / 10000:.4f} ha, sampling "
                          f"intensity {share:.2f} %")
        if spacing:
            feedback.pushInfo(f"Grid spacing: {spacing:.1f} m")
        self.style(context, points_id, lambda layer: _labelled(layer, "plot", "#e53935"))
        self.style(context, plots_id, lambda layer: single(layer, "#e53935"))
        return {"CENTRES": points_id, "PLOTS": plots_id, "COUNT": len(placed), "SPACING_M": spacing,
                "INTENSITY_PCT": share}


class CruisingGrid(ForestryAlgorithm):
    NAME = "cruisinggrid"
    TITLE = "Cruising grid with cell numbers"
    GROUP = "inventory"
    ICON = "/algorithms/mAlgorithmCreateGrid.svg"
    TAGS = "grid,fishnet,cell,block,compartment,petak,jalur,cruising,grid kerja,kisi"
    HELP = ("Covers an area with rectangular cells for cruising, tree marking or search teams. Cells are named like in "
            "a spreadsheet: columns A, B, C from west to east and rows 1, 2, 3 from north to south. The field area_ha "
            "has the area of each cell on the ellipsoid.\n\n"
            "Only cells that touch the area are written. The sizes are in metres, also when the layer is in "
            "degrees.\n\n"
            "For hexagons, lines or a grid without names use the QGIS tool 'Create grid'.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Area", POLYGON)
        self.add_number("WIDTH", "Cell width, west to east (m)", 100.0, 0.1, 100000)
        self.add_number("HEIGHT", "Cell height, north to south (m)", 100.0, 0.1, 100000)
        self.add_bool("CLIP", "Cut the cells at the border of the area", True)
        self.add_sink("OUTPUT", "Grid", POLYGON)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
        area = QgsGeometry.unaryUnion([f.geometry() for f in features(source, crs, context, []) if f.hasGeometry()])
        if area.isEmpty():
            raise ValueError(NO_POLYGONS)
        width, height = (self.parameterAsDouble(parameters, n, context) for n in ("WIDTH", "HEIGHT"))
        clip, box = self.parameterAsBool(parameters, "CLIP", context), area.boundingBox()
        columns, rows = math.ceil(box.width() / width), math.ceil(box.height() / height)
        if columns * rows > 200000:
            raise ValueError(f"This would give up to {columns * rows:,} cells. Use larger cells.")
        engine, measure, count = prepared(area), measurer(crs, context), 0
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("cell_id", str), ("col", str), ("row", int), ("area_ha", float)], Qgis.WkbType.MultiPolygon, crs)
        for r in range(rows):
            step(feedback, r, rows)
            for c in range(columns):
                x, y = box.xMinimum() + c * width, box.yMaximum() - r * height
                square = QgsGeometry.fromRect(QgsRectangle(x, y - height, x + width, y))
                if not engine.intersects(square.constGet()):
                    continue
                if not engine.contains(square.constGet()):
                    part = area.intersection(square)
                    part.convertGeometryCollectionToSubclass(Qgis.GeometryType.Polygon)
                    if part.area() < 1e-6 * width * height:  # the cell only touches the border
                        continue
                    square = part if clip else square
                square.convertToMultiType()
                name, hectares, count = forestry.column_label(c), measure.measureArea(square) / 10000, count + 1
                add_feature(sink, square, [f"{name}{r + 1}", name, r + 1, round(hectares, 4)])
        feedback.pushInfo(f"Cells: {count}, {columns} columns and {rows} rows")
        self.style(context, dest, lambda layer: _labelled(layer, "cell_id", "#1f7a4d"))
        return {"OUTPUT": dest, "COUNT": count}


class TreeNumbering(ForestryAlgorithm):
    NAME = "treenumbering"
    TITLE = "Number trees in walking order"
    GROUP = "inventory"
    ICON = "/mActionLabeling.svg"
    TAGS = "number,id,label,route,serpentine,strip,nomor pohon,penomoran,jalur,urutan"
    HELP = ("Gives trees new numbers in the order a crew can walk them: along parallel strips, up one strip and back "
            "along the next.\n\n"
            "Choose a strip as wide as the crew can cover, or the distance between two planting rows. The first strip "
            "is centred on the outermost tree. Existing numbers stay in their own field; the new ones go to new_no and "
            "the order to seq.\n\n"
            "The order ignores rivers, cliffs and roads.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", POINT)
        self.add_number("WIDTH", "Strip width (m)", 20.0, 0.1, 10000)
        self.add_number("BEARING", "Direction of the strips (degrees from north)", 0.0, 0, 360)
        self.add_text("PREFIX", "Text before the number", optional=True)
        self.add_number("START", "First number", 1, 0, 100000000, integer=True)
        self.add_sink("OUTPUT", "Numbered trees", POINT)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        fields, kept = extended(source, [("strip", int), ("seq", int), ("new_no", str)])
        sink, dest = self.sink(parameters, "OUTPUT", context, fields, source.wkbType(), source.sourceCrs())
        rows, lost = [], 0
        for f in walk(source, context, feedback):
            if f.hasGeometry():
                rows.append(f)
            else:
                lost += 1
        if rows:
            metric = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
            to_metres = QgsCoordinateTransform(source.sourceCrs(), metric, context.transformContext())
            points = [to_metres.transform(*point_of(f)) for f in rows]
            width, bearing = (self.parameterAsDouble(parameters, n, context) for n in ("WIDTH", "BEARING"))
            order, strip = forestry.walking_order([p.x() for p in points], [p.y() for p in points], width, bearing)
            prefix = self.parameterAsString(parameters, "PREFIX", context)
            start = self.parameterAsInt(parameters, "START", context)
            for n, i in enumerate(order):
                cells = rows[i].attributes()
                add_feature(sink, rows[i].geometry(),
                            [cells[k] for k in kept] + [strip[i] + 1, n + 1, f"{prefix}{start + n}"])
            feedback.pushInfo(f"Trees: {len(rows)} in {strip.max() + 1} strips")
        if lost:
            feedback.pushWarning(f"{lost} rows without a position are left out.")
        self.style(context, dest, lambda layer: _labelled(layer, "new_no", "#ffd600"))
        return {"OUTPUT": dest, "COUNT": len(rows)}


# ---- checks
class InventoryCheck(ForestryAlgorithm):
    NAME = "inventorycheck"
    TITLE = "Check inventory data"
    GROUP = "inventory"
    ICON = "/algorithms/mAlgorithmCheckGeometry.svg"
    TAGS = "quality,duplicate,missing,outlier,typo,species,validation,periksa data,ganda,kosong,salah ketik,pencilan"
    HELP = ("Looks for likely mistakes in a tree list before you calculate anything: missing values, numbers used "
            "twice, trees at the same position, implausible DBH or height, trees that are far too tall or short for "
            "their DBH, and species names that look like a spelling variant of a more frequent name.\n\n"
            "Each finding is one row in the issue layer and in the HTML report. Nothing is changed: decide yourself "
            "what is a mistake. A very large tree or a rare species can be real.\n\n"
            "Height for DBH is judged by the ratio height / DBH against the other trees of the layer (modified "
            "z-score, Iglewicz and Hoaglin 1993). Check species with very different shapes, such as palms and trees, "
            "separately.\n\n"
            "Fields that you leave empty are not checked. 0 switches off the checks of distance, ratio and similarity.")
    FIELDS = {name: spec for name, spec in TREE_FIELDS.items() if name not in ("BOLE", "VOLUME")}

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", TABLE)
        for name, (title, _, default, _) in self.FIELDS.items():
            self.add_field(name, title, "INPUT", default, optional=True)
        self.add_number("DISTANCE", "Trees closer together than this are duplicates (m)", 0.5, 0, 100)
        self.add_number("DBH_MIN", "Smallest plausible DBH (cm)", 1.0, 0, 1000, advanced=True)
        self.add_number("DBH_MAX", "Largest plausible DBH (cm)", 250.0, 0, 1000, advanced=True)
        self.add_number("HEIGHT_MIN", "Smallest plausible height (m)", 1.3, 0, 150, advanced=True)
        self.add_number("HEIGHT_MAX", "Largest plausible height (m)", 90.0, 0, 150, advanced=True)
        self.add_number("RATIO", "Limit for the height / DBH ratio (z-score)", 3.5, 0, 100, advanced=True,
                        help="Lower finds more trees. 3.5 is the usual limit.")
        self.add_number("SIMILAR", "Similarity of species names that is reported (0-1)", 0.85, 0, 1, advanced=True)
        self.add_sink("OUTPUT", "Issues", TABLE)
        self.add_file_out("REPORT", "Report", "HTML (*.html)")

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        columns = {spec[1]: column(self, parameters, name, source, context) for name, spec in self.FIELDS.items()}
        used = {key: title for title, key, *_ in self.FIELDS.values() if columns[key] is not None}
        if source.wkbType() != Qgis.WkbType.NoGeometry:
            used["xy"] = "position"
        rows, trees = list(walk(source, context, feedback)), []
        if any(f.hasGeometry() for f in rows):
            metric = metric_crs(source.sourceCrs(), source.sourceExtent(), context)
            to_metres = QgsCoordinateTransform(source.sourceCrs(), metric, context.transformContext())
        for f in rows:
            cells, xy = f.attributes(), None
            if f.hasGeometry():
                point = to_metres.transform(*point_of(f))
                xy = point.x(), point.y()
            trees.append(forestry.Tree(f.id(), *(label(cell(cells, columns[k])) for k in ("number", "plot", "species")),
                                       *(number(cell(cells, columns[k])) for k in ("dbh", "height")), xy))
        low, high, least, most, ratio, distance, similar = (self.parameterAsDouble(parameters, n, context) for n in (
            "DBH_MIN", "DBH_MAX", "HEIGHT_MIN", "HEIGHT_MAX", "RATIO", "DISTANCE", "SIMILAR"))
        issues = forestry.inventory_issues(trees, used, (low, high), (least, most), ratio, distance, similar, feedback)
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("row", int), ("tree_no", str), ("plot", str), ("issue", str), ("detail", str)],
            source.wkbType(), source.sourceCrs())
        for i, issue, detail in issues:
            add_feature(sink, shape(rows[i]), [trees[i].row, trees[i].number, trees[i].plot, issue, detail])
        counts, faulty = Counter(issue for _, issue, _ in issues).most_common(), len({i for i, *_ in issues})
        for issue, n in counts:
            feedback.pushInfo(f"{issue}: {n}")
        feedback.pushInfo(f"Rows with an issue: {faulty} of {len(trees)}")
        report = Report("Inventory data check", source.sourceName())
        report.facts([("Rows checked", len(trees)), ("Rows with an issue", faulty)])
        report.text(f"Checked: {', '.join(used.values()) or 'nothing, no field was chosen'}.")
        report.heading("Issues")
        if issues:
            report.table(("Issue", "Rows"), counts)
            report.table(("Row", "Tree", "Plot", "Issue", "Detail"), [
                (str(trees[i].row), trees[i].number, trees[i].plot, *issue) for i, *issue in issues[:500]])
            if len(issues) > 500:
                report.text(f"These are the first 500 of {len(issues)} issues. The issue layer has them all.")
        else:
            report.text("No issues were found with these limits.")
        report.text(f"Limits: DBH {low:g} to {high:g} cm, height {least:g} to {most:g} m, distance {distance:g} m, "
                    f"z-score of the height / DBH ratio {ratio:g}, similarity of names {similar:g}. An issue is a "
                    "hint, not a proof of a mistake.", note=True)
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        report.save(path, "Forestry Toolkit for QGIS")
        self.style(context, dest, lambda layer: single(layer, "#e53935", 2.8))
        return {"OUTPUT": dest, "REPORT": path, "ISSUE_COUNT": len(issues), "ROWS_WITH_ISSUES": faulty}


ALGORITHMS = [InventoryTemplate, ImportInventory, InventoryCheck, TreeVolume, LogVolume, StandTable, SamplePlots,
              CruisingGrid, TreeNumbering]
