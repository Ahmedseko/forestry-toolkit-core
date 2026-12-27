"""Executed only by desktop_smoke.py inside the isolated desktop."""
import faulthandler
import json
import os
import time
import traceback
from pathlib import Path

from qgis import utils
from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.PyQt.QtCore import QT_VERSION_STR, QTimer
from qgis.PyQt.QtWidgets import QApplication

work = Path(os.environ["FTK_SMOKE"]).resolve()
assert work in Path(QgsApplication.qgisSettingsDirPath()).resolve().parents
report = {"qgis": Qgis.QGIS_VERSION, "qt": QT_VERSION_STR, "passed": False}
trace = (work / "stages.log").open("w", encoding="utf-8", buffering=1)
print("loaded", file=trace)
faulthandler.enable(trace)


def settle():
    """Let layouts finish: collapsible groups take their final size only after a few rounds of events."""
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.01)


def states(plugin, dock):
    """Pictures of the states that only a person can judge: an approval, the dialogs and the Indonesian panel."""
    import threading

    from qgis.core import QgsSettings

    from forestry_toolkit.gui.mcp_panel import AddClient
    from forestry_toolkit.gui.options import OptionsPage

    def shot(widget, name, size=None):
        if size:
            widget.resize(*size)
        widget.show()
        settle()
        assert widget.grab().save(str(work / f"{name}.png")), name

    thread = threading.Thread(target=lambda: dock.gateway.call("project_layers", {}, "Claude Code"), daemon=True)
    dock.tabs.setCurrentIndex(2)
    thread.start()
    until = time.time() + 20
    while not dock.gateway.approvals:
        assert time.time() < until, "no approval appeared"
        QApplication.processEvents()
        time.sleep(0.02)
    shot(dock, "approval")
    dock.gateway.approvals[0].decide("deny")
    while thread.is_alive():
        QApplication.processEvents()
        time.sleep(0.02)
    dialog = AddClient(dock, "http://127.0.0.1:8790/mcp")
    # Never put a working client credential into a screenshot.
    shot(dialog, "add_client", (560, 420))
    dialog.close()
    page = OptionsPage(None)
    shot(page, "settings", (640, 900))
    page.deleteLater()
    QgsSettings().setValue("forestry_toolkit/language", "id")
    from forestry_toolkit import i18n
    i18n.set_language("id")
    assert utils.unloadPlugin("forestry_toolkit")
    assert utils.loadPlugin("forestry_toolkit") and utils.startPlugin("forestry_toolkit")
    plugin = utils.plugins["forestry_toolkit"]
    dock = plugin.dock
    dock.setFloating(True)
    for index, name in enumerate(("id_tools", "id_assistant", "id_mcp")):
        dock.tabs.setCurrentIndex(index)
        shot(dock, name, (380, 660))
    i18n.set_language("auto")


def check_layout(dock):
    from qgis.gui import QgsCollapsibleGroupBox
    from qgis.PyQt.QtWidgets import QLabel

    from forestry_toolkit.gui.mcp_panel import McpPanel

    dock.tabs.setCurrentIndex(2)
    panel = dock.findChild(McpPanel)
    boxes = panel.findChildren(QgsCollapsibleGroupBox)
    assert len(boxes) >= 3
    for theme in ("default", "Night Mapping"):
        QgsApplication.setUITheme(theme)
        settle()
        assert QgsApplication.themeName() == theme, QgsApplication.themeName()
        for width in (300, 520):
            dock.resize(width, 760)
            for folded in (True, False):
                for box in boxes:
                    box.setCollapsed(folded)
                panel.refresh()
                settle()
                assert dock.width() == width, dock.width()
                assert panel.no_clients.isVisible() != folded
                assert panel.state.height() < 60
                assert dock.tabs.tabBar().width() >= dock.tabs.tabBar().sizeHint().width()
                for label in panel.findChildren(QLabel):
                    if label.isVisible() and label.wordWrap():
                        assert label.height() >= label.heightForWidth(label.width()), label.objectName()
                key = f"{theme}-{width}-{int(folded)}"
                assert dock.grab().save(str(work / f"{key}.png"))
                report.setdefault("layouts", []).append(key)
    QgsApplication.setUITheme("default")
    dock.resize(380, 660)


def probe():
    try:
        print("plugins", file=trace)
        utils.updateAvailablePlugins()
        for name in ("processing", "forestry_toolkit"):
            if name not in utils.plugins:
                assert utils.loadPlugin(name), name
                assert utils.startPlugin(name), name
        import forestry_toolkit
        import processing
        print("provider", file=trace)
        assert work in Path(forestry_toolkit.__file__).resolve().parents
        registry = QgsApplication.processingRegistry()
        plugin = utils.plugins["forestry_toolkit"]
        provider = plugin.provider
        plugin.initProcessing()
        plugin.initGui()
        assert registry.providerById("forestry") is provider and not provider.missing
        report["algorithms"] = sorted(a.name() for a in provider.algorithms())
        assert len(report["algorithms"]) >= 70
        dock = plugin.dock
        print("dock", file=trace)
        dock.setFloating(True)
        print("floating", file=trace)
        dock.resize(380, 660)
        dock.show()
        print("visible", file=trace)
        QApplication.processEvents()
        assert dock.server is None and dock.gateway is None
        for index, page in enumerate(("tools", "assistant", "mcp")):
            print(page, file=trace)
            dock.tabs.setCurrentIndex(index)
            settle()
            assert dock.grab().save(str(work / f"{page}.png"))
        assert not dock.server.running
        check_layout(dock)
        dock.tabs.setCurrentIndex(0)
        states(plugin, dock)
        dock.tabs.setCurrentIndex(0)
        dock.tools.search.setText("forestry:coordinatefields")
        assert dock.tools.current() == "forestry:coordinatefields"
        from qgis.core import QgsFeature, QgsGeometry, QgsVectorLayer
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "Synthetic", "memory")
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt("POINT(117 -1)"))
        assert layer.dataProvider().addFeatures([feature])[0]
        result = processing.run("forestry:coordinatefields", {"INPUT": layer, "OUTPUT": "TEMPORARY_OUTPUT"})
        output = result["OUTPUT"]
        report["fields"] = output.fields().names()
        assert output.featureCount() == 1 and output.crs() == layer.crs()
        assert utils.unloadPlugin("forestry_toolkit")
        assert registry.providerById("forestry") is None
        assert utils.loadPlugin("forestry_toolkit") and utils.startPlugin("forestry_toolkit")
        assert len(registry.providerById("forestry").algorithms()) == len(report["algorithms"])
        assert utils.unloadPlugin("forestry_toolkit")
        assert registry.providerById("forestry") is None
        report["passed"] = True
    except Exception:
        report["error"] = traceback.format_exc()
    finally:
        (work / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        QgsProject.instance().clear()
        QTimer.singleShot(0, QApplication.quit)


QTimer.singleShot(500, probe)
