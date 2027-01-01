"""从正交印刷网格估计原格边长及两个轴的偏移。返回值使用原图像素。"""

from dataclasses import dataclass

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage


@dataclass(frozen=True)
class GridEstimate:
    cell_px: float
    origin_x: float
    origin_y: float


def grayscale(pixmap):
    """限定扫描分辨率，并去掉 Qt 灰度行末的对齐填充。"""
    image = pixmap.toImage()
    if max(image.width(), image.height()) > 1800:
        image = image.scaled(1800, 1800, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    gray = image.convertToFormat(QImage.Format_Grayscale8)
    buf = gray.constBits().asstring(gray.sizeInBytes())
    return np.frombuffer(buf, np.uint8).reshape(gray.height(), gray.bytesPerLine())[:, :gray.width()]


def _profile(image, step=5):
    # 左右两侧同时比中心亮（或暗）才是细线，降低单边阴影的权重。
    a = image[::max(1, len(image) // 480)].astype(np.int16)
    left = a[:, :-2*step] - a[:, step:-step]
    right = a[:, 2*step:] - a[:, step:-step]
    ridge = np.maximum(np.minimum(left, right), np.minimum(-left, -right))
    values = np.pad(ridge.clip(0, 35).mean(axis=0), step)
    values -= np.convolve(values, np.ones(17) / 17, mode="same")
    values[:4] = values[-4:] = 0
    return values.clip(0, max(0.5, np.percentile(values, 99.5)))


def _peaks(profile):
    # 以像素中心为坐标，二次插值改善低分辨率图片上的亚像素误差。
    mask = (profile[1:-1] > profile[:-2]) & (profile[1:-1] >= profile[2:])
    idx = np.flatnonzero(mask & (profile[1:-1] > max(0.55, profile.std() * 0.8))) + 1
    a, b, c = profile[idx-1], profile[idx], profile[idx+1]
    return idx + 0.5 + 0.5 * (a - c) / (a - 2*b + c), b


def _fit_axis(profile, period):
    x, weight = _peaks(profile)
    if len(x) < 4:
        return None
    # 折叠到单格，在最密集的相位附近拟合。每条格线只允许贡献一个峰。
    bins = round(period)
    phase = np.rint(x % period * bins / period).astype(int) % bins
    hist = np.bincount(phase, weights=weight, minlength=bins)
    origin = np.argmax(hist + 0.7*(np.roll(hist, 1) + np.roll(hist, -1))) * period / bins
    for _ in range(3):
        n = np.rint((x - origin) / period)
        dist = abs(x - origin - n * period)
        tolerance = min(period * 0.15, 4)
        candidates = np.flatnonzero(dist < tolerance)
        rank = weight[candidates] / (1 + (dist[candidates]/tolerance)**2)
        ordered = candidates[np.argsort(-rank)]
        use = ordered[np.unique(n[ordered], return_index=True)[1]]
        if len(use) < max(4, 0.45 * (len(profile)/period - 1)):
            return None
        slope, intercept = np.polyfit(n[use], x[use], 1, w=np.sqrt(weight[use]))
        if abs(slope - period) > tolerance / 2:
            return None
        period, origin = slope, intercept
    # 统计同一相位上有稳定响应的格线，抑制只覆盖偶数行的倍周期。
    residual = x[use] - (origin + n[use] * period)
    quality = np.minimum(1, weight[use] / max(1, profile.std() * 2))
    support = np.sum(quality / (1 + (residual / 1.6)**2))
    return period, origin, support


def _periodic_grid(image, step):
    """用两个方向的自相关寻找间距，再从格线位置校正周期和相位。"""
    profiles = [_profile(image, step), _profile(image.T, step)]
    limit = min(image.shape) // 3
    scores = []
    for p in profiles:
        p = p - p.mean()
        corr = np.correlate(p, p, mode="full")[len(p)-1:len(p)+limit]
        if corr[0] < 1:
            return None
        scores.append(corr / corr[0])
    score = np.mean(scores, axis=0)
    peaks = np.flatnonzero((score[1:-1] > score[:-2]) & (score[1:-1] >= score[2:])) + 1
    peaks = peaks[(peaks >= 7) & (score[peaks] > 0.13)]
    best, result = 0, None
    for lag in peaks[np.argsort(-score[peaks])[:10]]:
        # 单方向的条纹在另一个方向上也可能碰巧对齐几个噪点。
        strongest = max(s[lag] for s in scores)
        if any(s[lag] < max(0.06, 2.5 / np.sqrt(len(p)), 0.18 * s[7:lag+1].max(), 0.14 * strongest)
               for p, s in zip(profiles, scores)):
            continue
        a, b, c = score[lag-1:lag+2]
        period = lag + 0.5 * (a - c) / (a - 2*b + c)
        # 小格子用窄窗口复核，避免将两条格线之间的亮带作为原点。
        axes = profiles if period >= 13 else [_profile(image, 2), _profile(image.T, 2)]
        fits = [_fit_axis(p, period) for p in axes]
        if None in fits:
            continue
        (sx, ox, nx), (sy, oy, ny) = fits
        if abs(sx - sy) > period * 0.025:
            continue
        pitch = (sx + sy) / 2
        # 以图心为锚，将两轴的细微误差均摊到两端。
        phases = [(o + (len(p)/2 - o) * (s - pitch) / s) % pitch
                  for p, (s, o, _) in zip(profiles, fits)]
        # 兼顾匹配的线数和覆盖率，避免墙砖、木板或半格装饰主导结果。
        coverage = min(nx * pitch / image.shape[1], ny * pitch / image.shape[0])
        if coverage < 0.32:
            continue
        rank = min(nx, ny) * coverage * np.sqrt(score[lag])
        if rank > best:
            best = rank
            result = GridEstimate(float(pitch), *map(float, phases))
    return result


def estimate_grid(image):
    """普通印刷地图优先用较宽的采样窗口。密集或浅色的细网格用窄窗口复核。"""
    short = min(image.shape)
    if short < 32:
        return None
    grid = _periodic_grid(image, 5)
    if grid and 32 <= grid.cell_px <= short / 10:
        return grid
    # 细笔画和重复地砖混在一起时，宽窗口有时会跳过一条或多条格线。
    fine = _periodic_grid(image, 2)
    if grid and fine and fine.cell_px < grid.cell_px * 0.8:
        grid = fine
    if grid or short < 160:
        return grid or fine

    # 排除外圈标题、图框和图例，再将局部原点换算到全图。
    y, x = (size // 10 for size in image.shape)
    inner = image[y:-y, x:-x]
    candidates = [g for step in (2, 3, 5) if (g := _periodic_grid(inner, step))]
    if not candidates:
        return fine
    best = min(candidates, key=lambda g: g.cell_px)
    if fine and fine.cell_px < best.cell_px * 0.8:
        return fine
    return GridEstimate(best.cell_px, (best.origin_x + x) % best.cell_px,
                        (best.origin_y + y) % best.cell_px)


def detect_grid(pixmap):
    if pixmap.isNull():
        return None
    image = grayscale(pixmap)
    found = estimate_grid(image)
    if found is None:
        return None
    sx, sy = pixmap.width() / image.shape[1], pixmap.height() / image.shape[0]
    return GridEstimate(found.cell_px * (sx + sy) / 2, found.origin_x * sx, found.origin_y * sy)
