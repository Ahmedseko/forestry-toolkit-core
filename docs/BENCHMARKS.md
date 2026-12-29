# Benchmarks

Measured on 27 December 2026 on a laptop with an Intel Core i5-8350U (4 cores, 8 threads, 1.7 GHz), 24 GB of memory,
no usable GPU, Windows 11 and QGIS 4.4.0. One run each, so read the times as an order of magnitude.

## Time and memory

`python-qgis scripts/benchmark.py` repeats this table. All rasters are synthetic and square.

| Tool (pixel size) | 2000 Ã— 2000 | 4000 Ã— 4000 | 8000 Ã— 8000 |
| --- | --- | --- | --- |
| Trees from RGB orthophoto, oil palm (10 cm) | 2.5 s, 420 MB | 9.3 s, 458 MB | 35 s, 723 MB* |
| Trees from canopy height model (50 cm) | 1.4 s, 381 MB* | 3.4 s, 525 MB* | 9.4 s, 1.1 GB* |
| Vegetation index, 4 bands (10 m) | 1.8 s, 496 MB | 5.3 s, 639 MB | 22 s, 1.4 GB* |
| Streams and catchments (1 m) | 7.1 s, 859 MB | 31 s, 2.4 GB | refused: over 25 million cells |
| Vegetation change (10 m) | 1.1 s, 461 MB* | 2.5 s, 845 MB* | 9.2 s, 2.4 GB* |

Memory is the peak of the whole process, QGIS included (about 350 MB). \* The peak was reached while the test data was
being made, so the tool itself needed less than that.

**Streams and catchments** grows with the number of cells, about 130 to 150 bytes each. It stops at 25 million cells
with a message that says which pixel size works.

## Detection accuracy

A count is only as good as its check against your own ground truth: use **Assess detection accuracy**. The numbers
below describe particular data and say nothing about yours. The image data is not part of this repository, so they
cannot be reproduced from it.

### Oil palm from RGB, colour method (no model)

135 validation tiles with 3,483 palms from the data of the reference project, matched within 2 m. The tiles have no
map scale, so 5 cm pixels were assumed.

| Run | Precision | Recall | F1 |
| --- | --- | --- | --- |
| Script of the reference project | 0.59 | 0.81 | 0.68 |
| This plugin, crown 4.7 m | 0.64 | 0.77 | 0.70 |
| This plugin, crown 5.2 m | 0.68 | 0.72 | 0.70 |
| This plugin, crown 6.5 m (default) | 0.73 | 0.59 | 0.65 |

**Set the crown diameter to your stand.** With the default, the colour method misses four palms in ten on this data. On
a synthetic forest of 2000 Ã— 2000 pixels the plugin needed 0.4 s and the reference script 5.2 s.

There is **no ground truth for natural forest**: its profile is untested against field data.

### Oil palm from your own ONNX model

A model of the maintainer (not shipped, see [MODEL_LICENSES.md](MODEL_LICENSES.md)), run through this plugin:

* F1 by processing window, 15 tiles: 20 m 0.84, 30 m 0.87, 40 m 0.92, 50 m 0.91. The window changes the result, so
  test it on your images.
* 23 tiles, window 30 m: precision 0.78, recall 0.99, F1 0.87, position error (RMSE) 0.44 m.

The model's training used these validation tiles to decide when to stop, so these numbers are optimistic.

### Oil palm, independent data (`scripts/validate_palm.py`), 29 December 2026

The geographically held-out test split of a UAV data set from Indonesia that neither the model nor the defaults have seen:
118 tiles of 26 x 26 m at 4 cm, 640 crown boxes
([doi:10.17632/s23jvbpnr3.2](https://doi.org/10.17632/s23jvbpnr3.2), CC BY 4.0). A detection counts within 2 m of a box
centre. "Inner" leaves out palms and detections within 3 m of the tile edge, where crowns cut by the edge may have no
box. The protocol was fixed before the run and nothing was tuned on these tiles.

| Run | Area | Precision | Recall | F1 |
| --- | --- | --- | --- | --- |
| Own ONNX model, window 55 m (default) | inner | 0.94 | 0.84 | 0.89 |
| Own ONNX model, window 55 m (default) | all | 0.74 | 0.81 | 0.77 |
| Own ONNX model, window 40 m | inner | 0.86 | 0.47 | 0.61 |
| Own ONNX model, window 40 m | all | 0.68 | 0.46 | 0.55 |
| Colour method, crown 6.5 m (default) | inner | 0.40 | 0.79 | 0.53 |
| Colour method, crown 6.5 m (default) | all | 0.32 | 0.71 | 0.44 |

* **The window that was best on the maintainer's data (40 m) is much worse here.** Test the window on your own images.
* The colour method reports more than two positions for each true palm on this data: use it only as a rough draft.
* One plantation, one season and one camera. The tiles are smaller than the window, so results on a whole orthomosaic
  may differ.

### Gaps in plantations

Synthetic planting patterns with known gaps: precision 1.00 for a regular pattern (0.95 with 10 % position noise),
recall of inner gaps 0.91 to 1.00, and 0.98 on 140,324 trees (52 s). Real stands are less regular.

## Version 0.1.2 candidate: accuracy checks

Measured on public data only (except where stated), with the scripts named. Data stays outside the repository; the
scripts download it. No threshold was changed to raise a number on a test set.

### Natural forest: tree detection (`scripts/fetch_neon.py`, `scripts/validate_neon.py`)

NeonTreeEvaluation (Weinstein et al. 2021, [doi:10.5281/zenodo.5914554](https://doi.org/10.5281/zenodo.5914554),
CC BY 4.0): 189 plots with RGB at 0.1 m, matched against the annotated crown boxes. Sites alternate between a
development and a test set.

| Set | Crown diameter | Precision | Recall | F1 |
| --- | --- | --- | --- | --- |
| Development (95 plots) | 10 m (default) | 0.76 | 0.20 | 0.31 |
| Development | 5 m | 0.58 | 0.53 | 0.55 |
| Test (94 plots) | 10 m (default) | 0.73 | 0.13 | 0.23 |
| Test | 5 m | 0.58 | 0.38 | 0.46 |

0.1.1 and 0.1.2 give the same numbers here: the new texture test for smooth surfaces costs nothing on these forests.
**The crown diameter matters more than anything else**; the median annotated crown is 3.6 m wide.

Not adopted: a coarse texture test (no gain), and requiring a shadow beside each tree (precision 0.76 to 0.79, but
recall 0.20 to 0.16 to 0.18). On one drone image with floating plants the shadow rule removed 6 of 10 false points and
25 to 40 real canopy positions. Floating vegetation is therefore not told apart from crowns by colour: draw it as an
area to leave out, or use a height model.

### Canopy gaps (same plots, truth: LiDAR canopy height below 2 m, after Brokaw 1982)

| Set | Precision (area) | Recall (area) | F1 |
| --- | --- | --- | --- |
| Development | 0.56 | 0.71 | 0.62 |
| Test | 0.69 | 0.87 | 0.77 |

No change. Telling shadow from gap by darkness gave no gain (F1 0.63 to 0.65), and dark places that are true gaps are
almost absent in these plots, so the sample cannot decide it. Use a canopy height model when shadows matter.

### Road extraction (`scripts/validate_roads.py`)

Eleven areas of 0.5 m images from OpenAerialMap (CC BY 4.0), truth from OpenStreetMap (ODbL) tracks and minor roads,
buffer 10 m, **Assess road accuracy** method. OpenStreetMap is incomplete, so correctness is a lower bound.

| Set | Method | Completeness | Correctness | F1 | Lines |
| --- | --- | --- | --- | --- | --- |
| Development (6 areas) | Bare land, default (0.1.1) | 0.11 | 0.06 | 0.08 | 15.9 km |
| Development | Bare land, strips from 2 m at 0.5 m | 0.19 | 0.10 | 0.13 | 30.5 km |
| Development | **Thin lines (new)** | 0.49 | 0.44 | 0.46 | 9.1 km |
| Test (5 areas) | Bare land, default (0.1.1) | 0.16 | 0.12 | 0.14 | 10.1 km |
| Test | Bare land, strips from 2 m at 0.5 m | 0.22 | 0.16 | 0.18 | 19.9 km |
| Test | **Thin lines (new)** | 0.26 | 0.31 | 0.29 | 6.0 km |

Thin lines are a second choice, not a new default: more than half of the lines are still wrong or unmapped, and the
method looks only for lines less green than their sides. The bare-land mask misses narrow roads (in most development
areas under half of the mapped road points lie within 5 m of it). Gap closing over 6 m did not help. Synthetic forest
and bare field give no lines. Continuity of the network was not measured on its own.

### Plantation rows: missed tree or empty position

Features of the image at a gap separate a missed palm from an empty position weakly (AUC 0.5 to 0.7), so none was
adopted. The tool can instead take a second, weaker detection. Check on private labelled tiles **that the model was
tuned on, so optimistic**; of 147 gaps 36 (24 %) held a labelled palm:

| Confidence: detection / weaker | Precision of "possible missed tree" | Recall | Unflagged gaps with a palm |
| --- | --- | --- | --- |
| 0.50 / 0.25 | 0.63 | 0.72 | 9 % |
| 0.50 / 0.10 | 0.55 | 0.89 | 4 % |
| 0.70 / 0.25 | 0.70 | 0.82 | 13 % |

Both classes are candidates; neither is proof.

### Burn severity and vegetation change (`scripts/validate_change.py`)

Sentinel-2 L2A (contains modified Copernicus Sentinel data), windows of 5 x 5 km: one wildfire and pairs where nothing
happened. Clouds and shadows are masked first with the scene classification. Share of the valid area:

"As 0.1.1" keeps water and applies no offset; the other columns are 0.1.2 options. "Offset" uses the north-west 1 x 1 km
of the window as the area known to be unchanged.

| Pair | Burned: as 0.1.1 | water left out | + offset | Vegetation loss: as 0.1.1 | + unchanged area |
| --- | --- | --- | --- | --- | --- |
| Wildfire, June to October 2021 | 77.6 % | 80.2 % | not used (the square burned) | 61.6 % | not used |
| Nothing, June 2019 to June 2020 | 4.1 % | 4.1 % | 4.2 % | 1.5 % | 1.5 % |
| Nothing, June to October 2020 | 5.8 % | 6.0 % | **14.1 %** (worse) | 4.6 % | 5.0 % |
| Nothing, beech forest, July 2020 to June 2022 | 1.3 % | 1.4 % | 1.3 % | 1.1 % | 1.0 % |
| Nothing, beech forest, July to November 2020 (leaf fall) | **89.3 %** | 91.0 % | 11.0 % | **84.4 %** | 0.6 % |

* "Burned" area on water falls from 31.2 ha to 0.5 ha on the fire pair (water as classed by Sentinel-2). The share goes
  up there because water also leaves the total.
* **Dates matter most.** Without a fire, leaf fall alone reads as 89 % burned and 84 % vegetation loss, and no tool can
  see that from two images. Compare the same season.
* An offset from a comparable area removes most of such a shift (burn 91 % to 11 %, loss 84 % to 0.6 %).
* An offset from an area that is **not** comparable makes things worse (June to October: 6 % to 14 %). The square was
  chosen blindly. The default takes no offset; the tool warns when a burn offset exceeds 0.1.

## Other hosts against the QGIS result, 29 December 2026

Agreement between hosts, not accuracy: each is compared with the QGIS calculation on the same input.

| Host | Input | Result |
| --- | --- | --- |
| RustGIS 0.13.0, Extract Narrow Tracks | public orthophoto, 1800 x 1800 pixels of 0.10 m | 3 lines in both; distance between them median 0.000 m, mean 0.05 m, largest 1.0 m; 4 s |
| GeoLibre 3.16.0, biomass from DBH | 30 synthetic trees | totals equal to the third decimal (tonnes) |

The pixel values of the 1 m working grid are identical; the mask differs only within 17 m of the right and bottom edge,
where QGIS has one row and column more.

## Tokens of the AI Assistant, 29 December 2026

Gemini `models/gemini-3.5-flash-lite` (free tier), QGIS 3.44.5, made-up data (30 trees, 2 blocks), two questions in one
chat: (1) which layers are open, how many features and which fields; (2) calculate volume, biomass and carbon per tree
into new layers and give the totals. Both builds were allowed to create layers. Tokens as the service reports them.

| | Build before | New build |
| --- | --- | --- |
| Question 1: sent / received | 16,122 / 321 | 6,297 / 290 |
| Question 1: tool calls, seconds | 3, 24.5 | 3, 15.8 |
| Both questions: sent / received | 106,851 / 1,286 | 33,204 / 835 |
| Both questions: tool calls | 16 | 8 |
| Question 2: seconds | 49.4 | about 22.7 (without the wait at one "high demand" error) |

This is **one run of each**, so read it as an order of magnitude. Other runs of question 2 with the new code sent
26,907 to 46,206 tokens (8 to 12 calls, 39 to 71 s), against 90,729 before: between half and 70 % less. The 174,000
tokens reported earlier are not comparable: that conversation had more messages, with refusals and retries.

Results were the same before and after: volume 33.850 m3, basal area 2.906 m2, above-ground biomass 19.688 t,
below-ground 4.135 t, carbon 11.197 t, CO2e 41.055 t (`treevolume` and `treebiomass`, Chave 2014), equal to the sums of
the layers. **One run chose another method** (`volumebiomass`, expansion factor 1.74): total biomass 42.760 t, carbon
20.097 t. The arithmetic was right; the choice is the model's, and the answer must be checked for it.

Where the tokens went and what changed: all 41 tool definitions were sent with every step (now about a third, more on
demand, except for Claude), the list of forestry tools came with every description (now names by topic), long parameter
help and old tool results are shortened, the model is told not to read layers again after a run, and steps and tokens
have a limit. The whole conversation is still sent with every step; Claude reads it from its cache.

### Second round: fewer tools at first, but methods in the results

Characters that go with **every** step of a service in OpenAI format (instructions and tool definitions) fell from
10,374 to 9,304 (about 10 %), because the two map tools now come on demand. In return, the result of a forestry run now
carries its method and assumptions: 366 → 1,002 characters for `treevolume` and 515 → 1,427 for `treebiomass`. After
two such runs in one chat the saving is used up. One run of the calculation question in agent mode sent 48,207 tokens
and received 916 (11 calls, 57 s), which is not less than the runs above. **No further saving can be claimed.**

### Release check: shorter results, but options kept

Method and values in a forestry result are shorter: 624 → 329 and 900 → 467 characters, the whole result 1,002 → 707
(`treevolume`) and 1,427 → 994 (`treebiomass`). Instructions and tool definitions of every step are 9,342 characters.
Earlier results of an algorithm description are now kept up to 3,000 characters instead of being cut to 400: this costs
some tokens and was needed, because the model guessed an equation number without them. Tokens of single questions are
in [TESTING.md](TESTING.md); they are single runs, not a comparison.

## Not measured

Linux, macOS, a GPU, images larger than the table shows, continuity of extracted road networks, and field accuracy of biomass,
carbon or volume (these depend on your equations).

## Tiled output regression, Windows QGIS 4.4.0

An 8192 × 8192 synthetic two-band byte raster with NIR equal to three times positive red gave NDVI min and max
of 0.5. One run took 12.23 s, with 16 progress events and 625 MB process peak. Unsupervised classification on
the same input was cancelled after progress crossed 3%, returned in 0.23 s and left no destination (470 MB peak).
These are observations from one machine. A previous large-raster test reached about 1.7 GB for classification
and detection. No independent reference crowns were confirmed. In particular, geographic overlap with GPS points
is insufficient evidence of crown position, so real-world precision and recall remain unknown.

### Tree counting, RustGIS against QGIS, 29 December 2026

Public CC BY 4.0 oil palm crop, palm settings: QGIS 89, RustGIS 88. Without resampling, 8 of 8 combinations of image
variant and stand type gave equal counts and positions; with resampling, 12 combinations differed by at most one tree
([testing](TESTING.md)). This compares two programs, **not** either of them with the field.
