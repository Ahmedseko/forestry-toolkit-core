# Release handoff for Forestry Toolkit Core

## 1. Start here

**Feature freeze since 1 January 2027** (see the last checkpoint before section 8).
Read [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md), [TESTING.md](TESTING.md) and [SUBMISSION.md](SUBMISSION.md).
Keep local fixtures ignored and read-only, use isolated profiles and never log keys or client configuration.
The tables below preserve the preceding functional inventory. No fresh collection of private inputs is needed.

## 2. Checkpoint, 27 December 2026

* A. The remote is the public Ahmedseko/forestry-toolkit-core repository. Work resumed on develop at
  `2ecf8a7`, with main at `c124ff3`. The local directory and reference projects remain in place.
* B. Commit `200556a` includes the pending MCP dock work and the standalone import test. The maintainer confirmed
  the visual fix. Independent history for the report test and staged tiled output files address bugs 1 and 2.
  On Windows, QGIS 3.40.13, 3.44.5 and 4.4.0 each passed all 453 tests. See [benchmarks](BENCHMARKS.md).
* C. Version 0.1.0 is experimental. Isolated desktop checks passed on all three versions. Disable startup news
  in the temporary profile to avoid a crash in the QGIS 4.4 news callback during event processing.
  Both public STAC searches succeeded. No live FIRMS key, paid model or third-party AI client was used.
* D. The owner authorized normal pushes of reviewed source on develop, a PR and a draft only. Check
  [Actions](https://github.com/Ahmedseko/forestry-toolkit-core/actions) for the current revision before release.
  Do not merge, publish or upload to a registry without the owner's final review.
* E. Reproduce and verify the artifact using [SUBMISSION.md](SUBMISSION.md).
* F. [MONOREPO.md](MONOREPO.md) records host constraints. [COMMUNITY.md](COMMUNITY.md) lists program rules.
  No adapter was shipped and no application was prepared.

## Checkpoint, 28 December 2026 (Claude Code, Claude Sonnet 5.6)

* 0.1.1 is under QGIS review, plugin ID 7676: see [SUBMISSION.md](SUBMISSION.md). Tags `v0.1.1-submitted` and
  `checkpoint-2026-12-28` are local. Do not rebuild over the submitted ZIP. Metadata links point at `develop`, so a
  push changes what reviewers see on GitHub.
* Stage 1 (protect the reviewed version) and stage 2 (test with real data) are done; results in
  [TESTING.md](TESTING.md). The harness is in the ignored `testing_assets/_tools/`: `run_tests.py`, then
  `validate.py`, `validate2.py`, `validate3.py`, `validate4.py`.
* Open: real accuracy of tree detection and road extraction needs labelled reference data from the maintainer (the
  135 oil palm validation tiles were not found). FIRMS needs a key. QGIS 3.40 is not installed.
* Next: stage 3 (gallery and README; previews stay local until approved), 4 (UI and security), 5 (GeoLibre and
  RustGIS), 6 (SField design).

### Stage 3 and 4, 28 December 2026

* Gallery previews from real results are in the ignored `testing_assets/gallery/preview/` (JPEG without metadata).
  **Not approved for publication.** The maintainer must check each picture and the right to publish its imagery.
  Scripts: `_tools/tiles.py`, `card.py`, `gallery_real.py`, `s2.py` (public Sentinel-2), `qa.py`.
* Privacy rule for agents: run local scripts through `_tools/safe.py`, which shows only redacted `SAFE` lines; never
  open a preview or a crop of private imagery.
* 24 cards. The plantation cards use a CC BY 4.0 image from OpenAerialMap (`oam.py`); NC licences are not used.
* Open: README gallery waits for the maintainer's approval (`testing_assets/gallery/REVIEW.md`).

## Checkpoint, 29 December 2026 (Claude Code, Claude Sonnet 5.6)

* The two pending documentation commits were pushed to develop with the maintainer's permission.
* Stage 1: narrow-dock tab fix, local commit, not pushed. It is not part of the submitted 0.1.1. Use a new version
  number before packaging it. `desktop_smoke.py` packages, so it overwrites `dist/forestry_toolkit-0.1.1.zip`.
* AI Assistant with a real provider: still not tested. No local model server is installed and no key was provided.
* Stage 2: `testing_assets/_tools/review_page.py` writes `testing_assets/gallery/index.html` (ignored, local) with
  24 cards, before and after, approval and rights boxes, JSON export. No card is approved. The assistant has not
  looked at any card.
* Next: the maintainer's gallery review, then stage 3 (independent test data with a licence).

### Gallery remade after external review, 29 December 2026

* Bug fixed (local commit, not in 0.1.1): colour-only vegetation counted flat water and smooth green surfaces as trees
  and canopy. Pixels of 1 m or finer now also need texture (`core/raster.textured`); negative tests in
  `tests/test_trees.py`. Counts on the labelled oil palm tiles did not change.
* The 24 cards now use public (OpenAerialMap CC BY 4.0, Sentinel-2, FIRMS, Copernicus DEM) or synthetic data. The
  generator is outside the repository, `Documents/ftk_gallery_public/make.py`. Old cards with private data are in
  `testing_assets/gallery/preview_old/`. The review ZIP is on the maintainer's Desktop. No card is approved.
* Found while making them, not changed: road extraction finds no track narrower than 4 m with its defaults (noted in
  KNOWN_LIMITATIONS); plantation rows report detector misses as empty positions, far more at confidence 0.4 than at
  the default 0.25; canopy gaps on RGB include deep shadow (14 of 25 gaps on one forest crop are mostly very dark).

### Version 0.1.2 candidate, 29 December 2026 (not released)

* The three commits up to `a95ac6a` were pushed to develop with the maintainer's permission. The 0.1.2 work is a
  local commit after that; pushing it needs new permission.
* Added: thin-line road method; water mask and dNBR offset in burn severity; unchanged area in vegetation change;
  possible missed trees in plantation rows. Natural forest detection and canopy gaps were measured, not changed.
* Numbers and rejected variants: BENCHMARKS.md. Open: road correctness is still low, network continuity is not
  measured, images of different seasons read as change, no independent data for plantation gaps.
* `dist/forestry_toolkit-0.1.1.zip` (under QGIS review) was not touched.
* Gallery: road, plantation and burn cards redone, review ZIP on the Desktop rebuilt. No card is approved.

### Stages 3 to 5, 29 December 2026 (after the push of `13a507b`)

* CI of `13a507b`: tests passed on QGIS 3.40, 3.44 and 4.4; the lint job failed because bandit flagged the new
  benchmark scripts (URL opening, XML parsing; no plugin code). Annotated and fixed in the next commit. Run
  `bandit -q -r forestry_toolkit scripts hosts -ll` locally before pushing, not only flake8.
* 0.1.2 candidate for local testing: `dist/forestry_toolkit-0.1.2.zip` (ignored), built with `scripts/package.py`,
  publication audit without findings, desktop smoke test passed on QGIS 4.4.0 and 3.40.13. Not uploaded.
* Stage 3: independent oil palm test (`scripts/validate_palm.py`, BENCHMARKS.md). Nothing tuned on it.
* Stage 4: portable GeoLibre 3.16.0 and RustGIS 0.13.0 are in `Documents/ftk_apps/` (SHA-256 checked, unsigned), the
  SDK sources in `Documents/ftk_sdk/`. Audit and architecture: MONOREPO.md. `hosts/rustgis/` is a working proof; no
  GeoLibre code. Set `FTK_PYTHON` to a Python with GDAL, NumPy and SciPy.
* Stage 5: design in [SFIELD_INTEGRATION.md](SFIELD_INTEGRATION.md). Nothing implemented; production not touched.
* AI Assistant with a real provider: **still not tested**. No provider was named, no local model server is installed
  and no key is available. Needs from the maintainer: the provider, and either a key entered by the maintainer in the
  panel or permission to install a local model server.

### RustGIS stage, 29 December 2026 (after the push of `a3cf158`)

* `a3cf158` pushed to `develop` with the maintainer's approval; CI green (lint, QGIS 3.40, 3.44, 4.4). The local
  `dist/` holds several ZIPs, so audit one by name: `scripts/publication_audit.py` checks only its first argument.
* RustGIS plugin packaged (`scripts/package_rustgis.py`), runs without QGIS and matches QGIS on a public image; see
  MONOREPO.md. Not committed to a release or the registry. Installed for testing in `Documents/ftk_rustgis_plugins/`
  (set `RUSTGIS_PLUGINS_DIR`); tests without QGIS in `Documents/ftk_venv/`.
* `core/ridge.py` is new; `metres_per_degree`, `Tile`, `windows`, `value_scale`, `not_collar`, `EXG` moved to
  `core/common.py`. Code moved, results in QGIS unchanged (tests). The 0.1.2 candidate ZIP built at `a3cf158` is kept
  as it is and does not contain these moves; rebuild only when the maintainer wants the candidate to include them.
* Downloads re-checked: the RustGIS zip matches the release's `SHA256SUMS`, both zips match GitHub's digests, the
  extracted files match the zips. Neither project publishes a build attestation and the executables are not signed.

### GeoLibre stage, 29 December 2026

* `hosts/geolibre/` (biomass and carbon from DBH) checked in GeoLibre Desktop 3.16.0 with synthetic trees; see
  MONOREPO.md.
* `core/biomass.py` and `hosts/geolibre/index.mjs` must change together (`tests/test_geolibre.py`).
* To drive the app for a check: `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=<port>` and the
  DevTools protocol. Close the app afterwards.

### QGIS stage, 29 December 2026

* Oil palm: KNOWN_LIMITATIONS.md now says what the F1 of 0.89 measures (own model, inner area; 0.77 for all palms).
* Gemini: `scripts/assistant_trial.py` and the steps in TESTING.md are ready. **Not run:** the maintainer enters the key.
  Ollama is not to be installed for now.

### Crash, hosts and packaging stage, 29 December 2026 (after the push of `595a725`)

* The four commits up to `595a725` were pushed to `develop` with the maintainer's approval; CI green (lint, hosts, QGIS
  3.40, 3.44, 4.4). Nothing merged or released. Newer commits need a new approval.
* **The reported QGIS 3.44.5 crash** came from a trial script of the assistant that called `QApplication.quit()` with
  layers loaded, not from the plugin; QGIS crashes the same way without any plugin. No plugin code changed. See
  TESTING.md. The assistant had first reported that window as a "save the project" question: that was wrong.
* New `scripts/desktop_lifecycle.py` (with `lifecycle_probe.py`): 12 cases, passed on 3.40.13, 3.44.5 and 4.4.0. Added to
  the CI job `test`.
* `8494cb8` was pushed with the maintainer's approval. **CI failed** in that step on all three images (run 52427636103):
  QGIS on Linux needs `DISPLAY` to start. Reproducing it in the CI images also explained the hang on 4.4.0 (a font
  download at exit). Both fixed in `scripts/desktop_lifecycle.py`.
* The fix `4e20f55` was pushed with approval; **CI green** (run 52435671097): lint, hosts, and on QGIS 3.40, 3.44, 4.4
  477 tests and 12 of 12 lifecycle cases each. The QGIS stability work is closed; do not repeat it without a new reason.
* Docker Desktop is installed on this computer; the three CI images are pulled and reproduce the `test` job.
* RustGIS plugin reinstalled and run again in its isolated folder (3 lines); host tests pass.
* Gemini: the trial QGIS was opened for the maintainer (profile in `Documents/ftk_gemini_test/`, outside the
  repository; the key stays in the QGIS authentication database there). The result is not recorded yet.
* Checked in the desktop windows with synthetic data: RustGIS (install, run, error messages, disable, enable,
  uninstall) and GeoLibre (install, broken ZIP, run, error messages, reload, disable, uninstall). The GeoLibre test
  plugin is uninstalled again. User guides and registry requirements are in `hosts/*/README.md`.
* Order for reusing `core/` on other hosts: MONOREPO.md. No tool added.
* The 0.1.2 candidate was rebuilt and includes `core/ridge.py`: 114 files, audit flags none, SHA-256 starts
  `b2e3df5b909b`. The 0.1.1 ZIP under review is unchanged (`081e63f84abd`). Nothing uploaded to QGIS.

### Assistant trial with Gemini, 29 December 2026

* Run in the QGIS window with made-up data; results and limits in TESTING.md. Model `models/gemini-3.5-flash-lite`.
* Fixed on `develop` with tests: saving the key, panel refresh after **OK**, readable API errors, `memory:name` output,
  wording of a refused permission, algorithm name in the tool line, no LaTeX. Commits after `4e20f55` are **not pushed**.
* The 0.1.2 candidate was rebuilt with these fixes; the earlier one is kept as `dist/forestry_toolkit-0.1.2-b2e3df5b.zip`.
  0.1.1 (under review) unchanged.
* Ideas, not done: tools and conversation are resent each step (many tokens); the assistant does not know which
  permissions are off before it is refused.

### Assistant upgrade, 29 December 2026 (Claude Code, Claude Sonnet 5.6)

* New chat panel (`gui/chat.py`, `gui/messages.py`), streaming (`net.post_stream`, `ai/providers.py`), history
  (`ai/history.py`), permission engine shared by assistant and MCP (`assist/grants.py`, `gui/permissions.py`).
* Deliberate: rows, coordinates, pictures, web, edit and delete are asked every time in every mode; MCP keeps the
  "Read only" ceiling; history keeps shown text only and reopens read only; Claude keeps all tools and no compaction,
  because its conversation must not be changed; other services get tools on demand.
* Tokens: BENCHMARKS.md. Tests and GUI results: TESTING.md. Limits: KNOWN_LIMITATIONS.md.
* Screenshots `docs/images/panel-assistant*.png` are real, with made-up data.
* The candidate before this work is kept as `dist/forestry_toolkit-0.1.2-before-assistant-upgrade.zip`.
* Not pushed, not merged, not released. Commits after `1133dd1` need the maintainer's approval to push.

### Permissions, methods and checks, 29 December 2026 (Claude Code, Claude Sonnet 5.6)

* `6f52ea3` (the upgrade above) and `a668f0b` (a late network signal crashed QGIS 4.4 in CI) were pushed with the
  maintainer's approval; CI green. The maintainer allowed commits and pushes of this round to `develop` once tests pass.
* A client is now service, address and local/remote, or MCP name and token (`providers.identity`, `assist/grants.py`).
  Only Ollama and LM Studio on this computer are local. Do not loosen the remote rules without the maintainer.
* `assist/methods.py`: method, values and assumptions of six forestry algorithms, and the forced question when the
  model chooses or changes them. `assist/policy.py`: CRS, unit and range checks on AI runs.
* Cards for files, tables and rasters; the list of permissions can change a choice.
* No more marked token saving: BENCHMARKS.md. GUI results: TESTING.md. Limits: KNOWN_LIMITATIONS.md.
* Ideas, not done: mark an MCP client as local; method cards for other algorithms; shorter method text for the model.
* Still not merged, not released, nothing uploaded. The 0.1.1 ZIP under review is unchanged.

### Release check of 0.1.2, 29 December 2026 (Claude Code, Claude Sonnet 5.6)

* Fixed from live Gemini runs: `providers._shortened` keeps options and values of earlier results; `methods.brief`;
  info says "not allowed" in read only; single-letter formulas; map export text; wording of the permissions list.
* Tried for real: Gemini only. MCP on 0.1.2 with our own client, MCP Inspector (command line) and the official
  TypeScript client. Status is in README, CHANGELOG, MCP_GUIDE and TESTING.md; keep them in step.
* Decided: Chave 2014 stays as published (the difference to the BIOMASS package is in KNOWN_LIMITATIONS). A method is
  confirmed by the user before its first use in a chat.
* Migolet 2020 matches the article page (equation 5, table A1; table 5 unread). Open: IPCC 2019 table 4.4 (the site
  refuses automated access, the maintainer downloads it); install Ollama only if the maintainer asks.
* The `geometry` schema fix (MCP Inspector warnings) passed 530 tests on the three QGIS versions; the local 0.1.2
  candidate was rebuilt with it. Commits after `4ff5ad7` need the maintainer's approval to push.
* npm in the maintainer's home folder: postcss 8.5.35, source-map-js 1.3.0, nanoid 3.3.20 and fast-deep-equal 3.1.5
  stayed newer after an accidental install; no earlier versions could be established. Leave them.
* GeoLibre 0.2.0 adds biomass from volume, RustGIS 0.2.0 plantation rows; both checked in the desktop apps
  (TESTING.md). The maintainer asked to pause QGIS development after CI is green.
* Every test dependency goes into an isolated environment (maintainer's rule, 29 December 2026).
* Not merged, not released, nothing uploaded.

### Hosts stage, 29 December 2026 (after the push of `12e7900`)

* `dbd76c2` and `12e7900` pushed with the maintainer's approval; CI and CodeQL green on develop. CodeQL now also runs on
  develop and scans JavaScript.
* RustGIS 0.3.0 counts trees and palms; GeoLibre 0.3.0 has tree and log volume. Feature matrix in README, checks in
  TESTING.md. `core/crowns.py` and `core/volume.py` are new; `hosts/geolibre/index.mjs` copies `volume.py` too.
* Open CodeQL alert `py/overly-large-range`, `core/missions.py`: the character class removes what XML forbids, on
  purpose. Not dismissed (the maintainer decides).
* Seen once on QGIS 4.4.0: `test_every_failure_is_readable_and_hides_the_key` (401) failed with "QNetworkReply has been
  deleted" in `net._send`; passed on the next runs. Not reproduced, not fixed.
* Waiting for the maintainer: the IPCC 2019 PDF; approval to push the commits of this stage.

### Review preparation, 29 December 2026 (after the push of `29e6ee3`)

* `29e6ee3` pushed with the maintainer's approval; CI and CodeQL green.
* Feature freeze (maintainer): next are manual testing, documentation and publication preparation. No new features.
* 88 versus 89 trees explained (resampled grid, TESTING.md). CodeQL alert explained and tested; not dismissed.
  The QNetworkReply error did not come back in 60 runs of the network tests on QGIS 4.4.0; `net.py` is unchanged.
* Review folder on the maintainer's Desktop, `Forestry_Toolkit_Review_2026-12-29`: screenshots, gallery, packages.
  Nothing in it is published. Commits after `29e6ee3` need approval to push.

### Publication preparation, 29 December 2026

* `4d816a5` pushed with approval. Docs brought up to date; `docs/EVIDENCE.md` is new. Review ZIP on the Desktop:
  `Forestry_Toolkit_Final_Review.zip` (no packages or source data). The maintainer shares it, not the agent.
* Seven panel and settings titles were not translated (the test skipped `group()`); fixed, ID capture redone, QGIS
  package rebuilt.
* Latest state: `b2d91b0` pushed with approval; CI (lint, hosts, QGIS 3.40/3.44/4.4) and CodeQL passed. Alert #1 open.
  The three 0.1.2 / 0.3.0 packages in `dist/` match the tracked source (QGIS `e0edc849209e`, RustGIS `e261ebc28c1d`,
  GeoLibre `a23bdc897336`); 0.1.1 is unchanged (`081e63f84abd`). Feature development is stopped.
* Publication approved 29 December: gallery (`docs/GALLERY.md`, 24 pictures), new screenshots, merge of `develop`
  into `main` with the unreleased 0.1.2 / 0.3.0 source. No GitHub release, no marketplace upload. The ONNX model stays
  private. Copernicus terms read from the official licences; FIRMS terms only from a search excerpt of the NASA page
  (the page refuses automated reading). Development stops after this. QGIS 0.1.2 rebuilt with the new README: `5cbcb42432bd`.
* **Pre-release published 29 December 2026** (approved):
  <https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2-experimental>, tag at `e0a9136`, three packages
  and `SHA256SUMS.txt`; the downloads match the local checksums. Install, run, error and uninstall passed by GUI
  automation on Windows (QGIS 3.40.13 and 4.4.0, RustGIS 0.13.0, GeoLibre 3.16.0), not on a clean computer. Narrow
  tracks drew no line on the palm crop. Nothing was uploaded to a marketplace. Development is stopped.
* **Waiting for the maintainer:** manual tests of the three packages; gallery approval; the IPCC 2019 chapter; dismiss or
  keep the CodeQL alert; push of later commits; human code review; merge, release, gallery and marketplace decisions;
  asking funders whether an AI-written code base is acceptable (NLnet: see AI_PROVENANCE.md); QGIS review of 0.1.1.
* **Not done:** macOS; web apps; live FIRMS; Claude, OpenAI, Ollama, LM Studio for real; field accuracy.

### Funding and security settings, 30 December 2026 (Claude Code, Claude Sonnet 5.6). Development stopped

* `funding.json` is on `main`, accepted by the validator at dir.fundingjson.org. Stripe verification of GitHub Sponsors
  is not confirmed; say so until the maintainer confirms.
* Enabled with approval: private vulnerability reporting (no test report sent) and Dependabot alerts, 0 alerts that day.
  Automatic dependency updates stay off. CodeQL alert #1 was dismissed by the maintainer.
* `1519027` is on `develop` and `main`; CI and CodeQL passed. No package, release or plugin code changed; the version
  under QGIS review is untouched.
* If funded, ask for an independent security review of `mcp/`, `assist/` (gateway, grants, policy, allowed algorithms),
  `ai/` with `net.py`, and `secrets_store.py`.

## Checkpoint, 1 January 2027 (Claude Code, Claude Sonnet 5.6): 0.1.2 final candidate

* The maintainer reviewed V2 and V3 of the interface work and approved V3 as the final candidate of 0.1.2
  Experimental: fixes F01 and F03 to F15, the permission changes (method confirmation apart from the run permission; an
  identical confirmed run is not asked again) and the assistant refinement. **No new features before publication.**
* Approved: commit, push to `develop`, merge to `main` once CI and CodeQL pass (see the Actions tab), and the
  publication plan: the maintainer uploads the ZIP himself or herself (plugin 7676); after the package is confirmed,
  tag `v0.1.2` and a GitHub pre-release with the identical ZIP; keep `v0.1.2-experimental`; then feature freeze.
* Before the upload: new README pictures, and two keyboard fixes in the settings page (`gui/options.py`).
* Package: `forestry_toolkit-0.1.2.zip`, SHA-256 `8a171e8366ca34474bdf1e637a5862a17ba826a41ca7aa4242f56f599f18db02`; see [SUBMISSION.md](SUBMISSION.md), also for how it
  differs from the GitHub pre-release. Test results: [TESTING.md](TESTING.md).
* Open, recorded in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md): method confirmation does not notice edited layer
  content; F02 not reproduced; F09 belongs to QGIS.

## Checkpoint, 1 January 2027 (Claude Code, Claude Sonnet 5.6): 0.1.2 published, feature freeze

* The maintainer uploaded 0.1.2 to the QGIS Plugin Repository; the scan and Qt6 check passed. It **waits for
  approval**. Tag `v0.1.2` (`7b67630`) and its GitHub pre-release carry the identical ZIP.
  `v0.1.2-experimental` and its assets stay as development history. Details: [SUBMISSION.md](SUBMISSION.md).
* **Feature freeze** (maintainer): no new features and no algorithm changes. Only fixes of real defects, each with
  the maintainer's approval. Do not move tags or replace published assets.
* The owner checks in [SUBMISSION.md](SUBMISSION.md) are still open; only a person may tick them.

## 8. Next work

1. Follow the QGIS review of 0.1.2 and answer its findings. Once approved, update the badge and status in the README,
   CHANGELOG, SUBMISSION and EVIDENCE.
2. Owner: the checks by hand in [SUBMISSION.md](SUBMISSION.md).
3. Check crown positions with a qualified data owner before comparing against a random baseline. Keep detection experimental.
4. If separately authorized, exercise FIRMS with a public area and run an external assistant client without project data.
5. After the freeze, not started: the follow-ups in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## 9. Reproduce

Run `python scripts/package.py`, `python scripts/publication_audit.py dist/forestry_toolkit-0.1.0.zip`
and `python-qgis scripts/desktop_smoke.py` in a clean checkout. The plugin folder stays `forestry_toolkit`.
The next two tables describe the earlier 4.4 run. The later live STAC test is documented separately.

## 10. Processing algorithms (71)

Run: result on test data. Checked: independent numeric checks. AI: may be run by an AI client.

| Name | Topic | Run | Data | Checked | AI |
| --- | --- | --- | --- | --- | --- |
| `carbonchange` | Biomass and Carbon | pass | synthetic | 1 | yes |
| `carbonstock` | Biomass and Carbon | pass | mixed | 2 | yes |
| `treebiomass` | Biomass and Carbon | pass | mixed | 4 | yes |
| `volumebiomass` | Biomass and Carbon | pass | mixed | 2 | yes |
| `corridorplan` | Drone Mapping | pass | real |  | yes |
| `flightplan` | Drone Mapping | pass | synthetic |  | yes |
| `photofootprints` | Drone Mapping | pass | real |  |  |
| `surveycoverage` | Drone Mapping | pass | mixed |  | yes |
| `coordinatefields` | Field Data | pass | mixed | 2 | yes |
| `exportgpx` | Field Data | pass | mixed | 1 | yes |
| `fielddatabase` | Field Data | pass | none/earlier |  | yes |
| `importgpx` | Field Data | pass | real |  | yes |
| `photoocr` | Field Data | pass | real |  |  |
| `firmshotspots` | Fire Monitoring | not run | - |  | yes |
| `hotspotanalysis` | Fire Monitoring | pass | mixed |  | yes |
| `areachange` | Forest Monitoring | pass | mixed | 4 | yes |
| `canopycover` | Forest Monitoring | pass | synthetic | 1 | yes |
| `canopygaps` | Forest Monitoring | pass | synthetic | 1 | yes |
| `fragmentation` | Forest Monitoring | pass | real |  | yes |
| `landclearing` | Forest Monitoring | pass | synthetic |  | yes |
| `landcoverchange` | Forest Monitoring | pass | real | 1 | yes |
| `treechange` | Forest Monitoring | pass | real |  | yes |
| `vegetationchange` | Forest Monitoring | pass | mixed |  | yes |
| `cruisinggrid` | Forestry Inventory | pass | synthetic | 1 | yes |
| `importinventory` | Forestry Inventory | pass | mixed |  | yes |
| `inventorycheck` | Forestry Inventory | pass | mixed |  | yes |
| `inventorytemplate` | Forestry Inventory | pass | none/earlier |  | yes |
| `logvolume` | Forestry Inventory | pass | synthetic | 1 | yes |
| `sampleplots` | Forestry Inventory | pass | synthetic | 2 | yes |
| `standtable` | Forestry Inventory | pass | mixed | 2 | yes |
| `treenumbering` | Forestry Inventory | pass | mixed |  | yes |
| `treevolume` | Forestry Inventory | pass | mixed | 2 | yes |
| `burnseverity` | Remote Sensing | pass | mixed | 1 | yes |
| `cloudmask` | Remote Sensing | pass | mixed |  | yes |
| `spectralindex` | Remote Sensing | pass | real | 1 | yes |
| `stacsearch` | Remote Sensing | not run | - |  | yes |
| `supervised` | Remote Sensing | pass | mixed |  | yes |
| `unsupervised` | Remote Sensing | pass | real |  | yes |
| `leastcostroute` | Road and Infrastructure | pass | mixed |  | yes |
| `networkcheck` | Road and Infrastructure | pass | real |  | yes |
| `roadaccuracy` | Road and Infrastructure | pass | real |  | yes |
| `roaddensity` | Road and Infrastructure | pass | mixed | 2 | yes |
| `roadextraction` | Road and Infrastructure | pass | synthetic |  |  |
| `streamcrossings` | Road and Infrastructure | pass | real |  | yes |
| `layercheck` | Spatial Quality Control | pass | real |  | yes |
| `nodecheck` | Spatial Quality Control | pass | real |  | yes |
| `overlapsgaps` | Spatial Quality Control | pass | real |  | yes |
| `repairpreview` | Spatial Quality Control | pass | real |  | yes |
| `scancalibrate` | Spatial Quality Control | pass | mixed |  | yes |
| `scanvectorize` | Spatial Quality Control | pass | real |  | yes |
| `slivers` | Spatial Quality Control | pass | real |  | yes |
| `traversepolygon` | Spatial Quality Control | pass | synthetic |  | yes |
| `cutfill` | Terrain and Hydrology | pass | mixed | 1 | yes |
| `elevationprofile` | Terrain and Hydrology | pass | real |  | yes |
| `erosionrisk` | Terrain and Hydrology | pass | real |  | yes |
| `landforms` | Terrain and Hydrology | pass | real |  | yes |
| `riparianbuffer` | Terrain and Hydrology | pass | real | 1 | yes |
| `roadsuitability` | Terrain and Hydrology | pass | real |  | yes |
| `slopeclasses` | Terrain and Hydrology | pass | real | 1 | yes |
| `watershed` | Terrain and Hydrology | pass | real |  | yes |
| `crowndelineation` | Tree and Plantation | pass | real |  | yes |
| `detectionaccuracy` | Tree and Plantation | pass | real | 2 | yes |
| `plantationrows` | Tree and Plantation | pass | real |  | yes |
| `treedetection` | Tree and Plantation | pass | real |  | yes |
| `treedetectionchm` | Tree and Plantation | pass | synthetic | 2 | yes |
| `treedetectiononnx` | Tree and Plantation | pass | real |  |  |
| `treespacing` | Tree and Plantation | pass | mixed | 1 | yes |
| `treevigour` | Tree and Plantation | pass | real |  | yes |
| `exportlayers` | Workflow Automation | pass | none/earlier |  |  |
| `layerstyle` | Workflow Automation | pass | mixed |  |  |
| `projectreport` | Workflow Automation | pass | none/earlier |  |  |

## 11. AI tools for MCP and the assistant (41)

Defaults per tier are in `assist/policy.py`: info allow; view, data, write, network, edit ask; delete deny.

| Tool | Tier | Run |
| --- | --- | --- |
| `project_info` | info | pass |
| `project_layers` | info | pass |
| `project_crs` | info | pass |
| `project_save` | edit | pass |
| `map_extent` | data | pass |
| `map_zoom` | view | pass |
| `map_pan` | view | pass |
| `map_refresh` | view | pass |
| `map_screenshot` | data | pass |
| `map_render` | data | pass |
| `map_export` | write | pass |
| `list_layouts` | info | pass |
| `layout_info` | info | pass |
| `layout_export` | write | pass |
| `report_generate` | write | pass |
| `list_layers` | info | pass |
| `layer_info` | info | pass |
| `layer_fields` | info | pass |
| `layer_features` | data | pass |
| `layer_statistics` | data | pass |
| `expression_preview` | data | pass |
| `layer_add` | write | pass |
| `layer_visibility` | view | pass |
| `layer_style` | write | pass |
| `layer_labels` | write | pass |
| `layer_select` | view | pass |
| `selection_clear` | view | pass |
| `layer_filter` | write | pass |
| `create_layer` | write | pass |
| `add_features` | edit | pass |
| `digitize_features` | edit | pass |
| `update_attributes` | edit | pass |
| `edit_geometry` | edit | pass |
| `delete_features` | delete | pass |
| `forestry_tools` | info | pass |
| `processing_search` | info | pass |
| `processing_algorithm_info` | info | pass |
| `processing_run` | write | pass |
| `processing_status` | info | pass |
| `processing_cancel` | view | pass |
| `processing_history` | info | pass |

## 12. GeoAI and AI Assistant

* **GeoAI** (`core/geoai.py`): your own ONNX model for `treedetectiononnx` (YOLOv8-style, output 1 x (4+classes) x boxes)
  and `roadextraction`; ONNX Runtime optional, no model bundled. `treedetectiononnx` ran on the CPU with a local model;
  accuracy, GPU and the road model path are not tested.
* **AI Assistant** (`ai/`, `gui/chat.py`): adapters in `ai/providers.py`, bring your own key or a local model; off by
  default. Gemini was tried live, the other services only against a fake one in `tests/test_ai.py`.
* **MCP** (`mcp/`): off by default, a token per client, approvals and an audit log. Guide: [MCP_GUIDE.md](MCP_GUIDE.md).

## Final note, 27 December 2026 (Claude Code, Claude Sonnet 5.6): stopped, usage limit

Reviewed Codex's work after it hit its own limit. Nothing was committed, pushed, packaged or installed by this review.
Verification run before stopping (partial if a version is missing): no result yet

Left to do:

1. Run all tests on QGIS 3.40, 3.44, 4.4 and `scripts/desktop_smoke.py` (the 453-test claim is otherwise unverified).
2. Commit the uncommitted work locally (Codex GPT-6 attribution).
3. Rebuild the ZIP, then `python scripts/publication_audit.py dist/*.zip`: it reported `archive mismatch: 2`, probably
   because the ZIP holds uncommitted changes.
4. Update the SHA-256 and size in `SUBMISSION.md` (they do not match the ZIP in `dist/`).
5. Links to the `develop` branch in metadata and README are broken until it is pushed.
6. Ask the maintainer: banner title "Forestry Toolkit Core" or "Forestry Toolkit" (only the subtitle was requested);
   and confirm section 2 D (push, PR, draft): no such approval was given to Claude.
