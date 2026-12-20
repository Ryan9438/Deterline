"""D02 本地作者工作台测试：core 纯函数 + HTTP 边界 + CLI 路由接线。

约束：全部文件操作使用 tempfile；demo/file/project 模式均不接触真实存档、
Steam 目录或游戏文件；HTTP 服务仅绑定 127.0.0.1。
"""

import copy
import hashlib
import json
import socket
import sys
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path
import http.client

from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import errors, storyline, transactions  # noqa: E402
from deterline.cmds import workbench as workbench_cmd  # noqa: E402
from deterline.workbench import core  # noqa: E402
from deterline.workbench import server as wb_server  # noqa: E402

SAMPLE_MAIN = REPO / "samples" / "zhi_x" / "defn_v2_main.yaml"

V1_TEXT = """schema: deterline.storyline/v1
patch_id: det_v1_demo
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


def _minimal_v2(**overrides) -> str:
    fields = {
        "schema": storyline.DEFN_SCHEMA_V2,
        "patch_id": "det_test_min",
        "rooms": {"a": "room_ruins1"},
        "npcs": {
            "n": {
                "room": "a",
                "object": "obj_npc_marker",
                "x": 100,
                "y": 200,
                "prompt": "* Hello./%%",
            }
        },
        "order": ["npc:n"],
    }
    fields.update(overrides)
    lines = ["schema: '%s'" % fields["schema"],
             "patch_id: '%s'" % fields["patch_id"]]
    if "flag_id" in fields:
        lines.append("flag_id: %d" % fields["flag_id"])
    if "cjk" in fields:
        lines.append("cjk: %s" % ("true" if fields["cjk"] else "false"))
    lines.append("rooms:")
    for alias, name in fields["rooms"].items():
        lines.append("  %s: '%s'" % (alias, name))
    lines.append("npcs:")
    npcs = fields.get("npcs", {})
    for nid, spec in npcs.items():
        lines.append("  %s:" % nid)
        for key in ("room", "object", "x", "y", "range", "prompt",
                    "yes_text", "no_text", "once"):
            if key not in spec:
                continue
            value = spec[key]
            if key in ("x", "y", "range"):
                lines.append("    %s: %d" % (key, value))
            elif key == "once":
                lines.append("    %s: %s" % (key, "true" if value else "false"))
            else:
                lines.append("    %s: '%s'" % (key, str(value).replace("'", "''")))
    if "doors" in fields:
        lines.append("doors:")
        for did, spec in fields["doors"].items():
            lines.append("  %s:" % did)
            for key in ("from", "to", "x", "y", "spawn_x", "spawn_y"):
                value = spec[key]
                if key in ("from", "to"):
                    lines.append("    %s: '%s'" % (key, value))
                else:
                    lines.append("    %s: %d" % (key, value))
    lines.append("order:")
    for ref in fields.get("order", []):
        lines.append("  - '%s'" % ref)
    return "\n".join(lines) + "\n"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _http(port, path, method="GET", body=None, headers=None):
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
    for key, value in (headers or {}).items():
        hdrs[key] = value
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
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


def _raw_http(port, raw_request: bytes, timeout=5):
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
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


def _json_mutator(mutator, base=None):
    model = copy.deepcopy(base if base is not None else core.DEMO_MODEL)
    mutator(model)
    return model


class _ServerMixin:
    def _start_server(self, state=None):
        self.http_server = wb_server.create_server(state, port=0)
        self.port = self.http_server.server_address[1]
        self.http_thread = threading.Thread(
            target=self.http_server.serve_forever, daemon=True)
        self.http_thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.http_server.shutdown()
        self.http_server.server_close()
        self.http_thread.join(timeout=5)
        self.assertFalse(self.http_thread.is_alive(),
                         "HTTP 服务线程必须在 shutdown/close 后退出")


class TestWorkbenchCore(unittest.TestCase):
    def test_demo_serialize_validate_roundtrip(self):
        text = core.serialize_definition(core.DEMO_MODEL)
        self.assertEqual(text, core.DEMO_TEXT)
        result = core.validate_definition(text)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["version"], "v2")
        self.assertEqual(result["schema"], storyline.DEFN_SCHEMA_V2)
        self.assertEqual(result["stage"], "complete")
        self.assertEqual(core.normalize_model_for_compare(core.DEMO_MODEL),
                         core.normalize_model_for_compare(result["model"]))
        self.assertEqual(core.serialize_definition(result["model"]), text)

    def test_sample_with_comments_roundtrip_semantically_equal(self):
        sample = SAMPLE_MAIN.read_text(encoding="utf-8")
        result = core.validate_definition(sample)
        self.assertTrue(result["ok"], result["errors"])
        text = core.serialize_definition(result["model"])
        self.assertNotIn("# 16 号计划包", text)
        again = core.validate_definition(text)
        self.assertTrue(again["ok"], again["errors"])
        self.assertEqual(core.normalize_model_for_compare(result["model"]),
                         core.normalize_model_for_compare(again["model"]))

    def test_invalid_yaml_error_code_and_field(self):
        result = core.validate_definition(
            "schema: deterline.storyline/v2\n\trooms: x\n")
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "yaml")
        error = result["errors"][0]
        self.assertEqual(error["code"], "yaml")
        self.assertIn("field", error)
        self.assertIsNone(error["field"])
        self.assertIn("第 2 行", error["message"])
        self.assertEqual(len(result["defn_sha256"]), 64)

    def test_unknown_schema_error_code_and_field(self):
        result = core.validate_definition(
            "schema: deterline.storyline/v99\npatch_id: abc\n")
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "schema")
        error = result["errors"][0]
        self.assertEqual(error["code"], "schema")
        self.assertEqual(error["field"], "schema")
        self.assertIn("版本漂移", error["message"])

    def test_missing_required_field_error_code_and_field(self):
        # 直接构造缺少 order 的 v2 文本
        text = _minimal_v2().split("order:")[0]
        result = core.validate_definition(text)
        self.assertFalse(result["ok"])
        error = result["errors"][0]
        self.assertEqual(error["code"], "shape")
        self.assertEqual(error["field"], "order")
        self.assertIn("缺少必需字段", error["message"])

    def test_flag_out_of_range_error_code_and_field(self):
        result = core.validate_definition(_minimal_v2(flag_id=513))
        self.assertFalse(result["ok"])
        error = result["errors"][0]
        self.assertEqual(error["code"], "contract")
        self.assertEqual(error["field"], "flag_id")
        self.assertIn("0-512", error["message"])

    def test_newline_in_string_rejected_by_serializer(self):
        model = core.DEMO_MODEL.copy()
        model["npcs"] = {
            "greeter": {
                "room": "hall",
                "object": "obj_npc_marker",
                "x": 160,
                "y": 200,
                "range": 60,
                "prompt": "* line1\nline2/%%",
                "yes_text": "* yes/%%",
                "no_text": "* no/%%",
                "once": True,
            }
        }
        model["order"] = ["npc:greeter"]
        model["doors"] = {}
        model.pop("states", None)
        with self.assertRaises(errors.ValidationError) as ctx:
            core.serialize_definition(model)
        message = str(ctx.exception)
        self.assertIn("换行符", message)
        self.assertIn("npcs.greeter.prompt", message)

    def test_newline_in_yaml_draft_is_rejected(self):
        text = _minimal_v2().replace(
            "    prompt: '* Hello./%%'",
            "    prompt: '* line1\nline2/%%'")
        result = core.validate_definition(text)
        self.assertFalse(result["ok"])
        self.assertEqual(result["errors"][0]["code"], "yaml")

    def test_v1_read_only_and_migration_preview(self):
        result = core.validate_definition(V1_TEXT)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["version"], "v1")
        self.assertEqual(result["schema"], storyline.DEFN_SCHEMA)
        self.assertTrue(result["read_only"])
        migration = result["migration"]
        self.assertTrue(migration["available"])
        self.assertEqual(migration["target_schema"], storyline.DEFN_SCHEMA_V2)
        self.assertEqual(migration["source_schema"], storyline.DEFN_SCHEMA)
        self.assertTrue(migration["notes"])
        warnings = migration["warnings"]
        self.assertTrue(any("v2 无对应字段" in warning for warning in warnings))
        self.assertTrue(any("不在 v2 可读写边界" in warning for warning in warnings))
        self.assertIn("schema: 'deterline.storyline/v2'", migration["text"])
        self.assertIn("main: 'room_ruins1'", migration["text"])
        self.assertEqual(migration["text"],
                         core.serialize_definition(migration["model"]))
        migrated = core.validate_definition(migration["text"])
        self.assertTrue(migrated["ok"], migrated["errors"])
        self.assertNotIn("flag_id", migrated["model"])

    def test_states_initial_empty_spec_uses_bare_key(self):
        text = core.serialize_definition(core.DEMO_MODEL)
        self.assertIn("\n  idle:\n", "\n" + text)
        self.assertNotIn("idle: null", text)
        result = core.validate_definition(text)
        self.assertTrue(result["ok"], result["errors"])
        states = result["model"]["states"]
        self.assertEqual(states["initial"], "idle")
        self.assertIsNone(states["idle"])

    def test_serialize_accepts_omitted_states_but_rejects_empty_states(self):
        model = copy.deepcopy(core.DEMO_MODEL)
        model["states"] = {}
        with self.assertRaises(errors.ValidationError) as ctx:
            core.serialize_definition(model)
        exc = ctx.exception
        self.assertEqual(getattr(exc, "field", None), "states")
        self.assertEqual(getattr(exc, "code", None), "shape")
        self.assertIn("非空映射", str(exc))
        # 合法省略 states 仍可通过并与回读语义一致
        model.pop("states")
        text = core.serialize_definition(model)
        self.assertNotIn("states:", text)
        result = core.validate_definition(text)
        self.assertTrue(result["ok"], result["errors"])
        self.assertNotIn("states", result["model"])
        self.assertEqual(
            core.normalize_model_for_compare(model),
            core.normalize_model_for_compare(result["model"]))

    def test_supported_formats_and_resource_catalog(self):
        formats = core.supported_formats()
        self.assertEqual([f["version"] for f in formats], ["v2", "v1", "other"])
        self.assertEqual(formats[1]["mode"], "read-only-migration")
        ids = {item["id"] for item in core.RESOURCE_CATALOG}
        self.assertIn("obj_npc_marker", ids)
        self.assertIn("room_demo_hall", ids)

    def test_validate_non_string_rejected(self):
        result = core.validate_definition(None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["errors"][0]["code"], "shape")
        self.assertEqual(result["stage"], "shape")

    def test_serialize_rejects_unknown_fields_even_with_none(self):
        cases = [
            ("top null", lambda m: m.__setitem__("bogus", None), "bogus",
             "未知字段"),
            ("top value", lambda m: m.__setitem__("bogus", 1), "bogus",
             "未知字段"),
            ("npc null", lambda m: m["npcs"]["greeter"].__setitem__(
                "bogus", None), "npcs.greeter.bogus", "未知字段"),
            ("npc value", lambda m: m["npcs"]["greeter"].__setitem__(
                "bogus", 1), "npcs.greeter.bogus", "未知字段"),
            ("rooms null", lambda m: m["rooms"].__setitem__("extra", None),
             "rooms.extra", "不得为 null"),
            ("door null", lambda m: m["doors"]["to_garden"].__setitem__(
                "bogus", None), "doors.to_garden.bogus", "未知字段"),
            ("door value", lambda m: m["doors"]["to_garden"].__setitem__(
                "bogus", 1), "doors.to_garden.bogus", "未知字段"),
            ("state null", lambda m: m["states"]["talking"].__setitem__(
                "bogus", None), "states.talking.bogus", "未知字段"),
            ("enter null", lambda m: m["states"]["talking"]["enter"].__setitem__(
                "bogus", None), "states.talking.enter.bogus", "未知字段"),
            ("enter value", lambda m: m["states"]["talking"]["enter"].__setitem__(
                "bogus", 1), "states.talking.enter.bogus", "未知字段"),
        ]
        for label, mutate, expected_field, marker in cases:
            with self.subTest(label):
                model = _json_mutator(mutate)
                with self.assertRaises(errors.ValidationError) as ctx:
                    core.serialize_definition(model)
                exc = ctx.exception
                self.assertEqual(getattr(exc, "field", None), expected_field)
                self.assertEqual(getattr(exc, "code", None), "shape")
                self.assertIn(marker, str(exc))

    def test_serialize_rejects_illegal_nulls(self):
        cases = [
            ("enter", lambda m: m["states"]["talking"].__setitem__(
                "enter", None), "states.talking.enter"),
            ("answer", lambda m: m["states"]["talking"]["enter"].__setitem__(
                "answer", None), "states.talking.enter.answer"),
            ("initial", lambda m: m["states"].__setitem__(
                "initial", None), "states.initial"),
            ("persistence", lambda m: m["states"].__setitem__(
                "persistence", None), "states.persistence"),
            ("require", lambda m: m["states"]["talking"].__setitem__(
                "require", None), "states.talking.require"),
            ("npc prompt", lambda m: m["npcs"]["greeter"].__setitem__(
                "prompt", None), "npcs.greeter.prompt"),
            ("door x", lambda m: m["doors"]["to_garden"].__setitem__(
                "x", None), "doors.to_garden.x"),
            ("flag null", lambda m: m.__setitem__(
                "flag_id", None), "flag_id"),
            ("order null", lambda m: m.__setitem__("order", None), "order"),
        ]
        for label, mutate, expected_field in cases:
            with self.subTest(label):
                model = _json_mutator(mutate)
                with self.assertRaises(errors.ValidationError) as ctx:
                    core.serialize_definition(model)
                exc = ctx.exception
                self.assertEqual(getattr(exc, "field", None), expected_field)
                self.assertEqual(getattr(exc, "code", None), "shape")
                self.assertIn("null", str(exc))

    def test_serialize_rejects_empty_non_initial_state_spec(self):
        for label, value in (("none", None), ("empty", {})):
            with self.subTest(label):
                model = _json_mutator(
                    lambda m: m["states"].__setitem__("talking", value))
                with self.assertRaises(errors.ValidationError) as ctx:
                    core.serialize_definition(model)
                self.assertEqual(
                    getattr(ctx.exception, "field", None), "states.talking")

    def test_serialize_accepts_initial_empty_spec_and_omitted_persistence(self):
        model = copy.deepcopy(core.DEMO_MODEL)
        model["states"].pop("persistence")
        model["states"]["idle"] = {}
        text = core.serialize_definition(model)
        self.assertNotIn("persistence", text)
        result = core.validate_definition(text)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["model"]["states"]["persistence"], "session")
        self.assertEqual(
            core.normalize_model_for_compare(model),
            core.normalize_model_for_compare(result["model"]))
        materialized = core.serialize_definition(result["model"])
        self.assertIn("persistence: 'session'", materialized)
        result2 = core.validate_definition(materialized)
        self.assertTrue(result2["ok"], result2["errors"])
        self.assertEqual(core.serialize_definition(result2["model"]),
                         materialized)
        # 归一化保留键集：显式 null 不能被清理成“相等”
        dirty = copy.deepcopy(model)
        dirty["states"]["talking"]["enter"]["answer"] = None
        self.assertNotEqual(
            core.normalize_model_for_compare(dirty),
            core.normalize_model_for_compare(result["model"]))
        # 再导出仍是同一语义
        again = core.validate_definition(core.serialize_definition(
            result["model"]))
        self.assertTrue(again["ok"], again["errors"])
        self.assertEqual(
            core.normalize_model_for_compare(result["model"]),
            core.normalize_model_for_compare(again["model"]))

    def test_serialize_v1_rejects_unknown_and_null_fields(self):
        v1 = core.validate_definition(V1_TEXT)["model"]
        for label, mutate, expected_field in [
            ("top unknown null", lambda m: m.__setitem__("bogus", None),
             "bogus"),
            ("npc unknown null", lambda m: m["npc"].__setitem__(
                "bogus", None), "npc.bogus"),
            ("npc null", lambda m: m["npc"].__setitem__(
                "prompt", None), "npc.prompt"),
        ]:
            with self.subTest(label):
                model = copy.deepcopy(v1)
                mutate(model)
                with self.assertRaises(errors.ValidationError) as ctx:
                    core.serialize_definition(model)
                self.assertEqual(
                    getattr(ctx.exception, "field", None), expected_field)
                self.assertEqual(getattr(ctx.exception, "code", None), "shape")

    def test_validate_states_error_field_mapping(self):
        base = (
            "schema: 'deterline.storyline/v2'\n"
            "patch_id: 'det_test'\n"
            "flag_id: 500\n"
            "rooms:\n"
            "  a: 'room_ruins1'\n"
            "npcs:\n"
            "  n:\n"
            "    room: a\n"
            "    object: 'obj'\n"
            "    x: 1\n"
            "    y: 2\n"
            "    prompt: '* hi/%%'\n"
            "order:\n"
            "  - 'npc:n'\n"
        )
        persistence_flag = core.validate_definition(base + (
            "states:\n"
            "  persistence: flag\n"
            "  initial: idle\n"
            "  idle:\n"
            "  talk:\n"
            "    enter:\n"
            "      npc: n\n"
        ))
        self.assertFalse(persistence_flag["ok"])
        self.assertEqual(persistence_flag["errors"][0]["field"], "states")
        self.assertIn("persistence=flag", persistence_flag["errors"][0]["message"])
        empty_state = core.validate_definition(base + (
            "states:\n"
            "  initial: idle\n"
            "  idle:\n"
            "  foo:\n"
        ))
        self.assertFalse(empty_state["ok"])
        error = empty_state["errors"][0]
        self.assertEqual(error["field"], "states.foo")
        self.assertEqual(error["code"], "shape")
        self.assertIn("规格不能为空", error["message"])


class TestHttpDemoBoundary(_ServerMixin, unittest.TestCase):
    def setUp(self):
        self._start_server(wb_server.WorkbenchState(None))

    def test_meta_payload(self):
        status, _headers, payload, _raw = _http(self.port, "/api/meta")
        self.assertEqual(status, 200)
        self.assertEqual(payload["schema"], "workbench")
        self.assertEqual(payload["session_schema"], core.SESSION_SCHEMA)
        self.assertTrue(payload["tool_version"])
        self.assertEqual(payload["project"]["mode"], "demo")
        self.assertFalse(payload["project"]["writable"])
        self.assertEqual(payload["demo_model"]["schema"], storyline.DEFN_SCHEMA_V2)
        self.assertEqual(payload["demo_text"], core.DEMO_TEXT)
        self.assertTrue(payload["resource_catalog"])
        self.assertEqual([f["version"] for f in payload["formats"]],
                         ["v2", "v1", "other"])
        self.assertIn("v2_npc", payload["fields"])
        self.assertEqual(payload["limits"]["v2_flag_range"], [0, 512])

    def test_project_endpoint_demo(self):
        status, _headers, payload, _raw = _http(self.port, "/api/project")
        self.assertEqual(status, 200)
        self.assertEqual(payload["mode"], "demo")
        self.assertEqual(payload["files"], [])
        self.assertIsNone(payload["active"])

    def test_demo_endpoint(self):
        status, _headers, payload, _raw = _http(self.port, "/api/demo")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["text"], core.DEMO_TEXT)

    def test_validate_endpoint(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/validate", method="POST",
            body={"text": core.DEMO_TEXT})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["version"], "v2")
        status, _headers, payload, _raw = _http(
            self.port, "/api/validate", method="POST",
            body={"text": "schema: [bad\n"})
        self.assertEqual(status, 200)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["errors"][0]["code"], "yaml")

    def test_export_endpoint(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/export", method="POST",
            body={"model": core.DEMO_MODEL})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"], payload.get("errors"))
        self.assertEqual(payload["text"], core.DEMO_TEXT)
        self.assertEqual(payload["stage"], "complete")

    def test_demo_mode_rejects_read_and_write(self):
        status, _headers, payload, _raw = _http(self.port, "/api/file")
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "demo_mode")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=demo.yaml")
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "demo_mode")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=demo.yaml", method="POST",
            body={"text": core.DEMO_TEXT},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "demo_mode")
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])

    def test_export_rejects_unknown_and_null_fields(self):
        cases = [
            ("top bogus null", lambda m: m.__setitem__("bogus", None), "bogus"),
            ("top bogus value", lambda m: m.__setitem__("bogus", 1), "bogus"),
            ("npc bogus null", lambda m: m["npcs"]["greeter"].__setitem__(
                "bogus", None), "npcs.greeter.bogus"),
            ("rooms extra null", lambda m: m["rooms"].__setitem__(
                "extra", None), "rooms.extra"),
            ("state bogus null", lambda m: m["states"]["talking"].__setitem__(
                "bogus", None), "states.talking.bogus"),
            ("enter bogus null", lambda m: m["states"]["talking"]["enter"].__setitem__(
                "bogus", None), "states.talking.enter.bogus"),
            ("answer null", lambda m: m["states"]["talking"]["enter"].__setitem__(
                "answer", None), "states.talking.enter.answer"),
            ("enter null", lambda m: m["states"]["talking"].__setitem__(
                "enter", None), "states.talking.enter"),
            ("initial null", lambda m: m["states"].__setitem__(
                "initial", None), "states.initial"),
        ]
        for label, mutate, expected_field in cases:
            with self.subTest(label):
                status, _headers, payload, _raw = _http(
                    self.port, "/api/export", method="POST",
                    body={"model": _json_mutator(mutate)})
                self.assertEqual(status, 200)
                self.assertFalse(payload["ok"])
                self.assertIsNone(payload["text"])
                self.assertTrue(payload["error"])
                error = payload["errors"][0]
                self.assertEqual(error["field"], expected_field)
                self.assertEqual(error["code"], "shape")

    def test_export_accepts_omitted_persistence(self):
        model = copy.deepcopy(core.DEMO_MODEL)
        model["states"].pop("persistence")
        model["states"]["idle"] = {}
        status, _headers, payload, _raw = _http(
            self.port, "/api/export", method="POST", body={"model": model})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"], payload.get("errors"))
        result = core.validate_definition(payload["text"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["model"]["states"]["persistence"], "session")
        self.assertEqual(
            core.normalize_model_for_compare(model),
            core.normalize_model_for_compare(result["model"]))

    def test_export_rejects_empty_states_mapping(self):
        model = copy.deepcopy(core.DEMO_MODEL)
        model["states"] = {}
        status, _headers, payload, _raw = _http(
            self.port, "/api/export", method="POST", body={"model": model})
        self.assertEqual(status, 200)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["text"])
        self.assertTrue(payload["error"])
        error = payload["errors"][0]
        self.assertEqual(error["field"], "states")
        self.assertEqual(error["code"], "shape")
        self.assertIn("非空映射", error["message"])
        # 省略 states 仍正常导出
        omitted = copy.deepcopy(core.DEMO_MODEL)
        omitted.pop("states")
        status, _headers, payload, _raw = _http(
            self.port, "/api/export", method="POST", body={"model": omitted})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"], payload.get("errors"))
        self.assertNotIn("states:", payload["text"])
        self.assertTrue(core.validate_definition(payload["text"])["ok"])

    def test_demo_errors_have_unified_error_body(self):
        cases = [
            ("GET", "/api/nope", None, None, "not_found"),
            ("POST", "/api/nope", {"text": core.DEMO_TEXT},
             {"X-Deterline-Workbench": "1"}, "not_found"),
            ("GET", "/api/file", None, None, "demo_mode"),
            ("POST", "/api/file?name=demo.yaml", {"text": core.DEMO_TEXT},
             {"X-Deterline-Workbench": "1"}, "demo_mode"),
        ]
        for method, path, body, headers, expected_code in cases:
            with self.subTest((method, path)):
                status, _headers, payload, _raw = _http(
                    self.port, path, method=method, body=body,
                    headers=headers)
                self.assertGreaterEqual(status, 400)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertEqual(payload["code"], expected_code)

    def test_request_errors_have_stable_codes(self):
        cases = [
            ("POST", "/api/validate", b"{bad", None, 400, "invalid_json"),
            ("POST", "/api/validate", b"", None, 400, "invalid_json"),
            ("POST", "/api/validate", [1, 2], None, 400, "invalid_request"),
            ("POST", "/api/validate", {}, None, 400, "invalid_request"),
            ("POST", "/api/export", {}, None, 400, "invalid_request"),
        ]
        for method, path, body, headers, expected_status, expected_code in cases:
            with self.subTest((path, body)):
                status, _headers, payload, _raw = _http(
                    self.port, path, method=method, body=body,
                    headers=headers)
                self.assertEqual(status, expected_status)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertEqual(payload["code"], expected_code)

    def test_static_missing_and_internal_error_codes(self):
        with mock.patch.object(
                wb_server, "_asset_path",
                side_effect=FileNotFoundError(" simulated missing")):
            status, _headers, payload, _raw = _http(
                self.port, "/static/style.css")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "not_found")
        state = self.http_server.workbench_state
        with mock.patch.object(
                state, "list_files", side_effect=RuntimeError("boom")):
            status, _headers, payload, _raw = _http(
                self.port, "/api/project")
        self.assertEqual(status, 500)
        self.assertFalse(payload["ok"])
        self.assertIn("内部错误", payload["error"])
        self.assertEqual(payload["code"], "internal")

    def test_host_and_origin_validation(self):
        # 伪造 Host 拒绝（随机高端口下缺端口 Host 也拒绝）
        for host in ("evil.example", "127.0.0.1.evil.example",
                     "localhost.evil.example", "127.0.0.1:1",
                     "192.168.1.5", "evil.example@127.0.0.1",
                     "127.0.0.1", "localhost"):
            with self.subTest(host=host):
                raw = ("GET /api/meta HTTP/1.1\r\n"
                       f"Host: {host}\r\n"
                       "Connection: close\r\n\r\n").encode("ascii")
                status, _head, payload, _raw = _raw_http(self.port, raw)
                self.assertEqual(status, 403)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["code"], "invalid_host")
                self.assertTrue(payload["error"])
        # 合法循环 Host（含实际端口）通过
        for host in ("127.0.0.1", "localhost"):
            with self.subTest(host=host):
                status, _headers, payload, _raw = _http(
                    self.port, "/api/meta",
                    headers={"Host": f"{host}:{self.port}"})
                self.assertEqual(status, 200)
        # 伪造 Origin 拒绝（随机高端口下缺端口 Origin 也拒绝）
        for origin in ("http://evil.example", "null",
                       f"http://evil.example:{self.port}",
                       f"http://127.0.0.1:{self.port + 1}",
                       "http://127.0.0.1", "http://localhost",
                       "https://127.0.0.1", "https://localhost"):
            with self.subTest(origin=origin):
                status, _headers, payload, _raw = _http(
                    self.port, "/api/meta", headers={"Origin": origin})
                self.assertEqual(status, 403)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["code"], "invalid_origin")
        # 合法循环 Origin 通过
        for origin in (f"http://localhost:{self.port}",
                       f"http://127.0.0.1:{self.port}"):
            with self.subTest(origin=origin):
                status, _headers, payload, _raw = _http(
                    self.port, "/api/meta", headers={"Origin": origin})
                self.assertEqual(status, 200)

    def test_unimplemented_methods_return_405_json(self):
        for method in ("PUT", "DELETE", "OPTIONS", "PATCH", "TRACE",
                       "CONNECT", "FOO"):
            with self.subTest(method=method):
                status, headers, payload, raw = _http(
                    self.port, "/api/meta", method=method)
                self.assertEqual(status, 405)
                self.assertIn("application/json",
                              headers.get("Content-Type", ""))
                self.assertNotIn(b"<html", raw.lower())
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["code"], "method_not_allowed")
                self.assertTrue(payload["error"])
        # HEAD：HTTP 语义不送 body，仍返回 405 JSON 头且非 HTML
        raw_req = ("HEAD /api/meta HTTP/1.1\r\n"
                   f"Host: 127.0.0.1:{self.port}\r\n"
                   "Connection: close\r\n\r\n").encode("ascii")
        status, head, _payload, raw = _raw_http(self.port, raw_req)
        self.assertEqual(status, 405)
        self.assertIn("content-type: application/json", head.lower())
        self.assertNotIn(b"<html", raw.lower())
        _part, _sep, body = raw.partition(b"\r\n\r\n")
        self.assertEqual(body, b"")
        # 伪造 Host 的未实现/未知方法也按 Host 校验先拒绝 403 JSON
        for method in ("DELETE", "PATCH", "HEAD", "TRACE", "CONNECT", "FOO"):
            with self.subTest(bad_host_method=method):
                raw_req = (f"{method} /api/meta HTTP/1.1\r\n"
                           "Host: evil.example\r\n"
                           "Connection: close\r\n\r\n").encode("ascii")
                status, head, payload, raw = _raw_http(self.port, raw_req)
                self.assertEqual(status, 403)
                self.assertIn("content-type: application/json",
                              head.lower())
                self.assertNotIn(b"<html", raw.lower())
                if method == "HEAD":
                    _part, _sep, body = raw.partition(b"\r\n\r\n")
                    self.assertEqual(body, b"")
                else:
                    self.assertEqual(payload["code"], "invalid_host")
                    self.assertFalse(payload["ok"])
                    self.assertTrue(payload["error"])
        # 伪造 Origin 同样先拒绝 403 JSON
        for method in ("DELETE", "FOO"):
            with self.subTest(bad_origin_method=method):
                raw_req = (f"{method} /api/meta HTTP/1.1\r\n"
                           f"Host: 127.0.0.1:{self.port}\r\n"
                           "Origin: http://evil.example\r\n"
                           "Connection: close\r\n\r\n").encode("ascii")
                status, _head, payload, raw = _raw_http(self.port, raw_req)
                self.assertEqual(status, 403)
                self.assertNotIn(b"<html", raw.lower())
                self.assertEqual(payload["code"], "invalid_origin")
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])

    def test_body_limit_and_incomplete_body(self):
        # 超大 body：声明超过 2MB 直接 413（不读取 body）
        over = wb_server.MAX_BODY + 1
        raw = ("POST /api/validate HTTP/1.1\r\n"
               f"Host: 127.0.0.1:{self.port}\r\n"
               f"Content-Length: {over}\r\n"
               "Connection: close\r\n\r\n").encode("ascii")
        status, _head, payload, _raw = _raw_http(self.port, raw)
        self.assertEqual(status, 413)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "body_too_large")
        self.assertTrue(payload["error"])
        # 不合法/负 Content-Length
        for header in ("abc", "-1"):
            with self.subTest(header=header):
                raw = ("POST /api/validate HTTP/1.1\r\n"
                       f"Host: 127.0.0.1:{self.port}\r\n"
                       f"Content-Length: {header}\r\n"
                       "Connection: close\r\n\r\n").encode("ascii")
                status, _head, payload, _raw = _raw_http(self.port, raw)
                self.assertEqual(status, 400)
                self.assertEqual(payload["code"], "invalid_content_length")
        # body 不完整（声明 20 字节但只发送 4 字节并半关闭）
        raw = ("POST /api/validate HTTP/1.1\r\n"
               f"Host: 127.0.0.1:{self.port}\r\n"
               "Content-Type: application/json\r\n"
               "Content-Length: 20\r\n"
               "Connection: close\r\n\r\n"
               "abcd").encode("ascii")
        status, _head, payload, _raw = _raw_http(self.port, raw)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "incomplete_body")
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        # 缺少 Content-Length 的空 body → JSON 层 400
        raw = ("POST /api/validate HTTP/1.1\r\n"
               f"Host: 127.0.0.1:{self.port}\r\n"
               "Connection: close\r\n\r\n").encode("ascii")
        status, _head, payload, _raw = _raw_http(self.port, raw)
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])

    def test_path_traversal_rejected_400(self):
        for path in (
            "/api/file?name=..%2Fsecret.yaml",
            "/api/file?name=%2e%2e%5Csecret",
            "/static/%2e%2e/style.css",
            "/api/%2e%2e/meta",
        ):
            with self.subTest(path=path):
                status, _headers, payload, _raw = _http(self.port, path)
                self.assertEqual(status, 400, path)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertEqual(payload["code"], "invalid_request")

    def test_static_assets_and_unknown_routes(self):
        status, headers, _payload, raw = _http(self.port, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("Deterline", raw.decode("utf-8"))
        self.assertIn('rel="icon"', raw.decode("utf-8"))
        self.assertIn("data:image/svg+xml,", raw.decode("utf-8"))
        status, _headers, _payload, index_raw = _http(
            self.port, "/static/index.html")
        self.assertEqual(status, 200)
        index_text = index_raw.decode("utf-8")
        status, _headers, _payload, css_raw = _http(
            self.port, "/static/style.css")
        self.assertEqual(status, 200)
        css_text = css_raw.decode("utf-8")
        css_norm = " ".join(css_text.split())
        self.assertIn(
            ".file-button:focus-within { outline: 3px solid #2f7ea8; "
            "outline-offset: 2px; }", css_norm)
        self.assertNotIn(":has(+ #openFileInput", css_text)

        class _IndexParser(HTMLParser):
            VOID = {"area", "base", "br", "col", "embed", "hr", "img",
                    "input", "link", "meta", "param", "source", "track",
                    "wbr"}

            def __init__(self):
                super().__init__()
                self.nodes = {}
                self.stack = []

            def handle_starttag(self, tag, attrs):
                attrd = dict(attrs)
                node = {"tag": tag, "attrs": attrd, "text": "",
                        "parent": self.stack[-1] if self.stack else None}
                if "id" in attrd:
                    self.nodes[attrd["id"]] = node
                if tag not in self.VOID:
                    self.stack.append(node)

            def handle_data(self, data):
                if self.stack:
                    self.stack[-1]["text"] += data

            def handle_endtag(self, tag):
                if tag in self.VOID:
                    return
                for index in range(len(self.stack) - 1, -1, -1):
                    if self.stack[index]["tag"] == tag:
                        del self.stack[index:]
                        return

        parser = _IndexParser()
        parser.feed(index_text)
        pre_ids = ("migrationPreview", "visualHandoff",
                   "authoringResultJson", "exportPreview",
                   "cliHandoff", "sectionPreview")
        for pre_id in pre_ids:
            node = parser.nodes.get(pre_id)
            self.assertIsNotNone(node, pre_id)
            self.assertEqual(node["tag"], "pre", pre_id)
            self.assertEqual(node["attrs"].get("tabindex"), "0", pre_id)
            self.assertEqual(node["attrs"].get("role"), "group", pre_id)
            labelled = node["attrs"].get("aria-labelledby", "")
            self.assertTrue(labelled, f"{pre_id} 缺少 aria-labelledby")
            target = parser.nodes.get(labelled)
            self.assertIsNotNone(target, f"{pre_id} -> {labelled}")
            self.assertTrue(target["text"].strip(), labelled)
        cli = parser.nodes["cliHandoff"]
        self.assertNotIn("aria-label", cli["attrs"])
        heading = parser.nodes.get(cli["attrs"].get("aria-labelledby"))
        self.assertEqual(heading["tag"], "h4")
        self.assertIn("前景 CLI 命令交接", heading["text"])
        file_input = parser.nodes.get("openFileInput")
        self.assertIsNotNone(file_input)
        parent = file_input.get("parent")
        self.assertIsNotNone(parent)
        self.assertEqual(parent["tag"], "label")
        self.assertIn("file-button", parent["attrs"].get("class", "").split())
        self.assertIn("打开本地 YAML", parent["text"])
        status, _headers, _payload, app_raw = _http(
            self.port, "/static/app.js")
        self.assertEqual(status, 200)
        app_text = app_raw.decode("utf-8")
        self.assertIn('"role": "button"', app_text)
        self.assertNotIn('"role": "listitem"', app_text)
        for name in ("index.html", "style.css", "model.js", "app.js"):
            status, headers, _payload, raw = _http(self.port, "/static/" + name)
            self.assertEqual(status, 200, name)
            self.assertTrue(raw)
        status, _headers, payload, _raw = _http(self.port, "/static/nope.js")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "not_found")
        status, _headers, payload, _raw = _http(self.port, "/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "not_found")


class TestHttpFileMode(_ServerMixin, unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.path = Path(self.tempdir.name) / "storyline.yaml"
        self.path.write_text(core.DEMO_TEXT, encoding="utf-8")
        self._start_server(wb_server.WorkbenchState(self.path))

    def test_get_file_returns_text_and_sha(self):
        status, _headers, payload, _raw = _http(self.port, "/api/file")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["name"], "storyline.yaml")
        self.assertEqual(payload["text"], core.DEMO_TEXT)
        self.assertEqual(payload["sha256"], _sha(core.DEMO_TEXT))

    def test_get_file_with_name_and_reject_other_file(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml")
        self.assertEqual(status, 200)
        self.assertEqual(payload["name"], "storyline.yaml")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=other.yaml")
        self.assertEqual(status, 403)
        self.assertIn("只能访问", payload["error"])
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "forbidden")

    def test_read_and_write_errors_have_stable_codes(self):
        state = self.http_server.workbench_state
        with mock.patch.object(
                state, "read_file", side_effect=OSError("simulated read")):
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=storyline.yaml")
        self.assertEqual(status, 500)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "internal")
        with mock.patch.object(
                state, "write_target",
                side_effect=errors.NotFoundError("missing target")):
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=storyline.yaml", method="POST",
                body={"text": core.DEMO_TEXT,
                      "expected_sha256": _sha(core.DEMO_TEXT)},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "not_found")

    def test_write_requires_workbench_header(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": core.DEMO_TEXT,
                  "expected_sha256": _sha(core.DEMO_TEXT)})
        self.assertEqual(status, 403)
        self.assertIn("X-Deterline-Workbench", payload["error"])
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "forbidden")
        self.assertEqual(self.path.read_text(encoding="utf-8"), core.DEMO_TEXT)

    def test_write_success_and_409_conflict_flow(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_workbench_demo_written")
        base_sha = _sha(core.DEMO_TEXT)
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": new_text, "expected_sha256": base_sha},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["sha256"], _sha(new_text))
        self.assertEqual(payload["bytes"], len(new_text.encode("utf-8")))
        self.assertEqual(self.path.read_text(encoding="utf-8"), new_text)
        backup_latest = Path(str(self.path) + ".bak")
        self.assertTrue(backup_latest.is_file())
        self.assertEqual(backup_latest.read_text(encoding="utf-8"),
                         core.DEMO_TEXT)
        archives = list(Path(self.tempdir.name).glob("storyline.yaml.bak.*"))
        self.assertTrue(archives, "应生成带时间戳的 .bak.<ts> 归档备份")
        self.assertEqual(archives[0].read_text(encoding="utf-8"),
                         core.DEMO_TEXT)
        self.assertFalse(
            (Path(self.tempdir.name) / ".deterline" / "journal").exists(),
            "事务成功后 journal 目录应清理")

        external = core.DEMO_TEXT.replace("det_workbench_demo", "external_edit")
        self.path.write_text(external, encoding="utf-8")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": new_text, "expected_sha256": _sha(new_text)},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 409)
        self.assertTrue(payload["conflict"])
        self.assertEqual(payload["server_sha256"], _sha(external))
        self.assertEqual(payload["server_text"], external)
        self.assertEqual(self.path.read_text(encoding="utf-8"), external)

        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": new_text,
                  "expected_sha256": payload["server_sha256"]},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(self.path.read_text(encoding="utf-8"), new_text)

    def test_write_existing_uses_write_many_with_baseline(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_write_many")
        base_sha = _sha(core.DEMO_TEXT)
        with mock.patch.object(
                transactions, "write_many",
                wraps=transactions.write_many) as spy:
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=storyline.yaml", method="POST",
                body={"text": new_text, "expected_sha256": base_sha},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(spy.call_count, 1)
        call = spy.call_args
        self.assertEqual(call.kwargs.get("baselines"),
                         {self.path: base_sha})
        self.assertEqual(self.path.read_text(encoding="utf-8"), new_text)

    def test_write_existing_requires_expected_sha256(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_requires_expected")
        for label, body_extra in (
            ("missing", {}),
            ("null", {"expected_sha256": None}),
            ("empty", {"expected_sha256": ""}),
        ):
            with self.subTest(label):
                body = {"text": new_text}
                body.update(body_extra)
                status, _headers, payload, _raw = _http(
                    self.port, "/api/file?name=storyline.yaml", method="POST",
                    body=body,
                    headers={"X-Deterline-Workbench": "1"})
                self.assertEqual(status, 409)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["code"], "expected_sha256_required")
                self.assertTrue(payload["error"])
                self.assertEqual(self.path.read_text(encoding="utf-8"),
                                 core.DEMO_TEXT)
        # 非字符串类型 → 400
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": new_text, "expected_sha256": 123},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"),
                         core.DEMO_TEXT)

    def test_write_rejects_invalid_definition_without_touching_disk(self):
        base_sha = _sha(core.DEMO_TEXT)
        bad_payloads = [
            ("yaml", "schema: [bad\n", "yaml"),
            ("contract", core.DEMO_TEXT.replace(
                "patch_id: 'det_workbench_demo'",
                "patch_id: 'BAD'"), None),
        ]
        for label, text, expected_code in bad_payloads:
            with self.subTest(label):
                status, _headers, payload, _raw = _http(
                    self.port, "/api/file?name=storyline.yaml", method="POST",
                    body={"text": text, "expected_sha256": base_sha},
                    headers={"X-Deterline-Workbench": "1"})
                self.assertEqual(status, 400)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertTrue(payload.get("errors"))
                self.assertIn("code", payload["errors"][0])
                if expected_code:
                    self.assertEqual(payload["code"], expected_code)
                    self.assertEqual(payload["errors"][0]["code"],
                                     expected_code)
                self.assertEqual(self.path.read_text(encoding="utf-8"),
                                 core.DEMO_TEXT)
        self.assertFalse(Path(str(self.path) + ".bak").exists())

    def test_write_rejects_v1_definition_read_only(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": V1_TEXT, "expected_sha256": _sha(core.DEMO_TEXT)},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 403)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "read_only")
        self.assertIn("read_only", payload["error"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), core.DEMO_TEXT)

    def test_write_baseline_mismatch_returns_409_conflict(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_tx_conflict")
        base_sha = _sha(core.DEMO_TEXT)
        external = core.DEMO_TEXT.replace(
            "det_workbench_demo", "external_during_tx")

        def fake_write_many(changes, *, backup=True, baselines=None):
            self.assertEqual(baselines, {self.path: base_sha})
            self.path.write_text(external, encoding="utf-8")
            raise RuntimeError(
                f"文件在准备修改后已变化，已取消写入: {self.path}")

        with mock.patch.object(
                transactions, "write_many",
                side_effect=fake_write_many) as spy:
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=storyline.yaml", method="POST",
                body={"text": new_text, "expected_sha256": base_sha},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 409)
        self.assertEqual(spy.call_count, 1)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["conflict"])
        self.assertEqual(payload["code"], "conflict")
        self.assertTrue(payload["error"])
        self.assertEqual(payload["server_sha256"], _sha(external))
        self.assertEqual(payload["server_text"], external)
        self.assertEqual(self.path.read_text(encoding="utf-8"), external)

    def test_write_baseline_marker_without_disk_change_returns_409(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_tx_conflict2")
        base_sha = _sha(core.DEMO_TEXT)

        def fake_write_many(changes, *, backup=True, baselines=None):
            raise RuntimeError("baseline mismatch")

        with mock.patch.object(transactions, "write_many",
                               side_effect=fake_write_many):
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=storyline.yaml", method="POST",
                body={"text": new_text, "expected_sha256": base_sha},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 409)
        self.assertTrue(payload["conflict"])
        self.assertEqual(payload["server_sha256"], base_sha)
        self.assertEqual(payload["server_text"], core.DEMO_TEXT)
        self.assertEqual(self.path.read_text(encoding="utf-8"), core.DEMO_TEXT)

    def test_write_other_failure_returns_500_and_keeps_work(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_tx_fail")
        base_sha = _sha(core.DEMO_TEXT)

        def failing_write_many(changes, *, backup=True, baselines=None):
            raise OSError("simulated disk error")

        with mock.patch.object(transactions, "write_many",
                               side_effect=failing_write_many):
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=storyline.yaml", method="POST",
                body={"text": new_text, "expected_sha256": base_sha},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 500)
        self.assertFalse(payload["ok"])
        self.assertIn("当前工作未受影响", payload["error"])
        self.assertEqual(payload["code"], "internal")
        self.assertEqual(self.path.read_text(encoding="utf-8"), core.DEMO_TEXT)

    def test_write_rejects_other_name(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=other.yaml", method="POST",
            body={"text": core.DEMO_TEXT, "expected_sha256": None},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 403)
        self.assertIn("只能写回", payload["error"])
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "forbidden")


class TestHttpProjectMode(_ServerMixin, unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.external_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.external_dir.cleanup)
        self.root = Path(self.tempdir.name)
        (self.root / "a.yaml").write_text(core.DEMO_TEXT, encoding="utf-8")
        (self.root / "b.yaml").write_text(
            core.DEMO_TEXT.replace("det_workbench_demo", "det_second"),
            encoding="utf-8")
        (self.root / ".hidden.yaml").write_text(core.DEMO_TEXT, encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "nested.yaml").write_text(
            core.DEMO_TEXT, encoding="utf-8")
        self.external_file = Path(self.external_dir.name) / "outside.yaml"
        self.external_file.write_text(
            core.DEMO_TEXT.replace("det_workbench_demo", "det_external"),
            encoding="utf-8")
        self.link = self.root / "link.yaml"
        self.link.symlink_to(self.external_file)
        self._start_server(wb_server.WorkbenchState(self.root))

    def test_project_listing_only_root_visible_files(self):
        status, _headers, payload, _raw = _http(self.port, "/api/project")
        self.assertEqual(status, 200)
        self.assertEqual(payload["mode"], "project")
        names = [entry["name"] for entry in payload["files"]]
        self.assertEqual(names, ["a.yaml", "b.yaml"])

    def test_project_read_file(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=a.yaml")
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], core.DEMO_TEXT)
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=b.yaml")
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"],
                         core.DEMO_TEXT.replace(
                             "det_workbench_demo", "det_second"))

    def test_project_rejects_hidden_nested_and_traversal_names(self):
        for name in (".hidden.yaml", "sub/nested.yaml", "..%2Foutside.yaml"):
            with self.subTest(name=name):
                status, _headers, payload, _raw = _http(
                    self.port, "/api/file?name=" + name)
                self.assertEqual(status, 400, name)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertEqual(payload["code"], "invalid_request")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=missing.yaml")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "not_found")

    def test_project_missing_name_returns_400_code(self):
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                body = ({"text": core.DEMO_TEXT}
                        if method == "POST" else None)
                headers = ({"X-Deterline-Workbench": "1"}
                           if method == "POST" else None)
                status, _headers, payload, _raw = _http(
                    self.port, "/api/file", method=method, body=body,
                    headers=headers)
                self.assertEqual(status, 400)
                self.assertFalse(payload["ok"])
                self.assertIn("name", payload["error"])
                self.assertEqual(payload["code"], "invalid_request")

    def test_project_write_new_file(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_project_new")
        # 未显式 create_new 拒绝且不创建文件
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=created.yaml", method="POST",
            body={"text": new_text, "expected_sha256": None},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "create_new_required")
        self.assertTrue(payload["error"])
        self.assertFalse((self.root / "created.yaml").exists())
        # 显式 create_new: true 走 write_many + baseline=None（强制提交期不存在）
        created = self.root / "created.yaml"
        with mock.patch.object(
                transactions, "write_many",
                wraps=transactions.write_many) as spy:
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=created.yaml", method="POST",
                body={"text": new_text, "expected_sha256": None,
                      "create_new": True},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(spy.call_count, 1)
        call = spy.call_args
        self.assertEqual(set(call.args[0]), {created})
        self.assertEqual(call.kwargs.get("baselines"), {created: None})
        self.assertTrue(created.is_file())
        self.assertEqual(created.read_text(encoding="utf-8"), new_text)
        self.assertEqual(list(self.root.glob("created.yaml.bak*")), [])
        self.assertFalse((self.root / ".deterline" / "journal").exists())
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=created.yaml")
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], new_text)

    def test_project_create_new_toctou_returns_409_without_overwrite(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_project_race_new")
        external = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_project_race_external")
        created = self.root / "raced.yaml"
        real_write_many = transactions.write_many

        def racing_write_many(changes, *, backup=True, baselines=None):
            self.assertEqual(baselines, {created: None})
            # 事务期外部进程抢先创建目标，再交写真事务函数触发 baseline 错
            created.write_text(external, encoding="utf-8")
            return real_write_many(
                changes, backup=backup, baselines=baselines)

        with mock.patch.object(
                transactions, "write_many",
                side_effect=racing_write_many) as spy:
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=raced.yaml", method="POST",
                body={"text": new_text, "expected_sha256": None,
                      "create_new": True},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 409)
        self.assertEqual(spy.call_count, 1)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["conflict"])
        self.assertEqual(payload["code"], "create_conflict")
        self.assertTrue(payload["error"])
        self.assertEqual(payload["server_sha256"], _sha(external))
        self.assertEqual(payload["server_text"], external)
        self.assertEqual(created.read_text(encoding="utf-8"), external)
        self.assertEqual(list(self.root.glob("raced.yaml.bak*")), [])

    def test_project_create_new_other_failure_returns_500_with_code(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_project_new_fail")
        created = self.root / "failed.yaml"
        with mock.patch.object(
                transactions, "write_many",
                side_effect=OSError("simulated disk error")):
            status, _headers, payload, _raw = _http(
                self.port, "/api/file?name=failed.yaml", method="POST",
                body={"text": new_text, "expected_sha256": None,
                      "create_new": True},
                headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 500)
        self.assertFalse(payload["ok"])
        self.assertIn("当前工作未受影响", payload["error"])
        self.assertEqual(payload["code"], "internal")
        self.assertFalse(created.exists())

    def test_project_write_existing_requires_expected_and_create_new_ignored(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_project_existing")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=a.yaml", method="POST",
            body={"text": new_text},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 409)
        self.assertEqual(payload["code"], "expected_sha256_required")
        self.assertEqual((self.root / "a.yaml").read_text(encoding="utf-8"),
                         core.DEMO_TEXT)
        # 存在目标时 create_new 无意义，忽略之，但 expected 必须匹配
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=a.yaml", method="POST",
            body={"text": new_text, "expected_sha256": _sha(core.DEMO_TEXT),
                  "create_new": True},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual((self.root / "a.yaml").read_text(encoding="utf-8"),
                         new_text)
        self.assertTrue(Path(str(self.root / "a.yaml") + ".bak").is_file())

    def test_project_symlink_filtered_and_rejected(self):
        status, _headers, payload, _raw = _http(self.port, "/api/project")
        self.assertEqual(status, 200)
        names = [entry["name"] for entry in payload["files"]]
        self.assertNotIn("link.yaml", names)
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=link.yaml")
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "invalid_request")
        self.assertIn("符号链接", payload["error"])
        before = self.external_file.read_text(encoding="utf-8")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=link.yaml", method="POST",
            body={"text": core.DEMO_TEXT,
                  "expected_sha256": _sha(before)},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "invalid_request")
        self.assertIn("符号链接", payload["error"])
        self.assertEqual(self.external_file.read_text(encoding="utf-8"), before)

    def test_project_write_requires_header(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=a.yaml", method="POST",
            body={"text": core.DEMO_TEXT, "expected_sha256": None})
        self.assertEqual(status, 403)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])
        self.assertEqual(payload["code"], "forbidden")
        self.assertEqual((self.root / "a.yaml").read_text(encoding="utf-8"),
                         core.DEMO_TEXT)


class TestWorkbenchAssets(unittest.TestCase):
    def test_assets_have_no_unsafe_html_sinks(self):
        assets = REPO / "scripts" / "deterline" / "workbench_assets"
        for name in ("app.js", "model.js", "index.html"):
            text = (assets / name).read_text(encoding="utf-8")
            for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML",
                         "document.write", "eval("):
                self.assertNotIn(sink, text, f"{name} 不得含 {sink}")
        app = (assets / "app.js").read_text(encoding="utf-8")
        # 外部导入/演示/会话/草稿路径必须走未绑定磁盘草稿状态
        self.assertIn("diskBound", app)
        self.assertIn("unboundReasonText", app)
        self.assertGreaterEqual(app.count("diskBound: false"), 4)


class TestWorkbenchCliWiring(unittest.TestCase):
    def test_workbench_registered_in_dispatch_and_choices(self):
        import deterline.command_handlers as handlers
        from deterline.cli import ACTION_CHOICES
        self.assertIn("workbench", handlers.COMMANDS)
        self.assertIn("any", handlers.COMMANDS["workbench"])
        self.assertIn("workbench", ACTION_CHOICES)

    def test_cmd_workbench_wrapper_forwards_to_server(self):
        with mock.patch.object(wb_server, "cmd_workbench", return_value=0) as fake:
            self.assertEqual(
                workbench_cmd.cmd_workbench("storyline.yaml", port=0), 0)
            fake.assert_called_once_with("storyline.yaml", port=0)

    def test_workbench_dispatch_forwards_and_exit_code(self):
        import types
        import deterline.command_handlers as handlers
        args = types.SimpleNamespace(value="storyline.yaml", port=8765)
        with mock.patch.object(handlers.workbench, "cmd_workbench",
                               return_value=0) as fake:
            self.assertIsNone(handlers._workbench_any(args, None, None))
            fake.assert_called_once_with("storyline.yaml", port=8765)
        with mock.patch.object(handlers.workbench, "cmd_workbench",
                               return_value=3):
            with self.assertRaises(SystemExit) as ctx:
                handlers._workbench_any(args, None, None)
            self.assertEqual(ctx.exception.code, 3)

    def test_invalid_port_rejected_before_server_start(self):
        with self.assertRaises(errors.ValidationError):
            wb_server.cmd_workbench(None, port=-1)
        with self.assertRaises(errors.ValidationError):
            wb_server.cmd_workbench(None, port=65536)
        with self.assertRaises(errors.ValidationError):
            wb_server.cmd_workbench(None, port=True)

    def test_create_server_binds_loopback(self):
        server = wb_server.create_server(wb_server.WorkbenchState(None), port=0)
        try:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertGreater(server.server_address[1], 0)
        finally:
            server.server_close()


if __name__ == "__main__":
    unittest.main()

