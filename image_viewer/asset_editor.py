"""素材编辑器。所有操作应用于副本，确认后才更新引用此素材的场景。"""

from copy import deepcopy
from math import hypot

from PyQt5.QtCore import QPointF, QRect, QRectF, QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QKeySequence, QPainter, QPen
from PyQt5.QtWidgets import (
    QAction, QActionGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QScrollArea, QShortcut, QSizePolicy, QSpinBox, QTabWidget, QToolBar,
    QToolButton, QVBoxLayout, QWidget,
)

from .calibration_guide import show_guide
from .calibration_wizard import calibrate
from .grid_detection import detect_grid
from .map_view import ZoomableMapView, paint_grid
from .regions import grid_clip, grid_room, rectangle, wall_path
from .wall_detection import MAX_WALLS, detect_walls


class GridSizeBox(QComboBox):
    """每个印刷格在两个方向上分别包含几枚棋子。"""
    def __init__(self, divisions):
        super().__init__()
        for n in range(1, 21):
            self.addItem(f"{5*n} 尺   ·   {n} × {n} 格", n)
        self.setCurrentIndex(divisions - 1)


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


class AssetPreview(ZoomableMapView):
    def __init__(self, asset, pixmap):
        super().__init__()
        self.asset = asset
        self.pixmap = pixmap
        self.show_walls = True
        self.show_primary = False
        self.scan_area = QRect()
        self.crop_area = QRect()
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
        area = self.bounds if self.scan_area.isEmpty() else QRectF(self.scan_area)
        if self.show_primary:
            paint_grid(painter, self.asset, rectangle(area), primary=True)
        if not self.scan_area.isEmpty():
            painter.setPen(QPen(QColor("#ffca61"), 0, Qt.DashLine))
            painter.drawRect(area)
        if self.show_walls:
            painter.setRenderHint(QPainter.Antialiasing)
            pen = QPen(QColor("#ff6058"), 2.5)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPath(wall_path(self.asset))
        if self.tool == "crop" and self.start is None and not self.crop_area.isEmpty():
            box = QRectF(self.crop_area)
            painter.fillPath(rectangle(self.bounds).subtracted(rectangle(box)), QColor(8, 14, 23, 150))
            pen = QPen(QColor("#38efbb"), 2)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawRect(box)

    def snap(self, p):
        x, y = self.asset.width, self.asset.height
        p = QPointF(min(x, max(0, p.x())), min(y, max(0, p.y())))
        candidates = [[0, 0, x, 0], [0, 0, 0, y], [x, 0, x, y], [0, y, x, y]]
        points = [project(p, line) for line in self.asset.walls + candidates]
        nearest = min(points, key=lambda a: distance(a, p))
        return nearest if distance(nearest, p) * self.scale < 9 else p


class AssetEditor(QDialog):
    derive = pyqtSignal(object, object, str)

    def __init__(self, asset, pixmap, parent=None):
        super().__init__(parent)
        self.setWindowTitle("素材配置  ·  " + asset.name)
        self.resize(1100, 720)
        self.asset = deepcopy(asset)
        self.preview = AssetPreview(self.asset, pixmap)
        self.preview.gesture.connect(self._gesture)
        self.history = []
        self.group = QActionGroup(self)
        self.group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        self.actions = {}
        root = QVBoxLayout(self)
        root.addWidget(self._toolbar())
        row = QHBoxLayout()
        root.addLayout(row, 1)
        row.addWidget(self.preview, 1)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setStyleSheet("""
            QTabBar::tab { padding: 9px 6px; color: #334d60; background: #f3f6f9;
                           border-bottom: 2px solid #cedae4; }
            QTabBar::tab:hover { background: #e1eff9; }
            QTabBar::tab:selected { color: #11679e; border-color: #1383bb; font-weight: bold; }
            QWidget#content { background: #f3f6f9; }
            QGroupBox { background: white; border: 1px solid #cedae4; border-radius: 6px;
                        padding: 24px 4px 5px; }
            QGroupBox::title { subcontrol-origin: padding; left: 13px; top: 8px; color: #11679e; }
            QLabel, QCheckBox { color: #183448; }
            QLabel#note { color: #52697b; }
            QToolButton, QPushButton { background: white; color: #183448;
                border: 1px solid #a9bfce; border-radius: 4px; padding: 5px; }
            QToolButton:hover, QPushButton:hover { background: #e1eff9; }
            QToolButton:focus, QPushButton:focus { border-color: #1383bb; }
            QToolButton:checked { background: #11679e; border-color: #11679e; color: white; }
        """)
        self.tabs.tabBar().setExpanding(True)
        row.addWidget(self.tabs)
        self._asset_page()
        self._grid_page()
        self._subgrid_page()
        self._walls_page()
        # 不让上一页的绘制工具在隐藏后继续修改画布。
        self.tabs.currentChanged.connect(lambda: self._tool("pan"))

        footer = QHBoxLayout()
        root.addLayout(footer)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        footer.addWidget(self.hint, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存素材")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        # 只有主动编辑数值时才写回，切换尺数不能用输入框的显示精度覆盖测量值。
        self.pixels.valueChanged.connect(lambda value: self._sync(pitch=value))
        self.ox.valueChanged.connect(lambda value: self._sync(origin_x=value))
        self.oy.valueChanged.connect(lambda value: self._sync(origin_y=value))
        self.opacity.valueChanged.connect(self._sync)
        for widget in (self.grid_size, self.divisions):
            widget.currentIndexChanged.connect(self._size_changed)
        for widget in (self.enabled, self.sub_only, self.limited):
            widget.toggled.connect(self._sync)
        self._sync()
        # 字体回退时数字和单位可能更宽，给最长的表单行留出滚动条宽度。
        self.tabs.ensurePolished()
        widths = [336, self.tabs.tabBar().sizeHint().width()]
        for i in range(self.tabs.count()):
            page = self.tabs.widget(i)
            widths.append(page.widget().minimumSizeHint().width() + page.verticalScrollBar().sizeHint().width())
        self.tabs.setFixedWidth(max(widths))
        self._original = deepcopy(self.asset)
        self._tool("pan")
        QTimer.singleShot(0, self._fit)

    def _action(self, key, title):
        action = QAction(title, self)
        action.setCheckable(True)
        self.group.addAction(action)
        self.actions[key] = action
        action.triggered.connect(lambda checked: self._tool(key if checked else "pan"))
        return action

    def _toolbar(self):
        bar = QToolBar("通用工具")
        bar.setMovable(False)
        bar.setStyleSheet("""
            QToolBar { background: #f3f6f9; spacing: 3px; border: none; padding: 3px; }
            QToolBar::separator { background: #cedae4; width: 1px; margin: 4px; }
            QToolBar QCheckBox { color: #183448; padding-right: 5px; }
            QToolBar QToolButton { color: #183448; padding: 5px; border-radius: 4px; }
            QToolBar QToolButton:disabled { color: #899ba8; }
            QToolBar QToolButton:hover { background: #dceaf7; color: #142d45; }
            QToolBar QToolButton:checked { background: #11679e; color: white; }
        """)
        bar.addAction("适应窗口", self._fit)
        bar.addSeparator()
        self.primary = QCheckBox("原格线")
        self.primary.setToolTip("仅在编辑时预览青色原格线")
        self.primary.toggled.connect(self._show_primary)
        bar.addWidget(self.primary)
        self.visible = QCheckBox("墙线")
        self.visible.setChecked(True)
        self.visible.toggled.connect(self._show_walls)
        bar.addWidget(self.visible)
        bar.addSeparator()
        bar.addAction(self._action("scan", "框选识别"))
        self.clear_scan = bar.addAction("清除选框", self._clear_scan)
        self.clear_scan.setEnabled(False)
        bar.addSeparator()
        self.undo = bar.addAction("撤销边界", self._undo)
        self.undo.setShortcut("Ctrl+Z")
        self.undo.setToolTip("撤销上一次墙线或网格区域编辑 (Ctrl+Z)")
        self.undo.setEnabled(False)
        return bar

    def _page(self, title):
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        widget = QWidget()
        widget.setObjectName("content")
        layout = QVBoxLayout(widget)
        layout.setAlignment(Qt.AlignTop)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)
        scroll.setWidget(widget)
        self.tabs.addTab(scroll, title)
        return layout

    @staticmethod
    def _section(page, title):
        box = QGroupBox(title)
        page.addWidget(box)
        form = QFormLayout(box)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        return form

    def _tools(self, *entries):
        row = QHBoxLayout()
        row.setSpacing(6)
        for key, title in entries:
            button = QToolButton()
            button.setDefaultAction(self._action(key, title))
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row.addWidget(button)
        return row

    @staticmethod
    def _note(form, text):
        label = QLabel(text)
        label.setObjectName("note")
        label.setWordWrap(True)
        form.addRow(label)

    def _asset_page(self):
        a = self.asset
        page = self._page("素材")
        form = self._section(page, "基本信息")
        self.name = QLineEdit(a.name)
        form.addRow("素材名", self.name)
        self.group_path = QLineEdit(" / ".join(a.group))
        self.group_path.setPlaceholderText("可用 / 分隔多级分组")
        form.addRow("分组", self.group_path)
        form.addRow("原图尺寸", QLabel(f"{a.width} × {a.height} px"))
        self.grid_size = GridSizeBox(a.grid.divisions)
        form.addRow("原图每格", self.grid_size)

        form = self._section(page, "棋子尺寸校准")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        self.calibrate_button = QPushButton("用棋子校准  ·  Ctrl+K")
        self.calibrate_button.clicked.connect(self._calibrate)
        self.help_button = QPushButton("如何操作？")
        self.help_button.setAutoDefault(False)
        self.help_button.clicked.connect(lambda: show_guide(self))
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(self.calibrate_button, 1)
        actions.addWidget(self.help_button)
        form.addRow(actions)
        # 窗口级快捷键在其他页也可用。
        QShortcut(QKeySequence("Ctrl+K"), self, self._calibrate)

        form = self._section(page, "复制与拆分")
        self.derived_name = QLineEdit()
        self.derived_name.setPlaceholderText("留空自动编号")
        form.addRow("新素材名", self.derived_name)
        tools = self._tools(("crop", "框选拆分"))
        self.copy_button = QPushButton("复制整张")
        self.copy_button.clicked.connect(lambda: self.derive.emit(
            self._draft(), None, self.derived_name.text().strip()))
        tools.addWidget(self.copy_button)
        form.addRow(tools)
        self.crop_button = QPushButton("选区另存为新素材")
        self.crop_button.setEnabled(False)
        self.crop_button.clicked.connect(lambda: self.derive.emit(
            self._draft(), self.preview.crop_area, self.derived_name.text().strip()))
        form.addRow(self.crop_button)

    def _grid_page(self):
        a, g = self.asset, self.asset.grid
        page = self._page("原图网格")
        form = self._section(page, "自动识别")
        auto_grid = QPushButton("自动识别网格")
        auto_grid.clicked.connect(self._auto_grid)
        form.addRow(auto_grid)
        self._note(form, "识别格距和原点。一页有多张地图时，可用顶部的「框选识别」。")

        form = self._section(page, "格距测量")
        self.count = number(1, 1, 500, " 格")
        form.addRow("测量跨度", self.count)
        form.addRow(self._tools(("ruler", "测原格")))
        self.pixels = number(a.cell_px, 0.01, 1000000, " px", 3)
        form.addRow("每原格", self.pixels)
        self._note(form, "沿原图格线拖过指定格数。重新测格会按棋子直径更新地图尺寸。")

        form = self._section(page, "网格原点")
        form.addRow(self._tools(("origin", "定原点")))
        self.ox = number(g.origin_x, -a.width, max(a.width, a.cell_px), " px", 2)
        self.oy = number(g.origin_y, -a.height, max(a.height, a.cell_px), " px", 2)
        form.addRow("原点 X", self.ox)
        form.addRow("原点 Y", self.oy)

    def _subgrid_page(self):
        g = self.asset.grid
        page = self._page("次级网格")
        form = self._section(page, "网格细分")
        self.divisions = GridSizeBox(g.divisions)
        form.addRow("原图每格", self.divisions)
        self.grid_info = QLabel()
        self.grid_info.setWordWrap(True)
        form.addRow(self.grid_info)
        self.enabled = QCheckBox("显示网格线")
        self.enabled.setChecked(g.enabled)
        form.addRow(self.enabled)
        self.sub_only = QCheckBox("只补分割线，跳过原格线")
        self.sub_only.setChecked(g.only_subdivisions)
        form.addRow(self.sub_only)

        form = self._section(page, "线条样式")
        self.color = QPushButton()
        self.color.clicked.connect(self._pick_color)
        form.addRow("线条颜色", self.color)
        self.opacity = number(g.opacity, 0, 100, " %")
        form.addRow("不透明度", self.opacity)

        form = self._section(page, "显示范围")
        self.limited = QCheckBox("仅显示在选中区域内")
        self.limited.setChecked(g.limited)
        form.addRow(self.limited)
        row = self._tools(("room", "选网格区域"))
        reset = QPushButton("清空区域选择")
        reset.clicked.connect(self._clear_seeds)
        row.addWidget(reset)
        form.addRow(row)
        self.regions = QLabel()
        self.regions.setWordWrap(True)
        form.addRow(self.regions)
        self._note(form, "先到「墙壁」画墙分区，再选取房间。再次点击房间可取消选择。")

    def _walls_page(self):
        page = self._page("墙壁")
        form = self._section(page, "手动编辑")
        form.addRow(self._tools(("wall", "画墙"), ("box", "矩形墙"), ("erase", "擦墙")))
        self._note(form, "拖动画线，端点会吸附附近墙线或图边。右键可擦除最近的一段墙。")

        form = self._section(page, "自动识别")
        self.threshold = number(-1, -1, 254)
        self.thickness = number(0, 0, 1000, " px")
        for widget in (self.threshold, self.thickness):
            widget.setSpecialValueText("自动")
        self.length = number(0, 0, 100, " 格", 1)
        self.length.setSpecialValueText("自动（1.5 格起）")
        self.length.setToolTip(f"超过 {MAX_WALLS} 段时每次增加半格，手动输入时使用指定长度。")
        form.addRow("灰度上限", self.threshold)
        form.addRow("最小线宽", self.thickness)
        form.addRow("最短长度", self.length)
        detect = QPushButton("识别并追加墙线")
        detect.clicked.connect(self._detect)
        form.addRow(detect)
        self._note(form, "识别深色直墙及黑底边缘。误识别网格时可提高最小线宽。")

        form = self._section(page, "墙线管理")
        self.wall_count = QLabel()
        clear = QPushButton("清空墙线")
        clear.clicked.connect(lambda: self._set_walls([]))
        form.addRow(self.wall_count, clear)

    def _fit(self):
        self.preview.fit(self.preview.bounds)

    def start_crop(self):
        self.tabs.setCurrentIndex(0)
        self._tool("crop")

    def _tool(self, mode):
        if mode == "pan":
            active = self.group.checkedAction()
            if active:
                active.setChecked(False)
        else:
            self.actions[mode].setChecked(True)
        self.preview.set_tool(mode)
        self.crop_button.setEnabled(mode == "crop" and not self.preview.crop_area.isEmpty())
        if mode == "crop":
            self.tabs.currentWidget().ensureWidgetVisible(self.crop_button)
        if mode in ("wall", "box", "erase", "room"):
            self.visible.setChecked(True)
        self.hint.setText({
            "crop": "拖框选取要拆分的部分，再点「选区另存为新素材」。可以反向拖动或重画。",
            "scan": "在一张子地图内拖框测格。找墙也只扫描框内，清除选框可恢复整图扫描。每份素材保存一套标尺。",
            "ruler": f"沿原图拖过 {self.count.value()} 格，起点选择格线交点。",
            "origin": "点击原图上的原格交点，对齐网格。",
            "room": "点击墙线围成的区域可选中或取消。绿色为选区。",
            "wall": "拖动绘制一段墙，松开时端点自动吸附。右键擦除。",
            "box": "拖出矩形边界，框内外可分别选取。",
            "erase": "点击要擦除的墙线。",
            "pan": "左键或中键平移 · 滚轮缩放",
        }[mode])

    def _size_changed(self, index):
        with QSignalBlocker(self.grid_size), QSignalBlocker(self.divisions), QSignalBlocker(self.enabled):
            self.grid_size.setCurrentIndex(index)
            self.divisions.setCurrentIndex(index)
            self.enabled.setChecked(index > 0)
        self._sync()

    def _sync(self, *, pitch=None, origin_x=None, origin_y=None):
        a, g = self.asset, self.asset.grid
        at_size = a.calibration is not None and self.preview.scale == a.display_scale
        if pitch is not None:
            a.cell_px = pitch
        if origin_x is not None:
            g.origin_x = origin_x
        if origin_y is not None:
            g.origin_y = origin_y
        g.enabled, g.divisions = self.enabled.isChecked(), self.divisions.currentData()
        self.sub_only.setEnabled(g.divisions > 1)
        g.only_subdivisions = self.sub_only.isChecked()
        self.grid_info.setText(f"每个原格包含 {g.divisions**2} 个 5 尺格。隐藏补线不改变尺寸和法术判定。")
        g.opacity, g.limited = self.opacity.value(), self.limited.isChecked()
        self.color.setText(g.color)
        fg = "black" if QColor(g.color).lightness() > 135 else "white"
        self.color.setStyleSheet(f"background: {g.color}; color: {fg}")
        if a.calibration:
            self.summary.setText(f"已校准  ·  棋子直径 {a.calibration.screen_px:.1f} px\n"
                                 f"原图一格 {a.cell_px:.2f} px → 屏幕 {a.cell_px * a.display_scale:.1f} px")
        else:
            self.summary.setText("未校准")
        self.wall_count.setText(f"共 {len(a.walls)} 段墙线")
        self.regions.setText(f"已标记 {len(g.seeds)} 处" + ("，当前网格为空" if g.limited and not g.seeds else ""))
        if at_size:
            self.preview.scale = a.display_scale
        self.preview.refresh_clip()

    def _load_measurement(self, source):
        self.asset.calibration = source.calibration
        grid = source.grid
        with QSignalBlocker(self.pixels), QSignalBlocker(self.ox), QSignalBlocker(self.oy):
            self.pixels.setValue(source.cell_px)
            self.ox.setValue(grid.origin_x)
            self.oy.setValue(grid.origin_y)
        self._sync(pitch=source.cell_px, origin_x=grid.origin_x, origin_y=grid.origin_y)

    def _calibrate(self):
        measured = deepcopy(self.asset)
        result = calibrate(self.preview.pixmap, measured, self)
        if result is not None:
            measured.apply_calibration(result)
            self._load_measurement(measured)
            self.preview.scale = self.asset.display_scale
            self.preview.update()
            self.hint.setText("已按棋子大小预览。保存素材后，所有使用它的场景都会采用新比例。")

    def _show_walls(self, checked):
        self.preview.show_walls = checked
        self.preview.update()

    def _show_primary(self, checked):
        self.preview.show_primary = checked
        self.preview.update()

    def _scan_pixmap(self):
        area = self.preview.scan_area
        return self.preview.pixmap if area.isEmpty() else self.preview.pixmap.copy(area)

    def _clear_scan(self):
        self.preview.scan_area = QRect()
        self.clear_scan.setEnabled(False)
        self.preview.update()
        self.hint.setText("已恢复整图扫描。已测得的标尺和墙线保持不变。")

    def _auto_grid(self):
        grid = detect_grid(self._scan_pixmap())
        if grid is None:
            self.hint.setText("未找到可靠的方格，网格未变。请用「框选识别」选一张子地图，或用「测原格」手动测量。")
            return
        area = self.preview.scan_area
        self.pixels.setValue(grid.cell_px)
        self.ox.setValue((area.x() + grid.origin_x) % grid.cell_px)
        self.oy.setValue((area.y() + grid.origin_y) % grid.cell_px)
        self.primary.setChecked(True)
        self.hint.setText(f"每原格 {grid.cell_px:.2f} px。请核对青色虚线，保存素材后生效。")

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
        area = self.preview.scan_area
        threshold = self.threshold.value()
        found = detect_walls(self._scan_pixmap(), self.pixels.value(),
                             threshold if threshold >= 0 else None,
                             self.thickness.value() or None, self.length.value() or None)
        if not area.isEmpty():
            found = [[x + area.x(), y + area.y(), u + area.x(), v + area.y()] for x, y, u, v in found]
        existing = {tuple(line) for line in self.asset.walls}
        added = [line for line in found if tuple(line) not in existing]
        if len(added) > MAX_WALLS:
            QMessageBox.information(self, "墙线过多", "请提高最短长度或最小线宽，减少误识别。")
            return
        if added:
            self._set_walls(self.asset.walls + added)
        self.hint.setText(f"新增 {len(added)} 段墙。请检查红线，补上门口或断点。")

    def _gesture(self, mode, a, b):
        walls, grid = self.asset.walls, self.asset.grid
        if mode == "crop":
            area = QRectF(a, b).normalized().intersected(self.preview.bounds).toAlignedRect()
            self.preview.crop_area = area
            self.crop_button.setEnabled(not area.isEmpty())
            self.preview.update()
            if area.isEmpty():
                self.hint.setText("请在图片内框选区域。")
            else:
                self.hint.setText(f"选区 {area.width()} × {area.height()} px。点击「选区另存为新素材」，或拖动重画。")
        elif mode == "scan":
            area = QRectF(a, b).normalized().intersected(self.preview.bounds).toAlignedRect()
            if min(area.width(), area.height()) < 32:
                self.hint.setText("选框太小，请在图内框住多行多列完整方格。")
                return
            self.preview.scan_area = area
            self.clear_scan.setEnabled(True)
            self.preview.update()
            self._tool("pan")
            self._auto_grid()
        elif mode in ("erase", "right") and walls:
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

    def sync_external(self, current):
        if not self.group_path.isModified():
            self.group_path.setText(" / ".join(current.group))

        # 其他窗口校准时，保留本页尚未保存的尺数和补线开关。
        def subdivision(a):
            return a.grid.divisions, a.grid.enabled

        if subdivision(current) != subdivision(self._original):
            if subdivision(self.asset) == subdivision(self._original):
                self.grid_size.setCurrentIndex(current.grid.divisions - 1)
                self.enabled.setChecked(current.grid.enabled)
            self._original.grid.divisions, self._original.grid.enabled = subdivision(current)

        def measurement(a):
            g = a.grid
            return a.calibration, a.cell_px, g.origin_x, g.origin_y

        previous = measurement(self._original)
        if measurement(current) == previous:
            return
        if measurement(self.asset) == previous:
            self._load_measurement(current)
        self._original.calibration = current.calibration
        self._original.cell_px = current.cell_px
        self._original.grid.origin_x = current.grid.origin_x
        self._original.grid.origin_y = current.grid.origin_y

    def has_changes(self):
        return (self.asset != self._original or self.name.text() != self.asset.name
                or self.group_path.isModified())

    def _draft(self):
        self._sync()
        draft = deepcopy(self.asset)
        draft.name = self.name.text().strip() or draft.name
        draft.group = [part.strip() for part in self.group_path.text().split("/") if part.strip()]
        return draft

    def accept(self):
        self.asset = self._draft()
        super().accept()
