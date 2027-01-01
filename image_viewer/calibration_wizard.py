"""素材双线校准。第一条线跟随地图，第二条线始终以屏幕逻辑像素测量。"""

from copy import deepcopy

from PyQt5.QtCore import QLineF, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .map_view import ZoomableMapView, paint_grid
from .regions import grid_clip
from .workspace import Asset, Calibration


class GridSizeBox(QComboBox):
    """每个印刷格在两个方向上分别包含几枚棋子。"""
    def __init__(self, divisions):
        super().__init__()
        for n in range(1, 21):
            self.addItem(f"{5*n} 尺   ·   {n} × {n} 格", n)
        self.setCurrentIndex(divisions - 1)


def _draw_reference(painter, line, circle=False):
    """外伸的刻度在实体底座遮住直径线时也能看到。"""
    painter.save()
    painter.resetTransform()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(Qt.NoBrush)
    color = QColor("#ffce54" if circle else "#42edff")
    for ink, width in ((QColor(0, 0, 0, 195), 4), (color, 2)):
        painter.setPen(QPen(ink, width))
        painter.drawLine(line)
        if circle:
            center, radius = line.center(), line.length() / 2
            painter.drawEllipse(center, radius, radius)
            for direction in (QPointF(1, 0), QPointF(-1, 0), QPointF(0, 1), QPointF(0, -1)):
                painter.drawLine(center + direction * radius, center + direction * (radius + 10))
        else:
            for point in (line.p1(), line.p2()):
                painter.drawEllipse(point, 4, 4)
    painter.restore()


class CalibrationCanvas(ZoomableMapView):
    measured = pyqtSignal()

    def __init__(self, pixmap, asset):
        super().__init__()
        self.pixmap = pixmap
        self.asset = deepcopy(asset) if asset else Asset("", "", pixmap.width(), pixmap.height())
        self.bounds = QRectF(pixmap.rect())
        self.clip = grid_clip(self.asset)
        self.material = QLineF()
        self.diameter = QLineF()
        self.set_tool("ruler")
        self.gesture.connect(self._measure)

    def screen_step(self, enabled):
        if enabled:
            self.asset.cell_px = self.material.length()
            grid = self.asset.grid
            grid.origin_x = self.material.x1() % self.asset.cell_px
            grid.origin_y = self.material.y1() % self.asset.cell_px
        self.locked = enabled
        self.set_tool("diameter" if enabled else "ruler")
        self.diameter = QLineF()
        self.update()

    def to_model(self, pos):
        if self.tool == "diameter":
            return QPointF(pos)
        return super().to_model(pos)

    def _measure(self, mode, a, b):
        line = QLineF(a, b)
        if mode == "ruler":
            if (line.length() * self.scale < 3 or not self.bounds.contains(a)
                    or not self.bounds.contains(b)):
                return
            self.material = line
        elif mode == "diameter" and line.length() >= 5:
            self.diameter = line
        else:
            return
        self.measured.emit()
        self.update()

    def wheelEvent(self, event):
        if self.tool != "diameter":
            super().wheelEvent(event)
        elif not self.diameter.isNull():
            # 放好棋子后可逐像素微调，圆心保持在底座中心。
            line = self.diameter
            radius = max(2.5, line.length() / 2 + event.angleDelta().y() / 240)
            delta = (line.p2() - line.p1()) * (radius / line.length())
            self.diameter = QLineF(line.center() - delta, line.center() + delta)
            self.update()

    def paint_map(self, painter):
        screen = self.tool == "diameter"
        dragging = self.start is not None and not self._pan
        painter.save()
        if screen and not dragging and not self.diameter.isNull():
            # 把第一枚棋子放进起点旁的 5 尺小格，不能把整幅原格压进圆内。
            painter.resetTransform()
            painter.translate(self.diameter.center())
            step = self.asset.play_cell_px
            scale = self.diameter.length() / step
            painter.scale(scale, scale)
            anchor = self.material.p1()
            dx = -1 if self.material.dx() < -step/2 or anchor.x()+step > self.bounds.width() else 1
            dy = -1 if self.material.dy() < -step/2 or anchor.y()+step > self.bounds.height() else 1
            painter.translate(-anchor - QPointF(dx, dy) * (step/2))
        elif screen:
            painter.setOpacity(0.25)
        painter.drawPixmap(0, 0, self.pixmap)
        if screen and not dragging and not self.diameter.isNull():
            paint_grid(painter, self.asset, self.clip)
            # 在黄圈外标出完整小格，便于在纸面格线很浅时核对棋子。
            painter.resetTransform()
            side = self.diameter.length()
            box = QRectF(0, 0, side, side)
            box.moveCenter(self.diameter.center())
            painter.setBrush(Qt.NoBrush)
            for ink, width in ((QColor(0, 0, 0, 155), 3), (QColor("#42edff"), 1)):
                painter.setPen(QPen(ink, width))
                painter.drawRect(box)
        painter.restore()
        if screen:
            line = QLineF(self.start, self.end) if dragging else self.diameter
            if not line.isNull():
                _draw_reference(painter, line, circle=True)
        elif not dragging and not self.material.isNull():
            _draw_reference(painter, self.transform().map(self.material))


class CalibrationWizard(QDialog):
    def __init__(self, pixmap, asset=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("棋子尺寸校准" + (f"  ·  {asset.name}" if asset else ""))
        self.resize(960, 680)
        self.calibration = None
        root = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: bold; font-size: 16px")
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        root.addWidget(self.title)
        root.addWidget(self.hint)
        self.canvas = CalibrationCanvas(pixmap, asset)
        sizes = QHBoxLayout()
        sizes.addWidget(QLabel("原图每格"))
        self.grid_size = GridSizeBox(self.canvas.asset.grid.divisions)
        self.grid_size.currentIndexChanged.connect(self._size_changed)
        sizes.addWidget(self.grid_size)
        sizes.addWidget(QLabel("每个小格放一枚 5 尺棋子"))
        sizes.addStretch()
        root.addLayout(sizes)
        self.canvas.measured.connect(self._update_step)
        root.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        root.addLayout(row)
        self.back = QPushButton("上一步")
        self.back.clicked.connect(lambda: self._step(False))
        row.addWidget(self.back)
        row.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.next = QPushButton()
        self.next.setDefault(True)
        self.next.clicked.connect(self._advance)
        row.addWidget(self.next)
        self._update_step()
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        self.canvas.fit(self.canvas.bounds)

    def _size_changed(self):
        grid = self.canvas.asset.grid
        grid.divisions = self.grid_size.currentData()
        grid.enabled = grid.divisions > 1
        self.canvas.update()

    def _step(self, screen):
        self.canvas.screen_step(screen)
        self._update_step()

    def _update_step(self):
        c = self.canvas
        screen = c.tool == "diameter"
        self.back.setEnabled(screen)
        if screen:
            self.title.setText("2 / 2    画屏幕参考线")
            self.hint.setText("沿棋子底座直径拖动，让黄圈贴合外沿。青框表示一个 5 尺格。松开后可用滚轮微调。")
            self.next.setText("应用校准")
            self.next.setEnabled(not c.diameter.isNull())
        else:
            self.title.setText("1 / 2    画素材参考线")
            self.hint.setText("从原图格线交点拖到相邻交点，量完整一格。10 尺地图也画一整格。可滚轮缩放、中键平移或重画。")
            self.next.setText("下一步")
            self.next.setEnabled(not c.material.isNull())

    def _advance(self):
        c = self.canvas
        if c.tool == "ruler" and not c.material.isNull():
            self._step(True)
        elif not c.diameter.isNull():
            self.calibration = Calibration(c.material.length(), c.diameter.length())
            self.accept()


def calibrate(pixmap, asset, parent):
    dialog = CalibrationWizard(pixmap, asset, parent)
    dialog.setWindowModality(Qt.WindowModal)
    result = dialog.calibration if dialog.exec_() else None
    if result and asset is not None:
        asset.grid = dialog.canvas.asset.grid
    dialog.deleteLater()
    return result
