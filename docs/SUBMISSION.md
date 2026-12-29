# QGIS Plugin Repository review checklist

## Submission status, 28 December 2026

**Version 0.1.1 Experimental is uploaded and under review on the QGIS plugin repository, plugin ID 7676. Not yet approved.**
The official security scan result is 100%. Both facts are as reported by the maintainer; they were not fetched or
checked by the AI assistant.

* Submitted source: commit `3dda241`, local tag `v0.1.1-submitted`. The package below matches it byte for byte.
* Permanent link to that source, which does not move when `develop` moves:
  <https://github.com/Ahmedseko/forestry-toolkit-core/tree/3dda24177a834799313c328ff9da6a1323c97154>
* Keep the submitted package as it is. Do not rebuild or upload 0.1.1 again. A local read-only copy is in
  `dist/submitted/`; `scripts/package.py` overwrites `dist/forestry_toolkit-0.1.1.zip` while the version is unchanged.
* Later work happens on `develop` and needs a new version number before it is packaged for release.

## Reproduce the candidate

Use a full checkout of the reviewed develop commit. Record `git rev-parse HEAD` alongside the artifact.

```sh
python scripts/package.py
python scripts/publication_audit.py dist/forestry_toolkit-0.1.1.zip
python -m zipfile -t dist/forestry_toolkit-0.1.1.zip
```

Windows build using Python 3.14.0, 450816 bytes, 113 members.
SHA-256 `081e63f84abddbc75062da853fa9f1311131288dc7bd63689b7e5727053dcd10`.
Compare with `Get-FileHash dist/forestry_toolkit-0.1.1.zip`. Rebuild and recheck after any package change.
Compressed bytes may vary across zlib versions. The audit compares every uncompressed member with its Git blob.

## Submission fields

* Display name **Forestry Toolkit**, stable directory `forestry_toolkit`, Analysis, Processing provider, English
  and Indonesian, QGIS 3.40 through 4.99. Keep experimental enabled. Verify author and monitored contact in
  [metadata.txt](../forestry_toolkit/metadata.txt) before submitting.
* [Homepage](https://github.com/Ahmedseko/forestry-toolkit-core/blob/develop/README.md),
  [source](https://github.com/Ahmedseko/forestry-toolkit-core/tree/develop),
  [issues](https://github.com/Ahmedseko/forestry-toolkit-core/issues),
  [GPL-3.0](https://github.com/Ahmedseko/forestry-toolkit-core/blob/develop/LICENSE).
  Keep the branch accessible until links point to merged or tagged source.
* On 27 December, the QGIS 3.40 and 4.4 XML catalogs returned no exact name or package match. Check again
  at submission. [Related forestry tools](https://plugins.qgis.org/plugins/tags/forestry/) also address
  inventory and UAV imagery. The distinguishing workflow connects field QA, bilingual inventory, tree measurements,
  change layers, carbon scenarios and reproducible reports in Processing. Existing native tools remain shortcuts.
* Preserve [third-party notices](../THIRD_PARTY_NOTICES.md), [SBOM](SBOM.md), [model rules](MODEL_LICENSES.md)
  and [AI disclosure](AI_PROVENANCE.md). No downloaded dependency, model, screenshot or binary in the ZIP.

## Owner checks before upload

- [ ] Match the candidate to the public source commit. Check Actions, version, links and [test evidence](TESTING.md).
- [ ] Verify adaptation rights and complete human review. Check network consent, MCP defaults, local file policy,
      optional Tesseract execution, model handling and [privacy](PRIVACY.md). Never bypass a scanner finding.
- [ ] Try **Install from ZIP** in a new GUI profile, restart, run the README example and uninstall. Confirm
      the accessibility of keyboard navigation and narrow panels. Automated smoke uses direct extraction.
      27 December, QGIS 4.4.0: owner installed the ZIP and the installed files match it byte for byte. Isolated
      desktop smoke passed (panels, layouts, load and unload, no warnings in the message log). Selected algorithms ran
      on local data. Still open: restart, README example, uninstall and keyboard navigation in the installed GUI.
- [ ] Decide on merge and public release separately. Confirm contact delivery, account and final permission.
- [ ] Use the owner's [QGIS upload portal](https://plugins.qgis.org/plugins/add/). Follow the normal review
      route. Inspect security and Qt6 results, respond to volunteers and keep publication pending their decision.

Official references checked 27 December 2026:
[publishing](https://plugins.qgis.org/docs/publish), [approval](https://plugins.qgis.org/docs/approval)
and [QGIS 4 migration](https://plugins.qgis.org/docs/migrate-qgis4/).
