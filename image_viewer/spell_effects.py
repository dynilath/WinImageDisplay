"""平滑法术特效与命中格叠加显示。"""

from functools import lru_cache
from math import cos, pi, sin
from random import Random

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient,
)

from .spell_grid import paths
from .workspace import SPELLS, Spell

SPELL_MIME = "application/x-winimagedisplay-spell"
LENGTH = {"circle": "半径", "line": "长度", "cone": "长度", "square": "边长"}
COLORS = {
    "circle": "#28c9ff", "cone": "#ffaf35", "line": "#ff6584", "square": "#4ce2ac",
    "tentacles": "#b990ff", "mist": "#c5ebff", "web": "#eee8d3",
    "poison": "#b2ee57", "fire": "#ff9e30", "darkness": "#8779e8",
}


def spell_name(spell):
    name, shape, _ = SPELLS[spell.kind]
    return f"{name} · {LENGTH[shape]} {spell.feet} 尺"


def _clouds(p, rng, kind):
    dark = kind == "darkness"
    tint = {"mist": "#d9f2ff", "poison": "#c0f452", "darkness": "#48327c"}[kind]
    base = {"mist": "#7198b1", "poison": "#41652e", "darkness": "#08061a"}[kind]
    p.fillRect(0, 0, 600, 600, QColor(base))
    for _ in range(145):
        center = QPointF(rng.uniform(0, 600), rng.uniform(0, 600))
        radius = rng.uniform(40, 170)
        gradient = QRadialGradient(center, radius)
        color = QColor(rng.choice([base, tint, tint]))
        color.setAlpha(80 if dark else 165)
        gradient.setColorAt(0, color)
        color.setAlpha(0)
        gradient.setColorAt(1, color)
        p.setBrush(gradient)
        p.drawEllipse(center, radius, radius)
    for _ in range(100):
        p.setBrush(QColor(255, 255, 255, rng.randrange(45, 150)))
        size = rng.uniform(0.8, 3)
        p.drawEllipse(QPointF(rng.randrange(600), rng.randrange(600)), size, size)


def _tentacles(p, rng):
    p.fillRect(0, 0, 600, 600, QColor("#4c3567"))
    for _ in range(65):
        x, y = rng.randrange(600), rng.randrange(600)
        p.setBrush(QColor(24, 10, 42, 75))
        p.drawEllipse(QPointF(x, y), 38, 24)
    for i in range(21):
        p.save()
        angle = i * 2.4
        radius = 54 * i**0.55
        p.translate(300 + radius*cos(angle), 300 + radius*sin(angle))
        p.rotate(rng.randrange(360))
        k = rng.uniform(0.65, 1.25)
        p.scale(k, k)
        arm = QPainterPath(QPointF(-19, 12))
        arm.cubicTo(-57, -71, 70, -72, 15, -142)
        arm.cubicTo(91, -74, -16, -58, 21, 9)
        arm.quadTo(0, 26, -19, 12)
        shade = QLinearGradient(-25, 2, 32, -5)
        shade.setColorAt(0, QColor("#1c1036"))
        shade.setColorAt(0.35, QColor("#090612"))
        shade.setColorAt(1, QColor("#392050"))
        p.setPen(QPen(QColor("#9965b6"), 1.8))
        p.setBrush(shade)
        p.drawPath(arm)
        p.setPen(QPen(QColor("#bc8fce"), 1.5))
        for j, (x, y) in enumerate([(9, 3), (5, -12), (6, -26), (12, -40), (19, -53), (27, -65)]):
            p.drawEllipse(QPointF(x, y), 5 - j*0.55, 4 - j*0.45)
        p.restore()


def _web(p, rng):
    p.fillRect(0, 0, 600, 600, QColor(75, 77, 98, 135))
    p.setPen(QPen(QColor("#f6f4e3"), 2.6))
    origin = QPointF(320, 270)
    rays = []
    for i in range(16):
        a = (i + rng.uniform(-0.25, 0.25)) * pi/8
        ray = QPointF(cos(a), sin(a))
        rays.append(ray)
        p.drawLine(origin, origin + ray*360)
    for r in range(25, 370, 32):
        ring = QPainterPath(origin + rays[-1]*r)
        for i, ray in enumerate(rays):
            ring.quadTo(origin + (rays[i-1]+ray)*r*0.44, origin + ray*r)
        p.drawPath(ring)


def _flames(p, rng):
    p.fillRect(0, 0, 600, 600, QColor("#9b2020"))
    for j, color in enumerate(("#ff5519", "#ffac28", "#fff399")):
        p.setBrush(QColor(color))
        for x in range(-24, 640, 22):
            y = rng.randint(0, 140) + 135*j
            flame = QPainterPath(QPointF(x-25, 600))
            flame.cubicTo(x-40, 370, x+30, y+140, x, y)
            flame.cubicTo(x+45, y+120, x, 410, x+30, 600)
            p.drawPath(flame)


@lru_cache(maxsize=6)
def texture(kind):
    image = QImage(600, 600, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        rng = Random(42)
        draw = {"tentacles": _tentacles, "fire": _flames, "web": _web}.get(kind)
        if draw:
            draw(p, rng)
        else:
            _clouds(p, rng, kind)
    finally:
        p.end()
    return image


def draw_spell(p, spell, angle=0, icon=False):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    path, region, lines = paths(spell, angle)
    kind = spell.kind
    color = QColor(COLORS[kind])
    p.setOpacity(spell.opacity / 100)
    if kind in ("circle", "cone", "line", "square"):
        color.setAlpha(110)
        p.fillPath(path, color)
    else:
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        p.drawImage(path.boundingRect(), texture(kind))
        p.restore()
    p.setBrush(Qt.NoBrush)
    color.setAlpha(255)
    p.setOpacity(0.5 + spell.opacity / 200)

    def stroke(shape, ink, width):
        pen = QPen(ink, width)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.drawPath(shape)

    stroke(path, QColor(8, 13, 30, 190), 3.8)
    stroke(path, color, 2)
    if not icon:
        # 平滑轮廓保留特效。金色阶梯边界内的完整方格才用于判定。
        p.fillPath(region, QColor(255, 208, 66, 42))
        if abs(p.worldTransform().m11()) >= 6:
            p.save()
            p.setClipPath(region, Qt.IntersectClip)
            stroke(lines, QColor(20, 27, 35, 125), 1.8)
            stroke(lines, QColor(255, 247, 210, 180), 0.85)
            p.restore()
        stroke(region, QColor(29, 21, 13, 215), 4)
        stroke(region, QColor("#ffdc60"), 2)
        p.setOpacity(1)
        pen = QPen(QColor("#fff1dc"), 1.4)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(QColor("#ed353e"))
        p.drawEllipse(QPointF(), 0.17, 0.17)
    p.restore()


def spell_icon(kind):
    pix = QPixmap(108, 88)
    pix.fill(QColor("#1c293c"))
    spell = Spell(kind, 15 if SPELLS[kind][1] == "line" else 20, 100)
    bounds = paths(spell, 0)[0].boundingRect()
    p = QPainter(pix)
    scale = min(96 / bounds.width(), 76 / bounds.height())
    p.translate(54, 44)
    p.scale(scale, scale)
    p.translate(-bounds.center())
    draw_spell(p, spell, icon=True)
    p.end()
    return pix
