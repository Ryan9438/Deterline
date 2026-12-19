# D04 创作流转样例库、契约说明与验证清单

本目录是 17 号计划 **D04 创作流转** 的收口样例包：纯 JSON 请求 → 版本化 JSON 结果，配套：

- 纯 JSON 后端模块 `scripts/deterline/project.py`、`localization.py`、`assets.py`；
- 统一路由 `scripts/deterline/authoring.py`（`handle_request(request)` / `describe()` / `supported_ops()`）；
- CLI `python3 run.py --action authoring --value <request.json> [--json]`（`scripts/deterline/cmds/authoring.py`）；
- 工作台接口 `POST /api/authoring` 与 SPA「创作流转」`tab-authoring`/`panel-authoring`（`scripts/deterline/workbench/server.py` 与 `workbench_assets/*`，已集成，见 §5.2）；
- 自动化只读验证 `tests/test_authoring_samples.py`（另有 `tests/test_authoring.py`、`tests/test_authoring_http.py`、`tests/test_project.py`、`tests/test_localization.py`、`tests/test_assets.py` 覆盖模块本体与传输层）。

所有样例均为**原创合成数据**：路径是项目内相对路径（如 `chapters/welcome.yaml`、`sample_hero.png`），哈希是明确合成/本地计算的 sha256，PNG 是本地生成的 1×1/2×2/1×2 合法占位图（base64 直接内嵌在请求里）。不读取或不写入真实 Steam 目录、真实存档、`game.ios`，不调用 UTMT，不启动游戏，不访问网络，不创建外部进程；样例文本、房间/角色/资源名与 `room_sample_*`、`obj_sample_marker`、`det_authoring_*` 等占位 ID 均为虚构。

## 1. 文件清单与覆盖

| 文件 | 模块/op | 覆盖要点 |
| --- | --- | --- |
| `requests/project_merge.json` | `project/merge` | 多文件工程合并：`project.json` + 2 章 YAML + 英文文本表 + 素材目录；展示章节/文本/资源摘要 |
| `requests/project_diff_package.json` | `project/diff_projects` | A/B 工程差异 + 待审 `change_package`（章节重命名/改动、节点改动、文本改动） |
| `requests/project_three_inputs.json` | `project/build_from_three_inputs` | 三输入（roles/route/lang）构建统一工程文件与合并定义、自动执行序诊断 |
| `requests/project_roundtrip.json` | `project/roundtrip_definition` | 多文件工程 → 单定义 → 回写章节 → 等价对照 |
| `requests/localization_export_table.json` | `localization/export_table` | 稳定 ID 文本表（`npc:<id>:<field>`）、源 sha、控制标记偏移、上下文邻接 |
| `requests/localization_import_merge.json` | `localization/import_table` | 译文导入合并；缺译 `empty_text`、`moved` 上下文变化、`deprecated` 源 ID 判定 |
| `requests/localization_merge_translation.json` | `localization/merge_translation` | 以 base 表为底合并新译文行（只更新 1 行，保留其余 3 行） |
| `requests/localization_layout_marker.json` | `localization/layout_check` | B03 同源行宽/布局检查：CJK 30 字长行溢出 1 行，`build_wrap` 模拟折行后 0 溢出，保留原文 |
| `requests/localization_marker_check.json` | `localization/marker_check` | 控制标记对账：译文缺 `&`，按 offset/片段定位 |
| `requests/localization_roundtrip.json` | `localization/roundtrip` | 导出→编辑→回写全流程等价；4 条稳定 ID 变更、0 标记漂移 |
| `requests/localization_fallback_preview.json` | `localization/fallback_preview` | `target → fallback → source` 回退链；1 条目标语命中、3 条回退源文本 |
| `requests/assets_catalog_png.json` | `assets/catalog_validate` | 原创素材目录 + 1×1（RGBA）与 2×2（RGB）合法 PNG base64 校验与规范摘要 |
| `requests/assets_png_check.json` | `assets/png_check` | 1×1 PNG 签名/IHDR/尺寸/alpha 检查（8-bit、color_type 6） |
| `requests/assets_export_used.json` | `assets/export_used` | 按选中章节导出实际使用素材、共享素材、依赖树、哈希对账与包体对账 |
| `requests/assets_change_package.json` | `assets/change_package` | 两版本素材差异构建待审变更包（新增/删除/替换/重命名/引用更新），独立验证通过 |
| `requests/assets_rebuild_package.json` | `assets/rebuild_package` | 本地包重建（PNG base64 + 文本文件），哈希/尺寸对账全 ok、非 fail-closed |
| `requests_invalid/invalid_schema.json` | 路由 envelope | 错误 schema（版本漂移）→ 中文 `ValidationError` |
| `requests_invalid/invalid_op.json` | 路由 envelope | 已知模块下未知 op → 中文 `ValidationError` |
| `requests_invalid/invalid_module.json` | 路由 envelope | 未知模块（`visual`）→ 中文 `ValidationError` |
| `requests_invalid/invalid_nan.json` | `localization/layout_check` | 原始 JSON 含 `NaN`：`json.loads` 解析后被模块非有限值守卫拒绝；严格 JSON 工具/CLI 按非法 JSON 拒绝 |
| `requests_invalid/unsafe_project_path.json` | `localization/export_table` | `files` 含 `../escape.yaml`：拒绝路径穿越/分隔符，报中文路径错误 |
| `checklist.md` | 人工复验卡 | CLI 验证、失败用例、D04.39 上新/翻译/恢复流程 walkthrough、恢复与清理步骤 |
| `README.md` | 契约说明 | 本文件：schema、50 op、逐样例实测结果、D04 包矩阵、边界与局限 |

`tests/test_authoring_samples.py` 读取全部 `requests/` 与 `requests_invalid/`，逐项验证成功/确定性/无路径泄漏/失败中文错误，并含 CLI 与 `/api/authoring` 冒烟（均已实测通过）；文档测试还会扫描 README/checklist 不含本机用户名或绝对路径。

## 2. 请求 / 结果契约

### 2.1 Envelope（`deterline.author-request/v1`）

所有请求是 UTF-8 JSON 对象（`--value` 文件支持去 BOM；CLI 使用严格 JSON，拒绝 `NaN`/`Infinity`/`-Infinity`，不做 YAML 推断）：

```json
{
  "schema": "deterline.author-request/v1",
  "module": "project",
  "op": "merge",
  "files": { "project.json": "...", "chapters/welcome.yaml": "..." }
}
```

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `schema` | 是 | 必须严格等于 `deterline.author-request/v1`；缺失/其他值抛 `ValidationError`（版本漂移拒绝） |
| `module` | 是 | `project` / `localization` / `assets` 之一 |
| `op` | 是 | 非空字符串，必须属于该 `module` 支持的 op 列表；跨模块 op 拒绝 |
| 其余字段 | 按 op | 各模块按自身规则校验；`localization` 使用严格顶层键白名单（未知顶层键拒绝）；`assets` 支持顶层字段或 `params`/`payload` 容器（顶层与容器不得出现重复键，否则拒绝）；`project` 各 op 读取自身字段，manifest/章节未知字段拒绝 |

### 2.2 结果外壳

成功（三模块统一）：

- `ok: true`（业务性 fail-closed 结果如 `project/check_import_baseline` 基线不匹配时按模块约定返回 `ok:false` + `classification`，仍为成功解析的 JSON；`assets/rebuild_package` 缺源/非法路径时返回 `ok:true, rebuilt:false, fail_closed:true`，不抛异常）
- `schema`: `<op 级结果 schema>`（见 §3 列表）
- `module`、`op`: 回显请求模块与 op
- 其余字段见各 op 输出契约；所有排序确定性、无时间戳/随机数/本机路径。

失败：

- 核心路由与模块抛 `deterline.errors.ValidationError`，消息为中文可定位描述（含字段/JSON 路径/允许值等），不返回伪造结果；`authoring.handle_request` 另外把 `RecursionError`/`MemoryError` 映射为中文 `ValidationError`（fail-closed）。
- CLI（`--json`）返回非零退出码并输出错误信封：`{"ok": false, "schema": "deterline.author-error/v1", "request_schema": "deterline.author-request/v1", "error": "...", "code": "..."}`（可带 `module`/`op` 回显）；不带 `--json` 写 stderr 中文错误。
- HTTP `POST /api/authoring` 失败返回 400 JSON：`{"ok": false, "error": "...", "code": "..."}`；非 POST 方法 405、未知路径 404，Host/Origin 校验沿用工作台规则。
- 直接调用 `authoring.handle_request` 的失败形态为异常；`samples/authoring/requests_invalid/` 即用于核对此行为。

## 3. 三模块 50 op 列表（经 `authoring.describe()` 核对）

`authoring.describe()` 实际输出：`counts = {"project": 16, "localization": 17, "assets": 17}`、`total_ops = 50`。以下按 `describe()` 的确定顺序列出全部 op 与对应结果 schema（请求字段详见各模块 docstring；本目录样例覆盖的 op 用 **★** 标记）。

### 3.1 project（16 op）

| # | op | 结果 schema | 样例 |
| --- | --- | --- | --- |
| 1 | `merge` | `deterline.author-project-merge/v1` | ★ `project_merge.json` |
| 2 | `source_refs` | `deterline.author-source-refs/v1` | — |
| 3 | `partial_validate` | `deterline.author-partial-validate/v1` | — |
| 4 | `extract_template` | `deterline.author-template/v1` | — |
| 5 | `duplicates` | `deterline.author-duplicates/v1` | — |
| 6 | `diff_projects` | `deterline.author-diff/v1`（内嵌 `deterline.author-change-package/v1`） | ★ `project_diff_package.json` |
| 7 | `compare_versions` | `deterline.author-compare-versions/v1` | — |
| 8 | `check_import_baseline` | `deterline.author-import-baseline/v1` | —（由 diff 样例的变更包在测试中复核） |
| 9 | `approval_marks` | `deterline.author-approval-marks/v1` | — |
| 10 | `batch_replace` | `deterline.author-batch-replace/v1` | — |
| 11 | `extract_subproject` | `deterline.author-subproject/v1`（另含 `deterline.author-subproject-import-check/v1`） | — |
| 12 | `template_version_impact` | `deterline.author-template-impact/v1` | — |
| 13 | `unused_assets` | `deterline.author-unused-assets/v1` | — |
| 14 | `chapter_import_drill` | `deterline.author-chapter-import-drill/v1` | — |
| 15 | `build_from_three_inputs` | `deterline.author-three-inputs/v1` | ★ `project_three_inputs.json` |
| 16 | `roundtrip_definition` | `deterline.author-roundtrip/v1` | ★ `project_roundtrip.json` |

### 3.2 localization（17 op）

| # | op | 结果 schema | 样例 |
| --- | --- | --- | --- |
| 1 | `export_table` | `deterline.text-table/v1` | ★ `localization_export_table.json` |
| 2 | `import_table` | `deterline.translation-import/v1` | ★ `localization_import_merge.json` |
| 3 | `merge_translation` | `deterline.translation-merge/v1` | ★ `localization_merge_translation.json` |
| 4 | `diff_export` | `deterline.text-diff/v1` | — |
| 5 | `glossary_check` | `deterline.glossary-check/v1` | — |
| 6 | `source_refs` | `deterline.source-refs/v1` | — |
| 7 | `split_notes` | `deterline.notes-split/v1` | — |
| 8 | `separate_notes` | `deterline.notes-split/v1`（顶层；嵌套 `notes_table.schema` 为 `deterline.notes-table/v1`） | — |
| 9 | `runtime_leak_check` | `deterline.runtime-leak-check/v1` | — |
| 10 | `fallback_preview` | `deterline.fallback-preview/v1` | ★ `localization_fallback_preview.json` |
| 11 | `revision_ledger` | `deterline.revision-ledger/v1` | — |
| 12 | `layout_check` | `deterline.layout-check/v1` | ★ `localization_layout_marker.json` |
| 13 | `font_check` | `deterline.font-check/v1` | — |
| 14 | `marker_check` | `deterline.marker-check/v1` | ★ `localization_marker_check.json` |
| 15 | `preview_set` | `deterline.preview-set/v1` | — |
| 16 | `asset_demand_report` | `deterline.asset-demand/v1` | — |
| 17 | `roundtrip` | `deterline.roundtrip/v1` | ★ `localization_roundtrip.json` |

### 3.3 assets（17 op）

| # | op | 结果 schema | 样例 |
| --- | --- | --- | --- |
| 1 | `catalog_validate` | `deterline.asset-catalog/v1` | ★ `assets_catalog_png.json` |
| 2 | `png_check` | `deterline.asset-png-check/v1` | ★ `assets_png_check.json` |
| 3 | `replacement_preview` | `deterline.asset-replacement/v1` | — |
| 4 | `ref_update` | `deterline.asset-ref-update/v1` | — |
| 5 | `missing_source` | `deterline.asset-missing-source/v1` | — |
| 6 | `export_used` | `deterline.asset-export-used/v1` | ★ `assets_export_used.json` |
| 7 | `unused_list` | `deterline.asset-unused/v1` | — |
| 8 | `subproject_scope` | `deterline.asset-subproject-scope/v1` | — |
| 9 | `diff_assets` | `deterline.asset-diff/v1`（内嵌 `deterline.asset-change-package/v1`） | — |
| 10 | `change_package` | `deterline.asset-change-package/v1` | ★ `assets_change_package.json` |
| 11 | `compare_versions` | `deterline.asset-compare-versions/v1` | — |
| 12 | `import_baseline` | `deterline.asset-import-baseline/v1` | — |
| 13 | `approval_marks` | `deterline.asset-approval-marks/v1` | — |
| 14 | `template_impact` | `deterline.asset-template-impact/v1` | — |
| 15 | `chapter_language_import` | `deterline.asset-chapter-language-import/v1` | — |
| 16 | `rebuild_package` | `deterline.asset-rebuild/v1` | ★ `assets_rebuild_package.json` |
| 17 | `batch_replace` | `deterline.asset-batch-replace/v1` | — |

## 4. 样例请求逐项预期（实测值）

以下数字由 `authoring.handle_request(json.loads(文件))` 当前实现实际运行得到，`tests/test_authoring_samples.py` 逐项钉住；如后端字段调整，以更新后的测试与本表为准。

### 4.1 `project_merge.json`（project/merge）

- 输入：`files` 含 `project.json`（patch_id `det_authoring_sample`、flag_id 404、chapters `["welcome","archive"]`、texts `["en"]`）、`chapters/welcome.yaml`（plaza/room_sample_plaza + NPC greeter）、`chapters/archive.yaml`（shelf/room_sample_archive、reading/room_sample_reading、NPC archivist、门 to_reading、states idle/done）、`texts/en.json`、`assets/catalog.json`。
- 实测结果：`ok:true`，`schema: deterline.author-project-merge/v1`；`chapters: ["welcome","archive"]`；`summary = {"chapters":2,"rooms":3,"npcs":2,"doors":1,"states":2,"order":3,"text_languages":1,"actions":0}`；`refs` 20 条（带 file/line/field）；`equivalent_to = {"checked":false,"equal":null,"differences":[]}`；`defn_sha256 = b93bcf83a5442a2a03036b0acd7bf3d0e8ef98f81d28bbaaf386deb6ee084c19`；`snapshot_sha256 = 022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24`。`merged_defn_text` 含全部合成房间/对象引用且确定性。

### 4.2 `project_diff_package.json`（project/diff_projects）

- 输入：`files_a` 同 4.1；`files_b` 把章节 `archive` 改名为 `library`、greeter prompt 与 `texts/en.json` 对应项更新。
- 实测结果：`schema: deterline.author-diff/v1`、`mode: "project->project"`；`summary.chapters_renamed:1`、`chapters_modified:1`、`nodes_modified:1`、`texts_changed:2`；`chapters.renamed = [{from:"archive",to:"library",evidence:"equal_content"}]`；`nodes.npcs.modified = ["greeter"]`；`texts.changed` 键为 `npcs.greeter.prompt` 与 `texts.en.npcs.greeter.prompt`。
- `change_package`：`schema: deterline.author-change-package/v1`、`base_sha256 = 022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24`、`defn_sha256 = a72d47fb2602689ec2b443e642aac9915c8c475f7dd9cc34ecaae747f4fed8b4`、`package_sha256 = 2e95a667caacbcd9acdffd08146b3a813afd284a0b39b4432441ac6a5379daa5`，5 条 `operations`（`chapter.rename`、`chapter.modify`、`node.modify`、2 条 `text.change`）。测试另用 `check_import_baseline` 核对基线通过（`classification:"ok"`、`applied:false`）。

### 4.3 `project_three_inputs.json`（project/build_from_three_inputs）

- 输入：`roles`（2 角色 greeter/keeper）、`route`（`patch_id:"det_authoring_three"`、`flag_id:405`、`cjk:true`、两房 plaza/gallery + 门 to_gallery + states idle/greeted）、`lang`（zh/en 双语条目）、`primary_lang:"zh"`（显式指定主语言，见 §9 关于默认取 lang 首键的说明）。
- 实测结果：`schema: deterline.author-three-inputs/v1`；`patch_id: det_authoring_three`；`primary_lang:"zh"`、`languages:["en","zh"]`；`project_files` 键为 `chapters/main.yaml`、`project.json`、`texts/en.json`、`texts/zh.json`；`summary = {"roles":2,"rooms":2,"doors":1,"order":3,"languages":2,"diagnostics":1}`；`consistency.ok:true`、`errors:[]`、`warnings:[{code:"order_auto_generated",severity:"info",field:"route.order",...}]`；`defn_sha256 = eacb74066a24f6a93e4e892d2d153fec28ed67a8b9593a710a6a260bd48506bd`；`snapshot_sha256 = b18ba9563ebcc6df605ccca50c135917193835cf5e23fb654c9c9e4e94eb5e43`；`merged_defn_text` 含中文“你好”，`texts/zh.json` 有 4 个条目键。

### 4.4 `project_roundtrip.json`（project/roundtrip_definition）

- 输入：`files` 同 4.1。
- 实测结果：`schema: deterline.author-roundtrip/v1`、`source_kind:"project"`、`equivalent:true`、`differences:[]`、`equivalent_to_source_project:true`；`roundtrip_project_files` 键为 `chapters/roundtrip.yaml`、`project.json`；`defn_sha256 = roundtrip_defn_sha256 = b93bcf83a5442a2a03036b0acd7bf3d0e8ef98f81d28bbaaf386deb6ee084c19`；`source_project.snapshot_sha256 = 022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24`。

### 4.5 `localization_export_table.json`（localization/export_table）

- 输入：`defn_text` 纯合成 v2 定义（patch_id `det_authoring_loc`、cjk true、rooms atelier/cellar、npcs painter/lamplighter），`lang:"en"`。
- 实测结果：`schema: deterline.text-table/v1`；`lang:"en"`、`source_lang:"zh"`、`patch_id:"det_authoring_loc"`；4 条稳定 ID：`npc:painter:prompt`、`npc:painter:yes_text`、`npc:painter:no_text`、`npc:lamplighter:prompt`；`text` 全为 `null`；`summary = {"entry_count":4,"npc_count":2,"chapter_count":0,"marker_count":6,"by_field":{"prompt":2,"yes_text":1,"no_text":1}}`；`source_sha256 = b0c668e342285be20a4f6325ff6db9073a8496fcca04dd50ea1b68c2c7af3527`；`npc:painter:prompt` 的 `marks` 序列为 `["&","&","\\C"]`，其 `source_sha256` 等于 `sha256(source)`。

### 4.6 `localization_import_merge.json`（localization/import_table）

- 输入：`table` 以 4.5 导出的 4 行为底，设置英文译文；其中 `npc:painter:yes_text` 置空（缺译）、`npc:painter:no_text` 的 `context.order_index` 改为 9 且 `prev_id` 改为 `npc:painter:prompt`（位置移动）、额外加入 `npc:ghost:prompt`（源已无此 ID）。
- 实测结果：`schema: deterline.translation-import/v1`；`clean:false`；`missing:[{id:"npc:painter:yes_text",reason:"empty_text",remediation:"...补齐..."}]`；`moved:[{id:"npc:painter:no_text",old_context.order_index:9,new_context.order_index:0,old_context.prev_id:"npc:painter:prompt",new_context.prev_id:"npc:painter:yes_text"}]`；`deprecated:[{id:"npc:ghost:prompt",origin:"table"}]`；`duplicate:[]`、`rewritten:[]`、`stale:[]`；`summary = {"source_count":4,"imported_rows":5,"rows_target_lang":5,"matched":4,"updated":2,"unchanged":0,"missing":1,"duplicate":0,"deprecated":1,"moved":1,"rewritten":0,"stale":0,"skipped_other_lang":0}`；`matched` 排序列表为 `["npc:lamplighter:prompt","npc:painter:no_text","npc:painter:prompt","npc:painter:yes_text"]`。
- 合并表 4 行状态：`prompt` updated、`yes_text` missing（`text:null`）、`no_text` moved（`needs_recheck:true`，保留译文）、`lamplighter.prompt` updated；`npc:ghost:prompt` 不进入合并表。

### 4.7 `localization_merge_translation.json`（localization/merge_translation）

- 输入：`base_table` 为 4 条全译英文的干净表（第 1 条 text 改为 `BASE PROMPT`）；`table` 只含 `npc:painter:prompt` 的更新行 `* NEW PROMPT./%%`。
- 实测结果：`schema: deterline.translation-merge/v1`；`clean:true`；`summary = {"source_count":4,"imported_rows":1,"rows_target_lang":1,"matched":1,"updated":1,"unchanged":3,"missing":0,"duplicate":0,"deprecated":0,"moved":0,"rewritten":0,"stale":0,"skipped_other_lang":0}`；合并表中 `npc:painter:prompt` 为 `updated` 且 text 更新为 `* NEW PROMPT./%%`，其余 3 条 `unchanged` 且保留基表文本（如 `npc:painter:yes_text` 为 `* This way, please./%%`）。

### 4.8 `localization_layout_marker.json`（localization/layout_check）

- 输入：单条 `npc:painter:prompt`，文本为 `"* " + "灯"*30 + "/%%"`，`glyph_chars:"灯"`，`line_width:23`，lang zh。
- 实测结果：`schema: deterline.layout-check/v1`；`summary = {"nodes":1,"overflow_nodes":1,"overflow_lines":1,"page_nodes":0,"missing_glyph_nodes":0,"unknown_glyph_nodes":0,"parse_error_nodes":0,"warnings":0}`；节点：`language:"zh"`、`font:"typer31_cjk"`、`line_width:23`、`overflow:true`、`overflow_lines:1`、`page_count:1`、`max_line_length:32`、`text_source:"translation"`、`raw_preserved:true`、`raw` 原样保留；`wrap = {applied:true, mode:"b03-wrap", line_width:23, overflow_lines:0, changed:true}`；`suggestion = {changed:true, overflow_lines_after:0, raw_preserved:true, line_width:23, basis 含 B03 同源折行规则}`（`wrapped_text` 由当前 B03 规则插入 `&` 折行，不替换 raw）；`hints` 2 条说明原文本保留与折行建议。

### 4.9 `localization_marker_check.json`（localization/marker_check）

- 输入：`source="* 你好& 再见/%%"`，`text="* Hello/%%"`。
- 实测结果：`schema: deterline.marker-check/v1`；`summary = {"nodes":1,"equal_nodes":0,"mismatch_nodes":1,"missing":1,"extra":0,"misplaced":0,"errors":0,"untranslated_nodes":0}`；节点 `equal:false`、`untranslated:false`；`missing[0] = {sequence:"&", kind:"newline", offset:4, source_offset:4, target_offset:null, source_snippet.before:"* 你好", source_snippet.after:" 再见/%%", message:"译文缺少控制标记 &（原文 offset 4）"}`；`source_marks` 序列 `["&","/%%"]`，`target_marks` 序列 `["/%%"]`。

### 4.10 `localization_roundtrip.json`（localization/roundtrip）

- 输入：`table` 为 4.6 的 4 条全译英文表（无缺译/重复/弃用/移动）。
- 实测结果：`schema: deterline.roundtrip/v1`；`equivalent:true`、`stable_keys_ok:true`、`source_ok:true`、`marker_ok:true`；`changed_ids = ["npc:lamplighter:prompt","npc:painter:no_text","npc:painter:prompt","npc:painter:yes_text"]`、`unchanged_ids:[]`、`marker_drift:[]`、`missing:[]`、`duplicate:[]`、`deprecated:[]`、`rewritten:[]`；`summary = {"source_count":4,"translated_count":4,"changed_count":4,"unchanged_count":0,"missing_count":0,"marker_drift_count":0,"duplicate_count":0,"deprecated_count":0,"rewritten_count":0,"moved_count":0}`；`roundtrip_sha256 = d8b460e110cd2b24dcf8cd6cd98ce7699431b1e51388caa16f6abbf82ff7ad67`；`source_sha256 = f58e793005365cddc1aa5c42bb5faf7b939e5b1b500177141e5f84a3afcac141`；`structural_markers = ["&","/","/%%","\\C"]`。

### 4.11 `localization_fallback_preview.json`（localization/fallback_preview）

- 输入：`target_lang:"en"`，`translations.en` 仅提供 `npc:painter:prompt` 一条译文。
- 实测结果：`schema: deterline.fallback-preview/v1`；`target_lang:"en"`、`fallback_lang:null`、`fallback_langs:[]`、`chain:["en"]`；`rules` 两步（target en → source）；`summary = {"total":4,"target":1,"fallback":0,"source":3,"override":0}`；条目中仅 `npc:painter:prompt` 为 `source_used:"target", resolved_lang:"en"`，其余 3 条为 `source_used:"source", resolved_lang:"zh"`。

### 4.12 `assets_catalog_png.json`（assets/catalog_validate）

- 输入：`catalog.assets` 两条原创素材：`spr_sample_hero`（sprite、`sample_hero.png`、1×1、`image/png`、内嵌 1×1 RGBA PNG base64）与 `bg_sample_hall`（background、`sample_hall.png`、2×2、`image/png`、内嵌 2×2 RGB PNG base64）。
- 实测结果：`schema: deterline.asset-catalog/v1`；`count:2`；资产按 id 规范排序 `["bg_sample_hall","spr_sample_hero"]`；`canonical:true`；`catalog_sha256 = digest = 42aa67f995a9d1d66b5cc8e52e9b01ec3dcb61845fb3d0e7a5caf3f3a1f70968`；`catalog.schema = deterline.asset-catalog/v1`；两条资产的 `data_base64` 原样保留且尺寸/mime 匹配（1×1 PNG sha256 `293a263ac7e6bbc7b980935c5d682866783e9f5caf060a863dcb2e8e53b5d445`、2×2 PNG sha256 `047704b84537d7cc891119394255fb2c992a2898ccf8cfdf9aaa23a22c575b39`）。

### 4.13 `assets_png_check.json`（assets/png_check）

- 输入：`items` 一条（`spr_sample_hero`、`sample_hero.png`、mime `image/png`、期望 1×1、期望 alpha），`files` 提供 1×1 PNG base64。
- 实测结果：`schema: deterline.asset-png-check/v1`；`valid:true`、`checked:1`；item：`ok:true`、`width:1`、`height:1`、`bit_depth:8`、`color_type:6`、`has_alpha:true`、`errors:[]`。

### 4.14 `assets_export_used.json`（assets/export_used）

- 输入：目录 4 条（hero/hall/rare/side）、`files` 提供 hero/hall/side（不含 rare）、`chapters = {welcome:[n1,n2], gallery:[n3], attic:[n4]}`、refs 4 条（welcome n1/n2、gallery n3、attic n4），选中 `["welcome","gallery"]`。
- 实测结果：`schema: deterline.asset-export-used/v1`；`selected_chapters:["gallery","welcome"]`（排序）、`available_chapters:["attic","gallery","welcome"]`、`excluded_chapters:["attic"]`；`required_assets = included_assets = ["bg_sample_hall","spr_sample_hero"]`；`excluded_assets:["spr_sample_rare","spr_sample_side"]`；`shared:["spr_sample_hero"]`；`missing:[]`、`missing_details:[]`、`unassigned_refs:[]`、`package_conflicts:[]`；`dependency_tree`：gallery→n3→`["spr_sample_hero"]`，welcome→n1→`["spr_sample_hero"]`、n2→`["bg_sample_hall"]`；`package_files` 键 `sample_hall.png`/`sample_hero.png`（内容为对应 PNG base64）；`package_catalog_sha256 = cb79e4416da0ca6797d75f55e85279cd941e4f6db63c1da1e875d5346b1912fe`；`reconciliation_ok:true`、`package_matches_dependency_tree:true`；`hash_reconciliation`（与 `reconciliation` 相同）2 项均 `status:"ok", match:true`（hall sha `047704b84537d7cc891119394255fb2c992a2898ccf8cfdf9aaa23a22c575b39`/size 71；hero sha `293a263ac7e6bbc7b980935c5d682866783e9f5caf060a863dcb2e8e53b5d445`/size 68）；`summary = {"selected_chapters":2,"tree_nodes":3,"required_assets":2,"included_assets":2,"excluded_assets":2,"shared_assets":1,"missing":0}`。

### 4.15 `assets_change_package.json`（assets/change_package，`mode:"build"`）

- 输入：`old`（v1：spr_a/spr_b/spr_c 三素材 1×1 PNG 与 2 条 refs）与 `new`（v2：spr_a 改为 2×2、spr_b 改名 spr_b2（resource_id 不变）、新增 spr_d、删除 spr_c；refs 同步改名）。
- 实测结果：`schema: deterline.asset-change-package/v1`；`mode:"build"`、`valid:true`、`errors:[]`；`summary = {"added":1,"deleted":1,"replaced":1,"renamed":1,"unchanged":0,"files_added":1,"files_removed":1,"files_changed":1,"refs_added":0,"refs_removed":0,"refs_updated":1}`；`added:[spr_d]`、`deleted:[spr_c]`、`replaced:[{asset_id:"spr_a",changed_fields:["height","width","content_sha256"]}]`、`renamed:[{old_id:"spr_b",new_id:"spr_b2",match_by:"resource_id"}]`；`file_diff = {added:["d.png"], removed:["c.png"], changed:[{file:"a.png"}]}`；`ref_diff.updated=[{chapter:"ch1",node:"n2",field:"sprite",old_asset_id:"spr_b",new_asset_id:"spr_b2"}]`；`package_sha256 = 843b0b4b252e1d921a1d1342ba081e5d878c82add491b00d1c0c8b1f681e65db`；`package.schema = deterline.asset-change-package/v1`、`package.summary == summary`；`assets.verify_change_package(package)` 返回 `valid:true, errors:[], expected==actual==package_sha256`。

### 4.16 `assets_rebuild_package.json`（assets/rebuild_package）

- 输入：`package` 含 2 条素材（`spr_sample_hero` 1×1 PNG + `notes` 文本文件 `sample_notes.txt`）、`files`（PNG base64 与 `{"text":"原创合成素材说明\n"}`）、`hashes`（hero `293a263a...`、notes `38a5d115...`）。
- 实测结果：`schema: deterline.asset-rebuild/v1`；`rebuilt:true`、`fail_closed:false`、`hashes_ok:true`、`dimensions_ok:true`、`diagnostics:[]`、`ignored_files:[]`、`unsafe:[]`；`summary = {"diagnostics":0,"errors":0,"rebuilt_files":2,"reconciled_assets":2,"catalog_assets":2}`；`rebuilt_files` 键 `sample_hero.png`/`sample_notes.txt`；`rebuilt_text_files = {"sample_notes.txt":"原创合成素材说明\n"}`；`file_meta.sample_hero.png = {sha256:"293a263ac7e6bbc7b980935c5d682866783e9f5caf060a863dcb2e8e53b5d445", size:68}`，`file_meta.sample_notes.txt = {sha256:"38a5d1155742112a44f355e56f26ad58f3b1f246f40e80527542cec4da05d5fb", size:25}`；`reconciliation` 2 项 asset_id `notes`、`spr_sample_hero` 均 `status:"ok"`；`catalog_sha256 = a0257b6d78dbd30b9c09692155558b4a8d29230e9693b797870f264fc29bcc74`。

## 5. 运行方式（CLI 与工作台 API）

### 5.1 CLI（只读请求文件，不写盘）

```bash
# 单个代表请求（--json 输出完整结果）
python3 run.py --action authoring --value samples/authoring/requests/project_merge.json --json
python3 run.py --action authoring --value samples/authoring/requests/localization_export_table.json --json
python3 run.py --action authoring --value samples/authoring/requests/assets_catalog_png.json --json

# 人读摘要（无 --json）
python3 run.py --action authoring --value samples/authoring/requests/localization_layout_marker.json

# 全部 16 个样例逐一验证（见 checklist.md §1）
for f in samples/authoring/requests/*.json; do
  python3 run.py --action authoring --value "$f" --json >/dev/null || { echo "FAIL $f"; exit 1; }
done
```

- `--action authoring` 需要 `--value <request.json>`；CLI 仅 `Path.read_text(utf-8)` 读取请求文件（去 BOM、严格 JSON、拒绝 NaN/Infinity、顶层必须对象且含 `schema/module/op`），不做 YAML 推断，不读取任何游戏/存档路径。
- `--json` 成功返回 rc=0 与完整结果 JSON；失败返回 rc=1 与 `deterline.author-error/v1` 错误信封（中文 `error`/`code`）。
- CLI 入口与命令文档已集成（`commands.json` 的 `authoring`，104 action；`README.md`/`COMMANDS.md`/`SKILL.md` 由 `tools/gen_docs.py` 同步生成，`tests/golden/help_*.txt` 仅 action 列表新增 `authoring`）。

### 5.2 工作台 API 与 `tab-authoring`

```bash
python3 run.py --action workbench
# 默认 127.0.0.1:8765；GET /api/meta 的 authoring 字段应含 schema/modules/ops/counts/total_ops==50/endpoint "/api/authoring"
# 将任一样例请求 JSON 作为 body POST 到 /api/authoring（只读，不要求写回标记）
curl -sS -X POST http://127.0.0.1:8765/api/authoring \
  -H 'Content-Type: application/json' \
  --data-binary @samples/authoring/requests/project_merge.json
```

- `POST /api/authoring` 调用 `authoring.handle_request`：成功 200 返回 `{"ok":true, ...op 结果...}`；失败 400 返回 `{"ok":false,"error":"中文...","code":"..."}`；GET 404、非 POST 405；Host/Origin 校验沿用工作台规则；请求体上限 2MB（服务端 `MAX_BODY` 与前端解析校验一致）；接口不物化 model、不读写本地文件、不写回工程。
- `tab-authoring`/`panel-authoring` 已集成到工作台 SPA：`#authoringModule`/`#authoringOp` 联动（完整 50 op 兜底 + `/api/meta` 元数据）、`#authoringRequestJson` 原始请求 JSON 编辑、`#authoringRequestFile` 文件载入、`#authoringPresets` 预设、`#authoringRequestApply`/`#authoringRequestClear`、`#authoringRequestParseError`、`#authoringResultJson`/`#authoringResultSummary`/`#authoringResultExport`/`#authoringResultCopy`/`#authoringResultMeta`/`#authoringStatus`；偏好只持久化 `deterline.workbench.authoring.v1` 的 module/op。真实 Chrome 自动化 E2E 已于 2026-12-19 复验（342 项检查通过，见外层 `AUDIT_2026-11-07/24-工作台真实浏览器E2E复验-2026-12-19.md`）；**人工/辅助技术前台复验仍为待验卡**；D04 初次交付批只做核心路由、CLI、HTTP 进程内冒烟与 UI 静态/Node 纯函数测试。
- 注意：`/api/authoring` 属于**只读端点**，不要把前方 D02 写事务头/写盘接口与它混用；所有 authoring 操作返回派生 JSON，不落盘。

## 6. 只读/无写盘/无网络/无真实路径边界

- **纯 JSON**：三模块只接受请求 dict（文件内容经 `files` 等参数以文本/base64 传入），除 CLI 读取 `--value` 指定文件外不访问磁盘；`assets.read_files`/`decode_file_data` 也仅解码传入 dict，不读本机路径。
- **无网络**：不导入/不调用 urllib/requests/socket 等网络库；HTTP 仅工作台本机回环 `127.0.0.1` 测试/使用，非 authoring 模块行为。
- **无外部进程**：不调用 subprocess/UTMT/游戏可执行文件。
- **无写盘**：CLI 与 `/api/authoring` 均不写文件/不写回工程/不创建备份；测试中仅用 `tempfile.TemporaryDirectory` + `Path.write_text` 写临时合成 JSON，并在退出时清理。
- **无真实路径**：样例输入/输出只含项目相对路径（`chapters/...`、`texts/...`、`sample_*.png` 等）或合成 basename；样例 JSON/文档不硬编码本机路径（说明中作为禁用标记字面量出现的 `/Users/`、`/home/`、`C:\`、`Desktop`、`file://`、`/Applications/Steam` 等不计入数据）；测试断言样例请求、核心输出、错误消息、CLI 输出与文档均不含本机用户名或绝对路径（使用 `/Users/<name>`、`/home/<name>`、带占位符的 `cd "<repo-root>"` 等示例）。
- **无真实素材**：PNG 是本地生成的纯色 1×1/2×2/1×2 占位图（仅用于验证签名/IHDR/尺寸/alpha/哈希），不含任何游戏美术/字体/存档字节；其余文本、房间、对象、资源 ID、哈希均为原创合成。
- **不改真实资产**：不读写真实 Steam、真实存档、`game.ios`、UTMT 工具链/工作区；所有版本/审批/变更包结果只是 JSON 视图/派生哈希，不执行写入。

## 7. 与 B03 / D03 / D02 的关系

- **B03（CJK/折行）**：`localization/layout_check` 与 `project_three_inputs` 的文本检查沿用 B03 的折行/字形口径——`suggestion`/`wrap` 标注 `mode:"b03-wrap"` 并与 `storyline.commands._wrap_text_for_box` / `cjk_wrap_text` 同源，仅作静态模拟建议；样例保留原始 `raw` 不替换，不做实机渲染；`localization_layout_marker.json` 的 30 个“灯”长行与折行建议即此口径。未修改 B03 现有文件/测试。
- **D03（可视推演）**：本包沿用 D03 的收口形态（`samples/<批次>/README.md + checklist.md + requests/ + fixtures/invalid + tests/test_*_samples.py`，版本化 schema、严格失败关闭、无路径泄漏、确定性数值写进 README/测试）。D04 authoring 结果（如 `project_merge.json` 的 `merged_defn_text`、三输入生成的 `project_files`、本地化文本表）可再作为 D03 visual 的纯 JSON 定义/文本输入做只读视图，但两套路由彼此独立（`authoring` 不调用 `visual`，`visual` 不写 authoring）；D03 样例不被本包修改。
- **D02（本地作者工作台）**：工作台提供本机 127.0.0.1 服务与 `/api/meta`、`/api/authoring` 只读端点及 `tab-authoring` 挂载位；沿用 D02 的安全边界（仅回环、Host/Origin 校验、demo 禁写、参数化错误体），但不复用/不修改 D02 写事务层（authoring 端点不写回、不要求写回头）。`samples/authoring/checklist.md` 的 UI 步骤按工作台页面组织；真实 Chrome 自动化 E2E 已复验（2026-12-19，外层 24）；人工/AT 前台复验仍为待验卡。

## 8. D04 包覆盖矩阵（D04.01–D04.40，对应 17 号任务册 04-作者工具.md 真实标题）

说明：下表逐包对应 17 号任务册 `04-作者工具.md` D04 段的真实标题与验收目标；操作列给出对应模块 op 与实现/样例/测试证据。一个 op 可支撑多个包时逐项核对能力，避免用重复样例补数；样例列写“—”的包由模块测试覆盖。真实浏览器自动化 E2E 已于 2026-12-19 复验（外层 24）；人工/AT 浏览器、真实工具链与磁盘级恢复仍按 §9 与 `checklist.md` 标为待验，不在此表冒充已完成。

| 包号 | 任务册标题 | 覆盖 op / 实现要点 | 样例请求/文档 | 自动化测试 |
| --- | --- | --- | --- | --- |
| D04.01 | 约定工程内文本、场景、脚本动作的文件布局 | `project/merge`：project.json + chapters/*.yaml\|json + texts/*.json + assets/catalog.json + actions/*.json；单文件 `single_defn_text` 等价对照 `equivalent_to` | `project_merge.json` | `test_project.py`、`test_authoring_samples.py` |
| D04.02 | 实现分章定义的读入和局部校验 | `project/partial_validate` + `merge`：分章读入、changed_files 定位 file/line/field，未改章节复用摘要 | — | `test_project.py` |
| D04.03 | 支持从已有工程提取最小模板 | `project/extract_template`：模板文件、参数 `targets/source`、resource_refs 可审阅 | — | `test_project.py` |
| D04.04 | 加入多文件来源追踪 | `project/source_refs`：refs 定位 file/line/field/kind | — | `test_project.py` |
| D04.05 | 提供重复内容与重复 ID 的整理报告 | `project/duplicates`：id_duplicates（同表/跨表）与 same_text（intentional_reuse/conflict）及建议 | — | `test_project.py` |
| D04.06 | 导出带稳定 ID 的作者文本表 | `localization/export_table`：稳定 ID、scene/speaker/room/field、marks/offset、source 与 source_sha256 | `localization_export_table.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.07 | 实现对作品译文的导入和干净合并 | `localization/import_table` + `merge_translation`：导入校验、键/上下文保持可追踪、底表合并 | `localization_import_merge.json`、`localization_merge_translation.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.08 | 为缺译、重复行与弃用条目建立判据 | `localization/import_table`/`merge_translation`：missing/duplicate/deprecated 报告与 remediation | `localization_import_merge.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.09 | 区分被移动与被重写的翻译项 | `localization/merge_translation`/`import_table`：moved（值未变上下文变）vs rewritten 判据 | `localization_merge_translation.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.10 | 支持按章节或语种导出差异集 | `localization/diff_export`：chapter/lang 过滤、上下文与 neighbors 保留 | — | `test_localization.py` |
| D04.11 | 建立自用术语表和角色称呼表 | `localization/glossary_check`：术语表/称呼、命中、冲突、unused、expected_target 与修订建议 | — | `test_localization.py` |
| D04.12 | 实现译文同源引用的检索 | `localization/source_refs`：词→所有节点（source/translation 引用、offset/snippet） | — | `test_localization.py` |
| D04.13 | 把作者备注和运行时文本分开保存 | `localization/split_notes`、`separate_notes`、`runtime_leak_check`：runtime 条目剥离 notes、notes table、泄漏检测 | — | `test_localization.py` |
| D04.14 | 支持语种回退的预览和显式覆盖 | `localization/fallback_preview`：缺失取来源/规则与显式 overrides | `localization_fallback_preview.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.15 | 加入翻译轮次的对账记录 | `localization/revision_ledger`：原文变更定位需重新核查的行/条目 | — | `test_localization.py` |
| D04.16 | 接入 B03 的行宽、分页和字形检查 | `localization/layout_check` + `font_check`：B03 同源折行/分页/字形风险与节点定位 | `localization_layout_marker.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.17 | 为长文本给出的提示保留原始文本 | `localization/layout_check`：`raw`/`raw_preserved`、suggestion、hints 与 B03 依据 | `localization_layout_marker.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.18 | 生成同一节点各语种的预览集 | `localization/preview_set`：zh/en/mixed 预览集可逐个比较 | — | `test_localization.py` |
| D04.19 | 给控制标记检查加原文对照 | `localization/marker_check`：missing/extra/misplaced、source/target offset 与 snippet 对照 | `localization_marker_check.json` | `test_localization.py`、`test_authoring_samples.py` |
| D04.20 | 将缺字与素材需求汇总到工程计划 | `localization/asset_demand_report`：缺字/素材需求按 scene/lang/glyph/fields 过滤汇总 | — | `test_localization.py` |
| D04.21 | 建立作者原创精灵、名牌和底图的本地目录 | `assets/catalog_validate`：原创精灵/名牌/底图目录、license/purpose/resource_id/refs 规范化与 digest | `assets_catalog_png.json` | `test_assets.py`、`test_authoring_samples.py` |
| D04.22 | 提供版式素材的尺寸与透明度检查 | `assets/png_check`：PNG 签名/IHDR/尺寸/alpha/文件名/mime 定位到参数 | `assets_png_check.json` | `test_assets.py`、`test_authoring_samples.py` |
| D04.23 | 支持素材的替换预览和引用更新 | `assets/replacement_preview` + `ref_update`：受影响节点、before/after、ref_updates 不写盘 | — | `test_assets.py` |
| D04.24 | 给缺源文件的已导入工程提供定位诊断 | `assets/missing_source`：区分 missing_tool 与 path_moved/not_in_manifest/missing_resource，给 remap 候选 | — | `test_assets.py` |
| D04.25 | 支持只导出被选章节实际用到的原创素材 | `assets/export_used`：selected_chapters 依赖树、分享件、哈希对账与冲突 | `assets_export_used.json` | `test_assets.py`、`test_authoring_samples.py` |
| D04.26 | 为多文件作者改动建立差异摘要 | `project/diff_projects` + `assets/diff_assets`：章节/节点/引用新增·删除·重命名·修改与素材差异摘要 | `project_diff_package.json`、`assets_change_package.json` | `test_project.py`、`test_assets.py`、`test_authoring_samples.py` |
| D04.27 | 生成可本地交换的待审变更包 | `project/diff_projects` 的 `change_package` + `verify_change_package`；`assets/change_package` build/verify 独立校验 | `project_diff_package.json`、`assets_change_package.json` | `test_project.py`、`test_assets.py`、`test_authoring_samples.py` |
| D04.28 | 支持同一项目两个本地版本对照 | `project/compare_versions` + `assets/compare_versions`：两版本身份保留、差异与 change_package | — | `test_project.py`、`test_assets.py` |
| D04.29 | 在导入差异时先核对来源版本 | `project/check_import_baseline`（缺 current/base_kind 错配/缺 package_sha256 fail-closed）+ `assets/import_baseline`：needs_rebuild / needs_manual_reconciliation | — | `test_project.py`、`test_assets.py` |
| D04.30 | 把已通过和待验证编辑分别标记 | `project/approval_marks` + `assets/approval_marks`：approved/pending/stale 与当前局部版本 | — | `test_project.py`、`test_assets.py` |
| D04.31 | 提供房间图和文本表的定向批量替换 | `project/batch_replace`（room_graph/texts 预览/apply）+ `assets/batch_replace`（asset refs/files 严格布尔与冲突校验） | — | `test_project.py`、`test_assets.py` |
| D04.32 | 让可复用子工程带明确导入范围 | `project/extract_subproject` + `assets/subproject_scope`：命名空间/前缀/资源归属/冲突检查 | — | `test_project.py`、`test_assets.py` |
| D04.33 | 记录模板版本更新对已有工程的影响 | `project/template_version_impact` + `assets/template_impact`：受影响节点/迁移候选/依赖变化 | — | `test_project.py`、`test_assets.py` |
| D04.34 | 建立清理未引用素材的只读清单 | `project/unused_assets` + `assets/unused_list`：只读未引用清单与引用闭包/候选 | — | `test_project.py`、`test_assets.py` |
| D04.35 | 提供章节或语种的独立导入演练 | `project/chapter_import_drill` + `assets/chapter_language_import`：章节/语种子集与完整工程对照、计划等价 | — | `test_project.py`、`test_assets.py` |
| D04.36 | 从三份作者输入构建同一完整计划 | `project/build_from_three_inputs`：roles/route/lang 统一适配层→project_files→同源 merge/diagnostics；缺省主语言按字典序、映射键排序归一 | `project_three_inputs.json` | `test_project.py`、`test_authoring_samples.py` |
| D04.37 | 验证文本导出、编辑、再导入的语义往返 | `localization/roundtrip`（文本表导出→编辑→再导入）+ `project/roundtrip_definition`（单定义往返等价） | `localization_roundtrip.json`、`project_roundtrip.json` | `test_localization.py`、`test_project.py`、`test_authoring_samples.py` |
| D04.38 | 用本地包重建含原创素材的工程 | `assets/rebuild_package`：本地包重建、哈希/尺寸/缺源/缺工具/不安全路径 fail-closed 诊断 | `assets_rebuild_package.json` | `test_assets.py`、`test_authoring_samples.py` |
| D04.39 | 给作者说明上新、翻译和恢复流程 | `README.md` §4/§5 + `checklist.md` §4：新工作区读入→审查→构建→预览→反向变更包恢复/撤回 walkthrough（JSON 级；真实磁盘恢复/撤销仍按 §9 待前台） | `samples/authoring/README.md`、`checklist.md` | `test_authoring_samples.py` 文档一致性 |
| D04.40 | 将可复用例交 F03 样例库 | `samples/authoring/` 16 成功请求 + 5 失败请求 + README/checklist + 本测试文件，带用法/输入/真实预期/局限 | `samples/authoring/**` | `test_authoring_samples.py` |

## 9. 局限与诚实说明

- **纯 JSON 无真实磁盘 I/O**：project/localization/assets 均不在磁盘上扫描工程目录、不写文件、不跑 Git/构建；调用方需把工程文件/文本/资源以 `files`、`asset` base64、defn 原文等参数传入。因此不验证文件系统权限、符号链接、编码 BOM 以外的真实文件异常；CLI 只读单个 `--value` 文件。
- **GML/引用扫描为轻量实现**：`project`/`assets` 对引用/素材 id 的处理基于传入文本与确定性字符串/规则/轻量扫描（非完整 GML 编译器/语法分析器），不覆盖所有实际 GML 语法；跨文件仅按约定布局与相对路径映射（如 `chapters/*.yaml|json`、`texts/<lang>.json`、`assets/catalog.json`），不兼容任意工程布局。
- **浏览器复验与工具链边界**：D04 初次交付批未做浏览器操作；2026-12-19 已用真实 Chrome（Playwright 驱动，headless；另有 IAB 可见窗口抽样）做自动化 E2E（342 项检查通过，见外层 24）并修复 favicon 404。未调用 UTMT、Steam、真实 `game.ios`、字体/图像渲染器或图像处理库（PNG 只用标准库解析签名/IHDR/CRC/zlib 与 base64 解码）；`layout_check` 的 `wrap`/`suggestion` 是 B03 同源静态模型推演，不代表真实游戏渲染或字体栅格结果；人工/AT 浏览器复验与真实工具链仍待验。
- **合成数据与确定性**：所有房间/角色/文本/资源/PNG/哈希均为原创合成占位，不声称对应真实游戏数据或可通关流程；`room_sample_*`/`obj_sample_marker`/`det_authoring_*` 等 ID 仅用于演示契约。README/测试中的 sha256 是当前实现下对合成输入的确定性结果，模块字段/排序若调整需同步更新测试与 README。
- **业务失败 vs 协议失败**：`ValidationError` 表示请求非法/不安全/不可处理（fail-closed）；部分 op 按设计在结果 JSON 中表达业务问题（如 `check_import_baseline` 不匹配返回 `ok:false + classification`、`rebuild_package` 缺源返回 `rebuilt:false + fail_closed:true`、`import_table` 返回 `clean:false + missing/moved`）。样例与 checklist 同时覆盖成功路径与 `ValidationError` 失败用例；不是所有“问题”都抛异常。
- **集成与维护口径**：本目录与 `authoring.py`/`cmds/authoring.py`/`server.py`/`workbench_assets/*` 已同批集成并由 `tests/test_authoring*.py` 覆盖；`commands.json`/生成文档/golden 已同步（104 action）。若后续调整字段/排序，应同步更新本目录 README/checklist 与测试断言。
- **测试与修复状态**：D04 新增 Python 测试 **199** 项（project 34 / localization 49 / assets 42 / authoring CLI 22 / HTTP 11 / samples 18 / UI 静态 23）与 Node **14** 项全部通过（全套 1253，`skipped=6`）。双席交叉审核 findings 已在提交前清偿（project 基线/变更包/非有限值/递归/路径/别名/动态导入，assets batch_replace 类型，localization 多来源歧义与 runtime_leak 上限，SPA 2MB 对齐，矩阵按任务册真实标题重排等；详见 CHANGELOG 与外层 22 实录）。
- **project 三输入键序与缺省主语言口径**：`build_from_three_inputs` 缺省 `primary_lang` 按语种代码字典序取首项（`sorted(langs)[0]`，不依赖输入键序；样例显式 `primary_lang:"zh"` 明确主语言）；`roles`/`doors` 以映射输入时按 ID 字典序归一化，列表输入保留列表顺序（列表顺序即执行序语义）。因此同一请求经 `sort_keys` 往返重排后 `primary_lang`/`defn_sha256`/`snapshot_sha256` 保持一致（见 `test_project` 键序稳定性断言与 `test_authoring_samples`）；`rooms`/`states` 等 YAML 字段顺序仍按归一化输出，不承诺与原输入文本逐字节相同。`table`/`translations`/`source_table` 是合法译文/底表来源；`defn_text`/`files` 与 `entries`/`texts`/`pairs`/`source`/`target` 等直接来源同时出现会 fail-closed（localization 多来源歧义拒绝）；project/assets 顶层未知字段当前忽略（纯内存只读，关键字段仍逐个校验），如需严格 allowlist 可在后续版本提出。
