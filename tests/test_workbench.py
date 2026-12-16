"""D02 本地作者工作台测试：core 纯函数 + HTTP 边界 + CLI 路由接线。

约束：全部文件操作使用 tempfile；demo/file/project 模式均不接触真实存档、
Steam 目录或游戏文件；HTTP 服务仅绑定 127.0.0.1。
"""

import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
import http.client

from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import errors, storyline  # noqa: E402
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
        self.assertEqual(result["errors"][0]["code"], "yaml")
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
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "demo_mode")

    def test_path_traversal_rejected_400(self):
        for path in (
            "/api/file?name=..%2Fsecret.yaml",
            "/api/file?name=%2e%2e%5Csecret",
            "/static/%2e%2e/style.css",
            "/api/%2e%2e/meta",
        ):
            status, _headers, _payload, _raw = _http(self.port, path)
            self.assertEqual(status, 400, path)

    def test_static_assets_and_unknown_routes(self):
        status, headers, _payload, raw = _http(self.port, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("Deterline", raw.decode("utf-8"))
        for name in ("index.html", "style.css", "model.js", "app.js"):
            status, headers, _payload, raw = _http(self.port, "/static/" + name)
            self.assertEqual(status, 200, name)
            self.assertTrue(raw)
        status, _headers, payload, _raw = _http(self.port, "/static/nope.js")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])
        status, _headers, payload, _raw = _http(self.port, "/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])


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

    def test_write_requires_workbench_header(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=storyline.yaml", method="POST",
            body={"text": core.DEMO_TEXT,
                  "expected_sha256": _sha(core.DEMO_TEXT)})
        self.assertEqual(status, 403)
        self.assertIn("X-Deterline-Workbench", payload["error"])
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

    def test_write_rejects_other_name(self):
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=other.yaml", method="POST",
            body={"text": core.DEMO_TEXT, "expected_sha256": None},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 403)
        self.assertIn("只能写回", payload["error"])


class TestHttpProjectMode(_ServerMixin, unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        (self.root / "a.yaml").write_text(core.DEMO_TEXT, encoding="utf-8")
        (self.root / "b.yaml").write_text(
            core.DEMO_TEXT.replace("det_workbench_demo", "det_second"),
            encoding="utf-8")
        (self.root / ".hidden.yaml").write_text(core.DEMO_TEXT, encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "nested.yaml").write_text(
            core.DEMO_TEXT, encoding="utf-8")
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
            status, _headers, _payload, _raw = _http(
                self.port, "/api/file?name=" + name)
            self.assertEqual(status, 400, name)
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=missing.yaml")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])

    def test_project_write_new_file(self):
        new_text = core.DEMO_TEXT.replace(
            "det_workbench_demo", "det_project_new")
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=created.yaml", method="POST",
            body={"text": new_text, "expected_sha256": None},
            headers={"X-Deterline-Workbench": "1"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        created = self.root / "created.yaml"
        self.assertTrue(created.is_file())
        self.assertEqual(created.read_text(encoding="utf-8"), new_text)
        status, _headers, payload, _raw = _http(
            self.port, "/api/file?name=created.yaml")
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], new_text)

    def test_project_write_requires_header(self):
        status, _headers, _payload, _raw = _http(
            self.port, "/api/file?name=a.yaml", method="POST",
            body={"text": core.DEMO_TEXT, "expected_sha256": None})
        self.assertEqual(status, 403)
        self.assertEqual((self.root / "a.yaml").read_text(encoding="utf-8"),
                         core.DEMO_TEXT)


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

