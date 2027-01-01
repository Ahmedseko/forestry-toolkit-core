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

## Tools

* [Forest Monitoring](#forest-monitoring) (8)
* [Remote Sensing](#remote-sensing) (6)
* [Biomass and Carbon](#biomass-and-carbon) (4)
* [Field Data](#field-data) (5)
* [Drone Mapping](#drone-mapping) (4)
* [Tree and Plantation](#tree-and-plantation) (8)
* [Forestry Inventory](#forestry-inventory) (9)
* [Terrain and Hydrology](#terrain-and-hydrology) (8)
* [Workflow Automation](#workflow-automation) (3)
* [Fire Monitoring](#fire-monitoring) (2)
* [Spatial Quality Control](#spatial-quality-control) (8)
* [Road and Infrastructure](#road-and-infrastructure) (6)

## Forest Monitoring

<a id="canopycover"></a>

### Canopy cover

`forestry:canopycover`

Calculates how much of each stand, plot or grid cell lies under tree crowns, in percent, from a canopy height model or an RGB orthophoto.

With a height model, canopy is everything higher than 5 m, the tree height of the FAO forest definition (Global Forest Resources Assessment 2020). With an RGB image it is everything greener than a limit, so shrubs, grass and crops count as canopy too.

data_pct tells how much of the polygon the raster covers. Do not use the cover of a polygon where it is low.

Inputs:

* Canopy height model or orthophoto (RGB)
* Raster type
* Lowest height of the canopy (m)
* Stands or plots (optional)
* Size of the grid cells (m)
* Greenness limit for an RGB image (ExG, 0-255 scale) (advanced)
* Working pixel size (m) (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Canopy map
* Canopy cover

<a id="areachange"></a>

### Compare areas of two dates

`forestry:areachange`

Compares two polygon layers of the same place, for example clearings, forest or land use of two years, and draws what was gained, lost and unchanged, with the areas in a table.

With a class field in both layers, every class is compared on its own: land that changed from forest to oil palm is lost for one class and gained for the other. For a full 'from - to' table of rasters use 'Land cover change'.

Areas are measured on the ellipsoid. Polygons of one class that overlap are counted once.

Limits: borders that were digitised twice never match exactly and give thin strips of gain and loss. Sort the result by area to find them.

Inputs:

* Areas of the first date
* Class field of the first date (optional)
* Areas of the second date
* Class field of the second date (optional)

Results:

* Area changes
* Area change table

<a id="treechange"></a>

### Compare trees of two dates

`forestry:treechange`

Matches the trees of two surveys and marks them as lost, new or unchanged. An unchanged tree also gets the distance between its two positions.

Method: one tree of the first date belongs to at most one of the second, and the closest pairs are matched first.

Limits: a tree that a detector misses on one date looks lost or new. Check the accuracy of both detections before you report a loss. The log shows how far the two surveys are shifted against each other: when that is close to the matching distance, align the images first.

Inputs:

* Trees of the first date
* Trees of the second date
* Largest distance between two positions of one tree (m)
* Area that both surveys cover (optional)

Results:

* Tree changes

<a id="landclearing"></a>

### Detect cleared and bare land

`forestry:landclearing`

Draws cleared and bare land in an RGB orthophoto as polygons with their area. Works offline and needs no model or GPU.

Method: land is bare where the excess green index (2G - R - B), averaged over a few metres, is low, unless the colour is that of water (dark, and at least as blue as red). Narrow strips are dropped, narrow gaps are closed, and the outline is smoothed like one that is drawn by hand.

The settings were tuned on one site in Indonesia with images of 1 m, so finer images are averaged to 1 m. They are not made for satellite images with pixels of several metres.

Limits: the tool only sees colour. Roads, roofs, dry grass, burnt land and leafless trees also look bare, and a clearing that is green again is not found. Compare the result with the image before you use an area. To see what is new, compare two dates with 'Compare areas of two dates'.

Inputs:

* Orthophoto (RGB)
* Greenness limit (ExG, 0-255 scale)
* Smallest area to keep (m²)
* Known areas to skip (optional)
* Only next to the known areas: up to (m) (optional)
* Fill holes up to (m²) (advanced)
* Only fresh soil: minimum brightness (0-255) (optional) (advanced)
* Drop strips narrower than (m) (advanced)
* Close gaps narrower than (m) (advanced)
* Working pixel size (m) (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Cleared land

<a id="canopygaps"></a>

### Find canopy gaps

`forestry:canopygaps`

Finds openings in the canopy, from a canopy height model or an RGB orthophoto, and draws them with their size and their share of the mapped area.

In a height model a gap is lower than 2 m, the definition of Brokaw 1982 (Biotropica 14, 158-160). The size limits keep out single pixels between crowns and large open land, which is not a gap in a forest.

In an RGB image a gap is a place without green. Gaps with shrubs, grass or young trees are green and are missed, and deep shadow can look like a gap: use a height model when you have one.

A gap that reaches the border of the raster counts with the part that is visible.

Inputs:

* Canopy height model or orthophoto (RGB)
* Raster type
* Gaps are lower than (m)
* Smallest gap (m²)
* Largest gap (m²)
* Study area (optional)
* Greenness limit for an RGB image (ExG, 0-255 scale) (advanced)
* Working pixel size (m) (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Canopy gaps

<a id="fragmentation"></a>

### Forest fragmentation

`forestry:fragmentation`

Measures how a forest is broken up: number and size of its patches, core forest, edge density and the distance between patches. Draws the forest as core, edge (outside of a patch), perforation (around an opening inside a patch) and islet (a patch without core).

Input: a raster where every value above 0 is forest and open land is 0, or forest polygons. Missing data and the border of the map do not count as edge.

Metrics as in FRAGSTATS (McGarigal and Marks 1995), with patches that also connect diagonally. The map classes simplify those of Vogt et al. 2007, Landscape Ecology 22, 171-177: narrow connections between two patches count as edge.

Limits: all numbers depend on cell size, so compare dates and places only with the same cell size and edge depth. Edge length follows the sides of the cells and is longer than a smooth line. How far an edge reaches into the forest differs between species and climates; 100 m is a common choice, not a rule.

Inputs:

* Forest (raster with values above 0, or polygons)
* Edge depth (m)
* Cell size (m)
* Study area (optional)

Results:

* Forest pattern
* Report

<a id="landcoverchange"></a>

### Land cover change

`forestry:landcoverchange`

Compares two class rasters of the same place and reports which class became which: a transition table in hectares, a map with one value for each kind of change, and the gains and losses of every class.

Class names and colours come from the legend of the layers when they are drawn with 'Paletted/Unique values'. On the map, a change has the colour of the new class. Rasters of different pixel size are brought to the coarser one, where the most frequent class wins.

Limits: errors of both maps add up. With two maps that are 85 % correct, much of a small change can be error, so check a sample of the changes on images before you report them.

Inputs:

* Land cover of the first date
* Land cover of the second date
* Band of the first raster (advanced)
* Band of the second raster (advanced)

Results:

* Land cover change
* Land cover change table
* Report

<a id="vegetationchange"></a>

### Vegetation change between two rasters

`forestry:vegetationchange`

Subtracts a vegetation index of the first date from that of the second and draws where it fell (loss) or rose (gain) by more than a limit. Works with NDVI, EVI, ExG, canopy height and any other raster of continuous values. Rasters of different pixel size or coordinate system are brought to the coarser one.

The limit is a fixed difference or a number of standard deviations around the mean difference (Singh 1989, International Journal of Remote Sensing 10, 989-1003). The second way also removes a general change of light, but it always finds some change, even where nothing happened.

Limits: season, haze, shadow and a different sensor change an index too. Use images of the same season, mask clouds and their shadows first ('Mask clouds and shadows'), and check the limit on places you know: 0.2 is a value to start with for NDVI, not a standard. To take off a shift of season or light, draw an area that certainly did not change.

Inputs:

* Index raster of the first date
* Index raster of the second date
* Smallest change that counts (index units)
* Or: standard deviations from the mean change (optional)
* Smallest polygon (m²)
* Band of the first raster (advanced)
* Band of the second raster (advanced)
* Working pixel size (m) (advanced)
* Area that did not change (optional)

Results:

* Vegetation change
* Vegetation change areas
* Report

## Remote Sensing

<a id="burnseverity"></a>

### Burn severity (dNBR)

`forestry:burnseverity`

Compares an image from before a fire with one from after it, and maps how strongly the vegetation burned.

Method: NBR = (NIR - SWIR2) / (NIR + SWIR2) and dNBR = NBR before - NBR after. Classes of Key and Benson (2006), also used by USGS: from 0.10 low, 0.27 moderate-low, 0.44 moderate-high and 0.66 high severity; below -0.10 regrowth. Values below -0.55 or above 1.35 are marked as not plausible. The second band of the dNBR raster is RBR = dNBR / (NBR before + 1.001) (Parks 2014), which suits thin vegetation better.

Use images of the same sensor and season, mask the clouds in both, and clip them to the surroundings of the fire: harvest, ploughing, floods and drought lower NBR as well. Open water is left out, because a shore that dries out looks like a burn. Draw an area that certainly did not burn, of the same kind of vegetation, to take the change of season and weather off the whole map.

Limits: the class limits are example values from forest fires in the western United States. They shift with the vegetation, the soil and the time since the fire, so check them in the field before you report burned areas.

Inputs:

* Before the fire
* After the fire
* Input
* Bands of the image
* Values of the image
* Near infrared band (optional) (advanced)
* Short-wave infrared band, 2.2 µm (optional) (advanced)
* Green band (optional) (advanced)
* Leave out open water
* Area that did not burn (optional)

Results:

* Burn severity
* dNBR and RBR
* Area per severity class
* Report

<a id="supervised"></a>

### Land cover classes from training areas

`forestry:supervised`

Classifies an image with polygons that you draw as examples of each land cover, and tests the result.

Draw at least three polygons per class, spread over the image, each on one uniform kind of ground. Some of the polygons are kept out of the training and used for the test: whole polygons, because pixels next to each other are alike and would make the test look too good.

Method: Gaussian maximum likelihood with equal chances for all classes. A class with fewer than 10 training pixels per band is assigned by the smallest (Mahalanobis) distance instead. The report has the confusion matrix, the overall, user's and producer's accuracy and kappa (Congalton 1991).

Limits: every pixel gets a class, also land covers without training polygons. The accuracy is only valid for places like your polygons; for a whole map, check randomly placed points (Olofsson 2014).

Inputs:

* Image
* Training polygons
* Field with the class
* Polygons kept for the test (%)
* Bands to use (optional) (advanced)

Results:

* Land cover classes
* Report

<a id="unsupervised"></a>

### Land cover classes without training (k-means)

`forestry:unsupervised`

Groups the pixels of an image into classes of similar colour. Use it for a first look at an area, or to find out which kinds of land cover can be told apart.

Method: k-means with k-means++ starts on 50 000 random pixels; the bands are standardised, so that a bright band does not count more than the others. The same image always gives the same classes. Class 1 is the darkest.

Limits: the classes have no meaning until you compare them with the image or the field. One land cover can fall into several classes (sunny and shady slopes), and one class can hold several land covers. Choose more classes than you need and merge them afterwards.

Inputs:

* Image
* Number of classes
* Bands to use (optional) (advanced)

Results:

* Land cover classes

<a id="cloudmask"></a>

### Mask clouds and shadows

`forestry:cloudmask`

Sets clouds, cloud shadows and unusable pixels of a satellite image to NoData. It uses the quality layer that comes with the image: SCL of Sentinel-2 L2A or QA_PIXEL of Landsat Collection 2. The quality layer may have another pixel size, such as 20 m for an image of 10 m.

Clouds are the SCL classes 8 and 9, or the QA_PIXEL bits 3 and 1 (rim of a cloud); shadows are class 3 or bit 4; thin clouds are class 10 or bit 2; snow is class 11 or bit 5. Pixels without data and defective pixels always go.

Limits: both layers miss some thin clouds and shadows, and they sometimes take bright roofs or sand for clouds. Compare the result with the image.

Inputs:

* Image
* Quality layer
* Type of quality layer
* Classes to remove

Results:

* Image without clouds

<a id="stacsearch"></a>

### Search satellite images (STAC)

`forestry:stacsearch`

Searches a public catalogue for satellite images, elevation or land cover of an area. The result is the outline of every image with its date, cloud cover and links to its files. Nothing is downloaded: QGIS reads only the part of a file that it needs.

Needs internet. The search area, the dates and the cloud limit go to the service you choose: Earth Search of Element 84 or the Planetary Computer of Microsoft. Neither needs an account.

The field 'assets' has all links as JSON. The expression from_json("assets")['red'] gives the link of one band: paste it as source in Layer > Add Layer > Add Raster Layer. Save the result as GeoPackage, because a Shapefile cuts the links.

Earth Search has removed the offset of 1000 from new Sentinel-2 images, the Planetary Computer has not. 'Spectral indices' detects this. Links that start with /vsis3/ need an Amazon account or extra GDAL settings: use the Planetary Computer for such images.

Show the text in the field 'credit' wherever you use an image.

Inputs:

* Search area
* Images
* Service
* First day (UTC) (optional)
* Last day (UTC) (optional)
* Highest cloud cover (%)
* Largest number of images
* Address of another STAC service (optional) (advanced)
* Id of another collection (optional) (advanced)

Results:

* Satellite images

<a id="spectralindex"></a>

### Spectral indices

`forestry:spectralindex`

Calculates one or more indices of a satellite or drone image, one band per index.

R, G, B, NIR, SWIR1 and SWIR2 are reflectance:
NDVI = (NIR - R) / (NIR + R), Rouse 1974
GNDVI = (NIR - G) / (NIR + G), Gitelson 1996
EVI = 2.5 (NIR - R) / (NIR + 6 R - 7.5 B + 1), Huete 2002
EVI2 = 2.5 (NIR - R) / (NIR + 2.4 R + 1), Jiang 2008
SAVI = 1.5 (NIR - R) / (NIR + R + 0.5), Huete 1988
NDWI = (G - NIR) / (G + NIR), McFeeters 1996
NDMI = (NIR - SWIR1) / (NIR + SWIR1), Wilson and Sader 2002 after Gao 1996
MNDWI = (G - SWIR1) / (G + SWIR1), Xu 2006
NBR = (NIR - SWIR2) / (NIR + SWIR2), Key and Benson 2006
ExG = (2 G - R - B) / (R + G + B), Woebbecke 1995
VARI = (G - R) / (G + R - B), Gitelson 2002

Sentinel-2 files since 25 January 2022 contain an offset of 1000 and Landsat Collection 2 has its own scale and offset. Without them every index is wrong, so the tool looks at the values and corrects them. Reflectance below zero counts as zero. EVI, EVI2 and SAVI make no sense for plain RGB numbers.

Clouds and shadows have an index too: remove them first with 'Mask clouds and shadows'.

Inputs:

* Image
* Indices
* Bands of the image
* Values of the image
* Blue band (optional) (advanced)
* Green band (optional) (advanced)
* Red band (optional) (advanced)
* Near infrared band (optional) (advanced)
* Short-wave infrared band, 1.6 µm (optional) (advanced)
* Short-wave infrared band, 2.2 µm (optional) (advanced)

Results:

* Spectral indices

## Biomass and Carbon

<a id="carbonchange"></a>

### Carbon change between two dates

`forestry:carbonchange`

Compares the carbon stock of the same polygons at two dates and gives the change per hectare, per polygon and per year, also in t CO2 equivalent (carbon x 44/12). Polygons are matched by their ID.

Method: stock difference, (stock 2 - stock 1) / years (IPCC 2006, volume 4, chapter 2, equation 2.5). Both stocks apply to the area of the first date; the log names polygons whose area differs by more than 1 %.

A positive value is uptake from the atmosphere, a negative value a loss. National reports to the UNFCCC use the opposite sign.

Limits: use the same plots, equations and settings at both dates, otherwise you measure the change of method. A change smaller than the sampling errors of the two stocks proves nothing. Dead wood, litter, soil and wood products are not included.

The result is a screening estimate, not a carbon certification: a project that reports or sells carbon must follow the methodology of its standard, with its own sampling, equations and verification.

Inputs:

* Carbon stock at the first date
* ID field, first date
* Carbon field, first date (t/ha)
* Carbon stock at the second date
* ID field, second date
* Carbon field, second date (t/ha)
* Years between the dates

Results:

* Carbon change

<a id="carbonstock"></a>

### Carbon stock per area

`forestry:carbonstock`

Adds up the carbon of trees or sample plots for every polygon: tonnes per hectare, total tonnes and CO2 equivalent (carbon x 44/12), with an HTML report.

All trees measured: the sum of the trees inside each polygon, divided by its area.
Trees in sample plots: the trees of one plot are added up first; the plot belongs to the polygon in which the middle of its trees lies. Points are plots: each point has the carbon of its plot in t/ha.

For sample plots every polygon gets its mean and 95 % confidence interval (Student's t), and the total weights the polygons with their area. A polygon with one plot has no interval, a polygon without plots has no result and is not part of the total. The interval only covers the sampling: errors of the biomass equation come on top.

A plot without trees needs a row with its plot name, otherwise the stock is too high.

The result is a screening estimate, not a carbon certification: a project that reports or sells carbon must follow the methodology of its standard, with its own sampling, equations and verification.

Inputs:

* Trees or plots
* What the points are
* Carbon
* Plot (optional)
* Area of one plot (m²) (optional)
* Area polygons
* Name field of the polygons (optional)

Results:

* Carbon stock
* Report

<a id="treebiomass"></a>

### Tree biomass and carbon from DBH

`forestry:treebiomass`

Above-ground biomass of every tree from a published equation, then below-ground biomass, carbon and CO2 equivalent (carbon x 44/12). All in kg of dry mass per tree; the log has the totals in tonnes.

Equations (AGB in kg, D = DBH in cm, H = height in m, r = wood density in g/cm³):
- Chave et al. 2014, doi:10.1111/gcb.12629, natural tropical forest, D 5 to 212: 0.0673 (r D² H)^0.976. Without height: exp(-1.803 - 0.976 E + 0.976 ln r + 2.673 ln D - 0.0299 (ln D)²), where E is the environmental stress of the site.
- Chave et al. 2005, doi:10.1007/s00442-005-0100-x, r exp(a + b ln D + 0.207 (ln D)² - 0.0281 (ln D)³): dry, D 5 to 63; moist, 5 to 156; wet, 5 to 133; mangrove, 5 to 42.
- Brown 1997, FAO Forestry Paper 134, moist forest, D 5 to 148: exp(-2.134 + 2.530 ln D).
- Manuri et al. 2016, doi:10.1186/s40663-016-0087-2, dipterocarp forest in Kalimantan, D 13 to 172: 0.277 (D² r)^1.238.
- Basuki et al. 2009, doi:10.1016/j.foreco.2009.01.027, dipterocarp forest in East Kalimantan, D 6 to 200: 0.318 D^2.196. Two later studies with felled trees found it 21 and 31 % too low.
- Migolet et al. 2020, doi:10.3390/f11050544, oil palm of 35 years, D 49 to 58, stem height 6.7 to 10 m: 1.0007 exp(-2.335 + 0.832 ln(D² H)).

Choose the equation made for your forest type and region. Trees outside the sizes it was made from are calculated but marked in the field in_range. One tree is often 50 % off; for the sum of a whole hectare the error of the equation is usually below 10 % (Chave et al. 2014).

The result is a screening estimate, not a carbon certification: a project that reports or sells carbon must follow the methodology of its standard, with its own sampling, equations and verification.

Inputs:

* Trees
* Equation
* DBH (cm)
* Height (m) (optional)
* Wood density field (g/cm³) (optional)
* Wood density where the field is empty (g/cm³)
* Environmental stress E (Chave et al. 2014 without height) (optional)
* Below-ground biomass per above-ground biomass
* Carbon fraction of dry biomass (advanced)
* Own equation: a (optional) (advanced)
* Own equation: b (advanced)
* Own equation: c (advanced)
* Own equation: d (advanced)

Results:

* Trees with biomass

<a id="volumebiomass"></a>

### Tree biomass and carbon from volume

`forestry:volumebiomass`

Biomass and carbon from the stem volume of every tree, for inventories that already have volumes.

Above-ground biomass (kg) = volume (m³) x wood density (g/cm³) x 1000 x BEF. The biomass expansion factor BEF adds branches and leaves to the stem. Then below-ground biomass, carbon and CO2 equivalent (carbon x 44/12) are added.

The volume must be the standing volume with bark up to the first main branch, which is what the BEF of Brown (1997, FAO Forestry Paper 134) belongs to: 1.74 in broadleaved forest with 190 t/ha of stem biomass or more. In a poorer stand the factor is larger, exp(3.213 - 0.506 ln B) with B = stem biomass in t/ha, for example 2.4 at 100 t/ha and 3.4 at 50 t/ha.

Limits: a BEF describes a stand. For single trees, and whenever you have the DBH, 'Tree biomass and carbon from DBH' is the better tool.

The result is a screening estimate, not a carbon certification: a project that reports or sells carbon must follow the methodology of its standard, with its own sampling, equations and verification.

Inputs:

* Trees
* Volume (m³)
* Wood density field (g/cm³) (optional)
* Wood density where the field is empty (g/cm³)
* Biomass expansion factor (BEF)
* Below-ground biomass per above-ground biomass
* Carbon fraction of dry biomass (advanced)

Results:

* Trees with biomass

## Field Data

<a id="coordinatefields"></a>

### Add coordinate fields

`forestry:coordinatefields`

Adds the position of every feature to a copy of the layer: longitude and latitude in decimal degrees and in degrees, minutes and seconds, the UTM zone with its EPSG code, and easting and northing in metres. All of them are WGS 84, whatever the coordinate system of the layer is.

Lines and polygons get the position of their centroid, which can lie outside a curved shape. The letter of the zone is N for north or S for south of the equator, as in the names of the coordinate systems. North of 84° and south of 80° there is no UTM, so those fields stay empty.

Inputs:

* Layer

Results:

* Layer with coordinates

<a id="fielddatabase"></a>

### Create a field database

`forestry:fielddatabase`

Makes a GeoPackage with layers for plots, trees, observations and tracks, ready for work with QField or Mergin Maps. The forms have lists to choose from, limits for numbers and a photo field; the time, the GPS accuracy and an ID fill themselves. The field names are the ones the inventory tools of this plugin suggest.

1. Run this tool. The four layers open with their forms.
2. Save the project in the folder of the database, because photos are stored relative to the project.
3. Send it to the phone with the QFieldSync or the Mergin Maps plugin.

QField can record a track into the layer 'tracks' when tracking is switched on for it. Mergin Maps records tracks into a layer of its own. The forms only use widgets that the documentation of both apps lists; they were not tried on a phone. An existing file is never overwritten.

Inputs:

* Species to choose from, one on each line (optional)
* Coordinate system (advanced)

Results:

* Field database

<a id="exportgpx"></a>

### Export to GPX for GPS receivers

`forestry:exportgpx`

Writes a layer to a GPX file for GPS receivers and phone apps. Points become waypoints; lines and the outlines of polygons, holes included, become tracks or routes. The positions are always turned into WGS 84, which GPX asks for, and heights are kept when the layer has them.

Receivers only show a track, while they guide you along a route from point to point. Older receivers cut long lines: Garmin states 10 000 points per track for the eTrex and 250 points per route for the GPSMAP 66. A limit splits longer lines into parts that share their end point, so nothing is lost.

Inputs:

* Layer
* Name (optional)
* Description (optional)
* Write lines and outlines as
* Most points in one track or route (optional) (advanced)

Results:

* GPX file

<a id="importgpx"></a>

### Import and check GPX tracks

`forestry:importgpx`

Reads recorded tracks from a GPX file. Each segment becomes a separate 2D line in WGS 84. The length and longest step between fixes are horizontal distances in metres on the WGS 84 ellipsoid. Pauses between segments add no distance.

Review lines marked 'check' for repeated positions or steps above your limit. The original fixes stay in the line. Segments with fewer than two distinct positions are skipped. Routes, waypoints, heights and times are omitted. Tracks crossing the antimeridian must be split there first.

Inputs:

* GPX file
* Flag steps longer than (m) (optional)

Results:

* Recorded track segments

<a id="photoocr"></a>

### Read coordinates printed on photos

`forestry:photoocr`

Makes points from photos that have their coordinates printed on the picture, as GPS Map Camera and similar apps do. Use it for photos that lost their GPS data, for example because they were sent by WhatsApp. For photos that still have it, the QGIS tool 'Import geotagged photos' is exact and much faster.

It needs Tesseract, a free program that reads text in images. Everything stays on this computer. Decimal degrees, degrees with minutes and seconds, UTM with a zone, and the letters N, S, E, W, LU, LS, BT and BB are understood.

Every photo is read twice. When both readings differ, or the text leaves a doubt, the field 'check' is true and 'reason' says why: compare those points with the photo, which the form shows. Photos without a result go to a second table. In a test with 120 synthetic photos, 41 of 42 with the text on a dark panel were read right, but only 33 of 78 with text straight on the picture. The 3 wrong readings were all marked.

A minus sign that was not read moves a point across the equator and cannot be seen in the text. Points more than 50 km from the middle of the others are therefore marked as well.

Inputs:

* Folder with photos
* Also look in subfolders
* Coordinate system of eastings and northings (optional) (advanced)
* Tesseract program (optional) (advanced)

Results:

* Photo positions
* Photos without coordinates

## Drone Mapping

<a id="surveycoverage"></a>

### Check photo overlap and gaps

`forestry:surveycoverage`

Counts how many photos show each place of an area and draws the places with too few. Use the planned photo footprints of a flight plan before the flight, or the footprints of the real photos while you are still in the field.

Plan for five photos or more at every place: the quality report of Pix4Dmapper shows such places in green and warns that places with fewer can give poor results. The count uses a grid of about four million cells, so the edges are exact to one cell.

It only looks at the geometry. Blurred photos, wind in the trees or water can still make a model fail.

Inputs:

* Photo footprints
* Area that must be covered
* Photos needed for every place
* Cell size (m) (optional) (advanced)

Results:

* Places with too few photos
* Number of photos

<a id="photofootprints"></a>

### Ground footprints of drone photos

`forestry:photofootprints`

Draws the piece of ground that every photo of a folder shows, from the GPS position, height and camera direction in the photo files. Use it to see what a flight covered, and as input for 'Check photo overlap and gaps'.

DJI drones write the height above the take-off point and the direction of the camera into every photo. For other drones enter the flying height; without a direction in the photo, the way to the next photo is used and the field yaw_from says 'course'.

The ground is taken as flat and level with the take-off point, so footprints are too large over hills and too small over valleys. The size comes from the 35 mm equivalent focal length in the photo, which can be wrong by about 4 %; choose the camera for a better value.

Inputs:

* Folder with photos
* Also look in subfolders
* Flying height above the ground (m) (optional)
* Camera (advanced)

Results:

* Photo footprints
* Photos without a footprint

<a id="corridorplan"></a>

### Plan a mapping flight along a line

`forestry:corridorplan`

Plans photo lines along a river, road, power line or boundary: as many parallel lines as the corridor width needs for the side overlap you ask for, in parts that fit one battery each.

The line is smoothed by up to a tenth of the distance between two flight lines, so that small bends do not slow the drone down. At sharp bends the inner lines are shorter; a wider corridor covers the corner better.

Heights count from the take-off point. In hilly land give a terrain model too, otherwise the drone does not follow the ground.

Mission files, one per battery:
- DJI KMZ (WPML): opens in DJI Pilot 2 and DJI FlightHub 2, for DJI Enterprise drones such as Mavic 3E, 3T and 3M, Matrice 4E, 4T, 30, 300, 350 and 400.
- Litchi CSV: import it in Litchi Hub on the web. The Litchi apps fly for example Mini 2, Air 2S, Mavic 2 and Phantom 4, and Mini 3, Mini 4 Pro and Mavic 3 Enterprise.
- KML: the flight lines for Google Earth and other map viewers. It holds no camera actions.
- The DJI Fly app cannot import missions. For drones that only work with DJI Fly, such as Mavic 3 Classic, Air 3 and Mini 5 Pro, Litchi Hub offers an export of its own.

The files were checked against the published formats, not in a real flight. Check the route in the app before you take off. You stay responsible for airspace rules, obstacles, terrain and the return height.

Inputs:

* Centre line
* Corridor width (m)
* Camera
* Flying height above the ground (m)
* Resolution on the ground, GSD (cm per pixel) (optional)
* Front overlap (%)
* Side overlap (%)
* Flying speed (m/s)
* Usable flying time per battery (min) (optional)
* Take-off point (optional)
* Terrain model to follow (m) (optional)
* Drone for the DJI file (advanced)
* Another camera: sensor width (mm) (advanced)
* Another camera: sensor height (mm) (advanced)
* Another camera: real focal length (mm) (advanced)
* Another camera: image width (pixels) (advanced)
* Another camera: image height (pixels) (advanced)
* Another camera: shortest time between photos (s) (advanced)

Results:

* Flight path
* Waypoints
* Planned photo footprints
* DJI mission (KMZ)
* Litchi mission (CSV)
* Flight path as KML
* Report

<a id="flightplan"></a>

### Plan a mapping flight over an area

`forestry:flightplan`

Plans parallel photo lines over an area with the overlap you ask for, in parts that fit one battery each. Concave areas and holes are followed.

Method: resolution = height x sensor width / (focal length x image width); the size of a photo on the ground and the overlap give the distance between lines and photos. Without a direction, the one with the fewest lines is used. The overlap holds for the ground, it is smaller at the top of tall trees.

Heights count from the take-off point. In hilly land give a terrain model too, otherwise the drone does not follow the ground.

Mission files, one per battery:
- DJI KMZ (WPML): opens in DJI Pilot 2 and DJI FlightHub 2, for DJI Enterprise drones such as Mavic 3E, 3T and 3M, Matrice 4E, 4T, 30, 300, 350 and 400.
- Litchi CSV: import it in Litchi Hub on the web. The Litchi apps fly for example Mini 2, Air 2S, Mavic 2 and Phantom 4, and Mini 3, Mini 4 Pro and Mavic 3 Enterprise.
- KML: the flight lines for Google Earth and other map viewers. It holds no camera actions.
- The DJI Fly app cannot import missions. For drones that only work with DJI Fly, such as Mavic 3 Classic, Air 3 and Mini 5 Pro, Litchi Hub offers an export of its own.

The files were checked against the published formats, not in a real flight. Check the route in the app before you take off. You stay responsible for airspace rules, obstacles, terrain and the return height.

Inputs:

* Survey area
* Camera
* Flying height above the ground (m)
* Resolution on the ground, GSD (cm per pixel) (optional)
* Front overlap (%)
* Side overlap (%)
* Flying speed (m/s)
* Usable flying time per battery (min) (optional)
* Take-off point (optional)
* Terrain model to follow (m) (optional)
* Flight direction (degrees from north) (optional) (advanced)
* Fly a second grid at right angles (advanced)
* Margin around the area (m) (advanced)
* Drone for the DJI file (advanced)
* Another camera: sensor width (mm) (advanced)
* Another camera: sensor height (mm) (advanced)
* Another camera: real focal length (mm) (advanced)
* Another camera: image width (pixels) (advanced)
* Another camera: image height (pixels) (advanced)
* Another camera: shortest time between photos (s) (advanced)

Results:

* Flight path
* Waypoints
* Planned photo footprints
* DJI mission (KMZ)
* Litchi mission (CSV)
* Flight path as KML
* Report

## Tree and Plantation

<a id="detectionaccuracy"></a>

### Assess detection accuracy

`forestry:detectionaccuracy`

Compares detected trees with trees you digitized or surveyed yourself and reports precision, recall, F1 score, counting error and position error.

Draw the ground truth inside a sample area and give that area here, so trees outside it do not count as false alarms. Matching is one to one, best pairs first.

Points match within a distance. When both layers are crown polygons, they match by overlap (IoU: shared area divided by total area).

Inputs:

* Detected trees or crowns
* Ground truth trees or crowns
* Sample area where the ground truth is complete (optional)
* Maximum match distance for points (m)
* Minimum overlap for crowns (IoU, 0-1) (advanced)

Results:

* Checked trees

<a id="crowndelineation"></a>

### Delineate tree crowns

`forestry:crowndelineation`

Draws one crown polygon per tree point and measures its area and diameter. Crowns grow from the points over the vegetation (or canopy height) surface and stop at bare ground, at neighbouring crowns and at the maximum radius.

Crown diameter is the diameter of a circle with the same area. Where crowns touch, the border follows the darkest line between them, which is an estimate.

Inputs:

* Orthophoto (RGB) or canopy height model
* Trees
* Raster type
* Maximum crown radius (m)
* Smallest crown to keep (m²) (advanced)
* Vegetation limit (ExG for RGB, metres for height) (optional) (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Crowns

<a id="treedetection"></a>

### Detect trees (RGB orthophoto)

`forestry:treedetection`

Finds tree positions in an RGB drone orthophoto. Works offline and needs no model or GPU.

Method: excess green index (2G - R - B), smoothed at the scale of the crown; every peak is one tree.

Measure a few crowns on the map and enter their typical diameter: it is the setting that matters most.

Limits: grass and shrubs can look like trees, and grey or white crowns are missed. Skip such areas with polygons and check the result with 'Assess detection accuracy' before you use a count.

Inputs:

* Orthophoto (RGB)
* Type of stand
* Typical crown diameter (m) (optional)
* Areas to skip (optional)
* Also look for smaller crowns of this diameter (m) (advanced)
* Minimum greenness (ExG, 0-255 scale) (optional) (advanced)
* Minimum peak strength (optional) (advanced)
* Minimum share of vegetation around a tree (0-1) (optional) (advanced)
* Skip blurred parts of the image (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Trees

<a id="treedetectionchm"></a>

### Detect trees (canopy height model)

`forestry:treedetectionchm`

Finds tree tops as local maxima of a canopy height model (surface model minus terrain model), with a search window that grows with tree height. Also writes the height of each tree.

Expected crown radius = base + slope x height. Broadleaved crowns are wider than conifer crowns, so adjust the two numbers to a few trees you know.

Inputs:

* Canopy height model (m)
* Minimum tree height (m)
* Crown radius: base (m)
* Crown radius: growth per metre of height
* Areas to skip (optional)
* Band (advanced)

Results:

* Trees

<a id="treedetectiononnx"></a>

### Detect trees (your own ONNX model)

`forestry:treedetectiononnx`

Runs a YOLOv8-style detection model that you supply as an .onnx file. The image stays on this computer.

No model is included, because the licence of a trained model and its training images is separate from the licence of this plugin. See docs/MODEL_LICENSES.md.

Needs the Python package onnxruntime. Runs on the CPU; a GPU is used only when you ask for it and the installed onnxruntime supports it.

Inputs:

* Orthophoto (RGB)
* Model file (.onnx)
* Minimum confidence
* Window size on the ground (m)
* Areas to skip (optional)
* Merge detections closer than (m) (advanced)
* Use the GPU when available (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Trees

<a id="treevigour"></a>

### Find trees that look weaker than their neighbours

`forestry:treevigour`

Compares the colour of every crown with the 30 trees around it and marks crowns that are clearly less green. Use it to plan a field visit.

This is a screening tool, not a diagnosis: shade, age, species, flowers, soil seen through the crown and a point beside the crown give the same signal as disease or drought. It has not been validated against field data.

From an RGB image it uses the share of green, G / (R + G + B). An index with near infrared, such as NDVI or NDRE, is more sensitive: make it with 'Spectral indices' and choose it here.

The score is a robust z-score (median and MAD of the neighbours): -2 means two standard deviations below.

Inputs:

* Orthophoto (RGB) or index raster
* Raster type
* Trees
* Part of the crown to look at: radius (m)
* Mark trees with a score below
* Index band (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Trees with score

<a id="plantationrows"></a>

### Plantation rows and missing trees

`forestry:plantationrows`

Recognises the planting pattern from the tree points alone, draws the rows and marks empty positions between two trees of the same row, for example for replanting.

Works with square, rectangular and triangular spacing, bent rows and blocks with different directions. A triangular pattern has three equally good row directions: enter the direction to choose one.

Limits: gaps at the end of a row are not found, and a road that crosses the rows can look like a gap. Give block polygons to keep rows inside their block. Trees that the detection missed appear as gaps too, so check a sample in the field or on the image. To sort them, run the same detection again with a lower limit and give it as weaker detections: a gap with a detection there is marked as a possibly missed tree.

Inputs:

* Trees
* Planting blocks (optional)
* Block name field (optional)
* Row direction (degrees from north) (optional)
* Largest gap in a row (trees)
* Shortest row (trees) (advanced)
* Weaker detections (optional)

Results:

* Rows
* Missing trees
* Summary per block

<a id="treespacing"></a>

### Tree spacing and local density

`forestry:treespacing`

Adds to every tree the distance to its nearest neighbour and the number of trees per hectare around it, and marks trees that stand closer together than you allow, for example for thinning.

The log shows the Clark and Evans (1954) index: about 1 for a random stand, less than 1 when trees grow in groups, up to 2.15 for a regular plantation. It needs the area polygon and is slightly too high for small areas.

Trees near the edge of the data have fewer neighbours, so their density is underestimated.

Inputs:

* Trees
* Radius for the local density (m)
* Mark trees closer together than (m)
* Stand area (optional)

Results:

* Trees with spacing

## Forestry Inventory

<a id="inventorycheck"></a>

### Check inventory data

`forestry:inventorycheck`

Looks for likely mistakes in a tree list before you calculate anything: missing values, numbers used twice, trees at the same position, implausible DBH or height, trees that are far too tall or short for their DBH, and species names that look like a spelling variant of a more frequent name.

Each finding is one row in the issue layer and in the HTML report. Nothing is changed: decide yourself what is a mistake. A very large tree or a rare species can be real.

Height for DBH is judged by the ratio height / DBH against the other trees of the layer (modified z-score, Iglewicz and Hoaglin 1993). Check species with very different shapes, such as palms and trees, separately.

Fields that you leave empty are not checked. 0 switches off the checks of distance, ratio and similarity.

Inputs:

* Trees
* Tree number (optional)
* Plot (optional)
* Species (optional)
* DBH (cm) (optional)
* Height (m) (optional)
* Trees closer together than this are duplicates (m)
* Smallest plausible DBH (cm) (advanced)
* Largest plausible DBH (cm) (advanced)
* Smallest plausible height (m) (advanced)
* Largest plausible height (m) (advanced)
* Limit for the height / DBH ratio (z-score) (advanced)
* Similarity of species names that is reported (0-1) (advanced)

Results:

* Issues
* Report

<a id="cruisinggrid"></a>

### Cruising grid with cell numbers

`forestry:cruisinggrid`

Covers an area with rectangular cells for cruising, tree marking or search teams. Cells are named like in a spreadsheet: columns A, B, C from west to east and rows 1, 2, 3 from north to south. The field area_ha has the area of each cell on the ellipsoid.

Only cells that touch the area are written. The sizes are in metres, also when the layer is in degrees.

For hexagons, lines or a grid without names use the QGIS tool 'Create grid'.

Inputs:

* Area
* Cell width, west to east (m)
* Cell height, north to south (m)
* Cut the cells at the border of the area

Results:

* Grid

<a id="inventorytemplate"></a>

### Field form for a tree inventory

`forestry:inventorytemplate`

Writes an empty spreadsheet for a tree inventory, to print or to fill in on a tablet. A second sheet (or a second .csv file) explains every column with its unit and the allowed values.

Fill in one row per tree. Leave a value empty when it was not measured: do not enter 0. A plot without trees needs a row too, otherwise the stand table overestimates the forest.

'Import field data as tree points' recognises the columns of this form by itself. An existing file is never replaced, because it may already hold field data.

Results:

* Field form

<a id="importinventory"></a>

### Import field data as tree points

`forestry:importinventory`

Makes a clean tree point layer from a spreadsheet, a text table or a point layer. Choose an .xlsx or .csv file directly with the ... button.

Columns with usual English or Indonesian names are recognised, and the log lists them. Choose other columns yourself; those of the trees are under the advanced parameters. All remaining columns are kept. Coordinates can be numbers or text such as 1°14'04.2"S.

Rows without a usable position go to the table of rejected rows, with their row number and the reason. Swapped X and Y are corrected and noted, but only when the letters N, S, E, W or the area of the coordinate system leave no doubt. A wrong UTM zone, or a wrong position inside the right area, is not noticed: check the points on the map.

Diameters must be in cm and heights in m. A girth is not recognised: divide it by 3.1416 first.

Inputs:

* Field data (.xlsx, .csv, table or points)
* X (easting or longitude) (optional)
* Y (northing or latitude) (optional)
* Coordinate reference system of X and Y
* Tree number (optional) (advanced)
* Plot (optional) (advanced)
* Species (optional) (advanced)
* DBH (cm) (optional) (advanced)
* Height (m) (optional) (advanced)
* Bole height (m) (optional) (advanced)
* Volume (m³) (optional) (advanced)

Results:

* Trees
* Rejected rows

<a id="logvolume"></a>

### Log volume

`forestry:logvolume`

Adds the volume in m³ of felled logs, from diameters in cm and the length L in m. A is the area of a cross-section.

Smalian: (A1 + A2) / 2 x L, from both ends.
Huber: Am x L, from the middle.
Newton: (A1 + 4 Am + A2) / 6 x L, from both ends and the middle.
Brereton, metric: 0.7854 x D² x L / 10000, where D is the mean of the two end diameters in cm. It is common in the trade of tropical timber in Southeast Asia.

Logs taper: Newton is closest to the true volume, Smalian is usually too high and Huber slightly too low. Official scaling rules also round the diameters and the length and deduct defects. This tool does neither, so do not use it in place of an official measurement.

Inputs:

* Logs
* Formula
* Length (m)
* Diameter of the large end (cm) (optional)
* Diameter in the middle (cm) (optional)
* Diameter of the small end (cm) (optional)

Results:

* Logs with volume

<a id="treenumbering"></a>

### Number trees in walking order

`forestry:treenumbering`

Gives trees new numbers in the order a crew can walk them: along parallel strips, up one strip and back along the next.

Choose a strip as wide as the crew can cover, or the distance between two planting rows. The first strip is centred on the outermost tree. Existing numbers stay in their own field; the new ones go to new_no and the order to seq.

The order ignores rivers, cliffs and roads.

Inputs:

* Trees
* Strip width (m)
* Direction of the strips (degrees from north)
* Text before the number (optional)
* First number

Results:

* Numbered trees

<a id="sampleplots"></a>

### Place sample plots

`forestry:sampleplots`

Places sample plots inside polygons and writes their centres and outlines, numbered in walking order.

Systematic: square grid with a random start; the spacing is chosen to come as close as possible to the number of plots. Random: every position has the same chance, and plots do not overlap. Random within strata: the plots are divided over the strata by area, at least two each, because one plot gives no sampling error.

The same random seed and settings always give the same plots. Do not try seeds until you like the result: that would bias the sample.

Plots that must lie fully inside sample the edge of the area a little less. When you allow plots across the border, the field in_m2 has the part inside: use it as plot area in 'Stand table and sampling error'.

Inputs:

* Area
* Design
* Stratum field (optional)
* Number of plots (optional)
* Sampling intensity (% of the area)
* Plot shape
* Area of one plot (m²)
* Width of a rectangular plot, west to east (m) (optional)
* Keep plots fully inside the area
* Random seed (advanced)

Results:

* Plot centres
* Plots

<a id="standtable"></a>

### Stand table and sampling error

`forestry:standtable`

Trees, basal area and volume per hectare from an inventory, with species composition, diameter classes and an HTML report.

Sample plots: give the plot field and the plot area. The report shows mean, standard deviation, coefficient of variation, standard error, 95 % confidence interval (Student's t) and sampling error. Give the area polygons to get totals too, and the stratum fields to weight each stratum with its area.

Complete inventory: leave the plot fields empty and give the polygons in which every tree was measured. Such a result has no sampling error, but errors of measurement and of the volume equation remain.

Limits: the error only means something when the plots were placed at random or on a grid with a random start, not where the forest looked typical. One plot gives no error at all. Record a plot without trees as a row without DBH, otherwise the result is too high. For nested plots run the tool once per size class.

Method: ratio of means and stratified sampling after Cochran (1977), quadratic mean diameter, and Lorey's height, which is the mean height weighted by basal area.

Inputs:

* Trees
* DBH (cm)
* Plot (optional)
* Area of one plot (m²) (optional)
* Volume (m³) (optional)
* Height (m) (optional)
* Species (optional)
* Area polygons (optional)
* Plot area field (m²), when plots differ in size (optional) (advanced)
* Stratum field of the trees (optional) (advanced)
* Stratum field of the polygons (optional) (advanced)
* Width of the diameter classes (cm) (advanced)
* Lower limit of the first diameter class (cm) (advanced)

Results:

* Results per plot
* Species composition
* Diameter distribution
* Report

<a id="treevolume"></a>

### Tree volume and basal area

`forestry:treevolume`

Adds basal area and standing volume to every tree.

Basal area = pi x (DBH / 200)², in m². Volume = basal area x height x form factor, or a local volume equation a x DBH^b x height^c with DBH in cm, height in m and volume in m³.

The form factor 0.7 is a planning value and not universal. It was found for the bole height of dipterocarps, from the ground to the first main branch (Taufiq 2009, Universitas Gadjah Mada). With the total height the volume becomes too large: factors of tropical trees in Asia range from 0.33 to 0.68 (Oluwajuwon et al. 2025, doi:10.3390/f16010029). Use a local equation when there is one.

The results go to new fields, and vol_method tells how they were made. A volume you measured is not touched. Trees without DBH or height get no volume and are counted in the log.

Inputs:

* Trees
* DBH (cm)
* Height (m) (optional)
* Volume from
* Form factor
* Local equation: a (optional)
* Local equation: b
* Local equation: c

Results:

* Trees with volume

## Terrain and Hydrology

<a id="cutfill"></a>

### Cut and fill volume

`forestry:cutfill`

Earth volume between two surfaces, for example before and after a road was built, or between a surface and a level, for example a stockpile or a planned landing.

Cut is what lies above the second surface or the level, fill is what is missing below it, and net is fill minus cut. The volume of a stockpile on a level is its cut.

Small differences are noise. Ignore those below 1.96 times the square root of the sum of both squared height errors (Brasington et al. 2003; Wheaton et al. 2010). A shift of a whole survey matters more (Anderson 2019), so the report shows what 1 cm changes.

Limits: both surfaces need the same height reference; compare them on ground that did not change. In a surface model, plants and machines count as earth.

Inputs:

* Surface before (DEM)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)
* Surface after (DEM) (optional)
* Or a level instead of the second surface (m) (optional)
* Areas to measure (optional)
* Ignore height differences smaller than (m)

Results:

* Height difference (m)
* Volume per area
* Report

<a id="elevationprofile"></a>

### Elevation profile along lines

`forestry:elevationprofile`

Heights along lines such as road alignments, from one or more elevation models: points with distance, height and slope, and a report with a chart and a table for every line.

Heights are interpolated between the four nearest pixels. The slope is that of the segment before a point, positive uphill. Distances are measured on the ellipsoid.

Limits: a short step shows the noise of the model as steep segments. For road gradients, choose a step of several pixels.

Inputs:

* Lines
* Elevation models (DEM)
* Distance between points (m) (optional)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)

Results:

* Profile points
* Report

<a id="erosionrisk"></a>

### Erosion risk (RUSLE screening)

`forestry:erosionrisk`

Where rain can wash soil away: A = R x K x LS x C x P, in tonnes per hectare and year (RUSLE).

LS comes from the elevation model: L after Desmet and Govers (1996), S after McCool et al. (1987), as in USDA Agriculture Handbook 703 (Renard et al. 1997). R, K, C and P are yours, in SI units, as numbers or rasters. They differ many times over between climates, soils and land covers.

This is a screening tool: use it to compare places, not to state tonnes. Water takes one way out of every cell, which draws streaks, so look at areas and not at single cells. The result is sheet and rill erosion as a mean over many years. It is not valid for gullies, landslides, river banks or single storms. RUSLE was not tested on long or very steep slopes, so length counts up to 333 m and steepness up to 50 %.

Inputs:

* Elevation model (DEM)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)
* Rainfall erosivity R, MJ mm/(ha h yr) (optional)
* Soil erodibility K, t ha h/(ha MJ mm) (optional)
* Cover factor C (0-1) (optional)
* Support practice factor P (0-1)
* Classes
* Own class limits (t/ha/yr) (optional)
* R as a raster (optional) (advanced)
* K as a raster (optional) (advanced)
* C as a raster (optional) (advanced)
* P as a raster (optional) (advanced)

Results:

* Erosion risk classes
* Soil loss (t/ha/yr)
* LS factor
* Report

<a id="roadsuitability"></a>

### Forest road suitability

`forestry:roadsuitability`

Rates the ground for a new forest road from 0 to 100: the weighted mean of a gentle side slope, the distance to streams, and the slope position, because ridges drain better than valleys. Ground steeper than your limit and excluded areas get 0.

The weights are expert judgement, not a measured law: change them and see what stays good. The limit of 55 % is where FAO (Conservation Guide 13/5) asks for full-bench construction.

Limits: this shows where to look first. It does not plan a route and knows nothing about soil, rock, river crossings, landslides or ownership.

Inputs:

* Elevation model (DEM)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)
* Streams (optional)
* Areas without roads (optional)
* Steepest side slope (%)
* Distance to streams that is far enough (m)
* Radius for the slope position (m) (advanced)
* Weight of the slope
* Weight of the distance to streams
* Weight of the slope position

Results:

* Road suitability (0-100)

<a id="riparianbuffer"></a>

### River buffer zones and conflicts

`forestry:riparianbuffer`

Protection zones along rivers, and where a plan, a concession or a clearing lies inside them.

The width is one number, a field, or classes of a field such as the stream order from 'Streams and catchments'. It counts from the line, or from the bank when the rivers are polygons; the water is then part of the zone. Where zones overlap, the widest counts.

No width is preset, because the rules differ between countries and change. Examples only: Indonesia, Government Regulation 38/2011, at least 50 m outside towns and 100 m for catchments above 500 km2; Brazil, Law 12.651/2012, 30 to 500 m by river width. Check the rule in force and where it measures from.

Limits: a line in the middle of a wide river makes the zone too narrow, and a line from a small-scale map can be many metres off.

Inputs:

* Rivers
* Width on each side (m) (optional)
* Field with the width or the class (optional)
* Width by class (optional)
* Plan, concession or clearing (optional)
* Name field of the plan (optional)

Results:

* River buffer zones
* Conflicts
* Report

<a id="slopeclasses"></a>

### Slope classes

`forestry:slopeclasses`

Slope classes and their area, for the whole model and for every block, for example to plan harvesting or access.

Method: Horn (1981), as in most GIS programs, also for models in degrees or with heights in feet.

Classes: forestry access, the Indonesian regulation P.32/Menhut-II/2009, or the FAO guidelines for soil description (2006). They are conventions, not limits for safe work.

Limits: a coarse model hides short steep slopes. A surface model (DSM) gives the slope of the tree crowns, so use a terrain model (DTM).

Inputs:

* Elevation model (DEM)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)
* Classes
* Own class limits (optional)
* Slope in
* Blocks (optional)

Results:

* Slope classes
* Slope
* Slope per block
* Report

<a id="landforms"></a>

### Slope position and landforms

`forestry:landforms`

Ridge, upper slope, middle slope, flat, lower slope and valley at two scales, combined into ten landforms such as canyon, plain or mountain top.

Method: Weiss (2001). The topographic position index is the height above the mean height within a radius, divided by its standard deviation in the model: above 1 is a ridge, below -1 a valley. In between, ground below 5 degrees is flat. The whole circle counts, not a ring.

Choose radii that fit your hills; 300 m and 2000 m are the example of Weiss. Pixels finer than a thirtieth of the small radius are averaged.

Limits: classes are relative to the model, so two areas cannot be compared. Within one radius of the edge the result is unreliable: use a model that is larger than your area.

Inputs:

* Elevation model (DEM)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)
* Small radius (m)
* Large radius (m)

Results:

* Landforms
* Slope position, small radius
* Slope position, large radius
* Report

<a id="watershed"></a>

### Streams and catchments

`forestry:watershed`

Streams with their order, and catchments, from an elevation model. Needs neither GRASS nor SAGA.

Method: hollows are filled to the brim (Barnes et al. 2014; Cordonnier et al. 2019), water runs to the steepest neighbour (D8, O'Callaghan and Mark 1984), and a stream starts where enough area drains together. Stream order after Strahler (1957).

Each outlet point moves to the largest stream nearby and gets a catchment. total_ha is everything above the outlet, area_ha the part below the next outlets upstream. Without points, every stream segment gets a catchment.

Limits: streams start by area alone, so compare them with a map or the field. Real hollows such as lakes are filled too, and in a fine model a road without its culvert diverts the water. at_edge marks catchments that the edge of the model may cut off.

Inputs:

* Elevation model (DEM)
* Working pixel size (m) (advanced)
* Unit of the heights (advanced)
* Area that starts a stream (ha)
* Outlet points (optional)
* Move outlets to a stream within (m) (optional)

Results:

* Streams
* Catchments
* Contributing area (ha)
* Filled elevation model (m)

## Workflow Automation

<a id="exportlayers"></a>

### Export many layers at once

`forestry:exportlayers`

Saves every chosen layer as its own file in one folder, vector and raster layers together.

Next to the files it writes a list (layers.json) with the source, coordinate system, size and checksum of each file, so the receiver can check that nothing was lost.

Existing files are never replaced: a number is added to the name. Web maps and other layers without a file are skipped and named in the messages.

To put all vector layers into one GeoPackage, use 'Package layers' of QGIS.

Inputs:

* Layers
* Format of vector layers
* Format of rasters
* Coordinate system of the files (optional)
* Save the style of each layer as a .qml file (advanced)

Results:

* Folder for the files
* Number of files

<a id="layerstyle"></a>

### Forestry style for a layer

`forestry:layerstyle`

Gives a layer of the project a ready-made style. It changes only how the layer looks, never its data.

Points, lines and polygons: one colour; circles with the true size of the crown (needs a field with the radius in metres, such as crown_r_m); one colour for each value of a field; or five classes of a number field with equal numbers of features.

Rasters: vegetation index with fixed colours from -0.2 to 1, so that maps of different dates can be compared; canopy height from 0 to the highest values; and change with white at zero, red for losses and blue for gains.

Save your own style with right-click > Export > Save as QGIS Layer Style File.

Inputs:

* Layer
* Style
* Field (crown radius in metres, value or number) (optional)
* Label the features with this field (optional)
* Colour for the style with one colour (advanced)

Results:

* Styled layer ID

<a id="projectreport"></a>

### Report of the project and its processing steps

`forestry:projectreport`

Writes down what a result is based on: the layers of the open project with their sources and coordinate systems, problems such as missing coordinate systems, the processing steps of the last days with all parameters and results, and the versions of the software.

The JSON file holds the complete parameters. To repeat a step, copy its 'parameters' and choose Advanced > Paste Settings in the window of the tool.

The steps come from the processing history of this QGIS profile, so they can include work for other projects. The report names files and folders of your computer: read it before you pass it on.

Inputs:

* Author (optional)
* Purpose and remarks (optional)
* Processing steps of the last (days)
* Add checksums of the files (advanced)

Results:

* Report
* Report as data

## Fire Monitoring

<a id="hotspotanalysis"></a>

### Analyse hotspots by event and area

`forestry:hotspotanalysis`

Groups hotspots that are close in space and time into fire events, and shows which of your areas (forest blocks, concessions, villages) they hit or come close to. Works offline with any hotspot layer that has a date.

Method: density-based clustering in space and time (ST-DBSCAN of QGIS). Event 1 has the most hotspots. The distance runs from the centre of the hotspot pixel to the boundary of the nearest area; inside an area it is 0. The fire itself can be half a pixel or more away from that centre, so also look at hotspots just outside the boundary.

The outline of an event only connects the pixel centres. It shows where to look, not what has burned.

A hotspot is a thermal anomaly somewhere in a pixel of about 375 m (VIIRS) or 1 km (MODIS). It is not proof of a fire and not a burned area: volcanoes, gas flares, factories and hot bare ground give hotspots too, and clouds, smoke or a short, small fire can hide one. Check it in the field or on a detailed image.

We acknowledge the use of data and/or imagery from NASA's Fire Information for Resource Management System (FIRMS) (https://earthdata.nasa.gov/firms), part of NASA's Land, Atmosphere Near real-time Capability for Earth observations (LANCE) and NASA's Earth Science Data and Information System (ESDIS).

Inputs:

* Hotspots
* Field with the date, or date and time
* Field with the time, when the date has none (optional)
* Areas to check (optional)
* Area name field (optional)
* Close to an area: distance up to (m)
* Same event: distance up to (m)
* Same event: time between hotspots up to (hours)
* Smallest event (hotspots) (advanced)

Results:

* Checked hotspots
* Fire events
* Hotspots per area
* Report

<a id="firmshotspots"></a>

### Download hotspots (NASA FIRMS)

`forestry:firmshotspots`

Downloads the hotspots that the VIIRS and MODIS satellites saw in an area and a period, from NASA FIRMS. All satellites are chosen by default: each one passes only a few times a day and can miss a fire.

Needs internet and your own free MAP_KEY. Request it at https://firms.modaps.eosdis.nasa.gov/api/map_key/ and save it in the settings of this plugin. NASA receives the key, the search box and the dates.

Days are UTC days, so 2 days means yesterday and today until now. Near real-time points are used for recent days, the better calibrated standard products for older days; those also name volcanoes and other static sources in the field 'type'.

A hotspot is a thermal anomaly somewhere in a pixel of about 375 m (VIIRS) or 1 km (MODIS). It is not proof of a fire and not a burned area: volcanoes, gas flares, factories and hot bare ground give hotspots too, and clouds, smoke or a short, small fire can hide one. Check it in the field or on a detailed image.

We acknowledge the use of data and/or imagery from NASA's Fire Information for Resource Management System (FIRMS) (https://earthdata.nasa.gov/firms), part of NASA's Land, Atmosphere Near real-time Capability for Earth observations (LANCE) and NASA's Earth Science Data and Information System (ESDIS).

Inputs:

* Area of interest (optional)
* Or an extent to search in (optional)
* Also search around the area (km)
* Days to look back
* First day (UTC) (optional)
* Last day (UTC) (optional)
* Satellites
* Confidence of the detection
* MAP_KEY of NASA FIRMS (optional) (advanced)

Results:

* Hotspots

## Spatial Quality Control

<a id="traversepolygon"></a>

### Boundary from bearings and distances

`forestry:traversepolygon`

Draws a parcel, a block or a trail from a table with one row per leg: the bearing and the distance to the next corner. Shows how well the traverse closes and can spread the closure error over the legs.

Bearings: azimuths from north, clockwise, as 125.504 or 125 30 15 (degrees, minutes, seconds), or quadrant bearings such as N 45 30 00 E or S 88-16-11 E. The Indonesian letters U, S, T and B work too.

Closure error: the distance between the end of the last leg and the start. The ratio 1 : n compares it with the length of all legs. If it is larger than your instruments allow, look for a wrong quadrant or a mistyped leg before you adjust anything.

Adjustment: the compass rule (Bowditch 1808) shifts every corner in proportion to the length walked so far. It hides small errors evenly and does not correct a mistake.

Distances are drawn on the map plane as given. In UTM that differs from the ground by up to 0.1 %. The area is the area on the map plane, as in a deed.

Inputs:

* Table with one row per leg
* Bearing field
* Distance field
* Order field (optional)
* Start point
* CRS of the result
* The last leg returns to the start
* Spread the closure error over the legs (compass rule)
* Correction added to every bearing (degrees) (advanced)
* Metres per unit of distance (advanced)

Results:

* Boundary
* Legs

<a id="layercheck"></a>

### Check a layer

`forestry:layercheck`

Checks one layer in one run and says clearly whether it is ready to use. Every finding becomes a point with the feature id, the problem and how serious it is, and a summary goes to an HTML report. The layer itself is not changed.

Errors: no or wrong CRS (for example degrees in a CRS with metres), features without a shape, invalid shapes with the reason and place, an ID that is used twice, empty required fields.
Warnings: a CRS that is made for another part of the world, the same shape twice, features far away from all others, very small parts.
Notes: features that consist of several parts.

Far away means beyond the far-out fence of Tukey (1977), measured from the middle of the layer. The report also shows how complete each attribute field is.

A layer without problems here can still be wrong: overlaps, gaps and lines that do not meet have their own tools, and no tool can see that a boundary was drawn in the wrong place.

Inputs:

* Layer to check
* ID field, must be filled in and unique (optional)
* Fields that must be filled in (optional)
* Smallest part: area of a polygon (m²) or length of a line (m)

Results:

* Issues
* Report

<a id="slivers"></a>

### Find sliver polygons

`forestry:slivers`

Finds small and thin leftovers, such as those of an intersection or a clip, among the parts of a polygon layer. It needs no sizes from you: the median part of the same layer is the measure.

A part is small when its area is below a share of the median area, and thin when its thinness is below a share of the median thinness. Thinness is the isoperimetric quotient 4 x pi x area / perimeter²: 1 for a circle, 0.79 for a square, close to 0 for a strip. The result also has the mean width (2 x area / perimeter).

Real small or long features, such as ponds and roads, are flagged too, so look before you delete. In a layer where most parts are slivers, the median itself is a sliver and nothing is found.

Inputs:

* Polygons
* Small: area below this share of the median (0-1)
* Thin: thinness below this share of the median (0-1)

Results:

* Slivers

<a id="scancalibrate"></a>

### Give a scan coordinates (control points)

`forestry:scancalibrate`

Places a scanned map on the ground with control points, tells you how good the fit is and which point is probably wrong. Use it when the points are already in a table, for many sheets in batch mode or in a model; the Georeferencer of QGIS is the tool for clicking points on the image.

Give the ground coordinates in two fields. The position on the image comes from two fields with the pixel column and row, counted from the top left corner, or from points that you drew on the image in QGIS while it had no coordinates.

Transformations, fitted by least squares: similarity (shift, turn, one scale) needs 2 points, affine (also different stretch in two directions) 3, projective (also the perspective of a photo) 4. With only that many points the fit is always perfect and says nothing: use at least three more, spread over the sheet.

The field 'without_m' is the error at a point when the others alone define the fit. It is a better measure of accuracy than the residual. A point is marked as suspect when chance does not explain its error (F-test, p below 0.01 divided by the number of points). Ground coordinates in degrees are fitted in the UTM zone.

Inputs:

* Scanned map
* Control points
* Ground X or longitude field
* Ground Y or latitude field
* CRS of the ground coordinates
* Pixel column field (optional)
* Pixel row field (optional)
* Transformation

Results:

* Scan with coordinates
* Control points with errors

<a id="nodecheck"></a>

### Lines and borders that do not meet

`forestry:nodecheck`

Checks how the lines of a network, or the borders of polygons, meet. Run it before routing, before you build polygons from lines and before you calculate areas of neighbouring blocks.

Errors: a line end that stops just short of another line or runs just past it (near miss), and lines that cross where neither has a vertex (crossing; a bridge is correct like that).
Warnings: a vertex close to a neighbour but not on it (unsnapped vertex), and a vertex on another line that has no vertex there (missing vertex).
Notes: line ends that touch nothing (open end). At the end of a road or river that is normal.

Distances are measured in metres in any CRS. Choose a tolerance below the shortest real distance between two vertices, or correct details are reported too.

Inputs:

* Lines or polygons
* Tolerance (m)

Results:

* Node issues

<a id="overlapsgaps"></a>

### Overlaps and gaps between polygons

`forestry:overlapsgaps`

Finds places where two polygons of a layer cover the same ground, and narrow openings between neighbours, also those that are open at one end. Each place becomes a polygon with its area on the ellipsoid and the polygons it lies between.

An opening counts as a gap when it is narrower than the given width and touches at least two polygons. Wider openings are taken as intended, such as a road or a river.

Areas below the minimum are rounding noise and are left out. Invalid polygons are repaired in memory for this check only; the layer is not changed.

Inputs:

* Polygons
* Name field for the result (optional)
* Smallest overlap or gap (m²)
* Widest gap (m)

Results:

* Overlaps and gaps

<a id="repairpreview"></a>

### Preview repaired geometry

`forestry:repairpreview`

Proposes repaired shapes as a new layer, so you can compare them with the original before you replace anything. Every feature is written, with all its attributes, what was changed and the difference in area or length.

Steps: repeated vertices are removed, invalid shapes are made valid (rings keep their meaning, GEOS 'structure' method), vertices closer to a neighbour than the tolerance are moved onto it, and on request very small parts of a feature are removed.

Features marked 'check' need a look: the size changed by more than 1 %, or no valid shape could be made and the original was kept. The size of an invalid shape is not reliable, so its difference is not either. diff_pct is empty when the original has no size at all, as in a bow-tie shape.

The first of two neighbours stays where it is and the other one moves. Choose a tolerance well below the smallest real detail.

Inputs:

* Lines or polygons
* Move vertices onto neighbours closer than (m)
* Remove polygon parts smaller than (m²)

Results:

* Repaired preview

<a id="scanvectorize"></a>

### Trace the lines of a scanned plan or map

`forestry:scanvectorize`

Turns a scanned line drawing, such as a parcel map or a site plan, into lines and closed areas. Areas that share a border use the same line, so there are no gaps or overlaps between them.

Method: ink is separated from the paper by its contrast to the paper around it, thinned to a line (Guo and Hall 1989) and traced. Straight edges are then fitted to the grey values across each stroke, which places them more precisely than one pixel. Breaks and dashes are closed, open corners are joined, and text, ticks and dirt are removed. All limits follow the line width measured on the sheet; the log shows the values that were used, so you can change them.

The result needs a check by eye. The issue points show open ends, lines that nearly meet and lines without clear ink below them. The report gives the distance between the lines and the middle of the strokes. That is the error of tracing only, not of the paper, the drawing or the position on the ground.

Limits: text that touches a line is taken for a part of it, circles that mark a corner merge when they overlap, and curves become short straight edges. Photos and shaded maps are not suitable.

The image does not need coordinates: give it some later with 'Give a scan coordinates', or do that first. A PDF page can be used as a raster layer; GDAL draws it at 150 dpi. For finer drawings, load the page with the option DPI = 300 and save it as GeoTIFF first.

Inputs:

* Scanned plan or map
* Close breaks up to (pixels) (optional)
* Remove loose ends up to (pixels) (optional)
* Remove separate pieces with less line than (pixels) (optional)
* Make edges parallel and perpendicular, largest shift (pixels)
* Smallest area (square pixels) (optional) (advanced)
* Ink threshold (0-255, darker than the paper) (optional) (advanced)
* Band (optional) (advanced)

Results:

* Traced lines
* Traced areas
* Places to check
* Report

## Road and Infrastructure

<a id="roadaccuracy"></a>

### Assess road accuracy

`forestry:roadaccuracy`

Compares extracted road lines with lines that you digitised or surveyed, and reports how much of the real road was found (completeness) and how much of the extracted length is road (correctness).

Method: buffer method of Wiedemann et al. 1998. A piece of line is right when it lies within the buffer around the other layer. Quality is the matched length divided by all extracted and missed length; F1 is the harmonic mean of correctness and completeness.

Give the area where you digitised every road, so that lines outside it do not count as false alarms. State the buffer width with the result: a wider buffer always gives better numbers.

Inputs:

* Extracted roads
* Real roads (digitised or surveyed)
* Largest distance between the lines (m)
* Area where the real roads are complete (optional)

Results:

* Checked roads

<a id="networkcheck"></a>

### Check a road network

`forestry:networkcheck`

Checks which roads are connected before you use a layer for routes, service areas or transport planning. Numbers the separate networks (1 is the longest) and marks dead ends and small gaps, which are often digitising errors.

Lines closer than 1 cm count as connected, also where they meet or cross without a common vertex. The network tools of QGIS need a vertex at each junction: run 'Split with lines' on the layer with itself first.

Limits: the tool cannot know whether a dead end is real, or whether two roads that cross are joined or pass over each other.

Inputs:

* Roads
* Mark gaps up to (m)

Results:

* Roads with network number
* Gaps and dead ends

<a id="roadextraction"></a>

### Extract road lines from an image

`forestry:roadextraction`

Draws the centre lines of unpaved roads in an RGB orthophoto as a first draft for digitising.

Method: land without green is taken as road surface (excess green index 2G - R - B), thinned to a line (Guo and Hall 1989) and traced from junction to junction. Short side branches and loose pieces are dropped, and lines that continue each other are joined. Instead of the image colour you can use your own ONNX model or a road mask that you already have. For narrow tracks choose thin lines: it looks for lines that are less green than both sides (Steger 1998), whatever their surroundings.

Try several greenness limits and measure the result against local reference lines with 'Assess road accuracy'.

Limits: clearings, yards, river banks and bare fields give lines too, and roads under trees are missed. A model needs the Python package onnxruntime. No model is included.

Inputs:

* Orthophoto (RGB) or road mask
* Find the road surface with
* Smallest contrast of a thin line (advanced)
* Greenness limit (ExG, 0-255 scale)
* Shortest side road or loose piece (m)
* Leave out places wider than (m) (optional)
* Model file (.onnx) (optional)
* Minimum probability of the model (0-1) (advanced)
* Model output (advanced)
* Use the GPU when available (advanced)
* Drop strips narrower than (m) (advanced)
* Close gaps narrower than (m) (advanced)
* Working pixel size (m) (advanced)
* Red band (advanced)
* Green band (advanced)
* Blue band (advanced)

Results:

* Road lines

<a id="streamcrossings"></a>

### Find stream crossings

`forestry:streamcrossings`

Marks every place where a road crosses a stream, with the angle between them and, when the stream layer has them, the name and order of the stream. Use it to list bridges and culverts and to plan field checks.

The angle is measured from 5 m before to 5 m after the crossing: 90 is a right angle, which gives the shortest crossing.

Limits: a crossing is only as good as both layers. Where a digitised road runs along a stream, small errors of position give crossings that do not exist.

Inputs:

* Roads
* Streams
* Name field of the streams (optional)
* Stream order field (optional)

Results:

* Stream crossings

<a id="leastcostroute"></a>

### Plan a forest road route

`forestry:leastcostroute`

Finds the cheapest route for a forest road over a terrain model, between two points or from each point of a layer to the point of another layer that is cheapest to reach. Writes the length and grade of each route and a report with its profile.

Method: least-cost path in 16 directions (Dijkstra). A step costs its length x (1 + (grade / steepest grade)²), so a road at the limit costs twice as much as a level one; this shape is an assumption. The grade is that along the road, not the slope of the terrain (Collischonn and Pilar 2000), so the route climbs steep slopes at an angle. Steeper steps than the limit are not allowed.

This is a planning aid, not a road design. Small zigzags mark a slope that is steeper than the limit, where a real road needs hairpin bends or another line. The tool knows nothing of soil, landslides, cut and fill, property or protected areas unless you give them as areas to avoid or as cost. Walk the route before you decide.

Inputs:

* Terrain model (heights in metres)
* Start on the map (optional)
* Or a layer with start points (optional)
* End on the map (optional)
* Or a layer with end points (optional)
* Steepest grade (%)
* Areas to avoid (optional)
* Streams (optional)
* Cost of crossing a stream (m of level road)
* Cost factor (optional) (advanced)
* Working cell size (m) (advanced)

Results:

* Road routes
* Report

<a id="roaddensity"></a>

### Road density

`forestry:roaddensity`

Adds up the length of the roads in each compartment, concession or catchment and divides it by the area: km and km per km². With a class field, for example surface or main and branch road, the table lists every class on its own.

To compare with a value in metres per hectare, multiply by 10. Lengths and areas are measured on the ellipsoid.

Limits: a road that is drawn twice counts twice, and a road that follows the border of two areas counts for both.

Inputs:

* Roads
* Areas
* Name field of the areas (optional)
* Class field of the roads (optional)

Results:

* Road density
* Road length per class
