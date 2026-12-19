# D03 可视推演收口样例、证据夹具与复验清单

本目录是 17 号计划 **D03 可视推演** 的收口样例包（D03.36–40 包准备），配套：

- 后端纯函数 `scripts/deterline/visual.py`（`build_view(request)`）；
- CLI `python3 run.py --action visual --value <request.json|defn.yaml> [--value2] [--json]`；
- 前端工作台 visual 视图与交互复验卡 `samples/visual/checklist.md`；
- 自动化只读验证 `tests/test_visual_samples.py`。

所有样例都是**纯 JSON 输入 → 版本化 JSON 输出**：不读取真实 Steam 目录/真实存档/game.ios，不启动游戏，不调用 UTMT，不执行任何写入命令。样例中的路径、哈希、文本均为明显合成值（如 `fixture_game.ios`、`"1"*64`、`"a"*64`）；定义原文来自仓库内原创样例工程 `samples/projects/`（保留原文与当前 sha256）。

## 1. 文件与覆盖的 D03 包

| 文件 | 类型 | 覆盖包 / 用途 |
| --- | --- | --- |
| `requests/paper_star_route.json` | route | D03.36–40 收口样例：3 房 4 门 / 6 状态 5 转换 |
| `requests/paper_star_route_diff.json` | route + `defn_text_b` | D03.36–40 收口样例：A/B 定义图差异（新增节点/边 + 改动节点） |
| `requests/tide_lamp_session.json` | session + `trace_b` | D03.36–40 收口样例：轨迹推进、save/reenter/load、提前触发 blocked 与分叉 |
| `requests/tide_lamp_session_flag.json` | session | D03.36–40 收口样例：`persistence=flag` 值域/投影码/fail-safe |
| `requests/paper_star_text.json` | text | D03.36–40 收口样例：中文 `\C` 选择行、overflow、缺字形 |
| `requests/demo_text_en.json` | text | D03.36–40 收口样例：英文 `pixel_ascii` 与行宽溢出 |
| `requests/text_control_errors.json` | text | D03.36–40 收口样例：`\C` 后紧跟 `/` 与选择行 >3 错误 |
| `requests/paper_star_room.json` | room | D03.36–40 收口样例：纵向滚动/静止视口、目标触发区重叠风险 |
| `requests/paper_star_room_bounds.json` | room | D03.36–40 收口样例：合成小尺寸触发 out_of_bounds/offscreen 演示 |
| `requests/paper_star_room_synthetic.json` | room | D03.36–40 收口样例：无尺寸时的 `synthetic_default` 警告 |
| `requests/bundle_sample.json` | bundle | D03.36–40 收口样例：多视图汇总、占位命令、限制说明 |
| `fixtures/diff_conflict.json` | diff | **D03.37**：storyline-compose 冲突证词，五类资源 + expected + 双向 links |
| `fixtures/diff_legacy.json` | diff | **D03.32**：`o7-diff/v0` / 旧键名兼容转换 |
| `fixtures/diff_incomparable.json` | diff | **D03.25**：缺 expected 的 evidence gap + sample_scope 不可并排 |
| `fixtures/diff_candidates.json` | diff | **D03.24**：两份候选 A/B 并排（`structured_b`） |
| `fixtures/receipt_full.json` | receipt | **D03.38**：build + apply(`undone`) + 派生 undo，指纹链连续 |
| `fixtures/receipt_interrupted.json` | receipt | **D03.38**：build + 失败 apply，undo 缺失与只读 next_steps |
| `checklist.md` | 人工复验卡 | **D03.40**：六视图 + bundle 前台交互复验步骤 |
| `tests/test_visual_samples.py`（仓库 `tests/`） | 自动化测试 | 读取全部样例并进程内调用 `visual.build_view` 校验 |

## 2. Schema 与只读语义

### 请求（`deterline.visual-request/v1`）

所有请求都是 UTF-8 JSON 对象，不含注释；`schema` 可省略或为 `null`，非空时必须等于 `deterline.visual-request/v1`（版本漂移以 `ValidationError` 拒绝）；`kind` 必须是 `route`、`room`、`session`、`text`、`diff`、`receipt`、`bundle` 之一。未知顶层键/未知 options 字段以 `ValidationError` 拒绝。

| kind | 必需顶层键 | 可选顶层键 | `options` 允许字段 |
| --- | --- | --- | --- |
| `route` | `kind`、`defn_text` | `schema`、`options`、`defn_text_b` | `start_room`、`goals`、`closed_doors`、`chapters`、`groups`、`collapse` |
| `room` | `kind`、`defn_text` | `schema`、`options`、`plan` | `room_sizes`、`viewport`、`base_map`、`geometry` |
| `session` | `kind`、`defn_text` | `schema`、`options`（仅 `{}`/省略，任何字段均拒绝）、`trace`、`trace_b` | 无 |
| `text` | `kind`、`defn_text` | `schema`、`options` | `npc`、`language`、`font`、`line_width`、`glyph_chars` |
| `diff` | `kind`、`structured` | `schema`、`expected`、`structured_b`、`sample_scope`、`sample_scope_b`、`links`、`plan` | 无 `options` 顶层键 |
| `receipt` | `kind`、`receipts` | `schema`、`options`、`stage` | `stage`（`build`/`apply`/`undo` 筛选；顶层 `stage` 等价） |
| `bundle` | `kind`、`requests` | `schema`、`title` | 无 `options` 顶层键 |

字段说明：

- `defn_text`：v2 定义 YAML 原文（字符串；不裁剪语义，不依赖 yaml 库解析请求），route/room/session/text 必需。
- `defn_text_b`（route）：第二份 v2 定义原文；出现时输出 `graph_diff`（节点/边增删改），A/B 共享 `options`。
- `options`：仅上表对应 kind 的合法字段；未列出的顶层字段会被拒绝。`session` 的 `options` 仅支持 `{}`/省略（无其他 options）；`bundle` 顶层无 `options`；`diff` 顶层无 `options`。
- `trace` / `trace_b`（session）：事件列表：`{"event":"trigger","npc":...,"answer":"yes"|"no"}`（选择 npc 必填 answer；纯对话 npc 禁带）、`{"event":"reenter","room":...}`、`{"event":"save"}`、`{"event":"load","code":...}`。`trace_b` 与 `trace` 逐步比较并给出 `compare.first_divergence` / `first_blocked_b`。`trace` 可为空列表；定义必须声明 `states` 才能模拟，无 states 时用 `route` 看 synthetic 任务链。
- `structured`（diff，**必需**）：O7 结构化差异（规范 `deterline.o7-diff/v1`）：`rooms`、`instances`、`strings.ops`、`code`、`fonts`、`vardeterline`、可选 `counts`/`patch_id`/`sample_scope`；兼容 `deterline.o7-diff/v0` 与旧键名，未知新 schema 拒绝。
- `expected`（diff）：期望资源集（五类 `rooms/instances/text/script/fonts` 或 `declared_structure`/`expected_resources` 适配形态）；缺省时状态为 `actual_only` 并记录 evidence gap（D03.25）。
- `structured_b`（diff）：第二候选结构化差异（A/B 并排，按 sample_scope 判定可比性）。
- `sample_scope` / `sample_scope_b`（diff）：采样范围对象/值（`sample_scope_b` 已在顶层白名单中支持；`sample_scope` 也接受 `{a,b}` 分支形态）；若与 A/B 内置 `sample_scope`、`structured_b.sample_scope` 或 `sample_scope_b` 不一致，标记不可比较并给出 resample 建议。
- `links`（diff）：`[{"ref": "<定义引用>", "resource": "<item id/ref 或文本键>"}]`，用于把差异项双向关联到 refs（如 `npcs.alpha`/`doors.to_turn_in`）。
- `receipts`（receipt，**必需**）：回执对象列表；识别 `deterline.storyline-build/v1|v2`、`deterline.storyline-apply/v1`、`deterline.storyline-undo/*`，兼容旧字段别名；apply `status:"undone"` + `undo_after_sha256` 自动派生 undo 阶段。
- `requests`（bundle，**必需**）：子视图请求列表（非空；不可嵌套 `kind:"bundle"`；上限 16 个请求；累计子视图 JSON 字节上限 8MB）；`title` 可选。
- `plan`（room/diff 可选）：room 可从 `storyline-plan` JSON 取房间尺寸；diff 可用 plan 丰富 refs。
- `stage`（receipt 顶层可选）：等价 `options.stage`。

规模/风险上限（只读 fail-closed，常量定义在 `scripts/deterline/visual.py`）：

- 请求体与定义：非 bundle 请求 canonical JSON 上限 `2*1024*1024` 字节（`MAX_VISUAL_REQUEST_BYTES = MAX_BUNDLE_REQUEST_BYTES = 2MB`；bundle 子请求在构建前逐个按同一 2MB 预检）；`defn_text` 上限 `512KB`（`MAX_VISUAL_DEFN_BYTES`）；rooms ≤512、npcs ≤2000、doors ≤2000、states ≤256（`MAX_VISUAL_ROOMS/NPCS/DOORS/STATES`）；单个 `prompt`/`yes_text`/`no_text` 字段 ≤200KB 且三字段文本总量 ≤200KB（`MAX_VISUAL_FIELD_BYTES` / `MAX_VISUAL_TEXT_TOTAL_BYTES`）；session 事件数 ≤1000（`MAX_VISUAL_TRACE_EVENTS`）；bundle.title ≤200 字符（`MAX_VISUAL_TITLE_CHARS`，先长度校验再 `_receipt_scrub` 脱敏，脱敏后仍超限拒绝）。
- bundle：最多 `MAX_BUNDLE_REQUESTS=16` 个子请求；子视图 JSON 累计上限 `8MB`（`data.views` 与顶层 `views` 镜像约 2 倍），超限拒绝。
- room 风险：每房最多 `MAX_ROOM_RISKS=500` 项；达到上限停止枚举并截断，`rooms.<alias>.risks_truncated:true`、`risks_total` 为已保留项数（截断时仍为 500，实际总数 ≥501 未继续枚举），同时在 `warnings` 写明截断。
- 底图：仅 `schematic`（`label` ≤200 字符）或严格校验的 `inline` PNG（`data_base64` 严格 base64、PNG 魔数、解码后 ≤1MB）；拒绝本地路径/URL/SVG。同一内联图按 sha256 去重，全量数据集中在 `data.base_maps`（`base_map_0`…），房间 `base_map` 仅携带 `ref` 与元数据（`kind/mime/ref/sha256/size_bytes`，**不含 `name`**；名称从 `data.base_maps[ref].name` 读取，也不在每房重复 `data_base64`）。
- diff/sample_scope：`sample_scope` 与 `sample_scope_b` 受请求体 2MB 上限约束；比较值以 canonical JSON 等值判断，不做模糊匹配。

### 输出（`deterline.visual/v1`，bundle 为 `deterline.visual-bundle/v1`）

所有 `build_view` 输出统一形状：

- `schema`：`deterline.visual/v1`；bundle 顶层为 `deterline.visual-bundle/v1`
- `kind`、`tool_version`、`input.sha256`（请求 canonical JSON sha256；route/room/session/text 另带 `defn_sha256`）
- `warnings`：兼容转换/缺省/不可比、规模截断、同名底图共享引用等可解释警告列表
- `legend`：`key/label/glyph/pattern/text` 列表，符号 + 纹理 + 文本三重编码；route 死路 `dead_end` 字形统一为 `■`（pattern `crosshatch`）
- `a11y`：`summary` 与 `encoding:"text+glyph+pattern，不只靠颜色"`
- `data`：各视图数据；bundle 另在顶层镜像 `title/views/commands/limitations/definition_sha256(s)`
  - route：`room_graph` 与 `task_graph` 均带 `groups`；`task_graph` 另有顶层 `cross_links`。每个 group 含 `id/label/members/member_refs/collapsed/external_edges/cross_links`；`cross_links` 项含 `id/ref/from/to/from_group/to_group`（task 项另带 `guarded/synthetic` 等键）。无 `options.chapters`/`groups` 时各含单个 `default` 组；`collapse` 标记 `collapsed:true`。
  - room：`data.base_maps` 是共享内联底图表（键 `base_map_0`…，值含 `kind/mime/name/sha256/size_bytes/data_base64`，按 sha256 去重；schematic 不入表）；每房 `base_map` 为 `{kind:"schematic",label}` 或 `{kind:"inline",ref,mime,sha256,size_bytes}`（**不含 `name`/`data_base64`**，名称从 `data.base_maps[ref].name` 读取；同 sha 不同声明名会 warning 并采用先注册 name）。每房另有 `camera_reference`（相机模型字段 + `viewport`/`scroll_bounds`/`empty_box_signature`；vertical-scroll 的 `empty_box_signature.relative_offset_px=[0,-max_y]`，static 为 `[0,0]`），以及 `risks_truncated`/`risks_total`（`risks_total` 为保留后项数；截断时=500，实际 ≥501 未继续枚举）。
  - session：步骤状态 `ok/info/blocked`、`steps`/`trace_b`/`compare` 等（结构见 4.3/4.4）。
  - text：每个字段（`prompt`/`yes_text`/`no_text`）带 `build_wrap` 对象（B03 同源自动折行模拟：`applied`/`mode:"b03-wrap"`/`line_width`/`pages`/`overflow_lines`/`changed`/`note`；仅定义 `cjk:true` 且 `language` 为 `zh`/`mixed` 时 `applied:true` 并给出折行后的 `pages`，否则 `applied:false`/`pages:[]` 并在 note 说明未应用；原始 `pages`/`controls` 不被改写）。`data.camera_model` 含 `coordinate_space:"view"`、`text_anchor`、`box_anchor`、`top_box_offset_y:55`、`bottom_box_offset_y:210`、`heart_rule`；`data.empty_box_signature` 含 `name/condition/relative_offset_formula/relative_offset_px`（文本视图级为 `null`）/`historical_reference`/`detectable_in_pure_model`/`note`；`overview.build_wrap_overflow_lines` 汇总模拟折行后的溢出数。
  - diff：`categories/counts/gaps/links`，有 `structured_b` 时含 `side_by_side`。
  - receipt：`stages/stage_order/hash_chain/backup_points/filter/conversion/unknown_receipts`。
  - bundle：`data` 与顶层镜像 `title/kind_order/views/commands/limitations/definition_sha256(s)`；`title` 经 `_receipt_scrub` 脱敏（绝对路径类 token 替换为 `<path>` 或 basename，长度 ≤200 字符），样例标题本身为纯合成中文标题，输出保持 `D03 收口样例 bundle（纯合成，三视图共用定义）`。

确定性：同一请求对象恒同输出（集合/列表均确定性排序，不读时钟、不读磁盘、无网络、无子进程）；请求对象不会被修改。只读：room 背景不接受本地路径/URL/SVG；receipt 路径一律脱敏为 basename；bundle 导出不含本机绝对路径，含占位 CLI 命令（`<request.json>`/`<defn.yaml>`/`<workspace>` 等）。CI/审核机器只需仓库与 Python 标准库，不需要游戏文件/UTMT 即可用 `visual --json` 复验本目录全部 JSON。

## 3. 运行方式

在仓库根目录执行（`visual` 只读给定输入文件，不读写游戏/存档路径）：

```bash
# 请求 JSON（六种视图与 bundle）
python3 run.py --action visual --value samples/visual/requests/paper_star_route.json --json

# 证据夹具
python3 run.py --action visual --value samples/visual/fixtures/diff_conflict.json --json
python3 run.py --action visual --value samples/visual/fixtures/receipt_full.json --json

# 直接用 v2 定义 YAML：默认构造 route 请求
python3 run.py --action visual --value samples/projects/paper_star/defn.yaml --json
# route A/B 对比：--value2 提供第二份 YAML
python3 run.py --action visual --value samples/projects/paper_star/defn.yaml --value2 <b_defn.yaml> --json
```

`--value` 文件以 `{`/`[` 开头时按请求 JSON 解析；否则按 v2 定义 YAML 构造默认 `route` 请求。`--value2` 仅对 YAML 定义对或 route JSON 补 `defn_text_b` 生效。`--json` 输出完整 versioned view；不带 `--json` 输出中文摘要。

## 4. 请求样例与预期要点

### 4.1 `paper_star_route.json`（route）

- `defn_text` = `samples/projects/paper_star/defn.yaml` 原文完整嵌入，sha256 `63902c0650b68cbe21ac47d53e4570f9764648d7ef3ba78917cb31a4588a5978`。
- `options`: `goals:["turn_in"]`、`closed_doors:[]`。
- 实际输出：`warnings:[]`；`room_graph` 3 节点 / 4 边（4 门均成对双向）、`start:"start"`、`goals:["turn_in"]`、可达房间 `pickup/start/turn_in`、无不可达/死路；`task_graph` 6 状态 `not_started/accepted/rejected/carrying/delivered/thanked`、5 转换、`initial:"not_started"`、终态目标 `["rejected","thanked"]`、`dead_ends:["rejected","thanked"]`。`room_graph.groups` 与 `task_graph.groups` 均因未提供 `options.chapters`/`groups` 而只含一个 `default` 组（task 组含全部 6 状态，`member_refs` 为 `states.*`，`collapsed:false`），`external_edges`/`cross_links` 为空；`task_graph.cross_links` 为空列表。`legend` 的 `dead_end` 统一为字形 `■`（pattern `crosshatch`）。
- 手工改 `closed_doors`（如 `["back_to_start"]`）可验证闭门不可达/死路推演；在原始请求 `options` 中加入 `chapters`/`groups` 映射与 `collapse`（如把状态分到两组并折叠其中一组），`task_graph.groups[].cross_links` 与顶层 `task_graph.cross_links` 会列出跨组 transition（含 `id/ref/from/to/from_group/to_group/guarded`）。

### 4.2 `paper_star_route_diff.json`（route + `defn_text_b`）

- `defn_text` 同上 A；`defn_text_b` 是合法 v2 变体（sha256 `31e46f3fe44a0bd937f0dba7ce184469c1d61390e357107ca31ded844962fe1c`）：新增房间 `secret: room_ruins3`、新增门 `to_secret`（`pickup -> secret`）并追加 `order` 项 `- door:to_secret`、把 `states.delivered.code` 从 4 改为 5。
- 实际输出 `graph_diff.counts`: `added_nodes:1`（`rooms.secret`，可达且死路）、`added_edges:1`（`doors.to_secret`，directed）、`changed_nodes:1`（`states.delivered` 的 `code:{a:4,b:5}`）、`removed_nodes/removed_edges/changed_edges` 均为 0；`warnings:[]`。

### 4.3 `tide_lamp_session.json`（session + `trace_b`）

- `defn_text` = `samples/projects/tide_lamp/defn_zh.yaml` 原文完整嵌入，sha256 `70c0c8f84a3cde9368350779ec993554d933dcba4cb805106f33c0d2bbc30573`。
- `trace`（7 事件）：`trigger letter yes` → `save` → `reenter lighthouse` → `load` → `trigger letter yes` → `trigger keeper yes` → `save`。实际 `final_state:"lit"`、`first_blocked:null`、步骤状态 `ok/info/ok/info/ok/ok/info`；save/load 在 `session` 持久下带“无存档投影/会话态丢失回 initial”诊断（status=`info`），`reenter` 重建 once 实例。
- `trace_b`（6 事件）：首步提前 `trigger keeper yes`（当前态 `chapter1`，守卫要求 `carrying`）→ `blocked`，随后 `letter yes` → `save` → `reenter lighthouse`（重臂 keeper）→ `keeper yes` → `save`，`final_state:"lit"`。`first_blocked` 为 step 1 / index 0，`link:"npcs.keeper"`；`compare.first_divergence` = index 0 / step 1 / field `state` / `a:"carrying"` / `b:"chapter1"`，事件 `trigger npc=letter answer=yes` vs `trigger npc=keeper answer=yes`；`first_blocked_b` 同首步 blocked。

### 4.4 `tide_lamp_session_flag.json`（session，合成定义）

- 内嵌纯合成 v2 定义（`patch_id: det_visual_flag_sample`、`flag_id: 505`、`persistence: flag`、状态 `idle=10`/`started=20`/`declined=30`，房间 `room_sample_camp`、npc `guide`）。全为虚构，不是游戏数据。
- `trace`：`trigger guide yes` → `save` → `load`（继承上次存档码 20）→ `load code=999`。实际 `final_state:"idle"`、`first_blocked:null`、步骤状态 `ok/ok/ok/info`；step 1/2/3 投影 `flag_code=projected_code=20`，step 4 非法码 999 触发 fail-safe 回 `idle`（`flag_code=10`，带诊断）；`value_domains.flag_code:[10,20,30]`、`value_domains.projected_code:[10,20,30,null]`、`state:["declined","idle","started"]`。

### 4.5 `paper_star_text.json`（text）

- `defn_text` 同上 paper_star；`options`: `language:"zh"`、`font:"typer31_cjk"`、`line_width:23`、`glyph_chars` 给出除 `星`、`谜` 外的纸星样例可见 CJK 字符与标点（故意缺 2 字）。
- 实际输出：`overview.npc_count:4`、`overflow_lines:2`、`build_wrap_overflow_lines:2`、`error_count:0`、`choice_invalid:[]`；两处溢出为 `requester.prompt` 与 `star.prompt` 的 `Yes No` 选择行（可见长度 30 > 23，行索引 2）。`missing_glyphs` 非空：`星` 出现在 requester prompt/yes_text、star prompt/yes_text、receiver prompt、courier prompt；`requester.yes_text` 首行同时缺 `谜`（`["星","谜"]`）。`warnings:[]`（已提供 glyph_chars）。
- 对应 `yes_text` 含长句与 `&` 换行；`/%%` 末页终止、`\C` 选择标记、`\F`/`\E` 头像/表情、`^N` 暂停等控制序列逐 token 列出在 `controls`，每字段带 `preview_identity`。
- **B03 自动折行模拟**：每个字段（`prompt`/`yes_text`/`no_text`）均带 `build_wrap` 对象：`applied:true`、`mode:"b03-wrap"`、`line_width:23`、`pages`（与 `pages` 同结构，由 `storyline.commands._wrap_text_for_box` / `cjk_wrap_text` 同源规则生成）、`overflow_lines`、`changed`、`note`。纸星样例中全部字段 `changed:false`（选择行/显式 `&`/`/%%` 保留，未触发改写），`requester.prompt` 与 `star.prompt` 的 `build_wrap.overflow_lines` 各为 1，其余字段为 0，合计 `overview.build_wrap_overflow_lines:2`；原始 `pages`/`controls` 不被改写。
- **D03.18 相机模型 / 空框签名**：`data.camera_model` = `{coordinate_space:"view", text_anchor:"创建时 view 锚定（dialoguer Create）", box_anchor:"当前 view（d==0 顶框 55 / d!=0 底框 210，公式 view_y+55+155*(d!=0)）", top_box_offset_y:55, bottom_box_offset_y:210, heart_rule:...}`；`data.empty_box_signature` = `{name:"rolling-view writer freeze", condition:"创建到绘制间 view 发生滚动", relative_offset_formula:"创建时 view - 当前 view", relative_offset_px:null（文本视图级）, detectable_in_pure_model:true, historical_reference:"R-41/16 实录 载入即触发空框/底框红心 155px 偏移", note:"静态推演；实机待验"}`。

### 4.6 `demo_text_en.json`（text）

- `defn_text` = `samples/projects/tide_lamp/defn_en.yaml` 原文完整嵌入，sha256 `515eec3cccbb9c24528ff5189c9a966d22cb3ee8bfa43303c6a34f4e9a47470d`。
- `options`: `language:"en"`、`font:"pixel_ascii"`、`line_width:35`。
- 实际输出：`overview.npc_count:2`、`overflow_lines:5`、`build_wrap_overflow_lines:0`、`error_count:0`、`choice_invalid:[]`、`warnings:[]`；溢出为 letter.prompt(line0 长45)、letter.no_text(36)、keeper.prompt(line0 39)、keeper.yes_text(line0 43)、keeper.no_text(48)。ASCII 覆盖齐全，`missing_glyphs` 各行为 `[]`。`build_wrap.applied:false`（定义 `cjk` 未开启且 `language:"en"`，note 说明未应用 B03 折行、`pages:[]`）；`camera_model` 的 `top_box_offset_y:55`/`bottom_box_offset_y:210` 与空框签名说明同 4.5。

### 4.7 `text_control_errors.json`（text，合成定义）

- 内嵌纯合成定义 `det_visual_text_error`（单房间 `room_sample_hub`、单 npc `guide`）；`options`: en/pixel_ascii/line_width 23。
- 实际输出：`overview.error_count:2`、`choice_invalid:["guide.prompt"]`、`overflow_lines:1`、`build_wrap_overflow_lines:0`；`guide.prompt` 的 errors 同时命中 `\C 后紧跟 /` 真雷与“choice 共 4 行超过 3 行限制”，`choice.valid:false`、`line_count:4`；`warnings:[]`。合成定义 `cjk:false` 且 `language:"en"`，字段 `build_wrap.applied:false`、`pages:[]`、note 说明未应用；`camera_model`/`empty_box_signature` 结构同 4.5。

### 4.8 `paper_star_room.json`（room）

- `defn_text` 同上 paper_star；`options.room_sizes` 为**样例合成尺寸** `start:[320,480]`、`pickup:[320,480]`、`turn_in:[320,240]`（不代表真实游戏索引尺寸），`viewport:[0,0,320,240]`，`base_map` 为 schematic 原创示意框（无真实背景图）。
- 实际输出：`warnings:[]`，`size_source:"options"`，`stats:{rooms:3,npcs:4,doors:4,risks:4,synthetic_default_rooms:0}`；`start`、`pickup` 为 `vertical-scroll`（h=480>240，滚动边界 `max_y:240`），`turn_in` 为 `static`。风险 4 项均为 `overlap`：`pickup` 中 `star` 分别与 `back_to_start`、`to_turn_in` 门触发区重叠；`turn_in` 中 `receiver`/`courier` 触发区（圆心距 70 < 半径和 110）重叠、`receiver` 与 `back_to_pickup` 门触发区重叠。`data.base_maps:{}`（schematic 不入共享表），每房 `base_map` 仅 `{kind:"schematic",label}`；每房 `risks_truncated:false`、`risks_total` 分别为 start 0 / pickup 2 / turn_in 2。
- 相机参考（D03.18）：每房 `camera_reference` 含与 text 同源的相机模型（`top_box_offset_y:55`、`bottom_box_offset_y:210`、`heart_rule` 等）+ `viewport`/`scroll_bounds`/`empty_box_signature`；纵滚房 `start`/`pickup` 的 `empty_box_signature.relative_offset_px:[0,-240]`（`max_y=240`），`turn_in` 为 `[0,0]`，`coordinate_space:"view"`。

### 4.9 `paper_star_room_bounds.json`（room，越界演示）

- 与 4.8 同定义，但 `options.room_sizes.start` 故意设为合成值 `[220,300]` 以演示越界（**演示参数，不对应游戏**）。
- 实际输出：`risks` 共 10 项；`start` 6 项：`npcs.requester`(`x=220` 越界)、`doors.to_pickup`(`y=420`)、`doors.back_to_start` spawn(`y=320`) 各出 `out_of_bounds` + `offscreen`；`pickup` 与 `turn_in` 的各 2 项 `overlap` 同 4.8；`warnings:[]`。`start` 的 `camera_reference.empty_box_signature.relative_offset_px:[0,-60]`（`max_y=300-240=60`），`pickup` 为 `[0,-240]`，`turn_in` 为 `[0,0]`；各房 `risks_truncated:false`。

### 4.10 `paper_star_room_synthetic.json`（room，synthetic_default）

- 与 4.8 同定义，不提供 `options.room_sizes`/`plan`。
- 实际输出：3 个房间均 `size:[320,240]`、`size_source:"synthetic_default"`，`warnings` 3 条（逐房间提示“需真实 plan 或 options.room_sizes 才能回查真实索引尺寸”）；`stats.synthetic_default_rooms:3`、`risks` 共 10 项（`start` 的 `out_of_bounds/offscreen` 6 项 + `pickup`/`turn_in` 的 `overlap` 4 项）。注意这是缺省尺寸推演而非真实尺寸。默认视口 `[0,0,320,240]` 使 3 房均 `static`，`camera_reference.empty_box_signature.relative_offset_px` 全为 `[0,0]`；各房 `risks_truncated:false`。

### 4.11 `bundle_sample.json`（bundle）

- 纯合成共用定义 `det_bundle_sample`（单房间 `hub`/单 npc `greeter`/状态 `idle→greeted`，sha256 `deea396e5051810fb618aa6fca11a0467664c60acc0c6fe7005ab1eb53348880`）；`requests` 含 route/session/text 三个子视图；`title` 为已脱敏的中文合成标题 `D03 收口样例 bundle（纯合成，三视图共用定义）`（后端对 `title` 先做 ≤200 字符校验再 `_receipt_scrub`，替换任何绝对路径类 token；样例无路径故原样回显）。
- 实际输出：顶层 `schema:"deterline.visual-bundle/v1"`，`data.kind_order:["route","session","text"]`、3 个子视图（各自保留 `deterline.visual/v1` schema/legend/a11y）、`commands` 3 条只读占位命令（均含 `<request.json>`，无本地绝对路径）、`limitations` 4 条（明确纯 JSON/不读游戏文件/不调用 UTMT/路径 basename）、`definition_sha256` 为单一共享定义 sha（非 null），`warnings:[]`。
- 子视图新字段同样适用于 bundle 内的 route/text：含 `task_graph.groups`/`cross_links`、死路 legend `■`、text 的 `build_wrap`/`camera_model`/`empty_box_signature`。

## 5. 证据夹具与预期要点

所有夹具哈希均为合成占位（`"1"*64`、`"2"*64`、`"a"*64`、`"b"*64`），路径仅 basename（`fixture_game.ios`、`fixture_product.ios`、`fixture_workspace`、`fixture_game.ios.bak.20261218`），不含真实用户名/绝对路径/真实游戏数据。

### 5.1 `fixtures/diff_conflict.json`（D03.37，kind diff）

- O7 `deterline.o7-diff/v1` 形态含 rooms changed（`room_ruins4`）+ added/removed、instances added/removed、strings ops（add/change）、code added/changed/removed、fonts added/changed，以及 `patch_id: det_conflict_fixture`、`vardeterline`、`counts`、`sample_scope`（合成 o7-diff 范围）。
- `expected` 五类齐全；`links` 显式关联 `npcs.alpha`/`npcs.beta`/`doors.to_turn_in`，同时字符串键 `det_conflict_fixture_*` 会自动推断出 `npcs.alpha`/`npcs.beta`/`npcs.delta`/`npcs.gamma`。
- 实际输出：`expected_present:true`、`gaps:[]`、`warnings:[]`；`counts`：rooms matched 3；instances matched 2 / extra 1 / missing 1；text matched 2 / extra 1 / missing 1；script matched 2 / extra 1；fonts matched 2（合计 matched 11、extra 3、missing 2）。`links.by_ref` 含 `npcs.alpha`、`npcs.beta`、`doors.to_turn_in`（及自动推断的 delta/gamma），`links.by_item` 16 项、`pairs` 7 条；所有差异项带 `status`/`action`/`refs`（`refs` 可为空列表），关联到定义的项（如 `room_ruins4`、文本项、`gml_Script_conflict_alpha_step`、带 `doors.to_turn_in` 的实例行）可按 ref 定位；`expected`/`actual` 载荷可展开核对（部分带 `detail`）。

### 5.2 `fixtures/diff_legacy.json`（D03.32，kind diff）

- `structured.schema:"deterline.o7-diff/v0"` 并使用旧键名 `rooms_changed`、`instances_added`、`instances_removed`、`strings_ops`、`code_added`、`code_changed`、`fonts_changed`；`expected` 用规范五类匹配全部 actual。
- 实际输出：`conversion_applied:true`、`conversion` 8 条（1 条 schema v0→v1 + 7 条旧键重命名）、`warnings` 8 条逐条说明旧版兼容；`counts` 全部 matched（rooms1、instances1、text1、script2、fonts1，共 6），`gaps:[]`。

### 5.3 `fixtures/diff_incomparable.json`（D03.25，kind diff）

- A/B 各自 `sample_scope` 不同（`fixture_scope_a` vs `fixture_scope_b`），且**故意不提供 `expected`**。
- 实际输出：`expected_present:false`、`warnings` 2 条（sample_scope 不一致不可并排 + 存在 actual_only 类别证据缺口）；`gaps` 6 条：五类各一条 `evidence_gap`（附 resample 补采说明）+ `side_by_side` 的 `sample_scope_mismatch`；`side_by_side.comparable:false`、`reason:"sample_scope 不一致"`；五类 counts 均 `actual_only:1`；所有 items 状态为 `actual_only`。不会假装可比较或编造 matched。

### 5.4 `fixtures/diff_candidates.json`（D03.24，kind diff）

- `structured` = 候选 A（新增房间/实例、text/code/fonts added 等），`structured_b` = 候选 B（不同房间/实例、code/fonts changed 等）；`expected` 对应候选 A。
- 实际输出：`expected_present:true`、`gaps:[]`、`warnings:[]`；A 对 expected 全部 matched（6 items）；`side_by_side.comparable:true`、`only_a`/`only_b` 五类均列出差异资源（如 `only_a.rooms:["room_ruins1","room_ruins5"]`、`only_b.rooms:["room_ruins0","room_ruins2"]`），A/B 并排计数 `counts[cat].a/b/delta` 可读。

### 5.5 `fixtures/receipt_full.json`（D03.38，kind receipt）

- 两份回执：build `deterline.storyline-build/v2`（baseline `"1"*64`、product `"2"*64`、defn `"a"*64`、semantic `"b"*64`、ops/o7 evidence）+ apply `deterline.storyline-apply/v1`（`status:"undone"`、before/baseline `"1"*64`、after/product `"2"*64`、`undo_after_sha256:"1"*64`、`backup:"fixture_game.ios.bak.20261218"`、`backup_sha256:"1"*64`）。路径均为 basename。
- 实际输出：`stage_order:["build","apply","undo"]`、状态 `ok/undone/undone`（undo 由 apply `status:"undone"` 自动派生，`derived_from` 标注在 undo stage）；`hash_chain` baseline/before=`"1"*64`、after/product=`"2"*64`、undo_after=`"1"*64`；`continuity` 4/4 全 `ok:true`（build_baseline==apply_baseline、apply_before==build_baseline、apply_after==product_sha256、undo_after==before）；`backup_points` 1 项 `fixture_game.ios.bak.20261218`（sha `"1"*64`，source `apply.backup`）；三阶段 `commands` 各含 2 条只读占位 CLI 建议，`next_steps` 均为空；全局 `warnings:[]`；无绝对路径。

### 5.6 `fixtures/receipt_interrupted.json`（D03.38，kind receipt）

- build `deterline.storyline-build/v2`（baseline `"1"*64`、product `"2"*64`）+ apply `deterline.storyline-apply/v1`（`status:"error"`、`error` 合成演示、缺 `after_sha256`/`undo_after_sha256`、缺 backup）；无 undo 回执。
- 实际输出：`stage_order:["build","apply","undo"]`、状态 `ok/error/missing`；`continuity` 2/4 通过（前两项 true，缺 after/undo_after 的两项 `ok:false` 并写明不可核对）；`hash_chain.after:null`、`undo_after:null`、`backup_points:[]`；`apply.next_steps` 2 条（“回执含 error：修复后重新执行 apply 阶段…” + 确认备份 basename/sha256），`undo.next_steps` 2 条（“补齐 undo 阶段回执…” + `storyline-undo` 占位命令），均注明“工作台只读解释，实际操作回前台 CLI；不执行”；全局 `warnings` 1 条（apply 缺 backup/undo_backup 字段，无法列出备份点）。

## 6. 约定与假设

- 嵌入的 `defn_text` 逐字复制自 `samples/projects/...`，不裁剪语义；测试文件用只读对比确认与源文件一致（sha256 见各节）。B 变体是独立的合法 v2 定义文本，不修改仓库样例工程。
- 不安装/不导入第三方 YAML 库；请求内 `defn_text` 是纯字符串字段，样例 JSON 中只有 JSON 转义，无注释。
- room 样例的尺寸/视口/越界参数均为**演示用合成值**，不声称是真实房间索引尺寸或游戏内可走性；实机背景/走位/滚屏待前台验证。
- 输出中的所有 `refs`/路径/哈希均为合成或定义引用（例如 `npcs.alpha`、`rooms.start`、`states.delivered`），不是真实存档或游戏资源；receipt 的路径字段只保留 basename。
- 当前样例与断言已按 `scripts/deterline/visual.py` 实际实现核对（`route.room_graph`/`task_graph` 及其 `groups`/`cross_links`、`room.rooms`/`entities`/`base_maps`/`camera_reference`/`risks_truncated`/`risks_total`、`text.npcs`/`build_wrap`/`camera_model`/`empty_box_signature`、`diff.links{by_item,by_ref,pairs}` 与 `sample_scope_b` 白名单、`receipt.hash_chain{continuity,backup_points}`、bundle 标题脱敏与规模上限）；若后端后续调整字段名，以更新后的 `tests/test_visual_samples.py` 与本节数值为准。

## 7. D03.34 实测记录（纯函数 / 布局耗时，非浏览器 DOM/绘制）

- 测量日期：2026-12-18（UTC+8）；本机 macOS 26.6.2（Darwin arm64，Apple Silicon）；Node `v24.21.0`；Python `3.14.5`（`/opt/homebrew/bin/python3`，`macOS-26.6.2-arm64-arm-64bit-Mach-O`）。
- **边界声明**：下表仅为纯函数/布局算法耗时（`workbench_assets/model.js` 的 `visualGraphLayout` 与 `visual.py` 的 `build_view` 进程内调用），**不代表浏览器 DOM/SVG 绘制耗时或真实 UI 响应时间**。2026-12-19 已用真实 Chrome（Playwright 驱动，headless）完成自动化 E2E（281 项检查通过；合成 31 节点 route 首屏往返 177.0 ms、DOM 渲染 1.2 ms，见外层 `AUDIT_2026-11-07/24-工作台真实浏览器E2E复验-2026-12-19.md`）并修复 favicon 404；人工/辅助技术前台复验仍按 `checklist.md` 为待验卡；未启动游戏/UTMT，未读写真实 Steam/存档/game.ios。
- 可复跑命令（只读；Node 需可用，Python 加 `PYTHONDONTWRITEBYTECODE=1` 避免写 `__pycache__`）：

```bash
# 1) 确定性图布局：40 / 200 节点链式图（4 组 group 轮转），warmup 5 + 50 次取 median
node -e '
const M = require("./scripts/deterline/workbench_assets/model.js");
function makeGraph(n) { const nodes = []; for (let i=0;i<n;i++) nodes.push({id:"n"+i,label:"node-"+i,group:"g"+(i%4)}); const edges=[]; for (let i=0;i+1<n;i++) edges.push({id:"e"+i,from:"n"+i,to:"n"+(i+1)}); return {nodes,edges}; }
function median(xs){const s=xs.slice().sort((a,b)=>a-b); const m=s.length>>1; return s.length%2?s[m]:(s[m-1]+s[m])/2;}
for (const n of [40,200]) {
  const g=makeGraph(n); for(let i=0;i<5;i++) M.visualGraphLayout(g.nodes,g.edges,{maxCols:8});
  const samples=[];
  for(let i=0;i<50;i++){ const t0=process.hrtime.bigint(); const out=M.visualGraphLayout(g.nodes,g.edges,{maxCols:8}); const t1=process.hrtime.bigint(); if(out.nodes.length!==n) throw new Error("bad"); samples.push(Number(t1-t0)/1e6); }
  const s=samples.slice().sort((a,b)=>a-b);
  console.log(JSON.stringify({nodes:n,edges:g.edges.length,runs:50,min_ms:+s[0].toFixed(3),median_ms:+median(samples).toFixed(3),p95_ms:+s[Math.floor(0.95*(s.length-1))].toFixed(3),max_ms:+s[s.length-1].toFixed(3)}));
}
'

# 2) Python build_view：paper_star route / room / text，warmup 3 + 50 次取 median（含输入/输出指纹）
PYTHONDONTWRITEBYTECODE=1 /opt/homebrew/bin/python3 - <<'PY'
import sys, json, time, hashlib, platform, statistics
sys.path.insert(0, "scripts")
from deterline import visual
def canonical(v): return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
for name in ["paper_star_route.json", "paper_star_room.json", "paper_star_text.json"]:
    raw = open("samples/visual/requests/" + name, "rb").read()
    req = json.loads(raw)
    req_sha = hashlib.sha256(canonical(req).encode()).hexdigest()
    for _ in range(3):
        visual.build_view(json.loads(canonical(req)))
    samples = []; view = None
    for _ in range(50):
        t0 = time.perf_counter()
        view = visual.build_view(json.loads(canonical(req)))
        t1 = time.perf_counter()
        samples.append((t1 - t0) * 1000)
    out_sha = hashlib.sha256(canonical(view).encode()).hexdigest()
    s = sorted(samples)
    print(json.dumps({
        "file": name,
        "file_sha256": hashlib.sha256(raw).hexdigest(),
        "request_sha256": req_sha,
        "input_sha256": view["input"]["sha256"],
        "output_canonical_sha256": out_sha,
        "runs": 50, "min_ms": round(min(samples), 3),
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(s[int(0.95 * (len(s) - 1))], 3),
        "max_ms": round(max(samples), 3)}, ensure_ascii=False))
PY
```

### 7.1 `visualGraphLayout` 实测（Node v24.21.0 / arm64）

| 节点 | 边 | 次数 | min (ms) | median (ms) | p95 (ms) | max (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| 40 | 39 | 50 | 0.020 | 0.024 | 0.065 | 0.290 |
| 200 | 199 | 50 | 0.084 | 0.097 | 0.226 | 0.393 |

### 7.2 `build_view` 实测（Python 3.14.5 / arm64 / 进程内纯函数）

| 请求文件 | 文件字节 sha256 | 请求 canonical sha256（= `input.sha256`） | 输出 canonical sha256 | 次数 | min (ms) | median (ms) | p95 (ms) | max (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `paper_star_route.json` | `a9804fda06000dc1146e2cae264544ed0eaa9d89fd4f1f9f046c0214be9a22a7` | `a390ac35eec7607ffa01bfae06dbb389573f59ccb35d4fcbf1d8f05e91a62d20` | `383193f2788dd0eba630031a4832420157e26869c8440c3dafca627b2bd81fa7` | 50 | 0.238 | 0.243 | 0.256 | 0.319 |
| `paper_star_room.json` | `793faf2824605f07dc561d1fb3e37805b52d70718b5bdeb06ac5a7bd1c61a58b` | `4032b60f1c8c1d053c996d369f8157187522fbbf9aadbe3a8f54f11e0e551848` | `d3d735b73a18653585820089bfd135a1035f40c56277ceae807d4e91b9eea9fb` | 50 | 0.267 | 0.269 | 0.284 | 0.364 |
| `paper_star_text.json` | `978ee7c66671775c88e80fe3fa728648dbdd6604378712f38c064a8979ae0fd9` | `25901150fbaaed6a6193df3d7fa1a742edf6c02ae66ba1693cba4a9f59971c45` | `1a24433cdd311fff5cd4210e9a3b8598a374a7ed04966cfae357bdef4e22078c` | 50 | 0.447 | 0.456 | 0.502 | 0.522 |

说明：`output_canonical_sha256` 是当前实现对样例请求的完整输出指纹（字段/排序全确定性），可复跑核对；若后端字段调整，该指纹会变化，以当时实现与 `tests/test_visual_samples.py` 为准。以上耗时仅为本机单次纯函数调用中位数，不代表真实浏览器中 JSON 解析、DOM 构造、SVG 绘制与布局耗时的总量；2026-12-19 真实 Chrome 自动化 E2E 的 DOM 渲染读数（31 节点 1.2 ms）见外层 24；人工/AT 前台复验仍为待验卡（见 checklist §9/签收表）。
