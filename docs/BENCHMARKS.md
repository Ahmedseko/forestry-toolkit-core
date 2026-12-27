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

### Gaps in plantations

Synthetic planting patterns with known gaps: precision 1.00 for a regular pattern (0.95 with 10 % position noise),
recall of inner gaps 0.91 to 1.00, and 0.98 on 140,324 trees (52 s). Real stands are less regular.

## Not measured

Linux, macOS, a GPU, images larger than the table shows, road extraction accuracy, and field accuracy of biomass,
carbon or volume (these depend on your equations).

## Tiled output regression, Windows QGIS 4.4.0

An 8192 × 8192 synthetic two-band byte raster with NIR equal to three times positive red gave NDVI min and max
of 0.5. One run took 12.23 s, with 16 progress events and 625 MB process peak. Unsupervised classification on
the same input was cancelled after progress crossed 3%, returned in 0.23 s and left no destination (470 MB peak).
These are observations from one machine. A previous large-raster test reached about 1.7 GB for classification
and detection. No independent reference crowns were confirmed. In particular, geographic overlap with GPS points
is insufficient evidence of crown position, so real-world precision and recall remain unknown.
