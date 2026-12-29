# Monorepo plan

This repository (`forestry-toolkit-core`) holds the shared forestry and geospatial core, one host that ships (the QGIS
plugin) and a development proof for a second one (`hosts/rustgis/`). The other hosts are planned, not written.

## What can be shared today

| Part | Lines (about) | Depends on QGIS | Reuse outside QGIS |
| --- | --- | --- | --- |
| `core/` calculations | 5 700 | no; checked by `tests/test_core_standalone.py` | needs Python with numpy, scipy and GDAL |
| `ai/providers.py`, `mcp/protocol.py`, `mcp/bridge.py` | part of 850 | no | protocol and service adapters |
| `assist/` policy and tools, `mcp/server.py`, `ai/session.py` | part of 2 650 | yes | needs a host interface first |
| `algorithms/` Processing wrappers | 7 600 | yes | holds vector and report logic that must move to `core/` to be shared |
| `gui/` | 1 700 | yes | each host has its own |

So the raster methods are ready to share. Much of the vector work (roads, quality control, inventory reading and
writing) still lives next to QGIS objects in `algorithms/`.

## Target layout

```text
core/            forestry calculations (GeoAI in core/geoai.py belongs here)
shared/          MCP protocol, AI service adapters, permission policy
hosts/qgis/      the QGIS plugin
hosts/arcgis/    ArcGIS Pro
hosts/geolibre/  GeoLibre
hosts/rustgis/   RustGIS
```

No folder is moved and no empty folder is created before a second host needs it. The plugin ZIP, the tests and the CI
all expect `forestry_toolkit/`.

## Steps, each one shippable and tested

1. Done: `core/` is free of QGIS and a test keeps it so.
2. When a tool is wanted on a second host: move its calculation from `algorithms/` to `core/`, taking plain
   coordinates, arrays and dictionaries. Its QGIS tests must still pass unchanged.
3. With the second host: move `core/` to the top level, and let `scripts/package.py` copy it into the plugin ZIP.
4. Give `assist/` a small host interface (layers, run a tool, ask the user); QGIS becomes its first implementation.

## Host feasibility checked 27 December 2026

Only the QGIS host has been exercised. Keep each host's distribution, tests and versioning separate.

| Host | Extension and lifecycle | Data and trust boundary | Publication and reuse |
| --- | --- | --- | --- |
| GeoLibre | TypeScript built to a self-contained ES module, `plugin.json`, optional CSS. Register in `activate(app)`, release resources in `deactivate(app)`. | `app.listLayers` and `app.getLayerFeatures` expose map data. Extensions run with full app privileges. Require explicit consent for transfers. | Submit built assets and `registry/<id>.json` for a reviewed PR. Host and marketplace are MIT. A browser cannot directly load this Python/GDAL core. Evaluate small array functions in WASM or an explicitly configured service. |
| RustGIS | `rustgis-plugin` Rust SDK, `wasm32-unknown-unknown`, `plugin.json` in a `.rgplugin`. Hosts invoke commands or tools. Desktop also supports a Python process per call via JSON lines. | `host.features` returns GeoJSON with optional selection and CRS. WASM has fuel and memory limits, with edit, files and network permissions. A desktop process is unsandboxed. | PR for `registry/<id>.json`, reviewed package and SHA-256. SDK repository MIT, host MIT or Apache-2.0. Desktop Python could reuse the core after dependency and permissions review. Web needs a separate implementation. |
| ArcGIS Pro | Potential Python toolbox | Verify runtime, GDAL/NumPy compatibility and distribution terms independently. | Later milestone. Original project stays read-only. |

Sources: [GeoLibre API](https://github.com/opengeos/GeoLibre/blob/main/docs/plugin-api.md),
[GeoLibre registry](https://github.com/opengeos/geolibre-plugins),
[RustGIS API](https://github.com/opengeos/RustGIS/blob/main/docs/plugins.md),
[SDK and registry](https://github.com/opengeos/rustgis-plugins),
[Python template](https://github.com/opengeos/rustgis-python-plugin-template).
No external platform package was built; see the check below.

### Minimum contract for a second host

* Give vector functions geometry with explicit CRS, axis order and units. Keep coordinates in float64. Reproject
  before metric operations. Test with the geographic and projected examples in the inventory and terrain suites.
* Pass raster dimensions, affine transform, CRS, NoData mask, scale, band order and bounded windows.
  Return arrays or counts with units. Compare against the index, terrain and classification fixtures.
* Map host progress and cancellation onto `core.common.Feedback`, propagate `Cancelled` separately from invalid
  inputs and I/O errors, and publish completed outputs only. Keep the standalone import test green.

## Checked with the installed applications, 29 December 2026

Portable releases from the official repositories, SHA-256 equal to the digests of GitHub, executables **not digitally
signed**: GeoLibre Desktop 3.16.0 and RustGIS 0.13.0. Both start and stay responsive on Windows 11 (i5-8350U, 24 GB,
Intel UHD 620). Plugin documentation read at GeoLibre `9629901` and rustgis-plugins `64735e7`.

**Plugin SDKs**

| | GeoLibre | RustGIS |
| --- | --- | --- |
| Code | ES module in the web view; optional `worker` or `iframe` sandbox with a capability list | WebAssembly (`wasmi`, no files or network) or a process (any program, not sandboxed) |
| Default trust | legacy external plugins run with the app's privileges and can read the assistant's keys | WebAssembly: sandboxed; process: everything the user can do |
| Can it run `core/`? | no: no Python in the plugin, and no documented way to add an endpoint to the sidecar | yes: a process plugin, proven below |
| Package and registry | zip with `plugin.json`, registry with optional SHA-256 and blocklist | `.rgplugin`, curated registry, pinned SHA-256, blocklist |

**Shared core and packaging.** `hosts/rustgis/` is a process plugin, first made with one tool, *Extract Narrow Tracks*. It
needs no QGIS: RustGIS builds it a Python 3.12 environment with `uv` and the exact versions of
`hosts/rustgis/requirements.txt`, and the raster is read with `rasterio` (BSD-3, ships GDAL in its wheels). The array
maths moved from `core/roads.py` and `core/raster.py` into `core/ridge.py` and `core/common.py`, which need only numpy
and scipy, so both hosts run the same code.

```powershell
python scripts/package_rustgis.py                        # dist/forestry-toolkit-0.2.0.rgplugin, reproducible
rustgis-cli plugins install dist/forestry-toolkit-0.2.0.rgplugin   # downloads uv, Python and the packages (~350 MB)
rustgis-cli run --cmd 'gp.run={"tool":"plugin:forestry-toolkit/narrow-tracks","params":{"image":"C:/path/ortho.tif"}}'
```

Checked on 29 December 2026 with RustGIS 0.13.0 in a separate `RUSTGIS_PLUGINS_DIR`, on a public orthophoto
(1800 x 1800 pixels of 0.10 m): install and run succeeded, 3 lines as in QGIS, 4 s. Distance between the lines of the
two hosts: median 0.000 m, mean 0.05 m, largest 1.0 m. The pixel values on the 1 m grid are identical; the hosts differ
only within 17 m of the right and bottom edge, because QGIS rounds the grid up to 188 pixels and this host rounds it
down to 187.

**Dependencies looked at.** PyPI has `gdal` only as source, so RustGIS cannot install it on Windows. The `gdal-binary`
package was rejected: two releases within weeks, its repository link is dead and its author data is copied from GDAL.
Tools that need more of GDAL than reading a raster (terrain, vector writing) would need their own answer per tool.

**Security, permissions, marketplace**

* A process plugin is **not sandboxed**: it can do anything the user can. RustGIS says so at install. The `files`
  permission limits only what RustGIS answers, not what the program does.
* Our program opens one local GeoTIFF (`driver="GTiff"`, so no virtual raster or web address), writes nothing and
  opens no network connection. It returns GeoJSON.
* The install downloads from PyPI. Versions are pinned, the transitive packages too; wheel hashes are not.
* The registry (`opengeos/rustgis-plugins`) takes a pull request with the URL and SHA-256 of a `.rgplugin` attached to
  a release of the plugin's own repository, reviews all code and requirements of a process plugin and marks it
  *Not sandboxed*. **Not done:** a release and a submission need the maintainer's approval.
* Licences of the packages: BSD, MIT and MPL-2.0 (`certifi`), all usable with GPL-3.0.

**Limits**

* Two tools (narrow tracks and, since 0.2.0, plantation rows). No cancel button; the mask of the whole image is held in memory, as in QGIS.
* Length is measured from the pixel size (north-up rasters only).
* Checked through `rustgis-cli` and, on 29 December 2026, in the desktop app (see [testing](TESTING.md)). Windows
  only.

## GeoLibre plugin, 29 December 2026

`hosts/geolibre/` is a plugin for GeoLibre with one panel, tree biomass and carbon from DBH or from stem volume (version
0.2.0): it takes a layer of trees and adds a layer with the same result fields as the QGIS tools. It calculates in the app, sends nothing and
needs no Python. English and Indonesian.

**Language**

| Choice | Result |
| --- | --- |
| Python (`core/`) | not possible: plugins are JavaScript, and no documented way adds a sidecar endpoint |
| JavaScript, one ES module | **chosen**: GeoLibre loads it as it is, no build step, no npm packages |
| TypeScript | the official template; adds a toolchain that one small module does not earn yet |
| WebAssembly | compiled code is of no use for this arithmetic |
| Python in WebAssembly (Pyodide) | would share the code, but is a download of many MB; not tried |

The equations and input rules exist twice, so `tests/test_geolibre.py` runs the module in Node.js and compares it with
`core/biomass.py`: all ten equations (relative difference below 1e-12), the volume method, ranges, field handling and
totals. The panel itself runs there against a small stand-in for the page. Change both
together. Copying suits small arithmetic only; raster tools need another answer (a local compute service with a token,
which opens a new local interface and needs the maintainer's decision, or exchange of files).

Checked in GeoLibre Desktop 3.16.0 with 30 synthetic trees: installed as a ZIP, listed under Plugins > Installed, the
panel filled the fields, and the new layer and the totals (43.292 t, 90.274 t CO2e) equal those of `core/`. That was
version 0.1.0; the volume method of 0.2.0 was checked in the same app the same day ([testing](TESTING.md)).

```powershell
python scripts/package_geolibre.py   # dist/forestry-toolkit-geolibre-0.3.0.zip
```

Then install it from **Plugins > Manage plugins**, or copy it to
`%APPDATA%\org.geolibre.desktop\plugins\forestry-toolkit.zip`.

**Security and limits**

* It runs as a normal external plugin, with the rights of the app (that includes reading the assistant's keys). The
  module imports nothing and makes no network request. GeoLibre's `worker` sandbox needs its declarative interface
  instead of plain HTML; not built.
* The registry wants a public manifest address; a submission needs the maintainer's approval. **Not done.**
* Not ported: per-area carbon, your own equation. The desktop app on Windows was checked, not the
  web app.

## Reusing core modules on other hosts, step by step

Looked at on 29 December 2026 by the imports of `core/`; narrow tracks and plantation rows (RustGIS) and biomass from DBH
and from volume (GeoLibre) have run in the other app. One tool per step, with a parity test against the QGIS result, and only when somebody wants it.

| What `core/` module needs | Modules | RustGIS (Python process) | GeoLibre (JavaScript) |
| --- | --- | --- | --- |
| standard library only | `biomass`, `coords`, `report`, `firms`, `missions` | as it is (`firms` must first take `metres_per_degree` from `common`, not `raster`) | copy small arithmetic, with a parity test |
| numpy and scipy | `ridge`, `common`, `geoai`, `hydro`, `flight`, `plantation`, `quality`, `skeleton` | as it is, on arrays read with `rasterio` | no |
| reading a raster through GDAL | `trees`, `clearing`, `roads`, `landscape` | move the array part out first, as done for `ridge` | no |
| writing rasters or vectors through GDAL/OGR | `change`, `classify`, `indices`, `terrain`, `raster`, `forestry`, `photos`, `stac`, `scan/` | needs a decision per tool (see Dependencies above) | no |

Suggested order, by little new code and no new dependency:

1. Done (29 December 2026): plantation rows on RustGIS, from `core/plantation.py` unchanged. In RustGIS 0.13.0
   (`rustgis-cli`) a made-up stand of 93 trees gave the same rows, gaps and summary as the QGIS tool.
2. Done (29 December 2026): tree and palm counting on RustGIS. The detector moved to `core/crowns.py` (numpy and scipy),
   read by GDAL in QGIS and by rasterio in RustGIS. `core/volume.py` (standard library) holds the volume formulas that
   GeoLibre copies.
3. Coordinate conversion, biomass and volume for RustGIS, or the stand table for GeoLibre, if users ask for them.

## Licences

This repository is GPL-3.0. Checked in the local copies on 27 December 2026 (top-level licence files only, not every
dependency):

| Source | Licence | Into this GPL-3.0 repository |
| --- | --- | --- |
| Forestry Toolkit for ArcGIS Pro (`forestry-toolkit`) | MIT, Ahmed Seko | yes; keep the notice (`THIRD_PARTY_NOTICES.md`) |
| GeoLibre (`opengeos/GeoLibre`) | MIT, Qiusheng Wu | yes; keep the notice |
| RustGIS | MIT OR Apache-2.0 (`Cargo.toml`) | yes; Apache-2.0 is compatible with GPL-3.0 |
| LandTree Analyzer | **no licence file**; author Ahmed Seko | only if the author licenses it |

The other direction is not free: MIT projects such as GeoLibre or RustGIS cannot take GPL code into their own source
without the GPL applying to the combined work. Either keep the plugin for that host here under GPL-3.0 and talk to the
host as a separate process, or have the copyright holder licence `core/` under MIT or LGPL as well. Decide this before
writing those plugins; it gets harder once others contribute. ArcGIS Pro and its SDK are proprietary: distributing a
GPL add-in that links with them may need a linking exception. This is not legal advice.
