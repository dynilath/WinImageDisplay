"""素材库及文件导入。库中只保留缩略图，当前场景按需加载原图。"""

from pathlib import Path

from PyQt5.QtCore import QMimeData, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QIcon, QImageReader, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from .asset_editor import AssetEditor
from .pdf_selector import PdfPageSelector
from .scene_canvas import ASSET_MIME, load_pixmap
from .workspace import Asset


class AssetList(QListWidget):
    def mimeData(self, items):
        data = QMimeData()
        if items:
            data.setData(ASSET_MIME, items[0].data(Qt.UserRole).encode("ascii"))
        return data

    def supportedDropActions(self):
        return Qt.CopyAction


class AssetLibrary(QWidget):
    changed = pyqtSignal()
    place = pyqtSignal(str)

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        layout = QVBoxLayout(self)
        add = QPushButton("＋  导入图片 / PDF")
        add.setObjectName("import")
        add.clicked.connect(self.choose)
        layout.addWidget(add)
        self.items = AssetList()
        self.items.setIconSize(QSize(56, 48))
        self.items.setSpacing(2)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.ElideRight)
        self.items.setDragDropMode(QAbstractItemView.DragOnly)
        self.items.setDefaultDropAction(Qt.CopyAction)
        self.items.itemDoubleClicked.connect(lambda _: self.edit())
        layout.addWidget(self.items)
        row = QHBoxLayout()
        layout.addLayout(row)
        for title, callback in [("放入场景", self._place), ("配置", self.edit), ("移除", self.remove)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        for asset in workspace.assets.values():
            self._add_item(asset)
        if self.items.count():
            self.items.setCurrentRow(0)

    def _add_item(self, asset, pix=None):
        if pix is None:
            if asset.page >= 0:
                pix = PdfPageSelector.render_page(asset.path, asset.page, dpi=15)
            else:
                reader = QImageReader(asset.path)
                reader.setScaledSize(reader.size().scaled(100, 80, Qt.KeepAspectRatio))
                pix = QPixmap.fromImage(reader.read())
        item = QListWidgetItem()
        if pix and not pix.isNull():
            item.setIcon(QIcon(pix.scaled(100, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        self._label(item, asset)
        self.items.addItem(item)
        return item

    def _label(self, item, asset):
        item.setData(Qt.UserRole, asset.id)
        item.setText(f"{asset.name}\n{asset.cell_px:g} px = {asset.cell_mm:g} mm")
        item.setToolTip(f"{asset.path}\n双击配置标尺、墙壁与网格，拖到右侧放置")

    def _place(self):
        if self.items.currentItem():
            self.place.emit(self.items.currentItem().data(Qt.UserRole))

    def choose(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "导入地图", "", "图像和 PDF (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp *.pdf)")
        for path in paths:
            self.import_file(path)

    def import_file(self, path, page=None, mm_per_px=0):
        file = Path(path)
        if not file.is_file():
            QMessageBox.warning(self, "导入失败", f"找不到文件\n{path}")
            return
        if file.suffix.lower() == ".pdf" and (page is None or page < 0):
            selector = PdfPageSelector(path, self)
            if not selector.exec_():
                return
            page = selector.selected_page
            pix = selector.selected_pixmap
        else:
            page = -1 if page is None else page
            pix = load_pixmap(path, page)
        if pix is None or pix.isNull():
            QMessageBox.warning(self, "导入失败", f"无法读取\n{path}")
            return
        name = file.stem + (f" · 第 {page+1} 页" if page >= 0 else "")
        asset = Asset(name, str(file.resolve()), pix.width(), pix.height(), page)
        if mm_per_px > 0:
            asset.cell_px = asset.cell_mm / mm_per_px
        self.workspace.assets[asset.id] = asset
        self.items.setCurrentItem(self._add_item(asset, pix))
        self.changed.emit()
        return asset.id

    def edit(self):
        item = self.items.currentItem()
        if not item:
            return
        key = item.data(Qt.UserRole)
        asset = self.workspace.assets[key]
        pix = load_pixmap(asset.path, asset.page)
        if pix.isNull() or (pix.width(), pix.height()) != (asset.width, asset.height):
            QMessageBox.warning(self, "无法编辑", f"原图缺失或尺寸已变化，请恢复原文件\n{asset.path}")
            return
        dialog = AssetEditor(asset, pix, self)
        if dialog.exec_():
            self.workspace.assets[key] = dialog.asset
            self._label(item, dialog.asset)
            self.changed.emit()
        dialog.deleteLater()

    def remove(self):
        item = self.items.currentItem()
        if not item:
            return
        key = item.data(Qt.UserRole)
        for scene in self.workspace.scenes:
            if any(layer.asset_id == key for layer in scene.layers):
                QMessageBox.information(self, "素材正在使用", f"请先移除场景「{scene.name}」中的对应图层。")
                return
        if QMessageBox.question(self, "移除素材", "从素材库移除？原文件会保留。") == QMessageBox.Yes:
            del self.workspace.assets[key]
            self.items.takeItem(self.items.currentRow())
            self.changed.emit()
