"""场景管理、编辑工具与原有单图窗口的入口。"""

from copy import deepcopy
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAction, QActionGroup, QComboBox, QHBoxLayout, QInputDialog, QLabel,
    QListWidget, QMainWindow, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from . import __version__
from .asset_library import AssetLibrary
from .image_window import ImageWindow
from .scene_canvas import SceneCanvas
from .settings_manager import SettingsManager
from .settings_tree_widget import ROLE_ITEM, SettingsTreeWidget
from .updates import UpdateButton
from .workspace import Scene, Workspace


class MainWindow(QMainWindow):
    def __init__(self, directory=None):
        super().__init__()
        directory = Path(directory or Path.home() / ".image_display")
        self.path = directory / "workspace.json"
        self.workspace = Workspace.load(self.path)
        self.settings_manager = SettingsManager(str(directory / "settings.json"))
        self._image_windows = []
        self._window_counter = 0
        self.unsaved = False
        self.resize(1240, 780)
        self.setMinimumSize(780, 480)
        self.canvas = SceneCanvas(self.workspace)
        self.canvas.changed.connect(self._record)
        self.canvas.view_changed.connect(self._save)
        self.canvas.measured.connect(self._calibrate)
        self.canvas.files_dropped.connect(self._drop_files)
        self._build_sidebar()
        self._build_toolbar()
        self.hint = QLabel()
        self.scale = QLabel()
        self.saved = QLabel()
        self.statusBar().addWidget(self.hint, 1)
        self.statusBar().addPermanentWidget(self.scale)
        self.statusBar().addPermanentWidget(self.saved)
        self._load_scene()

    def _build_sidebar(self):
        central = QWidget()
        self.setCentralWidget(central)
        content = QHBoxLayout(central)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(292)
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setStyleSheet("""
            QWidget#sidebar { background: #f3f6f9; border-right: 1px solid #ccd7e1; }
            #sidebar QComboBox, #sidebar QPushButton, #sidebar QToolButton {
                color: #183448; background: white; border: 1px solid #cedae4;
                border-radius: 5px; padding: 5px 6px;
            }
            #sidebar QPushButton:hover, #sidebar QToolButton:hover { background: #e1eff9; }
            #sidebar QPushButton#import { color: white; background: #11679e; padding: 8px; }
            #sidebar QPushButton#import:hover { background: #09578a; }
            #sidebar QTabWidget::pane { background: white; border: 1px solid #cedae4; }
            #sidebar QTabBar::tab { padding: 7px; color: #445870; border-bottom: 2px solid transparent; }
            #sidebar QTabBar::tab:selected { color: #075887; border-color: #11679e; }
            #sidebar QListWidget { background: white; border: none; color: #183448; outline: none; }
            #sidebar QListWidget::item { padding: 7px 2px; border-radius: 5px; }
            #sidebar QListWidget::item:selected { background: #e1eff9; color: #075887; }
        """)
        content.addWidget(self.sidebar)
        content.addWidget(self.canvas, 1)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(10, 12, 10, 10)
        side.setSpacing(10)
        self.scenes = QComboBox()
        self.scenes.setMinimumHeight(32)
        self.scenes.activated.connect(self._switch)
        side.addWidget(self.scenes)

        def buttons(layout, entries):
            row = QHBoxLayout()
            layout.addLayout(row)
            for text, callback in entries:
                button = QPushButton(text)
                button.clicked.connect(callback)
                row.addWidget(button)
        buttons(side, [("新建场景", self._new_scene), ("重命名", self._rename), ("删除", self._delete)])
        self.tabs = QTabWidget()
        side.addWidget(self.tabs, 1)
        self.library = AssetLibrary(self.workspace)
        self.library.changed.connect(self._assets_changed)
        self.library.place.connect(self._place)
        self.tabs.addTab(self.library, "素材库")
        page = QWidget()
        layout = QVBoxLayout(page)
        self.layers = QListWidget()
        layout.addWidget(self.layers)
        self.layers.currentRowChanged.connect(self._select_layer)
        self.canvas.selection.connect(self._highlight)
        buttons(layout, [("上移", lambda: self._modify(1)), ("下移", lambda: self._modify(-1)),
                         ("旋转 90°", lambda: self._modify("rotate"))])
        buttons(layout, [("移除图层", lambda: self._modify("remove")), ("清空迷雾", self._clear_fog)])
        self.tabs.addTab(page, "场景图层")
        legacy = QWidget()
        layout = QVBoxLayout(legacy)
        self.settings_tree = SettingsTreeWidget(self.settings_manager)
        self.settings_tree.item_activated.connect(self._restore_settings)
        layout.addWidget(self.settings_tree)
        buttons(layout, [("新建单图窗口", self._new_image_window), ("导入为素材", self._import_settings)])
        self.tabs.addTab(legacy, "单图配置")
        self.updates = UpdateButton(self)
        side.addWidget(self.updates, 0, Qt.AlignLeft)

    def _build_toolbar(self):
        bar = self.bar = self.addToolBar("场景工具")
        bar.setMovable(False)
        bar.setStyleSheet("""
            QToolBar { padding: 5px; spacing: 2px; border: none; background: #fff; }
            QToolButton { padding: 7px 5px; border-radius: 4px; font-size: 13px; color: #183448; }
            QToolButton:disabled { color: #9fabb8; }
            QToolButton:hover { background: #dceaf7; color: #142d45; }
            QToolButton:checked { background: #11679e; color: white; }
        """)

        def action(title, callback, shortcut=None, check=False):
            a = QAction(title, self)
            a.setCheckable(check)
            if shortcut:
                a.setShortcut(shortcut)
                a.setToolTip(f"{title}  ({shortcut})")
            a.triggered.connect(callback)
            self.addAction(a)  # 全屏隐藏工具栏时保留快捷键
            bar.addAction(a)
            return a

        self.group = QActionGroup(self)
        self.modes = {}
        for key, label, shortcut in (("pan", "平移", "P"), ("move", "移动图层", "M"),
                                     ("fog", "框选迷雾", "F"), ("reveal", "点击揭雾", "R")):
            a = action(label, lambda checked, mode=key: self._mode(mode), shortcut, True)
            self.group.addAction(a)
            self.modes[key] = a
        bar.addSeparator()
        self.undo = action("撤销", lambda: self._history(-1), "Ctrl+Z")
        self.redo = action("重做", lambda: self._history(1), "Ctrl+Y")
        bar.addSeparator()
        self.fit = action("适应窗口", self.canvas.fit_scene, "Home")
        self.real = action("物理 1∶1", self.canvas.real_size, "1")
        screen = action("校准屏幕", lambda: self._mode("screen"), "Ctrl+K", True)
        self.modes["screen"] = screen
        self.group.addAction(screen)
        self.lock = action("锁定桌面", self._lock, "L", True)
        action("全屏 F11", self._fullscreen, "F11")
        new = QAction(self)
        new.setShortcut("Ctrl+N")
        new.triggered.connect(self._new_image_window)
        self.addAction(new)

    def _mode(self, mode):
        self.canvas.set_tool(mode)
        self.modes[mode].setChecked(True)
        self.hint.setText({
            "pan": "拖动平移 · 滚轮缩放 · 双击素材配置标尺和墙",
            "move": "拖动最上面的图层 · 中键平移 · 在场景图层中调整顺序",
            "fog": "拖出黑色矩形 · R 切至揭雾 · Ctrl+Z 撤销",
            "reveal": "点击揭开墙内区域 · F 添加迷雾 · Ctrl+Z 撤销",
            "screen": "贴着实体尺拖一条线，再输入线段的毫米数",
        }[mode])

    def _lock(self, locked):
        self.canvas.locked = locked
        self.lock.setChecked(locked)
        for action in (self.fit, self.real, self.modes["move"], self.modes["screen"]):
            action.setEnabled(not locked)
        if locked and self.canvas.tool in ("move", "screen"):
            self._mode("pan")
        self._save()

    def _calibrate(self, length):
        mm, ok = QInputDialog.getDouble(self, "校准屏幕", "刚才在实体尺上量出的长度（毫米）", 100, 1, 5000, 2)
        if ok:
            self.workspace.screen_dpi = length * 25.4 / mm
            self.canvas.real_size()
        self._mode("pan")

    def _fullscreen(self):
        entering = not self.canvas.presenting
        self.canvas.presenting = entering
        for widget in (self.sidebar, self.bar, self.statusBar()):
            widget.setVisible(not entering)
        if entering:
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
            self.canvas.setFocus()
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self.canvas.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self.canvas.presenting:
                self._fullscreen()
            else:
                self._mode("pan")
        else:
            super().keyPressEvent(event)

    def _save(self):
        self.canvas.store_view()
        self.scale.setText(f"{self.workspace.scene.zoom:.0%}  ·  {self.workspace.screen_dpi:.1f} DPI    ")
        try:
            self.workspace.save(self.path)
        except (OSError, ValueError) as exc:
            self.saved.setText("保存失败")
            self.saved.setToolTip(str(exc))
            if not self.unsaved:
                self.unsaved = True
                QMessageBox.warning(self, "场景未保存", str(exc))
            return
        self.unsaved = False
        self.saved.setToolTip(str(self.path))
        self.saved.setText("已保存")

    def _load_scene(self):
        w = self.workspace
        self.scenes.clear()
        self.scenes.addItems([s.name for s in w.scenes])
        self.scenes.setCurrentIndex(w.active)
        self.setWindowTitle(f"{w.scene.name}  ·  跑团地图  {__version__}")
        self.canvas.restore()
        self._mode("pan")
        self._reset_history()
        self._update_layers()
        self._lock(w.scene.locked)

    def _switch(self, index):
        if index != self.workspace.active:
            self.workspace.active = index
            self._load_scene()

    def _new_scene(self):
        w = self.workspace
        name, ok = QInputDialog.getText(self, "新建场景", "场景名称", text=f"场景 {len(w.scenes)+1}")
        if ok and name.strip():
            w.scenes.append(Scene(name.strip()))
            self._switch(len(w.scenes) - 1)

    def _rename(self):
        s = self.workspace.scene
        name, ok = QInputDialog.getText(self, "重命名", "场景名称", text=s.name)
        if ok and name.strip():
            s.name = name.strip()
            self.scenes.setItemText(self.workspace.active, s.name)
            self.setWindowTitle(f"{s.name}  ·  跑团地图  {__version__}")
            self._save()

    def _delete(self):
        w = self.workspace
        if QMessageBox.question(self, "删除场景", f"删除「{w.scene.name}」及其探索进度？素材会保留。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            w.scenes.pop(w.active)
            if not w.scenes:
                w.scenes.append(Scene())
            w.active = max(0, w.active - 1)
            self._load_scene()

    def _snapshot(self):
        s = self.workspace.scene
        return deepcopy((s.layers, s.fog))

    def _reset_history(self):
        self.history = [self._snapshot()]
        self.index = 0
        self.undo.setEnabled(False)
        self.redo.setEnabled(False)

    def _record(self):
        self.history = self.history[:self.index + 1][-49:] + [self._snapshot()]
        self.index = len(self.history) - 1
        self.undo.setEnabled(True)
        self.redo.setEnabled(False)
        self._update_layers()
        self._save()

    def _history(self, step):
        self.index += step
        s = self.workspace.scene
        s.layers, s.fog = deepcopy(self.history[self.index])
        self.canvas.selected = -1
        self.canvas.refresh()
        self.undo.setEnabled(self.index > 0)
        self.redo.setEnabled(self.index + 1 < len(self.history))
        self._update_layers()
        self._save()

    def _assets_changed(self):
        self.canvas.refresh()
        self._update_layers()
        self._reset_history()
        self._save()

    def _place(self, key):
        if self.canvas.locked:
            self.statusBar().showMessage("按 L 解锁桌面后放置素材", 4000)
        else:
            self.canvas.add_asset(key, self.canvas.center)

    def _drop_files(self, paths, point):
        for path in paths:
            key = self.library.import_file(path)
            if key:
                self.canvas.add_asset(key, point)

    def _update_layers(self):
        self.layers.blockSignals(True)
        self.layers.clear()
        for layer in reversed(self.workspace.scene.layers):
            asset = self.workspace.assets[layer.asset_id]
            missing = "缺失 · " if self.canvas.images[asset.id].isNull() else ""
            self.layers.addItem(f"{missing}{asset.name}   {layer.rotation}°")
        self.layers.blockSignals(False)
        self._highlight(self.canvas.selected)
        self.canvas.update()

    def _highlight(self, index):
        self.layers.blockSignals(True)
        self.layers.setCurrentRow(self.layers.count() - index - 1 if index >= 0 else -1)
        self.layers.blockSignals(False)

    def _select_layer(self, row):
        if row >= 0:
            self.canvas.select(self.layers.count() - row - 1)
            if not self.canvas.locked:
                self._mode("move")

    def _modify(self, op):
        stack = self.workspace.scene.layers
        i = self.canvas.selected
        if self.canvas.locked:
            self.statusBar().showMessage("按 L 解锁桌面后编辑图层", 4000)
            return
        if i < 0:
            return
        if op == "remove":
            stack.pop(i)
            self.canvas.selected = -1
            self.canvas.refresh()
        elif op == "rotate":
            stack[i].rotation = (stack[i].rotation + 90) % 360
        elif 0 <= i + op < len(stack):
            stack[i], stack[i+op] = stack[i+op], stack[i]
            self.canvas.selected = i + op
        else:
            return
        self._record()

    def _clear_fog(self):
        if self.workspace.scene.fog and QMessageBox.question(
                self, "清空迷雾", "揭开当前场景的所有迷雾？") == QMessageBox.Yes:
            self.workspace.scene.fog.clear()
            self._record()

    def _import_settings(self):
        item = self.settings_tree.tree.currentItem()
        settings = item.data(0, ROLE_ITEM) if item else None
        if not settings:
            QMessageBox.information(self, "导入为素材", "请先在配置树中选择一张地图。")
            return
        if self.library.import_file(settings.image_path, settings.pdf_page, settings.image_mm_per_px):
            self.tabs.setCurrentWidget(self.library)

    def _new_image_window(self):
        self._window_counter += 1
        win = ImageWindow(self._window_counter, self.settings_manager, self)
        win.window_closed.connect(self._on_window_closed)
        self._image_windows.append(win)
        win.show()
        return win

    def _on_window_closed(self, window):
        if window in self._image_windows:
            self._image_windows.remove(window)
        self.settings_tree.refresh_tree()

    def _restore_settings(self, vs):
        if vs.pdf_page < 0 and vs.image_path.lower().endswith(".pdf"):
            from .pdf_selector import PdfPageSelector
            dialog = PdfPageSelector(vs.image_path, self)
            if not dialog.exec_():
                return
            vs.pdf_page = dialog.selected_page
        win = self._new_image_window()
        win._source_settings = vs
        win.load_settings(vs.image_path, vs.scale, vs.offset_x, vs.offset_y, vs.rotation,
                          vs.lock_zoom, vs.lock_pan, vs.lock_rotation, vs.image_mm_per_px,
                          vs.screen_dpi, vs.calibrated, vs.pdf_page)

    def closeEvent(self, event):
        if self.unsaved:
            self._save()
            if self.unsaved and QMessageBox.question(
                    self, "保存失败", "放弃未保存的操作并退出？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                event.ignore()
                return
        for w in list(self._image_windows):
            w.close()
        super().closeEvent(event)
