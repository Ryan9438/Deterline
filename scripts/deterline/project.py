"""D04 创作流转——多文件工程与版本/模板/批次处理后端（纯 JSON 接口）。

仅标准库 + 现有 deterline 模块（errors / storyline / yaml_min / workbench.core）。
无网络、无 IO、无时间戳/随机数/本机路径：所有文件内容经参数 dict
（相对路径 -> 文本）传入，输出只含相对项目路径与确定性排序结果。

入口：`handle_request(request: dict) -> dict`。请求形状：

    {"schema": "deterline.author-request/v1", "module": "project",
     "op": "<op>", ...}

请求级错误（schema/module/op/必需参数/类型/非法路径等）抛
`errors.ValidationError`（中文可定位消息）；操作结果成功返回
`{"ok": True, "schema": "<op-schema>", ...}`。`check_import_baseline` 在
基线不匹配时按约定返回 `{"ok": False, ...}`（不静默应用）。

可选字段显式传 `null` 一律按“省略/未提供”处理（`_opt`）；必需字段传
`null` 按缺失拒绝。布尔 `preview_only` 默认 true，显式 null 也按默认值。
manifest 可经 `files["project.json"]` 提供，也可用顶层 `manifest` dict 提供
（两者同时存在时必须等价）；章节文件为 YAML 子集（yaml_min.parse）或
JSON（严格 JSON，拒绝重复键）。文件布局约定：

    project.json                 顶层 schema/patch_id/flag_id/cjk/initial?/
                                 chapters/texts/assets/actions
    chapters/<id>.yaml|.json     每章 {rooms,npcs,doors,order,states} 片段
    texts/<lang>.json            文本表（canonical: schema + lang + entries）
    actions/*.json               动作清单（JSON 对象/数组）
    assets/catalog.json          素材目录（简单列表或 {assets/entries:[...]}）

多文件工程合并 fail-closed：同表重复 ID、未知引用、跨章引用、order 重复/
缺项、states.initial 缺失或冲突均拒绝。章节被视为独立单元：一个章节内
只能引用同章节声明的 rooms/npcs/doors/states ID。

支持 op（均经 `handle_request`）及输出 schema 摘要：
  merge                 deterline.author-project-merge/v1
      merged_defn_text / defn_sha256 / snapshot_sha256 /
      equivalent_to{checked,equal,differences} / refs / summary
  source_refs           deterline.author-source-refs/v1
      refs[{ref,file,line,field,kind}]（缺失行号时 line=None + note）
  partial_validate      deterline.author-partial-validate/v1
      changed_files -> checked_files / errors / warnings（file,line,field）/
      reused_chapters（未改章节摘要）/ valid
  extract_template      deterline.author-template/v1
      template_project_files / parameters[{name,kind,placeholder,original,
      targets,required,source}] / resource_refs
  duplicates            deterline.author-duplicates/v1
      id_duplicates{same_table,cross_table} /
      same_text{intentional_reuse,conflict} 分类计数+明细+建议
  diff_projects         deterline.author-diff/v1
      chapters/nodes/references 新增·删除·重命名·修改 + order + texts
      差异摘要 + change_package（deterline.author-change-package/v1）
  compare_versions      deterline.author-compare-versions/v1
      同 patch_id 两版本身份保留 + 同 diff 字段 + change_package
  check_import_baseline deterline.author-import-baseline/v1
      核对 base_sha256 / defn_sha256；不匹配返回 ok:false +
      classification（needs_rebuild / needs_manual_reconciliation）+ applied:false
  approval_marks        deterline.author-approval-marks/v1
      nodes/files 每项 status approved|pending + current_version +
      approved_version + reason/stale；index 可查
  batch_replace         deterline.author-batch-replace/v1
      preview_only 默认 true（不改输入，只返回 matches[{file,line,before,
      after}]/matches_count/version_records）；false 返回新 files
  extract_subproject    deterline.author-subproject/v1
      subproject_files/import_scope/resource_ownership/import_check/
      parent_check（命名冲突检查）
  template_version_impact deterline.author-template-impact/v1
      affected_nodes / migrations（acceptable/accepted）/ dependency_changes
  unused_assets         deterline.author-unused-assets/v1
      referenced_assets / unused_assets（只读，含来源引用）/ summary
  chapter_import_drill  deterline.author-chapter-import-drill/v1
      full_before / subset / full_after / import / diff /
      unchanged_references / plan_equivalence
  build_from_three_inputs deterline.author-three-inputs/v1
      project_files / merged_defn_text / diagnostics / consistency
      （三输入 roles/route/lang 适配；或 template_project_files +
      template_parameters + parameter_values 的 extract_template 逆向模式）
  roundtrip_definition  deterline.author-roundtrip/v1
      single_defn_text -> roundtrip_project_files -> 等价对照

三输入适配层 schema（build_from_three_inputs；输入可为 dict 或 JSON 文本）：
  roles  = {"roles":[{id, room, object?, x, y, range?, once?, text_id?,
                       prompt?, yes_text?, no_text?}, ...]} 或 role_id→spec
  route  = {"schema":"deterline.author-route/v1"(可选), patch_id, flag_id?,
            cjk?, initial?, chapter_id?, rooms:{alias: room_name} 或
            [{id|alias,name|room}], doors:{id:{from,to,x,y,spawn_x,
            spawn_y}} 或列表（带 id）, order?:["npc:<id>","door:<id>"],
            states?:{persistence?,initial?,<state_id>:{enter?,require?,code?}}}
  lang   = {"default_lang"?,"languages"?:{code:{npc_id:{prompt,yes_text,
            no_text} 或 "npc_id.prompt": "..."}}, "entries"?:{...}} 或
           {"<lang_code>":{...}} 或 {"lang":"zh","entries":{...}}
  适配层先归一化三输入 → 写 project_files（project.json + 单章 + texts/
  <lang>.json）→ 经同一 `_load_project_raw`/`_merge_project` 管线生成统一
  merged defn 与 diagnostics（warning/info/error；一致性错误抛
  ValidationError 并附 `.issues`）。

文本表 canonical JSON：{"schema":"deterline.author-texts/v1","lang":"zh",
"entries":{"npcs.<id>.prompt":"..."}}；兼容无 wrapper 的 dotted 键映射、
嵌套表映射与 {ref,text} 列表。asset catalog 接受简单列表或
{"assets"/"entries"/"items"/"asset_ids":[...]}。template 描述对象接受
extract_template 输出或 {"version","parameters"(list/map),"resource_refs"}
（参数可用 targets/location/target 或 name 推导节点；migrates_from/replaces
声明参数改名）。
"""

import copy
import hashlib
import json
import math
import re

from . import assets, errors, storyline
from .storyline import yaml_min
from .workbench import core

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

REQUEST_SCHEMA = "deterline.author-request/v1"
PROJECT_SCHEMA = "deterline.author-project/v1"
TEXT_SCHEMA = "deterline.author-texts/v1"
ROLES_SCHEMA = "deterline.author-roles/v1"
ROUTE_SCHEMA = "deterline.author-route/v1"
LANG_SCHEMA = "deterline.author-lang/v1"

MERGE_SCHEMA = "deterline.author-project-merge/v1"
SOURCE_REFS_SCHEMA = "deterline.author-source-refs/v1"
PARTIAL_VALIDATE_SCHEMA = "deterline.author-partial-validate/v1"
TEMPLATE_SCHEMA = "deterline.author-template/v1"
DUPLICATES_SCHEMA = "deterline.author-duplicates/v1"
DIFF_SCHEMA = "deterline.author-diff/v1"
COMPARE_VERSIONS_SCHEMA = "deterline.author-compare-versions/v1"
CHANGE_PACKAGE_SCHEMA = "deterline.author-change-package/v1"
BASELINE_SCHEMA = "deterline.author-import-baseline/v1"
APPROVAL_SCHEMA = "deterline.author-approval-marks/v1"
BATCH_REPLACE_SCHEMA = "deterline.author-batch-replace/v1"
SUBPROJECT_SCHEMA = "deterline.author-subproject/v1"
TEMPLATE_IMPACT_SCHEMA = "deterline.author-template-impact/v1"
UNUSED_ASSETS_SCHEMA = "deterline.author-unused-assets/v1"
CHAPTER_DRILL_SCHEMA = "deterline.author-chapter-import-drill/v1"
THREE_INPUTS_SCHEMA = "deterline.author-three-inputs/v1"
ROUNDTRIP_SCHEMA = "deterline.author-roundtrip/v1"

OPS = (
    "merge",
    "source_refs",
    "partial_validate",
    "extract_template",
    "duplicates",
    "diff_projects",
    "compare_versions",
    "check_import_baseline",
    "approval_marks",
    "batch_replace",
    "extract_subproject",
    "template_version_impact",
    "unused_assets",
    "chapter_import_drill",
    "build_from_three_inputs",
    "roundtrip_definition",
)

CHAPTER_TOP_FIELDS = {"rooms", "npcs", "doors", "order", "states"}
MANIFEST_FIELDS = {
    "schema", "patch_id", "flag_id", "cjk", "initial",
    "chapters", "texts", "assets", "actions",
}
CHAPTER_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}")
TEXT_LANG_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
NAMESPACE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
ID_PREFIX_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,15}")
NODE_ID_RE = storyline.V2_STATE_ID_RE
ORDER_REF_RE = re.compile(r"(npc|door):([A-Za-z_][A-Za-z0-9_]{0,63})")
YAML_KEY_RE = re.compile(r"^([^:]+):(?: |$)")

NODE_TABLES = ("rooms", "npcs", "doors", "states")
TEXT_FIELDS = ("prompt", "yes_text", "no_text")

_MISSING = object()


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)


def _sha256_obj(value):
    return _sha256_text(_canonical_json(value))


def _verr(message, field=None, code=None, issues=None):
    exc = errors.ValidationError(message)
    if field is not None:
        exc.field = field
    if code is not None:
        exc.code = code
    if issues is not None:
        exc.issues = issues
    return exc


def _fail(message, field=None, code=None, issues=None):
    raise _verr(message, field=field, code=code, issues=issues)


def _opt(req, key):
    """可选字段访问：缺失与显式 null 均按省略处理。"""
    value = req.get(key)
    return None if value is None else value


def _pick_alias(mapping, keys, label):
    """同义字段只允许提供一个；多个同现按歧义拒绝（避免静默取第一个）。"""
    present = [key for key in keys if mapping.get(key) is not None]
    if len(present) > 1:
        _fail(f"{label} 同时提供多个同义字段: {', '.join(present)}"
              "（歧义拒绝，请只给一个）", field=present[0])
    return mapping.get(present[0]) if present else None


def _require(req, key, field=None):
    value = req.get(key)
    if value is None:
        _fail(f"缺少必需字段 {key}", field=field or key)
    return value


def _require_str(value, field, nonempty=True):
    if not isinstance(value, str) or (nonempty and not value):
        _fail(f"字段 {field} 必须是非空字符串（收到 {value!r}）", field=field)
    return value


def _require_bool(value, field):
    if not isinstance(value, bool):
        _fail(f"字段 {field} 必须是布尔（收到 {value!r}）", field=field)
    return value


def _require_int(value, field):
    if not isinstance(value, int) or isinstance(value, bool):
        _fail(f"字段 {field} 必须是整数（收到 {value!r}）", field=field)
    return value


def _require_mapping(value, field):
    if not isinstance(value, dict):
        _fail(f"字段 {field} 必须是映射（收到 {type(value).__name__}）",
              field=field)
    return value


def _normalize_path(path, field="path"):
    """校验相对项目路径；拒绝绝对路径、反斜杠、盘符、空段与路径穿越。"""
    if not isinstance(path, str) or not path:
        _fail(f"非法项目路径（{field}）: {path!r} —— 必须是非空相对路径",
              field=field)
    if path.startswith("/") or "\\" in path or ":" in path or path.endswith("/") \
            or path != path.strip() or path.startswith("~") \
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        _fail(
            f"非法项目路径（{field}）: {path!r} —— 拒绝绝对路径/反斜杠/"
            "盘符/尾部斜杠/首尾空白/~展开/控制字符",
            field=field)
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        _fail(
            f"非法项目路径（{field}）: {path!r} —— 含空段、'.' 或 '..'"
            "（路径穿越拒绝）",
            field=field)
    return "/".join(parts)


def _normalize_files(raw, label="files"):
    if not isinstance(raw, dict):
        _fail(f"字段 {label} 必须是路径→文本内容的映射"
              f"（收到 {type(raw).__name__}）", field=label)
    out = {}
    for key, value in raw.items():
        path = _normalize_path(key, f"{label} 键")
        if path in out:
            _fail(f"{label} 含重复路径（规范化后）: {path}", field=label)
        if not isinstance(value, str):
            _fail(
                f"{label}[{path}] 必须是字符串文本内容"
                f"（收到 {type(value).__name__}）", field=label)
        out[path] = value
    return out


class _DuplicateKeyError(ValueError):
    pass


def _strict_json_loads(text, where):
    """严格 JSON：重复键、NaN/Infinity 均 fail-closed。"""
    if not isinstance(text, str):
        _fail(f"{where}: JSON 内容必须是字符串")
    def _hook(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise _DuplicateKeyError(f"重复键 {key!r}")
            obj[key] = value
        return obj
    try:
        return json.loads(text, object_pairs_hook=_hook,
                          parse_constant=lambda c: (_ for _ in ()).throw(
                              ValueError(f"不支持 JSON 常量 {c}")))
    except _DuplicateKeyError as exc:
        _fail(f"{where}: JSON 解析失败: {exc}")
    except (json.JSONDecodeError, ValueError) as exc:
        _fail(f"{where}: JSON 解析失败: {exc}")


def _coerce_json(value, field):
    """接受 dict/list 或 JSON 文本字符串（作者输入便捷形式）。"""
    if isinstance(value, str):
        try:
            return _strict_json_loads(value, field)
        except errors.ValidationError as exc:
            _fail(f"字段 {field} JSON 解析失败: {exc}", field=field)
    if isinstance(value, (dict, list)):
        return copy.deepcopy(value)
    _fail(f"字段 {field} 必须是映射/数组或 JSON 文本（收到 "
          f"{type(value).__name__}）", field=field)


def _diff_json(before, after, path=""):
    """递归差异列表（确定性排序；用于相等比较与审计）。"""
    diffs = []
    if isinstance(before, dict) and isinstance(after, dict):
        keys = sorted(set(before) | set(after), key=str)
        for key in keys:
            child = f"{path}.{key}" if path else str(key)
            if key not in before:
                diffs.append({"path": child, "change": "added",
                              "after": after[key]})
            elif key not in after:
                diffs.append({"path": child, "change": "removed",
                              "before": before[key]})
            else:
                diffs.extend(_diff_json(before[key], after[key], child))
        return diffs
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            diffs.append({"path": path or "$", "change": "length",
                          "before": len(before), "after": len(after)})
        for index, (left, right) in enumerate(zip(before, after)):
            diffs.extend(_diff_json(left, right, f"{path}[{index}]"))
        return diffs
    if before != after or type(before) is not type(after):
        diffs.append({"path": path or "$", "change": "changed",
                      "before": before, "after": after})
    return diffs


def _strip_yaml_comment(line):
    in_s = in_d = False
    for index, char in enumerate(line):
        if char == "'" and not in_d:
            in_s = not in_s
        elif char == '"' and not in_s:
            in_d = not in_d
        elif char == "#" and not in_s and not in_d:
            return line[:index].rstrip()
    return line.rstrip()


def _yaml_line_index(text):
    """定位 YAML 子集键/序列项行号：path tuple -> line。"""
    index = {}
    stack = []
    seq_counts = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        body = _strip_yaml_comment(raw).rstrip()
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip(" "))
        content = body.strip()
        if content.startswith("- ") or content == "-":
            while stack and stack[-1][0] >= indent:
                stack.pop()
            parent = stack[-1][1] if stack else ()
            seq_index = seq_counts.get(parent, 0)
            seq_counts[parent] = seq_index + 1
            path = parent + (f"[{seq_index}]",)
            index.setdefault(path, lineno)
            continue
        match = YAML_KEY_RE.match(content)
        if not match:
            continue
        key = match.group(1).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else ()
        path = parent + (key,)
        index[path] = lineno
        stack.append((indent, path))
    return index


def _json_tokens(text):
    tokens = []
    pos = 0
    line = 1
    length = len(text)
    while pos < length:
        char = text[pos]
        if char == "\n":
            line += 1
            pos += 1
        elif char in " \t\r":
            pos += 1
        elif char in "{}[]:,":
            tokens.append((char, char, line))
            pos += 1
        elif char == '"':
            start = pos
            start_line = line
            pos += 1
            while pos < length:
                current = text[pos]
                if current == "\\":
                    if pos + 1 < length and text[pos + 1] == "\n":
                        line += 1
                    pos += 2
                    continue
                if current == "\n":
                    line += 1
                    pos += 1
                    continue
                if current == '"':
                    pos += 1
                    break
                pos += 1
            raw = text[start:pos]
            try:
                value = json.loads(raw)
            except ValueError:
                value = raw[1:-1]
            tokens.append(("str", value, start_line))
        else:
            start = pos
            start_line = line
            while pos < length and text[pos] not in " \t\r\n{}[]:,\"":
                pos += 1
            if pos == start:
                pos += 1
            else:
                raw = text[start:pos]
                try:
                    value = json.loads(raw)
                except ValueError:
                    value = raw
                tokens.append(("scalar", value, start_line))
    return tokens


def _json_line_index(text):
    """定位 JSON 键/数组项行号：path tuple -> line。"""
    tokens = _json_tokens(text)
    index = {}
    pos = 0

    def parse_value(path):
        nonlocal pos
        if pos >= len(tokens):
            return
        kind, _value, line = tokens[pos]
        if kind == "{":
            pos += 1
            if pos < len(tokens) and tokens[pos][0] == "}":
                pos += 1
                return
            while pos < len(tokens):
                if tokens[pos][0] == "}":
                    pos += 1
                    break
                if tokens[pos][0] != "str":
                    pos += 1
                    continue
                key = tokens[pos][1]
                key_line = tokens[pos][2]
                pos += 1
                child = path + (key,)
                index.setdefault(child, key_line)
                if pos < len(tokens) and tokens[pos][0] == ":":
                    pos += 1
                parse_value(child)
                if pos < len(tokens) and tokens[pos][0] == ",":
                    pos += 1
                    continue
                if pos < len(tokens) and tokens[pos][0] == "}":
                    pos += 1
                    break
        elif kind == "[":
            pos += 1
            item_index = 0
            if pos < len(tokens) and tokens[pos][0] == "]":
                pos += 1
                return
            while pos < len(tokens):
                if tokens[pos][0] == "]":
                    pos += 1
                    break
                child = path + (f"[{item_index}]",)
                if pos < len(tokens):
                    index.setdefault(child, tokens[pos][2])
                parse_value(child)
                item_index += 1
                if pos < len(tokens) and tokens[pos][0] == ",":
                    pos += 1
                    continue
                if pos < len(tokens) and tokens[pos][0] == "]":
                    pos += 1
                    break
        else:
            index.setdefault(path, line)
            pos += 1

    parse_value(())
    return index


def _yaml_scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if "\n" in value or "\r" in value:
            _fail("YAML 子集不支持多行字符串")
        return "'" + value.replace("'", "''") + "'"
    _fail(f"YAML 子集不支持值类型 {type(value).__name__}")


def _dump_yaml_doc(doc):
    """确定性输出 yaml_min 可解析的章节/定义文档（块映射 + 标量序列）。"""
    lines = []

    def emit_mapping(mapping, indent):
        if not isinstance(mapping, dict):
            _fail("YAML 序列化要求映射")
        for key, value in mapping.items():
            if not isinstance(key, str) or not key:
                _fail(f"YAML 键必须是非空字符串（收到 {key!r}）")
            pad = " " * indent
            if isinstance(value, dict):
                if not value:
                    lines.append(f"{pad}{key}:")
                else:
                    lines.append(f"{pad}{key}:")
                    emit_mapping(value, indent + 2)
            elif isinstance(value, list):
                if not value:
                    lines.append(f"{pad}{key}:")
                else:
                    lines.append(f"{pad}{key}:")
                    for item in value:
                        if isinstance(item, (dict, list)) or item is None:
                            _fail("章节 YAML 序列只支持标量项")
                        lines.append(" " * (indent + 2) + "- "
                                     + _yaml_scalar(item))
            elif value is None:
                lines.append(f"{pad}{key}:")
            else:
                lines.append(f"{pad}{key}: " + _yaml_scalar(value))

    emit_mapping(doc, 0)
    return "\n".join(lines) + ("\n" if lines else "")


def _dump_json_doc(doc, sort_keys=False):
    return json.dumps(doc, ensure_ascii=False, indent=2,
                      sort_keys=sort_keys) + "\n"


def _dump_chapter_text(path, doc):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext in ("yaml", "yml"):
        return _dump_yaml_doc(doc)
    if ext == "json":
        return _dump_json_doc(doc, sort_keys=False)
    _fail(f"章节文件扩展名不支持: {path}")


# ---------------------------------------------------------------------------
# 工程读取（多文件 manifest + chapter/text/action/asset）
# ---------------------------------------------------------------------------

def _validate_manifest(raw, files, label="project"):
    if not isinstance(raw, dict):
        _fail(f"{label}: manifest 必须是映射")
    unknown = sorted(set(raw) - MANIFEST_FIELDS)
    if unknown:
        _fail(f"{label}: manifest 未知字段 {unknown}"
              f"（允许: {sorted(MANIFEST_FIELDS)}）")
    if raw.get("schema") != PROJECT_SCHEMA:
        _fail(
            f"{label}: manifest.schema 必须是 {PROJECT_SCHEMA}"
            f"（收到 {raw.get('schema')!r}）——版本漂移拒绝")
    patch_id = raw.get("patch_id")
    if not isinstance(patch_id, str) or not storyline.PATCH_ID_RE.fullmatch(
            patch_id):
        _fail(f"{label}: manifest.patch_id 须匹配 "
              f"{storyline.PATCH_ID_RE.pattern}（收到 {patch_id!r}）")
    flag_id = raw.get("flag_id")
    if flag_id is not None:
        if not isinstance(flag_id, int) or isinstance(flag_id, bool):
            _fail(f"{label}: manifest.flag_id 必须是整数或省略"
                  f"（收到 {flag_id!r}）")
    cjk = raw.get("cjk")
    if cjk is None:
        cjk = False
    elif not isinstance(cjk, bool):
        _fail(f"{label}: manifest.cjk 必须是布尔或省略（收到 {cjk!r}）")
    initial = raw.get("initial")
    if initial is not None:
        if not isinstance(initial, str) or not initial:
            _fail(f"{label}: manifest.initial 必须是非空字符串或省略"
                  f"（收到 {initial!r}）")
        if not NODE_ID_RE.fullmatch(initial):
            _fail(f"{label}: manifest.initial 必须是合法状态 ID"
                  f"（收到 {initial!r}）")

    chapters_raw = raw.get("chapters")
    if isinstance(chapters_raw, dict):
        chapter_items = [{"id": k, "file": v} for k, v in chapters_raw.items()]
    elif isinstance(chapters_raw, list) and chapters_raw:
        chapter_items = []
        for index, entry in enumerate(chapters_raw):
            if isinstance(entry, str):
                chapter_items.append({"id": entry, "file": None})
            elif isinstance(entry, dict):
                unknown_entry = sorted(set(entry) - {"id", "file", "path"})
                if unknown_entry:
                    _fail(f"{label}: chapters[{index}] 未知字段 "
                          f"{unknown_entry}（允许: ['file','id','path']）")
                chapter_items.append({
                    "id": entry.get("id"),
                    "file": entry.get("file", entry.get("path")),
                })
            else:
                _fail(f"{label}: chapters[{index}] 必须是章节 ID 字符串或 "
                      f"{{id,file}} 对象")
    else:
        _fail(f"{label}: manifest.chapters 必须是非空列表/映射")
    chapters = []
    seen_chapters = set()
    seen_paths = set()
    for item in chapter_items:
        cid = item["id"]
        if not isinstance(cid, str) or not CHAPTER_ID_RE.fullmatch(cid):
            _fail(f"{label}: 章节 ID 不合法 {cid!r}"
                  f"（须匹配 {CHAPTER_ID_RE.pattern}）")
        if cid in seen_chapters:
            _fail(f"{label}: 重复章节 ID {cid!r}")
        file_field = item["file"]
        if file_field is None:
            candidates = [f"chapters/{cid}.yaml", f"chapters/{cid}.yml",
                          f"chapters/{cid}.json"]
            present = [candidate for candidate in candidates
                       if candidate in files]
            if not present:
                _fail(f"{label}: 章节 {cid!r} 的文件缺失"
                      f"（未找到 {candidates[0]} 或 .json）")
            if len(present) > 1:
                _fail(f"{label}: 章节 {cid!r} 同时存在多个文件 "
                      f"{present}，拒绝歧义（请显式指定 file）")
            path = present[0]
        else:
            path = _normalize_path(file_field, f"{label}.chapters.{cid}")
            if not path.startswith("chapters/"):
                _fail(f"{label}: 章节文件必须位于 chapters/：{path}")
            ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
            if ext not in ("yaml", "yml", "json"):
                _fail(f"{label}: 章节文件扩展名必须是 .yaml/.json：{path}")
            if path not in files:
                _fail(f"{label}: 章节文件不存在于 files：{path}")
        if path in seen_paths:
            _fail(f"{label}: 重复章节文件路径 {path}")
        seen_chapters.add(cid)
        seen_paths.add(path)
        chapters.append({"id": cid, "path": path})

    texts_raw = raw.get("texts")
    texts = []
    seen_langs = set()
    if texts_raw is None:
        discovered = sorted(
            path for path in files
            if path.startswith("texts/") and path.endswith(".json")
            and path.count("/") == 1)
        text_items = []
        for path in discovered:
            lang = path[len("texts/"):-len(".json")]
            text_items.append({"lang": lang, "path": path})
    elif isinstance(texts_raw, list):
        text_items = []
        for index, entry in enumerate(texts_raw):
            if isinstance(entry, str):
                text_items.append({"lang": entry, "path": None})
            elif isinstance(entry, dict):
                unknown_entry = sorted(
                    set(entry) - {"lang", "language", "file", "path"})
                if unknown_entry:
                    _fail(f"{label}: texts[{index}] 未知字段 {unknown_entry}")
                lang = entry.get("lang", entry.get("language"))
                text_items.append({
                    "lang": lang,
                    "path": entry.get("file", entry.get("path")),
                })
            else:
                _fail(f"{label}: texts[{index}] 必须是语种字符串或对象")
    elif isinstance(texts_raw, dict):
        text_items = []
        for lang, value in texts_raw.items():
            if value is None:
                text_items.append({"lang": lang, "path": None})
            elif isinstance(value, str):
                text_items.append({"lang": lang, "path": value})
            else:
                _fail(f"{label}: texts.{lang} 必须是路径字符串")
    else:
        _fail(f"{label}: manifest.texts 必须是列表/映射或省略")
    for item in text_items:
        lang = item["lang"]
        if not isinstance(lang, str) or not TEXT_LANG_RE.fullmatch(lang):
            _fail(f"{label}: 语种代码不合法 {lang!r}"
                  f"（须匹配 {TEXT_LANG_RE.pattern}）")
        if lang in seen_langs:
            _fail(f"{label}: 重复语种 {lang!r}")
        path = item["path"]
        if path is None:
            path = f"texts/{lang}.json"
        else:
            path = _normalize_path(path, f"{label}.texts.{lang}")
        if not path.startswith("texts/"):
            _fail(f"{label}: 文本表文件必须位于 texts/：{path}")
        if not path.endswith(".json"):
            _fail(f"{label}: 文本表文件必须是 .json：{path}")
        if path not in files:
            _fail(f"{label}: 文本表文件不存在于 files：{path}")
        seen_langs.add(lang)
        texts.append({"lang": lang, "path": path})

    actions_raw = raw.get("actions")
    actions = []
    if actions_raw is None:
        action_paths = sorted(
            path for path in files
            if path.startswith("actions/") and path.endswith(".json")
            and path.count("/") == 1)
    else:
        if isinstance(actions_raw, str):
            action_items = [actions_raw]
        elif isinstance(actions_raw, list) and all(
                isinstance(item, str) for item in actions_raw):
            action_items = list(actions_raw)
        else:
            _fail(f"{label}: manifest.actions 必须是路径字符串/列表或省略")
        action_paths = []
        for item in action_items:
            path = item if "/" in item else f"actions/{item}"
            path = _normalize_path(path, f"{label}.actions")
            if not path.startswith("actions/") or not path.endswith(".json"):
                _fail(f"{label}: 动作文件必须位于 actions/ 且为 .json：{path}")
            if path not in files:
                _fail(f"{label}: 动作文件不存在于 files：{path}")
            action_paths.append(path)
        action_paths = sorted(set(action_paths))

    asset_files = []
    inline_assets = []
    inline_catalog = None
    assets_raw = raw.get("assets")
    if assets_raw is None:
        if "assets/catalog.json" in files:
            asset_files = ["assets/catalog.json"]
    elif isinstance(assets_raw, str):
        path = _normalize_path(assets_raw, f"{label}.assets")
        if not path.startswith("assets/") or not path.endswith(".json"):
            _fail(f"{label}: manifest.assets 路径必须是 assets/*.json：{path}")
        if path not in files:
            _fail(f"{label}: 素材目录文件不存在于 files：{path}")
        asset_files = [path]
    elif isinstance(assets_raw, list):
        looks_like_paths = bool(assets_raw) and all(
            isinstance(item, str)
            and (item.endswith(".json") or "/" in item)
            for item in assets_raw)
        if looks_like_paths:
            for item in assets_raw:
                path = _normalize_path(item, f"{label}.assets")
                if not path.startswith("assets/") or not path.endswith(".json"):
                    _fail(f"{label}: manifest.assets 路径必须是 "
                          f"assets/*.json：{path}")
                if path not in files:
                    _fail(f"{label}: 素材目录文件不存在于 files：{path}")
                asset_files.append(path)
            asset_files = sorted(set(asset_files))
        else:
            for item in assets_raw:
                if not isinstance(item, str) or not item:
                    _fail(f"{label}: manifest.assets 清单项必须是非空字符串 "
                          f"或 assets/*.json 路径")
            inline_assets = list(assets_raw)
    elif isinstance(assets_raw, dict):
        inline_catalog = copy.deepcopy(assets_raw)
    else:
        _fail(f"{label}: manifest.assets 形态不支持")

    return {
        "schema": PROJECT_SCHEMA,
        "patch_id": patch_id,
        "flag_id": flag_id,
        "cjk": cjk,
        "initial": initial,
        "chapters": chapters,
        "texts": texts,
        "assets": asset_files,
        "inline_assets": inline_assets,
        "inline_catalog": inline_catalog,
        "actions": action_paths,
    }


def _parse_chapter_file(path, text):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext in ("yaml", "yml"):
        try:
            doc = yaml_min.parse(text)
        except ValueError as exc:
            _fail(f"{path}: YAML 解析失败: {exc}")
        line_index = _yaml_line_index(text)
    elif ext == "json":
        doc = _strict_json_loads(text, path)
        line_index = _json_line_index(text)
    else:
        _fail(f"{path}: 章节文件扩展名不支持（仅 .yaml/.yml/.json）")
    if not isinstance(doc, dict):
        _fail(f"{path}: 章节文档必须是映射（收到 {type(doc).__name__}）")
    return doc, line_index


def _flatten_text_mapping(mapping, rel_parts, json_prefix, entries, path):
    if not isinstance(mapping, dict):
        _fail(f"{path}: 文本表条目必须是映射")
    for key, value in mapping.items():
        if not isinstance(key, str) or not key:
            _fail(f"{path}: 文本表键必须是非空字符串（收到 {key!r}）")
        part_path = json_prefix + (key,)
        if isinstance(value, str):
            ref = ".".join(list(rel_parts) + [key])
            if not ref:
                _fail(f"{path}: 文本条目 ref 为空")
            entries.append({
                "ref": ref,
                "value": value,
                "json_path": part_path,
                "file": path,
            })
        elif isinstance(value, dict):
            _flatten_text_mapping(value, list(rel_parts) + [key],
                                  part_path, entries, path)
        else:
            _fail(f"{path}: 文本条目 {ref_hint(rel_parts, key)} 的值必须是"
                  f"字符串（收到 {type(value).__name__}）")


def ref_hint(rel_parts, key):
    return ".".join(list(rel_parts) + [key])


def _parse_texts_file(path, text, lang):
    doc = _strict_json_loads(text, path)
    line_index = _json_line_index(text)
    entries = []
    if isinstance(doc, list):
        if doc and not all(isinstance(item, dict) for item in doc):
            _fail(f"{path}: 文本表列表项必须是对象")
        for index, item in enumerate(doc):
            ref = item.get("ref", item.get("id", item.get("key")))
            value_key = ("text" if "text" in item else
                         ("value" if "value" in item else None))
            value = item.get(value_key) if value_key else None
            if not isinstance(ref, str) or not ref:
                _fail(f"{path}: 文本表[{index}] 缺少 ref/id/key")
            if not isinstance(value, str):
                _fail(f"{path}: 文本表[{index}] 缺少字符串 text/value")
            entries.append({
                "ref": ref,
                "value": value,
                "json_path": (f"[{index}]", value_key)
                if value_key else (f"[{index}]",),
                "file": path,
            })
    elif isinstance(doc, dict):
        schema = doc.get("schema")
        if schema is not None and schema != TEXT_SCHEMA:
            _fail(f"{path}: texts schema 必须是 {TEXT_SCHEMA}（收到 {schema!r}）")
        if "lang" in doc and doc.get("lang") is not None:
            if doc.get("lang") != lang:
                _fail(f"{path}: 文件内 lang={doc.get('lang')!r} 与文件名语种 "
                      f"{lang!r} 不一致")
        wrapper = None
        prefix = ()
        if "entries" in doc and ("schema" in doc or "lang" in doc
                                 or set(doc) <= {"schema", "lang", "entries"}):
            wrapper = doc.get("entries")
            prefix = ("entries",)
        elif "texts" in doc and isinstance(doc.get("texts"), (dict, list)) \
                and ("schema" in doc or "lang" in doc
                     or set(doc) <= {"schema", "lang", "texts",
                                     "default_lang"}):
            wrapper = doc.get("texts")
            prefix = ("texts",)
        else:
            wrapper = {key: value for key, value in doc.items()
                       if key not in ("schema", "lang")}
        if isinstance(wrapper, list):
            if wrapper and not all(isinstance(item, dict) for item in wrapper):
                _fail(f"{path}: 文本表列表项必须是对象")
            for index, item in enumerate(wrapper):
                ref = item.get("ref", item.get("id", item.get("key")))
                value_key = ("text" if "text" in item else
                             ("value" if "value" in item else None))
                value = item.get(value_key) if value_key else None
                if not isinstance(ref, str) or not ref:
                    _fail(f"{path}: 文本表条目缺少 ref/id/key")
                if not isinstance(value, str):
                    _fail(f"{path}: 文本表条目 {ref!r} 缺少字符串 text/value")
                entries.append({
                    "ref": ref,
                    "value": value,
                    "json_path": prefix + (f"[{index}]", value_key)
                    if value_key else prefix + (f"[{index}]",),
                    "file": path,
                })
        elif isinstance(wrapper, dict):
            _flatten_text_mapping(wrapper, (), prefix, entries, path)
        else:
            _fail(f"{path}: 文本表 entries 必须是映射或列表")
    else:
        _fail(f"{path}: 文本表必须是对象或列表（收到 {type(doc).__name__}）")
    seen = {}
    for entry in entries:
        if entry["ref"] in seen:
            _fail(f"{path}: 重复文本条目 ref {entry['ref']!r}")
        seen[entry["ref"]] = entry["value"]
    return doc, entries, line_index


def _parse_actions_file(path, text):
    doc = _strict_json_loads(text, path)
    if not isinstance(doc, (dict, list)):
        _fail(f"{path}: 动作文件必须是 JSON 对象或数组")
    return doc


def _load_project_raw(files_raw, manifest_raw=None, label="project",
                      lenient=False):
    files = _normalize_files(files_raw, "files")
    load_issues = []
    manifest_file_present = "project.json" in files
    if manifest_raw is None:
        if not manifest_file_present:
            _fail(f"{label}: files 缺少 project.json（或显式提供 manifest 参数）")
        manifest = _strict_json_loads(files["project.json"], "project.json")
    elif isinstance(manifest_raw, str):
        manifest = _strict_json_loads(manifest_raw, f"{label}.manifest")
        if manifest_file_present:
            parsed_file = _strict_json_loads(files["project.json"],
                                             "project.json")
            if _canonical_json(parsed_file) != _canonical_json(manifest):
                _fail(f"{label}: manifest 参数与 project.json 内容不一致")
    elif isinstance(manifest_raw, dict):
        manifest = copy.deepcopy(manifest_raw)
        if manifest_file_present:
            parsed_file = _strict_json_loads(files["project.json"],
                                             "project.json")
            if _canonical_json(parsed_file) != _canonical_json(manifest):
                _fail(f"{label}: manifest 参数与 project.json 内容不一致")
    else:
        _fail(f"{label}: manifest 必须是映射/JSON 字符串或省略")
    manifest_source = "project.json" if manifest_file_present else "manifest"
    manifest_line_index = (_json_line_index(files["project.json"])
                           if manifest_file_present else {})
    normalized = _validate_manifest(manifest, files, label=label)

    chapters = []
    chapter_by_id = {}
    for spec in normalized["chapters"]:
        path = spec["path"]
        text = files[path]
        try:
            doc, line_index = _parse_chapter_file(path, text)
        except errors.ValidationError as exc:
            if lenient:
                load_issues.append({
                    "code": "parse_error", "file": path, "line": None,
                    "field": None, "message": str(exc),
                })
                continue
            raise
        chapter = {
            "id": spec["id"], "path": path, "text": text,
            "doc": doc, "line_index": line_index,
        }
        chapters.append(chapter)
        chapter_by_id[spec["id"]] = chapter

    texts = []
    texts_by_lang = {}
    for spec in normalized["texts"]:
        path = spec["path"]
        lang = spec["lang"]
        text = files[path]
        try:
            doc, entries, line_index = _parse_texts_file(path, text, lang)
        except errors.ValidationError as exc:
            if lenient:
                load_issues.append({
                    "code": "parse_error", "file": path, "line": None,
                    "field": None, "message": str(exc),
                })
                continue
            raise
        record = {
            "lang": lang, "path": path, "text": text, "doc": doc,
            "entries": entries, "entry_map": {
                entry["ref"]: entry["value"] for entry in entries
            },
            "line_index": line_index,
        }
        texts.append(record)
        texts_by_lang[lang] = record

    actions = []
    for path in normalized["actions"]:
        text = files[path]
        try:
            doc = _parse_actions_file(path, text)
        except errors.ValidationError as exc:
            if lenient:
                load_issues.append({
                    "code": "parse_error", "file": path, "line": None,
                    "field": None, "message": str(exc),
                })
                continue
            raise
        actions.append({"path": path, "text": text, "doc": doc})

    asset_docs = {}
    for path in normalized["assets"]:
        text = files[path]
        try:
            asset_docs[path] = _strict_json_loads(text, path)
        except errors.ValidationError as exc:
            if lenient:
                load_issues.append({
                    "code": "parse_error", "file": path, "line": None,
                    "field": None, "message": str(exc),
                })
                continue
            raise

    return {
        "label": label,
        "files": files,
        "manifest": normalized,
        "manifest_raw": manifest,
        "manifest_source": manifest_source,
        "manifest_line_index": manifest_line_index,
        "chapters": chapters,
        "chapter_by_id": chapter_by_id,
        "texts": texts,
        "texts_by_lang": texts_by_lang,
        "actions": actions,
        "asset_docs": asset_docs,
        "load_issues": load_issues,
    }


def _load_project_request(req, lenient=False):
    files_raw = req.get("files")
    if files_raw is None:
        _fail("缺少必需字段 files（路径→文本内容映射）", field="files")
    manifest_raw = _opt(req, "manifest")
    return _load_project_raw(files_raw, manifest_raw, label="project",
                             lenient=lenient)


# ---------------------------------------------------------------------------
# 定义规范化、canonical 序列化与语义比较
# ---------------------------------------------------------------------------

def _normalize_spec(spec, kind):
    if not isinstance(spec, dict):
        return spec
    out = copy.deepcopy(spec)
    if kind == "npcs":
        if "range" not in out:
            out["range"] = 60
        if "once" not in out:
            out["once"] = True
    return out


def _normalize_states_raw(states):
    if states is None:
        return None
    if not isinstance(states, dict):
        return states
    out = {
        "persistence": states.get("persistence") or "session",
        "initial": states.get("initial"),
    }
    for key, spec in states.items():
        if key in storyline.V2_STATE_RESERVED_IDS:
            continue
        if isinstance(spec, dict):
            out[key] = copy.deepcopy(spec)
        else:
            out[key] = spec
    return out


def _normalize_chapter_doc(doc):
    if not isinstance(doc, dict):
        return doc
    out = {}
    rooms = doc.get("rooms")
    out["rooms"] = (dict(sorted(rooms.items()))
                    if isinstance(rooms, dict) else rooms)
    for table in ("npcs", "doors"):
        value = doc.get(table)
        if isinstance(value, dict):
            out[table] = {
                key: _normalize_spec(spec, table)
                for key, spec in sorted(value.items())
            }
        elif value is None:
            out[table] = {}
        else:
            out[table] = value
    out["order"] = list(doc["order"]) if isinstance(doc.get("order"), list) \
        else doc.get("order")
    out["states"] = _normalize_states_raw(doc.get("states"))
    return out


def _normalize_definition_raw(doc):
    """语义归一化（忽略注释/空白/格式/默认值显式化差异）。"""
    if not isinstance(doc, dict):
        return doc
    out = {
        "schema": doc.get("schema"),
        "patch_id": doc.get("patch_id"),
        "flag_id": doc.get("flag_id"),
        "cjk": bool(doc.get("cjk", False)),
    }
    rooms = doc.get("rooms")
    out["rooms"] = (dict(sorted(rooms.items()))
                    if isinstance(rooms, dict) else rooms)
    for table in ("npcs", "doors"):
        value = doc.get(table)
        if isinstance(value, dict):
            out[table] = {
                key: _normalize_spec(spec, table)
                for key, spec in sorted(value.items())
            }
        elif value is None:
            out[table] = {}
        else:
            out[table] = value
    out["order"] = list(doc["order"]) if isinstance(doc.get("order"), list) \
        else doc.get("order")
    states = doc.get("states")
    if states is not None:
        normalized_states = _normalize_states_raw(states)
        ordered = {
            "persistence": normalized_states.get("persistence", "session"),
            "initial": normalized_states.get("initial"),
        }
        for key in sorted(
                key for key in normalized_states
                if key not in storyline.V2_STATE_RESERVED_IDS):
            ordered[key] = normalized_states[key]
        out["states"] = ordered
    return out


def _canonical_model_from_raw(raw):
    """从已校验 raw v2 doc 构建 canonical 模型（供 core.serialize_definition）。"""
    model = {
        "schema": storyline.DEFN_SCHEMA_V2,
        "patch_id": raw["patch_id"],
    }
    if raw.get("flag_id") is not None:
        model["flag_id"] = raw["flag_id"]
    model["cjk"] = bool(raw.get("cjk", False))
    model["rooms"] = {key: raw["rooms"][key]
                      for key in sorted(raw["rooms"])}
    npcs = {}
    for nid in sorted(raw.get("npcs") or {}):
        spec = raw["npcs"][nid]
        norm = _normalize_spec(spec, "npcs")
        ordered = {}
        for key in ("room", "object", "x", "y", "range", "prompt",
                    "yes_text", "no_text", "once"):
            if key in norm:
                ordered[key] = norm[key]
        npcs[nid] = ordered
    model["npcs"] = npcs
    doors = raw.get("doors") or {}
    if doors:
        door_out = {}
        for did in sorted(doors):
            spec = doors[did]
            ordered = {}
            for key in ("from", "to", "x", "y", "spawn_x", "spawn_y"):
                if key in spec:
                    ordered[key] = spec[key]
            door_out[did] = ordered
        model["doors"] = door_out
    model["order"] = list(raw["order"])
    states = raw.get("states")
    if states is not None:
        initial = states.get("initial")
        state_out = {
            "persistence": states.get("persistence", "session"),
            "initial": initial,
        }
        for sid in sorted(
                key for key in states
                if key not in storyline.V2_STATE_RESERVED_IDS):
            spec = states[sid]
            if sid == initial and not spec:
                state_out[sid] = None
            elif isinstance(spec, dict):
                norm = copy.deepcopy(spec)
                if isinstance(norm.get("enter"), dict):
                    enter = norm["enter"]
                    ordered_enter = {}
                    for key in ("npc", "answer"):
                        if key in enter:
                            ordered_enter[key] = enter[key]
                    norm["enter"] = ordered_enter
                state_out[sid] = norm
            else:
                state_out[sid] = spec
        model["states"] = state_out
    return model


def _canonical_defn_text(raw):
    model = _canonical_model_from_raw(raw)
    try:
        return core.serialize_definition(model)
    except errors.ValidationError as exc:
        _fail(f"canonical 定义序列化失败: {exc}")


def _canonical_defn_sha(raw):
    return _sha256_text(_canonical_defn_text(raw))


def _definition_doc_sha(raw):
    return _sha256_obj(_normalize_definition_raw(raw))


def _raw_defn_from_text(text, field="single_defn_text"):
    _require_str(text, field)
    try:
        raw = yaml_min.parse(text)
    except ValueError as exc:
        _fail(f"{field}: YAML 解析失败: {exc}", field=field)
    if not isinstance(raw, dict):
        _fail(f"{field}: 定义必须是映射", field=field)
    try:
        storyline._read_definition_v2(text)
    except storyline.StorylineError as exc:
        _fail(f"{field}: v2 合同校验失败: {exc}", field=field)
    return raw


def _chapter_doc_sha(doc):
    return _sha256_obj(_normalize_chapter_doc(doc))


# ---------------------------------------------------------------------------
# 多文件工程合并 + 语义校验（fail-closed）
# ---------------------------------------------------------------------------

def _issue(code, file, field, message, line=None, **extra):
    item = {
        "code": code, "file": file, "line": line, "field": field,
        "message": message,
    }
    item.update(extra)
    return item


def _line_of(ch, *parts):
    if not isinstance(ch, dict):
        return None
    index = ch.get("line_index") or {}
    return index.get(tuple(parts))


def _table_owners(project):
    owners = {table: {} for table in NODE_TABLES}
    for ch in project["chapters"]:
        doc = ch["doc"]
        for table in ("rooms", "npcs", "doors"):
            value = doc.get(table)
            if isinstance(value, dict):
                for ident in value:
                    if isinstance(ident, str):
                        owners[table].setdefault(ident, []).append(ch["id"])
        states = doc.get("states")
        if isinstance(states, dict):
            for ident in states:
                if ident not in storyline.V2_STATE_RESERVED_IDS \
                        and isinstance(ident, str):
                    owners["states"].setdefault(ident, []).append(ch["id"])
    return owners


def _other_chapter_has(owners, table, ident, chapter_id):
    return any(other != chapter_id for other in owners.get(table, {}).get(ident, []))


def _validate_chapter_semantics(ch, owners, manifest_cjk, issues,
                                manifest_initial=None):
    path = ch["path"]
    cid = ch["id"]
    doc = ch["doc"]
    unknown_top = sorted(set(doc) - CHAPTER_TOP_FIELDS)
    if unknown_top:
        issues.append(_issue(
            "unknown_field", path, unknown_top[0],
            f"章节未知字段 {unknown_top}（允许: {sorted(CHAPTER_TOP_FIELDS)}）"))

    # rooms
    local_rooms = {}
    rooms_raw = doc.get("rooms")
    if rooms_raw is not None:
        if not isinstance(rooms_raw, dict):
            issues.append(_issue(
                "invalid_shape", path, "rooms",
                "rooms 必须是映射（别名 → 房间名）", line=_line_of(ch, "rooms")))
        else:
            if not rooms_raw:
                issues.append(_issue(
                    "invalid_shape", path, "rooms", "rooms 不得为空映射",
                    line=_line_of(ch, "rooms")))
            for alias, name in rooms_raw.items():
                base = f"rooms.{alias}"
                line = _line_of(ch, "rooms", alias)
                if not isinstance(alias, str) \
                        or not NODE_ID_RE.fullmatch(alias):
                    issues.append(_issue(
                        "invalid_id", path, base,
                        f"rooms 别名必须是标识符 {NODE_ID_RE.pattern}"
                        f"（收到 {alias!r}）", line=line))
                    continue
                if not isinstance(name, str) or not name:
                    issues.append(_issue(
                        "invalid_field", path, base,
                        f"rooms.{alias} 必须是非空字符串（收到 {name!r}）",
                        line=line))
                    continue
                local_rooms[alias] = name

    # npcs
    local_npcs = {}
    npcs_raw = doc.get("npcs")
    if npcs_raw is not None:
        if not isinstance(npcs_raw, dict):
            issues.append(_issue(
                "invalid_shape", path, "npcs", "npcs 必须是映射",
                line=_line_of(ch, "npcs")))
        else:
            for nid, spec in npcs_raw.items():
                base = f"npcs.{nid}"
                line = _line_of(ch, "npcs", nid)
                if not isinstance(nid, str) or not NODE_ID_RE.fullmatch(nid) \
                        or "__" in nid:
                    issues.append(_issue(
                        "invalid_id", path, base,
                        f"npcs id 必须是标识符且不含 '__'（收到 {nid!r}）",
                        line=line))
                    continue
                if not isinstance(spec, dict):
                    issues.append(_issue(
                        "invalid_field", path, base,
                        f"{base} 必须是映射（收到 {type(spec).__name__}）",
                        line=line))
                    continue
                local_npcs[nid] = spec
                unknown = sorted(set(spec) - storyline.V2_NPC_FIELDS)
                if unknown:
                    issues.append(_issue(
                        "unknown_field", path, f"{base}.{unknown[0]}",
                        f"{base} 未知字段 {unknown}"
                        f"（允许: {sorted(storyline.V2_NPC_FIELDS)}）",
                        line=_line_of(ch, "npcs", nid, unknown[0]) or line))
                missing = sorted({"room", "object", "x", "y", "prompt"}
                                 - set(spec))
                if missing:
                    issues.append(_issue(
                        "missing_field", path, f"{base}.{missing[0]}",
                        f"{base} 缺少必需字段 {missing}", line=line))
                room_ref = spec.get("room")
                if "room" in spec:
                    if not isinstance(room_ref, str) or not room_ref:
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.room",
                            f"{base}.room 必须是 rooms 别名字符串",
                            line=_line_of(ch, "npcs", nid, "room") or line))
                    elif room_ref not in local_rooms:
                        field_line = _line_of(ch, "npcs", nid, "room") or line
                        if _other_chapter_has(owners, "rooms", room_ref, cid):
                            issues.append(_issue(
                                "cross_chapter_reference", path, f"{base}.room",
                                f"跨章引用：{base}.room 引用房间别名 "
                                f"{room_ref!r}，但该别名不在本章声明"
                                "（跨章引用 fail-closed）", line=field_line))
                        else:
                            issues.append(_issue(
                                "unknown_reference", path, f"{base}.room",
                                f"{base}.room 引用未知房间别名 {room_ref!r}"
                                f"（本章已有: {sorted(local_rooms)}）",
                                line=field_line))
                if "object" in spec and (
                        not isinstance(spec["object"], str)
                        or not spec["object"]):
                    issues.append(_issue(
                        "invalid_field", path, f"{base}.object",
                        f"{base}.object 必须是非空字符串",
                        line=_line_of(ch, "npcs", nid, "object") or line))
                for key in ("x", "y"):
                    if key in spec and (
                            not isinstance(spec[key], int)
                            or isinstance(spec[key], bool)):
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.{key}",
                            f"{base}.{key} 必须是整数",
                            line=_line_of(ch, "npcs", nid, key) or line))
                if "range" in spec and (
                        not isinstance(spec["range"], int)
                        or isinstance(spec["range"], bool)
                        or spec["range"] <= 0):
                    issues.append(_issue(
                        "invalid_field", path, f"{base}.range",
                        f"{base}.range 必须是正整数",
                        line=_line_of(ch, "npcs", nid, "range") or line))
                if "prompt" in spec and (
                        not isinstance(spec["prompt"], str)
                        or not spec["prompt"]):
                    issues.append(_issue(
                        "invalid_field", path, f"{base}.prompt",
                        f"{base}.prompt 必须是非空字符串",
                        line=_line_of(ch, "npcs", nid, "prompt") or line))
                prompt = spec.get("prompt")
                if isinstance(prompt, str):
                    has_choice = "\\C" in prompt
                    for text_key in ("yes_text", "no_text"):
                        value = spec.get(text_key)
                        if has_choice and (
                                not isinstance(value, str) or not value):
                            issues.append(_issue(
                                "missing_field", path, f"{base}.{text_key}",
                                f"{base}.{text_key} 必须是非空字符串"
                                "（prompt 含 \\C 即选择语义）",
                                line=_line_of(ch, "npcs", nid, text_key)
                                or line))
                        elif not has_choice and text_key in spec:
                            issues.append(_issue(
                                "invalid_field", path, f"{base}.{text_key}",
                                f"{base}: 无 \\C 的 prompt 是纯对话，"
                                "不得带 yes_text/no_text",
                                line=_line_of(ch, "npcs", nid, text_key)
                                or line))
                        elif isinstance(value, str) and "\\C" in value:
                            issues.append(_issue(
                                "invalid_field", path, f"{base}.{text_key}",
                                f"{base}.{text_key} 不得含 \\C"
                                "（分支文本防选择框重弹）",
                                line=_line_of(ch, "npcs", nid, text_key)
                                or line))
                    if not manifest_cjk and not has_choice:
                        for text_key in ("prompt",):
                            if isinstance(spec.get(text_key), str):
                                try:
                                    spec[text_key].encode("ascii")
                                except UnicodeEncodeError:
                                    issues.append(_issue(
                                        "non_ascii_text", path,
                                        f"{base}.{text_key}",
                                        f"{base}.{text_key} 含非 ASCII 字符；"
                                        "请声明 cjk: true 或保持 ASCII",
                                        line=_line_of(ch, "npcs", nid,
                                                      text_key) or line))
                if "once" in spec and not isinstance(spec["once"], bool):
                    issues.append(_issue(
                        "invalid_field", path, f"{base}.once",
                        f"{base}.once 必须是布尔",
                        line=_line_of(ch, "npcs", nid, "once") or line))

    # doors
    local_doors = {}
    doors_raw = doc.get("doors")
    if doors_raw is not None:
        if not isinstance(doors_raw, dict):
            issues.append(_issue(
                "invalid_shape", path, "doors", "doors 必须是映射",
                line=_line_of(ch, "doors")))
        else:
            for did, spec in doors_raw.items():
                base = f"doors.{did}"
                line = _line_of(ch, "doors", did)
                if not isinstance(did, str) or not NODE_ID_RE.fullmatch(did) \
                        or "__" in did:
                    issues.append(_issue(
                        "invalid_id", path, base,
                        f"doors id 必须是标识符且不含 '__'（收到 {did!r}）",
                        line=line))
                    continue
                if not isinstance(spec, dict):
                    issues.append(_issue(
                        "invalid_field", path, base,
                        f"{base} 必须是映射（收到 {type(spec).__name__}）",
                        line=line))
                    continue
                local_doors[did] = spec
                unknown = sorted(set(spec) - storyline.V2_DOOR_FIELDS)
                if unknown:
                    issues.append(_issue(
                        "unknown_field", path, f"{base}.{unknown[0]}",
                        f"{base} 未知字段 {unknown}"
                        f"（允许: {sorted(storyline.V2_DOOR_FIELDS)}）",
                        line=_line_of(ch, "doors", did, unknown[0]) or line))
                missing = sorted(storyline.V2_DOOR_FIELDS - set(spec))
                if missing:
                    issues.append(_issue(
                        "missing_field", path, f"{base}.{missing[0]}",
                        f"{base} 缺少必需字段 {missing}", line=line))
                for key in ("from", "to"):
                    if key not in spec:
                        continue
                    target = spec[key]
                    field_line = _line_of(ch, "doors", did, key) or line
                    if not isinstance(target, str) or target not in local_rooms:
                        if isinstance(target, str) \
                                and _other_chapter_has(
                                    owners, "rooms", target, cid):
                            issues.append(_issue(
                                "cross_chapter_reference", path,
                                f"{base}.{key}",
                                f"跨章引用：{base}.{key} 引用房间别名 "
                                f"{target!r}，但该别名不在本章声明"
                                "（跨章引用 fail-closed）",
                                line=field_line))
                        else:
                            issues.append(_issue(
                                "unknown_reference", path, f"{base}.{key}",
                                f"{base}.{key} 必须引用本章 rooms 别名"
                                f"（收到 {target!r}；本章已有: "
                                f"{sorted(local_rooms)}）",
                                line=field_line))
                for key in ("x", "y", "spawn_x", "spawn_y"):
                    if key in spec and (
                            not isinstance(spec[key], int)
                            or isinstance(spec[key], bool)):
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.{key}",
                            f"{base}.{key} 必须是整数",
                            line=_line_of(ch, "doors", did, key) or line))

    # states
    local_states = {}
    states_raw = doc.get("states")
    if states_raw is not None:
        if not isinstance(states_raw, dict) or not states_raw:
            issues.append(_issue(
                "invalid_shape", path, "states",
                "states 必须是非空映射（persistence/initial + 状态 id）",
                line=_line_of(ch, "states")))
        else:
            persistence = states_raw.get("persistence", "session")
            if persistence not in storyline.V2_STATE_PERSISTENCE:
                issues.append(_issue(
                    "invalid_field", path, "states.persistence",
                    f"states.persistence 必须是 "
                    f"{sorted(storyline.V2_STATE_PERSISTENCE)}"
                    f"（收到 {persistence!r}）",
                    line=_line_of(ch, "states", "persistence")))
            initial = states_raw.get("initial") \
                if "initial" in states_raw else None
            if initial is not None and (
                    not isinstance(initial, str) or not initial):
                issues.append(_issue(
                    "invalid_field", path, "states.initial",
                    "states.initial 必须是非空字符串",
                    line=_line_of(ch, "states", "initial")))
                initial = None
            effective_initial = initial
            if effective_initial is None and isinstance(manifest_initial, str):
                effective_initial = manifest_initial
            state_ids = [key for key in states_raw
                         if key not in storyline.V2_STATE_RESERVED_IDS]
            if not state_ids:
                issues.append(_issue(
                    "missing_field", path, "states",
                    "states 除 persistence/initial 外必须声明至少一个状态 id",
                    line=_line_of(ch, "states")))
            for sid in state_ids:
                base = f"states.{sid}"
                line = _line_of(ch, "states", sid)
                if not isinstance(sid, str) or not NODE_ID_RE.fullmatch(sid):
                    issues.append(_issue(
                        "invalid_id", path, base,
                        f"状态 id 必须是标识符（收到 {sid!r}）", line=line))
                    continue
                spec = states_raw[sid]
                if spec is None:
                    if sid != effective_initial:
                        issues.append(_issue(
                            "invalid_field", path, base,
                            f"states.{sid} 规格不能为空"
                            "（裸键形态仅允许用于 initial）", line=line))
                    local_states[sid] = {}
                    continue
                if not isinstance(spec, dict):
                    issues.append(_issue(
                        "invalid_field", path, base,
                        f"{base} 必须是映射（收到 {type(spec).__name__}）",
                        line=line))
                    continue
                local_states[sid] = spec
                unknown = sorted(set(spec) - storyline.V2_STATE_FIELDS)
                if unknown:
                    issues.append(_issue(
                        "unknown_field", path, f"{base}.{unknown[0]}",
                        f"{base} 未知字段 {unknown}"
                        f"（允许: {sorted(storyline.V2_STATE_FIELDS)}）",
                        line=_line_of(ch, "states", sid, unknown[0]) or line))
                if effective_initial is not None \
                        and sid == effective_initial:
                    bad = sorted(set(spec) - {"code"})
                    if bad:
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.{bad[0]}",
                            f"states.initial='{effective_initial}' 只允许声明 "
                            f"code（收到 {bad}）", line=line))
                enter = spec.get("enter")
                if enter is not None:
                    if not isinstance(enter, dict):
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.enter",
                            f"{base}.enter 必须是映射",
                            line=_line_of(ch, "states", sid, "enter")
                            or line))
                    else:
                        unknown_e = sorted(
                            set(enter) - storyline.V2_STATE_ENTER_FIELDS)
                        if unknown_e:
                            issues.append(_issue(
                                "unknown_field", path,
                                f"{base}.enter.{unknown_e[0]}",
                                f"{base}.enter 未知字段 {unknown_e}",
                                line=_line_of(ch, "states", sid, "enter",
                                              unknown_e[0]) or line))
                        npc_ref = enter.get("npc")
                        field_line = _line_of(ch, "states", sid, "enter",
                                              "npc") or line
                        if not isinstance(npc_ref, str) \
                                or npc_ref not in local_npcs:
                            if isinstance(npc_ref, str) \
                                    and _other_chapter_has(
                                        owners, "npcs", npc_ref, cid):
                                issues.append(_issue(
                                    "cross_chapter_reference", path,
                                    f"{base}.enter.npc",
                                    f"跨章引用：{base}.enter.npc 引用 NPC "
                                    f"{npc_ref!r}，但该 NPC 不在本章声明"
                                    "（跨章引用 fail-closed）",
                                    line=field_line))
                            else:
                                issues.append(_issue(
                                    "unknown_reference", path,
                                    f"{base}.enter.npc",
                                    f"{base}.enter.npc 必须引用本章 npc id"
                                    f"（收到 {npc_ref!r}；本章已有: "
                                    f"{sorted(local_npcs)}）",
                                    line=field_line))
                        if isinstance(npc_ref, str) and npc_ref in local_npcs:
                            npc_spec = local_npcs[npc_ref]
                            answer = enter.get("answer")
                            if isinstance(npc_spec.get("prompt"), str) \
                                    and "\\C" in npc_spec["prompt"]:
                                if answer not in ("yes", "no"):
                                    issues.append(_issue(
                                        "invalid_field", path,
                                        f"{base}.enter.answer",
                                        f"{base}.enter.answer 必须是 "
                                        "'yes'|'no'（npcs.{npc_ref} 为选择 npc）",
                                        line=_line_of(ch, "states", sid,
                                                      "enter", "answer")
                                        or field_line))
                            elif answer is not None:
                                issues.append(_issue(
                                    "invalid_field", path,
                                    f"{base}.enter.answer",
                                    f"{base}.enter.answer 不得出现"
                                    f"（npcs.{npc_ref} 为纯对话 npc）",
                                    line=_line_of(ch, "states", sid,
                                                  "enter", "answer")
                                    or field_line))
                require = spec.get("require")
                if require is not None:
                    field_line = _line_of(ch, "states", sid, "require") or line
                    if "enter" not in spec:
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.require",
                            f"{base}.require 必须与 enter 同现",
                            line=field_line))
                    if not isinstance(require, str) \
                            or require not in state_ids:
                        if isinstance(require, str) \
                                and _other_chapter_has(
                                    owners, "states", require, cid):
                            issues.append(_issue(
                                "cross_chapter_reference", path,
                                f"{base}.require",
                                f"跨章引用：{base}.require 引用状态 "
                                f"{require!r}，但该状态不在本章声明"
                                "（跨章引用 fail-closed）",
                                line=field_line))
                        else:
                            issues.append(_issue(
                                "unknown_reference", path, f"{base}.require",
                                f"{base}.require 必须引用本章已声明状态"
                                f"（收到 {require!r}）",
                                line=field_line))
                    elif require == sid:
                        issues.append(_issue(
                            "invalid_field", path, f"{base}.require",
                            f"{base}.require 不得自指", line=field_line))
                code = spec.get("code")
                if code is not None and (
                        not isinstance(code, int) or isinstance(code, bool)
                        or not (0 <= code <= 999)):
                    issues.append(_issue(
                        "invalid_field", path, f"{base}.code",
                        f"{base}.code 必须是 0-999 整数（收到 {code!r}）",
                        line=_line_of(ch, "states", sid, "code") or line))
            if initial is not None and initial not in state_ids:
                field_line = _line_of(ch, "states", "initial") or \
                    _line_of(ch, "states")
                if _other_chapter_has(owners, "states", initial, cid):
                    issues.append(_issue(
                        "cross_chapter_reference", path, "states.initial",
                        f"跨章引用：states.initial 引用状态 {initial!r}，"
                        "但该状态不在本章声明（跨章引用 fail-closed）",
                        line=field_line))
                else:
                    issues.append(_issue(
                        "unknown_reference", path, "states.initial",
                        f"states.initial 引用未声明状态 {initial!r}"
                        f"（本章已有: {sorted(state_ids)}）",
                        line=field_line))

    # order（章节内校验 + 完整性）
    order_raw = doc.get("order")
    order_refs = []
    seen_order = {}
    if order_raw is not None:
        if not isinstance(order_raw, list):
            issues.append(_issue(
                "invalid_shape", path, "order",
                "order 必须是标量序列（\"<kind>:<id>\"）",
                line=_line_of(ch, "order")))
            order_raw = []
        for index, ref in enumerate(order_raw):
            field = f"order[{index}]"
            line = _line_of(ch, "order", f"[{index}]") or \
                _line_of(ch, "order")
            if not isinstance(ref, str) or ":" not in ref:
                issues.append(_issue(
                    "invalid_order_ref", path, field,
                    f"{field} 必须是 \"<kind>:<id>\"（收到 {ref!r}）",
                    line=line))
                continue
            kind, _, oid = ref.partition(":")
            if kind not in storyline.V2_ORDER_KINDS:
                issues.append(_issue(
                    "invalid_order_ref", path, field,
                    f"{field} 未知 kind {kind!r}"
                    f"（允许: {sorted(storyline.V2_ORDER_KINDS)}）",
                    line=line))
                continue
            local_table = local_npcs if kind == "npc" else local_doors
            if oid not in local_table:
                if _other_chapter_has(owners,
                                      "npcs" if kind == "npc" else "doors",
                                      oid, cid):
                    issues.append(_issue(
                        "cross_chapter_reference", path, field,
                        f"跨章引用：{field} 引用 {kind} {oid!r}，"
                        "但该节点不在本章声明（跨章引用 fail-closed）",
                        line=line))
                else:
                    issues.append(_issue(
                        "unknown_reference", path, field,
                        f"{field} 引用不存在的 {kind} id {oid!r}"
                        f"（本章已有: {sorted(local_table)}）",
                        line=line))
                continue
            key = f"{kind}:{oid}"
            if key in seen_order:
                issues.append(_issue(
                    "duplicate_order_ref", path, field,
                    f"{field} 重复引用 {key}"
                    f"（首次在 order[{seen_order[key]}]）", line=line))
            else:
                seen_order[key] = index
                order_refs.append(key)
    declared = {f"npc:{nid}" for nid in local_npcs} | \
        {f"door:{did}" for did in local_doors}
    missing_entries = sorted(declared - set(order_refs))
    if missing_entries:
        for key in missing_entries:
            issues.append(_issue(
                "missing_order_entry", path, "order",
                f"order 缺少 {key}（每个 npc/door 必须恰好排入执行序一次）",
                line=_line_of(ch, "order")))
    return {
        "rooms": local_rooms, "npcs": local_npcs, "doors": local_doors,
        "states": local_states, "state_ids": set(local_states),
        "order": order_refs, "order_raw": order_raw,
    }


def _merge_project(project):
    """合并多文件工程 → canonical v2 定义，并返回源定位元数据。

    校验失败抛 errors.ValidationError（.issues 附带结构化问题列表）。
    """
    chapters = project["chapters"]
    manifest = project["manifest"]
    owners = _table_owners(project)
    issues = []

    # 1) 同表重复 ID（跨章节）
    for table in NODE_TABLES:
        for ident, chapter_ids in sorted(owners[table].items()):
            if len(chapter_ids) > 1:
                for chapter_id in chapter_ids:
                    ch = project["chapter_by_id"][chapter_id]
                    line = (_line_of(ch, table, ident)
                            if table in ("rooms", "npcs", "doors")
                            else _line_of(ch, "states", ident))
                    issues.append(_issue(
                        "duplicate_id", ch["path"], f"{table}.{ident}",
                        f"重复 {table} ID {ident!r}（声明于章节 "
                        f"{chapter_ids}；合并 fail-closed）", line=line))

    # 2) 每章语义/引用校验（跨章引用拒）
    local_by_chapter = {}
    for ch in chapters:
        local_issues = []
        local = _validate_chapter_semantics(
            ch, owners, bool(manifest["cjk"]), local_issues,
            manifest_initial=manifest.get("initial"))
        local_by_chapter[ch["id"]] = local
        issues.extend(local_issues)

    # 3) 章节合并（顺序按 manifest.chapters），并检查全局 order 重复/缺项
    merged_rooms = {}
    merged_npcs = {}
    merged_doors = {}
    merged_order = []
    order_occurrences = {}
    state_occurrences = []
    persistence_values = []
    initial_values = []
    chapter_initial_locations = []

    for ch in chapters:
        local = local_by_chapter[ch["id"]]
        for alias in sorted(local["rooms"]):
            merged_rooms[alias] = local["rooms"][alias]
        for nid in sorted(local["npcs"]):
            merged_npcs[nid] = copy.deepcopy(local["npcs"][nid])
        for did in sorted(local["doors"]):
            merged_doors[did] = copy.deepcopy(local["doors"][did])
        for sid in sorted(local["states"]):
            states_raw = ch["doc"].get("states")
            if isinstance(states_raw, dict):
                raw_spec = states_raw.get(sid)
                state_occurrences.append((sid, copy.deepcopy(raw_spec), ch))

        doc = ch["doc"]
        order_raw = doc.get("order")
        if isinstance(order_raw, list):
            for local_index, raw_ref in enumerate(order_raw):
                if isinstance(raw_ref, str):
                    merged_order.append(raw_ref)
                    order_occurrences.setdefault(raw_ref, []).append(
                        (ch, local_index))

        states_raw = doc.get("states")
        if isinstance(states_raw, dict):
            persistence_values.append(
                (ch, states_raw.get("persistence", "session"), states_raw))
            if "initial" in states_raw and states_raw.get("initial") is not None:
                initial_values.append(
                    (ch, states_raw.get("initial"),
                     _line_of(ch, "states", "initial")
                     or _line_of(ch, "states")))
                chapter_initial_locations.append((ch, states_raw.get("initial")))

    # 全局 order 重复
    for raw_ref, occurrences in sorted(order_occurrences.items()):
        if len(occurrences) > 1:
            for ch, local_index in occurrences:
                line = _line_of(ch, "order", f"[{local_index}]") or \
                    _line_of(ch, "order")
                issues.append(_issue(
                    "duplicate_order_ref", ch["path"],
                    f"order[{local_index}]",
                    f"order 重复引用 {raw_ref}（共 {len(occurrences)} 处；"
                    "顺序重复 fail-closed）", line=line))
    # 全局 order 完整性（章节内已检查，此处兜底）
    declared_all = {f"npc:{nid}" for nid in merged_npcs} | \
        {f"door:{did}" for did in merged_doors}
    present_order = set(merged_order)
    for key in sorted(declared_all - present_order):
        issues.append(_issue(
            "missing_order_entry", chapters[0]["path"] if chapters else
            project["manifest_source"], "order",
            f"合并 order 缺少 {key}（每个 npc/door 必须恰好排入执行序一次）",
            line=None))

    # states persistence / initial 汇聚
    effective_persistence = "session"
    if persistence_values:
        values = [value for _ch, value, _raw in persistence_values]
        if len(set(values)) > 1:
            first_ch = persistence_values[0][0]
            for ch, value, _raw in persistence_values:
                if value != values[0]:
                    issues.append(_issue(
                        "states_persistence_conflict", ch["path"],
                        "states.persistence",
                        f"章节间 states.persistence 不一致: {values}"
                        "（冲突 fail-closed）",
                        line=_line_of(ch, "states", "persistence")))
        effective_persistence = values[0]

    manifest_initial = manifest["initial"]
    first_chapter_initial = (chapter_initial_locations[0][1]
                             if chapter_initial_locations else None)
    if manifest_initial is not None and first_chapter_initial is not None \
            and manifest_initial != first_chapter_initial:
        issues.append(_issue(
            "states_initial_conflict", project["manifest_source"], "initial",
            f"manifest.initial={manifest_initial!r} 与章节 states.initial="
            f"{first_chapter_initial!r} 冲突（失败保护）",
            line=(project.get("manifest_line_index") or {}).get(("initial",))))
    for ch, value, line in initial_values:
        if first_chapter_initial is not None \
                and value != first_chapter_initial:
            issues.append(_issue(
                "states_initial_conflict", ch["path"], "states.initial",
                f"章节间 states.initial 不一致: {first_chapter_initial!r} vs "
                f"{value!r}（初始状态定义 fail-closed）", line=line))
    effective_initial = manifest_initial \
        if manifest_initial is not None else first_chapter_initial
    merged_state_specs = {}
    for sid, raw_spec, ch in state_occurrences:
        merged_state_specs[sid] = raw_spec
    state_ids = set(merged_state_specs)
    if state_ids:
        if effective_initial is None:
            issues.append(_issue(
                "states_initial_missing", project["manifest_source"],
                "states.initial",
                "states.initial 必须显式声明（manifest.initial 或章节 "
                "states.initial；缺失 fail-closed）",
                line=(project.get("manifest_line_index") or {})
                .get(("initial",))))
        elif effective_initial not in state_ids:
            if owners["states"].get(effective_initial):
                owner_desc = owners["states"][effective_initial]
                message = (f"states.initial 引用状态 {effective_initial!r}，"
                           f"但该状态定义在另一章节 {owner_desc}"
                           "（跨章引用/初始状态 fail-closed）")
            else:
                message = (f"states.initial 引用未声明状态 "
                           f"{effective_initial!r}（已声明: "
                           f"{sorted(state_ids)}）")
            source_file = project["manifest_source"] \
                if manifest_initial is not None else (
                    chapter_initial_locations[0][0]["path"]
                    if chapter_initial_locations
                    else project["manifest_source"])
            line = None
            if manifest_initial is not None:
                line = (project.get("manifest_line_index") or {}).get(
                    ("initial",))
            elif chapter_initial_locations:
                ch0, _value = chapter_initial_locations[0]
                line = _line_of(ch0, "states", "initial") or \
                    _line_of(ch0, "states")
            issues.append(_issue(
                "states_initial_invalid", source_file, "states.initial",
                message, line=line))
    elif effective_initial is not None:
        issues.append(_issue(
            "states_initial_without_states", project["manifest_source"],
            "initial",
            f"manifest.initial={effective_initial!r} 但工程未声明任何状态",
            line=(project.get("manifest_line_index") or {})
            .get(("initial",))))

    if issues:
        issues = sorted(
            issues, key=lambda item: (
                item.get("file") or "", item.get("line") or 0,
                item.get("field") or "", item.get("code") or "",
                item.get("message") or ""))
        preview = "; ".join(
            f"{item['file']}:{item['line'] or '-'} {item['field']}: "
            f"{item['message']}" for item in issues[:6])
        if len(issues) > 6:
            preview += f"（另有 {len(issues) - 6} 项）"
        _fail(f"工程合并校验失败（{len(issues)} 项）: {preview}",
              code="merge_failed", issues=issues)

    # 组装 merged raw doc（表按 ID 排序；order 按章节顺序拼接）
    merged = {
        "schema": storyline.DEFN_SCHEMA_V2,
        "patch_id": manifest["patch_id"],
    }
    if manifest["flag_id"] is not None:
        merged["flag_id"] = manifest["flag_id"]
    merged["cjk"] = bool(manifest["cjk"])
    merged["rooms"] = {key: merged_rooms[key] for key in sorted(merged_rooms)}
    merged["npcs"] = {key: merged_npcs[key] for key in sorted(merged_npcs)}
    if merged_doors:
        merged["doors"] = {key: merged_doors[key]
                           for key in sorted(merged_doors)}
    merged["order"] = merged_order
    if state_ids:
        states_out = {
            "persistence": effective_persistence,
            "initial": effective_initial,
        }
        for sid in sorted(state_ids):
            spec = copy.deepcopy(merged_state_specs[sid])
            if sid == effective_initial and (
                    spec is None or spec == {}):
                spec = None
            states_out[sid] = spec
        merged["states"] = states_out

    try:
        merged_text = _canonical_defn_text(merged)
        storyline._read_definition_v2(merged_text)
    except errors.ValidationError:
        raise
    except storyline.StorylineError as exc:
        _fail(f"合并定义未通过 storyline v2 校验: {exc}",
              code="storyline_validation")

    # 源定位元数据（nodes / order / states）
    node_sources = {}
    for table in ("rooms", "npcs", "doors"):
        for ch in chapters:
            raw = ch["doc"].get(table)
            if not isinstance(raw, dict):
                continue
            for ident in sorted(raw):
                if ident not in node_sources:
                    node_sources[(table, ident)] = {
                        "file": ch["path"],
                        "line": _line_of(ch, table, ident),
                        "field": f"{table}.{ident}",
                        "chapter": ch["id"],
                        "chapter_obj": ch,
                    }
    for sid in sorted(state_ids):
        for ch in chapters:
            raw = ch["doc"].get("states")
            if isinstance(raw, dict) and sid in raw:
                node_sources[("states", sid)] = {
                    "file": ch["path"],
                    "line": _line_of(ch, "states", sid),
                    "field": f"states.{sid}",
                    "chapter": ch["id"],
                    "chapter_obj": ch,
                }
                break

    order_sources = []
    for occurrence in order_occurrences.items():
        _ref, entries = occurrence
        # 全局顺序需要按 merged_order 展开（occurrence list 保持章节顺序）
    global_index = 0
    for ch in chapters:
        order_raw = ch["doc"].get("order")
        if not isinstance(order_raw, list):
            continue
        for local_index, raw_ref in enumerate(order_raw):
            order_sources.append({
                "file": ch["path"],
                "line": _line_of(ch, "order", f"[{local_index}]")
                or _line_of(ch, "order"),
                "field": f"order[{global_index}]",
                "chapter": ch["id"],
                "chapter_obj": ch,
                "local_index": local_index,
                "value": raw_ref,
            })
            global_index += 1

    initial_source = None
    if effective_initial is not None:
        if manifest_initial is not None:
            initial_source = {
                "file": project["manifest_source"],
                "line": (project.get("manifest_line_index") or {})
                .get(("initial",)),
                "field": "initial",
            }
        elif chapter_initial_locations:
            ch0, _value = chapter_initial_locations[0]
            initial_source = {
                "file": ch0["path"],
                "line": _line_of(ch0, "states", "initial")
                or _line_of(ch0, "states"),
                "field": "states.initial",
            }

    return {
        "raw": merged,
        "model": _canonical_model_from_raw(merged),
        "text": merged_text,
        "defn_sha256": _sha256_text(merged_text),
        "issues": [],
        "node_sources": node_sources,
        "order_sources": order_sources,
        "initial_source": initial_source,
        "state_meta": {
            "persistence": effective_persistence,
            "initial": effective_initial,
        },
        "owners": owners,
    }


def _collect_source_refs(project, merge_info):
    """为合并后节点/顺序/文本字段输出 {ref,file,line,field} 定位。"""
    refs = []

    def add(ref, file, line, field, kind, **extra):
        item = {
            "ref": ref, "file": file, "line": line, "field": field,
            "kind": kind,
        }
        if line is None:
            item["note"] = "源文件中未精确定位到行号，已给出字段定位"
        item.update(extra)
        refs.append(item)

    raw = merge_info["raw"]
    node_sources = merge_info["node_sources"]
    for table in ("rooms", "npcs", "doors"):
        for ident in sorted(raw.get(table) or {}):
            source = node_sources.get((table, ident))
            if source is None:
                add(f"{table}.{ident}", None, None, f"{table}.{ident}",
                    table, note="未找到源章节定位")
                continue
            add(f"{table}.{ident}", source["file"], source["line"],
                source["field"], table, chapter=source.get("chapter"))
    for sid in sorted(
            key for key in (raw.get("states") or {})
            if key not in storyline.V2_STATE_RESERVED_IDS):
        source = node_sources.get(("states", sid))
        if source is None:
            add(f"states.{sid}", None, None, f"states.{sid}", "states")
        else:
            add(f"states.{sid}", source["file"], source["line"],
                source["field"], "states",
                chapter=source.get("chapter"))
    initial_source = merge_info.get("initial_source")
    if initial_source is not None:
        add("states.initial", initial_source["file"],
            initial_source["line"], initial_source["field"], "state_initial")

    for index, source in enumerate(merge_info["order_sources"]):
        add(f"order[{index}]", source["file"], source["line"],
            f"order[{index}]", "order", value=source["value"],
            chapter=source.get("chapter"), local_index=source["local_index"])

    # NPC 文本字段（定义章节内）
    for nid in sorted(raw.get("npcs") or {}):
        spec = raw["npcs"][nid]
        source = node_sources.get(("npcs", nid))
        if source is None:
            continue
        ch = source.get("chapter_obj")
        for field_name in TEXT_FIELDS:
            if field_name not in spec:
                continue
            line = (_line_of(ch, "npcs", nid, field_name)
                    if ch is not None else None)
            if line is None:
                line = source["line"]
            add(f"npcs.{nid}.{field_name}", source["file"], line,
                f"npcs.{nid}.{field_name}", "text_field")

    # 文本表条目
    for text_record in project.get("texts", []):
        lang = text_record["lang"]
        file_path = text_record["path"]
        line_index = text_record.get("line_index") or {}
        for entry in sorted(text_record.get("entries", []),
                            key=lambda item: item["ref"]):
            json_path = tuple(entry.get("json_path") or ())
            line = line_index.get(json_path)
            add(f"texts.{lang}.{entry['ref']}", file_path, line,
                entry["ref"], "text_table", language=lang)

    refs.sort(key=lambda item: (
        {"rooms": 0, "npcs": 1, "doors": 2, "states": 3,
         "state_initial": 4, "order": 5, "text_field": 6,
         "text_table": 7}.get(item["kind"], 99),
        item["ref"],
    ))
    return refs


def _collect_resource_refs(project, merged_raw):
    """收集工程对资源（房间名 / NPC object）的引用及来源定位。"""
    refs = []
    sources = {}
    for ch in project["chapters"]:
        doc = ch["doc"]
        rooms = doc.get("rooms")
        if isinstance(rooms, dict):
            for alias, name in sorted(rooms.items()):
                if not isinstance(name, str):
                    continue
                line = _line_of(ch, "rooms", alias)
                item = {
                    "kind": "room", "id": name,
                    "ref": f"rooms.{alias}", "file": ch["path"],
                    "line": line, "field": f"rooms.{alias}",
                }
                refs.append(item)
        npcs = doc.get("npcs")
        if isinstance(npcs, dict):
            for nid, spec in sorted(npcs.items()):
                if not isinstance(spec, dict):
                    continue
                obj = spec.get("object")
                if isinstance(obj, str) and obj:
                    line = _line_of(ch, "npcs", nid, "object") \
                        or _line_of(ch, "npcs", nid)
                    refs.append({
                        "kind": "object", "id": obj,
                        "ref": f"npcs.{nid}.object", "file": ch["path"],
                        "line": line, "field": f"npcs.{nid}.object",
                    })
    for item in refs:
        key = (item["kind"], item["id"])
        sources.setdefault(key, []).append(item)
    return refs, sources


# ---------------------------------------------------------------------------
# 工程快照 / 摘要
# ---------------------------------------------------------------------------

def _project_snapshot(project):
    manifest = project["manifest"]
    chapters = [
        {"id": ch["id"], "doc": _normalize_chapter_doc(ch["doc"])}
        for ch in project["chapters"]
    ]
    texts = {
        record["lang"]: {
            key: value
            for key, value in sorted(record["entry_map"].items())
        }
        for record in project["texts"]
    }
    assets = {
        "files": {
            path: project["asset_docs"][path]
            for path in sorted(project["asset_docs"])
        },
        "inline_assets": sorted(manifest.get("inline_assets") or []),
        "inline_catalog": manifest.get("inline_catalog"),
    }
    actions = {
        record["path"]: record["doc"]
        for record in project["actions"]
    }
    return {
        "project_schema": PROJECT_SCHEMA,
        "manifest": {
            "patch_id": manifest["patch_id"],
            "flag_id": manifest["flag_id"],
            "cjk": bool(manifest["cjk"]),
            "initial": manifest["initial"],
            "chapters": [ch["id"] for ch in project["chapters"]],
            "texts": [record["lang"] for record in project["texts"]],
        },
        "chapters": chapters,
        "texts": texts,
        "assets": assets,
        "actions": actions,
    }


def _project_snapshot_sha(project):
    return _sha256_obj(_project_snapshot(project))


def _project_counts(project, merge_info=None):
    if merge_info is None:
        merged = _merge_project(project)
    else:
        merged = merge_info
    raw = merged["raw"]
    return {
        "chapters": len(project["chapters"]),
        "rooms": len(raw.get("rooms") or {}),
        "npcs": len(raw.get("npcs") or {}),
        "doors": len(raw.get("doors") or {}),
        "states": len([key for key in (raw.get("states") or {})
                       if key not in storyline.V2_STATE_RESERVED_IDS]),
        "order": len(raw.get("order") or []),
        "text_languages": len(project["texts"]),
        "actions": len(project["actions"]),
    }


# ---------------------------------------------------------------------------
# ops: merge / source_refs / partial_validate / duplicates
# ---------------------------------------------------------------------------

def _op_merge(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    single_text = _pick_alias(
        req, ("single_defn_text", "defn_text"), "merge 的对比定义")
    equivalent_to = {
        "checked": False, "equal": None, "differences": [],
    }
    if single_text is not None:
        single_raw = _raw_defn_from_text(single_text)
        merged_norm = _normalize_definition_raw(merged["raw"])
        single_norm = _normalize_definition_raw(single_raw)
        differences = _diff_json(merged_norm, single_norm)
        equivalent_to = {
            "checked": True,
            "equal": not differences,
            "differences": differences,
            "single_defn_sha256": _canonical_defn_sha(single_raw),
            "merged_defn_sha256": merged["defn_sha256"],
        }
    refs = _collect_source_refs(project, merged)
    return {
        "schema": MERGE_SCHEMA,
        "project_schema": PROJECT_SCHEMA,
        "patch_id": merged["raw"]["patch_id"],
        "chapters": [ch["id"] for ch in project["chapters"]],
        "merged_defn_text": merged["text"],
        "defn_sha256": merged["defn_sha256"],
        "snapshot_sha256": _project_snapshot_sha(project),
        "equivalent_to": equivalent_to,
        "equivalent": equivalent_to["equal"],
        "refs": refs,
        "summary": _project_counts(project, merged),
    }


def _op_source_refs(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    refs = _collect_source_refs(project, merged)
    missing = [item["ref"] for item in refs if item.get("line") is None]
    return {
        "schema": SOURCE_REFS_SCHEMA,
        "patch_id": merged["raw"]["patch_id"],
        "refs": refs,
        "ref_count": len(refs),
        "missing_line_refs": missing,
    }


def _ref_node_target(ref):
    """解析文本 ref 指向的节点表/ID（供引用完整性检查/重复分类）。"""
    text = ref
    if text.startswith("texts."):
        parts = text.split(".")
        if len(parts) >= 4:
            text = ".".join(parts[2:])
    parts = text.split(".")
    if parts[0] == "rooms" and len(parts) >= 2:
        return "rooms", parts[1]
    if parts[0] in ("npcs", "doors", "states") and len(parts) >= 2:
        if parts[0] == "states" and parts[1] == "initial":
            return "states.initial", "initial"
        return parts[0], parts[1]
    return None, None


def _op_partial_validate(req):
    files_raw = _require(req, "files")
    manifest_raw = _opt(req, "manifest")
    changed_raw = _require(req, "changed_files")
    if not isinstance(changed_raw, list):
        _fail("changed_files 必须是相对路径字符串列表", field="changed_files")
    changed_files = []
    for index, item in enumerate(changed_raw):
        changed_files.append(
            _normalize_path(item, f"changed_files[{index}]"))
    if len(set(changed_files)) != len(changed_files):
        _fail("changed_files 含重复路径", field="changed_files")
    changed_set = set(changed_files)
    try:
        project = _load_project_raw(files_raw, manifest_raw, label="project",
                                     lenient=True)
    except errors.ValidationError as exc:
        return {
            "schema": PARTIAL_VALIDATE_SCHEMA,
            "changed_files": changed_files,
            "checked_files": [],
            "errors": [{
                "code": "parse_error",
                "file": "project.json",
                "line": None,
                "field": getattr(exc, "field", None),
                "message": str(exc),
            }],
            "warnings": [],
            "reused_chapters": [],
            "valid": False,
        }
    files = project["files"]
    errors = []
    warnings = []

    for path in changed_files:
        if path not in files:
            errors.append({
                "code": "missing_file", "file": path, "line": None,
                "field": None,
                "message": f"changed_files 指向工程中不存在的文件：{path}",
            })
    for issue in project["load_issues"]:
        issue_copy = dict(issue)
        if issue["file"] in changed_set:
            errors.append(issue_copy)
        else:
            issue_copy["code"] = "unchanged_parse_error"
            warnings.append(issue_copy)

    owners = _table_owners(project)
    cjk = bool(project["manifest"]["cjk"])
    # 仅对变更章节执行完整语义/引用检查
    for ch in project["chapters"]:
        if ch["path"] not in changed_set:
            continue
        local_issues = []
        _validate_chapter_semantics(
            ch, owners, cjk, local_issues,
            manifest_initial=project["manifest"].get("initial"))
        errors.extend(local_issues)

    # 跨文件/跨章节重复 ID：只在变更文件侧报告（未改章节假定预检通过）
    for table in NODE_TABLES:
        for ident, chapter_ids in sorted(owners[table].items()):
            if len(chapter_ids) > 1:
                for chapter_id in chapter_ids:
                    ch = project["chapter_by_id"][chapter_id]
                    if ch["path"] not in changed_set:
                        continue
                    line = _line_of(ch, table, ident) \
                        if table != "states" else _line_of(ch, "states", ident)
                    errors.append({
                        "code": "duplicate_id", "file": ch["path"],
                        "line": line, "field": f"{table}.{ident}",
                        "message": f"重复 {table} ID {ident!r}"
                                   f"（章节 {chapter_ids}；变更引入重复）",
                    })

    # 跨文件引用完整性：文本表 ref 指向的节点必须存在
    for text_record in project["texts"]:
        file_path = text_record["path"]
        changed_text = file_path in changed_set
        for entry in text_record["entries"]:
            table, ident = _ref_node_target(entry["ref"])
            line = (text_record.get("line_index") or {}).get(
                tuple(entry.get("json_path") or ()))
            field = entry["ref"]
            if table is None:
                if changed_text:
                    warnings.append({
                        "code": "unknown_text_ref_prefix", "file": file_path,
                        "line": line, "field": field,
                        "message": f"文本条目 {field!r} 无法映射到已知节点表"
                                   "（仅提示）",
                    })
                continue
            if table == "states.initial":
                states_ids = set(owners["states"])
                if ident not in states_ids and ident != "initial":
                    errors.append({
                        "code": "missing_reference", "file": file_path,
                        "line": line, "field": field,
                        "message": f"文本条目 {field!r} 指向缺失状态 {ident!r}",
                    })
                continue
            if ident not in owners.get(table, {}):
                errors.append({
                    "code": "missing_reference", "file": file_path,
                    "line": line, "field": field,
                    "message": f"文本条目 {field!r} 指向缺失节点 "
                               f"{table}.{ident}（跨文件引用不完整）",
                })

    reused = []
    for ch in project["chapters"]:
        if ch["path"] in changed_set:
            continue
        doc = ch["doc"]
        rooms = doc.get("rooms") if isinstance(doc.get("rooms"), dict) else {}
        npcs = doc.get("npcs") if isinstance(doc.get("npcs"), dict) else {}
        doors = doc.get("doors") if isinstance(doc.get("doors"), dict) else {}
        order = doc.get("order") if isinstance(doc.get("order"), list) else []
        states_raw = doc.get("states")
        state_ids = ([key for key in states_raw
                      if key not in storyline.V2_STATE_RESERVED_IDS]
                     if isinstance(states_raw, dict) else [])
        reused.append({
            "chapter": ch["id"], "file": ch["path"],
            "sha256": _sha256_text(ch["text"]),
            "reused": True,
            "counts": {
                "rooms": len(rooms), "npcs": len(npcs),
                "doors": len(doors), "order": len(order),
                "states": len(state_ids),
            },
        })
    if not changed_files:
        warnings.append({
            "code": "empty_changed_files", "file": None, "line": None,
            "field": "changed_files",
            "message": "changed_files 为空：未校验任何文件，未改章节摘要已复用",
        })

    errors.sort(key=lambda item: (
        item.get("file") or "", item.get("line") or 0,
        item.get("field") or "", item.get("code") or "",
        item.get("message") or ""))
    warnings.sort(key=lambda item: (
        item.get("file") or "", item.get("line") or 0,
        item.get("field") or "", item.get("code") or "",
        item.get("message") or ""))
    checked = sorted(path for path in changed_files if path in files)
    return {
        "schema": PARTIAL_VALIDATE_SCHEMA,
        "changed_files": changed_files,
        "checked_files": checked,
        "errors": errors,
        "warnings": warnings,
        "reused_chapters": reused,
        "valid": not errors,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }


def _chapter_nodes_for_duplicates(project):
    occurrences = []
    id_occurrences = {table: {} for table in NODE_TABLES}
    text_occurrences = []
    for ch in project["chapters"]:
        doc = ch["doc"]
        rooms = doc.get("rooms")
        if isinstance(rooms, dict):
            for alias in sorted(rooms):
                if not isinstance(alias, str):
                    continue
                item = {
                    "table": "rooms", "id": alias,
                    "file": ch["path"],
                    "line": _line_of(ch, "rooms", alias),
                    "chapter": ch["id"],
                    "field": f"rooms.{alias}",
                }
                occurrences.append(item)
                id_occurrences["rooms"].setdefault(alias, []).append(item)
        for table in ("npcs", "doors"):
            raw = doc.get(table)
            if not isinstance(raw, dict):
                continue
            for ident, spec in sorted(raw.items()):
                if not isinstance(ident, str):
                    continue
                item = {
                    "table": table, "id": ident,
                    "file": ch["path"],
                    "line": _line_of(ch, table, ident),
                    "chapter": ch["id"],
                    "field": f"{table}.{ident}",
                }
                occurrences.append(item)
                id_occurrences[table].setdefault(ident, []).append(item)
                if table == "npcs" and isinstance(spec, dict):
                    for field_name in TEXT_FIELDS:
                        value = spec.get(field_name)
                        if isinstance(value, str) and value:
                            line = (_line_of(ch, "npcs", ident, field_name)
                                    or item["line"])
                            text_occurrences.append({
                                "text": value,
                                "node": f"npcs.{ident}",
                                "field": f"npcs.{ident}.{field_name}",
                                "file": ch["path"], "line": line,
                                "origin": "definition",
                                "lang": None,
                            })
        states = doc.get("states")
        if isinstance(states, dict):
            for sid in sorted(states):
                if sid in storyline.V2_STATE_RESERVED_IDS \
                        or not isinstance(sid, str):
                    continue
                item = {
                    "table": "states", "id": sid,
                    "file": ch["path"],
                    "line": _line_of(ch, "states", sid),
                    "chapter": ch["id"],
                    "field": f"states.{sid}",
                }
                occurrences.append(item)
                id_occurrences["states"].setdefault(sid, []).append(item)
    for text_record in project.get("texts", []):
        line_index = text_record.get("line_index") or {}
        for entry in text_record.get("entries", []):
            value = entry.get("value")
            if not isinstance(value, str) or not value:
                continue
            ref = entry["ref"]
            node, field = _text_ref_node_field(ref)
            line = line_index.get(tuple(entry.get("json_path") or ()))
            text_occurrences.append({
                "text": value, "node": node, "field": field,
                "file": text_record["path"], "line": line,
                "origin": "text_table", "lang": text_record["lang"],
                "raw_ref": ref,
            })
    return occurrences, id_occurrences, text_occurrences


def _text_ref_node_field(ref):
    text = ref
    if text.startswith("texts."):
        parts = text.split(".")
        if len(parts) >= 4:
            text = ".".join(parts[2:])
    parts = text.split(".")
    if parts[0] in ("rooms", "npcs", "doors", "states") and len(parts) >= 2:
        return ".".join(parts[:2]), text
    return text, text


def _op_duplicates(req):
    project = _load_project_request(req)
    _occurrences, id_occurrences, text_occurrences = \
        _chapter_nodes_for_duplicates(project)

    same_table_items = []
    cross_table_map = {}
    for table in NODE_TABLES:
        for ident, items in sorted(id_occurrences[table].items()):
            if len(items) > 1:
                same_table_items.append({
                    "table": table, "id": ident,
                    "count": len(items),
                    "occurrences": sorted(
                        [{"file": item["file"], "line": item["line"],
                          "chapter": item["chapter"]} for item in items],
                        key=lambda entry: (entry["file"], entry["line"] or 0)),
                    "suggestion": "同表 ID 重复：合并 fail-closed；请重命名或"
                                  "拆分到不同表/保留唯一声明",
                })
            cross_table_map.setdefault(ident, []).append((table, items))
    cross_table_items = []
    for ident, entries in sorted(cross_table_map.items()):
        tables = sorted({table for table, _items in entries})
        if len(tables) > 1:
            occurrences = []
            for table, items in sorted(entries, key=lambda pair: pair[0]):
                for item in items:
                    occurrences.append({
                        "table": table, "file": item["file"],
                        "line": item["line"], "chapter": item["chapter"],
                    })
            cross_table_items.append({
                "id": ident, "tables": tables,
                "count": len(occurrences),
                "occurrences": sorted(
                    occurrences,
                    key=lambda item: (item["table"], item["file"],
                                      item["line"] or 0)),
                "suggestion": "跨表同名 ID：若 order/引用按 kind 前缀区分可共存；"
                              "建议在作者模板中加表前缀避免阅读歧义",
            })
    same_table_items.sort(key=lambda item: (item["table"], item["id"]))

    text_groups = {}
    for occurrence in text_occurrences:
        text_groups.setdefault(occurrence["text"], []).append(occurrence)
    reuse_items = []
    conflict_items = []
    for text_value, items in sorted(
            text_groups.items(),
            key=lambda pair: (_sha256_text(pair[0]), pair[0])):
        if len(items) < 2:
            continue
        pairs = {(item["node"], item["field"]) for item in items}
        nodes = {item["node"] for item in items}
        sources = sorted(
            [{
                "node": item["node"], "field": item["field"],
                "file": item["file"], "line": item["line"],
                "origin": item["origin"],
                **({"lang": item["lang"]}
                   if item.get("lang") is not None else {}),
                **({"raw_ref": item["raw_ref"]}
                   if item.get("raw_ref") is not None else {}),
            } for item in items],
            key=lambda item: (
                item["node"], item["field"], item["file"],
                item["line"] or 0, item["origin"]))
        detail = {
            "text": text_value,
            "text_sha256": _sha256_text(text_value),
            "occurrences": len(items),
            "sources": sources,
        }
        if len(pairs) == 1:
            detail.update({
                "category": "intentional_reuse",
                "reason": "same_node_same_field",
                "suggestion": "同源同字段重复（如章节定义与文本表镜像、多语同文）："
                              "可保留；建议明确单一真相源并标记复用",
            })
            reuse_items.append(detail)
        else:
            if len(nodes) > 1:
                reason = "different_nodes"
                suggestion = ("不同节点同文本：若并非有意复用，请改写或抽取共享"
                              "文本键；同时核对节点 ID 是否复制错误")
            else:
                reason = "same_node_different_fields"
                suggestion = ("同节点不同字段同文本：请确认是否为无意粘贴；"
                              "建议区分字段语义或标记复用")
            detail.update({
                "category": "conflict", "reason": reason,
                "suggestion": suggestion,
            })
            conflict_items.append(detail)

    return {
        "schema": DUPLICATES_SCHEMA,
        "patch_id": project["manifest"]["patch_id"],
        "id_duplicates": {
            "same_table": {"count": len(same_table_items),
                           "items": same_table_items},
            "cross_table": {"count": len(cross_table_items),
                            "items": cross_table_items},
            "total": len(same_table_items) + len(cross_table_items),
        },
        "same_text": {
            "intentional_reuse": {"count": len(reuse_items),
                                  "items": reuse_items},
            "conflict": {"count": len(conflict_items),
                         "items": conflict_items},
            "total_groups": len(reuse_items) + len(conflict_items),
        },
        "summary": {
            "duplicate_ids_same_table": len(same_table_items),
            "duplicate_ids_cross_table": len(cross_table_items),
            "duplicate_text_intentional_reuse": len(reuse_items),
            "duplicate_text_conflict": len(conflict_items),
            "suggestions": [
                "同表重复 ID 必须在合并前修复（fail-closed）",
                "相同台词按 intentional_reuse/conflict 分类审阅后再发布",
            ],
        },
    }


# ---------------------------------------------------------------------------
# ops: extract_template
# ---------------------------------------------------------------------------

def _source_for_node(project, merged, table, ident, field=None):
    source = merged["node_sources"].get((table, ident))
    if source is None:
        return {"file": None, "line": None, "field": field or f"{table}.{ident}"}
    line = source["line"]
    if field:
        ch = source.get("chapter_obj")
        if ch is not None and field.startswith(f"{table}."):
            parts = field.split(".")
            candidate = _line_of(ch, *parts)
            if candidate is not None:
                line = candidate
    return {"file": source["file"], "line": line,
            "field": field or source["field"]}


def _op_extract_template(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    raw = merged["raw"]
    manifest = project["manifest"]

    parameters = []
    placeholder_map = {
        "patch_id": "param_patch_id",
        "flag_id": "param_flag_id",
        "room_alias": {},
        "room_name": {},
        "npc_id": {},
        "door_id": {},
        "state_id": {},
        "text": {},
    }
    manifest_idx = project.get("manifest_line_index") or {}

    def add_param(name, kind, placeholder, original, targets, source,
                  field_path=None, required=True):
        item = {
            "name": name, "kind": kind, "placeholder": placeholder,
            "original": original, "targets": list(targets),
            "required": bool(required),
            "source": source,
        }
        if field_path is not None:
            item["field_path"] = field_path
        parameters.append(item)

    add_param(
        "patch_id", "patch_id", placeholder_map["patch_id"],
        raw["patch_id"], ["project.patch_id"],
        {"file": project["manifest_source"],
         "line": manifest_idx.get(("patch_id",)), "field": "patch_id"})
    if manifest.get("flag_id") is not None:
        add_param(
            "flag_id", "flag_id", placeholder_map["flag_id"],
            manifest["flag_id"], ["project.flag_id"],
            {"file": project["manifest_source"],
             "line": manifest_idx.get(("flag_id",)), "field": "flag_id"})

    room_rows = []
    for index, alias in enumerate(sorted(raw["rooms"]), 1):
        alias_ph = f"param_room_alias_{index}"
        name_ph = f"param_room_name_{index}"
        placeholder_map["room_alias"][alias] = alias_ph
        placeholder_map["room_name"][alias] = name_ph
        room_rows.append((alias, alias_ph, name_ph))
        source = _source_for_node(project, merged, "rooms", alias)
        add_param(f"rooms.{alias}.alias", "room_alias", alias_ph, alias,
                  [f"rooms.{alias}"], source)
        add_param(f"rooms.{alias}.name", "room_name", name_ph,
                  raw["rooms"][alias], [f"rooms.{alias}"], source)

    npc_placeholder_meta = {}
    for index, nid in enumerate(sorted(raw["npcs"]), 1):
        ph = f"param_npc_id_{index}"
        placeholder_map["npc_id"][nid] = ph
        npc_placeholder_meta[nid] = ph
        source = _source_for_node(project, merged, "npcs", nid)
        add_param(f"npcs.{nid}.id", "npc_id", ph, nid,
                  [f"npcs.{nid}"], source)
        spec = raw["npcs"][nid]
        for field_name in TEXT_FIELDS:
            if field_name not in spec:
                continue
            text_ph = f"param_text_npc_{index}_{field_name}"
            placeholder_map["text"][(nid, field_name)] = text_ph
            field_path = f"npcs.{nid}.{field_name}"
            add_param(
                f"npcs.{nid}.text.{field_name}", "text", text_ph,
                spec[field_name], [f"npcs.{nid}"],
                _source_for_node(project, merged, "npcs", nid,
                                 field=field_path),
                field_path=field_path)

    door_meta = {}
    for index, did in enumerate(sorted(raw.get("doors") or {}), 1):
        ph = f"param_door_id_{index}"
        placeholder_map["door_id"][did] = ph
        door_meta[did] = ph
        source = _source_for_node(project, merged, "doors", did)
        add_param(f"doors.{did}.id", "door_id", ph, did,
                  [f"doors.{did}"], source)

    state_meta = {}
    states = raw.get("states") or {}
    for index, sid in enumerate(sorted(
            key for key in states
            if key not in storyline.V2_STATE_RESERVED_IDS), 1):
        ph = f"param_state_id_{index}"
        placeholder_map["state_id"][sid] = ph
        state_meta[sid] = ph
        source = _source_for_node(project, merged, "states", sid)
        add_param(f"states.{sid}.id", "state_id", ph, sid,
                  [f"states.{sid}"], source)

    # 构造最小模板骨架（占位符均为合法 yaml_min 标识符/字符串，便于审阅与替换）
    room_alias_map = placeholder_map["room_alias"]
    room_name_map = placeholder_map["room_name"]
    template_chapter = {
        "rooms": {room_alias_map[alias]: room_name_map[alias]
                  for alias in sorted(raw["rooms"])},
        "npcs": {},
        "order": [],
    }
    for nid in sorted(raw["npcs"]):
        spec = raw["npcs"][nid]
        out_spec = {}
        for key in ("room", "object", "x", "y", "range", "prompt",
                    "yes_text", "no_text", "once"):
            if key not in spec:
                continue
            value = spec[key]
            if key == "room":
                out_spec[key] = room_alias_map[value]
            elif key in TEXT_FIELDS:
                out_spec[key] = placeholder_map["text"][(nid, key)]
            else:
                out_spec[key] = copy.deepcopy(value)
        template_chapter["npcs"][placeholder_map["npc_id"][nid]] = out_spec
    doors = raw.get("doors") or {}
    if doors:
        template_chapter["doors"] = {}
        for did in sorted(doors):
            spec = doors[did]
            out_spec = {
                "from": room_alias_map[spec["from"]],
                "to": room_alias_map[spec["to"]],
                "x": spec["x"], "y": spec["y"],
                "spawn_x": spec["spawn_x"],
                "spawn_y": spec["spawn_y"],
            }
            template_chapter["doors"][placeholder_map["door_id"][did]] = \
                out_spec
    for ref in raw["order"]:
        kind, _, ident = ref.partition(":")
        mapped = (placeholder_map["npc_id"] if kind == "npc"
                  else placeholder_map["door_id"]).get(ident)
        if mapped is not None:
            template_chapter["order"].append(f"{kind}:{mapped}")
    if states:
        initial = states.get("initial")
        template_states = {
            "persistence": states.get("persistence", "session"),
            "initial": placeholder_map["state_id"].get(initial, initial),
        }
        for sid in sorted(key for key in states
                          if key not in storyline.V2_STATE_RESERVED_IDS):
            out_spec = {}
            spec = states.get(sid)
            if isinstance(spec, dict):
                if "enter" in spec:
                    enter_out = {}
                    enter = spec["enter"]
                    if isinstance(enter, dict):
                        if "npc" in enter:
                            enter_out["npc"] = placeholder_map["npc_id"].get(
                                enter["npc"], enter["npc"])
                        if "answer" in enter:
                            enter_out["answer"] = enter["answer"]
                    out_spec["enter"] = enter_out
                if "require" in spec:
                    out_spec["require"] = placeholder_map["state_id"].get(
                        spec["require"], spec["require"])
                if "code" in spec:
                    out_spec["code"] = spec["code"]
            template_states[placeholder_map["state_id"][sid]] = \
                out_spec if out_spec else None
        template_chapter["states"] = template_states

    template_manifest = {
        "schema": PROJECT_SCHEMA,
        "patch_id": placeholder_map["patch_id"],
        "cjk": bool(manifest["cjk"]),
        "chapters": ["template"],
    }
    if manifest.get("flag_id") is not None:
        template_manifest["flag_id"] = placeholder_map["flag_id"]
    template_project_files = {
        "project.json": _dump_json_doc(template_manifest, sort_keys=False),
        "chapters/template.yaml": _dump_yaml_doc(template_chapter),
    }

    resource_refs_list, _sources = _collect_resource_refs(project, raw)
    grouped = {}
    for item in resource_refs_list:
        key = (item["kind"], item["id"])
        grouped.setdefault(key, []).append({
            "ref": item["ref"], "file": item["file"],
            "line": item["line"], "field": item["field"],
        })
    resource_refs_out = []
    for (kind, ident) in sorted(grouped):
        resource_refs_out.append({
            "kind": kind, "id": ident,
            "references": sorted(
                grouped[(kind, ident)],
                key=lambda entry: (entry["ref"], entry["file"] or "")),
        })

    return {
        "schema": TEMPLATE_SCHEMA,
        "template_project_schema": PROJECT_SCHEMA,
        "template_project_files": template_project_files,
        "parameters": parameters,
        "parameter_count": len(parameters),
        "resource_refs": resource_refs_out,
        "source_project": {
            "patch_id": raw["patch_id"],
            "defn_sha256": merged["defn_sha256"],
            "snapshot_sha256": _project_snapshot_sha(project),
        },
        "notes": [
            "参数占位符均为可审阅的 param_* 标识符/字符串；替换全部占位符后"
            "可重新作为工程载入（flag_id 占位需替换为整数）。",
            "最小模板仅保留 project.json + 单章骨架；texts/actions/assets "
            "不包含在模板内，资源引用列于 resource_refs。",
        ],
    }


# ---------------------------------------------------------------------------
# 版本/批次基础：视图、引用收集、diff 与 change_package
# ---------------------------------------------------------------------------

def _reference_map(raw):
    refs = {}
    for alias, name in sorted((raw.get("rooms") or {}).items()):
        refs[f"rooms.{alias}"] = f"room:{name}"
    for nid, spec in sorted((raw.get("npcs") or {}).items()):
        refs[f"npcs.{nid}.room"] = f"room:{spec.get('room')}"
        refs[f"npcs.{nid}.object"] = f"object:{spec.get('object')}"
    for did, spec in sorted((raw.get("doors") or {}).items()):
        refs[f"doors.{did}.from"] = f"room:{spec.get('from')}"
        refs[f"doors.{did}.to"] = f"room:{spec.get('to')}"
    for ref in raw.get("order") or []:
        refs[f"order:{ref}"] = "order"
    states = raw.get("states")
    if states:
        if states.get("initial") is not None:
            refs["states.initial"] = f"state:{states.get('initial')}"
        for sid in sorted(key for key in states
                          if key not in storyline.V2_STATE_RESERVED_IDS):
            spec = states.get(sid)
            if isinstance(spec, dict):
                enter = spec.get("enter")
                if isinstance(enter, dict) and "npc" in enter:
                    refs[f"states.{sid}.enter.npc"] = \
                        f"npc:{enter['npc']}"
                if "require" in spec:
                    refs[f"states.{sid}.require"] = \
                        f"state:{spec['require']}"
    return refs


def _text_map_for_view(project, raw):
    out = {}
    for nid, spec in sorted((raw.get("npcs") or {}).items()):
        for field_name in TEXT_FIELDS:
            if isinstance(spec.get(field_name), str):
                out[f"npcs.{nid}.{field_name}"] = spec[field_name]
    if project is not None:
        for record in project["texts"]:
            for key, value in sorted(record["entry_map"].items()):
                out[f"texts.{record['lang']}.{key}"] = value
    return out


def _view_from_project(project, merged, meta=None):
    raw = merged["raw"]
    chapters = {}
    for ch in project["chapters"]:
        normalized = _normalize_chapter_doc(ch["doc"])
        chapters[ch["id"]] = {
            "id": ch["id"], "path": ch["path"], "doc": normalized,
            "sha256": _sha256_obj(normalized),
        }
    return {
        "kind": "project",
        "meta": dict(meta or {}),
        "patch_id": raw["patch_id"],
        "raw": raw,
        "normalized_doc": _normalize_definition_raw(raw),
        "defn_text": merged["text"],
        "defn_sha256": merged["defn_sha256"],
        "doc_sha256": _definition_doc_sha(raw),
        "snapshot_sha256": _project_snapshot_sha(project),
        "snapshot": _project_snapshot(project),
        "chapters": chapters,
        "chapter_order": [ch["id"] for ch in project["chapters"]],
        "texts": _text_map_for_view(project, raw),
        "refs": _reference_map(raw),
        "project": project,
        "merged": merged,
    }


def _view_from_defn(raw, meta=None):
    normalized = _normalize_definition_raw(raw)
    text = _canonical_defn_text(raw)
    snapshot = {"kind": "defn", "defn": normalized}
    return {
        "kind": "defn",
        "meta": dict(meta or {}),
        "patch_id": raw["patch_id"],
        "raw": raw,
        "normalized_doc": normalized,
        "defn_text": text,
        "defn_sha256": _sha256_text(text),
        "doc_sha256": _sha256_obj(normalized),
        "snapshot_sha256": _sha256_obj(snapshot),
        "snapshot": snapshot,
        "chapters": {},
        "chapter_order": [],
        "texts": _text_map_for_view(None, raw),
        "refs": _reference_map(raw),
        "project": None,
        "merged": None,
    }


def _looks_like_files(spec):
    if not isinstance(spec, dict) or not spec:
        return False
    if "project.json" in spec or any(
            key.startswith("chapters/") for key in spec):
        return all(isinstance(value, str) for value in spec.values())
    return False


def _source_from_spec(spec, label):
    if not isinstance(spec, dict):
        _fail(f"字段 {label} 必须是工程/定义来源对象")
    meta = {}
    for key in ("version", "label", "name", "id", "tag"):
        if isinstance(spec.get(key), str):
            meta[key] = spec[key]
    files = _pick_alias(spec, ("files", "project_files"),
                        f"{label}.files")
    defn_text = _pick_alias(
        spec, ("single_defn_text", "defn_text", "definition"),
        f"{label}.definition")
    if files is not None and defn_text is not None:
        _fail(f"字段 {label} 同时给出 files 与单定义文本，歧义拒绝",
              field=label)
    if files is not None:
        manifest = spec.get("manifest")
        project = _load_project_raw(files, manifest, label=label)
        merged = _merge_project(project)
        return _view_from_project(project, merged, meta)
    if defn_text is not None:
        raw = _raw_defn_from_text(defn_text, f"{label}.defn_text")
        return _view_from_defn(raw, meta)
    if _looks_like_files(spec):
        project = _load_project_raw(spec, None, label=label)
        merged = _merge_project(project)
        return _view_from_project(project, merged, meta)
    _fail(f"字段 {label} 不包含 files/manifest 或 single_defn_text")


def _resolve_diff_sources(req):
    nested_a = req.get("a")
    nested_b = req.get("b")
    if nested_a is not None or nested_b is not None:
        if nested_a is None or nested_b is None:
            _fail("diff 需要同时提供 a 与 b 两份来源", field="a/b")
        return _source_from_spec(nested_a, "a"), _source_from_spec(nested_b, "b")

    files_a = _pick_alias(req, ("files_a", "a_files"), "diff 的 a 工程")
    manifest_a = _opt(req, "manifest_a")
    defn_a = _pick_alias(
        req, ("defn_text_a", "single_defn_text_a", "a_defn_text"),
        "diff 的 a 定义")
    files_b = _pick_alias(req, ("files_b", "b_files"), "diff 的 b 工程")
    manifest_b = _opt(req, "manifest_b")
    defn_b = _pick_alias(
        req, ("defn_text_b", "single_defn_text_b", "b_defn_text"),
        "diff 的 b 定义")
    top_files = _opt(req, "files")
    top_manifest = _opt(req, "manifest")
    top_defn = _pick_alias(
        req, ("single_defn_text", "defn_text", "new_defn_text"),
        "diff 的顶层定义")

    a_view = None
    b_view = None
    if files_a is not None:
        if defn_a is not None:
            _fail("diff 的 a 来源同时给出 files_a 与 defn_text_a，歧义拒绝")
        project = _load_project_raw(files_a, manifest_a, label="a")
        a_view = _view_from_project(project, _merge_project(project),
                                    {"source": "files_a"})
    elif defn_a is not None:
        a_view = _view_from_defn(_raw_defn_from_text(defn_a, "defn_text_a"),
                                 {"source": "defn_text_a"})

    if files_b is not None:
        if defn_b is not None:
            _fail("diff 的 b 来源同时给出 files_b 与 defn_text_b，歧义拒绝")
        project = _load_project_raw(files_b, manifest_b, label="b")
        b_view = _view_from_project(project, _merge_project(project),
                                    {"source": "files_b"})
    elif defn_b is not None:
        b_view = _view_from_defn(_raw_defn_from_text(defn_b, "defn_text_b"),
                                 {"source": "defn_text_b"})

    # 顶层 files + single_defn_text：A=工程，B=单文件定义
    if a_view is None and b_view is None and top_files is not None \
            and top_defn is not None:
        project = _load_project_raw(top_files, top_manifest, label="a")
        a_view = _view_from_project(project, _merge_project(project),
                                    {"source": "files"})
        b_view = _view_from_defn(
            _raw_defn_from_text(top_defn, "single_defn_text"),
            {"source": "single_defn_text"})
    elif a_view is None and top_files is not None \
            and b_view is not None:
        project = _load_project_raw(top_files, top_manifest, label="a")
        a_view = _view_from_project(project, _merge_project(project),
                                    {"source": "files"})
    elif b_view is None and top_files is not None and a_view is not None:
        # 显式 files_a/defn_a 时，顶层 files 作为 B 工程来源（便于 compare）
        project = _load_project_raw(top_files, top_manifest, label="b")
        b_view = _view_from_project(project, _merge_project(project),
                                    {"source": "files"})
    elif a_view is None and top_defn is not None:
        a_view = _view_from_defn(
            _raw_defn_from_text(top_defn, "defn_text"),
            {"source": "defn_text"})
    elif b_view is None and top_defn is not None:
        b_view = _view_from_defn(
            _raw_defn_from_text(top_defn, "single_defn_text"),
            {"source": "single_defn_text"})

    if a_view is None or b_view is None:
        _fail(
            "diff 来源不完整：请提供 a/b，或 files_a+files_b，或 "
            "files+single_defn_text", field="a/b")
    if a_view["kind"] == b_view["kind"] == "defn" \
            and a_view["defn_sha256"] == b_view["defn_sha256"] \
            and a_view["meta"] == b_view["meta"]:
        # 同一文本比较允许（用于确定性与空 diff 校验），不拒绝
        pass
    return a_view, b_view


def _node_value_maps(view):
    raw = view["raw"]
    rooms = {alias: name for alias, name in (raw.get("rooms") or {}).items()}
    npcs = {nid: _normalize_spec(spec, "npcs")
            for nid, spec in (raw.get("npcs") or {}).items()}
    doors = {did: copy.deepcopy(spec)
             for did, spec in (raw.get("doors") or {}).items()}
    states = {}
    for sid in sorted(key for key in (raw.get("states") or {})
                      if key not in storyline.V2_STATE_RESERVED_IDS):
        states[sid] = copy.deepcopy((raw["states"]).get(sid))
    return {"rooms": rooms, "npcs": npcs, "doors": doors, "states": states}


def _diff_nodes(a_raw, b_raw):
    a_nodes = _node_value_maps({"raw": a_raw})
    b_nodes = _node_value_maps({"raw": b_raw})
    result = {}
    renames = []
    for table in NODE_TABLES:
        a_map = a_nodes[table]
        b_map = b_nodes[table]
        a_ids = set(a_map)
        b_ids = set(b_map)
        added = sorted(b_ids - a_ids)
        removed = sorted(a_ids - b_ids)
        common = sorted(a_ids & b_ids)
        unmatched_added = list(added)
        unmatched_removed = []
        for rid in sorted(removed):
            match = None
            for aid in unmatched_added:
                if _canonical_json(a_map[rid]) == _canonical_json(b_map[aid]):
                    match = aid
                    break
            if match is not None:
                unmatched_added.remove(match)
                renames.append({
                    "table": table, "from": rid, "to": match,
                    "evidence": "equal_normalized_value",
                })
            else:
                unmatched_removed.append(rid)
        modified = []
        modified_details = []
        for ident in common:
            if _canonical_json(a_map[ident]) == _canonical_json(b_map[ident]):
                continue
            modified.append(ident)
            before = a_map[ident]
            after = b_map[ident]
            if isinstance(before, dict) and isinstance(after, dict):
                fields = sorted(
                    key for key in set(before) | set(after)
                    if (key in before) != (key in after)
                    or _canonical_json(before[key]) !=
                    _canonical_json(after[key]))
            else:
                fields = ["value"]
            modified_details.append({
                "table": table, "id": ident, "fields": fields,
                "before_sha256": _sha256_obj(before),
                "after_sha256": _sha256_obj(after),
            })
        result[table] = {
            "added": unmatched_added,
            "removed": unmatched_removed,
            "renamed": sorted(
                [item for item in renames if item["table"] == table],
                key=lambda item: (item["from"], item["to"])),
            "modified": modified,
            "modified_details": modified_details,
        }
    return result, renames


def _chapter_node_tokens(chapter_view):
    doc = chapter_view["doc"]
    tokens = set()
    for alias in (doc.get("rooms") or {}):
        tokens.add(f"room:{alias}")
    for table in ("npcs", "doors"):
        for ident in (doc.get(table) or {}):
            tokens.add(f"{table}:{ident}")
    for key in (doc.get("states") or {}):
        if key not in storyline.V2_STATE_RESERVED_IDS \
                and key != "persistence" and key != "initial":
            tokens.add(f"states:{key}")
    return tokens


def _diff_chapters(a_view, b_view):
    if a_view["kind"] != "project" or b_view["kind"] != "project":
        return {
            "available": False,
            "added": [], "removed": [], "renamed": [], "modified": [],
            "reordered": False,
            "note": "单文件定义没有章节结构；章节差异不适用",
        }
    a_ch = a_view["chapters"]
    b_ch = b_view["chapters"]
    added = sorted(set(b_ch) - set(a_ch))
    removed = sorted(set(a_ch) - set(b_ch))
    unmatched_added = list(added)
    unmatched_removed = list(removed)
    renamed = []
    # 1) 内容哈希完全一致 → 重命名（保留章节身份）
    for rid in sorted(list(unmatched_removed)):
        for aid in list(unmatched_added):
            if a_ch[rid]["sha256"] == b_ch[aid]["sha256"]:
                renamed.append({
                    "from": rid, "to": aid,
                    "evidence": "equal_content",
                    "content_sha256": b_ch[aid]["sha256"],
                })
                unmatched_removed.remove(rid)
                unmatched_added.remove(aid)
                break
    # 2) 节点集合相似度 >= 0.5 → 疑似重命名（内容有编辑）
    candidates = []
    for rid in unmatched_removed:
        a_tokens = _chapter_node_tokens(a_ch[rid])
        for aid in unmatched_added:
            b_tokens = _chapter_node_tokens(b_ch[aid])
            union = a_tokens | b_tokens
            score = (len(a_tokens & b_tokens) / len(union)) if union else 0.0
            if score >= 0.5:
                candidates.append((score, rid, aid))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    used_removed = set()
    used_added = set()
    for score, rid, aid in candidates:
        if rid in used_removed or aid in used_added:
            continue
        used_removed.add(rid)
        used_added.add(aid)
        renamed.append({
            "from": rid, "to": aid, "evidence": "node_overlap",
            "similarity": round(score, 4),
        })
    unmatched_removed = [rid for rid in unmatched_removed
                         if rid not in used_removed]
    unmatched_added = [aid for aid in unmatched_added
                       if aid not in used_added]
    common = sorted(set(a_ch) & set(b_ch))
    modified = [ident for ident in common
                if a_ch[ident]["sha256"] != b_ch[ident]["sha256"]]
    a_order = [ident for ident in a_view["chapter_order"] if ident in b_ch]
    b_order = [ident for ident in b_view["chapter_order"] if ident in a_ch]
    reordered = a_order != b_order
    return {
        "available": True,
        "added": unmatched_added,
        "removed": unmatched_removed,
        "renamed": sorted(renamed, key=lambda item: (item["from"], item["to"])),
        "modified": modified,
        "reordered": reordered,
        "order_before": a_view["chapter_order"],
        "order_after": b_view["chapter_order"],
    }


def _diff_texts(a_map, b_map):
    added_keys = sorted(set(b_map) - set(a_map))
    removed_keys = sorted(set(a_map) - set(b_map))
    changed_keys = sorted(
        key for key in set(a_map) & set(b_map)
        if a_map[key] != b_map[key])
    return {
        "summary": {
            "added": len(added_keys),
            "removed": len(removed_keys),
            "changed": len(changed_keys),
            "total_before": len(a_map),
            "total_after": len(b_map),
        },
        "added": [{"key": key, "value": b_map[key]}
                  for key in added_keys],
        "removed": [{"key": key, "value": a_map[key]}
                    for key in removed_keys],
        "changed": [{"key": key, "before": a_map[key],
                     "after": b_map[key]} for key in changed_keys],
    }


def _rename_maps(rename_list):
    maps = {"rooms": {}, "npcs": {}, "doors": {}, "states": {}}
    singular = {"rooms": "room", "npcs": "npc", "doors": "door",
                "states": "state"}
    for item in rename_list:
        maps[item["table"]][item["from"]] = item["to"]
    return maps, singular


def _map_ref(path, target, id_maps, singular):
    table_to_target = {"rooms": "room", "npcs": "npc", "doors": "door",
                       "states": "state"}
    new_path = path
    new_target = target
    if path.startswith("order:"):
        ref = path[len("order:"):]
        if ":" in ref:
            kind, _, ident = ref.partition(":")
            table = {"npc": "npcs", "door": "doors"}.get(kind)
            if table and ident in id_maps.get(table, {}):
                new_path = f"order:{kind}:{id_maps[table][ident]}"
    else:
        parts = path.split(".")
        if parts[0] in id_maps and len(parts) >= 2 \
                and parts[1] in id_maps[parts[0]]:
            parts[1] = id_maps[parts[0]][parts[1]]
            new_path = ".".join(parts)
    if ":" in target:
        prefix, _, ident = target.partition(":")
        for table, tprefix in table_to_target.items():
            if prefix == tprefix and ident in id_maps.get(table, {}):
                new_target = f"{prefix}:{id_maps[table][ident]}"
                break
    return new_path, new_target


def _diff_references(a_refs, b_refs, node_renames):
    id_maps, singular = _rename_maps(node_renames)
    transformed = {}
    for path, target in sorted(a_refs.items()):
        mapped_path, mapped_target = _map_ref(path, target, id_maps, singular)
        transformed[path] = (path, target, mapped_path, mapped_target)
    added = []
    removed = []
    changed = []
    renamed = []
    matched_b = set()
    for original_path, (path, target, mapped_path,
                        mapped_target) in transformed.items():
        if mapped_path in b_refs:
            matched_b.add(mapped_path)
            if b_refs[mapped_path] == mapped_target:
                if mapped_path != path or mapped_target != target:
                    renamed.append({
                        "path_before": path, "path_after": mapped_path,
                        "target_before": target,
                        "target_after": mapped_target,
                    })
            else:
                changed.append({
                    "path": mapped_path, "before": mapped_target,
                    "after": b_refs[mapped_path],
                    **({"original_path": path} if path != mapped_path
                       else {}),
                })
        else:
            removed.append({
                "path": mapped_path, "target": mapped_target,
                **({"original_path": path} if path != mapped_path else {}),
            })
    for path in sorted(b_refs):
        if path not in matched_b:
            added.append({"path": path, "target": b_refs[path]})
    return {
        "added": sorted(added, key=lambda item: item["path"]),
        "removed": sorted(removed, key=lambda item: item["path"]),
        "changed": sorted(changed, key=lambda item: item["path"]),
        "renamed": sorted(renamed, key=lambda item: (
            item["path_after"], item["path_before"])),
    }


def _metadata_changes(a_raw, b_raw):
    changes = []
    for field in ("patch_id", "flag_id", "cjk"):
        a_val = a_raw.get(field)
        b_val = b_raw.get(field)
        if field == "cjk":
            a_val = bool(a_val or False)
            b_val = bool(b_val or False)
        if a_val != b_val or type(a_val) is not type(b_val):
            changes.append({"field": field, "before": a_val, "after": b_val})
    a_states = a_raw.get("states") or {}
    b_states = b_raw.get("states") or {}
    for field in ("persistence", "initial"):
        a_val = a_states.get(field)
        b_val = b_states.get(field)
        if field == "persistence":
            a_val = a_val or "session" if a_states else a_val
            b_val = b_val or "session" if b_states else b_val
        if a_val != b_val:
            changes.append({
                "field": f"states.{field}", "before": a_val,
                "after": b_val,
            })
    return changes


def _diff_views(a_view, b_view):
    nodes, node_renames = _diff_nodes(a_view["raw"], b_view["raw"])
    chapters = _diff_chapters(a_view, b_view)
    texts = _diff_texts(a_view["texts"], b_view["texts"])
    references = _diff_references(
        a_view["refs"], b_view["refs"], node_renames)
    metadata = _metadata_changes(a_view["raw"], b_view["raw"])
    a_order = list(a_view["raw"].get("order") or [])
    b_order = list(b_view["raw"].get("order") or [])
    order = {
        "before": a_order,
        "after": b_order,
        "added": [ref for ref in b_order if ref not in a_order],
        "removed": [ref for ref in a_order if ref not in b_order],
        "reordered": set(a_order) == set(b_order) and a_order != b_order,
        "changed": a_order != b_order,
    }
    summary = {
        "chapters_added": len(chapters["added"]),
        "chapters_removed": len(chapters["removed"]),
        "chapters_renamed": len(chapters["renamed"]),
        "chapters_modified": len(chapters.get("modified", [])),
        "nodes_added": sum(len(nodes[t]["added"]) for t in NODE_TABLES),
        "nodes_removed": sum(len(nodes[t]["removed"]) for t in NODE_TABLES),
        "nodes_renamed": sum(len(nodes[t]["renamed"]) for t in NODE_TABLES),
        "nodes_modified": sum(len(nodes[t]["modified"])
                              for t in NODE_TABLES),
        "texts_added": texts["summary"]["added"],
        "texts_removed": texts["summary"]["removed"],
        "texts_changed": texts["summary"]["changed"],
        "references_added": len(references["added"]),
        "references_removed": len(references["removed"]),
        "references_changed": len(references["changed"]),
        "references_renamed": len(references["renamed"]),
        "order_changed": order["changed"],
        "metadata_changes": len(metadata),
    }
    result = {
        "mode": f"{a_view['kind']}->{b_view['kind']}",
        "base": {
            "kind": a_view["kind"], "patch_id": a_view["patch_id"],
            "snapshot_sha256": a_view["snapshot_sha256"],
            "defn_sha256": a_view["defn_sha256"],
            "doc_sha256": a_view["doc_sha256"],
            "chapters": a_view["chapter_order"],
            "meta": a_view["meta"],
        },
        "target": {
            "kind": b_view["kind"], "patch_id": b_view["patch_id"],
            "snapshot_sha256": b_view["snapshot_sha256"],
            "defn_sha256": b_view["defn_sha256"],
            "doc_sha256": b_view["doc_sha256"],
            "chapters": b_view["chapter_order"],
            "meta": b_view["meta"],
        },
        "metadata_changes": metadata,
        "chapters": chapters,
        "nodes": nodes,
        "order": order,
        "texts": texts,
        "references": references,
        "summary": summary,
    }
    result["change_package"] = _build_change_package(
        a_view, b_view, result)
    return result


def _build_change_package(a_view, b_view, diff_result):
    operations = []
    for item in diff_result["metadata_changes"]:
        operations.append({
            "op": "metadata.change", "field": item["field"],
            "before": item["before"], "after": item["after"],
        })
    chapters = diff_result["chapters"]
    if chapters.get("available"):
        for item in chapters["renamed"]:
            operations.append({
                "op": "chapter.rename", "from": item["from"],
                "to": item["to"], "evidence": item.get("evidence"),
            })
        for ident in chapters["added"]:
            operations.append({
                "op": "chapter.add", "chapter": ident,
                "sha256": b_view["chapters"][ident]["sha256"],
            })
        for ident in chapters["removed"]:
            operations.append({
                "op": "chapter.remove", "chapter": ident,
                "sha256": a_view["chapters"][ident]["sha256"],
            })
        for ident in chapters["modified"]:
            operations.append({
                "op": "chapter.modify", "chapter": ident,
                "before_sha256": a_view["chapters"][ident]["sha256"],
                "after_sha256": b_view["chapters"][ident]["sha256"],
            })
        if chapters.get("reordered"):
            operations.append({
                "op": "chapter.reorder",
                "before": chapters["order_before"],
                "after": chapters["order_after"],
            })
    a_values_all = _node_value_maps(a_view)
    b_values_all = _node_value_maps(b_view)
    for table in NODE_TABLES:
        table_diff = diff_result["nodes"][table]
        a_values = a_values_all[table]
        b_values = b_values_all[table]
        for item in table_diff["renamed"]:
            operations.append({
                "op": "node.rename", "table": table,
                "from": item["from"], "to": item["to"],
                "value_sha256": _sha256_obj(b_values[item["to"]]),
            })
        for ident in table_diff["added"]:
            operations.append({
                "op": "node.add", "table": table, "id": ident,
                "value_sha256": _sha256_obj(b_values[ident]),
            })
        for ident in table_diff["removed"]:
            operations.append({
                "op": "node.remove", "table": table, "id": ident,
                "value_sha256": _sha256_obj(a_values[ident]),
            })
        for detail in table_diff["modified_details"]:
            operations.append({
                "op": "node.modify", "table": table,
                "id": detail["id"], "fields": detail["fields"],
                "before_sha256": detail["before_sha256"],
                "after_sha256": detail["after_sha256"],
            })
    order = diff_result["order"]
    for ref in order["added"]:
        operations.append({"op": "order.add", "ref": ref})
    for ref in order["removed"]:
        operations.append({"op": "order.remove", "ref": ref})
    if order["reordered"]:
        operations.append({
            "op": "order.reorder", "before": order["before"],
            "after": order["after"],
        })
    texts = diff_result["texts"]
    for item in texts["added"]:
        operations.append({
            "op": "text.add", "key": item["key"],
            "sha256": _sha256_text(item["value"]),
        })
    for item in texts["removed"]:
        operations.append({
            "op": "text.remove", "key": item["key"],
            "sha256": _sha256_text(item["value"]),
        })
    for item in texts["changed"]:
        operations.append({
            "op": "text.change", "key": item["key"],
            "before_sha256": _sha256_text(item["before"]),
            "after_sha256": _sha256_text(item["after"]),
        })
    references = diff_result["references"]
    for item in references["renamed"]:
        operations.append({
            "op": "reference.rename",
            "path_before": item["path_before"],
            "path_after": item["path_after"],
            "target_before": item["target_before"],
            "target_after": item["target_after"],
        })
    for item in references["added"]:
        operations.append({
            "op": "reference.add", "path": item["path"],
            "target": item["target"],
        })
    for item in references["removed"]:
        operations.append({
            "op": "reference.remove", "path": item["path"],
            "target": item["target"],
        })
    for item in references["changed"]:
        operations.append({
            "op": "reference.change", "path": item["path"],
            "before": item["before"], "after": item["after"],
        })
    package = {
        "schema": CHANGE_PACKAGE_SCHEMA,
        "hash_algorithm": "sha256",
        "hash_rule": "sha256(canonical_json(package excluding "
                     "package_sha256); sorted keys, UTF-8, compact)",
        "project_id": (a_view["patch_id"]
                       if a_view["patch_id"] == b_view["patch_id"] else None),
        "base_patch_id": a_view["patch_id"],
        "target_patch_id": b_view["patch_id"],
        "base_kind": a_view["kind"],
        "target_kind": b_view["kind"],
        "base_sha256": a_view["snapshot_sha256"],
        "base_defn_sha256": a_view["defn_sha256"],
        "defn_sha256": b_view["defn_sha256"],
        "target_sha256": b_view["snapshot_sha256"],
        "operations": operations,
        "summary": copy.deepcopy(diff_result["summary"]),
    }
    package["package_sha256"] = _sha256_obj(package)
    return package


def verify_change_package(package):
    """独立验证 change_package 的结构完整性 + 标准 JSON + 哈希（无账户/无网络）。"""
    def invalid(reason):
        return {"ok": False, "valid": False, "reason": reason}

    if not isinstance(package, dict):
        return invalid("package 必须是映射")
    if package.get("schema") != CHANGE_PACKAGE_SCHEMA:
        return invalid(f"schema 必须是 {CHANGE_PACKAGE_SCHEMA}")
    if package.get("hash_algorithm") != "sha256":
        return invalid("hash_algorithm 必须是 sha256")
    if not isinstance(package.get("hash_rule"), str) \
            or not package.get("hash_rule"):
        return invalid("缺少字符串字段 hash_rule")
    for kind_field in ("base_kind", "target_kind"):
        if package.get(kind_field) not in ("project", "defn"):
            return invalid(
                f"{kind_field} 必须是 project/defn（收到 "
                f"{package.get(kind_field)!r}）")
    for hash_field in ("base_sha256", "base_defn_sha256", "defn_sha256",
                       "target_sha256"):
        value = package.get(hash_field)
        if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
            return invalid(f"{hash_field} 必须是 64 位小写 sha256 十六进制")
    for str_field in ("base_patch_id", "target_patch_id"):
        if not isinstance(package.get(str_field), str) \
                or not package.get(str_field):
            return invalid(f"缺少字符串字段 {str_field}")
    if "project_id" not in package or not (
            package.get("project_id") is None
            or isinstance(package.get("project_id"), str)):
        return invalid("project_id 必须为字符串或 null")
    operations = package.get("operations")
    if not isinstance(operations, list):
        return invalid("operations 必须是列表")
    for index, item in enumerate(operations):
        if not isinstance(item, dict):
            return invalid(f"operations[{index}] 必须是对象")
        if not isinstance(item.get("op"), str) or not item.get("op"):
            return invalid(f"operations[{index}].op 必须是非空字符串")
    if not isinstance(package.get("summary"), dict):
        return invalid("summary 必须是对象")
    claimed = package.get("package_sha256")
    if not isinstance(claimed, str) or not _SHA256_RE.fullmatch(claimed):
        return invalid("缺少合法 package_sha256")
    body = {key: value for key, value in package.items()
            if key != "package_sha256"}
    try:
        computed = _sha256_obj(body)
    except (TypeError, ValueError) as exc:
        return invalid(f"package 含不可规范化数据: {exc}")
    valid = claimed == computed
    return {
        "ok": valid, "valid": valid,
        "expected": claimed, "computed": computed,
        "schema": CHANGE_PACKAGE_SCHEMA,
    }


def _op_diff_projects(req):
    a_view, b_view = _resolve_diff_sources(req)
    result = _diff_views(a_view, b_view)
    return {"schema": DIFF_SCHEMA, **result}


def _compare_version_meta(view):
    meta = {}
    for key in ("version", "label", "name", "id", "tag"):
        if key in view.get("meta", {}):
            meta[key] = view["meta"][key]
    return meta


def _op_compare_versions(req):
    versions = _opt(req, "versions")
    if versions is not None:
        if not isinstance(versions, list) or len(versions) != 2:
            _fail("compare_versions.versions 必须是两个版本的列表",
                  field="versions")
        a_view = _source_from_spec(versions[0], "versions[0]")
        b_view = _source_from_spec(versions[1], "versions[1]")
    else:
        a_view, b_view = _resolve_diff_sources(req)
    if a_view["patch_id"] != b_view["patch_id"]:
        _fail(
            f"compare_versions 要求同一项目身份：patch_id 不一致 "
            f"({a_view['patch_id']!r} vs {b_view['patch_id']!r})，拒绝比较",
            field="patch_id")
    result = _diff_views(a_view, b_view)
    from_meta = _compare_version_meta(a_view)
    to_meta = _compare_version_meta(b_view)
    if not from_meta and _opt(req, "from_version") is not None:
        from_meta = {"version": str(_opt(req, "from_version"))}
    if not to_meta and _opt(req, "to_version") is not None:
        to_meta = {"version": str(_opt(req, "to_version"))}
    return {
        "schema": COMPARE_VERSIONS_SCHEMA,
        "identity": {
            "patch_id": a_view["patch_id"],
            "project_kind": a_view["kind"],
        },
        "preserved_identity": True,
        "from_version": from_meta,
        "to_version": to_meta,
        **result,
    }


# ---------------------------------------------------------------------------
# ops: check_import_baseline
# ---------------------------------------------------------------------------

def _baseline_view_from_nested(spec, label):
    return _source_from_spec(spec, label)


def _baseline_views(req):
    current = None
    incoming = None
    if req.get("current") is not None:
        current = _baseline_view_from_nested(req["current"], "current")
    elif req.get("current_files") is not None:
        project = _load_project_raw(req["current_files"],
                                    _opt(req, "current_manifest"),
                                    label="current")
        current = _view_from_project(project, _merge_project(project),
                                     {"source": "current_files"})
    elif req.get("files") is not None:
        project = _load_project_raw(req["files"], _opt(req, "manifest"),
                                    label="current")
        current = _view_from_project(project, _merge_project(project),
                                     {"source": "files"})
    elif _opt(req, "current_single_defn_text") is not None:
        current = _view_from_defn(
            _raw_defn_from_text(req["current_single_defn_text"],
                                "current_single_defn_text"),
            {"source": "current_single_defn_text"})
    if req.get("incoming") is not None or req.get("import_target") is not None:
        target = req.get("incoming", req.get("import_target"))
        incoming = _baseline_view_from_nested(target, "incoming")
    elif req.get("incoming_files") is not None \
            or req.get("import_files") is not None:
        files = req.get("incoming_files", req.get("import_files"))
        manifest = req.get("incoming_manifest",
                           _opt(req, "import_manifest"))
        project = _load_project_raw(files, manifest, label="incoming")
        incoming = _view_from_project(project, _merge_project(project),
                                      {"source": "incoming_files"})
    elif _opt(req, "incoming_single_defn_text") is not None \
            or _opt(req, "import_defn_text") is not None:
        text = _pick_alias(
            req, ("incoming_single_defn_text", "import_defn_text"),
            "incoming 的单定义文本")
        incoming = _view_from_defn(
            _raw_defn_from_text(text, "incoming_single_defn_text"),
            {"source": "incoming_single_defn_text"})
    return current, incoming


def _baseline_summary(view):
    if view is None:
        return None
    return {
        "kind": view["kind"],
        "patch_id": view["patch_id"],
        "snapshot_sha256": view["snapshot_sha256"],
        "defn_sha256": view["defn_sha256"],
        "doc_sha256": view["doc_sha256"],
    }


def _op_check_import_baseline(req):
    current, incoming = _baseline_views(req)
    package = req.get("change_package")
    expected = _opt(req, "expected")
    if expected is not None and not isinstance(expected, dict):
        _fail("expected 必须是映射（base_sha256/defn_sha256）", field="expected")
    explicit_base = (_opt(req, "base_sha256") or
                     ((expected or {}).get("base_sha256")))
    explicit_defn = (_opt(req, "defn_sha256") or
                     ((expected or {}).get("defn_sha256")))
    if explicit_base is not None:
        _require_str(explicit_base, "base_sha256")
    if explicit_defn is not None:
        _require_str(explicit_defn, "defn_sha256")
    if package is None and explicit_base is None and explicit_defn is None:
        _fail("必须提供 change_package 或 base_sha256/defn_sha256 以核对基线",
              field="change_package")
    if package is not None and not isinstance(package, dict):
        _fail("change_package 必须是映射", field="change_package")

    checks = []
    integrity_mismatch = False
    def add_check(name, expected_value, actual_value, ok, severity="base"):
        checks.append({
            "name": name, "expected": expected_value,
            "actual": actual_value, "match": bool(ok),
            "severity": severity,
        })

    if package is not None:
        if package.get("schema") != CHANGE_PACKAGE_SCHEMA:
            _fail(f"change_package.schema 必须是 {CHANGE_PACKAGE_SCHEMA}"
                  f"（收到 {package.get('schema')!r}）",
                  field="change_package.schema")
        for field_name in ("base_sha256", "defn_sha256"):
            if not isinstance(package.get(field_name), str) \
                    or not package.get(field_name):
                _fail(f"change_package 缺少字符串字段 {field_name}",
                      field=f"change_package.{field_name}")
        if "package_sha256" not in package:
            _fail("change_package 缺少 package_sha256，无法独立验证完整性",
                  field="change_package.package_sha256")
        verify = verify_change_package(package)
        add_check("package_sha256", verify.get("expected"),
                  verify.get("computed"), verify.get("valid"),
                  severity="integrity")
        if not verify.get("valid"):
            integrity_mismatch = True
        if current is None:
            _fail("核对 change_package 基线必须提供当前工程/定义"
                  "（files/current_files/current/single_defn_text/"
                  "current_single_defn_text）；仅 incoming 不足以判定 ok",
                  field="current")
        if verify.get("valid"):
            package_base_kind = package.get("base_kind")
            if package_base_kind != current["kind"]:
                add_check("base_kind", package_base_kind, current["kind"],
                          False, severity="base")
            elif current["kind"] == "project":
                add_check("base_sha256", package["base_sha256"],
                          current["snapshot_sha256"],
                          current["snapshot_sha256"]
                          == package["base_sha256"], severity="base")
                add_check(
                    "base_defn_sha256", package["base_defn_sha256"],
                    current["defn_sha256"],
                    current["defn_sha256"] == package["base_defn_sha256"],
                    severity="defn")
            else:  # current["kind"] == "defn"
                add_check(
                    "base_sha256", package["base_sha256"],
                    current["snapshot_sha256"],
                    current["snapshot_sha256"] == package["base_sha256"],
                    severity="base")
                add_check(
                    "base_defn_sha256", package["base_defn_sha256"],
                    current["defn_sha256"],
                    current["defn_sha256"] == package["base_defn_sha256"],
                    severity="defn")
        if incoming is not None:
            if isinstance(package.get("defn_sha256"), str):
                add_check("target_defn_sha256", package["defn_sha256"],
                          incoming["defn_sha256"],
                          incoming["defn_sha256"] == package["defn_sha256"],
                          severity="target")
            if isinstance(package.get("target_sha256"), str):
                add_check(
                    "target_sha256", package["target_sha256"],
                    incoming["snapshot_sha256"],
                    incoming["snapshot_sha256"] == package["target_sha256"],
                    severity="target")
        if package.get("base_patch_id") and current is not None \
                and package.get("base_patch_id") != current["patch_id"]:
            add_check("base_patch_id", package.get("base_patch_id"),
                      current["patch_id"], False, severity="base")

    if explicit_base is not None or explicit_defn is not None:
        source = current if current is not None else incoming
        if source is None:
            _fail("提供 base_sha256/defn_sha256 时需要同时提供 files/"
                  "single_defn_text 或 incoming 供比对", field="files")
        if explicit_base is not None:
            if explicit_base == source["snapshot_sha256"]:
                actual_base = source["snapshot_sha256"]
            elif explicit_base == source["defn_sha256"]:
                actual_base = source["defn_sha256"]
            else:
                actual_base = source["snapshot_sha256"]
            add_check(
                "base_sha256", explicit_base, actual_base,
                actual_base == explicit_base, severity="base")
        if explicit_defn is not None:
            add_check(
                "defn_sha256", explicit_defn, source["defn_sha256"],
                source["defn_sha256"] == explicit_defn, severity="defn")

    failed = [check for check in checks if not check["match"]]
    base_failed = [check for check in checks
                   if not check["match"] and check["severity"] in (
                       "base", "integrity")]
    defn_failed = [check for check in checks
                   if not check["match"] and check["severity"] in (
                       "defn", "target")]
    requires_rebuild = bool(base_failed)
    requires_manual = bool(defn_failed)
    if not failed:
        classification = "ok"
        label = "匹配"
    elif requires_rebuild and not requires_manual:
        classification = "needs_rebuild"
        label = "需要重建"
    elif requires_manual and not requires_rebuild:
        classification = "needs_manual_reconciliation"
        label = "人工取舍"
    else:
        classification = "needs_rebuild"
        label = "需要重建（并需人工取舍）"
    categories = []
    if requires_rebuild:
        categories.append("rebuild")
    if requires_manual:
        categories.append("manual_reconciliation")
    if not failed:
        categories = ["ok"]
    ok = not failed
    advice = (
        "基线匹配；仍需显式应用步骤，不静默写入" if ok else
        ("基线不匹配：请基于当前工程重建变更包（避免在旧基线上静默应用）"
         if classification == "needs_rebuild" else
         "目标定义/内容与变更包不一致：请人工取舍后再导入")
    )
    return {
        "ok": ok,
        "schema": BASELINE_SCHEMA,
        "match": ok,
        "classification": classification,
        "classification_label": label,
        "categories": categories,
        "requires_rebuild": requires_rebuild,
        "requires_manual_reconciliation": requires_manual,
        "applied": False,
        "checks": checks,
        "failed_checks": [check["name"] for check in failed],
        "advice": advice,
        "current": _baseline_summary(current),
        "incoming": _baseline_summary(incoming),
        "package_schema": CHANGE_PACKAGE_SCHEMA if package is not None else None,
    }


# ---------------------------------------------------------------------------
# ops: approval_marks
# ---------------------------------------------------------------------------

def _mark_key_normalize(raw):
    if raw.startswith("file:"):
        return raw[len("file:"):]
    if raw.startswith("node:"):
        raw = raw[len("node:"):]
    for table in NODE_TABLES:
        prefix = f"{table}:"
        if raw.startswith(prefix):
            return f"{table}.{raw[len(prefix):]}"
    return raw


def _parse_marks(req):
    marks = {}

    def record(key, status, version=None, origin="marks"):
        if not isinstance(status, str) or status not in ("approved", "pending"):
            _fail(f"标记状态必须是 approved/pending（key={key!r} 收到 "
                  f"{status!r}）", field="marks")
        if version is not None and not isinstance(version, str):
            _fail(f"标记版本必须是字符串（key={key!r}）", field="marks")
        norm = _mark_key_normalize(key)
        existing = marks.get(norm)
        if existing is not None \
                and (existing["status"] != status
                     or existing.get("version") != version):
            _fail(f"标记冲突：{norm!r} 同时被标为 {existing['status']} 与 "
                  f"{status}", field="marks")
        marks[norm] = {
            "status": status, "version": version, "origin": origin,
        }

    raw = _opt(req, "marks")
    if raw is not None:
        if isinstance(raw, (list, dict)) and isinstance(raw, dict) and (
                isinstance(raw.get("nodes"), dict)
                or isinstance(raw.get("files"), dict)):
            nested = {}
            if isinstance(raw.get("nodes"), dict):
                nested.update(raw["nodes"])
            if isinstance(raw.get("files"), dict):
                nested.update(raw["files"])
            raw = nested
        if isinstance(raw, list):
            for index, item in enumerate(raw):
                if not isinstance(item, dict):
                    _fail(f"marks[{index}] 必须是对象", field="marks")
                key = item.get("ref", item.get("node", item.get("file")))
                if not isinstance(key, str) or not key:
                    _fail(f"marks[{index}] 缺少 ref/node/file", field="marks")
                record(key, item.get("status"),
                       item.get("version", item.get("sha256")))
        elif isinstance(raw, dict):
            for key, value in raw.items():
                if not isinstance(key, str) or not key:
                    _fail("marks 键必须是非空字符串", field="marks")
                if isinstance(value, str):
                    record(key, value)
                elif isinstance(value, dict):
                    status = value.get("status", value.get("state"))
                    record(key, status,
                           value.get("version", value.get("sha256")))
                else:
                    _fail(f"marks[{key!r}] 必须是状态字符串或对象",
                          field="marks")
        else:
            _fail("marks 必须是映射或列表", field="marks")
    for field_name, status in (("approved", "approved"),
                               ("pending", "pending")):
        values = _opt(req, field_name)
        if values is None:
            continue
        if not isinstance(values, list) or not all(
                isinstance(item, str) and item for item in values):
            _fail(f"{field_name} 必须是字符串引用列表", field=field_name)
        for key in values:
            record(key, status, origin=field_name)
    return marks


def _resolve_mark(mark, current_version):
    if mark is None:
        return {
            "status": "pending", "reason": "unreviewed",
            "approved_version": None, "stale": False,
        }
    if mark["status"] == "pending":
        return {
            "status": "pending", "reason": "explicit_pending",
            "approved_version": None, "stale": False,
        }
    marked_version = mark.get("version")
    if marked_version is not None and marked_version != current_version:
        return {
            "status": "pending", "reason": "stale_version",
            "approved_version": marked_version, "stale": True,
        }
    return {
        "status": "approved", "reason": "approved_current",
        "approved_version": current_version, "stale": False,
    }


def _op_approval_marks(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    raw = merged["raw"]
    marks = _parse_marks(req)
    nodes = []
    node_map = {}

    def add_node(table, ident, value):
        ref = f"{table}.{ident}"
        normalized_value = _normalize_spec(value, table) \
            if table in ("npcs", "doors") else value
        current_version = _sha256_obj({
            "table": table, "id": ident, "value": normalized_value,
        })
        source = merged["node_sources"].get((table, ident))
        file_path = source["file"] if source else None
        line = source["line"] if source else None
        resolution = _resolve_mark(marks.get(ref), current_version)
        item = {
            "kind": "node", "table": table, "id": ident, "ref": ref,
            "file": file_path, "line": line,
            "status": resolution["status"],
            "current_version": current_version,
            "local_version": current_version,
            "approved_version": resolution["approved_version"],
            "reason": resolution["reason"],
            "stale": resolution["stale"],
            "mark_origin": (marks.get(ref) or {}).get("origin"),
        }
        nodes.append(item)
        node_map[ref] = item

    for alias in sorted(raw.get("rooms") or {}):
        add_node("rooms", alias, raw["rooms"][alias])
    for table in ("npcs", "doors"):
        for ident in sorted(raw.get(table) or {}):
            add_node(table, ident, raw[table][ident])
    for sid in sorted(key for key in (raw.get("states") or {})
                      if key not in storyline.V2_STATE_RESERVED_IDS):
        add_node("states", sid, (raw["states"]).get(sid))

    files = []
    file_map = {}
    for path in sorted(project["files"]):
        current_version = _sha256_text(project["files"][path])
        resolution = _resolve_mark(marks.get(path), current_version)
        item = {
            "kind": "file", "ref": path, "file": path, "line": None,
            "status": resolution["status"],
            "current_version": current_version,
            "local_version": current_version,
            "approved_version": resolution["approved_version"],
            "reason": resolution["reason"],
            "stale": resolution["stale"],
            "mark_origin": (marks.get(path) or {}).get("origin"),
        }
        files.append(item)
        file_map[path] = item

    stale_marks = [
        {"ref": item["ref"], "kind": item["kind"],
         "approved_version": item["approved_version"],
         "current_version": item["current_version"]}
        for item in nodes + files if item["stale"]
    ]
    summary = {
        "nodes": {
            "total": len(nodes),
            "approved": sum(1 for item in nodes
                            if item["status"] == "approved"),
            "pending": sum(1 for item in nodes
                           if item["status"] == "pending"),
        },
        "files": {
            "total": len(files),
            "approved": sum(1 for item in files
                            if item["status"] == "approved"),
            "pending": sum(1 for item in files
                           if item["status"] == "pending"),
        },
        "stale_marks": len(stale_marks),
    }
    return {
        "schema": APPROVAL_SCHEMA,
        "identity": {
            "patch_id": raw["patch_id"],
            "defn_sha256": merged["defn_sha256"],
        },
        "items": nodes + files,
        "nodes": nodes,
        "files": files,
        "index": {
            "nodes": {
                ref: {
                    "status": item["status"],
                    "current_version": item["current_version"],
                    "file": item["file"], "line": item["line"],
                } for ref, item in node_map.items()
            },
            "files": {
                path: {
                    "status": item["status"],
                    "current_version": item["current_version"],
                } for path, item in file_map.items()
            },
        },
        "stale_marks": stale_marks,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# ops: batch_replace
# ---------------------------------------------------------------------------

def _set_json_path(root, path, value):
    current = root
    for token in path[:-1]:
        if isinstance(token, str) and token.startswith("[") \
                and token.endswith("]"):
            current = current[int(token[1:-1])]
        else:
            current = current[token]
    last = path[-1]
    if isinstance(last, str) and last.startswith("[") \
            and last.endswith("]"):
        current[int(last[1:-1])] = value
    else:
        current[last] = value


def _batch_scope(req):
    raw = _require(req, "scope")
    if not isinstance(raw, str):
        _fail("scope 必须是 room_graph 或 texts", field="scope")
    norm = raw.strip().lower()
    if norm in ("room_graph", "rooms", "graph", "room-graph"):
        return "room_graph"
    if norm in ("texts", "text", "text_table", "text-table"):
        return "texts"
    _fail(f"未知 scope {raw!r}（允许: room_graph / texts）", field="scope")


def _as_str_list(value, field):
    if value is None:
        return None
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(
            isinstance(item, str) and item for item in value):
        return list(value)
    _fail(f"{field} 必须是字符串或非空字符串列表", field=field)


def _op_batch_replace(req):
    project = _load_project_request(req)
    _merge_project(project)
    scope = _batch_scope(req)
    old = req.get("old", req.get("find"))
    new = req.get("new", req.get("replace"))
    if not isinstance(old, str) or not old:
        _fail("batch_replace 需要非空字符串 old（或 find）", field="old")
    if new is None or not isinstance(new, str):
        _fail("batch_replace 需要字符串 new（或 replace；可为空字符串）",
              field="new")
    if old == new:
        _fail("old 与 new 相同，替换无意义", field="new")
    preview_raw = _opt(req, "preview_only")
    preview_only = True if preview_raw is None else _require_bool(
        preview_raw, "preview_only")
    keep_original = _opt(req, "keep_original_files")
    keep_original = True if keep_original is None else _require_bool(
        keep_original, "keep_original_files")
    matches = []
    after_texts = {}

    if scope == "room_graph":
        if "\n" in old or "\r" in old or "\n" in new or "\r" in new:
            _fail("room_graph 替换的 old/new 不得含换行（yaml_min 子集限制）",
                  field="old/new")
        tables = _as_str_list(_opt(req, "tables") or _opt(req, "table"),
                              "tables") or ["rooms", "npcs", "doors"]
        unknown_tables = sorted(set(tables) - {"rooms", "npcs", "doors"})
        if unknown_tables:
            _fail(f"tables 含未知表 {unknown_tables}（允许 rooms/npcs/doors）",
                  field="tables")
        tables = sorted(set(tables))
        fields = _as_str_list(_opt(req, "fields") or _opt(req, "field"),
                              "fields")
        node_refs = _as_str_list(
            _opt(req, "node_refs") or _opt(req, "nodes") or
            _opt(req, "node"), "node_refs")
        if node_refs is not None:
            node_refs = {ref.replace(":", ".") for ref in node_refs}
        for ch in project["chapters"]:
            new_doc = copy.deepcopy(ch["doc"])
            chapter_matches = []
            for table in tables:
                table_obj = new_doc.get(table)
                if not isinstance(table_obj, dict):
                    continue
                if table == "rooms":
                    for alias in sorted(table_obj):
                        value = table_obj[alias]
                        full_field = f"rooms.{alias}"
                        if fields is not None and not (
                                "name" in fields or "rooms" in fields
                                or full_field in fields):
                            continue
                        if node_refs is not None \
                                and full_field not in node_refs:
                            continue
                        if not isinstance(value, str) or old not in value:
                            continue
                        count = value.count(old)
                        after = value.replace(old, new)
                        table_obj[alias] = after
                        line = _line_of(ch, "rooms", alias)
                        chapter_matches.append({
                            "file": ch["path"], "line": line,
                            "field": full_field, "table": "rooms",
                            "id": alias, "key": "name",
                            "before": value, "after": after,
                            "occurrences": count,
                        })
                    continue
                for ident in sorted(table_obj):
                    spec = table_obj[ident]
                    if not isinstance(spec, dict):
                        continue
                    node_ref = f"{table}.{ident}"
                    if node_refs is not None and node_ref not in node_refs:
                        continue
                    for key in sorted(spec):
                        value = spec[key]
                        full_field = f"{node_ref}.{key}"
                        if fields is not None and key not in fields \
                                and full_field not in fields:
                            continue
                        if isinstance(value, str):
                            if old not in value:
                                continue
                            count = value.count(old)
                            after = value.replace(old, new)
                            spec[key] = after
                        elif isinstance(value, int) and not isinstance(value, bool):
                            if str(value) != old or not re.fullmatch(
                                    r"-?\d+", new):
                                continue
                            count = 1
                            after = int(new)
                            spec[key] = after
                        else:
                            continue
                        line = _line_of(ch, table, ident, key) or \
                            _line_of(ch, table, ident)
                        chapter_matches.append({
                            "file": ch["path"], "line": line,
                            "field": full_field, "table": table,
                            "id": ident, "key": key,
                            "before": value, "after": after,
                            "occurrences": count,
                        })
            if chapter_matches:
                after_texts[ch["path"]] = _dump_chapter_text(
                    ch["path"], new_doc)
                matches.extend(chapter_matches)
    else:
        languages = _as_str_list(
            _opt(req, "languages") or _opt(req, "lang") or
            _opt(req, "language"), "languages")
        for record in project["texts"]:
            if languages is not None and record["lang"] not in languages:
                continue
            new_doc = copy.deepcopy(record["doc"])
            text_matches = []
            for entry in record["entries"]:
                value = entry["value"]
                if old not in value:
                    continue
                after = value.replace(old, new)
                _set_json_path(new_doc, tuple(entry["json_path"]), after)
                line = (record.get("line_index") or {}).get(
                    tuple(entry["json_path"]))
                text_matches.append({
                    "file": record["path"], "line": line,
                    "field": entry["ref"], "table": "texts",
                    "language": record["lang"], "ref": entry["ref"],
                    "before": value, "after": after,
                    "occurrences": value.count(old),
                })
            if text_matches:
                after_texts[record["path"]] = _dump_json_doc(
                    new_doc, sort_keys=False)
                matches.extend(text_matches)

    matches.sort(key=lambda item: (
        item.get("file") or "", item.get("line") or 0,
        item.get("field") or "", str(item.get("before"))))
    changed_files = sorted(after_texts)
    version_records = []
    original_files = {}
    new_files = dict(project["files"])
    for path in changed_files:
        before_text = project["files"][path]
        after_text = after_texts[path]
        new_files[path] = after_text
        version_records.append({
            "file": path,
            "before_sha256": _sha256_text(before_text),
            "after_sha256": _sha256_text(after_text),
            "matches": sum(1 for item in matches
                           if item.get("file") == path),
        })
        if keep_original:
            original_files[path] = before_text
    occurrences_total = sum(item["occurrences"] for item in matches)
    if not matches:
        message = f"零匹配：在 scope={scope} 中未找到 {old!r}"
    else:
        message = f"匹配 {len(matches)} 处字段（{occurrences_total} 次出现）"
    result = {
        "schema": BATCH_REPLACE_SCHEMA,
        "scope": scope,
        "preview_only": preview_only,
        "old": old,
        "new": new,
        "matched": bool(matches),
        "matches_count": len(matches),
        "occurrences_total": occurrences_total,
        "matches": matches,
        "changed_files": changed_files,
        "version_records": version_records,
        "message": message,
    }
    if keep_original and original_files:
        result["original_files"] = original_files
    if not preview_only:
        result["files"] = new_files
    return result


# ---------------------------------------------------------------------------
# ops: extract_subproject
# ---------------------------------------------------------------------------

def _chapter_raw_table(doc, table):
    value = doc.get(table)
    return value if isinstance(value, dict) else {}


def _subproject_selection(project, merged, chapters_req, nodes_req):
    chapter_ids = [ch["id"] for ch in project["chapters"]]
    chapter_map = {ch["id"]: ch for ch in project["chapters"]}
    if chapters_req is not None:
        if not isinstance(chapters_req, list) or not chapters_req \
                or not all(isinstance(item, str) and item
                           for item in chapters_req):
            _fail("chapters 必须是非空章节 ID 字符串列表", field="chapters")
        if len(set(chapters_req)) != len(chapters_req):
            _fail("chapters 含重复章节 ID", field="chapters")
        unknown = sorted(set(chapters_req) - set(chapter_ids))
        if unknown:
            _fail(f"chapters 引用未知章节 {unknown}（已有: {chapter_ids}）",
                  field="chapters")
        allowed = set(chapters_req)
    else:
        allowed = set(chapter_ids)
    if nodes_req is not None:
        if not isinstance(nodes_req, list) or not nodes_req \
                or not all(isinstance(item, str) and item
                           for item in nodes_req):
            _fail("nodes 必须是非空节点引用列表"
                  "（rooms.<alias>/npcs.<id>/doors.<id>/states.<id>）",
                  field="nodes")
        requested = {}
        for raw_ref in nodes_req:
            table, ident = _ref_node_target(raw_ref)
            if table not in ("rooms", "npcs", "doors", "states"):
                _fail(f"nodes 项 {raw_ref!r} 必须是 "
                      "rooms/npcs/doors/states.<id>", field="nodes")
            owner = None
            for ch in project["chapters"]:
                if ch["id"] not in allowed:
                    continue
                if ident in _chapter_raw_table(ch["doc"], table):
                    owner = ch["id"]
                    break
            if owner is None:
                _fail(f"nodes 项 {raw_ref!r} 在所选章节中不存在",
                      field="nodes")
            requested.setdefault(owner, {
                "rooms": set(), "npcs": set(), "doors": set(),
                "states": set(),
            })[table].add(ident)
        selection = {
            cid: {"rooms": set(), "npcs": set(), "doors": set(),
                  "states": set()}
            for cid in sorted(allowed)
        }
        for owner, sets in requested.items():
            for table in NODE_TABLES:
                selection[owner][table].update(sets[table])
        requested_refs = {
            f"{table}.{ident}" for sets in requested.values()
            for table in NODE_TABLES for ident in sets[table]
        }
        # 闭包：npcs→rooms, doors→rooms, states→initial/enter.npc/require
        changed = True
        while changed:
            changed = False
            for cid in sorted(selection):
                sel = selection[cid]
                doc = chapter_map[cid]["doc"]
                rooms = _chapter_raw_table(doc, "rooms")
                npcs = _chapter_raw_table(doc, "npcs")
                doors = _chapter_raw_table(doc, "doors")
                states = _chapter_raw_table(doc, "states")
                if sel["states"] and states:
                    initial = states.get("initial")
                    if not isinstance(initial, str) \
                            or initial not in states:
                        parent_init = (merged.get("state_meta") or {}) \
                            .get("initial")
                        if parent_init in states:
                            initial = parent_init
                    if initial in states and initial not in sel["states"]:
                        sel["states"].add(initial)
                        changed = True
                    for sid in sorted(list(sel["states"])):
                        spec = states.get(sid)
                        if not isinstance(spec, dict):
                            continue
                        enter = spec.get("enter")
                        if isinstance(enter, dict):
                            npc = enter.get("npc")
                            if isinstance(npc, str) and npc in npcs \
                                    and npc not in sel["npcs"]:
                                sel["npcs"].add(npc)
                                changed = True
                        require = spec.get("require")
                        if isinstance(require, str) and require in states \
                                and require not in sel["states"]:
                            sel["states"].add(require)
                            changed = True
                for nid in list(sel["npcs"]):
                    spec = npcs.get(nid)
                    if isinstance(spec, dict):
                        room = spec.get("room")
                        if isinstance(room, str) and room in rooms \
                                and room not in sel["rooms"]:
                            sel["rooms"].add(room)
                            changed = True
                for did in list(sel["doors"]):
                    spec = doors.get(did)
                    if isinstance(spec, dict):
                        for key in ("from", "to"):
                            room = spec.get(key)
                            if isinstance(room, str) and room in rooms \
                                    and room not in sel["rooms"]:
                                sel["rooms"].add(room)
                                changed = True
        selected_records = []
        selected_refs = set()
        docs = {}
        for ch in project["chapters"]:
            cid = ch["id"]
            if cid not in selection:
                continue
            sel = selection[cid]
            if not any(sel[table] for table in NODE_TABLES):
                continue
            doc = ch["doc"]
            rooms = _chapter_raw_table(doc, "rooms")
            npcs = _chapter_raw_table(doc, "npcs")
            doors = _chapter_raw_table(doc, "doors")
            new_doc = {
                "rooms": {alias: rooms[alias] for alias in sorted(sel["rooms"])
                          if alias in rooms},
                "npcs": {nid: copy.deepcopy(npcs[nid])
                         for nid in sorted(sel["npcs"]) if nid in npcs},
            }
            if sel["doors"]:
                new_doc["doors"] = {
                    did: copy.deepcopy(doors[did])
                    for did in sorted(sel["doors"]) if did in doors
                }
            order_raw = doc.get("order") if isinstance(doc.get("order"), list) \
                else []
            filtered_order = []
            for ref in order_raw:
                if not isinstance(ref, str) or ":" not in ref:
                    continue
                kind, _, ident = ref.partition(":")
                table = {"npc": "npcs", "door": "doors"}.get(kind)
                if table and ident in sel[table]:
                    filtered_order.append(ref)
            new_doc["order"] = filtered_order
            if sel["states"]:
                states = _chapter_raw_table(doc, "states")
                initial = states.get("initial")
                if not isinstance(initial, str) or initial not in states:
                    parent_init = (merged.get("state_meta") or {}) \
                        .get("initial")
                    if parent_init in states:
                        initial = parent_init
                if initial not in sel["states"]:
                    _fail(f"章节 {cid} 的状态初始态 {initial!r} 未能包含在"
                          "提取范围内（无法形成有效状态机）", field="nodes")
                new_states = {
                    "persistence": states.get("persistence", "session"),
                    "initial": initial,
                }
                for sid in sorted(sel["states"]):
                    if sid == initial:
                        raw_spec = states.get(sid)
                        new_states[sid] = (copy.deepcopy(raw_spec)
                                           if raw_spec else None)
                    else:
                        new_states[sid] = copy.deepcopy(states.get(sid))
                new_doc["states"] = new_states
            docs[cid] = new_doc
            selected_records.append(ch)
            for table in NODE_TABLES:
                for ident in sel[table]:
                    selected_refs.add(f"{table}.{ident}")
        dependencies_added = sorted(selected_refs - requested_refs)
        return {
            "mode": "nodes",
            "chapters": [ch["id"] for ch in selected_records],
            "records": [{"id": ch["id"], "path": ch["path"],
                         "doc": docs[ch["id"]], "full": False}
                        for ch in selected_records],
            "selected_refs": sorted(selected_refs),
            "dependencies_added": dependencies_added,
        }
    # 章节模式
    selected_chapters = [ch for ch in project["chapters"]
                         if ch["id"] in allowed]
    selected_refs = []
    for ch in selected_chapters:
        doc = ch["doc"]
        for alias in sorted(_chapter_raw_table(doc, "rooms")):
            selected_refs.append(f"rooms.{alias}")
        for table in ("npcs", "doors"):
            for ident in sorted(_chapter_raw_table(doc, table)):
                selected_refs.append(f"{table}.{ident}")
        for sid in sorted(
                key for key in _chapter_raw_table(doc, "states")
                if key not in storyline.V2_STATE_RESERVED_IDS):
            selected_refs.append(f"states.{sid}")
    return {
        "mode": "chapters",
        "chapters": [ch["id"] for ch in selected_chapters],
        "records": [{"id": ch["id"], "path": ch["path"],
                     "doc": copy.deepcopy(ch["doc"]), "full": True}
                    for ch in selected_chapters],
        "selected_refs": sorted(selected_refs),
        "dependencies_added": [],
    }


def _prefix_docs(records, prefix):
    """对选中章节应用 ID 前缀（无前缀返回原副本与空映射）。"""
    maps = {table: {} for table in NODE_TABLES}
    if prefix:
        for record in records:
            doc = record["doc"]
            for alias in _chapter_raw_table(doc, "rooms"):
                maps["rooms"][alias] = prefix + alias
            for table in ("npcs", "doors"):
                for ident in _chapter_raw_table(doc, table):
                    maps[table][ident] = prefix + ident
            for sid in _chapter_raw_table(doc, "states"):
                if sid not in storyline.V2_STATE_RESERVED_IDS:
                    maps["states"][sid] = prefix + sid
        for table in NODE_TABLES:
            for original, mapped in maps[table].items():
                if not NODE_ID_RE.fullmatch(mapped) or "__" in mapped \
                        or len(mapped) > 64:
                    _fail(f"ID 前缀后标识符不合法: {original!r} -> "
                          f"{mapped!r}（须匹配 {NODE_ID_RE.pattern}、不含 "
                          "'__' 且 <=64 字符）", field="id_prefix")
    docs = {}
    for record in records:
        doc = record["doc"]
        if not prefix:
            docs[record["id"]] = copy.deepcopy(doc)
            continue
        new_doc = {}
        rooms = _chapter_raw_table(doc, "rooms")
        new_doc["rooms"] = {
            maps["rooms"][alias]: rooms[alias]
            for alias in sorted(rooms)
        }
        npcs = _chapter_raw_table(doc, "npcs")
        out_npcs = {}
        for nid in sorted(npcs):
            spec = copy.deepcopy(npcs[nid])
            if isinstance(spec, dict) and isinstance(spec.get("room"), str):
                spec["room"] = maps["rooms"].get(spec["room"], spec["room"])
            out_npcs[maps["npcs"][nid]] = spec
        new_doc["npcs"] = out_npcs
        doors = _chapter_raw_table(doc, "doors")
        if doors:
            out_doors = {}
            for did in sorted(doors):
                spec = copy.deepcopy(doors[did])
                if isinstance(spec, dict):
                    for key in ("from", "to"):
                        if isinstance(spec.get(key), str):
                            spec[key] = maps["rooms"].get(
                                spec[key], spec[key])
                out_doors[maps["doors"][did]] = spec
            new_doc["doors"] = out_doors
        order_out = []
        for ref in doc.get("order") or []:
            if not isinstance(ref, str) or ":" not in ref:
                continue
            kind, _, ident = ref.partition(":")
            table = "npcs" if kind == "npc" else "doors"
            if ident in maps[table]:
                order_out.append(f"{kind}:{maps[table][ident]}")
        new_doc["order"] = order_out
        states = _chapter_raw_table(doc, "states")
        if states:
            initial = states.get("initial")
            out_states = {
                "persistence": states.get("persistence", "session"),
                "initial": maps["states"].get(initial, initial)
                if isinstance(initial, str) else initial,
            }
            for sid in sorted(key for key in states
                              if key not in storyline.V2_STATE_RESERVED_IDS):
                spec = copy.deepcopy(states.get(sid))
                if isinstance(spec, dict):
                    enter = spec.get("enter")
                    if isinstance(enter, dict) and isinstance(
                            enter.get("npc"), str):
                        enter["npc"] = maps["npcs"].get(
                            enter["npc"], enter["npc"])
                    if isinstance(spec.get("require"), str):
                        spec["require"] = maps["states"].get(
                            spec["require"], spec["require"])
                out_states[maps["states"][sid]] = spec
            new_doc["states"] = out_states
        docs[record["id"]] = new_doc
    return docs, maps


def _prefix_text_ref(ref, prefix, selected_by_table):
    table, ident = _ref_node_target(ref)
    if table not in ("rooms", "npcs", "doors", "states"):
        return None
    if ident not in selected_by_table.get(table, set()):
        return None
    parts = ref.split(".")
    offset = 2 if parts and parts[0] == "texts" and len(parts) >= 4 else 0
    if len(parts) <= offset + 1:
        return ref
    parts[offset + 1] = prefix + ident if prefix else ident
    return ".".join(parts)


def _collect_project_id_map(project):
    out = {"chapters": {}, "rooms": {}, "npcs": {}, "doors": {},
           "states": {}, "resources": {}}
    for ch in project["chapters"]:
        out["chapters"][ch["id"]] = ch["path"]
        doc = ch["doc"]
        for alias, name in _chapter_raw_table(doc, "rooms").items():
            out["rooms"][alias] = ch["path"]
            if isinstance(name, str):
                out["resources"].setdefault(("room", name), set()).add(
                    ch["path"])
        for table in ("npcs", "doors"):
            for ident, spec in _chapter_raw_table(doc, table).items():
                out[table][ident] = ch["path"]
                if table == "npcs" and isinstance(spec, dict) \
                        and isinstance(spec.get("object"), str):
                    out["resources"].setdefault(
                        ("object", spec["object"]), set()).add(ch["path"])
        for sid in _chapter_raw_table(doc, "states"):
            if sid not in storyline.V2_STATE_RESERVED_IDS:
                out["states"][sid] = ch["path"]
    return out


def _import_conflicts_between(host_project, sub_project):
    host_ids = _collect_project_id_map(host_project)
    sub_ids = _collect_project_id_map(sub_project)
    conflicts = []
    for kind in ("chapters", "rooms", "npcs", "doors", "states"):
        for ident in sorted(set(host_ids[kind]) & set(sub_ids[kind])):
            conflicts.append({
                "kind": kind, "id": ident,
                "host_file": host_ids[kind][ident],
                "sub_file": sub_ids[kind][ident],
                "message": f"导入冲突：{kind} ID {ident!r} 与宿主已有声明重复",
            })
    return conflicts


def check_subproject_import(host_files, sub_files, host_manifest=None,
                            sub_manifest=None):
    """检查子工程导入宿主的命名冲突（公开辅助，供导入流程复用）。"""
    host_project = _load_project_raw(host_files, host_manifest, label="host")
    sub_project = _load_project_raw(sub_files, sub_manifest, label="sub")
    conflicts = _import_conflicts_between(host_project, sub_project)
    return {
        "schema": SUBPROJECT_IMPORT_CHECK_SCHEMA,
        "ok": not conflicts,
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
    }


SUBPROJECT_IMPORT_CHECK_SCHEMA = "deterline.author-subproject-import-check/v1"


def _op_extract_subproject(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    chapters_req = _opt(req, "chapters") or _opt(req, "chapter")
    if isinstance(chapters_req, str):
        chapters_req = [chapters_req]
    nodes_req = _opt(req, "nodes") or _opt(req, "node_refs") or _opt(req, "node")
    if isinstance(nodes_req, str):
        nodes_req = [nodes_req]
    if chapters_req is None and nodes_req is None:
        _fail("extract_subproject 需要 chapters 或 nodes 范围", field="chapters/nodes")
    selection = _subproject_selection(project, merged, chapters_req, nodes_req)
    prefix = _opt(req, "id_prefix") or _opt(req, "prefix") or ""
    if prefix:
        if not isinstance(prefix, str) or not ID_PREFIX_RE.fullmatch(prefix) \
                or "__" in prefix:
            _fail(f"id_prefix 不合法 {prefix!r}（须匹配 "
                  f"{ID_PREFIX_RE.pattern} 且不含 '__'）", field="id_prefix")
    namespace = _opt(req, "namespace")
    if namespace is not None:
        if not isinstance(namespace, str) \
                or not NAMESPACE_RE.fullmatch(namespace):
            _fail(f"namespace 不合法 {namespace!r}"
                  f"（须匹配 {NAMESPACE_RE.pattern}）", field="namespace")

    docs, maps = _prefix_docs(selection["records"], prefix)
    selected_by_table = {
        table: set(maps[table].keys()) for table in NODE_TABLES
    }
    # 组装子工程文件
    sub_files = {}
    chapter_records = []
    for record in selection["records"]:
        old_id = record["id"]
        new_id = prefix + old_id if prefix else old_id
        if not CHAPTER_ID_RE.fullmatch(new_id):
            _fail(f"章节 ID 前缀后不合法: {old_id!r} -> {new_id!r}",
                  field="id_prefix")
        ext = record["path"].rsplit(".", 1)[-1]
        new_path = f"chapters/{new_id}.{ext}"
        doc = docs[old_id]
        if not prefix and record.get("full"):
            original = project["chapter_by_id"][old_id]["text"]
            sub_files[new_path] = original
        else:
            sub_files[new_path] = _dump_chapter_text(new_path, doc)
        chapter_records.append({"id": new_id, "path": new_path,
                                "doc": doc})

    has_states = any(isinstance(doc.get("states"), dict) and doc["states"]
                     for doc in docs.values())
    sub_manifest = {
        "schema": PROJECT_SCHEMA,
        "patch_id": project["manifest"]["patch_id"],
        "cjk": bool(project["manifest"]["cjk"]),
        "chapters": [record["id"] for record in chapter_records],
    }
    if project["manifest"].get("flag_id") is not None:
        sub_manifest["flag_id"] = project["manifest"]["flag_id"]
    if project["manifest"].get("initial") is not None and has_states:
        sub_manifest["initial"] = prefix + project["manifest"]["initial"] \
            if prefix else project["manifest"]["initial"]

    # 文本表过滤 + 重写引用前缀
    sub_texts = []
    for text_record in project["texts"]:
        entries_new = {}
        for entry in text_record["entries"]:
            new_ref = _prefix_text_ref(entry["ref"], prefix,
                                       selected_by_table)
            if new_ref is None:
                continue
            entries_new[new_ref] = entry["value"]
        if not entries_new:
            continue
        lang = text_record["lang"]
        path = f"texts/{lang}.json"
        sub_files[path] = _dump_json_doc({
            "schema": TEXT_SCHEMA, "lang": lang,
            "entries": {key: entries_new[key] for key in sorted(entries_new)},
        })
        sub_texts.append(lang)
    if sub_texts:
        sub_manifest["texts"] = sub_texts

    # 素材目录：原样附上（归属见 resource_ownership）
    if project["manifest"]["assets"]:
        asset_paths = list(project["manifest"]["assets"])
        for path in asset_paths:
            sub_files[path] = project["files"][path]
        sub_manifest["assets"] = (asset_paths[0] if len(asset_paths) == 1
                                  else asset_paths)
    elif project["manifest"].get("inline_catalog") is not None:
        sub_manifest["assets"] = copy.deepcopy(
            project["manifest"]["inline_catalog"])
    elif project["manifest"].get("inline_assets"):
        sub_manifest["assets"] = list(project["manifest"]["inline_assets"])

    sub_files["project.json"] = _dump_json_doc(sub_manifest)
    sub_project = _load_project_raw(sub_files, None, label="subproject")
    sub_merged = _merge_project(sub_project)

    # 资源归属
    sub_refs, sub_sources = _collect_resource_refs(
        sub_project, sub_merged["raw"])
    parent_refs, parent_sources = _collect_resource_refs(
        project, merged["raw"])
    parent_selected_tokens = set(selection["selected_refs"])
    ownership = []
    for key in sorted(sub_sources, key=lambda item: (item[0], item[1])):
        kind, ident = key
        parent_items = parent_sources.get(key, [])
        outside = []
        for item in parent_items:
            source_table, source_id = _ref_node_target(item["ref"])
            node_token = f"{source_table}.{source_id}" \
                if source_table in ("rooms", "npcs") else None
            if node_token in parent_selected_tokens:
                continue
            outside.append({
                "ref": item["ref"], "file": item["file"],
                "line": item["line"], "field": item["field"],
            })
        ownership.append({
            "kind": kind, "id": ident,
            "ownership": "shared" if outside else "exclusive_to_subproject",
            "shared_with_parent": bool(outside),
            "subproject_refs": [
                {"ref": item["ref"], "file": item["file"],
                 "line": item["line"], "field": item["field"]}
                for item in sub_sources.get(key, [])
            ],
            "parent_refs_inside_subproject": [
                {"ref": item["ref"], "file": item["file"],
                 "line": item["line"], "field": item["field"]}
                for item in parent_items if item not in outside
            ],
            "parent_refs_outside_subproject": outside,
        })
    resource_refs_out = []
    for key in sorted(sub_sources, key=lambda item: (item[0], item[1])):
        resource_refs_out.append({
            "kind": key[0], "id": key[1],
            "references": [
                {"ref": item["ref"], "file": item["file"],
                 "line": item["line"], "field": item["field"]}
                for item in sub_sources[key]
            ],
        })

    parent_conflicts = _import_conflicts_between(project, sub_project)
    host_project = None
    host_spec = req.get("host") or req.get("host_files") \
        or req.get("target_files")
    if host_spec is not None:
        if isinstance(host_spec, dict) and "files" in host_spec:
            host_files = host_spec["files"]
            host_manifest = host_spec.get("manifest")
        elif req.get("host") is not None:
            host_files = req["host"].get("files") if isinstance(
                req["host"], dict) else None
            host_manifest = req["host"].get("manifest") if isinstance(
                req["host"], dict) else None
        else:
            host_files = host_spec
            host_manifest = _opt(req, "host_manifest")
        if host_files is None:
            _fail("host 来源缺少 files", field="host")
        host_project = _load_project_raw(host_files, host_manifest,
                                         label="host")
        host_conflicts = _import_conflicts_between(host_project, sub_project)
        import_check = {
            "checked": True, "ok": not host_conflicts,
            "conflict_count": len(host_conflicts),
            "conflicts": host_conflicts,
        }
    else:
        import_check = {
            "checked": False, "ok": None, "conflict_count": None,
            "conflicts": [],
            "note": "未提供 host；parent_check 为提取源回导冲突预检",
        }
    return {
        "schema": SUBPROJECT_SCHEMA,
        "patch_id": project["manifest"]["patch_id"],
        "import_scope": {
            "mode": selection["mode"],
            "chapters": selection["chapters"],
            "nodes": selection["selected_refs"],
            "requested_nodes": ([_mark_key_normalize(ref) for ref in nodes_req
                                if isinstance(ref, str)]
                               if nodes_req is not None else []),
            "dependencies_added": selection["dependencies_added"],
            "id_prefix": prefix or None,
            "namespace": namespace,
            "chapter_id_prefix_applied": bool(prefix),
            "requires_conflict_check": True,
            "conflict_policy": "reject_on_id_collision",
            "parent_conflict_count": len(parent_conflicts),
        },
        "subproject_manifest": sub_manifest,
        "subproject_files": sub_files,
        "subproject_defn_text": sub_merged["text"],
        "defn_sha256": sub_merged["defn_sha256"],
        "snapshot_sha256": _project_snapshot_sha(sub_project),
        "resource_refs": resource_refs_out,
        "resource_ownership": ownership,
        "import_check": import_check,
        "parent_check": {
            "checked": True,
            "ok": not parent_conflicts,
            "conflict_count": len(parent_conflicts),
            "conflicts": parent_conflicts,
        },
    }


# ---------------------------------------------------------------------------
# ops: template_version_impact
# ---------------------------------------------------------------------------

def _derive_targets_from_name(name):
    if name == "patch_id":
        return ["project.patch_id"]
    if name == "flag_id":
        return ["project.flag_id"]
    if name == "cjk":
        return ["project.cjk"]
    if name.startswith("texts."):
        parts = name.split(".")
        if len(parts) >= 4:
            name = ".".join(parts[2:])
    parts = name.split(".")
    if parts and parts[0] in NODE_TABLES and len(parts) >= 2:
        return [f"{parts[0]}.{parts[1]}"]
    return []


def _normalize_template_descriptor(raw, field):
    if not isinstance(raw, dict):
        _fail(f"字段 {field} 必须是模板描述对象", field=field)
    meta = {}
    for key in ("version", "label", "name", "id"):
        if isinstance(raw.get(key), str):
            meta[key] = raw[key]
    params_raw = raw.get("parameters")
    params = {}
    if isinstance(params_raw, dict):
        items = list(params_raw.items())
        for name, value in items:
            if not isinstance(name, str) or not name:
                _fail(f"{field}.parameters 键必须是非空字符串", field=field)
            if isinstance(value, dict):
                spec = copy.deepcopy(value)
            elif isinstance(value, str) or value is None:
                spec = {"kind": value or "unknown"}
            else:
                _fail(f"{field}.parameters.{name} 必须是对象/字符串",
                      field=field)
            spec.setdefault("name", name)
            params[name] = spec
    elif isinstance(params_raw, list):
        for index, item in enumerate(params_raw):
            if isinstance(item, str):
                params[item] = {"name": item, "kind": "unknown"}
            elif isinstance(item, dict):
                name = item.get("name")
                if not isinstance(name, str) or not name:
                    _fail(f"{field}.parameters[{index}] 缺少字符串 name",
                          field=field)
                params[name] = copy.deepcopy(item)
            else:
                _fail(f"{field}.parameters[{index}] 必须是对象或字符串",
                      field=field)
    elif params_raw is None:
        params = {}
    else:
        _fail(f"{field}.parameters 必须是列表/映射或省略", field=field)
    normalized_params = {}
    for name, spec in sorted(params.items()):
        targets = spec.get("targets")
        if targets is None and spec.get("target") is not None:
            targets = spec.get("target")
        if targets is None and spec.get("location") is not None:
            targets = spec.get("location")
        if isinstance(targets, str):
            targets = [targets]
        if targets is None:
            targets = _derive_targets_from_name(name)
        if not isinstance(targets, list) or not all(
                isinstance(item, str) and item for item in targets):
            _fail(f"{field}.parameters.{name}.targets 必须是字符串列表",
                  field=field)
        required = spec.get("required", True)
        if not isinstance(required, bool):
            _fail(f"{field}.parameters.{name}.required 必须是布尔",
                  field=field)
        migrates = spec.get("migrates_from", spec.get("replaces"))
        if migrates is None:
            migrates = []
        elif isinstance(migrates, str):
            migrates = [migrates]
        elif not isinstance(migrates, list) or not all(
                isinstance(item, str) and item for item in migrates):
            _fail(f"{field}.parameters.{name}.migrates_from 必须是字符串"
                  "或字符串列表", field=field)
        payload = {
            "name": name,
            "kind": spec.get("kind") or "unknown",
            "required": required,
            "placeholder": spec.get("placeholder"),
            "targets": list(targets),
            "migrates_from": list(migrates),
        }
        if "default" in spec:
            payload["default"] = spec.get("default")
        if "constraints" in spec:
            payload["constraints"] = copy.deepcopy(spec.get("constraints"))
        normalized_params[name] = payload
    resources = {}
    res_raw = raw.get("resources")
    if res_raw is None:
        res_raw = raw.get("resource_refs")
    if isinstance(res_raw, list):
        for item in res_raw:
            if isinstance(item, str):
                resources[("resource", item)] = {"required": True}
            elif isinstance(item, dict):
                ident = item.get("id")
                if not isinstance(ident, str) or not ident:
                    continue
                kind = item.get("kind") or "resource"
                resources[(kind, ident)] = {
                    key: copy.deepcopy(value)
                    for key, value in item.items()
                    if key not in ("used_by", "references")
                }
    elif isinstance(res_raw, dict):
        for key in ("assets", "entries", "items"):
            if isinstance(res_raw.get(key), list):
                for ident in res_raw[key]:
                    if isinstance(ident, str):
                        resources[("resource", ident)] = {"required": True}
    elif res_raw is not None:
        _fail(f"{field}.resources 必须是列表/映射", field=field)
    return {
        "version": raw.get("version") or raw.get("label") or raw.get("name"),
        "parameters": normalized_params,
        "resources": resources,
    }


def _project_node_info_map(project, merged):
    raw = merged["raw"]
    nodes = {}
    for table in ("rooms", "npcs", "doors"):
        for ident in sorted(raw.get(table) or {}):
            ref = f"{table}.{ident}"
            value = raw[table][ident]
            normalized = _normalize_spec(value, table) \
                if table in ("npcs", "doors") else value
            source = merged["node_sources"].get((table, ident), {})
            nodes[ref] = {
                "ref": ref, "kind": table, "table": table, "id": ident,
                "file": source.get("file"), "line": source.get("line"),
                "current_version": _sha256_obj({
                    "table": table, "id": ident, "value": normalized,
                }),
            }
    for sid in sorted(key for key in (raw.get("states") or {})
                      if key not in storyline.V2_STATE_RESERVED_IDS):
        source = merged["node_sources"].get(("states", sid), {})
        nodes[f"states.{sid}"] = {
            "ref": f"states.{sid}", "kind": "states", "table": "states",
            "id": sid, "file": source.get("file"),
            "line": source.get("line"),
            "current_version": _sha256_obj({
                "table": "states", "id": sid, "value": raw["states"][sid],
            }),
        }
    manifest = project["manifest"]
    nodes["project"] = {
        "ref": "project", "kind": "project", "table": "project",
        "id": "project", "file": project["manifest_source"],
        "line": None,
        "current_version": _sha256_obj({
            "patch_id": manifest["patch_id"],
            "flag_id": manifest["flag_id"],
            "cjk": bool(manifest["cjk"]),
            "initial": manifest["initial"],
        }),
    }
    return nodes


def _resolve_target_node(target, nodes):
    if target in nodes:
        return target
    if target.startswith("project."):
        return "project"
    parts = target.split(".")
    if parts and parts[0] in ("rooms", "npcs", "doors", "states") \
            and len(parts) >= 2:
        candidate = f"{parts[0]}.{parts[1]}"
        if candidate in nodes:
            return candidate
    return None


def _op_template_version_impact(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    old_raw = req.get("old_template")
    if old_raw is None:
        old_raw = req.get("old")
    if old_raw is None:
        old_raw = req.get("old_version")
    new_raw = req.get("new_template")
    if new_raw is None:
        new_raw = req.get("new")
    if new_raw is None:
        new_raw = req.get("new_version")
    if old_raw is None or new_raw is None:
        _fail("template_version_impact 需要 old_template 与 new_template",
              field="old_template/new_template")
    old_tpl = _normalize_template_descriptor(old_raw, "old_template")
    new_tpl = _normalize_template_descriptor(new_raw, "new_template")
    nodes = _project_node_info_map(project, merged)
    accepted_input = _opt(req, "accepted_migrations")
    if accepted_input is not None:
        if not isinstance(accepted_input, list) or not all(
                isinstance(item, str) for item in accepted_input):
            _fail("accepted_migrations 必须是字符串列表",
                  field="accepted_migrations")
    accept_all = _opt(req, "accept_all")
    if accept_all is not None:
        accept_all = _require_bool(accept_all, "accept_all")
    else:
        accept_all = False

    old_params = old_tpl["parameters"]
    new_params = new_tpl["parameters"]
    added_names = sorted(set(new_params) - set(old_params))
    removed_names = sorted(set(old_params) - set(new_params))
    common_names = sorted(set(old_params) & set(new_params))

    # 识别参数重命名（新模板 migrates_from / replaces 指向旧参数）
    rename_pairs = {}
    for new_name in sorted(new_params):
        for old_name in new_params[new_name].get("migrates_from", []):
            if old_name in old_params and old_name not in new_params:
                rename_pairs[old_name] = new_name
    remaining_added = [name for name in added_names
                       if name not in rename_pairs.values()]
    remaining_removed = [name for name in removed_names
                         if name not in rename_pairs]
    changed_names = []
    changed_fields_map = {}
    for name in common_names:
        old_spec = {key: old_params[name].get(key)
                    for key in ("kind", "required", "placeholder",
                                "default", "constraints", "targets")}
        new_spec = {key: new_params[name].get(key)
                    for key in ("kind", "required", "placeholder",
                                "default", "constraints", "targets")}
        if _canonical_json(old_spec) != _canonical_json(new_spec):
            changed_names.append(name)
            fields = sorted(
                key for key in old_spec
                if _canonical_json(old_spec.get(key)) !=
                _canonical_json(new_spec.get(key)))
            changed_fields_map[name] = fields

    diagnostics = []
    affected = {}
    migration_specs = []

    def note_affected(node_ref, reason, parameter=None):
        entry = affected.setdefault(node_ref, {
            "reasons": set(), "parameters": set(),
        })
        entry["reasons"].add(reason)
        if parameter is not None:
            entry["parameters"].add(parameter)

    def add_target_migrations(kind, old_name, new_name, targets, action,
                              acceptable, auto, note, extra=None):
        for target in targets:
            node_ref = _resolve_target_node(target, nodes)
            if node_ref is None:
                diagnostics.append({
                    "code": "target_not_in_project",
                    "message": f"模板参数目标 {target!r} 在工程节点中不存在"
                               "（迁移预览跳过）",
                    "target": target, "parameter": new_name or old_name,
                })
                continue
            note_affected(node_ref, kind, new_name or old_name)
            spec = {
                "kind": kind,
                "node_ref": node_ref,
                "parameter": new_name or old_name,
                "from_parameter": old_name,
                "to_parameter": new_name,
                "action": action,
                "acceptable": acceptable,
                "auto": auto,
                "note": note,
            }
            if extra:
                spec.update(extra)
            migration_specs.append(spec)

    for old_name, new_name in sorted(rename_pairs.items()):
        targets = sorted(set(old_params[old_name]["targets"])
                         | set(new_params[new_name]["targets"]))
        add_target_migrations(
            "parameter_renamed", old_name, new_name, targets,
            "rename_parameter", True, True,
            f"旧参数 {old_name!r} 重命名为 {new_name!r}，可按映射迁移")
    for name in remaining_removed:
        add_target_migrations(
            "parameter_removed", name, None, old_params[name]["targets"],
            "drop_or_keep_manual", False, False,
            f"新模板移除参数 {name!r}：需人工确认保留本地值或删除")
    for name in remaining_added:
        spec = new_params[name]
        if spec["required"]:
            add_target_migrations(
                "parameter_added", None, name, spec["targets"],
                "provide_value", True, False,
                f"新模板新增必填参数 {name!r}：需提供值")
        else:
            add_target_migrations(
                "parameter_added_optional", None, name,
                spec["targets"], "review_optional", True, False,
                f"新模板新增可选参数 {name!r}：可审阅补值")
    for name in changed_names:
        fields = changed_fields_map.get(name, [])
        targets = sorted(set(old_params[name]["targets"])
                         | set(new_params[name]["targets"]))
        add_target_migrations(
            "parameter_changed", name, name, targets,
            "review_parameter_change", True, False,
            f"参数 {name!r} 变更字段 {fields}：需审阅并迁移取值",
            extra={"changed_fields": fields})

    # 资源/依赖变化
    old_res = old_tpl["resources"]
    new_res = new_tpl["resources"]
    res_added = sorted(set(new_res) - set(old_res))
    res_removed = sorted(set(old_res) - set(new_res))
    res_changed = sorted(
        key for key in set(old_res) & set(new_res)
        if _canonical_json(old_res[key]) != _canonical_json(new_res[key]))
    resource_refs_list, resource_sources = _collect_resource_refs(
        project, merged["raw"])
    dependency_changes = {
        "added": [], "removed": [], "changed": [],
    }
    for state_kind, keys in (("added", res_added),
                             ("removed", res_removed),
                             ("changed", res_changed)):
        for key in keys:
            kind, ident = key
            refs = resource_sources.get((kind, ident), [])
            node_refs = []
            for item in refs:
                table, node_id = _ref_node_target(item["ref"])
                if table in ("rooms", "npcs") and node_id:
                    node_ref = f"{table}.{node_id}"
                    node_refs.append(node_ref)
                    note_affected(node_ref, f"dependency_{state_kind}")
            dependency_changes[state_kind].append({
                "kind": kind, "id": ident,
                "affected_nodes": sorted(set(node_refs)),
                **({"before": old_res[key], "after": new_res[key]}
                   if state_kind == "changed" else {}),
            })

    migration_specs.sort(key=lambda item: (
        item["kind"], item["node_ref"], item["parameter"] or "",
        item["from_parameter"] or "", item["action"]))
    migrations = []
    for index, spec in enumerate(migration_specs, 1):
        item = dict(spec)
        item["id"] = f"mig-{index:03d}"
        accepted = bool(accept_all)
        if accepted_input is not None and not accepted:
            accepted = (
                item["id"] in accepted_input
                or item["parameter"] in accepted_input
                or item["node_ref"] in accepted_input
                or item["from_parameter"] in accepted_input)
        item["accepted"] = accepted
        migrations.append(item)
    migration_ids_by_node = {}
    for item in migrations:
        migration_ids_by_node.setdefault(item["node_ref"], []).append(
            item["id"])

    affected_nodes = []
    for node_ref in sorted(affected):
        info = nodes.get(node_ref)
        if info is None:
            continue
        entry = affected[node_ref]
        affected_nodes.append({
            "ref": node_ref,
            "kind": info["kind"],
            "file": info["file"],
            "line": info["line"],
            "current_version": info["current_version"],
            "reasons": sorted(entry["reasons"]),
            "parameters": sorted(entry["parameters"]),
            "migrations": migration_ids_by_node.get(node_ref, []),
        })
    parameter_changes = {
        "added": remaining_added,
        "removed": remaining_removed,
        "renamed": [
            {"from": old_name, "to": new_name}
            for old_name, new_name in sorted(rename_pairs.items())
        ],
        "changed": [
            {"parameter": name, "fields": changed_fields_map[name]}
            for name in changed_names
        ],
        "unchanged": [
            name for name in common_names if name not in changed_fields_map
        ],
    }
    acceptable = [item for item in migrations if item["acceptable"]]
    accepted = [item for item in migrations if item["accepted"]]
    return {
        "schema": TEMPLATE_IMPACT_SCHEMA,
        "identity": {
            "patch_id": merged["raw"]["patch_id"],
            "defn_sha256": merged["defn_sha256"],
        },
        "template_versions": {
            "old": old_tpl.get("version"),
            "new": new_tpl.get("version"),
        },
        "parameter_changes": parameter_changes,
        "affected_nodes": affected_nodes,
        "migrations": migrations,
        "acceptable_migrations": acceptable,
        "accepted_migrations": accepted,
        "dependency_changes": dependency_changes,
        "diagnostics": diagnostics,
        "summary": {
            "parameters_added": len(remaining_added),
            "parameters_removed": len(remaining_removed),
            "parameters_renamed": len(rename_pairs),
            "parameters_changed": len(changed_names),
            "affected_nodes": len(affected_nodes),
            "migrations": len(migrations),
            "acceptable_migrations": len(acceptable),
            "accepted_migrations": len(accepted),
            "dependencies_added": len(res_added),
            "dependencies_removed": len(res_removed),
            "dependencies_changed": len(res_changed),
        },
    }


# ---------------------------------------------------------------------------
# ops: unused_assets
# ---------------------------------------------------------------------------

def _catalog_parse_entry(store, item, source):
    if isinstance(item, str):
        ident = item
        kind = None
    elif isinstance(item, dict):
        ident = item.get("id", item.get("asset_id", item.get("name")))
        kind = item.get("type", item.get("kind", item.get("category")))
    else:
        return
    if not isinstance(ident, str) or not ident:
        return
    entry = store.setdefault(ident, {
        "id": ident, "kind": None, "kinds": set(),
        "catalog_sources": set(),
    })
    if isinstance(kind, str) and kind:
        entry["kinds"].add(kind)
        if entry["kind"] is None:
            entry["kind"] = kind
    entry["catalog_sources"].add(source)


def _catalog_parse_value(store, value, source):
    if isinstance(value, list):
        for item in value:
            _catalog_parse_entry(store, item, source)
        return
    if isinstance(value, dict):
        schema = value.get("schema")
        if schema is not None and not isinstance(schema, str):
            return
        for key in ("assets", "entries", "items", "catalog"):
            if key in value and isinstance(value[key], (list, dict)):
                _catalog_parse_value(store, value[key], source)
                return
        if isinstance(value.get("asset_ids"), list):
            for item in value["asset_ids"]:
                _catalog_parse_entry(store, item, source)
            return
        for key, item in value.items():
            if key in ("schema", "lang", "language", "version", "name"):
                continue
            if isinstance(item, str):
                _catalog_parse_entry(store, key, source)
            elif isinstance(item, dict):
                merged = dict(item)
                merged.setdefault("id", key)
                _catalog_parse_entry(store, merged, source)
        return
    if isinstance(value, str):
        _catalog_parse_entry(store, value, source)


def _optional_asset_module_ids():
    """可选复用 deterline.assets 模块的静态导出（不存在则返回 None）。"""
    attrs = ("list_assets", "asset_ids", "ASSET_IDS", "CATALOG")
    if not any(hasattr(assets, attr) for attr in attrs):
        return None
    store = {}
    for attr in attrs:
        if not hasattr(assets, attr):
            continue
        value = getattr(assets, attr)
        if callable(value):
            value = value()
        _catalog_parse_value(store, value, f"module:deterline.assets.{attr}")
    return store or None


def _op_unused_assets(req):
    project = _load_project_request(req)
    merged = _merge_project(project)
    store = {}
    catalog_sources = []

    def add_catalog(value, source):
        before = len(store)
        _catalog_parse_value(store, value, source)
        if len(store) != before:
            catalog_sources.append({
                "source": source, "assets_added": len(store) - before,
                "asset_count": len(store),
            })

    for path in sorted(project["asset_docs"]):
        add_catalog(project["asset_docs"][path], path)
    manifest = project["manifest"]
    if manifest.get("inline_catalog") is not None:
        add_catalog(manifest["inline_catalog"], "manifest.assets")
    if manifest.get("inline_assets"):
        add_catalog(manifest["inline_assets"], "manifest.assets")
    asset_ids = _opt(req, "asset_ids")
    if asset_ids is not None:
        if not isinstance(asset_ids, list):
            _fail("asset_ids 必须是素材 ID/对象列表", field="asset_ids")
        add_catalog(asset_ids, "request.asset_ids")
    catalog_req = _opt(req, "catalog")
    if catalog_req is not None:
        if isinstance(catalog_req, str):
            catalog_req = _coerce_json(catalog_req, "catalog")
        add_catalog(catalog_req, "request.catalog")
    assets_req = _opt(req, "assets")
    if assets_req is not None:
        if isinstance(assets_req, str):
            assets_req = _coerce_json(assets_req, "assets")
        add_catalog(assets_req, "request.assets")
    if not store:
        module_store = _optional_asset_module_ids()
        if module_store:
            for ident, entry in module_store.items():
                target = store.setdefault(ident, {
                    "id": ident, "kind": None, "kinds": set(),
                    "catalog_sources": set(),
                })
                target["kinds"].update(entry.get("kinds", set()))
                target["kind"] = target["kind"] or entry.get("kind")
                target["catalog_sources"].update(
                    entry.get("catalog_sources", set()))
            catalog_sources.append({
                "source": "module:deterline.assets", "asset_count": len(store),
            })

    refs, sources = _collect_resource_refs(project, merged["raw"])
    referenced_ids = {item["id"] for item in refs}
    referenced = []
    unused = []
    missing = []
    for ident in sorted(store):
        entry = store[ident]
        item_refs = [
            {"kind": ref["kind"], "ref": ref["ref"],
             "file": ref["file"], "line": ref["line"],
             "field": ref["field"]}
            for ref in refs if ref["id"] == ident
        ]
        record = {
            "id": ident,
            "kind": entry["kind"],
            "kinds": sorted(entry["kinds"]),
            "catalog_sources": sorted(entry["catalog_sources"]),
            "referenced_by": item_refs,
        }
        if item_refs:
            referenced.append(record)
        else:
            unused.append(record)
    for ident in sorted(referenced_ids - set(store)):
        missing.append({
            "id": ident,
            "referenced_by": [
                {"kind": ref["kind"], "ref": ref["ref"],
                 "file": ref["file"], "line": ref["line"],
                 "field": ref["field"]}
                for ref in refs if ref["id"] == ident
            ],
            "message": "工程引用了素材目录中不存在的资源 ID",
        })
    warnings = []
    if not store:
        warnings.append({
            "code": "empty_catalog",
            "message": "素材目录为空（未提供 assets/catalog.json、asset_ids "
                       "或可复用 assets 模块）",
        })
    return {
        "schema": UNUSED_ASSETS_SCHEMA,
        "patch_id": merged["raw"]["patch_id"],
        "read_only": True,
        "catalog_sources": catalog_sources,
        "asset_count": len(store),
        "referenced_assets": referenced,
        "unused_assets": unused,
        "unused_ids": [item["id"] for item in unused],
        "unused": unused,
        "referenced": referenced,
        "missing_from_catalog": missing,
        "warnings": warnings,
        "summary": {
            "catalog_total": len(store),
            "referenced": len(referenced),
            "unused": len(unused),
            "missing_from_catalog": len(missing),
            "resource_refs": len(refs),
        },
    }


# ---------------------------------------------------------------------------
# ops: chapter_import_drill
# ---------------------------------------------------------------------------

def _project_manifest_payload(project, chapters, texts):
    manifest = project["manifest"]
    payload = {
        "schema": PROJECT_SCHEMA,
        "patch_id": manifest["patch_id"],
        "cjk": bool(manifest["cjk"]),
        "chapters": [{"id": ident, "file": path}
                     for ident, path in chapters],
    }
    if manifest.get("flag_id") is not None:
        payload["flag_id"] = manifest["flag_id"]
    if manifest.get("initial") is not None:
        payload["initial"] = manifest["initial"]
    if texts:
        payload["texts"] = [{"lang": lang, "file": path}
                            for lang, path in texts]
    if manifest["assets"]:
        payload["assets"] = (manifest["assets"][0]
                             if len(manifest["assets"]) == 1
                             else list(manifest["assets"]))
    elif manifest.get("inline_catalog") is not None:
        payload["assets"] = copy.deepcopy(manifest["inline_catalog"])
    elif manifest.get("inline_assets"):
        payload["assets"] = list(manifest["inline_assets"])
    if manifest["actions"]:
        payload["actions"] = list(manifest["actions"])
    return payload


def _issues_from_exception(exc):
    issues = getattr(exc, "issues", None)
    if issues:
        return copy.deepcopy(list(issues))
    return [{
        "code": getattr(exc, "code", "error") or "error",
        "file": None, "line": None,
        "field": getattr(exc, "field", None), "message": str(exc),
    }]


def _view_summary(view):
    snapshot = view.get("snapshot") or {}
    texts = snapshot.get("texts") if isinstance(snapshot, dict) else None
    return {
        "kind": view["kind"],
        "patch_id": view["patch_id"],
        "defn_sha256": view["defn_sha256"],
        "doc_sha256": view["doc_sha256"],
        "snapshot_sha256": view["snapshot_sha256"],
        "chapters": list(view["chapter_order"]),
        "text_languages": sorted(texts) if isinstance(texts, dict) else [],
    }


def _compact_diff(diff_result):
    return {
        "mode": diff_result["mode"],
        "base": diff_result["base"],
        "target": diff_result["target"],
        "summary": diff_result["summary"],
        "metadata_changes": diff_result["metadata_changes"],
        "chapters": diff_result["chapters"],
        "nodes": diff_result["nodes"],
        "order": diff_result["order"],
        "texts": diff_result["texts"],
        "references": diff_result["references"],
    }


# ---------------------------------------------------------------------------
# ops: build_from_three_inputs
# ---------------------------------------------------------------------------

def _flatten_generic_map(mapping, parts, out):
    if not isinstance(mapping, dict):
        _fail("lang 文本条目必须是映射")
    for key, value in mapping.items():
        if not isinstance(key, str) or not key:
            _fail("lang 文本条目键必须是非空字符串")
        child_parts = list(parts) + [key]
        if isinstance(value, str):
            out[".".join(child_parts)] = value
        elif isinstance(value, dict):
            _flatten_generic_map(value, child_parts, out)
        else:
            _fail(f"lang 文本条目 {'.'.join(child_parts)!r} 必须是字符串")


def _normalize_lang_ref(ref):
    parts = ref.split(".")
    if parts and parts[0] == "npcs":
        parts = parts[1:]
    if len(parts) >= 2 and parts[-1] in TEXT_FIELDS:
        return ".".join(parts)
    return None


def _lang_entries_from_container(container, path):
    flat = {}
    if isinstance(container, list):
        for index, item in enumerate(container):
            if not isinstance(item, dict):
                _fail(f"{path}: lang 列表项必须是对象")
            ref = item.get("ref", item.get("id", item.get("key")))
            value = item.get("text", item.get("value"))
            if not isinstance(ref, str) or not ref:
                _fail(f"{path}: lang 条目缺少 ref/id/key")
            if not isinstance(value, str):
                _fail(f"{path}: lang 条目 {ref!r} 必须是字符串")
            flat[ref] = value
    elif isinstance(container, dict):
        if "entries" in container and isinstance(container.get("entries"),
                                                (dict, list)) \
                and set(container) <= {"schema", "lang", "entries"}:
            return _lang_entries_from_container(
                container["entries"], path + ".entries")
        if "texts" in container and isinstance(container.get("texts"),
                                               (dict, list)) \
                and set(container) <= {"schema", "lang", "texts",
                                       "default_lang"}:
            return _lang_entries_from_container(
                container["texts"], path + ".texts")
        _flatten_generic_map(container, (), flat)
    else:
        _fail(f"{path}: lang 条目必须是映射或列表")
    return flat


def _normalize_lang_input(raw, default_primary=None, known_role_ids=None):
    raw = _coerce_json(raw, "lang")
    if not isinstance(raw, dict):
        _fail("字段 lang 必须是映射", field="lang")
    if raw.get("schema") is not None and raw.get("schema") != LANG_SCHEMA:
        _fail(f"lang.schema 必须是 {LANG_SCHEMA}（收到 {raw.get('schema')!r}）",
              field="lang.schema")
    default_code = raw.get("default_lang") or raw.get("default") \
        or raw.get("primary")
    raw_langs = None
    for key in ("languages", "langs", "locales"):
        if isinstance(raw.get(key), dict):
            raw_langs = raw[key]
            break
    if raw_langs is None:
        if isinstance(raw.get("lang"), str) \
                and ("entries" in raw or "texts" in raw):
            code = raw["lang"]
            raw_langs = {code: raw.get("entries", raw.get("texts"))}
        elif "entries" in raw and isinstance(raw.get("entries"),
                                             (dict, list)):
            code = default_code if isinstance(default_code, str) else "default"
            raw_langs = {code: raw["entries"]}
        elif "texts" in raw and isinstance(raw.get("texts"), dict) \
                and set(raw.get("texts")) - {"schema", "lang", "entries"}:
            code = default_code if isinstance(default_code, str) \
                else (raw.get("lang") if isinstance(raw.get("lang"), str)
                      else "default")
            raw_langs = {code: raw["texts"]}
        else:
            meta = {"schema", "lang", "default_lang", "default", "primary",
                    "languages", "langs", "locales", "texts", "entries"}
            filtered = {key: value for key, value in raw.items()
                        if key not in meta}
            if not filtered:
                _fail("lang 输入为空：缺少语种数据", field="lang")
            role_keys = set(known_role_ids or ())
            looks_like_role_map = (
                bool(role_keys)
                and all(isinstance(value, dict)
                        for value in filtered.values())
                and bool(set(filtered) & role_keys)
                and all(code in role_keys for code in filtered))
            if all(isinstance(value, dict) for value in filtered.values()) \
                    and all(TEXT_LANG_RE.fullmatch(key)
                            for key in filtered) and not looks_like_role_map:
                raw_langs = filtered
            else:
                code = default_code if isinstance(default_code, str) \
                    else (raw.get("lang")
                          if isinstance(raw.get("lang"), str) else "default")
                raw_langs = {code: filtered}
    langs = {}
    extra = []
    for code, container in raw_langs.items():
        if not isinstance(code, str) or not TEXT_LANG_RE.fullmatch(code):
            _fail(f"lang 语种代码不合法 {code!r}"
                  f"（须匹配 {TEXT_LANG_RE.pattern}）", field="lang")
        flat = _lang_entries_from_container(
            container, f"lang.{code}")
        normalized = {}
        for ref, value in flat.items():
            norm_ref = _normalize_lang_ref(ref)
            if norm_ref is None:
                extra.append({"lang": code, "ref": ref,
                              "reason": "无法映射到 npc.prompt/yes_text/no_text"})
                continue
            if norm_ref in normalized:
                _fail(f"lang.{code}: 重复文本条目 {norm_ref!r}",
                      field="lang")
            normalized[norm_ref] = value
        langs[code] = normalized
    if not langs:
        _fail("lang 输入没有解析到任何语种", field="lang")
    primary = default_code
    if not isinstance(primary, str) or not primary:
        # 缺省主语言按语种代码字典序（与输入映射键序/canonical 重排无关）
        primary = sorted(langs)[0]
    if primary not in langs:
        _fail(f"primary_lang/default_lang={primary!r} 不在 lang 语种 "
              f"{sorted(langs)} 中", field="lang")
    return langs, primary, extra


def _normalize_roles_input(raw):
    raw = _coerce_json(raw, "roles")
    if isinstance(raw, dict):
        if raw.get("schema") is not None \
                and raw.get("schema") != ROLES_SCHEMA:
            _fail(f"roles.schema 必须是 {ROLES_SCHEMA}"
                  f"（收到 {raw.get('schema')!r}）", field="roles.schema")
        if "roles" in raw and isinstance(raw["roles"], (list, dict)):
            body = raw["roles"]
        elif "npcs" in raw and isinstance(raw["npcs"], (list, dict)):
            body = raw["npcs"]
        else:
            body = {key: value for key, value in raw.items()
                    if key != "schema"}
    elif isinstance(raw, list):
        body = raw
    else:
        _fail("字段 roles 必须是列表或映射", field="roles")
    entries = []
    if isinstance(body, list):
        for index, item in enumerate(body):
            if not isinstance(item, dict):
                _fail(f"roles[{index}] 必须是对象", field="roles")
            entries.append((item.get("id"), item))
    elif isinstance(body, dict):
        # 映射形态按 ID 字典序归一化，自动执行序不依赖 JSON 键序
        for ident, spec in sorted(body.items()):
            if not isinstance(spec, dict):
                _fail(f"roles.{ident} 必须是对象", field="roles")
            merged = dict(spec)
            merged.setdefault("id", ident)
            entries.append((merged.get("id"), merged))
    else:
        _fail("字段 roles 内容必须是列表或映射", field="roles")
    allowed = {"id", "room", "object", "x", "y", "range", "once",
               "text_id", "prompt", "yes_text", "no_text",
               "role", "title", "description"}
    roles = []
    seen = set()
    for index, (rid, item) in enumerate(entries):
        unknown = sorted(set(item) - allowed)
        if unknown:
            _fail(f"roles[{index}] 未知字段 {unknown}（允许: "
                  f"{sorted(allowed)}）", field="roles")
        if not isinstance(rid, str) or not NODE_ID_RE.fullmatch(rid) \
                or "__" in rid:
            _fail(f"role id 必须是标识符且不含 '__'（收到 {rid!r}）",
                  field="roles")
        if rid in seen:
            _fail(f"role id 重复: {rid!r}", field="roles")
        seen.add(rid)
        room = item.get("room")
        if not isinstance(room, str) or not room:
            _fail(f"roles.{rid}.room 必须是非空字符串（route rooms 别名）",
                  field=f"roles.{rid}.room")
        obj = item.get("object", "obj_npc_marker")
        if not isinstance(obj, str) or not obj:
            _fail(f"roles.{rid}.object 必须是非空字符串",
                  field=f"roles.{rid}.object")
        for key in ("x", "y"):
            if key not in item or not isinstance(item[key], int) \
                    or isinstance(item[key], bool):
                _fail(f"roles.{rid}.{key} 必须是整数",
                      field=f"roles.{rid}.{key}")
        rng = item.get("range", 60)
        if not isinstance(rng, int) or isinstance(rng, bool) or rng <= 0:
            _fail(f"roles.{rid}.range 必须是正整数",
                  field=f"roles.{rid}.range")
        once = item.get("once", True)
        if not isinstance(once, bool):
            _fail(f"roles.{rid}.once 必须是布尔",
                  field=f"roles.{rid}.once")
        text_id = item.get("text_id", rid)
        if not isinstance(text_id, str) or not text_id:
            _fail(f"roles.{rid}.text_id 必须是非空字符串",
                  field=f"roles.{rid}.text_id")
        for key in ("role", "title", "description"):
            if key in item and not isinstance(item[key], str):
                _fail(f"roles.{rid}.{key} 必须是字符串",
                      field=f"roles.{rid}.{key}")
        roles.append({
            "id": rid, "room": room, "object": obj,
            "x": item["x"], "y": item["y"], "range": rng, "once": once,
            "text_id": text_id,
            **{key: item[key] for key in ("prompt", "yes_text", "no_text")
               if key in item},
        })
    if not roles:
        _fail("roles 不得为空（至少需要一个角色）", field="roles")
    return roles


def _normalize_route_input(req, roles):
    route = _coerce_json(req.get("route"), "route")
    if not isinstance(route, dict):
        _fail("字段 route 必须是映射", field="route")
    if route.get("schema") is not None \
            and route.get("schema") != ROUTE_SCHEMA:
        _fail(f"route.schema 必须是 {ROUTE_SCHEMA}"
              f"（收到 {route.get('schema')!r}）", field="route.schema")
    allowed = {"schema", "patch_id", "flag_id", "cjk", "initial",
               "rooms", "doors", "order", "states", "chapter_id"}
    unknown = sorted(set(route) - allowed)
    if unknown:
        _fail(f"route 未知字段 {unknown}（允许: {sorted(allowed)}）",
              field="route")
    patch_id = route.get("patch_id") or _opt(req, "patch_id")
    if not isinstance(patch_id, str) or not storyline.PATCH_ID_RE.fullmatch(
            patch_id):
        _fail(f"route.patch_id 缺失或不合法（须匹配 "
              f"{storyline.PATCH_ID_RE.pattern}）", field="route.patch_id")
    flag_id = route.get("flag_id", _opt(req, "flag_id"))
    if flag_id is not None and (
            not isinstance(flag_id, int) or isinstance(flag_id, bool)):
        _fail("route.flag_id 必须是整数或省略", field="route.flag_id")
    cjk = route.get("cjk")
    if cjk is not None and not isinstance(cjk, bool):
        _fail("route.cjk 必须是布尔或省略", field="route.cjk")
    rooms_raw = route.get("rooms")
    rooms = {}
    if isinstance(rooms_raw, dict):
        for alias, name in rooms_raw.items():
            rooms[alias] = name
    elif isinstance(rooms_raw, list):
        for index, item in enumerate(rooms_raw):
            if not isinstance(item, dict):
                _fail(f"route.rooms[{index}] 必须是对象", field="route.rooms")
            unknown_room = sorted(
                set(item) - {"id", "alias", "name", "room"})
            if unknown_room:
                _fail(f"route.rooms[{index}] 未知字段 {unknown_room}",
                      field="route.rooms")
            alias = item.get("id", item.get("alias"))
            name = item.get("name", item.get("room"))
            if not isinstance(alias, str) or not alias \
                    or not isinstance(name, str) or not name:
                _fail(f"route.rooms[{index}] 需要 id/alias 与 name/room",
                      field="route.rooms")
            if alias in rooms:
                _fail(f"route.rooms 重复别名 {alias!r}", field="route.rooms")
            rooms[alias] = name
    else:
        _fail("route.rooms 必须是非空映射或房间对象列表", field="route.rooms")
    if not rooms:
        _fail("route.rooms 不得为空", field="route.rooms")
    doors_raw = route.get("doors")
    doors = {}
    if doors_raw is None:
        doors = {}
    elif isinstance(doors_raw, dict):
        # 映射形态按 door id 字典序归一化，自动执行序不依赖 JSON 键序
        for did, spec in sorted(doors_raw.items()):
            if not isinstance(spec, dict):
                _fail(f"route.doors.{did} 必须是对象", field="route.doors")
            unknown_door = sorted(
                set(spec) - {"from", "to", "x", "y", "spawn_x", "spawn_y"})
            if unknown_door:
                _fail(f"route.doors.{did} 未知字段 {unknown_door}",
                      field="route.doors")
            doors[did] = copy.deepcopy(spec)
    elif isinstance(doors_raw, list):
        for index, item in enumerate(doors_raw):
            if not isinstance(item, dict):
                _fail(f"route.doors[{index}] 必须是对象", field="route.doors")
            did = item.get("id")
            if not isinstance(did, str) or not did:
                _fail(f"route.doors[{index}] 缺少 id", field="route.doors")
            unknown_door = sorted(
                set(item) - {"id", "from", "to", "x", "y",
                             "spawn_x", "spawn_y"})
            if unknown_door:
                _fail(f"route.doors[{index}] 未知字段 {unknown_door}",
                      field="route.doors")
            if did in doors:
                _fail(f"route.doors 重复 id {did!r}", field="route.doors")
            doors[did] = {key: copy.deepcopy(item[key])
                          for key in ("from", "to", "x", "y",
                                      "spawn_x", "spawn_y") if key in item}
    else:
        _fail("route.doors 必须是映射/列表或省略", field="route.doors")
    for did, spec in doors.items():
        if not isinstance(did, str) or not NODE_ID_RE.fullmatch(did) \
                or "__" in did:
            _fail(f"route.doors id 不合法 {did!r}", field="route.doors")
        missing = sorted({"from", "to", "x", "y", "spawn_x", "spawn_y"}
                         - set(spec))
        if missing:
            _fail(f"route.doors.{did} 缺少字段 {missing}",
                  field=f"route.doors.{did}")
        for key in ("from", "to"):
            if not isinstance(spec[key], str) or not spec[key]:
                _fail(f"route.doors.{did}.{key} 必须是非空字符串",
                      field=f"route.doors.{did}.{key}")
        for key in ("x", "y", "spawn_x", "spawn_y"):
            if not isinstance(spec[key], int) or isinstance(spec[key], bool):
                _fail(f"route.doors.{did}.{key} 必须是整数",
                      field=f"route.doors.{did}.{key}")
    order_raw = route.get("order")
    if order_raw is not None:
        if not isinstance(order_raw, list) or not all(
                isinstance(item, str) and item for item in order_raw):
            _fail("route.order 必须是 \"<kind>:<id>\" 字符串列表",
                  field="route.order")
        order = list(order_raw)
        order_auto = False
    else:
        order = [f"npc:{role['id']}" for role in roles]
        order_auto = True
    states_raw = route.get("states")
    if states_raw is not None and not isinstance(states_raw, dict):
        _fail("route.states 必须是映射或省略", field="route.states")
    states = copy.deepcopy(states_raw) if states_raw is not None else None
    initial = route.get("initial")
    if initial is not None:
        if not isinstance(initial, str) or not NODE_ID_RE.fullmatch(initial):
            _fail(f"route.initial 不合法 {initial!r}", field="route.initial")
        if states is None:
            _fail("route.initial 需要同时提供 route.states", field="route.initial")
        if "initial" in states and states.get("initial") not in (None, initial):
            _fail(f"route.initial={initial!r} 与 route.states.initial="
                  f"{states.get('initial')!r} 冲突", field="route.initial")
        states["initial"] = initial
    chapter_id = route.get("chapter_id", "main")
    if not isinstance(chapter_id, str) or not CHAPTER_ID_RE.fullmatch(
            chapter_id):
        _fail(f"route.chapter_id 不合法 {chapter_id!r}",
              field="route.chapter_id")
    return {
        "patch_id": patch_id, "flag_id": flag_id, "cjk": cjk,
        "rooms": rooms, "doors": doors, "order": order,
        "order_auto": order_auto, "states": states,
        "chapter_id": chapter_id,
    }


def _substitute_template_value(value, token_map, exact_kinds):
    if isinstance(value, dict):
        return {
            _substitute_template_value(key, token_map, exact_kinds):
            _substitute_template_value(child, token_map, exact_kinds)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_substitute_template_value(item, token_map, exact_kinds)
                for item in value]
    if isinstance(value, str):
        if value in token_map:
            replacement = token_map[value]
            if value in exact_kinds:
                return replacement
            return replacement if not isinstance(replacement, bool) \
                else str(replacement)
        for token in sorted(token_map, key=len, reverse=True):
            if token in value:
                replacement = token_map[token]
                text = (str(replacement) if not isinstance(replacement, bool)
                        else ("true" if replacement else "false"))
                value = value.replace(token, text)
        return value
    return value


def _build_from_template_inverse(req):
    raw_template = req.get("template")
    template_files = req.get("template_project_files")
    params_raw = req.get("template_parameters")
    if template_files is None and isinstance(raw_template, dict):
        template_files = raw_template.get("template_project_files")
        if params_raw is None:
            params_raw = raw_template.get("parameters")
    if not isinstance(template_files, dict) or not template_files:
        _fail("template_project_files 必须是非空路径→文本映射",
              field="template_project_files")
    values = _opt(req, "parameter_values")
    if values is None:
        values = _opt(req, "parameters")
    if not isinstance(values, dict):
        _fail("模板逆向构建需要 parameter_values 映射（参数名/占位符→值）",
              field="parameter_values")
    if params_raw is None:
        _fail("模板逆向构建需要 template_parameters（含 parameters 列表）",
              field="template_parameters")
    if isinstance(params_raw, list):
        entries = params_raw
    elif isinstance(params_raw, dict):
        entries = []
        for name, item in params_raw.items():
            if isinstance(item, dict):
                merged = dict(item)
                merged.setdefault("name", name)
                entries.append(merged)
            else:
                entries.append({"name": name, "kind": item})
    else:
        _fail("template_parameters 必须是参数列表/映射",
              field="template_parameters")
    token_map = {}
    exact_kinds = {}
    substituted = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            _fail(f"template parameters[{index}] 必须是对象",
                  field="template_parameters")
        name = entry.get("name")
        placeholder = entry.get("placeholder")
        if not isinstance(name, str) or not name \
                or not isinstance(placeholder, str) or not placeholder:
            _fail(f"template parameters[{index}] 需要 name 与 placeholder",
                  field="template_parameters")
        kind = entry.get("kind") or "unknown"
        required = entry.get("required", True)
        if name in values:
            provided = values[name]
        elif placeholder in values:
            provided = values[placeholder]
        elif required:
            _fail(f"模板逆向构建缺少必需参数 {name!r}"
                  f"（占位符 {placeholder!r}）", field="parameter_values")
        else:
            continue
        if kind == "flag_id":
            if not isinstance(provided, int) or isinstance(provided, bool):
                _fail(f"参数 {name!r}（flag_id）必须是整数",
                      field="parameter_values")
            token_map[placeholder] = provided
        elif kind in ("cjk",):
            _fail(f"参数 {name!r} 的 cjk 类型不支持模板替换"
                  "（cjk 为布尔字段，不属于文本占位参数）")
        else:
            if isinstance(provided, (dict, list)):
                _fail(f"参数 {name!r} 必须是标量值",
                      field="parameter_values")
            token_map[placeholder] = str(provided)
        exact_kinds[placeholder] = (kind == "flag_id")
        substituted.append({
            "name": name, "kind": kind, "placeholder": placeholder,
        })
    if not token_map:
        _fail("template parameter_values 未提供任何可替换参数值",
              field="parameter_values")

    files_new = {}
    for path, text in sorted(template_files.items()):
        if not isinstance(text, str):
            _fail(f"template_project_files[{path}] 必须是文本", field="template_project_files")
        if path == "project.json":
            doc = _strict_json_loads(text, "template project.json")
            doc = _substitute_template_value(doc, token_map, exact_kinds)
            files_new[path] = _dump_json_doc(doc)
        elif path.endswith(".json"):
            doc = _strict_json_loads(text, f"template {path}")
            doc = _substitute_template_value(doc, token_map, exact_kinds)
            files_new[path] = _dump_json_doc(doc)
        elif path.endswith((".yaml", ".yml")):
            try:
                doc = yaml_min.parse(text)
            except ValueError as exc:
                _fail(f"template {path}: YAML 解析失败: {exc}")
            doc = _substitute_template_value(doc, token_map, exact_kinds)
            files_new[path] = _dump_yaml_doc(doc)
        else:
            files_new[path] = _substitute_template_value(
                text, token_map, exact_kinds)
    if "project.json" not in files_new:
        _fail("template_project_files 缺少 project.json",
              field="template_project_files")
    try:
        project = _load_project_raw(files_new, None,
                                    label="template_inverse")
        merged = _merge_project(project)
    except errors.ValidationError as exc:
        issues = _issues_from_exception(exc)
        _fail(f"模板逆向构建校验失败: {exc}",
              code="template_inverse_invalid", issues=issues)
    return {
        "schema": THREE_INPUTS_SCHEMA,
        "mode": "template_inverse",
        "patch_id": merged["raw"]["patch_id"],
        "project_files": files_new,
        "manifest": json.loads(files_new["project.json"]),
        "merged_defn_text": merged["text"],
        "defn_sha256": merged["defn_sha256"],
        "snapshot_sha256": _project_snapshot_sha(project),
        "substituted_parameters": substituted,
        "diagnostics": [],
        "consistency": {
            "ok": True, "errors": [], "warnings": [],
            "counts": _project_counts(project, merged),
        },
        "summary": {
            "mode": "template_inverse",
            "parameters_substituted": len(substituted),
        },
    }


def _op_build_from_three_inputs(req):
    if (_opt(req, "template_project_files") is not None
            or isinstance(req.get("template"), dict)) \
            and (_opt(req, "parameter_values") is not None
                 or _opt(req, "parameters") is not None) \
            and _opt(req, "roles") is None and _opt(req, "route") is None \
            and _opt(req, "lang") is None:
        return _build_from_template_inverse(req)
    roles_raw = _require(req, "roles")
    route_raw = _require(req, "route")
    lang_raw = _require(req, "lang")
    roles = _normalize_roles_input(roles_raw)
    route_norm = _normalize_route_input(req, roles)
    langs, primary, extra_lang = _normalize_lang_input(
        lang_raw, None, [role["id"] for role in roles])
    explicit_primary = _opt(req, "primary_lang") or _opt(req, "lang_code")
    if explicit_primary is not None:
        if not isinstance(explicit_primary, str) or explicit_primary not in langs:
            _fail(f"primary_lang/lang_code={explicit_primary!r} 不在 lang "
                  f"语种 {sorted(langs)} 中", field="primary_lang")
        primary = explicit_primary

    diagnostics = []
    error_diags = []

    def diag(severity, code, message, field=None, **extra):
        item = {"severity": severity, "code": code, "message": message,
                "field": field}
        item.update(extra)
        diagnostics.append(item)
        if severity == "error":
            error_diags.append(item)

    for item in extra_lang:
        diag("warning", "extra_lang_entry",
             f"语种 {item['lang']} 条目 {item['ref']!r} 未映射到 NPC 文本字段"
             f"（{item['reason']}）；已忽略", field=f"lang.{item['lang']}")

    primary_map = langs[primary]
    npcs = {}
    for role in roles:
        rid = role["id"]
        tkey = role["text_id"]
        resolved = {}
        for field_name in TEXT_FIELDS:
            lang_key = f"{tkey}.{field_name}"
            lang_value = primary_map.get(lang_key)
            inline_value = role.get(field_name)
            if lang_value is not None and inline_value is not None \
                    and lang_value != inline_value:
                diag(
                    "warning", "inline_text_overridden",
                    f"角色 {rid}.{field_name} 的 inline 文本与主语言 {primary} "
                    f"译文不同，采用 lang 数据",
                    field=f"roles.{rid}.{field_name}")
            value = lang_value if lang_value is not None else inline_value
            if value is not None:
                if not isinstance(value, str):
                    _fail(f"角色 {rid}.{field_name} 文本必须是字符串",
                          field=f"roles.{rid}.{field_name}")
                resolved[field_name] = value
        prompt = resolved.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            diag("error", "missing_text",
                 f"角色 {rid} 缺少主语言 {primary} 的 prompt 文本",
                 field=f"roles.{rid}.prompt")
            continue
        spec = {
            "room": role["room"], "object": role["object"],
            "x": role["x"], "y": role["y"], "range": role["range"],
            "prompt": prompt,
        }
        if "\\C" in prompt:
            for branch in ("yes_text", "no_text"):
                value = resolved.get(branch)
                if not isinstance(value, str) or not value:
                    diag(
                        "error", "missing_branch_text",
                        f"角色 {rid} 的 prompt 含 \\C，但缺少 {branch} 文本",
                        field=f"roles.{rid}.{branch}")
                else:
                    spec[branch] = value
        else:
            for branch in ("yes_text", "no_text"):
                if resolved.get(branch) is not None:
                    diag("warning", "branch_text_without_choice",
                         f"角色 {rid} 的 prompt 不含 \\C，忽略 {branch} 文本",
                         field=f"roles.{rid}.{branch}")
        spec["once"] = role["once"]
        npcs[rid] = spec
    if error_diags:
        _fail(f"三输入适配一致性检查失败（{len(error_diags)} 项）: "
              + "; ".join(item["message"] for item in error_diags[:4]),
              code="three_inputs_inconsistent", issues=diagnostics)
    order = route_norm["order"]
    if route_norm["order_auto"]:
        order = [f"npc:{role['id']}" for role in roles] + \
                [f"door:{did}" for did in route_norm["doors"]]
        diag("info", "order_auto_generated",
             "route.order 未提供：按 roles 顺序 + doors 顺序自动生成执行序",
             field="route.order")
    chapter_doc = {
        "rooms": {alias: route_norm["rooms"][alias]
                  for alias in route_norm["rooms"]},
        "npcs": npcs,
    }
    if route_norm["doors"]:
        chapter_doc["doors"] = route_norm["doors"]
    chapter_doc["order"] = order
    if route_norm["states"] is not None:
        chapter_doc["states"] = route_norm["states"]

    cjk = route_norm["cjk"]
    if cjk is None:
        cjk_raw = _opt(req, "cjk")
        if cjk_raw is not None:
            cjk = _require_bool(cjk_raw, "cjk")
        else:
            cjk = any(
                not value.isascii()
                for entries in langs.values()
                for value in entries.values())
    flag_id = route_norm["flag_id"]
    if flag_id is None and _opt(req, "flag_id") is not None:
        flag_id = _require_int(req["flag_id"], "flag_id")
    chapter_id = route_norm["chapter_id"]

    # 其他语种缺译提示（以主语言字段集合为基准）
    role_keys = [f"{role['text_id']}.{field_name}"
                 for role in roles for field_name in TEXT_FIELDS
                 if f"{role['text_id']}.{field_name}" in primary_map]
    for code in sorted(langs):
        if code == primary:
            continue
        missing = [key for key in role_keys if key not in langs[code]]
        if missing:
            diag("warning", "partial_translation",
                 f"语种 {code} 缺少主语言字段 {missing}",
                 field=f"lang.{code}", language=code, missing=missing)

    files = {}
    for code in sorted(langs):
        entries = {}
        for role in roles:
            tkey = role["text_id"]
            for field_name in TEXT_FIELDS:
                key = f"{tkey}.{field_name}"
                if key in langs[code]:
                    entries[f"npcs.{role['id']}.{field_name}"] = \
                        langs[code][key]
        files[f"texts/{code}.json"] = _dump_json_doc({
            "schema": TEXT_SCHEMA, "lang": code,
            "entries": {key: entries[key] for key in sorted(entries)},
        })
    manifest_payload = {
        "schema": PROJECT_SCHEMA,
        "patch_id": route_norm["patch_id"],
        "cjk": bool(cjk),
        "chapters": [chapter_id],
        "texts": sorted(langs),
    }
    if flag_id is not None:
        manifest_payload["flag_id"] = flag_id
    files["project.json"] = _dump_json_doc(manifest_payload)
    files[f"chapters/{chapter_id}.yaml"] = _dump_yaml_doc(chapter_doc)
    try:
        project = _load_project_raw(files, None, label="three_inputs")
        merged = _merge_project(project)
    except errors.ValidationError as exc:
        merge_issues = _issues_from_exception(exc)
        for issue in merge_issues:
            diag("error", issue.get("code") or "merge_error",
                 issue.get("message") or str(exc),
                 field=issue.get("field"),
                 file=issue.get("file"), line=issue.get("line"))
        _fail(f"三输入适配生成工程校验失败: {exc}",
              code="three_inputs_invalid", issues=diagnostics)
    return {
        "schema": THREE_INPUTS_SCHEMA,
        "patch_id": route_norm["patch_id"],
        "primary_lang": primary,
        "languages": sorted(langs),
        "adapter": "deterline.author-three-inputs/v1",
        "project_files": files,
        "manifest": manifest_payload,
        "merged_defn_text": merged["text"],
        "defn_sha256": merged["defn_sha256"],
        "snapshot_sha256": _project_snapshot_sha(project),
        "diagnostics": diagnostics,
        "consistency": {
            "ok": True,
            "errors": [item for item in diagnostics
                       if item["severity"] == "error"],
            "warnings": [item for item in diagnostics
                         if item["severity"] in ("warning", "info")],
            "counts": {
                "roles": len(roles), "rooms": len(route_norm["rooms"]),
                "doors": len(route_norm["doors"]), "order": len(order),
                "languages": len(langs),
            },
        },
        "summary": {
            "roles": len(roles),
            "rooms": len(route_norm["rooms"]),
            "doors": len(route_norm["doors"]),
            "order": len(order),
            "languages": len(langs),
            "diagnostics": len(diagnostics),
        },
    }


# ---------------------------------------------------------------------------
# ops: roundtrip_definition
# ---------------------------------------------------------------------------

def _op_roundtrip_definition(req):
    project = None
    if req.get("files") is not None:
        project = _load_project_request(req)
        merged = _merge_project(project)
        source_raw = merged["raw"]
        source_text = merged["text"]
        source_kind = "project"
    else:
        single = _pick_alias(
            req, ("single_defn_text", "defn_text"),
            "roundtrip_definition 的单定义文本")
        if single is None:
            _fail("roundtrip_definition 需要 files 或 single_defn_text/defn_text",
                  field="files/single_defn_text")
        source_raw = _raw_defn_from_text(single, "single_defn_text")
        source_text = _canonical_defn_text(source_raw)
        source_kind = "defn"
    chapter_doc = {
        "rooms": {alias: source_raw["rooms"][alias]
                  for alias in source_raw["rooms"]},
        "npcs": copy.deepcopy(source_raw["npcs"]),
        "order": list(source_raw["order"]),
    }
    if source_raw.get("doors"):
        chapter_doc["doors"] = copy.deepcopy(source_raw["doors"])
    if source_raw.get("states") is not None:
        chapter_doc["states"] = copy.deepcopy(source_raw["states"])
    manifest_payload = {
        "schema": PROJECT_SCHEMA,
        "patch_id": source_raw["patch_id"],
        "cjk": bool(source_raw.get("cjk", False)),
        "chapters": ["roundtrip"],
    }
    if source_raw.get("flag_id") is not None:
        manifest_payload["flag_id"] = source_raw["flag_id"]
    roundtrip_files = {
        "project.json": _dump_json_doc(manifest_payload),
        "chapters/roundtrip.yaml": _dump_yaml_doc(chapter_doc),
    }
    roundtrip_project = _load_project_raw(roundtrip_files, None,
                                          label="roundtrip")
    roundtrip_merged = _merge_project(roundtrip_project)
    source_norm = _normalize_definition_raw(source_raw)
    roundtrip_norm = _normalize_definition_raw(roundtrip_merged["raw"])
    differences = _diff_json(source_norm, roundtrip_norm)
    result = {
        "schema": ROUNDTRIP_SCHEMA,
        "source_kind": source_kind,
        "single_defn_text": source_text,
        "defn_sha256": _sha256_text(source_text),
        "semantic_sha256": _sha256_obj(source_norm),
        "roundtrip_project_files": roundtrip_files,
        "roundtrip_merged_defn_text": roundtrip_merged["text"],
        "roundtrip_defn_sha256": roundtrip_merged["defn_sha256"],
        "roundtrip_semantic_sha256": _sha256_obj(roundtrip_norm),
        "equivalent": not differences,
        "differences": differences,
    }
    if project is not None:
        source_project_norm = _normalize_definition_raw(merged["raw"])
        result["source_project"] = {
            "defn_sha256": merged["defn_sha256"],
            "snapshot_sha256": _project_snapshot_sha(project),
        }
        result["equivalent_to_source_project"] = (
            source_project_norm == roundtrip_norm)
    else:
        result["source_project"] = None
        result["equivalent_to_source_project"] = None
    return result


def _op_chapter_import_drill(req):
    full_spec = req.get("full") if isinstance(req.get("full"), dict) else None
    if full_spec is not None:
        full_project = _load_project_raw(
            full_spec.get("files"), full_spec.get("manifest"), label="full")
    else:
        full_project = _load_project_request(req)
    full_merged = _merge_project(full_project)
    full_view = _view_from_project(full_project, full_merged)

    subset_raw = req.get("subset")
    subset_files = req.get("subset_files")
    subset_manifest = _opt(req, "subset_manifest")
    if subset_raw is not None and isinstance(subset_raw, dict):
        if "files" in subset_raw:
            subset_files = subset_raw.get("files")
            subset_manifest = subset_raw.get("manifest")
        else:
            subset_files = subset_raw
    if subset_files is None:
        subset_files = req.get("import_files")
        subset_manifest = req.get("import_manifest", subset_manifest)
    if subset_files is None:
        _fail("chapter_import_drill 需要 subset（或 subset_files/import_files）",
              field="subset")
    subset_project = _load_project_raw(subset_files, subset_manifest,
                                       label="subset")
    subset_merged = _merge_project(subset_project)
    subset_view = _view_from_project(subset_project, subset_merged)

    warnings = []
    if subset_view["patch_id"] != full_view["patch_id"]:
        warnings.append({
            "code": "patch_id_mismatch",
            "message": f"子集 patch_id={subset_view['patch_id']!r} 与完整工程 "
                       f"{full_view['patch_id']!r} 不同（演练按章节/文本合并）",
        })
    if len(subset_project["chapters"]) > 1:
        warnings.append({
            "code": "multiple_subset_chapters",
            "message": f"子集含 {len(subset_project['chapters'])} 个章节；"
                       "演练仍按导入子集处理",
        })

    files = dict(full_project["files"])
    chapter_map = {ch["id"]: ch["path"] for ch in full_project["chapters"]}
    chapter_order = [ch["id"] for ch in full_project["chapters"]]
    added_chapters = []
    replaced_chapters = []
    for sub_ch in subset_project["chapters"]:
        cid = sub_ch["id"]
        sub_ext = sub_ch["path"].rsplit(".", 1)[-1].lower()
        if cid in chapter_map:
            old_path = chapter_map[cid]
            old_ext = old_path.rsplit(".", 1)[-1].lower() \
                if "." in old_path else ""
            if old_ext != sub_ext:
                del files[old_path]
                target = f"chapters/{cid}.{sub_ext}"
                files[target] = sub_ch["text"]
                chapter_map[cid] = target
            else:
                target = old_path
                files[target] = sub_ch["text"]
            replaced_chapters.append(cid)
        else:
            target = sub_ch["path"]
            if not target.startswith("chapters/"):
                target = f"chapters/{cid}.{sub_ext}"
            if target in files:
                target = f"chapters/{cid}.{sub_ext}"
                if target in files:
                    _fail(f"章节导入路径冲突：{target}", field="subset")
            files[target] = sub_ch["text"]
            chapter_map[cid] = target
            chapter_order.append(cid)
            added_chapters.append(cid)

    text_map = {rec["lang"]: rec["path"] for rec in full_project["texts"]}
    text_order = [rec["lang"] for rec in full_project["texts"]]
    added_texts = []
    replaced_texts = []
    for sub_text in subset_project["texts"]:
        lang = sub_text["lang"]
        if lang in text_map:
            files[text_map[lang]] = sub_text["text"]
            replaced_texts.append(lang)
        else:
            target = sub_text["path"]
            if target in files:
                target = f"texts/{lang}.json"
            if target in files:
                _fail(f"文本表导入路径冲突：{target}", field="subset")
            files[target] = sub_text["text"]
            text_map[lang] = target
            text_order.append(lang)
            added_texts.append(lang)

    chapters_payload = [(cid, chapter_map[cid]) for cid in chapter_order]
    texts_payload = [(lang, text_map[lang]) for lang in text_order]
    manifest_payload = _project_manifest_payload(
        full_project, chapters_payload, texts_payload)
    files["project.json"] = _dump_json_doc(manifest_payload)

    after_view = None
    after_project = None
    import_errors = []
    try:
        after_project = _load_project_raw(files, None, label="full_after")
        after_merged = _merge_project(after_project)
        after_view = _view_from_project(after_project, after_merged)
    except errors.ValidationError as exc:
        import_errors = _issues_from_exception(exc)
        after_merged = None

    before_after_diff = None
    full_subset_diff = _compact_diff(_diff_views(full_view, subset_view))
    if after_view is not None:
        before_after_diff = _compact_diff(_diff_views(full_view, after_view))

    compare_refs_view = after_view if after_view is not None else subset_view
    unchanged_refs = [
        {"path": path, "target": full_view["refs"][path]}
        for path in sorted(set(full_view["refs"]) & set(compare_refs_view["refs"]))
        if full_view["refs"][path] == compare_refs_view["refs"][path]
    ]

    chapter_matches = []
    for cid in subset_view["chapter_order"]:
        if cid in full_view["chapters"]:
            before_sha = full_view["chapters"][cid]["sha256"]
            subset_sha = subset_view["chapters"][cid]["sha256"]
            chapter_matches.append({
                "chapter": cid, "equal": before_sha == subset_sha,
                "full_sha256": before_sha, "subset_sha256": subset_sha,
            })
        else:
            chapter_matches.append({
                "chapter": cid, "equal": False,
                "full_sha256": None,
                "subset_sha256": subset_view["chapters"][cid]["sha256"],
            })
    subset_matches_full = (
        all(item["equal"] for item in chapter_matches)
        if chapter_matches else None)
    full_before_after_equal = None
    unrelated_unchanged = None
    order_preserved = None
    if after_view is not None:
        full_before_after_equal = (
            full_view["doc_sha256"] == after_view["doc_sha256"])
        diff_summary = before_after_diff["summary"] if before_after_diff else {}
        unrelated_unchanged = (
            diff_summary.get("nodes_added", 0) == 0
            and diff_summary.get("nodes_removed", 0) == 0
            and diff_summary.get("nodes_modified", 0) == 0
            and diff_summary.get("nodes_renamed", 0) == 0)
        order_preserved = (
            (full_view["raw"].get("order") or [])
            == (after_view["raw"].get("order") or []))
    text_diff_view = after_view if after_view is not None else subset_view
    text_diff = _diff_texts(full_view["texts"], text_diff_view["texts"])
    plan_summary = (
        "导入后语义与完整工程等价" if full_before_after_equal
        else ("导入产生计划差异" if after_view is not None
              else "导入合并失败"))
    return {
        "schema": CHAPTER_DRILL_SCHEMA,
        "full_before": _view_summary(full_view),
        "subset": _view_summary(subset_view),
        "full_after": _view_summary(after_view) if after_view else None,
        "import": {
            "policy": "replace_or_append",
            "ok": after_view is not None,
            "errors": import_errors,
            "added_chapters": added_chapters,
            "replaced_chapters": replaced_chapters,
            "added_texts": added_texts,
            "replaced_texts": replaced_texts,
            "project_files": files if after_view is None else None,
        },
        "diff": {
            "full_before_vs_after": before_after_diff,
            "full_vs_subset": full_subset_diff,
            "texts": text_diff,
        },
        "unchanged_references": unchanged_refs,
        "unchanged_reference_count": len(unchanged_refs),
        "plan_equivalence": {
            "full_before_semantic_sha256": full_view["doc_sha256"],
            "full_after_semantic_sha256": (
                after_view["doc_sha256"] if after_view else None),
            "subset_semantic_sha256": subset_view["doc_sha256"],
            "full_before_vs_after_equal": full_before_after_equal,
            "subset_chapter_matches_full": subset_matches_full,
            "chapter_matches": chapter_matches,
            "unrelated_nodes_unchanged": unrelated_unchanged,
            "order_preserved": order_preserved,
            "summary": plan_summary,
        },
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------

_HANDLERS = {
    "merge": _op_merge,
    "source_refs": _op_source_refs,
    "partial_validate": _op_partial_validate,
    "extract_template": _op_extract_template,
    "duplicates": _op_duplicates,
    "diff_projects": _op_diff_projects,
    "compare_versions": _op_compare_versions,
    "check_import_baseline": _op_check_import_baseline,
    "approval_marks": _op_approval_marks,
    "batch_replace": _op_batch_replace,
    "extract_subproject": _op_extract_subproject,
    "template_version_impact": _op_template_version_impact,
    "unused_assets": _op_unused_assets,
    "chapter_import_drill": _op_chapter_import_drill,
    "build_from_three_inputs": _op_build_from_three_inputs,
    "roundtrip_definition": _op_roundtrip_definition,
}


def _assert_finite(value, where="request"):
    """递归拒绝非有限浮点（NaN/Infinity，含 1e999 解析结果）。"""
    stack = [(value, where)]
    seen = set()
    while stack:
        current, path = stack.pop()
        if isinstance(current, float) and not math.isfinite(current):
            _fail(f"{path} 含非有限数值（NaN/Infinity），拒绝", field=path)
        if isinstance(current, (dict, list, tuple, set, frozenset)):
            oid = id(current)
            if oid in seen:
                continue
            seen.add(oid)
            if isinstance(current, dict):
                for key, item in current.items():
                    if isinstance(key, float) and not math.isfinite(key):
                        _fail(f"{path} 的键含非有限数值（NaN/Infinity），拒绝",
                              field=path)
                    stack.append((item, f"{path}.{key}"))
            else:
                for index, item in enumerate(current):
                    stack.append((item, f"{path}[{index}]"))


def handle_request(request):
    """统一入口：校验请求并分发到 op；返回含 ok/schema 的结果。"""
    try:
        if not isinstance(request, dict):
            _fail("request 必须是映射")
        _assert_finite(request, "request")
        schema = request.get("schema")
        if schema != REQUEST_SCHEMA:
            _fail(f"request.schema 必须是 {REQUEST_SCHEMA}（收到 {schema!r}）"
                  "——版本漂移拒绝", field="schema")
        module = request.get("module")
        if module != "project":
            _fail(f"request.module 必须是 'project'（收到 {module!r}）",
                  field="module")
        op = request.get("op")
        if not isinstance(op, str) or not op:
            _fail("缺少必需字段 op（操作名非空字符串）", field="op")
        if op not in _HANDLERS:
            _fail(f"未知 op {op!r}（允许: {list(OPS)}）", field="op")
        result = _HANDLERS[op](request)
        if not isinstance(result, dict):
            _fail(f"op {op!r} 处理器必须返回映射")
        _assert_finite(result, f"project.{op}.result")
        if "ok" not in result:
            result["ok"] = True
        result.setdefault("module", "project")
        result.setdefault("op", op)
        return result
    except errors.ValidationError:
        raise
    except RecursionError:
        _fail("project 请求/数据嵌套层级过深（递归超限），拒绝（fail-closed）")
    except MemoryError:
        _fail("project 输入过大，已拒绝")
    except (ValueError, TypeError, OverflowError) as exc:
        _fail(f"project 请求值非法或不可序列化: {exc}")
