"""独立图片窗口：可多开，支持全屏，全屏时控制变为自动隐藏抽屉。"""

import os
import json
from typing import Optional

from PyQt5.QtCore import Qt, QPoint, QPointF, QSize, QTimer, pyqtSignal, QPropertyAnimation, QRect, QRectF, QEasingCurve
from PyQt5.QtGui import QIcon, QFont, QCursor, QPixmap
from PyQt5.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QAction,
    QFileDialog,
    QToolBar,
    QLabel,
    QMessageBox,
    QApplication,
    QGraphicsOpacityEffect,
)

try:
    from qfluentwidgets import (
        FluentIcon as FIF,
        Theme,
        setTheme,
        ToggleButton,
        ToolButton,
        PushButton,
        PrimaryPushButton,
        InfoBar,
        InfoBarPosition,
    )
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False
    from PyQt5.QtWidgets import QPushButton as PushButton, QPushButton as PrimaryPushButton
    from PyQt5.QtWidgets import QPushButton as ToggleButton, QPushButton as ToolButton

from .image_canvas import ImageCanvas
from .calibration_wizard import CalibrationWizard


class DrawerWidget(QWidget):
    """自动隐藏的抽屉控件：鼠标靠近边缘时滑出，离开后自动隐藏。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._auto_hide = True
        self._visible = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide_drawer)

        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setStyleSheet("""
            DrawerWidget, QWidget#drawerWidget {
                background: rgba(45, 45, 45, 230);
                border-radius: 8px;
            }
        """)
        self.setObjectName("drawerWidget")
        self.setFixedHeight(48)

    def show_drawer(self):
        self._visible = True
        self.raise_()
        self.show()
        if self._auto_hide:
            self._hide_timer.start(3000)

    def hide_drawer(self):
        if self._auto_hide:
            self._visible = False
            self.hide()

    def set_auto_hide(self, enabled: bool):
        self._auto_hide = enabled
        if enabled:
            self._hide_timer.start(3000)
        else:
            self._hide_timer.stop()
            self.show_drawer()

    def enterEvent(self, event):
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._auto_hide:
            self._hide_timer.start(1000)
        super().leaveEvent(event)


class ImageWindow(QMainWindow):
    """独立图片显示窗口，可多开。"""

    window_closed = pyqtSignal(object)

    def __init__(self, window_id: int, settings_manager=None, parent=None):
        super().__init__(parent)
        self.window_id = window_id
        self.settings_manager = settings_manager
        self.setWindowTitle(f"图片窗口 #{window_id}")
        self.resize(900, 650)
        self.setMinimumSize(300, 200)

        self._image_mm_per_px: float = 0.0
        self._screen_dpi: float = 0.0
        self._calibrated: bool = False
        self._wizard: Optional[CalibrationWizard] = None

        self._is_fullscreen: bool = False
        self._pre_fullscreen_geometry = None

        self.setMouseTracking(True)

        self._build_ui()
        self._connect_signals()

    def eventFilter(self, obj, event):
        if self._is_fullscreen and event.type() == event.MouseMove:
            if obj == self.canvas:
                pos = event.pos()
                if pos.y() < 50 or (self.canvas.mapTo(self, pos).y()) < 50:
                    self.drawer.show_drawer()
        return super().eventFilter(obj, event)

    def _build_ui(self):
        self.canvas = ImageCanvas()
        self.setCentralWidget(self.canvas)

        # 顶部工具栏
        self.toolbar = self.addToolBar("工具栏")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(18, 18))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

        self.action_open = QAction("📂 打开", self)
        self.action_open.setShortcut("Ctrl+O")
        self.action_open.triggered.connect(self._on_open_image)
        self.toolbar.addAction(self.action_open)

        self.toolbar.addSeparator()

        self.action_rotate_left = QAction("↺ 左转", self)
        self.action_rotate_left.setToolTip("向左旋转 90°")
        self.action_rotate_left.triggered.connect(self._on_rotate_left)
        self.toolbar.addAction(self.action_rotate_left)

        self.action_rotate_right = QAction("↻ 右转", self)
        self.action_rotate_right.setToolTip("向右旋转 90°")
        self.action_rotate_right.triggered.connect(self._on_rotate_right)
        self.toolbar.addAction(self.action_rotate_right)

        self.toolbar.addSeparator()

        self.action_lock_zoom = QAction("🔒 缩放", self)
        self.action_lock_zoom.setCheckable(True)
        self.action_lock_zoom.triggered.connect(self._on_lock_zoom)
        self.toolbar.addAction(self.action_lock_zoom)

        self.action_lock_pan = QAction("🔒 拖动", self)
        self.action_lock_pan.setCheckable(True)
        self.action_lock_pan.triggered.connect(self._on_lock_pan)
        self.toolbar.addAction(self.action_lock_pan)

        self.action_lock_rot = QAction("🔒 旋转", self)
        self.action_lock_rot.setCheckable(True)
        self.action_lock_rot.triggered.connect(self._on_lock_rot)
        self.toolbar.addAction(self.action_lock_rot)

        self.toolbar.addSeparator()

        self.action_real_1to1 = QAction("📏 物理1:1", self)
        self.action_real_1to1.setToolTip("重置到校准结果，让屏幕显示尺寸等于现实物理尺寸")
        self.action_real_1to1.triggered.connect(self._on_real_1to1)
        self.toolbar.addAction(self.action_real_1to1)

        self.action_calibrate = QAction("🎯 校准", self)
        self.action_calibrate.setShortcut("Ctrl+K")
        self.action_calibrate.triggered.connect(self._on_open_calibrator)
        self.toolbar.addAction(self.action_calibrate)

        self.toolbar.addSeparator()

        self.action_save_config = QAction("💾 保存配置", self)
        self.action_save_config.setShortcut("Ctrl+S")
        self.action_save_config.triggered.connect(self._on_save_config)
        self.toolbar.addAction(self.action_save_config)

        self.action_open_config = QAction("📁 打开配置", self)
        self.action_open_config.triggered.connect(self._on_open_config)
        self.toolbar.addAction(self.action_open_config)

        self.toolbar.addSeparator()

        self.action_fullscreen = QAction("⛶ 全屏", self)
        self.action_fullscreen.setShortcut("F11")
        self.action_fullscreen.triggered.connect(self._toggle_fullscreen)
        self.toolbar.addAction(self.action_fullscreen)

        # 抽屉（全屏时显示）
        self.drawer = DrawerWidget(self)
        self.drawer.hide()
        drawer_layout = QHBoxLayout(self.drawer)
        drawer_layout.setContentsMargins(8, 4, 8, 4)
        drawer_layout.setSpacing(6)

        btn_open = ToolButton() if FLUENT_AVAILABLE else PushButton("打开")
        if FLUENT_AVAILABLE:
            btn_open.setIcon(FIF.FOLDER)
        btn_open.setToolTip("打开图片")
        btn_open.clicked.connect(self._on_open_image)
        drawer_layout.addWidget(btn_open)

        # 左旋 - 文字符号，颜色自适应主题
        btn_rot_l = ToolButton() if FLUENT_AVAILABLE else PushButton("↺")
        btn_rot_l.setText("↺")
        btn_rot_l.setToolTip("向左旋转 90°")
        btn_rot_l.clicked.connect(self._on_rotate_left)
        drawer_layout.addWidget(btn_rot_l)

        # 右旋 - 文字符号，颜色自适应主题
        btn_rot_r = ToolButton() if FLUENT_AVAILABLE else PushButton("↻")
        btn_rot_r.setText("↻")
        btn_rot_r.setToolTip("向右旋转 90°")
        btn_rot_r.clicked.connect(self._on_rotate_right)
        drawer_layout.addWidget(btn_rot_r)

        self.tb_lock_zoom = ToggleButton("缩放锁") if FLUENT_AVAILABLE else ToggleButton("缩放锁")
        self.tb_lock_zoom.clicked.connect(self._on_lock_zoom)
        drawer_layout.addWidget(self.tb_lock_zoom)

        self.tb_lock_pan = ToggleButton("拖动锁") if FLUENT_AVAILABLE else ToggleButton("拖动锁")
        self.tb_lock_pan.clicked.connect(self._on_lock_pan)
        drawer_layout.addWidget(self.tb_lock_pan)

        self.tb_lock_rot = ToggleButton("旋转锁") if FLUENT_AVAILABLE else ToggleButton("旋转锁")
        self.tb_lock_rot.clicked.connect(self._on_lock_rot)
        drawer_layout.addWidget(self.tb_lock_rot)

        btn_1to1 = ToolButton() if FLUENT_AVAILABLE else PushButton("1:1")
        if FLUENT_AVAILABLE:
            btn_1to1.setIcon(FIF.ZOOM)
        btn_1to1.setToolTip("物理1:1")
        btn_1to1.clicked.connect(self._on_real_1to1)
        drawer_layout.addWidget(btn_1to1)

        btn_calib = ToolButton() if FLUENT_AVAILABLE else PushButton("校准")
        if FLUENT_AVAILABLE:
            btn_calib.setIcon(FIF.CERTIFICATE)
        btn_calib.setToolTip("校准向导")
        btn_calib.clicked.connect(self._on_open_calibrator)
        drawer_layout.addWidget(btn_calib)

        drawer_layout.addStretch()

        # 退出全屏 - 文字 ×，颜色自适应主题
        btn_exit_fs = ToolButton() if FLUENT_AVAILABLE else PushButton("×")
        btn_exit_fs.setText("×")
        btn_exit_fs.setToolTip("退出全屏 (F11)")
        btn_exit_fs.clicked.connect(self._toggle_fullscreen)
        drawer_layout.addWidget(btn_exit_fs)

    def _connect_signals(self):
        self.canvas.view_changed.connect(self._update_status)
        self.canvas.installEventFilter(self)
        self.canvas.setMouseTracking(True)

    def _on_open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开图片", "",
            "图片文件 (*.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp);;所有文件 (*.*)",
        )
        if path:
            if self.canvas.load_image(path):
                self.setWindowTitle(f"图片窗口 #{self.window_id} - {os.path.basename(path)}")

    def _on_rotate_left(self):
        self.canvas.rotate_left()

    def _on_rotate_right(self):
        self.canvas.rotate_right()

    def _on_lock_zoom(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_zoom
        self.canvas.lock_zoom = checked
        self.tb_lock_zoom.setChecked(checked)
        self.action_lock_zoom.setChecked(checked)
        if checked:
            self.canvas.setCursor(Qt.ForbiddenCursor)
        else:
            self.canvas.setCursor(Qt.ArrowCursor)
        self._update_status()

    def _on_lock_pan(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_pan
        self.canvas.lock_pan = checked
        self.tb_lock_pan.setChecked(checked)
        self.action_lock_pan.setChecked(checked)
        self._update_status()

    def _on_lock_rot(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_rotation
        self.canvas.lock_rotation = checked
        self.tb_lock_rot.setChecked(checked)
        self.action_lock_rot.setChecked(checked)
        self._update_status()

    def _on_real_1to1(self):
        if not self._calibrated or self._image_mm_per_px <= 0 or self._screen_dpi <= 0:
            QMessageBox.information(self, "提示", "请先完成校准向导后再使用「物理1:1」功能。")
            return
        if not self.canvas.has_image:
            return
        screen_ppmm = self._screen_dpi / 25.4
        target_scale = screen_ppmm * self._image_mm_per_px
        if target_scale > 0:
            self.canvas.scale = target_scale
            w, h = self.canvas.width(), self.canvas.height()
            self.canvas.offset = QPointF(w / 2.0, h / 2.0)
            self.canvas.update()

    def _on_open_calibrator(self):
        if not self.canvas.has_image:
            QMessageBox.information(self, "提示", "请先打开一张图片再进行校准。")
            return
        self._wizard = CalibrationWizard(
            image_path=self.canvas.image_path,
            scale=self.canvas.scale,
            offset_x=self.canvas.offset.x(),
            offset_y=self.canvas.offset.y(),
            rotation=self.canvas.rotation,
            parent=self,
        )
        self._wizard.calibration_done.connect(self._on_calibration_done)
        self._wizard.show()

    def _on_calibration_done(self, mm_per_px: float, screen_dpi: float):
        self._image_mm_per_px = mm_per_px
        self._screen_dpi = screen_dpi
        self._calibrated = mm_per_px > 0 and screen_dpi > 0
        if self._calibrated:
            self._on_real_1to1()

    def _on_save_config(self):
        if not self.canvas.has_image:
            QMessageBox.information(self, "提示", "请先打开一张图片。")
            return
        default_name = os.path.basename(self.canvas.image_path or "配置") + ".json"
        path, _ = QFileDialog.getSaveFileName(
            self, "保存配置", default_name, "配置文件 (*.json)"
        )
        if not path:
            return
        data = self.get_current_settings()
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            if FLUENT_AVAILABLE:
                InfoBar.success(title="成功", content=f"配置已保存到 {os.path.basename(path)}",
                                parent=self, duration=2000, position=InfoBarPosition.TOP)
            else:
                QMessageBox.information(self, "成功", "配置已保存。")
        except Exception as e:
            QMessageBox.warning(self, "错误", f"保存失败：{e}")

    def _on_open_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开配置", "", "配置文件 (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.load_settings(
                image_path=data.get("image_path", ""),
                scale=data.get("scale", 1.0),
                offset_x=data.get("offset_x", 0.0),
                offset_y=data.get("offset_y", 0.0),
                rotation=data.get("rotation", 0.0),
                lock_zoom=data.get("lock_zoom", False),
                lock_pan=data.get("lock_pan", False),
                lock_rotation=data.get("lock_rotation", False),
                image_mm_per_px=data.get("image_mm_per_px", 0.0),
                screen_dpi=data.get("screen_dpi", 0.0),
                calibrated=data.get("calibrated", False),
            )
            if FLUENT_AVAILABLE:
                InfoBar.success(title="成功", content="配置已恢复",
                                parent=self, duration=2000, position=InfoBarPosition.TOP)
            else:
                QMessageBox.information(self, "成功", "配置已恢复。")
        except Exception as e:
            QMessageBox.warning(self, "错误", f"打开配置失败：{e}")

    def _toggle_fullscreen(self):
        if not self._is_fullscreen:
            self._pre_fullscreen_geometry = self.geometry()
            self.showFullScreen()
            self._is_fullscreen = True
            self.toolbar.hide()
            self._position_drawer()
            self.drawer.show_drawer()
            self.action_fullscreen.setText("退出全屏")
        else:
            self.showNormal()
            if self._pre_fullscreen_geometry:
                self.setGeometry(self._pre_fullscreen_geometry)
            self._is_fullscreen = False
            self.toolbar.show()
            self.drawer.hide()
            self.action_fullscreen.setText("全屏")

    def _position_drawer(self):
        dw = self.drawer.sizeHint().width()
        dh = self.drawer.height()
        self.drawer.setGeometry(
            (self.width() - dw) // 2,
            8,
            dw,
            dh,
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._is_fullscreen:
            self._position_drawer()

    def mouseMoveEvent(self, event):
        if self._is_fullscreen:
            if event.pos().y() < 50:
                self.drawer.show_drawer()
        super().mouseMoveEvent(event)

    def _update_status(self):
        pass

    def closeEvent(self, event):
        self.window_closed.emit(self)
        super().closeEvent(event)

    def load_settings(self, image_path: str, scale: float, offset_x: float, offset_y: float,
                      rotation: float, lock_zoom: bool, lock_pan: bool, lock_rotation: bool,
                      image_mm_per_px: float, screen_dpi: float, calibrated: bool):
        if image_path and os.path.exists(image_path):
            self.canvas.load_image(image_path)
            self.canvas.rotation = rotation
            self.canvas.scale = scale
            self.canvas.offset = QPointF(offset_x, offset_y)
            self.canvas.lock_zoom = lock_zoom
            self.canvas.lock_pan = lock_pan
            self.canvas.lock_rotation = lock_rotation
            self.action_lock_zoom.setChecked(lock_zoom)
            self.action_lock_pan.setChecked(lock_pan)
            self.action_lock_rot.setChecked(lock_rotation)
            self.tb_lock_zoom.setChecked(lock_zoom)
            self.tb_lock_pan.setChecked(lock_pan)
            self.tb_lock_rot.setChecked(lock_rotation)
            self._image_mm_per_px = image_mm_per_px
            self._screen_dpi = screen_dpi
            self._calibrated = calibrated
            if lock_zoom:
                self.canvas.setCursor(Qt.ForbiddenCursor)
            self.canvas.update()
            self.setWindowTitle(f"图片窗口 #{self.window_id} - {os.path.basename(image_path)}")

    def get_current_settings(self) -> dict:
        return {
            "image_path": self.canvas.image_path,
            "scale": self.canvas.scale,
            "offset_x": self.canvas.offset.x(),
            "offset_y": self.canvas.offset.y(),
            "rotation": self.canvas.rotation,
            "lock_zoom": self.canvas.lock_zoom,
            "lock_pan": self.canvas.lock_pan,
            "lock_rotation": self.canvas.lock_rotation,
            "image_mm_per_px": self._image_mm_per_px,
            "screen_dpi": self._screen_dpi,
            "calibrated": self._calibrated,
        }

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self._is_fullscreen:
                self._toggle_fullscreen()
            elif self.canvas.mode == ImageCanvas.MODE_DRAW:
                self.canvas.mode = ImageCanvas.MODE_VIEW
        super().keyPressEvent(event)