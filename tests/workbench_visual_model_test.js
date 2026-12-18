"use strict";

/* Deterline 工作台可视推演纯函数模型层测试（node tests/workbench_visual_model_test.js）。
 * 交付文件；不接入 unittest（与 workbench_model_test.js 同口径，避免无 node 环境失败）。 */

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

function makeNodes(count) {
  const nodes = [];
  for (let i = 0; i < count; i += 1) {
    nodes.push({id: "n" + i, label: "node-" + i, group: "g" + (i % 4)});
  }
  return nodes;
}

function makeChain(count) {
  const edges = [];
  for (let i = 0; i + 1 < count; i += 1) {
    edges.push({from: "n" + i, to: "n" + (i + 1)});
  }
  return edges;
}

test("visual exports exist", () => {
  [
    "visualGraphLayout", "visualEdgeLine", "visualCollapseNodes",
    "visualPrefsSerialize", "visualPrefsParse", "visualDialogSvg",
    "visualStageLabel", "visualStatusGlyph", "visualStatusLabel",
    "visualStageGlyph", "visualFormatSha", "visualDiffStatus",
    "visualRequestKindNeedsModel", "visualRequestShouldIncludeModel"
  ].forEach((name) => {
    assert.equal(typeof M[name], "function", name + " 必须是函数");
  });
});

test("visual request model inclusion matches strict request shape", () => {
  ["route", "room", "session", "text"].forEach((kind) => {
    assert.equal(M.visualRequestKindNeedsModel(kind), true,
      kind + " 需要 model");
    assert.equal(M.visualRequestShouldIncludeModel(kind), true,
      kind + " 默认应附带 model");
    assert.equal(M.visualRequestShouldIncludeModel(kind, true, true), true);
    assert.equal(M.visualRequestShouldIncludeModel(kind, false, true), false,
      kind + " 子请求 includeModel=false 不应带 model");
    assert.equal(M.visualRequestShouldIncludeModel(kind, true, false), false,
      kind + " 无模型时不应带 model");
  });
  ["diff", "receipt", "bundle", "unknown"].forEach((kind) => {
    assert.equal(M.visualRequestKindNeedsModel(kind), false,
      kind + " 不属于 model 物化 kind");
  });
  ["diff", "receipt"].forEach((kind) => {
    assert.equal(M.visualRequestShouldIncludeModel(kind), false,
      kind + " 请求不得发送 model（否则服务端物化 400）");
    assert.equal(M.visualRequestShouldIncludeModel(kind, true, true), false);
  });
  assert.equal(M.visualRequestShouldIncludeModel("bundle"), true,
    "bundle 顶层仍发送 model");
  assert.equal(M.visualRequestShouldIncludeModel("bundle", true, true), true);
  assert.equal(M.visualRequestShouldIncludeModel("bundle", false, true), true,
    "bundle 顶层不受子请求 includeModel=false 影响");
  assert.equal(M.visualRequestShouldIncludeModel("bundle", true, false), false);
});

test("graph layout deterministic and non-overlapping for 40 nodes", () => {
  const nodes = makeNodes(40);
  const edges = makeChain(40);
  const a = M.visualGraphLayout(nodes, edges, {maxCols: 6});
  const b = M.visualGraphLayout(nodes, edges, {maxCols: 6});
  assert.deepEqual(a, b, "同输入布局必须逐字段一致");
  assert.equal(a.nodes.length, 40);
  assert.equal(new Set(a.nodes.map((n) => n.id)).size, 40);
  for (let i = 0; i < a.nodes.length; i += 1) {
    const n = a.nodes[i];
    assert.ok(Number.isFinite(n.x) && Number.isFinite(n.y));
    assert.ok(n.x >= 0 && n.y >= 0 && n.w > 0 && n.h > 0);
    for (let j = i + 1; j < a.nodes.length; j += 1) {
      const m = a.nodes[j];
      const overlap = n.x < m.x + m.w && n.x + n.w > m.x &&
        n.y < m.y + m.h && n.y + n.h > m.y;
      assert.ok(!overlap, "节点不应重叠：" + n.id + " / " + m.id);
    }
  }
});

test("graph layout handles cycles and self loops", () => {
  const nodes = [{id: "a"}, {id: "b"}];
  const edges = [{from: "a", to: "b"}, {from: "b", to: "a"},
    {from: "a", to: "a"}];
  const layout = M.visualGraphLayout(nodes, edges, {});
  assert.equal(layout.nodes.length, 2);
  const line = M.visualEdgeLine(layout.nodes[0], layout.nodes[1],
    {width: layout.width, height: layout.height});
  assert.ok(line.path.startsWith("M"));
  const self = M.visualEdgeLine(layout.nodes[0], layout.nodes[0],
    {width: layout.width, height: layout.height});
  assert.equal(self.selfLoop, true);
});

test("graph layout accepts collapsed options without losing nodes", () => {
  const nodes = makeNodes(4);
  const layout = M.visualGraphLayout(nodes, makeChain(4), {
    collapsedGroups: ["g0"]
  });
  assert.equal(layout.nodes.length, 4);
  assert.equal(layout.nodes.filter((n) => n.collapsed).length, 1);
});

test("edge line connects source/dest boxes", () => {
  const src = {x: 0, y: 0, w: 160, h: 58};
  const dst = {x: 204, y: 100, w: 160, h: 58};
  const line = M.visualEdgeLine(src, dst, {width: 600, height: 300});
  assert.ok(line.x1 >= 0 && line.x1 <= 160);
  assert.ok(line.y1 >= 0 && line.y1 <= 58);
  assert.ok(line.x2 >= 204 && line.x2 <= 364);
  assert.ok(line.y2 >= 100 && line.y2 <= 158);
  assert.ok(/^M[\d.]+ [\d.]+ L[\d.]+ [\d.]+$/.test(line.path));
  assert.ok(Number.isFinite(line.labelX) && Number.isFinite(line.labelY));
});

test("collapse hides group members and keeps cross-group edges", () => {
  const nodes = makeNodes(4);
  const edges = makeChain(4);
  const groups = [{id: "g0", members: ["n0"]}];
  const result = M.visualCollapseNodes(nodes, edges, groups, ["g0"]);
  assert.deepEqual(result.hiddenNodeIds.slice().sort(), ["n0"]);
  assert.ok(result.visibleNodeIds.includes("n1"));
  assert.equal(result.crossEdgeCount, 1);
  assert.deepEqual(result.crossEdges.map((e) => e.from + ">" + e.to),
    ["n0>n1"]);
});

test("collapse without matching group hides nothing", () => {
  const nodes = makeNodes(2);
  const edges = makeChain(2);
  const result = M.visualCollapseNodes(nodes, edges, [], ["missing"]);
  assert.equal(result.hiddenNodeIds.length, 0);
  assert.equal(result.visibleNodeIds.length, 2);
});

test("prefs roundtrip keeps allowed fields only", () => {
  const input = {
    kind: "route",
    language: "zh",
    font: "typer31_cjk",
    lineWidth: 23,
    startRoom: "a",
    goals: ["b"],
    closedDoors: ["d"],
    room: "a",
    npc: "n",
    sessionNpc: "n",
    sessionRoom: "a",
    stage: "build",
    collapsedGroups: ["g0"],
    highlight: "rooms.a",
    viewport: {x: 0, y: 0, w: 320, h: 240},
    evil: "drop-me",
    model: {schema: "must-not-store"}
  };
  const text = M.visualPrefsSerialize(input);
  assert.equal(typeof text, "string");
  assert.ok(!text.includes("must-not-store"));
  assert.ok(!text.includes("evil"));
  const parsed = M.visualPrefsParse(text);
  assert.equal(parsed.kind, "route");
  assert.equal(parsed.lineWidth, 23);
  assert.deepEqual(parsed.goals, ["b"]);
  assert.deepEqual(parsed.viewport, {x: 0, y: 0, w: 320, h: 240});
});

test("prefs parser tolerates broken and dangerous content", () => {
  assert.deepEqual(M.visualPrefsParse("not json"), {});
  assert.deepEqual(M.visualPrefsParse("null"), {});
  const parsed = M.visualPrefsParse(JSON.stringify({
    kind: 123,
    goals: ["a", "a", 7, "", "b"],
    lineWidth: "23",
    viewport: {x: 1, y: 2, w: 3, h: 4},
    unknownKey: "<x>"
  }));
  assert.deepEqual(parsed.goals, ["a", "b"]);
  assert.ok(!Object.prototype.hasOwnProperty.call(parsed, "unknownKey"));
  assert.ok(!Object.prototype.hasOwnProperty.call(parsed, "kind"));
});

test("prefs serializer drops unknown keys", () => {
  const text = M.visualPrefsSerialize({kind: "room", trace: [{event: "save"}],
    receipt: {receipts: [1, 2]}, highlight: "npcs.n"});
  assert.ok(!text.includes("receipts"));
  assert.ok(!text.includes("trace"));
  assert.ok(text.includes("npcs.n"));
});

test("dialog SVG escapes XML text and avoids external resources", () => {
  const svg = M.visualDialogSvg({
    preview: {
      preview_identity: {
        npc: "n<&>", patch_id: "det<test>",
        defn_sha256: "a".repeat(64), language: "zh",
        font: "typer31_cjk", line_width: 23
      },
      pages: [{lines: [{visible_text: "* <script>alert(1)</script>"}]}],
      choice: {present: true, valid: true, options: ["Yes", "No"],
        avatar_reserved_px: 40},
      box: {width_px: 285, line_height: 16, max_lines_choice: 3}
    }
  });
  assert.ok(svg.startsWith("<svg "));
  assert.ok(svg.includes("&lt;script&gt;"));
  assert.ok(!svg.includes("<script>"));
  assert.ok(!svg.includes("<img"));
  assert.ok(!svg.includes("href=\"http"));
  const urls = svg.match(/https?:\/\/[^"'\s>]+/g) || [];
  assert.deepEqual(urls, ["http://www.w3.org/2000/svg"]);
  assert.ok(svg.includes("原创合成对话预览"));
  assert.ok(svg.includes("头像空间"));
  assert.ok(svg.includes("\\C 选择框"));
  assert.ok(svg.includes("a".repeat(64)));
});

test("dialog SVG returns empty for empty preview", () => {
  assert.equal(M.visualDialogSvg(null), "");
  assert.equal(M.visualDialogSvg({}), "");
  assert.equal(M.visualDialogSvg({preview: {}}), "");
});

test("stage labels and glyphs are available", () => {
  assert.ok(M.visualStageLabel("build").includes("构建"));
  assert.ok(M.visualStageLabel("apply").includes("应用"));
  assert.ok(M.visualStageLabel("undo").includes("撤销"));
  assert.ok(M.visualStageGlyph("build").length > 0);
  assert.ok(M.visualStatusGlyph("ok").length > 0);
  assert.ok(M.visualStatusGlyph("error").length > 0);
  assert.ok(M.visualStatusLabel("missing").length > 0);
});

test("diff status has text and glyph (non-color encoding)", () => {
  ["matched", "extra", "missing", "actual_only"].forEach((status) => {
    const info = M.visualDiffStatus(status);
    assert.equal(info.status, status);
    assert.ok(info.label && info.text && info.glyph);
  });
});

test("formatSha truncates and tolerates invalid input", () => {
  const long = "0123456789abcdef".repeat(4);
  assert.equal(M.visualFormatSha(long, 12), long.slice(0, 12) + "…");
  assert.equal(M.visualFormatSha(long), long.slice(0, 12) + "…");
  assert.equal(M.visualFormatSha("short", 12), "short");
  assert.equal(M.visualFormatSha(null, 8), "—");
  assert.equal(M.visualFormatSha("", 8), "—");
});

test("dialog SVG includes overflow/missing glyph markers", () => {
  const svg = M.visualDialogSvg({
    preview: {
      preview_identity: {npc: "n", text_field: "prompt"},
      pages: [{lines: [
        {visible_text: "* Line overflow", overflow: true,
          missing_glyphs: ["字"]}
      ]}]
    }
  });
  assert.ok(svg.includes("⚠"));
  assert.ok(svg.includes("□"));
  assert.ok(svg.includes("Line overflow"));
});

test("graph layout with 80 nodes finishes and is stable", () => {
  const nodes = makeNodes(80);
  const edges = makeChain(80);
  const layout = M.visualGraphLayout(nodes, edges, {maxCols: 8});
  assert.equal(layout.nodes.length, 80);
  assert.ok(layout.width > 0 && layout.height > 0);
  assert.deepEqual(layout, M.visualGraphLayout(nodes, edges, {maxCols: 8}));
});

test("graph layout ignores unknown fields and keeps ids", () => {
  const layout = M.visualGraphLayout([
    {id: "solo", label: "S", extra: {deep: true}}
  ], []);
  assert.equal(layout.nodes.length, 1);
  assert.equal(layout.nodes[0].id, "solo");
});

test("prefs serialize returns valid JSON", () => {
  const text = M.visualPrefsSerialize({kind: "text", language: "en",
    font: "pixel_ascii", lineWidth: 35});
  assert.equal(JSON.parse(text).language, "en");
});

console.log("workbench_visual_model_test.js: " + passed + " tests passed");
