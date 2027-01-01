"""素材坐标为原图像素，场景坐标为校准比例下的 Qt 屏幕逻辑像素。"""

import json
import math
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4


WORKSPACE_VERSION = 6


def new_id():
    return uuid4().hex


@dataclass
class Grid:
    enabled: bool = False
    # 每个印刷格的单边跨几格 5 尺方格。enabled 只控制补线可见性。
    divisions: int = 1
    only_subdivisions: bool = True
    origin_x: float = 0
    origin_y: float = 0
    color: str = "#ffffff"
    opacity: int = 60
    limited: bool = False
    # 所选房间内的点，修改墙壁时重新计算房间。
    seeds: list[list[float]] = field(default_factory=list)


@dataclass
class SingleView:
    """单图窗口的独立视角。图像标尺取自所属素材。"""
    scale: float = 1
    offset_x: float = 0
    offset_y: float = 0
    rotation: float = 0
    lock_zoom: bool = False
    lock_pan: bool = False
    lock_rotation: bool = False


@dataclass(frozen=True)
class Calibration:
    """素材参考线量一个完整印刷格，屏幕参考线量一枚 5 尺棋子。"""
    image_px: float
    screen_px: float

    def __post_init__(self):
        if not all(math.isfinite(n) and n > 0 for n in (self.image_px, self.screen_px)):
            raise ValueError("校准参考线长度异常")


@dataclass
class Asset:
    name: str
    path: str
    width: int
    height: int
    page: int = -1
    id: str = field(default_factory=new_id)
    cell_px: float | None = None
    calibration: Calibration | None = None
    grid: Grid = field(default_factory=Grid)
    walls: list[list[float]] = field(default_factory=list)
    group: list[str] = field(default_factory=list)
    view: SingleView | None = None

    # 工作区目录在运行时绑定，不写进 JSON。保留外部来源和页码，便于找回缺失的副本。
    _directory = None

    def __post_init__(self):
        if self.cell_px is None:
            self.cell_px = self.calibration.image_px if self.calibration else 100

    def apply_calibration(self, calibration):
        self.calibration = calibration
        self.cell_px = calibration.image_px

    def bind(self, directory):
        if not self.id or not all(ch.isalnum() or ch in "-_" for ch in self.id):
            raise ValueError("素材编号异常")
        self._directory = directory

    @property
    def snapshot(self):
        return self._directory / f"{self.id}.png" if self._directory else None

    @property
    def media(self):
        path = self.snapshot
        if path and path.is_file():
            return str(path), -1
        return self.path, self.page

    @property
    def needs_page(self):
        return self.page < 0 and self.path.lower().endswith(".pdf")

    @property
    def ready(self):
        return self.width > 0 and self.height > 0 and not self.needs_page

    @property
    def play_cell_px(self):
        """一格 5 尺在原图中的像素宽度。"""
        return self.cell_px / self.grid.divisions

    @property
    def display_scale(self):
        return self.calibration.screen_px / self.play_cell_px if self.calibration else 1.0


@dataclass
class Spell:
    kind: str
    feet: int
    opacity: int = 70

    def __post_init__(self):
        if (not isinstance(self.kind, str) or self.kind not in SPELLS
                or type(self.feet) is not int or not 1 <= self.feet <= 1000
                or type(self.opacity) is not int or not 1 <= self.opacity <= 100):
            raise ValueError("法术范围参数异常")


# 名称、几何形状、默认尺数。按一枚棋子占 5 尺绘制。
SPELLS = {
    "circle": ("圆形", "circle", 20), "cone": ("锥形", "cone", 30),
    "line": ("直线", "line", 60), "square": ("方形", "square", 10),
    "mist": ("隐雾", "circle", 20), "tentacles": ("黑触手", "circle", 20),
    "web": ("蛛网", "circle", 20), "fire": ("火墙", "line", 30),
    "poison": ("毒云", "circle", 20), "darkness": ("黑暗", "circle", 15),
}


@dataclass
class Layer:
    asset_id: str
    x: float
    y: float
    rotation: int = 0
    spell: Spell | None = None
    locked: bool = False


@dataclass
class Scene:
    name: str = "场景 1"
    id: str = field(default_factory=new_id)
    layers: list[Layer] = field(default_factory=list)
    # 每次框选保留独立的奇偶填充轮廓，揭开后保存剩余部分。
    fog: list[list[list[list[float]]]] = field(default_factory=list)
    center_x: float = 0
    center_y: float = 0
    locked: bool = False


@dataclass
class Workspace:
    assets: dict[str, Asset] = field(default_factory=dict)
    scenes: list[Scene] = field(default_factory=lambda: [Scene()])
    active: int = 0
    auto_check: bool = True
    legacy_imported: bool = False
    version: int = WORKSPACE_VERSION
    folders: list[list[str]] = field(default_factory=list)

    @property
    def scene(self):
        return self.scenes[self.active]

    @classmethod
    def load(cls, path: Path):
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        version = data.get("version")
        if version not in range(1, WORKSPACE_VERSION + 1):
            raise ValueError("无法读取此版本的场景文件")
        if version < 3:
            _migrate_scale(data)
        for key, a in data["assets"].items():
            if version < 5:
                # 旧版未开启补线时仍默认保存 2 等分。旧校准线量的是棋子宽度。
                grid = a["grid"]
                grid["divisions"] = grid.get("divisions", 2) if grid.get("enabled") else 1
                calibration = a.get("calibration")
                if calibration:
                    if grid["divisions"] == 1:
                        a["cell_px"] = calibration["image_px"]
                    else:
                        # 已细分的旧素材，原图格距仍表示完整大格。
                        calibration["image_px"] = a["cell_px"]
            a["grid"] = Grid(**a["grid"])
            if a.get("calibration") is not None:
                a["calibration"] = Calibration(**a["calibration"])
            if a.get("view") is not None:
                a["view"] = SingleView(**a["view"])
            asset = Asset(**a)
            asset.bind(path.parent / "assets")
            pending = asset.view is not None and asset.width == asset.height == 0
            if (asset.id != key or asset.cell_px <= 0
                    or not (asset.ready or pending)
                    or not 1 <= asset.grid.divisions <= 20):
                raise ValueError("素材数据异常")
            data["assets"][key] = asset
        scenes = []
        for s in data["scenes"]:
            for item in s["layers"]:
                if item.get("spell") is not None:
                    item["spell"] = Spell(**item["spell"])
                    if item["asset_id"]:
                        raise ValueError("法术图层不能引用图片")
                elif item["asset_id"] not in data["assets"] or not data["assets"][item["asset_id"]].ready:
                    raise ValueError("场景素材引用异常")
            s["layers"] = [Layer(**item) for item in s["layers"]]
            s.pop("zoom", None)
            scenes.append(Scene(**s))
        data["scenes"] = scenes
        if not 0 <= data["active"] < len(scenes):
            raise ValueError("场景索引异常")
        data["version"] = WORKSPACE_VERSION
        workspace = cls(**data)
        if version < WORKSPACE_VERSION:
            workspace._upgrade_source = (path, version)
        return workspace

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        source = getattr(self, "_upgrade_source", None)
        if source and source[0] == path and path.exists():
            backup = path.with_suffix(f".v{source[1]}.json")
            if not backup.exists():
                shutil.copyfile(path, backup)
            del self._upgrade_source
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


def _migrate_scale(data):
    """旧场景以毫米存储。等比换算所有桌面坐标，原图上的格线、墙和选区不动。"""
    dpi = data.pop("screen_dpi", 96)
    if not math.isfinite(dpi) or dpi <= 0:
        raise ValueError("旧版屏幕标尺异常")
    factor = dpi / 25.4
    for asset in data["assets"].values():
        view = asset.get("view") or {}
        single_dpi = view.pop("screen_dpi", 0)
        calibrated = view.pop("calibrated", False)
        # 已做过双线校准的素材沿用其独立比例。其余保留旧场景里的实际显示大小。
        ppmm = single_dpi / 25.4 if calibrated and single_dpi > 0 else factor
        # v1、v2 的毫米数对应原图大格，换算为 5 尺棋子直径。
        grid = asset["grid"]
        divisions = grid.get("divisions", 2) if grid.get("enabled") else 1
        if not 1 <= divisions <= 20:
            raise ValueError("素材网格等分数异常")
        asset["calibration"] = dict(image_px=asset["cell_px"], screen_px=asset.pop("cell_mm") * ppmm / divisions)
    for scene in data["scenes"]:
        scene["center_x"] *= factor
        scene["center_y"] *= factor
        for layer in scene["layers"]:
            layer["x"] *= factor
            layer["y"] *= factor
        for rings in scene["fog"]:
            for ring in rings:
                for point in ring:
                    point[0] *= factor
                    point[1] *= factor
