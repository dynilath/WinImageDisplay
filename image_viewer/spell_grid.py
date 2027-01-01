"""法术范围采用 5 尺方格。平滑轮廓与判定格独立计算，坐标单位为格。"""

from functools import lru_cache
from math import atan2, degrees, floor, hypot

from PyQt5.QtCore import QPointF, QRectF
from PyQt5.QtGui import QPainterPath, QTransform

from .regions import layer_transform
from .workspace import SPELLS


def _map_grid(scene, assets, point):
    fallback = None
    for layer in reversed(scene.layers):
        if layer.spell:
            continue
        asset = assets[layer.asset_id]
        transform = layer_transform(layer, asset)
        origin = transform.map(QPointF(asset.grid.origin_x, asset.grid.origin_y))
        # 与原图和补线用同一个图层变换。隐藏补线或限制绘制范围不改变判定。
        size = asset.play_cell_px * asset.display_scale
        if fallback is None:
            fallback = origin, size
        local = transform.inverted()[0].map(point)
        if QRectF(0, 0, asset.width, asset.height).contains(local):
            return origin, size
    return fallback or (QPointF(), 100)


def steps(feet):
    return max(1, (feet + 2) // 5)


def spell_transform(scene, assets, layer):
    """由原始落点计算吸附位置，保留拖动过程中不足一格的位移。"""
    anchor = QPointF(layer.x, layer.y)
    origin, size = _map_grid(scene, assets, anchor)
    if layer.locked:
        return QTransform().translate(anchor.x(), anchor.y()).scale(size, size)
    shape = SPELLS[layer.spell.kind][1]
    centered = shape in ("cone", "line") or (shape == "square" and steps(layer.spell.feet) % 2)
    offset = 0.5 if centered else 0
    pos = (anchor - origin) / size
    snapped = QPointF(floor(pos.x()+0.5-offset)+offset, floor(pos.y()+0.5-offset)+offset)
    center = origin + snapped * size
    return QTransform().translate(center.x(), center.y()).scale(size, size)


def _reach(radius, depth):
    # 斜行依次算 1 格、2 格。距离为 max(x,y) + floor(min(x,y)/2)。
    if depth + depth//2 <= radius:
        return radius - depth//2
    return 2*(radius - depth) + 1


def _line_rows(n, tilt):
    """从施法格向上，四种基本走向经翻转和 90° 旋转覆盖各方向。"""
    for y in range(1, n+1):
        if tilt == 3:
            if y + y//2 > n:
                break
            yield y, y-1, y-1
        else:
            x = (y-1) // (4-tilt) if tilt else 0
            if y + x//2 > n:
                break
            # 斜线穿过两个相邻格的这一行，两个格都要标出。
            extra = tilt == 2 and y % 2 == 0 and y + (x+1)//2 <= n
            yield y, x, x + int(extra)


@lru_cache(maxsize=256)
def footprint(shape, feet, angle):
    n = steps(feet)
    radius = feet / 5
    mask = QPainterPath()
    smooth = QPainterPath()
    turn = QTransform()
    if shape == "circle":
        smooth.addEllipse(QPointF(), radius, radius)
        for y in range(1, n+1):
            w = _reach(n, y)
            for top in (-y, y-1):
                mask.addRect(QRectF(-w, top, 2*w, 1))
    elif shape == "square":
        smooth.addRect(QRectF(-radius/2, -radius/2, radius, radius))
        mask.addRect(QRectF(-n/2, -n/2, n, n))
    elif shape == "cone":
        direction = ((angle + 90 + 22) // 45) % 8
        diagonal = direction % 2
        turn.rotate(90 * (direction//2))
        # 轴向奇数格从边中点出发，偶数格从右侧角点出发。斜向从角点出发。
        apex = QPointF(0.5 if diagonal or n % 2 == 0 else 0, -0.5)
        smooth.moveTo(apex)
        smooth.arcTo(QRectF(apex.x()-radius, apex.y()-radius, 2*radius, 2*radius),
                     0 if diagonal else 45, 90)
        smooth.closeSubpath()
        for y in range(1, n+1):
            if diagonal:
                left, width = 0.5, _reach(n, y)
            else:
                half = min(y, 2*(n-y)+1)
                width = 2*half if n % 2 == 0 else 2*min(y-1, 2*(n-y)+1)+1
                left = apex.x() - width/2
            mask.addRect(QRectF(left, -y-0.5, width, 1))
    else:
        direction = ((angle + 90 + 7) // 15) % 24
        quarter = (direction + 2)//6
        tilt = direction - 6*quarter
        turn.rotate(90*quarter)
        if tilt < 0:
            turn.scale(-1, 1)
        rows = list(_line_rows(n, abs(tilt)))
        for y, left, right in rows:
            mask.addRect(QRectF(left-0.5, -y-0.5, right-left+1, 1))
        # 直线贯穿首尾命中格的中心，防止斜向时光束偏到判定格外。
        y, left, right = rows[-1]
        dx, dy = (left + right) / 2, y - 1
        length = hypot(dx, dy) + 1
        smooth.addRect(QRectF(-0.5, 0.5-length, 1, length))
        smooth = QTransform().translate(0, -1).rotate(degrees(atan2(dx, dy))).map(smooth)
    region = turn.map(mask.simplified())
    box = region.boundingRect()
    lines = QPainterPath()
    for i in range(1, round(box.width())):
        lines.moveTo(box.left()+i, box.top())
        lines.lineTo(box.left()+i, box.bottom())
    for i in range(1, round(box.height())):
        lines.moveTo(box.left(), box.top()+i)
        lines.lineTo(box.right(), box.top()+i)
    return turn.map(smooth), region, lines


def paths(spell, angle):
    return footprint(SPELLS[spell.kind][1], spell.feet, angle % 360)


def spell_path(scene, assets, layer):
    return spell_transform(scene, assets, layer).map(paths(layer.spell, layer.rotation)[1])


def spell_bounds(scene, assets, layer):
    smooth, region, _ = paths(layer.spell, layer.rotation)
    box = region.boundingRect().united(smooth.boundingRect()).united(QRectF(-0.2, -0.2, 0.4, 0.4))
    return spell_transform(scene, assets, layer).mapRect(box)
