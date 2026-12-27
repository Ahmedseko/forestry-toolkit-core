# Instructions for AI coding assistants

Read [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md) and the latest entry of [docs/HANDOFF.md](docs/HANDOFF.md) first.

* `core/` never imports QGIS. Network only through `net.py`. No new dependencies.
* Every user-facing text needs an Indonesian translation in `i18n/id/`; `tests/test_i18n.py` checks this and that
  `docs/USER_GUIDE.md` is current (`scripts/user_guide.py`).
* Run the tests with the QGIS Python, both 3.40 and 4.x when possible, plus `flake8`. Never test with a real profile.
* Security rules of `assist/` and `mcp/` are deliberate. Do not loosen a permission default without the maintainer.
* Do not push, publish or release without the maintainer's approval. Do not change the two reference projects.
* State the AI tool and model in commit messages (`Co-Authored-By` and one line on what it did).
