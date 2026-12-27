"""Python packages that may be missing, and how a user can add them. The plugin never installs anything itself."""
import sys
from importlib import metadata, util

# package: what it is needed for
PACKAGES = {
    "scipy": "Most analysis tools",
    "onnxruntime": "Detecting trees with your own ONNX model",
}


def installed(package):
    """Version of a package, or '' when it is missing. Does not import it."""
    if util.find_spec(package) is None:
        return ""
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "?"


def install_command(package, platform=sys.platform):
    """(where, command). where is an English source text."""
    if platform == "win32":
        return ("Open the OSGeo4W Shell of your QGIS from the Windows start menu and run:",
                f"python -m pip install --user {package}")
    if platform == "darwin":
        return "Open the Terminal and run:", f'"{sys.exec_prefix}/bin/python3" -m pip install --user {package}'
    return ("Install it with the package manager of your system, for example:",
            f"sudo apt install python3-{package}")
