"""D04 创作流转 /api/authoring HTTP 传输层测试。

覆盖：
- POST /api/authoring 成功调度 project/merge、assets/catalog_validate、
  localization/export_table（纯 JSON，不要求写回请求头）；
- 未知 schema/module/op、非法 JSON、空 body、非对象、NaN/Infinity、
  深层 JSON/深层嵌套请求均 400（不 500）；
- RecursionError / MemoryError / 非预期异常 / 非有限响应值映射；
- GET 404、PUT/DELETE 405、Host/Origin 校验仍生效；
- /api/meta 含 authoring 元数据（total_ops == 50）；
- 接口只读：不写盘、不改工程状态。

约束：仅本机 127.0.0.1 HTTP、tempfile；不使用 subprocess/urllib/文件写入
（测试临时文件仅用 tempfile + Path.write_text）。
"""

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import authoring, assets, localization, project  # noqa: E402
from deterline.workbench import core  # noqa: E402
from deterline.workbench import server as wb_server  # noqa: E402

CH_ONE = """rooms:
  start: room_ruins1
npcs:
  greeter:
    room: start
    object: obj_npc_marker
    x: 120
    y: 100
    prompt: '* Hello traveler./%%'
order:
  - npc:greeter
"""

MANIFEST = {
    "schema": project.PROJECT_SCHEMA,
    "patch_id": "det_http_authoring",
    "cjk": False,
    "chapters": ["one"],
}

ASSET = {
    "id": "spr_hero",
    "name": "Hero",
    "kind": "sprite",
    "file": "hero.png",
    "license": "CC-BY-4.0",
    "purpose": "主角",
    "resource_id": "res_hero",
    "width": 2,
    "height": 3,
    "mime": "image/png",
}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _project_files():
    return {
        "project.json": _json(MANIFEST),
        "chapters/one.yaml": CH_ONE,
    }


def _auth(module, op, **fields):
    request = {
        "schema": authoring.REQUEST_SCHEMA,
        "module": module,
        "op": op,
    }
    request.update(fields)
    return request


def _deep_manifest_request_json(depth):
    nested = '"x"'
    for _ in range(depth):
        nested = '{"a":' + nested + "}"
    return (
        '{"schema":"' + authoring.REQUEST_SCHEMA + '","module":"project",'
        '"op":"merge","files":{},"manifest":' + nested + "}"
    ).encode("utf-8")


def _deep_files_request_json(depth):
    nested = '"x"'
    for _ in range(depth):
        nested = '{"a":' + nested + "}"
    return (
        '{"schema":"' + authoring.REQUEST_SCHEMA + '","module":"localization",'
        '"op":"export_table","files":' + nested + "}"
    ).encode("utf-8")


class _HttpMixin:
    def _start_server(self, state=None):
        self.http_server = wb_server.create_server(state, port=0)
        self.port = self.http_server.server_address[1]
        self.assertNotIn(self.port, (80, 443))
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
        data = None
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs = list((headers or {}).items())
        lower = {key.lower() for key, _value in hdrs}
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest(
                method, path, skip_host=True, skip_accept_encoding=True)
            if "host" not in lower:
                conn.putheader("Host", f"127.0.0.1:{self.port}")
            for key, value in hdrs:
                conn.putheader(key, str(value))
            if data is not None:
                if "content-type" not in lower:
                    conn.putheader(
                        "Content-Type", "application/json; charset=utf-8")
                conn.putheader("Content-Length", str(len(data)))
            conn.endheaders(data)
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

    def _assert_error_shape(self, payload, *, code=None):
        self.assertIsInstance(payload, dict)
        self.assertEqual(set(payload), {"ok", "error", "code"})
        self.assertIs(payload["ok"], False)
        self.assertIsInstance(payload["error"], str)
        self.assertTrue(payload["error"])
        self.assertIsInstance(payload["code"], str)
        self.assertTrue(payload["code"])
        self.assertNotEqual(payload["code"], "internal")
        if code is not None:
            self.assertEqual(payload["code"], code)


class TestAuthoringHttp(_HttpMixin, unittest.TestCase):
    def setUp(self):
        self._start_server(wb_server.WorkbenchState(None))

    def _assert_no_nan_tokens(self, raw):
        # 允许错误消息字符串内说明性出现 "NaN/Infinity" 字样，但 JSON 流中
        # 不得出现未加引号的非有限常量（parse_constant 仅命中 JSON 字面量）。
        def _reject(token):
            self.fail(f"响应包含非有限 JSON 常量 {token}")

        json.loads(raw.decode("utf-8"), parse_constant=_reject)

    def test_meta_contains_authoring_metadata(self):
        status, _headers, payload, raw = self._http("/api/meta")
        self.assertEqual(status, 200)
        self._assert_no_nan_tokens(raw)
        meta = payload["authoring"]
        self.assertEqual(
            set(meta),
            {"schema", "modules", "ops", "counts", "total_ops", "endpoint",
             "read_only", "prefs_storage_key"})
        self.assertEqual(meta["schema"], authoring.REQUEST_SCHEMA)
        self.assertEqual(meta["modules"], list(authoring.MODULES))
        self.assertEqual(meta["ops"], authoring.supported_ops())
        self.assertEqual(
            meta["counts"],
            {m: len(ops) for m, ops in authoring.OPS_BY_MODULE.items()})
        self.assertEqual(meta["total_ops"], 50)
        self.assertEqual(meta["total_ops"], sum(meta["counts"].values()))
        self.assertEqual(meta["endpoint"], "/api/authoring")
        self.assertIs(meta["read_only"], True)
        self.assertEqual(
            meta["prefs_storage_key"], "deterline.workbench.authoring.v1")

    def test_project_merge_dispatch_without_workbench_header(self):
        status, _headers, payload, raw = self._http(
            "/api/authoring", method="POST",
            body=_auth("project", "merge", files=_project_files()))
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["module"], "project")
        self.assertEqual(payload["op"], "merge")
        self.assertEqual(payload["schema"], project.MERGE_SCHEMA)
        self.assertEqual(payload["patch_id"], "det_http_authoring")
        self.assertEqual(payload["summary"]["rooms"], 1)
        self.assertEqual(payload["summary"]["npcs"], 1)
        self.assertIn("room_ruins1", payload["merged_defn_text"])
        self.assertIn("greeter", payload["merged_defn_text"])
        self._assert_no_nan_tokens(raw)

    def test_assets_catalog_validate_dispatch(self):
        status, _headers, payload, raw = self._http(
            "/api/authoring", method="POST",
            body=_auth("assets", "catalog_validate",
                       catalog={"assets": [ASSET]}))
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["module"], "assets")
        self.assertEqual(payload["op"], "catalog_validate")
        self.assertEqual(payload["schema"], assets.CATALOG_SCHEMA)
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["assets"][0]["id"], "spr_hero")
        self.assertEqual(len(payload["catalog_sha256"]), 64)
        self._assert_no_nan_tokens(raw)

    def test_localization_export_table_dispatch(self):
        status, _headers, payload, raw = self._http(
            "/api/authoring", method="POST",
            body=_auth("localization", "export_table",
                       defn_text=core.DEMO_TEXT, lang="en"))
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["module"], "localization")
        self.assertEqual(payload["op"], "export_table")
        self.assertEqual(payload["schema"], localization.TEXT_TABLE_SCHEMA)
        self.assertEqual(payload["lang"], "en")
        self.assertGreater(payload["summary"]["entry_count"], 0)
        self._assert_no_nan_tokens(raw)

    def test_unknown_schema_module_and_op_return_400(self):
        cases = [
            ({"schema": "wrong", "module": "project", "op": "merge"},
             ("authoring.schema", "deterline.author-request/v1")),
            (_auth("visual", "merge"),
             ("authoring.module", "project/localization/assets", "visual")),
            (_auth("project", "nope"),
             ("authoring.op", "nope", "允许")),
            (_auth("assets", "merge"),
             ("authoring.op", "merge", "允许")),
            ({}, ("authoring.schema", "deterline.author-request/v1")),
        ]
        for body, fragments in cases:
            with self.subTest(body=body):
                status, _headers, payload, raw = self._http(
                    "/api/authoring", method="POST", body=body)
                self.assertEqual(status, 400, payload)
                self._assert_error_shape(payload, code="validation")
                for fragment in fragments:
                    self.assertIn(fragment, payload["error"])
                self._assert_no_nan_tokens(raw)

    def test_invalid_json_empty_nan_and_non_object_return_400(self):
        cases = [
            ("invalid_json", b"{bad", "invalid_json", "JSON"),
            ("empty_body", b"", "invalid_json", "请求体不能为空"),
            ("non_object_list", [1, 2], "invalid_request", "JSON 对象"),
            ("non_object_null", b"null", "invalid_request", "JSON 对象"),
        ]
        for label, body, expected_code, fragment in cases:
            with self.subTest(label=label):
                status, _headers, payload, raw = self._http(
                    "/api/authoring", method="POST", body=body)
                self.assertEqual(status, 400, payload)
                self._assert_error_shape(payload, code=expected_code)
                self.assertIn(fragment, payload["error"])
                self._assert_no_nan_tokens(raw)
        for token in ("NaN", "Infinity", "-Infinity"):
            raw_body = (
                '{"schema":"' + authoring.REQUEST_SCHEMA + '",'
                '"module":"project","op":"merge","value":' + token + "}"
            ).encode("utf-8")
            with self.subTest(token=token):
                status, _headers, payload, raw = self._http(
                    "/api/authoring", method="POST", body=raw_body)
                self.assertEqual(status, 400, payload)
                self._assert_error_shape(payload, code="invalid_json")
                self.assertIn("JSON", payload["error"])
                self._assert_no_nan_tokens(raw)
        # 1e999 解析为 inf（非字面量 Infinity）：路由有限值守卫 400 validation
        overflow_cases = [
            ("project_overflow",
             '{"schema":"' + authoring.REQUEST_SCHEMA + '",'
             '"module":"project","op":"merge","value":1e999}'),
            ("assets_overflow",
             '{"schema":"' + authoring.REQUEST_SCHEMA + '",'
             '"module":"assets","op":"catalog_validate",'
             '"catalog":{"assets":[{"refs":[1e999]}]}}'),
        ]
        for label, raw_text in overflow_cases:
            with self.subTest(label=label):
                status, _headers, payload, raw = self._http(
                    "/api/authoring", method="POST",
                    body=raw_text.encode("utf-8"))
                self.assertEqual(status, 400, payload)
                self._assert_error_shape(payload, code="validation")
                self.assertIn("非有限", payload["error"])
                self._assert_no_nan_tokens(raw)

    def test_deep_json_and_deep_request_return_400_not_500(self):
        # 深层 JSON 数组：解析层拒绝为非对象/非法 JSON，不 500
        status, _headers, payload, raw = self._http(
            "/api/authoring", method="POST",
            body=b"[" * 2000 + b"]" * 2000)
        self.assertEqual(status, 400, payload)
        self._assert_error_shape(payload)
        self.assertIn(payload["code"], ("invalid_request", "invalid_json"))
        self.assertNotIn(b"Traceback", raw)
        self._assert_no_nan_tokens(raw)
        # 深层嵌套 project manifest / localization files：递归超限转 400
        for label, body in (
                ("project_manifest",
                 _deep_manifest_request_json(3000)),
                ("localization_files",
                 _deep_files_request_json(3000))):
            with self.subTest(label=label):
                self.assertLess(len(body), wb_server.MAX_BODY)
                status, _headers, payload, raw = self._http(
                    "/api/authoring", method="POST", body=body)
                self.assertEqual(status, 400, payload)
                self._assert_error_shape(payload, code="validation")
                self.assertIn("嵌套", payload["error"])
                self.assertIn("拒绝", payload["error"])
                self.assertNotIn(b"Traceback", raw)
        # 深层请求后服务仍可正常处理合法请求
        status, _headers, payload, _raw = self._http(
            "/api/authoring", method="POST",
            body=_auth("project", "merge", files=_project_files()))
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["ok"], True)

    def test_handler_recursion_memory_and_unexpected_errors(self):
        with mock.patch.object(
                wb_server.authoring, "handle_request",
                side_effect=RecursionError("simulated")):
            status, _headers, payload, raw = self._http(
                "/api/authoring", method="POST", body={})
        self.assertEqual(status, 400, payload)
        self._assert_error_shape(payload, code="validation")
        self.assertEqual(
            payload["error"], "authoring 请求或输出嵌套过深，已拒绝")
        self.assertNotIn(b"Traceback", raw)
        with mock.patch.object(
                wb_server.authoring, "handle_request",
                side_effect=MemoryError("simulated")):
            status, _headers, payload, raw = self._http(
                "/api/authoring", method="POST", body={})
        self.assertEqual(status, 400, payload)
        self._assert_error_shape(payload, code="validation")
        self.assertEqual(
            payload["error"], "authoring 请求或输出过大，已拒绝")
        self.assertNotIn(b"Traceback", raw)
        with mock.patch.object(
                wb_server.authoring, "handle_request",
                side_effect=RuntimeError("boom")):
            status, _headers, payload, raw = self._http(
                "/api/authoring", method="POST", body={})
        self.assertEqual(status, 500, payload)
        self.assertEqual(set(payload), {"ok", "error", "code"})
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["code"], "internal")
        self.assertIn("内部错误", payload["error"])
        self.assertNotIn(b"Traceback", raw)
        # 非有限响应值：序列化失败 → 500 统一错误体，不含 NaN/堆栈
        nan_payload = {"ok": True, "schema": "deterline.test/v1",
                       "value": float("nan")}
        with mock.patch.object(
                wb_server.authoring, "handle_request",
                return_value=nan_payload):
            status, _headers, payload, raw = self._http(
                "/api/authoring", method="POST", body={})
        self.assertEqual(status, 500, payload)
        self.assertEqual(set(payload), {"ok", "error", "code"})
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["code"], "internal")
        self.assertNotIn(b"Traceback", raw)
        self._assert_no_nan_tokens(raw)

    def test_get_404_and_unsupported_methods_405(self):
        status, _headers, payload, raw = self._http("/api/authoring")
        self.assertEqual(status, 404)
        self._assert_error_shape(payload, code="not_found")
        self.assertNotIn(b"Traceback", raw)
        for method in ("PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                status, _headers, payload, _raw = self._http(
                    "/api/authoring", method=method)
                self.assertEqual(status, 405)
                self._assert_error_shape(payload, code="method_not_allowed")

    def test_host_and_origin_validation_still_enforced(self):
        body = _auth("assets", "catalog_validate",
                     catalog={"assets": [ASSET]})
        status, _headers, payload, _raw = self._http(
            "/api/authoring", method="POST", body=body,
            headers={"Host": "evil.example"})
        self.assertEqual(status, 403, payload)
        self._assert_error_shape(payload, code="invalid_host")
        status, _headers, payload, _raw = self._http(
            "/api/authoring", method="POST", body=body,
            headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403, payload)
        self._assert_error_shape(payload, code="invalid_origin")
        status, _headers, payload, _raw = self._http(
            "/api/authoring", method="POST", body=body,
            headers={"Origin": f"http://127.0.0.1:{self.port + 1}"})
        self.assertEqual(status, 403, payload)
        self._assert_error_shape(payload, code="invalid_origin")
        status, _headers, payload, _raw = self._http(
            "/api/authoring", method="POST", body=body,
            headers={"Origin": f"http://localhost:{self.port}"})
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["ok"], True)


class TestAuthoringHttpReadOnly(_HttpMixin, unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        (self.root / "project.json").write_text(
            _json(MANIFEST), encoding="utf-8")
        (self.root / "chapters").mkdir()
        (self.root / "chapters" / "one.yaml").write_text(
            CH_ONE, encoding="utf-8")
        self._start_server(wb_server.WorkbenchState(self.root))

    def _snapshot(self):
        files = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_file():
                files[str(path.relative_to(self.root))] = (
                    path.read_bytes(), path.stat().st_mtime_ns)
        return files

    def test_authoring_endpoint_does_not_write_or_mutate_project(self):
        state = self.http_server.workbench_state
        self.assertEqual(state.mode, "project")
        before_files = self._snapshot()
        before_describe = state.describe()
        before_project = self._http("/api/project")
        self.assertEqual(before_project[0], 200)
        with mock.patch.object(
                wb_server.transactions, "write_many",
                side_effect=AssertionError("authoring 接口不得写盘")), \
             mock.patch.object(
                wb_server.WorkbenchState, "write_target",
                side_effect=AssertionError("authoring 接口不得写盘")):
            requests = [
                _auth("project", "merge", files=_project_files()),
                _auth("assets", "catalog_validate",
                      catalog={"assets": [ASSET]}),
                _auth("localization", "export_table",
                      defn_text=core.DEMO_TEXT, lang="en"),
            ]
            for body in requests:
                status, _headers, payload, _raw = self._http(
                    "/api/authoring", method="POST", body=body)
                self.assertEqual(status, 200, payload)
                self.assertIs(payload["ok"], True)
        after_files = self._snapshot()
        self.assertEqual(before_files, after_files)
        self.assertEqual(state.describe(), before_describe)
        self.assertIsNone(state.active)
        self.assertFalse((self.root / ".deterline").exists())
        self.assertEqual(list(self.root.rglob("*.bak")), [])
        after_project = self._http("/api/project")
        self.assertEqual(after_project[0], 200)
        self.assertEqual(before_project[2], after_project[2])


if __name__ == "__main__":
    unittest.main()
