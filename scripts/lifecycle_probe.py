"""Executed only by desktop_lifecycle.py inside an isolated QGIS: do the steps of a case, then leave as asked."""
import faulthandler
import json
import os
import threading
import time
import traceback
from pathlib import Path

from qgis import utils
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QApplication

case = json.loads(os.environ["FTK_CASE"])
report = Path(os.environ["FTK_REPORT"])
assert report.parent.resolve() in Path(QgsApplication.qgisSettingsDirPath()).resolve().parents
trace = (report.parent / "stages.log").open("a", encoding="utf-8", buffering=1)
faulthandler.enable(trace)
faulthandler.dump_traceback_later(60, file=trace)  # where it hangs, when it does
state = {"reached": [], "error": None}


def note(stage):
    state["reached"].append(stage)
    report.write_text(json.dumps(state), encoding="utf-8")


def pump(seconds, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end and not until():
        QApplication.processEvents()
        time.sleep(0.01)


def plugin():
    return utils.plugins["forestry_toolkit"]


def step(name):
    if name == "open":
        dock = plugin().dock
        dock.show()
        for index in range(dock.tabs.count()):
            dock.tabs.setCurrentIndex(index)
            pump(0.3)
    elif name == "tool":
        import processing
        layer = next(v for v in QgsProject.instance().mapLayers().values() if v.name() == "Trees")
        result = processing.run("forestry:coordinatefields", {"INPUT": layer, "OUTPUT": "TEMPORARY_OUTPUT"})
        QgsProject.instance().addMapLayer(result["OUTPUT"])
        pump(0.5)
    elif name == "server":
        plugin().dock.server.start(0)
        assert plugin().dock.server.running
    elif name == "approval":  # a client waits for the answer of the user
        gateway = plugin().dock.gateway

        def ask():
            try:
                gateway.call("project_layers", {}, "Test client")
            except Exception:  # refused when QGIS leaves
                pass
        threading.Thread(target=ask, daemon=True).start()
        pump(15, lambda: gateway.approvals)
        assert gateway.approvals, "no approval appeared"
    elif name in ("assistant", "connection"):  # a request to a service that never answers
        from forestry_toolkit.assist import policy
        for key, value in (("provider", "custom"), ("url_custom", os.environ["FTK_SILENT"]), ("model_custom", "none")):
            policy.set_setting(key, value)
        if name == "assistant":
            chat = plugin().dock.chat
            chat.session.send("test")
            pump(1)
            assert chat.session.busy
        else:
            from forestry_toolkit.gui.options import OptionsPage
            page = OptionsPage(None)
            page._test()
            pump(1)
            page.deleteLater()
        from forestry_toolkit.threads import Worker
        assert any(w.isRunning() for w in Worker._alive), "the request is not running any more"
    elif name == "reload":
        for _ in range(3):
            assert utils.unloadPlugin("forestry_toolkit")
            assert QgsApplication.processingRegistry().providerById("forestry") is None
            assert utils.loadPlugin("forestry_toolkit") and utils.startPlugin("forestry_toolkit")
            assert QgsApplication.processingRegistry().providerById("forestry") is not None
            step("open")
    elif name == "unload":
        assert utils.unloadPlugin("forestry_toolkit")
        assert QgsApplication.processingRegistry().providerById("forestry") is None
        pump(1)


def blocked():
    """Still here: say which question keeps QGIS from leaving."""
    box = QApplication.activeModalWidget()
    if box:
        state["error"] = f"a dialog blocks the exit: {box.windowTitle()}: {getattr(box, 'text', str)()}"
        state["error"] += f" | tasks: {[t.description() for t in QgsApplication.taskManager().activeTasks()]}"
        note("blocked")


def leave():
    QgsProject.instance().setDirty(False)  # as after saving: no question on the way out
    note("leaving")
    QTimer.singleShot(10000, blocked)
    how = case["exit"]
    if how == "menu":
        utils.iface.actionExit().trigger()
    elif how == "window":
        utils.iface.mainWindow().close()
    else:  # "quit": the application ends without the steps QGIS takes when the user leaves
        QApplication.quit()


def run():
    try:
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=tree:integer", "Trees", "memory")
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt("POINT(117 -1)"))
        assert layer.dataProvider().addFeatures([feature])[0]
        QgsProject.instance().addMapLayer(layer)
        assert ("forestry_toolkit" in utils.plugins) == case["plugin"], sorted(utils.plugins)
        note("ready")
        for name in case["steps"]:
            step(name)
            note(name)
    except Exception:
        state["error"] = traceback.format_exc()
    finally:
        QTimer.singleShot(0, leave)


QTimer.singleShot(2000, run)
