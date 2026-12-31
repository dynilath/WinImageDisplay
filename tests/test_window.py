import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pymupdf
from PyQt5.QtCore import QPoint, QPointF, Qt
from PyQt5.QtGui import QDragEnterEvent, QDropEvent, QFont, QFontDatabase, QPainter, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QInputDialog

from image_viewer.asset_editor import AssetEditor
from image_viewer.main_window import MainWindow
from image_viewer.workspace import Workspace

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
        asset.grid.seeds = [[125, 100]]
        asset.grid.color = "#0000ff"
        asset.grid.opacity = 100
        self.win.workspace.screen_dpi = 50
        self.win.canvas.real_size()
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
        image = c.grab().toImage()
        self.assertEqual(image.pixelColor(pos + QPoint(-50, 10)).name(), "#0000ff")
        self.assertEqual(image.pixelColor(pos + QPoint(50, 10)).name(), "#ffffff")

        def drag(start, end):
            QTest.mousePress(c, Qt.LeftButton, pos=pos + start)
            QTest.mouseRelease(c, Qt.LeftButton, pos=pos + end)
            app.processEvents()

        win._mode("fog")
        drag(QPoint(-190, -130), QPoint(190, 130))
        win._mode("reveal")
        QTest.mouseClick(c, Qt.LeftButton, pos=pos + QPoint(-100, 0))
        image = c.grab().toImage()
        self.assertEqual(image.pixelColor(pos + QPoint(-100, 0)).name(), "#ffffff")
        self.assertEqual(image.pixelColor(pos + QPoint(100, 0)).name(), "#000000")
        self.assertEqual(Workspace.load(win.path), win.workspace)
        win.undo.trigger()
        self.assertEqual(c.grab().toImage().pixelColor(pos + QPoint(-100, 0)).name(), "#000000")
        win.redo.trigger()
        first = win.workspace.scene
        with patch.object(QInputDialog, "getText", return_value=("二层", True)):
            win._new_scene()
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
        with patch.object(QInputDialog, "getDouble", return_value=(100, True)):
            win._calibrate(400)
        self.assertAlmostEqual(c.scale * a.cell_px * a.mm_per_px, 203.2)
        win._mode("move")
        pos = c.rect().center()
        QTest.mousePress(c, Qt.LeftButton, pos=pos)
        QTest.mouseRelease(c, Qt.LeftButton, pos=pos + QPoint(100, 20))
        self.assertEqual(c.scene.layers[0].x, 25)
        win._modify("rotate")
        self.assertEqual(c.scene.layers[0].rotation, 90)
        win._lock(True)
        self.assertTrue(Workspace.load(win.path).scene.locked)
        self.assertEqual(Workspace.load(win.path).scene.layers[0].x, 25)
        win._fullscreen()
        app.processEvents()
        QTest.keyClick(c, Qt.Key_R)
        self.assertEqual(c.tool, "reveal")
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertFalse(c.presenting)

    def test_pdf_legacy(self):
        path = self.root / "book.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=50, height=50)
            doc.new_page(width=100, height=50)
            doc.save(path)
        item = {"image_path": str(path), "name": "book.pdf (第2页)", "image_mm_per_px": 0.2}
        (self.root / "settings.json").write_text(json.dumps({"items": [item]}), encoding="utf8")
        win = self.win
        win.settings_manager.load()
        win.settings_tree.refresh_tree()
        tree = win.settings_tree.tree
        tree.setCurrentItem(tree.topLevelItem(0))
        win._import_settings()
        asset = next(iter(win.workspace.assets.values()))
        self.assertEqual(asset.page, 1)
        self.assertGreater(asset.width, asset.height)
        self.assertAlmostEqual(asset.mm_per_px, 0.2)
        win._restore_settings(win.settings_manager.root.items[0])
        self.assertEqual(win._image_windows[0]._pdf_page, 1)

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
        editor = AssetEditor(asset, self.win.canvas.images[asset.id])
        editor.show()
        app.processEvents()
        editor.grab().save("build/editor.png")
        editor.reject()
