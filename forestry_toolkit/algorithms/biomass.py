"""Biomass and carbon tools: per tree, per area and change between two dates."""
from collections import Counter

from qgis.core import QgsWkbTypes

from ..core import biomass, forestry
from ..core.report import Report
from .base import POINT, POLYGON, TABLE, ForestryAlgorithm, add_feature, features, measurer, number
from .styles import categories, single
from .tables import (NO_POLYGONS, Areas, add_columns, cell, check_plot_names, column, extended, label, point_of,
                     positive, rounded, shape, walk)

LIMITS = ("The result is a screening estimate, not a carbon certification: a project that reports or sells carbon must "
          "follow the methodology of its standard, with its own sampling, equations and verification.")


class _TreeCarbon(ForestryAlgorithm):
    """Shared by the two tools per tree: wood density, below-ground share, carbon fraction and the output fields."""

    GROUP = "biomass"
    ICON = "/mActionCalculateField.svg"

    def add_density(self):
        self.add_field("DENSITY_FIELD", "Wood density field (g/cm³)", "INPUT", optional=True)
        self.add_number("DENSITY", "Wood density where the field is empty (g/cm³)", 0.6, 0.05, 2,
                        help="Oven-dry mass per green volume. Look the species up in a wood density database. Means "
                             "for tropical trees are 0.57 in Asia, 0.58 in Africa and 0.60 in America (Brown 1997).")

    def add_pools(self):
        self.add_number("ROOT", "Below-ground biomass per above-ground biomass", 0.21, 0, 5,
                        help="0.21 is for tropical rainforest in Asia; America 0.22, Africa 0.53 to 0.83 (IPCC 2019 "
                             "Refinement, table 4.4). 0 leaves the roots out.")
        self.add_number("FRACTION", "Carbon fraction of dry biomass", 0.47, 0.1, 1, advanced=True,
                        help="IPCC 2006, table 4.3.")

    def write(self, parameters, context, feedback, source, method, agb_of, extra=()):
        """agb_of(cells) gives (kg, origin of the wood density, values of the extra fields); kg is None when unknown."""
        ratio, fraction = (self.parameterAsDouble(parameters, n, context) for n in ("ROOT", "FRACTION"))
        totals, count, missing = [0.0] * 4, 0, 0

        def calculate(cells):
            nonlocal totals, count, missing
            agb, origin, more = agb_of(cells)
            if agb is None:
                missing += 1
                return [None] * (6 + len(extra))
            values = (agb, *biomass.pools(agb, ratio, fraction))
            totals, count = [t + v for t, v in zip(totals, values)], count + 1
            return [*(round(v, 3) for v in values), method, origin, *more]

        dest = add_columns(self, parameters, context, feedback, source, [
            ("agb_kg", float), ("bgb_kg", float), ("carbon_kg", float), ("co2e_kg", float), ("bio_method", str),
            ("rho_source", str), *extra], calculate)
        agb, below, carbon, co2e = (t / 1000 for t in totals)
        feedback.pushInfo(f"Trees: {count}   above-ground biomass: {agb:.3f} t   below-ground: {below:.3f} t")
        feedback.pushInfo(f"Carbon: {carbon:.3f} t C = {co2e:.3f} t CO2e")
        if missing:
            feedback.pushWarning(f"{missing} trees have no result, because a value the method needs is missing.")
        return {"OUTPUT": dest, "COUNT": count, "MISSING_COUNT": missing, "AGB_T": agb, "BGB_T": below,
                "CARBON_T": carbon, "CO2E_T": co2e}


def _density(cells, index, constant):
    """(g/cm³, 'field' or 'constant')."""
    value = positive(cell(cells, index))
    if value is not None and value > 2:
        raise ValueError(f"The wood density field has the value {value:g}. This tool needs g/cm³, so the value must be "
                         "below 2: divide kg/m³ by 1000.")
    return (constant, "constant") if value is None else (value, "field")


class TreeBiomass(_TreeCarbon):
    NAME = "treebiomass"
    TITLE = "Tree biomass and carbon from DBH"
    TAGS = "biomass,carbon,agb,allometric,chave,brown,basuki,co2,redd,biomassa,karbon,alometrik,mangrove,sawit"
    HELP = ("Above-ground biomass of every tree from a published equation, then below-ground biomass, carbon and CO2 "
            "equivalent (carbon x 44/12). All in kg of dry mass per tree; the log has the totals in tonnes.\n\n"
            "Equations (AGB in kg, D = DBH in cm, H = height in m, r = wood density in g/cm³):\n"
            "- Chave et al. 2014, doi:10.1111/gcb.12629, natural tropical forest, D 5 to 212: 0.0673 (r D² H)^0.976. "
            "Without height: exp(-1.803 - 0.976 E + 0.976 ln r + 2.673 ln D - 0.0299 (ln D)²), where E is the "
            "environmental stress of the site.\n"
            "- Chave et al. 2005, doi:10.1007/s00442-005-0100-x, r exp(a + b ln D + 0.207 (ln D)² - 0.0281 (ln D)³): "
            "dry, D 5 to 63; moist, 5 to 156; wet, 5 to 133; mangrove, 5 to 42.\n"
            "- Brown 1997, FAO Forestry Paper 134, moist forest, D 5 to 148: exp(-2.134 + 2.530 ln D).\n"
            "- Manuri et al. 2016, doi:10.1186/s40663-016-0087-2, dipterocarp forest in Kalimantan, D 13 to 172: 0.277 "
            "(D² r)^1.238.\n"
            "- Basuki et al. 2009, doi:10.1016/j.foreco.2009.01.027, dipterocarp forest in East Kalimantan, D 6 to "
            "200: 0.318 D^2.196. Two later studies with felled trees found it 21 and 31 % too low.\n"
            "- Migolet et al. 2020, doi:10.3390/f11050544, oil palm of 35 years, D 49 to 58, stem height 6.7 to 10 m: "
            "1.0007 exp(-2.335 + 0.832 ln(D² H)).\n\n"
            "Choose the equation made for your forest type and region. Trees outside the sizes it was made from are "
            "calculated but marked in the field in_range. One tree is often 50 % off; for the sum of a whole hectare "
            "the error of the equation is usually below 10 % (Chave et al. 2014).\n\n" + LIMITS)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", TABLE)
        self.add_enum("EQUATION", "Equation", [e.title for e in biomass.EQUATIONS]
                      + ["Own equation a x DBH^b x height^c x density^d"])
        self.add_field("DBH", "DBH (cm)", "INPUT", "dbh_cm")
        self.add_field("HEIGHT", "Height (m)", "INPUT", "height_m", optional=True)
        self.add_density()
        self.add_number("STRESS", "Environmental stress E (Chave et al. 2014 without height)", None, optional=True,
                        help="Read it for your site from the map of the authors, "
                             "https://jeromechave.github.io/pantropical_allometry.htm")
        self.add_pools()
        for name, title, default in (("A", "Own equation: a", None), ("B", "Own equation: b", 2.5),
                                     ("C", "Own equation: c", 0.0), ("D", "Own equation: d", 0.0)):
            self.add_number(name, title, default, optional=default is None, advanced=True)
        self.add_sink("OUTPUT", "Trees with biomass", TABLE)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        d, h, r = (column(self, parameters, n, source, context) for n in ("DBH", "HEIGHT", "DENSITY_FIELD"))
        choice = self.parameterAsEnum(parameters, "EQUATION", context)
        a, stress = (self.optional_number(parameters, n, context) for n in ("A", "STRESS"))
        if choice < len(biomass.EQUATIONS):
            equation = biomass.EQUATIONS[choice]
        elif a is None:
            raise ValueError("Enter the coefficient a of your own equation.")
        else:
            equation = biomass.own_equation(a, *(self.parameterAsDouble(parameters, n, context) for n in "BCD"))
        if "h" in equation.needs and h is None:
            raise ValueError("This equation needs the tree height. Choose the height field or an equation without "
                             "height.")
        if "e" in equation.needs and stress is None:
            raise ValueError("This equation needs the environmental stress E of your site. Read it from the map at "
                             "https://jeromechave.github.io/pantropical_allometry.htm")
        constant, outside = self.parameterAsDouble(parameters, "DENSITY", context), 0

        def agb_of(cells):
            nonlocal outside
            dbh, height = positive(cells[d]), positive(cell(cells, h))
            if dbh is None or ("h" in equation.needs and height is None):
                return None, None, ()
            rho, origin = _density(cells, r, constant)
            inside = biomass.in_range(equation, dbh, height)
            outside += not inside
            return equation.agb(dbh, height, rho, stress), origin if "r" in equation.needs else None, (inside,)

        result = self.write(parameters, context, feedback, source, equation.title, agb_of, [("in_range", bool)])
        if outside:
            feedback.pushWarning(f"{outside} trees are outside the sizes the equation was made from (DBH "
                                 f"{equation.dbh[0]:g} to {equation.dbh[1]:g} cm). Their biomass is an extrapolation, "
                                 "see the field in_range.")
        return {**result, "OUTSIDE_COUNT": outside}


class VolumeBiomass(_TreeCarbon):
    NAME = "volumebiomass"
    TITLE = "Tree biomass and carbon from volume"
    TAGS = "biomass,carbon,volume,bef,expansion factor,wood density,co2,biomassa,karbon,berat jenis,faktor ekspansi"
    HELP = ("Biomass and carbon from the stem volume of every tree, for inventories that already have volumes.\n\n"
            "Above-ground biomass (kg) = volume (m³) x wood density (g/cm³) x 1000 x BEF. The biomass expansion factor "
            "BEF adds branches and leaves to the stem. Then below-ground biomass, carbon and CO2 equivalent (carbon x "
            "44/12) are added.\n\n"
            "The volume must be the standing volume with bark up to the first main branch, which is what the BEF of "
            "Brown (1997, FAO Forestry Paper 134) belongs to: 1.74 in broadleaved forest with 190 t/ha of stem biomass "
            "or more. In a poorer stand the factor is larger, exp(3.213 - 0.506 ln B) with B = stem biomass in t/ha, "
            "for example 2.4 at 100 t/ha and 3.4 at 50 t/ha.\n\n"
            "Limits: a BEF describes a stand. For single trees, and whenever you have the DBH, 'Tree biomass and "
            "carbon from DBH' is the better tool.\n\n" + LIMITS)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees", TABLE)
        self.add_field("VOLUME", "Volume (m³)", "INPUT", "vol_est_m3")
        self.add_density()
        self.add_number("BEF", "Biomass expansion factor (BEF)", 1.74, 1, 20,
                        help="From stem to whole tree above ground. Do not use a factor made for the yearly increment.")
        self.add_pools()
        self.add_sink("OUTPUT", "Trees with biomass", TABLE)

    def compute(self, parameters, context, feedback):
        source = self.source(parameters, "INPUT", context)
        v, r = (column(self, parameters, n, source, context) for n in ("VOLUME", "DENSITY_FIELD"))
        constant, factor = (self.parameterAsDouble(parameters, n, context) for n in ("DENSITY", "BEF"))

        def agb_of(cells):
            volume = positive(cells[v])
            if volume is None:
                return None, None, ()
            rho, origin = _density(cells, r, constant)
            return biomass.from_volume(volume, rho, factor), origin, ()

        return self.write(parameters, context, feedback, source, f"volume x density x BEF {factor:g}", agb_of)


class CarbonStock(ForestryAlgorithm):
    NAME = "carbonstock"
    TITLE = "Carbon stock per area"
    GROUP = "biomass"
    ICON = "/mActionSum.svg"
    TAGS = "carbon,stock,biomass,hectare,plot,co2,report,stok karbon,cadangan karbon,per hektar,laporan"
    HELP = ("Adds up the carbon of trees or sample plots for every polygon: tonnes per hectare, total tonnes and CO2 "
            "equivalent (carbon x 44/12), with an HTML report.\n\n"
            "All trees measured: the sum of the trees inside each polygon, divided by its area.\n"
            "Trees in sample plots: the trees of one plot are added up first; the plot belongs to the polygon in which "
            "the middle of its trees lies. Points are plots: each point has the carbon of its plot in t/ha.\n\n"
            "For sample plots every polygon gets its mean and 95 % confidence interval (Student's t), and the total "
            "weights the polygons with their area. A polygon with one plot has no interval, a polygon without plots "
            "has no result and is not part of the total. The interval only covers the sampling: errors of the biomass "
            "equation come on top.\n\n"
            "A plot without trees needs a row with its plot name, otherwise the stock is too high.\n\n" + LIMITS)

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("INPUT", "Trees or plots", POINT)
        self.add_enum("KIND", "What the points are", ["All trees of the polygons (kg per tree)",
                                                      "Trees in sample plots (kg per tree)", "Sample plots (t per ha)"])
        self.add_field("CARBON", "Carbon", "INPUT", "carbon_kg", help="kg per tree, or t/ha when the points are plots.")
        self.add_field("PLOT", "Plot", "INPUT", "plot", optional=True, help="Only for trees in sample plots.")
        self.add_number("PLOT_AREA", "Area of one plot (m²)", None, 0.1, 1e7, optional=True,
                        help="Only for sample plots.")
        self.add_source("AREA", "Area polygons", POLYGON)
        self.add_field("AREA_NAME", "Name field of the polygons", "AREA", optional=True)
        self.add_sink("OUTPUT", "Carbon stock", POLYGON)
        self.add_file_out("REPORT", "Report", "HTML (*.html)")

    def compute(self, parameters, context, feedback):
        source, polygons = (self.source(parameters, n, context) for n in ("INPUT", "AREA"))
        carbon, plot = (column(self, parameters, n, source, context) for n in ("CARBON", "PLOT"))
        kind = self.parameterAsEnum(parameters, "KIND", context)
        size = self.optional_number(parameters, "PLOT_AREA", context)
        if kind and size is None:
            raise ValueError("Enter the area of one plot.")
        if kind == 1 and plot is None:
            raise ValueError("Choose the field with the plot of each tree.")
        crs, field = polygons.sourceCrs(), column(self, parameters, "AREA_NAME", polygons, context)
        measure, blocks = measurer(crs, context), [f for f in features(polygons, crs, context) if f.hasGeometry()]
        if not blocks:
            raise ValueError(NO_POLYGONS)
        hectares = [measure.measureArea(f.geometry()) / 10000 for f in blocks]
        names = [label(f.attributes()[field]) if field is not None else str(f.id()) for f in blocks]

        spots, amounts, unknown, lost = {}, Counter(), 0, 0  # per tree, or per plot when trees stand in plots
        for f in walk(source, context, feedback, crs):
            (x, y), cells = point_of(f), f.attributes()
            name = label(cells[plot]) if kind == 1 else f.id()
            if x is None or name == "":
                lost += 1
                continue
            value = number(cells[carbon])
            unknown += value is None
            spots.setdefault(name, []).append((x, y))
            amounts[name] += value or 0.0
        if kind == 1:
            check_plot_names(spots, dict.fromkeys(spots, size), crs, context)
        inside, members, outside = Areas([f.geometry() for f in blocks]), [], 0
        for name, points in spots.items():
            i = inside.find(*(sum(v) / len(points) for v in zip(*points)))
            outside += i is None
            if i is not None:
                members.append((i, amounts[name] if kind == 2 else amounts[name] / 1000))  # t per ha, or t
        if lost:
            feedback.pushWarning(f"{lost} rows have no position{' or no plot' if kind == 1 else ''} and are left out.")
        if unknown:
            feedback.pushWarning(f"{unknown} rows have no carbon value and count as 0. That is right for plots without "
                                 "trees only.")
        if outside:
            feedback.pushWarning(f"{outside} {'plots' if kind else 'trees'} lie outside the polygons and are left out.")
        if not members:
            raise ValueError("No tree or plot lies inside the polygons.")
        counts = Counter(i for i, _ in members)
        if kind:
            area = size / 10000
            whole, parts = forestry.estimate([v * area if kind == 2 else v for _, v in members], [area] * len(members),
                                             [i for i, _ in members], {i: hectares[i] for i in counts})
            covered = sum(hectares[i] for i in counts)
        else:
            sums = Counter()
            for i, value in members:
                sums[i] += value
            parts = {i: forestry.Estimate(counts[i], sums[i] / ha, *[None] * 6) for i, ha in enumerate(hectares)}
            covered = sum(hectares)
            whole = forestry.Estimate(len(members), sum(sums.values()) / covered, *[None] * 6)

        fields, kept = extended(polygons, [("count", int), ("area_ha", float), ("c_t_ha", float), ("c_low", float),
                                           ("c_high", float), ("error_pct", float), ("c_t", float), ("co2e_t", float)])
        sink, dest = self.sink(parameters, "OUTPUT", context, fields, QgsWkbTypes.multiType(polygons.wkbType()), crs)
        rows = []
        for i, (f, ha) in enumerate(zip(blocks, hectares)):
            e = parts.get(i, forestry.Estimate(0, *[None] * 7))
            total = None if e.mean is None else e.mean * ha
            row = [counts[i], round(ha, 4), *(rounded(v, 3) for v in (e.mean, e.low, e.high, e.error, total)),
                   rounded(None if total is None else total * biomass.CO2, 3)]
            geometry = f.geometry()
            geometry.convertToMultiType()
            add_feature(sink, geometry, [f.attributes()[k] for k in kept] + row)
            rows.append((names[i], *row))
        if len(parts) < len(blocks):
            feedback.pushWarning(f"{len(blocks) - len(parts)} polygons have no plots. They have no result and are not "
                                 "part of the total.")
        stock = whole.mean * covered
        feedback.pushInfo(f"Carbon: {whole.mean:.2f} t/ha on {covered:.4f} ha, {stock:.2f} t C = "
                          f"{stock * biomass.CO2:.2f} t CO2e")
        report = Report("Carbon stock", f"{source.sourceName()} in {polygons.sourceName()}")
        report.facts([("Plots" if kind else "Trees", len(members)), ("Area (ha)", covered),
                      ("Carbon (t/ha)", whole.mean)]
                     + ([("95 % from (t/ha)", whole.low), ("95 % to (t/ha)", whole.high),
                         ("Sampling error (%)", whole.error)] if kind else [])
                     + [("Carbon (t)", stock), ("CO2 equivalent (t)", stock * biomass.CO2)])
        report.heading("Polygons")
        report.table(("Name", "Plots" if kind else "Trees", "Area (ha)", "Carbon (t/ha)", "95 % from", "95 % to",
                      "Sampling error (%)", "Carbon (t)", "CO2 equivalent (t)"), rows)
        report.heading("Method")
        report.text(f"Carbon from the field '{source.fields()[carbon].name()}'. CO2 equivalent = carbon x 44/12. Areas "
                    "are measured on the ellipsoid.")
        report.text("Mean of the plots of each polygon, 95 % confidence interval with Student's t; the total weights "
                    "the polygons with their area (Cochran 1977, Sampling Techniques). It assumes plots placed at "
                    "random or on a grid with a random start, and does not include the error of the biomass "
                    "equation." if kind else
                    "Sum of all trees inside each polygon. There is no sampling error, but errors of measurement and "
                    "of the biomass equation are not shown.")
        report.text(LIMITS, note=True)
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        report.save(path, "Forestry Toolkit for QGIS")
        self.style(context, dest, lambda layer: single(layer, "#1f7a4d"))
        return {"OUTPUT": dest, "REPORT": path, "C_T_HA": whole.mean, "C_T": stock, "CO2E_T": stock * biomass.CO2,
                "ERROR_PCT": number(whole.error)}


class CarbonChange(ForestryAlgorithm):
    NAME = "carbonchange"
    TITLE = "Carbon change between two dates"
    GROUP = "biomass"
    ICON = "/mActionHistory.svg"
    TAGS = "carbon,change,stock difference,emission,removal,sequestration,perubahan karbon,emisi,serapan,selisih stok"
    HELP = ("Compares the carbon stock of the same polygons at two dates and gives the change per hectare, per polygon "
            "and per year, also in t CO2 equivalent (carbon x 44/12). Polygons are matched by their ID.\n\n"
            "Method: stock difference, (stock 2 - stock 1) / years (IPCC 2006, volume 4, chapter 2, equation 2.5). "
            "Both stocks apply to the area of the first date; the log names polygons whose area differs by more than 1 "
            "%.\n\n"
            "A positive value is uptake from the atmosphere, a negative value a loss. National reports to the UNFCCC "
            "use the opposite sign.\n\n"
            "Limits: use the same plots, equations and settings at both dates, otherwise you measure the change of "
            "method. A change smaller than the sampling errors of the two stocks proves nothing. Dead wood, litter, "
            "soil and wood products are not included.\n\n" + LIMITS)
    COLORS = {"gain": "#2e7d32", "loss": "#c62828", "no change": "#9e9e9e", "no value": "#bdbdbd",
              "only before": "#f9a825", "only after": "#1565c0"}

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_source("BEFORE", "Carbon stock at the first date", POLYGON)
        self.add_field("ID_BEFORE", "ID field, first date", "BEFORE")
        self.add_field("C_BEFORE", "Carbon field, first date (t/ha)", "BEFORE", "c_t_ha")
        self.add_source("AFTER", "Carbon stock at the second date", POLYGON)
        self.add_field("ID_AFTER", "ID field, second date", "AFTER")
        self.add_field("C_AFTER", "Carbon field, second date (t/ha)", "AFTER", "c_t_ha")
        self.add_number("YEARS", "Years between the dates", 1.0, 0.01, 1000)
        self.add_sink("OUTPUT", "Carbon change", POLYGON)

    def compute(self, parameters, context, feedback):
        sources = [self.source(parameters, n, context) for n in ("BEFORE", "AFTER")]
        crs, years = sources[0].sourceCrs(), self.parameterAsDouble(parameters, "YEARS", context)
        measure, dates = measurer(crs, context), []
        for source, end in zip(sources, ("BEFORE", "AFTER")):
            key, carbon = (column(self, parameters, f"{n}_{end}", source, context) for n in ("ID", "C"))
            found = {}
            for f in walk(source, context, feedback, crs):
                name = label(f.attributes()[key])
                if name in found:
                    raise ValueError(f"The ID '{name}' occurs more than once in '{source.sourceName()}'. Dissolve the "
                                     "polygons by ID first.")
                geometry = shape(f)
                found[name] = (geometry, number(f.attributes()[carbon]),
                               0.0 if geometry is None else measure.measureArea(geometry) / 10000)
            dates.append(found)
        before, after = dates
        if not set(before) & set(after):
            raise ValueError("No ID occurs at both dates. Check the ID fields.")
        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("id", str), ("area_ha", float), ("c_before", float), ("c_after", float), ("dc_t_ha", float),
            ("dc_t", float), ("dc_t_yr", float), ("co2e_t_yr", float), ("status", str)],
            QgsWkbTypes.multiType(sources[0].wkbType()), crs)
        total, area, statuses, resized = 0.0, 0.0, Counter(), []
        for name in [*before, *(n for n in after if n not in before)]:
            geometry, old, hectares = before.get(name) or after[name]
            new = after[name][1] if name in after else None
            old = old if name in before else None
            change = None if old is None or new is None else (new - old) * hectares
            status = ("only before" if name not in after else "only after" if name not in before else "no value"
                      if change is None else "gain" if change > 0 else "loss" if change < 0 else "no change")
            statuses[status] += 1
            if change is not None:
                total, area = total + change, area + hectares
                if abs(after[name][2] - hectares) > 0.01 * hectares:
                    resized.append(name)
            if geometry is not None:
                geometry.convertToMultiType()
            add_feature(sink, geometry, [
                name, round(hectares, 4), old, new, *([None] * 4 if change is None else (
                    round(v, 3) for v in (new - old, change, change / years, change / years * biomass.CO2))), status])
        feedback.pushInfo("Polygons: " + ", ".join(f"{n} {status}" for status, n in statuses.most_common()))
        feedback.pushInfo(f"Change on {area:.4f} ha in {years:g} years: {total:+.2f} t C, {total / years:+.2f} t C per "
                          f"year = {total / years * biomass.CO2:+.2f} t CO2e per year")
        if resized:
            feedback.pushWarning(f"The area of {len(resized)} polygons differs by more than 1 % between the dates "
                                 f"({', '.join(resized[:10])}{' ...' if len(resized) > 10 else ''}). The first area is "
                                 "used.")
        self.style(context, dest, lambda layer: categories(layer, "status", self.COLORS))
        return {"OUTPUT": dest, "CHANGE_T": total, "CHANGE_T_YR": total / years,
                "CO2E_T_YR": total / years * biomass.CO2, "COMPARED_HA": area}


ALGORITHMS = [TreeBiomass, VolumeBiomass, CarbonStock, CarbonChange]
