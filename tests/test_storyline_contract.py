"""作者合同自描述测试（17 号 A03.31/A03.40）。"""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import modify_save as ms  # noqa: E402,F401
from deterline.storyline import _read_definition_v2  # noqa: E402
from deterline.storyline.commands import cmd_storyline_contract  # noqa: E402


class TestContractCommand(unittest.TestCase):

    def _run(self, json_out: bool) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_storyline_contract(json_out=json_out)
        self.assertEqual(rc, 0)
        return buf.getvalue()

    def test_json_shape(self):
        data = json.loads(self._run(True))
        self.assertEqual(data["schema"], "deterline.storyline-contract/v1")
        v = data["v2"]
        self.assertEqual(v["flag_range"], [0, 512])
        self.assertEqual(v["session_carriers"], [361, 362])
        self.assertIn("states", v["top_fields"])
        self.assertIn("enter", v["state_fields"])
        self.assertEqual(v["prompt_max_lines"], 3)
        self.assertEqual(v["code_range"], [0, 999])

    def test_minimal_example_is_valid(self):
        data = json.loads(self._run(True))
        defn = _read_definition_v2(data["examples"]["minimal_v2"])
        self.assertEqual(defn["patch_id"], "my_patch")
        self.assertEqual(list(defn["npcs"]), ["n1"])

    def test_human_mentions_contract(self):
        out = self._run(False)
        self.assertIn("storyline-contract", out)
        self.assertIn("flag 范围: [0, 512]", out)
        self.assertIn("session 载体: [361, 362]", out)


if __name__ == "__main__":
    unittest.main()
