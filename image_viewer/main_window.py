"""主窗口：配置管理器，管理多个图片窗口。"""

from PyQt5.QtCore import Qt, QSize
from PyQt5.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QAction,
)

try:
    from qfluentwidgets import Theme, setTheme
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False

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
        """图片窗口关闭时清理引用并刷新设置树。"""
        if window in self._image_windows:
            self._image_windows.remove(window)
        self.settings_tree.refresh_tree()

    # ============================================================
    # 设置恢复
    # ============================================================
    def _restore_settings(self, vs: ViewSettings):
        """从设置恢复：打开一个新的图片窗口并加载设置。"""
        self._window_counter += 1
        win = ImageWindow(self._window_counter, self.settings_manager, self)
        win._source_settings = vs  # 绑定源引用，关闭时直接更新而非新增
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
    # 关闭
    # ============================================================
    def closeEvent(self, event):
        # 关闭所有图片窗口
        for w in list(self._image_windows):
            w.close()
        super().closeEvent(event)
