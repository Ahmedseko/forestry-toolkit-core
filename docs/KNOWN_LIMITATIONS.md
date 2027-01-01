# Known limitations

## Not tested

* macOS. Check the CI run for the exact Linux images and revision.
* Live NASA FIRMS requires an owner-supplied map key. STAC returned items from two public services on 27 December 2026.
* The assistant with Claude, OpenAI, another service in OpenAI format, Ollama or LM Studio. Only Gemini (free tier,
  one model) was tried for real; the others only against a stand-in service on this computer.
* The MCP server with Claude Desktop, Codex or the window of the MCP Inspector. The Claude Code CLI was tried over HTTP
  with 0.1.2 on 1 January 2027; the stdio bridge and the command line of the Inspector only with an earlier build of 0.1.2.
* Display scaling above 100 % on Windows: 125 % and 150 % were only simulated with `QT_SCALE_FACTOR`. Screen readers
  were not tried.
* The rate limit and timeout messages of the assistant against a real service (tried in the running program with a
  stand-in service on this computer, with the time limit shortened).
* ONNX models on a GPU. The CPU path is tested with small test models.
* Field accuracy on independently labelled crowns. See [BENCHMARKS.md](BENCHMARKS.md) for measured raster workloads.

## Methods: check before you report numbers

* **Experimental tree detection** by image colour has no ground truth for natural forest. Defaults for oil palm were chosen on
  labelled tiles; dense, overlapping or shaded crowns are undercounted. Snow, desert or bare scenes can mislead the
  automatic scale. In natural forest set the crown diameter to your stand: with the default of 10 m most of the
  annotated crowns of a public test set are missed (see [BENCHMARKS.md](BENCHMARKS.md)). Floating plants are not told
  apart from crowns.
* **Colour-only vegetation** (tree detection, crowns, canopy cover) needs texture, so flat water is left out. Waves,
  grass, crops and green algae with texture can still be counted; a near-infrared band or a height model is needed there.
* **Canopy gaps** from colour can take a deep shadow for a gap; use a canopy height model when that matters.
* **Road extraction** from colour confuses bare soil, river banks and yards with roads and misses roads under trees.
  By default strips narrower than 4 m are removed, so a footpath or a single track needs a smaller value of "Drop strips narrower than"
  and a finer "Working pixel size" (advanced parameters). The thin-line method finds more narrow tracks, but on public
  test areas about two of three of its lines matched no mapped road: it is a draft to check.
* **Burn severity** classes are example limits from forest fires in the western United States; calibrate them. Images of different seasons can read as burned or as vegetation loss
  over most of the map (measured: leaf fall alone, 89 % "burned"). A dNBR offset or unchanged area helps only when it is
  comparable with the rest of the scene; otherwise it can make the result worse.
* **Biomass and carbon** are estimates from published equations. Defaults to confirm for your forest: biomass
  expansion factor 1.74 (Brown 1997, broadleaved forest with 190 t/ha stem biomass or more) and below-ground ratio
  0.21 (IPCC 2019, tropical rainforest in Asia). The IPCC 2019 below-ground ratios were
  confirmed only from secondary reprints (see [TESTING.md](TESTING.md)); verify them against the original before you use
  results for carbon accounting. The oil palm equation of Migolet 2020 comes from 18 old palms of one plantation. No national rule is applied by default.
* **Chave 2014 without height** is kept as published (Chave et al. 2014, equation 7). The authors' R package BIOMASS
  uses a refitted equation, so the two give different numbers (below: AGB in kg, D in cm, rho in g/cm3, E the stress):
  * plugin (paper): `exp(-1.803 - 0.976 E + 0.976 ln rho + 2.673 ln D - 0.0299 ln2 D)`
  * BIOMASS: `exp(-2.024 - 0.896 E + 0.920 ln rho + 2.795 ln D - 0.0461 ln2 D)`
  * BIOMASS compared with the plugin, D 5-212 cm, E -0.1 to 0.5: -4.5 % to +8 % at rho 0.6, about -7 % to +12 % for
    rho 0.3 to 0.9.
  State which one you used when you compare with results from R.
* The lower diameter limit of Manuri 2016 (13 cm) was not found in the main text of the paper.
* **Plantation gaps** marked as possibly missed tree or empty position are candidates, not findings.
* **Volume** with a form factor of 0.7 holds for bole height of dipterocarps; use local values or a volume equation.
  Indonesian log rounding rules are not applied.
* **Drone plans** do not know obstacles such as tall trees or towers, airspace rules or local law. Check every mission before flying.
* **NASA FIRMS**: hotspots are detections, not confirmed fires. The Suomi NPP and Terra satellites have announced
  ends of observation (2026); choose other sources after that.

## Independent check of oil palm detection

On public tiles from a plantation that neither the model nor the defaults had seen (640 crown boxes, match within 2 m):

* The **F1 of 0.89** belongs to the maintainer's own ONNX model, which is **not part of the plugin**, at a 55 m window,
  and counts only palms 3 m or more from a tile edge. Counting every palm the F1 is **0.77**.
* At a 40 m window the F1 of the same model fell to 0.61.
* The colour method, which the plugin has without a model, had an F1 of 0.53 (inner) and 0.44 (all): more than two
  positions reported for each true palm.
* One plantation, one season, one camera, tiles smaller than the window. It does not show how accurate the tool is on
  other plantations. Compare with a sample counted in the field. Method: [BENCHMARKS.md](BENCHMARKS.md).

## The program

* Messages in the log panel, many error messages and the HTML reports are in English. Tool names, parameters and help
  are in English and Indonesian.
* AI clients cannot run tools that export folders, change styles directly, read photo folders, or load ONNX models
  (`exportlayers`, `layerstyle`, `projectreport`, `photofootprints`, `photoocr`, `roadextraction`,
  `treedetectiononnx`). They have their own tools for reports and styles.
* A NASA FIRMS key typed into a parameter of a **Graphical Modeler** model is saved inside the model file. Leave the
  field empty to use the saved key.
* Earlier chats of the assistant can be read, not continued, and there is no export.
* The assistant proposes methods itself. In repeated runs of the same biomass question it sometimes used another
  method, with a total more than twice as high. You are asked to confirm a method before its first use in a chat (also
  when it keeps the defaults) and when it changes; a run with the same method, values and input layer is not asked
  about again, even if the data in that layer has been edited since. Read the question before you confirm it. This covers tree volume, tree biomass, volume to biomass, log volume, carbon stock,
  stand table, sample plot design, slope classes, erosion risk and tree detection from images; other tools are not asked
  about in this way. An MCP client is asked too, and is remembered until QGIS or the project closes.
* The model can read a word wrongly (the Indonesian "hutan lembap", moist forest, was run as wet forest), leave out
  values of single blocks, or describe more than it has seen. The method card shows what was really used.
* The checks of distances, coordinate systems and value ranges catch common mistakes, not every one: a wrong field
  with plausible values passes.
* An MCP client cannot be marked as local, also when its model runs on your computer.
* Distances of QGIS algorithms on a longitude/latitude layer are refused and the model is asked to reproject first.
  `layer_info` gives it the UTM zone of the layer's centre; a layer that spans several zones needs your own choice.
* In the mode "Ask before execution" one run means two questions: before it runs and before its result is sent.
* Without the Trusted or Agent mode a long task stops at every step until you answer; with a service elsewhere, the
  Trusted mode still asks before every result is sent.

## Follow-ups after 0.1.2

Recorded on 1 January 2027; nothing of this is changed in 0.1.2.

* **Method confirmation and changed layer content.** A run with the same algorithm, parameters and input layers as the
  confirmed one is not asked about again, also when the features or values of a layer were edited in between (for
  example a height column that now holds total instead of bole height). Until then: start a new chat, change the
  project or press **Stop all work** to be asked again. A possible follow-up is to take a fingerprint of the input
  layers into what counts as the same run.
* The text of a method question is long; in a short dock it has to be scrolled.
* Keyboard: a new question does not take the focus; reach it with Tab or Shift+Tab. Escape does not answer it: Tab
  to **Deny** and press Space. In the Permission Manager the boxes in the column Answer come after **Close** in the
  Tab order, and **Revoke selected** needs a chosen row (Home or the arrows, then Space).
* After **Stop all work** a waiting client is told "The user declined this"; the call is cancelled, the wording is general.
* The help panel of QGIS's own algorithm dialog is hard to read in a dark theme (QGIS style sheet, not changed).
* One access violation on "Create a field database", seen once on 29 December 2026 during a review, was not reproduced;
  the code is unchanged.

## By platform

| Platform | Main limits |
| --- | --- |
| QGIS | the sections above; 0.1.2 is experimental; Windows desktop checked by hand or script, Linux by CI only, macOS not at all |
| RustGIS | three tools; RGB counting accuracy not measured; counts can differ from QGIS by a tree because the image is resampled on a slightly different grid ([testing](TESTING.md)); Windows desktop only |
| GeoLibre | three tools on point or table-like layers; the web app was not tried; equations are a copy, held equal by tests |

## Open and unverified, 29 December 2026

* IPCC 2019 root-to-shoot ratios (defaults 0.21 and others): confirmed from secondary reprints only. Unchanged until the
  original table is read.
* Migolet 2020: equation 5 and table A1 read on the article page; table 5 not read.
* CodeQL alert `py/overly-large-range` in `core/missions.py` was dismissed as a false positive ([testing](TESTING.md)).
* One "QNetworkReply has been deleted" error on QGIS 4.4.0, not reproduced in 60 runs.
