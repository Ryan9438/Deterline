# 工程一 · 纸星回信扩展（paper_star）

原创三房支线（F03.06–F03.10 的本地可复现部分）：在 16 号三房样例上增加
「回执信使」收尾节点（delivered → thanked），四 NPC / 四门 / 六状态。

| 项 | 值 |
|---|---|
| 定义 | `defn.yaml`（`det_paper_star`，CJK，flag 361 session 载体） |
| 规模 | 3 房间（room_ruins1/2/4）/ 4 门 / 4 NPC / 6 状态 |
| 只读计划 | 8 op，semantic `02b4138d…`（2026-11-28 基线 fc049850 副本） |
| 构建产物 | md5 `07c9faa2…`（UTMT 副本；工作区 ps1） |
| 验证层 | 计划/构建/契约=本地可复现；**前台走位、渲染与存档=未验** |

复跑：

```bash
storyline-plan  --value defn.yaml --dir /path/game.ios --json
storyline-geometry --value defn.yaml --dir /path/game.ios   # 固体参考（tile 墙未建模）
storyline-build --value defn.yaml --workspace ps1 --dir /path/game.ios
storyline-apply --value defn.yaml --workspace ps1 --dir /path/game.ios --commit
storyline-undo  --value defn.yaml --dir /path/game.ios
```

已知限制：courier 位于 room_ruins4 (160,220)（计划只查房界；可走性未实机）；
`--flag-write/--view-track` 未在本工程启用；扩展的五房版本登记为待做。
