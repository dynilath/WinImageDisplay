"""在工作区保存不带网格、墙线或迷雾的原始图像，并生成独立素材。"""

from copy import deepcopy

from PyQt5.QtCore import QIODevice, QPointF, QRectF, QSaveFile

from .regions import grid_room, rectangle
from .workspace import new_id


def store_image(directory, asset, image):
    """每个素材单独落盘。PDF 仅保存选中的整页或独立图片。"""
    if (not asset.ready or image is None or image.isNull()
            or (image.width(), image.height()) != (asset.width, asset.height)):
        raise OSError("图片不可读、尺寸改变或尚未选择 PDF 页面")
    asset.bind(directory)
    directory.mkdir(parents=True, exist_ok=True)
    dest = QSaveFile(str(asset.snapshot))
    if not dest.open(QIODevice.WriteOnly):
        raise OSError(dest.errorString())
    if not image.save(dest, "PNG"):
        dest.cancelWriting()
        raise OSError("无法写入 PNG 图片")
    if not dest.commit():
        raise OSError(dest.errorString())
    if not asset.path:
        asset.path = str(asset.snapshot)


def _clip_wall(line, bounds):
    """按线段参数截取框内部分，保留穿过选框但端点在框外的墙。"""
    x, y, u, v = line
    dx, dy = u - x, v - y
    lo, hi = 0.0, 1.0
    for value, delta, left, right in [(x, dx, bounds.left(), bounds.right()),
                                      (y, dy, bounds.top(), bounds.bottom())]:
        if delta == 0:
            if not left <= value <= right:
                return
        else:
            a, b = (left-value)/delta, (right-value)/delta
            lo, hi = max(lo, min(a, b)), min(hi, max(a, b))
    if lo < hi:
        x -= bounds.x()
        y -= bounds.y()
        return [x + lo*dx, y + lo*dy, x + hi*dx, y + hi*dy]


def _interior_points(path):
    # 裁剪可能把一个房间分成几块。在各个外轮廓内侧寻找新的选中点。
    for polygon in path.toSubpathPolygons():
        for a, b in zip(polygon, polygon[1:]):
            delta = b - a
            if delta.manhattanLength() < 1e-6:
                continue
            mid = (a + b) / 2
            normal = QPointF(-delta.y(), delta.x()) / delta.manhattanLength()
            for step in (0.1, -0.1, 0.001, -0.001):
                point = mid + normal*step
                if path.contains(point):
                    yield point
                    break
            else:
                continue
            break


def _crop_seeds(source, result, bounds):
    selected = []
    for seed in source.grid.seeds:
        room = grid_room(source, QPointF(*seed)).intersected(rectangle(bounds))
        local = room.translated(-bounds.topLeft())
        point = QPointF(*seed) - bounds.topLeft()
        # 先保留仍在选框内的标记，移出选框的标记用相交房间内的点替代。
        for p in (point, *_interior_points(local)):
            if not local.contains(p) or any(region.contains(p) for _, region in selected):
                continue
            region = grid_room(result, p)
            if not region.isEmpty():
                selected.append(([p.x(), p.y()], region))
    return [seed for seed, _ in selected]


def derive_asset(source, name, area=None):
    result = deepcopy(source)
    result.id = new_id()
    result.name = name
    result.path = ""
    result.page = -1
    if area is not None:
        bounds = QRectF(area)
        result.width, result.height = area.width(), area.height()
        result.view = None
        result.walls = [clipped for line in source.walls if (clipped := _clip_wall(line, bounds))]
        result.grid.origin_x = (source.grid.origin_x - area.x()) % source.cell_px
        result.grid.origin_y = (source.grid.origin_y - area.y()) % source.cell_px
        result.grid.seeds = _crop_seeds(source, result, bounds)
    return result
