"""场景管理器。预览按整幅场景绘制，不切换正在展示的地图。"""

from collections import deque
from copy import deepcopy

from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QStyle, QStyledItemDelegate, QVBoxLayout,
)

from .regions import grid_clip
from .scene_canvas import asset_thumbnail, draw_scene, scene_bounds
from .workspace import Scene, new_id


def scene_thumbnail(scene, assets, images, clips):
    size = QSize(480, 270)
    pixmap = QPixmap(size)
    pixmap.fill(QColor("#18212d"))
    bounds = scene_bounds(scene, assets)
    if bounds.isEmpty():
        return pixmap
    for layer in scene.layers:
        if layer.spell:
            continue
        key = layer.asset_id
        asset = assets[key]
        if key not in images:
            images[key] = asset_thumbnail(asset, size.width())
        if asset.grid.enabled and key not in clips:
            clips[key] = grid_clip(asset)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        scale = min(size.width() / bounds.width(), size.height() / bounds.height())
        painter.translate(size.width()/2, size.height()/2)
        painter.scale(scale, scale)
        painter.translate(-bounds.center())
        draw_scene(painter, scene, assets, images, clips)
    finally:
        painter.end()
    return pixmap


class SceneCard(QStyledItemDelegate):
    def __init__(self, manager):
        super().__init__(manager)
        self.manager = manager

    def sizeHint(self, option, index):
        return QSize(264, 216)

    def paint(self, painter, option, index):
        manager = self.manager
        scene = manager.workspace.scenes[index.row()]
        selected = option.state & QStyle.State_Selected
        card = option.rect.adjusted(6, 6, -6, -6)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setBrush(QColor("#f0f8ff" if selected else "#ffffff"))
        painter.setPen(QPen(QColor("#11679e" if selected else "#d8e1eb"), 2 if selected else 1))
        painter.drawRoundedRect(card, 9, 9)
        preview = card.adjusted(6, 6, -6, -63)
        pix = manager.previews.get(scene.id)
        if pix:
            painter.drawPixmap(preview, pix)
        else:
            painter.fillRect(preview, QColor("#18212d"))
        if not pix or (not scene.layers and not scene.fog):
            painter.setPen(QColor("#bbccde"))
            painter.drawText(preview, Qt.AlignCenter, "空场景" if pix else "正在生成预览…")
        text = card.adjusted(13, 144, -13, -32)
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#173852"))
        painter.drawText(text, Qt.AlignLeft | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(scene.name, Qt.ElideRight, text.width()))
        painter.setFont(option.font)
        painter.setPen(QColor("#526b81"))
        info = f"{len(scene.layers)} 个图层"
        if scene.fog:
            info += "  ·  有迷雾"
        if scene.locked:
            info += "  ·  已锁定"
        text.translate(0, 24)
        painter.drawText(text, Qt.AlignLeft | Qt.AlignVCenter, info)
        if scene is manager.workspace.scene:
            painter.setPen(QColor("#08669e"))
            painter.drawText(text, Qt.AlignRight | Qt.AlignVCenter, "当前场景")
        painter.restore()


class SceneManager(QDialog):
    changed = pyqtSignal()

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.setWindowTitle("场景管理")
        self.resize(868, 603)
        self.setMinimumSize(624, 420)
        self.setStyleSheet("""
            QDialog { background: #f4f7fa; }
            QLabel { color: #183448; }
            QListWidget { border: none; background: transparent; outline: none; }
            QPushButton, QLineEdit { color: #183448; background: white; padding: 7px 13px;
                border: 1px solid #cbd7e3; border-radius: 5px; }
            QPushButton:hover { background: #e1eff9; }
            QPushButton#open { color: white; background: #11679e; }
            QPushButton#open:hover { background: #09578a; }
            QPushButton#remove { color: #b13030; }
            QPushButton:disabled { color: #94a3b1; }
        """)
        self.workspace = workspace
        self.previews = {}
        self.images = {}
        self.clips = {}
        self.queue = deque()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._preview_next)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(21, 20, 21, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 19px; font-weight: bold")
        top.addWidget(self.title)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索场景名称")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(202)
        top.addWidget(self.search)
        self.cards = QListWidget()
        self.cards.setViewMode(QListView.IconMode)
        self.cards.setMovement(QListView.Static)
        self.cards.setResizeMode(QListView.Adjust)
        self.cards.setSelectionMode(QAbstractItemView.SingleSelection)
        self.cards.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.cards.setGridSize(QSize(264, 216))
        self.cards.setItemDelegate(SceneCard(self))
        layout.addWidget(self.cards, 1)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)

        def button(row, text, callback):
            btn = QPushButton(text)
            btn.setAutoDefault(False)
            btn.clicked.connect(callback)
            row.addWidget(btn)
            return btn

        button(top, "＋ 新建场景", self._create)
        self.rename = button(bottom, "重命名", self._rename)
        self.duplicate = button(bottom, "复制场景", self._duplicate)
        self.remove = button(bottom, "删除", self._delete)
        self.remove.setObjectName("remove")
        bottom.addStretch()
        button(bottom, "关闭", self.reject)
        self.open = button(bottom, "打开场景", self.accept)
        self.open.setObjectName("open")
        self.open.setDefault(True)
        self.cards.itemDoubleClicked.connect(lambda _: self.accept())
        self.cards.currentRowChanged.connect(self._selection)
        self.search.textChanged.connect(self._filter)
        self._refresh(workspace.active)

    def _refresh(self, row):
        self.cards.clear()
        self.search.clear()
        for scene in self.workspace.scenes:
            item = QListWidgetItem(scene.name)
            item.setToolTip(scene.name)
            self.cards.addItem(item)
        self._filter()
        self.cards.setCurrentRow(row)
        self.cards.scrollToItem(self.cards.item(row))

    def _filter(self):
        term = self.search.text().strip().casefold()
        self.queue.clear()
        rows = []
        for i in range(self.cards.count()):
            scene = self.workspace.scenes[i]
            show = term in scene.name.casefold()
            self.cards.item(i).setHidden(not show)
            if show:
                rows.append(i)
                if scene.id not in self.previews:
                    self.queue.append(scene)
        if self.cards.currentRow() not in rows:
            self.cards.setCurrentRow(rows[0] if rows else -1)
        self._selection(self.cards.currentRow())
        self.title.setText(f"场景管理  ·  {len(rows)}" if rows else "没有匹配的场景")
        self.timer.start(0)

    def _preview_next(self):
        if not self.queue:
            self.timer.stop()
            return
        scene = self.queue.popleft()
        self.previews[scene.id] = scene_thumbnail(scene, self.workspace.assets, self.images, self.clips)
        self.cards.viewport().update()

    def _selection(self, row):
        for button in (self.rename, self.duplicate, self.remove, self.open):
            button.setEnabled(row >= 0)

    def _create(self):
        name, ok = QInputDialog.getText(self, "新建场景", "场景名称",
                                        text=f"场景 {len(self.workspace.scenes) + 1}")
        if ok and name.strip():
            self.workspace.scenes.append(Scene(name.strip()))
            self._refresh(len(self.workspace.scenes) - 1)
            self.accept()

    def _rename(self):
        row = self.cards.currentRow()
        scene = self.workspace.scenes[row]
        name, ok = QInputDialog.getText(self, "重命名", "场景名称", text=scene.name)
        if ok and name.strip():
            scene.name = name.strip()
            self._refresh(row)
            self.changed.emit()

    def _duplicate(self):
        copy = deepcopy(self.workspace.scenes[self.cards.currentRow()])
        copy.id = new_id()
        copy.name += " 副本"
        self.workspace.scenes.append(copy)
        self._refresh(len(self.workspace.scenes) - 1)
        self.changed.emit()

    def _delete(self):
        w = self.workspace
        row = self.cards.currentRow()
        if QMessageBox.question(self, "删除场景", f"删除「{w.scenes[row].name}」及其探索进度？素材会保留。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.previews.pop(w.scenes.pop(row).id, None)
        if not w.scenes:
            w.scenes.append(Scene())
        if row < w.active:
            w.active -= 1
        w.active = min(w.active, len(w.scenes) - 1)
        self._refresh(w.active)
        self.changed.emit()

    def accept(self):
        if self.cards.currentRow() >= 0:
            super().accept()
