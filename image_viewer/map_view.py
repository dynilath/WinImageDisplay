"""共用的画布导航和网格绘制。模型原点保持在 center 对应的视口中心。"""

import math

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QTransform
from PyQt5.QtWidgets import QWidget


def paint_grid(painter, asset, clip):
    grid = asset.grid
    if not grid.enabled or clip.isEmpty():
        return
    step = asset.cell_px / grid.divisions
    # 按可见范围绘制，避免缩略预览时大量亚像素线条叠成色块。
    transform = painter.worldTransform()
    if math.hypot(transform.m11(), transform.m12()) * step < 2:
        return
    bounds = transform.inverted()[0].mapRect(QRectF(painter.viewport()))
    bounds = bounds.intersected(clip.boundingRect())
    if bounds.isEmpty():
        return
    painter.save()
    painter.setClipPath(clip)
    color = QColor(grid.color)
    color.setAlphaF(grid.opacity / 100)
    painter.setPen(QPen(color, 0))

    def positions(origin, low, high):
        for i in range(math.ceil((low - origin) / step), math.floor((high - origin) / step) + 1):
            if not grid.only_subdivisions or i % grid.divisions:
                yield origin + i * step

    for x in positions(grid.origin_x, bounds.left(), bounds.right()):
        painter.drawLine(QPointF(x, bounds.top()), QPointF(x, bounds.bottom()))
    for y in positions(grid.origin_y, bounds.top(), bounds.bottom()):
        painter.drawLine(QPointF(bounds.left(), y), QPointF(bounds.right(), y))
    painter.restore()


class MapView(QWidget):
    view_changed = pyqtSignal()
    gesture = pyqtSignal(str, QPointF, QPointF)
    moving = pyqtSignal(QPointF)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.center = QPointF()
        self.scale = 1.0
        self.locked = False
        self.start = self.end = None
        self.tool = "pan"
        self._pan = False
        self.setMinimumSize(240, 180)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.set_tool("pan")

    def set_tool(self, tool):
        self.start = self.end = None
        self.tool = tool
        cursor = {"pan": Qt.OpenHandCursor, "move": Qt.SizeAllCursor,
                  "reveal": Qt.PointingHandCursor}.get(tool, Qt.CrossCursor)
        self.setCursor(cursor)
        self.update()

    def transform(self):
        t = QTransform()
        t.translate(self.width() / 2, self.height() / 2)
        t.scale(self.scale, self.scale)
        t.translate(-self.center.x(), -self.center.y())
        return t

    def to_model(self, pos):
        return self.transform().inverted()[0].map(QPointF(pos))

    def fit(self, bounds):
        if bounds.isEmpty() or self.locked:
            return
        self.center = bounds.center()
        self.scale = min(self.width() / bounds.width(), self.height() / bounds.height()) * 0.94
        self.view_changed.emit()
        self.update()

    def wheelEvent(self, event):
        if self.locked or self.start is not None or not event.angleDelta().y():
            return
        pos = event.position()
        anchor = self.to_model(pos)
        self.scale = min(500, max(0.001, self.scale * 1.15 ** (event.angleDelta().y() / 120)))
        self.center += anchor - self.to_model(pos)
        self.view_changed.emit()
        self.update()

    def mousePressEvent(self, event):
        if self.start is not None:
            return
        if event.button() == Qt.RightButton:
            point = self.to_model(event.pos())
            self.gesture.emit("right", point, point)
            return
        if event.button() not in (Qt.MiddleButton, Qt.LeftButton):
            return
        self._pan = event.button() == Qt.MiddleButton or self.tool == "pan"
        if self.locked and (self._pan or self.tool == "move"):
            return
        self.start = self.end = event.localPos()
        if self._pan:
            self.setCursor(Qt.ClosedHandCursor)
        elif self.tool == "move":
            self.gesture.emit("select", self.to_model(self.start), self.to_model(self.start))
        self.update()

    def _drag(self, pos):
        delta = (pos - self.end) / self.scale
        self.end = pos
        if self._pan:
            self.center -= delta
        elif self.tool == "move":
            self.moving.emit(delta)
        self.update()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self._drag(event.localPos())

    def mouseReleaseEvent(self, event):
        if self.start is None or event.button() not in (Qt.MiddleButton, Qt.LeftButton):
            return
        self._drag(event.localPos())
        a, b = self.to_model(self.start), self.to_model(self.end)
        self.set_tool(self.tool)
        if self._pan:
            self.view_changed.emit()
        else:
            self.gesture.emit(self.tool, a, b)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#161c24"))
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setTransform(self.transform())
        self.paint_map(painter)
        painter.resetTransform()
        if self.start is None or self._pan or self.tool == "move":
            return
        painter.setPen(QPen(QColor("#57e6ff"), 2, Qt.DashLine))
        if self.tool in ("fog", "box"):
            painter.setBrush(QColor(0, 0, 0, 160) if self.tool == "fog" else Qt.NoBrush)
            painter.drawRect(QRectF(self.start, self.end).normalized())
        elif self.tool in ("wall", "ruler", "screen"):
            painter.drawLine(self.start, self.end)
