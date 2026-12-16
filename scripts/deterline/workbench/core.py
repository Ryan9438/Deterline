"""作者工作台核心（D02）：模型 ↔ YAML 子集 + 同源合同校验。

纪律：
- 只依赖 stdlib 与 storyline 合同模块；不碰网络、不碰 UTMT、不写盘。
- 校验一律调用 storyline 同源解析器（_read_definition_v2 / _read_definition），
  不复制第二套合同规则；错误按 yaml / schema / shape / contract 分类并定位
  field，CLI 与浏览器看到的拒绝理由来自同一真相源。
- 序列化只产出 yaml_min 支持的确定性子集，导出后可被同一解析器回读。
"""

import hashlib
import re

from .. import errors, storyline
from ..storyline import yaml_min

SESSION_SCHEMA = "deterline.workbench-session/v1"
META_SCHEMA = "workbench"

_KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")

V2_TOP_ORDER = ["schema", "patch_id", "flag_id", "cjk", "rooms", "npcs",
                "doors", "order", "states"]
V2_NPC_ORDER = ["room", "object", "x", "y", "range", "prompt",
                "yes_text", "no_text", "once"]
V2_DOOR_ORDER = ["from", "to", "x", "y", "spawn_x", "spawn_y"]
V2_STATE_ORDER = ["enter", "require", "code"]
V2_STATE_ENTER_ORDER = ["npc", "answer"]
V1_TOP_ORDER = ["schema", "patch_id", "room", "npc", "flag_id", "cjk"]
V1_NPC_ORDER = ["object", "x", "y", "range", "prompt", "yes_text",
                "no_text", "yes_goto", "yes_item", "once"]


# ---------------------------------------------------------------------------
# 纯合成资源目录与离线演示模型（不依赖游戏文件 / UTMT）
# ---------------------------------------------------------------------------

RESOURCE_CATALOG = [
    {
        "id": "room_demo_hall",
        "name": "room_demo_hall",
        "type": "room",
        "capabilities": ["静态单屏", "门锚点", "NPC 放置"],
        "note": "合成演示房间：供离线演示工程使用，不对应真实游戏房间。",
    },
    {
        "id": "room_demo_garden",
        "name": "room_demo_garden",
        "type": "room",
        "capabilities": ["静态单屏", "门锚点", "NPC 放置", "终点房间"],
        "note": "合成演示房间：供离线演示工程使用，不对应真实游戏房间。",
    },
    {
        "id": "obj_demo_npc",
        "name": "obj_demo_npc",
        "type": "object",
        "capabilities": ["纯对话触发", "距离触发"],
        "note": "合成演示对象：示意可放置的 NPC 对象。",
    },
    {
        "id": "obj_demo_switch",
        "name": "obj_demo_switch",
        "type": "object",
        "capabilities": ["选择触发", "状态转换"],
        "note": "合成演示对象：示意可承载选择与状态转换的对象。",
    },
    {
        "id": "obj_npc_marker",
        "name": "obj_npc_marker",
        "type": "object",
        "capabilities": ["选择对话", "状态转换", "演示模型默认对象"],
        "note": "演示模型使用的合成 NPC 标记对象（名称仅用于离线示例）。",
    },
]


DEMO_MODEL = {
    "schema": storyline.DEFN_SCHEMA_V2,
    "patch_id": "det_workbench_demo",
    "flag_id": 361,
    "cjk": True,
    "rooms": {
        "hall": "room_demo_hall",
        "garden": "room_demo_garden",
    },
    "npcs": {
        "greeter": {
            "room": "hall",
            "object": "obj_npc_marker",
            "x": 160,
            "y": 200,
            "range": 60,
            "prompt": "* 欢迎来到合成演示大厅。要前往花园看看吗？& &         Yes         No      \\C ",
            "yes_text": "* 穿过南侧的门就能到达花园。/%%",
            "no_text": "* 那就先在这里转转吧。/%%",
            "once": True,
        },
        "keeper": {
            "room": "garden",
            "object": "obj_npc_marker",
            "x": 180,
            "y": 160,
            "range": 60,
            "prompt": "* 花坛旁的小门通向大厅，要回去吗？& &         Yes         No      \\C ",
            "yes_text": "* 这就回去。/%%",
            "no_text": "* 再多看一会儿。/%%",
            "once": True,
        },
    },
    "doors": {
        "to_garden": {
            "from": "hall",
            "to": "garden",
            "x": 160,
            "y": 80,
            "spawn_x": 160,
            "spawn_y": 260,
        },
    },
    "order": ["npc:greeter", "door:to_garden", "npc:keeper"],
    "states": {
        "persistence": "session",
        "initial": "idle",
        "idle": None,
        "talking": {
            "enter": {"npc": "greeter", "answer": "yes"},
            "require": "idle",
        },
        "visiting": {
            "enter": {"npc": "keeper", "answer": "yes"},
            "require": "talking",
        },
    },
}


# ---------------------------------------------------------------------------
# YAML 子集序列化（yaml_min 子集：块映射 / 块序列 / 单引号字符串 / bool / int）
# ---------------------------------------------------------------------------

def _check_key(key, path="") -> str:
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        where = f"（字段 {path}）" if path else ""
        raise errors.ValidationError(
            f"键名不合法{where}: {key!r}（须匹配 {_KEY_RE.pattern}）")
    return key


def _scalar_text(value, path) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if "\n" in value or "\r" in value:
            raise errors.ValidationError(
                f"字段 {path or '<value>'} 的字符串含换行符（\\n/\\r）——"
                "YAML 子集不支持多行字符串")
        return "'" + value.replace("'", "''") + "'"
    raise errors.ValidationError(
        f"字段 {path or '<value>'} 的值类型不支持: {type(value).__name__}"
        "（仅接受字符串/整数/布尔/映射/标量序列）")


def _model_error(message: str, field, code: str = "shape"):
    """构造带 field/code 的校验异常（HTTP 层可直接复用，不靠正则猜测）。"""
    exc = errors.ValidationError(message)
    exc.field = field
    exc.code = code
    return exc


def _reject_unknown_keys(mapping: dict, allowed, prefix: str):
    unknown = [key for key in mapping if key not in allowed]
    if not unknown:
        return
    names = sorted(str(key) for key in unknown)
    first = names[0]
    field = f"{prefix}.{first}" if prefix else first
    label = f"{prefix} 未知字段" if prefix else "未知字段"
    raise _model_error(
        f"{label}: {names}（字段 {field}；允许: {sorted(allowed)}）", field)


def _reject_null(value, field: str):
    if value is None:
        raise _model_error(
            f"字段 {field} 不得为 null（已知字段不能为空值；可选键缺省请省略键）",
            field)


def _require_mapping(value, field: str):
    if not isinstance(value, dict):
        raise _model_error(
            f"字段 {field} 必须是映射（收到 {type(value).__name__}）", field)


def _validate_v2_model_keys(model: dict):
    _reject_unknown_keys(model, storyline.V2_TOP_FIELDS, "")
    for key, value in model.items():
        _reject_null(value, key)
    rooms = model.get("rooms")
    if "rooms" in model:
        _require_mapping(rooms, "rooms")
        for alias, name in rooms.items():
            if name is None:
                raise _model_error(
                    f"字段 rooms.{alias} 不得为 null（房间名必须是非空字符串）",
                    f"rooms.{alias}")
    if "npcs" in model:
        npcs = model["npcs"]
        _require_mapping(npcs, "npcs")
        for nid, spec in npcs.items():
            base = f"npcs.{nid}"
            if spec is None:
                raise _model_error(
                    f"字段 {base} 不得为 null（NPC 规格必须是映射）", base)
            _require_mapping(spec, base)
            _reject_unknown_keys(spec, storyline.V2_NPC_FIELDS, base)
            for key, value in spec.items():
                _reject_null(value, f"{base}.{key}")
    if "doors" in model:
        doors = model["doors"]
        _require_mapping(doors, "doors")
        for did, spec in doors.items():
            base = f"doors.{did}"
            if spec is None:
                raise _model_error(
                    f"字段 {base} 不得为 null（门规格必须是映射）", base)
            _require_mapping(spec, base)
            _reject_unknown_keys(spec, storyline.V2_DOOR_FIELDS, base)
            for key, value in spec.items():
                _reject_null(value, f"{base}.{key}")
    if "states" in model:
        states = model["states"]
        _require_mapping(states, "states")
        if not states:
            raise _model_error(
                "字段 states 必须是非空映射（空映射请省略 states 键）",
                "states")
        initial = states.get("initial")
        for key, value in states.items():
            if key in storyline.V2_STATE_RESERVED_IDS:
                _reject_null(value, f"states.{key}")
                continue
            base = f"states.{key}"
            if not isinstance(key, str) \
                    or not storyline.V2_STATE_ID_RE.fullmatch(key):
                raise _model_error(
                    f"字段 {base} 的状态 id 必须是标识符"
                    f"（{storyline.V2_STATE_ID_RE.pattern}，收到 {key!r}）", base)
            is_initial = isinstance(initial, str) and key == initial
            if value is None:
                if is_initial:
                    continue
                raise _model_error(
                    f"字段 {base} 规格不能为空（裸键形态仅允许用于 initial）",
                    base)
            _require_mapping(value, base)
            if not value:
                if is_initial:
                    continue
                raise _model_error(
                    f"字段 {base} 规格不能为空（非初始态至少需要 enter 或 code）",
                    base)
            _reject_unknown_keys(value, storyline.V2_STATE_FIELDS, base)
            for key2, value2 in value.items():
                path2 = f"{base}.{key2}"
                _reject_null(value2, path2)
            if "enter" in value:
                enter = value["enter"]
                enter_base = f"{base}.enter"
                _require_mapping(enter, enter_base)
                _reject_unknown_keys(
                    enter, storyline.V2_STATE_ENTER_FIELDS, enter_base)
                for ekey, evalue in enter.items():
                    _reject_null(evalue, f"{enter_base}.{ekey}")


def _validate_v1_model_keys(model: dict):
    _reject_unknown_keys(model, storyline.TOP_FIELDS, "")
    for key, value in model.items():
        _reject_null(value, key)
    if "npc" in model:
        npc = model["npc"]
        _require_mapping(npc, "npc")
        _reject_unknown_keys(npc, storyline.NPC_FIELDS, "npc")
        for key, value in npc.items():
            _reject_null(value, f"npc.{key}")


def _validate_model_keys(model: dict):
    if model.get("schema") == storyline.DEFN_SCHEMA:
        _validate_v1_model_keys(model)
    else:
        _validate_v2_model_keys(model)


def _ordered_keys(mapping: dict, order) -> list:
    keys = []
    if order:
        for key in order:
            if key in mapping and key not in keys:
                keys.append(key)
    for key in mapping:
        if key not in keys:
            keys.append(key)
    return keys


def _order_for_path(parts: list, top_schema):
    if not parts:
        if top_schema == storyline.DEFN_SCHEMA:
            return V1_TOP_ORDER
        return V2_TOP_ORDER
    if len(parts) == 3 and parts[0] == "states" and parts[2] == "enter":
        return V2_STATE_ENTER_ORDER
    if len(parts) == 2 and parts[0] == "states":
        # 状态规格映射
        return V2_STATE_ORDER
    if len(parts) == 3 and parts[0] == "states":
        return V2_STATE_ORDER
    if len(parts) == 2 and parts[0] == "npcs":
        return V2_NPC_ORDER
    if len(parts) == 2 and parts[0] == "doors":
        return V2_DOOR_ORDER
    if parts == ["states"]:
        return None  # persistence/initial 由 _ordered_keys 顺序保留 insertion
    if parts == ["npc"]:
        return V1_NPC_ORDER
    return None


def _emit_mapping(lines, indent, mapping, path_parts, top_schema):
    if not isinstance(mapping, dict):
        raise errors.ValidationError(
            f"字段 {'.'.join(path_parts) or '<model>'} 必须是映射"
            f"（收到 {type(mapping).__name__}）")
    extra_order = None
    if path_parts == ["states"]:
        extra_order = ["persistence", "initial"]
    keys = _ordered_keys(mapping, extra_order or _order_for_path(
        path_parts, top_schema))
    # 固定字段顺序优先；states 的 persistence/initial 固定在前，其余保持插入序
    if path_parts == ["states"]:
        rest = [k for k in mapping if k not in ("persistence", "initial")]
        keys = [k for k in ("persistence", "initial") if k in mapping] + rest
    for key in keys:
        child_parts = path_parts + [key]
        path = ".".join(child_parts)
        _check_key(key, ".".join(path_parts))
        value = mapping[key]
        pad = " " * indent
        # states 下仅 initial 的空规格允许裸键（None 或 {}）
        bare_none = (path_parts == ["states"]
                     and key not in storyline.V2_STATE_RESERVED_IDS
                     and mapping.get("initial") == key)
        if value is None:
            if bare_none:
                lines.append(f"{pad}{key}:")
                continue
            raise _model_error(
                f"字段 {path} 不得为 null（已知字段不能为空值；可选键缺省请省略键）",
                path)
        if isinstance(value, dict):
            if not value:
                lines.append(f"{pad}{key}:")
            else:
                lines.append(f"{pad}{key}:")
                _emit_mapping(lines, indent + 2, value, child_parts,
                              top_schema)
            continue
        if isinstance(value, list):
            if not value:
                lines.append(f"{pad}{key}:")
                continue
            lines.append(f"{pad}{key}:")
            for index, item in enumerate(value):
                item_path = f"{path}[{index}]"
                if isinstance(item, (dict, list)) or item is None:
                    raise errors.ValidationError(
                        f"字段 {item_path} 必须是标量（YAML 子集不支持嵌套序列）")
                lines.append(" " * (indent + 2) + "- "
                             + _scalar_text(item, item_path))
            continue
        lines.append(f"{pad}{key}: {_scalar_text(value, path)}")


def serialize_definition(model) -> str:
    """模型 → yaml_min 子集文本（固定字段顺序；仅显式省略可选键）。

    序列化前按 storyline 同源字段常量做严格键集/空值校验：未知键（即使
    值为 None）与已知字段的非法 null 一律拒绝，绝不静默丢弃。
    """
    if not isinstance(model, dict):
        raise errors.ValidationError("模型必须是映射")
    _validate_model_keys(model)
    top_schema = model.get("schema")
    lines: list[str] = []
    _emit_mapping(lines, 0, model, [], top_schema)
    return "\n".join(lines) + ("\n" if lines else "")


# ---------------------------------------------------------------------------
# 同源校验（复用 storyline 合同解析器）
# ---------------------------------------------------------------------------

def _error(code: str, message: str, field) -> dict:
    return {"code": code, "message": str(message), "field": field}


def _result(ok, version, schema, errors_list, model, defn_sha256,
            stage, read_only, migration) -> dict:
    return {
        "ok": bool(ok),
        "version": version,
        "schema": schema,
        "errors": errors_list,
        "model": model,
        "defn_sha256": defn_sha256,
        "stage": stage,
        "read_only": bool(read_only),
        "migration": migration,
    }


_SHAPE_MARKERS = (
    "定义必须是映射",
    "缺少必需字段",
    "未知字段",
    "必须是非空映射",
    "必须是映射",
    "必须是布尔",
    "必须是整数",
    "必须是字符串",
    "必须是非空字符串",
    "必须是正整数",
    "必须是非空标量序列",
    "必须是 rooms 别名",
    "必须是标识符",
    "规格不能为空",
    "不得为 null",
    "不能为 null",
    "状态 id 必须",
    "必须是标识符且不含",
    "值类型不支持",
    "换行符",
    "键名不合法",
    "必须是标量",
    "必须是映射",
)


def _classify_message(message: str) -> str:
    if ("schema 必须" in message or "版本漂移" in message
            or "schema 是" in message):
        return "schema"
    if any(marker in message for marker in _SHAPE_MARKERS):
        return "shape"
    if message.startswith("order[") and "必须是" in message:
        return "shape"
    if "必填" in message and "必须" not in message:
        return "shape"
    return "contract"


def _parse_name_list(text: str) -> list:
    return re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text)


def _field_prefix(message: str):
    m = re.search(
        r"(npcs\.[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
        r"|doors\.[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
        r"|states\.[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
        r"|rooms\.[A-Za-z_][A-Za-z0-9_]*"
        r"|npc(?=\s*(?:未知字段|缺少必需字段)))",
        message)
    if m:
        return m.group(0)
    return None


def _extract_field(message: str):
    if message.startswith("persistence=flag"):
        return "states"
    if message.startswith("states:"):
        return "states"
    m = re.search(
        r"字段 ([A-Za-z_][A-Za-z0-9_.]*(?:\[\d+\])?)", message)
    if m:
        return m.group(1)
    m = re.search(r"(?:未知字段|缺少必需字段):\s*\[(.*?)\]", message)
    if m:
        names = _parse_name_list(m.group(1))
        prefix = _field_prefix(message)
        if names:
            if prefix:
                return f"{prefix}.{names[0]}"
            return names[0]
    m = re.search(
        r"(?:npcs|doors|rooms|states|npc)"
        r"(?:\.[A-Za-z_][A-Za-z0-9_]*){1,4}", message)
    if m:
        return m.group(0)
    m = re.search(r"order\[\d+\]", message)
    if m:
        return m.group(0)
    m = re.search(
        r"(?<![A-Za-z0-9_.])"
        r"(schema|patch_id|flag_id|cjk|rooms|npcs|doors|order|states|"
        r"room|npc|object|range|prompt|yes_text|no_text|once|yes_goto|"
        r"yes_item)\b", message)
    if m:
        return m.group(1)
    return None


def _v2_doc_to_model(doc: dict) -> dict:
    model: dict = {
        "schema": doc["schema"],
        "patch_id": doc["patch_id"],
    }
    if doc.get("flag_id") is not None:
        model["flag_id"] = doc["flag_id"]
    if "cjk" in doc:
        model["cjk"] = bool(doc["cjk"])
    model["rooms"] = {alias: name for alias, name in doc["rooms"].items()}
    npcs: dict = {}
    for nid, spec in doc["npcs"].items():
        out: dict = {}
        for key in V2_NPC_ORDER:
            if key in spec and spec[key] is not None:
                out[key] = spec[key]
        for key, value in spec.items():
            if key not in out and value is not None:
                out[key] = value
        npcs[nid] = out
    model["npcs"] = npcs
    doors_in = doc.get("doors") or {}
    if doors_in:
        doors: dict = {}
        for did, spec in doors_in.items():
            out = {}
            for key in V2_DOOR_ORDER:
                if key in spec and spec[key] is not None:
                    out[key] = spec[key]
            for key, value in spec.items():
                if key not in out and value is not None:
                    out[key] = value
            doors[did] = out
        model["doors"] = doors
    model["order"] = list(doc["order"])
    states = doc.get("states")
    if states:
        sim: dict = {
            "persistence": states["persistence"],
            "initial": states["initial"],
        }
        smap = states.get("map") or {}
        for sid, spec in smap.items():
            if sid == states["initial"] and not spec:
                sim[sid] = None
                continue
            out = {}
            for key in V2_STATE_ORDER:
                if key in spec and spec[key] is not None:
                    if key == "enter" and isinstance(spec[key], dict):
                        enter = {}
                        for ekey in V2_STATE_ENTER_ORDER:
                            if ekey in spec[key] and spec[key][ekey] is not None:
                                enter[ekey] = spec[key][ekey]
                        for ekey, evalue in spec[key].items():
                            if ekey not in enter and evalue is not None:
                                enter[ekey] = evalue
                        out[key] = enter
                    else:
                        out[key] = spec[key]
            for key, value in spec.items():
                if key not in out and value is not None:
                    out[key] = value
            sim[sid] = out
        model["states"] = sim
    return model


def _v1_doc_to_model(doc: dict) -> dict:
    npc_in = doc["npc"]
    npc: dict = {}
    for key in V1_NPC_ORDER:
        if key in npc_in and npc_in[key] is not None:
            npc[key] = npc_in[key]
    for key, value in npc_in.items():
        if key not in npc and value is not None:
            npc[key] = value
    return {
        "schema": doc["schema"],
        "patch_id": doc["patch_id"],
        "room": doc["room"],
        "npc": npc,
        "flag_id": doc["flag_id"],
        "cjk": bool(doc.get("cjk", False)),
    }


def _build_v1_migration(v1_doc: dict, v1_model: dict) -> dict:
    warnings: list[str] = []
    npc_in = v1_model["npc"]
    npc_out: dict = {"room": "main"}
    for key in V2_NPC_ORDER:
        if key == "room":
            continue
        if key in npc_in and npc_in[key] is not None:
            npc_out[key] = npc_in[key]
    for key in npc_in:
        if key not in storyline.V2_NPC_FIELDS:
            warnings.append(
                f"v1 字段 npc.{key} 在 v2 无对应字段，未迁移（请人工改写语义）")
    model: dict = {
        "schema": storyline.DEFN_SCHEMA_V2,
        "patch_id": v1_model["patch_id"],
    }
    flag = v1_model.get("flag_id")
    lo, hi = storyline.V2_FLAG_RANGE
    if isinstance(flag, int) and not isinstance(flag, bool) and lo <= flag <= hi:
        model["flag_id"] = flag
    else:
        warnings.append(
            f"v1 flag_id={flag!r} 不在 v2 可读写边界 {lo}..{hi}，"
            "迁移预览中省略（请确认后人工处理）")
    if "cjk" in v1_doc:
        model["cjk"] = bool(v1_model.get("cjk", False))
    model["rooms"] = {"main": v1_model["room"]}
    model["npcs"] = {"main": npc_out}
    model["order"] = ["npc:main"]
    text = serialize_definition(model)
    return {
        "available": True,
        "target_schema": storyline.DEFN_SCHEMA_V2,
        "source_schema": storyline.DEFN_SCHEMA,
        "model": model,
        "text": text,
        "warnings": warnings,
        "notes": [
            "v1 为只读格式：工作台不写回原文件；这里给出 v1→v2 迁移骨架，"
            "请人工核对 yes/no 分支、goto/item 等 v1 专有语义。",
            "迁移文本与编辑器导出共用同一个序列化器，可交给 storyline-plan 预检。",
        ],
    }


def validate_definition(text) -> dict:
    """同源校验定义文本 → 统一结果形状（供 CLI / HTTP / 浏览器共用）。"""
    if not isinstance(text, str):
        sha = hashlib.sha256(str(text).encode("utf-8", errors="replace")).hexdigest()
        return _result(False, None, None,
                       [_error("shape", "定义文本必须是字符串", None)],
                       None, sha, "shape", False, None)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        peek = yaml_min.parse(text)
    except yaml_min.YamlMinError as exc:
        message = str(exc)
        return _result(False, None, None,
                       [_error("yaml", message, _extract_field(message))],
                       None, sha, "yaml", False, None)
    except ValueError as exc:
        message = str(exc)
        return _result(False, None, None,
                       [_error("yaml", message, _extract_field(message))],
                       None, sha, "yaml", False, None)
    if not isinstance(peek, dict):
        return _result(False, None, None,
                       [_error("shape", "定义必须是映射", None)],
                       None, sha, "shape", False, None)
    schema_raw = peek.get("schema")
    if "schema" in peek and schema_raw not in (
            storyline.DEFN_SCHEMA, storyline.DEFN_SCHEMA_V2):
        message = (f"schema 必须是 {storyline.DEFN_SCHEMA} 或 "
                   f"{storyline.DEFN_SCHEMA_V2}（收到 {schema_raw!r}）"
                   "——版本漂移拒绝")
        return _result(False, None,
                       schema_raw if isinstance(schema_raw, str) else None,
                       [_error("schema", message, "schema")],
                       None, sha, "schema", False, None)
    is_v2 = schema_raw == storyline.DEFN_SCHEMA_V2
    version = "v2" if is_v2 else ("v1" if schema_raw == storyline.DEFN_SCHEMA
                                  else None)
    schema_value = (storyline.DEFN_SCHEMA_V2 if is_v2 else
                    (storyline.DEFN_SCHEMA if schema_raw == storyline.DEFN_SCHEMA
                     else None))
    parser = (storyline._read_definition_v2 if is_v2
              else storyline._read_definition)
    read_only = bool(version == "v1")
    try:
        doc = parser(text)
    except storyline.StorylineError as exc:
        message = str(exc)
        code = _classify_message(message)
        return _result(False, version, schema_value,
                       [_error(code, message, _extract_field(message))],
                       None, sha, code, read_only, None)
    except yaml_min.YamlMinError as exc:
        message = str(exc)
        return _result(False, version, schema_value,
                       [_error("yaml", message, _extract_field(message))],
                       None, sha, "yaml", read_only, None)
    if is_v2:
        model = _v2_doc_to_model(doc)
        return _result(True, "v2", storyline.DEFN_SCHEMA_V2, [], model, sha,
                       "complete", False, None)
    model = _v1_doc_to_model(doc)
    migration = _build_v1_migration(doc, model)
    return _result(True, "v1", storyline.DEFN_SCHEMA, [], model, sha,
                   "complete", True, migration)


# ---------------------------------------------------------------------------
# 导出回读语义比较（server 导出接口用）
# ---------------------------------------------------------------------------

def _clean_mapping(value: dict, keep_none_keys=None) -> dict:
    """递归复制映射并保留完整键集（包括显式 null/空映射）。

    归一化比较必须能发现键集差异，不能把 None/空映射静默清理掉。
    keep_none_keys 为兼容旧签名保留（不再有丢弃行为）。
    """
    if not isinstance(value, dict):
        return value
    out: dict = {}
    for key, item in value.items():
        if isinstance(item, dict):
            out[key] = _clean_mapping(item)
        elif isinstance(item, list):
            out[key] = list(item)
        else:
            out[key] = item
    return out


def _normalize_states(states: dict) -> dict:
    if not states:
        return {}
    out: dict = {}
    initial = states.get("initial")
    if "persistence" in states:
        out["persistence"] = states["persistence"]
    else:
        # 解析器默认 persistence=session；合法省略必须与回读一致
        out["persistence"] = "session"
    for key, spec in states.items():
        if key == "persistence":
            continue
        if key == "initial":
            out[key] = spec
            continue
        if key == initial and (spec is None
                               or (isinstance(spec, dict) and not spec)):
            out[key] = None
            continue
        if isinstance(spec, dict):
            spec_out: dict = {}
            for skey, sval in spec.items():
                if skey == "enter" and isinstance(sval, dict):
                    enter_out: dict = {}
                    for ekey, evalue in sval.items():
                        enter_out[ekey] = evalue
                    spec_out[skey] = enter_out
                elif isinstance(sval, dict):
                    spec_out[skey] = _clean_mapping(sval)
                elif isinstance(sval, list):
                    spec_out[skey] = list(sval)
                else:
                    spec_out[skey] = sval
            out[key] = spec_out
        else:
            out[key] = spec
    return out


def normalize_model_for_compare(model):
    """把浏览器提交的模型归一化成与校验回读模型可比较的 JSON 形状。

    保留键集（含显式 null 与嵌套映射键），并补齐解析器默认值
    （states.persistence 缺省 = session；v1 cjk 缺省 = false）。
    """
    if not isinstance(model, dict):
        return model
    is_v1 = model.get("schema") == storyline.DEFN_SCHEMA
    out: dict = {}
    for key, value in model.items():
        if key == "npcs" and isinstance(value, dict):
            out[key] = {
                nid: (_clean_mapping(spec)
                      if isinstance(spec, dict) else spec)
                for nid, spec in value.items()
            }
            continue
        if key == "doors" and isinstance(value, dict):
            if value:
                out[key] = {
                    did: (_clean_mapping(spec)
                          if isinstance(spec, dict) else spec)
                    for did, spec in value.items()
                }
            continue
        if key == "rooms" and isinstance(value, dict):
            out[key] = dict(value)
            continue
        if key == "states" and isinstance(value, dict):
            out[key] = _normalize_states(value)
            continue
        if key == "npc" and isinstance(value, dict) and is_v1:
            out[key] = _clean_mapping(value)
            continue
        if isinstance(value, dict):
            out[key] = _clean_mapping(value)
            continue
        if isinstance(value, list):
            out[key] = list(value)
            continue
        out[key] = value
    if is_v1 and "cjk" not in out:
        out["cjk"] = False
    return out


# ---------------------------------------------------------------------------
# 支持表
# ---------------------------------------------------------------------------

def supported_formats() -> list:
    return [
        {
            "version": "v2",
            "schema": storyline.DEFN_SCHEMA_V2,
            "mode": "read-write",
            "label": "v2 定义（可读写）",
            "note": "表单编辑 + 同源校验 + 导出 YAML；导出文本可直接交给 "
                    "storyline-plan 预检。",
        },
        {
            "version": "v1",
            "schema": storyline.DEFN_SCHEMA,
            "mode": "read-only-migration",
            "label": "v1 定义（只读 + 迁移预览）",
            "note": "只读展示并生成 v1→v2 迁移骨架与警告；不写回原文件。",
        },
        {
            "version": "other",
            "schema": None,
            "mode": "rejected",
            "label": "其他 schema（拒绝）",
            "note": "未知或缺失 schema 在导入前 fail-closed 拒绝，"
                    "CLI 与工作台同源判定。",
        },
    ]


DEMO_TEXT = serialize_definition(DEMO_MODEL)
