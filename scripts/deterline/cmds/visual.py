"""CLI 入口：visual（D03 可视推演，只读纯 JSON）。

用法：
  --action visual --value <request.json | 定义.yaml> [--value2 <定义.yaml>] [--json]

只读取 --value / --value2 指定的文件；不读写游戏/存档路径、不调用 UTMT、
不启动游戏。核心纯函数在 deterline.visual；本模块仅做文件读取与输出。
"""

import json
import sys
from pathlib import Path

from .. import errors, visual

_JSON_REQUEST_KEYS = ("schema", "kind")


def _reject_json_constant(_token):
    """严格 JSON：拒绝 NaN / Infinity / -Infinity 常量。"""
    raise ValueError("JSON 不接受非有限数值常量")


def _read_text_file(path_value, label: str) -> str:
    if not isinstance(path_value, str) or not path_value:
        raise errors.ValidationError(f"缺少 --value（请求 JSON 或 v2 定义 YAML）"
                                     if label == "--value" else
                                     f"缺少 {label} 文件路径")
    path = Path(path_value)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise errors.ValidationError(f"读取 {label} 失败: 文件不存在 {path_value!r}")
    except UnicodeDecodeError as exc:
        raise errors.ValidationError(
            f"读取 {label} 失败: 文件不是 UTF-8 文本（{exc}）")
    except OSError as exc:
        raise errors.ValidationError(
            f"读取 {label} 失败: {exc.strerror or exc}")
    # 去 UTF-8 BOM：否则 JSON 解析与 yaml_min 首行会因 BOM 失败
    return text.lstrip("\ufeff")


def _classify_value_text(text: str):
    """返回 ('request', dict) 或 ('yaml', text)。"""
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            obj = json.loads(
                text, parse_constant=_reject_json_constant)
        except RecursionError:
            raise errors.ValidationError(
                "--value 文件 JSON 嵌套过深或格式非法")
        except ValueError as exc:
            raise errors.ValidationError(
                f"--value 文件看似 JSON 但不是合法 JSON: {exc}")
        if isinstance(obj, dict) and any(k in obj for k in _JSON_REQUEST_KEYS):
            return "request", obj
        raise errors.ValidationError(
            "--value JSON 必须是含 schema/kind 的 visual 请求对象")
    return "yaml", text


def _build_request_from_inputs(value, value2):
    if value is None or (isinstance(value, str) and not value.strip()):
        raise errors.ValidationError("缺少 --value（请求 JSON 或 v2 定义 YAML）")
    main_text = _read_text_file(value, "--value")
    kind, payload = _classify_value_text(main_text)
    if kind == "request":
        request = dict(payload)
        if value2 is not None:
            request_kind = request.get("kind")
            if request_kind == "route" and "defn_text_b" in request:
                raise errors.ValidationError(
                    "route 请求已含 defn_text_b，不能再给 --value2")
            if request_kind == "route" and \
                    isinstance(request.get("defn_text"), str):
                text2 = _read_text_file(value2, "--value2")
                k2, _payload2 = _classify_value_text(text2)
                if k2 == "request":
                    raise errors.ValidationError(
                        "JSON route 请求的 --value2 需为第二份定义 YAML"
                        "（或直接在请求中提供 defn_text_b）")
                request["defn_text_b"] = text2
            else:
                raise errors.ValidationError(
                    "该请求类型不支持 --value2（仅 YAML 定义对，或 route "
                    "请求补 defn_text_b）")
        return request
    # v2 定义 YAML：构造默认 route 请求；确保不是 v1/解析错误（由 build_view 带原因拒绝）
    request = {
        "schema": visual.REQUEST_SCHEMA,
        "kind": "route",
        "defn_text": main_text,
    }
    if value2 is not None:
        text2 = _read_text_file(value2, "--value2")
        k2, _payload2 = _classify_value_text(text2)
        if k2 == "request":
            raise errors.ValidationError(
                "主输入为 YAML 定义时 --value2 需为另一份 YAML 定义")
        request["defn_text_b"] = text2
    return request


def _human_summary(view: dict) -> str:
    kind = view.get("kind")
    data = view.get("data") or {}
    lines = []
    if kind == "route":
        rg = data.get("room_graph") or {}
        tg = data.get("task_graph") or {}
        lines.append(f"--- visual route（{data.get('patch_id')}） ---")
        lines.append(
            f"  房间节点 {len(rg.get('nodes', []))} / 边 "
            f"{len(rg.get('edges', []))}；可达 "
            f"{len(rg.get('reachable_rooms', []))} / 不可达 "
            f"{len(rg.get('unreachable_rooms', []))}；死路 "
            f"{len(rg.get('dead_ends', []))}；起点 {rg.get('start')}；"
            f"目标 {rg.get('goals')}")
        lines.append(
            f"  任务节点 {len(tg.get('states', []))} / 转换边 "
            f"{len(tg.get('transitions', []))}"
            f"{'（synthetic）' if tg.get('synthetic') else ''}；"
            f"起点 {tg.get('start')}；目标 {tg.get('goals')}")
        for d in rg.get("dead_ends", []):
            lines.append(f"  死路: {d.get('ref')}（{d.get('reason')}）")
        gd = data.get("graph_diff")
        if gd:
            c = gd.get("counts", {})
            lines.append(
                "  图差异: 新增节点 "
                f"{c.get('added_nodes', 0)} / 移除 {c.get('removed_nodes', 0)}"
                f" / 改动 {c.get('changed_nodes', 0)}；新增边 "
                f"{c.get('added_edges', 0)} / 移除 "
                f"{c.get('removed_edges', 0)} / 改动 "
                f"{c.get('changed_edges', 0)}")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    elif kind == "room":
        lines.append(f"--- visual room（{data.get('patch_id')}） ---")
        for alias in data.get("room_order", sorted(data.get("rooms", {}))):
            room = (data.get("rooms") or {}).get(alias, {})
            risks = room.get("risks", [])
            kinds = sorted({r.get("kind") for r in risks})
            lines.append(
                f"  {alias}: {room.get('size')} ({room.get('size_source')}) "
                f"[{room.get('scroll_mode')}] npc "
                f"{len(room.get('entities', {}).get('npcs', []))} / door "
                f"{len(room.get('entities', {}).get('doors', []))}；风险 "
                f"{len(risks)} {kinds if kinds else ''}")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    elif kind == "session":
        lines.append(f"--- visual session（{data.get('patch_id')}） ---")
        lines.append(
            f"  步骤 {len(data.get('steps', []))}；最终状态 "
            f"{data.get('final_state')}（{data.get('persistence')}）")
        fb = data.get("first_blocked")
        if fb:
            lines.append(
                f"  首个阻塞: step {fb.get('step')} index {fb.get('index')} "
                f"{fb.get('reason')}（{fb.get('link')}）")
        else:
            lines.append("  首个阻塞: 无")
        comp = data.get("compare")
        if comp:
            div = comp.get("first_divergence")
            if div:
                lines.append(
                    f"  首次分叉: step {div.get('step')} field "
                    f"{div.get('field')} a={div.get('a')!r} b={div.get('b')!r}")
            else:
                lines.append("  首次分叉: 无（两轨迹一致）")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    elif kind == "text":
        lines.append(f"--- visual text（{data.get('patch_id')}） ---")
        ov = data.get("overview", {})
        lines.append(
            f"  npc {ov.get('npc_count', 0)}；溢出 {ov.get('overflow_lines', 0)}"
            f" 行；错误 {ov.get('error_count', 0)} 项；"
            f"选择无效 {ov.get('choice_invalid', [])}")
        lines.append(
            f"  语言 {data.get('language')} / 字体 {data.get('font')} / "
            f"行宽 {data.get('line_width')}")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    elif kind == "diff":
        lines.append(f"--- visual diff（{data.get('expected_present') and '含 expected' or '缺 expected'}） ---")
        for cat in visual._CATEGORIES:
            counts = (data.get("categories") or {}).get(cat, {}).get("counts", {})
            lines.append(
                f"  {cat}: matched {counts.get('matched', 0)} / extra "
                f"{counts.get('extra', 0)} / missing "
                f"{counts.get('missing', 0)} / actual_only "
                f"{counts.get('actual_only', 0)}")
        sb = data.get("side_by_side")
        if sb is not None:
            lines.append(
                f"  并排比较: comparable={sb.get('comparable')} "
                f"（{sb.get('reason') or 'OK'}）")
        for g in data.get("gaps", []):
            lines.append(
                f"  gap[{g.get('category')}]: {g.get('reason')} → "
                f"{g.get('resample')}")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    elif kind == "receipt":
        lines.append("--- visual receipt ---")
        for st in data.get("stages", []):
            lines.append(
                f"  {st.get('stage')}: {st.get('status')} "
                f"schema={st.get('receipt_schema')} "
                f"backup={(st.get('backup') or {}).get('name')} "
                f"next_steps={len(st.get('next_steps', []))}")
        hc = data.get("hash_chain", {})
        cont = hc.get("continuity", [])
        lines.append(
            f"  指纹链: baseline={str(hc.get('baseline'))[:12]}… "
            f"before={str(hc.get('before'))[:12]}… "
            f"after={str(hc.get('after'))[:12]}… "
            f"product={str(hc.get('product'))[:12]}… "
            f"undo_after={str(hc.get('undo_after'))[:12]}…；"
            f"continuity {sum(1 for c in cont if c.get('ok'))}/{len(cont)} 通过；"
            f"备份点 {len(hc.get('backup_points', []))}")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    elif kind == "bundle":
        lines.append(f"--- visual bundle（{data.get('title') or 'bundle'}） ---")
        lines.append(
            f"  子视图 {len(view.get('views', []))}：{data.get('kind_order', [])}；"
            f"占位命令 {len(view.get('commands', []))}；"
            f"definition_sha256={view.get('definition_sha256')}")
        for lim in view.get("limitations", []):
            lines.append(f"  ℹ️  {lim}")
        for w in view.get("warnings", []):
            lines.append(f"  ⚠️  {w}")
    else:
        lines.append(f"--- visual {kind} ---")
        lines.append(json.dumps(view, ensure_ascii=False, indent=2,
                                allow_nan=False))
    return "\n".join(lines)


def _emit_visual_error(exc, json_out):
    if json_out:
        print(json.dumps({
            "schema": visual.VISUAL_SCHEMA,
            "error": str(exc),
        }, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(f"✗ visual 拒绝: {exc}", file=sys.stderr)


def cmd_visual(value=None, value2=None, json_out=False) -> int:
    try:
        request = _build_request_from_inputs(value, value2)
        view = visual.build_view(request)
    except Exception as exc:
        _emit_visual_error(exc, json_out)
        return 1
    try:
        if json_out:
            output = json.dumps(
                view, ensure_ascii=False, indent=2, allow_nan=False)
        else:
            output = _human_summary(view)
    except (TypeError, ValueError, RecursionError) as exc:
        _emit_visual_error(
            errors.ValidationError(
                f"输出包含非有限数值或不可序列化内容: {exc}"),
            json_out)
        return 1
    print(output)
    return 0
