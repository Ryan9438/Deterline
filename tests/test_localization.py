"""D04 创作流转本地化模块测试（纯进程内；无 subprocess/urllib/文件写入）。

覆盖：envelope/非法请求拒绝与确定性、export_table 稳定 ID/context/源 sha/
控制标记与多章节工程、import_table/merge_translation（缺译/重复/弃用/
moved vs rewritten/非法表拒绝/多语种选择）、diff_export 过滤保留上下文、
术语/称呼核对与 source_refs 同源引用检索、notes 分离与 runtime_leak_check、
fallback target→fallback→source 与显式覆盖、revision_ledger 与重放、
layout/font 溢出/缺字/保留原文/跨页、marker_check 缺失/多出/错位/错误 offset、
preview_set 三语种/fallback/覆盖、asset_demand_report 按字段过滤、
roundtrip 等价与改写/标记漂移检测。
"""

import copy
import hashlib
import json
import re
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import errors, localization  # noqa: E402

HEX64 = re.compile(r"^[0-9a-f]{64}$")

SRC_DEFN = r"""schema: deterline.storyline/v2
patch_id: det_loc_sample
cjk: true
rooms:
  start: room_sample_start
  hall: room_sample_hall
npcs:
  guide:
    room: start
    object: obj_npc_marker
    x: 120
    y: 100
    prompt: "* 你好，旅人。& 要看看这里吗？&         Yes         No      \C "
    yes_text: "* 好的，这边请。/%%"
    no_text: "* 那再逛逛吧。/%%"
    once: true
  keeper:
    room: hall
    object: obj_npc_marker
    x: 180
    y: 140
    prompt: "* 灯还亮着，你听见潮声了吗？/%%"
    once: true
order:
  - npc:guide
  - npc:keeper
"""

ASCII_DEFN = r"""schema: deterline.storyline/v2
patch_id: det_loc_ascii
cjk: false
rooms:
  camp: room_sample_camp
npcs:
  scout:
    room: camp
    object: obj_npc_marker
    x: 140
    y: 120
    prompt: "* Hello, traveler.&         Yes         No      \C "
    yes_text: "* This way./%%"
    no_text: "* Take your time./%%"
    once: true
order:
  - npc:scout
"""

SRC_OLD_DEFN = SRC_DEFN.replace(
    "* 灯还亮着，你听见潮声了吗？/%%",
    "* 灯还亮着，外面起雾了吗？/%%")

EN_TEXTS = {
    "npc:guide:prompt":
        "* Hello, traveler.& Want to look around?&         Yes         No      "
        "\\C ",
    "npc:guide:yes_text": "* This way, please./%%",
    "npc:guide:no_text": "* Take another look./%%",
    "npc:keeper:prompt":
        "* The lamp still burns. Did you hear the tide?/%%",
}

ZH_TEXTS = {
    "npc:guide:prompt":
        "* 你好，旅人。& 要四处看看吗？&         Yes         No      \\C ",
    "npc:guide:yes_text": "* 这边请。/%%",
    "npc:guide:no_text": "* 再看看也好。/%%",
    "npc:keeper:prompt": "* 灯还亮着。你听见潮声了吗？/%%",
}

MIXED_TEXTS = {
    "npc:guide:prompt":
        "* 你好 traveler。& Want to look?&         Yes         No      \\C ",
    "npc:guide:yes_text": "* This way 这边请。/%%",
    "npc:guide:no_text": "* Take time 再看看。/%%",
    "npc:keeper:prompt": "* The lamp 还亮着，听见 tide 吗？/%%",
}


def _req(op, **fields):
    out = {
        "schema": localization.REQUEST_SCHEMA,
        "module": "localization",
        "op": op,
    }
    out.update(fields)
    return out


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _call(op, **fields):
    return localization.handle_request(_req(op, **fields))


def _edited_table(exported: dict, texts: dict, *, lang=None) -> dict:
    table = copy.deepcopy(exported)
    if lang is not None:
        table["lang"] = lang
    for entry in table["entries"]:
        entry["text"] = texts.get(entry["id"])
    return table


def _entry_map(table):
    return {e["id"]: e for e in table["entries"]}


class TestEnvelopeAndSchemas(unittest.TestCase):
    def test_schema_constants_and_ops(self):
        self.assertEqual(localization.REQUEST_SCHEMA,
                         "deterline.author-request/v1")
        self.assertEqual(localization.TEXT_TABLE_SCHEMA,
                         "deterline.text-table/v1")
        self.assertEqual(localization.MODULE, "localization")
        self.assertEqual(localization.OPS, (
            "export_table", "import_table", "merge_translation",
            "diff_export", "glossary_check", "source_refs", "split_notes",
            "separate_notes", "runtime_leak_check", "fallback_preview",
            "revision_ledger", "layout_check", "font_check", "marker_check",
            "preview_set", "asset_demand_report", "roundtrip"))
        for name in (
                "IMPORT_REPORT_SCHEMA", "DIFF_EXPORT_SCHEMA",
                "GLOSSARY_SCHEMA", "SOURCE_REFS_SCHEMA",
                "NOTES_TABLE_SCHEMA", "FALLBACK_SCHEMA",
                "REVISION_LEDGER_SCHEMA", "LAYOUT_SCHEMA", "FONT_SCHEMA",
                "MARKER_SCHEMA", "PREVIEW_SET_SCHEMA",
                "ASSET_DEMAND_SCHEMA", "ROUNDTRIP_SCHEMA"):
            val = getattr(localization, name)
            self.assertTrue(val.startswith("deterline."), name)
            self.assertIn("/v1", val, name)

    def test_success_envelope_and_determinism(self):
        req = _req("export_table", defn_text=SRC_DEFN, lang="en")
        req_before = copy.deepcopy(req)
        a = localization.handle_request(req)
        b = localization.handle_request(req)
        self.assertEqual(req, req_before, "纯函数不得修改请求对象")
        self.assertEqual(a, b, "同输入必须恒同输出")
        self.assertIs(a["ok"], True)
        self.assertEqual(a["module"], "localization")
        self.assertEqual(a["op"], "export_table")
        self.assertEqual(a["schema"], localization.TEXT_TABLE_SCHEMA)
        dumped = json.dumps(a, ensure_ascii=False)
        self.assertNotIn("/Users", dumped)
        self.assertNotIn("Desktop", dumped)
        self.assertNotIn("timestamp", dumped.lower())

    def test_invalid_requests_raise_validation_error(self):
        cases = [
            ("non-dict", ["not", "a", "request"]),
            ("missing schema", {"module": "localization",
                                "op": "export_table"}),
            ("wrong schema", {"schema": "deterline.other/v1",
                              "module": "localization",
                              "op": "export_table"}),
            ("wrong module", {"schema": localization.REQUEST_SCHEMA,
                              "module": "visual", "op": "export_table"}),
            ("unknown op", _req("no_such_op")),
            ("missing op", {"schema": localization.REQUEST_SCHEMA,
                            "module": "localization"}),
            ("unknown key", _req("export_table", defn_text=SRC_DEFN,
                                 bogus=1)),
            ("empty defn", _req("export_table", defn_text="   ")),
            ("non-str defn", _req("export_table", defn_text=123)),
            ("bad lang", _req("export_table", defn_text=SRC_DEFN,
                              lang="bad lang!")),
            ("both defn and files", _req(
                "export_table", defn_text=SRC_DEFN,
                files={"c1": SRC_DEFN})),
        ]
        for label, request in cases:
            with self.subTest(label=label):
                with self.assertRaises(errors.ValidationError) as ctx:
                    localization.handle_request(request)
                self.assertTrue(str(ctx.exception), "错误必须有中文定位消息")
                self.assertNotIn("/Users", str(ctx.exception))
        with self.assertRaises(errors.ValidationError) as ctx:
            localization.handle_request({"schema": localization.REQUEST_SCHEMA,
                                         "module": "localization",
                                         "op": "export_table",
                                         "defn_text": SRC_DEFN,
                                         "unknown": None})
        self.assertEqual(ctx.exception.__class__, errors.ValidationError)

    def test_nan_rejected_and_nodes_bounded(self):
        entry = [{"id": "npc:a:prompt", "text": "* x/%%"}]
        for label, width in (("nan", float("nan")),
                             ("inf", float("inf")),
                             ("neg_inf", float("-inf"))):
            with self.subTest(label=label):
                with self.assertRaises(errors.ValidationError) as ctx:
                    _call("layout_check", entries=entry, line_width=width)
                self.assertIn("非有限", str(ctx.exception))
        # JSON 超大指数 1e999 解析为 inf，同样在 envelope 非有限值守卫处拒绝
        raw_request = ('{"schema":"' + localization.REQUEST_SCHEMA +
                       '","module":"localization","op":"layout_check",'
                       '"entries":[{"id":"npc:a:prompt","text":"* x/%%"}],'
                       '"line_width":1e999}')
        with self.assertRaises(errors.ValidationError) as ctx:
            localization.handle_request(json.loads(raw_request))
        self.assertIn("非有限", str(ctx.exception))
        with self.assertRaises(errors.ValidationError):
            _call("export_table", files={"ch1": "not: [valid"})
        with self.assertRaises(errors.ValidationError):
            _call("export_table", files={"../escape": SRC_DEFN})


class TestMixedSourceInputs(unittest.TestCase):
    def test_defn_with_direct_sources_rejected(self):
        entries = [{"id": "npc:guide:prompt",
                    "source": "* 你好/%%",
                    "text": "* Hello/%%", "lang": "en"}]
        cases = [
            ("layout_check entries", "layout_check",
             {"defn_text": SRC_DEFN, "entries": entries}, "entries"),
            ("layout_check texts", "layout_check",
             {"defn_text": SRC_DEFN, "texts": ["* x/%%"]}, "texts"),
            ("font_check entries", "font_check",
             {"defn_text": SRC_DEFN, "entries": entries}, "entries"),
            ("asset_demand_report entries", "asset_demand_report",
             {"defn_text": SRC_DEFN, "entries": entries}, "entries"),
            ("source_refs entries", "source_refs",
             {"defn_text": SRC_DEFN, "entries": entries, "query": "Hello"},
             "entries"),
            ("source_refs files entries", "source_refs",
             {"files": {"c1": SRC_DEFN}, "entries": entries,
              "query": "Hello"}, "entries"),
            ("marker_check entries", "marker_check",
             {"defn_text": SRC_DEFN, "entries": entries}, "entries"),
            ("marker_check source target", "marker_check",
             {"defn_text": SRC_DEFN, "source": "* a/%%",
              "target": "* b/%%"}, "source/target"),
            ("preview_set entries", "preview_set",
             {"defn_text": SRC_DEFN, "entries": entries}, "entries"),
            ("glossary_check entries", "glossary_check",
             {"defn_text": SRC_DEFN, "entries": entries,
              "glossary": {"terms": [{"source": "x", "target": "y"}]}},
             "entries"),
            ("fallback_preview entries", "fallback_preview",
             {"defn_text": SRC_DEFN, "entries": entries,
              "target_lang": "en"}, "entries"),
            ("layout_check source_table", "layout_check",
             {"defn_text": SRC_DEFN, "source_table": {
                 "schema": localization.TEXT_TABLE_SCHEMA,
                 "entries": [{"id": "npc:guide:prompt",
                              "source": "* 你好/%%"}]}}, "source_table"),
            ("source_refs source_table", "source_refs",
             {"defn_text": SRC_DEFN, "source_table": {
                 "schema": localization.TEXT_TABLE_SCHEMA,
                 "entries": [{"id": "npc:guide:prompt",
                              "source": "* 你好/%%"}]},
              "query": "Hello"}, "source_table"),
        ]
        for label, op, fields, token in cases:
            with self.subTest(label=label):
                with self.assertRaises(errors.ValidationError) as ctx:
                    _call(op, **fields)
                msg = str(ctx.exception)
                self.assertIn(op, msg)
                self.assertIn("同时提供", msg)
                self.assertIn("defn_text/files", msg)
                self.assertIn(token, msg)
                self.assertNotIn("/Users", msg)

    def test_definition_plus_translation_table_still_allowed(self):
        table = {"entries": [{
            "id": "npc:guide:prompt",
            "text": "* Hello, traveler./%%",
            "lang": "en",
        }], "lang": "en"}
        layout = _call("layout_check", defn_text=SRC_DEFN,
                       translations=table)
        self.assertEqual(layout["summary"]["nodes"], 4)
        layout_table = _call("layout_check", defn_text=SRC_DEFN,
                             table=table)
        self.assertEqual(layout_table["summary"]["nodes"], 4)
        refs = _call("source_refs", defn_text=SRC_DEFN,
                     translations=table, query="Hello")
        self.assertEqual(refs["total"], 1)
        # source_table 作为独立底表来源仍合法
        source_table = {"schema": localization.TEXT_TABLE_SCHEMA,
                        "entries": [{
                            "id": "npc:guide:prompt",
                            "source": "* 你好，旅人。/%%",
                        }]}
        refs_st = _call("source_refs", source_table=source_table,
                        query="旅人", scope="source")
        self.assertEqual(refs_st["total"], 1)


class TestExportTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = _call("export_table", defn_text=SRC_DEFN, lang="en")

    def test_stable_ids_order_and_fields(self):
        t = self.table
        self.assertEqual(len(t["entries"]), 4)
        self.assertEqual(
            [e["id"] for e in t["entries"]],
            ["npc:guide:prompt", "npc:guide:yes_text",
             "npc:guide:no_text", "npc:keeper:prompt"])
        self.assertEqual(t["lang"], "en")
        self.assertEqual(t["source_lang"], "zh")
        self.assertEqual(t["patch_id"], "det_loc_sample")
        self.assertEqual([e["lang"] for e in t["entries"]], ["en"] * 4)
        self.assertTrue(all(e["text"] is None for e in t["entries"]))
        guide = t["entries"][0]
        self.assertEqual(guide["speaker"], "guide")
        self.assertEqual(guide["scene"], "start")
        self.assertEqual(guide["room"], "start")
        self.assertEqual(guide["room_name"], "room_sample_start")
        self.assertEqual(guide["field"], "prompt")
        self.assertEqual(t["summary"]["by_field"],
                         {"prompt": 2, "yes_text": 1, "no_text": 1})
        self.assertEqual(t["summary"]["marker_count"], 6)

    def test_source_sha256_marks_and_offsets(self):
        guide = self.table["entries"][0]
        source = guide["source"]
        self.assertIn("旅人", source)
        self.assertEqual(guide["source_sha256"], _sha(source))
        self.assertRegex(guide["source_sha256"], HEX64)
        self.assertEqual([m["sequence"] for m in guide["marks"]],
                         ["&", "&", "\\C"])
        first_amp = source.find("&")
        second_amp = source.find("&", first_amp + 1)
        ctrl_c = source.find("\\C")
        self.assertEqual([m["offset"] for m in guide["marks"]],
                         [first_amp, second_amp, ctrl_c])
        self.assertEqual(
            [m["kind"] for m in guide["marks"]],
            ["newline", "newline", "choice"])
        keeper = self.table["entries"][3]
        self.assertEqual([m["sequence"] for m in keeper["marks"]], ["/%%"])
        self.assertEqual(keeper["marks"][0]["offset"],
                         keeper["source"].find("/%%"))
        yes = self.table["entries"][1]
        self.assertEqual(yes["marks"], [{
            "offset": yes["source"].find("/%%"),
            "sequence": "/%%", "kind": "terminator",
        }])

    def test_source_context_room_order_neighbors(self):
        entries = self.table["entries"]
        guide = entries[0]
        ctx = guide["context"]
        self.assertEqual(ctx["room"], "start")
        self.assertEqual(ctx["room_name"], "room_sample_start")
        self.assertEqual(ctx["npc"], "guide")
        self.assertEqual(ctx["field"], "prompt")
        self.assertEqual(ctx["order_index"], 0)
        self.assertEqual(ctx["sequence"], 0)
        self.assertIsNone(ctx["prev_id"])
        self.assertIsNone(ctx["prev_summary"])
        self.assertEqual(ctx["next_id"], "npc:guide:yes_text")
        self.assertIn("好的", ctx["next_summary"])
        yes_ctx = entries[1]["context"]
        self.assertEqual(yes_ctx["prev_id"], "npc:guide:prompt")
        self.assertEqual(yes_ctx["next_id"], "npc:guide:no_text")
        no_ctx = entries[2]["context"]
        self.assertEqual(no_ctx["next_id"], "npc:keeper:prompt")
        self.assertEqual(no_ctx["next_summary"],
                         localization._summary_text(entries[3]["source"]))
        keeper_ctx = entries[3]["context"]
        self.assertEqual(keeper_ctx["room"], "hall")
        self.assertEqual(keeper_ctx["room_name"], "room_sample_hall")
        self.assertEqual(keeper_ctx["order_index"], 1)
        self.assertEqual(keeper_ctx["sequence"], 3)
        self.assertEqual(keeper_ctx["prev_id"], "npc:guide:no_text")
        self.assertIsNone(keeper_ctx["next_id"])

    def test_multi_file_project_chapters_and_lang(self):
        multi = _call("export_table",
                      files={"ch1": SRC_DEFN, "ch2": ASCII_DEFN})
        self.assertEqual(multi["lang"], "mixed")
        self.assertEqual(multi["source_lang"], "mixed")
        self.assertEqual(multi["chapters"], ["ch1", "ch2"])
        self.assertEqual(multi["patch_ids"],
                         ["det_loc_ascii", "det_loc_sample"])
        ids = [e["id"] for e in multi["entries"]]
        self.assertEqual(len(ids), 7)
        self.assertEqual(ids[0], "chapter:ch1:npc:guide:prompt")
        self.assertEqual(ids[4], "chapter:ch2:npc:scout:prompt")
        self.assertEqual([e["lang"] for e in multi["entries"]],
                         ["zh"] * 4 + ["en"] * 3)
        ctx = multi["entries"][4]["context"]
        self.assertEqual(ctx["chapter"], "ch2")
        self.assertEqual(ctx["room"], "camp")
        self.assertIsNone(ctx["prev_id"])
        self.assertEqual(ctx["next_id"], "chapter:ch2:npc:scout:yes_text")
        self.assertNotEqual(multi["entries"][3]["context"]["next_id"],
                            multi["entries"][4]["id"])

    def test_single_defn_chapter_label(self):
        labeled = _call("export_table", defn_text=SRC_DEFN, chapter="act1")
        self.assertEqual(labeled["chapters"], ["act1"])
        self.assertEqual(labeled["entries"][0]["chapter"], "act1")
        self.assertEqual(labeled["entries"][0]["id"], "npc:guide:prompt")
        self.assertEqual(labeled["entries"][0]["context"]["chapter"], "act1")


class TestImportMerge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exported = _call("export_table", defn_text=SRC_DEFN, lang="en")
        cls.edited = _edited_table(cls.exported, EN_TEXTS)

    def test_clean_import_all_translated(self):
        res = _call("import_table", defn_text=SRC_DEFN, lang="en",
                    table=self.edited)
        self.assertEqual(res["schema"], localization.IMPORT_REPORT_SCHEMA)
        self.assertIs(res["clean"], True)
        self.assertEqual(res["lang"], "en")
        self.assertEqual(res["matched"],
                         sorted(EN_TEXTS.keys()))
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["duplicate"], [])
        self.assertEqual(res["deprecated"], [])
        self.assertEqual(res["moved"], [])
        self.assertEqual(res["rewritten"], [])
        self.assertEqual(res["stale"], [])
        self.assertEqual(res["summary"]["updated"], 4)
        self.assertEqual(res["table"]["schema"],
                         localization.TEXT_TABLE_SCHEMA)
        by_id = _entry_map(res["table"])
        for eid, text in EN_TEXTS.items():
            self.assertEqual(by_id[eid]["text"], text)
            self.assertEqual(by_id[eid]["translation_status"], "updated")
            self.assertTrue(by_id[eid]["translated"])
            self.assertEqual(by_id[eid]["source_sha256"],
                             _sha(by_id[eid]["source"]))
        self.assertEqual(
            [m["sequence"] for m in by_id["npc:guide:prompt"]["marks"]],
            ["&", "&", "\\C"])

    def test_missing_duplicate_deprecated_classified(self):
        bad = copy.deepcopy(self.edited)
        by_id = _entry_map(bad)
        by_id["npc:guide:yes_text"]["text"] = ""
        dup = copy.deepcopy(by_id["npc:guide:prompt"])
        dup["text"] = "* Conflicting duplicate./%%"
        bad["entries"].append(dup)
        bad["entries"].append({"id": "npc:ghost:prompt",
                               "text": "* Ghost./%%",
                               "lang": "en"})
        res = _call("import_table", defn_text=SRC_DEFN, lang="en",
                    table=bad)
        self.assertIs(res["clean"], False)
        self.assertEqual([m["id"] for m in res["missing"]],
                         ["npc:guide:yes_text"])
        self.assertEqual(res["missing"][0]["reason"], "empty_text")
        self.assertIn("补齐", res["missing"][0]["remediation"])
        self.assertEqual(len(res["duplicate"]), 1)
        dupe = res["duplicate"][0]
        self.assertEqual(dupe["id"], "npc:guide:prompt")
        self.assertEqual(dupe["count"], 2)
        self.assertIs(dupe["conflict"], True)
        self.assertIn("重复行", dupe["remediation"])
        self.assertEqual([d["id"] for d in res["deprecated"]],
                         ["npc:ghost:prompt"])
        self.assertEqual(res["deprecated"][0]["origin"], "table")
        self.assertIn("deprecated", res["deprecated"][0]["reason"])
        self.assertIn("归档", res["deprecated"][0]["remediation"])
        merged_ids = set(_entry_map(res["table"]))
        self.assertNotIn("npc:ghost:prompt", merged_ids)
        self.assertEqual(
            _entry_map(res["table"])["npc:guide:prompt"]["translation_status"],
            "duplicate")

    def test_invalid_table_fail_closed(self):
        cases = [
            ([{"id": "bad-id", "text": "x"}], "id"),
            ([{"id": "npc:guide:prompt"}], "text"),
            ([{"id": "npc:guide:prompt", "text": 12}], "text"),
            (["not-a-row"], "必须是 JSON 对象"),
            ([{"id": "npc:guide:prompt", "text": "x",
               "lang": "bad lang!"}], "lang"),
            ([{"id": "npc:guide:prompt", "text": "x",
               "context": "not-object"}], "context"),
        ]
        for rows, needle in cases:
            with self.subTest(needle=needle):
                with self.assertRaises(errors.ValidationError) as ctx:
                    _call("import_table", defn_text=SRC_DEFN, lang="en",
                          table={"entries": rows, "lang": "en"})
                msg = str(ctx.exception)
                self.assertIn("table[0]", msg)
                self.assertIn(needle, msg)

    def test_moved_vs_rewritten_distinction(self):
        # moved：源文本不变，仅 context/位置变化
        old_moved = _edited_table(self.exported, EN_TEXTS)
        keeper_old = _entry_map(old_moved)["npc:keeper:prompt"]
        keeper_old["context"]["order_index"] = 7
        keeper_old["context"]["prev_id"] = "npc:guide:prompt"
        res_moved = _call("import_table", defn_text=SRC_DEFN, lang="en",
                          table=old_moved)
        self.assertEqual([m["id"] for m in res_moved["moved"]],
                         ["npc:keeper:prompt"])
        moved = res_moved["moved"][0]
        self.assertEqual(moved["old_context"]["order_index"], 7)
        self.assertEqual(moved["new_context"]["order_index"], 1)
        self.assertIn("上下文", moved["remediation"])
        self.assertEqual(res_moved["rewritten"], [])
        self.assertEqual(res_moved["stale"], [])
        self.assertEqual(
            _entry_map(res_moved["table"])["npc:keeper:prompt"][
                "translation_status"], "moved")
        self.assertTrue(
            _entry_map(res_moved["table"])["npc:keeper:prompt"][
                "needs_recheck"])
        self.assertEqual(res_moved["summary"]["moved"], 1)
        # rewritten / stale：旧源表 source/sha 与当前源不同
        old_export = _call("export_table", defn_text=SRC_OLD_DEFN, lang="en")
        old_export = _edited_table(old_export, {
            "npc:keeper:prompt": "* Old keeper translation./%%",
            "npc:guide:prompt": EN_TEXTS["npc:guide:prompt"],
            "npc:guide:yes_text": EN_TEXTS["npc:guide:yes_text"],
            "npc:guide:no_text": EN_TEXTS["npc:guide:no_text"],
        })
        old_keeper = _entry_map(old_export)["npc:keeper:prompt"]
        res_rew = _call("import_table", defn_text=SRC_DEFN, lang="en",
                        table=old_export)
        self.assertEqual([r["id"] for r in res_rew["rewritten"]],
                         ["npc:keeper:prompt"])
        rew = res_rew["rewritten"][0]
        self.assertIs(rew["stale"], True)
        self.assertEqual(rew["old_source"], "* 灯还亮着，外面起雾了吗？/%%")
        self.assertEqual(rew["new_source"],
                         "* 灯还亮着，你听见潮声了吗？/%%")
        self.assertEqual(rew["old_source_sha256"],
                         old_keeper["source_sha256"])
        self.assertNotEqual(rew["old_source_sha256"],
                            rew["new_source_sha256"])
        self.assertIn("重新翻译", rew["remediation"])
        self.assertEqual(res_rew["stale"], ["npc:keeper:prompt"])
        self.assertEqual(res_rew["moved"], [])
        self.assertIs(res_rew["clean"], False)
        self.assertEqual(res_rew["summary"]["rewritten"], 1)
        # 行内 source 与声明 sha 陈旧也不漏报 rewritten（以 source 实算）
        old_only = copy.deepcopy(self.edited)
        km = old_keeper["source"]
        old_only_row = _entry_map(old_only)["npc:keeper:prompt"]
        old_only_row["source"] = km
        # 故意不改 sha（保留当前源 sha），仍应识别为 rewritten
        res_only = _call("import_table", defn_text=SRC_DEFN, lang="en",
                         table=old_only)
        self.assertEqual([r["id"] for r in res_only["rewritten"]],
                         ["npc:keeper:prompt"])

    def test_merge_translation_preserves_base(self):
        base = _edited_table(self.exported, EN_TEXTS)
        base["entries"][0]["text"] = "BASE PROMPT"
        merged = _call("merge_translation", defn_text=SRC_DEFN,
                       base_table=base, lang="en",
                       table=[{"id": "npc:guide:prompt",
                               "text": "* NEW PROMPT./%%",
                               "lang": "en"}])
        self.assertEqual(merged["schema"],
                         localization.MERGE_REPORT_SCHEMA)
        self.assertEqual(merged["table"]["schema"],
                         localization.TEXT_TABLE_SCHEMA)
        self.assertIs(merged["clean"], True)
        by_id = _entry_map(merged["table"])
        self.assertEqual(by_id["npc:guide:prompt"]["text"],
                         "* NEW PROMPT./%%")
        self.assertEqual(by_id["npc:guide:prompt"]["translation_status"],
                         "updated")
        self.assertEqual(by_id["npc:guide:yes_text"]["text"],
                         EN_TEXTS["npc:guide:yes_text"])
        self.assertEqual(by_id["npc:keeper:prompt"]["translation_status"],
                         "unchanged")
        self.assertEqual(merged["missing"], [])
        self.assertEqual(merged["summary"]["matched"], 1)
        # 缺失行不被误删：base 文本保留且 status 仍 unchanged
        self.assertEqual(merged["summary"]["unchanged"], 3)

    def test_lang_selection_mixed_language_rows(self):
        rows = [
            {"id": "npc:guide:prompt", "text": "Hello", "lang": "en"},
            {"id": "npc:guide:prompt", "text": "Bonjour", "lang": "ja"},
        ]
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("import_table", defn_text=SRC_DEFN,
                  table={"entries": rows})
        self.assertIn("多语种", str(ctx.exception))
        res = _call("import_table", defn_text=SRC_DEFN, lang="en",
                    table={"entries": rows})
        self.assertEqual(res["matched"], ["npc:guide:prompt"])
        self.assertEqual(len(res["skipped_other_lang"]), 1)
        self.assertEqual(res["skipped_other_lang"][0]["lang"], "ja")
        self.assertEqual(
            _entry_map(res["table"])["npc:guide:prompt"]["text"], "Hello")
        self.assertEqual(res["summary"]["skipped_other_lang"], 1)


class TestDiffExport(unittest.TestCase):
    def _tables(self):
        old = _call("export_table", defn_text=SRC_DEFN, lang="en",
                    chapter="act1")
        new = copy.deepcopy(old)
        by_old = _entry_map(old)
        by_new = _entry_map(new)
        by_old["npc:guide:prompt"]["text"] = None
        gp = by_new["npc:guide:prompt"]
        gp["source"] = "* 改写后的提示/%%"
        gp["source_sha256"] = _sha(gp["source"])
        by_new["npc:guide:yes_text"]["text"] = "NEW YES"
        kp = by_new["npc:keeper:prompt"]
        kp["context"]["order_index"] = 5
        ghost = {
            "id": "npc:ghost:prompt",
            "npc": "ghost",
            "field": "prompt",
            "chapter": "act1",
            "room": "hall",
            "room_name": "room_sample_hall",
            "lang": "en",
            "source": "* Ghost./%%",
            "source_sha256": _sha("* Ghost./%%"),
            "text": None,
            "context": {
                "chapter": "act1", "room": "hall",
                "room_name": "room_sample_hall", "order_index": 2,
                "prev_id": "npc:keeper:prompt", "next_id": None,
            },
        }
        new["entries"].append(ghost)
        return old, new

    def test_diff_changes_context_neighbors(self):
        old, new = self._tables()
        res = _call("diff_export", old_table=old, new_table=new)
        self.assertEqual(res["schema"], localization.DIFF_EXPORT_SCHEMA)
        self.assertEqual(res["summary"]["compared"], 5)
        self.assertEqual(res["summary"]["selected"], 4)
        self.assertEqual(res["summary"]["added"], 1)
        self.assertEqual(res["summary"]["changed_source"], 1)
        self.assertEqual(res["summary"]["moved"], 1)
        self.assertEqual(res["summary"]["translation_changed"], 1)
        by_id = {e["id"]: e for e in res["entries"]}
        self.assertEqual(by_id["npc:guide:prompt"]["change"],
                         "changed_source")
        self.assertIs(by_id["npc:guide:prompt"]["source_changed"], True)
        self.assertEqual(by_id["npc:guide:yes_text"]["change"],
                         "translation_changed")
        self.assertEqual(by_id["npc:keeper:prompt"]["change"], "moved")
        self.assertEqual(by_id["npc:ghost:prompt"]["change"], "added")
        self.assertIsNone(by_id["npc:ghost:prompt"]["old"])
        yes_item = by_id["npc:guide:yes_text"]
        self.assertEqual(yes_item["context"]["room"], "start")
        self.assertEqual(yes_item["context"]["order_index"], 0)
        self.assertTrue(yes_item["neighbors"]["prev"]["present"])
        self.assertEqual(yes_item["neighbors"]["prev"]["id"],
                         "npc:guide:prompt")
        self.assertEqual(yes_item["neighbors"]["next"]["id"],
                         "npc:guide:no_text")
        self.assertIn("好的", by_id["npc:guide:prompt"]["neighbors"]["next"][
            "summary"])
        self.assertEqual(yes_item["neighbors"]["prev"]["summary"],
                         localization._summary_text("* 改写后的提示/%%"))
        self.assertIs(res["context_retained"], True)
        self.assertEqual(by_id["npc:guide:yes_text"]["old"]["text"], None)
        self.assertEqual(by_id["npc:guide:yes_text"]["new"]["text"],
                         "NEW YES")

    def test_diff_filters_by_chapter_and_lang(self):
        old, new = self._tables()
        full = _call("diff_export", old_table=old, new_table=new,
                     chapter="act1", lang="en")
        self.assertEqual(full["summary"]["selected"], 4)
        self.assertEqual(
            [e["id"] for e in full["entries"]],
            ["npc:ghost:prompt", "npc:guide:prompt",
             "npc:guide:yes_text", "npc:keeper:prompt"])
        other_chapter = _call("diff_export", old_table=old, new_table=new,
                              chapter="act2")
        self.assertEqual(other_chapter["entries"], [])
        self.assertEqual(other_chapter["summary"]["selected"], 0)
        self.assertTrue(other_chapter["entries"] == [])
        other_lang = _call("diff_export", old_table=old, new_table=new,
                           lang="zh")
        self.assertEqual(other_lang["entries"], [])
        self.assertEqual(other_lang["summary"]["selected"], 0)
        unchanged = _call("diff_export", old_table=old, new_table=new,
                          include_unchanged=True)
        self.assertEqual(unchanged["summary"]["selected"], 5)
        self.assertEqual(unchanged["summary"]["unchanged"], 1)
        same = _call("diff_export", new_table=new, old_table=new)
        self.assertEqual(same["entries"], [])
        self.assertEqual(same["summary"]["compared"], 5)
        self.assertTrue(same["entries"] == [])

    def test_diff_defn_text_sides_and_lang_filter(self):
        res = _call("diff_export", old_defn_text=SRC_DEFN,
                    new_defn_text=SRC_OLD_DEFN, lang="zh")
        self.assertEqual(res["schema"], localization.DIFF_EXPORT_SCHEMA)
        self.assertEqual(res["summary"]["selected"], 1)
        self.assertEqual(res["entries"][0]["id"], "npc:keeper:prompt")
        self.assertEqual(res["entries"][0]["change"], "changed_source")
        self.assertRegex(res["old_sha256"], HEX64)
        self.assertRegex(res["new_sha256"], HEX64)
        self.assertNotEqual(res["old_sha256"], res["new_sha256"])
        res_en = _call("diff_export", old_defn_text=SRC_DEFN,
                       new_defn_text=SRC_OLD_DEFN, lang="en")
        self.assertEqual(res_en["entries"], [])
        self.assertEqual(res_en["summary"]["selected"], 0)


class TestGlossaryAndSourceRefs(unittest.TestCase):
    def _entries(self):
        return [
            {
                "id": "npc:guide:prompt",
                "source": "你好，旅人。灯还亮着。",
                "text": "Hello, traveler. The light is on.",
                "lang": "en",
            },
            {
                "id": "npc:keeper:prompt",
                "source": "潮声响起。",
                "text": "The waves sound.",
                "lang": "en",
            },
            {
                "id": "npc:x:prompt",
                "source": "无关文本。",
                "text": "The lamp glows.",
                "lang": "en",
            },
        ]

    def test_glossary_hits_conflicts_unused(self):
        terms = [
            {"source": "旅人", "target": "traveler", "note": "主角称呼"},
            {"source": "灯", "target": "lamp"},
            {"source": "潮声", "target": "tide"},
            {"source": "未用词", "target": "never"},
        ]
        res = _call("glossary_check", entries=self._entries(),
                    glossary={"terms": terms})
        self.assertEqual(res["schema"], localization.GLOSSARY_SCHEMA)
        self.assertEqual(res["summary"]["terms"], 4)
        self.assertEqual(res["summary"]["rows"], 3)
        self.assertEqual(len(res["hits"]), 1)
        hit = res["hits"][0]
        self.assertEqual(hit["id"], "npc:guide:prompt")
        self.assertEqual(hit["term_source"], "旅人")
        self.assertEqual(hit["term_target"], "traveler")
        self.assertEqual(hit["source_offsets"],
                         ["你好，旅人。灯还亮着。".find("旅人")])
        self.assertEqual(
            hit["target_offsets"],
            ["Hello, traveler. The light is on.".find("traveler")])
        self.assertEqual(hit["kind"], "hit")
        kinds = [c["kind"] for c in res["conflicts"]]
        self.assertIn("term_missing", kinds)
        self.assertIn("unexpected_target", kinds)
        lamp = next(c for c in res["conflicts"]
                    if c.get("term_source") == "灯"
                    and c["kind"] == "term_missing")
        self.assertEqual(lamp["id"], "npc:guide:prompt")
        self.assertEqual(lamp["expected_target"], "lamp")
        self.assertIn("统一译名", lamp["remediation"])
        unexpected = next(c for c in res["conflicts"]
                          if c["kind"] == "unexpected_target"
                          and c.get("term_source") == "灯")
        self.assertEqual(unexpected["id"], "npc:x:prompt")
        self.assertEqual(unexpected["target_offsets"],
                         ["The lamp glows.".find("lamp")])
        self.assertEqual([u["source"] for u in res["unused"]], ["未用词"])
        self.assertEqual(res["unused"][0]["reason"],
                         "源文与译文均未命中该术语")
        self.assertEqual(res["summary"]["hits"], 1)
        self.assertEqual(res["summary"]["unused"], 1)
        # 冲突术语定义
        conflict_terms = [
            {"source": "旅人", "target": "traveler", "lang": "en"},
            {"source": "旅人", "target": "voyager", "lang": "en"},
        ]
        res2 = _call("glossary_check", entries=self._entries(),
                     glossary={"terms": conflict_terms})
        self.assertEqual(res2["summary"]["glossary_conflicts"], 1)
        gc = res2["glossary_conflicts"][0]
        self.assertEqual(gc["kind"], "glossary_conflict")
        self.assertEqual(gc["targets"], ["traveler", "voyager"])
        self.assertEqual(gc["term_lang"], "en")

    def test_glossary_with_defn_and_query_refs(self):
        table = _edited_table(
            _call("export_table", defn_text=SRC_DEFN, lang="en"),
            {"npc:guide:prompt": EN_TEXTS["npc:guide:prompt"],
             "npc:guide:yes_text": EN_TEXTS["npc:guide:yes_text"],
             "npc:guide:no_text": EN_TEXTS["npc:guide:no_text"],
             "npc:keeper:prompt": EN_TEXTS["npc:keeper:prompt"]}, lang="en")
        res = _call("glossary_check", defn_text=SRC_DEFN,
                    translations=table,
                    glossary={"terms": [{"source": "旅人",
                                         "target": "traveler"}]},
                    query="旅人")
        self.assertEqual(len(res["hits"]), 1)
        self.assertEqual(res["hits"][0]["lang"], "en")
        refs = res["source_refs"]
        self.assertEqual(refs["schema"], localization.SOURCE_REFS_SCHEMA)
        source_refs = refs["by_query"]["旅人"]
        self.assertGreaterEqual(len(source_refs), 1)
        src_ref = next(r for r in source_refs
                       if r["text_kind"] == "source")
        self.assertEqual(src_ref["npc"], "guide")
        self.assertEqual(src_ref["field"], "prompt")
        prompt = _call("export_table", defn_text=SRC_DEFN)["entries"][0][
            "source"]
        self.assertEqual(src_ref["offset"], prompt.find("旅人"))
        self.assertEqual(src_ref["snippet"]["mark"], "旅人")

    def test_source_refs_word_to_all_nodes(self):
        res = _call("source_refs", defn_text=SRC_DEFN, query="旅人",
                    scope="source")
        self.assertEqual(res["schema"], localization.SOURCE_REFS_SCHEMA)
        self.assertEqual(res["queries"], ["旅人"])
        self.assertEqual(res["total"], 1)
        ref = res["refs"][0]
        self.assertEqual(ref["npc"], "guide")
        self.assertEqual(ref["field"], "prompt")
        prompt = _call("export_table", defn_text=SRC_DEFN)["entries"][0][
            "source"]
        self.assertEqual(ref["offset"], prompt.find("旅人"))
        self.assertEqual(ref["length"], 2)
        self.assertEqual(ref["text_kind"], "source")
        self.assertEqual(ref["lang"], "zh")
        self.assertEqual(ref["snippet"]["before"], "* 你好，")
        self.assertEqual(ref["snippet"]["mark"], "旅人")
        # 译文同源引用：same word / variant in translation
        table = _edited_table(
            _call("export_table", defn_text=SRC_DEFN, lang="en"),
            {"npc:guide:prompt": EN_TEXTS["npc:guide:prompt"]}, lang="en")
        res_both = _call("source_refs", defn_text=SRC_DEFN,
                         translations=table,
                         queries=["旅人", "traveler"], scope="both")
        self.assertEqual(res_both["summary"]["per_query"]["旅人"], 1)
        self.assertEqual(res_both["summary"]["per_query"]["traveler"], 1)
        tr = res_both["by_query"]["traveler"][0]
        self.assertEqual(tr["text_kind"], "translation")
        self.assertEqual(tr["npc"], "guide")
        self.assertEqual(tr["field"], "prompt")
        self.assertEqual(tr["offset"],
                         EN_TEXTS["npc:guide:prompt"].find("traveler"))
        self.assertEqual(tr["lang"], "en")
        only_tr = _call("source_refs", defn_text=SRC_DEFN,
                        translations=table, query="旅人",
                        scope="translation")
        self.assertEqual(only_tr["total"], 0)
        only_src = _call("source_refs", defn_text=SRC_DEFN,
                         translations=table, query="旅人", scope="source")
        self.assertEqual(only_src["total"], 1)
        # 多次出现节点 / 排序与语言过滤
        entries = {"id": "npc:a:prompt", "source": "灯灯灯",
                   "text": "lamp lamp", "lang": "en"}
        res_entries = _call("source_refs", entries=[entries], query="灯",
                            scope="source")
        self.assertEqual(res_entries["by_query"]["灯"][0]["offset"], 0)
        self.assertEqual(
            [r["offset"] for r in res_entries["by_query"]["灯"]],
            [0, 1, 2])
        res_lang = _call("source_refs", entries=[entries], query="lamp",
                         scope="translation", lang="en")
        self.assertEqual(res_lang["total"], 2)
        self.assertEqual(
            [r["offset"] for r in res_lang["by_query"]["lamp"]],
            [0, 5])
        with self.assertRaises(errors.ValidationError):
            _call("source_refs", entries=[entries], queries=[])


class TestNotes(unittest.TestCase):
    def _entries(self):
        return [
            {"id": "npc:guide:prompt", "text": "runtime prompt",
             "source": "runtime prompt",
             "notes": "TODO: 稍后统一称呼"},
            {"id": "npc:guide:yes_text", "text": "runtime yes",
             "source": "runtime yes",
             "notes": ["备注A", "备注B"]},
            {"id": "npc:guide:no_text", "text": "runtime no",
             "source": "runtime no"},
        ]

    def test_split_and_separate_notes(self):
        split = _call("split_notes", entries=self._entries())
        sep = _call("separate_notes", entries=self._entries())
        strip_op = lambda r: {k: v for k, v in r.items() if k != "op"}
        self.assertEqual(strip_op(split), strip_op(sep))
        self.assertEqual(split["op"], "split_notes")
        self.assertEqual(sep["op"], "separate_notes")
        self.assertEqual(split["schema"], localization.NOTES_SPLIT_SCHEMA)
        self.assertEqual(sep["schema"], localization.NOTES_SPLIT_SCHEMA)
        self.assertEqual(split["summary"]["runtime_count"], 3)
        self.assertEqual(split["summary"]["notes_count"], 2)
        self.assertEqual(split["summary"]["notes_removed"], 2)
        for rt in split["runtime_entries"]:
            self.assertNotIn("notes", rt)
        self.assertEqual(split["runtime_entries"][0]["text"], "runtime prompt")
        self.assertEqual(split["runtime_entries"][0]["source"],
                         "runtime prompt")
        notes_by_id = {n["id"]: n for n in split["notes"]}
        self.assertEqual(notes_by_id["npc:guide:prompt"]["notes"],
                         "TODO: 稍后统一称呼")
        self.assertEqual(notes_by_id["npc:guide:yes_text"]["notes"],
                         ["备注A", "备注B"])
        self.assertEqual(split["notes_table"]["schema"],
                         localization.NOTES_TABLE_SCHEMA)
        self.assertEqual(sep["notes_table"]["schema"],
                         localization.NOTES_TABLE_SCHEMA)
        self.assertEqual(len(split["notes_table"]["entries"]), 2)
        # 无 notes：原条目不变
        self.assertEqual(
            split["runtime_entries"][2],
            {"id": "npc:guide:no_text", "text": "runtime no",
             "source": "runtime no"})

    def test_runtime_leak_check_clean_and_leaks(self):
        split = _call("split_notes", entries=self._entries())
        clean = _call("runtime_leak_check",
                      runtime_entries=split["runtime_entries"],
                      notes_table=split["notes_table"])
        self.assertEqual(clean["schema"], localization.RUNTIME_LEAK_SCHEMA)
        self.assertIs(clean["clean"], True)
        self.assertEqual(clean["leaks"], [])
        self.assertEqual(clean["summary"]["notes_checked"], 3)
        leak_runtime = [
            {"id": "npc:guide:prompt",
             "text": "runtime text 备注A leak", "source": "clean"},
            {"id": "npc:guide:yes_text", "text": "inline",
             "source": "inline", "notes": "still here"},
        ]
        leak = _call("runtime_leak_check",
                     runtime_entries=leak_runtime,
                     notes_table=split["notes_table"])
        self.assertIs(leak["clean"], False)
        kinds = {x["kind"] for x in leak["leaks"]}
        self.assertIn("inline_notes_field", kinds)
        self.assertIn("note_text_in_runtime", kinds)
        text_leak = next(x for x in leak["leaks"]
                         if x["kind"] == "note_text_in_runtime")
        self.assertEqual(text_leak["id"], "npc:guide:prompt")
        self.assertEqual(text_leak["field"], "text")
        self.assertEqual(text_leak["offset"],
                         "runtime text 备注A leak".find("备注A"))
        self.assertEqual(text_leak["note"], "备注A")
        self.assertIn("删除", text_leak["remediation"])
        inline = next(x for x in leak["leaks"]
                      if x["kind"] == "inline_notes_field")
        self.assertEqual(inline["id"], "npc:guide:yes_text")
        self.assertEqual(inline["field"], "notes")
        self.assertEqual(leak["summary"]["leak_count"], len(leak["leaks"]))

    def test_runtime_leak_check_limits_fail_closed(self):
        max_entries = localization.MAX_RUNTIME_LEAK_ENTRIES
        max_notes = localization.MAX_RUNTIME_LEAK_NOTES
        with self.subTest(limit="entries"):
            too_many_entries = [
                {"id": f"node:{i}", "text": "clean"}
                for i in range(max_entries + 1)
            ]
            with self.assertRaises(errors.ValidationError) as ctx:
                _call("runtime_leak_check",
                      runtime_entries=too_many_entries)
            msg = str(ctx.exception)
            self.assertIn("runtime_leak_check", msg)
            self.assertIn("超过上限", msg)
            self.assertIn("runtime entries", msg)
        with self.subTest(limit="notes"):
            too_many_notes = [
                {"id": f"note:{i}", "notes": f"备注{i}"}
                for i in range(max_notes + 1)
            ]
            with self.assertRaises(errors.ValidationError) as ctx:
                _call("runtime_leak_check",
                      entries=[{"id": "node:0", "text": "clean"}],
                      notes_table={"entries": too_many_notes})
            msg = str(ctx.exception)
            self.assertIn("runtime_leak_check", msg)
            self.assertIn("超过上限", msg)
            self.assertIn("notes", msg)
        for count in (1500, 2500):
            with self.subTest(limit="comparisons", count=count):
                entries = [
                    {"id": f"node:{i}", "text": "clean"}
                    for i in range(count)
                ]
                notes = [
                    {"id": f"note:{i}", "notes": f"备注{i}"}
                    for i in range(count)
                ]
                started = time.perf_counter()
                with self.assertRaises(errors.ValidationError) as ctx:
                    _call("runtime_leak_check", runtime_entries=entries,
                          notes_table={"entries": notes})
                elapsed = time.perf_counter() - started
                msg = str(ctx.exception)
                self.assertIn("runtime_leak_check", msg)
                self.assertIn("超过上限", msg)
                self.assertIn("比较次数", msg)
                self.assertLess(elapsed, 1.0, "超限应在定界内快速拒绝")

    def test_runtime_leak_check_within_limits_normal_result(self):
        # 恰好达到 entries×notes 比较次数上限内：正常返回且不泄漏
        entries = [
            {"id": f"node:{i}", "text": "clean runtime text"}
            for i in range(100)
        ]
        notes = [
            {"id": f"note:{i}", "notes": f"备注{i}"}
            for i in range(1000)
        ]
        request = _req(
            "runtime_leak_check", runtime_entries=entries,
            notes_table={"entries": notes})
        res = _call("runtime_leak_check", runtime_entries=entries,
                    notes_table={"entries": notes})
        self.assertEqual(res["schema"], localization.RUNTIME_LEAK_SCHEMA)
        self.assertIs(res["clean"], True)
        self.assertEqual(res["leaks"], [])
        self.assertEqual(res["summary"], {
            "runtime_entries": 100,
            "notes_checked": 1000,
            "leak_count": 0,
        })
        self.assertEqual(len(res["notes_checked"]), 1000)
        # 同输入确定性
        again = localization.handle_request(copy.deepcopy(request))
        self.assertEqual(res, again)


class TestFallbackPreview(unittest.TestCase):
    def test_target_fallback_source_and_overrides(self):
        translations = {
            "en": [
                {"id": "npc:guide:prompt",
                 "text": EN_TEXTS["npc:guide:prompt"]},
            ],
            "zh": [
                {"id": "npc:guide:prompt", "text": "* 中文备选/" + "%%"},
                {"id": "npc:guide:no_text", "text": "* 再看看也好。/%%"},
            ],
            "ja": [
                {"id": "npc:ghost:prompt", "text": "* ゴースト/%%"},
            ],
        }
        res = _call("fallback_preview", defn_text=SRC_DEFN,
                    target_lang="en", fallback_lang="zh",
                    translations=translations,
                    overrides=[{"id": "npc:guide:yes_text",
                                "lang": "en",
                                "text": "* Override yes./%%"}])
        self.assertEqual(res["schema"], localization.FALLBACK_SCHEMA)
        self.assertEqual(res["lang"], "en")
        self.assertEqual(res["chain"], ["en", "zh"])
        self.assertEqual([r["role"] for r in res["rules"]],
                         ["target", "fallback", "source"])
        self.assertEqual(res["summary"], {
            "total": 4, "target": 1, "fallback": 1,
            "source": 1, "override": 1,
        })
        by_id = {e["id"]: e for e in res["entries"]}
        gp = by_id["npc:guide:prompt"]
        self.assertEqual(gp["source_used"], "target")
        self.assertEqual(gp["resolved_lang"], "en")
        self.assertEqual(gp["effective_text"], EN_TEXTS["npc:guide:prompt"])
        self.assertEqual(gp["target_text"], EN_TEXTS["npc:guide:prompt"])
        self.assertTrue(gp["resolved_lang"] == "en")
        no = by_id["npc:guide:no_text"]
        self.assertEqual(no["source_used"], "fallback")
        self.assertEqual(no["resolved_lang"], "zh")
        self.assertEqual(no["effective_text"], "* 再看看也好。/%%")
        self.assertIsNone(no["target_text"])
        self.assertEqual(no["fallback_text"], "* 再看看也好。/%%")
        keeper = by_id["npc:keeper:prompt"]
        self.assertEqual(keeper["source_used"], "source")
        self.assertEqual(keeper["effective_text"],
                         "* 灯还亮着，你听见潮声了吗？/%%")
        self.assertEqual(keeper["resolved_lang"], "zh")
        self.assertIsNone(keeper["target_text"])
        yes = by_id["npc:guide:yes_text"]
        self.assertEqual(yes["source_used"], "override")
        self.assertIs(yes["override_applied"], True)
        self.assertEqual(yes["effective_text"], "* Override yes./%%")
        self.assertEqual(yes["override_text"], "* Override yes./%%")
        self.assertEqual(yes["resolved_lang"], "en")
        self.assertEqual([d["id"] for d in res["deprecated"]],
                         ["npc:ghost:prompt"])
        # 无 fallback：缺失目标直接回退 source
        res_src = _call("fallback_preview", defn_text=SRC_DEFN,
                        target_lang="en", translations={"en": [
                            {"id": "npc:guide:prompt",
                             "text": EN_TEXTS["npc:guide:prompt"]}]})
        self.assertEqual(res_src["chain"], ["en"])
        self.assertEqual(res_src["summary"]["source"], 3)
        self.assertEqual(res_src["summary"]["target"], 1)
        # 映射形式覆盖 + 未知覆盖 ID 拒绝
        res_map = _call("fallback_preview", defn_text=SRC_DEFN,
                        target_lang="en",
                        overrides={"npc:keeper:prompt": {
                            "en": "* Map override./%%"}})
        self.assertEqual(
            {e["id"]: e for e in res_map["entries"]}[
                "npc:keeper:prompt"]["source_used"], "override")
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("fallback_preview", defn_text=SRC_DEFN,
                  target_lang="en",
                  overrides=[{"id": "npc:missing:prompt", "text": "x"}])
        self.assertIn("未知节点", str(ctx.exception))


class TestRevisionLedger(unittest.TestCase):
    def test_changed_source_moved_unchanged_and_replay(self):
        res = _call("revision_ledger", old_defn_text=SRC_DEFN,
                    new_defn_text=SRC_OLD_DEFN)
        self.assertEqual(res["schema"],
                         localization.REVISION_LEDGER_SCHEMA)
        self.assertRegex(res["old_source_sha256"], HEX64)
        self.assertRegex(res["new_source_sha256"], HEX64)
        self.assertRegex(res["old_table_sha256"], HEX64)
        self.assertRegex(res["new_table_sha256"], HEX64)
        self.assertEqual(res["old_defn_sha256"], _sha(SRC_DEFN))
        self.assertEqual(res["new_defn_sha256"], _sha(SRC_OLD_DEFN))
        self.assertNotEqual(res["old_source_sha256"],
                            res["new_source_sha256"])
        self.assertEqual(res["recheck_ids"], ["npc:keeper:prompt"])
        by_id = {r["id"]: r for r in res["rows"]}
        self.assertEqual(by_id["npc:keeper:prompt"]["status"],
                         "changed_source")
        self.assertIs(by_id["npc:keeper:prompt"]["needs_recheck"], True)
        self.assertEqual(by_id["npc:guide:prompt"]["status"], "unchanged")
        self.assertEqual(by_id["npc:guide:yes_text"]["status"], "unchanged")
        self.assertEqual(by_id["npc:guide:no_text"]["status"], "unchanged")
        self.assertEqual(res["summary"]["changed_source"], 1)
        self.assertEqual(res["summary"]["moved"], 0)
        self.assertEqual(res["summary"]["unchanged"], 3)
        self.assertEqual(res["summary"]["recheck"], 1)
        self.assertRegex(res["ledger_sha256"], HEX64)
        self.assertIs(res["replay"]["deterministic"], True)
        self.assertEqual(res["replay"]["ledger_sha256"],
                         res["ledger_sha256"])
        # 重放
        replay = localization.replay_ledger(res)
        self.assertIs(replay["replayed"], True)
        self.assertIs(replay["replay_ok"], True)
        self.assertEqual(replay["ledger_sha256"], res["ledger_sha256"])
        self.assertEqual(replay["recheck_ids"], ["npc:keeper:prompt"])
        via_op = _call("revision_ledger", ledger=res)
        self.assertIs(via_op["replayed"], True)
        self.assertIs(via_op["replay_ok"], True)
        self.assertEqual(via_op["ledger_sha256"], res["ledger_sha256"])
        again = _call("revision_ledger", old_defn_text=SRC_DEFN,
                      new_defn_text=SRC_OLD_DEFN)
        self.assertEqual(res, again)
        # 篡改 ledger 可被重放检出
        tampered = copy.deepcopy(res)
        for row in tampered["rows"]:
            if row["status"] == "changed_source":
                row["status"] = "unchanged"
                break
        bad_replay = localization.replay_ledger(tampered)
        self.assertIs(bad_replay["replay_ok"], False)
        mismatch_kinds = {m["kind"] for m in bad_replay["mismatches"]}
        self.assertIn("ledger_sha256_mismatch", mismatch_kinds)

    def test_moved_and_identical_tables(self):
        old = _edited_table(
            _call("export_table", defn_text=SRC_DEFN, lang="en"),
            EN_TEXTS, lang="en")
        new = copy.deepcopy(old)
        _entry_map(new)["npc:keeper:prompt"]["context"]["order_index"] = 5
        _entry_map(new)["npc:keeper:prompt"]["context"]["room"] = "hall"
        moved = _call("revision_ledger", old_table=old, new_table=new)
        by_id = {r["id"]: r for r in moved["rows"]}
        self.assertEqual(by_id["npc:keeper:prompt"]["status"], "moved")
        self.assertIs(by_id["npc:keeper:prompt"]["needs_recheck"], True)
        self.assertEqual(moved["recheck_ids"], ["npc:keeper:prompt"])
        self.assertEqual(moved["summary"]["moved"], 1)
        self.assertEqual(moved["summary"]["changed_source"], 0)
        self.assertEqual(moved["summary"]["unchanged"], 3)
        self.assertEqual(moved["old_source_sha256"],
                         moved["new_source_sha256"])
        self.assertNotEqual(moved["old_table_sha256"],
                            moved["new_table_sha256"])
        same = _call("revision_ledger", old_table=old,
                     new_table=copy.deepcopy(old))
        self.assertEqual(same["recheck_ids"], [])
        self.assertEqual(same["summary"]["moved"], 0)
        self.assertEqual(same["summary"]["changed_source"], 0)
        self.assertEqual(same["summary"]["unchanged"], 4)
        self.assertEqual(same["old_table_sha256"],
                         same["new_table_sha256"])
        with self.assertRaises(errors.ValidationError):
            _call("revision_ledger", old_defn_text=SRC_DEFN)


class TestLayoutFont(unittest.TestCase):
    def test_long_chinese_overflow_wrap_suggestion_preserves_raw(self):
        raw = "* " + "好" * 30 + "/%%"
        res = _call("layout_check",
                    entries=[{"id": "npc:poet:prompt", "text": raw,
                              "source": raw, "lang": "zh"}],
                    glyph_chars="好")
        self.assertEqual(res["schema"], localization.LAYOUT_SCHEMA)
        self.assertEqual(res["summary"]["nodes"], 1)
        node = res["nodes"][0]
        self.assertEqual(node["raw"], raw)
        self.assertIs(node["raw_preserved"], True)
        self.assertEqual(node["language"], "zh")
        self.assertEqual(node["font"], "typer31_cjk")
        self.assertEqual(node["line_width"], 23)
        self.assertIs(node["overflow"], True)
        self.assertEqual(node["overflow_lines"], 1)
        self.assertEqual(node["page_count"], 1)
        self.assertEqual(node["max_line_length"], 32)
        self.assertEqual(node["text_source"], "translation")
        line = node["pages"][0]["lines"][0]
        self.assertTrue(line["overflow"])
        self.assertEqual(line["missing_glyphs"], [])
        wrap = node["wrap"]
        self.assertIs(wrap["applied"], True)
        self.assertEqual(wrap["mode"], "b03-wrap")
        self.assertEqual(wrap["overflow_lines"], 0)
        self.assertIs(wrap["changed"], True)
        wrap_lines = [ln for pg in wrap["pages"] for ln in pg["lines"]]
        self.assertGreaterEqual(len(wrap_lines), 2)
        self.assertTrue(all(ln["length"] <= 23 for ln in wrap_lines))
        self.assertTrue(all(not ln["overflow"] for ln in wrap_lines))
        self.assertEqual(sum(ln["visible_text"].count("好")
                             for ln in wrap_lines), 30)
        self.assertIsNotNone(node["suggestion"])
        sug = node["suggestion"]
        self.assertIn("B03", sug["basis"])
        self.assertEqual(sug["line_width"], 23)
        self.assertEqual(sug["overflow_lines_after"], 0)
        self.assertIs(sug["changed"], True)
        self.assertIs(sug["raw_preserved"], True)
        self.assertEqual(sug["wrapped_text"].count("好"), 30)
        self.assertTrue(node["hints"])
        self.assertIn("保留", " ".join(node["hints"]))
        self.assertEqual(node["raw"], raw, "raw 不得被建议折行替换")

    def test_line_width_toggles_and_pages(self):
        raw = "* " + "好" * 30 + "/%%"
        narrow = _call("layout_check",
                       entries=[{"id": "npc:p:prompt", "text": raw,
                                 "lang": "zh"}],
                       glyph_chars="好", line_width=10)
        n = narrow["nodes"][0]
        self.assertEqual(n["line_width"], 10)
        self.assertIs(n["overflow"], True)
        self.assertIsNotNone(n["suggestion"])
        wide = _call("layout_check",
                     entries=[{"id": "npc:p:prompt", "text": raw,
                               "lang": "zh"}],
                     glyph_chars="好", line_width=100)
        w = wide["nodes"][0]
        self.assertEqual(w["line_width"], 100)
        self.assertIs(w["overflow"], False)
        self.assertIsNone(w["suggestion"])
        self.assertIs(w["wrap"]["changed"], False)
        self.assertEqual(w["raw"], raw)
        paged_raw = "* 第一页& 第二页/ 第三页/%%"
        paged = _call("layout_check",
                      entries=[{"id": "npc:p:prompt", "text": paged_raw,
                                "lang": "zh"}],
                      glyph_chars="第一页第二三")
        node = paged["nodes"][0]
        self.assertEqual(node["page_count"], 2)
        self.assertEqual(node["pages"][0]["terminator"], "/")
        self.assertEqual(node["pages"][1]["terminator"], "/%%")
        self.assertEqual(node["line_count"], 3)
        self.assertTrue(any("分页" in h for h in node["hints"]))
        self.assertEqual(node["raw"], paged_raw)

    def test_layout_source_from_defn(self):
        res = _call("layout_check", defn_text=SRC_DEFN, mode="source")
        self.assertEqual(res["summary"]["nodes"], 4)
        self.assertEqual([n["id"] for n in res["nodes"]],
                         ["npc:guide:prompt", "npc:guide:yes_text",
                          "npc:guide:no_text", "npc:keeper:prompt"])
        self.assertEqual(res["mode"], "source")
        n0 = res["nodes"][0]
        self.assertEqual(n0["text_source"], "source")
        self.assertEqual(n0["raw"],
                         "* 你好，旅人。& 要看看这里吗？&         Yes         "
                         "No      \\C ")
        self.assertIs(n0["raw_preserved"], True)
        self.assertTrue(all(n["text_source"] == "source"
                            for n in res["nodes"]))
        self.assertTrue(all(n["raw"] == n["source"] for n in res["nodes"]))
        with self.assertRaises(errors.ValidationError):
            _call("layout_check", defn_text=SRC_DEFN, mode="bogus")

    def test_font_check_missing_glyphs_and_unknown(self):
        entries = [{"id": "npc:poet:prompt", "text": "* 你好吗/%%",
                    "lang": "zh"}]
        res = _call("font_check", entries=entries, glyph_chars="你好",
                    font="typer31_cjk")
        self.assertEqual(res["schema"], localization.FONT_SCHEMA)
        self.assertEqual(res["missing_glyphs"], ["吗"])
        node = res["nodes"][0]
        self.assertEqual(node["missing_glyphs"], ["吗"])
        self.assertEqual(node["coverage_status"], "missing")
        self.assertEqual(node["missing_glyph_details"], [{
            "char": "吗", "codepoint": "U+5417", "occurrences": 1,
        }])
        self.assertEqual(res["summary"]["nodes_missing_glyph"], 1)
        self.assertEqual(res["summary"]["missing_glyph_count"], 1)
        self.assertEqual(res["demand_entries"][0]["id"], "glyph:U+5417")
        self.assertEqual(res["demand_entries"][0]["char"], "吗")
        # pixel_ascii：非 ASCII 全部缺字
        pixel = _call("font_check", entries=entries, font="pixel_ascii")
        self.assertEqual(pixel["missing_glyphs"], ["你", "吗", "好"])
        self.assertEqual(pixel["nodes"][0]["coverage_status"], "missing")
        self.assertEqual(pixel["nodes"][0]["font"], "pixel_ascii")
        # typer31_cjk 无字形清单 → missing null / unknown
        unknown = _call("font_check", entries=entries,
                        font="typer31_cjk")
        self.assertIsNone(unknown["nodes"][0]["missing_glyphs"])
        self.assertEqual(unknown["unknown_nodes"], ["npc:poet:prompt"])
        self.assertEqual(unknown["nodes"][0]["coverage_status"], "unknown")
        self.assertIs(unknown["glyph_chars_provided"], False)
        self.assertTrue(any("未提供字形清单" in w
                            for w in unknown["nodes"][0]["warnings"]))
        self.assertEqual(unknown["missing_glyphs"], [])
        # 字形全覆盖
        covered = _call("font_check", entries=entries,
                        glyph_chars=["你", "好", "吗"],
                        font="typer31_cjk")
        self.assertEqual(covered["missing_glyphs"], [])
        self.assertEqual(covered["nodes"][0]["coverage_status"], "complete")

    def test_layout_node_preserved_and_unknown_glyphs(self):
        res = _call("layout_check",
                    entries=[{"id": "npc:p:prompt", "text": "* 你好/%%",
                              "lang": "zh"}])
        node = res["nodes"][0]
        self.assertEqual(node["raw"], "* 你好/%%")
        self.assertIsNone(node["missing_glyphs"])
        self.assertIsNone(node["pages"][0]["lines"][0]["missing_glyphs"])
        self.assertNotIn("coverage_status", node)
        self.assertIs(res["glyph_chars_provided"], False)
        self.assertTrue(any("未提供字形清单" in w
                            for w in node["warnings"]))


class TestMarkerCheck(unittest.TestCase):
    def test_missing_extra_misplaced_offsets_and_snippets(self):
        source = "* 你好& 再见/%%"
        target = "* Hello/%%"
        res = _call("marker_check", entries=[{
            "id": "npc:guide:prompt", "source": source, "text": target,
        }])
        self.assertEqual(res["schema"], localization.MARKER_SCHEMA)
        self.assertEqual(res["summary"]["nodes"], 1)
        self.assertEqual(res["summary"]["mismatch_nodes"], 1)
        self.assertEqual(res["summary"]["missing"], 1)
        node = res["nodes"][0]
        self.assertIs(node["equal"], False)
        self.assertEqual(len(node["missing"]), 1)
        miss = node["missing"][0]
        self.assertEqual(miss["sequence"], "&")
        self.assertEqual(miss["offset"], source.find("&"))
        self.assertEqual(miss["source_offset"], source.find("&"))
        self.assertIsNone(miss["target_offset"])
        self.assertEqual(miss["source_snippet"]["before"], "* 你好")
        self.assertEqual(miss["source_snippet"]["mark"], "&")
        self.assertIn("再见", miss["source_snippet"]["after"])
        self.assertIsNone(miss["target_snippet"])
        self.assertEqual(node["source"], source)
        self.assertEqual(node["target"], target)
        self.assertIn("缺少控制标记 &", miss["message"])
        # extra
        src2 = "* Hello/%%"
        tgt2 = "* Hello&!/%%"
        res2 = _call("marker_check", source=src2, target=tgt2)
        node2 = res2["nodes"][0]
        self.assertEqual(len(node2["extra"]), 1)
        extra = node2["extra"][0]
        self.assertEqual(extra["sequence"], "&")
        self.assertEqual(extra["offset"], tgt2.find("&"))
        self.assertIsNone(extra["source_offset"])
        self.assertEqual(extra["target_offset"], tgt2.find("&"))
        self.assertIn("Hello", extra["target_snippet"]["before"])
        self.assertIs(node2["missing"] == [], True)
        self.assertEqual(node2["equal"], False)
        # misplaced order swap
        src3 = "* A& B/%%"
        tgt3 = "* A/%%& B"
        res3 = _call("marker_check", source=src3, target=tgt3)
        node3 = res3["nodes"][0]
        self.assertEqual(node3["missing"], [])
        self.assertEqual(node3["extra"], [])
        self.assertGreaterEqual(len(node3["misplaced"]), 1)
        mis = node3["misplaced"][0]
        self.assertEqual(mis["sequence"], "/%%")
        self.assertEqual(mis["source_offset"], src3.find("/%%"))
        self.assertEqual(mis["target_offset"], tgt3.find("/%%"))
        self.assertEqual(mis["offset"], tgt3.find("/%%"))
        self.assertIn("位置/顺序", mis["message"])
        self.assertEqual(node3["equal"], False)

    def test_errors_and_all_marker_types(self):
        source = "* x/%%"
        target = "* y\\Q/%%"
        res = _call("marker_check", source=source, target=target)
        node = res["nodes"][0]
        self.assertIs(node["equal"], False)
        err = next(e for e in node["errors"] if e["sequence"] == "\\Q")
        self.assertEqual(err["side"], "target")
        self.assertEqual(err["offset"], target.find("\\Q"))
        self.assertIn("未知转义序列", err["message"])
        self.assertEqual(err["snippet"]["mark"], "\\Q")
        self.assertEqual(err["snippet"], {
            "before": "* y",
            "mark": "\\Q",
            "after": "/%%",
            "text": "* y\\Q/%%",
        })
        # \C 后紧跟 / 错误位置
        res_choice = _call(
            "marker_check", source="* ok/%%", target="* x \\C /%%")
        node_choice = res_choice["nodes"][0]
        ce = next(e for e in node_choice["errors"]
                  if "\\C 后紧跟 /" in e["message"])
        self.assertEqual(ce["side"], "target")
        self.assertEqual(ce["offset"], "* x \\C /%%".find("\\C"))
        # 全部标记类型识别：源译一致时 equal
        all_src = "\\F1\\E0\\R你好\\T2^5& 再见/%%"
        res_all = _call("marker_check", source=all_src, target=all_src)
        all_node = res_all["nodes"][0]
        self.assertIs(all_node["equal"], True)
        seqs = [m["sequence"] for m in all_node["source_marks"]]
        for expected in ("\\F1", "\\E0", "\\R", "\\T2", "^5", "&", "/%%"):
            self.assertIn(expected, seqs)
        self.assertEqual([m["offset"] for m in all_node["source_marks"]],
                         sorted(m["offset"] for m in all_node["source_marks"]))
        self.assertEqual(res_all["summary"]["equal_nodes"], 1)
        self.assertEqual(res_all["summary"]["errors"], 0)

    def test_marker_check_with_defn_and_translations(self):
        table = _edited_table(
            _call("export_table", defn_text=SRC_DEFN, lang="en"),
            EN_TEXTS, lang="en")
        res = _call("marker_check", defn_text=SRC_DEFN,
                    translations=table)
        self.assertEqual(res["summary"]["nodes"], 4)
        self.assertEqual(res["summary"]["equal_nodes"], 4)
        for node in res["nodes"]:
            self.assertIs(node["equal"], True)
            self.assertEqual(node["missing"], [])
            self.assertEqual(node["extra"], [])
            self.assertEqual(node["misplaced"], [])
            self.assertEqual(node["errors"], [])
            self.assertIs(node["untranslated"], False)
        # 译文去掉 \C：定位缺失标记 offset + 原文并列片段
        broken = _edited_table(
            _call("export_table", defn_text=SRC_DEFN, lang="en"),
            dict(EN_TEXTS, **{
                "npc:guide:prompt":
                    "* Hello, traveler.& Want to look around?&         Yes"
                    "         No      ",
            }), lang="en")
        res_bad = _call("marker_check", defn_text=SRC_DEFN,
                        translations=broken, lang="en")
        by_id = {n["id"]: n for n in res_bad["nodes"]}
        gp = by_id["npc:guide:prompt"]
        self.assertIs(gp["equal"], False)
        self.assertEqual([m["sequence"] for m in gp["missing"]], ["\\C"])
        self.assertEqual(gp["missing"][0]["offset"],
                         gp["source"].find("\\C"))
        self.assertIn("No", gp["missing"][0]["source_snippet"]["before"])
        self.assertEqual(res_bad["summary"]["missing"], 1)
        # 缺译文节点：untranslated 且标记缺失
        partial = {"entries": [
            {"id": "npc:guide:prompt", "text": "", "lang": "en"},
        ]}
        res_part = _call("marker_check", defn_text=SRC_DEFN,
                         translations=partial)
        part_nodes = {n["id"]: n for n in res_part["nodes"]}
        self.assertIs(part_nodes["npc:guide:prompt"]["untranslated"], True)
        self.assertEqual(res_part["summary"]["untranslated_nodes"], 4)


class TestPreviewSet(unittest.TestCase):
    def _rows(self):
        rows = []
        for lang, texts in (("zh", ZH_TEXTS), ("en", EN_TEXTS),
                            ("mixed", MIXED_TEXTS)):
            for eid, text in texts.items():
                rows.append({"id": eid, "text": text, "lang": lang})
        return rows

    def test_three_language_preview_set(self):
        res = _call("preview_set", defn_text=SRC_DEFN,
                    translations=self._rows())
        self.assertEqual(res["schema"], localization.PREVIEW_SET_SCHEMA)
        self.assertEqual(res["langs"], ["zh", "en", "mixed"])
        self.assertEqual(res["summary"]["nodes"], 4)
        self.assertEqual(res["summary"]["previews"], 12)
        self.assertEqual(res["summary"]["source_used_counts"],
                         {"target": 12, "fallback": 0,
                          "source": 0, "override": 0})
        node = res["nodes"][0]
        self.assertEqual(node["id"], "npc:guide:prompt")
        self.assertEqual(node["source"], "* 你好，旅人。& 要看看这里吗？&"
                                         "         Yes         No      \\C ")
        self.assertEqual(node["source_preview"]["lang"], "zh")
        self.assertEqual(node["source_preview"]["layout"]["font"],
                         "typer31_cjk")
        self.assertEqual([p["lang"] for p in node["previews"]],
                         ["zh", "en", "mixed"])
        by_lang = {p["lang"]: p for p in node["previews"]}
        self.assertEqual(by_lang["zh"]["source_used"], "target")
        self.assertEqual(by_lang["zh"]["font"], "typer31_cjk")
        self.assertEqual(by_lang["zh"]["line_width"], 23)
        self.assertEqual(by_lang["en"]["font"], "pixel_ascii")
        self.assertEqual(by_lang["en"]["line_width"], 35)
        self.assertEqual(by_lang["mixed"]["font"], "typer31_cjk")
        self.assertEqual(by_lang["mixed"]["line_width"], 23)
        for lang, p in by_lang.items():
            self.assertEqual(p["effective_text"],
                             {"zh": ZH_TEXTS, "en": EN_TEXTS,
                              "mixed": MIXED_TEXTS}[lang][node["id"]])
            self.assertIs(p["marker"]["equal"], True)
            self.assertEqual(p["marker"]["missing"], 0)
            self.assertIn("layout", p)
            self.assertIn("render", p)
            self.assertEqual(p["render"]["text"], p["effective_text"])
            self.assertEqual(p["render"]["pages"][0]["index"], 0)
            self.assertTrue(p["render"]["marks"])
            self.assertEqual(p["render"]["font"], p["font"])
            self.assertIn("overflow", p["layout"])
            self.assertIn("page_count", p["layout"])
            self.assertIn("missing_glyphs", p["layout"])
        en_p = by_lang["en"]
        self.assertEqual(en_p["target_text"], EN_TEXTS[node["id"]])
        self.assertEqual(en_p["fallback_text"], node["source"])
        self.assertIs(en_p["override_applied"], False)
        self.assertEqual(res["summary"]["marker_mismatch_by_lang"],
                         {"zh": 0, "en": 0, "mixed": 0})

    def test_preview_fallback_override_and_deprecated(self):
        rows = [r for r in self._rows()
                if not (r["lang"] == "mixed"
                        and r["id"] == "npc:keeper:prompt")]
        rows.append({"id": "npc:ghost:prompt", "lang": "en",
                     "text": "* Ghost./%%"})
        res = _call("preview_set", defn_text=SRC_DEFN, langs=["mixed"],
                    fallback_lang="en", translations=rows)
        self.assertEqual(res["langs"], ["mixed"])
        nodes = {n["id"]: n for n in res["nodes"]}
        keeper = nodes["npc:keeper:prompt"]["previews"][0]
        self.assertEqual(keeper["lang"], "mixed")
        self.assertIsNone(keeper["target_text"])
        self.assertEqual(keeper["fallback_text"],
                         EN_TEXTS["npc:keeper:prompt"])
        self.assertEqual(keeper["source_used"], "fallback")
        self.assertEqual(keeper["resolved_lang"], "en")
        self.assertEqual(keeper["effective_text"],
                         EN_TEXTS["npc:keeper:prompt"])
        self.assertEqual(keeper["fallback_lang_used"], "en")
        guide = nodes["npc:guide:prompt"]["previews"][0]
        self.assertEqual(guide["source_used"], "target")
        self.assertEqual(guide["effective_text"],
                         MIXED_TEXTS["npc:guide:prompt"])
        self.assertEqual([d["id"] for d in res["deprecated"]],
                         ["npc:ghost:prompt"])
        # 显式覆盖优先
        res_ov = _call("preview_set", defn_text=SRC_DEFN, langs=["en"],
                       translations=self._rows(),
                       overrides=[{"id": "npc:guide:no_text",
                                   "lang": "en",
                                   "text": "* Override no./%%"}])
        node_no = {n["id"]: n for n in res_ov["nodes"]}[
            "npc:guide:no_text"]["previews"][0]
        self.assertEqual(node_no["source_used"], "override")
        self.assertEqual(node_no["effective_text"], "* Override no./%%")
        self.assertIs(node_no["override_applied"], True)
        self.assertEqual(node_no["override_text"], "* Override no./%%")
        self.assertEqual(node_no["marker"]["equal"], True)
        with self.assertRaises(errors.ValidationError):
            _call("preview_set", defn_text=SRC_DEFN, langs=["fr"],
                  translations=self._rows())


class TestAssetDemandReport(unittest.TestCase):
    def _entries(self):
        return [
            {"id": "npc:poet:prompt", "text": "* 你好吗/%%",
             "lang": "zh", "room": "garden", "room_name": "room_garden",
             "field": "prompt"},
            {"id": "npc:poet:yes_text", "text": "* 好吧/%%",
             "lang": "zh", "room": "garden", "field": "yes_text"},
            {"id": "npc:scout:prompt", "text": "* Hello./%%",
             "lang": "en", "room": "camp", "field": "prompt"},
            {"id": "npc:keeper:prompt", "text": "* 潮声/%%",
             "lang": "zh", "room": "hall", "field": "prompt"},
        ]

    def test_asset_demand_by_scene_lang_glyph(self):
        res = _call("asset_demand_report", entries=self._entries(),
                    glyph_chars="好")
        self.assertEqual(res["schema"], localization.ASSET_DEMAND_SCHEMA)
        self.assertEqual(res["summary"]["rows_total"], 4)
        self.assertEqual(res["summary"]["nodes_selected"], 4)
        self.assertEqual(res["summary"]["nodes_with_missing"], 3)
        self.assertEqual(res["summary"]["nodes_unknown"], 0)
        self.assertEqual(res["summary"]["missing_glyph_count"], 5)
        self.assertEqual(res["summary"]["demand_count"], 5)
        self.assertEqual(res["summary"]["scene_count"], 2)
        self.assertEqual(res["summary"]["lang_count"], 1)
        glyphs = {g["glyph"]: g for g in res["by_glyph"]}
        self.assertEqual(set(glyphs), {"你", "吗", "吧", "潮", "声"})
        ni = glyphs["你"]
        self.assertEqual(ni["codepoint"], "U+4F60")
        self.assertEqual(ni["scenes"], ["garden"])
        self.assertEqual(ni["langs"], ["zh"])
        self.assertEqual(ni["fields"], ["prompt"])
        self.assertEqual(ni["npcs"], ["poet"])
        self.assertEqual(ni["nodes"], ["npc:poet:prompt"])
        self.assertEqual(ni["occurrences"], 1)
        self.assertEqual(ni["id"], "glyph:U+4F60")
        demands = {d["id"]: d for d in res["demand_entries"]}
        self.assertEqual(demands["glyph:U+4F60"]["char"], "你")
        self.assertEqual(demands["glyph:U+4F60"]["status"], "missing")
        self.assertIn("U+4F60", demands["glyph:U+4F60"]["suggestion"])
        self.assertIn("garden", demands["glyph:U+4F60"]["suggestion"])
        scenes = {s["scene"]: s for s in res["by_scene"]}
        self.assertEqual(set(scenes), {"garden", "hall"})
        self.assertEqual(set(scenes["garden"]["missing_glyphs"]),
                         {"你", "吗", "吧"})
        self.assertEqual(scenes["garden"]["langs"], ["zh"])
        self.assertEqual(scenes["garden"]["demand_ids"],
                         sorted(["glyph:U+4F60", "glyph:U+5417",
                                 "glyph:U+5427"]))
        self.assertEqual(res["by_lang"][0]["lang"], "zh")
        self.assertEqual(set(res["by_lang"][0]["missing_glyphs"]),
                         {"你", "吗", "吧", "潮", "声"})
        self.assertEqual(res["by_lang"][0]["glyphs"],
                         ["U+4F60", "U+5417", "U+5427",
                          "U+58F0", "U+6F6E"])

    def test_asset_demand_field_scene_lang_filters(self):
        res_field = _call("asset_demand_report", entries=self._entries(),
                          glyph_chars="好", fields=["prompt"])
        self.assertEqual(res_field["filters"]["fields"], ["prompt"])
        self.assertEqual(res_field["summary"]["nodes_selected"], 3)
        self.assertEqual(res_field["summary"]["missing_glyph_count"], 4)
        self.assertNotIn("吧", [g["glyph"] for g in res_field["by_glyph"]])
        self.assertEqual(set(s["scene"] for s in res_field["by_scene"]),
                         {"garden", "hall"})
        res_yes = _call("asset_demand_report", entries=self._entries(),
                        glyph_chars="好", field="yes_text")
        self.assertEqual(res_yes["summary"]["nodes_selected"], 1)
        self.assertEqual(res_yes["by_glyph"][0]["glyph"], "吧")
        self.assertEqual(res_yes["by_scene"][0]["fields"], ["yes_text"])
        res_scene = _call("asset_demand_report", entries=self._entries(),
                          glyph_chars="好", scenes=["garden"],
                          fields=["prompt"])
        self.assertEqual(res_scene["summary"]["nodes_selected"], 1)
        self.assertEqual(set(res_scene["by_scene"][0]["missing_glyphs"]),
                         {"你", "吗"})
        self.assertEqual(len(res_scene["demand_entries"]), 2)
        res_en = _call("asset_demand_report", entries=self._entries(),
                       glyph_chars="好", langs=["en"])
        self.assertEqual(res_en["summary"]["nodes_selected"], 1)
        self.assertEqual(res_en["summary"]["missing_glyph_count"], 0)
        self.assertEqual(res_en["by_scene"], [])
        self.assertEqual(res_en["demand_entries"], [])
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("asset_demand_report", entries=self._entries(),
                  fields=["bogus"])
        self.assertIn("不在允许集合", str(ctx.exception))
        twice = _call("asset_demand_report", entries=self._entries(),
                      glyph_chars="好", fields=["prompt"])
        self.assertEqual(res_field, twice)
        self.assertNotIn("timestamp",
                         json.dumps(res_field, ensure_ascii=False).lower())

    def test_asset_demand_unknown_glyph_coverage(self):
        entries = [{"id": "npc:p:prompt", "text": "* 你好/%%",
                    "lang": "zh", "room": "garden",
                    "field": "prompt"}]
        res = _call("asset_demand_report", entries=entries,
                    font="typer31_cjk")
        self.assertEqual(res["unknown_nodes"], ["npc:p:prompt"])
        self.assertEqual(res["summary"]["nodes_unknown"], 1)
        self.assertEqual(res["summary"]["missing_glyph_count"], 0)
        self.assertIn("你", res["unverified_glyphs"])
        self.assertEqual(res["demand_entries"], [])


class TestRoundtrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exported = _call("export_table", defn_text=SRC_DEFN, lang="en")
        cls.edited = _edited_table(cls.exported, EN_TEXTS, lang="en")

    def test_roundtrip_equivalent_and_changed_ids(self):
        res = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                    table=copy.deepcopy(self.edited))
        self.assertEqual(res["schema"], localization.ROUNDTRIP_SCHEMA)
        self.assertIs(res["equivalent"], True)
        self.assertIs(res["stable_keys_ok"], True)
        self.assertIs(res["source_ok"], True)
        self.assertIs(res["marker_ok"], True)
        self.assertEqual(res["changed_ids"], sorted(EN_TEXTS.keys()))
        self.assertEqual(res["unchanged_ids"], [])
        self.assertEqual(res["marker_drift"], [])
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["duplicate"], [])
        self.assertEqual(res["deprecated"], [])
        self.assertEqual(res["rewritten"], [])
        self.assertRegex(res["roundtrip_sha256"], HEX64)
        self.assertRegex(res["source_sha256"], HEX64)
        self.assertEqual(res["roundtrip_table"]["schema"],
                         localization.TEXT_TABLE_SCHEMA)
        self.assertEqual(res["roundtrip_table"]["lang"], "en")
        by_id = _entry_map(res["roundtrip_table"])
        for eid, text in EN_TEXTS.items():
            self.assertEqual(by_id[eid]["text"], text)
        self.assertEqual(res["summary"]["changed_count"], 4)
        self.assertEqual(res["summary"]["marker_drift_count"], 0)
        again = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                      table=copy.deepcopy(self.edited))
        self.assertEqual(res, again)
        self.assertEqual(res["roundtrip_sha256"],
                         again["roundtrip_sha256"])
        # 直接给编辑后的 entries 列表等价
        via_entries = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                            entries=copy.deepcopy(self.edited["entries"]))
        self.assertIs(via_entries["equivalent"], True)
        self.assertEqual(via_entries["changed_ids"],
                         res["changed_ids"])
        self.assertEqual(via_entries["roundtrip_sha256"],
                         res["roundtrip_sha256"])

    def test_roundtrip_marker_drift_detection(self):
        broken = _edited_table(self.exported, EN_TEXTS, lang="en")
        gp = _entry_map(broken)["npc:guide:prompt"]
        gp["text"] = ("* Hello, traveler. Want a look around?&         Yes"
                      "         No      \\C ")
        res = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                    table=broken)
        self.assertIs(res["equivalent"], False)
        self.assertIs(res["marker_ok"], False)
        self.assertIs(res["stable_keys_ok"], True)
        self.assertIs(res["source_ok"], True)
        self.assertEqual([d["id"] for d in res["marker_drift"]],
                         ["npc:guide:prompt"])
        drift = res["marker_drift"][0]
        self.assertEqual([m["sequence"] for m in drift["missing"]], ["&"])
        amp_offsets = [i for i, ch in enumerate(drift["source"])
                       if ch == "&"]
        self.assertIn(drift["missing"][0]["offset"], amp_offsets)
        self.assertEqual(drift["source"], gp["source"])
        self.assertEqual(drift["target"], gp["text"])
        self.assertIn("npc:guide:prompt", res["changed_ids"])
        self.assertEqual(res["summary"]["marker_drift_count"], 1)

    def test_roundtrip_rewritten_deprecated_duplicate_missing(self):
        # rewritten：编辑表声明了不同 source（源文本漂移）
        rewritten_table = _edited_table(self.exported, EN_TEXTS, lang="en")
        kp = _entry_map(rewritten_table)["npc:keeper:prompt"]
        kp["source"] = "* TAMPERED SOURCE/%%"
        kp["source_sha256"] = _sha(kp["source"])
        res_rew = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                        table=rewritten_table)
        self.assertIs(res_rew["equivalent"], False)
        self.assertIs(res_rew["source_ok"], False)
        self.assertIs(res_rew["stable_keys_ok"], True)
        self.assertEqual([r["id"] for r in res_rew["rewritten"]],
                         ["npc:keeper:prompt"])
        self.assertIs(res_rew["rewritten"][0]["stale"], True)
        # deprecated：源 ID 已不存在
        dep_table = _edited_table(self.exported, EN_TEXTS, lang="en")
        dep_table["entries"].append({"id": "npc:ghost:prompt",
                                     "text": "* Ghost./%%",
                                     "lang": "en"})
        res_dep = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                        table=dep_table)
        self.assertIs(res_dep["equivalent"], False)
        self.assertIs(res_dep["stable_keys_ok"], False)
        self.assertEqual([d["id"] for d in res_dep["deprecated"]],
                         ["npc:ghost:prompt"])
        # duplicate：重复行
        dup_table = _edited_table(self.exported, EN_TEXTS, lang="en")
        dup_entry = copy.deepcopy(
            _entry_map(dup_table)["npc:guide:prompt"])
        dup_entry["text"] = "* Duplicate conflict./%%"
        dup_table["entries"].append(dup_entry)
        res_dup = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                        table=dup_table)
        self.assertIs(res_dup["equivalent"], False)
        self.assertIs(res_dup["stable_keys_ok"], False)
        self.assertEqual([d["id"] for d in res_dup["duplicate"]],
                         ["npc:guide:prompt"])
        # missing：部分行未译（结构等价仍成立，missing 列出）
        missing_table = _edited_table(
            self.exported,
            {"npc:guide:prompt": EN_TEXTS["npc:guide:prompt"]}, lang="en")
        res_miss = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                         table=missing_table)
        self.assertIs(res_miss["equivalent"], True)
        self.assertEqual(res_miss["changed_ids"], ["npc:guide:prompt"])
        self.assertEqual(set(res_miss["missing_ids"]),
                         {"npc:guide:yes_text", "npc:guide:no_text",
                          "npc:keeper:prompt"})
        self.assertEqual(len(res_miss["missing"]), 3)

    def test_roundtrip_sha_changes_with_translation_edit(self):
        a = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                  table=copy.deepcopy(self.edited))
        edited2 = _edited_table(
            self.exported,
            dict(EN_TEXTS, **{
                "npc:guide:no_text": "* Take one more look./%%",
            }), lang="en")
        b = _call("roundtrip", defn_text=SRC_DEFN, lang="en",
                  table=edited2)
        self.assertNotEqual(a["roundtrip_sha256"], b["roundtrip_sha256"])
        self.assertEqual(a["source_sha256"], b["source_sha256"])
        self.assertIs(a["equivalent"], True)
        self.assertIs(b["equivalent"], True)
        self.assertEqual(a["changed_ids"], b["changed_ids"])


class TestDeterminismAndNoPaths(unittest.TestCase):
    def test_deterministic_outputs_and_no_local_paths(self):
        exported = _call("export_table", defn_text=SRC_DEFN, lang="en")
        edited = _edited_table(exported, EN_TEXTS, lang="en")
        layout_req = _req(
            "layout_check",
            entries=[{"id": "npc:poet:prompt",
                      "text": "* " + "好" * 30 + "/%%", "lang": "zh"}],
            glyph_chars="好")
        requests = [
            _req("export_table", defn_text=SRC_DEFN, lang="en"),
            _req("import_table", defn_text=SRC_DEFN, lang="en",
                 table=edited),
            _req("diff_export", old_defn_text=SRC_DEFN,
                 new_defn_text=SRC_OLD_DEFN),
            _req("fallback_preview", defn_text=SRC_DEFN, target_lang="en",
                 translations={"en": [
                     {"id": "npc:guide:prompt",
                      "text": EN_TEXTS["npc:guide:prompt"]}]}),
            _req("revision_ledger", old_defn_text=SRC_DEFN,
                 new_defn_text=SRC_OLD_DEFN),
            _req("marker_check", defn_text=SRC_DEFN, translations=edited),
            _req("preview_set", defn_text=SRC_DEFN,
                 translations=[r for lang, texts in (
                     ("zh", ZH_TEXTS), ("en", EN_TEXTS),
                     ("mixed", MIXED_TEXTS))
                     for eid, text in texts.items()
                     for r in [{"id": eid, "text": text, "lang": lang}]]),
            _req("asset_demand_report",
                 entries=[{"id": "npc:p:prompt", "text": "* 你好吗/%%",
                           "lang": "zh", "room": "garden",
                           "field": "prompt"}],
                 glyph_chars="好"),
            _req("roundtrip", defn_text=SRC_DEFN, lang="en",
                 table=copy.deepcopy(edited)),
            layout_req,
        ]
        for request in requests:
            with self.subTest(op=request["op"]):
                before = copy.deepcopy(request)
                a = localization.handle_request(request)
                b = localization.handle_request(request)
                self.assertEqual(request, before)
                self.assertEqual(a, b)
                dumped = json.dumps(a, ensure_ascii=False)
                self.assertNotIn("/Users", dumped)
                self.assertNotIn("Desktop", dumped)
                self.assertNotIn("file://", dumped)
                self.assertNotIn("timestamp", dumped.lower())

    def test_roundtrip_replay_and_errors_do_not_leak_paths(self):
        ledger = _call("revision_ledger", old_defn_text=SRC_DEFN,
                       new_defn_text=SRC_OLD_DEFN)
        replay = localization.replay_ledger(ledger)
        self.assertIs(replay["replay_ok"], True)
        self.assertEqual(replay["summary"]["rows"], 4)
        with self.assertRaises(errors.ValidationError) as ctx:
            localization.replay_ledger({"schema": "wrong"})
        self.assertIn("ledger.schema", str(ctx.exception))
        self.assertNotIn("/Users", str(ctx.exception))
        with self.assertRaises(errors.ValidationError) as ctx2:
            _call("marker_check", source="a", target="b",
                  entries=[{"source": "x", "text": "y"}])
        self.assertIn("同时提供", str(ctx2.exception))


if __name__ == "__main__":
    unittest.main()
