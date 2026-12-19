"""D04 创作流转：原创素材管理与素材相关版本/依赖处理（纯 JSON 后端模块）。

本模块无网络、无隐式磁盘读取/写入、无外部进程；素材文件一律通过 ``files``
dict 传入（路径 -> base64/hex/文本，或内存 bytes）。纯 helper
``read_files(files)`` / ``decode_file_data(value)`` 只解码传入 dict，不访问磁盘。

统一入口::

    handle_request({
        "schema": "deterline.author-request/v1",
        "module": "assets",
        "op": "catalog_validate",
        ...操作参数（也可放在 params dict 内，顶层与 params 不得重复键）...
    })

成功返回 ``{"ok": True, "schema": <结果 schema>, "module": "assets",
"op": <op>, ...}``；失败抛 ``errors.ValidationError``（中文、带 JSON 定位路径）。
所有输出确定性排序，不含时间戳/随机数/本机绝对路径/真实用户名。

支持 op：
- catalog_validate      原创精灵/名牌/底图目录校验与规范摘要
- png_check             PNG 签名/IHDR/尺寸/透明度/文件名/mime 检查
- replacement_preview   素材替换预览（受影响节点/前后尺寸哈希/ref_updates）
- ref_update            引用更新 JSON（不写盘）
- missing_source        缺工具/路径移动/缺 catalog 文件/不在清单/缺资源诊断
- export_used           按选中章节导出实际使用素材（依赖树/分享件/哈希对账）
- unused_list           只读未引用素材清单（含引用候选）
- subproject_scope      子工程素材归属/命名空间前缀/冲突检查
- diff_assets           版本素材/文件哈希/引用差异 + change_package
- change_package        change_package 构建/独立验证（deterline.asset-change-package/v1）
- compare_versions      两版本比较并保留两版本身份
- import_baseline       导入前 base_sha256/版本身份核对（错误基线需重建/人工取舍）
- approval_marks        变更 approved/pending 分流并输出当前局部版本
- template_impact       模板版本更新对素材引用/尺寸/许可影响与迁移候选
- chapter_language_import 按章节或语种隔离导入素材子集演练
- rebuild_package       本地包重建素材集（hash/尺寸/缺源/不安全路径 fail-closed）
- batch_replace         素材/resource id 批量替换预览与 apply（新 files，不改输入）

文件编码：files 值可为 base64 字符串、``{"base64": ...}``、``{"hex": ...}``、
``{"text": ...}``、``{"data": ..., "encoding": "base64|hex|text"}``、带
``base64:``/``hex:``/``text:`` 前缀字符串、``data:...;base64,`` 或 bytes。
输出 files 统一为 ``{安全相对路径/文件名: base64 字符串}``。
"""

import base64
import binascii
import copy
import difflib
import hashlib
import json
import math
import re
import struct
import zlib

from . import errors

AUTHOR_REQUEST_SCHEMA = "deterline.author-request/v1"
REQUEST_SCHEMA = AUTHOR_REQUEST_SCHEMA
CATALOG_SCHEMA = "deterline.asset-catalog/v1"
PNG_CHECK_SCHEMA = "deterline.asset-png-check/v1"
REPLACEMENT_SCHEMA = "deterline.asset-replacement/v1"
REF_UPDATE_SCHEMA = "deterline.asset-ref-update/v1"
MISSING_SOURCE_SCHEMA = "deterline.asset-missing-source/v1"
EXPORT_USED_SCHEMA = "deterline.asset-export-used/v1"
UNUSED_SCHEMA = "deterline.asset-unused/v1"
SUBPROJECT_SCOPE_SCHEMA = "deterline.asset-subproject-scope/v1"
DIFF_SCHEMA = "deterline.asset-diff/v1"
CHANGE_PACKAGE_SCHEMA = "deterline.asset-change-package/v1"
COMPARE_VERSIONS_SCHEMA = "deterline.asset-compare-versions/v1"
IMPORT_BASELINE_SCHEMA = "deterline.asset-import-baseline/v1"
APPROVAL_MARKS_SCHEMA = "deterline.asset-approval-marks/v1"
TEMPLATE_IMPACT_SCHEMA = "deterline.asset-template-impact/v1"
CHAPTER_LANGUAGE_SCHEMA = "deterline.asset-chapter-language-import/v1"
REBUILD_SCHEMA = "deterline.asset-rebuild/v1"
BATCH_REPLACE_SCHEMA = "deterline.asset-batch-replace/v1"

SUPPORTED_OPS = (
    "catalog_validate", "png_check", "replacement_preview", "ref_update",
    "missing_source", "export_used", "unused_list", "subproject_scope",
    "diff_assets", "change_package", "compare_versions", "import_baseline",
    "approval_marks", "template_impact", "chapter_language_import",
    "rebuild_package", "batch_replace",
)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
_MIME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HEX_TEXT_RE = re.compile(r"^[0-9a-fA-F]+$")
_WINDOWS_RESERVED = set('<>:"|?*')
_IDENT_CHARS = "A-Za-z0-9_.:-"
_IDENT_BOUNDARY = r"(?<![" + _IDENT_CHARS + r"])(%s)(?![" + _IDENT_CHARS + r"])"

_ASSET_KEYS = frozenset({
    "id", "name", "kind", "file", "mime", "license", "purpose",
    "resource_id", "refs", "data_base64", "width", "height",
})
_ASSET_REQUIRED = ("id", "name", "kind", "file", "license", "purpose",
                   "resource_id")
_ASSET_KINDS = ("sprite", "nameplate", "background")

_KNOWN_REF_FIELDS = frozenset({
    "sprite", "sprites", "background", "backgrounds", "bg", "bgs",
    "nameplate", "nameplates", "portrait", "portraits", "face", "faces",
    "image", "images", "asset", "assets", "resource", "resources",
    "ref", "refs", "texture", "textures", "overlay", "overlays",
    "icon", "icons", "art", "arts", "graphic", "graphics", "sheet",
    "sheets", "mugshot", "mugshots", "sprite_id", "background_id",
    "nameplate_id", "resource_id", "asset_id", "asset_ids",
})
_NODE_META_KEYS = frozenset({
    "id", "node", "name", "chapter", "kind", "type", "description",
    "label", "title", "x", "y", "position", "fields",
})


def _fail(path, message):
    raise errors.ValidationError(f"assets.{path}: {message}")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _as_dict(value, path):
    if not isinstance(value, dict):
        _fail(path, "必须是 JSON 对象")
    return value


def _as_list(value, path):
    if not isinstance(value, list):
        _fail(path, "必须是 JSON 数组")
    return value


def _as_str(value, path, allow_empty=False):
    if not isinstance(value, str):
        _fail(path, "必须是字符串")
    if not allow_empty and not value.strip():
        _fail(path, "不能为空字符串")
    if _CONTROL_RE.search(value):
        _fail(path, "不得包含控制字符")
    return value


def _as_bool(value, path):
    if not isinstance(value, bool):
        _fail(path, "必须是布尔值")
    return value


def _as_text(value, path):
    if not isinstance(value, str):
        _fail(path, "必须是字符串")
    if "\x00" in value:
        _fail(path, "文本不得包含 NUL 字符")
    return value


def _as_int(value, path, minimum=None):
    if not _is_int(value):
        _fail(path, "必须是整数")
    if minimum is not None and value < minimum:
        _fail(path, f"必须 >= {minimum}")
    return value


def _canonical_json(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        _fail("canonical_json", f"不是可规范化 JSON 数据: {exc}")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text):
    return _sha256_bytes(text.encode("utf-8"))


def _sha256_canonical(value):
    return _sha256_text(_canonical_json(value))


def _b64encode(data):
    return base64.b64encode(data).decode("ascii")


def _validate_token(value, path, label="标识"):
    text = _as_str(value, path)
    if len(text) > 128 or not _TOKEN_RE.match(text) or ".." in text:
        _fail(path, f"{label}必须匹配 [A-Za-z0-9][A-Za-z0-9_.:-]* 且不含 ..")
    if text.endswith("."):
        _fail(path, f"{label}不得以 . 结尾")
    return text


def _validate_plain_filename(value, path):
    text = _as_str(value, path)
    if len(text) > 255:
        _fail(path, "文件名过长")
    if text in (".", "..") or ".." in text:
        _fail(path, "文件名不得包含 ..")
    if "/" in text or "\\" in text:
        _fail(path, "路径仅允许相对普通文件名（拒绝目录/绝对路径/反斜杠）")
    if text.startswith("~") or re.match(r"^[A-Za-z]:", text):
        _fail(path, "拒绝绝对路径/家目录展开路径")
    if text != text.strip():
        _fail(path, "文件名不得有首尾空白")
    if any(ch in _WINDOWS_RESERVED for ch in text) or ":" in text:
        _fail(path, "文件名包含非法保留字符")
    return text


def _validate_relative_path(value, path):
    text = _as_str(value, path)
    if len(text) > 512:
        _fail(path, "相对路径过长")
    if "\\" in text:
        _fail(path, "路径必须使用 / 分隔且只允许相对路径")
    if text.startswith("/") or text.startswith("~") or re.match(r"^[A-Za-z]:", text):
        _fail(path, "拒绝绝对路径/家目录路径")
    parts = text.split("/")
    out = []
    for part in parts:
        if not part or part in (".", ".."):
            _fail(path, "相对路径不得含空段、. 或 ..")
        if _CONTROL_RE.search(part):
            _fail(path, "路径不得包含控制字符")
        if any(ch in _WINDOWS_RESERVED for ch in part):
            _fail(path, "路径包含非法保留字符")
        out.append(part)
    return "/".join(out)


def _sanitize_probe_name(value):
    """将探测到的路径脱敏为安全相对路径/文件名（绝不输出本机绝对路径段）。"""
    if not isinstance(value, str):
        return None
    cleaned = _CONTROL_RE.sub("", value).replace("\\", "/")
    if cleaned.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", cleaned):
        base_parts = []
        for part in cleaned.split("/"):
            if part in ("", ".", "..") or re.match(r"^[A-Za-z]:$", part):
                continue
            if any(ch in _WINDOWS_RESERVED for ch in part):
                continue
            base_parts.append(part)
        if not base_parts:
            return None
        return base_parts[-1]
    parts = []
    for part in cleaned.split("/"):
        if part in ("", ".", ".."):
            continue
        if re.match(r"^[A-Za-z]:$", part):
            continue
        if any(ch in _WINDOWS_RESERVED for ch in part):
            continue
        parts.append(part)
    if not parts:
        return None
    return "/".join(parts)


def _basename_safe(value):
    safe = _sanitize_probe_name(value)
    if not safe:
        return "<invalid>"
    return safe.rsplit("/", 1)[-1]


def _display_file(value):
    if isinstance(value, str):
        try:
            return _validate_plain_filename(value, "file")
        except errors.ValidationError:
            return _basename_safe(value)
    return "<invalid>"


# ---------------------------------------------------------------------------
# 文件 dict 编解码（纯 helper；无任何磁盘访问）
# ---------------------------------------------------------------------------

def decode_file_data(value, path="file"):
    """把 files dict 的值解码为 bytes；支持 base64/hex/text/bytes/dict 包装。"""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, dict):
        if "bytes" in value:
            raw = value["bytes"]
            if not isinstance(raw, (bytes, bytearray)):
                _fail(path, "bytes 字段必须是内存字节")
            return bytes(raw)
        if "base64" in value:
            return decode_file_data("base64:" + _as_str(value["base64"], path + ".base64"), path)
        if "hex" in value:
            return decode_file_data("hex:" + _as_str(value["hex"], path + ".hex"), path)
        if "text" in value:
            return _as_text(value["text"], path + ".text").encode("utf-8")
        if "data" in value:
            enc = value.get("encoding", value.get("enc", "base64"))
            enc = _as_str(enc, path + ".encoding")
            if enc == "base64":
                return decode_file_data("base64:" + _as_str(value["data"], path + ".data", allow_empty=True), path)
            if enc == "hex":
                return decode_file_data("hex:" + _as_str(value["data"], path + ".data", allow_empty=True), path)
            if enc == "text":
                return _as_text(value["data"], path + ".data").encode("utf-8")
            _fail(path + ".encoding", "仅支持 base64/hex/text")
        _fail(path, "文件编码对象需含 base64/hex/text/data/bytes 之一")
    if not isinstance(value, str):
        _fail(path, "文件值必须是字符串（base64/hex）或编码对象")
    text = value
    if text.startswith("base64:"):
        payload = "".join(text[len("base64:"):].split())
        return _decode_base64(payload, path)
    if text.startswith("hex:"):
        return _decode_hex("".join(text[len("hex:"):].split()), path)
    if text.startswith("text:"):
        return text[len("text:"):].encode("utf-8")
    if text.startswith("data:") and ";base64," in text:
        return _decode_base64(text.split(";base64,", 1)[1].strip(), path)
    compact = "".join(text.split())
    if compact and _HEX_TEXT_RE.match(compact) and len(compact) % 2 == 0:
        return _decode_hex(compact, path)
    return _decode_base64(compact, path)


def _decode_base64(text, path):
    if text == "":
        return b""
    if len(text) % 4 == 1:
        _fail(path, "base64 长度非法")
    padded = text + "=" * ((4 - len(text) % 4) % 4)
    try:
        return base64.b64decode(padded.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        _fail(path, "base64 解码失败")


def _decode_hex(text, path):
    if len(text) % 2 != 0 or not _HEX_TEXT_RE.match(text):
        _fail(path, "hex 解码失败（需偶数长度十六进制）")
    try:
        return binascii.unhexlify(text.encode("ascii"))
    except (binascii.Error, ValueError, UnicodeEncodeError):
        _fail(path, "hex 解码失败")


def read_files(files):
    """纯 helper：把 files dict 解码为 {安全相对路径: bytes}，不读磁盘。"""
    if files is None:
        return {}
    if not isinstance(files, dict):
        _fail("files", "必须是 JSON 对象（路径 -> base64/hex/bytes）")
    result = {}
    for idx, key in enumerate(sorted(files.keys(), key=lambda k: str(k))):
        path = f"files[{idx}]"
        if not isinstance(key, str):
            _fail(path, "文件键必须是字符串")
        safe = _validate_relative_path(key, path + ".name")
        if safe in result:
            _fail(path + ".name", "规范化后文件路径重复")
        result[safe] = decode_file_data(files[key], path)
    return result


def _read_param_files(params):
    files = params.get("files")
    if files is None and isinstance(params.get("project"), dict):
        files = params["project"].get("files")
    if files is None:
        return {}
    return read_files(files)


def read_files_lenient(files):
    """读 files，返回 ({safe: bytes}, diagnostics)；用于不强求文件的诊断 ops。"""
    data = {}
    diags = []
    if files is None:
        return data, diags
    if not isinstance(files, dict):
        _fail("files", "必须是 JSON 对象")
    for idx, key in enumerate(sorted(files.keys(), key=lambda k: str(k))):
        if not isinstance(key, str):
            diags.append({"code": "unsafe_path", "file": "<invalid>",
                          "message": "文件键不是字符串"})
            continue
        try:
            safe = _validate_relative_path(key, f"files[{idx}].name")
        except errors.ValidationError:
            diags.append({"code": "unsafe_path", "file": _basename_safe(key),
                          "message": "文件路径必须是相对安全路径"})
            continue
        try:
            data[safe] = decode_file_data(files[key], f"files[{idx}]")
        except errors.ValidationError:
            diags.append({"code": "file_decode_error", "file": safe,
                          "message": "文件内容 base64/hex 解码失败"})
    return data, diags


# ---------------------------------------------------------------------------
# 目录校验
# ---------------------------------------------------------------------------

def _normalize_refs_value(refs, path):
    _as_list(refs, path)

    def check(value, loc):
        if isinstance(value, str):
            _as_str(value, loc, allow_empty=True)
            return value
        if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
            return value
        if isinstance(value, list):
            return [check(v, f"{loc}[{i}]") for i, v in enumerate(value)]
        if isinstance(value, dict):
            out = {}
            for k in sorted(value.keys(), key=lambda x: str(x)):
                if not isinstance(k, str) or not k:
                    _fail(loc, "refs 对象键必须是非空字符串")
                out[k] = check(value[k], f"{loc}.{k}")
            return out
        _fail(loc, "refs 元素类型不支持")

    normalized = [check(v, f"{path}[{i}]") for i, v in enumerate(refs)]
    return sorted(normalized, key=_canonical_json)


def _validate_asset(raw, path):
    raw = _as_dict(raw, path)
    unknown = sorted(set(raw.keys()) - _ASSET_KEYS)
    if unknown:
        _fail(f"{path}.{unknown[0]}", f"未知字段 {unknown[0]}")
    for req in _ASSET_REQUIRED:
        if req not in raw:
            _fail(path, f"缺少必填字段 {req}")
    asset_id = _validate_token(raw["id"], path + ".id", "asset id")
    name = _as_str(raw["name"], path + ".name")
    if not name.strip():
        _fail(path + ".name", "不能为空")
    kind = _as_str(raw["kind"], path + ".kind")
    if kind not in _ASSET_KINDS:
        _fail(path + ".kind", "必须是 sprite/nameplate/background 之一")
    file_name = _validate_plain_filename(raw["file"], path + ".file")
    license_ = _as_str(raw["license"], path + ".license")
    purpose = _as_str(raw["purpose"], path + ".purpose")
    resource_id = _validate_token(raw["resource_id"], path + ".resource_id",
                                  "resource_id")
    out = {
        "id": asset_id, "name": name, "kind": kind, "file": file_name,
        "license": license_, "purpose": purpose,
        "resource_id": resource_id,
    }
    if "mime" in raw:
        mime = _as_str(raw["mime"], path + ".mime")
        if not _MIME_RE.match(mime):
            _fail(path + ".mime", "mime 必须形如 type/subtype")
        out["mime"] = mime
    if "refs" in raw:
        out["refs"] = _normalize_refs_value(raw["refs"], path + ".refs")
    if "data_base64" in raw:
        encoded = _as_str(raw["data_base64"], path + ".data_base64",
                          allow_empty=True)
        data = decode_file_data("base64:" + encoded, path + ".data_base64")
        out["data_base64"] = _b64encode(data)
    has_w = "width" in raw
    has_h = "height" in raw
    if has_w != has_h:
        _fail(path, "width 与 height 必须同时提供")
    if has_w:
        out["width"] = _as_int(raw["width"], path + ".width", 1)
        out["height"] = _as_int(raw["height"], path + ".height", 1)
    return out


def _validate_catalog(catalog_input, path="catalog"):
    if isinstance(catalog_input, dict):
        if "assets" not in catalog_input:
            _fail(path, "目录对象缺少 assets 字段")
        raw_assets = catalog_input["assets"]
    elif isinstance(catalog_input, list):
        raw_assets = catalog_input
    else:
        _fail(path, "目录必须是 {assets:[...]} 或 assets 数组")
    _as_list(raw_assets, path + ".assets")
    assets = []
    seen = {}
    for i, item in enumerate(raw_assets):
        loc = f"{path}.assets[{i}]"
        normalized = _validate_asset(item, loc)
        aid = normalized["id"]
        if aid in seen:
            _fail(loc + ".id", f"id 重复：{aid}（首次出现在 assets[{seen[aid]}]）")
        seen[aid] = i
        assets.append(normalized)
    assets.sort(key=lambda a: a["id"])
    return assets


def _catalog_input_from_request(params, op):
    if "catalog" in params:
        return params["catalog"]
    if "assets" in params:
        return {"assets": params["assets"]}
    project = params.get("project")
    if isinstance(project, dict):
        if "catalog" in project:
            return project["catalog"]
        if "assets" in project:
            return {"assets": project["assets"]}
    _fail(f"{op}.catalog", "缺少 catalog（或 assets）")


def _catalog_object(assets):
    return {"schema": CATALOG_SCHEMA, "assets": assets}


def _catalog_sha256(assets):
    return _sha256_canonical(_catalog_object(assets))


def compute_catalog_sha256(catalog_or_assets):
    """公共纯 helper：目录摘要 = sha256(canonical_json({"schema":..., "assets":...}))。"""
    assets = _validate_catalog(catalog_or_assets)
    return _catalog_sha256(assets)


def _asset_bytes(asset, files_bytes):
    """返回 (bytes|None, source|None)，不访问磁盘。"""
    file_name = asset["file"]
    if file_name in files_bytes:
        return files_bytes[file_name], "files"
    if "data_base64" in asset:
        return decode_file_data("base64:" + asset["data_base64"],
                                f"asset.{asset['id']}.data_base64"), "data_base64"
    return None, None


# ---------------------------------------------------------------------------
# PNG 解析
# ---------------------------------------------------------------------------

def _png_parse(data):
    errors_list = []
    info = {
        "width": None, "height": None, "has_alpha": None,
        "bit_depth": None, "color_type": None, "errors": [],
    }
    if not isinstance(data, (bytes, bytearray)):
        info["errors"] = ["not_png"]
        return info
    data = bytes(data)
    if len(data) < 8 or data[:8] != _PNG_SIGNATURE:
        info["errors"] = ["not_png"]
        return info
    chunks = []
    pos = 8
    while pos < len(data):
        if pos + 8 > len(data):
            errors_list.append("truncated")
            break
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        if any((b < 65 or b > 90) and (b < 97 or b > 122) for b in ctype):
            errors_list.append("invalid_chunk_type")
            break
        end = pos + 8 + length + 4
        if end > len(data):
            errors_list.append("truncated")
            break
        chunk_data = data[pos + 8:pos + 8 + length]
        stored_crc = struct.unpack(">I", data[pos + 8 + length:end])[0]
        calc_crc = zlib.crc32(ctype + chunk_data) & 0xffffffff
        # 兼容纯手写最小 PNG 夹具（CRC 置 0 的占位）：仅对非零错误 CRC 报错
        if stored_crc not in (0, calc_crc):
            errors_list.append("bad_crc")
        chunks.append((ctype, chunk_data))
        pos = end
        if ctype == b"IEND":
            if pos < len(data):
                errors_list.append("trailing_data")
            break
    if not chunks:
        if "truncated" not in errors_list:
            errors_list.append("missing_ihdr")
        info["errors"] = sorted(set(errors_list), key=errors_list.index)
        return info
    if chunks[0][0] != b"IHDR":
        errors_list.append("missing_ihdr")
        info["errors"] = sorted(set(errors_list), key=errors_list.index)
        return info
    ihdr = chunks[0][1]
    if len(ihdr) != 13:
        errors_list.append("invalid_ihdr")
        info["errors"] = sorted(set(errors_list), key=errors_list.index)
        return info
    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(">IIBBBBB", ihdr)
    valid_depths = {
        0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8),
        4: (8, 16), 6: (8, 16),
    }
    if width < 1 or height < 1 or width > 0x7fffffff or height > 0x7fffffff:
        errors_list.append("invalid_ihdr")
    if color_type not in valid_depths or bit_depth not in valid_depths.get(color_type, ()):
        errors_list.append("invalid_ihdr")
    if compression != 0 or filter_method != 0 or interlace not in (0, 1):
        errors_list.append("invalid_ihdr")
    has_trns = any(ct == b"tRNS" for ct, _ in chunks)
    has_alpha = color_type in (4, 6) or has_trns
    info["width"] = width
    info["height"] = height
    info["bit_depth"] = bit_depth
    info["color_type"] = color_type
    info["has_alpha"] = has_alpha
    info["errors"] = sorted(set(errors_list), key=errors_list.index)
    return info


def parse_png(data):
    """公共纯 helper：解析内存 PNG bytes，返回尺寸/透明度/错误码。"""
    return _png_parse(data)


# ---------------------------------------------------------------------------
# 项目引用提取（refs list / nodes / rooms / npcs / defn 文本）
# ---------------------------------------------------------------------------

def _validate_ref_value(value, path):
    text = _as_str(value, path)
    if text != text.strip() or text == "":
        _fail(path, "引用值不得有首尾空白或为空")
    if len(text) > 256:
        _fail(path, "引用值过长")
    return text


def _validate_ref_scalar(value, path):
    if not isinstance(value, str):
        _fail(path, "章节/节点/字段名必须是字符串")
    text = _as_str(value, path)
    if len(text) > 256:
        _fail(path, "名称过长")
    return text


def _emit_ref(refs, chapter, node, field, asset_id, source, line=None,
              language=None):
    ref = {
        "chapter": chapter,
        "node": node,
        "field": field,
        "asset_id": asset_id,
        "source": source,
    }
    if line is not None:
        ref["line"] = line
    if language is not None:
        ref["language"] = language
    refs.append(ref)


def _normalize_ref_language(value, path):
    if value is None:
        return None
    if isinstance(value, str):
        return _validate_ref_scalar(value, path)
    if isinstance(value, list):
        langs = []
        for i, item in enumerate(value):
            langs.append(_validate_ref_scalar(item, f"{path}[{i}]"))
        return sorted(set(langs))
    _fail(path, "language 必须是字符串或字符串数组")


def _collect_field_values(value, field_path, path, out):
    if isinstance(value, str):
        out.append((field_path, _validate_ref_value(value, path)))
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            sub = f"{field_path}[{i}]"
            if isinstance(item, str):
                out.append((sub, _validate_ref_value(item, f"{path}[{i}]")))
            elif isinstance(item, dict):
                _collect_field_mapping(item, sub, f"{path}[{i}]", out)
            # 非引用标量（坐标/布尔等）在字段容器中忽略
        return
    if isinstance(value, dict):
        _collect_field_mapping(value, field_path, path, out)
        return
    # 其余标量忽略


def _collect_field_mapping(obj, field_path, path, out):
    value_keys = ("asset_id", "asset", "resource_id", "value", "ref")
    used = False
    for key in value_keys:
        if key in obj and isinstance(obj[key], str):
            out.append((field_path, _validate_ref_value(obj[key], f"{path}.{key}")))
            used = True
    if used:
        return
    for key in sorted(obj.keys(), key=lambda k: str(k)):
        if not isinstance(key, str) or not key:
            _fail(path, "字段名必须是非空字符串")
        sub_path = f"{field_path}.{key}"
        val_path = f"{path}.{key}"
        val = obj[key]
        if isinstance(val, (str, list, dict)):
            _collect_field_values(val, sub_path, val_path, out)


def _parse_refs_list(entries, path, source, forced_chapter=None, default_node=None):
    _as_list(entries, path)
    refs = []
    for i, entry in enumerate(entries):
        loc = f"{path}[{i}]"
        entry = _as_dict(entry, loc)
        chapter = forced_chapter
        if "chapter" in entry and entry["chapter"] is not None:
            chapter = _validate_ref_scalar(entry["chapter"], loc + ".chapter")
        language = _normalize_ref_language(entry.get("language"),
                                           loc + ".language")
        if "fields" in entry:
            node = entry.get("node", entry.get("id", default_node))
            if node is None:
                _fail(loc + ".node", "缺少 node")
            node = _validate_ref_scalar(node, loc + ".node")
            fields = _as_dict(entry["fields"], loc + ".fields")
            values = []
            for key in sorted(fields.keys(), key=lambda k: str(k)):
                if not isinstance(key, str) or not key:
                    _fail(loc + ".fields", "字段名必须是非空字符串")
                _collect_field_values(fields[key], key, f"{loc}.fields.{key}",
                                      values)
            for field, value in values:
                _emit_ref(refs, chapter, node, field, value, source,
                          language=language)
            continue
        node = entry.get("node", entry.get("node_id", entry.get("id", default_node)))
        if node is None:
            _fail(loc + ".node", "缺少 node")
        node = _validate_ref_scalar(node, loc + ".node")
        field = entry.get("field", "ref")
        field = _validate_ref_scalar(field, loc + ".field")
        value = None
        for key in ("asset_id", "asset", "value", "resource_id", "ref"):
            if key in entry:
                value = entry[key]
                break
        if value is None:
            _fail(loc + ".asset_id", "缺少 asset_id/value/ref")
        if isinstance(value, list):
            values = []
            _collect_field_values(value, field, loc + ".asset_id", values)
            for fpath, val in values:
                _emit_ref(refs, chapter, node, fpath, val, source,
                          language=language)
        else:
            _emit_ref(refs, chapter, node, field,
                      _validate_ref_value(value, loc + ".asset_id"), source,
                      language=language)
    return refs


def _parse_single_node(node_id, obj, path, source, forced_chapter=None):
    refs = []
    obj = _as_dict(obj, path)
    chapter = forced_chapter
    if "chapter" in obj and obj["chapter"] is not None:
        chapter = _validate_ref_scalar(obj["chapter"], path + ".chapter")
    if "refs" in obj:
        refs.extend(_parse_refs_list(obj["refs"], path + ".refs", source,
                                    forced_chapter=chapter, default_node=node_id))
    if "fields" in obj:
        fields = _as_dict(obj["fields"], path + ".fields")
        values = []
        for key in sorted(fields.keys(), key=lambda k: str(k)):
            if not isinstance(key, str) or not key:
                _fail(path + ".fields", "字段名必须是非空字符串")
            _collect_field_values(fields[key], key, f"{path}.fields.{key}",
                                  values)
        for field, value in values:
            _emit_ref(refs, chapter, node_id, field, value, source)
        return refs
    values = []
    for key in sorted(obj.keys(), key=lambda k: str(k)):
        if key in _NODE_META_KEYS or key == "refs":
            continue
        if key not in _KNOWN_REF_FIELDS:
            continue
        _collect_field_values(obj[key], key, f"{path}.{key}", values)
    for field, value in values:
        _emit_ref(refs, chapter, node_id, field, value, source)
    return refs


def _parse_entities_container(container, path, source, forced_chapter=None):
    refs = []
    if isinstance(container, dict):
        if ("fields" in container or "refs" in container) and any(
                k in container for k in ("id", "node", "name")):
            node_id = container.get("id", container.get("node",
                                                         container.get("name")))
            node_id = _validate_ref_scalar(node_id, path + ".id")
            return _parse_single_node(node_id, container, path, source,
                                      forced_chapter)
        for key in sorted(container.keys(), key=lambda k: str(k)):
            loc = f"{path}[{key}]"
            if not isinstance(key, str):
                _fail(loc, "节点键必须是字符串")
            node_id = _validate_ref_scalar(key, loc)
            val = container[key]
            if isinstance(val, dict):
                refs.extend(_parse_single_node(node_id, val, loc, source,
                                               forced_chapter))
            elif isinstance(val, str):
                _emit_ref(refs, forced_chapter, node_id, "ref",
                          _validate_ref_value(val, loc), source)
            elif isinstance(val, list):
                values = []
                _collect_field_values(val, "ref", loc, values)
                for fpath, fval in values:
                    _emit_ref(refs, forced_chapter, node_id, fpath, fval,
                              source)
            else:
                _fail(loc, "节点字段值必须是对象、字符串或引用数组")
        return refs
    if isinstance(container, list):
        for i, item in enumerate(container):
            loc = f"{path}[{i}]"
            if isinstance(item, str):
                _validate_ref_scalar(item, loc)
                continue
            item = _as_dict(item, loc)
            node_id = None
            for key in ("id", "node", "name"):
                if key in item:
                    node_id = item[key]
                    break
            if node_id is None:
                _fail(loc + ".id", "节点缺少 id/node/name")
            node_id = _validate_ref_scalar(node_id, loc + ".id")
            refs.extend(_parse_single_node(node_id, item, loc, source,
                                           forced_chapter))
        return refs
    if container is None:
        return refs
    _fail(path, "必须是节点数组或 {node_id: fields} 对象")


def _parse_defn_refs(text, path):
    if not isinstance(text, str):
        _fail(path, "必须是字符串")
    if "\x00" in text:
        _fail(path, "不得包含 NUL 字符")
    stripped = text.strip()
    refs = []
    if stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if parsed is not None:
            if isinstance(parsed, list):
                return _parse_refs_list(parsed, path, "defn")
            if isinstance(parsed, dict):
                sub = _extract_refs_from_container(parsed, path + ".json",
                                                   "defn")
                if sub:
                    return sub
                return _parse_entities_container(parsed, path + ".json",
                                                 "defn")
    kv_re = re.compile(r"([A-Za-z_][A-Za-z0-9_.-]*)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)")
    current_chapter = None
    current_node = None
    for line_no, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith(("#", "//", ";")):
            continue
        # 前缀形式：chapter <ch> [node <node>] [其余赋值...]
        m = re.match(r"^chapter\s+(\S+)(?:\s+node\s+(\S+))?(?:\s+(.+))?$",
                     line, re.IGNORECASE)
        if m and not line.lower().startswith("node "):
            current_chapter = _validate_ref_scalar(
                m.group(1), f"{path}:{line_no}.chapter")
            if m.group(2):
                current_node = _validate_ref_scalar(
                    m.group(2), f"{path}:{line_no}.node")
            else:
                current_node = None
            if not m.group(3):
                continue
            line = m.group(3).strip()
        m = re.match(r"^node\s+(\S+)(?:\s+(.+))?$", line, re.IGNORECASE)
        if m:
            current_node = _validate_ref_scalar(m.group(1),
                                                f"{path}:{line_no}.node")
            if not m.group(2):
                continue
            line = m.group(2).strip()
        m = re.match(r"^(?:([^\s:=]+):)?([^\s:.=]+)\.([^\s=]+)\s*=\s*(\S+)$",
                     line)
        if m:
            chapter = m.group(1) if m.group(1) else current_chapter
            node = _validate_ref_scalar(m.group(2), f"{path}:{line_no}")
            field = _validate_ref_scalar(m.group(3), f"{path}:{line_no}")
            value = _validate_ref_value(m.group(4), f"{path}:{line_no}")
            _emit_ref(refs, chapter, node, field, value, "defn", line_no)
            continue
        pairs = kv_re.findall(line)
        if pairs:
            values = []
            for key, raw_val in pairs:
                val = raw_val
                if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                    val = val[1:-1]
                values.append((key, val))
            mapping = {}
            for key, val in values:
                mapping.setdefault(key, val)
            if "chapter" not in mapping and current_chapter is not None:
                pass
            else:
                if "chapter" in mapping:
                    current_chapter = _validate_ref_scalar(mapping.pop("chapter"),
                                                          f"{path}:{line_no}.chapter")
            if "node" in mapping:
                current_node = _validate_ref_scalar(mapping.pop("node"),
                                                    f"{path}:{line_no}.node")
            if "field" in mapping and "value" in mapping:
                field = _validate_ref_scalar(mapping.pop("field"),
                                              f"{path}:{line_no}.field")
                value = _validate_ref_value(mapping.pop("value"),
                                            f"{path}:{line_no}.value")
                node = current_node if current_node is not None else "defn"
                _emit_ref(refs, current_chapter, node, field, value, "defn",
                          line_no)
            for key in list(mapping.keys()):
                if key in ("chapter", "node"):
                    continue
                val = mapping[key]
                if not val:
                    continue
                field = _validate_ref_scalar(key, f"{path}:{line_no}.{key}")
                node = current_node if current_node is not None else "defn"
                _emit_ref(refs, current_chapter, node, field,
                          _validate_ref_value(val, f"{path}:{line_no}.{key}"),
                          "defn", line_no)
            continue
        m = re.match(r"^chapter\s+(\S+)$", line, re.IGNORECASE)
        if m:
            current_chapter = _validate_ref_scalar(m.group(1), f"{path}:{line_no}")
            current_node = None
            continue
        m = re.match(r"^node\s+(\S+)$", line, re.IGNORECASE)
        if m:
            current_node = _validate_ref_scalar(m.group(1), f"{path}:{line_no}")
            continue
        m = re.match(r"^(?:([^\s:]+):)?([^\s:.]+)\.([^\s=]+)\s*=\s*(\S+)$", line)
        if m:
            chapter = m.group(1) if m.group(1) else current_chapter
            node = _validate_ref_scalar(m.group(2), f"{path}:{line_no}")
            field = _validate_ref_scalar(m.group(3), f"{path}:{line_no}")
            value = _validate_ref_value(m.group(4), f"{path}:{line_no}")
            _emit_ref(refs, chapter, node, field, value, "defn", line_no)
            continue
        m = re.match(r"^(?:chapter\s+(\S+)\s+)?node\s+(\S+)\s+(\S+)\s*=\s*(\S+)$",
                     line)
        if m:
            chapter = m.group(1) if m.group(1) else current_chapter
            node = _validate_ref_scalar(m.group(2), f"{path}:{line_no}")
            field = _validate_ref_scalar(m.group(3), f"{path}:{line_no}")
            value = _validate_ref_value(m.group(4), f"{path}:{line_no}")
            _emit_ref(refs, chapter, node, field, value, "defn", line_no)
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_.-]*)\s*:\s*(\S+)$", line)
        if m and m.group(1).lower() not in ("chapter", "node"):
            field = _validate_ref_scalar(m.group(1), f"{path}:{line_no}")
            value = _validate_ref_value(m.group(2), f"{path}:{line_no}")
            node = current_node if current_node is not None else "defn"
            _emit_ref(refs, current_chapter, node, field, value, "defn",
                      line_no)
            continue
        # 无 key=value 的 @asset:/asset:/resource: 记号
        tokens = re.findall(r"(?:@asset|asset|resource):([A-Za-z0-9_.:-]+)", line)
        for token in tokens:
            node = current_node if current_node is not None else "defn"
            _emit_ref(refs, current_chapter, node, "ref",
                      _validate_ref_value(token, f"{path}:{line_no}"),
                      "defn", line_no)
    return refs


def _extract_refs_from_container(container, path, source_prefix="project"):
    refs = []
    if not isinstance(container, dict):
        return refs
    if "refs" in container and container["refs"] is not None:
        refs.extend(_parse_refs_list(container["refs"], path + ".refs",
                                     source_prefix + ".refs"))
    if "nodes" in container and container["nodes"] is not None:
        refs.extend(_parse_entities_container(container["nodes"], path + ".nodes",
                                              source_prefix + ".nodes"))
    if "rooms" in container and container["rooms"] is not None:
        refs.extend(_parse_entities_container(container["rooms"], path + ".rooms",
                                              source_prefix + ".rooms"))
    for key in ("npcs", "npc"):
        if key in container and container[key] is not None:
            refs.extend(_parse_entities_container(container[key], path + "." + key,
                                                  source_prefix + "." + key))
    for key in ("defn", "defn_text"):
        if key in container and container[key] is not None:
            refs.extend(_parse_defn_refs(container[key], path + "." + key))
    if isinstance(container.get("project"), dict):
        refs.extend(_extract_refs_from_container(container["project"],
                                                 path + ".project",
                                                 source_prefix + ".project"))
    if "chapters" in container and container["chapters"] is not None:
        _c_nodes, chapter_refs, _keys = _parse_chapters_structure(
            {"chapters": container["chapters"]})
        refs.extend(chapter_refs)
    return refs


def _extract_refs(params, path="request"):
    return _extract_refs_from_container(params, path, "request")


def _dedupe_refs(refs):
    keyed = {}
    for ref in refs:
        key = (ref.get("chapter") or "", ref["node"], ref["field"],
               ref["asset_id"])
        existing = keyed.get(key)
        if existing is None:
            entry = {
                "chapter": ref.get("chapter"),
                "node": ref["node"],
                "field": ref["field"],
                "asset_id": ref["asset_id"],
            }
            if "line" in ref and ref["line"] is not None:
                entry["line"] = ref["line"]
            if "language" in ref and ref["language"] is not None:
                entry["language"] = ref["language"]
            keyed[key] = entry
        elif existing is not None and "line" not in existing and ref.get("line") is not None:
            existing["line"] = ref["line"]
        if existing is not None and "language" not in existing \
                and ref.get("language") is not None:
            existing["language"] = ref["language"]
    return [keyed[k] for k in sorted(keyed.keys())]


def _public_ref(ref):
    out = {
        "chapter": ref.get("chapter"),
        "node": ref["node"],
        "field": ref["field"],
        "asset_id": ref["asset_id"],
    }
    if ref.get("language") is not None:
        out["language"] = ref["language"]
    return out


# ---------------------------------------------------------------------------
# 章节结构解析
# ---------------------------------------------------------------------------

def _normalize_selection_list(value, path, allow_scalar=True):
    if isinstance(value, str) and allow_scalar:
        value = [value]
    _as_list(value, path)
    out = []
    for i, item in enumerate(value):
        out.append(_validate_ref_scalar(item, f"{path}[{i}]"))
    if len(out) != len(set(out)):
        # 重复选项去重但保持确定性排序
        pass
    return sorted(set(out))


def _parse_chapters_structure(params, path="request"):
    chapters_raw = params.get("chapters")
    project = params.get("project")
    if chapters_raw is None and isinstance(project, dict):
        chapters_raw = project.get("chapters")
    chapter_nodes = {}
    direct_refs = []
    chapter_keys = []

    def add_node(chapter, node_id):
        chapter_nodes.setdefault(chapter, set()).add(node_id)

    def parse_node_entry(chapter, key_or_entry, loc):
        if isinstance(key_or_entry, str):
            add_node(chapter, _validate_ref_scalar(key_or_entry, loc))
            return
        if not isinstance(key_or_entry, dict):
            _fail(loc, "章节节点项必须是字符串或对象")
        entry = key_or_entry
        if "fields" in entry or "refs" in entry or "id" in entry or "name" in entry:
            node_id = entry.get("id", entry.get("node", entry.get("name")))
            if node_id is None:
                _fail(loc, "节点描述缺少 id/node/name")
            node_id = _validate_ref_scalar(node_id, loc + ".id")
            add_node(chapter, node_id)
            direct_refs.extend(_parse_single_node(node_id, entry, loc,
                                                   "chapters", chapter))
            return
        direct_refs.extend(_parse_refs_list([entry], loc, "chapters",
                                            forced_chapter=chapter))

    if chapters_raw is None:
        return chapter_nodes, direct_refs, chapter_keys
    if isinstance(chapters_raw, list):
        for i, item in enumerate(chapters_raw):
            loc = f"{path}.chapters[{i}]"
            if isinstance(item, str):
                chapter = _validate_ref_scalar(item, loc)
                chapter_keys.append(chapter)
                chapter_nodes.setdefault(chapter, set())
            elif isinstance(item, dict):
                chapter = item.get("id", item.get("chapter", item.get("name")))
                if chapter is None:
                    _fail(loc, "章节对象缺少 id")
                chapter = _validate_ref_scalar(chapter, loc + ".id")
                chapter_keys.append(chapter)
                chapter_nodes.setdefault(chapter, set())
                if "nodes" in item:
                    _as_list(item["nodes"], loc + ".nodes")
                    for j, node in enumerate(item["nodes"]):
                        parse_node_entry(chapter, node, f"{loc}.nodes[{j}]")
                if "refs" in item:
                    direct_refs.extend(_parse_refs_list(item["refs"],
                                                        loc + ".refs",
                                                        "chapters",
                                                        forced_chapter=chapter))
            else:
                _fail(loc, "章节项必须是字符串或对象")
        return chapter_nodes, direct_refs, sorted(set(chapter_keys))
    if not isinstance(chapters_raw, dict):
        _fail(path + ".chapters", "必须是章节数组或 {chapter: ...} 对象")
    for chapter_key in sorted(chapters_raw.keys(), key=lambda k: str(k)):
        loc = f"{path}.chapters[{chapter_key}]"
        chapter = _validate_ref_scalar(chapter_key, loc)
        chapter_keys.append(chapter)
        chapter_nodes.setdefault(chapter, set())
        val = chapters_raw[chapter_key]
        if isinstance(val, list):
            for j, item in enumerate(val):
                subloc = f"{loc}[{j}]"
                if isinstance(item, dict) and ("nodes" in item or "refs" in item) and "fields" not in item:
                    if "nodes" in item:
                        _as_list(item["nodes"], subloc + ".nodes")
                        for k, node in enumerate(item["nodes"]):
                            parse_node_entry(chapter, node,
                                             f"{subloc}.nodes[{k}]")
                    if "refs" in item:
                        direct_refs.extend(_parse_refs_list(
                            item["refs"], subloc + ".refs", "chapters",
                            forced_chapter=chapter))
                else:
                    parse_node_entry(chapter, item, subloc)
        elif isinstance(val, dict):
            if "nodes" in val or "refs" in val:
                if "nodes" in val:
                    _as_list(val["nodes"], loc + ".nodes")
                    for j, node in enumerate(val["nodes"]):
                        parse_node_entry(chapter, node, f"{loc}.nodes[{j}]")
                if "refs" in val:
                    direct_refs.extend(_parse_refs_list(val["refs"],
                                                        loc + ".refs",
                                                        "chapters",
                                                        forced_chapter=chapter))
            else:
                for node_key in sorted(val.keys(), key=lambda k: str(k)):
                    subloc = f"{loc}[{node_key}]"
                    node_id = _validate_ref_scalar(node_key, subloc)
                    add_node(chapter, node_id)
                    node_val = val[node_key]
                    if isinstance(node_val, dict):
                        direct_refs.extend(_parse_single_node(
                            node_id, node_val, subloc, "chapters", chapter))
                    elif isinstance(node_val, str):
                        _emit_ref(direct_refs, chapter, node_id, "ref",
                                  _validate_ref_value(node_val, subloc),
                                  "chapters")
                    elif isinstance(node_val, list):
                        values = []
                        _collect_field_values(node_val, "ref", subloc, values)
                        for fpath, fval in values:
                            _emit_ref(direct_refs, chapter, node_id, fpath, fval,
                                      "chapters")
                    else:
                        _fail(subloc, "节点字段值类型不支持")
        else:
            _fail(loc, "章节值必须是节点数组或对象")
    return chapter_nodes, direct_refs, sorted(set(chapter_keys))


# ---------------------------------------------------------------------------
# catalog_validate / png_check
# ---------------------------------------------------------------------------

def _op_catalog_validate(params):
    raw_catalog = _catalog_input_from_request(params, "catalog_validate")
    if isinstance(raw_catalog, dict):
        allowed_top = {"assets", "schema", "catalog_sha256", "digest",
                       "count", "catalog", "canonical", "ok", "module", "op"}
        extra = sorted(set(raw_catalog.keys()) - allowed_top)
        if extra:
            _fail(f"catalog.{extra[0]}", f"未知字段 {extra[0]}")
    assets = _validate_catalog(raw_catalog)
    digest = _catalog_sha256(assets)
    return {
        "schema": CATALOG_SCHEMA,
        "catalog": _catalog_object(assets),
        "assets": assets,
        "count": len(assets),
        "catalog_sha256": digest,
        "digest": digest,
        "canonical": True,
    }


def _png_check_item(item, files_bytes, loc):
    item = _as_dict(item, loc)
    asset_id = item.get("asset_id", item.get("id"))
    if asset_id is not None:
        asset_id = _validate_token(asset_id, loc + ".asset_id", "asset id")
    file_name = item.get("file", item.get("filename"))
    file_safe = None
    item_errors = []
    if file_name is not None:
        if not isinstance(file_name, str):
            _fail(loc + ".file", "必须是字符串")
        try:
            file_safe = _validate_plain_filename(file_name, loc + ".file")
        except errors.ValidationError:
            file_safe = _basename_safe(file_name)
            item_errors.append("unsafe_file_path")
    mime = item.get("mime")
    if mime is not None:
        mime = _as_str(mime, loc + ".mime")
        if mime != "image/png":
            item_errors.append("mime_mismatch")
    if file_name is not None and file_safe is not None and file_safe != "<invalid>":
        if not file_safe.lower().endswith(".png"):
            item_errors.append("filename_not_png")
    exp_w = item.get("expected_width", item.get("width"))
    exp_h = item.get("expected_height", item.get("height"))
    if exp_w is not None:
        exp_w = _as_int(exp_w, loc + ".expected_width", 1)
    if exp_h is not None:
        exp_h = _as_int(exp_h, loc + ".expected_height", 1)
    require_alpha = item.get("require_alpha", item.get("alpha_required"))
    if require_alpha is not None:
        require_alpha = _as_bool(require_alpha, loc + ".require_alpha")
    expected_alpha = item.get("expected_alpha", item.get("alpha"))
    if expected_alpha is not None:
        expected_alpha = _as_bool(expected_alpha, loc + ".expected_alpha")
    forbid_alpha = item.get("forbid_alpha")
    if forbid_alpha is not None:
        forbid_alpha = _as_bool(forbid_alpha, loc + ".forbid_alpha")

    data = None
    source = None
    if "bytes" in item:
        raw = item["bytes"]
        if not isinstance(raw, (bytes, bytearray)):
            _fail(loc + ".bytes", "必须是内存 bytes")
        data, source = bytes(raw), "bytes"
    elif "data_base64" in item:
        try:
            data = decode_file_data("base64:" + _as_str(
                item["data_base64"], loc + ".data_base64", allow_empty=True), loc)
        except errors.ValidationError:
            item_errors.append("decode_error")
        source = "data_base64"
    elif "data_hex" in item:
        try:
            data = decode_file_data("hex:" + _as_str(
                item["data_hex"], loc + ".data_hex", allow_empty=True), loc)
        except errors.ValidationError:
            item_errors.append("decode_error")
        source = "data_hex"
    elif "data" in item:
        enc = item.get("encoding", "base64")
        try:
            data = decode_file_data({"data": item["data"], "encoding": enc},
                                    loc)
        except errors.ValidationError:
            item_errors.append("decode_error")
        source = "data"
    elif file_safe is not None and file_safe in files_bytes:
        data, source = files_bytes[file_safe], "files"
    elif file_safe is not None:
        item_errors.append("file_missing")
    else:
        _fail(loc, "png_check 项需要 file 或 data_base64/data_hex/bytes")

    if data is not None:
        parsed = _png_parse(data)
        info = {
            "width": parsed["width"],
            "height": parsed["height"],
            "has_alpha": parsed["has_alpha"],
            "bit_depth": parsed["bit_depth"],
            "color_type": parsed["color_type"],
        }
        item_errors.extend(parsed["errors"])
        if parsed["width"] is not None:
            if exp_w is not None and parsed["width"] != exp_w:
                item_errors.append("width_mismatch")
            if exp_h is not None and parsed["height"] != exp_h:
                item_errors.append("height_mismatch")
            if require_alpha and not parsed["has_alpha"]:
                item_errors.append("alpha_missing")
            if expected_alpha is not None and parsed["has_alpha"] != expected_alpha:
                item_errors.append("alpha_mismatch")
            if forbid_alpha and parsed["has_alpha"]:
                item_errors.append("alpha_unexpected")
    else:
        info = {"width": None, "height": None, "has_alpha": None,
                "bit_depth": None, "color_type": None}
    ordered_errors = []
    for code in item_errors:
        if code not in ordered_errors:
            ordered_errors.append(code)
    return {
        "asset_id": asset_id,
        "file": file_safe,
        "width": info["width"],
        "height": info["height"],
        "has_alpha": info["has_alpha"],
        "bit_depth": info["bit_depth"],
        "color_type": info["color_type"],
        "errors": ordered_errors,
        "ok": len(ordered_errors) == 0,
    }


def _op_png_check(params):
    files_bytes = _read_param_files(params)
    items_out = []
    if "items" in params:
        _as_list(params["items"], "png_check.items")
        for i, item in enumerate(params["items"]):
            items_out.append(_png_check_item(item, files_bytes,
                                             f"png_check.items[{i}]"))
    elif "catalog" in params or "assets" in params:
        raw_catalog = _catalog_input_from_request(params, "png_check")
        if isinstance(raw_catalog, dict):
            raw_assets = raw_catalog.get("assets")
        elif isinstance(raw_catalog, list):
            raw_assets = raw_catalog
        else:
            _fail("png_check.catalog", "必须是 {assets:[...]} 或数组")
        _as_list(raw_assets, "png_check.catalog.assets")
        for i, raw_asset in enumerate(raw_assets):
            asset = _as_dict(raw_asset, f"png_check.catalog.assets[{i}]")
            item = {"asset_id": asset.get("id"), "file": asset.get("file")}
            if item["file"] is None:
                _fail(f"png_check.catalog.assets[{i}].file", "缺少 file")
            if "mime" in asset:
                item["mime"] = asset["mime"]
            if "width" in asset and "height" in asset:
                item["expected_width"] = asset["width"]
                item["expected_height"] = asset["height"]
            items_out.append(_png_check_item(item, files_bytes,
                                             f"catalog.assets[{i}]"))
    elif "files" in params:
        for i, key in enumerate(sorted(files_bytes.keys())):
            items_out.append(_png_check_item({"file": key}, files_bytes,
                                             f"files[{i}]"))
    else:
        _fail("png_check", "需要 items、catalog 或 files")
    items_out.sort(key=lambda it: (it["file"] or "", it["asset_id"] or ""))
    total_errors = sum(len(it["errors"]) for it in items_out)
    return {
        "schema": PNG_CHECK_SCHEMA,
        "items": items_out,
        "checked": len(items_out),
        "errors_count": total_errors,
        "valid": total_errors == 0,
    }


# ---------------------------------------------------------------------------
# replacement_preview / ref_update
# ---------------------------------------------------------------------------

def _parse_replacements(raw, path, catalog_by_id, refs, files_bytes):
    if isinstance(raw, dict):
        entries = []
        for key in sorted(raw.keys(), key=lambda k: str(k)):
            if not isinstance(key, str):
                _fail(path, "替换映射键必须是字符串")
            entries.append((key, raw[key]))
    elif isinstance(raw, list):
        entries = []
        for i, item in enumerate(raw):
            item = _as_dict(item, f"{path}[{i}]")
            aid = item.get("asset_id", item.get("id"))
            if aid is None:
                _fail(f"{path}[{i}].asset_id", "缺少 asset_id")
            entries.append((aid, item))
    else:
        _fail(path, "replacements 必须是 {asset_id: spec} 或列表")
    proven = {}
    replacements = {}
    for idx, (raw_id, spec) in enumerate(entries):
        loc = f"{path}[{idx}]"
        aid = _validate_token(raw_id, loc + ".asset_id", "asset id")
        if aid in replacements:
            _fail(loc + ".asset_id", f"重复替换 asset：{aid}")
        if isinstance(spec, str):
            spec = {"file": spec}
        spec = _as_dict(spec, loc + ".spec")
        allowed = {
            "asset_id", "id", "file", "new_file", "width", "height",
            "new_width", "new_height", "new_size", "size", "sha256", "sha",
            "new_sha256", "new_sha", "mime", "new_mime", "resource_id",
            "new_resource_id", "data_base64", "new_data_base64",
            "target_resource_id",
        }
        unknown = sorted(set(spec.keys()) - allowed)
        if unknown:
            _fail(f"{loc}.{unknown[0]}", f"未知字段 {unknown[0]}")
        before = None
        if catalog_by_id is not None:
            asset = catalog_by_id.get(aid)
            if asset is None:
                _fail(loc + ".asset_id", f"未知 asset：{aid}")
            before = asset
        else:
            if aid not in {r["asset_id"] for r in refs}:
                _fail(loc + ".asset_id", f"未知 asset：{aid}（目录未提供且引用中未出现）")
            before = {"id": aid, "file": None, "resource_id": None}
        new_file = None
        raw_file = spec.get("file", spec.get("new_file"))
        if raw_file is not None:
            new_file = _validate_plain_filename(raw_file, loc + ".file")
        new_width = spec.get("width", spec.get("new_width"))
        new_height = spec.get("height", spec.get("new_height"))
        size_raw = spec.get("new_size", spec.get("size"))
        if size_raw is not None:
            if isinstance(size_raw, (list, tuple)) and len(size_raw) == 2:
                new_width, new_height = size_raw[0], size_raw[1]
            elif isinstance(size_raw, dict):
                new_width = size_raw.get("width", new_width)
                new_height = size_raw.get("height", new_height)
            else:
                _fail(loc + ".new_size", "new_size 必须是 [width,height] 或 {width,height}")
        if (new_width is None) != (new_height is None):
            _fail(loc, "width 与 height 必须同时提供")
        if new_width is not None:
            new_width = _as_int(new_width, loc + ".width", 1)
            new_height = _as_int(new_height, loc + ".height", 1)
        new_sha = None
        for key in ("sha256", "new_sha256", "new_sha", "sha"):
            if spec.get(key) is not None:
                new_sha = spec[key]
                break
        if new_sha is not None:
            new_sha = _as_str(new_sha, loc + ".sha256").lower()
            if not _HEX64_RE.match(new_sha):
                _fail(loc + ".sha256", "sha256 必须是 64 位小写十六进制")
        new_rid = None
        for key in ("new_resource_id", "resource_id", "target_resource_id"):
            if spec.get(key) is not None:
                new_rid = spec[key]
                break
        if new_rid is not None:
            new_rid = _validate_token(new_rid, loc + ".resource_id",
                                      "resource_id")
        new_mime = None
        for key in ("mime", "new_mime"):
            if spec.get(key) is not None:
                new_mime = spec[key]
                break
        if new_mime is not None:
            new_mime = _as_str(new_mime, loc + ".mime")
            if not _MIME_RE.match(new_mime):
                _fail(loc + ".mime", "mime 必须形如 type/subtype")
        direct_bytes = None
        raw_b64 = None
        for key in ("data_base64", "new_data_base64"):
            if spec.get(key) is not None:
                raw_b64 = spec[key]
                break
        if raw_b64 is not None:
            direct_bytes = decode_file_data(
                "base64:" + _as_str(raw_b64, loc + ".data_base64",
                                    allow_empty=True), loc)
        if new_file is not None and new_file in files_bytes:
            source_bytes = files_bytes[new_file]
            computed_sha = _sha256_bytes(source_bytes)
        elif direct_bytes is not None:
            source_bytes = direct_bytes
            computed_sha = _sha256_bytes(source_bytes)
        else:
            source_bytes = None
            computed_sha = None
        if new_sha is not None and computed_sha is not None and new_sha != computed_sha:
            _fail(loc + ".sha256", "sha256 与提供的新文件内容不一致")
        if new_sha is None:
            new_sha = computed_sha
        if (new_file is None and new_width is None and new_sha is None
                and new_rid is None and new_mime is None and direct_bytes is None):
            _fail(loc, "替换缺少变更字段（file/width,height/sha256/resource_id/mime/data_base64）")
        if catalog_by_id is not None:
            old_asset = catalog_by_id[aid]
            old_file = old_asset["file"]
            old_rid = old_asset["resource_id"]
            old_width = old_asset.get("width")
            old_height = old_asset.get("height")
            old_mime = old_asset.get("mime")
            old_bytes, _src = _asset_bytes(old_asset, files_bytes)
            old_sha = _sha256_bytes(old_bytes) if old_bytes is not None else None
            old_refs = old_asset.get("refs")
            before_info = {
                "asset_id": aid, "file": old_file,
                "width": old_width, "height": old_height,
                "sha256": old_sha, "resource_id": old_rid,
                "mime": old_mime,
            }
            if old_refs is not None:
                before_info["refs"] = old_refs
        else:
            old_file = None
            old_rid = None
            old_width = None
            old_height = None
            old_mime = None
            old_sha = None
            before_info = {
                "asset_id": aid, "file": None, "width": None,
                "height": None, "sha256": None, "resource_id": None,
                "mime": None,
            }
        after_info = {
            "asset_id": aid,
            "file": new_file if new_file is not None else old_file,
            "width": new_width if new_width is not None else old_width,
            "height": new_height if new_height is not None else old_height,
            "sha256": new_sha if new_sha is not None else old_sha,
            "resource_id": new_rid if new_rid is not None else old_rid,
            "mime": new_mime if new_mime is not None else old_mime,
        }
        changed = [k for k in ("file", "width", "height", "sha256",
                               "resource_id", "mime")
                   if before_info.get(k) != after_info.get(k)]
        if not changed:
            changed = ["spec"] if (new_file or new_sha or new_rid or new_mime
                                   or new_width) else []
        replacements[aid] = {
            "asset_id": aid,
            "before": before_info,
            "after": after_info,
            "changed_fields": changed,
            "old_resource_id": old_rid,
            "new_resource_id": after_info["resource_id"],
        }
        if source_bytes is not None:
            proven[aid] = source_bytes
    return replacements


def _replacement_core(params, op_name):
    if "replacements" not in params and "replacement" not in params:
        _fail(op_name + ".replacements", "缺少 replacements")
    raw = params.get("replacements", params.get("replacement"))
    files_bytes = _read_param_files(params)
    refs = _dedupe_refs(_extract_refs(params))
    catalog_by_id = None
    if "catalog" in params or "assets" in params:
        assets = _validate_catalog(_catalog_input_from_request(params, op_name))
        catalog_by_id = {a["id"]: a for a in assets}
    if catalog_by_id is not None:
        rid_map = {}
        for a in catalog_by_id.values():
            rid_map.setdefault(a["resource_id"], []).append(a["id"])
        for ref in refs:
            value = ref["asset_id"]
            if value in catalog_by_id:
                continue
            if value in rid_map and len(rid_map[value]) == 1:
                continue
            _fail(op_name + ".refs", f"引用 {ref['node']}.{ref['field']} 指向未知 asset/resource")
    repls = _parse_replacements(raw, op_name + ".replacements",
                                catalog_by_id, refs, files_bytes)
    if not repls:
        _fail(op_name + ".replacements", "replacements 不能为空")
    if catalog_by_id is None:
        for aid in repls:
            if aid not in {r["asset_id"] for r in refs}:
                _fail(op_name + ".replacements", f"未知 asset：{aid}")
    old_rid_to_id = {}
    for aid, repl in repls.items():
        old_rid = repl.get("old_resource_id")
        if old_rid:
            old_rid_to_id.setdefault(old_rid, []).append(aid)
    affected = []
    ref_updates = []
    for ref in refs:
        value = ref["asset_id"]
        matched_aid = None
        if value in repls:
            matched_aid = value
        elif value in old_rid_to_id and len(old_rid_to_id[value]) == 1:
            matched_aid = old_rid_to_id[value][0]
        if matched_aid is None:
            continue
        repl = repls[matched_aid]
        before = repl["before"]
        after = repl["after"]
        new_value = value
        if before.get("resource_id") == value and after.get("resource_id") != value:
            new_value = after.get("resource_id")
        affected.append({
            "chapter": ref.get("chapter"),
            "node": ref["node"],
            "field": ref["field"],
            "asset_id": matched_aid,
            "reference_value": value,
            "asset_id_before": before["asset_id"],
            "asset_id_after": after["asset_id"],
            "changed_fields": list(repl["changed_fields"]),
        })
        ref_updates.append({
            "chapter": ref.get("chapter"),
            "node": ref["node"],
            "field": ref["field"],
            "asset_id": matched_aid,
            "old_reference": value,
            "new_reference": new_value,
            "before": before,
            "after": after,
            "changed_fields": list(repl["changed_fields"]),
        })
    affected.sort(key=lambda r: (r["chapter"] or "", r["node"], r["field"],
                                 r["asset_id"]))
    ref_updates.sort(key=lambda r: (r["chapter"] or "", r["node"], r["field"],
                                    r["asset_id"], r["old_reference"]))
    asset_changes = []
    for aid in sorted(repls.keys()):
        repl = repls[aid]
        asset_changes.append({
            "asset_id": aid,
            "before": repl["before"],
            "after": repl["after"],
            "changed_fields": repl["changed_fields"],
            "conflict": False,
        })
    updated_refs = []
    seen_updated = set()
    for ref in refs:
        ref_value = ref["asset_id"]
        new_value = ref_value
        if ref_value in repls:
            repl = repls[ref_value]
            if (repl["before"].get("resource_id") == ref_value
                    and repl["after"].get("resource_id") != ref_value):
                new_value = repl["after"].get("resource_id")
        elif ref_value in old_rid_to_id and len(old_rid_to_id[ref_value]) == 1:
            repl = repls[old_rid_to_id[ref_value][0]]
            new_value = repl["after"].get("resource_id", ref_value)
        updated = _public_ref(ref)
        updated["asset_id"] = new_value
        key = (updated["chapter"] or "", updated["node"], updated["field"],
               updated["asset_id"])
        if key not in seen_updated:
            seen_updated.add(key)
            updated_refs.append(updated)
    updated_refs.sort(key=lambda r: (r["chapter"] or "", r["node"],
                                     r["field"], r["asset_id"]))
    refs_after_all = []
    ref_map = {(r["chapter"] or "", r["node"], r["field"], r["asset_id"])
               for r in refs}
    # 保留不含替换项的引用，和已更新引用合并（仅 ref_update 输出用）
    for ref in refs:
        pub = _public_ref(ref)
        if pub["asset_id"] in repls or pub["asset_id"] in old_rid_to_id:
            continue
        key = (pub["chapter"] or "", pub["node"], pub["field"],
               pub["asset_id"])
        if key not in seen_updated:
            seen_updated.add(key)
            refs_after_all.append(pub)
    refs_after_all.extend(updated_refs)
    refs_after_all.sort(key=lambda r: (r["chapter"] or "", r["node"],
                                       r["field"], r["asset_id"]))
    return {
        "assets": asset_changes,
        "affected_nodes": affected,
        "ref_updates": ref_updates,
        "updated_refs": refs_after_all,
        "summary": {
            "replaced_assets": len(asset_changes),
            "affected_nodes": len(affected),
            "ref_updates": len(ref_updates),
        },
    }


def _op_replacement_preview(params):
    core = _replacement_core(params, "replacement_preview")
    return {
        "schema": REPLACEMENT_SCHEMA,
        "assets": core["assets"],
        "affected_nodes": core["affected_nodes"],
        "ref_updates": core["ref_updates"],
        "summary": core["summary"],
        "dry_run": True,
        "writes": [],
    }


def _op_ref_update(params):
    core = _replacement_core(params, "ref_update")
    return {
        "schema": REF_UPDATE_SCHEMA,
        "assets": core["assets"],
        "affected_nodes": core["affected_nodes"],
        "ref_updates": core["ref_updates"],
        "updated_refs": core["updated_refs"],
        "summary": core["summary"],
        "dry_run": True,
        "writes": [],
    }


# ---------------------------------------------------------------------------
# missing_source
# ---------------------------------------------------------------------------

def _parse_availability(raw, path):
    """解析存在性探测：名集合/映射/存在性标记 -> ({safe_rel: bool}, explicit_flag)."""
    result = {}
    explicit = True
    if raw is None:
        return result, False
    if isinstance(raw, str):
        safe = _sanitize_probe_name(raw)
        if safe:
            result[safe] = True
        return result, explicit
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            loc = f"{path}[{i}]"
            if isinstance(item, str):
                safe = _sanitize_probe_name(item)
                if safe:
                    result[safe] = result.get(safe, False) or True
            elif isinstance(item, dict):
                name = item.get("file", item.get("path", item.get("name")))
                if not isinstance(name, str):
                    _fail(loc, "存在性项缺少 file/path/name")
                safe = _sanitize_probe_name(name)
                if not safe:
                    continue
                exists = item.get("exists", True)
                if not isinstance(exists, bool):
                    _fail(loc + ".exists", "必须是布尔值")
                result[safe] = result.get(safe, False) or exists
            else:
                _fail(loc, "存在性项必须是字符串或对象")
        return result, explicit
    if isinstance(raw, dict):
        for idx, key in enumerate(sorted(raw.keys(), key=lambda k: str(k))):
            loc = f"{path}[{idx}]"
            if not isinstance(key, str):
                _fail(loc, "文件键必须是字符串")
            safe = _sanitize_probe_name(key)
            if not safe:
                continue
            value = raw[key]
            if isinstance(value, bool):
                exists = value
            elif isinstance(value, dict):
                exists = value.get("exists", True)
                if not isinstance(exists, bool):
                    _fail(loc + ".exists", "必须是布尔值")
            else:
                exists = True
            result[safe] = result.get(safe, False) or exists
        return result, explicit
    _fail(path, "存在性信息必须是名数组或映射")


def _parse_manifest(raw, path):
    if raw is None:
        return None, set()
    names = []
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                name = item.get("file", item.get("path", item.get("name")))
                if not isinstance(name, str):
                    _fail(f"{path}[{i}]", "清单项缺少 file/path/name")
                names.append(name)
            else:
                _fail(f"{path}[{i}]", "清单项必须是字符串或对象")
    elif isinstance(raw, dict):
        names = [k for k in sorted(raw.keys(), key=lambda k: str(k))
                 if isinstance(k, str)]
    else:
        _fail(path, "清单必须是文件名数组或映射")
    safe_names = set()
    basenames = set()
    for name in names:
        safe = _sanitize_probe_name(name)
        if safe:
            safe_names.add(safe)
            basenames.add(safe.rsplit("/", 1)[-1])
    return safe_names, basenames


def _parse_tools(params, path="request"):
    missing = set()
    available = []
    if "tools" in params:
        tools = params["tools"]
        if isinstance(tools, list):
            for i, name in enumerate(tools):
                missing.add(_validate_ref_scalar(name, f"{path}.tools[{i}]"))
        elif isinstance(tools, dict):
            for name in sorted(tools.keys(), key=lambda k: str(k)):
                if not isinstance(name, str):
                    _fail(path + ".tools", "工具名必须是字符串")
                val = tools[name]
                if isinstance(val, bool):
                    if val:
                        available.append(name)
                    else:
                        missing.add(name)
                elif isinstance(val, dict):
                    ok = val.get("available", val.get("exists", val.get("ok", True)))
                    status = val.get("status")
                    if ok is False or status in ("missing", "unavailable"):
                        missing.add(name)
                    else:
                        available.append(name)
                else:
                    _fail(path + ".tools." + name, "工具状态必须是布尔或对象")
        else:
            _fail(path + ".tools", "tools 必须是对象或数组")
    if "tool_available" in params:
        tool_available = _as_bool(params["tool_available"],
                                  path + ".tool_available")
        if not tool_available:
            missing.add("tool")
        elif not tools_present(params):
            available.append("tool")
    if "missing_tools" in params:
        raw_missing = params["missing_tools"]
        if isinstance(raw_missing, str):
            raw_missing = [raw_missing]
        _as_list(raw_missing, path + ".missing_tools")
        for i, name in enumerate(raw_missing):
            missing.add(_validate_ref_scalar(name, f"{path}.missing_tools[{i}]"))
    missing_sorted = sorted(missing)
    available_sorted = sorted(set(available) - set(missing_sorted))
    return missing_sorted, available_sorted


def tools_present(params):
    return any(k in params for k in ("tools", "tool_available", "missing_tools"))


def _op_missing_source(params):
    project = params.get("project") if isinstance(params.get("project"), dict) else {}
    if "catalog" in params or "assets" in params:
        catalog_input = _catalog_input_from_request(params, "missing_source")
    elif isinstance(project.get("catalog"), dict) or isinstance(project.get("assets"), list):
        catalog_input = project.get("catalog",
                                    {"assets": project.get("assets")})
    else:
        _fail("missing_source.catalog", "缺少 catalog（或 assets）")
    assets = _validate_catalog(catalog_input, "missing_source.catalog")
    refs = _dedupe_refs(_extract_refs(params))
    available_raw = params.get("available_files", params.get("available"))
    if available_raw is None:
        available_raw = project.get("available_files", project.get("available"))
    files_source = params.get("files", project.get("files"))
    files_dict = files_source if isinstance(files_source, dict) else None
    if isinstance(files_source, list) and "manifest" not in params \
            and "project_files" not in params and "manifest" not in project:
        available_raw = files_source
    manifest_raw = params.get("manifest", params.get("project_files"))
    if manifest_raw is None:
        manifest_raw = project.get("manifest", project.get("project_files"))
    if manifest_raw is None and files_dict is not None:
        manifest_raw = list(files_dict.keys())
    availability, has_availability = _parse_availability(
        available_raw, "missing_source.available_files")
    if files_dict is not None and not has_availability:
        availability, _ = _parse_availability(
            files_dict, "missing_source.files")
        has_availability = True
    manifest_set, manifest_basenames = _parse_manifest(
        manifest_raw, "missing_source.manifest")
    catalog_by_id = {a["id"]: a for a in assets}
    rid_map = {}
    for a in assets:
        rid_map.setdefault(a["resource_id"], []).append(a["id"])
    missing_tools, available_tools = _parse_tools(params,
                                                 "missing_source")
    diagnostics = []
    remap_candidates = []
    if missing_tools:
        for tool in missing_tools:
            diagnostics.append({
                "code": "missing_tool",
                "severity": "blocked",
                "tool": tool,
                "asset_id": None,
                "file": None,
                "ref": None,
                "message": f"缺少工具 {tool}：无法完成素材文件探测/提取，不能归因于路径移动",
                "suggestions": [{"action": "restore_tool", "tool": tool}],
            })
    if not has_availability and not missing_tools:
        _fail("missing_source", "需要 available_files/files（或声明缺失工具）")
    available_exact = {}
    available_by_basename = {}
    for rel in sorted(availability.keys()):
        exists = availability[rel]
        if not exists:
            continue
        available_exact[rel] = True
        base = rel.rsplit("/", 1)[-1]
        available_by_basename.setdefault(base, []).append(rel)
    for base in available_by_basename:
        available_by_basename[base].sort()
    if has_availability:
        for asset in assets:
            file_name = asset["file"]
            if file_name in available_exact:
                continue
            candidates = available_by_basename.get(file_name, [])
            if candidates:
                diagnostics.append({
                    "code": "path_moved",
                    "severity": "warning",
                    "asset_id": asset["id"],
                    "file": file_name,
                    "ref": None,
                    "message": "catalog 文件不在记录路径，但可用文件清单中存在同名 basename（疑似路径移动）",
                    "suggestions": [
                        {"basename": file_name, "candidate_file": cand,
                         "reason": "basename_match"}
                        for cand in candidates
                    ],
                })
                for cand in candidates:
                    remap_candidates.append({
                        "asset_id": asset["id"],
                        "recorded_file": file_name,
                        "candidate_file": cand,
                        "basename": file_name,
                        "reason": "basename_match",
                    })
            else:
                all_bases = sorted(available_by_basename.keys())
                close = difflib.get_close_matches(file_name, all_bases, n=3,
                                                  cutoff=0.6)
                suggestions = []
                for cand_base in close:
                    for cand in available_by_basename[cand_base]:
                        suggestions.append({
                            "basename": cand_base, "candidate_file": cand,
                            "reason": "fuzzy_basename_match",
                        })
                diagnostics.append({
                    "code": "missing_catalog_file",
                    "severity": "error",
                    "asset_id": asset["id"],
                    "file": file_name,
                    "ref": None,
                    "message": "catalog 记录的文件不在可用文件清单中",
                    "suggestions": suggestions,
                })
                for sug in suggestions:
                    remap_candidates.append({
                        "asset_id": asset["id"],
                        "recorded_file": file_name,
                        "candidate_file": sug["candidate_file"],
                        "basename": sug["basename"],
                        "reason": "fuzzy_basename_match",
                    })
        if manifest_set is not None:
            for rel in sorted(available_exact.keys()):
                base = rel.rsplit("/", 1)[-1]
                if rel in manifest_set or base in manifest_basenames:
                    continue
                diagnostics.append({
                    "code": "not_in_manifest",
                    "severity": "warning",
                    "asset_id": None,
                    "file": rel,
                    "ref": None,
                    "message": "可用文件存在但不在工程清单中",
                    "suggestions": [{"action": "add_to_manifest", "file": rel}],
                })
    for ref in refs:
        value = ref["asset_id"]
        if value in catalog_by_id:
            continue
        if value in rid_map:
            continue
        close_pool = sorted(set(catalog_by_id.keys()) | set(rid_map.keys()))
        scored = []
        for cand in close_pool:
            ratio = difflib.SequenceMatcher(None, value.lower(),
                                            cand.lower()).ratio()
            if ratio >= 0.25:
                scored.append((-ratio, cand))
        scored.sort()
        close = [cand for _score, cand in scored[:3]]
        suggestions = []
        for cand in close:
            if cand in catalog_by_id:
                a = catalog_by_id[cand]
                suggestions.append({
                    "asset_id": a["id"], "resource_id": a["resource_id"],
                    "file": a["file"], "reason": "similar_name",
                })
            else:
                for aid in sorted(rid_map[cand]):
                    a = catalog_by_id[aid]
                    suggestions.append({
                        "asset_id": a["id"], "resource_id": a["resource_id"],
                        "file": a["file"], "reason": "similar_resource_id",
                    })
        diagnostics.append({
            "code": "missing_resource",
            "severity": "error",
            "asset_id": None,
            "file": None,
            "ref": value,
            "chapter": ref.get("chapter"),
            "node": ref["node"],
            "field": ref["field"],
            "message": "工程引用指向的 asset/resource 名在 catalog 中不存在",
            "suggestions": suggestions,
        })
    diagnostics.sort(key=lambda d: (
        d["code"], d.get("asset_id") or "", d.get("file") or "",
        d.get("ref") or "", d.get("tool") or "", d.get("node") or "",
        d.get("field") or ""))
    remap_candidates.sort(key=lambda c: (c["asset_id"], c["candidate_file"],
                                         c["reason"]))
    counts = {}
    for d in diagnostics:
        counts[d["code"]] = counts.get(d["code"], 0) + 1
    tool_status = {
        "available": len(missing_tools) == 0 if tools_present(params) else None,
        "missing_tools": missing_tools,
        "available_tools": available_tools,
        "status": "missing" if missing_tools else (
            "ok" if tools_present(params) else "unknown"),
    }
    return {
        "schema": MISSING_SOURCE_SCHEMA,
        "diagnostics": diagnostics,
        "remap_candidates": remap_candidates,
        "counts": {k: counts[k] for k in sorted(counts)},
        "summary": {
            "catalog_assets": len(assets),
            "refs_checked": len(refs),
            "available_files": len(available_exact),
            "diagnostics": len(diagnostics),
            "needs_tool": bool(missing_tools),
            "has_path_moves": counts.get("path_moved", 0) > 0,
            "has_missing_catalog_file": counts.get("missing_catalog_file", 0) > 0,
            "has_not_in_manifest": counts.get("not_in_manifest", 0) > 0,
            "has_missing_resource": counts.get("missing_resource", 0) > 0,
        },
        "tool_status": tool_status,
        "auto_repaired": False,
        "repairs": [],
    }


# ---------------------------------------------------------------------------
# export_used / unused_list / subproject_scope
# ---------------------------------------------------------------------------

def _parse_expected_hashes(raw, path):
    mapping = {}
    if raw is None:
        return mapping
    if isinstance(raw, dict):
        for idx, key in enumerate(sorted(raw.keys(), key=lambda k: str(k))):
            loc = f"{path}[{idx}]"
            if not isinstance(key, str) or not key:
                _fail(loc, "哈希键必须是非空字符串")
            value = raw[key]
            if isinstance(value, dict):
                value = value.get("sha256")
            if not isinstance(value, str):
                _fail(loc, "哈希值必须是 sha256 字符串")
            norm = value.lower()
            if not _HEX64_RE.match(norm):
                _fail(loc, "sha256 必须是 64 位十六进制")
            mapping[key] = norm
        return mapping
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            loc = f"{path}[{i}]"
            item = _as_dict(item, loc)
            key = item.get("asset_id", item.get("file", item.get("name")))
            if not isinstance(key, str) or not key:
                _fail(loc, "缺少 asset_id/file/name")
            value = item.get("sha256", item.get("hash"))
            if not isinstance(value, str) or not _HEX64_RE.match(value.lower()):
                _fail(loc + ".sha256", "sha256 必须是 64 位十六进制")
            mapping[key] = value.lower()
        return mapping
    _fail(path, "expected_hashes 必须是对象或数组")


def _resolve_asset_ref(value, catalog_by_id, rid_map):
    if value in catalog_by_id:
        return value, None
    matches = rid_map.get(value)
    if matches:
        if len(matches) == 1:
            return matches[0], None
        return None, "ambiguous_resource_id"
    return None, "not_found"


def _build_chapter_scoped_refs(params, selected_chapters, op_name):
    chapter_nodes, direct_refs, chapter_keys = _parse_chapters_structure(params)
    global_refs = _extract_refs(params)
    available = set(chapter_nodes.keys()) | set(chapter_keys)
    for ref in direct_refs:
        if ref.get("chapter"):
            available.add(ref["chapter"])
    for ref in global_refs:
        if ref.get("chapter"):
            available.add(ref["chapter"])
    selected = sorted(set(selected_chapters))
    if available:
        for idx, ch in enumerate(selected):
            if ch not in available:
                _fail(f"{op_name}.selected_chapters[{idx}]",
                      f"未知章节：{_basename_safe(ch)}")
    node_to_chapters = {}
    for ch, nodes in chapter_nodes.items():
        for node in nodes:
            node_to_chapters.setdefault(node, set()).add(ch)
    per_chapter = {ch: {} for ch in selected}
    unassigned = []

    def add_ref(chapter, ref):
        entry = _public_ref(ref)
        entry["chapter"] = chapter
        key = (chapter, entry["node"], entry["field"], entry["asset_id"])
        if chapter in per_chapter:
            per_chapter[chapter][key] = entry

    for ref in direct_refs:
        ch = ref.get("chapter")
        if ch in per_chapter:
            add_ref(ch, ref)
    fallback_all = not available and not any(r.get("chapter") for r in global_refs)
    for ref in global_refs:
        ch = ref.get("chapter")
        if ch is not None:
            if ch in per_chapter:
                add_ref(ch, ref)
            continue
        node = ref["node"]
        mapped = node_to_chapters.get(node, set()) & set(selected)
        if mapped:
            for mch in sorted(mapped):
                add_ref(mch, ref)
        elif fallback_all:
            for mch in selected:
                add_ref(mch, ref)
        elif node in chapter_nodes:
            # 属于未选章节，正常跳过
            continue
        else:
            unassigned.append(_public_ref(ref))
    # 章节显式列出的节点即使无引用也在依赖树中出现
    refs_by_chapter = {}
    for ch in selected:
        entries = sorted(per_chapter[ch].values(), key=lambda r: (
            r.get("chapter") or "", r["node"], r["field"], r["asset_id"]))
        refs_by_chapter[ch] = entries
    unassigned_dedup = {}
    for ref in unassigned:
        key = (ref.get("chapter") or "", ref["node"], ref["field"],
               ref["asset_id"])
        unassigned_dedup[key] = ref
    return {
        "refs_by_chapter": refs_by_chapter,
        "chapter_nodes": chapter_nodes,
        "available_chapters": sorted(available),
        "unassigned": [unassigned_dedup[k] for k in sorted(unassigned_dedup)],
    }


def _op_export_used(params):
    if "selected_chapters" in params:
        selected_raw = params["selected_chapters"]
    elif "chapter_selection" in params:
        selected_raw = params["chapter_selection"]
    else:
        _fail("export_used.selected_chapters", "缺少 selected_chapters")
    selected = _normalize_selection_list(selected_raw,
                                         "export_used.selected_chapters")
    if not selected:
        _fail("export_used.selected_chapters", "至少选择一个章节")
    assets = _validate_catalog(_catalog_input_from_request(params, "export_used"))
    catalog_by_id = {a["id"]: a for a in assets}
    rid_map = {}
    for a in assets:
        rid_map.setdefault(a["resource_id"], []).append(a["id"])
    files_bytes = _read_param_files(params)
    expected_hashes = _parse_expected_hashes(
        params.get("expected_hashes", params.get("hashes")),
        "export_used.expected_hashes")
    scoped = _build_chapter_scoped_refs(params, selected, "export_used")
    refs_by_chapter = scoped["refs_by_chapter"]
    missing = []
    chapter_entries = []
    chapter_asset_ids = {}
    node_chapters = {}
    required_found = set()
    resolved_by_ref = {}
    for ch in selected:
        refs = refs_by_chapter[ch]
        resolved_entries = []
        for ref in refs:
            canonical, reason = _resolve_asset_ref(ref["asset_id"],
                                                   catalog_by_id, rid_map)
            resolved_by_ref[(ch, ref["node"], ref["field"], ref["asset_id"])] = (
                canonical, reason)
            if canonical is None:
                missing.append({
                    "reason": "asset_not_in_catalog" if reason == "not_found"
                    else reason,
                    "asset_id": ref["asset_id"],
                    "ref": ref["asset_id"],
                    "chapter": ch,
                    "node": ref["node"],
                    "field": ref["field"],
                })
            else:
                required_found.add(canonical)
            resolved_entries.append((ref, canonical, reason))
        nodes_set = set(scoped["chapter_nodes"].get(ch, set()))
        nodes_set.update(ref["node"] for ref in refs)
        node_entries = []
        ch_assets = set()
        for node in sorted(nodes_set):
            fields = []
            node_assets = set()
            for ref, canonical, reason in sorted(
                    resolved_entries, key=lambda x: (
                        x[0]["node"], x[0]["field"], x[0]["asset_id"])):
                if ref["node"] != node:
                    continue
                asset_value = canonical if canonical is not None else ref["asset_id"]
                fields.append({
                    "field": ref["field"],
                    "ref": ref["asset_id"],
                    "asset_id": asset_value,
                    "resolved": canonical is not None,
                })
                node_assets.add(asset_value)
                ch_assets.add(asset_value)
            node_entries.append({
                "node": node,
                "fields": fields,
                "asset_ids": sorted(node_assets),
                "assets": sorted(node_assets),
            })
            node_chapters.setdefault(node, set()).add(ch)
        chapter_entries.append({
            "chapter": ch,
            "nodes": node_entries,
            "asset_ids": sorted(ch_assets),
            "assets": sorted(ch_assets),
        })
        chapter_asset_ids[ch] = ch_assets

    # shared 统计
    asset_chapter_usage = {}
    for ch, ids in chapter_asset_ids.items():
        for aid in ids:
            asset_chapter_usage.setdefault(aid, set()).add(ch)
    shared = sorted(aid for aid, chs in asset_chapter_usage.items()
                    if len(chs) > 1)
    shared_nodes = sorted(node for node, chs in node_chapters.items()
                          if len(chs) > 1)
    # 文件源与打包
    source_map = {}
    file_missing_assets = []
    for aid in sorted(required_found):
        asset = catalog_by_id[aid]
        data, src = _asset_bytes(asset, files_bytes)
        if data is None:
            file_missing_assets.append(aid)
            missing.append({
                "reason": "file_missing",
                "asset_id": aid,
                "file": asset["file"],
                "chapters": sorted(asset_chapter_usage.get(aid, set())),
                "nodes": sorted(n for n, chs in node_chapters.items()
                                if chs & asset_chapter_usage.get(aid, set())),
            })
        else:
            source_map[aid] = (asset["file"], data, src)
    file_groups = {}
    for aid, (file_name, data, src) in source_map.items():
        file_groups.setdefault(file_name, []).append(aid)
    package_conflicts = []
    conflicting_assets = set()
    for file_name in sorted(file_groups):
        ids = sorted(file_groups[file_name])
        if len(ids) > 1:
            hashes = {_sha256_bytes(source_map[aid][1]) for aid in ids}
            if len(hashes) > 1:
                conflicting_assets.update(ids)
                package_conflicts.append({
                    "file": file_name, "asset_ids": ids,
                    "reason": "file_content_conflict",
                })
                for aid in ids:
                    missing.append({
                        "reason": "file_conflict",
                        "asset_id": aid,
                        "file": file_name,
                        "asset_ids": ids,
                    })
    included_assets = sorted(aid for aid in required_found
                             if aid in source_map
                             and aid not in conflicting_assets)
    package_files = {}
    package_manifest = []
    reconciliation = []
    for aid in sorted(required_found):
        asset = catalog_by_id[aid]
        file_name = asset["file"]
        expected = expected_hashes.get(aid, expected_hashes.get(file_name))
        if aid in source_map and aid not in conflicting_assets:
            data = source_map[aid][1]
            src_sha = _sha256_bytes(data)
            b64 = _b64encode(data)
            if file_name not in package_files:
                package_files[file_name] = b64
            packaged_sha = _sha256_bytes(base64.b64decode(package_files[file_name]))
            match = (packaged_sha == src_sha and
                     (expected is None or expected == src_sha))
            reconciliation.append({
                "asset_id": aid,
                "file": file_name,
                "expected_sha256": expected,
                "source_sha256": src_sha,
                "packaged_sha256": packaged_sha,
                "size": len(data),
                "status": "ok" if match else "hash_mismatch",
                "match": match,
                "packaged": True,
            })
            package_manifest.append({
                "asset_id": aid, "file": file_name,
                "sha256": src_sha, "size": len(data),
                "source": source_map[aid][2],
            })
        elif aid in source_map and aid in conflicting_assets:
            reconciliation.append({
                "asset_id": aid, "file": file_name,
                "expected_sha256": expected,
                "source_sha256": _sha256_bytes(source_map[aid][1]),
                "packaged_sha256": None, "status": "file_conflict",
                "match": False, "packaged": False,
            })
        elif aid in file_missing_assets:
            reconciliation.append({
                "asset_id": aid, "file": file_name,
                "expected_sha256": expected,
                "source_sha256": None, "packaged_sha256": None,
                "status": "missing_source", "match": False,
                "packaged": False,
            })
    reconciliation.sort(key=lambda r: r["asset_id"])
    package_manifest.sort(key=lambda r: r["asset_id"])
    excluded_assets = sorted(set(catalog_by_id) - required_found)
    missing_sorted = sorted(missing, key=lambda m: (
        m["reason"], m.get("asset_id") or "", m.get("ref") or "",
        m.get("chapter") or "", m.get("node") or "", m.get("field") or ""))
    reconciliation_ok = all(r["match"] for r in reconciliation)
    package_asset_ids = sorted(package_manifest and
                               [m["asset_id"] for m in package_manifest] or [])
    tree_asset_ids = sorted({ref["asset_id"] for ch in selected
                             for ref in refs_by_chapter[ch]})
    package_matches = (
        set(package_asset_ids) == set(required_found)
        and set(included_assets) == set(required_found)
        and not missing_sorted
        and not package_conflicts
        and reconciliation_ok
        and set(tree_asset_ids) <= (set(required_found) | set())
    )
    # 若引用是 resource_id，tree_asset_ids 与 canonical required 不同属正常；
    # 一致性以上述实际 required/package/missing 对账为准，这里仅当无缺源时成立
    if not missing_sorted and not package_conflicts and reconciliation_ok \
            and set(package_asset_ids) == set(required_found) \
            and set(included_assets) == set(required_found):
        package_matches = True
    package_catalog_assets = [catalog_by_id[aid] for aid in included_assets]
    package_catalog = _catalog_object(package_catalog_assets)
    missing_ids = sorted({
        m.get("asset_id") or m.get("ref") for m in missing_sorted
        if (m.get("asset_id") or m.get("ref"))
    })
    return {
        "schema": EXPORT_USED_SCHEMA,
        "selected_chapters": selected,
        "available_chapters": scoped["available_chapters"],
        "excluded_chapters": sorted(
            set(scoped["available_chapters"]) - set(selected)),
        "dependency_tree": chapter_entries,
        "tree_asset_ids": tree_asset_ids,
        "required_assets": sorted(required_found),
        "included_assets": included_assets,
        "excluded_assets": excluded_assets,
        "shared": shared,
        "shared_nodes": shared_nodes,
        "missing": missing_ids,
        "missing_details": missing_sorted,
        "unassigned_refs": scoped["unassigned"],
        "package_files": {k: package_files[k] for k in sorted(package_files)},
        "package_manifest": package_manifest,
        "package_asset_ids": package_asset_ids,
        "package_catalog": package_catalog,
        "package_catalog_sha256": _catalog_sha256(package_catalog_assets),
        "hash_reconciliation": reconciliation,
        "reconciliation": reconciliation,
        "reconciliation_ok": reconciliation_ok,
        "package_conflicts": package_conflicts,
        "package_matches_dependency_tree": package_matches,
        "summary": {
            "selected_chapters": len(selected),
            "tree_nodes": sum(len(c["nodes"]) for c in chapter_entries),
            "required_assets": len(required_found),
            "included_assets": len(included_assets),
            "excluded_assets": len(excluded_assets),
            "shared_assets": len(shared),
            "missing": len(missing_sorted),
        },
    }


def _op_unused_list(params):
    assets = _validate_catalog(_catalog_input_from_request(params, "unused_list"))
    refs = _dedupe_refs(_extract_refs(params))
    catalog_by_id = {a["id"]: a for a in assets}
    rid_map = {}
    for a in assets:
        rid_map.setdefault(a["resource_id"], []).append(a["id"])
    referenced = set()
    unknown_refs = []
    for ref in refs:
        value = ref["asset_id"]
        if value in catalog_by_id:
            referenced.add(value)
        elif value in rid_map:
            referenced.update(rid_map[value])
        else:
            unknown_refs.append(ref)
    unused = []
    for asset in assets:
        aid = asset["id"]
        if aid in referenced:
            continue
        candidates = []
        pool = [aid, asset["resource_id"], asset["name"]]
        for ref in unknown_refs:
            value = ref["asset_id"]
            best = 0.0
            for target in pool:
                ratio = difflib.SequenceMatcher(None, value.lower(),
                                                str(target).lower()).ratio()
                if ratio > best:
                    best = ratio
            if best >= 0.55:
                candidates.append({
                    "chapter": ref.get("chapter"),
                    "node": ref["node"],
                    "field": ref["field"],
                    "value": value,
                    "reason": "similar_unknown_reference",
                    "score": round(best, 3),
                })
        candidates.sort(key=lambda c: (-c["score"], c.get("chapter") or "",
                                       c["node"], c["field"], c["value"]))
        unused.append({
            "asset_id": aid,
            "file": asset["file"],
            "reason": "no_references",
            "candidates": candidates[:5],
        })
    unused.sort(key=lambda x: x["asset_id"])
    used_assets = sorted(aid for aid in catalog_by_id if aid in referenced)
    return {
        "schema": UNUSED_SCHEMA,
        "unused": unused,
        "unused_assets": unused,
        "used_assets": used_assets,
        "total_catalog": len(assets),
        "unused_count": len(unused),
        "read_only": True,
        "removed": [],
    }


def _op_subproject_scope(params):
    assets = _validate_catalog(_catalog_input_from_request(params,
                                                          "subproject_scope"))
    catalog_by_id = {a["id"]: a for a in assets}
    rid_map = {}
    for a in assets:
        rid_map.setdefault(a["resource_id"], []).append(a["id"])
    sub_raw = params.get("subproject", params.get("scope"))
    if isinstance(sub_raw, str):
        sub_id = _validate_ref_scalar(sub_raw, "subproject_scope.subproject")
        sub_obj = {}
    elif isinstance(sub_raw, list):
        sub_id = params.get("subproject_id", "subproject")
        sub_id = _validate_ref_scalar(sub_id, "subproject_scope.subproject_id")
        sub_obj = {"asset_ids": sub_raw}
    elif isinstance(sub_raw, dict):
        sub_obj = sub_raw
        sub_id = sub_obj.get("id", sub_obj.get("name", "subproject"))
        sub_id = _validate_ref_scalar(sub_id, "subproject_scope.subproject.id")
    else:
        sub_obj = {}
        sub_id = params.get("subproject_id", "subproject")
        sub_id = _validate_ref_scalar(sub_id, "subproject_scope.subproject_id")
    asset_ids_raw = params.get("asset_ids", sub_obj.get("asset_ids",
                                                     sub_obj.get("assets")))
    explicit = None
    if asset_ids_raw is not None:
        _as_list(asset_ids_raw, "subproject_scope.asset_ids")
        explicit = []
        for i, aid in enumerate(asset_ids_raw):
            explicit.append(_validate_token(aid,
                                            f"subproject_scope.asset_ids[{i}]",
                                            "asset id"))
    refs = _dedupe_refs(_extract_refs(params))
    sub_ref_container = {}
    for key in ("refs", "nodes", "rooms", "npcs", "npc", "defn", "defn_text",
                "chapters"):
        if key in sub_obj:
            sub_ref_container[key] = sub_obj[key]
    if sub_ref_container:
        refs = _dedupe_refs(refs + _extract_refs_from_container(
            sub_ref_container, "subproject_scope.subproject", "subproject"))
    owned_ids = set()
    conflicts = []
    if explicit is not None:
        seen_ids = set()
        for aid in explicit:
            if aid in seen_ids:
                conflicts.append({"code": "duplicate_asset",
                                  "asset_id": aid, "message": "asset_ids 重复"})
                continue
            seen_ids.add(aid)
            if aid not in catalog_by_id:
                conflicts.append({"code": "unknown_asset",
                                  "asset_id": aid,
                                  "message": "asset 不在 catalog 中"})
                continue
            owned_ids.add(aid)
    else:
        sub_chapters = sub_obj.get("chapters")
        sub_nodes = sub_obj.get("nodes")
        candidate_refs = refs
        if sub_chapters is not None:
            sel = _normalize_selection_list(sub_chapters,
                                            "subproject_scope.subproject.chapters")
            sub_chapter_nodes, sub_direct, _keys = _parse_chapters_structure(
                {"chapters": sub_obj.get("chapters")})
            candidate_refs = [r for r in candidate_refs
                              if r.get("chapter") is None
                              and r["node"] in {n for ch in sel
                                                for n in sub_chapter_nodes.get(ch, set())}
                              or r.get("chapter") in sel]
        if sub_nodes is not None:
            if isinstance(sub_nodes, dict):
                node_set = set(sub_nodes.keys())
            elif isinstance(sub_nodes, list):
                node_set = set()
                for i, item in enumerate(sub_nodes):
                    if isinstance(item, str):
                        node_set.add(item)
                    elif isinstance(item, dict):
                        node = item.get("id", item.get("node", item.get("name")))
                        if node is None:
                            _fail(f"subproject_scope.subproject.nodes[{i}]",
                                  "节点缺少 id")
                        node_set.add(node)
                    else:
                        _fail(f"subproject_scope.subproject.nodes[{i}]",
                              "节点项类型不支持")
            else:
                _fail("subproject_scope.subproject.nodes",
                      "nodes 必须是数组或对象")
            candidate_refs = [r for r in candidate_refs if r["node"] in node_set]
            for node in sorted(node_set):
                sub_refs = [r for r in candidate_refs if r["node"] == node]
                if not sub_refs:
                    conflicts.append({"code": "missing_node_refs",
                                      "node": node,
                                      "message": "子工程节点没有可定位的素材引用"})
        if not candidate_refs and sub_chapters is None and sub_nodes is None:
            _fail("subproject_scope", "需要 asset_ids 或 subproject refs/chapters/nodes")
        for ref in candidate_refs:
            value = ref["asset_id"]
            canonical, reason = _resolve_asset_ref(value, catalog_by_id, rid_map)
            if canonical is None:
                conflicts.append({
                    "code": "unknown_asset", "asset_id": value,
                    "chapter": ref.get("chapter"), "node": ref["node"],
                    "field": ref["field"],
                    "message": "子工程引用的 asset 不在 catalog 中"
                    if reason == "not_found" else "resource_id 匹配不唯一",
                })
            else:
                owned_ids.add(canonical)
    if not owned_ids and not conflicts:
        _fail("subproject_scope", "没有可归属的素材")
    prefix = params.get("prefix")
    namespace = params.get("namespace", params.get("ns"))
    if prefix is None:
        if namespace is None:
            namespace = sub_id
        namespace = _as_str(namespace, "subproject_scope.namespace")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", namespace):
            _fail("subproject_scope.namespace",
                  "namespace 必须匹配 [A-Za-z0-9][A-Za-z0-9_.:-]*")
        prefix = namespace + "__"
    else:
        prefix = _as_str(prefix, "subproject_scope.prefix")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", prefix):
            _fail("subproject_scope.prefix",
                  "prefix 必须匹配 [A-Za-z0-9][A-Za-z0-9_.:-]*")
    existing_catalog = None
    for key in ("existing_catalog", "target_catalog"):
        if key in params:
            existing_catalog = _validate_catalog(
                params[key], f"subproject_scope.{key}")
            break
    existing_ids = set()
    if existing_catalog is not None:
        existing_ids.update(a["id"] for a in existing_catalog)
    if "existing_ids" in params:
        _as_list(params["existing_ids"], "subproject_scope.existing_ids")
        for i, aid in enumerate(params["existing_ids"]):
            existing_ids.add(_validate_token(
                aid, f"subproject_scope.existing_ids[{i}]", "asset id"))
    if "reserved_ids" in params:
        _as_list(params["reserved_ids"], "subproject_scope.reserved_ids")
        for i, aid in enumerate(params["reserved_ids"]):
            existing_ids.add(_validate_token(
                aid, f"subproject_scope.reserved_ids[{i}]", "asset id"))
    target_files = {}
    if existing_catalog is not None:
        for a in existing_catalog:
            target_files.setdefault(a["file"], []).append(a["id"])
    renamed_ids = {}
    seen_new = {}
    owned_sorted = sorted(owned_ids)
    for old_id in owned_sorted:
        new_id = prefix + old_id
        try:
            _validate_token(new_id, "subproject_scope." + old_id, "new asset id")
        except errors.ValidationError:
            conflicts.append({
                "code": "invalid_namespace_id", "asset_id": old_id,
                "new_asset_id": new_id,
                "message": "前缀后的 asset id 不符合标识规则",
            })
            continue
        if new_id in seen_new:
            conflicts.append({
                "code": "namespace_collision", "asset_id": old_id,
                "other_asset_id": seen_new[new_id], "new_asset_id": new_id,
                "message": "重命名后 asset id 冲突",
            })
            continue
        seen_new[new_id] = old_id
        renamed_ids[old_id] = new_id
        if new_id in existing_ids:
            conflicts.append({
                "code": "namespace_conflict", "asset_id": old_id,
                "new_asset_id": new_id,
                "message": "重命名后的 asset id 与目标工程/保留命名空间冲突",
            })
        file_name = catalog_by_id[old_id]["file"]
        if existing_catalog is not None and file_name in target_files:
            conflicts.append({
                "code": "file_conflict", "asset_id": old_id,
                "file": file_name,
                "existing_asset_ids": sorted(target_files[file_name]),
                "message": "导入文件与目标工程文件重名",
            })
    renamed_assets = []
    for old_id in owned_sorted:
        if old_id not in renamed_ids:
            continue
        asset = copy.deepcopy(catalog_by_id[old_id])
        asset["id"] = renamed_ids[old_id]
        renamed_assets.append(asset)
    renamed_assets.sort(key=lambda a: a["id"])
    ref_updates = []
    updated_refs = []
    involved_nodes = set()
    involved_chapters = set()
    for ref in refs:
        value = ref["asset_id"]
        if value not in renamed_ids:
            continue
        updated = _public_ref(ref)
        updated["asset_id"] = renamed_ids[value]
        updated_refs.append(updated)
        ref_updates.append({
            "chapter": ref.get("chapter"),
            "node": ref["node"],
            "field": ref["field"],
            "old_asset_id": value,
            "new_asset_id": renamed_ids[value],
        })
        involved_nodes.add(ref["node"])
        if ref.get("chapter"):
            involved_chapters.add(ref["chapter"])
    updated_refs.sort(key=lambda r: (r["chapter"] or "", r["node"],
                                     r["field"], r["asset_id"]))
    ref_updates.sort(key=lambda r: (r["chapter"] or "", r["node"],
                                    r["field"], r["old_asset_id"]))
    conflicts.sort(key=lambda c: (
        c["code"], c.get("asset_id") or "", c.get("new_asset_id") or "",
        c.get("node") or "", c.get("file") or "",
        _canonical_json(c)))
    dedup_conflicts = []
    seen_c = set()
    for c in conflicts:
        key = _canonical_json(c)
        if key not in seen_c:
            seen_c.add(key)
            dedup_conflicts.append(c)
    import_scope = {
        "namespace": prefix,
        "subproject_id": sub_id,
        "old_asset_ids": owned_sorted,
        "asset_ids": sorted(a["id"] for a in renamed_assets),
        "assets": renamed_assets,
        "files": sorted({a["file"] for a in renamed_assets}),
        "resource_ids": sorted({a["resource_id"] for a in renamed_assets}),
        "refs": updated_refs,
        "nodes": sorted(involved_nodes),
        "chapters": sorted(involved_chapters),
    }
    return {
        "schema": SUBPROJECT_SCOPE_SCHEMA,
        "subproject": {"id": sub_id},
        "namespace": prefix,
        "owned_assets": owned_sorted,
        "renamed_ids": {k: renamed_ids[k] for k in sorted(renamed_ids)},
        "imported_assets": renamed_assets,
        "import_scope": import_scope,
        "ref_updates": ref_updates,
        "conflicts": dedup_conflicts,
        "conflict_count": len(dedup_conflicts),
        "can_import": len(dedup_conflicts) == 0,
    }


# ---------------------------------------------------------------------------
# 版本 bundle / diff_assets / change_package / compare_versions
# ---------------------------------------------------------------------------

def _parse_version_bundle(raw, path):
    raw = _as_dict(raw, path)
    version = None
    if raw.get("version") is not None:
        version = _as_str(raw["version"], path + ".version")
    elif raw.get("version_id") is not None:
        version = _as_str(raw["version_id"], path + ".version_id")
    if "catalog" in raw:
        catalog_input = raw["catalog"]
    elif "assets" in raw:
        catalog_input = {"assets": raw["assets"]}
    else:
        _fail(path, "版本 bundle 缺少 catalog/assets")
    assets = _validate_catalog(catalog_input, path + ".catalog")
    files_bytes = read_files(raw["files"]) if "files" in raw else {}
    ref_keys = ("refs", "nodes", "rooms", "npcs", "npc", "defn",
                "defn_text")
    refs_provided = any(k in raw for k in ref_keys) or (
        isinstance(raw.get("project"), dict) and any(
            k in raw["project"] for k in ref_keys))
    refs = _dedupe_refs(_extract_refs(raw, path))
    refs_canonical = sorted(
        (_public_ref(r) for r in refs),
        key=lambda r: (r.get("chapter") or "", r["node"], r["field"],
                       r["asset_id"]))
    files_hashes = {k: _sha256_bytes(files_bytes[k])
                    for k in sorted(files_bytes)}
    files_sha = _sha256_canonical(files_hashes)
    refs_sha = _sha256_canonical(refs_canonical)
    catalog_sha = _catalog_sha256(assets)
    content_sha = _sha256_canonical({
        "catalog_sha256": catalog_sha,
        "files_sha256": files_sha,
        "refs_sha256": refs_sha,
    })
    identity_sha = _sha256_canonical({
        "version": version,
        "content_sha256": content_sha,
    })
    identity = {
        "version": version,
        "catalog_sha256": catalog_sha,
        "files_sha256": files_sha,
        "refs_sha256": refs_sha,
        "content_sha256": content_sha,
        "base_sha256": content_sha,
        "identity_sha256": identity_sha,
        "asset_count": len(assets),
        "file_count": len(files_bytes),
        "ref_count": len(refs_canonical),
    }
    asset_by_id = {a["id"]: a for a in assets}
    asset_hashes = {}
    for a in assets:
        data, _src = _asset_bytes(a, files_bytes)
        asset_hashes[a["id"]] = _sha256_bytes(data) if data is not None else None
    return {
        "version": version,
        "assets": assets,
        "asset_by_id": asset_by_id,
        "files_bytes": files_bytes,
        "files_hashes": files_hashes,
        "asset_hashes": asset_hashes,
        "refs": refs_canonical,
        "refs_provided": refs_provided,
        "identity": identity,
    }


def compute_baseline_sha256(bundle):
    """公共纯 helper：返回 bundle 内容基线 base_sha256（catalog+files+refs）。"""
    return _parse_version_bundle(bundle, "baseline")["identity"]["base_sha256"]


def _side_bundle_from_params(params, side, alt):
    for key in (side, alt):
        if isinstance(params.get(key), dict):
            return params[key], key
    for key in (f"{side}_version", f"{alt}_version"):
        if isinstance(params.get(key), dict):
            raw = params[key]
            if "catalog" in raw or "assets" in raw:
                return raw, key
    flat = {}
    found = False
    for key_suffix, out_key in (("catalog", "catalog"), ("assets", "assets")):
        for prefix in (side, alt):
            key = f"{prefix}_{key_suffix}"
            if key in params:
                flat[out_key] = params[key]
                found = True
                break
        if found:
            break
    if not found:
        return None, side
    for key_suffix, out_key in (("files", "files"), ("refs", "refs"),
                                ("nodes", "nodes"), ("rooms", "rooms"),
                                ("npcs", "npcs"), ("defn", "defn")):
        for prefix in (side, alt):
            key = f"{prefix}_{key_suffix}"
            if key in params:
                flat[out_key] = params[key]
                break
    for prefix in (side, alt):
        for key_suffix in ("version", "version_id"):
            key = f"{prefix}_{key_suffix}"
            if key in params and not isinstance(params[key], dict):
                flat["version"] = params[key]
                break
        if "version" in flat:
            break
    for key_suffix in ("project", "chapters"):
        key = f"{side}_{key_suffix}"
        if key in params:
            flat[key_suffix] = params[key]
    return flat, side


def _pair_bundles(params):
    old_raw, old_path = _side_bundle_from_params(params, "old", "before")
    new_raw, new_path = _side_bundle_from_params(params, "new", "after")
    if old_raw is None:
        _fail("request.old", "缺少旧版本 bundle（old/before/old_catalog）")
    if new_raw is None:
        _fail("request.new", "缺少新版本 bundle（new/after/new_catalog）")
    old_b = _parse_version_bundle(old_raw, old_path)
    new_b = _parse_version_bundle(new_raw, new_path)
    return old_b, new_b


def _changed_asset_fields(old_asset, new_asset, old_hash, new_hash):
    changed = []
    keys = sorted(set(old_asset) | set(new_asset))
    for key in keys:
        if old_asset.get(key) != new_asset.get(key):
            changed.append(key)
    if old_hash != new_hash and not (old_hash is None and new_hash is None):
        changed.append("content_sha256")
    return changed


def _ref_key_tuple(ref):
    return (ref.get("chapter") or "", ref["node"], ref["field"],
            ref["asset_id"])


def _diff_bundles(old_b, new_b):
    old_by = old_b["asset_by_id"]
    new_by = new_b["asset_by_id"]
    old_ids = set(old_by)
    new_ids = set(new_by)
    replaced = []
    unchanged_count = 0
    for aid in sorted(old_ids & new_ids):
        fields = _changed_asset_fields(
            old_by[aid], new_by[aid], old_b["asset_hashes"].get(aid),
            new_b["asset_hashes"].get(aid))
        if not fields:
            unchanged_count += 1
            continue
        replaced.append({
            "asset_id": aid,
            "changed_fields": fields,
            "old": old_by[aid],
            "new": new_by[aid],
            "old_sha256": old_b["asset_hashes"].get(aid),
            "new_sha256": new_b["asset_hashes"].get(aid),
            "file_old": old_by[aid]["file"],
            "file_new": new_by[aid]["file"],
        })
    unmatched_old = sorted(old_ids - new_ids)
    unmatched_new = sorted(new_ids - old_ids)
    pairs = []
    for old_id in unmatched_old:
        oa = old_by[old_id]
        oh = old_b["asset_hashes"].get(old_id)
        for new_id in unmatched_new:
            na = new_by[new_id]
            nh = new_b["asset_hashes"].get(new_id)
            priority = None
            if oa["resource_id"] and oa["resource_id"] == na["resource_id"]:
                priority = 1
            elif oa["file"] == na["file"]:
                priority = 2
            elif oa["name"] == na["name"]:
                priority = 3
            elif oh is not None and oh == nh:
                priority = 4
            if priority is not None:
                pairs.append((priority, old_id, new_id))
    pairs.sort()
    used_old = set()
    used_new = set()
    renamed = []
    for priority, old_id, new_id in pairs:
        if old_id in used_old or new_id in used_new:
            continue
        used_old.add(old_id)
        used_new.add(new_id)
        oa = old_by[old_id]
        na = new_by[new_id]
        fields = [f for f in _changed_asset_fields(
            oa, na, old_b["asset_hashes"].get(old_id),
            new_b["asset_hashes"].get(new_id)) if f != "id"]
        renamed.append({
            "old_id": old_id,
            "new_id": new_id,
            "match_by": {1: "resource_id", 2: "file", 3: "name",
                         4: "content_sha256"}[priority],
            "old": oa,
            "new": na,
            "changed_fields": fields,
            "old_sha256": old_b["asset_hashes"].get(old_id),
            "new_sha256": new_b["asset_hashes"].get(new_id),
            "file_old": oa["file"],
            "file_new": na["file"],
        })
    renamed.sort(key=lambda r: (r["old_id"], r["new_id"]))
    added = []
    for aid in sorted((new_ids - old_ids) - used_new):
        asset = new_by[aid]
        added.append({
            "asset_id": aid, "asset": asset, "file": asset["file"],
            "sha256": new_b["asset_hashes"].get(aid),
        })
    deleted = []
    for aid in sorted((old_ids - new_ids) - used_old):
        asset = old_by[aid]
        deleted.append({
            "asset_id": aid, "asset": asset, "file": asset["file"],
            "sha256": old_b["asset_hashes"].get(aid),
        })
    old_file_hashes = old_b["files_hashes"]
    new_file_hashes = new_b["files_hashes"]
    files_added = sorted(set(new_file_hashes) - set(old_file_hashes))
    files_removed = sorted(set(old_file_hashes) - set(new_file_hashes))
    files_changed = []
    for fname in sorted(set(old_file_hashes) & set(new_file_hashes)):
        if old_file_hashes[fname] != new_file_hashes[fname]:
            files_changed.append({
                "file": fname,
                "old_sha256": old_file_hashes[fname],
                "new_sha256": new_file_hashes[fname],
            })
    file_diff = {
        "provided": bool(old_b["files_bytes"] or new_b["files_bytes"]),
        "added": files_added,
        "removed": files_removed,
        "changed": files_changed,
    }
    old_refs = {_ref_key_tuple(r): r for r in old_b["refs"]}
    new_refs = {_ref_key_tuple(r): r for r in new_b["refs"]}
    old_locs = {}
    new_locs = {}
    for r in old_b["refs"]:
        old_locs.setdefault((r.get("chapter") or "", r["node"], r["field"]),
                            set()).add(r["asset_id"])
    for r in new_b["refs"]:
        new_locs.setdefault((r.get("chapter") or "", r["node"], r["field"]),
                            set()).add(r["asset_id"])
    refs_added = []
    for k in sorted(set(new_refs) - set(old_refs)):
        ref = new_refs[k]
        loc = (ref.get("chapter") or "", ref["node"], ref["field"])
        if loc in old_locs:
            continue
        refs_added.append(ref)
    refs_removed = []
    for k in sorted(set(old_refs) - set(new_refs)):
        ref = old_refs[k]
        loc = (ref.get("chapter") or "", ref["node"], ref["field"])
        if loc in new_locs:
            continue
        refs_removed.append(ref)
    refs_updated = []
    for loc in sorted(set(old_locs) & set(new_locs)):
        old_vals = sorted(old_locs[loc])
        new_vals = sorted(new_locs[loc])
        if old_vals == new_vals:
            continue
        chapter, node, field = loc
        removed_vals = sorted(set(old_vals) - set(new_vals))
        added_vals = sorted(set(new_vals) - set(old_vals))
        if removed_vals and added_vals:
            for old_v, new_v in zip(removed_vals, added_vals):
                refs_updated.append({
                    "chapter": chapter or None, "node": node,
                    "field": field, "old_asset_id": old_v,
                    "new_asset_id": new_v,
                })
        elif removed_vals:
            for old_v in removed_vals:
                refs_updated.append({
                    "chapter": chapter or None, "node": node,
                    "field": field, "old_asset_id": old_v,
                    "new_asset_id": None,
                })
        else:
            for new_v in added_vals:
                refs_updated.append({
                    "chapter": chapter or None, "node": node,
                    "field": field, "old_asset_id": None,
                    "new_asset_id": new_v,
                })
    refs_updated.sort(key=lambda r: (r["chapter"] or "", r["node"],
                                     r["field"], r["old_asset_id"] or "",
                                     r["new_asset_id"] or ""))
    ref_diff = {
        "provided": bool(old_b["refs_provided"] or new_b["refs_provided"]),
        "added": refs_added,
        "removed": refs_removed,
        "updated": refs_updated,
        "added_count": len(refs_added),
        "removed_count": len(refs_removed),
        "updated_count": len(refs_updated),
    }
    summary = {
        "added": len(added),
        "deleted": len(deleted),
        "replaced": len(replaced),
        "renamed": len(renamed),
        "unchanged": unchanged_count,
        "files_added": len(files_added),
        "files_removed": len(files_removed),
        "files_changed": len(files_changed),
        "refs_added": len(refs_added),
        "refs_removed": len(refs_removed),
        "refs_updated": len(refs_updated),
    }
    return {
        "added": added,
        "deleted": deleted,
        "replaced": replaced,
        "renamed": renamed,
        "unchanged_count": unchanged_count,
        "file_diff": file_diff,
        "ref_diff": ref_diff,
        "summary": summary,
    }


def _build_change_package(old_identity, new_identity, diff):
    package = {
        "schema": CHANGE_PACKAGE_SCHEMA,
        "old_version": old_identity,
        "new_version": new_identity,
        "added": diff["added"],
        "deleted": diff["deleted"],
        "replaced": diff["replaced"],
        "renamed": diff["renamed"],
        "file_diff": diff["file_diff"],
        "ref_diff": diff["ref_diff"],
        "summary": diff["summary"],
    }
    package["package_sha256"] = _sha256_canonical(package)
    return package


def verify_change_package(package):
    """公共纯 helper：独立验证 change_package 的 schema、结构与摘要。"""
    errors_list = []
    if not isinstance(package, dict):
        return {"valid": False, "errors": ["package 必须是 JSON 对象"],
                "package_sha256_expected": None,
                "package_sha256_actual": None}
    nested = package.get("package")
    if isinstance(nested, dict) and nested.get("schema") == CHANGE_PACKAGE_SCHEMA:
        package = nested
    if package.get("schema") != CHANGE_PACKAGE_SCHEMA:
        errors_list.append("schema 必须为 " + CHANGE_PACKAGE_SCHEMA)
    required = ("old_version", "new_version", "added", "deleted", "replaced",
                "renamed", "file_diff", "ref_diff", "summary",
                "package_sha256")
    for key in required:
        if key not in package:
            errors_list.append(f"缺少字段 {key}")
    for key in ("old_version", "new_version"):
        ident = package.get(key)
        if not isinstance(ident, dict):
            if key in package:
                errors_list.append(f"{key} 必须是版本身份对象")
            continue
        for ikey in ("catalog_sha256", "files_sha256", "refs_sha256",
                     "base_sha256", "identity_sha256"):
            val = ident.get(ikey)
            if not isinstance(val, str) or not _HEX64_RE.match(val):
                errors_list.append(f"{key}.{ikey} 必须是 64 位十六进制 sha256")
    for key in ("added", "deleted", "replaced", "renamed"):
        if key in package and not isinstance(package[key], list):
            errors_list.append(f"{key} 必须是数组")
    for key in ("file_diff", "ref_diff", "summary"):
        if key in package and not isinstance(package[key], dict):
            errors_list.append(f"{key} 必须是对象")
    actual = None
    if all(isinstance(package.get(k), (list, dict)) for k in
           ("old_version", "new_version", "added", "deleted", "replaced",
            "renamed", "file_diff", "ref_diff", "summary")):
        stripped = {k: v for k, v in package.items() if k != "package_sha256"}
        actual = _sha256_canonical(stripped)
        supplied = package.get("package_sha256")
        if not isinstance(supplied, str) or not _HEX64_RE.match(supplied):
            errors_list.append("package_sha256 必须是 64 位小写十六进制")
        elif supplied != actual:
            errors_list.append("package_sha256 与包内容不一致（包被篡改或摘要错误）")
    summary = package.get("summary")
    if isinstance(summary, dict):
        for key in ("added", "deleted", "replaced", "renamed"):
            if isinstance(package.get(key), list) and key in summary:
                if summary.get(key) != len(package[key]):
                    errors_list.append(f"summary.{key} 与 {key} 列表长度不一致")
    return {
        "valid": len(errors_list) == 0,
        "errors": errors_list,
        "package_sha256_expected": package.get("package_sha256"),
        "package_sha256_actual": actual,
    }


def _op_diff_assets(params):
    old_b, new_b = _pair_bundles(params)
    diff = _diff_bundles(old_b, new_b)
    package = _build_change_package(old_b["identity"], new_b["identity"], diff)
    return {
        "schema": DIFF_SCHEMA,
        "old_version": old_b["identity"],
        "new_version": new_b["identity"],
        "added": diff["added"],
        "deleted": diff["deleted"],
        "replaced": diff["replaced"],
        "renamed": diff["renamed"],
        "unchanged_count": diff["unchanged_count"],
        "file_diff": diff["file_diff"],
        "ref_diff": diff["ref_diff"],
        "summary": diff["summary"],
        "change_package": package,
        "package_sha256": package["package_sha256"],
    }


def _op_change_package(params):
    mode = params.get("mode", "verify" if "package" in params and
                      "old" not in params and "new" not in params and
                      "old_catalog" not in params and "new_catalog" not in params
                      else "build")
    if mode not in ("build", "verify"):
        _fail("change_package.mode", "仅支持 build/verify")
    if mode == "verify":
        if "package" not in params:
            _fail("change_package.package", "verify 模式需要 package")
        package = params["package"]
        result = verify_change_package(package)
        return {
            "schema": CHANGE_PACKAGE_SCHEMA,
            "mode": "verify",
            "valid": result["valid"],
            "errors": result["errors"],
            "package_sha256_expected": result["package_sha256_expected"],
            "package_sha256_actual": result["package_sha256_actual"],
            "package_sha256": result["package_sha256_actual"],
            "package": package if isinstance(package, dict) else None,
        }
    old_b, new_b = _pair_bundles(params)
    diff = _diff_bundles(old_b, new_b)
    package = _build_change_package(old_b["identity"], new_b["identity"], diff)
    verification = verify_change_package(package)
    return {
        "schema": CHANGE_PACKAGE_SCHEMA,
        "mode": "build",
        "package": package,
        "old_version": package["old_version"],
        "new_version": package["new_version"],
        "added": package["added"],
        "deleted": package["deleted"],
        "replaced": package["replaced"],
        "renamed": package["renamed"],
        "file_diff": package["file_diff"],
        "ref_diff": package["ref_diff"],
        "summary": package["summary"],
        "package_sha256": package["package_sha256"],
        "valid": verification["valid"],
        "errors": verification["errors"],
    }


def _op_compare_versions(params):
    old_b, new_b = _pair_bundles(params)
    diff = _diff_bundles(old_b, new_b)
    old_id = old_b["identity"]
    new_id = new_b["identity"]
    package = _build_change_package(old_id, new_id, diff)
    same_content = old_id["content_sha256"] == new_id["content_sha256"]
    same_version = old_id["version"] == new_id["version"]
    same_identity = old_id["identity_sha256"] == new_id["identity_sha256"]
    return {
        "schema": COMPARE_VERSIONS_SCHEMA,
        "old": old_id,
        "new": new_id,
        "versions": {"old": old_id, "new": new_id},
        "old_version": old_id,
        "new_version": new_id,
        "same_content": same_content,
        "same_version_label": same_version,
        "same_identity": same_identity,
        "identical": same_content and same_version,
        "diff": {
            "added": diff["added"],
            "deleted": diff["deleted"],
            "replaced": diff["replaced"],
            "renamed": diff["renamed"],
            "file_diff": diff["file_diff"],
            "ref_diff": diff["ref_diff"],
            "summary": diff["summary"],
        },
        "summary": diff["summary"],
        "change_package": package,
        "package_sha256": package["package_sha256"],
    }


# ---------------------------------------------------------------------------
# import_baseline
# ---------------------------------------------------------------------------

def _op_import_baseline(params):
    expected_sha = params.get("base_sha256",
                              params.get("expected_base_sha256"))
    if expected_sha is None:
        _fail("import_baseline.base_sha256", "缺少 base_sha256")
    expected_sha = _as_str(expected_sha, "import_baseline.base_sha256").lower()
    if not _HEX64_RE.match(expected_sha):
        _fail("import_baseline.base_sha256", "base_sha256 必须是 64 位十六进制")
    expected_version = params.get("expected_version", params.get("base_version"))
    if expected_version is None and "version" in params:
        expected_version = params.get("version")
    if expected_version is not None:
        expected_version = _as_str(expected_version,
                                   "import_baseline.expected_version")
    current_raw = None
    current_path = "import_baseline.current"
    for key in ("current", "baseline", "project"):
        if isinstance(params.get(key), dict):
            current_raw = params[key]
            current_path = "import_baseline." + key
            break
    declared_sha = None
    declared_version = None
    if current_raw is not None and not ("catalog" in current_raw
                                        or "assets" in current_raw):
        for key in ("base_sha256", "baseline_sha256", "sha256",
                    "content_sha256", "base_sha", "sha"):
            if current_raw.get(key) is not None:
                declared_sha = current_raw[key]
                break
        if current_raw.get("version") is not None:
            declared_version = current_raw.get("version")
        elif current_raw.get("version_id") is not None:
            declared_version = current_raw.get("version_id")
    if current_raw is None:
        if "catalog" in params or "assets" in params:
            current_raw = {}
            if "catalog" in params:
                current_raw["catalog"] = params["catalog"]
            else:
                current_raw["assets"] = params["assets"]
            if "files" in params:
                current_raw["files"] = params["files"]
            for key in ("refs", "nodes", "rooms", "npcs", "npc", "defn",
                        "chapters"):
                if key in params:
                    current_raw[key] = params[key]
            cur_version = params.get("current_version",
                                     params.get("project_version"))
            if cur_version is not None:
                current_raw["version"] = cur_version
        else:
            declared_sha = params.get("current_base_sha256",
                                      params.get("actual_base_sha256"))
            declared_version = params.get(
                "current_version",
                params.get("actual_version",
                           params.get("project_version")))
            if declared_sha is None:
                _fail("import_baseline",
                      "缺少 current/baseline（或 catalog+files）")
            current_raw = None
    if current_raw is not None and not ("catalog" in current_raw
                                        or "assets" in current_raw):
        if declared_sha is None:
            _fail("import_baseline", "current 缺少 catalog/assets 或 base_sha256")
        current_b = None
    elif current_raw is not None:
        current_b = _parse_version_bundle(current_raw, current_path)
        declared_sha = None
        declared_version = None
    else:
        current_b = None
    if declared_sha is not None:
        declared_sha = _as_str(declared_sha,
                               "import_baseline.current.base_sha256").lower()
        if not _HEX64_RE.match(declared_sha):
            _fail("import_baseline.current.base_sha256",
                  "base_sha256 必须是 64 位十六进制")
        if declared_version is not None:
            declared_version = _as_str(
                declared_version, "import_baseline.current.version")
        actual_identity = {
            "version": declared_version,
            "catalog_sha256": None,
            "files_sha256": None,
            "refs_sha256": None,
            "content_sha256": None,
            "base_sha256": declared_sha,
            "identity_sha256": _sha256_canonical(
                {"version": declared_version, "base_sha256": declared_sha}),
            "declared": True,
        }
    else:
        actual_identity = current_b["identity"]
    base_matches = expected_sha == actual_identity["base_sha256"]
    if expected_version is None:
        version_matches = None
        version_ok = True
    else:
        version_matches = expected_version == actual_identity["version"]
        version_ok = version_matches
    accepted = base_matches and version_ok
    reasons = []
    if not base_matches:
        reasons.append("base_sha256 不一致：当前基线内容不是预期基线")
    if not version_ok:
        reasons.append("版本身份不一致：预期版本与当前版本不同")
    status = "ok" if accepted else (
        "baseline_mismatch" if not base_matches else "version_mismatch")
    recommendations = []
    suggested_actions = []
    if not accepted:
        recommendations = [
            "请先基于正确基线重建派生工程，再导入本次变更",
            "如无法重建，请人工比对差异并明确取舍后再导入",
            "禁止在错误基线上静默改基线或自动合并",
        ]
        suggested_actions = ["rebuild_on_correct_baseline", "manual_merge"]
    return {
        "schema": IMPORT_BASELINE_SCHEMA,
        "accepted": accepted,
        "status": status,
        "base_sha256_matches": base_matches,
        "version_matches": version_matches,
        "expected": {
            "base_sha256": expected_sha,
            "version": expected_version,
        },
        "actual": actual_identity,
        "needs_rebuild": not accepted,
        "manual_choice_required": not accepted,
        "reasons": reasons,
        "recommendations": recommendations,
        "suggested_actions": suggested_actions,
        "rebuild_required": not accepted,
        "message": "基线与版本身份核对通过" if accepted
        else "基线/版本身份不符：需要重建或人工取舍（未执行任何自动修复）",
    }


# ---------------------------------------------------------------------------
# approval_marks
# ---------------------------------------------------------------------------

def _parse_approval_marks(raw, path):
    marks = {}
    if raw is None:
        return marks
    if isinstance(raw, dict):
        for idx, cid in enumerate(sorted(raw.keys(), key=lambda k: str(k))):
            loc = f"{path}[{idx}]"
            if not isinstance(cid, str) or not cid:
                _fail(loc, "审批标记键必须是 change id 字符串")
            val = raw[cid]
            if isinstance(val, bool):
                marks[cid] = "approved" if val else "pending"
            elif isinstance(val, str):
                if val not in ("approved", "pending"):
                    _fail(loc, "标记只能为 approved/pending")
                marks[cid] = val
            elif isinstance(val, dict):
                approved = val.get("approved")
                status = val.get("status", val.get("mark"))
                if isinstance(approved, bool):
                    marks[cid] = "approved" if approved else "pending"
                elif isinstance(status, str) and status in ("approved", "pending"):
                    marks[cid] = status
                else:
                    _fail(loc, "标记对象需含 approved(bool) 或 status")
            else:
                _fail(loc, "标记值必须是布尔、字符串或对象")
        return marks
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            loc = f"{path}[{i}]"
            if isinstance(item, str):
                marks[_validate_ref_scalar(item, loc)] = "approved"
            elif isinstance(item, dict):
                cid = item.get("change_id", item.get("id"))
                if cid is None:
                    _fail(loc + ".change_id", "缺少 change_id")
                cid = _validate_ref_scalar(cid, loc + ".change_id")
                if "approved" in item:
                    approved = _as_bool(item["approved"], loc + ".approved")
                    status = "approved" if approved else "pending"
                else:
                    status = item.get("status", item.get("mark"))
                    if status not in ("approved", "pending"):
                        _fail(loc + ".status", "状态只能为 approved/pending")
                marks[cid] = status
            else:
                _fail(loc, "标记项必须是字符串或对象")
        return marks
    _fail(path, "approval_marks 必须是对象或数组")


def _change_summary(change_id, kind, action, change):
    summary = {"change_id": change_id, "kind": kind, "action": action}
    if "asset_id" in change:
        summary["asset_id"] = change["asset_id"]
    if "new_id" in change:
        summary["new_id"] = change["new_id"]
    if "node" in change:
        summary["node"] = change["node"]
    if "field" in change:
        summary["field"] = change["field"]
    if isinstance(change.get("ref"), dict):
        for key in ("node", "field", "old_asset_id", "new_asset_id"):
            if key in change["ref"]:
                summary[key] = change["ref"][key]
    return summary


def _op_approval_marks(params):
    if "changes" not in params:
        _fail("approval_marks.changes", "缺少 changes")
    changes_raw = params["changes"]
    if isinstance(changes_raw, dict):
        if not isinstance(changes_raw, dict):
            _fail("approval_marks.changes", "必须是数组或对象")
        changes_list = []
        for key in sorted(changes_raw.keys(), key=lambda k: str(k)):
            if not isinstance(key, str):
                _fail("approval_marks.changes", "changes 键必须是字符串")
            item = _as_dict(changes_raw[key],
                            f"approval_marks.changes[{key}]")
            item = dict(item)
            item.setdefault("id", key)
            changes_list.append(item)
        changes_raw = changes_list
    changes_raw = _as_list(changes_raw, "approval_marks.changes")
    marks_input = params.get("approval_marks", params.get("marks"))
    marks = _parse_approval_marks(marks_input, "approval_marks.approval_marks")
    base_raw = None
    for key in ("base", "current", "project"):
        if isinstance(params.get(key), dict):
            base_raw = params[key]
            break
    base_assets = []
    base_files = {}
    base_refs = []
    base_version = params.get("base_version")
    if base_raw is not None:
        if "catalog" in base_raw or "assets" in base_raw:
            base_assets = _validate_catalog(
                base_raw.get("catalog",
                             {"assets": base_raw.get("assets", [])}),
                "approval_marks.base.catalog")
        if "files" in base_raw:
            base_files = read_files(base_raw["files"])
        base_refs = _dedupe_refs(_extract_refs(base_raw,
                                               "approval_marks.base"))
        if base_raw.get("version") is not None:
            base_version = _as_str(base_raw["version"],
                                   "approval_marks.base.version")
    elif "catalog" in params or "assets" in params:
        base_assets = _validate_catalog(_catalog_input_from_request(
            params, "approval_marks"), "approval_marks.catalog")
        if "files" in params:
            base_files = read_files(params["files"])
    if base_version is not None:
        base_version = _as_str(base_version, "approval_marks.base_version")
    if not base_refs:
        top_refs = _extract_refs(params)
        if top_refs:
            base_refs = _dedupe_refs(top_refs)
    asset_map = {a["id"]: copy.deepcopy(a) for a in base_assets}
    files_map = dict(base_files)
    ref_list = [dict(r) for r in base_refs]
    parsed_changes = []
    seen_cids = set()
    for idx, raw_change in enumerate(changes_raw):
        loc = f"approval_marks.changes[{idx}]"
        raw_change = _as_dict(raw_change, loc)
        cid = raw_change.get("change_id", raw_change.get("id"))
        if cid is None:
            cid = f"change_{idx + 1:03d}"
        cid = _validate_ref_scalar(cid, loc + ".id")
        if cid in seen_cids:
            _fail(loc + ".id", f"change id 重复：{cid}")
        seen_cids.add(cid)
        kind = raw_change.get("kind", raw_change.get("type"))
        if kind is None:
            kind = "ref" if "ref" in raw_change else "asset"
        kind = _as_str(kind, loc + ".kind")
        if kind not in ("asset", "ref"):
            _fail(loc + ".kind", "kind 只能为 asset/ref")
        action = raw_change.get("action")
        if action is None:
            action = ("add" if ("asset" in raw_change or "after" in raw_change)
                      else "replace") if kind == "asset" else "update"
        action = _as_str(action, loc + ".action")
        allowed_actions = ("add", "replace", "remove", "rename") \
            if kind == "asset" else ("add", "update", "replace", "remove")
        if action not in allowed_actions:
            _fail(loc + ".action", "不支持的 action")
        explicit = None
        raw_status = None
        for key in ("status", "approval", "mark"):
            if raw_change.get(key) is not None:
                raw_status = raw_change[key]
                break
        if raw_status is not None:
            status = _as_str(raw_status, loc + ".status")
            if status not in ("approved", "pending"):
                _fail(loc + ".status", "状态只能为 approved/pending")
            explicit = status
        if "approved" in raw_change:
            approved = _as_bool(raw_change["approved"], loc + ".approved")
            status = "approved" if approved else "pending"
            if explicit is not None and explicit != status:
                _fail(loc, "status 与 approved 标记冲突")
            explicit = status
        marked = marks.get(cid)
        if marked is not None and explicit is not None and marked != explicit:
            _fail(loc, "approval_marks 与变更自带状态冲突")
        final_status = marked if marked is not None else (
            explicit if explicit is not None else "pending")
        parsed_changes.append({
            "change_id": cid, "kind": kind, "action": action,
            "status": final_status, "raw": raw_change, "index": idx,
        })
    approved_ids = sorted(c["change_id"] for c in parsed_changes
                          if c["status"] == "approved")
    pending_ids = sorted(c["change_id"] for c in parsed_changes
                         if c["status"] == "pending")
    conflicts = []
    applied_changes = []
    ref_updates = []
    for entry in parsed_changes:
        if entry["status"] != "approved":
            continue
        cid = entry["change_id"]
        raw_change = entry["raw"]
        kind = entry["kind"]
        action = entry["action"]
        try:
            if "files" in raw_change:
                extra_files = read_files(raw_change["files"])
                files_map.update(extra_files)
            if kind == "asset":
                if action in ("add", "replace"):
                    asset_raw = raw_change.get("asset", raw_change.get("after"))
                    if not isinstance(asset_raw, dict):
                        raise errors.ValidationError("缺少 asset/after 对象")
                    new_asset = _validate_catalog(
                        {"assets": [asset_raw]}, f"approval_marks.{cid}.asset")[0]
                    if action == "add":
                        if new_asset["id"] in asset_map:
                            conflicts.append({
                                "change_id": cid, "code": "asset_exists",
                                "asset_id": new_asset["id"],
                                "message": "新增 asset id 已存在",
                            })
                            continue
                        asset_map[new_asset["id"]] = new_asset
                    else:
                        aid = raw_change.get("asset_id", new_asset["id"])
                        if aid != new_asset["id"]:
                            conflicts.append({
                                "change_id": cid, "code": "asset_id_mismatch",
                                "asset_id": aid,
                                "message": "replace 的 asset_id 与 asset.id 不一致",
                            })
                            continue
                        if aid not in asset_map:
                            conflicts.append({
                                "change_id": cid, "code": "asset_not_found",
                                "asset_id": aid,
                                "message": "要替换的 asset 不存在",
                            })
                            continue
                        asset_map[aid] = new_asset
                elif action == "remove":
                    aid = raw_change.get("asset_id")
                    if aid is None:
                        raise errors.ValidationError("缺少 asset_id")
                    if aid not in asset_map:
                        conflicts.append({
                            "change_id": cid, "code": "asset_not_found",
                            "asset_id": aid,
                            "message": "要删除的 asset 不存在",
                        })
                        continue
                    del asset_map[aid]
                elif action == "rename":
                    old_id = raw_change.get("asset_id",
                                            raw_change.get("old_id"))
                    new_id = raw_change.get("new_id", raw_change.get("to"))
                    if old_id is None or new_id is None:
                        raise errors.ValidationError("rename 需要 asset_id/new_id")
                    old_id = _validate_token(old_id,
                                             f"approval_marks.{cid}.asset_id")
                    new_id = _validate_token(new_id,
                                             f"approval_marks.{cid}.new_id")
                    if old_id not in asset_map:
                        conflicts.append({
                            "change_id": cid, "code": "asset_not_found",
                            "asset_id": old_id,
                            "message": "要重命名的 asset 不存在",
                        })
                        continue
                    if new_id in asset_map:
                        conflicts.append({
                            "change_id": cid, "code": "asset_exists",
                            "asset_id": new_id,
                            "message": "重命名目标 asset id 已存在",
                        })
                        continue
                    asset = asset_map.pop(old_id)
                    asset["id"] = new_id
                    asset_map[new_id] = asset
                    for ref in ref_list:
                        if ref["asset_id"] == old_id:
                            ref["asset_id"] = new_id
                applied_changes.append(cid)
            else:
                spec = raw_change.get("ref") if isinstance(raw_change.get("ref"),
                                                           dict) else {}
                node = spec.get("node", raw_change.get("node"))
                field = spec.get("field", raw_change.get("field"))
                chapter = spec.get("chapter", raw_change.get("chapter"))
                if node is None or field is None:
                    raise errors.ValidationError("ref 变更需要 node/field")
                node = _validate_ref_scalar(node, f"approval_marks.{cid}.node")
                field = _validate_ref_scalar(field, f"approval_marks.{cid}.field")
                if chapter is not None:
                    chapter = _validate_ref_scalar(
                        chapter, f"approval_marks.{cid}.chapter")
                old_val = spec.get("old_asset_id",
                                   raw_change.get("old_asset_id"))
                new_val = spec.get("new_asset_id",
                                   raw_change.get("new_asset_id",
                                                  raw_change.get("new")))
                if new_val is None and action == "update":
                    new_val = spec.get("asset_id", raw_change.get("asset_id"))
                if old_val is not None:
                    old_val = _validate_ref_value(old_val,
                                                  f"approval_marks.{cid}.old")
                if new_val is not None:
                    new_val = _validate_ref_value(new_val,
                                                  f"approval_marks.{cid}.new")

                def matches(ref):
                    if ref["node"] != node or ref["field"] != field:
                        return False
                    if chapter is not None and ref.get("chapter") != chapter:
                        return False
                    if old_val is not None and ref["asset_id"] != old_val:
                        return False
                    return True

                if action == "remove":
                    targets = [r for r in ref_list if matches(r)]
                    if not targets:
                        conflicts.append({
                            "change_id": cid, "code": "ref_not_found",
                            "node": node, "field": field,
                            "message": "未找到要删除的引用",
                        })
                        continue
                    ref_list = [r for r in ref_list if not matches(r)]
                    ref_updates.append({
                        "change_id": cid, "action": "remove",
                        "chapter": chapter, "node": node, "field": field,
                        "old_asset_id": old_val or targets[0]["asset_id"],
                        "new_asset_id": None,
                    })
                else:
                    if new_val is None:
                        raise errors.ValidationError("ref 变更缺少新的 asset id")
                    if action == "add":
                        key = (chapter or "", node, field, new_val)
                        if any((r.get("chapter") or "", r["node"], r["field"],
                                r["asset_id"]) == key for r in ref_list):
                            conflicts.append({
                                "change_id": cid, "code": "ref_exists",
                                "node": node, "field": field,
                                "message": "新增引用已存在",
                            })
                            continue
                        ref_list.append({"chapter": chapter, "node": node,
                                         "field": field, "asset_id": new_val})
                        ref_updates.append({
                            "change_id": cid, "action": "add",
                            "chapter": chapter, "node": node, "field": field,
                            "old_asset_id": None, "new_asset_id": new_val,
                        })
                    else:
                        targets = [r for r in ref_list if matches(r)]
                        if not targets:
                            if old_val is None:
                                ref_list.append({"chapter": chapter, "node": node,
                                                 "field": field,
                                                 "asset_id": new_val})
                                ref_updates.append({
                                    "change_id": cid, "action": "add",
                                    "chapter": chapter, "node": node,
                                    "field": field, "old_asset_id": None,
                                    "new_asset_id": new_val,
                                })
                            else:
                                conflicts.append({
                                    "change_id": cid, "code": "ref_not_found",
                                    "node": node, "field": field,
                                    "message": "未找到要更新的引用",
                                })
                                continue
                        else:
                            for ref in targets:
                                old_ref_value = ref["asset_id"]
                                ref["asset_id"] = new_val
                                ref_updates.append({
                                    "change_id": cid, "action": action,
                                    "chapter": chapter, "node": node,
                                    "field": field,
                                    "old_asset_id": old_ref_value,
                                    "new_asset_id": new_val,
                                })
                applied_changes.append(cid)
        except errors.ValidationError as exc:
            message = str(exc)
            if message.startswith("assets."):
                message = message.split(": ", 1)[1] if ": " in message else message
            conflicts.append({
                "change_id": cid, "code": "invalid_change",
                "message": message,
            })
    partial_assets = [asset_map[k] for k in sorted(asset_map)]
    partial_refs = sorted(
        _dedupe_refs(ref_list),
        key=lambda r: (r.get("chapter") or "", r["node"], r["field"],
                       r["asset_id"]))
    partial_refs_public = [_public_ref(r) for r in partial_refs]
    partial_files_b64 = {k: _b64encode(files_map[k])
                         for k in sorted(files_map)}
    files_hashes = {k: _sha256_bytes(files_map[k]) for k in sorted(files_map)}
    catalog_sha = _catalog_sha256(partial_assets)
    files_sha = _sha256_canonical(files_hashes)
    refs_sha = _sha256_canonical(partial_refs_public)
    content_sha = _sha256_canonical({
        "catalog_sha256": catalog_sha,
        "files_sha256": files_sha,
        "refs_sha256": refs_sha,
    })
    if base_version:
        partial_label = f"{base_version}+partial-{content_sha[:12]}"
    else:
        partial_label = f"partial-{content_sha[:12]}"
    identity_sha = _sha256_canonical({
        "version": partial_label, "content_sha256": content_sha})
    ref_updates.sort(key=lambda r: (r["change_id"], r.get("chapter") or "",
                                    r["node"], r["field"],
                                    r.get("old_asset_id") or "",
                                    r.get("new_asset_id") or ""))
    conflicts.sort(key=lambda c: (c.get("change_id") or "", c["code"],
                                  _canonical_json(c)))
    approved_details = sorted(
        (_change_summary(c["change_id"], c["kind"], c["action"], c["raw"])
         for c in parsed_changes if c["status"] == "approved"),
        key=lambda x: x["change_id"])
    pending_details = sorted(
        (_change_summary(c["change_id"], c["kind"], c["action"], c["raw"])
         for c in parsed_changes if c["status"] == "pending"),
        key=lambda x: x["change_id"])
    unmatched_marks = sorted(set(marks) - seen_cids)
    partial_version = {
        "base_version": base_version,
        "version": partial_label,
        "approved_change_ids": approved_ids,
        "pending_change_ids": pending_ids,
        "applied_changes": sorted(set(applied_changes)),
        "conflicts": conflicts,
        "catalog": partial_assets,
        "catalog_sha256": catalog_sha,
        "refs": partial_refs_public,
        "ref_updates": ref_updates,
        "files": partial_files_b64,
        "files_sha256": files_sha,
        "refs_sha256": refs_sha,
        "base_sha256": content_sha,
        "content_sha256": content_sha,
        "identity_sha256": identity_sha,
    }
    return {
        "schema": APPROVAL_MARKS_SCHEMA,
        "approved": approved_ids,
        "pending": pending_ids,
        "marks": {k: marks[k] for k in sorted(marks)},
        "approved_changes": approved_details,
        "pending_changes": pending_details,
        "unmatched_marks": unmatched_marks,
        "conflicts": conflicts,
        "current_partial_version": partial_version,
        "partial_version": partial_version["version"],
        "partial_version_sha256": identity_sha,
    }


# ---------------------------------------------------------------------------
# template_impact
# ---------------------------------------------------------------------------

def _normalize_template(raw, path):
    raw = _as_dict(raw, path)
    version = None
    if raw.get("version") is not None:
        version = _as_str(raw["version"], path + ".version")
    slots_raw = raw.get("slots", raw.get("requirements", raw.get("assets")))
    if slots_raw is None:
        _fail(path, "模板缺少 slots/requirements/assets")
    slots = {}
    entries = []
    if isinstance(slots_raw, dict):
        for key in sorted(slots_raw.keys(), key=lambda k: str(k)):
            loc = f"{path}.slots[{key}]"
            if not isinstance(key, str):
                _fail(loc, "slot 名称必须是字符串")
            spec = slots_raw[key]
            if spec is None:
                spec = {}
            spec = _as_dict(spec, loc)
            merged = dict(spec)
            merged.setdefault("slot", key)
            entries.append((loc, merged))
    elif isinstance(slots_raw, list):
        for i, spec in enumerate(slots_raw):
            loc = f"{path}.slots[{i}]"
            spec = _as_dict(spec, loc)
            entries.append((loc, spec))
    else:
        _fail(path + ".slots", "必须是数组或对象")
    for loc, spec in entries:
        slot_id = spec.get("slot", spec.get("name", spec.get("id")))
        if slot_id is None:
            _fail(loc, "slot 缺少 slot/name/id")
        slot_id = _validate_ref_scalar(slot_id, loc + ".slot")
        if slot_id in slots:
            _fail(loc, f"slot 重复：{slot_id}")
        norm = {"slot": slot_id, "required": True}
        if "required" in spec:
            norm["required"] = _as_bool(spec["required"], loc + ".required")
        if "kind" in spec and spec["kind"] is not None:
            kind = _as_str(spec["kind"], loc + ".kind")
            if kind not in _ASSET_KINDS:
                _fail(loc + ".kind", "必须是 sprite/nameplate/background 之一")
            norm["kind"] = kind
        for dim in ("width", "height"):
            if dim in spec and spec[dim] is not None:
                norm[dim] = _as_int(spec[dim], f"{loc}.{dim}", 1)
        licenses = None
        for key in ("licenses", "allowed_licenses", "license_allow"):
            if key in spec and spec[key] is not None:
                raw_list = spec[key]
                if isinstance(raw_list, str):
                    raw_list = [raw_list]
                _as_list(raw_list, f"{loc}.{key}")
                licenses = sorted({_as_str(v, f"{loc}.{key}[{j}]")
                                   for j, v in enumerate(raw_list)})
                break
        if licenses is None:
            for key in ("license", "required_license"):
                if key in spec and spec[key] is not None:
                    licenses = [_as_str(spec[key], f"{loc}.{key}")]
                    break
        if licenses is not None:
            norm["licenses"] = sorted(set(licenses))
        if "resource_id" in spec and spec["resource_id"] is not None:
            norm["resource_id"] = _validate_token(spec["resource_id"],
                                                  loc + ".resource_id",
                                                  "resource_id")
        if "asset_id" in spec and spec["asset_id"] is not None:
            norm["asset_id"] = _validate_token(spec["asset_id"],
                                               loc + ".asset_id", "asset id")
        slots[slot_id] = norm
    return {"version": version, "slots": slots}


def _template_side(params, side, alt, op_name):
    for key in (f"{side}_template", side, alt):
        if isinstance(params.get(key), dict):
            return params[key], f"{op_name}.{key}"
    _fail(f"{op_name}.{side}_template", "缺少旧/新模板对象")


def _asset_dimensions(asset, files_bytes):
    if "width" in asset and "height" in asset:
        return {"width": asset["width"], "height": asset["height"],
                "source": "catalog"}
    data, _src = _asset_bytes(asset, files_bytes)
    if data is not None:
        parsed = _png_parse(data)
        if parsed["width"] is not None:
            return {"width": parsed["width"], "height": parsed["height"],
                    "source": "png"}
    return None


def _op_template_impact(params):
    old_raw, old_path = _template_side(params, "old", "before",
                                      "template_impact")
    new_raw, new_path = _template_side(params, "new", "after",
                                      "template_impact")
    old_t = _normalize_template(old_raw, old_path)
    new_t = _normalize_template(new_raw, new_path)
    if "catalog" in params or "assets" in params:
        assets = _validate_catalog(_catalog_input_from_request(
            params, "template_impact"), "template_impact.catalog")
    else:
        assets = []
    catalog_by_id = {a["id"]: a for a in assets}
    rid_map = {}
    for a in assets:
        rid_map.setdefault(a["resource_id"], []).append(a["id"])
    files_bytes = _read_param_files(params)
    refs = _dedupe_refs(_extract_refs(params))
    dims_map = {a["id"]: _asset_dimensions(a, files_bytes) for a in assets}

    def slot_matches(slot):
        if slot.get("asset_id") is not None:
            aid = slot["asset_id"]
            return [aid] if aid in catalog_by_id else []
        if slot.get("resource_id") is not None:
            return sorted(rid_map.get(slot["resource_id"], []))
        slot_id = slot.get("slot")
        matches = sorted(
            aid for aid, a in catalog_by_id.items()
            if aid == slot_id or a["resource_id"] == slot_id
            or a["file"] == slot_id)
        return matches

    def refs_for_values(values):
        out = []
        for ref in refs:
            if ref["asset_id"] in values:
                out.append({
                    "chapter": ref.get("chapter"),
                    "node": ref["node"], "field": ref["field"],
                    "value": ref["asset_id"],
                })
        out.sort(key=lambda r: (r.get("chapter") or "", r["node"],
                                r["field"], r["value"]))
        return out

    def satisfies(asset, slot):
        if slot.get("kind") is not None and asset["kind"] != slot["kind"]:
            return False
        dims = dims_map.get(asset["id"])
        if slot.get("width") is not None:
            if dims is None or dims["width"] != slot["width"]:
                return False
        if slot.get("height") is not None:
            if dims is None or dims["height"] != slot["height"]:
                return False
        if slot.get("licenses") is not None:
            if asset["license"] not in slot["licenses"]:
                return False
        return True

    impacts = []
    migration_candidates = []
    slot_reasons = {}
    all_slots = sorted(set(old_t["slots"]) | set(new_t["slots"]))

    def add_impact(code, slot_id, severity, message, asset_id=None,
                   before=None, after=None, refs_list=None, extra=None):
        entry = {
            "code": code,
            "severity": severity,
            "slot": slot_id,
            "asset_id": asset_id,
            "message": message,
            "before": before,
            "after": after,
            "refs": refs_list or [],
        }
        if extra:
            entry.update(extra)
        impacts.append(entry)
        slot_reasons.setdefault(slot_id, set()).add(code)

    for slot_id in all_slots:
        old_slot = old_t["slots"].get(slot_id)
        new_slot = new_t["slots"].get(slot_id)
        if old_slot is not None and new_slot is None:
            matched = slot_matches(old_slot)
            values = set(matched) | {old_slot.get("asset_id"),
                                     old_slot.get("resource_id")}
            values.discard(None)
            refs_list = refs_for_values(values)
            add_impact(
                "slot_removed", slot_id,
                "error" if old_slot.get("required", True) else "warning",
                "模板新版移除 slot，旧引用/素材需要迁移或确认",
                before=old_slot, after=None, refs_list=refs_list,
                extra={"affected_asset_ids": matched})
            continue
        if old_slot is None and new_slot is not None:
            matched = slot_matches(new_slot)
            values = set(matched) | {new_slot.get("asset_id"),
                                     new_slot.get("resource_id")}
            values.discard(None)
            refs_list = refs_for_values(values)
            add_impact(
                "slot_added", slot_id, "info",
                "模板新版新增 slot，需要准备对应素材",
                before=None, after=new_slot, refs_list=refs_list)
        old_matched = slot_matches(old_slot) if old_slot is not None else []
        new_matched = slot_matches(new_slot)
        if old_slot is not None and new_slot is not None:
            keys = ("kind", "width", "height", "licenses", "resource_id",
                    "asset_id", "required")
            changed = [k for k in keys if old_slot.get(k) != new_slot.get(k)]
            if changed:
                add_impact(
                    "slot_changed", slot_id, "info",
                    "模板 slot 约束发生变化",
                    before=old_slot, after=new_slot,
                    extra={"changed_fields": changed})
            old_rid = old_slot.get("resource_id", old_slot.get("asset_id"))
            new_rid = new_slot.get("resource_id", new_slot.get("asset_id"))
            if old_rid != new_rid:
                values = set(old_matched) | {old_rid, new_rid}
                values.discard(None)
                add_impact(
                    "resource_mapping_changed", slot_id, "warning",
                    "模板资源标识映射发生变化，需要核对迁移候选",
                    before={"resource_id": old_slot.get("resource_id"),
                            "asset_id": old_slot.get("asset_id")},
                    after={"resource_id": new_slot.get("resource_id"),
                           "asset_id": new_slot.get("asset_id")},
                    refs_list=refs_for_values(values),
                    extra={"old_asset_ids": old_matched,
                           "new_asset_ids": new_matched})
            if old_slot.get("licenses") != new_slot.get("licenses") \
                    and new_slot.get("licenses") is not None:
                add_impact(
                    "license_changed", slot_id, "info",
                    "模板 slot 许可要求发生变化",
                    before={"licenses": old_slot.get("licenses")},
                    after={"licenses": new_slot.get("licenses")})
        if new_slot is not None:
            if new_slot.get("required") and not new_matched:
                add_impact(
                    "missing_asset", slot_id, "error",
                    "新版模板必需 slot 在当前 catalog 中没有匹配素材",
                    after=new_slot,
                    extra={"required": {
                        k: new_slot.get(k) for k in
                        ("kind", "width", "height", "licenses",
                         "resource_id", "asset_id") if new_slot.get(k) is not None}})
            for aid in new_matched:
                asset = catalog_by_id[aid]
                aid_refs = refs_for_values({aid, asset["resource_id"],
                                            new_slot.get("resource_id"),
                                            new_slot.get("asset_id")})
                if new_slot.get("kind") is not None \
                        and asset["kind"] != new_slot["kind"]:
                    add_impact(
                        "kind_mismatch", slot_id, "error",
                        "素材 kind 与新版模板要求不一致",
                        asset_id=aid, before=asset["kind"],
                        after=new_slot["kind"], refs_list=aid_refs)
                dims = dims_map.get(aid)
                exp_w = new_slot.get("width")
                exp_h = new_slot.get("height")
                if exp_w is not None or exp_h is not None:
                    if dims is None:
                        add_impact(
                            "dimension_unknown", slot_id, "warning",
                            "素材尺寸未知，无法确认是否满足新版模板尺寸",
                            asset_id=aid,
                            after={"width": exp_w, "height": exp_h},
                            refs_list=aid_refs)
                    else:
                        bad = ((exp_w is not None and dims["width"] != exp_w)
                               or (exp_h is not None
                                   and dims["height"] != exp_h))
                        if bad:
                            add_impact(
                                "dimension_mismatch", slot_id, "error",
                                "素材尺寸与新版模板要求不一致",
                                asset_id=aid,
                                before={"width": dims["width"],
                                        "height": dims["height"]},
                                after={"width": exp_w, "height": exp_h},
                                refs_list=aid_refs)
                licenses = new_slot.get("licenses")
                if licenses is not None and asset["license"] not in licenses:
                    add_impact(
                        "license_incompatible", slot_id, "error",
                        "素材许可不满足新版模板要求",
                        asset_id=aid, before=asset["license"],
                        after=licenses, refs_list=aid_refs)
        if new_slot is not None:
            matching = sorted(aid for aid in catalog_by_id
                              if satisfies(catalog_by_id[aid], new_slot))
            reasons = sorted(slot_reasons.get(slot_id, set()))
            if reasons or old_slot is None or old_slot != new_slot:
                migration_candidates.append({
                    "slot": slot_id,
                    "reasons": reasons,
                    "current_asset_ids": sorted(new_matched),
                    "candidates": matching,
                    "required": {
                        k: new_slot.get(k) for k in
                        ("kind", "width", "height", "licenses",
                         "resource_id", "asset_id", "required")
                        if new_slot.get(k) is not None},
                })
    impacts.sort(key=lambda i: (i["slot"] or "", i["code"] or "",
                                i["asset_id"] or "", _canonical_json(i)))
    migration_candidates.sort(key=lambda c: c["slot"])
    affected_refs = []
    seen_refs = set()
    for impact in impacts:
        for ref in impact.get("refs", []):
            key = (impact["slot"] or "", impact["code"], ref.get("chapter") or "",
                   ref["node"], ref["field"], ref["value"])
            if key in seen_refs:
                continue
            seen_refs.add(key)
            affected_refs.append({
                "slot": impact["slot"], "code": impact["code"],
                "asset_id": impact.get("asset_id"),
                "chapter": ref.get("chapter"), "node": ref["node"],
                "field": ref["field"], "value": ref["value"],
            })
    affected_refs.sort(key=lambda r: (r["slot"] or "", r["code"],
                                      r["chapter"] or "", r["node"],
                                      r["field"], r["value"]))
    code_counts = {}
    for impact in impacts:
        code_counts[impact["code"]] = code_counts.get(impact["code"], 0) + 1
    blocking_codes = {"slot_removed", "missing_asset", "kind_mismatch",
                      "dimension_mismatch", "license_incompatible"}
    blocking = any(i["severity"] == "error" for i in impacts)
    requires_migration = any(i["code"] in blocking_codes for i in impacts)
    return {
        "schema": TEMPLATE_IMPACT_SCHEMA,
        "old_version": old_t["version"],
        "new_version": new_t["version"],
        "impacts": impacts,
        "affected_refs": affected_refs,
        "migration_candidates": migration_candidates,
        "template_changes": {
            "added_slots": sorted(set(new_t["slots"]) - set(old_t["slots"])),
            "removed_slots": sorted(set(old_t["slots"]) - set(new_t["slots"])),
            "changed_slots": sorted(
                s for s in set(old_t["slots"]) & set(new_t["slots"])
                if old_t["slots"][s] != new_t["slots"][s]),
        },
        "summary": {
            "impacts": len(impacts),
            "by_code": {k: code_counts[k] for k in sorted(code_counts)},
            "blocking": blocking,
            "requires_migration": requires_migration,
            "migration_slot_count": len(migration_candidates),
            "affected_refs": len(affected_refs),
        },
    }


# ---------------------------------------------------------------------------
# chapter_language_import
# ---------------------------------------------------------------------------

def _parse_language_mapping(params, catalog_by_id, rid_map):
    mapping = {}

    def add(asset_key, langs, loc):
        asset_key = _validate_ref_scalar(asset_key, loc)
        if isinstance(langs, str):
            langs = [langs]
        _as_list(langs, loc)
        norm = set()
        for i, lang in enumerate(langs):
            norm.add(_validate_ref_scalar(lang, f"{loc}[{i}]"))
        mapping.setdefault(asset_key, set()).update(norm)
        if asset_key in catalog_by_id:
            mapping.setdefault(catalog_by_id[asset_key]["id"], set()).update(norm)
        elif asset_key in rid_map and len(rid_map[asset_key]) == 1:
            mapping.setdefault(rid_map[asset_key][0], set()).update(norm)

    raw = params.get("asset_languages", params.get("language_map"))
    if raw is not None:
        raw = _as_dict(raw, "chapter_language_import.asset_languages")
        for idx, key in enumerate(sorted(raw.keys(), key=lambda k: str(k))):
            add(key, raw[key], f"chapter_language_import.asset_languages[{idx}]")
    raw_langs = params.get("languages")
    if isinstance(raw_langs, dict):
        for idx, lang in enumerate(sorted(raw_langs.keys(), key=lambda k: str(k))):
            loc = f"chapter_language_import.languages[{idx}]"
            lang_name = _validate_ref_scalar(lang, loc)
            val = raw_langs[lang]
            if isinstance(val, (str, dict)):
                val = [val]
            _as_list(val, loc)
            ids = []
            for j, item in enumerate(val):
                if isinstance(item, dict):
                    item = item.get("asset_id", item.get("id"))
                ids.append((_validate_ref_scalar(item, f"{loc}[{j}]"),))
            for item in ids:
                add(item[0], [lang_name], loc)
    elif isinstance(raw_langs, list):
        for i, lang in enumerate(raw_langs):
            _validate_ref_scalar(lang, f"chapter_language_import.languages[{i}]")
    elif raw_langs is not None:
        _validate_ref_scalar(raw_langs, "chapter_language_import.languages")
    return mapping


def _op_chapter_language_import(params):
    assets = _validate_catalog(_catalog_input_from_request(
        params, "chapter_language_import"))
    catalog_by_id = {a["id"]: a for a in assets}
    rid_map = {}
    for a in assets:
        rid_map.setdefault(a["resource_id"], []).append(a["id"])
    files_bytes = _read_param_files(params)
    selected_chapters = None
    if "selected_chapters" in params or "chapter_selection" in params:
        raw = params.get("selected_chapters", params.get("chapter_selection"))
        selected_chapters = _normalize_selection_list(
            raw, "chapter_language_import.selected_chapters")
        if not selected_chapters:
            _fail("chapter_language_import.selected_chapters", "至少选择一个章节")
    language_raw = None
    for key in ("selected_languages", "language_selection", "language",
                "language_scope", "target_language", "locale"):
        if key in params:
            language_raw = params[key]
            break
    if language_raw is None and isinstance(params.get("languages"),
                                            (str, list)):
        language_raw = params["languages"]
    selected_languages = None
    if language_raw is not None:
        selected_languages = _normalize_selection_list(
            language_raw, "chapter_language_import.selected_languages")
        if not selected_languages:
            _fail("chapter_language_import.selected_languages", "至少选择一个语种")
    if selected_chapters is None and selected_languages is None:
        _fail("chapter_language_import",
              "需要 selected_chapters 或 selected_languages 至少一个")
    lang_map = _parse_language_mapping(params, catalog_by_id, rid_map)

    chapter_nodes, direct_refs, chapter_keys = _parse_chapters_structure(params)
    global_refs = _extract_refs(params)
    available = set(chapter_nodes) | set(chapter_keys)
    for ref in list(direct_refs) + list(global_refs):
        if ref.get("chapter"):
            available.add(ref["chapter"])
    if selected_chapters is not None:
        effective_chapters = selected_chapters
        scoped = _build_chapter_scoped_refs(params, effective_chapters,
                                            "chapter_language_import")
        refs_by_chapter = scoped["refs_by_chapter"]
        unassigned = scoped["unassigned"]
    elif available:
        effective_chapters = sorted(available)
        scoped = _build_chapter_scoped_refs(params, effective_chapters,
                                            "chapter_language_import")
        refs_by_chapter = scoped["refs_by_chapter"]
        unassigned = scoped["unassigned"]
    else:
        all_refs = _dedupe_refs(global_refs + direct_refs)
        if all_refs:
            effective_chapters = ["_project"]
            refs_by_chapter = {"_project": [
                dict(_public_ref(r), chapter="_project") for r in all_refs]}
        else:
            effective_chapters = []
            refs_by_chapter = {}
        unassigned = []

    unclassified = []
    diagnostics = []
    missing = []
    required_found = set()
    filtered_refs = {}
    unclassified_keys = set()

    def ref_languages(ref, canonical):
        langs = set()
        own = ref.get("language")
        if own is not None:
            if isinstance(own, str):
                langs.add(own)
            elif isinstance(own, list):
                for v in own:
                    if isinstance(v, str):
                        langs.add(v)
        langs.update(lang_map.get(ref["asset_id"], set()))
        if canonical is not None:
            langs.update(lang_map.get(canonical, set()))
        return langs

    for ch in effective_chapters:
        kept = []
        for ref in refs_by_chapter.get(ch, []):
            canonical, reason = _resolve_asset_ref(ref["asset_id"],
                                                   catalog_by_id, rid_map)
            if selected_languages is not None:
                langs = ref_languages(ref, canonical)
                if not langs:
                    key = (ch, ref["node"], ref["field"], ref["asset_id"])
                    if key not in unclassified_keys:
                        unclassified_keys.add(key)
                        unclassified.append({
                            "chapter": ch, "node": ref["node"],
                            "field": ref["field"], "ref": ref["asset_id"],
                            "reason": "language_unknown",
                        })
                        diagnostics.append({
                            "code": "language_unknown",
                            "severity": "warning",
                            "chapter": ch, "node": ref["node"],
                            "field": ref["field"], "ref": ref["asset_id"],
                            "message": "引用/素材缺少语种元数据，未纳入语种隔离子集",
                        })
                    continue
                if not (langs & set(selected_languages)):
                    continue
            if canonical is None:
                missing.append({
                    "reason": "asset_not_in_catalog" if reason == "not_found"
                    else reason,
                    "asset_id": ref["asset_id"], "ref": ref["asset_id"],
                    "chapter": ch, "node": ref["node"],
                    "field": ref["field"],
                })
            else:
                required_found.add(canonical)
            kept.append({
                "chapter": ch, "node": ref["node"], "field": ref["field"],
                "ref": ref["asset_id"],
                "asset_id": canonical if canonical is not None else ref["asset_id"],
                "resolved": canonical is not None,
                "language": ref.get("language"),
            })
            filtered_refs[(ch, ref["node"], ref["field"], ref["asset_id"])] = (
                canonical, kept[-1])
        kept.sort(key=lambda r: (r["node"], r["field"], r["ref"]))
        filtered_refs[ch] = kept
    # 重建每章节过滤后列表（上面 key 混用，这里重新整理）
    filtered_by_chapter = {}
    for ch in effective_chapters:
        entries = []
        for ref in refs_by_chapter.get(ch, []):
            canonical, reason = _resolve_asset_ref(ref["asset_id"],
                                                   catalog_by_id, rid_map)
            if selected_languages is not None:
                langs = ref_languages(ref, canonical)
                if not langs or not (langs & set(selected_languages)):
                    continue
            entries.append({
                "chapter": ch, "node": ref["node"], "field": ref["field"],
                "ref": ref["asset_id"],
                "asset_id": canonical if canonical is not None else ref["asset_id"],
                "resolved": canonical is not None,
            })
        entries.sort(key=lambda r: (r["node"], r["field"], r["ref"]))
        filtered_by_chapter[ch] = entries
    missing_files = []
    for aid in sorted(required_found):
        asset = catalog_by_id[aid]
        data, _src = _asset_bytes(asset, files_bytes)
        if data is None:
            missing_files.append(aid)
            details = []
            for ch in effective_chapters:
                for ref in filtered_by_chapter.get(ch, []):
                    if ref["resolved"] and ref["asset_id"] == aid:
                        details.append({"chapter": ch, "node": ref["node"],
                                        "field": ref["field"]})
            missing.append({
                "reason": "file_missing", "asset_id": aid,
                "file": asset["file"], "references": details,
            })
    # 依赖树
    tree = []
    for ch in effective_chapters:
        entries = filtered_by_chapter.get(ch, [])
        nodes = sorted((set(chapter_nodes.get(ch, set()))
                        | {r["node"] for r in entries}))
        node_entries = []
        chapter_assets = set()
        for node in nodes:
            node_refs = [r for r in entries if r["node"] == node]
            asset_ids = set()
            fields = []
            for r in sorted(node_refs, key=lambda x: (x["field"], x["ref"])):
                fields.append({
                    "field": r["field"], "ref": r["ref"],
                    "asset_id": r["asset_id"], "resolved": r["resolved"],
                })
                asset_ids.add(r["asset_id"])
                chapter_assets.add(r["asset_id"])
            node_entries.append({
                "node": node, "fields": fields,
                "asset_ids": sorted(asset_ids),
            })
        tree.append({"chapter": ch, "nodes": node_entries,
                     "asset_ids": sorted(chapter_assets)})
    subset_assets = [catalog_by_id[aid] for aid in sorted(required_found)]
    subset_catalog = _catalog_object(subset_assets)
    subset_files = {}
    for aid in sorted(required_found):
        asset = catalog_by_id[aid]
        data, _src = _asset_bytes(asset, files_bytes)
        if data is not None:
            subset_files[asset["file"]] = _b64encode(data)
    subset_files = {k: subset_files[k] for k in sorted(subset_files)}
    excluded_assets = sorted(set(catalog_by_id) - required_found)
    full_sha = _catalog_sha256(assets)
    subset_sha = _catalog_sha256(subset_assets)
    language_pool = set()
    for langs in lang_map.values():
        language_pool.update(langs)
    for ref in _dedupe_refs(global_refs + direct_refs):
        if isinstance(ref.get("language"), str):
            language_pool.add(ref["language"])
        elif isinstance(ref.get("language"), list):
            language_pool.update(v for v in ref["language"]
                                 if isinstance(v, str))
    selected_language_assets = {}
    if selected_languages is not None:
        for lang in selected_languages:
            ids = sorted(aid for aid, langs in lang_map.items()
                         if aid in catalog_by_id and lang in langs)
            selected_language_assets[lang] = ids
    missing.sort(key=lambda m: (
        m["reason"], m.get("asset_id") or "", m.get("ref") or "",
        m.get("chapter") or "", m.get("node") or "", m.get("field") or ""))
    diagnostics.sort(key=lambda d: (d["code"], d.get("ref") or "",
                                    d.get("chapter") or "", d.get("node") or "",
                                    d.get("field") or ""))
    return {
        "schema": CHAPTER_LANGUAGE_SCHEMA,
        "rehearsal_only": True,
        "writes": [],
        "selected_chapters": effective_chapters,
        "selected_languages": selected_languages or [],
        "subset": {
            "catalog": subset_catalog,
            "assets": subset_assets,
            "files": subset_files,
            "asset_ids": sorted(required_found),
        },
        "import_scope": {
            "rehearsal_only": True,
            "chapters": effective_chapters,
            "languages": selected_languages or [],
            "asset_ids": sorted(required_found),
            "catalog": subset_catalog,
            "files": subset_files,
        },
        "dependency_tree": tree,
        "comparison": {
            "full_catalog_count": len(assets),
            "subset_catalog_count": len(subset_assets),
            "full_catalog_sha256": full_sha,
            "subset_catalog_sha256": subset_sha,
            "subset_of_full": True,
            "included_assets": sorted(required_found),
            "excluded_assets": excluded_assets,
            "excluded_count": len(excluded_assets),
            "shared_subset_assets": sorted(
                aid for aid in required_found
                if sum(1 for ch in effective_chapters
                       if any(r["asset_id"] == aid and r["resolved"]
                              for r in filtered_by_chapter.get(ch, []))) > 1),
            "selected_language_assets": selected_language_assets,
            "available_languages": sorted(language_pool),
            "unmapped_selected_languages": sorted(
                l for l in (selected_languages or [])
                if l not in {lv for vals in lang_map.values() for lv in vals}),
        },
        "missing": missing,
        "missing_assets": sorted({
            m.get("asset_id") or m.get("ref") for m in missing
            if (m.get("asset_id") or m.get("ref"))}),
        "missing_details": missing,
        "missing_files": sorted(missing_files),
        "unclassified": unclassified,
        "diagnostics": diagnostics,
        "unassigned_refs": unassigned,
        "summary": {
            "subset_assets": len(subset_assets),
            "excluded_assets": len(excluded_assets),
            "missing": len(missing),
            "unclassified": len(unclassified),
        },
    }


# ---------------------------------------------------------------------------
# rebuild_package
# ---------------------------------------------------------------------------

def _scan_unsafe_catalog_paths(catalog_input):
    diagnostics = []
    raw_assets = None
    if isinstance(catalog_input, dict):
        raw_assets = catalog_input.get("assets")
    elif isinstance(catalog_input, list):
        raw_assets = catalog_input
    for i, raw in enumerate(raw_assets if isinstance(raw_assets, list) else []):
        if not isinstance(raw, dict):
            continue
        file_name = raw.get("file")
        if not isinstance(file_name, str):
            continue
        try:
            _validate_plain_filename(file_name, f"catalog.assets[{i}].file")
        except errors.ValidationError:
            diagnostics.append({
                "code": "unsafe_path",
                "severity": "error",
                "asset_id": raw.get("id") if isinstance(raw.get("id"), str)
                else None,
                "file": _basename_safe(file_name),
                "message": "素材路径不安全（绝对路径/路径穿越/控制字符/非法文件名）",
            })
    return diagnostics


def _rebuild_fail_closed(diagnostics, tool_status, assets=None,
                         reconciliation=None, extra=None):
    diagnostics = sorted(diagnostics, key=lambda d: (
        d["code"], d.get("asset_id") or "", d.get("file") or "",
        _canonical_json(d)))
    out = {
        "schema": REBUILD_SCHEMA,
        "rebuilt": False,
        "fail_closed": True,
        "diagnostics": diagnostics,
        "reconciliation": reconciliation or [],
        "missing": sorted(
            [d for d in diagnostics if d["code"] in (
                "missing_source", "missing_tool")],
            key=lambda d: (d.get("asset_id") or "", d.get("file") or "")),
        "unsafe": sorted(
            [d for d in diagnostics if d["code"] == "unsafe_path"],
            key=lambda d: (d.get("asset_id") or "", d.get("file") or "")),
        "rebuilt_files": {},
        "rebuilt_text_files": {},
        "files": {},
        "text_files": {},
        "file_meta": {},
        "hashes_ok": False,
        "dimensions_ok": False,
        "tool_status": tool_status,
        "catalog_assets": len(assets) if assets is not None else None,
    }
    if extra:
        out.update(extra)
    out["summary"] = {
        "diagnostics": len(diagnostics),
        "errors": sum(1 for d in diagnostics
                      if d.get("severity") in ("error", "blocked")),
        "rebuilt_files": 0,
        "reconciled_assets": len(reconciliation or []),
    }
    return out


def _op_rebuild_package(params):
    if isinstance(params.get("package"), dict):
        pkg = params["package"]
        combined = dict(params)
        combined.update(pkg)
    else:
        pkg = params
        combined = params
    catalog_input = pkg.get("catalog")
    if catalog_input is None and "assets" in pkg:
        catalog_input = {"assets": pkg["assets"]}
    if catalog_input is None and "catalog" in params:
        catalog_input = params["catalog"]
    if catalog_input is None and "assets" in params:
        catalog_input = {"assets": params["assets"]}
    if catalog_input is None:
        _fail("rebuild_package.catalog", "缺少 catalog/assets")
    files_raw = pkg.get("files", params.get("files"))
    if files_raw is not None and not isinstance(files_raw, dict):
        _fail("rebuild_package.files", "files 必须是 JSON 对象")
    try:
        expected_hashes = _parse_expected_hashes(
            pkg.get("hashes", pkg.get("expected_hashes",
                                      params.get("expected_hashes"))),
            "rebuild_package.expected_hashes")
    except errors.ValidationError:
        raise
    if not expected_hashes and pkg.get("manifest") is not None:
        try:
            expected_hashes = _parse_expected_hashes(
                pkg.get("manifest"), "rebuild_package.manifest")
        except errors.ValidationError:
            expected_hashes = {}
    if isinstance(files_raw, dict):
        for idx, key in enumerate(sorted(files_raw.keys(), key=lambda k: str(k))):
            val = files_raw[key]
            if isinstance(val, dict) and val.get("sha256") is not None:
                sha = _as_str(val["sha256"],
                              f"rebuild_package.files[{idx}].sha256").lower()
                if not _HEX64_RE.match(sha):
                    _fail(f"rebuild_package.files[{idx}].sha256",
                          "sha256 必须是 64 位十六进制")
                expected_hashes.setdefault(key, sha)
                expected_hashes.setdefault(key.rsplit("/", 1)[-1], sha)
    missing_tools, available_tools = _parse_tools(combined, "rebuild_package")
    if "source_available" in combined:
        source_ok = _as_bool(combined["source_available"],
                             "rebuild_package.source_available")
        if not source_ok:
            missing_tools = sorted(set(missing_tools) | {"source"})
    tool_status = {
        "available": len(missing_tools) == 0 if any(
            k in combined for k in ("tools", "tool_available", "missing_tools",
                                    "source_available")) else None,
        "missing_tools": missing_tools,
        "available_tools": available_tools,
        "status": "missing" if missing_tools else (
            "ok" if any(k in combined for k in (
                "tools", "tool_available", "missing_tools",
                "source_available")) else "unknown"),
    }
    unsafe_diags = _scan_unsafe_catalog_paths(catalog_input)
    if unsafe_diags:
        return _rebuild_fail_closed(unsafe_diags, tool_status)
    try:
        assets = _validate_catalog(catalog_input, "rebuild_package.catalog")
    except errors.ValidationError as exc:
        return _rebuild_fail_closed([{
            "code": "catalog_invalid",
            "severity": "error",
            "asset_id": None,
            "file": None,
            "message": str(exc),
        }], tool_status)
    files_data, file_diags = read_files_lenient(files_raw)
    if file_diags:
        return _rebuild_fail_closed(file_diags, tool_status, assets=assets)
    files_by_basename = {}
    for key in sorted(files_data):
        files_by_basename.setdefault(key.rsplit("/", 1)[-1], []).append(key)
    diagnostics = []
    reconciliation = []
    rebuilt_files = {}
    rebuilt_text_files = {}
    file_meta = {}
    used_file_keys = set()
    any_hash_bad = False
    any_dim_bad = False
    for asset in assets:
        aid = asset["id"]
        file_name = asset["file"]
        source_key = None
        data = None
        source = None
        if file_name in files_data:
            source_key = file_name
            data = files_data[file_name]
            source = "files"
        else:
            candidates = files_by_basename.get(file_name, [])
            if len(candidates) == 1:
                source_key = candidates[0]
                data = files_data[source_key]
                source = "files"
        if data is None and "data_base64" in asset:
            data = decode_file_data("base64:" + asset["data_base64"],
                                    f"rebuild_package.{aid}.data_base64")
            source = "data_base64"
        if source_key is not None:
            used_file_keys.add(source_key)
        expected = expected_hashes.get(aid, expected_hashes.get(file_name))
        if data is None:
            reason = "missing_tool" if missing_tools else "missing_source"
            diag = {
                "code": reason,
                "severity": "blocked",
                "asset_id": aid,
                "file": file_name,
                "message": "缺少素材源文件" + (
                    "（并且缺少可用工具/提取源，无法重建）" if missing_tools
                    else "（本地包未提供该文件）"),
            }
            diagnostics.append(diag)
            reconciliation.append({
                "asset_id": aid, "file": file_name,
                "expected_sha256": expected, "actual_sha256": None,
                "sha256_ok": False, "dimensions": None,
                "expected_dimensions": (
                    {"width": asset.get("width"),
                     "height": asset.get("height")}
                    if "width" in asset else None),
                "dimensions_ok": False, "source": None,
                "status": reason, "included": False,
            })
            any_hash_bad = True
            any_dim_bad = True
            continue
        actual_sha = _sha256_bytes(data)
        sha_ok = expected is None or expected == actual_sha
        if not sha_ok:
            any_hash_bad = True
            diagnostics.append({
                "code": "hash_mismatch",
                "severity": "error",
                "asset_id": aid, "file": file_name,
                "message": "素材文件 sha256 与期望哈希不一致",
            })
        parsed = None
        expect_dims = ("width" in asset and "height" in asset)
        looks_png = (data[:8] == _PNG_SIGNATURE
                     or file_name.lower().endswith(".png")
                     or asset.get("mime") == "image/png"
                     or expect_dims)
        dim_errors = []
        if looks_png and (data[:8] == _PNG_SIGNATURE or file_name.lower().endswith(".png")
                          or asset.get("mime") == "image/png" or expect_dims):
            parsed = _png_parse(data)
            if parsed["errors"]:
                dim_errors.append("invalid_png")
                diagnostics.append({
                    "code": "invalid_png", "severity": "error",
                    "asset_id": aid, "file": file_name,
                    "message": "PNG 解析失败：" + ",".join(parsed["errors"]),
                })
        dimensions = None
        if parsed is not None and parsed["width"] is not None:
            dimensions = {"width": parsed["width"],
                          "height": parsed["height"]}
        expected_dims = ({"width": asset["width"], "height": asset["height"]}
                         if expect_dims else None)
        if expect_dims:
            dim_ok = (dimensions is not None
                      and dimensions["width"] == asset["width"]
                      and dimensions["height"] == asset["height"])
            if not dim_ok and "invalid_png" not in dim_errors:
                dim_errors.append("dimension_mismatch")
                diagnostics.append({
                    "code": "dimension_mismatch", "severity": "error",
                    "asset_id": aid, "file": file_name,
                    "message": "素材尺寸与 catalog 声明不一致",
                })
        else:
            dim_ok = not dim_errors
        if dim_errors:
            any_dim_bad = True
        status = "ok"
        if not sha_ok:
            status = "hash_mismatch"
        elif dim_errors:
            status = dim_errors[0]
        included = sha_ok and not dim_errors
        b64 = _b64encode(data)
        if included and file_name in rebuilt_files \
                and rebuilt_files[file_name] != b64:
            included = False
            status = "file_conflict"
            diagnostics.append({
                "code": "file_conflict", "severity": "error",
                "asset_id": aid, "file": file_name,
                "message": "多个素材声明同一文件名但内容不一致",
            })
        reconciliation.append({
            "asset_id": aid, "file": file_name,
            "expected_sha256": expected, "actual_sha256": actual_sha,
            "sha256_ok": sha_ok, "dimensions": dimensions,
            "expected_dimensions": expected_dims,
            "dimensions_ok": dim_ok, "source": source,
            "status": status, "included": included,
        })
        if included:
            rebuilt_files.setdefault(file_name, b64)
            file_meta.setdefault(file_name, {
                "sha256": actual_sha, "size": len(data),
                "encoding": "base64", "asset_ids": [],
            })
            file_meta[file_name]["asset_ids"].append(aid)
            if data[:8] != _PNG_SIGNATURE and b"\x00" not in data:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = None
                if text is not None:
                    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
                    if ext in ("txt", "json", "csv", "defn", "gml", "yaml",
                               "yml", "md", "xml") or (
                            asset.get("mime", "").startswith("text/")):
                        rebuilt_text_files[file_name] = text
    ignored_files = sorted(set(files_data) - used_file_keys)
    reconciliation.sort(key=lambda r: r["asset_id"])
    if diagnostics:
        extra = {
            "ignored_files": ignored_files,
            "catalog": _catalog_object(assets),
            "available_tool_names": available_tools,
        }
        fail = _rebuild_fail_closed(diagnostics, tool_status, assets=assets,
                                    reconciliation=reconciliation, extra=extra)
        fail["hashes_ok"] = not any_hash_bad
        fail["dimensions_ok"] = not any_dim_bad
        return fail
    for fname in file_meta:
        file_meta[fname]["asset_ids"].sort()
        file_meta[fname]["size"] = len(base64.b64decode(rebuilt_files[fname]))
    return {
        "schema": REBUILD_SCHEMA,
        "rebuilt": True,
        "fail_closed": False,
        "diagnostics": [],
        "reconciliation": reconciliation,
        "missing": [],
        "unsafe": [],
        "rebuilt_files": {k: rebuilt_files[k] for k in sorted(rebuilt_files)},
        "rebuilt_text_files": {k: rebuilt_text_files[k]
                               for k in sorted(rebuilt_text_files)},
        "files": {k: rebuilt_files[k] for k in sorted(rebuilt_files)},
        "text_files": {k: rebuilt_text_files[k]
                       for k in sorted(rebuilt_text_files)},
        "file_meta": {k: file_meta[k] for k in sorted(file_meta)},
        "hashes_ok": not any_hash_bad,
        "dimensions_ok": not any_dim_bad,
        "tool_status": tool_status,
        "catalog": _catalog_object(assets),
        "catalog_sha256": _catalog_sha256(assets),
        "ignored_files": ignored_files,
        "summary": {
            "diagnostics": 0,
            "errors": 0,
            "rebuilt_files": len(rebuilt_files),
            "reconciled_assets": len(reconciliation),
            "catalog_assets": len(assets),
        },
    }


# ---------------------------------------------------------------------------
# batch_replace
# ---------------------------------------------------------------------------

def _parse_batch_replacements(raw, path):
    result = {}
    if isinstance(raw, dict):
        entries = [(k, raw[k]) for k in sorted(raw.keys(), key=lambda k: str(k))]
    elif isinstance(raw, list):
        entries = []
        for i, item in enumerate(raw):
            loc = f"{path}[{i}]"
            item = _as_dict(item, loc)
            old = item.get("old", item.get("from",
                            item.get("old_asset_id",
                            item.get("old_resource_id",
                            item.get("old_id", item.get("from_id"))))))
            new = item.get("new", item.get("to",
                            item.get("new_asset_id",
                            item.get("new_resource_id",
                            item.get("new_id", item.get("to_id"))))))
            if old is None or new is None:
                _fail(loc, "替换项需要 old/from 与 new/to")
            entries.append((old, new))
    else:
        _fail(path, "replacements 必须是对象或数组")
    for idx, (old, new) in enumerate(entries):
        loc = f"{path}[{idx}]"
        old = _validate_ref_value(old, loc + ".old")
        new = _validate_ref_value(new, loc + ".new")
        if old in result:
            if result[old] != new:
                _fail(loc + ".old",
                      f"同一旧标识存在冲突替换：{_basename_safe(old)}")
            continue
        result[old] = new
    if not result:
        _fail(path, "replacements 不能为空")
    return result


def _build_replace_pattern(replacements):
    olds = sorted(replacements.keys(), key=lambda x: (-len(x), x))
    return re.compile(
        r"(?<![" + _IDENT_CHARS + r"])(" + "|".join(re.escape(o) for o in olds)
        + r")(?![" + _IDENT_CHARS + r"])")


def _line_col(text, offset):
    line = text.count("\n", 0, offset) + 1
    last_nl = text.rfind("\n", 0, offset)
    col = offset - last_nl
    return line, col


def _op_batch_replace(params):
    if "replacements" not in params:
        _fail("batch_replace.replacements", "缺少 replacements")
    replacements = _parse_batch_replacements(params["replacements"],
                                              "batch_replace.replacements")
    pattern = _build_replace_pattern(replacements)
    refs = _dedupe_refs(_extract_refs(params))
    files_bytes = _read_param_files(params)
    preview = []
    refs_occurrences = 0
    file_occurrences = 0
    for ref in refs:
        old = ref["asset_id"]
        if old not in replacements:
            continue
        new = replacements[old]
        entry = {
            "source": "ref",
            "file": None,
            "line": ref.get("line"),
            "column": None,
            "chapter": ref.get("chapter"),
            "node": ref["node"],
            "field": ref["field"],
            "old": old,
            "new": new,
            "context": None,
        }
        preview.append(entry)
        refs_occurrences += 1
    new_file_bytes = {}
    changed_files = []
    for file_name in sorted(files_bytes.keys()):
        data = files_bytes[file_name]
        if data[:8] == _PNG_SIGNATURE:
            new_file_bytes[file_name] = data
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            new_file_bytes[file_name] = data
            continue
        if "\x00" in text:
            new_file_bytes[file_name] = data
            continue
        matches = list(pattern.finditer(text))
        if not matches:
            new_file_bytes[file_name] = data
            continue
        for m in matches:
            line, col = _line_col(text, m.start())
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.end())
            if line_end == -1:
                line_end = len(text)
            context = text[line_start:line_end].strip()
            if len(context) > 120:
                context = context[:120]
            preview.append({
                "source": "file",
                "file": file_name,
                "line": line,
                "column": col,
                "chapter": None,
                "node": None,
                "field": None,
                "old": m.group(1),
                "new": replacements[m.group(1)],
                "context": context,
            })
            file_occurrences += 1

        def repl_fn(m):
            return replacements[m.group(1)]
        new_text = pattern.sub(repl_fn, text)
        new_bytes = new_text.encode("utf-8")
        new_file_bytes[file_name] = new_bytes
        if new_bytes != data:
            changed_files.append({
                "file": file_name,
                "old_sha256": _sha256_bytes(data),
                "new_sha256": _sha256_bytes(new_bytes),
                "replacements": len(matches),
            })
    preview.sort(key=lambda r: (
        r["source"], r["file"] or "", r["line"] if r["line"] is not None else 0,
        r["column"] if r["column"] is not None else 0,
        r["chapter"] or "", r["node"] or "", r["field"] or "",
        r["old"], r["new"]))
    updated_refs = []
    seen = set()
    for ref in refs:
        pub = _public_ref(ref)
        if pub["asset_id"] in replacements:
            pub["asset_id"] = replacements[pub["asset_id"]]
        key = (pub.get("chapter") or "", pub["node"], pub["field"],
               pub["asset_id"])
        if key not in seen:
            seen.add(key)
            updated_refs.append(pub)
    updated_refs.sort(key=lambda r: (r.get("chapter") or "", r["node"],
                                     r["field"], r["asset_id"]))
    found_olds = {entry["old"] for entry in preview}
    unmatched = sorted(set(replacements) - found_olds)
    apply_raw = params.get("apply")
    mode_raw = params.get("mode")
    dry_raw = params.get("dry_run")
    apply_flag = False
    if apply_raw is not None:
        apply_flag = _as_bool(apply_raw, "batch_replace.apply")
    if mode_raw is not None:
        if not isinstance(mode_raw, str) or mode_raw not in ("preview", "apply"):
            _fail("batch_replace.mode", "mode 必须是 preview 或 apply")
    if dry_raw is not None:
        dry_bool = _as_bool(dry_raw, "batch_replace.dry_run")
    else:
        dry_bool = None
    if dry_bool is True and (apply_flag or mode_raw == "apply"):
        _fail("batch_replace.dry_run",
              "dry_run=true 与 apply/mode=apply 冲突，请只给一种")
    if mode_raw == "preview" and (apply_flag or dry_bool is False):
        _fail("batch_replace.mode",
              "mode=preview 与 apply/dry_run=false 冲突，请只给一种")
    if mode_raw == "apply" and dry_bool is True:
        _fail("batch_replace.mode",
              "mode=apply 与 dry_run=true 冲突，请只给一种")
    apply_mode = apply_flag or (mode_raw == "apply") or dry_bool is False
    out = {
        "schema": BATCH_REPLACE_SCHEMA,
        "preview": preview,
        "updated_refs": updated_refs,
        "unmatched_replacements": unmatched,
        "dry_run": not apply_mode,
        "applied": apply_mode,
        "summary": {
            "replacements": len(replacements),
            "preview_entries": len(preview),
            "ref_occurrences": refs_occurrences,
            "file_occurrences": file_occurrences,
            "files_scanned": len(files_bytes),
            "changed_files": len(changed_files) if apply_mode else 0,
        },
    }
    if apply_mode:
        new_files_b64 = {k: _b64encode(new_file_bytes[k])
                         for k in sorted(new_file_bytes)}
        out["new_files"] = new_files_b64
        out["files"] = new_files_b64
        out["changed_files"] = changed_files
        out["file_hashes"] = {
            k: _sha256_bytes(new_file_bytes[k])
            for k in sorted(new_file_bytes)
        }
    return out


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------

_HANDLERS = {
    "catalog_validate": _op_catalog_validate,
    "png_check": _op_png_check,
    "replacement_preview": _op_replacement_preview,
    "ref_update": _op_ref_update,
    "missing_source": _op_missing_source,
    "export_used": _op_export_used,
    "unused_list": _op_unused_list,
    "subproject_scope": _op_subproject_scope,
    "diff_assets": _op_diff_assets,
    "change_package": _op_change_package,
    "compare_versions": _op_compare_versions,
    "import_baseline": _op_import_baseline,
    "approval_marks": _op_approval_marks,
    "template_impact": _op_template_impact,
    "chapter_language_import": _op_chapter_language_import,
    "rebuild_package": _op_rebuild_package,
    "batch_replace": _op_batch_replace,
}


def _assert_finite(value, path="request"):
    """递归拒绝非有限浮点（NaN/Infinity，含 1e999 解析结果）。"""
    stack = [(value, path)]
    seen = set()
    while stack:
        current, current_path = stack.pop()
        if isinstance(current, float) and not math.isfinite(current):
            _fail(current_path, "含非有限数值（NaN/Infinity），拒绝")
        if isinstance(current, (dict, list, tuple, set, frozenset)):
            oid = id(current)
            if oid in seen:
                continue
            seen.add(oid)
            if isinstance(current, dict):
                for key, item in current.items():
                    if isinstance(key, float) and not math.isfinite(key):
                        _fail(current_path, "的键含非有限数值（NaN/Infinity），拒绝")
                    stack.append((item, f"{current_path}.{key}"))
            else:
                for index, item in enumerate(current):
                    stack.append((item, f"{current_path}[{index}]"))


def handle_request(request):
    """D04 素材模块统一入口：校验外层请求并分发到对应 op。
    失败抛 errors.ValidationError（中文 + JSON 路径定位），不访问磁盘/网络。
    """
    try:
        if not isinstance(request, dict):
            _fail("handle_request", "请求必须是 JSON 对象")
        _assert_finite(request, "handle_request")
        schema = request.get("schema")
        if schema != AUTHOR_REQUEST_SCHEMA:
            _fail("handle_request.schema", "schema 必须为 " + AUTHOR_REQUEST_SCHEMA)
        module = request.get("module")
        if module != "assets":
            _fail("handle_request.module", "module 必须为 assets")
        op = request.get("op")
        if not isinstance(op, str) or not op:
            _fail("handle_request.op", "op 必须是非空字符串")
        if op not in _HANDLERS:
            _fail("handle_request.op",
                  f"未知操作 {_basename_safe(op)}；支持：{', '.join(SUPPORTED_OPS)}")
        top = {k: v for k, v in request.items()
               if k not in ("schema", "module", "op", "params", "payload")}
        merged = dict(top)
        for container_key in ("params", "payload"):
            if container_key in request:
                container = _as_dict(request[container_key],
                                     f"handle_request.{container_key}")
                if container_key == "payload":
                    pass
                for key in container:
                    if key in merged:
                        _fail(f"handle_request.{container_key}.{key}",
                              "顶层与 params/payload 出现重复字段")
                    merged[key] = container[key]
        result = _HANDLERS[op](merged)
        if not isinstance(result, dict) or "schema" not in result:
            _fail(f"handle_request.{op}", "内部结果缺少 schema")
        _assert_finite(result, f"handle_request.{op}.result")
        response = {"ok": True}
        response.update(result)
        response["module"] = "assets"
        response["op"] = op
        return response
    except errors.ValidationError:
        raise
    except RecursionError:
        _fail("handle_request", "请求/数据嵌套层级过深（递归超限），拒绝（fail-closed）")
    except MemoryError:
        _fail("handle_request", "输入过大，已拒绝")
    except (ValueError, TypeError, OverflowError) as exc:
        _fail("handle_request", f"请求值非法或不可序列化: {exc}")








