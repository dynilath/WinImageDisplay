"""图片显示与校准工具 - 程序入口。"""

import sys
import os
from pathlib import Path

# 确保能找到本地包
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QFont, QIcon

# 尝试应用 Fluent 主题
try:
    from qfluentwidgets import setTheme, Theme, setThemeColor
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False


def main():
    smoke_test = "--smoke-test" in sys.argv
    if smoke_test:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    # 高 DPI 支持必须在创建 QApplication 之前设置
    try:
        from PyQt5.QtCore import Qt
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("跑团地图")
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "resources" / "icon.ico")))

    # 全局字体
    app.setFont(QFont("Microsoft YaHei UI", 9))

    # 主题
    if FLUENT_AVAILABLE:
        setTheme(Theme.AUTO)
        try:
            setThemeColor("#0078D4")  # Win11 蓝
        except Exception:
            pass

    from image_viewer.main_window import MainWindow
    if smoke_test:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            window = MainWindow(Path(directory))
            window.show()
            app.processEvents()
            rendered = not window.grab().isNull() and not window.windowIcon().pixmap(32, 32).isNull()
            window.close()
            sys.exit(0 if rendered else 1)

    from PyQt5.QtCore import QLockFile
    from PyQt5.QtWidgets import QMessageBox
    directory = Path.home() / ".image_display"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(directory / "workspace.lock"))
        if not lock.tryLock():
            QMessageBox.warning(None, "无法打开场景", "请检查是否已启动跑团地图，以及配置目录是否可写。")
            return
        window = MainWindow(directory)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        QMessageBox.critical(None, "读取场景失败", f"请检查 {directory} 下的配置文件，原文件已保留。\n{exc}")
        return
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
