"""D03 可视推演收口样例与证据夹具测试（只读、纯离线）。

只读取 `samples/visual/requests/*.json` 与 `samples/visual/fixtures/*.json`，
在进程内调用 `deterline.visual.build_view`；不启动子进程、不发起网络请求、
不读写真实游戏/存档文件。`tempfile` 仅用于把合成 JSON 复制到临时目录后
做隔离解析与确定性复验。
"""

import base64
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import errors, visual  # noqa: E402

VISUAL_DIR = REPO / "samples" / "visual"
REQUESTS_DIR = VISUAL_DIR / "requests"
FIXTURES_DIR = VISUAL_DIR / "fixtures"
PROJECTS_DIR = REPO / "samples" / "projects"
SAMPLE_PAPER = PROJECTS_DIR / "paper_star" / "defn.yaml"
SAMPLE_ZH = PROJECTS_DIR / "tide_lamp" / "defn_zh.yaml"
SAMPLE_EN = PROJECTS_DIR / "tide_lamp" / "defn_en.yaml"

EXPECTED_REQUESTS = {
    "paper_star_route.json",
    "paper_star_route_diff.json",
    "tide_lamp_session.json",
    "tide_lamp_session_flag.json",
    "paper_star_text.json",
    "demo_text_en.json",
    "text_control_errors.json",
    "paper_star_room.json",
    "paper_star_room_bounds.json",
    "paper_star_room_synthetic.json",
    "bundle_sample.json",
}
EXPECTED_FIXTURES = {
    "diff_conflict.json",
    "diff_legacy.json",
    "diff_incomparable.json",
    "diff_candidates.json",
    "receipt_full.json",
    "receipt_interrupted.json",
}
FORBIDDEN_TEXT = (
    "/Users/",
    "/Applications/Steam",
    "/Applications/",
    "/home/",
    "C:\\",
    "\\\\Users\\\\",
)
SHA1 = "1" * 64
SHA2 = "2" * 64
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_PAPER = "63902c0650b68cbe21ac47d53e4570f9764648d7ef3ba78917cb31a4588a5978"
SHA_TIDE_ZH = "70c0c8f84a3cde9368350779ec993554d933dcba4cb805106f33c0d2bbc30573"
SHA_TIDE_EN = "515eec3cccbb9c24528ff5189c9a966d22cb3ee8bfa43303c6a34f4e9a47470d"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load(path: Path) -> dict:
    return json.loads(_read_text(path))


def _all_sample_files():
    return sorted(REQUESTS_DIR.glob("*.json")) + sorted(
        FIXTURES_DIR.glob("*.json"))


def _all_samples():
    return [(path, _load(path)) for path in _all_sample_files()]


def _build(path_or_req):
    if isinstance(path_or_req, Path):
        return visual.build_view(_load(path_or_req))
    return visual.build_view(copy.deepcopy(path_or_req))


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


class VisualSamplesTest(unittest.TestCase):
    maxDiff = None

    # -- 样例文件级校验 ---------------------------------------------------

    def test_expected_sample_files_exist_and_are_utf8_json(self):
        requests = {p.name for p in REQUESTS_DIR.glob("*.json")}
        fixtures = {p.name for p in FIXTURES_DIR.glob("*.json")}
        self.assertTrue(
            EXPECTED_REQUESTS <= requests,
            f"samples/visual/requests 缺少样例文件: "
            f"{sorted(EXPECTED_REQUESTS - requests)}（现有: {sorted(requests)}）")
        self.assertTrue(
            EXPECTED_FIXTURES <= fixtures,
            f"samples/visual/fixtures 缺少夹具文件: "
            f"{sorted(EXPECTED_FIXTURES - fixtures)}（现有: {sorted(fixtures)}）")
        self.assertTrue((VISUAL_DIR / "README.md").is_file(),
                        "缺少 samples/visual/README.md")
        self.assertTrue((VISUAL_DIR / "checklist.md").is_file(),
                        "缺少 samples/visual/checklist.md")
        for path in _all_sample_files():
            text = _read_text(path)
            try:
                obj = json.loads(text)
            except ValueError as exc:
                self.fail(f"{path.name} 不是合法 UTF-8 JSON: {exc}")
            self.assertIsInstance(obj, dict,
                                  f"{path.name} 顶层必须是 JSON 对象")
            self.assertEqual(
                obj.get("schema"), visual.REQUEST_SCHEMA,
                f"{path.name} 的 schema 必须为 {visual.REQUEST_SCHEMA}")
            kind = obj.get("kind")
            self.assertIn(
                kind, visual.REQUEST_KINDS,
                f"{path.name} 的 kind {kind!r} 不在 {visual.REQUEST_KINDS}")
            if kind in ("route", "room", "session", "text"):
                self.assertIsInstance(
                    obj.get("defn_text"), str,
                    f"{path.name} 缺少字符串 defn_text")
                self.assertTrue(obj["defn_text"].strip(),
                                f"{path.name} 的 defn_text 不能为空")
            elif kind == "diff":
                self.assertIsInstance(
                    obj.get("structured"), dict,
                    f"{path.name} 缺少对象 structured")
            elif kind == "receipt":
                self.assertIsInstance(
                    obj.get("receipts"), list,
                    f"{path.name} 缺少列表 receipts")
            elif kind == "bundle":
                self.assertIsInstance(
                    obj.get("requests"), list,
                    f"{path.name} 缺少列表 requests")
                self.assertTrue(obj["requests"],
                                f"{path.name} 的 bundle.requests 不能为空")

    def test_no_real_paths_or_game_bytes_in_samples(self):
        for path in _all_sample_files():
            raw = _read_text(path)
            for marker in FORBIDDEN_TEXT:
                self.assertNotIn(
                    marker, raw,
                    f"{path.name} 出现疑似真实本机路径标记 {marker!r}；"
                    "样例夹具必须使用明显虚构路径")
            self.assertNotIn("\x00", raw, f"{path.name} 含 NUL 字节")
            obj = json.loads(raw)
            serialized = _canonical(obj)
            # 拒绝内联真实图片/游戏字节：样例不使用 inline PNG 或大块 base64
            self.assertNotIn("data_base64", serialized,
                             f"{path.name} 不应内嵌真实/二进制底图数据")

    def test_embedded_definitions_match_sample_sources(self):
        paper = _read_text(SAMPLE_PAPER)
        zh = _read_text(SAMPLE_ZH)
        en = _read_text(SAMPLE_EN)
        self.assertEqual(
            hashlib.sha256(paper.encode("utf-8")).hexdigest(), SHA_PAPER,
            "samples/projects/paper_star/defn.yaml 内容已变化，请更新 README "
            "与样例中的 defn_text")
        self.assertEqual(
            hashlib.sha256(zh.encode("utf-8")).hexdigest(), SHA_TIDE_ZH,
            "samples/projects/tide_lamp/defn_zh.yaml 内容已变化，请更新样例")
        self.assertEqual(
            hashlib.sha256(en.encode("utf-8")).hexdigest(), SHA_TIDE_EN,
            "samples/projects/tide_lamp/defn_en.yaml 内容已变化，请更新样例")
        self.assertEqual(_load(REQUESTS_DIR / "paper_star_route.json")[
            "defn_text"], paper,
            "paper_star_route.json 的 defn_text 必须逐字等于 paper_star 定义原文")
        route_diff = _load(REQUESTS_DIR / "paper_star_route_diff.json")
        self.assertEqual(route_diff["defn_text"], paper,
                         "paper_star_route_diff.json 的 defn_text 必须为 A 原文")
        self.assertNotEqual(route_diff["defn_text_b"], paper,
                            "paper_star_route_diff.json 的 defn_text_b 必须为合法变体")
        for token in ("secret: room_ruins3", "to_secret:", "code: 5",
                      "- door:to_secret"):
            self.assertIn(token, route_diff["defn_text_b"],
                          f"B 变体应包含约定差异标记 {token!r}")
        self.assertEqual(_load(REQUESTS_DIR / "paper_star_text.json")[
            "defn_text"], paper, "paper_star_text.json 的 defn_text 应为纸星原文")
        for name in ("paper_star_room.json", "paper_star_room_bounds.json",
                     "paper_star_room_synthetic.json"):
            self.assertEqual(_load(REQUESTS_DIR / name)["defn_text"], paper,
                             f"{name} 的 defn_text 应为纸星原文")
        self.assertEqual(_load(REQUESTS_DIR / "tide_lamp_session.json")[
            "defn_text"], zh,
            "tide_lamp_session.json 的 defn_text 应为 tide_lamp 中文原文")
        self.assertEqual(_load(REQUESTS_DIR / "demo_text_en.json")[
            "defn_text"], en,
            "demo_text_en.json 的 defn_text 应为 tide_lamp 英文原文")

    # -- 通用外壳与确定性 -----------------------------------------------

    def test_all_views_schema_legend_a11y_deterministic_and_unmutated(self):
        for path, request in _all_samples():
            original = copy.deepcopy(request)
            view = visual.build_view(request)
            self.assertEqual(request, original,
                             f"{path.name}: build_view 不应修改请求对象")
            kind = request["kind"]
            expected_schema = (visual.BUNDLE_SCHEMA if kind == "bundle"
                               else visual.VISUAL_SCHEMA)
            self.assertEqual(view.get("schema"), expected_schema,
                             f"{path.name}: 输出 schema 应为 {expected_schema}")
            self.assertEqual(view.get("kind"), kind,
                             f"{path.name}: 输出 kind 应回显 {kind}")
            self.assertIsInstance(view.get("input"), dict,
                                  f"{path.name}: 输出缺少 input")
            self.assertEqual(len(view["input"].get("sha256", "")), 64,
                             f"{path.name}: input.sha256 应为 64 位十六进制")
            for key in ("warnings", "legend", "a11y", "data"):
                self.assertIn(key, view, f"{path.name}: 输出缺少 {key}")
            self.assertIsInstance(view["warnings"], list,
                                  f"{path.name}: warnings 必须是列表")
            self.assertTrue(view["legend"], f"{path.name}: legend 不能为空")
            for entry in view["legend"]:
                for field in ("key", "label", "glyph", "pattern", "text"):
                    self.assertIn(field, entry,
                                  f"{path.name}: legend 条目缺字段 {field}")
                self.assertTrue(str(entry["text"]).strip(),
                                f"{path.name}: legend 文本说明不能为空")
            a11y = view["a11y"]
            self.assertIsInstance(a11y, dict,
                                  f"{path.name}: a11y 必须是对象")
            self.assertTrue(str(a11y.get("summary", "")).strip(),
                            f"{path.name}: a11y.summary 不能为空")
            self.assertIn("不只靠颜色", a11y.get("encoding", ""),
                          f"{path.name}: a11y.encoding 必须声明不只靠颜色")
            # 同输入恒同输出：重新解析 JSON 后再次构建并深比较
            again = visual.build_view(json.loads(_canonical(request)))
            self.assertEqual(view, again,
                             f"{path.name}: 同输入两次 build_view 输出不一致")
            dumped = _canonical(view)
            for marker in FORBIDDEN_TEXT:
                self.assertNotIn(
                    marker, dumped,
                    f"{path.name}: 输出含真实本机路径标记 {marker!r}")
            if kind == "bundle":
                self.assertEqual(view["data"].get("kind_order"),
                                 [r["kind"] for r in request["requests"]])
            else:
                if kind in ("route", "room", "session", "text"):
                    self.assertEqual(
                        view["input"]["defn_sha256"],
                        hashlib.sha256(
                            request["defn_text"].encode("utf-8")).hexdigest(),
                        f"{path.name}: input.defn_sha256 应为 defn_text 的 sha256")

    def test_tempfile_isolated_copy_parses_deterministically(self):
        names = ["paper_star_route.json", "diff_conflict.json",
                 "receipt_full.json"]
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = Path(tmp)
            originals = {}
            for name in names:
                src = (REQUESTS_DIR / name) if (
                    REQUESTS_DIR / name).is_file() else (FIXTURES_DIR / name)
                text = _read_text(src)
                dest = temp_dir / name
                dest.write_text(text, encoding="utf-8")
                originals[name] = visual.build_view(json.loads(text))
            self.assertEqual(
                sorted(p.name for p in temp_dir.iterdir()), sorted(names),
                "临时目录应只含复制进去的合成请求 JSON，不含真实游戏文件")
            for name in names:
                temp_view = visual.build_view(_load(temp_dir / name))
                self.assertEqual(
                    temp_view, originals[name],
                    f"{name}: 隔离临时目录中读取同内容应得到相同视图")

    # -- route -----------------------------------------------------------

    def test_paper_star_route_sample(self):
        view = _build(REQUESTS_DIR / "paper_star_route.json")
        self.assertEqual(view["warnings"], [],
                         "paper_star_route 不应有 warnings")
        data = view["data"]
        rg = data["room_graph"]
        self.assertEqual(len(rg["nodes"]), 3,
                         "paper_star 房间节点应为 3 个")
        self.assertEqual(len(rg["edges"]), 4,
                         "paper_star 房间门边应为 4 条")
        self.assertEqual({n["id"] for n in rg["nodes"]},
                         {"start", "pickup", "turn_in"},
                         "房间节点别名集合不符")
        self.assertEqual({e["id"] for e in rg["edges"]},
                         {"door:to_pickup", "door:back_to_start",
                          "door:to_turn_in", "door:back_to_pickup"},
                         "门边 ID 集合不符")
        for edge in rg["edges"]:
            self.assertEqual(edge["state"], "bidirectional",
                             f"门 {edge['id']} 在纸星样例应为双向（存在反向门）")
            self.assertTrue(edge["bidirectional"],
                            f"门 {edge['id']} 的 bidirectional 标记应为真")
        self.assertEqual(rg["start"], "start", "房间图起点应为 start")
        self.assertEqual(rg["goals"], ["turn_in"], "房间图目标应为 turn_in")
        self.assertEqual(rg["reachable_rooms"], ["pickup", "start", "turn_in"],
                         "3 个房间应全部可达")
        self.assertEqual(rg["unreachable_rooms"], [],
                         "paper_star 不应有不可达房间")
        self.assertEqual(rg["dead_ends"], [], "paper_star 房间图不应有死路")
        tg = data["task_graph"]
        self.assertFalse(tg["synthetic"],
                         "paper_star 声明了 states，任务图不应为 synthetic")
        self.assertEqual(len(tg["states"]), 6,
                         "paper_star 应有 6 个状态节点")
        self.assertEqual(len(tg["transitions"]), 5,
                         "paper_star 应有 5 条状态转换边")
        self.assertEqual({s["id"] for s in tg["states"]},
                         {"not_started", "accepted", "rejected", "carrying",
                          "delivered", "thanked"}, "状态集合不符")
        self.assertEqual(tg["initial"], "not_started",
                         "任务图初始状态应为 not_started")
        self.assertEqual(tg["goals"], ["rejected", "thanked"],
                         "任务图终态目标应为 rejected/thanked")
        self.assertEqual({d["id"] for d in tg["dead_ends"]},
                         {"rejected", "thanked"},
                         "任务图终态死路应为 rejected/thanked")
        self.assertEqual(rg["start"], data["start"])
        self.assertEqual(data["stats"]["room_nodes"], 3)
        self.assertEqual(data["stats"]["room_edges"], 4)
        self.assertEqual(data["stats"]["task_nodes"], 6)
        self.assertEqual(data["stats"]["task_edges"], 5)
        self.assertEqual(data["stats"]["dead_ends"], 0)
        self.assertNotIn("graph_diff", data,
                         "无 defn_text_b 时不应输出 graph_diff")

    def test_paper_star_route_diff_sample(self):
        view = _build(REQUESTS_DIR / "paper_star_route_diff.json")
        self.assertEqual(view["warnings"], [],
                         "paper_star_route_diff 不应有 warnings")
        data = view["data"]
        self.assertNotEqual(view["input"]["defn_sha256"],
                            data["defn_sha256_b"],
                            "A/B 定义 sha 应不同")
        self.assertEqual(len(data["room_graph"]["nodes"]), 3,
                         "A 侧仍应为 3 房间；B 差异只在 graph_diff 展示")
        self.assertEqual(len(data["room_graph"]["edges"]), 4,
                         "A 侧仍应为 4 门")
        gd = data["graph_diff"]
        self.assertEqual(gd["counts"],
                         {"added_nodes": 1, "removed_nodes": 0,
                          "changed_nodes": 1, "added_edges": 1,
                          "removed_edges": 0, "changed_edges": 0},
                         "图差异计数不符（应新增 1 节点 1 边 + 改动 1 节点）")
        added_nodes = {n["id"]: n for n in gd["added_nodes"]}
        self.assertIn("secret", added_nodes, "应新增 rooms.secret 节点")
        secret = added_nodes["secret"]
        self.assertEqual(secret["kind"], "room")
        self.assertEqual(secret["value"]["label"], "room_ruins3")
        self.assertTrue(secret["value"]["reachable"],
                        "secret 应经 pickup->secret 可达")
        self.assertTrue(secret["value"]["dead_end"],
                        "secret 无出边且非起点/目标，应标死路")
        added_edges = {e["id"]: e for e in gd["added_edges"]}
        self.assertIn("door:to_secret", added_edges,
                      "应新增 doors.to_secret 边")
        self.assertEqual(added_edges["door:to_secret"]["from"], "pickup")
        self.assertEqual(added_edges["door:to_secret"]["to"], "secret")
        self.assertEqual(added_edges["door:to_secret"]["value"]["state"],
                         "directed", "to_secret 无反向门应为 directed")
        changed = {n["id"]: n for n in gd["changed_nodes"]}
        self.assertIn("delivered", changed, "应改动 states.delivered 节点")
        self.assertEqual(changed["delivered"]["kind"], "state")
        self.assertEqual(changed["delivered"]["detail"],
                         {"code": {"a": 4, "b": 5}},
                         "delivered 的 code 差异应为 4→5")
        self.assertEqual(gd["removed_nodes"], [])
        self.assertEqual(gd["removed_edges"], [])
        self.assertEqual(gd["changed_edges"], [])

    # -- room ------------------------------------------------------------

    def test_room_samples(self):
        main = _build(REQUESTS_DIR / "paper_star_room.json")
        self.assertEqual(main["warnings"], [],
                         "paper_star_room 已提供尺寸不应有 warnings")
        data = main["data"]
        self.assertEqual(data["room_order"],
                         ["pickup", "start", "turn_in"],
                         "room_order 应为排序后的别名")
        self.assertEqual(set(data["rooms"]), {"start", "pickup", "turn_in"})
        sizes = {a: data["rooms"][a]["size"] for a in data["rooms"]}
        self.assertEqual(sizes, {"start": [320, 480], "pickup": [320, 480],
                                 "turn_in": [320, 240]},
                         "room_sizes 应回显样例合成尺寸")
        for alias in ("start", "pickup", "turn_in"):
            room = data["rooms"][alias]
            self.assertEqual(room["size_source"], "options",
                             f"{alias} 尺寸来源应为 options")
            self.assertEqual(room["viewport"], [0, 0, 320, 240],
                             f"{alias} 视口应回显 [0,0,320,240]")
            self.assertEqual(room["base_map"]["kind"], "schematic",
                             f"{alias} 默认应为原创示意框")
            self.assertIn("npcs", room["entities"])
            self.assertIn("doors", room["entities"])
        self.assertEqual(data["rooms"]["start"]["scroll_mode"],
                         "vertical-scroll", "start 高 480>240 应纵向滚动")
        self.assertEqual(data["rooms"]["pickup"]["scroll_mode"],
                         "vertical-scroll", "pickup 高 480>240 应纵向滚动")
        self.assertEqual(data["rooms"]["turn_in"]["scroll_mode"], "static",
                         "turn_in 高 240<=240 应 static")
        self.assertEqual(data["rooms"]["start"]["scroll_bounds"]["max_y"], 240,
                         "start 纵向滚动边界 max_y 应为 240")
        self.assertEqual(data["rooms"]["turn_in"]["scroll_bounds"]["max_y"], 0,
                         "turn_in static 不应有纵向滚动")
        self.assertEqual(data["stats"],
                         {"rooms": 3, "npcs": 4, "doors": 4, "risks": 4,
                          "synthetic_default_rooms": 0},
                         "paper_star_room stats 不符")
        turn_in = data["rooms"]["turn_in"]
        self.assertEqual([n["id"] for n in turn_in["entities"]["npcs"]],
                         ["courier", "receiver"])
        self.assertEqual([d["id"] for d in turn_in["entities"]["doors"]],
                         ["back_to_pickup"])
        risk_refs = {(tuple(r["refs"]), r["kind"]) for r in
                     sum((data["rooms"][a]["risks"] for a in data["rooms"]),
                         [])}
        self.assertIn((("npcs.courier", "npcs.receiver"), "overlap"), risk_refs,
                      "turn_in receiver/courier 应报 overlap")
        self.assertIn((("doors.back_to_pickup", "npcs.receiver"), "overlap"),
                      risk_refs, "turn_in back_to_pickup/receiver 应报 overlap")
        self.assertIn((("doors.back_to_start", "npcs.star"), "overlap"),
                      risk_refs, "pickup back_to_start/star 应报 overlap")
        self.assertIn((("doors.to_turn_in", "npcs.star"), "overlap"),
                      risk_refs, "pickup to_turn_in/star 应报 overlap")
        for room in data["rooms"].values():
            for risk in room["risks"]:
                self.assertTrue(risk["detail"].strip(),
                                "风险必须带文本 detail")
                self.assertIn(risk["severity"], ("warning", "error"))

        bounds = _build(REQUESTS_DIR / "paper_star_room_bounds.json")
        self.assertEqual(bounds["warnings"], [],
                         "room_bounds 已提供尺寸应无 warnings")
        bdata = bounds["data"]
        self.assertEqual(bdata["rooms"]["start"]["size"], [220, 300],
                         "room_bounds start 应为演示尺寸 [220,300]")
        self.assertEqual(bdata["stats"]["risks"], 10,
                         "room_bounds 风险总数应为 10")
        start_risks = bdata["rooms"]["start"]["risks"]
        kinds = [r["kind"] for r in start_risks]
        self.assertEqual(kinds.count("out_of_bounds"), 3,
                         "start 应有 3 项 out_of_bounds")
        self.assertEqual(kinds.count("offscreen"), 3,
                         "start 应有 3 项 offscreen")
        refs_oob = {r["refs"][0] for r in start_risks
                    if r["kind"] == "out_of_bounds"}
        self.assertEqual(refs_oob,
                         {"npcs.requester", "doors.to_pickup",
                          "doors.back_to_start"},
                         "越界 refs 应指向 requester/to_pickup/back_to_start")

        synthetic = _build(REQUESTS_DIR / "paper_star_room_synthetic.json")
        self.assertEqual(len(synthetic["warnings"]), 3,
                         "缺尺寸应逐房间产生 3 条 synthetic_default 警告")
        joined = " ".join(synthetic["warnings"])
        self.assertIn("synthetic_default", joined,
                      "警告应明确说明 synthetic_default")
        self.assertIn("room_sizes", joined,
                      "警告应提示可用 room_sizes/plan 提供真实尺寸")
        sdata = synthetic["data"]
        self.assertEqual(sdata["stats"]["synthetic_default_rooms"], 3,
                         "3 个房间都应标记 synthetic_default")
        self.assertEqual(sdata["stats"]["risks"], 10,
                         "synthetic_default 推演风险总数应为 10")
        for alias in ("start", "pickup", "turn_in"):
            room = sdata["rooms"][alias]
            self.assertEqual(room["size"], [320, 240],
                             f"{alias} 默认合成尺寸应为 320x240")
            self.assertEqual(room["size_source"], "synthetic_default",
                             f"{alias} size_source 应为 synthetic_default")

    # -- session ---------------------------------------------------------

    def test_tide_lamp_session_sample(self):
        view = _build(REQUESTS_DIR / "tide_lamp_session.json")
        self.assertEqual(view["warnings"], [],
                         "tide_lamp_session 有分叉不应告警无分叉")
        data = view["data"]
        self.assertEqual(data["persistence"], "session")
        self.assertEqual(data["initial"], "chapter1")
        self.assertEqual(len(data["steps"]), 7, "trace 应有 7 个步骤")
        self.assertEqual(data["final_state"], "lit",
                         "trace 最终状态应为 lit")
        self.assertIsNone(data["first_blocked"],
                          "trace 不应有 blocked 步骤")
        self.assertEqual([s["status"] for s in data["steps"]],
                         ["ok", "info", "ok", "info", "ok", "ok", "info"],
                         "trace 步骤状态序列不符")
        self.assertEqual((data["steps"][0]["from"], data["steps"][0]["to"]),
                         ("chapter1", "carrying"),
                         "首步 letter yes 应由 chapter1 进入 carrying")
        self.assertEqual(data["steps"][1]["event_type"], "save")
        self.assertIsNone(data["steps"][1]["projected_code"],
                          "session 持久 save 无投影码")
        self.assertEqual(data["steps"][2]["event_type"], "reenter")
        self.assertTrue(data["steps"][2]["values"]["alive"]["letter"],
                        "reenter 应重臂自毁的 letter 实例")
        self.assertEqual(data["steps"][3]["to"], "chapter1",
                         "load 在 session 持久下应回 initial chapter1")
        self.assertEqual(data["steps"][5]["to"], "lit",
                         "keeper yes 应由 carrying 进入 lit")
        self.assertEqual(data["final_values"]["state"], "lit")
        self.assertIsNone(data["final_values"]["flag_code"])
        tb = data["trace_b"]
        self.assertEqual(len(tb["steps"]), 6, "trace_b 应有 6 个步骤")
        self.assertEqual(tb["final_state"], "lit",
                         "trace_b 经 reenter 重臂后也应到达 lit")
        self.assertEqual([s["status"] for s in tb["steps"]],
                         ["blocked", "ok", "info", "ok", "ok", "info"],
                         "trace_b 步骤状态序列不符")
        fb = tb["first_blocked"]
        self.assertIsNotNone(fb, "trace_b 首步提前答 keeper 应 blocked")
        self.assertEqual(fb["index"], 0)
        self.assertEqual(fb["step"], 1)
        self.assertEqual(fb["link"], "npcs.keeper",
                         "blocked 定位首选链接应为 npcs.keeper")
        self.assertIn("不满足守卫", fb["reason"],
                      "blocked 诊断应说明守卫未满足")
        self.assertIn("npcs.keeper", fb["links"])
        self.assertIn("states.chapter1", fb["links"])
        self.assertIn("order[2]", fb["links"])
        compare = data["compare"]
        div = compare["first_divergence"]
        self.assertIsNotNone(div, "两轨迹应在首步分叉")
        self.assertEqual(div["index"], 0)
        self.assertEqual(div["step"], 1)
        self.assertEqual(div["field"], "state")
        self.assertEqual(div["a"], "carrying")
        self.assertEqual(div["b"], "chapter1")
        self.assertEqual(div["event_a"], "trigger npc=letter answer=yes")
        self.assertEqual(div["event_b"], "trigger npc=keeper answer=yes")
        for token in ("npcs.keeper", "npcs.letter", "states.carrying",
                      "states.chapter1"):
            self.assertIn(token, div["links"],
                          f"首次分叉 links 应包含 {token}")
        self.assertEqual(compare["first_blocked_b"], fb,
                         "compare.first_blocked_b 应与 trace_b 首个阻塞一致")
        self.assertEqual(compare["event_count_a"], 7)
        self.assertEqual(compare["event_count_b"], 6)

    def test_tide_lamp_session_flag_sample(self):
        view = _build(REQUESTS_DIR / "tide_lamp_session_flag.json")
        self.assertEqual(view["warnings"], [],
                         "flag 样例不应有 warnings")
        data = view["data"]
        self.assertEqual(data["persistence"], "flag")
        self.assertEqual(data["initial"], "idle")
        self.assertEqual(len(data["steps"]), 4, "flag trace 应有 4 步")
        self.assertEqual([s["status"] for s in data["steps"]],
                         ["ok", "ok", "ok", "info"],
                         "flag trace 状态序列不符（末步非法码为 info 诊断）")
        self.assertEqual(data["steps"][0]["values"]["flag_code"], 20)
        self.assertEqual(data["steps"][0]["projected_code"], 20)
        self.assertEqual(data["steps"][1]["projected_code"], 20)
        self.assertEqual((data["steps"][2]["from"], data["steps"][2]["to"]),
                         ("started", "started"),
                         "load 继承 last_save_code=20 应恢复 started")
        self.assertEqual(data["steps"][3]["event"], "load code=999")
        self.assertEqual(data["steps"][3]["to"], "idle",
                         "非法旗标码 999 应 fail-safe 回 initial idle")
        self.assertEqual(data["steps"][3]["values"]["flag_code"], 10)
        self.assertIn("999", data["steps"][3]["diagnostic"])
        self.assertIn("fail-safe", data["steps"][3]["diagnostic"])
        self.assertEqual(data["final_state"], "idle")
        self.assertEqual(data["final_values"]["flag_code"], 10)
        domains = data["value_domains"]
        self.assertEqual(domains["state"],
                         ["declined", "idle", "started"])
        self.assertEqual(domains["flag_code"], [10, 20, 30])
        self.assertEqual(domains["projected_code"], [10, 20, 30, None])
        self.assertEqual(domains["persistence"], ["flag", "session"])
        self.assertEqual(domains["status"], ["blocked", "info", "ok"])

    # -- text ------------------------------------------------------------

    def test_text_samples(self):
        view = _build(REQUESTS_DIR / "paper_star_text.json")
        self.assertEqual(view["warnings"], [],
                         "已提供 glyph_chars 的 paper_star_text 不应有 warnings")
        data = view["data"]
        self.assertEqual(data["language"], "zh")
        self.assertEqual(data["font"], "typer31_cjk")
        self.assertEqual(data["line_width"], 23)
        self.assertTrue(data["glyph_chars_provided"])
        self.assertEqual(data["overview"],
                         {"overflow_lines": 2, "build_wrap_overflow_lines": 2,
                          "error_count": 0, "choice_invalid": [],
                          "npc_count": 4},
                         "paper_star_text overview 不符")
        self.assertEqual(set(data["npcs"]),
                         {"requester", "star", "receiver", "courier"})
        req = data["npcs"]["requester"]
        overflow_req = [(pg["index"], ln["index"], ln["length"])
                        for pg in req["prompt"]["pages"]
                        for ln in pg["lines"] if ln["overflow"]]
        self.assertEqual(overflow_req, [(0, 2, 30)],
                         "requester.prompt 仅 Yes/No 选择行（长度 30>23）溢出")
        star = data["npcs"]["star"]
        overflow_star = [(pg["index"], ln["index"], ln["length"])
                         for pg in star["prompt"]["pages"]
                         for ln in pg["lines"] if ln["overflow"]]
        self.assertEqual(overflow_star, [(0, 2, 30)],
                         "star.prompt 仅 Yes/No 选择行溢出")
        miss_yes = req["yes_text"]["pages"][0]["lines"][0]["missing_glyphs"]
        self.assertEqual(miss_yes, ["星", "谜"],
                         "requester.yes_text 首行应缺 星/谜 两字")
        for nid, field in (("requester", "prompt"), ("star", "prompt"),
                           ("star", "yes_text"), ("receiver", "prompt"),
                           ("courier", "prompt")):
            missing = [ln["missing_glyphs"] for pg in
                       data["npcs"][nid][field]["pages"]
                       for ln in pg["lines"] if ln["missing_glyphs"]]
            self.assertTrue(missing,
                            f"{nid}.{field} 应检测到缺字形 星")
            self.assertTrue(any("星" in m for m in missing),
                            f"{nid}.{field} 缺字应包含 星")
        self.assertTrue(req["prompt"]["choice"]["present"])
        self.assertTrue(req["prompt"]["choice"]["valid"])
        self.assertEqual(req["prompt"]["choice"]["line_count"], 3)
        kinds = {t["sequence"] for t in req["prompt"]["controls"]}
        self.assertIn("\\C", kinds, "prompt 控制序列应含 \\C")
        self.assertIn("&", kinds, "prompt 控制序列应含换行 &")
        yes_kinds = {t["sequence"] for t in req["yes_text"]["controls"]}
        self.assertIn("/%%", yes_kinds, "yes_text 应含终止符 /%%")
        ident = req["yes_text"]["preview_identity"]
        for key in ("schema", "defn_sha256", "patch_id", "npc", "text_field",
                    "language", "font", "line_width"):
            self.assertIn(key, ident, f"preview_identity 缺字段 {key}")
        self.assertEqual(ident["text_field"], "yes_text")
        self.assertEqual(ident["npc"], "requester")
        self.assertEqual(ident["language"], "zh")
        self.assertEqual(ident["font"], "typer31_cjk")
        self.assertEqual(ident["line_width"], 23)

        en_view = _build(REQUESTS_DIR / "demo_text_en.json")
        self.assertEqual(en_view["warnings"], [],
                         "demo_text_en 不应有 warnings")
        edata = en_view["data"]
        self.assertEqual(edata["language"], "en")
        self.assertEqual(edata["font"], "pixel_ascii")
        self.assertEqual(edata["line_width"], 35)
        self.assertEqual(edata["overview"],
                         {"overflow_lines": 5, "build_wrap_overflow_lines": 0,
                          "error_count": 0, "choice_invalid": [],
                          "npc_count": 2},
                         "demo_text_en overview 不符")
        for nid in ("letter", "keeper"):
            for field in ("prompt", "yes_text", "no_text"):
                for pg in edata["npcs"][nid][field]["pages"]:
                    for line in pg["lines"]:
                        self.assertEqual(line["missing_glyphs"], [],
                                         f"{nid}.{field}: pixel_ascii 不应缺 ASCII 字形")
        keeper_no = edata["npcs"]["keeper"]["no_text"]["pages"][0]["lines"][0]
        self.assertTrue(keeper_no["overflow"])
        self.assertEqual(keeper_no["length"], 48)

        err_view = _build(REQUESTS_DIR / "text_control_errors.json")
        self.assertEqual(err_view["warnings"], [],
                         "text_control_errors 不应有 warnings")
        errdata = err_view["data"]
        self.assertEqual(errdata["overview"]["error_count"], 2,
                         "应同时命中 \\C 后 / 与选择框行数超限两条错误")
        self.assertEqual(errdata["overview"]["choice_invalid"],
                         ["guide.prompt"])
        self.assertEqual(errdata["overview"]["overflow_lines"], 1)
        prompt = errdata["npcs"]["guide"]["prompt"]
        self.assertTrue(prompt["choice"]["present"])
        self.assertFalse(prompt["choice"]["valid"],
                         "含错误的选择框 choice.valid 应为 false")
        self.assertEqual(prompt["choice"]["line_count"], 4)
        messages = " ".join(e["message"] for e in prompt["errors"])
        self.assertIn("\\C 后紧跟 /", messages,
                      "错误信息应包含 \\C 后紧跟 / 真雷")
        self.assertIn("超过 3 行限制", messages,
                      "错误信息应包含选择框 4>3 行限制")
        self.assertEqual(len(prompt["errors"]), 2,
                         "guide.prompt 应正好报 2 条错误")

    # -- diff ------------------------------------------------------------

    def test_diff_conflict_fixture(self):
        view = _build(FIXTURES_DIR / "diff_conflict.json")
        self.assertEqual(view["warnings"], [],
                         "diff_conflict 不应有 warnings")
        data = view["data"]
        self.assertTrue(data["expected_present"],
                        "diff_conflict 应提供 expected")
        self.assertEqual(data["gaps"], [], "diff_conflict 不应有 gaps")
        expected_counts = {
            "rooms": {"matched": 3, "extra": 0, "missing": 0,
                      "actual_only": 0, "total": 3},
            "instances": {"matched": 2, "extra": 1, "missing": 1,
                          "actual_only": 0, "total": 4},
            "text": {"matched": 2, "extra": 1, "missing": 1,
                     "actual_only": 0, "total": 4},
            "script": {"matched": 2, "extra": 1, "missing": 0,
                       "actual_only": 0, "total": 3},
            "fonts": {"matched": 2, "extra": 0, "missing": 0,
                      "actual_only": 0, "total": 2},
        }
        for cat, counts in expected_counts.items():
            self.assertEqual(data["counts"][cat], counts,
                             f"diff_conflict {cat} counts 不符")
            status_counts = {"matched": 0, "extra": 0, "missing": 0,
                             "actual_only": 0}
            for item in data["categories"][cat]["items"]:
                self.assertIn(item["status"], status_counts)
                status_counts[item["status"]] += 1
                self.assertIsInstance(item["refs"], list,
                                      f"{cat} item {item['id']} 应带 refs 列表")
            for status, count in counts.items():
                if status == "total":
                    continue
                self.assertEqual(
                    status_counts[status], count,
                    f"{cat}: 实际状态计数 {status_counts} 与 counts 不一致")
        # extra/missing 至少存在于三类资源中
        extra_items = [(cat, item["id"]) for cat in data["categories"]
                       for item in data["categories"][cat]["items"]
                       if item["status"] == "extra"]
        missing_items = [(cat, item["id"]) for cat in data["categories"]
                         for item in data["categories"][cat]["items"]
                         if item["status"] == "missing"]
        self.assertTrue(
            {"instances", "text", "script"} <= {c for c, _ in extra_items},
            f"extra 应覆盖 instances/text/script（实际 {extra_items}）")
        self.assertTrue(
            {"instances", "text"} <= {c for c, _ in missing_items},
            f"missing 应覆盖 instances/text（实际 {missing_items}）")
        by_item = data["links"]["by_item"]
        by_ref = data["links"]["by_ref"]
        pairs = data["links"]["pairs"]
        for required_ref in ("npcs.alpha", "npcs.beta", "doors.to_turn_in"):
            self.assertIn(required_ref, by_ref,
                          f"links.by_ref 应包含 {required_ref}")
            self.assertTrue(by_ref[required_ref],
                            f"links.by_ref[{required_ref}] 不能为空")
        self.assertIn("room_ruins4", by_item,
                      "room_ruins4 差异项应关联 refs")
        self.assertIn("npcs.alpha", by_item["room_ruins4"],
                      "room_ruins4 应双向关联 npcs.alpha")
        self.assertIn("gml_Script_conflict_alpha_step", by_item)
        self.assertIn("npcs.alpha", by_item["gml_Script_conflict_alpha_step"])
        self.assertIn("doors.to_turn_in",
                      by_item["added:room_ruins1:obj_npc_marker:220:280"],
                      "实例行应通过 links 关联 doors.to_turn_in")
        text_beta_items = [iid for iid in by_item if iid.startswith("text:")]
        self.assertTrue(
            any("npcs.beta" in by_item[iid] for iid in text_beta_items),
            f"文本差异项应有 refs 关联 npcs.beta（文本项: {text_beta_items}）")
        for pair in pairs:
            self.assertIn(pair["item"], by_item)
            self.assertIn(pair["ref"], by_ref)
            self.assertIn(pair["ref"], by_item[pair["item"]])
            self.assertIn(pair["item"], by_ref[pair["ref"]])
        self.assertEqual(
            sum(len(v) for v in by_item.values()), len(pairs),
            "by_item 与 pairs 的关联边数应一致")
        merged_refs = set()
        for refs in by_item.values():
            merged_refs.update(refs)
        self.assertTrue({"npcs.alpha", "npcs.beta", "doors.to_turn_in"}
                        <= merged_refs)
        # 至少一项冲突差异带可定位 refs
        extra_refs = [item["refs"] for item in
                      data["categories"]["rooms"]["items"]]
        self.assertTrue(any("npcs.alpha" in refs for refs in extra_refs))

    def test_diff_legacy_fixture(self):
        view = _build(FIXTURES_DIR / "diff_legacy.json")
        data = view["data"]
        self.assertTrue(data.get("conversion_applied"),
                        "旧版 diff 应标记 conversion_applied")
        self.assertEqual(len(data["conversion"]), 8,
                         "应产生 1 条 schema 转换 + 7 条旧键重命名")
        kinds = [c["kind"] for c in data["conversion"]]
        self.assertIn("schema-rename", kinds)
        self.assertEqual(kinds.count("rename"), 7)
        joined_warnings = " ".join(view["warnings"])
        for token in ("deterline.o7-diff/v0", "strings_ops",
                      "instances_added", "code_changed", "rooms_changed",
                      "fonts_changed"):
            self.assertIn(token, joined_warnings,
                          f"旧版转换 warnings 应说明 {token}")
        self.assertTrue(data["expected_present"])
        self.assertEqual(data["gaps"], [])
        expected_counts = {"rooms": 1, "instances": 1, "text": 1,
                           "script": 2, "fonts": 1}
        for cat, matched in expected_counts.items():
            self.assertEqual(data["counts"][cat]["matched"], matched,
                             f"legacy {cat} 应全部 matched")
            self.assertEqual(data["counts"][cat]["extra"], 0,
                             f"legacy {cat} 不应有 extra")
            self.assertEqual(data["counts"][cat]["missing"], 0,
                             f"legacy {cat} 不应有 missing")
        for cat in data["categories"]:
            for item in data["categories"][cat]["items"]:
                self.assertEqual(item["status"], "matched",
                                 f"legacy {cat} item {item['id']} 应 matched")

    def test_diff_incomparable_fixture(self):
        view = _build(FIXTURES_DIR / "diff_incomparable.json")
        data = view["data"]
        self.assertFalse(data["expected_present"],
                         "diff_incomparable 故意不含 expected")
        self.assertEqual(len(data["gaps"]), 6,
                         "应有五类 evidence_gap + side_by_side scope mismatch")
        gap_categories = {g["category"] for g in data["gaps"]}
        self.assertEqual(
            gap_categories,
            {"rooms", "instances", "text", "script", "fonts",
             "side_by_side"},
            "gaps 类别不符")
        for gap in data["gaps"]:
            self.assertTrue(gap["reason"].strip(),
                            "gap 必须有可读原因")
            self.assertTrue(gap["resample"].strip(),
                            "gap 必须附 resample 补采说明")
        scope_gaps = [g for g in data["gaps"]
                      if g["kind"] == "sample_scope_mismatch"]
        self.assertEqual(len(scope_gaps), 1)
        self.assertEqual(scope_gaps[0]["category"], "side_by_side")
        self.assertEqual(len(view["warnings"]), 2,
                         "应提示 sample_scope 不可比与 actual_only 证据缺口")
        warnings_joined = " ".join(view["warnings"])
        self.assertIn("sample_scope", warnings_joined)
        self.assertIn("D03.25", warnings_joined)
        sb = data["side_by_side"]
        self.assertFalse(sb["comparable"],
                         "sample_scope 不一致时并排不可比")
        self.assertIn("sample_scope", sb["reason"])
        for cat in ("rooms", "instances", "text", "script", "fonts"):
            counts = data["counts"][cat]
            self.assertEqual(counts["matched"], 0)
            self.assertEqual(counts["extra"], 0)
            self.assertEqual(counts["missing"], 0)
            self.assertEqual(counts["actual_only"], 1,
                             f"{cat} 缺 expected 应全部 actual_only")
            for item in data["categories"][cat]["items"]:
                self.assertEqual(item["status"], "actual_only")

    def test_diff_candidates_fixture(self):
        view = _build(FIXTURES_DIR / "diff_candidates.json")
        self.assertEqual(view["warnings"], [],
                         "diff_candidates 不应有 warnings")
        data = view["data"]
        self.assertTrue(data["expected_present"])
        self.assertEqual(data["gaps"], [])
        self.assertIn("side_by_side", data,
                      "含 structured_b 时应输出 side_by_side")
        sb = data["side_by_side"]
        self.assertTrue(sb["comparable"],
                        "sample_scope 一致时 A/B 应可比")
        self.assertIsNone(sb["reason"])
        for cat in ("rooms", "instances", "text", "script", "fonts"):
            self.assertEqual(data["counts"][cat]["matched"] > 0, True,
                             f"候选 A 对 expected {cat} 应有 matched")
            self.assertTrue(sb["only_a"][cat],
                            f"side_by_side.only_a.{cat} 不应为空")
            self.assertTrue(sb["only_b"][cat],
                            f"side_by_side.only_b.{cat} 不应为空")
            self.assertEqual(sb["resources"][cat]["only_a"],
                             sb["only_a"][cat])
            self.assertEqual(sb["resources"][cat]["only_b"],
                             sb["only_b"][cat])
        self.assertIn("room_ruins5", sb["only_a"]["rooms"])
        self.assertIn("room_ruins0", sb["only_b"]["rooms"])
        self.assertEqual(data["counts"]["rooms"]["matched"], 2)
        self.assertEqual(data["counts"]["rooms"]["extra"], 0)

    # -- receipt ---------------------------------------------------------

    def test_receipt_full_fixture(self):
        view = _build(FIXTURES_DIR / "receipt_full.json")
        self.assertEqual(view["warnings"], [],
                         "receipt_full 不应有 warnings")
        data = view["data"]
        self.assertEqual(data["stage_order"],
                         ["build", "apply", "undo"],
                         "阶段顺序应始终为 build/apply/undo")
        self.assertEqual([s["stage"] for s in data["stages"]],
                         ["build", "apply", "undo"])
        self.assertEqual([s["status"] for s in data["stages"]],
                         ["ok", "undone", "undone"],
                         "build=ok，apply status=undone，undo 派生 undone")
        self.assertEqual(data["stages"][0]["receipt_schema"],
                         "deterline.storyline-build/v2")
        self.assertEqual(data["stages"][1]["receipt_schema"],
                         "deterline.storyline-apply/v1")
        self.assertIn("derived_from", data["stages"][2],
                      "undo 阶段应标注由 apply 派生")
        self.assertEqual(data["stages"][2]["derived_from"].count("apply"), 1)
        hc = data["hash_chain"]
        self.assertEqual(hc["baseline"], SHA1)
        self.assertEqual(hc["before"], SHA1)
        self.assertEqual(hc["after"], SHA2)
        self.assertEqual(hc["product"], SHA2)
        self.assertEqual(hc["undo_after"], SHA1)
        checks = hc["continuity"]
        self.assertEqual(len(checks), 4,
                         "连续性应包含 4 项指纹链核对")
        self.assertEqual(
            [c["check"] for c in checks],
            ["build_baseline == apply_baseline",
             "apply_before == build_baseline",
             "apply_after == product_sha256",
             "undo_after == before"])
        for check in checks:
            self.assertTrue(check["ok"],
                            f"连续性核对应通过: {check['check']} -> {check['detail']}")
            self.assertIn("一致", check["detail"])
            self.assertNotIn("不一致", check["detail"])
        backup_points = hc["backup_points"]
        self.assertEqual(len(backup_points), 1,
                         "备份点应按 name+sha 去重后保留 1 项")
        bp = backup_points[0]
        self.assertEqual(bp["name"], "fixture_game.ios.bak.20261218")
        self.assertEqual(bp["sha256"], SHA1)
        self.assertEqual(bp["source"], "apply.backup")
        self.assertEqual(data["backup_points"], backup_points)
        for stage in data["stages"]:
            self.assertTrue(stage["commands"],
                            f"阶段 {stage['stage']} 应包含只读占位命令")
            for cmd in stage["commands"]:
                self.assertIn("<", cmd["command"],
                              "占位命令应以 <...> 表示路径参数")
                self.assertNotIn("/Users/", cmd["command"])
                self.assertNotIn("C:\\", cmd["command"])
            self.assertEqual(stage["next_steps"], [],
                             f"完整回执阶段 {stage['stage']} 不应有 next_steps")
            for key in ("target", "product", "workspace", "backup"):
                val = stage["paths"].get(key)
                if val is not None:
                    self.assertNotIn(
                        "/", val,
                        f"{stage['stage']}.paths.{key} 应仅 basename（收到 {val!r}）")
                    self.assertNotIn(
                        "\\", val,
                        f"{stage['stage']}.paths.{key} 应仅 basename（收到 {val!r}）")
        self.assertEqual(data["conversion"], [])
        self.assertEqual(data["unknown_receipts"], [])
        self.assertIsNone(data["filter"])
        dumped = _canonical(view)
        self.assertNotIn("/Users/", dumped)
        self.assertNotIn("C:\\", dumped)

    def test_receipt_interrupted_fixture(self):
        view = _build(FIXTURES_DIR / "receipt_interrupted.json")
        self.assertEqual(len(view["warnings"]), 1,
                         "应提示 apply 缺 backup 无法列备份点")
        self.assertIn("backup", view["warnings"][0])
        self.assertIn("缺", view["warnings"][0])
        data = view["data"]
        self.assertEqual([s["stage"] for s in data["stages"]],
                         ["build", "apply", "undo"])
        self.assertEqual([s["status"] for s in data["stages"]],
                         ["ok", "error", "missing"],
                         "build=ok，apply=error，undo 缺回执为 missing")
        build, apply, undo = data["stages"]
        self.assertEqual(build["next_steps"], [])
        self.assertEqual(apply["status"], "error")
        self.assertTrue(any("error:" in ev and "合成演示" in ev
                            for ev in apply["evidence"]),
                        "apply evidence 应保留合成 error 详情")
        self.assertEqual(len(apply["next_steps"]), 2,
                         "apply 应有 error 修复与备份确认 2 条 next_steps")
        apply_next = " ".join(apply["next_steps"])
        self.assertIn("修复后重新执行 apply", apply_next)
        self.assertIn("备份文件", apply_next)
        self.assertEqual(len(undo["next_steps"]), 2,
                         "undo 缺失应有补齐建议与占位命令 2 条 next_steps")
        undo_next = " ".join(undo["next_steps"])
        self.assertIn("补齐 undo 阶段回执", undo_next)
        self.assertIn("storyline-undo", undo_next)
        for stage in (apply, undo):
            self.assertTrue(all("只读解释" in s and "前台 CLI" in s
                                for s in stage["next_steps"]),
                            f"{stage['stage']} next_steps 应注明只读/回前台 CLI")
            self.assertTrue(stage["commands"],
                            f"{stage['stage']} 应有占位命令")
        hc = data["hash_chain"]
        self.assertEqual(hc["baseline"], SHA1)
        self.assertEqual(hc["before"], SHA1)
        self.assertIsNone(hc["after"], "失败 apply 缺 after_sha256 应为 null")
        self.assertEqual(hc["product"], SHA2)
        self.assertIsNone(hc["undo_after"])
        self.assertEqual(hc["backup_points"], [])
        self.assertEqual(data["backup_points"], [])
        checks = hc["continuity"]
        self.assertEqual([c["ok"] for c in checks],
                         [True, True, False, False],
                         "连续性应前两项通过、缺 after/undo_after 两项失败")
        for check in checks[2:]:
            self.assertIn("不可核对", check["detail"])
        self.assertEqual(data["conversion"], [])
        self.assertEqual(data["unknown_receipts"], [])

    # -- bundle ----------------------------------------------------------

    def test_bundle_sample(self):
        view = _build(REQUESTS_DIR / "bundle_sample.json")
        self.assertEqual(view["schema"], visual.BUNDLE_SCHEMA,
                         "bundle 顶层 schema 应为 deterline.visual-bundle/v1")
        self.assertEqual(view["kind"], "bundle")
        self.assertEqual(view["warnings"], [],
                         "bundle_sample 不应有 warnings")
        self.assertEqual(view["data"]["kind_order"],
                         ["route", "session", "text"],
                         "kind_order 应回显子请求顺序")
        self.assertEqual(len(view["views"]), 3,
                         "顶层应镜像 3 个子视图")
        self.assertEqual(view["views"], view["data"]["views"])
        for child in view["views"]:
            self.assertEqual(child["schema"], visual.VISUAL_SCHEMA,
                             "子视图应保留自身 visual/v1 schema")
            self.assertTrue(child["legend"], "子视图 legend 不能为空")
            self.assertIn("不只靠颜色",
                          child["a11y"]["encoding"],
                          "子视图 a11y 应保留非颜色编码声明")
            self.assertEqual(len(child["input"]["sha256"]), 64)
        self.assertEqual([c["kind"] for c in view["views"]],
                         ["route", "session", "text"])
        self.assertEqual(len(view["commands"]), 3,
                         "3 个子视图应生成 3 条占位 CLI 命令")
        for cmd in view["commands"]:
            self.assertIn("<request.json>", cmd["command"],
                          "bundle 占位命令应使用 <request.json>")
            self.assertEqual(cmd["evidence_level"], "static")
            self.assertNotIn("/Users/", cmd["command"])
        self.assertEqual(len(view["limitations"]), 4,
                         "应包含 4 条限制说明")
        lim = " ".join(view["limitations"])
        for token in ("纯 JSON", "UTMT", "不启动游戏", "basename"):
            self.assertIn(token, lim,
                          f"bundle limitations 应说明 {token}")
        self.assertEqual(view["title"],
                         "D03 收口样例 bundle（纯合成，三视图共用定义）")
        expected_sha = hashlib.sha256(
            _load(REQUESTS_DIR / "bundle_sample.json")["requests"][0][
                "defn_text"].encode("utf-8")).hexdigest()
        self.assertEqual(view["definition_sha256"], expected_sha,
                         "三个子视图共用同一定义，顶层 definition_sha256 应为该 sha")
        self.assertEqual(view["definition_sha256s"], [expected_sha])
        self.assertEqual(view["data"]["definition_sha256"], expected_sha)
        dumped = _canonical(view)
        for marker in FORBIDDEN_TEXT:
            self.assertNotIn(marker, dumped,
                             f"bundle 输出含真实路径标记 {marker!r}")

    # -- 新契约字段、上限与文档一致性 -------------------------------------

    def test_docs_cover_new_contract_and_checklist_raw_request(self):
        readme = _read_text(VISUAL_DIR / "README.md")
        checklist = _read_text(VISUAL_DIR / "checklist.md")
        for token in ("sample_scope_b", "build_wrap", "camera_model",
                      "empty_box_signature", "■", "data.base_maps",
                      "camera_reference", "MAX_ROOM_RISKS",
                      "MAX_VISUAL_REQUEST_BYTES", "D03.34 实测记录"):
            self.assertIn(token, readme,
                          f"README.md 应说明新契约/实测字段 {token!r}")
        for token in ("#visualRequestJson", "#visualRequestApply",
                      "#visualStructuredInput", "#visualReceiptInput",
                      "paper_star_room.json", "view_x = world_x - viewport.x",
                      "view_y = world_y - viewport.y", "build_wrap",
                      "camera_model", "empty_box_signature", "■",
                      "task_graph.groups", "cross_links", "sample_scope_b",
                      "真实 Chrome 自动化 E2E 已跑", "人工/辅助技术复验卡"):
            self.assertIn(token, checklist,
                          f"checklist.md 应包含可执行复验字段 {token!r}")

    def test_new_contract_fields_limits_and_sample_scope_b(self):
        # route：task_graph groups/cross_links 与统一死路字形 ■
        route_view = _build(REQUESTS_DIR / "paper_star_route.json")
        dead = [e for e in route_view["legend"] if e["key"] == "dead_end"]
        self.assertTrue(dead, "route legend 应含 dead_end")
        self.assertEqual(dead[0]["glyph"], "■",
                         "死路字形应统一为 ■（原 ✕ 已改）")
        tg = route_view["data"]["task_graph"]
        self.assertEqual([g["id"] for g in tg["groups"]], ["default"])
        self.assertEqual(tg["cross_links"], [])
        grouped_req = _load(REQUESTS_DIR / "paper_star_route.json")
        grouped_req["options"]["chapters"] = {
            "not_started": "chapter_accept", "accepted": "chapter_accept",
            "rejected": "chapter_accept", "carrying": "chapter_delivery",
            "delivered": "chapter_delivery", "thanked": "chapter_delivery",
        }
        grouped_req["options"]["collapse"] = ["chapter_delivery"]
        grouped = visual.build_view(grouped_req)["data"]["task_graph"]
        group_map = {g["id"]: g for g in grouped["groups"]}
        self.assertEqual(set(group_map),
                         {"chapter_accept", "chapter_delivery"})
        self.assertTrue(group_map["chapter_delivery"]["collapsed"])
        cross = grouped["cross_links"]
        self.assertTrue(cross, "跨组 transition 应保留在 task_graph.cross_links")
        self.assertEqual(cross[0]["id"], "transition:carrying")
        self.assertEqual(cross[0]["from_group"], "chapter_accept")
        self.assertEqual(cross[0]["to_group"], "chapter_delivery")

        # room：base_maps/ref 不含 name、camera_reference、风险计数
        room_data = _build(REQUESTS_DIR / "paper_star_room.json")["data"]
        self.assertEqual(room_data["base_maps"], {})
        for alias in ("start", "pickup", "turn_in"):
            room = room_data["rooms"][alias]
            self.assertNotIn("name", room["base_map"])
            self.assertFalse(room["risks_truncated"])
            self.assertEqual(room["risks_total"], len(room["risks"]))
            ref = room["camera_reference"]
            self.assertEqual(ref["top_box_offset_y"], 55)
            self.assertEqual(ref["bottom_box_offset_y"], 210)
            self.assertEqual(
                ref["empty_box_signature"]["relative_offset_px"],
                [0, -240] if alias != "turn_in" else [0, 0])
        room_req = _load(REQUESTS_DIR / "paper_star_room.json")
        png = b"\x89PNG\r\n\x1a\nfake-png-body"
        room_req["options"]["base_map"] = {
            "kind": "inline", "mime": "image/png", "name": "bg.png",
            "data_base64": base64.b64encode(png).decode("ascii"),
        }
        inline = visual.build_view(room_req)["data"]
        self.assertEqual(set(inline["base_maps"]), {"base_map_0"})
        self.assertEqual(inline["base_maps"]["base_map_0"]["name"], "bg.png")
        for alias in ("start", "pickup", "turn_in"):
            bm = inline["rooms"][alias]["base_map"]
            self.assertEqual(bm["ref"], "base_map_0")
            self.assertNotIn("name", bm)
            self.assertNotIn("data_base64", bm)

        # text：build_wrap / camera_model / empty_box_signature
        tdata = _build(REQUESTS_DIR / "paper_star_text.json")["data"]
        self.assertEqual(tdata["overview"]["build_wrap_overflow_lines"], 2)
        self.assertEqual(tdata["camera_model"]["top_box_offset_y"], 55)
        self.assertEqual(tdata["camera_model"]["bottom_box_offset_y"], 210)
        sig = tdata["empty_box_signature"]
        self.assertIn("view", sig["relative_offset_formula"])
        self.assertIsNone(sig["relative_offset_px"])
        self.assertTrue(sig["detectable_in_pure_model"])
        bw = tdata["npcs"]["requester"]["prompt"]["build_wrap"]
        self.assertTrue(bw["applied"])
        self.assertEqual(bw["mode"], "b03-wrap")
        self.assertEqual(bw["overflow_lines"], 1)
        self.assertFalse(bw["changed"])
        en_data = _build(REQUESTS_DIR / "demo_text_en.json")["data"]
        self.assertFalse(
            en_data["npcs"]["letter"]["prompt"]["build_wrap"]["applied"])
        self.assertEqual(en_data["overview"]["build_wrap_overflow_lines"], 0)

        # diff：sample_scope_b 顶层白名单 + 不一致 warning
        diff_req = _load(FIXTURES_DIR / "diff_conflict.json")
        same = copy.deepcopy(diff_req)
        same["sample_scope_b"] = copy.deepcopy(same["sample_scope"])
        self.assertEqual(visual.build_view(same)["warnings"], [])
        different = copy.deepcopy(diff_req)
        different["sample_scope_b"] = {"kind": "other-scope"}
        mismatch = visual.build_view(different)
        self.assertTrue(any("sample_scope" in w for w in mismatch["warnings"]),
                        "sample_scope_b 不一致应产生 warning")

        # schema 可省略或 null；bundle title 脱敏/长度上限
        no_schema = _load(REQUESTS_DIR / "paper_star_route.json")
        no_schema.pop("schema")
        self.assertEqual(visual.build_view(no_schema)["kind"], "route")
        null_schema = _load(REQUESTS_DIR / "paper_star_route.json")
        null_schema["schema"] = None
        self.assertEqual(visual.build_view(null_schema)["kind"], "route")
        bundle_req = _load(REQUESTS_DIR / "bundle_sample.json")
        bundle_req["title"] = "/Users/demo/private/bundle 审核包"
        scrubbed = visual.build_view(bundle_req)["title"]
        self.assertNotIn("/Users/", scrubbed)
        self.assertTrue(scrubbed.strip())
        bundle_req["title"] = "x" * 201
        with self.assertRaises(errors.ValidationError):
            visual.build_view(bundle_req)
        self.assertEqual(visual.MAX_ROOM_RISKS, 500)
        self.assertEqual(visual.MAX_VISUAL_REQUEST_BYTES, 2 * 1024 * 1024)
        self.assertEqual(visual.MAX_VISUAL_TITLE_CHARS, 200)

    # -- 只读/失败关闭附加验证 -------------------------------------------

    def test_samples_do_not_use_inline_game_assets_or_unknown_schema(self):
        # 所有样例均不使用 inline PNG/大块 base64，也不需要真实游戏文件
        for path, request in _all_samples():
            dumped = _canonical(request)
            self.assertNotIn("data_base64", dumped)
            self.assertLess(len(dumped), 100000,
                            f"{path.name} 过大，可能误嵌入真实数据")
        # 版本漂移/未知 diff schema 应在进程内被拒绝，不返回伪造视图
        bad_schema = _load(FIXTURES_DIR / "diff_conflict.json")
        bad_schema["structured"]["schema"] = "deterline.o7-diff/v999"
        with self.assertRaises(errors.ValidationError) as ctx:
            visual.build_view(bad_schema)
        self.assertIn("不受支持", str(ctx.exception),
                      "未知 diff schema 应明确拒绝并说明不受支持")
        bad_req_schema = _load(REQUESTS_DIR / "paper_star_route.json")
        bad_req_schema["schema"] = "deterline.visual-request/v0"
        with self.assertRaises(errors.ValidationError) as ctx2:
            visual.build_view(bad_req_schema)
        self.assertIn("版本漂移", str(ctx2.exception),
                      "请求 schema 漂移应明确拒绝")


if __name__ == "__main__":
    unittest.main()
