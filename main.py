"""图片显示与校准工具 - 程序入口。"""

import sys
import os

# 确保能找到本地包
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QFont

# 尝试应用 Fluent 主题
try:
    from qfluentwidgets import setTheme, Theme, setThemeColor
    FLUENT_AVAILABLE = True
except ImportError:
    FLUENT_AVAILABLE = False


def main():
    # 高 DPI 支持必须在创建 QApplication 之前设置
    try:
        from PyQt5.QtCore import Qt
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("图片显示与校准工具")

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
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()