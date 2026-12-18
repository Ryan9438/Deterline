"""D03 可视推演纯函数模块（17 号计划 D03 后端）。

纯 JSON 进 / JSON 出：无 IO、无网络、无写盘、无子进程。所有视图输出
统一带 versioned schema（deterline.visual/v1），输入请求使用
deterline.visual-request/v1；bundle 输出 deterline.visual-bundle/v1。

六种视图：
- route：v2 定义 → 房间图（门/可达性/死路/分组）+ 任务图（states 或
  按 order 合成的占位链）；可选 defn_text_b 做图差异。
- room：房间尺寸/视口/实体触发框/风险（overlap/offscreen/out_of_bounds）
  + 原创示意框或严格校验的内联 PNG 背景（不接受 SVG/URL/本地路径）。
- session：用 Storyline QuestMachine 同一真相源模拟 trace（trigger/
  reenter/save/load），可比较 trace_b 首次分叉。
- text：对话框文本折页/控制序列/字形覆盖/选择行与头像空间/预览身份。
- diff：O7 结构化差异规范化（五类资源）+ expected 对比 + A/B 并排 +
  evidence gap + 双向 links；兼容旧版/旧键名，拒绝未知新 schema。
- receipt：build/apply/undo 回执阶段链、hash continuity、备份点、
  脱敏 basename 与只读下一步建议。

本模块不读取任何真实游戏/存档文件；尺寸缺省以 synthetic_default 明示，
图形/坐标结论均为静态推演，实机渲染与可达性待前台验证。
"""

import base64
import binascii
import copy
import hashlib
import json
import math
import re
import sys

from . import errors, storyline
from .storyline import state as storyline_state
from .storyline import yaml_min

VISUAL_SCHEMA = "deterline.visual/v1"
REQUEST_SCHEMA = "deterline.visual-request/v1"
BUNDLE_SCHEMA = "deterline.visual-bundle/v1"

VIEW_KINDS = ("route", "room", "session", "text", "diff", "receipt")
REQUEST_KINDS = VIEW_KINDS + ("bundle",)

_DEFAULT_LINE_WIDTH_ZH = 23
_DEFAULT_LINE_WIDTH_EN = 35
_DIALOG_WIDTH_PX = 285
_MAX_CHOICE_LINES = 3
_MAX_BASE_MAP_BYTES = 1024 * 1024
MAX_BUNDLE_REQUESTS = 16
_MAX_BUNDLE_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_BUNDLE_REQUEST_BYTES = 2 * 1024 * 1024
MAX_VISUAL_REQUEST_BYTES = MAX_BUNDLE_REQUEST_BYTES
MAX_VISUAL_DEFN_BYTES = 512 * 1024
MAX_VISUAL_ROOMS = 512
MAX_VISUAL_NPCS = 2000
MAX_VISUAL_DOORS = 2000
MAX_VISUAL_STATES = 256
MAX_VISUAL_TRACE_EVENTS = 1000
MAX_VISUAL_FIELD_BYTES = 200 * 1024
MAX_VISUAL_TEXT_TOTAL_BYTES = 200 * 1024
MAX_VISUAL_TITLE_CHARS = 200
MAX_ROOM_RISKS = 500
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_DOOR_RADIUS = 80
_SYNTHETIC_ROOM_SIZE = (320, 240)
_AVATAR_RESERVED_PX = 56
_BUILD_SCHEMAS = (
    "deterline.storyline-build/v1",
    "deterline.storyline-build/v2",
)
_APPLY_SCHEMA = "deterline.storyline-apply/v1"
_RECEIPT_STAGES = ("build", "apply", "undo")
_UNKNOWN_SCHEMA = "<unknown-schema>"
_STATUS_ORDER = ("ok", "missing", "error", "undone", "unknown")
_CATEGORIES = ("rooms", "instances", "text", "script", "fonts")
_CATEGORY_LABELS = {
    "rooms": "房间",
    "instances": "实例",
    "text": "文本（strings）",
    "script": "代码（script）",
    "fonts": "字体",
}
_LEGEND_ENCODING = "text+glyph+pattern，不只靠颜色"


def _tool_version() -> str:
    return sys.modules[__package__].__version__


def _canonical_json(value) -> str:
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise errors.ValidationError(
            f"输入不是可规范化的 JSON 数据: {exc}") from None


def _assert_finite_values(value, where: str = "request") -> None:
    """递归拒绝输入中的 NaN / Infinity 等非有限浮点数。"""
    if isinstance(value, bool):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise errors.ValidationError(
                f"{where} 含非有限数值（NaN/Infinity），拒绝")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, float) and not math.isfinite(key):
                raise errors.ValidationError(
                    f"{where} 的键含非有限数值（NaN/Infinity），拒绝")
            _assert_finite_values(item, f"{where}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_finite_values(item, f"{where}[{index}]")
        return


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_canonical(value) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _dedupe_sorted(values):
    return sorted(set(values), key=lambda x: str(x))


def _require_mapping(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise errors.ValidationError(
            f"{where} 必须是 JSON 对象（收到 {type(value).__name__}）")
    return value


def _require_list(value, where: str) -> list:
    if not isinstance(value, list):
        raise errors.ValidationError(
            f"{where} 必须是列表（收到 {type(value).__name__}）")
    return value


def _require_str(value, where: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not value and not allow_empty):
        raise errors.ValidationError(f"{where} 必须是非空字符串")
    return value


def _require_int(value, where: str, *, minimum=None, maximum=None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise errors.ValidationError(
            f"{where} 必须是整数（收到 {value!r}）")
    if minimum is not None and value < minimum:
        raise errors.ValidationError(
            f"{where} 必须 ≥ {minimum}（收到 {value}）")
    if maximum is not None and value > maximum:
        raise errors.ValidationError(
            f"{where} 必须 ≤ {maximum}（收到 {value}）")
    return value


def _require_bool(value, where: str) -> bool:
    if not isinstance(value, bool):
        raise errors.ValidationError(
            f"{where} 必须是布尔（收到 {value!r}）")
    return value


def _legend(entries) -> list:
    out = []
    for key, label, glyph, pattern, text in entries:
        out.append({
            "key": key,
            "label": label,
            "glyph": glyph,
            "pattern": pattern,
            "text": text,
        })
    return out


def _a11y(summary: str) -> dict:
    return {"summary": summary, "encoding": _LEGEND_ENCODING}


def _validate_doc_limits(doc: dict, where: str) -> None:
    """请求级规模上限 fail-closed（可定位消息）。"""
    rooms = doc.get("rooms") or {}
    npcs = doc.get("npcs") or {}
    doors = doc.get("doors") or {}
    if len(rooms) > MAX_VISUAL_ROOMS:
        raise errors.ValidationError(
            f"{where}.defn_text.rooms 数量 {len(rooms)} 超过上限 "
            f"{MAX_VISUAL_ROOMS}（请求级规模上限，fail-closed 拒绝）")
    if len(npcs) > MAX_VISUAL_NPCS:
        raise errors.ValidationError(
            f"{where}.defn_text.npcs 数量 {len(npcs)} 超过上限 "
            f"{MAX_VISUAL_NPCS}（请求级规模上限，fail-closed 拒绝）")
    if len(doors) > MAX_VISUAL_DOORS:
        raise errors.ValidationError(
            f"{where}.defn_text.doors 数量 {len(doors)} 超过上限 "
            f"{MAX_VISUAL_DOORS}（请求级规模上限，fail-closed 拒绝）")
    states = doc.get("states")
    if isinstance(states, dict) and isinstance(states.get("map"), dict):
        if len(states["map"]) > MAX_VISUAL_STATES:
            raise errors.ValidationError(
                f"{where}.defn_text.states 数量 {len(states['map'])} 超过上限 "
                f"{MAX_VISUAL_STATES}（请求级规模上限，fail-closed 拒绝）")
    total_bytes = 0
    for nid in sorted(npcs):
        spec = npcs[nid]
        if not isinstance(spec, dict):
            continue
        for key in ("prompt", "yes_text", "no_text"):
            val = spec.get(key)
            if not isinstance(val, str):
                continue
            nbytes = len(val.encode("utf-8"))
            if nbytes > MAX_VISUAL_FIELD_BYTES:
                raise errors.ValidationError(
                    f"{where}.defn_text.npcs.{nid}.{key} 文本字段 "
                    f"{nbytes} 字节超过单字段上限 {MAX_VISUAL_FIELD_BYTES} "
                    "字节（请求级规模上限，fail-closed 拒绝）")
            total_bytes += nbytes
    if total_bytes > MAX_VISUAL_TEXT_TOTAL_BYTES:
        raise errors.ValidationError(
            f"{where}.defn_text 文本字段总长 {total_bytes} 字节超过上限 "
            f"{MAX_VISUAL_TEXT_TOTAL_BYTES} 字节（请求级规模上限，"
            "fail-closed 拒绝）")


def _parse_v2_defn(text, where: str) -> dict:
    if not isinstance(text, str):
        raise errors.ValidationError(f"{where}.defn_text 必须是字符串")
    if not text.strip():
        raise errors.ValidationError(f"{where}.defn_text 不能为空")
    text_bytes = len(text.encode("utf-8"))
    if text_bytes > MAX_VISUAL_DEFN_BYTES:
        raise errors.ValidationError(
            f"{where}.defn_text {text_bytes} 字节超过定义文本上限 "
            f"{MAX_VISUAL_DEFN_BYTES} 字节（请求级规模上限，fail-closed 拒绝）")
    try:
        doc = storyline._read_definition_v2(text)
    except errors.DeterlineError as exc:
        raise errors.ValidationError(
            f"{where}.defn_text 解析拒绝: {exc}") from None
    except (yaml_min.YamlMinError, ValueError, TypeError) as exc:
        raise errors.ValidationError(
            f"{where}.defn_text 解析拒绝: {exc}") from None
    except Exception as exc:  # 防御：不让异常 traceback 穿出纯函数层
        raise errors.ValidationError(
            f"{where}.defn_text 解析失败: {exc}") from None
    _validate_doc_limits(doc, where)
    return doc


def _request_kind(request: dict) -> str:
    kind = request.get("kind")
    if not isinstance(kind, str) or not kind:
        raise errors.ValidationError("request.kind 必须是字符串（六种视图或 bundle）")
    if kind not in REQUEST_KINDS:
        raise errors.ValidationError(
            f"request.kind 不支持: {kind!r}（支持: {list(REQUEST_KINDS)}）")
    return kind


_REQUEST_ALLOWED_KEYS = {
    "route": frozenset(
        {"schema", "kind", "defn_text", "defn_text_b", "options"}),
    "room": frozenset(
        {"schema", "kind", "defn_text", "plan", "options"}),
    "session": frozenset(
        {"schema", "kind", "defn_text", "trace", "trace_b", "options"}),
    "text": frozenset({"schema", "kind", "defn_text", "options"}),
    "diff": frozenset(
        {"schema", "kind", "structured", "expected", "structured_b",
         "sample_scope", "sample_scope_b", "links", "plan"}),
    "receipt": frozenset(
        {"schema", "kind", "receipts", "options", "stage"}),
    "bundle": frozenset(
        {"schema", "kind", "requests", "title"}),
}


def _validate_request_keys(request: dict, kind: str) -> None:
    allowed = _REQUEST_ALLOWED_KEYS[kind]
    unknown = sorted(set(request) - allowed)
    if unknown:
        raise errors.ValidationError(
            f"{kind} 请求未知顶层字段: {unknown}（kind={kind!r}；"
            f"允许顶层键: {sorted(allowed)}）")


def _validate_request_envelope(request) -> tuple:
    if not isinstance(request, dict):
        raise errors.ValidationError(
            f"visual request 必须是 JSON 对象（收到 {type(request).__name__}）")
    _assert_finite_values(request, "request")
    if "schema" in request and request.get("schema") is not None:
        if request.get("schema") != REQUEST_SCHEMA:
            raise errors.ValidationError(
                f"request.schema 必须是 {REQUEST_SCHEMA}（收到 "
                f"{request.get('schema')!r}）——版本漂移拒绝")
    kind = _request_kind(request)
    _validate_request_keys(request, kind)
    canonical = _canonical_json(request)
    if kind != "bundle":
        req_bytes = len(canonical.encode("utf-8"))
        if req_bytes > MAX_VISUAL_REQUEST_BYTES:
            raise errors.ValidationError(
                f"{kind} 请求 JSON {req_bytes} 字节超过请求体上限 "
                f"{MAX_VISUAL_REQUEST_BYTES} 字节（请求级规模上限，"
                "fail-closed 拒绝）")
    return kind, _sha256_text(canonical)


# ---------------------------------------------------------------------------
# route：房间图 + 任务图 + 可选图差异
# ---------------------------------------------------------------------------

_ROUTE_LEGEND = [
    ("start", "起点房间", "▶", "solid", "默认起点（首个 npc 房间或 rooms 首项）"),
    ("goal", "目标房间", "★", "double", "options.goals 声明的目标"),
    ("reachable", "可达", "●", "solid", "从起点沿未关闭门可达"),
    ("unreachable", "不可达", "○", "dotted", "从起点不可达"),
    ("dead_end", "死路", "■", "crosshatch",
     "可达且无可用出边：房间死路需非起点/目标；任务终态（含 goals）表示可达且"
     "无可用的下一步"),
    ("door.directed", "单向门", "→", "solid-arrow", "无反向门"),
    ("door.bidirectional", "双向门", "↔", "double-arrow", "存在反向门（同一对房间任意门）"),
    ("door.closed", "关闭门", "⊘", "dashed", "options.closed_doors 声明关闭"),
    ("task.synthetic", "合成任务链", "⋯", "dotted", "无 states 时按 order 合成的占位链"),
    ("group.collapsed", "折叠分组", "▣", "boxed", "options.collapse 标记默认折叠（跨组边保留）"),
]


def _route_group_map(options: dict) -> dict:
    mapping = {}
    for key in ("chapters", "groups"):
        value = options.get(key)
        if value is None:
            continue
        if not isinstance(value, dict):
            raise errors.ValidationError(
                f"options.{key} 必须是映射（ref/id → 章节/作用域名）")
        for k, v in value.items():
            if not isinstance(k, str) or not k:
                raise errors.ValidationError(f"options.{key} 的键必须是非空字符串")
            if not isinstance(v, str) or not v:
                raise errors.ValidationError(
                    f"options.{key}.{k} 必须是非空字符串（分组名）")
            if k in mapping and mapping[k] != v:
                other = "options.groups" if key == "chapters" else "options.chapters"
                raise errors.ValidationError(
                    f"route.options.{key} 与 {other} 对同一引用 {k!r} 分组冲突："
                    f"{mapping[k]!r} vs {v!r}（请只保留一处或改为同值）")
            mapping[k] = v
    return mapping


def _route_group_lookup(group_map: dict, candidates) -> str | None:
    for key in candidates:
        if key in group_map:
            return group_map[key]
    return None


def _route_normalize_ref_id(value, where: str, prefix: str) -> str:
    raw = _require_str(value, where)
    if raw.startswith(prefix + "."):
        raw = raw[len(prefix) + 1:]
    elif raw.startswith(prefix + ":"):
        raw = raw[len(prefix) + 1:]
    return raw


def _route_normalize_options(doc: dict, options, *, strict: bool = True):
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise errors.ValidationError("route.options 必须是 JSON 对象")
    rooms = doc["rooms"]
    doors = doc.get("doors") or {}
    warnings = []
    if strict:
        allowed = {"start_room", "goals", "closed_doors", "chapters",
                   "groups", "collapse"}
        unknown = sorted(set(options) - allowed)
        if unknown:
            raise errors.ValidationError(
                f"route.options 未知字段: {unknown}（允许: {sorted(allowed)}）")
    start = options.get("start_room")
    if start is not None:
        start = _route_normalize_ref_id(start, "route.options.start_room", "rooms")
        if start not in rooms:
            if strict:
                raise errors.ValidationError(
                    f"route.options.start_room 引用未知房间别名 {start!r}"
                    f"（已有: {sorted(rooms)}）")
            warnings.append(
                f"route: 对比侧定义缺少 start_room 别名 {start!r}，回退默认起点")
            start = None
    if start is None:
        start = None
        for ref in doc.get("order") or []:
            kind, _, oid = str(ref).partition(":")
            if kind == "npc" and oid in doc.get("npcs", {}):
                start = doc["npcs"][oid]["room"]
                break
        if start is None:
            start = next(iter(rooms))
    goals = options.get("goals")
    if goals is None:
        goals = []
    if not isinstance(goals, list):
        raise errors.ValidationError("route.options.goals 必须是房间别名列表")
    norm_goals = []
    for i, g in enumerate(goals):
        gid = _route_normalize_ref_id(g, f"route.options.goals[{i}]", "rooms")
        if gid not in rooms:
            if strict:
                raise errors.ValidationError(
                    f"route.options.goals[{i}] 引用未知房间别名 {gid!r}"
                    f"（已有: {sorted(rooms)}）")
            warnings.append(
                f"route: 对比侧定义缺少 goal 房间别名 {gid!r}，已忽略")
            continue
        norm_goals.append(gid)
    norm_goals = sorted(set(norm_goals))
    closed = options.get("closed_doors")
    if closed is None:
        closed = []
    if not isinstance(closed, list):
        raise errors.ValidationError(
            "route.options.closed_doors 必须是 door id 或 door:<id> 列表")
    norm_closed = []
    for i, c in enumerate(closed):
        cid = _route_normalize_ref_id(c, f"route.options.closed_doors[{i}]",
                                      "door")
        if cid not in doors:
            if strict:
                raise errors.ValidationError(
                    f"route.options.closed_doors[{i}] 引用未知门 id {cid!r}"
                    f"（已有: {sorted(doors)}）")
            warnings.append(f"route: 对比侧定义缺少 closed_door {cid!r}，已忽略")
            continue
        norm_closed.append(cid)
    collapse = options.get("collapse")
    if collapse is None:
        collapse = []
    if not isinstance(collapse, list):
        raise errors.ValidationError("route.options.collapse 必须是分组名列表")
    for i, c in enumerate(collapse):
        if not isinstance(c, str) or not c:
            raise errors.ValidationError(
                f"route.options.collapse[{i}] 必须是非空字符串")
    group_map = _route_group_map(options)
    return {
        "start_room": start,
        "goals": norm_goals,
        "closed_doors": sorted(set(norm_closed)),
        "group_map": group_map,
        "collapse": sorted(set(collapse)),
        "warnings": warnings,
    }


def _route_build_room_graph(doc: dict, norm_opts: dict) -> dict:
    rooms = doc["rooms"]
    npcs = doc.get("npcs") or {}
    doors = doc.get("doors") or {}
    start = norm_opts["start_room"]
    goals = set(norm_opts["goals"])
    closed = set(norm_opts["closed_doors"])
    group_map = norm_opts["group_map"]

    door_ids = sorted(doors)
    door_by_pair = {}
    for did in door_ids:
        spec = doors[did]
        door_by_pair.setdefault((spec["from"], spec["to"]), []).append(did)

    edges = []
    for did in door_ids:
        spec = doors[did]
        frm, to = spec["from"], spec["to"]
        reverse_exists = bool(door_by_pair.get((to, frm)))
        is_closed = did in closed
        if is_closed:
            state = "closed"
        elif reverse_exists:
            state = "bidirectional"
        else:
            state = "directed"
        edges.append({
            "id": f"door:{did}",
            "door": did,
            "ref": f"doors.{did}",
            "from": frm,
            "to": to,
            "from_ref": f"rooms.{frm}",
            "to_ref": f"rooms.{to}",
            "state": state,
            "closed": is_closed,
            "bidirectional": state == "bidirectional",
            "reverse_exists": reverse_exists,
            "x": spec["x"],
            "y": spec["y"],
            "spawn": [spec["spawn_x"], spec["spawn_y"]],
        })

    adjacency = {alias: [] for alias in rooms}
    for edge in edges:
        if edge["state"] == "closed":
            continue
        adjacency.setdefault(edge["from"], []).append(edge["to"])
    reachable = {start}
    stack = [start]
    while stack:
        cur = stack.pop()
        for nxt in sorted(set(adjacency.get(cur, ()))):
            if nxt not in reachable:
                reachable.add(nxt)
                stack.append(nxt)
    usable_out = {alias: 0 for alias in rooms}
    for edge in edges:
        if edge["state"] == "closed":
            continue
        usable_out[edge["from"]] = usable_out.get(edge["from"], 0) + 1
    for edge in edges:
        edge["reachable"] = (edge["from"] in reachable
                             and edge["state"] != "closed")

    dead_ends = []
    room_groups = {}
    for alias in sorted(rooms):
        gid = (_route_group_lookup(
            group_map,
            (alias, f"rooms.{alias}", f"room:{alias}"))
            or "default")
        room_groups[alias] = gid
    for alias in sorted(rooms):
        is_dead = (alias in reachable and usable_out.get(alias, 0) == 0
                   and alias != start and alias not in goals)
        if is_dead:
            closed_refs = sorted(
                f"doors.{e['door']}" for e in edges
                if e["from"] == alias and e["closed"])
            reason = ("可达但无可用出边（非起点/目标）"
                      + (f"；关闭的门: {closed_refs}" if closed_refs else ""))
            dead_ends.append({
                "id": alias,
                "room": alias,
                "ref": f"rooms.{alias}",
                "reason": reason,
            })
    nodes = []
    for alias in sorted(rooms):
        is_dead = any(d["id"] == alias for d in dead_ends)
        nodes.append({
            "id": alias,
            "alias": alias,
            "label": rooms[alias],
            "ref": f"rooms.{alias}",
            "start": alias == start,
            "goal": alias in goals,
            "dead_end": is_dead,
            "reachable": alias in reachable,
            "group": room_groups[alias],
        })

    # 分组（折叠后仍保留跨组边 external_edges/cross_links）
    distinct_groups = sorted(set(room_groups.values()))
    groups = []
    for gid in distinct_groups:
        members = sorted(a for a, g in room_groups.items() if g == gid)
        ext_edges = []
        cross_links = []
        for edge in edges:
            eg_from = room_groups.get(edge["from"], "default")
            eg_to = room_groups.get(edge["to"], "default")
            if (eg_from == gid) != (eg_to == gid):
                ext_edges.append(edge["id"])
                cross_links.append({
                    "id": edge["id"],
                    "ref": edge["ref"],
                    "from": edge["from"],
                    "to": edge["to"],
                    "from_group": eg_from,
                    "to_group": eg_to,
                    "state": edge["state"],
                    "reachable": edge["reachable"],
                })
        groups.append({
            "id": gid,
            "label": gid,
            "members": members,
            "member_refs": [f"rooms.{a}" for a in members],
            "collapsed": gid in set(norm_opts["collapse"]),
            "external_edges": sorted(ext_edges),
            "cross_links": sorted(cross_links, key=lambda x: x["id"]),
        })

    return {
        "nodes": nodes,
        "edges": edges,
        "reachable_rooms": sorted(reachable),
        "unreachable_rooms": sorted(set(rooms) - reachable),
        "dead_ends": dead_ends,
        "groups": groups,
        "start": start,
        "goals": sorted(goals),
        "closed_doors": sorted(closed),
    }


def _route_state_group(doc: dict, sid: str, spec: dict, group_map: dict) -> str:
    g = _route_group_lookup(
        group_map, (sid, f"states.{sid}", f"state:{sid}"))
    if g:
        return g
    enter = spec.get("enter")
    if isinstance(enter, dict):
        npc = enter.get("npc")
        if isinstance(npc, str):
            g = _route_group_lookup(
                group_map, (npc, f"npcs.{npc}", f"npc:{npc}"))
            if g:
                return g
    return "default"


def _route_task_cross_link(edge: dict, from_group: str, to_group: str) -> dict:
    link = {
        "id": edge["id"],
        "ref": edge["ref"],
        "from": edge["from"],
        "to": edge["to"],
        "from_group": from_group,
        "to_group": to_group,
    }
    for key in ("state", "reachable", "guarded", "synthetic"):
        if key in edge:
            link[key] = edge[key]
    return link


def _route_build_task_groups(nodes: list, transitions: list,
                             collapse: set) -> tuple:
    group_by_id = {n["id"]: n.get("group", "default") for n in nodes}
    ref_by_id = {n["id"]: n["ref"] for n in nodes}
    distinct = sorted(set(group_by_id.values()))
    groups = []
    for gid in distinct:
        members = sorted(n["id"] for n in nodes
                         if group_by_id.get(n["id"]) == gid)
        ext_edges = []
        cross_links = []
        for edge in transitions:
            fg = group_by_id.get(edge["from"], "default")
            tg = group_by_id.get(edge["to"], "default")
            if (fg == gid) != (tg == gid):
                ext_edges.append(edge["id"])
                cross_links.append(_route_task_cross_link(edge, fg, tg))
        groups.append({
            "id": gid,
            "label": gid,
            "members": members,
            "member_refs": [ref_by_id[m] for m in members],
            "collapsed": gid in collapse,
            "external_edges": sorted(ext_edges),
            "cross_links": sorted(cross_links, key=lambda x: x["id"]),
        })
    all_cross = []
    for edge in transitions:
        fg = group_by_id.get(edge["from"], "default")
        tg = group_by_id.get(edge["to"], "default")
        if fg != tg:
            all_cross.append(_route_task_cross_link(edge, fg, tg))
    all_cross.sort(key=lambda x: x["id"])
    return groups, all_cross


def _route_build_task_graph(doc: dict, norm_opts: dict) -> tuple:
    warnings = []
    states_def = doc.get("states")
    group_map = norm_opts["group_map"]
    if states_def:
        smap = states_def["map"]
        initial = states_def["initial"]
        transitions = []
        for sid in sorted(smap):
            spec = smap[sid]
            enter = spec.get("enter")
            if not isinstance(enter, dict):
                continue
            trig = {"npc": enter.get("npc"), "answer": enter.get("answer")}
            req = spec.get("require")
            transitions.append({
                "id": f"transition:{sid}",
                "ref": f"states.{sid}",
                "from": req if req is not None else "*",
                "from_ref": (f"states.{req}" if req is not None else "*"),
                "to": sid,
                "to_ref": f"states.{sid}",
                "trigger": trig,
                "guarded": req is not None,
                "require": req,
                "trigger_refs": [f"npcs.{enter.get('npc')}"],
            })
        # 结构可达：无守卫边任意可达态可发；守卫边 require == 当前态
        reachable = {initial}
        changed = True
        while changed:
            changed = False
            for edge in transitions:
                if edge["from"] == "*":
                    sources = list(reachable)
                elif edge["from"] in reachable:
                    sources = [edge["from"]]
                else:
                    sources = []
                if sources and edge["to"] not in reachable:
                    reachable.add(edge["to"])
                    changed = True
        outgoing = {sid: 0 for sid in smap}
        for edge in transitions:
            if edge["from"] == "*":
                for sid in smap:
                    if sid != edge["to"]:
                        outgoing[sid] += 1
            else:
                if edge["from"] != edge["to"]:
                    outgoing[edge["from"]] = outgoing.get(edge["from"], 0) + 1
        nodes = []
        dead_ends = []
        for sid in sorted(smap):
            spec = smap[sid]
            terminal = outgoing.get(sid, 0) == 0
            is_dead = (sid in reachable and terminal and sid != initial)
            node = {
                "id": sid,
                "ref": f"states.{sid}",
                "initial": sid == initial,
                "terminal": terminal,
                "dead_end": is_dead,
                "reachable": sid in reachable,
                "group": _route_state_group(doc, sid, spec, group_map),
            }
            if "code" in spec:
                node["code"] = spec["code"]
            nodes.append(node)
            if is_dead:
                dead_ends.append({
                    "id": sid,
                    "state": sid,
                    "ref": f"states.{sid}",
                    "reason": "可达且无可用出边（终态死路，非 initial）",
                })
        terminal_goals = sorted(sid for sid in smap
                                if sid in reachable and outgoing.get(sid, 0) == 0)
        if not terminal_goals and initial in smap:
            terminal_goals = [initial]
        unreachable = sorted(set(smap) - reachable)
        if unreachable:
            warnings.append(
                f"route: 从 initial '{initial}' 结构不可达的状态: {unreachable}")
        task_groups, task_cross_links = _route_build_task_groups(
            nodes, transitions, set(norm_opts["collapse"]))
        return {
            "synthetic": False,
            "persistence": states_def["persistence"],
            "initial": initial,
            "states": nodes,
            "transitions": transitions,
            "reachable_states": sorted(reachable),
            "unreachable_states": unreachable,
            "start": initial,
            "goals": terminal_goals,
            "dead_ends": dead_ends,
            "groups": task_groups,
            "cross_links": task_cross_links,
        }, warnings

    # 无 states：按 order 合成线性占位链（明确 synthetic）
    npcs = doc.get("npcs") or {}
    doors = doc.get("doors") or {}
    order = doc["order"]
    nodes = []
    for idx, ref in enumerate(order):
        kind, _, oid = ref.partition(":")
        item_ref = (f"npcs.{oid}" if kind == "npc" else f"doors.{oid}")
        if kind == "npc":
            label = f"npc:{oid}（{npcs[oid]['object']} @ {npcs[oid]['room']}）"
        else:
            label = f"door:{oid}（{doors[oid]['from']} → {doors[oid]['to']}）"
        gid = _route_group_lookup(
            group_map,
            (ref, item_ref, f"{kind}:{oid}", oid)
            + ((f"npcs.{oid}", f"npc:{oid}") if kind == "npc"
               else (f"doors.{oid}", f"door:{oid}"))) or "default"
        nodes.append({
            "id": ref,
            "ref": f"order[{idx}]",
            "refs": [f"order[{idx}]", item_ref],
            "item_ref": item_ref,
            "kind": kind,
            "label": label,
            "start": idx == 0,
            "goal": idx == len(order) - 1,
            "terminal": idx == len(order) - 1,
            "dead_end": False,
            "synthetic": True,
            "group": gid,
        })
    transitions = []
    for idx in range(len(order) - 1):
        a = nodes[idx]
        b = nodes[idx + 1]
        kind, _, oid = order[idx + 1].partition(":")
        if kind == "npc":
            trig = {"npc": oid, "answer": None}
        else:
            trig = {"npc": None, "answer": None, "door": oid}
        transitions.append({
            "id": f"chain:{idx}->{idx + 1}",
            "ref": b["ref"],
            "from": a["id"],
            "from_ref": a["ref"],
            "to": b["id"],
            "to_ref": b["ref"],
            "trigger": trig,
            "guarded": False,
            "synthetic": True,
        })
    warnings.append(
        "route: 定义未声明 states——task_graph 为按 order 顺序合成的线性占位链"
        "（synthetic:true），不代表真实状态机转换语义")
    task_groups, task_cross_links = _route_build_task_groups(
        nodes, transitions, set(norm_opts["collapse"]))
    return {
        "synthetic": True,
        "persistence": None,
        "initial": nodes[0]["id"] if nodes else None,
        "states": nodes,
        "transitions": transitions,
        "reachable_states": [n["id"] for n in nodes],
        "unreachable_states": [],
        "start": nodes[0]["id"] if nodes else None,
        "goals": [nodes[-1]["id"]] if nodes else [],
        "dead_ends": [],
        "groups": task_groups,
        "cross_links": task_cross_links,
    }, warnings


def _route_scoped_items(room_graph: dict, task_graph: dict) -> tuple:
    nodes = []
    node_values = {}
    for n in room_graph["nodes"]:
        ref = n["ref"]
        val = {k: n[k] for k in ("label", "start", "goal", "dead_end",
                                 "reachable", "group")}
        nodes.append({
            "kind": "room", "id": n["id"], "ref": ref, "value": val,
        })
        node_values[("node", ref)] = val
    for n in task_graph["states"]:
        ref = n["ref"]
        val = {k: n.get(k) for k in ("initial", "terminal", "dead_end",
                                     "reachable", "code", "group",
                                     "kind", "label", "start", "goal",
                                     "synthetic") if k in n}
        nodes.append({
            "kind": "state" if not n.get("synthetic") else "synthetic",
            "id": n["id"], "ref": ref, "value": val,
        })
        node_values[("node", ref)] = val
    edges = []
    edge_values = {}
    for e in room_graph["edges"]:
        val = {k: e[k] for k in ("from", "to", "state", "reachable",
                                 "x", "y", "spawn")}
        edges.append({
            "kind": "room_edge", "id": e["id"], "ref": e["ref"],
            "from": e["from"], "to": e["to"], "value": val,
        })
        edge_values[("edge", e["id"])] = val
    for e in task_graph["transitions"]:
        val = {k: e.get(k) for k in ("from", "to", "trigger", "guarded",
                                     "synthetic") if k in e}
        edges.append({
            "kind": "transition", "id": e["id"], "ref": e["ref"],
            "from": e["from"], "to": e["to"], "value": val,
        })
        edge_values[("edge", e["id"])] = val
    return nodes, edges


def _route_graph_diff(a_room, a_task, b_room, b_task) -> dict:
    a_nodes, a_edges = _route_scoped_items(a_room, a_task)
    b_nodes, b_edges = _route_scoped_items(b_room, b_task)

    def _node_key(n):
        return ("node", n["ref"])

    a_n = {_node_key(n): n for n in a_nodes}
    b_n = {_node_key(n): n for n in b_nodes}
    added_nodes = []
    removed_nodes = []
    changed_nodes = []
    for key in sorted(set(a_n) | set(b_n)):
        an = a_n.get(key)
        bn = b_n.get(key)
        if an is None:
            added_nodes.append({
                "id": bn["id"], "ref": bn["ref"], "kind": bn["kind"],
                "value": bn["value"],
            })
        elif bn is None:
            removed_nodes.append({
                "id": an["id"], "ref": an["ref"], "kind": an["kind"],
                "value": an["value"],
            })
        else:
            detail = {}
            for field in sorted(set(an["value"]) | set(bn["value"])):
                av = an["value"].get(field)
                bv = bn["value"].get(field)
                if av != bv:
                    detail[field] = {"a": av, "b": bv}
            if detail:
                changed_nodes.append({
                    "id": bn["id"], "ref": bn["ref"], "kind": bn["kind"],
                    "detail": detail,
                })
    a_e = {("edge", e["id"]): e for e in a_edges}
    b_e = {("edge", e["id"]): e for e in b_edges}
    added_edges = []
    removed_edges = []
    changed_edges = []
    for key in sorted(set(a_e) | set(b_e)):
        ae = a_e.get(key)
        be = b_e.get(key)
        if ae is None:
            added_edges.append({
                "id": be["id"], "ref": be["ref"], "kind": be["kind"],
                "from": be["from"], "to": be["to"], "value": be["value"],
            })
        elif be is None:
            removed_edges.append({
                "id": ae["id"], "ref": ae["ref"], "kind": ae["kind"],
                "from": ae["from"], "to": ae["to"], "value": ae["value"],
            })
        else:
            detail = {}
            for field in sorted(set(ae["value"]) | set(be["value"])):
                av = ae["value"].get(field)
                bv = be["value"].get(field)
                if av != bv:
                    detail[field] = {"a": av, "b": bv}
            if detail:
                changed_edges.append({
                    "id": be["id"], "ref": be["ref"], "kind": be["kind"],
                    "detail": detail,
                })
    return {
        "added_nodes": added_nodes,
        "removed_nodes": removed_nodes,
        "changed_nodes": changed_nodes,
        "added_edges": added_edges,
        "removed_edges": removed_edges,
        "changed_edges": changed_edges,
        "counts": {
            "added_nodes": len(added_nodes),
            "removed_nodes": len(removed_nodes),
            "changed_nodes": len(changed_nodes),
            "added_edges": len(added_edges),
            "removed_edges": len(removed_edges),
            "changed_edges": len(changed_edges),
        },
    }


def _route_collapse_warnings(norm_opts: dict, room_graph: dict,
                             task_graph: dict, label: str = "route") -> list:
    known = ({g["id"] for g in room_graph.get("groups", [])}
             | {g["id"] for g in task_graph.get("groups", [])})
    out = []
    for cid in norm_opts.get("collapse", []):
        if cid not in known:
            out.append(
                f"{label}: options.collapse 引用未知分组 id {cid!r}，"
                "已忽略不生效（无对应 groups 成员；已有分组: "
                f"{sorted(known)}）")
    return out


def _build_route(request: dict, req_sha: str) -> dict:
    doc = _parse_v2_defn(request.get("defn_text"), "route")
    defn_sha = _sha256_text(request["defn_text"])
    norm_opts = _route_normalize_options(doc, request.get("options"))
    warnings = list(norm_opts["warnings"])
    room_graph = _route_build_room_graph(doc, norm_opts)
    task_graph, task_warnings = _route_build_task_graph(doc, norm_opts)
    warnings.extend(task_warnings)
    warnings.extend(_route_collapse_warnings(norm_opts, room_graph, task_graph))
    data = {
        "patch_id": doc["patch_id"],
        "version": "v2",
        "cjk": bool(doc.get("cjk", False)),
        "start": room_graph["start"],
        "goals": room_graph["goals"],
        "room_graph": room_graph,
        "task_graph": task_graph,
        "stats": {
            "room_nodes": len(room_graph["nodes"]),
            "room_edges": len(room_graph["edges"]),
            "reachable_rooms": len(room_graph["reachable_rooms"]),
            "unreachable_rooms": len(room_graph["unreachable_rooms"]),
            "dead_ends": len(room_graph["dead_ends"]),
            "task_nodes": len(task_graph["states"]),
            "task_edges": len(task_graph["transitions"]),
        },
    }
    if "defn_text_b" in request and request.get("defn_text_b") is not None:
        doc_b = _parse_v2_defn(request.get("defn_text_b"), "route")
        defn_sha_b = _sha256_text(request["defn_text_b"])
        norm_b = _route_normalize_options(doc_b, request.get("options"),
                                          strict=False)
        warnings.extend(norm_b["warnings"])
        room_b = _route_build_room_graph(doc_b, norm_b)
        task_b, task_warnings_b = _route_build_task_graph(doc_b, norm_b)
        warnings.extend(task_warnings_b)
        warnings.extend(_route_collapse_warnings(
            norm_b, room_b, task_b, "route(B)"))
        data["defn_sha256_b"] = defn_sha_b
        data["graph_diff"] = _route_graph_diff(room_graph, task_graph,
                                               room_b, task_b)
    return _base_view(
        "route", req_sha, data, warnings, _ROUTE_LEGEND,
        _a11y("房间图与任务图：节点/边/死路/分组均带文本标签、字形与纹理，"
              "不仅依赖颜色区分；实机走位与状态分派待前台验证。"),
        defn_sha256=defn_sha,
    )


# ---------------------------------------------------------------------------
# room：房间几何/实体/风险/示意背景
# ---------------------------------------------------------------------------

_ROOM_LEGEND = [
    ("npc", "NPC", "◆", "outline-square",
     "npc 触发框 [x-r,y-r,x+r,y+r]，范围 r = range"),
    ("door", "门", "▭", "dashed-square",
     "门触发框半径 80px；spawn 为到达房间出生点"),
    ("overlap", "触发区重叠", "⚠", "hatched", "npc/npc 或 door/npc 触发框相交"),
    ("offscreen", "视口外/房界外", "◌", "dotted", "实体或出生点越界/视口外"),
    ("out_of_bounds", "房界外", "✖", "crosshatch", "坐标不在房间界内"),
    ("unreachable", "几何不可达", "⊘", "dashed", "geometry 目标不可达"),
    ("on_solid", "落在固体", "■", "solid-fill", "geometry 目标落在固体 bbox 内"),
    ("scroll.vertical", "纵向滚动", "↕", "vertical-arrows",
     "高 > 视口高 → vertical-scroll"),
    ("scroll.static", "静止视口", "▢", "solid", "高 ≤ 视口高 → static"),
    ("base.schematic", "原创示意框", "▧", "schematic", "无真实背景图；仅示意"),
    ("base.inline", "内联 PNG", "🖼", "image", "严格 base64 + PNG 魔数校验"),
]


def _room_normalize_size(value, where: str) -> list:
    if isinstance(value, dict):
        w = value.get("w", value.get("width"))
        h = value.get("h", value.get("height"))
        if w is None or h is None:
            raise errors.ValidationError(f"{where} 需要 w/width 与 h/height")
        return [w, h]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise errors.ValidationError(
            f"{where} 必须是 [w,h] 二元列表（收到 {value!r}）")
    return [value[0], value[1]]


def _room_validate_dimensions(size, where: str) -> list:
    w = _require_int(size[0], f"{where}[0]", minimum=1)
    h = _require_int(size[1], f"{where}[1]", minimum=1)
    return [w, h]


def _room_normalize_viewport(value, room_w: int, room_h: int, where: str):
    if value is None:
        return None
    if isinstance(value, dict):
        allowed = {"x", "y", "w", "h"}
        missing = [k for k in ("x", "y", "w", "h") if k not in value]
        if missing:
            raise errors.ValidationError(
                f"{where} 对象视口缺少字段 {missing}（需要 x/y/w/h 四个整数）")
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise errors.ValidationError(
                f"{where} 未知视口字段: {unknown}（允许: {sorted(allowed)}）")
        vx = _require_int(value["x"], f"{where}.x", minimum=0)
        vy = _require_int(value["y"], f"{where}.y", minimum=0)
        vw = _require_int(value["w"], f"{where}.w", minimum=1)
        vh = _require_int(value["h"], f"{where}.h", minimum=1)
        return [vx, vy, vw, vh]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise errors.ValidationError(
            f"{where} 必须是 [x,y,w,h] 四元列表（收到 {value!r}）")
    vx = _require_int(value[0], f"{where}[0]", minimum=0)
    vy = _require_int(value[1], f"{where}[1]", minimum=0)
    vw = _require_int(value[2], f"{where}[2]", minimum=1)
    vh = _require_int(value[3], f"{where}[3]", minimum=1)
    return [vx, vy, vw, vh]


def _room_default_viewport(w: int, h: int) -> list:
    return [0, 0, min(320, w), min(240, h)]


def _room_base_map_validate(value, where: str) -> dict:
    if value is None:
        return {"kind": "schematic",
                "label": "原创示意框（无真实背景图；非游戏资源，仅作布局示意）"}
    if not isinstance(value, dict):
        raise errors.ValidationError(
            f"{where} 必须是对象（schematic 或 inline PNG）；拒绝本地路径、"
            f"SVG 与远程 URL（收到 {type(value).__name__}）")
    kind = value.get("kind")
    if kind == "schematic":
        allowed = {"kind", "label"}
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise errors.ValidationError(
                f"{where} 未知字段: {unknown}（允许: {sorted(allowed)}）")
        label = value.get("label")
        if label is None:
            label = "原创示意框（无真实背景图；非游戏资源，仅作布局示意）"
        else:
            label = _require_str(label, f"{where}.label")
            if len(label) > 200:
                raise errors.ValidationError(f"{where}.label 过长（≤200 字符）")
        return {"kind": "schematic", "label": label}
    if kind == "inline":
        allowed = {"kind", "mime", "name", "data_base64"}
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise errors.ValidationError(
                f"{where} 未知字段: {unknown}（inline 仅接受 kind/mime/name/"
                "data_base64；拒绝本地路径、URL、SVG）")
        mime = value.get("mime")
        if mime != "image/png":
            raise errors.ValidationError(
                f"{where}.mime 必须是 'image/png'（收到 {mime!r}）——"
                "拒绝 SVG/其他 MIME 与远程 URL")
        name = value.get("name")
        if not isinstance(name, str) or not name:
            raise errors.ValidationError(f"{where}.name 必须是非空文件名")
        if ("/" in name or "\\" in name or ".." in name or ":" in name
                or name.startswith(".") or "\x00" in name):
            raise errors.ValidationError(
                f"{where}.name 只允许普通文件名（拒绝本地路径/目录分隔符）："
                f"{name!r}")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
            raise errors.ValidationError(f"{where}.name 含控制字符")
        name_bytes = len(name.encode("utf-8"))
        if len(name) > 200 or name_bytes > 600:
            raise errors.ValidationError(
                f"{where}.name 过长（≤200 字符且 UTF-8 ≤600 字节；收到 "
                f"{len(name)} 字符/{name_bytes} 字节）")
        raw_b64 = value.get("data_base64")
        if not isinstance(raw_b64, str) or not raw_b64:
            raise errors.ValidationError(f"{where}.data_base64 必须是非空字符串")
        if any(ch.isspace() for ch in raw_b64):
            raise errors.ValidationError(
                f"{where}.data_base64 含空白（严格 base64 不接受空白）")
        try:
            decoded = base64.b64decode(raw_b64.encode("ascii"), validate=True)
        except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
            raise errors.ValidationError(
                f"{where}.data_base64 不是合法严格 base64: {exc}") from None
        if len(decoded) > _MAX_BASE_MAP_BYTES:
            raise errors.ValidationError(
                f"{where}.data_base64 解码后 {len(decoded)} 字节，超过 1MB 上限"
                f"（{_MAX_BASE_MAP_BYTES} 字节）")
        if not decoded.startswith(_PNG_MAGIC):
            raise errors.ValidationError(
                f"{where}.data_base64 解码内容不是 PNG（魔数不符；拒绝 SVG/"
                "本地路径/远程 URL）")
        return {
            "kind": "inline",
            "mime": "image/png",
            "name": name,
            "sha256": _sha256_bytes(decoded),
            "size_bytes": len(decoded),
            "data_base64": base64.b64encode(decoded).decode("ascii"),
        }
    raise errors.ValidationError(
        f"{where}.kind 不支持: {kind!r}（仅允许 schematic 或 inline；"
        "拒绝 SVG/远程 URL/本地路径）")


def _room_resolve_base_map(options: dict, aliases: list) -> dict:
    raw = options.get("base_map")
    if raw is None:
        spec = _room_base_map_validate(None, "options.base_map")
        return {alias: spec for alias in aliases}
    if not isinstance(raw, dict):
        raise errors.ValidationError(
            "options.base_map 必须是对象（或按房间别名的映射）——"
            "拒绝本地路径/URL")
    if "kind" in raw:
        spec = _room_base_map_validate(raw, "options.base_map")
        return {alias: dict(spec) for alias in aliases}
    unknown = sorted(set(raw) - set(aliases))
    if unknown:
        raise errors.ValidationError(
            f"options.base_map 含未知房间别名: {unknown}（已有: {sorted(aliases)}）")
    out = {}
    default_spec = _room_base_map_validate(None, "options.base_map")
    for alias in aliases:
        if alias in raw:
            out[alias] = _room_base_map_validate(raw[alias],
                                                 f"options.base_map.{alias}")
        else:
            out[alias] = dict(default_spec)
    return out


def _room_validate_geometry(options: dict, aliases: list) -> dict:
    raw = options.get("geometry")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise errors.ValidationError(
            "options.geometry 必须是映射（房间别名 → geometry targets 列表）")
    unknown = sorted(set(raw) - set(aliases))
    if unknown:
        raise errors.ValidationError(
            f"options.geometry 含未知房间别名: {unknown}")
    out = {}
    statuses = {"reachable", "unreachable", "on_solid", "unmodeled"}
    for alias, targets in raw.items():
        if targets is None:
            out[alias] = []
            continue
        if not isinstance(targets, list):
            raise errors.ValidationError(
                f"options.geometry.{alias} 必须是 targets 列表")
        clean = []
        for i, t in enumerate(targets):
            where = f"options.geometry.{alias}[{i}]"
            if not isinstance(t, dict):
                raise errors.ValidationError(f"{where} 必须是对象")
            kind = _require_str(t.get("kind"), f"{where}.kind")
            if kind not in ("npc", "door"):
                raise errors.ValidationError(
                    f"{where}.kind 必须是 'npc' 或 'door'（收到 {kind!r}）")
            ref = _require_str(t.get("ref"), f"{where}.ref")
            status = _require_str(t.get("status"), f"{where}.status")
            if status not in statuses:
                raise errors.ValidationError(
                    f"{where}.status 不支持: {status!r}（允许: {sorted(statuses)}）")
            item = {"kind": kind, "ref": ref, "status": status}
            if isinstance(t.get("detail"), str):
                item["detail"] = t["detail"]
            for key in ("nearest_reachable_px", "x", "y", "radius"):
                val = t.get(key)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    if isinstance(val, float) and not math.isfinite(val):
                        raise errors.ValidationError(
                            f"{where}.{key} 含非有限数值（NaN/Infinity），拒绝")
                    item[key] = val
            if isinstance(t.get("blockers"), list):
                item["blockers"] = [str(x) for x in t["blockers"]]
            clean.append(item)
        out[alias] = clean
    return out


def _rect_intersect(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0]
                or a[3] <= b[1] or b[3] <= a[1])


def _point_in_bounds(x, y, w, h) -> bool:
    return isinstance(x, int) and isinstance(y, int) and 0 <= x < w and 0 <= y < h


def _point_in_view(x, y, viewport) -> bool:
    vx, vy, vw, vh = viewport
    return vx <= x < vx + vw and vy <= y < vy + vh


def _box_cells(box, cell_size: int):
    """触发框覆盖的空间网格单元（cell_size ≥ 框半宽 → 至多 3×3 单元）。"""
    x0 = math.floor(box[0] / cell_size)
    x1 = math.floor(box[2] / cell_size)
    y0 = math.floor(box[1] / cell_size)
    y1 = math.floor(box[3] / cell_size)
    for cx in range(x0, x1 + 1):
        for cy in range(y0, y1 + 1):
            yield (cx, cy)


def _room_risks(alias: str, room: dict, doc: dict) -> list:
    """检测 overlap/offscreen/out_of_bounds + 可选 geometry unreachable/on_solid。

    NPC/门重叠用空间网格 + set 键去重，避免同房大量实体时平方级枚举；
    风险总数上限 MAX_ROOM_RISKS，达到上限停止枚举并由调用方给 warning/
    risks_truncated 标记。
    """
    w, h = room["size"]
    viewport = room["viewport"]
    static = room["scroll_mode"] == "static"
    risks = []
    seen = set()
    truncated = False

    def add(kind, refs, detail, severity):
        nonlocal truncated
        norm_refs = sorted(set(refs))
        item = {
            "kind": kind,
            "refs": norm_refs,
            "detail": detail,
            "severity": severity,
        }
        key = (kind, tuple(norm_refs), detail, severity)
        if key in seen:
            return True
        if len(risks) >= MAX_ROOM_RISKS:
            truncated = True
            return False
        seen.add(key)
        risks.append(item)
        return True

    npcs = room["entities"]["npcs"]
    doors = room["entities"]["doors"]
    max_range = max([n.get("range", 0) for n in npcs] or [0])
    cell_size = max(1, _DOOR_RADIUS, max_range)
    stop = False

    if len(npcs) >= 2:
        grid = {}
        for idx, n in enumerate(npcs):
            for c in _box_cells(n["trigger_box"], cell_size):
                grid.setdefault(c, []).append(idx)
        for i in range(len(npcs)):
            a = npcs[i]
            candidates = set()
            for c in _box_cells(a["trigger_box"], cell_size):
                for j in grid.get(c, ()):
                    if j > i:
                        candidates.add(j)
            for j in sorted(candidates):
                b = npcs[j]
                box_a = a["trigger_box"]
                box_b = b["trigger_box"]
                dist = ((a["x"] - b["x"]) ** 2
                        + (a["y"] - b["y"]) ** 2) ** 0.5
                if _rect_intersect(box_a, box_b) \
                        or dist < a["range"] + b["range"]:
                    if not add(
                            "overlap",
                            [a["ref"], b["ref"]],
                            f"npc 触发区重叠：{a['id']}@{a['x']},{a['y']}"
                            f" r={a['range']} 与 {b['id']}@{b['x']},{b['y']}"
                            f" r={b['range']}（中心距 {dist:.1f} < 半径和 "
                            f"{a['range'] + b['range']}）",
                            "warning"):
                        stop = True
                        break
            if stop:
                break

    if not truncated and doors and npcs:
        npc_grid = {}
        for idx, n in enumerate(npcs):
            for c in _box_cells(n["trigger_box"], cell_size):
                npc_grid.setdefault(c, []).append(idx)
        for d in doors:
            candidates = set()
            for c in _box_cells(d["trigger_box"], cell_size):
                candidates.update(npc_grid.get(c, ()))
            for j in sorted(candidates):
                n = npcs[j]
                if _rect_intersect(d["trigger_box"], n["trigger_box"]):
                    if not add(
                            "overlap",
                            [d["ref"], n["ref"]],
                            f"门触发区与 npc 触发区重叠：{d['id']}@{d['x']},"
                            f"{d['y']}（半径 80）与 {n['id']}@{n['x']},"
                            f"{n['y']} r={n['range']}",
                            "warning"):
                        stop = True
                        break
            if stop:
                break

    def check_point(kind_label, ref, x, y, detail_label):
        if not _point_in_bounds(x, y, w, h):
            if not add("out_of_bounds", [ref],
                       f"{detail_label} {kind_label} 坐标 ({x},{y}) 不在房间 "
                       f"{alias}（{w}x{h}）界内", "error"):
                return False
            if not add("offscreen", [ref],
                       f"{detail_label} {kind_label} 坐标 ({x},{y}) 在房间 "
                       f"{alias} 界外（{w}x{h}）", "warning"):
                return False
        elif static and not _point_in_view(x, y, viewport):
            if not add("offscreen", [ref],
                       f"static 房间 {alias} 视口 {viewport} 外：{detail_label} "
                       f"{kind_label} ({x},{y}) 在房间界内但不在视口内",
                       "warning"):
                return False
        elif not static:
            vx, vy, vw, vh = viewport
            sb = room.get("scroll_bounds") or {}
            max_y = sb.get("max_y", 0) if isinstance(sb, dict) else 0
            x_ok = vx <= x < vx + vw
            y_ok = vy <= y < vy + max_y + vh
            if not x_ok or not y_ok:
                reasons = []
                if not x_ok:
                    reasons.append(
                        f"横向不可滚：x={x} 不在视口横向区间 "
                        f"[{vx},{vx + vw}) 内")
                if not y_ok:
                    reasons.append(
                        f"纵向可滚范围外：y={y} 不在区间 "
                        f"[{vy},{vy + max_y + vh}) 内")
                if not add(
                        "offscreen", [ref],
                        f"vertical-scroll 房间 {alias} 视口外：{detail_label} "
                        f"{kind_label} ({x},{y}) 在房间界内但"
                        + "；".join(reasons),
                        "warning"):
                    return False
        return True

    if not truncated:
        for n in npcs:
            if not check_point("npc", n["ref"], n["x"], n["y"],
                               f"npc:{n['id']}"):
                break
    if not truncated:
        for d in doors:
            if not check_point("door", d["ref"], d["x"], d["y"],
                               f"door:{d['id']}"):
                break
    # 进入该房间的门的出生点（spawn 在 to 房）
    if not truncated:
        for did in sorted(doc.get("doors") or {}):
            ds = doc["doors"][did]
            if ds["to"] != alias:
                continue
            if not check_point("door_spawn", f"doors.{did}",
                               ds["spawn_x"], ds["spawn_y"],
                               f"door:{did} spawn"):
                break
    # 可选 geometry 结论整合
    if not truncated:
        for t in room.get("geometry", []):
            if t["status"] in ("unreachable", "on_solid"):
                ref = (f"npcs.{t['ref']}" if t["kind"] == "npc"
                       else f"doors.{t['ref']}")
                detail = t.get("detail") or (
                    "geometry 结论为不可达" if t["status"] == "unreachable"
                    else "geometry 结论落在固体 bbox 内")
                if not add(t["status"], [ref],
                           f"geometry {t['kind']}:{t['ref']} {t['status']}"
                           f"（{detail}）", "warning"):
                    break
    room["risks_truncated"] = bool(truncated)
    room["risks_total"] = len(risks)
    return risks


def _room_normalize_sizes(options: dict, plan, aliases: list, warnings: list):
    plan_sizes = {}
    if plan is not None:
        if not isinstance(plan, dict):
            raise errors.ValidationError("room.plan 必须是 storyline-plan JSON 对象")
        plan_rooms = plan.get("rooms")
        if plan_rooms is not None and not isinstance(plan_rooms, dict):
            raise errors.ValidationError("room.plan.rooms 必须是映射")
        for alias, entry in (plan_rooms or {}).items():
            if alias not in aliases or not isinstance(entry, dict):
                continue
            sw, sh = entry.get("size_w"), entry.get("size_h")
            if (isinstance(sw, int) and not isinstance(sw, bool) and sw > 0
                    and isinstance(sh, int) and not isinstance(sh, bool)
                    and sh > 0):
                plan_sizes[alias] = [sw, sh]
    opt_sizes = {}
    raw_sizes = options.get("room_sizes")
    if raw_sizes is not None:
        if not isinstance(raw_sizes, dict):
            raise errors.ValidationError(
                "room.options.room_sizes 必须是映射（别名 → [w,h]）")
        unknown = sorted(set(raw_sizes) - set(aliases))
        if unknown:
            raise errors.ValidationError(
                f"room.options.room_sizes 含未知房间别名: {unknown}")
        for alias, raw in raw_sizes.items():
            size = _room_normalize_size(raw, f"options.room_sizes.{alias}")
            opt_sizes[alias] = _room_validate_dimensions(
                size, f"options.room_sizes.{alias}")
    resolved = {}
    for alias in aliases:
        if alias in opt_sizes:
            resolved[alias] = (opt_sizes[alias], "options")
        elif alias in plan_sizes:
            resolved[alias] = (plan_sizes[alias], "plan")
        else:
            resolved[alias] = (list(_SYNTHETIC_ROOM_SIZE),
                               "synthetic_default")
            warnings.append(
                f"room: rooms.{alias} 缺真实尺寸（plan/room_sizes 均未提供），"
                "使用 synthetic_default 320x240；需真实 plan 或 "
                "options.room_sizes 才能回查真实索引尺寸（不假装真实尺寸）")
    return resolved


def _camera_model() -> dict:
    return {
        "coordinate_space": "view",
        "text_anchor": "创建时 view 锚定（dialoguer Create）",
        "box_anchor": ("当前 view（d==0 顶框 55 / d!=0 底框 210，公式 "
                       "view_y+55+155*(d!=0)）"),
        "top_box_offset_y": 55,
        "bottom_box_offset_y": 210,
        "heart_rule": ("红心随 dialoguer.side：obj_choicer.y = view_y + 55 + "
                       "155*(d!=0)（d==0 顶框→55，d!=0 底框→210）；滚动导致"
                       "文字/框与当前 view 相对偏移时按 view 坐标解释；静态"
                       "推演，实机待验"),
    }


def _empty_box_signature(relative_offset_px=None) -> dict:
    return {
        "name": "rolling-view writer freeze",
        "condition": "创建到绘制间 view 发生滚动",
        "relative_offset_formula": "创建时 view - 当前 view",
        "relative_offset_px": relative_offset_px,
        "historical_reference": (
            "R-41/16 实录 载入即触发空框/底框红心 155px 偏移"),
        "detectable_in_pure_model": True,
        "note": "静态推演；实机待验",
    }


def _room_camera_reference(viewport: list, scroll_bounds: dict,
                           scroll_mode: str) -> dict:
    if scroll_mode == "vertical-scroll":
        max_y = scroll_bounds.get("max_y", 0)
        relative = [0, -int(max_y)]
    else:
        relative = [0, 0]
    ref = _camera_model()
    ref.update({
        "viewport": list(viewport),
        "scroll_bounds": copy.deepcopy(scroll_bounds),
        "empty_box_signature": _empty_box_signature(relative),
    })
    return ref


def _build_room(request: dict, req_sha: str) -> dict:
    doc = _parse_v2_defn(request.get("defn_text"), "room")
    defn_sha = _sha256_text(request["defn_text"])
    options = request.get("options")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise errors.ValidationError("room.options 必须是 JSON 对象")
    allowed_opts = {"room_sizes", "viewport", "base_map", "geometry"}
    unknown = sorted(set(options) - allowed_opts)
    if unknown:
        raise errors.ValidationError(
            f"room.options 未知字段: {unknown}（允许: {sorted(allowed_opts)}）")
    aliases = sorted(doc["rooms"])
    warnings = []
    plan = request.get("plan")
    sizes = _room_normalize_sizes(options, plan, aliases, warnings)
    base_maps_src = _room_resolve_base_map(options, aliases)
    base_maps_out = {}
    base_map_by_alias = {}
    seen_name_conflicts = set()
    for alias in aliases:
        spec = base_maps_src[alias]
        if spec["kind"] == "schematic":
            base_map_by_alias[alias] = {
                "kind": "schematic", "label": spec["label"],
            }
            continue
        ref_id = None
        for existing_id in sorted(base_maps_out):
            if base_maps_out[existing_id].get("sha256") == spec.get("sha256"):
                ref_id = existing_id
                break
        if ref_id is None:
            ref_id = f"base_map_{len(base_maps_out)}"
            base_maps_out[ref_id] = dict(spec)
        stored = base_maps_out[ref_id]
        if stored["name"] != spec["name"]:
            key = (ref_id, stored["name"], spec["name"])
            if key not in seen_name_conflicts:
                seen_name_conflicts.add(key)
                warnings.append(
                    f"room: options.base_map.{alias} 与共享引用 {ref_id} "
                    f"sha256 相同但声明名不同（声明 {spec['name']!r}）；"
                    f"共享 ref 采用已注册 name {stored['name']!r}（来自先出现"
                    "的同 sha 房间），不重复放大名称")
        base_map_by_alias[alias] = {
            "kind": "inline",
            "ref": ref_id,
            "mime": stored["mime"],
            "sha256": stored["sha256"],
            "size_bytes": stored["size_bytes"],
        }
    geometry = _room_validate_geometry(options, aliases)

    raw_viewport = options.get("viewport")
    per_alias_viewports = {}
    global_viewport = None
    if raw_viewport is not None:
        if isinstance(raw_viewport, dict):
            keys = set(raw_viewport)
            values = list(raw_viewport.values())
            alias_keys = keys <= set(aliases)
            global_shape = all(
                k in raw_viewport for k in ("x", "y", "w", "h"))
            all_lists = all(isinstance(v, (list, tuple)) for v in values)
            all_maps = all(isinstance(v, dict) for v in values)
            all_scalars = all(
                not isinstance(v, (list, tuple, dict)) for v in values)
            if alias_keys and (all_lists or all_maps):
                for alias, raw in raw_viewport.items():
                    w, h = sizes[alias][0]
                    per_alias_viewports[alias] = _room_normalize_viewport(
                        raw, w, h, f"options.viewport.{alias}")
            elif global_shape and all_scalars:
                global_viewport = raw_viewport
            elif alias_keys:
                if global_shape or not all_scalars:
                    raise errors.ValidationError(
                        "options.viewport 映射形态歧义（键同时匹配房间别名与全局 "
                        "x/y/w/h，值列表/标量混用）；请改用显式形式：全局 "
                        "[x,y,w,h] 或按别名 {alias: [x,y,w,h]} 列表视口")
                if keys <= {"x", "y", "w", "h"}:
                    global_viewport = raw_viewport
                else:
                    raise errors.ValidationError(
                        "options.viewport 映射键全为房间别名但值不是视口列表；"
                        "请按别名提供 [x,y,w,h] 视口，或使用全局 x/y/w/h")
            elif global_shape:
                global_viewport = raw_viewport
            else:
                unknown_v = sorted(keys - set(aliases))
                raise errors.ValidationError(
                    f"options.viewport 含未知房间别名或字段: {unknown_v}"
                    f"（房间别名: {aliases}；全局视口需 x/y/w/h）")
        else:
            global_viewport = raw_viewport
            # 精确校验延迟到每房（尺寸确定后）

    order = doc["order"]
    global_order = []
    for idx, ref in enumerate(order):
        kind, _, oid = ref.partition(":")
        item_ref = f"npcs.{oid}" if kind == "npc" else f"doors.{oid}"
        if kind == "npc":
            room_alias = doc["npcs"][oid]["room"]
        else:
            room_alias = doc["doors"][oid]["from"]
        global_order.append({
            "index": idx,
            "ref": f"order[{idx}]",
            "entry": ref,
            "kind": kind,
            "id": oid,
            "item_ref": item_ref,
            "room": room_alias,
        })

    rooms_out = {}
    for alias in aliases:
        (w, h), size_source = sizes[alias]
        if alias in per_alias_viewports:
            viewport = per_alias_viewports[alias]
        elif global_viewport is not None:
            viewport = _room_normalize_viewport(
                global_viewport, w, h, "options.viewport")
        else:
            viewport = _room_default_viewport(w, h)
        scroll_mode = "vertical-scroll" if h > viewport[3] else "static"
        if scroll_mode == "vertical-scroll":
            scroll_bounds = {"min_y": 0, "max_y": max(0, h - viewport[3])}
        else:
            scroll_bounds = {
                "min_y": 0, "max_y": 0,
                "note": "static：房间高度 ≤ 视口高，无纵向滚动",
            }
        world_view = {
            "origin": [0, 0],
            "world": "世界坐标：房间左上角 (0,0) 起算的像素坐标（npc/door 的 "
                     "x,y 与 door spawn_x,spawn_y）",
            "view": "view 坐标 = 世界坐标 - viewport 左上角 (viewport.x, "
                    "viewport.y)",
            "relation": "view_x = world_x - viewport.x；view_y = world_y - "
                        "viewport.y；static 时 viewport 固定在声明位置",
            "scroll_mode": scroll_mode,
        }
        npcs_out = []
        for nid in sorted(doc.get("npcs") or {}):
            spec = doc["npcs"][nid]
            if spec["room"] != alias:
                continue
            rng = int(spec.get("range", 60))
            x, y = spec["x"], spec["y"]
            npcs_out.append({
                "id": nid,
                "kind": "npc",
                "ref": f"npcs.{nid}",
                "object": spec["object"],
                "x": x,
                "y": y,
                "range": rng,
                "trigger_box": [x - rng, y - rng, x + rng, y + rng],
                "once": bool(spec.get("once", True)),
                "choice": "\\C" in spec["prompt"],
            })
        doors_out = []
        for did in sorted(doc.get("doors") or {}):
            spec = doc["doors"][did]
            if spec["from"] != alias:
                continue
            x, y = spec["x"], spec["y"]
            doors_out.append({
                "id": did,
                "kind": "door",
                "ref": f"doors.{did}",
                "x": x,
                "y": y,
                "spawn": [spec["spawn_x"], spec["spawn_y"]],
                "door_radius": _DOOR_RADIUS,
                "trigger_box": [x - _DOOR_RADIUS, y - _DOOR_RADIUS,
                                x + _DOOR_RADIUS, y + _DOOR_RADIUS],
                "to": spec["to"],
                "to_ref": f"rooms.{spec['to']}",
            })
        room = {
            "alias": alias,
            "label": doc["rooms"][alias],
            "ref": f"rooms.{alias}",
            "size": [w, h],
            "size_source": size_source,
            "origin": [0, 0],
            "viewport": viewport,
            "bounds": [0, 0, w, h],
            "scroll_mode": scroll_mode,
            "scroll_bounds": scroll_bounds,
            "world_view": world_view,
            "camera_reference": _room_camera_reference(
                viewport, scroll_bounds, scroll_mode),
            "entities": {"npcs": npcs_out, "doors": doors_out},
            "order": [o for o in global_order if o["room"] == alias],
            "geometry": geometry.get(alias, []),
            "base_map": base_map_by_alias[alias],
        }
        room["risks"] = _room_risks(alias, room, doc)
        if room.get("risks_truncated"):
            warnings.append(
                f"room: rooms.{alias} 风险总数超过上限 MAX_ROOM_RISKS="
                f"{MAX_ROOM_RISKS}——已截断，仅保留前 {len(room['risks'])} 项"
                f"（实际总数 ≥ {len(room['risks']) + 1}，未继续枚举；"
                "risks_truncated:true）")
        rooms_out[alias] = room

    data = {
        "patch_id": doc["patch_id"],
        "version": "v2",
        "cjk": bool(doc.get("cjk", False)),
        "rooms": rooms_out,
        "room_order": aliases,
        "base_maps": base_maps_out,
        "order": global_order,
        "stats": {
            "rooms": len(rooms_out),
            "npcs": sum(len(r["entities"]["npcs"]) for r in rooms_out.values()),
            "doors": sum(len(r["entities"]["doors"])
                         for r in rooms_out.values()),
            "risks": sum(len(r["risks"]) for r in rooms_out.values()),
            "synthetic_default_rooms": sum(
                1 for r in rooms_out.values()
                if r["size_source"] == "synthetic_default"),
        },
        "notes": [
            "room 视图为纯数据推演：尺寸来自 plan/room_sizes 或 "
            "synthetic_default；背景为原创示意框或经校验的内联 PNG 数据。",
            "UI 渲染由前端负责；实机房间尺寸/背景/走位待前台游戏内验证。",
        ],
    }
    return _base_view(
        "room", req_sha, data, warnings, _ROOM_LEGEND,
        _a11y("房间布局与风险：每个风险带 kind/refs/detail/severity 文本说明，"
              "触发框与视口关系不只靠颜色表达；示意框与几何均为静态推演。"),
        defn_sha256=defn_sha,
    )


# ---------------------------------------------------------------------------
# session：状态机轨迹（与 storyline.state.QuestMachine 同源）
# ---------------------------------------------------------------------------

_SESSION_LEGEND = [
    ("ok", "正常", "✓", "solid", "事件完成且无阻塞"),
    ("blocked", "阻塞", "✗", "crosshatch",
     "trigger 无状态声明/守卫未满足/实例已自毁"),
    ("info", "提示", "ℹ", "dotted", "save(session 无投影)/load 诊断等非阻塞提示"),
    ("transition", "状态转换", "→", "arrow", "匹配到 require 守卫或 * 无守卫转换"),
    ("save", "存档事件", "▣", "solid-square", "save 事件与投影码"),
    ("load", "读档事件", "↺", "double-arrow", "load 事件（会话态丢失/fail-safe）"),
    ("reenter", "重进房间", "⟳", "arrow", "实例层重建，会话态保持"),
    ("divergence", "首次分叉", "≠", "hatched", "trace_b 首次与 trace 不同的字段"),
]


def _session_validate_trace(doc: dict, trace, where: str) -> list:
    if trace is None:
        raise errors.ValidationError(f"{where} 必须是事件列表（可为空）")
    if not isinstance(trace, list):
        raise errors.ValidationError(
            f"{where} 必须是事件列表（收到 {type(trace).__name__}）")
    if len(trace) > MAX_VISUAL_TRACE_EVENTS:
        raise errors.ValidationError(
            f"{where} 事件数 {len(trace)} 超过上限 {MAX_VISUAL_TRACE_EVENTS}"
            "（请求级规模上限，fail-closed 拒绝）")
    npcs = doc.get("npcs") or {}
    events = []
    for idx, raw in enumerate(trace):
        loc = f"{where}[{idx}]"
        if not isinstance(raw, dict):
            raise errors.ValidationError(f"{loc} 必须是事件对象")
        event = raw.get("event")
        if not isinstance(event, str) or event not in (
                "trigger", "reenter", "save", "load"):
            raise errors.ValidationError(
                f"{loc}.event 不支持: {event!r}（允许: trigger/reenter/save/load）")
        if event == "trigger":
            allowed = {"event", "npc", "answer"}
            unknown = sorted(set(raw) - allowed)
            if unknown:
                raise errors.ValidationError(f"{loc} 未知字段: {unknown}")
            npc = raw.get("npc")
            if not isinstance(npc, str) or npc not in npcs:
                raise errors.ValidationError(
                    f"{loc}.npc 必须引用已声明 npc id（收到 {npc!r}；"
                    f"已有: {sorted(npcs)}）")
            is_choice = "\\C" in npcs[npc]["prompt"]
            answer = raw.get("answer")
            if is_choice:
                if answer not in ("yes", "no"):
                    raise errors.ValidationError(
                        f"{loc}: npc '{npc}' 为选择 npc——trigger 必须给 "
                        "answer='yes'|'no'")
                events.append({"event": "trigger", "npc": npc,
                               "answer": answer})
            else:
                if answer is not None:
                    raise errors.ValidationError(
                        f"{loc}: npc '{npc}' 为纯对话 npc——trigger 不带 answer")
                events.append({"event": "trigger", "npc": npc,
                               "answer": None})
        elif event == "reenter":
            allowed = {"event", "room"}
            unknown = sorted(set(raw) - allowed)
            if unknown:
                raise errors.ValidationError(f"{loc} 未知字段: {unknown}")
            room = raw.get("room")
            if room is not None and (not isinstance(room, str) or not room):
                raise errors.ValidationError(f"{loc}.room 必须是非空字符串或 null")
            events.append({"event": "reenter", "room": room})
        elif event == "save":
            allowed = {"event"}
            unknown = sorted(set(raw) - allowed)
            if unknown:
                raise errors.ValidationError(f"{loc} 未知字段: {unknown}")
            events.append({"event": "save"})
        else:  # load
            allowed = {"event", "code"}
            unknown = sorted(set(raw) - allowed)
            if unknown:
                raise errors.ValidationError(f"{loc} 未知字段: {unknown}")
            code = raw.get("code")
            if code is not None:
                if isinstance(code, bool) or not isinstance(code, int):
                    raise errors.ValidationError(
                        f"{loc}.code 必须是整数或省略（收到 {code!r}）")
            events.append({"event": "load", "code": code})
    return events


def _session_event_summary(event: dict) -> str:
    ev = event["event"]
    if ev == "trigger":
        text = f"trigger npc={event['npc']}"
        if event.get("answer"):
            text += f" answer={event['answer']}"
        return text
    if ev == "reenter":
        return "reenter" + (f" room={event['room']}"
                            if event.get("room") else "")
    if ev == "save":
        return "save"
    return "load" + (f" code={event['code']}"
                     if event.get("code") is not None else "")


def _session_order_index(doc: dict, kind: str, oid: str):
    for i, ref in enumerate(doc.get("order") or []):
        if ref == f"{kind}:{oid}":
            return i
    return None


def _session_links(doc: dict, event: dict, from_state: str, to_state: str,
                   matched: str | None, transition: dict | None) -> list:
    refs = set()
    ev = event["event"]
    if from_state:
        refs.add(f"states.{from_state}")
    if to_state:
        refs.add(f"states.{to_state}")
    if matched:
        refs.add(f"states.{matched}")
    if ev == "trigger":
        npc = event["npc"]
        refs.add(f"npcs.{npc}")
        oi = _session_order_index(doc, "npc", npc)
        if oi is not None:
            refs.add(f"order[{oi}]")
        if transition and transition.get("npc"):
            refs.add(f"npcs.{transition['npc']}")
    elif ev == "reenter":
        room = event.get("room")
        if room:
            if room in doc.get("rooms", {}):
                refs.add(f"rooms.{room}")
            else:
                for alias, name in sorted(doc.get("rooms", {}).items()):
                    if name == room:
                        refs.add(f"rooms.{alias}")
    elif ev == "load" and matched:
        refs.add(f"states.{matched}")
    return sorted(refs)


def _session_run(doc: dict, events: list, label: str = "trace") -> tuple:
    """执行一条轨迹（调用 QuestMachine），返回 (steps, first_blocked)。"""
    try:
        qm = storyline_state.QuestMachine(doc)
    except errors.DeterlineError as exc:
        raise errors.ValidationError(f"session: QuestMachine 初始化失败: {exc}") \
            from None
    states = doc["states"]
    smap = states["map"]
    persistence = states["persistence"]
    npc_ids = sorted((doc.get("npcs") or {}).keys())
    steps = []
    for idx, event in enumerate(events):
        ev = event["event"]
        before = qm.state
        try:
            if ev == "trigger":
                rec = qm.trigger(event["npc"], event.get("answer"))
            elif ev == "reenter":
                rec = qm.reenter(event.get("room"))
            elif ev == "save":
                rec = qm.save()
            else:
                rec = qm.load(event.get("code"))
        except errors.DeterlineError as exc:
            raise errors.ValidationError(
                f"session: {label}[{idx}] 执行失败: {exc}") from None
        except Exception as exc:
            raise errors.ValidationError(
                f"session: {label}[{idx}] 执行异常: {exc}") from None
        matched = None
        transition = None
        condition = None
        diagnostic = rec.get("diagnostic")
        if ev == "trigger" and diagnostic is None:
            for sid in sorted(smap):
                spec = smap[sid]
                enter = spec.get("enter")
                if not isinstance(enter, dict):
                    continue
                if enter.get("npc") != event["npc"] or \
                        enter.get("answer") != event.get("answer"):
                    continue
                req = spec.get("require")
                if req is None or req == before:
                    matched = sid
                    transition = enter
                    condition = req if req is not None else "*"
                    break
        if ev == "trigger":
            status = "blocked" if diagnostic else "ok"
        elif ev == "save":
            status = "info" if diagnostic else "ok"
        elif ev == "load":
            status = "info" if diagnostic else "ok"
        else:
            status = "ok"
        state_now = qm.state
        codes = qm.codes
        if "projected_code" in rec:
            projected = rec.get("projected_code")
        elif persistence == "flag":
            projected = codes.get(state_now)
        else:
            projected = None
        flag_code = codes.get(state_now) if persistence == "flag" else None
        values = {
            "state": state_now,
            "alive": {nid: bool(qm.alive.get(nid, True)) for nid in npc_ids},
            "flag_code": flag_code,
            "persistence": persistence,
        }
        links = _session_links(doc, event, before, state_now, matched,
                               transition)
        steps.append({
            "step": rec.get("step", idx + 1),
            "index": idx,
            "event": _session_event_summary(event),
            "event_type": ev,
            "from": before,
            "to": state_now,
            "status": status,
            "matched_transition": matched,
            "condition": condition,
            "diagnostic": diagnostic,
            "note": rec.get("note"),
            "restored_code": rec.get("restored_code"),
            "projected_code": projected,
            "values": values,
            "links": links,
        })
    first_blocked = None
    for i, step in enumerate(steps):
        if step["status"] == "blocked":
            link = step["links"][0] if step["links"] else None
            first_blocked = {
                "index": i,
                "step": step["step"],
                "reason": step["diagnostic"],
                "link": link,
                "links": step["links"],
            }
            break
    return steps, first_blocked


def _session_compare(steps_a: list, steps_b: list) -> dict:
    fields = (
        "state", "alive", "diagnostic", "projected_code",
        "event", "event_type", "restored_code", "note",
        "matched_transition", "status", "links",
    )

    def _val(step, field):
        if field == "state":
            return step["values"]["state"]
        if field == "alive":
            return step["values"]["alive"]
        return step.get(field)

    count = max(len(steps_a), len(steps_b))
    first = None
    for i in range(count):
        sa = steps_a[i] if i < len(steps_a) else None
        sb = steps_b[i] if i < len(steps_b) else None
        if sa is None or sb is None:
            first = {
                "index": i,
                "step": i + 1,
                "field": "state",
                "a": _val(sa, "state") if sa else None,
                "b": _val(sb, "state") if sb else None,
                "event": {
                    "a": sa["event"] if sa else None,
                    "b": sb["event"] if sb else None,
                },
                "event_a": sa["event"] if sa else None,
                "event_b": sb["event"] if sb else None,
                "links": sorted(set((sa["links"] if sa else [])
                                    + (sb["links"] if sb else []))),
                "reason": "轨迹长度不同（逐步对齐到较短轨迹末尾）",
            }
            break
        for field in fields:
            va = _val(sa, field)
            vb = _val(sb, field)
            if va != vb:
                first = {
                    "index": i,
                    "step": sa["step"],
                    "field": field,
                    "a": va,
                    "b": vb,
                    "event": {"a": sa["event"], "b": sb["event"]},
                    "event_a": sa["event"],
                    "event_b": sb["event"],
                    "links": sorted(set(sa["links"]) | set(sb["links"])),
                }
                break
        if first is not None:
            break
    return {
        "first_divergence": first,
        "steps_a": steps_a,
        "steps_b": steps_b,
        "event_count_a": len(steps_a),
        "event_count_b": len(steps_b),
    }


def _session_state_domains(doc: dict) -> dict:
    st = doc["states"]
    smap = st["map"]
    return {
        "states": sorted(smap),
        "initial": st["initial"],
        "persistence": st["persistence"],
        "codes": {sid: smap[sid]["code"] for sid in sorted(smap)
                  if "code" in smap[sid]},
    }


def _session_value_domains(doc: dict) -> dict:
    st = doc["states"]
    smap = st["map"]
    codes = sorted({smap[s]["code"] for s in smap if "code" in smap[s]})
    flag_codes = list(codes)
    if st["persistence"] == "session":
        flag_codes.append(None)
    return {
        "state": sorted(smap),
        "alive": [False, True],
        "flag_code": sorted(flag_codes, key=lambda x: (x is None, x)),
        "persistence": sorted(storyline.V2_STATE_PERSISTENCE),
        "projected_code": sorted(set(codes) | {None},
                                 key=lambda x: (x is None, x)),
        "status": ["blocked", "info", "ok"],
    }


def _build_session(request: dict, req_sha: str) -> dict:
    doc = _parse_v2_defn(request.get("defn_text"), "session")
    if not doc.get("states"):
        raise errors.ValidationError(
            "session: 定义必须声明 states 块（无状态机不可模拟；可用 route "
            "视图查看 synthetic 任务链）")
    defn_sha = _sha256_text(request["defn_text"])
    options = request.get("options")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise errors.ValidationError("session.options 必须是 JSON 对象")
    unknown = sorted(set(options))
    if unknown:
        raise errors.ValidationError(
            f"session.options 未知字段: {unknown}（session 无可用 options 字段）")
    raw_trace = request.get("trace")
    if raw_trace is None:
        raw_trace = []
    events = _session_validate_trace(doc, raw_trace, "trace")
    warnings = []
    steps, first_blocked = _session_run(doc, events)
    data = {
        "patch_id": doc["patch_id"],
        "version": "v2",
        "persistence": doc["states"]["persistence"],
        "initial": doc["states"]["initial"],
        "steps": steps,
        "first_blocked": first_blocked,
        "final_state": steps[-1]["values"]["state"] if steps
        else doc["states"]["initial"],
        "final_values": (steps[-1]["values"] if steps else {
            "state": doc["states"]["initial"],
            "alive": {nid: True for nid in sorted(doc.get("npcs") or {})},
            "flag_code": (doc["states"]["map"].get(
                doc["states"]["initial"], {}).get("code")
                if doc["states"]["persistence"] == "flag" else None),
            "persistence": doc["states"]["persistence"],
        }),
        "state_domains": _session_state_domains(doc),
        "value_domains": _session_value_domains(doc),
        "notes": [
            "session 只做声明层状态机模拟（与 QuestMachine 同一真相源）；"
            "产物侧守卫/写入不接线，实机存读档待前台验证。",
        ],
    }
    if "trace_b" in request and request.get("trace_b") is not None:
        events_b = _session_validate_trace(doc, request.get("trace_b"),
                                           "trace_b")
        steps_b, first_blocked_b = _session_run(doc, events_b, "trace_b")
        compare = _session_compare(steps, steps_b)
        compare["first_blocked_b"] = first_blocked_b
        data["trace_b"] = {
            "steps": steps_b,
            "first_blocked": first_blocked_b,
            "final_state": steps_b[-1]["values"]["state"] if steps_b
            else doc["states"]["initial"],
        }
        data["compare"] = compare
        if compare["first_divergence"] is None:
            warnings.append("session: trace 与 trace_b 逐步完全一致（无分叉）")
    return _base_view(
        "session", req_sha, data, warnings, _SESSION_LEGEND,
        _a11y("状态机轨迹：每步带状态/诊断文本、事件摘要与可跳转 refs，"
              "阻塞/提示/正常由文字+字形+纹理共同表达，不只靠颜色；"
              "模拟为声明层模型，实机待验。"),
        defn_sha256=defn_sha,
    )


# ---------------------------------------------------------------------------
# text：对话文本折页/控制序列/字形覆盖/选择框几何
# ---------------------------------------------------------------------------

_TEXT_LEGEND = [
    ("newline", "换行", "↵", "solid", "& 展开为换行"),
    ("page", "翻页", "¶", "double", "/ 中页翻页标记"),
    ("terminator", "终止", "■", "solid-square", "/%% 末页终止符"),
    ("choice", "选择框", "?", "boxed", "\\C YES/NO 选择标记"),
    ("avatar", "头像", "☺", "outline", "\\F 头像脸占用空间"),
    ("emotion", "情感", "◔", "dotted", "\\E 头像表情"),
    ("pause", "暂停", "⏸", "dashed", "^N 暂停 N×10 帧"),
    ("color", "颜色", "◆", "solid-fill", "\\R/\\G/\\B 等文字颜色"),
    ("overflow", "行溢出", "⚠", "hatched", "行宽 > line_width"),
    ("missing_glyph", "缺字形", "□", "empty-box", "字体覆盖缺失字符"),
    ("invalid_choice", "选择无效", "✗", "crosshatch",
     "choice 行数 >3 或 \\C 后紧跟 /"),
]


def _text_tokenize(raw: str) -> tuple:
    """词法扫描控制序列与错误（返回 tokens, errors）。"""
    tokens = []
    errors = []
    colors = {
        "R": "红色文字", "W": "白色文字", "X": "黑色文字",
        "G": "绿色文字", "Y": "黄色文字", "B": "蓝色文字",
        "O": "橙色文字", "L": "浅蓝色文字", "P": "粉色文字",
        "p": "粉色文字",
    }
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "&":
            tokens.append({"offset": i, "sequence": "&", "kind": "newline",
                           "meaning": "换行"})
            i += 1
            continue
        if ch == "/":
            if raw.startswith("/%%", i):
                tokens.append({"offset": i, "sequence": "/%%",
                               "kind": "terminator",
                               "meaning": "终止符（末页，halt=2）"})
                i += 3
                continue
            tokens.append({"offset": i, "sequence": "/", "kind": "page",
                           "meaning": "翻页（非末页）"})
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                errors.append({
                    "offset": i, "sequence": "\\",
                    "message": "悬空反斜杠（文本末尾 \\ 缺少转义对象）",
                })
                i += 1
                continue
            nxt = raw[i + 1]
            if nxt == "C":
                tok_off = i
                tokens.append({"offset": i, "sequence": "\\C",
                               "kind": "choice",
                               "meaning": "YES/NO 选择框"})
                i += 2
                j = i
                while j < n and raw[j] == " ":
                    j += 1
                if j < n and raw[j] == "/":
                    if raw.startswith("/%%", j):
                        seq = raw[tok_off:j + 3]
                    else:
                        seq = raw[tok_off:j + 1]
                    errors.append({
                        "offset": tok_off,
                        "sequence": seq,
                        "message": ("\\C 后紧跟 /：翻页会把选择等待 halt=5 "
                                    "覆盖成 halt=1（破坏选择框的真雷）"),
                    })
                continue
            if nxt in ("F", "E"):
                if i + 2 < n and raw[i + 2] in "0123456789":
                    seq = raw[i:i + 3]
                    if nxt == "F":
                        tokens.append({
                            "offset": i, "sequence": seq, "kind": "avatar",
                            "meaning": f"切换头像角色 {raw[i + 2]}",
                        })
                    else:
                        tokens.append({
                            "offset": i, "sequence": seq, "kind": "emotion",
                            "meaning": f"切换表情 {raw[i + 2]}",
                        })
                    i += 3
                else:
                    seq = raw[i:i + 2]
                    errors.append({
                        "offset": i, "sequence": seq,
                        "message": f"无效转义序列 {seq}（需要 0-9 数字参数，"
                                   f"如 \\{nxt}3）",
                    })
                    i += 2
                continue
            if nxt == "T":
                if i + 2 < n and not raw[i + 2].isspace() \
                        and raw[i + 2] != "/":
                    seq = raw[i:i + 3]
                    tokens.append({
                        "offset": i, "sequence": seq, "kind": "speed",
                        "meaning": f"切换打字机样式/速度 {raw[i + 2]}",
                    })
                    i += 3
                else:
                    seq = raw[i:i + 2]
                    errors.append({
                        "offset": i, "sequence": seq,
                        "message": f"无效转义序列 {seq}（\\T 缺少参数）",
                    })
                    i += 2
                continue
            if nxt in colors:
                tokens.append({
                    "offset": i, "sequence": raw[i:i + 2], "kind": "color",
                    "meaning": colors[nxt],
                })
                i += 2
                continue
            if nxt == "*":
                tokens.append({
                    "offset": i, "sequence": "\\*", "kind": "icon",
                    "meaning": "按键图标（PC/macOS 预替换为字面 [Z]）",
                })
                i += 2
                continue
            if nxt == "M":
                if i + 2 < n and raw[i + 2] in "0123456789":
                    tokens.append({
                        "offset": i, "sequence": raw[i:i + 3],
                        "kind": "flag",
                        "meaning": f"设置 global.flag[20]={raw[i + 2]}",
                    })
                    i += 3
                else:
                    seq = raw[i:i + 2]
                    errors.append({
                        "offset": i, "sequence": seq,
                        "message": f"无效转义序列 {seq}（\\M 缺少 0-9 数字参数）",
                    })
                    i += 2
                continue
            seq = raw[i:i + 2]
            errors.append({
                "offset": i, "sequence": seq,
                "message": f"未知转义序列 {seq}",
            })
            i += 2
            continue
        if ch == "^":
            if i + 1 < n and raw[i + 1] in "123456789":
                digit = int(raw[i + 1])
                tokens.append({
                    "offset": i, "sequence": raw[i:i + 2],
                    "kind": "pause",
                    "meaning": f"暂停 {digit * 10} 帧（N×10，N={digit}）",
                })
                i += 2
                continue
            if i + 1 >= n:
                errors.append({
                    "offset": i, "sequence": "^",
                    "message": "悬空 ^（缺少暂停参数 1-9）",
                })
                i += 1
                continue
            seq = raw[i:i + 2]
            errors.append({
                "offset": i, "sequence": seq,
                "message": "无效暂停控制（^N 的 N 须为 1-9 单个数字）",
            })
            i += 2
            continue
        i += 1
    return tokens, errors


def _text_strip_controls(text: str) -> str:
    tokens, _errors = _text_tokenize(text)
    if not tokens:
        return text
    out = []
    last = 0
    for tok in tokens:
        off = tok["offset"]
        if off < last:
            continue
        out.append(text[last:off])
        last = off + len(tok["sequence"])
    out.append(text[last:])
    return "".join(out)


def _text_expand(raw: str, tokens: list) -> str:
    out = []
    last = 0
    for tok in tokens:
        off = tok["offset"]
        if off < last:
            continue
        out.append(raw[last:off])
        seq = tok["sequence"]
        kind = tok["kind"]
        if kind == "newline":
            repl = "\n"
        elif kind == "page":
            repl = "[翻页]"
        elif kind == "terminator":
            repl = "[终止]"
        elif kind == "choice":
            repl = "[YES/NO 选择]"
        elif kind == "avatar":
            repl = f"[头像脸:{seq[-1]}]"
        elif kind == "emotion":
            repl = f"[情感:{seq[-1]}]"
        elif kind == "speed":
            repl = f"[速度:{seq[-1]}]"
        elif kind == "pause":
            frames = int(seq[-1]) * 10
            repl = f"[暂停:{frames}帧]"
        elif kind == "color":
            repl = f"[{tok['meaning']}]"
        elif kind == "icon":
            repl = "[Z]"
        elif kind == "flag":
            repl = f"[flag20={seq[-1]}]"
        else:
            repl = seq
        out.append(repl)
        last = off + len(seq)
    out.append(raw[last:])
    return "".join(out)


def _text_missing_glyphs(visible: str, font: str, glyph_chars) -> list | None:
    if font == "pixel_ascii":
        allowed = {chr(c) for c in range(0x20, 0x7F)}
    else:
        if glyph_chars is None:
            return None
        allowed = {chr(c) for c in range(0x20, 0x7F)} | set(glyph_chars)
    missing = sorted({ch for ch in visible
                      if ch not in ("\n", "\r", "\t") and ch not in allowed})
    return missing


def _text_pages(raw: str, tokens: list, line_width: int, font: str,
                glyph_chars) -> tuple:
    stripped = raw.rstrip()
    had_term = stripped.endswith("/%%")
    if had_term:
        term_idx = len(stripped) - 3
        body = raw[:term_idx]
    else:
        body = raw
    body_len = len(body)
    delims = []
    for tok in tokens:
        if tok["offset"] >= body_len:
            continue
        if tok["kind"] in ("page", "terminator"):
            delims.append((tok["offset"], len(tok["sequence"]),
                           tok["kind"]))
    pages = []
    start = 0
    for off, seq_len, kind in delims:
        if off < start:
            continue
        pages.append({
            "raw": body[start:off],
            "terminator": "/%%" if kind == "terminator" else "/",
        })
        start = off + seq_len
    pages.append({
        "raw": body[start:],
        "terminator": "/%%" if had_term else None,
    })
    out_pages = []
    for pi, page in enumerate(pages):
        lines = []
        for li, line in enumerate(page["raw"].split("&")):
            visible = _text_strip_controls(line)
            missing = _text_missing_glyphs(visible, font, glyph_chars)
            lines.append({
                "index": li,
                "text": line,
                "visible_text": visible,
                "length": len(visible),
                "overflow": len(visible) > line_width,
                "missing_glyphs": missing,
            })
        out_pages.append({
            "index": pi,
            "raw": page["raw"],
            "terminator": page["terminator"],
            "lines": lines,
        })
    return out_pages


def _text_choice_info(raw: str, tokens: list, errors: list, font: str,
                      line_width: int, line_height: int) -> tuple:
    choice_tokens = [t for t in tokens if t["kind"] == "choice"]
    present = bool(choice_tokens)
    line_count = raw.count("&") + 1
    slash_error = any("\\C 后紧跟 /" in e.get("message", "")
                      for e in errors)
    valid = bool(present and line_count <= _MAX_CHOICE_LINES
                 and not slash_error)
    spacing = 12 if font == "typer31_cjk" else 8
    choice_off = choice_tokens[0]["offset"] if choice_tokens else None
    line_index = None
    line_text = ""
    if choice_off is not None:
        line_index = raw[:choice_off].count("&")
        raw_lines = raw.split("&")
        if 0 <= line_index < len(raw_lines):
            line_text = raw_lines[line_index]
    items = []
    if present and line_text:
        yes_idx = line_text.find("Yes")
        no_idx = line_text.find("No")
        if yes_idx >= 0:
            items.append({
                "label": "Yes",
                "char_index": yes_idx,
                "x_px": yes_idx * spacing,
                "y_px": (line_index or 0) * line_height,
            })
        if no_idx >= 0:
            items.append({
                "label": "No",
                "char_index": no_idx,
                "x_px": no_idx * spacing,
                "y_px": (line_index or 0) * line_height,
            })
    options_row = {
        "present": present,
        "line_index": line_index,
        "line_text": line_text if present else None,
        "spacing_px": spacing,
        "line_height_px": line_height,
        "width_px": _DIALOG_WIDTH_PX,
        "items": items,
    }
    has_avatar = any(t["kind"] == "avatar" for t in tokens)
    avatar_reserved = _AVATAR_RESERVED_PX if has_avatar else 0
    choice = {
        "present": present,
        "valid": valid,
        "line_count": line_count,
        "options": ["Yes", "No"],
        "options_row": options_row,
        "avatar": {
            "present": has_avatar,
            "reserved_px": avatar_reserved,
        },
        "avatar_reserved_px": avatar_reserved,
    }
    return choice, avatar_reserved


def _text_build_wrap_analysis(raw: str, line_width: int, language: str,
                              font: str, glyph_chars, cjk: bool) -> dict:
    """D03.16/17：按 B03 同源规则模拟构建期自动折行（不改写原始 pages）。"""
    base = {
        "applied": False,
        "mode": "b03-wrap",
        "line_width": line_width,
        "pages": [],
        "overflow_lines": 0,
        "changed": False,
    }
    if not (cjk and language in ("zh", "mixed")):
        base["note"] = (
            "未应用：定义 cjk=false 或 language=en（B03 折行仅用于 CJK 构建；"
            "静态推演，实机渲染待前台验证）")
        return base
    from .storyline import commands as storyline_commands
    wrapped_raw = storyline_commands._wrap_text_for_box(raw, line_width)
    tokens, _errors = _text_tokenize(wrapped_raw)
    wrap_pages = _text_pages(wrapped_raw, tokens, line_width, font,
                             glyph_chars)
    overflow_lines = sum(
        1 for pg in wrap_pages for ln in pg["lines"] if ln["overflow"])
    changed = wrapped_raw != raw
    return {
        "applied": True,
        "mode": "b03-wrap",
        "line_width": line_width,
        "pages": wrap_pages,
        "overflow_lines": overflow_lines,
        "changed": changed,
        "note": (
            "按 B03 同源 storyline.commands._wrap_text_for_box / "
            "cjk_wrap_text 模拟（line_width="
            f"{line_width}；choices 行保留、显式 & 与 /%% 保留）；"
            "仅静态推演，实机渲染待前台验证"),
    }


def _text_field_analysis(raw: str, nid: str, field: str, defn_sha: str,
                         patch_id: str, language: str, font: str,
                         line_width: int, glyph_chars, cjk: bool = False) -> dict:
    tokens, errors = _text_tokenize(raw)
    if any(t["kind"] == "choice" for t in tokens):
        line_count = raw.count("&") + 1
        if line_count > _MAX_CHOICE_LINES:
            first_choice = next(t for t in tokens if t["kind"] == "choice")
            errors.append({
                "offset": first_choice["offset"],
                "sequence": "\\C",
                "message": (f"choice 文本共 {line_count} 行（按 & 分行），"
                            f"超过 {_MAX_CHOICE_LINES} 行限制（含选项行）"),
            })
    errors = sorted(errors, key=lambda e: (e["offset"], e["message"]))
    line_height = 12 if font == "typer31_cjk" else 16
    pages = _text_pages(raw, tokens, line_width, font, glyph_chars)
    build_wrap = _text_build_wrap_analysis(
        raw, line_width, language, font, glyph_chars, cjk)
    choice, avatar_reserved = _text_choice_info(
        raw, tokens, errors, font, line_width, line_height)
    expanded = _text_expand(raw, tokens)
    controls = [
        {
            "offset": t["offset"],
            "sequence": t["sequence"],
            "kind": t["kind"],
            "meaning": t["meaning"],
        }
        for t in sorted(tokens, key=lambda x: x["offset"])
    ]
    page_count = len(pages)
    box = {
        "width_px": _DIALOG_WIDTH_PX,
        "line_height": line_height,
        "page_count": page_count,
        "max_lines_choice": _MAX_CHOICE_LINES,
        "avatar_reserved_px": avatar_reserved,
    }
    preview_identity = {
        "schema": VISUAL_SCHEMA,
        "defn_sha256": defn_sha,
        "patch_id": patch_id,
        "npc": nid,
        "text_field": field,
        "language": language,
        "font": font,
        "line_width": line_width,
    }
    return {
        "raw": raw,
        "pages": pages,
        "build_wrap": build_wrap,
        "controls": controls,
        "expanded": expanded,
        "errors": errors,
        "choice": choice,
        "box": box,
        "preview_identity": preview_identity,
    }


def _text_normalize_glyph_chars(value, where: str):
    if value is None:
        return None
    if isinstance(value, str):
        return set(value)
    if isinstance(value, list):
        chars = set()
        for i, item in enumerate(value):
            if not isinstance(item, str):
                raise errors.ValidationError(
                    f"{where}[{i}] 必须是字符串（字符或字符串列表）")
            chars.update(item)
        return chars
    raise errors.ValidationError(
        f"{where} 必须是字符串或字符串列表（收到 {type(value).__name__}）")


def _build_text(request: dict, req_sha: str) -> dict:
    doc = _parse_v2_defn(request.get("defn_text"), "text")
    defn_sha = _sha256_text(request["defn_text"])
    options = request.get("options")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise errors.ValidationError("text.options 必须是 JSON 对象")
    allowed = {"npc", "language", "font", "line_width", "glyph_chars"}
    unknown = sorted(set(options) - allowed)
    if unknown:
        raise errors.ValidationError(
            f"text.options 未知字段: {unknown}（允许: {sorted(allowed)}）")
    npcs = doc.get("npcs") or {}
    selected = options.get("npc")
    if selected is not None:
        if not isinstance(selected, str) or selected not in npcs:
            raise errors.ValidationError(
                f"text.options.npc 引用未知 npc id: {selected!r}"
                f"（已有: {sorted(npcs)}）")
        npc_ids = [selected]
    else:
        npc_ids = sorted(npcs)
    cjk = bool(doc.get("cjk", False))
    language = options.get("language")
    if language is None:
        language = "zh" if cjk else "en"
    if language not in ("zh", "en", "mixed"):
        raise errors.ValidationError(
            f"text.options.language 必须是 zh|en|mixed（收到 {language!r}）")
    font = options.get("font")
    if font is None:
        font = "typer31_cjk" if language in ("zh", "mixed") else "pixel_ascii"
    if font not in ("pixel_ascii", "typer31_cjk"):
        raise errors.ValidationError(
            f"text.options.font 必须是 pixel_ascii|typer31_cjk（收到 {font!r}）")
    line_width = options.get("line_width")
    if line_width is None:
        line_width = (_DEFAULT_LINE_WIDTH_ZH if language in ("zh", "mixed")
                      else _DEFAULT_LINE_WIDTH_EN)
    else:
        line_width = _require_int(line_width, "text.options.line_width",
                                  minimum=1)
    glyph_chars = _text_normalize_glyph_chars(
        options.get("glyph_chars"), "text.options.glyph_chars")
    warnings = []
    if font == "typer31_cjk" and glyph_chars is None:
        warnings.append(
            "text: 未提供字形清单 glyph_chars——typer31_cjk 仅确认 ASCII 覆盖，"
            "CJK 字形缺失未校验（missing_glyphs 为 null）")
    if font == "pixel_ascii":
        non_ascii = any(ord(ch) > 0x7E
                        for nid in npc_ids
                        for key in ("prompt", "yes_text", "no_text")
                        if isinstance(npcs[nid].get(key), str)
                        for ch in npcs[nid][key])
        if non_ascii:
            warnings.append(
                "text: pixel_ascii 字体不覆盖非 ASCII 字符（CJK 将列入 "
                "missing_glyphs）；中文建议切 typer31_cjk + glyph_chars")
    line_height = 12 if font == "typer31_cjk" else 16
    npcs_out = {}
    overflow_count = 0
    build_wrap_overflow_count = 0
    error_count = 0
    choice_invalid = []
    for nid in npc_ids:
        spec = npcs[nid]
        entry = {
            "id": nid,
            "ref": f"npcs.{nid}",
            "room": spec["room"],
        }
        prompt = _text_field_analysis(
            spec["prompt"], nid, "prompt", defn_sha, doc["patch_id"],
            language, font, line_width, glyph_chars, cjk)
        entry["prompt"] = prompt
        fields = [("prompt", prompt)]
        for key in ("yes_text", "no_text"):
            if isinstance(spec.get(key), str):
                analyzed = _text_field_analysis(
                    spec[key], nid, key, defn_sha, doc["patch_id"],
                    language, font, line_width, glyph_chars, cjk)
                entry[key] = analyzed
                fields.append((key, analyzed))
        entry["choice"] = prompt["choice"]
        entry["box"] = prompt["box"]
        entry["preview_identity"] = prompt["preview_identity"]
        entry["preview_identities"] = {
            key: analyzed["preview_identity"] for key, analyzed in fields
        }
        for _key, analyzed in fields:
            for line in [ln for pg in analyzed["pages"]
                         for ln in pg["lines"]]:
                if line["overflow"]:
                    overflow_count += 1
            build_wrap_overflow_count += analyzed["build_wrap"][
                "overflow_lines"]
            error_count += len(analyzed["errors"])
            if analyzed["choice"]["present"] and not analyzed["choice"]["valid"]:
                choice_invalid.append(f"{nid}.{_key}")
        npcs_out[nid] = entry
    data = {
        "patch_id": doc["patch_id"],
        "version": "v2",
        "cjk": cjk,
        "language": language,
        "font": font,
        "line_width": line_width,
        "line_height": line_height,
        "glyph_chars_provided": glyph_chars is not None,
        "npcs": npcs_out,
        "npc_order": list(npc_ids),
        "overview": {
            "overflow_lines": overflow_count,
            "build_wrap_overflow_lines": build_wrap_overflow_count,
            "error_count": error_count,
            "choice_invalid": sorted(choice_invalid),
            "npc_count": len(npc_ids),
        },
        "camera_model": _camera_model(),
        "empty_box_signature": _empty_box_signature(None),
        "notes": [
            "text 视图为静态文本模型：按 writer 一格一字符计算行宽；"
            "实际渲染字距/换行/头像位置待前台游戏内验证。",
        ],
    }
    return _base_view(
        "text", req_sha, data, warnings, _TEXT_LEGEND,
        _a11y("对话文本：溢出、缺字形、控制序列与选择框错误均以文本+字形+"
              "纹理编码，不只靠颜色；语言/字体/行宽可切换后重新构建比较。"),
        defn_sha256=defn_sha,
    )


# ---------------------------------------------------------------------------
# diff：O7 结构化差异 → 规范五类资源 / expected 对比 / A-B 并排 / links
# ---------------------------------------------------------------------------

_DIFF_LEGEND = [
    ("matched", "匹配", "✓", "solid", "actual 与 expected 一致"),
    ("extra", "多出", "＋", "hatched", "actual 存在而 expected 未声明/不一致"),
    ("missing", "缺失", "－", "crosshatch", "expected 声明而 actual 缺失"),
    ("actual_only", "仅实测", "○", "dotted",
     "缺 expected 证据（evidence gap），仅报告 actual"),
    ("evidence_gap", "证据缺口", "⚠", "dashed", "不可比较/缺证据，附 resample 下一步"),
    ("side_a", "候选 A", "A", "solid-box", "structured（A）"),
    ("side_b", "候选 B", "B", "double-box", "structured_b（B）并排"),
    ("link", "跳转", "↗", "arrow", "item.id ↔ refs/links 双向跳转"),
]

_DIFF_LEGACY_KEYS = [
    ("strings_ops", "strings.ops"),
    ("str_ops", "strings.ops"),
    ("instances_added", "instances.added"),
    ("instances_removed", "instances.removed"),
    ("instances_moved", "instances.moved"),
    ("code_added", "code.added"),
    ("code_changed", "code.changed"),
    ("code_removed", "code.removed"),
    ("fonts_added", "fonts.added"),
    ("fonts_changed", "fonts.changed"),
    ("fonts_removed", "fonts.removed"),
    ("rooms_added", "rooms.added"),
    ("rooms_removed", "rooms.removed"),
    ("rooms_changed", "rooms.changed"),
    ("room_added", "rooms.added"),
    ("room_removed", "rooms.removed"),
    ("room_changed", "rooms.changed"),
    ("room_inst_delta", "rooms.inst_delta"),
    ("inst_delta", "rooms.inst_delta"),
    ("instances_add", "instances.added"),
    ("instances_remove", "instances.removed"),
    ("instances_move", "instances.moved"),
    ("vardeterline_a", "vardeterline.a"),
    ("vardeterline_b", "vardeterline.b"),
]


def _diff_json_copy(value, where: str):
    try:
        return json.loads(json.dumps(value, ensure_ascii=False,
                                    allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise errors.ValidationError(
            f"{where} 不是可序列化 JSON 数据: {exc}") from None


def _diff_normalize_structured(structured, label: str, conversions: list,
                               warnings: list) -> dict:
    if not isinstance(structured, dict):
        raise errors.ValidationError(
            f"diff: {label}.structured 必须是 JSON 对象")
    obj = _diff_json_copy(structured, f"diff.{label}.structured")
    schema = obj.get("schema")
    if schema is None:
        conversions.append({
            "from": "schema(缺省)", "to": "deterline.o7-diff/v1",
            "kind": "default-schema", "side": label,
        })
        warnings.append(
            f"diff({label}): structured 缺 schema，按旧版兼容口径转换为 "
            "deterline.o7-diff/v1")
    elif schema == "deterline.o7-diff/v0":
        conversions.append({
            "from": "deterline.o7-diff/v0", "to": "deterline.o7-diff/v1",
            "kind": "schema-rename", "side": label,
        })
        warnings.append(
            f"diff({label}): schema deterline.o7-diff/v0 → "
            "deterline.o7-diff/v1（旧版本兼容转换）")
    elif schema != "deterline.o7-diff/v1":
        raise errors.ValidationError(
            f"diff: {label}.schema 不受支持: {schema!r}（支持 "
            "deterline.o7-diff/v1、deterline.o7-diff/v0 或缺省旧版；"
            "未知新 schema 拒绝以免误读）")
    # 旧键名 → 规范键：先检测同一 canonical 容器与 legacy 键并存（歧义拒绝）
    legacy_parents = {}
    for old, new in _DIFF_LEGACY_KEYS:
        parent = new.partition(".")[0]
        legacy_parents.setdefault(parent, []).append(old)
    for parent, old_names in sorted(legacy_parents.items()):
        present = [old for old in old_names if old in obj]
        if not present:
            continue
        if parent in obj and obj.get(parent) is not None:
            raise errors.ValidationError(
                f"diff({label}): 旧字段 {present} 与规范字段 {parent} 同时存在，"
                "拒绝歧义转换（无论规范字段是映射还是列表）")
    for old, new in _DIFF_LEGACY_KEYS:
        if old not in obj:
            continue
        value = obj.pop(old)
        parent, _, key = new.partition(".")
        if parent == "strings":
            if not isinstance(obj.get("strings"), dict):
                obj["strings"] = {}
            container = obj["strings"]
            if key == "ops" and "ops" in container:
                raise errors.ValidationError(
                    f"diff({label}): 旧字段 {old} 与 {new} 同时存在，"
                    "拒绝歧义转换")
            container[key] = value
        elif parent == "instances":
            if not isinstance(obj.get("instances"), dict):
                obj["instances"] = {}
            container = obj["instances"]
            if key in container:
                raise errors.ValidationError(
                    f"diff({label}): 旧字段 {old} 与 {new} 同时存在，"
                    "拒绝歧义转换")
            container[key] = value
        elif parent == "code":
            if not isinstance(obj.get("code"), dict):
                obj["code"] = {}
            container = obj["code"]
            if key in container:
                raise errors.ValidationError(
                    f"diff({label}): 旧字段 {old} 与 {new} 同时存在，"
                    "拒绝歧义转换")
            container[key] = value
        elif parent == "fonts":
            if not isinstance(obj.get("fonts"), dict):
                obj["fonts"] = {}
            container = obj["fonts"]
            if key in container:
                raise errors.ValidationError(
                    f"diff({label}): 旧字段 {old} 与 {new} 同时存在，"
                    "拒绝歧义转换")
            container[key] = value
        elif parent == "rooms":
            if not isinstance(obj.get("rooms"), dict):
                obj["rooms"] = {}
            container = obj["rooms"]
            if key in container:
                raise errors.ValidationError(
                    f"diff({label}): 旧字段 {old} 与 {new} 同时存在，"
                    "拒绝歧义转换")
            container[key] = value
        elif parent == "vardeterline":
            if not isinstance(obj.get("vardeterline"), dict):
                obj["vardeterline"] = {}
            container = obj["vardeterline"]
            if key in container:
                raise errors.ValidationError(
                    f"diff({label}): 旧字段 {old} 与 {new} 同时存在，"
                    "拒绝歧义转换")
            container[key] = value
        else:
            raise errors.ValidationError(
                f"diff({label}): 内部不支持的旧字段映射 {old} → {new}")
        conversions.append({
            "from": old, "to": new, "kind": "rename", "side": label,
        })
        warnings.append(
            f"diff({label}): 旧字段名兼容转换 {old} → {new}")
    # 旧形状：strings/instances 直接是列表
    if isinstance(obj.get("strings"), list):
        conversions.append({
            "from": "strings(list)", "to": "strings.ops",
            "kind": "shape", "side": label,
        })
        warnings.append(
            f"diff({label}): 旧形状 strings 列表 → strings.ops")
        obj["strings"] = {"ops": obj["strings"]}
    if isinstance(obj.get("instances"), list):
        conversions.append({
            "from": "instances(list)", "to": "instances.added",
            "kind": "shape", "side": label,
        })
        warnings.append(
            f"diff({label}): 旧形状 instances 列表 → instances.added")
        obj["instances"] = {"added": obj["instances"], "removed": [],
                            "moved": []}
    # 规范容器与类型校验
    counts = obj.get("counts")
    if counts is None:
        counts = {}
    if not isinstance(counts, dict):
        raise errors.ValidationError(f"diff({label}).counts 必须是映射")
    rooms = obj.get("rooms")
    if rooms is None:
        rooms = {}
    if not isinstance(rooms, dict):
        raise errors.ValidationError(f"diff({label}).rooms 必须是映射")
    norm_rooms = {
        "removed": _diff_str_list(rooms.get("removed", []),
                                  f"diff({label}).rooms.removed"),
        "added": _diff_str_list(rooms.get("added", []),
                                f"diff({label}).rooms.added"),
        "changed": {},
        "inst_delta": {},
    }
    changed_rooms = rooms.get("changed")
    if changed_rooms is None:
        changed_rooms = {}
    if isinstance(changed_rooms, list):
        for name in changed_rooms:
            if not isinstance(name, str) or not name:
                raise errors.ValidationError(
                    f"diff({label}).rooms.changed 元素必须是房间名字符串")
            norm_rooms["changed"][name] = None
    elif isinstance(changed_rooms, dict):
        for name, detail in changed_rooms.items():
            if not isinstance(name, str) or not name:
                raise errors.ValidationError(
                    f"diff({label}).rooms.changed 键必须是房间名字符串")
            if isinstance(detail, (list, tuple)) and len(detail) == 2:
                norm_rooms["changed"][name] = {"a": detail[0], "b": detail[1]}
            else:
                norm_rooms["changed"][name] = _diff_json_copy(
                    detail, f"diff({label}).rooms.changed.{name}")
    else:
        raise errors.ValidationError(
            f"diff({label}).rooms.changed 必须是映射或列表")
    inst_delta = rooms.get("inst_delta")
    if inst_delta is None:
        inst_delta = {}
    if not isinstance(inst_delta, dict):
        raise errors.ValidationError(
            f"diff({label}).rooms.inst_delta 必须是映射")
    norm_rooms["inst_delta"] = _diff_json_copy(
        inst_delta, f"diff({label}).rooms.inst_delta")
    strings = obj.get("strings")
    if strings is None:
        strings = {"ops": []}
    if not isinstance(strings, dict):
        raise errors.ValidationError(f"diff({label}).strings 必须是映射")
    ops = strings.get("ops", [])
    if not isinstance(ops, list):
        raise errors.ValidationError(
            f"diff({label}).strings.ops 必须是列表")
    norm_strings = {"ops": _diff_json_copy(
        ops, f"diff({label}).strings.ops")}
    instances = obj.get("instances")
    if instances is None:
        instances = {}
    if not isinstance(instances, dict):
        raise errors.ValidationError(f"diff({label}).instances 必须是映射")
    norm_instances = {}
    for key in ("added", "removed", "moved"):
        val = instances.get(key, [])
        if not isinstance(val, list):
            raise errors.ValidationError(
                f"diff({label}).instances.{key} 必须是列表")
        norm_instances[key] = _diff_json_copy(
            val, f"diff({label}).instances.{key}")
    vals = {}
    for container, name in ((obj.get("code"), "code"),
                            (obj.get("fonts"), "fonts")):
        if container is None:
            container = {}
        if not isinstance(container, dict):
            raise errors.ValidationError(
                f"diff({label}).{name} 必须是映射")
        entry = {}
        for key in ("added", "changed", "removed"):
            v = container.get(key, [])
            if not isinstance(v, list):
                raise errors.ValidationError(
                    f"diff({label}).{name}.{key} 必须是列表")
            entry[key] = _diff_str_list(
                v, f"diff({label}).{name}.{key}")
        vals[name] = entry
    varderline = obj.get("vardeterline")
    if varderline is None:
        varderline = {"a": [], "b": []}
    if not isinstance(varderline, dict):
        raise errors.ValidationError(
            f"diff({label}).vardeterline 必须是映射")
    norm_vd = {
        "a": _diff_str_list(varderline.get("a", []),
                            f"diff({label}).vardeterline.a"),
        "b": _diff_str_list(varderline.get("b", []),
                            f"diff({label}).vardeterline.b"),
    }
    out = {
        "schema": "deterline.o7-diff/v1",
        "counts": _diff_json_copy(counts, f"diff({label}).counts"),
        "rooms": norm_rooms,
        "vardeterline": norm_vd,
        "strings": norm_strings,
        "instances": norm_instances,
        "code": vals["code"],
        "fonts": vals["fonts"],
    }
    if isinstance(obj.get("patch_id"), str):
        out["patch_id"] = obj["patch_id"]
    return out


def _diff_str_list(value, where: str) -> list:
    if not isinstance(value, (list, tuple)):
        raise errors.ValidationError(f"{where} 必须是列表")
    out = []
    for i, item in enumerate(value):
        if not isinstance(item, str):
            raise errors.ValidationError(
                f"{where}[{i}] 必须是字符串（收到 {item!r}）")
        out.append(item)
    return out


def _diff_row_value(row, action: str, where: str) -> dict:
    if isinstance(row, dict):
        room = row.get("room")
        iid = row.get("id", row.get("instance_id"))
        obj = row.get("object")
        x, y = row.get("x"), row.get("y")
        detail = row.get("detail", row.get("move"))
    elif isinstance(row, (list, tuple)):
        if len(row) < 5:
            raise errors.ValidationError(
                f"{where} 实例行动作 {action} 行至少需要 5 项 "
                "(room, id, object, x, y)")
        room, iid, obj, x, y = row[:5]
        detail = row[5] if len(row) > 5 else None
    else:
        raise errors.ValidationError(
            f"{where} 实例行必须是列表或对象（收到 {type(row).__name__}）")
    return {
        "action": action,
        "room": room,
        "instance_id": iid,
        "object": obj,
        "x": x,
        "y": y,
        "detail": detail,
    }


def _diff_parse_instance_rows(rows, action: str, where: str) -> list:
    return [_diff_row_value(r, action, f"{where}.{action}[{i}]")
            for i, r in enumerate(rows)]


def _diff_unique_id(base: str, seen: dict) -> str:
    count = seen.get(base, 0) + 1
    seen[base] = count
    return base if count == 1 else f"{base}#{count}"


def _diff_parse_text_ops(ops, where: str) -> list:
    items = []
    for i, raw in enumerate(ops):
        loc = f"{where}[{i}]"
        extra = None
        if isinstance(raw, dict):
            if "op" in raw or "action" in raw:
                op = raw.get("op", raw.get("action"))
                if "entry" in raw:
                    entry = raw.get("entry")
                else:
                    entry = {k: v for k, v in raw.items()
                             if k not in ("op", "action")}
                if "key" in raw:
                    extra = raw.get("key")
            else:
                op, entry = "add", raw
        elif isinstance(raw, (list, tuple)):
            if len(raw) == 0:
                raise errors.ValidationError(f"{loc} 字符串 op 不能为空")
            if len(raw) == 1:
                op, entry = "add", raw[0]
            else:
                op, entry = raw[0], raw[1]
                if len(raw) > 2:
                    extra = raw[2] if len(raw) == 3 else list(raw[2:])
        else:
            op, entry = "add", raw
        if not isinstance(op, str):
            raise errors.ValidationError(f"{loc} 字符串 op 必须是字符串")
        op_norm = {"added": "add", "removed": "remove",
                   "changed": "change"}.get(op.lower(), op.lower())
        entry = _diff_json_copy(entry, f"{loc}.entry")
        value = {"op": op_norm, "entry": entry}
        if extra is not None:
            value["extra"] = _diff_json_copy(extra, f"{loc}.extra")
        items.append(value)
    return items


def _diff_parse_op_groups(raw, where: str, *, category: str) -> dict:
    """规范组（added/changed/removed）→ 内部条目列表。"""
    if raw is None:
        return None
    if isinstance(raw, dict) and "items" in raw:
        items = []
        list_raw = raw.get("items")
        if not isinstance(list_raw, list):
            raise errors.ValidationError(f"{where}.items 必须是列表")
        for i, item in enumerate(list_raw):
            loc = f"{where}.items[{i}]"
            if not isinstance(item, dict):
                raise errors.ValidationError(f"{loc} 必须是对象")
            ident = item.get("id", item.get("name"))
            if not isinstance(ident, str) or not ident:
                raise errors.ValidationError(f"{loc}.id 必须是非空字符串")
            action = item.get("action", "added")
            if not isinstance(action, str):
                raise errors.ValidationError(f"{loc}.action 必须是字符串")
            action = {"add": "added", "change": "changed",
                      "remove": "removed"}.get(action, action)
            items.append({
                "id": ident, "action": action,
                "value": _diff_json_copy(item.get("value", item.get("actual")),
                                         f"{loc}.value"),
                "wildcard": False,
            })
        return items
    if isinstance(raw, dict):
        for required in ("added", "changed", "removed"):
            val = raw.get(required, [])
            if val is not None and not isinstance(val, (list, dict)):
                raise errors.ValidationError(
                    f"{where}.{required} 必须是列表或映射")
        return {
            "added": raw.get("added", []),
            "changed": raw.get("changed", {}),
            "removed": raw.get("removed", []),
        }
    if isinstance(raw, list):
        if raw and all(isinstance(x, dict) and ("id" in x or "name" in x)
                       and "action" in x for x in raw):
            return _diff_parse_op_groups({"items": raw}, where,
                                         category=category)
        # 旧/简写：字符串列表按 changed 处理（与 build expected_structure 接近）
        return {"added": [], "changed": raw, "removed": []}
    raise errors.ValidationError(
        f"{where} 必须是映射或列表（收到 {type(raw).__name__}）")


def _diff_actual_items_from_structured(norm: dict) -> dict:
    out = {cat: [] for cat in _CATEGORIES}
    # rooms
    seen = {}
    for action, key in (("added", "added"), ("changed", "changed"),
                        ("removed", "removed")):
        val = norm["rooms"][key]
        if key == "changed":
            iterable = list(val.items())
        else:
            iterable = [(name, None) for name in val]
        for name, detail in iterable:
            if action == "changed":
                value = {"name": name, "action": "changed",
                         "detail": detail}
            else:
                value = {"name": name, "action": action}
            out["rooms"].append({
                "id": _diff_unique_id(str(name), seen),
                "action": action,
                "actual": value,
                "sig": _canonical_json(value),
            })
    # instances
    seen = {}
    for action, key in (("added", "added"), ("removed", "removed"),
                        ("moved", "moved")):
        for value in _diff_parse_instance_rows(
                norm["instances"][key], action,
                f"diff.instances.{key}"):
            base = (f"{action}:{value['room']}:{value['object']}:"
                    f"{value['x']}:{value['y']}")
            out["instances"].append({
                "id": _diff_unique_id(base, seen),
                "action": action,
                "actual": value,
                "sig": _canonical_json(value),
            })
    # text / strings
    seen = {}
    parsed_ops = _diff_parse_text_ops(norm["strings"]["ops"],
                                      "diff.strings.ops")
    for value in parsed_ops:
        base = ("text:" + value["op"] + ":"
                + _sha256_canonical(value)[:12])
        out["text"].append({
            "id": _diff_unique_id(base, seen),
            "action": value["op"],
            "actual": value,
            "sig": _canonical_json(value),
        })
    # script / fonts
    for cat, norm_key in (("script", "code"), ("fonts", "fonts")):
        seen = {}
        for action in ("added", "changed", "removed"):
            for name in norm[norm_key][action]:
                value = {"action": action, "name": name}
                out[cat].append({
                    "id": _diff_unique_id(name, seen),
                    "action": action,
                    "actual": value,
                    "sig": _canonical_json(value),
                })
    return out


def _diff_expected_item_list(category: str, raw, where: str) -> list:
    """把 expected 某类别规范成内部 expected item 列表（None 表示缺明细）。"""
    if raw is None:
        return None
    if category in ("rooms", "script", "fonts"):
        groups = _diff_parse_op_groups(raw, where, category=category)
        if isinstance(groups, list):
            items = []
            for idx, parsed_item in enumerate(groups):
                action = parsed_item.get("action")
                if action not in ("added", "changed", "removed"):
                    raise errors.ValidationError(
                        f"{where}.items[{idx}].action 不支持: {action!r}"
                        "（允许: added/changed/removed）")
                ident = parsed_item["id"]
                detail = parsed_item.get("value")
                if action == "changed":
                    expected_value = {
                        "name": ident, "action": "changed",
                        "detail": detail,
                    }
                    wildcard = detail is None
                else:
                    expected_value = {"action": action, "name": ident}
                    wildcard = True
                items.append({
                    "id": ident,
                    "action": action,
                    "expected": expected_value,
                    "sig": None if wildcard
                    else _canonical_json(expected_value),
                    "wildcard": wildcard,
                })
            merged = {}
            for it in items:
                merged[it["id"]] = it
            return list(merged.values())
        items = []
        for action in ("added", "changed", "removed"):
            val = groups[action]
            if action == "changed":
                if isinstance(val, dict):
                    iterable = list(val.items())
                    wildcard = False
                else:
                    iterable = [(name, None) for name in
                                _diff_str_list(val, f"{where}.changed")]
                    wildcard = True
            else:
                iterable = [(name, None) for name in
                            _diff_str_list(val, f"{where}.{action}")]
                wildcard = True
            for name, detail in iterable:
                if not isinstance(name, str) or not name:
                    raise errors.ValidationError(
                        f"{where}.{action} 元素必须是资源名字符串")
                if action == "changed" and not wildcard:
                    if isinstance(detail, (list, tuple)) and len(detail) == 2:
                        detail = {"a": detail[0], "b": detail[1]}
                value = ({"action": action, "name": name}
                         if action != "changed" else
                         {"name": name, "action": "changed",
                          "detail": None if wildcard else detail})
                items.append({
                    "id": name,
                    "action": action,
                    "expected": value,
                    "sig": None if wildcard else _canonical_json(value),
                    "wildcard": wildcard or action != "changed",
                })
        # 去重（同 id 后者覆盖）
        merged = {}
        for it in items:
            merged[it["id"]] = it
        return list(merged.values())
    if category == "instances":
        if isinstance(raw, dict):
            groups = raw
        elif isinstance(raw, list):
            groups = {"added": raw, "removed": [], "moved": []}
        else:
            raise errors.ValidationError(
                f"{where} 必须是映射或实例行列表")
        items = []
        seen = {}
        for action in ("added", "removed", "moved"):
            rows = groups.get(action, [])
            if not isinstance(rows, list):
                raise errors.ValidationError(
                    f"{where}.{action} 必须是列表")
            for value in _diff_parse_instance_rows(
                    rows, action, f"{where}.{action}"):
                base = (f"{action}:{value['room']}:{value['object']}:"
                        f"{value['x']}:{value['y']}")
                ident = _diff_unique_id(base, seen)
                items.append({
                    "id": ident, "action": action, "expected": value,
                    "sig": _canonical_json(value), "wildcard": False,
                })
        return items
    if category == "text":
        if isinstance(raw, dict):
            ops = raw.get("ops")
            if ops is None:
                # 仍允许 {"add": [...]} 形态
                collect = []
                for op in ("add", "remove", "change"):
                    vals = raw.get(op, raw.get(op + "ed", []))
                    if isinstance(vals, list):
                        collect.extend([[op, v] for v in vals])
                ops = collect
        elif isinstance(raw, list):
            ops = raw
        else:
            raise errors.ValidationError(
                f"{where} 必须是映射（含 ops）或 ops 列表")
        if not isinstance(ops, list):
            raise errors.ValidationError(f"{where}.ops 必须是列表")
        parsed = _diff_parse_text_ops(ops, f"{where}.ops")
        items = []
        seen = {}
        for value in parsed:
            base = ("text:" + value["op"] + ":"
                    + _sha256_canonical(value)[:12])
            items.append({
                "id": _diff_unique_id(base, seen),
                "action": value["op"], "expected": value,
                "sig": _canonical_json(value), "wildcard": False,
            })
        return items
    raise errors.ValidationError(f"内部未知 diff 类别: {category}")


def _diff_normalize_expected(expected, warnings: list, gaps: list,
                             *, adapter_meta: list) -> dict:
    result = {cat: None for cat in _CATEGORIES}
    if expected is None:
        for cat in _CATEGORIES:
            gaps.append({
                "category": cat,
                "kind": "evidence_gap",
                "reason": ("缺 expected：无规范期望/计划证据，无法判定 "
                           "matched/extra/missing，状态降级为 actual_only"
                           "（D03.25 evidence gap）"),
                "resample": ("补充 expected（计划期望资源集/声明结构或"
                             "规范化五类期望）后重建 diff 视图"),
            })
        return result
    if not isinstance(expected, dict):
        raise errors.ValidationError(
            "diff.expected 必须是映射（五类 keys 或 declared_structure/"
            "expected_resources 回执形态）")
    source = expected
    adapted = False
    if "declared_structure" in expected or "expected_resources" in expected:
        adapted = True
        adapter_meta.append("declared_structure/expected_resources")
        ds = expected.get("declared_structure")
        er = expected.get("expected_resources")
        if ds is None:
            ds = {}
        if er is None:
            er = {}
        if not isinstance(ds, dict) or not isinstance(er, dict):
            raise errors.ValidationError(
                "diff.expected.declared_structure/expected_resources 必须是映射")
        source = {
            "rooms": {
                "added": ds.get("room_added", []),
                "removed": ds.get("room_removed", []),
                "changed": ds.get("room_changed", {}),
            },
            "script": {
                "added": ds.get("code_added", []),
                "changed": ds.get("code_changed", []),
                "removed": ds.get("code_removed", []),
            },
        }
        if isinstance(ds.get("fonts"), dict):
            source["fonts"] = ds["fonts"]
        elif er.get("font_changed") == 0:
            source["fonts"] = {"added": [], "changed": [], "removed": []}
        # instances / text 只有汇总计数时缺明细 → 显式 gap
        if isinstance(ds.get("instances"), dict):
            source["instances"] = ds["instances"]
        else:
            gaps.append({
                "category": "instances",
                "kind": "evidence_gap",
                "reason": ("expected 适配（declared_structure/"
                           "expected_resources）仅含房间实例计数，缺少逐实例"
                           "明细（D03.25 evidence gap）"),
                "resample": "提供 instances 逐项 expected 后重建 diff 视图",
            })
        if isinstance(ds.get("strings"), dict):
            source["text"] = ds["strings"]
        elif isinstance(ds.get("strings_ops"), list):
            source["text"] = {"ops": ds["strings_ops"]}
        else:
            gaps.append({
                "category": "text",
                "kind": "evidence_gap",
                "reason": ("expected 适配（declared_structure/"
                           "expected_resources）缺少字符串 op 明细"
                           "（D03.25 evidence gap）"),
                "resample": "提供 text/strings ops 期望明细后重建 diff 视图",
            })
    aliases = {"strings": "text", "code": "script"}
    for cat in _CATEGORIES:
        raw = source.get(cat)
        if raw is None:
            for alias in aliases:
                if aliases[alias] == cat and alias in source:
                    raw = source[alias]
        if raw is None:
            # 适配形态缺该类别明细 → gap + actual_only
            if expected is not None:
                gaps.append({
                    "category": cat,
                    "kind": "evidence_gap",
                    "reason": (f"expected 缺 {cat} 类别明细"
                               "（D03.25 evidence gap），仅报告 actual_only"),
                    "resample": (f"补充 expected.{cat} 规范明细后重建 diff"
                                 "视图"),
                })
            result[cat] = None
            continue
        where = f"diff.expected.{cat}"
        items = _diff_expected_item_list(cat, raw, where)
        if items is None:
            result[cat] = None
            continue
        result[cat] = {it["id"]: it for it in items}
    return result


def _diff_compare_category(cat: str, actual_items: list,
                           expected_map) -> tuple:
    counts = {"matched": 0, "extra": 0, "missing": 0, "actual_only": 0,
              "total": 0}
    out_items = []
    if expected_map is None:
        for it in actual_items:
            item = {
                "id": it["id"], "category": cat, "status": "actual_only",
                "action": it["action"], "expected": None,
                "actual": it["actual"],
            }
            out_items.append(item)
            counts["actual_only"] += 1
        counts["total"] = len(out_items)
        return out_items, counts
    used_expected = set()
    for it in actual_items:
        exp = expected_map.get(it["id"])
        if exp is None:
            item = {
                "id": it["id"], "category": cat, "status": "extra",
                "action": it["action"], "expected": None,
                "actual": it["actual"],
            }
            out_items.append(item)
            counts["extra"] += 1
            continue
        used_expected.add(it["id"])
        if exp.get("sig") is None or exp["sig"] == it["sig"]:
            item = {
                "id": it["id"], "category": cat, "status": "matched",
                "action": it["action"], "expected": exp["expected"],
                "actual": it["actual"],
            }
            out_items.append(item)
            counts["matched"] += 1
        else:
            item = {
                "id": it["id"], "category": cat, "status": "extra",
                "action": it["action"], "expected": exp["expected"],
                "actual": it["actual"],
                "detail": "actual 与 expected 值不一致",
            }
            out_items.append(item)
            counts["extra"] += 1
            out_items.append({
                "id": exp["id"], "category": cat, "status": "missing",
                "action": exp["action"], "expected": exp["expected"],
                "actual": None,
                "detail": "expected 值未被 actual 匹配",
            })
            counts["missing"] += 1
    for eid, exp in expected_map.items():
        if eid in used_expected:
            continue
        out_items.append({
            "id": exp["id"], "category": cat, "status": "missing",
            "action": exp["action"], "expected": exp["expected"],
            "actual": None,
        })
        counts["missing"] += 1
    out_items.sort(key=lambda x: (str(x["id"]), x["status"],
                                  x["action"]))
    counts["total"] = len(out_items)
    return out_items, counts


def _diff_infer_npc_refs_from_strings(strings: list, plan, patch_id):
    refs = set()
    plan_npcs = sorted((plan or {}).get("npcs", {}).keys()) if isinstance(
        plan, dict) else []
    known_patch = None
    if isinstance(plan, dict) and isinstance(plan.get("patch_id"), str):
        known_patch = plan["patch_id"]
    if isinstance(patch_id, str):
        known_patch = known_patch or patch_id
    for raw in strings:
        if not isinstance(raw, str):
            continue
        if raw.startswith("npcs."):
            refs.add(raw.split(".", 1)[0] + "." + raw.split(".", 1)[1])
            continue
        if not raw.startswith("det_"):
            continue
        text = raw[4:]
        suffix = ""
        for sfx in ("_choice", "_yes", "_no"):
            if text.endswith(sfx):
                suffix = sfx
                text = text[:-len(sfx)]
                break
        if known_patch:
            candidates = [known_patch, f"det_{known_patch}"]
            for pref in candidates:
                if text.startswith(pref + "_"):
                    text = text[len(pref) + 1:]
                    break
        npc = None
        for nid in plan_npcs:
            if text == nid or text.endswith("_" + nid):
                if npc is None or len(nid) > len(npc):
                    npc = nid
        if npc is None:
            npc = text.rsplit("_", 1)[-1] if text else None
        if npc:
            refs.add(f"npcs.{npc}")
    return refs


def _diff_collect_strings(value) -> list:
    out = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for key in sorted(value):
            out.extend(_diff_collect_strings(value[key]))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_diff_collect_strings(item))
    return out


def _diff_plan_refs(item: dict, cat: str, plan) -> set:
    refs = set()
    if not isinstance(plan, dict):
        return refs
    actual = item.get("actual") or item.get("expected") or {}
    ops = plan.get("ops") if isinstance(plan.get("ops"), list) else []
    rooms_plan = plan.get("rooms") if isinstance(plan.get("rooms"), dict) else {}
    npcs_plan = plan.get("npcs") if isinstance(plan.get("npcs"), dict) else {}
    doors_plan = plan.get("doors") if isinstance(plan.get("doors"), dict) else {}
    if cat == "rooms":
        name = actual.get("name") if isinstance(actual, dict) else None
        for alias, entry in rooms_plan.items():
            if isinstance(entry, dict) and entry.get("name") == name:
                refs.add(f"rooms.{alias}")
    elif cat == "instances" and isinstance(actual, dict):
        room = actual.get("room")
        obj = actual.get("object")
        x, y = actual.get("x"), actual.get("y")
        for i, op in enumerate(ops):
            if not isinstance(op, dict):
                continue
            if op.get("op") == "npc":
                n = op.get("npc") or {}
                room_name = None
                alias = n.get("room")
                if alias in rooms_plan and isinstance(rooms_plan[alias], dict):
                    room_name = rooms_plan[alias].get("name")
                if (room_name == room and n.get("object") == obj
                        and n.get("x") == x and n.get("y") == y):
                    refs.add(f"npcs.{op.get('ref')}")
                    refs.add(f"order[{i}]")
            elif op.get("op") == "door":
                d = op.get("door") or {}
                frm = d.get("from") or {}
                if (isinstance(frm, dict) and frm.get("name") == room
                        and d.get("x") == x and d.get("y") == y
                        and (obj is None or obj == "obj_deterline_door")):
                    refs.add(f"doors.{op.get('ref')}")
                    refs.add(f"order[{i}]")
    elif cat == "script":
        name = actual.get("name") if isinstance(actual, dict) else None
        if not isinstance(name, str):
            name = item.get("id") if isinstance(item["id"], str) else ""
        for nid, n in npcs_plan.items():
            obj = n.get("object") if isinstance(n, dict) else None
            if isinstance(obj, str) and name.startswith(f"gml_Object_{obj}_"):
                refs.add(f"npcs.{nid}")
        for did in doors_plan:
            if name.startswith("gml_Object_obj_deterline_door_") \
                    or name == "gml_Script_deterline_door_back":
                refs.add(f"doors.{did}")
    elif cat == "text":
        strings = _diff_collect_strings(actual)
        inferred = _diff_infer_npc_refs_from_strings(
            strings, plan, None)
        refs |= inferred
        for ref in inferred:
            if ref.startswith("npcs."):
                nid = ref.split(".", 1)[1]
                for i, op in enumerate(ops):
                    if isinstance(op, dict) and op.get("op") == "npc" \
                            and op.get("ref") == nid:
                        refs.add(f"order[{i}]")
                        break
    return refs


def _diff_explicit_links(request, warnings: list) -> list:
    raw = request.get("links")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise errors.ValidationError("diff.links 必须是 [{ref, resource}] 列表")
    out = []
    for i, entry in enumerate(raw):
        loc = f"diff.links[{i}]"
        if not isinstance(entry, dict):
            raise errors.ValidationError(f"{loc} 必须是对象")
        ref = _require_str(entry.get("ref"), f"{loc}.ref")
        resource = _require_str(entry.get("resource"), f"{loc}.resource")
        out.append({"ref": ref, "resource": resource})
    return out


def _diff_scope_mismatch(request: dict, structured: dict,
                         structured_b) -> tuple:
    scope = request.get("sample_scope")
    scope_a_values = []
    scope_b_values = []
    if isinstance(scope, dict) and "a" in scope and "b" in scope:
        scope_a_values.append(scope.get("a"))
        scope_b_values.append(scope.get("b"))
    elif scope is not None:
        scope_a_values.append(scope)
    scope_b_req = request.get("sample_scope_b")
    if scope_b_req is not None:
        scope_b_values.append(scope_b_req)
    if isinstance(structured, dict) and structured.get("sample_scope") is not None:
        scope_a_values.append(structured.get("sample_scope"))
    if isinstance(structured_b, dict) \
            and structured_b.get("sample_scope") is not None:
        scope_b_values.append(structured_b.get("sample_scope"))
    for value in scope_a_values[1:]:
        if _canonical_json(scope_a_values[0]) != _canonical_json(value):
            return scope_a_values[0], value
    for value in scope_b_values[1:]:
        if _canonical_json(scope_b_values[0]) != _canonical_json(value):
            return scope_b_values[0], value
    if scope_a_values and scope_b_values:
        if _canonical_json(scope_a_values[0]) != _canonical_json(
                scope_b_values[0]):
            return scope_a_values[0], scope_b_values[0]
    return None


def _build_diff(request: dict, req_sha: str) -> dict:
    if "structured" not in request:
        raise errors.ValidationError("diff.structured 是必需字段")
    conversions = []
    warnings = []
    norm_a = _diff_normalize_structured(
        request.get("structured"), "A", conversions, warnings)
    expected = request.get("expected")
    gaps = []
    adapter_meta = []
    expected_maps = _diff_normalize_expected(
        expected, warnings, gaps, adapter_meta=adapter_meta)
    plan = request.get("plan")
    if plan is not None and not isinstance(plan, dict):
        raise errors.ValidationError("diff.plan 必须是 storyline-plan JSON 对象")
    actual_a = _diff_actual_items_from_structured(norm_a)
    categories = {}
    counts = {}
    for cat in _CATEGORIES:
        items, cat_counts = _diff_compare_category(
            cat, actual_a[cat], expected_maps.get(cat))
        # refs 富化（plan + 字符串 key 推断 + 显式 links）
        for item in items:
            refs = set()
            actual_val = item.get("actual") or item.get("expected")
            probe = {"actual": actual_val, "id": item["id"],
                     "expected": item.get("expected")}
            refs |= _diff_plan_refs(probe, cat, plan)
            if cat == "text":
                strings = _diff_collect_strings(actual_val)
                patch_hint = norm_a.get("patch_id")
                refs |= _diff_infer_npc_refs_from_strings(
                    strings, plan, patch_hint)
            item["refs"] = sorted(refs)
        categories[cat] = {"items": items, "counts": cat_counts}
        counts[cat] = cat_counts

    # 显式 request.links：item.id ↔ resource，或 resource 命中 actual 内含字符串
    explicit = _diff_explicit_links(request, warnings)
    if explicit:
        for entry in explicit:
            resource = entry["resource"]
            ref = entry["ref"]
            for cat in _CATEGORIES:
                for item in categories[cat]["items"]:
                    matched = (resource == item["id"]
                               or resource in item.get("refs", []))
                    if not matched and cat == "text":
                        strings = _diff_collect_strings(
                            item.get("actual") or item.get("expected"))
                        matched = resource in strings
                    if matched and ref not in item["refs"]:
                        item["refs"] = sorted(set(item["refs"]) | {ref})
    for cat in _CATEGORIES:
        for item in categories[cat]["items"]:
            refs = sorted(set(item.get("refs", [])))
            item["refs"] = refs
            item["ref"] = refs[0] if refs else None

    # side_by_side：先校验/规范化 B（即使 sample_scope 不一致也拒绝非法 B）
    side_by_side = None
    structured_b = request.get("structured_b")
    norm_b = None
    if structured_b is not None:
        norm_b = _diff_normalize_structured(
            structured_b, "B", conversions, warnings)
    if structured_b is not None:
        mismatch = _diff_scope_mismatch(
            request,
            request.get("structured") if isinstance(
                request.get("structured"), dict) else {},
            structured_b if isinstance(structured_b, dict) else None)
        if mismatch is not None:
            sa, sb = mismatch
            gaps.append({
                "category": "side_by_side",
                "kind": "sample_scope_mismatch",
                "reason": (f"sample_scope 不一致：A={_canonical_json(sa)} 与 "
                           f"B={_canonical_json(sb)}，A/B 不可并排比较"),
                "resample": "使用同一采样范围重新采集 A/B 后重建 diff 视图",
            })
            warnings.append(
                "diff: sample_scope 不一致，structured_b 并排比较标记为不可比较")
            side_by_side = {
                "comparable": False,
                "reason": "sample_scope 不一致",
                "counts": {},
                "resources": {},
                "only_a": {},
                "only_b": {},
                "added": {},
                "removed": {},
            }
        else:
            actual_b = _diff_actual_items_from_structured(norm_b)
            sb_counts = {}
            sb_resources = {}
            for cat in _CATEGORIES:
                items_a = actual_a[cat]
                items_b = actual_b[cat]
                ids_a = {it["id"]: it["sig"] for it in items_a}
                ids_b = {it["id"]: it["sig"] for it in items_b}
                actions_a = {}
                actions_b = {}
                for it in items_a:
                    actions_a[it["action"]] = actions_a.get(it["action"], 0) + 1
                for it in items_b:
                    actions_b[it["action"]] = actions_b.get(it["action"], 0) + 1
                sb_counts[cat] = {
                    "a": len(items_a), "b": len(items_b),
                    "delta": len(items_b) - len(items_a),
                    "by_action": {"a": actions_a, "b": actions_b},
                }
                only_a = sorted(
                    {it["id"] for it in items_a
                     if it["id"] not in ids_b
                     or ids_b[it["id"]] != it["sig"]})
                only_b = sorted(
                    {it["id"] for it in items_b
                     if it["id"] not in ids_a
                     or ids_a[it["id"]] != it["sig"]})
                sb_resources[cat] = {
                    "only_a": only_a,
                    "only_b": only_b,
                    "added": list(only_b),
                    "removed": list(only_a),
                }
            side_by_side = {
                "comparable": True,
                "reason": None,
                "counts": sb_counts,
                "resources": sb_resources,
                "only_a": {cat: sb_resources[cat]["only_a"]
                           for cat in _CATEGORIES},
                "only_b": {cat: sb_resources[cat]["only_b"]
                           for cat in _CATEGORIES},
                "added": {cat: sb_resources[cat]["added"]
                          for cat in _CATEGORIES},
                "removed": {cat: sb_resources[cat]["removed"]
                            for cat in _CATEGORIES},
            }
    else:
        mismatch = _diff_scope_mismatch(
            request,
            request.get("structured") if isinstance(
                request.get("structured"), dict) else {},
            None)
        if mismatch is not None:
            sa, sb = mismatch
            gaps.append({
                "category": "sample_scope",
                "kind": "sample_scope_mismatch",
                "reason": (f"sample_scope 不一致：A={_canonical_json(sa)} 与 "
                           f"B={_canonical_json(sb)}，不可比较"),
                "resample": "使用同一采样范围重新采集后重建 diff 视图",
            })
            warnings.append("diff: sample_scope 不一致，标记为不可比较")

    # 双向 links 表
    by_item = {}
    by_ref = {}
    pairs = []
    for cat in _CATEGORIES:
        for item in categories[cat]["items"]:
            iid = str(item["id"])
            by_item.setdefault(iid, [])
            for ref in item.get("refs", []):
                if ref not in by_item[iid]:
                    by_item[iid].append(ref)
                by_ref.setdefault(ref, [])
                if iid not in by_ref[ref]:
                    by_ref[ref].append(iid)
                pairs.append({
                    "item": iid, "category": cat, "ref": ref,
                })
    links_table = {
        "by_item": {k: sorted(v) for k, v in sorted(by_item.items())},
        "by_ref": {k: sorted(set(v)) for k, v in sorted(by_ref.items())},
        "pairs": sorted(pairs, key=lambda p: (
            p["category"], p["item"], p["ref"])),
    }
    data = {
        "expected_present": expected is not None,
        "expected_adapter": adapter_meta,
        "conversion": conversions,
        "categories": categories,
        "counts": counts,
        "gaps": gaps,
        "links": links_table,
    }
    if side_by_side is not None:
        data["side_by_side"] = side_by_side
    if conversions:
        data["conversion_applied"] = True
    if any(cat.get("counts", {}).get("actual_only") for cat in
           categories.values()):
        warnings.append(
            "diff: 存在 actual_only 类别（缺 expected 证据，D03.25 evidence gap）")
    return _base_view(
        "diff", req_sha, data, warnings, _DIFF_LEGEND,
        _a11y("结构化差异：五类资源逐项带 matched/extra/missing/actual_only "
              "文本状态与证据链接，缺口附 resample 说明；编码不只靠颜色。"),
    )


# ---------------------------------------------------------------------------
# receipt：build/apply/undo 回执链、hash continuity、脱敏路径
# ---------------------------------------------------------------------------

_RECEIPT_LEGEND = [
    ("ok", "完成", "✓", "solid", "阶段回执齐全且状态正常"),
    ("missing", "缺失", "－", "dotted", "未提供该阶段回执"),
    ("error", "失败", "✗", "crosshatch", "回执含 error/失败状态"),
    ("undone", "已撤销", "↺", "double-arrow", "apply 回执 status=undone"),
    ("unknown", "未知/旧版", "?", "dashed", "schema 不可识别或旧版回执"),
    ("continuity", "指纹链", "⛓", "solid-link",
     "baseline、before、after、product、undo_after"),
    ("backup", "备份点", "▣", "solid-square", "basename + sha256（已脱敏）"),
    ("readonly", "只读建议", "ℹ", "dotted",
     "占位 CLI 命令仅建议，工作台不执行，实际操作回前台 CLI"),
]

_RECEIPT_LABELS = {
    "build": "构建（build）",
    "apply": "应用（apply）",
    "undo": "撤销（undo）",
}

_RECEIPT_ALIASES = [
    ("baseline", "baseline_sha256"),
    ("before", "before_sha256"),
    ("after", "after_sha256"),
    ("product_sha", "product_sha256"),
    ("undo_after", "undo_after_sha256"),
    ("backup_path", "undo_backup"),
    ("undo_backup_path", "undo_backup"),
    ("restored_sha256", "undo_after_sha256"),
    ("defn_sha", "defn_sha256"),
    ("product_path", "product"),
    ("target_path", "target"),
    ("workspace_path", "workspace"),
]

_RECEIPT_HASH_KEYS = (
    "defn_sha256", "semantic_sha256", "baseline_sha256",
    "before_sha256", "after_sha256", "product_sha256",
    "undo_after_sha256", "backup_sha256",
)

_RECEIPT_TRAIL_CHARS = "\"'`)]},;:!?，。；：）】」』.>"
_RECEIPT_ROOT_PATH_RE = re.compile(
    r"/(?:Users|home|tmp|private|var|Volumes|Applications|opt|etc|root|mnt"
    r"|srv|run|usr|bin|lib|workspace)(?:[/\\]|$)")
_RECEIPT_TILDE_PATH_RE = re.compile(r"~[A-Za-z0-9_.-]*[/\\]")
_RECEIPT_DRIVE_RE = re.compile(r"[A-Za-z]:[\\/]")
_RECEIPT_SCHEMA_LIKE_RE = re.compile(
    r"^deterline\.[A-Za-z0-9._-]+/v[0-9A-Za-z._-]+$")
_RECEIPT_UNDO_SCHEMA_RE = re.compile(
    r"^deterline\.storyline-undo/v[0-9A-Za-z._-]+$")
_RECEIPT_PLACEHOLDER_RE = re.compile(r"^<[^<>\s]+>$")
_RECEIPT_SAFE_REL_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9_-]*/[A-Za-z][A-Za-z0-9_-]*$")
_RECEIPT_ROOT_PREFIXES = frozenset({
    "users", "home", "root", "var", "tmp", "private", "mnt", "opt", "etc",
    "usr", "volumes", "applications", "library",
})
_RECEIPT_DIR_WORDS = frozenset({
    "relative", "dir", "directory", "folder", "path", "paths", "file",
    "files", "fake", "secret", "user", "users", "home", "root", "workspace",
    "documents", "desktop", "downloads", "private", "tmp", "var", "etc",
    "opt", "mnt", "usr", "library", "applications", "volumes", "srv",
    "run", "bin", "lib",
})
_RECEIPT_CJK_DIR_WORDS = frozenset({
    "目录", "子目录", "文件夹", "路径", "文件", "秘密", "私密", "私人",
    "用户", "桌面", "文档", "下载", "数据", "根目录", "家目录", "档案",
})


def _receipt_known_schema_token(token) -> bool:
    probe = token.strip("\"'`")
    while probe and probe[-1] in _RECEIPT_TRAIL_CHARS:
        probe = probe[:-1]
    if probe in (VISUAL_SCHEMA, REQUEST_SCHEMA, BUNDLE_SCHEMA) \
            or probe in _BUILD_SCHEMAS or probe == _APPLY_SCHEMA:
        return True
    if _RECEIPT_UNDO_SCHEMA_RE.match(probe):
        return True
    return bool(_RECEIPT_SCHEMA_LIKE_RE.match(probe))


def _receipt_split_trail(token: str) -> tuple:
    trail = ""
    core = token
    while core and core[-1] in _RECEIPT_TRAIL_CHARS:
        trail = core[-1] + trail
        core = core[:-1]
    return core, trail


def _receipt_safe_token(token: str) -> bool:
    """合法非路径斜杠词/占位/schema-like 原样保留。"""
    stripped = token.strip("\"'`")
    if _RECEIPT_PLACEHOLDER_RE.match(stripped):
        return True
    if _receipt_known_schema_token(token):
        return True
    core, _trail = _receipt_split_trail(token)
    probe = core.strip("\"'`").lstrip("([{")
    if _RECEIPT_PLACEHOLDER_RE.match(probe):
        return True
    if _RECEIPT_SCHEMA_LIKE_RE.match(probe):
        return True
    if _RECEIPT_SAFE_REL_RE.match(probe):
        parts = probe.split("/")
        if not any(p.lower() in _RECEIPT_DIR_WORDS for p in parts):
            return True
    return False


def _receipt_basename_core(core: str) -> str:
    norm = core.replace("\\", "/")
    if norm.endswith("/"):
        return "<path>"
    parts = [p for p in norm.split("/") if p and p not in (".", "..")]
    if not parts:
        return "<path>"
    name = parts[-1]
    if len(parts) == 1 and (name.startswith("~") or name.endswith(":")):
        return "<path>"
    if name in (".", "..") or name.startswith("~"):
        return "<path>"
    lower = [p.lower() for p in parts]
    for idx, seg in enumerate(lower):
        if seg in ("users", "home") and idx == len(parts) - 2:
            # 路径停在用户目录本身（/Users/fake、/home/fake/）→ 不输出用户名
            return "<path>"
    if name.lower() in _RECEIPT_DIR_WORDS and "." not in name:
        return "<path>"
    return name or "<path>"


def _receipt_token_is_path_like(token: str) -> bool:
    if _receipt_safe_token(token):
        return False
    core, _trail = _receipt_split_trail(token)
    probe = core.strip("\"'`").lstrip("([{")
    norm = probe.replace("\\", "/")
    if _RECEIPT_DRIVE_RE.search(token):
        return True
    if norm.startswith("//") or norm.startswith("/") \
            or probe.startswith("~"):
        return True
    if norm.endswith("/"):
        return True
    if _RECEIPT_TILDE_PATH_RE.search(norm):
        return True
    if "/" in norm:
        parts = [p for p in norm.split("/") if p and p not in (".", "..")]
        if any(ord(ch) > 127 for ch in norm):
            # 中文自然短语（如「未知/旧版」「error/失败状态」）不是路径；
            # 仅当含路径词/多段/扩展名时按路径处理
            if any(p in _RECEIPT_CJK_DIR_WORDS for p in parts):
                return True
            if len(parts) >= 3 or "." in norm:
                return True
        if len(parts) >= 3:
            return True
        if parts and parts[0].lower() in _RECEIPT_ROOT_PREFIXES:
            return True
        if any(p.lower() in _RECEIPT_DIR_WORDS for p in parts):
            return True
        if "." in norm:
            return True
        if " " in probe:
            return True
    if "\\" in token:
        if token.count("\\") >= 2 or probe.startswith("\\") \
                or "." in token or _RECEIPT_DRIVE_RE.search(token):
            return True
    return False


def _receipt_scrub_path(token: str) -> str:
    core, trail = _receipt_split_trail(token)
    if not core:
        return "<path>" + trail
    probe = core.strip("\"'`").lstrip("([{")
    norm = probe.replace("\\", "/")
    if not norm or norm.endswith("/"):
        return "<path>" + trail
    norm_low = norm.lower()
    if norm_low.endswith("/.") or norm_low.endswith("/.."):
        return "<path>" + trail
    parts = [p for p in norm.split("/") if p and p not in (".", "..")]
    if not parts:
        return "<path>" + trail
    last = parts[-1]
    if last in (".", "..") or last.startswith("~") or last.endswith(":"):
        return "<path>" + trail
    lower = [p.lower() for p in parts]
    if len(parts) == 2 and lower[0] in ("users", "home"):
        return "<path>" + trail
    if "." in last:
        return _receipt_basename_core(norm) + trail
    return "<path>" + trail


def _receipt_scrub_token(token: str) -> str:
    if _receipt_safe_token(token):
        return token
    if not _receipt_token_is_path_like(token):
        return token
    return _receipt_scrub_path(token)


def _receipt_scrub(text) -> str:
    if not isinstance(text, str):
        return _receipt_scrub(str(text))
    parts = re.split(r"(\s+)", text)
    out = []
    i = 0
    while i < len(parts):
        part = parts[i]
        if not part or part.isspace():
            out.append(part)
            i += 1
            continue
        if _receipt_token_is_path_like(part):
            merged = part
            j = i + 1
            # 合并带空格的路径片段（仅当当前片段尚未以文件扩展/目录斜杠收尾）
            while j + 1 < len(parts) and parts[j].isspace() \
                    and parts[j + 1]:
                core, _trail = _receipt_split_trail(merged)
                norm = core.replace("\\", "/")
                last_seg = norm.rstrip("/").split("/")[-1] if norm else ""
                if norm.endswith("/") or "." in last_seg:
                    break
                nxt = parts[j + 1]
                if _receipt_token_is_path_like(nxt):
                    merged += parts[j] + nxt
                    j += 2
                else:
                    break
            out.append(_receipt_scrub_token(merged))
            i = j
        else:
            out.append(_receipt_scrub_token(part))
            i += 1
    return "".join(out)


def _receipt_scrub_tree(value):
    if isinstance(value, str):
        return _receipt_scrub(value)
    if isinstance(value, list):
        return [_receipt_scrub_tree(item) for item in value]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            new_key = _receipt_scrub(key) if isinstance(key, str) else key
            out[new_key] = _receipt_scrub_tree(item)
        return out
    return value


def _basename_text(value) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip().strip('"\'')
    if not raw:
        return None
    base = _receipt_basename_core(raw)
    return base or None


def _receipt_basename(value):
    return _basename_text(value)


def _receipt_commands(stage: str) -> list:
    common_tail = "（工作台只读解释，实际操作回前台 CLI；不执行）"
    if stage == "build":
        return [
            {
                "label": "只读计划",
                "command": ("python run.py --action storyline-plan --file "
                            "data_win --value <defn.yaml> --dir <game.ios> "
                            "--json"),
                "evidence_level": "static",
                "report_hint": "核对房间/对象/门/状态机计划与期望资源集",
            },
            {
                "label": "构建工作区",
                "command": ("python run.py --action storyline-build --value "
                            "<defn.yaml> --workspace <workspace> --file "
                            "data_win --dir <game.ios> --json"),
                "evidence_level": "sandbox",
                "report_hint": "核对 build 回执 o7_structured 与 ops_evidence",
            },
        ]
    if stage == "apply":
        return [
            {
                "label": "应用预览",
                "command": ("python run.py --action storyline-apply --value "
                            "<defn.yaml> --workspace <workspace> --file "
                            "data_win --dir <game.ios> --preview --json"),
                "evidence_level": "sandbox",
                "report_hint": "核对 before、after 指纹与回执",
            },
            {
                "label": "应用提交",
                "command": ("python run.py --action storyline-apply --value "
                            "<defn.yaml> --workspace <workspace> --file "
                            "data_win --dir <game.ios> --commit --json"),
                "evidence_level": "sandbox",
                "report_hint": "提交后核对 after、product sha256",
            },
        ]
    return [
        {
            "label": "前态撤销",
            "command": ("python run.py --action storyline-undo --value "
                        "<defn.yaml> --file data_win --dir <game.ios> --json"),
            "evidence_level": "sandbox",
            "report_hint": "核对 undo_after == before 与备份指纹",
        },
        {
            "label": "通用备份恢复",
            "command": ("python run.py --action undo --file data_win "
                        "--value data_win --dir <game.ios>"),
            "evidence_level": "sandbox",
            "report_hint": "用户手动恢复时核对 .bak 指纹",
        },
    ]


def _receipt_note(text: str) -> str:
    return text + "（工作台只读解释，实际操作回前台 CLI；不执行）"


def _receipt_alias_normalize(rcpt: dict, idx: int, conversions: list,
                             warnings: list, stage_warnings: list) -> dict:
    for old, new in _RECEIPT_ALIASES:
        if old == new or old not in rcpt:
            continue
        if new in rcpt:
            if rcpt[new] != rcpt[old]:
                stage_warnings.append(
                    f"回执[{idx}]: 旧字段 {old} 与 {new} 同时存在且值不同，"
                    "保留新字段")
            rcpt.pop(old, None)
            continue
        rcpt[new] = rcpt.pop(old)
        conversions.append({
            "from": old, "to": new, "kind": "receipt-rename",
            "source": f"receipts[{idx}]",
        })
        msg = f"回执[{idx}][{new}]: 旧字段 {old} → {new} 兼容转换"
        stage_warnings.append(msg)
        warnings.append(msg)
    return rcpt


def _receipt_classify(rcpt: dict, idx: int, warnings: list,
                      conversions: list, stage_warnings: list):
    schema = rcpt.get("schema")
    if schema is not None and not isinstance(schema, str):
        raise errors.ValidationError(
            f"receipts[{idx}].schema 必须是字符串（收到类型 "
            f"{type(schema).__name__}）")
    explicit = rcpt.get("stage")
    if explicit is not None and explicit not in _RECEIPT_STAGES:
        raise errors.ValidationError(
            f"receipts[{idx}].stage 不支持: {explicit!r}（允许: "
            f"{list(_RECEIPT_STAGES)}）")
    recognized = True
    stage = None
    if explicit is not None:
        stage = explicit
    schema_out = schema
    if schema is None:
        recognized = False
        schema_out = None
        schema_msg = "回执缺 schema（旧版）；按字段推断阶段"
        if explicit is None:
            if ("product" in rcpt or "workspace" in rcpt
                    or "declared_diff" in rcpt or "declared_structure" in rcpt):
                stage = "build"
            elif ("undo_after_sha256" in rcpt or rcpt.get("status") == "undone"
                    or "after_sha256" in rcpt or "before_sha256" in rcpt):
                stage = "apply"
            elif "undo_backup" in rcpt or "restored" in rcpt:
                stage = "undo"
            else:
                stage = None
        conversions.append({
            "from": "schema(缺省)", "to": "回执阶段按字段推断",
            "kind": "receipt-default-schema", "source": f"receipts[{idx}]",
        })
        warnings.append(f"回执[{idx}]: {schema_msg}（旧版本兼容 warning）")
        stage_warnings.append(schema_msg)
    elif schema in _BUILD_SCHEMAS:
        stage = stage or "build"
    elif schema == _APPLY_SCHEMA:
        stage = stage or "apply"
    elif _RECEIPT_UNDO_SCHEMA_RE.match(schema):
        stage = stage or "undo"
    else:
        recognized = False
        schema_out = _UNKNOWN_SCHEMA
        if schema.startswith("deterline.storyline-build/"):
            stage = stage or "build"
        elif schema.startswith("deterline.storyline-apply/"):
            stage = stage or "apply"
        elif schema.startswith("deterline.storyline-undo/"):
            stage = stage or "undo"
    if schema is not None and not recognized:
        msg = (f"回执[{idx}]: 未知或旧版本 schema（{_UNKNOWN_SCHEMA}）——"
               "按兼容模式保留字段并标记阶段状态 unknown（warning）")
        warnings.append(msg)
        stage_warnings.append(msg)
        if schema.startswith("deterline.storyline-"):
            conversions.append({
                "from": _UNKNOWN_SCHEMA, "to": "已知 schema 白名单"
                "（build、apply、undo）", "kind": "receipt-schema-unknown",
                "source": f"receipts[{idx}]",
            })
    return stage, schema_out, recognized


def _receipt_extract_hashes(rcpt: dict, idx: int, stage_warnings: list) -> dict:
    out = {}
    for key in _RECEIPT_HASH_KEYS:
        if key not in rcpt or rcpt.get(key) is None:
            continue
        val = rcpt[key]
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()
        else:
            stage_warnings.append(
                f"回执[{idx}].{key} 非字符串哈希，已忽略"
                f"（类型 {type(val).__name__}）")
    return out


def _receipt_extract_backup(stage: str, rcpt: dict, hashes: dict,
                            stage_warnings: list, idx: int):
    order = (("undo_backup", "backup") if stage == "undo"
             else ("backup", "undo_backup"))
    for field in order:
        if field not in rcpt or rcpt.get(field) in (None, ""):
            continue
        raw = rcpt[field]
        name = None
        sha = None
        if isinstance(raw, dict):
            name = _receipt_basename(raw.get("name") or raw.get("path")
                                     or raw.get("file"))
            sha_val = raw.get("sha256")
            if isinstance(sha_val, str) and sha_val:
                sha = sha_val
        else:
            name = _receipt_basename(raw)
        if sha is None:
            explicit = rcpt.get("backup_sha256")
            if isinstance(explicit, str) and explicit:
                sha = explicit
            elif field in ("backup", "undo_backup"):
                if stage == "undo":
                    sha = (hashes.get("undo_after_sha256")
                           or hashes.get("before_sha256"))
                else:
                    sha = hashes.get("before_sha256")
        if not name:
            stage_warnings.append(
                f"回执[{idx}].{field} 无法解析普通文件名 basename，已忽略")
            continue
        return {
            "backup": {"name": name, "sha256": sha},
            "source": f"{stage}.{field}",
            "field": field,
        }
    return None


def _receipt_path_field(value):
    if isinstance(value, dict):
        return _receipt_basename(
            value.get("name") or value.get("path") or value.get("file"))
    return _receipt_basename(value)


def _receipt_paths(rcpt: dict) -> dict:
    out = {
        "target": _receipt_basename(rcpt.get("target")),
        "product": _receipt_basename(rcpt.get("product")),
        "workspace": _receipt_basename(rcpt.get("workspace")),
        "_path": _receipt_basename(rcpt.get("_path")),
        "undo_backup": _receipt_path_field(rcpt.get("undo_backup")),
        "backup": _receipt_path_field(rcpt.get("backup")),
    }
    return out


def _receipt_evidence(stage: str, rcpt: dict, paths: dict,
                      idx: int = -1, stage_warnings=None,
                      warnings_global=None) -> list:
    ev = []
    stage_warnings = stage_warnings if stage_warnings is not None else []
    warnings_global = warnings_global if warnings_global is not None else []
    patch_id = rcpt.get("patch_id")
    if isinstance(patch_id, str) and patch_id:
        ev.append("patch_id=" + _receipt_scrub(patch_id))
    tool = rcpt.get("tool_version")
    if isinstance(tool, str) and tool:
        ev.append("tool_version=" + _receipt_scrub(tool))
    if paths.get("workspace"):
        ev.append("workspace=" + paths["workspace"])
    if stage == "build":
        diff = rcpt.get("declared_diff")
        if isinstance(diff, dict):
            ev.append("declared_diff=" + _receipt_scrub(_canonical_json(diff)))
        ops_ev = rcpt.get("ops_evidence")
        if isinstance(ops_ev, list):
            ev.append(f"ops_evidence={len(ops_ev)} 项")
        diag = rcpt.get("diagnostics")
        if isinstance(diag, list):
            for d in diag:
                ev.append("diagnostic: " + _receipt_scrub(d))
        o7 = rcpt.get("o7_structured")
        if isinstance(o7, dict) and isinstance(o7.get("counts"), dict):
            ev.append("o7_counts=" + _receipt_scrub(
                _canonical_json(o7.get("counts"))))
    elif stage == "apply":
        evid = rcpt.get("evidence")
        if isinstance(evid, str) and evid:
            ev.append("evidence: " + _receipt_scrub(evid))
        flag_id = rcpt.get("flag_id")
        if flag_id is not None:
            if isinstance(flag_id, bool) or not isinstance(flag_id, int):
                ev.append("flag_id=<invalid>")
                msg = (
                    f"回执[{idx}].flag_id 不是安全整数，已输出 <invalid> 并忽略"
                    f"（类型 {type(flag_id).__name__}）")
                stage_warnings.append(msg)
                warnings_global.append(msg)
            else:
                ev.append(f"flag_id={flag_id}")
    else:
        status = rcpt.get("status")
        if isinstance(status, str) and status:
            ev.append("status=" + _receipt_scrub(status))
    if rcpt.get("status") == "undone":
        ev.append("status=undone")
    err = rcpt.get("error")
    if err is not None and not isinstance(err, str):
        err = str(err)
    if isinstance(err, str) and err:
        ev.append("error: " + _receipt_scrub(err))
    if rcpt.get("v2") is not None:
        ev.append("version=" + _receipt_scrub(str(rcpt.get("v2"))))
    # 确定性去重
    seen = set()
    out = []
    for line in ev:
        if line not in seen:
            seen.add(line)
            out.append(line)
    return out


def _receipt_stage_entry(stage: str, rcpt, schema, recognized: bool,
                         warnings_global: list, conversions: list,
                         stage_warnings: list, derived_from: str | None,
                         idx: int | None) -> tuple:
    """返回 (最终 stage dict, 内部 meta)。"""
    commands = _receipt_commands(stage)
    if rcpt is None:
        label = _RECEIPT_LABELS[stage]
        next_steps = [
            _receipt_note(f"补齐 {stage} 阶段回执：按下列占位命令在前台执行并"
                          "保存回执 JSON"),
        ]
        if stage == "build":
            next_steps.append(_receipt_note(
                "storyline-build --value <defn.yaml> --workspace <workspace> "
                "--file data_win --dir <game.ios> --json"))
        elif stage == "apply":
            next_steps.append(_receipt_note(
                "storyline-apply --value <defn.yaml> --workspace <workspace> "
                "--file data_win --dir <game.ios> [--commit] --json"))
        else:
            next_steps.append(_receipt_note(
                "storyline-undo --value <defn.yaml> --file data_win --dir "
                "<game.ios> --json"))
        entry = {
            "stage": stage,
            "label": label,
            "status": "missing",
            "receipt_schema": None,
            "evidence": [],
            "hashes": {},
            "backup": None,
            "paths": _receipt_paths({}),
            "target": None,
            "product": None,
            "workspace": None,
            "undo_backup": None,
            "commands": commands,
            "warnings": list(stage_warnings),
            "next_steps": next_steps,
        }
        return entry, {
            "hashes": {}, "backup_meta": None, "status": "missing",
        }

    hashes = _receipt_extract_hashes(rcpt, idx if idx is not None else -1,
                                     stage_warnings)
    if rcpt.get("error") is not None and not hashes:
        status = "error"
    elif rcpt.get("status") in ("error", "ok", "missing", "undone",
                                "unknown"):
        raw_status = rcpt.get("status")
        if raw_status == "error":
            status = "error"
        elif raw_status == "missing":
            status = "missing"
        elif raw_status == "unknown":
            status = "unknown"
        elif raw_status == "undone":
            status = "undone"
        elif stage == "undo":
            status = "ok"
        else:
            status = "ok" if recognized else "unknown"
    elif stage == "apply" and rcpt.get("status") == "undone":
        status = "undone"
    elif not recognized:
        status = "unknown"
    else:
        status = "ok"
    if rcpt.get("error") is not None and status not in ("error", "unknown"):
        status = "error"
    backup_info = _receipt_extract_backup(
        stage, rcpt, hashes, stage_warnings,
        idx if idx is not None else -1)
    paths = _receipt_paths(rcpt)
    flag_raw = rcpt.get("flag_id")
    if stage != "apply" and flag_raw is not None and (
            isinstance(flag_raw, bool) or not isinstance(flag_raw, int)):
        msg = (f"回执[{idx}].flag_id 不是安全整数，已忽略"
               f"（类型 {type(flag_raw).__name__}）")
        stage_warnings.append(msg)
        warnings_global.append(msg)
    evidence = _receipt_evidence(
        stage, rcpt, paths, idx if idx is not None else -1,
        stage_warnings, warnings_global)
    next_steps = []
    warnings_stage = list(stage_warnings)
    if derived_from:
        warnings_stage.append(
            f"阶段 {stage} 由 {derived_from} 的 status=undone 字段派生")
        evidence.append(f"derived_from={derived_from}")
    if status in ("missing", "error", "unknown"):
        if status == "missing":
            next_steps.append(_receipt_note(
                f"补齐 {stage} 阶段回执后重新生成 receipt 视图"))
        elif status == "error":
            next_steps.append(_receipt_note(
                f"回执含 error：修复后重新执行 {stage} 阶段并保存新回执"))
        else:
            next_steps.append(_receipt_note(
                f"未知/旧版 schema：核对回执版本或重新生成 {stage} 阶段回执"))
    if stage in ("apply", "undo") and backup_info is None:
        msg = (f"阶段 {stage} 回执缺 backup、undo_backup 字段，无法列出备份点"
               "（basename+sha256）")
        warnings_stage.append(msg)
        warnings_global.append(msg)
        next_steps.append(_receipt_note(
            "确认事务备份文件（.bak 或 .bak.<ts>）存在并记录 basename 与 "
            "sha256；工作台不读取磁盘备份"))
    if stage == "build" and rcpt.get("product") is None:
        warnings_stage.append("build 回执缺 product 字段（产品路径 basename 未知）")
    if not next_steps:
        next_steps = []
    entry = {
        "stage": stage,
        "label": _RECEIPT_LABELS[stage],
        "status": status,
        "receipt_schema": schema,
        "evidence": evidence,
        "hashes": hashes,
        "backup": backup_info["backup"] if backup_info else None,
        "paths": paths,
        "target": paths.get("target"),
        "product": paths.get("product"),
        "workspace": paths.get("workspace"),
        "undo_backup": paths.get("undo_backup"),
        "commands": commands,
        "warnings": warnings_stage,
        "next_steps": next_steps,
    }
    if derived_from:
        entry["derived_from"] = derived_from
    if idx is not None and derived_from is None:
        entry["receipt_index"] = idx
    return entry, {
        "hashes": hashes,
        "backup_meta": backup_info,
        "status": status,
    }


def _receipt_continuity_checks(build_h: dict, apply_h: dict,
                               undo_h: dict) -> list:
    def _check(name, left, right, left_name, right_name, extra=""):
        if not left or not right:
            return {
                "check": name,
                "ok": False,
                "detail": (f"不可核对：缺少 {left_name} 或 {right_name}"
                           + (f"（{extra}）" if extra else "")),
            }
        if left == right:
            return {
                "check": name,
                "ok": True,
                "detail": f"一致：{left[:12]}…（{left_name} == {right_name}）"
                          + (f"；{extra}" if extra else ""),
            }
        return {
            "check": name,
            "ok": False,
            "detail": (f"不一致：{left_name}={left[:12]}… ≠ "
                       f"{right_name}={right[:12]}…"
                       + (f"（{extra}）" if extra else "")),
        }

    build_baseline = build_h.get("baseline_sha256")
    build_product = build_h.get("product_sha256")
    apply_baseline = apply_h.get("baseline_sha256")
    apply_before = apply_h.get("before_sha256")
    apply_after = apply_h.get("after_sha256")
    apply_product = apply_h.get("product_sha256")
    product = build_product or apply_product
    undo_after = undo_h.get("undo_after_sha256") or apply_h.get(
        "undo_after_sha256")
    return [
        _check("build_baseline == apply_baseline", build_baseline,
               apply_baseline, "build.baseline_sha256",
               "apply.baseline_sha256"),
        _check("apply_before == build_baseline", apply_before,
               build_baseline, "apply.before_sha256",
               "build.baseline_sha256", "fresh 应用检查；叠加补丁时允许不同"),
        _check("apply_after == product_sha256", apply_after, product,
               "apply.after_sha256", "build 或 apply 的 product_sha256"),
        _check("undo_after == before", undo_after, apply_before,
               "undo.undo_after_sha256", "apply.before_sha256"),
    ]


def _build_receipt(request: dict, req_sha: str) -> dict:
    raw_receipts = request.get("receipts")
    if raw_receipts is None:
        raise errors.ValidationError("receipt.receipts 是必需字段（回执列表）")
    if not isinstance(raw_receipts, list):
        raise errors.ValidationError(
            f"receipt.receipts 必须是列表（收到 {type(raw_receipts).__name__}）")
    options = request.get("options")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise errors.ValidationError("receipt.options 必须是 JSON 对象")
    unknown = sorted(set(options) - {"stage"})
    if unknown:
        raise errors.ValidationError(
            f"receipt.options 未知字段: {unknown}（允许: ['stage']）")
    stage_filter = options.get("stage")
    if stage_filter is None and "stage" in request:
        stage_filter = request.get("stage")
    if stage_filter is not None and stage_filter not in _RECEIPT_STAGES:
        raise errors.ValidationError(
            f"receipt.options.stage 不支持: {stage_filter!r}（允许: "
            f"{list(_RECEIPT_STAGES)}）")

    warnings = []
    conversions = []
    parsed = []
    unknown_receipts = []
    for idx, raw in enumerate(raw_receipts):
        if not isinstance(raw, dict):
            raise errors.ValidationError(
                f"receipts[{idx}] 必须是 JSON 对象")
        rcpt = _diff_json_copy(raw, f"receipts[{idx}]")
        stage_warnings = []
        _receipt_alias_normalize(rcpt, idx, conversions, warnings,
                                 stage_warnings)
        stage, schema, recognized = _receipt_classify(
            rcpt, idx, warnings, conversions, stage_warnings)
        if stage is None:
            unknown_receipts.append(idx)
            continue
        parsed.append({
            "idx": idx, "stage": stage, "rcpt": rcpt, "schema": schema,
            "recognized": recognized,
            "warnings": stage_warnings,
        })
        # 显式 undo 嵌套对象（apply + undo 同回执形态）
        nested_undo = rcpt.get("undo")
        if isinstance(nested_undo, dict) and stage == "apply":
            nested_warnings = [
                f"回执[{idx}]: 从 undo 嵌套对象提取撤销阶段"]
            merged = copy.deepcopy(rcpt)
            merged.pop("undo", None)
            # 剥离 apply 继承的 schema/status 与仅 apply 的 hashes；
            # 嵌套 undo 自带的 schema/status 会在下面覆盖回来。
            for inherited in (
                    "schema", "status", "baseline_sha256", "before_sha256",
                    "after_sha256", "product_sha256"):
                merged.pop(inherited, None)
            for k, v in nested_undo.items():
                merged[k] = _diff_json_copy(v, f"receipts[{idx}].undo.{k}")
            _receipt_alias_normalize(merged, idx, conversions, warnings,
                                     nested_warnings)
            tmp_conversions = []
            tmp_warnings = []
            tmp_stage_warnings = []
            _, nested_schema, nested_recognized = _receipt_classify(
                merged, idx, tmp_warnings, tmp_conversions,
                tmp_stage_warnings)
            for conv in tmp_conversions:
                if conv not in conversions:
                    conversions.append(conv)
            for msg in tmp_warnings:
                if msg not in warnings and msg not in nested_warnings:
                    warnings.append(msg)
            for msg in tmp_stage_warnings:
                if msg not in nested_warnings:
                    nested_warnings.append(msg)
            parsed.append({
                "idx": idx, "stage": "undo", "rcpt": merged,
                "schema": nested_schema, "recognized": nested_recognized,
                "warnings": nested_warnings,
            })

    chosen = {"build": None, "apply": None, "undo": None}
    for item in parsed:
        st = item["stage"]
        if chosen[st] is not None:
            msg = (f"receipts[{item['idx']}]: 阶段 {st} 出现多份回执，采用后"
                   "一份（前一份已忽略）")
            warnings.append(msg)
            item["warnings"].append(msg)
        chosen[st] = item
    # apply 回执 status=undone 且无显式 undo 回执 → 派生 undo 阶段
    if chosen["undo"] is None and chosen["apply"] is not None:
        apply_item = chosen["apply"]
        if apply_item["rcpt"].get("status") == "undone" \
                or apply_item["rcpt"].get("undo_after_sha256") is not None:
            chosen["undo"] = {
                "idx": apply_item["idx"],
                "stage": "undo",
                "rcpt": apply_item["rcpt"],
                "schema": apply_item["schema"],
                "recognized": apply_item["recognized"],
                "warnings": [],
                "derived_from": "apply",
            }

    entries = {}
    meta = {}
    for stage in _RECEIPT_STAGES:
        item = chosen[stage]
        if item is None:
            entry, info = _receipt_stage_entry(
                stage, None, None, True, warnings, conversions, [], None,
                None)
        else:
            derived_from = None
            if item.get("derived_from"):
                derived_from = (f"apply 回执（receipts[{item['idx']}]，"
                                "status=undone）")
            entry, info = _receipt_stage_entry(
                stage, item["rcpt"], item["schema"], item["recognized"],
                warnings, conversions, list(item.get("warnings", [])),
                derived_from, item["idx"])
        entries[stage] = entry
        meta[stage] = info

    if unknown_receipts:
        warnings.append(
            f"receipts: 无法归类阶段的回执索引 {unknown_receipts}（缺少可识别 "
            "schema 与 stage 字段），未进入 build、apply、undo 阶段链")

    # hash chain
    build_h = meta["build"]["hashes"]
    apply_h = meta["apply"]["hashes"]
    undo_h = meta["undo"]["hashes"]
    continuity = _receipt_continuity_checks(build_h, apply_h, undo_h)
    undo_after = (undo_h.get("undo_after_sha256")
                  or apply_h.get("undo_after_sha256"))
    product = build_h.get("product_sha256") or apply_h.get("product_sha256")
    baseline = build_h.get("baseline_sha256") or apply_h.get("baseline_sha256")
    hash_chain = {
        "baseline": baseline,
        "before": apply_h.get("before_sha256"),
        "after": apply_h.get("after_sha256"),
        "product": product,
        "undo_after": undo_after,
        "values": {
            "build": dict(build_h),
            "apply": dict(apply_h),
            "undo": dict(undo_h),
        },
        "continuity": continuity,
    }
    backup_points = []
    seen_bp = set()
    for stage in _RECEIPT_STAGES:
        bm = meta[stage].get("backup_meta")
        if not bm:
            continue
        b = bm["backup"]
        key = (b.get("name"), b.get("sha256"))
        if key in seen_bp:
            continue
        seen_bp.add(key)
        backup_points.append({
            "name": b.get("name"),
            "sha256": b.get("sha256"),
            "source": bm["source"],
        })
    backup_points.sort(key=lambda b: (str(b["name"]), str(b["source"]),
                                     str(b["sha256"])))
    hash_chain["backup_points"] = backup_points

    stage_list = [entries[stage] for stage in _RECEIPT_STAGES]
    if stage_filter is not None:
        stage_list = [entries[stage_filter]]
    if any(entry["status"] == "missing" for entry in entries.values()):
        if not any("缺" in w for w in warnings):
            warnings.append(
                "receipt: 回执链不完整（存在 missing 阶段），next_steps 给出"
                "只读补齐建议，工作台不执行命令")

    data = {
        "stages": stage_list,
        "stage_order": [e["stage"] for e in stage_list],
        "hash_chain": hash_chain,
        "backup_points": backup_points,
        "filter": stage_filter,
        "conversion": conversions,
        "unknown_receipts": unknown_receipts,
        "notes": [
            "工作台只读解释，实际操作回前台 CLI；本视图不执行任何命令、"
            "不读取真实游戏与存档文件。",
            "所有路径字段只保留 basename（target、product、backup、"
            "undo_backup、_path），导出包可分享，不含本机绝对路径或用户名。",
        ],
    }
    view = _base_view(
        "receipt", req_sha, data, warnings, _RECEIPT_LEGEND,
        _a11y("回执阶段链：ok、missing、error、undone、unknown 以文本+字形+"
              "纹理区分，hash continuity 与备份点均附文本说明；路径已脱敏为 "
              "basename。"),
    )
    # 脱敏用户数据与 warnings；静态 legend/a11y 保持原词（如「未知/旧版」）
    view["data"] = _receipt_scrub_tree(view["data"])
    view["warnings"] = _receipt_scrub_tree(view["warnings"])
    return view


# ---------------------------------------------------------------------------
# bundle：多视图汇总
# ---------------------------------------------------------------------------

_BUNDLE_LEGEND = [
    ("view", "子视图", "▤", "solid", "逐个 build_view 的有序子视图"),
    ("command", "占位命令", "⌘", "dashed", "只读占位 CLI 命令（不执行）"),
    ("limitation", "限制说明", "⚠", "hatched", "纯 JSON/无游戏文件/实机待验"),
]


def _bundle_precheck_request(req, i: int) -> None:
    """子视构建前的保守输入预检（请求体 2MB / 定义文本 512KB）。"""
    if not isinstance(req, dict):
        raise errors.ValidationError(
            f"bundle.requests[{i}] 必须是 JSON 对象")
    if req.get("kind") == "bundle":
        raise errors.ValidationError(
            f"bundle.requests[{i}] 不支持嵌套 bundle（请展开子请求）")
    try:
        encoded = json.dumps(
            req, ensure_ascii=False, allow_nan=False,
            separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise errors.ValidationError(
            f"bundle.requests[{i}] 不是可序列化 JSON: {exc}") from None
    req_limit = min(MAX_BUNDLE_REQUEST_BYTES, MAX_VISUAL_REQUEST_BYTES)
    if len(encoded) > req_limit:
        raise errors.ValidationError(
            f"bundle.requests[{i}] 请求体 JSON {len(encoded)} 字节超过上限 "
            f"{req_limit} 字节（构建前输入预检拒绝，"
            "fail-closed）")
    defn_text = req.get("defn_text")
    if isinstance(defn_text, str):
        defn_bytes = len(defn_text.encode("utf-8"))
        if defn_bytes > MAX_VISUAL_DEFN_BYTES:
            raise errors.ValidationError(
                f"bundle.requests[{i}].defn_text {defn_bytes} 字节超过定义"
                f"文本上限 {MAX_VISUAL_DEFN_BYTES} 字节（构建前输入预检"
                "拒绝，fail-closed）")


def _bundle_build(requests, title, input_sha: str) -> dict:
    if not isinstance(requests, list):
        raise errors.ValidationError(
            f"bundle.requests 必须是列表（收到 {type(requests).__name__}）")
    if not requests:
        raise errors.ValidationError("bundle.requests 不能为空（至少一个子请求）")
    if len(requests) > MAX_BUNDLE_REQUESTS:
        raise errors.ValidationError(
            f"bundle.requests 超过请求数上限 {MAX_BUNDLE_REQUESTS}"
            f"（收到 {len(requests)} 个子请求）；请拆分为多个 bundle 或减少子视图")
    _assert_finite_values(requests, "bundle.requests")
    if title is not None:
        if not isinstance(title, str):
            raise errors.ValidationError("bundle.title 必须是字符串或 null")
        if len(title) > MAX_VISUAL_TITLE_CHARS:
            raise errors.ValidationError(
                f"bundle.title 过长（{len(title)} 字符 > 上限 "
                f"{MAX_VISUAL_TITLE_CHARS} 字符）")
        title = _receipt_scrub(title)
        if len(title) > MAX_VISUAL_TITLE_CHARS:
            raise errors.ValidationError(
                f"bundle.title 脱敏后仍过长（{len(title)} 字符 > 上限 "
                f"{MAX_VISUAL_TITLE_CHARS} 字符）")
    views = []
    warnings = []
    commands = []
    defn_shas = []
    kinds = []
    total_output_bytes = 0
    for i, req in enumerate(requests):
        _bundle_precheck_request(req, i)
        try:
            view = build_view(req)
        except errors.ValidationError as exc:
            raise errors.ValidationError(
                f"bundle.requests[{i}] 构建失败: {exc}") from None
        views.append(view)
        try:
            child_bytes = len(json.dumps(
                view, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            raise errors.ValidationError(
                f"bundle.requests[{i}] 子视图无法序列化为 JSON: {exc}") \
                from None
        total_output_bytes += child_bytes
        if total_output_bytes > _MAX_BUNDLE_OUTPUT_BYTES:
            raise errors.ValidationError(
                f"bundle 输出超过字节预算：bundle.requests[{i}] 子视图 JSON "
                f"累计 {total_output_bytes} 字节 > 上限 "
                f"{_MAX_BUNDLE_OUTPUT_BYTES} 字节（输出字节预算限制；在子视图 "
                f"{i} 检查即拒绝）")
        kind = view.get("kind")
        kinds.append(kind)
        ds = view.get("input", {}).get("defn_sha256")
        if ds:
            defn_shas.append(ds)
        commands.append({
            "kind": kind,
            "label": f"visual {kind}（请求 {i}）",
            "command": ("python run.py --action visual --value "
                        "<request.json> --json"),
            "evidence_level": "static",
            "report_hint": "纯 JSON 只读视图；占位路径 <request.json>",
        })
        if kind == "receipt":
            for stage in view.get("data", {}).get("stages", []):
                for cmd in stage.get("commands", []):
                    commands.append({
                        "kind": "receipt",
                        "label": f"receipt {stage.get('stage')}：{cmd.get('label')}",
                        "command": cmd.get("command"),
                        "evidence_level": cmd.get("evidence_level"),
                        "report_hint": cmd.get("report_hint"),
                        "source_stage": stage.get("stage"),
                    })
        if view.get("warnings"):
            warnings.extend(str(w) for w in view["warnings"])
    unique_defn = sorted(set(defn_shas))
    if len(unique_defn) == 1:
        definition_sha256 = unique_defn[0]
    elif len(unique_defn) == 0:
        definition_sha256 = None
    else:
        definition_sha256 = None
        warnings.append(
            f"bundle: 子视图包含 {len(unique_defn)} 个不同定义 sha256，"
            "definition_sha256 置 null（见 definition_sha256s）")
    limitations = [
        "纯 JSON 视图：不读取真实游戏文件/存档，不调用 UTMT，不启动游戏。",
        "所有坐标/尺寸/文本/回执解释均为静态推演；实机渲染、走位与存读档"
        "待游戏内验证。",
        "占位 CLI 命令以 <...> 表示路径参数，工作台不执行；实际操作回前台 CLI。",
        "路径字段仅 basename；导出包可分享，不含本机绝对路径。输出预算：逐"
        "子视图 JSON 累计上限 8MB（8*1024*1024 字节；data.views 与顶层 views "
        "镜像约 2 倍），超限拒绝。",
    ]
    bundle_data = {
        "title": title,
        "kind_order": kinds,
        "definition_sha256": definition_sha256,
        "definition_sha256s": unique_defn,
        "views": views,
        "commands": commands,
        "limitations": limitations,
    }
    top = _base_view(
        "bundle", input_sha, bundle_data, warnings, _BUNDLE_LEGEND,
        _a11y("多视图 bundle：每个子视图保留自身 schema/legend/a11y，"
              "命令与限制均以文本+字形+纹理标注，不只靠颜色。"),
        defn_sha256=definition_sha256,
        schema_override=BUNDLE_SCHEMA,
    )
    # 顶层便捷字段（与 data 镜像；UI/验收可直接取用）
    top["definition_sha256"] = definition_sha256
    top["definition_sha256s"] = unique_defn
    top["title"] = title
    top["views"] = views
    top["commands"] = commands
    top["limitations"] = limitations
    return top


def build_bundle(requests, title=None) -> dict:
    """公开 bundle 构建入口：requests 为请求列表，title 可选。"""
    try:
        _assert_finite_values(requests, "bundle.requests")
        req_obj = {"kind": "bundle", "requests": requests}
        if title is not None:
            req_obj["title"] = title
        sha = _sha256_canonical(req_obj)
        return _bundle_build(requests, title, sha)
    except errors.ValidationError:
        raise
    except RecursionError:
        raise errors.ValidationError(
            "bundle 请求嵌套层级过深（递归超限），已拒绝") from None
    except errors.DeterlineError as exc:
        raise errors.ValidationError(f"bundle: {exc}") from None
    except Exception as exc:
        raise errors.ValidationError(f"bundle: 构建失败: {exc}") from None


# ---------------------------------------------------------------------------
# 公共 view 外壳 / build_view 入口
# ---------------------------------------------------------------------------

def _base_view(kind: str, req_sha: str, data: dict, warnings: list,
               legend: list, a11y: dict, *, defn_sha256=None,
               schema_override=None) -> dict:
    inp = {"sha256": req_sha}
    if defn_sha256 is not None:
        inp["defn_sha256"] = defn_sha256
    if legend and not isinstance(legend[0], dict):
        legend_items = _legend(legend)
    else:
        legend_items = list(legend)
    return {
        "schema": schema_override or VISUAL_SCHEMA,
        "kind": kind,
        "tool_version": _tool_version(),
        "input": inp,
        "warnings": list(warnings),
        "legend": legend_items,
        "a11y": a11y,
        "data": data,
    }


def build_view(request) -> dict:
    """纯函数入口：请求 dict → 版本化 view dict。

    所有失败以 errors.ValidationError 抛出（带可定位中文消息），不返回
    traceback；同输入恒同输出（集合均排序、不读时钟/不读磁盘/不写盘）。
    """
    kind = None
    try:
        kind, req_sha = _validate_request_envelope(request)
        if kind == "bundle":
            return _bundle_build(
                request.get("requests"), request.get("title"), req_sha)
        if kind == "route":
            return _build_route(request, req_sha)
        if kind == "room":
            return _build_room(request, req_sha)
        if kind == "session":
            return _build_session(request, req_sha)
        if kind == "text":
            return _build_text(request, req_sha)
        if kind == "diff":
            return _build_diff(request, req_sha)
        if kind == "receipt":
            return _build_receipt(request, req_sha)
        raise errors.ValidationError(f"未知视图 kind: {kind!r}")
    except errors.ValidationError:
        raise
    except RecursionError:
        raise errors.ValidationError(
            f"{kind or 'request'}: 请求/数据嵌套层级过深（递归超限），"
            "拒绝（fail-closed）") from None
    except errors.DeterlineError as exc:
        raise errors.ValidationError(f"{kind or 'visual'}: {exc}") from None
    except Exception as exc:  # 纯函数层不泄露 traceback
        raise errors.ValidationError(
            f"{kind or 'visual'}: 构建失败: {exc}") from None
