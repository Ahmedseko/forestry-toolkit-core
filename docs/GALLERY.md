# Gallery

24 pictures of results of the QGIS plugin (0.1.2 candidate). Each shows real output on public or synthetic data.
They show what a tool produces, **not** how accurate it is: apart from the palm benchmark in
[benchmarks](BENCHMARKS.md) there is no ground truth, and nothing was checked in the field.

The ONNX model used for the palm pictures is the developer's own and is **not included** in the plugin.

## Tree and Plantation

### Oil palm block

<img src="gallery/oil-palm-block.png" width="720" alt="Oil palm block">

Counts oil palms on a plantation block: an ONNX detector run over overlapping windows, one point per palm.

* Algorithm: `treedetectiononnx`
* Settings, result and limits: WINDOW 40 m, confidence 0.25 (default); private model, not included. 301 palms. No reference labels.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a3ae08404026e79dabc1c72/0/6a3ae08404026e79dabc1c73.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Plantation rows

<img src="gallery/plantation-rows.png" width="720" alt="Plantation rows">

Fits planting rows to the detected palms and lists gaps as empty positions or possible missed trees.

* Algorithm: `treedetectiononnx + plantationrows`
* Settings, result and limits: palms at confidence 0.5, weaker detections at 0.25. 22 rows, 32 empty position candidates, 13 possible missed trees; not field-checked.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a3ae08404026e79dabc1c72/0/6a3ae08404026e79dabc1c73.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Oil palm model

<img src="gallery/oil-palm-model.png" width="720" alt="Oil palm model">

The same ONNX detector on a smaller crop.

* Algorithm: `treedetectiononnx`
* Settings, result and limits: WINDOW 40 m, confidence 0.25. 78 palms on a crop.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a3ae08404026e79dabc1c72/0/6a3ae08404026e79dabc1c73.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Oil palm colour

<img src="gallery/oil-palm-colour.png" width="720" alt="Oil palm colour">

Counts without a model: peaks of a greenness index, spaced by the crown diameter.

* Algorithm: `treedetection`
* Settings, result and limits: PROFILE 1, DIAMETER 6.5 m. 89 positions on the same crop.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a3ae08404026e79dabc1c72/0/6a3ae08404026e79dabc1c73.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Natural forest trees

<img src="gallery/natural-forest-trees.png" width="720" alt="Natural forest trees">

Crown tops in natural forest from greenness and texture peaks.

* Algorithm: `treedetection`
* Settings, result and limits: PROFILE 0 (forest). 229 crown tops, 10 of them in the open-water zone (floating plants). No ground truth.
* Source: NYenvironcom via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a4f023071e50037430d4d21/0/6a4f023071e50037430d4d22.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Canopy delineation

<img src="gallery/canopy-delineation.png" width="720" alt="Canopy delineation">

Grows a crown outline around each detected top.

* Algorithm: `crowndelineation`
* Settings, result and limits: KIND 0, from detected tops. 74 crowns; some outlines are circles at the largest radius. No ground truth.
* Source: NYenvironcom via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a4f023071e50037430d4d21/0/6a4f023071e50037430d4d22.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Tree vigour

<img src="gallery/tree-vigour.png" width="720" alt="Tree vigour">

Flags crowns that are clearly less green than their neighbours.

* Algorithm: `treevigour`
* Settings, result and limits: defaults. 4 of 75 crowns flagged. Colour screening, not a diagnosis.
* Source: NYenvironcom via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a4f023071e50037430d4d21/0/6a4f023071e50037430d4d22.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

## Forest Monitoring

### Forest change

<img src="gallery/forest-change.png" width="720" alt="Forest change">

Compares NDVI of two dates and keeps areas of loss and gain above a minimum size.

* Algorithm: `spectralindex + vegetationchange`
* Settings, result and limits: NDVI, LIMIT 0.25, MINIMUM 1 ha, cloud and water masked. Loss 176 ha, gain 209 ha. Includes crop seasons.
* Source: contains modified Copernicus Sentinel data (2019-07, 2025-07).
* Licence: Copernicus Sentinel data terms: free to reuse and redistribute with the notice [legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice).

### Canopy gaps

<img src="gallery/canopy-gaps.png" width="720" alt="Canopy gaps">

Maps openings in the canopy above a minimum area.

* Algorithm: `canopygaps`
* Settings, result and limits: KIND 1, MINIMUM 25 m2. 25 gaps, 14 of them mostly very dark (shadow or deep opening); marsh and water included.
* Source: NYenvironcom via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a4f023071e50037430d4d21/0/6a4f023071e50037430d4d22.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

### Land clearing

<img src="gallery/land-clearing.png" width="720" alt="Land clearing">

Marks bare and cleared ground on an RGB orthophoto.

* Algorithm: `landclearing`
* Settings, result and limits: defaults. 4.6 ha; sparse grey shrubs can be included.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a2e8a00b7907d73ba721a57/0/6a2e8a00b7907d73ba721a58.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

## Remote Sensing

### NDVI

<img src="gallery/ndvi.png" width="720" alt="NDVI">

Normalised difference vegetation index, (NIR - red) / (NIR + red), with clouds and water masked.

* Algorithm: `spectralindex`
* Settings, result and limits: NDVI, RED band 3 (B4), NIR band 4 (B8). Cloud and water masked.
* Source: contains modified Copernicus Sentinel data (2025-07).
* Licence: Copernicus Sentinel data terms: free to reuse and redistribute with the notice [legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice).

### Burn severity

<img src="gallery/burn-severity.png" width="720" alt="Burn severity">

Difference of the normalised burn ratio before and after a fire (dNBR), sorted into severity classes.

* Algorithm: `burnseverity`
* Settings, result and limits: KIND 0, NIR B8, SWIR2 B12, clouds masked, open water left out, no offset. 1954 ha classed as burned; no reference, shores can be false.
* Source: contains modified Copernicus Sentinel data (2021-06, 2021-10).
* Licence: Copernicus Sentinel data terms: free to reuse and redistribute with the notice [legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice).

### Cloud mask

<img src="gallery/cloud-mask.png" width="720" alt="Cloud mask">

Removes cloud and shadow pixels using the Sentinel-2 scene classification.

* Algorithm: `cloudmask`
* Settings, result and limits: KIND 0 (Sentinel-2 scene classification), default classes. 22.9 % of pixels masked.
* Source: contains modified Copernicus Sentinel data (2025-01).
* Licence: Copernicus Sentinel data terms: free to reuse and redistribute with the notice [legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice).

### Unsupervised classification

<img src="gallery/unsupervised-classification.png" width="720" alt="Unsupervised classification">

k-means clustering of pixel values; a person has to name the classes.

* Algorithm: `unsupervised`
* Settings, result and limits: CLASSES 5. Classes are not named.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a2e8a00b7907d73ba721a57/0/6a2e8a00b7907d73ba721a58.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

## Fire Monitoring

### Fire hotspots

<img src="gallery/fire-hotspots.png" width="720" alt="Fire hotspots">

Groups satellite fire detections that are close in space and time into events.

* Algorithm: `hotspotanalysis`
* Settings, result and limits: defaults, FIRMS NOAA-20 VIIRS 7 days. 750 detections, 154 events. Detections, not confirmed fires.
* Source: NASA FIRMS active fire data, 2026-12-21 to 2026-12-28, https://firms.modaps.eosdis.nasa.gov/active_fire/.
* Licence: NASA open data, full and open sharing; acknowledgment and disclaimer below.

## Terrain and Hydrology

### Slope classes

<img src="gallery/slope-classes.png" width="720" alt="Slope classes">

Slope from an elevation model, sorted into Indonesian forestry classes.

* Algorithm: `slopeclasses`
* Settings, result and limits: Indonesian forestry classes. Surface model: tree height included.
* Source: Copernicus DEM GLO-30 (notice below), https://registry.opendata.aws/copernicus-dem/.
* Licence: Copernicus DEM licence (distribution and adaptation allowed); notice below.

### Watershed

<img src="gallery/watershed.png" width="720" alt="Watershed">

Streams and catchments from flow accumulation on an elevation model.

* Algorithm: `watershed`
* Settings, result and limits: MIN_AREA 100 ha. 68 streams and catchments.
* Source: Copernicus DEM GLO-30 (notice below), https://registry.opendata.aws/copernicus-dem/.
* Licence: Copernicus DEM licence (distribution and adaptation allowed); notice below.

### Landforms

<img src="gallery/landforms.png" width="720" alt="Landforms">

Landform classes from topographic position at two radii (Weiss 2001).

* Algorithm: `landforms`
* Settings, result and limits: defaults (Weiss 2001). 10 classes.
* Source: Copernicus DEM GLO-30 (notice below), https://registry.opendata.aws/copernicus-dem/.
* Licence: Copernicus DEM licence (distribution and adaptation allowed); notice below.

## Drone Mapping

### Drone mission

<img src="gallery/drone-mission.png" width="720" alt="Drone mission">

Flight lines and photo count for a chosen height and overlap.

* Algorithm: `flightplan`
* Settings, result and limits: HEIGHT 100 m, overlap 80/70 %. 96 photos, 6.5 min; area drawn for the example. No obstacle, airspace or terrain check.
* Source: TOT via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6a2aaf460014edfa5429f8b5/0/6a2aaf460014edfa5429f8b6.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

## Road and Infrastructure

### Road extraction

<img src="gallery/road-extraction.png" width="720" alt="Road extraction">

Finds narrow lines that are less green than their surroundings.

* Algorithm: `roadextraction`
* Settings, result and limits: thin lines (KIND 3), defaults. 3 parts, 0.20 km; a gap in the track and one line over roofs. The bare-land default finds nothing here.
* Source: PMSMJ via OpenAerialMap, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), https://oin-hotosm-temp.s3.us-east-1.amazonaws.com/6aa7d5e59fe449d334855623/2/6aa7d5e59fe449d334855628.tif ; changes: cropped, resampled, analysis drawn on top.
* Licence: CC BY 4.0 (confirmed in the OpenAerialMap record of the image, 29 December 2026). Keep the provider name, the licence link and the note of changes.

## Forestry Inventory

### Forestry inventory

<img src="gallery/forestry-inventory.png" width="720" alt="Forestry inventory">

Imports a field table into a tree point layer and reports rejected rows.

* Algorithm: `importinventory`
* Settings, result and limits: CRS of the made-up grid. 141 imported, 3 rejected.
* Source: synthetic data made by a script.
* Licence: Made by this project; distributed with it under GPL-3.0.

## Biomass and Carbon

### Biomass carbon

<img src="gallery/biomass-carbon.png" width="720" alt="Biomass carbon">

Above-ground biomass and carbon per tree from published allometry (Chave et al. 2014).

* Algorithm: `treebiomass`
* Settings, result and limits: DBH and height, default wood density. 106.9 t C on 144 made-up trees.
* Source: synthetic data made by a script.
* Licence: Made by this project; distributed with it under GPL-3.0.

## Spatial Quality Control

### Spatial quality

<img src="gallery/spatial-quality.png" width="720" alt="Spatial quality">

Finds sliver polygons in a layer.

* Algorithm: `slivers`
* Settings, result and limits: defaults. 3 of 3 planted slivers found.
* Source: synthetic data made by a script.
* Licence: Made by this project; distributed with it under GPL-3.0.

## Field Data

### Field data

<img src="gallery/field-data.png" width="720" alt="Field data">

Turns a GPX file into a track layer with its length.

* Algorithm: `importgpx`
* Settings, result and limits: defaults. 240 fixes, 907 m.
* Source: synthetic data made by a script.
* Licence: Made by this project; distributed with it under GPL-3.0.

## Required notices

**Copernicus DEM GLO-30** (slope classes, watershed, landforms): produced using Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved. The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30.
[Licence](https://docs.sentinel-hub.com/api/latest/static/files/data/dem/resources/license/License-COPDEM-30.pdf).

**Copernicus Sentinel**: the pictures contain modified Copernicus Sentinel data of the years shown on each.
[Legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice).

**NASA FIRMS**: We acknowledge the use of data and/or imagery from NASA's Fire Information for Resource Management System (FIRMS) (https://earthdata.nasa.gov/firms), part of NASA's Earth Science Data and Information System (ESDIS). The data are provided "as is";
see the [disclaimer](https://www.earthdata.nasa.gov/data/projects/lance#ed-lance-disclaimer).

None of these organisations endorses this project.
