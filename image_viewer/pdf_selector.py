"""PDF 页面选择对话框：展示各页缩略图，选择某一页作为图片嵌入。"""

import os
import pymupdf as fitz

from PyQt5.QtCore import Qt, QSize, pyqtSignal
from PyQt5.QtGui import QPixmap, QImage, QFont, QPainter, QColor, QPen
from PyQt5.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QScrollArea,
    QWidget,
    QLabel,
    QPushButton,
    QGridLayout,
    QFrame,
    QSizePolicy,
    QMessageBox,
    QApplication,
)


# 缩略图像素宽高
THUMB_WIDTH = 200
THUMB_HEIGHT = 260
ZOOM_DPI = 72  # pymupdf 渲染 dpi，值越大越清晰
# 大图渲染 dpi（确认页的最终分辨率）
FULL_DPI = 200


class PageThumbnail(QFrame):
    """单个 PDF 页面的缩略图卡片。"""

    clicked = pyqtSignal(int)

    def __init__(self, page_num: int, pixmap: QPixmap, parent=None):
        super().__init__(parent)
        self.page_num = page_num
        self._selected = False
        self.setFixedSize(THUMB_WIDTH + 16, THUMB_HEIGHT + 36)
        self.setCursor(Qt.PointingHandCursor)
        self.setFrameShape(QFrame.Box)
        self.setStyleSheet("PageThumbnail { border: 2px solid transparent; border-radius: 6px; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # 缩略图
        self.img_label = QLabel()
        self.img_label.setFixedSize(THUMB_WIDTH, THUMB_HEIGHT - 20)
        self.img_label.setAlignment(Qt.AlignCenter)
        self.img_label.setStyleSheet("background: #2a2a2a; border-radius: 4px;")
        scaled = pixmap.scaled(
            THUMB_WIDTH - 8,
            THUMB_HEIGHT - 28,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.img_label.setPixmap(scaled)
        layout.addWidget(self.img_label, alignment=Qt.AlignCenter)

        # 页码
        num_label = QLabel(f"第 {page_num + 1} 页")
        num_label.setAlignment(Qt.AlignCenter)
        f = QFont()
        f.setPointSize(9)
        num_label.setFont(f)
        num_label.setStyleSheet("color: #cccccc;")
        layout.addWidget(num_label)

    @property
    def selected(self):
        return self._selected

    @selected.setter
    def selected(self, value: bool):
        self._selected = value
        if value:
            self.setStyleSheet(
                "PageThumbnail { border: 2px solid #0078D4; border-radius: 6px; background: rgba(0,120,212,0.15); }"
            )
        else:
            self.setStyleSheet(
                "PageThumbnail { border: 2px solid transparent; border-radius: 6px; }"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.page_num)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        # 双击 = 直接确认
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.page_num)
            # 让父对话框感知"确认"（通过 accept 父级）
            dlg = self._find_dialog()
            if dlg:
                dlg._confirm_page(self.page_num)
        super().mouseDoubleClickEvent(event)

    def _find_dialog(self):
        w = self.parent()
        while w is not None:
            if isinstance(w, PdfPageSelector):
                return w
            w = w.parent()
        return None


class PdfPageSelector(QDialog):
    """PDF 页面选择对话框。

    用法::

        dlg = PdfPageSelector("path/to/file.pdf", parent=self)
        if dlg.exec_() == QDialog.Accepted:
            pixmap = dlg.selected_pixmap  # QPixmap，所选页的完整分辨率渲染
    """

    def __init__(self, pdf_path: str, parent=None):
        super().__init__(parent)
        self._pdf_path = pdf_path
        self._doc: fitz.Document | None = None
        self._page_count = 0
        self._selected_page: int = -1
        self._selected_pixmap: QPixmap | None = None
        self._thumbnails: list[PageThumbnail] = []

        self.setWindowTitle(f"选择 PDF 页面 - {os.path.basename(pdf_path)}")
        self.resize(920, 620)
        self.setMinimumSize(500, 400)

        try:
            self._doc = fitz.open(pdf_path)
            self._page_count = len(self._doc)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法打开 PDF 文件：{e}")
            self.reject()
            return

        try:
            self._build_ui()
            self._load_thumbnails()
        except Exception as e:
            self._doc.close()
            self._doc = None
            QMessageBox.critical(self, "错误", f"无法读取 PDF 页面：{e}")

    def exec_(self):
        if self._doc is None:
            return QDialog.Rejected
        try:
            return super().exec_()
        finally:
            self._doc.close()
            self._doc = None

    @property
    def selected_pixmap(self) -> QPixmap | None:
        return self._selected_pixmap

    @property
    def selected_page(self) -> int:
        return self._selected_page

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # 顶栏：提示 + 页数
        header = QHBoxLayout()
        title = QLabel(f"共 {self._page_count} 页，点击缩略图选择一页嵌入为图片")
        f = QFont()
        f.setPointSize(10)
        title.setFont(f)
        header.addWidget(title)
        header.addStretch()
        select_btn = QPushButton("使用选中页")
        select_btn.setFixedWidth(100)
        select_btn.clicked.connect(self._on_ok)
        select_btn.setEnabled(False)
        self._select_btn = select_btn
        header.addWidget(select_btn)
        layout.addLayout(header)

        # 滚动缩略图区
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { border: none; background: #1a1a1a; }")

        container = QWidget()
        container.setStyleSheet("background: #1a1a1a;")
        self._grid = QGridLayout(container)
        self._grid.setSpacing(12)
        self._grid.setContentsMargins(8, 8, 8, 8)

        scroll.setWidget(container)
        layout.addWidget(scroll, stretch=1)

        # 底栏
        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(cancel_btn)
        layout.addLayout(bottom)

    def _load_thumbnails(self):
        if self._doc is None:
            return

        cols = max(1, (self.width() - 40) // (THUMB_WIDTH + 28))

        for i in range(self._page_count):
            # 渲染缩略图
            pix = self._render_page_to_pixmap(i, ZOOM_DPI)
            thumb = PageThumbnail(i, pix)
            thumb.clicked.connect(self._on_thumbnail_clicked)
            self._thumbnails.append(thumb)
            row, col = divmod(i, cols)
            self._grid.addWidget(thumb, row, col, Qt.AlignCenter)

        # 占位伸展
        total_rows = (self._page_count + cols - 1) // cols
        for c in range(cols):
            self._grid.setColumnStretch(c, 1)

    def _render_page_to_pixmap(self, page_index: int, dpi: int = ZOOM_DPI) -> QPixmap:
        """将指定页渲染为 QPixmap。"""
        page = self._doc.load_page(page_index)
        # 按 DPI 计算像素矩阵
        zoom = dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat)
        # pix.samples 是 RGB 字节序列
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        return QPixmap.fromImage(img)

    def _on_thumbnail_clicked(self, page_num: int):
        for t in self._thumbnails:
            t.selected = (t.page_num == page_num)
        self._selected_page = page_num
        self._select_btn.setEnabled(True)

    def _confirm_page(self, page_num: int):
        """双击直接确认。"""
        self._selected_page = page_num
        for t in self._thumbnails:
            t.selected = (t.page_num == page_num)
        self._on_ok()

    def _on_ok(self):
        if self._selected_page < 0:
            return
        # 渲染最终大图
        try:
            self._selected_pixmap = self._render_page_to_pixmap(self._selected_page, FULL_DPI)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"渲染页面失败：{e}")
            return
        self.accept()

    @staticmethod
    def render_page(pdf_path: str, page_index: int = 0, dpi: int = FULL_DPI) -> QPixmap | None:
        """快捷方法：渲染 PDF 指定页为 QPixmap，无需弹窗。"""
        try:
            with fitz.open(pdf_path) as doc:
                page = doc.load_page(page_index)
                zoom = dpi / 72.0
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                return QPixmap.fromImage(img)
        except Exception:
            return None
