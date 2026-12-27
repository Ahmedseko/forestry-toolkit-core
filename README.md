# Forestry Toolkit Core

![Forestry Toolkit Core for QGIS](docs/images/banner.png)

[![GitHub](https://img.shields.io/badge/GitHub-forestry--toolkit--core-181717?logo=github)](https://github.com/Ahmedseko/forestry-toolkit-core)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
[![QGIS 3.40 to 4.x](https://img.shields.io/badge/QGIS-3.40%20to%204.x-589632?logo=qgis&logoColor=white)](docs/INSTALLATION.md)
[![Sponsor](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/Ahmedseko)

**QGIS is the first supported host.** Foresters can check inventory tables, calculate tree volume, compare canopy
cover and prepare maps and reports in the same project. The [platform assessment](docs/MONOREPO.md) covers other hosts.

The 71 Processing algorithms work in the toolbox, batch mode, Model Designer and `qgis_process`.
See the [feature matrix](docs/FEATURE_MATRIX.md) for native QGIS shortcuts and experimental methods.

**Status: 0.1.1, experimental.** Tested with synthetic data on Windows with QGIS 3.40, 3.44 and 4.4. Live STAC searches returned results from two services.
Field accuracy, live FIRMS, external AI providers and macOS remain unverified. See [known limitations](docs/KNOWN_LIMITATIONS.md) before you
rely on a result.

* Works offline and without an account. Only the fire hotspot and satellite search tools download data.
* Optional, off until you switch them on: a local [MCP server](docs/MCP_GUIDE.md) and an
  [assistant](docs/AI_GUIDE.md) (bring your own key or run a local model). Nothing from your project is sent without
  your approval.
* No model or training data is bundled; bring your own ONNX model if you want one.
* English and Indonesian.

## Supported platforms

| Platform | Status |
| --- | --- |
| QGIS | Available in this repository (0.1.1, experimental) |
| ArcGIS Pro | Available in its own repository: [Ahmedseko/forestry-toolkit](https://github.com/Ahmedseko/forestry-toolkit) |
| GeoLibre | Planned |
| RustGIS | Planned |

## Features

* Forest inventory: import, checks, tree volume, stand tables, sample plots and cruising grids.
* Trees and plantations: detection, crowns, spacing, rows and vigour.
* Monitoring and fire: canopy cover and gaps, land clearing, change between dates, burn severity, hotspots.
* Remote sensing, terrain and hydrology: indices, classification, slope, watersheds, erosion, cut and fill.
* Drones and roads: flight and corridor plans, road extraction and checks, riparian buffers.
* Biomass, carbon, field data, map quality control and reports.

## MCP, GeoAI and AI Assistant

All three are optional. The core tools need none of them.

* **MCP server:** off by default, listens on this computer only, one token per client. Reading data and changes ask you
  first; deleting is refused by default. See the [MCP guide](docs/MCP_GUIDE.md).
* **GeoAI:** tree detection and road extraction with your own ONNX model (ONNX Runtime needed). No model is bundled.
* **AI Assistant:** a panel in QGIS for your own API key or a local model. Not yet tested with a real service.

## Screenshots

One dock panel with three tabs.

| Tools | MCP permissions |
| :---: | :---: |
| <img src="docs/images/panel-tools.png" width="400" alt="Tools tab: searchable forestry categories with a description of the selected tool"> | <img src="docs/images/panel-mcp.png" width="400" alt="MCP tab: server off, no clients, read only switched on"> |
| Search the tools by task, read what one does, then open it. | The server is off by default. You decide what clients and the assistant may do. |

<p align="center">
  <img src="docs/images/panel-assistant.png" width="600" alt="Assistant tab: a service and model selected, asking for an API key"><br>
  The assistant works with your own API key or a local model.
</p>

## Install

From a checkout of the [develop branch](https://github.com/Ahmedseko/forestry-toolkit-core/tree/develop), run
`python scripts/package.py`. In QGIS choose **Plugins > Manage and Install Plugins > Install from ZIP** and select
`dist/forestry_toolkit-0.1.1.zip`. The plugin is awaiting review. See [installation](docs/INSTALLATION.md) and
[required and optional dependencies](docs/SBOM.md). Report reproducible issues with synthetic inputs in the
[issue tracker](https://github.com/Ahmedseko/forestry-toolkit-core/issues).

## Check a first result

1. Load a table with numeric columns for diameter at breast height (DBH, cm) and height (m).
   For a synthetic example use one row with values 20 and 10.
2. Open **Forestry Toolkit**, search for **Tree volume and basal area** and choose those columns.
3. Choose the form factor method, set the factor to 0.5 for this example and run to a temporary output.
   Expect about 0.031416 m² of basal area and 0.157080 m³ of volume. Choose local parameters for real work.
4. To reuse the workflow in a model, select `forestry:treevolume`. The [guide](docs/USER_GUIDE.md#treevolume)
   explains units, assumptions and missing measurements.

## Documentation

[User guide](docs/USER_GUIDE.md) · [Feature matrix](docs/FEATURE_MATRIX.md) · [MCP](docs/MCP_GUIDE.md) ·
[AI and GeoAI](docs/AI_GUIDE.md) · [Privacy](docs/PRIVACY.md) · [Data sources](docs/DATA_SOURCES.md) ·
[Models and licences](docs/MODEL_LICENSES.md) · [Benchmarks](docs/BENCHMARKS.md) · [Testing](docs/TESTING.md) ·
[Architecture](docs/ARCHITECTURE.md) · [Developer guide](docs/DEVELOPER_GUIDE.md) · [Contributing](CONTRIBUTING.md) ·
[Security](SECURITY.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## Known limitations

* Experimental: check results in the field before you make decisions with them.
* Tree detection and road extraction have no field accuracy figure; dense or shaded crowns are undercounted.
* Live NASA FIRMS, real AI services, third-party MCP clients, GPU inference and macOS are not verified.

The full list is in [known limitations](docs/KNOWN_LIMITATIONS.md).

## Sponsor

If the toolkit helps your work, you can support it through [GitHub Sponsors](https://github.com/sponsors/Ahmedseko).

## Use of generative AI

Most of the code and documentation was written with AI assistants (Claude, Codex). Read
[AI_PROVENANCE.md](docs/AI_PROVENANCE.md), also before using this work in a grant application.

## Licence

GPL-3.0, see [LICENSE](LICENSE). Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
