"""演示如何用原图一格对齐一枚棋子，不读取或修改当前素材。"""

from PyQt5.QtCore import QAbstractAnimation, QSignalBlocker, Qt, QVariantAnimation
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout

from .calibration_demo import DURATION, STEP_TWO, Demonstration


class CalibrationGuide(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("棋子尺寸校准  ·  如何操作？")
        self.resize(792, 542)
        self.setStyleSheet("""
            QDialog { background: #f3f6f9; }
            QLabel, QPushButton { color: #183448; }
            QPushButton { padding: 6px 14px; background: white; border: 1px solid #c5d5e1; border-radius: 5px; }
            QPushButton:hover { background: #e1eff9; }
            QPushButton:checked, QPushButton#close { background: #11679e; color: white; border-color: #11679e; }
            QSlider::groove:horizontal { height: 4px; background: #c9d6e0; border-radius: 2px; }
            QSlider::sub-page:horizontal { background: #11679e; border-radius: 2px; }
            QSlider::handle:horizontal { background: #11679e; width: 14px; margin: -5px 0; border-radius: 7px; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)
        header = QHBoxLayout()
        root.addLayout(header)
        self.steps = []
        for title, time in (("1   画素材参考线", 0), ("2   画屏幕参考线", STEP_TWO)):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _, ms=time: self.play_from(ms))
            header.addWidget(button)
            self.steps.append(button)
        header.addStretch()
        self.example = QLabel("示例地图 · 一格一枚棋子")
        header.addWidget(self.example)
        self.demo = Demonstration()
        root.addWidget(self.demo, 1)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setMinimumHeight(42)
        self.caption.setStyleSheet("font-size: 15px; font-weight: bold")
        root.addWidget(self.caption)
        footer = QHBoxLayout()
        footer.setSpacing(12)
        root.addLayout(footer)
        self.play = QPushButton("暂停")
        self.play.setAutoDefault(False)
        self.play.clicked.connect(self.toggle)
        footer.addWidget(self.play)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("演示进度")
        self.slider.setRange(0, DURATION)
        self.slider.setSingleStep(250)
        self.slider.setPageStep(1000)
        self.slider.valueChanged.connect(self.seek)
        footer.addWidget(self.slider, 1)
        close = QPushButton("关闭")
        close.setObjectName("close")
        close.clicked.connect(self.accept)
        footer.addWidget(close)

        self.animation = QVariantAnimation(self)
        self.animation.setDuration(DURATION)
        self.animation.setStartValue(0)
        self.animation.setEndValue(DURATION)
        self.animation.valueChanged.connect(self._frame)
        self.animation.stateChanged.connect(self._state)
        self.finished.connect(self.animation.stop)
        self._frame(0)

    def play_from(self, pos):
        self.animation.start()
        self.animation.setCurrentTime(pos)
        self._frame(pos)

    def toggle(self):
        if self.animation.state() == QAbstractAnimation.Stopped:
            self.play_from(0)
        else:
            self.animation.setPaused(self.animation.state() == QAbstractAnimation.Running)

    def seek(self, pos):
        if self.animation.state() == QAbstractAnimation.Stopped:
            self.animation.start()
        self.animation.pause()
        self.animation.setCurrentTime(pos)

    def _state(self, state):
        self.play.setText({QAbstractAnimation.Running: "暂停", QAbstractAnimation.Paused: "继续",
                           QAbstractAnimation.Stopped: "重播"}[state])

    def _frame(self, pos):
        self.demo.position = pos
        self.demo.update()
        with QSignalBlocker(self.slider):
            self.slider.setValue(pos)
        self.steps[0].setChecked(pos < STEP_TWO)
        self.steps[1].setChecked(pos >= STEP_TWO)
        if pos < STEP_TWO:
            cue = ("按住左键，从一个格线交点拖到相邻交点，途中不用走直线。" if pos < 3600
                   else "量完一整格，松开左键，点「下一步」。")
        elif pos < STEP_TWO + 6250:
            cue = "把显示器平放在桌上，将一枚棋子放到屏幕上。"
        elif pos < STEP_TWO + 10100:
            cue = "从底座边缘拖到正对面。只要两端连线经过圆心，斜着量也可以。"
        elif pos < STEP_TWO + 12700:
            cue = "松开左键。黄圈稍大时，向下滚动滚轮，微调到贴合底座。"
        else:
            cue = "黄圈贴合底座，一个网格正好放下一枚棋子。点「应用校准」。"
        if self.caption.text() != cue:
            self.caption.setText(cue)


def show_guide(parent, screen=False):
    guide = CalibrationGuide(parent)
    guide.setAttribute(Qt.WA_DeleteOnClose)
    guide.open()
    guide.play_from(STEP_TWO if screen else 0)
