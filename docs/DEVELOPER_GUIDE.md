# Developer guide

Every feature is a QGIS Processing algorithm. That single decision gives each tool the native dialog, batch mode, the
Graphical Modeler, history, background threads, cancellation, `qgis_process` and MCP access without extra code.

```text
forestry_toolkit/
  core/         algorithms in plain Python, numpy, scipy and GDAL. Never imports QGIS.
  algorithms/   thin Processing wrappers: parameters, reading features, writing layers, styling.
  gui/          dock, options page, map tools, approval strip
  assist/       the tools that AI clients may call, their policy and the gateway that asks you
  mcp/          optional MCP server (HTTP on 127.0.0.1) and the stdio bridge
  ai/           optional assistant: service adapters and the conversation
  net.py        the only web requests, through QGIS's network manager
  threads.py    Worker, a QThread for background work that uses the network
  i18n/id/      Indonesian texts, one JSON file per topic
scripts/        package.py (ZIP), user_guide.py, desktop_smoke.py
tests/          unittest, one file per topic; tests/env.py is the QGIS test bed with synthetic data
```

## Adding an algorithm

1. Put the calculation in `core/<topic>.py`. Take arrays, numbers and paths, return arrays, numbers and dictionaries.
   Raise `ValueError` with a sentence that tells the user what to do. Accept `feedback=Feedback()` as the last argument
   and call `step(feedback, done, total)` once per tile or feature batch: it reports progress and handles Cancel.
2. Subclass `ForestryAlgorithm` in `algorithms/<topic>.py`. Read `algorithms/trees.py` first, it is the reference.
   Fill in `NAME` (lowercase letters and digits, never changed after release), `TITLE`, `GROUP`, `HELP`, `TAGS`, `ICON`.
   Declare parameters with the `add_*` helpers, do the work in `compute()`, return `{output name: value}`.
3. Add the class to the module's `ALGORITHMS` list. A new module also goes into `MODULES` in `algorithms/provider.py`.
4. Add the Indonesian text of every title, label, option and help text to `i18n/id/<topic>.json`.
5. Test it in `tests/test_<topic>.py` with data whose answer you know.
6. Regenerate the user guide with `python-qgis scripts/user_guide.py`; a test fails when it is out of date.

Look at the algorithm list first (`qgis_process list`). When QGIS or GDAL already does the job, do not wrap it: add its
id to the shortcuts in `gui/catalog.py`, so users still find it in the panel.

## Rules

- **Texts.** Plain English a forester understands. `HELP` says what the tool does, the method, and its limits. Units go
  in the label: `Minimum area (m²)`. Never claim an accuracy that `docs/BENCHMARKS.md` does not show.
- **Settings.** Few visible parameters with good defaults; everything else `advanced=True`. For an optional number use
  `optional_number()`, because `parameterAsDouble()` turns an empty field into 0.
- **Coordinates and units.** Never treat degrees as metres. Use `metric_crs()` and `features(source, crs, context)` to
  work in a metric CRS, and `measurer()` for areas and lengths: it measures on the ellipsoid. Keep coordinates in
  float64; float32 is only good to a metre at a UTM northing of 9 900 000.
- **Big rasters.** Use `Raster.tiles(size, margin)` and read one tile at a time. The margin must cover the reach of the
  filter. Pass `gsd=` to work at a coarser pixel size when full resolution adds nothing.
- **Source data is never modified.** Always write a new layer.
- **Field names** have at most 10 characters, so they survive a Shapefile export. Put the unit in the name: `area_ha`.
- **Science.** Name the source of every formula and constant in the code and in the help text, with its unit and the
  range it is valid for. No country's rules as a global default: make them an option.
- **Network** only through `net.py`, never `requests`, `urllib` or `QgsBlockingNetworkRequest` (see `net.py` for why).
  A tool that goes online sets the class attribute `NETWORK = "<service name>"`; the help text says what is sent.
- **No new packages.** numpy, scipy, GDAL and QGIS only. Optional packages are imported inside the function that needs
  them, with a `ValueError` that explains how to install them.
- **Compatibility.** QGIS 3.40 to 4.x, Qt 5 and Qt 6, Python 3.9 syntax, numpy 1.26 to 2.x. Import Qt from
  `qgis.PyQt`, use fully scoped enums (`Qgis.WkbType.Point`, `Qt.ItemDataRole.UserRole`), `QMetaType.Type` instead of
  `QVariant.Type`, and `exec()` instead of `exec_()`.
- **Style.** Lines up to 125 characters (`.flake8`), comments only for the why, no dead code, no wrapper used once.

## Tools for AI clients

`assist/` is shared by the MCP server and the assistant. A tool is a function with `@tool(name, tier, ...)`. The
tiers and their defaults are in `assist/policy.py`; the gateway asks the user and records an audit line.

- A Processing algorithm can be run by AI only if its name is in `assist/algorithms.json` **and** every parameter type
  is one the policy can check. Do not add an algorithm that runs code, expressions or reads other files.
- `LOCKED = ("PARAM",)` on an algorithm: only a person may set that parameter (a program path, a key, a URL).
- A file parameter is read only from the allowed folders, and outputs are new files in the output folder.

## Traps that already cost us time

- `QgsProcessingAlgorithm` has its own `run()`: that is why ours is called `compute()`.
- `QgsGeometry.fromPointXY(p).constGet()` returns a pointer into a temporary that Python frees at once. QGIS crashes,
  sometimes only in one version. Keep the `QgsGeometry` in a variable or use `QgsPoint(p)`.
- A geometry engine only borrows its geometry. Keep the geometry alive as long as the engine.
- `gdal.UseExceptions()` is process-wide and breaks other plugins. Do not call it; `core/raster.py` handles both modes.
- `scipy.ndimage.watershed_ift` floods by gradient, not by height. Use `core.trees.seeded_watershed`.
- numpy scalars are not valid attribute values; `add_feature()` converts them.
- QGIS 4.4 (Qt 6) on Windows: a Python `threading.Thread` that uses the network manager blocks the start of the next
  one. Use `threads.Worker` (a `QThread`) for work that touches the network.
- Windows resets a connection that is closed with unread data. The MCP server drains before it closes (`_linger`).
- A raster without NoData: `Raster.aligned()` adds an alpha band, else the part outside it is read as 0.

## Seeing the interface

`python-qgis scripts/desktop_smoke.py` installs the packaged ZIP into a new profile, opens the panel and saves a
picture of each tab. Look at the pictures; tests cannot tell that a text is cut off.

## Running the tests

`tests/env.py` creates a throw-away QGIS profile, so your own profile is never touched. From the repository folder:

```powershell
& "C:\Program Files\QGIS 4.4.0\bin\python-qgis.bat" -m unittest tests.test_trees
```

On Linux: `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t .`
