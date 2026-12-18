"""D03 可视推演后端测试（纯离线；无 UTMT/游戏/真实存档/网络外发）。

覆盖：公共 schema/确定性/错误、route、room、session、text、diff、receipt、
bundle、CLI（进程内 mock sys.argv）、工作台 HTTP（http.client 127.0.0.1）、
命令注册与文档生成一致性。文件写入只用 tempfile 目录。
"""

import base64
import contextlib
import copy
import hashlib
import io
import json
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from deterline import errors, visual, storyline  # noqa: E402
from deterline.storyline import yaml_min  # noqa: E402

SAMPLE_PAPER = REPO / "samples" / "projects" / "paper_star" / "defn.yaml"
PAPER_TEXT = SAMPLE_PAPER.read_text(encoding="utf-8")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _yaml_q(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _v2_def(*, patch_id="det_visual_t", cjk=True, rooms=None, npcs=None,
            doors=None, order=None, states=None, flag_id=None):
    rooms = rooms or {"a": "room_a"}
    if npcs is None:
        npcs = {
            "n1": {
                "room": "a", "object": "obj_npc_marker",
                "x": 100, "y": 100, "range": 60,
                "prompt": "* Hello./%%",
            }
        }
    if doors is None:
        doors = {}
    if order is None:
        order = [f"npc:{nid}" for nid in npcs] + [
            f"door:{did}" for did in doors]
    lines = [
        f"schema: {storyline.DEFN_SCHEMA_V2}",
        f"patch_id: {patch_id}",
    ]
    if flag_id is not None:
        lines.append(f"flag_id: {flag_id}")
    lines.append(f"cjk: {'true' if cjk else 'false'}")
    lines.append("rooms:")
    for alias, name in rooms.items():
        lines.append(f"  {alias}: {_yaml_q(name)}")
    lines.append("npcs:")
    field_order = ("room", "object", "x", "y", "range", "prompt",
                   "yes_text", "no_text", "once")
    for nid, spec in npcs.items():
        lines.append(f"  {nid}:")
        keys = list(field_order) + [k for k in spec if k not in field_order]
        for key in keys:
            if key not in spec:
                continue
            val = spec[key]
            if key in ("x", "y", "range"):
                lines.append(f"    {key}: {int(val)}")
            elif key == "once":
                lines.append(f"    {key}: {'true' if val else 'false'}")
            else:
                lines.append(f"    {key}: {_yaml_q(str(val))}")
    if doors:
        lines.append("doors:")
        for did, spec in doors.items():
            lines.append(f"  {did}:")
            for key in ("from", "to", "x", "y", "spawn_x", "spawn_y"):
                val = spec[key]
                if key in ("from", "to"):
                    lines.append(f"    {key}: {_yaml_q(str(val))}")
                else:
                    lines.append(f"    {key}: {int(val)}")
    lines.append("order:")
    for ref in order:
        lines.append(f"  - {_yaml_q(ref)}")
    if states is not None:
        lines.append("states:")
        lines.append(f"  persistence: {states.get('persistence', 'session')}")
        lines.append(f"  initial: {states['initial']}")
        smap = states.get("map", {})
        for sid in sorted(smap):
            spec = smap[sid]
            if not spec:
                lines.append(f"  {sid}:")
                continue
            lines.append(f"  {sid}:")
            enter = spec.get("enter")
            if enter is not None:
                lines.append("    enter:")
                for k in ("npc", "answer"):
                    if k in enter:
                        if k == "npc":
                            lines.append(f"      npc: {enter[k]}")
                        else:
                            lines.append(f"      answer: {enter[k]}")
            if "require" in spec:
                lines.append(f"    require: {spec['require']}")
            if "code" in spec:
                lines.append(f"    code: {spec['code']}")
    return "\n".join(lines) + "\n"


def _req(kind, **fields):
    out = {"schema": visual.REQUEST_SCHEMA, "kind": kind}
    out.update(fields)
    return out


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def _all_strings(value):
    out = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            out.extend(_all_strings(v))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_all_strings(item))
    return out


class TestVisualCommon(unittest.TestCase):
    def test_schema_shape_and_determinism(self):
        req = _req("route", defn_text=PAPER_TEXT)
        v1 = visual.build_view(req)
        v2 = visual.build_view(req)
        self.assertEqual(v1, v2)
        self.assertEqual(v1["schema"], visual.VISUAL_SCHEMA)
        self.assertEqual(v1["kind"], "route")
        self.assertTrue(v1["tool_version"])
        self.assertEqual(v1["input"]["sha256"], _sha(_canon(req)))
        self.assertEqual(v1["input"]["defn_sha256"], _sha(PAPER_TEXT))
        self.assertTrue(v1["legend"])
        for item in v1["legend"]:
            self.assertEqual(set(item), {"key", "label", "glyph",
                                         "pattern", "text"})
        self.assertEqual(v1["a11y"]["encoding"],
                         "text+glyph+pattern，不只靠颜色")
        self.assertTrue(v1["a11y"]["summary"])
        self.assertIsInstance(v1["warnings"], list)
        self.assertIsInstance(v1["data"], dict)

    def test_unknown_kind_and_bad_schema_rejected(self):
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("bogus"))
        self.assertIn("kind", str(cm.exception))
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view({"schema": "deterline.visual-request/v0",
                               "kind": "route", "defn_text": PAPER_TEXT})
        self.assertIn("schema", str(cm.exception))
        with self.assertRaises(errors.ValidationError):
            visual.build_view([1, 2])
        with self.assertRaises(errors.ValidationError):
            visual.build_view({"schema": visual.REQUEST_SCHEMA})
        with self.assertRaises(errors.ValidationError):
            visual.build_view({"kind": "route", "defn_text": 123})
        # 路由拒绝 v1 定义（带原因）
        v1 = ("schema: deterline.storyline/v1\npatch_id: det_v1\n"
              "room: room_ruins1\nnpc:\n  x: 1\n")
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("route", defn_text=v1))
        msg = str(cm.exception)
        self.assertIn("schema", msg)
        self.assertNotIn("Traceback", msg)

    def test_build_view_does_no_io_or_writes(self):
        req = _req("route", defn_text=PAPER_TEXT)
        with mock.patch("builtins.open",
                        side_effect=AssertionError("visual 不得做 IO")):
            view = visual.build_view(req)
        self.assertEqual(view["kind"], "route")
        with mock.patch("builtins.open",
                        side_effect=AssertionError("visual 不得做 IO")):
            visual.build_view(_req("text", defn_text=PAPER_TEXT))

    def test_bundle_schema_constants(self):
        self.assertEqual(visual.BUNDLE_SCHEMA,
                         "deterline.visual-bundle/v1")
        self.assertEqual(visual.VISUAL_SCHEMA, "deterline.visual/v1")
        self.assertEqual(visual.REQUEST_SCHEMA,
                         "deterline.visual-request/v1")
        self.assertEqual(visual.VIEW_KINDS,
                         ("route", "room", "session", "text", "diff",
                          "receipt"))
        self.assertIn("bundle", visual.REQUEST_KINDS)

    def test_unknown_top_level_keys_rejected_for_every_kind(self):
        minimal_diff = {"schema": "deterline.o7-diff/v1"}
        cases = [
            ("route", {"defn_text": PAPER_TEXT, "defn_textB": PAPER_TEXT},
             "defn_textB", "defn_text_b"),
            ("room", {"defn_text": PAPER_TEXT, "plans": {}},
             "plans", "plan"),
            ("session", {"defn_text": PAPER_TEXT, "traces": []},
             "traces", "trace"),
            ("text", {"defn_text": PAPER_TEXT, "bogus": 1},
             "bogus", "options"),
            ("diff", {"structured": minimal_diff, "bogus": 1},
             "bogus", "structured"),
            ("diff", {"structured": minimal_diff, "options": {}},
             "options", "links"),
            ("receipt", {"receipts": [], "bogus": 1},
             "bogus", "receipts"),
            ("bundle", {"requests": [], "bogus": 1},
             "bogus", "requests"),
        ]
        for kind, fields, unknown_key, allowed_hint in cases:
            with self.subTest(kind=kind, unknown=unknown_key):
                with self.assertRaises(errors.ValidationError) as cm:
                    visual.build_view(_req(kind, **fields))
                msg = str(cm.exception)
                self.assertIn(kind, msg)
                self.assertIn(unknown_key, msg)
                self.assertIn("允许", msg)
                self.assertIn(allowed_hint, msg)
        # bundle 子请求同样校验顶层键
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "bundle", requests=[_req(
                    "route", defn_text=PAPER_TEXT, bogus=1)]))
        child_msg = str(cm.exception)
        self.assertIn("bundle.requests[0]", child_msg)
        self.assertIn("route", child_msg)
        self.assertIn("bogus", child_msg)
        self.assertIn("允许", child_msg)

    def test_optional_null_treated_as_omitted_and_required_null_rejected(self):
        # 已知可选字段显式 null 统一视为省略（不报错）
        route = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT, defn_text_b=None,
            options=None))
        self.assertNotIn("graph_diff", route["data"])
        room = visual.build_view(_req(
            "room", defn_text=PAPER_TEXT, plan=None, options=None))
        self.assertIn("rooms", room["data"])
        session = visual.build_view(_req(
            "session", defn_text=PAPER_TEXT, trace=None, trace_b=None,
            options=None))
        self.assertEqual(session["data"]["steps"], [])
        self.assertIsNone(session["data"]["first_blocked"])
        text = visual.build_view(_req(
            "text", defn_text=PAPER_TEXT, options=None))
        self.assertEqual(text["data"]["font"], "typer31_cjk")
        diff = visual.build_view(_req(
            "diff", structured={"schema": "deterline.o7-diff/v1"},
            expected=None, structured_b=None, sample_scope=None, links=None,
            plan=None))
        self.assertFalse(diff["data"]["expected_present"])
        self.assertNotIn("side_by_side", diff["data"])
        receipt = visual.build_view(_req(
            "receipt", receipts=[], options=None, stage=None))
        self.assertEqual([s["status"] for s in receipt["data"]["stages"]],
                         ["missing", "missing", "missing"])
        bundle = visual.build_view(_req(
            "bundle", title=None,
            requests=[_req("text", defn_text=PAPER_TEXT)]))
        self.assertIsNone(bundle["title"])
        # schema 可选字段显式 null 也按省略处理
        no_schema = {"schema": None, "kind": "text", "defn_text": PAPER_TEXT}
        self.assertEqual(visual.build_view(no_schema)["kind"], "text")
        # 必填字段显式 null 仍拒绝（按缺省/类型错误）
        required_null = [
            ("route", {"defn_text": None}),
            ("room", {"defn_text": None}),
            ("session", {"defn_text": None, "trace": []}),
            ("text", {"defn_text": None}),
            ("diff", {"structured": None}),
            ("receipt", {"receipts": None}),
            ("bundle", {"requests": None}),
        ]
        for kind, fields in required_null:
            with self.subTest(kind=kind):
                with self.assertRaises(errors.ValidationError):
                    visual.build_view(_req(kind, **fields))


class TestRoute(unittest.TestCase):
    def test_paper_star_room_and_task_graph(self):
        view = visual.build_view(_req("route", defn_text=PAPER_TEXT))
        self.assertEqual(view["schema"], visual.VISUAL_SCHEMA)
        rg = view["data"]["room_graph"]
        self.assertEqual(rg["start"], "start")
        self.assertEqual(rg["goals"], [])
        nodes = {n["alias"]: n for n in rg["nodes"]}
        self.assertEqual(sorted(nodes), ["pickup", "start", "turn_in"])
        self.assertTrue(nodes["start"]["start"])
        self.assertTrue(all(n["reachable"] for n in nodes.values()))
        self.assertEqual(nodes["start"]["label"], "room_ruins1")
        self.assertEqual(nodes["start"]["ref"], "rooms.start")
        edges = {e["door"]: e for e in rg["edges"]}
        self.assertEqual(len(edges), 4)
        self.assertEqual(edges["to_pickup"]["id"], "door:to_pickup")
        self.assertEqual(edges["to_pickup"]["ref"], "doors.to_pickup")
        self.assertEqual(edges["to_pickup"]["state"], "bidirectional")
        self.assertEqual(edges["back_to_start"]["state"], "bidirectional")
        self.assertEqual(edges["to_turn_in"]["state"], "bidirectional")
        self.assertTrue(edges["to_pickup"]["reachable"])
        tg = view["data"]["task_graph"]
        self.assertFalse(tg["synthetic"])
        self.assertEqual(tg["initial"], "not_started")
        states = {s["id"]: s for s in tg["states"]}
        self.assertEqual(sorted(states), ["accepted", "carrying", "delivered",
                                          "not_started", "rejected",
                                          "thanked"])
        self.assertTrue(states["not_started"]["initial"])
        self.assertTrue(states["thanked"]["terminal"])
        self.assertTrue(states["thanked"]["dead_end"])
        acc = states["accepted"]
        self.assertEqual(acc["ref"], "states.accepted")
        transitions = {e["to"]: e for e in tg["transitions"]}
        self.assertEqual(transitions["accepted"]["from"], "not_started")
        self.assertEqual(transitions["accepted"]["trigger"],
                         {"npc": "requester", "answer": "yes"})
        self.assertTrue(transitions["accepted"]["guarded"])
        self.assertEqual(transitions["delivered"]["ref"], "states.delivered")
        self.assertEqual(transitions["accepted"]["from_ref"],
                         "states.not_started")
        # 无 guard 的 * 条件
        self.assertEqual(transitions["accepted"]["from"], "not_started")

    def test_unguarded_star_condition(self):
        text = _v2_def(states={
            "persistence": "session", "initial": "idle",
            "map": {
                "idle": {},
                "done": {"enter": {"npc": "n1"}},
            },
        })
        view = visual.build_view(_req("route", defn_text=text))
        tg = view["data"]["task_graph"]
        tr = tg["transitions"][0]
        self.assertEqual(tr["from"], "*")
        self.assertFalse(tr["guarded"])
        states = {s["id"]: s for s in tg["states"]}
        self.assertTrue(states["done"]["terminal"])

    def test_closed_doors_dead_end_and_unreachable(self):
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={"closed_doors": ["door:to_turn_in", "back_to_start"]}))
        rg = view["data"]["room_graph"]
        self.assertEqual(rg["reachable_rooms"], ["pickup", "start"])
        self.assertEqual(rg["unreachable_rooms"], ["turn_in"])
        self.assertEqual([d["room"] for d in rg["dead_ends"]], ["pickup"])
        dead = rg["dead_ends"][0]
        self.assertEqual(dead["ref"], "rooms.pickup")
        self.assertIn("无可用出边", dead["reason"])
        edges = {e["door"]: e for e in rg["edges"]}
        self.assertEqual(edges["to_turn_in"]["state"], "closed")
        self.assertFalse(edges["to_turn_in"]["reachable"])
        self.assertEqual(edges["back_to_start"]["state"], "closed")
        nodes = {n["alias"]: n for n in rg["nodes"]}
        self.assertTrue(nodes["pickup"]["dead_end"])
        self.assertFalse(nodes["start"]["dead_end"], "start 不是死路")
        self.assertFalse(nodes["start"]["reachable"] is False)
        # door id 不带 door: 前缀也接受
        view2 = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={"closed_doors": ["to_turn_in"]}))
        self.assertEqual(
            {e["door"]: e["state"]
             for e in view2["data"]["room_graph"]["edges"]}["to_turn_in"],
            "closed")

    def test_goals_exempt_dead_end(self):
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={"goals": ["turn_in", "rooms.turn_in"],
                     "closed_doors": ["back_to_pickup"]}))
        rg = view["data"]["room_graph"]
        self.assertEqual(rg["goals"], ["turn_in"])
        # turn_in 无可用出边但属于 goal，不算死路
        self.assertEqual([d["room"] for d in rg["dead_ends"]], [])
        nodes = {n["alias"]: n for n in rg["nodes"]}
        self.assertTrue(nodes["turn_in"]["goal"])
        self.assertFalse(nodes["turn_in"]["dead_end"])

    def test_groups_collapse_keeps_cross_links(self):
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={
                "chapters": {"rooms.start": "ch1",
                             "rooms.pickup": "ch2",
                             "turn_in": "ch2"},
                "collapse": ["ch2"],
            }))
        rg = view["data"]["room_graph"]
        groups = {g["id"]: g for g in rg["groups"]}
        self.assertEqual(set(groups), {"ch1", "ch2"})
        self.assertEqual(groups["ch1"]["members"], ["start"])
        self.assertEqual(groups["ch2"]["members"], ["pickup", "turn_in"])
        self.assertTrue(groups["ch2"]["collapsed"])
        self.assertFalse(groups["ch1"]["collapsed"])
        self.assertIn("door:to_pickup", groups["ch1"]["external_edges"])
        self.assertTrue(any(c["id"] == "door:to_pickup"
                            for c in groups["ch1"]["cross_links"]))
        self.assertEqual(groups["ch1"]["member_refs"], ["rooms.start"])
        nodes = {n["alias"]: n for n in rg["nodes"]}
        self.assertEqual(nodes["start"]["group"], "ch1")
        self.assertEqual(nodes["pickup"]["group"], "ch2")

    def test_task_graph_groups_cross_links_and_collapse(self):
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={
                "groups": {
                    "state:accepted": "ch1",
                    "states.rejected": "ch1",
                    "npcs.star": "ch2",
                    "npc:receiver": "ch2",
                    "state:thanked": "ch3",
                },
                "collapse": ["ch1"],
            }))
        tg = view["data"]["task_graph"]
        groups = {g["id"]: g for g in tg["groups"]}
        self.assertEqual(set(groups), {"default", "ch1", "ch2", "ch3"})
        self.assertEqual(groups["ch1"]["members"], ["accepted", "rejected"])
        self.assertEqual(groups["ch1"]["member_refs"],
                         ["states.accepted", "states.rejected"])
        self.assertTrue(groups["ch1"]["collapsed"])
        self.assertFalse(groups["ch2"]["collapsed"])
        # npcs.star / npc:receiver 映射经 enter npc 兜底到 task states
        self.assertEqual(groups["ch2"]["members"], ["carrying", "delivered"])
        # 跨组 transitions 保留在 group.cross_links 与顶层 cross_links
        cross_ids = {c["id"] for c in tg["cross_links"]}
        self.assertEqual(cross_ids, {
            "transition:accepted", "transition:rejected",
            "transition:carrying", "transition:thanked",
        })
        self.assertNotIn("transition:delivered", cross_ids,
                         "同组 carrying→delivered 不应进入 cross_links")
        carry = next(c for c in tg["cross_links"]
                     if c["id"] == "transition:carrying")
        self.assertEqual(carry["from"], "accepted")
        self.assertEqual(carry["to"], "carrying")
        self.assertEqual(carry["from_group"], "ch1")
        self.assertEqual(carry["to_group"], "ch2")
        self.assertEqual(carry["ref"], "states.carrying")
        self.assertTrue(carry["guarded"])
        self.assertIn("transition:carrying",
                      groups["ch1"]["external_edges"])
        self.assertTrue(any(
            c["id"] == "transition:carrying"
            for c in groups["ch1"]["cross_links"]))
        # 合成任务链也带 groups/cross_links（npc:star 映射）
        text = PAPER_TEXT.rsplit("states:", 1)[0]
        syn = visual.build_view(_req(
            "route", defn_text=text,
            options={"groups": {"npc:star": "g2",
                                "door:to_pickup": "g2"},
                     "collapse": ["g2"]}))
        stg = syn["data"]["task_graph"]
        sgroups = {g["id"]: g for g in stg["groups"]}
        self.assertIn("g2", sgroups)
        self.assertEqual(sgroups["g2"]["members"],
                         ["door:to_pickup", "npc:star"])
        self.assertTrue(sgroups["g2"]["collapsed"])
        snodes = {n["id"]: n for n in stg["states"]}
        self.assertEqual(snodes["npc:star"]["group"], "g2")
        self.assertTrue(stg["cross_links"])
        self.assertTrue(any(c["id"] == "chain:0->1"
                            for c in stg["cross_links"]))

    def test_task_graph_collapse_unknown_warns_and_no_effect(self):
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={"collapse": ["ghost"]}))
        joined = " ".join(view["warnings"])
        self.assertIn("collapse", joined)
        self.assertIn("ghost", joined)
        self.assertIn("未知分组", joined)
        self.assertIn("不生效", joined)
        for graph in (view["data"]["room_graph"],
                      view["data"]["task_graph"]):
            for group in graph["groups"]:
                self.assertFalse(group["collapsed"],
                                 "未知 collapse id 不得生效")

    def test_route_chapters_groups_conflict_rejected(self):
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "route", defn_text=PAPER_TEXT,
                options={
                    "chapters": {"rooms.start": "ch1"},
                    "groups": {"rooms.start": "ch2"},
                }))
        msg = str(cm.exception)
        for token in ("chapters", "groups", "rooms.start", "冲突"):
            self.assertIn(token, msg, msg)
        same = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT,
            options={
                "chapters": {"rooms.start": "ch1"},
                "groups": {"rooms.start": "ch1"},
            }))
        nodes = {n["alias"]: n for n in same["data"]["room_graph"]["nodes"]}
        self.assertEqual(nodes["start"]["group"], "ch1")

    def test_graph_diff_added_edge_removed_and_changed_node(self):
        text_b = PAPER_TEXT.replace(
            "  turn_in: room_ruins4\n",
            "  turn_in: room_ruins4\n  extra: room_ruins9\n")
        text_b = text_b.replace(
            "  back_to_pickup:\n    from: turn_in\n    to: pickup\n"
            "    x: 150\n    y: 80\n    spawn_x: 150\n    spawn_y: 190\n",
            "  back_to_pickup:\n    from: turn_in\n    to: pickup\n"
            "    x: 150\n    y: 80\n    spawn_x: 150\n    spawn_y: 190\n"
            "  to_extra:\n    from: pickup\n    to: extra\n"
            "    x: 100\n    y: 100\n    spawn_x: 100\n    spawn_y: 100\n")
        text_b = text_b.replace("    code: 4\n", "    code: 5\n")
        text_b = text_b.replace("  - door:back_to_start\n",
                                "  - door:back_to_start\n"
                                "  - door:to_extra\n")
        yaml_min.parse(text_b)  # 自证 YAML 合法
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT, defn_text_b=text_b))
        gd = view["data"]["graph_diff"]
        self.assertEqual(view["data"]["defn_sha256_b"], _sha(text_b))
        self.assertEqual([n["ref"] for n in gd["added_nodes"]],
                         ["rooms.extra"])
        self.assertEqual(gd["added_nodes"][0]["id"], "extra")
        added_edges = {e["id"]: e for e in gd["added_edges"]}
        self.assertIn("door:to_extra", added_edges)
        self.assertEqual(added_edges["door:to_extra"]["ref"],
                         "doors.to_extra")
        self.assertEqual(added_edges["door:to_extra"]["kind"],
                         "room_edge")
        changed = {n["ref"]: n for n in gd["changed_nodes"]}
        self.assertIn("states.delivered", changed)
        self.assertEqual(changed["states.delivered"]["id"], "delivered")
        self.assertEqual(changed["states.delivered"]["detail"]["code"],
                         {"a": 4, "b": 5})
        self.assertEqual(gd["counts"]["added_nodes"], 1)
        self.assertEqual(gd["counts"]["added_edges"], 1)
        self.assertEqual(gd["counts"]["changed_nodes"], 1)

    def test_graph_diff_edge_removed_and_changed(self):
        text_b = PAPER_TEXT.replace(
            "  to_turn_in:\n    from: pickup\n    to: turn_in\n"
            "    x: 150\n    y: 80\n    spawn_x: 150\n    spawn_y: 190\n",
            "  to_turn_in:\n    from: pickup\n    to: turn_in\n"
            "    x: 150\n    y: 90\n    spawn_x: 150\n    spawn_y: 190\n")
        text_b = text_b.replace("  - door:back_to_pickup\n", "")
        text_b = text_b.replace(
            "  back_to_pickup:\n    from: turn_in\n    to: pickup\n"
            "    x: 150\n    y: 80\n    spawn_x: 150\n    spawn_y: 190\n", "")
        view = visual.build_view(_req(
            "route", defn_text=PAPER_TEXT, defn_text_b=text_b))
        gd = view["data"]["graph_diff"]
        self.assertIn("door:back_to_pickup",
                      [e["id"] for e in gd["removed_edges"]])
        changed = {e["id"]: e for e in gd["changed_edges"]}
        self.assertIn("door:to_turn_in", changed)
        self.assertEqual(changed["door:to_turn_in"]["detail"]["y"],
                         {"a": 80, "b": 90})

    def test_synthetic_task_graph_without_states(self):
        text = PAPER_TEXT.rsplit("states:", 1)[0]
        view = visual.build_view(_req("route", defn_text=text))
        tg = view["data"]["task_graph"]
        self.assertTrue(tg["synthetic"])
        self.assertEqual(len(tg["states"]), 8)
        first = tg["states"][0]
        self.assertEqual(first["ref"], "order[0]")
        self.assertEqual(first["item_ref"], "npcs.requester")
        self.assertEqual(first["refs"], ["order[0]", "npcs.requester"])
        self.assertTrue(first["start"])
        self.assertTrue(tg["states"][-1]["goal"])
        self.assertEqual(tg["start"], "npc:requester")
        self.assertEqual(tg["goals"], [tg["states"][-1]["id"]])
        self.assertTrue(any("synthetic" in w for w in view["warnings"]))
        self.assertTrue(all(t["synthetic"] for t in tg["transitions"]))
        self.assertNotIn("graph_diff", view["data"])

    def test_route_options_invalid_rejected(self):
        for options in (
            {"start_room": "ghost"},
            {"goals": ["ghost"]},
            {"closed_doors": ["ghost"]},
            {"chapters": 1},
            {"bogus": 1},
        ):
            with self.subTest(options=options):
                with self.assertRaises(errors.ValidationError):
                    visual.build_view(_req("route", defn_text=PAPER_TEXT,
                                           options=options))

    def test_dead_end_legend_matches_room_and_task_semantics(self):
        view = visual.build_view(_req("route", defn_text=PAPER_TEXT))
        legend = {item["key"]: item for item in view["legend"]}
        text = legend["dead_end"]["text"]
        self.assertIn("房间", text)
        self.assertIn("任务", text)
        self.assertIn("无可用的下一步", text)
        self.assertEqual(legend["dead_end"]["glyph"], "■",
                         "死路 legend 字形统一为 ■")
        self.assertEqual(legend["dead_end"]["pattern"], "crosshatch")
        tg = view["data"]["task_graph"]
        dead_ids = {d["id"] for d in tg["dead_ends"]}
        self.assertEqual(dead_ids, {"rejected", "thanked"})
        self.assertTrue(dead_ids <= set(tg["goals"]),
                        "任务终态 dead_end 可同时是 goals")
        nodes = {n["id"]: n for n in tg["states"]}
        self.assertTrue(nodes["rejected"]["dead_end"])
        self.assertTrue(nodes["thanked"]["dead_end"])
        self.assertFalse(nodes["not_started"]["dead_end"])


class TestRoom(unittest.TestCase):
    def _room_def(self, npcs=None, doors=None, rooms=None, cjk=True):
        if npcs is None:
            npcs = {
                "n1": {"room": "a", "object": "obj_npc_marker",
                       "x": 100, "y": 100, "range": 60,
                       "prompt": "* Hello./%%"},
            }
        return _v2_def(cjk=cjk, rooms=rooms, npcs=npcs, doors=doors)

    def test_size_sources(self):
        text = self._room_def()
        default = visual.build_view(_req("room", defn_text=text))
        room = default["data"]["rooms"]["a"]
        self.assertEqual(room["size"], [320, 240])
        self.assertEqual(room["size_source"], "synthetic_default")
        self.assertEqual(room["origin"], [0, 0])
        self.assertEqual(room["bounds"], [0, 0, 320, 240])
        self.assertTrue(any("synthetic_default" in w and "plan" in w
                            for w in default["warnings"]))
        opt = visual.build_view(_req(
            "room", defn_text=text,
            options={"room_sizes": {"a": [640, 480]}}))
        self.assertEqual(opt["data"]["rooms"]["a"]["size"], [640, 480])
        self.assertEqual(opt["data"]["rooms"]["a"]["size_source"], "options")
        plan = {"rooms": {"a": {"size_w": 480, "size_h": 240}}}
        planned = visual.build_view(_req("room", defn_text=text, plan=plan))
        r = planned["data"]["rooms"]["a"]
        self.assertEqual(r["size"], [480, 240])
        self.assertEqual(r["size_source"], "plan")
        self.assertEqual(r["scroll_mode"], "static")
        # options 优先于 plan
        both = visual.build_view(_req(
            "room", defn_text=text, plan=plan,
            options={"room_sizes": {"a": [320, 480]}}))
        self.assertEqual(both["data"]["rooms"]["a"]["size_source"], "options")
        self.assertEqual(both["data"]["rooms"]["a"]["size"], [320, 480])

    def test_scroll_modes_and_viewport(self):
        text = self._room_def()
        tall = visual.build_view(_req(
            "room", defn_text=text,
            options={"room_sizes": {"a": [320, 480]}}))
        r = tall["data"]["rooms"]["a"]
        self.assertEqual(r["viewport"], [0, 0, 320, 240])
        self.assertEqual(r["scroll_mode"], "vertical-scroll")
        self.assertEqual(r["scroll_bounds"]["min_y"], 0)
        self.assertEqual(r["scroll_bounds"]["max_y"], 240)
        self.assertIn("world", r["world_view"])
        self.assertIn("view", r["world_view"])
        vp = visual.build_view(_req(
            "room", defn_text=text,
            options={"room_sizes": {"a": [320, 480]},
                     "viewport": [0, 0, 320, 200]}))
        r2 = vp["data"]["rooms"]["a"]
        self.assertEqual(r2["viewport"], [0, 0, 320, 200])
        self.assertEqual(r2["scroll_bounds"]["max_y"], 280)

    def test_entities_trigger_boxes_and_order(self):
        text = _v2_def(
            rooms={"a": "room_a"},
            npcs={"n1": {"room": "a", "object": "obj_npc_marker",
                         "x": 100, "y": 80, "range": 40,
                         "prompt": "* Hi& & Yes No \\C ",
                         "yes_text": "* Y./%%", "no_text": "* N./%%",
                         "once": False}},
            doors={"d1": {"from": "a", "to": "a", "x": 200, "y": 100,
                          "spawn_x": 50, "spawn_y": 60}},
        )
        view = visual.build_view(_req("room", defn_text=text))
        room = view["data"]["rooms"]["a"]
        n = room["entities"]["npcs"][0]
        self.assertEqual(n["ref"], "npcs.n1")
        self.assertEqual(n["trigger_box"], [60, 40, 140, 120])
        self.assertEqual(n["range"], 40)
        self.assertFalse(n["once"])
        d = room["entities"]["doors"][0]
        self.assertEqual(d["ref"], "doors.d1")
        self.assertEqual(d["door_radius"], 80)
        self.assertEqual(d["trigger_box"], [120, 20, 280, 180])
        self.assertEqual(d["spawn"], [50, 60])
        self.assertEqual(d["to"], "a")
        self.assertEqual(room["order"][0]["ref"], "order[0]")
        self.assertEqual(room["order"][0]["item_ref"], "npcs.n1")
        self.assertEqual(room["order"][1]["item_ref"], "doors.d1")
        self.assertEqual(room["base_map"]["kind"], "schematic")
        self.assertIn("label", room["base_map"])

    def test_overlap_offscreen_out_of_bounds_and_geometry(self):
        npcs = {
            "n1": {"room": "a", "object": "obj_npc_marker",
                   "x": 100, "y": 100, "range": 60,
                   "prompt": "* A./%%"},
            "n2": {"room": "a", "object": "obj_npc_marker",
                   "x": 150, "y": 100, "range": 60,
                   "prompt": "* B./%%"},
            "n3": {"room": "a", "object": "obj_npc_marker",
                   "x": 330, "y": 100, "range": 40,
                   "prompt": "* C./%%"},
        }
        doors = {
            "d1": {"from": "a", "to": "a", "x": 120, "y": 120,
                   "spawn_x": 400, "spawn_y": 100},
        }
        text = _v2_def(npcs=npcs, doors=doors)
        geom = {"a": [
            {"kind": "npc", "ref": "n2", "status": "unreachable",
             "detail": "被墙挡"},
            {"kind": "door", "ref": "d1", "status": "on_solid"},
        ]}
        view = visual.build_view(_req(
            "room", defn_text=text,
            options={"geometry": geom}))
        room = view["data"]["rooms"]["a"]
        kinds = {r["kind"] for r in room["risks"]}
        for expected in ("overlap", "offscreen", "out_of_bounds",
                         "unreachable", "on_solid"):
            self.assertIn(expected, kinds)
        overlap_refs = [r["refs"] for r in room["risks"]
                        if r["kind"] == "overlap"]
        self.assertTrue(any("npcs.n1" in refs and "npcs.n2" in refs
                            for refs in overlap_refs))
        self.assertTrue(any("doors.d1" in refs and "npcs.n1" in refs
                            for refs in overlap_refs))
        ob = [r for r in room["risks"] if r["kind"] == "out_of_bounds"]
        self.assertTrue(any("npcs.n3" in r["refs"] for r in ob))
        self.assertTrue(any("doors.d1" in r["refs"] and "spawn" in r["detail"]
                            for r in ob), ob)
        self.assertTrue(all(r["severity"] for r in room["risks"]))
        self.assertEqual(len(room["geometry"]), 2)

    def test_static_viewport_offscreen_vs_vertical_scroll(self):
        npcs = {
            "n1": {"room": "a", "object": "obj_npc_marker",
                   "x": 250, "y": 100, "range": 30,
                   "prompt": "* Hi./%%"},
            "n2": {"room": "a", "object": "obj_npc_marker",
                   "x": 100, "y": 300, "range": 30,
                   "prompt": "* Yo./%%"},
            "n3": {"room": "a", "object": "obj_npc_marker",
                   "x": 330, "y": 500, "range": 30,
                   "prompt": "* Far./%%"},
        }
        text = _v2_def(npcs=npcs)
        static = visual.build_view(_req(
            "room", defn_text=text,
            options={"viewport": [0, 0, 200, 240]}))
        r = static["data"]["rooms"]["a"]
        self.assertEqual(r["scroll_mode"], "static")
        self.assertEqual(r["viewport"], [0, 0, 200, 240])
        off = [x for x in r["risks"] if x["kind"] == "offscreen"]
        self.assertTrue(any("npcs.n1" in x["refs"] and "视口" in x["detail"]
                            for x in off))
        self.assertTrue(any("npcs.n2" in x["refs"] and "界外" in x["detail"]
                            for x in off))
        self.assertTrue(any(x["kind"] == "out_of_bounds"
                            and "npcs.n2" in x["refs"] for x in r["risks"]))
        self.assertFalse(any(x["kind"] == "out_of_bounds"
                             and "npcs.n1" in x["refs"] for x in r["risks"]))
        scroll = visual.build_view(_req(
            "room", defn_text=text,
            options={"room_sizes": {"a": [320, 480]}}))
        rs = scroll["data"]["rooms"]["a"]
        self.assertEqual(rs["scroll_mode"], "vertical-scroll")
        off2 = [x for x in rs["risks"] if x["kind"] == "offscreen"]
        self.assertFalse(any("npcs.n1" in x["refs"] for x in off2))
        self.assertFalse(any("npcs.n2" in x["refs"] for x in off2))
        self.assertFalse(any(x["kind"] == "out_of_bounds"
                             and "npcs.n2" in x["refs"] for x in rs["risks"]))
        # vertical-scroll 只报房界外（n3 在 320x480 界外 → 两类都报）
        self.assertTrue(any(x["kind"] == "offscreen"
                            and "npcs.n3" in x["refs"] for x in off2))
        self.assertTrue(any(x["kind"] == "out_of_bounds"
                            and "npcs.n3" in x["refs"] for x in rs["risks"]))

    def test_vertical_scroll_horizontal_viewport_paper_star(self):
        view = visual.build_view(_req(
            "room", defn_text=PAPER_TEXT,
            options={
                "room_sizes": {"start": [320, 480], "pickup": [320, 480],
                               "turn_in": [320, 240]},
                "viewport": [0, 0, 200, 240],
            }))
        start = view["data"]["rooms"]["start"]
        self.assertEqual(start["scroll_mode"], "vertical-scroll")
        off = [r for r in start["risks"]
               if r["kind"] == "offscreen"
               and "npcs.requester" in r["refs"]]
        self.assertTrue(off, start["risks"])
        self.assertTrue(any("横向" in r["detail"] and "视口" in r["detail"]
                            for r in off), off)
        # y 轴仍在可滚动范围 [0, max_y+vh) 内：requester y=280 不应报纵向越界
        self.assertFalse(any("npcs.requester" in r["refs"]
                             and "纵向" in r["detail"] for r in off))

    def test_room_risks_cap_fast_and_truncated_and_normal_flag(self):
        npcs = {
            f"n{i:04d}": {
                "room": "a", "object": "obj_npc_marker",
                "x": 100 + (i % 10) * 4, "y": 100 + (i // 10 % 10) * 4,
                "range": 60, "prompt": "* Hi./%%",
            } for i in range(1000)
        }
        text = _v2_def(npcs=npcs)
        started = time.perf_counter()
        view = visual.build_view(_req("room", defn_text=text))
        elapsed = time.perf_counter() - started
        room = view["data"]["rooms"]["a"]
        self.assertLess(elapsed, 3.0,
                        f"1000 NPC 同房风险枚举耗时过长: {elapsed:.3f}s")
        self.assertEqual(len(room["risks"]), visual.MAX_ROOM_RISKS)
        self.assertTrue(room["risks_truncated"])
        self.assertEqual(room["risks_total"], len(room["risks"]))
        joined = " ".join(view["warnings"])
        self.assertIn("截断", joined)
        self.assertIn(str(visual.MAX_ROOM_RISKS), joined)
        self.assertIn("risks_truncated", joined)
        normal = visual.build_view(_req("room", defn_text=_v2_def()))
        nroom = normal["data"]["rooms"]["a"]
        self.assertFalse(nroom["risks_truncated"])
        self.assertEqual(nroom["risks_total"], len(nroom["risks"]))
        self.assertLessEqual(len(nroom["risks"]), visual.MAX_ROOM_RISKS)

    def test_room_risks_door_npc_cap_truncated(self):
        npcs = {
            f"n{i:04d}": {
                "room": "a", "object": "obj_npc_marker",
                "x": 130 + (i % 25) * 4, "y": 130 + (i // 25) * 4,
                "range": 1, "prompt": "* Hi./%%",
            } for i in range(550)
        }
        doors = {
            "d1": {"from": "a", "to": "a", "x": 180, "y": 180,
                   "spawn_x": 50, "spawn_y": 50},
        }
        text = _v2_def(npcs=npcs, doors=doors)
        view = visual.build_view(_req("room", defn_text=text))
        room = view["data"]["rooms"]["a"]
        self.assertEqual(len(room["risks"]), visual.MAX_ROOM_RISKS)
        self.assertTrue(room["risks_truncated"])
        self.assertTrue(all(r["kind"] == "overlap" for r in room["risks"]))
        self.assertTrue(any("doors.d1" in r["refs"]
                            for r in room["risks"]))
        self.assertTrue(any("截断" in w for w in view["warnings"]))

    def test_base_map_name_length_shared_ref_and_amplification(self):
        png = b"\x89PNG\r\n\x1a\n" + b"same-bytes"
        b64 = base64.b64encode(png).decode("ascii")
        spec1 = {"kind": "inline", "mime": "image/png",
                 "name": "one.png", "data_base64": b64}
        spec2 = dict(spec1, name="renamed.png")
        text = _v2_def(rooms={"a": "room_a", "b": "room_b",
                              "c": "room_c"})
        shared = visual.build_view(_req(
            "room", defn_text=text,
            options={"base_map": {"a": spec1, "b": spec2}}))
        data = shared["data"]
        self.assertEqual(set(data["base_maps"]), {"base_map_0"})
        self.assertEqual(data["base_maps"]["base_map_0"]["name"], "one.png")
        self.assertNotIn("name", data["rooms"]["a"]["base_map"])
        self.assertNotIn("name", data["rooms"]["b"]["base_map"])
        joined = " ".join(shared["warnings"])
        self.assertIn("声明名不同", joined)
        self.assertIn("one.png", joined)
        self.assertIn("renamed.png", joined)
        self.assertIn("base_map_0", joined)
        # 名称长度上限：200 字符 / UTF-8 600 字节
        cjk200 = "图" * 200
        self.assertEqual(len(cjk200.encode("utf-8")), 600)
        ok_name = dict(spec1, name=cjk200)
        ok = visual.build_view(_req(
            "room", defn_text=text, options={"base_map": ok_name}))
        self.assertEqual(ok["data"]["base_maps"]["base_map_0"]["name"],
                         cjk200)
        self.assertNotIn("name", ok["data"]["rooms"]["a"]["base_map"])
        for bad_name in ("图" * 200 + "a", "a" * 20000):
            with self.subTest(name_len=len(bad_name)):
                with self.assertRaises(errors.ValidationError) as cm:
                    visual.build_view(_req(
                        "room", defn_text=text,
                        options={"base_map": dict(spec1, name=bad_name)}))
                msg = str(cm.exception)
                self.assertIn("name", msg)
                self.assertIn("200", msg)
                self.assertIn("过长", msg)
        # 500 房 + 20KB name 放大场景：在 name 校验即拒绝
        rooms = {f"r{i}": f"room_{i}" for i in range(500)}
        big_text = _v2_def(
            rooms=rooms,
            npcs={"n1": {"room": "r0", "object": "obj_npc_marker",
                         "x": 100, "y": 100, "range": 60,
                         "prompt": "* Hi./%%"}})
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "room", defn_text=big_text,
                options={"base_map": dict(spec1, name="a" * 20000)}))
        self.assertIn("过长", str(cm.exception))
        self.assertIn("200", str(cm.exception))
        # 房间级 camera_reference（含 viewport/scroll_bounds）
        room_view = visual.build_view(_req(
            "room", defn_text=text,
            options={"room_sizes": {"a": [320, 480]},
                     "viewport": [0, 0, 320, 240]}))
        start_room = room_view["data"]["rooms"]["a"]
        cam = start_room["camera_reference"]
        self.assertEqual(cam["viewport"], [0, 0, 320, 240])
        self.assertEqual(cam["scroll_bounds"], start_room["scroll_bounds"])
        self.assertEqual(cam["coordinate_space"], "view")
        self.assertEqual(cam["top_box_offset_y"], 55)
        self.assertEqual(cam["bottom_box_offset_y"], 210)
        sig = cam["empty_box_signature"]
        self.assertEqual(sig["name"], "rolling-view writer freeze")
        self.assertEqual(sig["relative_offset_formula"], "创建时 view - 当前 view")
        self.assertEqual(sig["relative_offset_px"], [0, -240])
        self.assertIn("R-41/16", sig["historical_reference"])
        self.assertTrue(sig["detectable_in_pure_model"])
        self.assertIn("待验", sig["note"])
        static_room = room_view["data"]["rooms"]["b"]
        self.assertEqual(
            static_room["camera_reference"]["empty_box_signature"][
                "relative_offset_px"], [0, 0])

    def test_base_map_inline_png_accept_and_reject(self):
        png = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"
        spec = {
            "kind": "inline", "mime": "image/png", "name": "bg.png",
            "data_base64": base64.b64encode(png).decode("ascii"),
        }
        text = self._room_def()
        view = visual.build_view(_req(
            "room", defn_text=text, options={"base_map": spec}))
        bm = view["data"]["rooms"]["a"]["base_map"]
        self.assertEqual(bm["kind"], "inline")
        self.assertEqual(bm["ref"], "base_map_0")
        self.assertEqual(bm["mime"], "image/png")
        self.assertNotIn("name", bm, "房间级 base_map 引用体不重复携带 name")
        self.assertEqual(
            set(bm), {"kind", "ref", "mime", "sha256", "size_bytes"})
        self.assertEqual(bm["size_bytes"], len(png))
        self.assertEqual(bm["sha256"], hashlib.sha256(png).hexdigest())
        self.assertNotIn("data_base64", bm)
        maps = view["data"]["base_maps"]
        self.assertEqual(set(maps), {"base_map_0"})
        full = maps["base_map_0"]
        self.assertEqual(full["kind"], "inline")
        self.assertEqual(full["mime"], "image/png")
        self.assertEqual(full["name"], "bg.png")
        self.assertEqual(full["size_bytes"], len(png))
        self.assertEqual(full["sha256"], hashlib.sha256(png).hexdigest())
        self.assertEqual(base64.b64decode(full["data_base64"]), png)
        # 非 PNG 内容拒绝
        bad = dict(spec, data_base64=base64.b64encode(b"GIF89a....").decode())
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("room", defn_text=text,
                                   options={"base_map": bad}))
        self.assertIn("PNG", str(cm.exception))
        # 超 1MB 拒绝
        big = dict(spec, data_base64=base64.b64encode(
            png + b"0" * (1024 * 1024)).decode())
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("room", defn_text=text,
                                   options={"base_map": big}))
        self.assertIn("1MB", str(cm.exception))
        # 非法 base64 / SVG MIME / URL / 本地路径 拒绝
        for bad_spec in (
            dict(spec, data_base64="!!!notbase64!!!"),
            dict(spec, mime="image/svg+xml"),
            {"kind": "url", "url": "http://example.com/a.png"},
            {"kind": "path", "path": "/Users/fake/a.png"},
            {"kind": "inline", "mime": "image/png",
             "name": "/Users/fake/bg.png",
             "data_base64": base64.b64encode(png).decode()},
        ):
            with self.subTest(bad_spec=bad_spec.get("kind")):
                with self.assertRaises(errors.ValidationError):
                    visual.build_view(_req("room", defn_text=text,
                                           options={"base_map": bad_spec}))
        # schematic 显式
        sch = visual.build_view(_req(
            "room", defn_text=text,
            options={"base_map": {"kind": "schematic"}}))
        self.assertEqual(sch["data"]["rooms"]["a"]["base_map"]["kind"],
                         "schematic")
        self.assertEqual(sch["data"]["base_maps"], {})

    def test_room_options_and_plan_invalid(self):
        text = self._room_def()
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("room", defn_text=text,
                                   options={"room_sizes": {"ghost": [1, 1]}}))
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("room", defn_text=text,
                                   options={"viewport": [0, 0, 0, 10]}))
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("room", defn_text=text, plan="bad"))
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("room", defn_text=text,
                                   options={"geometry": {
                                       "a": [{"kind": "npc",
                                              "ref": "n1",
                                              "status": "bogus"}]}}))

    def test_base_map_inline_dedup_multi_room_and_output_size(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * (1024 * 1024 - 8)
        spec = {
            "kind": "inline", "mime": "image/png", "name": "bg.png",
            "data_base64": base64.b64encode(png).decode("ascii"),
        }
        text = _v2_def(rooms={"a": "room_a", "b": "room_b",
                              "c": "room_c"})
        view = visual.build_view(_req(
            "room", defn_text=text,
            options={"base_map": spec}))
        data = view["data"]
        self.assertEqual(set(data["base_maps"]), {"base_map_0"})
        full = data["base_maps"]["base_map_0"]
        self.assertEqual(full["sha256"], hashlib.sha256(png).hexdigest())
        self.assertEqual(full["size_bytes"], len(png))
        self.assertEqual(full["name"], "bg.png")
        self.assertEqual(base64.b64decode(full["data_base64"]), png)
        for alias in ("a", "b", "c"):
            bm = data["rooms"][alias]["base_map"]
            self.assertEqual(bm["kind"], "inline")
            self.assertEqual(bm["ref"], "base_map_0")
            self.assertNotIn("name", bm,
                             "名称只保留在 data.base_maps[ref].name")
            self.assertEqual(set(bm), {"kind", "ref", "mime", "sha256",
                                       "size_bytes"})
            self.assertEqual(bm["sha256"], full["sha256"])
            self.assertNotIn("data_base64", bm)
        dumped = json.dumps(view, ensure_ascii=False, allow_nan=False)
        self.assertEqual(dumped.count('"data_base64"'), 1,
                         "同一全局内联图只能在 data.base_maps 保留一份")
        self.assertLess(len(dumped.encode("utf-8")), 2 * 1024 * 1024,
                        "1MB 内联图多房视图应只含一份 base64（< ~2MB）")
        # 无 inline 时 data.base_maps 为空 dict
        plain = visual.build_view(_req("room", defn_text=text))
        self.assertEqual(plain["data"]["base_maps"], {})
        self.assertEqual(
            plain["data"]["rooms"]["a"]["base_map"]["kind"], "schematic")

    def test_base_map_inline_per_room_dedup_and_distinct(self):
        png1 = b"\x89PNG\r\n\x1a\n" + b"one"
        png2 = b"\x89PNG\r\n\x1a\n" + b"two"
        spec1 = {"kind": "inline", "mime": "image/png", "name": "one.png",
                 "data_base64": base64.b64encode(png1).decode("ascii")}
        spec2 = {"kind": "inline", "mime": "image/png", "name": "two.png",
                 "data_base64": base64.b64encode(png2).decode("ascii")}
        text = _v2_def(rooms={"a": "room_a", "b": "room_b",
                              "c": "room_c"})
        distinct = visual.build_view(_req(
            "room", defn_text=text,
            options={"base_map": {"a": spec1, "b": spec2}}))
        data = distinct["data"]
        self.assertEqual(set(data["base_maps"]),
                         {"base_map_0", "base_map_1"})
        bm_a = data["rooms"]["a"]["base_map"]
        bm_b = data["rooms"]["b"]["base_map"]
        bm_c = data["rooms"]["c"]["base_map"]
        self.assertEqual(bm_a["ref"], "base_map_0")
        self.assertEqual(bm_b["ref"], "base_map_1")
        self.assertNotEqual(bm_a["sha256"], bm_b["sha256"])
        self.assertEqual(bm_c["kind"], "schematic")
        self.assertNotIn("data_base64", bm_a)
        self.assertNotIn("data_base64", bm_b)
        # 两个房间共享同一内联图时按 sha256 去重为一份
        shared = visual.build_view(_req(
            "room", defn_text=text,
            options={"base_map": {"a": spec1, "b": spec1}}))
        sdata = shared["data"]
        self.assertEqual(set(sdata["base_maps"]), {"base_map_0"})
        self.assertEqual(sdata["rooms"]["a"]["base_map"]["ref"],
                         "base_map_0")
        self.assertEqual(sdata["rooms"]["b"]["base_map"]["ref"],
                         "base_map_0")
        dumped = json.dumps(shared, ensure_ascii=False)
        self.assertEqual(dumped.count('"data_base64"'), 1)

    def test_viewport_alias_x_w_and_ambiguous_rejected(self):
        text = _v2_def(
            rooms={"x": "room_x", "w": "room_w"},
            npcs={"n1": {"room": "x", "object": "obj_npc_marker",
                         "x": 100, "y": 100, "range": 60,
                         "prompt": "* Hi./%%"}})
        view = visual.build_view(_req(
            "room", defn_text=text,
            options={"viewport": {
                "x": [0, 0, 320, 240], "w": [0, 0, 100, 120]}}))
        self.assertEqual(view["data"]["rooms"]["x"]["viewport"],
                         [0, 0, 320, 240])
        self.assertEqual(view["data"]["rooms"]["w"]["viewport"],
                         [0, 0, 100, 120])
        # 房间别名恰为 x/y/w/h：标量映射按全局视口，列表映射按 per-alias
        text4 = _v2_def(
            rooms={"x": "rx", "y": "ry", "w": "rw", "h": "rh"},
            npcs={"n1": {"room": "x", "object": "obj_npc_marker",
                         "x": 100, "y": 100, "range": 60,
                         "prompt": "* Hi./%%"}})
        scalar = visual.build_view(_req(
            "room", defn_text=text4,
            options={"viewport": {"x": 0, "y": 0, "w": 320, "h": 200}}))
        self.assertEqual(scalar["data"]["rooms"]["x"]["viewport"],
                         [0, 0, 320, 200])
        lists = visual.build_view(_req(
            "room", defn_text=text4,
            options={"viewport": {
                "x": [1, 0, 320, 240], "y": [0, 0, 300, 240],
                "w": [0, 0, 320, 240], "h": [0, 0, 320, 200]}}))
        self.assertEqual(lists["data"]["rooms"]["x"]["viewport"],
                         [1, 0, 320, 240])
        self.assertEqual(lists["data"]["rooms"]["h"]["viewport"],
                         [0, 0, 320, 200])
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "room", defn_text=text4,
                options={"viewport": {"x": [0, 0, 320, 240],
                                      "y": 0, "w": 320, "h": 240}}))
        self.assertIn("歧义", str(cm.exception))
        self.assertIn("显式", str(cm.exception))

    def test_room_options_plan_rejected(self):
        text = self._room_def()
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "room", defn_text=text,
                options={"plan": {"rooms": {}}}))
        msg = str(cm.exception)
        self.assertIn("room.options", msg)
        self.assertIn("plan", msg)

    def test_room_nonfinite_geometry_rejected_and_finite_accepted(self):
        text = self._room_def()
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad=bad):
                req = _req(
                    "room", defn_text=text,
                    options={"geometry": {"a": [{
                        "kind": "npc", "ref": "n1",
                        "status": "unreachable",
                        "nearest_reachable_px": bad}]}})
                with self.assertRaises(errors.ValidationError) as ctx:
                    visual.build_view(req)
                self.assertIn("非有限", str(ctx.exception))
        ok = visual.build_view(_req(
            "room", defn_text=text,
            options={"geometry": {"a": [{
                "kind": "npc", "ref": "n1", "status": "unreachable",
                "nearest_reachable_px": 12.5}]}}))
        self.assertEqual(
            ok["data"]["rooms"]["a"]["geometry"][0]["nearest_reachable_px"],
            12.5)
        json.dumps(ok, ensure_ascii=False, allow_nan=False)
        # 递归到嵌套请求（diff structured/expected 中的 NaN 也拒绝）
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req(
                "diff", structured={"schema": "deterline.o7-diff/v1",
                                    "counts": {"x": float("nan")}}))

    def test_room_global_dict_viewport_for_normal_aliases(self):
        text = self._room_def()
        view = visual.build_view(_req(
            "room", defn_text=text,
            options={"viewport": {"x": 0, "y": 0, "w": 320, "h": 200}}))
        self.assertEqual(view["data"]["rooms"]["a"]["viewport"],
                         [0, 0, 320, 200])
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "room", defn_text=text,
                options={"viewport": {"x": 0, "y": 0, "w": 320,
                                      "bogus": 240}}))
        self.assertIn("未知", str(cm.exception))


class TestVisualLimits(unittest.TestCase):
    def test_scale_limit_constants(self):
        self.assertEqual(visual.MAX_VISUAL_ROOMS, 512)
        self.assertEqual(visual.MAX_VISUAL_NPCS, 2000)
        self.assertEqual(visual.MAX_VISUAL_DOORS, 2000)
        self.assertEqual(visual.MAX_VISUAL_STATES, 256)
        self.assertEqual(visual.MAX_VISUAL_TRACE_EVENTS, 1000)
        self.assertEqual(visual.MAX_VISUAL_DEFN_BYTES, 512 * 1024)
        self.assertEqual(visual.MAX_VISUAL_REQUEST_BYTES, 2 * 1024 * 1024)
        self.assertEqual(visual.MAX_VISUAL_FIELD_BYTES, 200 * 1024)
        self.assertEqual(visual.MAX_VISUAL_TEXT_TOTAL_BYTES, 200 * 1024)
        self.assertEqual(visual.MAX_ROOM_RISKS, 500)

    def test_rooms_npcs_doors_limit_rejected(self):
        rooms = {f"r{i}": f"room_{i}"
                 for i in range(visual.MAX_VISUAL_ROOMS + 1)}
        text = _v2_def(
            rooms=rooms,
            npcs={"n1": {"room": "r0", "object": "obj_npc_marker",
                         "x": 1, "y": 1, "range": 10,
                         "prompt": "* Hi./%%"}})
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("room", defn_text=text))
        msg = str(cm.exception)
        self.assertIn("rooms", msg)
        self.assertIn(str(visual.MAX_VISUAL_ROOMS + 1), msg)
        self.assertIn(str(visual.MAX_VISUAL_ROOMS), msg)
        self.assertIn("上限", msg)
        npcs = {
            f"n{i}": {"room": "a", "object": "obj_npc_marker",
                      "x": 10 + i % 100, "y": 10 + i // 100,
                      "range": 10, "prompt": "* Hi./%%"}
            for i in range(visual.MAX_VISUAL_NPCS + 1)
        }
        text_n = _v2_def(npcs=npcs)
        with self.assertRaises(errors.ValidationError) as cm2:
            visual.build_view(_req("room", defn_text=text_n))
        self.assertIn("npcs", str(cm2.exception))
        self.assertIn(str(visual.MAX_VISUAL_NPCS + 1), str(cm2.exception))
        self.assertIn("上限", str(cm2.exception))
        doors = {
            f"d{i}": {"from": "a", "to": "a",
                      "x": 10 + i % 100, "y": 10 + i // 100,
                      "spawn_x": 1, "spawn_y": 1}
            for i in range(visual.MAX_VISUAL_DOORS + 1)
        }
        text_d = _v2_def(doors=doors)
        with self.assertRaises(errors.ValidationError) as cm3:
            visual.build_view(_req("room", defn_text=text_d))
        self.assertIn("doors", str(cm3.exception))
        self.assertIn(str(visual.MAX_VISUAL_DOORS + 1), str(cm3.exception))
        self.assertIn("上限", str(cm3.exception))

    def test_states_limit_rejected_with_locatable_message(self):
        text = _v2_def(states={
            "persistence": "session", "initial": "idle",
            "map": {"idle": {}, "done": {"enter": {"npc": "n1"}}},
        })
        with mock.patch.object(visual, "MAX_VISUAL_STATES", 1):
            with self.assertRaises(errors.ValidationError) as cm:
                visual.build_view(_req("route", defn_text=text))
        msg = str(cm.exception)
        self.assertIn("states", msg)
        self.assertIn("2", msg)
        self.assertIn("1", msg)
        self.assertIn("上限", msg)

    def test_text_field_total_and_defn_bytes_limits(self):
        one = _v2_def(cjk=True, npcs={
            "n1": {"room": "a", "object": "obj_npc_marker",
                   "x": 1, "y": 1, "range": 10,
                   "prompt": "* " + "好" * 70000 + "/%%"},
        })
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("text", defn_text=one))
        msg = str(cm.exception)
        self.assertIn("npcs.n1.prompt", msg)
        self.assertIn("单字段上限", msg)
        self.assertIn(str(visual.MAX_VISUAL_FIELD_BYTES), msg)
        two = _v2_def(cjk=True, npcs={
            "n1": {"room": "a", "object": "obj_npc_marker",
                   "x": 1, "y": 1, "range": 10,
                   "prompt": "* " + "好" * 40000 + "/%%"},
            "n2": {"room": "a", "object": "obj_npc_marker",
                   "x": 80, "y": 80, "range": 10,
                   "prompt": "* " + "好" * 40000 + "/%%",
                   "once": True},
        })
        with self.assertRaises(errors.ValidationError) as cm2:
            visual.build_view(_req("text", defn_text=two))
        msg2 = str(cm2.exception)
        self.assertIn("文本字段总长", msg2)
        self.assertIn("上限", msg2)
        huge = "x" * (visual.MAX_VISUAL_DEFN_BYTES + 1)
        with self.assertRaises(errors.ValidationError) as cm3:
            visual.build_view(_req("text", defn_text=huge))
        msg3 = str(cm3.exception)
        self.assertIn("defn_text", msg3)
        self.assertIn("定义文本上限", msg3)
        self.assertIn(str(visual.MAX_VISUAL_DEFN_BYTES), msg3)

    def test_request_body_limit_rejected(self):
        with mock.patch.object(visual, "MAX_VISUAL_REQUEST_BYTES", 100):
            with self.assertRaises(errors.ValidationError) as cm:
                visual.build_view(_req("text", defn_text=PAPER_TEXT))
        msg = str(cm.exception)
        self.assertIn("请求 JSON", msg)
        self.assertIn("请求体上限", msg)
        self.assertIn("100", msg)

    def test_deep_nesting_recursion_wrapped_as_validation_error(self):
        deep = {}
        cur = deep
        for _ in range(1200):
            cur["x"] = {}
            cur = cur["x"]
        req = _req("diff", structured=deep)
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(req)
        self.assertIsInstance(cm.exception, errors.ValidationError)
        self.assertIn("递归", str(cm.exception))
        with self.assertRaises(errors.ValidationError) as cm2:
            visual.build_bundle([req])
        self.assertIsInstance(cm2.exception, errors.ValidationError)
        self.assertIn("递归", str(cm2.exception))


class TestSession(unittest.TestCase):
    def test_empty_trace_initial_snapshot(self):
        view = visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                      trace=[]))
        d = view["data"]
        self.assertEqual(d["steps"], [])
        self.assertEqual(d["final_state"], "not_started")
        self.assertEqual(d["final_values"]["state"], "not_started")
        self.assertEqual(d["final_values"]["persistence"], "session")
        self.assertTrue(all(d["final_values"]["alive"].values()))
        self.assertIsNone(d["first_blocked"])
        self.assertEqual(d["state_domains"]["states"],
                         ["accepted", "carrying", "delivered", "not_started",
                          "rejected", "thanked"])
        self.assertEqual(d["state_domains"]["persistence"], "session")
        self.assertEqual(d["state_domains"]["codes"], {"delivered": 4})
        self.assertIn("state", d["value_domains"])
        self.assertIsNone(d["first_blocked"])

    def test_trigger_yes_no_and_links(self):
        trace = [
            {"event": "trigger", "npc": "requester", "answer": "yes"},
            {"event": "trigger", "npc": "star", "answer": "yes"},
        ]
        view = visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                      trace=trace))
        steps = view["data"]["steps"]
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["step"], 1)
        self.assertEqual(steps[0]["from"], "not_started")
        self.assertEqual(steps[0]["to"], "accepted")
        self.assertEqual(steps[0]["matched_transition"], "accepted")
        self.assertEqual(steps[0]["condition"], "not_started")
        self.assertEqual(steps[0]["status"], "ok")
        self.assertEqual(steps[0]["values"]["state"], "accepted")
        self.assertIn("npcs.requester", steps[0]["links"])
        self.assertIn("states.accepted", steps[0]["links"])
        self.assertIn("order[0]", steps[0]["links"])
        self.assertEqual(steps[1]["to"], "carrying")
        self.assertEqual(steps[1]["condition"], "accepted")
        self.assertIn("order[2]", steps[1]["links"])
        self.assertIsNone(view["data"]["first_blocked"])
        # no 分支
        view_no = visual.build_view(_req(
            "session", defn_text=PAPER_TEXT,
            trace=[{"event": "trigger", "npc": "requester",
                    "answer": "no"}]))
        self.assertEqual(view_no["data"]["final_state"], "rejected")

    def test_unmet_guard_first_blocked(self):
        trace = [
            {"event": "trigger", "npc": "requester", "answer": "yes"},
            {"event": "trigger", "npc": "star", "answer": "yes"},
            {"event": "trigger", "npc": "receiver"},
            {"event": "trigger", "npc": "star", "answer": "yes"},
        ]
        view = visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                      trace=trace))
        steps = view["data"]["steps"]
        # 第 3 步 receiver 要求 carrying → 当前 carrying 满足？不，第2步已 carrying
        # 构造守卫不满足：直接从 initial 触发 receiver
        view2 = visual.build_view(_req(
            "session", defn_text=PAPER_TEXT,
            trace=[{"event": "trigger", "npc": "receiver"}]))
        s = view2["data"]["steps"][0]
        self.assertEqual(s["status"], "blocked")
        self.assertIsNone(s["matched_transition"])
        self.assertIsNone(s["condition"])
        self.assertIn("不满足守卫", s["diagnostic"])
        fb = view2["data"]["first_blocked"]
        self.assertEqual(fb["step"], 1)
        self.assertEqual(fb["index"], 0)
        self.assertIn("不满足守卫", fb["reason"])
        self.assertIn(fb["link"], s["links"])
        self.assertEqual(s["to"], "not_started")
        self.assertIn("states.not_started", s["links"])
        self.assertIn("npcs.receiver", s["links"])
        # 无任何状态声明：额外 npc
        text = PAPER_TEXT.replace(
            "  courier:\n    room: turn_in\n",
            "  extra:\n    room: start\n    object: obj_npc_marker\n"
            "    x: 30\n    y: 30\n    range: 40\n"
            "    prompt: '* Idle./%%'\n    once: true\n"
            "  courier:\n    room: turn_in\n")
        text = text.replace("  - door:back_to_start\n",
                            "  - door:back_to_start\n  - npc:extra\n")
        view3 = visual.build_view(_req(
            "session", defn_text=text,
            trace=[{"event": "trigger", "npc": "extra"}]))
        s3 = view3["data"]["steps"][0]
        self.assertEqual(s3["status"], "blocked")
        self.assertIn("无任何状态声明", s3["diagnostic"])
        self.assertEqual(s3["links"],
                         ["npcs.extra", "order[8]", "states.not_started"])

    def test_once_self_destroy_and_reenter_rearm(self):
        text = _v2_def(states={
            "persistence": "session", "initial": "idle",
            "map": {
                "idle": {},
                "done": {"enter": {"npc": "n1"}},
            },
        })
        # n1 once 默认 true
        trace = [
            {"event": "trigger", "npc": "n1"},
            {"event": "trigger", "npc": "n1"},
            {"event": "reenter", "room": "a"},
            {"event": "trigger", "npc": "n1"},
        ]
        view = visual.build_view(_req("session", defn_text=text,
                                      trace=trace))
        steps = view["data"]["steps"]
        self.assertEqual(steps[0]["status"], "ok")
        self.assertEqual(steps[0]["to"], "done")
        self.assertEqual(steps[0]["condition"], "*")
        self.assertIn("实例自毁", steps[0]["note"])
        self.assertEqual(steps[0]["values"]["alive"], {"n1": False})
        self.assertEqual(steps[1]["status"], "blocked")
        self.assertIn("实例已自毁", steps[1]["diagnostic"])
        self.assertIsNone(steps[1]["matched_transition"])
        self.assertEqual(steps[2]["event_type"], "reenter")
        self.assertEqual(steps[2]["status"], "ok")
        self.assertEqual(steps[2]["values"]["alive"], {"n1": True})
        self.assertEqual(steps[3]["status"], "ok")
        self.assertEqual(steps[3]["to"], "done")
        self.assertIn("reenter", steps[2]["event"])
        self.assertEqual(view["data"]["first_blocked"]["step"], 2)

    def test_save_load_session_loss(self):
        trace = [
            {"event": "trigger", "npc": "requester", "answer": "yes"},
            {"event": "save"},
            {"event": "load"},
        ]
        view = visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                      trace=trace))
        steps = view["data"]["steps"]
        save = steps[1]
        self.assertEqual(save["event_type"], "save")
        self.assertEqual(save["status"], "info")
        self.assertIsNone(save["projected_code"])
        self.assertIn("persistence=session", save["diagnostic"])
        load = steps[2]
        self.assertEqual(load["status"], "info")
        self.assertEqual(load["to"], "not_started")
        self.assertIn("会话态随读档丢失", load["diagnostic"])
        self.assertIsNone(view["data"]["first_blocked"])

    def test_save_load_flag_projection_and_drift_fail_safe(self):
        text = _v2_def(
            flag_id=511,
            npcs={
                "requester": {
                    "room": "a", "object": "obj_npc_marker",
                    "x": 100, "y": 100, "range": 60,
                    "prompt": "* Hi& & Yes No \\C ",
                    "yes_text": "* Y./%%", "no_text": "* N./%%",
                    "once": False,
                },
            },
            states={
                "persistence": "flag", "initial": "idle",
                "map": {
                    "idle": {"code": 0},
                    "accepted": {
                        "enter": {"npc": "requester", "answer": "yes"},
                        "require": "idle", "code": 1,
                    },
                },
            },
        )
        trace = [
            {"event": "trigger", "npc": "requester", "answer": "yes"},
            {"event": "save"},
            {"event": "load"},
            {"event": "load", "code": 77},
        ]
        view = visual.build_view(_req("session", defn_text=text,
                                      trace=trace))
        steps = view["data"]["steps"]
        self.assertEqual(steps[1]["status"], "ok")
        self.assertEqual(steps[1]["projected_code"], 1)
        self.assertEqual(steps[1]["values"]["flag_code"], 1)
        self.assertEqual(steps[2]["to"], "accepted")
        self.assertEqual(steps[2]["projected_code"], 1)
        self.assertEqual(steps[3]["to"], "idle")
        self.assertEqual(steps[3]["projected_code"], 0)
        self.assertIn("无对应状态", steps[3]["diagnostic"])
        self.assertIn("fail-safe", steps[3]["diagnostic"])
        self.assertIsNone(view["data"]["first_blocked"])

    def test_trace_b_first_divergence(self):
        a = [{"event": "trigger", "npc": "requester", "answer": "yes"},
             {"event": "trigger", "npc": "star", "answer": "yes"}]
        b = [{"event": "trigger", "npc": "requester", "answer": "no"},
             {"event": "trigger", "npc": "star", "answer": "yes"}]
        view = visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                      trace=a, trace_b=b))
        comp = view["data"]["compare"]
        div = comp["first_divergence"]
        self.assertIsNotNone(div)
        self.assertEqual(div["step"], 1)
        self.assertEqual(div["index"], 0)
        self.assertEqual(div["field"], "state")
        self.assertEqual(div["a"], "accepted")
        self.assertEqual(div["b"], "rejected")
        self.assertIn("requester", div["event_a"])
        self.assertIn("requester", div["event_b"])
        self.assertIn("npcs.requester", div["links"])
        self.assertIn("states.accepted", div["links"])
        self.assertEqual(len(comp["steps_a"]), 2)
        self.assertEqual(len(comp["steps_b"]), 2)
        self.assertIn("steps", view["data"]["trace_b"])
        # 相同轨迹无分叉
        same = visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                      trace=a, trace_b=a))
        self.assertIsNone(same["data"]["compare"]["first_divergence"])
        self.assertTrue(any("完全一致" in w for w in same["warnings"]))

    def test_trace_b_event_diagnostic_divergence_field(self):
        text = _v2_def(states={
            "persistence": "session", "initial": "idle",
            "map": {"idle": {}, "done": {"enter": {"npc": "n1"}}},
        })
        # A 两次 trigger：第二次因 once 自毁；B 先 reenter 再 trigger 正常
        a = [{"event": "trigger", "npc": "n1"},
             {"event": "trigger", "npc": "n1"}]
        b = [{"event": "trigger", "npc": "n1"},
             {"event": "reenter"}, {"event": "trigger", "npc": "n1"}]
        view = visual.build_view(_req("session", defn_text=text,
                                      trace=a, trace_b=b))
        div = view["data"]["compare"]["first_divergence"]
        self.assertEqual(div["index"], 1)
        self.assertEqual(div["field"], "alive")
        self.assertEqual(div["a"], {"n1": False})
        self.assertEqual(div["b"], {"n1": True})

    def test_trace_b_compare_reenter_room_and_load_code_events(self):
        defn = _v2_def(
            rooms={"a": "room_a", "b": "room_b"},
            npcs={"n1": {"room": "a", "object": "obj_npc_marker",
                         "x": 100, "y": 100, "range": 60,
                         "prompt": "* Hi./%%"}},
            states={"persistence": "session", "initial": "idle",
                    "map": {"idle": {}}})
        a = [{"event": "reenter", "room": "a"}]
        b = [{"event": "reenter", "room": "b"}]
        view = visual.build_view(_req("session", defn_text=defn,
                                      trace=a, trace_b=b))
        div = view["data"]["compare"]["first_divergence"]
        self.assertIsNotNone(div)
        self.assertEqual(div["field"], "event")
        self.assertEqual(div["a"], "reenter room=a")
        self.assertEqual(div["b"], "reenter room=b")
        self.assertEqual(div["event"], {"a": "reenter room=a",
                                        "b": "reenter room=b"})
        self.assertIn("rooms.a", div["links"])
        self.assertIn("rooms.b", div["links"])
        # load code 10 vs 20：state/diagnostic/projected 相同但 restored/event 不同
        la = [{"event": "load", "code": 10}]
        lb = [{"event": "load", "code": 20}]
        lv = visual.build_view(_req("session", defn_text=defn,
                                    trace=la, trace_b=lb))
        self.assertEqual(lv["data"]["steps"][0]["restored_code"], 10)
        self.assertEqual(lv["data"]["trace_b"]["steps"][0]["restored_code"], 20)
        ldiv = lv["data"]["compare"]["first_divergence"]
        self.assertIsNotNone(ldiv)
        self.assertEqual(ldiv["field"], "event")
        self.assertEqual(ldiv["a"], "load code=10")
        self.assertEqual(ldiv["b"], "load code=20")
        self.assertEqual(ldiv["event"], {"a": "load code=10",
                                         "b": "load code=20"})
        same = visual.build_view(_req("session", defn_text=defn,
                                      trace=la, trace_b=la))
        self.assertIsNone(same["data"]["compare"]["first_divergence"])

    def test_session_compare_event_metadata_fields(self):
        def _step(**overrides):
            item = {
                "step": 1, "index": 0, "event": "trigger",
                "event_type": "trigger", "from": "idle", "to": "idle",
                "status": "ok", "matched_transition": None,
                "condition": None, "diagnostic": None, "note": None,
                "restored_code": None, "projected_code": None,
                "values": {"state": "idle", "alive": {"n1": True}},
                "links": ["npcs.n1", "states.idle"],
            }
            item.update(overrides)
            return item
        cases = [
            ("event_type", {"event_type": "reenter"}),
            ("restored_code", {"restored_code": 7}),
            ("note", {"note": "实例层重建"}),
            ("matched_transition", {"matched_transition": "done"}),
            ("status", {"status": "blocked"}),
            ("links", {"links": ["npcs.other"]}),
            ("event", {"event": "trigger npc=n1 answer=yes"}),
        ]
        for field, override in cases:
            with self.subTest(field=field):
                a = _step()
                b = _step(**override)
                div = visual._session_compare([a], [b])["first_divergence"]
                self.assertIsNotNone(div, f"字段 {field} 差异应被捕获")
                self.assertEqual(div["field"], field)

    def test_session_trace_b_error_message_distinguishes_trace_b(self):
        flag_def = _v2_def(flag_id=511, states={
            "persistence": "flag", "initial": "idle",
            "map": {"idle": {"code": 0}},
        })
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "session", defn_text=flag_def,
                trace=[], trace_b=[{"event": "load"}]))
        msg = str(cm.exception)
        self.assertIn("trace_b[0]", msg)
        self.assertIn("执行失败", msg)
        with self.assertRaises(errors.ValidationError) as cm2:
            visual.build_view(_req(
                "session", defn_text=flag_def,
                trace=[{"event": "load"}], trace_b=[]))
        self.assertIn("trace[0]", str(cm2.exception))

    def test_session_trace_event_limit_rejected(self):
        trace = [{"event": "reenter"}
                 for _ in range(visual.MAX_VISUAL_TRACE_EVENTS + 1)]
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                   trace=trace))
        msg = str(cm.exception)
        self.assertIn("trace", msg)
        self.assertIn(str(visual.MAX_VISUAL_TRACE_EVENTS + 1), msg)
        self.assertIn(str(visual.MAX_VISUAL_TRACE_EVENTS), msg)
        self.assertIn("上限", msg)

    def test_invalid_trace_and_missing_states(self):
        cases = [
            [{"event": "boom"}],
            [{"event": "trigger", "npc": "ghost"}],
            [{"event": "trigger", "npc": "requester"}],
            [{"event": "trigger", "npc": "receiver", "answer": "yes"}],
            [{"event": "trigger", "npc": "requester", "answer": "maybe"}],
            [{"event": "trigger", "npc": "requester", "answer": "yes",
              "extra": 1}],
            [{"event": "save", "extra": 1}],
            [{"event": "load", "code": "x"}],
            [{"event": "reenter", "room": 3}],
            "not-a-list",
        ]
        for trace in cases:
            with self.subTest(trace=trace):
                with self.assertRaises(errors.ValidationError):
                    visual.build_view(_req("session", defn_text=PAPER_TEXT,
                                           trace=trace))
        text_no_states = PAPER_TEXT.rsplit("states:", 1)[0]
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req("session", defn_text=text_no_states,
                                   trace=[]))
        self.assertIn("states", str(cm.exception))
        # load 缺投影码（flag 持久化无 save）拒绝
        flag_def = _v2_def(flag_id=511, states={
            "persistence": "flag", "initial": "idle",
            "map": {"idle": {"code": 0}},
        })
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("session", defn_text=flag_def,
                                   trace=[{"event": "load"}]))

    def test_session_options_empty_allowed_unknown_rejected(self):
        text = _v2_def(states={
            "persistence": "session", "initial": "idle",
            "map": {"idle": {}, "done": {"enter": {"npc": "n1"}}},
        })
        view = visual.build_view(_req(
            "session", defn_text=text, trace=None, options={}))
        self.assertEqual(view["data"]["steps"], [])
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "session", defn_text=text, trace=[], options={"bogus": 1}))
        msg = str(cm.exception)
        self.assertIn("session.options", msg)
        self.assertIn("bogus", msg)


class TestText(unittest.TestCase):
    def _text_def(self, prompt="* 你好世界。/%%", *, cjk=True, npc_id="n1",
                  extra_npcs=None, yes=None, no=None, once=True):
        npc = {"room": "a", "object": "obj_npc_marker", "x": 100, "y": 100,
               "range": 60, "prompt": prompt, "once": once}
        if "\\C" in prompt:
            npc["yes_text"] = yes or "* 好的。/%%"
            npc["no_text"] = no or "* 不好。/%%"
        npcs = {npc_id: npc}
        if extra_npcs:
            npcs.update(extra_npcs)
        return _v2_def(cjk=cjk, npcs=npcs)

    def test_defaults_language_font_line_width_and_warning(self):
        view = visual.build_view(_req("text", defn_text=PAPER_TEXT))
        d = view["data"]
        self.assertEqual(d["language"], "zh")
        self.assertEqual(d["font"], "typer31_cjk")
        self.assertEqual(d["line_width"], 23)
        self.assertTrue(any("未提供字形清单" in w for w in view["warnings"]))
        page = d["npcs"]["requester"]["prompt"]["pages"][0]
        self.assertIsNone(page["lines"][0]["missing_glyphs"])
        # en 定义默认 pixel_ascii / 35
        ascii_def = self._text_def(prompt="* Hello./%%", cjk=False)
        av = visual.build_view(_req("text", defn_text=ascii_def))
        self.assertEqual(av["data"]["language"], "en")
        self.assertEqual(av["data"]["font"], "pixel_ascii")
        self.assertEqual(av["data"]["line_width"], 35)
        self.assertEqual(
            av["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0][
                "missing_glyphs"], [])
        # 显式 options
        ov = visual.build_view(_req(
            "text", defn_text=PAPER_TEXT,
            options={"language": "mixed", "font": "pixel_ascii",
                     "line_width": 10, "npc": "star"}))
        self.assertEqual(ov["data"]["language"], "mixed")
        self.assertEqual(ov["data"]["font"], "pixel_ascii")
        self.assertEqual(ov["data"]["line_width"], 10)
        self.assertEqual(list(ov["data"]["npcs"]), ["star"])

    def test_overflow_toggles_with_line_width(self):
        long_prompt = "* " + "好" * 30 + "/%%"
        text = self._text_def(prompt=long_prompt)
        narrow = visual.build_view(_req(
            "text", defn_text=text,
            options={"line_width": 10, "glyph_chars": "好"}))
        line = narrow["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0]
        self.assertEqual(line["length"], 32)
        self.assertTrue(line["overflow"])
        self.assertEqual(narrow["data"]["overview"]["overflow_lines"], 1)
        wide = visual.build_view(_req(
            "text", defn_text=text,
            options={"line_width": 100, "glyph_chars": "好"}))
        line2 = wide["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0]
        self.assertFalse(line2["overflow"])
        self.assertEqual(wide["data"]["overview"]["overflow_lines"], 0)

    def test_missing_glyphs_pixel_ascii_and_typer31(self):
        text = self._text_def(prompt="* 你好吗/%%")
        pixel = visual.build_view(_req(
            "text", defn_text=text, options={"font": "pixel_ascii"}))
        line = pixel["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0]
        self.assertEqual(line["missing_glyphs"], ["你", "吗", "好"])
        typer = visual.build_view(_req(
            "text", defn_text=text,
            options={"font": "typer31_cjk", "glyph_chars": "你好"}))
        line2 = typer["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0]
        self.assertEqual(line2["missing_glyphs"], ["吗"])
        typer_list = visual.build_view(_req(
            "text", defn_text=text,
            options={"font": "typer31_cjk",
                     "glyph_chars": ["你", "好", "吗"]}))
        self.assertEqual(
            typer_list["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0][
                "missing_glyphs"], [])
        no_list = visual.build_view(_req(
            "text", defn_text=text, options={"font": "typer31_cjk"}))
        self.assertIsNone(
            no_list["data"]["npcs"]["n1"]["prompt"]["pages"][0]["lines"][0][
                "missing_glyphs"])
        self.assertTrue(any("未提供字形清单" in w
                            for w in no_list["warnings"]))

    def test_controls_pages_expand_and_offsets(self):
        # 3 行选择文本（< = 3）：& 换行 + 控制序列 + 中页 / + 末页 /%%
        prompt = ("* 嗨\\R& & Yes No \\C \\F3\\E1^1 /第二页\\G/%%")
        text = self._text_def(prompt=prompt)
        view = visual.build_view(_req(
            "text", defn_text=text,
            options={"glyph_chars": "嗨第二页"}))
        f = view["data"]["npcs"]["n1"]["prompt"]
        kinds = [c["kind"] for c in f["controls"]]
        for kind in ("newline", "page", "terminator", "choice", "avatar",
                     "emotion", "pause", "color"):
            self.assertIn(kind, kinds)
        sequences = [c["sequence"] for c in f["controls"]]
        self.assertIn("&", sequences)
        self.assertIn("/", sequences)
        self.assertIn("/%%", sequences)
        self.assertIn("\\C", sequences)
        self.assertIn("\\F3", sequences)
        self.assertIn("\\E1", sequences)
        self.assertIn("^1", sequences)
        self.assertIn("\\R", sequences)
        offs = [c["offset"] for c in f["controls"]]
        self.assertEqual(offs, sorted(offs))
        for c in f["controls"]:
            self.assertTrue({"offset", "sequence", "kind", "meaning"}
                            <= set(c))
        self.assertEqual(len(f["pages"]), 2)
        self.assertEqual(f["pages"][0]["terminator"], "/")
        self.assertEqual(f["pages"][1]["terminator"], "/%%")
        self.assertEqual(f["expanded"].count("\n"), prompt.count("&"))
        self.assertIn("[YES/NO 选择]", f["expanded"])
        self.assertIn("[头像脸:3]", f["expanded"])
        self.assertIn("[情感:1]", f["expanded"])
        self.assertIn("[暂停:10帧]", f["expanded"])
        self.assertIn("[红色文字]", f["expanded"])
        self.assertIn("第二页", f["pages"][1]["lines"][0]["text"])
        self.assertNotIn("/%%", f["pages"][1]["raw"])

    def test_choice_errors_slash_after_choice_and_lines(self):
        text = self._text_def(prompt="* 问吗？& & Yes No \\C/%%")
        view = visual.build_view(_req(
            "text", defn_text=text,
            options={"glyph_chars": "问吗"}))
        f = view["data"]["npcs"]["n1"]["prompt"]
        self.assertTrue(f["choice"]["present"])
        self.assertFalse(f["choice"]["valid"])
        self.assertTrue(any("\\C 后紧跟 /" in e["message"]
                            for e in f["errors"]))
        for err in f["errors"]:
            self.assertTrue({"offset", "sequence", "message"} <= set(err))
        self.assertIn("n1.prompt", view["data"]["overview"]["choice_invalid"])
        # >3 行错误
        text2 = self._text_def(
            prompt="* 一&二&三&四 \\C ")
        view2 = visual.build_view(_req("text", defn_text=text2))
        f2 = view2["data"]["npcs"]["n1"]["prompt"]
        self.assertFalse(f2["choice"]["valid"])
        self.assertTrue(any("超过 3 行限制" in e["message"]
                            for e in f2["errors"]))
        self.assertTrue(any(e["sequence"] == "\\C" for e in f2["errors"]))

    def test_unknown_escape_and_dangling_backslash(self):
        text = self._text_def(prompt="* ok \\Q & end \\")
        view = visual.build_view(_req("text", defn_text=text))
        errs = view["data"]["npcs"]["n1"]["prompt"]["errors"]
        messages = [e["message"] for e in errs]
        self.assertTrue(any("未知转义序列" in m for m in messages), messages)
        self.assertTrue(any("悬空反斜杠" in m for m in messages), messages)
        self.assertEqual([e["offset"] for e in errs],
                         sorted(e["offset"] for e in errs))

    def test_choice_options_row_avatar_and_box(self):
        prompt = "* 要去吗？& & Yes No \\C "
        text = self._text_def(prompt=prompt)
        view = visual.build_view(_req("text", defn_text=text))
        f = view["data"]["npcs"]["n1"]["prompt"]
        choice = f["choice"]
        self.assertTrue(choice["valid"])
        self.assertEqual(choice["options"], ["Yes", "No"])
        row = choice["options_row"]
        self.assertEqual(row["line_index"], 2)
        self.assertEqual(row["width_px"], 285)
        self.assertEqual([i["label"] for i in row["items"]],
                         ["Yes", "No"])
        self.assertEqual(choice["avatar_reserved_px"], 0)
        self.assertFalse(choice["avatar"]["present"])
        self.assertEqual(f["box"]["width_px"], 285)
        self.assertEqual(f["box"]["max_lines_choice"], 3)
        self.assertGreater(f["box"]["line_height"], 0)
        self.assertEqual(f["box"]["page_count"], 1)
        # 含 \F 时头像空间非 0
        prompt_f = "\\F3* 要去吗？& & Yes No \\C "
        text_f = self._text_def(prompt=prompt_f)
        vf = visual.build_view(_req("text", defn_text=text_f))
        ff = vf["data"]["npcs"]["n1"]["prompt"]
        self.assertTrue(ff["choice"]["present"])
        self.assertGreater(ff["choice"]["avatar_reserved_px"], 0)
        self.assertTrue(ff["choice"]["avatar"]["present"])
        self.assertEqual(ff["choice"]["avatar_reserved_px"],
                         ff["box"]["avatar_reserved_px"])

    def test_preview_identity_and_determinism(self):
        req = _req("text", defn_text=PAPER_TEXT)
        a = visual.build_view(req)
        b = visual.build_view(req)
        self.assertEqual(a, b)
        n = a["data"]["npcs"]["requester"]
        for field in ("prompt", "yes_text", "no_text"):
            ident = n[field]["preview_identity"]
            self.assertEqual(ident["schema"], visual.VISUAL_SCHEMA)
            self.assertEqual(ident["defn_sha256"], _sha(PAPER_TEXT))
            self.assertEqual(ident["patch_id"], "det_paper_star")
            self.assertEqual(ident["npc"], "requester")
            self.assertEqual(ident["text_field"], field)
            self.assertEqual(ident["language"], "zh")
            self.assertEqual(ident["font"], "typer31_cjk")
            self.assertEqual(ident["line_width"], 23)
        # 切换 language/font/width 同节点重新构建结果不同
        en = visual.build_view(_req(
            "text", defn_text=PAPER_TEXT,
            options={"npc": "requester", "language": "en",
                     "font": "pixel_ascii", "line_width": 40}))
        ident2 = en["data"]["npcs"]["requester"]["prompt"][
            "preview_identity"]
        self.assertNotEqual(ident2["font"], "typer31_cjk")
        self.assertEqual(ident2["line_width"], 40)

    def test_text_options_invalid(self):
        for options in (
            {"npc": "ghost"},
            {"language": "fr"},
            {"font": "bogus"},
            {"line_width": 0},
            {"line_width": True},
            {"line_width": "x"},
            {"glyph_chars": 123},
            {"glyph_chars": [1]},
            {"bogus": 1},
        ):
            with self.subTest(options=options):
                with self.assertRaises(errors.ValidationError):
                    visual.build_view(_req("text", defn_text=PAPER_TEXT,
                                           options=options))

    def test_f_e_m_zero_digits_allowed_and_message_0_9(self):
        text = self._text_def(prompt="* \\F0\\E0\\M0 /%%")
        view = visual.build_view(_req(
            "text", defn_text=text, options={"glyph_chars": ""}))
        field = view["data"]["npcs"]["n1"]["prompt"]
        self.assertEqual(field["errors"], [])
        controls = {c["sequence"]: c for c in field["controls"]}
        self.assertEqual(controls["\\F0"]["kind"], "avatar")
        self.assertEqual(controls["\\E0"]["kind"], "emotion")
        self.assertEqual(controls["\\M0"]["kind"], "flag")
        self.assertIn("[头像脸:0]", field["expanded"])
        self.assertIn("[情感:0]", field["expanded"])
        self.assertIn("[flag20=0]", field["expanded"])
        # 缺少数字参数时错误文案统一为 0-9
        missing = self._text_def(prompt="* \\F /%%")
        view2 = visual.build_view(_req("text", defn_text=missing))
        messages2 = [e["message"]
                     for e in view2["data"]["npcs"]["n1"]["prompt"]["errors"]]
        self.assertTrue(any("0-9" in m for m in messages2), messages2)
        missing_e = self._text_def(prompt="* \\E /%%")
        view3 = visual.build_view(_req("text", defn_text=missing_e))
        messages3 = [e["message"]
                     for e in view3["data"]["npcs"]["n1"]["prompt"]["errors"]]
        self.assertTrue(any("0-9" in m for m in messages3), messages3)
        missing_m = self._text_def(prompt="* \\M /%%")
        view4 = visual.build_view(_req("text", defn_text=missing_m))
        messages4 = [e["message"]
                     for e in view4["data"]["npcs"]["n1"]["prompt"]["errors"]]
        self.assertTrue(any("0-9" in m for m in messages4), messages4)

    def test_text_build_wrap_b03_long_chinese_non_choice(self):
        prompt = "* " + "好" * 30 + "/%%"
        text = self._text_def(prompt=prompt)
        view = visual.build_view(_req(
            "text", defn_text=text,
            options={"glyph_chars": "好"}))
        data = view["data"]
        field = data["npcs"]["n1"]["prompt"]
        # 原 pages 仍报溢出（不破坏原断言/行为）
        orig_lines = [ln for pg in field["pages"] for ln in pg["lines"]]
        self.assertTrue(any(ln["overflow"] for ln in orig_lines))
        self.assertEqual(data["overview"]["overflow_lines"], 1)
        wrap = field["build_wrap"]
        self.assertTrue(wrap["applied"])
        self.assertEqual(wrap["mode"], "b03-wrap")
        self.assertEqual(wrap["line_width"], 23)
        self.assertEqual(wrap["overflow_lines"], 0)
        self.assertTrue(wrap["changed"])
        self.assertIn("B03", wrap["note"])
        self.assertEqual(data["overview"]["build_wrap_overflow_lines"], 0)
        wrap_lines = [ln for pg in wrap["pages"] for ln in pg["lines"]]
        self.assertGreaterEqual(len(wrap_lines), 2)
        self.assertTrue(all(ln["length"] <= 23 for ln in wrap_lines))
        self.assertTrue(all(not ln["overflow"] for ln in wrap_lines))
        self.assertEqual(
            sum(len(ln["visible_text"]) for ln in wrap_lines), 32,
            "折行仅重排，不应丢字符（* + 空格 + 30 好）")

    def test_text_build_wrap_preserves_choice_lines_and_gating(self):
        # choices 行（含 Yes/No/\C）保留不折行：溢出仍如实报告
        choice_prompt = ("* 问吗？& &         Yes         No      \\C ")
        ctext = self._text_def(prompt=choice_prompt)
        cview = visual.build_view(_req(
            "text", defn_text=ctext,
            options={"glyph_chars": "问吗"}))
        cwrap = cview["data"]["npcs"]["n1"]["prompt"]["build_wrap"]
        self.assertTrue(cwrap["applied"])
        self.assertGreaterEqual(cwrap["overflow_lines"], 1)
        wrap_lines = [ln for pg in cwrap["pages"] for ln in pg["lines"]]
        self.assertTrue(any("Yes" in ln["visible_text"]
                            and "No" in ln["visible_text"]
                            for ln in wrap_lines),
                        "choices 行应保留而未折行")
        self.assertTrue(any(ln["overflow"] for ln in wrap_lines))
        # 非 cjk / en 时 applied:false
        en_text = self._text_def(prompt="* Hello./%%", cjk=False)
        en_view = visual.build_view(_req("text", defn_text=en_text))
        en_wrap = en_view["data"]["npcs"]["n1"]["prompt"]["build_wrap"]
        self.assertFalse(en_wrap["applied"])
        self.assertEqual(en_wrap["mode"], "b03-wrap")
        self.assertEqual(en_wrap["pages"], [])
        self.assertEqual(en_wrap["overflow_lines"], 0)
        self.assertFalse(en_wrap["changed"])
        self.assertIn("未应用", en_wrap["note"])
        self.assertEqual(
            en_view["data"]["overview"]["build_wrap_overflow_lines"], 0)
        # cjk=true 但显式 language=en 同样不应用
        cjk_en = visual.build_view(_req(
            "text", defn_text=self._text_def(prompt="* 你好/%%"),
            options={"language": "en"}))
        self.assertFalse(
            cjk_en["data"]["npcs"]["n1"]["prompt"]["build_wrap"]["applied"])

    def test_text_camera_model_and_empty_box_signature(self):
        view = visual.build_view(_req("text", defn_text=PAPER_TEXT))
        data = view["data"]
        cam = data["camera_model"]
        self.assertEqual(cam["coordinate_space"], "view")
        self.assertEqual(cam["text_anchor"], "创建时 view 锚定（dialoguer Create）")
        self.assertEqual(
            cam["box_anchor"],
            "当前 view（d==0 顶框 55 / d!=0 底框 210，公式 "
            "view_y+55+155*(d!=0)）")
        self.assertEqual(cam["top_box_offset_y"], 55)
        self.assertEqual(cam["bottom_box_offset_y"], 210)
        self.assertTrue(cam["heart_rule"])
        self.assertIn("155", cam["heart_rule"])
        sig = data["empty_box_signature"]
        self.assertEqual(sig["name"], "rolling-view writer freeze")
        self.assertEqual(sig["condition"], "创建到绘制间 view 发生滚动")
        self.assertEqual(sig["relative_offset_formula"], "创建时 view - 当前 view")
        self.assertIsNone(sig["relative_offset_px"])
        self.assertEqual(
            sig["historical_reference"],
            "R-41/16 实录 载入即触发空框/底框红心 155px 偏移")
        self.assertTrue(sig["detectable_in_pure_model"])
        self.assertEqual(sig["note"], "静态推演；实机待验")


class TestDiff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_storyline_o7_structured import _good_structured
        from test_storyline_states import MAIN_V2, _defn
        cls.defn = _defn(MAIN_V2)
        cls.structured = _good_structured(cls.defn)

    def _expected_from_structured(self, structured):
        return {
            "rooms": {
                "added": list(structured["rooms"]["added"]),
                "removed": list(structured["rooms"]["removed"]),
                "changed": copy.deepcopy(structured["rooms"]["changed"]),
            },
            "instances": copy.deepcopy(structured["instances"]),
            "text": copy.deepcopy(structured["strings"]),
            "script": copy.deepcopy(structured["code"]),
            "fonts": copy.deepcopy(structured["fonts"]),
        }

    def test_canonical_categories_without_expected(self):
        view = visual.build_view(_req(
            "diff", structured=copy.deepcopy(self.structured)))
        d = view["data"]
        self.assertEqual(set(d["categories"]), set(visual._CATEGORIES))
        self.assertEqual(d["categories"]["rooms"]["counts"]["actual_only"], 3)
        self.assertEqual(d["categories"]["instances"]["counts"]["actual_only"],
                         5)
        self.assertEqual(d["categories"]["text"]["counts"]["actual_only"],
                         len(self.structured["strings"]["ops"]))
        self.assertEqual(d["categories"]["script"]["counts"]["actual_only"],
                         6)
        self.assertEqual(d["categories"]["fonts"]["counts"]["actual_only"], 0)
        for cat in visual._CATEGORIES:
            self.assertEqual(set(d["categories"][cat]["counts"]),
                             {"matched", "extra", "missing", "actual_only",
                              "total"})
            for item in d["categories"][cat]["items"]:
                self.assertEqual(item["status"], "actual_only")
                self.assertTrue({"id", "status", "expected", "actual",
                                 "ref", "refs"} <= set(item))
        gaps = d["gaps"]
        self.assertEqual(len(gaps), 5)
        self.assertTrue(all(g["kind"] == "evidence_gap" and g["reason"]
                            and g["resample"] for g in gaps))
        self.assertTrue(any("D03.25" in g["reason"] for g in gaps))
        self.assertTrue(any("actual_only" in w for w in view["warnings"]))

    def test_expected_matched_extra_missing(self):
        structured = copy.deepcopy(self.structured)
        expected = self._expected_from_structured(structured)
        view = visual.build_view(_req(
            "diff", structured=structured, expected=expected))
        d = view["data"]
        self.assertFalse(d["gaps"])
        self.assertGreater(d["categories"]["rooms"]["counts"]["matched"], 0)
        self.assertEqual(d["categories"]["rooms"]["counts"]["extra"], 0)
        self.assertEqual(d["categories"]["rooms"]["counts"]["missing"], 0)
        self.assertEqual(d["categories"]["instances"]["counts"]["matched"], 5)
        self.assertEqual(d["categories"]["text"]["counts"]["matched"],
                         len(structured["strings"]["ops"]))
        self.assertEqual(d["categories"]["script"]["counts"]["matched"], 6)
        # 去掉一个 expected script + 加一个 expected 不存在
        expected2 = copy.deepcopy(expected)
        removed = expected2["script"]["added"].pop(0)
        expected2["script"]["added"].append("gml_Script_expected_ghost")
        view2 = visual.build_view(_req(
            "diff", structured=structured, expected=expected2))
        script = view2["data"]["categories"]["script"]
        self.assertEqual(script["counts"]["extra"], 1)
        self.assertEqual(script["counts"]["missing"], 1)
        extras = [i for i in script["items"] if i["status"] == "extra"]
        missing = [i for i in script["items"] if i["status"] == "missing"]
        self.assertEqual(extras[0]["id"], removed)
        self.assertEqual(missing[0]["id"], "gml_Script_expected_ghost")
        # 值不一致（同 id 不同值）→ extra + missing 并带 detail
        expected3 = copy.deepcopy(expected)
        expected3["rooms"]["changed"]["room_ruins1"] = {
            "a": ["320x480", "inst=999"], "b": ["320x480", "inst=1000"]}
        view3 = visual.build_view(_req(
            "diff", structured=structured, expected=expected3))
        rooms_items = view3["data"]["categories"]["rooms"]["items"]
        mism = [i for i in rooms_items
                if i["id"] == "room_ruins1" and i.get("detail")]
        self.assertTrue(mism, rooms_items)
        self.assertEqual(view3["data"]["categories"]["rooms"]["counts"]
                         ["matched"], 2)

    def test_side_by_side_and_sample_scope(self):
        structured = copy.deepcopy(self.structured)
        structured_b = copy.deepcopy(structured)
        structured_b["code"]["added"].append("gml_Script_extra_b")
        structured_b["strings"]["ops"].append(
            ["add", [4, "sha-extra-b"]])
        view = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b))
        sb = view["data"]["side_by_side"]
        self.assertTrue(sb["comparable"])
        self.assertEqual(sb["counts"]["script"]["a"], 6)
        self.assertEqual(sb["counts"]["script"]["b"], 7)
        self.assertEqual(sb["counts"]["script"]["delta"], 1)
        res = sb["resources"]
        self.assertIn("gml_Script_extra_b", res["script"]["only_b"])
        self.assertIn("gml_Script_extra_b", res["script"]["added"])
        self.assertEqual(res["script"]["only_a"], [])
        self.assertEqual(res["script"]["removed"], [])
        self.assertTrue(any(x.startswith("text:add:")
                            for x in res["text"]["only_b"]))
        # sample_scope 不一致不可比较
        mismatch = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"a": {"range": "A"}, "b": {"range": "B"}}))
        msb = mismatch["data"]["side_by_side"]
        self.assertFalse(msb["comparable"])
        self.assertIn("sample_scope", msb["reason"])
        gap = [g for g in mismatch["data"]["gaps"]
               if g["kind"] == "sample_scope_mismatch"]
        self.assertTrue(gap)
        self.assertIn("sample_scope", gap[0]["reason"])
        self.assertTrue(gap[0]["resample"])
        # 一致 scope 可比较
        same_scope = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"a": {"range": "A"}, "b": {"range": "A"}}))
        self.assertTrue(same_scope["data"]["side_by_side"]["comparable"])

    def test_sample_scope_b_whitelisted_and_used_for_b_side(self):
        structured = copy.deepcopy(self.structured)
        structured_b = copy.deepcopy(structured)
        structured_b["code"]["added"].append("gml_Script_extra_b")
        # sample_scope_b 不再被顶层白名单拒绝；与 A/内嵌 B scope 不一致则不可比
        mismatch = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"range": "A"}, sample_scope_b={"range": "B"}))
        self.assertFalse(mismatch["data"]["side_by_side"]["comparable"])
        gap = [g for g in mismatch["data"]["gaps"]
               if g["kind"] == "sample_scope_mismatch"]
        self.assertTrue(gap)
        self.assertIn("A", gap[0]["reason"])
        self.assertIn("B", gap[0]["reason"])
        self.assertIn("sample_scope", " ".join(mismatch["warnings"]))
        # wrapper scope 的 b 与 sample_scope_b 冲突也检测（使用 B 侧 scope）
        conflict = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"a": {"range": "A"}, "b": {"range": "B1"}},
            sample_scope_b={"range": "B2"}))
        self.assertFalse(conflict["data"]["side_by_side"]["comparable"])
        cgap = [g for g in conflict["data"]["gaps"]
                if g["kind"] == "sample_scope_mismatch"]
        self.assertTrue(cgap)
        self.assertIn("B1", cgap[0]["reason"])
        self.assertIn("B2", cgap[0]["reason"])
        # B 侧 scope 与 A 一致时可比较
        ok = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"range": "S"}, sample_scope_b={"range": "S"}))
        self.assertTrue(ok["data"]["side_by_side"]["comparable"])

    def test_legacy_v0_and_missing_schema_conversion(self):
        legacy = {
            "schema": "deterline.o7-diff/v0",
            "strings_ops": [["add", [5, "abc"]]],
            "instances_added": [["room_a", 1, "obj_npc_marker", 100, 200]],
            "code_changed": ["gml_Script_textdata_en"],
        }
        view = visual.build_view(_req("diff", structured=legacy))
        conversions = view["data"]["conversion"]
        pairs = {(c["from"], c["to"]) for c in conversions}
        self.assertIn(("deterline.o7-diff/v0", "deterline.o7-diff/v1"), pairs)
        self.assertIn(("strings_ops", "strings.ops"), pairs)
        self.assertIn(("instances_added", "instances.added"), pairs)
        self.assertIn(("code_changed", "code.changed"), pairs)
        self.assertTrue(any("strings_ops" in w for w in view["warnings"]))
        self.assertEqual(view["data"]["categories"]["text"]["counts"]
                         ["actual_only"], 1)
        self.assertEqual(view["data"]["categories"]["instances"]["counts"]
                         ["actual_only"], 1)
        script = view["data"]["categories"]["script"]
        self.assertEqual(script["counts"]["actual_only"], 1)
        self.assertEqual(script["items"][0]["id"], "gml_Script_textdata_en")
        # schema 缺省
        no_schema = {
            "strings": {"ops": [["add", [1, "x"]]]},
            "code": {"changed": ["gml_Script_a"]},
        }
        view2 = visual.build_view(_req("diff", structured=no_schema))
        self.assertTrue(any(c["from"] == "schema(缺省)"
                            for c in view2["data"]["conversion"]))
        self.assertTrue(any("缺 schema" in w for w in view2["warnings"]))
        # 旧字段与规范字段并存歧义拒绝
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req(
                "diff", structured={
                    "schema": "deterline.o7-diff/v1",
                    "strings": {"ops": []}, "strings_ops": []}))

    def test_unknown_schema_rejected(self):
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "diff", structured={"schema": "deterline.o7-diff/v99"}))
        self.assertIn("schema", str(cm.exception))
        self.assertIn("不受支持", str(cm.exception))

    def test_expected_adapter_declared_structure(self):
        structured = copy.deepcopy(self.structured)
        ds = {
            "room_added": [], "room_removed": [],
            "room_changed": list(structured["rooms"]["changed"]),
            "code_added": list(structured["code"]["added"]),
            "code_changed": list(structured["code"]["changed"]),
            "code_removed": list(structured["code"]["removed"]),
            "room_inst": {"room_ruins1": 2},
        }
        er = {"font_changed": 0, "code_changed": len(ds["code_changed"])}
        view = visual.build_view(_req(
            "diff", structured=structured,
            expected={"declared_structure": ds,
                      "expected_resources": er}))
        d = view["data"]
        self.assertTrue(d["expected_adapter"])
        self.assertEqual(d["categories"]["rooms"]["counts"]["matched"], 3)
        self.assertEqual(d["categories"]["script"]["counts"]["matched"], 6)
        gaps_cats = {g["category"] for g in d["gaps"]}
        self.assertIn("instances", gaps_cats)
        self.assertIn("text", gaps_cats)
        self.assertTrue(any("适配" in g["reason"] for g in d["gaps"]))

    def test_links_bidirectional_and_string_key_inference(self):
        structured = copy.deepcopy(self.structured)
        structured["strings"]["ops"].append(
            ["add", "det_det_t1_requester_choice"])
        view = visual.build_view(_req(
            "diff", structured=structured,
            links=[{"ref": "npcs.receiver",
                    "resource": "det_det_t1_requester_choice"}]))
        links = view["data"]["links"]
        self.assertTrue(links["by_item"])
        self.assertTrue(links["by_ref"])
        self.assertIn("npcs.receiver", links["by_ref"])
        target_id = links["by_ref"]["npcs.receiver"][0]
        self.assertIn("npcs.receiver", links["by_item"][target_id])
        self.assertIn("npcs.requester", links["by_item"][target_id])
        self.assertTrue(any(p["ref"] == "npcs.receiver"
                            and p["item"] == target_id
                            for p in links["pairs"]))
        # 无 links 时字符串 key 仍推断 npcs.<npc>
        view2 = visual.build_view(_req(
            "diff", structured=structured))
        items = view2["data"]["categories"]["text"]["items"]
        target = [i for i in items
                  if "det_det_t1_requester_choice" in _all_strings(i["actual"])]
        self.assertTrue(target)
        self.assertIn("npcs.requester", target[0]["refs"])
        # 可选 plan 匹配 instances/script refs
        plan = {
            "rooms": {"start": {"name": "room_ruins1"}},
            "npcs": {"requester": {"object": "obj_npc_marker"}},
            "doors": {},
            "ops": [{"op": "npc", "ref": "requester",
                     "npc": {"room": "start",
                             "object": "obj_npc_marker",
                             "x": 100, "y": 200}}],
        }
        view3 = visual.build_view(_req(
            "diff", structured=copy.deepcopy(self.structured), plan=plan))
        inst_items = view3["data"]["categories"]["instances"]["items"]
        row = [i for i in inst_items if i["actual"]["room"] == "room_ruins1"
               and i["actual"]["object"] == "obj_npc_marker"]
        self.assertTrue(row)
        self.assertIn("npcs.requester", row[0]["refs"])
        self.assertIn("order[0]", row[0]["refs"])
        # links 输入非法拒绝
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("diff", structured=copy.deepcopy(
                self.structured), links=[{"ref": "x"}]))

    def test_diff_invalid_structured_shapes(self):
        for bad in (
            "not-a-dict",
            {"schema": "deterline.o7-diff/v1", "code": []},
            {"schema": "deterline.o7-diff/v1", "rooms": {"added": "x"}},
            {"schema": "deterline.o7-diff/v1",
             "instances": {"added": [["only", 2]]}},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(errors.ValidationError):
                    visual.build_view(_req("diff", structured=bad))

    def test_legacy_and_canonical_field_coexist_rejected(self):
        cases = [
            ("strings_list", "strings",
             {"strings_ops": [["add", "x"]], "strings": [["add", "y"]]}),
            ("strings_dict", "strings",
             {"strings_ops": [], "strings": {"ops": []}}),
            ("instances_list", "instances",
             {"instances_added": [["r", "i", "o", 1, 2]],
              "instances": [["r", "j", "o", 3, 4]]}),
            ("instances_dict", "instances",
             {"instances_added": [], "instances": {"added": []}}),
            ("code_list", "code",
             {"code_added": ["gml_Script_a"],
              "code": ["gml_Script_a"]}),
            ("code_dict", "code",
             {"code_added": [], "code": {"added": []}}),
        ]
        for name, canonical, fields in cases:
            with self.subTest(name=name):
                bad = {"schema": "deterline.o7-diff/v1"}
                bad.update(fields)
                with self.assertRaises(errors.ValidationError) as cm:
                    visual.build_view(_req("diff", structured=bad))
                msg = str(cm.exception)
                self.assertIn("同时存在", msg)
                self.assertIn(canonical, msg)
                self.assertIn("歧义", msg)

    def test_expected_items_dict_and_list_forms(self):
        structured = copy.deepcopy(self.structured)
        structured["rooms"]["added"].append("room_new_items")
        forms = (
            {"items": [{"id": "room_new_items", "action": "added"}]},
            [{"id": "room_new_items", "action": "added"}],
        )
        for raw in forms:
            view = visual.build_view(_req(
                "diff", structured=structured,
                expected={"rooms": raw}))
            rooms = view["data"]["categories"]["rooms"]
            items = [i for i in rooms["items"]
                     if i["id"] == "room_new_items"]
            self.assertTrue(items, rooms)
            self.assertEqual(items[0]["status"], "matched")
            self.assertEqual(items[0]["expected"],
                             {"action": "added", "name": "room_new_items"})
            self.assertGreaterEqual(rooms["counts"]["matched"], 1)
        # changed 明细 items 也能解析；非法 action 明确拒绝
        changed_structured = copy.deepcopy(self.structured)
        changed_name = next(iter(changed_structured["rooms"]["changed"]))
        detail = changed_structured["rooms"]["changed"][changed_name]
        view2 = visual.build_view(_req(
            "diff", structured=changed_structured,
            expected={"rooms": {"items": [{
                "id": changed_name, "action": "changed",
                "value": detail}]}}))
        changed = [i for i in view2["data"]["categories"]["rooms"]["items"]
                   if i["id"] == changed_name and i["status"] == "matched"]
        self.assertTrue(changed)
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "diff", structured=structured,
                expected={"rooms": [{"id": "r", "action": "bogus"}]}))
        self.assertIn("action", str(cm.exception))

    def test_sample_scope_wrapper_extracts_a_b_and_comparable(self):
        structured = copy.deepcopy(self.structured)
        structured_b = copy.deepcopy(self.structured)
        structured["sample_scope"] = {"range": "A"}
        structured_b["sample_scope"] = {"range": "A"}
        view = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"a": {"range": "A"}, "b": {"range": "A"}}))
        self.assertTrue(view["data"]["side_by_side"]["comparable"])
        self.assertFalse(any(g["kind"] == "sample_scope_mismatch"
                             for g in view["data"]["gaps"]))
        # structured_b 没有内置 scope 时，wrapper a/b 相同仍可比较
        view2 = visual.build_view(_req(
            "diff", structured=structured,
            structured_b=copy.deepcopy(self.structured),
            sample_scope={"a": {"range": "A"}, "b": {"range": "A"}}))
        self.assertTrue(view2["data"]["side_by_side"]["comparable"])
        # wrapper a/b 不同仍判不可比较
        view3 = visual.build_view(_req(
            "diff", structured=structured, structured_b=structured_b,
            sample_scope={"a": {"range": "A"}, "b": {"range": "B"}}))
        self.assertFalse(view3["data"]["side_by_side"]["comparable"])

    def test_sample_scope_mismatch_validates_b_and_collects_conversion(self):
        # B 非法 schema 在 scope mismatch 短路前必须先被校验拒绝
        bad_b = {"schema": "deterline.o7-diff/v99"}
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "diff", structured=copy.deepcopy(self.structured),
                structured_b=bad_b,
                sample_scope={"a": {"range": "A"}, "b": {"range": "B"}}))
        msg = str(cm.exception)
        self.assertIn("B", msg)
        self.assertIn("schema", msg)
        self.assertIn("不受支持", msg)
        # B 旧版转换在 scope mismatch 时仍收集 conversion/warnings
        legacy_b = {"schema": "deterline.o7-diff/v0",
                    "strings_ops": [["add", "x"]]}
        mismatch = visual.build_view(_req(
            "diff", structured=copy.deepcopy(self.structured),
            structured_b=legacy_b,
            sample_scope={"a": {"range": "A"}, "b": {"range": "B"}}))
        self.assertFalse(mismatch["data"]["side_by_side"]["comparable"])
        conversions = mismatch["data"]["conversion"]
        self.assertTrue(any(c.get("side") == "B"
                            and c["from"] == "strings_ops"
                            and c["to"] == "strings.ops"
                            for c in conversions), conversions)
        self.assertTrue(any("diff(B)" in w and "strings_ops" in w
                            for w in mismatch["warnings"]))

    def test_expected_items_script_and_fonts_forms(self):
        structured = copy.deepcopy(self.structured)
        structured["code"]["added"].append("gml_Script_items_form")
        for form in (
            {"items": [{"id": "gml_Script_items_form",
                        "action": "added"}]},
            [{"id": "gml_Script_items_form", "action": "added"}],
        ):
            view = visual.build_view(_req(
                "diff", structured=structured,
                expected={"script": form}))
            script = view["data"]["categories"]["script"]
            item = [i for i in script["items"]
                    if i["id"] == "gml_Script_items_form"]
            self.assertTrue(item)
            self.assertEqual(item[0]["status"], "matched")
        # fonts 同样支持 items 列表形态
        font_expected = {"fonts": {"items": [{
            "id": "font_expected_missing", "action": "added"}]}}
        view2 = visual.build_view(_req(
            "diff", structured=copy.deepcopy(self.structured),
            expected=font_expected))
        missing = [i for i in view2["data"]["categories"]["fonts"]["items"]
                   if i["status"] == "missing"]
        self.assertTrue(any(i["id"] == "font_expected_missing"
                            for i in missing))

    def test_diff_unknown_structured_b_schema_rejected_without_mismatch(self):
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "diff", structured=copy.deepcopy(self.structured),
                structured_b={"schema": "deterline.o7-diff/v99"}))
        msg = str(cm.exception)
        self.assertIn("B.schema", msg)
        self.assertIn("不受支持", msg)


class TestReceipt(unittest.TestCase):
    def _chain(self, *, apply_status="undone", with_backup=True,
               target="/Users/fake/save/game.ios"):
        build = {
            "schema": "deterline.storyline-build/v2",
            "patch_id": "det_r",
            "defn_sha256": "d" * 64,
            "baseline_sha256": "a" * 64,
            "product_sha256": "b" * 64,
            "target": target,
            "product": "/Users/fake/.deterline/ws/game.ios",
            "workspace": "/Users/fake/.deterline/ws",
            "tool_version": "2.6.0-rc6",
            "declared_diff": {"INST add": 1},
            "ops_evidence": [{"op": "npc", "ref": "n"}],
            "diagnostics": ["ok note"],
        }
        apply = {
            "schema": "deterline.storyline-apply/v1",
            "patch_id": "det_r",
            "defn_sha256": "d" * 64,
            "baseline_sha256": "a" * 64,
            "before_sha256": "a" * 64,
            "after_sha256": "b" * 64,
            "product_sha256": "b" * 64,
            "workspace": "ws",
            "evidence": "sandbox",
            "target": target,
            "product": "/Users/fake/.deterline/ws/game.ios",
            "undo": "undo --file data_win --value data_win",
        }
        if apply_status:
            apply["status"] = apply_status
            if apply_status == "undone":
                apply["undo_after_sha256"] = "a" * 64
                if with_backup:
                    apply["undo_backup"] = "/Users/fake/save/game.ios.bak"
        return [build, apply]

    def test_build_apply_undo_hash_chain_and_sanitization(self):
        receipts = self._chain()
        view = visual.build_view(_req("receipt", receipts=receipts))
        d = view["data"]
        stages = {s["stage"]: s for s in d["stages"]}
        self.assertEqual([s["stage"] for s in d["stages"]],
                         ["build", "apply", "undo"])
        self.assertEqual(stages["build"]["status"], "ok")
        self.assertEqual(stages["apply"]["status"], "undone")
        self.assertEqual(stages["undo"]["status"], "undone")
        self.assertEqual(stages["build"]["receipt_schema"],
                         "deterline.storyline-build/v2")
        self.assertEqual(stages["apply"]["receipt_schema"],
                         "deterline.storyline-apply/v1")
        self.assertEqual(stages["build"]["backup"], None)
        self.assertEqual(stages["apply"]["backup"],
                         {"name": "game.ios.bak", "sha256": "a" * 64})
        self.assertEqual(stages["apply"]["target"], "game.ios")
        self.assertEqual(stages["apply"]["product"], "game.ios")
        self.assertEqual(stages["apply"]["workspace"], "ws")
        for stage in d["stages"]:
            self.assertEqual(set(stage) >= {
                "stage", "label", "status", "receipt_schema", "evidence",
                "hashes", "backup", "commands", "warnings", "next_steps"},
                True)
            for cmd in stage["commands"]:
                self.assertEqual(set(cmd), {"label", "command",
                                            "evidence_level", "report_hint"})
                self.assertNotIn("/Users", cmd["command"])
        hc = d["hash_chain"]
        self.assertEqual(hc["baseline"], "a" * 64)
        self.assertEqual(hc["before"], "a" * 64)
        self.assertEqual(hc["after"], "b" * 64)
        self.assertEqual(hc["product"], "b" * 64)
        self.assertEqual(hc["undo_after"], "a" * 64)
        self.assertEqual(len(hc["continuity"]), 4)
        for check in hc["continuity"]:
            self.assertTrue(check["ok"], check)
            self.assertEqual(set(check), {"check", "ok", "detail"})
        names = [c["check"] for c in hc["continuity"]]
        self.assertEqual(names, [
            "build_baseline == apply_baseline",
            "apply_before == build_baseline",
            "apply_after == product_sha256",
            "undo_after == before",
        ])
        self.assertEqual(d["backup_points"][0]["name"], "game.ios.bak")
        self.assertEqual(d["backup_points"][0]["sha256"], "a" * 64)
        self.assertIn("undo_backup", d["backup_points"][0]["source"])
        # 路径脱敏：任何位置都不得出现 /Users 或用户名
        serialized = json.dumps(view, ensure_ascii=False)
        self.assertNotIn("/Users", serialized)
        self.assertNotIn("fake", serialized)
        self.assertNotIn("/Users", json.dumps(d["stages"], ensure_ascii=False))

    def test_continuity_mismatch_detected(self):
        receipts = self._chain(apply_status=None)
        receipts[1]["before_sha256"] = "c" * 64
        receipts[1]["after_sha256"] = "e" * 64
        view = visual.build_view(_req("receipt", receipts=receipts))
        checks = {c["check"]: c for c in
                  view["data"]["hash_chain"]["continuity"]}
        self.assertFalse(checks["apply_before == build_baseline"]["ok"])
        self.assertFalse(checks["apply_after == product_sha256"]["ok"])
        self.assertFalse(checks["undo_after == before"]["ok"])
        self.assertTrue(checks["build_baseline == apply_baseline"]["ok"])

    def test_missing_stage_next_steps(self):
        view = visual.build_view(_req(
            "receipt", receipts=self._chain()[:1]))
        stages = {s["stage"]: s for s in view["data"]["stages"]}
        self.assertEqual(stages["build"]["status"], "ok")
        self.assertEqual(stages["apply"]["status"], "missing")
        self.assertEqual(stages["undo"]["status"], "missing")
        for st in ("apply", "undo"):
            steps = stages[st]["next_steps"]
            self.assertTrue(steps)
            joined = " ".join(steps)
            self.assertIn("工作台只读解释", joined)
            self.assertIn("<game.ios>", joined)
            self.assertIn("补齐", joined)
        # 空 receipts 也给出三阶段缺失建议
        empty = visual.build_view(_req("receipt", receipts=[]))
        self.assertEqual([s["status"] for s in empty["data"]["stages"]],
                         ["missing", "missing", "missing"])
        self.assertEqual([s["stage"] for s in empty["data"]["stages"]],
                         ["build", "apply", "undo"])
        self.assertTrue(all(s["next_steps"] for s in
                            empty["data"]["stages"]))

    def test_missing_backup_hint(self):
        receipts = self._chain(apply_status="ok", with_backup=False)
        view = visual.build_view(_req("receipt", receipts=receipts))
        stages = {s["stage"]: s for s in view["data"]["stages"]}
        self.assertIsNone(stages["apply"]["backup"])
        self.assertTrue(any("backup" in w for w in stages["apply"]["warnings"]))
        self.assertTrue(any("backup" in s.lower() or "备份" in s
                            for s in stages["apply"]["next_steps"]))
        self.assertEqual(view["data"]["backup_points"], [])
        # 显式 backup 缺席的 apply 同样提示
        rec = {"schema": "deterline.storyline-apply/v1",
               "before_sha256": "a" * 64, "after_sha256": "b" * 64,
               "status": "ok"}
        view2 = visual.build_view(_req("receipt", receipts=[rec]))
        st = {s["stage"]: s for s in view2["data"]["stages"]}["apply"]
        self.assertTrue(any("备份" in s for s in st["next_steps"]))

    def test_stage_filter(self):
        view = visual.build_view(_req(
            "receipt", receipts=self._chain(),
            options={"stage": "apply"}))
        self.assertEqual(len(view["data"]["stages"]), 1)
        self.assertEqual(view["data"]["stages"][0]["stage"], "apply")
        self.assertEqual(view["data"]["filter"], "apply")
        # 仍保留完整 hash_chain 供定位
        self.assertEqual(len(view["data"]["hash_chain"]["continuity"]), 4)
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req(
                "receipt", receipts=self._chain(),
                options={"stage": "bogus"}))

    def test_unknown_legacy_compat_warnings(self):
        # 旧 schema 前缀 + 旧字段名
        old = {
            "schema": "deterline.storyline-apply/v0",
            "patch_id": "det_old",
            "baseline": "a" * 64,
            "before": "a" * 64,
            "after": "b" * 64,
            "product_sha": "b" * 64,
            "status": "ok",
        }
        view = visual.build_view(_req("receipt", receipts=[old]))
        stages = {s["stage"]: s for s in view["data"]["stages"]}
        self.assertEqual(stages["apply"]["status"], "unknown")
        self.assertTrue(any("旧字段" in w for w in
                            stages["apply"]["warnings"]))
        self.assertTrue(any("旧版本" in w or "未知" in w
                            for w in view["warnings"]))
        self.assertEqual(stages["apply"]["hashes"]["before_sha256"],
                         "a" * 64)
        # schema 缺省旧版按字段推断
        legacy_no_schema = {
            "before_sha256": "a" * 64, "after_sha256": "b" * 64,
            "status": "ok",
        }
        view2 = visual.build_view(_req(
            "receipt", receipts=[legacy_no_schema]))
        stages2 = {s["stage"]: s for s in view2["data"]["stages"]}
        self.assertEqual(stages2["apply"]["status"], "unknown")
        self.assertTrue(any("缺 schema" in w for w in view2["warnings"]))
        # 显式 stage 但未知 schema
        unknown = {"schema": "x/unknown", "stage": "build",
                   "baseline_sha256": "a" * 64}
        view3 = visual.build_view(_req("receipt", receipts=[unknown]))
        st3 = {s["stage"]: s for s in view3["data"]["stages"]}["build"]
        self.assertEqual(st3["status"], "unknown")
        self.assertTrue(any("schema" in w for w in st3["warnings"]))
        # 完全无法归类 → warning，阶段链仍齐全
        view4 = visual.build_view(_req(
            "receipt", receipts=[{"foo": 1}]))
        self.assertEqual(len(view4["data"]["stages"]), 3)
        self.assertEqual(view4["data"]["unknown_receipts"], [0])
        self.assertTrue(any("无法归类" in w for w in view4["warnings"]))

    def test_error_receipt_and_legacy_undo_backup_path(self):
        rec = {
            "schema": "deterline.storyline-apply/v1",
            "before_sha256": "a" * 64,
            "after_sha256": "b" * 64,
            "error": "boom at /Users/fake/game.ios",
            "status": "error",
        }
        view = visual.build_view(_req("receipt", receipts=[rec]))
        st = {s["stage"]: s for s in view["data"]["stages"]}["apply"]
        self.assertEqual(st["status"], "error")
        self.assertTrue(any(e["check"] == "undo_after == before"
                            for e in view["data"]["hash_chain"]["continuity"]))
        self.assertIn("error", " ".join(st["evidence"]))
        self.assertNotIn("/Users", json.dumps(view, ensure_ascii=False))
        self.assertTrue(any("工作台只读解释" in s for s in st["next_steps"]))
        # 旧字段 backup_path / undo_backup_path / _path 脱敏
        rec2 = {
            "schema": "deterline.storyline-apply/v1",
            "before_sha256": "a" * 64, "after_sha256": "b" * 64,
            "status": "undone", "undo_after_sha256": "a" * 64,
            "undo_backup_path": "/Users/fake/game.ios.bak.2026",
            "_path": "/Users/fake/.deterline/receipt.json",
        }
        view2 = visual.build_view(_req("receipt", receipts=[rec2]))
        self.assertNotIn("/Users", json.dumps(view2, ensure_ascii=False))
        st2 = {s["stage"]: s for s in view2["data"]["stages"]}
        self.assertEqual(st2["undo"]["backup"]["name"],
                         "game.ios.bak.2026")
        self.assertEqual(st2["apply"]["paths"]["_path"], "receipt.json")
        self.assertTrue(any("旧字段" in w
                            for w in st2["apply"]["warnings"]))

    def test_receipt_path_scrub_all_slots_and_unknown_schema(self):
        cases = [
            ("/Users/fake/secret root/root.ios", "root.ios"),
            ("~/secret/root.ios", "root.ios"),
            ("relative/dir/secret.ios", "secret.ios"),
            ("\\\\server\\share\\secret\\root.ios", "root.ios"),
            ("C:\\Users\\fake\\secret\\root.ios", "root.ios"),
        ]
        markers = ("/Users", "~/", "relative/dir", "\\\\server",
                   "C:\\\\", "fake")
        for path, basename in cases:
            with self.subTest(path=path):
                build = {
                    "schema": path,
                    "stage": "build",
                    "patch_id": path,
                    "tool_version": path,
                    "target": path,
                    "product": path,
                    "workspace": "/Users/fake/secret root/root.ios",
                    "diagnostics": [path],
                    "declared_diff": {"p": path},
                    "ops_evidence": [],
                    "o7_structured": {"counts": {"x": path}},
                }
                apply = {
                    "schema": "deterline.storyline-apply/v1",
                    "status": "error",
                    "before_sha256": {"path": path},
                    "baseline_sha256": path,
                    "after_sha256": "b" * 64,
                    "error": "boom at " + path,
                    "evidence": path,
                    "flag_id": path,
                    "target": path,
                    "product": path,
                    "workspace": "/Users/fake/secret root/root.ios",
                    "backup": {"name": path},
                    "undo_backup": {"name": path},
                }
                view = visual.build_view(_req(
                    "receipt", receipts=[build, apply]))
                dumped = json.dumps(
                    view, ensure_ascii=False, allow_nan=False)
                for marker in markers:
                    self.assertNotIn(
                        marker, dumped,
                        f"receipt 输出残留路径标记 {marker!r}（路径 {path!r}）")
                self.assertIn(basename, dumped)
                stages = {s["stage"]: s for s in view["data"]["stages"]}
                self.assertEqual(
                    stages["build"]["receipt_schema"], "<unknown-schema>")
                self.assertIn("flag_id=<invalid>",
                              stages["apply"]["evidence"])
                self.assertTrue(any(
                    "flag_id" in w for w in stages["apply"]["warnings"]))
                self.assertTrue(any(
                    "before_sha256" in w and "非字符串" in w
                    for w in stages["apply"]["warnings"]))
                self.assertNotIn(
                    str(path), " ".join(view["warnings"]))
                for stage in view["data"]["stages"]:
                    self.assertTrue(
                        set(stage) <= {
                            "stage", "label", "status", "receipt_schema",
                            "evidence", "hashes", "backup", "paths",
                            "target", "product", "workspace", "undo_backup",
                            "commands", "warnings", "next_steps",
                            "derived_from", "receipt_index"})

    def test_receipt_explicit_missing_status_all_stages(self):
        receipts = [
            {"schema": "deterline.storyline-build/v2",
             "status": "missing", "product": "game.ios"},
            {"schema": "deterline.storyline-apply/v1",
             "status": "missing", "before_sha256": "a" * 64,
             "after_sha256": "b" * 64},
            {"schema": "deterline.storyline-undo/v1",
             "status": "missing", "undo_backup": "game.ios.bak"},
        ]
        view = visual.build_view(_req("receipt", receipts=receipts))
        stages = {s["stage"]: s for s in view["data"]["stages"]}
        for stage_name in ("build", "apply", "undo"):
            stage = stages[stage_name]
            self.assertEqual(stage["status"], "missing",
                             f"{stage_name} 显式 missing 不得报 ok")
            self.assertTrue(any("补齐" in s
                                for s in stage["next_steps"]),
                            stage_name)
        self.assertTrue(any("backup" in w
                            for w in stages["apply"]["warnings"]))
        self.assertTrue(any("缺" in w for w in view["warnings"]))

    def test_receipt_nested_undo_aliases_and_undo_backup_dict(self):
        rec = {
            "schema": "deterline.storyline-apply/v1",
            "status": "ok",
            "baseline_sha256": "a" * 64,
            "before_sha256": "a" * 64,
            "after_sha256": "b" * 64,
            "product_sha256": "b" * 64,
            "undo": {
                "restored_sha256": "a" * 64,
                "undo_backup_path": "/Users/fake/save/game.ios.bak.2026",
            },
        }
        view = visual.build_view(_req("receipt", receipts=[rec]))
        stages = {s["stage"]: s for s in view["data"]["stages"]}
        undo = stages["undo"]
        self.assertEqual(undo["hashes"]["undo_after_sha256"], "a" * 64)
        self.assertEqual(undo["backup"]["name"], "game.ios.bak.2026")
        self.assertEqual(undo["backup"]["sha256"], "a" * 64)
        self.assertEqual(undo["undo_backup"], "game.ios.bak.2026")
        self.assertEqual(undo["paths"]["undo_backup"],
                         "game.ios.bak.2026")
        pairs = {(c["from"], c["to"])
                 for c in view["data"]["conversion"]}
        self.assertIn(("restored_sha256", "undo_after_sha256"), pairs)
        self.assertIn(("undo_backup_path", "undo_backup"), pairs)
        self.assertTrue(any("旧字段" in w for w in undo["warnings"]))
        self.assertTrue(any("undo 嵌套对象" in w for w in undo["warnings"]))
        self.assertNotIn("/Users",
                         json.dumps(view, ensure_ascii=False))
        # apply undone 派生 undo：undo_backup 为 dict 时顶层仍输出 basename
        rec2 = {
            "schema": "deterline.storyline-apply/v1",
            "status": "undone",
            "before_sha256": "a" * 64,
            "after_sha256": "b" * 64,
            "undo_after_sha256": "a" * 64,
            "undo_backup": {
                "name": "/Users/fake/save/game.ios.bak.dict",
                "sha256": "a" * 64,
            },
        }
        view2 = visual.build_view(_req("receipt", receipts=[rec2]))
        stages2 = {s["stage"]: s for s in view2["data"]["stages"]}
        self.assertEqual(stages2["undo"]["undo_backup"],
                         "game.ios.bak.dict")
        self.assertEqual(stages2["undo"]["backup"]["name"],
                         "game.ios.bak.dict")
        self.assertEqual(stages2["undo"]["paths"]["undo_backup"],
                         "game.ios.bak.dict")
        self.assertNotIn("/Users",
                         json.dumps(view2, ensure_ascii=False))
        explicit = {
            "schema": "deterline.storyline-undo/v1",
            "status": "ok",
            "undo_backup": {"name": "/Users/fake/game.ios.bak.x"},
        }
        view3 = visual.build_view(_req("receipt", receipts=[explicit]))
        stages3 = {s["stage"]: s for s in view3["data"]["stages"]}
        self.assertEqual(stages3["undo"]["status"], "ok")
        self.assertEqual(stages3["undo"]["undo_backup"],
                         "game.ios.bak.x")
        self.assertEqual(stages3["undo"]["backup"]["name"],
                         "game.ios.bak.x")

    def test_receipt_flag_id_only_safe_int(self):
        rec = {
            "schema": "deterline.storyline-apply/v1",
            "status": "ok",
            "evidence": "sandbox",
            "flag_id": 505,
        }
        view = visual.build_view(_req("receipt", receipts=[rec]))
        apply_stage = {s["stage"]: s for s in view["data"]["stages"]}["apply"]
        self.assertIn("flag_id=505", apply_stage["evidence"])
        self.assertFalse(any("flag_id" in w
                             for w in apply_stage["warnings"]))
        for bad in ("505", True, False, 5.5, {"x": 1}, [505],
                    "/Users/fake/secret/flag"):
            with self.subTest(bad=bad):
                bad_rec = copy.deepcopy(rec)
                bad_rec["flag_id"] = bad
                bad_view = visual.build_view(_req(
                    "receipt", receipts=[bad_rec]))
                stage = {s["stage"]: s
                         for s in bad_view["data"]["stages"]}["apply"]
                self.assertIn("flag_id=<invalid>", stage["evidence"])
                self.assertTrue(any("flag_id" in w
                                    for w in stage["warnings"]))
                self.assertNotIn("/Users",
                                 json.dumps(bad_view, ensure_ascii=False))
        none_rec = copy.deepcopy(rec)
        none_rec["flag_id"] = None
        none_view = visual.build_view(_req(
            "receipt", receipts=[none_rec]))
        none_stage = {s["stage"]: s
                      for s in none_view["data"]["stages"]}["apply"]
        self.assertFalse(any("flag_id" in ev
                             for ev in none_stage["evidence"]))
        self.assertFalse(any("flag_id" in w
                             for w in none_stage["warnings"]))

    def test_receipt_schema_known_preserved_unknown_placeholder(self):
        known = [
            ("deterline.storyline-build/v1", "build"),
            ("deterline.storyline-build/v2", "build"),
            ("deterline.storyline-apply/v1", "apply"),
            ("deterline.storyline-undo/v1", "undo"),
        ]
        for schema, stage_name in known:
            with self.subTest(schema=schema):
                view = visual.build_view(_req(
                    "receipt", receipts=[{"schema": schema}]))
                stage = {s["stage"]: s
                         for s in view["data"]["stages"]}[stage_name]
                self.assertEqual(stage["receipt_schema"], schema)
        unknowns = [
            "deterline.storyline-build/v9",
            "deterline.storyline-undo//Users/fake/x",
            "/Users/fake/secret/schema",
            "x/unknown",
        ]
        for schema in unknowns:
            with self.subTest(schema=schema):
                view = visual.build_view(_req(
                    "receipt", receipts=[{
                        "schema": schema, "stage": "build"}]))
                stage = {s["stage"]: s
                         for s in view["data"]["stages"]}["build"]
                self.assertEqual(stage["receipt_schema"],
                                 "<unknown-schema>")
                self.assertNotIn(schema, json.dumps(view,
                                                   ensure_ascii=False))
                self.assertNotIn("/Users",
                                 json.dumps(view, ensure_ascii=False))

    def test_receipt_scrub_direct_path_forms_and_safe_tokens(self):
        cases = [
            ("/Users/fake/secret root/root.ios", "root.ios"),
            ("/Users/fake/secret folder/root.ios", "root.ios"),
            ("~/secret/root.ios", "root.ios"),
            ("relative/dir/secret.ios", "secret.ios"),
            ("\\\\server\\share\\secret\\root.ios", "root.ios"),
            ("C:\\Users\\fake\\secret\\root.ios", "root.ios"),
            ("C:/Users/fake/secret/root.ios", "root.ios"),
            ("~user/secret/root.ios", "root.ios"),
        ]
        markers = ("/Users", "~/", "relative/dir", "\\\\server",
                   "C:\\\\", "fake")
        for path, basename in cases:
            with self.subTest(path=path):
                out = visual._receipt_scrub("boom at " + path + " done")
                self.assertTrue(out.startswith("boom at "), out)
                self.assertTrue(out.endswith(" done"), out)
                self.assertIn(basename, out)
                for marker in markers:
                    self.assertNotIn(marker, out)
        for token in ("<game.ios>", "<request.json>", "<workspace>", "a" * 64,
                      "N/A", "build/apply", "read/write", "sandbox/apply",
                      "storyline-apply/v1", "deterline.o7-diff/v1",
                      "deterline.storyline-build/v2",
                      "deterline.storyline-apply/v1",
                      "deterline.storyline-undo/v1"):
            self.assertEqual(visual._receipt_scrub(token), token)

    def test_receipt_scrub_directories_files_and_safe_word_preservation(self):
        dir_cases = [
            "Users/fake/", "relative/dir/", "目录/秘密", "目录/秘密/",
            "Users/fake", "relative/dir/secret folder/", "目录/秘密/子目录",
        ]
        markers = ("fake", "secret", "目录", "秘密", "relative/dir",
                   "/Users")
        for path in dir_cases:
            with self.subTest(path=path):
                out = visual._receipt_scrub(path)
                self.assertEqual(out, "<path>")
                for marker in markers:
                    self.assertNotIn(marker, out)
        file_cases = [
            ("relative/dir/secret.ios", "secret.ios"),
            ("目录/秘密/文件.txt", "文件.txt"),
            ("/Users/fake/secret folder/root.ios", "root.ios"),
            ("/Users/fake/secret root/root.ios", "root.ios"),
            ("Users/fake/config.yaml", "config.yaml"),
        ]
        for path, basename in file_cases:
            with self.subTest(path=path):
                out = visual._receipt_scrub(path)
                self.assertEqual(out, basename)
                for marker in ("fake", "目录", "秘密", "relative/dir",
                               "/Users"):
                    self.assertNotIn(marker, out)
        safe = ("N/A", "<game.ios>", "<request.json>", "<workspace>",
                "build/apply", "read/write", "sandbox/apply",
                "storyline-apply/v1", "deterline.o7-diff/v1",
                "deterline.storyline-undo/v1")
        for token in safe:
            with self.subTest(token=token):
                self.assertEqual(visual._receipt_scrub("x " + token + " y"),
                                 "x " + token + " y")
        # detail/error 中的安全词原样保留，同时路径仍被脱敏
        rec = {
            "schema": "deterline.storyline-apply/v1",
            "status": "error",
            "before_sha256": "a" * 64,
            "after_sha256": "b" * 64,
            "evidence": "sandbox/apply build/apply",
            "error": ("N/A at /Users/fake/secret root/root.ios "
                      "保持 storyline-apply/v1"),
        }
        view = visual.build_view(_req("receipt", receipts=[rec]))
        dumped = json.dumps(view, ensure_ascii=False)
        self.assertIn("N/A", dumped)
        self.assertIn("sandbox/apply", dumped)
        self.assertIn("build/apply", dumped)
        self.assertIn("storyline-apply/v1", dumped)
        self.assertIn("root.ios", dumped)
        for marker in ("/Users", "fake", "secret"):
            self.assertNotIn(marker, dumped)
        apply_stage = {s["stage"]: s
                       for s in view["data"]["stages"]}["apply"]
        joined_ev = "\n".join(apply_stage["evidence"])
        for token in ("N/A", "sandbox/apply", "build/apply",
                      "storyline-apply/v1", "root.ios"):
            self.assertIn(token, joined_ev, apply_stage["evidence"])
        # 静态 legend 不被误脱敏
        legend = {item["key"]: item["text"] for item in view["legend"]}
        self.assertEqual(legend["unknown"], "schema 不可识别或旧版回执")
        self.assertEqual(legend["error"], "回执含 error/失败状态")

    def test_receipt_nested_undo_strips_inherited_apply_fields(self):
        apply_rec = {
            "schema": "deterline.storyline-apply/v1",
            "status": "ok",
            "baseline_sha256": "a" * 64,
            "before_sha256": "a" * 64,
            "after_sha256": "b" * 64,
            "product_sha256": "b" * 64,
            "undo": {
                "restored_sha256": "a" * 64,
                "undo_backup": "game.ios.bak.nested",
            },
        }
        view = visual.build_view(_req("receipt", receipts=[apply_rec]))
        stages = {s["stage"]: s for s in view["data"]["stages"]}
        apply_stage = stages["apply"]
        undo_stage = stages["undo"]
        # apply 自身 hashes 不受影响
        self.assertEqual(apply_stage["hashes"]["baseline_sha256"], "a" * 64)
        self.assertEqual(apply_stage["hashes"]["before_sha256"], "a" * 64)
        self.assertEqual(apply_stage["hashes"]["after_sha256"], "b" * 64)
        self.assertEqual(apply_stage["hashes"]["product_sha256"], "b" * 64)
        # undo 只保留 undo_after（不继承 apply 的 schema/status/hashes）
        self.assertEqual(undo_stage["hashes"],
                         {"undo_after_sha256": "a" * 64})
        self.assertIsNone(undo_stage["receipt_schema"])
        self.assertNotEqual(undo_stage["status"], "ok",
                            "不得继承 apply 的 status=ok")
        self.assertEqual(undo_stage["backup"]["name"],
                         "game.ios.bak.nested")
        self.assertEqual(undo_stage["backup"]["sha256"], "a" * 64)
        # 若 nested undo 自带 schema/status 则保留
        own = copy.deepcopy(apply_rec)
        own["undo"] = {
            "schema": "deterline.storyline-undo/v1",
            "status": "ok",
            "restored_sha256": "a" * 64,
            "undo_backup": "game.ios.bak.own",
        }
        own_view = visual.build_view(_req("receipt", receipts=[own]))
        own_undo = {s["stage"]: s
                    for s in own_view["data"]["stages"]}["undo"]
        self.assertEqual(own_undo["receipt_schema"],
                         "deterline.storyline-undo/v1")
        self.assertEqual(own_undo["status"], "ok")
        self.assertEqual(own_undo["hashes"],
                         {"undo_after_sha256": "a" * 64})
        self.assertEqual(own_undo["backup"]["name"], "game.ios.bak.own")
        self.assertEqual(own_undo["backup"]["sha256"], "a" * 64)

    def test_receipt_output_top_level_whitelist(self):
        view = visual.build_view(_req("receipt", receipts=[{
            "schema": "deterline.storyline-build/v2",
            "product": "game.ios",
        }]))
        self.assertEqual(set(view), {
            "schema", "kind", "tool_version", "input", "warnings",
            "legend", "a11y", "data"})
        self.assertEqual(set(view["data"]), {
            "stages", "stage_order", "hash_chain", "backup_points",
            "filter", "conversion", "unknown_receipts", "notes"})


class TestBundle(unittest.TestCase):
    def test_bundle_multi_view_commands_limitations_determinism(self):
        req = _req(
            "bundle", title="演示包", requests=[
                _req("route", defn_text=PAPER_TEXT),
                _req("text", defn_text=PAPER_TEXT,
                     options={"npc": "requester"}),
            ])
        v1 = visual.build_view(req)
        v2 = visual.build_view(req)
        self.assertEqual(v1, v2)
        self.assertEqual(v1["schema"], visual.BUNDLE_SCHEMA)
        self.assertEqual(v1["kind"], "bundle")
        self.assertEqual(v1["input"]["sha256"], _sha(_canon(req)))
        self.assertEqual(len(v1["views"]), 2)
        self.assertEqual([v["kind"] for v in v1["views"]],
                         ["route", "text"])
        self.assertEqual(v1["definition_sha256"], _sha(PAPER_TEXT))
        self.assertEqual(v1["data"]["definition_sha256"], _sha(PAPER_TEXT))
        self.assertTrue(v1["commands"])
        joined = json.dumps(v1["commands"], ensure_ascii=False)
        self.assertIn("--action visual", joined)
        self.assertNotIn("/Users", json.dumps(v1, ensure_ascii=False))
        lim = " ".join(v1["limitations"])
        self.assertIn("纯 JSON", lim)
        self.assertIn("不读取", lim)
        self.assertIn("实机", lim)
        self.assertIn("待", lim)
        self.assertEqual(v1["views"], v1["data"]["views"])
        # 公开 build_bundle 等价结构
        direct = visual.build_bundle(req["requests"], title="演示包")
        self.assertEqual(direct["schema"], visual.BUNDLE_SCHEMA)
        self.assertEqual(len(direct["views"]), 2)
        self.assertEqual(direct["definition_sha256"], _sha(PAPER_TEXT))

    def test_bundle_receipt_commands_and_invalid(self):
        receipts = [
            {"schema": "deterline.storyline-build/v2",
             "baseline_sha256": "a" * 64, "product_sha256": "b" * 64},
        ]
        view = visual.build_view(_req(
            "bundle", requests=[_req("receipt", receipts=receipts)]))
        self.assertGreater(len(view["commands"]), 2)
        self.assertTrue(any(c.get("kind") == "receipt"
                            for c in view["commands"]))
        self.assertNotIn("/Users", json.dumps(view, ensure_ascii=False))
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req("bundle", requests=[]))
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req(
                "bundle", requests=[_req("bundle", requests=[])]))
        with self.assertRaises(errors.ValidationError):
            visual.build_view(_req(
                "bundle", requests=[_req("route", defn_text="bad")]))
        self.assertTrue(any("不同定义" not in w for w in view["warnings"])
                        or view["warnings"] == [])

    def test_bundle_request_limit_and_output_budget(self):
        minimal = _req("diff", structured={
            "schema": "deterline.o7-diff/v1"})
        exact = visual.build_view(_req(
            "bundle", requests=[copy.deepcopy(minimal)
                                for _ in range(visual.MAX_BUNDLE_REQUESTS)]))
        self.assertEqual(len(exact["views"]),
                         visual.MAX_BUNDLE_REQUESTS)
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "bundle", requests=[copy.deepcopy(minimal)
                                    for _ in range(
                                        visual.MAX_BUNDLE_REQUESTS + 1)]))
        msg = str(cm.exception)
        self.assertIn(str(visual.MAX_BUNDLE_REQUESTS), msg)
        self.assertIn("bundle", msg)
        self.assertIn("上限", msg)
        # mock 小预算：子视图 JSON 字节累计超限拒绝并指明预算
        with mock.patch.object(visual, "_MAX_BUNDLE_OUTPUT_BYTES", 500):
            with self.assertRaises(errors.ValidationError) as ctx:
                visual.build_view(_req(
                    "bundle", requests=[_req("route", defn_text=PAPER_TEXT)]))
            budget_msg = str(ctx.exception)
            self.assertIn("预算", budget_msg)
            self.assertIn("500", budget_msg)
        view = visual.build_view(_req(
            "bundle", requests=[_req("text", defn_text=PAPER_TEXT)]))
        limits = " ".join(view["limitations"])
        self.assertIn("预算", limits)
        self.assertIn("8MB", limits)
        self.assertIn("2 倍", limits)
        self.assertEqual(len(view["limitations"]), 4)
        # build_bundle 直调同样拒绝非有限浮点
        with self.assertRaises(errors.ValidationError):
            visual.build_bundle([_req("diff", structured={
                "schema": "deterline.o7-diff/v1",
                "counts": {"x": float("nan")}})])
        self.assertEqual(visual.MAX_BUNDLE_REQUESTS, 16)
        self.assertEqual(visual._MAX_BUNDLE_OUTPUT_BYTES, 8 * 1024 * 1024)

    def test_bundle_budget_boundary_counts_child_view_bytes(self):
        child_req = _req("route", defn_text=PAPER_TEXT)
        child_view = visual.build_view(copy.deepcopy(child_req))
        child_bytes = len(json.dumps(
            child_view, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        self.assertGreater(child_bytes, 0)
        with mock.patch.object(visual, "_MAX_BUNDLE_OUTPUT_BYTES",
                               child_bytes):
            view = visual.build_view(_req(
                "bundle", requests=[copy.deepcopy(child_req)]))
            self.assertEqual(len(view["views"]), 1)
        with mock.patch.object(visual, "_MAX_BUNDLE_OUTPUT_BYTES",
                               child_bytes - 1):
            with self.assertRaises(errors.ValidationError) as cm:
                visual.build_view(_req(
                    "bundle", requests=[copy.deepcopy(child_req)]))
            self.assertIn("预算", str(cm.exception))
            self.assertIn(str(child_bytes - 1), str(cm.exception))
        # 多子视图累加：两个 child 超限拒绝
        with mock.patch.object(visual, "_MAX_BUNDLE_OUTPUT_BYTES",
                               child_bytes + 10):
            with self.assertRaises(errors.ValidationError):
                visual.build_view(_req(
                    "bundle", requests=[copy.deepcopy(child_req),
                                        copy.deepcopy(child_req)]))

    def test_bundle_budget_rejects_at_first_child_check(self):
        valid = _req("route", defn_text=PAPER_TEXT)
        invalid = {"kind": "bogus"}
        with mock.patch.object(visual, "_MAX_BUNDLE_OUTPUT_BYTES", 500):
            with self.assertRaises(errors.ValidationError) as cm:
                visual.build_view(_req(
                    "bundle", requests=[copy.deepcopy(valid), invalid]))
        msg = str(cm.exception)
        self.assertIn("bundle.requests[0]", msg)
        self.assertIn("预算", msg)
        self.assertIn("500", msg)
        self.assertNotIn("bogus", msg,
                         "首个超预算子视图应立即拒绝，不应走到第二个子请求")

    def test_bundle_title_scrubbed_and_length_limited(self):
        child = _req("diff", structured={
            "schema": "deterline.o7-diff/v1"})
        title = "/Users/alice/private/story.yaml"
        view = visual.build_view(_req(
            "bundle", title=title, requests=[copy.deepcopy(child)]))
        self.assertEqual(view["title"], "story.yaml")
        self.assertEqual(view["data"]["title"], "story.yaml")
        dumped = json.dumps(view, ensure_ascii=False)
        self.assertNotIn("/Users", dumped)
        self.assertNotIn("alice", dumped)
        self.assertNotIn("private", dumped)
        direct = visual.build_bundle([copy.deepcopy(child)], title=title)
        self.assertEqual(direct["title"], "story.yaml")
        self.assertEqual(direct["data"]["title"], "story.yaml")
        self.assertNotIn("alice", json.dumps(direct, ensure_ascii=False))
        max_title = "t" * 200
        ok = visual.build_view(_req(
            "bundle", title=max_title, requests=[copy.deepcopy(child)]))
        self.assertEqual(ok["title"], max_title)
        with self.assertRaises(errors.ValidationError) as cm:
            visual.build_view(_req(
                "bundle", title="t" * 201,
                requests=[copy.deepcopy(child)]))
        self.assertIn("200", str(cm.exception))
        self.assertIn("title", str(cm.exception))
        with self.assertRaises(errors.ValidationError):
            visual.build_bundle([copy.deepcopy(child)], title="x" * 201)

    def test_bundle_precheck_rejects_oversized_child_before_build(self):
        route_req = _req("route", defn_text=PAPER_TEXT)
        with mock.patch.object(visual, "_build_route",
                               side_effect=AssertionError("不应构建")):
            with mock.patch.object(visual, "MAX_VISUAL_DEFN_BYTES", 64):
                with self.assertRaises(errors.ValidationError) as cm:
                    visual.build_view(_req(
                        "bundle", requests=[copy.deepcopy(route_req)]))
            msg = str(cm.exception)
            self.assertIn("bundle.requests[0].defn_text", msg)
            self.assertIn("预检", msg)
            self.assertIn("64", msg)
            with mock.patch.object(visual, "MAX_BUNDLE_REQUEST_BYTES", 64):
                with self.assertRaises(errors.ValidationError) as cm2:
                    visual.build_view(_req(
                        "bundle", requests=[copy.deepcopy(route_req)]))
            msg2 = str(cm2.exception)
            self.assertIn("bundle.requests[0] 请求体", msg2)
            self.assertIn("预检", msg2)
            self.assertIn("64", msg2)
            # 直调 build_bundle 同样在构建前预检
            with mock.patch.object(visual, "MAX_VISUAL_DEFN_BYTES", 64):
                with self.assertRaises(errors.ValidationError) as cm3:
                    visual.build_bundle([copy.deepcopy(route_req)])
            self.assertIn("预检", str(cm3.exception))


class TestVisualCli(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="deterline_visual_cli_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.paper = self.root / "defn.yaml"
        self.paper.write_text(PAPER_TEXT, encoding="utf-8")

    def _write_json(self, name, payload):
        path = self.root / name
        path.write_text(json.dumps(payload, ensure_ascii=False),
                        encoding="utf-8")
        return path

    def _run_cli(self, *argv):
        from deterline import cli as cli_mod
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.object(
                sys, "argv", ["run.py", "--action", *argv]), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                cli_mod.main()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_yaml_default_route_human_and_json(self):
        code, out, err = self._run_cli("visual", "--value", str(self.paper))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("--- visual route（det_paper_star） ---", out)
        self.assertIn("房间节点 3 / 边 4", out)
        self.assertIn("任务节点 6", out)
        code, out, err = self._run_cli(
            "visual", "--value", str(self.paper), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
        self.assertEqual(payload["kind"], "route")
        self.assertEqual(payload["data"]["patch_id"], "det_paper_star")

    def test_yaml_value2_compare(self):
        other = self.root / "other.yaml"
        other.write_text(PAPER_TEXT.replace("    code: 4\n", "    code: 5\n"),
                         encoding="utf-8")
        code, out, err = self._run_cli(
            "visual", "--value", str(self.paper), "--value2", str(other),
            "--json")
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        payload = json.loads(out)
        gd = payload["data"]["graph_diff"]
        self.assertEqual(gd["counts"]["changed_nodes"], 1)
        self.assertEqual(gd["changed_nodes"][0]["ref"], "states.delivered")
        code2, out2, err2 = self._run_cli(
            "visual", "--value", str(self.paper), "--value2", str(other))
        self.assertEqual(code2, 0)
        self.assertIn("图差异", out2)

    def test_request_json_kinds_session_diff_receipt(self):
        session_req = _req(
            "session", defn_text=PAPER_TEXT,
            trace=[{"event": "trigger", "npc": "requester", "answer": "yes"}])
        diff_req = _req(
            "diff", structured={
                "schema": "deterline.o7-diff/v1",
                "rooms": {"added": [], "removed": [], "changed": {},
                          "inst_delta": {}},
                "strings": {"ops": []},
                "instances": {"added": [], "removed": [], "moved": []},
                "code": {"added": [], "changed": [], "removed": []},
                "fonts": {"added": [], "changed": [], "removed": []},
            })
        receipt_req = _req(
            "receipt", receipts=[{
                "schema": "deterline.storyline-build/v2",
                "baseline_sha256": "a" * 64,
                "product_sha256": "b" * 64,
            }])
        for i, req in enumerate((session_req, diff_req, receipt_req)):
            path = self._write_json(f"req{i}.json", req)
            code, out, err = self._run_cli(
                "visual", "--value", str(path), "--json")
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            payload = json.loads(out)
            self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
            self.assertEqual(payload["kind"], req["kind"])
            self.assertEqual(payload["input"]["sha256"], _sha(_canon(req)))
        # 人读关键摘要字段
        code, out, err = self._run_cli(
            "visual", "--value", str(self.root / "req0.json"))
        self.assertEqual(code, 0)
        self.assertIn("--- visual session（det_paper_star） ---", out)
        self.assertIn("最终状态 accepted", out)
        code, out, err = self._run_cli(
            "visual", "--value", str(self.root / "req1.json"))
        self.assertEqual(code, 0)
        self.assertIn("matched", out)
        code, out, err = self._run_cli(
            "visual", "--value", str(self.root / "req2.json"))
        self.assertEqual(code, 0)
        self.assertIn("指纹链", out)

    def test_text_and_room_human_summaries(self):
        for kind, key in (("text", "溢出"), ("room", "synthetic_default")):
            path = self._write_json(f"{kind}.json", _req(
                kind, defn_text=PAPER_TEXT))
            code, out, err = self._run_cli(
                "visual", "--value", str(path))
            self.assertEqual(code, 0, err)
            self.assertIn(f"--- visual {kind}", out)
            self.assertIn(key, out)

    def test_missing_value_and_bad_json_json_mode(self):
        code, out, err = self._run_cli("visual")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("✗ visual 拒绝:", err)
        self.assertIn("--value", err)
        code, out, err = self._run_cli("visual", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
        self.assertIn("error", payload)
        self.assertIn("--value", payload["error"])
        bad = self.root / "bad.json"
        bad.write_text("{bad", encoding="utf-8")
        code, out, err = self._run_cli(
            "visual", "--value", str(bad), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
        self.assertIn("JSON", payload["error"])
        code, out, err = self._run_cli("visual", "--value", str(bad))
        self.assertEqual(code, 1)
        self.assertIn("✗ visual 拒绝:", err)
        # JSON 但不是请求对象
        not_req = self.root / "not_req.json"
        not_req.write_text('{"x": 1}', encoding="utf-8")
        code, out, err = self._run_cli(
            "visual", "--value", str(not_req), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("schema/kind", json.loads(out)["error"])
        # 缺失文件
        code, out, err = self._run_cli(
            "visual", "--value", str(self.root / "missing.json"), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("文件不存在", json.loads(out)["error"])
        # JSON route 请求用 --value2 补 defn_text_b
        route_path = self._write_json("route.json", _req(
            "route", defn_text=PAPER_TEXT))
        other = self.root / "other.yaml"
        other.write_text(PAPER_TEXT.replace("    code: 4\n", "    code: 5\n"),
                         encoding="utf-8")
        code, out, err = self._run_cli(
            "visual", "--value", str(route_path), "--value2", str(other),
            "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["data"]["graph_diff"]["counts"]
                         ["changed_nodes"], 1)


class _HttpMixin:
    def _start_server(self):
        from deterline.workbench import server as wb_server
        self.http_server = wb_server.create_server(
            wb_server.WorkbenchState(None), port=0)
        self.port = self.http_server.server_address[1]
        self.http_thread = threading.Thread(
            target=self.http_server.serve_forever, daemon=True)
        self.http_thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.http_server.shutdown()
        self.http_server.server_close()
        self.http_thread.join(timeout=5)
        self.assertFalse(self.http_thread.is_alive())

    def _http(self, path, method="GET", body=None, headers=None):
        import http.client
        data = None
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs = {}
        if data is not None:
            hdrs["Content-Type"] = "application/json; charset=utf-8"
        for k, v in (headers or {}).items():
            hdrs[k] = v
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=data, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            status = resp.status
            resp_headers = dict(resp.getheaders())
        finally:
            conn.close()
        payload = None
        if raw:
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                payload = None
        return status, resp_headers, payload, raw

    def _raw_http(self, raw_request: bytes, timeout=5):
        sock = socket.create_connection(("127.0.0.1", self.port),
                                        timeout=timeout)
        try:
            sock.sendall(raw_request)
            sock.shutdown(socket.SHUT_WR)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            sock.close()
        raw = b"".join(chunks)
        head, _sep, body = raw.partition(b"\r\n\r\n")
        status = int(head.split(b"\r\n", 1)[0].split()[1])
        payload = None
        if body:
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                payload = None
        return status, head.decode("iso-8859-1"), payload, raw


class TestVisualHttp(_HttpMixin, unittest.TestCase):
    V1_TEXT = """schema: deterline.storyline/v1
patch_id: det_v1_visual
room: room_ruins1
flag_id: 600
cjk: false
npc:
  object: obj_npc_marker
  x: 100
  y: 200
  prompt: "* Hello?& &         Yes         No      \\\\C "
  yes_text: "* yes/%%"
  no_text: "* no/%%"
  yes_goto: "room_x"
  yes_item: 48
"""

    def setUp(self):
        from deterline.workbench import core
        self.core = core
        self._start_server()

    def test_meta_visual_metadata(self):
        status, _h, payload, _r = self._http("/api/meta")
        self.assertEqual(status, 200)
        vis = payload["visual"]
        self.assertEqual(vis["schema"], visual.VISUAL_SCHEMA)
        self.assertEqual(vis["request_schema"], visual.REQUEST_SCHEMA)
        self.assertEqual(vis["bundle_schema"], visual.BUNDLE_SCHEMA)
        self.assertEqual(vis["views"], list(visual.VIEW_KINDS))
        self.assertEqual(set(vis["kinds"]), set(visual.REQUEST_KINDS))
        self.assertTrue({"route", "room", "session", "text", "diff",
                         "receipt", "bundle"} <= set(vis["kinds"]))

    def test_post_visual_defn_text_and_same_source(self):
        req = _req("route", defn_text=PAPER_TEXT)
        status, _h, payload, _r = self._http(
            "/api/visual", method="POST", body=req)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        expected = visual.build_view(req)
        got = {k: v for k, v in payload.items() if k != "ok"}
        self.assertEqual(got, expected)
        # 只读接口不需要 X-Deterline-Workbench 头（默认未带）

    def test_post_visual_model_replacement(self):
        req = _req("route", model=self.core.DEMO_MODEL)
        status, _h, payload, _r = self._http(
            "/api/visual", method="POST", body=req)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        expected = visual.build_view(_req(
            "route", defn_text=self.core.DEMO_TEXT))
        self.assertEqual({k: v for k, v in payload.items() if k != "ok"},
                         expected)
        self.assertNotIn("model", json.dumps(payload["data"]))

    def test_post_visual_v1_and_invalid_model_400(self):
        v1_model = self.core.validate_definition(
            self.V1_TEXT)["model"]
        status, _h, payload, _r = self._http(
            "/api/visual", method="POST",
            body=_req("route", model=v1_model))
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "read_only")
        for bad_model in (
            {"schema": "deterline.storyline/v2", "patch_id": "det_bad"},
            123,
            {"schema": "deterline.storyline/v2", "patch_id": "det_bad",
             "rooms": {"a": "x"}, "npcs": {}, "order": []},
        ):
            with self.subTest(bad_model=bad_model):
                status, _h, payload, _r = self._http(
                    "/api/visual", method="POST",
                    body=_req("route", model=bad_model))
                self.assertEqual(status, 400)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertTrue(payload["code"])

    def test_post_visual_bad_requests_400(self):
        cases = [
            ({"schema": visual.REQUEST_SCHEMA, "kind": "nope"},
             "validation"),
            ({}, "validation"),
            ({"schema": visual.REQUEST_SCHEMA, "kind": "route"},
             "validation"),
            (b"{bad", "invalid_json"),
            ([1, 2], "invalid_request"),
        ]
        for body, expected_code in cases:
            with self.subTest(body=body):
                status, _h, payload, _r = self._http(
                    "/api/visual", method="POST", body=body)
                self.assertEqual(status, 400)
                self.assertEqual(payload["ok"], False)
                self.assertTrue(payload["error"])
                self.assertEqual(payload["code"], expected_code)

    def test_post_visual_origin_and_host_rejected(self):
        req = _req("route", defn_text=PAPER_TEXT)
        for origin in ("http://evil.example", "null",
                       f"http://evil.example:{self.port}"):
            with self.subTest(origin=origin):
                status, _h, payload, _r = self._http(
                    "/api/visual", method="POST", body=req,
                    headers={"Origin": origin})
                self.assertEqual(status, 403)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["code"], "invalid_origin")
        body = json.dumps(req).encode("utf-8")
        raw = (b"POST /api/visual HTTP/1.1\r\n"
               b"Host: evil.example\r\n"
               b"Content-Type: application/json\r\n"
               + f"Content-Length: {len(body)}\r\n".encode()
               + b"Connection: close\r\n\r\n" + body)
        status, _head, payload, _raw = self._raw_http(raw)
        self.assertEqual(status, 403)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "invalid_host")

    def test_post_visual_bundle_with_top_model(self):
        req = _req(
            "bundle", title="模型包", model=self.core.DEMO_MODEL,
            requests=[{"kind": "route"}, {"kind": "text"}])
        status, _h, payload, _r = self._http(
            "/api/visual", method="POST", body=req)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["schema"], visual.BUNDLE_SCHEMA)
        self.assertEqual(payload["kind"], "bundle")
        self.assertEqual(len(payload["views"]), 2)
        sha = _sha(self.core.DEMO_TEXT)
        self.assertEqual(payload["definition_sha256"], sha)
        for view in payload["views"]:
            self.assertEqual(view["input"]["defn_sha256"], sha)
        def _has_model_key(value):
            if isinstance(value, dict):
                if "model" in value:
                    return True
                return any(_has_model_key(v) for v in value.values())
            if isinstance(value, list):
                return any(_has_model_key(v) for v in value)
            return False
        self.assertFalse(_has_model_key(payload),
                         "顶层/子视图不得回显请求 model 字段（camera_model "
                         "等视图字段除外）")
        self.assertNotIn('"model":', json.dumps(payload))
        # 子请求自带 model 覆盖顶层缺省
        req2 = _req(
            "bundle", model=self.core.DEMO_MODEL,
            requests=[{"kind": "route",
                       "model": copy.deepcopy(self.core.DEMO_MODEL)}])
        status2, _h2, payload2, _r2 = self._http(
            "/api/visual", method="POST", body=req2)
        self.assertEqual(status2, 200)
        self.assertTrue(payload2["ok"])
        self.assertEqual(payload2["views"][0]["input"]["defn_sha256"], sha)

    def test_get_visual_not_allowed_404(self):
        status, _h, payload, _r = self._http("/api/visual")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "not_found")


class TestVisualRegistrationAndDocs(unittest.TestCase):
    def test_registered_in_actions_and_dispatch(self):
        import deterline.command_handlers as handlers
        from deterline import cli as cli_mod
        self.assertIn("visual", handlers.COMMANDS)
        self.assertEqual(set(handlers.COMMANDS["visual"]), {"any"})
        self.assertIn("visual", cli_mod.ACTION_CHOICES)
        args = types.SimpleNamespace(value="v.yaml", value2="b.yaml",
                                     json=True)
        with mock.patch.object(handlers.visual, "cmd_visual",
                               return_value=0) as fake:
            self.assertIsNone(handlers._visual_any(args, None, None))
            fake.assert_called_once_with(
                "v.yaml", value2="b.yaml", json_out=True)
        with mock.patch.object(handlers.visual, "cmd_visual",
                               return_value=3):
            with self.assertRaises(SystemExit) as ctx:
                handlers._visual_any(args, None, None)
            self.assertEqual(ctx.exception.code, 3)

    def test_cmd_wrapper_signature_and_behavior(self):
        from deterline.cmds import visual as visual_cmd
        import inspect
        sig = inspect.signature(visual_cmd.cmd_visual)
        self.assertEqual(list(sig.parameters), ["value", "value2", "json_out"])
        defaults = {k: p.default for k, p in sig.parameters.items()}
        self.assertEqual(defaults, {"value": None, "value2": None,
                                    "json_out": False})
        root = Path(tempfile.mkdtemp(prefix="deterline_visual_wrap_"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        p = root / "defn.yaml"
        p.write_text(PAPER_TEXT, encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = visual_cmd.cmd_visual(str(p), json_out=True)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["kind"], "route")

    def test_commands_json_has_visual_and_gen_docs_check(self):
        data = json.loads(
            (REPO / "scripts" / "commands.json").read_text(encoding="utf-8"))
        actions = {c["action"]: c for c in data["commands"]}
        self.assertIn("visual", actions)
        entry = actions["visual"]
        self.assertEqual(entry["group"], "author")
        self.assertEqual(entry["verify"], "static")
        self.assertTrue(entry["example"].startswith("visual"))
        notes = " ".join(entry.get("notes", []))
        for token in ("deterline.visual/v1", "deterline.visual-request/v1",
                      "deterline.visual-bundle/v1", "route", "room",
                      "session", "text", "diff", "receipt", "bundle",
                      "UTMT", "basename"):
            self.assertIn(token, notes)
        tools = str(REPO / "tools")
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import gen_docs
        self.assertEqual(gen_docs.check(), [])


if __name__ == "__main__":
    unittest.main()
