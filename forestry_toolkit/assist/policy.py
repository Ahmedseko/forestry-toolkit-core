"""
What an AI client may do. Every rule is an allow list: whatever is not known to be safe is refused.

Must be used on the main thread, because it reads the open project.
"""
import json
import os
import re
from pathlib import Path

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsExpression,
                       QgsFeatureRequest, QgsMapLayer, QgsProject, QgsSettings, QgsVectorLayer)

from ..paths import user_dir

PREFIX = "forestry_toolkit/assist/"

# Tiers of a tool, from harmless to destructive, with the choices a user has. The first choice is the default.
TIERS = {
    "info": ("allow", "ask", "deny"),   # names and structure of layers and tools
    "view": ("ask", "deny"),            # map extent, visibility, selection
    "data": ("ask", "deny"),            # contents, coordinates, statistics and pictures
    "write": ("ask", "deny"),           # new layers and files, styles
    "network": ("ask", "deny"),         # sends something to a web service
    "edit": ("ask", "deny"),            # changes existing features, saves the project
    "delete": ("deny", "ask"),
}
READ_ONLY_BLOCKS = ("view", "write", "network", "edit", "delete")

INPUT_TYPES = (".asc", ".csv", ".dbf", ".geojson", ".gpkg", ".gpx", ".img", ".jp2", ".jpeg", ".jpg", ".json", ".kml",
               ".png", ".shp", ".tif", ".tiff", ".xlsx")  # no .vrt or project files: they can point to other files
OUTPUT_TYPES = (".csv", ".geojson", ".gpkg", ".gpx", ".html", ".jpg", ".kml", ".kmz", ".pdf", ".png", ".shp", ".tif",
                ".vrt", ".xlsx")

_ALGORITHMS = json.loads(Path(__file__).with_name("algorithms.json").read_text(encoding="utf-8"))

# Parameter types whose value can be checked. An algorithm with any other type cannot be run by an AI client.
PLAIN = {"boolean", "distance", "area", "duration", "enum", "number", "scale", "band", "string", "field", "matrix",
         "interpolationpixelsize", "heatmappixelsize", "extent", "point", "coordinateoperation", "geometry", "datetime"}
LAYERS = {"source", "vector", "raster", "layer", "multilayer"}
FILES = {"file"}
OUTPUTS = {"sink", "vectorDestination", "rasterDestination", "fileDestination"}
KNOWN = PLAIN | LAYERS | FILES | OUTPUTS | {"crs", "expression"}

# Only known built-ins. Future QGIS functions and third-party extensions require separate review.
_FUNCTIONS = {"abs", "round", "sqrt", "pi", "floor", "ceil", "sin", "cos", "tan", "ln", "log10", "exp",
              "upper", "lower", "trim", "length", "substr", "concat", "replace", "coalesce", "if", "nullif",
              "to_int", "to_real", "to_string", "area", "perimeter", "x", "y", "centroid", "distance",
              "$area", "$geometry", "$length", "$perimeter", "$x", "$y", "$id", "sum", "mean", "minimum",
              "maximum", "count", "var"}
_VARIABLES = {"feature", "geometry", "id", "value", "element", "index", "counter", "row_number", "layer_name",
              "layer_id", "parent"}


class Refused(ValueError):
    """The policy does not allow this. The message tells the AI client and the user why."""


class Declined(Refused):
    """The user, or what they allow, said no; as opposed to something that went wrong."""


def setting(name, default):
    return QgsSettings().value(PREFIX + name, default, type=type(default))


def set_setting(name, value):
    if value is None:
        QgsSettings().remove(PREFIX + name)
    else:
        QgsSettings().setValue(PREFIX + name, value)


def mode(tier, read_only=None):
    """
    'allow', 'ask' or 'deny' for a tier. A value that is not a valid choice falls back to the default. read_only:
    whether the client only reads; by default the setting of the MCP clients.
    """
    if tier in READ_ONLY_BLOCKS and (setting("read_only", True) if read_only is None else read_only):
        return "deny"
    choice = setting(f"tier_{tier}", TIERS[tier][0])
    return choice if choice in TIERS[tier] else TIERS[tier][0]


# ---- files

def output_dir():
    path = Path(setting("output_dir", "") or user_dir() / "output")
    path.mkdir(parents=True, exist_ok=True)
    return Path(os.path.realpath(path))


def allowed_dirs():
    """Folders an AI client may read: the output folder, the folder of the project and those the user added."""
    given = [output_dir(), QgsProject.instance().homePath()] + setting("folders", "").split("|")
    return [Path(os.path.realpath(p)) for p in given if p and Path(p).is_dir()]


def _inside(path, folder):
    path, folder = os.path.normcase(str(path)), os.path.normcase(str(folder))
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # another drive
        return False


def _check_text(path):
    text = os.path.expanduser(str(path))
    # Two slashes are a network share or a device path; a colon after the drive letter is an NTFS stream or a URL.
    if (not text or "\0" in text or text.replace("\\", "/").lower().startswith(("//", "/vsi")) or ":" in text[2:]
            or (text[1:2] == ":" and not text[0].isalpha())):
        raise Refused(f"'{text}' is not a plain file path.")
    return text


def readable(path, folder=False):
    """Canonical path of an existing file or folder inside the allowed folders. Links are followed before the check."""
    text = _check_text(path)
    if not os.path.isabs(text):  # a name inside one of the readable folders, so that no full path has to be sent
        text = next((str(root / text) for root in allowed_dirs() if (root / text).exists()), text)
    real = Path(os.path.realpath(text))
    if not any(_inside(real, root) for root in allowed_dirs()):
        raise Refused(f"'{path}' is outside the folders that AI clients may read. Move the file into the project folder "
                      "or add its folder in the MCP settings.")
    if not (real.is_dir() if folder else real.is_file()):
        raise Refused(f"'{path}' does not exist.")
    return real


def data_file(path):
    real = readable(path)
    if real.suffix.lower() not in INPUT_TYPES:
        raise Refused(f"AI clients may open these file types: {', '.join(INPUT_TYPES)}.")
    return real


def writable(name, types=OUTPUT_TYPES, *, preview=False):
    """Path for a new file in the output folder. Never an existing file, so nothing can be overwritten."""
    text = _check_text(name)
    root = output_dir()
    real = Path(os.path.realpath(root / text))
    if not _inside(real, root):
        raise Refused(f"New files must be in the output folder. Give only a file name, not '{name}'.")
    if any(not re.fullmatch(r"[\w][\w .()-]*", part) or part.endswith((".", " "))
           or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])", part.split(".")[0].rstrip())
           for part in real.relative_to(root).parts):
        raise Refused(f"'{real.name}' is not a valid file name. Use letters, digits, spaces, dots, - and _.")
    if real.suffix.lower() not in types:
        raise Refused(f"The file type must be one of: {', '.join(types)}.")
    if real.exists():
        raise Refused(f"'{real.name}' already exists in the output folder. Choose another name.")
    if not preview:
        real.parent.mkdir(parents=True, exist_ok=True)
    return real


# ---- expressions

def expression(text):
    """A QgsExpression that can only read the project. Raises Refused for anything that reaches further."""
    parsed = QgsExpression(str(text))
    if parsed.hasParserError():
        raise Refused(f"The expression is not valid: {parsed.parserErrorString()}")
    known = {f.name(): f for f in QgsExpression.Functions()}
    for name in parsed.referencedFunctions():
        function = known.get(name)
        # Functions written in Python can do anything; built-in ones are plain C++ objects of qgis._core.
        if (function is None or name not in _FUNCTIONS
                or type(function).__module__ != "qgis._core"):
            raise Refused(f"The function '{name}' is not available to AI clients.")
    unknown = parsed.referencedVariables() - _VARIABLES  # contains "" when a name is built at run time
    if unknown:
        raise Refused(f"The variable '@{sorted(unknown)[0]}' is not available to AI clients.")
    return parsed


def plain_filter(text):
    """A filter that means the same in QGIS and in SQL: fields, values and operators only, no functions."""
    parsed = expression(text)
    if parsed.referencedFunctions() or parsed.referencedVariables():
        raise Refused("A layer filter may only use fields, values and operators, for example \"dbh\" > 30.")
    return str(text)


# ---- Processing algorithms

def algorithm_problem(algorithm):
    """Why an AI client may not run this algorithm, or '' when it may."""
    provider, _, name = algorithm.id().partition(":")
    if name not in _ALGORITHMS.get(provider, ()):
        return ("It is not on the list of algorithms that were reviewed for AI clients. A person can run it from the "
                "Processing Toolbox.")
    unknown = sorted({p.type() for p in algorithm.parameterDefinitions()} - KNOWN)
    if unknown:
        return f"Its parameters cannot be checked ({', '.join(unknown)})."
    if not algorithm.destinationParameterDefinitions():
        return "It has no output, so it would change its input."
    return ""


def algorithm_tier(algorithm):
    return "network" if getattr(algorithm, "NETWORK", "") else "write"


def _layer(value):
    """A project layer given by id or unique name, or a data file inside the allowed folders."""
    layer = find_layer(value, missing_ok=True)
    return layer if layer is not None else str(data_file(value))


def find_layer(value, missing_ok=False):
    project = QgsProject.instance()
    layer = project.mapLayer(str(value))
    if layer is not None:
        return layer
    named = project.mapLayersByName(str(value))
    if len(named) == 1:
        return named[0]
    if len(named) > 1:
        raise Refused(f"{len(named)} layers are called '{value}'. Use the layer id from list_layers.")
    if missing_ok:
        return None
    raise Refused(f"There is no layer '{value}' in the project. See list_layers.")


_NUMBER = r"-?\d+(\.\d+)?([eE][-+]?\d+)?"


def _value(parameter, value, provider):
    kind = parameter.type()
    if kind in LAYERS:
        if kind == "multilayer":
            return [_layer(v) for v in (value if isinstance(value, list) else [value])]
        return _layer(value)
    if kind in FILES:
        folder = parameter.behavior() == Qgis.ProcessingFileParameterBehavior.Folder
        return str(readable(value, True) if folder else data_file(value))
    if kind == "crs":
        crs = QgsCoordinateReferenceSystem(str(value))
        if not crs.isValid() or not crs.authid():
            raise Refused(f"'{value}' is not a known coordinate system. Use a code such as EPSG:32750.")
        return crs.authid()
    if kind == "expression":
        expression(value)
        return str(value)
    if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value)):
        raise Refused(f"{parameter.name()}: give a plain value, not an object.")
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, str) and item.lstrip().lower().startswith(("expression:", "field:")):
            raise Refused("Dynamic Processing parameters are not supported.")
        if kind == "coordinateoperation" and item:
            raise Refused("Only the default coordinate operation is supported.")
    if kind in ("extent", "point"):
        if find_layer(value, missing_ok=True) is not None and kind == "extent":
            return find_layer(value)
        pattern = rf"\s*{_NUMBER}(\s*,\s*{_NUMBER}){{{3 if kind == 'extent' else 1}}}\s*(\[\w+:\d+\])?\s*"
        if not re.fullmatch(pattern, str(value)):
            raise Refused(f"{parameter.name()}: write " + ("xmin,xmax,ymin,ymax" if kind == "extent" else "x,y")
                          + " [EPSG:code].")
        return str(value)
    if provider == "gdal":
        # GDAL tools are command lines. Free text could add options to them.
        if kind == "string" and value != parameter.defaultValue():
            raise Refused(f"{parameter.name()} cannot be changed by an AI client.")
        if kind == "field" and not re.fullmatch(r"[\w .-]+", str(value)):
            raise Refused(f"{parameter.name()}: '{value}' is not a valid field name here.")
    return value


def algorithm_parameters(algorithm, given, *, preview=False):
    """Checked parameters for an algorithm. Layers become layer objects, outputs become new files or stay temporary."""
    problem = algorithm_problem(algorithm)
    if problem:
        raise Refused(f"{algorithm.id()} cannot be run by an AI client. {problem}")
    known = {p.name(): p for p in algorithm.parameterDefinitions()}
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise Refused(f"{algorithm.id()} has no parameter {', '.join(unknown)}. It has: {', '.join(known)}.")
    locked = set(getattr(algorithm, "LOCKED", ())) & set(given)
    if locked:
        raise Refused(f"Only a person may set {', '.join(sorted(locked))}. Leave it out.")
    provider, out = algorithm.id().split(":")[0], {}
    for name, parameter in known.items():
        value = given.get(name)
        if parameter.type() in OUTPUTS:
            if value in (None, "", "TEMPORARY_OUTPUT") or str(value).startswith("memory:"):
                if name in given or parameter.createByDefault():
                    out[name] = "TEMPORARY_OUTPUT"
            else:
                try:
                    out[name] = str(writable(value, preview=preview))
                except Refused as e:
                    if Path(str(value)).suffix:
                        raise
                    raise Refused(f"{e} For a temporary layer, leave {name} out.") from e
        elif value is not None:
            out[name] = _value(parameter, value, provider)
    _check_distances(algorithm, out)
    _check_crs(algorithm, out)
    _check_values(algorithm, out, given)
    return out


# GDAL gives some distances as plain numbers; they are in the units of the layer too.
_NUMBER_DISTANCES = {("gdal:buffervectors", "DISTANCE"), ("gdal:onesidebuffer", "BUFFER_SIZE"),
                     ("gdal:offsetcurve", "DISTANCE"), ("gdal:pointsalonglines", "DISTANCE"),
                     ("gdal:viewshed", "MAX_DISTANCE")}
# Horizontal distances and heights must be in the same unit; GDAL can be told with SCALE that they are not.
_NEEDS_METRES = {"native:slope", "native:hillshade", "native:totalcurvature", "gdal:slope", "gdal:hillshade"}
# What an AI client may give for the values that decide volume, biomass and carbon. A person is not limited so.
_VALUES = {"FORM": (0.3, 0.9), "DENSITY": (0.1, 1.3), "BEF": (1.0, 9.0), "ROOT": (0.0, 1.0), "FRACTION": (0.4, 0.6)}
_MEASURED = ("forestry:treevolume", "forestry:treebiomass", "forestry:standtable")


def _layers(algorithm, parameters):
    return [(p.name(), parameters[p.name()]) for p in algorithm.parameterDefinitions()
            if p.type() in LAYERS and isinstance(parameters.get(p.name()), QgsMapLayer)]


def _check_distances(algorithm, parameters):
    """
    QGIS and GDAL take a distance in the units of the layer. For a layer in longitude and latitude, "10" meant as
    metres would be 10 degrees, about 1100 km, and the result would look valid. The forestry tools work in metres.
    """
    if algorithm.id().startswith("forestry:"):
        return
    degrees = [layer for _, layer in _layers(algorithm, parameters) if layer.crs().isGeographic()]
    if not degrees:
        return
    if algorithm.id() in _NEEDS_METRES and not float(parameters.get("SCALE", 1) or 1) > 50_000:
        raise Refused(f"'{degrees[0].name()}' is in longitude and latitude, so slopes would be wrong. First reproject it "
                      "with gdal:warpreproject or native:reprojectlayer to the metric_crs that layer_info gives.")
    for p in algorithm.parameterDefinitions():
        number = (algorithm.id(), p.name()) in _NUMBER_DISTANCES
        if p.type() not in ("distance", "area") and not number:
            continue
        parent = p.parentParameterName() if p.type() in ("distance", "area") else ""
        layer = parameters.get(parent) or degrees[0]
        value = parameters.get(p.name(), p.defaultValue())
        unit, limit = ("square degrees", 1e-6) if p.type() == "area" else ("degrees", 0.1)
        if (isinstance(layer, QgsMapLayer) and layer.crs().isGeographic()
                and isinstance(value, (int, float)) and abs(value) > limit):
            raise Refused(f"{p.name()}: '{layer.name()}' is in longitude and latitude, so {value} means {unit}, not "
                          "metres. First reproject it with native:reprojectlayer to the metric_crs that layer_info gives "
                          "for this layer (do not guess a zone), then run this on the result. For degrees on purpose, "
                          "give 0.1 or less.")


def _check_crs(algorithm, parameters):
    """A coordinate system is chosen by the data, not guessed: a wrong UTM zone distorts every length and area."""
    layers = _layers(algorithm, parameters)
    for p in algorithm.parameterDefinitions():
        if p.type() != "crs" or p.name() not in parameters or not layers:
            continue
        name, layer = layers[0]
        chosen, own = QgsCoordinateReferenceSystem(str(parameters[p.name()])), layer.crs()
        relabels = p.name() == "SOURCE_CRS" or algorithm.id() == "native:assignprojection"
        if relabels and own.isValid() and chosen != own:
            raise Refused(f"'{layer.name()}' is in {own.authid()} already. Calling it {chosen.authid()} does not move "
                          "the data; it puts it in the wrong place. Use native:reprojectlayer or gdal:warpreproject.")
        area = chosen.bounds()  # where this system is meant for, in degrees
        if relabels or chosen.isGeographic() or area.isEmpty() or layer.extent().isNull() or not own.isValid():
            continue
        try:
            centre = QgsCoordinateTransform(own, QgsCoordinateReferenceSystem("EPSG:4326"),
                                            QgsProject.instance()).transform(layer.extent().center())
        except QgsCsException:
            continue
        if not area.buffered(3).contains(centre):  # three degrees: a neighbouring zone still serves
            raise Refused(f"{p.name()}: '{layer.name()}' does not lie in the area of {chosen.authid()}. Use the "
                          "metric_crs that layer_info gives for this layer; do not guess a zone.")


def _check_values(algorithm, parameters, given):
    """Constants and field units that change volume, biomass and carbon by orders of magnitude when they are wrong."""
    if not algorithm.id().startswith("forestry:"):
        return
    for name, (low, high) in _VALUES.items():
        value = given.get(name)
        if value is not None and algorithm.parameterDefinition(name) and not low <= float(value) <= high:
            raise Refused(f"{name}: {value} is outside the usual range {low} to {high}. If the user really wants it, "
                          "they can run the tool from the Processing Toolbox.")
    layer = parameters.get("INPUT")
    if algorithm.id() not in _MEASURED or not isinstance(layer, QgsVectorLayer):
        return
    # shortcut: only clear cases are caught (small trees in millimetres pass), ask for the unit when that matters.
    for name, wrong, words in (("DBH", lambda middle, top: middle > 200, "millimetres, not centimetres"),
                               ("DBH", lambda middle, top: top < 3, "metres, not centimetres"),
                               ("HEIGHT", lambda middle, top: top > 150, "another unit than metres"),
                               ("DENSITY_FIELD", lambda middle, top: middle > 2, "kg/m3, not g/cm3")):
        definition = algorithm.parameterDefinition(name)
        field = str(parameters.get(name) or (definition and definition.defaultValue()) or "")
        at = layer.fields().lookupField(field)
        if at < 0:
            continue
        request = QgsFeatureRequest().setSubsetOfAttributes([at]).setFlags(QgsFeatureRequest.Flag.NoGeometry)
        values = []
        for feature in layer.getFeatures(request.setLimit(20_000)):
            try:
                values.append(float(feature[at]))
            except (TypeError, ValueError):
                pass
        if values and wrong(sorted(values)[len(values) // 2], max(values)):
            raise Refused(f"{name}: the numbers in the field '{field}' look like {words}. Ask the user for the unit; "
                          "make a new field in the right unit before the calculation.")
