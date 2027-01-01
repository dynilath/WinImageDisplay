import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pymupdf
from PyQt5.QtCore import QPointF, QRect, Qt, QTimer
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox

from image_viewer.asset_files import derive_asset
from image_viewer.main_window import MainWindow
from image_viewer.pdf_selector import PdfPageSelector
from image_viewer.regions import grid_clip
from image_viewer.scene_canvas import asset_thumbnail
from image_viewer.workspace import Asset, Calibration, Workspace

app = QApplication.instance() or QApplication([])


class AssetFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "原地图.png"
        image = QImage(400, 300, QImage.Format_ARGB32)
        image.fill(Qt.white)
        image.setPixelColor(210, 110, QColor("#fc0303"))
        image.setPixelColor(211, 110, QColor(0, 255, 0, 128))
        self.assertTrue(image.save(str(self.path)))
        self.win = self.window()
        self.lib = self.win.library

    def window(self):
        win = MainWindow(self.root)
        win.show()
        app.processEvents()
        self.addCleanup(win.close)
        self.addCleanup(lambda: [d.reject() for d in list(win.library.editors.values())])
        return win

    def test_moved_source_survives_reload_single_editor_and_duplicate(self):
        key = self.lib.import_file(self.path)
        original = self.win.workspace.assets[key]
        original.calibration = Calibration(80, 40)
        original.grid.enabled = True
        original.grid.seeds = [[15, 14]]
        original.walls = [[200, 0, 200, 300]]
        self.win._place(key)
        self.path.rename(self.root / "移动了.png")
        self.assertTrue(original.snapshot.is_file())
        win = self.window()
        with patch.object(QFileDialog, "getOpenFileName", side_effect=AssertionError("不应要求重新定位")):
            a = win.workspace.assets[key]
            self.assertFalse(asset_thumbnail(a, 110).isNull())
            self.assertEqual(win.canvas.images[key].toImage().pixelColor(210, 110).name(), "#fc0303")
            win._open_single(key)
            self.assertTrue(win._image_windows[-1].canvas.has_image)
            win.library.items.setCurrentItem(win.library.items.files[key])
            editor = win.library.edit()
            self.assertEqual(editor.preview.pixmap.width(), 400)
            editor.reject()
            copy = win.library.duplicate()
            self.assertNotEqual(a.id, copy.id)
            self.assertNotEqual(a.snapshot, copy.snapshot)
            self.assertEqual(a.calibration, copy.calibration)
            self.assertEqual(copy.walls, a.walls)
            copy.grid.seeds[0][0] = 30
            copy.walls[0][0] = 100
            self.assertEqual(a.grid.seeds[0][0], 15)
            self.assertEqual(a.walls[0][0], 200)
            self.assertEqual(len(win.canvas.scene.layers), 1)

    def test_repeat_crop_and_crop_of_crop(self):
        key = self.lib.import_file(self.path)
        a = self.win.workspace.assets[key]
        a.walls = [[250, 0, 250, 300]]
        a.grid.enabled = a.grid.limited = True
        a.grid.seeds = [[20, 150]]
        a.grid.origin_x, a.grid.origin_y = 12, 23
        a.calibration = Calibration(50, 85)
        self.win._place(key)
        self.path.rename(self.root / "移动了.png")
        editor = self.lib.split()
        self.assertEqual(editor.preview.tool, "crop")
        self.assertIs(self.lib.split(), editor)
        self.assertTrue(editor.actions["crop"].isChecked())
        self.assertFalse(editor.crop_button.isEnabled())
        editor.opacity.setValue(12)
        editor.derived_name.setText("东厅")
        editor._gesture("crop", QPointF(350, 240), QPointF(200, 100))
        editor.crop_button.click()
        first = self.win.workspace.assets[self.lib.items.key()]
        self.assertEqual((first.name, first.width, first.height), ("东厅", 150, 140))
        self.assertEqual(first.grid.opacity, 12)
        self.assertEqual(first.calibration, a.calibration)
        self.assertEqual(first.walls, [[50, 0, 50, 140]])
        self.assertEqual((first.grid.origin_x, first.grid.origin_y), (12, 23))
        self.assertTrue(grid_clip(first).contains(QPointF(10, 50)))
        self.assertFalse(grid_clip(first).contains(QPointF(100, 50)))
        image = QImage(str(first.snapshot))
        self.assertEqual(image.pixelColor(10, 10).name(), "#fc0303")
        self.assertEqual(image.pixelColor(11, 10).alpha(), 128)
        self.assertEqual(image.pixelColor(50, 60).name(), "#ffffff")
        editor._gesture("crop", QPointF(-50, -50), QPointF(85, 60))
        editor.crop_button.click()
        second = self.win.workspace.assets[self.lib.items.key()]
        self.assertEqual((second.width, second.height), (85, 60))
        editor.reject()
        self.assertEqual(a.grid.opacity, 60)
        self.assertEqual(self.win.canvas.scene.layers[0].asset_id, key)
        self.lib.items.setCurrentItem(self.lib.items.files[first.id])
        inner = self.lib.split()
        inner._gesture("crop", QPointF(5, 5), QPointF(35, 30))
        inner.crop_button.click()
        third = self.win.workspace.assets[self.lib.items.key()]
        self.assertEqual((third.grid.origin_x, third.grid.origin_y), (7, 18))
        self.assertEqual(QImage(str(third.snapshot)).pixelColor(5, 5).name(), "#fc0303")
        self.assertEqual(Workspace.load(self.win.path), self.win.workspace)

    def test_clip_diagonal_wall(self):
        a = Asset("测试", "", 600, 600)
        a.walls = [[0, 0, 600, 600], [80, 200, 400, 200], [0, 0, 10, 0]]
        b = derive_asset(a, "测试二", QRect(100, 150, 200, 190))
        self.assertEqual(b.walls, [[50, 0, 200, 150], [0, 50, 200, 50]])

    def test_pdf_requires_selection_and_keeps_only_selected_page(self):
        path = self.root / "双页.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=72, height=36)
            doc.new_page(width=36, height=72)
            doc.save(path)
        initial = []
        def cancel():
            dialog = app.activeModalWidget()
            initial.append((dialog.selected_page, dialog._select_btn.isEnabled()))
            dialog.reject()
        QTimer.singleShot(0, cancel)
        self.assertIsNone(self.lib.import_file(path))
        self.assertEqual(initial, [(-1, False)])
        self.assertFalse(self.win.workspace.assets)
        self.assertFalse(list(self.lib.directory.glob("*")))
        QTimer.singleShot(0, lambda: app.activeModalWidget()._confirm_page(1))
        key = self.lib.import_file(path)
        a = self.win.workspace.assets[key]
        self.assertEqual((a.page, a.width, a.height), (1, 100, 200))
        self.assertEqual(list(self.lib.directory.iterdir()), [a.snapshot])
        self.assertEqual(a.snapshot.suffix, ".png")
        path.rename(self.root / "改名.pdf")
        self.win._place(key)
        with patch("image_viewer.pdf_selector.PdfPageSelector.render_page",
                   side_effect=AssertionError("不应重新读取 PDF")):
            win = self.window()
            self.assertEqual(win.canvas.images[key].width(), 100)
            win._open_single(key)
            self.assertEqual(win._image_windows[-1]._pdf_page, 1)
            win.library.items.setCurrentItem(win.library.items.files[key])
            duplicate = win.library.duplicate()
            self.assertTrue(duplicate.ready)
            self.assertEqual(duplicate.media[1], -1)

    def pdf_with_images(self):
        path = self.root / "两张地图.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page(width=200, height=160)
            page.insert_text((12, 24), "Vector title")
            page = doc.new_page(width=200, height=160)
            pix = pymupdf.Pixmap(pymupdf.csGRAY, (0, 0, 51, 23), False)
            pix.clear_with(110)
            page.insert_image((130, 120, 181, 143), pixmap=pix)
            xref = page.insert_image((10, 10, 170, 130), filename=str(self.path))
            page.insert_image((12, 130, 32, 145), xref=xref)
            page.draw_rect((20, 20, 100, 90), fill=(0, 0, 0))
            page.insert_text((36, 36), "GM notes", color=(1, 0, 0))
            doc.save(path)
        return path

    @staticmethod
    def read_cards(dialog, cards):
        dialog.tabs.setCurrentWidget(cards)
        while dialog._timer.isActive():
            dialog._preview_next()

    def test_pdf_modes_only_import_selected_native_image(self):
        path = self.pdf_with_images()
        states = []

        def choose_image():
            dialog = app.activeModalWidget()
            states.append((dialog.tabs.currentWidget() is dialog.pages, dialog.images.count()))
            self.read_cards(dialog, dialog.pages)
            dialog.pages.setCurrentRow(0)
            self.read_cards(dialog, dialog.images)
            states.append((dialog.images.count(), dialog._select_btn.isEnabled()))
            dialog.images.setCurrentRow(0)
            states.append((dialog.selected_page, dialog.selected_image))
            dialog.tabs.setCurrentWidget(dialog.pages)
            states.append((dialog.selected_page, dialog.selected_image))
            dialog.tabs.setCurrentWidget(dialog.images)
            if dialog._select_btn.isEnabled():
                dialog._select_btn.click()
            else:
                dialog.reject()

        QTimer.singleShot(0, choose_image)
        self.win._drop_files([str(path)], QPointF(4, 7))
        self.assertEqual(states, [(True, 0), (2, False), (1, 0), (0, None)])
        asset, = self.win.workspace.assets.values()
        self.assertEqual(asset.name, "两张地图 · 第 2 页 · 图片 1")
        self.assertEqual((asset.width, asset.height, asset.page), (400, 300, -1))
        self.assertEqual(list(self.lib.directory.iterdir()), [asset.snapshot])
        saved = QImage(str(asset.snapshot))
        self.assertEqual(saved.pixelColor(55, 55), QColor(Qt.white))
        self.assertEqual(saved.pixelColor(210, 110), QColor("#fc0303"))
        self.assertEqual(saved.pixelColor(211, 110), QColor(0, 255, 0, 128))
        path.rename(self.root / "已移动.pdf")
        win = self.window()
        self.assertEqual(win.workspace.scene.layers[0].asset_id, asset.id)
        self.assertEqual(win.canvas.images[asset.id].size(), saved.size())
        self.assertTrue(win.library.resolve(asset.id))

    def test_pdf_image_single_window_and_cancel(self):
        path = self.pdf_with_images()
        single = self.win._new_image_window()

        def choose_second():
            dialog = app.activeModalWidget()
            self.read_cards(dialog, dialog.images)
            dialog.images.setCurrentRow(1)
            if dialog.images.selectedItems():
                dialog.images.itemDoubleClicked.emit(dialog.images.item(1))
            else:
                dialog.reject()

        QTimer.singleShot(0, choose_second)
        single._open_file(str(path))
        self.assertEqual((single.asset.width, single.asset.height), (51, 23))
        self.assertEqual(single.canvas.pixmap.toImage().pixelColor(0, 0), QColor(110, 110, 110))
        self.assertIn("第 2 页", single.windowTitle())
        QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
        single._open_file(str(path))
        self.assertFalse(self.win.workspace.assets)
        path.rename(self.root / "移走.pdf")
        single.close()
        asset, = self.win.workspace.assets.values()
        self.assertTrue(asset.snapshot.is_file())
        self.assertEqual(asset.media, (str(asset.snapshot), -1))
        self.assertEqual(Workspace.load(self.win.path), self.win.workspace)

    def test_pdf_vector_only_has_no_images(self):
        path = self.root / "矢量.pdf"
        with pymupdf.open() as doc:
            doc.new_page().draw_rect((20, 30, 75, 90))
            doc.save(path)
        dialog = PdfPageSelector(path)
        self.addCleanup(dialog._close_document)
        self.read_cards(dialog, dialog.images)
        self.assertEqual(dialog.images.count(), 0)
        self.assertIn("按页导入", dialog.status.text())
        self.assertFalse(dialog._select_btn.isEnabled())
        self.read_cards(dialog, dialog.pages)
        self.assertEqual(dialog.pages.count(), 1)
        dialog.pages.setCurrentRow(0)
        self.assertTrue(dialog._select_btn.isEnabled())
        dialog.reject()

    def test_existing_asset_archived_before_source_moves(self):
        a = Asset("旧素材", str(self.path), 400, 300)
        self.win.workspace.assets[a.id] = a
        self.win._save()
        win = self.window()
        self.assertTrue(win.workspace.assets[a.id].snapshot.exists())
        self.path.rename(self.root / "挪走.png")
        saved = Workspace.load(win.path).assets[a.id]
        self.assertFalse(asset_thumbnail(saved, 100).isNull())

    def test_one_page_pdf_cancel_drop_and_save_from_single_window(self):
        path = self.root / "单页.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=72, height=72)
            doc.save(path)
        QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
        self.win._drop_files([str(path)], QPointF())
        self.assertFalse(self.win.workspace.assets)
        self.assertFalse(self.win.canvas.scene.layers)
        single = self.win._new_image_window()
        QTimer.singleShot(0, lambda: app.activeModalWidget()._confirm_page(0))
        single._open_file(str(path))
        path.rename(self.root / "单页已移走.pdf")
        single.close()
        a, = self.win.workspace.assets.values()
        self.assertEqual(a.page, 0)
        self.assertEqual(QImage(str(a.snapshot)).width(), 200)
        self.assertEqual(Workspace.load(self.win.path), self.win.workspace)

    def test_editor_copy_uses_draft_without_applying_it(self):
        key = self.lib.import_file(self.path)
        editor = self.lib.edit()
        editor.derived_name.setText("完整副本")
        editor.opacity.setValue(42)
        editor.copy_button.click()
        editor.reject()
        a = self.win.workspace.assets[key]
        duplicate = self.win.workspace.assets[self.lib.items.key()]
        self.assertEqual(duplicate.name, "完整副本")
        self.assertEqual(duplicate.grid.opacity, 42)
        self.assertEqual(a.grid.opacity, 60)
        self.assertNotEqual(a.snapshot, duplicate.snapshot)
        self.assertEqual(QImage(str(a.snapshot)), QImage(str(duplicate.snapshot)))
        self.assertEqual(Workspace.load(self.win.path), self.win.workspace)

    def test_failed_archive_never_imports_reference_only(self):
        with patch("image_viewer.asset_library.store_image", side_effect=OSError("磁盘写入失败")), \
             patch.object(QMessageBox, "warning") as warning:
            self.assertIsNone(self.lib.import_file(self.path))
            warning.assert_called_once()
        self.assertFalse(self.win.workspace.assets)
        self.assertFalse(Workspace.load(self.win.path).assets)
