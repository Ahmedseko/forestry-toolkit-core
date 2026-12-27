# Forestry Toolkit for QGIS

Open-source QGIS plugin for sustainable forestry: forest inventory, tree detection, monitoring, fire, terrain and
hydrology, drone mapping, roads, biomass and carbon, field data, map quality control and digitizing. More than 70
tools, all QGIS Processing algorithms, so they work in batch mode, the Model Designer and `qgis_process`.

**Status: 0.1.0, experimental.** Tested with synthetic data on Windows with QGIS 3.40 and 4.4. Not yet tested on
Linux or macOS, in the field, or with live services. See [known limitations](docs/KNOWN_LIMITATIONS.md) before you
rely on a result.

* Works offline and without an account. Only the fire hotspot and satellite search tools download data.
* Optional, off until you switch them on: a local [MCP server](docs/MCP_GUIDE.md) and an
  [assistant](docs/AI_GUIDE.md) (bring your own key or run a local model). Nothing from your project is sent without
  your approval.
* No model or training data is bundled; bring your own ONNX model if you want one.
* English and Indonesian.

## Install

Build or download `forestry_toolkit-0.1.0.zip`, then **Plugins > Manage and Install Plugins > Install from ZIP**.
Details: [INSTALLATION.md](docs/INSTALLATION.md).

## Documentation

[User guide](docs/USER_GUIDE.md) · [Feature matrix](docs/FEATURE_MATRIX.md) · [MCP](docs/MCP_GUIDE.md) ·
[AI and GeoAI](docs/AI_GUIDE.md) · [Privacy](docs/PRIVACY.md) · [Data sources](docs/DATA_SOURCES.md) ·
[Models and licences](docs/MODEL_LICENSES.md) · [Benchmarks](docs/BENCHMARKS.md) · [Testing](docs/TESTING.md) ·
[Architecture](docs/ARCHITECTURE.md) · [Developer guide](docs/DEVELOPER_GUIDE.md) · [Contributing](CONTRIBUTING.md) ·
[Security](SECURITY.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## Use of generative AI

Most of the code and documentation was written with AI assistants (Claude, Codex). Read
[AI_PROVENANCE.md](docs/AI_PROVENANCE.md), also before using this work in a grant application.

## Licence

GPL-3.0, see [LICENSE](LICENSE). Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
