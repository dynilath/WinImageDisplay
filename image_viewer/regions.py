"""网格与迷雾共用的平面分区。所有计算都在各自的模型坐标中进行。"""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QPainterPath, QPainterPathStroker, QPolygonF, QTransform


def layer_transform(layer, asset):
    t = QTransform()
    t.translate(layer.x, layer.y)
    t.rotate(layer.rotation)
    t.scale(asset.display_scale, asset.display_scale)
    t.translate(-asset.width / 2, -asset.height / 2)
    return t


def contours(path):
    return [[[p.x(), p.y()] for p in polygon] for polygon in path.toSubpathPolygons()]


def from_contours(rings):
    path = QPainterPath()
    for ring in rings:
        path.addPolygon(QPolygonF([QPointF(*point) for point in ring]))
        path.closeSubpath()
    return path


def rectangle(rect):
    path = QPainterPath()
    path.addRect(rect.normalized())
    return path


def wall_path(asset, frame=False):
    path = QPainterPath()
    if frame:
        path.addRect(0, 0, asset.width, asset.height)
    for x1, y1, x2, y2 in asset.walls:
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)
    return path


def scene_walls(workspace):
    path = QPainterPath()
    for layer in workspace.scene.layers:
        if layer.spell:
            continue
        asset = workspace.assets[layer.asset_id]
        path.addPath(layer_transform(layer, asset).map(wall_path(asset, frame=True)))
    return path


def stroke(path, width):
    pen = QPainterPathStroker()
    pen.setWidth(width)
    pen.setJoinStyle(Qt.MiterJoin)
    return pen.createStroke(path)


def region_at(domain, walls, point, width):
    """切开墙线，取含点的最内层轮廓，减去其内部的所有孤岛（包括嵌套房间）。"""
    if not domain.contains(point):
        return QPainterPath()
    cut = domain.subtracted(stroke(walls, width)) if not walls.isEmpty() else domain
    rings = cut.simplified().toSubpathPolygons()
    if not cut.contains(point):
        return QPainterPath()
    enclosing = [p for p in rings if p.containsPoint(point, Qt.OddEvenFill)]
    if not enclosing:
        return QPainterPath()

    def area(polygon):
        return abs(sum(a.x() * b.y() - a.y() * b.x() for a, b in zip(polygon, polygon[1:])))

    outer = min(enclosing, key=area)
    room = QPainterPath()
    room.addPolygon(outer)
    holes = QPainterPath()
    holes.setFillRule(Qt.WindingFill)
    for ring in rings:
        if ring is not outer and outer.containsPoint(ring[0], Qt.OddEvenFill):
            # 统一方向以便嵌套轮廓不会在 WindingFill 下相互抵消。
            if sum((b.x() - a.x()) * (a.y() + b.y()) for a, b in zip(ring, ring[1:])) < 0:
                ring = QPolygonF(list(reversed(ring)))
            holes.addPolygon(ring)
    return room.subtracted(holes)


def grid_room(asset, point):
    return region_at(rectangle(QRectF(0, 0, asset.width, asset.height)),
                     wall_path(asset), point, 0.5)


def grid_clip(asset):
    if not asset.grid.limited:
        return rectangle(QRectF(0, 0, asset.width, asset.height))
    clip = QPainterPath()
    for seed in asset.grid.seeds:
        clip = clip.united(grid_room(asset, QPointF(*seed)))
    return clip


def reveal(workspace, point):
    """一次点击揭开各个重叠框内命中的房间。存结果，避免修改墙线后泄露未探索区域。"""
    walls = scene_walls(workspace)
    remaining = []
    changed = False
    for rings in workspace.scene.fog:
        fog = from_contours(rings)
        room = region_at(fog, walls, point, 0.04)
        if room.isEmpty():
            remaining.append(rings)
            continue
        changed = True
        # 填回切线用的半个线宽，避免两个房间揭开后仍留一条黑缝。
        result = fog.subtracted(room.united(stroke(room, 0.041))).simplified()
        if not result.isEmpty():
            remaining.append(contours(result))
    workspace.scene.fog = remaining
    return changed
