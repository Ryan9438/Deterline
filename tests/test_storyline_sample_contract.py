"""样例可玩性回归钉（2026-11-28 实机窗口 R-41）。

B 席复核 M07/M11/M12b/M12c 存活：门坐标与 once 的样例级修复没有测试钉。
本文件把主样例/告示样例的实机修正固化为合同断言：
- 三 NPC once=true（距离触发 + once=false 软锁，实机复现）；
- 门坐标 = 实机可走修正值（原 300/20,120 在墙内不可达）；
- requester 距存档星 ≥100（原 (100,200) 距星 50 堵塞存档交互）；
- 门与双向出生点间距（防落地互触）。
"""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import modify_save as ms  # noqa: E402,F401
from deterline.storyline import load_definition  # noqa: E402

MAIN = REPO / "samples" / "zhi_x" / "defn_v2_main.yaml"
NOTICE = REPO / "samples" / "zhi_x" / "defn_v2_notice.yaml"


class TestMainSamplePins(unittest.TestCase):
    def setUp(self):
        self.d = load_definition(MAIN)

    def test_all_npcs_once(self):
        for nid, spec in self.d["npcs"].items():
            self.assertIs(spec["once"], True, nid)

    def test_requester_away_from_save_star(self):
        r = self.d["npcs"]["requester"]
        self.assertEqual((r["x"], r["y"]), (220, 280))
        # 存档星 room_ruins1 (150,195)：距离 > 触发半径 60 + 余量
        dx, dy = r["x"] - 150, r["y"] - 195
        self.assertGreaterEqual((dx * dx + dy * dy) ** 0.5, 100)

    def test_flag_carrier_pinned(self):
        # A 席 R-41 P3：样例 flag_id 无测试钉（361→498 变异存活）
        from deterline.storyline import projection
        self.assertEqual(self.d["flag_id"], 361)
        self.assertIn(self.d["flag_id"], projection.SESSION_CARRIER_FLAGS)

    def test_door_coordinates_pinned(self):
        doors = self.d["doors"]
        self.assertEqual((doors["to_pickup"]["x"], doors["to_pickup"]["y"]),
                         (150, 420))
        self.assertEqual((doors["back_to_start"]["x"],
                          doors["back_to_start"]["y"]), (60, 120))
        self.assertEqual((doors["to_turn_in"]["x"],
                          doors["to_turn_in"]["y"]), (150, 80))
        self.assertEqual((doors["back_to_pickup"]["x"],
                          doors["back_to_pickup"]["y"]), (150, 80))

    def test_spawns_away_from_doors(self):
        # 回到 room1 的 spawn (150,320) 距 to_pickup (150,420) = 100 > 80
        d = self.d["doors"]
        self.assertEqual((d["back_to_start"]["spawn_x"],
                          d["back_to_start"]["spawn_y"]), (150, 320))
        self.assertEqual((d["to_pickup"]["spawn_x"],
                          d["to_pickup"]["spawn_y"]), (150, 190))


class TestNoticeSamplePins(unittest.TestCase):
    def test_notice_once(self):
        d = load_definition(NOTICE)
        self.assertIs(d["npcs"]["notice"]["once"], True)


if __name__ == "__main__":
    unittest.main()
