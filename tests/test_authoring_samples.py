"""D04 创作流转样例库与验证清单测试（只读、纯离线、进程内）。

只读取 `samples/authoring/requests/*.json`、`samples/authoring/requests_invalid/*.json`、
`README.md` 与 `checklist.md`，在进程内调用 `deterline.authoring.handle_request`；
临时文件仅在 `tempfile.TemporaryDirectory` 中用 `Path.write_text` 生成合成 JSON，
用于 CLI 冒烟；HTTP 冒烟只连接本机 127.0.0.1 临时端口。不启动子进程、不使用
urllib/subprocess、不读写真实 Steam/存档/game.ios/UTMT。
"""

import contextlib
import copy
import hashlib
import http.client
import io
import json
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import assets, authoring, errors  # noqa: E402

AUTHORING_DIR = REPO / "samples" / "authoring"
REQUESTS_DIR = AUTHORING_DIR / "requests"
INVALID_DIR = AUTHORING_DIR / "requests_invalid"

PNG_1X1 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNwAAIA"
    "AoUBAVTCeF4AAAAASUVORK5CYII=")
PNG_2X2 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAADklEQVR4nGNwAAMG"
    "CAUAFQ4DAdSUe+sAAAAASUVORK5CYII=")

EXPECTED_REQUESTS = {
    "project_merge.json",
    "project_diff_package.json",
    "project_three_inputs.json",
    "project_roundtrip.json",
    "localization_export_table.json",
    "localization_import_merge.json",
    "localization_merge_translation.json",
    "localization_layout_marker.json",
    "localization_marker_check.json",
    "localization_roundtrip.json",
    "localization_fallback_preview.json",
    "assets_catalog_png.json",
    "assets_png_check.json",
    "assets_export_used.json",
    "assets_change_package.json",
    "assets_rebuild_package.json",
}
EXPECTED_INVALID = {
    "invalid_schema.json",
    "invalid_op.json",
    "invalid_module.json",
    "unsafe_project_path.json",
    "invalid_nan.json",
}
EXPECTED_MODULE_OPS = {
    "project": "merge",
    "localization": "export_table",
    "assets": "catalog_validate",
}
FORBIDDEN_TEXT = (
    "/Users/",
    "/home/",
    "C:\\",
    "\\\\Users\\\\",
    "Desktop",
    "file://",
    "/Applications/Steam",
    "/Applications/",
)
CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load(path: Path):
    return json.loads(_read_text(path))


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _dispatch(request):
    return authoring.handle_request(copy.deepcopy(request))


def _sample(name):
    return _dispatch(_load(REQUESTS_DIR / name))


class AuthoringSamplesTest(unittest.TestCase):
    maxDiff = None

    # -- 样例文件级校验 ---------------------------------------------------

    def test_expected_sample_files_exist_and_are_utf8_json(self):
        requests = {p.name for p in REQUESTS_DIR.glob("*.json")}
        invalid = {p.name for p in INVALID_DIR.glob("*.json")}
        self.assertTrue(
            EXPECTED_REQUESTS <= requests,
            f"samples/authoring/requests 缺少样例: "
            f"{sorted(EXPECTED_REQUESTS - requests)}")
        self.assertTrue(
            EXPECTED_INVALID <= invalid,
            f"samples/authoring/requests_invalid 缺少失败样例: "
            f"{sorted(EXPECTED_INVALID - invalid)}")
        self.assertGreaterEqual(len(EXPECTED_REQUESTS), 9)
        self.assertTrue((AUTHORING_DIR / "README.md").is_file(),
                        "缺少 samples/authoring/README.md")
        self.assertTrue((AUTHORING_DIR / "checklist.md").is_file(),
                        "缺少 samples/authoring/checklist.md")
        desc = authoring.describe()
        self.assertEqual(desc["counts"],
                         {"project": 16, "localization": 17, "assets": 17})
        self.assertEqual(desc["total_ops"], 50)
        ops_by_module = desc["ops"]
        for path in sorted(REQUESTS_DIR.glob("*.json")):
            obj = _load(path)
            self.assertIsInstance(obj, dict,
                                  f"{path.name} 顶层必须是 JSON 对象")
            self.assertEqual(obj.get("schema"), authoring.REQUEST_SCHEMA,
                             f"{path.name} 的 schema 必须为 "
                             f"{authoring.REQUEST_SCHEMA}")
            module = obj.get("module")
            self.assertIn(module, authoring.MODULES,
                          f"{path.name} 的 module {module!r} 非法")
            self.assertIn(obj.get("op"), ops_by_module[module],
                          f"{path.name} 的 op {obj.get('op')!r} 不在 "
                          f"{module} op 列表")
            self.assertLess(len(_canonical(obj).encode("utf-8")), 200000,
                            f"{path.name} 过大，疑似嵌入真实数据")
        for path in sorted(INVALID_DIR.glob("*.json")):
            raw = _read_text(path)
            self.assertIsInstance(json.loads(raw), dict,
                                  f"{path.name} 顶层必须是 JSON 对象")

    def test_no_paths_secrets_or_binary_leaks_in_samples(self):
        for path in (sorted(REQUESTS_DIR.glob("*.json"))
                     + sorted(INVALID_DIR.glob("*.json"))):
            raw = _read_text(path)
            for marker in FORBIDDEN_TEXT:
                self.assertNotIn(
                    marker, raw,
                    f"{path.name} 出现疑似本机路径/敏感标记 {marker!r}")
            self.assertNotIn("\x00", raw, f"{path.name} 含 NUL 字节")
            self.assertNotIn("steamapps", raw.lower(),
                             f"{path.name} 不应引用真实 Steam 路径")
            self.assertLess(len(raw.encode("utf-8")), 200000,
                            f"{path.name} 文件过大")

    def test_docs_do_not_leak_machine_paths(self):
        docs = (AUTHORING_DIR / "README.md", AUTHORING_DIR / "checklist.md")
        forbidden_machine = (
            "/Users/ryan", "/home/ryan", "C:\\Users\\ryan",
            "Desktop/UT", "cd \"/",
        )
        for path in docs:
            raw = _read_text(path)
            self.assertGreater(len(raw), 1000, f"{path.name} 文档过短")
            for marker in forbidden_machine:
                self.assertNotIn(
                    marker, raw,
                    f"{path.name} 出现本机用户名或绝对路径 {marker!r}")
            self.assertNotIn("steamapps", raw.lower(),
                             f"{path.name} 不应引用真实 Steam 路径")

    # -- 通用外壳与确定性 -----------------------------------------------

    def test_all_requests_succeed_deterministic_and_unmutated(self):
        for path in sorted(REQUESTS_DIR.glob("*.json")):
            request = _load(path)
            original = copy.deepcopy(request)
            first = authoring.handle_request(request)
            self.assertEqual(request, original,
                             f"{path.name}: handle_request 不应修改请求对象")
            self.assertIs(first.get("ok"), True,
                          f"{path.name}: 结果 ok 必须为 true")
            self.assertEqual(first.get("module"), request["module"],
                             f"{path.name}: 结果应回显 module")
            self.assertEqual(first.get("op"), request["op"],
                             f"{path.name}: 结果应回显 op")
            schema = first.get("schema")
            self.assertIsInstance(schema, str,
                                  f"{path.name}: 缺少字符串 schema")
            self.assertTrue(schema.startswith("deterline."),
                            f"{path.name}: schema 应以 deterline. 开头")
            second = authoring.handle_request(_load(path))
            self.assertEqual(_canonical(first), _canonical(second),
                             f"{path.name}: 两次运行 canonical 输出应相同")
            dumped = _canonical(first)
            for marker in FORBIDDEN_TEXT:
                self.assertNotIn(
                    marker, dumped,
                    f"{path.name}: 输出含本机路径/敏感标记 {marker!r}")
            self.assertNotRegex(dumped, r"\b(NaN|Infinity|-Infinity)\b",
                                f"{path.name}: 输出含非有限数值")

    def test_three_modules_have_representative_coverage(self):
        covered = {}
        for path in sorted(REQUESTS_DIR.glob("*.json")):
            req = _load(path)
            covered.setdefault(req["module"], set()).add(req["op"])
        for module, op in EXPECTED_MODULE_OPS.items():
            self.assertIn(op, covered.get(module, set()),
                          f"{module} 缺少代表 op 样例 {op}")
        self.assertGreaterEqual(len(covered["project"]), 4)
        self.assertGreaterEqual(len(covered["localization"]), 5)
        self.assertGreaterEqual(len(covered["assets"]), 4)

    # -- project ---------------------------------------------------------

    def test_project_merge_sample(self):
        result = _sample("project_merge.json")
        self.assertEqual(result["schema"], "deterline.author-project-merge/v1")
        self.assertEqual(result["patch_id"], "det_authoring_sample")
        self.assertEqual(result["chapters"], ["welcome", "archive"])
        self.assertEqual(result["summary"], {
            "chapters": 2, "rooms": 3, "npcs": 2, "doors": 1, "states": 2,
            "order": 3, "text_languages": 1, "actions": 0,
        })
        self.assertEqual(
            result["defn_sha256"],
            "b93bcf83a5442a2a03036b0acd7bf3d0e8ef98f81d28bbaaf386deb6ee084c19")
        self.assertEqual(
            result["snapshot_sha256"],
            "022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24")
        self.assertEqual(result["equivalent_to"], {
            "checked": False, "equal": None, "differences": [],
        })
        self.assertIsNone(result["equivalent"])
        self.assertEqual(len(result["refs"]), 20)
        self.assertIn("room_sample_plaza", result["merged_defn_text"])
        self.assertIn("room_sample_reading", result["merged_defn_text"])
        self.assertIn("obj_sample_marker", result["merged_defn_text"])

    def test_project_diff_package_sample(self):
        result = _sample("project_diff_package.json")
        self.assertEqual(result["schema"], "deterline.author-diff/v1")
        self.assertEqual(result["mode"], "project->project")
        self.assertEqual(result["summary"]["chapters_renamed"], 1)
        self.assertEqual(result["summary"]["chapters_modified"], 1)
        self.assertEqual(result["summary"]["nodes_modified"], 1)
        self.assertEqual(result["summary"]["texts_changed"], 2)
        self.assertEqual([item["from"] for item in result["chapters"]["renamed"]],
                         ["archive"])
        self.assertEqual([item["to"] for item in result["chapters"]["renamed"]],
                         ["library"])
        self.assertEqual(result["nodes"]["npcs"]["modified"], ["greeter"])
        self.assertEqual(
            {item["key"] for item in result["texts"]["changed"]},
            {"npcs.greeter.prompt", "texts.en.npcs.greeter.prompt"})
        package = result["change_package"]
        self.assertEqual(package["schema"],
                         "deterline.author-change-package/v1")
        self.assertEqual(package["base_sha256"],
                         "022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24")
        self.assertEqual(
            package["defn_sha256"],
            "a72d47fb2602689ec2b443e642aac9915c8c475f7dd9cc34ecaae747f4fed8b4")
        self.assertEqual(
            package["package_sha256"],
            "2e95a667caacbcd9acdffd08146b3a813afd284a0b39b4432441ac6a5379daa5")
        self.assertEqual(
            {item["op"] for item in package["operations"]},
            {"chapter.rename", "chapter.modify", "node.modify",
             "text.change"})
        self.assertEqual(len(package["operations"]), 5)
        verify = authoring.handle_request({
            "schema": authoring.REQUEST_SCHEMA, "module": "project",
            "op": "check_import_baseline",
            "files": _load(REQUESTS_DIR / "project_merge.json")["files"],
            "change_package": package,
        })
        self.assertIs(verify["ok"], True)
        self.assertEqual(verify["classification"], "ok")
        self.assertEqual(verify["applied"], False)

    def test_project_three_inputs_and_roundtrip_samples(self):
        three = _sample("project_three_inputs.json")
        self.assertEqual(three["schema"], "deterline.author-three-inputs/v1")
        self.assertEqual(three["patch_id"], "det_authoring_three")
        self.assertEqual(three["primary_lang"], "zh")
        self.assertEqual(three["languages"], ["en", "zh"])
        self.assertEqual(sorted(three["project_files"]),
                         ["chapters/main.yaml", "project.json",
                          "texts/en.json", "texts/zh.json"])
        self.assertEqual(three["manifest"]["schema"],
                         "deterline.author-project/v1")
        self.assertEqual(three["manifest"]["flag_id"], 405)
        self.assertEqual(three["summary"], {
            "roles": 2, "rooms": 2, "doors": 1, "order": 3,
            "languages": 2, "diagnostics": 1,
        })
        self.assertEqual(three["consistency"]["ok"], True)
        self.assertEqual(three["consistency"]["errors"], [])
        self.assertEqual(
            [w["code"] for w in three["consistency"]["warnings"]],
            ["order_auto_generated"])
        self.assertEqual(
            three["defn_sha256"],
            "eacb74066a24f6a93e4e892d2d153fec28ed67a8b9593a710a6a260bd48506bd")
        self.assertEqual(
            three["snapshot_sha256"],
            "b18ba9563ebcc6df605ccca50c135917193835cf5e23fb654c9c9e4e94eb5e43")
        self.assertIn("你好", three["merged_defn_text"])
        zh_texts = json.loads(three["project_files"]["texts/zh.json"])
        self.assertEqual(
            sorted(zh_texts["entries"]),
            ["npcs.greeter.no_text", "npcs.greeter.prompt",
             "npcs.greeter.yes_text", "npcs.keeper.prompt"])

        roundtrip = _sample("project_roundtrip.json")
        self.assertEqual(roundtrip["schema"], "deterline.author-roundtrip/v1")
        self.assertEqual(roundtrip["source_kind"], "project")
        self.assertIs(roundtrip["equivalent"], True)
        self.assertEqual(roundtrip["differences"], [])
        self.assertIs(roundtrip["equivalent_to_source_project"], True)
        self.assertEqual(sorted(roundtrip["roundtrip_project_files"]),
                         ["chapters/roundtrip.yaml", "project.json"])
        self.assertEqual(
            roundtrip["defn_sha256"],
            "b93bcf83a5442a2a03036b0acd7bf3d0e8ef98f81d28bbaaf386deb6ee084c19")
        self.assertEqual(roundtrip["roundtrip_defn_sha256"],
                         roundtrip["defn_sha256"])
        self.assertEqual(roundtrip["source_project"]["snapshot_sha256"],
                         "022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24")

    # -- localization ----------------------------------------------------

    def test_localization_export_and_import_samples(self):
        export = _sample("localization_export_table.json")
        self.assertEqual(export["schema"], "deterline.text-table/v1")
        self.assertEqual(export["lang"], "en")
        self.assertEqual(export["source_lang"], "zh")
        self.assertEqual(export["patch_id"], "det_authoring_loc")
        self.assertEqual(
            [e["id"] for e in export["entries"]],
            ["npc:painter:prompt", "npc:painter:yes_text",
             "npc:painter:no_text", "npc:lamplighter:prompt"])
        self.assertTrue(all(e["text"] is None for e in export["entries"]))
        self.assertEqual(export["summary"], {
            "entry_count": 4, "npc_count": 2, "chapter_count": 0,
            "marker_count": 6,
            "by_field": {"prompt": 2, "yes_text": 1, "no_text": 1},
        })
        self.assertEqual(
            export["source_sha256"],
            "b0c668e342285be20a4f6325ff6db9073a8496fcca04dd50ea1b68c2c7af3527")
        prompt = export["entries"][0]
        self.assertEqual([m["sequence"] for m in prompt["marks"]],
                         ["&", "&", "\\C"])
        self.assertEqual(
            hashlib.sha256(prompt["source"].encode("utf-8")).hexdigest(),
            prompt["source_sha256"])

        imported = _sample("localization_import_merge.json")
        self.assertEqual(imported["schema"],
                         "deterline.translation-import/v1")
        self.assertIs(imported["clean"], False)
        self.assertEqual([m["id"] for m in imported["missing"]],
                         ["npc:painter:yes_text"])
        self.assertEqual(imported["missing"][0]["reason"], "empty_text")
        self.assertIn("补齐", imported["missing"][0]["remediation"])
        self.assertEqual([m["id"] for m in imported["moved"]],
                         ["npc:painter:no_text"])
        moved = imported["moved"][0]
        self.assertEqual(moved["old_context"]["order_index"], 9)
        self.assertEqual(moved["new_context"]["order_index"], 0)
        self.assertEqual(moved["old_context"]["prev_id"], "npc:painter:prompt")
        self.assertEqual(moved["new_context"]["prev_id"], "npc:painter:yes_text")
        self.assertEqual([d["id"] for d in imported["deprecated"]],
                         ["npc:ghost:prompt"])
        self.assertEqual(imported["duplicate"], [])
        self.assertEqual(imported["rewritten"], [])
        self.assertEqual(imported["stale"], [])
        self.assertEqual(imported["summary"], {
            "source_count": 4, "imported_rows": 5, "rows_target_lang": 5,
            "matched": 4, "updated": 2, "unchanged": 0, "missing": 1,
            "duplicate": 0, "deprecated": 1, "moved": 1, "rewritten": 0,
            "stale": 0, "skipped_other_lang": 0,
        })
        self.assertEqual(imported["matched"], [
            "npc:lamplighter:prompt", "npc:painter:no_text",
            "npc:painter:prompt", "npc:painter:yes_text"])
        merged = {e["id"]: e for e in imported["table"]["entries"]}
        self.assertEqual(merged["npc:painter:prompt"]["translation_status"],
                         "updated")
        self.assertEqual(merged["npc:painter:yes_text"]["translation_status"],
                         "missing")
        self.assertIsNone(merged["npc:painter:yes_text"]["text"])
        self.assertEqual(merged["npc:painter:no_text"]["translation_status"],
                         "moved")
        self.assertIs(merged["npc:painter:no_text"]["needs_recheck"], True)
        self.assertEqual(merged["npc:lamplighter:prompt"]["translation_status"],
                         "updated")
        self.assertNotIn("npc:ghost:prompt", merged)

        merged_op = _sample("localization_merge_translation.json")
        self.assertEqual(merged_op["schema"],
                         "deterline.translation-merge/v1")
        self.assertIs(merged_op["clean"], True)
        self.assertEqual(merged_op["summary"]["matched"], 1)
        self.assertEqual(merged_op["summary"]["updated"], 1)
        self.assertEqual(merged_op["summary"]["unchanged"], 3)
        merged_table = {e["id"]: e for e in merged_op["table"]["entries"]}
        self.assertEqual(merged_table["npc:painter:prompt"]["text"],
                         "* NEW PROMPT./%%")
        self.assertEqual(merged_table["npc:painter:prompt"]["translation_status"],
                         "updated")
        for eid in ("npc:painter:yes_text", "npc:painter:no_text",
                    "npc:lamplighter:prompt"):
            self.assertEqual(merged_table[eid]["translation_status"],
                             "unchanged")
        self.assertEqual(merged_table["npc:painter:yes_text"]["text"],
                         "* This way, please./%%")

    def test_localization_layout_marker_and_roundtrip_samples(self):
        layout = _sample("localization_layout_marker.json")
        self.assertEqual(layout["schema"], "deterline.layout-check/v1")
        self.assertEqual(layout["summary"], {
            "nodes": 1, "overflow_nodes": 1, "overflow_lines": 1,
            "page_nodes": 0, "missing_glyph_nodes": 0,
            "unknown_glyph_nodes": 0, "parse_error_nodes": 0,
            "warnings": 0,
        })
        node = layout["nodes"][0]
        self.assertEqual(node["id"], "npc:painter:prompt")
        self.assertEqual(node["language"], "zh")
        self.assertEqual(node["font"], "typer31_cjk")
        self.assertEqual(node["line_width"], 23)
        self.assertIs(node["overflow"], True)
        self.assertEqual(node["overflow_lines"], 1)
        self.assertEqual(node["page_count"], 1)
        self.assertEqual(node["max_line_length"], 32)
        self.assertEqual(node["text_source"], "translation")
        self.assertIs(node["raw_preserved"], True)
        self.assertEqual(node["raw"], "* " + "灯" * 30 + "/%%")
        self.assertIs(node["wrap"]["applied"], True)
        self.assertEqual(node["wrap"]["mode"], "b03-wrap")
        self.assertEqual(node["wrap"]["line_width"], 23)
        self.assertEqual(node["wrap"]["overflow_lines"], 0)
        self.assertIs(node["wrap"]["changed"], True)
        self.assertIs(node["suggestion"]["changed"], True)
        self.assertEqual(node["suggestion"]["overflow_lines_after"], 0)
        self.assertIn("B03", node["suggestion"]["basis"])

        marker = _sample("localization_marker_check.json")
        self.assertEqual(marker["schema"], "deterline.marker-check/v1")
        self.assertEqual(marker["summary"], {
            "nodes": 1, "equal_nodes": 0, "mismatch_nodes": 1,
            "missing": 1, "extra": 0, "misplaced": 0, "errors": 0,
            "untranslated_nodes": 0,
        })
        mnode = marker["nodes"][0]
        self.assertEqual(mnode["id"], "npc:painter:prompt")
        self.assertIs(mnode["equal"], False)
        self.assertIs(mnode["untranslated"], False)
        self.assertEqual(len(mnode["missing"]), 1)
        miss = mnode["missing"][0]
        self.assertEqual(miss["sequence"], "&")
        self.assertEqual(miss["kind"], "newline")
        self.assertEqual(miss["offset"], 4)
        self.assertEqual(miss["source_offset"], 4)
        self.assertIsNone(miss["target_offset"])
        self.assertIn("缺少控制标记 &", miss["message"])
        self.assertEqual([m["sequence"] for m in mnode["source_marks"]],
                         ["&", "/%%"])
        self.assertEqual([m["sequence"] for m in mnode["target_marks"]],
                         ["/%%"])

        roundtrip = _sample("localization_roundtrip.json")
        self.assertEqual(roundtrip["schema"], "deterline.roundtrip/v1")
        self.assertIs(roundtrip["equivalent"], True)
        self.assertIs(roundtrip["stable_keys_ok"], True)
        self.assertIs(roundtrip["source_ok"], True)
        self.assertIs(roundtrip["marker_ok"], True)
        self.assertEqual(roundtrip["changed_ids"], [
            "npc:lamplighter:prompt", "npc:painter:no_text",
            "npc:painter:prompt", "npc:painter:yes_text"])
        self.assertEqual(roundtrip["unchanged_ids"], [])
        self.assertEqual(roundtrip["marker_drift"], [])
        self.assertEqual(roundtrip["missing"], [])
        self.assertEqual(roundtrip["duplicate"], [])
        self.assertEqual(roundtrip["deprecated"], [])
        self.assertEqual(roundtrip["rewritten"], [])
        self.assertEqual(roundtrip["summary"], {
            "source_count": 4, "translated_count": 4, "changed_count": 4,
            "unchanged_count": 0, "missing_count": 0,
            "marker_drift_count": 0, "duplicate_count": 0,
            "deprecated_count": 0, "rewritten_count": 0, "moved_count": 0,
        })
        self.assertEqual(
            roundtrip["roundtrip_sha256"],
            "d8b460e110cd2b24dcf8cd6cd98ce7699431b1e51388caa16f6abbf82ff7ad67")
        self.assertEqual(
            roundtrip["source_sha256"],
            "f58e793005365cddc1aa5c42bb5faf7b939e5b1b500177141e5f84a3afcac141")
        self.assertEqual(roundtrip["structural_markers"],
                         ["&", "/", "/%%", "\\C"])

        fallback = _sample("localization_fallback_preview.json")
        self.assertEqual(fallback["schema"],
                         "deterline.fallback-preview/v1")
        self.assertEqual(fallback["target_lang"], "en")
        self.assertIsNone(fallback["fallback_lang"])
        self.assertEqual(fallback["fallback_langs"], [])
        self.assertEqual(fallback["chain"], ["en"])
        self.assertEqual(
            fallback["rules"],
            [{"step": 1, "role": "target", "lang": "en"},
             {"step": 2, "role": "source", "lang": "source"}])
        self.assertEqual(fallback["summary"], {
            "total": 4, "target": 1, "fallback": 0, "source": 3,
            "override": 0,
        })
        entries = {e["id"]: e for e in fallback["entries"]}
        self.assertEqual(entries["npc:painter:prompt"]["source_used"], "target")
        self.assertEqual(entries["npc:painter:prompt"]["resolved_lang"], "en")
        for eid in ("npc:painter:yes_text", "npc:painter:no_text",
                    "npc:lamplighter:prompt"):
            self.assertEqual(entries[eid]["source_used"], "source")
            self.assertEqual(entries[eid]["resolved_lang"], "zh")

    # -- assets ----------------------------------------------------------

    def test_assets_catalog_png_and_png_check_samples(self):
        catalog = _sample("assets_catalog_png.json")
        self.assertEqual(catalog["schema"], "deterline.asset-catalog/v1")
        self.assertEqual(catalog["count"], 2)
        self.assertEqual([a["id"] for a in catalog["assets"]],
                         ["bg_sample_hall", "spr_sample_hero"])
        self.assertEqual(
            catalog["catalog_sha256"],
            "42aa67f995a9d1d66b5cc8e52e9b01ec3dcb61845fb3d0e7a5caf3f3a1f70968")
        self.assertEqual(catalog["digest"], catalog["catalog_sha256"])
        self.assertEqual(catalog["canonical"], True)
        self.assertEqual(catalog["catalog"]["schema"],
                         "deterline.asset-catalog/v1")
        by_id = {a["id"]: a for a in catalog["assets"]}
        self.assertEqual(by_id["spr_sample_hero"]["data_base64"], PNG_1X1)
        self.assertEqual(by_id["spr_sample_hero"]["width"], 1)
        self.assertEqual(by_id["spr_sample_hero"]["height"], 1)
        self.assertEqual(by_id["spr_sample_hero"]["mime"], "image/png")
        self.assertEqual(by_id["bg_sample_hall"]["data_base64"], PNG_2X2)
        self.assertEqual(by_id["bg_sample_hall"]["width"], 2)
        self.assertEqual(by_id["bg_sample_hall"]["height"], 2)

        png = _sample("assets_png_check.json")
        self.assertEqual(png["schema"], "deterline.asset-png-check/v1")
        self.assertIs(png["valid"], True)
        self.assertEqual(png["checked"], 1)
        item = png["items"][0]
        self.assertEqual(item["asset_id"], "spr_sample_hero")
        self.assertEqual(item["file"], "sample_hero.png")
        self.assertIs(item["ok"], True)
        self.assertEqual(item["width"], 1)
        self.assertEqual(item["height"], 1)
        self.assertEqual(item["bit_depth"], 8)
        self.assertEqual(item["color_type"], 6)
        self.assertIs(item["has_alpha"], True)
        self.assertEqual(item["errors"], [])

    def test_assets_export_used_sample(self):
        result = _sample("assets_export_used.json")
        self.assertEqual(result["schema"], "deterline.asset-export-used/v1")
        self.assertEqual(result["selected_chapters"], ["gallery", "welcome"])
        self.assertEqual(result["available_chapters"],
                         ["attic", "gallery", "welcome"])
        self.assertEqual(result["excluded_chapters"], ["attic"])
        self.assertEqual(result["required_assets"],
                         ["bg_sample_hall", "spr_sample_hero"])
        self.assertEqual(result["included_assets"],
                         ["bg_sample_hall", "spr_sample_hero"])
        self.assertEqual(result["excluded_assets"],
                         ["spr_sample_rare", "spr_sample_side"])
        self.assertEqual(result["shared"], ["spr_sample_hero"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["missing_details"], [])
        self.assertEqual(result["package_asset_ids"],
                         ["bg_sample_hall", "spr_sample_hero"])
        self.assertEqual(sorted(result["package_files"]),
                         ["sample_hall.png", "sample_hero.png"])
        self.assertEqual(result["package_files"]["sample_hero.png"], PNG_1X1)
        self.assertEqual(result["package_files"]["sample_hall.png"], PNG_2X2)
        self.assertEqual(result["summary"], {
            "selected_chapters": 2, "tree_nodes": 3, "required_assets": 2,
            "included_assets": 2, "excluded_assets": 2,
            "shared_assets": 1, "missing": 0,
        })
        tree = [(c["chapter"], [(n["node"], n["asset_ids"]) for n in c["nodes"]])
                for c in result["dependency_tree"]]
        self.assertEqual(tree, [
            ("gallery", [("n3", ["spr_sample_hero"])]),
            ("welcome", [("n1", ["spr_sample_hero"]),
                         ("n2", ["bg_sample_hall"])]),
        ])
        self.assertIs(result["reconciliation_ok"], True)
        self.assertIs(result["package_matches_dependency_tree"], True)
        self.assertEqual(result["reconciliation"], result["hash_reconciliation"])
        rec = {r["asset_id"]: r for r in result["hash_reconciliation"]}
        self.assertEqual(rec["bg_sample_hall"]["source_sha256"],
                         "047704b84537d7cc891119394255fb2c992a2898ccf8cfdf9aaa23a22c575b39")
        self.assertEqual(rec["bg_sample_hall"]["size"], 71)
        self.assertEqual(rec["spr_sample_hero"]["source_sha256"],
                         "293a263ac7e6bbc7b980935c5d682866783e9f5caf060a863dcb2e8e53b5d445")
        self.assertEqual(rec["spr_sample_hero"]["size"], 68)
        for entry in result["hash_reconciliation"]:
            self.assertIs(entry["match"], True)
            self.assertEqual(entry["status"], "ok")

    def test_assets_change_and_rebuild_package_samples(self):
        change = _sample("assets_change_package.json")
        self.assertEqual(change["schema"],
                         "deterline.asset-change-package/v1")
        self.assertEqual(change["mode"], "build")
        self.assertIs(change["valid"], True)
        self.assertEqual(change["errors"], [])
        self.assertEqual(change["summary"], {
            "added": 1, "deleted": 1, "replaced": 1, "renamed": 1,
            "unchanged": 0, "files_added": 1, "files_removed": 1,
            "files_changed": 1, "refs_added": 0, "refs_removed": 0,
            "refs_updated": 1,
        })
        self.assertEqual([a["asset_id"] for a in change["added"]], ["spr_d"])
        self.assertEqual([a["asset_id"] for a in change["deleted"]], ["spr_c"])
        self.assertEqual([a["asset_id"] for a in change["replaced"]], ["spr_a"])
        self.assertIn("width", change["replaced"][0]["changed_fields"])
        self.assertIn("height", change["replaced"][0]["changed_fields"])
        self.assertIn("content_sha256",
                      change["replaced"][0]["changed_fields"])
        renamed = change["renamed"][0]
        self.assertEqual((renamed["old_id"], renamed["new_id"]),
                         ("spr_b", "spr_b2"))
        self.assertEqual(renamed["match_by"], "resource_id")
        self.assertEqual(change["file_diff"]["added"], ["d.png"])
        self.assertEqual(change["file_diff"]["removed"], ["c.png"])
        self.assertEqual(change["file_diff"]["changed"][0]["file"], "a.png")
        self.assertEqual(change["ref_diff"]["updated_count"], 1)
        self.assertEqual(change["ref_diff"]["updated"][0]["old_asset_id"],
                         "spr_b")
        self.assertEqual(change["ref_diff"]["updated"][0]["new_asset_id"],
                         "spr_b2")
        self.assertEqual(
            change["package_sha256"],
            "843b0b4b252e1d921a1d1342ba081e5d878c82add491b00d1c0c8b1f681e65db")
        package = change["package"]
        self.assertEqual(package["schema"], change["schema"])
        self.assertEqual(package["summary"], change["summary"])
        self.assertEqual(package["package_sha256"], change["package_sha256"])
        verified = assets.verify_change_package(package)
        self.assertIs(verified["valid"], True)
        self.assertEqual(verified["errors"], [])
        self.assertEqual(verified["package_sha256_actual"],
                         change["package_sha256"])

        rebuild = _sample("assets_rebuild_package.json")
        self.assertEqual(rebuild["schema"], "deterline.asset-rebuild/v1")
        self.assertIs(rebuild["rebuilt"], True)
        self.assertIs(rebuild["fail_closed"], False)
        self.assertIs(rebuild["hashes_ok"], True)
        self.assertIs(rebuild["dimensions_ok"], True)
        self.assertEqual(rebuild["diagnostics"], [])
        self.assertEqual(rebuild["ignored_files"], [])
        self.assertEqual(rebuild["unsafe"], [])
        self.assertEqual(rebuild["summary"], {
            "diagnostics": 0, "errors": 0, "rebuilt_files": 2,
            "reconciled_assets": 2, "catalog_assets": 2,
        })
        self.assertEqual(sorted(rebuild["rebuilt_files"]),
                         ["sample_hero.png", "sample_notes.txt"])
        self.assertEqual(rebuild["rebuilt_files"]["sample_hero.png"], PNG_1X1)
        self.assertEqual(rebuild["rebuilt_text_files"],
                         {"sample_notes.txt": "原创合成素材说明\n"})
        self.assertEqual(rebuild["file_meta"]["sample_hero.png"]["sha256"],
                         "293a263ac7e6bbc7b980935c5d682866783e9f5caf060a863dcb2e8e53b5d445")
        self.assertEqual(rebuild["file_meta"]["sample_hero.png"]["size"], 68)
        self.assertEqual(rebuild["file_meta"]["sample_notes.txt"]["sha256"],
                         "38a5d1155742112a44f355e56f26ad58f3b1f246f40e80527542cec4da05d5fb")
        self.assertEqual(rebuild["file_meta"]["sample_notes.txt"]["size"], 25)
        self.assertEqual(
            [r["asset_id"] for r in rebuild["reconciliation"]],
            ["notes", "spr_sample_hero"])
        self.assertEqual([r["status"] for r in rebuild["reconciliation"]],
                         ["ok", "ok"])
        self.assertEqual(
            rebuild["catalog_sha256"],
            "a0257b6d78dbd30b9c09692155558b4a8d29230e9693b797870f264fc29bcc74")

    # -- 失败请求（中文 ValidationError） ---------------------------------

    def test_invalid_requests_raise_chinese_validation_error(self):
        expected_tokens = {
            "invalid_schema.json": ("schema", "必须"),
            "invalid_op.json": ("不支持",),
            "invalid_module.json": ("module", "必须"),
            "unsafe_project_path.json": ("路径",),
            "invalid_nan.json": ("非有限",),
        }
        for name in sorted(EXPECTED_INVALID):
            path = INVALID_DIR / name
            raw = _read_text(path)
            request = json.loads(raw)
            with self.subTest(name=name):
                with self.assertRaises(errors.ValidationError) as ctx:
                    authoring.handle_request(copy.deepcopy(request))
                message = str(ctx.exception)
                self.assertTrue(message.strip(), "错误消息不能为空")
                self.assertRegex(message, CHINESE_RE,
                                 "错误消息必须含中文定位说明")
                for token in expected_tokens[name]:
                    self.assertIn(token, message,
                                  f"{name}: 错误消息应包含 {token!r}")
                for marker in FORBIDDEN_TEXT:
                    self.assertNotIn(marker, message,
                                     f"{name}: 错误消息泄露路径 {marker!r}")
        # 交叉模块 op 也只能报中文错误，不返回伪造结果
        with self.assertRaises(errors.ValidationError) as cross:
            authoring.handle_request({
                "schema": authoring.REQUEST_SCHEMA,
                "module": "project",
                "op": "export_table",
            })
        self.assertIn("不支持", str(cross.exception))
        self.assertRegex(str(cross.exception), CHINESE_RE)

    def test_cli_authoring_smoke_and_bad_json(self):
        try:
            from deterline.cmds import authoring as authoring_cmd
        except ImportError:
            self.skipTest("cmds.authoring 尚未合入（仅核心路由）")
        names = ("project_merge.json", "localization_export_table.json",
                 "assets_catalog_png.json")
        for name in names:
            path = REQUESTS_DIR / name
            request = _load(path)
            expected = authoring.handle_request(copy.deepcopy(request))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = authoring_cmd.cmd_authoring(str(path), json_out=True)
            self.assertEqual(rc, 0, f"{name}: CLI 应返回 0")
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload, expected,
                             f"{name}: CLI --json 应与核心结果一致")
            dumped = buf.getvalue()
            for marker in FORBIDDEN_TEXT:
                self.assertNotIn(marker, dumped)
        # 人读摘要（无 --json）也可用
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = authoring_cmd.cmd_authoring(
                str(REQUESTS_DIR / "project_merge.json"), json_out=False)
        self.assertEqual(rc, 0)
        self.assertIn("authoring project/merge", buf.getvalue())
        # 非法 JSON / NaN 经临时文件拒绝（tempfile + Path.write_text）
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = Path(tmp)
            bad_json = temp_dir / "bad.json"
            bad_json.write_text("{not valid json", encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = authoring_cmd.cmd_authoring(str(bad_json), json_out=True)
            self.assertEqual(rc, 1)
            payload = json.loads(buf.getvalue())
            self.assertIs(payload["ok"], False)
            self.assertEqual(payload["schema"],
                             authoring_cmd.ERROR_SCHEMA)
            self.assertEqual(payload["code"], "invalid_json")
            self.assertIn("不是合法 JSON", payload["error"])
            nan_file = temp_dir / "nan.json"
            nan_file.write_text(
                '{"schema":"deterline.author-request/v1",'
                '"module":"localization","op":"layout_check",'
                '"line_width":NaN}', encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = authoring_cmd.cmd_authoring(str(nan_file), json_out=True)
            self.assertEqual(rc, 1)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["code"], "invalid_json")
            self.assertIn("非有限", payload["error"])
            # 失败请求 JSON 经 CLI 也是中文错误体
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = authoring_cmd.cmd_authoring(
                    str(INVALID_DIR / "invalid_op.json"), json_out=True)
            self.assertEqual(rc, 1)
            payload = json.loads(buf.getvalue())
            self.assertIs(payload["ok"], False)
            self.assertEqual(payload["code"], "validation")
            self.assertIn("不支持", payload["error"])

    def test_http_authoring_smoke(self):
        try:
            from deterline.workbench import server as wb_server
        except ImportError:
            self.skipTest("workbench.server 不可用")
        if not hasattr(wb_server, "create_server"):
            self.skipTest("/api/authoring 尚未合入")
        handler_cls = getattr(wb_server, "WorkbenchHandler", None)
        if handler_cls is not None and not hasattr(handler_cls,
                                                  "_handle_authoring"):
            self.skipTest("/api/authoring 尚未合入")
        http_server = wb_server.create_server(
            wb_server.WorkbenchState(None), port=0)
        port = http_server.server_address[1]
        self.assertNotIn(port, (80, 443))
        thread = threading.Thread(
            target=http_server.serve_forever, daemon=True)
        thread.start()

        def _stop():
            http_server.shutdown()
            http_server.server_close()
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())

        self.addCleanup(_stop)

        def _post(path, body):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.putrequest(
                    "POST", path, skip_host=True, skip_accept_encoding=True)
                conn.putheader("Host", f"127.0.0.1:{port}")
                conn.putheader("Content-Type",
                               "application/json; charset=utf-8")
                conn.putheader("Content-Length", str(len(data)))
                conn.endheaders(data)
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
            finally:
                conn.close()
            return status, json.loads(raw.decode("utf-8")), raw

        request = _load(REQUESTS_DIR / "assets_catalog_png.json")
        expected = authoring.handle_request(copy.deepcopy(request))
        status, payload, raw = _post("/api/authoring", request)
        self.assertEqual(status, 200)
        self.assertEqual(payload, expected,
                         "POST /api/authoring 应与核心路由结果一致")
        for marker in FORBIDDEN_TEXT:
            self.assertNotIn(marker.encode("utf-8"), raw)

        status, payload, _raw = _post(
            "/api/authoring", _load(INVALID_DIR / "invalid_op.json"))
        self.assertEqual(status, 400)
        self.assertIs(payload["ok"], False)
        self.assertRegex(payload["error"], CHINESE_RE)
        self.assertIn("不支持", payload["error"])
        self.assertEqual(set(payload), {"ok", "error", "code"})

    # -- 文档一致性 ------------------------------------------------------

    def test_task_book_matrix_titles_match_d04_packages(self):
        """README §8 必须逐包使用 17 号任务册 D04 真实标题，禁止错位映射。"""
        readme = _read_text(AUTHORING_DIR / "README.md")
        self.assertNotIn("未附 17 号计划逐包标题原文", readme)
        titles = {
            "D04.01": "约定工程内文本、场景、脚本动作的文件布局",
            "D04.02": "实现分章定义的读入和局部校验",
            "D04.03": "支持从已有工程提取最小模板",
            "D04.04": "加入多文件来源追踪",
            "D04.05": "提供重复内容与重复 ID 的整理报告",
            "D04.06": "导出带稳定 ID 的作者文本表",
            "D04.07": "实现对作品译文的导入和干净合并",
            "D04.08": "为缺译、重复行与弃用条目建立判据",
            "D04.09": "区分被移动与被重写的翻译项",
            "D04.10": "支持按章节或语种导出差异集",
            "D04.11": "建立自用术语表和角色称呼表",
            "D04.12": "实现译文同源引用的检索",
            "D04.13": "把作者备注和运行时文本分开保存",
            "D04.14": "支持语种回退的预览和显式覆盖",
            "D04.15": "加入翻译轮次的对账记录",
            "D04.16": "接入 B03 的行宽、分页和字形检查",
            "D04.17": "为长文本给出的提示保留原始文本",
            "D04.18": "生成同一节点各语种的预览集",
            "D04.19": "给控制标记检查加原文对照",
            "D04.20": "将缺字与素材需求汇总到工程计划",
            "D04.21": "建立作者原创精灵、名牌和底图的本地目录",
            "D04.22": "提供版式素材的尺寸与透明度检查",
            "D04.23": "支持素材的替换预览和引用更新",
            "D04.24": "给缺源文件的已导入工程提供定位诊断",
            "D04.25": "支持只导出被选章节实际用到的原创素材",
            "D04.26": "为多文件作者改动建立差异摘要",
            "D04.27": "生成可本地交换的待审变更包",
            "D04.28": "支持同一项目两个本地版本对照",
            "D04.29": "在导入差异时先核对来源版本",
            "D04.30": "把已通过和待验证编辑分别标记",
            "D04.31": "提供房间图和文本表的定向批量替换",
            "D04.32": "让可复用子工程带明确导入范围",
            "D04.33": "记录模板版本更新对已有工程的影响",
            "D04.34": "建立清理未引用素材的只读清单",
            "D04.35": "提供章节或语种的独立导入演练",
            "D04.36": "从三份作者输入构建同一完整计划",
            "D04.37": "验证文本导出、编辑、再导入的语义往返",
            "D04.38": "用本地包重建含原创素材的工程",
            "D04.39": "给作者说明上新、翻译和恢复流程",
            "D04.40": "将可复用例交 F03 样例库",
        }
        self.assertEqual(len(titles), 40)
        for package, title in titles.items():
            self.assertIn(f"| {package} | {title} |", readme,
                          f"README 矩阵 {package} 标题与任务册不一致")

    def test_docs_cover_contract_ops_matrix_and_checklist(self):
        readme = _read_text(AUTHORING_DIR / "README.md")
        checklist = _read_text(AUTHORING_DIR / "checklist.md")
        desc = authoring.describe()
        for token in (
                "deterline.author-request/v1", "project", "localization",
                "assets", "50", "16", "17", "--action authoring",
                "--value <request.json>", "/api/authoring", "tab-authoring",
                "D04.01", "D04.40", "D04.39", "只读", "无网络", "无写盘",
                "无真实路径", "B03", "D03", "D02", "GML",
                "真实浏览器", "局限"):
            self.assertIn(token, readme,
                          f"README.md 应包含契约/边界字段 {token!r}")
        for op in simport_ops(desc):
            self.assertIn(op, readme,
                          f"README.md 应列出全部 op（缺 {op!r}）")
        for number in (
                "b93bcf83a5442a2a03036b0acd7bf3d0e8ef98f81d28bbaaf386deb6ee084c19",
                "022e0e7dd43920a05ad60b2eff54a3a56020ff4cf9342a7cdb56eff01a7e7c24",
                "a72d47fb2602689ec2b443e642aac9915c8c475f7dd9cc34ecaae747f4fed8b4",
                "2e95a667caacbcd9acdffd08146b3a813afd284a0b39b4432441ac6a5379daa5",
                "eacb74066a24f6a93e4e892d2d153fec28ed67a8b9593a710a6a260bd48506bd",
                "b0c668e342285be20a4f6325ff6db9073a8496fcca04dd50ea1b68c2c7af3527",
                "d8b460e110cd2b24dcf8cd6cd98ce7699431b1e51388caa16f6abbf82ff7ad67",
                "f58e793005365cddc1aa5c42bb5faf7b939e5b1b500177141e5f84a3afcac141",
                "42aa67f995a9d1d66b5cc8e52e9b01ec3dcb61845fb3d0e7a5caf3f3a1f70968",
                "843b0b4b252e1d921a1d1342ba081e5d878c82add491b00d1c0c8b1f681e65db",
                "a0257b6d78dbd30b9c09692155558b4a8d29230e9693b797870f264fc29bcc74",
                "293a263ac7e6bbc7b980935c5d682866783e9f5caf060a863dcb2e8e53b5d445",
                "047704b84537d7cc891119394255fb2c992a2898ccf8cfdf9aaa23a22c575b39",
                "38a5d1155742112a44f355e56f26ad58f3b1f246f40e80527542cec4da05d5fb",
                ):
            self.assertIn(number, readme,
                          f"README.md 应写入实测 sha256 {number[:12]}…")
        for token in (
                "--json", "invalid_schema.json", "invalid_op.json",
                "invalid_module.json", "invalid_nan.json",
                "unsafe_project_path.json", "D04.39", "恢复", "清理",
                "真实 Chrome", "人工/辅助技术前台复验仍为待验卡",
                "tempfile", "不碰真实存档",
                "game.ios", "Steam", "UTMT", "原创"):
            self.assertIn(token, checklist,
                          f"checklist.md 应包含可执行复验字段 {token!r}")


def simport_ops(desc):
    """按模块顺序展开 describe().ops 的 50 个 op（已排序去重语义）。"""
    ordered = []
    for module in desc["modules"]:
        for op in desc["ops"][module]:
            if op not in ordered:
                ordered.append(op)
    return ordered


if __name__ == "__main__":
    unittest.main()
