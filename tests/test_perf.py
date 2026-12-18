"""E03 性能基准测试（纯进程内；不启动外部进程、不碰真实数据/存档）。

覆盖：schema/必填字段、环境、固定工作负载与确定性指纹、六视图与全部阶段、
冷/热缓存等价与失效、内存/工作区预算与清理、优化收益与不采用候选、
real_utmt 诚实探测、报告无本地路径/真实数据、CLI --quick --json 与
显式 --out。测试只断言结构/指纹/等价/覆盖等确定性属性，不设紧时间上限。
"""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import perf, visual  # noqa: E402

HEX64 = re.compile(r"^[0-9a-f]{64}$")
REPORT_KEYS = {
    "schema", "identity_sha256", "environment", "config", "workloads",
    "results", "views", "cache", "memory", "workspace",
    "resource_benchmarks", "compile_sim", "workbench", "improvements",
    "thresholds", "semantics", "replay", "adjacent_log", "hotspots",
    "entries", "limitations", "e03_coverage",
}


class PerfReportBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workloads = perf._define_workloads()
        cls.report = perf.build_report(quick=True)
        cls.serialized = json.dumps(cls.report, ensure_ascii=False)


class TestReportSchema(PerfReportBase):
    def test_schema_and_required_sections(self):
        report = self.report
        self.assertEqual(report["schema"], "deterline.perf/v1")
        self.assertTrue(REPORT_KEYS <= set(report))
        self.assertRegex(report["identity_sha256"], HEX64)
        self.assertEqual(report["config"]["mode"], "quick")
        self.assertEqual(report["config"]["schema"],
                         "deterline.perf.config/v1")
        self.assertIsInstance(report["limitations"], list)
        self.assertGreaterEqual(len(report["limitations"]), 4)
        self.assertIsInstance(report["e03_coverage"], dict)
        # 所有必填区不含 None
        for key in ("environment", "workloads", "results", "views", "cache",
                    "memory", "workspace", "improvements", "thresholds",
                    "entries", "resource_benchmarks", "compile_sim",
                    "workbench", "semantics", "adjacent_log", "hotspots"):
            self.assertIsNotNone(report[key], key)

    def test_environment_fields(self):
        env = self.report["environment"]
        self.assertTrue(env["python_version"])
        self.assertTrue(env["python_implementation"])
        self.assertTrue(env["platform"])
        self.assertIsInstance(env["cpu_count"], int)
        self.assertGreaterEqual(env["cpu_count"], 0)
        self.assertTrue(env["timezone_independent"])
        self.assertTrue(env["tool_version"])
        self.assertNotIn("timestamp", env)
        self.assertNotIn("timezone", json.dumps(env).lower().split(
            '"timezone_independent"')[0])

    def test_fixed_workloads_fingerprints_and_scale(self):
        report = self.report
        names = [item["name"] for item in report["workloads"]]
        self.assertEqual(names, list(perf.WORKLOAD_NAMES))
        self.assertEqual(
            names,
            ["single_room", "three_rooms", "multi_chapter", "long_text",
             "resource_index"])
        for item in report["workloads"]:
            self.assertRegex(item["input_sha256"], HEX64)
            self.assertRegex(item["defn_sha256"], HEX64)
            scale = item["scale"]
            self.assertGreaterEqual(scale["rooms"], 1)
            self.assertGreaterEqual(scale["npcs"], 1)
            self.assertIsInstance(scale["text_chars"], int)
        by_name = {item["name"]: item for item in report["workloads"]}
        self.assertEqual(by_name["single_room"]["scale"]["rooms"], 1)
        self.assertEqual(by_name["three_rooms"]["scale"]["rooms"], 3)
        self.assertGreaterEqual(by_name["multi_chapter"]["scale"]["rooms"], 6)
        self.assertLessEqual(by_name["multi_chapter"]["scale"]["rooms"], 8)
        self.assertGreaterEqual(by_name["multi_chapter"]["scale"]["npcs"], 8)
        self.assertGreaterEqual(by_name["multi_chapter"]["scale"]["states"], 8)
        self.assertGreater(by_name["long_text"]["scale"]["text_chars"], 2000)
        self.assertEqual(
            by_name["resource_index"]["scale"]["catalog_scales"],
            [200, 2000, 50000])
        # 内部字段不泄露到公开 workloads
        for item in report["workloads"]:
            self.assertNotIn("model", item)
            self.assertNotIn("defn_text", item)

    def test_input_fingerprints_deterministic_across_runs(self):
        again = perf._define_workloads()
        self.assertEqual(
            [(w["name"], w["input_sha256"], w["defn_sha256"],
              w["scale"]) for w in self.workloads],
            [(w["name"], w["input_sha256"], w["defn_sha256"],
              w["scale"]) for w in again])
        report_a = {w["name"]: w["input_sha256"]
                    for w in self.report["workloads"]}
        report_b = {w["name"]: w["input_sha256"] for w in again}
        self.assertEqual(report_a, report_b)
        report2 = perf.build_report(quick=True)
        self.assertEqual(self.report["identity_sha256"],
                         report2["identity_sha256"])
        self.assertEqual(
            [(w["name"], w["input_sha256"]) for w in self.report["workloads"]],
            [(w["name"], w["input_sha256"]) for w in report2["workloads"]])

    def test_report_has_no_local_paths_or_real_game_data(self):
        serialized = self.serialized
        self.assertNotIn("/Users", serialized)
        self.assertNotIn("/home/", serialized)
        self.assertNotIn("/private/", serialized)
        self.assertNotIn("/var/", serialized)
        self.assertNotIn("/tmp/", serialized)
        self.assertNotIn("game.ios", serialized)
        self.assertNotIn("Steam", serialized)
        self.assertNotIn("det_paper_star", serialized)
        self.assertNotIn("room_ruins", serialized)
        self.assertNotIn(str(REPO), serialized)
        self.assertIsNone(re.search(
            r"/(?:Users|home|private|var|tmp|opt|etc)/", serialized))


class TestStagesAndViews(PerfReportBase):
    def test_all_workloads_have_all_stages_and_evidence_levels(self):
        results = self.report["results"]
        expected_pairs = {
            (name, stage)
            for name in perf.WORKLOAD_NAMES
            for stage in perf.STAGE_NAMES
        }
        actual_pairs = {
            (item["workload"], item["stage"]) for item in results}
        self.assertEqual(actual_pairs, expected_pairs)
        self.assertEqual(len(results), len(expected_pairs))
        required = {
            "workload", "stage", "evidence_level", "iterations", "cold_ms",
            "warm_ms", "median_ms", "p95_ms", "min_ms", "max_ms",
            "output_sha256", "correctness",
        }
        for item in results:
            self.assertTrue(required <= set(item), item)
            self.assertRegex(item["output_sha256"], HEX64)
            self.assertTrue(item["deterministic"])
            self.assertTrue(item["correctness"]["ok"], item)
            self.assertGreaterEqual(item["iterations"], 2)
            self.assertLessEqual(item["min_ms"], item["median_ms"])
            self.assertLessEqual(item["median_ms"], item["max_ms"])
            self.assertGreaterEqual(item["p95_ms"], item["median_ms"])
            if item["stage"] in ("plan", "compile"):
                self.assertEqual(item["evidence_level"], "pure-model")
            elif item["stage"] == "build":
                self.assertEqual(item["evidence_level"], "simulated")
            else:
                self.assertEqual(item["evidence_level"], "local-python")
        # precheck/serialize correctness相互印证
        by_key = {(i["workload"], i["stage"]): i for i in results}
        for name in perf.WORKLOAD_NAMES:
            pre = by_key[(name, "precheck")]
            ser = by_key[(name, "serialize")]
            self.assertTrue(pre["correctness"]["ok"])
            self.assertEqual(pre["correctness"]["error_count"], 0)
            self.assertTrue(ser["correctness"]["roundtrip_ok"])

    def test_six_views_measured(self):
        views = self.report["views"]
        self.assertEqual(
            [item["kind"] for item in views], list(visual.VIEW_KINDS))
        self.assertEqual(
            set(item["kind"] for item in views),
            {"route", "room", "session", "text", "diff", "receipt"})
        for item in views:
            self.assertEqual(item["evidence_level"], "local-python")
            self.assertTrue(item["correctness"]["ok"], item)
            self.assertEqual(item["correctness"]["view_schema"],
                             visual.VISUAL_SCHEMA)
            self.assertRegex(item["output_sha256"], HEX64)
            self.assertRegex(item["input_sha256"], HEX64)
            self.assertGreaterEqual(item["iterations"], 2)
            self.assertGreaterEqual(item["p95_ms"], item["median_ms"])
            self.assertTrue(item["deterministic"])
        by_kind = {item["kind"]: item for item in views}
        self.assertEqual(by_kind["route"]["workload"], "multi_chapter")
        self.assertEqual(by_kind["text"]["workload"], "long_text")
        self.assertEqual(by_kind["diff"]["workload"], "multi_chapter")
        self.assertEqual(by_kind["receipt"]["workload"], "three_rooms")


class TestCache(PerfReportBase):
    def test_cold_warm_equivalent_and_invalidation(self):
        cache = self.report["cache"]
        scenarios = {item["name"]: item for item in cache["scenarios"]}
        self.assertTrue({
            "validate_definition_multi", "serialize_definition_multi",
            "visual_route_multi", "visual_text_long",
        } <= set(scenarios))
        for item in scenarios.values():
            self.assertTrue(item["equivalent"], item)
            self.assertIn("cold_ms", item)
            self.assertIn("warm_ms", item)
            self.assertTrue(item["cold_is_miss"])
            self.assertEqual(item["cached_misses"], 1)
            self.assertGreaterEqual(item["cached_hits"], 1)
            self.assertEqual(item["compute_calls"], 1)
            self.assertEqual(item["difference_fields"], [])
            self.assertEqual(item["cold_sha256"], item["uncached_sha256"])
            self.assertEqual(item["warm_sha256"], item["uncached_sha256"])
            self.assertGreater(item["iterations"], 1)
        self.assertTrue(cache["cold_warm_equivalent"])
        self.assertTrue(cache["invalidation_equivalent"])
        self.assertEqual(cache["output_diff_fields"], [])
        invalidations = {item["name"]: item for item in cache["invalidation"]}
        self.assertEqual(
            set(invalidations),
            {"validate_definition", "visual_build_view_route"})
        for item in invalidations.values():
            self.assertTrue(item["equivalent"])
            self.assertTrue(item["miss_after_change"])
            self.assertTrue(item["b_equivalent_to_uncached"])
            self.assertTrue(item["a_unchanged_after_b"])
            self.assertEqual(item["misses"], 2)
            self.assertGreaterEqual(item["hits"], 1)
            self.assertRegex(item["a_sha256"], HEX64)
            self.assertRegex(item["b_sha256"], HEX64)
        self.assertIn("LRU", cache["policy"])

    def test_cache_wrapper_returns_copy_and_invalidation(self):
        first_text = self.workloads[0]["defn_text"]
        second_text = self.workloads[1]["defn_text"]
        cache = perf._LRUCache(maxsize=4)
        first = perf._cached_validate(cache, first_text)
        first["ok"] = False  # 污染返回值，不应影响缓存
        second = perf._cached_validate(cache, first_text)
        self.assertTrue(second["ok"])
        self.assertEqual(cache.misses, 1)
        self.assertEqual(cache.hits, 1)
        miss_again = perf._cached_validate(cache, second_text)
        self.assertTrue(miss_again["ok"])
        self.assertEqual(cache.misses, 2)
        fresh = perf._LRUCache(maxsize=1)
        fresh_result = perf._cached_validate(fresh, second_text)
        self.assertEqual(
            perf._canonical_json(miss_again),
            perf._canonical_json(fresh_result))
        third = perf._cached_validate(cache, first_text)
        self.assertEqual(
            perf._canonical_json(third), perf._canonical_json(second))
        # LRU 驱逐行为可观察
        tiny = perf._LRUCache(maxsize=1)
        tiny.put("a", 1)
        tiny.put("b", 2)
        self.assertEqual(tiny.evictions, 1)
        self.assertEqual(len(tiny), 1)


class TestMemoryWorkspace(PerfReportBase):
    def test_memory_fields_and_growth_categories(self):
        memory = self.report["memory"]
        self.assertIn("tracemalloc", memory["method"])
        cats = {item["category"]: item for item in memory["categories"]}
        self.assertGreaterEqual(len(cats), 2)
        self.assertTrue({"input", "parse", "cache", "atlas"} <= set(cats))
        for item in cats.values():
            self.assertIsInstance(item["current_bytes"], int)
            self.assertIsInstance(item["peak_bytes"], int)
            self.assertGreater(item["peak_bytes"], 0)
            self.assertLessEqual(item["current_bytes"], item["peak_bytes"])
            self.assertTrue(item["note"])
        self.assertEqual(memory["peak_max_bytes"],
                         max(item["peak_bytes"] for item in cats.values()))
        self.assertIn(memory["dominant_category"], cats)
        self.assertEqual(set(memory["growth_kinds"]), set(cats))

    def test_workspace_budget_manifest_cleanup(self):
        workspace = self.report["workspace"]
        cats = workspace["categories"]
        self.assertGreaterEqual(len(cats), 3)
        kinds = {item["kind"] for item in cats}
        self.assertTrue({
            "candidate_artifact", "transaction_material", "evidence_log",
            "cache", "temp_artifact",
        } <= kinds)
        total = sum(item["bytes"] for item in cats)
        self.assertEqual(workspace["total_bytes"], total)
        self.assertEqual(
            workspace["budget_ok"],
            workspace["total_bytes"] <= workspace["budget_bytes"])
        self.assertTrue(workspace["budget_ok"])
        reclaimable = sum(
            item["bytes"] for item in cats if item["recyclable"])
        self.assertEqual(workspace["reclaimable_bytes"], reclaimable)
        self.assertEqual(
            workspace["retained_bytes"], total - reclaimable)
        self.assertTrue(workspace["manifest"]["read_only"])
        self.assertEqual(
            len(workspace["manifest"]["entries"]), len(cats))
        for item in cats:
            self.assertGreater(item["files"], 1)
            self.assertGreater(item["bytes"], 0)
            self.assertTrue(item["note"])
        self.assertTrue(workspace["cleaned"])
        self.assertFalse(workspace["residue_exists"])
        self.assertFalse(workspace["manifest"].get("path"))
        self.assertTrue(workspace["recommendations"])

    def test_workspace_write_evidence_failures_and_replay(self):
        workspace = self.report["workspace"]
        write = workspace["write_evidence"]
        self.assertTrue(write["changed"])
        self.assertTrue(write["evidence_preserved"])
        self.assertEqual(
            write["delta_bytes"],
            write["after_bytes"] - write["before_bytes"])
        self.assertGreater(write["after_bytes"], 0)
        self.assertGreater(write["backup_bytes"], 0)
        self.assertGreater(write["journal_bytes"], 0)
        scenarios = workspace["failure_scenarios"]
        self.assertEqual(len(scenarios), 2)
        self.assertEqual(
            {item["scenario"] for item in scenarios},
            {"apply_failed", "undo_failed"})
        for item in scenarios:
            self.assertGreater(item["archive_bytes"], 0)
            self.assertTrue(item["materials_present"])
            self.assertTrue(item["materials"])
        repeated = workspace["repeated_build"]
        self.assertEqual(
            sum(repeated["increments_bytes"]),
            repeated["total_increment_bytes"])
        self.assertEqual(len(repeated["increments_bytes"]),
                         repeated["iterations"])
        snapshot = workspace["snapshot_restore"]
        self.assertTrue(snapshot["restored_equal"])
        self.assertTrue(snapshot["mutated_changed"])
        self.assertTrue(snapshot["replayable"])
        self.assertEqual(snapshot["before_sha256"],
                         snapshot["restored_sha256"])
        self.assertNotEqual(snapshot["before_sha256"],
                            snapshot["mutated_sha256"])
        resume = workspace["resume_plan"]
        self.assertTrue(resume["segmented_rerun"])
        self.assertTrue(resume["reusable_stages"])
        self.assertEqual(self.report["replay"]["restored_equal"], True)
        self.assertEqual(
            self.report["replay"]["input_identity_sha256"],
            self.report["identity_sha256"])


class TestResourceCompileWorkbench(PerfReportBase):
    def test_resource_benchmarks_progress_and_equivalence(self):
        resource = self.report["resource_benchmarks"]
        scales = resource["scales"]
        self.assertEqual(
            [item["items"] for item in scales],
            self.report["config"]["resource_scales"])
        self.assertEqual([item["items"] for item in scales][:2],
                         [200, 2000])
        for item in scales:
            self.assertGreater(item["jsonl_bytes"], 0)
            collect = item["collect"]
            full = collect["full"]
            partial = collect["partial"]
            timeout = collect["time_budget_demo"]
            self.assertTrue(full["complete"])
            self.assertEqual(full["stopped_reason"], "complete")
            self.assertEqual(full["progress"], 1.0)
            self.assertEqual(full["items_read"], item["items"])
            self.assertTrue(full["categories_seen"])
            self.assertRegex(full["parse_sha256"], HEX64)
            self.assertTrue(partial["prefix_equivalent"])
            self.assertFalse(partial["complete"])
            self.assertEqual(partial["stopped_reason"], "max_items")
            self.assertEqual(partial["budget"]["max_items"],
                             max(1, item["items"] // 5))
            self.assertEqual(partial["items_read"],
                             partial["budget"]["max_items"])
            self.assertTrue(partial["categories_seen"])
            self.assertAlmostEqual(partial["progress"], 0.2, places=3)
            self.assertEqual(timeout["stopped_reason"], "time_budget")
            self.assertFalse(timeout["complete"])
            self.assertIsInstance(timeout["items_read"], int)
            self.assertIn("categories_seen", timeout)
            self.assertIn("progress", timeout)
            query = item["query"]
            self.assertTrue(query["outputs_identical"])
            self.assertEqual(query["baseline_sha256"],
                             query["optimized_sha256"])
            self.assertGreater(query["query_count"], 0)
            self.assertEqual(query["index_entries"], item["items"])
            for key in ("baseline_ms", "optimized_build_ms",
                        "optimized_queries_ms", "optimized_total_ms",
                        "speedup_queries", "speedup_end_to_end",
                        "net_benefit_ms"):
                self.assertIsNotNone(query[key], key)
            cache_parse = item["parse_cache"]
            self.assertEqual(cache_parse["parse_calls_after"], 1)
            self.assertGreater(cache_parse["parse_calls_before"], 1)
            self.assertTrue(cache_parse["outputs_identical"])
            self.assertEqual(cache_parse["uncached_sha256"],
                             cache_parse["cached_sha256"])

    def test_improvements_adopted_and_not_adopted(self):
        improvements = {item["id"]: item
                        for item in self.report["improvements"]}
        self.assertTrue(improvements)
        adopted = [item for item in improvements.values()
                   if item["status"] == "adopted"]
        not_adopted = [item for item in improvements.values()
                       if item["status"] == "not_adopted"]
        self.assertTrue(adopted)
        self.assertTrue(not_adopted)
        for item in adopted:
            self.assertTrue(item["outputs_identical"], item)
            self.assertGreater(item["net_benefit_ms"], 0, item)
            speedup = item.get("speedup", item.get("speedup_end_to_end"))
            self.assertGreater(speedup, 1.0, item)
            self.assertEqual(item.get("baseline_sha256"),
                             item.get("optimized_sha256"))
            self.assertTrue(item["verdict"])
        self.assertIn("resource_index_prebuilt", improvements)
        self.assertEqual(improvements["resource_index_prebuilt"]["status"],
                         "adopted")
        self.assertIn("compile_template_memo", improvements)
        self.assertEqual(improvements["compile_template_memo"]["status"],
                         "adopted")
        self.assertGreater(
            improvements["compile_template_memo"]["parse_calls_before"],
            improvements["compile_template_memo"]["parse_calls_after"])
        self.assertIn("repeat_validate_cache", improvements)
        candidate = improvements["atlas_eager_full_small_glyphset"]
        self.assertEqual(candidate["status"], "not_adopted")
        self.assertTrue(candidate["selected_output_equal"])
        self.assertGreater(candidate["extra_bytes"], 0)
        self.assertGreater(candidate["extra_glyphs"], 0)
        self.assertIn("不采用", candidate["verdict"])
        self.assertTrue(candidate["measurement_conclusion"])

    def test_compile_sim_font_atlas_preview_and_trace(self):
        compile_sim = self.report["compile_sim"]
        trace = compile_sim["template_trace"]
        self.assertTrue(trace["outputs_identical"])
        self.assertGreater(trace["parse_calls_before"],
                           trace["parse_calls_after"])
        self.assertGreater(trace["resources_compiled"], 0)
        self.assertTrue(trace["trace_sample_baseline"])
        self.assertTrue(trace["trace_sample_optimized"])
        self.assertTrue(any(
            item["reused"] for item in trace["trace_sample_optimized"]))
        self.assertTrue(all(
            item["parsed"] for item in trace["trace_sample_baseline"]))
        receipt = compile_sim["per_op_receipt"]
        self.assertGreater(receipt["entry_count"], 0)
        self.assertTrue(receipt["by_template_ms"])

        atlas = compile_sim["font_atlas"]
        glyphs = {item["label"]: item for item in atlas["glyph_sets"]}
        self.assertEqual(set(glyphs), {"small", "large"})
        self.assertEqual(glyphs["small"]["glyphs"], 16)
        self.assertEqual(glyphs["large"]["glyphs"], 256)
        self.assertGreater(glyphs["large"]["build_ms"],
                           glyphs["small"]["build_ms"])
        self.assertTrue(glyphs["small"]["space"]["reconciled"])
        self.assertTrue(glyphs["large"]["space"]["reconciled"])
        self.assertGreater(
            glyphs["large"]["space"]["raw_source_pixels_bytes"],
            glyphs["large"]["space"]["derived_texture_bytes"])
        self.assertTrue(atlas["dedupe"]["saved_bytes"] > 0)
        self.assertEqual(atlas["dedupe"]["raw_builds"], 4)
        self.assertEqual(atlas["dedupe"]["deduped_builds"], 1)
        configs = atlas["cache_configs"]
        self.assertTrue(configs["pixel_digest_equal"])
        self.assertTrue(configs["layout_digest_equal"])
        self.assertTrue(configs["declarations_satisfied"])
        self.assertEqual(len(configs["configs"]), 2)
        self.assertTrue(all(c["declaration_matches"]
                            for c in configs["configs"]))
        small_policy = atlas["small_workload_policy"]
        self.assertTrue(small_policy["not_adopted"])
        self.assertTrue(small_policy["selected_output_equal"])
        self.assertEqual(small_policy["lazy"]["built_glyphs"], 16)
        self.assertEqual(small_policy["eager_full"]["built_glyphs"], 256)
        self.assertGreater(small_policy["extra_bytes"], 0)

        preview = compile_sim["preview_refresh"]
        for key in ("text", "room"):
            self.assertTrue(preview[key]["output_changed"])
            self.assertNotEqual(preview[key]["before_sha256"],
                                preview[key]["after_sha256"])
            self.assertRegex(preview[key]["before_sha256"], HEX64)
            self.assertRegex(preview[key]["after_sha256"], HEX64)
            self.assertGreaterEqual(preview[key]["median_ms"], 0.0)
        batch = compile_sim["batch_language_samples"]
        self.assertTrue(batch["missing_total_identical"])
        self.assertEqual(batch["set_builds_after"], 1)
        self.assertGreater(batch["set_builds_before"], 1)
        self.assertIn("incremental_precheck_needed", batch)
        self.assertTrue(batch["conclusion"])
        toggle = compile_sim["trace_toggle"]
        self.assertTrue(toggle["default_output_unchanged"])
        self.assertIn("overhead_ms", toggle)
        self.assertEqual(compile_sim["evidence_level"], "simulated")

    def test_workbench_cost_split_and_batch_paging(self):
        workbench = self.report["workbench"]
        self.assertEqual(
            [item["kind"] for item in workbench["view_builds"]],
            list(visual.VIEW_KINDS))
        split = workbench["cost_split"]
        categories = {item["category"] for item in split}
        self.assertEqual(categories, {"query", "presentation"})
        presentation = [item for item in split
                        if item["category"] == "presentation"]
        query = [item for item in split if item["category"] == "query"]
        self.assertEqual(len(presentation), 6)
        self.assertGreaterEqual(len(query), 2)
        for item in split:
            self.assertGreaterEqual(item["median_ms"], 0.0)
            self.assertGreaterEqual(item["p95_ms"], item["median_ms"])
        paging = workbench["batch_paging"]
        self.assertTrue(paging["outputs_identical"])
        self.assertGreater(paging["pages"], 1)
        self.assertEqual(
            paging["pages"] * paging["page_size"],
            paging["total_items"])
        navigation = paging["navigation"]
        self.assertTrue(navigation["data_order_stable"])
        self.assertFalse(navigation["keyboard_ui_tested"])
        self.assertTrue(workbench["ui_rendering_requires_browser"])
        self.assertTrue(workbench["keyboard_navigation_requires_browser"])
        self.assertIn("浏览器", workbench["limitations"])

    def test_thresholds_semantics_and_adjacent_log(self):
        thresholds = self.report["thresholds"]
        self.assertTrue(thresholds["same_machine_reevaluation"])
        self.assertGreater(thresholds["factor"], 1.0)
        self.assertGreaterEqual(thresholds["floor_ms"], 0.0)
        self.assertEqual(
            len(thresholds["items"]),
            len(self.report["results"]) + len(self.report["views"]))
        for item in thresholds["items"]:
            self.assertGreaterEqual(item["threshold_ms"],
                                    item["warm_median_ms"])
            self.assertIn(item["verdict"], ("ok", "fail"))
        self.assertEqual(thresholds["verdict"], "ok")
        self.assertTrue(thresholds["all_within_threshold"])
        semantics = self.report["semantics"]
        self.assertTrue(semantics["all_equal"])
        self.assertFalse(semantics["semantic_drift_detected"])
        for key, item in semantics["key_outputs"].items():
            self.assertTrue(item["equal"], key)
            self.assertEqual(item["direct_sha256"]
                             if "direct_sha256" in item
                             else item["linear_sha256"],
                             item["cached_sha256"]
                             if "cached_sha256" in item
                             else item["indexed_sha256"])
        self.assertEqual(
            semantics["workload_input_sha256"],
            {w["name"]: w["input_sha256"]
             for w in self.report["workloads"]})
        labels = {item["label"] for item in self.report["adjacent_log"]}
        self.assertEqual(labels, {"cold", "warm", "optimized"})
        for item in self.report["adjacent_log"]:
            self.assertTrue(item["scenario"])
            self.assertIn("ms", item)
            self.assertTrue(item["detail"])
        hotspots = self.report["hotspots"]["top"]
        self.assertTrue(hotspots)
        self.assertTrue(all("median_ms" in item for item in hotspots))
        for index in range(len(hotspots) - 1):
            self.assertGreaterEqual(hotspots[index]["median_ms"],
                                    hotspots[index + 1]["median_ms"])


class TestEntriesAndCli(PerfReportBase):
    def test_real_utmt_entry_honest_unavailable(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("UTMT_CLI", None)
            entry = perf._probe_real_utmt()
        self.assertFalse(entry["available"])
        self.assertFalse(entry["executed"])
        self.assertIsNone(entry["result"])
        self.assertTrue(entry["reason"])
        self.assertTrue(entry["steps"])
        self.assertTrue(entry["no_external_tool_called"])
        self.assertNotIn("ms", json.dumps(entry))
        with mock.patch.dict(
                os.environ, {"UTMT_CLI": "/nonexistent/det_perf_missing.dll"}):
            missing = perf._probe_real_utmt()
        self.assertFalse(missing["available"])
        self.assertFalse(missing["executed"])
        self.assertIsNone(missing["result"])
        self.assertTrue(missing["reason"])
        self.assertNotIn("/nonexistent/det_perf_missing.dll",
                         json.dumps(missing))
        report_entry = self.report["entries"]["real_utmt"]
        self.assertEqual(set(report_entry),
                         {"available", "executed", "reason", "steps",
                          "result", "no_external_tool_called"})
        simulated = self.report["entries"]["simulated"]
        self.assertTrue(simulated["available"])
        self.assertTrue(simulated["executed"])
        self.assertEqual(simulated["entry"], "deterline.perf:main")
        self.assertIn("--quick --json", simulated["command"])
        self.assertIn("pure-model", simulated["evidence_levels"])

    def test_cli_quick_json_stdout(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = perf.main(["--quick", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["schema"], "deterline.perf/v1")
        self.assertEqual(payload["config"]["mode"], "quick")
        self.assertEqual(
            [w["name"] for w in payload["workloads"]],
            list(perf.WORKLOAD_NAMES))
        self.assertTrue(payload["cache"]["cold_warm_equivalent"])
        self.assertFalse(payload["entries"]["real_utmt"]["available"])

    def test_cli_out_writes_only_explicit_path(self):
        directory = Path(tempfile.mkdtemp(prefix="deterline_perf_cli_"))
        self.addCleanup(shutil.rmtree, directory, ignore_errors=True)
        target = directory / "report.json"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = perf.main(["--quick", "--out", str(target)])
        self.assertEqual(code, 0)
        self.assertEqual(buffer.getvalue(), "")
        self.assertEqual([item.name for item in directory.iterdir()],
                         ["report.json"])
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema"], "deterline.perf/v1")
        self.assertTrue(payload["workspace"]["cleaned"])

    def test_cli_human_summary_has_no_paths(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = perf.main(["--quick"])
        self.assertEqual(code, 0)
        text = buffer.getvalue()
        self.assertIn("deterline.perf/v1", text)
        self.assertIn("improvements:", text)
        self.assertIn("real_utmt:", text)
        self.assertNotIn("/Users", text)
        self.assertNotIn(str(REPO), text)

    def test_perf_source_avoids_banned_external_mechanisms(self):
        source = (REPO / "scripts" / "deterline" / "perf.py").read_text(
            encoding="utf-8")
        for token in (
                "subprocess", "sys.executable", "urllib", "urlopen",
                "socket", "http.client", "import requests"):
            self.assertNotIn(token, source, token)
        self.assertIn('if __name__ == "__main__":', source)


if __name__ == "__main__":
    unittest.main()
