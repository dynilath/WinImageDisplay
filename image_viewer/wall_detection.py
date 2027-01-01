"""在有界分辨率下提取直墙中心线和大块暗区的边界。"""

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from .grid_detection import estimate_grid, grayscale


MAX_WALLS = 500
FINE_PITCH = 36


@dataclass
class _Track:
    first: int
    last: int
    center: float
    samples: list[float]


def _cross_sections(image, cell, threshold, thickness, origin, stride):
    # 沿墙向平均，排除单个墨点和大部分纹理。每隔几个像素取一条垂直于墙的截面。
    radius = max(1, round(cell * 0.13))
    smooth = Image.fromarray(image).filter(ImageFilter.BoxBlur((radius, 0)))
    data = np.asarray(smooth)[:, ::stride].T.astype(np.int16)
    reach = max(2, round(cell * 0.22))
    padded = np.pad(data, ((0, 0), (reach, reach)), mode="edge")
    bright = np.maximum(padded[:, :-2*reach], padded[:, 2*reach:])
    fine = origin is not None and cell < FINE_PITCH
    dark = (data <= threshold) & (data <= np.maximum(14, bright * (0.65 if fine else 0.44)))
    # 墙边的阴影和相邻家具会改变深色带宽度，优先保留带内的深色笔画。
    d = max(1, reach // 2)
    nearby = np.minimum(padded[:, reach-d:-reach-d], padded[:, reach+d:-reach+d])
    dark &= data <= nearby + 16
    # 两端补亮色以便每条暗带都有成对的起止坐标，包括延伸到图边的暗带。
    change = np.diff(dark.astype(np.int8), axis=1, prepend=np.int8(0), append=np.int8(0))
    x, start = np.nonzero(change > 0)
    end = np.nonzero(change < 0)[1]
    width = end - start
    mid = (start + end) / 2
    keep = width >= max(round(thickness), 1)
    if origin is not None:
        keep &= width >= cell * (0.035 if fine else 0.045)
        distance = abs((mid - origin + cell / 2) % cell - cell / 2)
        # 深色粗格线也可能超过最小线宽。只在足够多的截面都有格线时
        # 估计印刷线宽，保留沿格线绘制的较粗墙壁。
        on_grid = distance <= max(1, cell * 0.05)
        strokes = width[on_grid & (width <= cell * 0.18)]
        print_width = np.median(strokes) if len(strokes) > data.size / cell * 0.30 else 0
        keep &= ~on_grid | (width > print_width)

    # 笔画取中心，大片黑底只取朝向较亮区域的边，避免内部出现整排平行线。
    lo = padded[x, start]
    hi = padded[x, end - 1 + 2*reach]
    ink = data[x, mid.astype(int)]
    thin = width < cell * 0.50
    contrast = np.maximum(lo, hi) - ink
    core = keep & thin & (contrast >= 24)
    if origin is not None:
        # 强对比的窄墙可落在原格线上，普通细笔画更可能是格线或家具。
        strong = (ink < 12) | (contrast >= (65 if fine else 90))
        core &= ~on_grid | (width >= cell * 0.075) | strong
        core &= (distance <= cell * 0.16) | (width >= cell * 0.09) | (ink < 12)
        if fine:
            core &= (contrast >= 60) | (ink < 45)
    wide = keep & ~thin & (ink < 24)
    left = wide & (start > 0) & (lo - ink >= 30)
    right = wide & (end < image.shape[0]) & (hi - ink >= 30)
    xs = np.concatenate([x[core], x[left], x[right]]) * stride
    ys = np.concatenate([mid[core], start[left], end[right]])
    order = np.argsort(xs)
    return zip(xs[order].tolist(), ys[order].tolist())


def _lines(image, cell, threshold, thickness, length, origin):
    """沿扫描方向跟踪相近的截面，容忍局部交叉、缺口和轻微抖动。"""
    stride = max(1, round(cell / 16))
    tolerance = max(1, cell * 0.065)
    gap = max(stride + 1, cell * 0.35)
    tracks = []
    active = {}
    for x, y in _cross_sections(image, cell, threshold, thickness, origin, stride):
        key = round(y / tolerance)
        for k in (key, key - 1, key + 1):
            track = active.get(k)
            if track and 0 < x - track.last <= gap and abs(track.center - y) <= tolerance:
                track.last = x
                track.samples.append(y)
                track.center += (y - track.center) / len(track.samples)
                break
        else:
            active[key] = _Track(x, x, y, [y])
            tracks.append(active[key])
    result = []
    for track in tracks:
        span = track.last - track.first + stride
        if span < length or len(track.samples) * stride < span * 0.76:
            continue
        center = float(np.median(track.samples))
        result.append([max(0, track.first - stride), min(image.shape[1], track.last + stride), center])
    return result


def _join(lines, other, extent, cell):
    # 让墙角和 T 形交点闭合。只延伸短缺口，保留门洞。
    tolerance = cell * 0.22
    for line in lines:
        left, right, y = line
        near = [x for a, b, x in other if a - tolerance <= y <= b + tolerance]
        line[0] = max((x for x in near + [0] if left - tolerance <= x <= left), default=left)
        line[1] = min((x for x in near + [extent] if right <= x <= right + tolerance), default=right)


def find_walls(image, cell, threshold, thickness, cells, origin=None):
    """参数和结果均为扫描图坐标，origin 为可选的印刷网格原点。"""
    cell = max(4, min(cell, max(image.shape)))
    length = max(8, round(cell * (1.5 if cells is None else cells)))
    ox, oy = origin or (None, None)
    horiz = _lines(image, cell, threshold, thickness, length, oy)
    vert = _lines(image.T, cell, threshold, thickness, length, ox)
    if cells is None and len(horiz) + len(vert) > MAX_WALLS:
        # 密集缩印图先去掉短碎线，按半格递增，不因扫描顺序截掉地图的一侧。
        cutoff = 2 * cell
        while len(horiz) + len(vert) > MAX_WALLS:
            horiz = [line for line in horiz if line[1] - line[0] >= cutoff]
            vert = [line for line in vert if line[1] - line[0] >= cutoff]
            cutoff += cell / 2
    _join(horiz, vert, image.shape[1], cell)
    _join(vert, horiz, image.shape[0], cell)
    return ([[a, y, b, y] for a, b, y in horiz] +
            [[x, a, x, b] for a, b, x in vert])


def detect_walls(pixmap, cell_px, threshold=None, min_width=None, cells=None):
    """有印刷格时按识别格距扫描，否则沿用素材标尺。返回原图坐标。"""
    if pixmap.isNull():
        return []
    image = grayscale(pixmap)
    sx, sy = pixmap.width() / image.shape[1], pixmap.height() / image.shape[0]
    scale = (sx + sy) / 2
    grid = estimate_grid(image)
    cell = grid.cell_px if grid else cell_px / scale
    origin = (grid.origin_x, grid.origin_y) if grid else None
    # 缩印地图的墙常只剩一两个抗锯齿像素，灰度也比大图的实心墨线高。
    fine = grid is not None and cell < FINE_PITCH
    if threshold is None:
        threshold = 115 if fine else 75
    if min_width is None:
        min_width = 1 if fine else 3
    lines = find_walls(image, cell, threshold, min_width / scale, cells, origin)
    return [[x*sx, y*sy, u*sx, v*sy] for x, y, u, v in lines]
