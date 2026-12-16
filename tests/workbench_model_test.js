"use strict";

/* Deterline 工作台纯函数模型层测试（node tests/workbench_model_test.js）。
 * 仅交付文件，不接入 unittest（避免无 node 环境失败）。 */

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

function types(ops) {
  return ops.map(function (op) { return op.type; });
}

function sampleV2() {
  return {
    schema: "deterline.storyline/v2",
    patch_id: "det_model_test",
    rooms: { hall: "room_demo_hall", garden: "room_demo_garden" },
    npcs: {
      greeter: {
        room: "hall", object: "obj_npc_marker",
        x: 1, y: 2, prompt: "* hi/%%"
      },
      keeper: {
        room: "garden", object: "obj_npc_marker",
        x: 3, y: 4, prompt: "* bye/%%"
      }
    },
    doors: {
      to_garden: {
        from: "hall", to: "garden",
        x: 1, y: 2, spawn_x: 3, spawn_y: 4
      },
      loop: {
        from: "garden", to: "garden",
        x: 1, y: 2, spawn_x: 3, spawn_y: 4
      }
    },
    order: ["npc:greeter", "door:to_garden", "npc:keeper", "door:loop"],
    states: {
      persistence: "session",
      initial: "idle",
      idle: null,
      talking: {
        enter: { npc: "greeter", answer: "yes" },
        require: "idle"
      },
      visiting: {
        enter: { npc: "keeper", answer: "yes" },
        require: "talking"
      }
    }
  };
}

test("clone deep copies nested structures and keeps primitives", function () {
  const src = { a: [1, { b: "x" }], n: null, s: "t", flag: true };
  const out = M.clone(src);
  assert.deepEqual(out, src);
  assert.notEqual(out, src);
  assert.notEqual(out.a, src.a);
  assert.notEqual(out.a[1], src.a[1]);
  assert.equal(M.clone(3), 3);
  assert.equal(M.clone(null), null);
  assert.equal(M.clone("x"), "x");
});

test("diffLines equal text returns same lines with line numbers", function () {
  const ops = M.diffLines("a\nb", "a\nb");
  assert.deepEqual(types(ops), ["same", "same"]);
  assert.deepEqual(ops[0], { type: "same", text: "a", oldLine: 1, newLine: 1 });
  assert.deepEqual(ops[1], { type: "same", text: "b", oldLine: 2, newLine: 2 });
});

test("diffLines add/delete lines and line numbers", function () {
  const ops = M.diffLines("a\nb", "a\nc\nd");
  assert.ok(types(ops).includes("same"));
  assert.ok(types(ops).includes("add"));
  assert.ok(types(ops).includes("del"));
  const added = ops.filter(function (op) { return op.type === "add"; });
  const deleted = ops.filter(function (op) { return op.type === "del"; });
  assert.deepEqual(added.map(function (op) { return op.text; }), ["c", "d"]);
  assert.deepEqual(deleted.map(function (op) { return op.text; }), ["b"]);
  assert.ok(added.every(function (op) { return op.oldLine === null && op.newLine >= 1; }));
  assert.ok(deleted.every(function (op) { return op.newLine === null && op.oldLine >= 1; }));
});

test("diffLines handles null/CRLF/trailing newline boundaries", function () {
  const fromNull = M.diffLines(null, "x");
  assert.deepEqual(types(fromNull), ["add"]);
  assert.deepEqual(M.diffLines(undefined, null), []);
  const normalized = M.diffLines("a\r\nb\rc", "a\nb\nc");
  assert.deepEqual(types(normalized), ["same", "same", "same"]);
  const trailing = M.diffLines("a\n", "a");
  assert.ok(trailing.some(function (op) { return op.type === "del" && op.text === ""; }));
  assert.equal(M.diffLines("", "").length, 1);
});

test("filterResources query/type/capabilities boundaries", function () {
  const catalog = [
    { id: "r1", name: "room_one", type: "room", note: "alpha", capabilities: ["Door"] },
    { id: "o1", name: "obj_one", type: "object", note: "", capabilities: ["Choice"] },
    null,
    "bad",
    { id: "x", name: "X", type: "other" }
  ];
  assert.deepEqual(M.filterResources(null, "a", "all"), []);
  assert.equal(M.filterResources(catalog, "", "").length, 3);
  assert.equal(M.filterResources(catalog, null, "all").length, 3);
  assert.equal(M.filterResources(catalog, "  ", "*").length, 3);
  assert.deepEqual(M.filterResources(catalog, "", "ROOM").map(function (r) { return r.id; }), ["r1"]);
  assert.deepEqual(M.filterResources(catalog, "choice", "all").map(function (r) { return r.id; }), ["o1"]);
  assert.deepEqual(M.filterResources(catalog, "  ALPHA  ", "room").map(function (r) { return r.id; }), ["r1"]);
  assert.deepEqual(M.filterResources(catalog, "nomatch", "all"), []);
  assert.deepEqual(M.filterResources(catalog, "", "unknown"), []);
  // capability 缺失也不崩溃
  assert.deepEqual(M.filterResources([{ id: "n", capabilities: null }], "n", "all").length, 1);
});

test("paginate normal bounds and invalid inputs", function () {
  const list = [1, 2, 3, 4, 5];
  const p1 = M.paginate(list, 1, 2);
  assert.deepEqual(p1.items, [1, 2]);
  assert.equal(p1.page, 1);
  assert.equal(p1.pages, 3);
  assert.equal(p1.pageCount, 3);
  assert.equal(p1.hasPrev, false);
  assert.equal(p1.hasNext, true);
  assert.equal(p1.start, 0);
  assert.equal(p1.end, 2);
  const p2 = M.paginate(list, 2, 2);
  assert.deepEqual(p2.items, [3, 4]);
  assert.equal(p2.hasPrev, true);
  assert.equal(p2.hasNext, true);
  // 超界页码夹到末页
  const last = M.paginate(list, 99, 2);
  assert.deepEqual(last.items, [5]);
  assert.equal(last.page, 3);
  assert.equal(last.hasNext, false);
  // 非法 size/page 回落
  const fallback = M.paginate(list, 0, 0);
  assert.equal(fallback.page, 1);
  assert.equal(fallback.size, 10);
  assert.deepEqual(fallback.items, [1, 2, 3, 4, 5]);
  const fractional = M.paginate(list, 1.9, 2.9);
  assert.equal(fractional.page, 1);
  assert.equal(fractional.size, 2);
  // 空列表仍有一页
  const empty = M.paginate([], 5, 3);
  assert.deepEqual(empty.items, []);
  assert.equal(empty.page, 1);
  assert.equal(empty.pages, 1);
  assert.equal(empty.hasPrev, false);
  assert.equal(empty.hasNext, false);
  assert.equal(M.paginate(null, 1, 3).total, 0);
});

test("matchResources dedups refs and reports missing/unmatched", function () {
  const catalog = [
    { id: "r1", name: "room_one", type: "room" },
    { id: "o1", name: "obj_one", type: "object" },
    { id: "dup", name: "alias", type: "object" },
    { id: "dup", name: "alias2", type: "object" },
    null,
    { name: "no_id", type: "room" }
  ];
  const result = M.matchResources(catalog, {
    rooms: { a: "room_one", b: "room_one", c: "room_one", d: "nope" },
    npcs: { n1: { object: "alias" }, n2: { object: " " }, n3: null }
  });
  assert.deepEqual(result.selected, ["room_one", "nope", "alias"]);
  assert.deepEqual(result.matchedRefs, ["r1", "dup"]);
  assert.deepEqual(result.missingRefs, ["nope"]);
  assert.equal(result.unmatched.length, 3);
  assert.deepEqual(result.unmatchedRefs, ["o1", "dup", "no_id"]);
  // v1 结构也识别
  const v1 = M.matchResources(catalog, { room: "room_one", npc: { object: "obj_one" } });
  assert.deepEqual(v1.selected, ["room_one", "obj_one"]);
  assert.deepEqual(v1.matchedRefs, ["r1", "o1"]);
  // 非数组/空模型边界
  assert.deepEqual(M.matchResources(null, null).selected, []);
  assert.deepEqual(M.matchResources([null, 1], {}).selected, []);
  // 无 id 资源用 name 作为 ref 标识
  const byName = M.matchResources([{ name: "only_name" }], { room: "only_name" });
  assert.deepEqual(byName.matchedRefs, ["only_name"]);
});

test("exportSection v2 subsets rooms/npcs/doors/order/states with warnings", function () {
  const model = sampleV2();
  const before = JSON.stringify(model);
  const section = M.exportSection(model, ["hall"]);
  assert.equal(JSON.stringify(model), before, "不得修改输入模型");
  assert.deepEqual(section.model.rooms, { hall: "room_demo_hall" });
  assert.deepEqual(Object.keys(section.model.npcs), ["greeter"]);
  assert.deepEqual(section.model.doors, {});
  assert.deepEqual(section.model.order, ["npc:greeter"]);
  assert.ok(section.warnings.some(function (w) { return w.includes("to_garden"); }));
  assert.ok(section.warnings.some(function (w) { return w.includes("npc:keeper"); }));
  assert.ok(section.warnings.some(function (w) { return w.includes("visiting"); }));
  assert.deepEqual(Object.keys(section.model.states).sort(),
    ["idle", "initial", "persistence", "talking"]);
  assert.equal(section.model.states.initial, "idle");
  assert.equal(section.model.states.talking.require, "idle");
  // 全部选中：两侧闭合的门都保留
  const all = M.exportSection(sampleV2(), ["hall", "garden"]);
  assert.deepEqual(Object.keys(all.model.npcs).sort(), ["greeter", "keeper"]);
  assert.deepEqual(Object.keys(all.model.doors).sort(), ["loop", "to_garden"]);
  assert.deepEqual(Object.keys(all.model.states).sort(),
    ["idle", "initial", "persistence", "talking", "visiting"]);
  // 不存在的别名警告
  const missing = M.exportSection(sampleV2(), ["unknown"]);
  assert.ok(missing.warnings.some(function (w) { return w.includes("unknown"); }));
  assert.deepEqual(missing.model.rooms, {});
  assert.deepEqual(Object.keys(missing.model.states).sort(),
    ["idle", "initial", "persistence"]);
  // 未选择任何房间
  const empty = M.exportSection(sampleV2(), []);
  assert.deepEqual(empty.model.rooms, {});
  assert.deepEqual(empty.model.npcs, {});
  assert.deepEqual(empty.model.order, []);
  assert.ok(empty.warnings.some(function (w) { return w.includes("order 引用 npc:greeter"); }));
  assert.deepEqual(Object.keys(empty.model.states).sort(),
    ["idle", "initial", "persistence"]);
});

test("exportSection state machine fallback and boundary models", function () {
  const model = {
    schema: "deterline.storyline/v2",
    rooms: { a: "room_a" },
    npcs: { n: { room: "a", object: "obj", prompt: "* hi/%%" } },
    doors: {},
    order: ["npc:n"],
    states: {
      persistence: "session",
      initial: "s1",
      s1: { enter: { npc: "missing" } },
      s2: { require: "s1" }
    }
  };
  const section = M.exportSection(model, ["a"]);
  // s1 因依赖未选 NPC 被删除；s2 依赖 s1 被级联删除 → states 省略
  assert.equal(section.model.states, undefined);
  assert.ok(section.warnings.some(function (w) { return w.includes("s1"); }));
  assert.ok(section.warnings.some(function (w) { return w.includes("states"); }));
  // 只有 s1 被删除，s2 无 require 时重新选择 initial
  const model2 = JSON.parse(JSON.stringify(model));
  model2.states = {
    persistence: "session",
    initial: "s1",
    s1: { enter: { npc: "missing" } },
    s2: { code: 5 }
  };
  const section2 = M.exportSection(model2, ["a"]);
  assert.equal(section2.model.states.initial, "s2");
  assert.ok(section2.warnings.some(function (w) { return w.includes("初始状态 s1"); }));
  // 非对象模型
  const bad = M.exportSection(null, ["a"]);
  assert.equal(bad.model, null);
  assert.equal(bad.warnings.length, 1);
  assert.ok(M.exportSection([], []).warnings[0].includes("模型不是对象"));
});

test("exportSection v1 and unrecognized structure boundaries", function () {
  const v1 = {
    schema: "deterline.storyline/v1",
    patch_id: "det_v1",
    room: "room_ruins1",
    npc: { object: "obj", x: 1, y: 2 },
    flag_id: 600
  };
  const kept = M.exportSection(v1, ["room_ruins1"]);
  assert.deepEqual(kept.model.room, "room_ruins1");
  assert.deepEqual(kept.model.npc, v1.npc);
  assert.deepEqual(kept.warnings, []);
  const other = M.exportSection(v1, ["room_other"]);
  assert.ok(other.warnings.some(function (w) { return w.includes("v1 room=room_ruins1"); }));
  assert.deepEqual(other.model.room, "room_ruins1");
  const unknown = M.exportSection({ foo: 1 }, ["a"]);
  assert.deepEqual(unknown.model, { foo: 1 });
  assert.ok(unknown.warnings.some(function (w) { return w.includes("未识别"); }));
});

test("shellQuote handles empty, safe, spaces and quotes", function () {
  assert.equal(M.shellQuote(""), "''");
  assert.equal(M.shellQuote(null), "''");
  assert.equal(M.shellQuote(undefined), "''");
  assert.equal(M.shellQuote("storyline.yaml"), "storyline.yaml");
  assert.equal(M.shellQuote("a/b_c-d.yaml"), "a/b_c-d.yaml");
  assert.equal(M.shellQuote("a b.yaml"), "'a b.yaml'");
  assert.equal(M.shellQuote("it's.yaml"), "'it'\\''s.yaml'");
  assert.equal(M.shellQuote("$HOME"), "'$HOME'");
  assert.equal(M.shellQuote("a\nb"), "'a\nb'");
});

test("cliHandoff path/mode boundaries", function () {
  const all = M.cliHandoff(null, null);
  assert.equal(all.length, 5);
  assert.ok(all[0].includes("--action storyline-plan --file data_win --value <defn.yaml> --dir <game.ios>"));
  assert.ok(all[3].includes("--commit"));
  assert.equal(M.cliHandoff("<defn.yaml>", "all").length, 5);
  const spaced = M.cliHandoff("my defn.yaml", "file");
  assert.equal(spaced.length, 5);
  assert.ok(spaced[0].includes("--value 'my defn.yaml'"));
  assert.equal(M.cliHandoff("x.yaml", "plan").length, 1);
  assert.ok(M.cliHandoff("x.yaml", "plan")[0].includes("storyline-plan"));
  assert.equal(M.cliHandoff("x.yaml", "storyline-geometry").length, 1);
  assert.ok(M.cliHandoff("x.yaml", "geometry")[0].includes("storyline-geometry"));
  assert.ok(M.cliHandoff("x.yaml", "build")[0].includes("storyline-build"));
  assert.ok(M.cliHandoff("x.yaml", "apply")[0].includes("storyline-apply"));
  assert.equal(M.cliHandoff("x.yaml", "undo").length, 1);
  assert.ok(M.cliHandoff("x.yaml", "undo")[0].includes("storyline-undo"));
  assert.equal(M.cliHandoff("x.yaml", "  PLAN  ").length, 1);
  assert.equal(M.cliHandoff("x.yaml", "unknown-mode").length, 5);
  assert.equal(M.cliHandoff("x.yaml", "demo").length, 5);
});

test("receiptSummary invalid inputs and unrecognized schema", function () {
  const bad = M.receiptSummary("{bad json");
  assert.equal(bad.stage, "unrecognized");
  assert.equal(bad.ok, false);
  assert.ok(bad.warnings[0].includes("JSON 解析失败"));
  assert.equal(M.receiptSummary("[]").stage, "unrecognized");
  assert.equal(M.receiptSummary(null).stage, "unrecognized");
  assert.equal(M.receiptSummary("null").stage, "unrecognized");
  assert.equal(M.receiptSummary(123).stage, "unrecognized");
  const empty = M.receiptSummary({});
  assert.equal(empty.schema, null);
  assert.equal(empty.ok, false);
  assert.equal(empty.ops.length, 0);
  assert.ok(empty.warnings.some(function (w) { return w.includes("无法识别"); }));
});

test("receiptSummary build/apply/plan ops and evidence", function () {
  const build = M.receiptSummary({
    schema: "deterline.storyline-build/v1",
    ok: true,
    patch_id: "det_x",
    product: "out.ios",
    ops_evidence: [
      { op: "flag", ref: "42" },
      { kind: "npc", id: "n" },
      "plain",
      null
    ],
    warnings: ["w1", "w2"],
    diagnostics: ["w2", "w3"],
    errors: [],
    tool_version: "1.2.3"
  });
  assert.equal(build.schema, "deterline.storyline-build/v1");
  assert.equal(build.stage, "build");
  assert.equal(build.ok, true);
  assert.deepEqual(build.ops, ["flag:42", "npc:n", "plain"]);
  assert.deepEqual(build.warnings, ["w1", "w2", "w3"]);
  assert.equal(build.patch_id, "det_x");
  assert.equal(build.evidence.product, "out.ios");
  assert.equal(build.evidence.tool_version, "1.2.3");

  const apply = M.receiptSummary({
    schema: "deterline.storyline-apply/v1",
    success: true,
    before_sha256: "a",
    after_sha256: "b",
    flag_writes: { ops: [1, true, "x", null] },
    unverified: ["u1"]
  });
  assert.equal(apply.stage, "apply");
  assert.equal(apply.ok, true);
  assert.deepEqual(apply.ops, ["1", "true", "x"]);
  assert.deepEqual(apply.warnings, ["u1"]);
  assert.equal(apply.evidence.before_sha256, "a");
  assert.equal(apply.evidence.after_sha256, "b");

  const plan = M.receiptSummary({
    schema: "deterline.storyline-plan/v1",
    route: ["a", "b"],
    stage: "custom"
  });
  assert.equal(plan.stage, "plan");
  assert.deepEqual(plan.ops, ["a", "b"]);
  assert.equal(plan.ok, true);
});

test("receiptSummary error/ok inference and no-schema inference", function () {
  const errorObj = M.receiptSummary({
    error: "boom",
    warnings: ["boom", "other"],
    ok: false
  });
  assert.equal(errorObj.ok, false);
  assert.equal(errorObj.stage, "error");
  assert.deepEqual(errorObj.warnings, ["boom", "other"]);

  const byProduct = M.receiptSummary({ product: "out.ios" });
  assert.equal(byProduct.stage, "build");
  assert.equal(byProduct.ok, false);
  assert.equal(byProduct.schema, null);

  const byBefore = M.receiptSummary({ before_sha256: "a" });
  assert.equal(byBefore.stage, "unknown");
  assert.equal(byBefore.evidence.before_sha256, "a");

  const contract = M.receiptSummary({ schema: "deterline.storyline-contract/v1" });
  assert.equal(contract.stage, "contract");

  const pack = M.receiptSummary({ schema: "deterline.pack/v1" });
  assert.equal(pack.stage, "pack");

  const jsonText = M.receiptSummary("{\"schema\":\"x-undo\",\"ok\":true}");
  assert.equal(jsonText.stage, "undo");
  assert.equal(jsonText.ok, true);
});

test("receiptSummary asStringList object fallback and schema vs ok", function () {
  const result = M.receiptSummary({
    schema: "deterline.unknown/v1",
    ops: [{ ref: "r" }, { id: 3 }, { message: "m" }, { weird: true }, { op: "x" }, ""],
    warnings: []
  });
  assert.equal(result.stage, "unknown");
  assert.equal(result.ok, true);
  assert.equal(result.ops.length, 5);
  assert.deepEqual(result.ops,
    ["r", "{\"id\":3}", "m", "{\"weird\":true}", "x"]);
  const falseOk = M.receiptSummary({ schema: "deterline.storyline-build/v1", ok: false });
  assert.equal(falseOk.ok, false);
  const stageOverride = M.receiptSummary({ stage: "MYSTAGE" });
  assert.equal(stageOverride.stage, "MYSTAGE");
});

console.log("workbench_model_test.js: " + passed + " tests passed");
