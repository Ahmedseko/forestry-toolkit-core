"""
Shared base of every Forestry Toolkit algorithm.

An algorithm declares its texts as class attributes, its parameters in initAlgorithm() through the short helpers
below, and its work in compute(). The base takes care of translation, cancellation, readable errors and layer styling.
"""
from datetime import datetime

from qgis.core import (NULL, Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsDistanceArea, QgsFeature, QgsFeatureRequest, QgsFeatureSink, QgsField, QgsFields,
                       QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingLayerPostProcessorInterface,
                       QgsProcessingParameterBand, QgsProcessingParameterBoolean, QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterField, QgsProcessingParameterFile,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterNumber,
                       QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
                       QgsProcessingParameterString)
from qgis.PyQt.QtCore import QMetaType

from ..core.common import Cancelled
from ..core.coords import utm_epsg
from ..i18n import tr

POINT = Qgis.ProcessingSourceType.VectorPoint
LINE = Qgis.ProcessingSourceType.VectorLine
POLYGON = Qgis.ProcessingSourceType.VectorPolygon
ANY_GEOMETRY = Qgis.ProcessingSourceType.VectorAnyGeometry
TABLE = Qgis.ProcessingSourceType.Vector  # any vector layer, including tables without geometry

GROUPS = {
    "inventory": "Forestry Inventory",
    "trees": "Tree and Plantation",
    "monitoring": "Forest Monitoring",
    "remote": "Remote Sensing",
    "fire": "Fire Monitoring",
    "terrain": "Terrain and Hydrology",
    "drone": "Drone Mapping",
    "roads": "Road and Infrastructure",
    "biomass": "Biomass and Carbon",
    "field": "Field Data",
    "quality": "Spatial Quality Control",
    "automation": "Workflow Automation",
}

_TYPES = {int: QMetaType.Type.LongLong, float: QMetaType.Type.Double, str: QMetaType.Type.QString,
          bool: QMetaType.Type.Bool, datetime: QMetaType.Type.QDateTime}


class _Styler(QgsProcessingLayerPostProcessorInterface):
    """Runs a styling function on the main thread once QGIS loads the output layer."""

    alive = {}  # QGIS keeps no reference to a Python post-processor, so we must

    def __init__(self, key, func):
        super().__init__()
        self._key, self._func = key, func
        _Styler.alive[key] = self

    def postProcessLayer(self, layer, context, feedback):  # noqa: N802
        try:
            if layer is not None and layer.isValid():
                self._func(layer)
                layer.triggerRepaint()
        except Exception as e:  # noqa: BLE001 - a failed style must never lose the result layer
            feedback.pushWarning(f"Could not style '{layer.name()}': {e}")
        finally:
            _Styler.alive.pop(self._key, None)


class ForestryAlgorithm(QgsProcessingAlgorithm):
    NAME = ""   # fixed id, lowercase letters and digits only; never change it once released
    TITLE = ""  # English, translated through i18n
    GROUP = ""  # key of GROUPS
    HELP = ""   # what it does, the method and its limits
    TAGS = ""   # extra search words, comma separated
    ICON = ""   # QGIS theme icon, for example "/mActionCapturePoint.svg"

    # ---- identity
    def createInstance(self):  # noqa: N802
        return type(self)()

    def name(self):
        return self.NAME

    def displayName(self):  # noqa: N802
        return tr(self.TITLE)

    def group(self):
        return tr(GROUPS[self.GROUP])

    def groupId(self):  # noqa: N802
        return self.GROUP

    def shortHelpString(self):  # noqa: N802
        return tr(self.HELP)

    def tags(self):
        return [t.strip() for t in self.TAGS.split(",") if t.strip()]

    def icon(self):
        return QgsApplication.getThemeIcon(self.ICON) if self.ICON else super().icon()

    def helpUrl(self):  # noqa: N802
        return "https://github.com/Ahmedseko/forestry-toolkit-core/blob/develop/docs/USER_GUIDE.md#" + self.NAME

    # ---- execution
    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        try:
            return self.compute(parameters, context, feedback)
        except Cancelled:
            return {}
        except (ValueError, OSError) as e:
            raise QgsProcessingException(tr(str(e))) from e

    def compute(self, parameters, context, feedback):
        raise NotImplementedError

    # ---- parameters. label and help are English source texts.
    def _add(self, parameter, help, advanced, optional=False):  # noqa: A002
        if help:
            parameter.setHelp(tr(help))
        flags = parameter.flags()
        if advanced:
            flags |= Qgis.ProcessingParameterFlag.Advanced
        if optional:
            flags |= Qgis.ProcessingParameterFlag.Optional
        parameter.setFlags(flags)
        self.addParameter(parameter)

    def add_source(self, name, label, types, optional=False, help="", advanced=False):  # noqa: A002
        types = types if isinstance(types, (list, tuple)) else [types]
        self._add(QgsProcessingParameterFeatureSource(name, tr(label), list(types), optional=optional), help, advanced)

    def add_field(self, name, label, parent, default=None, optional=False, numeric=False, multiple=False,
                  help="", advanced=False):  # noqa: A002
        kind = Qgis.ProcessingFieldParameterDataType
        self._add(QgsProcessingParameterField(name, tr(label), default, parent, kind.Numeric if numeric else kind.Any,
                                              multiple, optional), help, advanced)

    def add_number(self, name, label, default, low=None, high=None, integer=False, optional=False, help="",  # noqa: A002
                   advanced=False):
        kind = Qgis.ProcessingNumberParameterType
        parameter = QgsProcessingParameterNumber(name, tr(label), kind.Integer if integer else kind.Double, default,
                                                 optional)
        if low is not None:
            parameter.setMinimum(low)
        if high is not None:
            parameter.setMaximum(high)
        if not integer and default is not None:  # Keep six decimals for coefficients without a default.
            parameter.setMetadata({"widget_wrapper": {"decimals": 2 if abs(default) >= 10 else 3}})
        self._add(parameter, help, advanced)

    def add_bool(self, name, label, default=False, help="", advanced=False):  # noqa: A002
        self._add(QgsProcessingParameterBoolean(name, tr(label), default), help, advanced)

    def add_enum(self, name, label, options, default=0, optional=False, multiple=False, help="",  # noqa: A002
                 advanced=False):
        self._add(QgsProcessingParameterEnum(name, tr(label), [tr(o) for o in options], multiple, default, optional),
                  help, advanced)

    def add_text(self, name, label, default="", optional=False, multiline=False, help="", advanced=False):  # noqa: A002
        self._add(QgsProcessingParameterString(name, tr(label), default, multiline, optional), help, advanced)

    def add_raster(self, name, label, optional=False, help="", advanced=False):  # noqa: A002
        self._add(QgsProcessingParameterRasterLayer(name, tr(label), optional=optional), help, advanced)

    def add_band(self, name, label, parent, default=1, optional=False, help="", advanced=False):  # noqa: A002
        self._add(QgsProcessingParameterBand(name, tr(label), default, parent, optional), help, advanced)

    def add_file(self, name, label, folder=False, extension="", file_filter="", optional=False, help="",  # noqa: A002
                 advanced=False):
        kind = Qgis.ProcessingFileParameterBehavior
        self._add(QgsProcessingParameterFile(name, tr(label), kind.Folder if folder else kind.File, extension, None,
                                             optional, file_filter), help, advanced)

    def add_sink(self, name, label, types=Qgis.ProcessingSourceType.VectorAnyGeometry, optional=False,
                 default_on=True):
        self.addParameter(QgsProcessingParameterFeatureSink(name, tr(label), types, None, optional, default_on))

    def add_raster_out(self, name, label, optional=False, default_on=True):
        self.addParameter(QgsProcessingParameterRasterDestination(name, tr(label), None, optional, default_on))

    def add_file_out(self, name, label, file_filter, optional=False, default_on=True):
        self.addParameter(QgsProcessingParameterFileDestination(name, tr(label), file_filter, None, optional,
                                                                default_on))

    # ---- values
    def source(self, parameters, name, context, optional=False):
        source = self.parameterAsSource(parameters, name, context)
        if source is None and not optional:
            raise QgsProcessingException(self.invalidSourceError(parameters, name))
        return source

    def optional_number(self, parameters, name, context):
        """float, or None when the user left the field empty (parameterAsDouble would silently give 0)."""
        given = parameters.get(name)
        return None if given is None or given == NULL or given == "" else self.parameterAsDouble(parameters, name, context)

    def raster_path(self, parameters, name, context, optional=False):
        """File path (or GDAL connection string) of a raster input."""
        layer = self.parameterAsRasterLayer(parameters, name, context)
        if layer is None:
            if optional:
                return None
            raise QgsProcessingException(self.invalidRasterError(parameters, name))
        if layer.providerType() != "gdal":
            raise ValueError(f"'{layer.name()}' is a {layer.providerType()} layer. This tool needs a raster file, "
                             "for example a GeoTIFF: export the layer to GeoTIFF first.")
        return layer.source()

    def sink(self, parameters, name, context, fields, wkb_type, crs):
        """(sink, layer id). fields is a list of (name, python type) pairs or a QgsFields."""
        if not isinstance(fields, QgsFields):
            fields = make_fields(fields)
        sink, dest = self.parameterAsSink(parameters, name, context, fields, wkb_type, crs)
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, name))
        return sink, dest

    def style(self, context, dest, func):
        """Run func(layer) when QGIS loads this output. Does nothing when the output is not loaded."""
        if dest and context.willLoadLayerOnCompletion(dest):
            context.layerToLoadOnCompletionDetails(dest).setPostProcessor(_Styler(dest, func))


def make_fields(pairs):
    fields = QgsFields()
    for name, kind in pairs:
        fields.append(QgsField(name, _TYPES[kind]))
    return fields


def add_feature(sink, geometry, attributes):
    """Write one feature; None geometry gives a table row. Fails loudly instead of dropping the feature."""
    feature = QgsFeature()
    if geometry is not None:
        feature.setGeometry(geometry)
    # numpy scalars are not accepted by QVariant, .item() turns them into plain Python numbers
    feature.setAttributes([a.item() if hasattr(a, "item") else a for a in attributes])
    if not sink.addFeature(feature, QgsFeatureSink.Flag.FastInsert):
        raise QgsProcessingException(f"Could not write a feature: {sink.lastError()}")


def is_metric(crs):
    """True when one map unit is one metre on the ground. Web Mercator is not: at 45° it doubles every area."""
    return (crs.isValid() and not crs.isGeographic() and crs.mapUnits() == Qgis.DistanceUnit.Meters
            and crs.projectionAcronym() not in ("merc", "webmerc"))


def metric_crs(crs, extent, context):
    """crs itself when it measures in true metres, otherwise the UTM zone at the centre of extent."""
    if not crs.isValid():
        raise ValueError("The layer has no coordinate reference system. Set it first (right-click the layer > "
                         "Layer CRS), otherwise distances and areas would be wrong.")
    if is_metric(crs):
        return crs
    if extent.isNull():
        raise ValueError("The layer is empty.")
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    centre = QgsCoordinateTransform(crs, wgs84, context.transformContext()).transform(extent.center())
    return QgsCoordinateReferenceSystem(f"EPSG:{utm_epsg(centre.x(), centre.y())}")


def features(source, crs, context, attributes=None):
    """Features of a source reprojected to crs. attributes limits the fields that are read."""
    request = QgsFeatureRequest().setDestinationCrs(crs, context.transformContext())
    if attributes is not None:
        request.setSubsetOfAttributes(attributes, source.fields())
    return source.getFeatures(request)


def measurer(crs, context):
    """QgsDistanceArea on the ellipsoid, so areas are right in any CRS. Results are in metres and square metres."""
    tool = QgsDistanceArea()
    tool.setSourceCrs(crs, context.transformContext())
    tool.setEllipsoid(crs.ellipsoidAcronym() or "EPSG:7030")
    return tool


def number(value):
    """float of a field value, or None when it is empty or not a number. Accepts a decimal comma."""
    if value is None or value == NULL:
        return None
    if isinstance(value, str):
        value = value.strip().replace(",", ".") if value.count(",") == 1 and "." not in value else value.strip()
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def text(value):
    """str of a field value, '' for NULL."""
    return "" if value is None or value == NULL else str(value).strip()
