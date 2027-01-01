"""PDF 导入。默认渲染整页，也可单独提取页面中的位图。"""

from hashlib import sha256
from math import log2
from pathlib import Path

import pymupdf as fitz
from PyQt5.QtCore import QSize, Qt, QTimer
from PyQt5.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QTabWidget, QVBoxLayout,
)

from .workspace import Asset


FULL_DPI = 200
THUMB = QSize(192, 184)


def _rgb_image(pix):
    if pix.colorspace is None:
        raise ValueError("图片没有颜色信息")
    if pix.colorspace.n != 3:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    fmt = QImage.Format_RGBA8888_Premultiplied if pix.alpha else QImage.Format_RGB888
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt)


def _page_pixmap(page, dpi):
    if dpi is None:
        zoom = min(THUMB.width() / page.rect.width, THUMB.height() / page.rect.height)
    else:
        zoom = dpi / 72
    return QPixmap.fromImage(_rgb_image(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))))


def _images(page):
    # 读取实际绘制的图片块，包含行内图片。使用完整边界，保留被页面裁掉的原图部分。
    data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_IMAGES, clip=fitz.INFINITE_RECT())
    images = {}
    for block in data["blocks"]:
        if block["type"] == 1:
            # 同页复用的图片只列一次，透明蒙版不同的版本分别保留。
            key = (sha256(block["image"]).digest(), sha256(block.get("mask") or b"").digest())
            images.setdefault(key, block)
    # 地图常和一批装饰小图共用一页，优先展示分辨率高的底图。
    return sorted(images.values(), key=lambda block: block["width"] * block["height"], reverse=True)


def _image_pixmap(block, *, preview=False):
    pix = fitz.Pixmap(block["image"])
    if preview:
        # 大图先在 MuPDF 中缩小，避免为每张缩略图再分配全尺寸 Qt 位图。
        ratio = max(pix.width / THUMB.width(), pix.height / THUMB.height())
        if ratio >= 2:
            pix.shrink(int(log2(ratio)))
    image = _rgb_image(pix)
    if block.get("mask"):
        mask = QImage.fromData(block["mask"])
        if mask.isNull():
            raise ValueError("无法读取透明蒙版")
        image.setAlphaChannel(mask.convertToFormat(QImage.Format_Grayscale8))
    if image.isNull():
        raise ValueError("无法读取图片")
    return QPixmap.fromImage(image)


def _icon(pix):
    preview = QPixmap(THUMB)
    preview.fill(QColor("#263442"))
    scaled = pix.scaled(THUMB, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    painter = QPainter(preview)
    painter.drawPixmap((preview.width()-scaled.width()) // 2, (preview.height()-scaled.height()) // 2, scaled)
    painter.end()
    icon = QIcon(preview)
    icon.addPixmap(preview, QIcon.Selected)
    return icon


class PdfPageSelector(QDialog):
    def __init__(self, pdf_path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"导入 PDF  ·  {Path(pdf_path).name}")
        self.resize(936, 624)
        self.setMinimumSize(500, 400)
        self.selected_page = -1
        self.selected_image = None
        self.selected_pixmap = None
        self._doc = None
        self._next_page = [0, 0]
        self._errors = [0, 0]
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._preview_next)
        try:
            self._doc = fitz.open(pdf_path)
            if self._doc.needs_pass:
                raise ValueError("请先解锁 PDF 文件。")
            if not len(self._doc):
                raise ValueError("PDF 没有页面。")
        except Exception as exc:
            self._close_document()
            QMessageBox.warning(self, "无法打开 PDF", str(exc))
            return
        self._build_ui()
        self._switch_mode()

    @classmethod
    def choose(cls, path, parent):
        """两个入口共用选择与命名。提取的图片按独立 PNG 入库，不能回退到整页。"""
        path = Path(path)
        dialog = cls(str(path), parent)
        try:
            if dialog.exec_() != QDialog.Accepted or dialog.selected_pixmap is None:
                return None
            pix = dialog.selected_pixmap
            page = dialog.selected_page
            name = f"{path.stem} · 第 {page + 1} 页"
            if dialog.selected_image is not None:
                name += f" · 图片 {dialog.selected_image + 1}"
                return Asset(name, "", pix.width(), pix.height()), pix
            return Asset(name, str(path.resolve()), pix.width(), pix.height(), page), pix
        finally:
            dialog.deleteLater()

    def _close_document(self):
        self._timer.stop()
        if self._doc is not None:
            self._doc.close()
            self._doc = None

    def exec_(self):
        if self._doc is None:
            return QDialog.Rejected
        try:
            return super().exec_()
        finally:
            self._close_document()

    def _build_ui(self):
        self.setStyleSheet("""
            QDialog { background: #f3f6f9; }
            QLabel, QTabBar::tab { color: #183448; }
            QTabWidget::pane { border: none; }
            QTabBar::tab { padding: 9px 18px; border-bottom: 2px solid #cedae4; }
            QTabBar::tab:selected { color: #11679e; border-color: #11679e; font-weight: bold; }
            QListWidget { background: transparent; border: none; outline: none; color: #183448; }
            QListWidget::item { background: white; border: 2px solid #e1e8ee; border-radius: 6px;
                                padding-top: 5px; }
            QListWidget::item:hover { border-color: #9bbcd4; }
            QListWidget::item:selected { background: #e1eff9; border-color: #11679e; color: #075887; }
            QPushButton { padding: 7px 14px; border: 1px solid #cedae4; border-radius: 5px;
                          background: white; color: #183448; }
            QPushButton:hover { background: #e1eff9; }
            QPushButton#import { background: #11679e; color: white; }
            QPushButton#import:hover { background: #09578a; }
            QPushButton#import:disabled { background: #cedae4; color: #617587; }
        """)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.pages, self.images = QListWidget(), QListWidget()
        for cards, label in ((self.pages, "按页导入"), (self.images, "图片模式")):
            cards.setViewMode(QListView.IconMode)
            cards.setMovement(QListView.Static)
            cards.setResizeMode(QListView.Adjust)
            cards.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            cards.setSelectionMode(QAbstractItemView.SingleSelection)
            cards.setIconSize(THUMB)
            cards.setSpacing(5)
            cards.setUniformItemSizes(True)
            cards.itemSelectionChanged.connect(self._selection_changed)
            cards.itemDoubleClicked.connect(self._on_ok)
            self.tabs.addTab(cards, label)
        self.tabs.currentChanged.connect(self._switch_mode)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.status = QLabel()
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        cancel.setAutoDefault(False)
        footer.addWidget(cancel)
        self._select_btn = QPushButton()
        self._select_btn.setObjectName("import")
        self._select_btn.clicked.connect(self._on_ok)
        self._select_btn.setDefault(True)
        footer.addWidget(self._select_btn)

    def _switch_mode(self):
        self._select_btn.setText("导入图片" if self.tabs.currentWidget() is self.images else "导入整页")
        self._selection_changed()
        self._progress()

    def _progress(self):
        mode = self.tabs.currentIndex()
        total = len(self._doc)
        done = self._next_page[mode]
        if done < total:
            if not self._timer.isActive():
                self._timer.start(0)
            message = f"正在读取第 {done + 1} / {total} 页"
        else:
            self._timer.stop()
            if not mode:
                message = f"共 {total} 页"
            elif self.images.count():
                message = f"共 {self.images.count()} 张图片 · 按原始像素导入"
            else:
                message = "未找到可提取的图片，请使用「按页导入」。"
        if self._errors[mode]:
            message += f"  ·  {self._errors[mode]} 项无法读取"
        self.status.setText(message)

    def _preview_next(self):
        # 只处理当前标签，每次一页。切换标签时保留缩略图，不保留整份文档的原图数据。
        mode = self.tabs.currentIndex()
        number = self._next_page[mode]
        if self._doc is None or number >= len(self._doc):
            return
        self._next_page[mode] += 1
        try:
            page = self._doc[number]
            if mode:
                self._image_previews(page, number)
            else:
                self._add_card(_page_pixmap(page, None), number)
        except Exception:
            self._errors[mode] += 1
        self._progress()

    def _image_previews(self, page, number):
        for index, block in enumerate(_images(page)):
            try:
                size = (block["width"], block["height"])
                self._add_card(_image_pixmap(block, preview=True), number, index, size)
            except Exception:
                self._errors[1] += 1

    def _add_card(self, pix, page, image=None, size=None):
        text = f"第 {page + 1} 页"
        if image is not None:
            text += f" · 图片 {image + 1}\n{size[0]} × {size[1]} px"
        item = QListWidgetItem(_icon(pix), text)
        item.setData(Qt.UserRole, (page, image))
        item.setTextAlignment(Qt.AlignCenter)
        item.setSizeHint(QSize(210, 202 + (1 if image is None else 2) * self.fontMetrics().height()))
        self.tabs.currentWidget().addItem(item)

    def _selection_changed(self):
        items = self.tabs.currentWidget().selectedItems()
        self.selected_page, self.selected_image = items[0].data(Qt.UserRole) if items else (-1, None)
        self._select_btn.setEnabled(bool(items))

    def _confirm_page(self, page_num):
        self.selected_page, self.selected_image = page_num, None
        self._on_ok()

    def _on_ok(self):
        if self.selected_page < 0:
            return
        try:
            page = self._doc[self.selected_page]
            if self.selected_image is None:
                pix = _page_pixmap(page, FULL_DPI)
            else:
                pix = _image_pixmap(_images(page)[self.selected_image])
            if pix.isNull():
                raise ValueError("图片为空")
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))
            return
        self.selected_pixmap = pix
        self.accept()

    @staticmethod
    def render_page(pdf_path, page_index=0, dpi=FULL_DPI):
        try:
            with fitz.open(pdf_path) as doc:
                return _page_pixmap(doc[page_index], dpi)
        except Exception:
            return None
