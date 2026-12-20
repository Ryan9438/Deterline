# Deterline 17 号本地候选 · 验收 / 重建 / 交接准备文件（F04.09 / F04.10 / F04.27 / F04.36）

本目录是最终候选的可复制验收入口：所有命令以仓库根为起点，临时目录放 `/tmp`（或用户自选 `<work-dir>`），**不写仓库跟踪文件、不写真实 Steam/存档、不调用游戏**。实际本机干净归档实测结果见仓库根 `CANDIDATE.md` §3 与工作区外层 `AUDIT_2026-11-07/23-F04最终候选包与交接单-2026-12-19.md`（历史）；2026-12-19 真实浏览器复验修订见外层 `AUDIT_2026-11-07/24-工作台真实浏览器E2E复验-2026-12-19.md`（历史）；2026-12-20 无人工本地补充复验 + 双席交叉审核修复（真实 UTMT 沙箱 CJK/F03 全链与 197 次调用明细、真实 Chrome a11y/渲染/AX/200% 缩放扫描、D04/F04 本地演练、可访问性与归档卫生修复）见外层 `AUDIT_2026-11-07/25-无人工本地复验补充-2026-12-20.md`；本文件只给出可复制步骤与预期出口。

## 1. 先决条件与候选身份

- 仓库根：`<repo-root>`（`CANDIDATE.md` 所在目录）；提交：D04 `21ef1b1` + F04 候选文档/清单/校验提交（历史冻结 `a825c5a`，见外层 23）+ 2026-12-19 真实浏览器复验修订 `023c6c7`（外层 24）+ 2026-12-20 无人工本地补充 `0fb8c4f`（外层 25）+ 双席交叉审核 findings 修复提交（当前候选 SHA/候选归档见外层 25）。
- Python：`/opt/homebrew/bin/python3`（3.14.5；纯标准库测试可其他 ≥3.10，但 golden/环境声明以 3.14 为准）；Node v24.21（仅前端纯函数测试）。
- 真实游戏基线（仅当跑 UTMT 沙箱/实机时需要用户自备）：`game.ios` md5 必须为 `fc049850856dea4ef1427bbf5653fc47`；候选仓库**不携带** game.ios/存档/vendor 字体。
- UTMT 沙箱可选：`export UTMT_CLI="$HOME/UndertaleModTool/UndertaleModCli/bin/Release/net10.0/UndertaleModCli.dll"`、`export PATH="/opt/homebrew/bin:$PATH"`、dotnet 10；`DL_PYTHON=/opt/homebrew/bin/python3`。无 UTMT 时全部纯模型/CLI/HTTP/Node/静态检查仍可执行，只跳过 UTMT 沙箱步骤。
- 环境/依赖自检：`python3 install.py --check`（只读；rc=0 齐备或 rc=1 fresh 环境缺项都属可行动提示）；`/opt/homebrew/bin/python3 --version`；`node --version`；`md5 -q <path>/game.ios`（需要时）。

## 2. 仓库检出验收（本地候选门槛）

```bash
cd <repo-root>
# 1) 清单身份/关键文件 sha256 自校验（4 项）
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_final_candidate -v

# 2) 全量自动化（仓库检出预期 1257 tests OK skipped=6；skipped=6 为既有 opt-in 环境测试）
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest discover -s tests

# 3) Node SPA 纯函数（14 + 16 + 20）
node tests/workbench_authoring_model_test.js
node tests/workbench_model_test.js
node tests/workbench_visual_model_test.js

# 4) 文档/命令表/发布自检（要求工作树干净；会再跑一次全量单测）
python3 tools/gen_docs.py --check
/opt/homebrew/bin/python3 tools/release_check.py
```

预期出口：候选校验 4 OK；全量 `Ran 1257 tests ... OK (skipped=6)`；Node 分别 `14/16/20 tests passed`；`gen_docs` 报 3 份文档逐字节一致；`release_check` 全部通过（clean tree/版本链 `2.6.0-rc6`/104 action/install --check/全量测试）。失败时按输出中文错误定位；不要修改真实数据或跳过断言来凑绿。

## 3. 干净归档重建与两个临时目录验收（F04.06–F04.10 / F04.27 / F04.36）

准备两个互不共享的临时目录：`T1=/tmp/dl17_accept_model`（纯模型/CLI/HTTP/Node 验收）与 `T2=/tmp/dl17_accept_utmt`（真实 UTMT 沙箱作者全链，仅在有 `game.ios` 与 UTMT 时执行）。**不要复用已有目录**（存在即删/换新名，避免旧产物混淆）。

```bash
# 0) 从干净提交生成源码归档（无 .git；不含 gitignored 的 game.ios/存档/vendor 字体）
CAND=<candidate-commit-sha>          # 例：D04 基线 21ef1b1 或本候选提交
T1=/tmp/dl17_accept_model_$(date +%s)
T2=/tmp/dl17_accept_utmt_$(date +%s)
mkdir -p "$T1/src" "$T2/src"
git -C <repo-root> archive "$CAND" | tar -x -C "$T1/src"
git -C <repo-root> archive "$CAND" | tar -x -C "$T2/src"

# 1) T1 纯模型/文档/Node 复验（无 game.ios、无 UTMT 也可）
cd "$T1/src"
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest discover -s tests
# 干净归档缺 vendor 字体/Pillow，预期 1257 tests OK (skipped=9)（比仓库检出多 3 个资产跳过）
/opt/homebrew/bin/python3 tools/gen_docs.py --check
node tests/workbench_authoring_model_test.js && node tests/workbench_model_test.js && node tests/workbench_visual_model_test.js
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_final_candidate -v

# 2) T1 正常/异常 CLI 路线重放（退出码与输出信封预期）
/opt/homebrew/bin/python3 run.py --action authoring \
  --value samples/authoring/requests/project_merge.json --json > "$T1/normal.json"; echo "normal rc=$? (期望 0，ok:true)"
set +e
/opt/homebrew/bin/python3 run.py --action authoring \
  --value samples/authoring/requests_invalid/invalid_op.json --json > "$T1/abnormal.json" 2> "$T1/abnormal.err"
echo "abnormal rc=$? (期望 1；stdout 为 deterline.author-error/v1 JSON，stderr 0 字节)"
/opt/homebrew/bin/python3 run.py --action authoring \
  --value samples/authoring/requests_invalid/invalid_nan.json --json > /dev/null 2>&1
echo "invalid_nan rc=$? (期望 1)"
set -e

# 3) T2 真实 UTMT 沙箱作者全链（要求 T2 有基线 game.ios 副本；只写 T2；不碰真实 Steam/存档）
#    先把用户自备的干净 game.ios 复制到 T2/src/game.ios 并核对 md5 = fc049850856dea4ef1427bbf5653fc47
cp <clean-game.ios> "$T2/src/game.ios"
md5 -q "$T2/src/game.ios"
export PATH="/opt/homebrew/bin:$PATH"
export UTMT_CLI="$HOME/UndertaleModTool/UndertaleModCli/bin/Release/net10.0/UndertaleModCli.dll"
export DL_PYTHON=/opt/homebrew/bin/python3
cd "$T2/src"
# 3a) 原始 v1 ASCII 正例全链（plan/build/预览/apply commit）→ verify → undo
bash samples/c1-cjk/prepare.sh --defn samples/c1-cjk/defn_ascii.yaml --out "$T2/run_raw"
bash samples/c1-cjk/verify.sh "$T2/run_raw"
bash samples/c1-cjk/undo.sh "$T2/run_raw"
md5 -q "$T2/run_raw/game.ios"        # 期望回到 fc049850...
# 3b) 编辑原创定义副本后全链（编辑→预览→构建→核对→撤销）
/opt/homebrew/bin/python3 - <<'PY'
from pathlib import Path
src = Path('samples/c1-cjk/defn_ascii.yaml')
text = src.read_text(encoding='utf-8')
text = text.replace('* Go east?& &      Yes      No    \\C ', '* Go east now?& &      Yes      No    \\C ')
text = text.replace('* You head east./%%', '* You head east right away./%%')
Path('/tmp/dl17_edited_defn_ascii.yaml').write_text(text, encoding='utf-8')
PY
bash samples/c1-cjk/prepare.sh --defn /tmp/dl17_edited_defn_ascii.yaml --out "$T2/run_edited"
bash samples/c1-cjk/verify.sh "$T2/run_edited"
bash samples/c1-cjk/undo.sh "$T2/run_edited"
md5 -q "$T2/run_edited/game.ios"     # 期望回到 fc049850...
# 3c) 早期 v2 最小样例（CLI plan/build/apply/undo；注意 plan 需 --file data_win）
mkdir -p "$T2/run_v2" && cp game.ios "$T2/run_v2/game.ios"
/opt/homebrew/bin/python3 run.py --action storyline-plan --file data_win \
  --value samples/zhi_x/defn_v2_min.yaml --dir "$T2/run_v2/game.ios" --json > "$T2/run_v2/plan.json"
/opt/homebrew/bin/python3 run.py --action storyline-build \
  --value samples/zhi_x/defn_v2_min.yaml --workspace f04_v2 --dir "$T2/run_v2/game.ios" --json > "$T2/run_v2/build.json"
/opt/homebrew/bin/python3 run.py --action storyline-apply \
  --value samples/zhi_x/defn_v2_min.yaml --workspace f04_v2 --dir "$T2/run_v2/game.ios" --commit --no-steam-sync --json > "$T2/run_v2/apply.json"
/opt/homebrew/bin/python3 run.py --action storyline-undo \
  --value samples/zhi_x/defn_v2_min.yaml --dir "$T2/run_v2/game.ios" --json > "$T2/run_v2/undo.json"
md5 -q "$T2/run_v2/game.ios"         # 期望回到 fc049850...
```

预期出口（2026-12-19 干净归档实测口径）：T1 `1257 tests OK (skipped=9)`；`gen_docs` 逐字节一致；Node 14/16/20；候选校验 4 OK；正常 CLI rc=0 `ok:true`/schema `deterline.author-project-merge/v1`，异常 CLI rc=1 中文错误信封/stderr 空；T2 3a/3b `prepare/verify/undo` 均 rc=0、verify `findings: 0`（O7 剩余 2 条为已知声明内副作用）、`game.ios` 回到 md5 基线；3c 四步 rc=0、apply `after_sha256==product_sha256`、undo `undo_after_sha256` 回基线。

> 说明：干净归档 `skipped=9` 中多出的 3 项来自 `assets/fonts/vendor/`（OFL 不入库）的诚实 skip；仓库检出含本地 vendor 资产时 `skipped=6`。**2026-12-20 实测（`0fb8c4f` 干净归档）**：无 vendor → **1257 tests OK (skipped=9)**（49.911s）；复制 `assets/fonts/vendor/`（`zh_hans` md5 `0349f9f173558216daa5a9579537da8a`）→ **1257 tests OK (skipped=6)**（49.848s）。若缺少 `UTMT_CLI`/dotnet/`game.ios`，T2 的 UTMT 步骤会明确失败/跳过，T1 纯模型验收仍应全绿；不要伪造 UTMT 产物或把跳过说成通过。

## 4. 升级/迁移、回退与历史问题重放

- **v1 正例**：T2 3a（`samples/c1-cjk/defn_ascii.yaml`）实测计划/构建/应用/撤销；旧 v1 样例与收据保持可读/可撤销。
- **早期 v2**：T2 3c（`samples/zhi_x/defn_v2_min.yaml`）实测 plan/build/apply/undo；无自动 v1→v2 重写器，按 v2 模板新建后用 `storyline-plan`/`visual` 对照资源差异。
- **回退**：工具级 `git checkout <上一候选提交> -- <文件>` / `git revert <本候选提交>`（不要移动已发布 tag）；数据级先在副本 `storyline-undo`/`undo` + `recovery-scan` 检查 `findings:0`，真实数据操作仅在授权窗口逐次确认；安装 `python3 install.py --uninstall` 仅移除 Skill 链接/环境变量。
- **历史问题重放（F04.20）**：
  1. D04 `check_import_baseline` 绕过（B 席 P1-1）：`PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_project.TestDiffBaselineCompare.test_check_import_baseline_success_and_failures -v`——断言仅 incoming 被拒、非法 `base_kind`/缺 `package_sha256` 均 fail-closed。
  2. D03 `/api/visual` 误带 model / receipt 路径脱敏类回归：`PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_visual_http tests.test_visual -v`——断言 diff/receipt 携带 model 400、越界请求 fail-closed；与 21 实录初始失败记录对照。
- **中断/失败现场**：应用/构建失败保留 `.deterline` 工作区与回执；`prepare.sh` 失败写 `FAILED` 到运行目录；`recovery-scan` 分类后按提示处理，不自动删除；候选安装/构建中断时以 `install.py --check`、`recovery-scan`、`storyline-plan` 重新定位。

## 5. 分享/私有范围与提交前检查表（F04.28）

- 可分享（随仓库）：`samples/**` 原创定义/请求 JSON/PNG/README/checklist、`samples/projects/**`、`samples/final/**`、代码/测试/文档；许可证 `LICENSE`（AGPL-3.0）。候选源码归档经 `.gitattributes` 的 `AUDIT_2026-11-07/** export-ignore` 排除仓库内历史审计目录（该目录含本机路径引用，不入候选分发）；仅 `AUDIT_2026-11-07/C3b-游戏内验证报告.md` 以 `-export-ignore` 例外保留（无本机用户名/Steam 路径），供既有 `tests/test_o2_step0.py` 读取。
- 私有/不入库（`.gitignore`）：`game.ios`、`file0`、`undertale.ini`、`*.bak*`、`*.snap*`、`.deterline/`、`build/`、`cjk_work/`、`rooms_scan.json`、`assets/fonts/vendor/`、`.mimosa/`、`.v2c/`、`__pycache__/`、`AUDIT_2026-11-07/`（仓库内历史审计材料；除 `C3b-游戏内验证报告.md` 例外经 `export-ignore` 不入候选归档）。
- 提交前/分享前检查：

```bash
cd <repo-root>
git status --short                 # 无意外未跟踪/修改（除按纪律保留的本机临时文件）
git ls-files | wc -l               # 可分享跟踪文件数留痕（候选清单/manifest 记录同口径）
git check-ignore -v game.ios file0 undertale.ini 2>/dev/null || true
PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_final_candidate tests.test_authoring_samples -v
# 样例/文档无本机用户名/绝对路径、无真实 Steam/game 数据（tests 自动断言；另 grep 抽查）
```

`tests/test_final_candidate.py` 按 `samples/final/manifest.json` 核对关键文件 sha256/bytes 与计数；任何修改关键文档/清单后需重新生成 manifest 哈希并复跑该测试。`CANDIDATE.md` §10 为前台/实机一页卡与下一次试玩最小清单；真实 Chrome 自动化浏览器 E2E 已于 2026-12-19 通过（visual 281 / authoring 342 检查，见外层 24）；2026-12-20 无人工本地补充复验与双席交叉审核 findings 修复已完成（见外层 25）；人工/辅助技术浏览器、真实游戏内与跨平台仍为待验卡（见 `CANDIDATE.md` §9 与 22/24/25 实录）。

## 6. 2026-12-20 无人工本地补充与复核修复（可复跑摘要）

全部在 `/tmp` 副本/假 HOME 运行，不写真实 Steam/存档/仓库 `game.ios`；完整记录与证据见外层 `AUDIT_2026-11-07/25-无人工本地复验补充-2026-12-20.md` 与 `evidence/local-supplements-2026-12-20/`。

| 项 | 复跑入口 | 实测结果 |
|---|---|---|
| 干净归档（`0fb8c4f`）无 vendor / +vendor | 同 §3 T1；`+vendor` 复制 `assets/fonts/vendor/fusion-pixel-12px` 到归档 | 无 vendor **1257 OK (skipped=9)**（49.911s）；+vendor **1257 OK (skipped=6)**（49.848s）；`c1-cjk` CJK `prepare/verify/undo` rc=0（38.5s/4.4s/0.80s），回基线 md5 |
| 真实 UTMT 沙箱 F03/多房 CJK（`0fb8c4f` 归档 + venv） | `storyline-{plan,build,apply,undo} --value samples/projects/paper_star/defn.yaml --workspace ps_e03 --dir <tmp>/game.ios`（cjk=true 需 Pillow+numpy venv + vendor） | `paper_star` 产物 md5 `07c9faa2…`（README 一致）、`zhi_x main` semantic `23ec31ba…`（README 一致）；apply/undo 回基线；197 次 dotnet 调用明细全归档（均值 1.44s/最大 2.40s） |
| 真实 Chrome a11y/渲染 + AX/200% 缩放 | `run.py --action workbench --value samples/projects/paper_star --port 8766` + Chrome 159 headless/Playwright（会话内 harness，已归档 `evidence/local-supplements-2026-12-20/harnesses/`） | 初始扫描 41/41（对比度 0 失败、31 房渲染 3.6ms）；复核修复后 AX/200% 缩放/窄屏 18/18（全量 155 可聚焦节点 0 无名、6 pre 名称一致、200% 缩放无溢出）；修复 pre 命名、file input 焦点环（`label.file-button` + `:focus-within`）与错误项 role |
| D04 实目录副本 / F04 安装迁移 | 会话内 `/tmp` drill（见外层 25；D04/install/migration 运行于 023c6c7 运行时，后续未改对应模块） | D04 48/48（+CLI 哈希复核）；install 28/28（假 HOME）；migration 22/22（/tmp 副本） |
