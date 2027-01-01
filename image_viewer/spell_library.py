"""可重复拖放的法术模板以及单个场景图层的设置。"""

import json
from dataclasses import asdict

from PyQt5.QtCore import QMimeData, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QAbstractItemView, QFormLayout, QHBoxLayout, QLabel, QListView, QListWidget,
    QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .spell_effects import LENGTH, SPELL_MIME, spell_icon, spell_name
from .spell_grid import steps
from .workspace import SPELLS, Spell


class TemplateList(QListWidget):
    def __init__(self, library):
        super().__init__()
        self.library = library
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setGridSize(QSize(75, 73))
        self.setIconSize(QSize(52, 40))
        self.setStyleSheet("QListWidget::item { padding: 3px; }")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)
        for key, (name, _, feet) in SPELLS.items():
            item = QListWidgetItem(QIcon(spell_icon(key)), name)
            item.setData(Qt.UserRole, key)
            item.setToolTip(spell_name(Spell(key, feet)) + "\n拖到地图上放置，可多次使用。")
            self.addItem(item)

    def mimeData(self, items):
        data = QMimeData()
        if items:
            spell, angle = self.library.settings()
            data.setData(SPELL_MIME, json.dumps([asdict(spell), angle]).encode())
        return data


class DirectionBox(QSpinBox):
    def stepBy(self, count):
        self.setValue((self.value() + count * self.singleStep()) % 360)


class SpellLibrary(QWidget):
    place = pyqtSignal(object, int)
    apply = pyqtSignal(object, int)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.items = TemplateList(self)
        layout.addWidget(self.items, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        form = QFormLayout()
        layout.addLayout(form)
        self.size_label = QLabel()
        self.feet = QSpinBox()
        self.feet.setRange(1, 1000)
        self.feet.setSingleStep(5)
        self.feet.setSuffix(" 尺")
        form.addRow(self.size_label, self.feet)
        sizes = QHBoxLayout()
        sizes.setSpacing(3)
        for value in (5, 10, 15, 20, 30, 60):
            button = QPushButton(str(value))
            button.setMinimumWidth(0)
            button.clicked.connect(lambda _, n=value: self.feet.setValue(n))
            sizes.addWidget(button)
        form.addRow(sizes)
        self.angle = DirectionBox()
        self.angle.setRange(0, 359)
        self.angle.setWrapping(True)
        self.angle.setSuffix("°")
        self.angle.setToolTip("0° 向右，90° 向下。锥形每次转 45°，直线每次切换一种走格方式。")
        form.addRow("顺时针", self.angle)
        self.opacity = QSpinBox()
        self.opacity.setRange(1, 100)
        self.opacity.setSuffix(" %")
        self.opacity.setValue(70)
        form.addRow("不透明度", self.opacity)
        self.add = QPushButton("放到场景中心")
        self.add.setObjectName("import")
        self.add.clicked.connect(lambda: self.place.emit(*self.settings()))
        self.update_layer = QPushButton("应用到选中的法术图层")
        self.update_layer.clicked.connect(lambda: self.apply.emit(*self.settings()))
        self.update_layer.setEnabled(False)
        self._selection = None
        layout.addWidget(self.add)
        layout.addWidget(self.update_layer)
        self.items.currentItemChanged.connect(self._choose)
        self.feet.valueChanged.connect(self._explain)
        self.angle.editingFinished.connect(self._align_angle)
        self.items.setCurrentRow(0)

    def _choose(self, item):
        if item is None:
            return
        _, shape, default = SPELLS[item.data(Qt.UserRole)]
        self.feet.setValue(default)
        self.size_label.setText(LENGTH[shape])
        self.angle.setSingleStep({"cone": 45, "line": 15}.get(shape, 1))
        self.angle.setEnabled(shape in ("cone", "line"))
        self._align_angle()
        self._explain()

    def _align_angle(self):
        step = self.angle.singleStep()
        self.angle.setValue(((self.angle.value() + step//2) // step * step) % 360)

    def _explain(self):
        key = self.items.currentItem().data(Qt.UserRole)
        shape = SPELLS[key][1]
        n = steps(self.feet.value())
        anchor = "施法格" if shape in ("cone", "line") else "中心"
        self.hint.setText(f"红点为{anchor}，金边内整格命中。\n每格 5 尺，{LENGTH[shape]}按 {n} 格判定。")

    def settings(self):
        self._align_angle()
        key = self.items.currentItem().data(Qt.UserRole)
        return Spell(key, self.feet.value(), self.opacity.value()), self.angle.value()

    def select_layer(self, layer):
        self.update_layer.setEnabled(bool(layer and layer.spell))
        signature = (id(layer), layer.spell, layer.rotation) if layer and layer.spell else None
        if signature == self._selection:
            return
        self._selection = signature
        if layer and layer.spell:
            self.items.setCurrentRow(list(SPELLS).index(layer.spell.kind))
            self.feet.setValue(layer.spell.feet)
            self.opacity.setValue(layer.spell.opacity)
            self.angle.setValue(layer.rotation)
