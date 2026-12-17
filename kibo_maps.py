"""Read local route and map data for special Kibo searches."""

from dataclasses import dataclass
import json
from math import isfinite
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from engine import RouteError


REGIONS = {"xysg": "新芽山谷", "fls": "弗利斯城邦"}
METERS_PER_PIXEL = {"xysg": 2100 / 8192, "fls": 2500 / 8192}
DEFAULT_ARCHIVE = Path.home() / "Downloads" / "kibo-routes.zip"
SCENES = {100: "xysg", 101: "fls"}
MAP_DATA = "apmap/maps/susu/map.json"
MINIMAP_MARK = "apmap/assets/special_kibo_minimap.png"
MAX_ASSET_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class Waypoint:
    x: float
    y: float
    scan: bool
    stroke_start: bool
    mount: bool


@dataclass(frozen=True)
class Altitude:
    x: float
    y: float
    key: str
    seconds: float
    hover: bool


@dataclass(frozen=True)
class Segment:
    name: str
    region: str
    arrive_m: float
    waypoints: tuple[Waypoint, ...]
    actions: tuple[Altitude, ...]


@dataclass(frozen=True)
class Transfer:
    x: float
    y: float
    name: str
    kind: str
    target_region: str | None


def position(item):
    x, y = float(item["x"]), float(item["y"])
    if not (0 <= x < 8192 and 0 <= y < 8192):
        raise ValueError("坐标超出地图")
    return x, y


def rows(columns):
    return (dict(zip(columns["$col"], row, strict=True)) for row in zip(*columns["c"], strict=True))


class KiboBundle:
    def __init__(self, path):
        self.path = Path(path).expanduser()
        self._archive = None
        self._files = {}
        self._transfers = None

    def __enter__(self):
        try:
            archive = ZipFile(self.path)
        except (OSError, BadZipFile) as exc:
            raise RouteError(f"打不开搜寻素材包 {self.path.name}，请选择可读取的地图与航线 ZIP。") from exc
        self._archive = archive
        try:
            roots = [info.filename[:-len(MAP_DATA)] for info in archive.infolist()
                     if info.filename == MAP_DATA or info.filename.endswith("/" + MAP_DATA)]
            if len(roots) != 1:
                raise RouteError("素材包缺少可识别的地图数据。")
            root = roots[0]
            self._files = {info.filename[len(root):]: info for info in archive.infolist()
                           if info.filename.startswith(root) and not info.is_dir()}
            if MINIMAP_MARK not in self._files:
                raise RouteError("素材包缺少特殊奇波的小地图标记。")
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        self._archive.close()
        self._archive = None
        self._files.clear()
        self._transfers = None

    def members(self, prefix):
        return tuple(sorted(name for name in self._files if name.startswith(prefix)))

    def read(self, relative):
        if self._archive is None:
            raise RuntimeError("素材包尚未打开")
        info = self._files.get(relative)
        if info is None:
            raise RouteError(f"素材包缺少 {relative}。")
        if info.file_size > MAX_ASSET_BYTES:
            raise RouteError(f"素材包中的 {relative} 超出大小限制。")
        try:
            return self._archive.read(info)
        except (OSError, RuntimeError, BadZipFile) as exc:
            raise RouteError(f"无法读取素材包中的 {relative}。") from exc

    def segments(self, region):
        pattern = re.compile(rf"assets/routes/full/full-{re.escape(region)}-\d+\.json")
        paths = [name for name in self.members("assets/routes/full/") if pattern.fullmatch(name)]
        if not paths or not self.members(f"apmap/maps/tiles/{region}/"):
            raise RouteError(f"素材包缺少{REGIONS[region]}的航线或地图图块。")
        return tuple(self._segment(path, region) for path in paths)

    def _segment(self, path, region):
        try:
            data = json.loads(self.read(path))
            arrive_m = float(data["arrive_m"])
            if data["region"] != region or not 1 <= arrive_m <= 60:
                raise ValueError("区域或到达半径不匹配")
            points = tuple(Waypoint(*position(point), point.get("scan", True) is True,
                                    point.get("stroke_start") is True, point.get("mount") is True)
                           for point in data["waypoints"])
            actions = tuple(Altitude(*position(action), action["key"], float(action["dur"]),
                                     action.get("hover") is True) for action in data.get("actions", ()))
            if not 2 <= len(points) <= 4000 or any(action.key not in ("up", "down") or
                                                    not 0 < action.seconds <= 16 for action in actions):
                raise ValueError("航点或升降动作无效")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise RouteError(f"素材包中的航线 {Path(path).name} 无效。") from exc
        return Segment(Path(path).stem, region, arrive_m, points, actions)

    def transfers(self, region):
        if self._transfers is None:
            try:
                data = json.loads(self.read(MAP_DATA))
                entities = tuple(rows(data["entities"]))
                gathered = {name: [] for name in REGIONS}
                for row in rows(data["spots"]["transfer"]):
                    actual = SCENES.get(row["scene"])
                    if actual is None:
                        continue
                    item = entities[row["e"]]
                    kind = item.get("sub")
                    if kind in ("transfer", "subTransfer", "sceneBorderTransfer"):
                        x, y = float(row["x"]), float(row["y"])
                        if isfinite(x) and isfinite(y) and 0 <= x < 8192 and 0 <= y < 8192:
                            name = item["name"]
                            target = SCENES.get(row["targetScene"])
                            if kind == "sceneBorderTransfer":
                                target = next((key for key, title in REGIONS.items() if title == name), None)
                            gathered[actual].append(Transfer(x, y, name, kind, target))
                self._transfers = {name: tuple(items) for name, items in gathered.items()}
            except (IndexError, KeyError, TypeError, ValueError, OverflowError) as exc:
                raise RouteError("素材包内的星脉节点数据无效。") from exc
        return self._transfers[region]
