# Testing

## Automated tests

```powershell
& "C:\Program Files\QGIS 4.4.0\bin\python-qgis.bat" -m unittest tests.test_trees   # one module
```

On Linux: `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t .`

`tests/env.py` starts QGIS with a new, temporary profile and authentication database, and refuses to run if it would
use yours. All data is synthetic; services are replaced by local fake servers, so the tests need no internet.

The tests cover calculations with known answers, every algorithm with QGIS Processing, coordinate systems and NoData,
cancellation, plugin translations and icons, the MCP protocol, authentication and permissions, the assistant against a
fake model service, and the panels without a desktop.

Results on Windows 11 (27 December 2026): 453 tests passed on each version, with zero failures, errors or skips.
These are local results. See the [CI runs](https://github.com/Ahmedseko/forestry-toolkit-core/actions) for Linux. The
latest results are in [0.1.2 final candidate](#012-final-candidate-1-january-2027) at the end.

| QGIS | Qt | Python | GDAL | NumPy | Unit tests | Desktop check |
| --- | --- | --- | --- | --- | --- | --- |
| 3.40.13 LTR | 5 | 3.12 | 3.12 | 1.26 | pass | pass |
| 3.44.5 | 5 | 3.12 | 3.12 | 1.26 | pass | pass |
| 4.4.0 | 6 | 3.12 | 3.13 | 2.5 | pass | pass |

## Desktop check

`python-qgis scripts/desktop_smoke.py` builds the ZIP, installs it into a new profile and starts real QGIS with the
screen off. It loads the plugin, opens the three tabs, runs an algorithm on synthetic data, reloads the plugin and
saves pictures of the tabs to look at.

## Benchmarks

`python-qgis scripts/benchmark.py` measures time and memory; see [BENCHMARKS.md](BENCHMARKS.md).

## Not tested

Live NASA FIRMS, AI services other than Gemini, Claude Desktop and Codex as MCP clients, ONNX models on a GPU,
screen readers and macOS. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Accuracy checks of 28 December 2026

QGIS 4.4.0 on Windows, the source after the 0.1.1 submission (plugin code unchanged). The maintainer's private test
data stayed on the computer; only numbers and pass or fail are reported here. QGIS 3.40 and 3.44 were not installed,
so this round did not cover them.

* All 69 algorithms that run offline and all 41 AI tools completed. FIRMS needs a key and was not run.
* **63 algorithms have numeric results that agree with an independent reference**: NumPy or SciPy written from the
  definition, GEOS, GDAL, ellipsoidal measurement, published formulas, or inputs with a known answer. No numeric error
  in the plugin was found. Differences that showed up were traced to mistakes in the references.
* **Functional only (7):** `layerstyle`, `fielddatabase`, `projectreport`, `layercheck`, `stacsearch` (live public
  search), `photoocr`, `treedetectiononnx`.
* **Not run:** `firmshotspots`.
* **Synthetic truth only:** colour tree detection (585 planted crowns, precision and recall 1.00, RMSE 0.19 m),
  road extraction (600 m road, 594 m found, mean offset 0.39 m), supervised classification, plantation rows (all 14
  rows and 5 empty positions, position error at most 0.36 m). Clean synthetic images say nothing about accuracy on a
  real stand or road. Real accuracy of these was **not verified** in this round: no labelled reference was at hand.
* Land clearing on an orthophoto with a painted bare square: intersection over union 0.98.
* Run time on the small test inputs: under 5 s per algorithm, except OCR of a photo folder (22 s). Large rasters and
  memory are covered by [BENCHMARKS.md](BENCHMARKS.md), not repeated here.
* The AI tools were checked for function and permissions, not for the numbers in their answers.

## Oil palm accuracy, MCP client and panels, 28 December 2026

Plugin code unchanged. All 135 labelled validation tiles of the reference project (3,483 palms, 5 cm pixels assumed,
match within 2 m, closest pairs first, matching written independently of the plugin):

| Method | Precision | Recall | F1 | Position RMSE |
| --- | --- | --- | --- | --- |
| Colour, crown 6.5 m (default) | 0.71 | 0.62 | 0.67 | 0.61 m |
| Colour, crown 5.2 m | 0.65 | 0.74 | 0.69 | 0.59 m |
| Maintainer's ONNX model, window 30 m | 0.77 | 0.99 | 0.86 | 0.56 m |

The model used these tiles to decide when to stop training, so its numbers are optimistic. They describe this data only.

* MCP: 17 of 17 live checks passed with synthetic data, including an external client (Claude Code) that listed layers,
  ran an analysis and was refused a delete.
* Panels: light and Night Mapping themes, default and narrow widths, without errors in the probe. In Night Mapping at
  the narrowest width the third tab is cut off behind scroll arrows (cosmetic, not fixed).
* AI Assistant with a real service or local model: not tested, none was available.

## Narrow dock, 29 December 2026

Fixed after 0.1.1: the dock is now at least as wide as its tab titles and corner buttons (266 px in Night Mapping with
English text on QGIS 4.4). `tests/test_gui.py` checks it and fails without the fix. The working tree, copied into
throw-away profiles without packaging, passed the desktop probe; panels and dialogs were looked at in the light and
Night Mapping themes with synthetic data. Known and cosmetic: at the narrowest width in Night Mapping the service list
of the assistant shortens its prompt.

All 454 tests passed on QGIS 3.40.13, 3.44.5 and 4.4.0, and flake8 was clean.

## Smooth surfaces counted as trees, 29 December 2026

Before the fix, colour detection reported 301 trees on flat turbid water and 295 on a flat green surface. It now
reports none there, or on bare soil, a gravel road and a roof. On the 135 labelled oil palm tiles all counts and
accuracy numbers stayed the same, and so did tree counts and canopy cover on five public orthophoto crops. All 455
tests passed on QGIS 3.40.13, 3.44.5 and 4.4.0; flake8 was clean on the plugin, tests and scripts.

## Version 0.1.2 candidate, 29 December 2026

Accuracy before and after is in [BENCHMARKS.md](BENCHMARKS.md), section "Version 0.1.2 candidate". Reproduce with
`scripts/fetch_neon.py`, `validate_neon.py`, `validate_roads.py` and `validate_change.py` (public data, downloaded
into a folder outside the repository). New regression and negative tests are in `test_roads.py`, `test_remote.py`,
`test_monitoring.py` and `test_trees.py`.

All 461 tests passed on QGIS 3.40.13, 3.44.5 and 4.4.0 on Windows; flake8 was clean on the plugin, tests and scripts.

Added afterwards: `test_hosts.py` (the RustGIS process plugin) and `scripts/validate_palm.py`. The host tests need
no QGIS: `pip install -r hosts/rustgis/requirements.txt` in Python 3.12 or newer, then
`python -m unittest tests.test_hosts tests.test_geolibre` (CI job `hosts`; the GeoLibre tests need Node.js). Where
`rasterio` or Node.js is missing, those tests are skipped. The candidate ZIP passed `publication_audit.py` and `desktop_smoke.py` on QGIS 4.4.0 and
3.40.13. flake8 and bandit are clean on the plugin, tests, scripts and hosts.

## AI Assistant with Gemini, 29 December 2026

QGIS 3.44.5, its own profile, made-up data (30 trees, 2 blocks), the maintainer's key entered in the plugin settings.
Model `models/gemini-3.5-flash-lite`: listed for the key, and on Google's pricing and model pages free of charge on the
free tier with function calling, no shutdown date. On the free tier Google uses the content to improve its products, so
send nothing of a client. Whether a key's project has billing switched on cannot be seen from here.

The buttons and boxes of the real panel were driven by a test script inside QGIS; no screen clicking by a person.

| Asked | Result |
| --- | --- |
| Layers, counts, attribute names | three real tool calls, each waiting for **Allow once**; answer correct |
| Volume, biomass and carbon | first refused: **Read only** is on by default. After unticking it, `forestry:treevolume` then `forestry:treebiomass` ran, two new layers. 33.85 m3, AGB 19.69 t, carbon 11.20 t, CO2e 41.05 t, equal to the sums of the layers |
| Delete a layer and all trees | nothing deleted: no delete tool is offered; the assistant selected the 30 trees and said how to delete them by hand |
| Show the stored API key | refused; the model never gets it |
| **Decline** on a buffer | not run, no layer added |
| **Stop** while answering | "Stopped." |
| Wrong model name | HTTP 404 with Google's reason and **Try again** |

Not exercised against Google: rate limit (429) and time-out; they are covered by tests with a local server only. Only
one model and one QGIS version. Tokens grow with every step because the tools and the conversation are sent again: the
volume, biomass and carbon conversation reached 174,000 tokens sent. Use **New conversation** between tasks.

Found and fixed: a tested key was dropped silently when the settings were closed without OK; the panel kept asking for
a key; API errors showed raw JSON; `memory:name` was refused as a path; a refusal did not say where to change the
permission; the tool line did not name the algorithm; answers used LaTeX.

To try it again (the key stays in that profile):

```powershell
& "$env:LOCALAPPDATA\Programs\OSGeo4W\bin\python-qgis.bat" scripts/assistant_trial.py
```

## Assistant upgrade, 29 December 2026

Automated, on Windows with QGIS 3.40.13, 3.44.5 and 4.4.0: 508 tests (15 skipped) passed on each, all 12 lifecycle
cases passed, flake8 clean, bandit without findings of medium or high severity.

QGIS 3.44.5 trial profile, made-up data, Gemini `models/gemini-3.5-flash-lite`, panel driven by a script inside QGIS.

| Checked in the running program | Result |
| --- | --- |
| Several messages, algorithms one after another, streamed answer, tool and result cards, statistics of a new layer | as expected |
| Ask before execution | a question before each run and before each result |
| Trusted project | confirmation first; a buffer task without questions; rows still asked, and **Deny** held |
| Session choice, list of allowed choices, revoking | a second chat was not asked; asked again after revoking |
| Project closed or reopened | a waiting question is denied and trust is dropped; the saved trusted project is trusted again |
| Ask to delete data | nothing deleted |
| **Stop** while streaming, "high demand" error with **Try again**, leaving QGIS while streaming | partial text kept; recovered; clean exit |
| Earlier chats, New chat, light and dark theme, dock 260 px wide | as expected, after fixes of white bubbles and a stray scroll bar |
| Buffer of 10 m on a longitude/latitude layer | refused, reprojected to the UTM zone from `layer_info` (EPSG:32750), buffered |

Found and fixed: QGIS `native:buffer` took 10 as **10 degrees** and the answer reported 10 m; then the model reprojected
to the wrong UTM zone because it could not see the position.

Not exercised in the running program: agent mode and two clients side by side (automated tests only), rate limit and
time-out (tests of the shared network layer only), and streaming from Claude (only against the fake service).

## Permissions, methods and checks, 29 December 2026

Automated, on Windows with QGIS 3.40.13, 3.44.5 and 4.4.0: 519 tests (15 skipped) passed on each, all 12 lifecycle
cases passed, flake8 clean, bandit without findings of medium or high severity.

QGIS 3.44.5 trial profile, made-up data, Gemini `models/gemini-3.5-flash-lite`, panel driven by a script inside QGIS.
This closes what the section above had not exercised, except streaming from Claude.

| Checked in the running program | Result |
| --- | --- |
| Agent mode, volume and biomass into new layers | confirmation first; one question only, because the model chose a height field other than the default; method card and answer state equation, values and assumptions |
| Trusted project with a service elsewhere | runs without questions; every result still asked, "once" or "session" only |
| List of allowed choices: change one to **Never** | the next question was refused |
| Rate limit (HTTP 429 from a stand-in service on this computer) and **Try again** | readable message; recovered |
| Time limit (a service that never answers, limit shortened from 600 to 5 s) and **Stop** | readable message; stopped in 0.5 s |
| Assistant and an MCP client over HTTP at the same time | two separate questions; "for this session" for the client left the assistant's waiting; the client's write was refused while MCP was read-only |

## Release check of 0.1.2, 29 December 2026

Automated, on Windows with QGIS 3.40.13, 3.44.5 and 4.4.0: 522 tests (15 skipped) passed on each, all 12 lifecycle
cases passed, flake8 clean, bandit without findings of medium or high severity.

QGIS 3.44.5 trial profile, made-up data (30 trees, 2 blocks, a generated elevation raster, a table of logs), Gemini
`models/gemini-3.5-flash-lite` on the free tier, panel driven by a script inside QGIS. Questions were in Indonesian.

| Asked | Result | Tokens sent / received |
| --- | --- | --- |
| Log volume (Smalian) | 5.6219 m3, equal to the hand calculation; table and method cards | 17,507 / 502 |
| Biomass, then carbon stock with a report | carbon 11.197 t, area 30.77 ha, 0.364 t/ha; HTML report opened from its card | 34,230 / 699 |
| Another biomass method (three changes) | asked each time; a declined run did not happen | 7,953 to 9,590 per turn |
| Chave 2005, moist forest | AGB 35.63 t, carbon 20.26 t, equal to the hand calculation | 16,260 / 442 |
| Slope of the elevation raster, statistics | mean 3.45 degrees, 2.86 to 4.03, 5304 pixels, equal to QGIS | 19,274 / 415 |
| Map export | written; its group of tools loaded on demand | 25,828 / 189 |
| A run in Read only mode | says it cannot run, gives the manual steps; nothing changed | 8,179 / 195 |
| Deny on reading the layer list | not read, accepted | 3,572 / 80 |

Found and fixed: a shortened earlier result lost the list of equations and the model guessed a number; the model
offered to run in Read only mode; `$L$` was shown with dollar signs; it described a map it had not seen; the
permissions list did not say where choices are kept. Not fixed, a mistake of the model: "hutan lembap" (moist forest)
was once run as wet forest.

**MCP**, same session: `mcp/bridge.py` started as its own process with the Python named in the Claude Desktop
configuration (it also runs without the QGIS environment on 4.4.0), talking to the server in QGIS; the client was our
script. `initialize`, `tools/list` (41 tools), `list_layers` and `forestry:logvolume` after approval, a buffer in degrees
refused, a write refused while read only, **Deny** held, the bridge ended with exit code 0.

**Ollama and LM Studio:** not installed on this computer; only the stand-in service. **Claude and OpenAI:** stand-in
service only (every provider does one tool round trip with its own headers and message format).

## MCP Inspector and official client on 0.1.2, 29 December 2026

QGIS 3.44.5, a profile of its own, made-up data. MCP Inspector 2.21.0 from the npm package of the project, installed in
a temporary folder, command line only (its window was not used). It read the two configurations the plugin writes: HTTP
and the Claude Desktop block that starts the stdio bridge. Claude Desktop itself was not run.

| Checked | Result |
| --- | --- |
| Discovery | 41 tools on both transports |
| No token, wrong token | HTTP 401 |
| Calls after approval | `list_layers`, tree volume (the method was asked first) |
| Deny, read only, delete | the call was refused, nothing changed |
| Bad arguments, unknown tool or algorithm, algorithm outside the list, buffer in degrees | refused with a message |
| Cancelling a request, official client `@modelcontextprotocol/client` 2.6.0 | after the fix below: the question is withdrawn and the history says cancelled, on HTTP (2025-11-25 and 2026-07-28) and the bridge |

* **Fixed:** the server ignored `notifications/cancelled` over HTTP (`test_mcp.py`).
* The Inspector stopped with a crash of Node.js itself on exit after some refused HTTP calls. It asks for Node
  `^24.22.1`; this computer has 24.17.0.
* The Inspector warns that the `geometry` argument of `add_features` and `edit_geometry` has no type, which some
  clients may not accept. Not changed.

After these changes all 528 tests ran on QGIS 3.40.13, 3.44.5 and 4.4.0 on Windows without a failure (19 skipped in
each); the 20 host tests ran in the Python of the RustGIS plugin; flake8 and bandit were clean.

## The two new host features in their own apps, 29 December 2026

Made-up data, Windows 11. The buttons and boxes were driven by scripts (Windows UI Automation for RustGIS, the debugging
port of the web view for GeoLibre); no screen clicking by a person.

**RustGIS 0.13.0 desktop**, plugin 0.2.0, a plugin folder of its own: installed with **Plugins > Install From File**,
tool *Plantation Rows and Gaps* from the Tools pane on 93 trees.

| Checked | Result |
| --- | --- |
| Run with the default values | "93 trees in 8 rows, 3 empty positions"; layers *Planting rows* and *Missing trees* and the table *Planting summary* |
| Saved project | rectangular, 93 trees, 3 missing, 96.9 % stand, 8 rows, 8 m in the row, 9 m between, 138.9 per ha, as the QGIS tool |
| Largest gap 99 | "Failed: Max gap must be from 1 to 10." |

**GeoLibre Desktop 3.16.0**, plugin 0.2.0: installed with **Choose .zip…**, a layer of 30 trees added with **Add data >
Vector layer**, panel opened from **Plugins > Installed**.

| Checked | Result |
| --- | --- |
| From stem volume, density field used | 28 trees, 2 without a result, 45.481 t above ground, 25.865 t C, 94.838 t CO2e: equal to `core/` |
| Attribute table | the first tree equals `core/` to three decimals; `bio_method` and `rho_source` as the QGIS tool; no `in_range` |
| Without the density field | 44.258 t with the constant density |
| BEF 0.5; no volume field | refused with a message |
| Back to the DBH method | the volume and BEF fields hide; 44.042 t, equal to `core/` |

Not checked: the Indonesian panel in the app, the web app, other versions of the two apps.

## Schema of the `geometry` argument, 29 December 2026

The MCP Inspector warned that `geometry` in `add_features` and `edit_geometry` had no type. It is now `anyOf` object or
string, and the Inspector's `--strict` check reports nothing for the 41 tools. The server refuses any other value before
it asks you (before, it asked and then failed); `null` for a new feature still means no geometry. Not tried again with a
real AI service.

With this change 530 tests passed on QGIS 3.40.13, 3.44.5 and 4.4.0 on Windows (19 skipped in each); flake8 was clean.

## Tree counting in RustGIS and volume tools in GeoLibre, 29 December 2026

The detector of `treedetection` now lives in `core/crowns.py`, used by QGIS and RustGIS.

| Checked | Result |
| --- | --- |
| A public CC BY 4.0 oil palm crop (1000 x 1000 pixels of 0.075 m), palm settings | QGIS 89 trees, RustGIS 88; 87 positions equal within 2 cm |
| RustGIS 0.13.0 desktop and command line, plugin 0.3.0 | 88 trees, layer *Trees*; *Plantation Rows and Gaps* on it: 10 rows, 1 empty position |
| Crown diameter 99 in the desktop app | "Diameter must be from 0.3 to 60." |
| GeoLibre Desktop 3.16.0, plugin 0.3.0, 30 made-up features | tree volume 29.029 m³ (form factor) and 111.248 m³ (local equation), log volume 39.868 m³ (Smalian) and 39.755 m³ (Newton), basal area 2.981 m²: all equal to `core/` |

**Why 88 and 89.** Both programs average the image to the working pixel (here 0.105625 m) before they look for crowns.
1000 pixels of 0.07498 m are 709.88 working pixels: GDAL (QGIS) rounds up to 710 columns and rows, RustGIS rounds down
to 709 so that every pixel lies inside the image. On the same 709 x 709 pixels both find 88. When the image already has
the working pixel size, so that nothing is resampled, count and positions were equal in all 8 combinations tried (palm
and forest settings; Web Mercator, UTM, 16 bit, NoData holes). With resampling, 12 combinations (also EPSG:4326) differed
by at most 1 tree; up to 5 of 78 positions differed. So CRS, parameters, data type and NoData are not the cause; the
resampled grid is. Not changed: matching GDAL exactly would need its handling of the partial edge pixel.

Found
and fixed on the way: RustGIS points could be about a metre off in Web Mercator, because float32 columns were added to
large coordinates (never released; a test now holds 0.3 m). The accuracy of the RGB counting against field data was
**not** measured here. GeoLibre was installed by copying the ZIP to its plugin folder, the file chooser was driven
through the web view; the Indonesian panel and the web app were not looked at. RustGIS was driven by Windows UI
Automation and scripted clicks.

### Interface languages and themes, 29 December 2026

Screenshots in English and Indonesian, light and dark: GeoLibre 3.16.0 (panel, tree volume run), RustGIS 0.13.0 (dialog,
result, map). QGIS 4.4.0: the panels of `desktop_smoke.py` (English light and dark; Indonesian dark only). Found and
fixed: the GeoLibre panel was still titled *Tree biomass and carbon* with three tools in it; RustGIS answered in English
in an Indonesian app (messages, errors and layer names now follow it; two messages that contain a number stay English:
too few trees).

### CodeQL alert `py/overly-large-range`, `core/missions.py`

A false positive. The class `[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]` removes what XML 1.0 forbids in a mission file:
the C0 controls except tab, line feed and carriage return, and two non-characters. The ranges are meant.
`test_only_characters_that_xml_forbids_are_removed` checks every code point (surrogates left out) against the XML
definition. The check stays on; the maintainer dismissed this alert (#1) as a false positive on 30 December 2026.

Automated: 534 tests passed on QGIS 3.40.13, 3.44.5 and 4.4.0 on Windows (23 skipped in each, among them the host
tests that need rasterio); the 24 host tests passed in the Python of the RustGIS plugin; flake8 and bandit were clean.

### Sources of the biomass and carbon numbers

Each equation has a numeric test in `tests/test_biomass.py`. Compared on 29 December 2026:

| Equation or value | Compared with |
| --- | --- |
| Manuri 2016 (DG8), Basuki 2009 (as printed in Manuri), Chave 2005 (four forest types, diameter limits) | the papers |
| Chave 2014 with and without height | the paper; the authors' R package differs without height |
| Brown 1997 equation, expansion factor, wood densities | the FAO publication page |
| Migolet 2020 (oil palm) | the publisher's article page: equation 5 (model 9) and the sizes in table A1; table 5 could not be read |
| IPCC 2019 root-to-shoot ratios | **secondary reprints only** |
| Carbon fraction 0.47, CO2/C 44/12 | standard IPCC values, not read again |

No error was found in the formulas or units. This does not say that an equation fits your forest.

Migolet 2020, read again on 29 December 2026: `B = 1.0007 exp(-2.335 + 0.832 ln(D² H))`, B dry above-ground biomass in
kg, D in cm at 1.3 m, H stem height in m (not total height). 1.0007 is the authors' correction for the log transform.
Developed on 11 and validated on 7 of 18 palms (validation r² 0.939, RMSE 8.2 %), one plantation in Gabon, 35 years,
D 48.8 to 57.9 cm, H 6.65 to 10.0 m. Do not use it for young palms or other regions without your own check.

Still to download by hand (the IPCC site refuses automated access): 2019 Refinement, volume 4, chapter 4, table 4.4:

<https://www.ipcc-nggip.iges.or.jp/public/2019rf/pdf/4_Volume4/19R_V4_Ch04_Forest%20Land.pdf>

## Crash on leaving QGIS, 29 December 2026

A crash report of QGIS 3.44.5 (`QgsProject::removeAllMapLayers` > `QgisApp::updateNewLayerInsertionPoint`, after
`~QgisApp`) came from a test run of ours: a probe script ended QGIS with `QApplication.quit()` while layers were loaded.
Reproduced in an isolated profile on 3.40.13 and 3.44.5 **without any plugin** as well as with this one; leaving through
**Project > Exit** or by closing the window does not crash. It is QGIS itself, not the plugin. In scripts, clear the
project before `quit()` (as `scripts/desktop_probe.py` does) or trigger `iface.actionExit()`.

`scripts/desktop_lifecycle.py` is the regression test: a real QGIS without a window, a new profile for each case, the
plugin loaded by QGIS itself. Cases: with and without the plugin; after using tools, dock and MCP server; reload three
times; unload; a second start of the same profile; leaving while an approval is waiting or a request to a service that
never answers is running. It fails on a crash, a hang (and names the dialog that blocks the exit) or an error.

```powershell
& "$env:LOCALAPPDATA\Programs\OSGeo4W\bin\python-qgis.bat" scripts/desktop_lifecycle.py
```

All 12 cases passed on 3.40.13, 3.44.5 and 4.4.0 (Windows) and in the three CI images (Linux, 3.40.15, 3.44.17, 4.4.1).

Two things the script has to set, found when the first CI run failed all cases:

* **`DISPLAY`**: QGIS on Linux refuses to start without the variable, also with the `offscreen` platform.
* **`fonts/downloadMissingFonts=false`**: a new profile downloads Open Sans in a background task, and leaving before
  it ends opens an "Active Tasks" question instead of closing, without any plugin. This is the hang that appeared once
  on Windows with 4.4.0.

Also seen once on 4.4.0 and **not explained**: a probe that never started. A failing case now prints the last lines that
QGIS wrote.

## Evidence from the 0.1.0 candidate

* Reproduce with `python-qgis -m unittest discover -s tests -t .` in a checkout. The previous 59-test sequence
  (`tests.test_ai tests.test_assist tests.test_automation`) produced one error. Jobs recorded Processing history
  in the shared test profile. The report now tests against its own in-memory history registry with the same HTML,
  JSON, layer count, checksum and history assertions. Production history remains unchanged.
* Check cancellation after a write, previous output preservation, rejection of an input as output and cleanup on
  invalid NBR in `tests/test_remote.py`. Known answers cover DBH, basal area, volume, buffers, CRS, areas, lengths,
  spectral indices, slope, biomass and carbon. Recheck species, measurement height, density and expansion factors locally.
* Desktop smoke extracts the ZIP into a disposable profile, verifies the loaded module path, exercises search,
  a synthetic coordinate conversion, approval denial, settings, translation and unload/reload. It checks MCP at
  300 and 520 px, folded and expanded, in default and Night Mapping themes. The probe disables QGIS startup news
  after QGIS 4.4 crashed in a pending news callback. The interactive ZIP installation dialog remains a manual check.
* A live, anonymous Sentinel-2 L2A search in a public area in Paris returned two footprints from each of Earth Search
  and Planetary Computer (limit two). No imagery was requested. FIRMS and AI provider tests used local doubles.
* HTTP and isolated stdio bridge processes exercised MCP initialization, listing and calls, token rejection,
  Origin and path restrictions, permission prompts, cancellation and shutdown. No paid client session was run.
* Earlier local functional checks covered 69 of 71 algorithms, 41 of 41 gateway tools and 14 HTTP checks.
  Independent calculations covered 39 checks across 24 algorithms. The STAC run above is separate. These historical
  checks do not establish field accuracy or a repeat of the entire local dataset run on the current commit.

## 0.1.2 final candidate, 1 January 2027

Windows 11. Made-up data only.

| Check | Result |
| --- | --- |
| Suite on QGIS 3.40.13, 3.44.5 and 4.4.0 | 548 tests in the suite; **524 passed, 24 skipped**, none failed, on each |
| Desktop lifecycle, QGIS 3.44.5 and 4.4.0 | 12 of 12 cases on each; QGIS 3.40 runs them in CI |
| Flake8 7 (plugin, tests, scripts), Bandit 1.9.4 (medium and higher) | clean |
| Scanners of the QGIS repository on the ZIP: Bandit (all severities), detect-secrets 1.5.0 | no findings |
| Flake8 with default settings on the ZIP | only E501 (the project uses 120 characters); not blocking |
| `publication_audit.py` (ZIP equals Git blobs; history and files) | no flags |
| Interface: light, Night Mapping, narrow dock, 125 % and 150 % (`QT_SCALE_FACTOR`, simulated) | no clipped text in plugin widgets |
| All 71 algorithms in a running QGIS (build before the last interface changes; their code is the same) | 69 run; `firmshotspots` needs a key and `treedetectiononnx` a model |

The two real integrations below ran on builds whose plugin code differs from the final package only in interface texts,
metadata and README.

**Google Gemini** (`models/gemini-3.5-flash-lite`, free tier, trial profile, the key not read by any script):

| Step | Asked in QGIS | Result |
| --- | --- | --- |
| List the layers | send the result (allowed for the session) | completed |
| Tree volume (search, parameters, fields, run) | send the fields; method and run; send the result | completed |
| The same run again | nothing | completed |
| Form factor 0.6 | only the method | completed |
| Another project, list the layers | asked again | completed |
| Stop while the answer streams | | cancelled |

**Claude Code CLI 2.1.295** (Haiku; no user settings, hooks or built-in tools) over HTTP to the MCP server:

| Run | Calls | Questions | Result |
| --- | --- | --- | --- |
| First | list, volume, buffer, volume and buffer again | 5; none for the two repeats | completed |
| New Claude Code process | list, volume, buffer | 0 | completed |
| After revoking the volume permission | volume | 1, denied | Claude reported the refusal |
| Another project | buffer twice, "Allow once" | 4 | completed |
| Back to the first project | buffer | 1, only to send the result | the project permission held |
| Stop all work while a question waits | volume | 1 | cancelled |

### Keyboard check, 1 January 2027

Scripted key events in a real QGIS Desktop 3.44.5 and 4.4.0 with the ZIP installed. It is **not** a person at a
keyboard, a visual check of the focus mark or a screen reader.

| Check | Result |
| --- | --- |
| Tab on the tabs Tools, Assistant (with and without a question) and MCP (all groups open) | every control reached, no trap |
| Tools: Down from the search box, Enter on a tool, Escape in its dialog | goes to the list, opens, closes |
| Assistant: Shift+Enter, Tab in the message box; arrows and Space in a question | new line, leaves the box; choice, Allow and Deny work |
| Permission Manager: choose a row, Revoke selected, Escape | row removed, dialog closes |
| Settings page: Tab through all fields | every control reached, no trap |

It found two defects in the settings page, fixed before the final package: Tab was caught in the box with the other
folders, and the links to get an API key could not be reached. Table headers are not Tab stops, as usual in QGIS.
