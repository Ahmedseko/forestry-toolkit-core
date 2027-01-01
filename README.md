# Forestry Toolkit Core

![Forestry Toolkit Core: open-source geospatial toolkit for forestry and land analysis](docs/images/banner.png)

[![GitHub](https://img.shields.io/badge/GitHub-forestry--toolkit--core-181717?logo=github)](https://github.com/Ahmedseko/forestry-toolkit-core)
[![QGIS Plugin Repository](https://img.shields.io/badge/QGIS%20Plugin%20Repository-0.1.1%20experimental-589632?logo=qgis&logoColor=white)](https://plugins.qgis.org/plugins/forestry_toolkit/)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
[![QGIS 3.40 to 4.x](https://img.shields.io/badge/QGIS-3.40%20to%204.x-589632?logo=qgis&logoColor=white)](docs/INSTALLATION.md)
[![Sponsor](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/Ahmedseko)

**QGIS is the first supported host.** Foresters can check inventory tables, calculate tree volume, compare canopy
cover and prepare maps and reports in the same project. The [platform assessment](docs/MONOREPO.md) covers other hosts.

The 71 Processing algorithms work in the toolbox, batch mode, Model Designer and `qgis_process`.
See the [feature matrix](docs/FEATURE_MATRIX.md) for native QGIS shortcuts and experimental methods.

**Status: experimental.** 0.1.1 is published (experimental) at the
[QGIS Plugin Repository](https://plugins.qgis.org/plugins/forestry_toolkit/). 0.1.2, experimental, is uploaded there
and waits for approval; the same file is in the [GitHub pre-release](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2).
Tests run on Windows and Linux with synthetic data on QGIS 3.40, 3.44 and 4.4. Field
accuracy, live FIRMS, AI services other than Gemini and macOS remain unverified. See [known limitations](docs/KNOWN_LIMITATIONS.md) before you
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
| QGIS | Plugin Repository: 0.1.1 (experimental). 0.1.2 (experimental) waits for approval |
| ArcGIS Pro | Available in its own repository: [Ahmedseko/forestry-toolkit](https://github.com/Ahmedseko/forestry-toolkit) |
| GeoLibre | Experimental, tree biomass and carbon, tree and log volume, GitHub pre-release only (`hosts/geolibre/`) |
| RustGIS | Experimental, tree and palm counting, plantation rows, narrow tracks, GitHub pre-release only (`hosts/rustgis/`) |

The 71 algorithms and the AI tools described below are the QGIS plugin. The other two plugins have only these:

| Tool | QGIS | RustGIS | GeoLibre |
| --- | --- | --- | --- |
| Detect and count trees in an RGB orthophoto | yes | yes | no |
| Plantation rows and gaps | yes | yes, without planting blocks and weaker detections | no |
| Narrow track extraction | yes, part of road extraction | yes | no |
| Tree biomass and carbon (DBH or volume) | yes | no | yes, without per-area carbon and your own equation |
| Tree volume and basal area | yes | no | yes |
| Log volume | yes | no | yes |
| AI Assistant and MCP | yes | no | no |
| English and Indonesian interface | yes | yes | yes |

## Features

* Forest inventory: import, checks, tree volume, stand tables, sample plots and cruising grids.
* Trees and plantations: detection, crowns, spacing, rows and vigour.
* Monitoring and fire: canopy cover and gaps, land clearing, change between dates, burn severity, hotspots.
* Remote sensing, terrain and hydrology: indices, classification, slope, watersheds, erosion, cut and fill.
* Drones and roads: flight and corridor plans, road extraction and checks, riparian buffers.
* Biomass, carbon, field data, map quality control and reports.

## All tools

71 algorithms, each with the id `forestry:<name>`. Click a group to open it. Parameters and units are in the [user guide](docs/USER_GUIDE.md).

<details>
<summary><b>Biomass and Carbon</b> (4)</summary>

| Tool | Name |
| --- | --- |
| [Carbon change between two dates](docs/USER_GUIDE.md#carbonchange) | `carbonchange` |
| [Carbon stock per area](docs/USER_GUIDE.md#carbonstock) | `carbonstock` |
| [Tree biomass and carbon from DBH](docs/USER_GUIDE.md#treebiomass) | `treebiomass` |
| [Tree biomass and carbon from volume](docs/USER_GUIDE.md#volumebiomass) | `volumebiomass` |

</details>

<details>
<summary><b>Drone Mapping</b> (4)</summary>

| Tool | Name |
| --- | --- |
| [Check photo overlap and gaps](docs/USER_GUIDE.md#surveycoverage) | `surveycoverage` |
| [Ground footprints of drone photos](docs/USER_GUIDE.md#photofootprints) | `photofootprints` |
| [Plan a mapping flight along a line](docs/USER_GUIDE.md#corridorplan) | `corridorplan` |
| [Plan a mapping flight over an area](docs/USER_GUIDE.md#flightplan) | `flightplan` |

</details>

<details>
<summary><b>Field Data</b> (5)</summary>

| Tool | Name |
| --- | --- |
| [Add coordinate fields](docs/USER_GUIDE.md#coordinatefields) | `coordinatefields` |
| [Create a field database](docs/USER_GUIDE.md#fielddatabase) | `fielddatabase` |
| [Export to GPX for GPS receivers](docs/USER_GUIDE.md#exportgpx) | `exportgpx` |
| [Import and check GPX tracks](docs/USER_GUIDE.md#importgpx) | `importgpx` |
| [Read coordinates printed on photos](docs/USER_GUIDE.md#photoocr) | `photoocr` |

</details>

<details>
<summary><b>Fire Monitoring</b> (2)</summary>

| Tool | Name |
| --- | --- |
| [Analyse hotspots by event and area](docs/USER_GUIDE.md#hotspotanalysis) | `hotspotanalysis` |
| [Download hotspots (NASA FIRMS)](docs/USER_GUIDE.md#firmshotspots) | `firmshotspots` |

</details>

<details>
<summary><b>Forest Monitoring</b> (8)</summary>

| Tool | Name |
| --- | --- |
| [Canopy cover](docs/USER_GUIDE.md#canopycover) | `canopycover` |
| [Compare areas of two dates](docs/USER_GUIDE.md#areachange) | `areachange` |
| [Compare trees of two dates](docs/USER_GUIDE.md#treechange) | `treechange` |
| [Detect cleared and bare land](docs/USER_GUIDE.md#landclearing) | `landclearing` |
| [Find canopy gaps](docs/USER_GUIDE.md#canopygaps) | `canopygaps` |
| [Forest fragmentation](docs/USER_GUIDE.md#fragmentation) | `fragmentation` |
| [Land cover change](docs/USER_GUIDE.md#landcoverchange) | `landcoverchange` |
| [Vegetation change between two rasters](docs/USER_GUIDE.md#vegetationchange) | `vegetationchange` |

</details>

<details>
<summary><b>Forestry Inventory</b> (9)</summary>

| Tool | Name |
| --- | --- |
| [Check inventory data](docs/USER_GUIDE.md#inventorycheck) | `inventorycheck` |
| [Cruising grid with cell numbers](docs/USER_GUIDE.md#cruisinggrid) | `cruisinggrid` |
| [Field form for a tree inventory](docs/USER_GUIDE.md#inventorytemplate) | `inventorytemplate` |
| [Import field data as tree points](docs/USER_GUIDE.md#importinventory) | `importinventory` |
| [Log volume](docs/USER_GUIDE.md#logvolume) | `logvolume` |
| [Number trees in walking order](docs/USER_GUIDE.md#treenumbering) | `treenumbering` |
| [Place sample plots](docs/USER_GUIDE.md#sampleplots) | `sampleplots` |
| [Stand table and sampling error](docs/USER_GUIDE.md#standtable) | `standtable` |
| [Tree volume and basal area](docs/USER_GUIDE.md#treevolume) | `treevolume` |

</details>

<details>
<summary><b>Remote Sensing</b> (6)</summary>

| Tool | Name |
| --- | --- |
| [Burn severity (dNBR)](docs/USER_GUIDE.md#burnseverity) | `burnseverity` |
| [Land cover classes from training areas](docs/USER_GUIDE.md#supervised) | `supervised` |
| [Land cover classes without training (k-means)](docs/USER_GUIDE.md#unsupervised) | `unsupervised` |
| [Mask clouds and shadows](docs/USER_GUIDE.md#cloudmask) | `cloudmask` |
| [Search satellite images (STAC)](docs/USER_GUIDE.md#stacsearch) | `stacsearch` |
| [Spectral indices](docs/USER_GUIDE.md#spectralindex) | `spectralindex` |

</details>

<details>
<summary><b>Road and Infrastructure</b> (6)</summary>

| Tool | Name |
| --- | --- |
| [Assess road accuracy](docs/USER_GUIDE.md#roadaccuracy) | `roadaccuracy` |
| [Check a road network](docs/USER_GUIDE.md#networkcheck) | `networkcheck` |
| [Extract road lines from an image](docs/USER_GUIDE.md#roadextraction) | `roadextraction` |
| [Find stream crossings](docs/USER_GUIDE.md#streamcrossings) | `streamcrossings` |
| [Plan a forest road route](docs/USER_GUIDE.md#leastcostroute) | `leastcostroute` |
| [Road density](docs/USER_GUIDE.md#roaddensity) | `roaddensity` |

</details>

<details>
<summary><b>Spatial Quality Control</b> (8)</summary>

| Tool | Name |
| --- | --- |
| [Boundary from bearings and distances](docs/USER_GUIDE.md#traversepolygon) | `traversepolygon` |
| [Check a layer](docs/USER_GUIDE.md#layercheck) | `layercheck` |
| [Find sliver polygons](docs/USER_GUIDE.md#slivers) | `slivers` |
| [Give a scan coordinates (control points)](docs/USER_GUIDE.md#scancalibrate) | `scancalibrate` |
| [Lines and borders that do not meet](docs/USER_GUIDE.md#nodecheck) | `nodecheck` |
| [Overlaps and gaps between polygons](docs/USER_GUIDE.md#overlapsgaps) | `overlapsgaps` |
| [Preview repaired geometry](docs/USER_GUIDE.md#repairpreview) | `repairpreview` |
| [Trace the lines of a scanned plan or map](docs/USER_GUIDE.md#scanvectorize) | `scanvectorize` |

</details>

<details>
<summary><b>Terrain and Hydrology</b> (8)</summary>

| Tool | Name |
| --- | --- |
| [Cut and fill volume](docs/USER_GUIDE.md#cutfill) | `cutfill` |
| [Elevation profile along lines](docs/USER_GUIDE.md#elevationprofile) | `elevationprofile` |
| [Erosion risk (RUSLE screening)](docs/USER_GUIDE.md#erosionrisk) | `erosionrisk` |
| [Forest road suitability](docs/USER_GUIDE.md#roadsuitability) | `roadsuitability` |
| [River buffer zones and conflicts](docs/USER_GUIDE.md#riparianbuffer) | `riparianbuffer` |
| [Slope classes](docs/USER_GUIDE.md#slopeclasses) | `slopeclasses` |
| [Slope position and landforms](docs/USER_GUIDE.md#landforms) | `landforms` |
| [Streams and catchments](docs/USER_GUIDE.md#watershed) | `watershed` |

</details>

<details>
<summary><b>Tree and Plantation</b> (8)</summary>

| Tool | Name |
| --- | --- |
| [Assess detection accuracy](docs/USER_GUIDE.md#detectionaccuracy) | `detectionaccuracy` |
| [Delineate tree crowns](docs/USER_GUIDE.md#crowndelineation) | `crowndelineation` |
| [Detect trees (RGB orthophoto)](docs/USER_GUIDE.md#treedetection) | `treedetection` |
| [Detect trees (canopy height model)](docs/USER_GUIDE.md#treedetectionchm) | `treedetectionchm` |
| [Detect trees (your own ONNX model)](docs/USER_GUIDE.md#treedetectiononnx) | `treedetectiononnx` |
| [Find trees that look weaker than their neighbours](docs/USER_GUIDE.md#treevigour) | `treevigour` |
| [Plantation rows and missing trees](docs/USER_GUIDE.md#plantationrows) | `plantationrows` |
| [Tree spacing and local density](docs/USER_GUIDE.md#treespacing) | `treespacing` |

</details>

<details>
<summary><b>Workflow Automation</b> (3)</summary>

| Tool | Name |
| --- | --- |
| [Export many layers at once](docs/USER_GUIDE.md#exportlayers) | `exportlayers` |
| [Forestry style for a layer](docs/USER_GUIDE.md#layerstyle) | `layerstyle` |
| [Report of the project and its processing steps](docs/USER_GUIDE.md#projectreport) | `projectreport` |

</details>

## MCP, GeoAI and AI Assistant

All three are optional. The core tools need none of them.

* **MCP server:** off by default, listens on this computer only, one token per client. Reading data and changes ask you
  first; deleting is refused by default. See the [MCP guide](docs/MCP_GUIDE.md).
* **GeoAI:** tree detection and road extraction with your own ONNX model (ONNX Runtime needed). No model is bundled.
* **AI Assistant:** a chat panel in QGIS for your own API key or a local model, with streamed answers, tool and result
  cards, and permission modes. Read only by default. Confirming a scientific method is separate from allowing a tool to
  run. See the [AI guide](docs/AI_GUIDE.md).

### What was tried with real services (0.1.2)

| Integration | Status |
| --- | --- |
| Google Gemini API, free tier (`models/gemini-3.5-flash-lite`) | **Real service**, 1 January 2027: QGIS 3.44.5, made-up data, this one model |
| Claude (Anthropic) API, OpenAI API, other services in OpenAI format | **Stand-in service only**, on this computer; never called for real |
| Ollama, LM Studio | **Stand-in service only**; never run with a real local model |
| Claude Code CLI 2.1.295 as MCP client, over HTTP | **Real client**, 1 January 2027: QGIS 3.44.5, made-up data, permissions reused, revoked and stopped |
| MCP stdio bridge | Our own test client and the MCP Inspector, on an earlier build of 0.1.2 (29 December 2026) |
| MCP Inspector 2.21.0, command line | Real client, QGIS 3.44.5, over HTTP and the stdio bridge, earlier build of 0.1.2 |
| Claude Desktop, Codex | **Not tested** |
| Public STAC services (satellite image search) | Real, two services (27 December 2026) |
| NASA FIRMS (needs a key), macOS, GPU inference | **Not tested** |

A stand-in service shows that requests are built and answers read in the expected format. It does not show that the
real service accepts them, so no compatibility is promised there. Details: [testing](docs/TESTING.md).

## Screenshots

One dock panel with three tabs.

| Tools | MCP permissions |
| :---: | :---: |
| <img src="docs/images/panel-tools.png" width="400" alt="Tools tab: searchable forestry categories with a description of the selected tool"> | <img src="docs/images/panel-mcp.png" width="400" alt="MCP tab: server off, read only switched on, and the permission for each kind of action"> |
| Search the tools by task, read what one does, then open it. | The server is off by default. You decide what clients and the assistant may do. |

| Assistant: every step is shown and asked | Assistant: results and method |
| :---: | :---: |
| <img src="docs/images/panel-assistant.png" width="400" alt="Assistant tab: a question before a run, with the method to confirm and a choice of how long running the tool is allowed"> | <img src="docs/images/panel-assistant-result.png" width="400" alt="Assistant tab: a card for the new layer with its statistics, and the answer with totals and method"> |
| Your own API key or a local model. Nothing runs or leaves without your permission. | A card for each new layer; the answer names the method and what was not checked. |

The QGIS screenshots use made-up data; the Assistant pictures are from runs with Gemini.

### RustGIS and GeoLibre

| RustGIS: palm counting on a public orthophoto | GeoLibre: tree volume on synthetic inventory plots |
| :---: | :---: |
| <img src="docs/images/rustgis.png" width="400" alt="RustGIS with 88 detected points on an oil palm orthophoto"> | <img src="docs/images/geolibre.png" width="400" alt="GeoLibre with six plots of synthetic trees and the volume result"> |
| A draft count to check. Imagery: TOT via OpenAerialMap, CC BY 4.0. | 150 made-up trees. Map: OpenFreeMap, © OpenMapTiles, data © OpenStreetMap contributors. |

## Gallery

Output of the QGIS plugin on public imagery (OpenAerialMap, CC BY 4.0), Copernicus data and synthetic data.
It shows what the tools produce, **not** how accurate they are. Sources, licences and limits of these and of
all 24 pictures: [gallery](docs/GALLERY.md).

| <a href="docs/GALLERY.md"><img src="docs/gallery/oil-palm-block.png" width="270" alt="oil palm block"></a> | <a href="docs/GALLERY.md"><img src="docs/gallery/plantation-rows.png" width="270" alt="plantation rows"></a> | <a href="docs/GALLERY.md"><img src="docs/gallery/ndvi.png" width="270" alt="ndvi"></a> |
| :---: | :---: | :---: |
| <a href="docs/GALLERY.md"><img src="docs/gallery/land-clearing.png" width="270" alt="land clearing"></a> | <a href="docs/GALLERY.md"><img src="docs/gallery/cloud-mask.png" width="270" alt="cloud mask"></a> | <a href="docs/GALLERY.md"><img src="docs/gallery/slope-classes.png" width="270" alt="slope classes"></a> |
| <a href="docs/GALLERY.md"><img src="docs/gallery/watershed.png" width="270" alt="watershed"></a> | <a href="docs/GALLERY.md"><img src="docs/gallery/drone-mission.png" width="270" alt="drone mission"></a> | <a href="docs/GALLERY.md"><img src="docs/gallery/forestry-inventory.png" width="270" alt="forestry inventory"></a> |

Imagery: TOT via OpenAerialMap, CC BY 4.0. NDVI and cloud mask contain modified Copernicus Sentinel data (2025).
Slope classes and streams: produced using Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved. The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30.

## Oil palm counting, measured

With the developer's own ONNX model, which is **not included** in the plugin (you supply one), on independent UAV
data from Indonesia (118 tiles, 640 crowns, [doi:10.17632/s23jvbpnr3.2](https://doi.org/10.17632/s23jvbpnr3.2)):

| Window | Area | Precision | Recall | F1 |
| --- | --- | --- | --- | --- |
| 55 m | inner (3 m edge left out) | 0.94 | 0.84 | 0.89 |
| 55 m | all | 0.74 | 0.81 | 0.77 |
| 40 m | inner | 0.86 | 0.47 | 0.61 |

One plantation, season and camera, small tiles; this is not field validation. The window size changes the result
a lot, and the colour method without a model reports more than two positions per true palm on this data. See
[benchmarks](docs/BENCHMARKS.md).

## Checks

* [CI](https://github.com/Ahmedseko/forestry-toolkit-core/actions) runs the tests, Flake8 and Bandit on every push, and
  CodeQL checks the code.
* 0.1.2 on Windows, QGIS 3.40.13, 3.44.5 and 4.4.0: 548 tests in the suite, 524 passed and 24 skipped on each.
* The QGIS Plugin Repository security scan of 0.1.2 passed all 5 checks and the Qt6 check (1 January 2027).
* Test evidence and its limits: [testing](docs/TESTING.md).

## Install

From the [QGIS Plugin Repository](https://plugins.qgis.org/plugins/forestry_toolkit/) (version 0.1.1, experimental):

1. In QGIS choose **Plugins > Manage and Install Plugins**.
2. On the **Settings** tab, tick **Show also experimental plugins**.
3. On the **All** tab, search for **Forestry Toolkit** and click **Install Experimental Plugin**.

To use 0.1.2 before it is approved, download `forestry_toolkit-0.1.2.zip` from the
[GitHub pre-release](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2). In QGIS choose **Plugins > Manage and Install Plugins > Install from ZIP** and select
that file. This page describes `main`; the source of 0.1.2 is the tag `v0.1.2`, that of the published 0.1.1 is
[fixed at commit 3dda241](https://github.com/Ahmedseko/forestry-toolkit-core/tree/3dda24177a834799313c328ff9da6a1323c97154). See [installation](docs/INSTALLATION.md) and
[required and optional dependencies](docs/SBOM.md). Report reproducible issues with synthetic inputs in the
[issue tracker](https://github.com/Ahmedseko/forestry-toolkit-core/issues).

### RustGIS and GeoLibre (experimental, in no plugin registry)

Build with `python scripts/package_rustgis.py` or `python scripts/package_geolibre.py`, then follow
[the RustGIS guide](hosts/rustgis/README.md) or [the GeoLibre guide](hosts/geolibre/README.md). Both have version 0.3.0.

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
[Technical evidence](docs/EVIDENCE.md) · [Security](SECURITY.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## Known limitations

* Experimental: check results in the field before you make decisions with them.
* Tree detection and road extraction have no field accuracy figure; dense or shaded crowns are undercounted.
* Biomass and carbon are estimates from published equations. Check the equation, the forest type and the factors
  before you report a number.
* The assistant can choose the wrong equation or forest type, or say more than it has seen. Check the method card.
* Which services and clients were tried for real is listed [above](#what-was-tried-with-real-services-012-candidate).

The full list is in [known limitations](docs/KNOWN_LIMITATIONS.md).

## Sponsor

If the toolkit helps your work, you can support it through [GitHub Sponsors](https://github.com/sponsors/Ahmedseko).

## Use of generative AI

Most of the code and documentation was written with AI assistants (Claude, Codex). Read
[AI_PROVENANCE.md](docs/AI_PROVENANCE.md), also before using this work in a grant application.

## Licence

GPL-3.0, see [LICENSE](LICENSE). Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
