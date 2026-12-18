"""D03 visual HTTP/CLI 传输层边界测试（独立预审 findings）。

覆盖：
- model 与 defn_text 互斥（顶层与 bundle 子请求）、顶层 default_text 注入规则；
- 深层 bundle / 深模型 / 超深 JSON 不触发 500 internal；
- Host/Origin 缺端口与端口匹配规则（含 bound_port=80/443 默认端口逻辑）；
- NaN/Infinity/-Infinity JSON 严格拒绝与输出合法性；
- 响应序列化失败不泄露堆栈；
- 正常 model 请求同源、meta、GET /api/visual 404、错误体形状。

约束：仅本机 127.0.0.1 HTTP、tempfile；不使用 subprocess/urllib/urlopen。
"""

import contextlib
import copy
import hashlib
import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import errors, visual  # noqa: E402
from deterline.cmds import visual as visual_cmd  # noqa: E402
from deterline.workbench import core  # noqa: E402
from deterline.workbench import server as wb_server  # noqa: E402


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _req(kind, **fields):
    out = {"schema": visual.REQUEST_SCHEMA, "kind": kind}
    out.update(fields)
    return out


def _nested_bundle_json(depth: int) -> bytes:
    inner = json.dumps(
        _req("route", defn_text=core.DEMO_TEXT), ensure_ascii=False)
    for _ in range(depth):
        inner = ('{"schema":"deterline.visual-request/v1",'
                 '"kind":"bundle","requests":[' + inner + "]}")
    return inner.encode("utf-8")


def _deep_rooms_model_json(depth: int) -> bytes:
    nested = '{"a":' * depth + '"room_x"' + "}" * depth
    body = (
        '{"schema":"deterline.visual-request/v1","kind":"route","model":{'
        '"schema":"deterline.storyline/v2","patch_id":"det_deep",'
        '"rooms":' + nested + ',"npcs":{},"order":[]}}'
    )
    return body.encode("utf-8")


class _HttpMixin:
    def _start_server(self):
        self.http_server = wb_server.create_server(
            wb_server.WorkbenchState(None), port=0)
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

    def _assert_error_shape(self, payload):
        self.assertIsInstance(payload, dict)
        self.assertEqual(set(payload), {"ok", "error", "code"})
        self.assertIs(payload["ok"], False)
        self.assertIsInstance(payload["error"], str)
        self.assertTrue(payload["error"])
        self.assertIsInstance(payload["code"], str)
        self.assertTrue(payload["code"])
        self.assertNotEqual(payload["code"], "internal")


class TestVisualHttpBoundaries(_HttpMixin, unittest.TestCase):
    def setUp(self):
        self._start_server()

    def test_normal_model_request_same_source_meta_and_get_404(self):
        status, _h, payload, raw = self._http(
            "/api/visual", method="POST",
            body=_req("route", model=core.DEMO_MODEL))
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        expected = visual.build_view(
            _req("route", defn_text=core.DEMO_TEXT))
        self.assertEqual(
            {k: v for k, v in payload.items() if k != "ok"}, expected)
        self.assertNotIn(b"NaN", raw)
        self.assertNotIn(b"Infinity", raw)
        # GET /api/visual 保持 404 JSON
        status, _h, payload, _raw = self._http("/api/visual")
        self.assertEqual(status, 404)
        self.assertEqual(payload["code"], "not_found")
        self.assertEqual(set(payload), {"ok", "error", "code"})
        # /api/meta 含 visual 元数据
        status, _h, payload, _raw = self._http("/api/meta")
        self.assertEqual(status, 200)
        vis = payload["visual"]
        self.assertEqual(vis["schema"], visual.VISUAL_SCHEMA)
        self.assertEqual(vis["request_schema"], visual.REQUEST_SCHEMA)
        self.assertEqual(vis["bundle_schema"], visual.BUNDLE_SCHEMA)
        self.assertEqual(vis["kinds"], list(visual.REQUEST_KINDS))
        self.assertEqual(vis["views"], list(visual.VIEW_KINDS))

    def test_model_and_defn_text_are_mutually_exclusive(self):
        message = "visual 请求同时包含 model 与 defn_text"
        cases = [
            _req("route", model=core.DEMO_MODEL,
                 defn_text=core.DEMO_TEXT),
            _req("bundle", model=core.DEMO_MODEL,
                 defn_text=core.DEMO_TEXT,
                 requests=[{"kind": "route"}]),
            _req("bundle", model=core.DEMO_MODEL,
                 requests=[_req(
                     "route", model=copy.deepcopy(core.DEMO_MODEL),
                     defn_text=core.DEMO_TEXT)]),
        ]
        for body in cases:
            with self.subTest(body_kind=body.get("kind")):
                status, _h, payload, _raw = self._http(
                    "/api/visual", method="POST", body=body)
                self.assertEqual(status, 400)
                self._assert_error_shape(payload)
                self.assertEqual(payload["code"], "validation")
                self.assertIn(message, payload["error"])
        # 直接调用 materialize 同样拒绝 bundle 子请求并存
        with self.assertRaises(Exception) as cm:
            wb_server._materialize_visual_request(cases[2])
        self.assertIn(message, str(cm.exception))

    def test_bundle_default_text_injection_only_when_absent(self):
        model_top = copy.deepcopy(core.DEMO_MODEL)
        model_top["flag_id"] = 362
        text_top = core.serialize_definition(model_top)
        self.assertTrue(core.validate_definition(text_top)["ok"])
        model_child = copy.deepcopy(core.DEMO_MODEL)
        model_child["flag_id"] = 363
        text_child = core.serialize_definition(model_child)
        self.assertTrue(core.validate_definition(text_child)["ok"])
        body = _req(
            "bundle", model=model_top,
            requests=[
                {"kind": "text"},
                {"kind": "route", "defn_text": text_child},
                {"kind": "text", "model": model_child},
            ])
        status, _h, payload, _raw = self._http(
            "/api/visual", method="POST", body=body)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"])
        shas = [v["input"]["defn_sha256"] for v in payload["views"]]
        self.assertEqual(
            shas, [_sha(text_top), _sha(text_child), _sha(text_child)])

    def test_model_rejected_for_diff_receipt_and_unknown(self):
        minimal_diff = {"schema": "deterline.o7-diff/v1"}
        cases = [
            ("diff", _req("diff", model=core.DEMO_MODEL,
                          structured=minimal_diff)),
            ("receipt", _req("receipt", model=core.DEMO_MODEL,
                             receipts=[])),
            ("custom", _req("custom", model=core.DEMO_MODEL)),
        ]
        for label, body in cases:
            with self.subTest(kind=label):
                status, _h, payload, raw = self._http(
                    "/api/visual", method="POST", body=body)
                self.assertEqual(status, 400)
                self._assert_error_shape(payload)
                self.assertEqual(payload["code"], "validation")
                self.assertIn(f"{label} 请求不使用 model", payload["error"])
                self.assertNotIn("未知顶层字段", payload["error"])
                self.assertNotIn(b"defn_text", raw)
        # 直接调用 materialize 同样明确拒绝，而非注入 defn_text
        for label, body in cases:
            with self.subTest(direct_kind=label):
                with self.assertRaises(errors.ValidationError) as cm:
                    wb_server._materialize_visual_request(body)
                self.assertIn(
                    f"{label} 请求不使用 model", str(cm.exception))
                self.assertNotIn("未知顶层字段", str(cm.exception))

    def test_diff_receipt_model_and_defn_text_still_mutually_exclusive(self):
        minimal_diff = {"schema": "deterline.o7-diff/v1"}
        message = "visual 请求同时包含 model 与 defn_text"
        cases = [
            _req("diff", model=core.DEMO_MODEL,
                 defn_text=core.DEMO_TEXT, structured=minimal_diff),
            _req("receipt", model=core.DEMO_MODEL,
                 defn_text=core.DEMO_TEXT, receipts=[]),
            _req("bundle", requests=[_req(
                "diff", model=core.DEMO_MODEL,
                defn_text=core.DEMO_TEXT, structured=minimal_diff)]),
            _req("bundle", requests=[_req(
                "receipt", model=core.DEMO_MODEL,
                defn_text=core.DEMO_TEXT, receipts=[])]),
        ]
        for body in cases:
            with self.subTest(kind=body.get("kind")):
                status, _h, payload, _raw = self._http(
                    "/api/visual", method="POST", body=body)
                self.assertEqual(status, 400)
                self._assert_error_shape(payload)
                self.assertEqual(payload["code"], "validation")
                self.assertIn(message, payload["error"])
                self.assertNotIn("不使用 model", payload["error"])

    def test_bundle_top_model_allows_diff_and_receipt_children(self):
        minimal_diff = {"schema": "deterline.o7-diff/v1"}
        body = _req(
            "bundle", model=core.DEMO_MODEL,
            requests=[
                _req("diff", structured=minimal_diff),
                _req("receipt", receipts=[]),
                {"kind": "route"},
                {"kind": "text"},
            ])
        # 顶层 model 不作为 bundle 顶层 defn_text 残留；
        # diff/receipt 子请求原样通过，route/text 子请求获得 default_text 注入
        materialized = wb_server._materialize_visual_request(body)
        self.assertNotIn("model", materialized)
        self.assertNotIn("defn_text", materialized)
        self.assertNotIn("defn_text", materialized["requests"][0])
        self.assertNotIn("defn_text", materialized["requests"][1])
        for child in materialized["requests"][2:]:
            self.assertIn(child["kind"], ("route", "text"))
            self.assertEqual(child.get("defn_text"), core.DEMO_TEXT)
        status, _h, payload, raw = self._http(
            "/api/visual", method="POST", body=body)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            [v["kind"] for v in payload["views"]],
            ["diff", "receipt", "route", "text"])
        sha = _sha(core.DEMO_TEXT)
        for view in payload["views"][2:]:
            self.assertEqual(view["input"]["defn_sha256"], sha)
        self.assertNotIn(b"NaN", raw)
        self.assertNotIn(b"Infinity", raw)

    def test_bundle_children_model_rejected_for_diff_and_receipt(self):
        minimal_diff = {"schema": "deterline.o7-diff/v1"}
        receipt = {
            "schema": "deterline.storyline-build/v2",
            "baseline_sha256": "a" * 64,
            "product_sha256": "b" * 64,
        }
        child_cases = [
            ("diff", _req("diff", model=core.DEMO_MODEL,
                          structured=minimal_diff)),
            ("receipt", _req("receipt", model=core.DEMO_MODEL,
                             receipts=[receipt])),
        ]
        for label, child in child_cases:
            for with_top_model in (False, True):
                fields = {"requests": [copy.deepcopy(child)]}
                if with_top_model:
                    fields["model"] = copy.deepcopy(core.DEMO_MODEL)
                body = _req("bundle", **fields)
                with self.subTest(kind=label,
                                  top_model=with_top_model):
                    status, _h, payload, _raw = self._http(
                        "/api/visual", method="POST", body=body)
                    self.assertEqual(status, 400)
                    self._assert_error_shape(payload)
                    self.assertEqual(payload["code"], "validation")
                    self.assertIn(
                        f"{label} 请求不使用 model", payload["error"])
                    self.assertNotIn("未知顶层字段", payload["error"])
                    with self.assertRaises(errors.ValidationError) as cm:
                        wb_server._materialize_visual_request(body)
                    self.assertIn(
                        f"{label} 请求不使用 model", str(cm.exception))

    def test_materialize_depth_guard(self):
        payload = _req("route", defn_text=core.DEMO_TEXT)
        for _ in range(wb_server.MAX_VISUAL_NESTING_DEPTH + 2):
            payload = _req("bundle", requests=[payload])
        with self.assertRaises(Exception) as cm:
            wb_server._materialize_visual_request(payload)
        self.assertIn("嵌套过深", str(cm.exception))

    def test_deep_inputs_return_400_not_internal(self):
        cases = [
            ("nested_bundle_1000", _nested_bundle_json(1000),
             ("validation", "invalid_json")),
            ("deep_rooms_model_1100", _deep_rooms_model_json(1100),
             ("shape", "validation", "invalid_json")),
            ("deep_json_array", b"[" * 2000 + b"]" * 2000,
             ("invalid_request", "invalid_json")),
        ]
        for label, body, allowed_codes in cases:
            with self.subTest(label=label):
                self.assertLess(len(body), wb_server.MAX_BODY)
                status, _h, payload, _raw = self._http(
                    "/api/visual", method="POST", body=body)
                self.assertEqual(status, 400)
                self._assert_error_shape(payload)
                self.assertIn(payload["code"], allowed_codes)
        # 正常 1-2 层 model 请求仍 200
        status, _h, payload, _raw = self._http(
            "/api/visual", method="POST",
            body=_req("route", model=core.DEMO_MODEL))
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        bundle = _req(
            "bundle", model=core.DEMO_MODEL,
            requests=[{"kind": "route"}, {"kind": "text"}])
        status, _h, payload, _raw = self._http(
            "/api/visual", method="POST", body=bundle)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["views"]), 2)

    def test_serialize_visual_model_recursion_translated(self):
        rooms = {"a": "room_x"}
        for _ in range(1100):
            rooms = {"a": rooms}
        model = {
            "schema": core.DEMO_MODEL["schema"],
            "patch_id": "det_deep",
            "rooms": rooms,
            "npcs": {},
            "order": [],
        }
        with self.assertRaises(Exception) as cm:
            wb_server._serialize_visual_model(model)
        self.assertEqual(getattr(cm.exception, "code", None), "shape")
        self.assertIn("嵌套过深", str(cm.exception))

    def test_handler_recursion_error_maps_400(self):
        with mock.patch.object(
                wb_server.visual, "build_view",
                side_effect=RecursionError("simulated")):
            status, _h, payload, _raw = self._http(
                "/api/visual", method="POST",
                body=_req("route", defn_text=core.DEMO_TEXT))
        self.assertEqual(status, 400)
        self._assert_error_shape(payload)
        self.assertEqual(payload["code"], "validation")
        self.assertIn("嵌套过深", payload["error"])

    def test_host_origin_port_rules_random_high_port(self):
        # 缺端口 Host 在随机高端口下拒绝
        for host in ("127.0.0.1", "localhost"):
            with self.subTest(missing_port_host=host):
                status, _h, payload, _raw = self._http(
                    "/api/meta", headers={"Host": host})
                self.assertEqual(status, 403)
                self.assertEqual(payload["code"], "invalid_host")
                self.assertEqual(set(payload), {"ok", "error", "code"})
        # 错误端口 Host 拒绝；正确端口通过
        status, _h, payload, _raw = self._http(
            "/api/meta", headers={"Host": f"127.0.0.1:{self.port + 1}"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["code"], "invalid_host")
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            with self.subTest(host=host):
                status, _h, _payload, _raw = self._http(
                    "/api/meta", headers={"Host": host})
                self.assertEqual(status, 200)
        # IPv6 [::1] 仍不在白名单：解析端口形式不崩溃且拒绝
        for host in ("[::1]", f"[::1]:{self.port}"):
            with self.subTest(ipv6_host=host):
                status, _h, payload, _raw = self._http(
                    "/api/meta", headers={"Host": host})
                self.assertEqual(status, 403)
                self.assertEqual(payload["code"], "invalid_host")
        # 缺端口 Origin 在随机高端口下按协议默认端口判断 → 均拒绝
        for origin in (
                "http://127.0.0.1", "http://localhost",
                "https://127.0.0.1", "https://localhost"):
            with self.subTest(missing_port_origin=origin):
                status, _h, payload, _raw = self._http(
                    "/api/meta", headers={"Origin": origin})
                self.assertEqual(status, 403)
                self.assertEqual(payload["code"], "invalid_origin")
                self.assertEqual(set(payload), {"ok", "error", "code"})
        # 错误端口 Origin 拒绝
        for origin in (
                f"http://127.0.0.1:{self.port + 1}",
                f"https://localhost:{self.port + 1}",
                f"http://[::1]:{self.port}"):
            with self.subTest(bad_origin=origin):
                status, _h, payload, _raw = self._http(
                    "/api/meta", headers={"Origin": origin})
                self.assertEqual(status, 403)
                self.assertEqual(payload["code"], "invalid_origin")
        # 正确带端口 Host/Origin 通过（显式端口匹配与协议无关）
        for origin in (
                f"http://127.0.0.1:{self.port}",
                f"http://localhost:{self.port}",
                f"https://127.0.0.1:{self.port}"):
            with self.subTest(origin=origin):
                status, _h, _payload, _raw = self._http(
                    "/api/meta", headers={"Origin": origin})
                self.assertEqual(status, 200)

    def test_host_origin_default_port_logic_via_bound_port_mock(self):
        handler = wb_server.WorkbenchHandler
        # bound_port=80：Host/ http Origin 缺端口允许，https 缺端口仍拒绝
        with mock.patch.object(handler, "_bound_port", return_value=80):
            for host in ("127.0.0.1", "localhost", "127.0.0.1:80"):
                with self.subTest(bound80_host=host):
                    status, _h, payload, _raw = self._http(
                        "/api/meta", headers={"Host": host})
                    self.assertEqual(status, 200, payload)
            for host in ("127.0.0.1:81", f"127.0.0.1:{self.port}"):
                with self.subTest(bound80_bad_host=host):
                    status, _h, payload, _raw = self._http(
                        "/api/meta", headers={"Host": host})
                    self.assertEqual(status, 403)
                    self.assertEqual(payload["code"], "invalid_host")
            for origin in ("http://127.0.0.1", "http://localhost",
                           "http://127.0.0.1:80",
                           "https://127.0.0.1:80"):
                with self.subTest(bound80_origin=origin):
                    status, _h, payload, _raw = self._http(
                        "/api/meta",
                        headers={"Host": "127.0.0.1:80",
                                 "Origin": origin})
                    self.assertEqual(status, 200, payload)
            for origin in ("https://127.0.0.1", "https://localhost",
                           "http://127.0.0.1:81",
                           "https://127.0.0.1:443"):
                with self.subTest(bound80_bad_origin=origin):
                    status, _h, payload, _raw = self._http(
                        "/api/meta",
                        headers={"Host": "127.0.0.1:80",
                                 "Origin": origin})
                    self.assertEqual(status, 403)
                    self.assertEqual(payload["code"], "invalid_origin")
        # bound_port=443：Host 缺端口仍拒绝（只有 80 是 Host 默认），
        # https Origin 缺端口允许、http 缺端口拒绝
        with mock.patch.object(handler, "_bound_port", return_value=443):
            status, _h, payload, _raw = self._http(
                "/api/meta", headers={"Host": "127.0.0.1"})
            self.assertEqual(status, 403)
            self.assertEqual(payload["code"], "invalid_host")
            status, _h, payload, _raw = self._http(
                "/api/meta", headers={"Host": "127.0.0.1:443"})
            self.assertEqual(status, 200, payload)
            for origin in ("https://127.0.0.1", "https://localhost",
                           "https://127.0.0.1:443",
                           "http://127.0.0.1:443"):
                with self.subTest(bound443_origin=origin):
                    status, _h, payload, _raw = self._http(
                        "/api/meta",
                        headers={"Host": "127.0.0.1:443",
                                 "Origin": origin})
                    self.assertEqual(status, 200, payload)
            for origin in ("http://127.0.0.1", "http://localhost",
                           "https://127.0.0.1:444"):
                with self.subTest(bound443_bad_origin=origin):
                    status, _h, payload, _raw = self._http(
                        "/api/meta",
                        headers={"Host": "127.0.0.1:443",
                                 "Origin": origin})
                    self.assertEqual(status, 403)
                    self.assertEqual(payload["code"], "invalid_origin")

    def test_nan_infinity_json_rejected_and_output_valid(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            body = (
                '{"schema":"deterline.visual-request/v1","kind":"room",'
                '"options":{"value":' + token + "}}"
            ).encode("utf-8")
            with self.subTest(token=token):
                status, _h, payload, raw = self._http(
                    "/api/visual", method="POST", body=body)
                self.assertEqual(status, 400)
                self._assert_error_shape(payload)
                self.assertEqual(payload["code"], "invalid_json")
                self.assertNotIn(b"NaN", raw)
                self.assertNotIn(b"Infinity", raw)
        # 共享 _read_json 的 /api/validate 同样拒绝
        status, _h, payload, raw = self._http(
            "/api/validate", method="POST",
            body=b'{"text":"x","n":NaN}')
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_json")
        self.assertNotIn(b"NaN", raw)
        # 合法 JSON 请求正常 200，输出不含非法字面量
        status, _h, payload, raw = self._http(
            "/api/visual", method="POST",
            body=_req("text", defn_text=core.DEMO_TEXT))
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertNotIn(b"NaN", raw)
        self.assertNotIn(b"Infinity", raw)
        decoded = json.loads(raw.decode("utf-8"))
        self.assertEqual(decoded["kind"], "text")

    def test_send_json_serialization_failure_no_stack_leak(self):
        fake_view = {
            "schema": visual.VISUAL_SCHEMA,
            "kind": "route",
            "data": {"bad": float("nan")},
        }
        with mock.patch.object(
                wb_server.visual, "build_view", return_value=fake_view):
            status, _h, payload, raw = self._http(
                "/api/visual", method="POST",
                body=_req("route", defn_text=core.DEMO_TEXT))
        self.assertEqual(status, 500)
        self.assertEqual(set(payload), {"ok", "error", "code"})
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["code"], "internal")
        self.assertNotIn(b"Traceback", raw)
        self.assertNotIn(b"NaN", raw)
        self.assertNotIn(b"Infinity", raw)


class TestVisualCliStrictJson(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="deterline_visual_http_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def _write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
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

    def test_cli_nan_infinity_rejected_json_and_human(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            path = self._write(
                f"bad_{token}.json",
                '{"schema":"deterline.visual-request/v1","kind":"room",'
                '"options":{"value":' + token + "}}")
            with self.subTest(token=token, mode="json"):
                code, out, err = self._run_cli(
                    "visual", "--value", str(path), "--json")
                self.assertEqual(code, 1)
                self.assertEqual(err, "")
                payload = json.loads(out)
                self.assertEqual(
                    payload["schema"], visual.VISUAL_SCHEMA)
                self.assertIn("JSON", payload["error"])
                self.assertNotIn("NaN", out)
                self.assertNotIn("Infinity", out)
            with self.subTest(token=token, mode="human"):
                code, out, err = self._run_cli(
                    "visual", "--value", str(path))
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("✗ visual 拒绝:", err)
                self.assertIn("JSON", err)
                self.assertNotIn("NaN", err)
                self.assertNotIn("Infinity", err)

    def test_cli_valid_json_still_works(self):
        path = self._write(
            "valid.json",
            json.dumps(_req("text", defn_text=core.DEMO_TEXT),
                       ensure_ascii=False))
        code, out, err = self._run_cli(
            "visual", "--value", str(path), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["kind"], "text")
        self.assertNotIn("NaN", out)
        self.assertNotIn("Infinity", out)
        code, out, err = self._run_cli("visual", "--value", str(path))
        self.assertEqual(code, 0, err)
        self.assertIn("--- visual text", out)

    def test_cli_output_nan_fails_cleanly(self):
        path = self._write(
            "valid.json",
            json.dumps(_req("text", defn_text=core.DEMO_TEXT),
                       ensure_ascii=False))
        fake_view = {
            "schema": visual.VISUAL_SCHEMA,
            "kind": "custom",
            "data": {"bad": float("nan")},
        }
        with mock.patch.object(
                visual, "build_view", return_value=fake_view):
            code, out, err = self._run_cli(
                "visual", "--value", str(path), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
        self.assertIn("error", payload)
        self.assertNotIn("NaN", out)
        self.assertNotIn("Infinity", out)
        with mock.patch.object(
                visual, "build_view", return_value=fake_view):
            code, out, err = self._run_cli(
                "visual", "--value", str(path))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("✗ visual 拒绝:", err)
        self.assertNotIn("NaN", err)
        self.assertNotIn("Infinity", err)

    def test_cmd_visual_direct_json_nan_rejected(self):
        path = self._write(
            "bad.json",
            '{"schema":"deterline.visual-request/v1","kind":"room",'
            '"options":{"value":NaN}}')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = visual_cmd.cmd_visual(str(path), json_out=True)
        self.assertEqual(rc, 1)
        self.assertEqual(err.getvalue(), "")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
        self.assertNotIn("NaN", out.getvalue())

    def test_cli_bom_json_and_yaml_inputs(self):
        # BOM + JSON 请求
        request_path = self._write(
            "bom_request.json",
            "\ufeff" + json.dumps(
                _req("text", defn_text=core.DEMO_TEXT),
                ensure_ascii=False))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = visual_cmd.cmd_visual(str(request_path), json_out=True)
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["kind"], "text")
        self.assertNotIn("NaN", out.getvalue())
        # BOM + YAML 定义：去 BOM 后作为 route defn_text 发送
        yaml_path = self._write("bom_defn.yaml", "\ufeff" + core.DEMO_TEXT)
        request = visual_cmd._build_request_from_inputs(
            str(yaml_path), None)
        self.assertEqual(request["kind"], "route")
        self.assertEqual(request["defn_text"], core.DEMO_TEXT)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = visual_cmd.cmd_visual(str(yaml_path), json_out=True)
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["kind"], "route")
        self.assertNotIn("NaN", out.getvalue())
        # BOM 同样作用于 --value2 的第二份 YAML 定义
        other_path = self._write("bom_other.yaml", "\ufeff" + core.DEMO_TEXT)
        request2 = visual_cmd._build_request_from_inputs(
            str(yaml_path), str(other_path))
        self.assertEqual(request2["defn_text"], core.DEMO_TEXT)
        self.assertEqual(request2["defn_text_b"], core.DEMO_TEXT)

    def test_cli_route_defn_text_b_with_value2_explicit_error(self):
        route_path = self._write(
            "route_has_defn_text_b.json",
            json.dumps(_req(
                "route", defn_text=core.DEMO_TEXT,
                defn_text_b=core.DEMO_TEXT), ensure_ascii=False))
        other_path = self._write("other.yaml", core.DEMO_TEXT)
        message = "route 请求已含 defn_text_b，不能再给 --value2"
        with self.assertRaises(errors.ValidationError) as cm:
            visual_cmd._build_request_from_inputs(
                str(route_path), str(other_path))
        self.assertIn(message, str(cm.exception))
        # JSON 输出：exit 1 + 明确错误
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = visual_cmd.cmd_visual(
                str(route_path), value2=str(other_path), json_out=True)
        self.assertEqual(rc, 1)
        self.assertEqual(err.getvalue(), "")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["schema"], visual.VISUAL_SCHEMA)
        self.assertIn(message, payload["error"])
        self.assertNotIn("该请求类型不支持 --value2", payload["error"])
        # 人读输出：exit 1 + stderr
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = visual_cmd.cmd_visual(
                str(route_path), value2=str(other_path))
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("✗ visual 拒绝:", err.getvalue())
        self.assertIn(message, err.getvalue())
        # 其他不支持 --value2 的 kind 保持原拒绝
        receipt_path = self._write(
            "receipt.json",
            json.dumps(_req("receipt", receipts=[]), ensure_ascii=False))
        with self.assertRaises(errors.ValidationError) as cm:
            visual_cmd._build_request_from_inputs(
                str(receipt_path), str(other_path))
        self.assertIn("该请求类型不支持 --value2", str(cm.exception))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = visual_cmd.cmd_visual(
                str(receipt_path), value2=str(other_path), json_out=True)
        self.assertEqual(rc, 1)
        self.assertEqual(err.getvalue(), "")
        payload = json.loads(out.getvalue())
        self.assertIn("该请求类型不支持 --value2", payload["error"])


if __name__ == "__main__":
    unittest.main()
