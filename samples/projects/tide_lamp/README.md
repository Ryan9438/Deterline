# 工程二 · 潮汐灯签（tide_lamp）

原创双语参考工程（F03.11–F03.15 的本地可复现部分）：两房（room_ruins2/4）、
两 NPC、三状态；中文腿 CJK 构建、英文腿 ASCII 构建，同一房间/状态图。

| 腿 | 定义 | 计划 semantic | 构建产物 md5 | 验证层 |
|---|---|---|---|---|
| 中文 | `defn_zh.yaml`（`det_tide_lamp_zh`，cjk=true） | `afa6bff5…`（4 op） | `bd31f804…`（工作区 tl_zh） | 计划/构建本地 |
| 英文 | `defn_en.yaml`（`det_tide_lamp_en`，cjk=false） | `5bb651fe…`（4 op） | `10b65a12…`（工作区 tl_en2） | 计划/构建本地 |

文本对照（原创）：

| 节点 | 中文 | English |
|---|---|---|
| letter 提示 | 潮水把一枚旧灯签推到了脚边。要把它拾起来吗？ | The tide left an old lamp tag at your feet. Pick it up? |
| letter 是 | 灯签上刻着一行小字：「潮退之前，把光还给塔」。 | A line is carved into the tag: Return the light before the tide. |
| keeper 提示 | 守塔人看着你手里的灯签，指了指塔顶的空钩。 | The keeper eyes the tag in your hand, then points at the empty hook. |
| keeper 是 | 你踮起脚，把灯签挂回塔顶。远处的潮声忽然轻了一拍。 | You hang the tag at the top of the tower. Far away, the tide goes quiet. |

复跑：

```bash
storyline-plan  --value defn_zh.yaml --dir /path/game.ios --json
storyline-build --value defn_zh.yaml --workspace tl_zh --dir /path/game.ios
storyline-build --value defn_en.yaml --workspace tl_en --dir /path/game.ios
```

已知限制：英文腿 yes_text 曾因 ASCII 双引号触发 GML 编译错误（已改为无引号）；
双语切换/章节合并没有独立运行时选择器——两腿是两份定义（D04 翻译工作流待做）；
前台显示、CJK 字形实际渲染未验（16 号 B03 证据仅到图集/字节层）。
