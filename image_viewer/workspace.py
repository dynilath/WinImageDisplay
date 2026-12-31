"""素材坐标为原图像素，场景坐标为桌面毫米。文件中只保存引用和几何数据。"""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4


def new_id():
    return uuid4().hex


@dataclass
class Grid:
    enabled: bool = False
    divisions: int = 2
    only_subdivisions: bool = True
    origin_x: float = 0
    origin_y: float = 0
    color: str = "#ffffff"
    opacity: int = 60
    limited: bool = False
    # 所选房间内的点，修改墙壁时重新计算房间。
    seeds: list[list[float]] = field(default_factory=list)


@dataclass
class Asset:
    name: str
    path: str
    width: int
    height: int
    page: int = -1
    id: str = field(default_factory=new_id)
    cell_px: float = 100
    cell_mm: float = 50.8
    grid: Grid = field(default_factory=Grid)
    walls: list[list[float]] = field(default_factory=list)

    @property
    def mm_per_px(self):
        return self.cell_mm / self.cell_px


@dataclass
class Layer:
    asset_id: str
    x: float
    y: float
    rotation: int = 0


@dataclass
class Scene:
    name: str = "场景 1"
    id: str = field(default_factory=new_id)
    layers: list[Layer] = field(default_factory=list)
    # 每次框选保留独立的奇偶填充轮廓，揭开后保存剩余部分。
    fog: list[list[list[list[float]]]] = field(default_factory=list)
    center_x: float = 0
    center_y: float = 0
    zoom: float = 1
    locked: bool = False


@dataclass
class Workspace:
    assets: dict[str, Asset] = field(default_factory=dict)
    scenes: list[Scene] = field(default_factory=lambda: [Scene()])
    active: int = 0
    screen_dpi: float = 96
    auto_check: bool = True
    version: int = 1

    @property
    def scene(self):
        return self.scenes[self.active]

    @classmethod
    def load(cls, path: Path):
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != 1:
            raise ValueError("无法读取此版本的场景文件")
        for key, a in data["assets"].items():
            a["grid"] = Grid(**a["grid"])
            asset = Asset(**a)
            if (asset.id != key or min(asset.cell_mm, asset.cell_px, asset.width, asset.height) <= 0
                    or not 1 <= asset.grid.divisions <= 20):
                raise ValueError("素材数据异常")
            data["assets"][key] = asset
        scenes = []
        for s in data["scenes"]:
            s["layers"] = [Layer(**item) for item in s["layers"]]
            if s["zoom"] <= 0 or any(item.asset_id not in data["assets"] for item in s["layers"]):
                raise ValueError("场景比例或素材引用异常")
            scenes.append(Scene(**s))
        data["scenes"] = scenes
        if not 0 <= data["active"] < len(scenes) or data["screen_dpi"] <= 0:
            raise ValueError("场景或屏幕标尺异常")
        return cls(**data)

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # 同目录写入后替换，即使中途断电或磁盘写满也不先清空上一份场景。
        tmp = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        )
        try:
            with tmp:
                json.dump(asdict(self), tmp, ensure_ascii=False, allow_nan=False)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
