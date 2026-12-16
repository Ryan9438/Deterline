"""17 号 B04 开放 P1 回归：用户面存档编辑器的 live 槽统一（2026-11-28 实机发现）。

实机存档点写 file9（mtime 新），file0 是旧档。``--file file0`` 家族命令
（get/set/list/find/undo/list-backups/reset-all/reset-flags/quest-*、
ini→file0 同步、experiment 快照/恢复、doctor）统一经
``file0.live_save_path`` 解析：mtime 最新者胜（并列 file0 优先；只有
file0 的旧夹具行为不变）。全部在 tempfile 合成存档上，零真实存档接触。
"""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))

import modify_save as ms  # noqa: E402
from deterline import errors as dl_errors  # noqa: E402
from deterline import file0 as file0mod  # noqa: E402
from deterline.storyline import projection  # noqa: E402

TS = 1_700_000_000


def _write_slot(path: Path, name: str, nums: list[int]) -> None:
    path.write_bytes(file0mod._serialize_file0(name, nums))


class _LiveSlotBase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="dl17_live_"))
        self.addCleanup(shutil.rmtree, str(self.root), ignore_errors=True)
        self.f0 = self.root / "file0"
        self.f9 = self.root / "file9"
        self.nums0 = [0] * 548
        self.nums9 = [0] * 548
        self.nums0[0], self.nums9[0] = 1, 5          # LOVE
        self.nums0[10], self.nums9[10] = 2, 9        # KILLS
        _write_slot(self.f0, "Old", self.nums0)
        _write_slot(self.f9, "Live", self.nums9)
        os.utime(self.f0, (TS, TS))
        os.utime(self.f9, (TS + 100, TS + 100))      # file9 更新 = live
        (self.root / "undertale.ini").write_text(
            "[General]\nLove=1\nKills=2\nRoom=4\nfun=42\n", encoding="utf-8")


class TestLiveSavePath(_LiveSlotBase):
    def test_newer_file9_wins(self):
        self.assertEqual(file0mod.live_save_path(self.root, announce=False),
                         self.f9)

    def test_newer_file0_wins(self):
        os.utime(self.f9, (TS, TS))
        os.utime(self.f0, (TS + 100, TS + 100))
        self.assertEqual(file0mod.live_save_path(self.root, announce=False),
                         self.f0)

    def test_tie_prefers_file0(self):
        os.utime(self.f9, (TS, TS))
        self.assertEqual(file0mod.live_save_path(self.root, announce=False),
                         self.f0)

    def test_only_file9_is_valid(self):
        self.f0.unlink()
        self.assertEqual(file0mod.live_save_path(self.root, announce=False),
                         self.f9)

    def test_none_raises_fail_closed(self):
        self.f0.unlink()
        self.f9.unlink()
        with self.assertRaises(dl_errors.NotFoundError):
            file0mod.live_save_path(self.root, announce=False)
        self.assertIsNone(file0mod.find_live_save_path(self.root))

    def test_projection_delegates_same_choice(self):
        self.assertEqual(projection.live_save_path(self.root),
                         file0mod.live_save_path(self.root, announce=False))
        self.assertEqual(projection.SAVE_SLOT_CANDIDATES,
                         file0mod.SAVE_SLOT_CANDIDATES)


class TestFile0CommandsLive(_LiveSlotBase):
    def test_get_and_list_read_live_slot(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            file0mod.cmd_file0_get(self.root, "LOVE")
        self.assertIn("[0] 5", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            file0mod.cmd_file0_list(self.root)
        self.assertIn("玩家: Live", out.getvalue())

    def test_set_writes_live_slot_leaves_file0(self):
        before0 = self.f0.read_bytes()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            file0mod.cmd_file0_set(self.root, "LOVE", "7")
        self.assertEqual(ms._parse_file0(self.f9)[1][0], 7)
        self.assertEqual(self.f0.read_bytes(), before0, "file0 不应被改")
        self.assertIn("file9", err.getvalue())
        self.assertTrue((self.root / "file9.bak").is_file(),
                        "备份按 live 槽文件名生成")

    def test_find_reads_live_slot(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            file0mod.cmd_file0_find(self.root, "9")
        # find 只打印索引，不含名字——直接断言命中的 file9 值行
        self.assertIn("[10] = 9", out.getvalue())

    def test_only_file9_works_for_set(self):
        self.f0.unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            file0mod.cmd_file0_set(self.root, "LOVE", "7")
        self.assertEqual(ms._parse_file0(self.f9)[1][0], 7)

    def test_none_raises_not_found(self):
        self.f0.unlink()
        self.f9.unlink()
        with self.assertRaises(dl_errors.NotFoundError):
            file0mod.cmd_file0_get(self.root, "LOVE")


class TestUndoAndBackupsLive(_LiveSlotBase):
    def test_undo_file0_targets_live_slot_backup(self):
        before0 = self.f0.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            file0mod.cmd_file0_set(self.root, "LOVE", "7")
        self.assertTrue((self.root / "file9.bak").is_file())
        with contextlib.redirect_stdout(io.StringIO()):
            ms.cmd_undo(self.root, "file0")
        self.assertEqual(ms._parse_file0(self.f9)[1][0], 5, "file9 回前态")
        self.assertEqual(self.f0.read_bytes(), before0)

    def test_list_backups_file0_lists_live_slot_backups(self):
        with contextlib.redirect_stdout(io.StringIO()):
            file0mod.cmd_file0_set(self.root, "LOVE", "7")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ms.cmd_list_backups(self.root, "file0")
        self.assertIn("bak", out.getvalue())

    def test_undo_missing_slot_falls_back_to_file0_name(self):
        # 槽位文件缺失但有旧 file0 备份：仍可列出（保留原行为）
        (self.root / "file0.bak").write_bytes(b"Old\r\n7 \r\n")
        self.f0.unlink()
        self.f9.unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            ms.cmd_undo(self.root, "file0")
        _, nums = ms._parse_file0(self.f0)
        self.assertEqual(nums, [7])


class TestOtherSaveCommandsLive(_LiveSlotBase):
    def test_reset_all_writes_live_slot(self):
        self.nums9[0], self.nums9[10] = 30, 9
        _write_slot(self.f9, "Live", self.nums9)
        os.utime(self.f0, (TS, TS))
        os.utime(self.f9, (TS + 100, TS + 100))
        before0 = self.f0.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            ms.cmd_reset_all(self.root)
        _, nums = ms._parse_file0(self.f9)
        self.assertEqual(nums[0], 1)
        self.assertEqual(nums[10], 0)
        self.assertEqual(self.f0.read_bytes(), before0)

    def test_reset_flags_zeroes_kills_in_live_slot(self):
        before0 = self.f0.read_bytes()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ms.cmd_reset_flags(self.root)
        self.assertEqual(ms._parse_file0(self.f9)[1][10], 0)
        self.assertEqual(self.f0.read_bytes(), before0)
        self.assertIn("file9 Kills", out.getvalue())

    def test_ini_set_sync_writes_live_slot(self):
        before0 = self.f0.read_bytes()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ms.cmd_ini_set(self.root, "General", "Love", "20")
        _, nums9 = ms._parse_file0(self.f9)
        self.assertEqual(nums9[0], 20)
        self.assertEqual(self.f0.read_bytes(), before0)
        self.assertIn("游戏读 file9，已同步", out.getvalue())
        ini = ms._read_ini(self.root / "undertale.ini")
        self.assertEqual(ms.parse_ini_value(ini.get("General", "Love")), "20")

    def test_quest_init_and_status_live_slot(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ms.cmd_quest_init(self.root, 510)
        self.assertEqual(ms._parse_file0(self.f9)[1][29 + 510], 0)
        # 把 file9 的 510 设为 3，status 应读 file9
        _, nums = ms._parse_file0(self.f9)
        nums[29 + 510] = 3
        _write_slot(self.f9, "Live", nums)
        os.utime(self.f9, (TS + 100, TS + 100))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ms.cmd_quest_status(self.root)
        self.assertIn("flag[510] = 3", out.getvalue())

    def test_experiment_snapshot_restore_live_slot(self):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE-GAME")
        self.nums9[0] = 9
        _write_slot(self.f9, "Live", self.nums9)
        os.utime(self.f0, (TS, TS))
        os.utime(self.f9, (TS + 100, TS + 100))
        before0 = self.f0.read_bytes()
        with mock.patch.dict(os.environ, {"DETERLINE_GAME_FILE": str(game)}):
            with contextlib.redirect_stdout(io.StringIO()):
                ms.cmd_experiment_snapshot(self.root, "live1")
            self.assertTrue((self.root / "file9.snap.live1").is_file())
            self.assertFalse((self.root / "file0.snap.live1").is_file())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                ms.cmd_experiment_list(self.root)
            self.assertIn("+ file9", out.getvalue())
            # 改写 file9 后恢复：live 槽回到快照内容，file0 不动
            changed = list(self.nums9)
            changed[0] = 42
            _write_slot(self.f9, "Live", changed)
            with contextlib.redirect_stdout(io.StringIO()):
                ms.cmd_experiment_restore(self.root, "live1")
        self.assertEqual(ms._parse_file0(self.f9)[1][0], 9)
        self.assertEqual(self.f0.read_bytes(), before0)


if __name__ == "__main__":
    unittest.main()
