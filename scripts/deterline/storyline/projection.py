"""存档投影（16 号计划包 17）——v2 状态机到 file0 的映射与占用守卫。

映射依据（反编译取证，本基线 fc049850，证据 /tmp/dl16w1/dump17/，实录存档）：
- ``gml_Script_scr_saveprocess``：file0 写出序 = 名字行 + lv(0)..kills(10)
  + item/phone 交替 16 项(11-26) + weapon(27) + armor(28) +
  **flag[0..511]（位 29-540）** + plot(541) + menuchoice[0..2]（542-544）+
  currentsong(545) + currentroom(546) + time(547)——数值共 548 个。
- ``gml_Script_scr_load`` 对称读回；读后强制清零 flag[94] / flag[360..364]
  （读档覆盖行为——天然 session 槽；94 被 SCR_TEXT 大量读取，360-364 由
  obj_ambientrain 使用）。
- **flag[512..] 不入存档**（save 循环上界 i<512）——但 2026-11-28 实机
  窗口实测：``global.flag`` 数组长度 **513（0..512）**，读取 513+ 直接
  FATAL ERROR（Variable Index [0,520] out of range [1,513]）；写入虽可
  扩容，但任何后续读取/守卫会崩溃。故运行时载体必须落在 0..512。
  ``29+flag_id`` 对 flag≥512 会越位踩 plot/menuchoice/currentroom 等槽，
  投影层硬拒绝（写前拒绝，不伪造字段）。
- 持久区 [500,511] 全部 12 槽被游戏代码静态引用（占用普查：全部 6272 个
  代码条目反编译后字面量扫描 ``global.flag[N]``；计算索引访问不可静态
  归因——登记限制）。menuchoice[0..2]（542-544）同样被占用（SCR_GAMESTART
  清零 + obj_overworldcontroller_Draw_0 每帧读取 + torieltrigger4 写
  menuchoice[2]）。
- 2026-11-28 全量 0..512 普查（/tmp/dl_fg/flag_census.txt）：除 500-512
  外存在大量**零字面量引用**槽（498、438-449、297-299 等）——"本基线无
  净空持久槽"仅对 500-511 推荐区成立，全区间并非无空位；但零静态引用
  不等于零动态访问，且 0..511 会入存档（非 session 语义）。
- session 载体 = **scr_load 强制清零且非文本语义**的 361/362（360 是
  ambientrain 活跃标志、94 被 SCR_TEXT 读取——均排除；361/362 在
  ambientrain.Create 内会被重新赋值，登记为跨区限制）。
"""

from pathlib import Path

from .. import errors, file0


def _pkg():
    """运行时取本包模块（跨模块引用一律运行时属性查找——包纪律，同 commands）。"""
    import sys as _sys
    return _sys.modules[__package__]

FLAG_SAVE_BASE = 29            # scr_saveprocess：flag[0] 位于 file0 第 29 位
PERSISTED_FLAG_MAX = 511       # save 循环上界 i<512——512+ 不入存档
RUNTIME_FLAG_MAX = 512         # 实机实测数组长度 513（0..512）；513+ 读取崩溃
FILE0_NUMBER_COUNT = 548       # 数值行总数（0..547；名字行不计入）

# session 级载体白名单（scr_load 强制清零；实机窗口 2026-11-28 复核
# 数组边界后由 513-999 空带修正——原假设 513+ 可写不可读，读取即崩）
SESSION_CARRIER_FLAGS: dict[int, list[str]] = {
    361: ["scr_load(清零)", "obj_ambientrain(Create 重新赋值)"],
    362: ["scr_load(清零)", "obj_ambientrain(Create 重新赋值)"],
}
# 近邻排除（可用性诊断，不是白名单内条目）
SESSION_CARRIER_EXCLUDED: dict[int, str] = {
    94: "SCR_TEXT 大量条件读取（不是空槽）",
    360: "ambientrain 活跃标志（写非 0 会抑制雨声初始化）",
    363: "ambientrain 音效句柄（caster 句柄语义）",
    364: "ambientrain 音效句柄（caster 句柄语义）",
}

# 持久区 [500,511] 逐槽占用（反编译字面量扫描，脚本族名精简；512 为运行时
# 占用——SCR_GAMESTART 清零 + 结局/credits 脚本引用）
PERSISTED_ZONE_OCCUPANCY: dict[int, list[str]] = {
    500: ["scr_battlegroup", "obj_asrielb", "obj_heartdefeated"],
    501: ["SCR_TEXT", "scr_battlegroup", "obj_asrielfinal",
          "obj_asrielpanels", "obj_asbulletparent"],
    502: ["obj_asriel_body", "obj_roundedge", "obj_heartdefeated"],
    503: ["scr_itemuseb"],
    504: ["obj_asrielb"],
    505: ["SCR_TEXT", "obj_ripoff_undyne", "obj_asrielfinal"],
    506: ["SCR_TEXT", "obj_ripoff_alphys", "obj_asrielfinal"],
    507: ["SCR_TEXT", "obj_ripoff_papyrus", "obj_asrielfinal"],
    508: ["SCR_TEXT", "obj_ripoff_toriel", "obj_asrielfinal"],
    509: ["scr_binfowrite", "obj_lastbeam", "obj_friendc"],
    510: ["obj_friendc", "obj_asriel_overworldanim"],
    511: ["obj_torinteractable7"],
    512: ["SCR_GAMESTART(清零)", "obj_outsideworld", "obj_the_end_really",
          "obj_creditsloader"],
}


def flag_slot(flag_id: int) -> int:
    """运行时旗标号 → file0 槽位（29+flag）。仅持久区 [500,511] 合法：
    512+ 不入存档且映射越位（踩 plot/menuchoice/currentroom），写前拒绝。"""
    if not isinstance(flag_id, int) or isinstance(flag_id, bool):
        raise errors.ValidationError(f"flag_id 必须是整数（收到 {flag_id!r}）")
    if not (500 <= flag_id <= PERSISTED_FLAG_MAX):
        raise errors.ValidationError(
            f"flag_id={flag_id} 不可投影——scr_saveprocess 只持久化 "
            f"flag[0..{PERSISTED_FLAG_MAX}]（{FLAG_SAVE_BASE}+flag 位映射仅对 "
            f"500-{PERSISTED_FLAG_MAX} 成立）；512+ 为运行时旗标不入存档，"
            "且 29+flag 位映射会越位踩 plot/menuchoice/currentroom（包 17）")
    return FLAG_SAVE_BASE + flag_id


def check_flag_occupancy(flag_id: int) -> list[str]:
    """占用诊断（普查口径：反编译字面量扫描；非投影闸门——投影层用
    flag_slot 范围守卫）。返回引用脚本族清单；空 = 无静态引用。"""
    return list(PERSISTED_ZONE_OCCUPANCY.get(flag_id, []))


def check_session_carrier(flag_id: int) -> list[str]:
    """session 载体诊断：返回该槽的已知占用/清零行为清单。
    flag 必须在 0..RUNTIME_FLAG_MAX（实机数组边界 513）；越界抛错。
    白名单（SESSION_CARRIER_FLAGS）之外不判死——调用方（--flag-write）
    fail-closed 只接受白名单槽。"""
    if not isinstance(flag_id, int) or isinstance(flag_id, bool):
        raise errors.ValidationError(f"flag_id 必须是整数（收到 {flag_id!r}）")
    if not (0 <= flag_id <= RUNTIME_FLAG_MAX):
        raise errors.ValidationError(
            f"flag_id={flag_id} 越界——实机 global.flag 数组长度 513"
            f"（0..{RUNTIME_FLAG_MAX}）；读取 513+ 直接 FATAL ERROR"
            "（2026-11-28 窗口实测 [0,520] out of range [1,513]）")
    if flag_id in SESSION_CARRIER_FLAGS:
        return list(SESSION_CARRIER_FLAGS[flag_id])
    if flag_id in SESSION_CARRIER_EXCLUDED:
        return [SESSION_CARRIER_EXCLUDED[flag_id]]
    if flag_id <= PERSISTED_FLAG_MAX:
        return ["持久区 0..511：值会随存档往返（非 session 语义）"]
    return ["运行时末槽 512：SCR_GAMESTART 清零 + 结局/credits 引用"]


def project_state(defn: dict, state_id: str) -> dict[int, int]:
    """状态 → 存档投影（{"flag_id": code}）。仅 persistence=flag 的 v2
    定义有投影；session 机器无存档投影（显式拒绝，不静默空投影）。"""
    st = defn.get("states") or {}
    if st.get("persistence") != "flag":
        raise _pkg().StorylineError(
            f"状态 '{state_id}' 无存档投影——persistence=session 的机器"
            "不写入存档（会话态，包 16 三层语义）")
    spec = st["map"].get(state_id)
    if spec is None:
        raise _pkg().StorylineError(
            f"状态 '{state_id}' 未在 states 块声明（已有: {sorted(st['map'])}）")
    if "code" not in spec:
        raise _pkg().StorylineError(f"状态 '{state_id}' 未声明 code（投影必需）")
    return {defn["flag_id"]: spec["code"]}


def read_state(defn: dict, flag_value: int) -> str | None:
    """旗标值 → 状态 id（回读）。未知值返回 None（fail-safe 判定由调用方
    定——模型层 QuestMachine.load 回 initial + 诊断）。"""
    codes = {s["code"]: sid for sid, s in (defn.get("states") or {})
             .get("map", {}).items() if "code" in s}
    return codes.get(flag_value)


SAVE_SLOT_CANDIDATES = ("file0", "file9")


def live_save_path(save_dir: Path) -> Path:
    """定位当前生效的存档槽文件（2026-11-28 实机窗口发现）。

    ``scr_save``：先按 ``global.filechoice`` 写 ``file<choice>``，再强制
    以 filechoice=9 写一份 ``file9``（scr_load 也按 filechoice 读）。
    本机实机存档点只更新了 **file9**（mtime 新），file0 是旧档——投影
    写 file0 会改到过期文件。此处取候选槽中 **mtime 最新**者（并列
    file0 优先）；合成夹具只有 file0 时行为不变。fail-closed：无候选
    文件即拒绝。"""
    base = Path(save_dir)
    found: list[tuple[float, int, Path]] = []
    for order, name in enumerate(SAVE_SLOT_CANDIDATES):
        p = base / name
        if p.is_file():
            found.append((p.stat().st_mtime, -order, p))
    if not found:
        raise errors.NotFoundError(
            f"存档目录无 file0/file9 槽位文件: {base}")
    found.sort()
    return found[-1][2]


def read_flag(save_dir: Path, flag_id: int) -> int:
    """读当前存档槽中 flag_id 的当前值（槽位越界 = 存档不完整，拒绝）。"""
    slot = flag_slot(flag_id)
    path = live_save_path(save_dir)
    name, nums = file0._parse_file0(path)
    if slot >= len(nums):
        raise errors.ValidationError(
            f"{path.name} 长度 {len(nums)} 不含槽位 {slot}（flag {flag_id}）——"
            "存档不完整，拒绝（不补零伪造字段）")
    return nums[slot]


def apply_flag_writes(save_dir: Path, writes: dict[int, int]) -> dict:
    """把 {"flag_id": code} 投影写入当前存档槽（槽位级差异回执）。

    fail-closed：非持久区旗标拒绝；槽位超出存档长度拒绝（不补零）；
    值须为 0-999 整数（旗标值域）。返回 {"flag_id": (before, after)}。"""
    path = live_save_path(save_dir)
    name, nums = file0._parse_file0(path)
    result: dict[int, tuple[int, int]] = {}
    for flag_id, value in sorted(writes.items()):
        slot = flag_slot(flag_id)
        if not isinstance(value, int) or isinstance(value, bool) \
                or not (0 <= value <= 999):
            raise errors.ValidationError(
                f"flag {flag_id} 投影值 {value!r} 越界——须为 0-999 整数"
                "（旗标值域合同）")
        if slot >= len(nums):
            raise errors.ValidationError(
                f"{path.name} 长度 {len(nums)} 不含槽位 {slot}（flag {flag_id}）——"
                "存档不完整，拒绝（不补零伪造字段）")
        result[flag_id] = (nums[slot], value)
        nums[slot] = value
    file0._write_file0(path, name, nums)
    return result
