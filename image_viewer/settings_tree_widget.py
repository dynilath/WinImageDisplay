"""地图管理控件：用 QTreeWidget 展示分组与设置项，支持快速恢复、拖放持久化。"""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTreeWidget,
    QTreeWidgetItem,
    QHeaderView,
    QMenu,
    QAction,
    QInputDialog,
    QMessageBox,
)

try:
    from qfluentwidgets import PushButton, PrimaryPushButton, FluentIcon as FIF
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False
    from PyQt5.QtWidgets import QPushButton as PushButton

    class FIF:
        ADD = None
        DELETE = None
        FOLDER = None
        EDIT = None

from .settings_manager import SettingsGroup, ViewSettings


# 树节点类型角色
ROLE_KIND = Qt.UserRole + 1
ROLE_GROUP = Qt.UserRole + 2
ROLE_ITEM = Qt.UserRole + 3
KIND_GROUP = "group"
KIND_ITEM = "item"


class _PersistTree(QTreeWidget):
    """支持拖放后自动持久化到 SettingsManager 的树控件。"""

    def __init__(self, sm, parent=None):
        super().__init__(parent)
        self._sm = sm
        self.setHeaderHidden(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setDragDropMode(QTreeWidget.InternalMove)
        self.setAlternatingRowColors(True)
        self.setColumnCount(1)

    def dropEvent(self, event):
        super().dropEvent(event)
        # 拖放后将树结构同步回数据模型并持久化
        self._sync_tree_to_model()
        self._sm.save()

    def _sync_tree_to_model(self):
        """从当前树结构重建 SettingsManager.root 的 groups/items。"""
        root = self._sm.root
        root.groups.clear()
        root.items.clear()
        self._collect_from_items(self.invisibleRootItem(), root)

    def _collect_from_items(self, parent_item, group: SettingsGroup):
        """递归将 QTreeWidgetItem 层级写回 SettingsGroup。"""
        for i in range(parent_item.childCount()):
            child = parent_item.child(i)
            kind = child.data(0, ROLE_KIND)
            if kind == KIND_GROUP:
                sub = child.data(0, ROLE_GROUP)
                if sub is not None:
                    sub.groups.clear()
                    sub.items.clear()
                else:
                    # 如果数据丢失（不应该发生），创建新的
                    sub = SettingsGroup(name=child.text(0).replace("📁 ", "").strip())
                group.groups.append(sub)
                self._collect_from_items(child, sub)
            elif kind == KIND_ITEM:
                item = child.data(0, ROLE_ITEM)
                if item is not None:
                    group.items.append(item)


class SettingsTreeWidget(QWidget):
    """侧边栏：树状管理地图，双击恢复。"""

    # 双击设置项时发出 (ViewSettings)
    item_activated = pyqtSignal(object)

    def __init__(self, settings_manager, parent=None):
        super().__init__(parent)
        self.sm = settings_manager
        self._build_ui()
        self.refresh_tree()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # 标题栏
        title_layout = QHBoxLayout()
        from PyQt5.QtWidgets import QLabel as _QLabel
        self.title = _QLabel("📁 地图管理")
        title_layout.addWidget(self.title)
        title_layout.addStretch()

        # 添加分组按钮
        self.btn_add_group = PushButton("新建分组") if FLUENT_AVAILABLE else PushButton("新建分组")
        self.btn_add_group.clicked.connect(self._on_add_group)
        title_layout.addWidget(self.btn_add_group)

        layout.addLayout(title_layout)

        # 树
        self.tree = _PersistTree(self.sm)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.tree, 1)

    # ============================================================
    # 刷新树
    # ============================================================
    def refresh_tree(self):
        """根据 SettingsManager 重建树（不显示根节点）。"""
        self.tree.clear()
        self._populate_group(self.tree.invisibleRootItem(), self.sm.root)
        # 展开所有顶级节点
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item:
                item.setExpanded(True)

    def _populate_group(self, parent_item: QTreeWidgetItem, group: SettingsGroup):
        for sub in group.groups:
            node = QTreeWidgetItem([f"📁 {sub.name}"])
            node.setData(0, ROLE_KIND, KIND_GROUP)
            node.setData(0, ROLE_GROUP, sub)
            parent_item.addChild(node)
            self._populate_group(node, sub)
        for item in group.items:
            leaf = QTreeWidgetItem([f"🖼️ {item.name}"])
            leaf.setData(0, ROLE_KIND, KIND_ITEM)
            leaf.setData(0, ROLE_ITEM, item)
            leaf.setFlags(leaf.flags() & ~Qt.ItemIsDropEnabled)
            leaf.setToolTip(0, f"图片: {item.image_path}\n缩放: {item.scale:.2f}\n已校准: {'是' if item.calibrated else '否'}")
            parent_item.addChild(leaf)

    # ============================================================
    # 操作
    # ============================================================
    def _on_add_group(self):
        """新建分组（加到根或选中的分组下）。"""
        parent_group = self.sm.root
        selected = self.tree.currentItem()
        if selected and selected.data(0, ROLE_KIND) == KIND_GROUP:
            parent_group = selected.data(0, ROLE_GROUP)

        name, ok = QInputDialog.getText(self, "新建分组", "分组名称：", text="新分组")
        if ok and name.strip():
            self.sm.add_group(parent_group, name.strip())
            self.refresh_tree()

    # ============================================================
    # 双击恢复
    # ============================================================
    def _on_item_double_clicked(self, item: QTreeWidgetItem, column: int):
        kind = item.data(0, ROLE_KIND)
        if kind == KIND_ITEM:
            view_settings = item.data(0, ROLE_ITEM)
            if view_settings:
                self.item_activated.emit(view_settings)
        elif kind == KIND_GROUP:
            item.setExpanded(not item.isExpanded())

    # ============================================================
    # 右键菜单
    # ============================================================
    def _on_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item:
            return
        kind = item.data(0, ROLE_KIND)
        menu = QMenu(self)

        if kind == KIND_GROUP:
            group = item.data(0, ROLE_GROUP)
            act_add_sub = QAction("新建子分组", self)
            act_add_sub.triggered.connect(lambda: self._add_sub_group(group, item))
            menu.addAction(act_add_sub)

            act_rename = QAction("重命名分组", self)
            act_rename.triggered.connect(lambda: self._rename_group(group, item))
            menu.addAction(act_rename)

            if group is not self.sm.root:
                act_del = QAction("删除分组", self)
                act_del.triggered.connect(lambda: self._delete_group(group, item))
                menu.addAction(act_del)

        elif kind == KIND_ITEM:
            view_settings = item.data(0, ROLE_ITEM)
            act_restore = QAction("恢复此设置", self)
            act_restore.triggered.connect(lambda: self.item_activated.emit(view_settings))
            menu.addAction(act_restore)

            act_rename = QAction("重命名", self)
            act_rename.triggered.connect(lambda: self._rename_item(view_settings, item))
            menu.addAction(act_rename)

            act_del = QAction("删除", self)
            act_del.triggered.connect(lambda: self._delete_item(view_settings, item))
            menu.addAction(act_del)

        menu.exec_(self.tree.viewport().mapToGlobal(pos))

    def _add_sub_group(self, parent_group, parent_item):
        name, ok = QInputDialog.getText(self, "新建子分组", "分组名称：", text="新分组")
        if ok and name.strip():
            self.sm.add_group(parent_group, name.strip())
            self.refresh_tree()

    def _rename_group(self, group, item):
        name, ok = QInputDialog.getText(self, "重命名分组", "新名称：", text=group.name)
        if ok and name.strip():
            group.name = name.strip()
            self.sm.save()
            self.refresh_tree()

    def _delete_group(self, group, item):
        parent_item = item.parent()
        if not parent_item:
            return
        parent_group = parent_item.data(0, ROLE_GROUP)
        reply = QMessageBox.question(
            self, "确认", f"确定删除分组「{group.name}」及其所有内容？",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.sm.remove_group(parent_group, group)
            self.refresh_tree()

    def _delete_item(self, view_settings, item):
        parent_item = item.parent()
        if not parent_item:
            return
        parent_group = parent_item.data(0, ROLE_GROUP)
        reply = QMessageBox.question(
            self, "确认", f"确定删除地图「{view_settings.name}」？",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.sm.remove_item(parent_group, view_settings)
            self.refresh_tree()

    def _rename_item(self, view_settings, item):
        name, ok = QInputDialog.getText(self, "重命名", "新名称：", text=view_settings.name)
        if ok and name.strip():
            view_settings.name = name.strip()
            self.sm.save()
            self.refresh_tree()
