# Forestry Toolkit for RustGIS

Experimental. Three tools that run on your computer and need no QGIS:

* **Count Trees and Palms** puts one point on every crown in an RGB orthophoto.
* **Plantation Rows and Gaps** reads one point per tree and draws the planting rows and the empty positions in them.
* **Extract Narrow Tracks** draws draft centre lines of narrow unpaved tracks (about 3 to 8 m) from an RGB
  orthophoto.

## Install

Needs RustGIS 0.13.0 or newer on the desktop (not the web app), and internet for the first install only.

1. Build the package: `python scripts/package_rustgis.py` writes `dist/forestry-toolkit-<version>.rgplugin`.
2. In RustGIS: **Plugins > Install From File**, choose the package, read the warning, **Install**.
3. RustGIS downloads Python 3.12 and the libraries in [requirements.txt](requirements.txt) (about 350 MB). Wait for
   *Python environment ready* in the Plugin Manager.

RustGIS marks the plugin **Not sandboxed**: like every plugin that is a program, it could do anything you can. This one
reads the point layer or the GeoTIFF you choose, returns layers, writes no file and opens no network connection.

From the command line:

```powershell
rustgis-cli plugins install forestry-toolkit-0.3.0.rgplugin
rustgis-cli run --cmd 'gp.run={"tool":"plugin:forestry-toolkit/narrow-tracks","params":{"image":"C:/path/ortho.tif"}}'
```

## Count Trees and Palms

**Analyze > Tools > Forestry Toolkit > Count Trees and Palms**

| Field | Meaning |
| --- | --- |
| RGB orthophoto (GeoTIFF) | a north-up GeoTIFF with a coordinate reference system; bands 1 to 3 are red, green, blue |
| Type of stand | natural forest, or oil palm and other regular plantation |
| Typical crown diameter | metres; empty uses 10 (forest) or 6.5 (palm). Measure a few crowns first: it matters most |
| Smaller crowns | a second diameter, for young and old trees together |
| Minimum greenness, peak strength | empty uses the values of the stand type |

The layer *Trees* has `tree_id`, `crown_r_m`, `score` and `method`, as the QGIS tool; it can go straight into
*Plantation Rows and Gaps*. It is a draft count: grass and shrubs can look like trees, and grey or yellow crowns are
missed. Its accuracy depends on the image and has to be checked against your own reference trees. Not ported: areas to
skip, skipping blurred parts, ONNX models and canopy height models.

Labels, messages and layer names follow the language of RustGIS (English and Indonesian).

## Plantation Rows and Gaps

**Analyze > Tools > Forestry Toolkit > Plantation Rows and Gaps**

| Field | Meaning |
| --- | --- |
| Tree positions | a point layer, one point per tree; with a selection only the selected trees are read |
| Row direction | degrees from north; empty takes the direction with the closest spacing |
| Largest gap in a row | default 2 trees; a wider opening ends the row |
| Shortest row | default 3 trees |

The layers *Planting rows* (`row_id`, `trees`, `missing`, `length_m`, `azimuth`) and *Missing trees* and the table
*Planting summary* carry the same fields as the QGIS tool. Positions are worked out in the UTM zone of the layer's
centre. Empty positions are candidates: check them in the field. Not ported: planting blocks and weaker detections.

```powershell
rustgis-cli run --data palms.geojson --cmd 'gp.run={"tool":"plugin:forestry-toolkit/plantation-rows","params":{"trees":"palms"}}'
```

## Extract Narrow Tracks

**Analyze > Tools > Forestry Toolkit > Extract Narrow Tracks**

| Field | Meaning |
| --- | --- |
| RGB orthophoto (GeoTIFF) | a north-up GeoTIFF with a coordinate reference system; bands 1 to 3 are red, green, blue |
| Smallest contrast of a thin line | default 10; higher gives fewer lines |

The layer *Narrow tracks* has `road_id` and `length_m`. It is a draft: check every line against the image. Wide roads
and tracks under a closed canopy are not found.

## Messages

| Message | What to do |
| --- | --- |
| The system cannot find the path specified | the file does not exist |
| not recognized as being in a supported file format | choose a GeoTIFF |
| The image has no coordinate reference system | assign one first |
| This raster is rotated | warp it to a north-up grid |
| The plugin's calls fail and ask to prepare it | Plugin Manager > **Prepare** (needs internet) |

## Disable and remove

**Plugins > Plugin Manager**: clear **Enabled** to switch it off and tick it to load it again; **Uninstall** removes
the plugin and its Python environment. The shared `uv` and Python downloads stay in the plugins folder.

## Publishing (not done)

The registry [opengeos/rustgis-plugins](https://github.com/opengeos/rustgis-plugins), as read on 29 December 2026:

* The package is attached to a release of the plugin's own repository.
* A pull request adds `registry/forestry-toolkit.json` with the release URL, the SHA-256 and categories.
* A process plugin is reviewed with all its code and requirements, and listed as *Not sandboxed*, desktop and command
  line only.
* Packages never change once published; a change needs a new version.

A release and a submission need the maintainer's approval.
