/* Deterline 作者工作台 · 纯函数模型层（UMD：window.DeterlineModel + module.exports）。
 * 不依赖框架、不发网络请求、不触碰 DOM。 */
(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.DeterlineModel = api;
  }
})(typeof window !== "undefined" ? window
  : (typeof globalThis !== "undefined" ? globalThis : this), function () {
  "use strict";

  function clone(value) {
    if (value === null || typeof value !== "object") {
      return value;
    }
    if (Array.isArray(value)) {
      return value.map(clone);
    }
    var out = {};
    Object.keys(value).forEach(function (key) {
      out[key] = clone(value[key]);
    });
    return out;
  }

  function splitLines(text) {
    if (text === null || text === undefined) {
      return [];
    }
    return String(text).replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n");
  }

  /* 行级 LCS 简化 diff：返回 [{type:"same"|"add"|"del", text, oldLine?, newLine?}] */
  function diffLines(a, b) {
    var left = splitLines(a);
    var right = splitLines(b);
    var n = left.length;
    var m = right.length;
    var table = [];
    var i;
    var j;
    for (i = 0; i <= n; i += 1) {
      table.push(new Array(m + 1).fill(0));
    }
    for (i = n - 1; i >= 0; i -= 1) {
      for (j = m - 1; j >= 0; j -= 1) {
        if (left[i] === right[j]) {
          table[i][j] = table[i + 1][j + 1] + 1;
        } else {
          table[i][j] = Math.max(table[i + 1][j], table[i][j + 1]);
        }
      }
    }
    var ops = [];
    i = 0;
    j = 0;
    var oldNo = 1;
    var newNo = 1;
    while (i < n || j < m) {
      if (i < n && j < m && left[i] === right[j]) {
        ops.push({type: "same", text: left[i], oldLine: oldNo, newLine: newNo});
        i += 1;
        j += 1;
        oldNo += 1;
        newNo += 1;
      } else if (j < m && (i >= n || table[i][j + 1] >= table[i + 1][j])) {
        ops.push({type: "add", text: right[j], oldLine: null, newLine: newNo});
        j += 1;
        newNo += 1;
      } else {
        ops.push({type: "del", text: left[i], oldLine: oldNo, newLine: null});
        i += 1;
        oldNo += 1;
      }
    }
    return ops;
  }

  function filterResources(list, query, type) {
    var items = Array.isArray(list) ? list : [];
    var q = String(query === null || query === undefined ? "" : query)
      .trim().toLowerCase();
    var t = String(type === null || type === undefined ? "" : type)
      .trim().toLowerCase();
    return items.filter(function (item) {
      if (!item || typeof item !== "object") {
        return false;
      }
      if (t && t !== "all" && t !== "*") {
        if (String(item.type || "").toLowerCase() !== t) {
          return false;
        }
      }
      if (!q) {
        return true;
      }
      var caps = Array.isArray(item.capabilities) ? item.capabilities : [];
      var hay = [item.id, item.name, item.type, item.note]
        .concat(caps)
        .filter(function (v) { return v !== null && v !== undefined; })
        .join(" ").toLowerCase();
      return hay.indexOf(q) >= 0;
    });
  }

  function paginate(items, page, size) {
    var list = Array.isArray(items) ? items : [];
    var s = Number(size);
    if (!isFinite(s) || s < 1) {
      s = 10;
    }
    s = Math.floor(s);
    var total = list.length;
    var pages = Math.max(1, Math.ceil(total / s));
    var p = Number(page);
    if (!isFinite(p) || p < 1) {
      p = 1;
    }
    p = Math.floor(p);
    if (p > pages) {
      p = pages;
    }
    var start = (p - 1) * s;
    var slice = list.slice(start, start + s);
    return {
      items: slice,
      page: p,
      pages: pages,
      pageCount: pages,
      size: s,
      total: total,
      hasPrev: p > 1,
      hasNext: p < pages,
      start: start,
      end: start + slice.length
    };
  }

  function matchResources(catalog, model) {
    var resources = Array.isArray(catalog) ? catalog.filter(function (r) {
      return r && typeof r === "object";
    }) : [];
    var selected = [];
    function addRef(value) {
      if (typeof value === "string" && value.trim() && selected.indexOf(value) < 0) {
        selected.push(value);
      }
    }
    if (model && typeof model === "object") {
      if (model.rooms && typeof model.rooms === "object" && !Array.isArray(model.rooms)) {
        Object.keys(model.rooms).forEach(function (alias) {
          addRef(model.rooms[alias]);
        });
      }
      if (typeof model.room === "string") {
        addRef(model.room);
      }
      if (model.npcs && typeof model.npcs === "object" && !Array.isArray(model.npcs)) {
        Object.keys(model.npcs).forEach(function (id) {
          var spec = model.npcs[id];
          if (spec && typeof spec === "object") {
            addRef(spec.object);
          }
        });
      }
      if (model.npc && typeof model.npc === "object") {
        addRef(model.npc.object);
      }
    }
    var lookup = new Map();
    resources.forEach(function (resource) {
      if (resource.id !== undefined && resource.id !== null) {
        lookup.set(String(resource.id), resource);
      }
      if (resource.name !== undefined && resource.name !== null) {
        lookup.set(String(resource.name), resource);
      }
    });
    var matched = [];
    var missing = [];
    var matchedResources = new Set();
    selected.forEach(function (ref) {
      var resource = lookup.get(ref);
      if (resource) {
        if (!matchedResources.has(resource)) {
          matchedResources.add(resource);
          matched.push(resource);
        }
      } else {
        missing.push(ref);
      }
    });
    var unmatched = resources.filter(function (resource) {
      return !matchedResources.has(resource);
    });
    function cid(resource) {
      if (resource.id !== undefined && resource.id !== null) {
        return String(resource.id);
      }
      return String(resource.name || "");
    }
    return {
      selected: selected,
      matched: matched,
      unmatched: unmatched,
      missing: missing,
      matchedRefs: matched.map(cid),
      unmatchedRefs: unmatched.map(cid),
      missingRefs: missing.slice()
    };
  }

  function selectedAliasList(selectedRoomAliases) {
    if (Array.isArray(selectedRoomAliases)) {
      return selectedRoomAliases.map(String);
    }
    if (selectedRoomAliases && typeof selectedRoomAliases === "object") {
      return Object.keys(selectedRoomAliases).filter(function (key) {
        return Boolean(selectedRoomAliases[key]);
      });
    }
    if (typeof selectedRoomAliases === "string" && selectedRoomAliases) {
      return [selectedRoomAliases];
    }
    return [];
  }

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  /* 章节子集导出：返回 {model, warnings}；依赖缺失进 warnings 而不是崩溃。 */
  function exportSection(model, selectedRoomAliases) {
    var warnings = [];
    if (!model || typeof model !== "object" || Array.isArray(model)) {
      return {model: clone(model), warnings: ["模型不是对象，无法导出章节副本"]};
    }
    var aliases = selectedAliasList(selectedRoomAliases);
    var aliasSet = new Set(aliases);
    var out = clone(model);

    // v2 结构
    if (model.rooms && typeof model.rooms === "object" && !Array.isArray(model.rooms)) {
      var rooms = {};
      Object.keys(model.rooms).forEach(function (alias) {
        if (aliasSet.has(alias)) {
          rooms[alias] = clone(model.rooms[alias]);
        }
      });
      aliases.forEach(function (alias) {
        if (!hasOwn(model.rooms, alias)) {
          warnings.push("所选房间别名不存在: " + alias + "（已忽略，请补齐 rooms）");
        }
      });
      out.rooms = rooms;

      var npcs = {};
      if (model.npcs && typeof model.npcs === "object" && !Array.isArray(model.npcs)) {
        Object.keys(model.npcs).forEach(function (id) {
          var spec = model.npcs[id];
          if (spec && typeof spec === "object" && aliasSet.has(spec.room)) {
            npcs[id] = clone(spec);
          }
        });
      }
      out.npcs = npcs;

      var doors = {};
      if (model.doors && typeof model.doors === "object" && !Array.isArray(model.doors)) {
        Object.keys(model.doors).forEach(function (id) {
          var spec = model.doors[id];
          if (!spec || typeof spec !== "object") {
            return;
          }
          var fromOk = aliasSet.has(spec.from);
          var toOk = aliasSet.has(spec.to);
          if (fromOk && toOk) {
            doors[id] = clone(spec);
          } else if (fromOk || toOk) {
            var lost = [];
            if (!fromOk) {
              lost.push(String(spec.from));
            }
            if (!toOk) {
              lost.push(String(spec.to));
            }
            warnings.push("门 " + id + " 连接到未选房间（" + lost.join(" / ") +
              "），已省略；如需要请勾选对应房间");
          }
        });
        out.doors = doors;
      }

      if (Array.isArray(model.order)) {
        var order = [];
        model.order.forEach(function (ref) {
          var text = String(ref);
          var idx = text.indexOf(":");
          var kind = idx >= 0 ? text.slice(0, idx) : "";
          var oid = idx >= 0 ? text.slice(idx + 1) : text;
          var kept = kind === "npc" ? hasOwn(npcs, oid)
            : (kind === "door" ? hasOwn(doors, oid) : false);
          if (kept) {
            order.push(text);
            return;
          }
          var had = (kind === "npc" && model.npcs && hasOwn(model.npcs, oid)) ||
            (kind === "door" && model.doors && hasOwn(model.doors, oid));
          if (had) {
            warnings.push("order 引用 " + text +
              " 已随房间子集裁剪移除（请确认是否需要补齐对应房间/NPC）");
          } else if (!aliasSet.size) {
            warnings.push("order 引用 " + text + " 无法满足（未选择房间）");
          }
        });
        out.order = order;
      }

      if (model.states && typeof model.states === "object" && !Array.isArray(model.states)) {
        var statesIn = model.states;
        var persistence = statesIn.persistence;
        var initial = statesIn.initial;
        var entries = {};
        Object.keys(statesIn).forEach(function (key) {
          if (key === "persistence" || key === "initial") {
            return;
          }
          entries[key] = clone(statesIn[key]);
        });
        var changed = true;
        while (changed) {
          changed = false;
          Object.keys(entries).forEach(function (sid) {
            var spec = entries[sid];
            if (!spec || typeof spec !== "object") {
              return;
            }
            if (spec.enter && typeof spec.enter === "object" && spec.enter.npc &&
                !hasOwn(npcs, String(spec.enter.npc))) {
              warnings.push("状态 " + sid + " 依赖未选 NPC " + spec.enter.npc +
                "，已省略；补齐请勾选其所在房间");
              delete entries[sid];
              changed = true;
              return;
            }
            if (spec.require && !hasOwn(entries, String(spec.require))) {
              warnings.push("状态 " + sid + " 依赖未包含的 require 状态 " +
                spec.require + "，已省略");
              delete entries[sid];
              changed = true;
            }
          });
        }
        var newInitial = initial;
        if (!hasOwn(entries, String(newInitial))) {
          var remaining = Object.keys(entries);
          if (remaining.length) {
            newInitial = remaining[0];
            warnings.push("初始状态 " + initial + " 已随子集省略，暂以 " +
              newInitial + " 作为 initial（请核对状态机）");
          } else {
            newInitial = null;
          }
        }
        if (newInitial) {
          var statesOut = {persistence: persistence, initial: newInitial};
          Object.keys(entries).forEach(function (sid) {
            statesOut[sid] = entries[sid];
          });
          out.states = statesOut;
        } else {
          delete out.states;
          warnings.push("状态机依赖的资源均不在子集内，已省略 states 块");
        }
      }
      return {model: out, warnings: warnings};
    }

    // v1 结构（只读单房间）
    if (model.room !== undefined || model.npc !== undefined) {
      if (aliasSet.size > 0 && model.room && !aliasSet.has(String(model.room))) {
        warnings.push("所选房间不包含 v1 room=" + model.room +
          "，子集仍保留 v1 单房间结构（v1 只读，建议迁移后再导出）");
      }
      out.room = model.room;
      out.npc = clone(model.npc);
      return {model: out, warnings: warnings};
    }

    warnings.push("未识别的模型结构，章节导出返回原样副本");
    return {model: out, warnings: warnings};
  }

  function shellQuote(path) {
    var text = path === null || path === undefined ? "" : String(path);
    if (text === "") {
      return "''";
    }
    if (/^[A-Za-z0-9_@%+=:,./-]+$/.test(text)) {
      return text;
    }
    return "'" + text.replace(/'/g, "'\\''") + "'";
  }

  function cliHandoff(path, mode) {
    var raw = path === null || path === undefined ? "" : String(path).trim();
    var defn = raw === "" ? "<defn.yaml>"
      : (raw === "<defn.yaml>" ? raw : shellQuote(raw));
    var game = "<game.ios>";
    var prefix = "python3 scripts/modify_save.py";
    var commands = [
      prefix + " --action storyline-plan --file data_win --value " + defn +
        " --dir " + game,
      prefix + " --action storyline-geometry --file data_win --value " + defn +
        " --dir " + game,
      prefix + " --action storyline-build --file data_win --value " + defn +
        " --workspace det_demo --dir " + game,
      prefix + " --action storyline-apply --file data_win --value " + defn +
        " --workspace det_demo --dir " + game + " --commit",
      prefix + " --action storyline-undo --file data_win --value " + defn +
        " --dir " + game
    ];
    var m = String(mode === null || mode === undefined ? "" : mode)
      .trim().toLowerCase();
    if (!m || m === "all" || m === "full" || m === "file" || m === "project" ||
        m === "demo" || m === "write") {
      return commands;
    }
    var indexMap = {
      "plan": 0, "storyline-plan": 0,
      "geometry": 1, "storyline-geometry": 1,
      "build": 2, "storyline-build": 2,
      "apply": 3, "storyline-apply": 3,
      "undo": 4, "storyline-undo": 4
    };
    if (Object.prototype.hasOwnProperty.call(indexMap, m)) {
      return [commands[indexMap[m]]];
    }
    return commands;
  }

  function asStringList(value) {
    if (!Array.isArray(value)) {
      return [];
    }
    var out = [];
    value.forEach(function (item) {
      if (item === null || item === undefined) {
        return;
      }
      if (typeof item === "string") {
        if (item) {
          out.push(item);
        }
        return;
      }
      if (typeof item === "number" || typeof item === "boolean") {
        out.push(String(item));
        return;
      }
      if (typeof item === "object") {
        var label = item.ref || item.id || item.label || item.message || item.op;
        if (typeof label === "string" && label) {
          out.push(label);
        } else {
          try {
            out.push(JSON.stringify(item));
          } catch (err) {
            out.push("[无法展示的条目]");
          }
        }
      }
    });
    return out;
  }

  function inferStage(schema, data) {
    var s = String(schema || "");
    if (s.indexOf("build") >= 0) { return "build"; }
    if (s.indexOf("apply") >= 0) { return "apply"; }
    if (s.indexOf("undo") >= 0) { return "undo"; }
    if (s.indexOf("plan") >= 0) { return "plan"; }
    if (s.indexOf("compose") >= 0) { return "compose"; }
    if (s.indexOf("pack") >= 0) { return "pack"; }
    if (s.indexOf("start") >= 0) { return "start"; }
    if (s.indexOf("contract") >= 0) { return "contract"; }
    if (typeof data.stage === "string" && data.stage) {
      return data.stage;
    }
    if (data.error || data.ok === false) { return "error"; }
    if (data.product || data.workspace) { return "build"; }
    if (data.before_sha256 || data.after_sha256) { return "apply"; }
    return schema ? "unknown" : "unrecognized";
  }

  function receiptSummary(json) {
    var data = json;
    var warnings = [];
    if (typeof data === "string") {
      try {
        data = JSON.parse(data);
      } catch (err) {
        return {
          schema: null,
          stage: "unrecognized",
          ok: false,
          ops: [],
          warnings: ["JSON 解析失败: " + String(err && err.message || err)],
          evidence: {},
          patch_id: null
        };
      }
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return {
        schema: null,
        stage: "unrecognized",
        ok: false,
        ops: [],
        warnings: ["无法识别的回执结构（应为 JSON 对象）"],
        evidence: {},
        patch_id: null
      };
    }
    var schema = typeof data.schema === "string" ? data.schema : null;
    var stage = inferStage(schema, data);
    var ops = [];
    if (Array.isArray(data.ops)) {
      ops = asStringList(data.ops);
    } else if (Array.isArray(data.ops_evidence)) {
      data.ops_evidence.forEach(function (entry) {
        if (entry && typeof entry === "object") {
          var kind = entry.op || entry.kind || "op";
          var ref = entry.ref || entry.id || "";
          ops.push(ref ? String(kind) + ":" + String(ref) : String(kind));
        } else if (typeof entry === "string") {
          ops.push(entry);
        }
      });
    } else if (data.flag_writes && Array.isArray(data.flag_writes.ops)) {
      ops = asStringList(data.flag_writes.ops);
    } else if (Array.isArray(data.route)) {
      ops = asStringList(data.route);
    }
    function addWarnings(key) {
      if (Array.isArray(data[key])) {
        asStringList(data[key]).forEach(function (text) {
          if (warnings.indexOf(text) < 0) {
            warnings.push(text);
          }
        });
      }
    }
    addWarnings("warnings");
    addWarnings("diagnostics");
    addWarnings("errors");
    addWarnings("unverified");
    if (typeof data.error === "string" && data.error) {
      if (warnings.indexOf(data.error) < 0) {
        warnings.push(data.error);
      }
    }
    var ok;
    if (typeof data.ok === "boolean") {
      ok = data.ok;
    } else if (typeof data.success === "boolean") {
      ok = data.success;
    } else if (data.error) {
      ok = false;
    } else if (schema) {
      ok = true;
    } else {
      ok = false;
    }
    if (!schema && !data.error && ops.length === 0 && warnings.length === 0) {
      if (data.patch_id || data.before_sha256 || data.product) {
        stage = data.product ? "build" : "unknown";
      } else {
        warnings.push("无法识别的回执结构（缺少 schema 且无可展示字段）");
      }
    }
    var evidence = {};
    ["patch_id", "defn_sha256", "semantic_sha256", "baseline_sha256",
      "before_sha256", "after_sha256", "product_sha256", "product",
      "workspace", "target", "tool_version", "evidence", "undo", "flag_id"
    ].forEach(function (key) {
      if (data[key] !== undefined) {
        evidence[key] = data[key];
      }
    });
    return {
      schema: schema,
      stage: stage,
      ok: ok,
      ops: ops,
      warnings: warnings,
      evidence: evidence,
      patch_id: typeof data.patch_id === "string" ? data.patch_id : null
    };
  }

  /* ------------------------------------------------------------------ *
   * D03 可视推演纯函数：布局、折叠、偏好、预览导出、展示辅助
   * ------------------------------------------------------------------ */

  var VISUAL_PREF_KINDS = ["route", "room", "session", "text", "diff", "receipt"];
  var VISUAL_PREF_LANGS = ["zh", "en", "mixed"];
  var VISUAL_PREF_FONTS = ["pixel_ascii", "typer31_cjk"];
  var VISUAL_PREF_STAGES = ["all", "build", "apply", "undo"];
  var VISUAL_STATUS_INFO = {
    ok: {label: "完成", glyph: "✓"},
    blocked: {label: "阻塞", glyph: "✗"},
    info: {label: "提示", glyph: "ℹ"},
    missing: {label: "缺失", glyph: "－"},
    error: {label: "失败", glyph: "✗"},
    undone: {label: "已撤销", glyph: "↺"},
    unknown: {label: "未知/旧版", glyph: "?"},
    matched: {label: "匹配", glyph: "✓"},
    extra: {label: "多出", glyph: "＋"},
    actual_only: {label: "仅实测", glyph: "○"},
    evidence_gap: {label: "证据缺口", glyph: "⚠"},
    reachable: {label: "可达", glyph: "●"},
    unreachable: {label: "不可达", glyph: "○"},
    dead_end: {label: "死路", glyph: "■"}
  };
  var VISUAL_STAGE_LABELS = {
    build: "构建（build）",
    apply: "应用（apply）",
    undo: "撤销（undo）",
    all: "全部阶段（all）",
    ok: "完成（ok）",
    missing: "缺失（missing）",
    error: "失败（error）",
    undone: "已撤销（undone）",
    unknown: "未知/旧版（unknown）"
  };

  function visualPrefStr(value, maxLen) {
    if (typeof value !== "string") {
      return null;
    }
    var limit = typeof maxLen === "number" && maxLen > 0 ? maxLen : 160;
    var text = value.trim();
    if (!text || text.length > limit) {
      return null;
    }
    if (/[\u0000-\u001f\u007f]/.test(text)) {
      return null;
    }
    return text;
  }

  function visualPrefStrList(value, maxItems, maxLen) {
    if (!Array.isArray(value)) {
      return null;
    }
    var cap = typeof maxItems === "number" && maxItems > 0 ? maxItems : 64;
    var out = [];
    var seen = {};
    for (var i = 0; i < value.length && out.length < cap; i += 1) {
      var item = visualPrefStr(value[i], maxLen);
      if (item && !Object.prototype.hasOwnProperty.call(seen, item)) {
        seen[item] = true;
        out.push(item);
      }
    }
    return out;
  }

  function visualPrefInt(value, minimum, maximum) {
    if (typeof value !== "number" || !isFinite(value)) {
      return null;
    }
    if (Math.floor(value) !== value) {
      return null;
    }
    if (typeof minimum === "number" && value < minimum) {
      return null;
    }
    if (typeof maximum === "number" && value > maximum) {
      return null;
    }
    return value;
  }

  function visualCleanPrefs(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      return {};
    }
    var out = {};
    var value;
    value = visualPrefStr(raw.kind, 32);
    if (value && VISUAL_PREF_KINDS.indexOf(value) >= 0) {
      out.kind = value;
    }
    value = visualPrefStr(raw.language, 16);
    if (value && VISUAL_PREF_LANGS.indexOf(value) >= 0) {
      out.language = value;
    }
    value = visualPrefStr(raw.font, 32);
    if (value && VISUAL_PREF_FONTS.indexOf(value) >= 0) {
      out.font = value;
    }
    value = visualPrefInt(raw.lineWidth, 1, 500);
    if (value !== null) {
      out.lineWidth = value;
    }
    value = visualPrefStr(raw.startRoom, 160);
    if (value) {
      out.startRoom = value;
    }
    value = visualPrefStrList(raw.goals, 128, 160);
    if (value !== null) {
      out.goals = value;
    }
    value = visualPrefStrList(raw.closedDoors, 128, 160);
    if (value !== null) {
      out.closedDoors = value;
    }
    value = visualPrefStr(raw.room, 160);
    if (value) {
      out.room = value;
    }
    value = visualPrefStr(raw.npc, 160);
    if (value) {
      out.npc = value;
    }
    value = visualPrefStr(raw.sessionNpc, 160);
    if (value) {
      out.sessionNpc = value;
    }
    value = visualPrefStr(raw.sessionRoom, 160);
    if (value) {
      out.sessionRoom = value;
    }
    value = visualPrefStr(raw.stage, 16);
    if (value && VISUAL_PREF_STAGES.indexOf(value) >= 0) {
      out.stage = value;
    }
    value = visualPrefStrList(raw.collapsedGroups, 64, 160);
    if (value !== null) {
      out.collapsedGroups = value;
    }
    value = visualPrefStr(raw.highlight, 300);
    if (value) {
      out.highlight = value;
    }
    if (raw.viewport && typeof raw.viewport === "object" && !Array.isArray(raw.viewport)) {
      var vx = visualPrefInt(raw.viewport.x, -1000000, 1000000);
      var vy = visualPrefInt(raw.viewport.y, -1000000, 1000000);
      var vw = visualPrefInt(raw.viewport.w, 1, 1000000);
      var vh = visualPrefInt(raw.viewport.h, 1, 1000000);
      if (vx !== null && vy !== null && vw !== null && vh !== null) {
        out.viewport = {x: vx, y: vy, w: vw, h: vh};
      }
    }
    return out;
  }

  function visualPrefsSerialize(prefs) {
    try {
      return JSON.stringify(visualCleanPrefs(prefs));
    } catch (err) {
      return "{}";
    }
  }

  function visualPrefsParse(text) {
    if (text === null || text === undefined) {
      return {};
    }
    if (typeof text === "string") {
      var trimmed = text.trim();
      if (!trimmed) {
        return {};
      }
      var parsed;
      try {
        parsed = JSON.parse(trimmed);
      } catch (err) {
        return {};
      }
      return visualCleanPrefs(parsed);
    }
    if (typeof text === "object" && !Array.isArray(text)) {
      return visualCleanPrefs(text);
    }
    return {};
  }

  function visualNum(value, fallback) {
    var n = Number(value);
    return isFinite(n) ? n : fallback;
  }

  function visualPosInt(value, fallback, minimum, maximum) {
    var n = Number(value);
    if (!isFinite(n)) {
      return fallback;
    }
    n = Math.floor(n);
    if (typeof minimum === "number" && n < minimum) {
      return fallback;
    }
    if (typeof maximum === "number" && n > maximum) {
      return fallback;
    }
    return n;
  }

  /* 确定性图布局：按入度分层，同层网格换行；环/自环不崩且不重叠。 */
  function visualGraphLayout(nodes, edges, options) {
    var opts = options && typeof options === "object" ? options : {};
    var nodeW = visualPosInt(
      opts.w !== undefined ? opts.w
        : (opts.width !== undefined ? opts.width
          : (opts.nodeWidth !== undefined ? opts.nodeWidth : 160)),
      160, 24, 600);
    var nodeH = visualPosInt(
      opts.h !== undefined ? opts.h
        : (opts.height !== undefined ? opts.height
          : (opts.nodeHeight !== undefined ? opts.nodeHeight : 58)),
      58, 20, 400);
    var gapX = visualPosInt(opts.gapX, 44, 0, 400);
    var gapY = visualPosInt(opts.gapY, 42, 0, 400);
    var maxCols = visualPosInt(opts.maxCols, 6, 1, 100);
    var collapsedMap = {};
    var rawCollapsed = opts.collapsedGroups !== undefined
      ? opts.collapsedGroups : opts.collapsed;
    if (Array.isArray(rawCollapsed)) {
      rawCollapsed.forEach(function (gid) {
        var s = visualPrefStr(gid, 160);
        if (s) {
          collapsedMap[s] = true;
        }
      });
    } else if (rawCollapsed && typeof rawCollapsed === "object") {
      Object.keys(rawCollapsed).forEach(function (gid) {
        if (rawCollapsed[gid]) {
          collapsedMap[gid] = true;
        }
      });
    }

    var rawNodes = Array.isArray(nodes) ? nodes : [];
    var byId = {};
    var ids = [];
    rawNodes.forEach(function (node) {
      if (!node || typeof node !== "object" || node.id === undefined ||
          node.id === null) {
        return;
      }
      var id = String(node.id);
      if (!id || Object.prototype.hasOwnProperty.call(byId, id)) {
        return;
      }
      byId[id] = node;
      ids.push(id);
    });
    ids.sort();

    var edgePairs = [];
    var seenEdge = {};
    var rawEdges = Array.isArray(edges) ? edges : [];
    rawEdges.forEach(function (edge) {
      if (!edge || typeof edge !== "object") {
        return;
      }
      var from = edge.from !== undefined ? edge.from : edge.source;
      var to = edge.to !== undefined ? edge.to : edge.target;
      if (from === undefined || from === null || to === undefined || to === null) {
        return;
      }
      var f = String(from);
      var t = String(to);
      if (f === t || !Object.prototype.hasOwnProperty.call(byId, f) ||
          !Object.prototype.hasOwnProperty.call(byId, t)) {
        return;
      }
      var key = f + "\u0000" + t;
      if (seenEdge[key]) {
        return;
      }
      seenEdge[key] = true;
      edgePairs.push([f, t]);
    });
    edgePairs.sort(function (a, b) {
      if (a[0] !== b[0]) {
        return a[0] < b[0] ? -1 : 1;
      }
      if (a[1] !== b[1]) {
        return a[1] < b[1] ? -1 : 1;
      }
      return 0;
    });

    var indeg = {};
    var adj = {};
    var predMax = {};
    ids.forEach(function (id) {
      indeg[id] = 0;
      adj[id] = [];
      predMax[id] = -1;
    });
    edgePairs.forEach(function (pair) {
      adj[pair[0]].push(pair[1]);
      indeg[pair[1]] += 1;
    });
    var queue = ids.filter(function (id) {
      return indeg[id] === 0;
    }).sort();
    var layer = {};
    var maxLayer = -1;
    while (queue.length) {
      queue.sort();
      var id = queue.shift();
      var lv = predMax[id] < 0 ? 0 : predMax[id] + 1;
      layer[id] = lv;
      if (lv > maxLayer) {
        maxLayer = lv;
      }
      adj[id].slice().sort().forEach(function (next) {
        if (lv > predMax[next]) {
          predMax[next] = lv;
        }
        indeg[next] -= 1;
        if (indeg[next] === 0) {
          queue.push(next);
        }
      });
    }
    var leftovers = ids.filter(function (id) {
      return !Object.prototype.hasOwnProperty.call(layer, id);
    });
    if (leftovers.length) {
      var nextLayer = maxLayer + 1;
      leftovers.forEach(function (id) {
        layer[id] = nextLayer;
      });
      maxLayer = nextLayer;
    }

    var layerMembers = {};
    ids.forEach(function (id) {
      var key = String(layer[id]);
      if (!layerMembers[key]) {
        layerMembers[key] = [];
      }
      layerMembers[key].push(id);
    });
    var layerKeys = Object.keys(layerMembers).map(Number).sort(function (a, b) {
      return a - b;
    });
    var positions = {};
    var cursorY = 0;
    layerKeys.forEach(function (lvKey) {
      var members = layerMembers[String(lvKey)].slice().sort();
      var rows = Math.max(1, Math.ceil(members.length / maxCols));
      members.forEach(function (id, index) {
        var row = Math.floor(index / maxCols);
        var col = index % maxCols;
        positions[id] = {
          x: col * (nodeW + gapX),
          y: cursorY + row * (nodeH + gapY)
        };
      });
      cursorY += rows * (nodeH + gapY);
    });

    var outNodes = [];
    var width = 0;
    var height = 0;
    ids.forEach(function (id) {
      var src = byId[id];
      var pos = positions[id];
      var group = src.group !== undefined && src.group !== null
        ? String(src.group) : null;
      if (!group && opts.group !== undefined && opts.group !== null) {
        group = String(opts.group);
      }
      var collapsed = src.collapsed === true || !!(group && collapsedMap[group]);
      var box = {
        id: id,
        x: pos.x,
        y: pos.y,
        w: nodeW,
        h: nodeH,
        group: group,
        collapsed: collapsed
      };
      outNodes.push(box);
      if (pos.x + nodeW > width) {
        width = pos.x + nodeW;
      }
      if (pos.y + nodeH > height) {
        height = pos.y + nodeH;
      }
    });
    return {
      width: width,
      height: height,
      nodes: outNodes,
      nodeWidth: nodeW,
      nodeHeight: nodeH
    };
  }

  function visualEdgeLine(src, dst, box) {
    var opts = box && typeof box === "object" && !Array.isArray(box) ? box : {};

    function fmt(n) {
      var num = visualNum(n, 0);
      var rounded = Math.round(num * 100) / 100;
      return String(rounded);
    }

    function asRect(value) {
      if (!value || typeof value !== "object") {
        return {cx: 0, cy: 0, hw: 0, hh: 0};
      }
      if (Array.isArray(value)) {
        return {cx: visualNum(value[0], 0), cy: visualNum(value[1], 0),
          hw: 0, hh: 0};
      }
      var w = visualNum(
        value.w !== undefined ? value.w
          : (value.width !== undefined ? value.width : 0), 0);
      var h = visualNum(
        value.h !== undefined ? value.h
          : (value.height !== undefined ? value.height : 0), 0);
      var hw = Math.abs(w) / 2;
      var hh = Math.abs(h) / 2;
      var cx = value.cx !== undefined
        ? visualNum(value.cx, 0)
        : visualNum(value.x, 0) + hw;
      var cy = value.cy !== undefined
        ? visualNum(value.cy, 0)
        : visualNum(value.y, 0) + hh;
      return {cx: cx, cy: cy, hw: hw, hh: hh};
    }

    function exitPoint(rect, towardX, towardY) {
      var dx = towardX - rect.cx;
      var dy = towardY - rect.cy;
      if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) {
        return {x: rect.cx, y: rect.cy};
      }
      var tx = rect.hw > 0 ? rect.hw / Math.abs(dx) : Infinity;
      var ty = rect.hh > 0 ? rect.hh / Math.abs(dy) : Infinity;
      var scale = Math.min(tx, ty);
      if (!isFinite(scale)) {
        scale = 1;
      }
      return {x: rect.cx + dx * scale, y: rect.cy + dy * scale};
    }

    var a = asRect(src);
    var b = asRect(dst);
    var dx = b.cx - a.cx;
    var dy = b.cy - a.cy;
    if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) {
      var hw = a.hw > 0 ? a.hw : 20;
      var hh = a.hh > 0 ? a.hh : 16;
      var loop = Math.max(18, hw * 0.8);
      var sx = a.cx + hw;
      var sy = a.cy - hh * 0.35;
      var ex = a.cx + hw;
      var ey = a.cy + hh * 0.35;
      var loopPath = "M" + fmt(sx) + " " + fmt(sy) +
        " C" + fmt(a.cx + hw + loop) + " " + fmt(a.cy - hh * 1.5) +
        " " + fmt(a.cx + hw + loop) + " " + fmt(a.cy + hh * 1.5) +
        " " + fmt(ex) + " " + fmt(ey);
      return {
        x1: sx,
        y1: sy,
        x2: ex,
        y2: ey,
        cx: a.cx + hw + loop * 0.5,
        cy: a.cy,
        labelX: a.cx + hw + loop,
        labelY: a.cy,
        path: loopPath,
        selfLoop: true
      };
    }
    var p1 = exitPoint(a, b.cx, b.cy);
    var p2 = exitPoint(b, a.cx, a.cy);
    var length = Math.sqrt(dx * dx + dy * dy) || 1;
    var nx = -dy / length;
    var ny = dx / length;
    var mx = (p1.x + p2.x) / 2;
    var my = (p1.y + p2.y) / 2;
    var curve = visualNum(
      opts.curve !== undefined ? opts.curve : opts.offset, 0);
    var cxp = mx + nx * curve;
    var cyp = my + ny * curve;
    var path;
    var labelX = mx;
    var labelY = my;
    if (Math.abs(curve) > 1e-9) {
      path = "M" + fmt(p1.x) + " " + fmt(p1.y) +
        " Q" + fmt(cxp) + " " + fmt(cyp) +
        " " + fmt(p2.x) + " " + fmt(p2.y);
      labelX = (p1.x + 2 * cxp + p2.x) / 4;
      labelY = (p1.y + 2 * cyp + p2.y) / 4;
    } else {
      path = "M" + fmt(p1.x) + " " + fmt(p1.y) +
        " L" + fmt(p2.x) + " " + fmt(p2.y);
      cxp = mx;
      cyp = my;
    }
    return {
      x1: p1.x,
      y1: p1.y,
      x2: p2.x,
      y2: p2.y,
      cx: cxp,
      cy: cyp,
      labelX: labelX,
      labelY: labelY,
      path: path,
      selfLoop: false
    };
  }

  /* 折叠分组：返回隐藏节点集合；跨组/跨折叠边保留在 crossEdges。 */
  function visualCollapseNodes(nodes, edges, groups, collapsedGroups) {
    var collapsed = {};
    if (Array.isArray(collapsedGroups)) {
      collapsedGroups.forEach(function (gid) {
        var s = visualPrefStr(gid, 160);
        if (s) {
          collapsed[s] = true;
        }
      });
    } else if (collapsedGroups && typeof collapsedGroups === "object") {
      Object.keys(collapsedGroups).forEach(function (gid) {
        if (collapsedGroups[gid]) {
          collapsed[gid] = true;
        }
      });
    }

    var nodeList = [];
    var nodeById = {};
    var memberGroup = {};
    (Array.isArray(nodes) ? nodes : []).forEach(function (node) {
      if (!node || typeof node !== "object" || node.id === undefined ||
          node.id === null) {
        return;
      }
      var id = String(node.id);
      if (!id || Object.prototype.hasOwnProperty.call(nodeById, id)) {
        return;
      }
      nodeList.push(node);
      nodeById[id] = node;
      if (node.group !== undefined && node.group !== null) {
        var g = visualPrefStr(node.group, 160);
        if (g) {
          memberGroup[id] = g;
        }
      }
    });

    if (Array.isArray(groups)) {
      groups.forEach(function (group) {
        if (!group || typeof group !== "object") {
          return;
        }
        var gidRaw = group.id !== undefined ? group.id
          : (group.group !== undefined ? group.group
            : (group.label !== undefined ? group.label : ""));
        var gid = visualPrefStr(gidRaw === null || gidRaw === undefined
          ? "" : String(gidRaw), 160);
        if (!gid) {
          return;
        }
        var members = Array.isArray(group.members) ? group.members
          : (Array.isArray(group.nodes) ? group.nodes : []);
        members.forEach(function (member) {
          var mid = member && typeof member === "object"
            ? (member.id !== undefined ? member.id : member.alias)
            : member;
          if (mid === undefined || mid === null) {
            return;
          }
          var id = String(mid);
          if (Object.prototype.hasOwnProperty.call(nodeById, id)) {
            memberGroup[id] = gid;
          }
        });
      });
    } else if (groups && typeof groups === "object") {
      Object.keys(groups).forEach(function (gidRaw) {
        var gid = visualPrefStr(gidRaw, 160);
        if (!gid) {
          return;
        }
        var val = groups[gidRaw];
        var members = Array.isArray(val) ? val
          : (val && typeof val === "object" && Array.isArray(val.members)
            ? val.members : []);
        members.forEach(function (member) {
          var mid = member && typeof member === "object"
            ? (member.id !== undefined ? member.id : member.alias)
            : member;
          if (mid === undefined || mid === null) {
            return;
          }
          var id = String(mid);
          if (Object.prototype.hasOwnProperty.call(nodeById, id)) {
            memberGroup[id] = gid;
          }
        });
      });
    }

    var hiddenIds = [];
    var visibleIds = [];
    var hiddenNodes = [];
    var visibleNodes = [];
    nodeList.forEach(function (node) {
      var id = String(node.id);
      var group = Object.prototype.hasOwnProperty.call(memberGroup, id)
        ? memberGroup[id]
        : (node.group !== undefined && node.group !== null
          ? visualPrefStr(String(node.group), 160) : null);
      var isHidden = !!(group && collapsed[group]) || node.collapsed === true;
      if (isHidden) {
        hiddenIds.push(id);
        hiddenNodes.push(node);
      } else {
        visibleIds.push(id);
        visibleNodes.push(node);
      }
    });

    var hiddenSet = {};
    hiddenIds.forEach(function (id) {
      hiddenSet[id] = true;
    });
    var crossEdges = [];
    (Array.isArray(edges) ? edges : []).forEach(function (edge) {
      if (!edge || typeof edge !== "object") {
        return;
      }
      var fromRaw = edge.from !== undefined ? edge.from : edge.source;
      var toRaw = edge.to !== undefined ? edge.to : edge.target;
      var from = fromRaw === undefined || fromRaw === null
        ? null : String(fromRaw);
      var to = toRaw === undefined || toRaw === null ? null : String(toRaw);
      var fromHidden = !!(from && hiddenSet[from]);
      var toHidden = !!(to && hiddenSet[to]);
      var fromGroup = from && Object.prototype.hasOwnProperty.call(memberGroup, from)
        ? memberGroup[from] : null;
      var toGroup = to && Object.prototype.hasOwnProperty.call(memberGroup, to)
        ? memberGroup[to] : null;
      var cross = false;
      if (fromHidden && toHidden) {
        cross = !!(fromGroup && toGroup && fromGroup !== toGroup);
      } else if (fromHidden !== toHidden) {
        var hiddenGroup = fromHidden ? fromGroup : toGroup;
        var visibleGroup = fromHidden ? toGroup : fromGroup;
        cross = !!(hiddenGroup && (!visibleGroup || hiddenGroup !== visibleGroup));
      }
      if (cross) {
        crossEdges.push(edge);
      }
    });

    var hiddenGroups = Object.keys(collapsed).filter(function (gid) {
      return !!collapsed[gid];
    }).sort();
    return {
      hidden: hiddenIds,
      hiddenNodeIds: hiddenIds,
      hiddenNodes: hiddenNodes,
      visibleNodeIds: visibleIds,
      visibleNodes: visibleNodes,
      hiddenGroups: hiddenGroups,
      crossEdges: crossEdges,
      crossEdgeCount: crossEdges.length
    };
  }

  function visualStageLabel(stage) {
    var key = String(stage === null || stage === undefined ? "" : stage)
      .trim().toLowerCase();
    if (Object.prototype.hasOwnProperty.call(VISUAL_STAGE_LABELS, key)) {
      return VISUAL_STAGE_LABELS[key];
    }
    return key ? key : "未知阶段";
  }

  function visualStatusGlyph(status) {
    var key = String(status === null || status === undefined ? "" : status)
      .trim().toLowerCase();
    if (Object.prototype.hasOwnProperty.call(VISUAL_STATUS_INFO, key)) {
      return VISUAL_STATUS_INFO[key].glyph;
    }
    return "?";
  }

  function visualStatusLabel(status) {
    var key = String(status === null || status === undefined ? "" : status)
      .trim().toLowerCase();
    if (Object.prototype.hasOwnProperty.call(VISUAL_STATUS_INFO, key)) {
      return VISUAL_STATUS_INFO[key].label;
    }
    return key || "未知";
  }

  function visualStageGlyph(stage) {
    return visualStatusGlyph(stage);
  }

  function visualFormatSha(value, length) {
    if (value === null || value === undefined) {
      return "—";
    }
    var text = String(value).trim();
    if (!text) {
      return "—";
    }
    var n = Number(length);
    if (!isFinite(n) || n < 4) {
      n = 12;
    }
    n = Math.floor(n);
    if (text.length <= n) {
      return text;
    }
    return text.slice(0, n) + "…";
  }

  function visualDiffStatus(status) {
    var key = String(status === null || status === undefined ? "" : status)
      .trim().toLowerCase();
    var info = Object.prototype.hasOwnProperty.call(VISUAL_STATUS_INFO, key)
      ? VISUAL_STATUS_INFO[key]
      : {label: key || "未知", glyph: "?"};
    return {
      status: key,
      label: info.label,
      glyph: info.glyph,
      text: info.glyph + " " + info.label
    };
  }

  function visualXmlEscape(value) {
    var text = value === null || value === undefined ? "" : String(value);
    return text.replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /* 原创合成 SVG 对话预览：纯文本/几何，不引用外部资源，全部 XML 转义。 */
  function visualDialogSvg(input, extraMeta) {
    if (!input || typeof input !== "object") {
      return "";
    }
    var preview = input.preview && typeof input.preview === "object"
      ? input.preview : input;
    var identity = {};
    if (preview.preview_identity && typeof preview.preview_identity === "object") {
      identity = preview.preview_identity;
    } else if (preview.identity && typeof preview.identity === "object") {
      identity = preview.identity;
    } else if (input.preview_identity && typeof input.preview_identity === "object") {
      identity = input.preview_identity;
    }
    var meta = extraMeta && typeof extraMeta === "object" ? extraMeta : {};
    var rawPages = Array.isArray(preview.pages) ? preview.pages : [];
    var pages = [];
    rawPages.forEach(function (page) {
      if (!page || typeof page !== "object") {
        return;
      }
      var rawLines = Array.isArray(page.lines) ? page.lines : [];
      var lines = [];
      rawLines.forEach(function (line) {
        if (typeof line === "string") {
          lines.push({text: line, visible_text: line});
        } else if (line && typeof line === "object") {
          lines.push(line);
        }
      });
      pages.push({
        lines: lines,
        terminator: page.terminator,
        raw: page.raw
      });
    });
    if (!pages.length) {
      var fallback = "";
      if (typeof preview.expanded === "string" && preview.expanded) {
        fallback = preview.expanded;
      } else if (typeof preview.raw === "string" && preview.raw) {
        fallback = preview.raw;
      }
      if (!fallback) {
        return "";
      }
      var fallbackLines = fallback.replace(/\r\n/g, "\n").replace(/\r/g, "\n")
        .split("\n").map(function (line) {
          return {text: line, visible_text: line};
        });
      pages = [{lines: fallbackLines, terminator: null, raw: fallback}];
    }
    var box = preview.box && typeof preview.box === "object" ? preview.box : {};
    var choice = preview.choice && typeof preview.choice === "object"
      ? preview.choice : {};
    var boxWidthPx = visualPosInt(box.width_px, 285, 100, 1000);
    var lineHeightPx = visualPosInt(box.line_height, 16, 8, 80);
    var avatarReserved = visualPosInt(
      choice.avatar_reserved_px !== undefined ? choice.avatar_reserved_px
        : box.avatar_reserved_px, 0, 0, 500);
    var totalLines = 0;
    pages.forEach(function (page) {
      totalLines += page.lines.length;
    });
    if (!totalLines && typeof preview.raw !== "string" && typeof preview.expanded !== "string") {
      return "";
    }

    var npc = identity.npc !== undefined ? identity.npc
      : (meta.npc !== undefined ? meta.npc : input.npc);
    var field = identity.text_field !== undefined ? identity.text_field
      : (identity.field !== undefined ? identity.field
        : (meta.field !== undefined ? meta.field : input.field));
    var patchId = identity.patch_id !== undefined ? identity.patch_id
      : (meta.patch_id !== undefined ? meta.patch_id : "");
    var sha = identity.defn_sha256 !== undefined ? identity.defn_sha256
      : (meta.defn_sha256 !== undefined ? meta.defn_sha256 : "");
    var language = identity.language !== undefined ? identity.language
      : (meta.language !== undefined ? meta.language : "");
    var font = identity.font !== undefined ? identity.font
      : (meta.font !== undefined ? meta.font : "");
    var lineWidth = identity.line_width !== undefined ? identity.line_width
      : (meta.line_width !== undefined ? meta.line_width : "");

    var scale = 2;
    var dialogW = boxWidthPx * scale;
    var pad = 24;
    var totalW = dialogW + pad * 2;
    var lineH = Math.max(24, lineHeightPx * scale + 4);
    var pageLabelH = 28;
    var pageGap = 18;
    var pagePad = 18;
    var headerH = 92;
    var footerH = 44;
    var avatarBlockH = avatarReserved > 0 ? 96 : 0;
    var choiceBlockH = choice.present ? 96 : 0;
    var pageHeights = pages.map(function (page) {
      var lines = page.lines.length ? page.lines : [{visible_text: ""}];
      return pageLabelH + lines.length * lineH + pagePad;
    });
    var totalH = pad + headerH + pages.reduce(function (sum, item, idx) {
      return sum + pageHeights[idx] + pageGap;
    }, 0) + avatarBlockH + choiceBlockH + footerH + pad;

    var parts = [];
    parts.push('<svg xmlns="http://www.w3.org/2000/svg" ' +
      'width="' + totalW + '" height="' + totalH + '" ' +
      'viewBox="0 0 ' + totalW + ' ' + totalH + '" role="img">');
    parts.push("<title>" + visualXmlEscape(
      "原创合成对话预览 " + String(npc || "") + "." + String(field || "")) +
      "</title>");
    parts.push('<rect x="0" y="0" width="' + totalW + '" height="' + totalH +
      '" fill="#f4f1ea" />');
    parts.push('<rect x="' + pad + '" y="' + pad + '" width="' + dialogW +
      '" height="' + (headerH - 8) + '" fill="#2f2a24" />');
    parts.push('<text x="' + (pad + 12) + '" y="' + (pad + 26) +
      '" fill="#f8f3e8" font-family="monospace" font-size="15" font-weight="bold">' +
      visualXmlEscape("原创合成对话预览（非游戏截图）") + "</text>");
    parts.push('<text x="' + (pad + 12) + '" y="' + (pad + 46) +
      '" fill="#f8f3e8" font-family="monospace" font-size="12">' +
      visualXmlEscape("npc=" + String(npc === undefined ? "" : npc) +
        " · field=" + String(field === undefined ? "" : field) +
        " · patch_id=" + String(patchId === undefined ? "" : patchId)) +
      "</text>");
    parts.push('<text x="' + (pad + 12) + '" y="' + (pad + 63) +
      '" fill="#f8f3e8" font-family="monospace" font-size="11">' +
      visualXmlEscape("defn_sha256=" + String(sha === undefined ? "" : sha)) +
      "</text>");
    parts.push('<text x="' + (pad + 12) + '" y="' + (pad + 78) +
      '" fill="#f8f3e8" font-family="monospace" font-size="11">' +
      visualXmlEscape("language=" + String(language === undefined ? "" : language) +
        " · font=" + String(font === undefined ? "" : font) +
        " · line_width=" + String(lineWidth === undefined ? "" : lineWidth) +
        " · 布局宽度 " + boxWidthPx + "px（2× 导出）") +
      "</text>");

    var cursorY = pad + headerH;
    pages.forEach(function (page, pageIndex) {
      var lines = page.lines.length ? page.lines : [{visible_text: ""}];
      var pageBlockH = pageHeights[pageIndex];
      parts.push('<rect x="' + pad + '" y="' + cursorY + '" width="' + dialogW +
        '" height="' + pageBlockH + '" fill="#111111" />');
      parts.push('<rect x="' + (pad + 4) + '" y="' + (cursorY + 4) +
        '" width="' + (dialogW - 8) + '" height="' + (pageBlockH - 8) +
        '" fill="#ffffff" />');
      var term = page.terminator === "/%%" ? "/%% 终止符"
        : (page.terminator === "/" ? "/ 翻页" : "末页（无终止符）");
      parts.push('<text x="' + (pad + 14) + '" y="' + (cursorY + 20) +
        '" fill="#22546b" font-family="monospace" font-size="13">' +
        visualXmlEscape("第 " + (pageIndex + 1) + " 页 · " + term) + "</text>");
      var lineY = cursorY + pageLabelH + 18;
      lines.forEach(function (line) {
        if (!line || typeof line !== "object") {
          line = {visible_text: ""};
        }
        var visible = line.visible_text !== undefined && line.visible_text !== null
          ? String(line.visible_text)
          : (line.text !== undefined && line.text !== null ? String(line.text) : "");
        var markers = "";
        if (line.overflow) {
          markers += "⚠ ";
        }
        var missing = Array.isArray(line.missing_glyphs)
          ? line.missing_glyphs : [];
        if (missing.length) {
          markers += "□ ";
        }
        parts.push('<text x="' + (pad + 14) + '" y="' + lineY +
          '" fill="#111111" font-family="monospace" font-size="15" ' +
          'xml:space="preserve">' + visualXmlEscape(markers + visible) + "</text>");
        lineY += lineH;
      });
      cursorY += pageBlockH + pageGap;
    });

    if (avatarReserved > 0) {
      parts.push('<rect x="' + pad + '" y="' + cursorY + '" width="' +
        (avatarReserved * scale) + '" height="72" fill="#e7eef2" ' +
        'stroke="#22546b" stroke-width="2" stroke-dasharray="6 4" />');
      parts.push('<text x="' + (pad + 10) + '" y="' + (cursorY + 40) +
        '" fill="#173a4a" font-family="monospace" font-size="14">' +
        visualXmlEscape("头像空间 " + avatarReserved + "px") + "</text>");
      cursorY += avatarBlockH;
    }
    if (choice.present) {
      var validText = choice.valid ? "✓ 有效" : "✗ 无效";
      parts.push('<rect x="' + pad + '" y="' + cursorY + '" width="' + dialogW +
        '" height="72" fill="#fff4d8" stroke="#7a4b00" stroke-width="2" />');
      parts.push('<text x="' + (pad + 12) + '" y="' + (cursorY + 26) +
        '" fill="#7a4b00" font-family="monospace" font-size="14">' +
        visualXmlEscape("\\C 选择框 · " + validText +
          " · 选项行：" + (Array.isArray(choice.options)
            ? choice.options.join(" / ") : "Yes / No")) + "</text>");
      parts.push('<text x="' + (pad + 12) + '" y="' + (cursorY + 50) +
        '" fill="#7a4b00" font-family="monospace" font-size="13">' +
        visualXmlEscape("可选行数上限 " +
          String(box.max_lines_choice !== undefined ? box.max_lines_choice : 3)) +
        "</text>");
      cursorY += choiceBlockH;
    }

    var footerLine = "编码：文字+字形+标记，不只靠颜色 · 页数 " + pages.length +
      " · 溢出标记 ⚠ · 缺字标记 □ · * 对白行";
    parts.push('<text x="' + pad + '" y="' + (totalH - 26) +
      '" fill="#5d5548" font-family="monospace" font-size="11">' +
      visualXmlEscape(footerLine) + "</text>");
    parts.push("</svg>");
    return parts.join("");
  }

  /* ------------------------------------------------------------------ *
   * visual 请求形状（与 /api/visual 严格顶层字段一致）
   * ------------------------------------------------------------------ */

  function visualRequestKindNeedsModel(kind) {
    return kind === "route" || kind === "room" ||
      kind === "session" || kind === "text";
  }

  function visualRequestShouldIncludeModel(kind, includeModel, hasModel) {
    /* bundle 顶层始终可带 model（服务端物化为子请求 default_text）；
     * 其余请求仅在 kind 需要 model 且未显式关闭且有模型时附带。 */
    var available = hasModel === false ? false : true;
    if (kind === "bundle") {
      return available;
    }
    if (includeModel === false) {
      return false;
    }
    return visualRequestKindNeedsModel(kind) && available;
  }

  /* ------------------------------------------------------------------ *
   * D04 创作流转纯函数：操作清单兜底、模板、摘要、偏好
   * ------------------------------------------------------------------ */

  var AUTHORING_SCHEMA = "deterline.author-request/v1";
  var AUTHORING_MODULES = ["project", "localization", "assets"];
  var AUTHORING_ENDPOINT = "/api/authoring";
  var AUTHORING_STORAGE_KEY = "deterline.workbench.authoring.v1";
  var AUTHORING_MODULE_LABELS = {
    project: "多文件工程",
    localization: "翻译与本地化",
    assets: "原创素材"
  };
  var AUTHORING_FALLBACK_OPS = {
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

  function authoringModules() {
    return AUTHORING_MODULES.slice();
  }

  function authoringModuleLabel(module) {
    var key = String(module === null || module === undefined ? "" : module)
      .trim();
    if (hasOwn(AUTHORING_MODULE_LABELS, key)) {
      return AUTHORING_MODULE_LABELS[key];
    }
    return key || "未知模块";
  }

  function authoringCleanOp(value) {
    if (typeof value !== "string") {
      return "";
    }
    var text = value.trim();
    if (!text || text.length > 80) {
      return "";
    }
    if (!/^[A-Za-z0-9_.-]+$/.test(text)) {
      return "";
    }
    return text;
  }

  function authoringFallbackOps() {
    var out = {};
    AUTHORING_MODULES.forEach(function (module) {
      out[module] = AUTHORING_FALLBACK_OPS[module].slice();
    });
    return out;
  }

  function authoringCleanOpList(value) {
    var out = [];
    var seen = {};
    if (!Array.isArray(value)) {
      return out;
    }
    for (var i = 0; i < value.length && out.length < 200; i += 1) {
      var op = authoringCleanOp(value[i]);
      if (op && !hasOwn(seen, op)) {
        seen[op] = true;
        out.push(op);
      }
    }
    return out;
  }

  /* 从 /api/meta 或 authoring.ops 归一化操作清单；缺失/非法回退内置 50 op。 */
  function authoringNormalizeOps(meta) {
    var source = null;
    if (meta && typeof meta === "object" && !Array.isArray(meta)) {
      if (meta.authoring && typeof meta.authoring === "object" &&
          !Array.isArray(meta.authoring) &&
          meta.authoring.ops && typeof meta.authoring.ops === "object") {
        source = meta.authoring.ops;
      } else if (meta.ops && typeof meta.ops === "object") {
        source = meta.ops;
      } else if (Array.isArray(meta.project) ||
          Array.isArray(meta.localization) ||
          Array.isArray(meta.assets)) {
        source = meta;
      }
    }
    var out = {};
    AUTHORING_MODULES.forEach(function (module) {
      var list = source && Array.isArray(source[module])
        ? authoringCleanOpList(source[module]) : [];
      if (!list.length) {
        list = AUTHORING_FALLBACK_OPS[module].slice();
      }
      out[module] = list;
    });
    return out;
  }

  /* 归一化 /api/meta authoring 元数据；不信任外部 endpoint/偏好键。 */
  function authoringNormalizeMeta(meta) {
    var raw = null;
    if (meta && typeof meta === "object" && !Array.isArray(meta)) {
      if (meta.authoring && typeof meta.authoring === "object" &&
          !Array.isArray(meta.authoring)) {
        raw = meta.authoring;
      } else if (meta.ops || meta.modules || meta.schema || meta.total_ops) {
        raw = meta;
      }
    }
    var ops = authoringNormalizeOps(raw || meta);
    var counts = {};
    var total = 0;
    AUTHORING_MODULES.forEach(function (module) {
      counts[module] = ops[module].length;
      total += ops[module].length;
    });
    var schema = AUTHORING_SCHEMA;
    if (raw && typeof raw.schema === "string" && raw.schema.trim()) {
      var cleaned = raw.schema.trim();
      if (cleaned.length <= 120 && /^[A-Za-z0-9_.\/-]+$/.test(cleaned)) {
        schema = cleaned;
      }
    }
    var endpoint = AUTHORING_ENDPOINT;
    if (raw && raw.endpoint === AUTHORING_ENDPOINT) {
      endpoint = AUTHORING_ENDPOINT;
    }
    var readOnly = true;
    if (raw && raw.read_only === false) {
      readOnly = false;
    }
    var prefsKey = AUTHORING_STORAGE_KEY;
    if (raw && typeof raw.prefs_storage_key === "string" &&
        raw.prefs_storage_key === AUTHORING_STORAGE_KEY) {
      prefsKey = AUTHORING_STORAGE_KEY;
    }
    return {
      schema: schema,
      modules: AUTHORING_MODULES.slice(),
      ops: ops,
      counts: counts,
      total_ops: total,
      endpoint: endpoint,
      read_only: readOnly,
      prefs_storage_key: prefsKey
    };
  }

  function authoringNormalizeModule(module) {
    var key = String(module === null || module === undefined ? "" : module)
      .trim();
    return AUTHORING_MODULES.indexOf(key) >= 0 ? key : AUTHORING_MODULES[0];
  }

  function authoringDemoDefnText() {
    return [
      "schema: deterline.storyline/v2",
      "patch_id: det_author_demo",
      "cjk: false",
      "rooms:",
      "  start: room_demo",
      "npcs:",
      "  greeter:",
      "    room: start",
      "    object: obj_npc_marker",
      "    x: 120",
      "    y: 100",
      "    prompt: \"* Hello./%%\"",
      "    once: true",
      "order:",
      "  - npc:greeter",
      ""
    ].join("\n");
  }

  function authoringDemoChapterText() {
    return [
      "rooms:",
      "  start: room_demo",
      "npcs:",
      "  greeter:",
      "    room: start",
      "    object: obj_npc_marker",
      "    x: 120",
      "    y: 100",
      "    prompt: \"* Hello./%%\"",
      "    once: true",
      "order:",
      "  - npc:greeter",
      ""
    ].join("\n");
  }

  function authoringDemoProjectFiles() {
    return {
      "project.json": JSON.stringify({
        schema: "deterline.author-project/v1",
        patch_id: "det_author_demo",
        chapters: ["one"]
      }),
      "chapters/one.yaml": authoringDemoChapterText()
    };
  }

  function authoringDemoCatalog() {
    return {
      assets: [{
        id: "spr_guide",
        name: "Guide",
        kind: "sprite",
        file: "guide.png",
        license: "CC-BY-4.0",
        purpose: "角色头像",
        resource_id: "res_guide"
      }]
    };
  }

  /* 请求模板：始终只含 envelope + 该 op 典型最小字段；从不含 model。 */
  function authoringBuildRequestTemplate(module, op) {
    var mod = authoringNormalizeModule(module);
    var cleanOp = authoringCleanOp(op);
    if (!cleanOp) {
      cleanOp = AUTHORING_FALLBACK_OPS[mod][0];
    }
    var request = {
      schema: AUTHORING_SCHEMA,
      module: mod,
      op: cleanOp
    };
    if (mod === "project") {
      if (cleanOp === "merge" || cleanOp === "source_refs" ||
          cleanOp === "extract_template" || cleanOp === "duplicates" ||
          cleanOp === "unused_assets") {
        request.files = authoringDemoProjectFiles();
      } else if (cleanOp === "roundtrip_definition") {
        request.defn_text = authoringDemoDefnText();
      }
    } else if (mod === "localization") {
      if (cleanOp === "export_table" || cleanOp === "preview_set") {
        request.defn_text = authoringDemoDefnText();
      }
    } else if (mod === "assets") {
      if (cleanOp === "catalog_validate" || cleanOp === "unused_list") {
        request.catalog = authoringDemoCatalog();
      }
    }
    return request;
  }

  function authoringPresetList() {
    var defs = [
      {module: "project", op: "merge",
        label: "多文件工程 · merge（最小工程）"},
      {module: "project", op: "roundtrip_definition",
        label: "多文件工程 · roundtrip_definition（单定义）"},
      {module: "localization", op: "export_table",
        label: "翻译与本地化 · export_table（文本表）"},
      {module: "assets", op: "catalog_validate",
        label: "原创素材 · catalog_validate（素材目录）"}
    ];
    return defs.map(function (item) {
      return {
        module: item.module,
        op: item.op,
        label: item.label,
        request: authoringBuildRequestTemplate(item.module, item.op)
      };
    });
  }

  function authoringBriefText(value, maxLen) {
    var limit = typeof maxLen === "number" && maxLen > 0 ? maxLen : 160;
    if (value === null || value === undefined) {
      return "";
    }
    if (Array.isArray(value)) {
      return "[" + value.length + " 项]";
    }
    if (typeof value === "object") {
      var preferred = ["id", "name", "kind", "op", "ref", "resource",
        "resource_id", "status", "severity", "code", "message", "file",
        "line", "chapter", "label", "title", "key", "path"];
      var parts = [];
      preferred.forEach(function (key) {
        if (parts.length >= 6) {
          return;
        }
        if (hasOwn(value, key) && value[key] !== null &&
            value[key] !== undefined && typeof value[key] !== "object") {
          var piece = String(value[key]).replace(/[\r\n\t]+/g, " ");
          if (piece.length > limit) {
            piece = piece.slice(0, limit) + "…";
          }
          parts.push(key + "=" + piece);
        }
      });
      if (parts.length) {
        return parts.join(" ");
      }
      var keys = Object.keys(value).filter(function (key) {
        return value[key] !== undefined;
      });
      return "{" + (keys.length
        ? keys.slice(0, 4).join(", ") + (keys.length > 4 ? ", …" : "")
        : "对象") + "}";
    }
    var text = typeof value === "string" ? value : String(value);
    text = text.replace(/[\r\n\t]+/g, " ");
    if (text.length > limit) {
      return text.slice(0, limit) + "…";
    }
    return text;
  }

  /* 大结果摘要：仅输出有限计数、诊断/警告/错误与列表前 N 项。 */
  function authoringSummarizeResult(result) {
    var data = result;
    if (typeof data === "string") {
      var trimmed = data.trim();
      if (!trimmed) {
        data = null;
      } else {
        try {
          data = JSON.parse(trimmed);
        } catch (err) {
          data = null;
        }
      }
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return {
        ok: false,
        schema: null,
        module: null,
        op: null,
        code: null,
        error: "结果不是 JSON 对象",
        keys: 0,
        metrics: [],
        diagnostics: [],
        lists: [],
        truncated: false
      };
    }
    var specialKeys = ["errors", "warnings", "diagnostics", "issues",
      "unverified", "limitations", "notes", "recommendations"];
    var maxGroups = 8;
    var maxItems = 5;
    var maxMetrics = 12;
    var truncated = false;
    var ok = typeof data.ok === "boolean" ? data.ok
      : (typeof data.error === "string" && data.error ? false : null);
    var schema = typeof data.schema === "string"
      ? authoringBriefText(data.schema, 120) : null;
    var module = typeof data.module === "string"
      ? authoringBriefText(data.module, 40) : null;
    var op = typeof data.op === "string"
      ? authoringBriefText(data.op, 80) : null;
    var code = typeof data.code === "string"
      ? authoringBriefText(data.code, 80) : null;
    var error = typeof data.error === "string"
      ? authoringBriefText(data.error, 240) : null;
    var metrics = [];
    var diagnostics = [];
    var lists = [];
    var keys = Object.keys(data);

    function addMetric(key, value) {
      if (metrics.length >= maxMetrics) {
        truncated = true;
        return;
      }
      metrics.push({key: key, value: value});
    }

    function numeric(value) {
      return typeof value === "number" && isFinite(value);
    }

    keys.forEach(function (key) {
      var value = data[key];
      var lower = key.toLowerCase();
      if (numeric(value)) {
        addMetric(key, value);
      } else if (value && typeof value === "object" && !Array.isArray(value) &&
          (lower === "counts" || lower === "summary" || lower === "stats")) {
        var subKeys = Object.keys(value);
        if (subKeys.length > 20) {
          truncated = true;
        }
        subKeys.slice(0, 20).forEach(function (subKey) {
          if (numeric(value[subKey])) {
            addMetric(lower + "." + subKey, value[subKey]);
          }
        });
      }
      if (Array.isArray(value)) {
        var group = {key: key, count: value.length, items: []};
        var limit = Math.min(value.length, maxItems);
        for (var i = 0; i < limit; i += 1) {
          group.items.push(authoringBriefText(value[i], 180));
        }
        if (value.length > limit) {
          truncated = true;
        }
        if (specialKeys.indexOf(lower) >= 0) {
          if (diagnostics.length >= maxGroups) {
            truncated = true;
          } else {
            diagnostics.push(group);
          }
        } else if (lists.length >= maxGroups) {
          truncated = true;
        } else {
          lists.push(group);
        }
      }
    });

    return {
      ok: ok,
      schema: schema,
      module: module,
      op: op,
      code: code,
      error: error,
      keys: keys.length,
      metrics: metrics,
      diagnostics: diagnostics,
      lists: lists,
      truncated: truncated
    };
  }

  function authoringCleanPrefs(raw) {
    var out = {};
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      return out;
    }
    if (typeof raw.module === "string" &&
        AUTHORING_MODULES.indexOf(raw.module.trim()) >= 0) {
      out.module = raw.module.trim();
    }
    var op = authoringCleanOp(raw.op);
    if (op) {
      out.op = op;
    }
    return out;
  }

  function authoringPrefsSerialize(prefs) {
    try {
      return JSON.stringify(authoringCleanPrefs(prefs));
    } catch (err) {
      return "{}";
    }
  }

  function authoringPrefsParse(text) {
    if (text === null || text === undefined) {
      return {};
    }
    if (typeof text === "string") {
      var trimmed = text.trim();
      if (!trimmed) {
        return {};
      }
      var parsed;
      try {
        parsed = JSON.parse(trimmed);
      } catch (err) {
        return {};
      }
      return authoringCleanPrefs(parsed);
    }
    if (typeof text === "object" && !Array.isArray(text)) {
      return authoringCleanPrefs(text);
    }
    return {};
  }

  return {
    clone: clone,
    diffLines: diffLines,
    filterResources: filterResources,
    paginate: paginate,
    matchResources: matchResources,
    exportSection: exportSection,
    shellQuote: shellQuote,
    cliHandoff: cliHandoff,
    receiptSummary: receiptSummary,
    visualGraphLayout: visualGraphLayout,
    visualEdgeLine: visualEdgeLine,
    visualCollapseNodes: visualCollapseNodes,
    visualPrefsSerialize: visualPrefsSerialize,
    visualPrefsParse: visualPrefsParse,
    visualDialogSvg: visualDialogSvg,
    visualStageLabel: visualStageLabel,
    visualStatusGlyph: visualStatusGlyph,
    visualStatusLabel: visualStatusLabel,
    visualStageGlyph: visualStageGlyph,
    visualFormatSha: visualFormatSha,
    visualDiffStatus: visualDiffStatus,
    visualRequestKindNeedsModel: visualRequestKindNeedsModel,
    visualRequestShouldIncludeModel: visualRequestShouldIncludeModel,
    authoringModules: authoringModules,
    authoringModuleLabel: authoringModuleLabel,
    authoringFallbackOps: authoringFallbackOps,
    authoringNormalizeOps: authoringNormalizeOps,
    authoringNormalizeMeta: authoringNormalizeMeta,
    authoringBuildRequestTemplate: authoringBuildRequestTemplate,
    authoringPresetList: authoringPresetList,
    authoringSummarizeResult: authoringSummarizeResult,
    authoringPrefsSerialize: authoringPrefsSerialize,
    authoringPrefsParse: authoringPrefsParse
  };
});
