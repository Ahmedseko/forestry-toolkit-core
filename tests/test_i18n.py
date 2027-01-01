"""Every text a user can see has an Indonesian translation, and every algorithm is well formed."""
import ast
import json
import re
import unittest
from pathlib import Path

from tests import env
from qgis.PyQt.QtCore import QFile

from forestry_toolkit import deps, i18n
from forestry_toolkit.ai import providers
from forestry_toolkit.algorithms import base
from forestry_toolkit.assist import gateway, grants, methods
from forestry_toolkit.assist import tools_layers, tools_processing, tools_project  # noqa: F401 - register
from forestry_toolkit.gui import approvals, catalog, chat, mcp_panel, messages, permissions
from forestry_toolkit.mcp import clients

PACKAGE = env.ROOT / "forestry_toolkit"
ERRORS = ("ai/providers.py", "gui/options.py")  # their ValueError texts are shown through tr(str(e))


def calls(tree, names):
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in names
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            yield node.args[0].value


def interface_texts():
    """Texts of the panels and dialogs: literal tr() calls and the tables that are translated by key."""
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        yield from calls(tree, ("tr",))
        # group() translates its title; match the bare name, not re.Match.group()
        yield from (n.args[0].value for n in ast.walk(tree)
                    if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "group")
        if path.relative_to(PACKAGE).as_posix() in ERRORS:
            yield from calls(tree, ("ValueError",))
    yield from (tool.title for tool in gateway.TOOLS.values())
    yield from approvals.TIER_TEXTS.values()
    yield from mcp_panel.MODES.values()
    yield from mcp_panel.HOW.values()
    yield from (status for _, status in mcp_panel.STATUS.values())
    yield from clients.KINDS.values()
    yield from chat.SUGGESTIONS
    yield from (text for _, label, about in chat.MODES for text in (label, about))
    yield from (text for choice in approvals.CHOICES.values() for text in choice)
    yield from (*approvals.EFFECTS.values(), *approvals.AFTER.values(), *(t for pair in permissions.SCOPES for t in pair))
    yield from base.ALIASES.values()
    yield from grants.WHY_NOT.values()
    yield from (word for *_, word in messages.STATUS.values())
    for quantity, _, assumed in methods.METHODS.values():
        yield from (quantity, *assumed)
    yield from (p.title for p in providers.PROVIDERS.values())
    yield from deps.PACKAGES.values()
    yield from (deps.install_command("x", platform)[0] for platform in ("win32", "darwin", "linux"))
    yield from (base.GROUPS[group] for group in catalog.SHORTCUTS)


def texts_of(algorithm):
    """All English texts an algorithm shows, collected by recording what it passes to tr()."""
    seen, original = [], base.tr
    try:
        base.tr = lambda text: seen.append(text) or text
        fresh = type(algorithm)()
        fresh.initAlgorithm({})
        fresh.displayName(), fresh.group(), fresh.shortHelpString()
    finally:
        base.tr = original
    return [t for t in seen if t]


class Algorithms(unittest.TestCase):
    def test_no_module_is_missing(self):
        self.assertEqual(env.PROVIDER.missing, {})

    def test_every_text_is_translated(self):
        known = i18n.load("id")
        for algorithm in env.PROVIDER.algorithms():
            with self.subTest(algorithm.id()):
                self.assertEqual([t for t in texts_of(algorithm) if t not in known], [])

    def test_every_interface_text_is_translated(self):
        known = i18n.load("id")
        self.assertEqual(sorted({t for t in interface_texts() if t and t not in known}), [])

    def test_no_text_is_translated_twice_differently(self):
        seen, differ = {}, []
        for path in sorted((PACKAGE / "i18n" / "id").glob("*.json")):
            for english, indonesian in json.loads(path.read_text(encoding="utf-8")).items():
                if seen.setdefault(english, indonesian) != indonesian:
                    differ.append(english)
        self.assertEqual(differ, [])

    def test_icons_exist(self):
        names = set()
        for path in PACKAGE.rglob("*.py"):
            names.update(re.findall(r'"(/(?:[A-Za-z]+/)?m[A-Za-z0-9_]+\.svg)"', path.read_text(encoding="utf-8")))
        self.assertGreater(len(names), 30)
        self.assertEqual(sorted(n for n in names if not QFile.exists(":/images/themes/default" + n)), [])

    def test_user_guide_is_up_to_date(self):
        from scripts import user_guide
        self.assertEqual(Path(env.ROOT, "docs", "USER_GUIDE.md").read_text(encoding="utf-8"), user_guide.markdown(),
                         "run scripts/user_guide.py")

    def test_ids_help_and_defaults(self):
        for algorithm in env.PROVIDER.algorithms():
            with self.subTest(algorithm.id()):
                self.assertRegex(algorithm.name(), r"^[a-z0-9]+$")
                self.assertGreater(len(algorithm.shortHelpString()), 80, "help text is too short to be useful")
                self.assertNotIn("<b>", algorithm.shortHelpString(), "QGIS paints bold help black on dark themes")
                self.assertTrue(algorithm.outputDefinitions() or algorithm.destinationParameterDefinitions())
                for parameter in algorithm.parameterDefinitions():
                    self.assertRegex(parameter.name(), r"^[A-Z][A-Z0-9_]*$")

    def test_translations_keep_the_placeholders(self):
        for english, indonesian in i18n.load("id").items():
            self.assertEqual(sorted(re.findall(r"\{\w*\}", english)), sorted(re.findall(r"\{\w*\}", indonesian)), english)


if __name__ == "__main__":
    unittest.main()
