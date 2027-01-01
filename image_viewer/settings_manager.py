"""旧版 settings.json 的只读迁移。迁移标记与素材一起写入 workspace.json。"""

import json
import math
import re
from dataclasses import fields
from pathlib import Path

import pymupdf
from PyQt5.QtGui import QImageReader

from .pdf_selector import FULL_DPI
from .workspace import Asset, Calibration, SingleView


def _entries(group, folders, parents=()):
    for item in group.get("items", []):
        yield parents, item
    for child in group.get("groups", []):
        path = (*parents, child.get("name") or "分组")
        if list(path) not in folders:
            folders.append(list(path))
        yield from _entries(child, folders, path)


def source_info(path, page):
    """只读尺寸，不为迁移加载整张地图。未知的多页 PDF 等待首次使用时选页。"""
    if not Path(path).is_file():
        return page, 0, 0
    if path.lower().endswith(".pdf"):
        try:
            with pymupdf.open(path) as doc:
                if page < 0 and len(doc) == 1:
                    page = 0
                if not 0 <= page < len(doc):
                    return -1, 0, 0
                scale = FULL_DPI / 72
                size = (doc[page].rect * pymupdf.Matrix(scale, scale)).irect
                return page, size.width, size.height
        except (RuntimeError, ValueError, OSError):
            return page, 0, 0
    size = QImageReader(path).size()
    return (-1, size.width(), size.height()) if not size.isEmpty() else (-1, 0, 0)


def migrate_settings(workspace, path):
    """每条视图记录单独保留。即使用户后来移除素材，也不再从备份中导入。"""
    if workspace.legacy_imported or not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    assets = {}
    sizes = {}
    folders = list(workspace.folders)
    for group, item in _entries(data, folders):
        source = item["image_path"]
        name = item.get("name") or Path(source).name or "未命名"
        page = -1
        if source.lower().endswith(".pdf"):
            page = int(item.get("pdf_page", -1))
            if page < 0:
                match = re.search(r"[（(]\s*第\s*(\d+)\s*页\s*[)）]\s*$", name)
                if match:
                    page = int(match[1]) - 1
        key = source, page
        if key not in sizes:
            sizes[key] = source_info(source, page)
        page, width, height = sizes[key]
        view = SingleView(**{f.name: item[f.name] for f in fields(SingleView) if f.name in item})
        asset = Asset(name, source, width, height, page, group=list(group), view=view)
        mm_per_px = float(item.get("image_mm_per_px", 0))
        if math.isfinite(mm_per_px) and mm_per_px > 0:
            dpi = float(item.get("screen_dpi", 0))
            dpi = dpi if math.isfinite(dpi) and dpi > 0 else 96
            asset.cell_px = 50.8 / mm_per_px
            asset.calibration = Calibration(asset.cell_px, 50.8 * dpi / 25.4)
        assets[asset.id] = asset

    workspace.assets.update(assets)
    workspace.folders = folders
    workspace.legacy_imported = True
    return len(assets)
