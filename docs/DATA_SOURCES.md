# Data sources and network services

The plugin downloads nothing on installation or at start. Only these features use the network, and only when you run
them.

| Feature | Service | What is sent | Terms |
| --- | --- | --- | --- |
| NASA FIRMS fire hotspots | `firms.modaps.eosdis.nasa.gov` | Your FIRMS map key, the area (bounding box), the satellite source and the dates | NASA open data; cite FIRMS. See <https://www.earthdata.nasa.gov/data/tools/firms/active-fire-data-attributes-descriptions> |
| Satellite image search (STAC) | the STAC API you enter | The area, the date range and the cloud limit | The terms of the service and of the images you download |
| Assistant (off by default) | the model service you choose | See [PRIVACY.md](PRIVACY.md) | The terms of that service |
| MCP server (off by default) | nothing leaves the computer by itself; your MCP client may send results to its own service | See [PRIVACY.md](PRIVACY.md) | The terms of your client |

Sample data in the tests is synthetic and made by the tests themselves. The repository contains no orthophotos,
inventory data or locations of real projects.

## Open data that works well with the tools

The plugin does not include or redistribute any of these. Check the current licence and cite the source.

| Data | Resolution | Licence and attribution | Notes |
| --- | --- | --- | --- |
| Sentinel-2 L2A (Copernicus) | 10, 20, 60 m | Free and open; "Contains modified Copernicus Sentinel data [year]" | Files from 25 January 2022 carry a +1000 offset; the index tools detect and correct it. Mask clouds first. |
| Landsat 8/9 Collection 2 Level 2 (USGS) | 30 m | Public domain; cite USGS | Scale 0.0000275, offset -0.2; detected by the index tools. |
| Sentinel-1 GRD (Copernicus) | about 10 m | As Sentinel-2 | Radar: works through cloud, but the optical indices do not apply. |
| Copernicus DEM GLO-30 | 30 m | Free with the licence text and attribution of the product | A surface model: it includes trees and buildings. |
| SRTM (NASA/USGS) | 30 m | Public domain | Measured in 2000; surface model. |
| ESA WorldCover 2020/2021 | 10 m | CC BY 4.0, "© ESA WorldCover project" | A map with its own errors; check on samples. |
| Dynamic World (Google, WRI) | 10 m | CC BY 4.0 | Per-scene probabilities; needs access through Google Earth Engine or a STAC mirror. |

A 30 m elevation model is too coarse to plan a single skid trail or road culvert; use a LiDAR or drone terrain model
for that.
