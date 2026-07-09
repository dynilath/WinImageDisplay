"""校准向导：引导用户画两条线，第二步缩放到等长完成校准。

步骤：
0. 说明页
1. 画第一条线（图片中已知现实长度的图形）+ 输入现实长度
2. 画第二条线（用现实尺子量屏幕）+ 缩放使两条线等长
3. 完成页：显示校准结果
"""

import math
from typing import Optional

from PyQt5.QtCore import Qt, QPointF, pyqtSignal
from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QDoubleSpinBox,
    QMessageBox,
    QSlider,
)

try:
    from qfluentwidgets import (
        PrimaryPushButton,
        PushButton,
        SubtitleLabel,
        BodyLabel,
        CaptionLabel,
        TitleLabel,
        FluentIcon as FIF,
        InfoBar,
        InfoBarPosition,
        Slider,
    )
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False
    PrimaryPushButton = PushButton = QPushButton
    SubtitleLabel = BodyLabel = CaptionLabel = TitleLabel = QLabel

    class FIF:
        pass

    class InfoBar:
        @staticmethod
        def warning(**kwargs):
            pass

    class InfoBarPosition:
        TOP = 0

    Slider = QSlider

from .image_canvas import ImageCanvas, CalibrationLine


class WizardPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout_main = QVBoxLayout(self)
        self.layout_main.setContentsMargins(32, 24, 32, 24)
        self.layout_main.setSpacing(16)


class IntroPage(WizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        title = TitleLabel("校准向导") if FLUENT_AVAILABLE else QLabel("校准向导")
        self.layout_main.addWidget(title)
        intro = (
            "本向导帮助您建立精确的尺寸映射，使图片上的图形尺寸与现实尺寸对应。\n\n"
            "校准分两步：\n"
            "1️⃣ 在图片上画一条线，输入它代表的现实长度（例如图中某实际 100mm 的边）。\n\n"
            "2️⃣ 用现实尺子量屏幕，画一条线。然后调整缩放，使第二条线和第一条线"
            "在屏幕上等长。这表示图片1:1对应现实尺寸。\n\n"
            "请准备一把现实中的尺子（单位 mm）。"
        )
        label = BodyLabel(intro) if FLUENT_AVAILABLE else QLabel(intro)
        label.setWordWrap(True)
        self.layout_main.addWidget(label)
        self.layout_main.addStretch()


class DrawLinePage1(WizardPage):
    """第一步：画线 + 输入现实长度。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        title = SubtitleLabel("步骤 1 / 2：画线并输入现实长度") if FLUENT_AVAILABLE else QLabel("步骤 1 / 2：画线并输入现实长度")
        self.layout_main.addWidget(title)

        guide = BodyLabel(
            "请在图片上画一条线，对应图片中某个已知现实长度的图形或边。\n"
            "例如：图中某条边实际 100mm，就沿着它画一条线，然后输入 100。"
        ) if FLUENT_AVAILABLE else QLabel(
            "请在图片上画一条线，对应图片中某个已知现实长度的图形或边。\n"
            "例如：图中某条边实际 100mm，就沿着它画一条线，然后输入 100。"
        )
        guide.setWordWrap(True)
        self.layout_main.addWidget(guide)

        self.status_label = CaptionLabel("请在上方图片区域拖动画一条线") if FLUENT_AVAILABLE else QLabel("请在上方图片区域拖动画一条线")
        self.layout_main.addWidget(self.status_label)

        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = BodyLabel("现实长度：") if FLUENT_AVAILABLE else QLabel("现实长度：")
        self.length_spin = QDoubleSpinBox()
        self.length_spin.setRange(0.001, 999999.0)
        self.length_spin.setDecimals(3)
        self.length_spin.setSuffix(" mm")
        self.length_spin.setValue(100.0)
        self.length_spin.setEnabled(False)
        row.addWidget(lbl)
        row.addWidget(self.length_spin, 1)
        row.addStretch()
        self.layout_main.addLayout(row)

        self.px_label = CaptionLabel("画的线长度：—") if FLUENT_AVAILABLE else QLabel("画的线长度：—")
        self.layout_main.addWidget(self.px_label)
        self.layout_main.addStretch()

    def set_line(self, line: CalibrationLine, scale: float):
        self.length_spin.setEnabled(True)
        self.px_label.setText(f"图片像素：{line.length_px():.2f}px  屏幕像素：{line.length_screen_px(scale):.2f}px")
        self.status_label.setText("✅ 已画线，请输入现实长度后点击「下一步」。")

    def get_real_length_mm(self) -> float:
        return self.length_spin.value()

    def reset(self):
        self.length_spin.setEnabled(False)
        self.length_spin.setValue(100.0)
        self.px_label.setText("画的线长度：—")
        self.status_label.setText("请在上方图片区域拖动画一条线")


class DrawLinePage2(WizardPage):
    """第二步：画第二条线 + 缩放到等长。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        title = SubtitleLabel("步骤 2 / 2：画屏幕线并缩放到等长") if FLUENT_AVAILABLE else QLabel("步骤 2 / 2：画屏幕线并缩放到等长")
        self.layout_main.addWidget(title)

        guide = BodyLabel(
            "请拿一把现实尺子贴在屏幕上，画一条线。然后用下方滑块或滚轮调整缩放，"
            "使第二条线（黄色）的屏幕长度等于第一条线（青色）的屏幕长度。\n"
            "当两条线等长时，表示图片1:1对应现实尺寸。"
        ) if FLUENT_AVAILABLE else QLabel(
            "请拿一把现实尺子贴在屏幕上，画一条线。然后用下方滑块或滚轮调整缩放，"
            "使第二条线（黄色）的屏幕长度等于第一条线（青色）的屏幕长度。\n"
            "当两条线等长时，表示图片1:1对应现实尺寸。"
        )
        guide.setWordWrap(True)
        self.layout_main.addWidget(guide)

        self.status_label = CaptionLabel("请在上方画第二条线") if FLUENT_AVAILABLE else QLabel("请在上方画第二条线")
        self.layout_main.addWidget(self.status_label)

        self.compare_label = BodyLabel("") if FLUENT_AVAILABLE else QLabel("")
        self.compare_label.setWordWrap(True)
        self.layout_main.addWidget(self.compare_label)

        # 缩放滑块
        slider_row = QHBoxLayout()
        slider_lbl = BodyLabel("缩放调整：") if FLUENT_AVAILABLE else QLabel("缩放调整：")
        self.zoom_slider = Slider(Qt.Horizontal) if FLUENT_AVAILABLE else QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(1, 5000)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setEnabled(False)
        self.zoom_slider.valueChanged.connect(self._on_slider_changed)
        slider_row.addWidget(slider_lbl)
        slider_row.addWidget(self.zoom_slider, 1)
        self.layout_main.addLayout(slider_row)

        self.layout_main.addStretch()

    def _on_slider_changed(self, value: int):
        if hasattr(self, "_canvas") and self._canvas:
            new_scale = value / 100.0
            self._canvas.scale = new_scale
            self._update_compare()

    def set_canvas(self, canvas: ImageCanvas):
        self._canvas = canvas
        self.zoom_slider.setValue(int(canvas.scale * 100))
        self.zoom_slider.setEnabled(True)

    def set_line2(self, line: CalibrationLine):
        self._line2 = line
        self.status_label.setText("✅ 已画第二条线，请用滑块调整缩放到等长。")
        self.zoom_slider.setEnabled(True)
        self._update_compare()

    def _update_compare(self):
        if not hasattr(self, "_line2") or not hasattr(self, "_line1") or not self._canvas:
            return
        len1 = self._line1.length_screen_px(self._canvas.scale)
        len2 = self._line2.length_screen_px(self._canvas.scale)
        diff = abs(len1 - len2)
        pct = (diff / max(len1, 1)) * 100
        if diff < 1.0:
            text = f"✅ 线1: {len1:.1f}px  线2: {len2:.1f}px  差异: {diff:.1f}px (已等长!)"
        else:
            text = f"线1: {len1:.1f}px  线2: {len2:.1f}px  差异: {diff:.1f}px ({pct:.1f}%)"
        self.compare_label.setText(text)

    def set_line1(self, line1: CalibrationLine):
        self._line1 = line1

    def is_equal(self) -> bool:
        if not hasattr(self, "_line2") or not hasattr(self, "_line1") or not self._canvas:
            return False
        len1 = self._line1.length_screen_px(self._canvas.scale)
        len2 = self._line2.length_screen_px(self._canvas.scale)
        return abs(len1 - len2) < 2.0

    def reset(self):
        self._line2 = None
        self.status_label.setText("请在上方画第二条线")
        self.compare_label.setText("")
        self.zoom_slider.setEnabled(False)


class ResultPage(WizardPage):
    def __init__(self, parent=None):
        super().__init__(parent)
        title = TitleLabel("校准完成") if FLUENT_AVAILABLE else QLabel("校准完成")
        self.layout_main.addWidget(title)
        self.result_label = BodyLabel("") if FLUENT_AVAILABLE else QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.RichText)
        self.layout_main.addWidget(self.result_label)
        self.layout_main.addStretch()

    def set_result(self, mm_per_px: float, screen_dpi: float):
        text = (
            "<h3>✅ 校准成功</h3>"
            f"<p><b>图片比例：</b> 1 图片像素 = {mm_per_px:.6f} mm</p>"
            f"<p><b>屏幕 DPI：</b> {screen_dpi:.2f} px/英寸</p>"
            "<hr><p>现在图片按当前缩放显示时，尺寸与现实1:1对应。</p>"
        )
        self.result_label.setText(text)


class CalibrationWizard(QWidget):
    """校准向导。"""

    calibration_done = pyqtSignal(float, float)

    STEP_INTRO = 0
    STEP_LINE1 = 1
    STEP_LINE2 = 2
    STEP_RESULT = 3

    def __init__(self, image_path: str = "", scale: float = 1.0,
                 offset_x: float = 0.0, offset_y: float = 0.0,
                 rotation: float = 0.0, parent=None):
        super().__init__(parent)
        self.setWindowTitle("校准向导")
        self.setWindowModality(Qt.ApplicationModal)
        self.resize(900, 680)

        self._line1: Optional[CalibrationLine] = None
        self._line1_real_mm: float = 0.0
        self._line2: Optional[CalibrationLine] = None
        self._image_mm_per_px: float = 0.0
        self._screen_dpi: float = 0.0

        # 独立画布
        self.canvas = ImageCanvas()
        if image_path:
            self.canvas.load_image(image_path)
            if scale > 0:
                self.canvas.scale = scale
                self.canvas.offset = QPointF(offset_x, offset_y)
                self.canvas.rotation = rotation

        self._build_ui()
        self._connect_signals()
        self._go_to_step(self.STEP_INTRO)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        canvas_container = QWidget()
        cl = QVBoxLayout(canvas_container)
        cl.setContentsMargins(12, 12, 12, 4)
        cl.setSpacing(4)
        self.canvas.setParent(canvas_container)
        cl.addWidget(self.canvas)

        self.step_indicator = QLabel("")
        self.step_indicator.setAlignment(Qt.AlignCenter)
        self.step_indicator.setStyleSheet("QLabel { background: #f0f0f0; color: #333; padding: 6px; border-radius: 4px; }")
        cl.addWidget(self.step_indicator)
        layout.addWidget(canvas_container, 1)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)

        self.stacked = QStackedWidget()
        self.page_intro = IntroPage()
        self.page_line1 = DrawLinePage1()
        self.page_line2 = DrawLinePage2()
        self.page_result = ResultPage()
        self.stacked.addWidget(self.page_intro)
        self.stacked.addWidget(self.page_line1)
        self.stacked.addWidget(self.page_line2)
        self.stacked.addWidget(self.page_result)
        bl.addWidget(self.stacked)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(32, 12, 32, 20)
        btn_row.setSpacing(10)

        self.btn_prev = PushButton("上一步") if FLUENT_AVAILABLE else QPushButton("上一步")
        self.btn_prev.clicked.connect(self._prev_step)
        self.btn_redraw = PushButton("重新画线") if FLUENT_AVAILABLE else QPushButton("重新画线")
        self.btn_redraw.clicked.connect(self._redraw)
        self.btn_cancel = PushButton("取消") if FLUENT_AVAILABLE else QPushButton("取消")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_next = PrimaryPushButton("下一步") if FLUENT_AVAILABLE else QPushButton("下一步")
        self.btn_next.clicked.connect(self._next_step)
        self.btn_finish = PrimaryPushButton("完成") if FLUENT_AVAILABLE else QPushButton("完成")
        self.btn_finish.clicked.connect(self._finish)
        self.btn_finish.hide()

        btn_row.addWidget(self.btn_prev)
        btn_row.addWidget(self.btn_redraw)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_next)
        btn_row.addWidget(self.btn_finish)
        bl.addLayout(btn_row)
        layout.addWidget(bottom)

    def _connect_signals(self):
        self.canvas.line_drawn.connect(self._on_line_drawn)
        self.canvas.view_changed.connect(self._on_view_changed)

    def _on_view_changed(self):
        if self.stacked.currentIndex() == self.STEP_LINE2:
            self.page_line2.set_canvas(self.canvas)
            self.page_line2._update_compare()
            self.page_line2.zoom_slider.setValue(int(self.canvas.scale * 100))

    def _go_to_step(self, step: int):
        self.stacked.setCurrentIndex(step)
        if step == self.STEP_INTRO:
            self.canvas.mode = ImageCanvas.MODE_VIEW
            self.canvas.hint_text = ""
            self.canvas.clear_calibration_lines()
            self._line1 = None
            self._line2 = None
            self.page_line1.reset()
            self.page_line2.reset()
            self.btn_prev.hide()
            self.btn_next.show()
            self.btn_next.setText("开始校准")
            self.btn_finish.hide()
            self.btn_redraw.hide()
            self.step_indicator.setText("校准向导 · 0 / 2")
        elif step == self.STEP_LINE1:
            self.canvas.mode = ImageCanvas.MODE_DRAW
            self.canvas.hint_text = "👆 步骤1：在图片上画一条对应已知现实长度的线"
            self.canvas.clear_calibration_lines()
            self.page_line1.reset()
            self.btn_prev.show()
            self.btn_next.show()
            self.btn_next.setText("下一步")
            self.btn_next.setEnabled(False)
            self.btn_finish.hide()
            self.btn_redraw.show()
            self.btn_redraw.setEnabled(False)
            self.step_indicator.setText("校准向导 · 1 / 2 · 画第一条线")
        elif step == self.STEP_LINE2:
            self.canvas.mode = ImageCanvas.MODE_DRAW
            self.canvas.hint_text = "👆 步骤2：用尺子量屏幕画线，然后缩放到等长"
            if self._line1:
                self.canvas.set_calibration_lines([self._line1])
            self.page_line2.reset()
            self.page_line2.set_line1(self._line1)
            self.page_line2.set_canvas(self.canvas)
            self.btn_prev.show()
            self.btn_next.show()
            self.btn_next.setText("下一步")
            self.btn_next.setEnabled(False)
            self.btn_finish.hide()
            self.btn_redraw.show()
            self.btn_redraw.setEnabled(False)
            self.step_indicator.setText("校准向导 · 2 / 2 · 画第二条线并缩放")
        elif step == self.STEP_RESULT:
            self.canvas.mode = ImageCanvas.MODE_VIEW
            self.canvas.hint_text = ""
            self._compute_result()
            self.page_result.set_result(self._image_mm_per_px, self._screen_dpi)
            self.btn_prev.show()
            self.btn_next.hide()
            self.btn_finish.show()
            self.btn_redraw.hide()
            self.step_indicator.setText("校准向导 · 完成")

    def _prev_step(self):
        idx = self.stacked.currentIndex()
        if idx > 0:
            self._go_to_step(idx - 1)

    def _next_step(self):
        idx = self.stacked.currentIndex()
        if idx == self.STEP_INTRO:
            if not self.canvas.has_image:
                if FLUENT_AVAILABLE:
                    InfoBar.warning(title="提示", content="请先打开一张图片。", parent=self, duration=3000, position=InfoBarPosition.TOP)
                else:
                    QMessageBox.warning(self, "提示", "请先打开一张图片。")
                return
            self._go_to_step(self.STEP_LINE1)
        elif idx == self.STEP_LINE1:
            self._line1_real_mm = self.page_line1.get_real_length_mm()
            self._go_to_step(self.STEP_LINE2)
        elif idx == self.STEP_LINE2:
            self._go_to_step(self.STEP_RESULT)

    def _cancel(self):
        self.canvas.mode = ImageCanvas.MODE_VIEW
        self.canvas.hint_text = ""
        self.canvas.clear_calibration_lines()
        self.close()

    def _finish(self):
        self.calibration_done.emit(self._image_mm_per_px, self._screen_dpi)
        self.close()

    def _redraw(self):
        idx = self.stacked.currentIndex()
        if idx == self.STEP_LINE1:
            self._line1 = None
            self.page_line1.reset()
            self.canvas.clear_calibration_lines()
            self.btn_next.setEnabled(False)
            self.btn_redraw.setEnabled(False)
        elif idx == self.STEP_LINE2:
            self._line2 = None
            self.page_line2.reset()
            if self._line1:
                self.canvas.set_calibration_lines([self._line1])
            self.btn_next.setEnabled(False)
            self.btn_redraw.setEnabled(False)

    def _on_line_drawn(self, line: CalibrationLine):
        idx = self.stacked.currentIndex()
        if idx == self.STEP_LINE1:
            self._line1 = line
            self.canvas.set_calibration_lines([line])
            self.page_line1.set_line(line, self.canvas.scale)
            self.btn_next.setEnabled(True)
            self.btn_redraw.setEnabled(True)
        elif idx == self.STEP_LINE2:
            self._line2 = line
            lines = [l for l in [self._line1, line] if l is not None]
            self.canvas.set_calibration_lines(lines)
            self.page_line2.set_line2(line)
            self.btn_next.setEnabled(True)
            self.btn_redraw.setEnabled(True)

    def _compute_result(self):
        """计算校准结果。

        第一步得到 mm/px（图片像素→现实长度）。
        第二步通过缩放到等长，此时屏幕上1mm对应的像素数 = screen_ppmm，
        由于线1和线2等长（屏幕像素），且线1代表 line1_real_mm mm，
        所以 screen_ppmm = line1屏幕像素 / line1_real_mm。
        """
        if self._line1 and self._line1_real_mm > 0:
            self._image_mm_per_px = self._line1_real_mm / self._line1.length_px()
        if self._line1 and self._line2 and self._line1_real_mm > 0:
            # 两条线屏幕等长
            screen_px = self._line1.length_screen_px(self.canvas.scale)
            screen_ppmm = screen_px / self._line1_real_mm
            self._screen_dpi = screen_ppmm * 25.4

    @property
    def image_mm_per_px(self) -> float:
        return self._image_mm_per_px

    @property
    def screen_dpi(self) -> float:
        return self._screen_dpi

    @property
    def is_calibrated(self) -> bool:
        return self._image_mm_per_px > 0 and self._screen_dpi > 0