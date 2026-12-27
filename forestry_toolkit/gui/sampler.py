"""Measure crowns on the orthophoto to find the two settings that decide how well tree detection works."""
import html

import numpy as np
from qgis.core import Qgis, QgsCoordinateTransform, QgsDistanceArea, QgsGeometry, QgsProject
from qgis.gui import QgsMapLayerComboBox, QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton,
                                 QVBoxLayout)

from ..core.trees import exg_inside, exg_limit
from ..i18n import tr


def circle(canvas, a, b, color):
    """Rubber band of the circle with the diameter a-b."""
    band = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
    fill = QColor(color)
    fill.setAlpha(50)
    band.setStrokeColor(QColor(color))
    band.setFillColor(fill)
    band.setWidth(2)
    centre = QgsGeometry.unaryUnion([QgsGeometry.fromPointXY(a), QgsGeometry.fromPointXY(b)]).centroid()
    band.setToGeometry(centre.buffer(a.distance(b) / 2, 24), None)
    return band


class CircleTool(QgsMapTool):
    """Drag from one edge of a circle to the opposite edge."""
    drawn = pyqtSignal(object, object)

    def __init__(self, canvas, color):
        super().__init__(canvas)
        self.color, self.start, self.band = color, None, None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _forget(self):
        if self.band:
            self.canvas().scene().removeItem(self.band)
        self.start = self.band = None

    def canvasPressEvent(self, event):  # noqa: N802
        self._forget()
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.mapPoint()

    def canvasMoveEvent(self, event):  # noqa: N802
        if self.start:
            start = self.start
            self._forget()
            self.start, self.band = start, circle(self.canvas(), start, event.mapPoint(), self.color())

    def canvasReleaseEvent(self, event):  # noqa: N802
        start = self.start
        self._forget()
        if start and start.distance(event.mapPoint()) > 2 * self.canvas().mapUnitsPerPixel():
            self.drawn.emit(start, event.mapPoint())

    def deactivate(self):
        self._forget()
        super().deactivate()


class Sampler(QDialog):
    def __init__(self, iface):
        super().__init__(iface.mainWindow())
        self.setWindowTitle(tr("Measure crowns on the orthophoto"))
        self.canvas, self.samples = iface.mapCanvas(), []  # samples: (is a crown, diameter in m, ExG values, band)
        self.layer = QgsMapLayerComboBox()
        self.layer.setFilters(Qgis.LayerFilter.RasterLayer)
        text = QLabel(tr("Drag across a crown, from one edge to the other. Measure about ten typical crowns. Then choose "
                         "'Ground or weeds' and mark some places without trees in the same way."))
        self.crown, self.ground = QRadioButton(tr("Crown")), QRadioButton(tr("Ground or weeds"))
        self.crown.setChecked(True)
        self.result = QLabel()
        self.result.setTextFormat(Qt.TextFormat.RichText)
        self.undo, self.again = QPushButton(tr("Undo last")), QPushButton(tr("Start again"))
        self.detect = QPushButton(tr("Detect trees with these values…"))
        for label in (text, self.result):
            label.setWordWrap(True)
        for button in (self.undo, self.again, self.detect):
            button.setAutoDefault(False)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.close)
        close.addButton(self.detect, QDialogButtonBox.ButtonRole.ActionRole)
        form, kinds, row, layout = QFormLayout(), QHBoxLayout(), QHBoxLayout(), QVBoxLayout(self)
        form.addRow(tr("Orthophoto (RGB)"), self.layer)
        for widget in (self.crown, self.ground):
            kinds.addWidget(widget)
        kinds.addStretch()
        for widget in (self.undo, self.again):
            row.addWidget(widget)
        row.addStretch()
        layout.addLayout(form)
        layout.addWidget(text)
        layout.addLayout(kinds)
        layout.addWidget(self.result, 1)
        layout.addLayout(row)
        layout.addWidget(close)
        self.setMinimumWidth(380)
        self.resize(420, 330)  # room for every line of the result: a dialog does not grow with a wrapped label

        self.tool = CircleTool(self.canvas, self._color)
        self.tool.drawn.connect(self.add)
        self.undo.clicked.connect(lambda: self._remove(1))
        self.again.clicked.connect(lambda: self._remove(len(self.samples)))
        self.detect.clicked.connect(self._detect)
        self.layer.layerChanged.connect(lambda _: self._remove(len(self.samples)))
        self._update()

    def _color(self):
        return "#00c853" if self.crown.isChecked() else "#e53935"

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.canvas.setMapTool(self.tool)

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self.canvas.unsetMapTool(self.tool)
        self._remove(len(self.samples))

    def add(self, a, b):
        """Measure the circle between two opposite edges, given in the CRS of the map."""
        layer, project = self.layer.currentLayer(), QgsProject.instance()
        if layer is None:
            return
        map_crs, measure = self.canvas.mapSettings().destinationCrs(), QgsDistanceArea()
        measure.setSourceCrs(map_crs, project.transformContext())
        measure.setEllipsoid(map_crs.ellipsoidAcronym() or "EPSG:7030")
        to_raster = QgsCoordinateTransform(map_crs, layer.crs(), project)
        p, q = to_raster.transform(a), to_raster.transform(b)
        try:
            if layer.providerType() != "gdal" or layer.bandCount() < 3:
                raise ValueError(tr("This layer is not a colour image in a file. Choose an orthophoto."))
            values = exg_inside(layer.source(), (p.x() + q.x()) / 2, (p.y() + q.y()) / 2, p.distance(q) / 2)
        except ValueError as e:
            self._update(str(e))
            return
        if not values.size:
            self._update(tr("The orthophoto has no pixels there."))
            return
        self.samples.append((self.crown.isChecked(), measure.measureLine(a, b), values,
                             circle(self.canvas, a, b, self._color())))
        self._update()

    def _remove(self, count):
        for sample in self.samples[len(self.samples) - count:]:
            self.canvas.scene().removeItem(sample[3])
        del self.samples[len(self.samples) - count:]
        self._update()

    def values(self):
        """Parameters for the tool 'Detect trees'. EXG is there only when the colours can be told apart."""
        sizes = [d for crown, d, _, _ in self.samples if crown]
        plants, others = ([v for c, _, v, _ in self.samples if c is kind] for kind in (True, False))
        limit = exg_limit(np.concatenate(plants), np.concatenate(others)) if plants and others else None
        return ({"DIAMETER": round(float(np.median(sizes)), 1)} if sizes else {}) | (
            {"EXG": round(max(limit, 0.0), 1)} if limit is not None else {})

    def _update(self, problem=""):
        sizes, found = [d for crown, d, _, _ in self.samples if crown], self.values()
        ground = len(self.samples) - len(sizes)
        lines = [tr("Crowns measured: {n}").format(n=len(sizes)) + " · " + tr("places without trees: {n}").format(n=ground)]
        if sizes:
            lines.append(tr("Crown diameter: <b>{median:.1f} m</b> (from {low:.1f} to {high:.1f} m)").format(
                median=float(np.median(sizes)), low=min(sizes), high=max(sizes)))
            if max(sizes) > 2 * min(sizes):
                lines.append(tr("The crowns differ a lot. Also set 'Also look for smaller crowns' in the advanced settings "
                                "of the tool, or detect each part of the stand on its own."))
        if "EXG" in found:
            lines.append(tr("Minimum greenness (ExG): <b>{value:.0f}</b>").format(value=found["EXG"]))
        elif sizes and ground:
            lines.append(tr("The crowns are not greener than the other places, so colour alone cannot tell them apart. "
                            "Use a canopy height model, or draw polygons around the areas to skip."))
        self.result.setText("<br>".join(lines) + (f"<br><b>{html.escape(problem)}</b>" if problem else ""))
        self.detect.setEnabled(bool(sizes))
        for button in (self.undo, self.again):
            button.setEnabled(bool(self.samples))

    def _detect(self):
        import processing
        given = {"INPUT": self.layer.currentLayer().id(), **self.values()}
        self.close()
        QTimer.singleShot(0, lambda: processing.execAlgorithmDialog("forestry:treedetection", given))
