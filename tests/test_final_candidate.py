"""F04 本地候选清单与交接文档校验（纯本地只读，无网络/子进程/写盘）。

核对 `samples/final/manifest.json` 与当前仓库（版本/计数/关键文件 sha256/样例库存），
并检查 `CANDIDATE.md`、`samples/final/README.md` 的交接覆盖与隐私/路径卫生。
"""

import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import authoring, errors  # noqa: E402

MANIFEST_PATH = REPO / "samples" / "final" / "manifest.json"
CANDIDATE = REPO / "CANDIDATE.md"
FINAL_README = REPO / "samples" / "final" / "README.md"
AUTHORING_DIR = REPO / "samples" / "authoring"

BASELINE_MD5 = "fc049850856dea4ef1427bbf5653fc47"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
FORBIDDEN_MACHINE = (
    "/Users/ryan", "/home/ryan", "C:\\Users\\ryan",
    "Desktop/UT", "cd \"/",
)


def _load_manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FinalCandidateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = _load_manifest()
        cls.candidate = CANDIDATE.read_text(encoding="utf-8")
        cls.final_readme = FINAL_README.read_text(encoding="utf-8")
        cls.commands = json.loads(
            (REPO / "scripts" / "commands.json").read_text(encoding="utf-8"))

    def test_manifest_identity_counts_and_versions(self):
        m = self.manifest
        self.assertEqual(m["schema"], "deterline.candidate-manifest/v1")
        self.assertEqual(m["name"],
                         "Deterline 17 号本地候选（D04 创作流转收口）")
        self.assertEqual(m["version"], "2.6.0-rc6")
        self.assertEqual(m["base_commit"],
                         "21ef1b1334458f7c1de67e7ae4eaaec162904439")
        self.assertEqual(m["baseline"]["game_ios_md5"], BASELINE_MD5)
        self.assertRegex(_sha256(REPO / "CANDIDATE.md"), HEX64_RE)
        self.assertEqual(
            m["action_count"], len(self.commands["commands"]))
        self.assertEqual(m["action_count"], 104)
        self.assertIn("authoring",
                      [c["action"] for c in self.commands["commands"]])
        desc = authoring.describe()
        self.assertEqual(m["authoring"]["schema"], authoring.REQUEST_SCHEMA)
        self.assertEqual(m["authoring"]["modules"], list(authoring.MODULES))
        self.assertEqual(m["authoring"]["counts"], desc["counts"])
        self.assertEqual(m["authoring"]["total_ops"], desc["total_ops"])
        self.assertEqual(m["authoring"]["total_ops"], 50)
        self.assertEqual(m["tests"]["python_total"], 1257)
        self.assertEqual(m["tests"]["python_repo_skipped"], 6)
        self.assertEqual(m["tests"]["python_clean_archive_skipped"], 9)
        self.assertEqual(
            m["tests"]["python_clean_archive_with_vendor_skipped"], 6)
        self.assertEqual(m["tests"]["d04_python"], 199)
        self.assertEqual(m["tests"]["final_candidate_python"], 4)
        self.assertEqual(m["tests"]["node"],
                         {"authoring": 14, "workbench": 16, "visual": 20})
        # 错误模块导入路径仍可用且不依赖真实文件
        with self.assertRaises(errors.ValidationError):
            authoring.handle_request({
                "schema": authoring.REQUEST_SCHEMA,
                "module": "project", "op": "no_such_op"})

    def test_required_files_hashes_and_manifest_consistency(self):
        m = self.manifest
        required = m["required_files"]
        self.assertIsInstance(required, list)
        self.assertEqual(len(required), 11)
        paths = set()
        for entry in required:
            rel = entry["path"]
            self.assertIsInstance(rel, str)
            self.assertNotIn("..", rel)
            self.assertNotIn("\\", rel)
            self.assertNotIn(rel, paths)
            paths.add(rel)
            target = REPO / rel
            self.assertTrue(target.is_file(), f"缺少候选文件 {rel}")
            self.assertRegex(entry["sha256"], HEX64_RE)
            self.assertEqual(
                _sha256(target), entry["sha256"],
                f"{rel} 的 sha256 与 manifest 不一致")
            self.assertEqual(
                target.stat().st_size, entry["bytes"],
                f"{rel} 的 bytes 与 manifest 不一致")
        for rel in ("CANDIDATE.md", "samples/final/README.md",
                    "tests/test_final_candidate.py",
                    "scripts/commands.json",
                    "samples/authoring/README.md"):
            self.assertIn(rel, paths, f"manifest 未登记关键文件 {rel}")
        # 样例库存与 manifest 一致
        req_dir = AUTHORING_DIR / "requests"
        invalid_dir = AUTHORING_DIR / "requests_invalid"
        self.assertEqual(
            len(list(req_dir.glob("*.json"))),
            m["samples"]["authoring_valid_requests"])
        self.assertEqual(m["samples"]["authoring_valid_requests"], 16)
        self.assertEqual(
            len(list(invalid_dir.glob("*.json"))),
            m["samples"]["authoring_invalid_requests"])
        self.assertEqual(m["samples"]["authoring_invalid_requests"], 5)
        self.assertTrue((REPO / "CANDIDATE.md").is_file())
        self.assertTrue((REPO / "samples" / "final" / "README.md").is_file())

    def test_candidate_docs_cover_handoff_sections_and_samples(self):
        for token in (
                "Deterline 本地候选与交接单", "21ef1b1334458f7c1de67e7ae4eaaec162904439",
                "2.6.0-rc6", "104 action", "50 op", "1257", "skipped=9",
                "F04.01", "F04.40", "F04.20", "F04.36", "F04.38", "F04.39",
                "F04.40", "支持矩阵", "升级", "回退", "恢复", "可分享",
                "私有", "前台", "下一次亲自试玩最小清单", "双席", "干净归档",
                "真实浏览器", "未验", "待验", "跳过", "阻塞", "B03", "D03",
                "D04", "E03", "19-17号任务账本.md", "2026-12-20", "0fb8c4f",
                "25-无人工本地复验补充", "export-ignore", "focus-within",
                "samples/final/manifest.json", "tests/test_final_candidate.py"):
            self.assertIn(token, self.candidate,
                          f"CANDIDATE.md 缺少交接要素 {token!r}")
        # F04.01–F04.40 每个包在映射表中有独立行
        for number in range(1, 41):
            package = f"F04.{number:02d}"
            self.assertIn(f"| {package} |", self.candidate,
                          f"CANDIDATE.md 缺少 {package} 映射行")
        # 24 项交付编号在支持矩阵出现
        for delivery in (
                "A01", "A02", "A03", "A04", "B01", "B02", "B03", "B04",
                "C01", "C02", "C03", "C04", "D01", "D02", "D03", "D04",
                "E01", "E02", "E03", "E04", "F01", "F02", "F03", "F04"):
            self.assertIn(f"| {delivery} ", self.candidate,
                          f"CANDIDATE.md 支持矩阵缺少 {delivery}")
        for token in (
                "T1", "T2", "clean", "git -C <repo-root> archive", "UTMT_CLI",
                "prepare.sh", "verify.sh", "undo.sh", "storyline-undo",
                "recovery-scan", "manifest.json", "skipped=9",
                BASELINE_MD5, "1257", "104", "authoring", "2026-12-20",
                "0fb8c4f", "25-无人工本地复验补充", "export-ignore",
                "focus-within"):
            self.assertIn(token, self.final_readme,
                          f"samples/final/README.md 缺少可复制要素 {token!r}")

    def test_final_support_matrix_and_no_private_paths(self):
        m = self.manifest
        self.assertEqual(m["baseline"]["game_ios_md5"], BASELINE_MD5)
        self.assertIn("真实浏览器", m["scope_note"])
        self.assertIn("真实", m["scope_note"])
        self.assertEqual(
            m["support_matrix"]["deliveries"], 24)
        self.assertEqual(m["support_matrix"]["total_packages"], 960)
        self.assertEqual(
            m["support_matrix"]["verified_claim"],
            "本地自动化/真实浏览器自动化 E2E/沙箱证据齐全；人工浏览器/真实游戏内/跨平台游戏侧待验")
        self.assertEqual(m["browser_e2e"]["visual_checks"], 281)
        self.assertEqual(m["browser_e2e"]["authoring_checks"], 342)
        self.assertEqual(m["browser_e2e"]["visual_perf_31_nodes"],
                         {"roundtrip_ms": 177.0, "dom_render_ms": 1.2})
        self.assertIn("24-工作台真实浏览器E2E复验",
                      m["browser_e2e"]["record"])
        sup = m["local_supplements"]
        self.assertEqual(sup["date"], "2026-12-20")
        self.assertEqual(
            m["tests"]["python_clean_archive_skipped_measured_on"],
            "0fb8c4f")
        self.assertEqual(
            m["tests"]["python_clean_archive_with_vendor_skipped_measured_on"],
            "0fb8c4f")
        self.assertEqual(
            sup["clean_archive_no_vendor"],
            {"source_head": "0fb8c4f", "python_tests": 1257,
             "python_skipped": 9, "elapsed_s": 49.911})
        self.assertEqual(
            sup["clean_archive_with_vendor"]["source_head"], "0fb8c4f")
        self.assertEqual(
            sup["clean_archive_with_vendor"]["python_skipped"], 6)
        e03 = sup["e03_real_utmt"]
        self.assertEqual(e03["source_head"], "0fb8c4f")
        self.assertEqual(e03["total_dotnet_calls"], 197)
        self.assertEqual(e03["calls_archived"], 197)
        self.assertEqual(e03["mean_call_ms"], 1441.5)
        self.assertEqual(e03["max_call_ms"], 2402.1)
        self.assertEqual(e03["checks"], 38)
        self.assertEqual(e03["failures"], 0)
        self.assertEqual(
            e03["paper_star_product_md5"],
            "07c9faa223d9f8d7c260b312ad414e86")
        self.assertEqual(
            e03["zhi_x_semantic_sha256"],
            "23ec31ba73937c70cea07b5cba39cd4ebeef15d50e063ebfd6e07cbfbc580aa7")
        self.assertEqual(sup["d04_fs_drill"]["checks"], 48)
        self.assertEqual(sup["d04_fs_drill"]["failures"], 0)
        self.assertEqual(
            sup["d04_fs_drill"]["hash_recheck"]["catalog_png_digest"],
            "42aa67f995a9d1d66b5cc8e52e9b01ec3dcb61845fb3d0e7a5caf3f3a1f70968")
        self.assertEqual(
            sup["d04_fs_drill"]["hash_recheck"]["change_package_sha256"],
            "843b0b4b252e1d921a1d1342ba081e5d878c82add491b00d1c0c8b1f681e65db")
        self.assertEqual(sup["f04_drills"]["install_checks"], 28)
        self.assertEqual(sup["f04_drills"]["install_failures"], 0)
        self.assertTrue(sup["f04_drills"]["install_fake_home_only"])
        self.assertEqual(sup["f04_drills"]["migration_checks"], 22)
        self.assertEqual(sup["f04_drills"]["migration_failures"], 0)
        self.assertFalse(sup["f04_drills"]["migration_fake_home_only"])
        a11y = sup["browser_a11y_perf"]
        self.assertEqual(a11y["checks"], 41)
        self.assertEqual(a11y["failures"], 0)
        self.assertEqual(a11y["render_range_ms"], {"min": 1.1, "max": 2.7})
        axz = sup["ax_zoom_recheck"]
        self.assertEqual(axz["checks"], 18)
        self.assertEqual(axz["failures"], 0)
        self.assertEqual(axz["ax_focusable"], 155)
        self.assertEqual(axz["ax_focusable_unnamed"], 0)
        self.assertEqual(axz["pre_named"], "6/6")
        self.assertEqual(axz["prefix_repro_commit"], "023c6c7")
        self.assertEqual(axz["prefix_repro_checks"], 2)
        self.assertEqual(axz["prefix_repro_failures"], 0)
        self.assertIn("25-无人工本地复验补充", sup["record"])
        self.assertIn("25-无人工本地复验补充", m["candidate_note"])
        self.assertIn("2026-12-20", m["scope_note"])
        self.assertIn("local_supplements_review", m["review"])
        expected_fixes = [
            "`role=\"group\"` + `aria-labelledby`",
            "`label.file-button`",
            "`.file-button:focus-within`",
            "`role` 由无效 `listitem` 改 `button`",
            "`export-ignore`",
        ]
        self.assertEqual(sup["a11y_fixes"], expected_fixes)
        for fix in sup["a11y_fixes"]:
            self.assertIn(fix, self.candidate)
        self.assertIn("AUDIT_2026-11-07/", m["private_excluded"])
        gitattributes = (REPO / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("AUDIT_2026-11-07/** export-ignore", gitattributes)
        self.assertIn(
            "AUDIT_2026-11-07/C3b-游戏内验证报告.md -export-ignore",
            gitattributes)
        # 文档/清单不得含本机用户名或绝对路径；私有数据不入可分享清单
        for label, text in (("CANDIDATE.md", self.candidate),
                            ("samples/final/README.md", self.final_readme),
                            ("manifest.json", MANIFEST_PATH.read_text(
                                encoding="utf-8"))):
            for marker in FORBIDDEN_MACHINE:
                self.assertNotIn(
                    marker, text,
                    f"{label} 泄漏本机路径/用户名 {marker!r}")
        share = m["shareable"]
        private = m["private_excluded"]
        self.assertIn("LICENSE", share["license"])
        self.assertTrue(any("samples/authoring" in item
                            for item in share["original_synthetic"]))
        for item in ("game.ios", "file0", "undertale.ini",
                     "assets/fonts/vendor/", ".deterline/"):
            self.assertIn(item, private)
        manifests_text = json.dumps(m, ensure_ascii=False)
        self.assertNotIn("/Users/", manifests_text)
        self.assertNotIn("steamapps", manifests_text.lower())
        self.assertNotIn("file://", manifests_text)


if __name__ == "__main__":
    unittest.main()
