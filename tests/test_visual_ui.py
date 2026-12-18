"""D03 可视推演工作台前端静态验收（只读、无浏览器、无 HTTP）。

覆盖：资产存在性/关键控件与事件绑定/无危险 HTML sink/无外部 URL/
localStorage 仅偏爱键/错误 code 显示/base_map 去重兼容/locateDefinition/
非颜色图例与 a11y 骨架。真实浏览器点击交互仍为前台待验卡，
本测试只证明静态结构与绑定存在。
"""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ASSETS = REPO / "scripts" / "deterline" / "workbench_assets"


def _read(name):
    return (ASSETS / name).read_text(encoding="utf-8")


class TestVisualAssetsPresent(unittest.TestCase):
    def setUp(self):
        self.html = _read("index.html")
        self.app = _read("app.js")
        self.model = _read("model.js")
        self.css = _read("style.css")

    def test_visual_tab_and_panel_exist(self):
        self.assertIn('id="tab-visual"', self.html)
        self.assertIn('data-tab="visual"', self.html)
        self.assertIn('aria-controls="panel-visual"', self.html)
        self.assertIn('id="panel-visual"', self.html)
        self.assertIn('data-panel="visual"', self.html)
        self.assertIn("可视推演", self.html)
        self.assertIn(
            'var TAB_ORDER = ["project", "form", "resources", "history", '
            '"visual", "export"];', self.app)
        self.assertIn('else if (name === "visual")', self.app)

    def test_key_visual_controls_have_ids(self):
        required = [
            "visualKind", "visualRefresh", "visualPerf", "visualStatus",
            "visualDirtyHint", "visualWarnings", "visualA11y", "visualLegend",
            "visualRouteStart", "visualRouteGoals", "visualRouteGoalList",
            "visualRouteClosedList", "visualRouteCollapsed",
            "visualCompareText", "visualRoomSelect", "visualRoomViewportX",
            "visualRoomViewportY", "visualRoomViewportW",
            "visualRoomViewportH", "visualRoomBaseInput",
            "visualRoomBaseClear", "visualRoomBaseInfo", "visualSessionNpc",
            "visualSessionAnswer", "visualAddTrigger", "visualSessionRoom",
            "visualAddReenter", "visualAddSave", "visualSessionLoadCode",
            "visualAddLoad", "visualSessionStep", "visualSessionClear",
            "visualSessionTraceList", "visualTraceB", "visualTextNpc",
            "visualTextLanguage", "visualTextFont", "visualTextLineWidth",
            "visualTextGlyphChars", "visualTextPreviewField",
            "visualTextExportHint", "visualDiffFile", "visualDiffClear",
            "visualStructuredInput", "visualDiffExpected",
            "visualDiffStructuredB", "visualDiffLinks",
            "visualDiffParseError", "visualReceiptInput",
            "visualStageFilter", "visualReceiptClear",
            "visualReceiptSummary", "visualReceiptParseError",
            "visualCoordReadout", "visualMeasureReadout", "visualResult",
            "visualExportShot", "visualExportBundle", "visualExportReceipt",
            "visualExportStatus", "visualBundleSummary", "visualHandoff",
            "visualCopyHandoff", "visualRequestFile", "visualRequestJson",
            "visualRequestApply", "visualRequestClear",
            "visualRequestParseError",
        ]
        missing = [cid for cid in required if f'id="{cid}"' not in self.html]
        self.assertEqual(missing, [], f"index.html 缺少可视推演控件 id: {missing}")

    def test_visual_panel_has_five_kind_sections(self):
        for kind in ("route", "room", "session", "text", "diff", "receipt"):
            self.assertIn(f'data-visual-kind="{kind}"', self.html,
                          f"缺少 {kind} 控件区")
        for kind in ("route", "room", "session", "text", "diff", "receipt"):
            self.assertIn(f'<option value="{kind}">', self.html,
                          f"visualKind 缺少 {kind} 选项")

    def test_no_unsafe_html_sinks_in_assets(self):
        for name, text in (("app.js", self.app), ("model.js", self.model),
                           ("index.html", self.html)):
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
                self.assertNotIn(marker, text, f"{name} 含真实路径标记 {marker}")
            # <game.ios> 仅允许作为 D02 CLI 交接占位（前后带尖括号或转义）
            occurrences = re.findall(r'.{0,12}game\.ios.{0,8}', text)
            for context in occurrences:
                self.assertTrue(
                    "<game.ios>" in context
                    or "&lt;game.ios&gt;" in context
                    or "< game.ios" in context,
                    f"{name} 含非占位 game.ios 引用: {context!r}")


class TestVisualBindings(unittest.TestCase):
    def setUp(self):
        self.app = _read("app.js")
        self.model = _read("model.js")

    def test_bind_visual_events_defined_and_called(self):
        self.assertIn("function bindVisualEvents()", self.app)
        self.assertIn("bindVisualEvents();", self.app)
        self.assertIn("function visualOn(id, eventName, handler)", self.app)
        self.assertIn("function requestVisual()", self.app)
        self.assertIn("function renderVisualControls()", self.app)
        self.assertIn("function renderVisualPanel()", self.app)
        self.assertIn("function loadVisualPrefs()", self.app)
        self.assertIn("function saveVisualPrefs()", self.app)

    def test_key_controls_are_bound(self):
        controls = [
            "visualKind", "visualRefresh", "visualRouteStart",
            "visualRouteGoals", "visualCompareText", "visualRoomSelect",
            "visualRoomBaseInput", "visualRoomBaseClear",
            "visualSessionNpc", "visualSessionAnswer", "visualSessionRoom",
            "visualSessionLoadCode", "visualAddTrigger", "visualAddReenter",
            "visualAddSave", "visualAddLoad", "visualSessionStep",
            "visualSessionClear", "visualTraceB", "visualTextNpc",
            "visualTextLanguage", "visualTextFont", "visualTextLineWidth",
            "visualTextGlyphChars", "visualTextPreviewField",
            "visualDiffFile", "visualDiffClear", "visualStructuredInput",
            "visualDiffExpected", "visualDiffStructuredB", "visualDiffLinks",
            "visualReceiptInput", "visualReceiptClear", "visualStageFilter",
            "visualExportShot", "visualExportBundle", "visualExportReceipt",
            "visualCopyHandoff", "visualRequestFile", "visualRequestJson",
            "visualRequestApply", "visualRequestClear",
        ]
        missing = [cid for cid in controls if f'"{cid}"' not in self.app]
        self.assertEqual(missing, [],
                         f"app.js 未引用/绑定可视推演控件: {missing}")
        # 视口 x/y/w/h 通过 `visualRoomViewport` + 大写键拼接生成与绑定
        self.assertIn('"visualRoomViewport" + key.toUpperCase()', self.app)

    def test_visual_events_use_add_event_listener_not_write_disk(self):
        start = self.app.index("function bindVisualEvents()")
        end = self.app.index("/* ------------------------------------------------------------------ *", start)
        body = self.app[start:end]
        self.assertIn('"click"', body)
        self.assertIn('"change"', body)
        self.assertIn('"input"', body)
        self.assertNotIn("/api/file", body)
        self.assertNotIn("fetch(", body)
        self.assertNotIn("XMLHttpRequest", body)

    def test_posts_visual_and_bundle_only(self):
        self.assertIn('apiJson("POST", "/api/visual"', self.app)
        self.assertIn("function visualExportBundle()", self.app)
        self.assertIn("function visualExportShot()", self.app)
        self.assertIn("function visualExportReceipt()", self.app)
        self.assertIn("function visualCopyHandoff()", self.app)
        self.assertIn('visualRequestSchema()', self.app)
        self.assertIn('kind: "bundle"', self.app)

    def test_error_code_is_surfaced_as_text(self):
        self.assertIn("function visualErrorMessage(err)", self.app)
        self.assertIn("err.data.code", self.app)
        self.assertIn("showVisualError", self.app)

    def test_model_change_invalidates_visual(self):
        self.assertIn("function onVisualModelChanged()", self.app)
        # 调用点：afterModelChanged + loadModelState（定义本身不带分号）
        self.assertGreaterEqual(self.app.count("onVisualModelChanged();"), 2)
        self.assertIn("onVisualModelChanged();\n    renderForm();", self.app)
        self.assertIn("loadModelState", self.app)

    def test_visual_prefs_loaded_on_init(self):
        self.assertIn("loadVisualPrefs();", self.app)
        self.assertRegex(self.app,
                         r"bindEvents\(\);\s+loadVisualPrefs\(\);\s+selectTab")

    def test_local_storage_only_visual_prefs_key(self):
        self.assertIn('var VISUAL_PREFS_KEY = "deterline.workbench.visual.v1";',
                      self.app)
        self.assertIn("root.localStorage.setItem(\n        VISUAL_PREFS_KEY",
                      self.app)
        self.assertIn("root.localStorage.getItem(VISUAL_PREFS_KEY)", self.app)
        names = re.findall(r"localStorage\.(?:getItem|setItem|removeItem|clear)",
                           self.app)
        self.assertGreaterEqual(len(names), 2)
        # 不得出现其他 localStorage key 字面量
        keys = re.findall(r'localStorage\.(?:getItem|setItem)\(\s*"([^"]+)"',
                          self.app)
        self.assertEqual(keys, [])

    def test_prefs_do_not_store_model_or_large_payloads(self):
        start = self.app.index("function visualCollectPrefs()")
        end = self.app.index("function saveVisualPrefs()", start)
        body = self.app[start:end]
        for forbidden in ("model", "structuredText", "receipts", "traceBText",
                          "compareText"):
            self.assertNotIn(forbidden, body,
                             f"偏好收集不应包含 {forbidden}")

    def test_base_map_prefers_ref_and_keeps_fallback(self):
        self.assertIn("data.base_maps[String(base.ref)]", self.app)
        self.assertIn("spec.data_base64", self.app)
        self.assertIn("/^[A-Za-z0-9+/=]+$/", self.app)
        self.assertIn('"data:image/png;base64,"', self.app)
        self.assertIn("renderRoomBaseInfoFromView(room, data)", self.app)
        self.assertIn("renderRoomBaseMapImage(room, inner, w, h, data)",
                      self.app)

    def test_strict_request_key_cleanup(self):
        self.assertIn('typeof compareText === "string" && compareText.trim()',
                      self.app)
        # route options 不应无条件发送空数组
        start = self.app.index("function visualRouteOptions()")
        end = self.app.index("function visualRoomOptions()", start)
        body = self.app[start:end]
        self.assertNotIn("goals: route.goals.slice(),", body)
        self.assertIn("if (route.goals.length)", body)
        # receipt options 仅在筛选非 all 时发送
        start = self.app.index("if (kind === \"receipt\") {")
        end = self.app.index("return {ok: false, error: \"不支持的视图类型", start)
        receipt_body = self.app[start:end]
        self.assertIn("if (stage && stage !== \"all\")", receipt_body)

    def test_locate_definition_present(self):
        self.assertIn("function locateDefinition(ref)", self.app)
        self.assertIn('selectTab("form", false);', self.app)
        self.assertIn("focusDefinitionControl", self.app)
        self.assertIn("data-focus-key", self.app)

    def test_diff_highlight_dynamic_id_present(self):
        self.assertIn('id: "visualDiffHighlight"', self.app)
        self.assertIn("function applyDiffHighlight(data)", self.app)
        self.assertIn("function activateDiffItem(data, item, navigate)", self.app)
        self.assertIn("function activateDiffRef(data, ref, navigate)", self.app)

    def test_visual_build_request_conditional_model(self):
        start = self.app.index("function visualBuildRequest(kind, includeModel)")
        end = self.app.index("function visualErrorMessage", start)
        body = self.app[start:end]
        self.assertIn("if (includeModel && needsModel && state.model) {", body)
        self.assertIn("M.visualRequestKindNeedsModel(kind)", body)
        self.assertEqual(body.count("request.model = state.model;"), 1)
        diff_start = body.index('if (kind === "diff") {')
        receipt_start = body.index('if (kind === "receipt") {')
        diff_body = body[diff_start:receipt_start]
        receipt_body = body[receipt_start:]
        self.assertNotIn("model", diff_body)
        self.assertNotIn("model", receipt_body)
        self.assertNotRegex(body, r"request\.[A-Za-z_]+\s*=\s*(null|undefined)")
        # route 空 options 不发送；receipt 仅非 all 阶段发送 options
        self.assertIn("if (Object.keys(routeOptions).length)", body)
        self.assertIn('if (stage && stage !== "all")', body)
        # bundle 顶层仍带 model；子请求 includeModel=false
        b_start = self.app.index("function visualBuildBundleRequest()")
        b_end = self.app.index("function renderBundleView", b_start)
        bundle_body = self.app[b_start:b_end]
        self.assertIn("model: state.model", bundle_body)
        self.assertIn("visualBuildRequest(baseKinds[i], false)", bundle_body)
        self.assertIn('visualBuildRequest("session", false)', bundle_body)
        self.assertIn('visualBuildRequest("diff", false)', bundle_body)
        self.assertIn('visualBuildRequest("receipt", false)', bundle_body)
        self.assertNotIn(": null", bundle_body)

    def test_locate_definition_uses_attribute_helper(self):
        self.assertIn("function visualFindByAttr(attr, value)", self.app)
        helper_start = self.app.index("function visualFindByAttr(attr, value)")
        helper_end = self.app.index("function locateDefinition(ref)", helper_start)
        helper_body = self.app[helper_start:helper_end]
        self.assertIn('document.querySelectorAll("[" + attr + "]")', helper_body)
        self.assertIn("getAttribute(attr) === wanted", helper_body)
        locate_start = self.app.index("function locateDefinition(ref)")
        locate_end = self.app.index("function routeGlyphForNode", locate_start)
        locate_body = self.app[locate_start:locate_end]
        self.assertNotIn('[data-focus-key="', locate_body)
        self.assertNotIn('[data-path="', locate_body)
        self.assertNotIn('.replace(/"/g', locate_body)
        self.assertIn('visualFindByAttr("data-focus-key"', locate_body)
        self.assertIn('visualFindByAttr("data-path"', locate_body)
        self.assertIn('section.querySelectorAll("#orderEditor li")', locate_body)

    def test_raw_visual_request_controls_and_bundle_render(self):
        self.assertIn('visualOn("visualRequestFile", "change"', self.app)
        self.assertIn('visualOn("visualRequestJson", "input"', self.app)
        self.assertIn('visualOn("visualRequestApply", "click"', self.app)
        self.assertIn('visualOn("visualRequestClear", "click"', self.app)
        self.assertIn('rawRequestText: ""', self.app)
        self.assertEqual(self.app.count("state.visual.rawRequestText"), 4)
        self.assertIn('visualSetParseError("visualRequestParseError", ""',
                      self.app)
        self.assertIn('role="alert"', _read("index.html"))
        self.assertIn('id="visualRequestParseError"', _read("index.html"))
        # rawRequestText 不存偏好
        p_start = self.app.index("function visualCollectPrefs()")
        p_end = self.app.index("function saveVisualPrefs()", p_start)
        self.assertNotIn("rawRequestText", self.app[p_start:p_end])
        # requestVisual 原样请求分支
        r_start = self.app.index("function requestVisual()")
        r_end = self.app.index("function renderVisualWarnings", r_start)
        request_body = self.app[r_start:r_end]
        self.assertIn("rawRequestText", request_body)
        self.assertIn("visualParseJsonText", request_body)
        self.assertIn('apiJson("POST", "/api/visual", request)', request_body)
        self.assertIn("view.kind || request.kind", request_body)
        self.assertIn("v.lastKind = resolvedKind;", request_body)
        # bundle 视图渲染
        self.assertIn("function renderBundleView(container, view, data)",
                      self.app)
        self.assertIn("renderBundleView(result, view, data)", self.app)
        b_start = self.app.index("function renderBundleView(container, view, data)")
        b_end = self.app.index("function renderVisualBundleSummary", b_start)
        bundle_body = self.app[b_start:b_end]
        for token in ("schema", "definition_sha256", "warnings", "input",
                      "commands", "limitations"):
            self.assertIn(token, bundle_body)

    def test_room_select_sync_and_view_coords(self):
        r_start = self.app.index("function renderRoomView(")
        r_end = self.app.index("function selectRoomEntity", r_start)
        room_body = self.app[r_start:r_end]
        self.assertIn('visualSetControlValue(byId("visualRoomSelect"), alias);',
                      room_body)
        self.assertIn('visualSetControlValue(byId("visualRoomSelect"), ca);',
                      room_body)
        self.assertIn("function visualViewCoordText(x, y, viewport)", self.app)
        self.assertIn('return "view=("', self.app)
        self.assertIn("view=(", room_body)
        self.assertIn("visualViewCoordText(entity.x, entity.y, viewport)",
                      room_body)
        self.assertIn(
            "function updateRoomCursorReadout(alias, w, h, room, viewport)",
            self.app)
        self.assertIn(
            "function updateRoomMeasureReadout(alias, entity, w, h, viewport)",
            self.app)
        self.assertIn("updateRoomCursorReadout(alias, w, h, room, viewport)",
                      self.app)
        self.assertIn("updateRoomMeasureReadout(alias, entity, w, h, viewport)",
                      self.app)
        self.assertIn(
            "updateRoomMeasureReadout(alias, selectedEntity, w, h, viewport)",
            self.app)
        self.assertIn(
            "selectRoomEntity(alias, entity, room, w, h, entities, viewport)",
            self.app)

    def test_optional_new_fields_and_glyph_consistency(self):
        self.assertIn("function visualTextModelExtras(", self.app)
        self.assertIn("visualTextModelExtras(container, data, entries, {",
                      self.app)
        for token in ("data.camera_model", "data.empty_box_signature",
                      "build_wrap", "text_anchor", "box_anchor",
                      "top_box_offset_y", "bottom_box_offset_y",
                      "heart_rule", "relative_offset_formula",
                      "relative_offset_px", "historical_reference",
                      "overflow_lines", "visual-subcard"):
            self.assertIn(token, self.app)
        self.assertIn("room.camera_reference", self.app)
        self.assertIn("visualCameraReferenceText(room.camera_reference,",
                      self.app)
        self.assertIn("visualNormalizeGroupList(taskGraph.groups)", self.app)
        self.assertIn("taskGraph.cross_links", self.app)
        g_start = self.app.index("function routeGlyphForNode(node, task)")
        g_end = self.app.index("function routeGlyphForEdge", g_start)
        glyph_body = self.app[g_start:g_end]
        self.assertIn('flags.push("■")', glyph_body)
        self.assertNotIn("✕", glyph_body)


class TestVisualModelAssets(unittest.TestCase):
    def setUp(self):
        self.model = _read("model.js")
        self.css = _read("style.css")

    def test_model_visual_exports_exist(self):
        for name in ("visualGraphLayout", "visualEdgeLine",
                     "visualCollapseNodes", "visualPrefsSerialize",
                     "visualPrefsParse", "visualDialogSvg",
                     "visualStageLabel", "visualStatusGlyph",
                     "visualStatusLabel", "visualStageGlyph",
                     "visualFormatSha", "visualDiffStatus"):
            self.assertIn(name + ":", self.model,
                          f"model.js 缺少导出 {name}")

    def test_dialog_svg_is_xml_escaped_and_no_external(self):
        self.assertIn("function visualXmlEscape(", self.model)
        start = self.model.index("function visualDialogSvg(")
        end = self.model.index("\n  return {\n    clone: clone,", start)
        body = self.model[start:end]
        self.assertIn("visualXmlEscape(", body)
        self.assertCheckNoSs(body)
        for bad in ("<img", "href=", "xlink:href", "data:image",
                    "javascript:", "<script"):
            self.assertNotIn(bad, body, f"visualDialogSvg 不应含 {bad}")
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', body)

    def assertCheckNoSs(self, body):
        self.assertNotIn("innerHTML", body)

    def test_css_has_visual_styles_and_responsive(self):
        self.assertIn(".visual-panel", self.css)
        self.assertIn(".visual-result", self.css)
        self.assertIn(".visual-stage-flow", self.css)
        self.assertIn(".visual-room-svg", self.css)
        self.assertIn("@media (max-width: 820px)", self.css)
        self.assertIn("prefers-reduced-motion", self.css)

    def test_a11y_roles_and_live_regions(self):
        html = _read("index.html")
        self.assertIn('role="tabpanel"', html)
        self.assertIn('id="visualStatus"', html)
        self.assertIn('id="visualWarnings"', html)
        self.assertIn('id="visualA11y"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('id="visualLegend"', html)
        self.assertIn('aria-label="图例与视觉编码说明"', html)
        # 文本型非颜色状态标记在渲染函数中出现
        app = _read("app.js")
        self.assertIn("visualStatusBadgeNode", app)
        self.assertIn("glyph", app)
        self.assertIn("M.visualStatusGlyph", app)


if __name__ == "__main__":
    unittest.main()
