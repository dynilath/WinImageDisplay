"""独立图片窗口：可多开，支持全屏，全屏时控制变为自动隐藏抽屉。"""

import os
from PyQt5.QtCore import Qt, QPointF, QSize, QTimer, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QAction, QFileDialog, QHBoxLayout, QMainWindow, QMessageBox, QWidget

try:
    from qfluentwidgets import FluentIcon as FIF, ToggleButton, ToolButton, PushButton
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False
    from PyQt5.QtWidgets import QPushButton as PushButton, QPushButton as ToggleButton

from .calibration_wizard import calibrate
from .image_canvas import ImageCanvas
from .pdf_selector import PdfPageSelector
from .scene_canvas import load_pixmap
from .workspace import Asset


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

    view_saved = pyqtSignal(object, bool)

    def __init__(self, window_id: int, parent=None):
        super().__init__(parent)
        self.window_id = window_id
        self.asset_id = None
        self.setWindowTitle(f"图片窗口 #{window_id}")
        self.resize(900, 650)
        self.setMinimumSize(300, 200)

        self.asset = None
        self._asset_scale = 1.0
        self.calibration = None
        self._pdf_page = -1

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

        # --- 文件操作 ---
        self.action_open = QAction("📂 打开资源文件", self)
        self.action_open.setShortcut("Ctrl+O")
        self.action_open.triggered.connect(self._on_open_image)
        self.toolbar.addAction(self.action_open)

        self.toolbar.addSeparator()

        # --- 旋转 ---
        self.action_rotate_left = QAction("↺ 左转", self)
        self.action_rotate_left.setToolTip("向左旋转 90°")
        self.action_rotate_left.triggered.connect(self._on_rotate_left)
        self.toolbar.addAction(self.action_rotate_left)

        self.action_rotate_right = QAction("↻ 右转", self)
        self.action_rotate_right.setToolTip("向右旋转 90°")
        self.action_rotate_right.triggered.connect(self._on_rotate_right)
        self.toolbar.addAction(self.action_rotate_right)

        self.toolbar.addSeparator()

        # --- 锁定 ---
        self.action_lock_zoom = QAction("🔒 锁定缩放", self)
        self.action_lock_zoom.setCheckable(True)
        self.action_lock_zoom.triggered.connect(self._on_lock_zoom)
        self.toolbar.addAction(self.action_lock_zoom)

        self.action_lock_pan = QAction("🔒 锁定拖动", self)
        self.action_lock_pan.setCheckable(True)
        self.action_lock_pan.triggered.connect(self._on_lock_pan)
        self.toolbar.addAction(self.action_lock_pan)

        self.action_lock_rot = QAction("🔒 锁定旋转", self)
        self.action_lock_rot.setCheckable(True)
        self.action_lock_rot.triggered.connect(self._on_lock_rot)
        self.toolbar.addAction(self.action_lock_rot)

        self.toolbar.addSeparator()

        # --- 校准 ---
        self.action_real_1to1 = QAction("📏 重置到上次校准", self)
        self.action_real_1to1.setToolTip("按素材校准比例显示")
        self.action_real_1to1.triggered.connect(self._on_real_1to1)
        self.action_real_1to1.setEnabled(False)
        self.toolbar.addAction(self.action_real_1to1)

        self.action_calibrate = QAction("🎯 校准", self)
        self.action_calibrate.setShortcut("Ctrl+K")
        self.addAction(self.action_calibrate)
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

        btn_open = PushButton("打开")
        if FLUENT_AVAILABLE:
            btn_open.setIcon(FIF.FOLDER)
        btn_open.setToolTip("打开图片/PDF资源文件")
        btn_open.clicked.connect(self._on_open_image)
        drawer_layout.addWidget(btn_open)

        self.btn_rot_l = PushButton("↺")
        self.btn_rot_l.setToolTip("向左旋转 90°")
        self.btn_rot_l.clicked.connect(self._on_rotate_left)
        drawer_layout.addWidget(self.btn_rot_l)

        self.btn_rot_r = PushButton("↻")
        self.btn_rot_r.setToolTip("向右旋转 90°")
        self.btn_rot_r.clicked.connect(self._on_rotate_right)
        drawer_layout.addWidget(self.btn_rot_r)

        self.tb_lock_zoom = ToggleButton("🔒缩放") if FLUENT_AVAILABLE else ToggleButton("🔒缩放")
        self.tb_lock_zoom.setCheckable(True)
        self.tb_lock_zoom.clicked.connect(self._on_lock_zoom)
        drawer_layout.addWidget(self.tb_lock_zoom)

        self.tb_lock_pan = ToggleButton("🔒拖动") if FLUENT_AVAILABLE else ToggleButton("🔒拖动")
        self.tb_lock_pan.setCheckable(True)
        self.tb_lock_pan.clicked.connect(self._on_lock_pan)
        drawer_layout.addWidget(self.tb_lock_pan)

        self.tb_lock_rot = ToggleButton("🔒旋转") if FLUENT_AVAILABLE else ToggleButton("🔒旋转")
        self.tb_lock_rot.setCheckable(True)
        self.tb_lock_rot.clicked.connect(self._on_lock_rot)
        drawer_layout.addWidget(self.tb_lock_rot)

        self.btn_1to1 = PushButton("重置")
        self.btn_1to1.setToolTip("重置到上次校准（未校准或缩放锁定时不可用）")
        self.btn_1to1.clicked.connect(self._on_real_1to1)
        self.btn_1to1.setEnabled(False)
        drawer_layout.addWidget(self.btn_1to1)

        self.btn_calib = PushButton("校准")
        if FLUENT_AVAILABLE:
            self.btn_calib.setIcon(FIF.CERTIFICATE)
        self.btn_calib.setToolTip("校准向导")
        self.btn_calib.clicked.connect(self._on_open_calibrator)
        drawer_layout.addWidget(self.btn_calib)

        drawer_layout.addStretch()

        # 退出全屏 - 文字 ×，颜色自适应主题
        btn_exit_fs = ToolButton() if FLUENT_AVAILABLE else PushButton("×")
        btn_exit_fs.setText("×")
        btn_exit_fs.setToolTip("退出全屏 (F11)")
        btn_exit_fs.clicked.connect(self._toggle_fullscreen)
        drawer_layout.addWidget(btn_exit_fs)

    def _connect_signals(self):
        self.canvas.file_dropped.connect(self._open_file)
        self.canvas.installEventFilter(self)
        self.canvas.setMouseTracking(True)

    def _on_open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开图片或PDF", "",
            "图片与PDF (*.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp *.pdf);;图片文件 (*.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp);;PDF文件 (*.pdf);;所有文件 (*.*)",
        )
        if path:
            self._open_file(path)

    def _open_file(self, path: str):
        """PDF 与素材库共用整页及独立图片导入。"""
        if path.lower().endswith(".pdf"):
            choice = PdfPageSelector.choose(path, self)
            if not choice:
                return
            asset, pix = choice
        else:
            pix = QPixmap(path)
            if pix.isNull():
                QMessageBox.warning(self, "无法打开", path)
                return
            name = os.path.splitext(os.path.basename(path))[0]
            asset = Asset(name, path, pix.width(), pix.height())
        self._save_view()
        self.asset_id = None
        self._pdf_page = asset.page
        self.canvas.rotation = 0
        self.canvas.load_pixmap(pix)
        self.canvas.set_image_path(path)
        self.asset = asset
        self._asset_scale = self.asset.display_scale
        self.calibration = None
        self._on_lock_zoom(False)
        self._on_lock_pan(False)
        self._on_lock_rot(False)
        self._set_title()

    def _set_title(self):
        suffix = f" (第{self._pdf_page + 1}页)" if self._pdf_page >= 0 else ""
        name = self.asset.name if self.asset else os.path.basename(self.canvas.image_path) + suffix
        self.setWindowTitle(f"图片窗口 #{self.window_id} - {name}")

    def _on_rotate_left(self):
        self.canvas.rotate_left()

    def _on_rotate_right(self):
        self.canvas.rotate_right()

    def _on_lock_zoom(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_zoom
        self.canvas.lock_zoom = checked
        self.action_calibrate.setEnabled(not checked)
        self.btn_calib.setEnabled(not checked)
        self.tb_lock_zoom.setChecked(checked)
        self.action_lock_zoom.setChecked(checked)
        if checked:
            self.action_lock_zoom.setText("🔓 解锁缩放")
            self.tb_lock_zoom.setText("🔓缩放")
            self.action_real_1to1.setEnabled(False)
            self.btn_1to1.setEnabled(False)
        else:
            self.action_lock_zoom.setText("🔒 锁定缩放")
            self.tb_lock_zoom.setText("🔒缩放")
            self.action_real_1to1.setEnabled(self.calibration is not None)
            self.btn_1to1.setEnabled(self.calibration is not None)

    def _on_lock_pan(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_pan
        self.canvas.lock_pan = checked
        self.tb_lock_pan.setChecked(checked)
        self.action_lock_pan.setChecked(checked)
        if checked:
            self.action_lock_pan.setText("🔓 解锁拖动")
            self.tb_lock_pan.setText("🔓拖动")
        else:
            self.action_lock_pan.setText("🔒 锁定拖动")
            self.tb_lock_pan.setText("🔒拖动")

    def _on_lock_rot(self, checked=None):
        if checked is None:
            checked = not self.canvas.lock_rotation
        self.canvas.lock_rotation = checked
        self.tb_lock_rot.setChecked(checked)
        self.action_lock_rot.setChecked(checked)
        if checked:
            self.action_lock_rot.setText("🔓 解锁旋转")
            self.tb_lock_rot.setText("🔓旋转")
            self.action_rotate_left.setEnabled(False)
            self.action_rotate_right.setEnabled(False)
            self.btn_rot_l.setEnabled(False)
            self.btn_rot_r.setEnabled(False)
        else:
            self.action_lock_rot.setText("🔒 锁定旋转")
            self.tb_lock_rot.setText("🔒旋转")
            self.action_rotate_left.setEnabled(True)
            self.action_rotate_right.setEnabled(True)
            self.btn_rot_l.setEnabled(True)
            self.btn_rot_r.setEnabled(True)

    def _on_real_1to1(self):
        if not self.calibration or not self.canvas.has_image or self.canvas.lock_zoom:
            return
        target = self.asset.display_scale
        center = QPointF(self.canvas.width() / 2, self.canvas.height() / 2)
        self.canvas.offset = center + (self.canvas.offset - center) * (target / self.canvas.scale)
        self.canvas.scale = target

    def _on_open_calibrator(self):
        if not self.canvas.has_image:
            QMessageBox.information(self, "提示", "请先打开一张图片再进行校准。")
            return
        result = calibrate(self.canvas.pixmap, self.asset, self)
        if result is not None:
            self.asset.apply_calibration(result)
            self.calibration = result
            self._on_lock_zoom(self.canvas.lock_zoom)
            self._on_real_1to1()
            self._save_view(calibrated=True)

    def sync_asset(self, asset):
        changed = self.calibration != asset.calibration or self._asset_scale != asset.display_scale
        self._asset_scale = asset.display_scale
        self.asset = asset
        self.calibration = asset.calibration
        self._on_lock_zoom(self.canvas.lock_zoom)
        if changed:
            self._on_real_1to1()

    def _toggle_fullscreen(self):
        if not self._is_fullscreen:
            self._pre_fullscreen_geometry = self.geometry()
            self.showFullScreen()
            self._is_fullscreen = True
            self.toolbar.hide()
            self._position_drawer()
            self.drawer.show_drawer()
            self.action_fullscreen.setText("⛶ 退出全屏")
        else:
            self.showNormal()
            if self._pre_fullscreen_geometry:
                self.setGeometry(self._pre_fullscreen_geometry)
            self._is_fullscreen = False
            self.toolbar.show()
            self.drawer.hide()
            self.action_fullscreen.setText("⛶ 全屏")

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

    def closeEvent(self, event):
        self._save_view()
        self.window_closed.emit(self)
        super().closeEvent(event)

    def _save_view(self, calibrated=False):
        if self.canvas.has_image:
            self.view_saved.emit(self, calibrated)

    def load_asset(self, asset):
        pix = load_pixmap(*asset.media)
        if pix is None or pix.isNull():
            QMessageBox.warning(self, "无法打开", asset.path)
            return False
        self.asset_id = asset.id
        self._pdf_page = asset.page
        self.canvas.load_pixmap(pix)
        self.canvas.set_image_path(asset.path)
        view = asset.view
        self.asset = asset
        self._asset_scale = asset.display_scale
        self.calibration = asset.calibration
        if view:
            self.canvas.rotation = view.rotation
            self.canvas.scale = view.scale
            self.canvas.offset = QPointF(view.offset_x, view.offset_y)
        else:
            self._on_real_1to1()
        self._on_lock_zoom(view.lock_zoom if view else False)
        self._on_lock_pan(view.lock_pan if view else False)
        self._on_lock_rot(view.lock_rotation if view else False)
        self._set_title()
        return True

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self._is_fullscreen:
            self._toggle_fullscreen()
        else:
            super().keyPressEvent(event)
