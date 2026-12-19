"""CLI 入口：authoring（D04 创作流转，纯 JSON 请求）。

用法：
  --action authoring --value <request.json> [--json]

只读取 --value 指定的请求 JSON 文件（UTF-8，支持 BOM 剥离；严格 JSON，
拒绝 NaN/Infinity/-Infinity；顶层必须是含 schema/module/op 的对象；不做
YAML 推断）。不读写游戏/存档路径、不调用 UTMT、不启动游戏、不写盘。
核心路由在 deterline.authoring；本模块仅做文件读取与输出。
"""

import json
import sys
from pathlib import Path

from .. import authoring, errors

ERROR_SCHEMA = "deterline.author-error/v1"
_REQUIRED_KEYS = ("schema", "module", "op")

_SCALAR_KEYS = (
    "patch_id", "project_schema", "defn_sha256", "snapshot_sha256",
    "catalog_sha256", "digest", "source_sha256", "valid", "applied",
    "preview_only", "equal", "equivalent", "count",
)
_DETAIL_KEYS = ("errors", "warnings", "diagnostics", "items", "refs",
                "matches")
_COUNT_KEYS = ("files", "entries", "assets", "chapters")


def _reject_json_constant(_token):
    """严格 JSON：拒绝 NaN / Infinity / -Infinity 常量。"""
    raise ValueError("JSON 不接受非有限数值常量")


def _validation_error(message, code):
    exc = errors.ValidationError(message)
    exc.code = code
    return exc


def _read_request_file(path_value) -> str:
    if not isinstance(path_value, str) or not path_value.strip():
        raise _validation_error(
            "缺少 --value（authoring 请求 JSON 文件路径）", "missing_value")
    path = Path(path_value)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise _validation_error(
            f"读取 --value 失败: 文件不存在 {path_value!r}",
            "file_not_found")
    except UnicodeDecodeError as exc:
        raise _validation_error(
            f"读取 --value 失败: 文件不是 UTF-8 文本（{exc}）",
            "invalid_encoding")
    except OSError as exc:
        raise _validation_error(
            f"读取 --value 失败: {exc.strerror or exc}", "io_error")
    # 去 UTF-8 BOM：否则 strict JSON 解析会因前导 BOM 失败
    return text.lstrip("\ufeff")


def _load_request(path_value) -> dict:
    text = _read_request_file(path_value)
    if not text.strip():
        raise _validation_error(
            "--value 文件为空（需 authoring 请求 JSON）", "invalid_json")
    try:
        payload = json.loads(text, parse_constant=_reject_json_constant)
    except RecursionError:
        raise _validation_error(
            "--value 文件 JSON 嵌套过深或格式非法", "invalid_json")
    except ValueError as exc:
        raise _validation_error(
            f"--value 文件不是合法 JSON: {exc}", "invalid_json")
    if not isinstance(payload, dict):
        raise _validation_error(
            "authoring 请求 JSON 顶层必须是对象（含 schema/module/op）",
            "invalid_request")
    missing = [key for key in _REQUIRED_KEYS if key not in payload]
    if missing:
        raise _validation_error(
            "authoring 请求 JSON 缺少必需字段: " + ", ".join(missing),
            "invalid_request")
    return payload


def _short_text(value, limit=120):
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text
    return text[:limit - 1] + "…"


def _fmt_field_value(value, depth=0):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return _short_text(value, 60)
    if isinstance(value, dict):
        if depth >= 2:
            return f"({len(value)} 项)"
        if len(value) <= 8 and all(
                not isinstance(v, (dict, list, tuple, set))
                for v in value.values()):
            parts = [
                f"{key}: {_fmt_field_value(value[key], depth + 1)}"
                for key in sorted(value, key=str)
            ]
            return "{" + ", ".join(parts) + "}"
        return f"({len(value)} 项)"
    if isinstance(value, (list, tuple, set)):
        return f"({len(value)} 项)"
    return _short_text(value, 60)


def _fmt_mapping(mapping, label):
    parts = [
        f"{key}={_fmt_field_value(mapping[key])}"
        for key in sorted(mapping, key=str)[:10]
    ]
    if len(mapping) > 10:
        parts.append(f"…共 {len(mapping)} 项")
    return f"  {label}: " + " / ".join(parts)


def _entry_brief(entry, limit=150):
    if isinstance(entry, dict):
        keys = ("code", "severity", "level", "field", "chapter", "file",
                "line", "path", "ref", "id", "npc", "message", "reason",
                "detail", "before", "after")
        parts = [
            f"{key}={_fmt_field_value(entry[key])}"
            for key in keys if key in entry and entry[key] is not None
        ]
        if not parts:
            parts = [
                f"{key}={_fmt_field_value(entry[key])}"
                for key in sorted(entry, key=str)[:4]
            ]
        return _short_text(" ".join(parts), limit)
    if isinstance(entry, (list, tuple)):
        return _short_text(
            ", ".join(_fmt_field_value(item) for item in entry[:4]), limit)
    return _short_text(entry, limit)


def _human_summary(result: dict) -> str:
    module = result.get("module")
    op = result.get("op")
    schema = result.get("schema")
    ok = result.get("ok")
    lines = [
        f"--- authoring {module}/{op}（schema: {schema}） ---",
        f"  ok: {_fmt_field_value(bool(ok))}；模块: {module} / op: {op} / "
        f"schema: {schema}",
    ]
    if result.get("message") is not None:
        lines.append(f"  message: {_short_text(result['message'])}")
    summary = result.get("summary")
    if isinstance(summary, dict):
        lines.append(_fmt_mapping(summary, "summary"))
    elif summary is not None:
        lines.append(f"  summary: {_fmt_field_value(summary)}")
    counts = result.get("counts")
    if isinstance(counts, dict):
        lines.append(_fmt_mapping(counts, "counts"))
    elif counts is not None:
        lines.append(f"  counts: {_fmt_field_value(counts)}")
    for key in _SCALAR_KEYS:
        if key in result and not isinstance(result[key], (dict, list)):
            lines.append(f"  {key}: {_fmt_field_value(result[key])}")
    for key in _DETAIL_KEYS:
        val = result.get(key)
        if val is None:
            continue
        if isinstance(val, (list, tuple, set, dict)):
            lines.append(f"  {key}: {len(val)} 项")
        elif isinstance(val, int) and not isinstance(val, bool):
            lines.append(f"  {key}: {val}")
        else:
            lines.append(f"  {key}: {_fmt_field_value(val)}")
            continue
        limit = 2 if key == "refs" else 3
        if isinstance(val, list):
            for entry in val[:limit]:
                lines.append(f"    - {_entry_brief(entry)}")
            if len(val) > limit:
                lines.append(
                    f"    …（共 {len(val)} 项，仅显示前 {limit} 条）")
        elif isinstance(val, dict):
            for entry_key in sorted(val, key=str)[:limit]:
                lines.append(
                    f"    - {entry_key}: {_entry_brief(val[entry_key])}")
            if len(val) > limit:
                lines.append(
                    f"    …（共 {len(val)} 项，仅显示前 {limit} 条）")
    for key in _COUNT_KEYS:
        val = result.get(key)
        if val is None:
            continue
        if isinstance(val, (list, tuple, set, dict)):
            lines.append(f"  {key}: {len(val)} 项")
        elif isinstance(val, int) and not isinstance(val, bool):
            lines.append(f"  {key}: {val}")
        else:
            lines.append(f"  {key}: {_fmt_field_value(val)}")
    known = set(_SCALAR_KEYS) | set(_DETAIL_KEYS) | set(_COUNT_KEYS) | {
        "summary", "counts", "message",
    }
    if not any(key in result for key in known):
        lines.append(
            "  顶层键: " + ", ".join(sorted(str(k) for k in result)[:16]))
    lines.append("  （完整结果请用 --json 查看）")
    return "\n".join(lines)


def _error_code(exc, default="validation"):
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    if isinstance(exc, errors.DeterlineError):
        return default
    return "internal_error"


def _emit_authoring_error(exc, json_out, request=None, code=None):
    if json_out:
        body = {
            "ok": False,
            "schema": ERROR_SCHEMA,
            "request_schema": authoring.REQUEST_SCHEMA,
            "error": str(exc),
            "code": code or _error_code(exc, "validation"),
        }
        if isinstance(request, dict):
            module = request.get("module")
            op = request.get("op")
            if isinstance(module, str) and module:
                body["module"] = module
            if isinstance(op, str) and op:
                body["op"] = op
        print(json.dumps(body, ensure_ascii=False, indent=2,
                         allow_nan=False))
    else:
        print(f"✗ authoring 拒绝: {exc}", file=sys.stderr)


def cmd_authoring(value=None, json_out=False) -> int:
    request = None
    try:
        request = _load_request(value)
        result = authoring.handle_request(request)
    except Exception as exc:
        _emit_authoring_error(exc, json_out, request=request)
        return 1
    try:
        if json_out:
            output = json.dumps(
                result, ensure_ascii=False, indent=2, allow_nan=False)
        else:
            output = _human_summary(result)
    except (TypeError, ValueError, RecursionError) as exc:
        _emit_authoring_error(
            _validation_error(
                f"输出包含非有限数值或不可序列化内容: {exc}",
                "invalid_output"),
            json_out, request=request)
        return 1
    print(output)
    return 0
