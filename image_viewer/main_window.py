"""场景管理、编辑工具与原有单图窗口的入口。"""

from copy import deepcopy
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QAction, QActionGroup, QHBoxLayout, QLabel,
    QListWidget, QMainWindow, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from . import __version__
from .asset_library import AssetLibrary
from .image_window import ImageWindow
from .scene_canvas import SceneCanvas
from .scene_manager import SceneManager
from .settings_manager import migrate_settings
from .spell_effects import spell_name
from .spell_library import SpellLibrary
from .updates import UpdateButton
from .workspace import SingleView, Workspace


class MainWindow(QMainWindow):
    def __init__(self, directory=None):
        super().__init__()
        directory = Path(directory or Path.home() / ".image_display")
        self.path = directory / "workspace.json"
        self.workspace = Workspace.load(self.path)
        try:
            migrated = migrate_settings(self.workspace, directory / "settings.json")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            migrated = 0
            QMessageBox.warning(self, "旧配置未迁移", f"请检查 settings.json，原文件已保留。\n{exc}")
        self._image_windows = []
        self._window_counter = 0
        self.unsaved = False
        self.resize(1240, 780)
        self.setMinimumSize(780, 480)
        self.canvas = SceneCanvas(self.workspace)
        self.canvas.changed.connect(self._record)
        self.canvas.view_changed.connect(self._save)
        self.canvas.files_dropped.connect(self._drop_files)
        self.canvas.asset_dropped.connect(self._place)
        self._build_sidebar()
        self._build_toolbar()
        self.hint = QLabel()
        self.saved = QLabel()
        self.statusBar().addWidget(self.hint, 1)
        self.statusBar().addPermanentWidget(self.saved)
        self._load_scene()
        if migrated and not self.unsaved:
            self.statusBar().showMessage(f"已迁移 {migrated} 条单图配置到素材库", 8000)
        if self.library.archive_errors:
            QMessageBox.warning(self, "部分素材未能保存副本", "请保留这些素材的原文件。\n"
                                + "\n".join(self.library.archive_errors[:10]))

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
            #sidebar QPushButton:disabled { color: #8799a7; background: #f3f6f9; }
            #sidebar QPushButton#import { color: white; background: #11679e; padding: 8px; }
            #sidebar QPushButton#import:hover { background: #09578a; }
            #sidebar QTabWidget::pane { background: white; border: 1px solid #cedae4; }
            #sidebar QTabBar::tab { padding: 7px; color: #445870; border-bottom: 2px solid transparent; }
            #sidebar QTabBar::tab:selected { color: #075887; border-color: #11679e; }
            #sidebar QListWidget { background: white; border: none; color: #183448; outline: none; }
            #sidebar QListWidget::item { padding: 7px 2px; border-radius: 5px; }
            #sidebar QListWidget::item:selected { background: #e1eff9; color: #075887; }
            #sidebar QTreeWidget { background: white; border: none; color: #183448; outline: none; }
            #sidebar QTreeWidget::item { padding: 4px 0; }
            #sidebar QTreeWidget::item:selected { background: #e1eff9; color: #075887; }
        """)
        content.addWidget(self.sidebar)
        content.addWidget(self.canvas, 1)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(10, 12, 10, 10)
        side.setSpacing(10)
        header = QHBoxLayout()
        side.addLayout(header)
        self.scene_title = QLabel()
        self.scene_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #183448")
        self.scene_title.setMinimumWidth(0)
        header.addWidget(self.scene_title, 1)
        self.manage = QPushButton("场景管理")
        self.manage.setToolTip("浏览场景缩略图 (Ctrl+G)")
        self.manage.clicked.connect(self._manage_scenes)
        header.addWidget(self.manage)

        self.tabs = QTabWidget()
        side.addWidget(self.tabs, 1)
        self.library = AssetLibrary(self.workspace, self.path.parent)
        self.library.message.connect(lambda text: self.statusBar().showMessage(text, 4000))
        self.library.open_single.connect(self._open_single)
        self.library.new_single.connect(self._new_image_window)
        self.library.changed.connect(self._assets_changed)
        self.library.calibrated.connect(self._show_calibration)
        self.library.place.connect(self._place)
        self.tabs.addTab(self.library, "素材库")
        page = QWidget()
        layout = QVBoxLayout(page)
        self.layers = QListWidget()
        layout.addWidget(self.layers)
        self.layers.currentRowChanged.connect(self._select_layer)
        self.canvas.selection.connect(self._highlight)

        def button(text, callback):
            control = QPushButton(text)
            control.clicked.connect(callback)
            return control

        self.layer_lock = button("锁定图层", self.canvas.toggle_layer_lock)
        self.layer_lock.setToolTip("拖动时跳过已锁定的图层")
        for controls in (
            (button("上移", lambda: self._modify(1)), button("下移", lambda: self._modify(-1)),
             button("旋转 90°", lambda: self._modify("rotate"))),
            (self.layer_lock, button("移除图层", lambda: self._modify("remove")),
             button("清空迷雾", self._clear_fog)),
        ):
            row = QHBoxLayout()
            layout.addLayout(row)
            for control in controls:
                row.addWidget(control)
        self.tabs.addTab(page, "场景图层")
        self.spells = SpellLibrary()
        self.spells.place.connect(self._place_spell)
        self.spells.apply.connect(self._edit_spell)
        self.tabs.addTab(self.spells, "法术范围")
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
        for key, label, shortcut in (("move", "移动", "M"), ("fog", "框选迷雾", "F"),
                                     ("reveal", "点击揭雾", "R")):
            a = action(label, lambda checked, mode=key: self._mode(mode), shortcut, True)
            self.group.addAction(a)
            self.modes[key] = a
        bar.addSeparator()
        self.undo = action("撤销", lambda: self._history(-1), "Ctrl+Z")
        self.redo = action("重做", lambda: self._history(1), "Ctrl+Y")
        bar.addSeparator()
        self.lock = action("锁定桌面", self._lock, "L", True)
        action("全屏 F11", self._fullscreen, "F11")
        for key, callback in (("Ctrl+N", self._new_image_window), ("Ctrl+G", self._manage_scenes),
                              (QKeySequence.Paste, self._paste)):
            shortcut = QAction(self)
            shortcut.setShortcut(key)
            shortcut.triggered.connect(callback)
            self.addAction(shortcut)

    def _paste(self):
        self.tabs.setCurrentWidget(self.library)
        self.library.paste()

    def _mode(self, mode):
        self.canvas.set_tool(mode)
        self.modes[mode].setChecked(True)
        self.hint.setText({
            "move": "桌面已锁定 · 按 L 解锁" if self.canvas.locked else "左键移动图层 · 拖动空白处或按住中键平移",
            "fog": "拖出黑色矩形 · R 切至揭雾 · Ctrl+Z 撤销",
            "reveal": "点击揭开墙内区域 · F 添加迷雾 · Ctrl+Z 撤销",
        }[mode])

    def _lock(self, locked):
        self.canvas.locked = locked
        self.lock.setChecked(locked)
        self.modes["move"].setEnabled(not locked)
        self.layer_lock.setEnabled(not locked and self.canvas.selected >= 0)
        if self.canvas.tool == "move":
            self._mode("move")
        self._save()

    def _show_calibration(self, key):
        if not self.unsaved:
            self.statusBar().showMessage(f"已保存「{self.workspace.assets[key].name}」的棋子尺寸校准", 4000)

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
                self._mode("move")
        else:
            super().keyPressEvent(event)

    def _save(self):
        self.canvas.store_view()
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

    def _title(self):
        name = self.workspace.scene.name
        self.scene_title.setText(self.scene_title.fontMetrics().elidedText(name, Qt.ElideRight, 175))
        self.scene_title.setToolTip(name)
        self.setWindowTitle(f"{name}  ·  跑团地图  {__version__}")

    def _load_scene(self):
        w = self.workspace
        self._title()
        self.canvas.restore()
        self._reset_history()
        self._update_layers()
        self._lock(w.scene.locked)

    def _switch(self, index):
        if index != self.workspace.active:
            self.workspace.active = index
            self._load_scene()

    def _manage_scenes(self):
        dialog = SceneManager(self.workspace, self)
        current = self.workspace.scene

        def save_changes():
            nonlocal current
            if self.workspace.scene is not current:
                current = self.workspace.scene
                self._load_scene()
            else:
                self._title()
                self._save()

        dialog.changed.connect(save_changes)
        if dialog.exec_():
            self._switch(dialog.cards.currentRow())
        dialog.deleteLater()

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
        for win in self._image_windows:
            if win.asset_id in self.workspace.assets:
                win.sync_asset(self.workspace.assets[win.asset_id])
        for key, pixmap in list(self.canvas.images.items()):
            if pixmap.isNull():
                del self.canvas.images[key]
        self.canvas.refresh()
        self._update_layers()
        # 移除素材后不能撤销到引用已删除素材的图层。配置和分组不影响撤销。
        if any(layer.asset_id not in self.workspace.assets and not layer.spell
               for layers, _ in self.history for layer in layers):
            self._reset_history()
        self._save()

    def _place(self, key, point=None):
        if self.canvas.locked:
            self.statusBar().showMessage("按 L 解锁桌面后放置素材", 4000)
        elif self.library.resolve(key):
            self.canvas.add_asset(key, self.canvas.center if point is None else point)

    def _place_spell(self, spell, angle):
        if self.canvas.locked:
            self.statusBar().showMessage("按 L 解锁桌面后放置法术范围", 4000)
            return
        self.canvas.add_spell(spell, angle, self.canvas.center)

    def _edit_spell(self, spell, angle):
        if self.canvas.locked:
            self.statusBar().showMessage("按 L 解锁桌面后编辑法术范围", 4000)
            return
        if self.canvas.selected >= 0:
            layer = self.workspace.scene.layers[self.canvas.selected]
            if layer.spell and (layer.spell, layer.rotation) != (spell, angle):
                layer.spell, layer.rotation = spell, angle
                self._record()

    def _drop_files(self, paths, point):
        for path in paths:
            key = self.library.import_file(path)
            if key:
                self.canvas.add_asset(key, point)

    def _update_layers(self):
        self.layers.blockSignals(True)
        self.layers.clear()
        for layer in reversed(self.workspace.scene.layers):
            if layer.spell:
                name = spell_name(layer.spell)
            else:
                asset = self.workspace.assets[layer.asset_id]
                name = ("缺失 · " if self.canvas.images[asset.id].isNull() else "") + asset.name
            prefix = "已锁定 · " if layer.locked else ""
            self.layers.addItem(f"{prefix}{name}   {layer.rotation}°")
        self.layers.blockSignals(False)
        self._highlight(self.canvas.selected)
        self.canvas.update()

    def _highlight(self, index):
        layer = self.workspace.scene.layers[index] if index >= 0 else None
        self.layer_lock.setText("解锁图层" if layer and layer.locked else "锁定图层")
        self.layer_lock.setEnabled(layer is not None and not self.canvas.locked)
        self.spells.select_layer(layer)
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

    def _new_image_window(self):
        self._window_counter += 1
        win = ImageWindow(self._window_counter, self)
        win.setAttribute(Qt.WA_DeleteOnClose)
        win.window_closed.connect(self._image_windows.remove)
        win.view_saved.connect(self._save_single)
        self._image_windows.append(win)
        win.show()
        return win

    def _open_single(self, key):
        if self.library.resolve(key):
            win = self._new_image_window()
            if not win.load_asset(self.workspace.assets[key]):
                win.close()

    def _save_single(self, win, calibrated):
        canvas = win.canvas
        asset = self.workspace.assets.get(win.asset_id)
        if win.asset_id and not asset:
            return  # 素材已在另一个窗口中移除。
        if asset is None:
            asset = win.asset
            if not self.library.archive(asset, canvas.pixmap):
                return
            win.asset_id = asset.id
        asset.view = SingleView(
            scale=canvas.scale, offset_x=canvas.offset.x(), offset_y=canvas.offset.y(),
            rotation=canvas.rotation, lock_zoom=canvas.lock_zoom, lock_pan=canvas.lock_pan,
            lock_rotation=canvas.lock_rotation,
        )
        self.library.update_asset(asset, canvas.pixmap)
        if calibrated:
            self._show_calibration(asset.id)

    def closeEvent(self, event):
        if not self.library.close_editors():
            event.ignore()
            return
        for w in list(self._image_windows):
            w.close()
        if self.unsaved:
            self._save()
            if self.unsaved and QMessageBox.question(
                    self, "保存失败", "放弃未保存的操作并退出？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                event.ignore()
                return
        super().closeEvent(event)
