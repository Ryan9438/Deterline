"""房间几何与可达性（17 号计划 B01/F01 前置；2026-11-28 实机窗口产物）。

实机窗口发现：storyline-plan 只校验"坐标在房界内"，不校验**可走地面**——
样例门 (300,120) 在墙内，玩家最近 ~117 > 触发半径 80，计划全绿但游戏里
永远走不到。本模块把只读实例几何转成可走格图：

- 固体识别：对象名 ``obj_solid*`` / ``obj_sdl`` / ``obj_sdr``（本基线房间
  碰撞由这些实例的 sprite bbox 承担；tile 碰撞与计算式移动不在静态模型内，
  报告标 unmodeled）。
- 格图：4px 网格；固体 bbox（含 sprite 原点）向外膨胀玩家半径（默认 10，
  近似 obj_mainchara 半宽/半高）后标记阻挡。
- 可达：从本房间所有门 spawn 点（以及调用方给的额外起点）做 BFS；
  门/ NPC 目标 = 目标点触发半径内是否存在可达自由格（门 80 / npc range）。
- 结论三态：reachable / unreachable（最近可达距离 > 半径）/ on_solid
  （目标点落在固体 bbox 内）/ unmodeled（房间无固体实例或几何探针失败）。

纯几何函数无 UTMT；探针在 storyline.__init__（_room_geometry）。
"""

from collections import deque
from dataclasses import dataclass, field

from .. import errors

CELL = 4                 # 格图分辨率（px）
PLAYER_RADIUS = 10       # 玩家半宽近似（obj_mainchara 约 20x30）
DEFAULT_DOOR_RANGE = 80  # obj_deterline_door Step: point_distance < 80
SOLID_PREFIXES = ("obj_solid", "obj_sdl", "obj_sdr")


def _pkg():
    import sys as _sys
    return _sys.modules[__package__]


@dataclass
class Instance:
    object: str
    x: int
    y: int
    w: int = 0
    h: int = 0
    ox: int = 0
    oy: int = 0
    sx: float = 1.0
    sy: float = 1.0

    def bbox(self) -> tuple[float, float, float, float]:
        """sprite 原点 (ox,oy) 在实例 (x,y)；返回 world bbox。"""
        w = self.w * self.sx
        h = self.h * self.sy
        left = self.x - self.ox * self.sx
        top = self.y - self.oy * self.sy
        return left, top, left + w, top + h


@dataclass
class Target:
    kind: str            # door / npc
    ref: str             # 定义 id
    x: int
    y: int
    radius: int
    note: str = ""


@dataclass
class TargetResult:
    target: Target
    status: str          # reachable / unreachable / on_solid / unmodeled
    nearest: float | None = None
    detail: str = ""
    blockers: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "kind": self.target.kind, "ref": self.target.ref,
            "x": self.target.x, "y": self.target.y,
            "radius": self.target.radius, "status": self.status,
            "nearest_reachable_px": (None if self.nearest is None
                                     else round(self.nearest, 1)),
            "detail": self.detail, "blockers": self.blockers,
        }


def is_solid(name: str) -> bool:
    low = name.lower()
    return any(low.startswith(p) for p in SOLID_PREFIXES)


def _solid_cells(solids: list[Instance], width: int, height: int,
                 radius: int) -> set[tuple[int, int]]:
    blocked: set[tuple[int, int]] = set()
    for inst in solids:
        x0, y0, x1, y1 = inst.bbox()
        if inst.w <= 0 or inst.h <= 0:
            # 无 sprite 的固体：按实例点周围 16x16 近似（保守阻挡）
            x0, y0, x1, y1 = inst.x - 8, inst.y - 8, inst.x + 8, inst.y + 8
        x0 -= radius
        y0 -= radius
        x1 += radius
        y1 += radius
        gx0 = max(0, int(x0 // CELL))
        gy0 = max(0, int(y0 // CELL))
        gx1 = min(width // CELL, int(x1 // CELL))
        gy1 = min(height // CELL, int(y1 // CELL))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                blocked.add((gx, gy))
    return blocked


def _bfs(width: int, height: int, blocked: set[tuple[int, int]],
         starts: list[tuple[int, int]]) -> set[tuple[int, int]]:
    cols = width // CELL + 1
    rows = height // CELL + 1
    seen: set[tuple[int, int]] = set()
    q: deque[tuple[int, int]] = deque()
    for sx, sy in starts:
        cell = (min(cols - 1, max(0, sx // CELL)),
                min(rows - 1, max(0, sy // CELL)))
        # 起点落在固体内：不强行释放（报告为不可达依据）
        if cell in blocked or cell in seen:
            continue
        seen.add(cell)
        q.append(cell)
    while q:
        cx, cy = q.popleft()
        for nx, ny in ((cx + 1, cy), (cx - 1, cy),
                       (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < cols and 0 <= ny < rows:
                if (nx, ny) not in seen and (nx, ny) not in blocked:
                    seen.add((nx, ny))
                    q.append((nx, ny))
    return seen


def _nearest_reachable(seen: set[tuple[int, int]], x: int, y: int,
                       radius: int) -> float | None:
    """目标半径内最近可达格到目标点的距离（无则 None）。"""
    if not seen:
        return None
    r = max(0, radius // CELL)
    cx, cy = x // CELL, y // CELL
    best: float | None = None
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            if (cx + dx, cy + dy) in seen:
                d = ((dx * CELL) ** 2 + (dy * CELL) ** 2) ** 0.5
                if best is None or d < best:
                    best = d
    return best


def analyze_geometry(size: tuple[int, int], instances: list[Instance],
                     targets: list[Target],
                     extra_starts: list[tuple[int, int]] | None = None,
                     player_radius: int = PLAYER_RADIUS) -> dict:
    """房间几何分析（纯函数）。返回 {roomsize, solid_count, starts,
    targets:[TargetResult], unmodeled_reason}。"""
    width, height = size
    if width <= 0 or height <= 0:
        raise errors.ValidationError(f"房间尺寸非法: {size}")
    solids = [i for i in instances if is_solid(i.object)]
    starts = list(extra_starts or [])
    if not solids:
        return {
            "room_size": [width, height], "solid_count": 0,
            "starts": starts, "unmodeled_reason":
                "房间无 obj_solid* 实例（tile/计算式碰撞不在静态模型内）",
            "targets": [TargetResult(t, "unmodeled",
                                     detail="无固体实例，未建模").as_dict()
                        for t in targets],
        }
    if not starts:
        return {
            "room_size": [width, height], "solid_count": len(solids),
            "starts": [], "unmodeled_reason":
                "无可用的进入 spawn 点（门未声明 spawn / 非入口房）",
            "targets": [TargetResult(t, "unmodeled",
                                     detail="无起点，未建模").as_dict()
                        for t in targets],
        }
    blocked = _solid_cells(solids, width, height, player_radius)
    seen = _bfs(width, height, blocked, starts)
    out: list[TargetResult] = []
    for t in targets:
        # 目标点是否落在某个固体 bbox（不膨胀）内
        inside = [i.object for i in solids
                  if i.w > 0 and i.h > 0
                  and i.bbox()[0] <= t.x <= i.bbox()[2]
                  and i.bbox()[1] <= t.y <= i.bbox()[3]]
        if inside:
            out.append(TargetResult(t, "on_solid", nearest=0.0,
                                    detail="目标点落在固体 bbox 内",
                                    blockers=sorted(set(inside))[:4]))
            continue
        near = _nearest_reachable(seen, t.x, t.y, t.radius)
        if near is None:
            out.append(TargetResult(
                t, "unreachable", nearest=None,
                detail=f"触发半径 {t.radius}px 内无可达自由格",
                blockers=sorted({i.object for i in solids})[:6]))
        else:
            out.append(TargetResult(t, "reachable", nearest=near,
                                    detail=f"最近可达格 {near:.1f}px"))
    return {
        "room_size": [width, height], "solid_count": len(solids),
        "starts": starts, "unmodeled_reason": None,
        "targets": [r.as_dict() for r in out],
    }
