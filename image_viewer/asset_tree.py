"""素材文件树。移动节点只调整库内路径，不移动原文件。"""

from PyQt5.QtCore import QMimeData, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QDrag, QIcon
from PyQt5.QtWidgets import (
    QAbstractItemView, QInputDialog, QMenu, QStyle, QTreeWidget, QTreeWidgetItem,
)

from .scene_canvas import ASSET_MIME

FOLDER_MIME = "application/x-winimagedisplay-folder"
PATH = Qt.UserRole + 1


class AssetTree(QTreeWidget):
    changed = pyqtSignal()
    message = pyqtSignal(str)
    duplicate = pyqtSignal()
    split = pyqtSignal()

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.folders = {}
        self.files = {}
        self.drag_item = None
        self.folder_icon = QIcon(self.style().standardIcon(QStyle.SP_DirIcon).pixmap(20, 20))
        self.setHeaderHidden(True)
        self.setIndentation(16)
        self.setIconSize(QSize(48, 40))
        self.setTextElideMode(Qt.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setAutoExpandDelay(450)
        self.setToolTip("可同时展开多个分组。拖动素材到分组或场景，拖到空白处移回根目录。")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        for folder in workspace.folders:
            self.folder(tuple(folder))

    def key(self):
        item = self.currentItem()
        return item.data(0, Qt.UserRole) if item else None

    def path(self, item):
        return tuple(item.data(0, PATH)) if item else ()

    def folder(self, path):
        if not path:
            return self.invisibleRootItem()
        if path not in self.folders:
            parent = self.folder(path[:-1])
            node = QTreeWidgetItem([path[-1]])
            node.setData(0, PATH, list(path))
            node.setToolTip(0, " / ".join(path))
            node.setIcon(0, self.folder_icon)
            node.setSizeHint(0, QSize(0, 30))
            index = 0
            while index < parent.childCount() and not parent.child(index).data(0, Qt.UserRole):
                index += 1
            parent.insertChild(index, node)
            node.setExpanded(True)
            self.folders[path] = node
        return self.folders[path]

    def file(self, asset):
        item = self.files.get(asset.id)
        path = tuple(asset.group)
        if item is None:
            item = self.files[asset.id] = QTreeWidgetItem()
            item.setData(0, Qt.UserRole, asset.id)
        elif self.path(item) == path:
            return item
        else:
            self._detach(item)
        item.setData(0, PATH, list(path))
        self.folder(path).addChild(item)
        return item

    def _detach(self, item):
        parent = item.parent() or self.invisibleRootItem()
        parent.takeChild(parent.indexOfChild(item))

    def remove_file(self, key):
        self._detach(self.files.pop(key))
        self.persist()

    def persist(self):
        self.workspace.folders = [list(path) for path in self.folders]
        self.changed.emit()

    def _name(self, parent, old=""):
        name, ok = QInputDialog.getText(self, "重命名分组" if old else "新建分组", "分组名称", text=old)
        name = name.strip()
        if not ok or not name or name == old:
            return
        if "/" in name or parent + (name,) in self.folders:
            self.message.emit("请使用不含 / 且同级不重复的分组名。")
            return
        return parent + (name,)

    def create_folder(self, parent=()):
        path = self._name(parent)
        if path:
            self.setCurrentItem(self.folder(path))
            self.scrollToItem(self.currentItem())
            self.persist()

    def _menu(self, point):
        item = self.itemAt(point)
        path = self.path(item)
        menu = QMenu(self)
        if item and item.data(0, Qt.UserRole):
            self.setCurrentItem(item)
            menu.addAction("复制为新素材", lambda: self.duplicate.emit())
            menu.addAction("框选拆分…", lambda: self.split.emit())
            menu.addSeparator()
        menu.addAction("新建顶层分组", lambda: self.create_folder())
        if path:
            menu.addAction("新建子分组", lambda: self.create_folder(path))
            if not item.data(0, Qt.UserRole):
                def rename():
                    target = self._name(path[:-1], path[-1])
                    if target:
                        self.move_folder(path, target)

                def remove():
                    self._detach(self.folders.pop(path))
                    self.persist()

                menu.addAction("重命名分组", rename)
                menu.addAction("移除空分组", remove).setEnabled(item.childCount() == 0)
            menu.addAction("移到根目录", lambda: self.move_item(item, ()))
        menu.addSeparator()
        menu.addAction("全部展开", self.expandAll)
        menu.addAction("全部折叠", self.collapseAll)
        menu.exec_(self.viewport().mapToGlobal(point))

    def move_folder(self, source, target):
        if source == target:
            return
        if target[:len(source)] == source or target in self.folders:
            self.message.emit("无法移动到自身、子分组或同名分组。")
            return
        node = self.folders[source]
        self._detach(node)
        node.setText(0, target[-1])
        self.folder(target[:-1]).insertChild(0, node)
        for path, child in list(self.folders.items()):
            if path[:len(source)] == source:
                new = target + path[len(source):]
                self.folders[new] = self.folders.pop(path)
                child.setData(0, PATH, list(new))
                child.setToolTip(0, " / ".join(new))
                child.setExpanded(True)
        for asset in self.workspace.assets.values():
            if tuple(asset.group[:len(source)]) == source:
                asset.group = list(target) + asset.group[len(source):]
                self.files[asset.id].setData(0, PATH, asset.group)
        self.setCurrentItem(node)
        self.scrollToItem(node)
        self.persist()

    def move_item(self, item, path):
        key = item.data(0, Qt.UserRole)
        source = self.path(item)
        if not key:
            self.move_folder(source, path + source[-1:])
        elif source != path:
            asset = self.workspace.assets[key]
            asset.group = list(path)
            self.setCurrentItem(self.file(asset))
            self.scrollToItem(item)
            self.persist()

    def mimeData(self, items):
        data = QMimeData()
        if items:
            key = items[0].data(0, Qt.UserRole)
            if key:
                data.setData(ASSET_MIME, key.encode("ascii"))
            else:
                data.setData(FOLDER_MIME, b"folder")
        return data

    def mimeTypes(self):
        return [ASSET_MIME, FOLDER_MIME]

    def startDrag(self, actions):
        # 由目标决定放入场景或调整分组，禁止 Qt 在拖出后删除源节点。
        if not self.currentItem():
            return
        self.drag_item = self.currentItem()
        drag = QDrag(self)
        drag.setMimeData(self.mimeData([self.drag_item]))
        drag.setPixmap(self.drag_item.icon(0).pixmap(48, 40))
        drag.exec_(Qt.CopyAction)
        self.drag_item = None
        drag.deleteLater()

    def dragEnterEvent(self, event):
        if event.source() is self:
            super().dragEnterEvent(event)
        else:
            event.ignore()  # 外部图片交给素材库导入。

    def dropEvent(self, event):
        if event.source() is self and self.drag_item:
            self.move_item(self.drag_item, self.path(self.itemAt(event.pos())))
            event.acceptProposedAction()
        else:
            event.ignore()
