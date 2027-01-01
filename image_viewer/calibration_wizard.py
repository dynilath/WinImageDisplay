"""只量原图一整格和屏幕上一枚棋子，格子的尺数由素材配置决定。"""

from PyQt5.QtCore import QLineF, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .calibration_graphics import draw_cell, draw_reference
from .calibration_guide import show_guide
from .map_view import ZoomableMapView
from .workspace import Calibration


class CalibrationCanvas(ZoomableMapView):
    measured = pyqtSignal()

    def __init__(self, pixmap):
        super().__init__()
        self.pixmap = pixmap
        self.bounds = QRectF(pixmap.rect())
        self.material = QLineF()
        self.diameter = QLineF()
        self.set_tool("ruler")
        self.gesture.connect(self._measure)

    def screen_step(self, enabled):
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
        aligned = screen and not dragging and not self.diameter.isNull()
        if aligned:
            # 校准预览只对齐原图整格，不叠加素材的次级网格。
            painter.resetTransform()
            painter.translate(self.diameter.center())
            step = self.material.length()
            scale = self.diameter.length() / step
            painter.scale(scale, scale)
            anchor = self.material.p1()
            dx = -1 if self.material.dx() < -step/2 or anchor.x()+step > self.bounds.width() else 1
            dy = -1 if self.material.dy() < -step/2 or anchor.y()+step > self.bounds.height() else 1
            painter.translate(-anchor - QPointF(dx, dy) * (step/2))
        elif screen:
            painter.setOpacity(0.25)
        painter.drawPixmap(0, 0, self.pixmap)
        if aligned:
            painter.resetTransform()
            draw_cell(painter, self.diameter)
        painter.restore()
        painter.save()
        painter.resetTransform()
        if screen:
            line = QLineF(self.start, self.end) if dragging else self.diameter
            if not line.isNull():
                draw_reference(painter, line, circle=True)
        elif not dragging and not self.material.isNull():
            draw_reference(painter, self.transform().map(self.material))
        painter.restore()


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
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        self.help_button = QPushButton("如何操作？")
        self.help_button.setAutoDefault(False)
        self.help_button.clicked.connect(lambda: show_guide(self, screen=self.canvas.tool == "diameter"))
        header.addWidget(self.help_button)
        root.addLayout(header)
        root.addWidget(self.hint)
        self.canvas = CalibrationCanvas(pixmap)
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

    def _step(self, screen):
        self.canvas.screen_step(screen)
        self._update_step()

    def _update_step(self):
        c = self.canvas
        screen = c.tool == "diameter"
        self.back.setEnabled(screen)
        if screen:
            self.title.setText("2 / 2    画屏幕参考线")
            self.hint.setText("把棋子放在屏幕上，从底座边缘拖到正对面。松开后可用滚轮微调，让黄圈贴合底座。")
            self.next.setText("应用校准")
            self.next.setEnabled(not c.diameter.isNull())
        else:
            self.title.setText("1 / 2    画素材参考线")
            self.hint.setText("从原图格线交点拖到相邻交点，量完整一格。可滚轮缩放、中键平移或重画。")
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
        anchor = dialog.canvas.material.p1()
        asset.grid.origin_x = anchor.x() % result.image_px
        asset.grid.origin_y = anchor.y() % result.image_px
    dialog.deleteLater()
    return result
