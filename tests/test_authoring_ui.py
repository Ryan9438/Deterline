"""D04 创作流转工作台前端静态验收（只读、无浏览器、无 HTTP）。

覆盖：tab/panel/关键控件存在性、TAB_ORDER 与初始化/tab 切换、
bindAuthoringEvents 在 bindEvents 调用且只注册事件、
loadAuthoringPrefs/localStorage 仅 authoring 偏好键且不存请求/响应/model、
无危险 HTML sink/内联事件/外部 URL/本机路径、
POST /api/authoring 与纯 JSON 请求（不注入 model）、meta authoring 处理、
op 兜底列表 50、严格 JSON 解析与非有限数值拒绝、错误 code/error 显示、
结果摘要/导出/复制/预设/模板更新保护、CSS 响应式与 a11y。
真实浏览器点击、下载、剪贴板与键盘交互仍为前台待验卡，本测试只证明静态结构与绑定存在。
"""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ASSETS = REPO / "scripts" / "deterline" / "workbench_assets"


def _read(name):
    return (ASSETS / name).read_text(encoding="utf-8")


def _func_slice(text, name):
    """截取顶层 `function name(` 到下一个顶层函数声明（稳健全局定位）。"""
    marker = "function " + name + "("
    start = text.index(marker)
    end = text.find("\n  function ", start + len(marker))
    if end < 0:
        end = len(text)
    return text[start:end]


class TestAuthoringAssetsPresent(unittest.TestCase):
    def setUp(self):
        self.html = _read("index.html")
        self.app = _read("app.js")
        self.model = _read("model.js")
        self.css = _read("style.css")

    def test_authoring_tab_and_panel_exist(self):
        self.assertIn('id="tab-authoring"', self.html)
        self.assertIn('data-tab="authoring"', self.html)
        self.assertIn('aria-controls="panel-authoring"', self.html)
        self.assertIn('id="panel-authoring"', self.html)
        self.assertIn('data-panel="authoring"', self.html)
        self.assertIn("创作流转", self.html)
        self.assertIn('role="tab"', self.html)
        self.assertIn('role="tabpanel"', self.html)
        # tab 与 panel 位于 visual 之后、export 之前
        self.assertLess(self.html.index('id="tab-visual"'),
                        self.html.index('id="tab-authoring"'))
        self.assertLess(self.html.index('id="tab-authoring"'),
                        self.html.index('id="tab-export"'))
        self.assertLess(self.html.index('id="panel-visual"'),
                        self.html.index('id="panel-authoring"'))
        self.assertLess(self.html.index('id="panel-authoring"'),
                        self.html.index('id="panel-export"'))
        # TAB_ORDER 保持 D03 字面兼容，同时把 authoring 插入切换顺序
        self.assertIn(
            'var TAB_ORDER = ["project", "form", "resources", "history", '
            '"visual", "export"];', self.app)
        self.assertRegex(self.app, r'TAB_ORDER[\s\S]{0,200}"authoring"')
        self.assertIn('else if (name === "authoring")', self.app)
        self.assertIn('renderAuthoringPanel()', self.app)

    def test_key_authoring_controls_have_ids(self):
        required = [
            "authoringModule", "authoringOp", "authoringMetaInfo",
            "authoringModelHint", "authoringStatus", "authoringPresetsLabel",
            "authoringPresets", "authoringRequestFile",
            "authoringRequestApply", "authoringRequestClear",
            "authoringRequestJson", "authoringRequestParseError",
            "authoringResultSummary", "authoringResultJson",
            "authoringResultExport", "authoringResultCopy",
            "authoringResultMeta", "authoringExportStatus",
        ]
        missing = [cid for cid in required if f'id="{cid}"' not in self.html]
        self.assertEqual(missing, [], f"index.html 缺少创作流转控件 id: {missing}")

    def test_authoring_panel_module_options_and_controls(self):
        start = self.html.index('id="panel-authoring"')
        end = self.html.index('id="panel-export"', start)
        panel = self.html[start:end]
        for module in ("project", "localization", "assets"):
            self.assertIn(f'<option value="{module}">', panel,
                          f"authoringModule 缺少 {module} 选项")
        for label in ("多文件工程", "翻译与本地化", "原创素材"):
            self.assertIn(label, panel)
        self.assertIn('<select id="authoringModule"', panel)
        self.assertIn('<select id="authoringOp"></select>', panel)
        self.assertIn('<textarea id="authoringRequestJson"', panel)
        self.assertIn('accept=".json,text/json"', panel)
        self.assertIn('<pre id="authoringResultJson"', panel)
        self.assertIn('id="authoringResultExport"', panel)
        self.assertIn('id="authoringResultCopy"', panel)
        self.assertIn('id="authoringPresets"', panel)
        self.assertRegex(panel, r'id="authoringRequestParseError"[^>]*role="alert"')
        self.assertRegex(
            panel, r'id="authoringRequestParseError"[^>]*aria-live="assertive"')
        self.assertRegex(panel, r'id="authoringStatus"[^>]*role="status"')
        self.assertRegex(panel, r'id="authoringStatus"[^>]*aria-live="polite"')

    def test_no_unsafe_html_sinks_in_assets(self):
        for name, text in (("app.js", self.app), ("model.js", self.model),
                           ("index.html", self.html), ("style.css", self.css)):
            for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML",
                         "document.write", "eval(", "new Function"):
                self.assertNotIn(sink, text, f"{name} 不得含 {sink}")

    def test_no_inline_event_handlers_in_html(self):
        hits = re.findall(r'\son[a-z]+\s*=\s*"', self.html, flags=re.I)
        self.assertEqual(hits, [], f"index.html 不应使用内联事件处理器: {hits[:4]}")

    def test_no_external_urls_outside_svg_namespace(self):
        allowed = "http://www.w3.org/2000/svg"
        for name, text in (("app.js", self.app), ("model.js", self.model),
                           ("index.html", self.html), ("style.css", self.css)):
            urls = re.findall(r'https?://[^\s"\'<>)]+', text)
            bad = [u for u in urls if u != allowed]
            self.assertEqual(bad, [], f"{name} 含外部 URL: {bad[:5]}")

    def test_no_real_game_or_host_paths_in_assets(self):
        for name, text in (("app.js", self.app), ("model.js", self.model),
                           ("index.html", self.html)):
            for marker in ("/Users/", "Steam", "Library/Application Support",
                           "C:\\Users"):
                self.assertNotIn(marker, text,
                                 f"{name} 含真实路径标记 {marker}")
            occurrences = re.findall(r'.{0,12}game\.ios.{0,8}', text)
            for context in occurrences:
                self.assertTrue(
                    "<game.ios>" in context
                    or "&lt;game.ios&gt;" in context
                    or "< game.ios" in context,
                    f"{name} 含非占位 game.ios 引用: {context!r}")

    def test_css_has_authoring_styles_and_responsive(self):
        for token in (".authoring-panel", ".authoring-toolbar-row",
                      ".authoring-status", ".authoring-presets",
                      ".authoring-result-summary", ".authoring-metrics",
                      ".authoring-result-json",
                      ".authoring-diagnostic-group"):
            self.assertIn(token, self.css, f"style.css 缺少 {token}")
        self.assertIn("@media (max-width: 820px)", self.css)
        self.assertIn("prefers-reduced-motion", self.css)

    def test_model_authoring_exports_exist(self):
        for name in ("authoringModules", "authoringModuleLabel",
                     "authoringFallbackOps", "authoringNormalizeOps",
                     "authoringNormalizeMeta",
                     "authoringBuildRequestTemplate",
                     "authoringPresetList", "authoringSummarizeResult",
                     "authoringPrefsSerialize", "authoringPrefsParse"):
            self.assertIn(name + ":", self.model,
                          f"model.js 缺少导出 {name}")

    def test_model_fallback_ops_cover_fifty_ops(self):
        start = self.model.index("var AUTHORING_FALLBACK_OPS = {")
        end = self.model.index("};", start)
        block = self.model[start:end]
        expected = {"project": 16, "localization": 17, "assets": 17}
        total = 0
        for module, count in expected.items():
            pattern = (r'["\']?' + module + r'["\']?\s*:\s*\[(.*?)\]')
            match = re.search(pattern, block, re.S)
            self.assertIsNotNone(match, f"AUTHORING_FALLBACK_OPS 缺少 {module}")
            ops = re.findall(r'"([^"]+)"', match.group(1))
            self.assertEqual(len(ops), count,
                             f"{module} 应有 {count} 个 op，实际 {len(ops)}")
            self.assertEqual(len(set(ops)), count,
                             f"{module} op 不得重复")
            total += len(ops)
        self.assertEqual(total, 50)
        for sample in ("merge", "roundtrip_definition", "export_table",
                       "roundtrip", "catalog_validate", "rebuild_package"):
            self.assertIn(f'"{sample}"', block,
                          f"兜底 op 列表缺少 {sample}")


class TestAuthoringBindings(unittest.TestCase):
    def setUp(self):
        self.app = _read("app.js")
        self.html = _read("index.html")

    def test_bind_authoring_events_defined_and_called_from_bind_events(self):
        self.assertIn("function bindAuthoringEvents()", self.app)
        self.assertIn("function authoringOn(id, eventName, handler)", self.app)
        self.assertIn("bindAuthoringEvents();", self.app)
        bind_body = _func_slice(self.app, "bindEvents")
        self.assertIn("bindVisualEvents();", bind_body)
        self.assertIn("bindAuthoringEvents();", bind_body)
        self.assertIn("function renderAuthoringPanel()", self.app)
        self.assertIn("function renderAuthoringControls()", self.app)

    def test_key_authoring_controls_are_bound(self):
        pairs = [
            ("authoringModule", "change"),
            ("authoringOp", "change"),
            ("authoringRequestJson", "input"),
            ("authoringRequestFile", "change"),
            ("authoringRequestApply", "click"),
            ("authoringRequestClear", "click"),
            ("authoringResultExport", "click"),
            ("authoringResultCopy", "click"),
        ]
        body = _func_slice(self.app, "bindAuthoringEvents")
        for cid, event in pairs:
            self.assertRegex(
                body, r'authoringOn\(\s*"' + cid + r'"\s*,\s*"' + event + r'"',
                f"bindAuthoringEvents 未绑定 {cid}/{event}")
        # 预设按钮在 renderAuthoringPresets 中动态创建并绑定 click
        preset_body = _func_slice(self.app, "renderAuthoringPresets")
        self.assertIn('byId("authoringPresets")', preset_body)
        self.assertIn("authoringPresetList()", preset_body)
        self.assertIn('addEventListener("click"', preset_body)
        self.assertIn("authoringApplyPreset", preset_body)

    def test_authoring_bind_events_do_not_fetch_or_write_disk(self):
        body = _func_slice(self.app, "bindAuthoringEvents")
        self.assertIn('authoringOn("authoringModule", "change"', body)
        self.assertIn('authoringOn("authoringRequestApply", "click"', body)
        self.assertNotIn("/api/file", body)
        self.assertNotIn("fetch(", body)
        self.assertNotIn("XMLHttpRequest", body)
        self.assertIn("readFileText(", body)
        self.assertIn("requestAuthoring()", body)

    def test_posts_pure_json_to_authoring_without_model(self):
        self.assertIn('apiJson("POST", "/api/authoring"', self.app)
        body = _func_slice(self.app, "requestAuthoring")
        self.assertIn('apiJson("POST", "/api/authoring", parsed.value)', body)
        self.assertIn("authoringParseStrictJson", body)
        self.assertIn("authoringValidateRequestShape", body)
        self.assertNotIn("model", body.lower(),
                         "requestAuthoring 不得注入 model")
        self.assertNotIn("fetch(", body)
        self.assertNotIn("/api/file", body)
        self.assertIn("renderAuthoringResult(result)", body)
        self.assertIn("showAuthoringError(err)", body)

    def test_strict_json_parse_rejects_non_finite_and_non_object(self):
        parse_body = _func_slice(self.app, "authoringParseStrictJson")
        self.assertIn("JSON.parse(raw)", parse_body)
        self.assertIn("authoringCheckFinite", parse_body)
        self.assertIn("2 * 1024 * 1024", parse_body)
        finite_body = _func_slice(self.app, "authoringCheckFinite")
        self.assertIn("isFinite(value)", finite_body)
        self.assertIn("NaN/Infinity", finite_body)
        self.assertIn("depth > 64", finite_body)
        shape_body = _func_slice(self.app, "authoringValidateRequestShape")
        self.assertIn("Array.isArray(value)", shape_body)
        self.assertIn("value.schema !== AUTHORING_SCHEMA", shape_body)
        self.assertIn("AUTHORING_MODULES.indexOf(value.module)", shape_body)
        self.assertIn("typeof value.op !== \"string\"", shape_body)

    def test_errors_display_code_and_error_text(self):
        details = _func_slice(self.app, "authoringErrorDetails")
        self.assertIn("err.data.code", details)
        self.assertIn("err.data.error", details)
        self.assertIn("function authoringErrorMessage(err)", self.app)
        self.assertIn("function showAuthoringError(err)", self.app)
        error_body = _func_slice(self.app, "showAuthoringError")
        self.assertIn("authoringErrorDetails(err)", error_body)
        self.assertIn("code:", error_body)
        self.assertIn("error:", error_body)
        self.assertIn("authoringResultSummary", error_body)
        self.assertIn("authoringResultJson", error_body)
        client_body = _func_slice(self.app, "showAuthoringRequestError")
        self.assertIn("authoringSetParseError(text)", client_body)
        self.assertIn("authoringRequestParseError", self.app)
        self.assertIn('role="alert"', self.html)
        self.assertIn('id="authoringRequestParseError"', self.html)
        self.assertIn("authoringSetParseError", self.app)

    def test_prefs_loaded_on_init_and_only_authoring_key(self):
        self.assertIn(
            'var AUTHORING_PREFS_KEY = "deterline.workbench.authoring.v1";',
            self.app)
        self.assertIn("function loadAuthoringPrefs()", self.app)
        self.assertIn("function saveAuthoringPrefs()", self.app)
        self.assertIn("loadAuthoringPrefs();", self.app)
        init_body = _func_slice(self.app, "init")
        self.assertIn("loadAuthoringPrefs();", init_body)
        self.assertRegex(
            init_body,
            r'bindEvents\(\);\s+loadVisualPrefs\(\);\s+selectTab\("project", '
            r'false\);\s+loadAuthoringPrefs\(\);')
        load_body = _func_slice(self.app, "loadAuthoringPrefs")
        self.assertIn("root.localStorage.getItem(AUTHORING_PREFS_KEY)",
                      load_body)
        self.assertIn("M.authoringPrefsParse", load_body)
        save_body = _func_slice(self.app, "saveAuthoringPrefs")
        self.assertIn("root.localStorage.setItem", save_body)
        self.assertIn("AUTHORING_PREFS_KEY", save_body)
        self.assertIn("M.authoringPrefsSerialize", save_body)
        # 不得出现任何 localStorage 字面量键（只经常量键访问）
        literal_keys = re.findall(
            r'localStorage\.(?:getItem|setItem)\(\s*["\']([^"\']+)', self.app)
        self.assertEqual(literal_keys, [])
        accesses = re.findall(
            r'localStorage\.(?:getItem|setItem|removeItem|clear)', self.app)
        self.assertGreaterEqual(len(accesses), 4)

    def test_prefs_do_not_store_request_response_model_or_results(self):
        collector = _func_slice(self.app, "authoringCollectPrefs")
        for forbidden in ("model", "request", "response", "result", "error",
                          "json", "summary", "structured", "responseText",
                          "requestText"):
            self.assertNotIn(forbidden, collector.lower(),
                             f"authoring 偏好收集不应包含 {forbidden}")
        # 偏好收集只保留 module/op 两个字段
        self.assertIn("module: a.module", collector)
        self.assertIn("op: a.op", collector)

    def test_meta_authoring_is_loaded_and_falls_back(self):
        self.assertIn("authoringMeta: null", self.app)
        self.assertIn("state.authoringMeta = M.authoringNormalizeMeta(",
                      self.app)
        self.assertIn("state.authoring.ops = M.authoringNormalizeOps(",
                      self.app)
        self.assertIn("meta.authoring", self.app)
        apply_body = _func_slice(self.app, "authoringApplyMeta")
        self.assertIn("meta.authoring", apply_body)
        self.assertIn("M.authoringNormalizeMeta", apply_body)
        self.assertIn("M.authoringNormalizeOps", apply_body)
        self.assertIn("renderAuthoringPresets()", apply_body)
        load_meta_body = _func_slice(self.app, "loadMeta")
        self.assertIn("authoringApplyMeta(meta);", load_meta_body)
        ensure_body = _func_slice(self.app, "authoringEnsureOps")
        self.assertIn("M.authoringNormalizeMeta(null)", ensure_body)
        self.assertIn("M.authoringNormalizeOps(null)", ensure_body)

    def test_template_update_preserves_user_edits_and_presets_fill(self):
        body = _func_slice(self.app, "authoringMaybeUpdateTemplate")
        self.assertIn("authoringBuildRequestTemplate", body)
        self.assertIn("templateText", body)
        self.assertIn("current !== previous", body)
        self.assertIn("node.value = text", body)
        preset_body = _func_slice(self.app, "authoringApplyPreset")
        self.assertIn("JSON.stringify(preset.request, null, 2)", preset_body)
        self.assertIn("node.value = text", preset_body)
        self.assertIn("templateText = text", preset_body)
        self.assertIn("saveAuthoringPrefs()", preset_body)

    def test_result_render_export_copy_and_model_hint(self):
        render_body = _func_slice(self.app, "renderAuthoringResult")
        self.assertIn("authoringSummarizeResult", render_body)
        self.assertIn("authoringGroupPreview", render_body)
        self.assertIn("authoring-badges", render_body)
        self.assertIn("authoringResultJson", render_body)
        self.assertIn("authoringResultMeta", render_body)
        export_body = _func_slice(self.app, "authoringExportResult")
        self.assertIn("downloadText(", export_body)
        self.assertIn("application/json;charset=utf-8", export_body)
        self.assertIn("authoringResultJsonString()", export_body)
        copy_body = _func_slice(self.app, "authoringCopyResult")
        self.assertIn("copyText(", copy_body)
        self.assertIn("authoringResultJsonString()", copy_body)
        self.assertIn(".catch(function (err)", copy_body)
        self.assertIn("navigator.clipboard", self.app)
        self.assertIn("execCommand", self.app)
        self.assertIn('authoringOn("authoringResultExport", "click", '
                      'authoringExportResult)', self.app)
        self.assertIn('authoringOn("authoringResultCopy", "click", '
                      'authoringCopyResult)', self.app)
        self.assertIn("function renderAuthoringModelHint()", self.app)
        hint_body = _func_slice(self.app, "renderAuthoringModelHint")
        self.assertIn("不会自动把 model 注入 authoring 请求", hint_body)
        self.assertIn("patch_id", hint_body)
        self.assertIn("function onAuthoringModelChanged()", self.app)
        self.assertGreaterEqual(
            self.app.count("onAuthoringModelChanged();"), 2)
        after_body = _func_slice(self.app, "afterModelChanged")
        self.assertIn("onAuthoringModelChanged();", after_body)
        self.assertIn("onVisualModelChanged();", after_body)
        load_state_body = _func_slice(self.app, "loadModelState")
        self.assertIn("onAuthoringModelChanged();", load_state_body)

    def test_select_tab_handles_authoring(self):
        body = _func_slice(self.app, "selectTab")
        self.assertIn('else if (name === "authoring")', body)
        self.assertIn("renderAuthoringPanel();", body)


class TestAuthoringUiConventions(unittest.TestCase):
    def test_no_forbidden_node_runner_or_subprocess_in_assets(self):
        # 静态资产不得依赖 node --test / 子进程 / 外部库 URL。
        for name in ("app.js", "model.js", "index.html"):
            text = _read(name)
            self.assertNotIn("node --test", text)
            self.assertNotIn("child_process", text)
            self.assertNotIn("require(", text)
        app = _read("app.js")
        self.assertIn("root.localStorage", app)
        self.assertNotIn("sessionStorage", app)


if __name__ == "__main__":
    unittest.main()
