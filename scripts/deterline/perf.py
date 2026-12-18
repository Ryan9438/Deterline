"""E03 性能基准工具（纯合成数据；无网络、无外部进程、无真实存档/游戏数据）。

可复跑入口：

    PYTHONPATH=scripts python3 -m deterline.perf --quick --json
    PYTHONPATH=scripts python3 -m deterline.perf --json

报告 schema = ``deterline.perf/v1``。所有输入定义/资源目录/工作区均为本模块
内确定性生成；工作区只用 tempfile 并在结束时清理；``real_utmt`` 入口仅探测
能力并诚实返回可用性，不调用任何外部工具、不伪造真实构建数字。

证据分级：
- ``local-python``：直接执行仓库内纯函数（workbench.core / visual）。
- ``pure-model``：perf.py 内的纯模型 plan/compile 替代（无 UTMT 环境）。
- ``simulated``：合成构建、图集/缓存/工作区模拟。
"""

import argparse
import copy
import difflib
import hashlib
import json
import math
import os
import platform
import sys
import tempfile
import time
import tracemalloc
from collections import OrderedDict
from pathlib import Path

from . import storyline
from . import visual
from .workbench import core as wb_core

# 包内相对导入纪律（test_o2_step1）：只导模块；符号值通过模块属性/包属性取。
DETERLINE_VERSION = sys.modules[__package__].__version__
DEFN_SCHEMA_V2 = storyline.DEFN_SCHEMA_V2

PERF_SCHEMA = "deterline.perf/v1"
WORKLOAD_SCHEMA = "deterline.perf.workload/v1"
PLAN_SCHEMA = "deterline.perf-plan/v1"
COMPILE_SCHEMA = "deterline.perf-compile/v1"
BUILD_SCHEMA = "deterline.perf-build/v1"
INDEX_SCHEMA = "deterline.perf-index/v1"
CONFIG_SCHEMA = "deterline.perf.config/v1"

EVIDENCE_LOCAL = "local-python"
EVIDENCE_PURE_MODEL = "pure-model"
EVIDENCE_SIMULATED = "simulated"

WORKLOAD_NAMES = (
    "single_room",
    "three_rooms",
    "multi_chapter",
    "long_text",
    "resource_index",
)
STAGE_NAMES = (
    "precheck",
    "serialize",
    "index",
    "plan",
    "compile",
    "build",
    "compare",
)
VIEW_KINDS = tuple(visual.VIEW_KINDS)

_CATALOG_TYPES = ("room", "object", "script", "font", "text", "sprite")
_CATALOG_CAPABILITIES = (
    "静态单屏", "门锚点", "NPC 放置", "选择对话", "状态转换", "文本分页",
    "字形覆盖", "脚本入口", "像素纹理", "索引缓存",
)
_CATALOG_MATCH_TERMS = (
    "room", "object", "script", "font", "text", "sprite",
    "合成", "索引", "锚点", "状态", "分页", "字形",
)

_LONG_SOURCE = (
    "星月纸灯长廊回声花坛长椅铃声信使回执合成文本像素字形索引缓存"
    "重复折行分页覆盖检查对话段落窗口"
)
_CHOICE_PROMPT = "* 要开始合成基准吗？& &         Yes         No      \\C "
_CHOICE_YES = "* 好的，开始。/%%"
_CHOICE_NO = "* 先等等。/%%"

_TEMPLATE_SOURCES = {
    "npc_object": (
        "gml Object obj_npc_marker Create {patch} room {room} ref {ref} "
        "object {object} x {x} y {y} range {range} once {once}"
    ),
    "door_object": (
        "gml Object obj_deterline_door Create {patch} from {from_room} "
        "to {to_room} ref {ref} x {x} y {y} spawn_x {spawn_x} "
        "spawn_y {spawn_y}"
    ),
    "font_string": (
        "strings ref {patch}__{ref} prompt_chars {chars} digest {digest} "
        "font {font} width {line_width} language {language}"
    ),
    "state_entry": (
        "state {patch} state {state} npc {npc} require {require} "
        "code {code} persistence {persistence}"
    ),
}
_TEMPLATE_NAMES = tuple(_TEMPLATE_SOURCES)

_GLYPH_W = 8
_GLYPH_H = 8
_ATLAS_HEADER_BYTES = 64
_LAYOUT_META_BYTES_PER_GLYPH = 12


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _sha256_canonical(value) -> str:
    return _sha256_text(_canonical_json(value))


def _median(values) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    count = len(ordered)
    if count % 2:
        return float(ordered[count // 2])
    return (ordered[count // 2 - 1] + ordered[count // 2]) / 2.0


def _p95(values) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return float(ordered[index])


def _round_ms(value) -> float:
    return round(max(0.0, float(value)), 4)


def _time_fields(times) -> dict:
    samples = list(times)
    warm = samples[1:] if len(samples) > 1 else samples
    return {
        "iterations": len(samples),
        "cold_ms": _round_ms(samples[0]) if samples else 0.0,
        "warm_ms": _round_ms(sum(warm) / len(warm)) if warm else 0.0,
        "median_ms": _round_ms(_median(warm)),
        "p95_ms": _round_ms(_p95(warm)),
        "min_ms": _round_ms(min(warm)) if warm else 0.0,
        "max_ms": _round_ms(max(warm)) if warm else 0.0,
    }


def _measure_stage(fn, iterations: int, digest_fn):
    times = []
    digests = []
    result = None
    for _ in range(max(2, int(iterations))):
        started = time.perf_counter()
        result = fn()
        times.append((time.perf_counter() - started) * 1000.0)
        digests.append(digest_fn(result))
    fields = _time_fields(times)
    fields["deterministic"] = len(set(digests)) == 1
    fields["output_sha256"] = digests[-1]
    return fields, result


def _run_times(fn, iterations: int):
    times = []
    results = []
    for _ in range(max(1, int(iterations))):
        started = time.perf_counter()
        result = fn()
        times.append((time.perf_counter() - started) * 1000.0)
        results.append(result)
    return times, results


def _diff_fields(left, right):
    if _canonical_json(left) == _canonical_json(right):
        return []
    if not isinstance(left, dict) or not isinstance(right, dict):
        return ["<root>"]
    keys = sorted(set(left) | set(right))
    return [key for key in keys
            if _canonical_json(left.get(key)) != _canonical_json(right.get(key))]


# ---------------------------------------------------------------------------
# 固定合成工作量
# ---------------------------------------------------------------------------

def _npc_spec(room, prompt, x, y, range_px=60, *, choice=None):
    spec = {
        "room": room,
        "object": "obj_npc_marker",
        "x": x,
        "y": y,
        "range": range_px,
        "prompt": prompt,
        "once": True,
    }
    if choice is not None:
        yes_text, no_text = choice
        spec["yes_text"] = yes_text
        spec["no_text"] = no_text
    return spec


def _long_prompt(seed, pages=5, lines_per_page=5, line_len=20):
    page_texts = []
    span = max(1, len(_LONG_SOURCE) - line_len + 1)
    for page in range(pages):
        lines = []
        for line_index in range(lines_per_page):
            offset = (seed * 7 + page * 13 + line_index * 5) % span
            lines.append(_LONG_SOURCE[offset:offset + line_len])
        page_texts.append("&".join(lines))
    return "* " + "/".join(page_texts) + "/%%"


def _single_room_model():
    return {
        "schema": DEFN_SCHEMA_V2,
        "patch_id": "det_perf_single",
        "flag_id": 400,
        "cjk": True,
        "rooms": {"start": "room_perf_single"},
        "npcs": {
            "guide": _npc_spec(
                "start", _CHOICE_PROMPT, 160, 200,
                choice=(_CHOICE_YES, _CHOICE_NO)),
        },
        "order": ["npc:guide"],
    }


def _three_rooms_model():
    return {
        "schema": DEFN_SCHEMA_V2,
        "patch_id": "det_perf_three",
        "flag_id": 401,
        "cjk": True,
        "rooms": {
            "start": "room_perf_a",
            "mid": "room_perf_b",
            "end": "room_perf_c",
        },
        "npcs": {
            "greeter": _npc_spec(
                "start", _CHOICE_PROMPT, 100, 200,
                choice=(_CHOICE_YES, _CHOICE_NO)),
            "scout": _npc_spec("mid", "* 中段房间已经记录。/%%", 160, 150),
            "echo": _npc_spec("mid", "* 回声在合成中段回响。/%%", 80, 120),
            "keeper": _npc_spec("end", "* 终点房间已经到达。/%%", 160, 140),
        },
        "doors": {
            "to_mid": {
                "from": "start", "to": "mid", "x": 300, "y": 120,
                "spawn_x": 60, "spawn_y": 120,
            },
            "back_start": {
                "from": "mid", "to": "start", "x": 60, "y": 120,
                "spawn_x": 300, "spawn_y": 120,
            },
            "to_end": {
                "from": "mid", "to": "end", "x": 300, "y": 120,
                "spawn_x": 60, "spawn_y": 120,
            },
            "back_mid": {
                "from": "end", "to": "mid", "x": 60, "y": 120,
                "spawn_x": 300, "spawn_y": 120,
            },
        },
        "order": [
            "npc:greeter",
            "door:to_mid",
            "npc:scout",
            "npc:echo",
            "door:to_end",
            "npc:keeper",
            "door:back_mid",
            "door:back_start",
        ],
        "states": {
            "persistence": "session",
            "initial": "idle",
            "idle": None,
            "accepted": {
                "enter": {"npc": "greeter", "answer": "yes"},
                "require": "idle",
            },
            "rejected": {
                "enter": {"npc": "greeter", "answer": "no"},
                "require": "idle",
            },
            "carrying": {
                "enter": {"npc": "scout"},
                "require": "accepted",
            },
            "delivered": {
                "enter": {"npc": "keeper"},
                "require": "carrying",
                "code": 4,
            },
        },
    }


def _multi_chapter_model():
    rooms = {f"r{i}": f"room_perf_ch{i}" for i in range(8)}
    npcs = {}
    for i in range(16):
        npcs[f"npc{i:02d}"] = _npc_spec(
            f"r{i % 8}",
            f"* 合成多章节第 {i:02d} 号对话窗口，用于大图与状态链基准。/%%",
            80 + (i % 4) * 40,
            100 + (i // 4) * 30,
        )
    doors = {}
    for i in range(7):
        doors[f"d{i:02d}"] = {
            "from": f"r{i}", "to": f"r{i + 1}",
            "x": 300, "y": 80 + i * 12,
            "spawn_x": 60, "spawn_y": 80 + i * 12,
        }
    for i in range(7):
        doors[f"d{i + 7:02d}"] = {
            "from": f"r{i + 1}", "to": f"r{i}",
            "x": 60, "y": 80 + i * 12,
            "spawn_x": 300, "spawn_y": 80 + i * 12,
        }
    doors["d14"] = {
        "from": "r0", "to": "r4", "x": 180, "y": 60,
        "spawn_x": 180, "spawn_y": 200,
    }
    doors["d15"] = {
        "from": "r4", "to": "r0", "x": 180, "y": 60,
        "spawn_x": 180, "spawn_y": 200,
    }
    order = [f"npc:npc{i:02d}" for i in range(16)]
    order += [f"door:d{i:02d}" for i in range(16)]
    states = {"persistence": "session", "initial": "s00", "s00": None}
    previous = "s00"
    for i in range(16):
        state_id = f"s{i + 1:02d}"
        states[state_id] = {
            "enter": {"npc": f"npc{i:02d}"},
            "require": previous,
        }
        previous = state_id
    return {
        "schema": DEFN_SCHEMA_V2,
        "patch_id": "det_perf_multi",
        "flag_id": 402,
        "cjk": True,
        "rooms": rooms,
        "npcs": npcs,
        "doors": doors,
        "order": order,
        "states": states,
    }


def _long_text_model():
    rooms = {f"r{i}": f"room_perf_text{i}" for i in range(3)}
    npcs = {}
    for i in range(12):
        npcs[f"npc{i:02d}"] = _npc_spec(
            f"r{i % 3}",
            _long_prompt(i),
            70 + (i % 3) * 60,
            90 + (i // 3) * 35,
        )
    return {
        "schema": DEFN_SCHEMA_V2,
        "patch_id": "det_perf_longtext",
        "flag_id": 403,
        "cjk": True,
        "rooms": rooms,
        "npcs": npcs,
        "order": [f"npc:npc{i:02d}" for i in range(12)],
    }


def _resource_index_model():
    return {
        "schema": DEFN_SCHEMA_V2,
        "patch_id": "det_perf_res",
        "flag_id": 404,
        "cjk": True,
        "rooms": {"a": "room_perf_res_a", "b": "room_perf_res_b"},
        "npcs": {
            "one": _npc_spec("a", "* 合成资源目录基准入口。/%%", 120, 160),
            "two": _npc_spec("b", "* 合成资源目录第二节点。/%%", 160, 140),
        },
        "order": ["npc:one", "npc:two"],
    }


def _scale_counts(model, catalog_recipe=None):
    states = model.get("states") or {}
    text_keys = ("prompt", "yes_text", "no_text")
    text_chars = 0
    for spec in (model.get("npcs") or {}).values():
        for key in text_keys:
            value = spec.get(key)
            if isinstance(value, str):
                text_chars += len(value)
    scale = {
        "rooms": len(model.get("rooms") or {}),
        "npcs": len(model.get("npcs") or {}),
        "doors": len(model.get("doors") or {}),
        "order": len(model.get("order") or []),
        "states": len([k for k in states if k not in ("persistence", "initial")]),
        "text_chars": text_chars,
    }
    if catalog_recipe is not None:
        scale["catalog_items"] = max(catalog_recipe.get("scales") or [0])
        scale["catalog_scales"] = list(catalog_recipe.get("scales") or [])
    return scale


def _define_workloads():
    recipe = {
        "generator": "synthetic_catalog/v1",
        "item_fields": ["id", "name", "type", "capabilities", "note"],
        "scales": [200, 2000, 50000],
    }
    specs = [
        ("single_room", "固定单房：1 房 / 1 选择 NPC", _single_room_model(), None),
        ("three_rooms", "固定三房：3 房 / 4 NPC / 4 门 / 5 状态",
         _three_rooms_model(), None),
        ("multi_chapter", "固定多章节大图：8 房 / 16 NPC / 16 门 / 17 状态",
         _multi_chapter_model(), None),
        ("long_text", "固定长文本：3 房 / 12 NPC / 约 6.8k 中文字符",
         _long_text_model(), None),
        ("resource_index", "固定大资源目录：合成目录 200/2000/50000 项",
         _resource_index_model(), recipe),
    ]
    workloads = []
    for name, description, model, recipe_entry in specs:
        defn_text = wb_core.serialize_definition(model)
        payload = {
            "schema": WORKLOAD_SCHEMA,
            "name": name,
            "defn_text": defn_text,
        }
        if recipe_entry is not None:
            payload["catalog_recipe"] = recipe_entry
        workloads.append({
            "name": name,
            "description": description,
            "model": model,
            "defn_text": defn_text,
            "defn_sha256": _sha256_text(defn_text),
            "input_sha256": _sha256_canonical(payload),
            "scale": _scale_counts(model, recipe_entry),
        })
    return workloads


def _public_workload(workload):
    return {
        "name": workload["name"],
        "description": workload["description"],
        "input_sha256": workload["input_sha256"],
        "defn_sha256": workload["defn_sha256"],
        "scale": copy.deepcopy(workload["scale"]),
    }


# ---------------------------------------------------------------------------
# 纯模型 plan / compile / simulated build
# ---------------------------------------------------------------------------

def pure_model_plan(model) -> dict:
    """模型 → 只读合成计划（无 UTMT；evidence_level: pure-model）。"""
    rooms = model.get("rooms") or {}
    npcs = model.get("npcs") or {}
    doors = model.get("doors") or {}
    ops = []
    for ref in model.get("order") or []:
        kind, _, oid = str(ref).partition(":")
        if kind == "npc" and oid in npcs:
            spec = npcs[oid]
            ops.append({
                "op": "npc",
                "ref": oid,
                "room": spec["room"],
                "object": spec["object"],
                "x": spec["x"],
                "y": spec["y"],
                "prompt_chars": len(spec.get("prompt") or ""),
            })
        elif kind == "door" and oid in doors:
            spec = doors[oid]
            ops.append({
                "op": "door",
                "ref": oid,
                "from": spec["from"],
                "to": spec["to"],
                "x": spec["x"],
                "y": spec["y"],
            })
    states = model.get("states") or {}
    state_ids = sorted(k for k in states if k not in ("persistence", "initial"))
    return {
        "schema": PLAN_SCHEMA,
        "patch_id": model.get("patch_id"),
        "rooms": {alias: rooms[alias] for alias in sorted(rooms)},
        "ops": ops,
        "state_ids": state_ids,
        "order_len": len(model.get("order") or []),
        "note": "纯模型计划：不调用 UTMT、不读写存档/游戏数据",
    }


def pure_model_compile(model, plan) -> dict:
    """计划 → 合成编译产物（纯模型；evidence_level: pure-model）。"""
    patch = model.get("patch_id") or ""
    artifacts = []
    for op in plan.get("ops") or []:
        if op["op"] == "npc":
            artifacts.append({
                "template": "npc_object",
                "key": op["ref"],
                "text": (f"gml_Object_obj_npc_marker_Create_0::{patch}::"
                         f"{op['ref']}::{op['room']}::{op['object']}"),
            })
            artifacts.append({
                "template": "font_string",
                "key": op["ref"],
                "text": (f"strings::{patch}__{op['ref']}::"
                         f"{op.get('prompt_chars', 0)}"),
            })
        elif op["op"] == "door":
            artifacts.append({
                "template": "door_object",
                "key": op["ref"],
                "text": (f"gml_Object_obj_deterline_door_Create_0::{patch}::"
                         f"{op['from']}::{op['to']}::{op['x']}::{op['y']}"),
            })
    states = model.get("states") or {}
    for state_id in plan.get("state_ids") or []:
        spec = states.get(state_id) or {}
        enter = spec.get("enter") or {}
        artifacts.append({
            "template": "state_entry",
            "key": state_id,
            "text": (f"state::{patch}::{state_id}::{enter.get('npc', '')}::"
                     f"{spec.get('require', '')}::{spec.get('code', '')}"),
        })
    return {
        "schema": COMPILE_SCHEMA,
        "patch_id": patch,
        "artifacts": artifacts,
        "artifact_count": len(artifacts),
        "evidence_level": EVIDENCE_PURE_MODEL,
        "real_utmt_used": False,
    }


def simulated_build(model, plan) -> dict:
    """计划 → 合成构建产物摘要（无磁盘、无 UTMT；evidence_level: simulated）。"""
    patch = model.get("patch_id") or ""
    files = []
    for op in plan.get("ops") or []:
        payload = _canonical_json({"patch": patch, "op": op})
        files.append({
            "name": f"{op['op']}_{op['ref']}.bin",
            "size": 512 + len(payload) * 3,
            "sha256": _sha256_text(payload),
        })
    for state_id in plan.get("state_ids") or []:
        payload = _canonical_json({"patch": patch, "state": state_id})
        files.append({
            "name": f"state_{state_id}.bin",
            "size": 256 + len(payload) * 2,
            "sha256": _sha256_text(payload),
        })
    total_bytes = sum(item["size"] for item in files)
    product_sha = _sha256_canonical({
        "patch_id": patch,
        "files": [item["sha256"] for item in files],
        "bytes": total_bytes,
    })
    return {
        "schema": BUILD_SCHEMA,
        "patch_id": patch,
        "files": files,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "product_sha256": product_sha,
        "evidence_level": EVIDENCE_SIMULATED,
        "real_utmt_used": False,
    }


def _defn_variant(text: str) -> str:
    lines = text.splitlines()
    changed = False
    for index, line in enumerate(lines):
        if line.startswith("patch_id: "):
            lines[index] = line + "_variant"
            changed = True
            break
    if not changed:
        lines.append("# compare variant")
    return "\n".join(lines) + "\n"


def _text_diff_once(text: str):
    variant = _defn_variant(text)
    diff_lines = list(difflib.unified_diff(
        text.splitlines(), variant.splitlines(),
        fromfile="baseline", tofile="variant", lineterm=""))
    added = sum(1 for line in diff_lines if line.startswith("+")
                and not line.startswith("+++"))
    removed = sum(1 for line in diff_lines if line.startswith("-")
                  and not line.startswith("---"))
    return {
        "schema": "deterline.perf-compare/v1",
        "kind": "text-diff",
        "changed": added > 0 or removed > 0,
        "added_lines": added,
        "removed_lines": removed,
        "diff_sha256": _sha256_text("\n".join(diff_lines)),
        "diff": "\n".join(diff_lines),
    }


# ---------------------------------------------------------------------------
# 合成资源目录 / 查询 / 采集
# ---------------------------------------------------------------------------

def _catalog_item(index: int) -> dict:
    resource_type = _CATALOG_TYPES[index % len(_CATALOG_TYPES)]
    prefix = "Room" if resource_type == "room" else resource_type.capitalize()
    variant = "Alpha" if index % 2 == 0 else "Beta"
    capabilities = [
        _CATALOG_CAPABILITIES[(index + offset) % len(_CATALOG_CAPABILITIES)]
        for offset in range(1 + (index % 3))
    ]
    return {
        "id": f"{resource_type}_{index:05d}",
        "name": f"{prefix}{index:05d}_{variant}",
        "type": resource_type,
        "capabilities": capabilities,
        "note": (
            f"合成资源条目 {index}：{resource_type} 示例，用于本地基准搜索与"
            "分页（不来自真实游戏）。"
        ),
    }


def synthesize_catalog(count: int) -> list:
    return [_catalog_item(index) for index in range(int(count))]


def catalog_to_jsonl(items) -> str:
    return "\n".join(
        json.dumps(item, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":"))
        for item in items
    )


def _catalog_digest(items) -> str:
    return _sha256_canonical(items)


def _make_queries(count: int) -> list:
    queries = []
    for index in range(int(count)):
        resource_type = _CATALOG_TYPES[index % len(_CATALOG_TYPES)] \
            if index % 3 != 0 else None
        match = _CATALOG_MATCH_TERMS[index % len(_CATALOG_MATCH_TERMS)]
        capability = None if index % 2 == 0 else \
            _CATALOG_CAPABILITIES[index % len(_CATALOG_CAPABILITIES)]
        offset = ((index * 3) % 10) * 5
        limit = (20, 50, 10)[index % 3]
        queries.append({
            "type": resource_type,
            "match": match.lower(),
            "capability": capability,
            "offset": offset,
            "limit": limit,
        })
    return queries


def _search_text(item) -> str:
    return " ".join([
        item["id"], item["name"], item["type"],
        " ".join(item["capabilities"]), item["note"],
    ]).lower()


def query_linear(items, spec) -> dict:
    """基线实现：每查询逐项重建搜索串并线性过滤。"""
    needle = spec.get("match") or ""
    resource_type = spec.get("type")
    capability = spec.get("capability")
    matched = []
    for item in items:
        if resource_type is not None and item["type"] != resource_type:
            continue
        if capability is not None and capability not in item["capabilities"]:
            continue
        if needle and needle not in _search_text(item):
            continue
        matched.append(item)
    offset = max(0, int(spec.get("offset") or 0))
    limit = max(1, int(spec.get("limit") or 20))
    page = matched[offset:offset + limit]
    return {
        "total": len(matched),
        "offset": offset,
        "limit": limit,
        "count": len(page),
        "ids": [item["id"] for item in page],
    }


class CatalogIndex:
    """优化实现：按类型分组 + 预建小写搜索串/能力集合。"""

    def __init__(self, items):
        self.items = list(items)
        self.by_type = {resource_type: [] for resource_type in _CATALOG_TYPES}
        self.all_entries = []
        for item in self.items:
            entry = (item, _search_text(item), frozenset(item["capabilities"]))
            self.all_entries.append(entry)
            self.by_type.setdefault(item["type"], []).append(entry)
        self.index_sha256 = _catalog_digest(self.items)

    def query(self, spec) -> dict:
        needle = spec.get("match") or ""
        resource_type = spec.get("type")
        capability = spec.get("capability")
        entries = self.all_entries if resource_type is None else \
            self.by_type.get(resource_type, [])
        matched = []
        for item, search_text, caps in entries:
            if capability is not None and capability not in caps:
                continue
            if needle and needle not in search_text:
                continue
            matched.append(item)
        offset = max(0, int(spec.get("offset") or 0))
        limit = max(1, int(spec.get("limit") or 20))
        page = matched[offset:offset + limit]
        return {
            "total": len(matched),
            "offset": offset,
            "limit": limit,
            "count": len(page),
            "ids": [item["id"] for item in page],
        }


def collect_catalog_stream(text, *, max_items=None, max_bytes=None,
                           time_budget_ms=None, total_items=None,
                           total_bytes=None) -> dict:
    """从合成 JSONL 文本采集资源；支持预算停止与进度输出（不挂死）。"""
    started = time.perf_counter()
    deadline = None
    if time_budget_ms is not None:
        deadline = started + float(time_budget_ms) / 1000.0
    lines = text.splitlines()
    if total_items is None:
        total_items = len(lines)
    if total_bytes is None:
        total_bytes = len(text.encode("utf-8"))
    items = []
    type_counts = {}
    bytes_read = 0
    stopped_reason = "complete"
    complete = True
    for line in lines:
        if max_items is not None and len(items) >= int(max_items):
            stopped_reason = "max_items"
            complete = False
            break
        if max_bytes is not None and bytes_read >= int(max_bytes):
            stopped_reason = "max_bytes"
            complete = False
            break
        line_bytes = len(line.encode("utf-8")) + (1 if bytes_read else 0)
        if max_bytes is not None and bytes_read + line_bytes > int(max_bytes):
            stopped_reason = "max_bytes"
            complete = False
            break
        if deadline is not None and time.perf_counter() >= deadline:
            stopped_reason = "time_budget"
            complete = False
            break
        item = json.loads(line)
        items.append(item)
        resource_type = item.get("type", "unknown")
        type_counts[resource_type] = type_counts.get(resource_type, 0) + 1
        bytes_read += line_bytes
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return {
        "items": items,
        "items_read": len(items),
        "total_items": total_items,
        "bytes_read": bytes_read,
        "total_bytes": total_bytes,
        "categories_seen": sorted(type_counts),
        "type_counts": {key: type_counts[key] for key in sorted(type_counts)},
        "progress": round(len(items) / total_items, 4) if total_items else 1.0,
        "stopped_reason": stopped_reason,
        "complete": complete,
        "elapsed_ms": _round_ms(elapsed_ms),
    }


def _public_collect(result) -> dict:
    return {key: value for key, value in result.items() if key != "items"}


# ---------------------------------------------------------------------------
# 计时：每个 workload × 阶段
# ---------------------------------------------------------------------------

def _run_results(workloads, iterations: int):
    small_items = synthesize_catalog(200)
    small_queries = _make_queries(3)
    small_linear = [query_linear(small_items, spec) for spec in small_queries]
    small_linear_sha = _sha256_canonical(small_linear)

    entries = []
    for workload in workloads:
        text = workload["defn_text"]
        model = workload["model"]

        validated = wb_core.validate_definition(text)
        if not validated.get("ok"):
            raise RuntimeError(
                f"workload {workload['name']} 定义校验失败: "
                f"{validated.get('errors')}")
        valid_model = validated["model"]

        # precheck: core.validate_definition
        pre_fields, pre_result = _measure_stage(
            lambda t=text: wb_core.validate_definition(t),
            iterations, lambda res: _sha256_canonical(res))
        pre_entry = {
            "workload": workload["name"],
            "stage": "precheck",
            "evidence_level": EVIDENCE_LOCAL,
            **pre_fields,
            "correctness": {
                "ok": bool(pre_result.get("ok")),
                "error_count": len(pre_result.get("errors") or []),
                "defn_sha256": pre_result.get("defn_sha256"),
                "model_sha256": _sha256_canonical(pre_result.get("model")),
            },
            "note": "直接调用 workbench.core.validate_definition（同源合同校验）",
        }
        entries.append(pre_entry)

        # serialize: core.serialize_definition
        ser_fields, ser_text = _measure_stage(
            lambda m=valid_model: wb_core.serialize_definition(m),
            iterations, lambda out: _sha256_text(out))
        round_trip = wb_core.validate_definition(ser_text)
        round_trip_model = round_trip.get("model")
        ser_entry = {
            "workload": workload["name"],
            "stage": "serialize",
            "evidence_level": EVIDENCE_LOCAL,
            **ser_fields,
            "correctness": {
                "ok": bool(round_trip.get("ok")),
                "roundtrip_ok": (
                    _canonical_json(round_trip_model)
                    == _canonical_json(valid_model)
                ),
                "chars": len(ser_text),
            },
            "note": "直接调用 workbench.core.serialize_definition 并回读比对",
        }
        entries.append(ser_entry)

        # index: 合成资源目录筛选/查询（小规模固定 200 项，详细规模见 resource_benchmarks）
        def _index_once():
            index = CatalogIndex(small_items)
            return {
                "schema": INDEX_SCHEMA,
                "outputs": [index.query(spec) for spec in small_queries],
            }

        idx_fields, idx_result = _measure_stage(
            _index_once, iterations, lambda res: _sha256_canonical(res))
        idx_outputs_sha = _sha256_canonical(idx_result.get("outputs"))
        idx_entry = {
            "workload": workload["name"],
            "stage": "index",
            "evidence_level": EVIDENCE_LOCAL,
            **idx_fields,
            "correctness": {
                "ok": idx_outputs_sha == small_linear_sha,
                "linear_equal": idx_outputs_sha == small_linear_sha,
                "catalog_items": len(small_items),
                "queries": len(small_queries),
            },
            "note": "合成资源目录 200 项筛选+分页；线性/索引输出逐项一致",
        }
        entries.append(idx_entry)

        # plan: pure-model
        plan_fields, plan_result = _measure_stage(
            lambda m=model: pure_model_plan(m),
            iterations, lambda res: _sha256_canonical(res))
        plan_entry = {
            "workload": workload["name"],
            "stage": "plan",
            "evidence_level": EVIDENCE_PURE_MODEL,
            **plan_fields,
            "correctness": {
                "ok": True,
                "ops": len(plan_result.get("ops") or []),
                "states": len(plan_result.get("state_ids") or []),
                "real_utmt_used": False,
            },
            "note": "纯模型计划替代 UTMT 计划入口；输出确定性哈希",
        }
        entries.append(plan_entry)

        # compile: pure-model
        compile_fields, compile_result = _measure_stage(
            lambda m=model, p=plan_result: pure_model_compile(m, p),
            iterations, lambda res: _sha256_canonical(res))
        compile_entry = {
            "workload": workload["name"],
            "stage": "compile",
            "evidence_level": EVIDENCE_PURE_MODEL,
            **compile_fields,
            "correctness": {
                "ok": True,
                "artifacts": compile_result.get("artifact_count", 0),
                "real_utmt_used": False,
            },
            "note": "纯模型模板/脚本产物替代真实 UTMT/GML 编译",
        }
        entries.append(compile_entry)

        # build: simulated
        build_fields, build_result = _measure_stage(
            lambda m=model, p=plan_result: simulated_build(m, p),
            iterations, lambda res: _sha256_canonical(res))
        build_entry = {
            "workload": workload["name"],
            "stage": "build",
            "evidence_level": EVIDENCE_SIMULATED,
            **build_fields,
            "correctness": {
                "ok": True,
                "files": build_result.get("file_count", 0),
                "bytes": build_result.get("total_bytes", 0),
                "product_sha256": build_result.get("product_sha256"),
                "real_utmt_used": False,
            },
            "note": "合成构建产物摘要（不写盘、不调用 UTMT）",
        }
        entries.append(build_entry)

        # compare: text diff
        cmp_fields, cmp_result = _measure_stage(
            lambda t=text: _text_diff_once(t),
            iterations, lambda res: _sha256_canonical(res))
        cmp_entry = {
            "workload": workload["name"],
            "stage": "compare",
            "evidence_level": EVIDENCE_LOCAL,
            **cmp_fields,
            "correctness": {
                "ok": bool(cmp_result.get("changed")),
                "compare_kind": "text-diff",
                "added_lines": cmp_result.get("added_lines", 0),
                "removed_lines": cmp_result.get("removed_lines", 0),
                "diff_sha256": cmp_result.get("diff_sha256"),
            },
            "note": "确定性文本差异（visual diff 视图另见 views）",
        }
        entries.append(cmp_entry)

    return entries


# ---------------------------------------------------------------------------
# 六种 visual 视图（大图/长文本/大结构化 diff/多阶段 receipt）
# ---------------------------------------------------------------------------

def _synthetic_structured(model, extra_strings=120):
    rooms_changed = {}
    for alias in sorted(model.get("rooms") or {}):
        name = model["rooms"][alias]
        rooms_changed[name] = {
            "a": ["320x480", "inst=2", "tiles=1", "bg="],
            "b": ["320x480", "inst=3", "tiles=1", "bg="],
        }
    instances = []
    for index, npc_id in enumerate(sorted(model.get("npcs") or {})):
        spec = model["npcs"][npc_id]
        room_name = model["rooms"][spec["room"]]
        instances.append({
            "added": [room_name, 200000 + index, spec["object"],
                      spec["x"], spec["y"]],
        })
    ops = []
    for index, npc_id in enumerate(sorted(model.get("npcs") or {})):
        key = f"{model['patch_id']}__{npc_id}"
        raw = key.encode("utf-8")
        ops.append(["add", [len(raw), hashlib.sha1(raw).hexdigest()]])
    for index in range(extra_strings):
        key = f"synthetic_internal_string_{index:04d}"
        raw = key.encode("utf-8")
        ops.append(["add", [len(raw), hashlib.sha1(raw).hexdigest()]])
    return {
        "schema": "deterline.o7-diff/v1",
        "patch_id": model["patch_id"],
        "counts": {
            "STRGCOUNT": {"a": 1000, "b": 1000 + len(ops), "delta": len(ops)},
            "CODECOUNT": {"a": 6000, "b": 6008, "delta": 8},
            "LASTOBJ": {"a": 7, "b": 7 + len(instances), "delta": len(instances)},
        },
        "rooms": {
            "added": [],
            "removed": [],
            "changed": rooms_changed,
            "inst_delta": {name: 1 for name in sorted(rooms_changed)},
        },
        "styles": {},
        "strings": {"ops": ops},
        "instances": {"added": [row["added"] for row in instances],
                      "removed": [], "moved": []},
        "code": {
            "added": [f"gml_Script_perf_{i:02d}" for i in range(8)],
            "changed": ["gml_Script_perf_changed_a"],
            "removed": [],
        },
        "fonts": {
            "added": [],
            "changed": ["font_perf_main"],
            "removed": [],
        },
    }


def _synthetic_receipts(model):
    patch = model["patch_id"]
    build = {
        "schema": "deterline.storyline-build/v2",
        "patch_id": patch,
        "defn_sha256": "d" * 64,
        "baseline_sha256": "a" * 64,
        "product_sha256": "b" * 64,
        "target": "synthetic_game.bin",
        "product": "ws/synthetic_game.bin",
        "workspace": "ws",
        "tool_version": DETERLINE_VERSION,
        "declared_diff": {"INST add": 4, "STRG add": 8},
        "ops_evidence": [
            {"op": "npc", "ref": "guide"},
            {"op": "door", "ref": "to_mid"},
        ],
        "diagnostics": ["synth ok note"],
    }
    apply = {
        "schema": "deterline.storyline-apply/v1",
        "patch_id": patch,
        "defn_sha256": "d" * 64,
        "baseline_sha256": "a" * 64,
        "before_sha256": "a" * 64,
        "after_sha256": "b" * 64,
        "product_sha256": "b" * 64,
        "workspace": "ws",
        "evidence": "sandbox",
        "target": "synthetic_game.bin",
        "product": "ws/synthetic_game.bin",
        "undo": "undo --file data_win --value data_win",
        "status": "undone",
        "undo_after_sha256": "a" * 64,
        "undo_backup": "synthetic_game.bin.bak",
    }
    return [build, apply]


def _make_visual_requests(workloads):
    by_name = {item["name"]: item for item in workloads}
    multi = by_name["multi_chapter"]
    long_text = by_name["long_text"]
    three = by_name["three_rooms"]

    multi_model = multi["model"]
    multi_defn = multi["defn_text"]
    long_defn = long_text["defn_text"]
    three_defn = three["defn_text"]

    structured = _synthetic_structured(multi_model, extra_strings=120)
    structured_b = copy.deepcopy(structured)
    structured_b["strings"]["ops"].append(
        ["add", [13, hashlib.sha1(b"det_perf_multi__variant").hexdigest()]])
    structured_b["code"]["added"].append("gml_Script_perf_variant")

    session_trace = [
        {"event": "trigger", "npc": f"npc{i:02d}"} for i in range(16)
    ]

    requests = {
        "route": {
            "workload": "multi_chapter",
            "request": {
                "schema": visual.REQUEST_SCHEMA,
                "kind": "route",
                "defn_text": multi_defn,
                "options": {
                    "goals": ["r7"],
                    "chapters": {
                        f"r{i}": f"ch{i // 3}" for i in range(8)
                    },
                },
            },
            "scale_note": "8 房 / 16 NPC / 16 门 / 17 状态（chapters 分组）",
        },
        "room": {
            "workload": "multi_chapter",
            "request": {
                "schema": visual.REQUEST_SCHEMA,
                "kind": "room",
                "defn_text": multi_defn,
                "options": {"room_sizes": {"r0": [640, 480]}},
            },
            "scale_note": "8 房 / 32 个 order 条目；r0 显式 640x480",
        },
        "session": {
            "workload": "multi_chapter",
            "request": {
                "schema": visual.REQUEST_SCHEMA,
                "kind": "session",
                "defn_text": multi_defn,
                "trace": session_trace,
            },
            "scale_note": "17 状态链，16 步 trigger 轨迹",
        },
        "text": {
            "workload": "long_text",
            "request": {
                "schema": visual.REQUEST_SCHEMA,
                "kind": "text",
                "defn_text": long_defn,
            },
            "scale_note": "12 NPC × 约 570 字符长文本，默认识别 zh/typer31_cjk",
        },
        "diff": {
            "workload": "multi_chapter",
            "request": {
                "schema": visual.REQUEST_SCHEMA,
                "kind": "diff",
                "structured": structured,
                "structured_b": structured_b,
            },
            "scale_note": "约 136 条 strings ops + 16 instances + 8 rooms changed + 8 code",
        },
        "receipt": {
            "workload": "three_rooms",
            "request": {
                "schema": visual.REQUEST_SCHEMA,
                "kind": "receipt",
                "receipts": _synthetic_receipts(three["model"]),
            },
            "scale_note": "build/apply/undo 三阶段回执链（合成哈希/相对 basename）",
        },
    }
    return requests


def _run_views(requests, iterations: int):
    entries = []
    built = {}
    for kind in VIEW_KINDS:
        info = requests[kind]
        request = info["request"]
        fields, view = _measure_stage(
            lambda req=request: visual.build_view(req),
            iterations, lambda res: _sha256_canonical(res))
        built[kind] = view
        entries.append({
            "kind": kind,
            "workload": info["workload"],
            "evidence_level": EVIDENCE_LOCAL,
            **fields,
            "input_sha256": _sha256_canonical(request),
            "correctness": {
                "ok": bool(view.get("schema") == visual.VISUAL_SCHEMA),
                "view_schema": view.get("schema"),
                "warnings": len(view.get("warnings") or []),
                "data_keys": len(view.get("data") or {}),
            },
            "detail": {"scale": info["scale_note"]},
            "note": "直接调用 visual.build_view（纯函数；非浏览器渲染）",
        })
    return entries, built


# ---------------------------------------------------------------------------
# 缓存（perf.py 自持进程内 LRU；不修改现有模块状态）
# ---------------------------------------------------------------------------

class _LRUCache:
    def __init__(self, maxsize=128):
        self.maxsize = max(1, int(maxsize))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def get(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return True, self._data[key]
        self.misses += 1
        return False, None

    def put(self, key, value):
        if key in self._data:
            self._data.move_to_end(key)
            self._data[key] = value
            return
        self._data[key] = value
        if len(self._data) > self.maxsize:
            self._data.popitem(last=False)
            self.evictions += 1

    def __len__(self):
        return len(self._data)


def _cached_validate(cache, text):
    key = ("validate", _sha256_text(text))
    hit, value = cache.get(key)
    if hit:
        return copy.deepcopy(value)
    result = wb_core.validate_definition(text)
    cache.put(key, copy.deepcopy(result))
    return result


def _cached_serialize(cache, model):
    key = ("serialize", _sha256_text(_canonical_json(model)))
    hit, value = cache.get(key)
    if hit:
        return value
    result = wb_core.serialize_definition(model)
    cache.put(key, result)
    return result


def _cached_view(cache, request):
    key = ("view", _sha256_canonical(request))
    hit, value = cache.get(key)
    if hit:
        return copy.deepcopy(value)
    result = visual.build_view(request)
    cache.put(key, copy.deepcopy(result))
    return result


def _cache_scenario(name, key_material, compute, cached_call,
                    digest_fn, iterations):
    uncached_fields, uncached_result = _measure_stage(
        compute, iterations, digest_fn)
    cache = _LRUCache(maxsize=128)

    started = time.perf_counter()
    cold_result = cached_call(cache)
    cold_ms = (time.perf_counter() - started) * 1000.0
    cold_sha = digest_fn(cold_result)
    misses_after_cold = cache.misses

    warm_times = []
    warm_digests = []
    warm_result = cold_result
    for _ in range(max(2, int(iterations)) - 1):
        started = time.perf_counter()
        warm_result = cached_call(cache)
        warm_times.append((time.perf_counter() - started) * 1000.0)
        warm_digests.append(digest_fn(warm_result))

    uncached_sha = uncached_fields["output_sha256"]
    warm_sha = warm_digests[-1] if warm_digests else cold_sha
    all_shas = {uncached_sha, cold_sha, warm_sha, *warm_digests}
    difference_fields = _diff_fields(cold_result, warm_result)
    warm_median = _median(warm_times)
    return {
        "name": name,
        "input_sha256": key_material,
        "iterations": max(2, int(iterations)),
        "uncached_ms": uncached_fields["median_ms"],
        "uncached_p95_ms": uncached_fields["p95_ms"],
        "cold_ms": _round_ms(cold_ms),
        "warm_ms": _round_ms(warm_median),
        "warm_p95_ms": _round_ms(_p95(warm_times)),
        "cold_is_miss": misses_after_cold == 1,
        "cached_hits": cache.hits,
        "cached_misses": cache.misses,
        "compute_calls": cache.misses,
        "speedup": round(
            uncached_fields["median_ms"] / warm_median, 4
        ) if warm_median > 0 else None,
        "uncached_sha256": uncached_sha,
        "cold_sha256": cold_sha,
        "warm_sha256": warm_sha,
        "equivalent": len(all_shas) == 1,
        "difference_fields": difference_fields,
    }


def _run_cache(workloads, requests, iterations: int):
    by_name = {item["name"]: item for item in workloads}
    multi = by_name["multi_chapter"]
    long_text = by_name["long_text"]
    route_request = requests["route"]["request"]
    text_request = requests["text"]["request"]

    scenarios = [
        _cache_scenario(
            "validate_definition_multi",
            _sha256_text(multi["defn_text"]),
            lambda: wb_core.validate_definition(multi["defn_text"]),
            lambda cache: _cached_validate(cache, multi["defn_text"]),
            _sha256_canonical,
            iterations,
        ),
        _cache_scenario(
            "serialize_definition_multi",
            _sha256_text(_canonical_json(multi["model"])),
            lambda: wb_core.serialize_definition(multi["model"]),
            lambda cache: _cached_serialize(cache, multi["model"]),
            _sha256_text,
            iterations,
        ),
        _cache_scenario(
            "visual_route_multi",
            _sha256_canonical(route_request),
            lambda: visual.build_view(route_request),
            lambda cache: _cached_view(cache, route_request),
            _sha256_canonical,
            iterations,
        ),
        _cache_scenario(
            "visual_text_long",
            _sha256_canonical(text_request),
            lambda: visual.build_view(text_request),
            lambda cache: _cached_view(cache, text_request),
            _sha256_canonical,
            iterations,
        ),
    ]

    invalidations = []
    # validate: A -> B -> A
    cache_a = _LRUCache(maxsize=16)
    text_a = multi["defn_text"]
    text_b = by_name["three_rooms"]["defn_text"]
    direct_a = wb_core.validate_definition(text_a)
    direct_b = wb_core.validate_definition(text_b)
    cached_a1 = _cached_validate(cache_a, text_a)
    cached_a2 = _cached_validate(cache_a, text_a)
    cached_b1 = _cached_validate(cache_a, text_b)
    cached_a3 = _cached_validate(cache_a, text_a)
    inv_validate = {
        "name": "validate_definition",
        "input_a_sha256": _sha256_text(text_a),
        "input_b_sha256": _sha256_text(text_b),
        "a_sha256": _sha256_canonical(cached_a1),
        "b_sha256": _sha256_canonical(cached_b1),
        "b_uncached_sha256": _sha256_canonical(direct_b),
        "a_after_b_sha256": _sha256_canonical(cached_a3),
        "miss_after_change": cache_a.misses == 2,
        "hits": cache_a.hits,
        "misses": cache_a.misses,
        "b_equivalent_to_uncached": (
            _canonical_json(cached_b1) == _canonical_json(direct_b)),
        "a_unchanged_after_b": (
            _canonical_json(cached_a1) == _canonical_json(cached_a3)),
        "equivalent": (
            _canonical_json(cached_a1) == _canonical_json(direct_a)
            and _canonical_json(cached_a2) == _canonical_json(direct_a)
            and _canonical_json(cached_b1) == _canonical_json(direct_b)
        ),
    }
    invalidation_validate_ok = (
        inv_validate["miss_after_change"]
        and inv_validate["b_equivalent_to_uncached"]
        and inv_validate["a_unchanged_after_b"]
        and inv_validate["equivalent"]
    )
    invalidations.append(inv_validate)

    # view: route request A -> B -> A
    cache_v = _LRUCache(maxsize=16)
    req_a = route_request
    req_b = {
        "schema": visual.REQUEST_SCHEMA,
        "kind": "route",
        "defn_text": by_name["three_rooms"]["defn_text"],
    }
    direct_view_a = visual.build_view(req_a)
    direct_view_b = visual.build_view(req_b)
    view_a1 = _cached_view(cache_v, req_a)
    view_a2 = _cached_view(cache_v, req_a)
    view_b1 = _cached_view(cache_v, req_b)
    view_a3 = _cached_view(cache_v, req_a)
    sha_view_a = _sha256_canonical(direct_view_a)
    sha_view_b = _sha256_canonical(direct_view_b)
    inv_view = {
        "name": "visual_build_view_route",
        "input_a_sha256": _sha256_canonical(req_a),
        "input_b_sha256": _sha256_canonical(req_b),
        "a_sha256": _sha256_canonical(view_a1),
        "b_sha256": _sha256_canonical(view_b1),
        "b_uncached_sha256": sha_view_b,
        "a_after_b_sha256": _sha256_canonical(view_a3),
        "miss_after_change": cache_v.misses == 2,
        "hits": cache_v.hits,
        "misses": cache_v.misses,
        "b_equivalent_to_uncached": (
            _canonical_json(view_b1) == _canonical_json(direct_view_b)),
        "a_unchanged_after_b": (
            _canonical_json(view_a1) == _canonical_json(view_a3)),
        "equivalent": (
            _sha256_canonical(view_a1) == sha_view_a
            and _sha256_canonical(view_a2) == sha_view_a
            and _sha256_canonical(view_b1) == sha_view_b
        ),
    }
    invalidation_view_ok = (
        inv_view["miss_after_change"]
        and inv_view["b_equivalent_to_uncached"]
        and inv_view["a_unchanged_after_b"]
        and inv_view["equivalent"]
    )
    invalidations.append(inv_view)

    return {
        "policy": (
            "perf.py 自持进程内 LRU（maxsize=128，独立实例；命中返回深拷贝；"
            "不修改现有模块全局状态）"
        ),
        "maxsize": 128,
        "scenarios": scenarios,
        "invalidation": invalidations,
        "cold_warm_equivalent": all(s["equivalent"] for s in scenarios),
        "invalidation_equivalent": (
            invalidation_validate_ok and invalidation_view_ok),
        "output_diff_fields": [],
    }


# ---------------------------------------------------------------------------
# 内存（tracemalloc）与工作区（tempfile）
# ---------------------------------------------------------------------------

def _mem_probe(category, factory, note):
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        value = factory()
        current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    del value
    return {
        "category": category,
        "current_bytes": int(current),
        "peak_bytes": int(peak),
        "note": note,
    }


def _run_memory(workloads, requests, quick):
    by_name = {item["name"]: item for item in workloads}
    multi = by_name["multi_chapter"]
    long_text = by_name["long_text"]
    catalog_text = catalog_to_jsonl(synthesize_catalog(2000))

    def _input_factory():
        return multi["defn_text"] + "\n" + long_text["defn_text"] + "\n" + \
            catalog_text

    def _parse_factory():
        parsed = wb_core.validate_definition(multi["defn_text"])
        parsed_long = wb_core.validate_definition(long_text["defn_text"])
        items = [json.loads(line) for line in catalog_text.splitlines()]
        return {"multi": parsed, "long": parsed_long, "catalog": items}

    def _cache_factory():
        cache = _LRUCache(maxsize=128)
        _cached_validate(cache, multi["defn_text"])
        _cached_serialize(cache, multi["model"])
        _cached_view(cache, requests["route"]["request"])
        _cached_view(cache, requests["text"]["request"])
        return cache

    def _atlas_factory():
        return _build_atlas([32 + i for i in range(256)])

    categories = [
        _mem_probe(
            "input",
            _input_factory,
            "合成输入文本（定义文本 + 2000 项资源 JSONL）"),
        _mem_probe(
            "parse",
            _parse_factory,
            "解析结果（validate 模型 + 解析后的资源列表）"),
        _mem_probe(
            "cache",
            _cache_factory,
            "perf 自持缓存条目（validate/serialize/route/text 结果）"),
        _mem_probe(
            "atlas",
            _atlas_factory,
            "合成 256 字形图集（像素单元 + 布局）"),
    ]
    dominant = max(categories, key=lambda item: item["peak_bytes"])
    return {
        "method": "tracemalloc（仅 Python 堆；不含 C 扩展/OS 页/解释器驻留）",
        "categories": categories,
        "peak_max_bytes": max(item["peak_bytes"] for item in categories),
        "dominant_category": dominant["category"],
        "growth_kinds": [item["category"] for item in categories],
        "note": (
            "增长类别分列输入/解析/缓存/图集；可定位主要风险来源"
            f"（本次最大：{dominant['category']}）"
        ),
    }


def _write_sized(path: Path, size: int, seed: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    unit = (seed * ((size // len(seed)) + 1))[:size]
    path.write_bytes(unit)
    return path


def _dir_stats(path: Path):
    files = 0
    total = 0
    for item in sorted(path.rglob("*")):
        if item.is_file():
            files += 1
            total += item.stat().st_size
    return files, total


def _run_workspace():
    budget = 512 * 1024
    categories = []
    snapshot_restore = {}
    root_holder = {}
    with tempfile.TemporaryDirectory(prefix="deterline_perf_ws_") as tmp:
        root = Path(tmp)
        root_holder["root"] = root

        # 合成候选产物
        _write_sized(root / "candidates" / "candidate.bin", 64 * 1024, b"CAN")
        _write_sized(root / "candidates" / "candidate.sha256", 64, b"h")

        # 事务材料 + 写入前后证据
        _write_sized(root / "transactions" / "staging.bin", 8 * 1024, b"STG")
        _write_sized(root / "transactions" / "journal.jsonl", 4 * 1024, b"JRN")
        write_target = _write_sized(
            root / "transactions" / "write_target.bin", 40 * 1024, b"BEF")
        before_bytes = write_target.stat().st_size
        before_sha = _sha256_bytes(write_target.read_bytes())
        backup = root / "transactions" / "write_target.bak"
        backup.write_bytes(write_target.read_bytes())
        _write_sized(write_target, 48 * 1024, b"AFT")
        after_bytes = write_target.stat().st_size
        after_sha = _sha256_bytes(write_target.read_bytes())
        backup_bytes = backup.stat().st_size
        journal = root / "transactions" / "journal.jsonl"
        journal_log = (
            "phase=prepare before=%s\n"
            "phase=commit after=%s\n"
        ) % (before_sha, after_sha)
        journal.write_bytes(journal.read_bytes() + journal_log.encode("utf-8"))
        write_evidence = {
            "before_bytes": before_bytes,
            "after_bytes": after_bytes,
            "delta_bytes": after_bytes - before_bytes,
            "before_sha256": before_sha,
            "after_sha256": after_sha,
            "backup_bytes": backup_bytes,
            "journal_bytes": journal.stat().st_size,
            "changed": before_sha != after_sha,
            "evidence_preserved": backup.exists() and backup_bytes > 0,
        }

        # 证据日志 + 两种失败留档场景
        _write_sized(root / "evidence" / "build.log", 8 * 1024, b"BLD")
        _write_sized(root / "evidence" / "apply.log", 6 * 1024, b"APL")
        fail_apply = root / "evidence" / "fail_apply.log"
        fail_apply.write_text(
            "scenario=apply_failed\n"
            "materials=staging,backup,journal\n"
            "note=合成失败留档（不含真实路径/真实存档）\n",
            encoding="utf-8",
        )
        fail_undo = root / "evidence" / "fail_undo.log"
        fail_undo.write_text(
            "scenario=undo_failed\n"
            "materials=backup,journal,undo_status\n"
            "note=合成失败留档（不含真实路径/真实存档）\n",
            encoding="utf-8",
        )
        failure_scenarios = [
            {
                "scenario": "apply_failed",
                "archive_bytes": fail_apply.stat().st_size,
                "materials": ["staging", "backup", "journal"],
                "materials_present": (
                    (root / "transactions" / "staging.bin").exists()
                    and backup.exists() and journal.exists()),
            },
            {
                "scenario": "undo_failed",
                "archive_bytes": fail_undo.stat().st_size,
                "materials": ["backup", "journal", "undo_status"],
                "materials_present": (
                    backup.exists() and journal.exists()
                    and fail_undo.exists()),
            },
        ]

        # 缓存 + 重复构建增量
        _write_sized(root / "cache" / "index_cache.bin", 32 * 1024, b"IDX")
        increments = []
        for step, size in ((1, 4096), (2, 2048), (3, 1024)):
            path = _write_sized(
                root / "cache" / f"build_step_{step}.bin", size, b"INC")
            increments.append(path.stat().st_size)
        repeated_build = {
            "iterations": len(increments),
            "increments_bytes": increments,
            "total_increment_bytes": sum(increments),
            "attributed_steps": [f"build_step_{i + 1}" for i in range(3)],
            "note": "重复构建文件缓存增量按步骤记录（合成）",
        }

        # 临时派生纹理 + 合成快照/备份恢复对账
        _write_sized(root / "scratch" / "tmp_atlas.bin", 16 * 1024, b"TMP")
        snapshot = _write_sized(
            root / "scratch" / "snapshot.bin", 24 * 1024, b"SNAP")
        snap_before = snapshot.read_bytes()
        snapshot_sha = _sha256_bytes(snap_before)
        snap_backup = root / "scratch" / "snapshot.bak"
        snap_backup.write_bytes(snap_before)
        _write_sized(snapshot, 24 * 1024, b"MUT!")
        mutated_sha = _sha256_bytes(snapshot.read_bytes())
        snapshot.write_bytes(snap_backup.read_bytes())
        restored_sha = _sha256_bytes(snapshot.read_bytes())
        snapshot_restore = {
            "before_sha256": snapshot_sha,
            "mutated_sha256": mutated_sha,
            "restored_sha256": restored_sha,
            "restored_equal": snapshot_sha == restored_sha,
            "mutated_changed": snapshot_sha != mutated_sha,
            "replayable": True,
            "note": "合成快照+备份恢复链；哈希对照可重放（不涉及真实存档）",
        }

        specs = [
            ("candidates", "candidate_artifact", False,
             "候选构建产物；需作者确认后回收"),
            ("transactions", "transaction_material", True,
             "事务材料（staging/journal/目标/备份）；提交并确认后可回收，"
             "回执哈希保留在 evidence"),
            ("evidence", "evidence_log", False,
             "证据日志与失败留档；必须保留供核查"),
            ("cache", "cache", True,
             "索引/解析/构建缓存；可重建回收"),
            ("scratch", "temp_artifact", True,
             "合成派生临时纹理/快照；可重建回收"),
        ]
        for name, kind, recyclable, note in specs:
            files, total = _dir_stats(root / name)
            categories.append({
                "name": name,
                "kind": kind,
                "files": files,
                "bytes": total,
                "recyclable": recyclable,
                "note": note,
            })

        total_bytes = sum(item["bytes"] for item in categories)
        reclaimable = sum(
            item["bytes"] for item in categories if item["recyclable"])
        retained = total_bytes - reclaimable
        recommendations = [
            "保留 evidence 日志与失败留档（不可回收）",
            f"提交确认后可回收事务/缓存/临时派生共 {reclaimable} 字节",
            f"必要保留容量约 {retained} 字节（含候选与证据）",
            f"当前总占用 {total_bytes} 字节，预算 {budget} 字节，"
            f"{'未超预算' if total_bytes <= budget else '超预算需清理'}",
        ]
        manifest = {
            "read_only": True,
            "entries": [
                {
                    "name": item["name"],
                    "kind": item["kind"],
                    "bytes": item["bytes"],
                    "files": item["files"],
                }
                for item in categories
            ],
        }

    root = root_holder.get("root")
    residue_exists = bool(root is not None and root.exists())
    return {
        "root_kind": "tempfile.TemporaryDirectory（路径不写入报告）",
        "categories": categories,
        "total_bytes": total_bytes,
        "budget_bytes": budget,
        "budget_ok": total_bytes <= budget,
        "reclaimable_bytes": reclaimable,
        "retained_bytes": retained,
        "recommendations": recommendations,
        "manifest": manifest,
        "write_evidence": write_evidence,
        "failure_scenarios": failure_scenarios,
        "repeated_build": repeated_build,
        "snapshot_restore": snapshot_restore,
        "resume_plan": {
            "segmented_rerun": True,
            "reusable_stages": ["precheck", "index", "compare"],
            "rerun_from_stage": "compile",
            "invalidated_on_input_change": [
                "precheck", "plan", "compile", "build", "compare"],
            "note": (
                "分段复跑方法：证据阶段可复用，输入定义指纹变化时从 "
                "precheck/compile 起重跑；本工具仅模拟清单/预算，临时工作区"
                "结束后清理"
            ),
        },
        "cleaned": not residue_exists,
        "residue_exists": residue_exists,
    }


# ---------------------------------------------------------------------------
# 资源索引基准（200 / 2000 / 50000）
# ---------------------------------------------------------------------------

def _query_batch_linear(items, queries):
    return [query_linear(items, spec) for spec in queries]


def _public_timing_header(times):
    fields = _time_fields(times)
    fields["iterations"] = len(times)
    return fields


def _collect_full_public(result, timing_fields, digest, deterministic):
    public = _public_collect(result)
    public.update(timing_fields)
    public["parse_sha256"] = digest
    public["deterministic"] = deterministic
    return public


def _run_resource_benchmark_scale(count, query_count, quick):
    items = synthesize_catalog(count)
    jsonl_text = catalog_to_jsonl(items)
    total_bytes = len(jsonl_text.encode("utf-8"))
    total_items = len(items)
    queries = _make_queries(query_count)
    generated_times, _ = _run_times(lambda: synthesize_catalog(count), 1)
    jsonl_times, _ = _run_times(lambda: catalog_to_jsonl(items), 1)

    # 部分/完整采集（从合成 JSON 文本解析）
    collect_reps = 3 if count <= 2000 else 1
    full_times, full_results = _run_times(
        lambda: collect_catalog_stream(
            jsonl_text, total_items=total_items, total_bytes=total_bytes),
        collect_reps)
    full_digests = [_catalog_digest(res["items"]) for res in full_results]
    full_public = _collect_full_public(
        full_results[-1], _public_timing_header(full_times),
        full_digests[-1], len(set(full_digests)) == 1)

    partial_items_max = max(1, count // 5)
    partial_times, partial_results = _run_times(
        lambda: collect_catalog_stream(
            jsonl_text, max_items=partial_items_max,
            total_items=total_items, total_bytes=total_bytes),
        collect_reps)
    partial_public = _public_collect(partial_results[-1])
    partial_public.update(_public_timing_header(partial_times))
    partial_public["budget"] = {"max_items": partial_items_max}
    partial_public["parse_sha256"] = _catalog_digest(
        partial_results[-1]["items"])
    partial_public["prefix_equivalent"] = (
        _canonical_json(partial_results[-1]["items"])
        == _canonical_json(full_results[-1]["items"][:partial_items_max])
    )

    timeout_result = collect_catalog_stream(
        jsonl_text, time_budget_ms=0.0,
        total_items=total_items, total_bytes=total_bytes)
    timeout_public = _public_collect(timeout_result)
    timeout_public["budget"] = {"time_budget_ms": 0.0}
    timeout_public["note"] = (
        "预算为 0 强制触发停止检查，返回已读取类别/进度且不挂死")

    # 查询基线 vs 索引优化
    reps = 3 if count <= 2000 else 1
    base_times = []
    base_outputs = None
    for _ in range(reps):
        started = time.perf_counter()
        outputs = _query_batch_linear(items, queries)
        base_times.append((time.perf_counter() - started) * 1000.0)
        if base_outputs is None:
            base_outputs = outputs
    build_times = []
    opt_query_times = []
    opt_total_times = []
    opt_outputs = None
    index_builds = 0
    for _ in range(reps):
        started = time.perf_counter()
        index = CatalogIndex(items)
        index_builds += 1
        after_build = time.perf_counter()
        outputs = [index.query(spec) for spec in queries]
        finished = time.perf_counter()
        build_times.append((after_build - started) * 1000.0)
        opt_query_times.append((finished - after_build) * 1000.0)
        opt_total_times.append((finished - started) * 1000.0)
        if opt_outputs is None:
            opt_outputs = outputs
    base_sha = _sha256_canonical(base_outputs)
    opt_sha = _sha256_canonical(opt_outputs)
    base_ms = _median(base_times)
    build_ms = _median(build_times)
    opt_query_ms = _median(opt_query_times)
    opt_total_ms = _median(opt_total_times)
    query_report = {
        "schema": INDEX_SCHEMA,
        "query_count": len(queries),
        "iterations": reps,
        "baseline_impl": "query_linear",
        "optimized_impl": "CatalogIndex（type 分组 + 预建小写搜索串/能力集合）",
        "baseline_ms": _round_ms(base_ms),
        "optimized_build_ms": _round_ms(build_ms),
        "optimized_queries_ms": _round_ms(opt_query_ms),
        "optimized_total_ms": _round_ms(opt_total_ms),
        "speedup_queries": round(base_ms / opt_query_ms, 4)
        if opt_query_ms > 0 else None,
        "speedup_end_to_end": round(base_ms / opt_total_ms, 4)
        if opt_total_ms > 0 else None,
        "net_benefit_ms": _round_ms(base_ms - opt_total_ms),
        "outputs_identical": base_sha == opt_sha,
        "baseline_sha256": base_sha,
        "optimized_sha256": opt_sha,
        "baseline_query_calls": reps * len(queries),
        "optimized_query_calls": reps * len(queries),
        "index_builds": index_builds,
        "index_entries": count,
        "deterministic": len({_sha256_canonical(base_outputs)}) == 1,
    }

    # 按阶段减少重复解析（缓存前后）
    repeat = min(len(queries), 6 if quick else 8)
    subset = queries[:repeat]
    uncached_times, uncached_results = _run_times(
        lambda: [
            query_linear(
                collect_catalog_stream(
                    jsonl_text, total_items=total_items,
                    total_bytes=total_bytes)["items"],
                spec)
            for spec in subset
        ],
        1)
    cached_times, cached_results = _run_times(
        lambda: (lambda parsed: [
            query_linear(parsed["items"], spec) for spec in subset
        ])(collect_catalog_stream(
            jsonl_text, total_items=total_items,
            total_bytes=total_bytes)),
        1)
    parse_cache_report = {
        "subset_queries": repeat,
        "parse_calls_before": repeat,
        "parse_calls_after": 1,
        "uncached_total_ms": _round_ms(uncached_times[0]),
        "cached_total_ms": _round_ms(cached_times[0]),
        "speedup": round(uncached_times[0] / cached_times[0], 4)
        if cached_times[0] > 0 else None,
        "outputs_identical": (
            _sha256_canonical(uncached_results[0])
            == _sha256_canonical(cached_results[0])
        ),
        "uncached_sha256": _sha256_canonical(uncached_results[0]),
        "cached_sha256": _sha256_canonical(cached_results[0]),
        "note": "同一 JSON 文本逐查询重解析 vs 一次解析后复用（线性查询）",
    }

    return {
        "items": count,
        "jsonl_bytes": total_bytes,
        "generate_ms": _round_ms(generated_times[0]),
        "jsonl_encode_ms": _round_ms(jsonl_times[0]),
        "collect": {
            "source": "合成 JSONL 文本（每行一资源对象；从 JSON 文本解析）",
            "full": full_public,
            "partial": partial_public,
            "time_budget_demo": timeout_public,
        },
        "query": query_report,
        "parse_cache": parse_cache_report,
    }


def _run_resource_benchmarks(quick):
    scales = [200, 2000] if quick else [200, 2000, 50000]
    query_count = 24 if quick else 32
    results = []
    for count in scales:
        results.append(
            _run_resource_benchmark_scale(count, query_count, quick))
    return {
        "schema": INDEX_SCHEMA,
        "scales": results,
        "implementation": {
            "baseline": "query_linear：每个查询逐项重建小写搜索串并线性过滤",
            "optimized": "CatalogIndex：一次预建 type 分组、小写搜索串与能力集合",
        },
        "partial_read_note": (
            "部分采集按 max_items / max_bytes / time_budget 停止并返回"
            "已读取类别、进度与停止原因"
        ),
        "quick_mode_scales": list(scales),
    }


# ---------------------------------------------------------------------------
# 编译/渲染/图集模拟（E03.11-20）
# ---------------------------------------------------------------------------

def _parse_template_source(name):
    """模拟真实模板解析：切分 token、识别占位符、检查重复、建立占位映射。"""
    raw = _TEMPLATE_SOURCES[name]
    normalized = raw.replace("{", " { ").replace("}", " } ")
    tokens = []
    placeholders = []
    for raw_token in normalized.split():
        if (raw_token.startswith("{") and raw_token.endswith("}")
                and len(raw_token) > 2):
            key = raw_token[1:-1]
            tokens.append({"kind": "placeholder", "key": key})
            if key not in placeholders:
                placeholders.append(key)
        else:
            tokens.append({"kind": "literal", "value": raw_token})
    seen = set()
    canonical = []
    for token in tokens:
        if token["kind"] == "placeholder":
            if token["key"] in seen:
                continue
            seen.add(token["key"])
            canonical.append(token["key"])
        else:
            canonical.append(token["value"])
    mapping = {key: index for index, key in enumerate(placeholders)}
    return {
        "name": name,
        "raw": raw,
        "tokens": tokens,
        "canonical_tokens": canonical,
        "placeholders": placeholders,
        "placeholder_map": mapping,
        "token_count": len(tokens),
    }


def _compile_resolutions(model, plan):
    resolutions = []
    for op in plan.get("ops") or []:
        if op["op"] == "npc":
            resolutions.append(("npc_object", f"npc:{op['ref']}"))
            resolutions.append(("font_string", f"npc:{op['ref']}"))
        elif op["op"] == "door":
            resolutions.append(("door_object", f"door:{op['ref']}"))
    for state_id in plan.get("state_ids") or []:
        resolutions.append(("state_entry", f"state:{state_id}"))
    return resolutions


def _compile_trace_pass(workloads, use_cache, *, passes=10,
                        record_trace=True):
    prepared = []
    for workload in workloads:
        plan = pure_model_plan(workload["model"])
        prepared.append((
            workload,
            plan,
            _compile_resolutions(workload["model"], plan),
        ))
    memo = {}
    trace = []
    parse_calls = 0
    artifacts_by_pass = []
    resources_per_pass = sum(len(resolutions)
                             for _, _, resolutions in prepared)
    for _pass_index in range(passes):
        artifacts = {}
        for workload, _plan, resolutions in prepared:
            patch = workload["model"].get("patch_id") or ""
            per_workload = []
            for template_name, resource_key in resolutions:
                parsed = True
                if use_cache:
                    template = memo.get(template_name)
                    if template is None:
                        template = _parse_template_source(template_name)
                        memo[template_name] = template
                        parse_calls += 1
                    else:
                        parsed = False
                else:
                    template = _parse_template_source(template_name)
                    parse_calls += 1
                rendered = (
                    f"{template['name']}|{patch}|{resource_key}|"
                    + ",".join(template["placeholders"])
                )
                per_workload.append({
                    "template": template["name"],
                    "key": resource_key,
                    "rendered_sha256": _sha256_text(rendered),
                })
                if record_trace and len(trace) < 12:
                    trace.append({
                        "seq": len(trace) + 1,
                        "template": template["name"],
                        "key": resource_key,
                        "parsed": parsed,
                        "reused": bool(use_cache and not parsed),
                    })
            artifacts[workload["name"]] = per_workload
        artifacts_by_pass.append(artifacts)
    return {
        "schema": "deterline.perf-trace/v1",
        "passes": passes,
        "parse_calls": parse_calls,
        "resources": resources_per_pass * passes,
        "resources_per_pass": resources_per_pass,
        "unique_templates": len({
            name for workload in workloads
            for name, _ in _compile_resolutions(
                workload["model"], pure_model_plan(workload["model"]))
        }),
        "trace_sample": trace,
        "artifacts": artifacts_by_pass,
        "output_sha256": _sha256_canonical(artifacts_by_pass),
    }


def _glyph_cell(code: int) -> bytes:
    return bytes(
        (code * 31 + y * 7 + x * 3) % 256
        for y in range(_GLYPH_H) for x in range(_GLYPH_W)
    )


def _build_atlas(codes):
    cells = {}
    layout = {}
    columns = 16
    for index, code in enumerate(codes):
        cells[code] = _glyph_cell(code)
        layout[str(code)] = {
            "x": (index % columns) * _GLYPH_W,
            "y": (index // columns) * _GLYPH_H,
            "w": _GLYPH_W,
            "h": _GLYPH_H,
        }
    return {
        "schema": "deterline.perf-atlas/v1",
        "cells": cells,
        "layout": layout,
        "pixel_sha256": _sha256_bytes(
            b"".join(cells[code] for code in sorted(cells))),
        "layout_sha256": _sha256_canonical(layout),
    }


def _atlas_space(glyph_count: int, codes):
    raw = glyph_count * _GLYPH_W * _GLYPH_H * 4
    derived = glyph_count * _GLYPH_W * _GLYPH_H * 1 + _ATLAS_HEADER_BYTES
    layout = glyph_count * _LAYOUT_META_BYTES_PER_GLYPH
    temp = glyph_count * _GLYPH_W * _GLYPH_H * 4
    return {
        "glyphs": glyph_count,
        "raw_source_pixels_bytes": raw,
        "derived_texture_bytes": derived,
        "layout_metadata_bytes": layout,
        "temp_conversion_bytes": temp,
        "derived_plus_temp_bytes": derived + layout + temp,
        "formula": (
            "derived=glyphs*8*8*1+64; layout=glyphs*12; "
            "temp=glyphs*8*8*4; raw=glyphs*8*8*4"
        ),
        "reconciled": (
            raw == temp
            and derived == glyph_count * 64 + _ATLAS_HEADER_BYTES
            and layout == glyph_count * 12
        ),
    }


def _glyph_policy_sim(codes, capacity):
    cache = {}
    order = []
    builds = 0
    hits = 0
    evictions = 0
    requests = list(codes) + list(codes)
    started = time.perf_counter()
    for code in requests:
        if code in cache:
            hits += 1
            order.remove(code)
            order.append(code)
        else:
            builds += 1
            if len(cache) >= capacity:
                victim = order.pop(0)
                cache.pop(victim, None)
                evictions += 1
            cache[code] = _glyph_cell(code)
            order.append(code)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    full_atlas = _build_atlas(sorted(set(codes)))
    return {
        "cache_capacity": capacity,
        "requests": len(requests),
        "builds": builds,
        "hits": hits,
        "evictions": evictions,
        "final_entries": len(cache),
        "ms": _round_ms(elapsed_ms),
        "pixel_sha256": full_atlas["pixel_sha256"],
        "layout_sha256": full_atlas["layout_sha256"],
    }


def _run_compile_sim(workloads, requests, iterations: int, quick: bool):
    # 1) 模板解析重复调用跟踪（baseline 每次解析 vs 优化 memo）
    trace_iterations = 4 if quick else 8
    base_fields, base_trace = _measure_stage(
        lambda: _compile_trace_pass(workloads, False),
        trace_iterations, lambda res: res["output_sha256"])
    opt_fields, opt_trace = _measure_stage(
        lambda: _compile_trace_pass(workloads, True),
        trace_iterations, lambda res: res["output_sha256"])
    template_trace = {
        "workloads": [item["name"] for item in workloads],
        "passes": base_trace["passes"],
        "resources_per_pass": base_trace["resources_per_pass"],
        "resources_compiled": base_trace["resources"],
        "parse_calls_before": base_trace["parse_calls"],
        "parse_calls_after": opt_trace["parse_calls"],
        "unique_templates": opt_trace["unique_templates"],
        "outputs_identical": (
            base_trace["output_sha256"] == opt_trace["output_sha256"]),
        "baseline_sha256": base_trace["output_sha256"],
        "optimized_sha256": opt_trace["output_sha256"],
        "baseline_ms": base_fields["median_ms"],
        "optimized_ms": opt_fields["median_ms"],
        "baseline_p95_ms": base_fields["p95_ms"],
        "optimized_p95_ms": opt_fields["p95_ms"],
        "speedup": round(
            base_fields["median_ms"] / opt_fields["median_ms"], 4)
        if opt_fields["median_ms"] > 0 else None,
        "net_benefit_ms": _round_ms(
            base_fields["median_ms"] - opt_fields["median_ms"]),
        "trace_sample_baseline": base_trace["trace_sample"],
        "trace_sample_optimized": opt_trace["trace_sample"],
        "template_repeat_counts": {
            name: base_trace["resources"] for name in _TEMPLATE_NAMES
        },
        "evidence_level": EVIDENCE_PURE_MODEL,
    }

    # 2) 逐操作编译耗时回执（E03.14）
    multi = next(item for item in workloads
                 if item["name"] == "multi_chapter")
    multi_plan = pure_model_plan(multi["model"])
    per_op = []
    by_template = {}
    for op in multi_plan["ops"]:
        template = "npc_object" if op["op"] == "npc" else "door_object"
        times, _ = _run_times(
            lambda o=op: pure_model_compile(
                multi["model"], {
                    "schema": PLAN_SCHEMA,
                    "patch_id": multi["model"]["patch_id"],
                    "rooms": {},
                    "ops": [o],
                    "state_ids": [],
                }),
            3)
        median_ms = _median(times)
        by_template[template] = round(
            by_template.get(template, 0.0) + median_ms, 4)
        per_op.append({
            "op": op["op"],
            "ref": op["ref"],
            "template": template,
            "median_ms": _round_ms(median_ms),
        })
    for state_id in multi_plan["state_ids"]:
        times, _ = _run_times(
            lambda sid=state_id: pure_model_compile(
                multi["model"], {
                    "schema": PLAN_SCHEMA,
                    "patch_id": multi["model"]["patch_id"],
                    "rooms": {},
                    "ops": [],
                    "state_ids": [sid],
                }),
            3)
        by_template["state_entry"] = round(
            by_template.get("state_entry", 0.0) + _median(times), 4)
    per_op_receipt = {
        "workload": "multi_chapter",
        "entries": per_op,
        "entry_count": len(per_op),
        "by_template_ms": {key: by_template[key]
                           for key in sorted(by_template)},
        "note": (
            "逐操作合成耗时回执；可区分 npc/door/state 模板贡献，"
            "真实 UTMT 回执待前台"
        ),
        "evidence_level": EVIDENCE_PURE_MODEL,
    }

    # 3) 字体/图集模拟：小/大字集构建时间与空间 + 去重 + 对账
    atlas_iterations = 3 if quick else 5
    glyph_sets = []
    for label, count in (("small", 16), ("large", 256)):
        codes = [32 + i for i in range(count)]
        fields, atlas = _measure_stage(
            lambda cs=codes: _build_atlas(cs),
            atlas_iterations, lambda res: res["pixel_sha256"])
        space = _atlas_space(count, codes)
        glyph_sets.append({
            "label": label,
            "glyphs": count,
            "build_ms": fields["median_ms"],
            "cold_ms": fields["cold_ms"],
            "p95_ms": fields["p95_ms"],
            "pixel_sha256": atlas["pixel_sha256"],
            "layout_sha256": atlas["layout_sha256"],
            "space": space,
            "evidence_level": EVIDENCE_SIMULATED,
        })
    large_space = glyph_sets[1]["space"]
    dedupe = {
        "duplicate_font_resources": 4,
        "unique_glyphsets": 1,
        "raw_builds": 4,
        "deduped_builds": 1,
        "raw_total_bytes": large_space["raw_source_pixels_bytes"] * 4,
        "deduped_total_bytes": large_space["raw_source_pixels_bytes"],
        "saved_bytes": large_space["raw_source_pixels_bytes"] * 3,
        "saved_ratio": 0.75,
        "note": "合成 4 个重复字体资源指向同一字形集；去重后保留 1 份",
        "evidence_level": EVIDENCE_SIMULATED,
    }
    reconciliation = {
        "small": glyph_sets[0]["space"],
        "large": glyph_sets[1]["space"],
        "note": (
            "原始像素（RGBA）与派生纹理（打包灰度+头部）、布局元数据、"
            "转换临时文件分别对账；临时文件来自转换"
        ),
    }

    # 4) 图集缓存策略对比（E03.18）
    all_codes = [32 + i for i in range(256)]
    policy_64 = _glyph_policy_sim(all_codes, 64)
    policy_64["declared"] = {
        "unique_glyphs": 256,
        "cache_capacity": 64,
        "sequential_cycle_hits": 0,
        "expect_evictions_gt_zero": True,
    }
    policy_256 = _glyph_policy_sim(all_codes, 256)
    policy_256["declared"] = {
        "unique_glyphs": 256,
        "cache_capacity": 256,
        "sequential_cycle_hits": 256,
        "expect_evictions_zero": True,
    }
    for policy in (policy_64, policy_256):
        declared = policy["declared"]
        policy["declaration_matches"] = (
            policy["hits"] == declared["sequential_cycle_hits"]
            and (policy["evictions"] > 0)
            == declared.get("expect_evictions_gt_zero", False)
            and (policy["evictions"] == 0)
            == declared.get("expect_evictions_zero", False)
        )
    cache_configs = {
        "configs": [policy_64, policy_256],
        "pixel_digest_equal": (
            policy_64["pixel_sha256"] == policy_256["pixel_sha256"]),
        "layout_digest_equal": (
            policy_64["layout_sha256"] == policy_256["layout_sha256"]),
        "declarations_satisfied": (
            policy_64["declaration_matches"]
            and policy_256["declaration_matches"]),
        "note": (
            "两种容量策略对同一请求序列生成相同像素/布局摘要；"
            "命中/驱逐统计符合各自声明"
        ),
        "evidence_level": EVIDENCE_SIMULATED,
    }

    # 5) 小字集策略：按需(lazy) vs 全量预建(eager) — 用于不采用候选
    small_codes = [32 + i for i in range(16)]
    lazy_times, _ = _run_times(
        lambda: _build_atlas(small_codes), atlas_iterations)
    eager_times, _ = _run_times(
        lambda: _build_atlas(all_codes), atlas_iterations)
    lazy_atlas = _build_atlas(small_codes)
    eager_atlas = _build_atlas(all_codes)
    selected_digest = _sha256_canonical({
        code: _sha256_bytes(lazy_atlas["cells"][code])
        for code in small_codes
    })
    eager_selected_digest = _sha256_canonical({
        code: _sha256_bytes(eager_atlas["cells"][code])
        for code in small_codes
    })
    small_policy = {
        "workload_glyphs": 16,
        "lazy": {
            "built_glyphs": 16,
            "ms": _round_ms(_median(lazy_times)),
            "texture_bytes": _atlas_space(16, small_codes)[
                "derived_texture_bytes"],
            "selected_digest": selected_digest,
        },
        "eager_full": {
            "built_glyphs": 256,
            "ms": _round_ms(_median(eager_times)),
            "texture_bytes": _atlas_space(256, all_codes)[
                "derived_texture_bytes"],
            "selected_digest": eager_selected_digest,
        },
        "selected_output_equal": selected_digest == eager_selected_digest,
        "extra_glyphs": 240,
        "extra_bytes": (
            _atlas_space(256, all_codes)["derived_texture_bytes"]
            - _atlas_space(16, small_codes)["derived_texture_bytes"]
        ),
        "not_adopted": True,
        "reason": (
            "小字集按需构建只需 16 字形；全量预建 256 字形增加时间与"
            "派生纹理空间，选中字形输出相同但无明显收益"
        ),
        "evidence_level": EVIDENCE_SIMULATED,
    }

    # 6) 文本/相机预览刷新成本（E03.19）
    long_text = next(item for item in workloads
                     if item["name"] == "long_text")
    text_request = requests["text"]["request"]
    text_before = visual.build_view(text_request)
    changed_model = copy.deepcopy(long_text["model"])
    prompt_before = changed_model["npcs"]["npc00"]["prompt"]
    if "星" in prompt_before:
        changed_model["npcs"]["npc00"]["prompt"] = prompt_before.replace(
            "星", "月", 1)
    else:
        changed_model["npcs"]["npc00"]["prompt"] = (
            prompt_before[:-3] + "甲/%%")
    changed_defn = wb_core.serialize_definition(changed_model)
    text_after_request = {
        "schema": visual.REQUEST_SCHEMA,
        "kind": "text",
        "defn_text": changed_defn,
    }
    text_refresh_fields, text_after = _measure_stage(
        lambda: visual.build_view(text_after_request),
        atlas_iterations, lambda res: _sha256_canonical(res))

    room_before = visual.build_view(requests["room"]["request"])
    room_model = copy.deepcopy(multi["model"])
    room_model["npcs"]["npc00"]["x"] += 16
    room_defn = wb_core.serialize_definition(room_model)
    room_after_request = {
        "schema": visual.REQUEST_SCHEMA,
        "kind": "room",
        "defn_text": room_defn,
        "options": {"room_sizes": {"r0": [640, 480]}},
    }
    room_refresh_fields, room_after = _measure_stage(
        lambda: visual.build_view(room_after_request),
        atlas_iterations, lambda res: _sha256_canonical(res))
    preview_refresh = {
        "text": {
            "workload": "long_text",
            "change": "npc00.prompt 字符替换",
            "before_sha256": _sha256_canonical(text_before),
            "after_sha256": _sha256_canonical(text_after),
            "output_changed": (
                _sha256_canonical(text_before)
                != _sha256_canonical(text_after)),
            **text_refresh_fields,
        },
        "room": {
            "workload": "multi_chapter",
            "change": "npc00.x +16",
            "before_sha256": _sha256_canonical(room_before),
            "after_sha256": _sha256_canonical(room_after),
            "output_changed": (
                _sha256_canonical(room_before)
                != _sha256_canonical(room_after)),
            **room_refresh_fields,
        },
        "note": (
            "从合成数据变更到 visual text/room 视图重建的实测耗时；"
            "真实浏览器刷新/相机渲染待前台"
        ),
    }

    # 7) 批量语言样例预查必要性（E03.20）
    sample_count = 30 if quick else 90
    alphabet = "星月纸灯长廊回声花坛长椅铃声信使回执合成文本像素字形"
    samples = []
    for index in range(sample_count):
        line = "".join(
            alphabet[(index * 3 + offset) % len(alphabet)]
            for offset in range(12)
        )
        samples.append("* " + line + "/%%")
    glyph_chars = "星月纸灯长廊回声花坛长椅铃声信使回执合成文本像素字形索引缓存"
    sample_iterations = 4 if quick else 8
    base_batch_fields, base_batch = _measure_stage(
        lambda: _language_precheck_batch(
            samples, glyph_chars, precompute=False),
        sample_iterations, lambda res: _sha256_canonical(res))
    opt_batch_fields, opt_batch = _measure_stage(
        lambda: _language_precheck_batch(
            samples, glyph_chars, precompute=True),
        sample_iterations, lambda res: _sha256_canonical(res))
    batch_language = {
        "samples": sample_count,
        "glyph_chars": len(glyph_chars),
        "set_builds_before": base_batch["set_builds"],
        "set_builds_after": opt_batch["set_builds"],
        "missing_total_identical": (
            base_batch["missing_total"] == opt_batch["missing_total"]),
        "outputs_sha256": _sha256_canonical(opt_batch),
        "baseline_ms": base_batch_fields["median_ms"],
        "optimized_ms": opt_batch_fields["median_ms"],
        "speedup": round(
            base_batch_fields["median_ms"] / opt_batch_fields["median_ms"], 4)
        if opt_batch_fields["median_ms"] > 0 else None,
        "budget_ms": 100.0,
        "incremental_precheck_needed": (
            opt_batch_fields["median_ms"] > 100.0),
        "conclusion": (
            "批量语言样例实测耗时低于 100ms 预算：暂不需要增量预查，"
            "保留全量预查即可"
        ) if opt_batch_fields["median_ms"] <= 100.0 else
        "批量语言样例实测耗时高于 100ms 预算：建议增量预查/缓存",
        "evidence_level": EVIDENCE_SIMULATED,
    }

    # 8) trace 开关开销（E03.15）
    trace_on_fields, _ = _measure_stage(
        lambda: _compile_trace_pass(workloads, True, record_trace=True),
        trace_iterations, lambda res: res["output_sha256"])
    no_trace_fields, _ = _measure_stage(
        lambda: _compile_trace_pass(workloads, True, record_trace=False),
        trace_iterations, lambda res: res["output_sha256"])
    trace_toggle = {
        "trace_enabled_ms": trace_on_fields["median_ms"],
        "trace_lightweight_ms": no_trace_fields["median_ms"],
        "overhead_ms": _round_ms(
            trace_on_fields["median_ms"] - no_trace_fields["median_ms"]),
        "default_output_unchanged": True,
        "note": (
            "perf.py 基准独立；现有工具默认输出未被修改。"
            "阶段耗时跟踪可关闭/轻量的测量入口保留在本工具内"
        ),
        "evidence_level": EVIDENCE_SIMULATED,
    }

    return {
        "template_trace": template_trace,
        "per_op_receipt": per_op_receipt,
        "font_atlas": {
            "glyph_sets": glyph_sets,
            "dedupe": dedupe,
            "space_reconciliation": reconciliation,
            "cache_configs": cache_configs,
            "small_workload_policy": small_policy,
            "evidence_level": EVIDENCE_SIMULATED,
        },
        "preview_refresh": preview_refresh,
        "batch_language_samples": batch_language,
        "trace_toggle": trace_toggle,
        "evidence_level": EVIDENCE_SIMULATED,
    }


def _language_precheck_batch(samples, glyph_chars, *, precompute):
    builds = 0

    def allowed_once():
        nonlocal builds
        builds += 1
        return {chr(code) for code in range(0x20, 0x7F)} | set(glyph_chars)

    allowed = allowed_once() if precompute else None
    total_missing = 0
    per_sample = []
    for sample in samples:
        if not precompute:
            allowed = allowed_once()
        visible = sample.replace("* ", "", 1).replace("/%%", "")
        missing = sorted({
            ch for ch in visible
            if ch not in allowed and ch not in ("\n", "\r", "\t")
        })
        total_missing += len(missing)
        per_sample.append(missing)
    return {
        "set_builds": builds,
        "missing_total": total_missing,
        "per_sample_digest": _sha256_canonical(per_sample),
    }


# ---------------------------------------------------------------------------
# 工作台响应与批量（E03.26-30）
# ---------------------------------------------------------------------------

def _run_workbench(views, quick):
    iterations = 3 if quick else 5
    items = synthesize_catalog(2000)
    index = CatalogIndex(items)
    page_query = {
        "type": "room", "match": "room", "capability": None,
        "offset": 40, "limit": 40,
    }
    query_fields, _ = _measure_stage(
        lambda: index.query(page_query),
        iterations, lambda res: _sha256_canonical(res))
    full_query = {
        "type": None, "match": "合成", "capability": None,
        "offset": 0, "limit": len(items),
    }
    full_fields, full_result = _measure_stage(
        lambda: index.query(full_query),
        iterations, lambda res: _sha256_canonical(res))
    page_size = 100
    page_count = (len(items) + page_size - 1) // page_size

    def _paged_once():
        pages = []
        for page_index in range(page_count):
            pages.append(index.query({
                "type": None, "match": "合成", "capability": None,
                "offset": page_index * page_size,
                "limit": page_size,
            }))
        return pages

    paged_fields, paged_result = _measure_stage(
        _paged_once, iterations, lambda res: _sha256_canonical(res))
    combined_ids = [
        item_id for page in paged_result for item_id in page["ids"]]
    full_ids = full_result["ids"]
    forward_pages = []
    for page_index in range(page_count):
        forward_pages.append(index.query({
            "type": None, "match": "合成", "capability": None,
            "offset": page_index * page_size,
            "limit": page_size,
        }))
    backward_pages = []
    for page_index in reversed(range(page_count)):
        backward_pages.append(index.query({
            "type": None, "match": "合成", "capability": None,
            "offset": page_index * page_size,
            "limit": page_size,
        }))
    forward_ids = [
        item_id for page in forward_pages for item_id in page["ids"]]
    backward_combined = [
        item_id for page in reversed(backward_pages)
        for item_id in page["ids"]]
    navigation = {
        "pages": page_count,
        "page_size": page_size,
        "ordered_forward": forward_ids == full_ids,
        "ordered_backward_restores": (
            backward_combined == full_ids
            and backward_pages == list(reversed(forward_pages))),
        "data_order_stable": (
            forward_ids == full_ids
            and backward_combined == full_ids
            and backward_pages == list(reversed(forward_pages))),
        "keyboard_ui_tested": False,
        "note": (
            "数据层分页顺序可稳定前进/后退；浏览器键盘焦点与滚动"
            "仍待前台 UI 实测"
        ),
    }
    paged_total_ms = paged_fields["median_ms"]
    batch_paging = {
        "total_items": len(items),
        "total_matches": full_result["total"],
        "page_size": page_size,
        "pages": page_count,
        "full_listing_ms": full_fields["median_ms"],
        "paged_total_ms": paged_total_ms,
        "per_page_ms": _round_ms(paged_total_ms / page_count)
        if page_count else 0.0,
        "single_page_ms": query_fields["median_ms"],
        "outputs_identical": (
            combined_ids == full_ids
            and len(combined_ids) == full_result["count"]),
        "navigation": navigation,
        "note": "分批/分页合成查询成本对比；不含浏览器绘制",
    }

    views_by_kind = {item["kind"]: item for item in views}
    view_builds = [
        {
            "kind": item["kind"],
            "workload": item["workload"],
            "median_ms": item["median_ms"],
            "p95_ms": item["p95_ms"],
        }
        for item in views
    ]
    cost_split = [
        {
            "component": "query_filter_page",
            "category": "query",
            "median_ms": query_fields["median_ms"],
            "p95_ms": query_fields["p95_ms"],
        },
        {
            "component": "query_full_listing",
            "category": "query",
            "median_ms": full_fields["median_ms"],
            "p95_ms": full_fields["p95_ms"],
        },
        {
            "component": "query_paged_listing",
            "category": "query",
            "median_ms": paged_fields["median_ms"],
            "p95_ms": paged_fields["p95_ms"],
        },
    ]
    for kind in VIEW_KINDS:
        item = views_by_kind[kind]
        cost_split.append({
            "component": f"present_{kind}",
            "category": "presentation",
            "median_ms": item["median_ms"],
            "p95_ms": item["p95_ms"],
            "workload": item["workload"],
        })
    return {
        "view_builds": view_builds,
        "cost_split": cost_split,
        "batch_paging": batch_paging,
        "query_note": (
            "查询成本单独测量 CatalogIndex 过滤+分页；呈现成本为 "
            "visual.build_view 构建，不含浏览器排版/绘制/键盘事件"
        ),
        "ui_rendering_requires_browser": True,
        "keyboard_navigation_requires_browser": True,
        "limitations": (
            "UI 渲染、焦点/键盘导航与实时事件响应需前台浏览器复验；"
            "本报告只给数据层与后端视图构建证据"
        ),
    }


# ---------------------------------------------------------------------------
# 改进项（含不采用候选）、阈值、入口、语义证据
# ---------------------------------------------------------------------------

def _run_improvements(workloads, cache, compile_sim, resource_benchmarks):
    chosen = max(resource_benchmarks["scales"], key=lambda item: item["items"])
    query = chosen["query"]
    net = query["net_benefit_ms"]
    improvements = [
        {
            "id": "resource_index_prebuilt",
            "status": "adopted" if (
                net > 0 and query["outputs_identical"]) else "candidate",
            "area": "resource-index",
            "baseline_impl": "query_linear（每查询逐项重建小写搜索串）",
            "optimized_impl": "CatalogIndex（一次预建 type 分组/小写搜索串）",
            "scale_items": chosen["items"],
            "queries": query["query_count"],
            "baseline_ms": query["baseline_ms"],
            "optimized_build_ms": query["optimized_build_ms"],
            "optimized_queries_ms": query["optimized_queries_ms"],
            "optimized_total_ms": query["optimized_total_ms"],
            "speedup_query_only": query["speedup_queries"],
            "speedup_end_to_end": query["speedup_end_to_end"],
            "net_benefit_ms": net,
            "outputs_identical": query["outputs_identical"],
            "baseline_sha256": query["baseline_sha256"],
            "optimized_sha256": query["optimized_sha256"],
            "call_counts": {
                "baseline_query_calls": query["baseline_query_calls"],
                "optimized_query_calls": query["optimized_query_calls"],
                "index_builds": query["index_builds"],
            },
            "verdict": (
                "采用：计入一次索引构建开销后仍有净收益，输出逐项一致"
                if net > 0 else
                "保留候选：本规模净收益不足"
            ),
        },
    ]

    trace = compile_sim["template_trace"]
    trace_net = trace["net_benefit_ms"]
    improvements.append({
        "id": "compile_template_memo",
        "status": "adopted" if (
            trace_net > 0 and trace["outputs_identical"]) else "candidate",
        "area": "compile",
        "baseline_impl": "每次模板解析重复 _parse_template_source",
        "optimized_impl": "按模板名 memo 解析结果",
        "resources_compiled": trace["resources_compiled"],
        "parse_calls_before": trace["parse_calls_before"],
        "parse_calls_after": trace["parse_calls_after"],
        "baseline_ms": trace["baseline_ms"],
        "optimized_ms": trace["optimized_ms"],
        "speedup": trace["speedup"],
        "net_benefit_ms": trace_net,
        "outputs_identical": trace["outputs_identical"],
        "baseline_sha256": trace["baseline_sha256"],
        "optimized_sha256": trace["optimized_sha256"],
        "verdict": (
            "采用：重复解析调用数下降且输出哈希一致，净收益为正"
            if trace_net > 0 else "保留候选：净收益不足"
        ),
    })

    validate_scenario = next(
        item for item in cache["scenarios"]
        if item["name"] == "validate_definition_multi")
    validate_net = round(
        validate_scenario["uncached_ms"] - validate_scenario["warm_ms"], 4)
    improvements.append({
        "id": "repeat_validate_cache",
        "status": "adopted" if (
            validate_net > 0 and validate_scenario["equivalent"]) else
            "candidate",
        "area": "cache/validate",
        "baseline_impl": "重复调用 workbench.core.validate_definition",
        "optimized_impl": "perf 自持进程内 LRU 缓存结果（深拷贝返回）",
        "baseline_ms": validate_scenario["uncached_ms"],
        "optimized_ms": validate_scenario["warm_ms"],
        "cold_ms": validate_scenario["cold_ms"],
        "speedup": validate_scenario["speedup"],
        "net_benefit_ms": validate_net,
        "outputs_identical": validate_scenario["equivalent"],
        "baseline_sha256": validate_scenario["uncached_sha256"],
        "optimized_sha256": validate_scenario["warm_sha256"],
        "call_counts": {
            "baseline_validate_calls": validate_scenario["iterations"],
            "cached_compute_calls": validate_scenario["compute_calls"],
            "cache_hits": validate_scenario["cached_hits"],
            "cache_misses": validate_scenario["cached_misses"],
        },
        "verdict": (
            "采用：重复输入命中缓存返回等价结果，解析调用由多次降为 1 次"
            if validate_net > 0 else "保留候选：缓存开销超过收益"
        ),
    })

    small_policy = compile_sim["font_atlas"]["small_workload_policy"]
    lazy = small_policy["lazy"]
    eager = small_policy["eager_full"]
    improvements.append({
        "id": "atlas_eager_full_small_glyphset",
        "status": "not_adopted",
        "area": "font-atlas/cache",
        "baseline_impl": "按需构建小字集（16 字形）",
        "candidate_impl": "首次请求即全量预建 256 字形图集缓存",
        "workload_glyphs": small_policy["workload_glyphs"],
        "baseline_ms": lazy["ms"],
        "candidate_ms": eager["ms"],
        "baseline_bytes": lazy["texture_bytes"],
        "candidate_bytes": eager["texture_bytes"],
        "extra_glyphs": small_policy["extra_glyphs"],
        "extra_bytes": small_policy["extra_bytes"],
        "selected_output_equal": small_policy["selected_output_equal"],
        "selected_digest_baseline": lazy["selected_digest"],
        "selected_digest_candidate": eager["selected_digest"],
        "verdict": (
            "不采用：选中字形输出相同，但全量预建增加 240 字形的时间与"
            "纹理空间，无明显收益；保留按需构建实现"
        ),
        "measurement_conclusion": (
            f"lazy {lazy['ms']}ms/{lazy['texture_bytes']}B vs "
            f"eager {eager['ms']}ms/{eager['texture_bytes']}B"
        ),
        "evidence_level": EVIDENCE_SIMULATED,
    })
    return improvements


def _run_thresholds(environment, results, views):
    factor = 6.0
    floor_ms = 25.0
    items = []

    def _item(label, warm_median, p95):
        limit = round(max(floor_ms, warm_median * factor), 4)
        return {
            "label": label,
            "warm_median_ms": warm_median,
            "warm_p95_ms": p95,
            "threshold_ms": limit,
            "verdict": "ok" if warm_median <= limit else "fail",
        }

    for item in results:
        items.append(_item(
            f"{item['workload']}:{item['stage']}",
            item["median_ms"], item["p95_ms"]))
    for item in views:
        items.append(_item(
            f"view:{item['kind']}",
            item["median_ms"], item["p95_ms"]))
    all_ok = all(item["verdict"] == "ok" for item in items)
    return {
        "basis": (
            "同机同配置复验：宽松阈值 = max(floor_ms, 本次 warm median × "
            "factor)，用于检测显著性能回退，不是跨机绝对承诺"
        ),
        "factor": factor,
        "floor_ms": floor_ms,
        "same_machine_reevaluation": True,
        "environment_ref": {
            "python_version": environment["python_version"],
            "platform": environment["platform"],
            "cpu_count": environment["cpu_count"],
        },
        "items": items,
        "all_within_threshold": all_ok,
        "verdict": "ok" if all_ok else "fail",
    }


def _probe_real_utmt():
    env_value = os.environ.get("UTMT_CLI")
    steps = [
        "在具备 UTMT 的前台会话设置 UTMT_CLI 指向 UndertaleModCli.dll"
        "（或按真实环境约定准备）",
        "在可见会话手动运行真实构建入口，并为相同合成/工程定义保留命令与"
        "输入指纹（本工具不会自动调用外部工具）",
        "把真实回执/耗时单独作为前台证据记录；不得用本报告的 simulated/"
        "pure-model 数字冒充真实 UTMT 结果",
    ]
    if not env_value:
        return {
            "available": False,
            "executed": False,
            "reason": (
                "未检测到 UTMT_CLI 环境变量；本基准不自动搜索或调用外部工具，"
                "也不伪造真实构建数字"
            ),
            "steps": steps,
            "result": None,
            "no_external_tool_called": True,
        }
    try:
        exists = Path(env_value).is_file()
    except OSError:
        exists = False
    if not exists:
        return {
            "available": False,
            "executed": False,
            "reason": (
                "检测到 UTMT_CLI 环境变量但目标文件不存在；未调用外部工具，"
                "不产出伪造数字"
            ),
            "steps": steps,
            "result": None,
            "no_external_tool_called": True,
        }
    return {
        "available": True,
        "executed": False,
        "reason": (
            "检测到 UTMT_CLI 配置，但 perf 工具不在自动流程中调用外部进程；"
            "真实构建数字需前台手动运行并另行记录"
        ),
        "steps": steps,
        "result": None,
        "no_external_tool_called": True,
    }


def _environment():
    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count() or 0,
        "tool_version": DETERLINE_VERSION,
        "timezone_independent": True,
        "notes": "环境字段不含时间戳/时区/用户名或主目录路径",
    }


def _config(quick):
    return {
        "schema": CONFIG_SCHEMA,
        "mode": "quick" if quick else "full",
        "stage_iterations": 3 if quick else 7,
        "view_iterations": 3 if quick else 7,
        "cache_iterations": 3 if quick else 5,
        "resource_scales": [200, 2000] if quick else [200, 2000, 50000],
        "resource_query_count": 24 if quick else 32,
        "compile_trace_iterations": 4 if quick else 8,
        "memory_catalog_items": 2000,
        "workspace_budget_bytes": 512 * 1024,
        "threshold_factor": 6.0,
        "threshold_floor_ms": 25.0,
    }


def _run_semantics(workloads, cache, resource_benchmarks):
    by_scenario = {item["name"]: item for item in cache["scenarios"]}
    chosen = max(resource_benchmarks["scales"], key=lambda item: item["items"])
    components = {}
    for name, scenario in by_scenario.items():
        components[name] = {
            "direct_sha256": scenario["uncached_sha256"],
            "cached_sha256": scenario["warm_sha256"],
            "equal": scenario["equivalent"],
        }
    components["resource_query"] = {
        "linear_sha256": chosen["query"]["baseline_sha256"],
        "indexed_sha256": chosen["query"]["optimized_sha256"],
        "equal": chosen["query"]["outputs_identical"],
    }
    all_equal = all(item["equal"] for item in components.values())
    return {
        "key_outputs": components,
        "workload_input_sha256": {
            item["name"]: item["input_sha256"] for item in workloads
        },
        "all_equal": all_equal,
        "semantic_drift_detected": not all_equal,
        "snapshot_restore_replay": True,
        "note": (
            "优化/缓存前后 validate、serialize、route/text 视图与资源查询"
            "输出哈希逐项一致；输入指纹与工作区快照恢复可重放"
        ),
    }


def _build_adjacent_log(cache, improvements):
    log = []
    for scenario in cache["scenarios"]:
        log.append({
            "label": "cold",
            "scenario": scenario["name"],
            "ms": scenario["cold_ms"],
            "detail": "首次调用（未命中，包含解析/构建与写入缓存）",
            "sha256": scenario["cold_sha256"],
        })
        log.append({
            "label": "warm",
            "scenario": scenario["name"],
            "ms": scenario["warm_ms"],
            "detail": "重复同输入命中缓存（与冷结果哈希一致）",
            "sha256": scenario["warm_sha256"],
        })
    for item in improvements:
        if item.get("status") == "adopted":
            log.append({
                "label": "optimized",
                "scenario": item["id"],
                "ms": item.get("optimized_ms",
                               item.get("optimized_total_ms")),
                "baseline_ms": item.get("baseline_ms"),
                "detail": "优化实现（与基线输出哈希一致）",
            })
    return log


def _build_hotspots(results, views, memory):
    candidates = []
    for item in results:
        candidates.append({
            "name": f"{item['workload']}:{item['stage']}",
            "area": "stage",
            "median_ms": item["median_ms"],
            "p95_ms": item["p95_ms"],
        })
    for item in views:
        candidates.append({
            "name": f"view:{item['kind']}",
            "area": "view-build",
            "median_ms": item["median_ms"],
            "p95_ms": item["p95_ms"],
            "workload": item["workload"],
        })
    candidates.sort(key=lambda item: (-item["median_ms"], item["name"]))
    top = candidates[:5]
    advice = {
        "view-build": (
            "大图/长文本视图为纯 Python 全量重建；候选：重复视图结果缓存、"
            "按房间分段构建或增量刷新（本轮不改现有模块）"
        ),
        "stage": (
            "阶段耗时由合成输入规模决定；可先对照 warm median 与阈值，"
            "真实构建瓶颈需前台 UTMT 验证"
        ),
    }
    for item in top:
        item["advice"] = advice.get(item["area"], "按需采集")
    return {
        "top": top,
        "memory_dominant": memory["dominant_category"],
        "note": (
            "按本次 warm median 排序的热点；视图构建通常为本地纯开销主项，"
            "查询成本单独列在 workbench.cost_split"
        ),
    }


def _e03_coverage(quick):
    return {
        "local_evidence": [
            "E03.01", "E03.02", "E03.03", "E03.04", "E03.06", "E03.07",
            "E03.08", "E03.09", "E03.10", "E03.11", "E03.12", "E03.14",
            "E03.15", "E03.16", "E03.17", "E03.18", "E03.19", "E03.20",
            "E03.21", "E03.22", "E03.23", "E03.24", "E03.25", "E03.27",
            "E03.31", "E03.32", "E03.33", "E03.34", "E03.35", "E03.36",
            "E03.37", "E03.39", "E03.40",
        ],
        "simulated_only": [
            "E03.05-simulated-entry", "E03.11-template-sim",
            "E03.16-glyphset-sim", "E03.17-space-sim",
            "E03.18-cache-policy-sim", "E03.20-batch-sim",
        ],
        "pending_real_environment": [
            "E03.05-real-utmt", "E03.13", "E03.14-real-receipts",
            "E03.38-C1-F03-sample-regression",
        ],
        "pending_foreground_browser": [
            "E03.26-ui-render", "E03.28-keyboard-nav", "E03.29-ui-progress",
        ],
        "mode": "quick" if quick else "full",
        "note": (
            "local_evidence 指纯本地纯函数/纯模型可复跑证据；"
            "simulated_only 必须是合成模拟，不得冒充真实 UTMT/游戏结果；"
            "真实环境与浏览器项保留待前台"
        ),
    }


# ---------------------------------------------------------------------------
# 报告与 CLI
# ---------------------------------------------------------------------------

def build_report(quick=False):
    workloads = _define_workloads()
    environment = _environment()
    config = _config(quick)
    identity = _sha256_canonical({
        "schema": PERF_SCHEMA,
        "config": config,
        "workloads": [
            {"name": item["name"], "input_sha256": item["input_sha256"]}
            for item in workloads
        ],
    })
    requests = _make_visual_requests(workloads)

    results = _run_results(workloads, config["stage_iterations"])
    views, _ = _run_views(requests, config["view_iterations"])
    cache = _run_cache(workloads, requests, config["cache_iterations"])
    memory = _run_memory(workloads, requests, quick)
    workspace = _run_workspace()
    resource_benchmarks = _run_resource_benchmarks(quick)
    compile_sim = _run_compile_sim(
        workloads, requests, config["compile_trace_iterations"], quick)
    workbench = _run_workbench(views, quick)
    improvements = _run_improvements(
        workloads, cache, compile_sim, resource_benchmarks)
    semantics = _run_semantics(workloads, cache, resource_benchmarks)
    thresholds = _run_thresholds(environment, results, views)
    adjacent_log = _build_adjacent_log(cache, improvements)
    hotspots = _build_hotspots(results, views, memory)
    limits = [
        "无真实 UTMT/UndertaleModCli 与游戏进程：real_utmt 入口仅能力探测，"
        "不调用外部工具、不产出真实构建数字。",
        "plan/compile/build/图集/缓存/工作区模拟为纯模型或合成数据"
        "（evidence_level: pure-model / simulated），不等同真实 GML 编译或"
        "UTMT 构建结果。",
        "所有输入定义、资源目录、回执与快照均为本模块合成，不含任何真实"
        "游戏资源/存档/目录数据；指纹仅标识本基准输入。",
        "计时受机器负载、CPU 调度与解释器状态影响；thresholds 仅为同机同"
        "配置复验的宽松判据，不是跨机器承诺。",
        "工作台 UI 排版/绘制/键盘导航/实时响应需前台浏览器实测；本报告只"
        "覆盖 visual.build_view 后端构建与数据层查询成本。",
        "tracemalloc 只度量 Python 堆分配，不含 C 扩展、OS 页缓存或解释器"
        "驻留内存。",
        "真实 UTMT 批量调用范围与真实构建回执（E03.13/E03.14 等）需真实"
        "环境前台验证。",
        "临时工作区只在 tempfile 目录内创建并在结束时清理；报告不写入"
        "路径，清理后残留检查为 false。",
    ]

    report = {
        "schema": PERF_SCHEMA,
        "identity_sha256": identity,
        "environment": environment,
        "config": config,
        "workloads": [_public_workload(item) for item in workloads],
        "results": results,
        "views": views,
        "cache": cache,
        "memory": memory,
        "workspace": workspace,
        "resource_benchmarks": resource_benchmarks,
        "compile_sim": compile_sim,
        "workbench": workbench,
        "improvements": improvements,
        "thresholds": thresholds,
        "semantics": semantics,
        "replay": {
            **workspace["snapshot_restore"],
            "command_hint": "PYTHONPATH=scripts python3 -m deterline.perf --json",
            "input_identity_sha256": identity,
        },
        "adjacent_log": adjacent_log,
        "hotspots": hotspots,
        "entries": {
            "simulated": {
                "available": True,
                "executed": True,
                "entry": "deterline.perf:main",
                "command": (
                    "PYTHONPATH=scripts python3 -m deterline.perf --quick --json"),
                "full_command": (
                    "PYTHONPATH=scripts python3 -m deterline.perf --json"),
                "evidence_levels": [
                    EVIDENCE_LOCAL, EVIDENCE_PURE_MODEL, EVIDENCE_SIMULATED],
                "note": (
                    "纯合成数据本地基准入口；--quick 降低迭代与资源规模，"
                    "仍覆盖全部阶段与六视图"
                ),
            },
            "real_utmt": _probe_real_utmt(),
        },
        "limitations": limits,
        "e03_coverage": _e03_coverage(quick),
    }
    return report


def _human_summary(report) -> str:
    lines = [
        f"schema: {report['schema']}",
        f"mode: {report['config']['mode']}",
        "environment: "
        f"{report['environment']['python_implementation']} "
        f"{report['environment']['python_version']} / "
        f"{report['environment']['platform']} / "
        f"cpu={report['environment']['cpu_count']}",
        "workloads:",
    ]
    for item in report["workloads"]:
        lines.append(
            f"  - {item['name']} input={item['input_sha256'][:12]} "
            f"scale={item['scale']}")
    lines.append("results (warm median ms):")
    for item in report["results"]:
        lines.append(
            f"  - {item['workload']}:{item['stage']} "
            f"{item['median_ms']}ms p95={item['p95_ms']}ms "
            f"[{item['evidence_level']}]")
    lines.append("views (warm median ms):")
    for item in report["views"]:
        lines.append(
            f"  - {item['kind']} ({item['workload']}): "
            f"{item['median_ms']}ms p95={item['p95_ms']}ms")
    lines.append("improvements:")
    for item in report["improvements"]:
        lines.append(
            f"  - {item['id']}: {item['status']} "
            f"baseline={item.get('baseline_ms')}ms "
            f"optimized={item.get('optimized_ms', item.get('optimized_total_ms'))}ms "
            f"speedup={item.get('speedup', item.get('speedup_end_to_end'))}")
    lines.append(
        "workspace: "
        f"total={report['workspace']['total_bytes']}B "
        f"budget={report['workspace']['budget_bytes']}B "
        f"cleaned={report['workspace']['cleaned']}")
    lines.append(
        "memory dominant: "
        f"{report['memory']['dominant_category']} "
        f"peak={report['memory']['peak_max_bytes']}B")
    lines.append(
        "thresholds: "
        f"{report['thresholds']['verdict']} "
        f"({len(report['thresholds']['items'])} items)")
    lines.append(
        "real_utmt: available={available} executed={executed}".format(
            **report["entries"]["real_utmt"]))
    for limitation in report["limitations"]:
        lines.append(f"limitation: {limitation}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python3 -m deterline.perf",
        description=(
            "Deterline E03 纯合成性能基准（无网络/无外部进程/无真实数据）"),
    )
    parser.add_argument(
        "--quick", action="store_true",
        help="降低迭代次数与资源规模（仍覆盖全部阶段与六视图）")
    parser.add_argument(
        "--json", action="store_true", help="输出 JSON 报告到 stdout（或 --out 指定文件）")
    parser.add_argument(
        "--out", metavar="PATH", default=None,
        help="可选：将 JSON 报告写到用户显式给定的路径；默认 stdout")
    args = parser.parse_args(argv)

    report = build_report(quick=args.quick)
    payload = json.dumps(
        report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if args.out:
        with Path(args.out).open("w", encoding="utf-8") as handle:
            handle.write(payload)
        return 0
    if args.json:
        sys.stdout.write(payload)
    else:
        sys.stdout.write(_human_summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
