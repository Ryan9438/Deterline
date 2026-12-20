# Deterline 本地候选与交接单（17 号大规模计划 · D04 收口）

> 从无上下文开始读这一页：你是谁、要做什么、从哪里进、什么已验证、什么没验证、出问题怎么退，都写在下面。所有路径相对本仓库根。

## 0. 候选身份与冻结记录（F04.01 / F04.38）

| 项 | 值 |
|---|---|
| 候选名称 | Deterline 17 号本地候选（v2.6.0-rc6 版本链 + D04 创作流转收口） |
| 基线提交（D04） | `21ef1b1334458f7c1de67e7ae4eaaec162904439`（`21ef1b1`，已推 `origin/main`） |
| 本候选提交 | 包含本文件的提交（2026-12-20 双席交叉审核 findings 清偿提交）；提交链：D04 `21ef1b1` → F04 历史冻结 `a825c5a`（外层 23）→ 真实浏览器 E2E `023c6c7`（外层 24）→ 无人工本地补充 `0fb8c4f`（外层 25）→ 本页所在提交（外层 25 复核修复与候选归档） |
| 版本链 | `2.6.0-rc6`（不改既有版本号/tag） |
| 命令面 | **104 action**（`scripts/commands.json` 为 SSOT；`authoring` 为 D04 新增；帮助 golden 同步） |
| 创作流转 | 3 模块 **50 op**：project 16 / localization 17 / assets 17（`authoring.describe()` 实测） |
| 自动化测试 | 仓库检出 **1257 tests OK (skipped=6 为既有 opt-in 环境测试)**；`0fb8c4f` 干净 `git archive` 归档 **1257 OK (skipped=9，另 3 项因 vendor 字体不入库如实跳过)**（49.911s）；复制 `assets/fonts/vendor` 后 **1257 OK (skipped=6)**（49.848s，见外层 25）；Node **14+16+20** |
| 发布自检 | 仓库检出 `python3 tools/release_check.py` 全量通过（clean tree/版本链/gen_docs/goldens/104 action/分发抽检/install --check/全量单测） |
| 真实基线 | 用户自备 `game.ios` md5 必须为 `fc049850856dea4ef1427bbf5653fc47`；本批仅操作 `/tmp` 副本，真实 Steam/存档/仓库 `game.ios` 未写 |
| 许可证/可分享范围 | 仓库代码/文档 AGPL-3.0；样例定义/JSON/PNG 为原创合成；游戏数据、存档、vendor 字体不入库（见 §7） |
| 支持范围声明 | 本地模型/CLI/HTTP/静态 UI/真实浏览器自动化 E2E（Chrome 159 + Playwright，visual 281 / authoring 342 检查，2026-12-19）/UTMT 沙箱全链已验；**2026-12-20 本地补充与复核修复**：真实 UTMT 沙箱 `paper_star`/`zhi_x main`/`c1-cjk` 全链与 197 次调用明细、真实 Chrome 自动化对比度/焦点/ARIA/渲染 41/41 + AX 树/200% 缩放/窄屏 18/18、D04 实目录副本与 F04 安装/迁移演练（外层 25）已做；**人工逐项浏览器/辅助技术、真实游戏内渲染/走位/存读档、Windows/Linux 游戏侧与跨硬件/60fps 未验**（§6/§9） |

候选物清单：`CANDIDATE.md`（本页）、`samples/final/README.md`（可复制验收/重建/演练步骤）、`samples/final/manifest.json`（机器可读身份/计数/关键文件 sha256）、`tests/test_final_candidate.py`（候选清单校验测试）。复建入口：`samples/final/README.md` §1–§3。

> 2026-12-19 复验修订：真实 Chrome 自动化 E2E 覆盖 `tab-visual`（281 检查）与 `tab-authoring`（342 检查）全部通过；修复页面加载时 `/favicon.ico` 404 的控制台资源报错（`index.html` 内联 data URI 图标 + 回归断言）。该批提交 `023c6c7` 及其候选归档保留于外层 24（历史）；`a825c5a` 保留于外层 23 记录。
>
> 2026-12-20 本地补充与交叉审核修复：完成所有无需人工参与的剩余本地项（真实 UTMT 沙箱多房/CJK 全链与 197 次调用明细、真实 Chrome 自动化对比度/焦点/ARIA/渲染与 AX 树/200% 缩放/窄屏复核、D04 实目录副本、F04 安装/迁移演练）。双席交叉审核 A/B 均 PASS-with-findings，findings 全部清偿：6 个可聚焦 `<pre>` 改用合法 `role="group"` + `aria-labelledby`（AX 树名称与可见标签一致）；隐藏 file input 包裹进 `label.file-button` 并以 `.file-button:focus-within` 显示焦点环（不再依赖 `:has()`）；错误项 `role` 由无效 `listitem` 改 `button`；`.gitattributes` 以 `AUDIT_2026-11-07/** export-ignore` 将历史 `AUDIT_2026-11-07/` 排除出候选归档（仅保留 `tests/test_o2_step0.py` 引用的 `C3b-游戏内验证报告.md`，`-export-ignore` 例外）；200% 缩放（640×450 CSS/DPR2）与 375/768/1280 无横向溢出、对比度 0 失败。人工/辅助技术、真实游戏内、跨平台/跨硬件仍为待验卡；详见外层 `AUDIT_2026-11-07/25-无人工本地复验补充-2026-12-20.md`（含复核修复记录）。

## 1. 入口选择（F04.21 / F04.23 / F04.34）

### 1.1 我是作者（日常改文本/支线/素材/翻译）

1. 先看根 `README.md`、`SKILL.md`、`COMMANDS.md`；环境体检只读：`python3 run.py --action storyline-start` 或 `python3 run.py --action doctor`。
2. 复制原创样例起步：v1 ASCII/CJK 用 `samples/c1-cjk/`（ASCII 腿无需 Pillow/字体）；v2 三房/单房用 `samples/zhi_x/`；三套 F03 工程在 `samples/projects/`。
3. 改文本不碰游戏数据：用 D04 纯 JSON 路线 `samples/authoring/`（`localization/export_table`→编辑→`merge_translation`→`layout_check`/`marker_check`→`roundtrip`；或 `project/extract_template`/`merge`/`diff_projects`/`change_package`）。
4. 预览/查询：纯模型用 `storyline-plan`、`storyline-geometry`、`visual`（六视图）、`authoring`（50 op）；本地编辑与预演用 `python3 run.py --action workbench [--value <文件或工程目录>]`（只绑定 127.0.0.1，D04「创作流转」tab `tab-authoring` 为只读请求 JSON 入口）。
5. 构建/应用/撤销（需要自备 `UTMT_CLI` 与副本）：`samples/c1-cjk/prepare.sh → verify.sh → undo.sh`，或直接 `storyline-build → storyline-apply [--commit] → storyline-undo`；真实 Steam/存档写入只在授权实机窗口按 `15-实机窗口SOP.md` 执行。

### 1.2 我是维护者（排查故障/跑回归/交接）

1. 先读本页 §0/§4/§5；复跑 `python3 tools/release_check.py`（仓库检出）与 `samples/final/README.md` §2–§3。
2. 定位某项能力：`samples/authoring/README.md`（D04 50 op、任务册 40 包矩阵、逐样例值）、`samples/visual/README.md` + `checklist.md`（D03）、`samples/perf/README.md`（E03）、根 `CHANGELOG.md` 与外层 `19/20/21/22/23` 实录。
3. 查看证据与验证等级：§5 支持矩阵；未验格保持 `待验卡`，不要用本地纯函数/模拟数字替代实机结论。
4. 选候选与撤回：见 §8（`git checkout`/`git revert`、`storyline-undo`、`recovery-scan`、`install.py --uninstall`）。

## 2. 能力支持矩阵（F04.03 / F04.25 / F04.26 / F04.31）

状态口径：`部分验证` = 本地实现+自动化/沙箱证据齐全但仍有前台/实机/全包缺口；`既有证据` = 16 号/R-41 已交，本账未逐包重核。**本轮没有把任何实机待验项标成完成。**

| 交付 | 状态 | 可现场复跑的主入口 | 证据与缺口 |
|---|---|---|---|
| A01 环境与基线 | 部分验证 | `storyline-start`、`doctor`、md5 核对 | 16 号/R-41 既有；环境矩阵/收据最小字段未全做 |
| A02 索引与快照 | 部分验证 | `room-info`、`rooms-scan`、`rooms_data` | 真实数据扫描需 UTMT/自备数据；缓存/分页未全做 |
| A03 作者合同 | 部分验证 | v1/v2 定义、`storyline-contract`、`run.py --help` | 合同学明确；迁移/字段清单/半成品检查未全做 |
| A04 计划编译 | 部分验证 | `storyline-plan`（v1/v2）、`storyline-geometry` | `samples/c1-cjk`、`samples/projects`；真实数据由用户提供 |
| B01 多房间 | 部分验证 | `storyline-plan/build/apply/undo` | 三房/三工程定义与组合计划已验；五房扩展/前台走位待验 |
| B02 实例与触发 | 部分验证 | `npc-dialogue`/`npc-choice`/`storyline-build` | 18 实录实机三卡已验；按键/冷却/多 NPC 优先级待做 |
| B03 中文与字体 | 部分验证 | `cjk-font`/`cjk-trigger`/构建期自动折行/`layout_check` | CJK 图集与 18 实录部分实机；双语切换/完整渲染待验 |
| B04 状态与存档 | 部分验证 | `QuestMachine`/`storyline-build`/`storyline-plan`/`projection` | 三层状态/投影/361/live 槽全链；真实持久接线与守卫待验 |
| C01 结构化差异 | 既有证据 | `verify` O7、`visual` diff | 新旧结构化差异；完整真实游戏数据需自备 |
| C02 事务与恢复 | 既有证据 | `recovery-scan`/`storyline-undo`/journal | 幂等/漂移/撤销/恢复矩阵；真实 Steam 写入仅授权窗口 |
| C03 补丁组合 | 部分验证 | `storyline-compose`/`storyline-build --value2` | 所有权七类/冲突表/组合；升级/卸载整组未全做 |
| C04 工程包 | 部分验证 | `storyline-pack`/D04 `project` 多文件 | 可重建包；锁文件/完整导入工作流未全做 |
| D01 作者 CLI | 部分验证 | 104 action（`run.py --action ...`） | `test_dispatch_coverage`/goldens；批量/安静模式等未做 |
| D02 工作台 | 部分验证 | `workbench`（仅 127.0.0.1）+ SPA | HTTP/SPA 静态/Node/回环测试 + 真实 Chrome 自动化 E2E 基础页（2026-12-19，外层 24）；2026-12-20 自动化对比度/焦点/ARIA 41/41 + AX 树/200% 缩放/窄屏 18/18，修复 6 个 pre 命名、隐藏 file input 焦点环与错误项 role（外层 25）；人工/AT 交互待验 |
| D03 可视推演 | 部分验证 | `visual` 六视图+bundle、`tab-visual` | 194 tests+Node 20+16+21；真实 Chrome E2E 281 检查（六视图/原始请求/导出/键盘/窄屏/31 节点 177ms）；2026-12-20 对比度/键盘/渲染（31 房 3.6ms）+ 200% 缩放无溢出（外层 25）；人工/AT 待验 |
| D04 创作流转 | 部分验证 | `authoring` 50 op、`tab-authoring`、`samples/authoring` | 199 Python+Node14（本候选再 +4 校验测试）；真实 Chrome E2E 342 检查（16 成功/5 失败/导出/剪贴板/偏好/2MB）；2026-12-20 对比度/键盘/渲染、200% 缩放复核与 /tmp 实目录副本 48/48 演练已做（外层 25）；人工/AT 待验 |
| E01 验收台 | 部分验证 | `release_check`、全套 unittest、候选校验 | 本地自动化/证据清单；机器验收矩阵未全做 |
| E02 本地兼容 | 部分验证 | 版本链/平台矩阵/help goldens | macOS+Python3.14.5 实证；跨版本/Windows/Linux 游戏侧待验 |
| E03 性能基准 | 部分验证 | `PYTHONPATH=scripts python3 -m deterline.perf` | 纯模型/合成基准 22 tests；2026-12-20 真实 UTMT 沙箱 C1/F03 计时与 197 次调用明细（均值 1.44s/最大 2.40s）+ 真实 Chrome 渲染/键盘/进度自动化（外层 25）；跨硬件/60fps/双轴横滚/多 NPC 实机待验 |
| E04 本地分发 | 部分验证 | `run.py`/`install.py`/`release_check`/清单 | 干净归档复跑；2026-12-20 安装/卸载/中断修复演练 28/28（假 HOME）与迁移演练 22/22（/tmp 副本）；库 API/完整打包未全做 |
| F01 房间场景 | 部分验证 | 门/房间命令、`storyline-geometry`、`samples/projects` | 门/房间/叠层样例；视差/实机布局待验 |
| F02 玩法动作 | 部分验证 | `QuestMachine` 状态/奖励纯模型 | 条件/回访/奖励模型；运行时接线仍待实机/候选开关 |
| F03 参考工程 | 部分验证 | `samples/projects/{paper_star,tide_lamp,old_station}` | 三工程定义/计划/构建/组合/pack；2026-12-20 `paper_star`（cjk=true）与 `zhi_x/defn_v2_main` 真实 UTMT 构建/应用/撤销实测（`paper_star` 产物 md5 `07c9faa2…` 对 README）；五房/双语切换/前台待验 |
| **F04 本地候选** | **部分验证（本页交付）** | `CANDIDATE.md`、`samples/final/*`、`tests/test_final_candidate.py` | 候选身份/清单/交接/干净归档演示/规模对账/回退与待验卡已交；真实游戏内与部分迁移项仍待验（§9） |

## 3. 干净环境复验与重建（F04.06–F04.10 / F04.27 / F04.36）

完整命令见 `samples/final/README.md`；以下为已在 2026-12-19 干净环境实测的记录（代码与样例与 D04 提交 `21ef1b1` 同源；最终候选提交仅追加本页/清单/校验测试）：

- **干净归档测试**：从 `git archive 21ef1b1` 解出到 `/tmp` 空目录（无 `.git`、无 `game.ios`），`PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest discover -s tests` → **1253 tests OK (skipped=9)**；`tools/gen_docs.py --check` 逐字节一致；Node 14+16+20 全通过。仓库检出（有 vendor 资产）为 1253 OK skipped=6；本候选加入 4 项校验测试后预期 1257。
- **真实 UTMT 沙箱作者全链（原始样例，无真实 Steam/存档/仓库 game.ios 写入）**：干净归档复制 `game.ios` 到 `/tmp` 副本，设 `UTMT_CLI=~/UndertaleModTool/UndertaleModCli/bin/Release/net10.0/UndertaleModCli.dll`、`DL_PYTHON=/opt/homebrew/bin/python3`：
  - 原始 `samples/c1-cjk/defn_ascii.yaml`：`samples/c1-cjk/prepare.sh --out /tmp/...` **rc=0**（plan/build/apply 预览/commit 全过；产物计算 `product_sha256=396d491d…`）；`verify.sh` **rc=0**（指纹链一致、O7 声明闸门仅 2 处已知声明内副作用、recovery-scan findings 0）；`undo.sh` **rc=0**（副本回基线 md5 `fc049850856dea4ef1427bbf5653fc47`）。
  - **编辑后（编辑/预览/构建/核对/撤销全路径）**：在干净归档内复制定义并改 `prompt`/`yes_text`（同一 `patch_id=det_c1_ascii`）；`prepare.sh --defn f04_edited_defn_ascii.yaml` **rc=0**（`defn_sha256 d4c87d99…` ≠ 原 `25e0b433…`；`product_sha256 2145526c…` ≠ 原 `396d491d…`）、`verify.sh` **rc=0**、`undo.sh` **rc=0**，副本 md5 回基线 `fc049850…`。
  - **早期 v2 样例**：干净归档 `/tmp` 副本上 `storyline-plan --file data_win --value samples/zhi_x/defn_v2_min.yaml` **rc=0**（`deterline.storyline-plan/v2`，`semantic_sha256 4c6c9859…`）；`storyline-build` **rc=0**（`product_sha256 1134eba8…`）；`storyline-apply --commit --no-steam-sync` **rc=0**、`storyline-undo` **rc=0**，副本 md5 回基线。
- **正常/异常路线独立重放（干净归档 CLI）**：
  - 正常：`authoring --value samples/authoring/requests/project_merge.json --json` **rc=0**、`ok:true`、`schema deterline.author-project-merge/v1`（输出 sha256 前缀 `708343dd…`）；16 个样例请求全部由本地测试与 checklist 覆盖。
  - 异常：`authoring --value samples/authoring/requests_invalid/invalid_op.json --json` **rc=1**、stderr 0 字节、stdout 中文错误信封 `deterline.author-error/v1`（`code=validation`，sha256 前缀 `ae314895…`）；`storyline-compose` 旧站对抗组 `letter_a.yaml` + `letter_c_conflict.yaml` **rc=1**、输出冲突表原因（同房同坐标 `room_ruins1 (220,280)`），未生成合并计划（`e840ea4d…`）。
- **两临时目录可复制性**：`samples/final/README.md` 提供 `T1`/`T2` 两个互不共享的运行目录命令；分别为纯模型验收（CLI/HTTP/样例）与真实 UTMT 沙箱作者路径，均不写仓库/真实 Steam。

- **2026-12-20 本地补充实测与复核修复（外层 25；`0fb8c4f` 干净归档实测 + 复核修复工作树浏览器扫描；全部 /tmp 副本，不含真实数据）**：
  - **干净归档（`0fb8c4f`）**：无 vendor 复制 → **1257 tests OK (skipped=9)**（49.911s）；复制 `assets/fonts/vendor/fusion-pixel-12px`（`zh_hans` md5 `0349f9f173558216daa5a9579537da8a`）→ **1257 tests OK (skipped=6)**（49.848s）；`gen_docs --check` 逐字节一致、Node 14+16+20；`c1-cjk` CJK `prepare/verify/undo` rc=0（38.5s / 4.4s / 0.80s），副本回基线 md5。
  - **真实 UTMT 沙箱（`0fb8c4f` 归档；dotnet 10.0.301 + UTMT CLI + Pillow 13.0.0/numpy 2.5.5 venv）**：`paper_star`（cjk=true）plan semantic `27d0a62d…` → build `product_sha256 c7140511…` → apply commit（md5 `07c9faa223d9f8d7c260b312ad414e86`，与 `samples/projects/paper_star/README.md` 一致）→ diff 68 → recovery 0 → undo 回基线（plan 26.8s / build 110.5s / preview 0.13s / commit 0.34s / diff 3.8s / undo 0.32s）；`zhi_x/defn_v2_main.yaml` plan semantic `23ec31ba73937c70cea07b5cba39cd4ebeef15d50e063ebfd6e07cbfbc580aa7`（与 `samples/zhi_x/README.md` 一致）→ build `ec51698e…` → apply md5 `bf064998…` → diff 65 → recovery 0 → undo 回基线（plan 21.3s / build 98.0s / preview 0.13s / commit 0.37s / undo 0.33s）。**197 次** `dotnet load -s` 调用全部逐次归档（paper_star plan 20/build 69、zhi_x 18/61、c1 prepare 23、diff/verify 2、apply/undo 0 次纯文件事务），均值 **1.44s**、最大 **2.40s**（外部 wrapper 计时；回执本身无 duration 字段，如实披露）。
  - **D04 实目录副本 48/48**（`/tmp` 副本）：merge/源引用/局部校验/重复检测/diff/change_package/roundtrip/三输入/模板影响/未用素材/PNG/catalog/export/批量替换/模板影响全通过；目录 hash diff 与写盘回读一致、原目录 hash 不变、symlink 调用方读边界已记录；另 CLI 复核 catalog digest `42aa67f9…` 与 change_package `843b0b4b…`（证据 `d04_assets_hash_recheck.json`）。
  - **F04 安装/迁移本地演练**：install fake HOME 28/28（`--check` 只读 rc1、`--skill` 4 个 symlink 幂等、部分失败/中断修复、`--update`、`--env`、`--uninstall` 输入 `n` 保留假 UTMT 并幂等、重装）；migration `/tmp` 副本 22/22（v1/v2 plan 只读、v2 build/apply/undo 回基线 md5、recovery 0、venv 提示 CJK 依赖 OK 而基础解释器如实缺 numpy、requirements.txt 列出 Pillow+numpy、无 v1→v2 自动重写器）。D04/F04 证据运行于 `023c6c7` 运行时（`source_head_measured_on` 字段），`0fb8c4f`/复核修复未改对应运行时模块。
  - **真实 Chrome 自动化（Chrome 159 headless + Playwright）**：初始扫描 **41/41**（对比度 5 状态/68–603 节点 0 失败最低 4.52；Tab 停靠焦点环全部可见；31 房 route 渲染 3.6ms/点击 68.4ms；长文本 1.2ms；authoring merge 62.5ms；console/page error 0、无外部请求）。复核修复后 **AX 树/200% 缩放/窄屏 18/18**：6 个可聚焦 `<pre>` 的 AX 名称与可见标签逐字一致；全量 AX 树 155 个可聚焦节点 0 无名（修复前 `023c6c7` 复现：6 个 pre 全无名、隐藏 file input 焦点环不可见）；200% 缩放（640×450 CSS/DPR2）project/visual/authoring 对比度 0 失败、无横向溢出、25 个 Tab 停靠焦点环全部可见、file input 焦点环可见；375/768/1280 无横向溢出。
  - **交叉审核修复（`0fb8c4f` 之后复核修复提交）**：6 个可聚焦 `<pre>` 改 `role="group"` + `aria-labelledby`（不再依赖 generic 上的 `aria-label`）；隐藏 file input 包入 `label.file-button` 并用 `.file-button:focus-within`（不依赖 `:has()`，兼容范围更广）；动态错误项 `role` 由无效 `listitem` 改 `button`；`.gitattributes` 以 `AUDIT_2026-11-07/** export-ignore` 将历史 `AUDIT_2026-11-07/` 排除出候选归档（仅 `C3b-游戏内验证报告.md` 以 `-export-ignore` 例外保留供 `tests/test_o2_step0.py` 读取）；`test_workbench`/`test_final_candidate` 断言加强（HTML 解析校验属性归属/完整 CSS 规则/11 项 required_files sha256+bytes/精确修复列表/export-ignore 例外）。

**F04.27 重放结论**：正常路线产物与既有 D04/22 实录的 schema/语义/确定性一致（输出字节哈希由当前版本固定）；异常路线均按预期 fail-closed、中文可定位、退出码与错误信封符合文档，无静默放行/假绿。`0fb8c4f` 干净归档无 vendor 时 1257 OK skipped=9（另 3 项因不入库 vendor 字体），复制 vendor 后 1257 OK skipped=6，均已实测并留证（外层 25），不是回归。

## 4. F04 实施包映射（F04.01–F04.40）

| 包 | 交付/证据位置 | 状态 |
|---|---|---|
| F04.01 | §0 冻结记录（候选身份/内外层 SHA/支持范围） | 已交（当前候选链/复核修复 SHA 见外层 25；历史 23 保留） |
| F04.02 | §5 既有/新增/合并对账（交叉引用 19 账本） | 已交（口径见 §5） |
| F04.03 | §2 支持矩阵（公开/实验/待实机以状态与证据列区分） | 已交 |
| F04.04 | §10 双席审核覆盖与残余（D02/D03/D04 记录） | 已交 |
| F04.05 | §9 未决问题与 §10 前台待验卡（缺材料单页） | 已交 |
| F04.06 | §3/`samples/final/README.md` §2 干净归档再生与测试 | 已实测（/tmp） |
| F04.07 | §3 干净归档 gen_docs/Node/UI 静态/纯函数复跑 | 已实测 |
| F04.08 | §3 CLI/路由/库接口同提交复验（104 action/50 op） | 已实测 |
| F04.09 | `samples/final/README.md` §2 T1/T2 两临时目录命令 | 已交 |
| F04.10 | `samples/final/manifest.json` + `tests/test_final_candidate.py` 哈希比对 | 已交/自动化校验 |
| F04.11 | §6 v1 正例 `samples/c1-cjk/defn_ascii.yaml` 全链 | 已实测（UTMT /tmp 副本） |
| F04.12 | §3/§6 早期 v2 `samples/zhi_x/defn_v2_min.yaml` plan/build/apply/undo | 已实测（无独立 v1→v2 自动迁移器，语义迁移见 §6） |
| F04.13 | §6 默认值/行为变化记录（v2 默认/typer/flag 白名单等，CHANGELOG 口径） | 已记录；旧工程重读由合同 fail-closed/显式字段保障 |
| F04.14 | §6 依赖配置升级预检（`requirements.txt`/`storyline-start`/`install --check`） | 已记录 + 2026-12-20 venv（Pillow+numpy）与基础解释器对照实测（25）；跨机安装仍待硬件环境 |
| F04.15 | §6 工具回退保留作者数据（定义/样例/回执路径） | 已记录/部分 + 2026-12-20 /tmp 实目录副本 apply/undo 与 install --uninstall 回退演练（25）；真实磁盘级回滚待实机授权窗口 |
| F04.16 | §8 最短恢复步骤（副本 `storyline-undo`/`recovery-scan`/ `.bak`） | 文档+沙箱实测；真实数据逐次授权 |
| F04.17 | §8 上一候选 `21ef1b1`/`38f72c9`/tag `v2.6.0-rc6` 定位与重建 | 已交（git tag/log） |
| F04.18 | §8 `.bak` 与 `storyline-undo` 回执兼容与无法确认区分 | 既有测试+文档；不混用 |
| F04.19 | §8 中断安装/构建/应用失败退出与材料保留 | 既有 journal/workspace/`FAILED` 口径与测试 + 2026-12-20 部分失败安装修复演练 28/28（25）；真实安装中断待验 |
| F04.20 | §10/§8 回放两个已修复历史问题（D04 baseline 绕过 + D03 receipt/model 拒绝测试） | 本地测试可复跑；详见 §10 |
| F04.21 | 本页 §0–§2（无上下文入口选择/材料） | 已交 |
| F04.22 | §11 旧路线图到本轮能力索引 | 已交 |
| F04.23 | §1 作者/维护者第一步 | 已交 |
| F04.24 | §0/§3 + `samples/final/manifest.json` Git↔包对账 | 已交 |
| F04.25 | §2 支持矩阵 + §5 原始证据指针 | 已交 |
| F04.26 | §2/§10 验收对象逐项查询（轨迹/真实副本/待验卡） | 已交/可复跑 |
| F04.27 | §3 正常+异常路线干净归档独立重放 | 已实测 |
| F04.28 | §7 可分享素材/私有数据/许可/指纹 | 已交 |
| F04.29 | §3/§9 失败/跳过/阻塞真实出口（skipped=6/9、rc 码） | 已交/实测 |
| F04.30 | §11 变更工具/夹具后的复现索引（旧脚本→新样例/命令） | 已交 |
| F04.31 | §5 候选功能↔提交↔测试↔样例追溯表 | 已交 |
| F04.32 | §10 前台一页卡（最小测试/输入/复位） | 已交（未来窗口使用） |
| F04.33 | §9 剩余问题与实测影响/重开条件 | 已交 |
| F04.34 | §8 选候选/撤回/风险/支持范围命令 | 已交 |
| F04.35 | §5/本页最终账本（可跨会话延续） | 已交（外层 23 历史冻结；外层 25 复核修复补充） |
| F04.36 | §3 干净归档 UTMT 真实副本编辑→预览→构建→核对→撤销 | **已实测**（原始+编辑两轮 + 2026-12-20 `paper_star`/`zhi_x main` cjk=true 增测，回基线） |
| F04.37 | 本页 + `samples/final/README.md` + 外层 25（含 23/24 历史；新会话仅看说明/日志/提交可判断） | 已交（待人工新会话复读验收） |
| F04.38 | 本地候选物（本页+清单+校验测试+提交 SHA/候选归档外层 25，历史 23/24 保留）与最终报告 | 已交（提交后记录 SHA/归档 sha256） |
| F04.39 | §5 规模与验证投入对账（实际新增/既有导入/挂起/合并口径） | 已交（估计口径如实） |
| F04.40 | §10 下一次亲自试玩最小清单（取自已验场景与恢复流程） | 已交（待窗口执行） |

## 5. 规模、验证投入与追溯（F04.02 / F04.24 / F04.31 / F04.35 / F04.39）

- **总量口径**：总计划 6 册 / 24 交付 / 960 实施包。本账沿用 19 账本方法：按能力簇合并、不逐包签字；本轮未将 960 包全部宣称完成。
- **基线导入（既有证据）**：A/B/C/F 等约 215 包为 16 号/R-41 既有证据（三房四门真链、O7、事务/journal/undo、CJK、状态投影、三套原创工程骨架等），本账标记 `既有证据`/`部分验证`，**不重复计入新开发**；详见 `19-17号任务账本.md` §一/§二。
- **17 号本轮实际新增（按能力簇）**：D02 工作台（`a2fcc06`，102 action 当时，838 测试）、D03 可视推演（`0a14a8a`，103 action，D03 194 tests）、E03 性能基准（`38f72c9`，+22 tests）、D04 创作流转（`21ef1b1`，104 action，D04 199 tests + Node14，全套 1253）；以及本轮 F04 本地候选/交接单/清单/校验测试（+4 tests → 1257）。
- **合并/不重复**：同一 `authoring` 路由/工作台/样例支撑 D04.01–40 多个包时按能力簇合并记录；测试数按各自独立验收计数；D03/E03 与既有证据交叉链接但不重复加包。**未闭包/挂起**：人工/辅助技术浏览器复验（自动化真实 Chrome E2E 2026-12-19 与 a11y/渲染扫描 2026-12-20 已过，外层 24/25）、真实游戏内运行/渲染/走位/存读档/CJK、Windows/Linux 游戏侧与 UTMT、跨硬件 E03 阈值/60fps/双轴横滚/多 NPC 捕获、真实 Steam/存档写入与恢复、五房扩展/双语切换实机、旧路线图历史证据未逐包重核等，仍按 §9/§10 明确标记；不把本地模型/模拟/沙箱当作实机。2026-12-20 已完成本地补充：D04 实目录副本、F04 安装/迁移演练、E03 真实 UTMT 沙箱计时与真实 Chrome a11y/渲染自动化（外层 25）。
- **功能→提交→验收追溯**：

| 能力簇 | 提交 | 自动化/样例证据 | 主要文档 |
|---|---|---|---|
| 事务/恢复/差异 O7 | `a612194` 前后/16 号提交链 | `tests/test_transactions_unittest.py`、`test_recovery_*`、`test_storyline_o7_structured.py` | 16 实录、`samples/c1-cjk` |
| 17 号 B/A 前置 | `65c0a69`、`5d01e4d`、`ef1878a` 等 | `test_storyline*`、`test_storyline_contract.py`、三工程测试 | 16 末段、18 实录 |
| D02 工作台 | `e0a9b27`→`a2fcc06` | `tests/test_workbench.py`、`workbench_model_test.js` | 20 实录 |
| D03 可视推演 | `0a14a8a` | 194 tests + Node 20+16、`samples/visual`、Chrome E2E 281 检查 | 21 实录、外层 24 |
| E03 性能基准 | `38f72c9` | `tests/test_perf.py` 22、`samples/perf` | 21 实录 |
| D04 创作流转 | `21ef1b1`（含双席 findings 清偿） | 199 tests + Node 14、`samples/authoring` 16+5 请求、Chrome E2E 342 检查 | 22 实录、`samples/authoring/README.md` §8、外层 24 |
| F04 本地候选 | `a825c5a`（历史冻结） | `tests/test_final_candidate.py` 4、`samples/final/manifest.json`、§3 干净归档实测 | 本页、外层 23 |
| F04 真实浏览器 E2E 复验 | 2026-12-19 复验提交（SHA 见外层 24） | Chrome 159 + Playwright：visual 281 / authoring 342 检查；favicon 404 修复 + `test_workbench` 断言 | 本页 §0/§9、外层 24 |
| 2026-12-20 无人工本地补充与复核修复 | `0fb8c4f` + 复核修复提交（SHA 见外层 25） | 干净归档 `0fb8c4f` 无 vendor 1257 skipped=9 / +vendor skipped=6；真实 UTMT 沙箱 `paper_star`/`zhi_x main`/`c1-cjk` 全链 + 197 次调用明细（均值 1.44s/最大 2.40s）；Chrome 扫描 41/41 + AX/200% 缩放/窄屏 18/18；D04 48/48（+CLI 哈希复核）、F04 28/22；7 项 a11y/卫生修复 + 断言加强 | 本页 §3/§9、外层 25、`evidence/local-supplements-2026-12-20/` |

- **Git↔包对账**：`samples/final/manifest.json` 记录版本/action/op/测试计数/基线 md5/关键文件 sha256 与 browser_e2e/local_supplements 结果；`tests/test_final_candidate.py` 自动核对（含 bytes、精确修复列表、export-ignore）；外层 23 记录历史冻结 `a825c5a` 与基线 `21ef1b1`，外层 24 记录 2026-12-19 真实浏览器复验，外层 25 记录 2026-12-20 补充与复核修复提交、证据和新候选归档。

## 6. 升级、迁移与回退（F04.11–F04.15 / F04.13 / F04.15）

- **定义版本**：v1（单房单 NPC 扁平）与 v2（多房/多 NPC/门/order/states）并存，`storyline._read_definition` 按 schema 分派、fail-closed；v1 正例 `samples/c1-cjk/defn_ascii.yaml` 干净归档实测（§3）；早期 v2 样例 `samples/zhi_x/defn_v2_min.yaml` 干净归档实测 plan/build/apply/undo（§3）。
- **迁移**：本候选无独立“v1→v2 自动重写器”；迁移路径 = 保留 v1 正例继续运行 / 按 v2 模板（`samples/zhi_x`、`samples/projects`）新建并用 `storyline-plan` 对照资源差异（`visual route/diff` 可看差异）。任何 v1 只读不写回、未知/不兼容字段由合同拒绝并给中文定位。
- **默认值/行为变化**：本候选不改 `2.6.0-rc6` 版本链；未静默改既有默认命令行为。历史变更（D03 新增 `visual`、D04 新增 `authoring`、工作台只读端点）均为新增 action/tab，旧命令入口保持；CHANGELOG 顶部未发布区逐项列出。v2 定义的 `cjk`/`flag_id`/`typer` 等既有合同默认由 `storyline` 模块与 `storyline-contract` 自描述，升级前先跑 `storyline-plan`/`storyline-start` 预检。
- **旧依赖配置升级**：依赖仅标准库为主；CJK 字体管线需要 Pillow+numpy（`requirements.txt`），`storyline-start` 会提示缺失；`install.py --check` 只读检查 dotnet/UTMT 环境；升级后旧工程先跑 `python3 tools/release_check.py --skip-tests` 与 `storyline-plan` 预检，缺工具时给可行动提示而非静默失败。
- **工具回退保留作者数据**：作者定义/样例/README 在仓库或用户目录；构建工作区与回执位于 `<目标目录>/.deterline/`，回退工具代码（git checkout/revert）不删除这些文件；`.deterline/workspaces` 中的工作区副本与 `storyline-<patch_id>/build.json/receipt.json` 可继续被同版本/兼容版本读取；旧 `.bak` 与 `storyline-undo` 回执语义分别处理（见 §8）。真实数据回退仅授权窗口逐次确认。

## 7. 可分享素材、私有数据与许可（F04.28）

- **许可**：仓库代码/文档为 AGPL-3.0（根 `LICENSE`）；原创样例定义/JSON/PNG/哈希为合成原创，无第三方美术/字体/文本；`ROOMS_GUIDE` 等游戏名称参考属事实性索引，不含游戏资源字节。
- **可分享范围（随仓库）**：`samples/**` 的原创 `defn_*.yaml`/`samples/authoring/requests/**`/`samples/visual/**`/`samples/perf/README`、`samples/projects/**` 定义与 README、代码/文档/测试。`samples/authoring` 的 PNG 是本地生成 1×1/2×2/1×2 纯色占位 base64；`tests/**` 只用 tempfile/合成夹具。候选源码归档经 `.gitattributes` 的 `AUDIT_2026-11-07/** export-ignore` 排除仓库内历史 `AUDIT_2026-11-07/` 目录（该目录为 2026-11-07 既有历史审计/探针材料，含本机路径与 Steam 默认路径引用，仅在外层审计仓库维护，不属于可分享候选内容）；仅 `AUDIT_2026-11-07/C3b-游戏内验证报告.md`（无本机用户名/Steam 路径）以 `-export-ignore` 例外保留，供既有 `tests/test_o2_step0.py` 读取。
- **私有/不随库（`.gitignore` 且不入候选分发）**：`game.ios`、`file0`、`undertale.ini`、`*.bak*`、`*.snap*`、`.deterline/`、`build/`、`cjk_work/`、`rooms_scan.json`、`.mimosa/`、`.v2c/`、`assets/fonts/vendor/`（OFL 字体需自行下载并核验 md5）、`__pycache__/`、`AUDIT_2026-11-07/`（仓库内历史审计材料；除 `C3b-游戏内验证报告.md` 外经 `.gitattributes` `export-ignore` 不进入候选归档）。候选文档/样例/测试输出不含本机用户名/绝对路径；`samples/authoring` 测试扫描样例 JSON、文档与错误输出禁止本机路径标记；仓库内历史 `AUDIT_2026-11-07/` 文本不在候选分发范围。
- **指纹/核查命令**：`samples/final/manifest.json` 含关键可分享文件 sha256；§3 与 `samples/final/README.md` 提供 `git ls-files`/`git status`/`tools/gen_docs.py --check`/测试与 `md5 game.ios` 核查；`samples/final/README.md` §5 给出分享前检查表。

## 8. 选择候选、撤回与恢复（F04.16–F04.19 / F04.34）

### 8.1 选候选与代码撤回

- 当前候选 = 本页所在提交（含 2026-12-20 双席交叉审核 findings 修复；提交链与 SHA/候选归档见外层 25）；历史冻结/上一批：`a825c5a`（外层 23）、`023c6c7`（外层 24 浏览器 E2E）、`0fb8c4f`（外层 25 初版；其候选归档因包含历史 `AUDIT_2026-11-07/` 目录已由复核修复归档替代并删除旧包）；更早基线：`38f72c9`（E03）、`0a14a8a`（D03）、`a2fcc06`（D02）、tag `v2.6.0-rc6`（旧 I 批次）。查看：`git log --oneline --decorate`、`git show <sha>`。候选归档只保留 `.gitattributes` 例外的 `AUDIT_2026-11-07/C3b-游戏内验证报告.md`。
- 回退代码（本地工作区）：单文件 `git checkout <候选或上一提交> -- <文件>`；整批 `git revert <候选提交>`（历史验证无冲突；按需先 `--no-commit` 审阅）；回退后重跑 `python3 tools/release_check.py --skip-tests` 与 `tools/gen_docs.py --check`。**不要移动已发布 tag**；发布新候选用新提交/新 tag。
- 回退安装（本机 Agent Skill）：`python3 install.py --uninstall`（只删 Skill 链接与环境变量指向，不删仓库/作者数据）。

### 8.2 数据/沙箱撤回（危险动作仅授权窗口）

1. 先看 `python3 run.py --action recovery-scan --dir <目标目录>`（只读）；`findings:0` 才可继续；异常按 scan 分类执行 `recovery-apply`/`recovery-clean`（对真实数据须逐次值守确认）。
2. 沙箱/副本撤销：`python3 run.py --action storyline-undo --value <defn.yaml> --dir <副本目录>`（按回执 `before_sha256` 匹配备份，成功后回执 `undone`；重复撤销为可识别 no-op；目标被改/备份缺失会拒绝并保留材料）；通用 `.bak` 用 `undo --value <game.ios>`；工作区用 `sandbox-restore`/`experiment-restore` 并先 `backup-index` 定位。
3. 旧 `.bak` 与新版 `storyline-undo`：叙事补丁优先用回执绑定的 `storyline-undo`（来源/指纹可核）；无回执或旧 `.bak` 用通用 `undo`；无法确认前态时两者都拒绝而不是猜测（勿手动覆盖回执/备份）。
4. 中断处理：构建/应用失败时现场保留（`.deterline` 工作区/journal、`FAILED` 标记、`.new` 孤儿）并按 `recovery-scan` 提示；不自动清理；候选安装中断先 `install.py --check`/重跑 `--update`。

## 9. 剩余问题与重开条件（F04.05 / F04.29 / F04.33）

| # | 未验/问题 | 实测影响 | 重开/关闭条件 |
|---|---|---|---|
| 1 | 真实浏览器人工/辅助技术复验（视觉对比度细判、屏幕阅读器、人工全序、人工逐项签收） | 自动化真实 Chrome E2E（2026-12-19：visual 281 + authoring 342）、2026-12-20 对比度/焦点/ARIA/渲染扫描 41/41 与复核修复后 AX 树/200% 缩放/窄屏扫描 18/18 已过（对比度 0 失败、AX 全量 155 个可聚焦节点 0 无名、6 个 pre 名称与可见标签一致、200% 缩放无溢出/焦点环可见；修复 6 个 pre 命名、隐藏 file input 焦点环、错误项 role）；人工视觉/AT 差异仍未覆盖 | 真人在桌面浏览器按 `samples/authoring/checklist.md` 与 `samples/visual/checklist.md` 逐项复验并记录；修后复跑 `test_authoring_ui`/`test_visual_ui`、`test_workbench` 与 Chrome/AX/缩放扫描 |
| 2 | 真实游戏内运行：C1/C1v2/F03 工程导入真实游戏、走位/渲染/CJK/存读档；UTMT 沙箱已过 | 沙箱级不等于游戏级；2026-12-20 增测 `paper_star`/`zhi_x main`/`c1-cjk` 真实 UTMT 构建/应用/撤销全链（回基线 md5），但游戏内渲染/按键/真实存档未证 | 授权实机窗口按 `15-SOP` + `18` 实录步骤加载候选副本，记录观察与恢复；关闭时给 in-game 证据 |
| 3 | D04 清理未引用素材/批量替换/模板影响等模型外文件系统扫描（真实工程异形布局/编码/符号链接） | **2026-12-20 已完成 /tmp 实目录副本演练 48/48**（merge/源引用/局部校验/重复/diff/变更包/roundtrip/三输入/模板影响/未用素材/PNG/catalog/export/批量替换；写盘回合、原目录 hash 不变、symlink 调用方读边界已记录）；真实用户工程异形布局仍不承诺 | 真实工程副本逐次对账；失败回退到约定布局或扩适配层 |
| 4 | 早期 `zhi_x`/`paper_star`（cjk=true）CJK 构建与干净归档缺 vendor 字体/Pillow 的 3 个 skip | **2026-12-20 已在 /tmp 干净归档复制 vendor 字体（md5 校验）+ Pillow/numpy venv**：1257 OK skipped=6；`c1-cjk`/`paper_star`/`zhi_x main` 真实 UTMT 全链 rc0、回基线 md5；`paper_star` 产物 md5 `07c9faa2…` 与 README 一致；未带 vendor 的分发归档仍按设计 skipped=9 | 分发归档需跑 CJK 测试时按 `requirements.txt` 与 README 自备 vendor 字体（OFL） |
| 5 | Windows/Linux 游戏侧/UTMT、跨硬件 E03 阈值、60fps 重采样/双轴横滚/多 NPC 捕获 | 2026-12-20 已在本机 macOS 做真实 UTMT 沙箱计时（197 次调用明细均值 1.44s/最大 2.40s）与真实 Chrome headless 渲染/键盘/对比度/200% 缩放扫描；跨平台/跨硬件/60fps/双轴横滚/多 NPC 仍未验 | 对应平台准备自备数据与 UTMT，跑 `release_check`+平台样例；性能用 `--json` 另机复跑比较 thresholds |
| 6 | `project/build_from_three_inputs` 缺省主语言按字典序、roles/doors 映射按 ID 排序（已文档化）；`rooms`/`states` YAML 文本顺序不承诺逐字节保留输入顺序 | 若调用方依赖原 YAML 排版顺序，需显式列表/显式 `primary_lang` | 需要文本级保序时用显式列表或 `primary_lang`；若后续要求键序无关文本输出，扩展模板/YAML 序列化测试 |
| 7 | localization `runtime_leak_check` 仍 O(entries×notes) 但上限 100000 比较；project/assets 顶层未知字段忽略；GML 引用扫描为轻量实现 | 超限快速拒绝；未知字段无副作用但可能掩盖拼写；复杂 GML 可能漏引用 | 若需大表高效检查改算法（AC/索引）并保持输出；如需严格字段新增版本化 allowlist；真实 GML 工程按样例对账再扩 |

**失败/跳过/阻塞真实出口**：审计/测试失败用非零 rc/中文错误/错误信封（不得假绿）；`skipped=6`（仓库检出）为既有 opt-in 环境桩；干净归档 `skipped=9` 多 3 项因不入库 vendor 字体/Pillow（2026-12-20 补齐 vendor 字体 + Pillow/numpy 后为 `skipped=6`）；人工/辅助技术浏览器、实机/跨平台保持阻塞待验；任何“失败却写通过”都按缺陷重开。

## 10. 前台一页卡、审核与下一次试玩最小清单（F04.04 / F04.32 / F04.37 / F04.40）

### 10.1 独立复核覆盖（F04.04）

- **D02**：双席 A/B PASS-with-findings → 清偿 `da67d15` → 复评 PASS-with-findings → `a2fcc06` 清 P3；记录见 20 实录。
- **D03**：独立预审 + 双席 A/B（A PASS-with-findings/B FAIL-with-findings）→ findings 全部清偿（`0a14a8a`）；按用户口径小阶段修复未二次审核；见 21 实录。
- **D04**：双席 A PASS-with-findings、B FAIL-with-findings（P1-1 + 5 P2 + 5 P3）→ 全部清偿（`21ef1b1`）；主代理复跑全套 1253 + `release_check` 全量；见 22 实录 §3。
- **F04**：本候选文档/清单/校验测试由主代理自验并在外层 23 留痕；未另行安排第三席审核（收尾文档/证据对账，不改变运行时代码）；已审代码/未重审修订位置以本页与 22 实录为准。
- **2026-12-20 本地补充复验与双席交叉审核**：主代理先完成本地补充（真实 UTMT 沙箱增测、真实 Chrome a11y/渲染扫描、D04/F04 本地演练）并提交 `0fb8c4f`；随后按用户要求并发双席交叉审核（A 席：代码/测试/清单；B 席：证据/声明/卫生/完整性），两席均 **PASS-with-findings**（无 P0/P1；P2×8、P3×13 合并去重后共 15 项），全部 findings 已在复核修复提交清偿（6 pre 合法 role/aria-labelledby、file-button `:focus-within`、错误项 role、`.gitattributes export-ignore` 排除 `AUDIT_2026-11-07/**` 仅保留 `C3b-游戏内验证报告.md` 供既有测试、200% 缩放与 AX 树 18/18、E03 197 调用全量归档与 source_head 标注、文档当前候选/数字口径修正、测试断言加强、证据 harness 与修复前复现归档）；主代理复跑全套 1257 + `release_check` + 干净归档后推送；证据与清偿逐条见外层 25 §7。

### 10.2 前台/真人一页卡（未来实机窗口）

- **最小前提**：macOS 本机、Python 3.14（`/opt/homebrew/bin/python3`）、`UTMT_CLI=$HOME/UndertaleModTool/UndertaleModCli/bin/Release/net10.0/UndertaleModCli.dll`、dotnet 10；干净 `game.ios` md5 `fc049850856dea4ef1427bbf5653fc47`；只操作 `/tmp` 副本或授权沙箱；真实 Steam 写入须窗口授权并逐次确认。
- **最小测试输入**：`samples/c1-cjk/defn_ascii.yaml`（v1 ASCII，已实测全链）、`samples/zhi_x/defn_v2_min.yaml`（v2 计划/构建，已实测）、`samples/zhi_x/defn_v2_main.yaml`（三房原始实机样例，见 18 实录）、`samples/projects/paper_star`（F03 工程，cjk=true 需 vendor 字体；实机走位待验）。
- **桌面浏览器卡**：`python3 run.py --action workbench` → 操作 `tab-visual`（route/room/session/text/diff/receipt/bundle）与 `tab-authoring`（模块/op/预设/请求 JSON/导出/复制/错误态）；记录真实浏览器/窗口大小/结果；对照 `samples/visual/checklist.md` 与 `samples/authoring/checklist.md`。自动化真实 Chrome E2E 已于 2026-12-19 通过（外层 24）；2026-12-20 自动化对比度/焦点/ARIA/渲染 41/41 与 AX 树/200% 缩放/窄屏 18/18 已过并修复可访问性缺陷（外层 25）；本卡保留给人工视觉/辅助技术复验。
- **实机卡**：按 18 实录/15-SOP：真实备份并核对哈希 → 替换为运行目录已应用副本 → `steam://run/391540` → 走位/ASCII 文本/Yes·No/once/重进/存读档；随后恢复备份并核对 md5；候选级实机待验项见 §9。
- **复位**：`samples/c1-cjk/undo.sh <运行目录>`（副本回基线）；真实数据按窗口恢复备份；清理 `/tmp` 运行目录；工作台 `Ctrl+C` 关闭。

### 10.3 下一次亲自试玩最小清单（F04.40）

1. 核对仓库/真实 `game.ios` md5 与 `samples/final/manifest.json`；跑 `python3 tools/release_check.py --skip-tests`（或候选校验测试）。
2. 用 `samples/c1-cjk/prepare.sh --defn samples/c1-cjk/defn_ascii.yaml --out /tmp/<new>`（或 `zhi_x/defn_v2_min.yaml` 的 CLI plan/build/apply）生成已应用副本，确认回执指纹与基线。
3. 按授权窗口 SOP 将副本应用到真实安装前先备份并哈希核对；启动游戏验证 C1 ASCII 触发/选择/once/重进/存读档，随后恢复备份并核对 md5。
4. 可选三房样例（`samples/zhi_x/defn_v2_main.yaml` + 18 实录已验证路线）复走接受/拒绝/回访/存读档；记录任何偏差。
5. （自动化已覆盖，可选人工复验）打开工作台在真实浏览器复核 `tab-visual` 与 `tab-authoring` 各 3 个代表请求，记录下载/剪贴板/键盘/错误态；自动化结果见外层 24，2026-12-20 可访问性/渲染/200% 缩放补充见外层 25。
6. 收尾：`undo.sh`/`storyline-undo` 回基线、`recovery-scan findings:0`、清理 `/tmp`、记录窗口证据（图/帧/文字）并回填 19 账本/待验卡。

## 11. 旧路线图到本轮能力的索引与复现索引（F04.22 / F04.30）

| 旧文档/工具 | 本轮落点 | 复现/重试入口 |
|---|---|---|
| 03 长期路线图阶段 0–2；`samples/c1-cjk` 旧单脚本 `C1-支线脚本` | 事务/recovery/undo/O7 仍有效；C1 拆为 `samples/c1-cjk/{prepare,verify,undo}.sh` + `defn_gate.py` | 旧脚本已由三阶段样例替代；重跑用 `samples/final/README.md` §3 |
| 12/13 四个月计划 A/B/C 线 | `storyline-*`（v2/contract/geometry/compose/pack/undo/flag/view-track）+ D01 CLI | `python3 run.py --action storyline-start`；`tests/test_storyline*.py` |
| 16 号计划包 01–40 / 17 结项报告 | 三房真链、v2、组合/pack、三套 F03 工程、`samples/zhi_x` | `samples/zhi_x/README.md`、`samples/projects/*`、18 实录 |
| 17 号总计划 A/B/C/F 旧口径 | A/B/C 既有能力经 16/R-41 导入；D 卷新增 D02/D03/D04；E03 性能；F04 本候选 | `19-17号任务账本.md` §一/§七、本页 §2/§5 |
| 旧 95 命令/103 action 文档 | 现 **104 action**；`authoring` 新增，D03 `visual` 新增；help goldens/README/COMMANDS/SKILL 由 `tools/gen_docs.py` 生成 | `python3 tools/gen_docs.py --check`；`tests/test_dispatch_coverage.py` |
| D03 `visual` 旧样例/回执命令 | 仍有效（`samples/visual` 11 请求+6 fixtures）；`tab-visual` 在 SPA | `samples/visual/README.md` + `checklist.md`；`tests/test_visual*.py` |
| E03 性能基准 | `deterline.perf` 5 workloads/7 stages/6 views；`samples/perf/README` | `PYTHONPATH=scripts /opt/homebrew/bin/python3 -m deterline.perf --quick --json`；真实 UTMT 仅探测不造假 |
| D04 创作流转新增 | `authoring` 50 op/CLI/HTTP/`tab-authoring`/`samples/authoring` | `samples/authoring/README.md` §8 任务册真实 40 包矩阵 + `checklist.md` |
| 已变更工具/夹具的旧证据复跑 | 旧回执/样例若引用旧版本/旧路径，按 `CHANGELOG.md` 未发布区与 20/21/22 实录对账；领域测试/脚本已更新 | 先跑 `python3 tools/release_check.py --skip-tests`、D04/D03 专项与 Node；当前全量 1257 通过（skipped=6） |

## 12. 最终交接（F04.37 / F04.38）

- 新会话只需：本页 → `samples/final/README.md` → `19` 账本 / 22 实录 / 外层 23 最终报告 / 外层 24 浏览器 E2E / 外层 25 本地补充与复核修复实录；按 §3 复跑干净归档或仓库测试即可得出相同结论。
- 候选冻结：本地候选 = 本提交 + `samples/final/manifest.json`（关键文件 sha256）+ 外层 23（历史冻结）/24（浏览器 E2E）/25（2026-12-20 无人工本地补充 + 双席复核修复）。本候选不发布到公共渠道、不修改真实 Steam/存档（遵循用户授权边界）；候选源码归档排除历史 `AUDIT_2026-11-07/**`（仅保留 `C3b-游戏内验证报告.md` 例外，`.gitattributes` `export-ignore`/`-export-ignore`）。
