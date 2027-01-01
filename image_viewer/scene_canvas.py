"""场景视口。图层以中心点定位，桌面迷雾在所有图层之上绘制。"""

import json

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QImageReader, QPainter, QPen, QPixmap

from .map_view import MapView, paint_grid
from .pdf_selector import FULL_DPI, PdfPageSelector
from .regions import contours, from_contours, grid_clip, layer_transform, rectangle, reveal
from .spell_effects import SPELL_MIME, draw_spell
from .spell_grid import spell_bounds, spell_path, spell_transform
from .workspace import Layer, Spell

ASSET_MIME = "application/x-winimagedisplay-asset"


def load_pixmap(path, page=-1):
    pix = PdfPageSelector.render_page(path, page) if page >= 0 else QPixmap(path)
    if pix is None or pix.isNull():
        return QPixmap()
    pix.setDevicePixelRatio(1)
    return pix


def asset_thumbnail(asset, edge):
    if not asset.ready:
        return QPixmap()
    path, page = asset.media
    if page >= 0:
        dpi = min(FULL_DPI, FULL_DPI * edge / max(asset.width, asset.height))
        return PdfPageSelector.render_page(path, page, dpi=dpi) or QPixmap()
    reader = QImageReader(path)
    size = QSize(asset.width, asset.height)
    if max(asset.width, asset.height) > edge:
        reader.setScaledSize(size.scaled(edge, edge, Qt.KeepAspectRatio))
    return QPixmap.fromImage(reader.read())


def layer_bounds(layer, asset):
    rect = QRectF(0, 0, asset.width, asset.height)
    return layer_transform(layer, asset).mapRect(rect)


def scene_bounds(scene, assets):
    bounds = QRectF()
    for layer in scene.layers:
        rect = (spell_bounds(scene, assets, layer) if layer.spell
                else layer_bounds(layer, assets[layer.asset_id]))
        bounds = bounds.united(rect)
    for rings in scene.fog:
        bounds = bounds.united(from_contours(rings).boundingRect())
    return bounds


def draw_scene(painter, scene, assets, images, clips, selected=-1):
    """主画布和管理器共用图层顺序、坐标变换、网格裁剪和迷雾。"""
    for layer in scene.layers:
        if layer.spell:
            painter.save()
            painter.setTransform(spell_transform(scene, assets, layer), True)
            draw_spell(painter, layer.spell, layer.rotation)
            painter.restore()
            continue
        asset = assets[layer.asset_id]
        pix = images[asset.id]
        painter.save()
        painter.setTransform(layer_transform(layer, asset), True)
        bounds = QRectF(0, 0, asset.width, asset.height)
        if pix.isNull():
            painter.fillRect(bounds, QColor("#472632"))
            painter.setPen(Qt.white)
            painter.drawText(bounds, Qt.AlignCenter, "源文件不可用")
        else:
            painter.drawPixmap(bounds, pix, QRectF(pix.rect()))
            if asset.grid.enabled:
                paint_grid(painter, asset, clips[asset.id])
        painter.restore()
    if selected >= 0:
        pen = QPen(QColor("#57e6ff"), 2, Qt.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        layer = scene.layers[selected]
        if layer.spell:
            painter.drawPath(spell_path(scene, assets, layer))
        else:
            painter.drawRect(layer_bounds(layer, assets[layer.asset_id]))
    for rings in scene.fog:
        painter.fillPath(from_contours(rings), Qt.black)


class SceneCanvas(MapView):
    changed = pyqtSignal()
    selection = pyqtSignal(int)
    files_dropped = pyqtSignal(list, QPointF)
    asset_dropped = pyqtSignal(str, QPointF)

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.images = {}
        self.clips = {}
        self.selected = -1
        self.presenting = False
        self.gesture.connect(self._gesture)
        self.moving.connect(self._move)
        self.setAcceptDrops(True)
        self.restore()

    @property
    def scene(self):
        return self.workspace.scene

    def restore(self):
        self.selected = -1
        self.locked = self.scene.locked
        self.center = QPointF(self.scene.center_x, self.scene.center_y)
        self.set_tool("move")
        self.refresh()

    def refresh(self):
        used = {layer.asset_id for layer in self.scene.layers if not layer.spell}
        self.images = {key: pix for key, pix in self.images.items() if key in used}
        self.clips.clear()
        for key in used:
            asset = self.workspace.assets[key]
            if key not in self.images:
                self.images[key] = load_pixmap(*asset.media)
            if asset.grid.enabled:
                self.clips[key] = grid_clip(asset)
        self.update()

    def store_view(self):
        self.scene.center_x, self.scene.center_y = self.center.x(), self.center.y()
        self.scene.locked = self.locked

    def bounds(self, layer):
        if layer.spell:
            return spell_path(self.scene, self.workspace.assets, layer).boundingRect()
        return layer_bounds(layer, self.workspace.assets[layer.asset_id])

    def select(self, index):
        self.selected = index
        self.selection.emit(index)
        self.update()

    def toggle_layer_lock(self):
        if self.locked or self.selected < 0:
            return
        layer = self.scene.layers[self.selected]
        if layer.spell and not layer.locked:
            # 固定当前实际显示的法术原点，拖动下方地图时不再随网格偏移。
            transform = spell_transform(self.scene, self.workspace.assets, layer)
            layer.x, layer.y = transform.dx(), transform.dy()
        layer.locked = not layer.locked
        self.changed.emit()

    def add_asset(self, key, point):
        if key not in self.workspace.assets or self.locked or not self.workspace.assets[key].ready:
            return
        self._append(Layer(key, point.x(), point.y()))

    def add_spell(self, spell, angle, point):
        if not self.locked:
            self._append(Layer("", point.x(), point.y(), angle, spell))

    def _append(self, layer):
        self.scene.layers.append(layer)
        self.refresh()
        self.selected = len(self.scene.layers) - 1
        self.changed.emit()

    def _begin_move(self, point):
        for i in reversed(range(len(self.scene.layers))):
            layer = self.scene.layers[i]
            if layer.locked:
                continue
            shape = spell_path(self.scene, self.workspace.assets, layer) if layer.spell else self.bounds(layer)
            if shape.contains(point):
                self.select(i)
                return True
        self.select(-1)
        return False

    def _move(self, delta):
        if self.locked or self.selected < 0:
            return
        item = self.scene.layers[self.selected]
        if not item.locked:
            item.x += delta.x()
            item.y += delta.y()

    def _gesture(self, mode, a, b):
        if mode == "move" and self.selected >= 0 and a != b:
            self.changed.emit()
        elif mode == "fog":
            rect = QRectF(a, b).normalized()
            if min(rect.width(), rect.height()) >= 3:
                self.scene.fog.append(contours(rectangle(rect)))
                self.changed.emit()
        elif mode == "reveal" and (a - b).manhattanLength() < 7:
            if reveal(self.workspace, a):
                self.changed.emit()

    def paint_map(self, painter):
        if not self.scene.layers and not self.scene.fog and not self.presenting:
            painter.save()
            painter.resetTransform()
            painter.setPen(QColor("#cdd8e6"))
            painter.drawText(self.rect(), Qt.AlignCenter, "导入地图后，将素材拖到这里\n\n也可以直接拖入图片或 PDF")
            painter.restore()
        selected = self.selected if not self.presenting and not self.locked and self.tool == "move" else -1
        draw_scene(painter, self.scene, self.workspace.assets, self.images, self.clips, selected)

    def dragEnterEvent(self, event):
        data = event.mimeData()
        if not self.locked and (data.hasFormat(ASSET_MIME) or data.hasFormat(SPELL_MIME) or data.hasUrls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.locked:
            return
        data = event.mimeData()
        point = self.to_model(event.pos())
        if data.hasFormat(ASSET_MIME):
            self.asset_dropped.emit(bytes(data.data(ASSET_MIME)).decode("ascii", "ignore"), point)
        elif data.hasFormat(SPELL_MIME):
            try:
                params, angle = json.loads(bytes(data.data(SPELL_MIME)))
                spell = Spell(**params)
                if not isinstance(angle, int) or not 0 <= angle < 360:
                    return
            except (TypeError, ValueError):
                return
            self.add_spell(spell, angle, point)
        elif data.hasUrls():
            self.files_dropped.emit([url.toLocalFile() for url in data.urls() if url.isLocalFile()], point)
        event.acceptProposedAction()
