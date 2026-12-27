# Instructions for AI coding assistants

Read [docs/HANDOFF_CODEX.md](docs/HANDOFF_CODEX.md) first (current state, open bugs, next work), then
[docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md). The repository is `Ahmedseko/forestry-toolkit-core`; the QGIS
plugin is its first host ([docs/MONOREPO.md](docs/MONOREPO.md)). Reply to the maintainer in Indonesian.

* `testing_assets/` is private company and third-party data: never commit, package, upload, publish or send it to an AI
  or cloud service; print counts and status, not contents or names. Source data is read only. Never run `git clean -x`.
* Keep `forestry_toolkit/core/` free of QGIS and Qt (`tests/test_core_standalone.py`). Never rename an algorithm or the
  plugin folder.
* Never print or store API keys or tokens. Ask before anything that sends data out, uses a paid quota or installs software.
* Do not push, merge to `main`, publish, release or rename without the maintainer's approval.
* `core/` never imports QGIS. Network only through `net.py`. No new dependencies.
* Every user-facing text needs an Indonesian translation in `i18n/id/`; `tests/test_i18n.py` checks this and that
  `docs/USER_GUIDE.md` is current (`scripts/user_guide.py`).
* Run the tests with the QGIS Python, both 3.40 and 4.x when possible, plus `flake8`. Never test with a real profile.
* Security rules of `assist/` and `mcp/` are deliberate. Do not loosen a permission default without the maintainer.
* Do not change the reference projects (the ArcGIS Pro toolkit and LandTree Analyzer).
* State the AI tool and model in commit messages (`Co-Authored-By` and one line on what it did).
