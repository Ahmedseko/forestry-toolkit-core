# Changelog

## Unreleased

* Tree detection, crown delineation and canopy cover no longer count smooth surfaces such as turbid water or green
  paint as vegetation (images with pixels of 1 m or finer).
* The narrow panel no longer hides the MCP tab in dark themes.

## 0.1.1 (not released)

* Annotated Bandit false positives. No behaviour change.

## 0.1.0 (not released)

First experimental version.

* Keep previous local GeoTIFFs intact when cancelling tiled classification, indices, burn, cloud, slope and cut/fill work.
* Isolate the report test from Processing jobs in other tests. Reports still include all recent Processing jobs.
* Check the ZIP against the Git index and run the desktop check without the QGIS startup news feed.

* 71 Processing algorithms in 12 topics: forest inventory, tree and plantation, monitoring, remote sensing, fire,
  terrain and hydrology, drone mapping, roads, biomass and carbon, field data, quality control and digitizing,
  automation.
* Panel with search, favourites, recent tools, QGIS shortcuts and a crown measuring map tool.
* Optional local MCP server and assistant with permissions, approvals and an audit log.
* Optional own ONNX models for tree detection and road extraction.
* English and Indonesian.
* The repository is now `forestry-toolkit-core`; `core/` is tested to import without QGIS.
* Fixed: folded sections of the MCP tab no longer push the buttons out of sight or overlap; the stop button has its
  own row; dock tabs fit a narrow panel; number fields show two or three decimals.
