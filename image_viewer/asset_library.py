"""素材库及文件导入。图库保留独立图像，当前场景按需读取。"""

from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QIcon, QImage, QKeySequence, QPixmap
from PyQt5.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout,
    QMessageBox, QPushButton, QShortcut, QStyle, QVBoxLayout, QWidget,
)

from .asset_editor import AssetEditor
from .asset_files import derive_asset, store_image
from .calibration_wizard import calibrate
from .pdf_selector import PdfPageSelector
from .asset_tree import AssetTree
from .scene_canvas import ASSET_MIME, asset_thumbnail, load_pixmap
from .workspace import Asset


class AssetLibrary(QWidget):
    changed = pyqtSignal()
    calibrated = pyqtSignal(str)
    place = pyqtSignal(str)
    open_single = pyqtSignal(str)
    new_single = pyqtSignal()
    message = pyqtSignal(str)

    def __init__(self, workspace, directory):
        super().__init__()
        self.workspace = workspace
        self.directory = directory / "assets"
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        add = QPushButton("＋  导入图片 / PDF")
        add.setObjectName("import")
        add.clicked.connect(self.choose)
        actions.addWidget(add, 1)
        paste = QPushButton("粘贴")
        paste.setToolTip("从剪贴板导入图片或文件 (Ctrl+V)")
        paste.clicked.connect(self.paste)
        actions.addWidget(paste)
        self.editors = {}
        self.items = AssetTree(workspace)
        shortcut = QShortcut(QKeySequence("Ctrl+K"), self.items)
        shortcut.setContext(Qt.WidgetShortcut)
        shortcut.activated.connect(lambda: self.calibrate(self.items.key()))
        self.items.changed.connect(self._tree_changed)
        self.items.duplicate.connect(self.duplicate)
        self.items.split.connect(self.split)
        self.items.message.connect(self.message)
        self.items.itemDoubleClicked.connect(lambda _: self.edit())
        folders = QHBoxLayout()
        layout.addLayout(folders)
        for title, callback in [("新建分组", lambda: self.items.create_folder()),
                                ("展开", self.items.expandAll), ("折叠", self.items.collapseAll)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            folders.addWidget(button)
        layout.addWidget(self.items)
        row = QHBoxLayout()
        layout.addLayout(row)
        for title, callback in [("放入场景", self._place), ("配置", self.edit), ("移除", self.remove)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        single = QHBoxLayout()
        layout.addLayout(single)
        for title, callback in [("单图打开", self._open_single), ("新建单图窗口", self.new_single)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            single.addWidget(button)
        self.archive_errors = []
        for asset in workspace.assets.values():
            asset.bind(self.directory)
            if asset.ready and not asset.snapshot.is_file() and Path(asset.path).is_file():
                try:
                    store_image(self.directory, asset, load_pixmap(asset.path, asset.page))
                except OSError as exc:
                    self.archive_errors.append(f"{asset.name} · {exc}")
            self._label(self.items.file(asset), asset)

    def _tree_changed(self):
        for key, editor in self.editors.items():
            editor.sync_external(self.workspace.assets[key])
        self.changed.emit()

    def _label(self, item, asset, pix=None):
        if pix is None:
            pix = asset_thumbnail(asset, 112)
        if not pix.isNull():
            item.setIcon(0, QIcon(pix.scaled(100, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        else:
            item.setIcon(0, self.style().standardIcon(QStyle.SP_FileIcon))
        details = (f"已校准 · 原格 {5*asset.grid.divisions} 尺" if asset.calibration
                   else "未校准 · 双击配置")
        if asset.needs_page and Path(asset.path).is_file():
            details = "待选页 · 双击选择 PDF 页面"
        elif pix.isNull():
            details = "源文件不可用 · 双击重新定位"
        item.setText(0, f"{asset.name}\n{details}")
        view = f"\n单图缩放 {asset.view.scale:.1%} · 旋转 {asset.view.rotation:g}°" if asset.view else ""
        stored = "已在素材库保存" if asset.snapshot and asset.snapshot.is_file() else "尚未保存图像副本"
        item.setToolTip(0, f"{asset.name}\n{asset.path}{view}\n{stored}\n双击配置，右键复制或拆分")

    def update_asset(self, asset, pix=None, select=True):
        self.workspace.assets[asset.id] = asset
        item = self.items.file(asset)
        self._label(item, asset, pix)
        if select:
            self.items.setCurrentItem(item)
            self.items.scrollToItem(item)
        if asset.id in self.editors:
            self.editors[asset.id].sync_external(asset)
        self.changed.emit()

    def archive(self, asset, image):
        try:
            store_image(self.directory, asset, image)
            return True
        except OSError as exc:
            QMessageBox.warning(self, "无法保存素材图像", f"{asset.name}\n{exc}")
            return False

    def resolve(self, key):
        """兼容尚未选页的旧记录和缺失的旧源文件。"""
        asset = self.workspace.assets.get(key)
        if not asset:
            return False
        if asset.ready and asset.snapshot and asset.snapshot.is_file():
            return True
        path, page = asset.path, asset.page
        if not Path(path).is_file():
            path, _ = QFileDialog.getOpenFileName(self, f"重新定位 · {asset.name}", "",
                                                  "PDF (*.pdf)" if path.lower().endswith(".pdf")
                                                  else "图片 (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
            if not path:
                return False
        if path.lower().endswith(".pdf") and page < 0:
            choice = PdfPageSelector.choose(path, self)
            if not choice:
                return False
            selected, pix = choice
            path, page = selected.path, selected.page
        else:
            pix = load_pixmap(path, page)
        if pix is None or pix.isNull() or (asset.ready and (pix.width(), pix.height()) != (asset.width, asset.height)):
            QMessageBox.warning(self, "无法定位", "文件不可读或尺寸与原图不符，请选择原文件。")
            return False
        previous = asset.path, asset.page, asset.width, asset.height
        asset.path, asset.page, asset.width, asset.height = path, page, pix.width(), pix.height()
        if not self.archive(asset, pix):
            asset.path, asset.page, asset.width, asset.height = previous
            return False
        self.update_asset(asset, pix)
        return True

    def _open_single(self):
        if self.items.key():
            self.open_single.emit(self.items.key())

    def _place(self):
        if self.items.key():
            self.place.emit(self.items.key())

    def choose(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "导入地图", "", "图像和 PDF (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp *.pdf)")
        for path in paths:
            self.import_file(path)

    @staticmethod
    def _paths(data):
        return [url.toLocalFile() for url in data.urls() if url.isLocalFile()
                and Path(url.toLocalFile()).suffix.lower() in
                (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".pdf")]

    def paste(self):
        if not self.import_mime(QApplication.clipboard().mimeData()):
            self.message.emit("请先复制图片、截图或本地图片文件。")

    @staticmethod
    def _image_formats(data):
        return [fmt for fmt in data.formats() if fmt.startswith("image/")]

    def dragEnterEvent(self, event):
        data = event.mimeData()
        if not data.hasFormat(ASSET_MIME) and (data.hasImage() or self._paths(data) or self._image_formats(data)):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self, event):
        viewport = self.items.viewport()
        pos = viewport.mapFrom(self, event.pos())
        if viewport.rect().contains(pos):
            self.items.setCurrentItem(self.items.itemAt(pos))
        if self.import_mime(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def import_mime(self, data):
        if data is None or data.hasFormat(ASSET_MIME):
            return False
        paths = self._paths(data)
        if paths:
            for path in paths:
                self.import_file(path)
            return True
        image = data.imageData() if data.hasImage() else None
        if isinstance(image, QPixmap):
            image = image.toImage()
        if not isinstance(image, QImage) or image.isNull():
            for fmt in self._image_formats(data):
                image = QImage.fromData(data.data(fmt))
                if not image.isNull():
                    break
            else:
                return False
        asset = Asset(datetime.now().strftime("图片 %Y-%m-%d %H.%M.%S"), "",
                      image.width(), image.height(), group=list(self.items.path(self.items.currentItem())))
        if not self.archive(asset, image):
            return False
        self.update_asset(asset, QPixmap.fromImage(image))
        return True

    def import_file(self, path, page=None):
        file = Path(path)
        if not file.is_file():
            QMessageBox.warning(self, "导入失败", f"找不到文件\n{path}")
            return
        pdf = file.suffix.lower() == ".pdf"
        if pdf and (page is None or page < 0):
            choice = PdfPageSelector.choose(file, self)
            if not choice:
                return
            asset, pix = choice
        else:
            page = page if pdf else -1
            pix = load_pixmap(str(file), page)
            if pix is None or pix.isNull():
                QMessageBox.warning(self, "导入失败", f"无法读取\n{path}")
                return
            name = file.stem + (f" · 第 {page+1} 页" if pdf else "")
            asset = Asset(name, str(file.resolve()), pix.width(), pix.height(), page)
        asset.group = list(self.items.path(self.items.currentItem()))
        if not self.archive(asset, pix):
            return
        self.update_asset(asset, pix)
        return asset.id

    def _derive(self, source, pix, area=None, name=""):
        if area is not None:
            area = area.intersected(pix.rect())
            if area.isEmpty():
                return
            pix = pix.copy(area)
        if not name:
            prefix = f"{source.name} · " + ("拆分" if area is not None else "副本")
            names = {a.name for a in self.workspace.assets.values() if a.group == source.group}
            index = 1
            while f"{prefix} {index}" in names:
                index += 1
            name = f"{prefix} {index}"
        asset = derive_asset(source, name, area)
        if not self.archive(asset, pix):
            return
        self.update_asset(asset, pix)
        self.message.emit(f"已新建素材「{asset.name}」")
        return asset

    def duplicate(self):
        source = self._editable(self.items.key())
        if source:
            return self._derive(*source)

    def split(self):
        editor = self.edit()
        if editor:
            editor.start_crop()
        return editor

    def _derive_draft(self, editor, source, area, name):
        asset = self._derive(source, editor.preview.pixmap, area, name)
        if asset:
            editor.derived_name.clear()
            editor.hint.setText(f"已新建「{asset.name}」。原素材未改变，可以继续框选拆分。")

    def _editable(self, key):
        if not self.resolve(key):
            return
        asset = self.workspace.assets[key]
        pix = load_pixmap(*asset.media)
        if pix.isNull() or (pix.width(), pix.height()) != (asset.width, asset.height):
            QMessageBox.warning(self, "无法编辑", f"原图缺失或尺寸已变化，请恢复原文件\n{asset.path}")
            return
        return asset, pix

    def calibrate(self, key):
        source = self._editable(key)
        if not source:
            return
        asset, pix = source
        result = calibrate(pix, asset, self.window())
        if result is not None:
            asset.apply_calibration(result)
            self.update_asset(asset, pix)
            self.calibrated.emit(key)

    def edit(self):
        key = self.items.key()
        if not key:
            return
        if key in self.editors:
            editor = self.editors[key]
            if editor.isMinimized():
                editor.showNormal()
            editor.raise_()
            editor.activateWindow()
            return editor
        source = self._editable(key)
        if not source:
            return
        asset, pix = source
        editor = AssetEditor(asset, pix)
        editor.setWindowFlags(Qt.Window)
        editor.setAttribute(Qt.WA_DeleteOnClose)
        self.editors[key] = editor
        editor.derive.connect(lambda source, area, name: self._derive_draft(editor, source, area, name))
        editor.finished.connect(lambda result: self._finish_edit(key, result))
        editor.show()
        return editor

    def _finish_edit(self, key, result):
        editor = self.editors.pop(key)
        current = self.workspace.assets.get(key)
        if result != QDialog.Accepted or current is None:
            return
        # 单图窗口的视角、文件树路径和外部校准可能已在编辑期间改变。
        draft = editor.asset
        calibrated = draft.calibration != current.calibration
        draft.view = current.view
        if not editor.group_path.isModified():
            draft.group = current.group
        self.update_asset(draft, editor.preview.pixmap, select=False)
        if calibrated:
            self.calibrated.emit(key)

    def close_editors(self):
        if any(editor.has_changes() for editor in self.editors.values()):
            if QMessageBox.question(self, "素材尚未保存", "放弃所有素材配置窗口中未保存的修改并退出？",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
        for editor in list(self.editors.values()):
            editor.reject()
        return True

    def remove(self):
        key = self.items.key()
        if not key:
            return
        if key in self.editors:
            self.message.emit("请先保存或关闭该素材的配置窗口。")
            return
        for scene in self.workspace.scenes:
            if any(layer.asset_id == key for layer in scene.layers):
                QMessageBox.information(self, "素材正在使用", f"请先移除场景「{scene.name}」中的对应图层。")
                return
        if QMessageBox.question(self, "移除素材", "从素材库移除？原文件会保留。") == QMessageBox.Yes:
            del self.workspace.assets[key]
            self.items.remove_file(key)
