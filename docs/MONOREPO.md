# Monorepo plan

This repository (`forestry-toolkit-core`) holds the shared forestry and geospatial core and, today, one host: the QGIS
plugin. The other hosts are planned, not written.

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
No external platform package was built. Raster streaming support and permission equivalence remain unverified.

### Minimum contract for a second host

* Give vector functions geometry with explicit CRS, axis order and units. Keep coordinates in float64. Reproject
  before metric operations. Test with the geographic and projected examples in the inventory and terrain suites.
* Pass raster dimensions, affine transform, CRS, NoData mask, scale, band order and bounded windows.
  Return arrays or counts with units. Compare against the index, terrain and classification fixtures.
* Map host progress and cancellation onto `core.common.Feedback`, propagate `Cancelled` separately from invalid
  inputs and I/O errors, and publish completed outputs only. Keep the standalone import test green.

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
