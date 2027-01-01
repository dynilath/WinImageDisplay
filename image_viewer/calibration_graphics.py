"""实操和演示共用的校准标记，坐标取自当前画布。"""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPen


def draw_reference(painter, line, circle=False):
    """外伸的刻度在实体底座遮住直径线时也能看到。"""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(Qt.NoBrush)
    color = QColor("#ffce54" if circle else "#42edff")
    for ink, width in ((QColor(0, 0, 0, 195), 4), (color, 2)):
        painter.setPen(QPen(ink, width))
        painter.drawLine(line)
        if circle:
            center, radius = line.center(), line.length() / 2
            painter.drawEllipse(center, radius, radius)
            for direction in (QPointF(1, 0), QPointF(-1, 0), QPointF(0, 1), QPointF(0, -1)):
                painter.drawLine(center + direction * radius, center + direction * (radius + 10))
        else:
            for point in (line.p1(), line.p2()):
                painter.drawEllipse(point, 4, 4)
    painter.restore()


def draw_cell(painter, diameter):
    side = diameter.length()
    box = QRectF(0, 0, side, side)
    box.moveCenter(diameter.center())
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, False)
    painter.setBrush(Qt.NoBrush)
    for ink, width in ((QColor(0, 0, 0, 155), 3), (QColor("#42edff"), 1)):
        painter.setPen(QPen(ink, width))
        painter.drawRect(box)
    painter.restore()
