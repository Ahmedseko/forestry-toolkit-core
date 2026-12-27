"""Helpers of the tools that read tables of trees, logs and plots."""
import math

from qgis.core import Qgis, QgsFields, QgsGeometry, QgsPoint, QgsPointXY, QgsRectangle, QgsSpatialIndex

from ..core.common import step
from .base import add_feature, features, make_fields, measurer, number, text

NO_POLYGONS = "The area layer has no polygons, or they are invalid. Then run 'Fix geometries' on it first."


def column(algorithm, parameters, name, source, context):
    """
    Index of a chosen field, or None. The defaults are the field names this plugin writes: they save clicks in a chain
    of tools, and are ignored when the layer lacks them or the user has emptied the box.
    """
    emptied = name in parameters and not text(parameters[name])
    field = "" if emptied else algorithm.parameterAsString(parameters, name, context)
    index = source.fields().lookupField(field) if field else -1
    definition = algorithm.parameterDefinition(name)
    if index < 0 and (text(parameters.get(name)) or not definition.flags() & Qgis.ProcessingParameterFlag.Optional):
        raise ValueError(f"{definition.description()}: "
                         f"{f'the layer has no field {field!r}' if field else 'choose a field'}. Its fields are: "
                         f"{', '.join(f.name() for f in source.fields())}.")
    return index if index >= 0 else None


def cell(row, index):
    """Value of a column, None when no column was chosen."""
    return None if index is None else row[index]


def positive(value):
    """A size: a number above 0, or None."""
    value = number(value)
    return value if value is not None and value > 0 else None


def rounded(value, digits):
    """round() that keeps an unknown value (None or nan) unknown."""
    value = number(value)
    return None if value is None else round(value, digits)


def label(value):
    """Text of a name or number that identifies something: 12.0 from a spreadsheet and '12' are the same plot."""
    return str(int(value)) if isinstance(value, float) and value.is_integer() else text(value)


def walk(source, context, feedback, crs=None):
    """Features of a source with progress and Cancel, as they are or reprojected to crs."""
    for i, f in enumerate(features(source, crs or source.sourceCrs(), context)):
        if i % 500 == 0:
            step(feedback, i, source.featureCount())
        yield f


def shape(feature):
    return feature.geometry() if feature.hasGeometry() else None


def point_of(feature):
    """(x, y) of the feature, (None, None) without a geometry."""
    if not feature.hasGeometry():
        return None, None
    point = feature.geometry().centroid().asPoint()
    return point.x(), point.y()


def extended(source, pairs):
    """(fields, kept): the source's fields plus new (name, type) pairs; an old field with a new name is replaced."""
    new = make_fields(pairs)
    kept = [i for i, field in enumerate(source.fields()) if new.lookupField(field.name()) < 0]
    fields = QgsFields()
    for field in [source.fields()[i] for i in kept] + list(new):
        fields.append(field)
    return fields, kept


def add_columns(algorithm, parameters, context, feedback, source, pairs, calculate):
    """Write OUTPUT as a copy of source with new fields, whose values calculate(cells) returns. Gives the layer id."""
    fields, kept = extended(source, pairs)
    sink, dest = algorithm.sink(parameters, "OUTPUT", context, fields, source.wkbType(), source.sourceCrs())
    for f in walk(source, context, feedback):
        cells = f.attributes()
        add_feature(sink, shape(f), [cells[i] for i in kept] + calculate(cells))
    return dest


def check_plot_names(spots, square, crs, context):
    """
    spots: {plot name: [(x, y) of its trees]}, square: {plot name: area in m²}. A plot number that was used twice, for
    example in two blocks, would merge two plots into one without any other sign than trees that stand far apart.
    """
    measure = measurer(crs, context)
    for name, points in spots.items():
        x, y = zip(*points)
        across = measure.measureLine(QgsPointXY(min(x), min(y)), QgsPointXY(max(x), max(y)))
        if across > 10 * math.sqrt(square[name]):  # even a long strip plot is shorter
            raise ValueError(f"The trees of plot {name} stand up to {across:.0f} m apart. That is too far for a plot "
                             f"of {square[name]:g} m². Give every plot its own name, for example block and number.")


def prepared(geometry):
    """Fast geometry engine. It only borrows the geometry: keep that alive as long as the engine."""
    engine = QgsGeometry.createGeometryEngine(geometry.constGet())
    engine.prepareGeometry()
    return engine


class Areas:
    """Tells which polygon a point lies in."""

    def __init__(self, polygons):
        self.polygons, self._engines, self._index = polygons, [prepared(p) for p in polygons], QgsSpatialIndex()
        for i, polygon in enumerate(polygons):
            self._index.addFeature(i, polygon.boundingBox())

    def find(self, x, y):
        """Index of the first polygon that contains the position, or None."""
        point = QgsPoint(x, y)
        near = sorted(self._index.intersects(QgsRectangle(x, y, x, y)))
        return next((i for i in near if self._engines[i].intersects(point)), None)
