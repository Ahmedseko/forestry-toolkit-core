"""Panels and dialogs without a running QGIS desktop. How they look is checked by eye, see docs/TESTING.md."""
import unittest
from types import SimpleNamespace

from tests import env
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject,
                       QgsRasterLayer)
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QWidget

from forestry_toolkit.assist import policy
from forestry_toolkit.assist.gateway import Gateway
from forestry_toolkit.gui.approvals import ApprovalPanel
from forestry_toolkit.gui.chat import ChatPanel
from forestry_toolkit.gui.dock import ToolkitDock
from forestry_toolkit.gui.mcp_panel import AddClient, McpPanel
from forestry_toolkit.gui.options import OptionsPage
from forestry_toolkit.gui.sampler import Sampler
from forestry_toolkit.gui.tools import ID, ToolsPanel
from forestry_toolkit.mcp import clients
from forestry_toolkit.mcp.server import Server


class Iface(SimpleNamespace):
    """The few parts of the QGIS interface that the panels use."""

    def __init__(self):
        window, canvas, bar = QMainWindow(), QgsMapCanvas(), QgsMessageBar()
        super().__init__(mainWindow=lambda: window, mapCanvas=lambda: canvas, messageBar=lambda: bar,
                         activeLayer=lambda: None)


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


class Ai(unittest.TestCase):
    """The optional panels: what they show and what they save."""

    def setUp(self):
        self.gateway = Gateway(None)
        self.addCleanup(self.gateway.close)

    def tearDown(self):
        for name in ("provider", "url_custom", "model_custom", "read_only", "tier_data", "consent_url_custom",
                     "model_ollama", "url_ollama"):
            policy.set_setting(name, None)

    def test_chat(self):
        panel = ChatPanel(Iface(), self.gateway)
        self.assertIn("Choose a service", panel.view.toPlainText())
        policy.set_setting("url_custom", "https://ai.example.org/v1")
        policy.set_setting("model_custom", "m")
        policy.set_setting("provider", "custom")
        panel.reload()
        self.assertEqual((panel.provider.currentData(), panel.model.currentText()), ("custom", "m"))
        self.assertIn("ai.example.org", panel.view.toPlainText(), "the user must see where messages go")
        from qgis.PyQt.QtCore import QUrl
        panel._link(QUrl("consent:"))
        self.assertIsNone(panel._problem())
        policy.set_setting("url_custom", "https://other.example.org/v1")
        self.assertIsNotNone(panel._problem())
        panel._add("user", "<i>How many?</i>\nSecond line")
        panel._add("tool", "✓ List the layers")
        panel._add("assistant", "**64** trees <img src='https://example.org/x.png'>\n\n| a | b |\n|---|---|\n| 1 | 2 |")
        panel._add("error", "No connection")
        text, page = panel.view.toPlainText(), panel.view.toHtml()
        for words in ("<i>How many?</i>", "Second line", "List the layers", "64 trees", "Try again"):
            self.assertIn(words, text)
        self.assertNotIn("**", text)
        self.assertNotIn("<img", page)
        panel.clear.click()
        self.assertNotIn("64 trees", panel.view.toPlainText())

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

    def test_permissions(self):
        panel = McpPanel(Iface(), self.gateway, Server(self.gateway, "0.1.0"))
        rights = panel.permissions.findChild(QWidget, "forestryPermissions")
        combo = rights.combos["data"]
        self.assertEqual(policy.mode("data"), "ask")
        combo.setCurrentIndex(combo.findData("deny"))
        self.assertEqual(policy.mode("data"), "deny")
        self.assertTrue(rights.read_only.isChecked())
        self.assertEqual((policy.mode("write"), rights.combos["write"].isEnabled()), ("deny", False))
        rights.read_only.setChecked(False)
        self.assertEqual(policy.mode("write"), "ask")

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
