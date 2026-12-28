# Known limitations

## Not tested

* macOS. Check the CI run for the exact Linux images and revision.
* Live NASA FIRMS requires an owner-supplied map key. STAC returned items from two public services on 27 December 2026.
* The assistant with real model services or local models, and the MCP server with real client programs.
* ONNX models on a GPU. The CPU path is tested with small test models.
* Field accuracy on independently labelled crowns. See [BENCHMARKS.md](BENCHMARKS.md) for measured raster workloads.

## Methods: check before you report numbers

* **Experimental tree detection** by image colour has no ground truth for natural forest. Defaults for oil palm were chosen on
  labelled tiles; dense, overlapping or shaded crowns are undercounted. Snow, desert or bare scenes can mislead the
  automatic scale.
* **Colour-only vegetation** (tree detection, crowns, canopy cover) needs texture, so flat water is left out. Waves,
  grass, crops and green algae with texture can still be counted; a near-infrared band or a height model is needed there.
* **Road extraction** from colour confuses bare soil, river banks and yards with roads and misses roads under trees.
  By default strips narrower than 4 m are removed, so a footpath or a single track needs a smaller value of "Drop strips narrower than"
  and a finer "Working pixel size" (advanced parameters).
* **Burn severity** classes are example limits from forest fires in the western United States; calibrate them.
* **Biomass and carbon** are estimates from published equations. Defaults to confirm for your forest: biomass
  expansion factor 1.74 (Brown 1997, broadleaved forest with 190 t/ha stem biomass or more) and below-ground ratio
  0.21 (IPCC 2019, tropical rainforest in Asia). Some equations were entered from secondary sources; verify them
  against the originals before you use results for carbon accounting. No national rule is applied by default.
* **Volume** with a form factor of 0.7 holds for bole height of dipterocarps; use local values or a volume equation.
  Indonesian log rounding rules are not applied.
* **Drone plans** do not know obstacles such as tall trees or towers, airspace rules or local law. Check every mission before flying.
* **NASA FIRMS**: hotspots are detections, not confirmed fires. The Suomi NPP and Terra satellites have announced
  ends of observation (2026); choose other sources after that.

## The program

* Messages in the log panel, many error messages and the HTML reports are in English. Tool names, parameters and help
  are in English and Indonesian.
* AI clients cannot run tools that export folders, change styles directly, read photo folders, or load ONNX models
  (`exportlayers`, `layerstyle`, `projectreport`, `photofootprints`, `photoocr`, `roadextraction`,
  `treedetectiononnx`). They have their own tools for reports and styles.
* A NASA FIRMS key typed into a parameter of a **Graphical Modeler** model is saved inside the model file. Leave the
  field empty to use the saved key.
* The assistant keeps the conversation in memory only; there is no export.
