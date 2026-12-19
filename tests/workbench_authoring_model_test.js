"use strict";

/* Deterline 工作台 D04 创作流转纯函数模型层测试
 * （node tests/workbench_authoring_model_test.js）。
 * 交付文件；不接入 unittest（与 workbench_model_test.js /
 * workbench_visual_model_test.js 同口径，避免无 node 环境失败）。 */

const assert = require("node:assert/strict");

const M = require("../scripts/deterline/workbench_assets/model.js");

let passed = 0;

function test(name, fn) {
  try {
    fn();
    passed += 1;
  } catch (err) {
    console.error("FAIL: " + name);
    throw err;
  }
}

const SCHEMA = "deterline.author-request/v1";
const STORAGE_KEY = "deterline.workbench.authoring.v1";

const EXPECTED_OPS = {
  project: [
    "merge", "source_refs", "partial_validate", "extract_template",
    "duplicates", "diff_projects", "compare_versions",
    "check_import_baseline", "approval_marks", "batch_replace",
    "extract_subproject", "template_version_impact", "unused_assets",
    "chapter_import_drill", "build_from_three_inputs",
    "roundtrip_definition"
  ],
  localization: [
    "export_table", "import_table", "merge_translation", "diff_export",
    "glossary_check", "source_refs", "split_notes", "separate_notes",
    "runtime_leak_check", "fallback_preview", "revision_ledger",
    "layout_check", "font_check", "marker_check", "preview_set",
    "asset_demand_report", "roundtrip"
  ],
  assets: [
    "catalog_validate", "png_check", "replacement_preview", "ref_update",
    "missing_source", "export_used", "unused_list", "subproject_scope",
    "diff_assets", "change_package", "compare_versions",
    "import_baseline", "approval_marks", "template_impact",
    "chapter_language_import", "rebuild_package", "batch_replace"
  ]
};

test("authoring exports exist", () => {
  [
    "authoringModules", "authoringModuleLabel", "authoringFallbackOps",
    "authoringNormalizeOps", "authoringNormalizeMeta",
    "authoringBuildRequestTemplate", "authoringPresetList",
    "authoringSummarizeResult", "authoringPrefsSerialize",
    "authoringPrefsParse"
  ].forEach((name) => {
    assert.equal(typeof M[name], "function", name + " 必须是函数");
  });
});

test("authoring modules and Chinese labels", () => {
  assert.deepEqual(M.authoringModules(), ["project", "localization", "assets"]);
  assert.ok(M.authoringModuleLabel("project").includes("多文件工程"));
  assert.ok(M.authoringModuleLabel("localization").includes("翻译与本地化"));
  assert.ok(M.authoringModuleLabel("assets").includes("原创素材"));
  assert.equal(M.authoringModuleLabel("project"), "多文件工程");
  assert.equal(M.authoringModuleLabel("localization"), "翻译与本地化");
  assert.equal(M.authoringModuleLabel("assets"), "原创素材");
  assert.equal(M.authoringModuleLabel("unknown_mod"), "unknown_mod");
  assert.ok(M.authoringModuleLabel(null).length > 0);
});

test("authoring fallback ops cover 50 ops with exact module counts", () => {
  const ops = M.authoringFallbackOps();
  assert.deepEqual(Object.keys(ops),
    ["project", "localization", "assets"]);
  Object.keys(EXPECTED_OPS).forEach((module) => {
    assert.deepEqual(ops[module], EXPECTED_OPS[module],
      module + " op 列表必须与后端 authoring.describe() 一致");
    assert.equal(ops[module].length,
      module === "project" ? 16 : 17,
      module + " op 数量");
    assert.equal(new Set(ops[module]).size, ops[module].length,
      module + " op 不得重复");
  });
  const total = ops.project.length + ops.localization.length +
    ops.assets.length;
  assert.equal(total, 50);
  // 返回副本：调用方修改不影响下一次兜底
  ops.project.push("mutated");
  assert.equal(M.authoringFallbackOps().project.length, 16);
});

test("authoring normalize meta falls back to full 50-op metadata", () => {
  const meta = M.authoringNormalizeMeta(null);
  assert.equal(meta.schema, SCHEMA);
  assert.deepEqual(meta.modules, ["project", "localization", "assets"]);
  assert.deepEqual(meta.counts,
    {project: 16, localization: 17, assets: 17});
  assert.equal(meta.total_ops, 50);
  assert.equal(meta.endpoint, "/api/authoring");
  assert.equal(meta.read_only, true);
  assert.equal(meta.prefs_storage_key, STORAGE_KEY);
  Object.keys(EXPECTED_OPS).forEach((module) => {
    assert.deepEqual(meta.ops[module], EXPECTED_OPS[module]);
  });
  assert.equal(M.authoringNormalizeMeta({}).total_ops, 50);
  assert.equal(M.authoringNormalizeMeta({project: {}}).total_ops, 50);
  assert.equal(M.authoringNormalizeMeta({authoring: null}).total_ops, 50);
});

test("authoring normalize meta reads /api/meta authoring shape", () => {
  const fullMeta = {
    ok: true,
    visual: {kinds: ["route"]},
    authoring: {
      schema: SCHEMA,
      modules: ["project", "localization", "assets"],
      ops: {
        project: EXPECTED_OPS.project,
        localization: EXPECTED_OPS.localization,
        assets: EXPECTED_OPS.assets
      },
      counts: {project: 16, localization: 17, assets: 17},
      total_ops: 50,
      endpoint: "/api/authoring",
      read_only: true,
      prefs_storage_key: STORAGE_KEY
    }
  };
  const normalized = M.authoringNormalizeMeta(fullMeta);
  assert.equal(normalized.schema, SCHEMA);
  assert.equal(normalized.total_ops, 50);
  assert.equal(normalized.endpoint, "/api/authoring");
  assert.equal(normalized.prefs_storage_key, STORAGE_KEY);
  assert.equal(normalized.read_only, true);
  assert.deepEqual(normalized.counts,
    {project: 16, localization: 17, assets: 17});
  Object.keys(EXPECTED_OPS).forEach((module) => {
    assert.deepEqual(normalized.ops[module], EXPECTED_OPS[module]);
  });
});

test("authoring normalize ops filters invalid entries and ignores unknown modules", () => {
  const filtered = M.authoringNormalizeOps({
    authoring: {
      ops: {
        project: [" merge ", "merge", 7, "", "<bad>", "source_refs", null],
        localization: "bad",
        assets: [],
        evil: ["drop_me"]
      }
    }
  });
  assert.deepEqual(filtered.project, ["merge", "source_refs"]);
  assert.deepEqual(filtered.localization, EXPECTED_OPS.localization,
    "非法/缺失模块回退内置列表");
  assert.deepEqual(filtered.assets, EXPECTED_OPS.assets);
  assert.ok(!Object.prototype.hasOwnProperty.call(filtered, "evil"));

  const direct = M.authoringNormalizeOps({
    project: ["merge"],
    localization: ["export_table"],
    assets: ["catalog_validate"]
  });
  assert.deepEqual(direct, {
    project: ["merge"],
    localization: ["export_table"],
    assets: ["catalog_validate"]
  });

  const custom = M.authoringNormalizeMeta({
    authoring: {
      schema: SCHEMA,
      ops: {
        project: ["merge", "new_op"],
        localization: ["export_table"],
        assets: ["catalog_validate"]
      },
      endpoint: "/api/other",
      read_only: true,
      prefs_storage_key: "other.key"
    }
  });
  assert.deepEqual(custom.ops.project, ["merge", "new_op"]);
  assert.deepEqual(custom.ops.localization, ["export_table"]);
  assert.deepEqual(custom.ops.assets, ["catalog_validate"]);
  assert.deepEqual(custom.counts,
    {project: 2, localization: 1, assets: 1});
  assert.equal(custom.total_ops, 4);
  // 不信任 meta 中非白名单 endpoint 与偏好键
  assert.equal(custom.endpoint, "/api/authoring");
  assert.equal(custom.prefs_storage_key, STORAGE_KEY);
});

test("authoring request templates carry typical minimal fields per module", () => {
  const merge = M.authoringBuildRequestTemplate("project", "merge");
  assert.equal(merge.schema, SCHEMA);
  assert.equal(merge.module, "project");
  assert.equal(merge.op, "merge");
  assert.ok(merge.files && typeof merge.files === "object");
  assert.equal(typeof merge.files["project.json"], "string");
  assert.equal(typeof merge.files["chapters/one.yaml"], "string");
  const manifest = JSON.parse(merge.files["project.json"]);
  assert.equal(manifest.schema, "deterline.author-project/v1");
  assert.equal(manifest.patch_id, "det_author_demo");
  assert.ok(merge.files["chapters/one.yaml"].includes("rooms:"));
  assert.ok(merge.files["chapters/one.yaml"].includes("npcs:"));
  assert.ok(!Object.prototype.hasOwnProperty.call(merge, "model"));

  const roundtrip = M.authoringBuildRequestTemplate(
    "project", "roundtrip_definition");
  assert.ok(roundtrip.defn_text.includes("deterline.storyline/v2"));
  assert.ok(roundtrip.defn_text.includes("patch_id: det_author_demo"));

  const sourceRefs = M.authoringBuildRequestTemplate(
    "project", "source_refs");
  assert.ok(sourceRefs.files && sourceRefs.files["project.json"]);

  const loc = M.authoringBuildRequestTemplate("localization", "export_table");
  assert.equal(loc.module, "localization");
  assert.equal(loc.op, "export_table");
  assert.ok(loc.defn_text.includes("deterline.storyline/v2"));
  const locPreview = M.authoringBuildRequestTemplate(
    "localization", "preview_set");
  assert.ok(locPreview.defn_text.length > 0);

  const assets = M.authoringBuildRequestTemplate(
    "assets", "catalog_validate");
  assert.equal(assets.module, "assets");
  assert.equal(assets.op, "catalog_validate");
  assert.ok(Array.isArray(assets.catalog.assets));
  assert.equal(assets.catalog.assets[0].id, "spr_guide");
  assert.ok(assets.catalog.assets[0].resource_id);
  const assetsUnused = M.authoringBuildRequestTemplate("assets", "unused_list");
  assert.ok(Array.isArray(assetsUnused.catalog.assets));
  assert.ok(!Object.prototype.hasOwnProperty.call(assets, "model"));

  // 模板每次返回新对象，修改互不影响
  merge.files["project.json"] = "mutated";
  const fresh = M.authoringBuildRequestTemplate("project", "merge");
  assert.notEqual(fresh.files["project.json"], "mutated");
});

test("authoring request template falls back and covers all 50 ops", () => {
  const fallback = M.authoringBuildRequestTemplate("bogus_module", "");
  assert.equal(fallback.module, "project");
  assert.equal(fallback.op, "merge");
  assert.equal(fallback.schema, SCHEMA);

  const defaultOp = M.authoringBuildRequestTemplate("localization", "");
  assert.equal(defaultOp.op, "export_table");
  const assetsDefault = M.authoringBuildRequestTemplate("assets", null);
  assert.equal(assetsDefault.op, "catalog_validate");

  const customOp = M.authoringBuildRequestTemplate("project", "custom_new_op");
  assert.deepEqual(Object.keys(customOp).sort(), ["module", "op", "schema"]);
  assert.equal(customOp.op, "custom_new_op");

  const invalidChars = M.authoringBuildRequestTemplate("project", "bad op!");
  assert.equal(invalidChars.op, "merge");

  let count = 0;
  Object.keys(EXPECTED_OPS).forEach((module) => {
    EXPECTED_OPS[module].forEach((op) => {
      const tpl = M.authoringBuildRequestTemplate(module, op);
      assert.equal(tpl.schema, SCHEMA);
      assert.equal(tpl.module, module);
      assert.equal(tpl.op, op);
      assert.ok(!Object.prototype.hasOwnProperty.call(tpl, "model"),
        "模板不得含 model：" + module + "/" + op);
      assert.ok(!JSON.stringify(tpl).includes("NaN"));
      assert.deepEqual(JSON.parse(JSON.stringify(tpl)), tpl);
      count += 1;
    });
  });
  assert.equal(count, 50);
});

test("authoring preset list covers modules with valid request payloads", () => {
  const presets = M.authoringPresetList();
  assert.ok(Array.isArray(presets));
  assert.ok(presets.length >= 3);
  const modules = presets.map((item) => item.module);
  ["project", "localization", "assets"].forEach((module) => {
    assert.ok(modules.includes(module), "预设应覆盖模块 " + module);
  });
  presets.forEach((preset) => {
    assert.ok(typeof preset.label === "string" && preset.label.length > 0);
    assert.equal(preset.request.schema, SCHEMA);
    assert.equal(preset.request.module, preset.module);
    assert.equal(preset.request.op, preset.op);
    assert.ok(!Object.prototype.hasOwnProperty.call(preset.request, "model"));
  });
  // 每个预设的 op 均属所属模块内置清单
  presets.forEach((preset) => {
    assert.ok(EXPECTED_OPS[preset.module].includes(preset.op));
  });
});

test("authoring summarize result extracts counts, diagnostics and list previews", () => {
  const rep = M.authoringSummarizeResult({
    ok: true,
    schema: "deterline.author-project-merge/v1",
    module: "project",
    op: "merge",
    summary: {chapters: 2, npcs: 3, doors: 1},
    refs: [
      {id: "npcs.a", line: 12, status: "ok"},
      {id: "npcs.b", line: 20}
    ],
    chapters: ["one", "two"],
    warnings: [],
    notes: ["note one"]
  });
  assert.equal(rep.ok, true);
  assert.equal(rep.schema, "deterline.author-project-merge/v1");
  assert.equal(rep.module, "project");
  assert.equal(rep.op, "merge");
  assert.equal(rep.code, null);
  assert.equal(rep.error, null);
  assert.equal(rep.keys, 9);
  assert.equal(rep.truncated, false);
  assert.ok(rep.metrics.some((m) => m.key === "summary.chapters" && m.value === 2));
  assert.ok(rep.metrics.some((m) => m.key === "summary.npcs" && m.value === 3));
  const listKeys = rep.lists.map((g) => g.key);
  assert.ok(listKeys.includes("refs"));
  assert.ok(listKeys.includes("chapters"));
  const refsGroup = rep.lists.find((g) => g.key === "refs");
  assert.equal(refsGroup.count, 2);
  assert.equal(refsGroup.items.length, 2);
  assert.ok(refsGroup.items[0].includes("npcs.a"));
  assert.ok(refsGroup.items[0].includes("line=12"));
  const diagKeys = rep.diagnostics.map((g) => g.key);
  assert.ok(diagKeys.includes("warnings"));
  assert.ok(diagKeys.includes("notes"));
  assert.equal(rep.diagnostics.find((g) => g.key === "notes").count, 1);
});

test("authoring summarize result bounds large results", () => {
  const big = {
    ok: true,
    schema: "deterline.asset-catalog/v1",
    module: "assets",
    op: "catalog_validate",
    summary: {added: 1, removed: 2},
    n1: 1, n2: 2, n3: 3, n4: 4, n5: 5, n6: 6, n7: 7, n8: 8, n9: 9,
    n10: 10, n11: 11, n12: 12,
    errors: Array.from({length: 10}, (_, i) => ({
      code: "E" + i,
      message: "error message " + i,
      file: "f" + i + ".png",
      line: i + 1
    })),
    warnings: Array.from({length: 7}, (_, i) => "warn " + i),
    items: Array.from({length: 100}, (_, i) => ({
      id: "item_" + i,
      title: "T".repeat(300),
      extra: {nested: true}
    }))
  };
  const summary = M.authoringSummarizeResult(big);
  assert.equal(summary.ok, true);
  assert.equal(summary.truncated, true);
  assert.ok(summary.metrics.length <= 12,
    "关键计数摘要条目应有上限");
  const errGroup = summary.diagnostics.find((g) => g.key === "errors");
  assert.equal(errGroup.count, 10);
  assert.equal(errGroup.items.length, 5);
  assert.ok(errGroup.items[0].includes("E0"));
  assert.ok(errGroup.items[0].includes("error message 0"));
  assert.ok(errGroup.items[0].length <= 181);
  const warnGroup = summary.diagnostics.find((g) => g.key === "warnings");
  assert.equal(warnGroup.count, 7);
  assert.equal(warnGroup.items.length, 5);
  const itemGroup = summary.lists.find((g) => g.key === "items");
  assert.equal(itemGroup.count, 100);
  assert.equal(itemGroup.items.length, 5);
  assert.ok(itemGroup.items[0].includes("item_0"));
  assert.ok(!itemGroup.items[0].includes("nested"));
  const serialized = JSON.stringify(summary);
  assert.ok(serialized.length < 20000, "摘要不得复制完整大结果");
  assert.ok(!serialized.includes("T".repeat(300)));

  const manyLists = {};
  for (let i = 0; i < 12; i += 1) {
    manyLists["list_" + i] = [1, 2, 3];
  }
  const capped = M.authoringSummarizeResult(manyLists);
  assert.equal(capped.lists.length, 8);
  assert.equal(capped.truncated, true);
});

test("authoring summarize result handles error and invalid inputs safely", () => {
  const errResult = M.authoringSummarizeResult({
    ok: false,
    code: "validation",
    module: "project",
    op: "merge",
    error: "e".repeat(500),
    errors: [{code: "shape", message: "bad shape"}]
  });
  assert.equal(errResult.ok, false);
  assert.equal(errResult.code, "validation");
  assert.equal(errResult.module, "project");
  assert.equal(errResult.op, "merge");
  assert.ok(errResult.error.endsWith("…"));
  assert.ok(errResult.error.length <= 241);
  const group = errResult.diagnostics.find((g) => g.key === "errors");
  assert.equal(group.items[0].includes("bad shape"), true);
  assert.equal(group.items[0].includes("shape"), true);

  [null, undefined, 123, true, [], "{bad json", ""].forEach((value) => {
    const summary = M.authoringSummarizeResult(value);
    assert.equal(summary.ok, false);
    assert.equal(summary.schema, null);
    assert.ok(typeof summary.error === "string" && summary.error.length > 0);
    assert.deepEqual(summary.metrics, []);
    assert.deepEqual(summary.diagnostics, []);
    assert.deepEqual(summary.lists, []);
    assert.equal(summary.truncated, false);
  });

  const parsedText = M.authoringSummarizeResult(JSON.stringify({
    ok: true,
    schema: "deterline.text-table/v1",
    value: 1
  }));
  assert.equal(parsedText.ok, true);
  assert.equal(parsedText.schema, "deterline.text-table/v1");

  const noOk = M.authoringSummarizeResult({schema: "S"});
  assert.equal(noOk.ok, null);
  assert.equal(noOk.schema, "S");
  const errorNoOk = M.authoringSummarizeResult({
    code: "validation",
    error: "bad",
    errors: [{message: "x"}]
  });
  assert.equal(errorNoOk.ok, false);
  assert.equal(errorNoOk.code, "validation");
});

test("authoring prefs serialize keeps only module/op and drops payloads", () => {
  const input = {
    module: "assets",
    op: "catalog_validate",
    request: {schema: "x", evil: "drop-request"},
    response: {ok: true, evil: "drop-response"},
    model: {schema: "must-not-store"},
    result: {huge: true, evil: "drop-result"},
    error: "drop-error",
    summary: {a: 1},
    extra: "drop-extra"
  };
  const text = M.authoringPrefsSerialize(input);
  assert.equal(typeof text, "string");
  assert.deepEqual(JSON.parse(text),
    {module: "assets", op: "catalog_validate"});
  ["must-not-store", "drop-request", "drop-response", "drop-result",
    "drop-error", "drop-extra", "response", "request", "model", "result",
    "error", "summary"].forEach((token) => {
    assert.ok(!text.includes(token), "偏好 JSON 不得含 " + token);
  });
  const parsed = M.authoringPrefsParse(text);
  assert.deepEqual(parsed, {module: "assets", op: "catalog_validate"});
});

test("authoring prefs parser tolerates broken and dangerous content", () => {
  assert.deepEqual(M.authoringPrefsParse("not json"), {});
  assert.deepEqual(M.authoringPrefsParse(null), {});
  assert.deepEqual(M.authoringPrefsParse(undefined), {});
  assert.deepEqual(M.authoringPrefsParse("null"), {});
  assert.deepEqual(M.authoringPrefsParse("[]"), {});
  assert.deepEqual(M.authoringPrefsParse(""), {});
  const bad = M.authoringPrefsParse(JSON.stringify({
    module: "bogus",
    op: "bad op!",
    request: {x: 1},
    model: {},
    extra: true
  }));
  assert.deepEqual(bad, {});
  const partial = M.authoringPrefsParse(JSON.stringify({
    module: "localization",
    op: "export_table",
    request: {x: 1}
  }));
  assert.deepEqual(partial, {module: "localization", op: "export_table"});
  assert.deepEqual(
    M.authoringPrefsParse({module: "project", op: "merge", model: {}}),
    {module: "project", op: "merge"});
  assert.equal(M.authoringPrefsSerialize({module: 123, op: {x: 1}}), "{}");
  assert.equal(M.authoringPrefsSerialize({request: {a: 1}}), "{}");
});

console.log("workbench_authoring_model_test.js: " + passed + " tests passed");
