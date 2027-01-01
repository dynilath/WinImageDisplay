import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pymupdf
from PyQt5.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PyQt5.QtGui import QColor, QDragEnterEvent, QDropEvent, QFont, QFontDatabase, QImage, QPainter, QPixmap, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import (
    QApplication, QFileDialog, QGroupBox, QInputDialog, QLabel, QMessageBox, QToolBar, QToolButton,
)

from image_viewer.asset_editor import AssetEditor
from image_viewer.main_window import MainWindow
from image_viewer.regions import layer_transform
from image_viewer.scene_manager import SceneManager, scene_thumbnail
from image_viewer.workspace import SPELLS, Calibration, Scene, Spell, Workspace

app = QApplication.instance() or QApplication([])


class WindowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.win = MainWindow(self.root)
        self.win.show()
        self.addCleanup(self.win.close)
        app.processEvents()

    def add_map(self):
        pix = QPixmap(600, 400)
        pix.fill(Qt.white)
        p = QPainter(pix)
        p.fillRect(298, 0, 4, 400, Qt.black)
        p.end()
        path = str(self.root / "大厅.png")
        self.assertTrue(pix.save(path))
        key = self.win.library.import_file(path)
        asset = self.win.workspace.assets[key]
        asset.walls = [[300, 0, 300, 400]]
        asset.grid.enabled = asset.grid.limited = True
        asset.grid.divisions = 2
        asset.grid.seeds = [[125, 100]]
        asset.grid.color = "#0000ff"
        asset.grid.opacity = 100
        return asset

    def test_drop_fog_save_and_switch(self):
        win, c = self.win, self.win.canvas
        asset = self.add_map()
        items = win.library.items
        data = items.mimeData(items.selectedItems())
        pos = QPoint(c.width() // 2, c.height() // 2)
        enter = QDragEnterEvent(pos, Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(c, enter)
        self.assertTrue(enter.isAccepted())
        event = QDropEvent(QPointF(pos), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(c, event)
        self.assertEqual(c.scene.layers[0].asset_id, asset.id)
        def color(image, x, y):
            # QTest 和画布使用逻辑坐标，抓图按设备像素取样。
            point = (pos + QPoint(x, y)) * image.devicePixelRatio()
            return image.pixelColor(point).name()

        image = c.grab().toImage()
        self.assertEqual(color(image, -50, 10), "#0000ff")
        self.assertEqual(color(image, 50, 10), "#ffffff")

        def drag(start, end):
            QTest.mousePress(c, Qt.LeftButton, pos=pos + start)
            QTest.mouseRelease(c, Qt.LeftButton, pos=pos + end)
            app.processEvents()

        win._mode("fog")
        drag(QPoint(-190, -130), QPoint(190, 130))
        win._mode("reveal")
        QTest.mouseClick(c, Qt.LeftButton, pos=pos + QPoint(-100, 0))
        image = c.grab().toImage()
        self.assertEqual(color(image, -100, 0), "#ffffff")
        self.assertEqual(color(image, 100, 0), "#000000")
        self.assertEqual(Workspace.load(win.path), win.workspace)
        win.undo.trigger()
        self.assertEqual(color(c.grab().toImage(), -100, 0), "#000000")
        win.redo.trigger()
        first = win.workspace.scene
        with patch.object(QInputDialog, "getText", return_value=("二层", True)):
            QTimer.singleShot(0, lambda: app.activeModalWidget()._create())
            win._manage_scenes()
        self.assertFalse(c.scene.fog)
        win._place(asset.id)
        self.assertFalse(c.scene.fog)
        win._switch(0)
        other = MainWindow(self.root)
        self.addCleanup(other.close)
        self.assertEqual(other.workspace.scene, first)
        self.assertEqual(other.workspace.assets[asset.id], asset)

    def test_physical_scale_and_move(self):
        win, c = self.win, self.win.canvas
        a = self.add_map()
        win._place(a.id)
        with patch("image_viewer.asset_library.calibrate", return_value=Calibration(100, 101.6)):
            win.library.calibrate(a.id)
        self.assertAlmostEqual(c.scale * a.cell_px * a.display_scale, 203.2)
        self.assertEqual(c.tool, "move")
        pos = c.rect().center()
        QTest.mousePress(c, Qt.LeftButton, pos=pos)
        QTest.mouseRelease(c, Qt.LeftButton, pos=pos + QPoint(100, 20))
        self.assertEqual(c.scene.layers[0].x, 100)
        win._modify("rotate")
        self.assertEqual(c.scene.layers[0].rotation, 90)
        win._lock(True)
        self.assertTrue(Workspace.load(win.path).scene.locked)
        self.assertEqual(Workspace.load(win.path).scene.layers[0].x, 100)
        win._fullscreen()
        app.processEvents()
        QTest.keyClick(c, Qt.Key_R)
        self.assertEqual(c.tool, "reveal")
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertFalse(c.presenting)

    def test_scene_move_and_middle_button_pan(self):
        win, c = self.win, self.win.canvas
        win._place(self.add_map().id)
        self.assertEqual([a.text() for a in win.group.actions()], ["移动", "框选迷雾", "点击揭雾"])
        self.assertNotIn("P", [a.shortcut().toString() for a in win.actions()])
        self.assertTrue(win.modes["move"].isChecked())
        pos = c.rect().center()

        def drag(button):
            QTest.mousePress(c, button, pos=pos)
            QTest.mouseRelease(c, button, pos=pos + QPoint(30, 15))

        for mode in ("move", "fog", "reveal"):
            win.modes[mode].trigger()
            before = QPointF(c.center)
            drag(Qt.MiddleButton)
            self.assertEqual(c.center, before - QPointF(30, 15))
            self.assertEqual(c.tool, mode)
            self.assertEqual(c.scene.layers[0].x, 0)
            self.assertFalse(c.scene.fog)
        self.assertEqual(Workspace.load(win.path).scene.center_x, -90)
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertEqual(c.tool, "move")
        self.assertTrue(win.modes["move"].isChecked())
        win._lock(True)
        drag(Qt.MiddleButton)
        drag(Qt.LeftButton)
        self.assertEqual(c.center, QPointF(-90, -45))
        self.assertEqual(c.scene.layers[0].x, 0)
        win._lock(False)
        drag(Qt.LeftButton)
        self.assertEqual(c.scene.layers[0].x, 30)
        win._mode("fog")
        win.workspace.scenes.append(Scene("二层"))
        win._switch(1)
        self.assertEqual(c.tool, "move")
        self.assertTrue(win.modes["move"].isChecked())

    def test_drag_skips_locked_maps_and_spells(self):
        win, c = self.win, self.win.canvas
        a = self.add_map()
        win.tabs.setCurrentIndex(1)
        self.assertFalse(win.layer_lock.isEnabled())
        win._place(a.id)
        win._place(a.id)
        win.layer_lock.click()
        self.assertEqual(win.layer_lock.text(), "解锁图层")
        self.assertIn("已锁定", win.layers.item(0).text())
        c.add_spell(Spell("circle", 10), 0, QPointF())
        win.layer_lock.click()
        bottom, top, spell = c.scene.layers
        self.assertFalse(bottom.locked)
        self.assertTrue(top.locked and spell.locked)
        # 侧栏仍能选中锁定层，但不能把它拖走。
        c._move(QPointF(12, 13))
        pos = c.rect().center()
        QTest.mousePress(c, Qt.LeftButton, pos=pos)
        self.assertEqual(c.selected, 0)
        QTest.mouseRelease(c, Qt.LeftButton, pos=pos + QPoint(70, -10))
        self.assertEqual((bottom.x, bottom.y), (70, -10))
        self.assertEqual((top.x, top.y, spell.x, spell.y), (0, 0, 0, 0))
        self.assertEqual(c.center, QPointF())
        self.assertEqual(win.layers.currentRow(), 2)
        self.assertEqual(Workspace.load(win.path), win.workspace)
        win.undo.trigger()
        self.assertEqual(c.scene.layers[0].x, 0)
        win.undo.trigger()
        self.assertFalse(c.scene.layers[2].locked)
        win.redo.trigger()
        self.assertTrue(c.scene.layers[2].locked)
        win.layers.setCurrentRow(1)
        win.layer_lock.click()
        self.assertFalse(c.scene.layers[1].locked)
        QTest.mousePress(c, Qt.LeftButton, pos=pos)
        QTest.mouseRelease(c, Qt.LeftButton, pos=pos + QPoint(15, 9))
        self.assertEqual(c.selected, 1)
        self.assertEqual(c.scene.layers[1].x, 15)
        self.assertEqual(Workspace.load(win.path).scene, c.scene)

    def test_locked_spell_stays_put_when_map_below_moves(self):
        win, c = self.win, self.win.canvas
        win._place(self.add_map().id)
        c.add_spell(Spell("circle", 10), 0, QPointF(12, 15))
        layer = c.scene.layers[-1]
        shown = c.bounds(layer)
        win.layer_lock.click()
        self.assertEqual(c.bounds(layer), shown)
        pos = c.rect().center()
        QTest.mousePress(c, Qt.LeftButton, pos=pos)
        QTest.mouseRelease(c, Qt.LeftButton, pos=pos + QPoint(16, 8))
        self.assertEqual(c.selected, 0)
        self.assertEqual(c.bounds(layer), shown)
        self.assertEqual(Workspace.load(win.path).scene, c.scene)
        win.layers.setCurrentRow(0)
        win.layer_lock.click()
        self.assertEqual(c.bounds(layer), shown.translated(16, 8))

    def test_background_and_locked_only_drag_pan_without_editing_layers(self):
        win, c = self.win, self.win.canvas
        pos = c.rect().center()

        def drag(start, delta, button=Qt.LeftButton):
            QTest.mousePress(c, button, pos=start)
            QTest.mouseRelease(c, button, pos=start + delta)

        drag(pos, QPoint(45, -20))
        self.assertEqual(c.center, QPointF(-45, 20))
        self.assertFalse(win.undo.isEnabled())
        a = self.add_map()
        win._place(a.id, QPointF())
        win.layer_lock.click()
        edits = win.index
        drag(pos, QPoint(30, 15))
        self.assertEqual(c.center, QPointF(-75, 5))
        self.assertEqual(c.selected, -1)
        self.assertFalse(win.layer_lock.isEnabled())
        self.assertEqual(win.index, edits)
        drag(pos, QPoint(-30, -15), Qt.MiddleButton)
        self.assertEqual(c.center, QPointF(-45, 20))
        win.layers.setCurrentRow(0)
        win._lock(True)
        self.assertFalse(win.layer_lock.isEnabled())
        drag(pos, QPoint(80, 60))
        self.assertEqual(c.center, QPointF(-45, 20))
        win._lock(False)
        self.assertTrue(win.layer_lock.isEnabled())
        win.layer_lock.click()
        edits = win.index
        drag(pos - QPoint(380, 0), QPoint(380, 0))
        self.assertEqual(c.center, QPointF(-425, 20))
        self.assertEqual(win.index, edits)
        self.assertEqual((c.scene.layers[0].x, c.scene.layers[0].y), (0, 0))
        self.assertEqual(Workspace.load(win.path).scene, c.scene)

    def test_layer_locks_restore_and_v5_defaults(self):
        win = self.win
        win._place(self.add_map().id)
        raw = json.loads(win.path.read_text(encoding="utf8"))
        raw["version"] = 5
        del raw["scenes"][0]["layers"][0]["locked"]
        win.path.write_text(json.dumps(raw), encoding="utf8")
        restored = MainWindow(self.root)
        self.addCleanup(restored.close)
        self.assertFalse(restored.workspace.scene.layers[0].locked)
        self.assertEqual(json.loads((self.root / "workspace.v5.json").read_text(encoding="utf8")), raw)
        restored.layers.setCurrentRow(0)
        restored.layer_lock.click()
        self.assertTrue(Workspace.load(win.path).scene.layers[0].locked)
        restored.workspace.scenes.append(Scene("二层"))
        restored._switch(1)
        self.assertFalse(restored.layer_lock.isEnabled())
        restored._switch(0)
        self.assertTrue(restored.canvas.scene.layers[0].locked)
        restored.layers.setCurrentRow(0)
        self.assertEqual(restored.layer_lock.text(), "解锁图层")

    def test_scene_has_no_zoom_or_calibration_controls(self):
        win, c = self.win, self.win.canvas
        a = self.add_map()
        a.apply_calibration(Calibration(100, 64))
        win._place(a.id)
        c.center = QPointF(27, -19)
        win._save()
        key_names = [action.shortcut().toString() for action in win.actions()]
        for key in ["Home", "1", "Ctrl+K"]:
            self.assertNotIn(key, key_names)
        titles = {action.text() for action in win.bar.actions()}
        self.assertFalse(titles & {"适应窗口", "校准比例", "校准素材"})
        with patch("image_viewer.asset_library.calibrate") as calibrate:
            for flip in (False, True):
                if flip:
                    win._fullscreen()
                c.setFocus()
                app.processEvents()
                pos = QPointF(12, 27)
                before = c.to_model(pos)
                for key in [Qt.Key_Home, Qt.Key_1]:
                    QTest.keyClick(c, key)
                QTest.keyClick(c, Qt.Key_K, Qt.ControlModifier)
                wheel = QWheelEvent(pos, pos, QPoint(), QPoint(0, 240), Qt.NoButton,
                                    Qt.NoModifier, Qt.NoScrollPhase, False)
                app.sendEvent(c, wheel)
                self.assertEqual(c.to_model(pos), before)
                self.assertEqual(c.scale, 1)
                self.assertEqual(c.bounds(c.scene.layers[0]).width(), 768)
            win._fullscreen()
            calibrate.assert_not_called()
        with self.assertRaises(AttributeError):
            c.scale = 0.5
        self.assertNotIn("zoom", json.loads(win.path.read_text(encoding="utf8"))["scenes"][0])

    def test_physical_grid_render_on_different_resolution_maps(self):
        win, c = self.win, self.win.canvas
        for pitch, parts, x, label, color in [(100, 1, -215, "左图 · 林地", "#29463d"),
                                               (160, 2, 215, "右图 · 石厅", "#34455d")]:
            width, height = 8*pitch//parts, 10*pitch//parts
            pix = QPixmap(width, height)
            pix.fill(QColor(color))
            p = QPainter(pix)
            for i in range(0, width, pitch):
                p.fillRect(i, 0, 4, height, QColor("#a1b5bd"))
            for i in range(0, height, pitch):
                p.fillRect(0, i, width, 4, QColor("#a1b5bd"))
            p.end()
            path = str(self.root / f"{label}.png")
            self.assertTrue(pix.save(path))
            key = win.library.import_file(path)
            asset = win.workspace.assets[key]
            asset.grid.divisions, asset.grid.enabled = parts, parts == 2
            asset.grid.color, asset.grid.opacity = "#50e4fc", 100
            asset.apply_calibration(Calibration(pitch, 50))
            win.library.update_asset(asset)
            win._place(key, QPointF(x, 0))
            win.canvas.add_spell(Spell("circle", 10), 0, QPointF(x, -50))
            win.canvas.add_spell(Spell("line", 30), 0, QPointF(x-175, 125))
        self.assertEqual(c.bounds(c.scene.layers[0]).width(), 400)
        self.assertEqual(c.bounds(c.scene.layers[3]).width(), 400)
        app.processEvents()
        img = c.grab().toImage()
        edge = c.transform().map(QPointF(215-150, -228))
        ratio = img.devicePixelRatio()
        self.assertTrue(any(img.pixelColor(round(edge.x()*ratio)+i, round(edge.y()*ratio)).blue() > 230
                            for i in range(-2, 3)))
        if os.getenv("MAP_PREVIEW"):
            win.grab().save("build/physical-grid.png")
            win.tabs.setCurrentIndex(1)
            for row in (5, 2):
                win.layers.setCurrentRow(row)
                win.layer_lock.click()
            app.processEvents()
            win.grab().save("build/layer-lock.png")

    def test_v4_zoom_removed_and_subdivision_preserved(self):
        win = self.win
        a = self.add_map()
        win._place(a.id)
        second = win.library.import_file(a.path)
        raw = json.loads(win.path.read_text(encoding="utf8"))
        raw["version"] = 4
        raw["scenes"][0].update(zoom=0.37, center_x=15, center_y=-80)
        # 旧版 10 尺地图用半格校准，普通地图虽然默认保存 2 等分但没有开启。
        raw["assets"][a.id]["calibration"] = dict(image_px=50, screen_px=70)
        raw["assets"][second]["grid"].update(enabled=False, divisions=2)
        raw["assets"][second]["calibration"] = dict(image_px=160, screen_px=70)
        win.path.write_text(json.dumps(raw), encoding="utf8")
        reopened = MainWindow(self.root)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.canvas.scale, 1)
        self.assertEqual(reopened.canvas.center, QPointF(15, -80))
        self.assertEqual(reopened.workspace.assets[a.id].display_scale, 1.4)
        self.assertEqual(reopened.workspace.assets[second].display_scale, 70/160)
        self.assertEqual(reopened.workspace.assets[second].grid.divisions, 1)
        self.assertEqual(json.loads((self.root / "workspace.v4.json").read_text(encoding="utf8")), raw)
        self.assertEqual(reopened.workspace, Workspace.load(win.path))

    def test_ten_foot_map_and_five_foot_map_share_play_cells(self):
        win, c = self.win, self.win.canvas
        a = self.add_map()
        a.apply_calibration(Calibration(120, 40))
        a.grid.origin_x, a.grid.origin_y = 10, 20
        a.grid.limited = False
        other = win.library.import_file(a.path)
        b = win.workspace.assets[other]
        b.apply_calibration(Calibration(60, 40))
        win._place(a.id, QPointF(-230, 0))
        win._place(b.id, QPointF(230, 0))
        origin = layer_transform(c.scene.layers[0], a).map(QPointF(130, 140))
        other_origin = layer_transform(c.scene.layers[1], b).map(QPointF(120, 120))
        self.assertEqual(a.cell_px * a.display_scale, 80)
        self.assertEqual(b.cell_px * b.display_scale, 40)
        for point in (origin, other_origin):
            c.add_spell(Spell("circle", 5), 0, point + QPointF(2, 1))
            bounds = c.bounds(c.scene.layers[-1])
            self.assertAlmostEqual(bounds.width(), 80)
            self.assertAlmostEqual(bounds.height(), 80)
            self.assertAlmostEqual(bounds.center().x(), point.x())
            self.assertAlmostEqual(bounds.center().y(), point.y())
        # 大格的中心也是小格交点，圆心应在这里吸附。
        c.add_spell(Spell("mist", 10), 0, origin + QPointF(41, 39))
        spell = c.scene.layers[-1]
        rect = c.bounds(spell)
        self.assertAlmostEqual(rect.width(), 160)
        self.assertAlmostEqual(rect.center().x(), origin.x()+40)
        self.assertAlmostEqual(rect.center().y(), origin.y()+40)
        a.grid.enabled = False
        a.grid.limited = True
        a.grid.opacity = 0
        c.refresh()
        self.assertEqual(c.bounds(spell), rect)
        self.assertEqual(a.display_scale, 2/3)
        c.add_spell(Spell("line", 30), 0, origin + QPointF(11, 8))
        line = c.bounds(c.scene.layers[-1])
        self.assertAlmostEqual(line.width(), 240)
        self.assertAlmostEqual(line.height(), 40)
        self.assertAlmostEqual(line.left(), origin.x()+40)
        self.assertAlmostEqual(line.top(), origin.y())

    def test_switch_printed_size_keeps_piece_scale_in_open_views(self):
        win, lib = self.win, self.win.library
        asset = self.add_map()
        asset.grid.divisions = 1
        asset.apply_calibration(Calibration(100, 65))
        win._place(asset.id)
        win._open_single(asset.id)
        single = win._image_windows[-1]
        editor = lib.edit()
        self.addCleanup(lambda: [d.reject() for d in list(lib.editors.values())])
        self.assertEqual(single.canvas.scale, 0.65)
        editor.grid_size.setCurrentIndex(1)
        self.assertEqual(editor.divisions.currentData(), 2)
        self.assertEqual(win.canvas.bounds(win.canvas.scene.layers[0]).width(), 390)
        editor.enabled.setChecked(False)
        editor.accept()
        self.assertEqual(single.canvas.scale, 1.3)
        self.assertEqual(win.canvas.bounds(win.canvas.scene.layers[0]).width(), 780)
        saved = Workspace.load(win.path).assets[asset.id]
        self.assertFalse(saved.grid.enabled)
        self.assertEqual(saved.grid.divisions, 2)
        self.assertEqual(saved.calibration, Calibration(100, 65))
        self.assertAlmostEqual(saved.play_cell_px * saved.display_scale, 65)

    def test_external_calibration_merges_with_unsaved_printed_size(self):
        win, lib = self.win, self.win.library
        asset = self.add_map()
        asset.grid.divisions = 1
        asset.grid.enabled = False
        editor = lib.edit()
        self.addCleanup(lambda: [d.reject() for d in list(lib.editors.values())])
        editor.grid_size.setCurrentIndex(1)
        measured = Calibration(120, 90)
        with patch("image_viewer.asset_library.calibrate", return_value=measured):
            lib.calibrate(asset.id)
        self.assertEqual(asset.grid.divisions, 1)
        self.assertEqual(editor.asset.calibration, measured)
        self.assertEqual(editor.grid_size.currentData(), 2)
        self.assertTrue(editor.enabled.isChecked())
        editor.accept()
        saved = Workspace.load(win.path).assets[asset.id]
        self.assertEqual(saved.calibration, measured)
        self.assertEqual(saved.grid.divisions, 2)
        self.assertEqual(saved.cell_px * saved.display_scale, 180)

    def test_calibrate_from_library_shortcut(self):
        asset = self.add_map()
        win = self.win

        def draw():
            dialog = app.activeModalWidget()
            if not dialog:
                return
            try:
                c = dialog.canvas
                c.scale = 2
                c.center = QPointF(c.width()/4, c.height()/4)
                QTest.mousePress(c, Qt.LeftButton, pos=QPoint(350, 200))
                QTest.mouseRelease(c, Qt.LeftButton, pos=QPoint(470, 200))
                dialog.next.click()
                QTest.mousePress(c, Qt.LeftButton, pos=QPoint(30, 200))
                QTest.mouseRelease(c, Qt.LeftButton, pos=QPoint(120, 200))
                dialog.next.click()
            finally:
                if dialog.isVisible():
                    dialog.reject()

        win.library.items.setFocus()
        QTimer.singleShot(0, draw)
        QTest.keyClick(win.library.items, Qt.Key_K, Qt.ControlModifier)
        self.assertEqual(asset.calibration, Calibration(60, 90))
        self.assertEqual(asset.grid.divisions, 2)
        self.assertEqual(asset.grid.seeds, [[125, 100]])
        self.assertAlmostEqual(asset.grid.origin_x, 55)
        self.assertAlmostEqual(asset.grid.origin_y, 40)
        win._place(asset.id)
        self.assertAlmostEqual(win.canvas.bounds(win.workspace.scene.layers[0]).width(), 1800)
        self.assertEqual(Workspace.load(win.path).assets[asset.id].calibration, Calibration(60, 90))

    def test_calibration_is_shared_only_by_layers_and_windows_of_one_asset(self):
        win, c = self.win, self.win.canvas
        a = self.add_map()
        win._place(a.id)
        win._place(a.id, QPointF(800, 0))
        second = win.library.import_file(a.path)
        win._place(second, QPointF(-800, 0))
        win._open_single(a.id)
        single = win._image_windows[0]
        win.tabs.setCurrentIndex(1)
        win.layers.setCurrentRow(1)
        with patch("image_viewer.asset_library.calibrate", return_value=Calibration(80, 96)):
            win.library.calibrate(a.id)
        self.assertEqual(c.scale, 1)
        self.assertEqual(single.canvas.scale, 2.4)
        self.assertEqual(c.bounds(c.scene.layers[0]).width(), 1440)
        self.assertEqual(c.bounds(c.scene.layers[1]).width(), 1440)
        self.assertEqual(c.bounds(c.scene.layers[2]).width(), 600)
        self.assertIsNone(win.workspace.assets[second].calibration)
        self.assertEqual(Workspace.load(win.path), win.workspace)
        with patch("image_viewer.image_window.calibrate", return_value=Calibration(160, 120)):
            single.action_calibrate.trigger()
        self.assertEqual(a.display_scale, 1.5)
        self.assertEqual(c.bounds(c.scene.layers[0]).width(), 900)
        self.assertEqual(a.cell_px, 160)
        self.assertEqual(Workspace.load(win.path), win.workspace)

    def test_pdf_legacy(self):
        path = self.root / "book.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=50, height=50)
            doc.new_page(width=100, height=50)
            doc.save(path)
        item = {"image_path": str(path), "name": "book.pdf (第2页)", "image_mm_per_px": 0.2}
        (self.root / "settings.json").write_text(json.dumps({"items": [item]}), encoding="utf8")
        win = MainWindow(self.root)
        self.addCleanup(win.close)
        asset = next(iter(win.workspace.assets.values()))
        self.assertEqual(asset.page, 1)
        self.assertGreater(asset.width, asset.height)
        self.assertAlmostEqual(asset.display_scale, 0.2 * 96 / 25.4)
        win._open_single(asset.id)
        self.assertEqual(win._image_windows[0]._pdf_page, 1)

    def test_library_drop_and_paste(self):
        win = self.win
        pix = QImage(120, 80, QImage.Format_ARGB32)
        pix.fill(QColor(120, 90, 40, 170))
        win.canvas.setFocus()
        app.clipboard().setImage(pix)
        QTest.keyClick(win.canvas, Qt.Key_V, Qt.ControlModifier)
        app.processEvents()
        self.assertEqual(len(win.workspace.assets), 1)
        asset = next(iter(win.workspace.assets.values()))
        self.assertEqual(Path(asset.path).parent, self.root / "assets")
        self.assertEqual(QImage(asset.path).pixelColor(0, 0).alpha(), 170)
        urls = []
        for filename in ("一.png", "二.png"):
            path = str(self.root / filename)
            self.assertTrue(pix.save(path))
            urls.append(QUrl.fromLocalFile(path))
        data = QMimeData()
        data.setUrls(urls)
        data.setImageData(pix)
        point = QPoint(10, 10)
        target = win.library.items.viewport()
        enter = QDragEnterEvent(point, Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(target, enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(point), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(target, drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual(len(win.workspace.assets), 3)
        self.assertEqual(len(list((self.root / "assets").iterdir())), 3)
        self.assertFalse(win.workspace.scene.layers)
        self.assertEqual(win.workspace, Workspace.load(win.path))

        pixels = QMimeData()
        pixels.setData("image/png", Path(asset.path).read_bytes())
        self.assertTrue(win.library.import_mime(pixels))
        self.assertEqual(len(win.workspace.assets), 4)
        self.assertFalse(win.library.import_mime(win.library.items.mimeData(win.library.items.selectedItems())))
        self.assertEqual(Workspace.load(win.path), win.workspace)

    def test_legacy_groups_missing_files_and_duplicate_views(self):
        original = self.add_map()
        self.win._place(original.id)
        data = json.loads(self.win.path.read_text(encoding="utf8"))
        data["version"] = 1
        data["screen_dpi"] = 50
        data.pop("legacy_imported")
        for asset in data["assets"].values():
            del asset["group"], asset["view"], asset["calibration"]
            asset["cell_mm"] = 50.8
        self.win.path.write_text(json.dumps(data), encoding="utf8")
        first = {"name": "自定义", "image_path": original.path, "scale": 0.3, "offset_x": -42,
                 "image_mm_per_px": 0.12, "screen_dpi": 98.5, "rotation": 90, "calibrated": True,
                 "lock_zoom": True}
        second = dict(first, scale=0.7)
        missing = dict(first, image_path=str(self.root / "missing.png"))
        legacy = {"groups": [{"name": "地区", "groups": [{"name": "村落", "items": [first, second]},
                                                         {"name": "空分组"}]}],
                  "items": [missing]}
        source = self.root / "settings.json"
        source.write_text(json.dumps(legacy), encoding="utf8")
        win = MainWindow(self.root)
        self.addCleanup(win.close)
        self.assertEqual(win.workspace.scene, self.win.workspace.scene)
        self.assertEqual(win.workspace.version, 6)
        self.assertEqual(len(win.workspace.assets), 4)
        unchanged, broken, a, b = win.workspace.assets.values()
        self.assertEqual(unchanged.id, original.id)
        self.assertAlmostEqual(unchanged.display_scale, original.display_scale)
        self.assertFalse(broken.ready)
        self.assertEqual(a.group, ["地区", "村落"])
        self.assertEqual(a.view.offset_x, -42)
        self.assertEqual(b.view.scale, 0.7)
        self.assertAlmostEqual(a.display_scale, 0.12 * 98.5 / 25.4)
        tree = win.library.items
        self.assertIsNone(tree.files[broken.id].parent())
        self.assertIs(tree.files[a.id].parent(), tree.folders["地区", "村落"])
        self.assertIn(("地区", "空分组"), tree.folders)
        self.assertTrue(tree.folders["地区",].isExpanded())
        with patch.object(QFileDialog, "getOpenFileName", return_value=(original.path, "")):
            self.assertTrue(win.library.resolve(broken.id))
        self.assertTrue(broken.ready)
        win._open_single(a.id)
        single = win._image_windows[0]
        self.assertTrue(single.canvas.lock_zoom)
        self.assertEqual(single.canvas.rotation, 90)
        self.assertEqual(single.canvas.scale, 0.3)
        single.close()
        self.assertEqual(a.name, "自定义")
        self.assertEqual(len(win.workspace.assets), 4)
        del win.workspace.assets[b.id]
        win._save()
        again = MainWindow(self.root)
        self.addCleanup(again.close)
        self.assertEqual(again.workspace, win.workspace)
        self.assertEqual(source.read_text(encoding="utf8"), json.dumps(legacy))

    def test_pdf_pending_page(self):
        path = self.root / "two.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=40, height=80)
            doc.new_page(width=80, height=40)
            doc.save(path)
        item = {"image_path": str(path), "name": "原名", "image_mm_per_px": 0.25, "pdf_page": -1}
        legacy = {"items": [item, dict(item, name="地图（第1页）")]}
        (self.root / "settings.json").write_text(json.dumps(legacy), encoding="utf8")
        win = MainWindow(self.root)
        self.addCleanup(win.close)
        pending, known = win.workspace.assets.values()
        self.assertEqual(known.page, 0)
        self.assertTrue(pending.needs_page)
        self.assertEqual(Workspace.load(win.path), win.workspace)
        QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
        win._place(pending.id)
        self.assertFalse(win.workspace.scene.layers)
        QTimer.singleShot(0, lambda: app.activeModalWidget()._confirm_page(1))
        win._place(pending.id, QPointF(3, 4))
        self.assertEqual(pending.page, 1)
        self.assertEqual(pending.name, "原名")
        self.assertAlmostEqual(pending.display_scale, 0.25 * 96 / 25.4)
        self.assertGreater(pending.width, pending.height)
        self.assertEqual(win.workspace.scene.layers[0].x, 3)
        self.assertEqual(Workspace.load(win.path), win.workspace)

    def test_single_window_saves_to_library(self):
        win = self.win
        asset = self.add_map()
        win.library.new_single.emit()
        single = win._image_windows[0]
        single._open_file(asset.path)
        with patch("image_viewer.image_window.calibrate", return_value=Calibration(31, 105)):
            single.action_calibrate.trigger()
        self.assertAlmostEqual(single.canvas.scale, 105 / 31)
        single.close()
        self.assertFalse((self.root / "settings.json").exists())
        self.assertEqual(len(win.workspace.assets), 2)
        added = list(win.workspace.assets.values())[-1]
        self.assertEqual(added.calibration, Calibration(31, 105))
        self.assertEqual(added.cell_px, 31)
        self.assertEqual(win.workspace, Workspace.load(win.path))

    def test_asset_editor_tool_groups(self):
        asset = self.add_map()
        editor = AssetEditor(asset, QPixmap(asset.path))
        self.addCleanup(editor.reject)
        editor.resize(880, 500)
        editor.show()
        editor.activateWindow()
        app.processEvents()
        tabs = editor.tabs
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ["素材", "原图网格", "次级网格", "墙壁"])
        self.assertTrue(editor.calibrate_button.isVisible())
        bar = editor.findChild(QToolBar)
        self.assertNotIn("pan", editor.actions)
        self.assertNotIn("平移", [a.text() for a in bar.actions()])
        self.assertFalse(bar.findChildren(QLabel))
        page = tabs.currentWidget()
        self.assertIn("棋子尺寸校准", [box.title() for box in page.findChildren(QGroupBox)])
        self.assertFalse(page.findChildren(QLabel, "note"))
        editor.actions["scan"].trigger()
        self.assertEqual(editor.preview.tool, "scan")
        editor.actions["scan"].trigger()
        self.assertIsNone(editor.group.checkedAction())
        self.assertEqual(editor.preview.tool, "pan")
        preview = editor.preview
        before = QPointF(preview.center)
        pos = preview.rect().center()
        QTest.mousePress(preview, Qt.LeftButton, pos=pos)
        QTest.mouseRelease(preview, Qt.LeftButton, pos=pos + QPoint(21, 16))
        self.assertEqual(preview.center, before - QPointF(21, 16) / preview.scale)
        for index, keys in enumerate([("ruler", "origin"), ("room",), ("wall", "box", "erase")], 1):
            tabs.setCurrentIndex(index)
            app.processEvents()
            self.assertEqual(editor.preview.tool, "pan")
            self.assertIsNone(editor.group.checkedAction())
            page = tabs.currentWidget()
            self.assertEqual(page.verticalScrollBar().value(), 0)
            buttons = {b.defaultAction(): b for b in page.findChildren(QToolButton)}
            for key in keys:
                button = buttons[editor.actions[key]]
                self.assertTrue(button.isVisible())
                button.click()
                self.assertEqual(editor.preview.tool, key)
                self.assertTrue(button.isChecked())
            self.assertEqual(page.horizontalScrollBar().maximum(), 0)
        editor._set_walls([])
        tabs.setCurrentIndex(1)
        editor.preview.setFocus()
        app.processEvents()
        QTest.keyClick(editor.preview, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(editor.asset.walls, asset.walls)
        with patch("image_viewer.asset_editor.calibrate", return_value=None) as calibrate:
            QTest.keyClick(editor.preview, Qt.Key_K, Qt.ControlModifier)
            calibrate.assert_called_once()

    def test_parallel_asset_editors_sync_and_cancel(self):
        win, lib = self.win, self.win.library
        a = self.add_map()
        win._place(a.id)
        first = lib.edit()
        self.addCleanup(lambda: [d.reject() for d in list(lib.editors.values())])
        self.assertIs(first, lib.edit())
        b = lib.import_file(a.path)
        second = lib.edit()
        self.assertIsNone(app.activeModalWidget())
        self.assertTrue(first.isVisible() and second.isVisible())
        self.assertEqual(len(lib.editors), 2)
        first.name.setText("新大厅")
        first.enabled.setChecked(False)
        second.name.setText("不会保存")
        self.assertTrue(a.grid.enabled)
        win._modify("rotate")
        self.assertEqual(win.canvas.scene.layers[0].rotation, 90)
        self.assertIn(a.id, win.canvas.clips)
        first.accept()
        self.assertEqual(set(lib.editors), {b})
        self.assertEqual(lib.items.key(), b)
        self.assertNotIn(a.id, win.canvas.clips)
        self.assertIn("新大厅", win.layers.item(0).text())
        self.assertEqual(Workspace.load(win.path), win.workspace)
        second.reject()
        self.assertFalse(lib.editors)
        self.assertEqual(win.workspace.assets[b].name, "大厅")
        win.undo.trigger()
        self.assertEqual(win.canvas.scene.layers[0].rotation, 0)

    def test_folders_and_external_changes_while_editing(self):
        win, lib = self.win, self.win.library
        tree = lib.items
        a = self.add_map()
        editor = lib.edit()
        self.addCleanup(lambda: [d.reject() for d in list(lib.editors.values())])
        with patch.object(QInputDialog, "getText", side_effect=[("城堡", True), ("地牢", True), ("森林", True)]):
            tree.create_folder()
            tree.create_folder(("城堡",))
            tree.create_folder()
        tree.move_item(tree.files[a.id], ("城堡", "地牢"))
        b = lib.import_file(a.path)
        self.assertEqual(win.workspace.assets[b].group, ["城堡", "地牢"])
        tree.move_item(tree.files[b], ("森林",))
        self.assertTrue(tree.folders[("森林",)].isExpanded())
        self.assertTrue(tree.folders[("城堡",)].isExpanded())
        tree.move_folder(("城堡",), ("王城",))
        self.assertEqual(editor.group_path.text(), "王城 / 地牢")
        self.assertEqual(a.group, ["王城", "地牢"])
        tree.move_folder(("王城",), ("王城", "地牢", "王城"))
        self.assertTrue(("王城",) in tree.folders)
        with patch("image_viewer.asset_library.calibrate", return_value=Calibration(50, 80)):
            lib.calibrate(a.id)
        win._open_single(a.id)
        win._image_windows[-1].close()
        editor.name.setText("塔楼")
        editor.accept()
        saved = Workspace.load(win.path)
        self.assertEqual(saved.assets[a.id].calibration, Calibration(50, 80))
        self.assertIsNotNone(saved.assets[a.id].view)
        self.assertEqual(saved.assets[a.id].group, ["王城", "地牢"])
        self.assertIn(["森林"], saved.folders)
        tree.move_item(tree.files[b], ())
        self.assertFalse(win.workspace.assets[b].group)
        self.assertIn(["森林"], Workspace.load(win.path).folders)

    def test_folder_drop_and_close_with_draft(self):
        win, lib = self.win, self.win.library
        tree = lib.items
        folder = tree.folder(("新地图",))
        app.processEvents()
        image = QImage(60, 60, QImage.Format_ARGB32)
        image.fill(Qt.red)
        data = QMimeData()
        data.setImageData(image)
        pos = tree.visualItemRect(folder).center()
        QApplication.sendEvent(tree.viewport(), QDragEnterEvent(pos, Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
        drop = QDropEvent(QPointF(pos), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(tree.viewport(), drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual(win.workspace.assets[tree.key()].group, ["新地图"])
        editor = lib.edit()
        self.addCleanup(lambda: [d.reject() for d in list(lib.editors.values())])
        editor.name.setText("尚未保存")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            self.assertFalse(win.close())
        self.assertTrue(editor.isVisible())
        editor.accept()
        self.assertTrue(win.close())

    def test_spells_drop_edit_undo_save_and_fog(self):
        win, c, panel = self.win, self.win.canvas, self.win.spells
        a = self.add_map()
        win._place(a.id)
        win.tabs.setCurrentWidget(panel)
        panel.items.setCurrentRow(list(SPELLS).index("tentacles"))
        panel.feet.setValue(10)
        data = panel.items.mimeData(panel.items.selectedItems())
        pos = QPoint(c.width() // 2 - 120, c.height() // 2)
        enter = QDragEnterEvent(pos, Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(c, enter)
        self.assertTrue(enter.isAccepted())
        event = QDropEvent(QPointF(pos), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(c, event)
        self.assertTrue(event.isAccepted())
        layer = c.scene.layers[1]
        self.assertEqual(layer.spell, Spell("tentacles", 10))
        self.assertEqual(c.bounds(layer).width(), 200)
        c._begin_move(QPointF(-29, 90))
        self.assertEqual(c.selected, 0)  # 圆外、外接矩形内仍选到地图。
        c.select(1)
        panel.feet.setValue(15)
        panel.opacity.setValue(48)
        panel.angle.setValue(45)
        panel.update_layer.click()
        self.assertEqual(layer.spell, Spell("tentacles", 15, 48))
        win.undo.trigger()
        self.assertEqual(c.scene.layers[1].spell.feet, 10)
        win.redo.trigger()
        self.assertEqual(c.scene.layers[1].rotation, 45)
        self.assertEqual(Workspace.load(win.path), win.workspace)
        self.assertFalse(scene_thumbnail(c.scene, win.workspace.assets, {}, {}).isNull())
        c._gesture("fog", QPointF(-300, -200), QPointF(0, 200))
        c._gesture("reveal", QPointF(-120, 0), QPointF(-120, 0))
        self.assertFalse(c.scene.fog)
        win._lock(True)
        panel.add.click()
        self.assertEqual(len(c.scene.layers), 2)

    def test_spell_direction_steps_and_moving_on_grid(self):
        win, c, panel = self.win, self.win.canvas, self.win.spells
        a = self.add_map()
        win._place(a.id)
        win.tabs.setCurrentWidget(panel)
        panel.items.setCurrentRow(list(SPELLS).index("cone"))
        panel.angle.stepDown()
        self.assertEqual(panel.settings()[1], 315)
        panel.items.setCurrentRow(list(SPELLS).index("line"))
        panel.angle.stepDown()
        panel.feet.setValue(30)
        self.assertEqual(panel.settings(), (Spell("line", 30), 300))
        panel.add.click()
        layer = c.scene.layers[-1]
        start = c.bounds(layer)
        self.assertEqual(start.width(), 150)
        self.assertEqual(start.height(), 250)
        c._move(QPointF(30, 0))
        self.assertEqual(c.bounds(layer), start)
        c._move(QPointF(25, 0))
        self.assertEqual(c.bounds(layer), start.translated(50, 0))
        c._gesture("move", QPointF(), QPointF(55, 0))
        c._begin_move(QPointF(75, 25))
        self.assertEqual(c.selected, 0)
        win.undo.trigger()
        self.assertEqual(c.bounds(c.scene.layers[-1]), start)
        self.assertEqual(Workspace.load(win.path), win.workspace)

    def test_spell_scale_follows_map_and_calibration(self):
        win, c = self.win, self.win.canvas
        a = self.add_map()
        a.apply_calibration(Calibration(80, 60))
        win._place(a.id)
        b = win.library.import_file(a.path)
        win._place(b, QPointF(1000, 0))
        c.add_spell(Spell("mist", 20), 0, QPointF())
        layer = c.scene.layers[-1]
        self.assertEqual(c.bounds(layer).width(), 480)
        c._move(QPointF(1000, 0))
        self.assertEqual(c.bounds(layer).width(), 800)
        c._gesture("move", QPointF(), QPointF(1000, 0))
        with patch("image_viewer.asset_library.calibrate", return_value=Calibration(20, 35)):
            win.library.calibrate(b)
        self.assertEqual(c.bounds(layer).width(), 280)
        win._modify("remove")
        for key, (_, _, feet) in SPELLS.items():
            c.add_spell(Spell(key, feet), 90, QPointF())
            self.assertFalse(c.grab().isNull())
            self.assertFalse(c.bounds(c.scene.layers[-1]).isEmpty())
            win._modify("remove")
        self.assertEqual(Workspace.load(win.path), win.workspace)

    def test_v3_upgrade_retains_original(self):
        a = self.add_map()
        self.win._place(a.id)
        raw = json.loads(self.win.path.read_text(encoding="utf8"))
        raw["version"] = 3
        del raw["folders"], raw["scenes"][0]["layers"][0]["spell"]
        self.win.path.write_text(json.dumps(raw), encoding="utf8")
        workspace = Workspace.load(self.win.path)
        self.assertEqual(workspace.version, 6)
        self.assertEqual(workspace.scene, self.win.workspace.scene)
        workspace.save(self.win.path)
        self.assertEqual(json.loads((self.root / "workspace.v3.json").read_text(encoding="utf8")), raw)

    def test_scene_management(self):
        win = self.win
        a = self.add_map()
        win._place(a.id)
        win.canvas._gesture("fog", QPointF(0, -100), QPointF(150, 100))
        thumb = scene_thumbnail(win.workspace.scene, win.workspace.assets, {}, {}).toImage()
        self.assertEqual(thumb.pixelColor(295, 134).name(), "#000000")
        self.assertEqual(thumb.pixelColor(175, 134).name(), "#ffffff")
        first = win.workspace.scene
        manager = SceneManager(win.workspace, win)
        manager.show()
        app.processEvents()
        self.assertIn(first.id, manager.previews)
        manager.duplicate.click()
        self.assertEqual(win.workspace.active, 0)
        self.assertEqual(manager.cards.currentRow(), 1)
        self.assertNotEqual(first.id, win.workspace.scenes[1].id)
        win.workspace.scenes[1].fog.clear()
        self.assertTrue(first.fog)
        with patch.object(QInputDialog, "getText", return_value=("藏书室", True)):
            manager.rename.click()
        manager.search.setText("找不到")
        self.assertFalse(manager.open.isEnabled())
        manager.search.setText("藏书")
        self.assertEqual(manager.cards.currentRow(), 1)
        self.assertTrue(manager.open.isEnabled())
        manager.reject()
        def select_next():
            dialog = app.activeModalWidget()
            dialog.cards.setCurrentRow(1)
            dialog.open.click()
        QTimer.singleShot(0, select_next)
        win._manage_scenes()
        self.assertEqual(Workspace.load(win.path).scene.name, "藏书室")
        def remove_first():
            dialog = app.activeModalWidget()
            dialog.cards.setCurrentRow(0)
            dialog.remove.click()
            dialog.reject()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            QTimer.singleShot(0, remove_first)
            win._manage_scenes()
        self.assertEqual(win.workspace.scene.name, "藏书室")
        self.assertEqual(win.workspace.active, 0)
        self.assertEqual(win.workspace, Workspace.load(win.path))

    @unittest.skipUnless(os.getenv("MAP_PREVIEW"), "optional UI preview")
    def test_preview(self):
        font = QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")
        if font >= 0:
            app.setFont(QFont(QFontDatabase.applicationFontFamilies(font)[0], 9))
        asset = self.add_map()
        self.win._place(asset.id)
        self.win._mode("fog")
        self.win.canvas._gesture("fog", QPointF(0, -100), QPointF(150, 100))
        self.win.grab().save("build/board.png")
        manager = SceneManager(self.win.workspace, self.win)
        manager._duplicate()
        manager.workspace.scenes[1].name = "二层"
        manager.workspace.scenes[1].fog.clear()
        manager.workspace.scenes[1].layers[0].rotation = 90
        manager.workspace.scenes.append(Scene("休息区"))
        manager._refresh(0)
        manager.show()
        app.processEvents()
        while manager.queue:
            manager._preview_next()
        manager.grab().save("build/scenes.png")
        manager.reject()
        editor = AssetEditor(asset, self.win.canvas.images[asset.id])
        editor.show()
        app.processEvents()
        editor.grab().save("build/editor.png")
        editor.actions["crop"].trigger()
        editor._gesture("crop", QPointF(30, 40), QPointF(297, 350))
        editor.derived_name.setText("大厅 · 西侧")
        app.processEvents()
        editor.grab().save("build/editor-split.png")
        for i, (name, tool) in enumerate([("grid", "ruler"), ("subgrid", "room"), ("walls", "wall")], 1):
            editor.tabs.setCurrentIndex(i)
            editor.actions[tool].trigger()
            app.processEvents()
            editor.grab().save(f"build/editor-{name}.png")
        editor.resize(740, 480)
        editor.tabs.setCurrentIndex(2)
        editor.actions["room"].trigger()
        app.processEvents()
        editor._fit()
        editor.grab().save("build/editor-small.png")
        editor.reject()
        win = self.win
        tree = win.library.items
        win._mode("move")
        win.canvas.scene.fog.clear()
        tree.move_item(tree.files[asset.id], ("城堡", "一层"))
        for name, folder in [("藏书室", ("城堡", "二层")), ("营地", ("城外",)), ("林间小径", ("城外",))]:
            key = win.library.import_file(asset.path)
            other = win.workspace.assets[key]
            other.name, other.group = name, list(folder)
            win.library.update_asset(other)
        win.grab().save("build/folders.png")
        win.tabs.setCurrentWidget(win.spells)
        asset.grid.enabled = False

        def preview_grid(width, height, cell):
            asset.grid.divisions = 1
            asset.apply_calibration(Calibration(25, cell))
            asset.width, asset.height = width, height
            pix = QPixmap(width, height)
            pix.fill(QColor("#344453"))
            p = QPainter(pix)
            p.setPen(QColor("#62707d"))
            for x in range(0, width+1, 25):
                p.drawLine(x, 0, x, height)
            for y in range(0, height+1, 25):
                p.drawLine(0, y, width, y)
            p.end()
            win.canvas.images[asset.id] = pix

        preview_grid(600, 400, 36)
        for i, kind in enumerate(["mist", "web", "poison", "cone", "fire", "tentacles"]):
            pt = QPointF((i % 3 - 1) * 288, (i // 3 * 2 - 1) * 144)
            if kind in ("fire", "cone"):
                pt -= QPointF(99, 0)
            win.canvas.add_spell(Spell(kind, 25 if kind in ("fire", "cone") else 15, 78), 0, pt)
        app.processEvents()
        win.grab().save("build/spells.png")
        win.canvas.scene.layers = win.canvas.scene.layers[:1]
        preview_grid(800, 550, 28)
        for key, feet, x, y, angle in [
                ("circle", 5, -13, -6, 0), ("circle", 10, -8, -6, 0), ("circle", 20, 0, -6, 0),
                ("cone", 15, 6.5, -4.5, 315), ("cone", 15, 12.5, -4.5, 270),
                ("cone", 30, -14.5, 7.5, 315), ("cone", 30, -4.5, 7.5, 270),
                ("line", 30, 1.5, 7.5, 270), ("line", 30, 3.5, 7.5, 285),
                ("line", 30, 6.5, 7.5, 300), ("line", 30, 10.5, 7.5, 315)]:
            win.canvas.add_spell(Spell(key, feet), angle, QPointF(x*28, y*28))
        app.processEvents()
        win.grab().save("build/spell-grid.png")
