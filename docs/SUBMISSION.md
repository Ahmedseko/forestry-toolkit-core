# QGIS Plugin Repository review checklist

## Status, 1 January 2027

| Version | GitHub | QGIS Plugin Repository |
| --- | --- | --- |
| 0.1.1 Experimental | tag `v0.1.1-submitted`, commit `3dda241` | **published**, plugin ID 7676, uploaded 27 December 2026 |
| 0.1.2 Experimental | earlier build: [pre-release](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2-experimental), tag `v0.1.2-experimental` (`e0a9136`) | **uploaded** 1 January 2027, waits for approval; same file as [pre-release v0.1.2](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2) |

Listing: <https://plugins.qgis.org/plugins/forestry_toolkit/>. The maintainer reported a security scan result of 100%
for 0.1.1. The AI assistant checked on 1 January 2027 that the version page says approved and that its download matches
the local copy of the submitted ZIP.

## Published 0.1.1, keep as it is

Do not rebuild or upload 0.1.1. A local copy is in `dist/submitted/`, SHA-256
`081e63f84abddbc75062da853fa9f1311131288dc7bd63689b7e5727053dcd10` (450816 bytes, 113 members). Its source:
<https://github.com/Ahmedseko/forestry-toolkit-core/tree/3dda24177a834799313c328ff9da6a1323c97154>. Do not move the published GitHub tags or replace their assets.

## The 0.1.2 package for the repository

| | |
| --- | --- |
| File | `forestry_toolkit-0.1.2.zip` |
| SHA-256 | `8a171e8366ca34474bdf1e637a5862a17ba826a41ca7aa4242f56f599f18db02` |
| Size | 509519 bytes, 122 members |
| Source | tag `v0.1.2` (`7b67630`): the plugin files, README, LICENSE and notices |

```sh
python scripts/package.py
python scripts/publication_audit.py dist/forestry_toolkit-0.1.2.zip
python -m zipfile -t dist/forestry_toolkit-0.1.2.zip
```

Compressed bytes may vary across zlib versions. The audit compares every uncompressed member with its Git blob.

Build from the tag to compare: the README on `main` has changed since.

### It is not the ZIP of v0.1.2-experimental

The asset of `v0.1.2-experimental` (29 December 2026, SHA-256 `bbaae887da59...`, 121 members) is an earlier build of the
same version number: 23 members differ and `gui/style.py` is new. Leave that tag and its assets as they are.

### Published, 1 January 2027

The maintainer uploaded the ZIP above (Add version, plugin 7676, 12:41 UTC) and reported the repository scan: 5 of 5
checks passed, no issues, Qt6 check passed. Its Secrets Detection says 0 files checked, so the local
detect-secrets run on the ZIP stays the evidence for that. The AI assistant downloaded the file from the repository
and from the release: both match the checksum above. The version page says **approved: no**, and the repository
index for QGIS 3.44 still lists 0.1.1. Tag `v0.1.2` and the [pre-release](https://github.com/Ahmedseko/forestry-toolkit-core/releases/tag/v0.1.2)
were published with that file.

## Submission fields

* Display name **Forestry Toolkit**, stable directory `forestry_toolkit`, Analysis, Processing provider, English
  and Indonesian, QGIS 3.40 through 4.99. Keep experimental enabled. Verify author and monitored contact in
  [metadata.txt](../forestry_toolkit/metadata.txt) before submitting.
* [Homepage](https://github.com/Ahmedseko/forestry-toolkit-core/blob/main/README.md),
  [source](https://github.com/Ahmedseko/forestry-toolkit-core),
  [issues](https://github.com/Ahmedseko/forestry-toolkit-core/issues),
  [GPL-3.0](https://github.com/Ahmedseko/forestry-toolkit-core/blob/main/LICENSE).
* The plugin is listed already: upload 0.1.2 as a new version of plugin 7676, not as a new plugin.
  [Related forestry tools](https://plugins.qgis.org/plugins/tags/forestry/) also address
  inventory and UAV imagery. The distinguishing workflow connects field QA, bilingual inventory, tree measurements,
  change layers, carbon scenarios and reproducible reports in Processing. Existing native tools remain shortcuts.
* Preserve [third-party notices](../THIRD_PARTY_NOTICES.md), [SBOM](SBOM.md), [model rules](MODEL_LICENSES.md)
  and [AI disclosure](AI_PROVENANCE.md). No downloaded dependency, model, screenshot or binary in the ZIP.

## What the repository checks on upload

Read on 1 January 2027: [publishing](https://plugins.qgis.org/docs/publish),
[approval](https://plugins.qgis.org/docs/approval), [security scanning](https://plugins.qgis.org/docs/security-scanning)
and [QGIS 4 migration](https://plugins.qgis.org/docs/migrate-qgis4/).

| Requirement | State of this package |
| --- | --- |
| At most 25 MB, no binaries, no `__pycache__` or hidden folders, folder name without "plugin" | met; text files only |
| README and LICENSE inside, licence compatible with GPL-2.0-or-later | met (GPL-3.0) |
| Homepage, tracker and repository public; dependencies named in `about`; changelog for the version | met |
| `qgisMaximumVersion=4.99` for QGIS 4; `supportsQt6` is no longer used | met |
| Bandit and detect-secrets (critical findings block a version) | run locally on the ZIP: no findings |
| Flake8 (informational) | only E501 with default settings; the project uses 120 characters |
| Source on the repository equals the ZIP | checked by `publication_audit.py` |

The repository's own scan and Qt6 check run after upload; their result is not known before that.

## Owner checks before upload

- [ ] Match the candidate to the public source commit. Check Actions, version, links and [test evidence](TESTING.md).
- [ ] Verify adaptation rights and complete human review. Check network consent, MCP defaults, local file policy,
      optional Tesseract execution, model handling and [privacy](PRIVACY.md). Never bypass a scanner finding.
- [ ] Try **Install from ZIP** in a new GUI profile, restart, run the README example and uninstall. Confirm
      the accessibility of keyboard navigation and narrow panels. Automated smoke uses direct extraction.
      27 December, QGIS 4.4.0: owner installed the ZIP and the installed files match it byte for byte. Isolated
      desktop smoke passed (panels, layouts, load and unload, no warnings in the message log). Selected algorithms ran
      on local data. Still open: restart, README example, uninstall and keyboard navigation in the installed GUI.
      1 January 2027: a scripted [keyboard check](TESTING.md) passed; it does not replace a person, so this stays open.
- [ ] Decide on merge and public release separately. Confirm contact delivery, account and final permission.
- [ ] Use the owner's [QGIS upload portal](https://plugins.qgis.org/plugins/add/). Follow the normal review
      route. Inspect security and Qt6 results, respond to volunteers and keep publication pending their decision.
