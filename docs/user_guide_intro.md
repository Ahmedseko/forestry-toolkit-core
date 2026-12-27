# User guide

Forestry Toolkit adds forest inventory, monitoring, remote sensing and mapping tools to QGIS. Every tool is a
Processing algorithm, so each one also works in batch mode, in the Graphical Modeler and with `qgis_process`.

## Open the panel

Click the **Forestry Toolkit** button in the toolbar. The **Tools** tab lists the tools by topic together with the
QGIS tools that belong to each topic. Type to search (English or Indonesian words), double-click to open a tool.
Recent and favourite tools are listed first. Hover over a tool or press **Help** in its window for the method, its
limits and its source. You find the same tools in the Processing Toolbox under **Forestry Toolkit**.

The **Assistant** and **MCP** tabs are optional and off until you set them up: see [AI_GUIDE.md](AI_GUIDE.md) and
[MCP_GUIDE.md](MCP_GUIDE.md). Language and optional packages are in **Settings > Options > Forestry Toolkit**.

## Before you use a result

* Set the CRS of your data. Areas and distances are computed in metres; with geographic coordinates the tools pick a
  suitable UTM zone and say so.
* Results from imagery are estimates. Check them on samples in the field or on the image, for example with
  **Assess detection accuracy** and **Assess road accuracy**, before you report numbers.
* Nothing changes your source layers unless the tool says so; results are new layers or files.
