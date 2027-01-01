import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtCore import QAbstractAnimation, QEvent, QPoint, QPointF, QRectF, Qt
from PyQt5.QtGui import QFont, QFontDatabase, QMouseEvent, QPainter, QPixmap, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QComboBox

from image_viewer.asset_editor import AssetEditor
from image_viewer.calibration_demo import CLOSE_UP, DURATION, RADIUS, STEP_TWO, Demonstration
from image_viewer.calibration_guide import CalibrationGuide
from image_viewer.calibration_wizard import CalibrationWizard
from image_viewer.regions import from_contours, layer_transform
from image_viewer.workspace import Asset, Calibration, Layer, Workspace

app = QApplication.instance() or QApplication([])


def drag(widget, start, end):
    QTest.mousePress(widget, Qt.LeftButton, pos=start)
    QTest.mouseRelease(widget, Qt.LeftButton, pos=end)
    app.processEvents()


class CalibrationTests(unittest.TestCase):
    def wizard(self, pitch=100, asset=None):
        if os.getenv("MAP_PREVIEW"):
            font = QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")
            if font >= 0:
                app.setFont(QFont(QFontDatabase.applicationFontFamilies(font)[0], 9))
        pix = QPixmap(pitch * 8, pitch * 6)
        pix.fill(Qt.white)
        painter = QPainter(pix)
        for x in range(0, pix.width(), pitch):
            painter.fillRect(x, 0, 2, pix.height(), Qt.black)
        for y in range(0, pix.height(), pitch):
            painter.fillRect(0, y, pix.width(), 2, Qt.black)
        painter.end()
        dialog = CalibrationWizard(pix, asset)
        self.addCleanup(dialog.close)
        dialog.show()
        app.processEvents()
        return dialog

    def test_different_resolutions_same_screen_diameter(self):
        for pitch, zoom in [(80, 2.0), (240, 0.5)]:
            with self.subTest(pitch=pitch):
                dialog = self.wizard(pitch)
                c = dialog.canvas
                c.scale = zoom
                center = c.rect().center()
                drag(c, center, center + QPoint(int(pitch * zoom), 0))
                self.assertAlmostEqual(c.material.length(), pitch)
                c.scale *= 2
                dialog.next.click()
                drag(c, QPoint(20, 20), QPoint(80, 100))
                self.assertAlmostEqual(c.diameter.length(), 100)
                dialog.next.click()
                a = Asset("map", "", 8 * pitch, 6 * pitch, calibration=dialog.calibration)
                transform = layer_transform(Layer(a.id, 23, 85, rotation=90), a)
                self.assertAlmostEqual(transform.mapRect(QRectF(0, 0, pitch, pitch)).width(), 100)

    def test_circle_during_drag_and_pixel_adjustment(self):
        dialog = self.wizard()
        c = dialog.canvas
        c.scale = 1.5
        start = c.transform().map(QPointF(300, 200)).toPoint()
        drag(c, start, start + QPoint(150, 0))
        dialog.next.click()
        a, b = QPoint(350, 220), QPoint(470, 220)
        QTest.mousePress(c, Qt.LeftButton, pos=a)
        app.sendEvent(c, QMouseEvent(QEvent.MouseMove, QPointF(b), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        image = c.grab().toImage()
        dpr = image.devicePixelRatio()
        rim = image.pixelColor(round(410 * dpr), round(160 * dpr))
        self.assertGreater(rim.red(), 200)
        self.assertLess(rim.blue(), 150)
        QTest.mouseRelease(c, Qt.LeftButton, pos=b)
        wheel = QWheelEvent(QPointF(b), QPointF(b), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        app.sendEvent(c, wheel)
        self.assertEqual(c.diameter.center(), QPointF(410, 220))
        self.assertAlmostEqual(c.diameter.length(), 121)
        self.assertAlmostEqual(c.material.length(), 100)
        if os.getenv("MAP_PREVIEW"):
            dialog.grab().save("build/calibration.png")
        dialog.next.click()
        self.assertAlmostEqual(Asset("原图", "", 800, 600, calibration=dialog.calibration).display_scale, 1.21)

    def test_wizard_always_previews_one_printed_cell_per_piece(self):
        asset = Asset("石厅", "", 1280, 960)
        asset.grid.divisions = 2
        asset.grid.enabled = True
        asset.grid.color = "#2465b5"
        asset.grid.opacity = 100
        dialog = self.wizard(160, asset)
        self.assertFalse(dialog.findChildren(QComboBox))
        self.assertNotIn("尺", dialog.hint.text())
        c = dialog.canvas
        c.scale = 1
        start = c.transform().map(QPointF(480, 320)).toPoint()
        drag(c, start, start + QPoint(160, 0))
        dialog.next.click()
        self.assertNotIn("尺", dialog.hint.text())
        drag(c, QPoint(390, 250), QPoint(490, 250))
        self.assertEqual(c.diameter.length(), 100)
        # 向左一整格应当是原图黑线，不能用次级网格的蓝色补线代替。
        image = c.grab().toImage()
        dpr = image.devicePixelRatio()
        self.assertTrue(any(image.pixelColor(round(290*dpr)+x, round(230*dpr)).blue() < 90
                            for x in range(-2, 4)))
        if os.getenv("MAP_PREVIEW"):
            dialog.grab().save("build/calibration-full-cell.png")
        dialog.next.click()
        self.assertEqual(dialog.calibration, Calibration(160, 100))
        asset.apply_calibration(dialog.calibration)
        self.assertEqual(asset.grid.divisions, 2)
        self.assertAlmostEqual(asset.cell_px * asset.display_scale, 200)
        self.assertAlmostEqual(asset.play_cell_px * asset.display_scale, 100)

    def test_back_redraw_cancel_and_tiny_lines(self):
        dialog = self.wizard()
        c = dialog.canvas
        drag(c, QPoint(200, 100), QPoint(201, 101))
        self.assertFalse(dialog.next.isEnabled())
        drag(c, QPoint(200, 200), QPoint(300, 200))
        dialog.next.click()
        drag(c, QPoint(50, 50), QPoint(51, 50))
        self.assertFalse(dialog.next.isEnabled())
        drag(c, QPoint(50, 50), QPoint(150, 50))
        dialog.back.click()
        self.assertTrue(c.diameter.isNull())
        self.assertFalse(c.material.isNull())
        drag(c, QPoint(250, 180), QPoint(350, 180))
        dialog.next.click()
        self.assertFalse(dialog.next.isEnabled())
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertIsNone(dialog.calibration)
        self.assertFalse(dialog.isVisible())

    def test_guide_from_editor_plays_both_steps_without_changing_draft(self):
        pix = QPixmap(800, 600)
        pix.fill(Qt.white)
        asset = Asset("示例", "", 800, 600)
        editor = AssetEditor(asset, pix)
        self.addCleanup(editor.reject)
        editor.show()
        editor.grid_size.setCurrentIndex(1)
        editor.help_button.click()
        app.processEvents()
        guide = editor.findChild(CalibrationGuide)
        self.assertTrue(guide.isVisible())
        self.assertIn("一格一枚棋子", guide.example.text())
        self.assertNotIn("尺", guide.caption.text())
        self.assertNotIn("2 × 2", guide.caption.text())
        self.assertTrue(guide.steps[0].isChecked())
        self.assertEqual(guide.animation.state(), QAbstractAnimation.Running)
        guide.play.click()
        self.assertEqual(guide.animation.state(), QAbstractAnimation.Paused)
        guide.slider.setValue(3100)
        self.assertEqual(guide.demo.position, 3100)
        guide.steps[1].click()
        self.assertEqual(guide.animation.state(), QAbstractAnimation.Running)
        self.assertEqual(guide.demo.position, STEP_TWO)
        self.assertNotIn("尺", guide.caption.text())
        guide.slider.setValue(DURATION)
        self.assertEqual(guide.play.text(), "重播")
        guide.play.click()
        self.assertTrue(guide.steps[0].isChecked())
        self.assertEqual(guide.animation.state(), QAbstractAnimation.Running)
        guide.close()
        self.assertTrue(editor.isVisible())
        self.assertEqual(editor.asset.grid.divisions, 2)
        self.assertEqual(asset.grid.divisions, 1)
        self.assertIsNone(editor.asset.calibration)

    def test_guide_preserves_wizard_measurements_and_current_step(self):
        dialog = self.wizard()
        c = dialog.canvas
        drag(c, QPoint(300, 200), QPoint(450, 200))
        dialog.next.click()
        drag(c, QPoint(200, 100), QPoint(270, 100))
        before = c.material, c.diameter, c.scale, c.center
        dialog.help_button.click()
        app.processEvents()
        guide = dialog.findChild(CalibrationGuide)
        self.assertIn("一格一枚棋子", guide.example.text())
        self.assertTrue(guide.steps[1].isChecked())
        self.assertGreaterEqual(guide.demo.position, STEP_TWO)
        guide.steps[0].click()
        self.assertTrue(guide.steps[0].isChecked())
        QTest.keyClick(guide, Qt.Key_Escape)
        app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(c.tool, "diameter")
        self.assertEqual((c.material, c.diameter, c.scale, c.center), before)
        self.assertIsNone(dialog.calibration)
        dialog.next.click()
        self.assertEqual(dialog.calibration, Calibration(before[0].length(), 70))

    def test_guide_renders_placement_and_alignment(self):
        guide = CalibrationGuide()
        self.addCleanup(guide.close)
        guide.show()
        app.processEvents()
        previous = None
        for name, time in (("material", 4200), ("placement", 9400), ("offset", 12100),
                           ("drag", 14600), ("wheel", 17200), ("aligned", DURATION)):
            guide.seek(time)
            self.assertNotIn("尺", guide.caption.text())
            frame = guide.demo.grab().toImage()
            self.assertFalse(frame.isNull())
            self.assertNotEqual(previous, frame)
            previous = frame
            if os.getenv("MAP_PREVIEW"):
                guide.grab().save(f"build/guide-{name}.png")

    def test_guide_curved_drags_and_tilted_diameter(self):
        demo = Demonstration()
        self.addCleanup(demo.close)

        def reference_at(ms):
            demo.position = ms
            with patch("image_viewer.calibration_demo.draw_reference") as draw:
                demo.grab()
                return draw.call_args.args[1]

        # 拖动途中的指针明显偏离最终连线，松开时仍量到完整一格。
        material = reference_at(3700)
        self.assertAlmostEqual(material.length(), demo.pitch)
        self.assertAlmostEqual(material.dy(), 0)
        self.assertGreater(abs(reference_at(2450).y2() - material.center().y()), 10)

        diameter = reference_at(STEP_TWO + 10100)
        self.assertGreater(abs(reference_at(STEP_TWO + 8725).y2() - diameter.center().y()), 10)
        self.assertGreater(abs(diameter.dy()), 0)
        self.assertLess(abs(diameter.dy()), abs(diameter.dx()))
        adjusted = reference_at(DURATION)
        self.assertEqual(diameter.center(), QPointF())
        self.assertEqual(adjusted.center(), diameter.center())
        self.assertAlmostEqual(adjusted.angle(), diameter.angle())
        self.assertAlmostEqual(adjusted.length(), 2 * RADIUS * CLOSE_UP)

    def test_edit_grid_preserves_physical_piece_size(self):
        pix = QPixmap(800, 600)
        pix.fill(Qt.white)
        asset = Asset("test", "", 800, 600, cell_px=150)
        editor = AssetEditor(asset, pix)
        self.addCleanup(editor.reject)
        editor.grid_size.setCurrentIndex(1)
        with patch("image_viewer.asset_editor.calibrate", return_value=Calibration(150, 120)):
            editor.calibrate_button.click()
        self.assertEqual(editor.preview.scale, 1.6)
        self.assertEqual(editor.asset.cell_px, 150)
        editor._gesture("ruler", QPointF(10, 20), QPointF(130, 20))
        self.assertEqual(editor.asset.cell_px, 120)
        self.assertEqual(editor.asset.display_scale, 2)
        self.assertEqual(editor.asset.play_cell_px * editor.asset.display_scale, 120)
        with patch("image_viewer.asset_editor.calibrate", return_value=None):
            editor.calibrate_button.click()
        self.assertEqual(editor.asset.display_scale, 2)
        editor.reject()
        self.assertIsNone(asset.calibration)

    def test_switch_grid_size_reuses_measurements_in_both_tabs(self):
        pix = QPixmap(800, 600)
        pix.fill(Qt.white)
        asset = Asset("顶层", "", 800, 600)
        asset.grid.origin_x, asset.grid.origin_y = 8.3571, 12.1957
        editor = AssetEditor(asset, pix)
        self.addCleanup(editor.reject)
        measured = Calibration(150.123456, 90)
        with patch("image_viewer.asset_editor.calibrate", return_value=measured) as calibrate:
            editor.calibrate_button.click()
            for box, n in ((editor.grid_size, 2), (editor.divisions, 3), (editor.grid_size, 1)):
                box.setCurrentIndex(n - 1)
                self.assertEqual(editor.grid_size.currentData(), n)
                self.assertEqual(editor.divisions.currentData(), n)
                self.assertEqual(editor.enabled.isChecked(), n > 1)
                self.assertEqual(editor.asset.calibration, measured)
                self.assertEqual(editor.asset.cell_px, measured.image_px)
                self.assertEqual(editor.asset.grid.origin_x, asset.grid.origin_x)
                self.assertEqual(editor.asset.grid.origin_y, asset.grid.origin_y)
                self.assertAlmostEqual(editor.preview.scale * editor.asset.cell_px, n * 90)
                self.assertAlmostEqual(editor.asset.play_cell_px * editor.asset.display_scale, 90)
                self.assertIn(f"屏幕 {n * 90:.1f} px", editor.summary.text())
            calibrate.assert_called_once()

    def test_upgrade_keeps_layout_fog_and_single_calibration(self):
        old = dict(version=2, screen_dpi=101.6, active=0, assets={}, scenes=[dict(
            name="scene", layers=[dict(asset_id="a", x=20, y=10, rotation=90)],
            center_x=10, center_y=-20, zoom=0.5,
            fog=[[[[0, 0], [20, 0], [20, 30], [0, 30]]]])])
        for key in ("a", "b"):
            old["assets"][key] = dict(name=key, id=key, path="map.png", width=400, height=300,
                                      cell_px=80, cell_mm=25, grid=dict(origin_x=15),
                                      walls=[[0, 0, 50, 60]])
        old["assets"]["b"]["view"] = dict(screen_dpi=127, calibrated=True, scale=0.25)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "workspace.json"
            path.write_text(json.dumps(old), encoding="utf8")
            w = Workspace.load(path)
            self.assertEqual(w.version, 6)
            self.assertEqual(w.assets["a"].display_scale, 1.25)
            self.assertEqual(w.assets["b"].display_scale, 1.5625)
            self.assertEqual(w.assets["b"].view.scale, 0.25)
            self.assertEqual(w.assets["a"].walls, [[0, 0, 50, 60]])
            self.assertEqual(w.assets["a"].grid.origin_x, 15)
            self.assertEqual((w.scene.center_x, w.scene.center_y), (40, -80))
            self.assertFalse(hasattr(w.scene, "zoom"))
            self.assertEqual((w.scene.layers[0].x, w.scene.layers[0].y), (80, 40))
            self.assertEqual(from_contours(w.scene.fog[0]).boundingRect(), QRectF(0, 0, 80, 120))
            w.save(path)
            self.assertEqual(w, Workspace.load(path))
            self.assertEqual(json.loads((path.parent / "workspace.v2.json").read_text()), old)
