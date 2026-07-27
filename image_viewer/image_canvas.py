"""图片画布控件：负责显示、缩放、旋转、拖动与画线交互。"""

import math
from typing import Optional

from PyQt5.QtCore import Qt, QPoint, QPointF, QRectF, pyqtSignal
from PyQt5.QtGui import (
    QPainter,
    QPixmap,
    QPen,
    QColor,
    QBrush,
    QFont,
    QTransform,
    QPainterPath,
)
from PyQt5.QtWidgets import QWidget


class CalibrationLine:
    """一条校准用的线段：起止点均为图片坐标（未缩放的原始像素坐标）。"""

    def __init__(self, p1: QPointF = None, p2: QPointF = None):
        self.p1 = p1 if p1 is not None else QPointF()
        self.p2 = p2 if p2 is not None else QPointF()

    def length_px(self) -> float:
        dx = self.p2.x() - self.p1.x()
        dy = self.p2.y() - self.p1.y()
        return math.hypot(dx, dy)

    def length_screen_px(self, scale: float) -> float:
        """画到屏幕上的像素长度。"""
        return self.length_px() * scale


class ImageCanvas(QWidget):
    """支持缩放、旋转、拖动、画线校准的图片画布。

    交互模式：
    - MODE_VIEW  : 默认浏览模式，左键拖动平移，滚轮缩放
    - MODE_DRAW  : 画线模式，左键按下拖动画一条线，用于校准
    """

    MODE_VIEW = "view"
    MODE_DRAW = "draw"

    line_drawn = pyqtSignal(object)
    view_changed = pyqtSignal()
    # 信号: 拖入了 PDF 文件，需要父级弹窗选择页码
    pdf_dropped = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(200, 150)
        self.setAcceptDrops(True)

        # 图片与视图状态
        self._pixmap: Optional[QPixmap] = None
        self._image_path: str = ""
        self._scale: float = 1.0
        self._offset = QPointF(0, 0)
        self._rotation: float = 0.0  # 旋转角度（度）

        # 锁定状态
        self._lock_zoom: bool = False
        self._lock_pan: bool = False
        self._lock_rotation: bool = False

        # 交互模式
        self._mode = self.MODE_VIEW
        self._drawing: bool = False
        self._draw_start = QPointF()
        self._draw_current = QPointF()

        # 拖动状态
        self._panning: bool = False
        self._pan_start = QPoint()
        self._pan_offset_start = QPointF()

        # 已画的校准线（图片坐标）
        self._calibration_lines: list = []
        # 提示文字
        self._hint_text: str = ""

    # ============================================================
    # 属性
    # ============================================================
    @property
    def scale(self) -> float:
        return self._scale

    @scale.setter
    def scale(self, value: float):
        if not self._lock_zoom:
            self._scale = max(0.01, value)
            self.update()
            self.view_changed.emit()

    @property
    def offset(self) -> QPointF:
        return self._offset

    @offset.setter
    def offset(self, value: QPointF):
        self._offset = value
        self.update()
        self.view_changed.emit()

    @property
    def rotation(self) -> float:
        return self._rotation

    @rotation.setter
    def rotation(self, value: float):
        if not self._lock_rotation:
            self._rotation = value
            self.update()
            self.view_changed.emit()

    @property
    def lock_zoom(self) -> bool:
        return self._lock_zoom

    @lock_zoom.setter
    def lock_zoom(self, value: bool):
        self._lock_zoom = value

    @property
    def lock_pan(self) -> bool:
        return self._lock_pan

    @lock_pan.setter
    def lock_pan(self, value: bool):
        self._lock_pan = value

    @property
    def lock_rotation(self) -> bool:
        return self._lock_rotation

    @lock_rotation.setter
    def lock_rotation(self, value: bool):
        self._lock_rotation = value

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, value: str):
        self._mode = value
        self._drawing = False
        self.update()

    @property
    def hint_text(self) -> str:
        return self._hint_text

    @hint_text.setter
    def hint_text(self, value: str):
        self._hint_text = value
        self.update()

    # ============================================================
    # 加载与重置
    # ============================================================
    def load_image(self, path: str):
        pix = QPixmap(path)
        if pix.isNull():
            return False
        self._pixmap = pix
        self._image_path = path
        self._rotation = 0.0
        self._fit_to_window()
        self._calibration_lines.clear()
        self.update()
        self.view_changed.emit()
        return True

    def load_pixmap(self, pixmap: QPixmap):
        self._pixmap = pixmap
        self._fit_to_window()
        self._calibration_lines.clear()
        self.update()
        self.view_changed.emit()

    def set_image_path(self, path: str):
        self._image_path = path

    @property
    def image_path(self) -> str:
        return self._image_path

    @property
    def has_image(self) -> bool:
        return self._pixmap is not None and not self._pixmap.isNull()

    def _fit_to_window(self):
        if not self.has_image:
            return
        w, h = self.width(), self.height()
        # 考虑旋转后的边界
        if abs(self._rotation % 180) > 1:
            iw, ih = self._pixmap.height(), self._pixmap.width()
        else:
            iw, ih = self._pixmap.width(), self._pixmap.height()
        if w <= 0 or h <= 0:
            self._scale = 1.0
        else:
            sx = w / iw
            sy = h / ih
            self._scale = min(sx, sy) * 0.9
        # 图片中心对齐窗口中心
        self._offset = QPointF(w / 2.0, h / 2.0)

    def reset_view(self):
        self._fit_to_window()
        self.update()
        self.view_changed.emit()

    def rotate_left(self):
        if not self._lock_rotation:
            self._rotate_around_center(-90)

    def rotate_right(self):
        if not self._lock_rotation:
            self._rotate_around_center(90)

    def _rotate_around_center(self, delta_deg: float):
        """旋转图片，同时调整偏移使窗口中心对应的图片内容点不变。"""
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        # 1) 记录旋转前，窗口中心的图片坐标
        center_img = self._screen_to_image(QPoint(int(cx), int(cy)))
        # 2) 旋转
        self._rotation += delta_deg
        # 3) 计算旋转后同一图片坐标在屏幕上的位置
        center_new = self._image_to_screen(center_img)
        # 4) 补偿偏移，使该点回到窗口中心
        self._offset = QPointF(
            self._offset.x() + cx - center_new.x(),
            self._offset.y() + cy - center_new.y(),
        )
        self.update()
        self.view_changed.emit()

    # ============================================================
    # 坐标转换
    # ============================================================
    def _get_transform(self) -> QTransform:
        """获取从图片坐标到屏幕坐标的变换矩阵。"""
        t = QTransform()
        t.translate(self._offset.x(), self._offset.y())
        t.scale(self._scale, self._scale)
        t.rotate(self._rotation)
        return t

    def _get_inverse_transform(self) -> QTransform:
        return self._get_transform().inverted()[0]

    def _screen_to_image(self, pos: QPoint) -> QPointF:
        """屏幕坐标 -> 图片原始像素坐标。"""
        if not self.has_image:
            return QPointF(pos)
        inv = self._get_inverse_transform()
        if inv is None:
            return QPointF(pos)
        return inv.map(QPointF(pos))

    def _image_to_screen(self, p: QPointF) -> QPointF:
        """图片原始像素坐标 -> 屏幕坐标。"""
        return self._get_transform().map(p)

    # ============================================================
    # 画线相关
    # ============================================================
    def set_calibration_lines(self, lines: list):
        self._calibration_lines = lines
        self.update()

    def clear_calibration_lines(self):
        self._calibration_lines.clear()
        self.update()

    # ============================================================
    # 绘制
    # ============================================================
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        painter.fillRect(self.rect(), QColor(32, 32, 32))

        if self.has_image:
            painter.save()
            painter.translate(self._offset)
            painter.scale(self._scale, self._scale)
            painter.rotate(self._rotation)
            painter.drawPixmap(0, 0, self._pixmap)
            # 图片边界框（调试用）
            pw, ph = self._pixmap.width(), self._pixmap.height()
            painter.setPen(QPen(QColor(0, 255, 128, 120), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(0, 0, pw, ph)
            painter.restore()

            # 校准线
            for i, line in enumerate(self._calibration_lines):
                self._draw_calibration_line(painter, line, QColor(0, 200, 255), i + 1)

            # 正在画的线
            if self._drawing:
                painter.setPen(QPen(QColor(255, 220, 0), 2))
                painter.drawLine(self._draw_start, self._draw_current)
                painter.setBrush(QBrush(QColor(255, 220, 0)))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(self._draw_start, 4, 4)
                painter.drawEllipse(self._draw_current, 4, 4)
        else:
            painter.setPen(QColor(150, 150, 150))
            font = QFont()
            font.setPointSize(14)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignCenter, "请打开一张图片")

        if self._hint_text:
            self._draw_hint_bar(painter)
        self._draw_info(painter)

    def _draw_calibration_line(self, painter: QPainter, line: CalibrationLine, color: QColor, index: int):
        p1 = self._image_to_screen(line.p1)
        p2 = self._image_to_screen(line.p2)
        painter.setPen(QPen(color, 2))
        painter.drawLine(p1, p2)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(p1, 5, 5)
        painter.drawEllipse(p2, 5, 5)
        painter.setPen(QColor(255, 255, 255))
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        mid = QPointF((p1.x() + p2.x()) / 2, (p1.y() + p2.y()) / 2 - 12)
        painter.drawText(mid, f"线{index}")

    def _draw_hint_bar(self, painter: QPainter):
        font = QFont()
        font.setPointSize(11)
        painter.setFont(font)
        fm = painter.fontMetrics()
        text_w = fm.horizontalAdvance(self._hint_text)
        bar_h = 34
        bar_w = min(text_w + 40, self.width() - 20)
        bar_x = (self.width() - bar_w) / 2
        bar_y = 8
        path = QPainterPath()
        path.addRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 8, 8)
        painter.fillPath(path, QColor(0, 0, 0, 170))
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(QRectF(bar_x, bar_y, bar_w, bar_h), Qt.AlignCenter, self._hint_text)

    def _draw_info(self, painter: QPainter):
        if not self.has_image:
            return
        parts = [f"缩放: {self._scale * 100:.1f}%"]
        if self._rotation % 360 != 0:
            parts.append(f"旋转: {self._rotation:.0f}°")
        if self._lock_zoom:
            parts.append("缩放锁定")
        if self._lock_pan:
            parts.append("拖动锁定")
        if self._lock_rotation:
            parts.append("旋转锁定")
        text = "  |  ".join(parts)
        font = QFont()
        font.setPointSize(9)
        painter.setFont(font)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(text) + 16
        h = fm.height() + 8
        x = self.width() - w - 8
        y = self.height() - h - 8
        path = QPainterPath()
        path.addRoundedRect(QRectF(x, y, w, h), 6, 6)
        painter.fillPath(path, QColor(0, 0, 0, 140))
        painter.setPen(QColor(220, 220, 220))
        painter.drawText(QRectF(x, y, w, h), Qt.AlignCenter, text)

    # ============================================================
    # 事件
    # ============================================================
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update()

    def wheelEvent(self, event):
        if not self.has_image or self._lock_zoom:
            return
        mouse_pos = event.pos()
        delta = event.angleDelta().y() / 120.0
        factor = 1.15 ** delta
        new_scale = max(0.02, min(50.0, self._scale * factor))
        # 保持鼠标点对应图片点不变
        img_pt = self._screen_to_image(mouse_pos)
        self._scale = new_scale
        new_screen = self._image_to_screen(img_pt)
        self._offset = QPointF(
            self._offset.x() + mouse_pos.x() - new_screen.x(),
            self._offset.y() + mouse_pos.y() - new_screen.y(),
        )
        self.update()
        self.view_changed.emit()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if self._mode == self.MODE_DRAW:
            self._drawing = True
            self._draw_start = QPointF(event.pos())
            self._draw_current = QPointF(event.pos())
            self.update()
        elif not self._lock_pan:
            self._panning = True
            self._pan_start = event.pos()
            self._pan_offset_start = QPointF(self._offset)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drawing:
            self._draw_current = QPointF(event.pos())
            self.update()
        elif self._panning and not self._lock_pan:
            delta = event.pos() - self._pan_start
            self._offset = QPointF(
                self._pan_offset_start.x() + delta.x(),
                self._pan_offset_start.y() + delta.y(),
            )
            self.update()
            self.view_changed.emit()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if self._drawing:
            self._drawing = False
            if (self._draw_current - self._draw_start).manhattanLength() < 3:
                self.update()
                return
            line = CalibrationLine(
                self._screen_to_image(self._draw_start.toPoint()),
                self._screen_to_image(self._draw_current.toPoint()),
            )
            self.line_drawn.emit(line)
            self.update()
        elif self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self._drawing:
                self._drawing = False
                self.update()
        super().keyPressEvent(event)

    # ============================================================
    # 拖放
    # ============================================================
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            ext = path.lower()
            if ext.endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tiff", ".webp")):
                self.load_image(path)
            elif ext.endswith(".pdf"):
                self.pdf_dropped.emit(path)