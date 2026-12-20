# D03.40 可视推演交互复验清单（真实 Chrome 自动化 E2E 已跑；人工/AT 待验卡）

> **证据边界（如实声明）**：本清单用于真实浏览器/人工复验工作台 visual 交互。2026-12-19 已用真实 Chrome（Google Chrome 159.0.8154.107，Playwright 1.60 驱动，headless；另有 ZCode IAB 可见窗口抽样）完成自动化 E2E：**281 项检查全部通过**（六视图、原始请求 JSON、文件/PNG 底图上传、错误态、导出下载、剪贴板、偏好恢复、键盘定位、375/640/768/1280 响应式、31 节点性能），详见外层 `AUDIT_2026-11-07/24-工作台真实浏览器E2E复验-2026-12-19.md`；同时修复页面加载 `/favicon.ico` 404 控制台报错。下列清单保留为**人工/辅助技术复验卡**：自动化勾选不等同人工视觉对比度/屏幕阅读器/真实游戏实机验收。原有自动化证据还包括 JSON 数据形状、CLI 静态输出、HTTP 接口/静态资源/安全边界与纯函数模型测试（`tests/test_visual.py`、`tests/test_visual_samples.py`、`tests/test_visual_http.py`、`tests/test_visual_ui.py`、`tests/workbench_visual_model_test.js`）。下列“预期”来自后端输出与样例夹具，实际 DOM 文案/布局以最终前端为准，人工复验时逐条观察并记录偏差。
>
> **两条输入路径（先区分再操作）**：
> 1. **常规 UI 步骤**：工作台 visual 面板按当前载入的模型（demo 或 `--value samples/projects/paper_star` 等）由控件构造请求，点击 `#visualRefresh`「刷新当前视图」；适合 paper_star 模型的 route / room / text / session、diff 手工粘贴 `structured` 等字段、receipt 文件选择。
> 2. **高级原始请求 JSON 步骤**：把**完整请求 JSON**（如 `samples/visual/requests/paper_star_room.json`、`paper_star_route_diff.json`、`bundle_sample.json` 或 `samples/visual/fixtures/*.json`）粘贴进 `#visualRequestJson` 文本域，再点击 `#visualRequestApply`。该路径会按请求自带 `kind`/`defn_text`/`options` 等字段构建视图，不改项目文件；**需要样例里的 `room_sizes`/`plan`、route `chapters`/`groups`/`collapse`、`defn_text_b`、`trace_b`、完整差分夹具的 `sample_scope`/`plan` 或 bundle `requests`/`title` 时使用此路径**。原始请求 JSON 解析/字段错误应在页内显示可读中文错误，不写盘。
>
> **安全约束**：全流程只访问本机回环 `127.0.0.1:8765`，不读取/不写入真实 Steam 目录、真实存档、真实 `game.ios`，不启动游戏，不调用 UTMT；工作台 visual 视图只做只读展示与占位命令文本，不执行写入命令。所有合成夹具路径/哈希/文本均为虚构演示值。

## 0. 启动与前置准备

- [ ] 启动工作台（demo 模式，纯离线合成数据；默认模型 `det_workbench_demo`，两房两 NPC）：
  ```bash
  python3 run.py --action workbench
  ```
- [ ] 或打开样例工程目录（正常步骤可读取 `paper_star`/`tide_lamp` 模型）：
  ```bash
  python3 run.py --action workbench --value samples/projects/paper_star
  # 可选：指定端口
  python3 run.py --action workbench --value samples/projects/paper_star --port 8765
  ```
- [ ] 终端确认输出包含：地址 `http://127.0.0.1:<port>/`（仅绑定 `127.0.0.1`/localhost，本机回环）、模式说明、以及“不调用 UTMT、不启动游戏；导出 YAML 与 CLI 命令文本需前台执行”。
- [ ] 浏览器打开 `http://127.0.0.1:8765/`；确认没有外部网络请求（DevTools Network 仅本地资源/本机 API）。
- [ ] 打开 visual/可视推演面板；确认新版**高级原始请求 JSON**控件存在：`#visualRequestJson` 多行文本域 + `#visualRequestApply` 按钮；把 `samples/visual/requests/paper_star_room.json` 整个文件内容粘进 `#visualRequestJson`，点击 `#visualRequestApply`，确认按请求自身 kind（room）生成只读视图且报告/状态栏没有“未知顶层字段”错误；同时确认没有写盘或修改项目 YAML。
- [ ] 原始请求 JSON 失败关闭：在 `#visualRequestJson` 粘贴坏 JSON（或缺 `kind`/未知 `kind`/未知顶层字段）后点击 `#visualRequestApply`，确认页内出现可定位中文错误、不发送伪造视图、不写盘；清空/恢复文本域后可继续正常操作。
- [ ] 记录环境：浏览器/版本、视口尺寸、缩放比例、测试日期（见文末签收表）。

## 1. route（房间图 + 任务图 + 候选图差异）

**常规路径**：打开 `--value samples/projects/paper_star`（或打开任意 v2 模型后切到 route），在 route 控件设置起点/目标/关闭门后点击 `#visualRefresh`。**样例精确路径**：把 `samples/visual/requests/paper_star_route.json` 粘进 `#visualRequestJson` → `#visualRequestApply`。两条路径的房间/任务数据应与下表一致。

- [ ] 房间图显示 3 个房间节点（`start` / `pickup` / `turn_in`）、4 条门边（`to_pickup`、`back_to_start`、`to_turn_in`、`back_to_pickup`），4 门均显示为双向（`↔`/double-arrow 纹理 + 文本，而非仅颜色）。
- [ ] 起点 `start` 有 `▶`/solid 文本标记；目标 `turn_in` 有 `★`/double 标记；无不可达/死路（与输出一致）。
- [ ] 任务图显示 6 个状态节点（`not_started` 初始、`accepted`、`rejected`、`carrying`、`delivered`、`thanked`）、5 条转换边；`rejected` 与 `thanked` 终态/死路有明确文本与统一死路字形 `■`（crosshatch 纹理，legend `dead_end` 也应为 `■`）；`delivered` 带 `code:4` 注释/字段。
- [ ] 切 tab/视图切换：在 route/room/session/text/diff/receipt 间用鼠标与键盘切换，面板内容/滚动位置/请求不丢失（或按设计明确重置），无残留上一个视图的数据。
- [ ] **task_graph 分组/折叠/跨组边**：构造/粘贴一个带 `options.chapters`（或 `options.groups`）与 `collapse:["<组名>"]` 的 route 原始请求（可复制 `paper_star_route.json`，在顶层加入例如 `"options":{"goals":["turn_in"],"closed_doors":[],"chapters":{"not_started":"chapter_accept","accepted":"chapter_accept","rejected":"chapter_accept","carrying":"chapter_delivery","delivered":"chapter_delivery","thanked":"chapter_delivery"},"collapse":["chapter_delivery"]}`，或额外加入 `groups` 映射），点击 `#visualRequestApply`；确认 `data.task_graph.groups` 给出分组 `id/label/members/member_refs/collapsed/external_edges/cross_links`（与 `room_graph.groups` 同口径），顶层 `data.task_graph.cross_links` 列出跨组 transition（本例 `transition:carrying`，`from:"accepted"`/`to:"carrying"`、`from_group:"chapter_accept"`/`to_group:"chapter_delivery"`、`guarded:true`）；折叠组显示 `▣`/boxed 纹理、成员可展开，跨组边仍保留且画面上可见/可读，不因折叠丢失。
- [ ] 常规 UI 若当前请求已带分组：勾选/取消 `#visualRouteCollapsed` 中分组并 `#visualRefresh`，确认 `group.collapsed` 变化、折叠后跨组边仍保留；没有分组时控件显示空提示，不报错。
- [ ] 点击节点/边跳转到定义表单字段：点击 `turn_in` 节点或 `rooms.turn_in` 链接跳到 `rooms.turn_in` 表单字段；点击 `doors.to_pickup` 边跳到对应门字段；点击任务状态 `states.delivered` 跳到 states 表单字段；跳转后字段高亮/滚动可见，返回不丢图状态。
- [ ] 闭门改变可达：将 `options.closed_doors` 改为 `["to_pickup"]` 重新构建（常规 UI 勾选 `to_pickup` 关闭门 + 刷新，或原始请求改 JSON），确认 `pickup` 与 `turn_in` 变为不可达（`○`/dotted + 文本），从 `start` 出发的可达集合变化；改为 `["back_to_start"]` 时该边显示关闭（`⊘`/dashed + 文本，closed 标记），且其余可达路径正确。
- [ ] 候选对比 diff：载入 `samples/visual/requests/paper_star_route_diff.json`（原始请求粘贴 `#visualRequestJson` → `#visualRequestApply`，或常规 UI 在 `#visualCompareText` 粘贴同一份 B 变体 YAML），确认 A/B 侧切换可用；`graph_diff` 显示新增节点 `rooms.secret`（`room_ruins3`，可达死路，`■` + crosshatch）、新增边 `doors.to_secret`（`pickup → secret`，单向 `→`）、改动节点 `states.delivered` 的 `code` 从 4 变为 5；A 侧仍是 3 房 4 门，B 侧 4 房 5 门；无移除项。
- [ ] SVG/画布非颜色可读性：关闭颜色/灰度模拟观察，节点/边状态仍能靠字形（`▶ ★ ● ○ ■ → ↔ ⊘ ▣`，死路统一 `■`）与纹理（solid/dotted/crosshatch/dashed/double-arrow 等）及文本标签区分；legend 与图例可读。

## 2. room（几何、视口、风险、背景、量测与相机参考）

**样例精确路径（必须）**：把 `samples/visual/requests/paper_star_room.json` 粘进 `#visualRequestJson` → 点击 `#visualRequestApply`。常规 UI 无法设置样例的 `room_sizes`（默认会落 `synthetic_default 320×240`，看不到 320×480 纵向滚动）；需要复现 320×480 纵向滚动与样例视口/示意框时务必用高级原始请求 JSON 路径。

- [ ] 载入 `paper_star_room.json`（原始请求）后：房间选择器含 `start`/`pickup`/`turn_in`；尺寸分别为 `320x480`、`320x480`、`320x240`（`size_source:"options"`，明确非真实索引尺寸）；视口 `[0,0,320,240]`。
- [ ] 滚动模式：`start`、`pickup` 显示 `vertical-scroll`（`↕`/vertical-arrows + 滚动边界 `min_y:0,max_y:240`）；`turn_in` 显示 `static`（`▢` + 无纵向滚动说明）；滚动到上下边界时不越出房界/视口错位，边界位置可读。
- [ ] 实体触发框：NPC 显示 `◆` 与 `[x-r,y-r,x+r,y+r]` 半径范围（如 requester @(220,280) r=60）；门显示 `▭`/dashed 半径 80 触发框与 spawn 出生点；`turn_in` 中 `receiver`(160,150,r60) 与 `courier`(160,220,r50) 触发区重叠、`receiver` 与 `back_to_pickup` 门触发区重叠能在画面和风险列表中对应。
- [ ] 风险列表：显示 4 项 `overlap`（`pickup` 2 项、`turn_in` 2 项），每项带 `kind/refs/detail/severity` 文本（不是仅颜色）；点击风险项或 refs 定位到定义实体的表单字段/详情（如 `npcs.receiver`、`npcs.courier`、`doors.back_to_pickup`）。
- [ ] 视口/越界演示：把 `samples/visual/requests/paper_star_room_bounds.json` 粘进 `#visualRequestJson` → `#visualRequestApply`（`start` 合成尺寸 `220x300`），确认 `start` 出现 6 项 `out_of_bounds`/`offscreen`（requester @220,280、to_pickup @150,420、back_to_start spawn @150,320），`pickup`/`turn_in` 风险不变，共 10 项；风险文本明确这是合成演示参数而非真实房间。
- [ ] 底图 PNG 导入与 `data.base_maps` 引用：默认显示 `base_map.kind:"schematic"` 原创示意框及标签；用一张**纯合成小 PNG**（非游戏资源）在常规 UI 通过 `#visualRoomBaseInput` 导入/上传（刷新后）验证：合法 PNG 以 base64 严格校验通过，`data.base_maps` 出现 `base_map_0`（含 `name`/`sha256`/`size_bytes`/`data_base64`），房间 `base_map` 带 `ref:"base_map_0"` 与 `sha256/size_bytes` 但**不含 `name`**（名称从 `data.base_maps[ref].name` 读取，界面仍显示正确文件名）；SVG、本地路径、远程 URL、伪装非 PNG（魔数不符）或超 1MB 数据应被拒绝并显示明确中文错误，不接受任何本地路径回退。
- [ ] 鼠标与键盘选中：鼠标悬停/点击 NPC、门、触发框、风险项均可选中并有焦点高亮；键盘 Tab/方向键在房间列表、实体、风险项间移动，Enter/Space 触发选中或定位，Esc 清除/关闭详情；焦点顺序可预期、无键盘陷阱。
- [ ] **世界坐标 / view 坐标读数**：悬停/点击实体或移动光标时，`#visualCoordReadout` 同时显示世界坐标与 view 坐标，换算为 `view_x = world_x - viewport.x`、`view_y = world_y - viewport.y`；抽检 `turn_in` receiver (160,150)→view(160,150)，`start` requester (220,280)→view(220,280)（viewport=0,0 时一致）；在 `start` 将视口 y 改为 100（常规 UI 视口 y=100 + 刷新，或原始请求 `viewport:[0,100,320,240]`）后同一世界点 view_y 减 100（如 requester (220,280)→view(220,180)）；方向键移动光标时两组坐标同步变化；坐标不伪造，标明为静态推演。
- [ ] **房间相机参考（D03.18）**：查看 room 视图的相机参考信息（`rooms.<alias>.camera_reference`，界面标签“相机参考 / 历史空框签名”）：确认含与 text 同源相机模型（`coordinate_space:"view"`、`top_box_offset_y:55`、`bottom_box_offset_y:210`、`heart_rule` 等）、`viewport`、`scroll_bounds` 与 `empty_box_signature`；`paper_star_room.json` 中纵滚房 `start`/`pickup` 的 `empty_box_signature.relative_offset_px` 为 `[0,-240]`（`max_y=240`），`turn_in` 为 `[0,0]`；`bounds` 样例 `start` 为 `[0,-60]`、`pickup:[0,-240]`、`turn_in:[0,0]`；不把静态展示说成实机镜头测量。
- [ ] 定位定义：从任意实体/风险/坐标卡跳转到对应 `npcs.<id>`/`doors.<id>`/`rooms.<alias>` 定义字段，返回后恢复所选房间与滚动位置。
- [ ] synthetic_default：把 `samples/visual/requests/paper_star_room_synthetic.json` 粘进 `#visualRequestJson` → `#visualRequestApply`（或常规 UI 在 paper_star 模型下不填 `room_sizes` 刷新），确认 3 个房间尺寸均为 `320x240`、`size_source:"synthetic_default"`，有 3 条“缺真实尺寸，使用 synthetic_default”警告；界面明确不冒充真实尺寸；`start` 越界与 `pickup/turn_in` overlap 风险仍正确显示（共 10 项）。

## 3. session（构造轨迹、blocked、首次分叉、存取行为）

**常规路径**：打开 `--value samples/projects/paper_star` 用当前模型 + session 控件添加事件后 `#visualRefresh`（例如 requester yes→accepted、star yes→carrying、receiver→delivered、courier→thanked，检查步骤状态与 final_state）。**样例路径**：载入 `tide_lamp_session.json`/`tide_lamp_session_flag.json` 推荐直接粘贴完整 JSON 到 `#visualRequestJson` → `#visualRequestApply`（或 `--value samples/projects/tide_lamp` 后按样例构造同样事件）。

- [ ] 载入 `samples/visual/requests/tide_lamp_session.json`：`persistence:"session"`、`initial:"chapter1"`；默认 trace 显示 7 步：`trigger letter yes`（`chapter1→carrying`）、`save`（`info`，说明无存档投影）、`reenter lighthouse`（`ok`，实例层重建）、`load`（`info`，回 `chapter1`）、`trigger letter yes`（`carrying`）、`trigger keeper yes`（`lit`）、`save`（`info`）；`final_state:"lit"`、`first_blocked:null`。
- [ ] 构造 trace 到 `lit`（或常规 UI 用 paper_star 走完整链）：在 UI 中逐步添加/编辑事件验证节点状态与 later 状态同步；观察 `alive` 中 once 实例触发后自毁、`reenter`/`load` 重建后重新可用；save 时 `projected_code:null` 与 `flag_code:null` 显示正确；load 后会话态丢失回 `chapter1`（诊断文本可见）。
- [ ] 提前触发守卫：在新 trace 首步只放 `trigger keeper answer=yes`，确认该步为 `blocked`/`✗` crosshatch，诊断含“当前态 'chapter1' 不满足守卫 {'lit': 'carrying'}——npc 'keeper' 触发不改变状态”；`first_blocked` 显示 step 1 / index 0 / `link:"npcs.keeper"`；点击 link/locate 跳到 `npcs.keeper`（及 `order[2]`/`states.chapter1` refs）。
- [ ] trace_b 首选分叉：切换/并排显示 `trace_b`（6 步：`keeper yes` 首步 blocked → `letter yes` → `save` → `reenter lighthouse` → `keeper yes` → `save`），确认 `compare.first_divergence` 为 index 0 / step 1 / field `state` / `a:"carrying"` / `b:"chapter1"`，事件 a=`trigger npc=letter answer=yes` vs b=`trigger npc=keeper answer=yes`；`first_blocked_b` 同样首步 blocked；两侧步骤高亮/文本区分分叉，不仅靠颜色。
- [ ] save/load/reenter 行为：分别删除/保留上述事件验证 save 的 `info` 诊断、reenter 对自毁实例的重臂、load 的 initial 重置与诊断；事件编辑器拒绝非法选择（选择 npc 缺 answer、纯对话 npc 带 answer、未声明 npc）并给出可定位中文错误。
- [ ] 原始请求选项边界：把 session 请求的 `options` 设为 `{"stage":"build"}` 等非空字段时点击 `#visualRequestApply`，应被拒绝并提示 session 无可用 options 字段（`{}` 或省略可通过）。
- [ ] flag 值域样例：把 `samples/visual/requests/tide_lamp_session_flag.json` 粘进 `#visualRequestJson` → `#visualRequestApply`，确认 `persistence:"flag"`、状态 `idle=10`/`started=20`/`declined=30` 值域显示；步骤 1–3 `flag_code/projected_code:"20"`，步骤 4 `load code=999` 为 `info` + fail-safe 回 `idle`（`flag_code:"10"`）；`value_domains.flag_code` 显示 `[10,20,30]`、`projected_code` 显示 `[10,20,30,null]`；界面没有把 flag 码误当 session 空投影。

## 4. text（语言/字体/行宽、控制序列、选择框错误、折行模拟、相机模型、SVG 导出）

**常规路径**：打开 `--value samples/projects/paper_star`，选 text 视图设置 `language:"zh"`、`font:"typer31_cjk"`、`line_width:23`、`glyph_chars`（粘贴样例里的字形清单）后 `#visualRefresh`。**样例精确路径**：把 `samples/visual/requests/paper_star_text.json` 粘进 `#visualRequestJson` → `#visualRequestApply`（可完整复现 `glyph_chars` 与缺字结果）。

- [ ] 载入 `paper_star_text.json`：默认 `language:"zh"`、`font:"typer31_cjk"`、`line_width:23`、`glyph_chars_provided:true`、`npc_count:4`、`overflow_lines:2`、`error_count:0`。
- [ ] 语言/字体/行宽切换：在 UI 中切换 `zh/en/mixed`、`pixel_ascii/typer31_cjk`、行宽（如 23→35→18）重新构建/预览；确认 `overflow` 标记随行宽变化（例如纸星 `requester.prompt`/`star.prompt` 的 Yes/No 行长度 30 > 23 溢出；调宽到 35 后消失）；`missing_glyphs` 随字体/字形清单变化（`typer31_cjk` 且未提供 `glyph_chars` 时显示 warning 且为 null；`pixel_ascii` 遇非 ASCII 时列出缺字并警告）。
- [ ] 缺字显示：`paper_star_text.json` 缺 `星`、`谜`：`requester.yes_text` 首行显示 `["星","谜"]`，requester/star prompt 与 yes_text、receiver prompt、courier prompt 显示 `星` 缺字（`□` empty-box + 文本）；缺字不被颜色单独掩盖。
- [ ] 控制序列位置：逐字段查看 `controls` 列表带 `offset/sequence/kind/meaning`（`&` newline、`/` page、`/%%` terminator、`\C` choice、`\F/\E` avatar/emotion、`^N` pause、颜色等），点击/悬停控制项能定位到原文字符偏移；`expanded` 展开视图与原文对齐。
- [ ] 选择框几何：`requester`/`star` 的 prompt `choice.valid:true`、`line_count:3`、`options_row` 显示 Yes/No 的 `x_px/y_px/char_index` 与头像预留 `avatar_reserved_px`（`\F` 示例可通过修改文本验证 56px 预留）；行数/宽度等错误以 `✗` crosshatch 标示。
- [ ] **B03 构建期自动折行模拟（`build_wrap`）**：载入 `paper_star_text.json`（或修改长文本 / 改变 line_width），查看每个字段的新增 `build_wrap`（`applied/mode:"b03-wrap"/line_width/pages/overflow_lines/changed/note`）并与原本静态 `pages` 对比：纸星样例全部字段 `applied:true`、`line_width:23`、`changed:false`（选择行/显式 `&`/`/%%` 保留）；`requester.prompt` 与 `star.prompt` 的 `build_wrap.overflow_lines` 各为 1，其余字段为 0，合计 `overview.build_wrap_overflow_lines:2`；`demo_text_en.json`/`text_control_errors.json`（cjk 未开启或 language=en）应显示 `applied:false`、`pages:[]` 与 note 说明未应用。原始 `raw`/`pages`/`controls` 不被改写，长文本、中文 `typer31_cjk` 与 `&` 换行均可读。
- [ ] **D03.18 相机模型 / 历史空框签名（text）**：在 text 结果“相机模型、历史空框签名与 B03 折行模拟”区查看（界面直接展示 `camera_model` 的 `text_anchor`/`box_anchor`/`top_box_offset_y`/`bottom_box_offset_y`/`heart_rule` 与 `empty_box_signature` 的 `name`/`condition`/`relative_offset_formula`/`relative_offset_px`/`historical_reference`/`note`；`coordinate_space:"view"` 与 `detectable_in_pure_model:true` 在返回 JSON/Network 中核对）：`camera_model` 的 `top_box_offset_y:55`、`bottom_box_offset_y:210`、`box_anchor` 说明 `d==0` 顶框 55 / `d!=0` 底框 210（公式 `view_y+55+155*(d!=0)`）；`empty_box_signature` 的 `relative_offset_formula:"创建时 view - 当前 view"`、`relative_offset_px:null`（text 视图级）、`historical_reference:"R-41/16 实录 载入即触发空框/底框红心 155px 偏移"`；并对照 room 的 `camera_reference.empty_box_signature.relative_offset_px=[0,-max_y]`。该说明来自历史实证引用+静态推演，不冒充本次实机复验。切换字段/语言/行宽后该区与样本数据不崩溃。
- [ ] `\C` 后 `/` 错误用例：载入 `samples/visual/requests/text_control_errors.json`（原始请求或常规 UI 粘贴合成定义），确认 `error_count:2`、`choice_invalid:["guide.prompt"]`、`choice.valid:false`、`line_count:4`；错误文本同时出现“`\C 后紧跟 /：翻页会把选择等待 halt=5 覆盖成 halt=1`”与“choice 共 4 行超过 3 行限制”；`overflow_lines:1` 可见；错误定位到 `guide.prompt` 偏移。
- [ ] 英文样例：载入 `samples/visual/requests/demo_text_en.json`，`language:"en"`、`font:"pixel_ascii"`、`line_width:35`、`overflow_lines:5`、`missing_glyphs` 空数组；对比切换 `typer31_cjk` 后行为变化合理。
- [ ] SVG 截图导出与身份：将某一字段预览导出/复制 SVG（或查看预览节点），确认 SVG 内容包含字段文本/框体且不含外部 URL/本地路径；`preview_identity` 含 `schema/defn_sha256/patch_id/npc/text_field/language/font/line_width`，切换任一选项后身份哈希/字段更新且与展示一致；不同字段/语言/字体不共用错误身份。
- [ ] 长文本/长列表：用长 `yes_text` 或 ≥30 个控制序列检查折页/滚动是否卡顿、控制台无未捕获错误；`build_wrap` 对比区域（若显示多行/页）没有横向溢出遮挡。

## 5. diff（冲突夹具、extra/missing/matched、双向跳转、并排、gap、旧版转换、sample_scope_b）

**常规路径**：切到 diff 视图，将夹具中的 `structured` 对象 JSON 手工粘贴到 `#visualStructuredInput`（不要粘整个 `{"kind":"diff","structured":...}` 包装对象；或用 `#visualDiffFile` 选择仅含 structured 的 JSON），`expected`/`structured_b`/`links` 分别粘贴到 `#visualDiffExpected`/`#visualDiffStructuredB`/`#visualDiffLinks`，点击 `#visualRefresh`。**完整夹具请求**（含 `sample_scope`/`sample_scope_b`/`plan` 等顶层键）用高级路径：把整个 `samples/visual/fixtures/diff_*.json` 粘进 `#visualRequestJson` → `#visualRequestApply`。两种方式在相应字段上应得到相同 diff 数据。

- [ ] 载入 `samples/visual/fixtures/diff_conflict.json`（建议先走原始请求路径保真全部顶层字段）：`expected_present:true`、`gaps:[]`；五类资源计数：rooms matched 3；instances matched 2 / extra 1 / missing 1；text matched 2 / extra 1 / missing 1；script matched 2 / extra 1；fonts matched 2（合计 matched 11 / extra 3 / missing 2）。
- [ ] extra/missing/matched 展示：逐类查看条目状态带文本+字形+纹理（`✓` solid、`＋` hatched、`－` crosshatch、`○` dotted），不仅靠颜色；extra 项（如实例 `added:room_ruins4:obj_npc_marker:160:220`、脚本 `gml_Script_conflict_gamma_old`）与 missing 项（如实例 `removed:room_ruins3:obj_door_sample:150:80`、文本 `det_conflict_fixture_delta_choice`）可展开 expected/actual 对比。
- [ ] 双向跳转：`links.by_item` / `links.by_ref` / `pairs` 在 UI 可双向操作：从差异项跳到 `npcs.alpha`、`npcs.beta`、`doors.to_turn_in` 定义位置；从 refs 反向列出关联差异项（包括自动推断的 `npcs.delta`/`npcs.gamma` 等）；跳转后返回保持筛选/滚动。
- [ ] 并排候选：载入 `samples/visual/fixtures/diff_candidates.json`，确认 `side_by_side.comparable:true`，A/B 两栏并排（`A` solid-box / `B` double-box 标识）；`only_a`/`only_b` 五类差异可见（rooms A 有 `room_ruins1`/`room_ruins5`，B 有 `room_ruins0`/`room_ruins2` 等）；计数 delta 可读；切换 A/B 不串数据。
- [ ] 证据缺口与补采：载入 `samples/visual/fixtures/diff_incomparable.json`，确认 `expected_present:false`、`side_by_side.comparable:false`、`reason:"sample_scope 不一致"`；五类均 `actual_only`（`○` dotted）且 `gaps` 6 条显示原因与 `resample` 补采说明；UI 不伪装成 matched/可比较，提供缺失 expected 的提示。
- [ ] 旧版/旧键转换：载入 `samples/visual/fixtures/diff_legacy.json`，确认显示 `conversion_applied:true`、8 条转换（`o7-diff/v0 → v1` 与 7 条旧键重命名）与 warnings 逐条可见，全部 matched；未知新 schema（如 v2）应显示明确拒绝错误而不是误读。
- [ ] **`sample_scope_b` 白名单**：复制 `diff_conflict.json` 到 `#visualRequestJson`，在顶层加入 `"sample_scope_b"`（与顶层 `sample_scope` 一致时确认不再报“未知顶层字段”，`warnings:[]`；改成不同对象/字符串时确认 `warnings` 出现 `sample_scope 不一致` 且不伪造可比结果——因 `diff_conflict` 无 `structured_b` 故无 `side_by_side`）。再复制 `diff_incomparable.json` 加入 `"sample_scope_b"`（与 `structured_b.sample_scope` 不同或一致），确认 `side_by_side.comparable:false`、`reason:"sample_scope 不一致"`、`gaps` 保留 `sample_scope_mismatch` 与 `resample` 补采说明；`sample_scope_b` 可为对象/字符串/数组等合法 JSON 值，按 canonical JSON 等值比较（`null`/省略表示不提供 B 侧顶层范围）。
- [ ] 冲突定位到两个定义：点击 room/文本/script 差异的 refs 分别跳到 `npcs.alpha` 与 `npcs.beta` 对应定义字段（两个冲突来源均可定位），并核对链接表内容与画面一致。

## 6. receipt（链连续、备份点、命令、中断 next_steps、阶段筛选与导出）

**常规路径**：切到 receipt 视图，`#visualReceiptInput` 文件输入按回执对象（或回执数组）解析；`fixtures/receipt_*.json` 是 visual 请求包装（顶层 `kind:"receipt"` + `receipts` 列表），若当前前端不自动拆包则把整个文件粘进 `#visualRequestJson` → `#visualRequestApply`（或把 `receipts` 数组各条拆成单独 JSON 文件再选），之后用 `#visualStageFilter`/`#visualRefresh` 看阶段。

- [ ] 载入 `samples/visual/fixtures/receipt_full.json`：阶段 `build/apply/undo` 状态 `ok/undone/undone`，undo 标明由 apply 的 `status:"undone"` 派生（`derived_from`，stage warning 说明）；不误报为独立 undo 回执。
- [ ] 指纹链连续：显示 baseline/before=`"1"*64`、after/product=`"2"*64`、undo_after=`"1"*64`（可截断显示但可展开/复制完整哈希），`continuity` 4/4 全通过且每项带文本说明（不仅绿色）；`backup_points` 显示 1 项 `fixture_game.ios.bak.20261218` + sha `"1"*64` + source `apply.backup`，路径仅为 basename。
- [ ] 命令与只读建议：三阶段均有 `commands` 占位 CLI 文本（`<defn.yaml>`/`<workspace>`/`<game.ios>`/`--preview`/`--commit`/`storyline-undo` 等），明确标为“工作台只读解释，实际操作回前台 CLI；不执行”；点击复制不执行，无本地绝对路径/用户名。
- [ ] 中断回执：载入 `samples/visual/fixtures/receipt_interrupted.json`，确认阶段状态 `ok/error/missing`（build/apply/undo）；apply 显示 `error` 详情与 `hashes` 仅 baseline/before（缺 after），`continuity` 2/4 通过、后两项明确“不可核对”；`hash_chain.after:null`、`undo_after:null`；`backup_points:[]`。
- [ ] next_steps：apply 与 undo 阶段均显示只读 `next_steps`（apply：修复 error 后重新执行 apply + 确认备份 basename/sha256；undo：“补齐 undo 阶段回执” + `storyline-undo` 占位命令），均带“工作台只读解释，实际操作回前台 CLI；不执行”；全局 warning 显示 apply 缺 backup/undo_backup 无法列备份点；next_steps 不会自动触发任何命令/写盘。
- [ ] 阶段筛选：用 `options.stage:"build"` / `"apply"` / `"undo"`（或顶层 `stage` / UI 筛选器 `#visualStageFilter`）切换，`data.stages` 仅保留对应阶段、`stage_order` 一致、`filter` 对应；筛选后 hash_chain/continuity 仍完整不丢；切换到无回执阶段显示 missing 与补齐建议。
- [ ] 导出/复制：导出 receipt 视图或 bundle 中 receipt 部分，确认包含 commands/next_steps/backup_points/continuity，不含绝对路径、用户名或真实文件字节；导出内容可重新作为 JSON 解析。

## 7. bundle 导出（原始请求载入、无本地绝对路径、占位 CLI 命令）

- [ ] **原始请求 bundle**：把 `samples/visual/requests/bundle_sample.json` 完整粘进 `#visualRequestJson` → 点击 `#visualRequestApply`；确认结果区显示审核资料包摘要卡：顶层 `deterline.visual-bundle/v1`、`title:"D03 收口样例 bundle（纯合成，三视图共用定义）"`、`definition_sha256`、子视图顺序 `route → session → text`（3 个，各自保留 `deterline.visual/v1`/legend/a11y/input sha）、`commands` 3 条只读占位命令含 `<request.json>`、`limitations` 4 条；子视图列表/滚动正常。
- [ ] 常规路径也可在当前 paper_star/demo 模型上用 `#visualExportBundle` 生成/下载审核资料包，核对 `#visualBundleSummary` 摘要（schema/子视图/命令/definition_sha256）与下载 JSON 的 `title/views/commands/limitations/definition_sha256(s)`；若导出按钮按当前模型生成 bundle，而 raw 载入显示的是 `bundle_sample` 自带 bundle，请分别记录两者，避免把导出内容误认为 raw 文件原样下载。
- [ ] 占位命令：`commands` 3 条均为只读占位命令（含 `<request.json>`，明确不执行）；`title`、`limitations` 4 条显示（纯 JSON、不读取真实游戏文件/存档、不调用 UTMT、不启动游戏、实机待验、工作台不执行）。
- [ ] 导出 bundle JSON/文件（或复制到剪贴板）：全文搜索确认**无** `/Users/`、`C:\`、`/Applications/`、真实用户名或真实游戏路径；不含真实存档/游戏文件字节；只含合成定义/数据；`definition_sha256` 为单一共享定义 sha，子视图多定义时顶层为 null 且 `definition_sha256s` 列出（可另构造混合定义 bundle 验证 warning）。
- [ ] 嵌套 bundle 试图（在请求编辑器或 `#visualRequestJson` 加入 `kind:"bundle"` 子请求）应被拒绝并显示中文错误，不静默展开。

## 8. 偏好保存（刷新/重开恢复且不改项目内容）

- [ ] 切换视觉 tab、视图选项（如 route 折叠状态、text 语言/字体/行宽、room 选中房间、diff 展开项）、收件箱/侧栏折叠，触发偏好保存（按前端设计：自动保存或显式按钮）。
- [ ] 刷新页面（F5）后偏好恢复；关闭工作台进程并重新 `python3 run.py --action workbench --value samples/projects/paper_star` 打开同一 URL 后偏好恢复（如果偏好按 origin 存 localStorage/IndexedDB）。
- [ ] 偏好变化**不修改**项目内容：对比操作前后 `samples/projects/paper_star/defn.yaml`（或打开的定义文件）内容/哈希不变、无写入文件/新增备份；demo 模式仍禁止写盘；清除站点数据后回到默认值且不破坏工程。

## 9. 键盘、对比度/非颜色可读性、窄屏与性能

- [ ] 键盘可达性：Tab 顺序覆盖导航、文件/请求载入（含 `#visualRequestJson` 与 `#visualRequestApply`）、视图选择器、图表/SVG 节点与列表项；Enter/Space 激活；Esc 关闭弹层/清除选择；方向键在图例/列表/房间实体间导航；焦点环可见；无键盘陷阱；屏幕阅读器可读到 `a11y.summary` 与 legend 文本。
- [ ] 对比度与非颜色编码：主要文本/按钮/风险/状态满足可读对比度（建议正文 ≥4.5:1，图形边界 ≥3:1）；将所有状态用灰度/高对比模式或仅看文本检查，仍可区分 matched/extra/missing/actual_only/blocked/ok/undone/error/死路 `■` 等（legend 同时有 glyph、pattern、text）；不存在仅靠红绿/色相传递唯一信息的控件。
- [ ] 窄屏/缩放：在 375px、768px 与 1280px 宽度以及 200% 浏览器缩放下检查：无横向溢出遮挡、图表可滚动/缩放、风险列表与按钮可点击、焦点不被悬浮层挡住；窄屏下 tab 可纵向切换。
- [ ] 30+ 节点性能：用**纯合成** v2 定义/请求构造 ≥30 节点（例如 30+ 状态或 30+ 房间/NPC 的组合；不得读取真实游戏/存档），载入 route/room 视图；记录首次渲染时间、切换 tab/折叠/拖动/缩放响应时间、内存是否持续增长；建议首屏 <500ms、交互 <100ms（本机），无冻结/明显掉帧；记录实际读数与节点数/浏览器。纯函数布局/后端 `build_view` 的本机实测参考数字与可复跑命令见 `samples/visual/README.md` 的「D03.34 实测记录」，但那不代表浏览器 DOM/绘制耗时，此处仍以浏览器实测为准。
- [ ] 大文本/长列表：用长 `yes_text` 或 ≥30 个风险/差异项检查折页/虚拟化/滚动是否卡顿，控制台无未捕获错误（若前端显示错误应可定位且不泄露本机路径）。

## 10. 自动化证据与签收

- [ ] 运行只读样例验证（不需要游戏文件/UTMT/网络）：
  ```bash
  python3 -m unittest tests.test_visual_samples -v
  # 后端完整视图/HTTP/静态测试（若环境允许）
  python3 -m unittest tests.test_visual -v
  python3 -m unittest tests.test_visual_http tests.test_visual_ui -v
  # 纯函数模型（需要 node）
  node tests/workbench_visual_model_test.js
  ```
- [ ] 确认上述测试实际结果与报告一致；如浏览器交互中发现与 README 预期数值/字段不符，记录到备注并回馈后端/前端（不修改真实数据）。
- [ ] 声明：本清单保留人工/辅助技术待验；**自动化证据覆盖 JSON/HTTP/静态/纯函数 + 2026-12-19 真实 Chrome E2E（281 项检查）+ 2026-12-20 真实 Chrome 自动化对比度/焦点顺序/ARIA/渲染 41/41 与 AX 树/200% 缩放/窄屏 18/18（外层 25）**；以下签收由执行者在人工复验后如实填写（自动化结果已填入）。

| 项目 | 记录 |
| --- | --- |
| 执行日期 / 执行人 | 2026-12-19 / ZCode 主代理（自动化 Chrome E2E；非人工） |
| 浏览器 / 版本 / OS | Google Chrome 159.0.8154.107（Playwright 1.60 headless）+ ZCode IAB 抽样；macOS 26.6.2 (Darwin arm64) |
| 启动模式（demo/project）与 URL | project，`--value samples/projects/paper_star`，`http://127.0.0.1:8765/` |
| 原始请求 JSON 控件（`#visualRequestJson`/`#visualRequestApply`）结果与偏差 | 17 个样例/夹具原始请求逐一原样发送并渲染；非法 JSON/数组/未知 kind/未知顶层/嵌套 bundle fail-closed；无偏差 |
| route / task_graph 分组折叠与 glyph `■` 结果与偏差 | 3 房/4 门、6 状态/5 转换、`▶ ★ ■ ○ ↔ ⊘ ▣` 与 groups/cross_links、折叠跨组边均通过；无偏差 |
| room / view 坐标 / 相机参考结果与偏差 | 3 房、SVG、指针/实体坐标读数、内联 PNG 底图上传/清除、camera_model 通过；无偏差 |
| session 结果与偏差 | 7 步/终态、添加 trigger/reenter/save/load、trace_b 对比、清空均通过；无偏差 |
| text / build_wrap / camera_model / empty_box_signature 结果与偏差 | 语言/字体/行宽/字形清单重建请求、camera_model/empty_box_signature 渲染通过；无偏差 |
| diff / sample_scope_b 结果与偏差 | conflict/candidates/incomparable/legacy 计数与 glyph/警告、sample_scope_b 一致/不一致行为通过；无偏差 |
| receipt 结果与偏差 | 2 回执派生 3 阶段、continuity 4/4、备份 basename、中断 next_steps、阶段筛选、导出通过；无偏差 |
| bundle（原始请求 + 导出）/ 偏好 / 键盘 / 窄屏结果 | bundle 样例与导出（schema/views/commands/limitations）、localStorage 仅 visual 键、节点点击/Enter 定位、tab 方向键、375/640/768/1280 无横向溢出通过；无偏差 |
| 30+ 节点性能读数（耗时/节点数/环境；对照 README D03.34 实测记录） | 合成 31 节点 route：首屏往返 177.0 ms（含填表与等待），DOM 渲染 1.2 ms（Chrome 159 headless，1280×900 本机）；对照纯函数中位 0.243 ms，非同一测量层 |
| 自动化补充 2026-12-20（对比度/焦点顺序/ARIA/大视图渲染/AX 树/200% 缩放；外层 25） | Chrome 159 headless 1280×900：对比度 5 状态 68–603 文本节点 0 失败（最低 4.52）；Tab 停靠焦点环全部可见；31 房 route 渲染 3.6 ms（点击→可见 68.4 ms），键盘 33 停靠到达首节点并可 Enter 定位；长文本 1.2 ms；in-flight 状态可见且键盘可响应（无中止按钮，记录为后续增强）。复核修复后 AX 树/200% 缩放（640×450 CSS/DPR2）/窄屏 18/18：全量 155 个可聚焦节点 0 无名、6 个可聚焦 `<pre>` 名称与可见标签一致（修复前 023c6c7 全无名已复现留证）、200% 缩放对比度 0 失败/无横向溢出/25 Tab 焦点环可见、375/768/1280 无横向溢出；修复 pre 命名、隐藏 file input 焦点环与错误项 role=`button`；console/page error 0、无外部请求 |
| 结论（通过/有条件通过/未通过） | 自动化真实浏览器：通过（281/281）；自动化 a11y/渲染/AX/缩放补充：通过（41/41、18/18）；人工/辅助技术复验：保留待验 |
