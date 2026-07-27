"""独立图片窗口：可多开，支持全屏，全屏时控制变为自动隐藏抽屉。"""

import os
import math
from typing import Optional

from PyQt5.QtCore import Qt, QPoint, QPointF, QSize, QTimer, pyqtSignal, QRectF
from PyQt5.QtGui import QIcon, QFont, QCursor, QPixmap, QPainter, QColor, QPainterPath, QPen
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
    QDoubleSpinBox,
    QPushButton,
    QSizePolicy,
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

from .image_canvas import ImageCanvas, CalibrationLine
from .pdf_selector import PdfPageSelector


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


class CalibrationOverlay(QWidget):
    """半透明悬浮校准面板，浮在画布角落，显示当前步骤与操作。"""

    # 信号：步骤1确认 (real_mm), 步骤2完成, 取消, 重画当前步骤线
    step1_confirmed = pyqtSignal(float)
    step2_finished = pyqtSignal()
    cancelled = pyqtSignal()
    redraw_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setFixedSize(280, 200)
        self.setStyleSheet("background: transparent;")

        self._step = 0   # 0=初始, 1=步骤1, 2=步骤2
        self._line1_px: float = 0.0
        self._line1_drawn: bool = False
        self._line2_drawn: bool = False

        self._build_ui()

    def _build_ui(self):
        # 背景
        self._bg = QWidget(self)
        self._bg.setGeometry(0, 0, self.width(), self.height())
        self._bg.setStyleSheet("""
            QWidget#calibBg {
                background: rgba(30, 30, 30, 220);
                border-radius: 12px;
                border: 1px solid rgba(255,255,255,0.12);
            }
        """)
        self._bg.setObjectName("calibBg")

        layout = QVBoxLayout(self._bg)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        # 标题行
        self._title = QLabel("🎯 校准 · 步骤 1/2")
        f = QFont()
        f.setPointSize(11)
        f.setBold(True)
        self._title.setFont(f)
        self._title.setStyleSheet("color: #ffffff; background: transparent;")
        layout.addWidget(self._title)

        # 描述
        self._desc = QLabel("在图片上画一条线，标记已知现实长度。")
        self._desc.setWordWrap(True)
        self._desc.setStyleSheet("color: #cccccc; background: transparent; font-size: 10pt;")
        layout.addWidget(self._desc)

        # 信息行
        self._info = QLabel("")
        self._info.setStyleSheet("color: #88bbff; background: transparent; font-size: 9pt;")
        layout.addWidget(self._info)

        # 现实长度输入（步骤1）
        mm_row = QHBoxLayout()
        mm_row.setSpacing(6)
        mm_lbl = QLabel("现实长度：")
        mm_lbl.setStyleSheet("color: #cccccc; background: transparent;")
        self._mm_spin = QDoubleSpinBox()
        self._mm_spin.setRange(0.1, 999999.0)
        self._mm_spin.setDecimals(1)
        self._mm_spin.setSuffix(" mm")
        self._mm_spin.setValue(25.0)
        self._mm_spin.setEnabled(False)
        self._mm_spin.setStyleSheet("""
            QDoubleSpinBox {
                background: rgba(255,255,255,0.08);
                border: 1px solid rgba(255,255,255,0.2);
                border-radius: 4px;
                padding: 3px;
                color: #ffffff;
            }
            QDoubleSpinBox:disabled {
                color: #666666;
                border-color: rgba(255,255,255,0.08);
            }
        """)
        mm_row.addWidget(mm_lbl)
        mm_row.addWidget(self._mm_spin, 1)
        layout.addLayout(mm_row)

        # 按钮行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._btn_redraw = QPushButton("重画")
        self._btn_redraw.setFixedHeight(28)
        self._btn_redraw.setStyleSheet(self._btn_style())
        self._btn_redraw.clicked.connect(self._on_redraw)
        self._btn_redraw.setEnabled(False)
        btn_row.addWidget(self._btn_redraw)

        btn_row.addStretch()

        self._btn_cancel = QPushButton("取消")
        self._btn_cancel.setFixedHeight(28)
        self._btn_cancel.setStyleSheet(self._btn_style())
        self._btn_cancel.clicked.connect(lambda: self.cancelled.emit())
        btn_row.addWidget(self._btn_cancel)

        self._btn_action = QPushButton("下一步")
        self._btn_action.setFixedHeight(28)
        self._btn_action.setStyleSheet(self._btn_primary_style())
        self._btn_action.clicked.connect(self._on_action)
        self._btn_action.setEnabled(False)
        btn_row.addWidget(self._btn_action)

        layout.addLayout(btn_row)

    def _btn_style(self):
        return """
            QPushButton {
                background: rgba(255,255,255,0.10);
                color: #cccccc;
                border: 1px solid rgba(255,255,255,0.15);
                border-radius: 5px;
                padding: 2px 12px;
            }
            QPushButton:hover {
                background: rgba(255,255,255,0.18);
            }
            QPushButton:pressed {
                background: rgba(255,255,255,0.25);
            }
            QPushButton:disabled {
                color: #555555;
                background: rgba(255,255,255,0.04);
                border-color: rgba(255,255,255,0.06);
            }
        """

    def _btn_primary_style(self):
        return """
            QPushButton {
                background: #0078D4;
                color: #ffffff;
                border: none;
                border-radius: 5px;
                padding: 2px 14px;
            }
            QPushButton:hover {
                background: #1a8ae8;
            }
            QPushButton:pressed {
                background: #0060b0;
            }
            QPushButton:disabled {
                background: #3a3a3a;
                color: #555555;
            }
        """

    # ---- 公开接口 ----

    def set_step1(self):
        self._step = 1
        self._line1_drawn = False
        self._line2_drawn = False
        self._title.setText("🎯 校准 · 步骤 1/2")
        self._desc.setText("在图片上画一条线，标记已知现实长度（如地图上5格=25mm）。")
        self._info.setText("")
        self._mm_spin.setEnabled(False)
        self._btn_redraw.setEnabled(False)
        self._btn_action.setText("下一步")
        self._btn_action.setEnabled(False)

    def set_line1_drawn(self, line_px: float):
        self._line1_drawn = True
        self._line1_px = line_px
        self._mm_spin.setEnabled(True)
        self._btn_action.setEnabled(True)
        self._btn_redraw.setEnabled(True)
        self._info.setText(f"线长: {line_px:.1f} 图片像素")
        self._desc.setText("输入这条线代表的现实长度，然后点「下一步」。")

    def set_step2(self, real_mm: float, line1_screen_px: float):
        self._step = 2
        self._line2_drawn = False
        self._title.setText("🎯 校准 · 步骤 2/2")
        self._desc.setText("把尺子贴屏幕上，画一条与步骤1等长的线（与尺子上刻度对齐）。")
        self._info.setText(f"上一步: {line1_screen_px:.1f}px = {real_mm:.1f}mm")
        self._mm_spin.setEnabled(False)
        self._btn_redraw.setEnabled(False)
        self._btn_action.setText("完成")
        self._btn_action.setEnabled(False)

    def set_line2_drawn(self, line2_screen_px: float):
        self._line2_drawn = True
        self._btn_action.setEnabled(True)
        self._btn_redraw.setEnabled(True)
        self._info.setText(f"线2屏幕长度: {line2_screen_px:.1f}px  ✅ 画好，点击「完成」自动对齐。")

    def get_real_mm(self) -> float:
        return self._mm_spin.value()

    # ---- 内部事件 ----

    def _on_redraw(self):
        self.redraw_requested.emit()

    def _on_action(self):
        if self._step == 1 and self._line1_drawn:
            self.step1_confirmed.emit(self._mm_spin.value())
        elif self._step == 2 and self._line2_drawn:
            self.step2_finished.emit()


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

        # 如果从已有 ViewSettings 恢复，保留引用以便直接更新
        self._source_settings = None
        # PDF 页码（-1 表示非 PDF）
        self._pdf_page: int = -1

        # 内嵌校准状态
        self._calib_active: bool = False
        self._calib_step: int = 0
        self._calib_line1 = None
        self._calib_line2 = None
        self._calib_real_mm: float = 0.0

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
        self.action_real_1to1.setToolTip("按上次校准结果缩放到物理尺寸 1:1")
        self.action_real_1to1.triggered.connect(self._on_real_1to1)
        self.action_real_1to1.setEnabled(False)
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

        btn_calib = PushButton("校准")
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

        # 校准悬浮面板（初始隐藏）
        self.calib_overlay = CalibrationOverlay(self.canvas)
        self.calib_overlay.hide()
        self._position_overlay()

    def _position_overlay(self):
        """将校准悬浮面板放在画布右下角。"""
        ow = self.calib_overlay.width()
        oh = self.calib_overlay.height()
        cw = self.canvas.width()
        ch = self.canvas.height()
        self.calib_overlay.setGeometry(cw - ow - 16, ch - oh - 16, ow, oh)

    def _connect_signals(self):
        self.canvas.view_changed.connect(self._update_status)
        self.canvas.pdf_dropped.connect(self._open_file)
        self.canvas.installEventFilter(self)
        self.canvas.setMouseTracking(True)
        # 校准 overlay 信号
        self.canvas.line_drawn.connect(self._on_calib_line_drawn)
        self.calib_overlay.step1_confirmed.connect(self._on_calib_step1_confirmed)
        self.calib_overlay.step2_finished.connect(self._on_calib_step2_finished)
        self.calib_overlay.cancelled.connect(self._on_calib_cancel)
        self.calib_overlay.redraw_requested.connect(self._on_calib_redraw)

    def _on_open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开图片或PDF", "",
            "图片与PDF (*.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp *.pdf);;图片文件 (*.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp);;PDF文件 (*.pdf);;所有文件 (*.*)",
        )
        if path:
            self._open_file(path)

    def _open_file(self, path: str):
        """统一文件打开入口：图片直接加载，PDF 弹出页面选择器。"""
        ext = os.path.splitext(path)[1].lower()
        if ext == ".pdf":
            dlg = PdfPageSelector(path, parent=self)
            if dlg.exec_() == PdfPageSelector.Accepted and dlg.selected_pixmap is not None:
                self.canvas.load_pixmap(dlg.selected_pixmap)
                self.canvas.set_image_path(path)
                self._pdf_page = dlg.selected_page
                self.setWindowTitle(f"图片窗口 #{self.window_id} - {os.path.basename(path)} (第{dlg.selected_page+1}页)")
                self._update_status()
        else:
            if self.canvas.load_image(path):
                self._pdf_page = -1
                self.setWindowTitle(f"图片窗口 #{self.window_id} - {os.path.basename(path)}")
                self._update_status()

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
            self.action_lock_zoom.setText("🔓 解锁缩放")
            self.tb_lock_zoom.setText("🔓缩放")
            self.action_real_1to1.setEnabled(False)
            self.btn_1to1.setEnabled(False)
        else:
            self.action_lock_zoom.setText("🔒 锁定缩放")
            self.tb_lock_zoom.setText("🔒缩放")
            self.action_real_1to1.setEnabled(self._calibrated)
            self.btn_1to1.setEnabled(self._calibrated)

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
        if not self._calibrated or self._image_mm_per_px <= 0 or self._screen_dpi <= 0:
            return
        if not self.canvas.has_image:
            return
        screen_ppmm = self._screen_dpi / 25.4
        target_scale = screen_ppmm * self._image_mm_per_px
        old_scale = self.canvas.scale
        if target_scale > 0 and abs(target_scale - old_scale) > 1e-6:
            # 保持窗口中心对应的图片内容点不变
            ratio = target_scale / old_scale
            cx = self.canvas.width() / 2.0
            cy = self.canvas.height() / 2.0
            old_off = self.canvas.offset
            dx = cx - old_off.x()
            dy = cy - old_off.y()
            self.canvas.offset = QPointF(cx - ratio * dx, cy - ratio * dy)
            self.canvas.scale = target_scale
            self.canvas.update()

    # ============================================================
    # 内嵌校准流程
    # ============================================================
    def _on_open_calibrator(self):
        """启动内嵌校准：切换到画线模式，显示悬浮面板。"""
        if not self.canvas.has_image:
            QMessageBox.information(self, "提示", "请先打开一张图片再进行校准。")
            return
        self._calib_active = True
        self._calib_step = 1
        self._calib_line1 = None
        self._calib_line2 = None
        self._calib_real_mm = 0.0
        self.canvas.mode = ImageCanvas.MODE_DRAW
        self.canvas.clear_calibration_lines()
        self.calib_overlay.set_step1()
        self._position_overlay()
        self.calib_overlay.show()
        self.calib_overlay.raise_()

    def _on_calib_line_drawn(self, line: CalibrationLine):
        """画布上画完一条线，根据当前校准步骤处理。"""
        if not self._calib_active:
            return
        if self._calib_step == 1:
            self._calib_line1 = line
            self.canvas.set_calibration_lines([line])
            self.calib_overlay.set_line1_drawn(line.length_px())
        elif self._calib_step == 2:
            self._calib_line2 = line
            lines = [l for l in [self._calib_line1, line] if l is not None]
            self.canvas.set_calibration_lines(lines)
            self.calib_overlay.set_line2_drawn(line.length_screen_px(self.canvas.scale))

    def _on_calib_step1_confirmed(self, real_mm: float):
        """步骤1确认：进入步骤2。"""
        self._calib_real_mm = real_mm
        self._calib_step = 2
        self._calib_line2 = None
        if self._calib_line1:
            self.canvas.set_calibration_lines([self._calib_line1])
            line1_screen = self._calib_line1.length_screen_px(self.canvas.scale)
        else:
            line1_screen = 0.0
        self.calib_overlay.set_step2(real_mm, line1_screen)
        self._position_overlay()
        self.calib_overlay.raise_()

    def _on_calib_step2_finished(self):
        """步骤2完成：计算校准结果。"""
        self._calib_active = False
        self._calib_step = 0
        self.canvas.mode = ImageCanvas.MODE_VIEW
        self.canvas.clear_calibration_lines()
        self.calib_overlay.hide()

        # 计算结果
        if not self._calib_line1 or not self._calib_line2 or self._calib_real_mm <= 0:
            return

        # image_mm_per_px: 图片像素 → 现实 mm
        image_mm_per_px = self._calib_real_mm / self._calib_line1.length_px()
        # screen_ppmm: 线2（贴尺子画的）的屏幕像素 / 现实 mm
        screen_px = self._calib_line2.length_screen_px(self.canvas.scale)
        screen_ppmm = screen_px / self._calib_real_mm
        screen_dpi = screen_ppmm * 25.4

        self._on_calibration_done(image_mm_per_px, screen_dpi)

    def _on_calib_cancel(self):
        """取消校准。"""
        self._calib_active = False
        self._calib_step = 0
        self.canvas.mode = ImageCanvas.MODE_VIEW
        self.canvas.clear_calibration_lines()
        self.calib_overlay.hide()

    def _on_calib_redraw(self):
        """重画当前步骤的线。"""
        if self._calib_step == 1:
            self._calib_line1 = None
            self.canvas.clear_calibration_lines()
            self.calib_overlay.set_step1()
            self._position_overlay()
            self.calib_overlay.raise_()
        elif self._calib_step == 2:
            self._calib_line2 = None
            if self._calib_line1:
                self.canvas.set_calibration_lines([self._calib_line1])
            self.calib_overlay.set_step2(self._calib_real_mm,
                self._calib_line1.length_screen_px(self.canvas.scale) if self._calib_line1 else 0.0)
            self._position_overlay()
            self.calib_overlay.raise_()

    def _on_calibration_done(self, mm_per_px: float, screen_dpi: float):
        self._image_mm_per_px = mm_per_px
        self._screen_dpi = screen_dpi
        self._calibrated = mm_per_px > 0 and screen_dpi > 0
        self.action_real_1to1.setEnabled(self._calibrated and not self.canvas.lock_zoom)
        self.btn_1to1.setEnabled(self._calibrated and not self.canvas.lock_zoom)
        self._auto_save_to_manager()
        if self._calibrated:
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
        if self._calib_active:
            self._position_overlay()

    def mouseMoveEvent(self, event):
        if self._is_fullscreen:
            if event.pos().y() < 50:
                self.drawer.show_drawer()
        super().mouseMoveEvent(event)

    def _update_status(self):
        pass

    def closeEvent(self, event):
        self._auto_save_to_manager()
        self.window_closed.emit(self)
        super().closeEvent(event)

    def _auto_save_to_manager(self):
        """关闭窗口时自动保存视图状态。"""
        if not self.canvas.has_image or self.settings_manager is None:
            return
        s = self.get_current_settings()
        img_path = s["image_path"]
        from .settings_manager import ViewSettings

        # 生成名称：PDF 加上页码
        base_name = os.path.basename(img_path or "未命名")
        if self._pdf_page >= 0:
            name = f"{base_name} (第{self._pdf_page + 1}页)"
        else:
            name = base_name

        # 如果窗口来自已有 ViewSettings（双击恢复），直接更新该对象
        if self._source_settings is not None:
            vs = self._source_settings
            vs.name = name
            vs.image_path = img_path
            vs.scale = s["scale"]
            vs.offset_x = s["offset_x"]
            vs.offset_y = s["offset_y"]
            vs.rotation = s["rotation"]
            vs.lock_zoom = s["lock_zoom"]
            vs.lock_pan = s["lock_pan"]
            vs.lock_rotation = s["lock_rotation"]
            vs.image_mm_per_px = s["image_mm_per_px"]
            vs.screen_dpi = s["screen_dpi"]
            vs.calibrated = s["calibrated"]
            self.settings_manager.save()
            return

        # 新窗口：总是新建条目（同一文件的不同窗口视为不同地图）
        self.settings_manager.add_item(self.settings_manager.root, ViewSettings(
            name=name,
            image_path=img_path,
            scale=s["scale"],
            offset_x=s["offset_x"],
            offset_y=s["offset_y"],
            rotation=s["rotation"],
            lock_zoom=s["lock_zoom"],
            lock_pan=s["lock_pan"],
            lock_rotation=s["lock_rotation"],
            image_mm_per_px=s["image_mm_per_px"],
            screen_dpi=s["screen_dpi"],
            calibrated=s["calibrated"],
        ))

    def load_settings(self, image_path: str, scale: float, offset_x: float, offset_y: float,
                      rotation: float, lock_zoom: bool, lock_pan: bool, lock_rotation: bool,
                      image_mm_per_px: float, screen_dpi: float, calibrated: bool):
        if image_path and os.path.exists(image_path):
            ext = os.path.splitext(image_path)[1].lower()
            if ext == ".pdf":
                # PDF: 渲染第一页为图片
                pix = PdfPageSelector.render_page(image_path, page_index=0)
                if pix is not None:
                    self.canvas.load_pixmap(pix)
                    self.canvas.set_image_path(image_path)
            else:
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
            self.action_lock_zoom.setText("🔓 解锁缩放" if lock_zoom else "🔒 锁定缩放")
            self.action_lock_pan.setText("🔓 解锁拖动" if lock_pan else "🔒 锁定拖动")
            self.action_lock_rot.setText("🔓 解锁旋转" if lock_rotation else "🔒 锁定旋转")
            self.tb_lock_zoom.setChecked(lock_zoom)
            self.tb_lock_pan.setChecked(lock_pan)
            self.tb_lock_rot.setChecked(lock_rotation)
            self.tb_lock_zoom.setText("🔓缩放" if lock_zoom else "🔒缩放")
            self.tb_lock_pan.setText("🔓拖动" if lock_pan else "🔒拖动")
            self.tb_lock_rot.setText("🔓旋转" if lock_rotation else "🔒旋转")
            self._image_mm_per_px = image_mm_per_px
            self._screen_dpi = screen_dpi
            self._calibrated = calibrated
            self.action_real_1to1.setEnabled(calibrated and not lock_zoom)
            self.btn_1to1.setEnabled(calibrated and not lock_zoom)
            self.action_rotate_left.setEnabled(not lock_rotation)
            self.action_rotate_right.setEnabled(not lock_rotation)
            self.btn_rot_l.setEnabled(not lock_rotation)
            self.btn_rot_r.setEnabled(not lock_rotation)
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
            elif self._calib_active:
                self._on_calib_cancel()
            elif self.canvas.mode == ImageCanvas.MODE_DRAW:
                self.canvas.mode = ImageCanvas.MODE_VIEW
        super().keyPressEvent(event)