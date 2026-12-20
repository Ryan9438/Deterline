# Deterline 性能基准（E03）

`scripts/deterline/perf.py` 提供可复跑的纯模拟性能基准与证据报告，schema 为
`deterline.perf/v1`。它只使用 Python 标准库和仓库内纯函数/纯模型：
**不启动外部进程、不访问网络、不读写真实存档/Steam 目录/游戏数据**，
临时工作区只用 `tempfile` 并在结束后清理。

## 命令

在仓库根目录运行（解释器可用本机 `python3`；示例写绝对路径便于对照）：

```bash
# 快速模式（减迭代/减资源规模；仍覆盖全部阶段与六视图；整套测试也用此模式）
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m deterline.perf --quick --json

# 完整模式（含 50,000 项合成资源目录规模与更多迭代）
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m deterline.perf --json

# 人读摘要（默认 stdout）
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m deterline.perf --quick

# 仅写用户显式指定的报告路径（测试不会对仓库调用 --out）
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m deterline.perf --quick \
  --out /path/to/report.json
```

测试（进程内调用，不启动外部进程）：

```bash
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_perf -v
```

## 证据分级

- `local-python`：直接调用仓库内纯函数（`workbench.core.validate_definition`、
  `serialize_definition`、`visual.build_view`、合成资源查询）。
- `pure-model`：`perf.py` 内纯模型 plan/compile（无 UTMT 时的替代，不代表真实
  GML/UTMT 编译）。
- `simulated`：合成构建、图集/缓存/工作区/批量样例模拟。
- `real_utmt`：只探测 `UTMT_CLI` 是否设置并返回可用性/原因/步骤，**不调用
  外部工具、不伪造数字**；无工具环境返回 `{available: false, ...}`。

## 报告字段（`deterline.perf/v1`）

| 字段 | 内容 |
|---|---|
| `schema` / `identity_sha256` | 报告版本与本次配置+输入指纹的确定性身份 |
| `environment` | Python 版本/实现、platform、machine、CPU 核数、工具版本；不含时间戳/时区/用户名/路径 |
| `config` | 模式（`quick`/`full`）、迭代次数、资源规模、查询数、预算与阈值参数 |
| `workloads` | 固定 5 种工作量：`single_room`、`three_rooms`、`multi_chapter`（8 房/16 NPC/16 门/17 状态）、`long_text`、`resource_index`；含输入 `input_sha256`、`defn_sha256` 与规模计数 |
| `results` | 每个 workload × 7 阶段：`precheck`、`serialize`、`index`、`plan`、`compile`、`build`、`compare`；每项含 `iterations`、`cold_ms`、`warm_ms`、`median_ms`、`p95_ms`、`min_ms`、`max_ms`、`output_sha256`、`deterministic`、`correctness`、`evidence_level` |
| `views` | 六种 `visual.build_view` 视图：`route`/`room`/`session`/`text`/`diff`/`receipt`；大图/长文本/大 diff/回执链样本与同样的计时字段 |
| `cache` | 冷/热缓存场景（validate/serialize/route/text）：`uncached_ms`、`cold_ms`、`warm_ms`、命中/未命中、`equivalent`、`difference_fields`；`invalidation` 给出 A→B→A 失效对照；perf 自持 LRU，不修改现有模块 |
| `memory` | `tracemalloc` 峰值与增长类别：`input`/`parse`/`cache`/`atlas`，含 `dominant_category`（仅 Python 堆） |
| `workspace` | 临时合成工作区类别字节（候选/事务/证据/缓存/临时派生）、预算与可回收建议、只读清单、写入前后证据、两种失败留档、重复构建增量、快照恢复对账、分段复跑计划与清理确认 (`cleaned`/`residue_exists`) |
| `resource_benchmarks` | 合成目录 200/2000/50000 项：部分/完整 JSONL 文本采集、按 `max_items`/`max_bytes`/`time_budget_ms` 停止与进度、基线 vs 预建索引查询、重复解析缓存前后、输出哈希一致性 |
| `compile_sim` | 模板解析重复调用跟踪（baseline vs memo）、逐操作耗时回执、小/大字集图集构建时间与空间、去重、原始像素/派生纹理/临时转换对账、两种图集缓存策略对比与声明核对、小字集 lazy vs eager、文本/相机预览刷新成本、批量语言样例预查结论、trace 开关开销 |
| `workbench` | `view_builds`、查询与呈现成本分开的 `cost_split`、分页/分批查询对比、数据层前进/后退顺序稳定；键盘 UI 与浏览器渲染标为待前台 |
| `improvements` | 至少 1 项测量驱动改进（资源索引预建、模板解析 memo、重复校验缓存；输出哈希一致 + 前后耗时 + 净收益），以及不采用候选（小字集全量预建图集：输出一致但更慢/更占地，保留按需实现） |
| `thresholds` | 基于本次运行 warm median 的宽松阈值（`max(floor_ms, warm_median × factor)`）与逐项判定；仅同机同配置复验依据 |
| `semantics` / `replay` | 优化/缓存前后关键输出哈希一致证据、输入指纹；合成快照与备份恢复哈希对照可重放 |
| `adjacent_log` | 区分 `cold` / `warm` / `optimized` 的对照日志 |
| `hotspots` | 按 warm median 排序的热点与优化候选建议 |
| `entries` | `simulated` 可跑入口（命令/证据级别）；`real_utmt` 诚实探测结果（不执行、不造假数字） |
| `limitations` | 无真实 UTMT/游戏、仅纯模型与合成数据、计时受机器负载影响、UI/键盘需前台浏览器、tracemalloc 局限、真实构建待前台 |
| `e03_coverage` | E03 包号对应的本地/模拟/待真实环境/待浏览器覆盖声明 |

## 本地诊断步骤（用本工具判断主要瓶颈）

1. 先跑 `--quick --json` 看结构与热点，再跑一次非 quick 取正常规模数字。
2. 查 `results` 和 `views` 的 `warm median` 与 `thresholds`：若某项远高于同场景
   历史值，先看是否机器负载/解释器版本变化；`thresholds` 只适合同机复验。
3. 查 `hotspots.top` 与 `workbench.cost_split`：区分查询成本（毫秒级或更低）与
   视图构建呈现成本（通常为本地纯开销主项，如 `view:diff`、`view:text`、
   `multi_chapter:precheck`）；大图/长文本视图优化候选为重复视图缓存或分段构建，
   本轮不修改现有模块。
4. 资源目录瓶颈看 `resource_benchmarks.scales[].query`（query-only 与含索引构建
   的 end-to-end speedup、净收益）与 `parse_cache`（解析调用由 8→1）；采集失败
   定位看 `collect.partial` / `time_budget_demo` 的 `stopped_reason`、
   `categories_seen`、`progress`。
5. 内存/空间看 `memory.categories`（本次 dominant）与 `workspace.reclaimable_bytes`；
   清理确认 `cleaned=true, residue_exists=false`。
6. 验证优化没有语义漂移：看 `semantics.all_equal` 与各改进项的
   `outputs_identical`/`baseline_sha256 == optimized_sha256`。
7. 真实 UTMT/浏览器项：`entries.real_utmt` 仅探测；如 `available=false`，按
   `steps` 到前台可见会话执行，勿把 `simulated`/`pure-model` 数字当成真实构建。

## 本地外部补充实测（2026-12-20，不改 perf 报告口径）

`deterline.perf` 仍保持纯本地/不调用外部进程；以下为不依赖人工的本地沙箱/浏览器补充证据（详见外层 `AUDIT_2026-11-07/25-无人工本地复验补充-2026-12-20.md` 与 `evidence/local-supplements-2026-12-20/`）：

- **真实 UTMT 沙箱**（`0fb8c4f` 干净归档 + vendor 字体 + Pillow 13.0.0/numpy 2.5.5 venv；dotnet 10.0.301；仅 `/tmp` 副本）：`paper_star`（cjk=true，3 房/4 门/4 NPC）plan 26.8 s / build 110.5 s（`product md5 07c9faa2…`，对 `samples/projects/paper_star/README.md`）/ apply 预览 0.13 s / commit 0.34 s / diff 3.8 s（68 处）/ recovery 0 / undo 0.32 s 回基线；`zhi_x/defn_v2_main`（cjk=true）plan 21.3 s / build 98.0 s / preview 0.13 s / commit 0.37 s / undo 0.33 s 回基线（semantic `23ec31ba…` 与 README 一致）；`c1-cjk` CJK `prepare/verify/undo` 38.5 s / 4.4 s / 0.80 s。PATH 前置 dotnet wrapper 记录 **197 次** UTMT `load -s` 调用全部逐次归档（paper_star plan 20/build 69、zhi_x 18/61、c1 prepare 23、diff/verify 2、apply/undo 0 次纯文件事务），单次均值 1.44 s、最大 2.40 s。对应 E03.05/13/14/38 的真实环境补充：E03.13 批量最小范围 = 单次构建内多次 UTMT 脚本串联 + 一次事务提交（apply/undo 零 UTMT）；E03.14 逐调用计时来自外部 wrapper（构建/应用回执本身不含 duration 字段，如实披露）。
- **真实 Chrome 159 headless + Playwright（1280×900）**：六视图 + diff/receipt 共 7 个样例请求上报渲染 1.1–2.7 ms（点击→结果可见 60–79 ms，含 harness 开销）；合成 31 房 route 渲染 3.6 ms（点击→可见 68.4 ms），键盘 33 停靠到达首节点并可 Enter 定位 `rooms.r01`；长文本 1.2 ms；`authoring project_merge` 点击→结果 62.5 ms（5,458 字符）；in-flight 状态文本可见且键盘可响应（无显式中止按钮，登记为后续增强）。复核修复后 AX 树/200% 缩放（640×450 CSS/DPR2）/窄屏扫描 18/18：全量 155 个可聚焦节点 0 无名、6 个 pre 名称与可见标签一致、200% 缩放对比度 0 失败/无横向溢出。跨硬件、60fps 重采样、双轴横滚、多 NPC 捕获与真实游戏内/跨平台仍待验。
