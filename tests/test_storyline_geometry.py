"""房间几何/可走性测试（17 号 B01；2026-11-28 实机门不可达回归）。

纯几何（无 UTMT）：固体 bbox → 格图 BFS → 门/NPC 触发圈可达性。
命令层：mock 计划与几何探针，核对 exit code 与 JSON findings。
"""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import modify_save as ms  # noqa: E402,F401
from deterline.storyline import geometry  # noqa: E402
from deterline.storyline.commands import cmd_storyline_geometry  # noqa: E402


def _wall(x, y, w=20, h=200, ox=10, oy=100):
    return geometry.Instance("obj_solidlong", x, y, w, h, ox, oy)


class TestAnalyzeGeometry(unittest.TestCase):

    def test_reachable_door_in_open_floor(self):
        # 320x240 房间，左右墙；门在中间空地
        insts = [_wall(20, 120), _wall(300, 120)]
        t = geometry.Target("door", "d1", 150, 120, 80)
        res = geometry.analyze_geometry((320, 240), insts, [t],
                                        extra_starts=[(150, 200)])
        self.assertEqual(res["targets"][0]["status"], "reachable")

    def test_door_in_wall_unreachable(self):
        # 实机窗口同形：门 (300,120) 在右墙外侧，玩家最多到 ~240
        # 墙须挡满全高（否则可绕过）
        insts = [_wall(20, 120),
                 _wall(240, 240, w=20, h=480, ox=10, oy=240)]
        t = geometry.Target("door", "d1", 300, 120, 80)
        res = geometry.analyze_geometry((320, 480), insts, [t],
                                        extra_starts=[(150, 245)])
        self.assertEqual(res["targets"][0]["status"], "unreachable")
        self.assertIsNone(res["targets"][0]["nearest_reachable_px"])

    def test_door_on_solid_reported(self):
        insts = [_wall(150, 120, 40, 40, 20, 20)]
        t = geometry.Target("door", "d1", 150, 120, 80)
        res = geometry.analyze_geometry((320, 240), insts, [t],
                                        extra_starts=[(150, 220)])
        self.assertEqual(res["targets"][0]["status"], "on_solid")

    def test_no_solids_unmodeled(self):
        t = geometry.Target("npc", "n1", 150, 120, 60)
        res = geometry.analyze_geometry((320, 240), [], [t],
                                        extra_starts=[(150, 200)])
        self.assertIn("无 obj_solid", res["unmodeled_reason"])
        self.assertEqual(res["targets"][0]["status"], "unmodeled")

    def test_no_start_unmodeled(self):
        insts = [_wall(20, 120)]
        t = geometry.Target("npc", "n1", 150, 120, 60)
        res = geometry.analyze_geometry((320, 240), insts, [t])
        self.assertIn("无可用", res["unmodeled_reason"])

    def test_solid_detection(self):
        self.assertTrue(geometry.is_solid("obj_solidlong"))
        self.assertTrue(geometry.is_solid("obj_sdl"))
        self.assertTrue(geometry.is_solid("obj_sdr"))
        self.assertFalse(geometry.is_solid("obj_mainchara"))


class TestGeometryCommand(unittest.TestCase):

    def _run(self, plan, geo, json_out=True):
        buf = io.StringIO()
        with mock.patch("deterline.storyline.load_definition",
                        return_value={"_version": "v2", "patch_id": "p"}):
            with mock.patch("deterline.storyline.build_plan",
                            return_value=plan):
                with mock.patch("deterline.storyline._room_geometry",
                                return_value=geo):
                    with contextlib.redirect_stdout(buf), \
                            contextlib.redirect_stderr(io.StringIO()):
                        rc = cmd_storyline_geometry(
                            Path("/tmp/ghost.ios"), "x.yaml", json_out)
        return rc, buf.getvalue()

    def _plan(self):
        return {
            "patch_id": "p", "game_sha256": "0" * 64,
            "rooms": {"start": {"name": "room_ruins1", "idx": 6}},
            "doors": {
                "d0": {"from": {"idx": 7}, "to": {"idx": 6},
                       "x": 40, "y": 120, "spawn_x": 60, "spawn_y": 120},
                "d1": {"from": {"idx": 6}, "to": {"idx": 7},
                       "x": 300, "y": 120,
                       "spawn_x": 40, "spawn_y": 120},
            },
            "npcs": {},
        }

    def test_unreachable_door_exit_1(self):
        geo = {"size": (320, 480), "instances": [
            {"object": "obj_solidlong", "x": 240, "y": 240, "w": 20,
             "h": 480, "ox": 10, "oy": 240, "sx": 1.0, "sy": 1.0}]}
        rc, out = self._run(self._plan(), geo)
        self.assertEqual(rc, 1)
        rep = json.loads(out)
        self.assertEqual(rep["schema"], "deterline.storyline-geometry/v1")
        self.assertTrue(rep["findings"])

    def test_reachable_door_exit_0(self):
        geo = {"size": (320, 480), "instances": [
            {"object": "obj_solidlong", "x": 20, "y": 120, "w": 20,
             "h": 200, "ox": 10, "oy": 100, "sx": 1.0, "sy": 1.0}]}
        # 门在 300,120，右墙只有左侧；从 spawn (40,120) 可走过去
        rc, out = self._run(self._plan(), geo)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["findings"], [])


if __name__ == "__main__":
    unittest.main()
