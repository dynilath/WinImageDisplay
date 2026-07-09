"""设置树形管理控件：用 QTreeWidget 展示分组与设置项，支持快速恢复。"""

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


class SettingsTreeWidget(QWidget):
    """侧边栏：树状管理设置，双击恢复。"""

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
        self.title = _QLabel("📁 设置管理")
        title_layout.addWidget(self.title)
        title_layout.addStretch()

        # 添加分组按钮
        self.btn_add_group = PushButton("新建分组") if FLUENT_AVAILABLE else PushButton("新建分组")
        self.btn_add_group.clicked.connect(self._on_add_group)
        title_layout.addWidget(self.btn_add_group)

        # 保存当前设置按钮
        self.btn_save_current = PushButton("保存当前") if FLUENT_AVAILABLE else PushButton("保存当前")
        self.btn_save_current.clicked.connect(self._on_save_current)
        title_layout.addWidget(self.btn_save_current)

        layout.addLayout(title_layout)

        # 树
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.setDragDropMode(QTreeWidget.InternalMove)
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnCount(1)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.tree, 1)

    # ============================================================
    # 刷新树
    # ============================================================
    def refresh_tree(self):
        """根据 SettingsManager 重建树。"""
        self.tree.clear()
        root_item = QTreeWidgetItem([self.sm.root.name])
        root_item.setData(0, ROLE_KIND, KIND_GROUP)
        root_item.setData(0, ROLE_GROUP, self.sm.root)
        self.tree.addTopLevelItem(root_item)
        self._populate_group(root_item, self.sm.root)
        root_item.setExpanded(True)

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

    def _on_save_current(self):
        """保存当前视图设置（由主窗口提供数据）。"""
        # 主窗口会连接这个信号或重写此方法
        pass

    def set_save_callback(self, callback):
        """设置保存当前设置的回调函数。"""
        self._save_callback = callback
        self.btn_save_current.clicked.disconnect()
        self.btn_save_current.clicked.connect(self._do_save_current)

    def _do_save_current(self):
        if hasattr(self, "_save_callback"):
            self._save_callback()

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
            self, "确认", f"确定删除设置「{view_settings.name}」？",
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