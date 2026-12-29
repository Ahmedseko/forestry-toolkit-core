# Installation

Requirements: QGIS 3.40 LTR or newer, up to 4.x. Tested on Windows 11 with QGIS 3.40, 3.44 and 4.4; Linux and macOS
are **not yet tested**.

## From the ZIP

1. Get `forestry_toolkit-<version>.zip` (from a release, or build it with `python scripts/package.py`).
2. In QGIS: **Plugins > Manage and Install Plugins > Install from ZIP**.
3. Enable **Forestry Toolkit**. A toolbar button and the Processing group **Forestry Toolkit** appear.

## Python packages

* **SciPy** is needed by most tools. The Windows and macOS installers of QGIS include it; on Linux install
  `python3-scipy` with your package manager. Without it the plugin still opens and tells you which tools are missing.
* **ONNX Runtime** (optional) for your own detection models.
* **Tesseract** (optional, a program, not a Python package) for reading coordinates printed on photos.

The plugin never installs anything itself. **Settings > Options > Forestry Toolkit** lists what is installed and shows
the command to install what is missing.

## RustGIS and GeoLibre

Separate, smaller plugins with their own steps, requirements and removal: [RustGIS](../hosts/rustgis/README.md)
(downloads Python and libraries on the first install) and [GeoLibre](../hosts/geolibre/README.md) (nothing to download).
Checked on Windows only, with the desktop apps.

## Uninstall

Remove it in the plugin manager. To remove its data too, delete the keys on the settings page first, then the
`forestry_toolkit` folder in your QGIS profile.
