# 工程三 · 旧站的三封信（old_station）

原创补丁工程（F03.16–F03.20 的本地可复现部分）：三个独立小补丁表达同一
主题，演示兼容组合、冲突拒绝与可重建包。

| 补丁 | 定义 | 房间/坐标 | 计划 semantic |
|---|---|---|---|
| A 第一封 | `letter_a.yaml`（`det_old_a`） | room_ruins1 (220,280) | `b6682d28…` |
| B 第二封 | `letter_b.yaml`（`det_old_b`） | room_ruins2 (160,150) | `2188ddf5…` |
| C 第三封 | `letter_c.yaml`（`det_old_c`） | room_ruins4 (160,150) | `13622e05…` |
| C 冲突版 | `letter_c_conflict.yaml` | room_ruins1 (220,280) | `fdd94685…` |

已验证：

- **兼容组合 A+B**：`storyline-compose` mergeable=true（7 条 shared-script 归属：
  obj_npc_marker 共享事件脚本、textdata、字体等——同一合成构建合并）；
  一次构建产物 md5 `e8e640f0…`（工作区 os_ab）。
- **可重建包**：`storyline-pack --value letter_a --value2 letter_b` →
  merged `det_old_a+det_old_b`、defn_sha `e27667fd…`、semantic `27c82e84…`、
  ops `npc:det_old_a__letter_a` / `npc:det_old_b__letter_b`（零游戏数据）。
- **冲突对照**：`storyline-compose --value letter_a --value2 letter_c_conflict`
  → exit 1：`两补丁在相同房间相同坐标放置实例 [('room_ruins1', 220, 280)]`。

复跑：

```bash
storyline-compose --value letter_a.yaml --value2 letter_b.yaml --dir /path/game.ios --json
storyline-build   --value letter_a.yaml --value2 letter_b.yaml --workspace os_ab --dir /path/game.ios
storyline-pack    --value letter_a.yaml --value2 letter_b.yaml --dir /path/game.ios > pack.json
storyline-compose --value letter_a.yaml --value2 letter_c_conflict.yaml --dir /path/game.ios --json  # exit 1
storyline-undo    --value letter_a.yaml --dir /path/game.ios   # 组合应用后整组撤销（示例）
```

已知限制：工具为**两两合成**（三补丁需两两/人工合并，登记 C03 扩展）；C 的独立
构建未做（与 A/B 同构，计划已过）；前台走位与三补丁升级路径未验。
