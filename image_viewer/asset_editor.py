"""素材编辑器。所有操作应用于副本，确认后才更新引用此素材的场景。"""

from copy import deepcopy
from math import hypot

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QActionGroup, QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QTabWidget, QToolBar, QVBoxLayout, QWidget,
)

from .map_view import MapView, paint_grid
from .regions import grid_clip, grid_room, wall_path
from .wall_detection import detect_walls


def number(value, low, high, suffix="", decimals=0):
    box = QDoubleSpinBox() if decimals else QSpinBox()
    if decimals:
        box.setDecimals(decimals)
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    box.setKeyboardTracking(False)
    return box


def project(point, line):
    a, b = QPointF(*line[:2]), QPointF(*line[2:])
    v = b - a
    t = QPointF.dotProduct(point - a, v) / max(1e-12, QPointF.dotProduct(v, v))
    return a + v * max(0, min(t, 1))


def distance(a, b):
    return hypot(a.x() - b.x(), a.y() - b.y())


class AssetPreview(MapView):
    def __init__(self, asset, pixmap):
        super().__init__()
        self.asset = asset
        self.pixmap = pixmap
        self.show_walls = True
        self.bounds = QRectF(0, 0, asset.width, asset.height)
        self.refresh_clip()

    def refresh_clip(self):
        self.clip = grid_clip(self.asset)
        self.update()

    def paint_map(self, painter):
        painter.drawPixmap(0, 0, self.pixmap)
        if self.tool == "room" and self.asset.grid.limited:
            painter.fillPath(self.clip, QColor(35, 200, 169, 70))
        paint_grid(painter, self.asset, self.clip)
        if self.show_walls:
            painter.setRenderHint(QPainter.Antialiasing)
            pen = QPen(QColor("#ff6058"), 2.5)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPath(wall_path(self.asset))

    def snap(self, p):
        x, y = self.asset.width, self.asset.height
        p = QPointF(min(x, max(0, p.x())), min(y, max(0, p.y())))
        candidates = [[0, 0, x, 0], [0, 0, 0, y], [x, 0, x, y], [0, y, x, y]]
        points = [project(p, line) for line in self.asset.walls + candidates]
        nearest = min(points, key=lambda a: distance(a, p))
        return nearest if distance(nearest, p) * self.scale < 9 else p


class AssetEditor(QDialog):
    def __init__(self, asset, pixmap, parent=None):
        super().__init__(parent)
        self.setWindowTitle("素材配置  ·  标尺、网格与墙壁")
        self.resize(1100, 720)
        self.asset = deepcopy(asset)
        self.preview = AssetPreview(self.asset, pixmap)
        self.preview.gesture.connect(self._gesture)
        self.history = []
        root = QVBoxLayout(self)
        tools = QToolBar()
        root.addWidget(tools)
        self.group = QActionGroup(self)
        self.actions = {}
        for key, text in [("pan", "平移"), ("ruler", "测原格"), ("origin", "定原点"),
                          ("room", "选网格区域"), ("wall", "画墙"), ("box", "矩形墙"), ("erase", "擦墙")]:
            action = tools.addAction(text)
            action.setCheckable(True)
            self.group.addAction(action)
            self.actions[key] = action
            action.triggered.connect(lambda checked, mode=key: self._tool(mode))
        tools.addSeparator()
        tools.addAction("适应窗口", self._fit)
        self.undo = tools.addAction("撤销边界", self._undo)
        self.undo.setShortcut("Ctrl+Z")
        self.undo.setEnabled(False)

        row = QHBoxLayout()
        root.addLayout(row, 1)
        row.addWidget(self.preview, 1)
        tabs = QTabWidget()
        tabs.setFixedWidth(310)
        row.addWidget(tabs)

        def page(title):
            widget = QWidget()
            layout = QFormLayout(widget)
            layout.setVerticalSpacing(12)
            layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            tabs.addTab(widget, title)
            return layout

        a, g = self.asset, self.asset.grid
        form = page("标尺")
        self.name = QLineEdit(a.name)
        form.addRow("素材名", self.name)
        form.addRow(QLabel(f"原图  {a.width} × {a.height} px"))
        self.count = number(1, 1, 500, " 格")
        form.addRow("测量跨度", self.count)
        self.pixels = number(a.cell_px, 0.01, 1000000, " px", 3)
        form.addRow("每原格", self.pixels)
        self.mm = number(a.cell_mm, 0.01, 100000, " mm", 3)
        form.addRow("桌面长度", self.mm)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        form.addRow(QLabel("用「测原格」沿网格线拖过指定格数。\n起点也会设为网格原点。\n\n按 5 尺 = 1 英寸摆棋时，\n10 尺原格对应 50.8 mm。"))

        form = page("次级网格")
        self.enabled = QCheckBox("显示次级网格")
        self.enabled.setChecked(g.enabled)
        form.addRow(self.enabled)
        self.divisions = number(g.divisions, 1, 20, " 等分")
        form.addRow("每原格", self.divisions)
        self.sub_only = QCheckBox("只补分割线，跳过原格线")
        self.sub_only.setChecked(g.only_subdivisions)
        form.addRow(self.sub_only)
        self.color = QPushButton()
        self.color.clicked.connect(self._pick_color)
        form.addRow("线条颜色", self.color)
        self.opacity = number(g.opacity, 0, 100, " %")
        form.addRow("不透明度", self.opacity)
        self.ox = number(g.origin_x, -a.width, a.width, " px", 2)
        self.oy = number(g.origin_y, -a.height, a.height, " px", 2)
        form.addRow("原点 X", self.ox)
        form.addRow("原点 Y", self.oy)
        self.limited = QCheckBox("仅显示在选中区域内")
        self.limited.setChecked(g.limited)
        form.addRow(self.limited)
        self.regions = QLabel()
        form.addRow(self.regions)
        reset = QPushButton("清空区域选择")
        reset.clicked.connect(self._clear_seeds)
        form.addRow(reset)
        form.addRow(QLabel("先画墙分区，再用「选网格区域」\n点击房间。再次点击可取消。"))

        form = page("墙壁")
        visible = QCheckBox("预览中显示墙线")
        visible.setChecked(True)
        visible.toggled.connect(self._show_walls)
        self.visible = visible
        form.addRow(visible)
        self.wall_count = QLabel()
        form.addRow(self.wall_count)
        form.addRow(QLabel("自动识别深色水平墙和竖墙"))
        self.threshold = number(75, 0, 254)
        self.thickness = number(3, 1, 1000, " px")
        self.length = number(1.5, 0.1, 100, " 格", 1)
        form.addRow("灰度上限", self.threshold)
        form.addRow("最小线宽", self.thickness)
        form.addRow("最短长度", self.length)
        detect = QPushButton("识别并追加墙线")
        detect.clicked.connect(self._detect)
        form.addRow(detect)
        clear = QPushButton("清空墙线")
        clear.clicked.connect(lambda: self._set_walls([]))
        form.addRow(clear)
        form.addRow(QLabel("拖动画线，端点会吸附附近墙线或图边。\n右键可擦除最近的一段墙。\n\n误识别网格时可提高最小线宽。\n识别结果可撤销，保存后才生效。"))

        self.hint = QLabel()
        root.addWidget(self.hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存素材")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        for widget in (self.pixels, self.mm, self.divisions, self.ox, self.oy, self.opacity):
            widget.valueChanged.connect(self._sync)
        for widget in (self.enabled, self.sub_only, self.limited):
            widget.toggled.connect(self._sync)
        self._sync()
        self._tool("pan")
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        self.preview.fit(self.preview.bounds)

    def _tool(self, mode):
        self.actions[mode].setChecked(True)
        self.preview.set_tool(mode)
        if mode in ("wall", "box", "erase", "room"):
            self.visible.setChecked(True)
        self.hint.setText({
            "ruler": f"沿原图拖过 {self.count.value()} 格，起点选择格线交点。",
            "origin": "点击原图上的原格交点，对齐网格。",
            "room": "点击墙线围成的区域可选中或取消。绿色为选区。",
            "wall": "拖动绘制一段墙，松开时端点自动吸附。右键擦除。",
            "box": "拖出矩形边界，框内外可分别选取。",
            "erase": "点击要擦除的墙线。",
            "pan": "左键拖动平移。所有工具均可用滚轮缩放、中键平移。",
        }[mode])

    def _sync(self):
        a, g = self.asset, self.asset.grid
        a.cell_px, a.cell_mm = self.pixels.value(), self.mm.value()
        g.enabled, g.divisions = self.enabled.isChecked(), self.divisions.value()
        self.sub_only.setEnabled(g.divisions > 1)
        g.only_subdivisions = g.divisions > 1 and self.sub_only.isChecked()
        g.origin_x, g.origin_y = self.ox.value(), self.oy.value()
        g.opacity, g.limited = self.opacity.value(), self.limited.isChecked()
        self.color.setText(g.color)
        fg = "black" if QColor(g.color).lightness() > 135 else "white"
        self.color.setStyleSheet(f"background: {g.color}; color: {fg}")
        self.summary.setText(f"整图约 {a.width*a.mm_per_px:.1f} × {a.height*a.mm_per_px:.1f} mm\n"
                             f"次级格边长 {a.cell_mm / g.divisions:.2f} mm")
        self.wall_count.setText(f"共 {len(a.walls)} 段墙线")
        self.regions.setText(f"已标记 {len(g.seeds)} 处" + ("，当前网格为空" if g.limited and not g.seeds else ""))
        self.preview.refresh_clip()

    def _show_walls(self, checked):
        self.preview.show_walls = checked
        self.preview.update()

    def _pick_color(self):
        color = QColorDialog.getColor(QColor(self.asset.grid.color), self)
        if color.isValid():
            self.asset.grid.color = color.name()
            self._sync()

    def _remember(self):
        self.history.append((self.asset.walls, self.asset.grid.seeds, self.limited.isChecked()))
        self.history = self.history[-50:]
        self.undo.setEnabled(True)

    def _undo(self):
        self.asset.walls, self.asset.grid.seeds, limited = self.history.pop()
        self.limited.setChecked(limited)
        self.undo.setEnabled(bool(self.history))
        self._sync()

    def _clear_seeds(self):
        self._remember()
        self.asset.grid.seeds = []
        self._sync()

    def _set_walls(self, walls):
        self._remember()
        self.asset.walls = walls
        self.visible.setChecked(True)
        self._sync()

    def _detect(self):
        found = detect_walls(self.preview.pixmap, self.pixels.value(), self.threshold.value(),
                             self.thickness.value(), self.length.value())
        existing = {tuple(line) for line in self.asset.walls}
        added = [line for line in found if tuple(line) not in existing]
        if len(added) > 500:
            QMessageBox.information(self, "墙线过多", "请提高最短长度或最小线宽，减少误识别。")
            return
        if added:
            self._set_walls(self.asset.walls + added)
        self.hint.setText(f"新增 {len(added)} 段墙。请检查红线，补上门口或断点。")

    def _gesture(self, mode, a, b):
        walls, grid = self.asset.walls, self.asset.grid
        if mode in ("erase", "right") and walls:
            line = min(walls, key=lambda w: distance(a, project(a, w)))
            if distance(a, project(a, line)) * self.preview.scale < 10:
                self._set_walls([wall for wall in walls if wall != line])
        elif mode in ("wall", "box"):
            a, b = self.preview.snap(a), self.preview.snap(b)
            if distance(a, b) * self.preview.scale < 3:
                return
            x, y, u, v = a.x(), a.y(), b.x(), b.y()
            if mode == "wall":
                self._set_walls(walls + [[x, y, u, v]])
            elif x != u and y != v:
                self._set_walls(walls + [[x, y, u, y], [u, y, u, v], [u, v, x, v], [x, v, x, y]])
        elif mode in ("origin", "ruler") and self.preview.bounds.contains(a):
            if mode == "ruler":
                if distance(a, b) * self.preview.scale < 3:
                    return
                self.pixels.setValue(distance(a, b) / self.count.value())
            self.ox.setValue(a.x())
            self.oy.setValue(a.y())
        elif mode == "room":
            room = grid_room(self.asset, a)
            if room.isEmpty():
                return
            self._remember()
            kept = [p for p in grid.seeds if not room.contains(QPointF(*p))]
            if len(kept) == len(grid.seeds):
                kept.append([a.x(), a.y()])
            grid.seeds = kept
            self.limited.setChecked(True)
            self.enabled.setChecked(True)
            self._sync()

    def accept(self):
        self._sync()
        self.asset.name = self.name.text().strip() or self.asset.name
        super().accept()
