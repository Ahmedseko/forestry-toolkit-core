"""Panels and dialogs without a running QGIS desktop. How they look is checked by eye, see docs/TESTING.md."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy

from tests import env
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsSettings)
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QWidget

from forestry_toolkit.ai import history, session
from forestry_toolkit.assist import gateway as gate, policy
from forestry_toolkit.assist.gateway import Gateway
from forestry_toolkit.gui.approvals import ApprovalPanel
from forestry_toolkit.gui.chat import ChatPanel
from forestry_toolkit.gui.dock import ToolkitDock
from forestry_toolkit.gui import messages
from forestry_toolkit.gui.messages import FileCard, ResultCard, made_file, readable_math
from forestry_toolkit.gui.mcp_panel import AddClient, McpPanel
from forestry_toolkit.gui.options import OptionsPage
from forestry_toolkit.gui.permissions import PermissionDialog
from forestry_toolkit.gui.sampler import Sampler
from forestry_toolkit.gui.style import COLOURS
from forestry_toolkit.gui.tools import EXPANDED, ID, KEY, ToolsPanel
from forestry_toolkit.mcp import clients
from forestry_toolkit.mcp.server import Server


class Iface(SimpleNamespace):
    """The few parts of the QGIS interface that the panels use."""

    def __init__(self):
        window, canvas, bar = QMainWindow(), QgsMapCanvas(), QgsMessageBar()
        super().__init__(mainWindow=lambda: window, mapCanvas=lambda: canvas, messageBar=lambda: bar,
                         activeLayer=lambda: None)


class Contrast(unittest.TestCase):
    def test_text_colours_are_readable_on_light_and_dark_windows(self):
        def light(colour):
            parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in parts)
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        for name, pair in COLOURS.items():
            for colour, backgrounds in zip(pair, (("#ffffff", "#f0f0f0"), ("#323232", "#424242"))):
                for background in backgrounds:
                    low, high = sorted((light(colour), light(background)))
                    self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5, (name, colour, background))


class DockWidth(unittest.TestCase):
    def test_narrowest_dock_shows_every_tab(self):
        before = QgsApplication.themeName()
        self.addCleanup(QgsApplication.setUITheme, before or "default")
        for theme in ("Night Mapping", "default"):
            QgsApplication.setUITheme(theme)
            dock = ToolkitDock(Iface(), QgsApplication.processingRegistry().providerById("forestry"))
            dock.setFloating(True)
            dock.show()
            dock.resize(100, 600)
            for _ in range(10):
                QApplication.processEvents()
            bar = dock.tabs.tabBar()
            self.assertLess(bar.tabRect(bar.count() - 1).right(), bar.width(), theme)
            self.assertLess(dock.width() - bar.width(), 120, theme)  # no wider than the titles need; fonts vary
            dock.shutdown()
            dock.close()


class CrownSampler(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        path, self.trees = env.orthophoto([(15, 15), (30, 30), (45, 45)], 6.0)
        self.layer = QgsRasterLayer(path, "ortho")
        QgsProject.instance().addMapLayer(self.layer)
        self.iface = Iface()
        self.iface.mapCanvas().setDestinationCrs(self.layer.crs())
        self.sampler = Sampler(self.iface)
        self.sampler.layer.setLayer(self.layer)

    def draw(self, x, y, diameter):
        self.sampler.add(QgsPointXY(x - diameter / 2, y), QgsPointXY(x + diameter / 2, y))

    def test_values_for_detection(self):
        for x, y in self.trees:
            self.draw(x, y, 6.0)
        self.assertEqual(self.sampler.values(), {"DIAMETER": 6.0})
        self.sampler.ground.setChecked(True)
        x, y = self.trees[0]
        self.draw(x + 8, y, 3.0)
        found = self.sampler.values()
        self.assertTrue(20 < found["EXG"] < 85, found)  # the ground ends near 20, the crowns start at 85
        self.assertIn("3", self.sampler.result.text())
        self.sampler.undo.click()
        self.assertNotIn("EXG", self.sampler.values())
        self.sampler.again.click()
        self.assertEqual((self.sampler.values(), self.sampler.detect.isEnabled()), ({}, False))
        result, _ = env.run("treedetection", INPUT=self.layer, **found)
        self.assertEqual(result["COUNT"], 3)

    def test_map_in_another_crs(self):
        degrees = QgsCoordinateReferenceSystem("EPSG:4326")
        self.iface.mapCanvas().setDestinationCrs(degrees)
        move = QgsCoordinateTransform(self.layer.crs(), degrees, QgsProject.instance())
        x, y = self.trees[1]
        self.sampler.add(move.transform(QgsPointXY(x - 3, y)), move.transform(QgsPointXY(x + 3, y)))
        self.assertAlmostEqual(self.sampler.values()["DIAMETER"], 6.0, 1)

    def test_same_colour_and_wrong_places(self):
        x, y = self.trees[0]
        self.draw(x, y, 6.0)
        self.sampler.ground.setChecked(True)
        self.draw(*self.trees[1], 6.0)
        self.assertNotIn("EXG", self.sampler.values())
        self.draw(x + 9000, y, 6.0)
        self.assertEqual(len(self.sampler.samples), 2)


class Tools(unittest.TestCase):
    def test_search(self):
        opened = []
        panel = ToolsPanel(Iface(), env.PROVIDER, [("gui:x", "trees", "My extra", "Help text", env.APP.windowIcon(),
                                                    lambda: opened.append(1))])

        def shown():
            return [i.data(0, ID) for i in panel._items() if i.childCount() == 0 and not i.isHidden()]
        every = {a.id() for a in env.PROVIDER.algorithms()}
        self.assertLessEqual(every, set(shown()))
        panel.search.setText("detect tree onnx")
        self.assertEqual(shown(), ["forestry:treedetectiononnx"])
        self.assertEqual(panel.current(), "forestry:treedetectiononnx")
        panel.search.setText("no such tool")
        self.assertEqual((shown(), panel.nothing.isHidden()), ([], False))
        panel.search.setText("my extra")
        panel.search.returnPressed.emit()
        self.assertEqual(opened, [1])

    def test_keys_that_expand_a_tool_and_what_is_remembered(self):
        saved = QgsSettings().value(EXPANDED, None)
        self.addCleanup(lambda: QgsSettings().setValue(EXPANDED, saved) if saved else QgsSettings().remove(EXPANDED))
        panel = ToolsPanel(Iface(), env.PROVIDER)
        heading = next(h for h in (panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount()))
                       if h.data(0, KEY) == "inventory")
        self.assertRegex(heading.text(0), r"\(\d+\)$")
        leaf = heading.child(0)
        for expanded in (True, False):  # Qt reports this for a tool too, when + or * is pressed
            panel._remember(leaf, expanded)
        panel.tree.expandItem(heading)
        self.assertIn("inventory", QgsSettings().value(EXPANDED).split(","))
        panel.tree.collapseItem(heading)
        self.assertNotIn("inventory", QgsSettings().value(EXPANDED).split(","))
        panel.search.setText("volume")  # a search opens topics but does not change what is remembered
        self.assertNotIn("inventory", QgsSettings().value(EXPANDED).split(","))
        self.assertLess(int(heading.text(0).rsplit("(", 1)[1][:-1]), 9)


class Ai(unittest.TestCase):
    """The optional panels: what they show and what they save."""

    def setUp(self):
        self.gateway = Gateway(None)
        self.addCleanup(self.gateway.close)

    def tearDown(self):
        for name in ("provider", "url_custom", "model_custom", "read_only", "tier_data", "consent_url_custom",
                     "model_ollama", "url_ollama", "assistant_mode"):
            policy.set_setting(name, None)

    def chat(self):
        panel = ChatPanel(Iface(), self.gateway)
        policy.set_setting("url_custom", "https://ai.example.org/v1")
        policy.set_setting("model_custom", "m")
        policy.set_setting("provider", "custom")
        panel.reload()
        return panel

    def test_chat(self):
        panel = ChatPanel(Iface(), self.gateway)
        self.assertIn("Choose a service", panel.text())
        self.assertFalse(panel.mode.isEnabled())
        panel = self.chat()
        self.assertEqual((panel.provider.currentData(), panel.model.currentText()), ("custom", "m"))
        self.assertIn("ai.example.org", panel.text(), "the user must see where messages go")
        self.assertEqual(panel.mode.currentData(), "read_only")
        panel._link(QUrl("consent:"))
        self.assertIsNone(panel._problem())
        policy.set_setting("url_custom", "https://other.example.org/v1")
        self.assertIsNotNone(panel._problem())
        panel._add("user", "<i>How many?</i>\nSecond line")
        panel._add("tool", "✓ List the layers")
        panel._add("assistant", "**64** trees <img src='https://example.org/x.png'>\n\n| a | b |\n|---|---|\n| 1 | 2 |")
        panel._add("error", "No connection")
        self.assertEqual([item.kind for item in panel.items], ["user", "assistant", "error"])
        self.assertEqual(panel.items[0].label.toPlainText(), "<i>How many?</i>\nSecond line")
        view = panel.items[1].view
        self.assertIn("64 trees", view.toPlainText())
        self.assertNotIn("**", view.toPlainText())
        self.assertNotIn("<img", view.toHtml())
        self.assertIsNone(view.loadResource(2, QUrl("https://example.org/x.png")))
        panel.clear.click()
        self.assertEqual(panel.items, [])
        self.assertNotIn("64 trees", panel.text())

    def test_formulas_become_plain_signs(self):
        self.assertEqual(readable_math(r"$$V = \frac{\pi}{4} \cdot d^{2} \times h$$"), "V = (π) / (4) · d² × h")
        self.assertEqual(readable_math(r"costs $5 and $7 in `$x_1$`"), r"costs $5 and $7 in `$x_1$`")

    def test_formulas_as_a_model_wrote_them(self):
        self.assertEqual(readable_math(r"ratio $0.21$, $\text{CO}_2$ and $\text{CO}_{2}$"), "ratio 0.21, CO₂ and CO₂")
        written = r"panjang ($L$), tinggi $h$; US$ and A$ stay"
        self.assertEqual(readable_math(written), "panjang (L), tinggi h; US$ and A$ stay")

    def test_an_answer_grows_and_keeps_its_place(self):
        panel = self.chat()
        panel._partial("**Hel")
        panel._partial("lo**")
        panel.redraw.stop()
        panel._draw_stream()
        self.assertEqual(panel.items[0].view.toPlainText(), "Hello ▍")  # more is coming
        self.assertTrue(panel.items[0].copy.isHidden(), "no Copy while it is being written")
        panel._add("assistant", "**Hello** you")
        self.assertEqual([item.text for item in panel.items], ["**Hello** you"])
        self.assertFalse(panel.items[0].copy.isHidden())

    def test_tool_and_result_cards(self):
        layer = env.vector("Point", ["POINT(1 1)", "POINT(2 2)"], "name:string,volume:double",
                           [["a", 1.5], ["b", 2.0]], name="trees_volume")
        QgsProject.instance().addMapLayer(layer)
        panel = self.chat()
        state = {"key": 1, "name": "processing_run", "title": "Run an analysis tool", "algorithm": "forestry:x",
                 "status": "running", "arguments": "{}", "result": "", "outputs": []}
        panel._tool(state)
        card = panel.items[-1]
        self.assertFalse(card.stop.isHidden())
        self.assertTrue(card.detail.isHidden())
        card.head.setChecked(True)
        self.assertFalse(card.detail.isHidden())
        panel._tool({**state, "status": "completed", "result": "{}",
                     "outputs": [{"id": layer.id(), "name": layer.name()}]})
        self.assertTrue(card.stop.isHidden())
        result = panel.items[-1]
        self.assertEqual((result.kind, card.status), ("result", "completed"))
        result.stats.click()
        self.assertIn("volume: sum 3.5", result.numbers.toPlainText())
        QgsProject.instance().removeMapLayer(layer.id())
        result.zoom.click()
        self.assertIn("no longer", result.numbers.toPlainText())

    def test_cards_of_files_tables_and_rasters(self):
        table = env.vector("None", [None], "volume:double", [[1.5]], name="totals")
        raster = QgsRasterLayer(env.raster(numpy.ones((3, 3))), "slope")
        QgsProject.instance().addMapLayers([table, raster])
        report = policy.output_dir() / "stands.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        self.addCleanup(report.unlink)
        panel = self.chat()
        for made in ({"id": table.id(), "name": "totals"}, {"id": raster.id(), "name": "slope", "method": "Form 0.7"}):
            panel._append(ResultCard(None, made["id"], made["name"], made.get("method")))
        card_table, card_raster = panel.items[-2:]
        self.assertTrue(card_table.zoom.isHidden() and card_table.visible.isHidden())
        self.assertFalse(card_table.table.isHidden())
        self.assertTrue(card_raster.table.isHidden())
        head, body = card_raster.method
        head.setChecked(True)
        self.assertEqual((body.isHidden(), body.toPlainText()), (False, "Form 0.7"))
        made = session.outputs_of("report_generate", {"file": str(report)})
        self.assertEqual(made, [{"file": str(report), "name": "stands.html"}])
        self.assertEqual(made_file(made[0]["file"]).name, "stands.html")
        for path in (Path(__file__), report.with_name("missing.html"), Path("C:/Windows/win.ini")):
            self.assertIsNone(made_file(str(path)), path)
        card = panel._append(FileCard(str(Path(__file__)), "no.py"))
        with mock.patch.object(messages.QDesktopServices, "openUrl") as opened:
            card.open.click()
        opened.assert_not_called()
        self.assertIn("no longer", card.note.toPlainText())

    def test_earlier_chats(self):
        history.delete_all()
        self.addCleanup(history.delete_all)
        panel = self.chat()
        panel._add("user", "How many trees?")
        panel._add("assistant", "64")
        panel.session.chat = object()  # something was really sent
        panel.clear.click()
        (saved, title), = history.chats()
        self.assertEqual(title, "How many trees?")
        panel._open(saved)
        self.assertEqual([item.kind for item in panel.items], ["user", "assistant", "note"])
        self.assertIsNone(panel.session.chat, "an earlier chat is only shown")
        panel._delete_shown()
        self.assertEqual((history.chats(), panel.items), ([], []))
        with self.assertRaises(ValueError):
            history.delete("../../x")

    def test_the_mode_of_the_assistant(self):
        panel = self.chat()
        self.addCleanup(policy.set_setting, "assistant_mode", None)
        panel._choose_mode(panel.mode.findData("ask"))
        self.assertEqual((panel.mode.currentData(), self.gateway.grants.mode(panel.session.destination())),
                         ("ask", "ask"))
        self.assertEqual(self.gateway.grants.mode("mcp|x"), "ask", "the mode itself is for the assistant")
        self.assertEqual(self.gateway.grants.run_verdict("mcp|x", "write", "create_layer"), "deny")

    def test_what_is_allowed(self):
        self.addCleanup(self.gateway.grants.revoke_all)
        self.gateway.grants.remember("mcp|Some client", "Some client", "session", "info", "list_layers")
        dialog = PermissionDialog(self.gateway)
        self.assertEqual([dialog.list.topLevelItem(0).text(i) for i in (0, 1)], ["Some client", "list the layers"])
        dialog.list.topLevelItem(0).setSelected(True)
        dialog.one.click()
        self.assertEqual((dialog.list.topLevelItemCount(), self.gateway.grants.saved()), (0, []))

    def test_mcp_panel(self):
        server = Server(self.gateway, "0.1.0")
        panel, approvals = McpPanel(Iface(), self.gateway, server), ApprovalPanel(self.gateway)
        self.assertTrue(approvals.isHidden())
        self.assertIn("Off", panel.state.text())
        panel.pause.click()
        panel.refresh()
        self.assertIn("Paused", panel.state.text())
        dialog = AddClient(None, "http://127.0.0.1:8790/mcp")
        dialog.name.setText("Test client")
        dialog._create()
        name = dialog.name.text()
        self.addCleanup(clients.remove, name)
        self.assertIn("8790", dialog.text.toPlainText())
        panel._clients()
        self.assertEqual(panel.clients.topLevelItem(0).text(0), name)

    def test_a_question_never_overlaps_its_buttons_in_a_full_dock(self):
        dock = ToolkitDock(Iface(), QgsApplication.processingRegistry().providerById("forestry"))
        self.addCleanup(dock.shutdown)
        self.addCleanup(dock.close)
        dock.setFloating(True)
        dock.show()
        dock.tabs.setCurrentIndex(2)
        call = SimpleNamespace(client="Cursor", who="mcp|Cursor|aaaa", tool=gate.TOOLS["create_layer"],
                               arguments={"name": "plots"})
        dock.gateway.approvals.append(gate.Approval(call, "write", "text\n" * 30, choices=("once", "session"),
                                                    preview="line\n" * 12))
        self.addCleanup(dock.gateway.approvals.clear)
        dock.gateway.changed.emit()
        panel = dock.findChild(ApprovalPanel)
        for height in (900, 700, 600):
            dock.resize(420, height)
            for _ in range(10):
                QApplication.processEvents()

            def edges(widget):
                top = widget.mapTo(panel, widget.rect().topLeft()).y()
                return top, top + widget.height()

            stack = [panel.title, panel.scroll, *panel.choices.values(), panel.why, panel.allow, panel.manage]
            for above, below in zip(stack, stack[1:]):
                self.assertLessEqual(edges(above)[1], edges(below)[0], (height, above, below))
            self.assertLessEqual(edges(panel.manage)[1], panel.height(), height)

    def test_the_approval_dialog_offers_every_choice_and_decides_the_chosen_one(self):
        panel = ApprovalPanel(self.gateway)
        tool = gate.TOOLS["create_layer"]

        def ask(tier, choices, who="mcp|Cursor|aaaa"):
            call = SimpleNamespace(client="Cursor", who=who, tool=tool, arguments={"name": "plots"})
            approval = gate.Approval(call, tier, "the exact text", choices=choices, preview="A new layer plots")
            self.gateway.approvals.append(approval)
            self.addCleanup(lambda: approval in self.gateway.approvals and self.gateway.approvals.remove(approval))
            panel.refresh()
            return approval

        def answer(approval, press):
            press()
            self.gateway.approvals.remove(approval)
            panel.refresh()
            return approval.answer.result(0)

        def offered():
            return [choice for choice, button in panel.choices.items() if button.isEnabled()]

        first = ask("write", ("once", "session", "project"))
        self.assertEqual(list(panel.choices), ["once", "session", "project", "tool"])
        self.assertEqual((offered(), panel.choices["once"].isChecked()), (["once", "session", "project"], True))
        self.assertTrue(panel.choices["tool"].toolTip())
        self.assertFalse(panel.detail.isVisibleTo(panel))
        self.assertEqual(panel.detail.toPlainText(), "the exact text")
        # the keyboard alone: arrows choose, Tab reaches both buttons, and the link can be activated
        self.assertTrue(panel.manage.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        order, widget = [], panel.choices["once"]
        for _ in range(12):
            widget = widget.nextInFocusChain()
            order.append(widget)
        self.assertLess(order.index(panel.allow), order.index(panel.deny))
        panel.show()
        QApplication.setActiveWindow(panel)
        panel.choices["once"].setFocus()
        QApplication.processEvents()
        QTest.keyClick(panel.choices["once"], Qt.Key.Key_Down)
        self.assertTrue(panel.choices["session"].isChecked())
        panel.choices["project"].click()
        self.assertEqual(answer(first, panel.allow.click), "project")
        sensitive = ask("edit", ("once",))
        self.assertEqual((offered(), panel.choices["once"].isChecked()), (["once"], True), "nothing carries over")
        self.assertTrue(panel.why.text())
        self.assertEqual(answer(sensitive, panel.deny.click), "deny")

    def test_permissions(self):
        panel = McpPanel(Iface(), self.gateway, Server(self.gateway, "0.1.0"))
        rights = panel.permissions.findChild(QWidget, "forestryPermissions")
        combo = rights.combos["data"]
        self.assertEqual(policy.mode("data"), "ask")
        combo.setCurrentIndex(combo.findData("deny"))
        self.assertEqual(policy.mode("data"), "deny")
        self.assertTrue(rights.read_only.isChecked())
        self.assertEqual((policy.mode("write"), rights.combos["write"].isEnabled()), ("deny", False))
        self.assertEqual(rights.combos["write"].currentData(), "blocked")  # what really happens, not "Ask"
        self.assertEqual(rights.combos["data"].currentData(), "deny")
        rights.read_only.setChecked(False)
        self.assertEqual(policy.mode("write"), "ask")
        self.assertEqual((rights.combos["write"].currentData(), rights.combos["write"].findData("blocked")), ("ask", -1))
        self.assertEqual(policy.mode("write"), "ask")

    def test_settings_page_works_with_the_keyboard_alone(self):
        from qgis.PyQt.QtWidgets import QLabel
        page = OptionsPage(None)
        page.provider.setCurrentIndex(page.provider.findData("openai"))
        self.assertTrue(page.folders.tabChangesFocus(), "Tab must leave the box with the folders")
        links = [w for w in page.findChildren(QLabel) if "<a " in w.text()]
        self.assertGreaterEqual(len(links), 2)  # the FIRMS key and the key of the chosen service
        for label in links:
            self.assertTrue(label.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByKeyboard,
                            label.text())

    def test_settings_page(self):
        self.addCleanup(policy.set_setting, "provider", policy.setting("provider", ""))
        policy.set_setting("provider", "")
        page = OptionsPage(None)
        page.apply()
        self.assertEqual(policy.setting("provider", ""), "", "OK without a choice must not pick a service")
        self.assertFalse(page.model.isEnabled())
        page.per_minute.setValue(30)
        page.provider.setCurrentIndex(page.provider.findData("ollama"))
        page.model.setEditText("qwen3")
        page.apply()
        self.addCleanup(policy.set_setting, "calls_per_minute", None)
        self.assertEqual(policy.setting("calls_per_minute", 120), 30)
        self.assertEqual((policy.setting("provider", ""), policy.setting("model_ollama", "")), ("ollama", "qwen3"))
        self.assertFalse(page.url.isReadOnly() or not page.url.isEnabled())
        page.provider.setCurrentIndex(page.provider.findData("openai"))
        self.assertFalse(page.url.isEnabled(), "the address of a known service must not be changed")


class Folding(unittest.TestCase):
    def test_folded_sections_stay_folded_and_the_status_stays_on_top(self):
        from qgis.gui import QgsCollapsibleGroupBox

        from forestry_toolkit.assist.gateway import Gateway
        from forestry_toolkit.gui.mcp_panel import McpPanel
        from forestry_toolkit.mcp.server import Server

        gateway = Gateway()
        self.addCleanup(gateway.close)
        panel = McpPanel(None, gateway, Server(gateway, "test"))
        panel.resize(400, 900)
        panel.show()
        for box in panel.findChildren(QgsCollapsibleGroupBox):
            box.setCollapsed(True)
        panel._clients()  # what every refresh does
        env.APP.processEvents()
        self.assertFalse(panel.no_clients.isVisible())
        self.assertLess(panel.state.height(), 60)
        for box in panel.findChildren(QgsCollapsibleGroupBox):
            box.setCollapsed(False)
        panel.resize(300, 900)
        env.APP.processEvents()
        from qgis.PyQt.QtWidgets import QLabel
        cut = [w.text() for w in panel.findChildren(QLabel)
               if w.isVisible() and w.wordWrap() and w.height() < w.heightForWidth(w.width())]
        self.assertEqual(cut, [])
        panel.close()


if __name__ == "__main__":
    unittest.main()
