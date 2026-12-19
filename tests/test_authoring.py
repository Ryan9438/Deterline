"""D04 创作流转 CLI / 路由集成测试（纯离线，进程内；无网络/外部进程）。

覆盖：
- 路由 describe/supported_ops/三模块 op 分发与 envelope 拒绝；
- CLI 成功/失败（--json 与人读）、BOM、非法 JSON、NaN/Infinity/-Infinity、
  缺失 --value、文件不存在/非 UTF-8/空文件/非对象/缺必需键、YAML 拒绝、
  未知 schema/module/op、输出非有限守卫、人读摘要健壮与截断；
- 三模块代表样例经 cmd_authoring 临时 JSON 文件直调：
  project/merge、assets/catalog_validate、localization/export_table；
- 命令注册（COMMANDS/_authoring_any/cmd 签名）、commands.json 与文档同步。

约束：仅 tempfile + Path.write_text，不使用外部进程/网络库/内置 open 写。
"""

import contextlib
import inspect
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import authoring, assets, errors, localization, project  # noqa: E402
from deterline.cmds import authoring as authoring_cmd  # noqa: E402

CH_ONE = """rooms:
  start: room_ruins1
npcs:
  requester:
    room: start
    object: obj_npc_marker
    x: 220
    y: 280
    range: 60
    prompt: '* Help me?'
    once: true
order:
  - npc:requester
"""

MANIFEST = {
    "schema": project.PROJECT_SCHEMA,
    "patch_id": "det_test_authoring",
    "cjk": False,
    "chapters": ["one"],
    "texts": [],
    "assets": None,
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

LOC_DEFN = r"""schema: deterline.storyline/v2
patch_id: det_authoring_sample
cjk: false
rooms:
  start: room_sample_start
npcs:
  guide:
    room: start
    object: obj_npc_marker
    x: 120
    y: 100
    prompt: "* Hello./%%"
    once: true
order:
  - npc:guide
"""


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _request(module, op, **fields):
    req = {
        "schema": authoring.REQUEST_SCHEMA,
        "module": module,
        "op": op,
    }
    req.update(fields)
    return req


def _project_files():
    return {
        "project.json": _json(MANIFEST),
        "chapters/one.yaml": CH_ONE,
    }


class TestRouterEnvelope(unittest.TestCase):
    def test_describe_and_supported_ops_are_consistent(self):
        desc = authoring.describe()
        self.assertEqual(desc["schema"], "deterline.author-request/v1")
        self.assertEqual(desc["modules"], ["project", "localization", "assets"])
        self.assertEqual(desc["counts"],
                         {"project": 16, "localization": 17, "assets": 17})
        self.assertEqual(desc["total_ops"], 50)
        self.assertEqual(desc["ops"], authoring.supported_ops())
        for module in authoring.MODULES:
            self.assertEqual(len(authoring.supported_ops(module)),
                             desc["counts"][module])
        with self.assertRaises(errors.ValidationError):
            authoring.supported_ops("visual")

    def test_envelope_rejections(self):
        cases = [
            ("non-dict", ["not", "a", "request"]),
            ("wrong schema", {"schema": "deterline.other/v1",
                              "module": "project", "op": "merge"}),
            ("missing schema", {"module": "project", "op": "merge"}),
            ("bad module", {"schema": authoring.REQUEST_SCHEMA,
                            "module": "visual", "op": "merge"}),
            ("missing module", {"schema": authoring.REQUEST_SCHEMA,
                                "op": "merge"}),
            ("bad op type", {"schema": authoring.REQUEST_SCHEMA,
                             "module": "project", "op": 7}),
            ("empty op", {"schema": authoring.REQUEST_SCHEMA,
                          "module": "project", "op": ""}),
            ("unknown op", {"schema": authoring.REQUEST_SCHEMA,
                            "module": "project", "op": "no_such_op"}),
            ("cross-module op", {"schema": authoring.REQUEST_SCHEMA,
                                 "module": "project",
                                 "op": "catalog_validate"}),
            ("wrong notice", {"schema": authoring.REQUEST_SCHEMA,
                              "module": "localization", "op": "merge"}),
        ]
        for label, request in cases:
            with self.subTest(label=label):
                with self.assertRaises(errors.ValidationError) as ctx:
                    authoring.handle_request(request)
                self.assertTrue(str(ctx.exception))

    def test_all_ops_dispatch_to_own_module_handler(self):
        for module in authoring.MODULES:
            calls = []

            def fake(req):
                calls.append(dict(req))
                return {"schema": f"deterline.test.{module}/v1"}

            with mock.patch.dict(authoring._MODULE_HANDLERS,
                                 {module: fake}):
                for op in authoring.OPS_BY_MODULE[module]:
                    request = _request(module, op)
                    result = authoring.handle_request(request)
                    self.assertEqual(result["schema"],
                                     f"deterline.test.{module}/v1")
                    self.assertEqual(result["module"], module)
                    self.assertEqual(result["op"], op)
            self.assertEqual(
                [item["op"] for item in calls],
                list(authoring.OPS_BY_MODULE[module]),
                f"{module} op 分发序列漂移")

    def test_invalid_handler_results_and_resource_errors(self):
        with mock.patch.dict(authoring._MODULE_HANDLERS,
                             {"project": lambda req: {"ok": True}}):
            with self.assertRaises(errors.ValidationError) as ctx:
                authoring.handle_request(_request("project", "merge"))
            self.assertIn("缺少 schema", str(ctx.exception))

        def _recursion(_req):
            raise RecursionError("deep")

        with mock.patch.dict(authoring._MODULE_HANDLERS,
                             {"project": _recursion}):
            with self.assertRaises(errors.ValidationError) as ctx:
                authoring.handle_request(_request("project", "merge"))
            self.assertIn("嵌套", str(ctx.exception))

        def _memory(_req):
            raise MemoryError("big")

        with mock.patch.dict(authoring._MODULE_HANDLERS,
                             {"project": _memory}):
            with self.assertRaises(errors.ValidationError) as ctx:
                authoring.handle_request(_request("project", "merge"))
            self.assertIn("过大", str(ctx.exception))

        def _value_error(_req):
            raise ValueError("Out of range float values: inf")

        with mock.patch.dict(authoring._MODULE_HANDLERS,
                             {"project": _value_error}):
            with self.assertRaises(errors.ValidationError) as ctx:
                authoring.handle_request(_request("project", "merge"))
            self.assertIn("非法或不可序列化", str(ctx.exception))

        def _inf_result(_req):
            return {"schema": "deterline.test/v1", "value": float("inf")}

        with mock.patch.dict(authoring._MODULE_HANDLERS,
                             {"project": _inf_result}):
            with self.assertRaises(errors.ValidationError) as ctx:
                authoring.handle_request(_request("project", "merge"))
            self.assertIn("非有限", str(ctx.exception))

    def test_nonfinite_request_values_rejected_before_dispatch(self):
        called = []

        def fake(req):
            called.append(True)
            return {"schema": "deterline.test/v1"}

        with mock.patch.dict(authoring._MODULE_HANDLERS,
                             {"project": fake}):
            for bad in (float("inf"), float("nan"), -float("inf")):
                with self.subTest(bad=bad):
                    with self.assertRaises(errors.ValidationError) as ctx:
                        authoring.handle_request({
                            "schema": authoring.REQUEST_SCHEMA,
                            "module": "project", "op": "merge",
                            "nested": {"values": [bad]}})
                    self.assertIn("非有限", str(ctx.exception))
        self.assertEqual(called, [], "非有限值必须在分发前被拒绝")


class TestAuthoringCliSuccess(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(
            prefix="deterline_authoring_cli_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _write_json(self, name, payload, *, bom=False):
        text = _json(payload)
        if bom:
            text = "\ufeff" + text
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def _write_raw(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def _call_cmd(self, value, json_out=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = authoring_cmd.cmd_authoring(value, json_out=json_out)
        return rc, out.getvalue(), err.getvalue()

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

    def test_project_merge_direct_cmd_json_and_human(self):
        path = self._write_json(
            "project_merge.json",
            _request("project", "merge", files=_project_files()))
        rc, out, err = self._call_cmd(str(path), json_out=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["schema"], project.MERGE_SCHEMA)
        self.assertEqual(payload["module"], "project")
        self.assertEqual(payload["op"], "merge")
        self.assertEqual(payload["patch_id"], "det_test_authoring")
        self.assertEqual(len(payload["defn_sha256"]), 64)
        self.assertIn("deterline.storyline/v2", payload["merged_defn_text"])
        self.assertIn("\n  ", out, "--json 应为 indent=2")

        rc, out, err = self._call_cmd(str(path), json_out=False)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        self.assertIn(
            "--- authoring project/merge（schema: "
            "deterline.author-project-merge/v1） ---", out)
        self.assertIn("ok: true", out)
        self.assertIn("patch_id: det_test_authoring", out)
        self.assertIn("summary:", out)
        self.assertIn("defn_sha256:", out)
        self.assertIn("完整结果请用 --json 查看", out)
        self.assertNotIn("merged_defn_text", out,
                         "人读摘要不得整包打印大字段")

    def test_assets_catalog_validate_direct_cmd(self):
        path = self._write_json(
            "assets.json",
            _request("assets", "catalog_validate",
                     catalog={"assets": [ASSET]}))
        rc, out, err = self._call_cmd(str(path), json_out=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["schema"], assets.CATALOG_SCHEMA)
        self.assertEqual(payload["module"], "assets")
        self.assertEqual(payload["op"], "catalog_validate")
        self.assertEqual(payload["count"], 1)
        self.assertEqual(len(payload["catalog_sha256"]), 64)

        rc, out, err = self._call_cmd(str(path), json_out=False)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        self.assertIn("--- authoring assets/catalog_validate", out)
        self.assertIn("count: 1", out)
        self.assertIn("catalog_sha256:", out)
        self.assertIn("完整结果请用 --json 查看", out)

    def test_localization_export_table_direct_cmd(self):
        path = self._write_json(
            "loc.json",
            _request("localization", "export_table",
                     defn_text=LOC_DEFN, lang="en"))
        rc, out, err = self._call_cmd(str(path), json_out=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["schema"], localization.TEXT_TABLE_SCHEMA)
        self.assertEqual(payload["module"], "localization")
        self.assertEqual(payload["op"], "export_table")
        self.assertEqual(len(payload["entries"]), 1)
        self.assertEqual(payload["summary"]["entry_count"], 1)

        rc, out, err = self._call_cmd(str(path), json_out=False)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        self.assertIn("--- authoring localization/export_table", out)
        self.assertIn("summary:", out)
        self.assertIn("entry_count=1", out)
        self.assertIn("entries: 1 项", out)
        self.assertIn("完整结果请用 --json 查看", out)

    def test_bom_request_file_supported(self):
        path = self._write_json(
            "bom.json",
            _request("localization", "export_table",
                     defn_text=LOC_DEFN, lang="en"),
            bom=True)
        rc, out, err = self._call_cmd(str(path), json_out=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["schema"], localization.TEXT_TABLE_SCHEMA)
        self.assertEqual(payload["summary"]["entry_count"], 1)

    def test_cli_main_success_json_and_human(self):
        path = self._write_json(
            "loc_cli.json",
            _request("localization", "export_table",
                     defn_text=LOC_DEFN, lang="en"))
        code, out, err = self._run_cli(
            "authoring", "--value", str(path), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["ok"], True)
        self.assertEqual(payload["module"], "localization")
        code, out, err = self._run_cli(
            "authoring", "--value", str(path))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("--- authoring localization/export_table", out)


class TestAuthoringCliFailures(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(
            prefix="deterline_authoring_fail_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.valid = self.root / "valid.json"
        self.valid.write_text(
            _json(_request("localization", "export_table",
                           defn_text=LOC_DEFN, lang="en")),
            encoding="utf-8")

    def _write_raw(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def _write_json(self, name, payload):
        path = self.root / name
        path.write_text(_json(payload), encoding="utf-8")
        return path

    def _call_cmd(self, value, json_out=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = authoring_cmd.cmd_authoring(value, json_out=json_out)
        return rc, out.getvalue(), err.getvalue()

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

    def _assert_json_error(self, out, err, *, code=None, contains=None):
        self.assertEqual(err, "", "--json 失败模式 stderr 必须安静")
        payload = json.loads(out)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["schema"],
                         authoring_cmd.ERROR_SCHEMA)
        self.assertEqual(payload["request_schema"],
                         authoring.REQUEST_SCHEMA)
        self.assertIsInstance(payload["error"], str)
        self.assertTrue(payload["error"])
        self.assertIsInstance(payload["code"], str)
        self.assertTrue(payload["code"])
        if code is not None:
            self.assertEqual(payload["code"], code)
        if contains is not None:
            self.assertIn(contains, payload["error"])
        return payload

    def _assert_human_error(self, out, err, *, contains=None):
        self.assertEqual(out, "", "人读失败模式 stdout 应为空")
        self.assertIn("✗ authoring 拒绝:", err)
        if contains is not None:
            self.assertIn(contains, err)

    def test_missing_value_direct_and_cli(self):
        rc, out, err = self._call_cmd(None, json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="missing_value",
                                contains="--value")
        rc, out, err = self._call_cmd("  ", json_out=False)
        self.assertEqual(rc, 1)
        self._assert_human_error(out, err, contains="--value")

        code, out, err = self._run_cli("authoring", "--json")
        self.assertEqual(code, 1)
        self._assert_json_error(out, err, code="missing_value",
                                contains="--value")
        code, out, err = self._run_cli("authoring")
        self.assertEqual(code, 1)
        self._assert_human_error(out, err, contains="--value")

    def test_missing_file_and_non_utf8(self):
        missing = self.root / "nope.json"
        rc, out, err = self._call_cmd(str(missing), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="file_not_found",
                                contains="文件不存在")
        rc, out, err = self._call_cmd(str(missing), json_out=False)
        self.assertEqual(rc, 1)
        self._assert_human_error(out, err, contains="文件不存在")

        bad_utf8 = self.root / "bad_utf8.json"
        bad_utf8.write_bytes(b"\xff\xfe{}")
        rc, out, err = self._call_cmd(str(bad_utf8), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="invalid_encoding",
                                contains="UTF-8")

    def test_empty_invalid_json_and_yaml_no_inference(self):
        empty = self._write_raw("empty.json", "   ")
        rc, out, err = self._call_cmd(str(empty), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="invalid_json",
                                contains="为空")

        bad = self._write_raw("bad.json", "{bad")
        rc, out, err = self._call_cmd(str(bad), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="invalid_json",
                                contains="JSON")
        rc, out, err = self._call_cmd(str(bad), json_out=False)
        self.assertEqual(rc, 1)
        self._assert_human_error(out, err, contains="JSON")

        yaml_like = self._write_raw(
            "req.yaml",
            "schema: deterline.author-request/v1\nmodule: project\nop: merge\n")
        rc, out, err = self._call_cmd(str(yaml_like), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="invalid_json",
                                contains="JSON")

    def test_nan_and_infinity_rejected(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                path = self._write_raw(
                    f"nonfinite_{token}.json",
                    '{"schema":"' + authoring.REQUEST_SCHEMA
                    + '","module":"project","op":"merge","x":'
                    + token + "}")
                rc, out, err = self._call_cmd(str(path), json_out=True)
                self.assertEqual(rc, 1)
                self._assert_json_error(out, err, code="invalid_json",
                                        contains="非有限")
        # 1e999 是合法 JSON 数字但解析为 inf：解析通过，路由有限值守卫拒绝
        overflow = self._write_raw(
            "overflow.json",
            '{"schema":"' + authoring.REQUEST_SCHEMA
            + '","module":"localization","op":"layout_check",'
            '"entries":[{"id":"npc:a:prompt","text":"* x/%%"}],'
            '"line_width":1e999}')
        rc, out, err = self._call_cmd(str(overflow), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="validation",
                                contains="非有限")
        rc, out, err = self._call_cmd(str(overflow), json_out=False)
        self.assertEqual(rc, 1)
        self._assert_human_error(out, err, contains="非有限")

    def test_top_level_and_required_keys_validation(self):
        for label, text in (
                ("array", "[1, 2]"),
                ("string", '"request"'),
                ("number", "5")):
            with self.subTest(label=label):
                path = self._write_raw(f"top_{label}.json", text)
                rc, out, err = self._call_cmd(str(path), json_out=True)
                self.assertEqual(rc, 1)
                self._assert_json_error(out, err, code="invalid_request",
                                        contains="顶层必须是对象")
        for missing, payload in (
                ("schema", {"module": "project", "op": "merge"}),
                ("module", {"schema": authoring.REQUEST_SCHEMA,
                            "op": "merge"}),
                ("op", {"schema": authoring.REQUEST_SCHEMA,
                        "module": "project"})):
            with self.subTest(missing=missing):
                path = self._write_json(
                    f"missing_{missing}.json", payload)
                rc, out, err = self._call_cmd(str(path), json_out=True)
                self.assertEqual(rc, 1)
                self._assert_json_error(out, err, code="invalid_request",
                                        contains=missing)

    def test_unknown_schema_module_and_op(self):
        cases = [
            ("wrong_schema", "project", "merge",
             "deterline.author-request/v1"),
            ("bad_module", "visual", "merge",
             "project/localization/assets"),
            ("bad_op", "project", "no_such_op", "不支持"),
        ]
        for name, module, op, phrase in cases:
            with self.subTest(name=name):
                payload = _request(module, op)
                if name == "wrong_schema":
                    payload["schema"] = "deterline.other/v1"
                path = self._write_json(f"{name}.json", payload)
                rc, out, err = self._call_cmd(str(path), json_out=True)
                self.assertEqual(rc, 1)
                body = self._assert_json_error(
                    out, err, code="validation", contains=phrase)
                self.assertEqual(body.get("module"), module)
                self.assertEqual(body.get("op"), op)
                rc, out, err = self._call_cmd(str(path), json_out=False)
                self.assertEqual(rc, 1)
                self._assert_human_error(out, err, contains=phrase)

    def test_cli_main_failure_json_and_human(self):
        bad = self._write_raw("cli_bad.json", "{bad")
        code, out, err = self._run_cli(
            "authoring", "--value", str(bad), "--json")
        self.assertEqual(code, 1)
        self._assert_json_error(out, err, code="invalid_json",
                                contains="JSON")
        code, out, err = self._run_cli(
            "authoring", "--value", str(bad))
        self.assertEqual(code, 1)
        self._assert_human_error(out, err, contains="JSON")

        unknown = self._write_json(
            "cli_unknown.json", _request("project", "no_such_op"))
        code, out, err = self._run_cli(
            "authoring", "--value", str(unknown), "--json")
        self.assertEqual(code, 1)
        self._assert_json_error(out, err, code="validation",
                                contains="不支持")

    def test_non_finite_output_rejected_in_json_mode(self):
        with mock.patch.object(
                authoring, "handle_request",
                return_value={"schema": "deterline.test/v1", "ok": True,
                              "value": float("nan")}):
            rc, out, err = self._call_cmd(str(self.valid), json_out=True)
        self.assertEqual(rc, 1)
        self._assert_json_error(out, err, code="invalid_output",
                                contains="非有限")

    def test_human_summary_is_robust_and_bounded(self):
        out = authoring_cmd._human_summary({
            "module": "project", "op": "merge",
            "schema": "deterline.test/v1", "ok": True,
        })
        self.assertIn("--- authoring project/merge", out)
        self.assertIn("ok: true", out)
        self.assertIn("顶层键:", out)
        self.assertIn("完整结果请用 --json 查看", out)

        huge = "A" * 4000
        result = {
            "module": "assets", "op": "batch_replace",
            "schema": "deterline.asset-batch-replace/v1", "ok": True,
            "summary": {"count": 4, "by_field": {"prompt": 2, "no_text": 2}},
            "counts": {"changed": 3},
            "errors": [{"code": "e1", "message": "坏" * 500},
                       {"code": "e2"}, {"code": "e3"}, {"code": "e4"}],
            "diagnostics": [{"code": "d1", "field": "x"}],
            "warnings": ["w" * 500],
            "items": [{"id": "i1"}, {"id": "i2"}, {"id": "i3"},
                      {"id": "i4"}, {"id": "i5"}],
            "refs": [{"ref": "npc:a:prompt", "file": "ch1.yaml", "line": 3},
                     {"ref": "npc:b:prompt"}, {"ref": "npc:c:prompt"}],
            "matches": [{"file": "a", "line": 1, "before": "x",
                         "after": "y"}],
            "files": {"a.png": huge},
            "entries": [{"id": "one"}, {"id": "two"}],
        }
        out = authoring_cmd._human_summary(result)
        self.assertLess(len(out), 4000, "摘要不得整包展开大字段")
        self.assertNotIn(huge, out, "files 只显示数量，不打印内容")
        self.assertIn("summary:", out)
        self.assertIn("counts:", out)
        self.assertIn("by_field={no_text: 2, prompt: 2}", out)
        self.assertIn("errors: 4 项", out)
        self.assertIn("仅显示前 3 条", out)
        self.assertIn("refs: 3 项", out)
        self.assertIn("仅显示前 2 条", out)
        self.assertIn("files: 1 项", out)
        self.assertIn("entries: 2 项", out)
        self.assertIn("完整结果请用 --json 查看", out)


class TestAuthoringRegistrationAndDocs(unittest.TestCase):
    def test_registered_in_actions_and_dispatch(self):
        import deterline.command_handlers as handlers
        from deterline import cli as cli_mod
        self.assertIn("authoring", handlers.COMMANDS)
        self.assertEqual(set(handlers.COMMANDS["authoring"]), {"any"})
        self.assertIn("authoring", cli_mod.ACTION_CHOICES)
        args = types.SimpleNamespace(value="req.json", json=True)
        with mock.patch.object(
                handlers.cmds_authoring, "cmd_authoring",
                return_value=0) as fake:
            self.assertIsNone(handlers._authoring_any(args, None, None))
            fake.assert_called_once_with("req.json", json_out=True)
        args_plain = types.SimpleNamespace(value="req.json", json=False)
        with mock.patch.object(
                handlers.cmds_authoring, "cmd_authoring",
                return_value=3):
            with self.assertRaises(SystemExit) as ctx:
                handlers._authoring_any(args_plain, None, None)
            self.assertEqual(ctx.exception.code, 3)

    def test_cmd_wrapper_signature(self):
        sig = inspect.signature(authoring_cmd.cmd_authoring)
        self.assertEqual(list(sig.parameters), ["value", "json_out"])
        defaults = {k: p.default for k, p in sig.parameters.items()}
        self.assertEqual(defaults, {"value": None, "json_out": False})

    def test_commands_json_and_docs_sync(self):
        data = json.loads(
            (REPO / "scripts" / "commands.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["commands"]), 104)
        actions = {c["action"]: c for c in data["commands"]}
        self.assertIn("authoring", actions)
        entry = actions["authoring"]
        self.assertEqual(entry["group"], "author")
        self.assertEqual(entry["verify"], "static")
        self.assertTrue(entry["example"].startswith("authoring"))
        combined = " ".join(
            [entry["summary"]] + list(entry.get("notes", [])))
        for token in (
                "D04", "deterline.author-request/v1", "project",
                "localization", "assets", "50", "BOM", "严格 JSON",
                "NaN", "UTMT", "--json", "✗ authoring 拒绝:",
                "/api/authoring", "只读"):
            self.assertIn(token, combined)
        desc = authoring.describe()
        for op in desc["ops"]["project"] + desc["ops"]["localization"] \
                + desc["ops"]["assets"]:
            self.assertIn(op, entry["notes"][0])
        tools_dir = str(REPO / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import gen_docs
        self.assertEqual(gen_docs.check(), [])


if __name__ == "__main__":
    unittest.main()
