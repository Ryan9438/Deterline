"""存档管理命令域（O2 步 4：从 modify_save.py 1:1 平移）。

undo / list-backups / reset-flags / reset-all / create-system-info /
experiment-*。跨模块一律模块属性形式：errors./paths./inifile./file0.
（运行时查找，保 mock 与旗标写入可见——研讨会2/01 风险 #1 铁律）。
"""

import hashlib
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path

from .. import errors, file0, inifile, paths, sandbox, state, transactions, utmt

# ============================================================
# Undo: restore from .bak
# ============================================================

GAME_BACKUP_KEYS = {"data_win", "game", "game.ios"}
SYSINFO_KEYS = {"962": "system_information_962", "963": "system_information_963"}


def _backup_target(save_dir: Path | None, key: str, dir_override: str | None) -> Path:
    if key in GAME_BACKUP_KEYS:
        return paths.find_game_data_file(dir_override)
    filenames = {"ini": "undertale.ini", "file0": "file0", **SYSINFO_KEYS}
    if key not in filenames:
        raise errors.ValidationError(f"未知文件: '{key}'")
    directory = save_dir if save_dir is not None else paths.find_save_dir(dir_override)
    if key == "file0":
        # 17 号 B04：--file file0 家族统一解析 live 槽（file9 可能才是生效槽）。
        # 槽位文件缺失但有旧备份时退回 file0 名（保留"列出可用备份"行为）。
        return file0.find_live_save_path(directory) or (directory / "file0")
    return directory / filenames[key]


def cmd_undo(save_dir: Path | None, target: str, backup_ts: str | None = None,
             dir_override: str | None = None) -> None:
    key = target.lower()
    orig = _backup_target(save_dir, key, dir_override)
    if backup_ts and backup_ts != "bak":
        backup_ts = backup_ts.removeprefix("bak.")
        if not backup_ts or Path(backup_ts).name != backup_ts or "\\" in backup_ts:
            raise errors.ValidationError("无效的备份标签")
        bak = orig.with_suffix(orig.suffix + f".bak.{backup_ts}")
    else:
        bak = orig.with_suffix(orig.suffix + ".bak")

    if not bak.exists():
        print(f"没有找到备份文件: {bak}", file=sys.stderr)
        print("可用备份:")
        for b in paths.list_backups(orig):
            print(f"  {b['label']}  ({b['time']}, {b['size']} bytes)")
        return

    transactions.write_one(orig, bak)
    if key in GAME_BACKUP_KEYS:
        label = f"{key} ({bak.name})"
    elif key == "file0":
        label = orig.name
    else:
        label = key
    print(f"✓ {label} 已从备份恢复: {bak} → {orig}")


def cmd_list_backups(save_dir: Path | None, target: str,
                     dir_override: str | None = None) -> None:
    orig = _backup_target(save_dir, target.lower(), dir_override)
    backups = paths.list_backups(orig)
    if not backups:
        print(f"没有找到 '{target}' 的备份文件")
        return
    print(f"{'标签':<40} {'时间':<20} {'大小'}")
    print("-" * 80)
    for b in backups:
        tag = b["label"].removeprefix(orig.name + ".")
        print(f"{tag:<40} {b['time']:<20} {b['size']} bytes")


# ============================================================
# Convenience: reset genocide flags
# ============================================================

def cmd_reset_flags(save_dir: Path) -> None:
    path = save_dir / "undertale.ini"
    baselines = {path: transactions.fingerprint(path)}
    cp = inifile._read_ini(path)
    changes = []

    if cp.has_section("Flowey"):
        for key in cp.options("Flowey"):
            old = cp.get("Flowey", key)
            cp.set("Flowey", key, inifile.format_ini_value("0"))
            changes.append(f"[Flowey] {key}: {inifile.parse_ini_value(old)} → 0")

    if cp.has_option("General", "Kills"):
        old = cp.get("General", "Kills")
        cp.set("General", "Kills", inifile.format_ini_value("0"))
        changes.append(f"[General] Kills: {inifile.parse_ini_value(old)} → 0")

    new_fun = random.randint(1, 99)
    if cp.has_option("General", "fun"):
        old = cp.get("General", "fun")
        cp.set("General", "fun", inifile.format_ini_value(str(new_fun)))
        changes.append(f"[General] fun: {inifile.parse_ini_value(old)} → {new_fun}")

    edits = {path: inifile._serialize_ini(cp)} if changes else {}
    try:
        f0 = file0.live_save_path(save_dir)
    except errors.NotFoundError:
        f0 = None
    old_kills = 0
    if f0 is not None:
        baselines[f0] = transactions.fingerprint(f0)
        name, nums = file0._parse_file0(f0)
        if len(nums) > 10 and nums[10] != 0:
            old_kills = nums[10]
            nums[10] = 0
            edits[f0] = file0._serialize_file0(name, nums)
    transactions.write_many(edits, baselines=baselines)
    if changes:
        print("INI 已重置以下屠杀线标志:")
        for change in changes:
            print(f"  • {change}")
    else:
        print("INI: 未发现需要重置的标志。")
    if old_kills:
        print(f"  • {f0.name} Kills: {old_kills} → 0 (已同步)")


# ============================================================
# Full data reset (clean slate for experiments)
# ============================================================

def cmd_reset_all(save_dir: Path) -> None:
    """Reset save data to fresh state: clear bosses, kills, plot, items, equipment.
    Preserves: flag[36] (pacifist memory), flag[510/511] (custom event flags)."""
    path = file0.live_save_path(save_dir)   # 17 号 B04：live 槽（file9 可能生效）
    baselines = {path: transactions.fingerprint(path)}
    name, nums = file0._parse_file0(path)
    changes = []

    # Reset LOVE, HP, kills, gold, EXP
    if len(nums) > 0:
        old = nums[0]
        nums[0] = 1
        changes.append(f"LOVE: {old} → 1")
    if len(nums) > 1:
        old = nums[1]
        nums[1] = 20
        changes.append(f"MAXHP: {old} → 20")
    if len(nums) > 2:
        old = nums[2]
        nums[2] = 20
        changes.append(f"MAXEN: {old} → 20")
    if len(nums) > 8:
        old = nums[8]
        nums[8] = 0
        changes.append(f"EXP: {old} → 0")
    if len(nums) > 9:
        old = nums[9]
        nums[9] = 0
        changes.append(f"GOLD: {old} → 0")
    if len(nums) > 10:
        old = nums[10]
        nums[10] = 0
        changes.append(f"KILLS: {old} → 0")

    # Reset items (indices 11-18)
    for i in range(11, 19):
        if i < len(nums) and nums[i] != 0:
            old = nums[i]
            nums[i] = 0
            changes.append(f"INV{i-10}: {old} → 0")

    # Reset equipment (27-28)
    for i in [27, 28]:
        if i < len(nums) and nums[i] != 0:
            old = nums[i]
            nums[i] = 0
            changes.append(f"EQ{i}: {old} → 0")

    # Reset all boss states
    boss_indices = [43, 74, 81, 82, 83, 86, 96, 110, 280, 281, 379, 426, 431, 454]
    for idx in boss_indices:
        if idx < len(nums) and nums[idx] != 0:
            old = nums[idx]
            nums[idx] = 0
            changes.append(f"BOSS[{idx}]: {old} → 0")

    # Reset area kills
    for idx in [230, 231, 232, 233, 234]:
        if idx < len(nums) and nums[idx] != 0:
            old = nums[idx]
            nums[idx] = 0
            changes.append(f"AREA_KILLS[{idx}]: {old} → 0")

    # Reset plot
    if 541 < len(nums) and nums[541] != 0:
        old = nums[541]
        nums[541] = 0
        changes.append(f"PLOT: {old} → 0")

    # Preserve flag[36] (pacifist memory), flag[510] (custom), flag[511] (custom)
    preserve = {36: 1, 510: 0, 511: 0}
    for flag_idx, set_val in preserve.items():
        file0_idx = 29 + flag_idx
        if file0_idx < len(nums):
            old = nums[file0_idx]
            nums[file0_idx] = set_val
            if old != set_val:
                changes.append(f"flag[{flag_idx}]: {old} → {set_val}")

    edits = {path: file0._serialize_file0(name, nums)}
    ini_path = save_dir / "undertale.ini"
    changes_ini = 0
    if ini_path.exists():
        baselines[ini_path] = transactions.fingerprint(ini_path)
        cp = inifile._read_ini(ini_path)
        if cp.has_section("Flowey"):
            for key in cp.options("Flowey"):
                cp.set("Flowey", key, inifile.format_ini_value("0"))
                changes_ini += 1
        for key, value in (("Kills", "0"), ("Love", "1")):
            if cp.has_option("General", key):
                cp.set("General", key, inifile.format_ini_value(value))
                changes_ini += 1
        if changes_ini:
            edits[ini_path] = inifile._serialize_ini(cp)
    transactions.write_many(edits, baselines=baselines)

    print(f"✓ 已重置 {len(changes)} 项 {path.name} 数据:")
    for c in changes:
        print(f"  • {c}")
    if changes_ini:
        print(f"✓ INI 已重置 {changes_ini} 项")
    print("  保留: flag[36]=1 (和平记忆), flag[510/511]=0 (自定义事件)")


# ============================================================
# System Information files (屠杀线结局标记)
# ============================================================

def cmd_create_system_info(save_dir: Path, value: str) -> None:
    """Create system_information_962 or system_information_963."""
    if value not in ("962", "963"):
        raise errors.ValidationError("系统信息文件编号必须是 962 或 963")

    fname = f"system_information_{value}"
    path = save_dir / fname
    if path.exists():
        print(f"'{fname}' 已存在。")
        return
    transactions.write_one(path, b"")
    print(f"✓ 已创建 {fname}  ({'世界已删除' if value == '962' else '已向 Chara 献出灵魂'})")


# ============================================================
# Experiment Management (snapshot/restore for isolation)
# ============================================================

def _experiment_game_file() -> Path:
    """experiment-* 的游戏文件定位：显式 DETERLINE_GAME_FILE 优先于 Steam。

    默认定位优先级 1 是 Steam 安装（game 实际加载路径），但实验命令若在
    副本上演练，必须能用 env 明确隔离——否则会命中真实 Steam 目录
    （审核席 D P1-2；与 v2.3.2 事故同型）。
    """
    override = os.environ.get("DETERLINE_GAME_FILE", "")
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"DETERLINE_GAME_FILE 不存在: {path}")
        return path
    return paths.find_game_data_file()


def cmd_experiment_snapshot(save_dir: Path, tag: str | None = None) -> None:
    """Create a named snapshot of game.ios and the live save slot for experiment isolation."""
    game_file = _experiment_game_file()
    ts = time.strftime("%Y%m%d_%H%M%S")
    label = tag or f"exp_{ts}"
    _validate_snapshot_tag(label)
    snap_game = game_file.with_name(f"game.ios.snap.{label}")
    f0 = file0.find_live_save_path(save_dir)   # 17 号 B04：live 槽（file0/file9）
    ini = save_dir / "undertale.ini"
    edits = {snap_game: game_file}
    for source in (f0, ini):
        if source is not None and source.is_file():
            edits[source.with_name(f"{source.name}.snap.{label}")] = source
    transactions.write_many(edits)
    print(f"✓ 实验快照已创建: {label}")
    print(f"  game.ios → game.ios.snap.{label}")
    if f0 is not None:
        print(f"  {f0.name}    → {f0.name}.snap.{label}")
    if ini.exists():
        print(f"  ini      → undertale.ini.snap.{label}")


def cmd_experiment_list(save_dir: Path | None = None) -> None:
    """List all experiment snapshots."""
    game_file = _experiment_game_file()
    parent = game_file.parent
    snaps = sorted(parent.glob("game.ios.snap.*"))
    if not snaps:
        print("(没有实验快照)")
        return
    print(f"找到 {len(snaps)} 个实验快照:")
    for p in reversed(snaps):
        label = str(p.name).removeprefix("game.ios.snap.")
        mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime))
        size = p.stat().st_size
        # Check if corresponding save-slot snapshot exists (file0/file9)
        slot_dir = save_dir or parent
        slots = [name for name in file0.SAVE_SLOT_CANDIDATES
                 if (slot_dir / f"{name}.snap.{label}").is_file()]
        f0_info = (" + " + "/".join(slots)) if slots else ""
        print(f"  [{label}] {mtime} ({size} bytes){f0_info}")


def _validate_snapshot_tag(tag: str) -> None:
    if not tag or any(char in tag for char in "/\\*?[]"):
        raise errors.ValidationError("快照标签不能包含路径分隔符或通配符")


def cmd_experiment_restore(save_dir: Path, tag: str) -> None:
    """Restore game.ios and the live save slot from a named experiment snapshot."""
    game_file = _experiment_game_file()
    parent = game_file.parent
    _validate_snapshot_tag(tag)
    snap_game = parent / f"game.ios.snap.{tag}"
    if not snap_game.exists():
        # Try fuzzy match
        snaps = sorted(parent.glob(f"game.ios.snap.*{tag}*"))
        if not snaps:
            print(f"错误: 未找到快照 '{tag}'", file=sys.stderr)
            print("用 experiment-list 查看可用快照", file=sys.stderr)
            return
        snap_game = snaps[-1]
        tag = str(snap_game.name).removeprefix("game.ios.snap.")
        print(f"模糊匹配: {tag}")
    edits = {game_file.resolve(): snap_game}
    env_game = os.environ.get("DETERLINE_GAME_FILE", "")
    if env_game and not state.NO_STEAM_SYNC:
        fallback = Path(env_game).expanduser()
        if fallback.is_file():
            edits[fallback.resolve()] = snap_game
    ini = save_dir / "undertale.ini"
    for directory in dict.fromkeys((save_dir, parent)):
        snapshot = directory / f"{ini.name}.snap.{tag}"
        if snapshot.is_file():
            edits[ini] = snapshot
            break
    # 17 号 B04：槽位快照写回 live 槽（快照名仍按 file0/file9 原槽名找）
    live = file0.find_live_save_path(save_dir)
    if live is None:
        # 无任何槽位时 fail-closed（写入前拒绝）：不得回退 file0 并凭空建槽
        raise errors.ValidationError(
            f"存档目录无 live 存档槽（file0/file9 均不存在）: {save_dir}——"
            "experiment-restore 拒绝写槽位")
    slot_order = [live.name] + [s for s in file0.SAVE_SLOT_CANDIDATES
                                if s != live.name]
    for slot in slot_order:
        for directory in dict.fromkeys((save_dir, parent)):
            snapshot = directory / f"{slot}.snap.{tag}"
            if snapshot.is_file():
                edits[live] = snapshot
                break
        if live in edits:
            break
    transactions.write_many(edits)
    for target, source in edits.items():
        print(f"✓ 已恢复 {target} ← {source.name}")
    print("完成。请重启游戏。")


# ============================================================
# md5 / sandbox-restore（表驱动 dispatch 收编，2026-11-13：原内联
# handler 搬入 cmd_* 域，消 ALLOWLIST 两条内联豁免）
# ============================================================

def cmd_md5(game_file: Path) -> None:
    """打印游戏数据文件 md5 与路径（--dir 文件/目录双形态由
    paths.resolve_game_data_file 统一裁决）。"""
    print(f"{utmt._md5_file(game_file)}  {game_file}")


def cmd_sandbox_restore(game_file: Path) -> None:
    """工作区/legacy 沙箱 → 游戏文件恢复。有 manifest 的工作区做来源漂移
    + 副本/清单一致性校验；legacy .sandbox 无 manifest 直恢复
    （EditPlan 先备份目标）。"""
    copy = sandbox.sandbox_path(game_file)
    if not copy.is_file():
        raise FileNotFoundError(f"沙箱备份不存在: {copy}")
    if copy.with_name(copy.name + ".json").is_file():
        sandbox.check_baseline(game_file, copy)
    transactions.EditPlan((transactions.FileEdit.prepare(game_file, copy),)).apply()
    if state.PREVIEW:
        return
    sandbox.remove_workspace(copy)
    print(f"✓ 沙箱备份已恢复: {copy} → {game_file}")


# ============================================================
# backup-index（阶段 2.3 最小切片，O5）：恢复资产只读索引
# ============================================================

def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest_summary(copy: Path) -> tuple[str, int | None]:
    """容错读取工作区 manifest（索引对损坏 manifest 不崩——区别于
    check_baseline 的拒绝路径）。返回 (status, history_count|None)。"""
    manifest = copy.with_name(copy.name + ".json")
    try:
        record = json.loads(manifest.read_text(encoding="utf-8"))
        return "ok", len(record.get("history", []))
    except FileNotFoundError:
        return "无manifest", None
    except Exception as e:  # noqa: BLE001 — 索引容错
        return f"损坏({type(e).__name__})", None


def _collect_backup_entries(save_dir: Path | None, dir_override: str | None = None,
                            with_hash: bool = False,
                            hash_kinds: set[str] | None = None):
    """backup-index / backup-prune 共用的只读扫描层（O5/2.4 SSOT）。

    返回 (entries, warnings, game_dir)。entry 与 backup-index --json 行同构：
    kind/path/restore/mtime_*/size_bytes/sha256/manifest?/note?。
    hash_kinds 非空时仅对命中 kind 计算内容哈希（prune 只需 bak 行，
    避免 60MB 级工作区/快照无谓全量读）。
    """
    warnings: list[str] = []
    entries: list[dict] = []
    game_dir: Path | None = None

    def add(kind: str, path: Path, restore: dict | None = None,
            manifest_status: str | None = None,
            manifest_history: int | None = None,
            note: str = "", slot: str | None = None) -> None:
        entry = {"kind": kind, "path": str(path), "restore": restore,
                 "mtime_epoch": None, "mtime_iso": None, "size_bytes": None,
                 "sha256": None}
        try:
            st = path.stat()
            entry["mtime_epoch"] = int(st.st_mtime)
            entry["mtime_iso"] = time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime))
            entry["size_bytes"] = st.st_size
            if with_hash and (hash_kinds is None or kind in hash_kinds):
                entry["sha256"] = _sha256_file(path)
        except OSError as exc:
            entry["error"] = str(exc)
        if manifest_status is not None:
            entry["manifest"] = {"status": manifest_status,
                                 "history": manifest_history}
        if note:
            entry["note"] = note
        if slot:
            entry["slot"] = slot
        entries.append(entry)

    try:
        game_file = paths.resolve_game_data_file(dir_override)
        game_dir = game_file.parent
        undo_key = {".ios": "game.ios", ".win": "data_win"}.get(
            game_file.suffix.lower(), game_file.name)
        bak_prefix = game_file.name + ".bak."
        for p in sorted(game_dir.glob(f"{game_file.name}.bak*")):
            if not p.is_file():
                continue
            if p.name == game_file.name + ".bak":
                add("bak-latest", p, {"cmd": "undo", "value": undo_key,
                                      "dir": str(game_file)})
            elif p.name.startswith(bak_prefix) and p.name[len(bak_prefix):]:
                add("bak-archive", p, {"cmd": "undo", "value": undo_key,
                                       "backup": p.name[len(bak_prefix):],
                                       "dir": str(game_file)})
        # cmd_experiment_snapshot 固定写 game.ios.snap.*（Windows 亦然）
        snap_prefix = "game.ios.snap."
        for p in sorted(game_dir.glob(f"{snap_prefix}*")):
            if not p.is_file():
                continue
            tag = p.name[len(snap_prefix):]
            if tag:
                restore = {"cmd": "experiment-restore", "value": tag}
                if save_dir is not None:
                    restore["dir"] = str(save_dir)
                add("named-snapshot", p, restore)
        legacy = game_dir / (game_file.name + ".sandbox")
        if legacy.is_file():
            add("workspace-legacy", legacy,
                {"cmd": "sandbox-restore", "dir": str(game_file)})
        ws_root = game_dir / ".deterline" / game_file.name
        if ws_root.is_dir():
            for copy in sorted(ws_root.glob(f"*/{game_file.name}")):
                if not copy.is_file():
                    continue
                ws_name = copy.parent.name
                m_status, m_hist = _manifest_summary(copy)
                add("workspace-copy", copy,
                    {"cmd": "sandbox-restore", "workspace": ws_name,
                     "dir": str(game_file)},
                    manifest_status=m_status, manifest_history=m_hist)
    except FileNotFoundError as e:
        warnings.append(f"游戏数据目录未定位: {e}")

    if save_dir is not None:
        for sysname in ("system_information_962", "system_information_963"):
            key = sysname.split("_")[-1]
            bak_prefix = sysname + ".bak."
            for p in sorted(save_dir.glob(f"{sysname}.bak*")):
                if not p.is_file():
                    continue
                if p.name == sysname + ".bak":
                    add("system-info", p, {"cmd": "undo", "value": key,
                                           "dir": str(save_dir)})
                elif p.name.startswith(bak_prefix) and p.name[len(bak_prefix):]:
                    add("system-info", p, {"cmd": "undo", "value": key,
                                           "backup": p.name[len(bak_prefix):],
                                           "dir": str(save_dir)})
        live_slot = file0.find_live_save_path(save_dir)
        live_name = live_slot.name if live_slot is not None else None
        # B04 复核残余：无 live 槽时两槽备份/快照均无恢复提示，不得伪造 live=file0
        no_live_note = "（无 live 槽（file0/file9 均不存在）；不提供恢复提示）"
        bases = [(slot, "file0" if slot == live_name else None)
                 for slot in file0.SAVE_SLOT_CANDIDATES]
        bases.append(("undertale.ini", "ini"))
        for base, key in bases:
            is_slot = base != "undertale.ini"
            bak_prefix = base + ".bak."
            for p in sorted(save_dir.glob(f"{base}.bak*")):
                if not p.is_file():
                    continue
                restore = None
                note = ""
                if key is not None:
                    restore = {"cmd": "undo", "value": key, "dir": str(save_dir)}
                elif is_slot:
                    note = no_live_note if live_name is None else (
                        f"（非 live 槽备份，当前 live={live_name}；"
                        "undo 只针对 live 槽，不提供恢复提示）")
                if p.name == base + ".bak":
                    if restore is not None:
                        add("bak-latest", p, restore, slot=base if is_slot else None)
                    else:
                        add("bak-latest", p, None, note=note, slot=base if is_slot else None)
                elif p.name.startswith(bak_prefix) and p.name[len(bak_prefix):]:
                    if restore is not None:
                        add("bak-archive", p,
                            dict(restore, backup=p.name[len(bak_prefix):]),
                            slot=base if is_slot else None)
                    else:
                        add("bak-archive", p, None, note=note,
                            slot=base if is_slot else None)
            snap_prefix = base + ".snap."
            for p in sorted(save_dir.glob(f"{snap_prefix}*")):
                if not p.is_file():
                    continue
                tag = p.name[len(snap_prefix):]
                if not tag:
                    continue
                game_snap = (game_dir / f"game.ios.snap.{tag}"
                             if game_dir is not None else None)
                if game_snap is not None and game_snap.is_file():
                    if is_slot and base != live_name:
                        if live_name is None:
                            snap_note = no_live_note
                        else:
                            snap_note = (f"（非 live 槽快照，当前 live={live_name}；"
                                         "experiment-restore 优先 live 同名快照，"
                                         "不提供该快照的恢复提示）")
                        add("named-snapshot", p, None, note=snap_note)
                    else:
                        add("named-snapshot", p, {
                            "cmd": "experiment-restore", "value": tag,
                            "dir": str(save_dir)})
                else:
                    add("orphan-snapshot", p, None,
                        note=f"（孤儿：缺 game.ios.snap.{tag}，不可单独恢复）")
    else:
        warnings.append("存档目录未定位——undo/list-backups 需 --dir")
    return entries, warnings, game_dir


def _entry_restore_hint(entry: dict) -> str:
    restore = entry.get("restore")
    if restore is None:
        return "—（不可单独恢复）"
    hint = restore["cmd"]
    for key in ("value", "workspace"):
        if key in restore:
            hint += f" --{key} {restore[key]}"
            break
    if "backup" in restore:
        hint += " --backup " + restore["backup"]
    if restore.get("dir"):
        hint += f' --dir "{restore["dir"]}"'
    return hint


def _prune_group_key(entry: dict) -> tuple:
    """backup-prune 归档分组内部键。

    restore 行按 (undo value, dir) 分组；非 live 槽（restore=None）按
    (None, slot, 目录) 分组——内部键不直接对外输出（JSON key / CLI 提示
    不出现伪 key 或 slot:*）。
    """
    restore = entry.get("restore") or {}
    if restore.get("value") is not None:
        return (restore.get("value"), restore.get("dir"))
    slot = entry.get("slot")
    parent = str(Path(entry["path"]).parent)
    if slot:
        return (None, slot, parent)
    return (None, None, parent)


def _prune_key_display(group_key: tuple) -> tuple:
    """内部组键 → (对外 key 展示, 非 live 槽名或 None)。"""
    if group_key[0] is not None:
        return group_key[0], None
    slot = group_key[1] if len(group_key) > 2 else None
    if slot:
        return f"非 live 槽 {slot}", slot
    return None, None


def _parse_archive_backup_ts(path: str, slot: str | None) -> str | None:
    """从归档文件名 `<slot>.bak.<ts>` 解析备份时间戳。"""
    name = Path(path).name
    if slot:
        marker = f"{slot}.bak."
        if name.startswith(marker):
            return name[len(marker):] or None
    if ".bak." in name:
        ts = name.rsplit(".bak.", 1)[1]
        return ts or None
    return None


def cmd_backup_index(save_dir: Path | None, dir_override: str | None = None,
                     with_hash: bool = False, json_out: bool = False,
                     save_dir_error: str | None = None) -> int:
    """只读索引：备份/命名快照/工作区副本 → 类型/路径/恢复目标/mtime/大小。

    零写盘、零 UTMT、零清理（O5 保留策略的前置证据面）。
    --hash 追加每项 SHA-256（大文件逐项流式）。
    定位失败降级为提示行，不崩溃（doctor 先例）。
    save_dir_error：适配器定位失败原因——并入 warnings（B P2-2：--json
    模式 stderr 必须静默，原因随 payload 走，与 recovery-scan/doctor 同型）。
    返回 0=至少一侧定位成功；2=两侧均失败（自动化可区分"空索引"与"路径错"）。
    """
    entries, warnings, game_dir = _collect_backup_entries(
        save_dir, dir_override, with_hash=with_hash)
    if save_dir_error:
        warnings.append(f"存档目录未定位：{save_dir_error}")
    if json_out:
        print(json.dumps({
            "schema": "deterline.backup-index/v1",
            "game_dir": str(game_dir) if game_dir is not None else None,
            "save_dir": str(save_dir) if save_dir is not None else None,
            "entries": entries,
            "warnings": warnings,
        }, ensure_ascii=False, indent=2))
    else:
        for entry in entries:
            manifest = entry.get("manifest")
            manifest_note = ""
            if manifest is not None:
                manifest_note = f" | {manifest['status']}"
                if manifest["history"] is not None:
                    manifest_note += f"={manifest['history']}"
            mtime = entry["mtime_iso"] or "?"
            size = (entry["size_bytes"] or 0) / 1e6
            line = (f"{entry['kind']}\t{entry['path']}\t"
                    f"→ {_entry_restore_hint(entry)}\t"
                    f"{mtime}\t{size:.1f}MB{manifest_note}"
                    f"{entry.get('note', '')}")
            if entry.get("sha256"):
                line += f"\tsha256={entry['sha256']}"
            print(line)
        for w in warnings:
            print(f"  ⚠️ {w}", file=sys.stderr)
        print("--- 索引完成 ---")
    return 0 if (game_dir is not None or save_dir is not None) else 2


def cmd_backup_prune(save_dir: Path | None, dir_override: str | None = None,
                     keep_archives: int = 3, json_out: bool = False,
                     save_dir_error: str | None = None,
                     commit: bool = False) -> int:
    """保留策略预览/执行（03 §2.4 + 06 §4 执行入口）。

    建议集 = 主文件（game.ios/data.win/file0/file9/undertale.ini 及
    system_information_962/963）的 .bak.<ts> 时间戳归档中超出
    --keep-archives 窗口的部分；bak-latest / 命名快照 / 工作区副本
    （含 legacy）/ journal 引用文件一律保留。重复内容按 sha256 分组统计（同组建议保留最新一份——超窗部分
    已被删除集覆盖）。
    默认预览（只读零删除）；**--commit 执行（06 §4，值守场次）**：现场重算
    删除集（绝不信任历史预览）+ 硬前置"无损坏运行记录"（journal 保护可能
    不完整时拒绝）+ 空删除集 no-op；**可逆设计**——移入
    `<game_dir>/.deterline/pruned/<ts>/` + manifest（原路径+sha256）而非
    unlink；purge（真删除）另立显式入口（值守）。undo 失效提示随行打印。
    返回 0=预览完成/已执行/空集 no-op；1=commit 拒绝或移动失败；2=两侧定位均失败。
    """
    entries, warnings, game_dir = _collect_backup_entries(
        save_dir, dir_override, with_hash=True,
        hash_kinds={"bak-archive"})
    if save_dir_error:
        warnings.append(f"存档目录未定位：{save_dir_error}")  # B P2-2 同型
    if game_dir is None and save_dir is None:
        if json_out:
            print(json.dumps({
                "schema": "deterline.backup-prune/v1",
                "keep_archives": keep_archives,
                "stats": {}, "duplicate_groups": [], "deletions": [],
                "kept_counts": {}, "journal_protected_skipped": 0,
                "warnings": warnings,
            }, ensure_ascii=False, indent=2))
        else:
            for w in warnings:
                print(f"  ⚠️ {w}", file=sys.stderr)
            print("--- 未扫描任何目录（退出码 2） ---")
        return 2

    # 活动恢复记录保护：journal 引用的文件永不进入建议集
    roots = [r for r in (game_dir, save_dir) if r is not None]
    protected = transactions.journal_referenced_files(roots)
    # 损坏 journal = 保护可能不完整（B P3-3）：预览阶段给出显式信号
    corrupt_count = 0
    for journal_root in transactions.journal_roots_for(roots):
        for path in sorted(journal_root.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                # R5 P2-1：口径与 recovery-scan 对齐——schema/targets 结构破损
                # 同样算 corrupt（此前只查 JSON 解析，结构破损记录绕过硬前置）
                if (not isinstance(record, dict)
                        or record.get("schema") != transactions.JOURNAL_SCHEMA
                        or not isinstance(record.get("targets"), list)
                        or not record["targets"]):
                    corrupt_count += 1
            except (OSError, ValueError):
                corrupt_count += 1
    if corrupt_count:
        warnings.append(
            f"发现 {corrupt_count} 个损坏/不可解析运行记录——journal 保护可能"
            "不完整；先运行 recovery-scan 处理再做清理决定")

    stats: dict[str, dict] = {}
    total_bytes = 0
    for entry in entries:
        kind = entry["kind"]
        bucket = stats.setdefault(kind, {"count": 0, "bytes": 0})
        bucket["count"] += 1
        bucket["bytes"] += entry.get("size_bytes") or 0
        total_bytes += entry.get("size_bytes") or 0

    # 归档按目标键分组（restore 行 = undo key + 作用域目录；非 live 槽 =
    # (None, slot, 目录) 内部键——不泄漏 slot:* 伪 key）
    groups: dict[tuple, list[dict]] = {}
    latest_rows: dict[tuple, dict] = {}
    for entry in entries:
        restore = entry.get("restore") or {}
        if entry["kind"] == "bak-archive" or (
                entry["kind"] == "system-info" and "backup" in restore):
            key = _prune_group_key(entry)
            groups.setdefault(key, []).append(entry)
        elif entry["kind"] == "bak-latest":
            latest_rows[_prune_group_key(entry)] = entry

    deletions: list[dict] = []
    duplicate_groups: list[dict] = []
    protected_skipped = 0
    # A P2-1：mtime_epoch 整秒截断 + 稳定排序在"同秒批量备份"场景方向反转
    # （保留最旧、建议删除最新，违反 COMMANDS.md"保留最近 N 份"承诺，
    # journal 保护计数随窗口错位）——排序改用纳秒级 mtime（stat 现取，
    # 不进 JSON 面），路径名次级键（同纳秒时名降序 = 名内嵌时间戳最新优先）
    ns_by_path: dict[str, int] = {}
    for entry in entries:
        if entry["kind"] in ("bak-archive", "system-info"):
            try:
                ns_by_path[entry["path"]] = Path(entry["path"]).stat().st_mtime_ns
            except OSError:
                # R3 观察：stat 失败按"最新"处理（宁可不删——预览态保守方向；
                # 实际不可达性极高：采集端 add() 刚 stat 成功）
                ns_by_path[entry["path"]] = 1 << 62
    for key, rows in sorted(groups.items(), key=lambda kv: str(kv[0])):
        group_display_key, group_slot = _prune_key_display(key)
        rows = sorted(rows,
                      key=lambda e: (ns_by_path.get(e["path"], 0), str(e["path"])),
                      reverse=True)
        # 内容重复统计（同组 sha 相同，保留最新一份）——B P2-1 修正：
        # 统计必须在删除集构建之后做第二遍（此前 deletion_paths 在同组
        # 删除集构建之前快照，reclaimable_bytes 恒为 0）
        by_sha: dict[str, list[dict]] = {}
        for row in rows:
            sha = row.get("sha256")
            if sha:
                by_sha.setdefault(sha, []).append(row)
        deleted_here: set[str] = set()
        for index, row in enumerate(rows):
            if index < max(int(keep_archives), 1):
                continue
            if str(Path(row["path"]).resolve()) in protected:
                protected_skipped += 1
                continue
            deleted_here.add(row["path"])
            restore = row.get("restore") or {}
            if restore.get("value") is not None:
                row_key = restore.get("value")
                row_dir = restore.get("dir")
                backup_ts = restore.get("backup")
                deletion = {
                    "path": row["path"], "key": row_key, "dir": row_dir,
                    "backup_ts": backup_ts,
                    "size_bytes": row.get("size_bytes") or 0,
                    "sha256": row.get("sha256"),
                    "reason": (f"超出 --keep-archives {keep_archives} 窗口"
                               f"（第 {index + 1} 新）"),
                }
            else:
                # 非 live 槽归档：没有真实 restore；key 置 None，用 slot 字段
                # 与文件名解析的 backup_ts 说明，不输出伪 key/slot:*
                row_slot = row.get("slot") or (
                    key[1] if len(key) > 2 else None)
                row_dir = key[2] if len(key) > 2 else str(
                    Path(row["path"]).parent)
                deletion = {
                    "path": row["path"], "key": None,
                    "slot": row_slot, "dir": row_dir,
                    "backup_ts": _parse_archive_backup_ts(
                        row["path"], row_slot),
                    "restore_hint": None,
                    "size_bytes": row.get("size_bytes") or 0,
                    "sha256": row.get("sha256"),
                    "reason": (f"超出 --keep-archives {keep_archives} 窗口"
                               f"（第 {index + 1} 新）"),
                }
            deletions.append(deletion)
        for sha, same in by_sha.items():
            if len(same) > 1:
                dup_group = {
                    "key": group_display_key, "sha256": sha[:16] + "…",
                    "count": len(same),
                    # 只计真正进入删除集的份数（A P3-2：窗口内重复不虚报；
                    # journal 保护跳过未进 deleted_here，同样不计）
                    "reclaimable_bytes": sum(r.get("size_bytes") or 0
                                             for r in same[1:]
                                             if r["path"] in deleted_here),
                    "keep_path": same[0]["path"],
                }
                if group_slot is not None:
                    dup_group["slot"] = group_slot
                duplicate_groups.append(dup_group)

    kept_counts = {}
    for kind in ("bak-latest", "named-snapshot", "workspace-copy",
                 "workspace-legacy", "orphan-snapshot", "system-info"):
        if kind in stats:
            kept_counts[kind] = stats[kind]["count"]
    # B P3-4 语义订正（12 计划 A3）：kept_counts 此前不含 bak-archive——
    # 被修剪对象本身反而无计数。kept = 未进删除集的现存数（含 journal
    # 保护跳过）——与"保留最近 N 份"承诺可对账。
    if "bak-archive" in stats:
        bak_paths = {e["path"] for e in entries if e["kind"] == "bak-archive"}
        deleted_bak = sum(1 for d in deletions if d["path"] in bak_paths)
        kept_counts["bak-archive"] = stats["bak-archive"]["count"] - deleted_bak
    # R11 P2-3 / R12 P2-1：system-info 同口径（带 backup 的行同样进删除集）
    if "system-info" in stats:
        sysinfo_paths = {e["path"] for e in entries if e["kind"] == "system-info"
                         and (e.get("restore") or {}).get("backup")}
        deleted_sysinfo = sum(1 for d in deletions if d["path"] in sysinfo_paths)
        kept_counts["system-info"] = (stats["system-info"]["count"]
                                      - deleted_sysinfo)

    reclaimable = sum(d["size_bytes"] for d in deletions)

    if commit:
        # 06 §4：现场重算（上面刚完成）+ 硬前置 + 可逆移入 pruned/<ts>/
        commit_refused = None
        if corrupt_count:
            commit_refused = ("存在损坏/不可解析运行记录（journal 保护可能不完整）"
                              "——先运行 recovery-scan 处理")
        moved: list[dict] = []
        failures: list[str] = []
        manifest_path = None
        if not commit_refused and deletions:
            import datetime as _dt
            import shutil as _shutil
            # R5 P3-7：含微秒——同秒双次 --commit 不再覆盖 manifest
            ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            root_dir = game_dir if game_dir is not None else save_dir
            pruned_dir = root_dir / ".deterline" / "pruned" / ts
            pruned_dir.mkdir(parents=True, exist_ok=True)
            for row in deletions:
                src = Path(row["path"])
                if not src.is_file():
                    failures.append(f"源文件已不存在: {src}")
                    continue
                dest = pruned_dir / src.name
                if dest.exists():
                    n = 1
                    while True:
                        cand = pruned_dir / f"{src.stem}_{n}{src.suffix}"
                        if not cand.exists():
                            dest = cand
                            break
                        n += 1
                try:
                    _shutil.move(str(src), str(dest))
                except OSError as exc:
                    failures.append(f"移动失败: {src}（{exc}）")
                    continue
                moved_entry = {
                    "original_path": row["path"], "moved_to": str(dest),
                    "sha256": row.get("sha256"),
                    "undo_key": row.get("key"),
                    "backup_ts": row.get("backup_ts"),
                    "size_bytes": row.get("size_bytes"),
                    "reason": row.get("reason"),
                }
                if row.get("slot") is not None:
                    moved_entry["slot"] = row["slot"]
                moved.append(moved_entry)
            if moved:
                manifest_path = pruned_dir / "manifest.json"
                transactions._write_json_atomic(manifest_path, {  # noqa: SLF001 同包私有复用（原子写）
                    "schema": PRUNED_MANIFEST_SCHEMA,
                    "pruned_at": ts,
                    "keep_archives": keep_archives,
                    "entries": moved,
                })
        commit_rc = 1 if (commit_refused or failures) else 0
        if json_out:
            print(json.dumps({
                "schema": "deterline.backup-prune/v1",
                "keep_archives": keep_archives,
                "stats": {"total_items": len(entries),
                          "total_bytes": total_bytes,
                          "by_kind": stats},
                "duplicate_groups": duplicate_groups,
                "deletions": deletions,
                "kept_counts": kept_counts,
                "journal_protected_skipped": protected_skipped,
                "warnings": warnings,
                "commit": {
                    "executed": commit_refused is None and bool(deletions),
                    "refused": commit_refused,
                    "moved": moved,
                    "failures": failures,
                    "manifest": str(manifest_path) if manifest_path else None,
                },
            }, ensure_ascii=False, indent=2))
            return commit_rc
        print(f"--- backup-prune --commit（移入 .deterline/pruned/，可逆） ---")
        for w in warnings:
            print(f"  ⚠️ {w}", file=sys.stderr)
        if commit_refused:
            print(f"  ✗ 拒绝: {commit_refused}")
        elif not deletions:
            print("  ✅ 删除集为空——no-op")
        else:
            for m in moved:
                print(f"  moved: {m['original_path']}")
                print(f"    → {m['moved_to']}")
                if m.get("undo_key"):
                    print(f"    undo --value {m['undo_key']}"
                          + (f" --backup {m['backup_ts']}" if m.get("backup_ts") else "")
                          + " 将随之失效")
                elif m.get("slot") is not None:
                    print("    非 live 槽归档（undo 只针对 live 槽，不提供恢复提示）")
            for f in failures:
                print(f"  ✗ {f}")
            if manifest_path:
                print(f"  manifest: {manifest_path}")
            print(f"  完成 {len(moved)} 项 / 失败 {len(failures)}"
                  "（purge 真删除另立显式入口，值守场次）")
        return commit_rc

    if json_out:
        print(json.dumps({
            "schema": "deterline.backup-prune/v1",
            "keep_archives": keep_archives,
            "stats": {"total_items": len(entries),
                      "total_bytes": total_bytes,
                      "by_kind": stats},
            "duplicate_groups": duplicate_groups,
            "deletions": deletions,
            "kept_counts": kept_counts,
            "journal_protected_skipped": protected_skipped,
            "warnings": warnings,
        }, ensure_ascii=False, indent=2))
        return 0

    print(f"--- backup-prune（只读预览，零删除） ---")
    for w in warnings:
        # B P2-3：损坏 journal 等前置信号在人读模式必须可见（对照
        # backup-index 人读分支 / prune 早退分支 / recovery-scan 人读分支同款）
        print(f"  ⚠️ {w}", file=sys.stderr)
    print(f"  统计: {len(entries)} 项 / {total_bytes / 1e6:.0f} MB")
    for kind, bucket in sorted(stats.items()):
        print(f"    {kind}: {bucket['count']} 项 / "
              f"{bucket['bytes'] / 1e6:.0f} MB")
    if duplicate_groups:
        print(f"  重复内容: {len(duplicate_groups)} 组"
              f"（组内 sha 相同；超窗部分已入删除集）")
        for group in duplicate_groups[:10]:
            print(f"    {group['key']} sha={group['sha256']}"
                  f" ×{group['count']} 保留最新 {group['keep_path']}"
                  f"（可回收 {group['reclaimable_bytes'] / 1e6:.0f} MB）")
    if deletions:
        print(f"  建议删除 {len(deletions)} 项，可回收 "
              f"{reclaimable / 1e6:.0f} MB（保留条件：bak-latest / 命名快照 / "
              f"工作区 / journal 引用 / 每目标最近 {keep_archives} 份归档）:")
        for d in deletions:
            target_text = d["path"]
            if any(ch in target_text for ch in ('"', "'", "$", "`")):
                print(f"    （路径含 shell 特殊字符，请手动处理）{target_text}")
            else:
                print(f'    rm "{target_text}"')
            print(f"      {d['reason']} | {d['size_bytes'] / 1e6:.0f}MB"
                  f" sha={_fmt_short_sha(d['sha256'])}", end="")
            if d.get("key"):
                print(f" | undo --value {d['key']} --backup {d['backup_ts']} "
                      "将随之失效")
            else:
                print(" | 非 live 槽归档（undo 只针对 live 槽，不提供恢复提示）")
    else:
        print("  无超窗归档——无可清理建议")
    if protected_skipped:
        print(f"  journal 保护跳过 {protected_skipped} 项（活动恢复记录引用）")
    print("--- 预览完成（是否执行由用户决定；执行入口下批） ---")
    return 0


def _fmt_short_sha(sha: str | None) -> str:
    return f"{sha[:12]}…" if sha else "<未计算>"


PRUNED_MANIFEST_SCHEMA = "deterline.pruned-manifest/v1"


def cmd_prune_purge(save_dir: Path | None, dir_override: str | None = None,
                    commit: bool = False, json_out: bool = False) -> int:
    """purge 真删除（06 §4，值守入口）：清空 .deterline/pruned/<ts>/ 批次。

    删除对象 = backup-prune --commit 移入的批次目录（归档文件 + manifest）
    ——**真删除不可逆**；每批次硬校验 manifest.json 存在且 schema 正确
    （deterline.pruned-manifest/v1），缺失/损坏批次拒绝并保留（保护可
    追溯性）。默认预览零动作；--commit 执行（shutil.rmtree 逐批次）。
    --preview × --commit 由 handler 层互斥（R5 P2-3 同款）。
    退出码：0=预览完成/已清空/无 pruned 目录；1=存在拒绝批次；2=两侧定位均失败。
    --json 输出 deterline.pruned-purge/v1。
    """
    try:
        game_dir = paths.resolve_game_data_file(dir_override)
        game_dir = game_dir.parent
    except FileNotFoundError as e:
        game_dir = None
        _loc_warn = f"游戏数据目录未定位: {e}"
    else:
        _loc_warn = None
    roots = [r for r in (game_dir, save_dir) if r is not None]
    if not roots:
        if json_out:
            print(json.dumps({
                "schema": "deterline.pruned-purge/v1",
                "commit": commit, "roots": [], "batches": [],
                "refused": [], "deleted": [],
                "warnings": [_loc_warn or "定位失败"],
            }, ensure_ascii=False, indent=2))
        else:
            if _loc_warn:
                print(f"  ⚠️ {_loc_warn}", file=sys.stderr)
            print("--- 未定位任何目录（退出码 2） ---")
        return 2

    pruned_roots = [r / ".deterline" / "pruned" for r in roots
                    if (r / ".deterline" / "pruned").is_dir()]
    batches: list[dict] = []
    refused: list[dict] = []
    seen_dirs = set()
    for pruned_root in pruned_roots:
        for batch_dir in sorted(pruned_root.iterdir()):
            if not batch_dir.is_dir() or batch_dir in seen_dirs:
                continue
            seen_dirs.add(batch_dir)
            manifest_path = batch_dir / "manifest.json"
            entry = {"path": str(batch_dir), "entries": None, "bytes": 0,
                     "purgeable": False}
            try:
                manifest = json.loads(
                    manifest_path.read_text(encoding="utf-8"))
                ok = (isinstance(manifest, dict)
                      and manifest.get("schema") == PRUNED_MANIFEST_SCHEMA
                      and isinstance(manifest.get("entries"), list))
            except (OSError, ValueError):
                ok = False
                manifest = None
            if ok:
                entry["purgeable"] = True
                entry["entries"] = len(manifest["entries"])
                entry["bytes"] = sum(
                    f.stat().st_size for f in sorted(batch_dir.rglob("*"))
                    if f.is_file())
            else:
                refused.append({
                    "path": str(batch_dir),
                    "guidance": "manifest.json 缺失/损坏——真删除前须人工核对该"
                                "批次内容（可追溯性保护）",
                })
            batches.append(entry)

    deleted: list[str] = []
    if commit:
        for entry in batches:
            if not entry["purgeable"]:
                continue
            batch_dir = Path(entry["path"])
            try:
                shutil.rmtree(batch_dir)
                deleted.append(str(batch_dir))
            except OSError as exc:
                refused.append({"path": entry["path"],
                                "guidance": f"删除失败: {exc}"})

    if json_out:
        print(json.dumps({
            "schema": "deterline.pruned-purge/v1",
            "commit": commit,
            "roots": [str(r) for r in roots],
            "batches": batches,
            "refused": refused,
            "deleted": deleted,
            "warnings": ([_loc_warn] if _loc_warn else []),
        }, ensure_ascii=False, indent=2))
        return 1 if refused else 0

    print(f"--- prune-purge（{'真删除' if commit else '预览，零动作'}） ---")
    if _loc_warn:
        print(f"  ⚠️ {_loc_warn}", file=sys.stderr)
    for entry in batches:
        mark = "✓" if entry["purgeable"] else "✗"
        size = f"{entry['bytes'] / 1e6:.1f}MB" if entry["purgeable"] else "?"
        count = entry["entries"] if entry["entries"] is not None else "?"
        print(f"  {mark} {entry['path']}（{count} 条 / {size}）")
    for r in refused:
        print(f"  ✗ 拒绝: {r['path']} → {r['guidance']}")
    if commit:
        if deleted:
            print(f"  已真删除 {len(deleted)} 批次（不可逆）")
        elif not batches:
            print("  ✅ 无 pruned 批次")
    else:
        if batches:
            print("  预览完成——加 --commit 真删除（不可逆）")
        else:
            print("  ✅ 无 pruned 批次")
    return 1 if refused else 0
