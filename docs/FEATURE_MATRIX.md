# Feature matrix

State on 29 December 2026 (0.1.2 candidate). **Tested** means automated tests with synthetic data on QGIS 3.40, 3.44 and
4.4 (Windows, and Linux in CI). It does not mean checked in the field. **QGIS** means a tool that QGIS or GDAL already has; the panel lists it in the
topic. Tool ids are `forestry:<id>`; see [USER_GUIDE.md](USER_GUIDE.md).

| Topic | Feature | State | Where |
| --- | --- | --- | --- |
| Inventory | Field form, import of Excel/CSV with column mapping, UTM or lat/lon with checks | Tested | `inventorytemplate`, `importinventory` |
| | Data checks: missing values, duplicates, implausible DBH/height, spelling of species | Tested | `inventorycheck` |
| | Tree numbering, DBH/height, basal area, volume (form factor or equation), log volume (Smalian, Huber, Newton, Brereton) | Tested | `treenumbering`, `treevolume`, `logvolume` |
| | Stand table, per hectare values, species and diameter distribution, sampling error, stratified sampling | Tested | `standtable` |
| | Circular and rectangular sample plots, systematic and random layout, cruising grid | Tested | `sampleplots`, `cruisinggrid` |
| | Export to Excel, CSV, GeoPackage, GeoJSON, Shapefile, KML, FlatGeobuf, GPX | Tested / QGIS | `exportlayers`, `exportgpx`, QGIS |
| Tree and plantation | Trees from RGB orthophoto (natural forest, oil palm, own settings), from a canopy height model, from your ONNX model | Tested (accuracy: see [BENCHMARKS.md](BENCHMARKS.md)) | `treedetection`, `treedetectionchm`, `treedetectiononnx` |
| | Crown delineation, crown measuring on the map, canopy cover and gaps | Tested | `crowndelineation`, panel, `canopycover`, `canopygaps` |
| | Plantation rows and missing trees, spacing and density, weak trees | Tested | `plantationrows`, `treespacing`, `treevigour` |
| | Accuracy against ground truth (precision, recall, F1, count error) | Tested; no polygon IoU | `detectionaccuracy` |
| Monitoring | Land clearing and bare land, forest and area change between dates, vegetation change, new and lost trees | Tested | `landclearing`, `areachange`, `vegetationchange`, `treechange` |
| | Land cover change table, fragmentation and edge | Tested | `landcoverchange`, `fragmentation` |
| | Time series over many dates | Not included | run the pairs one by one |
| Remote sensing | NDVI, NDWI, MNDWI, EVI, SAVI, GNDVI, NBR, ExG, dNBR with severity classes | Tested | `spectralindex`, `burnseverity` |
| | Cloud and shadow mask (Sentinel-2 SCL, Landsat QA), supervised and k-means classification | Tested | `cloudmask`, `supervised`, `unsupervised` |
| | Raster calculator, clip, resample, reproject, mosaic, zonal statistics, COG | QGIS / GDAL | panel shortcuts |
| | STAC search (Sentinel-2, Landsat, Sentinel-1, Copernicus DEM, ...) | Tested with a fake server only | `stacsearch` |
| Fire | Hotspots from NASA FIRMS with date, satellite and confidence filters | Tested with a fake server only | `firmshotspots` |
| | Events, clustering, days, distance to forest boundary, areas hit, report | Tested | `hotspotanalysis`; heatmap: QGIS |
| Terrain and hydrology | Slope classes, landforms (TPI), watershed, flow, streams, profiles, cut and fill | Tested | `slopeclasses`, `landforms`, `watershed`, `elevationprofile`, `cutfill` |
| | River buffers and conflicts, erosion screening (RUSLE), road suitability | Tested; screening only | `riparianbuffer`, `erosionrisk`, `roadsuitability` |
| | Aspect, hillshade, contours, ruggedness, viewshed | QGIS / GDAL | panel shortcuts |
| Drone | Mapping flights over an area or along a line, GSD, overlaps, battery splitting, KML/KMZ, GPX, Litchi CSV, DJI WPML | Tested against the file formats, not flown | `flightplan`, `corridorplan` |
| | Photo footprints and coverage check | Tested | `photofootprints`, `surveycoverage` |
| Roads | Road lines from imagery or a mask (colour or ONNX), network check, density, crossings, least-cost route, accuracy | Tested | `roadextraction`, `networkcheck`, `roaddensity`, `streamcrossings`, `leastcostroute`, `roadaccuracy` |
| Biomass and carbon | Above and below ground biomass, carbon, CO2e from DBH (published equations) or volume (BEF), per area, change | Tested; see assumptions in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) | `treebiomass`, `volumebiomass`, `carbonstock`, `carbonchange` |
| | Protected areas, riparian and restoration monitoring | QGIS overlay and the change tools | |
| Field data | Geotagged photos | QGIS | `native:importphotos` |
| | Coordinates printed on photos (OCR) with photo popup | Tested; needs Tesseract | `photoocr` |
| | GPX import and check, GPX export, coordinate fields, GeoPackage field database for QField and Mergin Maps | Tested; not tried in those apps | `importgpx`, `exportgpx`, `coordinatefields`, `fielddatabase` |
| Quality and digitizing | Geometry, duplicates, attributes, outliers, slivers, overlaps, gaps, dangles; repair preview | Tested | `layercheck`, `slivers`, `overlapsgaps`, `nodecheck`, `repairpreview` |
| | Control points for scans, tracing of scanned plans, traverse from bearings | Tested | `scancalibrate`, `scanvectorize`, `traversepolygon` |
| Automation | Batch, Model Designer, saved parameters, history (AI runs included) | QGIS / Tested | Processing |
| | Favourites and recent tools, searchable panel, layer styles, batch export, project report with provenance | Tested | panel, `layerstyle`, `exportlayers`, `projectreport` |
| Interface | English and Indonesian, light and dark, Qt 5 and Qt 6 | Tested; see [TESTING.md](TESTING.md) | |
| Assistant | Claude, OpenAI, Gemini, Ollama, LM Studio, OpenAI-compatible; approvals, token counts | Experimental: Gemini tried for real, others stand-in only | [AI_GUIDE.md](AI_GUIDE.md) |
| MCP | 41 tools, permissions, approvals, audit log, stdio bridge | Experimental: Claude Code once on 0.1.1; MCP Inspector on 0.1.2 | [MCP_GUIDE.md](MCP_GUIDE.md) |

## Other hosts

Only these tools exist outside QGIS. Both plugins are experimental and in no plugin registry.

| Tool | RustGIS 0.3.0 (app 0.13.0) | GeoLibre 0.3.0 (app 3.16.0) |
| --- | --- | --- |
| Tree and palm counting from RGB | yes; no skip areas, blur filter, ONNX or height model | no |
| Plantation rows and gaps | yes; no planting blocks or weaker detections | no |
| Narrow tracks | yes | no |
| Biomass and carbon from DBH or volume | no | yes; no per-area carbon or own equation |
| Tree volume, basal area, log volume | no | yes |
| English and Indonesian | yes (two "too few trees" messages stay English) | yes |

## Compared with the reference projects

The features of Forestry Toolkit for ArcGIS Pro and LandTree Analyzer were rebuilt on QGIS Processing (no ArcPy, no
code of LandTree Analyzer copied). Faults found in the references and not repeated here:

* FIRMS requests asked for 10 days at once although the service allows 5; an error message with a comma was read as
  "no hotspots"; most MODIS detections were classed as nominal confidence; values were dropped silently; dates were
  not handled as UTC and duplicates were kept.
* The inventory template's sample tree was imported as real data; a BEF made for yearly increment and an outdated
  root ratio were used; the biomass column included roots although the help said above ground; text or whole numbers
  as volume were skipped; fields were written into the user's source layer; there were no per-hectare values; the
  cruising grid was in map units; CO2 used 3.667 instead of 44/12.

The ONNX models of the references are not included, see [MODEL_LICENSES.md](MODEL_LICENSES.md).
