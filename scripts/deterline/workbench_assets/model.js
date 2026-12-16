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

  return {
    clone: clone,
    diffLines: diffLines,
    filterResources: filterResources,
    paginate: paginate,
    matchResources: matchResources,
    exportSection: exportSection,
    shellQuote: shellQuote,
    cliHandoff: cliHandoff,
    receiptSummary: receiptSummary
  };
});
