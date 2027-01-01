# Changelog

## 0.1.2 Experimental

Uploaded to the QGIS Plugin Repository on 1 January 2027; **waits for approval**. The same file is the
[GitHub pre-release v0.1.2](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2). The
[pre-release v0.1.2-experimental](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2-experimental) of
29 December 2026 is an **earlier build** of 0.1.2: its plugin code differs from this one.

Changes after that pre-release, from the interface reviews of 1 January 2027:

* Fixed: "Forestry style for a layer" crashed QGIS when a raster was active. Its field inputs are now expressions.
* Fixed: the keys + and * on the list of tools raised a Python error.
* Fixed: in the settings, Tab no longer gets stuck in the box with the other folders, and the links to get an API key
  can be reached with the keyboard.
* Fixed: "Preview repaired geometry" gave enormous percentages when the original has no area or length.
* A permission question now says in plain words who asks, where it goes, what it changes and what is sent, with the
  exact text under "Technical details". All choices are shown; those not available say why, each with its own reason.
  The Permission Manager is one click away and can reset everything.
* Changed: confirming a scientific method is separate from allowing the tool to run. The first question offers
  "session" and "project" for running; before, only "once". A run with the same method, values and input layers as the
  confirmed one is not asked about again. Web services, editing, deleting and sending rows or pictures are asked every
  time, as before.
* Assistant: a caption on your messages, words beside the icons of results when there is room, example questions also
  before a service is chosen, and a coloured status that shows waiting, writing, running, done, failed or stopped.
* A client is told folder names, not full paths, and a shortened Windows user folder no longer gets through.
* Result layers have column headings with units (field names unchanged). The help of each tool starts with what you
  need and what you get.
* MCP tab: state, Pause, Stop all work and the Permission Manager stay in sight; Read only shows "Blocked".
* Assistant: clearer status, result cards with layer details, date and time in the history, and a layout that fits a
  narrow panel. Easier to see findings on the map, and readable links and secondary text on dark themes.

In the pre-release:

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
* Earlier results sent to a service in OpenAI format keep options, values and units when they are shortened. Before,
  the model could pick a wrong equation number later in a chat.
* Method and values in results are shorter, with the unit in each name.
* In Read only mode the model is told that it cannot run a tool, instead of offering to.
* The list of permissions says which choices are only held in memory and which are kept in the profile.
* Single letters written as formulas are shown as text, and the model is told that it does not see exported maps.
* The method of a calculation is confirmed by you before its first use in a chat, also when it keeps the defaults.
  Sample plot design, slope classes, erosion risk and tree detection are now among the tools that ask.
* MCP: a client that cancels a request (`notifications/cancelled`) now withdraws the waiting question and stops the
  work. Before, only closing the connection did.
* RustGIS plugin 0.3.0: tree and palm counting, Indonesian messages and layer names. GeoLibre plugin 0.3.0: tree volume with basal area, and log volume.
  The detector and the volume formulas moved to `core/crowns.py` and `core/volume.py`; results in QGIS are unchanged.
* MCP: the `geometry` argument of two tools declares its types (object or text), so that strict clients accept the
  tools. A value of another type is refused before you are asked.

### Tried with real services, with a stand-in, or not at all

* **Real:** Google Gemini API, free tier, `models/gemini-3.5-flash-lite`, QGIS 3.44.5, made-up data.
* **Stand-in service only:** Claude API, OpenAI API, other services in OpenAI format, Ollama, LM Studio. No
  compatibility is promised for them.
* **MCP:** Claude Code was tried once with the code of 0.1.1. Version 0.1.2 was tried with the command line of the MCP
  Inspector 2.21.0 (HTTP and stdio bridge) and, for cancelling, with the official TypeScript client.
* **Not tested:** Claude Desktop, Codex, real local models, NASA FIRMS, macOS, GPU inference.

### Known limitations of this candidate

* The assistant can choose the wrong equation or forest type (for example "wet" for a moist forest), leave out values
  of single blocks in its answer, or describe more than it has seen. The method card shows what was really used.
* Chave et al. 2014 without height follows the published equation; the authors' R package BIOMASS uses a refitted one
  (about -7 % to +12 % different, see [known limitations](docs/KNOWN_LIMITATIONS.md)).
* Some below-ground ratios (IPCC 2019) and the oil palm equation (Migolet 2020) were confirmed only from secondary
  copies. See [known limitations](docs/KNOWN_LIMITATIONS.md).

## 0.1.1 Experimental

[Published on the QGIS Plugin Repository](https://plugins.qgis.org/plugins/forestry_toolkit/) (plugin ID 7676, uploaded 27 December 2026).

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
