"""
What an AI client may do. Every rule is an allow list: whatever is not known to be safe is refused.

Must be used on the main thread, because it reads the open project.
"""
import json
import os
import re
from pathlib import Path

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsExpression, QgsMapLayer, QgsProject, QgsSettings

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
    real = Path(os.path.realpath(_check_text(path)))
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
    return out


def _check_distances(algorithm, parameters):
    """
    QGIS and GDAL take a distance in the units of the layer. For a layer in longitude and latitude, "10" meant as
    metres would be 10 degrees, about 1100 km, and the result would look valid. The forestry tools work in metres.
    """
    if algorithm.id().startswith("forestry:"):
        return
    for p in algorithm.parameterDefinitions():
        if p.type() != "distance":
            continue
        layer = parameters.get(p.parentParameterName())
        value = parameters.get(p.name(), p.defaultValue())
        if (isinstance(layer, QgsMapLayer) and layer.crs().isGeographic()
                and isinstance(value, (int, float)) and abs(value) > 0.1):
            raise Refused(f"{p.name()}: '{layer.name()}' is in longitude and latitude, so {value} means degrees, not "
                          "metres. First reproject it with native:reprojectlayer to the "
                          "metric_crs that layer_info gives for this layer (do not guess a zone), then run this on the "
                          "result. For degrees on purpose, give 0.1 or less.")
