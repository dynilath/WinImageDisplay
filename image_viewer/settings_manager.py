"""设置数据模型与 JSON 持久化管理。"""

import json
import os
import re
from dataclasses import dataclass, field, asdict
from typing import List, Optional


@dataclass
class ViewSettings:
    """单组视图设置：记录图片、缩放、位置、锁定与校准状态。"""

    name: str = "未命名"
    image_path: str = ""
    scale: float = 1.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    rotation: float = 0.0
    lock_zoom: bool = False
    lock_pan: bool = False
    lock_rotation: bool = False
    # 校准结果：图片像素对应现实长度 (mm/px)
    image_mm_per_px: float = 0.0
    # 校准结果：屏幕 DPI (px/英寸)
    screen_dpi: float = 0.0
    # 校准是否已完成
    calibrated: bool = False
    pdf_page: int = -1


@dataclass
class SettingsGroup:
    """树状分组节点，可包含子分组与设置项。"""

    name: str = "分组"
    groups: List["SettingsGroup"] = field(default_factory=list)
    items: List[ViewSettings] = field(default_factory=list)


class SettingsManager:
    """管理整个设置树，并持久化到 JSON 文件。"""

    def __init__(self, config_path: Optional[str] = None):
        if config_path is None:
            # 默认存放到用户目录下，便于打包后也能写入
            base = os.path.join(os.path.expanduser("~"), ".image_display")
            os.makedirs(base, exist_ok=True)
            config_path = os.path.join(base, "settings.json")
        self.config_path = config_path
        self.root: SettingsGroup = SettingsGroup(name="根")
        self.load()

    # ---------- 持久化 ----------
    def load(self):
        """从 JSON 文件加载设置树。"""
        if not os.path.exists(self.config_path):
            self.root = SettingsGroup(name="根")
            return
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.root = self._dict_to_group(data)
        except Exception:
            self.root = SettingsGroup(name="根")

    def save(self):
        """保存设置树到 JSON 文件。"""
        data = self._group_to_dict(self.root)
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ---------- 序列化辅助 ----------
    def _group_to_dict(self, group: SettingsGroup) -> dict:
        return {
            "name": group.name,
            "groups": [self._group_to_dict(g) for g in group.groups],
            "items": [asdict(i) for i in group.items],
        }

    def _dict_to_group(self, data: dict) -> SettingsGroup:
        group = SettingsGroup(name=data.get("name", "分组"))
        for gd in data.get("groups", []):
            group.groups.append(self._dict_to_group(gd))
        for item in data.get("items", []):
            if "pdf_page" not in item and item.get("image_path", "").lower().endswith(".pdf"):
                page = re.search(r"\(第(\d+)页\)$", item.get("name", ""))
                if page:
                    item["pdf_page"] = int(page[1]) - 1
            group.items.append(ViewSettings(**item))
        return group

    # ---------- 树操作 ----------
    def add_group(self, parent: SettingsGroup, name: str) -> SettingsGroup:
        """在 parent 下新建分组，返回新分组。"""
        new_group = SettingsGroup(name=name)
        parent.groups.append(new_group)
        self.save()
        return new_group

    def add_item(self, group: SettingsGroup, item: ViewSettings):
        """在 group 下添加设置项。"""
        group.items.append(item)
        self.save()

    def remove_item(self, group: SettingsGroup, item: ViewSettings):
        """从 group 移除设置项。"""
        if item in group.items:
            group.items.remove(item)
            self.save()

    def remove_group(self, parent: SettingsGroup, group: SettingsGroup):
        """从 parent 移除子分组。"""
        if group in parent.groups:
            parent.groups.remove(group)
            self.save()
