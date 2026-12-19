"""D04 创作流转统一路由（project / localization / assets 三模块）。

纯 JSON 接口：``handle_request(request)`` 校验外层 envelope 后分发到对应
模块的 ``handle_request``。请求 schema 固定为 ``deterline.author-request/v1``；
三个模块共享同一 envelope，但各自模块只接受自己的 ``module`` 与 ``op``。
"""

from . import assets, errors, localization, project

import math

REQUEST_SCHEMA = "deterline.author-request/v1"
MODULES = ("project", "localization", "assets")


def _assert_finite(value, where="request"):
    """递归拒绝非有限浮点（NaN/Infinity，含 1e999 解析结果）。"""
    stack = [(value, where)]
    seen = set()
    while stack:
        current, path = stack.pop()
        if isinstance(current, float) and not math.isfinite(current):
            raise errors.ValidationError(
                f"{path} 含非有限数值（NaN/Infinity），拒绝")
        if isinstance(current, (dict, list, tuple, set, frozenset)):
            oid = id(current)
            if oid in seen:
                continue
            seen.add(oid)
            if isinstance(current, dict):
                for key, item in current.items():
                    if isinstance(key, float) and not math.isfinite(key):
                        raise errors.ValidationError(
                            f"{path} 的键含非有限数值（NaN/Infinity），拒绝")
                    stack.append((item, f"{path}.{key}"))
            else:
                for index, item in enumerate(current):
                    stack.append((item, f"{path}[{index}]"))

_MODULE_HANDLERS = {
    "project": project.handle_request,
    "localization": localization.handle_request,
    "assets": assets.handle_request,
}

OPS_BY_MODULE = {
    "project": tuple(project.OPS),
    "localization": tuple(localization.OPS),
    "assets": tuple(assets.SUPPORTED_OPS),
}

_ALL_OPS = {
    module: frozenset(ops) for module, ops in OPS_BY_MODULE.items()
}
_TOTAL_OPS = sum(len(ops) for ops in OPS_BY_MODULE.values())


def supported_ops(module=None):
    """返回指定模块（或全部模块）支持的 op 列表（确定顺序）。"""
    if module is None:
        return {name: list(ops) for name, ops in OPS_BY_MODULE.items()}
    if module not in OPS_BY_MODULE:
        raise errors.ValidationError(
            f"authoring.module 必须是 {'/'.join(MODULES)} 之一"
            f"（收到 {module!r}）")
    return list(OPS_BY_MODULE[module])


def describe() -> dict:
    """路由自描述（用于 CLI 帮助、/api/meta 与文档）。"""
    return {
        "schema": REQUEST_SCHEMA,
        "modules": list(MODULES),
        "ops": supported_ops(),
        "counts": {
            module: len(ops) for module, ops in OPS_BY_MODULE.items()
        },
        "total_ops": _TOTAL_OPS,
    }


def handle_request(request):
    """校验 envelope 并分发；失败抛 ``errors.ValidationError``。"""
    if not isinstance(request, dict):
        raise errors.ValidationError("authoring 请求必须是 JSON 对象")
    _assert_finite(request, "request")
    schema = request.get("schema")
    if schema != REQUEST_SCHEMA:
        raise errors.ValidationError(
            f"authoring.schema 必须是 {REQUEST_SCHEMA}（收到 {schema!r}）")
    module = request.get("module")
    if not isinstance(module, str) or module not in _MODULE_HANDLERS:
        raise errors.ValidationError(
            f"authoring.module 必须是 {'/'.join(MODULES)} 之一"
            f"（收到 {module!r}）")
    op = request.get("op")
    if not isinstance(op, str) or not op:
        raise errors.ValidationError("authoring.op 必须是非空字符串")
    if op not in _ALL_OPS[module]:
        raise errors.ValidationError(
            f"authoring.op 模块 {module} 不支持 {op!r}；"
            f"允许: {', '.join(OPS_BY_MODULE[module])}")
    try:
        result = _MODULE_HANDLERS[module](request)
    except errors.ValidationError:
        raise
    except RecursionError:
        raise errors.ValidationError(
            f"authoring.{module}.{op}: 请求/数据嵌套层级过深（递归超限），"
            "拒绝（fail-closed）") from None
    except MemoryError:
        raise errors.ValidationError(
            f"authoring.{module}.{op}: 输入过大，已拒绝") from None
    except (ValueError, TypeError, OverflowError) as exc:
        raise errors.ValidationError(
            f"authoring.{module}.{op}: 请求值非法或不可序列化"
            f"（{exc}）") from None
    if not isinstance(result, dict) or not isinstance(
            result.get("schema"), str) or not result.get("schema"):
        raise errors.ValidationError(
            f"authoring.{module}.{op}: 内部结果缺少 schema")
    _assert_finite(result, f"{module}.{op}.result")
    # 三模块输出均含 module/op；路由层只做缺省兜底，不改写既有字段
    result.setdefault("module", module)
    result.setdefault("op", op)
    return result
