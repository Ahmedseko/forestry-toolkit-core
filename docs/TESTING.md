# Testing

## Automated tests

```powershell
& "C:\Program Files\QGIS 4.4.0\bin\python-qgis.bat" -m unittest tests.test_trees   # one module
```

On Linux: `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t .`

`tests/env.py` starts QGIS with a new, temporary profile and authentication database, and refuses to run if it would
use yours. All data is synthetic; services are replaced by local fake servers, so the tests need no internet.

The tests cover calculations with known answers, every algorithm with QGIS Processing, coordinate systems and NoData,
cancellation, plugin translations and icons, the MCP protocol, authentication and permissions, the assistant against a
fake model service, and the panels without a desktop.

Results on Windows 11 (27 December 2026): 448 tests pass on each version below, and `flake8` is clean. Linux, macOS
and CI on GitHub have **not run yet**.

| QGIS | Qt | Python | GDAL | NumPy | Unit tests | Desktop check |
| --- | --- | --- | --- | --- | --- | --- |
| 3.40.13 LTR | 5 | 3.12 | 3.12 | 1.26 | pass | pass |
| 3.44.5 | 5 | 3.12 | 3.12 | 1.26 | pass | pass |
| 4.4.0 | 6 | 3.12 | 3.13 | 2.5 | pass | pass |

## Desktop check

`python-qgis scripts/desktop_smoke.py` builds the ZIP, installs it into a new profile and starts real QGIS with the
screen off. It loads the plugin, opens the three tabs, runs an algorithm on synthetic data, reloads the plugin and
saves pictures of the tabs to look at.

## Benchmarks

`python-qgis scripts/benchmark.py` measures time and memory; see [BENCHMARKS.md](BENCHMARKS.md).

## Not tested

The live NASA FIRMS and STAC services, real AI services and MCP client programs, ONNX models on a GPU, and large
production data sets. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
