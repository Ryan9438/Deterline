"""D04 创作流转纯函数模块（17 号）：本地化文本表、译文合并、术语/称呼、
备注分离、语种回退、修订对账、布局/字形/控制标记检查、预览集与往返验证。

纯 JSON 进 / JSON 出：无网络、无 IO、无写盘、无子进程；defn 文本/工程文本/
表格全部经请求参数传入。所有输出确定性（排序、无时间戳/随机、无本机路径）。

统一入口：``handle_request(request: dict) -> dict``。请求 envelope::

    {"schema": "deterline.author-request/v1",
     "module": "localization", "op": "...", ...}

成功返回 ``{"ok": true, "schema": <op schema>, "module": "localization",
"op": "...", ...}``；失败一律抛 ``errors.ValidationError``（中文可定位消息）。
"""

import copy
import difflib
import hashlib
import json
import math
import re
from collections import Counter, defaultdict, deque

from . import errors, storyline, visual
from .storyline import commands as storyline_commands

REQUEST_SCHEMA = "deterline.author-request/v1"
MODULE = "localization"

TEXT_TABLE_SCHEMA = "deterline.text-table/v1"
IMPORT_REPORT_SCHEMA = "deterline.translation-import/v1"
MERGE_REPORT_SCHEMA = "deterline.translation-merge/v1"
DIFF_EXPORT_SCHEMA = "deterline.text-diff/v1"
GLOSSARY_SCHEMA = "deterline.glossary-check/v1"
SOURCE_REFS_SCHEMA = "deterline.source-refs/v1"
NOTES_SPLIT_SCHEMA = "deterline.notes-split/v1"
NOTES_TABLE_SCHEMA = "deterline.notes-table/v1"
RUNTIME_LEAK_SCHEMA = "deterline.runtime-leak-check/v1"
FALLBACK_SCHEMA = "deterline.fallback-preview/v1"
REVISION_LEDGER_SCHEMA = "deterline.revision-ledger/v1"
LAYOUT_SCHEMA = "deterline.layout-check/v1"
FONT_SCHEMA = "deterline.font-check/v1"
MARKER_SCHEMA = "deterline.marker-check/v1"
PREVIEW_SET_SCHEMA = "deterline.preview-set/v1"
ASSET_DEMAND_SCHEMA = "deterline.asset-demand/v1"
ROUNDTRIP_SCHEMA = "deterline.roundtrip/v1"

OPS = (
    "export_table",
    "import_table",
    "merge_translation",
    "diff_export",
    "glossary_check",
    "source_refs",
    "split_notes",
    "separate_notes",
    "runtime_leak_check",
    "fallback_preview",
    "revision_ledger",
    "layout_check",
    "font_check",
    "marker_check",
    "preview_set",
    "asset_demand_report",
    "roundtrip",
)

FIELDS = ("prompt", "yes_text", "no_text")
DEFAULT_FALLBACK_LANG = "en"
PREVIEW_LANGS = ("zh", "en", "mixed")
PREVIEW_LANG_ALIASES = {"ascii": "en", "ascii_only": "en"}
LAYOUT_DEFAULT_WIDTH_ZH = 23
LAYOUT_DEFAULT_WIDTH_EN = 35
MAX_DEFN_BYTES = 512 * 1024
MAX_FILES = 64
MAX_REQUEST_BYTES = 4 * 1024 * 1024
MAX_RUNTIME_LEAK_ENTRIES = 4096
MAX_RUNTIME_LEAK_NOTES = 4096
MAX_RUNTIME_LEAK_COMPARISONS = 100000
STRUCTURAL_MARKERS = ("&", "/", "/%%", "\\C")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
LANG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
_ID_RE = re.compile(
    r"^(?:chapter:([^:]+):)?npc:([A-Za-z_][A-Za-z0-9_]*):"
    r"(prompt|yes_text|no_text)$")
_NOTES_UNSET = object()

# 每个 op 允许的顶层请求字段（除 envelope 的 schema/module/op）。
_ALLOWED_KEYS = {
    "export_table": frozenset({
        "defn_text", "files", "lang", "source_lang", "chapter",
    }),
    "import_table": frozenset({
        "defn_text", "files", "source_table", "base_table",
        "table", "translations", "lang", "chapter",
    }),
    "merge_translation": frozenset({
        "defn_text", "files", "source_table", "base_table",
        "table", "translations", "lang", "chapter",
    }),
    "diff_export": frozenset({
        "old_table", "new_table", "old_defn_text", "new_defn_text",
        "old", "new", "chapter", "lang", "include_unchanged",
    }),
    "glossary_check": frozenset({
        "glossary", "terms", "entries", "table", "translations",
        "defn_text", "files", "lang", "query", "queries",
    }),
    "source_refs": frozenset({
        "defn_text", "files", "entries", "table", "translations",
        "source_table", "query", "queries", "scope", "lang", "chapter",
    }),
    "split_notes": frozenset({
        "entries", "table", "translations", "lang",
    }),
    "separate_notes": frozenset({
        "entries", "table", "translations", "lang",
    }),
    "runtime_leak_check": frozenset({
        "runtime_entries", "entries", "texts", "table",
        "notes", "notes_table",
    }),
    "fallback_preview": frozenset({
        "defn_text", "files", "entries", "table", "source_table",
        "translations", "target_lang", "fallback_lang", "overrides",
        "lang", "chapter",
    }),
    "revision_ledger": frozenset({
        "old_defn_text", "new_defn_text", "old_table", "new_table",
        "old", "new", "ledger", "lang",
    }),
    "layout_check": frozenset({
        "defn_text", "files", "entries", "texts", "table", "translations",
        "source_table", "lang", "language", "font", "line_width",
        "glyph_chars", "mode", "chapter", "cjk",
    }),
    "font_check": frozenset({
        "defn_text", "files", "entries", "texts", "table", "translations",
        "source_table", "lang", "language", "font", "line_width",
        "glyph_chars", "mode", "chapter", "cjk",
    }),
    "marker_check": frozenset({
        "defn_text", "files", "entries", "pairs", "table", "translations",
        "lang", "chapter", "source", "target", "id",
    }),
    "preview_set": frozenset({
        "defn_text", "files", "entries", "table", "source_table",
        "translations", "langs", "fallback_lang", "overrides",
        "glyph_chars", "line_width", "chapter", "lang",
    }),
    "asset_demand_report": frozenset({
        "defn_text", "files", "entries", "table", "translations",
        "source_table", "font", "line_width", "glyph_chars",
        "fields", "field", "scenes", "scene", "langs", "lang",
        "chapter", "npc", "mode", "cjk",
    }),
    "roundtrip": frozenset({
        "defn_text", "files", "table", "translations", "entries",
        "lang", "chapter",
    }),
}
_ENVELOPE_KEYS = frozenset({"schema", "module", "op"})


# ---------------------------------------------------------------------------
# 通用校验与工具
# ---------------------------------------------------------------------------

def _canonical_json(value) -> str:
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise errors.ValidationError(
            f"输入不是可规范化的 JSON 数据: {exc}") from None


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_canonical(value) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _assert_finite_values(value, where: str = "request") -> None:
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


def _validate_lang(value, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise errors.ValidationError(f"{where} 必须是非空语言标识字符串")
    if not LANG_RE.fullmatch(value):
        raise errors.ValidationError(
            f"{where} 语言标识非法: {value!r}（须匹配 {LANG_RE.pattern}）")
    return value


def _optional_lang(value, where: str):
    if value is None:
        return None
    return _validate_lang(value, where)


def _validate_chapter_label(value, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise errors.ValidationError(f"{where} 必须是非空章节名字符串")
    if len(value) > 64:
        raise errors.ValidationError(f"{where} 章节名过长（上限 64 字符）")
    if any(ch in value for ch in ("/", "\\", ":", "~")) \
            or value in (".", "..") \
            or any(ord(ch) < 0x20 for ch in value):
        raise errors.ValidationError(
            f"{where} 章节名不得含路径分隔符/冒号/控制字符: {value!r}")
    return value


def _optional_chapter(value, where: str):
    if value is None:
        return None
    return _validate_chapter_label(value, where)


def _validate_hex64(value, where: str) -> str:
    if not isinstance(value, str) or not HEX64_RE.fullmatch(value):
        raise errors.ValidationError(
            f"{where} 必须是 64 位小写十六进制 sha256（收到 {value!r}）")
    return value


def _optional_hex64(value, where: str):
    if value is None:
        return None
    return _validate_hex64(value, where)


def _parse_id(eid, where: str) -> dict:
    if not isinstance(eid, str) or not eid:
        raise errors.ValidationError(
            f"{where}.id 必须是非空字符串（收到 {eid!r}）")
    m = _ID_RE.fullmatch(eid)
    if not m:
        raise errors.ValidationError(
            f"{where}.id 非法稳定 ID: {eid!r}（须匹配 npc:<id>:<field> 或 "
            "chapter:<章节>:npc:<id>:<field>，field ∈ prompt/yes_text/no_text）")
    chapter = m.group(1)
    if chapter is not None:
        _validate_chapter_label(chapter, f"{where}.id")
    return {"chapter": chapter, "npc": m.group(2), "field": m.group(3)}


def _id_info_optional(eid):
    if not isinstance(eid, str):
        return {"chapter": None, "npc": None, "field": None}
    m = _ID_RE.fullmatch(eid)
    if not m:
        return {"chapter": None, "npc": None, "field": None}
    return {"chapter": m.group(1), "npc": m.group(2), "field": m.group(3)}


def _make_entry_id(npc: str, field: str, chapter_prefix=None) -> str:
    if chapter_prefix is not None:
        return f"chapter:{chapter_prefix}:npc:{npc}:{field}"
    return f"npc:{npc}:{field}"


def _infer_lang_from_text(text: str, default: str = "en") -> str:
    if not isinstance(text, str):
        return default
    for ch in text:
        if ord(ch) > 127 and not ch.isspace():
            return "zh"
    return "en"


def _summary_text(text: str, limit: int = 24) -> str:
    visible = visual._text_strip_controls(text)
    visible = " ".join(visible.split())
    if len(visible) > limit:
        return visible[:limit] + "…"
    return visible


def _marks_from_text(text: str) -> list:
    tokens, _errors = visual._text_tokenize(text)
    return [
        {"offset": t["offset"], "sequence": t["sequence"], "kind": t["kind"]}
        for t in sorted(tokens, key=lambda x: (x["offset"], x["sequence"]))
    ]


def _snippet(text: str, offset: int, length: int = 0, radius: int = 8) -> dict:
    start = max(0, offset - radius)
    end = min(len(text), offset + length + radius)
    return {
        "before": text[start:offset],
        "mark": text[offset:offset + length],
        "after": text[offset + length:end],
        "text": text[start:end],
    }


def _find_occ(text: str, needle: str) -> list:
    if not isinstance(text, str) or not needle:
        return []
    out = []
    start = 0
    while True:
        idx = text.find(needle, start)
        if idx < 0:
            break
        out.append(idx)
        start = idx + 1
    return out


def _pick_one_payload(request: dict, keys, where: str, *, required=False):
    present = [k for k in keys if request.get(k) is not None]
    if len(present) > 1:
        raise errors.ValidationError(
            f"{where} 同时提供 {present}，请只给其中一个别名")
    if not present:
        if required:
            raise errors.ValidationError(
                f"{where} 缺少必要字段（需提供 {list(keys)} 之一）")
        return None, None
    key = present[0]
    return key, request[key]


def _payload_rows(payload, where: str):
    """接受表对象 ``{"entries": [...]}`` 或裸条目列表，返回 (rows, lang, meta)。"""
    if isinstance(payload, list):
        return payload, None, None
    if isinstance(payload, dict):
        if "entries" not in payload:
            raise errors.ValidationError(
                f"{where}.entries 缺失（表对象必须含 entries 列表）")
        rows = payload["entries"]
        if not isinstance(rows, list):
            raise errors.ValidationError(
                f"{where}.entries 必须是列表（收到 {type(rows).__name__}）")
        lang = _optional_lang(payload.get("lang"), f"{where}.lang")
        return rows, lang, payload
    raise errors.ValidationError(
        f"{where} 必须是表 JSON 对象或条目列表（收到 {type(payload).__name__}）")


def _table_patch_id(meta):
    if isinstance(meta, dict) and meta.get("patch_id") is not None:
        pid = meta.get("patch_id")
        if not isinstance(pid, str) or not pid:
            raise errors.ValidationError(f"{meta}.patch_id 必须是非空字符串")
        return pid
    return None


# ---------------------------------------------------------------------------
# v2 定义解析与文本表抽取
# ---------------------------------------------------------------------------

def _parse_defn_text(text, where: str) -> dict:
    if not isinstance(text, str):
        raise errors.ValidationError(f"{where} 必须是字符串")
    if not text.strip():
        raise errors.ValidationError(f"{where} 不能为空")
    nbytes = len(text.encode("utf-8"))
    if nbytes > MAX_DEFN_BYTES:
        raise errors.ValidationError(
            f"{where} {nbytes} 字节超过定义文本上限 {MAX_DEFN_BYTES} 字节"
            "（fail-closed 拒绝）")
    try:
        doc = storyline._read_definition_v2(text)
    except errors.ValidationError:
        raise
    except errors.DeterlineError as exc:
        raise errors.ValidationError(f"{where} 解析拒绝: {exc}") from None
    except Exception as exc:
        raise errors.ValidationError(f"{where} 解析拒绝: {exc}") from None
    return doc


def _normalize_files_payload(files, where: str):
    entries = []
    if isinstance(files, dict):
        for chapter, text in files.items():
            _validate_chapter_label(chapter, f"{where} 章节名")
            entries.append((chapter, text))
        entries.sort(key=lambda item: item[0])
    elif isinstance(files, list):
        seen = set()
        for idx, item in enumerate(files):
            item = _require_mapping(item, f"{where}[{idx}]")
            chapter = item.get("chapter")
            if chapter is None:
                raise errors.ValidationError(
                    f"{where}[{idx}].chapter 缺失")
            _validate_chapter_label(chapter, f"{where}[{idx}].chapter")
            if chapter in seen:
                raise errors.ValidationError(
                    f"{where}[{idx}].chapter 重复: {chapter!r}")
            seen.add(chapter)
            if "defn_text" not in item:
                raise errors.ValidationError(
                    f"{where}[{idx}].defn_text 缺失")
            entries.append((chapter, item["defn_text"]))
        entries.sort(key=lambda item: item[0])
    else:
        raise errors.ValidationError(
            f"{where} 必须是章节名→defn_text 映射或 {chapter, defn_text} 列表"
            f"（收到 {type(files).__name__}）")
    if not entries:
        raise errors.ValidationError(f"{where} 不能为空")
    if len(entries) > MAX_FILES:
        raise errors.ValidationError(
            f"{where} 章节数 {len(entries)} 超过上限 {MAX_FILES}")
    return entries


_DIRECT_SOURCE_KEYS = ("entries", "texts", "pairs", "source", "target",
                       "source_table")


def _reject_mixed_source_input(request: dict, where: str) -> None:
    """拒绝 defn_text/files 与直接来源键同时出现（多来源歧义 fail-closed）。"""
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    if not has_defn:
        return
    direct = [key for key in _DIRECT_SOURCE_KEYS
              if request.get(key) is not None]
    if direct:
        raise errors.ValidationError(
            f"{where}: 不能同时提供 defn_text/files 与 "
            f"{'/'.join(direct)} 直接来源；请只给一种")


def _load_source_bundle(request: dict, *, required: bool = True) -> list:
    """解析 defn_text 或 files，返回源描述列表（按章节名排序）。"""
    has_files = request.get("files") is not None
    has_defn = request.get("defn_text") is not None
    if has_files and has_defn:
        raise errors.ValidationError(
            "request 同时提供 files 与 defn_text，请只给其中一个")
    bundle = []
    if has_files:
        entries = _normalize_files_payload(request.get("files"), "request.files")
        for chapter, text in entries:
            doc = _parse_defn_text(text, f"request.files[{chapter!r}]")
            source_lang = "zh" if doc.get("cjk", False) else "en"
            bundle.append({
                "chapter": chapter,
                "doc": doc,
                "text": text,
                "sha256": _sha256_text(text),
                "source_lang": source_lang,
                "prefix": True,
            })
        return bundle
    if has_defn:
        chapter = _optional_chapter(request.get("chapter"), "request.chapter")
        doc = _parse_defn_text(request.get("defn_text"), "request.defn_text")
        source_lang = "zh" if doc.get("cjk", False) else "en"
        bundle.append({
            "chapter": chapter,
            "doc": doc,
            "text": request["defn_text"],
            "sha256": _sha256_text(request["defn_text"]),
            "source_lang": source_lang,
            "prefix": False,
        })
        return bundle
    if required:
        raise errors.ValidationError(
            "request 需要 defn_text 或 files（v2 定义文本）")
    return bundle


def _bundle_meta(bundle: list) -> dict:
    patch_ids = sorted({d["doc"]["patch_id"] for d in bundle})
    if len(patch_ids) == 1:
        patch_id = patch_ids[0]
    else:
        patch_id = "+".join(patch_ids)
    source_langs = sorted({d["source_lang"] for d in bundle})
    source_lang = source_langs[0] if len(source_langs) == 1 else "mixed"
    chapters = []
    for d in bundle:
        if d["chapter"] is not None and d["chapter"] not in chapters:
            chapters.append(d["chapter"])
    return {
        "patch_id": patch_id,
        "patch_ids": patch_ids,
        "source_lang": source_lang,
        "source_langs": source_langs,
        "chapters": chapters,
        "defn_sha256s": [d["sha256"] for d in bundle],
    }


def _extract_defn_entries(desc: dict) -> list:
    doc = desc["doc"]
    rooms = doc["rooms"]
    npcs = doc["npcs"]
    order = doc["order"]
    npc_order = []
    for ref in order:
        kind, _, oid = ref.partition(":")
        if kind == "npc":
            npc_order.append(oid)
    # 每个 npc 在 order 中的序号（仅 npc）
    pos = {nid: i for i, nid in enumerate(npc_order)}
    chapter = desc["chapter"]
    source_lang = desc["source_lang"]
    entries = []
    seq = 0
    for nid in npc_order:
        spec = npcs[nid]
        room_alias = spec["room"]
        room_name = rooms[room_alias]
        for field in FIELDS:
            text = spec.get(field)
            if field != "prompt" and not isinstance(text, str):
                continue
            eid = _make_entry_id(
                nid, field, chapter if desc["prefix"] else None)
            entry = {
                "id": eid,
                "npc": nid,
                "field": field,
                "chapter": chapter,
                "room": room_alias,
                "room_name": room_name,
                "scene": room_alias,
                "speaker": nid,
                "object": spec.get("object"),
                "order_index": pos[nid],
                "sequence": seq,
                "lang": None,
                "source_lang": source_lang,
                "marks": _marks_from_text(text),
                "source": text,
                "source_sha256": _sha256_text(text),
                "text": None,
                "context": None,
            }
            entries.append(entry)
            seq += 1
    for idx, entry in enumerate(entries):
        prev = entries[idx - 1] if idx > 0 else None
        nxt = entries[idx + 1] if idx + 1 < len(entries) else None
        entry["context"] = {
            "chapter": chapter,
            "room": entry["room"],
            "room_name": entry["room_name"],
            "npc": entry["npc"],
            "field": entry["field"],
            "order_index": entry["order_index"],
            "sequence": entry["sequence"],
            "prev_id": prev["id"] if prev else None,
            "prev_summary": _summary_text(prev["source"]) if prev else None,
            "next_id": nxt["id"] if nxt else None,
            "next_summary": _summary_text(nxt["source"]) if nxt else None,
        }
    return entries


def _attach_table_lang(entries: list, lang) -> list:
    out = []
    for entry in entries:
        item = copy.deepcopy(entry)
        item["lang"] = lang
        out.append(item)
    return out


_CONTEXT_POSITION_KEYS = (
    "chapter", "room", "room_name", "scene", "npc", "field",
    "order_index", "sequence", "prev_id", "next_id",
)


def _context_changed(old_ctx, new_ctx) -> bool:
    if not isinstance(old_ctx, dict) or not isinstance(new_ctx, dict):
        return False
    # 只比较位置/场景结构字段；相邻文本摘要变化（相邻行改写）不算 moved
    keys = [k for k in _CONTEXT_POSITION_KEYS if k in old_ctx and k in new_ctx]
    if not keys:
        keys = [k for k in old_ctx
                if k in new_ctx and k not in ("prev_summary", "next_summary")]
    for key in keys:
        if new_ctx.get(key) != old_ctx.get(key):
            return True
    return False


# ---------------------------------------------------------------------------
# 表条目标准化（源表/翻译表基础）
# ---------------------------------------------------------------------------

def _minimal_context(entry: dict, info: dict) -> dict:
    ctx = {}
    for key in ("chapter", "room", "room_name", "npc", "field",
                "order_index", "sequence", "prev_id", "next_id"):
        value = entry.get(key)
        if value is not None:
            ctx[key] = value
    if "room" in ctx and "room_name" in ctx:
        pass
    ctx.setdefault("chapter", entry.get("chapter", info.get("chapter")))
    ctx.setdefault("room", entry.get("room"))
    ctx.setdefault("room_name", entry.get("room_name"))
    ctx.setdefault("npc", entry.get("npc", info.get("npc")))
    ctx.setdefault("field", entry.get("field", info.get("field")))
    return ctx


def _normalize_table_entries(rows, where: str, *, require_source: bool = True,
                             default_lang=None, allow_empty_source=False):
    """把表 rows 规范化为条目（保留 text/source/context/marks 等）。"""
    default_lang = _optional_lang(default_lang, f"{where}.default_lang")
    out = []
    seen_ids = set()
    for idx, raw in enumerate(_require_list(rows, where)):
        item = _require_mapping(raw, f"{where}[{idx}]")
        eid = item.get("id")
        info = _parse_id(eid, f"{where}[{idx}]")
        if eid in seen_ids:
            raise errors.ValidationError(
                f"{where}[{idx}].id 重复: {eid!r}（表内稳定 ID 必须唯一）")
        seen_ids.add(eid)
        source = item.get("source")
        if source is None:
            if require_source:
                raise errors.ValidationError(
                    f"{where}[{idx}].source 缺失（源表条目需要 source 文本）")
        elif not isinstance(source, str):
            raise errors.ValidationError(
                f"{where}[{idx}].source 必须是字符串（收到 {type(source).__name__}）")
        elif not source and not allow_empty_source:
            raise errors.ValidationError(f"{where}[{idx}].source 不能为空")
        text = item.get("text")
        if text is not None and not isinstance(text, str):
            raise errors.ValidationError(
                f"{where}[{idx}].text 必须是字符串或 null（收到 {type(text).__name__}）")
        sha = _optional_hex64(item.get("source_sha256"),
                              f"{where}[{idx}].source_sha256")
        if source is not None:
            computed = _sha256_text(source)
            if sha is not None and sha != computed:
                raise errors.ValidationError(
                    f"{where}[{idx}].source_sha256 与 source 不一致"
                    f"（声明 {sha}，实算 {computed}）")
            sha = computed
        ctx = item.get("context")
        if ctx is not None and not isinstance(ctx, dict):
            raise errors.ValidationError(
                f"{where}[{idx}].context 必须是 JSON 对象或 null")
        lang = item.get("lang")
        if lang is not None:
            lang = _validate_lang(lang, f"{where}[{idx}].lang")
        if lang is None:
            lang = default_lang
        chapter = item.get("chapter")
        if chapter is not None:
            _validate_chapter_label(chapter, f"{where}[{idx}].chapter")
        else:
            chapter = info["chapter"]
        npc = item.get("npc") or info["npc"]
        field = item.get("field") or info["field"]
        room = item.get("room")
        if room is None and ctx is not None:
            room = ctx.get("room")
        room_name = item.get("room_name")
        if room_name is None and ctx is not None:
            room_name = ctx.get("room_name")
        marks = item.get("marks")
        if marks is not None:
            if not isinstance(marks, list):
                raise errors.ValidationError(
                    f"{where}[{idx}].marks 必须是列表或 null")
            # 以源文本同源重算，忽略外部可能过期的 marks
        computed_marks = _marks_from_text(source) if source is not None else []
        out.append({
            "id": eid,
            "npc": npc,
            "field": field,
            "chapter": chapter,
            "room": room,
            "room_name": room_name,
            "scene": item.get("scene", room),
            "speaker": item.get("speaker", npc),
            "object": item.get("object"),
            "order_index": item.get("order_index"),
            "sequence": item.get("sequence"),
            "lang": lang,
            "source": source,
            "source_sha256": sha,
            "text": text,
            "marks": computed_marks,
            "context": copy.deepcopy(ctx) if ctx is not None
            else _minimal_context(item, info),
            "source_lang": item.get("source_lang"),
        })
    return out


def _normalize_direct_entries(raw_entries, where: str, request_lang=None):
    """entries/texts 直接输入的检查条目规范化。"""
    out = []
    for idx, raw in enumerate(_require_list(raw_entries, where)):
        if isinstance(raw, str):
            raw = {"text": raw}
        item = _require_mapping(raw, f"{where}[{idx}]")
        eid = item.get("id")
        if eid is None:
            eid = f"node:{idx}"
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"{where}[{idx}].id 必须是非空字符串（收到 {eid!r}）")
        source = item.get("source")
        if source is not None and not isinstance(source, str):
            raise errors.ValidationError(
                f"{where}[{idx}].source 必须是字符串或 null")
        text = item.get("text")
        raw_alias = item.get("raw")
        if text is not None and not isinstance(text, str):
            raise errors.ValidationError(
                f"{where}[{idx}].text 必须是字符串或 null")
        if raw_alias is not None:
            if not isinstance(raw_alias, str):
                raise errors.ValidationError(
                    f"{where}[{idx}].raw 必须是字符串或 null")
            if text is None:
                text = raw_alias
        if source is None and text is None:
            raise errors.ValidationError(
                f"{where}[{idx}] 需要 text 或 source 字符串")
        lang = item.get("lang")
        if lang is None and item.get("language") is not None:
            lang = item.get("language")
        if lang is not None:
            lang = _validate_lang(lang, f"{where}[{idx}].lang")
        ctx = item.get("context")
        if ctx is not None and not isinstance(ctx, dict):
            raise errors.ValidationError(
                f"{where}[{idx}].context 必须是 JSON 对象或 null")
        chapter = item.get("chapter")
        if chapter is not None:
            _validate_chapter_label(chapter, f"{where}[{idx}].chapter")
        info = _id_info_optional(eid)
        if chapter is None:
            chapter = info["chapter"]
        npc = item.get("npc") or info["npc"]
        field = item.get("field") or info["field"]
        room = item.get("room", item.get("scene"))
        if room is None and ctx is not None:
            room = ctx.get("room")
        room_name = item.get("room_name")
        if room_name is None and ctx is not None:
            room_name = ctx.get("room_name")
        out.append({
            "id": eid,
            "npc": npc,
            "field": field,
            "chapter": chapter,
            "room": room,
            "room_name": room_name,
            "scene": item.get("scene", room),
            "lang": lang,
            "source": source,
            "source_sha256": _sha256_text(source) if source is not None else None,
            "text": text,
            "marks": _marks_from_text(source) if source is not None else [],
            "context": copy.deepcopy(ctx) if ctx is not None else None,
        })
    return out


def _normalize_multilang_rows(payload, where: str, default_lang=None):
    """把多语种译文（表对象/裸列表/语种→表映射）规范化为 rows 列表。

    返回 ``(rows, meta)``，row = {id, text, lang, index, raw}。
    """
    rows_out = []
    default_lang = _optional_lang(default_lang, f"{where}.default_lang")
    index = 0
    explicit_mapping = (isinstance(payload, dict)
                        and "entries" not in payload
                        and not isinstance(payload.get("entries"), list))
    if explicit_mapping:
        for lang_key, sub in sorted(payload.items()):
            if not isinstance(lang_key, str):
                raise errors.ValidationError(
                    f"{where} 语种键必须是字符串（收到 {lang_key!r}）")
            _validate_lang(lang_key, f"{where} 语种键")
            sub_rows, sub_lang, _meta = _payload_rows(
                sub, f"{where}.{lang_key}")
            if sub_lang is not None and sub_lang != lang_key:
                raise errors.ValidationError(
                    f"{where}.{lang_key}.lang={sub_lang!r} 与映射键不一致")
            for raw in sub_rows:
                item = _require_mapping(raw, f"{where}.{lang_key}[{index}]")
                eid = item.get("id")
                if not isinstance(eid, str) or not eid:
                    raise errors.ValidationError(
                        f"{where}.{lang_key}[{index}].id 必须是非空字符串")
                if "text" not in item:
                    raise errors.ValidationError(
                        f"{where}.{lang_key}[{index}].text 缺失")
                text = item["text"]
                if text is not None and not isinstance(text, str):
                    raise errors.ValidationError(
                        f"{where}.{lang_key}[{index}].text 必须是字符串或 null")
                row_lang = item.get("lang")
                if row_lang is not None:
                    row_lang = _validate_lang(
                        row_lang, f"{where}.{lang_key}[{index}].lang")
                    if row_lang != lang_key:
                        raise errors.ValidationError(
                            f"{where}.{lang_key}[{index}].lang={row_lang!r} "
                            "与映射键不一致")
                rows_out.append({
                    "id": eid, "text": text, "lang": lang_key,
                    "index": index,
                })
                index += 1
        return rows_out, {"mode": "mapping", "langs": sorted(payload)}
    rows, table_lang, meta = _payload_rows(payload, where)
    for idx, raw in enumerate(rows):
        item = _require_mapping(raw, f"{where}[{idx}]")
        eid = item.get("id")
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"{where}[{idx}].id 必须是非空字符串（收到 {eid!r}）")
        if "text" not in item:
            raise errors.ValidationError(
                f"{where}[{idx}].text 缺失（译文行需要 text 字段）")
        text = item["text"]
        if text is not None and not isinstance(text, str):
            raise errors.ValidationError(
                f"{where}[{idx}].text 必须是字符串或 null")
        row_lang = item.get("lang")
        if row_lang is not None:
            row_lang = _validate_lang(row_lang, f"{where}[{idx}].lang")
        lang = row_lang or table_lang or default_lang
        rows_out.append({
            "id": eid, "text": text, "lang": lang, "index": index,
        })
        index += 1
    return rows_out, {
        "mode": "table", "lang": table_lang,
        "patch_id": _table_patch_id(meta),
    }


def _translation_map_from_rows(rows, where: str):
    """rows → (id→{lang: text}, unknown duplicates error)。仅保留非空文本。"""
    out = defaultdict(dict)
    seen = {}
    for row in rows:
        eid = row["id"]
        lang = row["lang"]
        if lang is None:
            raise errors.ValidationError(
                f"{where}: 译文行 {eid!r} 缺少 lang 且无法从表推断目标语种")
        key = (eid, lang)
        text = row["text"]
        if text is None:
            text = ""
        if key in seen:
            raise errors.ValidationError(
                f"{where} 译文表重复行: id={eid!r}, lang={lang!r}"
                f"（首次在第 {seen[key]} 条，重复在第 {row['index']} 条；"
                "请合并为唯一行）")
        seen[key] = row["index"]
        if isinstance(text, str) and text.strip():
            out[eid][lang] = text
    return {eid: dict(langs) for eid, langs in sorted(out.items())}


def _load_source_rows_and_translations(request: dict, *, where: str):
    """供 fallback/preview/marker 使用的源条目 + 多语种译文映射。"""
    _reject_mixed_source_input(request, where)
    rows = None
    source_entries = []
    meta = {
        "patch_id": None, "source_lang": None,
        "source_langs": [], "chapters": [],
    }
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    trans_payload = None
    trans_key = None
    if has_defn:
        bundle = _load_source_bundle(request)
        bmeta = _bundle_meta(bundle)
        for desc in bundle:
            extracted = _extract_defn_entries(desc)
            for entry in extracted:
                entry["lang"] = None
            source_entries.extend(extracted)
        meta.update(bmeta)
        trans_key, trans_payload = _pick_one_payload(
            request, ("translations", "table"), where, required=False)
    elif request.get("entries") is not None:
        rows = _normalize_direct_entries(
            request.get("entries"), f"{where}.entries",
            request_lang=None)
        source_entries = []
        for row in rows:
            source = row["source"]
            if source is None:
                source = row["text"]
            if source is None:
                raise errors.ValidationError(
                    f"{where}.entries[{row['id']}] 缺少 source 文本")
            source_entries.append({
                "id": row["id"], "npc": row["npc"], "field": row["field"],
                "chapter": row["chapter"], "room": row["room"],
                "room_name": row["room_name"], "scene": row["scene"],
                "lang": None,
                "source_lang": _infer_lang_from_text(source),
                "marks": _marks_from_text(source),
                "source": source,
                "source_sha256": _sha256_text(source),
                "text": None,
                "context": copy.deepcopy(row["context"]),
                "source_notes": row.get("notes"),
            })
        meta["source_lang"] = sorted(
            {e["source_lang"] for e in source_entries})[0] \
            if source_entries else "en"
        meta["chapters"] = sorted(
            {e["chapter"] for e in source_entries if e["chapter"]})
        trans_key, trans_payload = _pick_one_payload(
            request, ("translations",), where, required=False)
        if trans_payload is None and request.get("table") is not None:
            trans_key, trans_payload = "table", request.get("table")
    elif request.get("source_table") is not None:
        payload = request.get("source_table")
        raw_rows, table_lang, tmeta = _payload_rows(
            payload, f"{where}.source_table")
        source_entries = _normalize_table_entries(
            raw_rows, f"{where}.source_table.entries",
            require_source=True, default_lang=table_lang)
        meta["patch_id"] = _table_patch_id(tmeta)
        langs = sorted({e.get("source_lang") or e["lang"]
                        for e in source_entries if e.get("lang")})
        meta["source_lang"] = langs[0] if len(langs) == 1 else (
            langs[0] if langs else "en")
        meta["chapters"] = sorted(
            {e["chapter"] for e in source_entries if e.get("chapter")})
        trans_key, trans_payload = _pick_one_payload(
            request, ("translations", "table"), where, required=False)
    elif request.get("table") is not None:
        payload = request.get("table")
        raw_rows, table_lang, tmeta = _payload_rows(
            payload, f"{where}.table")
        entries = _normalize_table_entries(
            raw_rows, f"{where}.table.entries",
            require_source=True, default_lang=table_lang)
        source_entries = entries
        meta["patch_id"] = _table_patch_id(tmeta)
        meta["source_lang"] = table_lang or "en"
        meta["chapters"] = sorted(
            {e["chapter"] for e in entries if e.get("chapter")})
    else:
        raise errors.ValidationError(
            f"{where} 需要 defn_text/files、entries、source_table 或 table"
            "（含 source 字段的源表）")
    if not source_entries:
        raise errors.ValidationError(f"{where}: 源条目为空，无法继续")
    # 源条目 ID 唯一
    seen = set()
    for idx, entry in enumerate(source_entries):
        if entry["id"] in seen:
            raise errors.ValidationError(
                f"{where}: 源条目稳定 ID 重复: {entry['id']!r}")
        seen.add(entry["id"])
        entry.setdefault("context", None)
        entry.setdefault("room", None)
        entry.setdefault("npc", None)
        entry.setdefault("field", None)
        entry.setdefault("chapter", None)
    trans_map = {}
    if trans_payload is not None:
        if trans_key == "table" and not has_defn \
                and request.get("source_table") is not None:
            pass
        rows, rmeta = _normalize_multilang_rows(
            trans_payload, f"{where}.{trans_key}",
            default_lang=request.get("lang"))
        trans_map = _translation_map_from_rows(
            rows, f"{where}.{trans_key}")
        if meta["patch_id"] is None:
            meta["patch_id"] = rmeta.get("patch_id")
    else:
        if trans_key == "table":
            pass
    return {
        "source_entries": source_entries,
        "trans_map": trans_map,
        "meta": meta,
    }


# ---------------------------------------------------------------------------
# export_table
# ---------------------------------------------------------------------------

def export_table(request: dict) -> dict:
    bundle = _load_source_bundle(request)
    meta = _bundle_meta(bundle)
    lang_override = _optional_lang(request.get("lang"), "request.lang")
    source_lang_override = _optional_lang(
        request.get("source_lang"), "request.source_lang")
    entries = []
    for desc in bundle:
        for entry in _extract_defn_entries(desc):
            if source_lang_override is not None:
                entry["source_lang"] = source_lang_override
            entries.append(entry)
    source_langs = sorted({e["source_lang"] for e in entries})
    source_lang = source_langs[0] if len(source_langs) == 1 else "mixed"
    if lang_override is not None:
        table_lang = lang_override
    elif len(source_langs) == 1:
        table_lang = source_langs[0]
    else:
        table_lang = "mixed"
    for entry in entries:
        if lang_override is not None or len(source_langs) == 1:
            entry["lang"] = table_lang
        else:
            entry["lang"] = entry["source_lang"]
    field_counts = Counter(e["field"] for e in entries)
    output = {
        "schema": TEXT_TABLE_SCHEMA,
        "lang": table_lang,
        "source_lang": source_lang,
        "patch_id": meta["patch_id"],
        "patch_ids": meta["patch_ids"],
        "chapters": meta["chapters"],
        "source_sha256": _sha256_canonical(meta["defn_sha256s"]),
        "entries": entries,
        "summary": {
            "entry_count": len(entries),
            "npc_count": len({e["npc"] for e in entries}),
            "chapter_count": len(meta["chapters"]),
            "marker_count": sum(len(e["marks"]) for e in entries),
            "by_field": {
                f: field_counts.get(f, 0) for f in FIELDS
            },
        },
    }
    return output


# ---------------------------------------------------------------------------
# import_table / merge_translation
# ---------------------------------------------------------------------------

def _import_core(request: dict, *, schema: str) -> dict:
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    source_table_payload = request.get("source_table")
    base_payload = request.get("base_table")
    if has_defn and source_table_payload is not None:
        raise errors.ValidationError(
            "request 同时提供 defn_text/files 与 source_table，请只给一个源")
    patch_id = None
    source_entries = []
    if has_defn:
        bundle = _load_source_bundle(request)
        bmeta = _bundle_meta(bundle)
        patch_id = bmeta["patch_id"]
        for desc in bundle:
            source_entries.extend(_extract_defn_entries(desc))
    elif source_table_payload is not None:
        rows, table_lang, meta = _payload_rows(
            source_table_payload, "request.source_table")
        source_entries = _normalize_table_entries(
            rows, "request.source_table.entries",
            require_source=True, default_lang=table_lang)
        patch_id = _table_patch_id(meta)
    elif base_payload is not None:
        rows, table_lang, meta = _payload_rows(base_payload, "request.base_table")
        source_entries = _normalize_table_entries(
            rows, "request.base_table.entries",
            require_source=True, default_lang=table_lang)
        patch_id = _table_patch_id(meta)
    else:
        raise errors.ValidationError(
            "request 需要 defn_text/files、source_table 或 base_table 作为源")
    source_map = {}
    for idx, entry in enumerate(source_entries):
        eid = entry["id"]
        if eid in source_map:
            raise errors.ValidationError(
                f"源条目稳定 ID 重复: {eid!r}（第 {idx} 条）")
        source_map[eid] = entry

    base_map = {}
    base_entries_meta = None
    if base_payload is not None:
        b_rows, b_lang, b_meta = _payload_rows(base_payload, "request.base_table")
        base_entries_meta = b_meta
        seen = set()
        for idx, raw in enumerate(b_rows):
            item = _require_mapping(raw, f"request.base_table.entries[{idx}]")
            eid = item.get("id")
            _parse_id(eid, f"request.base_table.entries[{idx}]")
            if eid in seen:
                raise errors.ValidationError(
                    f"request.base_table.entries[{idx}].id 重复: {eid!r}")
            seen.add(eid)
            text = item.get("text")
            if text is not None and not isinstance(text, str):
                raise errors.ValidationError(
                    f"request.base_table.entries[{idx}].text 必须是字符串或 null")
            source = item.get("source")
            if source is not None and not isinstance(source, str):
                raise errors.ValidationError(
                    f"request.base_table.entries[{idx}].source 必须是字符串或 null")
            sha = _optional_hex64(
                item.get("source_sha256"),
                f"request.base_table.entries[{idx}].source_sha256")
            if source is not None:
                computed = _sha256_text(source)
                if sha is not None and sha != computed:
                    raise errors.ValidationError(
                        f"request.base_table.entries[{idx}].source_sha256 "
                        f"与 source 不一致（声明 {sha}，实算 {computed}）")
                sha = computed
            ctx = item.get("context")
            if ctx is not None and not isinstance(ctx, dict):
                raise errors.ValidationError(
                    f"request.base_table.entries[{idx}].context 必须是 JSON 对象")
            lang = _optional_lang(
                item.get("lang"), f"request.base_table.entries[{idx}].lang")
            base_map[eid] = {
                "text": text,
                "source": source,
                "source_sha256": sha,
                "context": copy.deepcopy(ctx) if ctx is not None else None,
                "lang": lang or b_lang,
                "index": idx,
            }
    elif source_table_payload is not None:
        # source_table 用作当前源与既有译文/位置元数据
        rows, table_lang, meta = _payload_rows(
            source_table_payload, "request.source_table")
        for idx, entry in enumerate(source_entries):
            raw = rows[idx] if idx < len(rows) else {}
            if isinstance(raw, dict):
                text = raw.get("text")
                if text is not None and not isinstance(text, str):
                    raise errors.ValidationError(
                        f"request.source_table.entries[{idx}].text 必须是字符串或 null")
                base_map[entry["id"]] = {
                    "text": text,
                    "source": entry["source"],
                    "source_sha256": entry["source_sha256"],
                    "context": copy.deepcopy(entry["context"]),
                    "lang": entry.get("lang") or table_lang,
                    "index": idx,
                }

    imp_key, imp_payload = _pick_one_payload(
        request, ("table", "translations"), "request", required=True)
    imp_where = f"request.{imp_key}"
    imp_rows_raw, imp_table_lang, imp_meta = _payload_rows(
        imp_payload, imp_where)
    patch_id = patch_id or _table_patch_id(imp_meta)

    request_lang = _optional_lang(request.get("lang"), "request.lang")
    normalized_rows = []
    for idx, raw in enumerate(_require_list(imp_rows_raw, imp_where)):
        where = f"{imp_where}[{idx}]"
        item = _require_mapping(raw, where)
        eid = item.get("id")
        _parse_id(eid, where)
        if "text" not in item:
            raise errors.ValidationError(
                f"{where}.text 缺失（译文行需要 text 字段；空字符串/None 表示未译）")
        text = item.get("text")
        if text is None:
            text = ""
        if not isinstance(text, str):
            raise errors.ValidationError(
                f"{where}.text 必须是字符串或 null"
                f"（收到 {type(text).__name__}；空字符串表示未译）")
        row_lang = item.get("lang")
        if row_lang is not None:
            row_lang = _validate_lang(row_lang, f"{where}.lang")
        source = item.get("source")
        if source is not None and not isinstance(source, str):
            raise errors.ValidationError(
                f"{where}.source 必须是字符串或 null")
        old_sha = _optional_hex64(
            item.get("source_sha256"), f"{where}.source_sha256")
        if source is not None:
            computed = _sha256_text(source)
            if old_sha != computed:
                # 行内 source 与声明 sha 不一致：以 source 实算 sha 为准，
                # 后续与当前源比较时仍能识别 rewritten/stale（不静默漏报）
                old_sha = computed
        ctx = item.get("context")
        if ctx is not None and not isinstance(ctx, dict):
            raise errors.ValidationError(
                f"{where}.context 必须是 JSON 对象或 null")
        normalized_rows.append({
            "index": idx,
            "id": eid,
            "text": text,
            "lang": row_lang,
            "source": source,
            "source_sha256": old_sha,
            "context": copy.deepcopy(ctx) if ctx is not None else None,
        })

    row_langs = sorted({r["lang"] for r in normalized_rows
                        if r["lang"] is not None})
    if request_lang is not None:
        target_lang = request_lang
    elif imp_table_lang is not None:
        target_lang = imp_table_lang
    elif len(row_langs) == 1:
        target_lang = row_langs[0]
    elif len(row_langs) > 1:
        raise errors.ValidationError(
            f"{imp_where} 含多语种行（{row_langs}），请用 request.lang 指定"
            "目标语种（fail-closed 拒绝歧义合并）")
    else:
        target_lang = DEFAULT_FALLBACK_LANG

    considered = []
    skipped_other_lang = []
    for row in normalized_rows:
        effective_lang = row["lang"] or imp_table_lang or target_lang
        if effective_lang != target_lang:
            skipped_other_lang.append({
                "index": row["index"],
                "id": row["id"],
                "lang": effective_lang,
            })
            continue
        row["effective_lang"] = effective_lang
        considered.append(row)

    by_id = defaultdict(list)
    for row in considered:
        by_id[row["id"]].append(row)
    duplicate_ids = set()
    duplicate_records = []
    for eid in sorted(by_id):
        items = by_id[eid]
        if len(items) > 1:
            duplicate_ids.add(eid)
            texts = [r["text"] for r in items]
            unique_texts = sorted(set(texts))
            conflict = len(unique_texts) > 1
            indexes = [r["index"] for r in items]
            duplicate_records.append({
                "id": eid,
                "count": len(items),
                "indexes": indexes,
                "conflict": conflict,
                "texts": texts,
                "remediation": (
                    f"重复行 {indexes} 指向同一稳定 ID {eid}：保留唯一一行"
                    + ("（多条 text 不一致，请先人工裁决冲突）" if conflict
                       else "（text 相同，删除多余副本）")),
            })
    unique_rows = {
        eid: items[0] for eid, items in by_id.items()
        if len(items) == 1
    }

    all_row_ids = sorted({r["id"] for r in normalized_rows
                          if r["lang"] is None
                          or (r["lang"] or imp_table_lang or target_lang)
                          == target_lang or r["id"] in by_id})
    deprecated = []
    deprecated_ids = set()
    for eid in all_row_ids:
        if eid not in source_map and eid not in deprecated_ids:
            deprecated_ids.add(eid)
            deprecated.append({
                "id": eid,
                "origin": "table",
                "reason": "源定义已无此稳定 ID（deprecated）",
                "remediation": (
                    f"源定义中不存在 {eid}：若为旧版行请从译文表删除或归档；"
                    "若为节点改名，请核对新稳定 ID 后迁移译文"),
            })
    for eid in sorted(base_map):
        if eid not in source_map and eid not in deprecated_ids:
            deprecated_ids.add(eid)
            deprecated.append({
                "id": eid,
                "origin": "base_table",
                "reason": "源定义已无此稳定 ID（deprecated）",
                "remediation": (
                    f"base_table 中的 {eid} 已不在当前源定义：合并时已丢弃，"
                    "请删除或归档旧译文"),
            })

    matched_ids = []
    updated_ids = []
    unchanged_ids = []
    missing_list = []
    moved_list = []
    rewritten_list = []
    stale_ids = []
    merged_entries = []
    for entry in source_entries:
        eid = entry["id"]
        row = unique_rows.get(eid)
        base = base_map.get(eid)
        old_source = None
        old_sha = None
        old_ctx = None
        if row is not None:
            old_source = row["source"]
            old_sha = row["source_sha256"]
            old_ctx = row["context"]
        if base is not None:
            if old_source is None and base.get("source") is not None:
                old_source = base["source"]
            if old_sha is None and base.get("source_sha256") is not None:
                old_sha = base["source_sha256"]
            if old_ctx is None and base.get("context") is not None:
                old_ctx = base["context"]
        source_changed = False
        if old_sha is not None and old_sha != entry["source_sha256"]:
            source_changed = True
        elif old_source is not None and old_source != entry["source"]:
            source_changed = True
        moved = (not source_changed and old_ctx is not None
                 and _context_changed(old_ctx, entry["context"]))
        existing_text = None
        if base is not None:
            btext = base.get("text")
            if isinstance(btext, str) and btext.strip():
                existing_text = btext
        row_text = None
        if row is not None:
            rtext = row["text"]
            if rtext.strip():
                row_text = rtext
        duplicate_hit = eid in duplicate_ids
        if duplicate_hit:
            status = "duplicate"
            text = existing_text
        elif source_changed:
            status = "rewritten"
            text = row_text if row_text is not None else existing_text
        elif row is not None:
            if row_text is None:
                status = "missing"
                text = existing_text
            else:
                text = row_text
                if moved:
                    status = "moved"
                elif existing_text == row_text:
                    status = "unchanged"
                else:
                    status = "updated"
        else:
            if existing_text is None:
                status = "missing"
                text = None
            else:
                text = existing_text
                status = "moved" if moved else "unchanged"

        merged = copy.deepcopy(entry)
        merged["lang"] = target_lang
        merged["text"] = text
        merged["translated"] = text is not None
        merged["translation_status"] = status
        merged["needs_recheck"] = status in ("moved", "rewritten")
        merged_entries.append(merged)

        if row is not None and eid not in duplicate_ids:
            matched_ids.append(eid)
        if status == "updated":
            updated_ids.append(eid)
        elif status == "unchanged":
            unchanged_ids.append(eid)
        elif status == "moved":
            moved_list.append({
                "id": eid,
                "old_context": copy.deepcopy(old_ctx),
                "new_context": copy.deepcopy(entry["context"]),
                "remediation": (
                    f"{eid} 文本未变但位置/上下文已变（房间/顺序/相邻文本）："
                    "请复核场景与前后文；译文可沿用，确认后清除 needs_recheck"),
            })
        elif status == "rewritten":
            stale_ids.append(eid)
            rewritten_list.append({
                "id": eid,
                "status": "rewritten",
                "stale": True,
                "old_source": old_source,
                "new_source": entry["source"],
                "old_source_sha256": old_sha,
                "new_source_sha256": entry["source_sha256"],
                "remediation": (
                    f"{eid} 源文本已改变（旧 sha {old_sha or '<无>'} → 新 sha "
                    f"{entry['source_sha256']}）：请重新翻译/核查译文，并更新"
                    "译文行的 source/source_sha256 字段"),
            })
        elif status == "missing":
            reason = "empty_text" if row is not None else (
                "no_translation_row" if existing_text is None
                else "empty_text")
            missing_list.append({
                "id": eid,
                "reason": reason,
                "lang": target_lang,
                "context": copy.deepcopy(entry.get("context")),
                "remediation": (
                    f"为 {eid} 在译文表补齐目标语 {target_lang} 的非空 text；"
                    "若源文本已废弃，请从 v2 定义移除该节点字段"),
            })

    duplicate_records.sort(key=lambda r: r["id"])
    deprecated.sort(key=lambda r: r["id"])
    missing_list.sort(key=lambda r: r["id"])
    moved_list.sort(key=lambda r: r["id"])
    rewritten_list.sort(key=lambda r: r["id"])
    matched_ids = sorted(set(matched_ids))
    updated_ids = sorted(set(updated_ids))
    unchanged_ids = sorted(set(unchanged_ids))
    stale_ids = sorted(set(stale_ids))
    skipped_other_lang.sort(key=lambda r: (r["index"], r["id"]))
    clean = not (duplicate_records or deprecated or missing_list
                 or rewritten_list)
    summary = {
        "source_count": len(source_entries),
        "imported_rows": len(normalized_rows),
        "rows_target_lang": len(considered),
        "matched": len(matched_ids),
        "updated": len(updated_ids),
        "unchanged": len(unchanged_ids),
        "missing": len(missing_list),
        "duplicate": len(duplicate_records),
        "deprecated": len(deprecated),
        "moved": len(moved_list),
        "rewritten": len(rewritten_list),
        "stale": len(rewritten_list),
        "skipped_other_lang": len(skipped_other_lang),
    }
    table = {
        "schema": TEXT_TABLE_SCHEMA,
        "patch_id": patch_id,
        "lang": target_lang,
        "entries": merged_entries,
    }
    return {
        "schema": schema,
        "patch_id": patch_id,
        "lang": target_lang,
        "clean": clean,
        "summary": summary,
        "matched": matched_ids,
        "updated": updated_ids,
        "unchanged": unchanged_ids,
        "missing": missing_list,
        "duplicate": duplicate_records,
        "deprecated": deprecated,
        "moved": moved_list,
        "rewritten": rewritten_list,
        "stale": stale_ids,
        "skipped_other_lang": skipped_other_lang,
        "entries": merged_entries,
        "table": table,
    }


def import_table(request: dict) -> dict:
    return _import_core(request, schema=IMPORT_REPORT_SCHEMA)


def merge_translation(request: dict) -> dict:
    return _import_core(request, schema=MERGE_REPORT_SCHEMA)


# ---------------------------------------------------------------------------
# 快照解析（diff_export / revision_ledger 共用）
# ---------------------------------------------------------------------------

def _snapshot_from_defn_text(text, where: str):
    if not isinstance(text, str):
        raise errors.ValidationError(f"{where} 必须是 v2 定义文本字符串")
    doc = _parse_defn_text(text, where)
    source_lang = "zh" if doc.get("cjk", False) else "en"
    desc = {
        "chapter": None, "doc": doc, "text": text,
        "sha256": _sha256_text(text), "source_lang": source_lang,
        "prefix": False,
    }
    entries = _extract_defn_entries(desc)
    for entry in entries:
        entry["lang"] = source_lang
    meta = {
        "patch_id": doc["patch_id"],
        "lang": source_lang,
        "source_lang": source_lang,
        "defn_sha256": desc["sha256"],
    }
    return entries, meta


def _snapshot_from_table_payload(payload, where: str):
    rows, table_lang, meta = _payload_rows(payload, where)
    entries = _normalize_table_entries(
        rows, f"{where}.entries", require_source=True,
        default_lang=table_lang)
    for entry in entries:
        if entry.get("lang") is None:
            entry["lang"] = _infer_lang_from_text(entry["source"])
    return entries, {
        "patch_id": _table_patch_id(meta),
        "lang": table_lang,
        "source_lang": None,
        "defn_sha256": None,
    }


def _resolve_snapshot_side(request: dict, side: str):
    where = f"request.{side}"
    table_key = f"{side}_table"
    defn_key = f"{side}_defn_text"
    present = []
    if request.get(table_key) is not None:
        present.append(table_key)
    if request.get(defn_key) is not None:
        present.append(defn_key)
    if request.get(side) is not None:
        present.append(side)
    if len(present) > 1:
        raise errors.ValidationError(
            f"request 同时提供 {present}，请只给其中一个 {side} 侧输入")
    if not present:
        raise errors.ValidationError(
            f"request 缺少 {side} 侧输入（可用 {table_key}/{defn_key}/{side}）")
    key = present[0]
    value = request[key]
    if key == table_key:
        entries, meta = _snapshot_from_table_payload(value, f"request.{key}")
        return entries, meta
    if key == defn_key:
        return _snapshot_from_defn_text(value, f"request.{key}")
    if isinstance(value, str):
        return _snapshot_from_defn_text(value, f"request.{side}")
    if isinstance(value, dict):
        if "entries" in value:
            entries, meta = _snapshot_from_table_payload(
                value, f"request.{side}")
            return entries, meta
        if "defn_text" in value:
            return _snapshot_from_defn_text(
                value.get("defn_text"), f"request.{side}.defn_text")
        raise errors.ValidationError(
            f"request.{side} 对象必须含 entries 或 defn_text")
    if isinstance(value, list):
        return _snapshot_from_table_payload(value, f"request.{side}")
    raise errors.ValidationError(
        f"request.{side} 必须是 defn 文本、表对象或条目列表"
        f"（收到 {type(value).__name__}）")


def _snapshot_source_hash(entries: list) -> str:
    projection = [
        {
            "id": e["id"],
            "source": e["source"],
            "source_sha256": e["source_sha256"],
        }
        for e in sorted(entries, key=lambda x: x["id"])
    ]
    return _sha256_canonical(projection)


def _snapshot_table_hash(entries: list) -> str:
    projection = [
        {
            "id": e["id"],
            "source_sha256": e["source_sha256"],
            "text": e.get("text"),
            "lang": e.get("lang"),
            "chapter": e.get("chapter"),
            "context": e.get("context"),
        }
        for e in sorted(entries, key=lambda x: x["id"])
    ]
    return _sha256_canonical(projection)


def _entry_projection(entry: dict) -> dict:
    return {
        "source": entry["source"],
        "source_sha256": entry["source_sha256"],
        "text": entry.get("text"),
        "lang": entry.get("lang"),
        "chapter": entry.get("chapter"),
        "context": copy.deepcopy(entry.get("context")),
        "marks": copy.deepcopy(entry.get("marks", [])),
    }


# ---------------------------------------------------------------------------
# diff_export
# ---------------------------------------------------------------------------

def diff_export(request: dict) -> dict:
    old_entries, old_meta = _resolve_snapshot_side(request, "old")
    new_entries, new_meta = _resolve_snapshot_side(request, "new")
    chapter_filter = _optional_chapter(request.get("chapter"), "request.chapter")
    lang_filter = _optional_lang(request.get("lang"), "request.lang")
    include_unchanged = request.get("include_unchanged", False)
    include_unchanged = _require_bool(
        include_unchanged, "request.include_unchanged")

    def filtered(entries):
        out = []
        for e in entries:
            if chapter_filter is not None and e.get("chapter") != chapter_filter:
                continue
            if lang_filter is not None and e.get("lang") != lang_filter:
                continue
            out.append(e)
        return out

    old_filtered = filtered(old_entries)
    new_filtered = filtered(new_entries)
    old_map = {}
    for e in old_filtered:
        if e["id"] in old_map:
            raise errors.ValidationError(
                f"old 侧过滤后稳定 ID 重复: {e['id']!r}")
        old_map[e["id"]] = e
    new_map = {}
    for e in new_filtered:
        if e["id"] in new_map:
            raise errors.ValidationError(
                f"new 侧过滤后稳定 ID 重复: {e['id']!r}")
        new_map[e["id"]] = e
    full_new = defaultdict(list)
    full_old = defaultdict(list)
    for e in new_entries:
        full_new[e["id"]].append(e)
    for e in old_entries:
        full_old[e["id"]].append(e)

    def neighbor_info(entry, neighbor_id):
        if neighbor_id is None:
            return None
        pools = full_new.get(neighbor_id) or full_old.get(neighbor_id) or []
        same = [p for p in pools
                if p.get("lang") == entry.get("lang")
                and p.get("chapter") == entry.get("chapter")]
        pool = same or pools
        if not pool:
            return {"id": neighbor_id, "summary": None, "present": False}
        nb = pool[0]
        return {
            "id": neighbor_id,
            "summary": _summary_text(nb["source"]),
            "present": True,
            "lang": nb.get("lang"),
            "chapter": nb.get("chapter"),
        }

    changes = []
    counts = Counter()
    for eid in sorted(set(old_map) | set(new_map)):
        old = old_map.get(eid)
        new = new_map.get(eid)
        if old is None:
            change = "added"
            source_changed = False
            moved = False
            text_changed = False
        elif new is None:
            change = "removed"
            source_changed = False
            moved = False
            text_changed = False
        else:
            source_changed = old["source"] != new["source"]
            moved = (not source_changed
                     and _context_changed(old.get("context"),
                                          new.get("context")))
            text_changed = old.get("text") != new.get("text")
            if source_changed:
                change = "changed_source"
            elif moved:
                change = "moved"
            elif text_changed:
                change = "translation_changed"
            else:
                change = "unchanged"
        counts[change] += 1
        if change == "unchanged" and not include_unchanged:
            continue
        base = new if new is not None else old
        ctx = base.get("context") or {}
        item = {
            "id": eid,
            "lang": base.get("lang"),
            "chapter": base.get("chapter"),
            "change": change,
            "source_changed": source_changed,
            "moved": moved,
            "text_changed": text_changed,
            "old": _entry_projection(old) if old is not None else None,
            "new": _entry_projection(new) if new is not None else None,
            "context": copy.deepcopy(ctx),
            "neighbors": {
                "prev": neighbor_info(base, ctx.get("prev_id")),
                "next": neighbor_info(base, ctx.get("next_id")),
            },
        }
        changes.append(item)
    changes.sort(key=lambda x: (x["chapter"] or "", x["id"]))
    selected_counts = Counter(item["change"] for item in changes)
    summary = {
        "compared": len(set(old_map) | set(new_map)),
        "selected": len(changes),
        "added": selected_counts.get("added", 0),
        "removed": selected_counts.get("removed", 0),
        "changed_source": selected_counts.get("changed_source", 0),
        "moved": selected_counts.get("moved", 0),
        "translation_changed": selected_counts.get("translation_changed", 0),
        "unchanged": selected_counts.get("unchanged", 0),
    }
    patch_id = new_meta.get("patch_id") or old_meta.get("patch_id")
    return {
        "schema": DIFF_EXPORT_SCHEMA,
        "patch_id": patch_id,
        "chapter": chapter_filter,
        "lang": lang_filter,
        "old_sha256": _snapshot_source_hash(old_entries),
        "new_sha256": _snapshot_source_hash(new_entries),
        "old_table_sha256": _snapshot_table_hash(old_entries),
        "new_table_sha256": _snapshot_table_hash(new_entries),
        "filters": {
            "chapter": chapter_filter,
            "lang": lang_filter,
            "include_unchanged": include_unchanged,
        },
        "entries": changes,
        "summary": summary,
        "context_retained": True,
    }


# ---------------------------------------------------------------------------
# split_notes / separate_notes / runtime_leak_check
# ---------------------------------------------------------------------------

def _split_notes_core(request: dict) -> dict:
    key, payload = None, None
    for k in ("entries", "table", "translations"):
        if request.get(k) is not None:
            if payload is not None:
                raise errors.ValidationError(
                    f"request 同时提供 {key} 与 {k}，请只给一个输入")
            key, payload = k, request[k]
    if payload is None:
        raise errors.ValidationError(
            "request 需要 entries、table 或 translations 之一")
    rows, table_lang, meta = _payload_rows(payload, f"request.{key}")
    patch_id = _table_patch_id(meta)
    lang = request.get("lang")
    if lang is not None:
        lang = _validate_lang(lang, "request.lang")
    elif table_lang is not None:
        lang = table_lang
    runtime_entries = []
    notes_entries = []
    removed = 0
    for idx, raw in enumerate(rows):
        item = _require_mapping(raw, f"request.{key}[{idx}]")
        eid = item.get("id")
        if eid is None:
            eid = f"node:{idx}"
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"request.{key}[{idx}].id 必须是非空字符串（收到 {eid!r}）")
        runtime = copy.deepcopy(item)
        has_notes = "notes" in runtime
        notes = runtime.pop("notes", None)
        runtime_entries.append(runtime)
        if not has_notes:
            continue
        if notes is None:
            continue
        if isinstance(notes, str):
            if not notes.strip():
                continue
            notes_value = notes
        elif isinstance(notes, list):
            if not all(isinstance(x, str) for x in notes):
                raise errors.ValidationError(
                    f"request.{key}[{idx}].notes 列表元素必须都是字符串")
            notes_value = list(notes)
            if not notes_value:
                continue
        else:
            raise errors.ValidationError(
                f"request.{key}[{idx}].notes 必须是字符串、字符串列表或 null"
                f"（收到 {type(notes).__name__}）")
        removed += 1
        nentry = {
            "id": eid,
            "notes": copy.deepcopy(notes_value),
            "lang": item.get("lang", lang),
        }
        if item.get("npc") is not None:
            nentry["npc"] = item.get("npc")
        if item.get("field") is not None:
            nentry["field"] = item.get("field")
        notes_entries.append(nentry)
    notes_table = {
        "schema": NOTES_TABLE_SCHEMA,
        "patch_id": patch_id,
        "lang": lang,
        "entries": notes_entries,
    }
    return {
        "schema": NOTES_SPLIT_SCHEMA,
        "patch_id": patch_id,
        "lang": lang,
        "runtime_entries": runtime_entries,
        "notes": notes_entries,
        "notes_table": notes_table,
        "summary": {
            "runtime_count": len(runtime_entries),
            "notes_count": len(notes_entries),
            "notes_removed": removed,
        },
    }


def split_notes(request: dict) -> dict:
    return _split_notes_core(request)


def separate_notes(request: dict) -> dict:
    return _split_notes_core(request)


def _flatten_notes(value, where: str) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        out = []
        for idx, item in enumerate(value):
            if not isinstance(item, str):
                raise errors.ValidationError(
                    f"{where}[{idx}] 备注项必须是字符串")
            if item.strip():
                out.append(item)
        return out
    raise errors.ValidationError(
        f"{where} 必须是字符串、字符串列表或 null（收到 {type(value).__name__}）")


def runtime_leak_check(request: dict) -> dict:
    rt_key, rt_payload = _pick_one_payload(
        request, ("runtime_entries", "entries", "texts", "table"),
        "request", required=True)
    if rt_key == "texts":
        rows_raw = _require_list(rt_payload, "request.texts")
        rows = []
        for idx, item in enumerate(rows_raw):
            if isinstance(item, str):
                rows.append({"id": f"node:{idx}", "text": item})
            elif isinstance(item, dict):
                rows.append(item)
            else:
                raise errors.ValidationError(
                    f"request.texts[{idx}] 必须是字符串或对象")
    else:
        rows, _lang, _meta = _payload_rows(rt_payload, f"request.{rt_key}")
        rows = _require_list(rows, f"request.{rt_key}.entries")
    if len(rows) > MAX_RUNTIME_LEAK_ENTRIES:
        raise errors.ValidationError(
            f"runtime_leak_check: runtime entries 数量 {len(rows)} "
            f"超过上限 {MAX_RUNTIME_LEAK_ENTRIES}（fail-closed 拒绝）")
    notes_items = []
    n_key = None
    if request.get("notes") is not None:
        n_key = "notes"
    elif request.get("notes_table") is not None:
        n_key = "notes_table"
    if n_key is not None:
        payload = request.get(n_key)
        if isinstance(payload, str):
            notes_items = [{"id": "note:0", "notes": payload}]
        elif isinstance(payload, list):
            for idx, raw in enumerate(payload):
                if isinstance(raw, str):
                    notes_items.append({"id": f"note:{idx}", "notes": raw})
                elif isinstance(raw, dict):
                    notes_items.append(raw)
                else:
                    raise errors.ValidationError(
                        f"request.{n_key}[{idx}] 必须是字符串或对象")
        elif isinstance(payload, dict):
            entries = payload.get("entries")
            if not isinstance(entries, list):
                raise errors.ValidationError(
                    f"request.{n_key}.entries 必须是列表")
            notes_items = entries
        else:
            raise errors.ValidationError(
                f"request.{n_key} 必须是对象/list/字符串")
    if len(notes_items) > MAX_RUNTIME_LEAK_NOTES:
        raise errors.ValidationError(
            f"runtime_leak_check: notes 条目数量 {len(notes_items)} "
            f"超过上限 {MAX_RUNTIME_LEAK_NOTES}（fail-closed 拒绝）")
    normalized_notes = []
    for idx, raw in enumerate(notes_items):
        item = _require_mapping(raw, f"request.{n_key}[{idx}]")
        nid = item.get("id")
        if nid is None:
            nid = f"note:{idx}"
        notes_value = item.get("notes")
        flattened = _flatten_notes(
            notes_value, f"request.{n_key}[{idx}].notes")
        if len(normalized_notes) + len(flattened) > MAX_RUNTIME_LEAK_NOTES:
            raise errors.ValidationError(
                f"runtime_leak_check: notes 数量 "
                f"{len(normalized_notes) + len(flattened)} "
                f"超过上限 {MAX_RUNTIME_LEAK_NOTES}（fail-closed 拒绝）")
        for note_text in flattened:
            normalized_notes.append({
                "id": nid,
                "note": note_text,
            })
    comparisons = len(rows) * len(normalized_notes)
    if comparisons > MAX_RUNTIME_LEAK_COMPARISONS:
        raise errors.ValidationError(
            f"runtime_leak_check: entries×notes 比较次数 {comparisons} "
            f"超过上限 {MAX_RUNTIME_LEAK_COMPARISONS}（fail-closed 拒绝）")
    leaks = []
    checked_entries = 0
    for idx, raw in enumerate(rows):
        item = _require_mapping(raw, f"request.{rt_key}[{idx}]")
        checked_entries += 1
        eid = item.get("id")
        if eid is None:
            eid = f"node:{idx}"
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"request.{rt_key}[{idx}].id 必须是非空字符串")
        if "notes" in item:
            leaks.append({
                "kind": "inline_notes_field",
                "id": eid,
                "field": "notes",
                "offset": None,
                "note_id": eid,
                "note": copy.deepcopy(item.get("notes")),
                "snippet": None,
                "message": "运行时条目仍携带 notes 字段（作者备注明细必须分离保存）",
                "remediation": "先运行 split_notes/separate_notes，再对 runtime_entries 做构建",
            })
        for field in ("text", "source"):
            value = item.get(field)
            if value is None:
                continue
            if not isinstance(value, str):
                raise errors.ValidationError(
                    f"request.{rt_key}[{idx}].{field} 必须是字符串或 null")
            for note_item in normalized_notes:
                note_text = note_item["note"]
                substrings = [note_text]
                stripped = note_text.strip()
                if stripped and stripped != note_text:
                    substrings.append(stripped)
                seen_offsets = set()
                for needle in substrings:
                    start = 0
                    while True:
                        off = value.find(needle, start)
                        if off < 0:
                            break
                        if off not in seen_offsets:
                            seen_offsets.add(off)
                            leaks.append({
                                "kind": "note_text_in_runtime",
                                "id": eid,
                                "field": field,
                                "offset": off,
                                "note_id": note_item["id"],
                                "note": note_text,
                                "snippet": _snippet(value, off, len(needle)),
                                "message": (
                                    f"作者备注文本出现在运行时 {field} 中"
                                    f"（offset {off}）"),
                                "remediation": (
                                    "从运行时 text/source 中删除作者备注，"
                                    "仅保留在 notes table"),
                            })
                        start = off + max(1, len(needle))
    leaks.sort(key=lambda x: (
        str(x["id"]), x["kind"], str(x["field"]), x["offset"] or -1,
        str(x.get("note"))))
    return {
        "schema": RUNTIME_LEAK_SCHEMA,
        "clean": not leaks,
        "leaks": leaks,
        "summary": {
            "runtime_entries": checked_entries,
            "notes_checked": len(normalized_notes),
            "leak_count": len(leaks),
        },
        "notes_checked": [n["id"] for n in normalized_notes],
    }


# ---------------------------------------------------------------------------
# glossary_check / source_refs
# ---------------------------------------------------------------------------

def _normalize_terms(request: dict) -> list:
    glossary = request.get("glossary")
    terms = request.get("terms")
    if glossary is not None and terms is not None:
        raise errors.ValidationError(
            "request 同时提供 glossary 与 terms，请只给一个")
    payload = glossary if glossary is not None else terms
    if payload is None:
        raise errors.ValidationError(
            "request 需要 glossary（{terms: [...]}）或 terms 列表")
    if isinstance(payload, dict):
        if "terms" not in payload:
            raise errors.ValidationError(
                "request.glossary 必须是含 terms 列表的对象或直接术语列表")
        raw_terms = payload["terms"]
    elif isinstance(payload, list):
        raw_terms = payload
    else:
        raise errors.ValidationError(
            "request.glossary/terms 必须是对象或列表")
    raw_terms = _require_list(raw_terms, "glossary.terms")
    out = []
    for idx, raw in enumerate(raw_terms):
        item = _require_mapping(raw, f"glossary.terms[{idx}]")
        source = _require_str(item.get("source"), f"glossary.terms[{idx}].source")
        target = _require_str(item.get("target"), f"glossary.terms[{idx}].target")
        lang = _optional_lang(item.get("lang"), f"glossary.terms[{idx}].lang")
        note = item.get("note")
        if note is not None and not isinstance(note, str):
            raise errors.ValidationError(
                f"glossary.terms[{idx}].note 必须是字符串或 null")
        out.append({
            "index": idx,
            "source": source,
            "target": target,
            "lang": lang,
            "note": note,
        })
    return out


def _glossary_rows(request: dict) -> list:
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    if has_defn:
        loaded = _load_source_rows_and_translations(request, where="glossary_check")
        source_entries = loaded["source_entries"]
        trans_map = loaded["trans_map"]
        if not trans_map:
            raise errors.ValidationError(
                "glossary_check 需要译文表（translations/table）以对照检查；"
                "仅 defn_text 无译文时请改用 source_refs 或提供 entries")
        req_lang = _optional_lang(request.get("lang"), "request.lang")
        if req_lang is not None:
            langs = [req_lang]
        else:
            langs = sorted({lang for id_map in trans_map.values()
                            for lang in id_map})
            if not langs:
                raise errors.ValidationError("glossary_check: 译文表为空")
        rows = []
        for entry in source_entries:
            for lang in langs:
                text = trans_map.get(entry["id"], {}).get(lang)
                rows.append({
                    "id": entry["id"],
                    "npc": entry.get("npc"),
                    "field": entry.get("field"),
                    "chapter": entry.get("chapter"),
                    "lang": lang,
                    "source": entry["source"],
                    "text": text if isinstance(text, str) else "",
                })
        return rows
    key, payload = _pick_one_payload(
        request, ("entries", "table", "translations"), "request", required=True)
    rows_raw, table_lang, _meta = _payload_rows(payload, f"request.{key}")
    req_lang = _optional_lang(request.get("lang"), "request.lang")
    out = []
    for idx, raw in enumerate(rows_raw):
        where = f"request.{key}[{idx}]"
        item = _require_mapping(raw, where)
        eid = item.get("id")
        if eid is None:
            eid = f"node:{idx}"
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"{where}.id 必须是非空字符串（收到 {eid!r}）")
        source = item.get("source")
        if source is not None and not isinstance(source, str):
            raise errors.ValidationError(
                f"{where}.source 必须是字符串或 null")
        text = item.get("text")
        if text is not None and not isinstance(text, str):
            raise errors.ValidationError(
                f"{where}.text 必须是字符串或 null")
        row_lang = item.get("lang")
        if row_lang is not None:
            row_lang = _validate_lang(row_lang, f"{where}.lang")
        lang = row_lang or table_lang or req_lang
        if req_lang is not None and lang is not None and lang != req_lang:
            continue
        info = _id_info_optional(eid)
        out.append({
            "id": eid,
            "npc": item.get("npc") or info["npc"],
            "field": item.get("field") or info["field"],
            "chapter": item.get("chapter") or info["chapter"],
            "lang": lang,
            "source": source,
            "text": text if isinstance(text, str) else "",
        })
    return out


def glossary_check(request: dict) -> dict:
    terms = _normalize_terms(request)
    rows = _glossary_rows(request)
    glossary_conflicts = []
    by_key = defaultdict(list)
    for term in terms:
        by_key[(term["source"], term["lang"])].append(term)
    for (source, lang), group in sorted(by_key.items(),
                                        key=lambda kv: (kv[0][0], str(kv[0][1]))):
        targets = sorted({t["target"] for t in group})
        if len(targets) > 1:
            glossary_conflicts.append({
                "kind": "glossary_conflict",
                "term_source": source,
                "term_lang": lang,
                "targets": targets,
                "term_indexes": sorted(t["index"] for t in group),
                "id": None,
                "message": (
                    f"术语表同一源词「{source}」存在冲突译名: {targets}"),
                "remediation": (
                    f"统一「{source}」在 lang={lang or '任意'} 下的唯一译名，"
                    "删除或合并冲突术语条目"),
            })
    hits = []
    conflicts = []
    seen_source = Counter()
    seen_target = Counter()
    for rc in rows:
        for term in terms:
            if term["lang"] is not None and rc.get("lang") is not None \
                    and term["lang"] != rc.get("lang"):
                continue
            source_text = rc.get("source")
            target_text = rc.get("text") or ""
            s_hits = _find_occ(source_text, term["source"]) \
                if source_text is not None else []
            t_hits = _find_occ(target_text, term["target"])
            if s_hits:
                seen_source[term["index"]] += 1
            if t_hits:
                seen_target[term["index"]] += 1
            base = {
                "term_index": term["index"],
                "term_source": term["source"],
                "term_target": term["target"],
                "term_lang": term["lang"],
                "term_note": term["note"],
                "id": rc["id"],
                "npc": rc.get("npc"),
                "field": rc.get("field"),
                "lang": rc.get("lang"),
            }
            if s_hits and t_hits:
                item = dict(base)
                item.update({
                    "source_offsets": s_hits,
                    "target_offsets": t_hits,
                    "source_snippets": [
                        _snippet(source_text, off, len(term["source"]))
                        for off in s_hits
                    ],
                    "target_snippets": [
                        _snippet(target_text, off, len(term["target"]))
                        for off in t_hits
                    ],
                    "kind": "hit",
                })
                hits.append(item)
            elif s_hits and not t_hits:
                item = dict(base)
                item.update({
                    "kind": "term_missing",
                    "expected_target": term["target"],
                    "source_offsets": s_hits,
                    "source_snippets": [
                        _snippet(source_text, off, len(term["source"]))
                        for off in s_hits
                    ],
                    "actual_text": target_text,
                    "message": (
                        f"源文含术语「{term['source']}」，译文缺少对应译名"
                        f"「{term['target']}」"),
                    "remediation": (
                        f"在 {rc['id']} 的译文（lang={rc.get('lang') or '?'}）"
                        f"中把「{term['source']}」统一译名为「{term['target']}」"),
                })
                conflicts.append(item)
            elif t_hits and not s_hits:
                item = dict(base)
                item.update({
                    "kind": "unexpected_target",
                    "target_offsets": t_hits,
                    "target_snippets": [
                        _snippet(target_text, off, len(term["target"]))
                        for off in t_hits
                    ],
                    "actual_text": target_text,
                    "message": (
                        f"译文出现术语译名「{term['target']}」，但源文未出现"
                        f"「{term['source']}」"),
                    "remediation": (
                        f"核对 {rc['id']} 的译文是否误用术语译名；若源文确实"
                        f"含对应概念，请更新源文或术语表"),
                })
                conflicts.append(item)
    unused = []
    for term in terms:
        if not seen_source[term["index"]] and not seen_target[term["index"]]:
            unused.append({
                "index": term["index"],
                "source": term["source"],
                "target": term["target"],
                "lang": term["lang"],
                "note": term["note"],
                "reason": "源文与译文均未命中该术语",
                "remediation": (
                    f"确认术语「{term['source']}」→「{term['target']}」是否"
                    "过期，或检查源文/译文表是否遗漏了对应节点"),
            })
    conflicts.extend(glossary_conflicts)
    conflicts.sort(key=lambda x: (
        x.get("kind", ""), str(x.get("id")), x.get("term_source", ""),
        x.get("term_index", -1)))
    hits.sort(key=lambda x: (
        x["term_source"], str(x["id"]), x.get("lang") or ""))
    unused.sort(key=lambda x: (x["index"], x["source"]))
    out = {
        "schema": GLOSSARY_SCHEMA,
        "lang": _optional_lang(request.get("lang"), "request.lang"),
        "terms_count": len(terms),
        "rows_checked": len(rows),
        "hits": hits,
        "conflicts": conflicts,
        "unused": unused,
        "glossary_conflicts": glossary_conflicts,
        "summary": {
            "terms": len(terms),
            "rows": len(rows),
            "hits": len(hits),
            "conflicts": len(conflicts),
            "unused": len(unused),
            "glossary_conflicts": len(glossary_conflicts),
        },
    }
    queries = _normalize_queries(request, required=False)
    if queries:
        units = []
        for rc in rows:
            if rc.get("source") is not None:
                units.append({
                    "id": rc["id"], "npc": rc.get("npc"),
                    "field": rc.get("field"), "chapter": rc.get("chapter"),
                    "lang": rc.get("lang"), "text": rc["source"],
                    "text_kind": "source",
                })
            if rc.get("text"):
                units.append({
                    "id": rc["id"], "npc": rc.get("npc"),
                    "field": rc.get("field"), "chapter": rc.get("chapter"),
                    "lang": rc.get("lang"), "text": rc["text"],
                    "text_kind": "translation",
                })
        out["source_refs"] = _source_refs_core(units, queries, scope="both",
                                               lang=None)
    return out


def _normalize_queries(request: dict, *, required=True) -> list:
    queries = []
    if request.get("query") is not None:
        q = request.get("query")
        if not isinstance(q, str) or not q:
            raise errors.ValidationError(
                "request.query 必须是非空字符串")
        queries.append(q)
    if request.get("queries") is not None:
        qs = request.get("queries")
        if not isinstance(qs, list):
            raise errors.ValidationError("request.queries 必须是字符串列表")
        for idx, q in enumerate(qs):
            if not isinstance(q, str) or not q:
                raise errors.ValidationError(
                    f"request.queries[{idx}] 必须是非空字符串")
            queries.append(q)
    unique = sorted(set(queries))
    if required and not unique:
        raise errors.ValidationError(
            "request 需要 query（字符串）或 queries（非空字符串列表）")
    return unique


def _source_refs_core(units: list, queries: list, *, scope: str,
                      lang) -> dict:
    if scope not in ("source", "translation", "both"):
        raise errors.ValidationError(
            f"request.scope 必须是 source|translation|both（收到 {scope!r}）")
    if lang is not None:
        lang = _validate_lang(lang, "request.lang")
    filtered_units = []
    for unit in units:
        if scope == "source" and unit["text_kind"] != "source":
            continue
        if scope == "translation" and unit["text_kind"] != "translation":
            continue
        if lang is not None and unit.get("lang") != lang:
            continue
        filtered_units.append(unit)
    filtered_units.sort(key=lambda u: (
        str(u.get("id")), u["text_kind"], str(u.get("lang")),
        str(u.get("npc")), str(u.get("field")), u.get("text") or ""))
    flat = []
    by_query = {}
    for query in queries:
        refs = []
        for unit in filtered_units:
            text = unit.get("text")
            if not isinstance(text, str):
                continue
            for off in _find_occ(text, query):
                snippet = _snippet(text, off, len(query))
                refs.append({
                    "query": query,
                    "id": unit["id"],
                    "npc": unit.get("npc"),
                    "field": unit.get("field"),
                    "chapter": unit.get("chapter"),
                    "offset": off,
                    "length": len(query),
                    "text_kind": unit["text_kind"],
                    "lang": unit.get("lang"),
                    "snippet": snippet,
                })
        refs.sort(key=lambda r: (
            r["text_kind"], str(r.get("npc")), str(r.get("field")),
            r["offset"], r["id"], str(r.get("lang"))))
        by_query[query] = refs
        flat.extend(refs)
    flat.sort(key=lambda r: (
        r["query"], r["text_kind"], str(r["npc"]), str(r["field"]),
        r["offset"], r["id"], str(r["lang"])))
    return {
        "schema": SOURCE_REFS_SCHEMA,
        "scope": scope,
        "lang": lang,
        "queries": list(queries),
        "refs": flat,
        "by_query": by_query,
        "total": len(flat),
        "summary": {
            "query_count": len(queries),
            "total_refs": len(flat),
            "per_query": {q: len(by_query[q]) for q in queries},
        },
    }


def source_refs(request: dict) -> dict:
    scope = request.get("scope", "both")
    if not isinstance(scope, str) or scope not in (
            "source", "translation", "both"):
        raise errors.ValidationError(
            f"request.scope 必须是 source|translation|both（收到 {scope!r}）")
    queries = _normalize_queries(request, required=True)
    lang = _optional_lang(request.get("lang"), "request.lang")
    chapter_filter = _optional_chapter(request.get("chapter"), "request.chapter")
    units = []
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    if has_defn or (request.get("entries") is None
                    and request.get("source_table") is not None):
        loaded = _load_source_rows_and_translations(
            request, where="source_refs")
        for entry in loaded["source_entries"]:
            units.append({
                "id": entry["id"], "npc": entry.get("npc"),
                "field": entry.get("field"), "chapter": entry.get("chapter"),
                "lang": entry.get("source_lang"), "text": entry["source"],
                "text_kind": "source",
            })
            for tl, text in loaded["trans_map"].get(entry["id"], {}).items():
                if text:
                    units.append({
                        "id": entry["id"], "npc": entry.get("npc"),
                        "field": entry.get("field"),
                        "chapter": entry.get("chapter"),
                        "lang": tl, "text": text,
                        "text_kind": "translation",
                    })
    else:
        key, payload = _pick_one_payload(
            request, ("entries", "table", "translations"), "request",
            required=True)
        rows_raw, table_lang, _meta = _payload_rows(payload, f"request.{key}")
        for idx, raw in enumerate(rows_raw):
            where = f"request.{key}[{idx}]"
            item = _require_mapping(raw, where)
            eid = item.get("id")
            if eid is None:
                eid = f"node:{idx}"
            if not isinstance(eid, str) or not eid:
                raise errors.ValidationError(
                    f"{where}.id 必须是非空字符串")
            source = item.get("source")
            if source is not None and not isinstance(source, str):
                raise errors.ValidationError(
                    f"{where}.source 必须是字符串或 null")
            text = item.get("text")
            if text is not None and not isinstance(text, str):
                raise errors.ValidationError(
                    f"{where}.text 必须是字符串或 null")
            if source is None and text is None:
                raise errors.ValidationError(
                    f"{where} 需要 text 或 source 字符串")
            row_lang = item.get("lang")
            if row_lang is not None:
                row_lang = _validate_lang(row_lang, f"{where}.lang")
            row_lang = row_lang or table_lang
            info = _id_info_optional(eid)
            npc = item.get("npc") or info["npc"]
            field = item.get("field") or info["field"]
            chapter = item.get("chapter") or info["chapter"]
            if source is not None:
                units.append({
                    "id": eid, "npc": npc, "field": field,
                    "chapter": chapter, "lang": row_lang,
                    "text": source, "text_kind": "source",
                })
            if text is not None and text != "":
                units.append({
                    "id": eid, "npc": npc, "field": field,
                    "chapter": chapter, "lang": row_lang,
                    "text": text, "text_kind": "translation",
                })
    if chapter_filter is not None and any(
            u.get("chapter") is not None for u in units):
        units = [u for u in units if u.get("chapter") == chapter_filter]
    return _source_refs_core(units, queries, scope=scope, lang=lang)


# ---------------------------------------------------------------------------
# fallback_preview
# ---------------------------------------------------------------------------

def _normalize_overrides(value, where: str, *, default_lang=None) -> list:
    if value is None:
        return []
    default_lang = _optional_lang(default_lang, f"{where}.default_lang")
    rows = []

    def add_row(eid, text, lang, sub_where):
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"{sub_where}.id 必须是非空字符串")
        if not isinstance(text, str):
            raise errors.ValidationError(
                f"{sub_where}.text 必须是字符串")
        if not text.strip():
            raise errors.ValidationError(
                f"{sub_where}.text 必须是非空字符串（显式覆盖不能用空文本）")
        if lang is not None:
            lang = _validate_lang(lang, f"{sub_where}.lang")
        rows.append({
            "id": eid,
            "text": text,
            "lang": lang if lang is not None else default_lang,
        })

    if isinstance(value, list):
        for idx, raw in enumerate(value):
            item = _require_mapping(raw, f"{where}[{idx}]")
            lang = item.get("lang")
            add_row(item.get("id"), item.get("text"), lang, f"{where}[{idx}]")
    elif isinstance(value, dict):
        for key in sorted(value):
            eid = key
            if not isinstance(eid, str) or not eid:
                raise errors.ValidationError(
                    f"{where} 覆盖键必须是非空字符串 id")
            val = value[key]
            if isinstance(val, str):
                add_row(eid, val, None, f"{where}.{eid}")
            elif isinstance(val, dict):
                for lang_key in sorted(val):
                    if not isinstance(lang_key, str) or not lang_key:
                        raise errors.ValidationError(
                            f"{where}.{eid} 语种键必须是非空字符串")
                    add_row(eid, val[lang_key], lang_key,
                            f"{where}.{eid}.{lang_key}")
            else:
                raise errors.ValidationError(
                    f"{where}.{eid} 必须是字符串或 语种→字符串 对象")
    else:
        raise errors.ValidationError(
            f"{where} 必须是覆盖行列表或 {id: text} 映射"
            f"（收到 {type(value).__name__}）")
    # 校验同 (id, lang) 重复覆盖
    seen = {}
    for idx, row in enumerate(rows):
        key = (row["id"], row["lang"])
        if key in seen:
            raise errors.ValidationError(
                f"{where} 存在重复覆盖：id={row['id']!r}, lang={row['lang']!r}"
                f"（第 {seen[key]} 与第 {idx} 条）")
        seen[key] = idx
    return rows


def _fallback_chain_and_rules(target_lang: str, fallbacks: list) -> tuple:
    chain = [target_lang] + [f for f in fallbacks if f != target_lang]
    rules = [{"step": 1, "role": "target", "lang": target_lang}]
    step = 2
    for fb in chain[1:]:
        rules.append({"step": step, "role": "fallback", "lang": fb})
        step += 1
    rules.append({"step": step, "role": "source", "lang": "source"})
    return chain, rules


def _normalize_fallback_langs(request: dict) -> list:
    raw = request.get("fallback_lang")
    if raw is None:
        return []
    if isinstance(raw, str):
        return [_validate_lang(raw, "request.fallback_lang")]
    if isinstance(raw, list):
        out = []
        for idx, item in enumerate(raw):
            out.append(_validate_lang(item, f"request.fallback_lang[{idx}]"))
        return out
    raise errors.ValidationError(
        "request.fallback_lang 必须是语言标识字符串、列表或 null")


def fallback_preview(request: dict) -> dict:
    loaded = _load_source_rows_and_translations(
        request, where="fallback_preview")
    source_entries = loaded["source_entries"]
    trans_map = loaded["trans_map"]
    meta = loaded["meta"]
    target = request.get("target_lang")
    alias = request.get("lang")
    if target is not None:
        target = _validate_lang(target, "request.target_lang")
    if alias is not None:
        alias = _validate_lang(alias, "request.lang")
    if target is not None and alias is not None and target != alias:
        raise errors.ValidationError(
            f"request.target_lang={target!r} 与 request.lang={alias!r} 冲突")
    target = target or alias
    if target is None:
        raise errors.ValidationError(
            "fallback_preview 需要 target_lang（或 lang 别名）指定目标语种")
    fallbacks = _normalize_fallback_langs(request)
    chain, rules = _fallback_chain_and_rules(target, fallbacks)
    source_map = {e["id"]: e for e in source_entries}
    override_rows = _normalize_overrides(
        request.get("overrides"), "request.overrides", default_lang=target)
    overrides_map = {}
    for idx, row in enumerate(override_rows):
        if row["id"] not in source_map:
            raise errors.ValidationError(
                f"request.overrides[{idx}] 引用未知节点 id: {row['id']!r}"
                f"（已有: {sorted(source_map)}）")
        overrides_map[(row["id"], row["lang"])] = row["text"]
    overrides_unused = []
    for (eid, lang), text in sorted(overrides_map.items(),
                                    key=lambda kv: (kv[0][0], str(kv[0][1]))):
        if lang not in chain:
            overrides_unused.append({
                "id": eid, "lang": lang, "text": text,
                "reason": f"覆盖语种 {lang!r} 不在解析链 {chain} 中",
            })
    unknown_trans_ids = sorted(
        eid for eid in trans_map if eid not in source_map)
    deprecated = [{
        "id": eid,
        "reason": "译文表 ID 不在当前源定义中（deprecated）",
        "remediation": (
            f"删除或归档译文行 {eid}；若节点已改名，请把译文迁移到新稳定 ID"),
    } for eid in unknown_trans_ids]
    entries = []
    usage = Counter()
    for entry in source_entries:
        eid = entry["id"]
        source = entry["source"]
        source_lang = entry.get("source_lang") or meta.get("source_lang") \
            or _infer_lang_from_text(source)
        id_trans = trans_map.get(eid, {})
        target_text = id_trans.get(target)
        if not (isinstance(target_text, str) and target_text.strip()):
            target_text = None
        fallback_text = None
        for fb in chain[1:]:
            candidate = id_trans.get(fb)
            if isinstance(candidate, str) and candidate.strip():
                fallback_text = candidate
                break
        effective = None
        source_used = None
        resolved_lang = None
        override_applied = False
        override_text = None
        for lang in chain:
            ov = overrides_map.get((eid, lang))
            if ov is not None:
                effective = ov
                source_used = "override"
                resolved_lang = lang
                override_applied = True
                override_text = ov
                break
            t = id_trans.get(lang)
            if isinstance(t, str) and t.strip():
                effective = t
                resolved_lang = lang
                if lang == target:
                    source_used = "target"
                else:
                    source_used = "fallback"
                break
        if effective is None:
            effective = source
            source_used = "source"
            resolved_lang = source_lang
        usage[source_used] += 1
        entries.append({
            "id": eid,
            "npc": entry.get("npc"),
            "field": entry.get("field"),
            "room": entry.get("room"),
            "chapter": entry.get("chapter"),
            "lang": target,
            "source_lang": source_lang,
            "source": source,
            "target_text": target_text,
            "fallback_text": fallback_text,
            "effective_text": effective,
            "source_used": source_used,
            "resolved_lang": resolved_lang,
            "override_applied": override_applied,
            "override_text": override_text,
            "context": copy.deepcopy(entry.get("context")),
        })
    summary = {
        "total": len(entries),
        "target": usage.get("target", 0),
        "fallback": usage.get("fallback", 0),
        "source": usage.get("source", 0),
        "override": usage.get("override", 0),
    }
    return {
        "schema": FALLBACK_SCHEMA,
        "patch_id": meta.get("patch_id"),
        "lang": target,
        "target_lang": target,
        "fallback_lang": (fallbacks[0] if len(fallbacks) == 1
                          else (list(fallbacks) if fallbacks else None)),
        "fallback_langs": list(fallbacks),
        "chain": chain,
        "rule": "target → fallback → source（overrides 显式覆盖优先）",
        "rules": rules,
        "entries": entries,
        "deprecated": deprecated,
        "overrides_unused": overrides_unused,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# revision_ledger + replay_ledger
# ---------------------------------------------------------------------------

_STATUSES = ("added", "removed", "changed_source", "moved", "unchanged")


def _ledger_sha256(old_source_sha, new_source_sha, old_table_sha,
                   new_table_sha, rows: list) -> str:
    projection = {
        "old_source_sha256": old_source_sha,
        "new_source_sha256": new_source_sha,
        "old_table_sha256": old_table_sha,
        "new_table_sha256": new_table_sha,
        "rows": [
            {
                "id": r["id"],
                "status": r["status"],
                "needs_recheck": r.get("needs_recheck"),
                "old_source_sha256": r.get("old_source_sha256"),
                "new_source_sha256": r.get("new_source_sha256"),
            }
            for r in sorted(rows, key=lambda x: x["id"])
        ],
    }
    return _sha256_canonical(projection)


def _ledger_summary(rows: list) -> dict:
    counts = Counter(r["status"] for r in rows)
    recheck = sorted(r["id"] for r in rows
                     if r["status"] in ("changed_source", "moved"))
    return {
        "rows": len(rows),
        "added": counts.get("added", 0),
        "removed": counts.get("removed", 0),
        "changed_source": counts.get("changed_source", 0),
        "moved": counts.get("moved", 0),
        "unchanged": counts.get("unchanged", 0),
        "recheck": len(recheck),
        "text_changed": sum(1 for r in rows if r.get("text_changed")),
    }, recheck


def _compute_ledger(request: dict) -> dict:
    old_entries, old_meta = _resolve_snapshot_side(request, "old")
    new_entries, new_meta = _resolve_snapshot_side(request, "new")
    old_map = {}
    for e in old_entries:
        if e["id"] in old_map:
            raise errors.ValidationError(
                f"old 侧快照稳定 ID 重复: {e['id']!r}")
        old_map[e["id"]] = e
    new_map = {}
    for e in new_entries:
        if e["id"] in new_map:
            raise errors.ValidationError(
                f"new 侧快照稳定 ID 重复: {e['id']!r}")
        new_map[e["id"]] = e
    old_source_sha = _snapshot_source_hash(old_entries)
    new_source_sha = _snapshot_source_hash(new_entries)
    old_table_sha = _snapshot_table_hash(old_entries)
    new_table_sha = _snapshot_table_hash(new_entries)
    rows = []
    for eid in sorted(set(old_map) | set(new_map)):
        old = old_map.get(eid)
        new = new_map.get(eid)
        if old is None:
            status = "added"
            source_changed = False
            context_moved = False
            text_changed = False
        elif new is None:
            status = "removed"
            source_changed = False
            context_moved = False
            text_changed = False
        else:
            source_changed = old["source"] != new["source"]
            context_moved = (not source_changed
                             and _context_changed(old.get("context"),
                                                  new.get("context")))
            text_changed = old.get("text") != new.get("text")
            if source_changed:
                status = "changed_source"
            elif context_moved:
                status = "moved"
            else:
                status = "unchanged"
        rows.append({
            "id": eid,
            "status": status,
            "needs_recheck": status in ("changed_source", "moved"),
            "source_changed": source_changed,
            "context_moved": context_moved,
            "text_changed": text_changed,
            "old_source_sha256": old["source_sha256"] if old else None,
            "new_source_sha256": new["source_sha256"] if new else None,
            "old_source": old["source"] if old else None,
            "new_source": new["source"] if new else None,
            "old_text": old.get("text") if old else None,
            "new_text": new.get("text") if new else None,
            "old_context": copy.deepcopy(old.get("context")) if old else None,
            "new_context": copy.deepcopy(new.get("context")) if new else None,
        })
    summary, recheck_ids = _ledger_summary(rows)
    ledger_sha = _ledger_sha256(
        old_source_sha, new_source_sha, old_table_sha, new_table_sha, rows)
    patch_id = new_meta.get("patch_id") or old_meta.get("patch_id")
    lang = _optional_lang(request.get("lang"), "request.lang")
    return {
        "schema": REVISION_LEDGER_SCHEMA,
        "patch_id": patch_id,
        "lang": lang,
        "old_source_sha256": old_source_sha,
        "new_source_sha256": new_source_sha,
        "old_table_sha256": old_table_sha,
        "new_table_sha256": new_table_sha,
        "old_defn_sha256": old_meta.get("defn_sha256"),
        "new_defn_sha256": new_meta.get("defn_sha256"),
        "rows": rows,
        "recheck": [copy.deepcopy(r) for r in rows if r["needs_recheck"]],
        "recheck_ids": recheck_ids,
        "summary": summary,
        "ledger_sha256": ledger_sha,
        "replayed": False,
        "replay": {
            "deterministic": True,
            "ledger_sha256": ledger_sha,
            "formula": (
                "sha256(canonical({old/new source+table sha256, rows: "
                "id/status/needs_recheck/old_source_sha256/new_source_sha256}))"),
        },
    }


def replay_ledger(ledger) -> dict:
    ledger = _require_mapping(ledger, "ledger")
    if ledger.get("schema") != REVISION_LEDGER_SCHEMA:
        raise errors.ValidationError(
            f"ledger.schema 必须是 {REVISION_LEDGER_SCHEMA}"
            f"（收到 {ledger.get('schema')!r}）")
    rows_raw = ledger.get("rows")
    if not isinstance(rows_raw, list):
        raise errors.ValidationError("ledger.rows 必须是列表")
    rows = []
    mismatches = []
    for idx, raw in enumerate(rows_raw):
        where = f"ledger.rows[{idx}]"
        item = _require_mapping(raw, where)
        eid = item.get("id")
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(f"{where}.id 必须是非空字符串")
        status = item.get("status")
        if status not in _STATUSES:
            raise errors.ValidationError(
                f"{where}.status 必须是 {list(_STATUSES)} 之一（收到 {status!r}）")
        needs = item.get("needs_recheck")
        if not isinstance(needs, bool):
            raise errors.ValidationError(f"{where}.needs_recheck 必须是布尔")
        old_sha = _optional_hex64(
            item.get("old_source_sha256"), f"{where}.old_source_sha256")
        new_sha = _optional_hex64(
            item.get("new_source_sha256"), f"{where}.new_source_sha256")
        expected_needs = status in ("changed_source", "moved")
        if needs != expected_needs:
            mismatches.append({
                "kind": "needs_recheck_inconsistent",
                "id": eid,
                "expected": expected_needs,
                "actual": needs,
            })
        rows.append({
            "id": eid,
            "status": status,
            "needs_recheck": needs,
            "old_source_sha256": old_sha,
            "new_source_sha256": new_sha,
        })
    old_source_sha = _optional_hex64(
        ledger.get("old_source_sha256"), "ledger.old_source_sha256")
    new_source_sha = _optional_hex64(
        ledger.get("new_source_sha256"), "ledger.new_source_sha256")
    old_table_sha = _optional_hex64(
        ledger.get("old_table_sha256"), "ledger.old_table_sha256")
    new_table_sha = _optional_hex64(
        ledger.get("new_table_sha256"), "ledger.new_table_sha256")
    for key in ("old_source_sha256", "new_source_sha256",
                "old_table_sha256", "new_table_sha256"):
        if ledger.get(key) is None:
            raise errors.ValidationError(f"ledger.{key} 缺失或不是 sha256")
    provided = ledger.get("ledger_sha256")
    if provided is None:
        # 兼容：从 replay.ledger_sha256 取值
        replay_obj = ledger.get("replay")
        if isinstance(replay_obj, dict):
            provided = replay_obj.get("ledger_sha256")
    provided = _validate_hex64(provided, "ledger.ledger_sha256")
    computed = _ledger_sha256(
        old_source_sha, new_source_sha, old_table_sha, new_table_sha, rows)
    if computed != provided:
        mismatches.append({
            "kind": "ledger_sha256_mismatch",
            "expected": computed,
            "actual": provided,
        })
    computed_summary, recheck_ids = _ledger_summary(rows)
    provided_summary = ledger.get("summary")
    if isinstance(provided_summary, dict):
        for key, value in computed_summary.items():
            if provided_summary.get(key) != value:
                mismatches.append({
                    "kind": "summary_mismatch",
                    "field": key,
                    "expected": value,
                    "actual": provided_summary.get(key),
                })
    provided_recheck = ledger.get("recheck_ids")
    if isinstance(provided_recheck, list):
        if sorted(provided_recheck) != recheck_ids:
            mismatches.append({
                "kind": "recheck_ids_mismatch",
                "expected": recheck_ids,
                "actual": sorted(provided_recheck),
            })
    return {
        "schema": REVISION_LEDGER_SCHEMA,
        "replayed": True,
        "replay_ok": not mismatches,
        "ledger_sha256": computed,
        "provided_ledger_sha256": provided,
        "old_source_sha256": old_source_sha,
        "new_source_sha256": new_source_sha,
        "old_table_sha256": old_table_sha,
        "new_table_sha256": new_table_sha,
        "rows": rows,
        "recheck_ids": recheck_ids,
        "summary": computed_summary,
        "mismatches": mismatches,
    }


def revision_ledger(request: dict) -> dict:
    have_sides = any(request.get(k) is not None for k in (
        "old", "new", "old_table", "new_table",
        "old_defn_text", "new_defn_text"))
    ledger = request.get("ledger")
    if ledger is not None and not have_sides:
        return replay_ledger(ledger)
    if not have_sides:
        raise errors.ValidationError(
            "revision_ledger 需要 old/new 快照输入，或仅给 ledger 重放")
    fresh = _compute_ledger(request)
    if ledger is not None:
        replay = replay_ledger(ledger)
        fresh["replay_check"] = {
            "replay_ok": replay["replay_ok"],
            "provided_ledger_sha256": replay["provided_ledger_sha256"],
            "matches_fresh": replay["ledger_sha256"] == fresh["ledger_sha256"],
            "mismatches": replay["mismatches"],
        }
    return fresh


# ---------------------------------------------------------------------------
# 布局/字形检查共用：文本行收集与配置
# ---------------------------------------------------------------------------

def _coalesce_request_lang(request: dict, where: str):
    lang = request.get("lang")
    language = request.get("language")
    if lang is not None:
        lang = _validate_lang(lang, f"{where}.lang")
    if language is not None:
        language = _validate_lang(language, f"{where}.language")
    if lang is not None and language is not None and lang != language:
        raise errors.ValidationError(
            f"{where}.lang={lang!r} 与 {where}.language={language!r} 冲突")
    return lang or language


def _normalize_check_options(request: dict, where: str) -> dict:
    mode = request.get("mode", "auto")
    if not isinstance(mode, str) or mode not in (
            "auto", "source", "translation"):
        raise errors.ValidationError(
            f"{where}.mode 必须是 auto|source|translation（收到 {mode!r}）")
    font = request.get("font")
    if font is not None and font not in ("pixel_ascii", "typer31_cjk"):
        raise errors.ValidationError(
            f"{where}.font 必须是 pixel_ascii|typer31_cjk（收到 {font!r}）")
    line_width = request.get("line_width")
    if line_width is not None:
        line_width = _require_int(line_width, f"{where}.line_width", minimum=1)
    cjk = request.get("cjk")
    if cjk is not None:
        cjk = _require_bool(cjk, f"{where}.cjk")
    glyph_set = _normalize_glyph_chars(
        request.get("glyph_chars"), f"{where}.glyph_chars")
    return {
        "mode": mode, "font": font, "line_width": line_width,
        "cjk": cjk, "glyph_set": glyph_set,
        "glyph_chars_provided": glyph_set is not None,
    }


def _normalize_glyph_chars(value, where: str):
    try:
        return visual._text_normalize_glyph_chars(value, where)
    except errors.ValidationError as exc:
        raise errors.ValidationError(f"{where}: {exc}") from None


def _check_text_rows(request: dict, where: str):
    """收集用于 layout/font/asset 的检查行（source/text/lang 齐备）。"""
    _reject_mixed_source_input(request, where)
    requested_lang = None
    if where in ("layout_check", "font_check"):
        requested_lang = _coalesce_request_lang(request, where)
    elif request.get("lang") is not None:
        requested_lang = _validate_lang(request.get("lang"), f"{where}.lang")
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    meta = {"patch_id": None, "lang": requested_lang}
    if has_defn:
        bundle = _load_source_bundle(request)
        bmeta = _bundle_meta(bundle)
        meta["patch_id"] = bmeta["patch_id"]
        source_entries = []
        for desc in bundle:
            source_entries.extend(_extract_defn_entries(desc))
        tkey, tpayload = _pick_one_payload(
            request, ("translations", "table"), where, required=False)
        trans_map = {}
        raw_rows = []
        if tpayload is not None:
            raw_rows, _rmeta = _normalize_multilang_rows(
                tpayload, f"{where}.{tkey}", default_lang=requested_lang)
            for row in raw_rows:
                _parse_id(row["id"], f"{where}.{tkey}[{row['index']}]")
            trans_map = _translation_map_from_rows(
                raw_rows, f"{where}.{tkey}")
        row_langs = sorted({r["lang"] for r in raw_rows
                            if r["lang"] is not None})
        if requested_lang is not None:
            chosen_langs = [requested_lang]
        elif row_langs:
            chosen_langs = row_langs
        else:
            chosen_langs = None
        rows = []
        for entry in source_entries:
            entry_slang = entry.get("source_lang") or bmeta["source_lang"]
            langs = chosen_langs if chosen_langs is not None else [entry_slang]
            for lang in langs:
                lang = lang or entry_slang
                text = trans_map.get(entry["id"], {}).get(lang)
                if not (isinstance(text, str) and text.strip()):
                    text = None
                row = copy.deepcopy(entry)
                row["source_lang"] = entry_slang
                row["lang"] = lang
                row["text"] = text
                rows.append(row)
        rows = _apply_chapter_filter(
            rows, _optional_chapter(request.get("chapter"),
                                    f"{where}.chapter"))
        return rows, meta

    entries_key = None
    if request.get("entries") is not None:
        entries_key = "entries"
    if request.get("texts") is not None:
        if entries_key is not None:
            raise errors.ValidationError(
                f"{where} 同时提供 entries 与 texts，请只给一个")
        entries_key = "texts"
    if entries_key is not None:
        rows = _normalize_direct_entries(
            request.get(entries_key), f"{where}.{entries_key}",
            request_lang=requested_lang)
        filtered = []
        for row in rows:
            if requested_lang is not None:
                if row.get("lang") is None:
                    row["lang"] = requested_lang
                elif row.get("lang") != requested_lang:
                    continue
            chosen = row["text"] if isinstance(row["text"], str) \
                and row["text"].strip() else row.get("source")
            if row.get("lang") is None:
                row["lang"] = _infer_lang_from_text(chosen or "")
            filtered.append(row)
        filtered = _apply_chapter_filter(
            filtered, _optional_chapter(request.get("chapter"),
                                        f"{where}.chapter"))
        return filtered, meta

    tkey, tpayload = _pick_one_payload(
        request, ("table", "translations", "source_table"), where,
        required=True)
    raw_rows, table_lang, tmeta = _payload_rows(tpayload, f"{where}.{tkey}")
    meta["patch_id"] = _table_patch_id(tmeta)
    out = []
    for idx, raw in enumerate(raw_rows):
        item = _require_mapping(raw, f"{where}.{tkey}[{idx}]")
        eid = item.get("id")
        if eid is None:
            eid = f"node:{idx}"
        elif isinstance(eid, str):
            _parse_id(eid, f"{where}.{tkey}[{idx}]")
        else:
            raise errors.ValidationError(
                f"{where}.{tkey}[{idx}].id 必须是非空字符串")
        source = item.get("source")
        if source is not None and not isinstance(source, str):
            raise errors.ValidationError(
                f"{where}.{tkey}[{idx}].source 必须是字符串或 null")
        text = item.get("text")
        if text is not None and not isinstance(text, str):
            raise errors.ValidationError(
                f"{where}.{tkey}[{idx}].text 必须是字符串或 null")
        if source is None and text is None:
            raise errors.ValidationError(
                f"{where}.{tkey}[{idx}] 需要 text 或 source 字符串")
        row_lang = item.get("lang")
        if row_lang is not None:
            row_lang = _validate_lang(row_lang, f"{where}.{tkey}[{idx}].lang")
        row_lang = row_lang or table_lang
        if requested_lang is not None:
            if row_lang is None:
                row_lang = requested_lang
            elif row_lang != requested_lang:
                continue
        ctx = item.get("context")
        if ctx is not None and not isinstance(ctx, dict):
            raise errors.ValidationError(
                f"{where}.{tkey}[{idx}].context 必须是 JSON 对象或 null")
        info = _id_info_optional(eid)
        npc = item.get("npc") or info["npc"]
        field = item.get("field") or info["field"]
        chapter = item.get("chapter")
        if chapter is not None:
            _validate_chapter_label(chapter, f"{where}.{tkey}[{idx}].chapter")
        else:
            chapter = info["chapter"]
        room = item.get("room", item.get("scene"))
        if room is None and ctx is not None:
            room = ctx.get("room")
        room_name = item.get("room_name")
        if room_name is None and ctx is not None:
            room_name = ctx.get("room_name")
        chosen = text if isinstance(text, str) and text.strip() else source
        if row_lang is None:
            row_lang = _infer_lang_from_text(chosen or "")
        out.append({
            "id": eid, "npc": npc, "field": field, "chapter": chapter,
            "room": room, "room_name": room_name, "scene": item.get("scene"),
            "lang": row_lang, "source": source, "text": text,
            "source_sha256": _sha256_text(source) if source is not None
            else None,
            "marks": _marks_from_text(source) if source is not None else [],
            "context": copy.deepcopy(ctx) if ctx is not None else None,
        })
    out = _apply_chapter_filter(
        out, _optional_chapter(request.get("chapter"), f"{where}.chapter"))
    return out, meta


def _apply_chapter_filter(rows: list, chapter_filter) -> list:
    if chapter_filter is None:
        return rows
    if not any(r.get("chapter") is not None for r in rows):
        return rows
    return [r for r in rows if r.get("chapter") == chapter_filter]


def _choose_raw(row: dict, mode: str, where: str):
    source = row.get("source")
    text = row.get("text")
    if mode == "source":
        raw = source if isinstance(source, str) else text
        if raw is None:
            raise errors.ValidationError(
                f"{where}: 节点 {row.get('id')!r} 缺少可检查文本")
        return raw, "source", False
    if mode == "translation":
        if isinstance(text, str) and text.strip():
            return text, "translation", False
        if isinstance(source, str):
            return source, "source", True
        if isinstance(text, str):
            return text, "translation", False
        raise errors.ValidationError(
            f"{where}: 节点 {row.get('id')!r} 缺少可检查文本")
    if isinstance(text, str) and text.strip():
        return text, "translation", False
    if isinstance(source, str):
        return source, "source", False
    if isinstance(text, str):
        return text, "translation", False
    raise errors.ValidationError(
        f"{where}: 节点 {row.get('id')!r} 缺少可检查文本")


def _gate_config(request: dict, row: dict, options: dict, where: str) -> dict:
    raw, text_source, source_fallback = _choose_raw(
        row, options["mode"], where)
    lang = row.get("lang")
    if lang is None:
        lang = _infer_lang_from_text(raw)
    nonascii = any(ord(ch) > 127 and not ch.isspace() for ch in raw)
    if lang in ("zh", "mixed"):
        cjk_default = True
        default_font = "typer31_cjk"
        default_width = LAYOUT_DEFAULT_WIDTH_ZH
    elif lang == "en":
        cjk_default = False
        default_font = "pixel_ascii"
        default_width = LAYOUT_DEFAULT_WIDTH_EN
    else:
        cjk_default = nonascii
        default_font = "typer31_cjk" if nonascii else "pixel_ascii"
        default_width = (LAYOUT_DEFAULT_WIDTH_ZH if nonascii
                         else LAYOUT_DEFAULT_WIDTH_EN)
    cjk = options["cjk"] if options["cjk"] is not None else cjk_default
    font = options["font"] if options["font"] is not None else default_font
    line_width = (options["line_width"] if options["line_width"] is not None
                  else default_width)
    profile_language = (lang if lang in ("zh", "mixed", "en")
                        else ("zh" if cjk else "en"))
    return {
        "raw": raw,
        "text_source": text_source,
        "source_fallback": source_fallback,
        "language": lang,
        "profile_language": profile_language,
        "font": font,
        "line_width": line_width,
        "cjk": cjk,
        "glyph_set": options["glyph_set"],
        "glyph_chars_provided": options["glyph_chars_provided"],
    }


def _analyze_raw_text(raw: str, *, config: dict, source=None, text=None) -> dict:
    language = config["language"]
    profile_language = config["profile_language"]
    font = config["font"]
    line_width = config["line_width"]
    glyph_set = config["glyph_set"]
    cjk = config["cjk"]
    tokens, parse_errors = visual._text_tokenize(raw)
    parse_errors = sorted(
        parse_errors, key=lambda e: (e["offset"], e["sequence"],
                                     e["message"]))
    pages = visual._text_pages(raw, tokens, line_width, font, glyph_set)
    all_lines = [ln for pg in pages for ln in pg["lines"]]
    overflow_lines = sum(1 for ln in all_lines if ln["overflow"])
    max_len = max((ln["length"] for ln in all_lines), default=0)
    missing_union = set()
    unknown_missing = False
    for line in all_lines:
        mg = line["missing_glyphs"]
        if mg is None:
            unknown_missing = True
        else:
            missing_union.update(mg)
    node_missing = None if unknown_missing else sorted(missing_union)
    visible_all = visual._text_strip_controls(raw)
    missing_counts = {}
    if node_missing is not None:
        for ch in node_missing:
            missing_counts[ch] = visible_all.count(ch)
    wrap = visual._text_build_wrap_analysis(
        raw, line_width, profile_language, font, glyph_set, cjk)
    suggestion = None
    if overflow_lines > 0:
        wrapped = storyline_commands._wrap_text_for_box(raw, line_width)
        wtokens, _werrs = visual._text_tokenize(wrapped)
        wpages = visual._text_pages(
            wrapped, wtokens, line_width, font, glyph_set)
        w_overflow = sum(
            1 for pg in wpages for ln in pg["lines"] if ln["overflow"])
        suggestion = {
            "basis": (
                "B03 同源 storyline.commands._wrap_text_for_box / "
                "cmds.cjk.cjk_wrap_text 均匀步距规则"
                f"（每行上限 {line_width} 字符；显式 &、/%% 与 \\C 行保留）"),
            "line_width": line_width,
            "wrapped_text": wrapped,
            "changed": wrapped != raw,
            "overflow_lines_after": w_overflow,
            "raw_preserved": True,
            "note": "建议文本仅作参考，不替换原始文本；raw 字段完整保留",
        }
    hints = []
    if overflow_lines > 0:
        hints.append(
            f"文本有 {overflow_lines} 行超过行宽 {line_width}（按 writer "
            "一格一字符模型）：建议在语义停顿处插入 & 换行或 / 分页；"
            "原文本 raw 已原样保留")
    if wrap.get("applied") and wrap.get("changed"):
        hints.append(
            f"CJK 构建期 B03 折行可按 line_width={line_width} 重排"
            f"（折行后溢出 {wrap.get('overflow_lines', 0)} 行）；"
            "建议文本见 suggestion")
    if len(pages) > 1:
        hints.append(
            f"文本共 {len(pages)} 页（由 / 或 /%% 分页）：核对分页位置与末页"
            "终止符 /%%")
    if parse_errors:
        hints.append(
            f"控制序列解析发现 {len(parse_errors)} 处错误：请对照 "
            "marker_check 的 offset 与周边片段修正")
    warnings = []
    if font == "typer31_cjk" and glyph_set is None:
        warnings.append(
            "未提供字形清单 glyph_chars：typer31_cjk 仅确认 ASCII 覆盖，"
            "missing_glyphs 为 null（未知，未校验 CJK 字形）")
    if config["source_fallback"]:
        warnings.append("译文为空或缺失，已回退源文本检查")
    if not cjk and font == "typer31_cjk":
        warnings.append("cjk=false 时显式指定 typer31_cjk：已按指定字体检查")
    return {
        "raw": raw,
        "raw_preserved": True,
        "text_source": config["text_source"],
        "source_fallback": config["source_fallback"],
        "source": source,
        "text": text,
        "language": language,
        "profile_language": profile_language,
        "font": font,
        "line_width": line_width,
        "cjk": cjk,
        "glyph_chars_provided": glyph_set is not None,
        "pages": pages,
        "page_count": len(pages),
        "line_count": len(all_lines),
        "overflow": overflow_lines > 0,
        "overflow_lines": overflow_lines,
        "max_line_length": max_len,
        "missing_glyphs": node_missing,
        "missing_glyphs_known": node_missing is not None,
        "missing_glyph_counts": missing_counts,
        "parse_errors": parse_errors,
        "marks": _marks_from_text(raw),
        "wrap": wrap,
        "suggestion": suggestion,
        "hints": hints,
        "warnings": warnings,
    }


def _layout_node_from_row(row: dict, request: dict, options: dict,
                          where: str) -> dict:
    config = _gate_config(request, row, options, where)
    node = _analyze_raw_text(
        config["raw"], config=config,
        source=row.get("source"), text=row.get("text"))
    node.update({
        "id": row["id"],
        "npc": row.get("npc"),
        "field": row.get("field"),
        "room": row.get("room"),
        "chapter": row.get("chapter"),
        "lang": node["language"],
    })
    return node


def layout_check(request: dict) -> dict:
    options = _normalize_check_options(request, "layout_check")
    rows, meta = _check_text_rows(request, "layout_check")
    nodes = [_layout_node_from_row(row, request, options, "layout_check")
             for row in rows]
    overflow_nodes = sum(1 for n in nodes if n["overflow"])
    page_nodes = sum(1 for n in nodes if n["page_count"] > 1)
    missing_nodes = sum(
        1 for n in nodes
        if n["missing_glyphs"] is not None and n["missing_glyphs"])
    unknown_nodes = sum(1 for n in nodes if n["missing_glyphs"] is None)
    parse_error_nodes = sum(1 for n in nodes if n["parse_errors"])
    warnings_count = sum(len(n["warnings"]) for n in nodes)
    return {
        "schema": LAYOUT_SCHEMA,
        "patch_id": meta.get("patch_id"),
        "lang": options_lang(request),
        "mode": options["mode"],
        "font": options["font"],
        "line_width": options["line_width"],
        "glyph_chars_provided": options["glyph_chars_provided"],
        "nodes": nodes,
        "summary": {
            "nodes": len(nodes),
            "overflow_nodes": overflow_nodes,
            "overflow_lines": sum(n["overflow_lines"] for n in nodes),
            "page_nodes": page_nodes,
            "missing_glyph_nodes": missing_nodes,
            "unknown_glyph_nodes": unknown_nodes,
            "parse_error_nodes": parse_error_nodes,
            "warnings": warnings_count,
        },
        "raw_preserved": True,
        "basis": (
            "B03 同源 storyline.commands._wrap_text_for_box / "
            "cmds.cjk.cjk_wrap_text（writer 均匀步距，一行一格）；"
            "visual._text_pages/_text_tokenize 同源控制序列与字形检查"),
    }


def options_lang(request: dict):
    if request.get("lang") is not None:
        return _validate_lang(request.get("lang"), "request.lang")
    if request.get("language") is not None:
        return _validate_lang(request.get("language"), "request.language")
    return None


def font_check(request: dict) -> dict:
    options = _normalize_check_options(request, "font_check")
    rows, meta = _check_text_rows(request, "font_check")
    nodes = []
    missing_all = set()
    unknown_ids = []
    for row in rows:
        node = _layout_node_from_row(row, request, options, "font_check")
        mg = node["missing_glyphs"]
        details = []
        if mg is None:
            coverage = "unknown"
            unknown_ids.append(row["id"])
        elif mg:
            coverage = "missing"
            missing_all.update(mg)
            counts = node["missing_glyph_counts"]
            details = [
                {
                    "char": ch,
                    "codepoint": f"U+{ord(ch):04X}",
                    "occurrences": counts.get(ch, 0),
                }
                for ch in mg
            ]
        else:
            coverage = "complete"
        node.update({
            "coverage_status": coverage,
            "missing_glyph_details": details,
        })
        nodes.append(node)
    missing_list = sorted(missing_all)
    by_glyph = defaultdict(lambda: {"nodes": set(), "langs": set()})
    for node in nodes:
        for ch in (node["missing_glyphs"] or []):
            by_glyph[ch]["nodes"].add(node["id"])
            by_glyph[ch]["langs"].add(node["lang"])
    demand_entries = []
    for ch in missing_list:
        cp = f"U+{ord(ch):04X}"
        info = by_glyph[ch]
        demand_entries.append({
            "id": f"glyph:{cp}",
            "type": "glyph",
            "char": ch,
            "codepoint": cp,
            "status": "missing",
            "nodes": sorted(info["nodes"]),
            "langs": sorted(info["langs"]),
            "suggestion": (
                f"将字形 {ch}（{cp}）加入字体图集/字形清单 glyphs.json，"
                "并重跑 font_check 确认覆盖"),
        })
    complete = sum(1 for n in nodes if n["coverage_status"] == "complete")
    missing_nodes = sum(
        1 for n in nodes if n["coverage_status"] == "missing")
    return {
        "schema": FONT_SCHEMA,
        "patch_id": meta.get("patch_id"),
        "lang": options_lang(request),
        "mode": options["mode"],
        "font": options["font"],
        "line_width": options["line_width"],
        "glyph_chars_provided": options["glyph_chars_provided"],
        "nodes": nodes,
        "missing_glyphs": missing_list,
        "unknown_nodes": sorted(unknown_ids),
        "demand_entries": demand_entries,
        "summary": {
            "nodes": len(nodes),
            "nodes_complete": complete,
            "nodes_missing_glyph": missing_nodes,
            "nodes_unknown": len(unknown_ids),
            "missing_glyph_count": len(missing_list),
            "missing_glyphs": missing_list,
        },
        "raw_preserved": True,
    }


# ---------------------------------------------------------------------------
# asset_demand_report
# ---------------------------------------------------------------------------

def _filter_values(request: dict, keys, where: str, *,
                   allowed=None, lang_values=False) -> list:
    vals = []
    for key in keys:
        if request.get(key) is None:
            continue
        value = request.get(key)
        if isinstance(value, str):
            items = [value]
        elif isinstance(value, list):
            items = []
            for idx, item in enumerate(value):
                if not isinstance(item, str) or not item:
                    raise errors.ValidationError(
                        f"request.{key}[{idx}] 必须是非空字符串")
                items.append(item)
        else:
            raise errors.ValidationError(
                f"request.{key} 必须是字符串或字符串列表"
                f"（收到 {type(value).__name__}）")
        for item in items:
            if allowed is not None and item not in allowed:
                raise errors.ValidationError(
                    f"request.{key}={item!r} 不在允许集合 {list(allowed)}")
            if lang_values:
                _validate_lang(item, f"request.{key}")
            vals.append(item)
    if not vals:
        return None
    return sorted(set(vals))


def asset_demand_report(request: dict) -> dict:
    options = _normalize_check_options(request, "asset_demand_report")
    rows, meta = _check_text_rows(request, "asset_demand_report")
    chapter_filter = _optional_chapter(request.get("chapter"),
                                       "request.chapter")
    rows = _apply_chapter_filter(rows, chapter_filter)
    fields_filter = _filter_values(
        request, ("fields", "field"), "asset_demand_report", allowed=FIELDS)
    scenes_filter = _filter_values(
        request, ("scenes", "scene"), "asset_demand_report")
    langs_filter = _filter_values(
        request, ("langs", "lang"), "asset_demand_report", lang_values=True)
    npc_filter = _filter_values(
        request, ("npc",), "asset_demand_report")

    def match_row(row):
        if fields_filter is not None and row.get("field") not in fields_filter:
            return False
        if scenes_filter is not None:
            scene = row.get("room") or row.get("room_name") or "unassigned"
            if scene not in scenes_filter \
                    and row.get("room_name") not in scenes_filter:
                return False
        if langs_filter is not None and row.get("lang") not in langs_filter:
            return False
        if npc_filter is not None and row.get("npc") not in npc_filter:
            return False
        return True

    selected = [r for r in rows if match_row(r)]
    glyph_info = defaultdict(lambda: {
        "scenes": set(), "langs": set(), "fields": set(),
        "npcs": set(), "nodes": set(), "occurrences": 0,
        "chapters": set(),
    })
    scene_info = {}
    lang_info = {}
    unknown_nodes = []
    unverified = set()
    nodes_with_missing = 0
    for row in selected:
        config = _gate_config(request, row, options, "asset_demand_report")
        raw = config["raw"]
        visible = visual._text_strip_controls(raw)
        font = config["font"]
        line_width = config["line_width"]
        missing = visual._text_missing_glyphs(
            visible, font, config["glyph_set"])
        scene = row.get("room") or row.get("room_name") or "unassigned"
        row_lang = row.get("lang") or config["language"]
        field = row.get("field")
        if missing is None:
            unknown_nodes.append(row["id"])
            for ch in visible:
                if ord(ch) > 127 and not ch.isspace():
                    unverified.add(ch)
            continue
        if not missing:
            continue
        nodes_with_missing += 1
        s_entry = scene_info.setdefault(scene, {
            "scene": scene,
            "room_name": row.get("room_name"),
            "langs": set(),
            "missing_glyphs": set(),
            "fields": set(),
            "nodes": set(),
            "demand_ids": set(),
        })
        l_entry = lang_info.setdefault(row_lang, {
            "lang": row_lang,
            "missing_glyphs": set(),
            "scenes": set(),
            "fields": set(),
            "nodes": set(),
            "demand_ids": set(),
        })
        for ch in missing:
            cp = f"U+{ord(ch):04X}"
            demand_id = f"glyph:{cp}"
            occ = visible.count(ch)
            g = glyph_info[ch]
            g["scenes"].add(scene)
            g["langs"].add(row_lang)
            if field is not None:
                g["fields"].add(field)
            if row.get("npc") is not None:
                g["npcs"].add(row.get("npc"))
            g["nodes"].add(row["id"])
            g["occurrences"] += occ
            if row.get("chapter") is not None:
                g["chapters"].add(row.get("chapter"))
            s_entry["langs"].add(row_lang)
            s_entry["missing_glyphs"].add(ch)
            if field is not None:
                s_entry["fields"].add(field)
            s_entry["nodes"].add(row["id"])
            s_entry["demand_ids"].add(demand_id)
            l_entry["missing_glyphs"].add(ch)
            l_entry["scenes"].add(scene)
            if field is not None:
                l_entry["fields"].add(field)
            l_entry["nodes"].add(row["id"])
            l_entry["demand_ids"].add(demand_id)

    by_glyph = []
    demand_entries = []
    for ch in sorted(glyph_info, key=lambda c: (ord(c), c)):
        g = glyph_info[ch]
        cp = f"U+{ord(ch):04X}"
        item = {
            "id": f"glyph:{cp}",
            "glyph": ch,
            "char": ch,
            "codepoint": cp,
            "scenes": sorted(g["scenes"]),
            "langs": sorted(g["langs"]),
            "fields": sorted(g["fields"]),
            "npcs": sorted(g["npcs"]),
            "nodes": sorted(g["nodes"]),
            "chapters": sorted(g["chapters"]),
            "occurrences": g["occurrences"],
            "count": len(g["nodes"]),
        }
        by_glyph.append(item)
        demand_entries.append({
            "id": f"glyph:{cp}",
            "type": "glyph",
            "char": ch,
            "glyph": ch,
            "codepoint": cp,
            "status": "missing",
            "scenes": sorted(g["scenes"]),
            "langs": sorted(g["langs"]),
            "fields": sorted(g["fields"]),
            "npcs": sorted(g["npcs"]),
            "nodes": sorted(g["nodes"]),
            "chapters": sorted(g["chapters"]),
            "occurrences": g["occurrences"],
            "suggestion": (
                f"在字体图集/字形清单补充 {ch}（{cp}）；涉及场景 "
                f"{', '.join(sorted(g['scenes'])) or '未标注'}，语种 "
                f"{', '.join(sorted(g['langs'])) or '未标注'}"),
        })
    by_scene = []
    for scene in sorted(scene_info):
        s = scene_info[scene]
        by_scene.append({
            "scene": scene,
            "room_name": s["room_name"],
            "langs": sorted(s["langs"]),
            "missing_glyphs": sorted(s["missing_glyphs"]),
            "glyphs": [f"U+{ord(c):04X}"
                       for c in sorted(s["missing_glyphs"], key=ord)],
            "fields": sorted(s["fields"]),
            "nodes": sorted(s["nodes"]),
            "demand_ids": sorted(s["demand_ids"]),
            "missing_count": len(s["missing_glyphs"]),
        })
    by_lang = []
    for lang in sorted(lang_info):
        l = lang_info[lang]
        by_lang.append({
            "lang": lang,
            "missing_glyphs": sorted(l["missing_glyphs"]),
            "glyphs": [f"U+{ord(c):04X}"
                       for c in sorted(l["missing_glyphs"], key=ord)],
            "scenes": sorted(l["scenes"]),
            "fields": sorted(l["fields"]),
            "nodes": sorted(l["nodes"]),
            "demand_ids": sorted(l["demand_ids"]),
            "missing_count": len(l["missing_glyphs"]),
        })
    filters = {
        "fields": fields_filter,
        "scenes": scenes_filter,
        "langs": langs_filter,
        "npc": npc_filter,
        "chapter": chapter_filter,
    }
    return {
        "schema": ASSET_DEMAND_SCHEMA,
        "patch_id": meta.get("patch_id"),
        "lang": options_lang(request)
        if request.get("lang") is not None else None,
        "font": options["font"] or "auto",
        "line_width": options["line_width"] or "auto",
        "glyph_chars_provided": options["glyph_chars_provided"],
        "filters": filters,
        "by_scene": by_scene,
        "by_lang": by_lang,
        "by_glyph": by_glyph,
        "demand_entries": demand_entries,
        "unknown_nodes": sorted(unknown_nodes),
        "unverified_glyphs": sorted(unverified),
        "summary": {
            "rows_total": len(rows),
            "nodes_selected": len(selected),
            "nodes_with_missing": nodes_with_missing,
            "nodes_unknown": len(unknown_nodes),
            "missing_glyph_count": len(by_glyph),
            "demand_count": len(demand_entries),
            "scene_count": len(by_scene),
            "lang_count": len(by_lang),
        },
        "notes": [
            "缺字与素材需求为静态汇总：按 B03/visual 同源字形覆盖模型计算"
            "（ASCII 0x20-0x7E 恒可用；typer31_cjk 另需 glyph_chars 确认）；"
            "实机图集/渲染仍需前台验证",
            "素材管理可按 filters / by_scene / by_lang / by_glyph / "
            "demand_entries 对接",
        ],
    }


# ---------------------------------------------------------------------------
# marker_check / 控制标记比较
# ---------------------------------------------------------------------------

def _token_meta(tok: dict) -> dict:
    return {
        "offset": tok["offset"],
        "sequence": tok["sequence"],
        "kind": tok["kind"],
    }


def _diff_marker_tokens(s_tokens: list, t_tokens: list,
                        source_text: str, target_text: str):
    s_tokens = sorted(s_tokens, key=lambda t: (t["offset"], t["sequence"]))
    t_tokens = sorted(t_tokens, key=lambda t: (t["offset"], t["sequence"]))
    s_seqs = [t["sequence"] for t in s_tokens]
    t_seqs = [t["sequence"] for t in t_tokens]
    matcher = difflib.SequenceMatcher(a=s_seqs, b=t_seqs, autojunk=False)
    matched_s = set()
    matched_t = set()
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                matched_s.add(i1 + k)
                matched_t.add(j1 + k)
    unmatched_s = [i for i in range(len(s_tokens)) if i not in matched_s]
    unmatched_t = [j for j in range(len(t_tokens)) if j not in matched_t]
    s_counts = Counter(s_seqs)
    t_counts = Counter(t_seqs)
    surplus_s = {
        seq: s_counts[seq] - t_counts.get(seq, 0)
        for seq in s_counts if s_counts[seq] > t_counts.get(seq, 0)
    }
    surplus_t = {
        seq: t_counts[seq] - s_counts.get(seq, 0)
        for seq in t_counts if t_counts[seq] > s_counts.get(seq, 0)
    }
    missing = []
    leftover_s = []
    for i in unmatched_s:
        tok = s_tokens[i]
        seq = tok["sequence"]
        if surplus_s.get(seq, 0) > 0:
            surplus_s[seq] -= 1
            missing.append({
                "sequence": seq,
                "kind": tok["kind"],
                "offset": tok["offset"],
                "source_offset": tok["offset"],
                "target_offset": None,
                "source_snippet": _snippet(source_text, tok["offset"], len(seq)),
                "target_snippet": None,
                "message": (
                    f"译文缺少控制标记 {seq}（原文 offset {tok['offset']}）"),
            })
        else:
            leftover_s.append(i)
    extra = []
    leftover_t = []
    for j in unmatched_t:
        tok = t_tokens[j]
        seq = tok["sequence"]
        if surplus_t.get(seq, 0) > 0:
            surplus_t[seq] -= 1
            extra.append({
                "sequence": seq,
                "kind": tok["kind"],
                "offset": tok["offset"],
                "source_offset": None,
                "target_offset": tok["offset"],
                "source_snippet": None,
                "target_snippet": _snippet(target_text, tok["offset"], len(seq)),
                "message": (
                    f"译文多出控制标记 {seq}（译文 offset {tok['offset']}）"),
            })
        else:
            leftover_t.append(j)
    misplaced = []
    t_pool = defaultdict(deque)
    for j in leftover_t:
        t_pool[t_seqs[j]].append(j)
    for i in leftover_s:
        seq = s_seqs[i]
        pool = t_pool.get(seq)
        if not pool:
            continue
        j = pool.popleft()
        st = s_tokens[i]
        tt = t_tokens[j]
        misplaced.append({
            "sequence": seq,
            "kind": st["kind"],
            "offset": tt["offset"],
            "source_offset": st["offset"],
            "target_offset": tt["offset"],
            "source_snippet": _snippet(source_text, st["offset"], len(seq)),
            "target_snippet": _snippet(target_text, tt["offset"], len(seq)),
            "message": (
                f"控制标记 {seq} 位置/顺序与原文不一致（原文 offset "
                f"{st['offset']}，译文 offset {tt['offset']}）"),
        })
    missing.sort(key=lambda x: (x["offset"], x["sequence"]))
    extra.sort(key=lambda x: (x["offset"], x["sequence"]))
    misplaced.sort(key=lambda x: (x["source_offset"], x["target_offset"],
                                  x["sequence"]))
    return missing, extra, misplaced


def _marker_compare(source: str, target: str) -> dict:
    s_tokens, s_errors = visual._text_tokenize(source)
    t_tokens, t_errors = visual._text_tokenize(target)
    missing, extra, misplaced = _diff_marker_tokens(
        s_tokens, t_tokens, source, target)
    errors = []
    for side, errs, text in (("source", s_errors, source),
                             ("target", t_errors, target)):
        for err in sorted(errs, key=lambda e: (
                e["offset"], e["sequence"], e["message"])):
            errors.append({
                "side": side,
                "offset": err["offset"],
                "sequence": err["sequence"],
                "message": err["message"],
                "snippet": _snippet(text, err["offset"], len(err["sequence"])),
            })
    errors.sort(key=lambda e: (
        e["side"], e["offset"], e["sequence"], e["message"]))
    s_meta = [_token_meta(t) for t in
              sorted(s_tokens, key=lambda x: (x["offset"], x["sequence"]))]
    t_meta = [_token_meta(t) for t in
              sorted(t_tokens, key=lambda x: (x["offset"], x["sequence"]))]
    equal = (
        [t["sequence"] for t in s_meta] == [t["sequence"] for t in t_meta]
        and not missing and not extra and not misplaced and not errors
    )
    return {
        "source_marks": s_meta,
        "target_marks": t_meta,
        "missing": missing,
        "extra": extra,
        "misplaced": misplaced,
        "errors": errors,
        "equal": equal,
    }


def _structural_marker_compare(source: str, target: str) -> dict:
    s_tokens, s_errors = visual._text_tokenize(source)
    t_tokens, t_errors = visual._text_tokenize(target)
    s_struct = [t for t in s_tokens if t["sequence"] in STRUCTURAL_MARKERS]
    t_struct = [t for t in t_tokens if t["sequence"] in STRUCTURAL_MARKERS]
    missing, extra, misplaced = _diff_marker_tokens(
        s_struct, t_struct, source, target)
    errors = []
    for side, errs, text in (("source", s_errors, source),
                             ("target", t_errors, target)):
        for err in sorted(errs, key=lambda e: (
                e["offset"], e["sequence"], e["message"])):
            errors.append({
                "side": side,
                "offset": err["offset"],
                "sequence": err["sequence"],
                "message": err["message"],
                "snippet": _snippet(text, err["offset"], len(err["sequence"])),
            })
    errors.sort(key=lambda e: (
        e["side"], e["offset"], e["sequence"], e["message"]))
    equal = not missing and not extra and not misplaced and not errors
    return {
        "source_marks": [_token_meta(t) for t in s_struct],
        "target_marks": [_token_meta(t) for t in t_struct],
        "missing": missing,
        "extra": extra,
        "misplaced": misplaced,
        "errors": errors,
        "equal": equal,
    }


def _marker_node(eid: str, *, npc=None, field=None, chapter=None, lang=None,
                 source: str, target_raw) -> dict:
    target_missing = (
        target_raw is None
        or (isinstance(target_raw, str) and not target_raw.strip()))
    target_text = "" if target_missing else target_raw
    cmp = _marker_compare(source, target_text)
    node = {
        "id": eid,
        "npc": npc,
        "field": field,
        "chapter": chapter,
        "lang": lang,
        "source": source,
        "target": None if target_missing else target_text,
        "target_text_used": target_text,
        "untranslated": target_missing,
    }
    node.update(cmp)
    if target_missing:
        node["equal"] = False
    return node


def _marker_nodes_from_request(request: dict):
    _reject_mixed_source_input(request, "marker_check")
    meta = {"patch_id": None, "lang": None}
    req_lang = _optional_lang(request.get("lang"), "request.lang")
    meta["lang"] = req_lang
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    if has_defn:
        loaded = _load_source_rows_and_translations(
            request, where="marker_check")
        source_entries = loaded["source_entries"]
        trans_map = loaded["trans_map"]
        meta["patch_id"] = loaded["meta"].get("patch_id")
        if req_lang is not None:
            chosen = [req_lang]
        else:
            langs = sorted({lang for id_map in trans_map.values()
                            for lang in id_map})
            if langs:
                chosen = langs
            else:
                chosen = sorted({e.get("source_lang") or "en"
                                 for e in source_entries})
        nodes = []
        for entry in source_entries:
            for lang in chosen:
                target = trans_map.get(entry["id"], {}).get(lang)
                nodes.append(_marker_node(
                    entry["id"], npc=entry.get("npc"),
                    field=entry.get("field"),
                    chapter=entry.get("chapter"), lang=lang,
                    source=entry["source"], target_raw=target))
        chapter_filter = _optional_chapter(
            request.get("chapter"), "request.chapter")
        if chapter_filter is not None and any(
                n.get("chapter") is not None for n in nodes):
            nodes = [n for n in nodes if n.get("chapter") == chapter_filter]
        return nodes, meta
    if request.get("entries") is not None or request.get("pairs") is not None:
        if request.get("entries") is not None and request.get("pairs") is not None:
            raise errors.ValidationError(
                "request 同时提供 entries 与 pairs，请只给一个")
        if request.get("source") is not None or request.get("target") is not None:
            raise errors.ValidationError(
                "request 同时提供 entries/pairs 与 source/target，请只给一种输入")
        key = "entries" if request.get("entries") is not None else "pairs"
        rows = _require_list(request.get(key), f"request.{key}")
        nodes = []
        for idx, raw in enumerate(rows):
            where = f"request.{key}[{idx}]"
            item = _require_mapping(raw, where)
            source = item.get("source")
            if source is None:
                source = item.get("source_text")
            if not isinstance(source, str):
                raise errors.ValidationError(
                    f"{where}.source 必须是字符串")
            target = item.get("target")
            if target is None and "text" in item:
                target = item.get("text")
            if target is None and "target_text" in item:
                target = item.get("target_text")
            if target is not None and not isinstance(target, str):
                raise errors.ValidationError(
                    f"{where}.target 必须是字符串或 null")
            eid = item.get("id")
            if eid is None:
                eid = f"node:{idx}"
            if not isinstance(eid, str) or not eid:
                raise errors.ValidationError(
                    f"{where}.id 必须是非空字符串")
            lang = item.get("lang")
            if lang is None:
                lang = req_lang
            else:
                lang = _validate_lang(lang, f"{where}.lang")
            info = _id_info_optional(eid)
            nodes.append(_marker_node(
                eid, npc=item.get("npc") or info["npc"],
                field=item.get("field") or info["field"],
                chapter=item.get("chapter") or info["chapter"],
                lang=lang, source=source, target_raw=target))
        chapter_filter = _optional_chapter(
            request.get("chapter"), "request.chapter")
        if chapter_filter is not None and any(
                n.get("chapter") is not None for n in nodes):
            nodes = [n for n in nodes if n.get("chapter") == chapter_filter]
        return nodes, meta
    if request.get("source") is not None:
        source = request.get("source")
        if not isinstance(source, str):
            raise errors.ValidationError("request.source 必须是字符串")
        target = request.get("target")
        if target is not None and not isinstance(target, str):
            raise errors.ValidationError("request.target 必须是字符串或 null")
        eid = request.get("id")
        if eid is None:
            eid = "node:0"
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError("request.id 必须是非空字符串")
        info = _id_info_optional(eid)
        node = _marker_node(
            eid, npc=info["npc"], field=info["field"],
            chapter=info["chapter"], lang=req_lang,
            source=source, target_raw=target)
        return [node], meta
    tkey, tpayload = _pick_one_payload(
        request, ("table", "translations"), "request", required=True)
    rows_raw, table_lang, tmeta = _payload_rows(tpayload, f"request.{tkey}")
    meta["patch_id"] = _table_patch_id(tmeta)
    nodes = []
    for idx, raw in enumerate(rows_raw):
        where = f"request.{tkey}[{idx}]"
        item = _require_mapping(raw, where)
        source = item.get("source")
        if not isinstance(source, str):
            raise errors.ValidationError(
                f"{where}.source 必须是字符串（marker_check 需要原文对照）")
        target = item.get("text")
        if target is None:
            target = item.get("target")
        if target is not None and not isinstance(target, str):
            raise errors.ValidationError(
                f"{where}.text 必须是字符串或 null")
        eid = item.get("id")
        if eid is None:
            eid = f"node:{idx}"
        if not isinstance(eid, str) or not eid:
            raise errors.ValidationError(
                f"{where}.id 必须是非空字符串")
        lang = item.get("lang")
        if lang is not None:
            lang = _validate_lang(lang, f"{where}.lang")
        lang = lang or table_lang or req_lang
        info = _id_info_optional(eid)
        nodes.append(_marker_node(
            eid, npc=item.get("npc") or info["npc"],
            field=item.get("field") or info["field"],
            chapter=item.get("chapter") or info["chapter"],
            lang=lang, source=source, target_raw=target))
    chapter_filter = _optional_chapter(
        request.get("chapter"), "request.chapter")
    if chapter_filter is not None and any(
            n.get("chapter") is not None for n in nodes):
        nodes = [n for n in nodes if n.get("chapter") == chapter_filter]
    return nodes, meta


def marker_check(request: dict) -> dict:
    nodes, meta = _marker_nodes_from_request(request)
    equal_nodes = sum(1 for n in nodes if n["equal"])
    untranslated = sum(1 for n in nodes if n["untranslated"])
    summary = {
        "nodes": len(nodes),
        "equal_nodes": equal_nodes,
        "mismatch_nodes": len(nodes) - equal_nodes,
        "missing": sum(len(n["missing"]) for n in nodes),
        "extra": sum(len(n["extra"]) for n in nodes),
        "misplaced": sum(len(n["misplaced"]) for n in nodes),
        "errors": sum(len(n["errors"]) for n in nodes),
        "untranslated_nodes": untranslated,
    }
    return {
        "schema": MARKER_SCHEMA,
        "patch_id": meta.get("patch_id"),
        "lang": meta.get("lang"),
        "nodes": nodes,
        "summary": summary,
        "compared": ["&", "/", "/%%", "\\C", "\\F", "\\E", "\\T",
                     "^N", "\\R", "\\G", "\\B"],
    }


# ---------------------------------------------------------------------------
# preview_set
# ---------------------------------------------------------------------------

def _normalize_preview_langs(request: dict) -> list:
    raw = request.get("langs")
    if raw is None:
        requested = ["zh", "en", "mixed"]
    else:
        raw = _require_list(raw, "request.langs")
        if not raw:
            raise errors.ValidationError("request.langs 不能为空列表")
        requested = []
        for idx, item in enumerate(raw):
            if not isinstance(item, str) or not item:
                raise errors.ValidationError(
                    f"request.langs[{idx}] 必须是非空字符串")
            canonical = PREVIEW_LANG_ALIASES.get(item, item)
            if canonical not in PREVIEW_LANGS:
                raise errors.ValidationError(
                    f"request.langs[{idx}]={item!r} 不支持（预览语种仅支持 "
                    f"{list(PREVIEW_LANGS)}，ascii 为 en 别名）")
            requested.append(canonical)
    selected = set(requested)
    canonical_order = [lang for lang in PREVIEW_LANGS if lang in selected]
    if not canonical_order:
        raise errors.ValidationError("request.langs 至少需要一个预览语种")
    return canonical_order


def _preview_profile(lang: str, *, line_width_override=None, text: str = ""):
    if lang == "zh":
        font, width, cjk = "typer31_cjk", LAYOUT_DEFAULT_WIDTH_ZH, True
    elif lang == "en":
        font, width, cjk = "pixel_ascii", LAYOUT_DEFAULT_WIDTH_EN, False
    elif lang == "mixed":
        font, width, cjk = "typer31_cjk", LAYOUT_DEFAULT_WIDTH_ZH, True
    else:
        nonascii = any(ord(ch) > 127 and not ch.isspace()
                       for ch in (text or ""))
        if nonascii:
            font, width, cjk = "typer31_cjk", LAYOUT_DEFAULT_WIDTH_ZH, True
        else:
            font, width, cjk = "pixel_ascii", LAYOUT_DEFAULT_WIDTH_EN, False
    if line_width_override is not None:
        width = line_width_override
    return {"font": font, "line_width": width, "cjk": cjk}


def _preview_layout_summary(analysis: dict) -> dict:
    return {
        "lang": analysis["language"],
        "font": analysis["font"],
        "line_width": analysis["line_width"],
        "cjk": analysis["cjk"],
        "overflow": analysis["overflow"],
        "overflow_lines": analysis["overflow_lines"],
        "page_count": analysis["page_count"],
        "line_count": analysis["line_count"],
        "max_line_length": analysis["max_line_length"],
        "missing_glyphs": analysis["missing_glyphs"],
        "missing_glyphs_known": analysis["missing_glyphs_known"],
        "missing_glyph_counts": analysis["missing_glyph_counts"],
        "wrap_applied": analysis["wrap"]["applied"],
        "wrap_overflow_lines": analysis["wrap"]["overflow_lines"],
        "hints": list(analysis["hints"]),
        "warnings": list(analysis["warnings"]),
    }


def _preview_marker_summary(cmp: dict) -> dict:
    return {
        "equal": cmp["equal"],
        "missing": len(cmp["missing"]),
        "extra": len(cmp["extra"]),
        "misplaced": len(cmp["misplaced"]),
        "errors": len(cmp["errors"]),
        "missing_items": cmp["missing"],
        "extra_items": cmp["extra"],
        "misplaced_items": cmp["misplaced"],
        "error_items": cmp["errors"],
    }


def preview_set(request: dict) -> dict:
    loaded = _load_source_rows_and_translations(
        request, where="preview_set")
    source_entries = loaded["source_entries"]
    trans_map = loaded["trans_map"]
    meta = loaded["meta"]
    langs = _normalize_preview_langs(request)
    fallbacks = _normalize_fallback_langs(request)
    line_width_override = request.get("line_width")
    if line_width_override is not None:
        line_width_override = _require_int(
            line_width_override, "request.line_width", minimum=1)
    glyph_set = _normalize_glyph_chars(
        request.get("glyph_chars"), "request.glyph_chars")
    source_map = {e["id"]: e for e in source_entries}
    override_rows = _normalize_overrides(
        request.get("overrides"), "request.overrides", default_lang=None)
    overrides_map = {}
    for idx, row in enumerate(override_rows):
        if row["id"] not in source_map:
            raise errors.ValidationError(
                f"request.overrides[{idx}] 引用未知节点 id: {row['id']!r}"
                f"（已有: {sorted(source_map)}）")
        overrides_map[(row["id"], row["lang"])] = row["text"]
    unknown_trans_ids = sorted(
        eid for eid in trans_map if eid not in source_map)
    deprecated = [{
        "id": eid,
        "reason": "译文表 ID 不在当前源定义中（deprecated）",
        "remediation": f"删除或归档译文行 {eid}，避免工作台预览引用失效节点",
    } for eid in unknown_trans_ids]
    chapter_filter = _optional_chapter(
        request.get("chapter"), "request.chapter")
    if chapter_filter is not None and any(
            e.get("chapter") is not None for e in source_entries):
        source_entries = [e for e in source_entries
                          if e.get("chapter") == chapter_filter]
    nodes = []
    usage_counts = Counter()
    overflow_counts = Counter()
    mismatch_counts = Counter()
    for entry in source_entries:
        eid = entry["id"]
        source = entry["source"]
        source_lang = entry.get("source_lang") or meta.get("source_lang") \
            or _infer_lang_from_text(source)
        src_profile = _preview_profile(
            source_lang, line_width_override=line_width_override, text=source)
        src_config = {
            "raw": source,
            "text_source": "source",
            "source_fallback": False,
            "language": source_lang,
            "profile_language": (
                source_lang if source_lang in ("zh", "mixed", "en")
                else ("zh" if src_profile["cjk"] else "en")),
            "font": src_profile["font"],
            "line_width": src_profile["line_width"],
            "cjk": src_profile["cjk"],
            "glyph_set": glyph_set,
            "glyph_chars_provided": glyph_set is not None,
        }
        src_analysis = _analyze_raw_text(
            source, config=src_config, source=source, text=None)
        src_marker = _marker_compare(source, source)
        source_preview = {
            "lang": source_lang,
            "font": src_analysis["font"],
            "line_width": src_analysis["line_width"],
            "cjk": src_analysis["cjk"],
            "layout": _preview_layout_summary(src_analysis),
            "marker": _preview_marker_summary(src_marker),
            "render": {
                "lang": source_lang,
                "text": source,
                "raw": source,
                "font": src_analysis["font"],
                "line_width": src_analysis["line_width"],
                "pages": src_analysis["pages"],
                "marks": src_analysis["marks"],
            },
        }
        previews = []
        id_trans = trans_map.get(eid, {})
        for lang in langs:
            profile = _preview_profile(
                lang, line_width_override=line_width_override, text=source)
            target_raw = id_trans.get(lang)
            if not (isinstance(target_raw, str) and target_raw.strip()):
                target_raw = None
            fallback_candidate = None
            fallback_lang_hit = None
            for fb in fallbacks:
                if fb == lang:
                    continue
                cand = id_trans.get(fb)
                if isinstance(cand, str) and cand.strip():
                    fallback_candidate = cand
                    fallback_lang_hit = fb
                    break
            fallback_text = (fallback_candidate if fallback_candidate
                             is not None else source)
            override = overrides_map.get((eid, lang))
            if override is None:
                override = overrides_map.get((eid, None))
            if override is not None:
                effective = override
                source_used = "override"
                resolved_lang = lang
                override_applied = True
            elif target_raw is not None:
                effective = target_raw
                source_used = "target"
                resolved_lang = lang
                override_applied = False
            elif fallback_candidate is not None:
                effective = fallback_candidate
                source_used = "fallback"
                resolved_lang = fallback_lang_hit
                override_applied = False
            else:
                effective = source
                source_used = "source"
                resolved_lang = source_lang
                override_applied = False
            config = {
                "raw": effective,
                "text_source": ("source" if source_used == "source"
                                else "translation"),
                "source_fallback": False,
                "language": lang,
                "profile_language": lang,
                "font": profile["font"],
                "line_width": profile["line_width"],
                "cjk": profile["cjk"],
                "glyph_set": glyph_set,
                "glyph_chars_provided": glyph_set is not None,
            }
            analysis = _analyze_raw_text(
                effective, config=config, source=source, text=effective)
            marker_cmp = _marker_compare(source, effective)
            layout_summary = _preview_layout_summary(analysis)
            marker_summary = _preview_marker_summary(marker_cmp)
            usage_counts[source_used] += 1
            if analysis["overflow"]:
                overflow_counts[lang] += 1
            if not marker_cmp["equal"]:
                mismatch_counts[lang] += 1
            previews.append({
                "lang": lang,
                "profile": lang,
                "font": analysis["font"],
                "line_width": analysis["line_width"],
                "cjk": analysis["cjk"],
                "glyph_chars_provided": glyph_set is not None,
                "source": source,
                "target_text": target_raw,
                "fallback_text": fallback_text,
                "fallback_lang_used": fallback_lang_hit,
                "effective_text": effective,
                "source_used": source_used,
                "resolved_lang": resolved_lang,
                "override_applied": override_applied,
                "override_text": override if override_applied else None,
                "layout": layout_summary,
                "marker": marker_summary,
                "render": {
                    "lang": lang,
                    "text": effective,
                    "raw": effective,
                    "font": analysis["font"],
                    "line_width": analysis["line_width"],
                    "pages": analysis["pages"],
                    "marks": analysis["marks"],
                },
            })
        node_summary = {
            "langs": list(langs),
            "source_used": {p["lang"]: p["source_used"] for p in previews},
            "overflow_langs": [p["lang"] for p in previews
                               if p["layout"]["overflow"]],
            "marker_mismatch_langs": [p["lang"] for p in previews
                                      if not p["marker"]["equal"]],
        }
        nodes.append({
            "id": eid,
            "npc": entry.get("npc"),
            "field": entry.get("field"),
            "room": entry.get("room"),
            "room_name": entry.get("room_name"),
            "chapter": entry.get("chapter"),
            "source": source,
            "source_lang": source_lang,
            "source_preview": source_preview,
            "previews": previews,
            "summary": node_summary,
        })
    top_summary = {
        "nodes": len(nodes),
        "previews": len(nodes) * len(langs),
        "langs": list(langs),
        "fallback_langs": list(fallbacks),
        "source_used_counts": {
            key: usage_counts.get(key, 0)
            for key in ("target", "fallback", "source", "override")
        },
        "overflow_by_lang": {
            lang: overflow_counts.get(lang, 0) for lang in langs
        },
        "marker_mismatch_by_lang": {
            lang: mismatch_counts.get(lang, 0) for lang in langs
        },
    }
    return {
        "schema": PREVIEW_SET_SCHEMA,
        "patch_id": meta.get("patch_id"),
        "langs": list(langs),
        "fallback_langs": list(fallbacks),
        "fallback_lang": (fallbacks[0] if len(fallbacks) == 1
                          else (list(fallbacks) if fallbacks else None)),
        "glyph_chars_provided": glyph_set is not None,
        "line_width_override": line_width_override,
        "nodes": nodes,
        "deprecated": deprecated,
        "summary": top_summary,
        "rules": {
            "profiles": {
                "zh": {"font": "typer31_cjk",
                       "line_width": LAYOUT_DEFAULT_WIDTH_ZH,
                       "cjk": True},
                "en": {"font": "pixel_ascii",
                       "line_width": LAYOUT_DEFAULT_WIDTH_EN,
                       "cjk": False},
                "mixed": {"font": "typer31_cjk",
                          "line_width": LAYOUT_DEFAULT_WIDTH_ZH,
                          "cjk": True},
            },
            "fallback": "target -> fallback -> source（overrides 显式覆盖优先）",
        },
        "notes": [
            "预览集含源文本 + 目标译文 + fallback 层，附 layout/marker 摘要与"
            "可直接工作台渲染的 pages/marks；所有坐标/行宽为静态模型，"
            "实机渲染待前台验证",
        ],
    }


# ---------------------------------------------------------------------------
# roundtrip：导出 → 改译文 → 再导入语义往返验证
# ---------------------------------------------------------------------------

def roundtrip(request: dict) -> dict:
    has_defn = (request.get("defn_text") is not None
                or request.get("files") is not None)
    edit_key, edit_payload = _pick_one_payload(
        request, ("table", "translations", "entries"), "request",
        required=True)
    if has_defn:
        import_req = {}
        for key in ("defn_text", "files", "lang", "chapter"):
            if request.get(key) is not None:
                import_req[key] = request[key]
        import_req["table"] = edit_payload
    else:
        # 无 defn：把编辑表当作源表 + 译文表往返
        import_req = {
            "source_table": edit_payload,
            "table": edit_payload,
        }
        if request.get("lang") is not None:
            import_req["lang"] = request["lang"]
    res = _import_core(import_req, schema=IMPORT_REPORT_SCHEMA)
    merged_entries = res["entries"]
    lang = res["lang"]
    patch_id = res["patch_id"]
    changed_ids = []
    unchanged_ids = []
    marker_drift = []
    missing_ids = []
    for entry in merged_entries:
        eid = entry["id"]
        source = entry["source"]
        text = entry.get("text")
        target = text if isinstance(text, str) and text.strip() else None
        if target is None:
            missing_ids.append(eid)
            continue
        if target != source:
            changed_ids.append(eid)
        else:
            unchanged_ids.append(eid)
        structural = _structural_marker_compare(source, target)
        if not structural["equal"]:
            marker_drift.append({
                "id": eid,
                "source": source,
                "target": target,
                "missing": structural["missing"],
                "extra": structural["extra"],
                "misplaced": structural["misplaced"],
                "errors": structural["errors"],
                "structural_markers": list(STRUCTURAL_MARKERS),
                "remediation": (
                    f"恢复 {eid} 的结构控制标记（&、/%%、\\C）与原文序列一致"
                    "（译文措辞可自由变化）；对照 source/target 的 offset 片段修正"),
            })
    changed_ids.sort()
    unchanged_ids.sort()
    marker_drift.sort(key=lambda x: x["id"])
    missing_ids.sort()
    stable_keys_ok = not res["duplicate"] and not res["deprecated"]
    source_ok = not res["rewritten"]
    marker_ok = not marker_drift
    equivalent = stable_keys_ok and source_ok and marker_ok
    source_table = {
        "schema": TEXT_TABLE_SCHEMA,
        "patch_id": patch_id,
        "lang": lang,
        "entries": [
            {
                "id": e["id"],
                "source": e["source"],
                "source_sha256": e["source_sha256"],
                "marks": copy.deepcopy(e.get("marks", [])),
                "context": copy.deepcopy(e.get("context")),
            }
            for e in merged_entries
        ],
    }
    roundtrip_table = res["table"]
    roundtrip_sha = _sha256_canonical(roundtrip_table)
    source_sha = _sha256_canonical(source_table)
    summary = {
        "source_count": len(merged_entries),
        "translated_count": len(changed_ids) + len(unchanged_ids),
        "changed_count": len(changed_ids),
        "unchanged_count": len(unchanged_ids),
        "missing_count": len(missing_ids),
        "marker_drift_count": len(marker_drift),
        "duplicate_count": len(res["duplicate"]),
        "deprecated_count": len(res["deprecated"]),
        "rewritten_count": len(res["rewritten"]),
        "moved_count": len(res["moved"]),
    }
    return {
        "schema": ROUNDTRIP_SCHEMA,
        "patch_id": patch_id,
        "lang": lang,
        "equivalent": equivalent,
        "stable_keys_ok": stable_keys_ok,
        "source_ok": source_ok,
        "marker_ok": marker_ok,
        "changed_ids": changed_ids,
        "unchanged_ids": unchanged_ids,
        "marker_drift": marker_drift,
        "missing": res["missing"],
        "missing_ids": missing_ids,
        "duplicate": res["duplicate"],
        "deprecated": res["deprecated"],
        "rewritten": res["rewritten"],
        "moved": res["moved"],
        "structural_markers": list(STRUCTURAL_MARKERS),
        "source_sha256": source_sha,
        "roundtrip_sha256": roundtrip_sha,
        "roundtrip_table": roundtrip_table,
        "summary": summary,
        "notes": [
            "等价判定 = 稳定键一致（无 duplicate/deprecated）+ 源文本一致"
            "（无 rewritten）+ 结构控制标记 &、/%%、\\C 序列一致"
            "（marker_drift 为空）；缺失译文列入 missing 但不破坏结构等价",
            "roundtrip_sha256 覆盖再导入后的完整表（含译文/源/标记/上下文），"
            "同输入恒同值，可用于轮次对账",
        ],
    }


# ---------------------------------------------------------------------------
# 统一入口 handle_request
# ---------------------------------------------------------------------------

_HANDLERS = {
    "export_table": export_table,
    "import_table": import_table,
    "merge_translation": merge_translation,
    "diff_export": diff_export,
    "glossary_check": glossary_check,
    "source_refs": source_refs,
    "split_notes": split_notes,
    "separate_notes": separate_notes,
    "runtime_leak_check": runtime_leak_check,
    "fallback_preview": fallback_preview,
    "revision_ledger": revision_ledger,
    "layout_check": layout_check,
    "font_check": font_check,
    "marker_check": marker_check,
    "preview_set": preview_set,
    "asset_demand_report": asset_demand_report,
    "roundtrip": roundtrip,
}


def _validate_envelope(request) -> str:
    if not isinstance(request, dict):
        raise errors.ValidationError(
            f"request 必须是 JSON 对象（收到 {type(request).__name__}）")
    for key in request:
        if not isinstance(key, str):
            raise errors.ValidationError(
                f"request 的键必须是字符串（收到 {key!r}）")
    _assert_finite_values(request, "request")
    if "schema" not in request or request.get("schema") != REQUEST_SCHEMA:
        raise errors.ValidationError(
            f"request.schema 必须是 {REQUEST_SCHEMA}（收到 "
            f"{request.get('schema')!r}）——版本漂移拒绝")
    if request.get("module") != MODULE:
        raise errors.ValidationError(
            f"request.module 必须是 {MODULE!r}（收到 "
            f"{request.get('module')!r}）")
    op = request.get("op")
    if not isinstance(op, str) or not op:
        raise errors.ValidationError(
            f"request.op 必须是非空字符串（支持: {list(OPS)}）")
    if op not in OPS:
        raise errors.ValidationError(
            f"request.op 不支持: {op!r}（支持: {list(OPS)}）")
    allowed = set(_ALLOWED_KEYS[op]) | set(_ENVELOPE_KEYS)
    unknown = sorted(set(request) - allowed)
    if unknown:
        raise errors.ValidationError(
            f"{op} 请求未知顶层字段: {unknown}（op={op!r}；"
            f"允许顶层键: {sorted(allowed)}）")
    canonical = _canonical_json(request)
    nbytes = len(canonical.encode("utf-8"))
    if nbytes > MAX_REQUEST_BYTES:
        raise errors.ValidationError(
            f"{op} 请求 JSON {nbytes} 字节超过请求体上限 "
            f"{MAX_REQUEST_BYTES} 字节（fail-closed 拒绝）")
    return op


def handle_request(request: dict) -> dict:
    """纯函数统一入口：envelope 校验 → 分发 → 带 ok/schema 的结果。"""
    op = None
    try:
        op = _validate_envelope(request)
        result = _HANDLERS[op](request)
        if not isinstance(result, dict):
            raise errors.ValidationError(
                f"{op}: 内部处理器返回非对象（{type(result).__name__}）")
        out = dict(result)
        out["ok"] = True
        out["module"] = MODULE
        out["op"] = op
        return out
    except errors.ValidationError:
        raise
    except RecursionError:
        raise errors.ValidationError(
            f"{op or 'localization'}: 请求/数据嵌套层级过深（递归超限），"
            "拒绝（fail-closed）") from None
    except errors.DeterlineError as exc:
        raise errors.ValidationError(f"{op or 'localization'}: {exc}") from None
    except Exception as exc:
        raise errors.ValidationError(
            f"{op or 'localization'}: 处理失败: {exc}") from None
