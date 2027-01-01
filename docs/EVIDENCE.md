# Technical evidence

Facts for reviewers, with where to check each one. State of 1 January 2027. Written with AI help
([AI_PROVENANCE.md](AI_PROVENANCE.md)); it is **not** application or proposal text, and should not be pasted into one
where the funder forbids generated text.

| Claim | Evidence | Limit |
| --- | --- | --- |
| Public, GPL-3.0 | [LICENSE](../LICENSE), [notices](../THIRD_PARTY_NOTICES.md), [SBOM](SBOM.md) | human line-by-line review not completed |
| 71 Processing algorithms, 41 assistant and MCP tools | [feature matrix](FEATURE_MATRIX.md), [user guide](USER_GUIDE.md) | tested with synthetic and public data, not field validated |
| 548 tests on each of QGIS 3.40.13, 3.44.5, 4.4.0: 524 passed, 24 skipped (1 January 2027) | [testing](TESTING.md), [CI runs](https://github.com/Ahmedseko/forestry-toolkit-core/actions) | host tests that need rasterio or Node.js are skipped in the QGIS runs |
| Static checks: Flake8, Bandit, CodeQL (Python, JavaScript), publication audit | CI and CodeQL workflows | one CodeQL alert dismissed as a false positive; no external security audit |
| 0.1.1 published on the QGIS Plugin Repository (ID 7676), experimental | [listing](https://plugins.qgis.org/plugins/forestry_toolkit/), [submission](SUBMISSION.md) | 0.1.2 is uploaded (1 January 2027), its scan passed, it waits for approval; GitHub pre-release `v0.1.2` is the same file |
| Accuracy figures, including weak ones | [benchmarks](BENCHMARKS.md) | several detectors have no field figure |
| Three hosts share one core | [host assessment](MONOREPO.md), `tests/test_hosts.py`, `tests/test_geolibre.py` | RustGIS and GeoLibre have three tools each, in no plugin registry |
| Security design of the assistant and MCP | [security](../SECURITY.md), [MCP guide](MCP_GUIDE.md), [privacy](PRIVACY.md) | tried for real: Gemini (one free model) and the Claude Code CLI as MCP client, with made-up data |
| Open questions | [known limitations](KNOWN_LIMITATIONS.md), [roadmap](../ROADMAP.md) | |

No users, downloads, partners or field validations are claimed: none were measured.

Before applying anywhere, read [community and programs](COMMUNITY.md) and the AI policy in
[AI_PROVENANCE.md](AI_PROVENANCE.md). Still to be supplied by the applicant: their own proposal text, legal entity and
residence, budget, and proof of rights where asked.
