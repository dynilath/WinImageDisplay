"""图片画布控件：负责显示、缩放、旋转、拖动。"""

from typing import Optional

from PyQt5.QtCore import Qt, QPoint, QPointF, QRectF, pyqtSignal
from PyQt5.QtGui import (
    QPainter,
    QPixmap,
    QPen,
    QColor,
    QFont,
    QTransform,
    QPainterPath,
)
from PyQt5.QtWidgets import QWidget


class ImageCanvas(QWidget):
    """独立单图视图。左键拖动平移，滚轮缩放。"""

    view_changed = pyqtSignal()
    file_dropped = pyqtSignal(str)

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

        # 拖动状态
        self._panning: bool = False
        self._pan_start = QPoint()
        self._pan_offset_start = QPointF()

    # ============================================================
    # 属性
    # ============================================================
    @property
    def scale(self) -> float:
        return self._scale

    @scale.setter
    def scale(self, value: float):
        if not self._lock_zoom:
            self._scale = value if value > 0 else 1.0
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
        self.update()
        self.view_changed.emit()
        return True

    def load_pixmap(self, pixmap: QPixmap):
        self._pixmap = QPixmap(pixmap)
        self._pixmap.setDevicePixelRatio(1)
        self._fit_to_window()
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

    @property
    def pixmap(self):
        return self._pixmap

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
        center = QPointF(self._pixmap.width() / 2, self._pixmap.height() / 2)
        self._offset += self._offset - self._image_to_screen(center)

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

        else:
            painter.setPen(QColor(150, 150, 150))
            font = QFont()
            font.setPointSize(14)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignCenter, "请打开一张图片")

        self._draw_info(painter)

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
        if not self._lock_pan:
            self._panning = True
            self._pan_start = event.pos()
            self._pan_offset_start = QPointF(self._offset)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._panning and not self._lock_pan:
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
        if self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)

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
            if ext.endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".pdf")):
                self.file_dropped.emit(path)
