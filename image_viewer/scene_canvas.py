"""场景视口。图层以中心点定位，桌面迷雾在所有图层之上绘制。"""

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPen, QPixmap

from .map_view import MapView, paint_grid
from .pdf_selector import PdfPageSelector
from .regions import contours, from_contours, grid_clip, layer_transform, rectangle, reveal
from .workspace import Layer

ASSET_MIME = "application/x-winimagedisplay-asset"


def load_pixmap(path, page=-1):
    pix = PdfPageSelector.render_page(path, page) if page >= 0 else QPixmap(path)
    if pix is None or pix.isNull():
        return QPixmap()
    pix.setDevicePixelRatio(1)
    return pix


class SceneCanvas(MapView):
    changed = pyqtSignal()
    selection = pyqtSignal(int)
    measured = pyqtSignal(float)
    files_dropped = pyqtSignal(list, QPointF)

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

    @property
    def ppmm(self):
        return self.workspace.screen_dpi / 25.4

    def restore(self):
        self.selected = -1
        self.locked = self.scene.locked
        self.center = QPointF(self.scene.center_x, self.scene.center_y)
        self.scale = self.ppmm * self.scene.zoom
        self.set_tool("pan")
        self.refresh()

    def refresh(self):
        used = {layer.asset_id for layer in self.scene.layers}
        self.images = {key: pix for key, pix in self.images.items() if key in used}
        self.clips.clear()
        for key in used:
            asset = self.workspace.assets[key]
            if key not in self.images:
                self.images[key] = load_pixmap(asset.path, asset.page)
            if asset.grid.enabled:
                self.clips[key] = grid_clip(asset)
        self.update()

    def store_view(self):
        self.scene.center_x, self.scene.center_y = self.center.x(), self.center.y()
        self.scene.zoom = self.scale / self.ppmm
        self.scene.locked = self.locked

    def bounds(self, layer):
        asset = self.workspace.assets[layer.asset_id]
        rect = QRectF(0, 0, asset.width, asset.height)
        return layer_transform(layer, asset).mapRect(rect)

    def fit_scene(self):
        bounds = QRectF()
        for layer in self.scene.layers:
            bounds = bounds.united(self.bounds(layer))
        for rings in self.scene.fog:
            bounds = bounds.united(from_contours(rings).boundingRect())
        self.fit(bounds)

    def real_size(self):
        if not self.locked:
            self.scale = self.ppmm
            self.view_changed.emit()
            self.update()

    def select(self, index):
        self.selected = index
        self.selection.emit(index)
        self.update()

    def add_asset(self, key, point):
        if key not in self.workspace.assets or self.locked:
            return
        self.scene.layers.append(Layer(key, point.x(), point.y()))
        self.refresh()
        self.selected = len(self.scene.layers) - 1
        self.changed.emit()

    def _move(self, delta):
        if self.selected >= 0:
            item = self.scene.layers[self.selected]
            item.x += delta.x()
            item.y += delta.y()

    def _gesture(self, mode, a, b):
        if mode == "select":
            hit = next((i for i in reversed(range(len(self.scene.layers)))
                        if self.bounds(self.scene.layers[i]).contains(a)), -1)
            self.select(hit)
        elif mode == "move" and self.selected >= 0 and a != b:
            self.changed.emit()
        elif mode == "fog":
            rect = QRectF(a, b).normalized()
            if min(rect.width(), rect.height()) * self.scale >= 3:
                self.scene.fog.append(contours(rectangle(rect)))
                self.changed.emit()
        elif mode == "reveal" and (a - b).manhattanLength() * self.scale < 7:
            if reveal(self.workspace, a):
                self.changed.emit()
        elif mode == "screen":
            length = ((a.x()-b.x())**2 + (a.y()-b.y())**2)**0.5 * self.scale
            if length >= 10:
                self.measured.emit(length)

    def paint_map(self, painter):
        if not self.scene.layers and not self.scene.fog and not self.presenting:
            painter.save()
            painter.resetTransform()
            painter.setPen(QColor("#cdd8e6"))
            painter.drawText(self.rect(), Qt.AlignCenter, "导入地图后，将素材拖到这里\n\n也可以直接拖入图片或 PDF")
            painter.restore()
        for layer in self.scene.layers:
            asset = self.workspace.assets[layer.asset_id]
            pix = self.images[asset.id]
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
                    paint_grid(painter, asset, self.clips[asset.id])
            painter.restore()
        if not self.presenting and self.tool == "move" and self.selected >= 0:
            pen = QPen(QColor("#57e6ff"), 2, Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawRect(self.bounds(self.scene.layers[self.selected]))
        for rings in self.scene.fog:
            painter.fillPath(from_contours(rings), Qt.black)

    def dragEnterEvent(self, event):
        if not self.locked and (event.mimeData().hasFormat(ASSET_MIME) or event.mimeData().hasUrls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.locked:
            return
        data = event.mimeData()
        point = self.to_model(event.pos())
        if data.hasFormat(ASSET_MIME):
            self.add_asset(bytes(data.data(ASSET_MIME)).decode("ascii", "ignore"), point)
        elif data.hasUrls():
            self.files_dropped.emit([url.toLocalFile() for url in data.urls() if url.isLocalFile()], point)
        event.acceptProposedAction()
