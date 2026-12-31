"""从扫描图上的连续深色笔画提取可编辑的水平、垂直墙段。"""

import re

from PIL import Image
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage


def _runs(image, length, thickness):
    pattern = re.compile(b"\x01{%d,}" % length)
    # 相邻扫描线上的重叠笔画合成一条中心线。短暂的横向交叉不打断竖墙。
    active = []
    for y in range(image.height + 1):
        row = image.crop((0, y, image.width, y + 1)).tobytes() if y < image.height else b""
        pending = [m.span() for m in pattern.finditer(row)]
        next_row = []
        for left, right, top in active:
            match = next(((a, b) for a, b in pending
                          if abs(a - left) + abs(b - right) <= 0.35 * (right - left)), None)
            if match:
                pending.remove(match)
                next_row.append((left, right, top))
            elif thickness <= y - top < (right - left) / 2:
                yield left, right, (top + y) / 2, y - top
        active = next_row + [(a, b, y) for a, b in pending]


def detect_walls(pixmap, cell_px, threshold=75, min_width=3, cells=1.5):
    """在有界分辨率下扫描；参数和返回值均按原图像素换算。"""
    source = pixmap.toImage()
    if max(source.width(), source.height()) > 1800:
        source = source.scaled(1800, 1800, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    gray = source.convertToFormat(QImage.Format_Grayscale8)
    pixels = gray.constBits().asstring(gray.sizeInBytes())
    image = Image.frombytes("L", (gray.width(), gray.height()), pixels,
                            "raw", "L", gray.bytesPerLine(), 1)
    binary = image.point(lambda value: int(value <= threshold))
    scale = pixmap.width() / gray.width()
    length = max(8, round(cell_px * cells / scale))
    thickness = max(1, round(min_width / scale))
    lines = []
    for vertical in (False, True):
        data = binary.transpose(Image.Transpose.TRANSPOSE) if vertical else binary
        for left, right, center, width in _runs(data, length, thickness):
            extent = pixmap.height() if vertical else pixmap.width()
            # 略微延长到交叉墙的中心，避免只在角落接触时漏开隔壁房间。
            a = max(0, (left - width / 2) * scale)
            b = min(extent, (right + width / 2) * scale)
            c = center * scale
            lines.append([c, a, c, b] if vertical else [a, c, b, c])
    return lines
