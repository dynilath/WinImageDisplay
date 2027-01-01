"""校准演示的独立示例场景。屏幕平面、桌面和立体棋子共用同一台透视相机。"""

from math import cos, radians, sin, sqrt
from random import Random

from PyQt5.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QColor, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF, QRadialGradient, QTransform,
)
from PyQt5.QtWidgets import QWidget

from .calibration_graphics import draw_cell, draw_reference


STEP_TWO = 5500
DURATION = STEP_TWO + 14500
PITCH = 160
RADIUS = 40
CLOSE_UP = 1.5
SCREEN = QRectF(-420, -236, 840, 472)
DISTANCE = 1600


def ease(t, start, end):
    u = max(0, min(1, (t - start) / (end - start)))
    return u * u * (3 - 2 * u)


def _drag_arc(start, end, progress, bend):
    """指针沿抛物线移动，参考线始终连接按下点和当前指针。"""
    offset = 4 * progress * (1 - progress) * bend
    return start + (end - start) * progress + QPointF(0, offset)


def _reference_radius(t):
    # 先画得略大，再像实际滚轮一样每次把直径缩小一个逻辑像素。
    return RADIUS + (8 - round(8 * ease(t, 11, 12.6))) / 2


def _colors(gradient, *colors):
    for i, color in enumerate(colors):
        gradient.setColorAt(i / (len(colors) - 1), QColor(color))
    return gradient


def _map():
    """缓存石板地面，中心原格的两个上角是第一步的测量端点。"""
    board = QPixmap(9 * PITCH, 5 * PITCH)
    board.fill(QColor("#192836"))
    p = QPainter(board)
    p.setRenderHint(QPainter.Antialiasing)
    rng = Random(17)
    for x in range(0, board.width(), PITCH):
        for y in range(0, board.height(), PITCH):
            tile = QRectF(x, y, PITCH, PITCH)
            tone = QColor("#455d6c").lighter(rng.randint(93, 108))
            p.setPen(QPen(tone.lighter(135), 2))
            p.setBrush(_colors(QLinearGradient(tile.topLeft(), tile.bottomRight()),
                               tone.lighter(115), tone, tone.darker(125)))
            p.drawRoundedRect(tile.adjusted(5, 5, -5, -5), 9, 9)
            p.setPen(QPen(QColor(13, 28, 41, 45), 2))
            for _ in range(45):
                p.drawPoint(x + rng.randrange(12, 148), y + rng.randrange(12, 148))
            if abs(tile.center().x() - board.width()/2) == 2 * PITCH and y == 2 * PITCH:
                p.save()
                p.translate(tile.center())
                p.setPen(QPen(QColor("#a69670"), 2))
                p.setBrush(QColor("#374d5b"))
                p.drawEllipse(QPointF(), 53, 53)
                p.drawEllipse(QPointF(), 44, 44)
                for _ in range(8):
                    p.rotate(45)
                    p.setBrush(QColor("#cabb91"))
                    p.drawPolygon(QPolygonF([QPointF(-9, -12), QPointF(0, -38), QPointF(9, -12)]))
                p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#adc2c7"), 2))
            p.drawRect(tile)
    p.end()
    return board


class Camera:
    def __init__(self, tilt, inspect, placement):
        self.placement = placement
        self.zoom = 1 - 0.4 * tilt + (CLOSE_UP-1) * inspect
        self.sin, self.cos = sin(radians(54 * tilt)), cos(radians(54 * tilt))
        self.yaw = -9 * tilt

    def plane(self, z):
        # 以棋子落点为相机轴线，z 为离开显示面的高度。
        transform = QTransform(self.zoom, 0, 0, 0, self.zoom*self.cos, -self.sin/DISTANCE,
                               0, -self.zoom*z*self.sin, 1-z*self.cos/DISTANCE)
        return transform.rotate(self.yaw).translate(-self.placement.x(), -self.placement.y())

    def ring(self, z, r):
        """水平圆经透视投影后的椭圆外框。"""
        b = 1 - z*self.cos/DISTANCE
        k = r*self.sin/DISTANCE
        rx = self.zoom*r / sqrt(b*b - k*k)
        top = self.zoom*(-r*self.cos - z*self.sin) / (b+k)
        bottom = self.zoom*(r*self.cos - z*self.sin) / (b-k)
        return QRectF(-rx, top, 2*rx, bottom-top)


def _pawn(p, camera, lift):
    # 按高度连接旋转体的圆形截面。底座、颈圈和球头各自受光。
    brass = ("#5c3517", "#d4943b", "#ffedaa", "#d18c32", "#86521a", "#f9d277")
    blue = ("#093740", "#168291", "#70ede1", "#088290", "#054256", "#1c8791")
    base = ("#0a1725", "#384457", "#708393", "#28354a", "#152031", "#425569")
    p.setPen(Qt.NoPen)
    def section(z, r):
        return camera.ring(lift + z*0.78, r*RADIUS/62)

    previous = section(0, 62)
    for height, radius, palette in (
        (7, 62, base), (10, 60, brass), (14, 57, base), (16, 51, brass),
        (17, 48, base), (19, 40, blue), (25, 38, blue), (28, 35, brass),
        (32, 32, blue), (38, 27, blue), (53, 20, blue), (71, 16, blue),
        (78, 19, brass), (82, 27, brass), (86, 28, brass), (90, 22, brass), (92, 18, blue),
    ):
        ring = section(height, radius)
        width = max(previous.width(), ring.width()) / 2
        p.setBrush(_colors(QLinearGradient(-width, 0, width, 0), *palette))
        p.drawEllipse(previous)
        p.drawPolygon(QPolygonF([QPointF(r.left(), r.center().y()) for r in (previous, ring)]
                                + [QPointF(r.right(), r.center().y()) for r in (ring, previous)]))
        p.drawEllipse(ring)
        previous = ring
    head = section(117, 32)
    radius = head.width()/2
    highlight = head.center() - QPointF(0.33, 0.42)*radius
    p.setBrush(_colors(QRadialGradient(highlight, radius*1.55), "#e6ffff", "#42dfd3",
                       "#0a97a2", "#085066", "#082e40", "#39a5a8"))
    p.drawEllipse(head.center(), radius, radius)


def _desk(p, camera):
    p.save()
    p.setTransform(camera.plane(-23), True)
    p.fillRect(QRectF(-1300, -1600, 2600, 2600), QColor("#76503b"))
    for y in range(-1500, 900, 115):
        p.setPen(QPen(QColor("#4b3028"), 3))
        p.drawLine(-1300, y, 1300, y)
        p.setPen(QPen(QColor(255, 210, 160, 25), 1))
        for i in (4, 12, 34, 39, 68, 81, 89):
            p.drawLine(-1300, y+i, 1300, y+i+4)
    p.setPen(Qt.NoPen)
    for pad in (24, 31, 40):
        p.setBrush(QColor(21, 11, 9, 54))
        p.drawRoundedRect(SCREEN.adjusted(-pad, -pad, pad, pad).translated(11, 15), 16, 16)
    p.restore()
    for z, color in ((-22, "#0f141d"), (-15, "#364451"), (-5, "#657886"), (0, "#101923")):
        p.save()
        p.setTransform(camera.plane(z), True)
        p.setBrush(QColor(color))
        p.setPen(QPen(QColor("#758797" if z == 0 else color), 2))
        p.drawRoundedRect(SCREEN.adjusted(-18, -18, 18, 18), 14, 14)
        if z == 0:
            p.fillRect(QRectF(373, 243, 16, 4), QColor("#5ee5cf"))
        p.restore()


def _cursor(p, pos, press, color):
    p.save()
    p.translate(pos)
    if press:
        p.setPen(QPen(QColor(color), 2))
        p.setBrush(QColor(255, 255, 255, 45))
        p.drawEllipse(QPointF(), 14, 14)
        p.scale(0.85, 0.85)
    p.setPen(QPen(QColor("#0a1926"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.white)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in
                            ((0, 0), (2, 27), (9, 20), (15, 32), (21, 29), (15, 17), (25, 16))]))
    p.restore()


class Demonstration(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 210)
        # 未校准的格距与底座尺寸刻意错开，棋子偏心压在两条格线上。
        self.pitch = 240
        self.placement = QPointF(0.45, -0.39) * self.pitch
        self.board = _map()
        self.position = 0

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#192836"))
        scale = min(self.width()/760, self.height()/380)
        p.translate(QRectF(self.rect()).center())
        p.scale(scale, scale)
        p.setClipRect(QRectF(-380, -190, 760, 380))
        t = (self.position - STEP_TWO) / 1000
        inspect = ease(t, 4.35, 6.25)
        tilt = ease(t, 0, 1.65) * (1 - inspect)
        lift = 520 * (1 - ease(t, 1.65, 3.5))
        camera = Camera(tilt, inspect, self.placement)
        # 拉远时让屏幕居中。俯视特写中让棋子偏右，直到校准完毕都不移动。
        center = QPointF(-6*tilt, 9*tilt) - camera.plane(0).map(QPointF())
        p.save()
        p.translate(center*(1-inspect) + QPointF(60, -35)*inspect)
        if tilt:
            _desk(p, camera)
        self._screen(p, camera, t, lift)
        if t >= 1.65:
            _pawn(p, camera, lift)
            if t >= 6.25:
                self._measure_piece(p, t)
        p.restore()
        if t < 0:
            self._measure_map(p, self.position / 1000)
        p.end()

    def _screen(self, p, camera, t, lift):
        p.save()
        p.setTransform(camera.plane(0), True)
        p.setClipRect(SCREEN, Qt.IntersectClip)
        p.fillRect(SCREEN, QColor("#101b28"))
        aligned = ease(t, 10.1, 10.8)
        p.save()
        p.setOpacity(1 - 0.5 * (ease(t, 0, 1) - aligned))
        # 把测量的那一格缩到棋子直径，并将格心移到实物底座正下方。
        radius = _reference_radius(t)
        zoom = (self.pitch * (1-aligned) + 2*radius*aligned) / PITCH
        p.translate(self.placement * aligned)
        p.scale(zoom, zoom)
        p.drawPixmap(-self.board.width()//2, -self.board.height()//2, self.board)
        p.restore()
        p.translate(self.placement)
        if t >= 1.65:
            p.setPen(Qt.NoPen)
            shadow = QRadialGradient(QPointF(9, 9), 67)
            shadow.setColorAt(0, QColor(0, 0, 0, 190))
            shadow.setColorAt(1, Qt.transparent)
            p.setOpacity(1 - lift/520)
            p.setBrush(shadow)
            p.drawEllipse(QPointF(9, 9), 67, 67)
        p.restore()

    def _measure_map(self, p, t):
        start, end = QPointF(-self.pitch/2, -self.pitch/2), QPointF(self.pitch/2, -self.pitch/2)
        box = QRectF(start, QPointF(self.pitch/2, self.pitch/2))
        p.fillRect(box, QColor(42, 224, 255, 52))
        p.setPen(QPen(QColor("#42edff"), 2, Qt.DashLine))
        p.drawLine(start, end)
        cursor = start + QPointF(-105, 45) * (1-ease(t, 0.05, 1.1))
        if t >= 1.1:
            cursor = _drag_arc(start, end, ease(t, 1.45, 3.45), bend=46)
            draw_reference(p, QLineF(start, cursor))
        if t > 3.7:
            cursor += QPointF(78, 56)*ease(t, 3.7, 4.35)
        _cursor(p, cursor, 1.1 <= t < 3.7, "#42edff")

    def _measure_piece(self, p, t):
        radius = _reference_radius(t) * CLOSE_UP
        # 沿斜直径取两个对称端点，滚轮微调时保持方向和圆心不变。
        end = QLineF.fromPolar(radius, 14).p2()
        start = -end
        cursor = start + QPointF(-112, 36) * (1-ease(t, 6.25, 7.25))
        if t >= 7.25:
            cursor = _drag_arc(start, end, ease(t, 7.6, 9.85), bend=-28)
            if t >= 10.1:
                draw_cell(p, QLineF(start, end))
            draw_reference(p, QLineF(start, cursor), circle=True)
        if t > 10.1:
            cursor += (QPointF(152, 47) - cursor) * ease(t, 10.1, 10.9)
        if 10.95 <= t < 12.7:
            # 在指针旁演示滚轮向下转动。
            p.setBrush(QColor("#102437"))
            p.setPen(QPen(Qt.white, 2))
            p.drawRoundedRect(QRectF(192, 41, 29, 46), 14, 14)
            p.setPen(QPen(QColor("#ffce54"), 4, Qt.SolidLine, Qt.RoundCap))
            y = 48 + 9 * ((t-10.95) * 2.4 % 1)
            p.drawLine(QLineF(206, y, 206, y+5))
            p.drawLine(200, 67, 206, 74)
            p.drawLine(206, 74, 212, 67)
        _cursor(p, cursor, 7.25 <= t < 10.1, "#ffce54")
