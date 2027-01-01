"""用合成笔画测试识别，无需外部地图或网络。"""

import os
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

from image_viewer.asset_editor import AssetEditor
from image_viewer.grid_detection import detect_grid, estimate_grid
from image_viewer.wall_detection import detect_walls, find_walls
from image_viewer.workspace import Asset, Calibration

app = QApplication.instance() or QApplication([])


def printed_grid(width=517, height=397, pitch=40, stroke=2):
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.white)
    painter = QPainter(pixmap)
    for x in range(11, width, pitch):
        painter.fillRect(x, 0, stroke, height, Qt.black)
    for y in range(17, height, pitch):
        painter.fillRect(0, y, width, stroke, Qt.black)
    painter.end()
    return pixmap


class RecognitionTests(unittest.TestCase):
    def test_offset_and_scale_in_original_pixels(self):
        for pixmap, step in [(printed_grid(), 40), (printed_grid(2753, 2083, 135), 135)]:
            with self.subTest(width=pixmap.width()):
                grid = detect_grid(pixmap)
                self.assertAlmostEqual(grid.cell_px, step, delta=0.12)
                self.assertAlmostEqual(grid.origin_x, 12, delta=0.8)
                self.assertAlmostEqual(grid.origin_y, 18, delta=0.8)

    def test_light_grid_over_texture_and_stronger_alternate_lines(self):
        rng = np.random.default_rng(42)
        image = rng.integers(35, 100, (740, 960), dtype=np.uint8)
        image[:, 8::48] = 132
        image[16::48, :] = 132
        image[16::96, :] = 255
        image[:, 8::96] = 255
        image[100:400, 150:600] = 0
        grid = estimate_grid(image)
        self.assertAlmostEqual(grid.cell_px, 48, delta=0.1)
        self.assertAlmostEqual(grid.origin_x, 8.5, delta=0.5)
        self.assertAlmostEqual(grid.origin_y, 16.5, delta=0.5)

    def test_no_grid_on_noise_or_stripes(self):
        self.assertIsNone(detect_grid(QPixmap()))
        self.assertIsNone(estimate_grid(np.zeros((48, 320), np.uint8)))
        image = np.random.default_rng(1).integers(50, 150, (900, 1260), dtype=np.uint8)
        self.assertIsNone(estimate_grid(image))
        image[:, ::33] = 0
        self.assertIsNone(estimate_grid(image))
        self.assertIsNone(estimate_grid(image.T))

    def test_reject_printed_lines_and_keep_aligned_wall(self):
        pixmap = printed_grid(stroke=4)
        self.assertEqual(detect_walls(pixmap, 100), [])
        painter = QPainter(pixmap)
        painter.fillRect(169, 0, 8, pixmap.height(), Qt.black)
        painter.end()
        self.assertEqual(detect_walls(pixmap, 100), [[173, 0, 173, 397]])
        self.assertEqual(detect_walls(pixmap, 100, min_width=10), [])

    def test_black_background_only_outlines_the_room(self):
        image = np.zeros((400, 400), np.uint8)
        self.assertEqual(find_walls(image, 40, 75, 3, 1.5), [])
        image[80:320, 100:300] = 180
        lines = find_walls(image, 40, 75, 3, 1.5)
        self.assertEqual(len(lines), 4)
        self.assertEqual(sorted(y for x, y, u, v in lines if y == v), [80, 320])
        self.assertEqual(sorted(x for x, y, u, v in lines if x == u), [100, 300])

    def test_preserve_door_and_bridge_small_gaps(self):
        image = np.full((400, 200), 255, np.uint8)
        image[:, 97:103] = 60
        image[80:83] = 255
        image[180:220] = 255
        self.assertEqual(find_walls(image, 40, 55, 3, 1.5), [])
        lines = find_walls(image, 40, 75, 3, 1.5)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(x == u == 100 and not a < 200 < b for x, a, u, b in lines))

    def test_dense_map_automatic_length_keeps_long_walls(self):
        image = np.full((900, 900), 240, np.uint8)
        for y in range(20, 880, 28):
            for x in range(10, 860, 35):
                image[y:y+3, x:x+21] = 0
        image[5:8] = 0
        self.assertGreater(len(find_walls(image, 12, 75, 1, 1.5)), 500)
        self.assertEqual(find_walls(image, 12, 75, 1, None), [[0, 6.5, 900, 6.5]])

    def test_box_scan_translates_grid_and_walls_back_to_page(self):
        page = QPixmap(800, 940)
        page.fill(Qt.white)
        painter = QPainter(page)
        painter.drawPixmap(0, 0, printed_grid(pitch=24))
        painter.fillRect(80, 0, 6, 370, Qt.black)
        painter.drawPixmap(117, 486, printed_grid())
        painter.fillRect(307, 486, 6, 397, Qt.black)
        painter.end()
        editor = AssetEditor(Asset("page", "", 800, 940), page)
        editor.actions["scan"].trigger()
        editor._gesture("scan", QPointF(634, 883), QPointF(117, 486))
        self.assertFalse(editor.actions["scan"].isChecked())
        self.assertEqual(editor.preview.tool, "pan")
        self.assertEqual(editor.asset.cell_px, 40)
        self.assertEqual((editor.asset.grid.origin_x, editor.asset.grid.origin_y), (9, 24))
        self.assertTrue(editor.clear_scan.isEnabled())
        editor._detect()
        self.assertEqual(editor.asset.walls, [[310, 486, 310, 883]])
        editor._detect()
        self.assertEqual(len(editor.asset.walls), 1)
        editor._clear_scan()
        self.assertTrue(editor.preview.scan_area.isEmpty())
        self.assertEqual(editor.asset.cell_px, 40)
        editor.reject()

    def test_editor_preview_preserves_calibration_and_original_asset(self):
        asset = Asset("test", "", 517, 397, cell_px=73, calibration=Calibration(73, 116))
        editor = AssetEditor(asset, printed_grid())
        editor._auto_grid()
        self.assertEqual(editor.asset.cell_px, 40)
        self.assertEqual(editor.asset.calibration, Calibration(73, 116))
        self.assertEqual((editor.asset.grid.origin_x, editor.asset.grid.origin_y), (12, 18))
        self.assertTrue(editor.preview.show_primary)
        self.assertFalse(editor.asset.grid.enabled)
        editor.show()
        app.processEvents()
        self.assertFalse(editor.preview.grab().isNull())
        editor.reject()
        self.assertEqual(asset.cell_px, 73)
        blank = QPixmap(517, 397)
        blank.fill(Qt.white)
        editor = AssetEditor(asset, blank)
        editor._auto_grid()
        self.assertEqual(editor.asset, asset)
        self.assertFalse(editor.preview.show_primary)
        editor.reject()
