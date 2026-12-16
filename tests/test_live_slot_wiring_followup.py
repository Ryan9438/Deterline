"""B04 live-slot follow-up regressions from dual-seat review (A/B).

Covers findings: smoke-test live slot, backup-index slot coverage and safe
restore hints, experiment-restore dual-snapshot priority, doctor live label,
projection silent contract, quest/undo/file0-newer/only-file9/no-slot edges.
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))

import modify_save as ms  # noqa: E402
import deterline.paths as det_paths  # noqa: E402
from deterline import errors as dl_errors  # noqa: E402
from deterline import file0 as file0mod  # noqa: E402
from deterline.cmds import save_cmds as save_cmds_mod  # noqa: E402
from deterline.storyline import projection  # noqa: E402

TS = 1_700_000_000


def _nums(lv=0, kills=0, total=548):
    nums = [0] * total
    nums[0] = lv
    nums[10] = kills
    return nums


def _write(path, name, nums):
    path.write_bytes(file0mod._serialize_file0(name, nums))


class _Gint(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="dl17_livefu_"))
        self.addCleanup(shutil.rmtree, str(self.root), ignore_errors=True)
        self.f0 = self.root / "file0"
        self.f9 = self.root / "file9"
        self.n0, self.n9 = _nums(1, 2), _nums(5, 9)
        _write(self.f0, "Old", self.n0)
        _write(self.f9, "Live", self.n9)
        os.utime(self.f0, (TS, TS))
        os.utime(self.f9, (TS + 100, TS + 100))
        (self.root / "undertale.ini").write_text(
            "[Flowey]\nTalking=true\n[General]\nKills=2\nfun=42\nLove=1\nRoom=4\n",
            encoding="utf-8")

    def _bump9(self):
        os.utime(self.f0, (TS, TS))
        os.utime(self.f9, (TS + 100, TS + 100))


class TestDoctorAndProjection(_Gint):
    def test_doctor_reads_live_file9_label_no_hint(self):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(det_paths, "find_game_data_file", return_value=game):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit):
                    ms.cmd_doctor(self.root)
        self.assertIn("file9 可解析（玩家 Live", out.getvalue())
        self.assertNotIn("提示: 当前生效存档槽", err.getvalue())

    def test_projection_live_path_and_read_flag_silent(self):
        _, nums = file0mod._parse_file0(self.f9)
        nums[29 + 503] = 7
        _write(self.f9, "Live", nums)
        self._bump9()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(projection.live_save_path(self.root), self.f9)
            self.assertEqual(projection.read_flag(self.root, 503), 7)
        self.assertNotIn("提示", err.getvalue())


class TestSaveCommandsFollowup(_Gint):
    def test_quest_init_clears_nonzero_and_makes_backup(self):
        _, nums = file0mod._parse_file0(self.f9)
        nums[29 + 510] = 5
        _write(self.f9, "Live", nums)
        self._bump9()
        with contextlib.redirect_stdout(io.StringIO()):
            ms.cmd_quest_init(self.root, 510)
        self.assertEqual(file0mod._parse_file0(self.f9)[1][29 + 510], 0)
        self.assertTrue((self.root / "file9.bak").is_file())

    def test_list_backups_resolves_live_target(self):
        self.assertEqual(
            save_cmds_mod._backup_target(self.root, "file0", None), self.f9)
        # 非 live 槽的旧备份不应出现在列表输出中（目标解析为 file9）
        (self.root / "file0.bak").write_bytes(b"STALE")
        (self.root / "file0.bak.stale").write_bytes(b"STALE")
        with contextlib.redirect_stdout(io.StringIO()):
            file0mod.cmd_file0_set(self.root, "LOVE", "7")
        out = io.StringIO()
        with mock.patch.object(det_paths, "list_backups",
                               wraps=det_paths.list_backups) as spy:
            with contextlib.redirect_stdout(out):
                ms.cmd_list_backups(self.root, "file0")
        text = out.getvalue()
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(spy.call_args.args[0], self.f9)
        self.assertIn("bak", text)
        self.assertNotIn("stale", text)
        self.assertEqual(text.count(" bytes"),
                         len(list(self.root.glob("file9.bak*"))))
        self.assertTrue((self.root / "file0.bak").is_file())

    def test_undo_timestamp_archive_targets_live_slot(self):
        payload = b"Arch\r\n3 \r\n"
        (self.root / "file9.bak.custom").write_bytes(payload)
        with contextlib.redirect_stdout(io.StringIO()):
            ms.cmd_undo(self.root, "file0", backup_ts="custom")
        self.assertEqual(self.f9.read_bytes(), payload)

    def test_file0_newer_writes_file0_not_file9(self):
        os.utime(self.f9, (TS, TS))
        os.utime(self.f0, (TS + 200, TS + 200))
        before9 = self.f9.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            file0mod.cmd_file0_set(self.root, "LOVE", "8")
        self.assertEqual(file0mod._parse_file0(self.f0)[1][0], 8)
        self.assertEqual(self.f9.read_bytes(), before9)

    def test_only_file9_list_find_undo(self):
        self.f0.unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            file0mod.cmd_file0_list(self.root)
            file0mod.cmd_file0_find(self.root, "9")
        text = out.getvalue()
        self.assertIn("玩家: Live", text)
        self.assertIn("[10] = 9", text)
        _write(self.root / "file9.bak", "Old", _nums(3))
        with contextlib.redirect_stdout(io.StringIO()):
            ms.cmd_undo(self.root, "file0")
        self.assertEqual(file0mod._parse_file0(self.f9)[1][0], 3)

    def test_reset_flags_no_slot_still_resets_ini(self):
        self.f0.unlink()
        self.f9.unlink()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ms.cmd_reset_flags(self.root)
        cp = ms._read_ini(self.root / "undertale.ini")
        self.assertEqual(ms.parse_ini_value(cp.get("General", "Kills")), "0")

    def test_no_slot_fail_closed_commands(self):
        self.f0.unlink()
        self.f9.unlink()
        for call in (lambda: ms.cmd_reset_all(self.root),
                     lambda: ms.cmd_quest_init(self.root, 510),
                     lambda: ms.cmd_quest_status(self.root),
                     lambda: ms.cmd_ini_set(self.root, "General", "Love", "20")):
            with self.subTest(call=call):
                with self.assertRaises(dl_errors.NotFoundError):
                    call()

    def test_reset_all_prints_live_slot_name(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ms.cmd_reset_all(self.root)
        self.assertIn("file9 数据", out.getvalue())


class TestBackupIndexFollowup(_Gint):
    def _entries(self):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        for name in ("file0.bak", "file9.bak", "file0.bak.20260101_000000",
                     "file9.bak.20260101_000000", "file0.snap.t", "file9.snap.t",
                     "game.ios.snap.t"):
            (self.root / name).write_bytes(b"x")
        entries, warnings, game_dir = save_cmds_mod._collect_backup_entries(
            self.root, str(game), with_hash=False)
        return {Path(e["path"]).name: e for e in entries}, warnings

    def test_entries_cover_both_slots_and_hints_are_safe(self):
        entries, _ = self._entries()
        live_latest = entries["file9.bak"]["restore"]
        self.assertEqual(live_latest["cmd"], "undo")
        self.assertEqual(live_latest["value"], "file0")
        live_arch = entries["file9.bak.20260101_000000"]["restore"]
        self.assertEqual(live_arch["backup"], "20260101_000000")
        # stale slot backups/snapshots are indexed but get no wrong undo hint
        self.assertIsNone(entries["file0.bak"]["restore"])
        self.assertIn("非 live", entries["file0.bak"]["note"])
        self.assertIsNone(entries["file0.bak.20260101_000000"]["restore"])
        self.assertIn("非 live", entries["file0.snap.t"]["note"])
        self.assertEqual(entries["file9.snap.t"]["restore"]["cmd"],
                         "experiment-restore")
        self.assertEqual(entries["file9.snap.t"]["restore"]["value"], "t")

    def test_backup_prune_covers_file9_archives(self):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        for ts in ("20250101_000000", "20250102_000000", "20250103_000000"):
            (self.root / f"file9.bak.{ts}").write_bytes(b"a")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ms.cmd_backup_prune(self.root, dir_override=str(game),
                                     keep_archives=1, json_out=True)
        self.assertEqual(rc, 0)
        import json
        payload = json.loads(out.getvalue().split("---")[0] if "---" in out.getvalue() else out.getvalue())
        paths = [d["path"] for d in payload["deletions"]]
        self.assertTrue(any("file9.bak." in p for p in paths), paths)
        self.assertEqual(len(paths), 2)

    def _make_non_live_archives(self, count=3, same_content=False):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        archives = []
        for idx in range(count):
            ts = f"2025010{idx + 1}_000000"
            p = self.root / f"file0.bak.{ts}"
            p.write_bytes(b"same" if same_content
                          else f"old-{idx}".encode())
            stamp = 1_600_000_000 + idx * 100
            os.utime(p, (stamp, stamp))
            archives.append((p, ts))
        return game, archives

    def test_backup_prune_non_live_archive_preview_human_and_json(self):
        game, _ = self._make_non_live_archives(3, same_content=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ms.cmd_backup_prune(self.root, dir_override=str(game),
                                     keep_archives=1)
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertEqual(text.count('rm "'), 2)
        self.assertNotIn("slot:", text)
        self.assertNotIn("backup None", text)
        self.assertIn("非 live 槽归档", text)
        self.assertIn("不提供恢复提示", text)
        self.assertNotIn("undo --value", text)

        out_json = io.StringIO()
        with contextlib.redirect_stdout(out_json):
            rc = ms.cmd_backup_prune(self.root, dir_override=str(game),
                                     keep_archives=1, json_out=True)
        payload = json.loads(out_json.getvalue())
        raw = json.dumps(payload, ensure_ascii=False)
        self.assertEqual(rc, 0)
        self.assertNotIn("slot:", raw)
        deletions = payload["deletions"]
        self.assertEqual(len(deletions), 2)
        self.assertEqual({d["backup_ts"] for d in deletions},
                         {"20250101_000000", "20250102_000000"})
        for d in deletions:
            self.assertIsNone(d["key"])
            self.assertEqual(d["slot"], "file0")
            self.assertEqual(d["dir"], str(self.root))
            self.assertIsNotNone(d["backup_ts"])
            self.assertIsNone(d.get("restore_hint"))
        self.assertTrue(payload["duplicate_groups"])
        group = payload["duplicate_groups"][0]
        self.assertEqual(group["key"], "非 live 槽 file0")
        self.assertEqual(group["slot"], "file0")
        self.assertGreater(group["reclaimable_bytes"], 0)

    def test_backup_prune_non_live_archive_commit_manifest_safe(self):
        game, archives = self._make_non_live_archives(3)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ms.cmd_backup_prune(self.root, dir_override=str(game),
                                     keep_archives=1, commit=True)
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertNotIn("slot:", text)
        self.assertNotIn("backup None", text)
        self.assertIn("非 live 槽归档", text)
        self.assertIn("不提供恢复提示", text)
        self.assertNotIn("undo --value", text)
        self.assertFalse(archives[0][0].exists())
        self.assertFalse(archives[1][0].exists())
        self.assertTrue(archives[2][0].exists())
        manifest_path = next(
            (self.root / ".deterline" / "pruned").glob("*/manifest.json"))
        manifest_text = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)
        self.assertNotIn("slot:", manifest_text)
        self.assertEqual(len(manifest["entries"]), 2)
        self.assertEqual({e["backup_ts"] for e in manifest["entries"]},
                         {"20250101_000000", "20250102_000000"})
        for entry in manifest["entries"]:
            self.assertIsNone(entry["undo_key"])
            self.assertEqual(entry["slot"], "file0")
            self.assertIsNotNone(entry["backup_ts"])
            self.assertTrue(Path(entry["moved_to"]).is_file())

    def test_backup_prune_live_and_non_live_not_grouped_together(self):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        # live=file9 的归档 undo key 是 "file0"；非 live file0 归档无 restore。
        # 两组必须分开计窗口（若混组，keep=1 会连 live 归档也建议删除）。
        live_new = self.root / "file9.bak.20250102_000000"
        live_old = self.root / "file9.bak.20250101_000000"
        non_new = self.root / "file0.bak.20250104_000000"
        non_old = self.root / "file0.bak.20250103_000000"
        for path, stamp in ((live_old, 1_600_000_000),
                            (live_new, 1_600_000_100),
                            (non_old, 1_600_000_200),
                            (non_new, 1_600_000_300)):
            path.write_bytes(path.name.encode())
            os.utime(path, (stamp, stamp))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ms.cmd_backup_prune(self.root, dir_override=str(game),
                                     keep_archives=1, json_out=True)
        self.assertEqual(rc, 0)
        raw = out.getvalue()
        self.assertNotIn("slot:", raw)
        payload = json.loads(raw)
        deletions = payload["deletions"]
        self.assertEqual(len(deletions), 2)
        live_rows = [d for d in deletions if d["key"] == "file0"]
        non_rows = [d for d in deletions if d["key"] is None]
        self.assertEqual(len(live_rows), 1)
        self.assertEqual(len(non_rows), 1)
        self.assertEqual(Path(live_rows[0]["path"]).name,
                         "file9.bak.20250101_000000")
        self.assertEqual(live_rows[0]["backup_ts"], "20250101_000000")
        self.assertEqual(Path(non_rows[0]["path"]).name,
                         "file0.bak.20250103_000000")
        self.assertEqual(non_rows[0]["slot"], "file0")
        self.assertEqual(non_rows[0]["backup_ts"], "20250103_000000")
        self.assertTrue(live_new.is_file())
        self.assertTrue(non_new.is_file())

    def test_backup_index_no_slot_notes_safe(self):
        self.f0.unlink()
        self.f9.unlink()
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        for name in ("file0.bak", "file9.bak",
                     "file0.bak.20260101_000000",
                     "file9.bak.20260101_000000",
                     "file0.snap.t", "file9.snap.t",
                     "game.ios.snap.t"):
            (self.root / name).write_bytes(b"x")
        entries, _, _ = save_cmds_mod._collect_backup_entries(
            self.root, str(game), with_hash=False)
        by_name = {Path(e["path"]).name: e for e in entries}
        for name in ("file0.bak", "file9.bak",
                     "file0.bak.20260101_000000",
                     "file9.bak.20260101_000000",
                     "file0.snap.t", "file9.snap.t"):
            entry = by_name[name]
            self.assertIsNone(entry["restore"], name)
            note = entry.get("note", "")
            self.assertIn("无 live 槽", note, name)
            self.assertIn("不提供恢复提示", note, name)
            self.assertNotIn("当前 live", note, name)
            self.assertNotIn("live=file0", note, name)


class TestExperimentPriority(_Gint):
    def test_dual_snapshot_prefers_live_named(self):
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        (self.root / "game.ios.snap.dual").write_bytes(b"G")
        _write(self.root / "file0.snap.dual", "Snap0", _nums(11))
        _write(self.root / "file9.snap.dual", "Snap9", _nums(44))
        before0 = self.f0.read_bytes()
        with mock.patch.dict(os.environ, {"DETERLINE_GAME_FILE": str(game)}):
            with contextlib.redirect_stdout(io.StringIO()):
                ms.cmd_experiment_restore(self.root, "dual")
        self.assertEqual(file0mod._parse_file0(self.f9)[1][0], 44)
        self.assertEqual(self.f0.read_bytes(), before0,
                         "恢复 file9 时非目标槽 file0 必须不变")
        # flip live to file0: its same-name snapshot wins now
        os.utime(self.f9, (TS, TS))
        os.utime(self.f0, (TS + 200, TS + 200))
        before9 = self.f9.read_bytes()
        with mock.patch.dict(os.environ, {"DETERLINE_GAME_FILE": str(game)}):
            with contextlib.redirect_stdout(io.StringIO()):
                ms.cmd_experiment_restore(self.root, "dual")
        self.assertEqual(file0mod._parse_file0(self.f0)[1][0], 11)
        self.assertEqual(self.f9.read_bytes(), before9,
                         "恢复 file0 时非目标槽 file9 必须不变")

    def test_no_slot_restore_fail_closed_and_cli_exit(self):
        self.f0.unlink()
        self.f9.unlink()
        game = self.root / "game.ios"
        game.write_bytes(b"FAKE")
        (self.root / "game.ios.snap.noslot").write_bytes(b"SNAP")
        _write(self.root / "file9.snap.noslot", "Snap9", _nums(33))
        env = {"DETERLINE_GAME_FILE": str(game)}
        with mock.patch.dict(os.environ, env):
            with self.assertRaises(dl_errors.ValidationError):
                with contextlib.redirect_stdout(io.StringIO()):
                    ms.cmd_experiment_restore(self.root, "noslot")
        self.assertFalse(self.f0.exists(), "无槽位 fail-closed 不得创建 file0")
        self.assertFalse(self.f9.exists())
        self.assertEqual(game.read_bytes(), b"FAKE")
        # CLI 路径同样非零退出，且不创建 file0
        import deterline.cli as deterline_cli
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), \
             mock.patch.object(sys, "argv",
                                ["modify_save.py", "--action",
                                 "experiment-restore", "--value", "noslot",
                                 "--dir", str(self.root)]), \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                deterline_cli.main()
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("无 live 存档槽", err.getvalue())
        self.assertFalse(self.f0.exists())
        self.assertFalse(self.f9.exists())
        self.assertEqual(game.read_bytes(), b"FAKE")


class TestSmokeLiveSlot(unittest.TestCase):
    """smoke-test must back up/restore the live slot, not the stale other slot."""

    def _run_rehearsal(self, live_name):
        save_dir = Path(tempfile.mkdtemp(prefix="dl17_smoke_"))
        self.addCleanup(shutil.rmtree, str(save_dir), ignore_errors=True)
        game = save_dir / "game.ios"
        game.write_bytes(b"FAKE")
        _write(save_dir / "file0", "Old", _nums(1))
        _write(save_dir / "file9", "Live", _nums(9))
        (save_dir / "undertale.ini").write_text(
            "[General]\nLove=1\nRoom=4\n", encoding="utf-8")
        if live_name == "file9":
            os.utime(save_dir / "file0", (TS - 100, TS - 100))
            os.utime(save_dir / "file9", (TS, TS))
        else:
            os.utime(save_dir / "file9", (TS - 100, TS - 100))
            os.utime(save_dir / "file0", (TS, TS))
        before = {
            name: (save_dir / name).read_bytes()
            for name in ("file0", "file9", "undertale.ini")
        }
        from deterline.cmds import verify as verify_mod
        import test_utmt_spine as tus
        # Spy on inifile.cmd_ini_set: writes through the real function.
        called = []
        seen = []
        orig_ini_set = verify_mod.inifile.cmd_ini_set

        def _ini_spy(d, *a, **k):
            d_path = Path(d)
            called.append((d_path, a, k))
            seen.append({
                "dir": d_path,
                "file0": ((d_path / "file0").read_bytes()
                          if (d_path / "file0").is_file() else None),
                "file9": ((d_path / "file9").read_bytes()
                          if (d_path / "file9").is_file() else None),
            })
            return orig_ini_set(d, *a, **k)

        buf = io.StringIO()
        with mock.patch.object(verify_mod, "_check_launch_path",
                               return_value=(False, "rehearsal")), \
             mock.patch.object(verify_mod.utmt, "game_edit",
                               side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(verify_mod.dialogue, "cmd_textdata_add"), \
             mock.patch.object(verify_mod.room, "_spawn_obj_internal", return_value=1), \
             mock.patch.object(verify_mod.npc, "_query_npc_target",
                               return_value={"step_code": "", "native": False,
                                             "alarm_code": None, "obj": "obj_x"}), \
             mock.patch.object(verify_mod.code, "_append_to_code"), \
             mock.patch.object(verify_mod.code, "cmd_create_script"), \
             mock.patch.object(verify_mod.utmt, "_room_id_by_name", return_value="31"), \
             mock.patch.object(verify_mod.inifile, "cmd_ini_set", side_effect=_ini_spy), \
             mock.patch.object(verify_mod, "_sp", tus._FakeSp(self)), \
             mock.patch.object(verify_mod, "time", tus._FakeClock()):
            with contextlib.redirect_stdout(buf):
                res = ms.cmd_smoke_test(game, save_dir)
        text = buf.getvalue()
        self.assertIn("SMOKE_RESULT:", text)
        self.assertEqual(res.restored, "ok", text)
        self.assertTrue(called, "ini set path must run in rehearsal")
        rehearsal_rows = [row for row in seen if row["dir"] != save_dir]
        self.assertTrue(rehearsal_rows,
                        "one ini set call must target rehearsal dir")
        rehearsal = rehearsal_rows[0]
        if live_name == "file9":
            self.assertIsNone(rehearsal["file0"],
                              "non-live file0 must not be copied to rehearsal")
            self.assertEqual(rehearsal["file9"], before["file9"],
                             "rehearsal slot must contain file9 bytes")
        else:
            self.assertEqual(rehearsal["file0"], before["file0"],
                             "rehearsal slot must contain file0 bytes")
            self.assertIsNone(rehearsal["file9"],
                              "non-live file9 must not be copied to rehearsal")
        self.assertIn(live_name, text)
        for name, original in before.items():
            self.assertEqual((save_dir / name).read_bytes(), original,
                             f"source {name} must stay unchanged")
        self.assertFalse(rehearsal["dir"].exists(),
                         "rehearsal dir must be cleaned up")
        leftovers = sorted(p.name for p in save_dir.glob("*.snap.smoke_*"))
        self.assertEqual(leftovers, [])
        return text

    def test_rehearsal_backup_and_restore_use_file9(self):
        self._run_rehearsal("file9")

    def test_rehearsal_uses_file0_when_file0_is_newer(self):
        self._run_rehearsal("file0")
