import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

from image_viewer.asset_editor import AssetEditor
from image_viewer.regions import (contours, from_contours, grid_clip, layer_transform,
                                  rectangle, reveal)
from image_viewer.wall_detection import detect_walls
from image_viewer.workspace import Asset, Calibration, Layer, Workspace

app = QApplication.instance() or QApplication([])


class MapTests(unittest.TestCase):
    def setUp(self):
        self.w = Workspace()
        self.a = Asset("大厅", "map.pdf", 200, 100, page=2, calibration=Calibration(100, 50))
        self.w.assets[self.a.id] = self.a
        self.layer = Layer(self.a.id, 50, 25)
        self.w.scene.layers.append(self.layer)
        self.w.scene.fog = [contours(rectangle(QRectF(0, 0, 100, 50)))]
        self.a.walls = [[100, 0, 100, 100]]

    def hidden(self, x, y):
        return any(from_contours(r).contains(QPointF(x, y)) for r in self.w.scene.fog)

    def test_reveal_and_save(self):
        self.assertTrue(reveal(self.w, QPointF(15, 20)))
        self.assertFalse(self.hidden(15, 20))
        self.assertTrue(self.hidden(75, 20))
        self.assertFalse(reveal(self.w, QPointF(15, 20)))
        self.a.grid.seeds = [[20, 20]]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "board.json"
            self.w.save(path)
            self.assertEqual(Workspace.load(path), self.w)
            with patch("os.replace", side_effect=OSError), self.assertRaises(OSError):
                Workspace().save(path)
            self.assertEqual(Workspace.load(path), self.w)
        self.assertTrue(reveal(self.w, QPointF(75, 20)))
        self.assertEqual(self.w.scene.fog, [])

    def test_rotated_wall(self):
        self.layer.rotation = 90
        self.assertEqual(layer_transform(self.layer, self.a).map(QPointF(100, 50)), QPointF(50, 25))
        reveal(self.w, QPointF(50, 10))
        self.assertFalse(self.hidden(50, 10))
        self.assertTrue(self.hidden(50, 40))
        self.assertTrue(self.hidden(10, 10))

    def test_nested_rooms(self):
        self.a.walls = []
        for n in (10, 30):
            e = 100 - n
            self.a.walls += [[n, n, e, n], [e, n, e, e], [e, e, n, e], [n, e, n, n]]
        self.a.grid.limited = True
        self.a.grid.seeds = [[5, 5]]
        clip = grid_clip(self.a)
        self.assertTrue(clip.contains(QPointF(5, 5)))
        self.assertFalse(clip.contains(QPointF(20, 20)))
        self.assertFalse(clip.contains(QPointF(50, 50)))
        self.a.grid.seeds = [[20, 20], [50, 50]]
        clip = grid_clip(self.a)
        self.assertTrue(clip.contains(QPointF(20, 20)))
        self.assertTrue(clip.contains(QPointF(50, 50)))
        self.assertFalse(clip.contains(QPointF(5, 5)))

    def test_open_door_and_diagonal(self):
        self.a.walls = [[100, 0, 100, 42], [100, 58, 100, 100]]
        reveal(self.w, QPointF(25, 10))
        self.assertFalse(self.hidden(75, 10))
        self.w.scene.fog = [contours(rectangle(QRectF(0, 0, 100, 50)))]
        self.a.walls = [[0, 0, 200, 100]]
        reveal(self.w, QPointF(10, 40))
        self.assertTrue(self.hidden(90, 10))
        self.assertFalse(self.hidden(10, 40))

    def test_crossing_walls_and_new_fog(self):
        self.a.walls += [[0, 50, 200, 50]]
        for x, y in [(25, 10), (75, 10), (25, 40)]:
            self.assertTrue(self.hidden(x, y))
            self.assertTrue(reveal(self.w, QPointF(x, y)))
            self.assertFalse(self.hidden(x, y))
            self.assertTrue(self.hidden(75, 40))
        self.w.scene.fog.append(contours(rectangle(QRectF(10, 5, 85, 40))))
        self.assertTrue(self.hidden(25, 10))
        reveal(self.w, QPointF(25, 10))
        self.assertFalse(self.hidden(25, 10))
        self.assertTrue(self.hidden(75, 40))

    def test_outside_a_closed_room(self):
        self.a.walls = [[20, 20, 60, 20], [60, 20, 60, 80],
                        [60, 80, 20, 80], [20, 80, 20, 20]]
        reveal(self.w, QPointF(35, 40))
        self.assertTrue(self.hidden(20, 20))
        self.assertFalse(self.hidden(35, 40))
        self.assertTrue(reveal(self.w, QPointF(20, 20)))
        self.assertFalse(self.hidden(20, 20))

    def test_automatic_room(self):
        pix = QPixmap(300, 200)
        pix.fill(Qt.white)
        p = QPainter(pix)
        for rect in ((20, 20, 150, 6), (20, 140, 150, 6),
                     (20, 20, 6, 120), (164, 20, 6, 120)):
            p.fillRect(*rect, Qt.black)
        p.end()
        asset = Asset("test", "test.png", 300, 200)
        asset.walls = detect_walls(pix, 40)
        self.assertEqual(len(asset.walls), 4)
        asset.grid.limited = True
        asset.grid.seeds = [[80, 80]]
        self.assertTrue(grid_clip(asset).contains(QPointF(80, 80)))
        self.assertFalse(grid_clip(asset).contains(QPointF(220, 80)))

    def test_detection_and_editor(self):
        pix = QPixmap(200, 100)
        pix.fill(Qt.white)
        p = QPainter(pix)
        p.fillRect(98, 0, 4, 100, Qt.black)
        p.fillRect(0, 50, 200, 1, Qt.black)
        p.end()
        self.assertEqual(detect_walls(pix, 50), [[100, 0, 100, 100]])
        editor = AssetEditor(self.a, pix)
        editor.show()
        app.processEvents()
        editor._gesture("room", QPointF(10, 10), QPointF())
        editor.preview.repaint()
        self.assertTrue(editor.preview.clip.contains(QPointF(10, 10)))
        self.assertFalse(editor.preview.clip.contains(QPointF(120, 10)))
        editor._undo()
        editor.reject()
        self.assertFalse(self.a.grid.limited)
