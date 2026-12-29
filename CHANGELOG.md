# Changelog

## 0.1.2 (candidate, not released)

* Assistant: conversation view with streamed Markdown answers, tool cards, result cards for new layers, New chat,
  chat history on your computer, provider and model on the panel, and a token count.
* Permissions: modes Read only (default), Ask before execution, Trusted project and Agent mode; "Allow for this
  session", "Always allow in this project" and "Always allow this tool"; a list to revoke them. Shared by the assistant
  and MCP clients, separate per client and project.
* A service elsewhere and every MCP client count as remote: fewer choices can be remembered, and Trusted project does
  not send results by itself. The list of permissions can change a choice, also to Never.
* Result cards also for rasters, tables, written files and reports. Forestry results show method and assumptions.
* The model cannot swap a method unnoticed: a value that decides a number, or a changed method, is asked about.
* Coordinate systems, areas, slopes, value ranges and field units are checked before a run.
* Fewer tokens: tool definitions on demand (not for Claude), shorter results and limits on steps and tokens.
* AI clients can no longer pass a distance in metres to a QGIS algorithm on a longitude/latitude layer, where it would
  mean degrees.
* Tree detection, crown delineation and canopy cover no longer count smooth surfaces such as turbid water or green
  paint as vegetation (images with pixels of 1 m or finer).
* Burn severity leaves out open water (satellite input with a green band; can be switched off), and can take off the
  change that an unburned area shows (dNBR offset).
* Vegetation change can take off the change that an unchanged area shows, and warns when the whole map shifted.
* Plantation rows marks a gap as a possible missed tree when a weaker detection lies there.
* Road extraction has a fourth method for narrow tracks: thin lines that are less green than both sides (Steger
  1998). The default method is unchanged.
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
