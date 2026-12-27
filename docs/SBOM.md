# Software bill of materials

Forestry Toolkit for QGIS 0.1.0. The plugin ZIP contains only its own Python source, SVG icons, translation files plus metadata, README, licence and notices (checked by `scripts/package.py`). No external runtime, binary, model or dataset is shipped. See [notices](../THIRD_PARTY_NOTICES.md) for attribution.

| Component | Used for | Comes with | Licence | Required |
| --- | --- | --- | --- | --- |
| QGIS 3.40 – 4.x (includes PyQGIS) | Host application and APIs | your QGIS installation | GPL-2.0-or-later | yes |
| Qt and PyQt (`qgis.PyQt`) | Widgets, networking, threads | QGIS | LGPL-3.0 / GPL-3.0 | yes |
| GDAL/OGR (`osgeo`) | Raster and vector reading and writing | QGIS | MIT/X11 style | yes |
| NumPy | Array calculations | QGIS | BSD-3-Clause | yes |
| SciPy | Filtering, k-d trees, statistics | QGIS on Windows and macOS; `python3-scipy` on Linux | BSD-3-Clause | yes |
| ONNX Runtime | Running your own ONNX models | you, see the settings page | MIT | no |
| Tesseract (program) | Reading text on photos and scanned maps | you | Apache-2.0 | no |

The licence texts belong to the respective projects. Versions are those of your QGIS installation; tests of this
release ran with the versions listed in [TESTING.md](TESTING.md).
