"""主窗口：配置管理器，管理多个图片窗口。"""

import os
from PyQt5.QtCore import Qt, QSize, QPointF
from PyQt5.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QSplitter,
    QAction,
    QFileDialog,
    QLabel,
    QMessageBox,
    QApplication,
    QInputDialog,
)

try:
    from qfluentwidgets import (
        FluentIcon as FIF,
        Theme,
        setTheme,
        setThemeColor,
        PushButton,
        PrimaryPushButton,
        InfoBar,
        InfoBarPosition,
    )
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False
    from PyQt5.QtWidgets import QPushButton as PushButton, QPushButton as PrimaryPushButton

    class FIF:
        pass

    class InfoBar:
        @staticmethod
        def warning(**kwargs):
            pass

    class InfoBarPosition:
        TOP = 0

from .image_window import ImageWindow
from .settings_manager import SettingsManager, ViewSettings
from .settings_tree_widget import SettingsTreeWidget


class MainWindow(QMainWindow):
    """配置管理器主窗口：管理图片窗口与设置。"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("图片显示与校准 - 配置管理器")
        self.resize(700, 600)
        self.setMinimumSize(500, 400)

        if FLUENT_AVAILABLE:
            setTheme(Theme.AUTO)

        self.settings_manager = SettingsManager()
        self._image_windows: list = []
        self._window_counter: int = 0

        self._build_ui()
        self._build_toolbar()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 设置树
        self.settings_tree = SettingsTreeWidget(self.settings_manager)
        self.settings_tree.set_save_callback(self._save_current_settings)
        self.settings_tree.item_activated.connect(self._restore_settings)
        layout.addWidget(self.settings_tree, 1)

    def _build_toolbar(self):
        toolbar = self.addToolBar("主工具栏")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(20, 20))
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

        self.action_new_window = QAction("🪟 新建图片窗口", self)
        self.action_new_window.setShortcut("Ctrl+N")
        self.action_new_window.triggered.connect(self._new_image_window)
        toolbar.addAction(self.action_new_window)

        toolbar.addSeparator()

        self.action_save = QAction("💾 保存当前设置", self)
        self.action_save.setShortcut("Ctrl+S")
        self.action_save.triggered.connect(self._save_current_settings)
        toolbar.addAction(self.action_save)

        toolbar.addSeparator()

        self.action_theme = QAction("🌗 切换主题", self)
        self.action_theme.triggered.connect(self._toggle_theme)
        toolbar.addAction(self.action_theme)

    # ============================================================
    # 图片窗口管理
    # ============================================================
    def _new_image_window(self):
        """新建一个空白图片窗口。"""
        self._window_counter += 1
        win = ImageWindow(self._window_counter, self.settings_manager, self)
        win.window_closed.connect(self._on_window_closed)
        self._image_windows.append(win)
        win.show()

    def _on_window_closed(self, window: ImageWindow):
        """图片窗口关闭时清理引用。"""
        if window in self._image_windows:
            self._image_windows.remove(window)

    def _get_active_window(self) -> ImageWindow:
        """获取当前活跃的图片窗口（最后激活的）。"""
        for w in self._image_windows:
            if w.isActiveWindow():
                return w
        return self._image_windows[-1] if self._image_windows else None

    # ============================================================
    # 设置保存与恢复
    # ============================================================
    def _save_current_settings(self):
        """保存当前活跃图片窗口的设置。"""
        win = self._get_active_window()
        if win is None or not win.canvas.has_image:
            QMessageBox.information(self, "提示", "请先在图片窗口中打开一张图片。")
            return
        name, ok = QInputDialog.getText(self, "保存设置", "设置名称：", text="我的设置")
        if not ok or not name.strip():
            return
        s = win.get_current_settings()
        item = ViewSettings(
            name=name.strip(),
            image_path=s["image_path"],
            scale=s["scale"],
            offset_x=s["offset_x"],
            offset_y=s["offset_y"],
            rotation=s["rotation"],
            lock_zoom=s["lock_zoom"],
            lock_pan=s["lock_pan"],
            lock_rotation=s["lock_rotation"],
            image_mm_per_px=s["image_mm_per_px"],
            screen_dpi=s["screen_dpi"],
            calibrated=s["calibrated"],
        )
        group = self.settings_manager.root
        self.settings_manager.add_item(group, item)
        self.settings_tree.refresh_tree()

    def _restore_settings(self, vs: ViewSettings):
        """从设置恢复：打开一个新的图片窗口并加载设置。"""
        self._window_counter += 1
        win = ImageWindow(self._window_counter, self.settings_manager, self)
        win.window_closed.connect(self._on_window_closed)
        self._image_windows.append(win)
        win.load_settings(
            image_path=vs.image_path,
            scale=vs.scale,
            offset_x=vs.offset_x,
            offset_y=vs.offset_y,
            rotation=vs.rotation,
            lock_zoom=vs.lock_zoom,
            lock_pan=vs.lock_pan,
            lock_rotation=vs.lock_rotation,
            image_mm_per_px=vs.image_mm_per_px,
            screen_dpi=vs.screen_dpi,
            calibrated=vs.calibrated,
        )
        win.show()

    # ============================================================
    # 主题
    # ============================================================
    def _toggle_theme(self):
        if not FLUENT_AVAILABLE:
            return
        app = QApplication.instance()
        if app.property("theme") == "dark":
            setTheme(Theme.LIGHT)
            app.setProperty("theme", "light")
        else:
            setTheme(Theme.DARK)
            app.setProperty("theme", "dark")

    # ============================================================
    # 关闭
    # ============================================================
    def closeEvent(self, event):
        # 关闭所有图片窗口
        for w in list(self._image_windows):
            w.close()
        super().closeEvent(event)