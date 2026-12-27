"""
UI text in the user's language.

English is the source text in the code. Each i18n/id/*.json file maps English to Indonesian for one area.
Plain JSON keeps the plugin free of compiled .qm files; tests/test_i18n.py fails when a text has no translation.
"""
import json
from pathlib import Path

from qgis.core import QgsApplication, QgsSettings

SETTING = "forestry_toolkit/language"
_state = {"language": None, "texts": {}}


def language():
    """'en' or 'id': the plugin setting, or the QGIS language when the setting is 'auto'."""
    if _state["language"] is None:
        wanted = QgsSettings().value(SETTING, "auto")
        if wanted not in ("en", "id"):
            wanted = "id" if (QgsApplication.locale() or "").lower().startswith("id") else "en"
        _state["language"], _state["texts"] = wanted, load(wanted)
    return _state["language"]


def load(code):
    texts = {}
    for path in sorted((Path(__file__).parent / code).glob("*.json")) if code != "en" else ():
        texts.update(json.loads(path.read_text(encoding="utf-8")))
    return texts


def set_language(code):
    """Save 'auto', 'en' or 'id' and use it from the next tr() call on."""
    QgsSettings().setValue(SETTING, code)
    _state["language"] = None


def tr(text):
    language()
    return _state["texts"].get(text, text)
