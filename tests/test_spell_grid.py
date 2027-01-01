import os
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtCore import QPointF, QRectF
from PyQt5.QtWidgets import QApplication

from image_viewer.spell_grid import footprint, spell_path, spell_transform
from image_viewer.workspace import Asset, Calibration, Layer, Scene, Spell

app = QApplication.instance() or QApplication([])


class SpellGridTests(unittest.TestCase):
    def rows(self, shape, feet, angle, expected, left, top):
        _, region, _ = footprint(shape, feet, angle)
        self.assertEqual(region.boundingRect(), QRectF(left, top, len(expected[0]), len(expected)))
        result = []
        for y in range(len(expected)):
            result.append("".join("#" if region.contains(QPointF(left+x+0.5, top+y+0.5)) else "."
                                  for x in range(len(expected[0]))))
        self.assertEqual(result, expected)

    def test_radius_templates(self):
        self.rows("circle", 5, 0, ["##", "##"], -1, -1)
        self.rows("circle", 10, 0, [".##.", "####", "####", ".##."], -2, -2)
        self.rows("circle", 20, 0, ["...##...", ".######.", ".######.", "########",
                                     "########", ".######.", ".######.", "...##..."], -4, -4)
        smooth, region, _ = footprint("circle", 10, 45)
        self.assertTrue(smooth.contains(QPointF(1.2, 1.2)))
        self.assertFalse(region.contains(QPointF(1.2, 1.2)))
        self.assertFalse(smooth.contains(QPointF(1.95, 0.95)))
        self.assertTrue(region.contains(QPointF(1.95, 0.95)))

    def test_cone_templates(self):
        self.rows("cone", 15, 315, ["#..", "##.", "###"], 0.5, -3.5)
        self.rows("cone", 15, 270, ["###", "###", ".#."], -1.5, -3.5)
        self.rows("cone", 30, 315, ["#.....", "###...", "####..", "#####.", "#####.", "######"], 0.5, -6.5)
        self.rows("cone", 30, 270, ["...##...", ".######.", "########", ".######.", "..####..", "...##..."],
                  -3.5, -6.5)

    def test_line_templates(self):
        self.rows("line", 30, 270, ["#"] * 6, -0.5, -6.5)
        self.rows("line", 30, 285, [".#"] * 3 + ["#."] * 3, -0.5, -6.5)
        self.rows("line", 30, 300, ["..#", ".##", ".#.", "##.", "#.."], -0.5, -5.5)
        self.rows("line", 30, 315, ["...#", "..#.", ".#..", "#..."], -0.5, -4.5)
        self.rows("line", 30, 255, ["#."] * 3 + [".#"] * 3, -1.5, -6.5)
        self.rows("line", 30, 0, ["######"], 0.5, -0.5)

    def test_map_origin_rotation_and_subdivision(self):
        a = Asset("地图", "", 600, 400)
        a.grid.origin_x, a.grid.origin_y = 10, 20
        a.grid.enabled = True
        a.grid.divisions = 2
        layer = Layer("", 56, 28, 0, Spell("mist", 10))
        scene = Scene(layers=[Layer(a.id, 0, 0, 90), layer])
        assets = {a.id: a}

        def anchor():
            return spell_transform(scene, assets, layer).map(QPointF())

        self.assertEqual(anchor(), QPointF(80, 10))
        self.assertEqual(spell_path(scene, assets, layer).boundingRect().width(), 200)
        layer.x = 54
        self.assertEqual(anchor(), QPointF(30, 10))
        layer.spell = Spell("line", 30)
        self.assertEqual(anchor(), QPointF(55, 35))
        a.apply_calibration(Calibration(100, 75))
        self.assertEqual(spell_path(scene, assets, layer).boundingRect().width(), 450)
