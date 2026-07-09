"""独立图片窗口：可多开，支持全屏，全屏时控制变为自动隐藏抽屉。"""

import os
from typing import Optional

from PyQt5.QtCore import Qt, QPoint, QPointF, QSize, QTimer, pyqtSignal, QPropertyAnimation, QRect, QEasingCurve
from PyQt5.QtGui import QIcon, QFont, QCursor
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

        # 半透明背景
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

    window_closed = pyqtSignal(object)  # 发出自身引用

    def __init__(self, window_id: int, settings_manager=None, parent=None):
        super().__init__(parent)
        self.window_id = window_id
        self.settings_manager = settings_manager
        self.setWindowTitle(f"图片窗口 #{window_id}")
        self.resize(900, 650)
        self.setMinimumSize(300, 200)

        # 校准状态
        self._image_mm_per_px: float = 0.0
        self._screen_dpi: float = 0.0
        self._calibrated: bool = False
        self._wizard: Optional[CalibrationWizard] = None

        # 全屏状态
        self._is_fullscreen: bool = False
        self._pre_fullscreen_geometry = None

        # 开启鼠标追踪，使 mouseMoveEvent 在无按键时也能触发
        self.setMouseTracking(True)

        self._build_ui()
        self._connect_signals()

    def eventFilter(self, obj, event):
        """事件过滤器：全屏时监控画布上的鼠标移动。"""
        if self._is_fullscreen and event.type() == event.MouseMove:
            if obj == self.canvas:
                pos = event.pos()
                # 加上画布在窗口中的偏移（全屏时画布是中央控件，y=0 就是顶部）
                if pos.y() < 50 or (self.canvas.mapTo(self, pos).y()) < 50:
                    self.drawer.show_drawer()
        return super().eventFilter(obj, event)

    def _build_ui(self):
        # 中央画布
        self.canvas = ImageCanvas()
        self.setCentralWidget(self.canvas)

        # 顶部工具栏（正常模式）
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
        self.action_rotate_left.triggered.connect(self._on_rotate_left)
        self.toolbar.addAction(self.action_rotate_left)

        self.action_rotate_right = QAction("↻ 右转", self)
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

        self.action_reset = QAction("🔄 重置", self)
        self.action_reset.triggered.connect(self._on_reset_view)
        self.toolbar.addAction(self.action_reset)

        self.action_real_1to1 = QAction("📏 1:1", self)
        self.action_real_1to1.triggered.connect(self._on_real_1to1)
        self.toolbar.addAction(self.action_real_1to1)

        self.action_calibrate = QAction("🎯 校准", self)
        self.action_calibrate.setShortcut("Ctrl+K")
        self.action_calibrate.triggered.connect(self._on_open_calibrator)
        self.toolbar.addAction(self.action_calibrate)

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

        btn_rot_l = ToolButton() if FLUENT_AVAILABLE else PushButton("↺")
        if FLUENT_AVAILABLE:
            btn_rot_l.setIcon(FIF.SYNC)
        btn_rot_l.setToolTip("左转90°")
        btn_rot_l.clicked.connect(self._on_rotate_left)
        drawer_layout.addWidget(btn_rot_l)

        btn_rot_r = ToolButton() if FLUENT_AVAILABLE else PushButton("↻")
        if FLUENT_AVAILABLE:
            btn_rot_r.setIcon(FIF.SYNC)
        btn_rot_r.setToolTip("右转90°")
        btn_rot_r.clicked.connect(self._on_rotate_right)
        drawer_layout.addWidget(btn_rot_r)

        # 锁定切换按钮
        self.tb_lock_zoom = ToggleButton("缩放锁") if FLUENT_AVAILABLE else ToggleButton("缩放锁")
        self.tb_lock_zoom.clicked.connect(self._on_lock_zoom)
        drawer_layout.addWidget(self.tb_lock_zoom)

        self.tb_lock_pan = ToggleButton("拖动锁") if FLUENT_AVAILABLE else ToggleButton("拖动锁")
        self.tb_lock_pan.clicked.connect(self._on_lock_pan)
        drawer_layout.addWidget(self.tb_lock_pan)

        self.tb_lock_rot = ToggleButton("旋转锁") if FLUENT_AVAILABLE else ToggleButton("旋转锁")
        self.tb_lock_rot.clicked.connect(self._on_lock_rot)
        drawer_layout.addWidget(self.tb_lock_rot)

        btn_reset = ToolButton() if FLUENT_AVAILABLE else PushButton("重置")
        if FLUENT_AVAILABLE:
            btn_reset.setIcon(FIF.HOME)
        btn_reset.setToolTip("重置视图")
        btn_reset.clicked.connect(self._on_reset_view)
        drawer_layout.addWidget(btn_reset)

        btn_1to1 = ToolButton() if FLUENT_AVAILABLE else PushButton("1:1")
        if FLUENT_AVAILABLE:
            btn_1to1.setIcon(FIF.ZOOM)
        btn_1to1.setToolTip("现实1:1")
        btn_1to1.clicked.connect(self._on_real_1to1)
        drawer_layout.addWidget(btn_1to1)

        btn_calib = ToolButton() if FLUENT_AVAILABLE else PushButton("校准")
        if FLUENT_AVAILABLE:
            btn_calib.setIcon(FIF.CERTIFICATE)
        btn_calib.setToolTip("校准向导")
        btn_calib.clicked.connect(self._on_open_calibrator)
        drawer_layout.addWidget(btn_calib)

        drawer_layout.addStretch()

        btn_exit_fs = ToolButton() if FLUENT_AVAILABLE else PushButton("退出全屏")
        if FLUENT_AVAILABLE:
            btn_exit_fs.setIcon(FIF.CANCEL)
        btn_exit_fs.setToolTip("退出全屏 (F11)")
        btn_exit_fs.clicked.connect(self._toggle_fullscreen)
        drawer_layout.addWidget(btn_exit_fs)

    def _connect_signals(self):
        self.canvas.view_changed.connect(self._update_status)
        # 给画布安装事件过滤器以捕获鼠标移动
        self.canvas.installEventFilter(self)
        self.canvas.setMouseTracking(True)

    # ============================================================
    # 事件处理
    # ============================================================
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
            self.action_lock_zoom.setChecked(checked)
        self.canvas.lock_zoom = checked
        self.tb_lock_zoom.setChecked(checked)
        self.action_lock_zoom.setChecked(checked)
        self._update_status()

    def _on_lock_pan(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_pan
            self.action_lock_pan.setChecked(checked)
        self.canvas.lock_pan = checked
        self.tb_lock_pan.setChecked(checked)
        self.action_lock_pan.setChecked(checked)
        self._update_status()

    def _on_lock_rot(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_rotation
            self.action_lock_rot.setChecked(checked)
        self.canvas.lock_rotation = checked
        self.tb_lock_rot.setChecked(checked)
        self.action_lock_rot.setChecked(checked)
        self._update_status()

    def _on_reset_view(self):
        self.canvas.reset_view()

    def _on_real_1to1(self):
        if not self._calibrated or self._image_mm_per_px <= 0 or self._screen_dpi <= 0:
            QMessageBox.information(self, "提示", "请先完成校准向导后再使用「现实1:1」功能。")
            return
        if not self.canvas.has_image:
            return
        screen_ppmm = self._screen_dpi / 25.4
        target_scale = screen_ppmm * self._image_mm_per_px
        if target_scale > 0:
            self.canvas.scale = target_scale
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

    # ============================================================
    # 全屏
    # ============================================================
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
        """把抽屉定位在窗口顶部居中。"""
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
        """全屏时鼠标靠近顶部显示抽屉。"""
        if self._is_fullscreen:
            if event.pos().y() < 50:
                self.drawer.show_drawer()
        super().mouseMoveEvent(event)

    # ============================================================
    # 状态
    # ============================================================
    def _update_status(self):
        pass

    # ============================================================
    # 关闭
    # ============================================================
    def closeEvent(self, event):
        self.window_closed.emit(self)
        super().closeEvent(event)

    # ============================================================
    # 设置恢复
    # ============================================================
    def load_settings(self, image_path: str, scale: float, offset_x: float, offset_y: float,
                      rotation: float, lock_zoom: bool, lock_pan: bool, lock_rotation: bool,
                      image_mm_per_px: float, screen_dpi: float, calibrated: bool):
        """从设置恢复窗口状态。"""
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
            self.canvas.update()
            self.setWindowTitle(f"图片窗口 #{self.window_id} - {os.path.basename(image_path)}")

    def get_current_settings(self) -> dict:
        """获取当前窗口设置。"""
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