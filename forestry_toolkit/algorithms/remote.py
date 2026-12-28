"""Remote sensing: spectral indices, burn severity, cloud masks, land cover classes and image search."""
import json
from pathlib import Path
from urllib.parse import quote

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsGeometry, QgsProcessingParameterBand,
                       QgsProcessingParameterDateTime, QgsProcessingParameterExtent)
from qgis.PyQt.QtGui import QColor

from .. import net
from ..core import classify, indices, stac
from ..core.common import step
from ..core.raster import Raster
from ..core.report import Report
from . import base
from .base import POLYGON, TABLE, ForestryAlgorithm, add_feature, features, number, text
from .monitoring import crs_of
from .styles import ramp, raster_classes, single

BANDS = {"blue": "Blue band", "green": "Green band", "red": "Red band", "nir": "Near infrared band",
         "swir1": "Short-wave infrared band, 1.6 µm", "swir2": "Short-wave infrared band, 2.2 µm"}


class _FromBands(ForestryAlgorithm):
    """Shared by the tools that must know which band holds which colour, and how its values become reflectance."""

    GROUP = "remote"

    def add_sensor(self, parent, roles):
        self.add_enum("SENSOR", "Bands of the image", list(indices.SENSORS),
                      help="The order of the bands in the file. For another order, enter the band numbers in the "
                           "advanced settings.")
        self.add_enum("VALUES", "Values of the image", ["Detect from the values", *indices.SCALES],
                      help="Satellite files store reflectance as whole numbers. The log shows what was detected: check "
                           "it, above all for scenes full of snow or bright sand and for files without the visible "
                           "bands.")
        for role in roles:
            self.add_band(role.upper(), BANDS[role], parent, None, optional=True, advanced=True)

    def bands(self, parameters, context, feedback, raster, roles):
        """{role: band number}, from the advanced settings or else from the chosen order of bands."""
        usual, out = list(indices.SENSORS.values())[self.parameterAsEnum(parameters, "SENSOR", context)], {}
        for role in roles:
            band = self.parameterAsInt(parameters, role.upper(), context) or usual.get(role)
            if not band:
                raise ValueError(f"{BANDS[role]}: images of the chosen kind do not have it. Choose another index, or "
                                 "enter the band number in the advanced settings.")
            if band > raster.count:
                raise ValueError(f"{BANDS[role]}: band {band} does not exist, '{Path(raster.path).name}' has "
                                 f"{raster.count} band(s). Check 'Bands of the image'.")
            name = raster.ds.GetRasterBand(band).GetDescription()
            feedback.pushInfo(f"{BANDS[role]}: {band}" + (f" ({name})" if name else ""))
            out[role] = band
        return out

    def scale(self, parameters, context, feedback, raster, bands, need_reflectance=False):
        """(scale, offset) that turns the values of this image into reflectance. bands is the result of bands()."""
        # Look at all colours, not only the ones in use: near and short-wave infrared alone are too bright to tell
        # whether an offset is in the values.
        usual = list(indices.SENSORS.values())[self.parameterAsEnum(parameters, "SENSOR", context)]
        low, high = indices.value_range(raster, {n for n in {**usual, **bands}.values() if n <= raster.count})
        likely, choice = indices.likely_scale(low, high), self.parameterAsEnum(parameters, "VALUES", context)
        name = list(indices.SCALES)[choice - 1] if choice else likely
        feedback.pushInfo(f"Values of '{Path(raster.path).name}': {name}")
        if name != likely:
            feedback.pushWarning(f"Its values run from {low:g} to {high:g}, which looks more like '{likely}'. With the "
                                 "wrong choice the result is wrong.")
        scale, offset = indices.SCALES[name]
        if need_reflectance and high * scale + offset > 1.6:
            feedback.pushWarning("EVI, EVI2 and SAVI need reflectance between 0 and 1. This image goes up to "
                                 f"{high * scale + offset:g}, so these indices are wrong.")
        return scale, offset


class SpectralIndex(_FromBands):
    NAME = "spectralindex"
    TITLE = "Spectral indices"
    ICON = "/mActionCalculateField.svg"
    TAGS = "ndvi,gndvi,evi,evi2,savi,ndwi,ndmi,mndwi,nbr,exg,vari,index,vegetation,water,indeks vegetasi,indeks air"
    HELP = ("Calculates one or more indices of a satellite or drone image, one band per index.\n\n"
            "R, G, B, NIR, SWIR1 and SWIR2 are reflectance:\n"
            "NDVI = (NIR - R) / (NIR + R), Rouse 1974\n"
            "GNDVI = (NIR - G) / (NIR + G), Gitelson 1996\n"
            "EVI = 2.5 (NIR - R) / (NIR + 6 R - 7.5 B + 1), Huete 2002\n"
            "EVI2 = 2.5 (NIR - R) / (NIR + 2.4 R + 1), Jiang 2008\n"
            "SAVI = 1.5 (NIR - R) / (NIR + R + 0.5), Huete 1988\n"
            "NDWI = (G - NIR) / (G + NIR), McFeeters 1996\n"
            "NDMI = (NIR - SWIR1) / (NIR + SWIR1), Wilson and Sader 2002 after Gao 1996\n"
            "MNDWI = (G - SWIR1) / (G + SWIR1), Xu 2006\n"
            "NBR = (NIR - SWIR2) / (NIR + SWIR2), Key and Benson 2006\n"
            "ExG = (2 G - R - B) / (R + G + B), Woebbecke 1995\n"
            "VARI = (G - R) / (G + R - B), Gitelson 2002\n\n"
            "Sentinel-2 files since 25 January 2022 contain an offset of 1000 and Landsat Collection 2 has its own "
            "scale and offset. Without them every index is wrong, so the tool looks at the values and corrects them. "
            "Reflectance below zero counts as zero. EVI, EVI2 and SAVI make no sense for plain RGB numbers.\n\n"
            "Clouds and shadows have an index too: remove them first with 'Mask clouds and shadows'.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Image")
        self.add_enum("INDICES", "Indices", [f"{name}: {what[0]}" for name, what in indices.INDICES.items()], [0],
                      multiple=True)
        self.add_sensor("INPUT", BANDS)
        self.add_raster_out("OUTPUT", "Spectral indices")

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        raster, every = Raster(path), list(indices.INDICES)
        names = [every[i] for i in self.parameterAsEnums(parameters, "INDICES", context)]
        needed = {role for name in names for role in indices.INDICES[name][1].split()}
        bands = self.bands(parameters, context, feedback, raster, [role for role in BANDS if role in needed])
        scale = self.scale(parameters, context, feedback, raster, bands, bool(indices.NEED_REFLECTANCE & set(names)))
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        indices.calculate(path, out, names, bands, scale, feedback)
        self.style(context, out, _index_style)
        return {"OUTPUT": out}


class BurnSeverity(_FromBands):
    NAME = "burnseverity"
    TITLE = "Burn severity (dNBR)"
    ICON = "/mActionLocalHistogramStretch.svg"
    TAGS = "fire,burn,severity,nbr,dnbr,rbr,burned area,usgs,karhutla,kebakaran,bekas terbakar,keparahan"
    HELP = ("Compares an image from before a fire with one from after it, and maps how strongly the vegetation "
            "burned.\n\nMethod: NBR = (NIR - SWIR2) / (NIR + SWIR2) and dNBR = NBR before - NBR after. Classes of Key "
            "and Benson (2006), also used by USGS: from 0.10 low, 0.27 moderate-low, 0.44 moderate-high and 0.66 high "
            "severity; below -0.10 regrowth. Values below -0.55 or above 1.35 are marked as not plausible. The second "
            "band of the dNBR raster is RBR = dNBR / (NBR before + 1.001) (Parks 2014), which suits thin vegetation "
            "better.\n\nUse images of the same sensor and season, mask the clouds in both, and clip them to the "
            "surroundings of the fire: harvest, ploughing, floods and drought lower NBR as well. Open water is left "
            "out, because a shore that dries out looks like a burn. Draw an area that certainly did not burn, of the "
            "same kind of vegetation, to take the change of season and weather off the whole map.\n\n"
            "Limits: the class limits are example values from forest fires in the western United States. They shift "
            "with the vegetation, the soil and the time since the fire, so check them in the field before you report "
            "burned areas.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("BEFORE", "Before the fire")
        self.add_raster("AFTER", "After the fire")
        self.add_enum("KIND", "Input", ["Satellite images", "NBR rasters, such as those of 'Spectral indices'"])
        self.add_sensor("BEFORE", ("nir", "swir2", "green"))
        self.add_bool("WATER", "Leave out open water", True,
                      help="Cells where (green - SWIR2) / (green + SWIR2) is above 0 in either image (Xu 2006). Only "
                           "for satellite images.")
        self.add_source("UNBURNED", "Area that did not burn", POLYGON, optional=True,
                        help="Its mean dNBR is taken off every cell, which removes the change of season and weather.")
        self.add_raster_out("CLASSES", "Burn severity")
        self.add_raster_out("CHANGE", "dNBR and RBR")
        self.add_sink("SUMMARY", "Area per severity class", TABLE)
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def compute(self, parameters, context, feedback):
        paths = [self.raster_path(parameters, name, context) for name in ("BEFORE", "AFTER")]
        numbers, scales, green = (1,), (None, None), None
        if self.parameterAsEnum(parameters, "KIND", context) == 0:
            rasters = [Raster(path) for path in paths]
            bands = [self.bands(parameters, context, feedback, r, ("nir", "swir2")) for r in rasters][0]
            numbers = tuple(bands.values())
            if self.parameterAsBool(parameters, "WATER", context):
                try:
                    green = self.bands(parameters, context, feedback, rasters[0], ("green",))["green"]
                except ValueError as e:
                    feedback.pushWarning(f"Water is not left out. {e}")
            # One image can be older and one newer than the change of the Sentinel-2 format, so each has its own scale.
            scales = [self.scale(parameters, context, feedback, r, bands) for r in rasters]
        change, classes = (self.parameterAsOutputLayer(parameters, name, context) for name in ("CHANGE", "CLASSES"))
        unburned = self.source(parameters, "UNBURNED", context, optional=True)
        areas = [] if unburned is None else [
            bytes(f.geometry().asWkb()) for f in features(unburned, crs_of(Raster(paths[0])), context, [])]
        hectares, facts = indices.burn_severity(*paths, change, classes, numbers, scales, feedback, green, areas)
        if unburned is not None:
            feedback.pushInfo(f"Mean dNBR of the unburned area, taken off every cell: {facts['offset']:.3f}")
            if abs(facts["offset"]) > 0.1:
                feedback.pushWarning("The unburned area changed a lot. Check that both images are from the same season "
                                     "and that the area did not burn.")
        if green:
            feedback.pushInfo(f"Left out as open water: {facts['water_ha']:,.2f} ha")

        total, burned = sum(hectares.values()), sum(hectares[value] for value in indices.BURNED)
        sink, summary = self.sink(parameters, "SUMMARY", context, [
            ("class", int), ("severity", str), ("area_ha", float), ("share_pct", float)], Qgis.WkbType.NoGeometry,
            QgsCoordinateReferenceSystem())
        rows = [[value, label, round(hectares[value], 4), round(100 * hectares[value] / total, 2)]
                for value, (label, _) in indices.SEVERITY.items()]
        for row in rows:
            add_feature(sink, None, row)
            feedback.pushInfo(f"{row[1]}: {row[2]:,.2f} ha ({row[3]:.1f} %)")
        feedback.pushInfo(f"Burned (low to high severity): {burned:,.2f} ha")

        report = Report("Burn severity", " / ".join(Path(path).name for path in paths))
        report.facts([("Burned, low to high severity (ha)", burned), ("Compared area (ha)", total),
                      ("Left out as open water (ha)", facts["water_ha"]), ("dNBR offset", facts["offset"])])
        report.heading("Area per class")
        report.bars([row[1:3] for row in rows], "Area per severity class", "ha")
        report.table(["Class", "Severity", "Area (ha)", "Share (%)"], rows)
        report.text("Classes after Key and Benson (2006). The limits are example values from forest fires in the "
                    "western United States and shift with the vegetation, the soil and the time since the fire. "
                    "Validate them in the field before you use these areas. Clouds, harvest, floods and drought can "
                    "look like fire.", note=True)
        results = {"CLASSES": classes, "CHANGE": change, "SUMMARY": summary, "BURNED_HA": burned,
                   "OFFSET": facts["offset"], "WATER_HA": facts["water_ha"]}
        path = self.parameterAsFileOutput(parameters, "REPORT", context)
        if path:
            report.save(path, "Forestry Toolkit for QGIS")
            results["REPORT"] = path
        self.style(context, classes, lambda layer: raster_classes(
            layer, [(value, color, label) for value, (label, color) in indices.SEVERITY.items()]))
        self.style(context, change, lambda layer: ramp(layer, [
            (-0.5, "#1b7837"), (0, "#f7f7f7"), (0.27, "#feb24c"), (0.66, "#f03b20"), (1.3, "#7a0177")]))
        return results


class CloudMask(ForestryAlgorithm):
    NAME = "cloudmask"
    TITLE = "Mask clouds and shadows"
    GROUP = "remote"
    ICON = "/mActionInvertSelection.svg"
    TAGS = "cloud,shadow,cirrus,snow,scl,qa_pixel,fmask,sentinel-2,landsat,awan,bayangan,masking"
    HELP = ("Sets clouds, cloud shadows and unusable pixels of a satellite image to NoData. It uses the quality layer "
            "that comes with the image: SCL of Sentinel-2 L2A or QA_PIXEL of Landsat Collection 2. The quality layer "
            "may have another pixel size, such as 20 m for an image of 10 m.\n\n"
            "Clouds are the SCL classes 8 and 9, or the QA_PIXEL bits 3 and 1 (rim of a cloud); shadows are class 3 or "
            "bit 4; thin clouds are class 10 or bit 2; snow is class 11 or bit 5. Pixels without data and defective "
            "pixels always go.\n\n"
            "Limits: both layers miss some thin clouds and shadows, and they sometimes take bright roofs or sand for "
            "clouds. Compare the result with the image.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Image")
        self.add_raster("QUALITY", "Quality layer")
        self.add_enum("KIND", "Type of quality layer", ["Sentinel-2 scene classification (SCL)",
                                                        "Landsat Collection 2 pixel quality (QA_PIXEL)"])
        self.add_enum("MASK", "Classes to remove", list(indices.CLOUD_KINDS), [0, 1, 2], multiple=True)
        self.add_raster_out("OUTPUT", "Image without clouds")

    def compute(self, parameters, context, feedback):
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        kinds = [list(indices.CLOUD_KINDS)[i] for i in self.parameterAsEnums(parameters, "MASK", context)]
        share, nodata = indices.mask_clouds(
            self.raster_path(parameters, "INPUT", context), self.raster_path(parameters, "QUALITY", context), out,
            self.parameterAsEnum(parameters, "KIND", context) == 1, kinds, feedback)
        feedback.pushInfo(f"Removed: {share:.1%} of the image. NoData value: {nodata:g}")
        return {"OUTPUT": out, "MASKED_PCT": 100 * float(share)}


class _Classes(ForestryAlgorithm):
    """Shared by both classifications: the choice of bands and the legend."""

    GROUP = "remote"

    def add_bands(self):
        self._add(QgsProcessingParameterBand("BANDS", base.tr("Bands to use"), None, "INPUT", True, True),
                  "Empty uses all bands except transparency.", True)

    def chosen_bands(self, parameters, context, raster):
        return self.parameterAsInts(parameters, "BANDS", context) or classify.usable_bands(raster)

    def legend(self, context, dest, labels):
        """labels maps every class value to its name."""
        # Steps of the golden ratio around the colour circle keep neighbouring classes apart, however many there are.
        colors = [QColor.fromHsvF((0.3 + 0.618034 * i) % 1, 0.65, 0.85).name() for i in range(len(labels))]
        self.style(context, dest, lambda layer: raster_classes(
            layer, [(value, color, label) for (value, label), color in zip(labels.items(), colors)]))


class Unsupervised(_Classes):
    NAME = "unsupervised"
    TITLE = "Land cover classes without training (k-means)"
    ICON = "/mIconColorSwatches.svg"
    TAGS = "classification,cluster,kmeans,land cover,unsupervised,klasifikasi,tutupan lahan,tidak terbimbing"
    HELP = ("Groups the pixels of an image into classes of similar colour. Use it for a first look at an area, or to "
            "find out which kinds of land cover can be told apart.\n\n"
            "Method: k-means with k-means++ starts on 50 000 random pixels; the bands are standardised, so that a "
            "bright band does not count more than the others. The same image always gives the same classes. Class 1 is "
            "the darkest.\n\n"
            "Limits: the classes have no meaning until you compare them with the image or the field. One land cover "
            "can fall into several classes (sunny and shady slopes), and one class can hold several land covers. "
            "Choose more classes than you need and merge them afterwards.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Image")
        self.add_number("CLASSES", "Number of classes", 6, 2, 50, integer=True)
        self.add_bands()
        self.add_raster_out("OUTPUT", "Land cover classes")

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        raster = Raster(path)
        bands = self.chosen_bands(parameters, context, raster)
        found = classify.unsupervised(path, out, self.parameterAsInt(parameters, "CLASSES", context), bands, feedback)
        feedback.pushInfo(f"Area and mean value of the bands {', '.join(map(str, bands))}")
        for i, (pixels, means) in enumerate(found):
            values = "  ".join(f"{m:.4g}" for m in means)
            feedback.pushInfo(f"Class {i + 1}: {pixels * raster.cell_ha:,.2f} ha   {values}")
        self.legend(context, out, {i + 1: f"Class {i + 1}" for i in range(len(found))})
        return {"OUTPUT": out}


class Supervised(_Classes):
    NAME = "supervised"
    TITLE = "Land cover classes from training areas"
    ICON = "/mActionSelectPolygon.svg"
    TAGS = ("classification,maximum likelihood,land cover,training,accuracy,confusion matrix,kappa,klasifikasi,tutupan "
            "lahan,terbimbing,akurasi")
    HELP = ("Classifies an image with polygons that you draw as examples of each land cover, and tests the result.\n\n"
            "Draw at least three polygons per class, spread over the image, each on one uniform kind of ground. Some "
            "of the polygons are kept out of the training and used for the test: whole polygons, because pixels next "
            "to each other are alike and would make the test look too good.\n\n"
            "Method: Gaussian maximum likelihood with equal chances for all classes. A class with fewer than 10 "
            "training pixels per band is assigned by the smallest (Mahalanobis) distance instead. The report has the "
            "confusion matrix, the overall, user's and producer's accuracy and kappa (Congalton 1991).\n\n"
            "Limits: every pixel gets a class, also land covers without training polygons. The accuracy is only valid "
            "for places like your polygons; for a whole map, check randomly placed points (Olofsson 2014).")

    def initAlgorithm(self, config=None):  # noqa: N802
        self.add_raster("INPUT", "Image")
        self.add_source("TRAINING", "Training polygons", POLYGON)
        self.add_field("FIELD", "Field with the class", "TRAINING",
                       help="Whole numbers from 1 to 255 are used as class values. Names are numbered from A to Z.")
        self.add_number("SHARE", "Polygons kept for the test (%)", 30, 0, 80, integer=True,
                        help="Of every class, at least one. 0 uses all polygons for the training and tests nothing.")
        self.add_bands()
        self.add_raster_out("OUTPUT", "Land cover classes")
        self.add_file_out("REPORT", "Report", "HTML (*.html)", optional=True)

    def compute(self, parameters, context, feedback):
        path = self.raster_path(parameters, "INPUT", context)
        out = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        raster, field = Raster(path), self.parameterAsString(parameters, "FIELD", context)
        areas = [(text(f[field]), f.geometry()) for f in features(
            self.source(parameters, "TRAINING", context), QgsCoordinateReferenceSystem.fromWkt(raster.wkt), context,
            [field]) if f.hasGeometry()]
        areas = [(name, shape) for name, shape in areas if name]
        names = sorted({name for name, _ in areas})
        if len(names) > 255:
            raise ValueError(f"The field '{field}' has {len(names)} different values. A class raster holds up to 255.")
        numbered = all(name.isdecimal() and 0 < int(name) < 256 for name in names)
        codes = {name: int(name) if numbered else i + 1 for i, name in enumerate(names)}
        result = classify.supervised(path, out, [bytes(shape.asWkb()) for _, shape in areas],
                                     [codes[name] for name, _ in areas],
                                     self.parameterAsInt(parameters, "SHARE", context) / 100,
                                     self.chosen_bands(parameters, context, raster), feedback)

        name_of = {code: name for name, code in codes.items()}
        labels = [name_of[code] for code in result["classes"]]
        if result["empty"]:
            feedback.pushWarning(f"{result['empty']} training polygons lie outside the image or on empty pixels.")
        if result["few"]:
            feedback.pushWarning("Few training pixels, so the smallest distance decides: "
                                 + ", ".join(name_of[code] for code in result["few"]))
        single_ones = [label for label, tested in zip(labels, result["test"]) if not tested]
        if single_ones and any(result["test"]):
            feedback.pushWarning("Not tested, because there is only one polygon: " + ", ".join(single_ones))

        score = classify.accuracy(result["matrix"])
        report = Report("Land cover classification", Path(path).name)
        report.facts([("Classes", len(labels)), ("Training polygons", sum(result["train"])),
                      ("Test polygons", sum(result["test"]))])
        report.heading("Classes")
        report.table(["Value", "Class", "Area (ha)", "Training polygons", "Test polygons"], [
            [code, label, pixels * raster.cell_ha, a, b] for code, label, pixels, a, b in zip(
                result["classes"], labels, result["counts"], result["train"], result["test"])])
        results = {"OUTPUT": out}
        if any(result["test"]):
            results.update(OVERALL=score["overall"], KAPPA=number(score["kappa"]))
            feedback.pushInfo(f"Overall accuracy: {score['overall']:.1%}   kappa: {score['kappa']:.2f}")
            report.heading("Accuracy at the test polygons")
            report.facts([("Overall accuracy (%)", 100 * score["overall"]), ("Kappa", score["kappa"])])
            report.table(["Class", "User's accuracy (%)", "Producer's accuracy (%)"], [
                [label, 100 * float(user), 100 * float(producer)]
                for label, user, producer in zip(labels, score["user"], score["producer"])], 1)
            report.heading("Confusion matrix (pixels)")
            report.table(["Map / truth", *labels], [
                [label, *map(int, row)] for label, row in zip(labels, result["matrix"])])
        report.text("The test uses whole polygons that were kept out of the training. It shows how well the classes "
                    "can be told apart at places like your polygons. The accuracy of the whole map needs randomly "
                    "placed checks (Olofsson et al. 2014, Remote Sensing of Environment 148).", note=True)
        report_path = self.parameterAsFileOutput(parameters, "REPORT", context)
        if report_path:
            report.save(report_path, "Forestry Toolkit for QGIS")
            results["REPORT"] = report_path
        self.legend(context, out, dict(zip(result["classes"], labels)))
        return results


class StacSearch(ForestryAlgorithm):
    NAME = "stacsearch"
    TITLE = "Search satellite images (STAC)"
    GROUP = "remote"
    ICON = "/mIconStac.svg"
    TAGS = "stac,sentinel,landsat,dem,worldcover,download,cog,earth search,planetary computer,citra satelit,cari citra"
    NETWORK = "Element 84 (Earth Search) or Microsoft (Planetary Computer)"
    LOCKED = ("URL",)
    HELP = ("Searches a public catalogue for satellite images, elevation or land cover of an area. The result is the "
            "outline of every image with its date, cloud cover and links to its files. Nothing is downloaded: QGIS "
            "reads only the part of a file that it needs.\n\n"
            "Needs internet. The search area, the dates and the cloud limit go to the service you choose: Earth Search "
            "of Element 84 or the Planetary Computer of Microsoft. Neither needs an account.\n\n"
            "The field 'assets' has all links as JSON. The expression from_json(\"assets\")['red'] gives the link of "
            "one band: paste it as source in Layer > Add Layer > Add Raster Layer. Save the result as GeoPackage, "
            "because a Shapefile cuts the links.\n\n"
            "Earth Search has removed the offset of 1000 from new Sentinel-2 images, the Planetary Computer has not. "
            "'Spectral indices' detects this. Links that start with /vsis3/ need an Amazon account or extra GDAL "
            "settings: use the Planetary Computer for such images.\n\n"
            "Show the text in the field 'credit' wherever you use an image.")

    def initAlgorithm(self, config=None):  # noqa: N802
        self._add(QgsProcessingParameterExtent("EXTENT", base.tr("Search area")), "", False)
        self.add_enum("COLLECTION", "Images", list(stac.COLLECTIONS))
        self.add_enum("SERVICE", "Service", list(stac.SERVICES))
        kind = Qgis.ProcessingDateTimeParameterDataType.Date
        self._add(QgsProcessingParameterDateTime("START", base.tr("First day (UTC)"), kind, None, True), "", False)
        self._add(QgsProcessingParameterDateTime("END", base.tr("Last day (UTC)"), kind, None, True), "", False)
        self.add_number("CLOUD", "Highest cloud cover (%)", 30.0, 0, 100, help="For Sentinel-2 and Landsat.")
        self.add_number("LIMIT", "Largest number of images", 100, 1, 5000, integer=True)
        self.add_text("URL", "Address of another STAC service", optional=True, advanced=True,
                      help="Used instead of the service above, for example https://earth-search.aws.element84.com/v1. "
                           "That service then receives your search.")
        self.add_text("COLLECTION_ID", "Id of another collection", optional=True, advanced=True,
                      help="Used instead of the images chosen above.")
        self.add_sink("OUTPUT", "Satellite images", POLYGON)

    def compute(self, parameters, context, feedback):
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        extent = self.parameterAsExtent(parameters, "EXTENT", context, wgs84)
        if extent.isEmpty():
            raise ValueError("Choose the area to search in.")
        box = (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        service = (self.parameterAsString(parameters, "URL", context).strip().rstrip("/")
                   or list(stac.SERVICES.values())[self.parameterAsEnum(parameters, "SERVICE", context)])
        collection = list(stac.COLLECTIONS.values())[self.parameterAsEnum(parameters, "COLLECTION", context)]
        other = self.parameterAsString(parameters, "COLLECTION_ID", context).strip()
        if other:
            about = net.get_json(f"{service}/collections/{quote(other, safe='')}", feedback=feedback)
            collection = stac.Collection(other, True, False, *stac.licence_of(about))
        elif service == stac.EARTH_SEARCH and collection.id == "esa-worldcover":
            raise ValueError("Earth Search does not have ESA WorldCover. Choose the Planetary Computer.")

        def day(name):
            value = self.parameterAsDateTime(parameters, name, context)
            return value.date().toPyDate() if collection.dated and value.isValid() else None

        cloud = self.parameterAsDouble(parameters, "CLOUD", context)
        limit = self.parameterAsInt(parameters, "LIMIT", context)
        body = stac.search_body(collection.id, box, day("START"), day("END"), cloud if collection.clouds else None,
                                min(limit, 100))
        page, found = (service + "/search", body), []
        while page and len(found) < limit:
            step(feedback, len(found), limit)
            address, body = page
            answer = net.get_json(address, feedback=feedback) if body is None else net.post_json(
                address, body, feedback=feedback)
            items = stac.read_items(answer)
            found += [item for item in items if item.cloud is None or item.cloud <= cloud]
            page = stac.next_page(answer, body) if items else None

        sink, dest = self.sink(parameters, "OUTPUT", context, [
            ("item_id", str), ("date", str), ("cloud_pct", float), ("platform", str), ("collection", str),
            ("assets", str), ("licence", str), ("credit", str)], Qgis.WkbType.MultiPolygon, wgs84)
        for item in found[:limit]:
            outline = QgsGeometry()
            outline.fromWkb(item.wkb)
            outline.convertToMultiType()
            add_feature(sink, outline, [item.id, item.utc[:10], item.cloud, item.platform, collection.id,
                                        json.dumps(item.assets), collection.licence,
                                        collection.credit.replace("{year}", item.utc[:4])])
        count = min(len(found), limit)
        feedback.pushInfo(f"Images found: {count}")
        feedback.pushInfo(f"Licence: {collection.licence}")
        if not count:
            feedback.pushWarning("No images found. Choose a larger area, a longer period or more cloud cover.")
        if page or len(found) > limit:
            feedback.pushWarning(f"The search stopped at {limit} images, there are more. Shorten the period or raise "
                                 "the limit.")
        if any(path.startswith("/vsis3/") for item in found[:limit] for path in item.assets.values()):
            feedback.pushWarning("Links that start with /vsis3/ need an Amazon account or extra GDAL settings. The "
                                 "Planetary Computer offers the same collections without an account.")
        self.style(context, dest, lambda layer: single(layer, "#1565c0"))
        return {"OUTPUT": dest, "COUNT": count}


def _index_style(layer):
    """Brown to green for the first index, between its 2nd and 98th percentile."""
    low, high = layer.dataProvider().cumulativeCut(1, 0.02, 0.98)
    ramp(layer, [(round(low + (high - low) * i / 4, 3), color) for i, color in enumerate(
        ("#a6611a", "#dfc27d", "#ffffbf", "#a6d96a", "#1a9641"))])


ALGORITHMS = [SpectralIndex, BurnSeverity, CloudMask, Unsupervised, Supervised, StacSearch]
